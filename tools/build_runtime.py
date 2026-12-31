#!/usr/bin/env python3
"""
Готовое окружение Python для установщиков: интерпретатор (python-build-standalone) и библиотеки
из requirements/<os>.lock в одном каталоге. Установщик кладёт его рядом с программой, и на
компьютере пользователя ничего не скачивается и не собирается.

    python3 tools/build_runtime.py dist/runtime-linux        # на Linux x86-64
    python  tools/build_runtime.py dist/runtime-windows      # на Windows x86-64

Собирается только для той системы, на которой запущен: библиотеки ставит pip этого же
интерпретатора. Скачанный архив лежит в dist/.cache и сверяется по SHA256.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Обновить: https://github.com/astral-sh/python-build-standalone/releases, хеши в файле SHA256SUMS релиза
RELEASE = "20261215"
PYTHON = "3.12.16"
ARCHIVES = {
    "linux": (f"cpython-{PYTHON}+{RELEASE}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
              "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad"),
    "windows": (f"cpython-{PYTHON}+{RELEASE}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz",
                "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da"),
}
# Не нужно для работы программы (пути от каталога стандартной библиотеки и от site-packages)
STDLIB_EXTRA = ["ensurepip", "idlelib", "lib2to3", "pydoc_data", "test", "turtledemo", "tkinter/test"]
SITE_EXTRA = ["pip", "onnxruntime/transformers", "onnxruntime/tools", "onnxruntime/quantization", "numpy/f2py"]
CHECK = "import numpy, onnxruntime, onnx_asr, huggingface_hub, sounddevice, yaml, tkinter, ssl, sqlite3"


def fetch(name: str, sha256: str) -> str:
    cache = os.path.join(ROOT, "dist", ".cache")
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, name)
    if not os.path.exists(path):
        url = ("https://github.com/astral-sh/python-build-standalone/releases/download/"
               f"{RELEASE}/{name.replace('+', '%2B')}")
        print(f"  {url}")
        with urllib.request.urlopen(url, timeout=60) as r, open(path + ".part", "wb") as f:  # noqa: S310
            shutil.copyfileobj(r, f)
        os.replace(path + ".part", path)
    with open(path, "rb") as f:
        got = hashlib.sha256(f.read()).hexdigest()
    if got != sha256:
        os.remove(path)
        raise SystemExit(f"{name}: SHA256 не совпал (ожидался {sha256}, получен {got})")
    return path


def remove(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    out = os.path.abspath(sys.argv[1])
    win = sys.platform == "win32"
    osname = "windows" if win else "linux"
    archive = fetch(*ARCHIVES[osname])

    with tempfile.TemporaryDirectory() as tmp:
        with tarfile.open(archive) as t:
            t.extractall(tmp, filter="data")
        remove(out)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.move(os.path.join(tmp, "python"), out)

    py = os.path.join(out, "python.exe") if win else os.path.join(out, "bin", "python3")
    lib = os.path.join(out, "Lib") if win else os.path.join(out, "lib", "python" + PYTHON.rpartition(".")[0])
    site = os.path.join(lib, "site-packages")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PIP_"))}
    env["PYTHONNOUSERSITE"] = "1"
    subprocess.run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-compile",
                    "--require-hashes", "-r", os.path.join(ROOT, "requirements", f"{osname}.lock")],
                   check=True, env=env)

    for name in STDLIB_EXTRA:
        remove(os.path.join(lib, *name.split("/")))
    for name in SITE_EXTRA:
        remove(os.path.join(site, *name.split("/")))
    for name in os.listdir(site):
        if name.startswith("pip-"):
            remove(os.path.join(site, name))
    for root, dirs, _ in os.walk(out):
        for d in [d for d in dirs if d == "__pycache__" or (d == "tests" and root.startswith(site))]:
            remove(os.path.join(root, d))
            dirs.remove(d)
    if win:
        for name in ("Scripts", "include", "libs"):
            remove(os.path.join(out, name))
    else:
        remove(os.path.join(out, "include"))
        remove(os.path.join(out, "share"))
        remove(os.path.join(out, "lib", "pkgconfig"))
        for name in os.listdir(lib):
            if name.startswith("config-"):
                remove(os.path.join(lib, name))
        for name in os.listdir(os.path.join(out, "lib")):
            if name.startswith("libpython"):  # интерпретатор собран статически, библиотека не используется
                remove(os.path.join(out, "lib", name))
        for name in os.listdir(os.path.join(out, "bin")):
            if name not in ("python3", "python3.12"):
                remove(os.path.join(out, "bin", name))

    # Байт-код собираем заранее: каталог программы на Linux доступен только на чтение, а без него
    # каждый запуск был бы медленнее. unchecked-hash: не сверять даты файлов после установки.
    subprocess.run([py, "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", lib],
                   check=True, env=env)
    check = CHECK + (", pystray, PIL.Image" if win else ", evdev")
    subprocess.run([py, "-c", check], check=True, env=env)
    size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(out) for f in fs
               if not os.path.islink(os.path.join(r, f)))
    print(f"  {out} ({size >> 20} МБ)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
