#!/usr/bin/env python3
"""
Результат проверки — статусы, арифметика ТЗ 7, объект ТЗ 9 и его валидация.

Это ядро: критерии складываются в результат только через него. Три вещи,
которые модуль обязан не позволить сделать.

**1. Выдать балл вместо признания незнания.** Статусов пять, и два из них
не имеют балла: `insufficient_data` (не смогли проверить) и `not_applicable`
(проверять нечего). Ноль означает «проверили, не выполнено» — и только это.
Поэтому `score` нельзя передать руками, он выводится из статуса; а статусы
без балла требуют причины: `limitation` или `applicability_reason`.

**2. Смешать три показателя.** ТЗ 7 требует показывать рядом балл, долю
полного выполнения и покрытие. Они отвечают на разные вопросы — «насколько
хорошо», «насколько полностью» и «насколько много мы вообще увидели» —
и один вместо трёх создаёт ложную картину. `Totals` считает все три и при
нулевом знаменателе даёт None с подписью «Не рассчитано», а не 0% и не 100%.

**3. Сказать больше, чем проверено.** `safe_diagnosis()` запрещает
«Все требования выполнены» при U > 0 и «Все проверенные требования выполнены
полностью» при N1 > 0. Это не стилистика: при недоступной половине источников
фраза «всё выполнено» — ложное утверждение о блоге.

Проверка идёт **по каждому предложению отдельно** (ТЗ 9: у критерия есть
offer_id; ТЗ 7: «Для каждого предложения считать»). Приёмочный сценарий 5:
контент одного продукта не закрывает требования другого. Поэтому единица
результата — `OfferResult` с полными 25 критериями, а `Run` держит их список.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from . import checklist
from .checklist import BY_ID, CHECKLIST_VERSION, NO_PARTIAL, EXPECTED_COUNT
from .passport import Passport

# ──────────────────────────────────  статусы  ─────────────────────────────────

PASSED = "passed"
PARTIAL = "partial"
FAILED = "failed"
INSUFFICIENT = "insufficient_data"
NOT_APPLICABLE = "not_applicable"

STATUSES = (PASSED, PARTIAL, FAILED, INSUFFICIENT, NOT_APPLICABLE)

#: ТЗ 9: «Score: 2 для passed, 1 для partial, 0 для failed, null для остальных».
SCORE_OF: dict[str, int | None] = {
    PASSED: 2, PARTIAL: 1, FAILED: 0, INSUFFICIENT: None, NOT_APPLICABLE: None,
}

STATUS_RU = {
    PASSED: "выполнено",
    PARTIAL: "частично выполнено",
    FAILED: "не выполнено",
    INSUFFICIENT: "недостаточно данных",
    NOT_APPLICABLE: "неприменимо",
}

MAX_SCORE = 2


# ────────────────────────────────  доказательства  ────────────────────────────

@dataclass
class EvidenceRef:
    """Ссылка на источник. ТЗ 9: source_id и при необходимости цитата,
    номер кадра или интервал таймкодов."""
    source_id: str
    quote: str = ""
    frame: int | None = None
    timecode: tuple[float, float] | None = None

    def as_dict(self) -> dict:
        d: dict[str, Any] = {"source_id": self.source_id}
        if self.quote:
            d["quote"] = self.quote
        if self.frame is not None:
            d["frame"] = self.frame
        if self.timecode is not None:
            d["timecode"] = list(self.timecode)
        return d


@dataclass
class Measurement:
    """Объект «Измерение» ТЗ 9 — доля с раскрытым числителем и знаменателем.

    ТЗ 6: «Показывать отдельно числитель, знаменатель, процент соответствующих
    кейсов и недоступные кейсы». Процент без этих чисел нечитаем: «50%» при
    двух кейсах и при двухсот — разные утверждения.
    """
    criterion_id: str
    metric_name: str
    matched_count: int
    evaluated_count: int
    unknown_count: int = 0
    item_labels: list[str] = field(default_factory=list)
    sample_scope: str = ""

    @property
    def ratio_percent(self) -> float | None:
        if not self.evaluated_count:
            return None
        return round(100 * self.matched_count / self.evaluated_count, 1)

    def caption(self) -> str:
        if not self.evaluated_count:
            return f"{self.metric_name}: не рассчитано, проверять нечего"
        out = (f"{self.metric_name}: {self.matched_count} из "
               f"{self.evaluated_count} — {fmt_pct(self.ratio_percent)}")
        if self.unknown_count:
            out += f"; недоступно {self.unknown_count}"
        return out

    def as_dict(self) -> dict:
        return {
            "criterion_id": self.criterion_id,
            "metric_name": self.metric_name,
            "matched_count": self.matched_count,
            "evaluated_count": self.evaluated_count,
            "unknown_count": self.unknown_count,
            "ratio_percent": self.ratio_percent,
            "item_labels": self.item_labels,
            "sample_scope": self.sample_scope,
        }


# ─────────────────────────────  результат критерия  ───────────────────────────

@dataclass
class CriterionResult:
    """Один критерий по одному предложению. Поля — объект «Критерий» ТЗ 9.

    Создаётся только фабриками ниже: они не дают выставить балл в обход
    статуса и требуют причину там, где ТЗ её требует.
    """
    criterion_id: str
    offer_id: str
    status: str
    applicability_reason: str = ""
    limitation: str = ""
    observation: str = ""
    why: str = ""
    action: str = ""
    evidence_refs: list[EvidenceRef] = field(default_factory=list)
    searched_source_ids: list[str] = field(default_factory=list)
    mandatory_checks: list[dict] = field(default_factory=list)
    measurements: list[Measurement] = field(default_factory=list)
    recommendation_id: str | None = None
    evaluation_method: str = ""
    #: Состояние разработки **этого результата**, а не записи в реестре.
    #: Раз результат построен, код проверки существовал и выполнился —
    #: поэтому по умолчанию `implemented`. Значение `not_implemented`
    #: ставит только одноимённая фабрика. Реестр хранит отдельное,
    #: декларируемое состояние: он нужен для планирования и может отставать,
    #: и его отставание не должно блокировать готовый отчёт.
    implementation_status: str = "implemented"
    rule_version: str = CHECKLIST_VERSION

    def __post_init__(self) -> None:
        if self.criterion_id not in BY_ID:
            raise ValueError(f"неизвестный критерий: {self.criterion_id!r}")
        if self.status not in STATUSES:
            raise ValueError(f"{self.criterion_id}: недопустимый статус "
                             f"{self.status!r}")
        if self.status == PARTIAL and self.criterion_id in NO_PARTIAL:
            raise ValueError(f"{self.criterion_id}: ТЗ 4 запрещает промежуточный "
                             f"балл для этого критерия — только 0 или 2")
        if self.status == NOT_APPLICABLE and not self.applicability_reason:
            raise ValueError(f"{self.criterion_id}: неприменимость требует "
                             f"подтверждённой причины (ТЗ 4)")
        if self.status == INSUFFICIENT and not self.limitation:
            raise ValueError(f"{self.criterion_id}: недостаток данных требует "
                             f"указания ограничения (ТЗ 4)")
        spec = BY_ID[self.criterion_id]
        self.evaluation_method = self.evaluation_method or spec.evaluation_method

    # ─────────────────────────────  производные  ─────────────────────────────

    @property
    def score(self) -> int | None:
        """Выводится из статуса. Отдельного поля нет — рассинхрон невозможен."""
        return SCORE_OF[self.status]

    @property
    def spec(self) -> checklist.Criterion:
        return BY_ID[self.criterion_id]

    @property
    def block(self) -> int:
        return self.spec.block

    @property
    def title(self) -> str:
        return self.spec.title

    @property
    def counts_toward_score(self) -> bool:
        return self.status in (PASSED, PARTIAL, FAILED)

    @property
    def required_sources(self) -> tuple[str, ...]:
        return self.spec.required_sources

    @property
    def reason(self) -> str:
        """Причина отсутствия балла — для отчёта."""
        if self.status == NOT_APPLICABLE:
            return self.applicability_reason
        if self.status == INSUFFICIENT:
            return self.limitation
        return ""

    def as_dict(self) -> dict:
        return {
            "criterion_id": self.criterion_id,
            "offer_id": self.offer_id,
            "block": self.block,
            "title": self.title,
            "status": self.status,
            "score": self.score,
            "applicability_reason": self.applicability_reason or None,
            "limitation": self.limitation or None,
            "observation": self.observation,
            "why": self.why,
            "action": self.action,
            "evidence_refs": [e.as_dict() for e in self.evidence_refs],
            "searched_source_ids": self.searched_source_ids,
            "mandatory_checks": self.mandatory_checks,
            "measurements": [m.as_dict() for m in self.measurements],
            "recommendation_id": self.recommendation_id,
            "required_sources": list(self.required_sources),
            "extraction_fields": list(self.spec.extraction_fields),
            "evaluation_method": self.evaluation_method,
            "rule_version": self.rule_version,
            "implementation_status": self.implementation_status,
        }


# ───────────────────────────────────  фабрики  ────────────────────────────────

def _mk(cid: str, offer_id: str, status: str, **kw) -> CriterionResult:
    return CriterionResult(cid, offer_id, status, **kw)


def passed(cid: str, offer_id: str, **kw) -> CriterionResult:
    return _mk(cid, offer_id, PASSED, **kw)


def partial(cid: str, offer_id: str, **kw) -> CriterionResult:
    return _mk(cid, offer_id, PARTIAL, **kw)


def failed(cid: str, offer_id: str, **kw) -> CriterionResult:
    return _mk(cid, offer_id, FAILED, **kw)


def insufficient(cid: str, offer_id: str, limitation: str, **kw) -> CriterionResult:
    return _mk(cid, offer_id, INSUFFICIENT, limitation=limitation, **kw)


def not_applicable(cid: str, offer_id: str, reason: str, **kw) -> CriterionResult:
    return _mk(cid, offer_id, NOT_APPLICABLE, applicability_reason=reason, **kw)


def by_level(cid: str, offer_id: str, level: int, **kw) -> CriterionResult:
    """Результат по уровню рубрики 0/1/2. Для критериев без промежуточного
    балла уровень 1 — ошибка вызывающего кода, а не повод округлить."""
    return _mk(cid, offer_id, {0: FAILED, 1: PARTIAL, 2: PASSED}[level], **kw)


def not_implemented(cid: str, offer_id: str) -> CriterionResult:
    """Критерий, который сервис ещё не умеет считать.

    Статус — недостаточно данных, причина называет нашу недоделку прямо.
    Иначе пользователь прочитает отсутствие реализации как изъян блога,
    а покрытие проверки покажет завышенную цифру.
    """
    return insufficient(cid, offer_id,
                        "Пункт не вошёл в этот разбор.",
                        implementation_status="not_implemented")


# ──────────────────────────────  арифметика ТЗ 7  ─────────────────────────────

def fmt_pct(v: float | None) -> str:
    """Процент для отчёта. ТЗ 7: один знак, «ненужное ,0» убирается,
    нулевой знаменатель — «Не рассчитано», а не 0% и не 100%."""
    if v is None:
        return "Не рассчитано"
    s = f"{v:.1f}".rstrip("0").rstrip(".")
    return f"{s.replace('.', ',')}%"


def plural(n: int, one: str, few: str, many: str) -> str:
    """Склонение числительного. Отчёт читает человек, «3 пунктов» в нём
    выглядит как недоделка и подрывает доверие к остальным числам."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _items(n: int) -> str:
    return f"{n} {plural(n, 'пункт', 'пункта', 'пунктов')}"


