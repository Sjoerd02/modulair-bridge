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

    @property
    def unique_id(self) -> str:
        return f"{ENTITY_PREFIX}_{self.group}_{self.field.lower()}"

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
    _flag("vhp", "Failure", "storing", "Storing", "problem"),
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
    # Not the boiler flame: on build 2080 this is the pump's own OT slave status.
    # It goes to 1 a few minutes after the compressor starts delivering heat
    # (checked against the boiler's OTGW on 30-11-2026).
    _flag(
        "opentherm", "D_FlameStatus", "ot_vlam", "WP levert warmte (OpenTherm)", "heat"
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
    # Joules, never reset (not on power loss either). Checked against the
    # old OT counters: +954 MJ heat and +61 kWh electricity over 8.5 days.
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
    FieldSpec(
        "power_pulse",
        "O_Power",
        "vermogen",
        "Vermogen (pomp)",
        unit="W",
        device_class="power",
        state_class="measurement",
    ),
    FieldSpec(
        "power_pulse",
        "O_Energy",
        "energie_puls",
        "Energie (pomp)",
        unit="Wh",
        device_class="energy",
        state_class="total_increasing",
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
)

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
)


def _add_derived(group: str, raw: dict[str, Value]) -> dict[str, Value]:
    if group != "device":
        return raw
    parts = [raw.get(name) for name in E_TOTAL_PARTS]
    if all(isinstance(p, int) for p in parts):
        return {**raw, E_TOTAL: sum(parts)}  # type: ignore[arg-type]
    return raw


def convert_group(group: str, raw: dict[str, Value]) -> dict[str, Value | None]:
    """Scale known fields; pass unknown fields through unchanged."""
    specs = BY_GROUP.get(group, {})
    return {
        name: specs[name].convert(value) if name in specs else value
        for name, value in _add_derived(group, raw).items()
    }
