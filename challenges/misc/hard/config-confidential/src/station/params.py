
from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass, field


NO_ERROR = "NO ERROR"
ERR_ARG_NOT_VALID = "ERROR: argument not valid"
ERR_OUT_OF_RANGE = "ERROR: out of range"
ERR_READ_ONLY = "ERROR: read-only"
ERR_READ_ONLY_CONDITIONAL = "ERROR: read-only (conditional on another parameter)"
ERR_NO_SUCH_ITEM = "ERROR: no such item"


READ_ONLY = "ReadOnly"
WRITE_ONLY = "WriteOnly"
READ_WRITE = "ReadWrite"
HIDDEN = "Hidden"

ROLE_GUEST = "visitor"
ROLE_SERVICE = "service"
ROLE_ADMIN = "admin"
ROLES = (ROLE_GUEST, ROLE_SERVICE, ROLE_ADMIN)

CONFIG_ROLES = (ROLE_SERVICE, ROLE_ADMIN)


UNLOCK_ID = 604

INJECT_ID = 1337

NETROUTE_SCRIPT = os.environ.get(
    "NETROUTE_SCRIPT", "/usr/libexec/station/netroute-init.sh"
)


STALE_DOC_MAX_ID = 599

_FORBIDDEN = ";|&`\n\r\t\v\f <>\"'\\"

_STRICT_STRING = re.compile(r"[A-Za-z0-9._:@/+-]*\Z")

_LOOSE_STRING = re.compile(r"[A-Za-z0-9._-]+")

_STRICT_MAX_LEN = 64
_LOOSE_MAX_LEN = 20


@dataclass
class Param:
    pid: int
    name: str
    ptype: str
    default: str
    lo: int | None = None
    hi: int | None = None
    choices: tuple[str, ...] = ()
    writable: bool = True
    service_mut: str = READ_WRITE
    admin_mut: str = READ_WRITE
    strict: bool = True
    documented: bool = False
    value: str = field(default="", init=False)

    def __post_init__(self) -> None:
        self.value = self.default

    def mutability(self, role: str) -> str:
        if role == ROLE_ADMIN:
            return self.admin_mut
        if role == ROLE_SERVICE:
            return self.service_mut
        return HIDDEN

    @property
    def max_length(self) -> int | None:
        if self.ptype != "string":
            return None
        return _STRICT_MAX_LEN if self.strict else _LOOSE_MAX_LEN

    def readable_by(self, role: str) -> bool:
        return self.mutability(role) in (READ_ONLY, READ_WRITE)

    def validate(self, raw: str) -> str:
        if self.ptype == "int":
            try:
                n = int(raw, 10)
            except ValueError:
                return ERR_ARG_NOT_VALID
            if self.lo is not None and n < self.lo:
                return ERR_OUT_OF_RANGE
            if self.hi is not None and n > self.hi:
                return ERR_OUT_OF_RANGE
            return NO_ERROR

        if self.ptype == "bool":
            return NO_ERROR if raw in ("0", "1") else ERR_ARG_NOT_VALID

        if self.ptype == "enum":
            return NO_ERROR if raw in self.choices else ERR_ARG_NOT_VALID

        if any(c in _FORBIDDEN for c in raw):
            return ERR_ARG_NOT_VALID
        if len(raw) > (self.max_length or 0):
            return ERR_OUT_OF_RANGE
        if self.strict:
            return NO_ERROR if _STRICT_STRING.match(raw) else ERR_ARG_NOT_VALID
        return NO_ERROR if _LOOSE_STRING.match(raw) else ERR_ARG_NOT_VALID


