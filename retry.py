#!/usr/bin/env python3
"""Перезапустить проверку, которая не прошла.

Клиенту при сбое пишется «занимает больше времени», Лане — причина и лог
(решение Ланы, 09.11.2026). Когда причина устранена:

    python3 retry.py <ник>        на машине Fly: flyctl ssh console

Проверка встаёт в очередь с чатами клиента, собранное повторно не
оплачивается, отчёт придёт туда, где его ждут.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("python3 retry.py <ник>")
    port = int(os.environ.get("PORT", "8080"))
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/admin/retry",
        data=json.dumps({"username": sys.argv[1]}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        print(json.loads(r.read())["result"])


if __name__ == "__main__":
    main()
