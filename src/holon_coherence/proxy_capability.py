from __future__ import annotations

__all__ = [
    "CAPABILITY_CONTRACT_VERSION",
    "CAPABILITY_PATH",
    "LOCAL_SERVER_NAMES",
    "capability_document",
    "supports_local_server_names",
]

CAPABILITY_PATH = "/holon/api/capability"
CAPABILITY_CONTRACT_VERSION = 1
LOCAL_SERVER_NAMES = "local-server-names"


def capability_document() -> dict[str, object]:
    return {"contract_version": CAPABILITY_CONTRACT_VERSION, "features": [LOCAL_SERVER_NAMES]}


def supports_local_server_names(document: object) -> bool:
    if not isinstance(document, dict):
        return False
    features = document.get("features")
    return isinstance(features, list) and LOCAL_SERVER_NAMES in features
