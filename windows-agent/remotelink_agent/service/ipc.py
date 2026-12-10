"""Local IPC between the RemoteLink service, the user-session agent and the credential provider.

Windows: named pipes created by the service with an explicit DACL (SDDL), remote clients rejected, and the caller's
process id / user SID / image checked on every connection. Other OS (development and tests): Unix domain sockets in a
0700 directory with SO_PEERCRED. Frames: u32 little-endian length || payload (max 64 KiB).

Two codecs:  JSON (agent <-> service)   and   KV (credential provider <-> service; trivial to parse in C++):
    KV frame payload = "VERB\n" then lines "key=<base64 value>\n"      (see credential-provider/src/protocol.h)
"""
from __future__ import annotations

import base64
import json
import logging
import os
import socket
import struct
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import paths

log = logging.getLogger(__name__)
IS_WIN = sys.platform == "win32"
MAX_FRAME = 64 * 1024
SYSTEM_SID = "S-1-5-18"
BROKER_PIPE = "RemoteLink.Broker"      # user agent  -> service      (SYSTEM, Administrators, owner)
CREDPROV_PIPE = "RemoteLink.CredProv"  # credential provider -> service (SYSTEM only: LogonUI runs as SYSTEM)


class IpcError(Exception):
    pass


@dataclass(frozen=True)
class Peer:
    pid: int
    sid: str
    image: str = ""


# ------------------------------------------------------------------------------------------------ codecs
def json_encode(obj: dict) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode("utf-8")


def json_decode(b: bytes) -> dict:
    o = json.loads(b.decode("utf-8"))
    if not isinstance(o, dict):
        raise IpcError("expected an object")
    return o


def kv_encode(verb: str, fields: dict[str, str] | None = None) -> bytes:
    lines = [verb]
    for k, v in (fields or {}).items():
        lines.append(f"{k}={base64.b64encode(str(v).encode('utf-8')).decode('ascii')}")
    return ("\n".join(lines) + "\n").encode("ascii")


def kv_decode(b: bytes) -> tuple[str, dict[str, str]]:
    try:
        lines = b.decode("ascii").split("\n")
        verb, fields = lines[0], {}
        for ln in lines[1:]:
            if ln:
                k, _, v = ln.partition("=")
                fields[k] = base64.b64decode(v, validate=True).decode("utf-8")
    except Exception as e:
        raise IpcError("bad KV frame") from e
    if not verb.isalnum():
        raise IpcError("bad verb")
    return verb, fields


def pack(payload: bytes) -> bytes:
    if len(payload) > MAX_FRAME:
        raise IpcError("frame too large")
    return struct.pack("<I", len(payload)) + payload


def unix_dir() -> Path:
    d = Path(os.environ.get("REMOTELINK_IPC_DIR") or (paths.shared_dir() / "ipc"))
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


# ------------------------------------------------------------------------------------------------ server
Handler = Callable[[Peer, bytes], bytes]


