
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import socket
import ssl
import sys
import threading
import time
import urllib.parse
from collections import OrderedDict
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from station import jose  # noqa: E402
from station import params as P  # noqa: E402


def _env_int(name: str, default: str) -> int:
    raw = os.environ.get(name, default)
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"webd: {name} is not an integer: {raw!r}") from exc


HTTPS_PORT = _env_int("HTTPS_PORT", "8443")
HTTP_PORT = _env_int("HTTP_PORT", "8080")
AGENT_SOCKET = os.environ.get("AGENT_SOCKET", "/run/station/agent.sock")
LOG_DIR = Path(os.environ.get("LOG_DIR", "/var/log/station"))
WWW_ROOT = Path(os.environ.get("WWW_ROOT", "/srv/www"))
HELPER_DIR = os.environ.get("HELPER_DIR", "tmp")


def _bind_host() -> str:
    return os.environ.get("BIND_HOST") or "::".replace("::", "0" * 7 + "0")


BIND_HOST = _bind_host()
TLS_CERT = os.environ.get("TLS_CERT", "/etc/station/tls/server.crt")
TLS_KEY = os.environ.get("TLS_KEY", "/etc/station/tls/server.key")
OPS_ACCESS_LOG = os.environ.get("OPS_ACCESS_LOG", "/var/log/station-access.log")

STATION_LOG_NAME = "station.log"

SERIAL = "SN-2631-04417"
SW_VERSION = "3.1.0"
SERVER_BANNER = "lighttpd/1.4.76"

ACCESS_TOKEN_TTL = 12 * 3600
REFRESH_TOKEN_TTL = 12 * 3600
JWT_ISSUER = "webd"

SIGNING_KEY = jose.generate_key()

_TABLE = P.build_table()


_SCRYPT_N = 4096


def _scrypt(password: str, salt: bytes) -> str:
    dk = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=8, p=1, dklen=32)
    return f"$scrypt$n={_SCRYPT_N},r=8,p=1${salt.hex().upper()}${dk.hex().upper()}"


def _load_users() -> dict[str, dict[str, str]]:
    visitor_pw = os.environ.get("VISITOR_PASSWORD", "Sr7-Field.Access!24")

    def sealed() -> str:
        return base64.b64encode(os.urandom(24)).decode()

    return {
        "visitor": {
            "hash": _scrypt(visitor_pw, hashlib.sha256(b"visitor-salt").digest()[:16]),
            "role": P.ROLE_GUEST,
        },
        "service": {
            "hash": _scrypt(os.environ.get("SERVICE_PASSWORD") or sealed(), os.urandom(16)),
            "role": P.ROLE_SERVICE,
        },
        "admin": {
            "hash": _scrypt(os.environ.get("ADMIN_PASSWORD") or sealed(), os.urandom(16)),
            "role": P.ROLE_ADMIN,
        },
    }


USERS = _load_users()


def check_password(username: str, password: str) -> str | None:
    user = USERS.get(username)
    if user is None:
        _scrypt(password, b"\x00" * 16)
        return None
    encoded = user["hash"]
    salt_hex = encoded.split("$", 4)[3]
    if hmac.compare_digest(_scrypt(password, bytes.fromhex(salt_hex)), encoded):
        return user["role"]
    if temporary_password_owner(password) == username:
        return user["role"]
    return None


RESET_STAGING = Path(os.environ.get("RESET_STAGING", "/run/station/pwreset.tmp"))
RESET_TTL = _env_int("RESET_TTL", "600")

DISPLAY_RENDER_SECONDS = float(os.environ.get("DISPLAY_RENDER_SECONDS", "0.12"))

RESET_DELIVERY = {
    "visitor": ("display", "the charger display"),
    "admin": ("sms", "+39 *** *** **41"),
}

_PENDING_RESETS: OrderedDict[str, tuple[str, float]] = OrderedDict()
MAX_PENDING_RESETS = 32768
_RESET_LOCK = threading.Lock()

_TEMP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"


