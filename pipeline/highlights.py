#!/usr/bin/env python3
"""
Сбор актуальных (highlights). Закрывает блок 5 спеки.

Почему отдельным модулем, а не в content-lens: актуальные нужны только
аудиту, интерфейс content-lens их не показывает. Добавлять платный актор
в продакшен ради функции, которой там нет, незачем — контракт и так
оставляет поле `highlights` пустым, а заполняет его этот слой.

Акторы community, не Anthropic и не Apify-официальные. У лидеров по
использованию доля успешных прогонов порядка 50%, поэтому:
  * актор задаётся параметром, не захардкожен;
  * список запасных перебирается по очереди;
  * пустой результат — это `[]` и честная пометка, а не исключение.

Проверено 04.10.2026: `seemuapps/instagram-highlights-scraper` отдаёт
`title`, `coverUrl`, `mediaCount` и `stories[]` с прямыми ссылками на
медиа, свайп-ссылками и упоминаниями. Логин не требуется.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

APIFY_BASE = "https://api.apify.com/v2"
POLL_SECONDS = 5
MAX_WAIT_SECONDS = 420

# Порядок перебора. Первый — лидер по числу пользователей на 04.10.2026.
DEFAULT_ACTORS = (
    "seemuapps/instagram-highlights-scraper",
    "data-slayer/instagram-highlights-scraper",
    "datavoyantlab/instagram-highlights-scraper-api-by-url",
)


class HighlightsError(RuntimeError):
    pass


def _api(method: str, path: str, token: str, body: dict | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{APIFY_BASE}{path}", data=data, method=method,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def _run(actor: str, actor_input: dict, token: str) -> list[dict]:
    slug = actor.replace("/", "~")
    run = _api("POST", f"/acts/{slug}/runs", token, actor_input)["data"]
    run_id, dataset_id = run["id"], run["defaultDatasetId"]

    waited = 0
    while waited < MAX_WAIT_SECONDS:
        time.sleep(POLL_SECONDS)
        waited += POLL_SECONDS
        status = _api("GET", f"/actor-runs/{run_id}", token)["data"]["status"]
        if status in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            if status != "SUCCEEDED":
                raise HighlightsError(f"{actor}: статус {status}")
            break
    else:
        raise HighlightsError(f"{actor}: не завершился за {MAX_WAIT_SECONDS} с")

    req = urllib.request.Request(
        f"{APIFY_BASE}/datasets/{dataset_id}/items?clean=true&format=json",
        headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


# ──────────────────────────────  нормализация  ───────────────────────────────

def _story(s: dict) -> dict:
    return {
        "id": str(s.get("id") or ""),
        "type": "video" if (s.get("mediaType") == "video" or s.get("videoUrl"))
                else "image",
        "image_url": s.get("imageUrl") or s.get("displayUrl"),
        "video_url": s.get("videoUrl"),
        "timestamp": s.get("timestamp"),
        # Свайп-ссылки — бонус к блоку 4: это точки выхода из актуального.
        "links": [l for l in (s.get("links") or []) if l],
        "mentions": s.get("mentions") or [],
    }


def normalize(items: list[dict]) -> list[dict]:
    """Приводит ответ любого актора к одной форме."""
    out = []
    for it in items:
        title = (it.get("title") or it.get("name") or "").strip()
        if not title:
            continue
        stories = [_story(s) for s in (it.get("stories") or it.get("items") or [])]
        out.append({
            "id": str(it.get("highlightId") or it.get("id") or ""),
            "title": title,
            "cover_url": it.get("coverUrl") or it.get("cover"),
            "media_count": it.get("mediaCount") or len(stories),
            "stories": stories,
            "last_timestamp": max((s["timestamp"] for s in stories
                                   if s.get("timestamp")), default=None),
        })
    return out


# ────────────────────────────────  сбор  ─────────────────────────────────────

def fetch(username: str, token: str, actors: tuple[str, ...] = DEFAULT_ACTORS,
          max_highlights: int = 0) -> tuple[list[dict], dict]:
    """Перебирает акторы, пока один не отдаст результат.

    Возвращает (актуальные, отчёт о попытках). Пустой список — валидный
    исход: у аккаунта может не быть актуальных вовсе.
    """
    attempts = []
    for actor in actors:
        try:
            items = _run(actor, {"usernames": [username],
                                 "maxHighlightsPerUser": max_highlights}, token)
            norm = normalize(items)
            attempts.append({"actor": actor, "ok": True, "items": len(norm)})
            if norm:
                return norm, {"used": actor, "attempts": attempts}
        except (HighlightsError, urllib.error.HTTPError, OSError) as e:
            attempts.append({"actor": actor, "ok": False,
                             "error": f"{type(e).__name__}: {e}"})
    return [], {"used": None, "attempts": attempts}


def titles(highlights: list[dict]) -> list[str]:
    """Только названия — то, что едят критерии 5.1, 5.2, 5.3, 5.5."""
    return [h["title"] for h in highlights if h.get("title")]


def swipe_links(highlights: list[dict]) -> list[str]:
    """Уникальные свайп-ссылки из всех историй — точки выхода для блока 4."""
    seen: list[str] = []
    for h in highlights:
        for s in h.get("stories") or []:
            for l in s.get("links") or []:
                if l not in seen:
                    seen.append(l)
    return seen
