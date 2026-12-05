"""The info object for the wifi box."""

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_core import PydanticCustomError


class BoxInfo(BaseModel):
    """The class to hold the box information."""

    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    opt: str = ""
    fname: str = ""
    function: str = ""
    wanmode: str = ""
    wanphy_link: int = 0
    link_status: int = 0
    wanip: str = ""
    ssid: str = ""
    channel: int = 0
    security: int = 0
    wifipasswd: SecretStr = Field(default=SecretStr(""))
    apclissid: str = ""
    apclimac: str = ""
    iot_type: str = ""
    connect: int = 0
    model: str = ""
    fan: int = 0
    nozzle_temp: float = Field(default=0.0, alias="nozzleTemp")
    bed_temp: float = Field(default=0.0, alias="bedTemp")
    the_1_st_nozzle_temp: float = Field(default=0.0, alias="_1st_nozzleTemp")
    the_2_nd_nozzle_temp: float = Field(default=0.0, alias="_2nd_nozzleTemp")
    chamber_temp: float = Field(default=0.0, alias="chamberTemp")
    nozzle_temp2: float = Field(default=0.0, alias="nozzleTemp2")
    bed_temp2: float = Field(default=0.0, alias="bedTemp2")
    the_1_st_nozzle_temp2: float = Field(default=0.0, alias="_1st_nozzleTemp2")
    the_2_nd_nozzle_temp2: float = Field(default=0.0, alias="_2nd_nozzleTemp2")
    chamber_temp2: float = Field(default=0.0, alias="chamberTemp2")
    print_name: str = Field(default="", alias="print")
    print_progress: int = Field(default=0, alias="printProgress")
    stop: int = 0
    print_start_time: int = Field(default=0, alias="printStartTime")
    state: int = 0
    err: int = 0
    box_version: str = Field(default="", alias="boxVersion")
    upgrade: str = ""
    upgrade_status: int = Field(default=0, alias="upgradeStatus")
    tf_card: int = Field(default=0, alias="tfCard")
    d_progress: int = Field(default=0, alias="dProgress")
    layer: int = 0
    pause: int = 0
    reboot: int = 0
    video: int = 0
    did_string: SecretStr = Field(default=SecretStr(""), alias="DIDString")
    api_license: SecretStr = Field(default=SecretStr(""), alias="APILicense")
    init_string: SecretStr = Field(default=SecretStr(""), alias="InitString")
    printed_times: int = Field(default=0, alias="printedTimes")
    times_left_to_print: int = Field(default=0, alias="timesLeftToPrint")
    owner_id: str = Field(default="", alias="ownerId")
    cur_feedrate_pct: int = Field(default=0, alias="curFeedratePct")
    cur_position: str = Field(default="", alias="curPosition")
    autohome: int = 0
    repo_plr_status: int = Field(default=0, alias="repoPlrStatus")
    model_version: str = Field(default="", alias="modelVersion")
    mcu_is_print: int = 0
    print_left_time: int = Field(default=0, alias="printLeftTime")
    print_job_time: int = Field(default=0, alias="printJobTime")
    net_ip: str = Field(default="", alias="netIP")
    filament_type: str = Field(default="", alias="FilamentType")
    consumables_len: int = Field(default=0, alias="ConsumablesLen")
    total_layer: int = Field(default=0, alias="TotalLayer")
    led_state: int = 0
    error: int = 0

    @property
    def has_error(self) -> bool:
        """Return True when the device reported a non-zero error code."""
        return self.error != 0

    @field_validator(
        "consumables_len",
        "print_start_time",
        mode="before",
    )
    @classmethod
    def parse_empty_string_int(cls, v: object) -> int:
        """Normalize empty or null values to 0 and validate integer fields."""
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
            return int(stripped)
        err_type = "int_type"
        err_msg = "Expected int or str, got {got_type}"
        raise PydanticCustomError(err_type, err_msg, {"got_type": type(v).__name__})