@dataclass(frozen=True)
class Totals:
    """Объект «Итог» ТЗ 7 и ТЗ 9. Все три показателя считаются вместе."""
    full_count: int          # N2
    partial_count: int       # N1
    failed_count: int        # N0
    unknown_count: int       # U
    not_applicable_count: int  # A

    # ─────────────────────────────  знаменатели  ─────────────────────────────

    @property
    def evaluated_count(self) -> int:
        """N — число оценённых критериев."""
        return self.full_count + self.partial_count + self.failed_count

    @property
    def total_count(self) -> int:
        return self.evaluated_count + self.unknown_count + self.not_applicable_count

    @property
    def earned_points(self) -> int:
        return 2 * self.full_count + self.partial_count

    @property
    def available_points(self) -> int:
        """Только по оценённым. Неприменимое исключается из знаменателя (ТЗ 7)."""
        return MAX_SCORE * self.evaluated_count

    # ──────────────────────────────  показатели  ─────────────────────────────

    @property
    def score_percent(self) -> float | None:
        """Главный показатель: 100 × (2×N2 + N1) / (2×N)."""
        if not self.available_points:
            return None
        return round(100 * self.earned_points / self.available_points, 1)

    @property
    def fully_met_percent(self) -> float | None:
        """Доля полностью выполненных проверенных требований: 100 × N2 / N."""
        if not self.evaluated_count:
            return None
        return round(100 * self.full_count / self.evaluated_count, 1)

    @property
    def coverage_percent(self) -> float | None:
        """Покрытие проверки: 100 × N / (N + U)."""
        denom = self.evaluated_count + self.unknown_count
        if not denom:
            return None
        return round(100 * self.evaluated_count / denom, 1)

    # ───────────────────────────────  подписи  ───────────────────────────────

    def captions(self) -> dict[str, str]:
        """Подписи из таблицы ТЗ 7. Показатель без подписи читается неверно."""
        if self.score_percent is None:
            score = "Итоговый балл не рассчитан: ни один пункт не оценён"
        else:
            score = (f"Набрано {fmt_pct(self.score_percent)} доступных баллов: "
                     f"{self.earned_points} из {self.available_points}")
        if self.fully_met_percent is None:
            full = "Доля полного выполнения не рассчитана"
        else:
            full = (f"Полностью выполнено {fmt_pct(self.fully_met_percent)} "
                    f"требований: {self.full_count} из {self.evaluated_count}")
        if self.coverage_percent is None:
            cov = "Покрытие не рассчитано"
        else:
            need = self.evaluated_count + self.unknown_count
            cov = (f"Проверено {self.evaluated_count} из {need} "
                   f"{plural(need, 'пункта', 'пунктов', 'пунктов')}, "
                   f"требующих проверки: {fmt_pct(self.coverage_percent)}")
        return {"score": score, "fully_met": full, "coverage": cov}

    def as_dict(self) -> dict:
        return {
            "full_count": self.full_count,
            "partial_count": self.partial_count,
            "failed_count": self.failed_count,
            "unknown_count": self.unknown_count,
            "not_applicable_count": self.not_applicable_count,
            "evaluated_count": self.evaluated_count,
            "earned_points": self.earned_points,
            "available_points": self.available_points,
            "score_percent": self.score_percent,
            "fully_met_percent": self.fully_met_percent,
            "coverage_percent": self.coverage_percent,
            "captions": self.captions(),
        }

    @staticmethod
    def of(results: Iterable[CriterionResult]) -> "Totals":
        n = dict.fromkeys(STATUSES, 0)
        for r in results:
            n[r.status] += 1
        return Totals(full_count=n[PASSED], partial_count=n[PARTIAL],
                      failed_count=n[FAILED], unknown_count=n[INSUFFICIENT],
                      not_applicable_count=n[NOT_APPLICABLE])


