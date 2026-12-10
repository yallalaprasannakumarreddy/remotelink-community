"""Start-with-Windows: a Task Scheduler logon task (no battery restriction, auto-restart, optional elevation)."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from .control import win32
from .control.shell import run_hidden

log = logging.getLogger(__name__)
TASK = "RemoteLink Agent"

_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>RemoteLink background agent</Description></RegistrationInfo>
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId><Delay>PT10S</Delay></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>{level}</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate><StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable><AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled><Hidden>false</Hidden><ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>7</Priority>
    <RestartOnFailure><Interval>PT1M</Interval><Count>99</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author"><Exec><Command>{exe}</Command><Arguments>-m remotelink_agent --background</Arguments><WorkingDirectory>{cwd}</WorkingDirectory></Exec></Actions>
</Task>
"""


def _pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def is_enabled() -> bool:
    if sys.platform != "win32":
        return False
    cp = run_hidden(["schtasks", "/Query", "/TN", TASK, "/FO", "LIST"])
    return cp.returncode == 0 and "Disabled" not in cp.stdout


def set_enabled(enabled: bool) -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "Start-with-Windows is only available on Windows"
    if not enabled:
        cp = run_hidden(["schtasks", "/Delete", "/TN", TASK, "/F"])
        return (cp.returncode == 0 or "cannot find" in (cp.stderr or "").lower()), (cp.stderr or cp.stdout).strip()
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".strip("\\")
    cwd = str(Path(__file__).resolve().parents[1])
    xml = _XML.format(user=escape(user), level="HighestAvailable" if win32.is_admin() else "LeastPrivilege",
                      exe=escape(_pythonw()), cwd=escape(cwd))
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "task.xml"
        p.write_text(xml, encoding="utf-16")
        cp = run_hidden(["schtasks", "/Create", "/TN", TASK, "/XML", str(p), "/F"])
    ok = cp.returncode == 0
    if not ok:
        log.warning("schtasks create failed: %s", (cp.stderr or cp.stdout).strip())
    return ok, (cp.stderr or cp.stdout).strip()
