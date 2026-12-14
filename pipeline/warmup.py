#!/usr/bin/env python3
"""
Покрытие прогревов — диагностика без баллов.

Почему без баллов. ТЗ 1.1 фиксирует ровно 25 критериев, и приёмочный
сценарий 1 это проверяет: новый критерий был бы отклонён валидацией до показа
отчёта. Поднимать версию чек-листа ради непроверенной рубрики рано — проценты
версий 1.1 и 1.2 несопоставимы, и прошлые прогоны пришлось бы пересчитывать.
Поэтому раздел измеряет, объясняет и питает 8.1, но в шкалу не входит.

Что он отвечает на самом деле. Четыре типа — это четыре вопроса в голове
покупателя, и пустой тип означает конкретный незакрытый вопрос, а не «мало
контента»:

    на нишу        «Мне это вообще зачем?»
    на эксперта    «Почему именно он?»
    на продукт     «Что я получу и как это работает?»
    на возражения  «Дорого, не сработает, нет времени»

Разметка независимая: один материал может греть и на нишу, и на возражение,
поэтому доли по типам не обязаны давать 100%.

**Главное здесь — где прогрев лежит, а не сколько его.** Прогрев в ленте
видят только те, кто листал её в тот момент: материал уходит вниз и новому
посетителю не показывается. Постоянная витрина — закреплённые публикации
и актуальные, их видит каждый, кто зашёл на профиль впервые. Тип, который
есть только в ленте, для нового человека отсутствует.

Закреплённые публикации текущим сбором не определяются (см. `collect.py`,
`PINNED_DETECTABLE`), поэтому раздел говорит о них «не проверено»,
а не делает вид, что их нет.
"""
from __future__ import annotations

from typing import Any

from .passport import Passport
from .signals import (WARMUP_COVER, WARMUP_GAP, WARMUP_QUESTION,
                      WARMUP_RU, WARMUP_TYPES)


def _marks(it: dict) -> dict[str, str]:
    """Тип прогрева → его цитата. Поддерживает разметку прежней формы."""
    out: dict[str, str] = {}
    for w in it.get("warmups") or []:
        if isinstance(w, dict) and w.get("type"):
            out[w["type"]] = (w.get("quote") or "").strip()
        elif isinstance(w, str):
            out.setdefault(w, "")
    return out


def coverage(sig: dict, p: Passport, offers: list[dict] | None = None) -> dict[str, Any]:
    """Прогревы по размещениям: актуальные, лента, закреплённые."""
    content = sig.get("content") or {}
    items = content.get("items") or []
    folders = (sig.get("highlights") or {}).get("folders") or []

    if not items and not folders:
        return {"available": False,
                "reason": "Материалы в этом разборе не размечались, "
                          "поэтому о прогревах вывода нет."}

    # Дубли и части одного поста самостоятельными материалами не считаются.
    uniq: dict[str, dict] = {}
    for it in items:
        sid = p.resolve(it.get("source_id") or "")
        if sid and not (it.get("duplicate_of") or "").strip():
            uniq.setdefault(sid, it)

    feed_types = {t for it in uniq.values() for t in _marks(it)}
    hl_types = {t for f in folders for t in _marks(f)}

    # Какие папки закрывают какой тип — чтобы назвать их поимённо.
    by_type: dict[str, list[str]] = {}
    for f in folders:
        for t in _marks(f):
            by_type.setdefault(t, []).append(f.get("title") or "без названия")

    types = []
    for t in WARMUP_TYPES:
        in_feed = sum(1 for it in uniq.values() if t in _marks(it))
        types.append({
            "id": t,
            "name": WARMUP_RU[t],
            "question": WARMUP_QUESTION[t],
            "cover": WARMUP_COVER[t],
            "gap": WARMUP_GAP[t],
            "in_highlights": t in hl_types,
            "folders": by_type.get(t, []),
            "in_feed": in_feed,
            "feed_share": (round(100 * in_feed / len(uniq), 1)
                           if uniq else None),
        })

    missing = [x for x in types if not x["in_highlights"] and not x["in_feed"]]
    feed_only = [x for x in types if not x["in_highlights"] and x["in_feed"]]
    permanent = [x for x in types if x["in_highlights"]]

    kinds = {(o.get("kind") or "unknown") for o in (offers or [])}
    paid_note = ""
    if offers and "paid_product" not in kinds:
        paid_note = ("Платного продукта в разобранных материалах нет, поэтому "
                     "прогрев на продукт ведёт к бесплатным материалам: "
                     "человек узнаёт, что внутри вебинара, но не что купить.")

    return {
        "available": True,
        "intro": "Прогрев — материалы, которые отвечают на вопросы покупателя "
                 "до того, как он их задаст. Важно не только, есть ли тип, "
                 "но и где он лежит: ленту новый посетитель не листает, "
                 "он смотрит закреплённые и актуальные.",
        "paid_note": paid_note,
        "types": types,
        "folders_total": len(folders),
        "feed_total": len(uniq),
        "pinned_known": False,
        "pinned_note": "Закреплённые публикации в этом разборе не определяются: "
                       "Instagram не отдаёт признак закрепа через сбор. "
                       "Что в них — не проверено.",
        "summary": _summary(permanent, feed_only, missing, len(folders)),
        "scope": p.scope_caveat(("C",)),
    }


def _summary(permanent: list, feed_only: list, missing: list,
             folders: int) -> str:
    """Одна фраза: что видит новый посетитель, а что только листавшие."""
    parts = []
    if permanent:
        # «Закрыто» утверждало бы, что вопрос снят. Мы видим только, что
        # материалы по теме есть, — этого для вывода о снятом сомнении мало.
        parts.append(f"В актуальных ({folders} "
                     f"{'папка' if folders == 1 else 'папок'}) найдены "
                     f"материалы по {len(permanent)} из {len(WARMUP_TYPES)} "
                     f"типов: " + ", ".join(x["name"] for x in permanent) + ".")
    else:
        parts.append("В актуальных не закрыт ни один тип прогрева — "
                     "новый посетитель не получает ответа ни на один вопрос.")
    if feed_only:
        parts.append("Только в ленте: "
                     + ", ".join(x["name"] for x in feed_only)
                     + " — эти материалы видят лишь те, кто листал ленту "
                       "в тот момент.")
    if missing:
        parts.append("Нигде не найдено: "
                     + ", ".join(x["name"] for x in missing) + ".")
    return " ".join(parts)
