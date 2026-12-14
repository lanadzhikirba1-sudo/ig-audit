#!/usr/bin/env python3
"""
Контекст страницы и предложения — шаг 2 последовательности из ТЗ.

Считается первым и показывается в отчёте **до любых баллов**. Две функции:

1. Проверка понимания. Пользователь видит, как сервис его понял, прежде чем
   получит оценку. Понял неверно — дальше читать незачем.
2. Управление проверками. Контекст решает применимость критериев и состав
   проверок: 5.2 неприменим для товара с очевидным использованием, 10.2
   требует перечня сведений по типу продукта, 4.3 неприменим при одной ссылке.

Контекст НЕ влияет на веса. Весов в методике нет — есть применимость.

Главное правило: у каждого поля есть **основание**.

    stated   — прямо заявлено в материалах, есть цитата
    inferred — вывод по совокупности материалов, есть ссылки на источники
    unknown  — не определено

`unknown` не достраивается из общих знаний модели. Неизвестная цена остаётся
неизвестной, а не берётся «обычно такое стоит столько».

Источники — только Instagram. Внешние страницы в этой версии не открываются,
видимый URL не считается доказательством содержания страницы назначения.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .llm import DEFAULT_MODEL, LLMError, ask, client

MAX_CAPTIONS = 30

BASIS = ("stated", "inferred", "unknown")

_FIELD = {
    "type": "object",
    "properties": {
        "value": {"type": "string"},
        "basis": {"type": "string", "enum": list(BASIS)},
        "quote": {"type": "string"},
        "source_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["value", "basis", "quote", "source_ids"],
    "additionalProperties": False,
}

CONTEXT_SCHEMA = {
    "type": "object",
    "properties": {
        "author_type": {"type": "string",
                        "enum": ["person", "company", "unknown"]},
        "author": _FIELD,
        "niche": _FIELD,
        "audience": _FIELD,
        "audience_tasks": {"type": "array", "items": _FIELD},
        "story_lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "share_pct": {"type": "integer"},
                    "source_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "description", "share_pct", "source_ids"],
                "additionalProperties": False,
            },
        },
        "no_offer_found": {"type": "boolean"},
        "notes": {"type": "string"},
    },
    "required": ["author_type", "author", "niche", "audience",
                 "audience_tasks", "story_lines", "no_offer_found", "notes"],
    "additionalProperties": False,
}

#: Предложения — отдельной схемой и отдельным запросом. Вместе с пониманием
#: блога API отвечает «compiled grammar is too large» (проверено 22.10.2026).
OFFERS_SCHEMA = {
    "type": "object",
    "properties": {
        "offers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "offer_id": {"type": "string"},
                    "name": {"type": "string"},
                    "product_type": {"type": "string"},
                    "benefit": _FIELD,
                    "format": _FIELD,
                    "price": _FIELD,
                    "target_action": _FIELD,
                    "obvious_use": {"type": "boolean"},
                    # Лид-магнит и продукт — разные вещи, и смешивать их
                    # нельзя: блог может отлично раздавать бесплатное,
                    # и при этом по нему не понять, что вообще купить.
                    "kind": {"type": "string",
                             "enum": ["lead_magnet", "paid_product",
                                      "content_bonus", "unknown"]},
                    "kind_basis": {"type": "string",
                                   "enum": list(BASIS)},
                    "kind_quote": {"type": "string"},
                    # Входы одного продукта: кодовые слова, призывы, ссылки.
                    # Разные слова к одному и тому же — один продукт
                    # (Лана, 27.10.2026: «СТРАТЕГИЯ» и «ПОТЕНЦИАЛ» у Августы).
                    "entry_points": {"type": "array",
                                     "items": {"type": "string"}},
                    # Для бесплатного: к какому платному продукту ведёт.
                    "leads_to": {"type": "string"},
                    "leads_to_basis": {"type": "string",
                                       "enum": list(BASIS)},
                },
                "required": ["offer_id", "name", "product_type", "benefit",
                             "format", "price", "target_action", "obvious_use",
                             "kind", "kind_basis", "kind_quote",
                             "entry_points", "leads_to", "leads_to_basis"],
                "additionalProperties": False,
            },
        },
        "no_offer_found": {"type": "boolean"},
    },
    "required": ["offers", "no_offer_found"],
    "additionalProperties": False,
}

PROMPT = """Ты разбираешь Instagram-профиль, чтобы понять, **чей это блог,
о чём он и что в нём продаётся**. Оценок и баллов на этом шаге нет — только
понимание.

Ниже материалы профиля: шапка, названия актуальных и подписи к публикациям
с идентификаторами.

Определи:

