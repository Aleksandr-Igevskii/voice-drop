#!/usr/bin/env python3
"""
Voice Drop для Windows — голосовой ввод «push-to-talk».

Держите CapsLock — идёт запись и распознавание на лету (моделью Сбера GigaAM-v3, локально),
отпустите — распознанный текст вставляется в позицию курсора активного окна.

Как это устроено:
  * CapsLock перехватывается низкоуровневым хуком клавиатуры (WH_KEYBOARD_LL) и «съедается»,
    поэтому режим заглавных букв не включается. Shift+CapsLock работает как обычный CapsLock;
  * звук пишется с микрофона по умолчанию (sounddevice);
  * пока клавиша зажата, запись режется на фразы по паузам, каждая распознаётся сразу;
  * текст кладётся в буфер обмена и вставляется нажатием Ctrl+V (через SendInput),
    затем прежний текст в буфере обмена восстанавливается. Можно печатать посимвольно: --method type;
  * значок в трее показывает состояние: серый — загрузка, синий — готов, красный — запись,
    оранжевый — распознавание хвоста.
"""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import queue
import shlex
import sys
import threading
import time
from ctypes import wintypes

import numpy as np

log = logging.getLogger("voice-drop")

APP_NAME = "voice-drop"
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), APP_NAME)
CONF_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
LOG_FILE = os.path.join(DATA_DIR, "log.txt")
ARGS_FILE = os.path.join(CONF_DIR, "args.txt")

# ---------------------------------------------------------------- параметры сегментации
FRAME_S = 0.03          # длина кадра для оценки громкости
MIN_SEG_S = 2.5         # не резать фразы короче этого
MAX_SEG_S = 20.0        # принудительный разрез (GigaAM лучше всего работает на отрезках до ~25 с)
SIL_MIN_S = 0.45        # пауза, по которой режем
SIL_MARGIN_DB = 8.0     # «тишина» = не громче уровня шума + столько дБ
SPEECH_MARGIN_DB = 10.0 # отрезок без кадров громче шум+столько дБ считаем пустым
MIN_PRESS_S = 0.25      # случайное короткое нажатие игнорируем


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


# ======================================================================== WinAPI
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
WM_QUIT = 0x0012
LLKHF_INJECTED = 0x10
VK_SHIFT, VK_CONTROL, VK_CAPITAL, VK_INSERT = 0x10, 0x11, 0x14, 0x2D
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x2

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE

VK_NAMES = {
    "capslock": VK_CAPITAL, "scrolllock": 0x91, "pause": 0x13, "rctrl": 0xA3, "ralt": 0xA5,
    "apps": 0x5D, "f13": 0x7C, "f14": 0x7D, "f15": 0x7E,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}


def _key_input(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return inp


def send_inputs(items: list[INPUT]) -> None:
    if not items:
        return
    arr = (INPUT * len(items))(*items)
    sent = user32.SendInput(len(items), arr, ctypes.sizeof(INPUT))
    if sent != len(items):
        log.warning("SendInput отправил %d из %d событий (окно запущено от администратора?)", sent, len(items))


def tap_combo(vks: list[int]) -> None:
    def flags(vk, up):
        f = KEYEVENTF_KEYUP if up else 0
        return f | (KEYEVENTF_EXTENDEDKEY if vk == VK_INSERT else 0)

    seq = [_key_input(vk, 0, flags(vk, False)) for vk in vks]
    seq += [_key_input(vk, 0, flags(vk, True)) for vk in reversed(vks)]
    send_inputs(seq)


def type_unicode(text: str) -> None:
    data = text.encode("utf-16-le")
    units = [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]
    for i in range(0, len(units), 200):
        batch = []
        for u in units[i:i + 200]:
            batch.append(_key_input(0, u, KEYEVENTF_UNICODE))
            batch.append(_key_input(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        send_inputs(batch)
        time.sleep(0.01)


# ---------------------------------------------------------------- буфер обмена
def _open_clipboard() -> bool:
    for _ in range(20):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def clipboard_get() -> str | None:
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT) or not _open_clipboard():
        return None
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p) if p else None
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def clipboard_set(text: str) -> bool:
    buf = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(buf)
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not h:
        return False
    p = kernel32.GlobalLock(h)
    ctypes.memmove(p, buf, size)
    kernel32.GlobalUnlock(h)
    if not _open_clipboard():
        kernel32.GlobalFree(h)
        return False
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            return False
        return True  # теперь памятью владеет система
    finally:
        user32.CloseClipboard()


class Paster:
    COMBOS = {"ctrl+v": [VK_CONTROL, 0x56], "shift+insert": [VK_SHIFT, VK_INSERT]}

    def __init__(self, method: str, combo: str, restore: bool):
        self.method = method
        self.combo = self.COMBOS[combo]
        self.restore = restore

    def paste(self, text: str) -> None:
        # ждём, пока пользователь отпустит модификаторы, чтобы не получилось Ctrl+Shift+V и т.п.
        for _ in range(50):
            if not any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (VK_SHIFT, VK_CONTROL, 0x12, 0x5B)):
                break
            time.sleep(0.02)
        if self.method == "type":
            type_unicode(text)
            return
        old = clipboard_get() if self.restore else None
        if not clipboard_set(text):
            log.warning("Буфер обмена занят — печатаю посимвольно")
            type_unicode(text)
            return
        time.sleep(0.03)
        tap_combo(self.combo)
        if old is not None:
            def _restore():
                time.sleep(0.6)
                clipboard_set(old)
            threading.Thread(target=_restore, daemon=True).start()


