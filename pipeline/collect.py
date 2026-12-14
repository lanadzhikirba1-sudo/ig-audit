#!/usr/bin/env python3
"""
Сборщик исходных данных для аудита — шаги 1, 1a и 2 пайплайна из спеки.

На выходе один `context.json` на аккаунт, который едят все остальные слои.

ПЛАТНЫЕ операции (Apify) требуют явного флага `--allow-paid`. Без него
сборщик работает только на уже скачанных данных и свободных источниках.
Это не паранойя: каждый прогон актора тратит compute units, а на отладке
пайплайна прогонов бывает много.

Источники профиля и актуальных — сменные, потому что ни один не идеален:

  manual   бесплатно, но руками            (--profile-from file.json)
  apify    деньги, актуальные под вопросом (--fetch-profile)
  browser  бесплатно, но интерактивно      (снимок из браузера в JSON)

Проверено 01.10.2026: обычный HTTP-запрос к instagram.com возвращает
JS-оболочку без единого поля профиля, поэтому четвёртого варианта нет.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APIFY_BASE = "https://api.apify.com/v2"
POLL_SECONDS = 5
#: Расшифровка трёх десятков роликов идёт дольше обычного скрейпа: whisper
#: качает и обрабатывает каждое видео. На 27 роликах актор не уложился
#: в десять минут и очередь ушла к запасному (проверено 21.10.2026).
MAX_WAIT_SECONDS = 1500
#: Сколько ждать свободной памяти Apify перед запуском актора.
MAX_START_WAIT_SECONDS = 600
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


class CollectError(RuntimeError):
    pass


# ────────────────────────────────  токен  ────────────────────────────────────

def load_token(explicit_env_path: Path | None = None) -> str:
    """APIFY_API_TOKEN из окружения или из .env. Значение никуда не печатаем."""
    token = os.environ.get("APIFY_API_TOKEN", "").strip()
    if token:
        return token
    candidates = [explicit_env_path] if explicit_env_path else []
    candidates += [
        ROOT / ".env",
        ROOT.parent / "instagram-sales-workspace" / ".env",
    ]
    for path in candidates:
        if path and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("APIFY_API_TOKEN="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if val:
                        return val
    raise CollectError(
        "APIFY_API_TOKEN не найден. Положите его в ig-audit/.env или "
        "экспортируйте в окружение. В чат токен не передавайте."
    )


# ─────────────────────────────────  Apify  ───────────────────────────────────

def _api(method: str, path: str, token: str, body: dict | None = None) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"{APIFY_BASE}{path}", data=data, method=method,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise CollectError(
            f"Apify {method} {path} → HTTP {e.code}: {e.read()[:300].decode('utf-8', 'ignore')}"
        ) from e


def run_actor(actor: str, actor_input: dict, token: str) -> list[dict]:
    """Запускает актор, ждёт завершения, возвращает элементы датасета."""
    slug = actor.replace("/", "~")
    # Память аккаунта Apify (64 ГБ) занята параллельными проверками — запуск
    # не сбой, а очередь: ждём, пока освободится (01.11.2026).
    started = time.time()
    while True:
        try:
            run = _api("POST", f"/acts/{slug}/runs", token, actor_input)["data"]
            break
        except CollectError as e:
            if ("memory" not in str(e).lower()
                    or time.time() - started > MAX_START_WAIT_SECONDS):
                raise
            time.sleep(15)
    run_id, dataset_id = run["id"], run["defaultDatasetId"]
    print(f"    запуск {run_id}…", end="", flush=True)

    waited = 0
    while waited < MAX_WAIT_SECONDS:
        time.sleep(POLL_SECONDS)
        waited += POLL_SECONDS
        status = _api("GET", f"/actor-runs/{run_id}", token)["data"]["status"]
        print(".", end="", flush=True)
        if status in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            print(f" {status}")
            if status != "SUCCEEDED":
                raise CollectError(f"Актор завершился со статусом {status}")
            break
    else:
        raise CollectError(f"Актор не завершился за {MAX_WAIT_SECONDS} с")

    req = urllib.request.Request(
        f"{APIFY_BASE}/datasets/{dataset_id}/items?clean=true&format=json",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def fetch_posts(username: str, limit: int, token: str) -> list[dict]:
    return run_actor("apify/instagram-scraper", {
        "directUrls": [f"https://www.instagram.com/{username}/"],
        "resultsType": "posts",
        "resultsLimit": limit,
    }, token)


def fetch_profile(username: str, token: str) -> dict:
    items = run_actor("apify/instagram-profile-scraper", {
        "usernames": [username],
    }, token)
    if not items:
        raise CollectError("Профильный актор вернул пустой результат")
    return items[0]


# ──────────────────────────────  свободные  ──────────────────────────────────

def resolve_url(url: str, max_hops: int = 5) -> str:
    """Разворачивает редиректы, возвращает конечный URL."""
    current = url
    for _ in range(max_hops):
        req = urllib.request.Request(current, headers={"User-Agent": UA},
                                     method="HEAD")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                final = r.geturl()
        except urllib.error.HTTPError as e:
            final = e.geturl() if hasattr(e, "geturl") else current
        except Exception:
            return current
        if final == current:
            return current
        current = final
    return current


_TAG = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_ANY_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\n{3,}")


def fetch_landing(url: str, max_chars: int = 40_000) -> dict:
    """Текст лендинга и количество ссылок — для блока 4 и паспорта."""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept-Language": "ru,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            raw = r.read()
            final_url = r.geturl()
    except Exception as e:
        return {"url": url, "ok": False, "error": f"{type(e).__name__}: {e}"}

    html = raw.decode("utf-8", "ignore")
    hrefs = re.findall(r"<a\s[^>]*href=[\"']([^\"']+)", html, re.I)
    destinations = _unique_destinations(hrefs)
    text = _ANY_TAG.sub("\n", _TAG.sub(" ", html))
    text = _WS.sub("\n\n", re.sub(r"[ \t]+", " ", text)).strip()
    return {
        "url": url,
        "final_url": final_url,
        "ok": True,
        "anchors_total": len(hrefs),
        "links_count": len(destinations),
        "destinations": destinations,
        "text": text[:max_chars],
        "truncated": len(text) > max_chars,
    }


_SKIP_SCHEMES = ("javascript:", "data:", "about:")


def _unique_destinations(hrefs: list[str]) -> list[str]:
    """Уникальные точки выхода со страницы.

    Критерий 4.4 спрашивает про конкурирующие следующие шаги, а не про
    количество тегов `<a>`. Внутренние якоря (`#price`, `#next`) — это
    навигация по одной странице, а не выбор, который делает посетитель.
    Проверено на живом лендинге: 24 якоря → 3 реальных назначения.
    """
    seen: list[str] = []
    for h in hrefs:
        h = h.strip()
        if not h or h.startswith("#"):
            continue
        if h.lower().startswith(_SKIP_SCHEMES):
            continue
        h = h.split("#", 1)[0].rstrip("/")
        if h and h not in seen:
            seen.append(h)
    return seen


def download_media(posts: list[dict], out_dir: Path, limit: int = 12) -> list[dict]:
    """Шаг 1a: качаем превью СРАЗУ.

    Ссылки Apify на медиа подписаны и живут часы-сутки — отложенное
    скачивание не выполнится (спека, раздел 2).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for i, p in enumerate(posts[:limit]):
        url = p.get("displayUrl")
        if not url:
            continue
        dest = out_dir / f"{i:02d}_{p.get('shortCode', i)}.jpg"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                dest.write_bytes(r.read())
            saved.append({"index": i, "shortCode": p.get("shortCode"),
                          "file": str(dest.relative_to(ROOT))})
        except Exception as e:
            saved.append({"index": i, "shortCode": p.get("shortCode"),
                          "error": f"{type(e).__name__}"})
    return saved


