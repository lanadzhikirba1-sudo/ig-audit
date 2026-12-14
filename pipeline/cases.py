#!/usr/bin/env python3
"""
Кейсы и основания доверия — раздел отчёта.

Зачем отдельно. Для эксперта, который продаёт результат, главный вопрос
покупателя — «а другим это помогло?». Отвечают на него кейсы, и важно
не только есть ли они, но и **что в них раскрыто**: с чем пришёл клиент,
что делали, чем закончилось. Кейс без исходной точки впечатляет, но
читатель не понимает, относится ли он к нему.

Главное различие раздела — **чей результат**. Рассказ о собственной карьере
автора показывает его опыт, но не доказывает, что он помогает другим.
Смешав своё и клиентское, раздел отвечает не на тот вопрос.

Раздел показывается всегда, даже когда кейсов нет: отсутствие историй
с результатом у эксперта — находка, а не повод промолчать.
"""
from __future__ import annotations

from typing import Any

from .passport import Passport

WHOSE_RU = {"client": "клиента", "author": "автора", "": "не определено"}

#: Что должно быть раскрыто в кейсе. Порядок — как читает покупатель.
PARTS = (
    ("point_a", "Исходная задача", "с чем пришёл клиент, что не получалось"),
    ("path", "Что делали", "шаги и решения, а не «мы помогли»"),
    ("point_b", "Конкретный итог", "проверяемый результат: число с единицами "
                                   "и периодом либо наблюдаемое изменение"),
)


def summary(sig: dict, p: Passport, cases: list[dict] | None = None,
            searched: bool = True) -> dict[str, Any]:
    """Состав кейсов и оснований доверия."""
    if not searched:
        return {"available": False,
                "reason": "Материалы на наличие историй с результатом "
                          "в этом разборе не размечались."}

    cases = cases or []
    client = [c for c in cases if c.get("whose") == "client"]
    author = [c for c in cases if c.get("whose") == "author"]
    unknown = [c for c in cases if c.get("whose") not in ("client", "author")]

    def part_stats(group: list[dict]) -> list[dict]:
        return [{"id": key, "name": name, "what": what,
                 "n": sum(1 for c in group if c.get(key)),
                 "total": len(group)}
                for key, name, what in PARTS]

    # Основания доверия помимо кейсов: то, что нашёл критерий 6.1.
    # Список оснований читается буллетами: короткая суть, а цитата —
    # по запросу. Пять длинных цитат подряд никто не читает.
    trust = [{"kind": m.get("kind"),
              "text": (m.get("summary") or "").strip()
                      or (m.get("quote") or "")[:90],
              "quote": (m.get("quote") or "")[:220]}
             for m in ((sig.get("page") or {}).get("trust_materials") or [])
             if m.get("relevant_to_offer") and (m.get("quote") or "").strip()]

    rows = [{
        "date": c.get("date", ""), "url": c.get("url", ""),
        "where": c.get("where") or "",
        "kind": {"review": "Отзыв", "client_result": "Результат клиента"}
                .get(c.get("kind") or "", "Кейс"),
        "whose": WHOSE_RU.get(c.get("whose") or "", "не определено"),
        "is_client": c.get("whose") == "client",
        "quote": (c.get("quote") or "")[:220],
        "parts": {k: bool(c.get(k)) for k, _, _ in PARTS},
        "vague": bool(c.get("outcome_vague")),
    } for c in sorted(cases, key=lambda x: x.get("date", ""), reverse=True)]

    return {
        "available": True,
        "intro": "Кейс — история результата клиента в работе с автором: "
                 "с чем пришёл, что делали, чем закончилось. Отвечает на "
                 "вопрос «а другим это помогло?». Важно "
                 "не только есть ли история, но и раскрыты ли в ней исходная "
                 "задача, действия и проверяемый итог — без них читатель "
                 "не поймёт, относится ли результат к нему.",
        "total": len(cases),
        "client": len(client), "author": len(author), "unknown": len(unknown),
        "parts_client": part_stats(client),
        "rows": rows,
        "trust": trust,
        "summary": _text(len(client), len(author), len(unknown), trust),
        "scope": p.scope_caveat(("C", "H")),
    }


def _text(client: int, author: int, unknown: int, trust: list) -> str:
    if not client and not author and not unknown:
        base = ("Историй с результатом в разобранных материалах не найдено.")
        if trust:
            base += (f" Основания доверия есть ({len(trust)}), но это "
                     f"свидетельства опыта автора, а не результаты клиентов.")
        else:
            base += " Оснований доверия в материалах тоже не найдено."
        return base
    parts = []
    if client:
        parts.append(f"историй с результатом клиента — {client}")
    if author:
        parts.append(f"о собственных результатах автора — {author}")
    if unknown:
        parts.append(f"чей результат, неясно — {unknown}")
    out = "Найдено: " + ", ".join(parts) + "."
    if author and not client:
        out += (" Собственный результат автора показывает его опыт, "
                "но не доказывает, что он помогает другим.")
    return out
