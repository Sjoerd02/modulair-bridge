"""Field dictionary: which pump fields become Home Assistant entities, and how.

Names, units and scaling follow `mqtt_warmtepomp.yaml` (Gokhan C.) unless a
note says otherwise. Fields not listed here are still published in the group's
JSON state (raw), but get no discovery entity.

Entity ids follow the house convention `<ruimte>_<device>_<suffix>`, i.e.
`sensor.cv_modulair_<key>`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .protocol import ABSENT_RAW_THRESHOLD, Value

ENTITY_PREFIX = "cv_modulair"


@dataclass(frozen=True)
class FieldSpec:
    group: str
    field: str
    key: str  # entity id suffix, e.g. "verdamper_temp"
    name: str  # entity name (Dutch), shown after the device name
    platform: str = "sensor"  # "sensor" | "binary_sensor"
    unit: str | None = None
    device_class: str | None = None
    state_class: str | None = None
    divisor: float = 1  # published value = raw / divisor
    precision: int | None = None
    diagnostic: bool = False
    enabled: bool = True
    icon: str | None = None
    absent_sentinel: bool = False  # raw <= ABSENT_RAW_THRESHOLD -> None
    uid_suffix: str | None = None  # overrides field.lower() in the unique_id

    @property
    def unique_id(self) -> str:
        suffix = self.uid_suffix or self.field.lower()
        return f"{ENTITY_PREFIX}_{self.group}_{suffix}"

    @property
    def entity_id(self) -> str:
        return f"{self.platform}.{ENTITY_PREFIX}_{self.key}"

    def convert(self, raw: Value) -> Value | None:
        if isinstance(raw, str):
            return raw
        if self.absent_sentinel and raw <= ABSENT_RAW_THRESHOLD:
            return None
        if self.platform == "binary_sensor":
            return 1 if raw else 0
        if self.divisor == 1:
            return raw
        value = raw / self.divisor
        return round(value, self.precision if self.precision is not None else 2)


def _temp(group: str, field: str, key: str, name: str, **kw: object) -> FieldSpec:
    return FieldSpec(
        group,
        field,
        key,
        name,
        unit="°C",
        device_class="temperature",
        state_class="measurement",
        divisor=10,
        precision=1,
        absent_sentinel=True,
        **kw,  # type: ignore[arg-type]
    )


def _flag(
    group: str, field: str, key: str, name: str, device_class: str | None, **kw: object
) -> FieldSpec:
    return FieldSpec(
        group,
        field,
        key,
        name,
        platform="binary_sensor",
        device_class=device_class,
        **kw,  # type: ignore[arg-type]
    )


def _raw(group: str, field: str, key: str, name: str, **kw: object) -> FieldSpec:
    kw.setdefault("diagnostic", True)
    return FieldSpec(group, field, key, name, **kw)  # type: ignore[arg-type]


JOULE_PER_KWH = 3_600_000

# vhp.Failure is a bit field (same meaning in builds 1952, 1953, 2080 and 2088,
# per gokhan66's firmware analysis on Tweakers, December 2026):
#   1 sensor pair fault   2 I_CmpOverwrite   4 pump override by heat_demand
#   8 I_FanOverwrite     16 I_AirflowOverwrite
#  32 AP2 CV supply too hot   64 AP3 evaporator freezing
# 128 AP4 35-minute pause after every compressor stop (also after a restart)
# 256/512/1024/2048 codes 80/81/90/94   4096 pump flow check
FAILURE_ERROR_BITS = 1 | 256 | 512 | 1024 | 2048 | 4096
FAILURE_AP2 = 32
FAILURE_AP3 = 64
FAILURE_AP4 = 128
FAILURE_OVERRIDE_BITS = 2 | 8 | 16
FAILURE_DERIVED = {
    "Failure_Error": FAILURE_ERROR_BITS,
    "Failure_AP2": FAILURE_AP2,
    "Failure_AP3": FAILURE_AP3,
    "Failure_AP4": FAILURE_AP4,
    "Failure_Override": FAILURE_OVERRIDE_BITS,
}

# Derived field in the `device` group: total electricity of the heat pump
# (compressor, CV pump, fan and the two auxiliary heaters), in joules.
E_TOTAL = "E_Total"
E_TOTAL_PARTS = ("Ecmp", "Epmp", "Efan", "Ech_aux", "Edhw_aux")


def _energy(field: str, key: str, name: str) -> FieldSpec:
    return FieldSpec(
        "device",
        field,
        key,
        name,
        unit="kWh",
        device_class="energy",
        state_class="total_increasing",
        divisor=JOULE_PER_KWH,
        precision=2,
        diagnostic=True,
    )


FIELDS: tuple[FieldSpec, ...] = (
    # --- vhp: the heat pump module itself -------------------------------------
    _temp("vhp", "D_Airin", "lucht_in_temp", "Lucht in"),
    _temp("vhp", "D_Airout", "lucht_uit_temp", "Lucht uit"),
    _temp("vhp", "D_Chreturn", "cv_retour_temp", "CV retour"),
    _temp("vhp", "D_Chsupply", "cv_aanvoer_temp", "CV aanvoer"),
    _temp("vhp", "D_Hotgas", "hotgas_temp", "Hotgas"),
    _temp("vhp", "D_Evap", "verdamper_temp", "Verdamper"),
    FieldSpec(
        "vhp",
        "D_Airflow",
        "luchtdebiet",
        "Luchtdebiet",
        unit="m³/h",
        device_class="volume_flow_rate",
        state_class="measurement",
    ),
    # Gokhan treats D_Water as water flow (÷10 L/h), but it tracks device.Pres
    # exactly and device.Pressure (2227 on 21-11-2026): CV water pressure in
    # mbar.
    # Published as bar; verify against the manometer before relying on it.
    FieldSpec(
        "vhp",
        "D_Water",
        "waterdruk",
        "Waterdruk",
        unit="bar",
        device_class="pressure",
        state_class="measurement",
        divisor=1000,
        precision=2,
    ),
    _flag("vhp", "O_CmpEnable", "compressor", "Compressor", "running"),
    _flag("vhp", "O_PmpEnable", "cv_pomp", "CV-pomp", "running"),
    FieldSpec(
        "vhp",
        "O_PmpPwm",
        "cv_pomp_pwm",
        "CV-pomp PWM",
        unit="%",
        state_class="measurement",
        divisor=10,
        precision=1,
        icon="mdi:pump",
    ),
    FieldSpec(
        "vhp",
        "O_FanPwm",
        "ventilator_pwm",
        "Ventilator PWM",
        unit="%",
        state_class="measurement",
        divisor=10,
        precision=1,
        icon="mdi:fan",
    ),
    # The raw bit field, plus one flag per meaning (derived, see _add_derived).
    # Before 0.3.0 any non-zero value counted as "storing", so the normal AP4
    # pause after every stop showed up as a fault.
    _raw(
        "vhp",
        "Failure",
        "storing_bits",
        "Storingsbits (vhp.Failure)",
        uid_suffix="failure_bits",
        icon="mdi:numeric",
    ),
    _flag("vhp", "Failure_Error", "storing", "Storing", "problem"),
    _flag(
        "vhp", "Failure_AP2", "ap2_aanvoer_te_heet", "AP2 aanvoer te heet", "problem"
    ),
    _flag("vhp", "Failure_AP3", "ap3_verdamper_bevriest", "AP3 verdamper", "cold"),
    _flag(
        "vhp",
        "Failure_AP4",
        "ap4_pauze",
        "AP4 pauze na stop",
        None,
        icon="mdi:timer-sand",
    ),
    _flag(
        "vhp",
        "Failure_Override",
        "override_actief",
        "Override actief",
        None,
        diagnostic=True,
        icon="mdi:hand-back-right",
    ),
    _flag("vhp", "O_CmpF", "compressor_fout", "Compressor fout", "problem"),
    _flag("vhp", "O_PmpF", "cv_pomp_fout", "CV-pomp fout", "problem"),
    _flag("vhp", "O_FanF", "ventilator_fout", "Ventilator fout", "problem"),
    _flag(
        "vhp", "I_Available", "wp_beschikbaar", "WP beschikbaar", None, diagnostic=True
    ),
    _raw("vhp", "State", "wp_status", "WP status", icon="mdi:state-machine"),
    # Not a temperature (as the YAML assumed): on our unit it equals
    # memory.HPAirflow and fan_ctrl.I_AirflowSetpoint (150), i.e. the airflow
    # setpoint while the heat pump runs.
    FieldSpec(
        "vhp",
        "I_Setpoint",
        "luchtdebiet_setpoint",
        "Luchtdebiet setpoint",
        unit="m³/h",
        device_class="volume_flow_rate",
        state_class="measurement",
        diagnostic=True,
    ),
    _raw("vhp", "I_Level", "wp_level", "WP level", enabled=False),
    _raw(
        "vhp",
        "S_PreDemandWaitM",
        "wachttijd_voor",
        "Wachttijd voor vraag",
        unit="min",
        enabled=False,
    ),
    _raw(
        "vhp",
        "S_PostDemandWaitM",
        "wachttijd_na",
        "Wachttijd na vraag",
        unit="min",
        enabled=False,
    ),
    # --- opentherm: thermostat <-> boiler <-> heat pump -----------------------
    _temp(
        "opentherm",
        "S_RoomTemperature",
        "kamer_temp_ot",
        "Kamer (OpenTherm)",
        enabled=False,
    ),
    _temp(
        "opentherm",
        "S_RoomSetpoint",
        "kamer_setpoint_ot",
        "Kamer setpoint (OpenTherm)",
        enabled=False,
    ),
    _temp(
        "opentherm",
        "S_ControlSetpoint",
        "ot_setpoint_temp",
        "Aanvoer setpoint (OpenTherm)",
        enabled=False,
    ),
    # Not the boiler flame: without an OpenTherm boiler this mirrors the
    # Modul-AIR's own boiler relay (or "flow heater on"), per gokhan66. On our
    # unit it goes to 1 a few minutes after a start while the real boiler
    # flame (OTGW) stays off.
    _flag(
        "opentherm",
        "D_FlameStatus",
        "ot_vlam",
        "Ketelrelais Modul-AIR",
        None,
        icon="mdi:water-boiler",
    ),
    _flag(
        "opentherm",
        "S_ChEnable",
        "ot_cv_vraag",
        "CV-vraag (OpenTherm)",
        None,
        enabled=False,
    ),
    # Build 2080 dropped D_VhpRunning, D_VhpBlocked, D_CmpRunningHour,
    # D_BoilerRunningHour, D_UsedEnergyWh and D_GeneratedeEnergyMJ (see REMOVED).
    FieldSpec(
        "opentherm",
        "D_CompHours",
        "compressor_draaiuren",
        "Compressor draaiuren",
        unit="h",
        device_class="duration",
        state_class="total_increasing",
        diagnostic=True,
    ),
    FieldSpec(
        "opentherm",
        "D_PumpHours",
        "cv_pomp_draaiuren",
        "CV-pomp draaiuren",
        unit="h",
        device_class="duration",
        state_class="total_increasing",
        diagnostic=True,
    ),
    _raw(
        "opentherm",
        "D_PumpStarts",
        "cv_pomp_starts",
        "CV-pomp starts",
        state_class="total_increasing",
        enabled=False,
    ),
    # Days until the filter is due (91 on the display on 22-11, 83 on 30-11).
    FieldSpec(
        "opentherm",
        "D_Filter",
        "filter_dagen",
        "Filter vervangen over",
        unit="d",
        device_class="duration",
        state_class="measurement",
        icon="mdi:air-filter",
    ),
    _flag(
        "opentherm", "D_FaultIndication", "ot_storing", "Storing (OpenTherm)", "problem"
    ),
    _flag("opentherm", "D_LowPressure", "lage_waterdruk", "Lage waterdruk", "problem"),
    _flag("opentherm", "D_OverTemp", "oververhit", "Oververhitting", "problem"),
    _raw("opentherm", "D_FaultCode", "storingscode", "Storingscode", icon="mdi:alert"),
    _raw(
        "opentherm",
        "D_Failures",
        "aantal_storingen",
        "Aantal storingen",
        state_class="total_increasing",
    ),
    # --- device: lifetime energy counters ---------------------------------------
    # Joules, never reset (not on power loss either); present in 1952 as well.
    # Heat (Qvhp) is a firmware model (a table on evaporator and supply
    # temperature), not a measurement, so a COP from it is a model COP. The
    # electricity side tracks a plug meter within ~4 % (2-9 Dec 2026).
    FieldSpec(
        "device",
        "Qvhp",
        "warmte_totaal",
        "Warmte opgewekt",
        unit="kWh",
        device_class="energy",
        state_class="total_increasing",
        divisor=JOULE_PER_KWH,
        precision=1,
    ),
    FieldSpec(
        "device",
        E_TOTAL,
        "stroom_totaal",
        "Stroom verbruikt",
        unit="kWh",
        device_class="energy",
        state_class="total_increasing",
        divisor=JOULE_PER_KWH,
        precision=2,
    ),
    _energy("Ecmp", "stroom_compressor", "Stroom compressor"),
    _energy("Epmp", "stroom_cv_pomp", "Stroom CV-pomp"),
    _energy("Efan", "stroom_ventilator", "Stroom ventilator"),
    # --- heat_demand -----------------------------------------------------------
    _raw(
        "heat_demand",
        "O_HD",
        "warmtevraag",
        "Warmtevraag",
        diagnostic=False,
        icon="mdi:fire",
    ),
    _raw("heat_demand", "O_HD_Out", "warmtevraag_uit", "Warmtevraag uit"),
    _raw("heat_demand", "O_HD_Status", "warmtevraag_status", "Warmtevraag status"),
    # --- power_pulse: pump's own pulse-based meter -----------------------------
    # S0 input at 52 J per pulse, RAM only (resets on power loss). On our unit
    # it reads ~33 % above a plug meter, also over whole days, so diagnostic.
    FieldSpec(
        "power_pulse",
        "O_Power",
        "vermogen",
        "Vermogen (pomp)",
        unit="W",
        device_class="power",
        state_class="measurement",
        diagnostic=True,
    ),
    FieldSpec(
        "power_pulse",
        "O_Energy",
        "energie_puls",
        "Energie (pomp)",
        unit="Wh",
        device_class="energy",
        state_class="total_increasing",
        diagnostic=True,
    ),
    # --- fan_ctrl --------------------------------------------------------------
    # fan_ctrl.O_Speed is left out: it equals vhp.O_FanPwm (423), so it is the
    # PWM duty in per mille, not rpm as the YAML assumed.
    _raw("fan_ctrl", "O_UsedSetpoint", "ventilator_setpoint", "Ventilator setpoint"),
    FieldSpec(
        "fan_ctrl",
        "I_Airflow",
        "ventilator_luchtdebiet",
        "Ventilator luchtdebiet",
        unit="m³/h",
        device_class="volume_flow_rate",
        state_class="measurement",
        diagnostic=True,
    ),
    # --- sdp: differential pressure sensor -------------------------------------
    # Scale unknown (1152 at 110 m³/h; 0.1 Pa would give a plausible 115 Pa).
    _raw(
        "sdp",
        "O_Pressure",
        "drukverschil",
        "Drukverschil (ruw)",
        state_class="measurement",
    ),
    FieldSpec(
        "sdp",
        "O_Airflow",
        "sdp_luchtdebiet",
        "Luchtdebiet (drukverschil)",
        unit="m³/h",
        device_class="volume_flow_rate",
        state_class="measurement",
        diagnostic=True,
    ),
    # --- thermostat: on/off thermostat contact ---------------------------------
    _flag("thermostat", "O_Demand", "thermostaat_vraag", "Thermostaat vraag", "heat"),
    _raw("thermostat", "State", "thermostaat_status", "Thermostaat status"),
    # --- system_check ----------------------------------------------------------
    _flag("system_check", "D_TooHot", "te_heet", "Te heet", "problem"),
    # --- memory: settings, read with ^get on a slow schedule (SLOW_FIELDS) ------
    _raw(
        "memory",
        "ControlType",
        "regeling",
        "Regeling (0 = OT-thermostaat, 1 = aan/uit-contact)",
        icon="mdi:thermostat",
    ),
    _flag(
        "memory",
        "UserVHPOn",
        "wp_vrijgegeven",
        "WP vrijgegeven (gebruiker)",
        None,
        diagnostic=True,
    ),
)

# Settings that change rarely: read one by one with ^get at startup and then
# every SLOW_INTERVAL seconds, published as the group's state.
SLOW_INTERVAL = 3600
SLOW_FIELDS: tuple[tuple[str, str], ...] = (
    ("memory", "ControlType"),
    ("memory", "UserVHPOn"),
)
SLOW_GROUPS: tuple[str, ...] = tuple(dict.fromkeys(g for g, _ in SLOW_FIELDS))

BY_GROUP: dict[str, dict[str, FieldSpec]] = {}
for _spec in FIELDS:
    BY_GROUP.setdefault(_spec.group, {})[_spec.field] = _spec

# Components published by earlier versions that firmware 2080 no longer
# feeds. At startup the bridge first sends them with only the platform key
# (Home Assistant then deletes the entity) and then the normal payload without
# them, as the MQTT device-discovery docs describe.
REMOVED: tuple[tuple[str, str], ...] = (
    ("binary_sensor", "cv_modulair_opentherm_d_vhprunning"),
    ("binary_sensor", "cv_modulair_opentherm_d_vhpblocked"),
    ("sensor", "cv_modulair_opentherm_d_cmprunninghour"),
    ("sensor", "cv_modulair_opentherm_d_boilerrunninghour"),
    ("sensor", "cv_modulair_opentherm_d_usedenergywh"),
    ("sensor", "cv_modulair_opentherm_d_generatedeenergymj"),
    # 0.3.0: the 0/1 "storing" became a bit field plus derived flags.
    ("binary_sensor", "cv_modulair_vhp_failure"),
)


def _add_derived(group: str, raw: dict[str, Value]) -> dict[str, Value]:
    if group == "device":
        parts = [raw.get(name) for name in E_TOTAL_PARTS]
        if all(isinstance(p, int) for p in parts):
            return {**raw, E_TOTAL: sum(parts)}  # type: ignore[arg-type]
    if group == "vhp":
        bits = raw.get("Failure")
        if isinstance(bits, int):
            return {
                **raw,
                **{
                    name: int(bool(bits & mask))
                    for name, mask in FAILURE_DERIVED.items()
                },
            }
    return raw


def convert_group(group: str, raw: dict[str, Value]) -> dict[str, Value | None]:
    """Scale known fields; pass unknown fields through unchanged."""
    specs = BY_GROUP.get(group, {})
    return {
        name: specs[name].convert(value) if name in specs else value
        for name, value in _add_derived(group, raw).items()
    }