def _temp_digest(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def temporary_password_owner(password: str) -> str | None:
    with _RESET_LOCK:
        entry = _PENDING_RESETS.get(_temp_digest(password))
    if entry is None or entry[1] < time.time():
        return None
    return entry[0]


def issue_temporary_password(username: str) -> str:
    temp = "-".join(
        "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(4)) for _ in range(3)
    )
    with _RESET_LOCK:
        now = time.time()
        _PENDING_RESETS[_temp_digest(temp)] = (username, now + RESET_TTL)
        while _PENDING_RESETS:
            oldest = next(iter(_PENDING_RESETS.values()))
            if len(_PENDING_RESETS) <= MAX_PENDING_RESETS and oldest[1] >= now:
                break
            _PENDING_RESETS.popitem(last=False)
    RESET_STAGING.write_text(temp + "\n", encoding="utf-8")
    return temp


def deliver_to_display() -> str:
    time.sleep(DISPLAY_RENDER_SECONDS)
    return RESET_STAGING.read_text(encoding="utf-8").strip()


def deliver_by_sms(number: str) -> None:
    RESET_STAGING.read_text(encoding="utf-8")
    ops_log(f"reset code handed to sms gateway for {number}")


def ops_log(line: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    try:
        with _ACCESS_LOCK, open(
            OPS_ACCESS_LOG, "a", encoding="utf-8", errors="replace"
        ) as fh:
            fh.write(f"[{stamp}] [webd] {line}\n")
    except OSError:
        pass


def make_token(claims: dict, ttl: int) -> str:
    body = dict(claims)
    body["iss"] = JWT_ISSUER
    try:
        body["exp"] = int(time.time()) + ttl
    except (TypeError, ValueError) as exc:
        raise SystemExit(f"webd: token ttl is not numeric: {ttl!r}") from exc
    return jose.sign(SIGNING_KEY, body)

def read_token(token: str) -> dict | None:
    claims = jose.verify(SIGNING_KEY, token)
    if claims is None:
        return None
    try:
        expires = float(claims.get("exp", 0))
    except (TypeError, ValueError):
        return None
    if claims.get("iss") != JWT_ISSUER or expires < time.time():
        return None
    return claims


CLEAR_COOKIES = [
    "refresh-token=; Secure; HttpOnly; Max-Age=0; Path=/; SameSite=Strict",
    "access-token=; Secure; HttpOnly; Max-Age=0; Path=/; SameSite=Strict",
]


REFRESH_WHITELIST: OrderedDict[str, None] = OrderedDict()
MAX_REFRESH_TOKENS = 8192


def whitelist_refresh(digest: str) -> None:
    REFRESH_WHITELIST[digest] = None
    REFRESH_WHITELIST.move_to_end(digest)
    while len(REFRESH_WHITELIST) > MAX_REFRESH_TOKENS:
        REFRESH_WHITELIST.popitem(last=False)


def agent(cmd: str, data: dict, session: str) -> dict:
    try:
        sock = socket.socket(socket.AF_UNIX)
        sock.settimeout(20)
        sock.connect(AGENT_SOCKET)
        envelope = {"cmd": cmd, "data": data, "session": session}
        sock.sendall((json.dumps(envelope) + "\n").encode())
        chunks = []
        while b"\n" not in b"".join(chunks):
            part = sock.recv(65536)
            if not part:
                break
            chunks.append(part)
        sock.close()
        return json.loads(b"".join(chunks).decode().strip())
    except (OSError, ValueError):
        return {"error": "ERROR: system agent unreachable", "output": ""}


_ACCESS_LOCK = threading.Lock()


def access_log(client: str, line: str, status: int, length: int, agent: str) -> None:
    stamp = time.strftime("%d/%b/%Y:%H:%M:%S +0000", time.gmtime())
    entry = f'{client} - - [{stamp}] "{line}" {status} {length} "-" "{agent}"\n'
    try:
        with _ACCESS_LOCK, open(
            OPS_ACCESS_LOG, "a", encoding="utf-8", errors="replace"
        ) as fh:
            fh.write(entry)
    except OSError:
        pass


BASE_CSS = """
:root{
  --bg:#0f0f0f; --panel:rgb(255 43 161 / 8%); --head:rgb(255 43 161 / 14%);
  --line:rgb(255 43 161 / 30%);
  --fg:#ffffff; --dim:#ff2ba1; --faint:rgb(255 43 161 / 70%);
  --ok:#32c5ff; --idle:#ff2ba1; --warn:#ffd865; --acc:#ff2ba1;
  --mono:"VT323","W95FA","DejaVu Sans Mono",Menlo,Consolas,monospace;
}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--dim);min-height:100vh;
  font:19px/1.2 var(--mono);
  text-shadow:0 0 2px rgb(255 43 161 / 50%),0 0 10px rgb(255 43 161 / 20%)}
body::before{content:" ";position:fixed;inset:0;z-index:20;pointer-events:none;opacity:.5;
  background:linear-gradient(rgba(18,16,16,0) 50%,rgba(0,0,0,.3) 50%),
    linear-gradient(90deg,rgba(255,0,0,.06),rgba(0,255,0,.02),rgba(0,0,255,.06));
  background-size:100% 2px,3px 100%}
a{color:var(--dim);text-decoration:underline;transition:color .15s ease}
a:hover,a:focus-visible{color:#fff}
@media(prefers-reduced-motion:reduce){*{transition-duration:.001ms!important}}
"""

PAGE_CSS = BASE_CSS + """

.topbar{display:flex;align-items:center;gap:12px;padding:10px 18px;
  background:var(--head);border-bottom:1px solid var(--line)}
.topbar .id{color:var(--fg);letter-spacing:.04em;font-size:24px;
  text-shadow:0 0 4px #ff2ba1,0 0 20px rgb(255 43 161 / 50%)}
.topbar .sub{color:var(--faint)}
.topbar .right{margin-left:auto;color:var(--dim)}

nav{display:flex;gap:2px;padding:0 12px;background:var(--panel);
  border-bottom:1px solid var(--line);overflow-x:auto}
nav a,nav span{padding:8px 13px;color:var(--dim);white-space:nowrap;
  text-transform:uppercase;border-bottom:2px solid transparent}
nav span{color:var(--fg);border-bottom-color:var(--acc)}
nav a:hover{background:var(--head)}

main{max-width:960px;margin:0 auto;padding:18px}
section{border:1px solid var(--line);background:var(--panel);margin-bottom:16px;
  box-shadow:inset 0 0 60px rgb(255 41 137 / 10%)}
section > h2{font-size:22px;font-weight:400;letter-spacing:.04em;color:var(--fg);
  text-shadow:0 0 4px #ff2ba1,0 0 20px rgb(255 43 161 / 50%);
  padding:8px 13px;background:var(--head);border-bottom:1px solid var(--line)}
.body{padding:13px}
.body p{color:var(--dim);margin-bottom:9px}
.body p:last-child{margin-bottom:0}

table{width:100%;border-collapse:collapse}
th{text-align:left;font-weight:400;color:var(--faint);text-transform:uppercase;
  padding:6px 13px;border-bottom:1px solid var(--line);background:var(--head)}
td{padding:6px 13px;border-bottom:1px solid rgb(255 43 161 / 15%);color:var(--fg)}
td:first-child{color:var(--dim)}
table.pairs td:first-child{width:230px}
tr:last-child td{border-bottom:0}
.n{text-align:right}
table.log{font-size:16px}
.dot{display:inline-block;width:8px;height:8px;margin-right:8px;
  vertical-align:1px;background:var(--idle)}
.ok .dot{background:var(--ok);box-shadow:0 0 6px var(--ok)} .ok{color:var(--ok)}
.busy .dot{background:var(--warn);box-shadow:0 0 6px var(--warn)} .busy{color:var(--warn)}
.muted{color:var(--faint)}

.two{display:grid;grid-template-columns:1fr 300px;gap:16px;align-items:start}
@media(max-width:800px){.two{grid-template-columns:1fr}}

label{display:block;margin:0 0 4px;color:var(--dim);text-transform:uppercase}
input{width:100%;padding:5px 8px;background:var(--bg);border:1px solid var(--line);
  border-radius:0;color:var(--fg);font:inherit}
input:focus{outline:2px solid #ffd865;outline-offset:2px}
.field{margin-bottom:11px}
button{padding:8px 24px;border:0;border-radius:0;background:var(--fg);color:var(--bg);
  font:inherit;text-transform:uppercase;cursor:pointer;text-shadow:none;
  transition:background-color .15s ease}
button:hover,button:focus-visible{background:var(--dim)}
.msg{margin-top:11px;color:var(--dim);white-space:pre-wrap;overflow-wrap:anywhere}
footer{color:var(--faint);padding:4px 18px 26px;text-align:center}
"""

CONNECTOR_ROWS = (
    '<tr><td>1</td><td>CCS</td>'
    '<td class="state busy"><span class="dot"></span>Charging</td>'
    '<td class="n">61.4 kW</td><td class="n">18.42 kWh</td></tr>',
    '<tr><td>2</td><td>CCS</td>'
    '<td class="state ok"><span class="dot"></span>Available</td>'
    '<td class="n">0.0 kW</td><td class="n muted">-</td></tr>',
)

STATION_ROWS = (
    ("Serial number", SERIAL),
    ("Model", "HYC400"),
    ("Firmware", SW_VERSION),
    ("Uptime", "31 d 06:55"),
    ("Cabinet temperature", "38.2 &deg;C"),
    ("Grid draw", "63.1 kW"),
    ("OCPP backend", "connected"),
)

NAV = (
    ("/", "Status"),
    ("/connectors", "Connectors"),
    ("/ocpp", "OCPP"),
    ("/network", "Network"),
    ("/parameters", "Parameters"),
    ("/diagnostics", "Diagnostics"),
)

SIGNIN_FORM = """<form id="f" autocomplete="off">
  <div class="field"><label for="u">User</label>
    <input id="u" name="username" spellcheck="false" autocomplete="username"></div>
  <div class="field"><label for="p">Password</label>
    <input id="p" name="password" type="password" autocomplete="current-password"></div>
  <button type="submit">Sign in</button>
  <a href="/reset" style="margin-left:12px">Forgot password?</a>
</form>
<div class="msg" id="out"></div>
<script>
document.getElementById('f').addEventListener('submit', async e => {
  e.preventDefault();
  const out = document.getElementById('out');
  out.textContent = '';
  const r = await fetch('/api/login', {method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({username: u.value, password: p.value})});
  if (r.ok) { location.reload(); return; }
  out.textContent = r.status + ' ' + await r.text();
});
</script>"""


RESET_FORM = """<form id="r" autocomplete="off">
  <div class="field"><label for="ru">User</label>
    <input id="ru" name="username" spellcheck="false" autocomplete="username"></div>
  <button type="submit">Reset password</button>
</form>
<div class="msg" id="rout"></div>
<script>
document.getElementById('r').addEventListener('submit', async e => {
  e.preventDefault();
  const out = document.getElementById('rout');
  out.textContent = '';
  const r = await fetch('/api/users/password-reset', {method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({username: ru.value})});
  const j = await r.json().catch(() => ({}));
  if (j.temporaryPassword) {
    out.textContent = 'Temporary password for ' + j.username + ': ' +
      j.temporaryPassword + '\\nAlso shown on ' + j.sentTo + '. Valid for ' +
      Math.round(j.expiresIn / 60) + ' minutes. The current password keeps working.';
  } else if (r.ok) {
    out.textContent = 'A temporary password for ' + j.username +
      ' has been sent to ' + j.sentTo + '.';
  } else {
    out.textContent = r.status + ' ' + (j.error || '');
  }
});
</script>"""


def render_page(title: str, active: str, body: str, who: dict | None) -> str:
    nav = []
    for href, label in NAV:
        if href == active:
            nav.append(f"  <span>{label}</span>")
        else:
            nav.append(f'  <a href="{href}">{label}</a>')

    if who:
        right = (
            f'{html.escape(who["username"])} ({html.escape(who["role"])}) '
            '&middot; <a href="/signout">sign out</a>'
        )
    else:
        right = '<a href="/account">sign in</a>'

    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
        f"<title>{html.escape(SERIAL)} &ndash; {html.escape(title)}</title>\n"
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<link rel="icon" href="data:image/svg+xml,'
        "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E"
        "%3Crect width='16' height='16' fill='%230f0f0f'/%3E"
        "%3Cpath d='M9 2 4 9h3l-1 5 5-7H8z' fill='%23ff2ba1'/%3E%3C/svg%3E\">\n"
        f"<style>{PAGE_CSS}</style></head><body>\n"
        '<div class="topbar">\n'
        f'  <span class="id">{html.escape(SERIAL)}</span>\n'
        '  <span class="sub">HYC400 service interface</span>\n'
        f'  <span class="right">{right}</span>\n'
        "</div>\n<nav>\n" + "\n".join(nav) + "\n</nav>\n<main>\n"
        + body
        + f"\n</main>\n<footer>firmware {html.escape(SW_VERSION)}</footer>\n"
        "</body></html>\n"
    )


def signin_required(what: str) -> str:
    return (
        "<section><h2>Sign in required</h2><div class=\"body\">"
        f"<p>{html.escape(what)} is available to signed-in service accounts.</p>"
        '<p><a href="/account">Go to sign in</a></p>'
        "</div></section>"
    )

ROBOTS_TXT = """User-agent: *
Disallow: /assets/
Disallow: /logs/
Disallow: /tmp/
Disallow: /api/
"""

ERROR_PAGE = (
    "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
    "<title>%(code)d %(message)s</title>\n<style>" + BASE_CSS + """
main{max-width:520px;margin:0 auto;padding:70px 22px;text-align:center}
.code{font-size:80px;color:var(--fg);letter-spacing:.04em;
  text-shadow:0 0 4px #ff2ba1,0 0 20px rgb(255 43 161 / 50%)}
h1{font-size:26px;font-weight:400;color:var(--dim);margin:6px 0 16px}
p{color:var(--faint)}
</style></head><body><main>
<div class="code">%(code)d</div>
<h1>%(message)s</h1>
<p><a href="/">Back to the service interface</a></p>
</main></body></html>
""")


class Handler(BaseHTTPRequestHandler):
    server_version = SERVER_BANNER
    sys_version = ""
    protocol_version = "HTTP/1.1"
    error_message_format = ERROR_PAGE
    error_content_type = "text/html"
    timeout = 30

    _read_body: dict | None = None


    def log_message(self, format: str, *args) -> None:  # noqa: A002, A003
        pass

    def send_error(self, code, message=None, explain=None) -> None:
        super().send_error(code, message, explain=None)

    def _client(self) -> str:
        return self.client_address[0] if self.client_address else "-"

    def _send(
        self,
        status: int,
        body: bytes,
        ctype: str = "text/plain; charset=utf-8",
        extra: Mapping[str, str | list[str]] | None = None,
        length: int | None = None,
    ) -> None:
        if length is None:
            length = len(body)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        for key, val in (extra or {}).items():
            for one in val if isinstance(val, list) else [val]:
                self.send_header(key, one)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        access_log(
            self._client(),
            f"{self.command} {self.path} {self.request_version}",
            status,
            len(body),
            self.headers.get("User-Agent", "-"),
        )
        sys.stdout.write(
            json.dumps(
                {
                    "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "client": self._client(),
                    "method": self.command,
                    "path": self.path,
                    "status": status,
                    "length": len(body),
                    "headers": list(self.headers.items()),
                    "body": self._read_body,
                }
            )
            + "\n"
        )

    def _json(
        self, status: int, obj: object, extra: Mapping[str, str | list[str]] | None = None
    ) -> None:
        self._send(
            status,
            json.dumps(obj, separators=(",", ":")).encode(),
            "application/json",
            extra,
        )

    def _body(self) -> dict:
        if self._read_body is not None:
            return self._read_body
        self._read_body = {}
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._read_body
        if length <= 0 or length > 1 << 20:
            return self._read_body
        try:
            parsed = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._read_body
        if isinstance(parsed, dict):
            self._read_body = parsed
        return self._read_body

    def _cookie(self, want: str) -> str:
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, val = part.strip().partition("=")
            if name == want:
                return val
        return ""

    def _cookie_session(self) -> dict | None:
        access = self._cookie("access-token")
        if access:
            claims = read_token(access)
            sid = str(claims.get("sid", "")) if claims else ""
            if claims and sid:
                return {
                    "username": str(claims.get("username", "")),
                    "role": str(claims.get("role", P.ROLE_GUEST)),
                    "sid": sid,
                }

        token = self._cookie("refresh-token")
        if not token:
            return None
        if hashlib.sha256(token.encode()).hexdigest() not in REFRESH_WHITELIST:
            return None
        claims = read_token(token)
        if claims is None:
            return None
        username = str(claims.get("user_id", ""))
        role = USERS.get(username, {}).get("role", P.ROLE_GUEST)
        sid = str(claims.get("sid", ""))
        if not sid:
            return None
        return {"username": username, "role": role, "sid": sid}

    def _claims(self) -> dict | None:
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return None
        return read_token(auth[7:].strip())


    def do_GET(self) -> None:  # noqa: N802
        self._route()

    def do_HEAD(self) -> None:  # noqa: N802
        self._route()

    def do_POST(self) -> None:  # noqa: N802
        self._route()

    def do_PUT(self) -> None:  # noqa: N802
        self._route()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._not_allowed()

    def do_DELETE(self) -> None:  # noqa: N802
        self._not_allowed()

    def do_PATCH(self) -> None:  # noqa: N802
        self._not_allowed()

    def _not_allowed(self) -> None:
        self._read_body = None
        self._body()
        self._error(405, "Method Not Allowed", {"Allow": "GET, HEAD, POST, PUT"})

    def _error(
        self, code: int, message: str, extra: dict[str, str] | None = None
    ) -> None:
        body = (ERROR_PAGE % {"code": code, "message": message}).encode()
        self._send(code, body, "text/html", extra)

    def _route(self) -> None:
        self._read_body: dict | None = None
        if self.command in ("POST", "PUT"):
            self._body()

        path = urllib.parse.urlsplit(self.path).path
        path = urllib.parse.unquote(path)

        if path == "/robots.txt":
            self._send(200, ROBOTS_TXT.encode())
            return
        if path == "/.well-known/jwks.json":
            self._json(200, SIGNING_KEY.jwks())
            return
        if path in ("", "/", "/index.html"):
            self._page_status()
            return
        if path in ("/connectors", "/ocpp", "/network", "/parameters",
                    "/diagnostics", "/account", "/signout", "/reset"):
            self._page(path)
            return

        if path.startswith("/api/"):
            self._api(path[len("/api") :])
            return
        if path == "/logs" or path.startswith("/logs/"):
            self._logs(path)
            return
        if path.startswith("/assets/"):
            self._assets(path)
            return
        helper_prefix = "/" + HELPER_DIR + "/"
        if path.startswith(helper_prefix):
            self._helper_output(path)
            return

        self._error(404, "Not Found")


    def _html(self, title: str, active: str, body: str, who: dict | None) -> None:
        self._send(
            200, render_page(title, active, body, who).encode(),
            "text/html; charset=utf-8",
        )

    def _page_status(self) -> None:
        who = self._cookie_session()
        left = (
            '<section><h2>Connectors</h2>'
            '<table>'
            "<tr><th>#</th><th>Type</th><th>State</th><th class=\"n\">Power</th>"
            "<th class=\"n\">Session</th></tr>"
            + "".join(CONNECTOR_ROWS)
            + "</table></section>"
            '<section><h2>Station</h2><table class="pairs">'
            '<tr><th>Property</th><th>Value</th></tr>'
            + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in STATION_ROWS)
            + "</table></section>"
        )
        if who:
            right = (
                '<section><h2>Session</h2><div class="body">'
                f'<p>Signed in as <b>{html.escape(who["username"])}</b>, '
                f'role <b>{html.escape(who["role"])}</b>.</p>'
                '<p><a href="/parameters">Parameters</a> &middot; '
                '<a href="/signout">sign out</a></p></div></section>'
            )
        else:
            right = '<section><h2>Sign in</h2><div class="body">' + SIGNIN_FORM + "</div></section>"
        self._html("status", "/", f'<div class="two"><div>{left}</div>{right}</div>', who)

    def _recent_control_lines(self, sid: str, limit: int = 12) -> list[str]:
        found: list[str] = []
        target = LOG_DIR / STATION_LOG_NAME
        try:
            size = target.stat().st_size
            with open(target, "rb") as fh:
                fh.seek(max(0, size - 262144))
                chunk = fh.read().decode("utf-8", "replace")
            found = [ln for ln in chunk.splitlines() if "[ctrl]" in ln]
        except OSError:
            pass
        reply = agent("session.log", {}, sid)
        found += [ln for ln in reply.get("output", "").splitlines() if "[ctrl]" in ln]
        return found[-limit:]

    def _page(self, path: str) -> None:
        who = self._cookie_session()

        if path == "/signout":
            self._send(
                302, b"",
                extra={
                    "Location": "/",
                    "Set-Cookie": CLEAR_COOKIES,
                },
            )
            return

        if path == "/reset":
            body = (
                '<section><h2>Reset password</h2><div class="body">'
                "<p>A temporary password is issued next to the current one and "
                "stays valid for ten minutes. The guest account's is shown on the "
                "charger display; other accounts get theirs on the phone registered "
                "for them.</p>" + RESET_FORM + "</div></section>"
            )
            self._html("reset password", "/account", body, who)
            return

        if path == "/account":
            if who:
                rows = [
                    ("User", html.escape(who["username"])),
                    ("Role", html.escape(who["role"])),
                    ("Roles on this unit", ", ".join(P.ROLES)),
                    ("Configuration access", ", ".join(P.CONFIG_ROLES)),
                    ("Token algorithm", "RS256"),
                    ("Token signing key", f"{SIGNING_KEY.kid[:16]}..."),
                ]
                body = (
                    '<section><h2>Account</h2><table class="pairs">'
                    '<tr><th>Property</th><th>Value</th></tr>'
                    + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows)
                    + "</table></section>"
                    '<section><h2>Token signing</h2><div class="body">'
                    "<p>This unit signs its own access tokens. The public half of the "
                    "key is published so the maintenance tool can check a token "
                    "without being given anything secret.</p>"
                    '<p><a href="/.well-known/jwks.json">/.well-known/jwks.json</a>'
                    ' &middot; <a href="/assets/jwt-public.pem">'
                    "/assets/jwt-public.pem</a></p></div></section>"
                )
                if who["role"] == P.ROLE_ADMIN:
                    body += (
                        '<section><h2>Accounts</h2><table>'
                        "<tr><th>User</th><th>Role</th></tr>"
                        + "".join(
                            f"<tr><td>{html.escape(u)}</td>"
                            f"<td>{html.escape(v['role'])}</td></tr>"
                            for u, v in sorted(USERS.items())
                        )
                        + "</table></section>"
                    )
                else:
                    body += (
                        '<section><h2>Accounts</h2><div class="body">'
                        "<p>Account management requires the administrator role.</p>"
                        "</div></section>"
                    )
            else:
                body = ('<section><h2>Sign in</h2><div class="body">'
                        + SIGNIN_FORM + "</div></section>")
            self._html("account", "/account", body, who)
            return

        if not who:
            titles = {
                "/connectors": "Connector detail",
                "/ocpp": "OCPP configuration",
                "/network": "Network status",
                "/parameters": "Parameter list",
                "/diagnostics": "Diagnostics",
            }
            self._html(
                path.strip("/"), path, signin_required(titles.get(path, "This page")), who
            )
            return

        if path == "/connectors":
            body = (
                '<section><h2>Connector detail</h2><table>'
                "<tr><th>#</th><th>Type</th><th>State</th>"
                "<th class=\"n\">Power</th><th class=\"n\">Voltage</th>"
                "<th class=\"n\">Current</th><th class=\"n\">Session</th></tr>"
                '<tr><td>1</td><td>CCS</td>'
                '<td class="state busy"><span class="dot"></span>Charging</td>'
                '<td class="n">61.4 kW</td><td class="n">742 V</td>'
                '<td class="n">82.7 A</td><td class="n">18.42 kWh</td></tr>'
                '<tr><td>2</td><td>CCS</td>'
                '<td class="state ok"><span class="dot"></span>Available</td>'
                '<td class="n">0.0 kW</td><td class="n">0 V</td>'
                '<td class="n">0.0 A</td><td class="n muted">-</td></tr>'
                "</table></section>"
            )
            self._html("connectors", path, body, who)
            return

        if path == "/ocpp":
            rows = []
            for pid in (169, 138, 59, 110, 1, 2, 3):
                param = _TABLE.get(pid)
                if param is None or not param.readable_by(who["role"]):
                    continue
                value = html.escape(self._value_of(param, who["sid"]) or "")
                rows.append(
                    f"<tr><td>{param.pid}</td><td>{html.escape(param.name)}</td>"
                    f"<td>{value or '<span class=&quot;muted&quot;>empty</span>'}</td></tr>"
                )
            body = (
                '<section><h2>OCPP configuration</h2><table>'
                "<tr><th>Id</th><th>Name</th><th>Value</th></tr>"
                + ("".join(rows) or '<tr><td colspan="3" class="muted">'
                   "nothing visible for this role</td></tr>")
                + "</table></section>"
                '<section><h2>Full configuration</h2><div class="body">'
                "<p>The complete set is addressed by numeric id. Use the "
                '<a href="/parameters">parameter list</a>.</p></div></section>'
            )
            self._html("ocpp", path, body, who)
            return

        if path == "/network":
            rows = (
                ("Interface", "eth0"),
                ("Address", "10.42.7.18/24"),
                ("Gateway", "10.42.7.1"),
                ("Modem", "registered"),
                ("Backend", "connected"),
            )
            body = (
                '<section><h2>Network status</h2><table class="pairs">'
                '<tr><th>Property</th><th>Value</th></tr>'
                + "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows)
                + "</table></section>"
            )
            self._html("network", path, body, who)
            return

        if path == "/parameters":
            visible = sorted(
                (q for q in _TABLE.values() if q.readable_by(who["role"])),
                key=lambda q: q.pid,
            )
            rows = "".join(
                f"<tr><td>{q.pid}</td><td>{html.escape(q.name)}</td>"
                f"<td>{html.escape(q.ptype)}</td>"
                f"<td>{html.escape(self._value_of(q, who['sid']) or '')}</td>"
                f"<td>{html.escape(q.mutability(who['role']))}</td></tr>"
                for q in visible
            )
            if visible:
                body = (
                    f'<section><h2>Parameters visible to this role ({len(visible)})</h2>'
                    '<table>'
                    "<tr><th>Id</th><th>Name</th><th>Type</th><th>Value</th>"
                    "<th>Access</th></tr>" + rows + "</table></section>"
                )
            else:
                body = (
                    '<section><h2>Parameters</h2><div class="body">'
                    f'<p>The <b>{html.escape(who["role"])}</b> role cannot see any of '
                    "the station's configuration. Every parameter on this unit is "
                    "hidden from it.</p><p>Configuration is available to the "
                    f'{html.escape(" and ".join(P.CONFIG_ROLES))} roles.</p>'
                    "</div></section>"
                )
            self._html("parameters", path, body, who)
            return

        if path == "/diagnostics":
            try:
                entries = sorted(p for p in LOG_DIR.iterdir() if p.is_file())
            except OSError:
                entries = []
            rows = "".join(
                f"<tr><td>{html.escape(p.name)}</td>"
                f'<td class="n">{p.stat().st_size}</td></tr>'
                for p in entries
            )
            ctrl = self._recent_control_lines(who["sid"])
            body = (
                '<section><h2>Recent control activity</h2><table class="log">'
                "<tr><th>Entry</th></tr>"
                + (
                    "".join(f"<tr><td>{html.escape(c)}</td></tr>" for c in ctrl)
                    or '<tr><td class="muted">nothing recorded</td></tr>'
                )
                + "</table></section>"
                '<section><h2>Log files</h2><table class="log">'
                "<tr><th>File</th><th class=\"n\">Bytes</th></tr>"
                + rows
                + "</table></section>"
                '<section><h2>Location</h2><div class="body"><p>'
                f"{html.escape(str(LOG_DIR))}</p></div></section>"
            )
            self._html("diagnostics", path, body, who)
            return

        self._error(404, "Not Found")


    def _api(self, route: str) -> None:
        if route == "/login" and self.command == "POST":
            self._login()
            return
        if route == "/logout":
            self._send(
                200,
                b"",
                extra={
                    "Set-Cookie": CLEAR_COOKIES
                },
            )
            return
        if route == "/refresh-token":
            self._refresh()
            return
        if route == "/v1/login" or route == "/v1/users/password":
            self._json(
                410,
                {
                    "error": "endpoint withdrawn",
                    "detail": "v1 accepted credentials as query parameters; "
                    "use POST /api/login",
                },
            )
            return

        if route == "/users/password-reset" and self.command == "POST":
            self._password_reset()
            return

        if route == "/general/serial-number":
            self._json(200, {"serialNumber": SERIAL})
            return

        claims = self._claims()
        if claims is None:
            self._json(401, {"error": "unauthorized"})
            return
        role = claims.get("role", "visitor")
        sid = str(claims.get("sid", ""))
        if not sid:
            self._json(401, {"error": "unauthorized"})
            return

        if route == "/general/parameters":
            visible = [p for p in _TABLE.values() if p.readable_by(role)]
            self._json(
                200,
                [
                    {
                        "id": p.pid,
                        "name": p.name,
                        "type": p.ptype,
                        "value": self._value_of(p, sid),
                        "mutability": p.mutability(role),
                        **({"maxLength": p.max_length} if p.max_length else {}),
                    }
                    for p in sorted(visible, key=lambda q: q.pid)
                ],
            )
            return

        match = re.fullmatch(r"/general/parameter/(\d+)", route)
        if match and self.command in ("GET", "HEAD"):
            self._read_parameter(int(match.group(1)), role, sid)  # type: ignore[arg-type]
            return

        if route == "/general/parameter" and self.command == "PUT":
            self._write_parameter(role, sid)
            return

        if route == "/general/connectors":
            self._json(
                200,
                [
                    {"id": 1, "type": "CCS", "state": "Charging",
                     "powerKw": 61.4, "sessionKwh": 18.42},
                    {"id": 2, "type": "CCS", "state": "Available",
                     "powerKw": 0.0, "sessionKwh": None},
                ],
            )
            return

        if route == "/ocpp/configuration":
            keys = (169, 138, 59, 1, 2)
            self._json(
                200,
                [
                    {"id": pid, "name": _TABLE[pid].name,
                     "value": self._value_of(_TABLE[pid], sid)}
                    for pid in keys if pid in _TABLE
                ],
            )
            return

        if route == "/network/status":
            self._json(
                200,
                {"interface": "eth0", "address": "10.42.7.18/24",
                 "gateway": "10.42.7.1", "modem": "registered",
                 "backend": "connected"},
            )
            return

        if route == "/status/logs":
            try:
                entries = sorted(p for p in LOG_DIR.iterdir() if p.is_file())
            except OSError:
                entries = []
            self._json(
                200,
                {
                    "directory": str(LOG_DIR),
                    "files": [
                        {"name": p.name, "bytes": p.stat().st_size}
                        for p in entries
                    ],
                },
            )
            return

        if route == "/general/users":
            if role != "admin":
                self._json(403, {"error": "administrator role required"})
                return
            self._json(200, [{"username": u, "role": v["role"]}
                             for u, v in sorted(USERS.items())])
            return

        if route == "/status/software-versions":
            reply = agent("sys.version", {"component": "SoftwareVersion"}, sid)
            self._json(200, {"software": reply.get("output", "")})
            return

        self._json(404, {"error": "no such endpoint"})

    def _login(self) -> None:
        body = self._body()
        username = str(body.get("username", ""))
        password = str(body.get("password", ""))

        role = check_password(username, password)
        if role is None:
            self._json(401, {"error": "invalid credentials"})
            return

        sid = os.urandom(16).hex()
        access = make_token(
            {"username": username, "role": role, "sid": sid}, ACCESS_TOKEN_TTL
        )
        refresh = make_token({"user_id": username, "sid": sid}, REFRESH_TOKEN_TTL)
        whitelist_refresh(hashlib.sha256(refresh.encode()).hexdigest())
        self._json(
            200,
            {"token": access, "role": role, "username": username},
            extra={
                "Set-Cookie": [
                    f"refresh-token={refresh}; Secure; HttpOnly; "
                    f"Max-Age={REFRESH_TOKEN_TTL}; Path=/; SameSite=Strict",
                    f"access-token={access}; Secure; HttpOnly; "
                    f"Max-Age={ACCESS_TOKEN_TTL}; Path=/; SameSite=Strict",
                ]
            },
        )

    def _password_reset(self) -> None:
        username = str(self._body().get("username", ""))
        if username not in USERS:
            self._json(404, {"error": "no such account"})
            return
        delivery = RESET_DELIVERY.get(username)
        if delivery is None:
            self._json(
                409,
                {
                    "error": "no recovery contact registered for this account",
                    "detail": "ask an administrator to reset it",
                },
            )
            return
        channel, contact = delivery
        issue_temporary_password(username)
        if channel == "display":
            shown = deliver_to_display()
            self._json(
                200,
                {
                    "username": username,
                    "temporaryPassword": shown,
                    "expiresIn": RESET_TTL,
                    "sentTo": contact,
                },
            )
            return
        deliver_by_sms(contact)
        self._json(
            202, {"username": username, "expiresIn": RESET_TTL, "sentTo": contact}
        )

    def _refresh(self) -> None:
        token = self._cookie("refresh-token")
        digest = hashlib.sha256(token.encode()).hexdigest()
        claims = read_token(token) if token else None
        if claims is None or digest not in REFRESH_WHITELIST:
            self._json(401, {"error": "unauthorized"})
            return
        username = claims.get("user_id", "")
        role = USERS.get(username, {}).get("role", "visitor")
        self._json(
            200,
            {
                "token": make_token(
                    {
                        "username": username,
                        "role": role,
                        "sid": claims.get("sid", ""),
                    },
                    ACCESS_TOKEN_TTL,
                )
            },
        )

    def _value_of(self, param: P.Param, sid: str) -> str:
        reply = agent(
            "config", {"operation": "read", "item": param.pid}, sid
        )
        return reply.get("output", param.default) if reply.get(
            "error"
        ) == P.NO_ERROR else param.default

    def _read_parameter(self, pid: int, role: str, sid: str) -> None:
        if role not in P.CONFIG_ROLES:
            self._json(
                403,
                {
                    "error": "parameter not visible for this role",
                    "id": pid,
                    "role": role,
                    "requires": list(P.CONFIG_ROLES),
                },
            )
            return

        param = _TABLE.get(pid)
        if param is None:
            self._json(404, {"error": "no such parameter"})
            return
        if not param.readable_by(role):
            self._json(
                403,
                {
                    "error": "parameter not visible for this role",
                    "id": pid,
                    "role": role,
                    "requires": list(P.CONFIG_ROLES),
                },
            )
            return
        self._json(
            200,
            {
                "id": param.pid,
                "name": param.name,
                "type": param.ptype,
                "value": self._value_of(param, sid),
                "mutability": param.mutability(role),
                **({"maxLength": param.max_length} if param.max_length else {}),
            },
        )

    def _write_parameter(self, role: str, sid: str) -> None:
        body = self._body()
        if role not in P.CONFIG_ROLES:
            self._json(
                403,
                {
                    "error": "changing configuration is not allowed for this role",
                    "role": role,
                    "requires": list(P.CONFIG_ROLES),
                },
            )
            return
        try:
            pid = int(body.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            self._json(400, {"error": "id must be an integer"})
            return
        value = body.get("value")
        if not isinstance(value, str):
            self._json(400, {"error": "value must be a string"})
            return

        param = _TABLE.get(pid)
        if param is not None and param.mutability(role) == P.READ_ONLY:
            self._json(403, {"id": pid, "error": P.ERR_READ_ONLY})
            return

        if pid not in _TABLE:
            self._json(404, {"id": pid, "error": P.ERR_NO_SUCH_ITEM})
            return

        reply = agent(
            "config",
            {"operation": "set", "item": pid, "value": value},
            sid,
        )
        error = reply.get("error", "")
        if error == P.NO_ERROR:
            self._json(200, {"id": pid, "error": error})
            return
        if error == P.ERR_NO_SUCH_ITEM:
            self._json(404, {"id": pid, "error": error})
            return
        self._json(400, {"id": pid, "error": error})


    def _logs(self, path: str) -> None:
        rel = path[len("/logs") :].lstrip("/")
        if rel in ("", "/"):
            self._log_index()
            return
        if "/" in rel or rel.startswith("."):
            self._error(403, "Forbidden")
            return
        target = LOG_DIR / rel
        if not target.is_file():
            self._error(404, "Not Found")
            return
        tail = b""
        if rel == STATION_LOG_NAME:
            claims = self._claims()
            sid = str(claims.get("sid", "")) if claims else ""
            if sid:
                reply = agent("session.log", {}, sid)
                tail = reply.get("output", "").encode()
        self._send_file(target, "text/plain; charset=utf-8", tail)

    def _log_index(self) -> None:
        try:
            entries = sorted(p for p in LOG_DIR.iterdir() if p.is_file())
        except OSError:
            entries = []
        rows = []
        for entry in entries:
            stat = entry.stat()
            mtime = time.strftime("%Y-%b-%d %H:%M:%S", time.gmtime(stat.st_mtime))
            rows.append(
                f'<tr><td class="n"><a href="/logs/{html.escape(entry.name)}">'
                f"{html.escape(entry.name)}</a></td>"
                f'<td class="m">{mtime}</td><td class="s">{stat.st_size}</td></tr>'
            )
        page = (
            '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
            "<title>Index of /logs/</title>\n<style>" + BASE_CSS + """
main{max-width:760px;margin:0 auto;padding:22px}
table{font-size:16px}
h1{font-size:24px;font-weight:400;color:var(--fg);margin-bottom:12px;
  text-shadow:0 0 4px #ff2ba1,0 0 20px rgb(255 43 161 / 50%)}
table{width:100%;border-collapse:collapse}
th{text-align:left;font-weight:400;color:var(--faint);text-transform:uppercase;
  padding:6px 12px;border-bottom:1px solid var(--line);background:var(--head)}
td{padding:6px 12px;border-bottom:1px solid rgb(255 43 161 / 15%)}
tr:last-child td{border-bottom:0}
td.s{text-align:right}
td.m,td.s{color:var(--faint)}
.frame{border:1px solid var(--line);background:var(--panel)}
footer{color:var(--faint);padding-top:14px}
</style></head><body><main>
<h1>Index of /logs/</h1>
<div class="frame"><table>
<tr><th>File</th><th>Modified</th><th class="s">Bytes</th></tr>
"""
            + "".join(rows)
            + "</table></div><footer>"
            + SERVER_BANNER
            + "</footer></main></body></html>"
        )
        self._send(200, page.encode(), "text/html; charset=utf-8")

    def _send_file(self, target: Path, ctype: str, tail: bytes = b"") -> None:
        disk = target.stat().st_size
        size = disk + len(tail)
        rng = self.headers.get("Range", "")
        start, end = 0, size - 1
        partial = False
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip()) if rng else None
        if match:
            first, last = match.group(1), match.group(2)
            try:
                if first == "" and last != "":
                    start = max(0, size - int(last))
                elif first != "":
                    start = int(first)
                    if last != "":
                        end = min(size - 1, int(last))
            except ValueError:
                match = None
                start, end = 0, size - 1
            if match and (start > end or start >= size):
                self._send(416, b"", extra={"Content-Range": f"bytes */{size}"})
                return
            partial = True
        body_len = end - start + 1 if size else 0
        if self.command == "HEAD":
            chunk = b""
        else:
            chunk = b""
            if start < disk:
                try:
                    with open(target, "rb") as fh:
                        fh.seek(start)
                        chunk = fh.read(min(body_len, disk - start))
                except OSError:
                    self._error(404, "Not Found")
                    return
            if tail and end >= disk:
                tail_start = max(0, start - disk)
                chunk += tail[tail_start : end - disk + 1]
        extra = {"Accept-Ranges": "bytes"}
        if partial:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._send(206 if partial else 200, chunk, ctype, extra, length=body_len)


    def _assets(self, path: str) -> None:
        if path == "/assets/parameters.json":
            self._json(200, P.stale_doc_entries(_TABLE))
            return
        if path == "/assets/jwt-public.pem":
            self._send(200, SIGNING_KEY.pem, "application/x-pem-file")
            return
        self._error(404, "Not Found")


    def _helper_output(self, path: str) -> None:
        rel = path[len(HELPER_DIR) + 2 :]
        if "/" in rel or rel.startswith(".") or not rel:
            self._error(403, "Forbidden")
            return

        target = WWW_ROOT / HELPER_DIR / rel
        if not target.is_file():
            self._error(404, "Not Found")
            return
        self._send_file(target, "text/plain; charset=utf-8")


