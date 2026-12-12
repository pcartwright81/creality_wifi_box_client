"""The info object for the wifi box."""

import re
from typing import Annotated, TypeAlias

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, SecretStr
from pydantic_core import PydanticCustomError

_ASCII_INT_RE = re.compile(r"^[+-]?[0-9]{1,32}\Z")


def _reject_bool(v: object) -> object:
    """Reject booleans before Pydantic numeric coercion."""
    if isinstance(v, bool):
        err_type = "bool_not_allowed"
        err_msg = "Expected a numeric value, got bool"
        raise PydanticCustomError(err_type, err_msg)
    return v


def _parse_empty_string_int(v: object) -> int:
    """Normalize empty or null values to 0 and validate bounded ASCII integer fields."""
    if v is None:
        return 0
    if isinstance(v, bool):
        err_type = "int_type"
        err_msg = "Expected integer, got bool"
        raise PydanticCustomError(err_type, err_msg)
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        stripped = v.strip()
        if not stripped:
            return 0
        if not _ASCII_INT_RE.match(stripped):
            err_type = "int_parsing"
            err_msg = "Input should be a valid integer"
            raise PydanticCustomError(err_type, err_msg)
        return int(stripped)
    err_type = "int_type"
    err_msg = "Expected int or str, got {got_type}"
    raise PydanticCustomError(err_type, err_msg, {"got_type": type(v).__name__})


_IntField: TypeAlias = Annotated[int, BeforeValidator(_reject_bool)]
_FloatField: TypeAlias = Annotated[float, BeforeValidator(_reject_bool)]
_EmptyToZeroIntField: TypeAlias = Annotated[int, BeforeValidator(_parse_empty_string_int)]


class BoxInfo(BaseModel):
    """The class to hold the box information."""

    model_config = ConfigDict(
        populate_by_name=True,
        extra="ignore",
        allow_inf_nan=False,
    )

    opt: str = ""
    fname: str = ""
    function: str = ""
    wanmode: str = ""
    wanphy_link: _IntField = 0
    link_status: _IntField = 0
    wanip: str = ""
    ssid: str = ""
    channel: _IntField = 0
    security: _IntField = 0
    wifipasswd: SecretStr = Field(default=SecretStr(""))
    apclissid: str = ""
    apclimac: str = ""
    iot_type: str = ""
    connect: _IntField = 0
    model: str = ""
    fan: _IntField = 0
    nozzle_temp: _FloatField = Field(default=0.0, validation_alias="nozzleTemp", serialization_alias="nozzleTemp")
    bed_temp: _FloatField = Field(default=0.0, validation_alias="bedTemp", serialization_alias="bedTemp")
    the_1_st_nozzle_temp: _FloatField = Field(
        default=0.0,
        validation_alias="_1st_nozzleTemp",
        serialization_alias="_1st_nozzleTemp",
    )
    the_2_nd_nozzle_temp: _FloatField = Field(
        default=0.0,
        validation_alias="_2nd_nozzleTemp",
        serialization_alias="_2nd_nozzleTemp",
    )
    chamber_temp: _FloatField = Field(default=0.0, validation_alias="chamberTemp", serialization_alias="chamberTemp")
    nozzle_temp2: _FloatField = Field(default=0.0, validation_alias="nozzleTemp2", serialization_alias="nozzleTemp2")
    bed_temp2: _FloatField = Field(default=0.0, validation_alias="bedTemp2", serialization_alias="bedTemp2")
    the_1_st_nozzle_temp2: _FloatField = Field(
        default=0.0,
        validation_alias="_1st_nozzleTemp2",
        serialization_alias="_1st_nozzleTemp2",
    )
    the_2_nd_nozzle_temp2: _FloatField = Field(
        default=0.0,
        validation_alias="_2nd_nozzleTemp2",
        serialization_alias="_2nd_nozzleTemp2",
    )
    chamber_temp2: _FloatField = Field(default=0.0, validation_alias="chamberTemp2", serialization_alias="chamberTemp2")
    print_name: str = Field(default="", validation_alias="print", serialization_alias="print")
    print_progress: _IntField = Field(default=0, validation_alias="printProgress", serialization_alias="printProgress")
    stop: _IntField = 0
    print_start_time: _EmptyToZeroIntField = Field(
        default=0,
        validation_alias="printStartTime",
        serialization_alias="printStartTime",
    )
    state: _IntField = 0
    err: _IntField = 0
    box_version: str = Field(default="", validation_alias="boxVersion", serialization_alias="boxVersion")
    upgrade: str = ""
    upgrade_status: _IntField = Field(default=0, validation_alias="upgradeStatus", serialization_alias="upgradeStatus")
    tf_card: _IntField = Field(default=0, validation_alias="tfCard", serialization_alias="tfCard")
    d_progress: _IntField = Field(default=0, validation_alias="dProgress", serialization_alias="dProgress")
    layer: _IntField = 0
    pause: _IntField = 0
    reboot: _IntField = 0
    video: _IntField = 0
    did_string: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="DIDString",
        serialization_alias="DIDString",
    )
    api_license: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="APILicense",
        serialization_alias="APILicense",
    )
    init_string: SecretStr = Field(
        default=SecretStr(""),
        validation_alias="InitString",
        serialization_alias="InitString",
    )
    printed_times: _IntField = Field(default=0, validation_alias="printedTimes", serialization_alias="printedTimes")
    times_left_to_print: _IntField = Field(
        default=0,
        validation_alias="timesLeftToPrint",
        serialization_alias="timesLeftToPrint",
    )
    owner_id: str = Field(default="", validation_alias="ownerId", serialization_alias="ownerId")
    cur_feedrate_pct: _IntField = Field(
        default=0,
        validation_alias="curFeedratePct",
        serialization_alias="curFeedratePct",
    )
    cur_position: str = Field(default="", validation_alias="curPosition", serialization_alias="curPosition")
    autohome: _IntField = 0
    repo_plr_status: _IntField = Field(default=0, validation_alias="repoPlrStatus", serialization_alias="repoPlrStatus")
    model_version: str = Field(default="", validation_alias="modelVersion", serialization_alias="modelVersion")
    mcu_is_print: _IntField = 0
    print_left_time: _IntField = Field(default=0, validation_alias="printLeftTime", serialization_alias="printLeftTime")
    print_job_time: _IntField = Field(default=0, validation_alias="printJobTime", serialization_alias="printJobTime")
    net_ip: str = Field(default="", validation_alias="netIP", serialization_alias="netIP")
    filament_type: str = Field(default="", validation_alias="FilamentType", serialization_alias="FilamentType")
    consumables_len: _EmptyToZeroIntField = Field(
        default=0,
        validation_alias="ConsumablesLen",
        serialization_alias="ConsumablesLen",
    )
    total_layer: _IntField = Field(default=0, validation_alias="TotalLayer", serialization_alias="TotalLayer")
    led_state: _IntField = 0
    error: _IntField = 0

    @property
    def has_error(self) -> bool:
        """Return True when the device reported a non-zero error code."""
        return self.error != 0
