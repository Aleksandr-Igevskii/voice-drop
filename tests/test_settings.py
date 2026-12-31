"""Окно настроек: config.yaml, перевод значений формы в настройки, список микрофонов."""
import json
import sys
import types

import pytest
import voice_drop_core as core
import voice_drop_settings as ui


# ---------------------------------------------------------------- config.yaml
def _parser():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--key", default="KEY_CAPSLOCK")
    p.add_argument("--paste", default="shift+insert", choices=["shift+insert", "ctrl+v"])
    p.add_argument("--device", default=None)
    p.add_argument("--source", default=None)
    p.add_argument("--beep", action="store_true")
    p.add_argument("--no-beep", action="store_false", dest="beep")
    p.add_argument("--no-led", action="store_true")
    p.add_argument("--no-trailing-space", dest="trailing_space", action="store_false")
    p.add_argument("--audio-timeout", type=float, default=15.0)
    return p


def test_config_roundtrip_and_cli_override(tmp_path):
    path = str(tmp_path / "sub" / "config.yaml")
    core.save_config(path, {"device": "USB Mic: ÜÄ", "beep": True, "led": False}, _parser())
    text = open(path, encoding="utf-8").read()
    assert text.startswith("# Настройки Voice Drop") and "#   paste (shift+insert)" in text
    cfg, warnings = core.load_config(path)
    assert cfg == {"device": "USB Mic: ÜÄ", "beep": True, "led": False} and warnings == []
    p = _parser()
    defaults, bad = core.config_defaults(cfg, p)
    assert defaults == {"device": "USB Mic: ÜÄ", "beep": True, "no_led": True} and bad == []
    p.set_defaults(**defaults)
    args = p.parse_args(["--device", "Other"])  # командная строка важнее файла
    assert (args.device, args.beep, args.no_led) == ("Other", True, True)


