"""Выбор формата буфера обмена для восстановления (Linux), без реальных wl-paste/xclip."""
import pytest
import voice_drop as vd


def make(wayland, listing):
    c = vd.Clipboard.__new__(vd.Clipboard)  # без проверки наличия утилит
    c.wayland = wayland
    text_types = ("text/plain;charset=utf-8", "UTF8_STRING")
    c._read = lambda mime: listing if mime is None else (b"TXT" if mime in text_types else b"BIN:" + mime.encode())
    return c


@pytest.mark.parametrize("wayland,listing,expected", [
    (True, b"text/html\ntext/plain;charset=utf-8\n", (b"TXT", None)),
    (True, b"image/png\nx-kde-passwordManagerHint\n", (b"BIN:image/png", "image/png")),
    (False, b"TARGETS\nTIMESTAMP\nUTF8_STRING\n", (b"TXT", None)),
    (False, b"TARGETS\nTIMESTAMP\nSAVE_TARGETS\nimage/png\n", (b"BIN:image/png", "image/png")),
    (False, b"TARGETS\nPIXMAP\n", None),
    (True, None, None),
])
def test_get_picks_restorable_format(wayland, listing, expected):
    assert make(wayland, listing).get() == expected


def test_restore_uses_saved_mime():
    c = make(True, b"")
    seen = []
    c._set_bytes = lambda data, mime, primary=False: seen.append((data, mime, primary))
    c.restore((b"PNGDATA", "image/png"))
    c.restore((b"hello", None))
    assert seen == [(b"PNGDATA", "image/png", False), (b"hello", None, False)]
