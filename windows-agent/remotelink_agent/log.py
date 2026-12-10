"""Logging: rotating file + in-memory ring buffer (shown in the settings window). Secrets are redacted."""
from __future__ import annotations

import collections
import logging
import logging.handlers
import re
import sys

from . import paths

_SECRET_RE = re.compile(
    r'("?(?:password|refresh|access|token|secret|dnstoken)"?\s*[:=]\s*)("[^"]*"|[^\s,}]+)', re.I
)


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            return True
        red = _SECRET_RE.sub(r'\1"***"', msg)
        if red != msg:
            record.msg, record.args = red, ()
        return True


class RingHandler(logging.Handler):
    def __init__(self, capacity: int = 1500) -> None:
        super().__init__()
        self.buffer: collections.deque[str] = collections.deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.buffer.append(self.format(record))
        except Exception:
            pass

    def lines(self) -> list[str]:
        return list(self.buffer)


RING = RingHandler()


def setup(level: str = "INFO", console: bool = False, directory=None, filename: str = "agent.log") -> None:
    """directory/filename let the service log to %ProgramData%\\RemoteLink\\logs\\service.log instead of the user's folder."""
    paths.ensure_dirs()
    log_dir = directory or paths.logs_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level.upper())
    for h in list(root.handlers):
        root.removeHandler(h)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    handlers: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            log_dir / filename, maxBytes=1_000_000, backupCount=5, encoding="utf-8"
        ),
        RING,
    ]
    if console and sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(RedactFilter())
        root.addHandler(h)
    for noisy in ("aioice", "aiortc", "PIL", "asyncio", "av"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
