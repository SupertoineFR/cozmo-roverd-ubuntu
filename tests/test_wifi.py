"""Wi-Fi recovery tests do not touch NetworkManager or real adapters."""
from types import SimpleNamespace

from cozmo_roverd import wifi


def config():
    return SimpleNamespace(interface="wlan2", ssid="Cozmo_TEST",
                           password="savedpassword")


def test_unplugged_adapter_is_retried_until_it_returns(monkeypatch):
    manager = wifi.Wifi(config())
    monkeypatch.setattr(manager, "ensure_mtu", lambda: None)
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
    monkeypatch.setattr(manager, "ensure_mtu", lambda: None)
    touched = []
    monkeypatch.setattr(manager, "active", lambda: True)
    monkeypatch.setattr(manager, "disconnect_other_cozmo_profiles",
                        lambda: touched.append("clean old"))
    monkeypatch.setattr(manager, "connect",
                        lambda: touched.append("reassociate"))
    manager.wait()
    assert touched == ["clean old"]


def test_activation_is_submitted_once_and_keeps_device_autoconnect_disabled(monkeypatch):
    manager = wifi.Wifi(config())
    monkeypatch.setattr(manager, "ensure_mtu", lambda: None)
    commands = []
    monkeypatch.setattr(manager, "verify", lambda: None)
    monkeypatch.setattr(manager, "disconnect_other_cozmo_profiles", lambda: None)

    def mock_nm(*args, **kwargs):
        commands.append((args, kwargs))
        return ""

    monkeypatch.setattr(wifi, "nm", mock_nm)
    monkeypatch.setattr(wifi.subprocess, "run", lambda *args, **kwargs:
                        SimpleNamespace(returncode=0))
    states = iter([(30, "--"), (50, manager.profile)])
    monkeypatch.setattr(manager, "activation_state", lambda: next(states))
    monkeypatch.setattr(manager, "wait_activation", lambda: True)
    manager.connect()
    assert (("--wait", "0", "connection", "up",
             manager.profile, "ifname", "wlan2"), {"timeout": 10}) in commands
    assert (("device", "set", "wlan2", "autoconnect", "no"), {}) in commands



def test_stale_nm_profile_does_not_mask_lost_physical_link(monkeypatch):
    manager = wifi.Wifi(config())
    monkeypatch.setattr(manager, "activation_state", lambda: (100, manager.profile))
    monkeypatch.setattr(manager, "link_state", lambda: False)
    assert not manager.active()
    monkeypatch.setattr(manager, "link_state", lambda: True)
    assert manager.active()


def test_physical_link_checks_the_configured_ssid(monkeypatch):
    manager = wifi.Wifi(config())
    result = SimpleNamespace(returncode=0, stdout="Connected to aa:bb:cc:dd:ee:ff\n\tSSID: OtherNetwork\n")
    monkeypatch.setattr(wifi.subprocess, "run", lambda *a, **kw: result)
    assert manager.link_state() is False
    result.stdout = "Connected to aa:bb:cc:dd:ee:ff\n\tSSID: Cozmo_TEST\n"
    assert manager.link_state() is True
    result.stdout = "Not connected.\n"
    assert manager.link_state() is False


def test_reroll_releases_only_owned_profile(monkeypatch):
    manager = wifi.Wifi(config())
    monkeypatch.setattr(manager, "verify", lambda: None)
    commands = []
    current = [manager.profile]
    def fake_nm(*args, **kwargs):
        commands.append(args)
        return current[0] if args[0] == "-g" else ""
    monkeypatch.setattr(wifi, "nm", fake_nm)
    manager.release_for_reroll()
    assert ("--wait", "10", "connection", "down", manager.profile) in commands
    commands.clear()
    current[0] = "unrelated-profile"
    manager.release_for_reroll()
    assert len(commands) == 1


def test_fresh_reroll_does_not_reuse_old_association(monkeypatch):
    manager = wifi.Wifi(config())
    calls = []
    monkeypatch.setattr(manager, "active", lambda: True)
    monkeypatch.setattr(manager, "connect", lambda: calls.append("activate"))
    monkeypatch.setattr(manager, "ensure_mtu", lambda: None)
    monkeypatch.setattr(manager, "link_state", lambda: True)
    monkeypatch.setattr(wifi, "nm", lambda *args, **kwargs: calls.append(args))
    manager.wait(fresh=True)
    assert calls == [("device", "wifi", "rescan", "ifname", "wlan2", "ssid", "Cozmo_TEST"), "activate"]


def test_fresh_reroll_retries_until_physical_association_confirmed(monkeypatch):
    manager = wifi.Wifi(config())
    links = iter([False, True])
    attempts = []
    monkeypatch.setattr(manager, "connect", lambda: attempts.append(1))
    monkeypatch.setattr(manager, "ensure_mtu", lambda: None)
    monkeypatch.setattr(manager, "link_state", lambda: next(links))
    monkeypatch.setattr(wifi, "nm", lambda *args, **kwargs: "")
    monkeypatch.setattr(wifi.time, "sleep", lambda _: None)
    manager.wait(fresh=True)
    assert attempts == [1, 1]


def test_existing_activation_is_not_interrupted_after_twenty_seconds(monkeypatch):
    manager = wifi.Wifi(config())
    monkeypatch.setattr(manager, "verify", lambda: None)
    # Simulate an activation already scanning for 45 more seconds.
    states = iter([(50, manager.profile)] * 46 + [(70, manager.profile), (100, manager.profile)])
    monkeypatch.setattr(manager, "activation_state", lambda: next(states))
    monkeypatch.setattr(manager, "link_state", lambda: True)
    delays = []
    monkeypatch.setattr(wifi.time, "sleep", delays.append)
    def forbidden(*args, **kwargs):
        raise AssertionError("Must not reconfigure or restart an active attempt")
    monkeypatch.setattr(wifi, "nm", forbidden)
    monkeypatch.setattr(wifi.subprocess, "run", forbidden)
    manager.connect()
    assert len(delays) == 46


def test_associated_but_dhcp_pending_is_not_ready(monkeypatch):
    manager = wifi.Wifi(config())
    monkeypatch.setattr(manager, "activation_state", lambda: (70, manager.profile))
    monkeypatch.setattr(manager, "link_state", lambda: True)
    assert not manager.active()


def test_wait_activation_returns_on_terminal_failure(monkeypatch):
    manager = wifi.Wifi(config())
    states = iter([(50, manager.profile), (120, manager.profile)])
    monkeypatch.setattr(manager, "activation_state", lambda: next(states))
    monkeypatch.setattr(wifi.time, "sleep", lambda _: None)
    assert not manager.wait_activation()
