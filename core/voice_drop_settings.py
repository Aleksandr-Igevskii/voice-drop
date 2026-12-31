#!/usr/bin/env python3
"""
Окно настроек Voice Drop (tkinter, одно на Linux и Windows).

Запускается основной программой отдельным процессом. В stdin получает JSON с описанием формы:

    {"title": "...", "config_file": "путь к config.yaml (кнопка «Файл настроек…»)",
     "ok_label": "Сохранить", "cancel_label": "Отмена",   (необязательно)
     "lang": "ru" | "en",                                  (необязательно: язык подписей окна)
     "version": "1.5.2",                                   (необязательно: строка «Версия …» над кнопками)
     "site_url": "https://…",                              (необязательно: ссылка «Сайт программы»)
     "fields": [{"id": "notes", "type": "text", "label": "Что нового", "value": "многострочный текст"},
                {"id": "mic", "type": "choice", "label": "Микрофон",
                 "options": [["", "Системный по умолчанию"], ["source:usb", "USB Mic"]],
                 "value": "", "restart": false, "hint": "..."},
                {"id": "model", "type": "models", "label": "Модель", "options": [["gigaam-…", "GigaAM…"]],
                 "value": "gigaam-…", "loaded": "gigaam-…"},   (вкладка «Модели»)
                {"id": "beep", "type": "bool", "label": "Звуковые сигналы", "value": false}]}

После «Сохранить» печатает в stdout {"values": {"mic": "...", "beep": true}} и завершается с кодом 0.
«Отмена» или закрытие окна: код 1 и пустой stdout. Сами параметры записывает основная программа.

Модели на вкладке «Модели» окно скачивает и удаляет само, сразу по кнопке (voice_drop_models).
Закрытие окна останавливает скачивание; скачанная часть остаётся, и потом её можно докачать.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import voice_drop_models as models  # noqa: E402
from voice_drop_i18n import set_lang, tr  # noqa: E402


def normalize(form: dict) -> dict:
    """Проверяет описание формы и подставляет значения по умолчанию.

    Если текущее значение выпадающего списка не входит в варианты (например, микрофон отключён),
    добавляет его отдельным пунктом, чтобы при сохранении настройка не потерялась молча.
    """
    fields = []
    for f in form.get("fields", []):
        f = dict(f)
        if f.get("type") in ("choice", "models"):
            opts = [list(o) for o in f.get("options", [])]
            if not opts:
                continue
            if f.get("value") not in [o[0] for o in opts]:
                v = f.get("value")
                if v:
                    opts.append([v, tr("{v} (не найден)", v=v.split(":", 1)[-1])])
                else:
                    f["value"] = opts[0][0]
            f["options"] = opts
        elif f.get("type") == "bool":
            f["value"] = bool(f.get("value"))
        elif f.get("type") == "text":
            f["value"] = str(f.get("value") or "")
        else:
            continue
        fields.append(f)
    return {"title": form.get("title") or tr("Voice Drop — настройки"), "config_file": form.get("config_file"),
            "site_url": form.get("site_url"), "parent_pid": form.get("parent_pid"), "version": form.get("version"),
            "ok_label": form.get("ok_label") or tr("Сохранить"),
            "cancel_label": form.get("cancel_label") or tr("Отмена"),
            "fields": fields}


def label_to_value(field: dict, label: str) -> str:
    for value, text in field["options"]:
        if text == label:
            return value
    return field["value"]


def value_to_label(field: dict, value: str) -> str:
    for v, text in field["options"]:
        if v == value:
            return text
    return field["options"][0][1]


def open_url(url: str) -> None:
    if sys.platform == "win32":
        os.startfile(url)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def open_file(path: str) -> None:
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "a", encoding="utf-8").close()
    if sys.platform == "win32":
        try:
            os.startfile(path)  # type: ignore[attr-defined]
        except OSError:  # у .yaml в чистой Windows нет программы для открытия
            subprocess.Popen(["notepad.exe", path])
    else:
        subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice-drop.ico")


def set_icon(root) -> None:
    """Капля в заголовке окна вместо пёрышка Tk (на Windows значок лежит рядом со скриптом)."""
    if sys.platform != "win32" or not os.path.exists(ICON):
        return
    try:
        root.iconbitmap(default=ICON)
    except Exception:
        pass  # без значка окно всё равно работает


def parent_alive(pid: int | None) -> bool:
    """Жива ли программа, открывшая окно. Если она завершилась, сохранять настройки уже некуда."""
    if not pid:
        return True
    if sys.platform != "win32":
        return os.getppid() == pid  # после смерти родителя процесс переходит к init / subreaper
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    h = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
    if not h:
        return False
    try:
        return kernel32.WaitForSingleObject(ctypes.c_void_p(h), 0) != 0  # 0 — процесс завершился
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(h))


MB = 1 << 20


def model_state_text(state: str, done: int, total: int, loaded: bool) -> str:
    if state == models.READY:
        text = tr("Скачана, {total} МБ", total=total // MB)
        return text + (". " + tr("Используется сейчас") if loaded else "")
    if state == models.PARTIAL:
        return tr("Скачана не до конца: {done} из {total} МБ", done=done // MB, total=total // MB)
    return tr("Не скачана, {total} МБ", total=total // MB)


def download_error_text(kind: str) -> str:
    return {"network": tr("Нет связи с huggingface.co. Скачанное сохранено, можно докачать позже"),
            "disk": tr("Не хватает места на диске"),
            "file": tr("Файл не записался или повреждён. Попробуйте ещё раз")}[kind]


# Пиктограммы кнопок (SVG 20×20, рисует Tk 8.7 и новее). Без поддержки SVG кнопки остаются с текстом.
ICONS = {
    "get": '<path d="M10 2.5v9.5M5.8 8l4.2 4.2L14.2 8M3 13.5v3.5h14v-3.5"/>',
    "resume": '<path d="M16.8 10a6.8 6.8 0 1 1-2-4.8M17 2v3.6h-3.6M10 6.5v6M7.4 10l2.6 2.6 2.6-2.6"/>',
    "stop": '<path d="M5 5h10v10H5z" fill="{color}"/>',
    "remove": '<path d="M3 5h14M7.5 5V2.8h5V5M4.8 5l.9 12.2h8.6L15.2 5M8.3 8.2v5.8M11.7 8.2v5.8"/>',
}
ICON_COLORS = {"normal": "#333333", "disabled": "#b0b0b0"}


def make_icons(root) -> dict:
    """{название: (обычная, неактивная)} или пустой словарь, если Tk не умеет SVG."""
    import tkinter as tk

    size = max(16, round(20 * float(root.tk.call("tk", "scaling")) / 1.333))
    out = {}
    try:
        for name, body in ICONS.items():
            out[name] = tuple(tk.PhotoImage(master=root, format=f"svg -scaletoheight {size}", data=(
                f'<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 20 20" fill="none" '
                f'stroke="{color}" stroke-width="1.6">{body.format(color=color)}</svg>'))
                for color in ICON_COLORS.values())
    except tk.TclError:
        return {}
    return out


class Tooltip:
    """Подсказка у кнопки: при наведении мыши и при переходе на неё клавишей Tab."""

    def __init__(self, widget):
        self.widget, self.text, self.tip, self.timer = widget, "", None, None
        widget.bind("<Enter>", self._plan, add="+")
        widget.bind("<FocusIn>", self._plan, add="+")
        for event in ("<Leave>", "<FocusOut>", "<ButtonPress>", "<Unmap>", "<Destroy>"):
            widget.bind(event, self.hide, add="+")

    def set(self, text: str) -> None:
        if text == self.text:
            return
        self.text = text
        if self.tip is not None:
            self.show()

    def _plan(self, _event=None) -> None:
        self.hide()
        self.timer = self.widget.after(400, self.show)

    def show(self) -> None:
        import tkinter as tk

        self.hide()
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.attributes("-topmost", True)
        tk.Label(self.tip, text=self.text, background="#ffffe1", foreground="#222", relief="solid", borderwidth=1,
                 padx=6, pady=3).pack()
        self.tip.update_idletasks()
        w = self.widget
        x = w.winfo_rootx() + w.winfo_width() - self.tip.winfo_reqwidth()  # влево от кнопки: справа край окна
        self.tip.wm_geometry(f"+{max(0, x)}+{w.winfo_rooty() + w.winfo_height() + 4}")

    def hide(self, _event=None) -> None:
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


class ModelsTab:
    """Вкладка «Модели»: выбор модели и для каждой состояние и кнопки-значки
    «Скачать» / «Докачать» / «Остановить» / «Удалить» с подсказками.

    Одновременно скачивается одна модель, в отдельном потоке; окно опрашивает его по таймеру.
    """

    def __init__(self, parent, field: dict):
        import tkinter as tk
        from tkinter import ttk

        self.field = field
        self.var = tk.StringVar(value=field["value"])
        self.root = parent.winfo_toplevel()
        self.rows: dict[str, dict] = {}
        self.active: str | None = None  # что скачивается
        self.stop = threading.Event()
        self.progress = (0, 1, 0.0)
        self.result: str | None = None  # "" — готово, "stopped" или вид ошибки
        self.thread: threading.Thread | None = None

        self.icons = make_icons(self.root)
        parent.columnconfigure(0, weight=1)
        for i, (name, label) in enumerate(field["options"]):
            ttk.Radiobutton(parent, text=label, value=name, variable=self.var).grid(
                row=i, column=0, sticky="w", pady=3)
            info = ttk.Frame(parent)
            info.grid(row=i, column=1, sticky="ew", padx=(16, 12))
            info.columnconfigure(0, weight=1)
            state = ttk.Label(info, foreground="#666")
            state.grid(row=0, column=0, sticky="w")
            bar = ttk.Progressbar(info, maximum=1000)
            bar.grid(row=1, column=0, sticky="ew")
            bar.grid_remove()
            get = ttk.Button(parent, command=lambda n=name: self.toggle(n))
            get.grid(row=i, column=2, padx=(0, 4), pady=2)
            remove = ttk.Button(parent, command=lambda n=name: self.delete(n))
            remove.grid(row=i, column=3, pady=2)
            self.rows[name] = {"state": state, "bar": bar, "get": get, "remove": remove, "label": label, "error": "",
                               "get_tip": Tooltip(get), "remove_tip": Tooltip(remove)}
        if field.get("hint"):
            ttk.Label(parent, text=field["hint"], foreground="#666").grid(
                row=len(self.rows), column=0, columnspan=4, sticky="w", pady=(8, 0))
        self.refresh()

    def _button(self, row: dict, which: str, icon: str, text: str, tip: str, enabled: bool = True) -> None:
        button = row[which]
        if self.icons:
            normal, disabled = self.icons[icon]
            button.configure(image=(normal, "disabled", disabled), text=text)
        else:
            button.configure(text=text)
        button.state(["!disabled" if enabled else "disabled"])
        button.grid()
        row[which + "_tip"].set(tip)

    def value(self) -> str:
        return self.var.get()

    def refresh(self) -> None:
        for name, row in self.rows.items():
            if name not in models.FILES:  # задана вручную в файле настроек: её файлами ведает onnx-asr
                row["state"].configure(text=tr("Задана в файле настроек"))
                row["get"].grid_remove()
                row["remove"].grid_remove()
                continue
            loaded = name == self.field.get("loaded")
            if name == self.active:
                done, total, speed = self.progress
                row["state"].configure(text=tr("Скачиваю: {done} из {total} МБ, {speed} МБ/с", done=done // MB,
                                               total=total // MB, speed=f"{speed / MB:.1f}"))
                row["bar"].configure(value=1000 * done / total)
                row["bar"].grid()
                self._button(row, "get", "stop", tr("Остановить"), tr("Остановить. Скачанное сохранится"))
                row["remove"].grid_remove()
                continue
            state, done, total = models.status(name)
            row["bar"].grid_remove()
            row["state"].configure(text=row["error"] or model_state_text(state, done, total, loaded),
                                   foreground="#b3261e" if row["error"] else "#666")
            if state == models.READY:
                row["get"].grid_remove()
            elif state == models.PARTIAL:
                self._button(row, "get", "resume", tr("Докачать"),
                             tr("Докачать: осталось {mb} МБ", mb=(total - done) // MB), not self.active)
            else:
                self._button(row, "get", "get", tr("Скачать"), tr("Скачать, {mb} МБ", mb=total // MB), not self.active)
            if state == models.MISSING:
                row["remove"].grid_remove()
            else:
                tip = (tr("Нельзя удалить: модель используется сейчас") if loaded
                       else tr("Удалить, освободится {mb} МБ", mb=done // MB))
                self._button(row, "remove", "remove", tr("Удалить"), tip, not loaded)

    def toggle(self, name: str) -> None:
        if self.active:
            self.stop.set()
            return
        self.active, self.result, self.stop = name, None, threading.Event()
        self.rows[name]["error"] = ""
        self.progress = (models.downloaded_bytes(name), models.total_size(name), 0.0)
        self.thread = threading.Thread(target=self._download, args=(name, self.stop), daemon=True)
        self.thread.start()
        self.refresh()
        self.root.after(200, self._poll)

    def _download(self, name: str, stop: threading.Event) -> None:
        speed = models.Speed()

        def on_progress(done, total):
            self.progress = (done, total, speed(done))
        try:
            models.download(name, on_progress, stop)
            self.result = ""
        except models.DownloadStopped:
            self.result = "stopped"
        except models.DownloadError as e:
            print(f"{name}: {e}", file=sys.stderr)
            self.result = e.kind
        except Exception as e:  # noqa: BLE001 — иначе строка навсегда осталась бы в состоянии «Скачиваю»
            print(f"{name}: {e!r}", file=sys.stderr)
            self.result = "file"

    def _poll(self) -> None:
        name = self.active
        if name is None:
            return
        if self.result is None:
            self.refresh()
            self.root.after(300, self._poll)
            return
        if self.result not in ("", "stopped"):
            self.rows[name]["error"] = download_error_text(self.result)
        self.active = None
        self.refresh()

    def delete(self, name: str) -> None:
        from tkinter import messagebox

        state, done, total = models.status(name)
        text = tr("Удалить модель «{label}»? Освободится {mb} МБ. Понадобится снова — её можно скачать ещё раз.",
                  label=self.rows[name]["label"], mb=done // MB)
        path = models.local_path(name)
        if path and path != models.model_dir(name):
            text += "\n\n" + tr("Модель лежит в общем кэше Hugging Face: ею могут пользоваться и другие программы.")
        if not messagebox.askyesno(tr("Удалить модель"), text, parent=self.root, default="no", icon="question"):
            return
        self.rows[name]["error"] = ""
        try:
            models.delete(name)
        except OSError as e:
            self.rows[name]["error"] = tr("Не удалось удалить: {e}", e=e)
        self.refresh()

    def close(self) -> None:
        self.stop.set()
        if self.thread is not None:
            self.thread.join(2)


def run(form: dict) -> dict | None:
    """Показывает окно; возвращает {id: значение} после «Сохранить» или None после «Отмены»."""
    import tkinter as tk
    from tkinter import ttk

    form = normalize(form)
    root = tk.Tk()
    root.title(form["title"])
    root.resizable(False, False)
    set_icon(root)
    try:
        ttk.Style().theme_use("vista" if sys.platform == "win32" else "clam")
    except tk.TclError:
        pass

    outer = ttk.Frame(root, padding=(18, 16, 18, 12))
    outer.grid(sticky="nsew")
    outer.columnconfigure(0, weight=1)
    getters: dict = {}
    models_tab = None
    models_field = next((f for f in form["fields"] if f["type"] == "models"), None)
    if models_field:
        tabs = ttk.Notebook(outer)
        tabs.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        frame = ttk.Frame(tabs, padding=(14, 12, 14, 12))
        tabs.add(frame, text=tr("Основные"))
        page = ttk.Frame(tabs, padding=(14, 14, 14, 12))
        tabs.add(page, text=tr("Модели"))
        models_tab = ModelsTab(page, models_field)
        getters[models_field["id"]] = models_tab.value
    else:
        frame = ttk.Frame(outer)
        frame.grid(row=0, column=0, sticky="nsew")
    frame.columnconfigure(1, weight=1)
    row = 0
    any_restart = False

    for f in form["fields"]:
        if f["type"] == "models":
            continue
        mark = " *" if f.get("restart") else ""
        any_restart |= bool(f.get("restart"))
        if f["type"] == "choice":
            ttk.Label(frame, text=f["label"] + mark).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=4)
            var = tk.StringVar(value=value_to_label(f, f["value"]))
            width = max(28, min(60, max(len(o[1]) for o in f["options"]) + 2))
            box = ttk.Combobox(frame, textvariable=var, values=[o[1] for o in f["options"]],
                               state="readonly", width=width)
            box.grid(row=row, column=1, sticky="ew", pady=4)
            getters[f["id"]] = (lambda f=f, var=var: label_to_value(f, var.get()))
        elif f["type"] == "text":  # текст только для чтения (например, «Что нового»)
            ttk.Label(frame, text=f["label"], font=("TkDefaultFont", 11, "bold")).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=(0, 6))
            row += 1
            box = ttk.Frame(frame)
            box.grid(row=row, column=0, columnspan=2, sticky="nsew")
            text = tk.Text(box, width=78, height=min(22, max(6, f["value"].count("\n") + 2)), wrap="word",
                           relief="flat", padx=8, pady=6, background="#ffffff", font=("TkDefaultFont", 10))
            scroll = ttk.Scrollbar(box, orient="vertical", command=text.yview)
            text.configure(yscrollcommand=scroll.set)
            text.insert("1.0", f["value"])
            text.tag_configure("bold", font=("TkDefaultFont", 10, "bold"), spacing1=4)
            bold = set(f.get("bold_lines") or [])
            for i, line in enumerate(f["value"].splitlines(), 1):
                if line.strip() in bold:
                    text.tag_add("bold", f"{i}.0", f"{i}.end")
            text.configure(state="disabled")
            text.grid(row=0, column=0, sticky="nsew")
            scroll.grid(row=0, column=1, sticky="ns")
        else:
            var = tk.BooleanVar(value=f["value"])
            ttk.Checkbutton(frame, text=f["label"] + mark, variable=var).grid(
                row=row, column=0, columnspan=2, sticky="w", pady=3)
            getters[f["id"]] = (lambda var=var: bool(var.get()))
        row += 1
        if f.get("hint"):
            ttk.Label(frame, text=f["hint"], foreground="#666").grid(
                row=row, column=1 if f["type"] == "choice" else 0, columnspan=2, sticky="w", pady=(0, 4))
            row += 1

    if any_restart:
        ttk.Label(outer, text=tr("* программа перезапустится, чтобы применить"), foreground="#666").grid(
            row=1, column=0, sticky="w", pady=(4, 0))
    if form.get("version"):
        ttk.Label(outer, text=tr("Версия {v}", v=form["version"]), foreground="#666").grid(
            row=2, column=0, sticky="w", pady=(4, 0))

    result: dict = {}

    def save(*_):
        result["values"] = {k: g() for k, g in getters.items()}
        root.destroy()

    def cancel(*_):
        root.destroy()

    buttons = ttk.Frame(outer)
    buttons.grid(row=3, column=0, sticky="ew", pady=(14, 0))
    buttons.columnconfigure(1, weight=1)
    if form.get("config_file"):
        file_label = tr("Файл настроек…")
        ttk.Button(buttons, text=file_label, width=len(file_label) + 2,  # запас: «…» шире, чем считает Tk
                   command=lambda: open_file(form["config_file"])).grid(row=0, column=0, sticky="w")
    if form.get("site_url"):
        link = ttk.Label(buttons, text=tr("Сайт программы"), foreground="#1a63c9", cursor="hand2",
                         font=("TkDefaultFont", 10, "underline"))
        link.grid(row=0, column=1, sticky="w", padx=(12 if form.get("config_file") else 0, 12))
        link.bind("<Button-1>", lambda _e: open_url(form["site_url"]))
    ttk.Button(buttons, text=form["cancel_label"], command=cancel).grid(row=0, column=2, padx=(0, 8))
    ok = ttk.Button(buttons, text=form["ok_label"], command=save)
    ok.grid(row=0, column=3)

    root.bind("<Escape>", cancel)
    root.bind("<Return>", save)
    root.protocol("WM_DELETE_WINDOW", cancel)
    root.update_idletasks()
    w, h = root.winfo_reqwidth(), root.winfo_reqheight()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.lift()
    root.attributes("-topmost", True)
    root.after(300, lambda: root.attributes("-topmost", False))
    ok.focus_set()

    def watch_parent():
        if parent_alive(form.get("parent_pid")):
            root.after(1000, watch_parent)
        else:
            cancel()

    root.after(1000, watch_parent)
    root.mainloop()
    if models_tab is not None:
        models_tab.close()
    return result.get("values")


def main() -> int:
    form = json.loads(sys.stdin.read() or "{}")
    set_lang(form.get("lang"))
    values = run(form)
    if values is None:
        return 1
    sys.stdout.write(json.dumps({"values": values}, ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
