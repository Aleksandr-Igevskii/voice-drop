#!/usr/bin/env python3
"""
Voice Drop — голосовой ввод «push-to-talk» для Linux (KDE Plasma, X11 и Wayland).

Держите CapsLock — идёт запись и распознавание на лету (моделью Сбера GigaAM),
отпустите — распознанный текст вставляется в позицию курсора активного окна.
Shift+CapsLock — то же, но текст маленькими буквами, без пунктуации.

Как это устроено:
  * клавиша ловится напрямую из /dev/input (python-evdev) — работает и в X11, и в Wayland;
  * звук пишется с микрофона по умолчанию (sounddevice / PipeWire);
  * пока клавиша зажата, запись режется на фразы по паузам, и каждая фраза
    распознаётся сразу — после отпускания остаётся распознать только хвост;
  * текст кладётся в буфер обмена (и в primary selection), затем через виртуальную
    клавиатуру (/dev/uinput) нажимается Shift+Insert (или Ctrl+V — см. --paste);
  * через полсекунды прежнее содержимое буфера обмена возвращается;
  * в трее висит значок состояния (серый: загрузка, синий: готов, красный: запись,
    оранжевый: распознавание). Значок рисует отдельный процесс voice_drop_tray.py
    на системном Python (AppIndicator / StatusNotifierItem).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import selectors
import shutil
import signal
import subprocess
import sys
import threading
import time

import numpy as np

# общий модуль voice_drop_core.py: в пакете и в установке лежит рядом, в исходниках — в ../core
_HERE = os.path.dirname(os.path.abspath(__file__))
for _d in (os.path.join(os.path.dirname(_HERE), "core"), _HERE):
    if os.path.isfile(os.path.join(_d, "voice_drop_core.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
from voice_drop_core import (  # noqa: E402
    MIN_PRESS_S,
    RELEASES_PAGE,
    AudioHang,
    Recognizer,
    Session,
    UpdateChecker,
    app_version,
    choice_field,
    confirm_update,
    device_arg,
    download_verified,
    flag_field,
    mic_field,
    models_field,
    portaudio_inputs,
    prepare_model,
    load_config,
    config_defaults,
    migrate_args_file,
    save_config,
    SITE_URL,
    run_settings_form,
    run_test_file,
    set_xdg_autostart,
    settings_to_config,
    update_config,
)
from voice_drop_core import load_sounddevice as core_load_sounddevice  # noqa: E402
from voice_drop_i18n import LANGS, get_lang, set_lang, tr  # noqa: E402
from voice_drop_core import run_with_timeout as core_run_with_timeout  # noqa: E402

log = logging.getLogger("voice-drop")

PASTE_COMBOS = {
    "shift+insert": ("KEY_LEFTSHIFT", "KEY_INSERT"),
    "ctrl+v": ("KEY_LEFTCTRL", "KEY_V"),
    "ctrl+shift+v": ("KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_V"),
}
VKBD_NAME = "Voice Drop virtual keyboard"
# Правых Ctrl и Alt и Insert здесь нет намеренно: нажатие видит и активное окно, а с Shift они
# переключают раскладку или вставляют буфер. Заданные в config.yaml раньше продолжают работать.
KEYS = [("KEY_CAPSLOCK", "CapsLock"),
        ("KEY_RIGHTMETA", "Правая Super (Win)"), ("KEY_COMPOSE", "Клавиша меню"), ("KEY_SCROLLLOCK", "Scroll Lock"),
        ("KEY_PAUSE", "Pause"), ("KEY_F12", "F12"), ("KEY_F13", "F13"), ("KEY_F14", "F14")]
PASTE_LABELS = [("shift+insert", "Shift+Insert (работает и в терминалах)"), ("ctrl+v", "Ctrl+V"),
                ("ctrl+shift+v", "Ctrl+Shift+V")]
LOG_FILE = os.environ.get("VOICE_DROP_LOG") or os.path.join(
    os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "voice-drop.log")
CONF_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "voice-drop")
CONFIG_FILE = os.path.join(CONF_DIR, "config.yaml")
OLD_ARGS_FILE = os.path.join(CONF_DIR, "args")  # до версии 1.5: параметры командной строки
AUTOSTART_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "autostart")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "voice-drop")
UPDATE_ASSET = r"voice-drop_[0-9.]+_amd64\.deb"
LAUNCHER = "/usr/bin/voice-drop"
SYSTEM_PYTHON = "/usr/bin/python3"  # для значка в трее нужен системный python3-gi

AUDIO_HANG_HELP = (
    "Звуковая подсистема не отвечает: {what} не завершилось за {timeout:.0f} с.\n"
    "  Обычно это значит, что завис PipeWire/WirePlumber или звуковой драйвер ядра\n"
    "  (на ноутбуках Intel с монитором по HDMI бывает взаимоблокировка i915 и SOF).\n"
    "  Проверка:  timeout 5 pactl info   (если тоже висит, дело не в Voice Drop)\n"
    "  Что делать: systemctl --user restart wireplumber pipewire pipewire-pulse;\n"
    "  если процесс wireplumber в состоянии D (ps -o stat= -C wireplumber), поможет только перезагрузка.\n"
    "  Чтобы не повторялось при HDMI: voice-drop-setup --hdmi-audio off"
)


def run_with_timeout(fn, timeout: float, what: str):
    return core_run_with_timeout(fn, timeout, what, AUDIO_HANG_HELP)


def load_sounddevice(timeout: float):
    return core_load_sounddevice(timeout, AUDIO_HANG_HELP)


# ======================================================================== микрофоны PipeWire / PulseAudio
def pulse_sources(run=subprocess.run) -> list[dict] | None:
    """Микрофоны из PipeWire/PulseAudio (pactl), без мониторов выходов.

    [{"kind": "source", "value": "<имя источника>", "label": "<понятное название>"}];
    None, если pactl нет или звуковой сервер не ответил.
    """
    if not shutil.which("pactl"):
        return None
    try:
        r = run(["pactl", "-f", "json", "list", "sources"], capture_output=True, timeout=5)
        if r.returncode == 0:
            items = []
            for src in json.loads(r.stdout.decode(errors="replace") or "[]"):
                name = src.get("name") or ""
                if not name or name.endswith(".monitor") or src.get("monitor_of_sink") not in (None, "", "n/a"):
                    continue
                items.append({"kind": "source", "value": name, "label": src.get("description") or name})
            return items
        # старый pactl без -f json: только имена
        r = run(["pactl", "list", "sources", "short"], capture_output=True, timeout=5)
        if r.returncode != 0:
            return None
        items = []
        for line in r.stdout.decode(errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) > 1 and not parts[1].endswith(".monitor"):
                items.append({"kind": "source", "value": parts[1], "label": parts[1]})
        return items
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        log.debug("pactl: %s", e)
        return None


# ======================================================================== буфер обмена и вставка
class Clipboard:
    def __init__(self):
        self.wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
        need = ["wl-copy", "wl-paste"] if self.wayland else ["xclip"]
        missing = [c for c in need if not shutil.which(c)]
        if missing:
            raise SystemExit(f"Не найдены утилиты: {', '.join(missing)} (sudo apt install wl-clipboard xclip)")

    # служебные цели X11 и подсказки менеджеров буфера: это не содержимое
    META_TYPES = {"TARGETS", "TIMESTAMP", "MULTIPLE", "SAVE_TARGETS", "DELETE", "INSERT_PROPERTY",
                  "INSERT_SELECTION", "CLIPBOARD_MANAGER"}
    TEXT_TYPES = {"UTF8_STRING", "STRING", "TEXT", "COMPOUND_TEXT"}

    def _set(self, text: str, primary: bool = False) -> None:
        self._set_bytes(text.encode(), None, primary)

    def _set_bytes(self, data: bytes, mime: str | None, primary: bool = False) -> None:
        if self.wayland:
            cmd = ["wl-copy", "--type", mime or "text/plain;charset=utf-8"] + (["--primary"] if primary else [])
        else:
            cmd = ["xclip", "-selection", "primary" if primary else "clipboard", "-i"] + (["-t", mime] if mime else [])
        subprocess.run(cmd, input=data, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=3, check=False)

    def _read(self, mime: str | None) -> bytes | None:
        if self.wayland:
            cmd = ["wl-paste", "--no-newline"] + (["--type", mime] if mime else ["--list-types"])
        else:
            cmd = ["xclip", "-selection", "clipboard", "-o", "-t", mime or "TARGETS"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=2)
            return r.stdout if r.returncode == 0 else None
        except Exception:
            return None

    def get(self) -> tuple[bytes, str | None] | None:
        """Текущее содержимое буфера для восстановления: (данные, mime) или None.

        Если в буфере есть текст, сохраняем текст (mime None). Если текста нет (например,
        скопирована картинка), сохраняем первый «настоящий» формат как есть.
        """
        listing = self._read(None)
        if not listing:
            return None
        types = [t.strip() for t in listing.decode(errors="replace").splitlines() if t.strip()]
        if any(t.startswith("text/plain") or t in self.TEXT_TYPES for t in types):
            data = self._read("text/plain;charset=utf-8" if self.wayland else "UTF8_STRING")
            return (data, None) if data is not None else None
        for t in types:
            if t not in self.META_TYPES and t.upper() != t and not t.startswith("x-kde-"):
                data = self._read(t)
                return (data, t) if data else None
        return None

    def restore(self, saved: tuple[bytes, str | None]) -> None:
        self._set_bytes(*saved)

    def set(self, text: str) -> None:
        self._set(text)
        try:
            self._set(text, primary=True)  # для терминалов, где Shift+Insert вставляет выделение
        except Exception:
            pass


class Paster:
    def __init__(self, combo: str, restore: bool):
        from evdev import UInput, ecodes

        self.ecodes = ecodes
        self.keys = [ecodes.ecodes[k] for k in PASTE_COMBOS[combo]]
        all_keys = sorted({ecodes.ecodes[k] for c in PASTE_COMBOS.values() for k in c})
        try:
            self.ui = UInput({ecodes.EV_KEY: all_keys}, name=VKBD_NAME)
        except Exception as e:
            raise SystemExit(f"Нет доступа к /dev/uinput ({e}). "
                             "Переустановите пакет voice-drop и перелогиньтесь.") from e
        self.clip = Clipboard()
        self.restore = restore
        self.shift_held = lambda: False  # назначает App: зажат ли Shift на настоящей клавиатуре
        time.sleep(0.3)  # даём композитору заметить новое устройство

    def set_combo(self, combo: str) -> None:
        self.keys = [self.ecodes.ecodes[k] for k in PASTE_COMBOS[combo]]

    def _tap(self) -> None:
        ui, e = self.ui, self.ecodes
        for k in self.keys:
            ui.write(e.EV_KEY, k, 1)
            ui.syn()
            time.sleep(0.012)
        for k in reversed(self.keys):
            ui.write(e.EV_KEY, k, 0)
            ui.syn()
            time.sleep(0.012)

    def paste(self, text: str) -> None:
        old = self.clip.get() if self.restore else None
        self.clip.set(text)
        time.sleep(0.06)
        if self.ecodes.KEY_LEFTSHIFT not in self.keys:
            for _ in range(50):  # ждём, пока отпустят Shift, иначе Ctrl+V станет Ctrl+Shift+V
                if not self.shift_held():
                    break
                time.sleep(0.02)
        self._tap()
        if old is not None:
            def _restore():
                time.sleep(0.6)
                self.clip.restore(old)
            threading.Thread(target=_restore, daemon=True).start()


# ======================================================================== обратная связь
class Feedback:
    def __init__(self, beep: bool, led: bool):
        self.beep = beep
        self.led = led
        self.keyboards: list = []
        self.sd = None

    def _tone(self, freq: float) -> None:
        if not self.beep or self.sd is None:
            return

        def play():  # в отдельном потоке: зависший звук не должен блокировать обработку клавиш
            try:
                sr = 48000
                t = np.arange(int(sr * 0.06)) / sr
                w = (0.12 * np.sin(2 * np.pi * freq * t) * np.hanning(len(t))).astype(np.float32)
                self.sd.play(w, sr)
            except Exception as e:
                log.debug("beep: %s", e)

        threading.Thread(target=play, daemon=True).start()

    def _set_led(self, on: bool) -> None:
        if not self.led:
            return
        for d in list(self.keyboards):
            try:
                d.set_led(d_ecodes().LED_CAPSL, 1 if on else 0)
            except Exception:
                pass

    def start(self) -> None:
        self._set_led(True)
        self._tone(880)

    def stop(self) -> None:
        self._set_led(False)
        self._tone(520)


def d_ecodes():
    from evdev import ecodes

    return ecodes


def notify(msg: str, **kw) -> None:
    """Уведомление на языке интерфейса: msg — русская строка-ключ перевода, kw — подстановки."""
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "Voice Drop", "-i", "voice-drop",
                          "Voice Drop", tr(msg, **kw)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ======================================================================== значок в трее
class Tray:
    """Значок в трее в отдельном процессе (системный python3 + AyatanaAppIndicator3).

    Протокол: в stdin помощника пишем строки «state <имя>» / «title <текст>»,
    из его stdout читаем «quit» (пункт меню «Выход») и «settings» («Настройки…»).
    Обновления: пишем «update <версия>» (показать пункт «Установить обновление») или «update»
    (скрыть), читаем «check-update» и «install-update». Закрытие stdin = выход помощника.
    """

    # строка состояния в меню (название и версия программы — в заголовке меню)
    TITLES = {"loading": "Загрузка модели…", "idle": "Держите {key} и говорите",
              "rec": "Запись", "busy": "Распознавание", "error": "Ошибка (см. лог)"}

    def __init__(self, enabled: bool, key_name: str, on_quit):
        self.key_name = key_name
        self.on_quit = on_quit
        self.on_settings = None  # назначает App, когда готов
        self.on_check_update = None
        self.on_install_update = None
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        if not enabled:
            return
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice_drop_tray.py")
        py = SYSTEM_PYTHON if os.path.exists(SYSTEM_PYTHON) else (shutil.which("python3") or sys.executable)
        if not os.path.exists(helper):
            log.warning("Значок в трее отключён: не найден %s", helper)
            return
        env = dict(os.environ, VOICE_DROP_LOG=LOG_FILE, VOICE_DROP_LANG=get_lang(), VOICE_DROP_VERSION=app_version())
        try:
            self.proc = subprocess.Popen([py, helper], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         text=True, bufsize=1, env=env)
        except OSError as e:
            log.warning("Значок в трее отключён: %s", e)
            return
        threading.Thread(target=self._reader, daemon=True).start()
        self.set("loading")

    def _reader(self) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            line = line.strip()
            if line == "quit":
                self.on_quit()
            elif line in ("settings", "check-update", "install-update"):
                cb = {"settings": self.on_settings, "check-update": self.on_check_update,
                      "install-update": self.on_install_update}[line]
                if cb is not None:
                    cb()
                else:
                    notify("Подождите, пока загрузится модель.")
            elif line.startswith("error"):
                log.warning("Значок в трее: %s (нужны пакеты python3-gi gir1.2-ayatanaappindicator3-0.1)",
                            line[5:].strip())
            elif line:
                log.debug("tray: %s", line)
        rc = self.proc.wait()
        if rc not in (0, None):
            log.warning("Процесс значка в трее завершился с кодом %s", rc)
        self.proc = None

    def _send(self, line: str) -> None:
        with self.lock:
            p = self.proc
            if p is None or p.stdin is None:
                return
            try:
                p.stdin.write(line.replace("\n", " ") + "\n")
                p.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                self.proc = None

    def show_update(self, version: str | None) -> None:
        self._send(f"update {version}" if version else "update")

    def set(self, state: str, title: str | None = None) -> None:
        self._send(f"state {state}")
        self._send("title " + tr(title or self.TITLES.get(state, "Voice Drop")).format(key=self.key_name))

    def close(self) -> None:
        p = self.proc
        if p is not None:
            try:
                p.stdin.close()  # type: ignore[union-attr]
                p.wait(timeout=1)
            except Exception:
                p.kill()


# ======================================================================== приложение
class App:
    def __init__(self, args, tray: Tray):
        self.args = args
        self.tray = tray
        self.feedback = Feedback(beep=args.beep, led=not args.no_led)
        self.sd = load_sounddevice(args.audio_timeout)
        self.feedback.sd = self.sd
        self.recognizer = Recognizer(args.model, args.quantization, dry=args.dry_asr)
        self.paster = Paster(args.paste, restore=not args.no_restore_clipboard)
        self.known: dict = {}  # клавиатуры, которые слушаем: путь → устройство
        self.paster.shift_held = self._shift_held
        self.session: Session | None = None
        self.stream = None
        self.sr = 16000
        self.prev_finisher: threading.Thread | None = None
        self.pending = 0
        self.pending_lock = threading.Lock()
        self.audio_hung: str | None = None  # текст ошибки, если микрофон однажды завис
        self.stream_lock = threading.RLock()  # микрофон меняют и клавиша, и окно настроек
        self.reopen_pending = False  # микрофон сменили во время записи
        self.settings_busy = threading.Lock()
        self.update_busy = threading.Lock()
        self.updates = UpdateChecker(app_version(), UPDATE_ASSET, enabled=lambda: self.args.update_check,
                                     on_found=self._on_update_found)

    # ---------- микрофон
    def _open_stream(self) -> None:
        if self.audio_hung:
            raise AudioHang(self.audio_hung)
        with self.stream_lock:
            try:
                run_with_timeout(self._open_stream_impl, self.args.audio_timeout, "открытие микрофона")
            except AudioHang as e:
                self.audio_hung = str(e)
                raise

    def _input_device(self):
        """Устройство PortAudio. Для --source микрофон выбирает звуковой сервер: имя источника
        передаётся через PULSE_SOURCE / PIPEWIRE_NODE, а открывается ALSA-устройство pulse/pipewire."""
        src = self.args.source
        for var in ("PULSE_SOURCE", "PIPEWIRE_NODE"):
            if src:
                os.environ[var] = src
            else:
                os.environ.pop(var, None)
        dev = device_arg(self.args.device)
        if dev is None and src:
            names = [d["name"] for d in self.sd.query_devices()]
            dev = next((n for n in ("pulse", "pipewire") if n in names), None)
        return dev

    def _open_stream_impl(self) -> None:
        def cb(indata, frames, t, status):
            s = self.session
            if s is not None:
                s.feed(indata[:, 0].copy())

        dev = self._input_device()
        for sr in (16000, None):
            try:
                if sr is None:
                    sr = int(self.sd.query_devices(dev, "input")["default_samplerate"])
                self.stream = self.sd.InputStream(samplerate=sr, channels=1, dtype="float32",
                                                  blocksize=int(sr * 0.05), device=dev, callback=cb)
                self.stream.start()
                self.sr = sr
                return
            except Exception as e:
                log.debug("Не удалось открыть микрофон с частотой %s: %s", sr, e)
        raise RuntimeError("Не удалось открыть микрофон")

    def _close_stream(self, force: bool = False) -> None:
        with self.stream_lock:
            if self.stream is not None and (force or not self.args.keep_mic_open):
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception:
                    pass
                self.stream = None

    def _reopen_mic(self) -> None:
        """Применить новый микрофон: закрыть поток (и открыть снова, если микрофон держится открытым)."""
        with self.stream_lock:
            if self.session is not None:
                self.reopen_pending = True  # идёт запись: сменим после отпускания клавиши
                return
            self.reopen_pending = False
            self._close_stream(force=True)
            if self.args.keep_mic_open:
                try:
                    self._open_stream()
                except Exception as e:
                    log.error("Микрофон: %s", e)
                    notify("Ошибка микрофона: {e}", e=e)

    # ---------- нажатие / отпускание
    def on_press(self, plain: bool = False) -> None:
        if self.session is not None:
            return
        try:
            if self.stream is None:
                self._open_stream()
        except AudioHang as e:
            log.error("%s", e)
            notify("Звук не отвечает (PipeWire или драйвер). Подробности в логе.")
            self.tray.set("error", "Звуковая подсистема не отвечает")
            return
        except Exception as e:
            log.error("%s", e)
            notify("Ошибка микрофона: {e}", e=e)
            return
        self.session = Session(self.recognizer, self.sr, plain)
        self.feedback.start()
        self.tray.set("rec")
        log.info("● запись%s", " (маленькими буквами, без пунктуации)" if plain else "")

    def on_release(self) -> None:
        s = self.session
        if s is None:
            return
        self.session = None
        self.feedback.stop()
        self._close_stream()
        if self.reopen_pending:
            self._reopen_mic()
        held = time.time() - s.started
        prev = self.prev_finisher
        with self.pending_lock:
            self.pending += 1
        self.tray.set("busy")

        def finish():
            try:
                text = s.finish()
                if prev is not None:
                    prev.join()  # сохраняем порядок вставок
                if held < MIN_PRESS_S or not text:
                    log.info("○ пусто")
                    return
                if self.args.trailing_space:
                    text += " "
                log.info("→ %s", text)
                try:
                    self.paster.paste(text)
                except Exception as e:
                    log.error("Ошибка вставки: %s", e)
            finally:
                with self.pending_lock:
                    self.pending -= 1
                    left = self.pending
                if left == 0 and self.session is None:
                    self.tray.set("idle")

        th = threading.Thread(target=finish, daemon=True)
        self.prev_finisher = th
        th.start()

    # ---------- окно настроек
    def open_settings(self) -> None:
        if not self.settings_busy.acquire(blocking=False):
            return  # окно уже открыто
        threading.Thread(target=self._settings_thread, name="settings", daemon=True).start()

    def _settings_fields(self) -> list[dict]:
        a = self.args
        items = pulse_sources() or portaudio_inputs(self.sd)
        kind, value = ("source", a.source) if a.source else (("device", a.device) if a.device else (None, None))
        return [
            mic_field(items, kind, value),
            choice_field("lang", "Язык интерфейса", "lang", LANGS, a.lang, "ru", restart=True),
            choice_field("key", "Клавиша записи", "key", KEYS, a.key, "KEY_CAPSLOCK", restart=True,
                         hint="Shift + эта клавиша: текст маленькими буквами, без пунктуации"),
            models_field(a.model, a.quantization, "gigaam-v3-e2e-rnnt"),
            choice_field("paste", "Вставка текста", "paste", PASTE_LABELS, a.paste, "shift+insert"),
            flag_field("beep", "Звуковые сигналы в начале и в конце записи", "beep", a.beep),
            flag_field("led", "Зажигать индикатор CapsLock во время записи", "led", not a.no_led),
            flag_field("space", "Ставить пробел после вставленного текста", "trailing_space", a.trailing_space),
            flag_field("restore", "Возвращать прежнее содержимое буфера обмена", "restore_clipboard",
                       not a.no_restore_clipboard),
            flag_field("keep_mic", "Держать микрофон открытым (нет задержки в начале записи)", "keep_mic_open",
                       a.keep_mic_open, restart=True),
            flag_field("autostart", "Запускать при входе в систему", "autostart", a.autostart),
            flag_field("updates", "Автоматически проверять обновления (раз в день)", "update_check", a.update_check),
        ]

    def _settings_thread(self) -> None:
        try:
            fields = self._settings_fields()
            form = {"title": "Voice Drop — настройки", "config_file": CONFIG_FILE, "site_url": SITE_URL,
                    "version": app_version(), "fields": fields}
            try:
                values = run_settings_form(form)
            except Exception as e:
                log.warning("Окно настроек не открылось (%s). Нужен пакет python3-tk; открываю файл настроек.", e)
                notify("Окно настроек не открылось, открываю файл настроек. Подробности в логе.")
                if not os.path.exists(CONFIG_FILE):
                    save_config(CONFIG_FILE, {}, build_parser())
                subprocess.Popen(["xdg-open", CONFIG_FILE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            if values is not None:
                self.apply_settings(fields, values)
        except Exception:
            log.exception("Ошибка окна настроек")
        finally:
            self.settings_busy.release()

    def apply_settings(self, fields: list[dict], values: dict) -> None:
        changes, changed = settings_to_config(fields, values)
        if not changed:
            return
        update_config(CONFIG_FILE, changes, build_parser())
        log.info("Настройки сохранены (%s): %s", ", ".join(sorted(changed)), CONFIG_FILE)
        if any(f.get("restart") for f in fields if f["id"] in changed):
            self.restart()
            return
        a, v = self.args, values
        if "mic" in changed:
            kind, _, val = v["mic"].partition(":")
            a.device = val if kind == "device" else None
            a.source = val if kind == "source" else None
            self._reopen_mic()
        if "paste" in changed:
            a.paste = v["paste"]
            self.paster.set_combo(a.paste)
        a.beep = self.feedback.beep = v["beep"]
        a.no_led = not v["led"]
        self.feedback.led = v["led"]
        a.trailing_space = v["space"]
        a.no_restore_clipboard = not v["restore"]
        self.paster.restore = v["restore"]
        a.update_check = v["updates"]
        if "autostart" in changed:
            a.autostart = v["autostart"]
            apply_autostart(a.autostart)
        notify("Настройки применены.")

    # ---------- обновления
    def _on_update_found(self, info: dict) -> None:
        log.info("Доступна новая версия %s: %s", info["version"], info["page"])
        self.tray.show_update(info["version"])
        notify("Доступна версия {v}. Установить: меню капли в трее → «Установить обновление».", v=info["version"])

    def check_updates_now(self) -> None:
        def run():
            try:
                info = self.updates.check(announce=False)
                if info is None:
                    notify("У вас последняя версия ({v}).", v=self.updates.current)
                    return
                log.info("Доступна новая версия %s: %s", info["version"], info["page"])
                self.tray.show_update(info["version"])  # пункт меню — если сейчас выберут «Позже»
                self.install_update()  # сразу окно «Что нового» с кнопками «Установить» / «Позже»
            except Exception as e:
                log.warning("Проверка обновлений не удалась: %s", e)
                notify("Не удалось проверить обновления: {e}", e=e)
        threading.Thread(target=run, name="update-check", daemon=True).start()

    def install_update(self) -> None:
        if not self.update_busy.acquire(blocking=False):
            return
        threading.Thread(target=self._install_update_thread, name="update-install", daemon=True).start()

    def _install_update_thread(self) -> None:
        try:
            info = self.updates.found
            if info is None:
                return
            if not info.get("sha256") or not shutil.which("pkexec"):
                notify("Автоматическая установка недоступна, открываю страницу релиза.")
                subprocess.Popen(["xdg-open", info["page"]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            if not confirm_update(info):
                return  # «Позже»
            notify("Скачиваю Voice Drop {v}…", v=info["version"])
            path = download_verified(info, CACHE_DIR)
            log.info("Обновление скачано и проверено: %s", path)
            notify("Устанавливаю обновление: система попросит пароль.")
            r = subprocess.run(["pkexec", "apt-get", "install", "-y", path], capture_output=True, text=True)
            if r.returncode != 0:
                cancelled = r.returncode in (126, 127)  # окно пароля закрыли
                log.warning("Установка обновления не удалась (код %s): %s", r.returncode, r.stderr.strip()[-500:])
                notify("Установка отменена." if cancelled else "Обновление не установилось, подробности в логе.")
                return
            log.info("Обновление %s установлено", info["version"])
            self.restart(via_launcher=True)
        except Exception as e:
            log.exception("Ошибка обновления")
            notify("Обновление не удалось: {e}", e=e)
        finally:
            self.update_busy.release()

    def restart(self, via_launcher: bool = False) -> None:
        """Перезапуск процесса с теми же параметрами командной строки (config.yaml перечитается).
        via_launcher: после обновления пакета — через /usr/bin/voice-drop: он мог измениться."""
        log.info("Перезапуск, чтобы применить настройки")
        notify("Перезапускаю Voice Drop, чтобы применить настройки…")
        prev = self.prev_finisher
        if prev is not None:
            prev.join(timeout=15)  # дождаться вставки последнего текста
        self._close_stream(force=True)
        self.feedback._set_led(False)
        self.tray.close()
        if via_launcher and os.access(LAUNCHER, os.X_OK):
            os.execv(LAUNCHER, [LAUNCHER, *sys.argv[1:]])
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__), *sys.argv[1:]])

    # ---------- клавиатуры
    def _shift_held(self) -> bool:
        """Зажат ли сейчас Shift на одной из клавиатур (клавиша записи не считается, даже если это Shift)."""
        e = d_ecodes()
        shifts = {e.KEY_LEFTSHIFT, e.KEY_RIGHTSHIFT} - {e.ecodes[self.args.key]}
        for d in list(self.known.values()):
            try:
                if shifts.intersection(d.active_keys()):
                    return True
            except OSError:
                pass  # клавиатуру отключили
        return False

    def _scan(self, known: dict) -> None:
        import evdev
        from evdev import ecodes

        key = ecodes.ecodes[self.args.key]
        for path in evdev.list_devices():
            if path in known:
                continue
            try:
                d = evdev.InputDevice(path)
            except OSError:
                continue
            caps = d.capabilities().get(ecodes.EV_KEY, [])
            if d.name == VKBD_NAME or key not in caps:
                d.close()
                continue
            known[path] = d
            self.sel.register(d, selectors.EVENT_READ)
            if ecodes.KEY_A in caps:
                self.feedback.keyboards.append(d)
            log.info("Слушаю: %s (%s)", d.name, path)

    def _drop(self, known: dict, d) -> None:
        log.info("Устройство отключено: %s", getattr(d, "name", d))
        known.pop(d.path, None)
        if d in self.feedback.keyboards:
            self.feedback.keyboards.remove(d)
        try:
            self.sel.unregister(d)
            d.close()
        except Exception:
            pass

    def run(self) -> None:
        from evdev import ecodes

        key = ecodes.ecodes[self.args.key]
        self.sel = selectors.DefaultSelector()
        known = self.known
        self._scan(known)
        if not known:
            raise SystemExit("Не найдено ни одной клавиатуры с нужной клавишей. "
                             "Пользователь в группе input? (после установки пакета нужно перелогиниться)")
        if self.args.keep_mic_open:
            self._open_stream()
        self.tray.set("idle")
        self.updates.start()
        notify("Готов. Держите {key} и говорите.", key=self.args.key.replace("KEY_", ""))
        log.info("Готов. Держите %s и говорите.", self.args.key)
        last_scan = time.time()
        down = False
        while True:
            for skey, _ in self.sel.select(timeout=2.0):
                d = skey.fileobj
                try:
                    events = list(d.read())
                except (OSError, BlockingIOError) as e:
                    if isinstance(e, BlockingIOError):
                        continue
                    self._drop(known, d)
                    continue
                for ev in events:
                    if ev.type != ecodes.EV_KEY or ev.code != key or ev.value == 2:
                        continue
                    if ev.value == 1 and not down:
                        down = True
                        self.on_press(plain=self._shift_held())
                    elif ev.value == 0 and down:
                        down = False
                        self.on_release()
            if time.time() - last_scan > 3:
                self._scan(known)  # подхват новых клавиатур (USB, Bluetooth)
                last_scan = time.time()


# ======================================================================== main
def apply_autostart(enabled: bool) -> None:
    """Привести автозапуск при входе в систему в соответствие с настройкой «autostart»."""
    try:
        done = set_xdg_autostart(enabled, AUTOSTART_DIR)
    except OSError as e:
        log.warning("Не удалось изменить автозапуск: %s", e)
        return
    if done:
        log.info("Настройки: %s", done)


def build_parser() -> argparse.ArgumentParser:
    """Параметры командной строки; значения по умолчанию для них берутся из config.yaml."""
    p = argparse.ArgumentParser(description="Voice Drop — голосовой ввод по удержанию CapsLock (GigaAM-v3 от Сбера)")
    p.add_argument("--key", default="KEY_CAPSLOCK", help="клавиша evdev, напр. KEY_F12, KEY_SCROLLLOCK")
    p.add_argument("--model", default="gigaam-v3-e2e-rnnt",
                   help="модель onnx-asr: gigaam-v3-e2e-rnnt (с пунктуацией, по умолчанию), "
                        "gigaam-v3-e2e-ctc, gigaam-v4-e2e-rnnt, gigaam-multilingual-ctc …")
    p.add_argument("--quantization", default=None, help="напр. int8 (если есть в репозитории модели)")
    p.add_argument("--paste", default="shift+insert", choices=sorted(PASTE_COMBOS),
                   help="комбинация вставки (по умолчанию shift+insert — работает и в терминалах)")
    p.add_argument("--device", default=None, help="микрофон PortAudio (номер или имя, см. --list-devices)")
    p.add_argument("--source", default=None,
                   help="микрофон PipeWire/PulseAudio: имя источника (pactl list sources short); "
                        "удобнее выбрать в «Настройках» в трее")
    p.add_argument("--list-devices", action="store_true", help="показать аудиоустройства и выйти")
    p.add_argument("--keep-mic-open", action="store_true",
                   help="держать микрофон открытым постоянно (без задержки на старте записи)")
    p.add_argument("--no-trailing-space", dest="trailing_space", action="store_false",
                   help="не добавлять пробел после вставленного текста")
    p.add_argument("--no-restore-clipboard", action="store_true", help="не возвращать прежний буфер обмена")
    p.add_argument("--beep", action="store_true", help="короткие звуковые сигналы в начале и в конце записи")
    p.add_argument("--no-beep", action="store_false", dest="beep", help=argparse.SUPPRESS)  # прежний параметр
    p.add_argument("--no-led", action="store_true", help="не зажигать индикатор CapsLock во время записи")
    p.add_argument("--no-tray", action="store_true", help="без значка в трее")
    p.add_argument("--lang", default="ru", choices=[code for code, _ in LANGS], help="язык интерфейса (ru)")
    p.add_argument("--no-update-check", dest="update_check", action="store_false",
                   help=f"не проверять обновления ({RELEASES_PAGE})")
    p.add_argument("--no-autostart", dest="autostart", action="store_false",
                   help="не запускать программу при входе в систему")
    p.add_argument("--audio-timeout", type=float, default=15.0,
                   help="сколько секунд ждать звуковую подсистему, прежде чем сообщить о зависании (15)")
    p.add_argument("--test-file", help="проверить распознавание на WAV-файле и выйти")
    p.add_argument("--speed", type=float, default=4.0, help=argparse.SUPPRESS)
    p.add_argument("--dry-asr", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main() -> None:
    p = build_parser()
    notes = [migrate_args_file(OLD_ARGS_FILE, CONFIG_FILE, build_parser())]
    cfg, warnings = load_config(CONFIG_FILE)
    defaults, bad = config_defaults(cfg, p)
    p.set_defaults(**defaults)
    args = p.parse_args(sys.argv[1:])

    set_lang(args.lang)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for note in notes:
        if note:
            log.info("%s", note)
    if not os.path.exists(CONFIG_FILE):
        try:
            save_config(CONFIG_FILE, {}, build_parser())  # файл с подсказкой по ключам, как на Windows
        except OSError as e:
            log.warning("Не удалось создать %s: %s", CONFIG_FILE, e)
    for w in warnings + [f"{CONFIG_FILE}: {x}" for x in bad]:
        log.warning("%s", w)

    if args.list_devices:
        try:
            print(load_sounddevice(args.audio_timeout).query_devices())
        except AudioHang as e:
            log.error("%s", e)
            os._exit(2)
        return
    if args.test_file:
        run_test_file(args)
        return
    apply_autostart(args.autostart)  # в т.ч. после обновления пакета, если автозапуск выключен

    state: dict = {}

    def bye(*_):
        app = state.get("app")
        if app is not None:
            app.feedback._set_led(False)
        tray.close()
        log.info("Выход")
        os._exit(0)

    tray = Tray(enabled=not args.no_tray, key_name=args.key.replace("KEY_", ""), on_quit=bye)
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    try:
        if not args.dry_asr:
            try:
                prepare_model(args.model, args.quantization, lambda text: tray.set("loading", text), notify)
            except RuntimeError as e:
                raise SystemExit(str(e)) from e
        state["app"] = App(args, tray)
    except AudioHang as e:
        log.error("%s", e)
        notify("Звуковая подсистема не отвечает, Voice Drop не запущен. Подробности в логе.")
        tray.set("error", "Звуковая подсистема не отвечает")
        time.sleep(3)
        tray.close()
        os._exit(2)  # поток с зависшим импортом не даст выйти обычным способом
    except SystemExit as e:
        if e.code not in (0, None):
            log.error("%s", e.code)
            notify(str(e.code))
            tray.set("error")
            time.sleep(3)
        tray.close()
        raise
    tray.on_settings = state["app"].open_settings
    tray.on_check_update = state["app"].check_updates_now
    tray.on_install_update = state["app"].install_update
    state["app"].run()


if __name__ == "__main__":
    main()
