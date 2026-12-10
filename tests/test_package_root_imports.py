import os
import subprocess
import sys

import pytest

import holon_coherence

SUBSYSTEM_MODULES = (
    "holon_coherence.ca_generator",
    "holon_coherence.experimental",
    "holon_coherence.experimental.openbrain_memory",
    "holon_coherence.experimental.rag_indexer",
    "holon_coherence.experimental.ringer_orchestrator",
    "holon_coherence.hybrid_cache",
    "holon_coherence.mitm_addon",
    "holon_coherence.payload_cleaner",
    "holon_coherence.proxy.addon",
)

PUBLIC_NAME_MODULES = {
    "HybridCacheStore": "holon_coherence.hybrid_cache",
    "JSONContextCleaner": "holon_coherence.payload_cleaner",
    "MITMProxyInterceptor": "holon_coherence.proxy.addon",
    "OpenBrainMemory": "holon_coherence.experimental.openbrain_memory",
    "RAGCodebaseIndexer": "holon_coherence.experimental.rag_indexer",
    "RingerOrchestrator": "holon_coherence.experimental.ringer_orchestrator",
    "generate_root_ca": "holon_coherence.ca_generator",
}

CORE_NAMES = [
    "HybridCacheStore",
    "JSONContextCleaner",
    "MITMProxyInterceptor",
    "generate_root_ca",
]

EXPERIMENTAL_NAMES = [
    "OpenBrainMemory",
    "RAGCodebaseIndexer",
    "RingerOrchestrator",
]

PARTITION_NAMES = ("__core__", "__experimental__")


def _run_fresh(code: str) -> str:
    # why: the child interpreter must resolve the same holon_coherence source tree as this test session
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env)
    return result.stdout


def test_importing_package_root_loads_no_subsystem_module() -> None:
    stdout = _run_fresh(
        "import sys, holon_coherence\n"
        "for name in sorted(sys.modules):\n"
        "    if name.startswith(('holon_coherence.', 'mitmproxy')):\n"
        "        print(name)\n"
    )
    loaded = stdout.split()
    offending = [
        name for name in loaded if name in SUBSYSTEM_MODULES or name == "mitmproxy" or name.startswith("mitmproxy.")
    ]
    assert not offending, f"importing holon_coherence eagerly loaded: {offending}"


def test_public_names_resolve_to_defining_module_objects() -> None:
    public_names = [n for n in holon_coherence.__all__ if n not in PARTITION_NAMES]
    assert set(public_names) == set(PUBLIC_NAME_MODULES)

    lines = ["import importlib"]
    for name in public_names:
        module_path = PUBLIC_NAME_MODULES[name]
        lines.append(f"from holon_coherence import {name}")
        lines.append(f"assert {name} is importlib.import_module({module_path!r}).{name}, {name!r}")
    lines.append("print('ok')")
    assert _run_fresh("\n".join(lines)).strip() == "ok"


def test_unknown_package_root_attribute_raises_attribute_error() -> None:
    with pytest.raises(AttributeError, match="holon_coherence"):
        _ = holon_coherence.NoSuchPublicName
    with pytest.raises(ImportError):
        exec("from holon_coherence import NoSuchPublicName")


def test_core_and_experimental_partition_public_names() -> None:
    assert holon_coherence.__core__ == CORE_NAMES
    assert holon_coherence.__experimental__ == EXPERIMENTAL_NAMES
    assert set(CORE_NAMES).isdisjoint(EXPERIMENTAL_NAMES)
    assert set(CORE_NAMES) | set(EXPERIMENTAL_NAMES) == {n for n in holon_coherence.__all__ if n not in PARTITION_NAMES}
    assert sorted(dir(holon_coherence)) == sorted(holon_coherence.__all__)
