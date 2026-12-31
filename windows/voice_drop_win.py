#!/usr/bin/env python3
"""
Voice Drop для Windows — голосовой ввод «push-to-talk».

Держите CapsLock — идёт запись и распознавание на лету (моделью Сбера GigaAM-v3, локально),
отпустите — распознанный текст вставляется в позицию курсора активного окна.
Shift+CapsLock — то же, но текст маленькими буквами, без пунктуации.

Как это устроено:
  * CapsLock перехватывается низкоуровневым хуком клавиатуры (WH_KEYBOARD_LL) и «съедается»,
    поэтому режим заглавных букв не включается. Ctrl+CapsLock работает как обычный CapsLock;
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
import shutil
import subprocess
import sys
import threading
import time
from ctypes import wintypes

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
    load_sounddevice,
    mic_field,
    models_field,
    portaudio_inputs,
    prepare_model,
    load_config,
    config_defaults,
    migrate_args_file,
    save_config,
    refresh_portaudio,
    SITE_URL,
    run_settings_form,
    run_test_file,
    run_with_timeout,
    settings_to_config,
    update_config,
)

from voice_drop_i18n import LANGS, set_lang, tr  # noqa: E402

log = logging.getLogger("voice-drop")

APP_NAME = "voice-drop"
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), APP_NAME)
CONF_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
LOG_FILE = os.path.join(DATA_DIR, "log.txt")
CONFIG_FILE = os.path.join(CONF_DIR, "config.yaml")
OLD_ARGS_FILE = os.path.join(CONF_DIR, "args.txt")  # до версии 1.5: параметры командной строки
UPDATES_DIR = os.path.join(DATA_DIR, "updates")
UPDATE_ASSET = r"VoiceDrop-Setup-[0-9.]+\.exe"

AUDIO_HANG_HELP = (
    "Звук не отвечает: {what} не завершилось за {timeout:.0f} с.\n"
    "  Обычно виноват драйвер звуковой карты или микрофон, занятый другой программой в монопольном режиме.\n"
    "  Что делать: переподключите микрофон или перезапустите службу «Windows Audio» (services.msc);\n"
    "  если не помогло, перезагрузите компьютер. Затем перезапустите Voice Drop."
)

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
user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
user32.EnumClipboardFormats.restype = wintypes.UINT
user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wintypes.UINT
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
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

VK_NAMES = {
    "capslock": VK_CAPITAL, "scrolllock": 0x91, "pause": 0x13, "rctrl": 0xA3, "ralt": 0xA5,
    "apps": 0x5D, "f13": 0x7C, "f14": 0x7D, "f15": 0x7E,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}


KEY_LABELS = [("capslock", "CapsLock"), ("rctrl", "Правый Ctrl"), ("ralt", "Правый Alt"), ("apps", "Клавиша меню"),
              ("scrolllock", "Scroll Lock"), ("pause", "Pause"), ("f13", "F13"), ("f14", "F14"), ("f15", "F15"),
              *[(f"f{i}", f"F{i}") for i in range(1, 13)]]
METHOD_LABELS = [("paste", "Через буфер обмена (быстро)"), ("type", "Печатать посимвольно (буфер не трогается)")]
PASTE_LABELS = [("ctrl+v", "Ctrl+V"), ("shift+insert", "Shift+Insert")]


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


CF_TEXT, CF_OEMTEXT, CF_LOCALE = 1, 7, 16
_TEXT_FORMATS = {CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE}


def clipboard_has_non_text() -> bool:
    """True, если в буфере не текст (картинка, файлы). Такое содержимое мы не умеем сохранить
    и вернуть, поэтому буфер лучше не трогать. Если текст есть (в том числе вместе с HTML
    из браузера), вернём его простым текстом, как раньше."""
    if user32.IsClipboardFormatAvailable(CF_UNICODETEXT) or not _open_clipboard():
        return False
    try:
        fmt = user32.EnumClipboardFormats(0)
        while fmt:
            if fmt not in _TEXT_FORMATS:
                return True
            fmt = user32.EnumClipboardFormats(fmt)
        return False
    finally:
        user32.CloseClipboard()


def _hglobal(data: bytes):
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(data)))
    if not h:
        return None
    p = kernel32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    kernel32.GlobalUnlock(h)
    return h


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


def clipboard_set(text: str, private: bool = False) -> bool:
    """Кладёт текст в буфер. private=True: не сохранять в журнал буфера (Win+V) и не синхронизировать."""
    h = _hglobal((text + "\0").encode("utf-16-le"))
    if not h:
        return False
    if not _open_clipboard():
        kernel32.GlobalFree(h)
        return False
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            return False
        if private:
            zero = (0).to_bytes(4, "little")
            for name, data in (("ExcludeClipboardContentFromMonitorProcessing", zero),
                               ("CanIncludeInClipboardHistory", zero),
                               ("CanUploadToCloudClipboard", zero)):
                fmt = user32.RegisterClipboardFormatW(name)
                hp = _hglobal(data) if fmt else None
                if hp and not user32.SetClipboardData(fmt, hp):
                    kernel32.GlobalFree(hp)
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
        if self.restore and clipboard_has_non_text():
            log.info("В буфере не текст (картинка, файлы…): чтобы его не потерять, печатаю посимвольно")
            type_unicode(text)
            return
        old = clipboard_get() if self.restore else None
        if not clipboard_set(text, private=True):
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
                    # Ctrl+CapsLock — обычный CapsLock
                    self.passthrough = self.vk == VK_CAPITAL and bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                    if not self.passthrough:
                        # с Shift — текст маленькими буквами, без пунктуации
                        shift = user32.GetAsyncKeyState(VK_SHIFT) & 0x8000
                        self.events.put("press-plain" if shift else "press")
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
def drop_icon(Image, ImageDraw, color, size: int = 64, crossed: bool = False):
    """Капля со звуковой волной (как в tools/make_icons.py, упрощённая для трея);
    crossed=True — перечёркнутая (ошибка)."""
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
    if crossed:
        dr.line(((8 * k, 58 * k), (56 * k, 6 * k)), fill=(255, 255, 255, 255), width=int(10 * k))
        dr.line(((8 * k, 58 * k), (56 * k, 6 * k)), fill=(200, 30, 30, 255), width=int(6 * k))
    return img.resize((size, size), Image.LANCZOS)


class Tray:
    COLORS = {"loading": (140, 140, 140), "idle": (40, 120, 220), "rec": (220, 40, 40), "busy": (240, 150, 20),
              "error": (140, 140, 140)}
    TITLES = {"loading": "Загрузка модели…", "idle": "Держите {key} и говорите",
              "rec": "Запись", "busy": "Распознавание", "error": "Ошибка (см. лог)"}

    def __init__(self, key_name: str, on_exit, on_settings, on_check_update, on_install_update):
        import pystray
        from PIL import Image, ImageDraw

        self.key_name = key_name
        self.images = {}
        for name, color in self.COLORS.items():
            self.images[name] = drop_icon(Image, ImageDraw, color, crossed=name == "error")
        self.update_version: str | None = None
        menu = pystray.Menu(
            # заголовок меню: название и версия
            pystray.MenuItem(f"Voice Drop {app_version()}", lambda icon, item: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda item: tr("Установить обновление {v}", v=self.update_version),
                             lambda icon, item: on_install_update(), visible=lambda item: bool(self.update_version)),
            pystray.MenuItem(tr("Настройки…"), lambda icon, item: on_settings()),
            pystray.MenuItem(tr("Проверить обновления"), lambda icon, item: on_check_update()),
            pystray.MenuItem(tr("Сайт программы"), lambda: os.startfile(SITE_URL)),
            pystray.MenuItem(tr("Открыть лог"), lambda: os.startfile(LOG_FILE)),
            pystray.MenuItem(tr("Выход"), lambda icon, item: on_exit()),
        )
        self.icon = pystray.Icon(APP_NAME, self.images["loading"], "Voice Drop: " + tr(self.TITLES["loading"]), menu)

    def set(self, state: str, title: str | None = None) -> None:
        try:
            self.icon.icon = self.images[state]
            self.icon.title = "Voice Drop: " + tr(title or self.TITLES[state]).format(key=self.key_name)
        except Exception:
            pass

    def show_update(self, version: str | None) -> None:
        self.update_version = version
        try:
            self.icon.update_menu()
        except Exception:
            pass

    def notify(self, text: str, **kw) -> None:
        """text — русская строка-ключ перевода, kw — подстановки."""
        try:
            self.icon.notify(tr(text, **kw), "Voice Drop")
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
        self.tray = Tray(args.key.upper(), self.exit, self.open_settings, self.check_updates_now, self.install_update)
        self.session: Session | None = None
        self.stream = None
        self.sr = 16000
        self.prev_finisher: threading.Thread | None = None
        self.pending = 0
        self.pending_lock = threading.Lock()
        self.paster = Paster(args.method, args.paste, restore=not args.no_restore_clipboard)
        self.hook: KeyHook | None = None
        self.sd = None
        self.audio_hung: str | None = None  # текст ошибки, если звук однажды завис
        self.recognizer: Recognizer | None = None
        self.stream_lock = threading.RLock()  # микрофон меняют и клавиша, и окно настроек
        self.reopen_pending = False  # микрофон сменили во время записи
        self.settings_busy = threading.Lock()
        self.update_busy = threading.Lock()
        self.updates = UpdateChecker(app_version(), UPDATE_ASSET, enabled=lambda: self.args.update_check,
                                     on_found=self._on_update_found)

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
        if self.audio_hung:
            raise AudioHang(self.audio_hung)
        with self.stream_lock:
            try:
                run_with_timeout(self._open_stream_impl, self.args.audio_timeout, "открытие микрофона",
                                 AUDIO_HANG_HELP)
            except AudioHang as e:
                self.audio_hung = str(e)
                raise

    def _open_stream_impl(self):
        sd = self.sd

        def cb(indata, frames, t, status):
            s = self.session
            if s is not None:
                s.feed(indata[:, 0].copy())

        dev = device_arg(self.args.device)
        last: Exception | None = None
        for sr in (16000, None):
            stream = None
            try:
                if sr is None:
                    sr = int(sd.query_devices(dev, "input")["default_samplerate"])
                stream = sd.InputStream(samplerate=sr, channels=1, dtype="float32",
                                        blocksize=int(sr * 0.05), device=dev, callback=cb)
                stream.start()
                self.stream = stream
                self.sr = sr
                return
            except Exception as e:
                last = e
                log.warning("Микрофон %r с частотой %s не открылся: %s", dev, sr or "по умолчанию", e)
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
        raise RuntimeError(f"Не удалось открыть микрофон: {last}") from last

    def _close_stream(self, force: bool = False):
        with self.stream_lock:
            if self.stream is not None and (force or not self.args.keep_mic_open):
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception:
                    pass
                self.stream = None

    def _reopen_mic(self):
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
                    self.tray.notify("Ошибка микрофона: {e}", e=e)

    # ---------- окно настроек
    def open_settings(self):
        if self.sd is None or self.recognizer is None:
            self.tray.notify("Настройки откроются, когда загрузится модель.")
            return
        if not self.settings_busy.acquire(blocking=False):
            return  # окно уже открыто
        threading.Thread(target=self._settings_thread, name="settings", daemon=True).start()

    def _input_devices(self) -> list[dict]:
        with self.stream_lock:
            if self.stream is None and self.session is None:
                try:  # подхватить подключённые после запуска микрофоны
                    run_with_timeout(lambda: refresh_portaudio(self.sd), self.args.audio_timeout,
                                     "обновление списка микрофонов", AUDIO_HANG_HELP)
                except Exception as e:
                    log.warning("Список микрофонов не обновился: %s", e)
        return portaudio_inputs(self.sd)

    def _settings_fields(self) -> list[dict]:
        a = self.args
        return [
            mic_field(self._input_devices(), "device" if a.device else None, a.device),
            choice_field("lang", "Язык интерфейса", "lang", LANGS, a.lang, "ru", restart=True),
            choice_field("key", "Клавиша записи", "key", KEY_LABELS, a.key.lower(), "capslock", restart=True,
                         hint="Shift + эта клавиша: текст маленькими буквами, без пунктуации"),
            models_field(a.model, a.quantization, "gigaam-v3-e2e-rnnt"),
            choice_field("method", "Как вставлять текст", "method", METHOD_LABELS, a.method, "paste"),
            choice_field("paste", "Комбинация вставки", "paste", PASTE_LABELS, a.paste, "ctrl+v"),
            flag_field("beep", "Звуковые сигналы в начале и в конце записи", "beep", a.beep),
            flag_field("space", "Ставить пробел после вставленного текста", "trailing_space", a.trailing_space),
            flag_field("restore", "Возвращать прежнее содержимое буфера обмена", "restore_clipboard",
                       not a.no_restore_clipboard),
            flag_field("keep_mic", "Держать микрофон открытым (нет задержки в начале записи)", "keep_mic_open",
                       a.keep_mic_open, restart=True),
            flag_field("autostart", "Запускать при входе в систему", "autostart", a.autostart),
            flag_field("updates", "Автоматически проверять обновления (раз в день)", "update_check", a.update_check),
        ]

    def _settings_thread(self):
        try:
            fields = self._settings_fields()
            form = {"title": "Voice Drop — настройки", "config_file": CONFIG_FILE, "site_url": SITE_URL,
                    "version": app_version(), "fields": fields}
            try:
                values = run_settings_form(form)
            except Exception as e:
                log.warning("Окно настроек не открылось (%s), открываю файл настроек", e)
                if not os.path.exists(CONFIG_FILE):
                    save_config(CONFIG_FILE, {}, build_parser())
                try:
                    os.startfile(CONFIG_FILE)
                except OSError:  # у .yaml нет программы для открытия
                    subprocess.Popen(["notepad.exe", CONFIG_FILE])
                return
            if values is not None:
                self.apply_settings(fields, values)
        except Exception:
            log.exception("Ошибка окна настроек")
        finally:
            self.settings_busy.release()

    def apply_settings(self, fields: list[dict], values: dict):
        changes, changed = settings_to_config(fields, values)
        if not changed:
            return
        update_config(CONFIG_FILE, changes, build_parser())
        log.info("Настройки сохранены (%s)", ", ".join(sorted(changed)))
        if any(f.get("restart") for f in fields if f["id"] in changed):
            self.restart()
            return
        a, v = self.args, values
        if "mic" in changed:
            kind, _, val = v["mic"].partition(":")
            a.device = val or None
            self._reopen_mic()
        a.method = self.paster.method = v["method"]
        a.paste = v["paste"]
        self.paster.combo = Paster.COMBOS[a.paste]
        a.beep = v["beep"]
        a.trailing_space = v["space"]
        a.no_restore_clipboard = not v["restore"]
        self.paster.restore = v["restore"]
        a.update_check = v["updates"]
        if "autostart" in changed:
            a.autostart = v["autostart"]
            apply_autostart(a.autostart)
        self.tray.notify("Настройки применены.")

    # ---------- обновления
    def _on_update_found(self, info: dict):
        log.info("Доступна новая версия %s: %s", info["version"], info["page"])
        self.tray.show_update(info["version"])
        self.tray.notify("Доступна версия {v}. Установить: меню капли → «Установить обновление».", v=info["version"])

    def check_updates_now(self):
        def run():
            try:
                info = self.updates.check(announce=False)
                if info is None:
                    self.tray.notify("У вас последняя версия ({v}).", v=self.updates.current)
                    return
                log.info("Доступна новая версия %s: %s", info["version"], info["page"])
                self.tray.show_update(info["version"])  # пункт меню — если сейчас выберут «Позже»
                self.install_update()  # сразу окно «Что нового» с кнопками «Установить» / «Позже»
            except Exception as e:
                log.warning("Проверка обновлений не удалась: %s", e)
                self.tray.notify("Не удалось проверить обновления: {e}", e=e)
        threading.Thread(target=run, name="update-check", daemon=True).start()

    def install_update(self):
        if not self.update_busy.acquire(blocking=False):
            return
        threading.Thread(target=self._install_update_thread, name="update-install", daemon=True).start()

    def _install_update_thread(self):
        try:
            info = self.updates.found
            if info is None:
                return
            if not info.get("sha256"):
                self.tray.notify("Автоматическая установка недоступна, открываю страницу релиза.")
                os.startfile(info["page"])
                return
            if not confirm_update(info):
                return  # «Позже»
            self.tray.notify("Скачиваю Voice Drop {v}…", v=info["version"])
            path = download_verified(info, UPDATES_DIR)
            log.info("Обновление скачано и проверено: %s; запускаю установщик", path)
            prev = self.prev_finisher
            if prev is not None:
                prev.join(timeout=15)
            self._close_stream(force=True)
            if self.hook:
                self.hook.stop()
            release_single_instance()
            # /SILENT: без вопросов, но с окном прогресса; установщик сам перезапустит программу
            subprocess.Popen([path, "/SILENT", "/NORESTART"], cwd=UPDATES_DIR)
            try:
                self.tray.icon.stop()
            finally:
                os._exit(0)
        except Exception as e:
            log.exception("Ошибка обновления")
            self.tray.notify("Обновление не удалось: {e}", e=e)
        finally:
            self.update_busy.release()

    def restart(self):
        """Перезапуск с теми же параметрами командной строки: новый процесс перечитает config.yaml."""
        log.info("Перезапуск, чтобы применить настройки")
        prev = self.prev_finisher
        if prev is not None:
            prev.join(timeout=15)  # дождаться вставки последнего текста
        self._close_stream(force=True)
        if self.hook:
            self.hook.stop()
        release_single_instance()
        subprocess.Popen([sys.executable, os.path.abspath(__file__), *sys.argv[1:]], cwd=DATA_DIR)
        try:
            self.tray.icon.stop()
        finally:
            os._exit(0)

    # ---------- нажатие / отпускание
    def on_press(self, plain: bool = False):
        if self.session is not None:
            return
        try:
            if self.stream is None:
                self._open_stream()
        except AudioHang as e:
            log.error("%s", e)
            self.tray.set("error", "Звук не отвечает")
            self.tray.notify("Звук не отвечает (драйвер или микрофон). Подробности в логе.")
            return
        except Exception as e:
            log.error("%s", e)
            self.tray.notify("Ошибка микрофона: {e}", e=e)
            return
        self.session = Session(self.recognizer, self.sr, plain)
        self.tray.set("rec")
        beep(880, self.args.beep)
        log.info("● запись%s", " (маленькими буквами, без пунктуации)" if plain else "")

    def on_release(self):
        s = self.session
        if s is None:
            return
        self.session = None
        self._close_stream()
        if self.reopen_pending:
            self._reopen_mic()
        beep(520, self.args.beep)
        with self.pending_lock:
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
                with self.pending_lock:
                    self.pending -= 1
                    left = self.pending
                if left == 0 and self.session is None:
                    self.tray.set("idle")

        th = threading.Thread(target=finish, daemon=True)
        self.prev_finisher = th
        th.start()

    # ---------- запуск
    def _worker(self):
        try:
            self.sd = load_sounddevice(self.args.audio_timeout, AUDIO_HANG_HELP)
            if not self.args.dry_asr:
                prepare_model(self.args.model, self.args.quantization,
                              lambda text: self.tray.set("loading", text), self.tray.notify)
            self.recognizer = Recognizer(self.args.model, self.args.quantization, dry=self.args.dry_asr)
            vk = VK_NAMES[self.args.key.lower()]
            if vk == VK_CAPITAL:
                caps_off_if_on()
            self.hook = KeyHook(vk, self.events)
            if self.args.keep_mic_open:
                self._open_stream()
        except AudioHang as e:
            log.error("%s", e)
            self.tray.set("error", "Звук не отвечает")
            self.tray.notify("Звук не отвечает, Voice Drop не запущен. Подробности в логе.")
            return
        except Exception as e:
            log.exception("Запуск не удался")
            self.tray.set("error")
            self.tray.notify("Ошибка запуска: {e}", e=e)
            return
        self.tray.set("idle")
        self.updates.start()
        self.tray.notify("Готов. Держите {key} и говорите.", key=self.args.key.upper())
        log.info("Готов. Держите %s и говорите.", self.args.key.upper())
        while True:
            ev = self.events.get()
            try:
                if ev == "release":
                    self.on_release()
                else:
                    self.on_press(plain=ev == "press-plain")
            except Exception:
                log.exception("Ошибка обработки клавиши")

    def run(self):
        threading.Thread(target=self._worker, daemon=True).start()
        self.tray.icon.run()


# ======================================================================== main
_MUTEX = None


def single_instance() -> bool:
    global _MUTEX
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\voice-drop-single-instance")
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def release_single_instance() -> None:
    """Перед перезапуском: иначе новый процесс решит, что программа уже запущена."""
    global _MUTEX
    if _MUTEX:
        kernel32.CloseHandle(_MUTEX)
        _MUTEX = None


CSIDL_PROGRAMS, CSIDL_STARTUP = 0x0002, 0x0007
SHORTCUT_NAME = "Voice Drop.lnk"  # так его называет установщик в меню «Пуск» и в «Автозагрузке»


def shell_folder(csidl: int) -> str:
    buf = ctypes.create_unicode_buffer(260)
    hr = ctypes.WinDLL("shell32").SHGetFolderPathW(None, csidl, None, 0, buf)
    if hr != 0:
        raise OSError(f"SHGetFolderPathW({csidl:#x}): {hr & 0xFFFFFFFF:#x}")
    return buf.value


def apply_autostart(enabled: bool) -> None:
    """Привести ярлык в папке «Автозагрузка» в соответствие с настройкой «autostart».

    Установщик при каждом обновлении создаёт ярлык заново, поэтому выключенный автозапуск
    применяется и при старте программы. Ярлык для включения копируется из меню «Пуск».
    """
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.normcase(os.path.abspath(sys.executable)).startswith(here + os.sep):
        return  # запуск из исходников (Python не из каталога программы): ярлыки не наши
    try:
        lnk = os.path.join(shell_folder(CSIDL_STARTUP), SHORTCUT_NAME)
        if not enabled:
            if os.path.exists(lnk):
                os.remove(lnk)
                log.info("Настройки: автозапуск выключен (удалён %s)", lnk)
            return
        if os.path.exists(lnk):
            return
        src = os.path.join(shell_folder(CSIDL_PROGRAMS), SHORTCUT_NAME)
        if not os.path.exists(src):
            log.warning("Автозапуск не включён: нет ярлыка %s (переустановите Voice Drop)", src)
            return
        shutil.copyfile(src, lnk)
        log.info("Настройки: автозапуск включён (%s)", lnk)
    except OSError as e:
        log.warning("Не удалось изменить автозапуск: %s", e)


def build_parser() -> argparse.ArgumentParser:
    """Параметры командной строки; значения по умолчанию для них берутся из config.yaml."""
    p = argparse.ArgumentParser(description="Voice Drop — голосовой ввод по удержанию CapsLock (GigaAM-v3 от Сбера)")
    p.add_argument("--key", default="capslock", choices=sorted(VK_NAMES),
                   help="клавиша записи (по умолчанию capslock)")
    p.add_argument("--model", default="gigaam-v3-e2e-rnnt",
                   help="модель onnx-asr: gigaam-v3-e2e-rnnt (по умолчанию), gigaam-v3-e2e-ctc, "
                        "gigaam-v4-e2e-rnnt, gigaam-multilingual-ctc …")
    p.add_argument("--quantization", default=None, help="напр. int8 (если есть в репозитории модели)")
    p.add_argument("--method", default="paste", choices=["paste", "type"],
                   help="paste — через буфер обмена (быстро), type — печатать посимвольно")
    p.add_argument("--paste", default="ctrl+v", choices=sorted(Paster.COMBOS), help="комбинация вставки")
    p.add_argument("--lang", default="ru", choices=[code for code, _ in LANGS], help="язык интерфейса (ru)")
    p.add_argument("--device", default=None, help="микрофон (номер или имя, см. --list-devices)")
    p.add_argument("--list-devices", action="store_true")
    p.add_argument("--keep-mic-open", action="store_true", help="держать микрофон открытым постоянно")
    p.add_argument("--no-trailing-space", dest="trailing_space", action="store_false")
    p.add_argument("--no-restore-clipboard", action="store_true")
    p.add_argument("--beep", action="store_true", help="звуковые сигналы в начале и в конце записи")
    p.add_argument("--no-beep", action="store_false", dest="beep", help=argparse.SUPPRESS)  # прежний параметр
    p.add_argument("--no-update-check", dest="update_check", action="store_false",
                   help=f"не проверять обновления ({RELEASES_PAGE})")
    p.add_argument("--no-autostart", dest="autostart", action="store_false",
                   help="не запускать программу при входе в Windows")
    p.add_argument("--audio-timeout", type=float, default=15.0,
                   help="сколько секунд ждать звуковую подсистему, прежде чем сообщить о зависании (15)")
    p.add_argument("--test-file", help="проверить распознавание на WAV-файле и выйти")
    p.add_argument("--speed", type=float, default=4.0, help=argparse.SUPPRESS)
    p.add_argument("--dry-asr", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(CONF_DIR, exist_ok=True)
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

    p = build_parser()
    notes = [migrate_args_file(OLD_ARGS_FILE, CONFIG_FILE, build_parser(), posix=False)]
    cfg, warnings = load_config(CONFIG_FILE)
    defaults, bad = config_defaults(cfg, p)
    p.set_defaults(**defaults)
    args = p.parse_args(sys.argv[1:])
    set_lang(args.lang)

    handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
    if sys.stderr is not None:  # под pythonw.exe консоли нет
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for note in notes:
        if note:
            log.info("%s", note)
    for w in warnings + [f"{CONFIG_FILE}: {x}" for x in bad]:
        log.warning("%s", w)

    if args.list_devices:
        try:
            print(load_sounddevice(args.audio_timeout, AUDIO_HANG_HELP).query_devices())
        except AudioHang as e:
            log.error("%s", e)
            os._exit(2)  # поток с зависшим импортом не даст выйти обычным способом
        return
    if args.test_file:
        run_test_file(args)
        return
    if not os.path.exists(CONFIG_FILE):
        save_config(CONFIG_FILE, {}, build_parser())  # файл с подсказкой по ключам
    if not single_instance():
        log.info("Уже запущен — выходим")
        return
    apply_autostart(args.autostart)  # в т.ч. после обновления: установщик создаёт ярлык заново
    App(args).run()


if __name__ == "__main__":
    main()
