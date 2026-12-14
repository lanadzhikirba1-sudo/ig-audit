"""
Примеры в «Что добавить» — под нишу блога.

Эталоны в `checklist.py` общие для всех: «меню на неделю каждую пятницу»,
«упражнения для спины за 10 минут». Карьерному коучу такие примеры ничего
не подсказывают (Лана, 02.11.2026). Один запрос на проверку переписывает
примеры в кавычках под нишу, аудиторию и продукты блога; правило и его
формулировка остаются как есть.

Сбой не ломает отчёт: остаются общие эталоны.
"""
from __future__ import annotations

from .checklist import CRITERIA
from .llm import DEFAULT_MODEL, ask, client

SCHEMA = {
    "type": "object",
    "properties": {
        "ideals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"},
                               "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["ideals"],
    "additionalProperties": False,
}

PROMPT = """Ты помогаешь с отчётом аудита Instagram-блога. В отчёте есть
подсказки «Что добавить» — общие описания того, как выглядит выполненный пункт.
Примеры в «ёлочках» в них взяты из чужих ниш. Перепиши подсказки так, чтобы
примеры подходили этому блогу.

Блог:
- ниша: {niche}
- автор: {author}
- аудитория: {audience}
- продукты: {offers}

Правила:
- Меняй только примеры в «ёлочках». Остальной текст подсказки сохрани дословно.
- Примеров столько же, сколько было, той же длины и того же типа (обещание
  пользы, боль словами аудитории, проверяемый итог с числом и т. д.).
- Примеры — образцы для этой ниши, а не факты об авторе. Не приписывай автору
  достижений, цифр и обещаний; не цитируй блог.
- Числа в примерах правдоподобные для ниши, без преувеличений.
- Обращение и стиль — как в исходной подсказке.
- Верни все подсказки, по одной на id.

Подсказки:
{items}"""


def _value(page: dict, key: str) -> str:
    v = page.get(key)
    if isinstance(v, dict):
        v = v.get("value")
    return str(v or "").strip()


def targets() -> dict[str, str]:
    """Эталоны с примерами в кавычках — только их есть смысл переписывать."""
    return {c.id: c.ideal for c in CRITERIA if c.ideal and "«" in c.ideal}


def rewrite(page: dict, model: str = DEFAULT_MODEL) -> dict[str, str]:
    """{id критерия: эталон с примерами под нишу}. Пусто — ниша не определена."""
    niche = _value(page, "niche")
    if not niche:
        return {}
    offers = ", ".join(o.get("name") or "" for o in page.get("offers") or []
                       if o.get("name")) or "не определены"
    src = targets()
    items = "\n".join(f"[{cid}] {text}" for cid, text in src.items())
    res = ask(client(), model, [{"type": "text", "text": PROMPT.format(
        niche=niche, author=_value(page, "author") or "не определён",
        audience=_value(page, "audience") or "не определена",
        offers=offers, items=items)}], SCHEMA)
    out = {}
    for it in res.get("ideals") or []:
        cid, text = it.get("id", "").strip("[] "), (it.get("text") or "").strip()
        # Ответ без примеров или чужой id — не берём: лучше общий эталон.
        if cid in src and "«" in text:
            out[cid] = text
    return out
