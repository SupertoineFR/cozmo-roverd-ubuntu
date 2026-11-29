"""Wi-Fi recovery tests do not touch NetworkManager or real adapters."""
from types import SimpleNamespace

from cozmo_roverd import wifi


def config():
    return SimpleNamespace(interface="wlan2", ssid="Cozmo_TEST",
                           password="savedpassword")


def test_unplugged_adapter_is_retried_until_it_returns(monkeypatch):
    manager = wifi.Wifi(config())
    attempts = []
    delays = []

    monkeypatch.setattr(manager, "active", lambda: False)

    def reconnect():
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError("Wi-Fi device missing")

    monkeypatch.setattr(manager, "connect", reconnect)
    monkeypatch.setattr(wifi.time, "sleep", delays.append)
    manager.wait()
    assert len(attempts) == 3
    assert delays == [3, 3]


def test_active_wifi_is_reused_without_forced_reassociation(monkeypatch):
    manager = wifi.Wifi(config())
    touched = []
    monkeypatch.setattr(manager, "active", lambda: True)
    monkeypatch.setattr(manager, "disconnect_other_cozmo_profiles",
                        lambda: touched.append("clean old"))
    monkeypatch.setattr(manager, "connect",
                        lambda: touched.append("reassociate"))
    manager.wait()
    assert touched == ["clean old"]


def test_activation_is_bounded_and_keeps_device_autoconnect_disabled(monkeypatch):
    manager = wifi.Wifi(config())
    commands = []
    monkeypatch.setattr(manager, "verify", lambda: None)
    monkeypatch.setattr(manager, "disconnect_other_cozmo_profiles", lambda: None)

    def mock_nm(*args, **kwargs):
        commands.append((args, kwargs))
        return ""

    monkeypatch.setattr(wifi, "nm", mock_nm)
    monkeypatch.setattr(wifi.subprocess, "run", lambda *args, **kwargs:
                        SimpleNamespace(returncode=0))
    manager.connect()
    assert (("--wait", "20", "connection", "up",
             manager.profile, "ifname", "wlan2"), {"timeout": 25}) in commands
    assert (("device", "set", "wlan2", "autoconnect", "no"), {}) in commands


def test_missing_ap_cycles_only_after_three_minutes(monkeypatch):
    manager = wifi.Wifi(config())
    now = [0]
    cycles = []
    manager.on_missing_ap = lambda: cycles.append(now[0])
    monkeypatch.setattr(manager, "active", lambda: False)
    monkeypatch.setattr(manager, "ap_visible", lambda: False)
    monkeypatch.setattr(manager, "verify", lambda: None)
    monkeypatch.setattr(wifi.time, "monotonic", lambda: now[0])
    for moment in (0, 60, 179, 180, 181, 359, 360):
        now[0] = moment
        manager.check_missing_ap()
    assert cycles == [180, 360]


def test_visible_ap_resets_timer_but_scan_errors_do_not(monkeypatch):
    manager = wifi.Wifi(config())
    cycles = []
    now = [0]
    manager.on_missing_ap = lambda: cycles.append(now[0])
    monkeypatch.setattr(manager, "active", lambda: False)
    monkeypatch.setattr(manager, "verify", lambda: None)
    monkeypatch.setattr(wifi.time, "monotonic", lambda: now[0])
    for moment, visible in ((0, False), (179, True), (180, False),
                            (359, None), (360, None), (539, False)):
        now[0] = moment
        monkeypatch.setattr(manager, "ap_visible", lambda: visible)
        manager.check_missing_ap()
    assert cycles == [360]


def test_missing_adapter_defers_dock_cycle(monkeypatch):
    manager = wifi.Wifi(config())
    manager.on_missing_ap = lambda: (_ for _ in ()).throw(AssertionError("unexpected cycle"))
    monkeypatch.setattr(manager, "active", lambda: False)
    monkeypatch.setattr(manager, "ap_visible", lambda: None)
    def missing():
        raise RuntimeError("adapter missing")
    monkeypatch.setattr(manager, "verify", missing)
    monkeypatch.setattr(wifi.time, "monotonic", lambda: 180)
    manager._missing_since = 0
    manager.check_missing_ap()
