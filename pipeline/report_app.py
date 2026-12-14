#!/usr/bin/env python3
"""
Данные для отчёта-приложения: три экрана — обзор, проверки, доработки.

Отличие от прежнего отчёта не в оформлении. Прежний показывал результат
проверки по чек-листу; этот показывает **элементы профиля** — шапку,
закрепы, актуальные, контент, предложения, кейсы — и для каждого говорит,
что с ним не так и что сделать. Пункты чек-листа становятся внутренним
устройством, а не тем, что читает человек.

Здесь нет оценок и процентов. ТЗ v2: «Для первой доработки рекомендуется
обойтись картой статусов без общего процента», и «Не делать количество
исправлений главным показателем качества блога».

Статус элемента — худший из статусов его пунктов. Это намеренно: элемент,
где одна проверка не пройдена, а три в порядке, требует внимания, и усреднять
его до «в основном хорошо» значит прятать находку.
"""
from __future__ import annotations

import re
from urllib.parse import quote
from typing import Any

from . import result as R
from .hltopics import HIDDEN_SAY
from .checklist import BY_ID

#: Элемент профиля → пункты чек-листа, которые его описывают.
#: Один пункт может принадлежать только одному элементу: иначе одна находка
#: показалась бы двумя задачами (ТЗ v2, §7).
ELEMENTS = (
    {"id": "bio", "name": "Шапка", "icon": "user",
     "about": "Что видит человек в первые секунды",
     "criteria": ("3.1", "3.2", "4.3")},
    # Закрепы скрыты (решение Ланы, 27.10.2026): сбор их пока не определяет,
    # а пустая плитка «не проверено» ничего не даёт. Вернуть — раскомментировать
    # и включить PINNED_DETECTABLE.
    # {"id": "pinned", "name": "Закрепы", "icon": "pin",
    #  "about": "Первое, что открывают после шапки",
    #  "criteria": ()},
    {"id": "highlights", "name": "Актуальные", "icon": "circle",
     "about": "Постоянная витрина: её видит каждый новый посетитель",
     "criteria": ("5.1", "5.2", "5.4", "5.3", "6.1", "6.2", "6.3", "6.4")},
    {"id": "content", "name": "Лента", "icon": "image",
     "about": "О чём лента и ведёт ли она к продуктам",
     "criteria": ("1.1", "7.1", "7.3", "7.2")},
    {"id": "offer", "name": "Что продаёт блог", "icon": "tag",
     "about": "Что продаётся и как это купить",
     "criteria": ("10.1", "10.2", "10.3", "10.4", "2.1", "2.2")},
)

#: Что проверяется в закрепах. Пунктов чек-листа для них нет: закрепы
#: не определяются сбором, и раздел существует, чтобы сказать об этом
#: и показать, что проверка даст (ТЗ v2, §5.2).
PINNED_FUNCTIONS = (
    ("Прогрев на автора", "Опыт, подход, основания доверять"),
    ("Прогрев на продукт", "Задача, результат и формат"),
    ("Вход в воронку", "Как начать и что будет дальше"),
)

#: Статус элемента. Порядок — от худшего: он же задаёт, какой победит.
STATUS = {
    # «Не выполнено» про чужой блог звучало как оценка за задание
    # (разбор интерфейса глазами клиента, 28.10.2026).
    "failed": ("Нет", "warn"),
    "partial": ("Частично", "warn"),
    "insufficient_data": ("Нет данных", "unknown"),
    "not_applicable": ("Неприменимо", "muted"),
    "passed": ("В порядке", "ok"),
}
#: Плитка элемента и карточка продукта: «Нет» у целого блока читается
#: как «блока нет», поэтому у них своё слово для худшего статуса.
TILE_LABEL = {"failed": "Нужно доработать"}

#: Заголовок доработки — действие, а не формулировка проверки:
#: «Указана цена…» в списке доработок читалось как уже сделанное.
FIX_TITLE = {
    "1.1": "Назови, для кого продукт",
    "1.2": "Назови задачи и проблемы аудитории",
    "2.1": "Назови, чем ты отличаешься от других",
    "2.2": "Объясни, что эти отличия дают клиенту",
    "3.1": "Допиши в шапку, кто ты и что продаёшь",
    "3.2": "Скажи в шапке, что человек получит",
    "4.1": "Сделай так, чтобы ссылка вела туда, куда обещает",
    "4.2": "Покажи следующий шаг после перехода по ссылке",
    "4.3": "Подпиши ссылки: куда ведёт каждая",
    "4.4": "Убери тупики на пути от шапки до заявки",
    "5.1": "Расскажи в актуальных, кто ты",
    "5.2": "Объясни, как проходит работа",
    "5.3": "Добавь отзывы клиентов в актуальные",
    "5.4": "Проведи через все 5 этапов прогрева в актуальных",
    "6.1": "Подтверди свой опыт",
    "6.2": "В кейсах скажи, с чем пришёл клиент",
    "6.3": "В кейсах покажи, что делали",
    "6.4": "В кейсах покажи результат",
    "7.1": "Свяжи публикации с продуктом",
    "7.2": "Ответь в публикациях на вопросы из комментариев",
    "7.3": "Публикуй хотя бы раз в неделю",
    "10.1": "Объясни, что даст продукт",
    "10.2": "Распиши, что входит в продукт",
    "10.3": "Укажи цену или как её узнать",
    "10.4": "Напиши, как купить или записаться",
}

_ORDER = ("failed", "partial", "insufficient_data", "not_applicable", "passed")

#: Куда добавлять — по источникам, которые читает пункт.
PLACE = {"P": "Шапка", "C": "Публикации", "H": "Актуальные",
         "M": "Комментарии", "S": "Stories", "R": "Страница перехода"}


