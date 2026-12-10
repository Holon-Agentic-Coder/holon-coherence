import importlib

__core__ = [
    "HybridCacheStore",
    "JSONContextCleaner",
    "MITMProxyInterceptor",
    "generate_root_ca",
]

__experimental__ = [
    "OpenBrainMemory",
    "RAGCodebaseIndexer",
    "RingerOrchestrator",
]

__all__ = [
    "HybridCacheStore",
    "JSONContextCleaner",
    "MITMProxyInterceptor",
    "OpenBrainMemory",
    "RAGCodebaseIndexer",
    "RingerOrchestrator",
    "__core__",
    "__experimental__",
    "generate_root_ca",
]

_MODULE_BY_PUBLIC_NAME = {
    "HybridCacheStore": "holon_coherence.hybrid_cache",
    "JSONContextCleaner": "holon_coherence.payload_cleaner",
    "MITMProxyInterceptor": "holon_coherence.proxy.addon",
    "OpenBrainMemory": "holon_coherence.experimental.openbrain_memory",
    "RAGCodebaseIndexer": "holon_coherence.experimental.rag_indexer",
    "RingerOrchestrator": "holon_coherence.experimental.ringer_orchestrator",
    "generate_root_ca": "holon_coherence.ca_generator",
}


def __getattr__(name: str) -> object:
    module_path = _MODULE_BY_PUBLIC_NAME.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(importlib.import_module(module_path), name)


def __dir__() -> list[str]:
    return list(__all__)
