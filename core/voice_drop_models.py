"""
Модели распознавания Voice Drop: какие скачаны, скачивание с докачкой и удаление.

Модель лежит в своём каталоге <данные программы>/models/<имя>/. Недокачанный файл хранится рядом
с окончанием .part, и следующая попытка продолжает его с того же места. Размеры и SHA256 файлов
закреплены здесь же, поэтому состояние моделей видно без интернета, а повреждённый файл не
попадёт в программу.

Программа до версии 1.8 скачивала модели в общий кэш Hugging Face. Полная модель оттуда
используется как есть, повторно она не скачивается.

Только стандартная библиотека: модуль импортирует и окно настроек. Проверка из терминала:

  python voice_drop_models.py list
  python voice_drop_models.py fetch gigaam-v3-e2e-rnnt
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("voice-drop")

HUB = "https://huggingface.co"
CHUNK = 256 * 1024
RETRIES = 6              # попыток подряд без единого нового байта, прежде чем сдаться
SPARE_BYTES = 200 << 20  # столько места на диске должно остаться после скачивания

_V3 = ("istupakov/gigaam-v3-onnx", "7f6d12bba540bd0b3bb1c198ad18d7e5b0f043c2")
_V3_CONFIG = ("config.json", 169, "a1f7fafb2f1c5ebc540390e9236370bbb2cdf38eb3b680c6981f10fd35bd2899")
_V4 = ("istupakov/gigaam-v4-onnx", "8dc5855a691fb7f77081a46bf74c33980647c137")
_V4_CONFIG = ("config.json", 259, "90a6eaf3b2c8de5b64cd42cebd7b7816a0cec6d75cc175b6647b84b1a0649b7d")
_ML = ("istupakov/gigaam-multilingual-ctc-onnx", "4c720637e4ea0ac45869423c1e361bff34bda6b7")

# имя модели в настройках (имя onnx-asr, у сжатых с окончанием -int8) → (репозиторий, ревизия, [(файл, размер, SHA256)])
FILES: dict[str, tuple[str, str, list[tuple[str, int, str]]]] = {
    "gigaam-v3-e2e-rnnt": (*_V3, [
        _V3_CONFIG,
        ("v3_e2e_rnnt_vocab.txt", 13354, "39abae20e692998290c574e606f11a9edef2902a1995463fcff63d1490cf22b7"),
        ("v3_e2e_rnnt_joint.onnx", 2712896, "602ff7017a93311aad34df1437c8d7f49911353c13d6eae7a6ee7b041339465c"),
        ("v3_e2e_rnnt_decoder.onnx", 4599910, "7b0a16d67fd2cb37061decc93c69e364a9ab27afee3c57495d55b1c974cf7231"),
        ("v3_e2e_rnnt_encoder.onnx", 885084534, "cd60b3764a832e8560ae6d3ad0b10adc1a42ffae412b9476f25620aae4f4a508"),
    ]),
    "gigaam-v3-e2e-ctc": (*_V3, [
        _V3_CONFIG,
        ("v3_e2e_ctc_vocab.txt", 2007, "142de7570b3de5b3035ce111a89c228e80e6085273731d944093ddf24fa539cd"),
        ("v3_e2e_ctc.onnx", 885950079, "377701bd33568f4733feec2db5b2dc12544fd09a5a5dfa69ccf55d161f84027a"),
    ]),
    "gigaam-v4-e2e-rnnt": (*_V4, [
        _V4_CONFIG,
        ("v4_rnnt_e2e_vocab.txt", 9982, "4af4f59269ff664ea6a55838b12fa0cb5e07bd5e019202b4d38b3fbc9275e923"),
        ("v4_rnnt_e2e_joint.onnx", 2724327, "290ab323122f1c2381168000dc89d8fd172734f1480cf6ad8887353b865bfe4c"),
        ("v4_rnnt_e2e_decoder.onnx", 4620615, "0dff58fd3ae31fb45eee39c31c4b1ceccba22af23ae86cd6363bf87596e6f0e3"),
        ("v4_rnnt_encoder.onnx", 943176567, "401ab97114efab14de7e88a94a86e13e70867a38b065d1a1dd059e62bf94f26e"),
    ]),
    "gigaam-v4-e2e-ctc": (*_V4, [
        _V4_CONFIG,
        ("v4_ctc_e2e_vocab.txt", 843, "c6a37fab667d53c37e66835c90083808daa116c3993c5e93ce518b5a3896de6e"),
        ("v4_ctc.onnx", 943816140, "bb3bc1f8b7fb942e45a3e2dc3238a48ff51c8a12447249dabd26e835fec58aee"),
    ]),
    "gigaam-multilingual-ctc": (*_ML, [
        ("config.json", 186, "dc078b91afa01d76669a0827c570e8865bd676bd357d97e8b8f4050592f06951"),
        ("multilingual_vocab.txt", 393, "4d130287892e1099fedfb3f93c4b4cf8a263151158801680b28977d1be4133f4"),
        ("multilingual_ctc.onnx", 885388622, "8bc803289f9cb5147ee95451fd9bdba219b1ecf1ddcd59a3651177c103c9eeec"),
    ]),
    "gigaam-v3-e2e-rnnt-int8": (*_V3, [
        _V3_CONFIG,
        ("v3_e2e_rnnt_vocab.txt", 13354, "39abae20e692998290c574e606f11a9edef2902a1995463fcff63d1490cf22b7"),
        ("v3_e2e_rnnt_joint.int8.onnx", 687791, "ade116563dbf66e503b0994efab6b5861412743e52bf31c39fc3fffa3783d5d1"),
        ("v3_e2e_rnnt_decoder.int8.onnx", 1159170, "89014e134865615b91e037157e46e389b1271e6072460efc010ea08e61e23146"),
        ("v3_e2e_rnnt_encoder.int8.onnx", 224570477,
         "4e0e076a6076cd110277e529b8ac8f32cd5297f7fbebad5341ae8ddb7d00817b"),
    ]),
    "gigaam-v3-e2e-ctc-int8": (*_V3, [
        _V3_CONFIG,
        ("v3_e2e_ctc_vocab.txt", 2007, "142de7570b3de5b3035ce111a89c228e80e6085273731d944093ddf24fa539cd"),
        ("v3_e2e_ctc.int8.onnx", 224893347, "2e3fcb7a7b66030336fd10c2fcfb033bd1dc7e1bf238fe5cfd83b1d0cfc9d28e"),
    ]),
    "gigaam-v4-e2e-rnnt-int8": (*_V4, [
        _V4_CONFIG,
        ("v4_rnnt_e2e_vocab.txt", 9982, "4af4f59269ff664ea6a55838b12fa0cb5e07bd5e019202b4d38b3fbc9275e923"),
        ("v4_rnnt_e2e_joint.int8.onnx", 704031, "b8a9206d22d64530a1ec8171f5a346da40da12f7af5d3a02d49c6fd0e4b19d03"),
        ("v4_rnnt_e2e_decoder.int8.onnx", 2156695, "8a2c5bda3f593e74edca88a63fc1fc29925a78f37ca31ec4a1183ba6449d6612"),
        ("v4_rnnt_encoder.int8.onnx", 249687548, "2709bd3955d33d3f966e2ede092f957bf629010f48fbc120e3773343d8c7f922"),
    ]),
    "gigaam-v4-e2e-ctc-int8": (*_V4, [
        _V4_CONFIG,
        ("v4_ctc_e2e_vocab.txt", 843, "c6a37fab667d53c37e66835c90083808daa116c3993c5e93ce518b5a3896de6e"),
        ("v4_ctc.int8.onnx", 250327515, "5e186aac1fdd2e3a0e6e94a7f80d3ba827b1c28f3a4a68d7aad96f0cf6a1fef9"),
    ]),
    "gigaam-multilingual-ctc-int8": (*_ML, [
        ("config.json", 186, "dc078b91afa01d76669a0827c570e8865bd676bd357d97e8b8f4050592f06951"),
        ("multilingual_vocab.txt", 393, "4d130287892e1099fedfb3f93c4b4cf8a263151158801680b28977d1be4133f4"),
        ("multilingual_ctc.int8.onnx", 224762204, "e08e27ae5669b39f0c378fae101bbbb9a80505f74f9b66719c309bf5b894a480"),
    ]),
}
INT8 = "-int8"  # окончание имени сжатых моделей; для onnx-asr это та же модель с quantization="int8"

READY, PARTIAL, MISSING = "ready", "partial", "missing"


class DownloadStopped(Exception):
    """Скачивание остановлено пользователем; скачанная часть остаётся на диске."""


class DownloadError(Exception):
    """Скачать не вышло. kind: network | disk | file (для перевода), detail — подробности для лога."""

    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind


def managed_name(name: str, quantization: str | None = None) -> str | None:
    """Имя из FILES для параметров model и quantization или None: чужая модель, её файлами ведает onnx-asr."""
    if quantization == "int8" and not name.endswith(INT8):
        name += INT8
    elif quantization not in (None, "", "int8"):
        return None
    return name if name in FILES else None


def onnx_asr_args(name: str) -> tuple[str, str | None]:
    """Имя из FILES → (имя модели onnx-asr, quantization)."""
    return (name.removesuffix(INT8), "int8") if name.endswith(INT8) else (name, None)


# ======================================================================== где лежат модели
def models_dir() -> str:
    override = os.environ.get("VOICE_DROP_MODELS")
    if override:
        return override
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "voice-drop", "models")


def model_dir(name: str) -> str:
    return os.path.join(models_dir(), name)


def hf_cache_dir() -> str:
    if os.environ.get("HF_HUB_CACHE"):
        return os.environ["HF_HUB_CACHE"]
    home = os.environ.get("HF_HOME") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "huggingface")
    return os.path.join(home, "hub")


def _hf_snapshots(name: str) -> list[str]:
    root = os.path.join(hf_cache_dir(), "models--" + FILES[name][0].replace("/", "--"), "snapshots")
    try:
        return [os.path.join(root, d) for d in sorted(os.listdir(root))]
    except OSError:
        return []


def _size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def total_size(name: str) -> int:
    return sum(size for _, size, _ in FILES[name][2])


def local_path(name: str) -> str | None:
    """Каталог с полной моделью (свой или в кэше Hugging Face) или None."""
    if name not in FILES:
        return None
    files = FILES[name][2]
    own = model_dir(name)
    if all(_size(os.path.join(own, f)) == size for f, size, _ in files):
        return own
    # в кэше Hugging Face файл появляется под своим именем, только когда скачан целиком;
    # размер может быть другим: там могла остаться более ранняя ревизия
    for snap in _hf_snapshots(name):
        if all(_size(os.path.join(snap, f)) > 0 for f, _, _ in files):
            return snap
    return None


def downloaded_bytes(name: str) -> int:
    """Сколько уже скачано в свой каталог, вместе с недокачанными файлами."""
    done = 0
    for f, size, _ in FILES[name][2]:
        path = os.path.join(model_dir(name), f)
        done += size if _size(path) == size else min(size, max(0, _size(path + ".part")))
    return done


def status(name: str) -> tuple[str, int, int]:
    """(READY | PARTIAL | MISSING, скачано байт, всего байт)."""
    total = total_size(name)
    if local_path(name):
        return READY, total, total
    done = downloaded_bytes(name)
    return (PARTIAL if done else MISSING), done, total


# ======================================================================== скачивание
def _open(url: str, offset: int, timeout: float):
    headers = {"User-Agent": "voice-drop"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)  # noqa: S310


def _sha256(path: str, stop: threading.Event) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(4 << 20):
            if stop.is_set():
                raise DownloadStopped
            h.update(chunk)
    return h.hexdigest()


def _fetch_file(url: str, path: str, size: int, sha256: str, on_bytes, stop: threading.Event, opener, pause) -> None:
    part = path + ".part"
    if _size(part) > size:
        os.remove(part)
    failures = 0
    rechecked = False
    while True:
        offset = max(0, _size(part))
        while offset < size:
            if stop.is_set():
                raise DownloadStopped
            start = offset
            error = "соединение закрыто раньше времени"
            try:
                with opener(url, offset, 30.0) as r:
                    if offset and r.status != 206:  # сервер не умеет продолжать: начинаем файл заново
                        offset = start = 0
                    with open(part, "ab" if offset else "wb") as f:
                        while offset < size and (chunk := r.read(min(CHUNK, size - offset))):
                            f.write(chunk)
                            offset += len(chunk)
                            on_bytes(offset)
                            if stop.is_set():
                                raise DownloadStopped
            except urllib.error.HTTPError as e:
                error = str(e)
                if e.code in (401, 403, 404, 410):
                    raise DownloadError("network", f"{url}: {e}") from e
            except (urllib.error.URLError, TimeoutError, ConnectionError, EOFError) as e:
                error = str(e)
            except OSError as e:
                if e.errno in (28, 122):  # ENOSPC, EDQUOT
                    raise DownloadError("disk", str(e)) from e
                if isinstance(e, PermissionError) or e.filename:
                    raise DownloadError("file", str(e)) from e
                error = str(e)  # прочие сетевые ошибки (ssl.SSLError и т. п.)
            except Exception as e:  # noqa: BLE001 — http.client.IncompleteRead и подобные
                if isinstance(e, DownloadStopped):
                    raise
                error = repr(e)
            if offset >= size:
                break
            failures = 1 if offset > start else failures + 1
            log.info("Скачивание %s прервалось на %d из %d байт: %s", os.path.basename(path), offset, size, error)
            if failures >= RETRIES:
                raise DownloadError("network", error)
            pause(min(30.0, 2.0 ** failures))
        if _sha256(part, stop) == sha256:
            os.replace(part, path)
            return
        os.remove(part)  # повреждён: один раз скачиваем заново, потом сдаёмся
        on_bytes(0)
        if rechecked:
            raise DownloadError("file", f"{os.path.basename(path)}: SHA256 не совпал")
        log.warning("%s повреждён (SHA256 не совпал), скачиваю заново", os.path.basename(path))
        rechecked = True


def download(name: str, on_progress=None, stop: threading.Event | None = None, opener=_open) -> str:
    """Скачивает модель (или докачивает) и возвращает её каталог.

    on_progress(скачано, всего) вызывается из этого же потока. stop — остановить, сохранив скачанное.
    """
    ready = local_path(name)
    if ready:
        return ready
    repo, revision, files = FILES[name]
    stop = stop or threading.Event()
    total = total_size(name)
    dest = model_dir(name)
    try:
        os.makedirs(dest, exist_ok=True)
        free = shutil.disk_usage(dest).free
    except OSError as e:
        raise DownloadError("file", str(e)) from e
    need = total - downloaded_bytes(name) + SPARE_BYTES
    if free < need:
        raise DownloadError("disk", f"нужно {need >> 20} МБ, свободно {free >> 20} МБ ({dest})")
    done = 0
    for f, size, sha in files:
        path = os.path.join(dest, f)
        if _size(path) != size:
            def on_bytes(n, base=done):
                if on_progress:
                    on_progress(base + n, total)
            _fetch_file(f"{HUB}/{repo}/resolve/{revision}/{f}", path, size, sha, on_bytes, stop, opener, stop.wait)
        done += size
    if on_progress:
        on_progress(total, total)
    return dest


# ======================================================================== удаление
def delete(name: str) -> None:
    """Удаляет модель: свой каталог и её файлы в кэше Hugging Face.

    В кэше трогаем только файлы этой модели: в том же репозитории лежат и другие
    (общие с ними config.json и словарь остаются), а содержимое, на которое ссылается другая ревизия, не удаляем.
    """
    own = model_dir(name)
    for f, _, _ in FILES[name][2]:
        for path in (os.path.join(own, f), os.path.join(own, f + ".part")):
            if os.path.lexists(path):
                os.remove(path)
    if os.path.isdir(own) and not os.listdir(own):
        os.rmdir(own)

    repo = FILES[name][0]
    shared = {f for other, (r, _, files) in FILES.items() if other != name and r == repo for f, _, _ in files}
    snapshots = _hf_snapshots(name)
    blobs = set()
    for snap in snapshots:
        for f, _, _ in FILES[name][2]:
            path = os.path.join(snap, f)
            if f in shared or not os.path.lexists(path):
                continue
            if os.path.islink(path):  # без прав на симлинки (Windows) файл лежит прямо здесь
                blobs.add(os.path.realpath(path))
            os.remove(path)
    if not blobs:
        return
    used = {os.path.realpath(os.path.join(root, f)) for snap in snapshots
            for root, _, names in os.walk(snap) for f in names}
    root = os.path.realpath(os.path.join(hf_cache_dir(), "models--" + repo.replace("/", "--"), "blobs"))
    for blob in blobs - used:
        if os.path.dirname(blob) == root and os.path.exists(blob):
            os.remove(blob)


# ======================================================================== прогресс
class Speed:
    """Средняя скорость за последние секунды; первые байты (уже скачанное раньше) не считаются."""

    def __init__(self, window: float = 5.0, clock=time.monotonic):
        self.window = window
        self.clock = clock
        self.points: list[tuple[float, int]] = []

    def __call__(self, done: int) -> float:
        now = self.clock()
        self.points.append((now, done))
        while len(self.points) > 2 and now - self.points[1][0] > self.window:
            self.points.pop(0)
        t0, d0 = self.points[0]
        return max(0.0, (done - d0) / (now - t0)) if now > t0 else 0.0


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if argv[:1] == ["list"]:
        for name in FILES:
            state, done, total = status(name)
            print(f"{name:26} {state:8} {done >> 20:4} / {total >> 20} МБ  {local_path(name) or ''}")
        return 0
    if len(argv) == 2 and argv[0] == "fetch" and argv[1] in FILES:
        speed = Speed()
        shown = [0.0]

        def progress(done, total):
            v = speed(done)
            if time.monotonic() - shown[0] > 0.5 or done == total:
                shown[0] = time.monotonic()
                print(f"\r  {done >> 20} из {total >> 20} МБ ({done * 100 // total}%), {v / 2**20:.1f} МБ/с   ",
                      end="", flush=True)
        try:
            print(f"\n  {download(argv[1], progress)}")
        except KeyboardInterrupt:
            print("\n  Остановлено, скачанное сохранено: повторный запуск продолжит.")
            return 130
        except DownloadError as e:
            print(f"\n  Не скачалось: {e}. Скачанное сохранено: повторный запуск продолжит.", file=sys.stderr)
            return 1
        return 0
    print("voice_drop_models.py list | fetch <модель>\nМодели: " + ", ".join(FILES), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
