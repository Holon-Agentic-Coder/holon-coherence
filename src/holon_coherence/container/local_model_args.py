from __future__ import annotations

LOCAL_MODEL_ENV_VAR = "HOLON_LOCAL_MODEL"


def local_model_container_args(local_model: str | None) -> list[str]:
    if not local_model:
        return []
    return ["-e", f"{LOCAL_MODEL_ENV_VAR}={local_model}"]
