#!/usr/bin/env python3
"""
Слой «медиа → текст → выводы». Закрывает блоки 6 (кейсы) и 9 (визуал).

Что делает:
    1. Берёт из контракта слайды каруселей и превью сетки.
    2. Качает их НЕМЕДЛЕННО — ссылки Instagram подписаны и живут часы-сутки.
    3. Сетку склеивает в один коллаж 4×3: один запрос вместо двенадцати,
       и модель видит ровно то, что видит человек, открывший профиль.
    4. Отправляет в Claude со строгой схемой ответа.
    5. Переводит ответ в критерии спеки.

Почему структурированный вывод, а не свободный текст: критерии блока 6
считаются по доле кейсов, содержащих признак. Доля из прозы не извлекается
надёжно, а из JSON — тривиально.

Видео не разбирается: для кадров нужен ffmpeg, которого в системе нет.
Обложки видео (`poster`) разбираются как обычные картинки — для блока 9
этого достаточно.

Зависимости: `anthropic`, `Pillow`. Ставить в venv внутри ig-audit/.
"""
from __future__ import annotations

import base64
import io
import json
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .facts import Finding, _ev, _fix, _skip
from .llm import DEFAULT_MODEL, LLMError, ask as _ask, client as _client

# Имя сохранено ради обратной совместимости вызовов.
VisionError = LLMError

ROOT = Path(__file__).resolve().parent.parent
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")

GRID_TILES = 12
MAX_CAROUSELS = 10
MAX_SLIDES_PER_POST = 8


# ───────────────────────────────  загрузка  ──────────────────────────────────

def download(url: str, timeout: int = 40) -> bytes | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def _b64(raw: bytes) -> str:
    return base64.standard_b64encode(raw).decode()