class IpcServer:
    """Accepts connections and serves length-prefixed request/response frames in one thread per connection.
    `handler(peer, payload) -> payload` may block (long-poll)."""

    def __init__(self, name: str, handler: Handler, *, allowed_sids: Callable[[], set[str]] | set[str] | None = None,
                 allowed_images: tuple[str, ...] = (), sddl: str = "", max_clients: int = 16) -> None:
        self.name, self.handler, self.sddl = name, handler, sddl
        self._allowed_sids, self.allowed_images = allowed_sids, tuple(i.lower() for i in allowed_images)
        self._stop = threading.Event()
        self._sem = threading.BoundedSemaphore(max_clients)
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self.rejected = 0

    def allowed_sids(self) -> set[str] | None:
        a = self._allowed_sids
        return None if a is None else (a() if callable(a) else a)

    def allowed(self, peer: Peer) -> bool:
        sids = self.allowed_sids()
        if sids is not None and peer.sid not in sids:
            return False
        if self.allowed_images and os.path.basename(peer.image).lower() not in self.allowed_images:
            return False
        return True

    def start(self) -> None:
        target = self._serve_windows if IS_WIN else self._serve_unix
        self._thread = threading.Thread(target=target, name=f"ipc-{self.name}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            if IS_WIN:
                import win32file
                h = win32file.CreateFile(rf"\\.\pipe\{self.name}", win32file.GENERIC_READ | win32file.GENERIC_WRITE, 0, None,
                                         win32file.OPEN_EXISTING, 0, None)
                win32file.CloseHandle(h)
            elif self._sock:
                self._sock.close()
        except Exception:
            pass

    # ---- shared connection loop -------------------------------------------------------------------------------
    def _loop(self, peer: Peer, read, write) -> None:
        if not self.allowed(peer):
            self.rejected += 1
            log.warning("IPC %s: rejected caller pid=%s sid=%s image=%s", self.name, peer.pid, peer.sid, peer.image)
            return
        try:
            while not self._stop.is_set():
                hdr = read(4)
                if not hdr:
                    return
                (n,) = struct.unpack("<I", hdr)
                if n > MAX_FRAME:
                    return
                body = read(n) if n else b""
                try:
                    out = self.handler(peer, body)
                except Exception:
                    log.exception("IPC %s handler failed", self.name)
                    return
                write(pack(out))
        finally:
            self._sem.release()

    # ---- unix sockets (development / tests) ---------------------------------------------------------------------
    def _serve_unix(self) -> None:
        path = unix_dir() / f"{self.name}.sock"
        if path.exists():
            path.unlink()
        s = self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(str(path))
        os.chmod(path, 0o600)
        s.listen(8)
        while not self._stop.is_set():
            try:
                conn, _ = s.accept()
            except OSError:
                return
            if not self._sem.acquire(blocking=False):
                conn.close()
                continue
            cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            pid, uid, _gid = struct.unpack("3i", cred)

            def read(n, c=conn):
                buf = b""
                while len(buf) < n:
                    chunk = c.recv(n - len(buf))
                    if not chunk:
                        return b""
                    buf += chunk
                return buf

            def run(c=conn, rd=read, p=Peer(pid, str(uid), "")):
                try:
                    self._loop(p, rd, c.sendall)
                finally:
                    c.close()
            threading.Thread(target=run, daemon=True).start()

    # ---- Windows named pipes --------------------------------------------------------------------------------------
    def _serve_windows(self) -> None:  # pragma: no cover - exercised only on Windows
        import pywintypes
        import win32api
        import win32con
        import win32file
        import win32pipe
        import win32process
        import win32security
        import winerror

        full = rf"\\.\pipe\{self.name}"
        sa = pywintypes.SECURITY_ATTRIBUTES()
        sa.SECURITY_DESCRIPTOR = win32security.ConvertStringSecurityDescriptorToSecurityDescriptor(
            self.sddl, win32security.SDDL_REVISION_1)
        reject_remote = getattr(win32pipe, "PIPE_REJECT_REMOTE_CLIENTS", 0x8)
        mode = win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT | reject_remote

        def peer_of(h) -> Peer:
            pid = win32pipe.GetNamedPipeClientProcessId(h)
            sid, image = "", ""
            try:
                proc = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                try:
                    tok = win32security.OpenProcessToken(proc, win32con.TOKEN_QUERY)
                    sid = win32security.ConvertSidToStringSid(win32security.GetTokenInformation(tok, win32security.TokenUser)[0])
                    image = win32process.GetModuleFileNameEx(proc, 0) if hasattr(win32process, "GetModuleFileNameEx") else ""
                finally:
                    win32api.CloseHandle(proc)
            except Exception as e:
                log.debug("IPC peer lookup failed for pid %s: %s", pid, e)
            if not image:
                try:
                    import psutil
                    image = psutil.Process(pid).exe()
                except Exception:
                    image = ""
            return Peer(pid, sid, image)

        def serve(h) -> None:
            def read(n: int) -> bytes:
                buf = b""
                while len(buf) < n:
                    try:
                        _hr, data = win32file.ReadFile(h, n - len(buf))
                    except pywintypes.error:
                        return b""
                    if not data:
                        return b""
                    buf += bytes(data)
                return buf

            def write(b: bytes) -> None:
                win32file.WriteFile(h, b)

            try:
                self._loop(peer_of(h), read, write)
            except pywintypes.error:
                pass
            finally:
                try:
                    win32pipe.DisconnectNamedPipe(h)
                except pywintypes.error:
                    pass
                win32api.CloseHandle(h)

        FIRST_INSTANCE = 0x00080000  # FILE_FLAG_FIRST_PIPE_INSTANCE: fail instead of joining a pipe someone else created first
        first = True
        while not self._stop.is_set():
            try:
                h = win32pipe.CreateNamedPipe(full, win32pipe.PIPE_ACCESS_DUPLEX | (FIRST_INSTANCE if first else 0), mode,
                                              win32pipe.PIPE_UNLIMITED_INSTANCES, 65536, 65536, 0, sa)
            except pywintypes.error as e:
                if first:  # a squatter owns the name (or a previous instance is still alive): never serve credentials on it
                    log.error("IPC %s: cannot create the first pipe instance (%s) - another process holds the name; retrying", self.name, e)
                    self._stop.wait(5)
                    continue
                raise
            first = False
            try:
                win32pipe.ConnectNamedPipe(h, None)
            except pywintypes.error as e:
                if e.winerror != winerror.ERROR_PIPE_CONNECTED:
                    win32api.CloseHandle(h)
                    continue
            if self._stop.is_set():
                win32api.CloseHandle(h)
                return
            if not self._sem.acquire(blocking=False):
                win32api.CloseHandle(h)
                continue
            threading.Thread(target=serve, args=(h,), daemon=True).start()


# ------------------------------------------------------------------------------------------------ client
def call(name: str, payload: bytes, timeout: float = 10.0) -> bytes:
    """One request/response over a fresh connection. Raises IpcError (service not running, refused, timeout)."""
    result: list = []

    def work() -> None:
        try:
            if IS_WIN:
                with open(rf"\\.\pipe\{name}", "r+b", buffering=0) as f:
                    f.write(pack(payload))
                    hdr = _read_exact_file(f, 4)
                    result.append(_read_exact_file(f, struct.unpack("<I", hdr)[0]))
            else:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(timeout)
                    s.connect(str(unix_dir() / f"{name}.sock"))
                    s.sendall(pack(payload))
                    hdr = _read_exact_sock(s, 4)
                    result.append(_read_exact_sock(s, struct.unpack("<I", hdr)[0]))
        except Exception as e:
            result.append(e)

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    if not result:
        raise IpcError("IPC timeout")
    if isinstance(result[0], Exception):
        raise IpcError(f"{type(result[0]).__name__}: {result[0]}") from result[0]
    return result[0]


def _read_exact_file(f, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = f.read(n - len(buf))
        if not chunk:
            raise IpcError("connection closed")
        buf += chunk
    return buf


def _read_exact_sock(s: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = s.recv(n - len(buf))
        if not chunk:
            raise IpcError("connection closed")
        buf += chunk
    return buf


def call_json(name: str, obj: dict, timeout: float = 10.0) -> dict:
    return json_decode(call(name, json_encode(obj), timeout))
