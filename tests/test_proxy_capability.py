from __future__ import annotations

import json

import pytest

from holon_coherence.proxy_capability import (
    CAPABILITY_PATH,
    LOCAL_SERVER_NAMES,
    capability_document,
    supports_local_server_names,
)


def test_capability_document_round_trips_through_json() -> None:
    document = json.loads(json.dumps(capability_document()))
    assert supports_local_server_names(document)
    assert LOCAL_SERVER_NAMES in document["features"]


def test_capability_path_is_under_the_proxy_api() -> None:
    assert CAPABILITY_PATH.startswith("/holon/api/")


@pytest.mark.parametrize(
    "document",
    [
        None,
        [LOCAL_SERVER_NAMES],
        "<html><body>404 page not found</body></html>",
        {},
        {"features": []},
        {"features": "local-server-names"},
        {"features": ["other-feature"]},
        {"feature": [LOCAL_SERVER_NAMES]},
    ],
    ids=["none", "list", "html", "empty", "no-features", "string-features", "other-feature", "misspelled-key"],
)
def test_anything_but_a_document_listing_the_feature_is_refused(document: object) -> None:
    assert not supports_local_server_names(document)