#: Пояснение к 5.4: что такое архитектура прогрева. Показывается
#: раскрывашкой с инфографикой: путь от холодного знакомства к целевому
#: действию и пять аспектов, которые этот путь проходит. Аспекты те же,
#: что проверяются ниже, и в том же порядке — иначе схема и список
#: читались бы как две разные модели.
WARMUP_ARCH = {
    "title": "Что такое прогрев",
    "definition": "Прежде чем купить, человек проходит пять шагов доверия: "
                  "понимает, что тема про него, верит, что автор в ней "
                  "разбирается, узнаёт автора как человека, понимает, как "
                  "устроен продукт, и снимает свои сомнения. Прогрев — это "
                  "материалы, которые проводят по каждому шагу.",
    "start": "Холодное знакомство",
    "finish": "Целевое действие",
    "finish_sub": "покупка, регистрация или подписка",
    "rows": [
        {"n": "1", "temp": "Холодный", "name": "Ниша и проблема",
         "shift": "«меня это не касается» → «это про меня, и это чего-то стоит»"},
        {"n": "2", "temp": "Холодный", "name": "Эксперт",
         "shift": "«ещё один из интернета» → «он правда это умеет»"},
        {"n": "3", "temp": "Тёплый", "name": "Личность",
         "shift": "«незнакомый человек» → «я его немного знаю»"},
        {"n": "4", "temp": "Тёплый", "name": "Продукт и метод",
         "shift": "«непонятно, что я куплю» → «понятно, как это устроено»"},
        {"n": "5", "temp": "Горячий", "name": "Возражения",
         "shift": "«да, но…» → «понятно, это мой случай»"},
    ],
}


#: Пояснение к пункту: нужно, когда название пункта ссылается на модель,
#: которой человек может не знать. Показывается перед списком проверок.
CRIT_INTRO = {
}


#: Как называть источник в подписи к доказательству.
SOURCE_NAME = {"C": "публикация", "H": "актуальное", "P": "шапка профиля",
               "M": "комментарии", "S": "stories", "R": "страница перехода"}


def evidence(refs, p) -> list[dict]:
    """Доказательства под выводом: цитата и ссылка на материал.

    Вывод без источника человек проверить не может, и отчёт превращается
    в мнение. Поэтому каждый пункт несёт то, на чём он построен: дословную
    цитату и ссылку туда, откуда она взята.
    """
    out, seen = [], set()
    for r in refs or []:
        sid = p.resolve(r.source_id) or r.source_id
        unit = p.units.get(sid)
        quote = " ".join((r.quote or "").split())
        key = (sid, quote[:60])
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "quote": quote,
            "url": (unit.permalink if unit else "") or "",
            "where": SOURCE_NAME.get(unit.source_type if unit else "", "материал"),
        })
    return [e for e in out if e["quote"] or e["url"]]


def _worst(statuses: list[str]) -> str:
    for s in _ORDER:
        if s in statuses:
            return s
    return "passed"


def _collect(run: R.Run) -> dict[str, list]:
    """Пункты по идентификатору: все предложения вместе."""
    out: dict[str, list] = {}
    for offer in run.offers:
        for c in offer.results:
            out.setdefault(c.criterion_id, []).append((offer, c))
    return out


#: Склонение названий источников для строки «где искали».
SOURCE_PLURAL = {"C": ("публикация", "публикации", "публикаций"),
                 "H": ("актуальное", "актуальных", "актуальных"),
                 "P": ("шапка профиля", "шапки профиля", "шапок профиля"),
                 "M": ("комментарий", "комментария", "комментариев"),
                 "S": ("stories", "stories", "stories"),
                 "R": ("страница перехода", "страницы перехода",
                       "страниц перехода")}


def searched(ids, p) -> str:
    """Чем подкреплён вывод «не найдено»: что именно просмотрели.

    У отсутствия нет цитаты, и оставить такой вывод без источника значит
    просить верить на слово. Вместо цитаты показывается объём поиска.
    """
    counts: dict[str, int] = {}
    for sid in ids or []:
        unit = p.units.get(p.resolve(sid) or sid)
        if unit:
            counts[unit.source_type] = counts.get(unit.source_type, 0) + 1
    parts = []
    for t, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        forms = SOURCE_PLURAL.get(t)
        parts.append(f"{n} {R.plural(n, *forms)}" if forms else f"{n} × {t}")
    return ", ".join(parts)


def _links(check: dict, p) -> dict:
    """Названия папок в строке проверки — со ссылками на сами актуальные."""
    names = check.get("folders") or []
    if not names:
        return check
    by_title = {u.text: u.permalink for u in p.units.values()
                if u.source_type == "H" and u.text and u.permalink}
    return {**check,
            "folder_links": [{"name": n, "url": by_title.get(n, "")}
                             for n in names]}


def _scale(c) -> dict | None:
    m = next(iter(c.measurements or []), None)
    if not m or not m.evaluated_count:
        return None
    return {"n": m.matched_count, "total": m.evaluated_count,
            "share": round(100 * m.matched_count / m.evaluated_count),
            "label": "публикаций связаны с продуктом или услугой"}


def audience(run: R.Run, page: dict, sig: dict) -> dict | None:
    """Кому адресован блог и какие потребности аудитории мы увидели.
    Это вывод обо всём блоге, поэтому он стоит в общем саммари, а не
    в одном элементе (решение Ланы, 27.10.2026). Статус — пункта 1.2."""
    tasks = [t for t in ((sig or {}).get("page") or {}).get("audience_tasks") or []
             if (t.get("value") or "").strip()]
    who = _v((page or {}).get("audience"))
    pairs = _collect(run).get("1.2") or []
    if not tasks and not who and not pairs:
        return None
    st = _worst([c.status for _, c in pairs]) if pairs else "insufficient_data"
    items = []
    for t in tasks:
        ev = evidence([R.EvidenceRef(source_id=t.get("source_id") or "",
                                     quote=t.get("quote") or "")], run.passport)
        items.append({"text": t.get("value"),
                      "generic": t.get("specificity") == "generic",
                      "quote": ev[0]["quote"] if ev else "",
                      "url": ev[0]["url"] if ev else ""})
    return {"who": who, "tasks": items, "status": st,
            "label": STATUS[st][0], "tone": STATUS[st][1],
            "searched": "" if items else searched(
                pairs[0][1].searched_source_ids if pairs else [], run.passport)}


