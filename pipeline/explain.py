#!/usr/bin/env python3
"""
Слой объяснений. Превращает измерение в понятное человеку замечание.

ТЗ, раздел 8.2: «Для каждого замечания: что установлено; где; почему это
затрудняет понимание или действие; конкретное исправление».

До этого слоя критерий отдавал только первую часть, да и ту машинным языком:
«Дубль ника занимает 53% нормализованной жирной строки (10 из 19 символов)».
Для человека, который разбирает свой блог, это не замечание, а показание
прибора.

Почему одним проходом, а не шаблонами по критериям. Шаблон пишется один раз
и не знает, **чей** это блог. «Нет цифр в шапке» для психолога с частной
практикой и для школы со 114 тысячами подписчиков — разные по значимости
вещи, и исправления у них разные. Модель получает контекст страницы и
пишет объяснение под конкретный бизнес.

Модель здесь **не переоценивает**. Балл уже выставлен, статус зафиксирован;
её работа — объяснить уже найденное, опираясь на собранные доказательства.
"""
from __future__ import annotations

import json
from typing import Any

from .llm import DEFAULT_MODEL, ask, client

ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "observation": {"type": "string"},
        "why": {"type": "string"},
        "action": {"type": "string"},
    },
    "required": ["id", "observation", "why", "action"],
    "additionalProperties": False,
}

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": ITEM_SCHEMA}},
    "required": ["items"],
    "additionalProperties": False,
}

PROMPT = """Ты пишешь понятную часть отчёта по разбору Instagram-профиля.

Баллы уже выставлены другим слоем, пересматривать их нельзя. Твоя работа —
объяснить человеку, который разбирает свой блог, что именно нашли, чем это
мешает **в его случае** и что конкретно сделать.

Для каждого пункта напиши три поля.

**observation** — что установлено. Одна-две фразы живым языком, без долей,
процентов и внутренних терминов вроде «нормализованной строки». Если в
доказательствах есть цитата — опирайся на неё.

**why** — почему это мешает. Не общая теория, а следствие для этого блога:
что именно не поймёт или не сделает человек, который на него зашёл. Учитывай,
что за блог перед тобой, кому он адресован и что продаёт. Одна-две фразы.

**action** — что сделать. Конкретное действие, которое автор может выполнить
сам: что переписать, что добавить, где. Не «улучшите позиционирование», а
понятный шаг. Одна-две фразы. Если пункт выполнен на два балла — вместо
исправления напиши коротко, что именно работает и что стоит сохранить.

Запреты:

- Не выдумывать фактов, которых нет в доказательствах. Не знаешь цену —
  не пиши «укажите 5000 рублей».
- Не обещать роста продаж, конверсии или охвата. Никаких процентов эффекта.
- Не повторять одно и то же замечание в разных пунктах разными словами.
- Не писать свысока. Автор блога — не ученик, а заказчик разбора.

Отвечай на том же языке, на котором ведётся блог.

────────────── КОНТЕКСТ БЛОГА ──────────────
"""


def _ctx_block(page: dict) -> str:
    def v(key):
        return ((page.get(key) or {}).get("value") or "не определено")
    L = [f"Автор: {v('author')}",
         f"Ниша: {v('niche')}",
         f"Кому адресован: {v('audience')}"]
    tasks = [t.get("value") for t in (page.get("audience_tasks") or []) if t.get("value")]
    if tasks:
        L.append("Задачи аудитории: " + "; ".join(tasks[:5]))
    offers = page.get("offers") or []
    if offers:
        L.append("Что продаётся:")
        for o in offers:
            price = (o.get("price") or {}).get("value") or "цена не определена"
            L.append(f"  — {o.get('name')} ({o.get('product_type')}), {price}")
    else:
        L.append("Коммерческое предложение в материалах не обозначено.")
    lines = page.get("story_lines") or []
    if lines:
        L.append("Сюжетные линии: " + ", ".join(
            f"{s.get('name')} {s.get('share_pct')}%" for s in lines[:6]))
    return "\n".join(L)


def _findings_block(findings: list) -> str:
    L = []
    for f in findings:
        if f.status != "scored":
            L.append(f"\n[{f.id}] {f.title}\n  статус: не оценивался\n"
                     f"  причина: {f.rationale}")
            continue
        quotes = []
        for e in f.evidence or []:
            val = e.get("value")
            if isinstance(val, str) and val.strip():
                quotes.append(f"{e.get('key')}: {val[:200]}")
            elif isinstance(val, list) and val:
                quotes.append(f"{e.get('key')}: {'; '.join(str(x)[:90] for x in val[:3])}")
        L.append(f"\n[{f.id}] {f.title}\n  балл: {f.score} из 2\n"
                 f"  измерение: {f.rationale}\n"
                 + ("  доказательства:\n    " + "\n    ".join(quotes[:4])
                    if quotes else "  доказательства: нет"))
    return "\n".join(L)


def run(page: dict, findings: list, model: str = DEFAULT_MODEL, cl=None) -> dict[str, dict]:
    """Возвращает {criterion_id: {observation, why, action}}."""
    if not findings:
        return {}
    cl = cl or client()
    text = (PROMPT + _ctx_block(page)
            + "\n\n────────────── ЧТО НАШЛИ ──────────────\n"
            + _findings_block(findings)
            + "\n\n────────────────────────────────────────\n"
              "Напиши три поля для каждого пункта, сохранив его идентификатор.")
    res = ask(cl, model, [{"type": "text", "text": text}], SCHEMA)
    return {i["id"]: i for i in res.get("items", []) if i.get("id")}


def attach(findings: list, explained: dict[str, dict]) -> list:
    """Прикрепляет объяснения к объектам Finding."""
    for f in findings:
        e = explained.get(f.id)
        if not e:
            continue
        f.observation = e.get("observation") or ""
        f.why = e.get("why") or ""
        f.action = e.get("action") or ""
    return findings
