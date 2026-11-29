#!/usr/bin/python3
"""
Значок Voice Drop в системном трее (KDE Plasma, GNOME с AppIndicator, XFCE и др.).

Запускается основной программой на *системном* Python, потому что PyGObject и
AyatanaAppIndicator3 ставятся из пакетов (python3-gi, gir1.2-ayatanaappindicator3-0.1),
а не в venv.

Протокол со основной программой:
  stdin:  «state loading|idle|rec|busy|error», «title <текст подсказки>»;
          конец stdin (основная программа завершилась) = выход;
  stdout: «ready», «error <причина>», «quit» (выбран пункт меню «Выход»),
          «settings» (выбран пункт «Настройки…»: окно настроек открывает основная программа),
          «check-update», «install-update» (пункты меню обновлений).
  stdin:  «update <версия>» показывает пункт «Установить обновление <версия>», «update» скрывает его.
"""
import os
import subprocess
import sys

COLORS = {"loading": "#8c8c8c", "idle": "#2878dc", "rec": "#dc2828", "busy": "#f09614", "error": "#8c8c8c"}

# Капля со звуковой волной (та же форма, что в tools/make_icons.py, упрощённая для трея)
SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
  <path d="M32 3 L49.06 26.75 A21 21 0 1 1 14.94 26.75 Z" fill="{color}"/>
  <rect x="21.2" y="33.5" width="5.6" height="11" rx="2.8" fill="#fff"/>
  <rect x="29.2" y="28" width="5.6" height="22" rx="2.8" fill="#fff"/>
  <rect x="37.2" y="33.5" width="5.6" height="11" rx="2.8" fill="#fff"/>
  {extra}
</svg>
"""
ERROR_MARK = ('<line x1="12" y1="12" x2="52" y2="58" stroke="#dc2828" stroke-width="6" '
              'stroke-linecap="round"/>')


def out(line: str) -> None:
    try:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, OSError):
        pass


def make_icons() -> str:
    base = os.environ.get("XDG_RUNTIME_DIR") or os.path.join("/tmp", f"voice-drop-{os.getuid()}")
    d = os.path.join(base, "voice-drop-icons")
    os.makedirs(d, mode=0o700, exist_ok=True)
    for name, color in COLORS.items():
        with open(os.path.join(d, f"voice-drop-{name}.svg"), "w") as f:
            f.write(SVG.format(color=color, extra=ERROR_MARK if name == "error" else ""))
    return d


def open_path(path: str) -> None:
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "a").close()
    subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# переводы (voice_drop_i18n.py без зависимостей): в пакете лежит рядом, в исходниках — в ../core
_HERE = os.path.dirname(os.path.abspath(__file__))
for _d in (os.path.join(os.path.dirname(_HERE), "core"), _HERE):
    if os.path.isfile(os.path.join(_d, "voice_drop_i18n.py")) and _d not in sys.path:
        sys.path.insert(0, _d)
try:
    from voice_drop_i18n import set_lang, tr
except ImportError:  # значок важнее перевода
    def set_lang(lang):
        pass

    def tr(text, **kw):
        return text.format(**kw) if kw else text

# Трей работает на системном python3 и не импортирует общий модуль (там numpy):
# ссылка совпадает с SITE_URL в voice_drop_core.
SITE_URL = "https://aleksandr-igevskii.github.io/voice-drop/"


def open_url(url: str) -> None:
    subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3 as AI
        except (ValueError, ImportError):
            gi.require_version("AppIndicator3", "0.1")
            from gi.repository import AppIndicator3 as AI
        from gi.repository import GLib, Gtk
    except Exception as e:  # noqa: BLE001
        out(f"error {e}")
        sys.exit(3)

    icons = make_icons()
    ind = AI.Indicator.new("voice-drop", "voice-drop-loading", AI.IndicatorCategory.APPLICATION_STATUS)
    ind.set_icon_theme_path(icons)
    ind.set_icon_full("voice-drop-loading", "Voice Drop")
    ind.set_title("Voice Drop")
    ind.set_status(AI.IndicatorStatus.ACTIVE)

    menu = Gtk.Menu()
    set_lang(os.environ.get("VOICE_DROP_LANG"))
    version = os.environ.get("VOICE_DROP_VERSION", "").strip()
    header = Gtk.MenuItem(label=f"Voice Drop {version}".strip())  # заголовок меню: название и версия
    header.set_sensitive(False)
    menu.append(header)
    status_item = Gtk.MenuItem(label=tr("Загрузка модели…"))
    status_item.set_sensitive(False)
    menu.append(status_item)
    menu.append(Gtk.SeparatorMenuItem())
    log_path = os.environ.get("VOICE_DROP_LOG", os.path.expanduser("~/.local/state/voice-drop.log"))
    update_item = Gtk.MenuItem(label=tr("Установить обновление"))
    update_item.connect("activate", lambda *_: out("install-update"))
    menu.append(update_item)
    for label, cb in (("Настройки…", lambda *_: out("settings")),
                      ("Проверить обновления", lambda *_: out("check-update")),
                      ("Сайт программы", lambda *_: open_url(SITE_URL)),
                      ("Открыть лог", lambda *_: open_path(log_path)),
                      ("Выход", lambda *_: out("quit"))):
        item = Gtk.MenuItem(label=tr(label))
        item.connect("activate", cb)
        menu.append(item)
    menu.show_all()
    update_item.hide()
    ind.set_menu(menu)

    buf = bytearray()

    def handle(line: str) -> None:
        cmd, _, arg = line.partition(" ")
        if cmd == "state" and arg in COLORS:
            ind.set_icon_full(f"voice-drop-{arg}", arg)
        elif cmd == "title":
            ind.set_title(f"Voice Drop: {arg}")  # подсказка у значка — с названием программы
            status_item.set_label(arg)
        elif cmd == "update":
            if arg:
                update_item.set_label(tr("Установить обновление {v}", v=arg))
                update_item.show()
            else:
                update_item.hide()

    def on_stdin(fd, cond):
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            chunk = b""
        if not chunk:  # основная программа завершилась
            Gtk.main_quit()
            return False
        buf.extend(chunk)
        while b"\n" in buf:
            i = buf.index(b"\n")
            line = bytes(buf[:i]).decode("utf-8", "replace").strip()
            del buf[: i + 1]
            if line:
                handle(line)
        return True

    GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, sys.stdin.fileno(),
                          GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, on_stdin)
    out("ready")
    Gtk.main()


if __name__ == "__main__":
    main()
