from __future__ import annotations

from typing import Any


class Recorder:
    def __init__(self, *results: object) -> None:
        self._results = list(results)
        self._repeat: tuple[object] | None = None
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    @classmethod
    def returning(cls, result: object) -> Recorder:
        recorder = cls()
        recorder._repeat = (result,)
        return recorder

    def __call__(self, *args: object, **kwargs: object) -> object:
        self.calls.append((args, kwargs))
        if not self._results:
            if self._repeat is not None:
                return self._repeat[0]
            raise AssertionError(f"unexpected extra call: {args!r} {kwargs!r}")
        result = self._results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result