def safe_diagnosis(t: Totals) -> str:
    """Формулировка итога, которую данные выдерживают.

    ТЗ 7 запрещает две фразы: «Все требования выполнены» при U > 0 и «Все
    проверенные требования выполнены полностью» при N1 > 0. Запрет здесь
    выражен тем, что такие фразы просто не могут быть построены.
    """
    if not t.evaluated_count:
        return ("Ни один пункт не удалось проверить по доступным материалам. "
                "Оценка не рассчитана.")
    if t.full_count == t.evaluated_count:
        if t.unknown_count:
            return (f"Все проверенные требования выполнены полностью "
                    f"({t.full_count} из {t.evaluated_count}), но "
                    f"{_items(t.unknown_count)} проверить не удалось — "
                    f"о них вывода нет.")
        return (f"Все применимые требования выполнены полностью: "
                f"{t.full_count} из {t.evaluated_count}.")
    parts = [f"полностью выполнено {t.full_count} из {t.evaluated_count}"]
    if t.partial_count:
        parts.append(f"частично — {t.partial_count}")
    if t.failed_count:
        parts.append(f"не выполнено — {t.failed_count}")
    out = "По проверенным пунктам: " + ", ".join(parts) + "."
    if t.unknown_count:
        out += (f" Ещё {_items(t.unknown_count)} проверить не удалось, "
                f"вывода о них нет.")
    if t.not_applicable_count:
        out += f" Неприменимо к этому предложению: {t.not_applicable_count}."
    return out