**author_type** — за аккаунтом человек, компания или определить нельзя.
**author** — кто это: род занятий, роль, чем занимается.
**niche** — сфера, в которой работает блог.
**audience** — кому он адресован.
**audience_tasks** — задачи и затруднения аудитории, с которыми блог работает.
   До пяти штук, каждая отдельным элементом.

**story_lines** — повторяющиеся **тематические** линии блога: о чём автор
   рассказывает раз за разом. Путь автора, истории клиентов, закулисье
   работы, личное, обучающие разборы, демонстрация результата.
   От трёх до шести.

   **Линия — это тема, а не формат и не функция материала.** «Лид-магниты»,
   «анонсы», «продающие посты», «призывы подписаться», «Reels» линиями
   не являются: материал с лид-магнитом всё равно о чём-то рассказывает,
   и относить его надо к этой теме. Если линия получается только из того,
   что материалы одинаково заканчиваются призывом, — это не линия.

   Для каждой: короткое название, описание в одну фразу, примерная доля
   публикаций в процентах и идентификаторы двух-трёх примеров.

**ОСНОВАНИЕ обязательно для каждого поля:**

  stated   — прямо сказано в материалах. Приведи дословную цитату.
  inferred — твой вывод по совокупности. Цитата пустая, укажи source_ids.
  unknown  — определить нельзя. Значение пустое, цитата пустая.

Не достраивай неизвестное из общих знаний. Если цена нигде не названа — это
unknown, а не «обычно такое стоит». Если непонятно, кому адресован блог, —
unknown, а не догадка по нише.

Отвечай только по приведённым материалам.

────────────────────────────────────────
"""


# ───────────────────────────────  подготовка  ────────────────────────────────

def build_input(ctx: dict, media: dict[str, dict] | None = None) -> str:
    """Материалы для понимания блога: шапка, актуальные и публикации
    целиком — подпись, озвучка и текст на слайдах.

    Только подписи давать нельзя: у роликов подпись часто сводится
    к призыву («пиши АРЕНА»), а тема звучит в озвучке. По одним подписям
    модель собирала «линию» из призывов (@goar_bagdasarova, 27.10.2026).
    Текст не обрезается: 30 публикаций — это десятки тысяч знаков,
    а обрезка срезает как раз то, о чём материал."""
    p = ctx.get("profile") or {}
    L = ["ШАПКА ПРОФИЛЯ",
         f"  имя: {p.get('fullName') or '—'}",
         f"  username: {p.get('username') or '—'}",
         f"  описание: {(p.get('biography') or '—')}",
         f"  ссылки: {', '.join(p.get('externalUrls') or []) or 'нет'}",
         f"  категория: {p.get('businessCategoryName') or '—'}",
         ""]

    hl = ctx.get("highlights") or []
    if hl:
        titles = [h.get("title") if isinstance(h, dict) else str(h) for h in hl]
        L += ["НАЗВАНИЯ АКТУАЛЬНЫХ", "  " + ", ".join(t for t in titles if t), ""]

    L += ["ПУБЛИКАЦИИ",
          "Озвучка и текст на слайдах — такой же источник, как подпись.",
          "О чём материал, решай по всему, что в нём сказано и написано,",
          "а не по призыву в подписи."]
    for post in (ctx.get("posts") or [])[:MAX_CAPTIONS]:
        sid = post.get("shortCode") or post.get("id") or "?"
        cap = (post.get("caption") or "").strip().replace("\n", " ")
        date = (post.get("timestamp") or "")[:10]
        kind = post.get("format") or post.get("productType") or post.get("type") or ""
        L.append(f"  [{sid}] {date} {kind}: {cap or '(без подписи)'}")
        extra = (media or {}).get(sid) or {}
        if extra.get("speech"):
            L.append(f"        озвучка: {extra['speech']}")
        elif extra.get("silent"):
            L.append("        озвучка: речи в ролике нет")
        if extra.get("ocr"):
            L.append(f"        текст на слайдах: {extra['ocr']}")
    return "\n".join(L)


# ────────────────────────────────  разбор  ───────────────────────────────────

@dataclass
class Context:
    raw: dict = field(default_factory=dict)

    @property
    def offers(self) -> list[dict]:
        return self.raw.get("offers") or []

    @property
    def no_offer(self) -> bool:
        return bool(self.raw.get("no_offer_found")) or not self.offers

    def unknown_fields(self) -> list[str]:
        """Поля с основанием unknown — они же список того, чего не хватает."""
        out = []
        for key in ("author", "niche", "audience"):
            if (self.raw.get(key) or {}).get("basis") == "unknown":
                out.append(key)
        for o in self.offers:
            for key in ("benefit", "format", "price", "target_action"):
                if (o.get(key) or {}).get("basis") == "unknown":
                    out.append(f"{o.get('name') or o.get('offer_id')}.{key}")
        return out

    def as_dict(self) -> dict:
        return self.raw


# Иероглифы и прочие посторонние письменности в русском тексте — артефакт
# генерации. Проверено на живом прогоне: в поле ниши проскочило 創.
_ALIEN = re.compile(r"[^\u0000-\u04FF\u2010-\u203A\u20A0-\u20BF\s]")


def _clean(x):
    """Вычищает посторонние символы, сохраняя кириллицу, латиницу и пунктуацию."""
    if isinstance(x, str):
        out = _ALIEN.sub("", x)
        return re.sub(r"\s{2,}", " ", out).strip()
    if isinstance(x, list):
        return [_clean(i) for i in x]
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    return x


OFFERS_PROMPT = """Ты разбираешь Instagram-профиль, чтобы понять, **что
в нём предлагается**. Оценок и баллов на этом шаге нет — только понимание.

