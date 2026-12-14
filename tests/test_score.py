#!/usr/bin/env python3
"""
Рубрики ТЗ 1.1 на мок-признаках. Запуск: `.venv/bin/python -m tests.test_score`.

Модель здесь не вызывается: признаки подставляются руками. Так проверяется
именно рубрика — что уровень 1 даётся за «общо», а не за «половину», и что
ноль не появляется там, где объём не проверен.
"""
from __future__ import annotations

import sys
import traceback

from pipeline import result as R, score as S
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


# ──────────────────────────────  вспомогательное  ─────────────────────────────

def pp(*, posts_complete: bool = True) -> Passport:
    """Паспорт, где всё получено. `posts_complete=False` — лента недобрана."""
    p = Passport()
    p.declare("P", "fetched", discovered=1, fetched=1, processed=1)
    p.add(ContentUnit(source_id="P:profile", source_type="P", text="био",
                      aliases=["profile_bio"]))
    if posts_complete:
        p.declare("C", "fetched", discovered=2, fetched=2, processed=2)
    else:
        p.declare("C", "partial", discovered=500, fetched=2, processed=2,
                  truncation_reason="сбор прервался", truncation_kind="failure")
    for sc, pid in (("AAA", "111"), ("BBB", "222")):
        p.add(ContentUnit(source_id=f"C:{sc}", source_type="C", text="пост",
                          published_at="2026-09-01T00:00:00Z",
                          aliases=[sc, pid,
                                   f"https://www.instagram.com/p/{sc}/"]))
    p.declare("H", "fetched", discovered=1, fetched=1, processed=1)
    p.add(ContentUnit(source_id="H:1", source_type="H", text="обо мне",
                      aliases=["1"]))
    p.declare("M", "fetched", discovered=1, fetched=1, processed=1)
    p.add(ContentUnit(source_id="M:AAA:0", source_type="M", text="вопрос"))
    p.declare("S", "out_of_scope", truncation_reason="вне объёма")
    p.declare("R", "out_of_scope", truncation_reason="вне объёма")
    return p


def sig(found: bool = True, quote: str = "цитата", src: str = "AAA") -> dict:
    return {"found": found, "quote": quote if found else "", "source_id": src}


def graded(level: str, value: str = "польза", quote: str = "цитата",
           src: str = "profile_bio", gap: str = "") -> dict:
    return {"level": level, "value": value, "quote": quote, "source_id": src,
            "gap": gap}


def wrap(*, profile: dict | None = None, page: dict | None = None) -> dict:
    """Признаки в форме, которую отдаёт `signals.extract`.

    Предложения лежат отдельным ключом: их схема вынесена из прохода
    по блогу, потому что вместе грамматика не компилируется.
    """
    base_profile = {"who_element": sig(False), "offer_element": sig(False),
                    "subscription_invited": False,
                    "content_function_claimed": False, "service_page": False,
                    "subscription_promise": sig(False),
                    "bio_numeric_claims": [], "contradiction": ""}
    base_page = {"addressee": {"designated": False, "only_everyone": False,
                               "category": sig(False),
                               "situation_or_task": sig(False)},
                 "audience_tasks": [], "trust_materials": [], "offers": []}
    base_profile.update(profile or {})
    base_page.update(page or {})
    offers = base_page.pop("offers", [])
    return {"profile": base_profile, "page": base_page,
            "offers": {"offers": offers} if offers else {}}


def offer_sig(**kw) -> dict:
    base = {"offer_id": "o1", "benefit": graded("absent", "", ""),
            "price": sig(False), "price_request_instruction": sig(False),
            "price_by_request_only": False, "target_action": sig(False),
            "channel": sig(False), "cta": []}
    base.update(kw)
    return base


# ──────────────────────────  1.1 кому предназначено  ──────────────────────────

@case("1.1: задача адресата даёт 2, одна категория — 1, «для всех» — 0")
def t_1_1():
    p = pp()
    full = wrap(page={"addressee": {"designated": True, "only_everyone": False,
                                    "category": sig(True, "моушн-дизайнеры"),
                                    "situation_or_task": sig(True, "генерят в стол")}})
    eq(S.c_1_1(full, "o1", p).status, R.PASSED, "задача есть")

    only_cat = wrap(page={"addressee": {"designated": True, "only_everyone": False,
                                        "category": sig(True, "предприниматели"),
                                        "situation_or_task": sig(False)}})
    r = S.c_1_1(only_cat, "o1", p)
    eq(r.status, R.PARTIAL, "только категория")
    if "без задачи" not in r.observation:
        raise AssertionError(f"не объяснён пробел: {r.observation}")

    everyone = wrap(page={"addressee": {"designated": True, "only_everyone": True,
                                        "category": sig(False),
                                        "situation_or_task": sig(False)}})
    eq(S.c_1_1(everyone, "o1", p).status, R.FAILED, "«для всех»")
    eq(S.c_1_1(wrap(), "o1", p).status, R.FAILED, "адресат не обозначен")


@case("1.1: при недобранной ленте ноль заменяется на «недостаточно данных»")
def t_1_1_blocked():
    r = S.c_1_1(wrap(), "o1", pp(posts_complete=False))
    eq(r.status, R.INSUFFICIENT, "статус при недоборе")
    if "могли быть размещены" not in r.limitation:
        raise AssertionError(f"не объяснён запрет на ноль: {r.limitation}")


# ───────────────────────────  1.2 потребности ЦА  ─────────────────────────────

@case("1.2: конкретная задача — 2, только обобщения — 1, нет задач — 0")
def t_1_2():
    p = pp()
    concrete = wrap(page={"audience_tasks": [
        {"value": "выйти на 200 000 ₽ в месяц", "specificity": "concrete",
         "quote": "как выйти на 200 000 ₽", "source_id": "AAA"},
        {"value": "развитие", "specificity": "generic",
         "quote": "про развитие", "source_id": "BBB"}]})
    r = S.c_1_2(concrete, "o1", p)
    eq(r.status, R.PASSED, "есть конкретная")
    eq(r.measurements[0].matched_count, 1, "числитель")
    eq(r.measurements[0].evaluated_count, 2, "знаменатель")

    generic = wrap(page={"audience_tasks": [
        {"value": "успех", "specificity": "generic", "quote": "к успеху",
         "source_id": "AAA"}]})
    eq(S.c_1_2(generic, "o1", p).status, R.PARTIAL, "только обобщения")
    eq(S.c_1_2(wrap(), "o1", p).status, R.FAILED, "задач нет")