# ────────────────────────  результат по предложению  ─────────────────────────

@dataclass
class OfferResult:
    """Полный набор 25 критериев по одному предложению."""
    offer_id: str
    name: str
    results: list[CriterionResult] = field(default_factory=list)
    niche: str = ""
    audience: str = ""
    benefit: str = ""
    target_action: str = ""
    inference_notes: str = ""
    #: lead_magnet / paid_product / unknown — от этого зависит, какую пользу
    #: требовать (10.1): от бесплатного — что человек получит, от платного —
    #: что изменится после покупки.
    kind: str = ""

    def add(self, r: CriterionResult) -> CriterionResult:
        if r.offer_id != self.offer_id:
            raise ValueError(f"{r.criterion_id}: offer_id {r.offer_id!r} "
                             f"не совпадает с {self.offer_id!r}")
        if any(x.criterion_id == r.criterion_id for x in self.results):
            raise ValueError(f"{r.criterion_id}: критерий уже оценён "
                             f"для предложения {self.offer_id!r}")
        self.results.append(r)
        return r

    def fill_missing(self) -> list[str]:
        """Достраивает ненаписанные критерии честным «не реализовано».

        Без этого шага в результате окажется меньше 25 пунктов, покрытие
        посчитается по неполному знаменателю и выйдет завышенным.
        """
        have = {r.criterion_id for r in self.results}
        added = []
        for c in checklist.CRITERIA:
            if c.id not in have:
                self.results.append(not_implemented(c.id, self.offer_id))
                added.append(c.id)
        return added

    @property
    def totals(self) -> Totals:
        return Totals.of(self.results)

    def block_totals(self) -> dict[int, Totals]:
        """ТЗ 7: оценки блоков считаются так же, но общий процент —
        по всем критериям, а не средним процентов блоков."""
        out: dict[int, Totals] = {}
        for b in checklist.blocks_present():
            rs = [r for r in self.results if r.block == b]
            if rs:
                out[b] = Totals.of(rs)
        return out

    def sorted_results(self) -> list[CriterionResult]:
        return sorted(self.results,
                      key=lambda r: [int(x) for x in r.criterion_id.split(".")])

    def as_dict(self) -> dict:
        t = self.totals
        return {
            "offer_id": self.offer_id,
            "name": self.name,
            "niche": self.niche or None,
            "audience": self.audience or None,
            "benefit": self.benefit or None,
            "target_action": self.target_action or None,
            "inference_notes": self.inference_notes or None,
            "criteria": [r.as_dict() for r in self.sorted_results()],
            "totals": {**t.as_dict(), "diagnosis": safe_diagnosis(t)},
            "block_totals": {str(b): bt.as_dict()
                             for b, bt in self.block_totals().items()},
        }


