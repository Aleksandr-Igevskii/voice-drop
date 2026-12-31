"""Обновления: версия, разбор ответа GitHub, проверка SHA256 скачанного файла, фоновая проверка."""
import hashlib
import json
import os
import time

import pytest
import voice_drop_core as core

DEB = r"voice-drop_[0-9.]+_amd64\.deb"
EXE = r"VoiceDrop-Setup-[0-9.]+\.exe"


def release(tag="v1.3.0", assets=None, **kw):
    if assets is None:
        assets = [asset("voice-drop_1.3.0_amd64.deb", b"deb"), asset("VoiceDrop-Setup-1.3.0.exe", b"exe")]
    return {"tag_name": tag, "html_url": f"https://github.com/x/releases/tag/{tag}", "assets": assets, **kw}


def asset(name, data, digest=True):
    a = {"name": name, "browser_download_url": f"https://github.com/x/releases/download/v1.3.0/{name}"}
    if digest:
        a["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
    return a


def fetch_json(obj):
    def fetch(url):
        assert url == core.LATEST_API
        return json.dumps(obj).encode()
    return fetch


def test_app_version_from_repo():
    assert core.app_version() == open(os.path.join(os.path.dirname(core.__file__), "..", "VERSION")).read().strip()


@pytest.mark.parametrize("text,expected", [("1.2.0", (1, 2, 0)), ("v1.10", (1, 10)), (" V2.0.1 ", (2, 0, 1)),
                                           ("dev", None), ("1.2.0-rc1", None), ("", None), (None, None)])
def test_parse_version(text, expected):
    assert core.parse_version(text) == expected


def test_check_latest_newer_picks_platform_asset():
    deb = core.check_latest("1.2.0", DEB, fetch_json(release()))
    exe = core.check_latest("1.2.0", EXE, fetch_json(release()))
    assert deb["version"] == "1.3.0" and deb["name"] == "voice-drop_1.3.0_amd64.deb"
    assert deb["sha256"] == hashlib.sha256(b"deb").hexdigest()
    assert exe["name"] == "VoiceDrop-Setup-1.3.0.exe" and exe["page"].endswith("v1.3.0")


@pytest.mark.parametrize("current", ["1.3.0", "1.10.0"])
def test_check_latest_not_newer(current):
    assert core.check_latest(current, DEB, fetch_json(release())) is None


def test_check_latest_version_compare_is_numeric():
    assert core.check_latest("1.9.0", DEB, fetch_json(release("v1.10.0", [asset("voice-drop_1.10.0_amd64.deb", b"x")])))


def test_check_latest_skips_prerelease_and_missing_asset():
    assert core.check_latest("1.2.0", DEB, fetch_json(release(prerelease=True))) is None
    assert core.check_latest("1.2.0", DEB, fetch_json(release(assets=[asset("other.zip", b"")]))) is None


def test_check_latest_without_digest():
    assets = [asset("voice-drop_1.3.0_amd64.deb", b"", False)]
    info = core.check_latest("1.2.0", DEB, fetch_json(release(assets=assets)))
    assert info["sha256"] is None


def test_check_latest_unknown_current():
    with pytest.raises(ValueError, match="неизвестна"):
        core.check_latest("dev", DEB, fetch_json(release()))


def test_download_verified_ok(tmp_path):
    info = core.check_latest("1.2.0", DEB, fetch_json(release()))
    path = core.download_verified(info, str(tmp_path / "cache"), fetch=lambda url: b"deb")
    assert open(path, "rb").read() == b"deb" and path.endswith("voice-drop_1.3.0_amd64.deb")


def test_download_verified_rejects_tampered(tmp_path):
    info = core.check_latest("1.2.0", DEB, fetch_json(release()))
    with pytest.raises(ValueError, match="SHA256"):
        core.download_verified(info, str(tmp_path), fetch=lambda url: b"evil")
    assert os.listdir(tmp_path) == []


def test_download_verified_requires_digest_and_https(tmp_path):
    with pytest.raises(ValueError, match="SHA256"):
        core.download_verified({"sha256": None, "url": "https://x", "name": "a"}, str(tmp_path), fetch=lambda u: b"")
    with pytest.raises(ValueError, match="небезопасный"):
        core.download_verified({"sha256": "00", "url": "http://x", "name": "a"}, str(tmp_path), fetch=lambda u: b"")


def _wait(pred, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end and not pred():
        time.sleep(0.01)
    return pred()


def test_checker_respects_flag_and_announces_once():
    calls, found = [], []
    enabled = {"on": False}

    def fetch(url):
        calls.append(url)
        return json.dumps(release()).encode()

    c = core.UpdateChecker("1.2.0", DEB, enabled=lambda: enabled["on"], on_found=found.append, fetch=fetch)
    c.start(first_delay=0.01, interval=0.02)
    time.sleep(0.15)
    assert calls == []  # галочка выключена: в сеть не ходим
    enabled["on"] = True
    assert _wait(lambda: len(calls) >= 3)
    c.stop()
    assert [f["version"] for f in found] == ["1.3.0"]  # уведомили один раз
    assert c.found["version"] == "1.3.0"


def test_manual_check_does_not_announce():
    found = []
    c = core.UpdateChecker("1.2.0", DEB, enabled=lambda: True, on_found=found.append,
                           fetch=lambda url: json.dumps(release()).encode())
    assert c.check(announce=False)["version"] == "1.3.0"
    assert c.check()["version"] == "1.3.0"  # фоновая проверка потом не напоминает об этой же версии
    assert found == [] and c.found["version"] == "1.3.0"


def test_checker_survives_network_errors():
    found = []

    def fetch(url):
        raise OSError("нет сети")

    c = core.UpdateChecker("1.2.0", DEB, enabled=lambda: True, on_found=found.append, fetch=fetch)
    with pytest.raises(OSError):
        c.check()  # ручная проверка сообщает об ошибке
    c.start(first_delay=0.01, interval=0.02)
    time.sleep(0.1)
    c.stop()
    assert found == []
