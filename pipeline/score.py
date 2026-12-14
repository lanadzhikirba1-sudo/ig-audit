#!/usr/bin/env python3
"""
Применение рубрик ТЗ 1.1 к извлечённым признакам.

Разделение из ТЗ 5.1: признаки и цитаты даёт модель (`signals.py`, `vision.py`),
рубрику применяет код — здесь. Поэтому в этом файле нет обращений к модели
и нет интерпретаций: только правила «нет / часть / все» и «absent / generic /
concrete», счёт долей и проверка достаточности данных.

Три правила, которые соблюдает каждая функция.

**1. Сначала применимость, потом достаточность данных, потом уровень**
(ТЗ 4 дословно). Зависимый критерий не наказывает второй раз за тот же
пробел: нет особенностей — 2.2 неприменим, нет кейсов — 6.2–6.4 неприменимы,
а первичный пробел уже учтён в 2.1 и 6.1.

**2. Признак без цитаты считается ненайденным.** Положительный вывод по ТЗ 4
опирается на материал, а материал — это ссылка на источник. Модель, заявившая
признак без цитаты, не даёт основания для балла.

**3. Ноль требует права на отрицательный вывод.** Перед выставлением нуля
спрашиваем паспорт: проверен ли объём по нужным источникам. Нет — статус
«недостаточно данных» с объяснением, а не ноль. Иначе отчёт сообщает
пользователю про его блог то, чего мы не видели.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from dataclasses import replace as _replace

from . import hltopics as HT
from . import result as R
from .checklist import BY_ID
from .passport import Passport
from .signals import (CONTENT_FUNCTIONS_RU, CTA_TYPES_RU,
                      WARMUP_SUBTYPE_RU as SUB_RU)

#: Типы CTA, пригодные для коммерческого обращения (ТЗ 4.1): призыв поставить
#: лайк не выполняет 10.4.
_COMMERCIAL_CTA = frozenset({"product_enquiry", "purchase_or_booking"})


# ──────────────────────────────  вспомогательное  ─────────────────────────────

def _ok(sig: Any) -> bool:
    """Признак найден и подтверждён цитатой."""
    return bool(sig and sig.get("found") and (sig.get("quote") or "").strip())


def _ref(p: Passport, sig: Any) -> list[R.EvidenceRef]:
    """Ссылка на доказательство с приведением идентификатора к паспорту."""
    if not sig:
        return []
    raw = (sig.get("source_id") or "").strip()
    sid = p.resolve(raw) if raw else None
    if not sid:
        return []
    return [R.EvidenceRef(source_id=sid, quote=(sig.get("quote") or "").strip())]


def _refs(p: Passport, items: Iterable[dict]) -> list[R.EvidenceRef]:
    out, seen = [], set()
    for it in items or []:
        for e in _ref(p, it):
            if (e.source_id, e.quote) not in seen:
                seen.add((e.source_id, e.quote))
                out.append(e)
    return out


def _searched(p: Passport, cid: str) -> list[str]:
    """Что просмотрено по этому критерию — источники требуемых типов."""
    out = []
    for t in BY_ID[cid].required_sources:
        out += [u.source_id for u in p.of_type(t)]
    return out


class _Zero:
    """Ноль, если паспорт это разрешает, иначе «недостаточно данных».

    Вынесено в один объект, потому что правило одинаково для всех критериев,
    а забыть его легко: именно так появляются нули за то, чего мы не смотрели.
    """

    def __init__(self, passport: Passport):
        self.p = passport

    def __call__(self, cid: str, offer_id: str, observation: str,
                 **kw) -> R.CriterionResult:
        ok, why = self.p.may_assert_absence(BY_ID[cid].required_sources)
        kw.setdefault("searched_source_ids", _searched(self.p, cid))
        if not ok:
            # Наблюдение остаётся, но перестаёт звучать как утверждение обо
            # всём профиле: балла нет именно потому, что отсутствие
            # не подтверждено, и текст не вправе его утверждать.
            if observation:
                observation = "По разобранным материалам: " + (
                    observation[0].lower() + observation[1:])
            return R.insufficient(cid, offer_id, why, observation=observation, **kw)
        caveat = self.p.scope_caveat(BY_ID[cid].required_sources)
        return R.failed(cid, offer_id, observation=observation,
                        limitation=caveat, **kw)


# ───────────────────────────  блок 1: ЦА и смыслы  ────────────────────────────

def c_1_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Понятно, для кого продукт."""
    cid, zero = "1.1", _Zero(p)
    a = (sig.get("page") or {}).get("addressee") or {}
    cat, task = a.get("category") or {}, a.get("situation_or_task") or {}

    if not a.get("designated") or a.get("only_everyone"):
        return zero(cid, offer_id,
                    "Адресат продукта в доступных материалах не обозначен "
                    "или описан как «для всех».")
    # В схеме признака есть только цитата — отдельного значения нет,
    # поэтому в наблюдение идёт она.
    if _ok(task):
        return R.passed(cid, offer_id, evidence_refs=_ref(p, task),
                        searched_source_ids=_searched(p, cid),
                        observation="Адресат определён через задачу или "
                                    "ситуацию, а не только через категорию: "
                                    + (task.get("quote") or "")[:160])
    if _ok(cat):
        return R.partial(cid, offer_id, evidence_refs=_ref(p, cat),
                         searched_source_ids=_searched(p, cid),
                         observation="Назван круг адресатов, но без задачи "
                                     "или ситуации, по которой покупатель "
                                     "поймёт, относится ли продукт "
                                     "к нему: " + (cat.get("quote") or "")[:160])
    # Адресат заявлен, но ни категория, ни задача не подтверждены цитатой.
    return R.insufficient(cid, offer_id,
                          "Признак адресата заявлен без дословной цитаты — "
                          "основания для балла нет.",
                          searched_source_ids=_searched(p, cid))


def c_1_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Обозначены потребности аудитории, с которыми работает блог."""
    cid, zero = "1.2", _Zero(p)
    tasks = [t for t in ((sig.get("page") or {}).get("audience_tasks") or [])
             if (t.get("quote") or "").strip()]
    concrete = [t for t in tasks if t.get("specificity") == "concrete"]
    generic = [t for t in tasks if t.get("specificity") == "generic"]

    if not tasks:
        return zero(cid, offer_id,
                    "Потребности аудитории в доступных материалах не названы.")
    m = R.Measurement(cid, "Конкретных потребностей из названных",
                      matched_count=len(concrete), evaluated_count=len(tasks),
                      item_labels=[t.get("value", "") for t in tasks])
    if concrete:
        return R.passed(cid, offer_id, evidence_refs=_refs(p, concrete),
                        searched_source_ids=_searched(p, cid), measurements=[m],
                        observation="Названа конкретная задача аудитории: "
                                    + "; ".join(t.get("value", "")
                                                for t in concrete[:3]))
    return R.partial(cid, offer_id, evidence_refs=_refs(p, generic),
                     searched_source_ids=_searched(p, cid), measurements=[m],
                     observation="Потребности названы только обобщениями "
                                 "без предмета: "
                                 + "; ".join(t.get("value", "")
                                             for t in generic[:3]))


# ──────────────────────────  блок 3: шапка профиля  ───────────────────────────

def c_3_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """На первом экране понятно, кто представлен и что продаётся.

    Считается только по шапке: признаки пришли из прохода, которому
    публикации не показывались.
    """
    cid, zero = "3.1", _Zero(p)
    pr = sig.get("profile") or {}
    who, offer = pr.get("who_element") or {}, pr.get("offer_element") or {}
    found = [x for x in (who, offer) if _ok(x)]

    if not found:
        return zero(cid, offer_id,
                    "По шапке профиля нельзя определить ни кто представлен, "
                    "ни что продаётся.")
    if len(found) == 2:
        return R.passed(cid, offer_id, evidence_refs=_refs(p, found),
                        searched_source_ids=_searched(p, cid),
                        observation="По шапке определяются оба элемента: "
                                    "кто представлен и что продаётся.")
    missing = "что продаётся" if _ok(who) else "кто представлен"
    return R.partial(cid, offer_id, evidence_refs=_refs(p, found),
                     searched_source_ids=_searched(p, cid),
                     observation=f"По шапке определён только один элемент. "
                                 f"Не определено: {missing}.")


def c_3_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Польза подписки или покупки. Без промежуточного балла (ТЗ 4)."""
    cid, zero = "3.2", _Zero(p)
    pr = sig.get("profile") or {}
    promise = pr.get("promise") or pr.get("subscription_promise") or {}
    invites = (pr.get("subscription_invited")
               or pr.get("content_function_claimed")
               or pr.get("offer_in_bio"))

    if pr.get("service_page") and not invites:
        return R.not_applicable(cid, offer_id,
                                "Страница служебная или каталог без функции "
                                "подписки — обещать пользу подписки незачем.",
                                searched_source_ids=_searched(p, cid))
    if not invites:
        # Шапка ничего не обещает и ничего не предлагает — это невыполненное
        # требование, а не «неприменимо» (Лана, 27.10.2026): шапка блога,
        # который продаёт, обязана сказать, зачем оставаться. Неприменимо
        # только служебной странице или каталогу — выше.
        return zero(cid, offer_id,
                    "Шапка не говорит, что человек получит: нет ни обещания "
                    "пользы от подписки, ни предложения купить.")
    if _ok(promise):
        return R.passed(cid, offer_id, evidence_refs=_ref(p, promise),
                        searched_source_ids=_searched(p, cid),
                        observation="В шапке сказано, что человек получит.")
    return zero(cid, offer_id,
                "Шапка зовёт подписаться или перейти, но не говорит, что "
                "человек получит — ни как подписчик, ни как покупатель.")


