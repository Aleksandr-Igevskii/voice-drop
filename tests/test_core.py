"""Тесты общей части: нарезка на фразы, детектор речи, сессия, файл параметров, --test-file."""
import argparse
import time
import wave

import numpy as np
import pytest
import voice_drop_core as core
from conftest import SR, concat, silence, tone


# ---------------------------------------------------------------- громкость
def test_frame_db_level_and_length():
    x = 0.5 * np.sin(2 * np.pi * 440 * np.arange(SR) / SR)
    db = core.frame_db(x, SR)
    assert len(db) == int(1 / core.FRAME_S)
    assert np.allclose(db, 20 * np.log10(0.5 / np.sqrt(2)), atol=0.2)


def test_frame_db_too_short():
    assert len(core.frame_db(np.zeros(10, dtype=np.float32), SR)) == 0


def test_noise_floor_defaults_and_clamp():
    assert core.noise_floor(np.zeros(0)) == -60.0
    assert core.noise_floor(core.frame_db(np.zeros(SR, dtype=np.float32), SR)) == -75.0


# ---------------------------------------------------------------- точка разреза
def _cut(x):
    return core.find_cut(x, SR, core.noise_floor(core.frame_db(x, SR)))


def test_no_cut_before_min_segment():
    assert _cut(concat(tone(1.0), silence(1.0))) is None


def test_cut_in_pause_after_phrase():
    x = concat(tone(3.0), silence(0.8), tone(1.0))
    cp = _cut(x)
    assert cp is not None
    assert 2.8 * SR <= cp <= 3.8 * SR


def test_latest_pause_is_chosen():
    x = concat(tone(3.0), silence(0.6), tone(2.0), silence(0.6), tone(0.5))
    assert _cut(x) / SR > 5.4


def test_short_pause_does_not_cut():
    assert _cut(concat(tone(3.0), silence(0.15), tone(3.0))) is None


def test_no_cut_in_continuous_speech_below_max():
    assert _cut(tone(10.0)) is None


def test_forced_cut_on_long_speech():
    cp = _cut(tone(core.MAX_SEG_S + 1))
    assert cp is not None
    assert core.MAX_SEG_S - 5.0 - 0.1 <= cp / SR <= core.MAX_SEG_S


def test_cut_never_longer_than_max_segment():
    """Накопилось 45 с (ASR не успевал): ни пауза в конце, ни принудительный разрез не дают отрезок > MAX_SEG_S."""
    with_late_pause = concat(tone(40.0), silence(0.8), tone(4.0))
    no_pause = tone(45.0)
    with_early_pause = concat(tone(10.0), silence(0.8), tone(34.0))
    for x in (with_late_pause, no_pause):
        assert _cut(x) / SR <= core.MAX_SEG_S
    assert 10.0 <= _cut(with_early_pause) / SR <= 10.8


# ---------------------------------------------------------------- есть ли речь
def test_has_speech():
    floor = -54.0
    assert core.has_speech(tone(1.0), SR, floor)
    assert not core.has_speech(silence(1.0), SR, floor)
    assert not core.has_speech(concat(silence(0.5), tone(0.06), silence(0.5)), SR, floor)
    assert not core.has_speech(np.zeros(0, dtype=np.float32), SR, floor)


# ---------------------------------------------------------------- сессия
def _feed(session, x, step=0.05, speed=None):
    """Подаёт звук кусками, как колбэк микрофона; speed — во сколько раз быстрее реального времени."""
    n = int(SR * step)
    for i in range(0, len(x), n):
        session.feed(x[i:i + n])
        if speed:
            time.sleep(step / speed)


def test_session_streams_phrases_in_order(fake_rec):
    s = core.Session(fake_rec, SR)
    _feed(s, concat(tone(3.0), silence(0.8), tone(3.0), silence(0.8), tone(1.0)), speed=5)
    text = s.finish()
    assert text == " ".join(f"seg{i + 1}" for i in range(len(fake_rec.calls)))
    assert len(fake_rec.calls) >= 2
    assert all(d <= core.MAX_SEG_S for d in fake_rec.calls)


def test_session_silence_gives_empty_text(fake_rec):
    s = core.Session(fake_rec, SR)
    _feed(s, silence(3.0))
    assert s.finish() == ""
    assert fake_rec.calls == []


def test_session_long_tail_is_split(fake_rec):
    """Отпустили клавишу раньше, чем воркер успел нарезать: хвост режется по MAX_SEG_S."""
    s = core.Session(fake_rec, SR)
    s.feed(tone(2 * core.MAX_SEG_S + 5))
    s.finish()
    assert len(fake_rec.calls) >= 3
    assert all(d <= core.MAX_SEG_S + 1e-6 for d in fake_rec.calls)
    assert sum(fake_rec.calls) == pytest.approx(2 * core.MAX_SEG_S + 5, abs=0.01)