# ---------------------------------------------------------------- хук клавиатуры
class KeyHook:
    """Ловит выбранную клавишу во всей системе и не пропускает её дальше."""

    def __init__(self, vk: int, events: queue.Queue):
        self.vk = vk
        self.events = events
        self.down = False
        self.passthrough = False
        self.thread_id = None
        self._proc = HOOKPROC(self._callback)  # держим ссылку, иначе сборщик мусора уберёт колбэк
        self.ready = threading.Event()
        self.error: str | None = None
        threading.Thread(target=self._loop, daemon=True).start()
        self.ready.wait(5)
        if self.error:
            raise RuntimeError(self.error)

    def _callback(self, n_code, w_param, l_param):
        if n_code == 0:
            kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if kb.vkCode == self.vk and not (kb.flags & LLKHF_INJECTED):
                is_down = w_param in (WM_KEYDOWN, WM_SYSKEYDOWN)
                if is_down and not self.down:
                    self.down = True
                    # Shift+CapsLock — обычный CapsLock
                    self.passthrough = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                    if not self.passthrough:
                        self.events.put("press")
                elif not is_down and self.down:
                    self.down = False
                    if self.passthrough:
                        self.passthrough = False
                        return user32.CallNextHookEx(None, n_code, w_param, l_param)
                    self.events.put("release")
                if not self.passthrough:
                    return 1  # съедаем клавишу
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _loop(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, kernel32.GetModuleHandleW(None), 0)
        if not hook:
            self.error = f"SetWindowsHookEx: ошибка {ctypes.get_last_error()}"
            self.ready.set()
            return
        self.ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWindowsHookEx(hook)

    def stop(self):
        if self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


def caps_off_if_on() -> None:
    """Если при запуске CapsLock был включён — выключаем (дальше он нажиматься не будет)."""
    if user32.GetKeyState(VK_CAPITAL) & 1:
        tap_combo([VK_CAPITAL])