def _one(cid: str, pairs: list, run: R.Run) -> dict:
    """Один пункт для человека. Если результат по предложениям расходится,
    внутри показываются частные случаи, а не шесть одинаковых строк."""
    spec = BY_ID[cid]
    worst = _worst([c.status for _, c in pairs])
    lead = next(c for _, c in pairs if c.status == worst)
    texts = {(c.observation or c.reason) for _, c in pairs}
    return {
        "id": cid, "title": spec.title, "intro": CRIT_INTRO.get(cid, ""),
        # Объяснение модели, которую человек может не знать: свёрнуто
        # в раскрывашку с инфографикой, чтобы не заслонять находки.
        "arch": WARMUP_ARCH if cid == "5.4" else None,
        # 7.1 — шкалой: сколько публикаций ведут к продукту. Доля читается
        # быстрее, чем фраза «связь прослеживается в N материалах».
        "scale": _scale(lead) if cid == "7.1" else None,
        "status": worst, "label": STATUS[worst][0], "tone": STATUS[worst][1],
        "text": lead.observation or lead.reason,
        "why": lead.why, "ideal": _ideal(spec), "value": spec.value,
        # На чём построен вывод: цитата и ссылка на материал.
        "evidence": evidence(lead.evidence_refs, run.passport),
        # У вывода «не найдено» цитаты нет: вместо неё — объём поиска.
        "searched": searched(lead.searched_source_ids, run.passport),
        # Поимённые проверки внутри пункта: вопросы покупателя, элементы
        # состава, типы призывов. Без них «3 из 4» ничего не говорит.
        "checks": [_links(c, run.passport)
                   for c in (lead.mandatory_checks or [])
                   if c.get("question") or c.get("text")],
        "cases": ([{"offer": o.name, "text": c.observation or c.reason,
                    "label": STATUS[c.status][0], "tone": STATUS[c.status][1]}
                   for o, c in pairs]
                  if len(texts) > 1 and len(run.offers) > 1 else []),
    }


#: Раздел «Доказательства» в «Актуальных»: в этом порядке.
SOCIAL = ("5.3", "6.1", "6.2", "6.3", "6.4")

#: Пункты «Предложения», которые проверяются для каждого продукта
#: отдельно. Их показываем карточкой продукта, а не списком продуктов
#: внутри пункта: человек думает о своём продукте, а не о номере проверки.
#: Остальные пункты элемента (особенности автора) общие для всех.
PER_OFFER = ("10.1", "10.2", "10.3", "10.4")

KIND = {"lead_magnet": "Лид-магнит", "paid_product": "Платный продукт",
        "unknown": "Не обозначено"}


def _v(x) -> str:
    """Значение поля контекста: объект {value, basis} или строка.
    Выведенное, а не заявленное автором, помечается."""
    if isinstance(x, dict):
        v = (x.get("value") or "").strip()
        return f"{v} (предположение)" if v and x.get("basis") == "inferred" else v
    return (x or "").strip() if isinstance(x, str) else ""


def _card_label(st: str, src: dict, checks: list[dict]) -> str:
    """Метка карточки продукта. Если платность не обозначена и не хватает
    только цены, это вопрос к автору, а не провал: бесплатному каналу
    цена не нужна (разбор глазами клиента, 28.10.2026)."""
    bad = {c["id"] for c in checks if c["status"] in ("failed", "partial")}
    if (src.get("kind") or "unknown") == "unknown" and bad == {"10.3"}:
        return "Уточни, платно ли"
    return TILE_LABEL.get(st, STATUS[st][0])


def offer_cards(run: R.Run, grouped: dict, page: dict) -> list[dict]:
    """Карточка на каждый продукт: что о нём нашли и его проверки."""
    raw = {o.get("offer_id"): o for o in (page or {}).get("offers") or []}
    out = []
    for offer in run.offers:
        src = raw.get(offer.offer_id, {})
        entries = [e for e in src.get("entry_points") or [] if e]
        facts = [["Что это", _v(src.get("product_type"))],
                 ["Вид", KIND.get(src.get("kind") or "", "")],
                 ["Польза", _v(src.get("benefit"))],
                 ["Формат", _v(src.get("format"))],
                 ["Цена", _v(src.get("price"))],
                 ["Как получить", "; ".join(entries) if entries
                  else _v(src.get("target_action"))]]
        lt = raw.get(src.get("leads_to") or "")
        checks = [_one(cid, [(o, c) for o, c in pairs
                             if o.offer_id == offer.offer_id], run)
                  for cid, pairs in grouped.items()
                  if cid in PER_OFFER and any(o.offer_id == offer.offer_id
                                              for o, _ in pairs)]
        st = _worst([c["status"] for c in checks]) if checks else "passed"
        if lt and src.get("kind") != "paid_product":
            facts.append(["Ведёт к", lt.get("name", "") + (
                " (предположение)" if src.get("leads_to_basis") == "inferred"
                else "")])
        out.append({"id": offer.offer_id, "name": offer.name,
                    "kind": src.get("kind") or "unknown",
                    "facts": [f for f in facts if f[1]],
                    "status": st, "label": _card_label(st, src, checks),
                    "tone": STATUS[st][1], "checks": checks})
    # Что приводит к каждому платному продукту: бесплатные материалы
    # со ссылкой leads_to. Платное — первым, бесплатное — отдельной группой
    # (решение Ланы, 27.10.2026: один продукт ≠ его кодовые слова).
    for card in out:
        card["feeders"] = [
            {"name": o.get("name"),
             "entry": "; ".join(e for e in o.get("entry_points") or [] if e),
             "guess": o.get("leads_to_basis") == "inferred"}
            for o in raw.values() if o.get("leads_to") == card["id"]
            and o.get("offer_id") != card["id"]]
    rank = {"paid_product": 0, "unknown": 1, "lead_magnet": 2}
    out.sort(key=lambda c: rank.get(c["kind"], 1))
    return out


