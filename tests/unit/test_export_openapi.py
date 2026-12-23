# The OpenAPI export writes the same document the server serves, without a database.

import json
from pathlib import Path

import pytest

from app import export_openapi
from app.core.config import Settings
from app.main import createApp


def testExportWritesTheServersDocument(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, tmp_path: Path
) -> None:
    monkeypatch.setattr(export_openapi, "createApp", lambda: createApp(settings))
    target = tmp_path / "nested" / "openapi.json"
    assert export_openapi.main(["--out", str(target)]) == 0
    document = json.loads(target.read_text())
    assert document == createApp(settings).openapi()
    assert "/api/v1/me/notifications" in document["paths"]
    assert document["components"]["schemas"]["AuditEntity"]["enum"][0] == "user"
