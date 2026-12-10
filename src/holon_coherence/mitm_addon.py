from __future__ import annotations

try:
    from mitmproxy import ctx
except ImportError:
    ctx = None  # type: ignore[assignment]

from holon_coherence.proxy.addon import MitmproxyAddon, addons
from holon_coherence.settings import CoherenceSettings

CACHE_DIR = str(CoherenceSettings().cache_dir)


def _proxy_own_ports(addon: MitmproxyAddon | None = None) -> tuple[int, ...]:
    inst = addon if addon is not None else MitmproxyAddon()
    return inst._proxy_own_ports()


__all__ = ["CACHE_DIR", "_proxy_own_ports", "addons", "ctx"]
