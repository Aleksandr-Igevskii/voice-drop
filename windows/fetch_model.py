"""
Скачивает модель onnx-asr с выводом прогресса (для установщика Voice Drop).

  python fetch_model.py <модель> [файл_прогресса] [от%] [до%]

Прогресс считается по росту каталога загрузки относительно суммарного размера
нужных файлов в репозитории Hugging Face. В файл прогресса пишется одна строка
«<процент>|<текст>», в консоль — та же строка.
"""
import fnmatch
import os
import sys
import threading
import time

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
# Xet-загрузчик пишет файл целиком в конце, и рост каталога не виден. Обычный HTTP
# пишет *.incomplete постепенно, по нему и считаем прогресс.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

import huggingface_hub as hh  # noqa: E402

model = sys.argv[1]
pfile = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
lo = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
hi = float(sys.argv[4]) if len(sys.argv) > 4 else 100.0


def report(pct: float, text: str) -> None:
    line = f"{int(pct)}|{text}"
    print("\r  " + text + " " * 10, end="", flush=True)
    if pfile:
        tmp = pfile + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8-sig") as f:  # BOM: так файл читает Inno Setup
                f.write(line)
            os.replace(tmp, pfile)
        except OSError:
            pass


def dir_size(path: str) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


_orig = hh.snapshot_download


def snapshot_with_progress(repo_id, *args, **kwargs):
    patterns = kwargs.get("allow_patterns")
    need = 0
    try:
        info = hh.HfApi().model_info(repo_id, files_metadata=True)
        for s in info.siblings or []:
            if not patterns or any(fnmatch.fnmatch(s.rfilename, p) for p in patterns):
                need += s.size or 0
    except Exception:  # noqa: BLE001 — без размеров покажем только скачанные МБ
        pass
    target = kwargs.get("local_dir") or os.path.join(
        hh.constants.HF_HUB_CACHE, "models--" + repo_id.replace("/", "--"))
    base = dir_size(target) if os.path.isdir(target) else 0
    if need and base >= need:
        need = 0  # уже скачано раньше, проверка займёт секунды
    stop = threading.Event()
    t0 = time.time()

    def monitor():
        while not stop.wait(0.5):
            got = max(0, (dir_size(target) if os.path.isdir(target) else 0) - base)
            mb = got / 2**20
            speed = mb / max(time.time() - t0, 0.1)
            if need:
                frac = min(got / need, 1.0)
                report(lo + (hi - lo) * frac,
                       f"Скачиваю модель: {mb:.0f} из {need / 2**20:.0f} МБ ({frac * 100:.0f}%), {speed:.1f} МБ/с")
            else:
                report(lo, f"Скачиваю модель: {mb:.0f} МБ, {speed:.1f} МБ/с")

    th = threading.Thread(target=monitor, daemon=True)
    th.start()
    try:
        return _orig(repo_id, *args, **kwargs)
    finally:
        stop.set()
        th.join()


hh.snapshot_download = snapshot_with_progress  # onnx_asr импортирует её в момент вызова

import onnx_asr  # noqa: E402

report(lo, "Скачиваю модель…")
onnx_asr.load_model(model)
report(hi, "Модель на месте")
print()