# ───────────────────────────────  объект запуска  ─────────────────────────────

@dataclass
class Run:
    """Объект «Запуск» ТЗ 9 — один на прогон, с отдельными результатами
    по предложениям."""
    run_id: str
    profile_id: str
    profile_url: str
    snapshot_id: str
    collected_at: str
    passport: Passport
    offers: list[OfferResult] = field(default_factory=list)
    #: Разделы без баллов: измерения, которые объясняют оценку, но в шкалу
    #: не входят. Намеренно вне `offers`, чтобы ни одна сумма ТЗ 7 от них
    #: не зависела и приёмочный сценарий 1 остался выполнимым.
    diagnostics: dict[str, Any] = field(default_factory=dict)
    scope: str = ""
    prompt_version: str = ""
    model_version: str = ""
    checklist_version: str = CHECKLIST_VERSION

    def add_offer(self, o: OfferResult) -> OfferResult:
        if any(x.offer_id == o.offer_id for x in self.offers):
            raise ValueError(f"offer_id не уникален: {o.offer_id!r}")
        self.offers.append(o)
        return o

    def as_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "profile_id": self.profile_id,
            "profile_url": self.profile_url,
            "snapshot_id": self.snapshot_id,
            "collected_at": self.collected_at,
            "checklist_version": self.checklist_version,
            "prompt_version": self.prompt_version or None,
            "model_version": self.model_version or None,
            "scope": self.scope,
            "passport": self.passport.as_dict(),
            "offers": [o.as_dict() for o in self.offers],
            "diagnostics": self.diagnostics,
        }


