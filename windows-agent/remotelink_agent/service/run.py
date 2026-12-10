"""Entry point the native service wrapper (RemoteLinkSvc.exe) starts:  python -m remotelink_agent.service.run

The wrapper owns the Service Control Manager protocol; it forwards what Windows tells a service as text lines on this
process's standard input:
    S <event> <session>    session-change notification (WTS_*)
    P <event>              power broadcast (PBT_*)
    X                      pre-shutdown / shutdown
    R                      restart announced (set by us before `shutdown /r`)
    Q                      stop
A line starting with anything else is ignored. EOF on stdin means the wrapper died: stop too.
"""
from __future__ import annotations

import logging
import sys
import threading

from .. import log as rllog, paths
from ..config import ConfigStore
from . import wts
from .host import ServiceHost, ThreadedHost

log = logging.getLogger(__name__)


def handle_line(host: ServiceHost, line: str) -> bool:
    """Apply one wrapper line. Returns False when the service should stop."""
    parts = line.split()
    if not parts:
        return True
    k = parts[0]
    try:
        if k == "S" and len(parts) >= 2:
            ev = wts.map_session(int(parts[1], 0))
            if ev:
                host.state.on_session_event(ev)
        elif k == "P" and len(parts) >= 2:
            ev = wts.map_power(int(parts[1], 0))
            if ev == "resume":
                host.on_resume()
            elif ev:
                host.state.on_power_event(ev)
        elif k == "X":
            host.state.on_power_event("shutdown")
        elif k == "R":
            host.state.on_power_event("restart")
        elif k == "Q":
            return False
    except ValueError:
        log.debug("bad wrapper line: %r", line)
    return True


def main() -> int:
    paths.shared_dir().mkdir(parents=True, exist_ok=True)
    rllog.setup(ConfigStore().get().log_level, console=False, directory=paths.service_logs_dir(), filename="service.log")
    host = ServiceHost(console_sid=wts.console_user_sid)
    has_user, locked = wts.probe_initial()
    host.state.on_session_event("logon" if has_user else "logoff")
    if locked:
        host.state.on_session_event("lock")
    th = ThreadedHost(host).start()
    stop = threading.Event()

    def reader() -> None:
        for raw in sys.stdin:
            if not handle_line(host, raw):
                break
        stop.set()

    threading.Thread(target=reader, daemon=True, name="wrapper-events").start()
    stop.wait()
    log.info("service host stopping")
    th.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
