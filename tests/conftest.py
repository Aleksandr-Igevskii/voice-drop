import os
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "core"), os.path.join(ROOT, "linux")]

SR = 16000


def tone(seconds: float, amp: float = 0.3, freq: float = 220.0, syllables_hz: float = 3.0) -> np.ndarray:
    """«Речь»: тон, разбитый на слоги (огибающая — положительная полуволна синуса,
    между слогами паузы по 1/(2·syllables_hz) с, короче паузы разреза SIL_MIN_S) плюс шум."""
    t = np.arange(int(SR * seconds)) / SR
    env = np.maximum(0.0, np.sin(2 * np.pi * syllables_hz * t))
    return (amp * env * np.sin(2 * np.pi * freq * t) + silence(seconds, seed=1)).astype(np.float32)


def silence(seconds: float, amp: float = 0.002, seed: int = 0) -> np.ndarray:
    """«Тишина»: слабый шум микрофона."""
    return (amp * np.random.default_rng(seed).standard_normal(int(SR * seconds))).astype(np.float32)


def concat(*parts) -> np.ndarray:
    return np.concatenate(parts).astype(np.float32)


class FakeRecognizer:
    """Вместо модели: запоминает длину каждого отрезка и возвращает её текстом."""

    def __init__(self):
        self.calls: list[float] = []

    def __call__(self, audio, sr):
        self.calls.append(len(audio) / sr)
        return f"seg{len(self.calls)}"


@pytest.fixture
def fake_rec():
    return FakeRecognizer()