# ────────────────────────────  сборка запуска  ───────────────────────────────

#: Предложение-заглушка, когда коммерческого предложения в материалах нет.
#: Проверка всё равно должна состояться: часть критериев (блоки 1–3, 5, 6)
#: к блогу применима и без обозначенного продукта, а продуктовые уходят
#: в «неприменимо» через `context.applicability`.
NO_OFFER_ID = "offer_none"


def start_run(ctx: dict, page: dict, passport: Passport, *,
              run_id: str, scope: str = "", model_version: str = "",
              prompt_version: str = "") -> Run:
    """Объект запуска с пустыми наборами критериев по каждому предложению.

    Критерии заполняет слой скоринга; незаполненные достраиваются честным
    «не реализовано» через `OfferResult.fill_missing()`.
    """
    username = ctx.get("username", "")
    run = Run(
        run_id=run_id,
        profile_id=username,
        profile_url=f"https://www.instagram.com/{username}/",
        snapshot_id=ctx.get("collected_at") or run_id,
        collected_at=ctx.get("collected_at") or "",
        passport=passport,
        scope=scope,
        model_version=model_version,
        prompt_version=prompt_version,
    )

    def _v(d: Any) -> str:
        return (d or {}).get("value") or ""

    offers = page.get("offers") or []
    if not offers:
        run.add_offer(OfferResult(
            offer_id=NO_OFFER_ID,
            name="Продукт не найден",
            niche=_v(page.get("niche")),
            audience=_v(page.get("audience")),
            inference_notes="В доступных материалах продукт не найден. "
                            "Проверки продукта не выполнены.",
        ))
        return run

    for o in offers:
        run.add_offer(OfferResult(
            offer_id=o.get("offer_id") or f"offer_{len(run.offers) + 1}",
            name=o.get("name") or "без названия",
            niche=_v(page.get("niche")),
            audience=_v(page.get("audience")),
            benefit=_v(o.get("benefit")),
            target_action=_v(o.get("target_action")),
            kind=o.get("kind") or "",
        ))
    return run


# ─────────────────────────────  валидация ТЗ 9  ──────────────────────────────

class InvalidResult(ValueError):
    """Результат не прошёл проверку схемы и не может быть показан."""