def test_dry_recognizer():
    r = core.Recognizer("unused", None, dry=True)
    assert r(np.zeros(SR * 2, dtype=np.float32), SR) == "[2.0с]"


# ---------------------------------------------------------------- файл параметров
def _write(tmp_path, text):
    p = tmp_path / "args"
    p.write_text(text, encoding="utf-8")
    return str(p)


def test_args_posix(tmp_path):
    p = _write(tmp_path, '# комментарий\n--device "USB Mic"  # хвост\n\n--beep --paste ctrl+v\n')
    assert core.read_args_file(p) == ["--device", "USB Mic", "--beep", "--paste", "ctrl+v"]


def test_args_windows_keeps_backslashes(tmp_path):
    p = _write(tmp_path, '\ufeff# c\n--device "USB Mic" # хвост\n--test-file "C:\\Users\\Me\\a b.wav"\n')
    assert core.read_args_file(p, posix=False) == ["--device", "USB Mic", "--test-file", "C:\\Users\\Me\\a b.wav"]


def test_args_bad_line_skipped(tmp_path, capsys):
    p = _write(tmp_path, '--device "broken\n--beep\n')
    assert core.read_args_file(p) == ["--beep"]
    assert "строка пропущена" in capsys.readouterr().err


def test_args_missing_file(tmp_path):
    assert core.read_args_file(str(tmp_path / "nope")) == []


# ---------------------------------------------------------------- --test-file
def _wav(path, x, sr=SR, sampwidth=2, channels=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(sampwidth)
        w.setframerate(sr)
        if sampwidth == 2:
            data = np.repeat((x * 32767).astype(np.int16), channels)
        else:
            data = ((x + 1) * 127).astype(np.uint8)
        w.writeframes(data.tobytes())


def test_read_wav_stereo_to_mono(tmp_path):
    _wav(tmp_path / "s.wav", tone(0.5), channels=2)
    x, sr = core.read_wav(str(tmp_path / "s.wav"))
    assert sr == SR and x.ndim == 1 and len(x) == int(0.5 * SR)


def test_read_wav_rejects_8bit(tmp_path):
    _wav(tmp_path / "b.wav", tone(0.2), sampwidth=1)
    with pytest.raises(SystemExit):
        core.read_wav(str(tmp_path / "b.wav"))


def test_run_test_file_dry(tmp_path, capsys):
    _wav(tmp_path / "t.wav", concat(tone(3.0), silence(0.8), tone(4.0), silence(0.8), tone(2.0), silence(0.5)))
    args = argparse.Namespace(test_file=str(tmp_path / "t.wav"), model="x", quantization=None,
                              dry_asr=True, speed=8.0)
    core.run_test_file(args)
    out = capsys.readouterr().out.strip().splitlines()[-1]
    # сухой ASR печатает длину каждого отрезка: «[3.4с] [4.8с] …»; вместе это почти вся запись
    durations = [float(t.strip("[]с")) for t in out.split()]
    assert len(durations) >= 2, out
    assert sum(durations) == pytest.approx(11.1, abs=0.1), out


# ---------------------------------------------------------------- зависания звука
def test_run_with_timeout_returns_value():
    assert core.run_with_timeout(lambda: 42, 1.0, "x") == 42


def test_run_with_timeout_propagates_error():
    def boom():
        raise ValueError("нет устройства")

    with pytest.raises(ValueError, match="нет устройства"):
        core.run_with_timeout(boom, 1.0, "x")


def test_run_with_timeout_hang():
    with pytest.raises(core.AudioHang, match="открытие микрофона за 0.2 с"):
        core.run_with_timeout(lambda: time.sleep(5), 0.2, "открытие микрофона", "{what} за {timeout:.1f} с")


# ---------------------------------------------------------------- Shift + клавиша: маленькими буквами, без пунктуации
@pytest.mark.parametrize("text,expected", [
    ("Привет, мир.", "привет мир"),
    ("Первое. Второе! Правда?", "первое второе правда"),
    ("Ну вот... и всё…", "ну вот и всё"),
    ("«Да», — сказал он (тихо).", "да сказал он тихо"),
    ("США и Канада.", "сша и канада"),
    ("Кто-то пришёл - и ушёл.", "кто-то пришёл и ушёл"),
    ("В 10:30, это 3,5 часа, 5–10 % и -5.", "в 10:30 это 3,5 часа 5–10 % и -5"),
    ("Сайт Example.com.", "сайт example.com"),
    ("Слово,слово", "слово слово"),
    ("...", ""),
    ("", ""),
])
def test_as_plain(text, expected):
    assert core.as_plain(text) == expected


@pytest.mark.parametrize("plain,expected", [(False, "Один. Два."), (True, "один два")])
def test_session_plain(plain, expected):
    s = core.Session(lambda audio, sr: "", SR, plain)
    s.texts = ["Один.", "Два."]
    assert s.finish() == expected
