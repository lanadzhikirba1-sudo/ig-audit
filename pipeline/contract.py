#!/usr/bin/env python3
"""
Адаптер контракта content-lens → ig-audit. Схема описана в ../CONTRACT.md.

Зачем слой: content-lens хранит посты нормализованными под свой интерфейс
(`likes`, `thumb`, `latestComments[].user`), а критерии писались под сырую
схему Apify (`likesCount`, `displayUrl`, `ownerUsername`). Перевод живёт
здесь — один файл, который ломается при смене схемы, вместо четырнадцати
критериев.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SUPPORTED_SCHEMA = 1


class ContractError(RuntimeError):
    pass


# ─────────────────────────────  получение  ───────────────────────────────────

def fetch(base_url: str, handle: str | None = None,
          session_cookie: str | None = None, timeout: int = 60) -> dict:
    """Забирает выгрузку из работающего content-lens."""
    url = base_url.rstrip("/") + "/api/audit/export"
    if handle:
        url += f"?handle={urllib.parse.quote(handle.lstrip('@'))}"
    headers = {"Accept": "application/json"}
    if session_cookie:
        headers["Cookie"] = (session_cookie if "=" in session_cookie
                             else f"cl_session={session_cookie}")
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read()[:300].decode("utf-8", "ignore")
        raise ContractError(f"content-lens вернул HTTP {e.code}: {body}") from e
    except Exception as e:
        raise ContractError(f"Не удалось обратиться к content-lens: {e}") from e


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ─────────────────────────────  преобразование  ──────────────────────────────

def _check(payload: dict) -> None:
    v = payload.get("schema_version")
    if v != SUPPORTED_SCHEMA:
        raise ContractError(
            f"Схема {v!r} не поддерживается, ожидается {SUPPORTED_SCHEMA}. "
            "Обновите адаптер или content-lens — молча считать нельзя."
        )


# content-lens → сырая схема Apify, под которую писались критерии
_POST_FIELDS = {
    "likes": "likesCount",
    "comments": "commentsCount",
    "views": "videoPlayCount",
    "thumb": "displayUrl",
    "format": "productType",
}


def _adapt_post(post: dict, owner: str) -> dict:
    out: dict[str, Any] = dict(post)
    for src, dst in _POST_FIELDS.items():
        if src in post:
            out[dst] = post[src]
    out["ownerUsername"] = owner
    out["latestComments"] = [
        {"ownerUsername": c.get("user"), "text": c.get("text"),
         "timestamp": c.get("ts")}
        for c in post.get("latestComments") or []
    ]
    return out


def adapt(payload: dict) -> dict:
    """Приводит выгрузку к виду, который едят facts.run() и остальные слои."""
    _check(payload)
    owner = (payload.get("username") or "").lower()
    profile = dict(payload.get("profile") or {})
    profile.setdefault("username", owner)
    posts = [_adapt_post(p, owner) for p in payload.get("posts") or []]
    posts.sort(key=lambda p: p.get("timestamp") or "", reverse=True)

    return {
        "username": owner,
        "collected_at": payload.get("collected_at"),
        "profile": profile,
        "posts": posts,
        "highlights": payload.get("highlights") or [],
        "products": payload.get("products") or [],
        "landing": payload.get("landing"),
        "sources": payload.get("sources") or {},
        "notes": _notes(payload, profile),
    }


def _notes(payload: dict, profile: dict) -> list[str]:
    """Честные оговорки, которые должны доехать до отчёта."""
    notes = []
    if not payload.get("highlights"):
        count = profile.get("highlightReelCount")
        notes.append(
            "Названия актуальных недоступны: профильный актор отдаёт только их "
            f"количество{f' ({count})' if count else ''}. Критерии блока 5 "
            "не оцениваются — см. CONTRACT.md."
        )
    if not payload.get("landing"):
        notes.append("Лендинг не разобран — критерии блока 4 ограничены шапкой.")
    if not payload.get("products"):
        notes.append("Продукты не определены — нужен паспорт блога.")
    return notes