def elements(run: R.Run, diag: dict, page: dict | None = None) -> list[dict]:
    by_id = _collect(run)
    cases = diag.get("cases") or {}
    warm = diag.get("warmups") or {}
    out = []
    for el in ELEMENTS:
        items = [(o, c) for cid in el["criteria"] for o, c in by_id.get(cid, [])]
        if el["id"] == "pinned":
            out.append({**el, "status": "insufficient_data",
                        "label": STATUS["insufficient_data"][0],
                        "tone": STATUS["insufficient_data"][1],
                        "note": "Instagram не отдаёт признак закрепа через "
                                "сбор. Пришли ссылки на закреплённые "
                                "публикации — проверим.",
                        "functions": [{"n": f"{i+1:02d}", "title": t,
                                       "about": a}
                                      for i, (t, a) in enumerate(PINNED_FUNCTIONS)],
                        "criteria": []})
            continue
        # Пункт повторяется по числу предложений. Для человека это один
        # пункт: внутри него перечисляются предложения, если результат
        # по ним расходится.
        grouped: dict[str, list] = {}
        for o, c in items:
            grouped.setdefault(c.criterion_id, []).append((o, c))
        # Статус плитки — только по проверенному. «Не проверено» у одного
        # пункта не должно перекрывать найденное в остальных: плитка
        # «Не проверено» читается как «блок не смотрели» (Лана, 27.10.2026).
        # Если проверенного нет совсем, плашки нет.
        checked = [c.status for _, c in items
                   if c.status in ("failed", "partial", "passed")]
        # Всё пройдено — «В порядке», всё провалено — «Нужно доработать»,
        # иначе (смесь или частичные) — «Частично» (Лана, 27.10).
        st = ("none" if not checked
              else "passed" if set(checked) == {"passed"}
              else "failed" if set(checked) == {"failed"}
              else "partial")
        # Отсутствие кейсов клиентов — находка раздела «Доказательства».
        # Пункты 6.2–6.4 при этом «неприменимы», чтобы не штрафовать трижды
        # за один пробел, но сам элемент неприменимым назвать нельзя:
        # читатель прочтёт это как «проверять нечего», а проверять есть что.
        if el["id"] == "highlights" and cases.get("available") and not cases.get("client"):
            st = "partial" if st in ("passed", "not_applicable") else st
        # Разделы без баллов показываются внутри своего элемента: линии
        # и прогревы — это про контент, кейсы — про доверие. Отдельными
        # экранами они висели бы без связи с тем, что исправлять.
        extra = []
        alert = ""
        if el["id"] == "content":
            extra = ["lines", "feedwarm"]
            # Ни одна публикация не объясняет продукт — лента не может быть
            # «В порядке», даже если остальные пункты пройдены: иначе плитка
            # спорит со сводкой по прогревам ниже (28.10.2026).
            fw = diag.get("feed_warmups") or {}
            prod = next((r for r in fw.get("rows") or []
                         if r.get("name") == "Продукт"), None)
            if fw.get("available") and prod and not prod.get("count"):
                alert = ("Ни одна публикация в ленте не объясняет, как "
                         "устроен продукт и что в него входит. Подробности — "
                         "в сводке по прогревам ниже.")
                st = "partial" if st == "passed" else st

        products = []
        if el["id"] == "offer":
            products = offer_cards(run, grouped, page or {})
            grouped = {cid: v for cid, v in grouped.items()
                       if cid not in PER_OFFER}
        # «Доказательства» внутри «Актуальных»: отзывы в папках (5.3), разбор
        # каждого отзыва и кейса и проверки доверия 6.1–6.4 — одним разделом
        # (решение Ланы, 27.10.2026). Отдельного элемента «Доказательства» нет.
        groups = []
        if el["id"] == "highlights":
            # Основания доверия — опыт автора, а не результаты клиентов:
            # показываются под строкой «Прогрев к эксперту» (решение Ланы,
            # 27.10.2026), а не в «Доказательствах».
            trust = cases.get("trust") or []
            for cid, pairs in grouped.items():
                if cid != "5.4":
                    continue
                for o, c in pairs:
                    for chk in c.mandatory_checks or []:
                        if chk.get("question") == "Прогрев к эксперту" and trust:
                            chk["trust"] = trust
            def one(ids):
                return [_one(cid, grouped[cid], run)
                        for cid in ids if cid in grouped]
            # 6.2–6.4 раскрываются внутри карточки «Кейсы»: это три вопроса
            # к одним и тем же историям, а не три отдельных находки.
            groups = [{"title": "Доказательства", "shows": ["cases"],
                       "criteria": one(("5.3",)),
                       "case_checks": one(("6.2", "6.3", "6.4")),
                       "after": one(("6.1",))}]
            grouped = {cid: v for cid, v in grouped.items()
                       if cid not in SOCIAL}
        out.append({**el, "status": st,
                    "label": TILE_LABEL.get(st, STATUS.get(st, ("", ""))[0]),
                    "tone": STATUS.get(st, ("", ""))[1], "note": "",
                    "alert": alert, "shows": extra,
                    "products": products, "groups": groups,
                    "criteria": [_one(cid, pairs, run)
                                 for cid, pairs in grouped.items()]})
    return out


#: Полнота кейсов — внутри три проверки, в «Что доработать» и в главном
#: выводе одна (Лана, 10.11.2026: «кейсы представлены полно или нет»).
CASE_IDS = ("6.2", "6.3", "6.4")
CASE_TAIL = {"6.2": "не сказано, с чем пришёл клиент",
             "6.3": "не сказано, что делали",
             "6.4": "итог не показан"}