# ======================================================================== трей и сигналы
def drop_icon(Image, ImageDraw, color, size: int = 64):
    """Капля со звуковой волной (как в tools/make_icons.py, упрощённая для трея)."""
    import math

    ss = 4
    k = size * ss / 64.0
    tip, cx, cy, r = (32.0, 3.0), 32.0, 39.0, 21.0
    d = math.hypot(cx - tip[0], cy - tip[1])
    a, base, t = math.asin(r / d), math.atan2(cy - tip[1], cx - tip[0]), math.sqrt(d * d - r * r)
    (x1, y1), (x2, y2) = [(tip[0] + t * math.cos(base + s * a), tip[1] + t * math.sin(base + s * a)) for s in (-1, 1)]
    a1, a2 = math.atan2(y1 - cy, x1 - cx), math.atan2(y2 - cy, x2 - cx)
    if a2 < a1:
        a2 += 2 * math.pi
    pts = [tip] + [(cx + r * math.cos(a1 + (a2 - a1) * i / 120), cy + r * math.sin(a1 + (a2 - a1) * i / 120))
                   for i in range(121)]
    img = Image.new("RGBA", (size * ss, size * ss), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    dr.polygon([(x * k, y * k) for x, y in pts], fill=tuple(color) + (255,))
    for x, h in ((24.0, 11.0), (32.0, 22.0), (40.0, 11.0)):
        dr.rounded_rectangle(((x - 2.8) * k, (cy - h / 2) * k, (x + 2.8) * k, (cy + h / 2) * k),
                             radius=2.8 * k, fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


class Tray:
    COLORS = {"loading": (140, 140, 140), "idle": (40, 120, 220), "rec": (220, 40, 40), "busy": (240, 150, 20)}
    TITLES = {"loading": "Voice Drop: загрузка модели…", "idle": "Voice Drop: держите {key}",
              "rec": "Voice Drop: запись", "busy": "Voice Drop: распознавание"}

    def __init__(self, key_name: str, on_exit):
        import pystray
        from PIL import Image, ImageDraw

        self.key_name = key_name
        self.images = {}
        for name, color in self.COLORS.items():
            self.images[name] = drop_icon(Image, ImageDraw, color)
        menu = pystray.Menu(
            pystray.MenuItem("Открыть лог", lambda: os.startfile(LOG_FILE)),
            pystray.MenuItem("Настройки (args.txt)", lambda: os.startfile(ARGS_FILE)),
            pystray.MenuItem("Выход", lambda icon, item: on_exit()),
        )
        self.icon = pystray.Icon(APP_NAME, self.images["loading"], self.TITLES["loading"], menu)

    def set(self, state: str) -> None:
        try:
            self.icon.icon = self.images[state]
            self.icon.title = self.TITLES[state].format(key=self.key_name)
        except Exception:
            pass

    def notify(self, text: str) -> None:
        try:
            self.icon.notify(text, "Voice Drop")
        except Exception:
            pass


def beep(freq: int, enabled: bool) -> None:
    if enabled:
        import winsound

        threading.Thread(target=winsound.Beep, args=(freq, 60), daemon=True).start()


# ======================================================================== приложение
class App:
    def __init__(self, args):
        self.args = args
        self.events: queue.Queue = queue.Queue()
        self.tray = Tray(args.key.upper(), self.exit)
        self.session: Session | None = None
        self.stream = None
        self.sr = 16000
        self.prev_finisher: threading.Thread | None = None
        self.pending = 0
        self.paster = Paster(args.method, args.paste, restore=not args.no_restore_clipboard)
        self.hook: KeyHook | None = None

    def exit(self):
        log.info("Выход")
        if self.hook:
            self.hook.stop()
        try:
            self.tray.icon.stop()
        finally:
            os._exit(0)

    # ---------- микрофон
    def _open_stream(self):
        import sounddevice as sd

        def cb(indata, frames, t, status):
            s = self.session
            if s is not None:
                s.feed(indata[:, 0].copy())

        dev = self.args.device
        if dev is not None and str(dev).isdigit():
            dev = int(dev)
        for sr in (16000, None):
            try:
                if sr is None:
                    sr = int(sd.query_devices(dev, "input")["default_samplerate"])
                self.stream = sd.InputStream(samplerate=sr, channels=1, dtype="float32",
                                             blocksize=int(sr * 0.05), device=dev, callback=cb)
                self.stream.start()
                self.sr = sr
                return
            except Exception as e:
                log.debug("Микрофон с частотой %s не открылся: %s", sr, e)
        raise RuntimeError("Не удалось открыть микрофон")

    def _close_stream(self):
        if self.stream is not None and not self.args.keep_mic_open:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    # ---------- нажатие / отпускание
    def on_press(self):
        if self.session is not None:
            return
        try:
            if self.stream is None:
                self._open_stream()
        except Exception as e:
            log.error("%s", e)
            self.tray.notify(f"Ошибка микрофона: {e}")
            return
        self.session = Session(self.recognizer, self.sr)
        self.tray.set("rec")
        beep(880, self.args.beep)
        log.info("● запись")

    def on_release(self):
        s = self.session
        if s is None:
            return
        self.session = None
        self._close_stream()
        beep(520, self.args.beep)
        self.pending += 1
        self.tray.set("busy")
        held = time.time() - s.started
        prev = self.prev_finisher

        def finish():
            try:
                text = s.finish()
                if prev is not None:
                    prev.join()
                if held < MIN_PRESS_S or not text:
                    log.info("○ пусто")
                    return
                if self.args.trailing_space:
                    text += " "
                log.info("→ %s", text)
                self.paster.paste(text)
            except Exception:
                log.exception("Ошибка при распознавании/вставке")
            finally:
                self.pending -= 1
                if self.pending == 0 and self.session is None:
                    self.tray.set("idle")

        th = threading.Thread(target=finish, daemon=True)
        self.prev_finisher = th
        th.start()

    # ---------- запуск
    def _worker(self):
        try:
            self.recognizer = Recognizer(self.args.model, self.args.quantization, dry=self.args.dry_asr)
            vk = VK_NAMES[self.args.key.lower()]
            if vk == VK_CAPITAL:
                caps_off_if_on()
            self.hook = KeyHook(vk, self.events)
            if self.args.keep_mic_open:
                self._open_stream()
        except Exception as e:
            log.exception("Запуск не удался")
            self.tray.notify(f"Ошибка запуска: {e}")
            return
        self.tray.set("idle")
        self.tray.notify(f"Готов. Держите {self.args.key.upper()} и говорите.")
        log.info("Готов. Держите %s и говорите.", self.args.key.upper())
        while True:
            ev = self.events.get()
            try:
                self.on_press() if ev == "press" else self.on_release()
            except Exception:
                log.exception("Ошибка обработки клавиши")

    def run(self):
        threading.Thread(target=self._worker, daemon=True).start()
        self.tray.icon.run()


# ======================================================================== main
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
    s = Session(Recognizer(args.model, args.quantization, dry=args.dry_asr), sr)
    step = int(sr * 0.05)
    for i in range(0, len(x), step):
        s.feed(x[i:i + step])
        time.sleep(0.05 / args.speed)
    print(s.finish())


def single_instance() -> bool:
    kernel32.CreateMutexW(None, False, "Local\\voice-drop-single-instance")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def main() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(CONF_DIR, exist_ok=True)
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

    argv = sys.argv[1:]
    if os.path.exists(ARGS_FILE):
        with open(ARGS_FILE, encoding="utf-8-sig") as f:
            extra = " ".join(line for line in f if line.strip() and not line.lstrip().startswith("#"))
        argv = shlex.split(extra, posix=False) + argv

    p = argparse.ArgumentParser(description="Voice Drop — голосовой ввод по удержанию CapsLock (GigaAM-v3 от Сбера)")
    p.add_argument("--key", default="capslock", choices=sorted(VK_NAMES),
                   help="клавиша записи (по умолчанию capslock)")
    p.add_argument("--model", default="gigaam-v3-e2e-rnnt",
                   help="модель onnx-asr: gigaam-v3-e2e-rnnt (по умолчанию), gigaam-v3-e2e-ctc, "
                        "gigaam-multilingual-ctc …")
    p.add_argument("--quantization", default=None, help="напр. int8 (если есть в репозитории модели)")
    p.add_argument("--method", default="paste", choices=["paste", "type"],
                   help="paste — через буфер обмена (быстро), type — печатать посимвольно")
    p.add_argument("--paste", default="ctrl+v", choices=sorted(Paster.COMBOS), help="комбинация вставки")
    p.add_argument("--device", default=None, help="микрофон (номер или имя, см. --list-devices)")
    p.add_argument("--list-devices", action="store_true")
    p.add_argument("--keep-mic-open", action="store_true", help="держать микрофон открытым постоянно")
    p.add_argument("--no-trailing-space", dest="trailing_space", action="store_false")
    p.add_argument("--no-restore-clipboard", action="store_true")
    p.add_argument("--beep", action="store_true", help="звуковые сигналы в начале и в конце записи")
    p.add_argument("--no-beep", action="store_false", dest="beep", help=argparse.SUPPRESS)  # прежний параметр
    p.add_argument("--test-file", help="проверить распознавание на WAV-файле и выйти")
    p.add_argument("--speed", type=float, default=4.0, help=argparse.SUPPRESS)
    p.add_argument("--dry-asr", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)

    handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
    if sys.stderr is not None:  # под pythonw.exe консоли нет
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    if args.list_devices:
        import sounddevice as sd

        print(sd.query_devices())
        return
    if args.test_file:
        test_file(args)
        return
    if not os.path.exists(ARGS_FILE):
        with open(ARGS_FILE, "w", encoding="utf-8") as f:
            f.write("# Параметры Voice Drop (по одному или несколько на строке). Примеры:\n"
                    "# --method type\n# --paste shift+insert\n# --beep\n# --key f13\n")
    if not single_instance():
        log.info("Уже запущен — выходим")
        return
    App(args).run()


if __name__ == "__main__":
    main()
