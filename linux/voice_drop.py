#!/usr/bin/env python3
"""
Voice Drop — голосовой ввод «push-to-talk» для Linux (KDE Plasma, X11 и Wayland).

Держите CapsLock — идёт запись и распознавание на лету (моделью Сбера GigaAM-v3),
отпустите — распознанный текст вставляется в позицию курсора активного окна.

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

log = logging.getLogger("voice-drop")

# ---------------------------------------------------------------- параметры сегментации
FRAME_S = 0.03          # длина кадра для оценки громкости
MIN_SEG_S = 2.5         # не резать фразы короче этого
MAX_SEG_S = 20.0        # принудительный разрез (GigaAM лучше всего работает на отрезках до ~25 с)
SIL_MIN_S = 0.45        # пауза, по которой режем
SIL_MARGIN_DB = 8.0     # «тишина» = не громче уровня шума + столько дБ
SPEECH_MARGIN_DB = 10.0 # отрезок без кадров громче шум+столько дБ считаем пустым
MIN_PRESS_S = 0.25      # случайное короткое нажатие игнорируем

PASTE_COMBOS = {
    "shift+insert": ("KEY_LEFTSHIFT", "KEY_INSERT"),
    "ctrl+v": ("KEY_LEFTCTRL", "KEY_V"),
    "ctrl+shift+v": ("KEY_LEFTCTRL", "KEY_LEFTSHIFT", "KEY_V"),
}
VKBD_NAME = "Voice Drop virtual keyboard"
LOG_FILE = os.environ.get("VOICE_DROP_LOG") or os.path.join(
    os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "voice-drop.log")
ARGS_FILE = os.path.expanduser("~/.config/voice-drop/args")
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


class AudioHang(RuntimeError):
    pass


def run_with_timeout(fn, timeout: float, what: str):
    """Выполняет fn() в отдельном потоке. Если зависло, бросает AudioHang (поток остаётся висеть)."""
    box: dict = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["error"] = e

    th = threading.Thread(target=target, name=f"timeout:{what}", daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        raise AudioHang(AUDIO_HANG_HELP.format(what=what, timeout=timeout))
    if "error" in box:
        raise box["error"]
    return box.get("value")


def load_sounddevice(timeout: float):
    def imp():
        import sounddevice

        return sounddevice

    return run_with_timeout(imp, timeout, "import sounddevice (инициализация PortAudio)")


# ======================================================================== аудио-утилиты
def frame_db(x: np.ndarray, sr: int) -> np.ndarray:
    n = max(1, int(sr * FRAME_S))
    m = len(x) // n
    if m == 0:
        return np.zeros(0, dtype=np.float32)
    f = x[: m * n].reshape(m, n)
    rms = np.sqrt(np.mean(f * f, axis=1) + 1e-12)
    return 20.0 * np.log10(rms)


def noise_floor(db: np.ndarray) -> float:
    if len(db) == 0:
        return -60.0
    return float(max(np.percentile(db, 10), -75.0))


def find_cut(pending: np.ndarray, sr: int, floor_db: float) -> int | None:
    """Возвращает индекс сэмпла, по которому стоит отрезать готовую фразу, или None."""
    n = max(1, int(sr * FRAME_S))
    db = frame_db(pending, sr)
    fn = len(db)
    min_f = int(MIN_SEG_S / FRAME_S)
    if fn <= min_f:
        return None
    silent = db < floor_db + SIL_MARGIN_DB
    need = int(SIL_MIN_S / FRAME_S)

    best = None
    k = min_f
    while k < fn:
        if silent[k]:
            start = k
            while k < fn and silent[k]:
                k += 1
            if k - start >= need:
                best = (start + k) // 2  # середина паузы; берём самую позднюю подходящую
        else:
            k += 1
    if best is not None:
        return best * n

    if fn * FRAME_S >= MAX_SEG_S:
        tail = int(5.0 / FRAME_S)
        lo = max(min_f, fn - tail)
        return int(lo + int(np.argmin(db[lo:]))) * n
    return None


def has_speech(seg: np.ndarray, sr: int, floor_db: float) -> bool:
    db = frame_db(seg, sr)
    if len(db) == 0:
        return False
    loud = db > max(floor_db + SPEECH_MARGIN_DB, -55.0)
    return int(loud.sum()) * FRAME_S >= 0.15


# ======================================================================== распознавание
class Recognizer:
    def __init__(self, model_name: str, quantization: str | None, dry: bool = False):
        self.lock = threading.Lock()
        self.dry = dry
        if dry:
            self.model = None
            return
        import onnx_asr

        log.info("Загружаю модель %s (первый запуск скачивает её с Hugging Face)…", model_name)
        t = time.time()
        self.model = onnx_asr.load_model(model_name, quantization=quantization)
        self.model.recognize(np.zeros(16000, dtype=np.float32), sample_rate=16000)  # прогрев
        log.info("Модель готова за %.1f с", time.time() - t)

    def __call__(self, audio: np.ndarray, sr: int) -> str:
        if self.dry:
            return f"[{len(audio) / sr:.1f}с]"
        with self.lock:
            t = time.time()
            text = self.model.recognize(audio.astype(np.float32), sample_rate=sr)
            log.debug("ASR %.1f с аудио за %.2f с: %r", len(audio) / sr, time.time() - t, text)
        return (text or "").strip()


# ======================================================================== сессия диктовки
class Session:
    """Одно нажатие клавиши: накопление звука, нарезка на фразы и распознавание на лету."""

    def __init__(self, recognize: Recognizer, sr: int):
        self.recognize = recognize
        self.sr = sr
        self.chunks: list[np.ndarray] = []
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.texts: list[str] = []
        self.cut = 0
        self.started = time.time()
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def feed(self, chunk: np.ndarray) -> None:
        with self.lock:
            self.chunks.append(chunk)

    def _audio(self) -> np.ndarray:
        with self.lock:
            if len(self.chunks) > 1:
                self.chunks = [np.concatenate(self.chunks)]
            return self.chunks[0] if self.chunks else np.zeros(0, dtype=np.float32)

    def _process(self, seg: np.ndarray, floor: float) -> None:
        if has_speech(seg, self.sr, floor):
            text = self.recognize(seg, self.sr)
            if text:
                self.texts.append(text)
                log.info("  … %s", text)

    def _run(self) -> None:
        while not self.stopped.wait(0.3):
            audio = self._audio()
            floor = noise_floor(frame_db(audio, self.sr))
            cp = find_cut(audio[self.cut:], self.sr, floor)
            if cp:
                seg = audio[self.cut: self.cut + cp]
                self.cut += cp
                self._process(seg, floor)
        audio = self._audio()
        floor = noise_floor(frame_db(audio, self.sr))
        rest = audio[self.cut:]
        # хвост тоже может оказаться длинным (если ASR не успевал) — режем по паузам
        while len(rest) > MAX_SEG_S * self.sr:
            cp = find_cut(rest, self.sr, floor) or int(MAX_SEG_S * self.sr)
            self._process(rest[:cp], floor)
            rest = rest[cp:]
        self._process(rest, floor)

    def finish(self) -> str:
        self.stopped.set()
        self.worker.join()
        return " ".join(self.texts).strip()


# ======================================================================== буфер обмена и вставка
class Clipboard:
    def __init__(self):
        self.wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
        need = ["wl-copy", "wl-paste"] if self.wayland else ["xclip"]
        missing = [c for c in need if not shutil.which(c)]
        if missing:
            raise SystemExit(f"Не найдены утилиты: {', '.join(missing)} (sudo apt install wl-clipboard xclip)")

    def _set(self, text: str, primary: bool = False) -> None:
        if self.wayland:
            cmd = ["wl-copy", "--type", "text/plain;charset=utf-8"] + (["--primary"] if primary else [])
        else:
            cmd = ["xclip", "-selection", "primary" if primary else "clipboard", "-i"]
        subprocess.run(cmd, input=text.encode(), stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=3, check=False)

    def get(self) -> str | None:
        cmd = (["wl-paste", "--no-newline", "--type", "text"] if self.wayland
               else ["xclip", "-selection", "clipboard", "-o"])
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=1)
            return r.stdout.decode(errors="replace") if r.returncode == 0 else None
        except Exception:
            return None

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
            raise SystemExit(f"Нет доступа к /dev/uinput ({e}). Переустановите пакет voice-drop и перелогиньтесь.")
        self.clip = Clipboard()
        self.restore = restore
        time.sleep(0.3)  # даём композитору заметить новое устройство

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
        self._tap()
        if old is not None:
            def _restore():
                time.sleep(0.6)
                self.clip._set(old)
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


def notify(msg: str) -> None:
    if shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "-a", "Voice Drop", "-i", "voice-drop",
                          "Voice Drop", msg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ======================================================================== значок в трее
class Tray:
    """Значок в трее в отдельном процессе (системный python3 + AyatanaAppIndicator3).

    Протокол: в stdin помощника пишем строки «state <имя>» / «title <текст>»,
    из его stdout читаем «quit» (пункт меню «Выход»). Закрытие stdin = выход помощника.
    """

    TITLES = {"loading": "Voice Drop: загрузка модели…", "idle": "Voice Drop: держите {key} и говорите",
              "rec": "Voice Drop: запись", "busy": "Voice Drop: распознавание",
              "error": "Voice Drop: ошибка (см. лог)"}

    def __init__(self, enabled: bool, key_name: str, on_quit):
        self.key_name = key_name
        self.on_quit = on_quit
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        if not enabled:
            return
        helper = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice_drop_tray.py")
        py = SYSTEM_PYTHON if os.path.exists(SYSTEM_PYTHON) else (shutil.which("python3") or sys.executable)
        if not os.path.exists(helper):
            log.warning("Значок в трее отключён: не найден %s", helper)
            return
        env = dict(os.environ, VOICE_DROP_LOG=LOG_FILE, VOICE_DROP_ARGS=ARGS_FILE)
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

    def set(self, state: str, title: str | None = None) -> None:
        self._send(f"state {state}")
        self._send("title " + (title or self.TITLES.get(state, "Voice Drop").format(key=self.key_name)))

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
        self.session: Session | None = None
        self.stream = None
        self.sr = 16000
        self.prev_finisher: threading.Thread | None = None
        self.pending = 0
        self.pending_lock = threading.Lock()
        self.audio_hung: str | None = None  # текст ошибки, если микрофон однажды завис

    # ---------- микрофон
    def _open_stream(self) -> None:
        if self.audio_hung:
            raise AudioHang(self.audio_hung)
        try:
            run_with_timeout(self._open_stream_impl, self.args.audio_timeout, "открытие микрофона")
        except AudioHang as e:
            self.audio_hung = str(e)
            raise

    def _open_stream_impl(self) -> None:
        def cb(indata, frames, t, status):
            s = self.session
            if s is not None:
                s.feed(indata[:, 0].copy())

        dev = self.args.device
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

    def _close_stream(self) -> None:
        if self.stream is not None and not self.args.keep_mic_open:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    # ---------- нажатие / отпускание
    def on_press(self) -> None:
        if self.session is not None:
            return
        try:
            if self.stream is None:
                self._open_stream()
        except AudioHang as e:
            log.error("%s", e)
            notify("Звук не отвечает (PipeWire или драйвер). Подробности в логе.")
            self.tray.set("error", "Voice Drop: звуковая подсистема не отвечает")
            return
        except Exception as e:
            log.error("%s", e)
            notify(f"Ошибка микрофона: {e}")
            return
        self.session = Session(self.recognizer, self.sr)
        self.feedback.start()
        self.tray.set("rec")
        log.info("● запись")

    def on_release(self) -> None:
        s = self.session
        if s is None:
            return
        self.session = None
        self.feedback.stop()
        self._close_stream()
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

    # ---------- клавиатуры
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
        known: dict = {}
        self._scan(known)
        if not known:
            raise SystemExit("Не найдено ни одной клавиатуры с нужной клавишей. "
                             "Пользователь в группе input? (после установки пакета нужно перелогиниться)")
        if self.args.keep_mic_open:
            self._open_stream()
        self.tray.set("idle")
        notify(f"Готов. Держите {self.args.key.replace('KEY_', '')} и говорите.")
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
                        self.on_press()
                    elif ev.value == 0 and down:
                        down = False
                        self.on_release()
            if time.time() - last_scan > 3:
                self._scan(known)  # подхват новых клавиатур (USB, Bluetooth)
                last_scan = time.time()


# ======================================================================== режим проверки на файле
def test_file(args) -> None:
    import wave

    with wave.open(args.test_file) as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise SystemExit("Нужен WAV 16 бит")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    rec = Recognizer(args.model, args.quantization, dry=args.dry_asr)
    s = Session(rec, sr)
    step = int(sr * 0.05)
    t0 = time.time()
    for i in range(0, len(x), step):  # имитируем поток в реальном времени (ускоренно)
        s.feed(x[i:i + step])
        time.sleep(0.05 / args.speed)
    t1 = time.time()
    text = s.finish()
    print(f"\nРезультат (после «отпускания» ждали {time.time() - t1:.2f} с, всего {time.time() - t0:.1f} с):\n{text}")


# ======================================================================== main
def main() -> None:
    p = argparse.ArgumentParser(description="Voice Drop — голосовой ввод по удержанию CapsLock (GigaAM-v3 от Сбера)")
    p.add_argument("--key", default="KEY_CAPSLOCK", help="клавиша evdev, напр. KEY_RIGHTCTRL, KEY_F12")
    p.add_argument("--model", default="gigaam-v3-e2e-rnnt",
                   help="модель onnx-asr: gigaam-v3-e2e-rnnt (с пунктуацией, по умолчанию), "
                        "gigaam-v3-e2e-ctc, gigaam-v3-rnnt, gigaam-multilingual-ctc …")
    p.add_argument("--quantization", default=None, help="напр. int8 (если есть в репозитории модели)")
    p.add_argument("--paste", default="shift+insert", choices=sorted(PASTE_COMBOS),
                   help="комбинация вставки (по умолчанию shift+insert — работает и в терминалах)")
    p.add_argument("--device", default=None, help="микрофон (номер или имя, см. --list-devices)")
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
    p.add_argument("--audio-timeout", type=float, default=15.0,
                   help="сколько секунд ждать звуковую подсистему, прежде чем сообщить о зависании (15)")
    p.add_argument("--test-file", help="проверить распознавание на WAV-файле и выйти")
    p.add_argument("--speed", type=float, default=4.0, help=argparse.SUPPRESS)
    p.add_argument("--dry-asr", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    if args.list_devices:
        try:
            print(load_sounddevice(args.audio_timeout).query_devices())
        except AudioHang as e:
            log.error("%s", e)
            os._exit(2)
        return
    if args.test_file:
        test_file(args)
        return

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
        state["app"] = App(args, tray)
    except AudioHang as e:
        log.error("%s", e)
        notify("Звуковая подсистема не отвечает, Voice Drop не запущен. Подробности в логе.")
        tray.set("error", "Voice Drop: звуковая подсистема не отвечает")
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
    state["app"].run()


if __name__ == "__main__":
    main()
