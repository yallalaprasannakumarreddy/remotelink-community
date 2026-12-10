"""Entry point:  python -m remotelink_agent [--background] [--console] [--no-ui] [--selftest] [...]"""
from __future__ import annotations

import argparse
import getpass
import logging
import sys

from . import __version__, log as rllog, paths, startup
from .config import ConfigStore


def selftest() -> int:
    """Checks the things that most often go wrong on a fresh install and prints a readable report."""
    import importlib
    ok = True

    def line(name: str, good: bool, detail: str = "") -> None:
        nonlocal ok
        ok = ok and good
        print(f"[{'ok' if good else 'FAIL'}] {name} {detail}")

    print(f"RemoteLink agent {__version__} self-test (Python {sys.version.split()[0]})")
    for mod in ("aiohttp", "aiortc", "av", "mss", "numpy", "PIL", "psutil", "cryptography", "bcrypt", "jwt"):
        try:
            m = importlib.import_module(mod)
            line(mod, True, getattr(m, "__version__", ""))
        except Exception as e:
            line(mod, False, str(e))
    for mod in ("pycaw", "pystray", "tkinter"):
        try:
            importlib.import_module(mod)
            line(mod, True)
        except Exception as e:
            print(f"[warn] {mod}: {e} (optional feature disabled)")
    try:
        from .stream.capture import MssSource
        src = MssSource()
        arr = src.grab(1)
        line("screen capture", True, f"{arr.shape[1]}x{arr.shape[0]}")
        src.close()
    except Exception as e:
        line("screen capture", False, str(e))
    try:
        from .control import win32
        win32.Win32Backend()
        line("input injection (SendInput)", True, "administrator" if win32.is_admin() else "standard user (cannot control elevated windows)")
    except Exception as e:
        line("input injection (SendInput)", False, str(e))
    if sys.platform == "win32":  # the always-on part: service, credential provider, tunnel binary
        from .control.shell import run_hidden
        q = run_hidden(["sc", "query", "RemoteLinkService"]).stdout or ""
        if paths.use_shared():
            line("RemoteLink service", "RUNNING" in q, "" if "RUNNING" in q else "(not running - start it with: sc start RemoteLinkService)")
            import winreg
            try:
                winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Authentication\Credential Providers\{A1F2E3D4-5B6C-47D8-9A1B-2C3D4E5F6071}"))
                line("credential provider registered", True, "(offers the unlock tile on the lock screen)")
            except OSError:
                line("credential provider registered", False, "(remote unlock unavailable - re-run install.ps1 as administrator)")
            exe = None
            from .network.tunnel import TunnelManager
            exe = TunnelManager.exe(type("A", (), {"cfg": ConfigStore()})())
            print(f"[{'ok' if exe else 'warn'}] cloudflared {exe or 'not installed: the automatic internet tunnel is unavailable'}")
        else:
            print("[info] standalone mode (no service): no remote unlock and no reachability before sign-in. Run install.ps1 for the full setup.")
    cfg = ConfigStore().get()
    import socket
    for name, port in (("public port", cfg.port), ("loopback port", cfg.loopback_port), ("viewer port", cfg.local_ui_port)):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                line(f"{name} {port} free", True)
            except OSError as e:
                print(f"[info] {name} {port} is in use ({e}) - fine if RemoteLink is already running")
    print("\nAll required checks passed." if ok else "\nSome required checks failed - see the troubleshooting guide.")
    return 0 if ok else 1


def create_account_cli() -> int:
    from .security.accounts import AuthService
    from .security.secure_store import SecureStore
    from .security.tokens import TokenService
    store = SecureStore()
    auth = AuthService(store, TokenService(store))
    if auth.has_account():
        print(f"An account ('{auth.username()}') already exists. Use the settings window to change it.")
        return 1
    user = input("Username: ").strip()
    pw = getpass.getpass("Password: ")
    if pw != getpass.getpass("Repeat password: "):
        print("Passwords do not match")
        return 1
    try:
        auth.create_account(user, pw)
    except ValueError as e:
        print(e)
        return 1
    print("Account created.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="remotelink_agent", description="RemoteLink Windows agent")
    ap.add_argument("--background", action="store_true", help="start hidden in the tray")
    ap.add_argument("--console", action="store_true", help="also log to the console")
    ap.add_argument("--no-ui", action="store_true", help="headless: no tray icon / window")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--create-account", action="store_true")
    ap.add_argument("--install-startup", action="store_true")
    ap.add_argument("--remove-startup", action="store_true")
    ap.add_argument("--service-console", action="store_true", help="run the RemoteLink service host in this console (development)")
    ap.add_argument("--migrate-to-machine-scope", action="store_true", help="(installer) move per-user state to %%ProgramData%%")
    ap.add_argument("--clear-unlock", action="store_true", help="(uninstaller) delete the stored Windows credential used for remote unlock")
    ap.add_argument("--service-status", action="store_true", help="print the service's view of the host state and unlock readiness")
    args = ap.parse_args(argv)

    if args.migrate_to_machine_scope:
        from .migrate import migrate
        for line in migrate():
            print(line)
        print("OK")
        return 0
    if args.clear_unlock:
        from .service import ipc
        try:
            r = ipc.call_json(ipc.BROKER_PIPE, {"t": "vault.clear"}, 5)
            print("OK" if r.get("ok") else f"FAILED: {r}")
            return 0 if r.get("ok") else 1
        except ipc.IpcError:  # service not running: remove the LSA secret directly (works as administrator)
            from .service.vault import CredentialVault
            CredentialVault().clear()
            print("OK")
            return 0
    if args.service_console:
        from .service.host import run_console
        rllog.setup("INFO", console=True)
        return run_console()
    if args.service_status:
        import json
        from .service import ipc
        try:
            print(json.dumps(ipc.call_json(ipc.BROKER_PIPE, {"t": "status"}, 4), indent=2))
            return 0
        except ipc.IpcError as e:
            print(f"The RemoteLink service is not reachable: {e}")
            return 1

    if args.install_startup or args.remove_startup:
        ok, msg = startup.set_enabled(args.install_startup)
        print("OK" if ok else f"FAILED: {msg}")
        return 0 if ok else 1
    rllog.setup(ConfigStore().get().log_level, console=args.console or args.selftest)
    if args.selftest:
        return selftest()
    if args.create_account:
        return create_account_cli()

    from .singleton import SingleInstance
    single = SingleInstance()
    if not single.first:
        single.signal_existing()
        print("RemoteLink is already running.")
        return 0
    from .runtime import AgentRuntime
    rt = AgentRuntime()
    rt.start()
    if rt.agent is None:
        print(f"RemoteLink failed to start: {rt.error}")
        return 1
    if args.no_ui:
        try:
            rt.join()
        except KeyboardInterrupt:
            rt.stop()
        return 0
    try:
        from .ui.settings_window import SettingsWindow
        from .ui.tray import Tray
    except Exception as e:  # tkinter missing: keep serving without a UI
        logging.getLogger(__name__).warning("UI unavailable (%s); running headless", e)
        rt.join()
        return 0

    def quit_all() -> None:
        tray.stop()
        rt.stop()
        win.destroy()

    win = SettingsWindow(rt, quit_all)
    tray = Tray(rt, win)
    win.tray = tray
    has_tray = tray.start()
    single.listen(lambda: win.post(win.show))
    if args.background and has_tray and rt.agent.auth.has_account():
        win.hide()
    else:
        win.show()
    win.mainloop()
    rt.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
