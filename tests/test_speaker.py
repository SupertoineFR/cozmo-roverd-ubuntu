import asyncio
import json
import threading
from types import SimpleNamespace
import pytest
from cozmo_roverd.main import Bridge, speaker_state_path

def test_speaker_partial_update_and_persistence(tmp_path):
    b = object.__new__(Bridge)
    b.speaker = {"volume": 100, "sync1": False, "sync2": False}
    b.speaker_path = tmp_path / "speaker.json"
    b.robot = SimpleNamespace(lock=threading.RLock(), speaker_volume=65535)
    b.publish_state = lambda: None
    b.execute({"type": "speaker", "speaker": {"volume": 50, "sync1": True}})
    assert b.robot.speaker_volume == 32768
    b.execute({"type": "speaker", "speaker": {"sync2": True}})
    assert json.loads(b.speaker_path.read_text()) == {"volume": 50, "sync1": True, "sync2": True}
    for invalid in ({"volume": True}, {"volume": 101}, {"sync1": 1}, {"unknown": 1}):
        with pytest.raises(ValueError):
            b.set_speaker(invalid)
    assert b.robot.speaker_volume == 32768
    b.set_speaker({"volume": 0})
    assert b.robot.speaker_volume == 0
    b.set_speaker({"volume": 100})
    assert b.robot.speaker_volume == 65535


def test_service_speaker_state_uses_writable_state_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    assert speaker_state_path("/etc/cozmo-roverd.toml") == tmp_path / "speaker.json"
    b = object.__new__(Bridge)
    b.speaker = {"volume": 100, "sync1": False, "sync2": False}
    b.speaker_path = speaker_state_path("/etc/cozmo-roverd.toml")
    b.robot = SimpleNamespace(lock=threading.RLock(), speaker_volume=65535)
    b.publish_state = lambda: None
    b.set_speaker({"volume": 25})
    assert json.loads(b.speaker_path.read_text())["volume"] == 25
    assert b.robot.speaker_volume == 16384


def test_standalone_speaker_state_remains_per_config(tmp_path, monkeypatch):
    monkeypatch.delenv("STATE_DIRECTORY", raising=False)
    assert speaker_state_path(tmp_path / "config.toml") == tmp_path / "config.toml.speaker.json"
