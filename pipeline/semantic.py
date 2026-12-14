#!/usr/bin/env python3
"""
Семантический слой — 🟣-критерии по тексту. Сюда лягут остальные 34.

Пока здесь один критерий: 3.1 «ключевые слова в жирной строке». Он был
детерминированным и считался по списку слов, но список оказался заточен
под одну нишу: на аккаунте «Егор Кузьмин | Нейросети» он дал 0, потому что
слова «нейросети» в нём не было. Балл был неверным, и виноват был код,
а не аккаунт.

Ниш тысячи, и список всегда будет отставать — причём молча. Поэтому
критерий отдан модели: она узнаёт сферу деятельности без перечисления.

Шкала при этом не изменилась: 0 — ни одной категории, 1 — одна,
2 — две и больше. Поменялся способ обнаружения, а не планка (спека, 3.2).
"""
from __future__ import annotations

from .facts import Finding, _ev, _fix, _skip
from .llm import DEFAULT_MODEL, LLMError, ask, client

BOLD_LINE_SCHEMA = {
    "type": "object",
    "properties": {
        "niche": {"type": "boolean"},
        "niche_quote": {"type": "string"},
        "geo_or_online": {"type": "boolean"},
        "geo_quote": {"type": "string"},
        "service": {"type": "boolean"},
        "service_quote": {"type": "string"},
        "searchable_as": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["niche", "niche_quote", "geo_or_online", "geo_quote",
                 "service", "service_quote", "searchable_as"],
    "additionalProperties": False,
}

BOLD_LINE_PROMPT = """Ниже — жирная строка профиля Instagram (поле «Имя»).
Это единственное поле, по которому работает поиск внутри Instagram: биография
в поиск не попадает. Поэтому важно, есть ли в нём слова, по которым человека
станут искать.

Найди три признака.

niche — указана сфера деятельности или профессия. Любая: психолог, нейросети,
   автоподбор, флористика, ремонт квартир, нутрициология. Имя человека,
   название бренда или абстракция вроде «пространство любви» нишей не являются.

geo_or_online — указан город, страна или то, что работа идёт онлайн.

service — указано, что именно человек делает или продаёт: консультации, курс,
   обучение, съёмка, сопровождение, разбор.

Для каждого найденного признака верни дословную цитату из строки. Признака
нет — цитата пустая.

searchable_as — два-четыре поисковых запроса, по которым этого человека
реально стали бы искать, исходя из строки. Если строка не даёт ничего для
поиска, верни пустой список.

Суди только по самой строке. Не додумывай по контексту и не используй знания
об аккаунте.

Жирная строка: """


def c_3_1(profile: dict, model: str = DEFAULT_MODEL, cl=None) -> Finding:
    """3.1 Ключевые слова в жирной строке. Отдан модели — см. докстринг модуля."""
    full = (profile.get("fullName") or "").strip()
    if not full:
        return Finding(
            "3.1", 3, "Ключевые слова в жирной строке", 0, 1.0, source="fact",
            evidence=[_ev("field", "fullName", "")],
            rationale="Жирная строка пуста — искать нечего.",
            fix=_fix("3.1"))

    try:
        cl = cl or client()
        res = ask(cl, model,
                  [{"type": "text", "text": BOLD_LINE_PROMPT + full}],
                  BOLD_LINE_SCHEMA)
    except LLMError as e:
        return _skip("3.1", 3, "Ключевые слова в жирной строке",
                     f"Семантический слой недоступен: {e}")

    found = [k for k, flag in (("ниша", res.get("niche")),
                               ("гео/онлайн", res.get("geo_or_online")),
                               ("услуга", res.get("service"))) if flag]
    n = len(found)
    score = 0 if n == 0 else (1 if n == 1 else 2)

    quotes = [q for q in (res.get("niche_quote"), res.get("geo_quote"),
                          res.get("service_quote")) if q]
    queries = res.get("searchable_as") or []

    return Finding(
        "3.1", 3, "Ключевые слова в жирной строке", score, 0.8,
        source="judgement",
        evidence=[_ev("field", "fullName", full),
                  _ev("sample", "quotes", quotes),
                  _ev("sample", "searchable_as", queries)],
        rationale=(
            f"Найдено категорий: {n} из 3 ({', '.join(found) or 'ни одной'}). "
            + (f"Искать стали бы по: {', '.join(queries[:3])}. " if queries
               else "Поисковых запросов строка не даёт. ")
            + "Находимость через Instagram Search не проверялась."
        ),
        fix=_fix("3.1"),
    )


def run(ctx: dict, model: str = DEFAULT_MODEL, cl=None) -> list[Finding]:
    """Прогоняет реализованные 🟣-критерии по тексту."""
    cl = cl or client()
    return [c_3_1(ctx.get("profile") or {}, model, cl)]
