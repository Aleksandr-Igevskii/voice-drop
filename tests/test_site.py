"""Лендинг на двух языках: обе страницы собираются, переводы полные, ссылки на месте."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_site  # noqa: E402

SITE = "https://example.github.io/voice-drop/"


def test_both_pages_build(tmp_path):
    ru_path, en_path = build_site.build(str(tmp_path), "9.9.9", "https://dl/v9.9.9", "https://repo", SITE)
    ru, en = open(ru_path, encoding="utf-8").read(), open(en_path, encoding="utf-8").read()
    assert '<html lang="ru">' in ru and '<html lang="en">' in en
    assert 'href="en/" hreflang="en"' in ru and 'href="../" hreflang="ru"' in en
    assert f'<link rel="canonical" href="{SITE}en/">' in en
    assert 'src="../logo.svg"' in en and 'src="logo.svg"' in ru
    assert "https://dl/v9.9.9/VoiceDrop-Setup-9.9.9.exe" in en
    assert "Download for Windows" in en and "Скачать для Windows" in ru


def test_missing_fragment_fails(tmp_path):
    tpl = tmp_path / "t.html"
    tpl.write_text("<p>Привет</p>", encoding="utf-8")
    i18n = tmp_path / "en.json"
    i18n.write_text('{"pairs": [["Пока", "Bye"]]}', encoding="utf-8")
    with pytest.raises(build_site.SiteError, match="не найдены"):
        build_site.build(str(tmp_path / "out"), "1", "d", "r", SITE, str(tpl), str(i18n))


def test_untranslated_text_fails(tmp_path):
    tpl = tmp_path / "t.html"
    tpl.write_text("<p>Привет</p><p>Мир</p>\n<!-- комментарий можно -->", encoding="utf-8")
    i18n = tmp_path / "en.json"
    i18n.write_text('{"pairs": [["Привет", "Hello"]]}', encoding="utf-8")
    with pytest.raises(build_site.SiteError, match="русский текст"):
        build_site.build(str(tmp_path / "out"), "1", "d", "r", SITE, str(tpl), str(i18n))
