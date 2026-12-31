"""Описание релизов: раздел CHANGELOG.md для GitHub и текст окна «Что нового»."""
import json
import os
import subprocess
import sys

import pytest
import voice_drop_core as core
import voice_drop_settings as ui

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import release_notes  # noqa: E402

CHANGELOG = """# История
<!-- служебный комментарий
## [0.0.1] — не из журнала
-->
## [2.0.0] — не выпущена

### Новое
- **Окно** настроек

## [1.5.0] — 2026-01-02

- исправлено `что-то`

## [1.0.0]
"""


def test_section_found_with_status():
    assert release_notes.changelog_section(CHANGELOG, "2.0.0") == ("не выпущена", "### Новое\n- **Окно** настроек")
    assert release_notes.changelog_section(CHANGELOG, "v1.5.0") == ("2026-01-02", "- исправлено `что-то`")


def test_section_missing_or_in_comment():
    assert release_notes.changelog_section(CHANGELOG, "3.0.0") is None
    assert release_notes.changelog_section(CHANGELOG, "0.0.1") is None
    assert release_notes.changelog_section(CHANGELOG, "1.0.0") == ("", "")


def _cli(tmp_path, *args, en=None):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(CHANGELOG, encoding="utf-8")
    pe = tmp_path / "CHANGELOG.en.md"
    if en is not None:
        pe.write_text(en, encoding="utf-8")
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools", "release_notes.py"), *args,
                           "--changelog", str(p), "--changelog-en", str(pe)], capture_output=True, text=True)


def test_cli_appends_english_section(tmp_path):
    out = _cli(tmp_path, "1.5.0", en="# Changelog\n\n## [1.5.0] — 2026-01-02\n\n- fixed `something`\n")
    assert out.returncode == 0
    assert out.stdout == "- исправлено `что-то`\n\n## English\n\n- fixed `something`\n"
    assert core.notes_for_lang(out.stdout, "ru") == "- исправлено `что-то`"
    assert core.notes_for_lang(out.stdout, "en") == "- fixed `something`"
    (tmp_path / "plain").mkdir()
    no_en = _cli(tmp_path / "plain", "1.5.0")
    assert no_en.stdout == "- исправлено `что-то`\n" and "английском интерфейсе" in no_en.stderr


def test_notes_for_lang_without_marker():
    assert core.notes_for_lang("### Новое\n- пункт", "en") == "### Новое\n- пункт"
    assert core.notes_for_lang("", "en") == ""


def test_real_english_changelog_has_current_version():
    version = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
    with open(os.path.join(ROOT, "CHANGELOG.en.md"), encoding="utf-8") as f:
        assert release_notes.changelog_section(f.read(), version)[1]


def test_cli_release_rules(tmp_path):
    ok = _cli(tmp_path, "1.5.0")
    assert ok.returncode == 0 and ok.stdout == "- исправлено `что-то`\n"
    assert _cli(tmp_path, "2.0.0").returncode == 1
    assert _cli(tmp_path, "2.0.0", "--allow-unreleased").returncode == 0
    empty = _cli(tmp_path, "1.0.0", "--allow-unreleased")
    assert empty.returncode == 1 and "пустой" in empty.stderr
    assert "нет раздела" in _cli(tmp_path, "9.9.9").stderr


def test_real_changelog_has_current_version():
    version = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        status, body = release_notes.changelog_section(f.read(), version)
    assert body


def test_notes_to_text():
    md = "### Новое\n\n\n- **Окно настроек.** Меню → [«Настройки»](https://x)\n  - вложенный `пункт`\n* звёздочка"
    assert core.notes_to_text(md) == ("Новое\n\n• Окно настроек. Меню → «Настройки»\n  • вложенный пункт\n"
                                      "• звёздочка")


def test_notes_join_wrapped_lines():
    md = ("### Новое\n\n- **Окно настроек.** Меню капли.\n  Там выбираются микрофон\n  и клавиша.\n"
          "- Второй пункт\n\nАбзац,\nпродолжение абзаца.\n### Исправлено\n- баг")
    assert core.notes_to_text(md) == ("Новое\n\n• Окно настроек. Меню капли. Там выбираются микрофон и клавиша.\n"
                                      "• Второй пункт\n\nАбзац, продолжение абзаца.\nИсправлено\n• баг")
    assert core.notes_headings(md) == ["Новое", "Исправлено"]


def test_check_latest_returns_notes():
    rel = {"tag_name": "v9.0.0", "body": "  ### Новое\r\n- всё  ", "html_url": "https://page",
           "assets": [{"name": "voice-drop_9.0.0_amd64.deb", "browser_download_url": "https://x",
                       "digest": "sha256:ab"}]}
    info = core.check_latest("1.0.0", r"voice-drop_[0-9.]+_amd64\.deb", lambda url: json.dumps(rel).encode())
    assert info["notes"] == "### Новое\r\n- всё"


def test_form_text_field_and_labels():
    form = ui.normalize({"ok_label": "Установить", "cancel_label": "Позже",
                         "fields": [{"id": "notes", "type": "text", "label": "Что нового", "value": None}]})
    assert form["fields"][0]["value"] == "" and (form["ok_label"], form["cancel_label"]) == ("Установить", "Позже")
    assert ui.normalize({})["ok_label"] == "Сохранить"


@pytest.mark.parametrize("mode,expected", [("save", True), ("cancel", False), ("crash", True)])
def test_confirm_update(tmp_path, monkeypatch, mode, expected):
    stub = tmp_path / "stub.py"
    stub.write_text(
        "import json, sys\n"
        "form = json.load(sys.stdin)\n"
        f"open({str(tmp_path / 'form.json')!r}, 'w', encoding='utf-8').write(json.dumps(form, ensure_ascii=False))\n"
        f"mode = {mode!r}\n"
        "if mode == 'save': print(json.dumps({'values': {}}))\n"
        "elif mode == 'cancel': sys.exit(1)\n"
        "else: raise ModuleNotFoundError('tkinter')\n", encoding="utf-8")
    monkeypatch.setattr(core, "SETTINGS_SCRIPT", str(stub))
    assert core.confirm_update({"version": "1.3.0", "notes": "- **Окно** настроек"}) is expected
    form = json.loads((tmp_path / "form.json").read_text(encoding="utf-8"))
    assert form["ok_label"] == "Установить" and form["fields"][0]["value"] == "• Окно настроек"
    assert form["fields"][0]["bold_lines"] == []
    assert form["title"] == "Обновление Voice Drop до версии 1.3.0"
