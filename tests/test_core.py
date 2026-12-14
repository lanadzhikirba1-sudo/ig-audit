#!/usr/bin/env python3
"""
Приёмочные сценарии ТЗ 10 — та часть, которую закрывает ядро результата.

Запуск: `.venv/bin/python -m tests.test_core`. Без pytest намеренно: в проекте
его нет, а тянуть зависимость ради ассертов не нужно.

Ядро отвечает за сценарии 1, 2, 3, 6 и за арифметику ТЗ 7. Остальные
сценарии касаются конкретных критериев и будут добавляться вместе с ними —
их список приведён в конце файла, чтобы было видно, что ещё не покрыто.

Тест здесь — не проверка «код запускается». Каждый проверяет, что код
**не даёт** сделать неверное утверждение о блоге: выставить ноль за
недоступный источник, показать 0% при несобранном аккаунте, посчитать
покрытие по неполному знаменателю.
"""
from __future__ import annotations

import sys
import traceback

from pipeline import checklist, result as R
from pipeline.passport import ContentUnit, Passport

CASES: list = []


def case(name: str):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


def eq(got, want, what: str = "") -> None:
    if got != want:
        raise AssertionError(f"{what or 'значение'}: получено {got!r}, "
                             f"ожидается {want!r}")


def raises(exc, fn, what: str = "") -> Exception:
    try:
        fn()
    except exc as e:
        return e
    raise AssertionError(f"{what or 'вызов'}: ожидалось исключение "
                         f"{exc.__name__}, его не было")


# ──────────────────────────────  вспомогательное  ─────────────────────────────

def full_passport() -> Passport:
    """Паспорт, в котором все источники получены — чтобы нули были законны."""
    p = Passport()
    for t in ("P", "C", "H", "S", "M", "R"):
        p.declare(t, "fetched", discovered=1, fetched=1, processed=1)
        p.add(ContentUnit(source_id=f"{t}:1", source_type=t, text="материал"))
    return p


def ev(sid: str = "P:1") -> list[R.EvidenceRef]:
    return [R.EvidenceRef(source_id=sid, quote="цитата")]


def run_with(offer: R.OfferResult, passport: Passport | None = None) -> R.Run:
    run = R.Run(run_id="r1", profile_id="u1",
                profile_url="https://www.instagram.com/u1/",
                snapshot_id="s1", collected_at="2026-10-15T10:00:00Z",
                passport=passport or full_passport(),
                scope="30 публикаций")
    run.add_offer(offer)
    return run


def filled_offer(passport: Passport | None = None) -> R.OfferResult:
    """Предложение, у которого все 25 критериев закрыты «не реализовано»."""
    o = R.OfferResult(offer_id="o1", name="Консультация")
    o.fill_missing()
    return o


# ───────────────────────────────  арифметика ТЗ 7  ────────────────────────────

@case("ТЗ 7: пример расчёта воспроизводится по всем трём показателям")
def t_spec_example():
    # Числа взяты из примера ТЗ 7 и проверяют формулу, а не состав
    # реестра: они не меняются при добавлении критериев.
    t = R.Totals(full_count=12, partial_count=6, failed_count=2,
                 unknown_count=3, not_applicable_count=2)
    eq(t.total_count, 25, "сумма категорий примера")
    eq(t.evaluated_count, 20, "N")
    eq(t.earned_points, 30, "набрано баллов")
    eq(t.available_points, 40, "доступно баллов")
    eq(t.score_percent, 75.0, "итоговый балл")
    eq(t.fully_met_percent, 60.0, "доля полного выполнения")
    eq(t.coverage_percent, 87.0, "покрытие")


@case("ТЗ 7: неприменимое исключается из знаменателей, недостаток данных — нет")
def t_denominators():
    # A не влияет ни на один показатель, кроме покрытия через N.
    a = R.Totals(full_count=2, partial_count=0, failed_count=0,
                 unknown_count=0, not_applicable_count=23)
    eq(a.score_percent, 100.0, "балл при A=23")
    eq(a.coverage_percent, 100.0, "покрытие при A=23")
    # U не входит в знаменатель балла, но режет покрытие.
    u = R.Totals(full_count=2, partial_count=0, failed_count=0,
                 unknown_count=23, not_applicable_count=0)
    eq(u.score_percent, 100.0, "балл при U=23")
    eq(u.coverage_percent, 8.0, "покрытие при U=23")