**offers** — что предлагается. Каждое предложение отдельно: название,
   тип продукта, польза, формат, цена, целевое действие.

   **kind — лид-магнит или платный продукт.** Это разные вещи:
   lead_magnet — отдаётся бесплатно за действие: написать кодовое слово,
      подписаться, оставить контакт. Вебинар, гайд, разбор, диагностика,
      чек-лист, бесплатный мастер-класс.
   paid_product — то, за что платят деньги: курс, программа, консультация
      за плату, подписка, товар.
   content_bonus — дополнение к одному посту, а не предложение: «напиши
      слово — пришлю промпты / схему / список» к ролику на ту же тему.
      Это приём для охвата и комментариев, блог им ничего не продаёт.
      Признаки (нужны все): раздача раскрывает тему одного конкретного
      поста; по теме не связана ни с одним платным продуктом автора
      (промпты для ИИ-фото у стилиста — бонус; файл про переговорные
      фразы у тренера переговоров — лид-магнит); не упоминается в шапке,
      актуальных и других постах; своего названия у неё нет.
      Если хоть один признак не выполнен — это lead_magnet или unknown.
   unknown — определить нельзя.
   kind_basis — stated, если это прямо сказано («бесплатно», «пришлю
      бесплатно», указана цена); inferred — вывод по совокупности;
      unknown — не определено. kind_quote — цитата-обоснование.
   **Бесплатность не додумывается**: если нигде не сказано, что материал
   бесплатный, и цены тоже нет, это unknown, а не lead_magnet.
   `obvious_use` — правда ли, что способ использования очевиден и объяснять
   его не требуется (например, физический товар). Для услуг и обучения — false.
   Предложений не найдено — пустой список и no_offer_found = true.

   **Продукт — это то, что человек получает и за что платит, а не способ
   это получить.** Кодовые слова, призывы и ссылки, ведущие к одному и тому
   же, — входы одного продукта, а не разные продукты:
   - Склей в одно предложение варианты, которые отличаются только кодовым
     словом или формулировкой, но дают одно и то же (тот же формат и тот же
     результат). «Напиши СТРАТЕГИЯ — пришлю стратегию» и «напиши ПОТЕНЦИАЛ —
     персональная стратегия» — одна бесплатная стратегия с двумя входами.
   - entry_points — все входы продукта коротко, как их видит читатель:
     «слово СТРАТЕГИЯ в комментариях», «„хочу воронку“ в директ»,
     «ссылка в шапке».
   - leads_to — для бесплатного (lead_magnet): offer_id платного продукта,
     к которому он ведёт. leads_to_basis — stated, если это сказано прямо
     («после разбора предложу работу со мной»); inferred — вывод по смыслу:
     бесплатное на ту же тему, что платный продукт автора, ведёт к нему,
     даже если связь не названа; unknown и пустой leads_to — если связи
     не видно. Для платного продукта leads_to пустой, basis — unknown.
   - Если неясно, отдельная ли это услуга или часть другой (например,
     «воронка» — отдельный продукт или часть сопровождения), не склеивай
     молча: оставь отдельно и укажи связь в leads_to как inferred.

**ОСНОВАНИЕ обязательно для каждого поля:**

  stated   — прямо сказано в материалах. Приведи дословную цитату.
  inferred — твой вывод по совокупности. Цитата пустая, укажи source_ids.
  unknown  — определить нельзя. Значение пустое, цитата пустая.

Не достраивай неизвестное из общих знаний. Если цена нигде не названа —
это unknown, а не «обычно такое стоит».

Отвечай только по приведённым материалам.

