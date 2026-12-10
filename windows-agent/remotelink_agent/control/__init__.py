"""Windows control: input injection, system actions, application/window control, telemetry, wake diagnostics."""


class ActionError(Exception):
    """A controlled failure that is reported to the phone as {ok:false, err:code}."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code