@case("ТЗ 7: нулевой знаменатель даёт null и «Не рассчитано», а не 0% и не 100%")
def t_zero_denominator():
    t = R.Totals(full_count=0, partial_count=0, failed_count=0,
                 unknown_count=20, not_applicable_count=5)
    eq(t.score_percent, None, "балл")
    eq(t.fully_met_percent, None, "доля полного выполнения")
    eq(t.coverage_percent, 0.0, "покрытие")
    eq(R.fmt_pct(t.score_percent), "Не рассчитано", "подпись балла")
    caps = t.captions()
    if "0%" in caps["score"] or "100%" in caps["score"]:
        raise AssertionError(f"подпись подставила процент: {caps['score']}")


@case("ТЗ 7: частичное выполнение приносит 1 балл, а не ноль")
def t_partial_counts():
    none = R.Totals(0, 0, 10, 0, 0)
    some = R.Totals(0, 10, 0, 0, 0)
    eq(none.score_percent, 0.0, "все нули")
    eq(some.score_percent, 50.0, "все частично")


@case("ТЗ 7: процент округляется до одного знака, «,0» убирается")
def t_rounding():
    eq(R.fmt_pct(87.0), "87%", "целое")
    eq(R.fmt_pct(66.666), "66,7%", "дробное")
    eq(R.fmt_pct(0.0), "0%", "ноль")


@case("ТЗ 7: при U > 0 итог не утверждает, что выполнено всё")
def t_diagnosis_unknown():
    d = R.safe_diagnosis(R.Totals(5, 0, 0, 3, 0))
    if "Все применимые требования выполнены" in d:
        raise AssertionError(f"итог умолчал о непроверенном: {d}")
    if "проверить не удалось" not in d:
        raise AssertionError(f"итог не назвал непроверенное: {d}")


@case("ТЗ 7: при N1 > 0 итог не утверждает полного выполнения проверенного")
def t_diagnosis_partial():
    d = R.safe_diagnosis(R.Totals(5, 2, 0, 0, 0))
    if "выполнены полностью" in d:
        raise AssertionError(f"итог скрыл частичное выполнение: {d}")


@case("Склонение числительных в итоге корректно")
def t_plural():
    eq(R._items(1), "1 пункт")
    eq(R._items(3), "3 пункта")
    eq(R._items(5), "5 пунктов")
    eq(R._items(11), "11 пунктов")
    eq(R._items(21), "21 пункт")


# ───────────────────────────  статусы и баллы ТЗ 4  ───────────────────────────

@case("ТЗ 4: балл выводится из статуса, рассинхрон невозможен")
def t_score_from_status():
    eq(R.passed("1.1", "o1", evidence_refs=ev()).score, 2)
    eq(R.partial("1.1", "o1", evidence_refs=ev()).score, 1)
    eq(R.failed("1.1", "o1").score, 0)
    eq(R.insufficient("1.1", "o1", "источник недоступен").score, None)
    eq(R.not_applicable("1.1", "o1", "нет предложения").score, None)


@case("ТЗ 4: для 3.2 и 6.1 промежуточный балл невозможен")
def t_no_partial():
    for cid in ("3.2", "6.1"):
        raises(ValueError, lambda c=cid: R.partial(c, "o1", evidence_refs=ev()),
               f"частичный балл для {cid}")
    # Для остальных — допустим.
    R.partial("1.1", "o1", evidence_refs=ev())


@case("ТЗ 4: неприменимость и недостаток данных требуют причины")
def t_reasons_required():
    raises(ValueError, lambda: R.CriterionResult("1.1", "o1", R.NOT_APPLICABLE),
           "неприменимость без причины")
    raises(ValueError, lambda: R.CriterionResult("1.1", "o1", R.INSUFFICIENT),
           "недостаток данных без ограничения")


@case("Неизвестный критерий отклоняется при создании")
def t_unknown_criterion():
    raises(ValueError, lambda: R.passed("9.1", "o1"), "критерий блока 9")
    raises(ValueError, lambda: R.passed("11.7", "o1"), "выдуманный критерий")


@case("Невошедшая проверка не даёт балла и не утверждает отсутствия у блога")
def t_not_implemented():
    r = R.not_implemented("7.2", "o1")
    eq(r.status, R.INSUFFICIENT, "статус")
    eq(r.score, None, "балл")
    eq(r.counts_toward_score, False, "входит в шкалу")
    if "не вошёл" not in r.limitation:
        raise AssertionError(f"причина не сказана: {r.limitation}")
    # Текст читает клиент: устройство сервиса его не касается.
    for bad in ("сервис", "инструмент", "реализован", "автоматическ"):
        if bad in r.limitation.lower():
            raise AssertionError(f"в тексте для клиента «{bad}»: {r.limitation}")


