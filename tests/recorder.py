from __future__ import annotations


class Recorder:
    def __init__(self, *results: object) -> None:
        self._results = list(results)
        self.calls: list[tuple[tuple, dict]] = []

    def __call__(self, *args: object, **kwargs: object) -> object:
        self.calls.append((args, kwargs))
        if not self._results:
            raise AssertionError(f"unexpected extra call: {args!r} {kwargs!r}")
        result = self._results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result