class Server(ThreadingHTTPServer):

    daemon_threads = True
    request_queue_size = 256

    def handle_error(self, request, client_address) -> None:
        pass


class RedirectHandler(BaseHTTPRequestHandler):
    server_version = SERVER_BANNER
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002, A003
        pass

    def _redirect(self) -> None:
        host = self.headers.get("Host", "").split(":")[0] or "localhost"
        location = f"https://{host}:{HTTPS_PORT}{self.path}"
        self.send_response(308)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_HEAD = do_POST = do_PUT = _redirect  # noqa: N815


def drop_privileges(user: str = "www", group: str = "station") -> None:
    if os.geteuid() != 0:
        return
    import grp
    import pwd

    pw = pwd.getpwnam(user)
    gid = grp.getgrnam(group).gr_gid
    os.setgroups([gid])
    os.setgid(pw.pw_gid)
    os.setuid(pw.pw_uid)
    os.environ["HOME"] = "/nonexistent"


def main() -> None:
    try:
        drop_privileges()
    except (KeyError, PermissionError, OSError) as exc:
        print(f"webd: could not drop privileges: {exc!r}", file=sys.stderr)
        raise SystemExit(1) from exc

    try:
        (WWW_ROOT / HELPER_DIR).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"webd: cannot create {WWW_ROOT / HELPER_DIR}: {exc!r}", file=sys.stderr)
        raise SystemExit(1) from exc

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(TLS_CERT, TLS_KEY)

    https = Server((BIND_HOST, HTTPS_PORT), Handler)
    https.socket = ctx.wrap_socket(
        https.socket, server_side=True, do_handshake_on_connect=False
    )

    http = Server((BIND_HOST, HTTP_PORT), RedirectHandler)

    threading.Thread(target=http.serve_forever, daemon=True).start()
    print(
        f"webd: https on {HTTPS_PORT}, redirect on {HTTP_PORT}, "
        f"{len(_TABLE)} parameters",
        flush=True,
    )
    https.serve_forever()


if __name__ == "__main__":
    main()