# ────────────────────────  приёмочные сценарии ТЗ 10  ─────────────────────────

@case("Сценарий 1: состав чек-листа фиксирован, блока 9 нет")
def t_scenario_1():
    # Версия 1.2 добавила 5.3 и 5.4 в блок «Актуальные». Число держится
    # явной константой, а не выводится из реестра: иначе случайно забытый
    # или задублированный критерий перестанет быть ошибкой.
    eq(len(checklist.CRITERIA), checklist.EXPECTED_COUNT, "критериев в реестре")
    eq(checklist.blocks_present(), [1, 2, 3, 4, 5, 6, 7, 10], "блоки")
    o = filled_offer()
    eq(len(o.results), checklist.EXPECTED_COUNT, "критериев в результате")
    eq(R.validate(run_with(o)), [], "нарушения валидации")

    # Недобор критериев отклоняется: иначе покрытие посчитается по неполному
    # знаменателю и выйдет завышенным.
    short = R.OfferResult(offer_id="o1", name="Консультация")
    short.add(R.passed("1.1", "o1", evidence_refs=ev()))
    bad = R.validate(run_with(short))
    if not any("должно быть ровно" in p for p in bad):
        raise AssertionError(f"неполный набор не отклонён: {bad}")


@case("Сценарий 2: при недоступном аккаунте нет ложного отчёта с 0%")
def t_scenario_2():
    empty = Passport()
    empty.declare("P", "unavailable")
    o = R.OfferResult(offer_id="o1", name="неизвестно")
    o.fill_missing()
    bad = R.validate(run_with(o, empty))
    if not any("паспорт данных пуст" in p for p in bad):
        raise AssertionError(f"пустой сбор не отклонён: {bad}")
    raises(R.InvalidResult, lambda: R.ensure_valid(run_with(o, empty)),
           "показ отчёта по несобранному аккаунту")

    # При этом сам итог не называет 0% — он не рассчитан.
    eq(o.totals.score_percent, None, "балл по несобранному аккаунту")


@case("Сценарий 3: при недоступных актуальных отсутствие не утверждается")
def t_scenario_3():
    p = Passport()
    p.declare("P", "fetched", discovered=1, fetched=1, processed=1)
    p.add(ContentUnit(source_id="P:1", source_type="P", text="био"))
    p.declare("C", "fetched", discovered=5, fetched=5, processed=5)
    p.add(ContentUnit(source_id="C:1", source_type="C", text="пост"))
    p.declare("H", "unavailable", truncation_reason="содержимое не получено")

    # 5.1 читает H, P, C. Актуальные недоступны — ноль недопустим.
    ok, why = p.may_assert_absence(("H", "P", "C"))
    eq(ok, False, "право утверждать отсутствие")
    if "актуальные" not in why:
        raise AssertionError(f"причина не называет недоступный источник: {why}")

    o = R.OfferResult(offer_id="o1", name="Консультация")
    o.add(R.failed("5.1", "o1"))
    o.fill_missing()
    bad = R.validate(run_with(o, p))
    if not any("сценарий 3" in x for x in bad):
        raise AssertionError(f"ноль за недоступный источник не отклонён: {bad}")

    # Тот же критерий как «недостаточно данных» проходит.
    o2 = R.OfferResult(offer_id="o1", name="Консультация")
    o2.add(R.insufficient("5.1", "o1", why))
    o2.fill_missing()
    eq(R.validate(run_with(o2, p)), [], "нарушения при честном статусе")


@case("Сценарий 3: подтверждённое отсутствие актуальных ноль разрешает")
def t_scenario_3_confirmed():
    p = Passport()
    for t in ("P", "C"):
        p.declare(t, "fetched", discovered=1, fetched=1, processed=1)
        p.add(ContentUnit(source_id=f"{t}:1", source_type=t, text="материал"))
    p.declare("H", "confirmed_absent", discovered=0, fetched=0, processed=0)
    ok, _ = p.may_assert_absence(("H", "P", "C"))
    eq(ok, True, "право утверждать отсутствие при нуле папок")