def _p(
    pid: int,
    name: str,
    ptype: str,
    default: str,
    *,
    lo: int | None = None,
    hi: int | None = None,
    choices: tuple[str, ...] = (),
    writable: bool = True,
    service_mut: str = READ_WRITE,
    admin_mut: str = READ_WRITE,
    strict: bool = True,
    documented: bool = True,
) -> Param:
    return Param(
        pid=pid,
        name=name,
        ptype=ptype,
        default=default,
        lo=lo,
        hi=hi,
        choices=choices,
        writable=writable,
        service_mut=service_mut,
        admin_mut=admin_mut,
        strict=strict,
        documented=documented,
    )


_CORE: list[Param] = [
    _p(1, "HeartbeatInterval", "int", "1800", lo=0, hi=86400, service_mut=READ_ONLY),
    _p(2, "MeterValueSampleInterval", "int", "60", lo=0, hi=86400, service_mut=READ_ONLY),
    _p(3, "ClockAlignedDataInterval", "int", "900", lo=0, hi=86400, service_mut=READ_ONLY),
    _p(4, "ConnectionTimeOut", "int", "120", lo=0, hi=3600, service_mut=READ_WRITE),
    _p(5, "NumberOfConnectors", "int", "2", lo=1, hi=8, writable=False, service_mut=READ_ONLY),
    _p(6, "ResetRetries", "int", "3", lo=0, hi=10, service_mut=READ_WRITE),
    _p(7, "MinimumStatusDuration", "int", "5", lo=0, hi=600, service_mut=READ_WRITE),
    _p(8, "BlinkRepeat", "int", "3", lo=0, hi=20, service_mut=READ_WRITE),
    _p(9, "LightIntensity", "int", "80", lo=0, hi=100, service_mut=READ_WRITE),
    _p(10, "TransactionMessageAttempts", "int", "3", lo=1, hi=10, service_mut=READ_WRITE),
    _p(11, "TransactionMessageRetryInterval", "int", "60", lo=0, hi=3600, service_mut=READ_WRITE),
    _p(12, "GetConfigurationMaxKeys", "int", "200", lo=1, hi=1000, writable=False, service_mut=READ_ONLY),
    _p(20, "AuthorizeRemoteTxRequests", "bool", "1", service_mut=READ_ONLY),
    _p(21, "LocalAuthorizeOffline", "bool", "1", service_mut=READ_WRITE),
    _p(22, "LocalPreAuthorize", "bool", "0", service_mut=READ_WRITE),
    _p(23, "AuthorizationCacheEnabled", "bool", "1", service_mut=READ_WRITE),
    _p(24, "LocalAuthListEnabled", "bool", "1", service_mut=READ_WRITE),
    _p(25, "StopTransactionOnEVSideDisconnect", "bool", "1", service_mut=READ_ONLY),
    _p(26, "StopTransactionOnInvalidId", "bool", "1", service_mut=READ_ONLY),
    _p(27, "UnlockConnectorOnEVSideDisconnect", "bool", "1", service_mut=READ_ONLY),
    _p(28, "AllowOfflineTxForUnknownId", "bool", "0", service_mut=READ_WRITE),
    _p(29, "ReserveConnectorZeroSupported", "bool", "0", writable=False, service_mut=READ_ONLY),
    _p(44, "ChargePointSerialNumber", "string", "SN-2631-04417", writable=False, service_mut=READ_ONLY),
    _p(451, "ChargePointModel", "string", "HYC400", writable=False, service_mut=READ_ONLY),
    _p(46, "ChargeBoxSerialNumber", "string", "SN-2631-04417", writable=False, service_mut=READ_ONLY),
    _p(453, "ChargePointVendor", "string", "alpitronic", writable=False, service_mut=READ_ONLY),
    _p(454, "FirmwareVersion", "string", "3.1.0", writable=False, service_mut=READ_ONLY),
    _p(455, "MeterSerialNumber", "string", "MTR-0046610082", writable=False, service_mut=READ_ONLY),
    _p(456, "MeterType", "string", "MTR-3P-100A", writable=False, service_mut=READ_ONLY),
    _p(457, "TimeZone", "enum", "UTC", choices=("UTC", "Europe/Rome", "Europe/Berlin", "Europe/Madrid"), service_mut=READ_WRITE),
    _p(
        458,
        "ActiveOcppVersion",
        "enum",
        "ocpp1.6",
        choices=("ocpp1.6", "ocpp2.0.1"),
        service_mut=READ_ONLY,
    ),
    _p(
        200,
        "ChargingStrategy",
        "enum",
        "FCFS",
        choices=("FCFS", "EQUAL", "PRIORITY"),
        service_mut=READ_WRITE,
    ),
    _p(201, "MaxGridPower", "int", "400000", lo=0, hi=1000000, service_mut=READ_ONLY),
    _p(202, "GridFallbackPower", "int", "50000", lo=0, hi=1000000, service_mut=READ_WRITE),
    _p(203, "GridFallbackTimeout", "int", "30", lo=0, hi=3600, service_mut=READ_WRITE),
    _p(210, "UiPrimaryLanguage", "enum", "English", choices=("English", "Deutsch", "Italiano", "Francais"), service_mut=READ_WRITE),
    _p(211, "UiSecondaryLanguage", "enum", "Deutsch", choices=("English", "Deutsch", "Italiano", "Francais"), service_mut=READ_WRITE),
    _p(212, "UiSlideSeconds", "int", "8", lo=1, hi=120, service_mut=READ_WRITE),
    _p(213, "UiShowPower", "bool", "1", service_mut=READ_WRITE),
    _p(214, "UiShowTimeRemaining", "bool", "1", service_mut=READ_WRITE),
    _p(215, "KioskModeEnabled", "bool", "1", service_mut=READ_ONLY),
]


