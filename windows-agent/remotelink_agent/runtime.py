"""Runs the asyncio agent in a background thread so a tkinter/tray UI can own the main thread."""
from __future__ import annotations

import asyncio
import logging
import threading

from .app import AgentApp

log = logging.getLogger(__name__)


class AgentRuntime:
    def __init__(self) -> None:
        self.agent: AgentApp | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.ready = threading.Event()
        self.error: str | None = None
        self._stop: asyncio.Event | None = None
        self._thread = threading.Thread(target=self._thread_main, name="agent-loop", daemon=True)

    def start(self) -> None:
        self._thread.start()
        self.ready.wait(20)

    def join(self) -> None:
        self._thread.join()

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception as e:
            log.exception("agent crashed")
            self.error = f"{type(e).__name__}: {e}"
            self.ready.set()

    async def _main(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._stop = asyncio.Event()
        self.agent = AgentApp()
        await self.agent.start()
        self.ready.set()
        await self._stop.wait()
        await self.agent.stop()

    def stop(self) -> None:
        if self.loop and self._stop:
            self.loop.call_soon_threadsafe(self._stop.set)

    # ---- thread-safe facade used by the UI ------------------------------------------------------------
    def status(self) -> dict:
        if self.agent is None:
            return {"starting": True, "error": self.error}
        try:
            return self.agent.status()
        except Exception as e:
            return {"starting": False, "error": f"{type(e).__name__}: {e}"}

    def set_paused(self, paused: bool) -> None:
        if self.agent:
            self.agent.cfg.update(remote_control_enabled=not paused)
            if paused and self.loop:
                p = self.agent.phone
                if p:
                    asyncio.run_coroutine_threadsafe(p.screen.stop(), self.loop)
                self.agent.input.release_all()

    def call(self, fn, *args) -> None:
        """Run fn(*args) on the agent's event loop thread (for asyncio-bound objects such as updaters)."""
        if self.loop:
            self.loop.call_soon_threadsafe(fn, *args)

    def open_viewer(self) -> None:
        if self.agent:
            self.agent.local_ui.open_browser()

    def open_pairing(self, seconds: int = 600) -> None:
        if self.agent:
            self.agent.auth.open_pairing(seconds)
