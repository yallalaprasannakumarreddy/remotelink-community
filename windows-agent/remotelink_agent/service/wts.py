"""Windows terminal-services helpers for the service: who is at the console, is the session locked, and the mapping of
session-change notification codes to HostState events. Pure mapping functions are importable (and tested) on any OS."""
from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)
IS_WIN = sys.platform == "win32"

# SERVICE_CONTROL_SESSIONCHANGE event types (WTS_*)
SESSION_EVENTS = {0x1: "console_connect", 0x2: "console_disconnect", 0x3: "remote_connect", 0x4: "remote_disconnect",
                  0x5: "logon", 0x6: "logoff", 0x7: "lock", 0x8: "unlock"}
# SERVICE_CONTROL_POWEREVENT event types (PBT_*)
POWER_EVENTS = {0x4: "suspend", 0x7: "resume", 0x12: "resume", 0x6: "resume"}


def map_session(event_type: int) -> str | None:
    return SESSION_EVENTS.get(event_type)


def map_power(event_type: int) -> str | None:
    return POWER_EVENTS.get(event_type)


def console_session_id() -> int | None:
    if not IS_WIN:
        return None
    sid = ctypes.WinDLL("kernel32").WTSGetActiveConsoleSessionId()
    return None if sid == 0xFFFFFFFF else sid


def console_user_sid() -> str | None:
    """SID string of the user signed in at the physical console (None at the sign-in screen). Needs SYSTEM (SeTcbPrivilege)."""
    if not IS_WIN:
        return None
    try:
        import win32security
        import win32ts
        sid = console_session_id()
        if sid is None:
            return None
        tok = win32ts.WTSQueryUserToken(sid)
        try:
            return win32security.ConvertSidToStringSid(win32security.GetTokenInformation(tok, win32security.TokenUser)[0])
        finally:
            import win32api
            win32api.CloseHandle(tok)
    except Exception as e:
        log.debug("console user lookup failed: %s", e)
        return None


def probe_initial() -> tuple[bool, bool]:
    """Return (has_user_session, locked) for the physical console session.

    Uses the native WTSQuerySessionInformationW API because pywin32's
    win32ts wrapper does not expose WTSSessionInfoEx (info class 25).
    """
    if not IS_WIN:
        return True, False

    try:
        sid = console_session_id()
        if sid is None:
            return False, False

        wts = ctypes.WinDLL("wtsapi32", use_last_error=True)

        query = wts.WTSQuerySessionInformationW
        query.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_ulong),
        ]
        query.restype = ctypes.c_int

        free_mem = wts.WTSFreeMemory
        free_mem.argtypes = [ctypes.c_void_p]
        free_mem.restype = None

        buf = ctypes.c_void_p()
        returned = ctypes.c_ulong()

        # WTSSessionInfoEx = 25
        ok = query(
            None,
            sid,
            25,
            ctypes.byref(buf),
            ctypes.byref(returned),
        )

        if not ok or not buf.value:
            log.debug(
                "native WTSSessionInfoEx query failed for session %s: %s",
                sid,
                ctypes.get_last_error(),
            )
            return True, False

        try:
            # WTSINFOEX:
            #   ULONG Level              -> offset 0
            #   union Level              -> offset 4
            #
            # WTSINFOEX_LEVEL1_W:
            #   ULONG SessionId          -> offset 0
            #   WTS_CONNECTSTATE_CLASS   -> offset 4
            #   LONG SessionFlags        -> offset 8
            #
            # Therefore SessionFlags in the returned WTSINFOEX buffer
            # is at offset 4 + 8 = 12.
            if returned.value < 16:
                return True, False

            level = ctypes.c_uint32.from_address(buf.value).value
            if level != 1:
                log.debug("unexpected WTSSessionInfoEx level: %s", level)
                return True, False

            session_flags = ctypes.c_int32.from_address(buf.value + 16).value

            # WTS_SESSIONSTATE_LOCK = 0
            # WTS_SESSIONSTATE_UNLOCK = 1
            return True, session_flags == 0

        finally:
            free_mem(buf)

    except Exception as e:
        log.debug("initial session probe failed: %s", e)
        return True, False
