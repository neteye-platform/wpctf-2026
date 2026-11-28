
from __future__ import annotations

import json
import os
import socketserver
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from station import params as P  # noqa: E402

SOCKET_PATH = os.environ.get("AGENT_SOCKET", "/run/station/agent.sock")
OPS_LOG = os.environ.get("OPS_LOG", "/var/log/station-agent.log")

HELPER_USER = os.environ.get("HELPER_USER", "netroute")
HELPER_GROUP = os.environ.get("HELPER_GROUP", "netroute")
HELPER_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/nonexistent"}

def _env_int(name: str, default: str) -> int:
    raw = os.environ.get(name, default)
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"sysagentd: {name} is not an integer: {raw!r}") from exc


MAX_SESSIONS = _env_int("MAX_SESSIONS", "512")
SESSION_IDLE_SECONDS = _env_int("SESSION_IDLE_SECONDS", str(6 * 3600))

MAX_CTRL_LINES = 400

_LOCK = threading.RLock()


def _ops(line: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    try:
        with open(OPS_LOG, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(f"[{stamp}] [agent] {line}\n")
    except OSError:
        pass


class Session:

    __slots__ = ("table", "ctrl_log", "seen")

    def __init__(self) -> None:
        self.table = P.build_table()
        self.ctrl_log: list[str] = []
        self.seen: float = time.time()

    def log(self, line: str) -> None:
        stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
        ms = int(time.time() % 1 * 1000)
        self.ctrl_log.append(f"[{stamp}.{ms:03d}] [agent] {line}")
        del self.ctrl_log[:-MAX_CTRL_LINES]


_SESSIONS: OrderedDict[str, Session] = OrderedDict()


def _session(sid: str, durable: bool = False) -> Session:
    with _LOCK:
        now = time.time()
        for key in [
            k for k, s in _SESSIONS.items() if now - s.seen > SESSION_IDLE_SECONDS
        ]:
            del _SESSIONS[key]

        session = _SESSIONS.get(sid)
        if session is None and durable:
            while len(_SESSIONS) >= MAX_SESSIONS:
                dropped, _ = _SESSIONS.popitem(last=False)
                _ops(f"evicted idle session {dropped[:8]}")
            session = Session()
            _SESSIONS[sid] = session
            _ops(f"new session {sid[:8]} ({len(_SESSIONS)} active)")
        elif session is not None:
            _SESSIONS.move_to_end(sid)
            session.seen = now
        if session is None:
            session = Session()
        return session


def _run_netroute(session: Session, value: str) -> None:
    session.log(f"[ctrl] running {P.NETROUTE_SCRIPT} {value}")
    cmd = f"{P.NETROUTE_SCRIPT} {value}"
    try:
        completed = subprocess.run(
            ["/bin/sh", "-c", cmd],
            capture_output=True,
            text=True,
            timeout=15,
            cwd="/",
            env=HELPER_ENV,
            user=HELPER_USER,
            group=HELPER_GROUP,
            extra_groups=[],
        )
        out = (completed.stdout or "") + (completed.stderr or "")
    except subprocess.TimeoutExpired:
        out = "netroute-init: timed out\n"
    except (KeyError, PermissionError, OSError) as exc:
        _ops(f"helper could not start as {HELPER_USER}: {exc!r}")
        out = "netroute-init: helper account unavailable\n"
    for line in out.strip().splitlines():
        session.log(f"[ctrl] {line}")


def _conf_stub(session: Session, data: dict) -> dict:
    op = str(data.get("operation", ""))
    raw_item = data.get("item")
    try:
        item = int(raw_item)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return {"error": P.ERR_ARG_NOT_VALID, "output": ""}

    param = session.table.get(item)
    if param is None:
        return {"error": P.ERR_NO_SUCH_ITEM, "output": ""}

    if op == "read":
        return {"error": P.NO_ERROR, "output": param.value}

    if op != "set":
        return {"error": P.ERR_ARG_NOT_VALID, "output": ""}

    value = data.get("value")
    if not isinstance(value, str):
        return {"error": P.ERR_ARG_NOT_VALID, "output": ""}

    with _LOCK:
        if item == P.INJECT_ID:
            unlock = session.table[P.UNLOCK_ID]
            if unlock.value == unlock.default:
                return {"error": P.ERR_READ_ONLY_CONDITIONAL, "output": ""}
        elif not param.writable:
            return {"error": P.ERR_READ_ONLY, "output": ""}

        verdict = param.validate(value)
        if verdict != P.NO_ERROR:
            return {"error": verdict, "output": ""}

        param.value = value

        if item == P.UNLOCK_ID:
            session.log(
                f"[ctrl] terminal route mode changed to {value} "
                "(route suffix parameter now writable)"
            )
    if item == P.INJECT_ID:
        _run_netroute(session, value)

    return {"error": P.NO_ERROR, "output": ""}


def _session_log(session: Session, _data: dict) -> dict:
    text = "\n".join(session.ctrl_log)
    return {"error": P.NO_ERROR, "output": text + "\n" if text else ""}


def _version(_session: Session, data: dict) -> dict:
    component = str(data.get("component", "SoftwareVersion"))
    versions = {
        "SoftwareVersion": "3.1.0",
        "CTRL_BOARD": "2.14",
        "maint-tool": "1.9.2",
    }
    if component not in versions:
        return {"error": P.ERR_ARG_NOT_VALID, "output": ""}
    return {"error": P.NO_ERROR, "output": versions[component]}


def _uptime(_session: Session, _data: dict) -> dict:
    try:
        with open("/proc/uptime", encoding="ascii") as fh:
            secs = float(fh.read().split()[0])
    except (OSError, ValueError):
        secs = 0.0
    return {"error": P.NO_ERROR, "output": f"up {int(secs // 60)} min"}


HANDLERS = {
    "config": _conf_stub,
    "session.log": _session_log,
    "sys.version": _version,
    "sys.uptime": _uptime,
}

class Handler(socketserver.StreamRequestHandler):
    timeout = 20

    def handle(self) -> None:
        raw = self.rfile.readline(1 << 20)
        if not raw:
            return
        try:
            req = json.loads(raw.decode("utf-8"))
            cmd = str(req["cmd"])
            data = req.get("data") or {}
            sid = str(req.get("session") or "")
            if not isinstance(data, dict) or not sid:
                raise ValueError("envelope")
        except (ValueError, KeyError, UnicodeDecodeError):
            self._reply({"error": P.ERR_ARG_NOT_VALID, "output": ""})
            return

        handler = HANDLERS.get(cmd)
        if handler is None:
            self._reply({"error": f"{P.ERR_ARG_NOT_VALID} (cmd)", "output": ""})
            return

        session = _session(sid, durable=(cmd == "config"))

        try:
            self._reply(handler(session, data))
        except Exception as exc:
            _ops(f"handler {cmd} failed: {exc!r}")
            self._reply({"error": "ERROR: internal", "output": ""})

    def _reply(self, obj: dict) -> None:
        self.wfile.write((json.dumps(obj) + "\n").encode("utf-8"))
        self.wfile.flush()


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 256


def main() -> None:
    socket_dir = Path(SOCKET_PATH).parent
    try:
        socket_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"sysagentd: cannot create {socket_dir}: {exc!r}", file=sys.stderr)
        raise SystemExit(1) from exc
    stale = Path(SOCKET_PATH)
    if stale.exists():
        try:
            stale.unlink()
        except OSError as exc:
            print(f"sysagentd: cannot remove stale socket: {exc!r}", file=sys.stderr)
            raise SystemExit(1) from exc

    server = Server(SOCKET_PATH, Handler)

    try:
        import grp

        os.chown(SOCKET_PATH, 0, grp.getgrnam("station").gr_gid)
    except (KeyError, PermissionError, OSError):
        pass
    os.chmod(SOCKET_PATH, 0o660)

    _ops(f"system agent listening on {SOCKET_PATH}")
    server.serve_forever()


if __name__ == "__main__":
    main()