def _cases_found(by: dict) -> str:
    """Чего не хватает в кейсах — одной фразой по трём проверкам."""
    rows = []
    for cid in CASE_IDS:
        c = next((c for _, c in by.get(cid) or []
                  if c.status in ("failed", "partial")), None)
        if c is None:
            continue
        n, m = _m(c)
        if m and n == m:        # признак у всех — «Частично» за то, что спрятаны
            continue
        rows.append(f"в {m - n} из {m} {CASE_TAIL[cid]}" if m > 1
                    else CASE_TAIL[cid])
    hid = any(c.action for cid in CASE_IDS for _, c in by.get(cid) or []
              if c.status == "partial")
    out = ("Кейсы описаны не полностью: " + "; ".join(rows) + "."
           if rows else "")
    return " ".join(x for x in (out, HIDDEN_SAY["cases"] if hid else "") if x)


def fixes(run: R.Run, diag: dict, page: dict | None = None) -> list[dict]:
    """Доработки: что найдено, что добавить, куда и на каком основании."""
    by_id = _collect(run)
    kinds = {o.get("offer_id"): o.get("kind") or "unknown"
             for o in (page or {}).get("offers") or []}
    seen: dict[str, dict] = {}
    for cid, pairs in by_id.items():
        spec = BY_ID[cid]
        if spec.manual_only:
            continue
        gaps = [(o, c) for o, c in pairs if c.status in ("failed", "partial")]
        if not gaps:
            continue
        worst = _worst([c.status for _, c in gaps])
        quote = next((e.quote for _, c in gaps for e in c.evidence_refs
                      if e.quote), "")
        lead = gaps[0][1]
        found = lead.observation or lead.reason
        # У 10.2 в why — чего именно не хватает: без этого «3 из 4
        # элементов состава» не говорит, что дописать.
        if cid == "10.2" and lead.why and lead.why not in found:
            w = lead.why.rstrip(".")
            w = w.replace("Не хватает: Не", "Не хватает: не")
            found = f"{found} {w}."
        title = FIX_TITLE.get(cid, spec.title)
        # Цена у продукта, про который неизвестно, платный ли он, —
        # вопрос, а не требование.
        if cid == "10.3" and all(kinds.get(o.offer_id, "unknown") == "unknown"
                                 for o, _ in gaps):
            title = "Если это платно — укажи цену или как её узнать"
        # Суть пункта есть, но спрятана в общей папке актуальных:
        # заголовок — что вынести и куда (Лана, 19.11.2026).
        hid = next((c.action for _, c in gaps if c.action), "")
        if hid and worst == "partial":
            title = hid
        seen[cid] = {
            "id": cid,
            "title": title,
            # Важность предварительная: без брифа цель блога не установлена,
            # и называть пункт критичным не на чем (ТЗ v2, §7).
            "priority": "Важно" if worst == "failed" else "Желательно",
            "tone": "warn" if worst == "failed" else "soft",
            "offers": [o.name for o, _ in gaps] if len(run.offers) > 1 else [],
            "all_offers": len(gaps) == len(run.offers),
            "found": found,
            "add": _ideal(spec),
            "why": spec.value,
            "where": [PLACE[s] for s in spec.required_sources
                      if s in PLACE and s not in ("S", "R", "M")],
            "evidence": quote,
            "cases": [{"offer": o.name, "text": c.observation or c.reason}
                      for o, c in gaps] if len(gaps) > 1 else [],
        }
    # 6.2–6.4 — одна карточка «Кейсы» на месте первой из них.
    case_ids = [c for c in CASE_IDS if c in seen]
    if case_ids:
        head = seen[case_ids[0]]
        worst = "failed" if any(seen[c]["priority"] == "Важно"
                                for c in case_ids) else "partial"
        head.update(
            title="Опиши кейсы полностью",
            priority="Важно" if worst == "failed" else "Желательно",
            tone="warn" if worst == "failed" else "soft",
            found=_cases_found(by_id) or head["found"],
            add=("В каждом кейсе три части: с чем пришёл клиент, что "
                 "делали и какой получился результат — на фото, в цифрах "
                 "или словами, что изменилось."),
            cases=[])
        for c in case_ids[1:]:
            del seen[c]
    order = {"failed": 0, "partial": 1}
    # Порядок — по критичности для продажи, тот же, что в «Главном»:
    # сначала невыполненное, внутри — по GAP_ORDER (Лана, 27.10.2026).
    rank = {cid: i for i, cid in enumerate(GAP_ORDER)}
    return sorted(seen.values(),
                  key=lambda x: (0 if x["priority"] == "Важно" else 1,
                                 rank.get(x["id"], len(rank))))


#: Заявка на CustDev из карточки аудитории: номер WhatsApp в одном месте.
CUSTDEV_WHATSAPP = "79257094511"
CONSULT_MESSAGE = ("Здравствуйте! Хочу записаться на консультацию "
                   "к продюсеру-маркетологу по итогам аудита @{u}")
CUSTDEV_MESSAGE = ("Здравствуйте! Хочу заказать CustDev — исследование "
                   "своей аудитории. Мой аккаунт: @{u}")


#: Главная карточка: фразы согласованы с Ланой 27.10.2026. Порядок ключей
#: в GAP_ORDER — важность для продажи, в GOOD_ORDER — порядок «что работает».
#: Ключ «paid» — не пункт чек-листа: правило «платного продукта не видно».
GAP_ORDER = ("noproduct", "paid", "nolink", "5.3", "10.3", "10.4", "10.1", "10.2", "3.1", "3.2",
             "6.1", "7.1", "7.3", "5.2", "5.4", "6.2", "6.3", "6.4", "1.1", "1.2",
             "2.1", "2.2", "5.1", "7.2", "4.3")
GOOD_ORDER = ("3.1", "6.1", "7.1", "1.1", "1.2", "2.1", "3.2", "2.2", "5.1",
              "5.2", "5.3", "5.4", "10.1", "10.2", "10.3", "10.4", "6.2",
              "6.3", "6.4", "7.2", "4.3")