_SERVICE_ONLY: list[Param] = [
    _p(491, "ICCID", "string", ""),
    _p(492, "IMSI", "string", ""),
    _p(493, "ChargePointIdentity", "string", "SN263104417"),
    _p(494, "WebSocketUrl", "string", "wss://csms.internal.example/ocpp"),
    _p(495, "MessageBusType", "enum", "relay", choices=("relay", "local")),
    _p(100, "LogRetentionDays", "int", "30", lo=1, hi=3650),
    _p(496, "WebSocketUsername", "string", "SN263104417"),
    _p(497, "WebSocketPassword", "string", "", service_mut=WRITE_ONLY,
       admin_mut=WRITE_ONLY),
    _p(498, "AuthorizationKey", "string", "", service_mut=WRITE_ONLY,
       admin_mut=WRITE_ONLY),
    _p(499, "SecurityProfile", "int", "0", lo=0, hi=3),
    _p(500, "ChargePointModelOverride", "string", ""),
    _p(145, "StopChargingWhenDoorOpens", "bool", "1"),
    _p(501, "GiroEEnabled", "bool", "0"),
    _p(511, "NfcWalletAppleEnabled", "bool", "0"),
    _p(512, "NfcWalletAndroidEnabled", "bool", "0"),
    _p(528, "ReceiptBackend", "enum", "Disabled", choices=("Disabled", "PayLedger", "ReceiptBox")),
    _p(557, "UiWebEnabled", "bool", "1"),
    _p(565, "NfcLfTagList", "string", "LF_TYPE_A"),
    _p(566, "NfcHfTagList", "string", "HF_TYPE_A"),
    _p(581, "TerminalOnVlan", "bool", "0"),
    _p(582, "TerminalStatusInterval", "int", "300", lo=0, hi=86400),
    _p(656, "NfcCardSchemeEnabled", "bool", "0"),
    _p(662, "IncludeContractCertificate", "bool", "0"),
    _p(580, "TerminalSubnet", "string", "192.168.2.0/24"),
    _p(629, "TerminalGateway", "string", "192.168.2.1"),
    _p(659, "TerminalEgressAllowList", "string", "none"),
    _p(613, "NtpServer", "string", "ntp.internal.example"),
    _p(620, "DnsPrimary", "string", "10.42.7.1"),
    _p(627, "SyslogTarget", "string", "syslog.internal.example:514"),
    _p(634, "VpnPeerHost", "string", "vpn.internal.example"),
    _p(641, "RouteTableName", "string", "terminal"),
    _p(UNLOCK_ID, "TerminalRouteMode", "int", "0", lo=0, hi=3),
    _p(INJECT_ID, "TerminalRouteSuffix", "string", "eth0.2", writable=False, strict=False),
]


