import asyncio
import json
import threading
from types import SimpleNamespace
import pytest
from cozmo_roverd.main import Bridge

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
