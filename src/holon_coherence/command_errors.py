from __future__ import annotations


class CommandExit(Exception):
    def __init__(self, exit_code: int, message: str | None = None) -> None:
        super().__init__(exit_code, message)
        self.exit_code = exit_code
        self.message = message
