from __future__ import annotations

from holon_coherence.host_local import LocalTarget

__all__ = ["LOCAL_SERVER_NAMESPACE_MARK", "cache_namespace", "server_scope_of"]

# why: "@" is refused in a server name, so a scoped namespace never equals a provider's or another server's
LOCAL_SERVER_NAMESPACE_MARK = "@local:"


def cache_namespace(provider: str, server_scope: str) -> str:
    if not server_scope:
        return provider
    return f"{provider}{LOCAL_SERVER_NAMESPACE_MARK}{server_scope}"


def server_scope_of(group: tuple[LocalTarget, ...]) -> str:
    return group[0].canonical
