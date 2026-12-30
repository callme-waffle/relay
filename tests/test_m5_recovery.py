import io
import runpy
import sqlite3
from pathlib import Path

import pytest
from conftest import client
from test_mcp import call
from test_past import local, original
from test_tools import setup_tools

from notification_collector import processing
from notification_collector.database import connect, initialize
from notification_collector.main import create_app

storage = runpy.run_path(str(Path(__file__).parents[1] / "scripts/storage.py"))


def test_snapshot_includes_uncheckpointed_jobs_and_grants(admin, path, tmp_path):
    key = setup_tools(admin)
    device = local(path)
    original(device, 1)
    assert processing.step(path)
    snapshot = io.BytesIO()
    with connect(path):
        original(device, 2)
        storage["backup"](path, snapshot)
    restored = tmp_path / "copy" / "collector.sqlite3"
    restored.parent.mkdir()
    snapshot.seek(0)
    storage["restore"](restored, snapshot)
    initialize(restored)
    assert call(restored, key, "lookup") == [{"number": "42"}]
    assert processing.step(restored) and not processing.step(restored)
    assert call(restored, key, "lookup") == [{"number": "42"}] * 2
    with client(create_app(restored, "ingest")) as new:
        response = new.post(
            "/notifications",
            headers={"Authorization": device.headers["authorization"]},
            json={"delivery_id": "2", "title": "안내", "body": "번호 42"},
        )
        assert response.json()["status"] == "duplicate"
    assert not processing.step(restored)
    with pytest.raises(FileExistsError):
        storage["restore"](restored, io.BytesIO())
    assert len(call(restored, key, "lookup")) == 2


@pytest.mark.parametrize("data", [b"", b"truncated file"])
def test_invalid_restore_keeps_volume_empty(tmp_path, data):
    with pytest.raises((sqlite3.DatabaseError, ValueError)):
        storage["restore"](tmp_path / "collector.sqlite3", io.BytesIO(data))
    assert not list(tmp_path.iterdir())