@case("1.2: задача без цитаты не считается названной")
def t_1_2_no_quote():
    nq = wrap(page={"audience_tasks": [
        {"value": "что-то важное", "specificity": "concrete", "quote": "",
         "source_id": "AAA"}]})
    eq(S.c_1_2(nq, "o1", pp()).status, R.FAILED, "признак без цитаты")


# ──────────────────────────────  3.1 и 3.2 шапка  ─────────────────────────────

@case("3.1: оба элемента — 2, один — 1, ни одного — 0")
def t_3_1():
    p = pp()
    both = wrap(profile={"who_element": sig(True, "Егор Кузьмин", "profile_bio"),
                         "offer_element": sig(True, "обучаю нейросетям",
                                              "profile_bio")})
    eq(S.c_3_1(both, "o1", p).status, R.PASSED, "оба элемента")

    one = wrap(profile={"who_element": sig(True, "Егор Кузьмин", "profile_bio"),
                        "offer_element": sig(False)})
    r = S.c_3_1(one, "o1", p)
    eq(r.status, R.PARTIAL, "один элемент")
    if "что продаётся" not in r.observation:
        raise AssertionError(f"не назван отсутствующий элемент: {r.observation}")
    eq(S.c_3_1(wrap(), "o1", p).status, R.FAILED, "ни одного")


@case("3.2: служебная страница неприменима, обещание даёт 2, его отсутствие — 0")
def t_3_2():
    p = pp()
    svc = wrap(profile={"service_page": True, "subscription_invited": False})
    eq(S.c_3_2(svc, "o1", p).status, R.NOT_APPLICABLE, "служебная страница")

    # Шапка ничего не обещает и не предлагает — требование не выполнено.
    none = S.c_3_2(wrap(), "o1", p)
    eq(none.status, R.FAILED, "шапка ничего не обещает")

    # А вот если шапку получить не удалось — тогда действительно нет данных.
    half = Passport()
    half.declare("P", "unavailable")
    half.add(ContentUnit(source_id="P:profile", source_type="P",
                         aliases=["profile_bio"]))
    for t in ("C", "H", "M", "S", "R"):
        half.declare(t, "out_of_scope", truncation_reason="вне объёма")
    eq(S.c_3_2(wrap(), "o1", half).status, R.INSUFFICIENT, "шапка недоступна")

    promised = wrap(profile={"subscription_invited": True,
                             "subscription_promise": sig(True, "разборы каждую неделю",
                                                         "profile_bio")})
    eq(S.c_3_2(promised, "o1", p).status, R.PASSED, "обещание есть")

    invited = wrap(profile={"subscription_invited": True})
    eq(S.c_3_2(invited, "o1", p).status, R.FAILED, "приглашение без пользы")


# ───────────────────────────────  6.1 доверие  ────────────────────────────────

@case("6.1: цифра опыта в био даёт 2 без дополнительного кейса")
def t_6_1_bio():
    s = wrap(profile={"bio_numeric_claims": [
        {"quote": "10 лет практики", "value_text": "10 лет",
         "metric": "опыт практики", "relates_to_author_or_offer": True,
         "is_experience_or_result": True, "excluded_reason": ""}]})
    r = S.c_6_1(s, "o1", pp())
    eq(r.status, R.PASSED, "цифра опыта")
    eq(r.mandatory_checks[0]["evidence_type"], "Числовое заявление в био",
       "тип основания")
    if "не проверялась" not in r.why:
        raise AssertionError(f"не оговорено, что истинность не проверена: {r.why}")
    if "Подтверждён" in r.observation:
        raise AssertionError(f"заявление подано как подтверждённый факт: "
                             f"{r.observation}")


@case("6.1: цена и число подписчиков цифрой опыта не считаются")
def t_6_1_excluded():
    s = wrap(profile={"bio_numeric_claims": [
        {"quote": "Цена 5000 ₽", "value_text": "5000 ₽", "metric": "цена",
         "relates_to_author_or_offer": True, "is_experience_or_result": False,
         "excluded_reason": "цена не является цифрой опыта"}]})
    eq(S.c_6_1(s, "o1", pp()).status, R.FAILED, "цена как основание")


@case("6.1: релевантный материал даёт 2, противоречие чисел — недостаточно данных")
def t_6_1_materials():
    mat = wrap(page={"trust_materials": [
        {"kind": "case", "quote": "сделали за две недели", "source_id": "AAA",
         "relevant_to_offer": True}]})
    eq(S.c_6_1(mat, "o1", pp()).status, R.PASSED, "материал есть")

    irrelevant = wrap(page={"trust_materials": [
        {"kind": "case", "quote": "про другое", "source_id": "AAA",
         "relevant_to_offer": False}]})
    eq(S.c_6_1(irrelevant, "o1", pp()).status, R.FAILED, "материал не по делу")

    contra = wrap(profile={"contradiction": "в одном месте 5 лет, в другом 12"})
    eq(S.c_6_1(contra, "o1", pp()).status, R.INSUFFICIENT, "противоречие")


# ─────────────────────────────  6.2–6.4 кейсы  ────────────────────────────────

def _case(is_case=True, a=False, path=False, b=False, pid="111"):
    return {"is_case": is_case, "point_a": a, "path": path, "point_b": b,
            "quote": "цитата кейса", "post_id": pid,
            "url": f"https://www.instagram.com/p/AAA/"}


@case("6.2–6.4: нет / часть / все — без порогов 30/70")
def t_cases_levels():
    p = pp()
    allc = [_case(a=True, pid="111"), _case(a=True, pid="222")]
    eq(S.case_criterion("6.2", allc, 0, "o1", p).status, R.PASSED, "все")

    part = [_case(a=True, pid="111"), _case(a=False, pid="222")]
    r = S.case_criterion("6.2", part, 0, "o1", p)
    eq(r.status, R.PARTIAL, "часть")
    eq(r.measurements[0].matched_count, 1, "числитель")
    eq(r.measurements[0].evaluated_count, 2, "знаменатель")

    none = [_case(a=False, pid="111"), _case(a=False, pid="222")]
    eq(S.case_criterion("6.2", none, 0, "o1", p).status, R.FAILED, "ни одного")