def _folders(sig: dict) -> list[dict]:
    return (sig.get("highlights") or {}).get("folders") or []


def _no_folders(cid: str, offer_id: str, p: Passport,
                zero) -> R.CriterionResult:
    """Разметки актуальных нет — почему. Три разных исхода, и клиенту
    нужно знать, какой: «нет актуальных» — находка, остальное — нет."""
    if p.status_of("H") == "confirmed_absent":
        return zero(cid, offer_id, "В профиле нет актуальных.")
    units = p.of_type("H")
    if units and not any((u.ocr or "").strip() for u in units):
        n = len(units)
        return R.insufficient(cid, offer_id,
                              f"В профиле {n} {R.plural(n, 'папка', 'папки', 'папок')} "
                              f"актуальных, но текста в кадрах нет — оценить "
                              f"содержание не по чему.",
                              searched_source_ids=_searched(p, cid))
    return R.insufficient(cid, offer_id, "Актуальные получить не удалось.",
                          searched_source_ids=_searched(p, cid))


def _quoted(names) -> str:
    return ", ".join(f"«{n}»" for n in names)


def _need_folder(res: R.CriterionResult, sig: dict, p: Passport,
                 key: str, what: str) -> R.CriterionResult:
    """Суть пункта найдена, но явной папки в актуальных нет — «Частично»
    (Лана, 19.11.2026: «должна быть явная папка, где раскрывается суть
    пункта»). Темы папок не размечены — правило не применяется: судить
    об этом не по чему."""
    if res.status not in (R.PASSED, R.PARTIAL):
        return res
    folders = _folders(sig)
    if folders:
        if not HT.known(folders) or any(HT.is_explicit(f, key) for f in folders):
            return res
    elif p.status_of("H") != "confirmed_absent":
        return res
    note = (f"Но отдельной папки {HT.FOLDER_HINT[key]} в актуальных нет: "
            f"{what} по названиям папок не найти.")
    obs = (res.observation or "").strip()
    if obs and not obs.endswith((".", "!", "?", "»")):
        obs += "."
    return _replace(res, status=R.PARTIAL, action=HT.FIX[key],
                    observation=" ".join(x for x in (obs, note) if x))


#: Названия папок, по которым сразу понятно, что внутри отзывы.
_REVIEW_TITLE = ("отзыв", "review", "feedback", "фидбек", "фидбэк", "благодар",
                 "кейс", "результат", "до/после", "до и после", "до после",
                 "выпускник", "testimonial")


def _is_review_title(title: str) -> bool:
    t = re.sub(r"\s+", " ", title.lower())
    return any(w in t for w in _REVIEW_TITLE)


