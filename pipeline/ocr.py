#!/usr/bin/env python3
"""
Текст с изображений: слайды каруселей и кадры актуальных.

Зачем отдельно от `vision.py`. Тот отвечает на вопрос «есть ли в кейсе
исходная задача» — то есть сразу выносит суждение. Здесь задача обратная
и более скромная: **прочитать, что написано на картинке**, и отдать текст
разметке контента как ещё один источник наравне с подписью.

Разделение важно, потому что суждение, вынесенное по картинке, нельзя
перепроверить, а прочитанный текст — можно: он попадает в паспорт как
`ocr` конкретной единицы контента, и любая цитата из него прослеживается
до слайда.

Правило файла: модель **не пересказывает и не интерпретирует**. Нет текста
на изображении — пустая строка, а не описание того, что на нём нарисовано.
Описание картинки, попавшее в расшифровку, выглядит в разметке как слова
автора, которых он не говорил.
"""
from __future__ import annotations

from typing import Any

from .llm import DEFAULT_MODEL, LLMError, ask, client
from .vision import MAX_SLIDES_PER_POST, _img_block, download

#: Сколько кадров актуального читать. Четырёх первых не хватало: у шести
#: актуальных @goar_bagdasarova текст нашёлся только в двух, потому что
#: начало — заставка. Кадры берутся не подряд, а равномерно по всей папке,
#: иначе читается только вступление.
MAX_HIGHLIGHT_FRAMES = 10

OCR_SCHEMA = {
    "type": "object",
    "properties": {
        "slides": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "text": {"type": "string"},
                },
                "required": ["index", "text"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["slides"],
    "additionalProperties": False,
}

OCR_PROMPT = """Прочитай текст, написанный на этих изображениях, по порядку.

**Только то, что действительно написано.** Не пересказывай изображение,
не описывай, что на нём происходит, не додумывай обрывки. Надписи переноси
дословно, сохраняя порядок сверху вниз.

Нет текста на изображении — пустая строка для этого индекса. Пустая строка
здесь нормальный ответ: лучше ничего, чем описание картинки вместо надписи.

Служебные подписи интерфейса («Подписаться», «Смотреть ещё», счётчики
просмотров, имя аккаунта в углу) не переноси — это оформление, а не контент.

index — порядковый номер изображения начиная с 1.
"""


def _read(images: list[bytes], model: str, cl) -> list[str]:
    if not images:
        return []
    blocks: list[dict] = [_img_block(b) for b in images]
    blocks.append({"type": "text", "text": OCR_PROMPT})
    res = ask(cl, model, blocks, OCR_SCHEMA)
    out = [""] * len(images)
    for s in res.get("slides") or []:
        i = (s.get("index") or 0) - 1
        if 0 <= i < len(out):
            out[i] = (s.get("text") or "").strip()
    return out


#: Сколько запросов к модели читать одновременно. Последовательно чтение
#: картинок занимало большую часть сбора (27.10.2026, @avavasilik ~10 мин).
WORKERS = 4


def _pmap(fn, items: list) -> list:
    from concurrent.futures import ThreadPoolExecutor
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        return list(ex.map(fn, items))


def carousels(posts: list[dict], model: str = DEFAULT_MODEL, cl=None,
              limit: int | None = None,
              failed: list | None = None) -> dict[str, str]:
    """Текст со слайдов каруселей по шорткоду публикации.

    failed — сюда дописываются карусели, которые не удалось скачать или
    прочитать целиком: «текста нет» и «не прочитали» иначе неотличимы."""
    from .vision import MAX_CAROUSELS, _slide_urls
    cl = cl or client()
    cars = [p for p in posts if len(_slide_urls(p)) >= 2][:limit or MAX_CAROUSELS]

    def one(p: dict) -> tuple[str, str]:
        # Ключ — шорткод: по нему разметка сшивает текст с публикацией.
        code = p.get("shortCode") or (p.get("url") or "").rstrip("/").split("/")[-1]
        urls = _slide_urls(p)[:MAX_SLIDES_PER_POST]
        raw = [b for b in (download(u) for u in urls) if b]
        if len(raw) < len(urls) and failed is not None:
            failed.append(f"карусель {code}: скачано {len(raw)} из {len(urls)} слайдов")
        if not raw:
            return "", ""
        try:
            texts = _read(raw, model, cl)
        except Exception as e:                           # noqa: BLE001
            # Одна нечитаемая карусель или папка не должна стоить
            # остальных: пропускаем её, остальное читаем.
            if failed is not None:
                failed.append(f"карусель {code}: не прочитана ({e})")
            return "", ""
        return code, "\n".join(t for t in texts if t)

    return {k: v for k, v in _pmap(one, cars) if k and v}


def _spread(seq: list, n: int) -> list:
    """n элементов, равномерно по всей последовательности."""
    if len(seq) <= n:
        return seq
    step = len(seq) / n
    return [seq[int(i * step)] for i in range(n)]


def highlights(items: list[dict], model: str = DEFAULT_MODEL, cl=None,
               frames: int = MAX_HIGHLIGHT_FRAMES,
               failed: list | None = None) -> dict[str, str]:
    """Текст с кадров актуальных по идентификатору папки.

    Читаются кадры равномерно по папке. У видео-историй берётся их
    обложка (`image_url`): раньше видео пропускались целиком, и у блогов,
    где актуальные сняты на видео, не читалась большая часть историй
    (@egorkuzminxr — 229 из 413, 29.10.2026). Голос не распознаётся.
    """
    cl = cl or client()

    def one(h: dict) -> tuple[str, str]:
        shots = [s for s in (h.get("stories") or [])
                 if s.get("image_url") or s.get("url") or s.get("displayUrl")]
        urls = [s.get("image_url") or s.get("url") or s.get("displayUrl")
                for s in _spread(shots, frames)]
        if h.get("cover_url"):
            urls.insert(0, h["cover_url"])
        urls = [u for u in urls if u]
        raw = [b for b in (download(u) for u in urls) if b]
        name = f"актуальное «{h.get('title') or h.get('id')}»"
        if len(raw) < len(urls) and failed is not None:
            failed.append(f"{name}: скачано {len(raw)} из {len(urls)} кадров")
        if not raw:
            return "", ""
        try:
            texts = _read(raw[:frames + 1], model, cl)
        except Exception as e:                           # noqa: BLE001
            # Одна нечитаемая карусель или папка не должна стоить
            # остальных: пропускаем её, остальное читаем.
            if failed is not None:
                failed.append(f"{name}: не прочитано ({e})")
            return "", ""
        return str(h.get("id")), "\n".join(t for t in texts if t)

    return {k: v for k, v in _pmap(one, list(items or [])) if k and v}