@case("6.2–6.4: один кейс оценивается, но без вывода о систематичности")
def t_cases_single():
    r = S.case_criterion("6.3", [_case(path=True)], 0, "o1", pp())
    eq(r.status, R.PASSED, "один кейс с признаком")
    if "систематичности" not in r.observation:
        raise AssertionError(f"нет оговорки про один кейс: {r.observation}")


@case("6.2–6.4: нечитаемые кейсы, способные изменить уровень, снимают балл")
def t_cases_unknown():
    p = pp()
    # «Все» ломается одним неподходящим нечитаемым.
    r = S.case_criterion("6.4", [_case(b=True), _case(b=True, pid="222")], 1,
                         "o1", p)
    eq(r.status, R.INSUFFICIENT, "все + нечитаемый")
    if "могут изменить уровень" not in r.limitation:
        raise AssertionError(f"не объяснено, почему балла нет: {r.limitation}")

    # «Часть» уровень уже не меняет: он останется «часть» при любом исходе.
    mixed = S.case_criterion("6.4", [_case(b=True), _case(b=False, pid="222")],
                             1, "o1", p)
    eq(mixed.status, R.PARTIAL, "часть + нечитаемый")
    eq(mixed.measurements[0].unknown_count, 1, "нечитаемые в измерении")


@case("Кейсы не размечались — это «не проверено», а не «кейсов нет»")
def t_cases_not_searched():
    p = pp()
    o = R.OfferResult(offer_id="o1", name="Курс")
    # Ни каруселей, ни разметки текста: искать кейсы было нечем.
    S.score_offer(o, {"profile": {}, "page": {}}, p, cases=[])
    for cid in ("6.2", "6.3", "6.4"):
        r = next(x for x in o.results if x.criterion_id == cid)
        eq(r.status, R.INSUFFICIENT, f"{cid} без поиска кейсов")
        if "не размечались" not in r.limitation:
            raise AssertionError(f"{cid}: {r.limitation}")


@case("Кейс из текста материала засчитывается наравне с каруселью")
def t_cases_from_text():
    p = pp()
    sg = wrap()
    sg["content"] = {"items": [{
        "source_id": "AAA", "related_to_offer": True, "functions": [],
        "duplicate_of": "", "quote": "", "warmups": [], "line": "",
        "lead_magnet": False, "cta": False,
        "case": {"is_case": True, "whose": "client", "point_a": True,
                 "actions": True, "outcome": True, "outcome_concrete": True,
                 "quote": "пришла с нулём, через месяц 200 000"}}]}
    found = S.text_cases(sg, p)
    eq(len(found), 1, "кейсов из текста")
    eq(found[0]["whose"], "client", "чей результат")
    r = S.case_criterion("6.4", found, 0, "o1", p)
    eq(r.status, R.PASSED, "итог конкретизирован")


@case("Сценарий 6: без кейсов 6.2–6.4 неприменимы, а не трижды нулевые")
def t_cases_absent():
    p = pp()
    for cid in ("6.2", "6.3", "6.4"):
        r = S.case_criterion(cid, [_case(is_case=False)], 0, "o1", p)
        eq(r.status, R.NOT_APPLICABLE, f"{cid} без кейсов")
        # Внутренняя логика «не штрафовать дважды» клиенту не показывается.
        if "штраф" in r.applicability_reason:
            raise AssertionError(f"{cid}: служебная пометка в тексте")


# ──────────────────────────────  блок 10  ─────────────────────────────────────

@case("Блок 10: предложения нет в разметке — не ноль, а отсутствие данных")
def t_offer_missing():
    p = pp()
    # Признаки есть, но по другому предложению: разошлись идентификаторы
    # между проходами извлечения. Пустота тут значит «не смотрели»,
    # а не «в блоге не сказано».
    s = wrap(page={"offers": [offer_sig(
        offer_id="other", price=sig(True, "5000 ₽"),
        target_action=sig(True, "записаться"), channel=sig(True, "Direct"))]})
    for cid, fn in (("10.1", S.c_10_1), ("10.2", S.c_10_2),
                    ("10.3", S.c_10_3), ("10.4", S.c_10_4)):
        r = fn(s, "o1", p)
        eq(r.status, R.INSUFFICIENT, f"{cid} при чужом offer_id")
        if "нет данных" not in r.limitation:
            raise AssertionError(f"{cid}: {r.limitation}")


@case("10.1: конкретное изменение — 2, абстракция — 1, нет пользы — 0")
def t_10_1():
    p = pp()
    con = wrap(page={"offers": [offer_sig(
        benefit=graded("concrete", "научиться делать AI-видео"))]})
    r = S.c_10_1(con, "o1", p)
    eq(r.status, R.PASSED, "конкретная польза")
    if "не является гарантией" not in r.why:
        raise AssertionError(f"польза подана как гарантия: {r.why}")

    gen = wrap(page={"offers": [offer_sig(
        benefit=graded("generic", "изменит вашу жизнь", gap="не сказано, что именно"))]})
    g = S.c_10_1(gen, "o1", p)
    eq(g.status, R.PARTIAL, "абстрактная польза")
    eq(g.why, "не сказано, что именно", "пробел перенесён")

    eq(S.c_10_1(wrap(page={"offers": [offer_sig()]}), "o1", p).status,
       R.FAILED, "пользы нет")


@case("10.3: инструкция расчёта даёт 2, «по запросу» без способа — 1")
def t_10_3():
    p = pp()
    price = wrap(page={"offers": [offer_sig(price=sig(True, "5000 ₽"))]})
    eq(S.c_10_3(price, "o1", p).status, R.PASSED, "цена названа")

    instr = wrap(page={"offers": [offer_sig(
        price_request_instruction=sig(True, "пришлите размеры в Direct"))]})
    eq(S.c_10_3(instr, "o1", p).status, R.PASSED, "инструкция расчёта")

    byreq = wrap(page={"offers": [offer_sig(
        price_by_request_only=True,
        target_action=sig(True, "узнать условия"))]})
    eq(S.c_10_3(byreq, "o1", p).status, R.PARTIAL, "«цена по запросу»")
    eq(S.c_10_3(wrap(page={"offers": [offer_sig()]}), "o1", p).status,
       R.FAILED, "ни цены, ни способа")


