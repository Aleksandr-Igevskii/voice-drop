#!/usr/bin/env python3
"""
Описание релиза из CHANGELOG.md: печатает раздел «## [X.Y.Z] — дата» без заголовка.
Если в CHANGELOG.en.md есть раздел той же версии, после русского текста идут заголовок
«## English» и английский текст: программа показывает в окне «Что нового» часть
на языке интерфейса, а на странице релиза GitHub видны обе.

    python3 tools/release_notes.py 1.3.0                     # для релиза: раздел должен быть выпущен
    python3 tools/release_notes.py 1.3.0 --allow-unreleased  # проверка в CI: раздел просто есть

Код выхода 1 и объяснение в stderr, если раздела нет, он пустой или (без --allow-unreleased)
помечен «не выпущена».
"""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\]\s*(?:[—–-]\s*(?P<status>.*?))?\s*$")
UNRELEASED = "не выпущена"
EN_MARKER = "## English"  # то же, что NOTES_EN_MARKER в core/voice_drop_core.py


def changelog_section(text: str, version: str) -> tuple[str, str] | None:
    """(статус, текст раздела) для версии или None. Статус — дата или «не выпущена»."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)  # служебные комментарии не в релиз
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = HEADING.match(line)
        if m and m["version"].strip().lstrip("v") == version.lstrip("v"):
            body = []
            for nxt in lines[i + 1:]:
                if HEADING.match(nxt):
                    break
                body.append(nxt)
            return (m["status"] or "").strip(), "\n".join(body).strip()
    return None


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument("version")
    p.add_argument("--allow-unreleased", action="store_true")
    p.add_argument("--changelog", default=os.path.join(ROOT, "CHANGELOG.md"))
    p.add_argument("--changelog-en", default=os.path.join(ROOT, "CHANGELOG.en.md"))
    a = p.parse_args()
    with open(a.changelog, encoding="utf-8") as f:
        found = changelog_section(f.read(), a.version)
    if found is None:
        print(f"В {os.path.basename(a.changelog)} нет раздела «## [{a.version}] — дата». "
              "Опишите, что нового в этой версии.", file=sys.stderr)
        return 1
    status, body = found
    if not body:
        print(f"Раздел версии {a.version} пустой.", file=sys.stderr)
        return 1
    if UNRELEASED in status.lower() and not a.allow_unreleased:
        print(f"Версия {a.version} помечена «{UNRELEASED}»: замените пометку на дату выпуска.", file=sys.stderr)
        return 1
    en = None
    if os.path.exists(a.changelog_en):
        with open(a.changelog_en, encoding="utf-8") as f:
            en = changelog_section(f.read(), a.version)
    if en and en[1]:
        body += f"\n\n{EN_MARKER}\n\n{en[1]}"
    else:
        print(f"В {os.path.basename(a.changelog_en)} нет раздела версии {a.version}: "
              "в английском интерфейсе окно «Что нового» покажет русский текст.", file=sys.stderr)
    sys.stdout.write(body + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
