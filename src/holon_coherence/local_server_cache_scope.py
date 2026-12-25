from __future__ import annotations

from typing import Any, Protocol

from holon_coherence.host_local import LocalTarget
from holon_coherence.payload_cleaner import CleaningResult

__all__ = ["LOCAL_SERVER_NAMESPACE_MARK", "ScopedRequestInterceptor", "cache_namespace", "server_scope_of"]

# why: "@" is refused in a server name, so a scoped namespace never equals a provider's or another server's
LOCAL_SERVER_NAMESPACE_MARK = "@local:"


def cache_namespace(provider: str, server_scope: str) -> str:
    if not server_scope:
        return provider
    return f"{provider}{LOCAL_SERVER_NAMESPACE_MARK}{server_scope}"


def server_scope_of(group: tuple[LocalTarget, ...]) -> str:
    return group[0].canonical


# why: an interceptor written before server scopes lacks the keyword, so only a scoped request is sent through this
class ScopedRequestInterceptor(Protocol):
    def intercept_request_with_stats(
        self, endpoint: str, request_json: dict[str, Any], server_scope: str = ""
    ) -> tuple[dict[str, Any], dict[str, Any] | None, CleaningResult | None]: ...

    def intercept_response(
        self,
        endpoint: str,
        request_json: dict[str, Any],
        response_json: dict[str, Any],
        status_code: int = 200,
        server_scope: str = "",
    ) -> None: ...