@case("10.4: действие и канал — 2, действие без способа — 1, только лайк — 0")
def t_10_4():
    p = pp()
    both = wrap(page={"offers": [offer_sig(
        target_action=sig(True, "записаться"),
        channel=sig(True, "пишите в Direct"))]})
    r = S.c_10_4(both, "o1", p)
    eq(r.status, R.PASSED, "действие и канал")

    only_action = wrap(page={"offers": [offer_sig(
        target_action=sig(True, "записаться"))]})
    eq(S.c_10_4(only_action, "o1", p).status, R.PARTIAL, "действие без способа")

    # Призыв поставить лайк не выполняет 10.4 (ТЗ 4.1).
    like = wrap(page={"offers": [offer_sig(cta=[
        {"quote": "ставьте лайк", "source_id": "AAA", "action": "лайк",
         "channel": "", "types": ["interaction"]}])]})
    eq(S.c_10_4(like, "o1", p).status, R.FAILED, "только взаимодействие")

    # Коммерческий CTA с каналом закрывает критерий.
    enq = wrap(page={"offers": [offer_sig(cta=[
        {"quote": "напишите «разбор» в Direct", "source_id": "AAA",
         "action": "узнать условия", "channel": "Direct",
         "types": ["product_enquiry"]}])]})
    e = S.c_10_4(enq, "o1", p)
    eq(e.status, R.PASSED, "коммерческий CTA")
    eq(e.mandatory_checks[0]["types"], ["обращение по продукту"],
       "тип CTA по-русски")


# ────────────────────────────  сборка предложения  ────────────────────────────

@case("Сборка: все критерии реализованы и дают согласованный итог")
def t_score_offer():
    p = pp()
    o = R.OfferResult(offer_id="o1", name="Курс")
    s = wrap(
        profile={"who_element": sig(True, "Егор", "profile_bio"),
                 "offer_element": sig(True, "обучаю", "profile_bio"),
                 "subscription_invited": True,
                 "subscription_promise": sig(True, "разборы", "profile_bio")},
        page={"addressee": {"designated": True, "only_everyone": False,
                            "category": sig(True, "дизайнеры"),
                            "situation_or_task": sig(True, "генерят в стол")},
              "audience_tasks": [{"value": "выйти на доход",
                                  "specificity": "concrete",
                                  "quote": "выйти на 200 000 ₽",
                                  "source_id": "AAA"}],
              "trust_materials": [{"kind": "case", "quote": "сделали",
                                   "source_id": "AAA",
                                   "relevant_to_offer": True}],
              "offers": [offer_sig(
                  benefit=graded("concrete", "научиться"),
                  price=sig(True, "5000 ₽"),
                  target_action=sig(True, "записаться"),
                  channel=sig(True, "Direct"))]})
    S.score_offer(o, s, p, cases=[_case(a=True, path=True, b=True)])

    from pipeline.checklist import EXPECTED_COUNT
    eq(len(o.results), EXPECTED_COUNT, "критериев всего")
    ni = [r.criterion_id for r in o.results
          if r.implementation_status == "not_implemented"]
    eq(ni, [], "нереализованных не осталось")
    # Без прохода по контенту блок 7 честно уходит в «недостаточно данных».
    for cid in ("7.1", "7.2"):
        r = next(x for x in o.results if x.criterion_id == cid)
        eq(r.status, R.INSUFFICIENT, f"{cid} без разметки контента")

    run = R.Run(run_id="r1", profile_id="u1", profile_url="https://x/",
                snapshot_id="s1", collected_at="2026-10-15T00:00:00Z",
                passport=p)
    run.add_offer(o)
    eq(R.validate(run), [], "нарушения валидации")
    t = o.totals
    eq(t.total_count, EXPECTED_COUNT, "сумма категорий")
    eq(t.evaluated_count + t.unknown_count + t.not_applicable_count,
       EXPECTED_COUNT, "баланс")


@case("Сборка: без извлечённых признаков нулей не выставляется")
def t_no_signals_no_zeros():
    # Пустые признаки выглядят в точности как ненайденные. Если не различать,
    # прогон без извлечения выставит нули по всему блоку 10 и покажет
    # процент, не посмотрев ни одного материала.
    p = pp()
    o = R.OfferResult(offer_id="o1", name="Курс")
    S.score_offer(o, {"profile": {}, "page": {}}, p,
                  cases=[_case(a=True, path=True, b=True)])

    # 7.3 считается кодом по датам публикаций и признаков не требует.
    zeros = [r.criterion_id for r in o.results
             if r.status == R.FAILED and r.criterion_id != "7.3"]
    eq(zeros, [], "нули без извлечения признаков")
    for cid in ("1.1", "1.2", "2.1", "3.1", "3.2", "6.1",
                "7.1", "7.2", "10.1", "10.3", "10.4"):
        r = next(x for x in o.results if x.criterion_id == cid)
        eq(r.status, R.INSUFFICIENT, f"{cid} без признаков")
        if "нет данных" not in r.limitation:
            raise AssertionError(f"{cid}: не сказано, что данных нет: "
                                 f"{r.limitation}")
        # Главное: текст не утверждает, что чего-то нет в блоге.
        if "Вывода о блоге по нему нет" not in r.limitation:
            raise AssertionError(f"{cid}: отсутствие данных подано как вывод "
                                 f"о блоге: {r.limitation}")

    # Кейсы из vision признаков не требуют и считаются.
    eq(next(x for x in o.results if x.criterion_id == "6.2").status, R.PASSED,
       "6.2 при пустых признаках")
    # Кейсы (6.2–6.4) и частота публикаций (7.3) признаков не требуют.
    eq(o.totals.evaluated_count, 4, "оценено без признаков")
    # 4.1, 4.2 и 4.4 вне объёма автоматической проверки при любом прогоне:
    # вердикт не зависит от извлечения, признаки лишь дополняют наблюдение.
    for cid in ("4.1", "4.2", "4.4"):
        r = next(x for x in o.results if x.criterion_id == cid)
        eq(r.status, R.NOT_APPLICABLE, f"{cid} вне объёма")
        if "разбор воронки" not in r.applicability_reason:
            raise AssertionError(f"{cid}: не отнесён к разбору воронки: "
                                 f"{r.applicability_reason}")
        from pipeline.checklist import BY_ID
        eq(BY_ID[cid].manual_only, True, f"{cid} помечен ручным")
    # Текст для клиента не рассказывает, как устроена проверка.
    for cid in ("1.1", "10.1"):
        r = next(x for x in o.results if x.criterion_id == cid)
        for bad in ("сервис", "автоматическ", "не реализован", "прогона"):
            if bad in r.limitation.lower():
                raise AssertionError(f"{cid}: в тексте для клиента "
                                     f"упоминание «{bad}»: {r.limitation}")

    # 4.3 без подписей ссылок оценивать нечем.
    r43 = next(x for x in o.results if x.criterion_id == "4.3")
    eq(r43.status, R.INSUFFICIENT, "4.3 без признаков")
    if "нет данных" not in r43.limitation:
        raise AssertionError(f"4.3: {r43.limitation}")
    from pipeline.checklist import BY_ID
    eq(BY_ID["4.3"].manual_only, False, "4.3 остаётся в автоматическом разборе")