def test_config_bad_values_are_skipped(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("paste: alt+v\nbeep: yes please\naudio_timeout: abc\nled: false\nfoo: 1\n", encoding="utf-8")
    cfg, warnings = core.load_config(str(path))
    assert "foo" not in cfg and any("foo" in w for w in warnings)
    defaults, bad = core.config_defaults(cfg, _parser())
    assert defaults == {"no_led": True}
    assert len(bad) == 3


def test_config_broken_or_missing_file(tmp_path):
    assert core.load_config(str(tmp_path / "nope.yaml")) == ({}, [])
    path = tmp_path / "config.yaml"
    path.write_text("key: [unclosed\n", encoding="utf-8")
    cfg, warnings = core.load_config(str(path))
    assert cfg == {} and "не прочитан" in warnings[0]
    path.write_text("- just\n- a list\n", encoding="utf-8")
    assert core.load_config(str(path))[0] == {}


def test_update_config_keeps_manual_keys_and_drops_defaults(tmp_path):
    path = str(tmp_path / "config.yaml")
    core.save_config(path, {"audio_timeout": 30.0, "beep": True, "key": "KEY_F12"}, _parser())
    cfg = core.update_config(path, {"beep": False, "key": "KEY_CAPSLOCK", "led": False}, _parser())
    assert cfg == {"audio_timeout": 30.0, "led": False}
    assert core.load_config(path)[0] == cfg


def test_migrate_old_args_file(tmp_path):
    old = tmp_path / "args"
    old.write_text('# мои настройки\n--device "USB Mic" --beep\n--no-led --paste ctrl+v\n', encoding="utf-8")
    new = str(tmp_path / "config.yaml")
    msg = core.migrate_args_file(str(old), new, _parser())
    assert "перенесены" in msg and not old.exists() and (tmp_path / "args.old").exists()
    assert core.load_config(new)[0] == {"device": "USB Mic", "paste": "ctrl+v", "beep": True, "led": False}
    assert core.migrate_args_file(str(old), new, _parser()) is None  # второй раз ничего не делает


def test_migrate_skips_unknown_options(tmp_path):
    old = tmp_path / "args"
    old.write_text("--beep --key KEY_F12\n--old-removed-flag\n", encoding="utf-8")
    new = str(tmp_path / "config.yaml")
    msg = core.migrate_args_file(str(old), new, _parser())
    assert "--old-removed-flag" in msg
    assert core.load_config(new)[0] == {"key": "KEY_F12", "beep": True}


def test_config_only_true_false_are_booleans(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("key: off\ndevice: no\nbeep: true\nled: False\n", encoding="utf-8")
    cfg, _ = core.load_config(str(path))
    assert cfg == {"key": "off", "device": "no", "beep": True, "led": False}
    core.save_config(str(path), {"key": "off"}, _parser())  # и записывается так, чтобы прочитаться строкой
    assert core.load_config(str(path))[0] == {"key": "off"}


def test_settings_window_watches_parent(monkeypatch):
    import os
    assert ui.parent_alive(None)
    assert ui.parent_alive(os.getppid())
    assert not ui.parent_alive(os.getppid() + 100000)


def test_run_settings_form_passes_parent_pid(monkeypatch):
    import os
    seen = {}

    def fake_run(cmd, input, **kw):
        seen.update(json.loads(input))
        return types.SimpleNamespace(returncode=1, stdout="", stderr="")
    monkeypatch.setattr("subprocess.run", fake_run)
    assert core.run_settings_form({"fields": []}) is None
    assert seen["parent_pid"] == os.getpid() and seen["lang"] in ("ru", "en")


def test_migrate_windows_args_and_unparsable(tmp_path):
    old = tmp_path / "args.txt"
    old.write_text('\ufeff--device "Mic (USB), MME"\n--no-trailing-space\n', encoding="utf-8")
    new = str(tmp_path / "config.yaml")
    core.migrate_args_file(str(old), new, _parser(), posix=False)
    assert core.load_config(new)[0] == {"device": "Mic (USB), MME", "trailing_space": False}
    bad = tmp_path / "bad"
    bad.write_text("--paste alt+v\n", encoding="utf-8")
    msg = core.migrate_args_file(str(bad), str(tmp_path / "other.yaml"), _parser())
    assert "пропущен" in msg and bad.exists()


# ---------------------------------------------------------------- форма → config.yaml
def _fields():
    return [
        core.mic_field([{"kind": "source", "value": "alsa_input.usb", "label": "USB Mic"}], None, None),
        core.choice_field("key", "Клавиша", "key", [("KEY_CAPSLOCK", "CapsLock"), ("KEY_F12", "F12")],
                          "KEY_CAPSLOCK", "KEY_CAPSLOCK", restart=True),
        core.flag_field("beep", "Сигналы", "beep", False),
        core.flag_field("space", "Пробел", "trailing_space", True),
    ]


def test_settings_unchanged():
    f = _fields()
    changes, changed = core.settings_to_config(f, {x["id"]: x["value"] for x in f})
    assert changes == {} and changed == set()


def test_settings_changed_values():
    values = {"mic": "source:alsa_input.usb", "key": "KEY_F12", "beep": True, "space": False}
    changes, changed = core.settings_to_config(_fields(), values)
    assert changes == {"device": None, "source": "alsa_input.usb", "key": "KEY_F12", "beep": True,
                       "trailing_space": False}
    assert changed == {"mic", "key", "beep", "space"}


def test_choice_field_keeps_manual_value():
    f = core.choice_field("model", "Модель", "model", core.MODELS, "my-org/my-model", core.MODELS[0][0])
    assert ["my-org/my-model", "my-org/my-model"] in f["options"]


def test_mic_field_current_value():
    f = core.mic_field([], "device", "USB Mic, MME")
    assert f["value"] == "device:USB Mic, MME"
    assert f["options"][0] == ["", core.DEFAULT_INPUT_LABEL]


# ---------------------------------------------------------------- форма: нормализация
def test_normalize_adds_missing_mic():
    form = ui.normalize({"fields": [core.mic_field([], "source", "gone")]})
    assert form["fields"][0]["options"][-1] == ["source:gone", "gone (не найден)"]


def test_normalize_drops_bad_fields_and_fixes_values():
    form = ui.normalize({"fields": [{"id": "x", "type": "nope"},
                                    {"id": "c", "type": "choice", "options": [["a", "A"]], "value": ""},
                                    {"id": "b", "type": "bool", "value": 1}]})
    assert [f["id"] for f in form["fields"]] == ["c", "b"]
    assert form["fields"][0]["value"] == "a" and form["fields"][1]["value"] is True


def test_label_value_roundtrip():
    f = ui.normalize({"fields": [core.choice_field("p", "P", "--p", [("a", "Первый"), ("b", "Второй")], "b", "a")]})
    field = f["fields"][0]
    assert ui.value_to_label(field, "b") == "Второй"
    assert ui.label_to_value(field, "Первый") == "a"


def test_run_settings_form_subprocess(tmp_path, monkeypatch):
    """Протокол с процессом окна: JSON в stdin, ответ в stdout; код 1 — отмена; иначе ошибка."""
    stub = tmp_path / "stub.py"
    stub.write_text(
        "import json, sys\n"
        "form = json.load(sys.stdin)\n"
        "mode = form['mode']\n"
        "if mode == 'save': print(json.dumps({'values': {'beep': True, 'name': 'Микрофон'}}))\n"
        "elif mode == 'cancel': sys.exit(1)\n"
        "else: raise ModuleNotFoundError(\"No module named 'tkinter'\")\n", encoding="utf-8")
    monkeypatch.setattr(core, "SETTINGS_SCRIPT", str(stub))
    assert core.run_settings_form({"mode": "save"}) == {"beep": True, "name": "Микрофон"}
    assert core.run_settings_form({"mode": "cancel"}) is None
    with pytest.raises(RuntimeError, match="tkinter"):
        core.run_settings_form({"mode": "crash"})


# ---------------------------------------------------------------- список микрофонов PortAudio
class FakeSD:
    def __init__(self, devices, hostapis, default_in):
        self._devices, self._apis = devices, hostapis
        self.default = types.SimpleNamespace(device=[default_in, -1], hostapi=0)

    def query_devices(self):
        return self._devices

    def query_hostapis(self):
        return self._apis


def _dev(name, api, ins):
    return {"name": name, "hostapi": api, "max_input_channels": ins}


def test_portaudio_inputs_default_hostapi_only():
    sd = FakeSD([_dev("Микрофон (Realtek)", 0, 2), _dev("Динамики", 0, 0), _dev("Микрофон (Realtek)", 1, 2),
                 _dev("USB Mic", 0, 1), _dev("USB Mic", 0, 1)],
                [{"name": "MME"}, {"name": "Windows WASAPI"}], default_in=0)
    assert core.portaudio_inputs(sd) == [
        {"kind": "device", "value": "Микрофон (Realtek), MME", "label": "Микрофон (Realtek)"},
        {"kind": "device", "value": "USB Mic, MME", "label": "USB Mic"}]


def test_portaudio_inputs_no_default_and_errors():
    sd = FakeSD([_dev("hw", 0, 2)], [{"name": "ALSA"}], default_in=-1)
    assert [d["label"] for d in core.portaudio_inputs(sd)] == ["hw"]
    broken = FakeSD([], [], 0)
    broken.query_devices = lambda: (_ for _ in ()).throw(OSError("PortAudio"))
    assert core.portaudio_inputs(broken) == []


def test_device_arg():
    assert core.device_arg("3") == 3 and core.device_arg(" 12 ") == 12
    assert core.device_arg("USB Mic") == "USB Mic" and core.device_arg(None) is None


# ---------------------------------------------------------------- Linux: pactl
@pytest.fixture
def vd(monkeypatch):
    import voice_drop
    monkeypatch.setattr(voice_drop.shutil, "which", lambda name: "/usr/bin/" + name)
    return voice_drop


def _run_returning(*results):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        code, out = results[len(calls) - 1]
        return types.SimpleNamespace(returncode=code, stdout=out)
    run.calls = calls
    return run


def test_pulse_sources_json(vd):
    data = [{"name": "alsa_output.pci.analog-stereo.monitor", "description": "Monitor of Speakers",
             "monitor_of_sink": "alsa_output.pci.analog-stereo"},
            {"name": "alsa_input.pci.analog-stereo", "description": "Встроенный микрофон", "monitor_of_sink": "n/a"},
            {"name": "bluez_input.headset", "description": "Гарнитура", "monitor_of_sink": None}]
    run = _run_returning((0, json.dumps(data, ensure_ascii=False).encode()))
    assert vd.pulse_sources(run) == [
        {"kind": "source", "value": "alsa_input.pci.analog-stereo", "label": "Встроенный микрофон"},
        {"kind": "source", "value": "bluez_input.headset", "label": "Гарнитура"}]


def test_pulse_sources_old_pactl(vd):
    short = b"1\talsa_output.x.monitor\tPipeWire\ts32le 2ch 48000Hz\tSUSPENDED\n2\talsa_input.x\tPipeWire\t-\tIDLE\n"
    run = _run_returning((1, b""), (0, short))
    assert vd.pulse_sources(run) == [{"kind": "source", "value": "alsa_input.x", "label": "alsa_input.x"}]


def test_pulse_sources_unavailable(vd, monkeypatch):
    def hang(cmd, **kw):
        raise vd.subprocess.TimeoutExpired(cmd, 5)
    assert vd.pulse_sources(hang) is None
    monkeypatch.setattr(vd.shutil, "which", lambda name: None)
    assert vd.pulse_sources(_run_returning()) is None


# ---------------------------------------------------------------- Linux: применение настроек
def _linux_app(vd, tmp_path, monkeypatch, **args):
    monkeypatch.setattr(vd, "CONFIG_FILE", str(tmp_path / "config.yaml"))
    monkeypatch.setattr(vd, "notify", lambda msg, **kw: None)
    app = vd.App.__new__(vd.App)
    defaults = dict(device=None, source=None, key="KEY_CAPSLOCK", model="gigaam-v3-e2e-rnnt",
                    quantization=None, paste="shift+insert", beep=False, no_led=False, trailing_space=True,
                    no_restore_clipboard=False, keep_mic_open=False,
                    update_check=True, lang="ru", autostart=True)
    app.args = types.SimpleNamespace(**{**defaults, **args})
    app.sd = FakeSD([], [], -1)
    app.feedback = vd.Feedback(beep=app.args.beep, led=not app.args.no_led)
    app.paster = types.SimpleNamespace(restore=True, combo=None, set_combo=lambda c: setattr(app.paster, "combo", c))
    app.session, app.stream = None, None
    app.stream_lock = vd.threading.RLock()
    app.reopen_pending = False
    app.restarted = False
    monkeypatch.setattr(app, "restart", lambda: setattr(app, "restarted", True), raising=False)
    monkeypatch.setattr(vd, "pulse_sources", lambda: [{"kind": "source", "value": "usb", "label": "USB"}])
    return app


def test_linux_apply_live_settings(vd, tmp_path, monkeypatch):
    app = _linux_app(vd, tmp_path, monkeypatch)
    fields = app._settings_fields()
    values = {f["id"]: f["value"] for f in fields} | {"mic": "source:usb", "beep": True, "paste": "ctrl+v",
                                                       "restore": False, "led": False, "updates": False}
    app.apply_settings(fields, values)
    assert not app.restarted
    assert (app.args.source, app.args.device) == ("usb", None)
    assert app.feedback.beep and not app.feedback.led and app.paster.combo == "ctrl+v" and not app.paster.restore
    assert not app.args.update_check
    assert core.load_config(vd.CONFIG_FILE)[0] == {"source": "usb", "paste": "ctrl+v", "beep": True, "led": False,
                                                   "restore_clipboard": False, "update_check": False}


def test_linux_apply_restart_settings(vd, tmp_path, monkeypatch):
    app = _linux_app(vd, tmp_path, monkeypatch)
    fields = app._settings_fields()
    app.apply_settings(fields, {f["id"]: f["value"] for f in fields} | {"key": "KEY_F12"})
    assert app.restarted
    assert core.load_config(vd.CONFIG_FILE)[0] == {"key": "KEY_F12"}


def test_linux_mic_change_during_recording_is_deferred(vd, tmp_path, monkeypatch):
    app = _linux_app(vd, tmp_path, monkeypatch)
    app.session = object()
    fields = app._settings_fields()
    app.apply_settings(fields, {f["id"]: f["value"] for f in fields} | {"mic": "source:usb"})
    assert app.reopen_pending


def test_linux_source_env(vd, tmp_path, monkeypatch):
    app = _linux_app(vd, tmp_path, monkeypatch, source="alsa_input.usb")
    app.sd = FakeSD([_dev("hw", 0, 2), _dev("pulse", 0, 32), _dev("default", 0, 32)], [{"name": "ALSA"}], 0)
    monkeypatch.delenv("PULSE_SOURCE", raising=False)
    monkeypatch.delenv("PIPEWIRE_NODE", raising=False)
    assert app._input_device() == "pulse"
    assert vd.os.environ["PULSE_SOURCE"] == vd.os.environ["PIPEWIRE_NODE"] == "alsa_input.usb"
    app.args.source, app.args.device = None, "2"
    assert app._input_device() == 2
    assert "PULSE_SOURCE" not in vd.os.environ


def test_settings_script_importable_without_display():
    assert sys.modules["voice_drop_settings"].main


# ---------------------------------------------------------------- Linux: установка обновления
def _update_app(vd, tmp_path, monkeypatch, sha="ab"):
    app = _linux_app(vd, tmp_path, monkeypatch)
    msgs = []
    monkeypatch.setattr(vd, "notify", lambda msg, **kw: msgs.append(msg.format(**kw) if kw else msg))
    monkeypatch.setattr(vd, "CACHE_DIR", str(tmp_path / "cache"))
    app.updates = types.SimpleNamespace(found={"version": "1.3.0", "sha256": sha, "page": "https://page",
                                               "url": "https://x/voice-drop_1.3.0_amd64.deb",
                                               "name": "voice-drop_1.3.0_amd64.deb"})
    app.update_busy = vd.threading.Lock()
    app.update_busy.acquire()
    app.confirmed = []
    monkeypatch.setattr(vd, "confirm_update", lambda info: app.confirmed.append(info["version"]) or True)
    monkeypatch.setattr(vd, "download_verified", lambda info, d: d + "/" + info["name"])
    app.restart_calls = []
    monkeypatch.setattr(app, "restart", lambda via_launcher=False: app.restart_calls.append(via_launcher),
                        raising=False)
    return app, msgs


def test_linux_update_installs_and_restarts_via_launcher(vd, tmp_path, monkeypatch):
    app, msgs = _update_app(vd, tmp_path, monkeypatch)
    cmds = []
    monkeypatch.setattr(vd.subprocess, "run",
                        lambda cmd, **kw: cmds.append(cmd) or types.SimpleNamespace(returncode=0, stderr=""))
    app._install_update_thread()
    assert cmds == [["pkexec", "apt-get", "install", "-y", str(tmp_path / "cache" / "voice-drop_1.3.0_amd64.deb")]]
    assert app.restart_calls == [True] and app.confirmed == ["1.3.0"]
    assert not app.update_busy.locked()


def test_linux_update_postponed(vd, tmp_path, monkeypatch):
    app, msgs = _update_app(vd, tmp_path, monkeypatch)
    monkeypatch.setattr(vd, "confirm_update", lambda info: False)
    monkeypatch.setattr(vd, "download_verified", lambda *a: pytest.fail("скачивать не должны"))
    app._install_update_thread()
    assert app.restart_calls == [] and not app.update_busy.locked()


def test_linux_update_cancelled_password(vd, tmp_path, monkeypatch):
    app, msgs = _update_app(vd, tmp_path, monkeypatch)
    monkeypatch.setattr(vd.subprocess, "run", lambda cmd, **kw: types.SimpleNamespace(returncode=126, stderr=""))
    app._install_update_thread()
    assert app.restart_calls == [] and msgs[-1] == "Установка отменена."


def test_linux_update_without_digest_opens_page(vd, tmp_path, monkeypatch):
    app, msgs = _update_app(vd, tmp_path, monkeypatch, sha=None)
    opened = []
    monkeypatch.setattr(vd.subprocess, "Popen", lambda cmd, **kw: opened.append(cmd))
    app._install_update_thread()
    assert opened == [["xdg-open", "https://page"]] and app.restart_calls == []


def test_linux_tray_protocol_dispatch(vd, monkeypatch):
    monkeypatch.setattr(vd, "notify", lambda m, **kw: None)
    tray = vd.Tray(enabled=False, key_name="CAPSLOCK", on_quit=lambda: None)
    got = []
    tray.on_settings = lambda: got.append("settings")
    tray.on_check_update = lambda: got.append("check")
    tray.on_install_update = lambda: got.append("install")
    tray.proc = types.SimpleNamespace(stdout=iter(["ready\n", "settings\n", "check-update\n", "install-update\n"]),
                                      wait=lambda: 0)
    tray._reader()
    assert got == ["settings", "check", "install"]
    sent = []
    tray._send = sent.append
    tray.show_update("1.3.0")
    tray.show_update(None)
    assert sent == ["update 1.3.0", "update"]


def test_linux_manual_check_opens_update_dialog(vd, tmp_path, monkeypatch):
    app, msgs = _update_app(vd, tmp_path, monkeypatch)
    info = dict(app.updates.found)
    shown, installs = [], []
    app.updates = types.SimpleNamespace(current="1.2.0", found=info,
                                        check=lambda announce=True: None if announce else info)
    app.tray = types.SimpleNamespace(show_update=shown.append)
    monkeypatch.setattr(app, "install_update", lambda: installs.append(1), raising=False)
    monkeypatch.setattr(vd.threading, "Thread", lambda target, **kw: types.SimpleNamespace(start=target))
    app.check_updates_now()
    assert shown == ["1.3.0"] and installs == [1] and msgs == []


def test_linux_manual_check_latest(vd, tmp_path, monkeypatch):
    app, msgs = _update_app(vd, tmp_path, monkeypatch)
    installs = []
    app.updates = types.SimpleNamespace(current="1.3.0", found=None, check=lambda announce=True: None)
    monkeypatch.setattr(app, "install_update", lambda: installs.append(1), raising=False)
    monkeypatch.setattr(vd.threading, "Thread", lambda target, **kw: types.SimpleNamespace(start=target))
    app.check_updates_now()
    assert installs == [] and msgs == ["У вас последняя версия (1.3.0)."]


def test_settings_form_killed_counts_as_cancel(monkeypatch):
    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: types.SimpleNamespace(returncode=-15, stdout="", stderr=""))
    assert core.run_settings_form({"fields": []}) is None
    assert core.confirm_update({"version": "9.9.9", "notes": ""}) is False


# ---------------------------------------------------------------- автозапуск (Linux, XDG)
def test_xdg_autostart_toggle(tmp_path):
    system = tmp_path / "etc" / "voice-drop.desktop"
    system.parent.mkdir()
    system.write_text("[Desktop Entry]\nExec=voice-drop\n")
    user = tmp_path / "autostart"
    assert core.set_xdg_autostart(True, str(user), str(system)) is None  # уже включён
    assert core.set_xdg_autostart(False, str(user), str(system))
    override = user / "voice-drop.desktop"
    assert "Hidden=true" in override.read_text()
    assert core.set_xdg_autostart(False, str(user), str(system)) is None  # повторно ничего не делает
    assert core.set_xdg_autostart(True, str(user), str(system))
    assert not override.exists()


def test_xdg_autostart_respects_user_files(tmp_path):
    system = tmp_path / "voice-drop.desktop"
    system.write_text("[Desktop Entry]\n")
    user = tmp_path / "autostart"
    user.mkdir()
    own = user / "voice-drop.desktop"
    own.write_text("[Desktop Entry]\nExec=voice-drop --beep\n")
    assert core.set_xdg_autostart(True, str(user), str(system)) is None
    assert own.exists()  # свой файл пользователя, включающий автозапуск, не трогаем
    own.write_text("[Desktop Entry]\nX-GNOME-Autostart-enabled = false\n")  # выключен из настроек GNOME/KDE
    assert core.set_xdg_autostart(True, str(user), str(system))
    assert not own.exists()


def test_xdg_autostart_without_package(tmp_path):
    user = tmp_path / "autostart"
    assert core.set_xdg_autostart(False, str(user), str(tmp_path / "nope.desktop")) is None
    assert not user.exists()


def test_linux_apply_autostart_setting(vd, tmp_path, monkeypatch):
    app = _linux_app(vd, tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(vd, "apply_autostart", calls.append)
    fields = app._settings_fields()
    app.apply_settings(fields, {f["id"]: f["value"] for f in fields} | {"autostart": False})
    assert not app.restarted and calls == [False] and not app.args.autostart
    assert core.load_config(vd.CONFIG_FILE)[0] == {"autostart": False}


# ---------------------------------------------------------------- Linux: Shift при начале записи
@pytest.mark.parametrize("key,active,expected", [
    ("KEY_CAPSLOCK", [58], False),
    ("KEY_CAPSLOCK", [58, 42], True),    # левый Shift
    ("KEY_CAPSLOCK", [58, 54], True),    # правый Shift
    ("KEY_RIGHTSHIFT", [54], False),     # Shift сам служит клавишей записи
])
def test_linux_shift_held(vd, tmp_path, monkeypatch, key, active, expected):
    codes = {"KEY_CAPSLOCK": 58, "KEY_LEFTSHIFT": 42, "KEY_RIGHTSHIFT": 54}
    monkeypatch.setattr(vd, "d_ecodes", lambda: types.SimpleNamespace(ecodes=codes, **codes))
    app = _linux_app(vd, tmp_path, monkeypatch, key=key)

    def gone():
        raise OSError("отключена")
    app.known = {"a": types.SimpleNamespace(active_keys=gone),
                 "b": types.SimpleNamespace(active_keys=lambda: active)}
    assert app._shift_held() is expected


@pytest.mark.parametrize("key", ["KEY_RIGHTCTRL", "KEY_RIGHTALT", "KEY_INSERT"])
def test_linux_removed_key_hidden_but_saved_value_kept(vd, tmp_path, monkeypatch, key):
    def key_field(app):
        return next(f for f in app._settings_fields() if f["id"] == "key")

    assert key not in [o[0] for o in key_field(_linux_app(vd, tmp_path, monkeypatch))["options"]]
    app = _linux_app(vd, tmp_path, monkeypatch, key=key)  # выбрана в прежней версии
    core.save_config(vd.CONFIG_FILE, {"key": key}, vd.build_parser())
    assert key_field(app)["value"] == key
    fields = app._settings_fields()
    app.apply_settings(fields, {f["id"]: f["value"] for f in fields} | {"beep": True})
    assert core.load_config(vd.CONFIG_FILE)[0] == {"key": key, "beep": True} and not app.restarted
