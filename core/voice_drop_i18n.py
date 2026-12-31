"""
Язык интерфейса Voice Drop: русский (по умолчанию) и английский.

Исходные строки пишутся в коде по-русски и сразу служат ключами перевода:

    tr("Доступна версия {v}.", v="1.4.0")   # en → "Version 1.4.0 is available."

Строки, которых нет в словаре, возвращаются как есть (названия микрофонов, тексты ошибок).
Только стандартная библиотека: модуль импортируют и основная программа, и окно настроек,
и значок в трее на Linux (системный python3 без venv). Лог остаётся по-русски.
"""
from __future__ import annotations

LANGS = [("ru", "Русский"), ("en", "English")]
DEFAULT_LANG = "ru"
_lang = DEFAULT_LANG


def set_lang(lang: str | None) -> None:
    global _lang
    _lang = lang if lang in dict(LANGS) else DEFAULT_LANG


def get_lang() -> str:
    return _lang


def tr(text: str, **kw) -> str:
    """Перевод строки на текущий язык; kw подставляются через str.format."""
    if _lang == "en":
        text = EN.get(text, text)
    return text.format(**kw) if kw else text


EN: dict[str, str] = {
    # значок в трее и меню
    "Загрузка модели…": "Loading the model…",
    "Держите {key} и говорите": "Hold {key} and speak",
    "Запись": "Recording",
    "Распознавание": "Recognizing",
    "Ошибка (см. лог)": "Error (see the log)",
    "Звуковая подсистема не отвечает": "The sound system is not responding",
    "Звук не отвечает": "Sound is not responding",
    "Установить обновление": "Install update",
    "Установить обновление {v}": "Install update {v}",
    "Настройки…": "Settings…",
    "Проверить обновления": "Check for updates",
    "Сайт программы": "Website",
    "Открыть лог": "Open log",
    "Выход": "Quit",

    # скачивание модели при запуске
    "Скачиваю модель распознавания ({total} МБ). Ход показывает капля в трее.":
        "Downloading the recognition model ({total} MB). The tray drop shows the progress.",
    "Скачиваю модель: {done} из {total} МБ ({pct}%), {speed} МБ/с":
        "Downloading the model: {done} of {total} MB ({pct}%), {speed} MB/s",
    "Модель не скачалась: {why}": "The model did not download: {why}",
    "Модель не скачалась: {why}. Жду связи": "The model did not download: {why}. Waiting for a connection",
    "Модель не скачалась: нет связи с huggingface.co. Продолжу, когда она появится.":
        "The model did not download: cannot reach huggingface.co. It will continue once you are online.",
    "нет связи с huggingface.co": "cannot reach huggingface.co",
    "не хватает места на диске": "not enough disk space",
    "файл не записался или повреждён": "the file was not saved or is damaged",

    # уведомления
    "Подождите, пока загрузится модель.": "Please wait until the model has loaded.",
    "Настройки откроются, когда загрузится модель.": "Settings will open once the model has loaded.",
    "Ошибка микрофона: {e}": "Microphone error: {e}",
    "Звук не отвечает (PipeWire или драйвер). Подробности в логе.":
        "Sound is not responding (PipeWire or the driver). See the log for details.",
    "Звук не отвечает (драйвер или микрофон). Подробности в логе.":
        "Sound is not responding (the driver or the microphone). See the log for details.",
    "Звуковая подсистема не отвечает, Voice Drop не запущен. Подробности в логе.":
        "The sound system is not responding, Voice Drop did not start. See the log for details.",
    "Звук не отвечает, Voice Drop не запущен. Подробности в логе.":
        "Sound is not responding, Voice Drop did not start. See the log for details.",
    "Ошибка запуска: {e}": "Startup error: {e}",
    "Готов. Держите {key} и говорите.": "Ready. Hold {key} and speak.",
    "Не найдено ни одной клавиатуры с нужной клавишей. "
    "Пользователь в группе input? (после установки пакета нужно перелогиниться)":
        "No keyboard with the selected key was found. Is the user in the input group? "
        "(log out and back in after installing the package)",
    "Окно настроек не открылось, открываю файл настроек. Подробности в логе.":
        "The settings window did not open, opening the settings file instead. See the log for details.",
    "Настройки применены.": "Settings applied.",
    "Перезапускаю Voice Drop, чтобы применить настройки…": "Restarting Voice Drop to apply the settings…",
    "Доступна версия {v}. Установить: меню капли в трее → «Установить обновление».":
        "Version {v} is available. To install: tray drop menu → “Install update”.",
    "Доступна версия {v}. Установить: меню капли → «Установить обновление».":
        "Version {v} is available. To install: drop menu → “Install update”.",
    "У вас последняя версия ({v}).": "You have the latest version ({v}).",
    "Не удалось проверить обновления: {e}": "Could not check for updates: {e}",
    "Автоматическая установка недоступна, открываю страницу релиза.":
        "Automatic installation is unavailable, opening the release page.",
    "Скачиваю Voice Drop {v}…": "Downloading Voice Drop {v}…",
    "Устанавливаю обновление: система попросит пароль.":
        "Installing the update: the system will ask for your password.",
    "Установка отменена.": "Installation cancelled.",
    "Обновление не установилось, подробности в логе.": "The update was not installed, see the log for details.",
    "Обновление не удалось: {e}": "Update failed: {e}",

    # окно настроек
    "Voice Drop — настройки": "Voice Drop — settings",
    "Сохранить": "Save",
    "Отмена": "Cancel",
    "Файл настроек…": "Settings file…",
    "Версия {v}": "Version {v}",
    "* программа перезапустится, чтобы применить": "* the program will restart to apply",
    "{v} (не найден)": "{v} (not found)",
    "Язык интерфейса": "Interface language",
    "Микрофон": "Microphone",
    "Системный по умолчанию": "System default",
    "Клавиша записи": "Record key",
    "Shift + эта клавиша: текст маленькими буквами, без пунктуации":
        "Shift + this key: lowercase text, no punctuation",
    "Модель распознавания": "Recognition model",
    "Если выбрать модель, которая ещё не скачана, она скачается после сохранения":
        "If you choose a model that is not downloaded yet, it downloads after you save",
    "Основные": "General",
    "Модели": "Models",
    "Скачать": "Download",
    "Докачать": "Resume",
    "Остановить": "Stop",
    "Удалить": "Delete",
    "Остановить. Скачанное сохранится": "Stop. The downloaded part is kept",
    "Докачать: осталось {mb} МБ": "Resume: {mb} MB left",
    "Скачать, {mb} МБ": "Download, {mb} MB",
    "Удалить, освободится {mb} МБ": "Delete, frees {mb} MB",
    "Нельзя удалить: модель используется сейчас": "Cannot delete: the model is in use now",
    "Скачана, {total} МБ": "Downloaded, {total} MB",
    "Используется сейчас": "In use now",
    "Скачана не до конца: {done} из {total} МБ": "Partly downloaded: {done} of {total} MB",
    "Не скачана, {total} МБ": "Not downloaded, {total} MB",
    "Скачиваю: {done} из {total} МБ, {speed} МБ/с": "Downloading: {done} of {total} MB, {speed} MB/s",
    "Задана в файле настроек": "Set in the settings file",
    "Нет связи с huggingface.co. Скачанное сохранено, можно докачать позже":
        "Cannot reach huggingface.co. The downloaded part is kept, you can resume later",
    "Не хватает места на диске": "Not enough disk space",
    "Файл не записался или повреждён. Попробуйте ещё раз": "The file was not saved or is damaged. Please try again",
    "Удалить модель": "Delete model",
    "Удалить модель «{label}»? Освободится {mb} МБ. Понадобится снова — её можно скачать ещё раз.":
        "Delete the model “{label}”? This frees {mb} MB. You can download it again later.",
    "Модель лежит в общем кэше Hugging Face: ею могут пользоваться и другие программы.":
        "The model is in the shared Hugging Face cache: other programs may use it too.",
    "Не удалось удалить: {e}": "Could not delete: {e}",
    "GigaAM v3 с пунктуацией, точнее, int8": "GigaAM v3 with punctuation, more accurate, int8",
    "GigaAM v3 с пунктуацией, быстрее, int8": "GigaAM v3 with punctuation, faster, int8",
    "GigaAM v4 RNNT, рус. и англ., int8": "GigaAM v4 RNNT, Russian and English, int8",
    "GigaAM v4 CTC, рус. и англ., int8": "GigaAM v4 CTC, Russian and English, int8",
    "Многоязычная, int8 (без пунктуации)": "Multilingual, int8 (no punctuation)",
    "GigaAM v3 с пунктуацией, точнее (по умолчанию)": "GigaAM v3 with punctuation, more accurate (default)",
    "GigaAM v3 с пунктуацией, быстрее": "GigaAM v3 with punctuation, faster",
    "GigaAM v4 RNNT, рус. и англ. (пунктуация слабее, чем у v3)":
        "GigaAM v4 RNNT, Russian and English (weaker punctuation than v3)",
    "GigaAM v4 CTC, рус. и англ. (пунктуация лучше, чем у v4 RNNT)":
        "GigaAM v4 CTC, Russian and English (better punctuation than v4 RNNT)",
    "Многоязычная: рус., англ., каз., кирг., узб. (без пунктуации)":
        "Multilingual: Russian, English, Kazakh, Kyrgyz, Uzbek (no punctuation)",
    "Вставка текста": "Text insertion",
    "Как вставлять текст": "How to insert text",
    "Комбинация вставки": "Paste shortcut",
    "Через буфер обмена (быстро)": "Via the clipboard (fast)",
    "Печатать посимвольно (буфер не трогается)": "Type character by character (clipboard untouched)",
    "Shift+Insert (работает и в терминалах)": "Shift+Insert (works in terminals too)",
    "Правый Ctrl": "Right Ctrl",
    "Правый Alt": "Right Alt",
    "Правая Super (Win)": "Right Super (Win)",
    "Клавиша меню": "Menu key",
    "Звуковые сигналы в начале и в конце записи": "Beep at the start and end of recording",
    "Зажигать индикатор CapsLock во время записи": "Light the CapsLock indicator while recording",
    "Ставить пробел после вставленного текста": "Add a space after the inserted text",
    "Возвращать прежнее содержимое буфера обмена": "Restore the previous clipboard contents",
    "Держать микрофон открытым (нет задержки в начале записи)":
        "Keep the microphone open (no delay at the start of recording)",
    "Автоматически проверять обновления (раз в день)": "Check for updates automatically (once a day)",
    "Запускать при входе в систему": "Start when I sign in",

    # окно обновления
    "Обновление Voice Drop до версии {v}": "Update Voice Drop to version {v}",
    "Что нового в версии {v}": "What's new in version {v}",
    "Установить": "Install",
    "Позже": "Later",
    "Описание версии не опубликовано.": "No release notes were published.",
}
