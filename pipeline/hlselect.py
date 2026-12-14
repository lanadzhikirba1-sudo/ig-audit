"""
Отбор папок актуальных по названию (решение Ланы, 29.10.2026).

Папок бывает два десятка и по сотне историй в каждой: читать все долго и
дорого, а проверкам блока 5 нужны не все. Если папок не больше LIMIT —
берём все. Иначе модель раскладывает названия по корзинам (по одним
названиям и шапке, без содержимого), из корзин берётся квота, остаток
добирается по порядку в профиле: автор сам ставит важное левее.

Корзины — под проверки: «о себе» (5.1, эксперт), «отзывы» (5.3, кейсы 6.x),
«продукт» (5.2, этап «продукт»), «вопросы» (этап «возражения»).
«Личное» не отсекается: этап «личность» у @goar_bagdasarova нашёлся
именно в «🤰после 40» и «Духовность».

Модель недоступна — работает словарь: хуже понимает «ПРЕПОДАВАНИЕ» или
«MetaArena», но проверку не роняет.
"""
from __future__ import annotations

import re

LIMIT = 10

#: Корзина → сколько папок из неё брать в первую очередь.
QUOTA = (("about", 2), ("reviews", 3), ("product", 3), ("faq", 1))
BUCKETS = ("about", "reviews", "product", "faq", "personal", "other")

#: Запасной словарь: подстроки названия в нижнем регистре.
WORDS = {
    "about": ("обо мне", "о мне", "кто я", "знакомств", "about", "моя история",
              "о себе", "мой путь"),
    "reviews": ("отзыв", "кейс", "результат", "ученик", "клиент", "review",
                "до/после", "до и после", "благодар", "выпускник"),
    "product": ("услуг", "курс", "обучени", "наставнич", "консульт", "цен",
                "прайс", "тариф", "как работа", "запис", "программ", "менторств",
                "интенсив", "марафон", "вебинар", "мастер-класс", "продукт",
                "преподава"),
    "faq": ("faq", "вопрос", "ответ", "частые", "q&a"),
}

PROMPT = """Ниже названия папок «Актуальное» из Instagram-профиля и его шапка.
Отнеси каждую папку к одной корзине по смыслу названия:
- about — рассказ об авторе: кто он, опыт, история;
- reviews — отзывы, кейсы, результаты клиентов или учеников;
- product — что автор продаёт: услуги, курсы, консультации, цены, запись,
  название конкретного продукта или проекта автора;
- faq — ответы на частые вопросы;
- personal — личная жизнь: семья, путешествия, хобби, быт;
- other — непонятно или ничего из перечисленного.
Не угадывай по одному слову: если название может значить разное, ставь other.

Шапка профиля:
{bio}

Папки (номер: название):
{titles}"""

SCHEMA = {
    "type": "object",
    "properties": {"folders": {"type": "array", "items": {
        "type": "object",
        "properties": {"i": {"type": "integer"},
                       "bucket": {"type": "string", "enum": list(BUCKETS)}},
        "required": ["i", "bucket"], "additionalProperties": False}}},
    "required": ["folders"], "additionalProperties": False,
}


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s/&-]", " ", (t or "").lower())).strip()


def by_words(titles: list[str]) -> list[str]:
    out = []
    for t in titles:
        n = _norm(t)
        out.append(next((b for b, ws in WORDS.items() if any(w in n for w in ws)),
                        "other"))
    return out


def by_model(titles: list[str], bio: str) -> list[str]:
    from .llm import DEFAULT_MODEL, ask, client
    text = PROMPT.format(bio=bio or "—", titles="\n".join(
        f"{i}: {t or '(без названия)'}" for i, t in enumerate(titles)))
    res = ask(client(), DEFAULT_MODEL, [{"type": "text", "text": text}], SCHEMA)
    got = {f["i"]: f["bucket"] for f in res.get("folders") or []
           if f.get("bucket") in BUCKETS}
    return [got.get(i, "other") for i in range(len(titles))]


def choose(items: list[dict], bio: str = "", *, use_model: bool = True,
           limit: int = LIMIT) -> tuple[list[dict], list[dict], str]:
    """(взятые, пропущенные, чем размечали). Порядок взятых — как в профиле."""
    if len(items) <= limit:
        return items, [], "все"
    titles = [h.get("title") or "" for h in items]
    how = "модель"
    try:
        buckets = by_model(titles, bio) if use_model else by_words(titles)
        how = how if use_model else "словарь"
    except Exception:                           # модель недоступна — словарь
        buckets, how = by_words(titles), "словарь"
    picked: list[int] = []
    for bucket, n in QUOTA:
        picked += [i for i, b in enumerate(buckets) if b == bucket][:n]
    for i in range(len(items)):                 # добор по порядку в профиле
        if len(picked) >= limit:
            break
        if i not in picked:
            picked.append(i)
    keep = sorted(picked[:limit])
    for i in keep:
        items[i]["bucket"] = buckets[i]
    return ([items[i] for i in keep],
            [items[i] for i in range(len(items)) if i not in keep], how)