@case("Сценарий 6: без кейсов 6.2–6.4 не дают трёх штрафов")
def t_scenario_6():
    o = R.OfferResult(offer_id="o1", name="Консультация")
    reason = ("Кейсов клиентов в доступных материалах не обнаружено — "
              "отсутствие оснований учтено в 6.1.")
    o.add(R.failed("6.1", "o1"))
    for cid in ("6.2", "6.3", "6.4"):
        o.add(R.not_applicable(cid, "o1", reason))
    o.fill_missing()
    eq(R.validate(run_with(o)), [], "нарушения валидации")

    block6 = o.block_totals()[6]
    eq(block6.failed_count, 1, "штрафов в блоке 6")
    eq(block6.not_applicable_count, 3, "неприменимых в блоке 6")
    eq(block6.available_points, 2, "доступных баллов в блоке 6")


@case("Сценарий 5: критерии считаются по каждому предложению отдельно")
def t_scenario_5():
    run = R.Run(run_id="r1", profile_id="u1",
                profile_url="https://www.instagram.com/u1/",
                snapshot_id="s1", collected_at="2026-10-15T10:00:00Z",
                passport=full_passport(), scope="30 публикаций")
    for oid, name in (("o1", "Консультация"), ("o2", "Курс")):
        o = R.OfferResult(offer_id=oid, name=name)
        o.add(R.passed("10.1", oid, evidence_refs=ev()))
        o.fill_missing()
        run.add_offer(o)
    eq(R.validate(run), [], "нарушения валидации")
    eq(len(run.offers), 2, "предложений в запуске")
    for o in run.offers:
        eq(o.totals.total_count, checklist.EXPECTED_COUNT,
           f"сумма категорий для {o.offer_id}")

    # Критерий одного предложения нельзя положить в другое.
    raises(ValueError,
           lambda: run.offers[0].add(R.passed("10.2", "o2", evidence_refs=ev())),
           "чужой offer_id")
    raises(ValueError, lambda: run.add_offer(R.OfferResult("o1", "Дубль")),
           "повторный offer_id")


# ─────────────────────────────  валидация ТЗ 9  ───────────────────────────────

@case("ТЗ 9: ссылка на отсутствующий источник отклоняется")
def t_unknown_source_ref():
    o = R.OfferResult(offer_id="o1", name="Консультация")
    o.add(R.passed("1.1", "o1",
                   evidence_refs=[R.EvidenceRef(source_id="C:999",
                                                quote="которого нет")]))
    o.fill_missing()
    bad = R.validate(run_with(o))
    if not any("отсутствующие источники" in p for p in bad):
        raise AssertionError(f"висячая ссылка не отклонена: {bad}")


@case("ТЗ 4: положительный балл без доказательств отклоняется")
def t_positive_needs_evidence():
    o = R.OfferResult(offer_id="o1", name="Консультация")
    o.add(R.passed("1.1", "o1"))
    o.fill_missing()
    bad = R.validate(run_with(o))
    if not any("без ссылок на доказательства" in p for p in bad):
        raise AssertionError(f"балл без доказательств не отклонён: {bad}")


@case("ТЗ 9: измерение с числителем больше знаменателя отклоняется")
def t_bad_measurement():
    o = R.OfferResult(offer_id="o1", name="Консультация")
    o.add(R.partial("6.2", "o1", evidence_refs=ev("C:1"),
                    measurements=[R.Measurement("6.2", "кейсы с задачей",
                                                matched_count=5,
                                                evaluated_count=3)]))
    o.fill_missing()
    bad = R.validate(run_with(o))
    if not any("больше знаменателя" in p for p in bad):
        raise AssertionError(f"невозможная доля не отклонена: {bad}")


@case("ТЗ 6: измерение показывает числитель, знаменатель и недоступное")
def t_measurement_caption():
    m = R.Measurement("6.2", "Кейсы с исходной задачей", matched_count=2,
                      evaluated_count=3, unknown_count=1,
                      sample_scope="30 публикаций")
    eq(m.ratio_percent, 66.7, "доля")
    cap = m.caption()
    for part in ("2 из 3", "66,7%", "недоступно 1"):
        if part not in cap:
            raise AssertionError(f"в подписи нет «{part}»: {cap}")
    eq(R.Measurement("6.2", "нет кейсов", 0, 0).ratio_percent, None,
       "доля при нулевом знаменателе")