_SUBSYS = (
    "SmartCharging", "Meter", "Connector", "Grid", "Modem", "Terminal", "Nfc", "Ui",
    "Log", "Ocpp", "Stack", "Cooler", "Isolation", "Session", "Tariff", "Receipt",
    "Interlock", "Contactor", "Hvdc", "Dispenser", "Hyperunit", "Vpn", "Dns",
    "Sim", "Ethernet", "Diag", "Firmware", "Display", "Ambient", "Watchdog",
)
_ASPECT = (
    "Enabled", "Timeout", "Interval", "MaxLength", "Mode", "Retries", "Threshold",
    "Limit", "Offset", "Port", "Address", "Prefix", "Suffix", "Level", "Count",
    "Margin", "Window", "Delay", "Factor", "Scale", "Profile", "Slot", "Group",
    "Policy", "Version", "Channel", "Source", "Target",
)


def _one_filler(pid: int) -> Param:
    h = (pid * 2654435761) & 0xFFFFFFFF
    subsys = _SUBSYS[h % len(_SUBSYS)]
    aspect = _ASPECT[(h >> 8) % len(_ASPECT)]
    name = f"{subsys}{aspect}"
    kind = (h >> 16) % 10
    if kind < 5:
        lo, hi = 0, (10, 100, 1000, 3600, 86400)[(h >> 20) % 5]
        param = _p(pid, name, "int", str(min(hi, 1 + (h % 60))), lo=lo, hi=hi)
    elif kind < 7:
        param = _p(pid, name, "bool", str((h >> 24) & 1))
    elif kind < 8:
        param = _p(pid, name, "enum", "Auto",
                   choices=("Auto", "Manual", "Off", "Legacy"))
    else:
        param = _p(pid, name, "string", f"{subsys.lower()}-default")
    if (h >> 28) % 7 == 0:
        param.writable = False
        param.service_mut = READ_ONLY
        param.admin_mut = READ_ONLY
    return param


UNDOCUMENTED_TARGET = 12


def _filler() -> list[Param]:
    out: list[Param] = []
    taken = {q.pid for q in _CORE + _SERVICE_ONLY}

    pid = 0
    while len(out) + len(taken) < 350:
        pid += 1
        if pid > STALE_DOC_MAX_ID:
            break
        if pid in taken:
            continue
        out.append(_one_filler(pid))

    above = sum(1 for q in _CORE + _SERVICE_ONLY if q.pid > STALE_DOC_MAX_ID)
    pid = STALE_DOC_MAX_ID
    while above + sum(1 for q in out if q.pid > STALE_DOC_MAX_ID) < UNDOCUMENTED_TARGET:
        pid += 7
        if pid >= INJECT_ID:
            break
        if pid in taken:
            continue
        out.append(_one_filler(pid))

    return out


def build_table() -> dict[int, Param]:
    table: dict[int, Param] = {}
    for p in _CORE + _SERVICE_ONLY + _filler():
        table[p.pid] = copy.copy(p)
    return table


def stale_doc_entries(table: dict[int, Param]) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for pid in sorted(table):
        if pid > STALE_DOC_MAX_ID:
            continue
        p = table[pid]
        entry: dict[str, object] = {"title": p.name, "type": p.ptype}
        if p.ptype == "enum":
            entry["options"] = list(p.choices)
        if p.ptype == "int":
            entry["min"], entry["max"] = p.lo, p.hi
        out[str(pid)] = entry
    return out
