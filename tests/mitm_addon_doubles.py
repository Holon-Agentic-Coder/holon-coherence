from __future__ import annotations

from typing import Any


class DummyHeaders(dict[str, Any]):
    def get(self, key: Any, default: Any = None) -> Any:
        target = key.lower()
        for k, v in self.items():
            if k.lower() == target:
                return v
        return default

    def __delitem__(self, key: str) -> None:
        target = key.lower()
        for k in list(self.keys()):
            if k.lower() == target:
                super().__delitem__(k)


class DummyRequest:
    timestamp_start: float

    def __init__(  # noqa: PLR0913
        self,
        url: str = "http://localhost:8080/v1/messages",
        method: str = "POST",
        headers: dict[str, str] | None = None,
        text: str = "",
        host: str = "localhost",
        port: int = 8080,
        path: str = "/v1/messages",
    ) -> None:
        self.pretty_url = url
        self.url = url
        self.method = method
        self.headers = DummyHeaders(headers or {})
        self._text = text
        self.pretty_host = host
        self.host = host
        self.port = port
        self.path = path
        self.scheme = "http"

    def get_text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text


class DummyResponse:
    timestamp_first_byte: float
    timestamp_end: float

    def __init__(
        self,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        text: str = "",
    ) -> None:
        self.status_code = status_code
        self.headers = DummyHeaders(headers or {})
        self._text = text
        self.stream = None

    def get_text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text

    @classmethod
    def make(cls, status_code: int, content: bytes, headers: dict[str, str] | None = None) -> DummyResponse:
        return cls(status_code=status_code, headers=headers or {}, text=content.decode("utf-8"))


class DummyFlow:
    last_chunk_time: float | None

    def __init__(
        self,
        request: DummyRequest | None = None,
        response: DummyResponse | None = None,
    ) -> None:
        self.id = "flow-test-1"
        self.request = request or DummyRequest()
        self.response = response or DummyResponse()
        self.Response = DummyResponse
        self.provider = "unknown"
        self.raw_request_data = None
        self.req_data = None
        self.cleaner_result = None
        self.request_start_time: float | None = None
        self.response_headers_time: float | None = None
        self.first_chunk_time: float | None = None
        self.sse_chunks: list[bytes] | None = None
        self.sse_bytes = 0
        self.is_cached = False
        self.is_gemini_bridged = False