@case("Сборка: отсутствие одного прохода не отключает критерии другого")
def t_partial_signals():
    p = pp()
    o = R.OfferResult(offer_id="o1", name="Курс")
    # Есть только проход по шапке.
    S.score_offer(o, {"profile": {"who_element": sig(True, "Егор", "profile_bio"),
                                  "offer_element": sig(True, "обучаю", "profile_bio"),
                                  "subscription_invited": False,
                                  "content_function_claimed": False,
                                  "service_page": False,
                                  "subscription_promise": sig(False),
                                  "bio_numeric_claims": [], "contradiction": ""},
                      "page": {}}, p)
    eq(next(x for x in o.results if x.criterion_id == "3.1").status, R.PASSED,
       "3.1 посчитан по шапке")
    eq(next(x for x in o.results if x.criterion_id == "1.1").status,
       R.INSUFFICIENT, "1.1 без прохода по блогу")
    # 6.1 требует оба прохода — без одного не считается.
    eq(next(x for x in o.results if x.criterion_id == "6.1").status,
       R.INSUFFICIENT, "6.1 при одном проходе")


@case("Сборка: неприменимость из контекста проверяется прежде рубрики")
def t_applicability_first():
    p = pp()
    o = R.OfferResult(offer_id="o1", name="Товар")
    app = {"10.3": (False, "Цена указана на витрине магазина, а не в профиле.")}
    S.score_offer(o, wrap(page={"offers": [offer_sig(price=sig(True, "5000 ₽"))]}),
                  p, applicability=app)
    r = next(x for x in o.results if x.criterion_id == "10.3")
    eq(r.status, R.NOT_APPLICABLE, "статус 10.3")
    eq(r.score, None, "балл 10.3")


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
    print(f"\n{len(CASES) - failed} из {len(CASES)} проверок рубрик пройдено")
    return 1 if failed else 0


@case("4.3: нет ссылок — 0, одна понятная — 2, одна без подписи — 1")
def t_4_3_count():
    p = pp()
    none = S.c_4_3({"profile": {"links": []}}, "o1", p)
    eq(none.status, R.FAILED, "ни одной ссылки")
    one = {"url": "https://t.me/x", "title": "Записаться",
           "purpose": "запись", "purpose_clear": True, "is_primary": True}
    eq(S.c_4_3({"profile": {"links": [one]}}, "o1", p).status, R.PASSED,
       "одна понятная ссылка")
    vague = {**one, "title": "", "purpose_clear": False}
    eq(S.c_4_3({"profile": {"links": [vague]}}, "o1", p).status, R.PARTIAL,
       "одна ссылка без подписи")


@case("5.3/5.4: нет актуальных — 0, кадры без текста и сбой — не проверено")
def t_no_folders():
    empty = {"highlights": {"folders": []}}
    # Папки есть, текста в кадрах нет.
    p = pp()
    for f in (S.c_5_3, S.c_5_4):
        r = f(empty, "o1", p)
        eq(r.status, R.INSUFFICIENT, f"{f.__name__}: кадры без текста")
        if "текста в кадрах нет" not in r.limitation:
            raise AssertionError(r.limitation)
    # Актуальных у профиля нет — подтверждённое отсутствие.
    p = pp()
    p.sources.pop("H", None)
    p.units = {k: u for k, u in p.units.items() if u.source_type != "H"}
    p.declare("H", "confirmed_absent", discovered=0, fetched=0, processed=0)
    for f in (S.c_5_3, S.c_5_4):
        r = f(empty, "o1", p)
        eq(r.status, R.FAILED, f"{f.__name__}: актуальных нет")
    # Сбор не сработал.
    p.sources.pop("H", None)
    p.declare("H", "unavailable")
    eq(S.c_5_4(empty, "o1", p).status, R.INSUFFICIENT, "сбор не сработал")


@case("5.3: отзывы только в общей папке — Частично, в своей — Да")
def t_5_3_own_folder():
    p = pp()
    rv = [{"quote": "спасибо, после курса всё получилось", "kind": "review"}]
    hidden = {"highlights": {"folders": [
        {"id": "1", "title": "Обо мне", "reviews": rv}]}}
    r = S.c_5_3(hidden, "o1", p)
    eq(r.status, R.PARTIAL, "отзывы в «Обо мне»")
    if "«Обо мне»" not in r.observation:
        raise AssertionError(r.observation)
    own = {"highlights": {"folders": [
        {"id": "1", "title": "Отзывы 💬", "reviews": rv}]}}
    eq(S.c_5_3(own, "o1", p).status, R.PASSED, "своя папка «Отзывы»")