@case("ТЗ 9: нереализованная проверка не может нести балл")
def t_not_implemented_no_score():
    o = R.OfferResult(offer_id="o1", name="Консультация")
    o.add(R.passed("7.2", "o1", evidence_refs=ev("C:1"),
                   implementation_status="not_implemented"))
    o.fill_missing()
    bad = R.validate(run_with(o))
    if not any("не может давать балл" in p for p in bad):
        raise AssertionError(f"нереализованная проверка дала балл: {bad}")


@case("ТЗ 9: объект запуска сериализуется с обязательными полями")
def t_serialization():
    run = run_with(filled_offer())
    d = run.as_dict()
    for key in ("run_id", "profile_id", "profile_url", "snapshot_id",
                "collected_at", "checklist_version", "scope", "passport",
                "offers"):
        if key not in d:
            raise AssertionError(f"в объекте запуска нет поля {key}")
    eq(d["checklist_version"], checklist.CHECKLIST_VERSION, "версия чек-листа")
    crit = d["offers"][0]["criteria"][0]
    for key in ("criterion_id", "offer_id", "status", "score",
                "applicability_reason", "observation", "evidence_refs",
                "searched_source_ids", "limitation", "required_sources",
                "extraction_fields", "evaluation_method", "rule_version",
                "implementation_status", "mandatory_checks"):
        if key not in crit:
            raise AssertionError(f"в объекте критерия нет поля {key}")
    totals = d["offers"][0]["totals"]
    for key in ("full_count", "partial_count", "failed_count", "unknown_count",
                "not_applicable_count", "earned_points", "available_points",
                "score_percent", "fully_met_percent", "coverage_percent",
                "diagnosis"):
        if key not in totals:
            raise AssertionError(f"в объекте итога нет поля {key}")

    import json
    json.dumps(d, ensure_ascii=False)  # должен сериализоваться целиком


@case("Сборка запуска: без предложения проверка всё равно состоится")
def t_start_run_no_offer():
    ctx = {"username": "u1", "collected_at": "2026-10-15T10:00:00Z"}
    run = R.start_run(ctx, {"offers": [], "no_offer_found": True},
                      full_passport(), run_id="r1", scope="30 публикаций")
    eq(len(run.offers), 1, "наборов критериев")
    eq(run.offers[0].offer_id, R.NO_OFFER_ID, "offer_id заглушки")
    run.offers[0].fill_missing()
    eq(R.validate(run), [], "нарушения валидации")


@case("Сборка запуска: каждое предложение получает свой набор критериев")
def t_start_run_offers():
    ctx = {"username": "u1", "collected_at": "2026-10-15T10:00:00Z"}
    page = {"niche": {"value": "обучение"}, "audience": {"value": "новички"},
            "offers": [
                {"offer_id": "o1", "name": "Курс",
                 "benefit": {"value": "научиться"},
                 "target_action": {"value": "написать в Direct"}},
                {"offer_id": "o2", "name": "Консультация"},
            ]}
    run = R.start_run(ctx, page, full_passport(), run_id="r1")
    eq(len(run.offers), 2, "наборов критериев")
    eq(run.offers[0].benefit, "научиться", "польза перенесена")
    eq(run.offers[1].niche, "обучение", "ниша перенесена")
    for o in run.offers:
        o.fill_missing()
        eq(len(o.results), checklist.EXPECTED_COUNT,
           f"критериев для {o.offer_id}")
    eq(R.validate(run), [], "нарушения валидации")


# ──────────────────────────────  паспорт ТЗ 2.4  ──────────────────────────────

@case("ТЗ 2.4: неизвестное количество остаётся неизвестным, а не нулём")
def t_passport_unknown():
    p = Passport()
    sa = p.declare("H", "unavailable")
    eq(sa.discovered_count, None, "найдено")
    if "0" in sa.caption().split("найдено")[1].split(",")[0]:
        raise AssertionError(f"неизвестное показано нулём: {sa.caption()}")
    if "неизвестно" not in sa.caption():
        raise AssertionError(f"неизвестное не названо: {sa.caption()}")


@case("ТЗ 2.4: усечение выборки обязано иметь причину")
def t_passport_truncation():
    p = Passport()
    raises(ValueError, lambda: p.declare("C", "partial", discovered=100,
                                         fetched=30),
           "усечение без причины")
    p.declare("C", "partial", discovered=100, fetched=30,
              truncation_reason="объём запуска ограничен 30 публикациями",
              truncation_kind="scope")