────────────────────────────────────────
"""


def extract(ctx: dict, model: str = DEFAULT_MODEL, cl=None,
            media: dict[str, dict] | None = None) -> Context:
    """Два прохода: понимание блога и состав предложений.

    Разделены не по смыслу, а по пределу компиляции грамматики: вместе
    схема не принимается API.
    """
    cl = cl or client()
    from concurrent.futures import ThreadPoolExecutor
    text = build_input(ctx, media)
    with ThreadPoolExecutor(max_workers=2) as ex:
        fp = ex.submit(ask, cl, model, [{"type": "text", "text": PROMPT + text}],
                       CONTEXT_SCHEMA)
        fo = ex.submit(ask, cl, model,
                       [{"type": "text", "text": OFFERS_PROMPT + text}],
                       OFFERS_SCHEMA)
        page, offers = fp.result(), fo.result()
    merged = {**page, **offers}
    kept, bonuses = split_bonuses(offers.get("offers") or [], ctx)
    merged["offers"], merged["content_bonuses"] = kept, bonuses
    merged["no_offer_found"] = bool(offers.get("no_offer_found")) or not kept
    return Context(raw=_clean(merged))


def _is_bonus(o: dict, ctx: dict) -> bool:
    """Раздача к одному посту, а не предложение: живёт в одном посте,
    ни к чему не ведёт, без цены, нет в шапке и актуальных.

    Страховка поверх промпта: модель записывала «напиши слово — пришлю
    промпты» к ролику в продукты (@svetlana_makarova_style, 01.11.2026).
    Платное и то, к чему ведут другие предложения, не трогаем."""
    if o.get("kind") == "paid_product" or o.get("leads_to"):
        return False
    if (o.get("price") or {}).get("basis") != "unknown":
        return False
    # Только раздача за кодовое слово. «Написать в директ» без слова —
    # обычный вход в услугу: так у Светланы в бонусы ушли лекции
    # и сотрудничество с брендами (проверка 01.11.2026).
    asks = " ".join((o.get("entry_points") or [])
                    + [(o.get("target_action") or {}).get("value") or ""])
    words = re.findall(r"[«\"“]([^»\"”]{2,40})[»\"”]", asks)
    if not words:
        return False
    posts = {p.get("shortCode") or p.get("id") for p in ctx.get("posts") or []}
    sids = set()
    for v in o.values():
        if isinstance(v, dict):
            sids.update(v.get("source_ids") or [])
    if len(sids & posts) > 1 or (sids - posts):
        return False          # в нескольких постах или в шапке/актуальных
    if re.search(r"шапк|актуальн|ссылк|bio|профил", asks.lower()):
        return False
    prof = ctx.get("profile") or {}
    hl = " ".join((h.get("title") if isinstance(h, dict) else str(h)) or ""
                  for h in ctx.get("highlights") or [])
    where = f"{prof.get('biography') or ''} {hl}".lower()
    return not any(w.lower() in where for w in words)


def split_bonuses(offers: list[dict], ctx: dict) -> tuple[list, list]:
    """Отделяет дополнения к постам от предложений. Одно предложение,
    на которое ссылается другое через leads_to, бонусом не считается."""
    targets = {o.get("leads_to") for o in offers if o.get("leads_to")}
    kept, bonuses = [], []
    for o in offers:
        bonus = o.get("offer_id") not in targets and (
            o.get("kind") == "content_bonus" or _is_bonus(o, ctx))
        (bonuses if bonus else kept).append(
            {**o, "kind": "content_bonus"} if bonus else o)
    return kept, bonuses


# ─────────────────────────────  применимость  ────────────────────────────────

def applicability(c: Context, ctx: dict) -> dict[str, tuple[bool, str]]:
    """Какие критерии неприменимы и почему. ТЗ, раздел 4.

    Возвращает {criterion_id: (применим, причина)}. Отсутствие ключа означает
    «применим без оговорок». Неизвестная применимость НЕ приравнивается
    к неприменимости — такие пункты уходят в «недостаточно данных».
    """
    out: dict[str, tuple[bool, str]] = {}

    # 4.3 применим всегда: без ссылок — 0, с одной — оценивается её
    # назначение (решение Ланы, 27.10.2026). Правило в score.c_4_3.

    # Отсутствие продукта — не повод не проверять: 10.x, 5.2 и 7.1 при нём
    # «не выполнены», а не «неприменимы» (решение Ланы, 27.10.2026).
    # Правило в score._no_offer_data.

    if all(o.get("obvious_use") for o in c.offers) and c.offers:
        out["5.2"] = (False, "Способ использования продукта очевиден — "
                             "объяснять порядок не требуется.")

    return out