@case("Явная папка: суть пункта в общей папке — Частично (5.1, 5.2, 5.4, кейсы)")
def t_explicit_folders():
    p = pp()
    page = {"author_presentation": {"level": "substantive", "quote": "обо мне",
                                    "source_id": "1", "value": "мастер"},
            "process": {"level": "described", "quote": "обо мне",
                        "source_id": "1", "steps": ["запись", "встреча"]}}
    def sig(topics, warm=(), reviews=()):
        return {"page": page, "highlights": {"folders": [
            {"id": "1", "title": "мои", "topics": topics,
             "warmups": [{"type": t, "subtype": st} for t, st in warm],
             "reviews": list(reviews)}]}}
    # Темы не размечены — правило не применяется.
    old = sig([])
    del old["highlights"]["folders"][0]["topics"]
    eq(S.c_5_1(old, "o1", p).status, R.PASSED, "5.1 без тем папок")
    # Общая папка — Частично, с советом.
    r = S.c_5_1(sig(["other"]), "o1", p)
    eq(r.status, R.PARTIAL, "5.1 в общей папке")
    if "«Обо мне»" not in r.action:
        raise AssertionError(r.action)
    eq(S.c_5_1(sig(["about"]), "o1", p).status, R.PASSED, "5.1 есть «Обо мне»")
    eq(S.c_5_2(sig(["other"]), "o1", p).status, R.PARTIAL, "5.2 в общей папке")
    eq(S.c_5_2(sig(["product"]), "o1", p).status, R.PASSED, "5.2 в папке продукта")
    # 5.4: все этапы есть, но в одной общей папке.
    allw = [("niche", "problem_awareness"), ("expert", "competence"),
            ("expert", "personality"), ("product", "method"),
            ("objection", "objection")]
    r = S.c_5_4(sig(["other"], allw), "o1", p)
    eq(r.status, R.PARTIAL, "5.4 всё в общей папке")
    hid = [x["question"] for x in r.mandatory_checks if x["hidden"]]
    eq(len(hid), 4, "5.4: спрятаны все, кроме ниши")
    r = S.c_5_4(sig(["about", "personal", "product", "faq"], allw), "o1", p)
    eq(r.status, R.PASSED, "5.4 папка покрывает все темы")
    # Кейсы в общей папке.
    case = {"quote": "пришла с ломкими волосами, через месяц блеск",
            "kind": "client_result", "point_a": True, "actions": "уход",
            "outcome": "блеск", "outcome_concrete": True}
    got = S._cases_hidden(R.passed("6.2", "o1", evidence_refs=[
        R.EvidenceRef(source_id="H:1", quote="x")]), sig(["other"], reviews=[case]))
    eq(got.status, R.PARTIAL, "кейсы в общей папке")
    got = S._cases_hidden(R.passed("6.2", "o1", evidence_refs=[
        R.EvidenceRef(source_id="H:1", quote="x")]), sig(["cases"], reviews=[case]))
    eq(got.status, R.PASSED, "кейсы в папке «Кейсы»")


@case("10.1: бесплатному достаточно «что получишь», платному нужен результат")
def t_10_1_kind():
    p = pp()
    sig = {"offers": {"offers": [{"offer_id": "o1", "benefit": {
        "level": "generic", "value": "разбор аккаунта с отчётом",
        "quote": "сделаю разбор аккаунта с отчётом", "source_id": "AAA",
        "gap": "не сказано, что изменится"}}]}}
    eq(S.c_10_1(sig, "o1", p, kind="lead_magnet").status, R.PASSED,
       "бесплатный: названо, что получит")
    eq(S.c_10_1(sig, "o1", p, kind="paid_product").status, R.PARTIAL,
       "платный: нужен результат")


@case("7.3: публикации за последние 8 недель, старые не в счёт")
def t_posts_weekly():
    def mk(dates_reels, truncated=False):
        p = Passport()
        p.declare("C", "partial" if truncated else "fetched",
                  discovered=99 if truncated else len(dates_reels),
                  fetched=len(dates_reels), processed=len(dates_reels),
                  truncation_reason="объём запуска" if truncated else None,
                  truncation_kind="scope" if truncated else None)
        for i, (d, reel) in enumerate(dates_reels):
            p.add(ContentUnit(source_id=f"C:{i}", source_type="C",
                              published_at=d, fetched_at="2026-10-29T00:00:00Z",
                              is_reel=reel))
        return p
    weekly = [(f"2026-{m:02d}-{d:02d}T12:00:00Z", False)
              for m, d in ((9, 5), (9, 10), (9, 17), (9, 24), (10, 1), (10, 8),
                           (10, 15), (10, 22))]
    eq(S.c_7_3({}, "o1", mk(weekly)).status, R.PASSED,
       "раз в неделю, карусели тоже в счёт")
    # Как у @irinarosenn: публикаций много, но все старше окна.
    old = [(f"2026-07-{d:02d}T12:00:00Z", True) for d in range(1, 17)]
    r = S.c_7_3({}, "o1", mk(old))
    eq(r.status, R.FAILED, "только старые публикации")
    if "последняя — 16.07.2026" not in r.observation:
        raise AssertionError(r.observation)
    # Сбор урезан, 30 постов за две недели: окно сужается до двух недель.
    dense = [(f"2026-10-{d:02d}T12:00:00Z", False) for d in range(15, 29)]
    r = S.c_7_3({}, "o1", mk(dense, truncated=True))
    eq(r.status, R.PASSED, "окно по покрытому периоду")
    if not r.limitation:
        raise AssertionError("не оговорено сужение окна")
    # Как у @svetlana_makarova_style: постов больше, чем недель, — дробь
    # по неделям не превышает знаменатель и схема не падает.
    many = [(f"2026-10-{d:02d}T12:00:00Z", False) for d in range(2, 26, 2)]
    r = S.c_7_3({}, "o1", mk(many))
    m = r.measurements[0]
    eq((m.matched_count, m.evaluated_count), (4, 8), "недели с публикациями")
    eq(r.status, R.PARTIAL, "12 постов, но затишье 4 недели подряд")
    if "затишье" not in r.observation:
        raise AssertionError(r.observation)
    # Правило 09.11.2026: важно среднее, отдельные пропуски — нет.
    # Как у @polinapashko: 11 постов, 3 пустые недели не подряд — «Да».
    polina = [x for i, x in enumerate(weekly) if i not in (1, 3, 6)]
    polina += [(f"2026-10-{d:02d}T18:00:00Z", False) for d in (1, 15, 22, 23, 24, 25)]
    eq(S.c_7_3({}, "o1", mk(polina)).status, R.PASSED, "11 постов, пропуски врозь")
    # Реже раза в неделю, но в половине недель есть — «Частично».
    six = [x for i, x in enumerate(weekly) if i not in (2, 5)]
    r = S.c_7_3({}, "o1", mk(six))
    eq(r.status, R.PARTIAL, "6 постов за 8 недель")
    if "реже раза в неделю" not in r.observation:
        raise AssertionError(r.observation)
    # Меньше половины недель — «Нет».
    two = [weekly[0], weekly[7], weekly[7]]
    eq(S.c_7_3({}, "o1", mk(two)).status, R.FAILED, "2 недели из 8")

if __name__ == "__main__":
    sys.exit(main())


# ──────────────────────  блоки 4, 7, 8 и состав покупки  ──────────────────────