#: Раздел отчёта, где разобран пункт: (подпись, id элемента или "").
WHERE = {"noproduct": ("Что продаёт блог", "offer"), "paid": ("Что продаёт блог", "offer"), "nolink": ("Шапка", "bio"), "1.1": ("Лента", "content"),
         "1.2": ("Обзор", ""), "2.1": ("Что продаёт блог", "offer"),
         "2.2": ("Что продаёт блог", "offer"), "3.1": ("Шапка", "bio"),
         "3.2": ("Шапка", "bio"), "4.3": ("Шапка", "bio"),
         "7.1": ("Лента", "content"), "7.2": ("Лента", "content"),
         "7.3": ("Лента", "content"),
         **{k: ("Актуальные", "highlights")
            for k in ("5.1", "5.2", "5.3", "5.4", "6.1", "6.2", "6.3", "6.4")},
         **{k: ("Что продаёт блог", "offer") for k in ("10.1", "10.2", "10.3", "10.4")}}
#: Короткие формы для первой фразы.
STRONG_SHORT = (({"3.1", "1.1", "1.2"}, "понятно говорит, кому он и о чём"),
                # Опыт — только когда он подкреплён (6.1) или рассказан (5.1):
                # «названы особенности» (2.1) опытом не является.
                ({"6.1", "5.1"}, "показывает опыт автора"),
                ({"2.1"}, "называет, чем автор отличается"),
                ({"7.1"}, "связывает контент с продуктом"),
                ({"10.1", "10.2", "10.3", "10.4"}, "понятно объясняет продукты"),
                ({"3.2"}, "обещает понятную пользу"))
GAP_SHORT = {"noproduct": "продукта в профиле нет",
             "paid": "платного продукта в профиле не видно",
             "nolink": "в шапке нет ссылки на запись или контакт",
             "5.3": "отзывов клиентов нет", "10.3": "цены нет",
             "10.4": "непонятно, как купить",
             "10.1": "польза продуктов не объяснена",
             "10.2": "непонятно, что входит в продукты",
             "7.3": "публикации выходят реже раза в неделю",
             **{k: "кейсы описаны не полностью" for k in ("6.2", "6.3", "6.4")}}


def _m(c) -> tuple[int, int]:
    m = next(iter(c.measurements or []), None)
    return (m.matched_count, m.evaluated_count) if m else (0, 0)


