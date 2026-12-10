"""Routes authenticated phone messages to the Windows controllers. Enforces the master switch and per-group
permissions from Config, validates every parameter, rate-limits input, and audit-logs sensitive actions."""
from __future__ import annotations

import asyncio
import base64
import io
import logging

from ..control import ActionError, wake
from ..security.ratelimit import TokenBucket

log = logging.getLogger(__name__)


def num(m: dict, key: str, lo: float, hi: float, default=None) -> float:
    v = m.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise ActionError("bad_param", key)
    return max(lo, min(hi, float(v)))


def need_confirm(m: dict) -> None:
    if m.get("confirm") is not True:
        raise ActionError("confirm_required", "This action must be confirmed on the phone")


class _Actor:
    """Stands in for a PhoneSession when a command is run locally (device_name is used by audit logs)."""

    def __init__(self, name: str) -> None:
        self.device_name = name


class Dispatcher:
    def __init__(self, agent) -> None:
        self.a = agent
        self._bucket = TokenBucket(rate=800, burst=1600)
        self._warned = False
        # type -> (handler, permission flag on Config or None)
        self.routes = {
            "in.move": (self._in_move, "allow_input"), "in.pos": (self._in_pos, "allow_input"),
            "in.btn": (self._in_btn, "allow_input"), "in.click": (self._in_click, "allow_input"),
            "in.wheel": (self._in_wheel, "allow_input"), "in.key": (self._in_key, "allow_input"),
            "in.text": (self._in_text, "allow_input"), "in.chord": (self._in_chord, "allow_input"),
            "in.release": (self._in_release, "allow_input"),
            "screen.start": (self._screen_start, "allow_screen"), "screen.stop": (self._screen_stop, "allow_screen"),
            "screen.config": (self._screen_config, "allow_screen"),
            "screen.fallback": (self._screen_fallback, "allow_screen"),
            "rtc.answer": (self._rtc_answer, "allow_screen"), "rtc.ice": (self._rtc_ice, "allow_screen"),
            "sys.volume.get": (self._vol_get, "allow_system"), "sys.volume.set": (self._vol_set, "allow_system"),
            "sys.volume.mute": (self._vol_mute, "allow_system"), "sys.volume.step": (self._vol_step, "allow_system"),
            "sys.media": (self._media, "allow_system"),
            "sys.brightness.get": (self._br_get, "allow_system"), "sys.brightness.set": (self._br_set, "allow_system"),
            "sys.lock": (self._lock, "allow_system"), "sys.screenshot": (self._screenshot, "allow_system"),
            "sys.info": (self._info, None), "sys.wake.diag": (self._wake_diag, "allow_system"),
            "sys.wake.prepare": (self._wake_prepare, "allow_system"),
            "sys.sleep": (self._power("sleep"), "allow_power"), "sys.hibernate": (self._power("hibernate"), "allow_power"),
            "sys.restart": (self._power("restart"), "allow_power"), "sys.shutdown": (self._power("shutdown"), "allow_power"),
            "sys.signout": (self._power("signout"), "allow_power"), "sys.power.cancel": (self._power_cancel, "allow_power"),
            "app.windows": (self._app_windows, "allow_apps"), "app.start_menu": (self._app_start, "allow_apps"),
            "app.launch": (self._app_launch, "allow_apps"), "app.window": (self._app_window, "allow_apps"),
            "app.kill": (self._app_kill, "allow_apps"), "app.run": (self._app_run, "allow_run_command"),
            "host.info": (self._host_info, None), "host.status": (self._host_status, None),
        }

    # ---- command surface for local callers (future AI / automation layer) -------------------------------
    CONFIRM_REQUIRED = {"sys.sleep", "sys.hibernate", "sys.restart", "sys.shutdown", "sys.signout", "app.kill"}
    PHONE_ONLY = ("screen.", "rtc.", "host.status")

    def catalog(self) -> list[dict]:
        """Machine-readable list of every command (name, permission switch, whether it needs explicit confirmation).
        A future AI layer can turn this into tool definitions without touching the control core."""
        return [{"name": n, "permission": flag, "needs_confirm": n in self.CONFIRM_REQUIRED,
                 "doc": (getattr(fn, "__doc__", None) or "").strip()}
                for n, (fn, flag) in sorted(self.routes.items()) if not n.startswith(self.PHONE_ONLY)]

    async def execute(self, t: str, params: dict | None = None, actor: str = "local") -> dict:
        """Run a command without a phone session. Same validation, permission switches, confirmation rules and
        audit logging as phone requests; raises ActionError on refusal."""
        route = self.routes.get(t)
        if route is None or t.startswith(self.PHONE_ONLY):
            raise ActionError("unknown_type", t)
        fn, flag = route
        cfg = self.a.cfg.get()
        if not cfg.remote_control_enabled:
            raise ActionError("remote_control_disabled")
        if flag and not getattr(cfg, flag):
            raise ActionError("disabled_on_laptop", flag)
        log.info("AUDIT command %s by %s", t, actor)
        return await fn(_Actor(actor), dict(params or {})) or {}

    # ---- entry points ----------------------------------------------------------------------------
    async def handle(self, s, m: dict) -> None:
        t = m.get("t")
        if not isinstance(t, str) or len(t) > 40:
            return
        if t == "ping":
            if isinstance(m.get("rtt"), (int, float)):
                s.rtt_ms = float(m["rtt"])
            await s.send({"t": "pong", "ts": m.get("ts")})
            return
        if t == "res":
            return s.resolve(m)
        if t == "auth.refresh":
            return await s.renew(m)
        if t.startswith("ph."):
            return await self.a.local_ui.on_phone_message(s, m)
        rid = m.get("id")
        route = self.routes.get(t)
        if route is None:
            return await s.respond(rid, False, err="unknown_type")
        fn, flag = route
        cfg = self.a.cfg.get()
        if not cfg.remote_control_enabled:
            return await s.respond(rid, False, err="remote_control_disabled", message="Remote control is paused on the laptop")
        if flag and not getattr(cfg, flag):
            return await s.respond(rid, False, err="disabled_on_laptop", message=f"'{flag}' is turned off in the laptop settings")
        if t.startswith("in.") and not self._bucket.allow():
            if not self._warned:
                log.warning("input rate limit hit; dropping excess events")
                self._warned = True
            return
        if rid is None:  # fire-and-forget event (mouse/keyboard): run inline for lowest latency
            try:
                await fn(s, m)
            except ActionError as e:
                log.debug("%s rejected: %s", t, e.code)
            except Exception:
                log.exception("handler %s failed", t)
        else:  # request: may be slow (PowerShell, screenshots) -> do not block the receive loop
            s.spawn(self._request(s, t, fn, m, rid))

    async def handle_binary(self, s, payload: bytes) -> None:
        if payload[:1] == b"\x30":  # phone screen frame (laptop -> phone viewing)
            await self.a.local_ui.on_phone_frame(payload)

    async def _request(self, s, t, fn, m, rid) -> None:
        try:
            data = await fn(s, m)
            await s.respond(rid, True, data if isinstance(data, dict) else {})
        except ActionError as e:
            await s.respond(rid, False, err=e.code, message=e.message)
        except Exception as e:
            log.exception("request %s failed", t)
            await s.respond(rid, False, err="internal_error", message=type(e).__name__)

    def _blocking(self, fn, *args):
        return asyncio.get_running_loop().run_in_executor(self.a.executor, fn, *args)

    # ---- input ---------------------------------------------------------------------------------------
    async def _in_move(self, s, m):
        self.a.input.move_rel(num(m, "dx", -3000, 3000, 0), num(m, "dy", -3000, 3000, 0))

    async def _in_pos(self, s, m):
        self.a.input.move_norm(num(m, "x", 0, 1), num(m, "y", 0, 1))

    async def _in_btn(self, s, m):
        self.a.input.button(str(m.get("b", "left")), bool(m.get("d")))

    async def _in_click(self, s, m):
        self.a.input.click(str(m.get("b", "left")), int(num(m, "n", 1, 3, 1)))

    async def _in_wheel(self, s, m):
        self.a.input.wheel(num(m, "dx", -50, 50, 0), num(m, "dy", -50, 50, 0))

    async def _in_key(self, s, m):
        self.a.input.key(int(num(m, "vk", 1, 254)), bool(m.get("d")))

    async def _in_text(self, s, m):
        if not isinstance(m.get("s"), str):
            raise ActionError("bad_param", "s")
        self.a.input.text(m["s"])

    async def _in_chord(self, s, m):
        mods = [x for x in (m.get("mods") or []) if isinstance(x, str)][:4]
        vk = int(num(m, "vk", 1, 254)) if "vk" in m else None
        ch = m.get("ch") if isinstance(m.get("ch"), str) and m.get("ch") else None
        self.a.input.chord(mods, vk, ch)

    async def _in_release(self, s, m):
        self.a.input.release_all()

    # ---- screen ----------------------------------------------------------------------------------------
    async def _screen_start(self, s, m):
        return await s.screen.start(m)

    async def _screen_stop(self, s, m):
        await s.screen.stop()
        return {}

    async def _screen_config(self, s, m):
        return await s.screen.config(m)

    async def _screen_fallback(self, s, m):
        await s.screen.on_fallback(m)

    async def _rtc_answer(self, s, m):
        await s.screen.on_answer(m)

    async def _rtc_ice(self, s, m):
        await s.screen.on_ice(m)

    # ---- system ------------------------------------------------------------------------------------------
    async def _vol_get(self, s, m):
        return {"volume": await self._blocking(self.a.system.get_volume)}

    async def _vol_set(self, s, m):
        await self._blocking(self.a.system.set_volume, int(num(m, "level", 0, 100)))
        return {"volume": await self._blocking(self.a.system.get_volume)}

    async def _vol_mute(self, s, m):
        await self._blocking(self.a.system.set_mute, bool(m.get("muted")))
        return {"volume": await self._blocking(self.a.system.get_volume)}

    async def _vol_step(self, s, m):
        await self._blocking(self.a.system.step_volume, int(num(m, "delta", -50, 50)))
        return {"volume": await self._blocking(self.a.system.get_volume)}

    async def _media(self, s, m):
        self.a.system.media(str(m.get("action")))

    async def _br_get(self, s, m):
        return {"brightness": await self._blocking(self.a.system.get_brightness)}

    async def _br_set(self, s, m):
        await self._blocking(self.a.system.set_brightness, int(num(m, "level", 0, 100)))
        return {"brightness": await self._blocking(self.a.system.get_brightness)}

    async def _lock(self, s, m):
        log.info("AUDIT lock requested by %s", s.device_name)
        self.a.system.lock()

    async def _screenshot(self, s, m):
        return await self._blocking(self._take_screenshot, int(num(m, "monitor", 1, 16, 1)))

    @staticmethod
    def _take_screenshot(monitor: int) -> dict:
        from PIL import Image
        from ..stream.capture import new_mss
        with new_mss() as sct:
            mons = sct.monitors
            shot = sct.grab(mons[monitor if 1 <= monitor < len(mons) else 1])
            img = Image.frombuffer("RGB", shot.size, shot.bgra, "raw", "BGRX", 0, 1)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=88)
        return {"image": base64.b64encode(buf.getvalue()).decode(), "w": img.width, "h": img.height, "mime": "image/jpeg"}

    async def _info(self, s, m):
        return {"host": self.a.host_info()}

    async def _wake_diag(self, s, m):
        return await self._blocking(wake.diagnose)

    async def _wake_prepare(self, s, m):
        return {"adapters": await self._blocking(wake.prepare)}

    def _power(self, action: str):
        async def handler(s, m):
            need_confirm(m)
            log.warning("AUDIT power action '%s' requested by phone '%s'", action, s.device_name)
            fn = getattr(self.a.system, action)
            if action in ("sleep", "hibernate", "signout"):  # let the reply reach the phone first
                asyncio.get_running_loop().call_later(1.5, lambda: self.a.executor.submit(fn))
            else:
                await self._blocking(fn)
            return {"scheduled": action, "cancel_within_s": 10 if action in ("restart", "shutdown") else 0}
        return handler

    async def _power_cancel(self, s, m):
        await self._blocking(self.a.system.cancel_power)
        log.warning("AUDIT power action cancelled by %s", s.device_name)

    # ---- apps --------------------------------------------------------------------------------------------
    async def _app_windows(self, s, m):
        return {"windows": await self._blocking(self.a.apps.windows)}

    async def _app_start(self, s, m):
        return {"apps": await self._blocking(self.a.apps.start_apps, bool(m.get("refresh")))}

    async def _app_launch(self, s, m):
        log.info("AUDIT launch %s", str(m.get("app_id"))[:80])
        await self._blocking(self.a.apps.launch, str(m.get("app_id", "")))

    async def _app_window(self, s, m):
        await self._blocking(self.a.apps.window, int(num(m, "hwnd", 1, 2**62)), str(m.get("action")))

    async def _app_kill(self, s, m):
        need_confirm(m)
        log.warning("AUDIT end task pid=%s by %s", m.get("pid"), s.device_name)
        await self._blocking(self.a.apps.kill, int(num(m, "pid", 1, 2**31)), bool(m.get("force")))

    async def _app_run(self, s, m):
        log.info("AUDIT run '%s'", str(m.get("command"))[:80])
        await self._blocking(self.a.apps.run, str(m.get("command", "")))

    # ---- host ----------------------------------------------------------------------------------------------
    async def _host_info(self, s, m):
        return {"host": self.a.host_info()}

    async def _host_status(self, s, m):
        from ..control import telemetry
        return telemetry.snapshot()
