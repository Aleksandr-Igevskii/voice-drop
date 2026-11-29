#!/usr/bin/env python3
"""
Собирает лендинг на двух языках из одного шаблона web/index.html:

    <out>/index.html      русская версия (шаблон как есть)
    <out>/en/index.html   английская: фрагменты заменяются по web/en.json

    python3 tools/build_site.py OUT --version 1.3.0 --downloads URL --repo URL --site URL

Сборка падает (код 1), если фрагмента из en.json нет в шаблоне, на английской странице
остался русский текст (кроме перечисленного в allow_cyrillic) или не подставился @…@.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CYR = re.compile(r"[А-Яа-яЁё]")

LANG_VARS = {
    "ru": {"LANG": "ru", "ASSETS": "", "CANONICAL": "{site}", "OTHER_URL": "en/", "OTHER_LANG": "en",
           "OTHER_LABEL": "EN", "OTHER_TITLE": "English version"},
    "en": {"LANG": "en", "ASSETS": "../", "CANONICAL": "{site}en/", "OTHER_URL": "../", "OTHER_LANG": "ru",
           "OTHER_LABEL": "RU", "OTHER_TITLE": "Русская версия"},
}


class SiteError(Exception):
    pass


def fragment_re(fragment: str) -> re.Pattern:
    """Фрагмент без учёта пробелов и переносов строк (шаблон можно переформатировать)."""
    parts = [re.escape(p) for p in fragment.split()]
    return re.compile(r"\s+".join(parts))


def translate(html: str, pairs: list[list[str]]) -> str:
    missing = []
    for ru, en in sorted(pairs, key=lambda p: -len(p[0])):  # длинные первыми: «Скачать для Linux» раньше «Скачать»
        rx = fragment_re(ru)
        html, n = rx.subn(lambda _m, en=en: en, html)
        if not n:
            missing.append(ru)
    if missing:
        raise SiteError("в web/index.html не найдены фрагменты из web/en.json:\n  " + "\n  ".join(missing))
    return html


def leftover_cyrillic(html: str, allowed: list[str]) -> list[str]:
    text = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    text = re.sub(r"(?m)^\s*//.*$", "", text)  # комментарии в скриптах
    for a in allowed:
        text = text.replace(a, "")
    return sorted({line.strip() for line in text.splitlines() if CYR.search(line)})


def render(template: str, lang: str, common: dict, i18n: dict) -> str:
    html = template
    if lang == "en":
        html = translate(html, i18n["pairs"])
        bad = leftover_cyrillic(html, i18n.get("allow_cyrillic", []))
        if bad:
            raise SiteError("на английской странице остался русский текст (добавьте пару в web/en.json):\n  "
                            + "\n  ".join(bad))
    values = {**common, **{k: v.format(site=common["SITE"]) for k, v in LANG_VARS[lang].items()}}
    html = re.sub(r"@([A-Z_]+)@", lambda m: values.get(m[1], m[0]), html)
    left = sorted(set(re.findall(r"@[A-Z_]+@", html)))
    if left:
        raise SiteError(f"не подставлены {', '.join(left)}")
    return html


def build(out: str, version: str, downloads: str, repo: str, site: str,
          template_path: str = os.path.join(ROOT, "web", "index.html"),
          i18n_path: str = os.path.join(ROOT, "web", "en.json")) -> list[str]:
    with open(template_path, encoding="utf-8") as f:
        template = f.read()
    with open(i18n_path, encoding="utf-8") as f:
        i18n = json.load(f)
    site = site.rstrip("/") + "/"
    common = {"VERSION": version, "DOWNLOADS": downloads, "REPO": repo, "SITE": site}
    written = []
    for lang, rel in (("ru", "index.html"), ("en", os.path.join("en", "index.html"))):
        path = os.path.join(out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(render(template, lang, common, i18n))
        written.append(path)
    return written


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument("out")
    p.add_argument("--version", required=True)
    p.add_argument("--downloads", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--site", required=True)
    a = p.parse_args()
    try:
        build(a.out, a.version, a.downloads, a.repo, a.site)
    except SiteError as e:
        print(f"Лендинг не собран: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