def headline(run: R.Run, diag: dict, els: list[dict],
             page: dict | None = None, sig: dict | None = None) -> dict:
    """Главное: одна фраза, что работает и что мешает продажам."""
    by = _collect(run)
    sig, page = sig or {}, page or {}
    n_off = len(run.offers)
    cases = diag.get("cases") or {}

    def status(cid):
        pairs = by.get(cid) or []
        return _worst([c.status for _, c in pairs]) if pairs else None

    def bad_count(cid):
        return sum(1 for _, c in by.get(cid) or []
                   if c.status in ("failed", "partial"))

    def lead(cid):
        pairs = by.get(cid) or []
        st = status(cid)
        return next((c for _, c in pairs if c.status == st), None)

    # ── что работает ──
    def good(cid):
        c = lead(cid)
        if cid == "3.1":
            return "По шапке сразу ясно, кто автор и что предлагает."
        if cid == "6.1":
            tr = [x for x in cases.get("trust") or [] if x.get("text")]

            def of(kind):
                return [x["text"] for x in tr if x.get("kind") == kind]
            # Одно основание: у самого основания внутри бывают запятые,
            # и два подряд читаются как перечень из трёх-четырёх.
            # Цифры опыта — только из свидетельств опыта: цифра в примере
            # работы — не масштаб опыта («серия из 9 ИИ-кадров»,
            # @svetlana_makarova_style, 30.10.2026).
            num = next((x for x in of("experience_evidence")
                        if any(ch.isdigit() for ch in x)), "")
            if num:
                return f"Опыт подкреплён цифрами: {num}."
            best = next(iter(of("case") + of("experience_evidence")), "")
            return (f"Опыт показан на деле: {best}." if best
                    else "Опыт автора подкреплён материалами.")
        if cid == "7.1":
            n, m = _m(c)
            if not m:
                return "Контент связан с продуктом."
            return (f"Больше половины публикаций ({n} из {m}) связаны "
                    f"с продуктом." if n * 2 > m
                    else f"Половина публикаций ({n} из {m}) связана с продуктом.")
        if cid == "2.1":
            f = next((x.get("value") for x in (sig.get("page") or {})
                      .get("features") or [] if x.get("specificity") == "concrete"),
                     "")
            return (f"Названо, чем автор отличается: {f}." if f
                    else "Названо, чем автор отличается.")
        return {"1.1": "Понятно, кому адресован продукт.",
                "1.2": "Названы конкретные задачи аудитории.",
                "2.2": "Объяснено, что эти особенности дают покупателю.",
                "3.2": "В шапке сказано, что человек получит.",
                "4.3": "Понятно, куда ведёт каждая ссылка в шапке.",
                "5.1": "Об авторе можно узнать в актуальных.",
                "5.2": "Объяснено, как устроена работа с автором.",
                "5.3": "В актуальных есть отзывы клиентов.",
                "5.4": "В актуальных закрыты все пять строк прогрева.",
                "6.2": "В кейсах видно, с чем пришёл клиент.",
                "6.3": "В кейсах видно, что делали.",
                "6.4": "В кейсах показан результат.",
                "7.2": "На вопросы из комментариев есть ответы в контенте.",
                "10.1": "У продуктов понятна польза.",
                "10.2": "Раскрыто, что входит в продукты.",
                "10.3": "У всех продуктов указана цена.",
                "10.4": "Понятно, как купить или записаться."}.get(cid, "")

    # ── что мешает ──
    def bad(cid):
        c = lead(cid)
        if cid == "paid":
            return ("Все найденные продукты бесплатные или без обозначенной "
                    "платности, платного продукта не видно.")
        if cid == "nolink":
            return "В шапке нет ссылки на запись или контакт."
        if cid == "7.3":
            return ((c.observation + " " if c and c.observation else "")
                    + "Пока блог молчит, он выпадает из ленты подписчиков.")
        if cid == "noproduct":
            return "Продукт в профиле не найден: не названо, что продаётся."
        if cid == "5.3":
            if status(cid) == "partial":
                return (c.observation if c and c.observation
                        else "Отзывы спрятаны: отдельной папки с отзывами нет.")
            return ("Нет отзывов и кейсов клиентов." if not cases.get("client")
                    else "Нет отзывов клиентов.")
        if cid == "10.1":
            k = bad_count(cid)
            vague = all(c.status == "partial" for _, c in by.get(cid) or []
                        if c.status in ("failed", "partial"))
            # Продукт один — без «у 1 из 1 продуктов» (Лана, 29.10.2026).
            if n_off == 1:
                return ("Польза продукта названа общими словами." if vague
                        else "Польза продукта не объяснена.")
            return (f"У {k} из {n_off} продуктов польза названа общими словами."
                    if vague else f"У {k} из {n_off} продуктов не объяснена польза.")
        if cid in ("10.1", "10.2", "10.3", "10.4"):
            k = bad_count(cid)
            tail = {"10.1": "не объяснена польза",
                    "10.2": "не раскрыто, что внутри",
                    "10.3": "не указана цена или как её узнать",
                    "10.4": "непонятно, как купить"}[cid]
            if n_off == 1:
                return {"10.2": "Не раскрыто, что входит в продукт.",
                        "10.3": "Цена не указана, и не сказано, как её узнать.",
                        "10.4": "Непонятно, как купить."}[cid]
            return f"У {k} из {n_off} продуктов {tail}."
        if cid == "3.1":
            pr = sig.get("profile") or {}
            who = (pr.get("who_element") or {}).get("found")
            return ("По шапке не понять, что продаётся." if who
                    else "По шапке не понять, кто автор.")
        if cid == "7.1":
            n, m = _m(c)
            return (f"Только {n} из {m} публикаций связаны с продуктом."
                    if m else "Контент не связан с продуктом.")
        if cid in ("5.1", "5.2") and c and c.action and c.status == "partial":
            return HIDDEN_SAY[cid]
        if cid == "5.2":
            miss = ((sig.get("page") or {}).get("process") or {}) \
                .get("missing_transition") or ""
            return ("Не объяснено, как устроена работа: " + miss.rstrip(".") + "."
                    if miss else "Не объяснено, как устроена работа.")
        if cid == "5.4":
            def row(x):
                return x.get("question", "").replace("Прогрев к ", "").lower()
            rows = [row(x) for x in (c.mandatory_checks or [])
                    if not x.get("covered")]
            hid = [row(x) for x in (c.mandatory_checks or []) if x.get("hidden")]
            out = []
            if rows:
                out.append("В актуальных нет прогрева: " + ", ".join(rows) + ".")
            if hid:
                out.append("Спрятаны в общих папках: " + ", ".join(hid) + ".")
            return " ".join(out) or "В актуальных закрыты не все строки прогрева."
        if cid in CASE_IDS:
            return _cases_found(by) or "Кейсы описаны не полностью."
        if cid == "4.3":
            n, m = _m(c)
            if not m:
                return "В шапке нет ссылки на запись или контакт."
            if m == 1:
                return "По подписи ссылки в шапке не понять, куда она ведёт."
            return f"Непонятно, куда ведут {m - n} из {m} ссылок в шапке."
        return {"1.1": "Не сказано, кому адресован продукт.",
                "1.2": "Задачи аудитории названы общими словами или не названы.",
                "2.1": "Не названо, чем автор или продукт отличаются.",
                "2.2": "Особенности названы, но не сказано, что они дают "
                       "покупателю.",
                "3.2": "В шапке не сказано, зачем подписываться или покупать.",
                "5.1": "В актуальных нет рассказа об авторе.",
                "6.1": "Опыт автора ничем не подкреплён.",
                "7.2": "Вопросы из комментариев остаются без ответа."}.get(cid, "")

    offers = page.get("offers") or []
    no_paid = bool(offers) and not any(o.get("kind") == "paid_product"
                                       for o in offers)
    st = {cid: status(cid) for cid in set(GAP_ORDER) | set(GOOD_ORDER)
          if cid != "paid"}
    # Нет ни одной ссылки — покупателю некуда перейти: это поднимается
    # сразу после «платного продукта не видно» (Лана, 27.10.2026).
    # Остальные случаи 4.3 остаются на своём месте в конце.
    c43 = lead("4.3")
    no_link = st.get("4.3") == "failed" and c43 is not None and not _m(c43)[1]
    if no_link:
        st["4.3"] = None
    # Продукта нет вовсе: один пункт вместо четырёх «у 1 из 1 продуктов».
    no_product = n_off == 1 and run.offers[0].offer_id == R.NO_OFFER_ID
    if no_product:
        for k in ("10.1", "10.2", "10.3", "10.4"):
            st[k] = None
    # Недочёт только у бесплатных материалов весит меньше недочёта платного
    # продукта: он уходит в конец своей группы (Лана, 27.10.2026).
    kinds = {o.offer_id: o.kind for o in run.offers}

    def free_only(cid):
        bad = [o for o, c in by.get(cid) or [] if c.status in ("failed", "partial")]
        return bool(bad) and all(kinds.get(o.offer_id) == "lead_magnet" for o in bad)

    def ordered(status):
        ids = [c for c in GAP_ORDER if st.get(c) == status]
        return [c for c in ids if not free_only(c)] + [c for c in ids if free_only(c)]

    def one_case(ids):
        """Кейсы — один пункт, сколько бы из 6.2–6.4 ни провалилось."""
        out, seen_case = [], False
        for c in ids:
            if c in CASE_IDS:
                if seen_case:
                    continue
                seen_case = True
            out.append(c)
        return out

    gaps = (["noproduct"] if no_product else []) + \
        (["paid"] if no_paid else []) + (["nolink"] if no_link else []) + \
        ordered("failed") + ordered("partial")
    gaps = one_case(gaps)[:3]
    # Редкие публикации — всегда в «Что мешает продажам», хоть четвёртым
    # пунктом (Лана, 29.10.2026; с 30.10 — любые публикации, не только Reels).
    if st.get("7.3") == "failed" and "7.3" not in gaps:
        gaps.append("7.3")
    goods = [c for c in GOOD_ORDER if st.get(c) == "passed"][:3]

    def item(cid, text):
        label, el = WHERE.get(cid, ("", ""))
        return {"text": text, "where": label, "el": el}

    strong = [t for ids, t in STRONG_SHORT
              if any(st.get(c) == "passed" for c in ids)][:2]
    first = ("Блог " + ", и ".join(strong) + "." if strong else "")
    # Части вывода по отдельности: обзор показывает их списком, а не одним
    # абзацем (Лана, 28.10.2026).
    parts = {"strong": first, "problem": "", "reasons": []}
    if gaps:
        lead_in = ("Но к покупке не ведёт: "
                   if any(st.get(c) == "failed" for c in gaps)
                   or {"paid", "nolink", "noproduct"} & set(gaps)
                   else "Но есть что доработать: ")
        def short_of(c):
            if c == "5.3" and st.get(c) == "partial":
                return "отзывы спрятаны в общей папке"
            if c in CASE_IDS and _cases_found(by) == HIDDEN_SAY["cases"]:
                return "кейсы спрятаны в общей папке"
            if c == "10.3" and bad_count(c) < n_off:
                return "цена указана не у всех продуктов"
            if c in ("10.1", "10.2", "10.4"):
                # С числом: «польза продуктов не объяснена» звучит как
                # «у всех», даже когда это один бесплатный материал из трёх.
                t = bad(c).rstrip(".")
                return t[0].lower() + t[1:]
            return GAP_SHORT.get(c) or bad(c).rstrip(".").lower()
        short = [short_of(c) for c in gaps]
        parts["strong"] = first
        parts["problem"] = lead_in.removeprefix("Но ").rstrip(": ")
        parts["problem"] = parts["problem"][0].upper() + parts["problem"][1:]
        parts["reasons"] = [x[0].upper() + x[1:] for x in short]
        first = (first + " " + lead_in + ", ".join(short) + ".").strip()
        first = first[0].upper() + first[1:]
    elif not first:
        first = "Пробелов, мешающих покупке, не найдено."
    return {
        "text": first, "parts": parts,
        "good": [item(c, good(c)) for c in goods],
        "bad": [item(c, bad(c)) for c in gaps],
    }