def validate(run: Run) -> list[str]:
    """Нарушения объекта результата. Пустой список — можно показывать.

    ТЗ 9: «незнакомые ID критериев, ссылки на отсутствующие источники,
    невалидные суммы и значения отклоняются до показа пользователю».
    Отсюда же приёмочные сценарии 1 (ровно 25 уникальных критериев, нет
    блока 9) и 2 (нет ложного отчёта при недоступном аккаунте).
    """
    problems: list[str] = []
    problems += [f"реестр: {p}" for p in checklist.self_check()]

    if not run.offers:
        problems.append("в запуске нет ни одного результата по предложению")

    for key in ("run_id", "profile_id", "profile_url", "snapshot_id",
                "collected_at"):
        if not getattr(run, key):
            problems.append(f"запуск: поле {key} пусто (ТЗ 9)")

    # Приёмочный сценарий 2: пустой паспорт при нулевом балле означает, что
    # аккаунт не собран — показывать 0% в этом случае нельзя.
    if not run.passport.units:
        problems.append("паспорт данных пуст: ни одной единицы контента — "
                        "отчёт по такому запуску был бы ложным (сценарий 2)")

    for name, d in (run.diagnostics or {}).items():
        if not isinstance(d, dict):
            problems.append(f"диагностика {name!r}: ожидается объект")
            continue
        for forbidden in ("score", "score_percent", "status", "earned_points"):
            if forbidden in d:
                problems.append(f"диагностика {name!r} содержит поле "
                                f"{forbidden!r}: раздел без баллов не вправе "
                                f"выглядеть оценкой")

    seen_offers: set[str] = set()
    for o in run.offers:
        tag = f"предложение {o.offer_id!r}"
        if o.offer_id in seen_offers:
            problems.append(f"{tag}: offer_id повторяется")
        seen_offers.add(o.offer_id)
        if not o.offer_id:
            problems.append("предложение без offer_id")

        ids = [r.criterion_id for r in o.results]
        if len(ids) != EXPECTED_COUNT:
            problems.append(f"{tag}: критериев {len(ids)}, "
                            f"должно быть ровно {EXPECTED_COUNT} (сценарий 1)")
        if len(set(ids)) != len(ids):
            dupes = sorted({i for i in ids if ids.count(i) > 1})
            problems.append(f"{tag}: повторяющиеся критерии {dupes}")
        unknown = sorted(set(ids) - set(BY_ID))
        if unknown:
            problems.append(f"{tag}: неизвестные критерии {unknown} "
                            f"(сценарий 1)")
        missing = sorted(set(BY_ID) - set(ids),
                         key=lambda x: [int(i) for i in x.split(".")])
        if missing:
            problems.append(f"{tag}: не заполнены критерии {missing}")
        if any(r.block == 9 for r in o.results):
            problems.append(f"{tag}: блок 9 исключён из ТЗ 1.1 (сценарий 1)")

        t = o.totals
        if t.total_count != EXPECTED_COUNT:
            problems.append(f"{tag}: сумма категорий {t.total_count}, "
                            f"должна быть {EXPECTED_COUNT} (ТЗ 7)")
        for name in ("score_percent", "fully_met_percent", "coverage_percent"):
            v = getattr(t, name)
            if v is not None and not 0 <= v <= 100:
                problems.append(f"{tag}: {name} = {v} вне диапазона 0–100")
        if t.earned_points > t.available_points:
            problems.append(f"{tag}: набрано {t.earned_points} баллов "
                            f"при доступных {t.available_points}")

        for r in o.results:
            problems += [f"{tag}, {p}" for p in _check_criterion(r, run.passport)]

    return problems