def c_5_3(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Отзывы клиентов в актуальных. Без промежуточного балла.

    Только отзывы — слова клиента. Истории результата клиента (кейсы)
    разбираются в 6.2–6.4 (решение Ланы, 27.10.2026).

    Актуальные — постоянная витрина: их открывает каждый новый посетитель.
    Отзыв в ленте уходит вниз и из рекомендаций не возвращается, поэтому
    место здесь значит не меньше наличия.
    """
    cid, zero = "5.3", _Zero(p)
    folders = _folders(sig)
    if not folders:
        return _no_folders(cid, offer_id, p, zero)
    found = [(f, r) for f in folders for r in (f.get("reviews") or [])
             if (r.get("quote") or "").strip()
             and (r.get("kind") or "review") == "review"]
    if not found:
        return zero(cid, offer_id,
                    f"В разобранных актуальных ({len(folders)} "
                    f"{'папка' if len(folders) == 1 else 'папок'}) отзывов "
                    f"клиентов не найдено.")
    names = sorted({f.get("title") or "без названия" for f, _ in found})
    refs = [R.EvidenceRef(source_id=p.resolve(str(f.get("id"))) or "",
                          quote=(r.get("quote") or "")[:220])
            for f, r in found[:3]]
    refs = [x for x in refs if x.source_id]
    m = R.Measurement(cid, "Папок с отзывами",
                      matched_count=len(names), evaluated_count=len(folders),
                      item_labels=names)
    # Отзывы в папке с общим названием никто не найдёт: нужна отдельная
    # папка, по названию которой ясно, что там отзывы (Лана, 19.11.2026,
    # @salima_aristaa).
    if HT.known(folders):
        own = sorted({f.get("title") for f, _ in found
                      if HT.is_explicit(f, "5.3")})
    else:                       # старый разбор без тем папок — словарь
        own = sorted({f.get("title") for f, _ in found
                      if _is_review_title(f.get("title") or "")})
    if not own:
        return R.partial(cid, offer_id, evidence_refs=refs, measurements=[m],
                         searched_source_ids=_searched(p, cid),
                         action=HT.FIX["5.3"],
                         observation="Отзывы есть, но спрятаны в "
                                     + ("папке " if len(names) == 1 else "папках ")
                                     + _quoted(names)
                                     + ": отдельной папки с отзывами нет.",
                         why="Человек ищет отзывы по названию папки; "
                             "внутри общей папки их не находят.")
    return R.passed(cid, offer_id, evidence_refs=refs, measurements=[m],
                    searched_source_ids=_searched(p, cid),
                    observation=f"Отзывы клиентов есть в "
                                f"{len(names)} из {len(folders)} папок: "
                                + ", ".join(names))


#: Вопрос покупателя за каждым типом прогрева — так он читается без
#: объяснения, что такое «прогрев на нишу».
#: Матрица прогрева в отчёте. Прогрев к эксперту и к личности показываются
#: порознь: первый говорит об опыте в предмете, второй — о жизненном пути,
#: и подменять один другим нельзя. В разметке это подтипы одного типа
#: (`expert`), здесь — отдельные строки.
_WARM_Q = {"niche": "Прогрев к нише/проблеме",
           "expert": "Прогрев к эксперту",
           "personality": "Прогрев к личности",
           "product": "Прогрев к продукту/методу",
           "objection": "Работа с возражениями"}


def _warm_block(w: dict) -> str:
    """Строка матрицы, которой принадлежит размеченный прогрев."""
    t = w.get("type") or ""
    if t == "expert":
        return "personality" if w.get("subtype") == "personality" else "expert"
    return t


def c_5_4(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Сколько блоков матрицы прогрева закрыто в актуальных."""
    cid, zero = "5.4", _Zero(p)
    folders = _folders(sig)
    if not folders:
        return _no_folders(cid, offer_id, p, zero)
    covered: dict[str, list[str]] = {}
    evidence: dict[str, str] = {}
    # То же, что evidence, но парами «ключ — значение»: в отчёте строка
    # «аспект — было → стало (косвенно)» читается тяжело, таблица — сразу.
    evidence_kv: dict[str, list[list[str]]] = {}
    explicit: set[str] = set()
    for f in folders:
        for w in f.get("warmups") or []:
            if not isinstance(w, dict):
                w = {"type": w}
            t = _warm_block(w)
            if t not in _WARM_Q:
                continue
            covered.setdefault(t, []).append(f.get("title") or "без названия")
            if HT.known(folders) and t in HT.EXPLICIT and HT.is_explicit(f, t):
                explicit.add(t)
            # Показывается не цитата, а убеждение, которое материал меняет:
            # цитата вырывает фразу из контекста и читается как придирка.
            def _t(key: str) -> str:
                return " ".join((w.get(key) or "").split())

            if t == "objection":
                # Сомнение и его отработка — разные вещи: читатель должен
                # видеть, на что отвечают и чем именно.
                q = " ".join(x for x in (
                    f"Сомнение: {_t('doubt')}." if _t("doubt") else "",
                    f"Отработка: {_t('answer') or _t('belief')}."
                    if (_t("answer") or _t("belief")) else "") if x)
            else:
                sub = SUB_RU.get(w.get("subtype") or "", "")
                q = " — ".join(x for x in (sub, _t("belief")) if x)
            if w.get("strength") == "implicit" and q:
                q += " (косвенно)"
            if t == "objection":
                kv = [["Сомнение", _t("doubt")],
                      ["Отработка", _t("answer") or _t("belief")],
                      ["О чём", _t("object")]]
            else:
                was, _, now = _t("belief").partition("→")
                kv = [["Аспект", SUB_RU.get(w.get("subtype") or "", "")],
                      ["Какое опасение закрывает", was.strip()] if now else ["Убеждение", was.strip()],
                      ["Что говорит блог", now.strip()]]
            kv.append(["Подача", "косвенно" if w.get("strength") == "implicit"
                       else "явно"])
            kv = [[k, v] for k, v in kv if v]
            # Берётся самая содержательная запись, а не первая попавшаяся:
            # порядок папок случаен, и первой легко оказывается проходная.
            if q and len(q) > len(evidence.get(t, "")):
                evidence[t] = q[:260]
                evidence_kv[t] = kv

    # Четыре блока выписываются поимённо: «закрыто 3 из 4» не говорит,
    # какой именно остался и чем закрыты остальные.
    # Этап есть только в общих папках — спрятан (Лана, 19.11.2026).
    # Нишу отдельной папкой не требуем; без тем папок не судим.
    hidden = ([k for k in _WARM_Q if k in covered and k in HT.EXPLICIT
               and k not in explicit] if HT.known(folders) else [])
    checks = [{"check": "warmup_block", "question": q,
               "covered": k in covered,
               "hidden": k in hidden,
               "folder_hint": HT.FOLDER_HINT.get(k, "") if k in hidden else "",
               "folders": sorted(set(covered.get(k, []))),
               "found": evidence.get(k, ""),
               "found_kv": evidence_kv.get(k, [])}
              for k, q in _WARM_Q.items()]
    total = len(_WARM_Q)
    m = R.Measurement(cid, "Блоков архитектуры прогрева в актуальных",
                      matched_count=len(covered), evaluated_count=total,
                      item_labels=[f"{q} — "
                                   + (", ".join(sorted(set(covered[k])))
                                      if k in covered else "нет")
                                   for k, q in _WARM_Q.items()])
    refs = [R.EvidenceRef(source_id=p.resolve(str(f.get("id"))) or "",
                          quote=(f.get("summary") or "")[:200])
            for f in folders[:3]]
    refs = [x for x in refs if x.source_id]
    missing = [q for k, q in _WARM_Q.items() if k not in covered]
    if not covered:
        return zero(cid, offer_id,
                    "В актуальных нет ни одного блока архитектуры прогрева.",
                    measurements=[m], mandatory_checks=checks)
    hid = ("" if not hidden else
           " Спрятаны в общих папках, без своей папки: "
           + ", ".join(_WARM_Q[k].lower() for k in hidden) + ".")
    if not missing and not hidden:
        return R.passed(cid, offer_id, evidence_refs=refs, measurements=[m],
                        searched_source_ids=_searched(p, cid),
                        mandatory_checks=checks,
                        observation="В актуальных есть все блоки "
                                    "архитектуры прогрева.")
    return R.partial(cid, offer_id, evidence_refs=refs, measurements=[m],
                     searched_source_ids=_searched(p, cid),
                     mandatory_checks=checks,
                     action=HT.FIX["5.4"] if hidden and not missing else "",
                     # Какой блок пуст, видно в списке ниже:
                     # дублировать его строкой — лишний шум.
                     observation=(f"В актуальных есть {len(covered)} "
                                  f"из {total} этапов прогрева." if missing
                                  else "В актуальных есть все этапы прогрева.")
                                 + hid)


# ───────────────────────────  блок 6: кейсы и доверие  ────────────────────────

def c_6_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Материалы, подкрепляющие опыт. Без промежуточного балла (ТЗ 4).

    Два независимых основания: релевантный материал **или** конкретная цифра
    опыта в био. Правило цифры в био не требует дополнительного кейса.
    """
    cid, zero = "6.1", _Zero(p)
    page, pr = sig.get("page") or {}, sig.get("profile") or {}

    materials = [m for m in (page.get("trust_materials") or [])
                 if (m.get("quote") or "").strip() and m.get("relevant_to_offer")]
    claims = [c for c in (pr.get("bio_numeric_claims") or [])
              if c.get("is_experience_or_result")
              and c.get("relates_to_author_or_offer")
              and (c.get("quote") or "").strip()]

    if claims:
        c = claims[0]
        return R.passed(cid, offer_id,
                        evidence_refs=[R.EvidenceRef(
                            source_id=p.resolve("profile_bio") or "P:profile",
                            quote=c.get("quote", ""))],
                        searched_source_ids=_searched(p, cid),
                        mandatory_checks=[{
                            "check": "bio_numeric_claim",
                            "value_text": c.get("value_text"),
                            "metric": c.get("metric"),
                            "evidence_type": "Числовое заявление в био",
                            "counted_for": "6.1"}],
                        observation=f"В био указано: {c.get('value_text')} — "
                                    f"{c.get('metric')}. Это конкретное "
                                    f"числовое заявление об опыте или "
                                    f"результате.",
                        why="Наличие заявления подтверждено. Его истинность "
                            "не проверялась и проверке в этой версии "
                            "не подлежит.")
    if materials:
        kinds = sorted({m.get("kind") for m in materials})
        return R.passed(cid, offer_id, evidence_refs=_refs(p, materials),
                        searched_source_ids=_searched(p, cid),
                        observation=f"Найдены материалы, подкрепляющие опыт "
                                    f"({len(materials)}): "
                                    + ", ".join(_KIND_RU.get(k, k) for k in kinds))
    if (pr.get("contradiction") or "").strip():
        return R.insufficient(cid, offer_id,
                              f"Числовые заявления в био противоречат друг "
                              f"другу: {pr['contradiction']}. Другого "
                              f"достаточного основания не найдено.",
                              searched_source_ids=_searched(p, cid))
    return zero(cid, offer_id,
                "Ни релевантных материалов, подкрепляющих опыт, ни конкретной "
                "цифры опыта или результата в био не найдено.")


_KIND_RU = {"work_example": "пример работы", "case": "кейс", "review": "отзыв",
            "demonstration": "демонстрация",
            "experience_evidence": "свидетельство опыта"}

#: Признак кейса из `vision.block6` → критерий, который его оценивает.
_CASE_FEATURE = {"6.2": "point_a", "6.3": "path", "6.4": "point_b"}

_CASE_TITLE = {"6.2": "Кейсы с описанной исходной задачей",
               "6.3": "Кейсы с описанными действиями",
               "6.4": "Кейсы с конкретизированным итогом"}


def highlight_cases(sig: dict, p: Passport) -> list[dict]:
    """Кейсы клиентов (client_result) из папок актуальных.

    Social proofs оцениваются в актуальных (решение Ланы, 27.10.2026):
    мало сказать, что отзыв есть, — нужно видеть, раскрыты ли в нём
    задача, действия и итог. Разметка без частей (до 27.10) в оценку
    частей не идёт: «не отмечено» там значит «не спрашивали»."""
    out = []
    for f in _folders(sig):
        sid = p.resolve(str(f.get("id"))) or ""
        for r in f.get("reviews") or []:
            # В кейсы идут только истории результата; отзывы — пункт 5.3.
            if (not (r.get("quote") or "").strip() or "point_a" not in r
                    or r.get("kind") != "client_result"):
                continue
            out.append({
                "is_case": True, "whose": "client",
                "kind": r.get("kind") or "",
                "point_a": bool(r.get("point_a")),
                "path": bool(r.get("actions")),
                "point_b": bool(r.get("outcome") and r.get("outcome_concrete")),
                "outcome_vague": bool(r.get("outcome"))
                                 and not r.get("outcome_concrete"),
                "quote": r.get("quote") or "",
                "post_id": sid,
                "url": (p.units[sid].permalink if sid in p.units else "") or "",
                "date": "",
                "where": f"Актуальные · {f.get('title') or 'без названия'}",
            })
    return out


def _cases_hidden(res: R.CriterionResult, sig: dict) -> R.CriterionResult:
    """Кейсы в актуальных только в общих папках — «Частично» (Лана,
    19.11.2026). Кейсы только в ленте этим правилом не судятся."""
    folders = _folders(sig)
    if res.status not in (R.PASSED, R.PARTIAL) or not HT.known(folders):
        return res
    with_cases = [f for f in folders if any(
        (r.get("quote") or "").strip() and r.get("kind") == "client_result"
        for r in f.get("reviews") or [])]
    if not with_cases or any(HT.is_explicit(f, "cases") for f in with_cases):
        return res
    names = [f.get("title") or "без названия" for f in with_cases]
    note = (f"Кейсы в актуальных спрятаны в "
            f"{'папке' if len(names) == 1 else 'папках'} {_quoted(names)}: "
            f"отдельной папки «Кейсы» нет.")
    return _replace(res, status=R.PARTIAL, action=HT.FIX["cases"],
                    observation=" ".join(x for x in (res.observation, note) if x))


def text_cases(sig: dict, p: Passport) -> list[dict]:
    """Кейсы, найденные в тексте материалов: озвучка, подпись, слайды.

    Прежде кейсы искались только в каруселях через разбор изображений.
    У блога, где почти всё — Reels, это означало «не искали», а критерий
    при этом писал «кейсов не обнаружено» — утверждение о блоге, которого
    мы не проверяли.
    """
    out = []
    for it in (sig.get("content") or {}).get("items") or []:
        c = it.get("case") or {}
        if not c.get("is_case"):
            continue
        sid = p.resolve(it.get("source_id") or "")
        if not sid or (it.get("duplicate_of") or "").strip():
            continue
        out.append({
            "is_case": True,
            "whose": c.get("whose") or "",
            "point_a": bool(c.get("point_a")),
            "path": bool(c.get("actions")),
            "point_b": bool(c.get("outcome") and c.get("outcome_concrete")),
            "outcome_vague": bool(c.get("outcome")) and not c.get("outcome_concrete"),
            "quote": c.get("quote") or "",
            "post_id": sid,
            "url": p.units[sid].permalink or "",
            "date": (p.units[sid].published_at or "")[:10],
            "where": "Публикация",
        })
    return out


def case_criterion(cid: str, cases: list[dict], unknown: int,
                   offer_id: str, p: Passport,
                   searched: bool = True) -> R.CriterionResult:
    """6.2–6.4: доля кейсов с признаком. Без порогов 30/70 (ТЗ 1.1).

    «Нет ни одного» — 0, «часть» — 1, «все» — 2. Балл выставляется только
    если нечитаемые кейсы не могут изменить уровень; иначе — недостаточно
    данных. Проверка этого условия и есть главная работа функции.
    """
    zero = _Zero(p)
    feature = _CASE_FEATURE[cid]
    real = [c for c in cases if c.get("is_case")]

    # «Не искали» и «искали, не нашли» — разные вещи. Первое не даёт права
    # написать «кейсов не обнаружено»: это вывод о блоге, а не о разборе.
    if not searched:
        return R.insufficient(cid, offer_id,
                              "Материалы на наличие кейсов в этом разборе "
                              "не размечались. Вывода о кейсах нет.",
                              searched_source_ids=_searched(p, cid))
    if not real:
        return R.not_applicable(cid, offer_id,
                                "Историй с результатом клиента в разобранных "
                                "материалах не найдено.",
                                searched_source_ids=_searched(p, cid))

    matched = [c for c in real if c.get(feature)]
    m = R.Measurement(cid, _CASE_TITLE[cid], matched_count=len(matched),
                      evaluated_count=len(real), unknown_count=unknown,
                      item_labels=[c.get("url") or c.get("post_id") or "?"
                                   for c in real],
                      sample_scope=p.scope_caveat(("C", "H")) or "разобранные кейсы")

    # Могут ли нечитаемые кейсы изменить уровень. «Все» ломается одним
    # неподходящим, «ни одного» — одним подходящим.
    level_locked = True
    if unknown:
        if len(matched) == len(real) or not matched:
            level_locked = False
    if not level_locked:
        return R.insufficient(cid, offer_id,
                              f"Из кейсов не удалось прочитать {unknown}. "
                              f"По прочитанным признак у {len(matched)} "
                              f"из {len(real)}, но нечитаемые кейсы могут "
                              f"изменить уровень, поэтому балл не выставлен.",
                              measurements=[m],
                              searched_source_ids=_searched(p, cid))

    refs = [R.EvidenceRef(source_id=p.resolve(str(c.get("post_id"))) or
                          p.resolve(c.get("url") or "") or "",
                          quote=(c.get("quote") or "")[:300])
            for c in (matched or real)]
    refs = [r for r in refs if r.source_id]

    if not matched:
        return zero(cid, offer_id,
                    f"Ни в одном из {len(real)} разобранных кейсов признак "
                    f"не описан.", measurements=[m])
    if len(matched) == len(real):
        return R.passed(cid, offer_id, evidence_refs=refs, measurements=[m],
                        searched_source_ids=_searched(p, cid),
                        observation=f"Признак описан во всех разобранных "
                                    f"кейсах: {len(matched)} из {len(real)}"
                                    + (". Один кейс — вывода о систематичности нет."
                                       if len(real) == 1 else "."))
    return R.partial(cid, offer_id, evidence_refs=refs, measurements=[m],
                     searched_source_ids=_searched(p, cid),
                     observation=f"Признак описан в части кейсов: "
                                 f"{len(matched)} из {len(real)}.")


# ─────────────────────────  блок 10: продажная ясность  ───────────────────────

def _offer_sig(sig: dict, offer_id: str) -> dict | None:
    """Признаки предложения. **None — предложения нет в разметке.**

    Отличать «признаков по этому предложению нет» от «признак не найден»
    обязательно. Пустой словарь выглядит как «ничего не заявлено» и даёт
    ноль: «цена не указана», «как купить не найдено». На живом прогоне
    идентификаторы предложений разошлись между проходами извлечения,
    и весь блок 10 получил ложные нули у предложений, где и цена,
    и способ связи названы прямо (проверено 22.10.2026).
    """
    for o in (sig.get("offers") or {}).get("offers") or []:
        if o.get("offer_id") == offer_id:
            return o
    return None


def _no_offer_data(cid: str, offer_id: str, p: Passport) -> R.CriterionResult:
    # Продукта в профиле нет вовсе — это находка: «не выполнено»
    # (решение Ланы, 27.10.2026). Не путать с продуктом, по которому
    # не пришли признаки: там вывода нет.
    if offer_id == R.NO_OFFER_ID:
        return _Zero(p)(cid, offer_id,
                        "Продукт в профиле не найден: не названо, что "
                        "продаётся и как это купить.")
    return R.insufficient(
        cid, offer_id,
        "По этому продукту в разборе нет данных. Вывода о нём нет.",
        searched_source_ids=_searched(p, cid))


def c_10_1(sig: dict, offer_id: str, p: Passport,
           kind: str = "") -> R.CriterionResult:
    """Понятно, что даст продукт.

    Требование зависит от того, платный ли продукт, а не от профессии
    (решение Ланы, 27.10.2026):
    - бесплатный материал (гайд, разбор, диагностика, пробное занятие,
      консультация, чек-лист, вебинар): достаточно назвать, что человек
      получит — «разбор аккаунта с отчётом», «план питания на неделю»;
    - платный продукт: нужен результат — что изменится для клиента после
      покупки. Предмет изменения у каждой профессии свой: деньги и заявки,
      время, навык, здоровье, внешность, отношения, жильё, документы.
      Важно, чтобы изменение было названо, а не только процесс.
    """
    cid, zero = "10.1", _Zero(p)
    osig = _offer_sig(sig, offer_id)
    if osig is None:
        return _no_offer_data(cid, offer_id, p)
    b = osig.get("benefit") or {}
    level, quote = b.get("level"), (b.get("quote") or "").strip()

    if level == "absent" or not quote:
        return zero(cid, offer_id,
                    "Ожидаемая польза продукта в доступных материалах "
                    "не описана.")
    ref = [R.EvidenceRef(source_id=p.resolve(b.get("source_id") or "") or "",
                         quote=quote)]
    ref = [r for r in ref if r.source_id]
    if not ref:
        return R.insufficient(cid, offer_id,
                              "Польза заявлена, но цитата не привязана "
                              "к разобранному материалу.",
                              searched_source_ids=_searched(p, cid))
    if level == "concrete":
        return R.passed(cid, offer_id, evidence_refs=ref,
                        searched_source_ids=_searched(p, cid),
                        observation=f"Названо конкретное изменение или "
                                    f"задача: {b.get('value')}",
                        why="Заявленная польза подтверждает, что обещание "
                            "сформулировано, и не является гарантией "
                            "результата.")
    if kind == "lead_magnet":
        # Для бесплатного «что получишь» — уже польза: изменение обещает
        # платный продукт, к которому материал ведёт.
        return R.passed(cid, offer_id, evidence_refs=ref,
                        searched_source_ids=_searched(p, cid),
                        observation=f"Сказано, что человек получит: "
                                    f"{b.get('value')}")
    return R.partial(cid, offer_id, evidence_refs=ref,
                     searched_source_ids=_searched(p, cid),
                     observation=f"Польза названа общими словами: "
                                 f"{b.get('value')}",
                     why=b.get("gap") or "")


#: Открытый канал для вопросов в шапке: «консультация в директ», «пиши
#: в WhatsApp». Лана, 09.11.2026: это способ узнать цену. Подстраховка
#: к модели — у @polinapashko она «консультация в direct» не засчитала.
_ASK_CHANNEL = re.compile(
    r"(директ|direct|дирек|\bdm\b|л[\.\s]?с\b|личк|whats\s?app|ватсап|"
    r"вотсап|telegram|телеграм|\btg\b)", re.I)
_ASK_VERB = re.compile(
    r"(консульт|пиш|напиш|вопрос|запис|узна|стоимост|цен|прайс|"
    r"обращ|сообщени|жду)", re.I)


def _bio_ask(p: Passport) -> R.EvidenceRef | None:
    """Строка шапки, где сказано, куда написать с вопросом."""
    for u in p.of_type("P"):
        for line in re.split(r"[\n|•·;]+", u.text or ""):
            line = line.strip()
            if _ASK_CHANNEL.search(line) and _ASK_VERB.search(line):
                return R.EvidenceRef(source_id=u.source_id, quote=line)
    return None


def c_10_3(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Указана цена или способ узнать стоимость."""
    cid, zero = "10.3", _Zero(p)
    o = _offer_sig(sig, offer_id)
    if o is None:
        return _no_offer_data(cid, offer_id, p)
    price, instr = o.get("price") or {}, o.get("price_request_instruction") or {}

    if _ok(price):
        return R.passed(cid, offer_id, evidence_refs=_ref(p, price),
                        searched_source_ids=_searched(p, cid),
                        observation="Цена названа.")
    if _ok(instr):
        return R.passed(cid, offer_id, evidence_refs=_ref(p, instr),
                        searched_source_ids=_searched(p, cid),
                        observation="Цены нет, но есть конкретная инструкция, "
                                    "как узнать стоимость.")
    ask = _bio_ask(p)
    if ask:
        return R.passed(cid, offer_id, evidence_refs=[ask],
                        searched_source_ids=_searched(p, cid),
                        observation="Цены нет, но в шапке сказано, куда "
                                    "написать с вопросом.")
    if o.get("price_by_request_only"):
        return R.partial(cid, offer_id,
                         evidence_refs=_refs(p, [price, instr]) or
                         _refs(p, [o.get("target_action") or {}]),
                         searched_source_ids=_searched(p, cid),
                         observation="Сказано только, что цена индивидуальна "
                                     "или по запросу, но конкретного способа "
                                     "узнать стоимость не указано.")
    return zero(cid, offer_id,
                "Ни цены, ни пояснения, как её узнать, в доступных "
                "материалах нет.")


def c_10_4(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Понятно, как купить, записаться или обратиться."""
    cid, zero = "10.4", _Zero(p)
    o = _offer_sig(sig, offer_id)
    if o is None:
        return _no_offer_data(cid, offer_id, p)
    action, channel = o.get("target_action") or {}, o.get("channel") or {}
    cta = [c for c in (o.get("cta") or []) if (c.get("quote") or "").strip()]
    commercial = [c for c in cta
                  if _COMMERCIAL_CTA & set(c.get("types") or [])]

    if not _ok(action) and not _ok(channel) and not commercial:
        return zero(cid, offer_id,
                    "Ни целевого действия по продукту, ни канала обращения "
                    "в доступных материалах не найдено.")

    checks = [{"check": "cta_classification",
               "quote": c.get("quote"), "action": c.get("action"),
               "channel": c.get("channel"),
               "types": [CTA_TYPES_RU.get(t, t) for t in (c.get("types") or [])]}
              for c in cta]

    if _ok(action) and _ok(channel):
        return R.passed(cid, offer_id,
                        evidence_refs=_refs(p, [action, channel]),
                        searched_source_ids=_searched(p, cid),
                        mandatory_checks=checks,
                        observation=f"Указаны целевое действие "
                                    f"«{action.get('value') or action.get('quote')}» "
                                    f"и конкретный канал.")
    if commercial:
        return R.passed(cid, offer_id, evidence_refs=_refs(p, commercial),
                        searched_source_ids=_searched(p, cid),
                        mandatory_checks=checks,
                        observation="Есть коммерческий призыв с конкретным "
                                    "каналом обращения.")
    if _ok(action):
        return R.partial(cid, offer_id, evidence_refs=_ref(p, action),
                         searched_source_ids=_searched(p, cid),
                         mandatory_checks=checks,
                         observation="Целевое действие обозначено, но способ "
                                     "его выполнить не указан.")
    return R.partial(cid, offer_id, evidence_refs=_ref(p, channel),
                     searched_source_ids=_searched(p, cid),
                     mandatory_checks=checks,
                     observation="Контакт указан, но его связь с обращением "
                                 "именно по продукту не обозначена.")


# ────────────────────────────────  сборка  ───────────────────────────────────

#: Критерии, оцениваемые по признакам из `signals.py`, и проходы извлечения,
#: без которых критерий оценить нельзя.
SIGNAL_CRITERIA: dict = {}   # заполняется в конце модуля

_PASS_RU = {"profile": "признаки шапки профиля",
            "page": "признаки блога и продуктов",
            "offers": "признаки продуктов",
            "highlights": "содержимое актуальных",
            "content": "разметка публикаций, вопросов и серий"}


def _missing_passes(sig: dict, needed: Iterable[str]) -> list[str]:
    """Каких проходов извлечения нет.

    Отличать «признак не найден» от «признаки не извлекались» обязательно.
    Пустой словарь признаков выглядит точно как ненайденный признак, и без
    этой проверки прогон без извлечения выставляет нули по всему блоку 10
    и показывает процент, не посмотрев ни одного материала. Это тот самый
    ложный отчёт, который запрещает приёмочный сценарий 2.
    """
    return [p for p in needed if not (sig.get(p) or {})]


def score_offer(offer: R.OfferResult, sig: dict, p: Passport, *,
                cases: list[dict] | None = None, cases_unknown: int = 0,
                applicability: dict[str, tuple[bool, str]] | None = None) -> None:
    """Заполняет предложение всеми реализованными критериями.

    `applicability` — из `context.applicability()`: неприменимость, известная
    из контекста, проверяется прежде рубрики (ТЗ 4).
    """
    applicability = applicability or {}

    for cid, (fn, needed) in SIGNAL_CRITERIA.items():
        na = applicability.get(cid)
        if na and not na[0]:
            offer.add(R.not_applicable(cid, offer.offer_id, na[1],
                                       searched_source_ids=_searched(p, cid)))
            continue
        gone = _missing_passes(sig, needed)
        # Продукта нет вовсе — проход по продуктам и не должен был идти:
        # проверки продукта «не выполнены», а не «нет данных».
        if offer.offer_id == R.NO_OFFER_ID:
            gone = [g for g in gone if g != "offers"]
        if gone:
            offer.add(R.insufficient(
                cid, offer.offer_id,
                "Для этого пункта в разборе нет данных — "
                + ", ".join(_PASS_RU[g] for g in gone)
                + " не разбирались. Вывода о блоге по нему нет.",
                searched_source_ids=_searched(p, cid)))
            continue
        if cid == "10.1":
            offer.add(fn(sig, offer.offer_id, p, kind=offer.kind))
            continue
        offer.add(fn(sig, offer.offer_id, p))

    # Кейсы из текста материалов объединяются с кейсами из каруселей:
    # источники разные, предмет один.
    from_text = text_cases(sig, p) + highlight_cases(sig, p)
    # Искали, если отработал хоть один источник: разбор каруселей или
    # разметка текста материалов.
    searched = (bool(cases) or bool((sig.get("content") or {}).get("items"))
                or bool(_folders(sig)))
    all_cases = (cases or []) + from_text

    for cid in ("6.2", "6.3", "6.4"):
        na = applicability.get(cid)
        if na and not na[0]:
            offer.add(R.not_applicable(cid, offer.offer_id, na[1],
                                       searched_source_ids=_searched(p, cid)))
            continue
        offer.add(_cases_hidden(
            case_criterion(cid, all_cases, cases_unknown,
                           offer.offer_id, p, searched=searched), sig))

    offer.fill_missing()


# ───────────────────────────  блок 2: позиционирование  ───────────────────────

def c_2_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Названы конкретные особенности эксперта, бренда или продукта."""
    cid, zero = "2.1", _Zero(p)
    page = sig.get("page") or {}
    feats = [x for x in (page.get("features") or [])
             if (x.get("quote") or "").strip()]
    concrete = [x for x in feats if x.get("specificity") == "concrete"]
    generic = [x for x in feats if x.get("specificity") == "generic"]

    if page.get("features_unknown"):
        return R.insufficient(cid, offer_id,
                              "Нельзя установить, названы ли особенности: "
                              "материалов для вывода недостаточно.",
                              searched_source_ids=_searched(p, cid))
    if not feats:
        return zero(cid, offer_id,
                    "Конкретные особенности эксперта, бренда или продукта "
                    "не обозначены.")
    m = R.Measurement(cid, "Раскрытых особенностей из названных",
                      matched_count=len(concrete), evaluated_count=len(feats),
                      item_labels=[x.get("value", "") for x in feats])
    if concrete:
        return R.passed(cid, offer_id, evidence_refs=_refs(p, concrete),
                        searched_source_ids=_searched(p, cid), measurements=[m],
                        observation="Названа конкретная особенность: "
                                    + "; ".join(x.get("value", "")
                                                for x in concrete[:3]),
                        why="Уникальность относительно конкурентов "
                            "не проверялась — проверено наличие конкретики.")
    return R.partial(cid, offer_id, evidence_refs=_refs(p, generic),
                     searched_source_ids=_searched(p, cid), measurements=[m],
                     observation="Особенности заявлены только общими "
                                 "эпитетами без раскрытия: "
                                 + "; ".join(x.get("value", "")
                                             for x in generic[:3]))


def c_2_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Польза особенностей покупателю. Зависимая проверка от 2.1 (ТЗ)."""
    cid, zero = "2.2", _Zero(p)
    page = sig.get("page") or {}
    feats = [x for x in (page.get("features") or [])
             if (x.get("quote") or "").strip()]
    concrete = [x for x in feats if x.get("specificity") == "concrete"]
    pairs = [x for x in (page.get("feature_benefit_pairs") or [])
             if (x.get("quote") or "").strip()]
    explained = [x for x in pairs if x.get("link_explained")]

    if page.get("features_unknown"):
        return R.insufficient(cid, offer_id,
                              "Неизвестно, есть ли особенности, — "
                              "оценивать их пользу нечему.",
                              searched_source_ids=_searched(p, cid))
    if not concrete:
        return R.not_applicable(cid, offer_id,
                                "Конкретных особенностей не названо, поэтому "
                                "объяснять их пользу нечему.",
                                searched_source_ids=_searched(p, cid))
    m = R.Measurement(cid, "Особенностей с объяснённой пользой",
                      matched_count=len(explained), evaluated_count=len(concrete),
                      item_labels=[x.get("feature", "") for x in pairs])
    if explained:
        return R.passed(cid, offer_id, evidence_refs=_refs(p, explained),
                        searched_source_ids=_searched(p, cid), measurements=[m],
                        observation=f"Объяснено, как особенность помогает "
                                    f"покупателю: "
                                    f"{explained[0].get('feature')} → "
                                    f"{explained[0].get('benefit')}")
    if pairs:
        return R.partial(cid, offer_id, evidence_refs=_refs(p, pairs),
                         searched_source_ids=_searched(p, cid), measurements=[m],
                         observation="Польза заявлена, но связь с конкретной "
                                     "особенностью не раскрыта: не сказано, "
                                     "как именно она помогает.")
    return zero(cid, offer_id,
                "Для названных конкретных особенностей польза покупателю "
                "не объяснена.", measurements=[m])


# ─────────────────────────────  блок 5: актуальные  ───────────────────────────

def c_5_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Доступна информация об авторе или компании; для «Да» — в явной
    папке актуальных («Обо мне»)."""
    return _need_folder(_c_5_1(sig, offer_id, p), sig, p, "5.1",
                        "рассказ об авторе")


def _c_5_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    cid, zero = "5.1", _Zero(p)
    a = (sig.get("page") or {}).get("author_presentation") or {}
    level, quote = a.get("level"), (a.get("quote") or "").strip()

    if level == "name_only" or not quote:
        return zero(cid, offer_id,
                    "Представления автора или компании, кроме имени, "
                    "в доступных материалах нет.")
    ref = _ref(p, {"found": True, "quote": quote,
                   "source_id": a.get("source_id") or ""})
    if not ref:
        return R.insufficient(cid, offer_id,
                              "Представление автора заявлено, но цитата "
                              "не привязана к разобранному материалу.",
                              searched_source_ids=_searched(p, cid))
    if level == "substantive":
        return R.passed(cid, offer_id, evidence_refs=ref,
                        searched_source_ids=_searched(p, cid),
                        observation=f"Есть содержательное представление: "
                                    f"{a.get('value')}")
    return R.partial(cid, offer_id, evidence_refs=ref,
                     searched_source_ids=_searched(p, cid),
                     observation="Описаны деятельность или роль, но не "
                                 "раскрыто, кто стоит за продуктом "
                                 "и чем занимается.")


def c_5_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Объяснены порядок работы или способ использования продукта; для
    «Да» — в явной папке актуальных о продукте или методе."""
    return _need_folder(_c_5_2(sig, offer_id, p), sig, p, "5.2",
                        "как устроена работа")


def _c_5_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    cid, zero = "5.2", _Zero(p)
    pr = (sig.get("page") or {}).get("process") or {}
    level, quote = pr.get("level"), (pr.get("quote") or "").strip()

    if level == "absent" or not quote:
        return zero(cid, offer_id,
                    "Порядок взаимодействия или способ использования "
                    "продукта не описан.")
    ref = _ref(p, {"found": True, "quote": quote,
                   "source_id": pr.get("source_id") or ""})
    if not ref:
        return R.insufficient(cid, offer_id,
                              "Порядок работы заявлен, но цитата не привязана "
                              "к разобранному материалу.",
                              searched_source_ids=_searched(p, cid))
    steps = pr.get("steps") or []
    if level == "described":
        return R.passed(cid, offer_id, evidence_refs=ref,
                        searched_source_ids=_searched(p, cid),
                        observation=f"Основные этапы описаны"
                                    + (f": {', '.join(steps[:4])}"
                                       if steps else "."))
    return R.partial(cid, offer_id, evidence_refs=ref,
                     searched_source_ids=_searched(p, cid),
                     observation=f"Описана часть этапов"
                                 + (f" ({', '.join(steps[:4])})" if steps else ""),
                     why=f"Не объяснён переход: {pr.get('missing_transition')}"
                         if pr.get("missing_transition") else "")


# ───────────────────────────  блок 4: ссылка и воронка  ───────────────────────
#
# Автоматически оценивается только то, что отдаёт Instagram: **названия ссылок
# в профиле**. Всё остальное в блоке требует открыть страницу перехода или
# пройти маршрут, поэтому вынесено из объёма автоматической проверки
# и помечено как ручной анализ по запросу.
#
# Статус для таких пунктов — «неприменимо», а не «недостаточно данных»:
# недостаток данных означает, что мы пытались и не смогли, и такой пункт
# занижает покрытие проверки, обещая то, чего сервис не делает. Здесь же
# сервис честно не берётся: проверка относится к воронке за пределами
# Instagram, а не к профилю. ТЗ 7 исключает неприменимое из знаменателей,
# поэтому покрытие отражает ровно то, что входит в автоматический объём.
#
# Приёмочный сценарий 4 соблюдён: видимая ссылка не получает автоматического
# подтверждения работоспособности ни при каком исходе.

#: Причина для машиночитаемого результата. В отчёт не идёт: такие пункты
#: собираются в предложение дополнительного разбора, а не показываются
#: клиенту строкой о том, чего разбор не делает.
MANUAL_FUNNEL = ("Входит в разбор воронки: требует перехода по ссылке "
                 "и прохождения маршрута до заявки.")


#: Подпись — название площадки, а адрес ведёт на неё: назначение понятно,
#: человек знает, куда попадёт («ТГ» → t.me). Модель такую подпись иногда
#: считала незаявленной (@avavasilik, 27.10.2026) — код сверяет сам.
_PLATFORMS = (
    (("t.me", "telegram.me"), ("тг", "tg", "telegram", "телеграм", "канал")),
    (("youtube.com", "youtu.be"), ("youtube", "ютуб", "канал")),
    (("wa.me", "whatsapp.com"), ("whatsapp", "ватсап", "вотсап", "wa")),
    (("vk.com", "vk.ru"), ("vk", "вк", "вконтакте")),
    (("tiktok.com",), ("tiktok", "тикток")),
)


def _platform_named(link: dict) -> bool:
    url = (link.get("url") or "").lower()
    title = (link.get("title") or "").strip().lower()
    if not title:
        return False
    for hosts, names in _PLATFORMS:
        if any(h in url for h in hosts) and any(
                re.search(rf"(^|[^\wа-яё]){re.escape(n)}([^\wа-яё]|$)", title)
                for n in names):
            return True
    return False


def _links(sig: dict) -> list[dict]:
    out = []
    for x in (sig.get("profile") or {}).get("links") or []:
        if not (x.get("url") or "").strip():
            continue
        if not x.get("purpose_clear") and _platform_named(x):
            x = {**x, "purpose_clear": True}
        out.append(x)
    return out


def _out_of_scope(cid: str, offer_id: str, p: Passport,
                  observation: str = "") -> R.CriterionResult:
    return R.not_applicable(cid, offer_id, MANUAL_FUNNEL,
                            observation=observation,
                            searched_source_ids=_searched(p, cid))


def c_4_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Назначение ссылки соответствует странице перехода. Вручную по запросу."""
    links = _links(sig)
    named = [x for x in links if (x.get("title") or "").strip()]
    obs = ""
    if named:
        obs = ("Назначение заявлено названием: "
               + "; ".join(f"«{x['title']}»" for x in named[:3]) + ".")
    elif links:
        obs = (f"В профиле {len(links)} "
               f"{R.plural(len(links), 'ссылка', 'ссылки', 'ссылок')} "
               f"без названия — назначение не заявлено.")
    return _out_of_scope("4.1", offer_id, p, obs)


def c_4_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """После перехода обозначен следующий шаг. Вручную по запросу."""
    return _out_of_scope("4.2", offer_id, p)


def c_4_3(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Назначения и приоритет ссылок — по их названиям в профиле.

    Единственный пункт блока внутри автоматического объёма: подписи к ссылкам
    Instagram отдаёт, и различимость назначений видна без перехода.
    """
    cid, zero = "4.3", _Zero(p)
    links = _links(sig)
    # Хотя бы одна ссылка обязательна — основная, на запись или контакт
    # (решение Ланы, 27.10.2026). Без неё покупателю некуда перейти.
    if not links:
        return zero(cid, offer_id,
                    "В профиле нет ни одной ссылки. Нужна хотя бы одна — "
                    "основная, которая ведёт на запись или контакт.")

    clear = [x for x in links if x.get("purpose_clear")]
    primary_marked = any(x.get("is_primary") for x in links)
    goal_stated = bool((sig.get("profile") or {}).get("primary_goal_stated"))

    def _label(x: dict) -> str:
        t = (x.get("title") or "").strip()
        if t and t.lower() not in ("без названия", "нет названия", "—"):
            return f"«{t}»"
        url = (x.get("url") or "").replace("https://", "").replace("http://", "")
        return url[:34] or "ссылка без подписи"

    ref = [R.EvidenceRef(source_id=p.resolve("profile_bio") or "P:profile",
                         quote="; ".join(_label(x) for x in links[:4]))]
    m = R.Measurement(cid, "Ссылок с различимым назначением",
                      matched_count=len(clear), evaluated_count=len(links),
                      item_labels=[_label(x) for x in links],
                      sample_scope="названия ссылок в профиле")

    if len(links) == 1:
        # Одна ссылка — приоритет сравнивать не с чем, оценивается только,
        # понятно ли по подписи, куда она ведёт.
        if clear:
            return R.passed(cid, offer_id, evidence_refs=ref, measurements=[m],
                            searched_source_ids=_searched(p, cid),
                            observation=f"Ссылка одна, назначение понятно: "
                                        f"{_label(links[0])}.")
        return R.partial(cid, offer_id, evidence_refs=ref, measurements=[m],
                         searched_source_ids=_searched(p, cid),
                         observation=f"Ссылка одна, но по подписи не понять, "
                                     f"куда она ведёт: {_label(links[0])}.")
    if not clear:
        return zero(cid, offer_id,
                    f"По названиям {len(links)} ссылок нельзя определить ни "
                    f"одного назначения.", measurements=[m])
    unclear = [x for x in links if not x.get("purpose_clear")]
    if unclear:
        return R.partial(cid, offer_id, evidence_refs=ref, measurements=[m],
                         searched_source_ids=_searched(p, cid),
                         observation=f"Назначение понятно у {len(clear)} "
                                     f"из {len(links)} ссылок. Без подписи: "
                                     + ", ".join(_label(x) for x in unclear[:3]))
    if not goal_stated:
        return R.partial(cid, offer_id, evidence_refs=ref, measurements=[m],
                         searched_source_ids=_searched(p, cid),
                         observation="Назначения всех ссылок различимы по "
                                     "названиям, но основная цель перехода "
                                     "в профиле не обозначена.",
                         why="Приоритет не проверялся: без заявленной основной "
                             "цели сравнивать его не с чем.")
    if primary_marked:
        return R.passed(cid, offer_id, evidence_refs=ref, measurements=[m],
                        searched_source_ids=_searched(p, cid),
                        observation="Назначения всех ссылок различимы по "
                                    "названиям, основная выделена.")
    return R.partial(cid, offer_id, evidence_refs=ref, measurements=[m],
                     searched_source_ids=_searched(p, cid),
                     observation="Назначения различимы, но основная цель "
                                 "не выделена среди остальных ссылок.")


def c_4_4(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Выбранный путь можно пройти без тупиков. Вручную по запросу."""
    links = _links(sig)
    obs = ""
    if links:
        obs = (f"Маршрут начинается с {len(links)} "
               f"{R.plural(len(links), 'ссылки', 'ссылок', 'ссылок')} "
               f"в профиле.")
    return _out_of_scope("4.4", offer_id, p, obs)


# ────────────────────────────────  блок 7: контент  ───────────────────────────

def c_7_1(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Связь контента с предложением и задачами покупателей.

    Разделение ТЗ 5.1: модель помечает связь, **код удаляет дубли, считает
    даты и доли**. Максимум — связь минимум в двух самостоятельных материалах
    разных дат; без дат максимум подтвердить нельзя.
    """
    cid, zero = "7.1", _Zero(p)
    items = (sig.get("content") or {}).get("items") or []
    if not items:
        return R.insufficient(cid, offer_id,
                              "Связь контента с продуктом в разборе "
                              "не размечалась.",
                              searched_source_ids=_searched(p, cid))

    # Дубли и части одного поста самостоятельными материалами не считаются.
    uniq: dict[str, dict] = {}
    for it in items:
        sid = p.resolve(it.get("source_id") or "")
        if not sid or (it.get("duplicate_of") or "").strip():
            continue
        uniq.setdefault(sid, it)

    related = {sid: it for sid, it in uniq.items()
               if it.get("related_to_offer") and (it.get("quote") or "").strip()}
    dates = {sid: (p.units[sid].published_at or "")[:10] for sid in related}
    distinct_dates = {d for d in dates.values() if d}
    no_dates = [sid for sid, d in dates.items() if not d]

    funcs: dict[str, int] = {}
    for it in related.values():
        for fn in it.get("functions") or []:
            funcs[fn] = funcs.get(fn, 0) + 1

    ms = [R.Measurement(cid, "Связанных материалов из разобранных",
                        matched_count=len(related), evaluated_count=len(uniq),
                        item_labels=sorted(related),
                        sample_scope=p.scope_caveat(("C",)))]
    ms += [R.Measurement(cid, f"Функция «{CONTENT_FUNCTIONS_RU.get(k, k)}»",
                         matched_count=v, evaluated_count=len(related))
           for k, v in sorted(funcs.items(), key=lambda x: -x[1])]

    refs = [R.EvidenceRef(source_id=sid, quote=(it.get("quote") or "")[:300])
            for sid, it in list(related.items())[:4]]

    if not related:
        return zero(cid, offer_id,
                    f"В разобранной выборке из {len(uniq)} материалов "
                    f"содержательно связанных с продуктом нет.",
                    measurements=ms)

    # Меньше половины ленты о продукте — плохо, сколько бы постов ни было:
    # 2 из 26 не «Да» (Лана, 19.11.2026).
    if len(related) * 2 < len(uniq):
        return R.partial(cid, offer_id, evidence_refs=refs, measurements=ms,
                         searched_source_ids=_searched(p, cid),
                         observation=f"С продуктом связаны только {len(related)} "
                                     f"из {len(uniq)} материалов — меньше половины.",
                         why="Лента, где о продукте меньше половины публикаций, "
                             "собирает аудиторию, но не готовит к покупке.")

    if len(related) >= 2 and len(distinct_dates) >= 2:
        return R.passed(cid, offer_id, evidence_refs=refs, measurements=ms,
                        searched_source_ids=_searched(p, cid),
                        observation=f"Связь с продуктом прослеживается "
                                    f"в {len(related)} материалах "
                                    f"{len(distinct_dates)} разных дат.",
                        why="Максимум означает обнаруженную повторяемость, "
                            "а не оптимальную контентную стратегию.")

    # Один материал при недоступной остальной выборке — не уверенная единица.
    if len(related) == 1:
        ok, _ = p.may_assert_absence(("C",))
        if not ok:
            return R.insufficient(cid, offer_id,
                                  "Найден один связанный материал, остальная "
                                  "выборка недоступна — уровень подтвердить "
                                  "нельзя.", measurements=ms,
                                  searched_source_ids=_searched(p, cid))

    if no_dates and len(related) >= 2:
        return R.partial(cid, offer_id, evidence_refs=refs, measurements=ms,
                         searched_source_ids=_searched(p, cid),
                         observation=f"Связанных материалов {len(related)}, "
                                     f"но у части нет даты публикации.",
                         why="Без дат нельзя подтвердить, что материалы "
                             "самостоятельны и разнесены по времени.")
    return R.partial(cid, offer_id, evidence_refs=refs, measurements=ms,
                     searched_source_ids=_searched(p, cid),
                     observation=f"Связь обнаружена, но только "
                                 f"в {len(related)} "
                                 f"{R.plural(len(related), 'материале', 'материалах', 'материалах')}"
                                 + (" одной даты." if len(distinct_dates) == 1
                                    else "."))


#: Окно для частоты публикаций (7.3): последние 8 недель до даты сбора.
POST_WEEKS = 8
#: Затишье: столько пустых недель подряд и больше — уже не «Да», даже
#: если публикаций в среднем хватает (Лана, 09.11.2026: «11 за 8 недель
#: — более чем норм, выпавшие недели не критичны», но 11 постов за две
#: недели и месяц тишины — блог остановился).
POST_LULL = 3


def c_7_3(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Публикация хотя бы раз в неделю — любая: карусель, Reels, фото.

    29.10.2026 считались только Reels, 30.10 Лана расширила до любых
    публикаций. Считается по свежему окну, а не по всей выборке: у
    @irinarosenn 30 постов, но все за июль. Дробь — недели с публикацией
    из N: число постов знаменатель превышает (у @svetlana_makarova_style
    30 за 8 недель), а пустая неделя и есть то, что проверка ловит.
    Если 30 собранных постов покрывают меньше 8 недель, окно сужается до
    покрытого периода: о более ранних неделях данных нет.
    """
    from datetime import datetime, timedelta, timezone

    cid = "7.3"
    units = p.of_type("C")

    def _d(x):
        try:
            d = datetime.fromisoformat((x or "").replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    dated = [(u, _d(u.published_at)) for u in units]
    dated = [(u, d) for u, d in dated if d]
    if not dated:
        return R.insufficient(cid, offer_id, "У публикаций нет дат — частоту "
                              "публикаций не посчитать.",
                              searched_source_ids=_searched(p, cid))
    now = next((_d(u.fetched_at) for u in units if _d(u.fetched_at)), None) \
        or datetime.now(timezone.utc)
    start = now - timedelta(weeks=POST_WEEKS)
    oldest = min(d for _, d in dated)
    sa = p.sources.get("C")
    short = bool(sa and sa.truncation_reason) and oldest > start
    if short:
        start = oldest
    days = max(1, (now - start).days)
    weeks = max(1, round(days / 7))
    recent = [(u, d) for u, d in dated if d >= start]
    # Недели окна, считая от даты сбора назад; пост — в свою неделю.
    hit = {min(weeks - 1, int((now - d).total_seconds() // (7 * 86400)))
           for _, d in recent}
    empty = weeks - len(hit)
    # Самое длинное затишье: пустые недели подряд.
    lull = run = 0
    for w in range(weeks):
        run = 0 if w in hit else run + 1
        lull = max(lull, run)
    period = (f"последние {weeks} "
              f"{R.plural(weeks, 'неделю', 'недели', 'недель')}")
    ms = [R.Measurement(cid, f"Недели с публикациями за {period}",
                        matched_count=len(hit), evaluated_count=weeks,
                        item_labels=sorted(u.source_id for u, _ in recent),
                        sample_scope=p.scope_caveat(("C",)))]
    lim = ("Собранные публикации покрывают только "
           f"{period}, раньше данных нет.") if short else None
    # Доказательство — сами публикации окна: ссылка и дата.
    refs = [R.EvidenceRef(source_id=u.source_id,
                          quote=(u.text or "").strip()[:120])
            for u, _ in sorted(recent, key=lambda x: x[1], reverse=True)[:4]]
    n = len(recent)
    tally = (f"За {period} — {n} "
             f"{R.plural(n, 'публикация', 'публикации', 'публикаций')}, "
             f"недель с публикациями — {len(hit)} из {weeks}")
    # Правило Ланы 09.11.2026: «Да» — в среднем хотя бы раз в неделю и
    # без затишья в POST_LULL недель подряд; «Частично» — реже или с
    # затишьем, но публикации хотя бы в половине недель; иначе «Нет».
    enough = n >= weeks
    if enough and lull < POST_LULL:
        return R.passed(cid, offer_id, measurements=ms, limitation=lim,
                        evidence_refs=refs,
                        searched_source_ids=_searched(p, cid),
                        observation=tally + ".")
    if recent and len(hit) * 2 >= weeks:
        gap = (f"затишье {lull} {R.plural(lull, 'неделя', 'недели', 'недель')} "
               f"подряд" if lull >= POST_LULL else "")
        rare = "" if enough else "в среднем реже раза в неделю"
        return R.partial(cid, offer_id, measurements=ms, limitation=lim,
                         evidence_refs=refs,
                         searched_source_ids=_searched(p, cid),
                         observation=tally + "; " + ", ".join(
                             x for x in (rare, gap) if x) + ".")
    if recent:
        obs = (tally + f"; без публикаций — {empty} "
               f"{R.plural(empty, 'неделя', 'недели', 'недель')}.")
    else:
        last = max(d for _, d in dated)
        obs = (f"За {period} ни одной публикации; последняя — "
               f"{last:%d.%m.%Y}.")
    return R.failed(cid, offer_id, measurements=ms, limitation=lim,
                    evidence_refs=refs,
                    searched_source_ids=_searched(p, cid), observation=obs)


def c_7_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Покрытие предполагаемых вопросов покупателя.

    Упрощение, согласованное отдельно: вопросы **не генерируются**, берутся
    только реально заданные в комментариях. Генерация вопросов по теме
    продукта создавала бы требования, которых покупатель не предъявлял,
    и штрафовала за их невыполнение.

    Вопросы о цене, составе и способе покупки исключаются: ТЗ запрещает
    повторный штраф за то, что уже оценено в блоке 10.
    """
    cid, zero = "7.2", _Zero(p)
    qs = (sig.get("content") or {}).get("questions") or []
    if not qs:
        return R.insufficient(cid, offer_id,
                              "Вопросов покупателей в разобранных "
                              "комментариях не найдено.",
                              searched_source_ids=_searched(p, cid))

    scored = [q for q in qs if not q.get("about_price_or_composition")
              and (q.get("origin_quote") or "").strip()]
    excluded = len(qs) - len(scored)
    if not scored:
        return R.not_applicable(cid, offer_id,
                                f"Все найденные вопросы ({excluded}) касаются "
                                f"цены, состава или способа покупки — они "
                                f"оценены в блоке 10 и повторно "
                                f"не штрафуются.",
                                searched_source_ids=_searched(p, cid))

    full = [q for q in scored if q.get("answer_status") == "full"]
    part = [q for q in scored if q.get("answer_status") == "partial"]
    m = R.Measurement(cid, "Вопросов с полным ответом",
                      matched_count=len(full), evaluated_count=len(scored),
                      item_labels=[q.get("text", "") for q in scored],
                      sample_scope="вопросы из комментариев разобранной выборки")
    # Вопросы показываются поимённо: «ни один из 7 не раскрыт» без списка
    # не говорит читателю, о чём вообще спрашивали.
    ST_RU = {"full": "раскрыт", "partial": "раскрыт частично",
             "none": "не раскрыт"}
    checks = [{"check": "buyer_question", "text": q.get("text"),
               "status": ST_RU.get(q.get("answer_status"), q.get("answer_status")),
               "asked": q.get("origin_quote"),
               "missing": q.get("missing_parts") or ""}
              for q in scored]
    refs = [R.EvidenceRef(source_id=p.resolve(q.get("answer_source_id") or "") or "",
                          quote=(q.get("answer_quote") or "")[:300])
            for q in (full + part)]
    refs = [r for r in refs if r.source_id]
    tail = (f" Ещё {excluded} вопросов о цене или составе учтены в блоке 10."
            if excluded else "")

    if len(full) == len(scored):
        return R.passed(cid, offer_id, evidence_refs=refs, measurements=[m],
                        searched_source_ids=_searched(p, cid),
                        mandatory_checks=checks,
                        observation=f"Все заданные вопросы ({len(full)}) "
                                    f"раскрыты полностью.{tail}")
    if full or part:
        gaps = "; ".join(q.get("missing_parts") or q.get("text", "")
                         for q in part[:2])
        return R.partial(cid, offer_id, evidence_refs=refs, measurements=[m],
                         searched_source_ids=_searched(p, cid),
                         mandatory_checks=checks,
                         observation=f"Полностью раскрыто {len(full)} "
                                     f"из {len(scored)} вопросов, частично — "
                                     f"{len(part)}.{tail}",
                         why=f"Не хватает: {gaps}" if gaps else "")
    return zero(cid, offer_id,
                f"Ни один из {len(scored)} заданных вопросов не раскрыт даже "
                f"частично.{tail}", measurements=[m], mandatory_checks=checks)


# ──────────────────────────  10.2: состав покупки  ────────────────────────────

def c_10_2(sig: dict, offer_id: str, p: Passport) -> R.CriterionResult:
    """Раскрыто содержание покупки.

    Перечень нужных сведений формируется по типу продукта **до** оценки
    и не включает цену, аудиторию, CTA и результат — они оценены отдельно.
    """
    cid, zero = "10.2", _Zero(p)
    osig = _offer_sig(sig, offer_id)
    if osig is None:
        return _no_offer_data(cid, offer_id, p)
    comp = osig.get("composition") or {}
    required = comp.get("required_elements") or []
    found = [x for x in (comp.get("found_elements") or [])
             if (x.get("quote") or "").strip()]

    if not required:
        return R.insufficient(cid, offer_id,
                              "Перечень сведений о составе для этого типа "
                              "продукта не сформирован — оценивать "
                              "заполненность нечему.",
                              searched_source_ids=_searched(p, cid))

    # Критерий спрашивает о покрытии заранее зафиксированного перечня, а не
    # о числе находок: модель может найти больше, чем требовалось. Числитель —
    # пересечение, иначе доля вылетает за 100%.
    # Перечень и находки формулирует одна и та же модель, но разными словами:
    # «программа» против «программа курса». Сравнение по точному совпадению
    # давало «0 из 5» при реально найденных элементах, поэтому сопоставляем
    # с допуском на вложенность.
    def _norm(x) -> str:
        return re.sub(r"\s+", " ", (x or "").strip().lower())

    def _same(a: str, b: str) -> bool:
        a, b = _norm(a), _norm(b)
        return bool(a and b and (a == b or a in b or b in a))

    covered = [r for r in required
               if any(_same(r.get("element"), x.get("element")) for x in found)]
    extra = [x for x in found
             if not any(_same(r.get("element"), x.get("element"))
                        for r in required)]

    # Ни одного совпадения при непустых находках — перечень и находки
    # не сопоставимы. Показывать «0 из 5» в этом случае значит утверждать
    # пробел, которого мы не установили.
    mismatched = bool(found) and not covered
    m = R.Measurement(cid, "Элементов состава раскрыто",
                      matched_count=0 if mismatched else len(covered),
                      evaluated_count=0 if mismatched else len(required),
                      unknown_count=len(required) if mismatched else 0,
                      item_labels=[x.get("element", "") for x in required],
                      sample_scope="перечень по типу продукта")
    checks = [{"check": "composition_requirement",
               "element": x.get("element"), "reason": x.get("reason")}
              for x in required]

    if not found and not comp.get("any_description"):
        return zero(cid, offer_id,
                    "Определить, что именно получает покупатель, нельзя: "
                    "состав покупки не описан.",
                    measurements=[m], mandatory_checks=checks)
    if mismatched:
        return R.partial(cid, offer_id, evidence_refs=_refs(p, found),
                         measurements=[m], mandatory_checks=checks,
                         searched_source_ids=_searched(p, cid),
                         observation=f"Что входит в продукт, описано: "
                                     f"есть {len(found)} "
                                     f"{R.plural(len(found), 'сведение', 'сведения', 'сведений')}, "
                                     f"но сверить их с тем, что нужно "
                                     f"для такого продукта, не удалось.",
                         why=comp.get("missing_essential") or
                             "Полноту состава по перечню подтвердить нельзя.")
    tail = (f" Сверх этого описано ещё {len(extra)}." if extra else "")
    if len(covered) == len(required):
        return R.passed(cid, offer_id, evidence_refs=_refs(p, found),
                        measurements=[m], mandatory_checks=checks,
                        searched_source_ids=_searched(p, cid),
                        observation=f"Что входит в продукт, описано "
                                    f"полностью: есть все {len(required)} "
                                    f"нужных сведений.{tail}")
    missing = comp.get("missing_essential") or ", ".join(
        x.get("element", "") for x in required if x not in covered)
    return R.partial(cid, offer_id, evidence_refs=_refs(p, found),
                     measurements=[m], mandatory_checks=checks,
                     searched_source_ids=_searched(p, cid),
                     observation=f"Что входит в продукт, описано "
                                 f"частично: из {len(required)} нужных "
                                 f"сведений есть {len(covered)}.",
                     why=f"Не хватает: {missing}"
                         if missing else "")


# ──────────────────────────────  реестр рубрик  ───────────────────────────────
#
# Критерий → (функция, проходы извлечения, без которых он неоценим).

SIGNAL_CRITERIA.update({
    "1.1": (c_1_1, ("page",)),
    "1.2": (c_1_2, ("page",)),
    "2.1": (c_2_1, ("page",)),
    "2.2": (c_2_2, ("page",)),
    "3.1": (c_3_1, ("profile",)),
    "3.2": (c_3_2, ("profile",)),
    # 4.1, 4.3 и 4.4 опираются на состав ссылок шапки: без прохода нельзя
    # утверждать даже того, что ссылок нет. 4.2 от признаков не зависит —
    # его источник (материалы перехода) вне объёма при любом извлечении.
    # 4.1, 4.2 и 4.4 от извлечения не зависят: они вне объёма автоматической
    # проверки при любом прогоне, а признаки лишь дополняют наблюдение.
    # 4.3 без подписей ссылок оценивать нечем.
    "4.1": (c_4_1, ()),
    "4.2": (c_4_2, ()),
    "4.3": (c_4_3, ("profile",)),
    "4.4": (c_4_4, ()),
    "5.1": (c_5_1, ("page",)),
    "5.2": (c_5_2, ("page",)),
    "5.3": (c_5_3, ("highlights",)),
    "5.4": (c_5_4, ("highlights",)),
    "6.1": (c_6_1, ("profile", "page")),
    "7.1": (c_7_1, ("content",)),
    "7.2": (c_7_2, ("content",)),
    "7.3": (c_7_3, ()),
    "10.1": (c_10_1, ("offers",)),
    "10.2": (c_10_2, ("offers",)),
    "10.3": (c_10_3, ("offers",)),
    "10.4": (c_10_4, ("offers",)),
})