@case("ТЗ 2.4: source_id уникален, состояния проверяются")
def t_passport_integrity():
    p = Passport()
    p.declare("C", "fetched", discovered=1, fetched=1, processed=1)
    p.add(ContentUnit(source_id="C:1", source_type="C"))
    raises(ValueError, lambda: p.add(ContentUnit(source_id="C:1",
                                                 source_type="C")),
           "повторный source_id")
    raises(ValueError, lambda: p.declare("C", "выдумано"), "статус вне ТЗ")
    raises(ValueError, lambda: p.declare("X", "fetched"), "тип источника вне ТЗ")
    raises(ValueError, lambda: ContentUnit(source_id="q", source_type="C",
                                           processing_state="какое-то"),
           "состояние обработки вне ТЗ")


@case("ТЗ 4: ограниченная нами выборка не лишает права на ноль, но требует оговорки")
def t_scope_vs_failure():
    # Мы сами взяли 30 из 501 — объём, «принятый для запуска» (ТЗ 4).
    scoped = Passport()
    scoped.declare("C", "partial", discovered=501, fetched=30, processed=30,
                   truncation_reason="объём запуска ограничен 30 публикациями",
                   truncation_kind="scope")
    scoped.add(ContentUnit(source_id="C:1", source_type="C", text="пост"))
    ok, _ = scoped.may_assert_absence(("C",))
    eq(ok, True, "ноль по сознательно ограниченной выборке")
    caveat = scoped.scope_caveat(("C",))
    for part in ("30", "501"):
        if part not in caveat:
            raise AssertionError(f"оговорка не называет объём: {caveat}")

    # Получить не удалось — вывод запрещён, сведения могли быть в недостающем.
    broken = Passport()
    broken.declare("C", "partial", discovered=501, fetched=30, processed=30,
                   truncation_reason="сбор прервался",
                   truncation_kind="failure")
    broken.add(ContentUnit(source_id="C:1", source_type="C", text="пост"))
    ok, why = broken.may_assert_absence(("C",))
    eq(ok, False, "ноль по недобранной выборке")
    if "могли быть размещены" not in why:
        raise AssertionError(f"причина не объясняет запрет: {why}")
    eq(broken.scope_caveat(("C",)), "", "оговорка об объёме при сбое")


@case("ТЗ 2.4: частично полученный источник обязан объяснить вид усечения")
def t_partial_needs_kind():
    p = Passport()
    raises(ValueError,
           lambda: p.declare("C", "partial", discovered=501, fetched=30,
                             truncation_reason="взяли часть"),
           "частичный источник без вида усечения")
    raises(ValueError,
           lambda: p.declare("C", "partial", discovered=501, fetched=30,
                             truncation_reason="взяли часть",
                             truncation_kind="какой-то"),
           "недопустимый вид усечения")


@case("Вне объёма анализа: источник не даёт права на отрицательный вывод")
def t_out_of_scope():
    p = Passport()
    p.declare("S", "out_of_scope",
              truncation_reason="Stories не входят в объём первой версии")
    ok, why = p.may_assert_absence(("C", "S", "H"))
    eq(ok, False, "ноль при источнике вне объёма")
    if "Stories" not in why:
        raise AssertionError(f"причина не называет источник вне объёма: {why}")


@case("Молчание о источнике не даёт права на отрицательный вывод")
def t_passport_silence():
    p = Passport()
    p.declare("P", "fetched", discovered=1, fetched=1, processed=1)
    eq(p.status_of("H"), "unavailable", "необъявленный тип")
    ok, _ = p.may_assert_absence(("H",))
    eq(ok, False, "право утверждать отсутствие по необъявленному источнику")


# ────────────────────────────────────  запуск  ────────────────────────────────

#: Сценарии ТЗ 10, которые ядро закрыть не может — они про конкретные
#: критерии и добавляются вместе с ними. Список держится здесь, чтобы
#: непокрытое было видно, а не забылось.
PENDING = """
  4  внешняя ссылка не получает автоматического подтверждения  → блок 4
  7–24 остальные сценарии                                      → критерии
"""


def main() -> int:
    failed = 0
    for name, fn in CASES:
        try:
            fn()
        except Exception as e:
            failed += 1
            print(f"  ✗ {name}\n      {e}")
            if not isinstance(e, AssertionError):
                traceback.print_exc()
        else:
            print(f"  ✓ {name}")
    print(f"\n{len(CASES) - failed} из {len(CASES)} сценариев пройдено")
    if not failed:
        print(f"\nещё не покрыто ядром:{PENDING}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
