"""
Общая часть Voice Drop для Linux и Windows: нарезка записи на фразы по паузам,
распознавание моделью GigaAM (onnx-asr), сессия диктовки, файл настроек (config.yaml)
и режим проверки на WAV-файле.

Лежит рядом с voice_drop.py / voice_drop_win.py (в пакете и в установке),
в исходниках — в каталоге core/.
"""
from __future__ import annotations

import logging
import os
import re
import shlex
import sys
import threading
import time

import numpy as np

import voice_drop_models as models
from voice_drop_i18n import get_lang, tr

log = logging.getLogger("voice-drop")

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
    """Возвращает индекс сэмпла, по которому стоит отрезать готовую фразу, или None.

    Отрезок всегда не длиннее MAX_SEG_S, даже если накопилось больше (ASR не успевал
    или это хвост после отпускания клавиши): остальное режется следующими вызовами.
    """
    n = max(1, int(sr * FRAME_S))
    db = frame_db(pending, sr)
    fn = len(db)
    min_f = int(MIN_SEG_S / FRAME_S)
    max_f = int(MAX_SEG_S / FRAME_S)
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
            mid = (start + k) // 2  # середина паузы; берём самую позднюю подходящую
            if k - start >= need and mid <= max_f:
                best = mid
        else:
            k += 1
        if k > max_f + need:
            break  # дальше паузы уже не подойдут по длине отрезка
    if best is not None:
        return best * n

    if fn >= max_f:
        lo = max(min_f, max_f - int(5.0 / FRAME_S))  # самый тихий кадр в последних 5 с допустимого окна
        return int(lo + int(np.argmin(db[lo:max_f]))) * n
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

        # свои модели (см. voice_drop_models) грузим из каталога, без обращений к сети;
        # заданную вручную другую модель onnx-asr скачивает сам
        path = None
        if name := models.managed_name(model_name, quantization):
            path = models.download(name)
            model_name, quantization = models.onnx_asr_args(name)
        log.info("Загружаю модель %s%s…", model_name, f" ({quantization})" if quantization else "")
        t = time.time()
        self.model = onnx_asr.load_model(model_name, path, quantization=quantization)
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


def download_error_text(e: models.DownloadError) -> str:
    return {"network": tr("нет связи с huggingface.co"), "disk": tr("не хватает места на диске"),
            "file": tr("файл не записался или повреждён")}[e.kind]


