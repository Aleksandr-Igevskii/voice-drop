"""Окно настроек: файл параметров, перевод значений формы в параметры, список микрофонов."""
import json
import sys
import types

import pytest
import voice_drop_core as core
import voice_drop_settings as ui


# ---------------------------------------------------------------- update_args_file
def _file(tmp_path, text):
    p = tmp_path / "args"
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_update_keeps_comments_and_other_options(tmp_path):
    p = _file(tmp_path, '# мои настройки\n--device "Old Mic" --beep\n--paste ctrl+v  # в терминале не работает\n')
    core.update_args_file(p, valued=("--device", "--source"), flags=("--beep",), add=[["--source", "usb mic"]])
    text = open(p, encoding="utf-8").read()
    assert text.splitlines() == ["# мои настройки", "--paste ctrl+v  # в терминале не работает",
                                 "--source 'usb mic'"]
    assert core.read_args_file(p) == ["--paste", "ctrl+v", "--source", "usb mic"]


def test_update_handles_equals_syntax_and_flags(tmp_path):
    p = _file(tmp_path, "--model=gigaam-v3-e2e-ctc --no-led --key KEY_F12\n")
    core.update_args_file(p, valued=("--model",), flags=("--no-led",), add=[["--keep-mic-open"]])
    assert core.read_args_file(p) == ["--key", "KEY_F12", "--keep-mic-open"]


def test_update_windows_quoting(tmp_path):
    p = _file(tmp_path, "\ufeff# Параметры\n--device \"Mic (USB), MME\"\n--test-file C:\\a\\b.wav\n")
    core.update_args_file(p, valued=("--device",), add=[["--device", "Микрофон (Realtek(R) Audio), MME"]],
                          posix=False)
    assert core.read_args_file(p, posix=False) == ["--test-file", "C:\\a\\b.wav",
                                                   "--device", "Микрофон (Realtek(R) Audio), MME"]


def test_update_creates_missing_file(tmp_path):
    p = str(tmp_path / "sub" / "args")
    core.update_args_file(p, add=[["--beep"]])
    assert core.read_args_file(p) == ["--beep"]


def test_update_keeps_unparsable_line(tmp_path):
    p = _file(tmp_path, '--device "broken\n--beep\n')
    core.update_args_file(p, flags=("--beep",))
    assert open(p, encoding="utf-8").read() == '--device "broken\n'


# ---------------------------------------------------------------- форма → параметры
def _fields():
    return [
        core.mic_field([{"kind": "source", "value": "alsa_input.usb", "label": "USB Mic"}], None, None),
        core.choice_field("key", "Клавиша", "--key", [("KEY_CAPSLOCK", "CapsLock"), ("KEY_F12", "F12")],
                          "KEY_CAPSLOCK", "KEY_CAPSLOCK", restart=True),
        core.flag_field("beep", "Сигналы", "--beep", False, True, also_remove=("--no-beep",)),
        core.flag_field("space", "Пробел", "--no-trailing-space", True, False),
    ]


def test_settings_unchanged():
    f = _fields()
    add, valued, flags, changed = core.settings_to_args(f, {x["id"]: x["value"] for x in f})
    assert add == [] and changed == set()
    assert set(valued) == {"--device", "--source", "--key"}
    assert set(flags) == {"--beep", "--no-beep", "--no-trailing-space"}


def test_settings_changed_values():
    values = {"mic": "source:alsa_input.usb", "key": "KEY_F12", "beep": True, "space": False}
    add, _, _, changed = core.settings_to_args(_fields(), values)
    assert add == [["--source", "alsa_input.usb"], ["--key", "KEY_F12"], ["--beep"], ["--no-trailing-space"]]
    assert changed == {"mic", "key", "beep", "space"}


def test_choice_field_keeps_manual_value():
    f = core.choice_field("model", "Модель", "--model", core.MODELS, "my-org/my-model", core.MODELS[0][0])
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
    monkeypatch.setattr(vd, "ARGS_FILE", str(tmp_path / "args"))
    monkeypatch.setattr(vd, "notify", lambda msg, **kw: None)
    app = vd.App.__new__(vd.App)
    defaults = dict(device=None, source=None, key="KEY_CAPSLOCK", model="gigaam-v3-e2e-rnnt", paste="shift+insert",
                    beep=False, no_led=False, trailing_space=True, no_restore_clipboard=False, keep_mic_open=False,
                    update_check=True, lang="ru")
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
    assert vd.read_args_file(vd.ARGS_FILE) == ["--source", "usb", "--paste", "ctrl+v", "--beep", "--no-led",
                                               "--no-restore-clipboard", "--no-update-check"]


def test_linux_apply_restart_settings(vd, tmp_path, monkeypatch):
    app = _linux_app(vd, tmp_path, monkeypatch)
    fields = app._settings_fields()
    app.apply_settings(fields, {f["id"]: f["value"] for f in fields} | {"key": "KEY_RIGHTCTRL"})
    assert app.restarted
    assert vd.read_args_file(vd.ARGS_FILE) == ["--key", "KEY_RIGHTCTRL"]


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
                                               "url": "https://x/voice-drop_1.3.0_all.deb",
                                               "name": "voice-drop_1.3.0_all.deb"})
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
    assert cmds == [["pkexec", "apt-get", "install", "-y", str(tmp_path / "cache" / "voice-drop_1.3.0_all.deb")]]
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
