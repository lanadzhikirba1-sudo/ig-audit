#!/usr/bin/env python3
"""Публикация готового отчёта в content-lens.

    python3 publish_report.py egorkuzminxr --to https://… --token "$AUDIT_UPLOAD_TOKEN"

Отчёт становится доступен владельцу аккаунта по /audit/<handle> под его сессией.
"""
import argparse
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("username")
    ap.add_argument("--to", required=True, help="базовый URL content-lens")
    ap.add_argument("--token", default=os.environ.get("AUDIT_UPLOAD_TOKEN", ""))
    a = ap.parse_args()

    if not a.token:
        print("Нужен --token или AUDIT_UPLOAD_TOKEN в окружении.", file=sys.stderr)
        return 1
    src = ROOT / "data" / a.username.lstrip("@") / "report.html"
    if not src.exists():
        print(f"Нет отчёта: {src}", file=sys.stderr)
        return 1

    url = f"{a.to.rstrip('/')}/api/audit/report/{a.username.lstrip('@').lower()}"
    req = urllib.request.Request(
        url, data=src.read_bytes(), method="PUT",
        headers={"Content-Type": "text/html; charset=utf-8",
                 "x-audit-token": a.token})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print(r.read().decode())
    except urllib.error.HTTPError as e:
        print(f"HTTP {e.code}: {e.read()[:200].decode('utf-8','ignore')}", file=sys.stderr)
        return 1
    print(f"Открыть: {a.to.rstrip('/')}/audit/{a.username.lstrip('@').lower()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
