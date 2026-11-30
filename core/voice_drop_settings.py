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
                {"id": "beep", "type": "bool", "label": "Звуковые сигналы", "value": false}]}

После «Сохранить» печатает в stdout {"values": {"mic": "...", "beep": true}} и завершается с кодом 0.
«Отмена» или закрытие окна: код 1 и пустой stdout. Сами параметры записывает основная программа.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from voice_drop_i18n import set_lang, tr  # noqa: E402


def normalize(form: dict) -> dict:
    """Проверяет описание формы и подставляет значения по умолчанию.

    Если текущее значение выпадающего списка не входит в варианты (например, микрофон отключён),
    добавляет его отдельным пунктом, чтобы при сохранении настройка не потерялась молча.
    """
    fields = []
    for f in form.get("fields", []):
        f = dict(f)
        if f.get("type") == "choice":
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

    frame = ttk.Frame(root, padding=(18, 16, 18, 12))
    frame.grid(sticky="nsew")
    frame.columnconfigure(1, weight=1)
    getters: dict = {}
    row = 0
    any_restart = False

    for f in form["fields"]:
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
        ttk.Label(frame, text=tr("* программа перезапустится, чтобы применить"), foreground="#666").grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(10, 0))
        row += 1
    if form.get("version"):
        ttk.Label(frame, text=tr("Версия {v}", v=form["version"]), foreground="#666").grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(4 if any_restart else 10, 0))
        row += 1

    result: dict = {}

    def save(*_):
        result["values"] = {k: g() for k, g in getters.items()}
        root.destroy()

    def cancel(*_):
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(14, 0))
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