def prepare_model(name: str, quantization: str | None, report, notify, sleep=time.sleep) -> None:
    """Скачивает модель, если её нет (первый запуск, новая модель в настройках), или докачивает.

    report(текст) — строка состояния в меню капли, notify(ключ перевода, **подстановки) — уведомление.
    Нет сети — ждём и продолжаем с того же места; другие ошибки — RuntimeError с понятным текстом.
    """
    name = models.managed_name(name, quantization)
    if name is None or models.local_path(name):
        return
    total = models.total_size(name) >> 20
    log.info("Модели %s нет на диске, скачиваю (%d МБ)", name, total)
    notify("Скачиваю модель распознавания ({total} МБ). Ход показывает капля в трее.", total=total)
    speed = models.Speed()
    shown = [0.0]

    def on_progress(done, size):
        v = speed(done) / 2**20
        if time.monotonic() - shown[0] < 1.0:
            return
        shown[0] = time.monotonic()
        report(tr("Скачиваю модель: {done} из {total} МБ ({pct}%), {speed} МБ/с", done=done >> 20,
                  total=size >> 20, pct=done * 100 // size, speed=f"{v:.1f}"))

    delay = 30.0
    warned = False
    while True:
        try:
            models.download(name, on_progress)
            log.info("Модель %s скачана", name)
            report(tr("Загрузка модели…"))
            return
        except models.DownloadError as e:
            text = download_error_text(e)
            log.warning("Модель не скачалась: %s (%s)", text, e)
            if e.kind != "network":
                raise RuntimeError(tr("Модель не скачалась: {why}", why=text)) from e
            report(tr("Модель не скачалась: {why}. Жду связи", why=text))
            if not warned:
                notify("Модель не скачалась: нет связи с huggingface.co. Продолжу, когда она появится.")
                warned = True
            sleep(delay)
            delay = min(300.0, delay * 2)


# ======================================================================== сессия диктовки
_PUNCT_RE = re.compile(
    r"(?P<keep>(?<=\d)[.,:–-](?=\d)"           # 3,5  10:30  5–10
    r"|(?<=[^\W_])[-'’](?=[^\W_])"             # что-то
    r"|(?<=[a-z0-9])\.(?=[a-z0-9])"            # example.com
    r"|(?<!\S)[-−](?=\d))"                     # -5
    r"|[.,;:!?…\"'«»„“”‘’()\[\]{}—–‒-]")


def as_plain(text: str) -> str:
    """Весь текст маленькими буквами и без знаков пунктуации. Остаются дефисы внутри слов,
    знаки внутри чисел и точки в латинских адресах: без них меняется смысл."""
    text = _PUNCT_RE.sub(lambda m: m["keep"] or " ", text.lower())
    return " ".join(text.split())


class Session:
    """Одно нажатие клавиши: накопление звука, нарезка на фразы и распознавание на лету.
    plain=True (запись начата с Shift): итоговый текст маленькими буквами, без пунктуации."""

    def __init__(self, recognize: Recognizer, sr: int, plain: bool = False):
        self.recognize = recognize
        self.plain = plain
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
        text = " ".join(self.texts).strip()
        return as_plain(text) if self.plain else text


# ======================================================================== зависания звука
class AudioHang(RuntimeError):
    """Звуковая подсистема не ответила за отведённое время."""


def run_with_timeout(fn, timeout: float, what: str,
                     help_text: str = "Звук не отвечает: {what} не завершилось за {timeout:.0f} с."):
    """Выполняет fn() в отдельном потоке. Если зависло, бросает AudioHang с текстом help_text
    (в нём можно использовать {what} и {timeout}); зависший поток остаётся висеть (daemon)."""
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
        raise AudioHang(help_text.format(what=what, timeout=timeout))
    if "error" in box:
        raise box["error"]
    return box.get("value")


def load_sounddevice(timeout: float, help_text: str | None = None):
    """import sounddevice (инициализация PortAudio) с защитой от зависания звука."""
    def imp():
        import sounddevice

        return sounddevice

    kw = {"help_text": help_text} if help_text else {}
    return run_with_timeout(imp, timeout, "import sounddevice (инициализация PortAudio)", **kw)


# ======================================================================== файл настроек (YAML)
CONFIG_NAME = "config.yaml"

# ключ в config.yaml → (dest параметра командной строки, инвертировать ли галочку)
CONFIG_KEYS: dict[str, tuple[str, bool]] = {
    "lang": ("lang", False),
    "key": ("key", False),
    "model": ("model", False),
    "quantization": ("quantization", False),
    "device": ("device", False),
    "source": ("source", False),
    "method": ("method", False),
    "paste": ("paste", False),
    "beep": ("beep", False),
    "led": ("no_led", True),
    "trailing_space": ("trailing_space", False),
    "restore_clipboard": ("no_restore_clipboard", True),
    "keep_mic_open": ("keep_mic_open", False),
    "update_check": ("update_check", False),
    "autostart": ("autostart", False),
    "tray": ("no_tray", True),
    "audio_timeout": ("audio_timeout", False),
}

CONFIG_HEADER = """\
# Настройки Voice Drop. Обычно их меняют в окне «Настройки…» (меню капли в трее),
# но файл можно править и вручную: после правки перезапустите программу.
# Здесь записано только то, что отличается от значений по умолчанию.
#
# Ключи (в скобках — значение по умолчанию):
{keys}
"""


def _yaml_loader():
    """SafeLoader, у которого логические значения — только true / false (как в YAML 1.2).
    Иначе YAML 1.1 читает no, off, on, yes как false / true: «key: off» превратился бы в false."""
    import re

    import yaml

    class Loader(yaml.SafeLoader):
        pass

    bool_tag = "tag:yaml.org,2002:bool"
    Loader.yaml_implicit_resolvers = {
        ch: [r for r in resolvers if r[0] != bool_tag]
        for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    Loader.add_implicit_resolver(bool_tag, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))
    return Loader


def load_config(path: str) -> tuple[dict, list[str]]:
    """Читает config.yaml: (настройки, предупреждения). Нет файла — пустые настройки."""
    import yaml

    try:
        with open(path, encoding="utf-8-sig") as f:
            data = yaml.load(f, Loader=_yaml_loader())  # noqa: S506 — загрузчик на основе SafeLoader
    except FileNotFoundError:
        return {}, []
    except (OSError, yaml.YAMLError) as e:
        return {}, [f"{path}: файл настроек не прочитан, работаю с настройками по умолчанию ({e})"]
    if data is None:
        return {}, []
    if not isinstance(data, dict):
        return {}, [f"{path}: ожидался словарь «ключ: значение», файл пропущен"]
    warnings = [f"{path}: неизвестный ключ «{k}», пропущен" for k in data if k not in CONFIG_KEYS]
    return {k: v for k, v in data.items() if k in CONFIG_KEYS}, warnings


def config_defaults(cfg: dict, parser) -> tuple[dict, list[str]]:
    """Настройки из файла → значения по умолчанию для argparse ({dest: значение}, предупреждения).

    Параметры командной строки по-прежнему важнее файла. Значения проверяются так же, как
    в командной строке (варианты, тип); неподходящие пропускаются с предупреждением.
    """
    import argparse

    actions: dict[str, list] = {}
    for act in parser._actions:
        actions.setdefault(act.dest, []).append(act)
    out: dict = {}
    warnings: list[str] = []
    for key, value in cfg.items():
        dest, invert = CONFIG_KEYS[key]
        acts = actions.get(dest)
        if not acts:
            continue  # ключ другой ОС (например, led на Windows)
        act = acts[0]
        if isinstance(act, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
            if not isinstance(value, bool):
                warnings.append(f"{key}: нужно true или false, а не «{value}»")
                continue
            out[dest] = (not value) if invert else value
            continue
        if value is None:
            out[dest] = None
            continue
        if act.type is not None:
            try:
                value = act.type(value)
            except (TypeError, ValueError):
                warnings.append(f"{key}: неподходящее значение «{value}»")
                continue
        elif not isinstance(value, str):
            value = str(value)
        if act.choices is not None and value not in act.choices:
            warnings.append(f"{key}: «{value}» нет среди вариантов ({', '.join(map(str, act.choices))})")
            continue
        out[dest] = value
    return out, warnings


def config_from_args(args, defaults) -> dict:
    """Настройки, отличающиеся от значений по умолчанию, в виде ключей config.yaml."""
    cfg = {}
    for key, (dest, invert) in CONFIG_KEYS.items():
        if not hasattr(args, dest):
            continue
        v, d = getattr(args, dest), getattr(defaults, dest)
        if v != d:
            cfg[key] = (not v) if invert else v
    return cfg


def save_config(path: str, cfg: dict, parser=None) -> None:
    """Записывает config.yaml (атомарно): шапка-подсказка со всеми ключами, затем заданные значения."""
    import yaml

    lines = []
    if parser is not None:
        defaults = parser.parse_args([])
        for key, (dest, invert) in CONFIG_KEYS.items():
            if hasattr(defaults, dest):
                d = getattr(defaults, dest)
                d = (not d) if invert else d
                shown = yaml.safe_dump(d, default_flow_style=True).strip().removesuffix("...").strip()
                lines.append(f"#   {key} ({shown})")
    text = CONFIG_HEADER.format(keys="\n".join(lines) or "#   см. README")
    ordered = {k: cfg[k] for k in CONFIG_KEYS if k in cfg}
    if ordered:
        text += "\n" + yaml.safe_dump(ordered, allow_unicode=True, default_flow_style=False, sort_keys=False)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def update_config(path: str, changes: dict, parser) -> dict:
    """Меняет ключи в config.yaml: значение None или равное значению по умолчанию убирает ключ.
    Остальные ключи (в том числе вписанные вручную) сохраняются. Возвращает новые настройки."""
    cfg, _ = load_config(path)
    defaults = parser.parse_args([])
    for key, value in changes.items():
        dest, invert = CONFIG_KEYS[key]
        d = getattr(defaults, dest, None)
        d = (not d) if invert and isinstance(d, bool) else d
        if value is None or value == d:
            cfg.pop(key, None)
        else:
            cfg[key] = value
    save_config(path, cfg, parser)
    return cfg


def _split_line(line: str, posix: bool) -> list[str]:
    if posix:
        return shlex.split(line, comments=True)
    out: list[str] = []
    for t in shlex.split(line, posix=False):
        if t.startswith("#"):
            break  # комментарий до конца строки
        if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
            t = t[1:-1]
        out.append(t)
    return out


def read_args_file(path: str, posix: bool = True) -> list[str]:
    """Параметры из старого файла args / args.txt (до версии 1.5): по одному или несколько на строке,
    #-комментарии. posix=False (Windows): обратные слэши путей не трогаем, кавычки вокруг значения снимаем."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = f.readlines()
    except OSError:
        return []
    out: list[str] = []
    for i, line in enumerate(lines, 1):
        try:
            out += _split_line(line, posix)
        except ValueError as e:
            print(f"{path}:{i}: строка пропущена ({e})", file=sys.stderr)
    return out


def migrate_args_file(old_path: str, new_path: str, parser, posix: bool = True) -> str | None:
    """Переносит старый файл параметров в config.yaml (один раз, если config.yaml ещё нет).
    Старый файл переименовывается в *.old. Возвращает сообщение для лога или None."""
    if os.path.exists(new_path) or not os.path.exists(old_path):
        return None
    tokens = read_args_file(old_path, posix)
    try:
        args, unknown = parser.parse_known_args(tokens)  # устаревшие опции не должны стоить всех настроек
    except SystemExit:
        return f"{old_path}: не удалось разобрать старые параметры, перенос пропущен"
    cfg = config_from_args(args, parser.parse_args([]))
    save_config(new_path, cfg, parser)
    os.replace(old_path, old_path + ".old")
    msg = f"Настройки перенесены из {old_path} в {new_path}"
    if unknown:
        msg += f" (пропущены неизвестные параметры: {' '.join(unknown)})"
    return msg


# ======================================================================== выбор микрофона
DEFAULT_INPUT_LABEL = "Системный по умолчанию"


def device_arg(dev):
    """Значение --device для sounddevice: номер устройства — число, иначе строка (подстрока имени)."""
    if isinstance(dev, str) and dev.strip().isdigit():
        return int(dev)
    return dev


def portaudio_inputs(sd) -> list[dict]:
    """Микрофоны PortAudio хост-API по умолчанию: [{"kind": "device", "value": "Имя, Host API", "label": "Имя"}].

    Берём один хост-API (тот, где системный микрофон по умолчанию), иначе в Windows каждое устройство
    повторилось бы в MME, DirectSound, WASAPI и WDM-KS. Значение «Имя, Host API» sounddevice
    однозначно находит по подстрокам и после переподключения устройства (номера при этом меняются).
    """
    try:
        devs = sd.query_devices()
        apis = sd.query_hostapis()
        default_in = sd.default.device[0]
        if default_in is None or int(default_in) < 0:
            api = int(sd.default.hostapi)
        else:
            api = devs[int(default_in)]["hostapi"]
    except Exception as e:  # noqa: BLE001
        log.debug("Список микрофонов PortAudio: %s", e)
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for d in devs:
        name = d["name"]
        if d["max_input_channels"] <= 0 or d["hostapi"] != api or name in seen:
            continue
        seen.add(name)
        out.append({"kind": "device", "value": f"{name}, {apis[api]['name']}", "label": name})
    return out


def refresh_portaudio(sd) -> None:
    """Перечитать список устройств (новый USB-микрофон). Только когда ни один поток не открыт."""
    sd._terminate()
    sd._initialize()


# ======================================================================== окно настроек
MODELS = [
    ("gigaam-v3-e2e-rnnt", "GigaAM v3 с пунктуацией, точнее (по умолчанию)"),
    ("gigaam-v3-e2e-rnnt-int8", "GigaAM v3 с пунктуацией, точнее, int8"),
    ("gigaam-v3-e2e-ctc", "GigaAM v3 с пунктуацией, быстрее"),
    ("gigaam-v3-e2e-ctc-int8", "GigaAM v3 с пунктуацией, быстрее, int8"),
    ("gigaam-v4-e2e-rnnt", "GigaAM v4 RNNT, рус. и англ. (пунктуация слабее, чем у v3)"),
    ("gigaam-v4-e2e-rnnt-int8", "GigaAM v4 RNNT, рус. и англ., int8"),
    ("gigaam-v4-e2e-ctc", "GigaAM v4 CTC, рус. и англ. (пунктуация лучше, чем у v4 RNNT)"),
    ("gigaam-v4-e2e-ctc-int8", "GigaAM v4 CTC, рус. и англ., int8"),
    ("gigaam-multilingual-ctc", "Многоязычная: рус., англ., каз., кирг., узб. (без пунктуации)"),
    ("gigaam-multilingual-ctc-int8", "Многоязычная, int8 (без пунктуации)"),
]
MODEL_HINT = "Если выбрать модель, которая ещё не скачана, она скачается после сохранения"
SETTINGS_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice_drop_settings.py")


def mic_field(items: list[dict], kind: str | None, value: str | None) -> dict:
    """Поле «Микрофон»: значение — «device:<--device>» или «source:<--source>», пустое — системный."""
    return {"id": "mic", "type": "choice", "label": tr("Микрофон"), "mic": True,
            "options": [["", tr(DEFAULT_INPUT_LABEL)]] + [[f"{d['kind']}:{d['value']}", d["label"]] for d in items],
            "value": f"{kind}:{value}" if kind and value else ""}


def choice_field(fid: str, label: str, key: str, options, value, default, restart=False, hint=None) -> dict:
    """Выпадающий список для ключа key в config.yaml; подписи (label, hint, названия вариантов)
    переводятся на язык интерфейса."""
    options = [[o[0], tr(o[1])] for o in options]
    if value not in [o[0] for o in options]:
        options.append([value, str(value)])  # значение задано вручную в файле настроек
    return {"id": fid, "type": "choice", "label": tr(label), "key": key, "default": default,
            "options": options, "value": value, "restart": restart, "hint": tr(hint) if hint else None}


def models_field(value: str, quantization: str | None, default: str) -> dict:
    """Вкладка «Модели»: выбор модели, состояние каждой, скачать / докачать / удалить.
    loaded — модель, с которой программа работает сейчас: удалять её нельзя."""
    name = models.managed_name(value, quantization)
    f = choice_field("model", "Модель распознавания", "model", MODELS, name or value, default, restart=True,
                     hint=MODEL_HINT)
    return {**f, "type": "models", "loaded": name}


def flag_field(fid: str, label: str, key: str, value: bool, restart=False) -> dict:
    """Галочка для ключа key в config.yaml (true / false)."""
    return {"id": fid, "type": "bool", "label": tr(label), "key": key, "value": bool(value), "restart": restart}


def settings_to_config(fields: list[dict], values: dict) -> tuple[dict, set]:
    """Значения формы → (изменения для config.yaml {ключ: значение или None}, id изменённых полей).
    None — убрать ключ (вернуть значение по умолчанию). Неизменённые поля в файл не пишутся."""
    changes: dict = {}
    changed: set = set()
    for f in fields:
        v = values.get(f["id"], f["value"])
        if v == f["value"]:
            continue
        changed.add(f["id"])
        if f.get("mic"):
            kind, _, val = str(v).partition(":")
            changes["device"] = val if kind == "device" and val else None
            changes["source"] = val if kind == "source" and val else None
        else:
            changes[f["key"]] = v
            if f["type"] == "models":  # сжатие входит в имя модели; отдельный ключ относился к прежней
                changes["quantization"] = None
    return changes, changed


def run_settings_form(form: dict, python: str | None = None) -> dict | None:
    """Показывает окно настроек отдельным процессом и ждёт его закрытия.
    Возвращает {id: значение} или None (отмена). Бросает RuntimeError, если окно не открылось
    (например, нет tkinter)."""
    import json
    import subprocess

    form = {"lang": get_lang(), "parent_pid": os.getpid(), **form}
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}  # CREATE_NO_WINDOW
    r = subprocess.run([python or sys.executable, SETTINGS_SCRIPT], input=json.dumps(form, ensure_ascii=False),
                       capture_output=True, text=True, encoding="utf-8", env=env, **kw)
    if r.returncode == 0:
        return json.loads(r.stdout)["values"]
    if (r.returncode == 1 and not r.stderr.strip()) or r.returncode < 0:
        return None  # «Отмена», закрытие окна или процесс окна завершён сигналом — считаем отменой
    raise RuntimeError((r.stderr.strip().splitlines() or [f"код {r.returncode}"])[-1])


# ======================================================================== обновления
UPDATE_REPO = "Aleksandr-Igevskii/voice-drop"
RELEASES_PAGE = f"https://github.com/{UPDATE_REPO}/releases/latest"
SITE_URL = "https://aleksandr-igevskii.github.io/voice-drop/"  # лендинг на GitHub Pages


# ======================================================================== автозапуск (Linux)
XDG_AUTOSTART_SYSTEM = "/etc/xdg/autostart/voice-drop.desktop"  # ставит deb-пакет для всех пользователей
XDG_AUTOSTART_OFF = """\
# Voice Drop: автозапуск выключен в настройках программы («Запускать при входе в систему»).
# Этот файл перекрывает общий /etc/xdg/autostart/voice-drop.desktop. Включите настройку, и он удалится.
[Desktop Entry]
Type=Application
Name=Voice Drop
Exec=voice-drop
Hidden=true
"""


def _desktop_hidden(path: str) -> bool:
    """Файл автозапуска выключает программу (Hidden=true или X-GNOME-Autostart-enabled=false)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [ln.strip().replace(" ", "").lower() for ln in f]
    except OSError:
        return False
    return "hidden=true" in lines or "x-gnome-autostart-enabled=false" in lines


def set_xdg_autostart(enabled: bool, user_dir: str, system_file: str = XDG_AUTOSTART_SYSTEM) -> str | None:
    """Включить или выключить автозапуск при входе для текущего пользователя (спецификация XDG Autostart).

    Общий файл из пакета не трогаем: выключение — это файл с Hidden=true в ~/.config/autostart,
    включение — удаление такого файла. Свой (не выключающий) файл пользователя не трогаем.
    Возвращает, что сделано (для лога), или None, если менять ничего не пришлось.
    """
    if not os.path.exists(system_file):
        return None  # пакет не установлен (запуск из исходников): автозапуска и так нет
    path = os.path.join(user_dir, os.path.basename(system_file))
    hidden = _desktop_hidden(path)
    if enabled:
        if not hidden:
            return None
        os.remove(path)
        return f"автозапуск включён (удалён {path})"
    if hidden:
        return None
    os.makedirs(user_dir, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(XDG_AUTOSTART_OFF)
    os.replace(tmp, path)
    return f"автозапуск выключен ({path})"
LATEST_API = f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"
UPDATE_INTERVAL_S = 24 * 3600
UPDATE_FIRST_DELAY_S = 90


def app_version() -> str:
    """Версия из файла VERSION: в пакете и в установке лежит рядом, в исходниках — в корне проекта."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in (os.path.join(here, "VERSION"), os.path.join(os.path.dirname(here), "VERSION")):
        try:
            with open(path, encoding="utf-8") as f:
                return f.read().strip() or "dev"
        except OSError:
            pass
    return "dev"


def parse_version(v: str | None) -> tuple[int, ...] | None:
    """«v1.2.10» → (1, 2, 10); всё, что не похоже на версию, → None."""
    v = (v or "").strip().lstrip("vV")
    parts = v.split(".")
    if not v or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def _http_get(url: str, accept: str, timeout: float = 20.0) -> bytes:
    import urllib.request

    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": f"voice-drop/{app_version()}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (только https-адреса GitHub)
        return r.read()


def check_latest(current: str, asset_pattern: str, fetch=None) -> dict | None:
    """Последний релиз на GitHub, если он новее current и в нём есть файл под asset_pattern (regex).

    Возвращает {"version", "name", "url", "sha256", "page"}; sha256 может быть None, если GitHub
    не сообщил хеш файла (тогда устанавливать автоматически нельзя, только открыть страницу релиза).
    """
    import json
    import re

    cur = parse_version(current)
    if cur is None:
        raise ValueError(f"версия программы неизвестна ({current})")
    fetch = fetch or (lambda url: _http_get(url, "application/vnd.github+json"))
    rel = json.loads(fetch(LATEST_API))
    if rel.get("draft") or rel.get("prerelease"):
        return None
    new = parse_version(rel.get("tag_name"))
    if new is None or new <= cur:
        return None
    for a in rel.get("assets") or []:
        if re.fullmatch(asset_pattern, a.get("name") or ""):
            digest = a.get("digest") or ""
            sha = digest.split(":", 1)[1].lower() if digest.startswith("sha256:") else None
            return {"version": ".".join(map(str, new)), "name": a["name"], "url": a["browser_download_url"],
                    "sha256": sha, "page": rel.get("html_url") or RELEASES_PAGE,
                    "notes": (rel.get("body") or "").strip()}
    return None


def download_verified(info: dict, dest_dir: str, fetch=None) -> str:
    """Скачивает файл обновления и сверяет SHA256. Возвращает путь; при несовпадении бросает ValueError."""
    import hashlib

    if not info.get("sha256"):
        raise ValueError("GitHub не сообщил SHA256 файла обновления")
    if not str(info["url"]).startswith("https://"):
        raise ValueError(f"небезопасный адрес обновления: {info['url']}")
    fetch = fetch or (lambda url: _http_get(url, "application/octet-stream", timeout=300))
    data = fetch(info["url"])
    got = hashlib.sha256(data).hexdigest()
    if got != info["sha256"]:
        raise ValueError(f"SHA256 скачанного файла не совпал (ожидался {info['sha256']}, получен {got})")
    os.makedirs(dest_dir, exist_ok=True)
    path = os.path.join(dest_dir, os.path.basename(info["name"]))
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return path


# Заголовок, после которого в описании релиза идёт английский текст (см. tools/release_notes.py).
# Обычный заголовок, а не служебная метка: версии до 1.5.1 не делят текст и покажут его как раздел «English».
NOTES_EN_MARKER = "## English"


def notes_for_lang(md: str, lang: str | None = None) -> str:
    """Часть описания релиза на языке интерфейса: русский текст до строки NOTES_EN_MARKER
    или английский после неё. Без такой строки (старые релизы) — весь текст."""
    import re

    parts = re.split(rf"(?m)^{re.escape(NOTES_EN_MARKER)}[ \t]*$", md or "", maxsplit=1)
    if len(parts) == 1:
        return (md or "").strip()
    ru = parts[0].rstrip().removesuffix("---").rstrip()
    en = parts[1].strip()
    return en if (lang or get_lang()) == "en" and en else ru


def notes_headings(md: str) -> list[str]:
    """Заголовки разделов описания релиза («Новое», «Исправлено»…), чтобы выделить их в окне."""
    import re

    return [m[1].strip() for m in re.finditer(r"^#{1,6}\s*(.+)$", md, flags=re.M)]


def notes_to_text(md: str) -> str:
    """Описание релиза (Markdown из CHANGELOG.md) → простой текст для окна «Что нового».

    Строки-продолжения (перенос внутри пункта или абзаца) склеиваются, чтобы текст
    переносился по ширине окна, а не там, где был перенос в исходнике."""
    import re

    out: list[str] = []
    joinable = False  # можно ли приклеить следующую строку к предыдущей
    for raw in md.replace("\r\n", "\n").splitlines():
        heading = re.match(r"^#{1,6}\s*", raw)
        bullet = re.match(r"^\s*[-*]\s+", raw)
        line = re.sub(r"^#{1,6}\s*", "", raw)
        line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        line = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m[1] or m[2], line)
        line = re.sub(r"`([^`]*)`", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)   # [текст](ссылка) → текст
        if not line.strip():
            out.append("")
            joinable = False
        elif joinable and not heading and not bullet:
            out[-1] += " " + line.strip()
        else:
            out.append(line.rstrip())
            joinable = not heading
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def confirm_update(info: dict) -> bool:
    """Окно «Что нового в версии X» с кнопками «Установить» / «Позже». Если окно не открылось
    (нет tkinter), считаем, что пользователь согласен: он сам выбрал «Установить обновление»."""
    v = info["version"]
    notes = notes_for_lang(info.get("notes") or "")
    form = {"title": tr("Обновление Voice Drop до версии {v}", v=v), "ok_label": tr("Установить"),
            "cancel_label": tr("Позже"),
            "fields": [{"id": "notes", "type": "text", "label": tr("Что нового в версии {v}", v=v),
                        "value": notes_to_text(notes) or tr("Описание версии не опубликовано."),
                        "bold_lines": notes_headings(notes)}]}
    try:
        return run_settings_form(form) is not None
    except Exception as e:  # noqa: BLE001
        log.warning("Окно «Что нового» не открылось (%s), продолжаю установку", e)
        return True


class UpdateChecker:
    """Фоновая проверка обновлений: через UPDATE_FIRST_DELAY_S после запуска, затем раз в сутки.

    enabled() опрашивается перед каждой проверкой, так что галочку в настройках можно менять на ходу.
    on_found(info) вызывается один раз на каждую новую версию.
    """

    def __init__(self, current: str, asset_pattern: str, enabled, on_found, fetch=None):
        self.current = current
        self.asset_pattern = asset_pattern
        self.enabled = enabled
        self.on_found = on_found
        self.fetch = fetch
        self.found: dict | None = None
        self._announced: str | None = None
        self._stop = threading.Event()

    def check(self, announce: bool = True) -> dict | None:
        """Проверяет новую версию. announce=False — ручная проверка: вызывающий сам предложит обновиться,
        поэтому on_found не вызывается (и фоновая проверка потом не напомнит об этой версии ещё раз)."""
        info = check_latest(self.current, self.asset_pattern, self.fetch)
        if info:
            self.found = info
            if info["version"] != self._announced:
                self._announced = info["version"]
                if announce:
                    self.on_found(info)
        return info

    def _loop(self, first_delay: float, interval: float) -> None:
        delay = first_delay
        while not self._stop.wait(delay):
            delay = interval
            if not self.enabled() or parse_version(self.current) is None:
                continue
            try:
                self.check()
            except Exception as e:  # noqa: BLE001 — нет сети и т.п.: попробуем в следующий раз
                log.info("Проверка обновлений не удалась: %s", e)
                delay = min(interval, 3600.0)

    def start(self, first_delay: float = UPDATE_FIRST_DELAY_S, interval: float = UPDATE_INTERVAL_S) -> None:
        threading.Thread(target=self._loop, args=(first_delay, interval), name="updates", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()


# ======================================================================== режим проверки на файле
def read_wav(path: str) -> tuple[np.ndarray, int]:
    """WAV 16 бит → моно float32 в [-1, 1] и частота."""
    import wave

    with wave.open(path) as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        raise SystemExit("Нужен WAV 16 бит")
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def run_test_file(args) -> None:
    """Прогоняет WAV через Session, имитируя поток с микрофона (ускоренно в args.speed раз)."""
    x, sr = read_wav(args.test_file)
    s = Session(Recognizer(args.model, args.quantization, dry=args.dry_asr), sr)
    step = int(sr * 0.05)
    t0 = time.time()
    for i in range(0, len(x), step):
        s.feed(x[i:i + step])
        time.sleep(0.05 / args.speed)
    t1 = time.time()
    text = s.finish()
    print(f"\nРезультат (после «отпускания» ждали {time.time() - t1:.2f} с, всего {time.time() - t0:.1f} с):\n{text}")
