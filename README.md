# modulair-bridge

Read-only bridge from the **Inventum Modul-AIR** heat pump's USB service port to
MQTT, with Home Assistant device discovery. It runs fine on a Raspberry Pi 1B.

The bridge only reads. It never subscribes and has no control topics, and only
an allowlist of read commands can reach the pump: `^csv header/values <group>`,
`^get <group>.<field>` and `^sys buildid`. Everything else (`^set`, `^sys reset`,
`^memory`, `^rtc`, ...) is refused before it is sent. Switch the heat pump with
its thermostat input instead (see "Thermostat input" below).

## Credits

This builds on the work shared in the Tweakers forum thread
[Ervaringen en instellingen Inventum Modul-Air warmtepomp](https://gathering.tweakers.net/forum/list_messages/2108344):

- **Snamkob1994**: the service-port protocol (`^csv header/values <group>`, LF line ends, the group list, `^sys components`) and an ESP8266 reader.
- **gokhan66**: the original Python/MQTT script for a Raspberry Pi on the USB port, the Home Assistant names and scale factors used here, and a firmware analysis (builds 1952–2088) that explains the `vhp.Failure` bits, the AP2/AP3/AP4 protections and the energy counters.
- **geertk94**: [geertklop/modulair-homeassistant](https://github.com/geertklop/modulair-homeassistant), the packaged rewrite that inspired this project's layout.
- **Simpel78** and **asdfCYBER**: MQTT and firmware experiences, and the RJ11 UART alternative.

## Hardware

- The "USB COM PORT" on the pump is an STM32 Virtual COM Port (`0483:5740`), a standard USB CDC-ACM device. On Linux it is `/dev/ttyACM0` and needs no driver. Use the stable path under `/dev/serial/by-id/`.
- The port only appears after you enable the USB/COM mode in the installer menu.
- The user running the bridge must be in the `dialout` group.

## What it does

- Every 30 s it reads the configured groups (`^csv header` once, cached; then `^csv values`).
- It publishes one JSON message per group to `modulair/<group>/state`, scaled per `src/modulair/fields.py`.
- It publishes one retained discovery message, `homeassistant/device/cv_modulair/config`. This creates the device "CV ModulAir" with about 50 entities; names are in Dutch.
- Once an hour it reads a few settings with `^get` (`memory.ControlType`, `memory.UserVHPOn`) and publishes them to `modulair/memory/state`.
- It shows the pump firmware build (`device.Build`) as the device's `sw_version`.
- A reply starting with `?` (the pump's error answer, e.g. `?[L22:E21]` for an unknown field) fails the query at once instead of waiting for the timeout.
- It reports availability on `modulair/status` (`online`/`offline`, retained). The broker sends the `offline` last will (LWT) when the bridge drops away.

### Pump firmware

- The field set targets pump firmware **build 2080** (`device.Build`). On build 1952 the `opentherm` group is different, and some entities stay unknown.
- Entities that build 2080 no longer feeds are listed in `fields.REMOVED`. At startup the bridge first sends them as `{"p": ...}` stubs, so Home Assistant deletes them, and then sends the clean payload.
- **Energy for the COP** comes from the lifetime counters in the `device` group (present on 1952 too). They are in joules, survive power cuts, and the bridge publishes them in kWh:
  - heat: `Qvhp`. This is a firmware **model** (a table on evaporator and supply temperature), not a measurement, so the COP is a model COP;
  - electricity: `E_Total`, derived as `Ecmp + Epmp + Efan + Ech_aux + Edhw_aux`. On our unit it tracks a plug meter within ~4 %.
- The OpenTherm energy counters of build 1952 are day counters that reset at midnight.
- `power_pulse` (the S0 input) resets on every power cut and read ~33 % high on our unit, so its entities are diagnostic.

### Fault bits (`vhp.Failure`)

`vhp.Failure` is a bit field. The bridge publishes it raw (`storing_bits`) and as flags:

| Bits | Meaning | Entity |
|---|---|---|
| 1, 256, 512, 1024, 2048, 4096 | sensor pair fault, codes 80/81/90/94, pump flow check | `storing` |
| 32 | AP2: CV supply too hot | `ap2_aanvoer_te_heet` |
| 64 | AP3: evaporator freezing | `ap3_verdamper_bevriest` |
| 128 | AP4: 35-minute pause after every compressor stop (normal) | `ap4_pauze` |
| 2, 8, 16 | compressor, fan or airflow override active | `override_actief` |

Bit 4 (pump override by `heat_demand`) is a normal part of operation and has no flag.

### Thermostat input

The installer manual only documents an OpenTherm thermostat on terminals 3-4. With an on/off contact there instead:
- On build 1952 the contact was only read correctly at boot.
- On build 2080, after the first real power cycle following the update, the pump follows the contact live:
  - **off**: demand drops within ~40 s and the compressor stops ~2 min later (the OT run-on; with `ControlType` = 1, on/off contact, it is 15 min);
  - **on**: demand is back within ~7 s.
- After every compressor stop there is a 35 min pause (AP4, bit 128 of `vhp.Failure`) before the compressor can start again.

## Robustness

| Situation | Behaviour |
|---|---|
| Pump power cut, so the serial device vanishes | Goes `offline` and reopens the port with backoff (5 s, 10 s, 20 s, 40 s, then every 60 s). It re-reads headers once the port is back. |
| Slow or split reply | Reads whole lines until one matches the expected shape, or 3 s pass |
| Wrong field count (truncated reply, other group, new firmware) | Drops the reply and re-reads that group's header |
| N rounds (3 by default) without any valid reply | Watchdog goes `offline` and reopens the port |
| Broker down at startup or later | paho reconnects in the background. Discovery and availability are re-sent on every connect. |
| Bridge stalls | Each entity has `expire_after` = 4 × interval (min 120 s) |

## Settings (`~/modulair/.env`)

`SERIAL_PORT`, `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER` and `MQTT_PASSWORD` are required. The optional settings are:
- `POLL_INTERVAL` (default 30)
- `GROUPS` (comma-separated)
- `MQTT_BASE_TOPIC` (default `modulair`)
- `DISCOVERY_PREFIX` (default `homeassistant`)
- `LOG_LEVEL`

Example:

```ini
SERIAL_PORT=/dev/serial/by-id/usb-STMicroelectronics_STM32_Virtual_ComPort_XXXXXXXXXXXX-if00
MQTT_HOST=192.168.1.10
MQTT_PORT=1883
MQTT_USER=modulair
MQTT_PASSWORD=change-me
```

## Commands

```bash
python -m modulair --env-file ~/modulair/.env dump-all   # all 16 groups once, JSON on stdout
python -m modulair --env-file ~/modulair/.env run        # the bridge
```

`dump-all` needs the serial port, so stop the service first. Stop the service (or unplug the Pi) during a firmware update from a USB stick as well: the pump shares its USB port between the service connection and the stick update. To test without Home Assistant picking anything up, set `DISCOVERY_PREFIX=modulair-test/discovery`.

## Install on a Raspberry Pi

1. Create `~/modulair/.env` as shown above (`chmod 600`).
2. Copy this repository to the Pi, for example to `~/modulair/src`.
3. Run `cd ~/modulair/src && ./deploy/install.sh`. It:
   - creates a venv in `~/modulair/venv` and installs the package;
   - installs and starts the systemd unit `modulair.service` for the current user. sudo is only needed for this step.
4. Follow the logs with `journalctl -u modulair -f`.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest --cov=modulair
.venv/bin/python -m ruff check . && .venv/bin/python -m ruff format --check .
```

The test fixtures in `tests/fixtures/replies.json` are real replies from one pump on build 1952 and build 2080. A `dump-all` from another pump or firmware, added as fixtures, is the most useful contribution.

## License

MIT, see `LICENSE`.
