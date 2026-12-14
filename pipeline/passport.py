#!/usr/bin/env python3
"""
Паспорт данных — ТЗ 2.4.

Отвечает на один вопрос: **что мы на самом деле видели.** Без него любой балл
нечитаем, потому что «не нашли» и «не смотрели» выглядят в отчёте одинаково.

Главное правило файла — ТЗ 2.4 дословно: «Неизвестное количество обозначать
как неизвестное, а не как ноль». Поэтому счётчики здесь `int | None`, и None
не приводится к нулю ни при расчёте, ни при выводе. Разница принципиальная:
`discovered_count = 0` означает «проверили, актуальных нет», а None —
«сколько их, мы не знаем». Из первого можно делать вывод об аккаунте,
из второго — нельзя.

Отсюда же растёт приёмочный сценарий 3: если актуальные недоступны, система
не вправе утверждать отсутствие сведений во всём профиле. Эту проверку
выполняет `may_assert_absence()` — к ней обращается слой скоринга, прежде
чем выставить ноль за отсутствие.

Состояния доступности (ТЗ 2.4):

    fetched           получено
    confirmed_absent  подтверждённо отсутствует
    unavailable       недоступно
    partial           получено частично
    unrecognized      не удалось распознать
    out_of_scope      не входит в объём анализа
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .checklist import SOURCE_NAMES, SOURCE_TYPES

AVAILABILITY = ("fetched", "confirmed_absent", "unavailable",
                "partial", "unrecognized", "out_of_scope")

AVAILABILITY_RU = {
    "fetched": "получено",
    "confirmed_absent": "подтверждённо отсутствует",
    "unavailable": "недоступно",
    "partial": "получено частично",
    "unrecognized": "не удалось распознать",
    "out_of_scope": "не входит в объём анализа",
}

#: Состояния, при которых отсутствие сведений в источнике доказано.
#: Только из них допустим отрицательный вывод (ТЗ 4: «Если потенциально
#: значимый раздел недоступен, отсутствие в нём не утверждать»).
_PROVES_ABSENCE = frozenset({"fetched", "confirmed_absent"})

PROCESSING_STATES = ("processed", "pending", "failed", "skipped")

#: Почему выборка неполна. Различие принципиальное, и ТЗ 2.4 его не кодирует
#: в `availability_status` — там оба случая попадают в `partial`.
#:
#:   scope   — мы сами взяли часть: 30 публикаций из 501. ТЗ 4: отрицательный
#:             вывод требует объёма, «принятого для запуска», а ТЗ 5.1 уточняет,
#:             что «все доступные» означает объём запуска. Значит, ноль законен,
#:             но вывод ограничен выборкой и обязан это оговаривать.
#:   failure — получить не удалось. Здесь отрицательный вывод запрещён:
#:             сведения могли быть именно в недостающей части.
#:
#: Смешать их — значит либо никогда не ставить ноль (при любой выборке меньше
#: всего аккаунта), либо ставить его по данным, которых не видели.
TRUNCATION_KINDS = ("scope", "failure")


@dataclass
class SourceAvailability:
    """Доступность одного типа источника. ТЗ 2.4 и объект «Доступность» ТЗ 9."""
    source_type: str
    availability_status: str
    discovered_count: int | None = None
    fetched_count: int | None = None
    processed_count: int | None = None
    truncation_reason: str | None = None
    truncation_kind: str | None = None

    def __post_init__(self) -> None:
        if self.source_type not in SOURCE_TYPES:
            raise ValueError(f"неизвестный тип источника: {self.source_type!r}")
        if self.availability_status not in AVAILABILITY:
            raise ValueError(f"недопустимое состояние доступности: "
                             f"{self.availability_status!r}")
        if self.truncation_kind is not None and self.truncation_kind not in TRUNCATION_KINDS:
            raise ValueError(f"{self.source_type}: недопустимый вид усечения "
                             f"{self.truncation_kind!r}")
        if self.availability_status == "partial" and not self.truncation_kind:
            raise ValueError(f"{self.source_type}: для частично полученного "
                             f"источника обязателен вид усечения — от него "
                             f"зависит, допустим ли отрицательный вывод")
        for name in ("discovered_count", "fetched_count", "processed_count"):
            v = getattr(self, name)
            if v is not None and (not isinstance(v, int) or v < 0):
                raise ValueError(f"{self.source_type}.{name}: ожидается "
                                 f"неотрицательное целое или None, получено {v!r}")
        # Усечение выборки обязано иметь причину, иначе в отчёте появится
        # необъяснённый разрыв между найденным и полученным.
        if (self.discovered_count is not None and self.fetched_count is not None
                and self.fetched_count < self.discovered_count
                and not self.truncation_reason):
            raise ValueError(f"{self.source_type}: получено "
                             f"{self.fetched_count} из {self.discovered_count}, "
                             f"причина усечения не указана")

    @property
    def proves_absence(self) -> bool:
        """Можно ли утверждать отсутствие сведений в этом источнике.

        Сознательно ограниченная выборка права на вывод не лишает: ТЗ 4
        требует объёма, принятого для запуска, а не всей истории аккаунта.
        Неудача получения — лишает.
        """
        if self.availability_status in _PROVES_ABSENCE:
            return True
        return (self.availability_status == "partial"
                and self.truncation_kind == "scope")

    @property
    def scope_note(self) -> str:
        """Оговорка об объёме для вывода по этому источнику.

        Ноль по выборке — законный вывод, но вывод **о выборке**. Без этой
        оговорки отчёт прочитается как утверждение обо всём аккаунте.
        """
        if self.truncation_kind != "scope":
            return ""
        if self.fetched_count and self.discovered_count:
            return (f"{self.name_ru}: разобрано {self.fetched_count} "
                    f"из {self.discovered_count}")
        if self.fetched_count:
            # Знаменатель неизвестен — так и говорим, не подставляя числитель
            # вторым числом, будто разобрали всё.
            return (f"{self.name_ru}: разобрано {self.fetched_count}, "
                    f"общее число неизвестно")
        return ""

    @property
    def name_ru(self) -> str:
        return SOURCE_NAMES[self.source_type]

    def caption(self) -> str:
        """Строка для отчёта. Неизвестное число пишется словом, а не нулём."""
        n = lambda v: "неизвестно" if v is None else str(v)  # noqa: E731
        base = (f"{self.name_ru}: {AVAILABILITY_RU[self.availability_status]}, "
                f"найдено {n(self.discovered_count)}, "
                f"получено {n(self.fetched_count)}, "
                f"обработано {n(self.processed_count)}")
        return base + (f" — {self.truncation_reason}" if self.truncation_reason else "")

    def as_dict(self) -> dict:
        return {
            "source_type": self.source_type,
            "availability_status": self.availability_status,
            "discovered_count": self.discovered_count,
            "fetched_count": self.fetched_count,
            "processed_count": self.processed_count,
            "truncation_reason": self.truncation_reason,
            "truncation_kind": self.truncation_kind,
        }


@dataclass
class ContentUnit:
    """Единица контента. Поля — по ТЗ 2.4.

    Stories без постоянной ссылки идентифицируются датой и номером кадра,
    поэтому permalink допускает None, а frame_order хранит порядок кадров.
    """
    source_id: str
    source_type: str
    processing_state: str = "processed"
    published_at: str | None = None
    fetched_at: str | None = None
    permalink: str | None = None
    text: str = ""
    ocr: str = ""
    transcript: list[dict] = field(default_factory=list)   # [{start, end, text}]
    frame_order: list[str] = field(default_factory=list)
    #: Как этот же материал называют другие слои. Извлечение контекста
    #: ссылается на шорткод и `profile_bio`, vision — на числовой `post_id`,
    #: паспорт — на канонический `C:<shortCode>`. Без общего индекса ссылка
    #: на доказательство не проходит валидацию, хотя источник существует.
    aliases: list[str] = field(default_factory=list)
    #: Ролик в ленте (Reels).
    is_reel: bool = False

    def __post_init__(self) -> None:
        if self.source_type not in SOURCE_TYPES:
            raise ValueError(f"{self.source_id}: неизвестный тип источника "
                             f"{self.source_type!r}")
        if self.processing_state not in PROCESSING_STATES:
            raise ValueError(f"{self.source_id}: недопустимое состояние "
                             f"обработки {self.processing_state!r}")

    @property
    def has_date(self) -> bool:
        """7.1 не может подтвердить максимум без дат — отсюда этот признак."""
        return bool(self.published_at)

    def as_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "source_type": self.source_type,
            "processing_state": self.processing_state,
            "published_at": self.published_at,
            "fetched_at": self.fetched_at,
            "permalink": self.permalink,
            "text": self.text,
            "ocr": self.ocr,
            "transcript": self.transcript,
            "frame_order": self.frame_order,
            "is_reel": self.is_reel,
        }


@dataclass
class Passport:
    """Паспорт данных запуска: доступность по типам + индекс единиц контента."""
    sources: dict[str, SourceAvailability] = field(default_factory=dict)
    units: dict[str, ContentUnit] = field(default_factory=dict)
    #: алиас → канонический source_id
    _alias: dict[str, str] = field(default_factory=dict, repr=False)

    # ─────────────────────────────  наполнение  ──────────────────────────────

    def declare(self, source_type: str, availability_status: str, *,
                discovered: int | None = None, fetched: int | None = None,
                processed: int | None = None,
                truncation_reason: str | None = None,
                truncation_kind: str | None = None) -> SourceAvailability:
        sa = SourceAvailability(source_type, availability_status,
                                discovered_count=discovered,
                                fetched_count=fetched,
                                processed_count=processed,
                                truncation_reason=truncation_reason,
                                truncation_kind=truncation_kind)
        self.sources[source_type] = sa
        return sa

    def add(self, unit: ContentUnit) -> ContentUnit:
        if unit.source_id in self.units:
            raise ValueError(f"source_id не уникален: {unit.source_id!r}")
        self.units[unit.source_id] = unit
        for a in unit.aliases:
            if not a:
                continue
            # Конфликт алиасов означает, что два материала выдают себя за один:
            # молча выбрать любой — значит привязать цитату к чужому посту.
            prev = self._alias.get(a)
            if prev and prev != unit.source_id:
                raise ValueError(f"алиас {a!r} уже указывает на {prev!r}, "
                                 f"нельзя переназначить на {unit.source_id!r}")
            self._alias[a] = unit.source_id
        return unit

    # ──────────────────────────────  запросы  ────────────────────────────────

    def resolve(self, raw: str) -> str | None:
        """Канонический source_id по любому известному имени материала.

        Слои извлечения не обязаны знать схему именования паспорта: они
        возвращают то, что видели в данных. Приведение имён — задача паспорта,
        иначе каждый слой заводит свой формат и ссылки расходятся.
        """
        if raw in self.units:
            return raw
        return self._alias.get(raw)

    def known(self, source_id: str) -> bool:
        """Есть ли такой источник. Используется валидацией evidence_refs."""
        return self.resolve(source_id) is not None

    def unknown_refs(self, source_ids: Iterable[str]) -> list[str]:
        return [s for s in source_ids if self.resolve(s) is None]

    def of_type(self, source_type: str) -> list[ContentUnit]:
        return [u for u in self.units.values() if u.source_type == source_type]

    def status_of(self, source_type: str) -> str:
        """Состояние типа источника. Необъявленный тип считается недоступным.

        Молчание не равно «всё получено»: неизвестный источник не даёт права
        на отрицательный вывод.
        """
        sa = self.sources.get(source_type)
        return sa.availability_status if sa else "unavailable"

    def may_assert_absence(self, source_types: Iterable[str]) -> tuple[bool, str]:
        """Можно ли утверждать отсутствие сведений во всех этих источниках.

        Приёмочный сценарий 3: если актуальные недоступны и сведения могли быть
        размещены именно там, утверждать их отсутствие во всём профиле нельзя.
        Возвращает (можно, причина). Причина заполнена только при запрете —
        она идёт в `limitation` критерия, чтобы в отчёте стояло «не проверено»
        с объяснением, а не ноль.
        """
        blocked = [t for t in source_types if not self._proves(t)]
        if not blocked:
            return True, ""
        parts = [f"{SOURCE_NAMES[t]} — {AVAILABILITY_RU[self.status_of(t)]}"
                 for t in blocked]
        return False, ("Отсутствие не подтверждено: " + "; ".join(parts) +
                       ". Сведения могли быть размещены в этих источниках.")

    def scope_caveat(self, source_types: Iterable[str]) -> str:
        """Оговорка об объёме для вывода по этим источникам.

        Приписывается к отрицательному выводу, построенному на сознательно
        ограниченной выборке: «не нашли» означает «не нашли в разобранных 30
        из 501», и это должно быть сказано, а не подразумеваться.
        """
        notes = [self.sources[t].scope_note for t in source_types
                 if t in self.sources and self.sources[t].scope_note]
        if not notes:
            return ""
        return "Вывод ограничен разобранной выборкой: " + "; ".join(notes) + "."

    def _proves(self, source_type: str) -> bool:
        sa = self.sources.get(source_type)
        return bool(sa and sa.proves_absence)

    def missing_types(self) -> list[str]:
        """Типы источников, по которым отрицательный вывод делать нельзя."""
        return [t for t in SOURCE_TYPES if not self._proves(t)]

    def captions(self) -> list[str]:
        return [self.sources[t].caption() for t in SOURCE_TYPES if t in self.sources]

    def as_dict(self) -> dict:
        return {
            "availability": [self.sources[t].as_dict()
                             for t in SOURCE_TYPES if t in self.sources],
            "units": [u.as_dict() for u in self.units.values()],
        }


# ────────────────────────  сборка из результата сбора  ───────────────────────

def from_collection(ctx: dict, *, limit: int | None = None,
                    highlights: list[dict] | None = None,
                    transcripts: dict[str, dict] | None = None,
                    ocr: dict[str, str] | None = None) -> Passport:
    """Паспорт по тому, что реально отдал сборщик.

    Намеренно не додумывает: чего в `ctx` нет, то помечается `unavailable`,
    а не нулём. Stories и материалы перехода в этой версии вне объёма —
    у них `out_of_scope`, и это честнее, чем «не найдено».
    """
    p = Passport()
    profile = ctx.get("profile") or {}
    posts = ctx.get("posts") or []

    # P — профиль. Либо он есть целиком, либо его нет.
    if profile:
        p.declare("P", "fetched", discovered=1, fetched=1, processed=1)
        p.add(ContentUnit(
            source_id="P:profile",
            source_type="P",
            fetched_at=ctx.get("collected_at"),
            permalink=f"https://www.instagram.com/{ctx.get('username', '')}/",
            text="\n".join(x for x in (profile.get("fullName"),
                                       profile.get("biography")) if x),
            aliases=["profile_bio", "profile", "bio", "P"],
        ))
    else:
        p.declare("P", "unavailable")

    # C — публикации. Общее число известно из профиля, полученное — из выборки.
    total = profile.get("postsCount")
    truncated = None
    if limit is not None and isinstance(total, int) and total > len(posts):
        truncated = (f"объём запуска ограничен {limit} публикациями "
                     f"из {total}")
    p.declare("C", "partial" if truncated else ("fetched" if posts else "unavailable"),
              discovered=total if isinstance(total, int) else None,
              fetched=len(posts) or None,
              processed=len(posts) or None,
              truncation_reason=truncated,
              # Выборку ограничили мы, а не Instagram: ноль по ней законен,
              # но обязан оговаривать объём.
              truncation_kind="scope" if truncated else None)
    transcripts, ocr = transcripts or {}, ocr or {}
    for i, post in enumerate(posts):
        short, pid, url = (post.get("shortCode"), post.get("id"), post.get("url"))
        sid = f"C:{short or pid or i}"
        tr = transcripts.get(short) or {}
        p.add(ContentUnit(
            source_id=sid,
            source_type="C",
            published_at=post.get("timestamp"),
            fetched_at=ctx.get("collected_at"),
            permalink=url,
            text=post.get("caption") or "",
            ocr=ocr.get(short) or "",
            # Речь хранится отдельно от подписи: это разные источники,
            # и смешав их, нельзя будет сказать, откуда взята цитата.
            transcript=([{"text": tr["text"]}]
                        if tr.get("state") == "transcribed" and tr.get("text")
                        else []),
            # Контекст ссылается шорткодом, vision — числовым id, отчёты — url.
            aliases=[x for x in (short, str(pid) if pid else None, url) if x],
            is_reel=(post.get("productType") == "clips"
                     or post.get("type") == "Video"),
        ))

    # H — актуальные. Число папок видно из профиля даже без их содержимого,
    # поэтому «сколько найдено» и «сколько получено» здесь расходятся.
    folders = profile.get("highlightReelCount")
    if highlights:
        # Папок меньше, чем заявлено профилем, — это недобор сбора, а не наш
        # выбор: отрицательный вывод по актуальным в этом случае запрещён.
        short = isinstance(folders, int) and folders > len(highlights)
        # Часть папок не читали сами, отобрав по названию, — это объём
        # запуска, а не сбой: вывод «не найдено» законен, но с оговоркой.
        total = profile.get("highlightsTotal")
        chosen = isinstance(total, int) and total > len(highlights)
        p.declare("H", "partial" if (short or chosen) else "fetched",
                  discovered=(total if chosen else
                              folders if isinstance(folders, int) else len(highlights)),
                  fetched=len(highlights), processed=len(highlights),
                  truncation_reason=(f"проверено {len(highlights)} из {total} "
                                     "папок, отобранных по названию" if chosen
                                     else "получена часть папок" if short else None),
                  truncation_kind="scope" if chosen else "failure" if short else None)
        for h in highlights:
            hid = h.get("id")
            p.add(ContentUnit(
                source_id=f"H:{hid}",
                source_type="H",
                # Постоянная ссылка на папку: без неё вывод по актуальным
                # нельзя открыть и проверить.
                permalink=(f"https://www.instagram.com/stories/highlights/"
                           f"{hid}/" if hid else None),
                published_at=h.get("last_timestamp"),
                fetched_at=ctx.get("collected_at"),
                text=h.get("title") or "",
                ocr=ocr.get(str(hid)) or "",
                frame_order=[str(s.get("id")) for s in (h.get("stories") or [])],
                aliases=[x for x in (str(hid) if hid else None,
                                     h.get("title")) if x],
            ))
    elif folders == 0:
        p.declare("H", "confirmed_absent", discovered=0, fetched=0, processed=0)
    else:
        p.declare("H", "unavailable",
                  discovered=folders if isinstance(folders, int) else None,
                  fetched=0,
                  truncation_reason="содержимое актуальных не запрашивалось")

    # M — комментарии приходят вместе с постами, отдельно не запрашиваются.
    commented = [x for x in posts if x.get("latestComments")]
    if commented:
        n = sum(len(x["latestComments"]) for x in commented)
        # Предел в 15 комментариев на публикацию — объявленная граница объёма
        # запуска, а не недобор: столько мы и собирались получить. Поэтому
        # `scope`, и вывод вида «в прочитанных комментариях этого нет» законен
        # с оговоркой об объёме. Общее число комментариев остаётся неизвестным
        # (None), а не нулём.
        p.declare("M", "partial", discovered=None, fetched=n, processed=n,
                  truncation_reason="актор отдаёт до 15 комментариев "
                                    "на публикацию, общее число неизвестно",
                  truncation_kind="scope")
        for post in commented:
            base = post.get("shortCode") or post.get("id")
            for j, c in enumerate(post["latestComments"]):
                p.add(ContentUnit(
                    source_id=f"M:{base}:{j}",
                    source_type="M",
                    published_at=c.get("ts"),
                    fetched_at=ctx.get("collected_at"),
                    text=c.get("text") or "",
                ))
    else:
        p.declare("M", "unavailable", fetched=0,
                  truncation_reason="комментарии в выборке отсутствуют")

    # Озвучка роликов. «Речи нет» и «не удалось распознать» — разные
    # состояния: из первого вывод делать можно, из второго нельзя.
    if transcripts:
        done = sum(1 for v in transcripts.values() if v.get("state") == "transcribed")
        silent = sum(1 for v in transcripts.values() if v.get("state") == "no_speech")
        failed = len(transcripts) - done - silent
        p.sources["C"].truncation_reason = ((p.sources["C"].truncation_reason or "")
                                            + f"; озвучка: распознана у {done}, "
                                              f"без речи {silent}"
                                            + (f", не удалось {failed}" if failed else "")
                                            ).lstrip("; ")
        if p.sources["C"].truncation_reason and not p.sources["C"].truncation_kind:
            p.sources["C"].truncation_kind = "scope"

    # S и R — вне объёма первой версии (ТЗ 2.3, 11).
    p.declare("S", "out_of_scope",
              truncation_reason="Stories не входят в объём первой версии")
    p.declare("R", "out_of_scope",
              truncation_reason="переходы внутри Instagram не выполняются: "
                                "сообщения, заявки и платежи не отправляются")
    return p
