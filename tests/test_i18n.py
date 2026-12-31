"""Переводы интерфейса: у каждой строки интерфейса есть английский вариант с теми же подстановками."""
import ast
import os
import re
import string

import pytest
import voice_drop_i18n as i18n

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCES = ["core/voice_drop_core.py", "core/voice_drop_settings.py", "linux/voice_drop.py",
           "linux/voice_drop_tray.py", "windows/voice_drop_win.py"]
CYR = re.compile(r"[А-Яа-яЁё]")
LABEL_LISTS = {"KEYS", "KEY_LABELS", "PASTE_LABELS", "METHOD_LABELS", "MODELS"}
LABEL_CONSTS = {"MODEL_HINT", "DEFAULT_INPUT_LABEL"}


def _str(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def ui_strings(path: str) -> set[str]:
    """Русские строки, которые попадают в интерфейс: аргументы tr/notify, подписи полей настроек,
    списки вариантов, подписи значка в трее."""
    tree = ast.parse(open(os.path.join(ROOT, path), encoding="utf-8").read())
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            idx = {"tr": 0, "notify": 0, "choice_field": 1, "flag_field": 1}.get(name)
            if idx is not None and len(node.args) > idx and _str(node.args[idx]):
                found.add(_str(node.args[idx]))
            for kw in node.keywords:
                if name == "choice_field" and kw.arg == "hint" and _str(kw.value):
                    found.add(_str(kw.value))
            if name == "set" and len(node.args) == 2 and _str(node.args[1]):  # tray.set(state, title)
                found.add(_str(node.args[1]))
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
            if target in LABEL_LISTS and isinstance(node.value, ast.List):
                for elt in node.value.elts:
                    if isinstance(elt, ast.Tuple) and _str(elt.elts[1]):
                        found.add(_str(elt.elts[1]))
            elif target in LABEL_CONSTS and _str(node.value):
                found.add(_str(node.value))
            elif target == "TITLES" and isinstance(node.value, ast.Dict):
                found.update(_str(v) for v in node.value.values if _str(v))
    return {s for s in found if CYR.search(s)}


@pytest.mark.parametrize("path", SOURCES)
def test_every_ui_string_has_english(path):
    missing = sorted(ui_strings(path) - set(i18n.EN))
    assert not missing, f"нет перевода в voice_drop_i18n.EN: {missing}"


def test_placeholders_match():
    def names(s):
        return sorted({f for _, f, _, _ in string.Formatter().parse(s) if f})
    bad = [ru for ru, en in i18n.EN.items() if names(ru) != names(en)]
    assert not bad


def test_tr_switches_language_and_falls_back():
    try:
        i18n.set_lang("en")
        assert i18n.tr("Настройки…") == "Settings…"
        assert i18n.tr("Доступна версия {v}. Установить: меню капли → «Установить обновление».", v="2.0") \
            .startswith("Version 2.0 is available")
        assert i18n.tr("USB Mic") == "USB Mic"  # нет в словаре — как есть
        i18n.set_lang("xx")
        assert i18n.get_lang() == "ru"
        assert i18n.tr("Настройки…") == "Настройки…"
    finally:
        i18n.set_lang("ru")


def test_settings_fields_translated():
    import voice_drop_core as core
    try:
        i18n.set_lang("en")
        f = core.choice_field("model", "Модель распознавания", "model", core.MODELS, "gigaam-v3-e2e-ctc",
                              "gigaam-v3-e2e-rnnt", hint=core.MODEL_HINT)
        assert f["label"] == "Recognition model" and f["hint"].startswith("If you choose a model")
        assert ["gigaam-v3-e2e-ctc", "GigaAM v3 with punctuation, faster"] in f["options"]
        assert core.mic_field([], None, None)["options"][0] == ["", "System default"]
    finally:
        i18n.set_lang("ru")
