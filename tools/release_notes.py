#!/usr/bin/env python3
"""
Описание релиза из CHANGELOG.md: печатает раздел «## [X.Y.Z] — дата» без заголовка.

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
    sys.stdout.write(body + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
