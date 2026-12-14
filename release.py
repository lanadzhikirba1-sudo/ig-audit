#!/usr/bin/env python3
"""Отдать пользователю отчёт, придержанный сервером.

Сервер не отправляет отчёт, если прочитаны не все материалы, и пишет Лане
(решение Ланы, 29.10.2026). Решение отправить — за ней:

    python3 release.py <ник>        на машине Fly: flyctl ssh console

Отметка done.json открывает отчёт на сайте, бот присылает «Отчёт готов»
в чаты, откуда его запросили.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import tgbot

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR") or ROOT / "data")


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("python3 release.py <ник>")
    nick = sys.argv[1].lstrip("@").lower()
    held = DATA / nick / "held.json"
    if not held.exists():
        sys.exit(f"@{nick}: придержанного отчёта нет")
    h = json.loads(held.read_text(encoding="utf-8"))
    (DATA / nick / "done.json").write_text(json.dumps({"at": time.time()}),
                                           encoding="utf-8")
    held.unlink()
    chats = [int(c) for c in h.get("chats") or []]
    msgs = {int(c): m for c, m in (h.get("msgs") or {}).items()}
    tgbot.notify(chats, nick, True, None, msgs)
    print(f"@{nick}: отчёт открыт, отправлен в чаты {chats}")


if __name__ == "__main__":
    main()
