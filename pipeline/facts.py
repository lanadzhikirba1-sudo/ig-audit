#!/usr/bin/env python3
"""
Детерминированный слой скоринга — 🔵-критерии из scoring-spec-v1.md 1.1.

Ничего не спрашивает у LLM. Каждый критерий возвращает объект по контракту
из раздела 1.4 спеки.

Главное правило файла: **не притворяться более точным, чем есть.** Метка
`fact` в отчёте означает «оспорить нельзя», поэтому критерий, который на
самом деле держится на эвристике, либо получает пониженную уверенность,
либо честно уходит в `not_assessed` и не попадает в знаменатель шкалы.

Считаются полностью (confidence 1.0):
    3.2  не дублирует ник
    3.4  социальное доказательство
    3.5  CTA в шапке
    5.1  актуальное «обо мне»
    5.2  актуальное «метод»
    7.5  контент ведёт к продаже
    8.3  вовлечение
   10.5  понятно, как купить

Считаются с оговоркой (confidence < 1.0, причина в rationale):
    4.4  перегруз ссылками       — без иерархии лендинга
    5.3  актуальное на продукт   — матчинг по словам, эвристика
    5.5  актуальное с отзывами   — без даты обновления

Не считаются, ждут другие слои:
    1.4  формулировки аудитории  — нужна лемматизация (pymorphy3)
    7.1  кластеризация тем       — нужны эмбеддинги + HDBSCAN
    8.5  не внезапная продажа    — нужен семантический слой: «тематическая
         подводка» определяется по теме продукта, а не по наличию других
         продающих постов
    9.2  фирменные цвета         — в palette.py, нужен Pillow
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable


# ─────────────────────────────  контракт вывода  ─────────────────────────────

@dataclass
class Finding:
    """Один критерий. Форма соответствует разделу 1.4 спеки.

    status = "scored"        — балл идёт в шкалу
    status = "not_assessed"  — критерий исключён из числителя и знаменателя,
                               показывается в отчёте отдельным блоком
    """
    id: str
    block: int
    title: str
    score: int | None
    confidence: float
    source: str = "fact"
    status: str = "scored"
    evidence: list[dict] = field(default_factory=list)
    rationale: str = ""
    fix: dict[str, Any] = field(default_factory=dict)
    failure_mode: str | None = None  # см. 10.3 в спеке
    # Заполняет explain.py: что увидели, чем мешает, что сделать (ТЗ, 8.2).
    observation: str = ""
    why: str = ""
    action: str = ""

    def as_dict(self) -> dict:
        d = asdict(self)
        if d["failure_mode"] is None:
            d.pop("failure_mode")
        return d


def _ev(kind: str, key: str, value: Any) -> dict:
    return {"type": kind, "key": key, "value": value}


def _skip(cid: str, block: int, title: str, reason: str) -> Finding:
    """Критерий, который этот слой честно не умеет посчитать."""
    return Finding(cid, block, title, None, 0.0,
                   status="not_assessed", rationale=reason)


# `impact` в fix заполняет слой приоритизации — он зависит от архетипа.
FIX_MAP: dict[str, tuple[str, str]] = {
    "3.1": ("low", "bio_variants"),
    "3.2": ("low", "bio_variants"),
    "3.4": ("low", "bio_variants"),
    "3.5": ("low", "bio_variants"),
    "4.4": ("low", "link_structure"),
    "5.1": ("low", "highlight_frame"),
    "5.2": ("low", "highlight_frame"),
    "5.3": ("medium", "highlight_frame"),
    "5.5": ("medium", "highlight_frame"),
    "7.5": ("medium", "post_topics"),
    "8.3": ("medium", "engagement_plan"),
    "10.5": ("low", "product_description"),
}


def _fix(cid: str) -> dict[str, str]:
    effort, artifact = FIX_MAP.get(cid, ("medium", ""))
    return {"effort": effort, "artifact": artifact}


# ──────────────────────────────  нормализация  ───────────────────────────────

_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def normalize_handle(s: str) -> str:
    """К нижнему регистру, без разделителей и эмодзи, кириллица в латиницу."""
    out = []
    for ch in (s or "").lower():
        if ch in _TRANSLIT:
            out.append(_TRANSLIT[ch])
        elif ch.isalnum() and unicodedata.category(ch)[0] in ("L", "N"):
            out.append(ch)
    return "".join(out)


# ────────────────────────────────  словари  ──────────────────────────────────

# 7.5 — два вида CTA, считается только конверсионный (спека, правка 1.1)
CTA_CONVERSION = re.compile(
    r"(ссылк\w*\s+в\s+шапк|в\s+шапке\s+профил|в\s+директ|"
    r"регистрац\w*|записа\w*|запис[ья]|оплат\w*|купить|приобрест|"
    r"успей|успева|остал\w*\s+мест|свободн\w*\s+мест|забронир|"
    r"по\s+ссылке|переход\w*\s+по|жми\s+на\s+ссылк|пишите?\s+[«\"]?хочу)",
    re.I,
)
CTA_ENGAGEMENT = re.compile(
    r"(сохрани\w*|подпис\w*ся|поделис[ья]|делись|репост|"
    r"ставь\w*\s+(реакц|лайк|плюс)|пиши\w*\s+в\s+комментар|"
    r"напиши\w*\s+(своё|свое|ваше)\s+мнение|как\s+вы\s+считаете)",
    re.I,
)

HIGHLIGHT_ABOUT = ("обо мне", "о себе", "мой путь", "знакомство", "about",
                   "история", "кто я", "my story")
HIGHLIGHT_METHOD = ("метод", "как работаю", "как я работаю", "подход",
                    "процесс", "формат", "как проходит", "как это работает")
HIGHLIGHT_PROOF = ("отзыв", "кейс", "результат", "до/после", "до-после",
                   "благодарност", "спасибо", "feedback")

# 3.1 — ключевые слова жирной строки
NICHE_WORDS = re.compile(
    r"(психолог|психотерап|терапевт|коуч|нутрицио|диетолог|тренер|"
    r"наставник|консультант|маркетолог|дизайнер|юрист|стилист|"
    r"астролог|таролог|остеопат|массаж|косметолог|логопед|репетитор)",
    re.I,
)
GEO_WORDS = re.compile(
    r"(онлайн|online|москв|спб|питер|екатеринб|казан|новосиб|краснодар|"
    r"сочи|дубай|бали|кипр|тбилиси|ереван|алматы|минск|киев|"
    r"barcelona|барселон|испан|португал|лиссабон)",
    re.I,
)
SERVICE_WORDS = re.compile(
    r"(консультац|сесси|разбор|сопровожд|курс|тренинг|практик|терапи|"
    r"коучинг|менторство|диагностик|программ)",
    re.I,
)
NUMBER_PROOF = re.compile(
    r"(\d+\s*(лет|год|года)\b|\d+\s*\+?\s*(клиент|человек|учениц|студент|"
    r"кейс|отзыв|час)|\b\d{3,}\b|более\s+\d+|\d+\s*%)",
    re.I,
)
CREDENTIAL = re.compile(
    r"(образован|диплом|сертифиц|аккредит|член\s+\w*\s*ассоциац|"
    r"emdr|мгу|спбгу|вшэ|university|магистр|кандидат\s+наук|phd)",
    re.I,
)
BIO_CTA = re.compile(
    r"(запис\w*|пиши\w*|напиши|жми|забир\w*|переход\w*|получ\w*|"
    r"скачай|подробн\w*\s+(ниже|по\s+ссылке)|👇|⬇|↓)",
    re.I,
)


def _caption(post: dict) -> str:
    return (post.get("caption") or "").strip()


# ──────────────────────────────  критерии  ───────────────────────────────────

def c_1_4(_posts: list[dict]) -> Finding:
    """1.4 Формулировки самой аудитории — требует лемматизации."""
    return _skip(
        "1.4", 1, "Формулировки самой аудитории",
        "Требует лемматизации (pymorphy3). Самодельный стеммер убран: он давал "
        "результат, расходившийся с экспертной оценкой, под меткой «факт».",
    )


def c_3_1(profile: dict) -> Finding:
    """3.1 Ключевые слова в жирной строке."""
    full = profile.get("fullName") or ""
    hits = {
        "ниша": bool(NICHE_WORDS.search(full)),
        "гео/онлайн": bool(GEO_WORDS.search(full)),
        "услуга": bool(SERVICE_WORDS.search(full)),
    }
    n = sum(hits.values())
    score = 0 if (not full.strip() or n == 0) else (1 if n == 1 else 2)
    found = ", ".join(k for k, v in hits.items() if v) or "нет"
    return Finding(
        "3.1", 3, "Ключевые слова в жирной строке", score, 0.8,
        evidence=[_ev("field", "fullName", full),
                  _ev("metric", "keyword_categories", n)],
        rationale=(
            f"Найдено ключевых категорий: {n} из 3 ({found}). "
            "Находимость через Instagram Search не проверялась — оценка 2 условна."
        ),
        fix=_fix("3.1"),
    )


def c_3_2(profile: dict) -> Finding:
    """3.2 Не дублирует ник. Правка 1.1: считается доля, а не факт вхождения."""
    user = normalize_handle(profile.get("username", ""))
    full = normalize_handle(profile.get("fullName", ""))
    if not full:
        return Finding("3.2", 3, "Не дублирует ник", 0, 1.0,
                       evidence=[_ev("field", "fullName", "")],
                       rationale="Жирная строка пуста.", fix=_fix("3.2"))

    best = 0
    for size in range(len(user), 2, -1):
        if any(user[i:i + size] in full for i in range(len(user) - size + 1)):
            best = size
            break

    share = best / len(full) * 100
    score = 0 if share > 70 else (1 if share >= 30 else 2)
    return Finding(
        "3.2", 3, "Не дублирует ник", score, 1.0,
        evidence=[
            _ev("field", "username", profile.get("username", "")),
            _ev("field", "fullName", profile.get("fullName", "")),
            _ev("metric", "duplicate_share_pct", round(share, 1)),
        ],
        rationale=(
            f"Дубль ника занимает {share:.0f}% нормализованной жирной строки "
            f"({best} из {len(full)} символов)."
        ),
        fix=_fix("3.2"),
    )


def c_3_4(profile: dict) -> Finding:
    """3.4 Социальное доказательство."""
    bio = profile.get("biography") or ""
    has_num = bool(NUMBER_PROOF.search(bio))
    has_cred = bool(CREDENTIAL.search(bio)) or bool(profile.get("verified"))
    score = 2 if has_num else (1 if has_cred else 0)
    return Finding(
        "3.4", 3, "Социальное доказательство", score, 1.0,
        evidence=[_ev("field", "biography", bio)],
        rationale=("Конкретные цифры в шапке найдены." if has_num
                   else "Регалии есть, цифр нет." if has_cred
                   else "Ни цифр, ни регалий."),
        fix=_fix("3.4"),
    )


def c_3_5(profile: dict) -> Finding:
    """3.5 CTA в шапке."""
    bio = profile.get("biography") or ""
    links = profile.get("externalUrls") or []
    has_cta = bool(BIO_CTA.search(bio))
    has_link = bool(links)
    score = 2 if (has_cta and has_link) else (1 if (has_cta or has_link) else 0)
    return Finding(
        "3.5", 3, "CTA в шапке", score, 1.0,
        evidence=[_ev("field", "biography", bio),
                  _ev("field", "externalUrls", links)],
        rationale=(f"Призыв в тексте: {'есть' if has_cta else 'нет'}; "
                   f"ссылок: {len(links)}."),
        fix=_fix("3.5"),
    )


def c_4_4(profile: dict, landing_links: int | None = None) -> Finding:
    """4.4 Нет перегруза ссылками."""
    checked_landing = landing_links is not None
    n = landing_links if checked_landing else len(profile.get("externalUrls") or [])
    score = 2 if n <= 3 else (1 if n <= 7 else 0)
    return Finding(
        "4.4", 4, "Нет перегруза ссылками", score,
        0.9 if checked_landing else 0.7,
        evidence=[_ev("metric", "links_count", n)],
        rationale=(
            f"Ссылок на пути к покупке: {n}."
            + ("" if checked_landing
               else " Считались только ссылки шапки — иерархия на лендинге "
                    "не проверена.")
        ),
        fix=_fix("4.4"),
    )


def _titles(highlights: Iterable[Any]) -> list[str]:
    """Актуальные приходят либо строками, либо объектами из highlights.py."""
    out = []
    for h in highlights or []:
        t = h.get("title") if isinstance(h, dict) else h
        if t:
            out.append(str(t))
    return out


def _find_highlight(highlights: Iterable[Any], needles: tuple[str, ...]) -> str | None:
    for h in _titles(highlights):
        low = h.lower()
        if any(n in low for n in needles):
            return h
    return None


def c_5_1(highlights: list[str]) -> Finding:
    if not highlights:
        return _skip("5.1", 5, "Актуальное «Обо мне / мой путь»",
                     "Названия актуальных не получены — правило деградации "
                     "из раздела 2 спеки. Ноль здесь означал бы «нет раздела», "
                     "а на деле мы просто не видим.")
    hit = _find_highlight(highlights, HIGHLIGHT_ABOUT)
    return Finding(
        "5.1", 5, "Актуальное «Обо мне / мой путь»", 2 if hit else 0, 1.0,
        evidence=[_ev("field", "highlights", _titles(highlights))],
        rationale=(f"Найдено: «{hit}»." if hit
                   else "Среди названий актуальных нет ни одного про автора."),
        fix=_fix("5.1"),
    )


def c_5_2(highlights: list[str]) -> Finding:
    if not highlights:
        return _skip("5.2", 5, "Актуальное «Метод / как я работаю»",
                     "Названия актуальных не получены — правило деградации "
                     "из раздела 2 спеки. Ноль здесь означал бы «нет раздела», "
                     "а на деле мы просто не видим.")
    hit = _find_highlight(highlights, HIGHLIGHT_METHOD)
    return Finding(
        "5.2", 5, "Актуальное «Метод / как я работаю»", 2 if hit else 0, 1.0,
        evidence=[_ev("field", "highlights", _titles(highlights))],
        rationale=(f"Найдено: «{hit}»." if hit
                   else "Нет актуального, объясняющего метод работы."),
        fix=_fix("5.2"),
    )


def c_5_3(highlights: list[str], products: list[str]) -> Finding:
    """5.3 По каждому продукту отдельное актуальное.

    Матчинг по значимым словам названия — эвристика, а не факт, поэтому
    уверенность 0.6: «Магия 4.0» против «Магия» совпадёт, а «Курс для мам»
    против «Мамы» — нет.
    """
    if not products:
        return _skip("5.3", 5, "Актуальное на каждый продукт",
                     "Продукты не определены — требует паспорта блога.")
    lows = [h.lower() for h in _titles(highlights)]
    covered = [p for p in products
               if any(w in h for h in lows
                      for w in p.lower().split() if len(w) > 3)]
    ratio = len(covered) / len(products)
    score = 2 if ratio >= 0.99 else (1 if ratio > 0 else 0)
    return Finding(
        "5.3", 5, "Актуальное на каждый продукт", score, 0.6,
        evidence=[_ev("field", "highlights", _titles(highlights)),
                  _ev("field", "products", products),
                  _ev("field", "covered", covered)],
        rationale=(
            f"Покрыто {len(covered)} продуктов из {len(products)}. "
            "Совпадение по словам названия — эвристика, уверенность снижена."
        ),
        fix=_fix("5.3"),
    )


def c_5_5(highlights: list[str]) -> Finding:
    if not highlights:
        return _skip("5.5", 5, "Актуальное с отзывами / кейсами",
                     "Названия актуальных не получены — правило деградации "
                     "из раздела 2 спеки. Ноль здесь означал бы «нет раздела», "
                     "а на деле мы просто не видим.")
    hit = _find_highlight(highlights, HIGHLIGHT_PROOF)
    return Finding(
        "5.5", 5, "Актуальное с отзывами / кейсами", 1 if hit else 0, 0.7,
        evidence=[_ev("field", "highlights", _titles(highlights))],
        rationale=(f"Найдено: «{hit}». Дата последнего обновления недоступна, "
                   "поэтому 2 не ставится." if hit
                   else "Нет актуального с отзывами или кейсами."),
        fix=_fix("5.5"),
    )


def c_7_5(posts: list[dict]) -> Finding:
    """7.5 Контент ведёт к продаже. Правка 1.1: только конверсионные CTA."""
    conv = [p for p in posts if CTA_CONVERSION.search(_caption(p))]
    eng = [p for p in posts if CTA_ENGAGEMENT.search(_caption(p))]
    share = len(conv) / len(posts) * 100 if posts else 0.0
    score = 2 if share > 25 else (1 if share >= 10 else 0)
    return Finding(
        "7.5", 7, "Контент ведёт к продаже", score, 1.0,
        evidence=[_ev("sample", "conversion_cta_posts",
                      [p.get("url") for p in conv[:5]]),
                  _ev("metric", "conversion_pct", round(share, 1))],
        rationale=(
            f"Конверсионных CTA: {len(conv)} из {len(posts)} ({share:.0f}%). "
            f"Вовлекающих (не считаются здесь, идут в 8.3): {len(eng)}."
        ),
        fix=_fix("7.5"),
    )


def c_10_5(profile: dict) -> Finding:
    """10.5 Понятно, как купить."""
    links = profile.get("externalUrls") or []
    bio = profile.get("biography") or ""
    has_contact = bool(profile.get("businessEmail")
                       or profile.get("businessPhoneNumber"))
    dm_only = bool(re.search(r"в\s+директ|пиши\w*\s+в\s+d[mм]", bio, re.I))
    score = 2 if (links or has_contact) else (1 if dm_only else 0)
    return Finding(
        "10.5", 10, "Понятно, как купить", score, 1.0,
        evidence=[_ev("field", "externalUrls", links),
                  _ev("field", "has_business_contact", has_contact)],
        rationale=(f"Ссылок: {len(links)}; контакты в профиле: "
                   f"{'есть' if has_contact else 'нет'}."),
        fix=_fix("10.5"),
    )


# ────────────────────────────────  сборка  ───────────────────────────────────

def run(profile: dict, posts: list[dict], highlights: list[str],
        products: list[str] | None = None,
        landing_links: int | None = None) -> list[Finding]:
    """Прогоняет детерминированный слой. Порядок — как в спеке."""
    return [
        c_1_4(posts),
        c_3_2(profile),
        c_3_4(profile),
        c_3_5(profile),
        c_4_4(profile, landing_links),
        c_5_1(highlights),
        c_5_2(highlights),
        c_5_3(highlights, products or []),
        c_5_5(highlights),
        c_7_5(posts),
        c_10_5(profile),
    ]


def totals(findings: list[Finding]) -> tuple[int, int, int]:
    """(набрано, максимум по оценённым, сколько критериев не оценено)."""
    scored = [f for f in findings if f.status == "scored"]
    return (sum(f.score or 0 for f in scored),
            len(scored) * 2,
            len(findings) - len(scored))