def _check_criterion(r: CriterionResult, p: Passport) -> list[str]:
    out: list[str] = []
    tag = f"критерий {r.criterion_id}"

    if SCORE_OF[r.status] != r.score:
        out.append(f"{tag}: балл {r.score} не соответствует статусу {r.status}")
    if r.status == PARTIAL and r.criterion_id in NO_PARTIAL:
        out.append(f"{tag}: промежуточный балл запрещён (ТЗ 4)")
    if r.status == NOT_APPLICABLE and not r.applicability_reason:
        out.append(f"{tag}: неприменимость без причины")
    if r.status == INSUFFICIENT and not r.limitation:
        out.append(f"{tag}: недостаток данных без ограничения")
    if r.status in (PASSED, PARTIAL, FAILED) and r.applicability_reason:
        out.append(f"{tag}: балл выставлен вместе с причиной неприменимости")

    # ТЗ 4: положительный вывод опирается на материал — значит, на ссылку.
    if r.status in (PASSED, PARTIAL) and not r.evidence_refs:
        out.append(f"{tag}: балл {r.score} без ссылок на доказательства (ТЗ 4)")

    refs = [e.source_id for e in r.evidence_refs]
    bad = p.unknown_refs(refs)
    if bad:
        out.append(f"{tag}: ссылки на отсутствующие источники {bad} (ТЗ 9)")
    bad_searched = p.unknown_refs(r.searched_source_ids)
    if bad_searched:
        out.append(f"{tag}: searched_source_ids ссылается на отсутствующие "
                   f"источники {bad_searched}")

    # ТЗ 4: отрицательный вывод требует проверенного объёма. Ноль за отсутствие
    # при недоступном источнике — ровно то, что запрещает сценарий 3.
    if r.status == FAILED:
        ok, why = p.may_assert_absence(r.required_sources)
        if not ok:
            out.append(f"{tag}: ноль выставлен, хотя {why} (сценарий 3)")

    if r.implementation_status not in checklist.IMPLEMENTATION_STATES:
        out.append(f"{tag}: недопустимое состояние разработки "
                   f"{r.implementation_status!r}")
    if r.implementation_status == "not_implemented" and r.counts_toward_score:
        out.append(f"{tag}: нереализованная проверка не может давать балл")

    for m in r.measurements:
        if m.criterion_id != r.criterion_id:
            out.append(f"{tag}: измерение относится к {m.criterion_id}")
        if m.matched_count > m.evaluated_count:
            out.append(f"{tag}: в измерении «{m.metric_name}» числитель "
                       f"{m.matched_count} больше знаменателя "
                       f"{m.evaluated_count}")
        if m.matched_count < 0 or m.evaluated_count < 0 or m.unknown_count < 0:
            out.append(f"{tag}: отрицательные числа в измерении "
                       f"«{m.metric_name}»")
    return out


def implementation_drift(run: Run) -> list[str]:
    """Где реестр расходится с тем, что код действительно посчитал.

    Намеренно **не** входит в `validate`: реестр — наша бухгалтерия состояния
    разработки, и забытая отметка в нём не повод не показать пользователю
    готовый отчёт. Вызывается командой разработчика, чтобы КРИТЕРИИ.md и план
    не расходились с кодом.
    """
    out: list[str] = []
    for o in run.offers:
        for r in o.results:
            declared = r.spec.implementation_status
            actual = r.implementation_status
            if declared == actual:
                continue
            if declared == "not_implemented" and actual == "implemented":
                out.append(f"{r.criterion_id}: код посчитал критерий, "
                           f"а реестр считает его нереализованным")
            elif declared in ("implemented", "validated") and actual == "not_implemented":
                out.append(f"{r.criterion_id}: реестр обещает {declared}, "
                           f"а кода нет")
    return sorted(set(out))


def ensure_valid(run: Run) -> Run:
    """Пропускает корректный результат, иначе поднимает InvalidResult.

    Вызывается перед построением отчёта: ТЗ 9 требует отклонять невалидный
    результат **до** показа пользователю, а не помечать его оговоркой.
    """
    problems = validate(run)
    if problems:
        raise InvalidResult("результат не прошёл проверку схемы:\n  - "
                            + "\n  - ".join(problems))
    return run