def content(items=None, questions=None, series=None, absent=False) -> dict:
    return {"items": items or [], "questions": questions or [],
            "series": series or [], "series_absent": absent}


@case("4.x: внешняя ссылка не получает автоматического подтверждения")
def t_block4():
    p = pp()
    links = [{"url": "https://a.ru", "purpose": "запись", "purpose_clear": True,
              "is_primary": True},
             {"url": "https://t.me/x", "purpose": "", "purpose_clear": False,
              "is_primary": False}]
    s = wrap(profile={"links": links, "primary_goal_stated": True})

    # Сценарий 4: 4.1, 4.2 и 4.4 учитывают границы доступа.
    for cid, fn in (("4.1", S.c_4_1), ("4.2", S.c_4_2), ("4.4", S.c_4_4)):
        r = fn(s, "o1", p)
        eq(r.status, R.INSUFFICIENT, f"{cid} при наличии ссылок")
        eq(r.score, None, f"{cid} балл")
        if "не подтверждает" not in r.limitation and "не делает" not in r.limitation:
            raise AssertionError(f"{cid}: причина не называет границу: "
                                 f"{r.limitation}")
        if "не вывод о вашей воронке" not in r.limitation:
            raise AssertionError(f"{cid}: граница подана как изъян блога")

    # 4.3 оценивается без перехода: часть назначений неясна → 1.
    eq(S.c_4_3(s, "o1", p).status, R.PARTIAL, "4.3 при неясном назначении")

    allclear = wrap(profile={"primary_goal_stated": True, "links": [
        {"url": "https://a.ru", "purpose": "запись", "purpose_clear": True,
         "is_primary": True},
        {"url": "https://t.me/x", "purpose": "канал", "purpose_clear": True,
         "is_primary": False}]})
    eq(S.c_4_3(allclear, "o1", p).status, R.PASSED, "4.3 всё различимо")

    # Неизвестная основная цель — оценивается только различимость.
    nogoal = wrap(profile={"primary_goal_stated": False, "links": [
        {"url": "https://a.ru", "purpose": "запись", "purpose_clear": True,
         "is_primary": False},
        {"url": "https://t.me/x", "purpose": "канал", "purpose_clear": True,
         "is_primary": False}]})
    r = S.c_4_3(nogoal, "o1", p)
    eq(r.status, R.PARTIAL, "4.3 без основной цели")
    if "приоритет не проверялся" not in r.observation:
        raise AssertionError(f"не сказано, что приоритет не проверялся: "
                             f"{r.observation}")

    one = wrap(profile={"links": [links[0]], "primary_goal_stated": True})
    eq(S.c_4_3(one, "o1", p).status, R.NOT_APPLICABLE, "4.3 при одной ссылке")


@case("7.1: два материала разных дат — 2, одной даты — 1, дубли не считаются")
def t_7_1():
    p = pp()

    def item(sid, rel=True, dup=""):
        return {"source_id": sid, "related_to_offer": rel,
                "functions": ["audience_task"], "duplicate_of": dup,
                "quote": "про задачу"}

    # В паспорте обе публикации одной даты → максимум недостижим.
    same = {"content": content([item("AAA"), item("BBB")])}
    r = S.c_7_1(same, "o1", p)
    eq(r.status, R.PARTIAL, "две связанных одной даты")
    if "одной даты" not in r.observation:
        raise AssertionError(f"не названа причина: {r.observation}")

    none = {"content": content([item("AAA", rel=False), item("BBB", rel=False)])}
    eq(S.c_7_1(none, "o1", p).status, R.FAILED, "связанных нет")

    # Дубль не создаёт второго самостоятельного материала.
    dup = {"content": content([item("AAA"), item("BBB", dup="AAA")])}
    rd = S.c_7_1(dup, "o1", p)
    eq(rd.measurements[0].evaluated_count, 1, "дубль исключён из знаменателя")


@case("7.1: два материала разных дат дают максимум")
def t_7_1_dates():
    p = Passport()
    p.declare("P", "fetched", discovered=1, fetched=1, processed=1)
    p.add(ContentUnit(source_id="P:profile", source_type="P",
                      aliases=["profile_bio"]))
    p.declare("C", "fetched", discovered=2, fetched=2, processed=2)
    p.add(ContentUnit(source_id="C:AAA", source_type="C", aliases=["AAA"],
                      published_at="2026-09-01T00:00:00Z"))
    p.add(ContentUnit(source_id="C:BBB", source_type="C", aliases=["BBB"],
                      published_at="2026-09-20T00:00:00Z"))
    for t in ("H", "M", "S", "R"):
        p.declare(t, "out_of_scope", truncation_reason="вне объёма")

    s = {"content": content([
        {"source_id": "AAA", "related_to_offer": True,
         "functions": ["audience_task"], "duplicate_of": "", "quote": "про задачу"},
        {"source_id": "BBB", "related_to_offer": True,
         "functions": ["demonstration"], "duplicate_of": "", "quote": "показываю"}])}
    r = S.c_7_1(s, "o1", p)
    eq(r.status, R.PASSED, "две даты")
    if "повторяемость" not in r.why:
        raise AssertionError(f"максимум подан как стратегия: {r.why}")
    names = [m.metric_name for m in r.measurements]
    if not any("Функция" in n for n in names):
        raise AssertionError(f"нет долей по функциям: {names}")


@case("7.2: вопросы берутся из комментариев, о цене — не штрафуют дважды")
def t_7_2():
    p = pp()

    def q(status, price=False, text="как проходит обучение"):
        return {"text": text, "origin_quote": "а как проходит?",
                "origin_source_id": "M:AAA:0",
                "about_price_or_composition": price,
                "answer_status": status, "answer_quote": "вот так",
                "answer_source_id": "AAA", "missing_parts": "сроки"}

    eq(S.c_7_2({"content": content(questions=[q("full")])}, "o1", p).status,
       R.PASSED, "все раскрыты")
    eq(S.c_7_2({"content": content(questions=[q("full"), q("partial")])},
               "o1", p).status, R.PARTIAL, "часть раскрыта")
    eq(S.c_7_2({"content": content(questions=[q("none")])}, "o1", p).status,
       R.FAILED, "ни один не раскрыт")

    # Вопросы только о цене — критерий неприменим, повторного штрафа нет.
    only_price = S.c_7_2({"content": content(
        questions=[q("none", price=True)])}, "o1", p)
    eq(only_price.status, R.NOT_APPLICABLE, "только вопросы о цене")
    if "блоке 10" not in only_price.applicability_reason:
        raise AssertionError("не сказано, где учтены вопросы о цене")


