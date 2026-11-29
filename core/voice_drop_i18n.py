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
    "Voice Drop: загрузка модели…": "Voice Drop: loading the model…",
    "Voice Drop: держите {key} и говорите": "Voice Drop: hold {key} and speak",
    "Voice Drop: держите {key}": "Voice Drop: hold {key}",
    "Voice Drop: запись": "Voice Drop: recording",
    "Voice Drop: распознавание": "Voice Drop: recognizing",
    "Voice Drop: ошибка (см. лог)": "Voice Drop: error (see the log)",
    "Voice Drop: звуковая подсистема не отвечает": "Voice Drop: the sound system is not responding",
    "Voice Drop: звук не отвечает": "Voice Drop: sound is not responding",
    "Установить обновление": "Install update",
    "Установить обновление {v}": "Install update {v}",
    "Настройки…": "Settings…",
    "Проверить обновления": "Check for updates",
    "Сайт программы": "Website",
    "Открыть лог": "Open log",
    "Выход": "Quit",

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
    "Окно настроек не открылось, открываю файл параметров. Подробности в логе.":
        "The settings window did not open, opening the parameters file instead. See the log for details.",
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
    "Файл параметров…": "Parameters file…",
    "* программа перезапустится, чтобы применить": "* the program will restart to apply",
    "{v} (не найден)": "{v} (not found)",
    "Язык интерфейса": "Interface language",
    "Микрофон": "Microphone",
    "Системный по умолчанию": "System default",
    "Клавиша записи": "Record key",
    "Shift + эта клавиша работает как обычно": "Shift + this key works as usual",
    "Модель распознавания": "Recognition model",
    "Новая модель скачается при перезапуске: около 1 ГБ, нужен интернет":
        "The new model downloads on restart: about 1 GB, internet required",
    "GigaAM v3 с пунктуацией, точнее (по умолчанию)": "GigaAM v3 with punctuation, more accurate (default)",
    "GigaAM v3 с пунктуацией, быстрее": "GigaAM v3 with punctuation, faster",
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

    # окно обновления
    "Обновление Voice Drop до версии {v}": "Update Voice Drop to version {v}",
    "Что нового в версии {v}": "What's new in version {v}",
    "Установить": "Install",
    "Позже": "Later",
    "Описание версии не опубликовано.": "No release notes were published.",
}