def _media_type(raw: bytes) -> str:
    """Формат по содержимому. Instagram отдаёт и JPEG, и WebP, и PNG;
    неверная пометка — отказ всего запроса (@shpaeri, 27.10.2026)."""
    if raw[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return "image/jpeg"


def _img_block(raw: bytes, media_type: str | None = None) -> dict:
    return {"type": "image",
            "source": {"type": "base64",
                       "media_type": media_type or _media_type(raw),
                       "data": _b64(raw)}}


# ────────────────────────────────  цели  ─────────────────────────────────────

@dataclass
class Carousel:
    post_id: str
    url: str | None
    caption: str
    slides: list[bytes] = field(default_factory=list)
    missing: int = 0


def collect_grid(posts: list[dict], tiles: int = GRID_TILES) -> bytes | None:
    """Склеивает первые N превью в один коллаж. Нужен Pillow."""
    from PIL import Image

    imgs = []
    for p in posts[:tiles]:
        url = p.get("thumb") or p.get("displayUrl")
        if not url:
            continue
        raw = download(url)
        if raw:
            try:
                imgs.append(Image.open(io.BytesIO(raw)).convert("RGB"))
            except Exception:
                pass
    if not imgs:
        return None

    tile, cols = 300, 4
    rows = (len(imgs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tile, rows * tile), (255, 255, 255))
    for i, im in enumerate(imgs):
        sheet.paste(im.resize((tile, tile)), ((i % cols) * tile, (i // cols) * tile))
    buf = io.BytesIO()
    sheet.save(buf, format="JPEG", quality=88)
    return buf.getvalue()


def _slide_urls(post: dict) -> list[str]:
    urls = []
    for m in post.get("media") or []:
        if m.get("type") == "image" and m.get("url"):
            urls.append(m["url"])
        elif m.get("poster"):
            urls.append(m["poster"])
    if not urls:                      # сырая схема Apify
        urls = [u for u in (post.get("images") or []) if isinstance(u, str)]
    return urls


def collect_carousels(posts: list[dict], limit: int = MAX_CAROUSELS) -> list[Carousel]:
    """Слайды каруселей — там, где у экспертных блогов живут кейсы."""
    out: list[Carousel] = []
    for p in posts:
        if len(out) >= limit:
            break
        urls = _slide_urls(p)
        if len(urls) < 2:             # не карусель
            continue
        car = Carousel(post_id=str(p.get("id") or p.get("shortCode")),
                       url=p.get("url"), caption=(p.get("caption") or "").strip())
        for u in urls[:MAX_SLIDES_PER_POST]:
            raw = download(u)
            if raw:
                car.slides.append(raw)
            else:
                car.missing += 1
        if car.slides:
            out.append(car)
    return out


# ────────────────────────────────  модель  ───────────────────────────────────

CASE_SCHEMA = {
    "type": "object",
    "properties": {
        "is_case": {"type": "boolean"},
        "point_a": {"type": "boolean"},
        "path": {"type": "boolean"},
        "point_b": {"type": "boolean"},
        "measurable": {"type": "boolean"},
        "proof": {"type": "boolean"},
        "conclusion": {"type": "boolean"},
        "quote": {"type": "string"},
    },
    "required": ["is_case", "point_a", "path", "point_b", "measurable",
                 "proof", "conclusion", "quote"],
    "additionalProperties": False,
}

CASE_PROMPT = """Перед тобой слайды одной карусели из Instagram и подпись к ней.

Определи, является ли это кейсом клиента, и если да — что в нём есть.

is_case      — это разбор клиентского результата, а не общий экспертный пост
point_a      — названа исходная ситуация клиента до работы
path         — сказано, что делали и за счёт чего пришли к результату
point_b      — назван результат
measurable   — результат выражен проверяемо (срок, число, наблюдаемое изменение)
proof        — есть визуальное подтверждение: скрин переписки, фото, до/после, цифры
conclusion   — в конце есть вывод, обобщающий опыт и усиливающий экспертность
quote        — дословная цитата из текста на слайдах или из подписи, подтверждающая
               твой вывод. Если текста нет — пустая строка, и тогда is_case = false

Отвечай только по тому, что видишь. Не додумывай.

Подпись к публикации:
"""

GRID_SCHEMA = {
    "type": "object",
    "properties": {
        "unified_concept": {"type": "integer"},
        "fonts_unified": {"type": "integer"},
        "brand_elements": {"type": "integer"},
        "fits_audience": {"type": "integer"},
        "notes": {"type": "string"},
    },
    "required": ["unified_concept", "fonts_unified", "brand_elements",
                 "fits_audience", "notes"],
    "additionalProperties": False,
}

GRID_PROMPT = """Перед тобой сетка профиля Instagram — 12 последних публикаций
коллажем, слева направо сверху вниз. Это то, что видит человек, открывший профиль.

Оцени каждый пункт по шкале 0, 1, 2.

unified_concept — единая визуальная концепция
   0 сетка выглядит случайной · 1 частичное единство · 2 узнаваемая система
fonts_unified — единство шрифтов в текстовых плашках
   0 заметно разные гарнитуры · 1 близкие · 2 единые
   Если текста на обложках нет совсем — ставь 1 и скажи об этом в notes
brand_elements — узнаваемые фирменные элементы: плашка, рамка, подпись, паттерн
   0 нет · 1 есть, но непоследовательно · 2 есть и повторяется системно
fits_audience — соответствует ли визуал заявленной аудитории
   0 противоречит · 1 нейтрален · 2 соответствует

notes — две-три фразы: что именно видно. Опиши наблюдаемое, без оценок вкуса.

Заявленная аудитория и позиционирование:
"""


# ────────────────────────────────  анализ  ───────────────────────────────────

def analyze_cases(carousels: list[Carousel], model: str = DEFAULT_MODEL,
                  client=None) -> list[dict]:
    client = client or _client()
    out = []
    for car in carousels:
        blocks: list[dict] = [_img_block(s) for s in car.slides]
        blocks.append({"type": "text",
                       "text": CASE_PROMPT + (car.caption[:1500] or "(нет подписи)")})
        try:
            res = _ask(client, model, blocks, CASE_SCHEMA)
        except Exception as e:
            res = {"is_case": False, "error": f"{type(e).__name__}: {e}"}
        res["post_id"] = car.post_id
        res["url"] = car.url
        out.append(res)
    return out


def analyze_grid(grid: bytes, audience_note: str, model: str = DEFAULT_MODEL,
                 client=None) -> dict:
    client = client or _client()
    blocks = [_img_block(grid),
              {"type": "text", "text": GRID_PROMPT + (audience_note or "не определена")}]
    return _ask(client, model, blocks, GRID_SCHEMA)


# ─────────────────────────────  критерии  ────────────────────────────────────

def _share(cases: list[dict], key: str) -> float:
    if not cases:
        return 0.0
    return sum(1 for c in cases if c.get(key)) / len(cases) * 100


def _by_share(cid: str, title: str, cases: list[dict], key: str,
              extra: str = "") -> Finding:
    pct = _share(cases, key)
    score = 2 if pct > 70 else (1 if pct >= 30 else 0)
    return Finding(
        cid, 6, title, score, 0.8, source="judgement",
        evidence=[_ev("metric", "share_pct", round(pct, 1)),
                  _ev("sample", "quotes",
                      [c.get("quote", "")[:160] for c in cases
                       if c.get(key) and c.get("quote")][:3])],
        rationale=f"Признак есть в {pct:.0f}% разобранных кейсов ({len(cases)} шт.){extra}",
        fix=_fix(cid),
    )


def block6(cases_raw: list[dict]) -> list[Finding]:
    """Блок 6 «Кейсы и доверие» — по доле кейсов, содержащих признак."""
    cases = [c for c in cases_raw if c.get("is_case")]
    if not cases:
        reason = ("Среди разобранных каруселей кейсов не найдено. "
                  "По спеке это ноль по всему блоку и автоматический "
                  "топ-приоритет — но ноль ставит слой приоритизации, "
                  "а не этот.")
        return [_skip(c, 6, t, reason) for c, t in (
            ("6.1", "Кейсы показывают точку А"),
            ("6.2", "Показан путь к результату"),
            ("6.3", "Есть точка Б"),
            ("6.4", "Есть подтверждения"),
            ("6.5", "Есть вывод, усиливающий экспертность"))]

    f63 = _by_share("6.3", "Есть точка Б", cases, "point_b")
    if f63.score == 2 and _share(cases, "measurable") <= 70:
        f63.score = 1
        f63.rationale += ". Результат назван, но проверяемо выражен реже чем в 70%"

    return [
        _by_share("6.1", "Кейсы показывают точку А", cases, "point_a"),
        _by_share("6.2", "Показан путь к результату", cases, "path"),
        f63,
        _by_share("6.4", "Есть подтверждения", cases, "proof"),
        _by_share("6.5", "Есть вывод, усиливающий экспертность", cases, "conclusion"),
    ]


def block9(grid_result: dict) -> list[Finding]:
    """Блок 9: три критерия от модели. 9.2 (палитра) считается в palette.py."""
    notes = grid_result.get("notes", "")
    spec = [("9.1", "Единая визуальная концепция", "unified_concept", 0.8),
            ("9.3", "Единство шрифтов", "fonts_unified", 0.6),
            ("9.4", "Узнаваемые фирменные элементы", "brand_elements", 0.7),
            ("9.5", "Визуал соответствует ЦА", "fits_audience", 0.5)]
    out = []
    for cid, title, key, conf in spec:
        score = grid_result.get(key)
        if score is None:
            out.append(_skip(cid, 9, title, "Модель не вернула оценку."))
            continue
        out.append(Finding(
            cid, 9, title, int(score), conf, source="judgement",
            evidence=[_ev("note", "grid_observation", notes[:300])],
            rationale=(notes[:200] or "Оценка по коллажу сетки.")
            + ("  Критерий субъективен по определению — из топ-приоритетов исключён."
               if cid == "9.5" else ""),
            fix=_fix(cid),
        ))
    return out


def run(ctx: dict, model: str = DEFAULT_MODEL, limit: int = MAX_CAROUSELS,
        client=None) -> tuple[list[Finding], dict]:
    """Полный проход слоя. Возвращает критерии и сырой разбор для отчёта."""
    posts = ctx.get("posts") or []
    client = client or _client()

    carousels = collect_carousels(posts, limit)
    cases_raw = analyze_cases(carousels, model, client) if carousels else []

    grid = collect_grid(posts)
    audience = (ctx.get("profile") or {}).get("biography") or ""
    grid_res = analyze_grid(grid, audience, model, client) if grid else {}

    hl_raw = []
    if ctx.get("highlights"):
        hl_raw = analyze_highlights(ctx["highlights"], model, client)

    findings = block6(cases_raw)
    findings.append(criterion_5_4(hl_raw) if hl_raw else
                    _skip("5.4", 5, "Наполнение продуктовых актуальных",
                          "Актуальные не собраны — см. --with-highlights."))
    findings += (block9(grid_res) if grid_res else
                 [_skip(c, 9, t, "Превью сетки не скачались — ссылки истекли.")
                  for c, t in (("9.1", "Единая визуальная концепция"),
                               ("9.3", "Единство шрифтов"),
                               ("9.4", "Узнаваемые фирменные элементы"),
                               ("9.5", "Визуал соответствует ЦА"))])

    raw = {"highlights_analyzed": len(hl_raw),
           "highlights": hl_raw,
           "carousels_analyzed": len(carousels),
           "cases_found": sum(1 for c in cases_raw if c.get("is_case")),
           "slides_missing": sum(c.missing for c in carousels),
           "cases": cases_raw, "grid": grid_res}
    return findings, raw

# ─────────────────────  5.4: содержимое актуальных  ──────────────────────────

HIGHLIGHT_SCHEMA = {
    "type": "object",
    "properties": {
        "for_whom": {"type": "boolean"},
        "result": {"type": "boolean"},
        "program": {"type": "boolean"},
        "price": {"type": "boolean"},
        "cta": {"type": "boolean"},
        "is_product": {"type": "boolean"},
        "quote": {"type": "string"},
    },
    "required": ["for_whom", "result", "program", "price", "cta",
                 "is_product", "quote"],
    "additionalProperties": False,
}

HIGHLIGHT_PROMPT = """Перед тобой кадры одного «актуального» из Instagram —
подряд, как их листает посетитель профиля. Название актуального указано ниже.

Сначала реши, продуктовое ли это актуальное: рассказывает ли оно о платной
услуге или продукте. Если это «обо мне», отзывы или личное — is_product = false,
остальные поля false.

Для продуктового отметь, что в нём есть:
for_whom — сказано, кому подходит
result   — назван результат, который человек получит
program  — описано, что внутри: этапы, формат, длительность, состав
price    — названа цена или сказано, где её узнать
cta      — есть призыв к действию: записаться, написать, перейти

quote — дословная цитата с кадров, подтверждающая твой вывод. Текста нет —
пустая строка, и тогда все поля false.

Отвечай только по тому, что видно на кадрах. Не додумывай.

Название актуального: """


def analyze_highlights(highlights: list[dict], model: str = DEFAULT_MODEL,
                       client=None, max_frames: int = 10) -> list[dict]:
    """Читает кадры актуальных. Видео берётся по обложке — ffmpeg не нужен."""
    client = client or _client()
    out = []
    for h in highlights:
        frames = []
        for st in (h.get("stories") or [])[:max_frames]:
            url = st.get("image_url")      # у видео это кадр-превью
            if not url:
                continue
            raw = download(url)
            if raw:
                frames.append(raw)
        if not frames:
            out.append({"title": h.get("title"), "is_product": False,
                        "error": "кадры не скачались"})
            continue
        blocks = [_img_block(f) for f in frames]
        blocks.append({"type": "text",
                       "text": HIGHLIGHT_PROMPT + (h.get("title") or "—")})
        try:
            res = _ask(client, model, blocks, HIGHLIGHT_SCHEMA)
        except Exception as e:
            res = {"is_product": False, "error": f"{type(e).__name__}: {e}"}
        res["title"] = h.get("title")
        res["frames_read"] = len(frames)
        out.append(res)
    return out


def criterion_5_4(analyzed: list[dict]) -> Finding:
    """5.4 В продуктовых актуальных есть: для кого, результат, программа, цена, CTA."""
    products = [a for a in analyzed if a.get("is_product")]
    if not products:
        return _skip("5.4", 5, "Наполнение продуктовых актуальных",
                     "Среди актуальных не найдено продуктовых — "
                     "оценивать наполнение нечего.")
    keys = ("for_whom", "result", "program", "price", "cta")
    best = max(products, key=lambda a: sum(bool(a.get(k)) for k in keys))
    present = [k for k in keys if best.get(k)]
    n = len(present)
    score = 2 if n >= 4 else (1 if n >= 2 else 0)
    ru = {"for_whom": "для кого", "result": "результат", "program": "программа",
          "price": "цена", "cta": "призыв"}
    return Finding(
        "5.4", 5, "Наполнение продуктовых актуальных", score, 0.7,
        source="judgement",
        evidence=[_ev("field", "highlight", best.get("title")),
                  _ev("sample", "quote", (best.get("quote") or "")[:200])],
        rationale=(
            f"В лучшем продуктовом актуальном «{best.get('title')}» "
            f"{n} элементов из 5: {', '.join(ru[k] for k in present) or 'ни одного'}. "
            f"Продуктовых актуальных: {len(products)}."
        ),
        fix=_fix("5.4"),
    )