def _initials(name: str) -> str:
    """Две буквы из имени. Разделители вроде «Гоар | Ментор» в счёт не идут:
    иначе на аватаре оказывается «Г|»."""
    words = [w for w in re.split(r"[^\w]+", name or "") if w and w[0].isalpha()]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def bio_preview(profile: dict, username: str) -> dict:
    """Шапка как её видит посетитель: выводы по ней читаются рядом
    с оригиналом, а не по памяти."""
    links = profile.get("externalLinks") or [
        {"url": u, "title": ""} for u in profile.get("externalUrls") or []]
    return {
        "u": username,
        "name": profile.get("fullName") or "",
        "bio": profile.get("biography") or "",
        "followers": profile.get("followersCount"),
        "follows": profile.get("followsCount"),
        "posts": profile.get("postsCount"),
        "links": [{"url": l.get("url") or "", "title": l.get("title") or ""}
                  for l in links if l.get("url")],
    }


#: Эталоны с примерами под нишу блога (niche_ideals.py); пусто — общие.
_IDEALS: dict[str, str] = {}


def _ideal(spec) -> str:
    return _IDEALS.get(spec.id) or spec.ideal


def build(run: R.Run, page: dict, profile: dict,
          sig: dict | None = None, ideals: dict | None = None) -> dict:
    _IDEALS.clear()
    _IDEALS.update(ideals or {})
    diag = run.diagnostics or {}
    els = elements(run, diag, page)
    for e in els:
        if e["id"] == "bio":
            e["preview"] = bio_preview(profile, run.profile_id)
        # Папки, которые не читали: без этого «отзывов не найдено» звучит
        # как «отзывов нет нигде» (отбор по названию, 29.10.2026).
        if e["id"] == "highlights" and profile.get("highlightsSkipped"):
            sk = profile["highlightsSkipped"]
            total = profile.get("highlightsTotal") or 0
            e["scope_note"] = (
                f"Проверили {total - len(sk)} из {total} папок: выбрали по "
                "названию те, где обычно рассказывают об авторе, продукте, "
                "отзывах и ответах на вопросы. Не проверяли: "
                + ", ".join(f"«{t}»" if t else "без названия" for t in sk)
                + ". Выводы «не найдено» относятся только к проверенным папкам.")
    return {
        "profile": {
            "u": run.profile_id,
            "name": profile.get("fullName") or "",
            "initials": _initials(profile.get("fullName") or run.profile_id),
            "posts": len([u for u in run.passport.units.values()
                          if u.source_type == "C"]),
            "highlights": len([u for u in run.passport.units.values()
                               if u.source_type == "H"]),
        },
        "headline": headline(run, diag, els, page, sig),
        "audience": audience(run, page, sig or {}),
        "custdev": {"url": "https://wa.me/" + CUSTDEV_WHATSAPP + "?text="
                           + quote(CUSTDEV_MESSAGE.format(u=run.profile_id))},
        "consult": {"url": "https://wa.me/" + CUSTDEV_WHATSAPP + "?text="
                           + quote(CONSULT_MESSAGE.format(u=run.profile_id))},
        "elements": els,
        "fixes": fixes(run, diag, page),
        "diag": diag,
        "collected": (run.collected_at or "")[:10],
        "scope": run.scope,
    }