@case("10.2: перечень состава формируется по типу продукта до оценки")
def t_10_2():
    p = pp()

    def comp(req, found, any_desc=True, missing="программа"):
        return {"required_elements": [{"element": e, "reason": "нужно для курса"}
                                      for e in req],
                "found_elements": [{"element": e, "quote": "в описании",
                                    "source_id": "AAA"} for e in found],
                "any_description": any_desc, "missing_essential": missing}

    full = wrap(page={"offers": [offer_sig(
        composition=comp(["программа", "длительность"],
                         ["программа", "длительность"]))]})
    r = S.c_10_2(full, "o1", p)
    eq(r.status, R.PASSED, "состав раскрыт")
    eq(r.mandatory_checks[0]["check"], "composition_requirement",
       "требование обосновано")

    part = wrap(page={"offers": [offer_sig(
        composition=comp(["программа", "длительность"], ["программа"]))]})
    rp = S.c_10_2(part, "o1", p)
    eq(rp.status, R.PARTIAL, "состав раскрыт частично")
    if "программа" not in rp.why and "длительность" not in rp.why:
        raise AssertionError(f"не названо отсутствующее: {rp.why}")

    none = wrap(page={"offers": [offer_sig(
        composition=comp(["программа"], [], any_desc=False))]})
    eq(S.c_10_2(none, "o1", p).status, R.FAILED, "состава нет")

    # Перечень не сформирован — оценивать нечему.
    empty = wrap(page={"offers": [offer_sig(
        composition=comp([], [], any_desc=False))]})
    eq(S.c_10_2(empty, "o1", p).status, R.INSUFFICIENT, "перечня нет")


@case("1.3 и 2.x: спорный случай не штрафуется, 2.2 зависит от 2.1")
def t_clarity_positioning():
    p = pp()

    def clarity(**kw):
        base = {"essence_clear": True, "blocking_term": sig(False),
                "blocking_term_name": "", "gap": "",
                "audience_level_known": False, "disputable": False}
        base.update(kw)
        return base

    # Спорный случай — недостаточно данных, а не ноль.
    disp = wrap(page={"clarity": clarity(disputable=True)})
    eq(S.c_1_3(disp, "o1", p).status, R.INSUFFICIENT, "спорный случай")

    blocked = wrap(page={"clarity": clarity(
        blocking_term=sig(True, "рендер-пайплайн", "AAA"),
        blocking_term_name="рендер-пайплайн", gap="непонятен объём работ")})
    rb = S.c_1_3(blocked, "o1", p)
    eq(rb.status, R.PARTIAL, "мешающий термин")
    eq(rb.why, "непонятен объём работ", "пробел перенесён")

    clear = wrap(page={"clarity": clarity()})
    rc = S.c_1_3(clear, "o1", p)
    eq(rc.status, R.PASSED, "суть понятна")
    if "уровень подготовки аудитории не установлен" not in rc.observation.lower():
        raise AssertionError(f"нет оговорки про уровень аудитории: "
                             f"{rc.observation}")

    eq(S.c_1_3(wrap(page={"clarity": clarity(essence_clear=False)}),
               "o1", p).status, R.FAILED, "суть неясна")

    # 2.2 неприменим без конкретных особенностей — пробел учтён в 2.1.
    gen = wrap(page={"features": [
        {"value": "индивидуальный подход", "specificity": "generic",
         "quote": "индивидуальный подход", "source_id": "AAA"}]})
    eq(S.c_2_1(gen, "o1", p).status, R.PARTIAL, "общие эпитеты")
    r22 = S.c_2_2(gen, "o1", p)
    eq(r22.status, R.NOT_APPLICABLE, "2.2 без конкретных особенностей")
    if "учтён в 2.1" not in r22.applicability_reason:
        raise AssertionError("не сказано, где учтён пробел")

    con = wrap(page={
        "features": [{"value": "метод A", "specificity": "concrete",
                      "quote": "работаю методом A", "source_id": "AAA"}],
        "feature_benefit_pairs": [{"feature": "метод A", "benefit": "быстрее",
                                   "link_explained": True,
                                   "quote": "метод A даёт результат за неделю",
                                   "source_id": "AAA"}]})
    eq(S.c_2_1(con, "o1", p).status, R.PASSED, "конкретная особенность")
    eq(S.c_2_2(con, "o1", p).status, R.PASSED, "польза объяснена")

    # Неизвестно, есть ли особенности — недостаточно данных для обоих.
    unk = wrap(page={"features_unknown": True})
    eq(S.c_2_1(unk, "o1", p).status, R.INSUFFICIENT, "2.1 неизвестно")
    eq(S.c_2_2(unk, "o1", p).status, R.INSUFFICIENT, "2.2 неизвестно")


@case("5.x: роль без раскрытия — 1, товар с очевидным использованием неприменим")
def t_block5():
    p = pp()
    sub = wrap(page={"author_presentation": {
        "level": "substantive", "value": "дизайнер, 8 лет в моушне",
        "quote": "я дизайнер", "source_id": "H:1"}})
    eq(S.c_5_1(sub, "o1", p).status, R.PASSED, "содержательное представление")

    role = wrap(page={"author_presentation": {
        "level": "role_only", "value": "эксперт", "quote": "я эксперт",
        "source_id": "AAA"}})
    eq(S.c_5_1(role, "o1", p).status, R.PARTIAL, "только роль")
    eq(S.c_5_1(wrap(), "o1", p).status, R.FAILED, "только имя")

    desc = wrap(page={"process": {
        "level": "described", "steps": ["заявка", "созвон", "работа"],
        "missing_transition": "", "quote": "как работаем", "source_id": "H:1"}})
    eq(S.c_5_2(desc, "o1", p).status, R.PASSED, "этапы описаны")

    part = wrap(page={"process": {
        "level": "partial", "steps": ["заявка"],
        "missing_transition": "что после оплаты",
        "quote": "оставьте заявку", "source_id": "AAA"}})
    rp = S.c_5_2(part, "o1", p)
    eq(rp.status, R.PARTIAL, "часть этапов")
    if "что после оплаты" not in rp.why:
        raise AssertionError(f"не назван пропуск: {rp.why}")