# ────────────────────────────────  сборка  ───────────────────────────────────

@dataclass
class Context:
    username: str
    collected_at: str
    profile: dict
    highlights: list[str]
    posts_file: str
    posts_count: int
    media: list[dict]
    landing: dict | None
    products: list[str]
    sources: dict

    def write(self, path: Path) -> None:
        path.write_text(
            json.dumps(self.__dict__, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


def _normalize_profile(raw: dict) -> tuple[dict, list[str]]:
    """Приводит ответ профильного актора к полям, которые ждёт facts.py."""
    # Названия ссылок сохраняются отдельным полем: критерий 4.3 оценивает
    # именно подпись рядом со ссылкой, а не адрес. Актор отдаёт её в `title`,
    # и прежний нормализатор её выбрасывал — оценивать было нечего.
    raw_links = raw.get("externalUrls") or []
    named: list[dict] = []
    if isinstance(raw_links, list) and raw_links and isinstance(raw_links[0], dict):
        for l in raw_links:
            if l.get("url"):
                named.append({"url": l["url"], "title": (l.get("title") or "").strip()})
    elif raw.get("externalUrl"):
        named = [{"url": raw["externalUrl"], "title": ""}]
    links = [l["url"] for l in named]

    highlights = []
    for h in raw.get("highlightReels") or raw.get("highlights") or []:
        title = h.get("title") if isinstance(h, dict) else str(h)
        if title:
            highlights.append(title)

    profile = {
        "username": raw.get("username"),
        "fullName": raw.get("fullName"),
        "biography": raw.get("biography"),
        "followersCount": raw.get("followersCount"),
        "followsCount": raw.get("followsCount"),
        "postsCount": raw.get("postsCount"),
        "verified": raw.get("verified", False),
        "externalUrls": links,
        "externalLinks": named,
        "businessEmail": raw.get("businessEmail"),
        "businessPhoneNumber": raw.get("businessPhoneNumber"),
        "businessCategoryName": raw.get("businessCategoryName"),
    }
    return profile, highlights


def collect(username: str, *, posts_from: Path | None, profile_from: Path | None,
            allow_paid: bool, limit: int, skip_landing: bool,
            skip_media: bool) -> Context:
    out_dir = DATA / username
    out_dir.mkdir(parents=True, exist_ok=True)
    sources: dict[str, str] = {}
    token: str | None = None

    def need_token() -> str:
        nonlocal token
        if token is None:
            token = load_token()
        return token

    # ── посты ────────────────────────────────────────────────────────────
    if posts_from:
        posts = json.loads(posts_from.read_text(encoding="utf-8"))
        sources["posts"] = f"файл: {posts_from}"
        print(f"[посты]    из файла: {len(posts)} записей")
    else:
        if not allow_paid:
            raise CollectError(
                "Сбор постов идёт через Apify и стоит денег. Добавьте "
                "--allow-paid либо укажите --posts-from с готовым датасетом."
            )
        print(f"[посты]    Apify, лимит {limit}")
        posts = fetch_posts(username, limit, need_token())
        sources["posts"] = f"apify/instagram-scraper, limit={limit}"

    posts.sort(key=lambda p: p.get("timestamp") or "", reverse=True)
    posts = posts[:limit]
    posts_file = out_dir / "posts.json"
    posts_file.write_text(json.dumps(posts, ensure_ascii=False), encoding="utf-8")

    # ── профиль и актуальные ─────────────────────────────────────────────
    if profile_from:
        blob = json.loads(profile_from.read_text(encoding="utf-8"))
        if "profile" in blob:                      # снимок браузера / ручной
            profile = blob["profile"]
            highlights = blob.get("highlights", [])
            products = blob.get("products", [])
        else:                                      # сырой ответ актора
            profile, highlights = _normalize_profile(blob)
            products = []
        sources["profile"] = f"файл: {profile_from}"
        print(f"[профиль]  из файла, актуальных: {len(highlights)}")
    elif allow_paid:
        print("[профиль]  Apify instagram-profile-scraper")
        raw = fetch_profile(username, need_token())
        (out_dir / "profile_raw.json").write_text(
            json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        profile, highlights = _normalize_profile(raw)
        products = []
        sources["profile"] = "apify/instagram-profile-scraper"
        if not highlights:
            print("           ⚠ актуальные актор не вернул — блок 5 "
                  "деградирует по правилу раздела 2 спеки")
    else:
        raise CollectError(
            "Нет источника профиля. Укажите --profile-from, либо --allow-paid "
            "для профильного актора Apify. Обычный HTTP к instagram.com "
            "полей профиля не отдаёт — проверено."
        )

    # ── медиа: сразу, пока ссылки живы ───────────────────────────────────
    media = []
    if not skip_media:
        media = download_media(posts, out_dir / "media")
        ok = sum(1 for m in media if "file" in m)
        print(f"[медиа]    скачано {ok} из {len(media)}")

    # ── лендинг ──────────────────────────────────────────────────────────
    landing = None
    if not skip_landing and profile.get("externalUrls"):
        first = profile["externalUrls"][0]
        final = resolve_url(first)
        landing = fetch_landing(final)
        status = "ok" if landing.get("ok") else landing.get("error")
        print(f"[лендинг]  {final} → {status}"
              + (f", ссылок {landing['links_count']}" if landing.get("ok") else ""))
        sources["landing"] = final

    ctx = Context(
        username=username,
        collected_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        profile=profile,
        highlights=highlights,
        posts_file=str(posts_file.relative_to(ROOT)),
        posts_count=len(posts),
        media=media,
        landing=landing,
        products=products,
        sources=sources,
    )
    ctx.write(out_dir / "context.json")
    return ctx


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("username")
    ap.add_argument("--posts-from", type=Path, help="готовый датасет Apify")
    ap.add_argument("--profile-from", type=Path,
                    help="JSON профиля: снимок браузера или ответ актора")
    ap.add_argument("--allow-paid", action="store_true",
                    help="разрешить платные вызовы Apify")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--skip-landing", action="store_true")
    ap.add_argument("--skip-media", action="store_true")
    args = ap.parse_args()

    try:
        ctx = collect(
            args.username.lstrip("@"),
            posts_from=args.posts_from,
            profile_from=args.profile_from,
            allow_paid=args.allow_paid,
            limit=args.limit,
            skip_landing=args.skip_landing,
            skip_media=args.skip_media,
        )
    except CollectError as e:
        print(f"\nОшибка: {e}", file=sys.stderr)
        return 1

    print(f"\nГотово: {DATA / ctx.username / 'context.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())



#: Закреплённые публикации текущим сбором **не определяются**.
#: Проверено 23.10.2026 на двух аккаунтах: поле `isPinned` актор отдаёт
#: `false` у всех публикаций, `latestPosts` в профиле пуст, а порядок выдачи
#: не хронологический и закреп по нему не вычисляется — у @goar_bagdasarova
#: порядок нарушен в 14 местах из 29.
#:
#: Раз признака нет, отчёт обязан говорить «не определено», а не выдавать
#: догадку: «в закреплённых нет прогрева» — утверждение о блоге, которого
#: мы не делали.
PINNED_DETECTABLE = False
