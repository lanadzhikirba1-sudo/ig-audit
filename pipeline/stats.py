#!/usr/bin/env python3
"""
Наблюдаемая статистика по категориям контента и сюжетным линиям.

Отвечает на вопрос «что в среднем собирает каждый тип материалов». Это
**наблюдение по разобранной выборке, а не вывод о причинах**: у линии может
быть высокая вовлечённость, потому что она интереснее, потому что её чаще
показывали, или потому что в выборку попали два удачных поста. Поэтому модуль
отдаёт числа вместе с размером выборки и ни одну разницу не называет
значимой — на тридцати публикациях значимости не бывает.

Медиана рядом со средним не для красоты: один вирусный пост сдвигает среднее
так, что оно перестаёт описывать типичный материал. Если они сильно
расходятся, читатель должен это видеть.

Линии блога считаются здесь же, а не отдельно: это те же материалы, просто
сгруппированные по сюжетной линии вместо типа. Для каждой линии важно не
«сколько её в ленте», а связана ли она с предложением — линия на треть ленты,
не связанная с продуктом, и есть типичная находка разбора.
"""
from __future__ import annotations

from statistics import median
from typing import Any

from .passport import Passport
from .signals import CONTENT_FUNCTIONS, CONTENT_FUNCTIONS_RU, WARMUP_RU, WARMUP_TYPES


def _er(post: dict, followers: int | None) -> float | None:
    """Вовлечённость одной публикации в процентах от аудитории.

    Считается от числа подписчиков, а не от просмотров: просмотры есть только
    у видео, и сравнивать по ним Reels с каруселью нельзя. Знаменатель один
    для всех материалов, поэтому типы контента сопоставимы между собой.
    """
    if not followers:
        return None
    likes = post.get("likesCount")
    comments = post.get("commentsCount")
    if not isinstance(likes, (int, float)) or likes < 0:
        return None
    total = likes + (comments if isinstance(comments, (int, float)) else 0)
    return round(100 * total / followers, 2)


def _metrics(posts: list[dict], followers: int | None = None) -> dict[str, Any]:
    """Вовлечённость набора: диапазон, медиана, среднее. Пустое — не ноль.

    Диапазон важнее среднего: «от 0,1% до 3,4%» говорит, что тип контента
    работает нестабильно, а «в среднем 1,2%» это скрывает.
    """
    vals = [v for v in (_er(p, followers) for p in posts) if v is not None]
    er = None
    if vals:
        er = {"min": min(vals), "max": max(vals),
              "med": round(median(vals), 2),
              "avg": round(sum(vals) / len(vals), 2), "n": len(vals)}

    def agg(key: str) -> dict[str, Any] | None:
        nums = [p[key] for p in posts
                if isinstance(p.get(key), (int, float)) and p[key] >= 0]
        if not nums:
            return None
        return {"avg": round(sum(nums) / len(nums)),
                "med": round(median(nums)), "n": len(nums)}
    return {"er": er, "likes": agg("likesCount"),
            "comments": agg("commentsCount"),
            "views": agg("videoPlayCount") or agg("videoViewCount")}


def _index(ctx: dict, p: Passport) -> dict[str, dict]:
    """Публикации по каноническому source_id паспорта."""
    out = {}
    for post in ctx.get("posts") or []:
        sid = p.resolve(post.get("shortCode") or "") or \
              p.resolve(str(post.get("id") or "")) or ""
        if sid:
            out[sid] = post
    return out


def _uniq_items(sig: dict, p: Passport) -> dict[str, dict]:
    """Самостоятельные размеченные материалы — то же правило, что в 7.1."""
    uniq: dict[str, dict] = {}
    for it in (sig.get("content") or {}).get("items") or []:
        sid = p.resolve(it.get("source_id") or "")
        if sid and not (it.get("duplicate_of") or "").strip():
            uniq.setdefault(sid, it)
    return uniq


def categories(sig: dict, ctx: dict, p: Passport) -> dict[str, Any]:
    """Вовлечённость по функциям контента и типам прогрева."""
    followers = (ctx.get("profile") or {}).get("followersCount")
    items = _uniq_items(sig, p)
    if not items:
        return {"available": False,
                "reason": "Материалы в этом разборе не размечались, "
                          "поэтому статистики по типам нет."}
    posts = _index(ctx, p)

    def group(sids: list[str]) -> list[dict]:
        return [posts[s] for s in sids if s in posts]

    def M(g: list[dict]) -> dict:
        return _metrics(g, followers)

    rows = []
    for key, ru in list(CONTENT_FUNCTIONS_RU.items()):
        sids = [s for s, it in items.items() if key in (it.get("functions") or [])]
        if sids:
            rows.append({"id": key, "name": ru, "kind": "function",
                         "count": len(sids), **M(group(sids))})
    for key in WARMUP_TYPES:
        sids = [s for s, it in items.items()
                if key in {(w["type"] if isinstance(w, dict) else w)
                           for w in (it.get("warmups") or [])}]
        if sids:
            rows.append({"id": key, "name": "прогрев " + WARMUP_RU[key],
                         "kind": "warmup", "count": len(sids),
                         **M(group(sids))})

    # Формат отдаёт сам Instagram, разметка для него не нужна.
    fmt: dict[str, list[dict]] = {}
    for post in posts.values():
        name = ("Reels" if post.get("productType") == "clips"
                else "Карусель" if post.get("type") == "Sidecar"
                else "Видео" if post.get("type") == "Video" else "Фото")
        fmt.setdefault(name, []).append(post)
    for name, group_posts in sorted(fmt.items(), key=lambda x: -len(x[1])):
        rows.append({"id": name, "name": name, "kind": "format",
                     "count": len(group_posts), **M(group_posts)})

    return {"available": True, "total": len(items), "followers": followers,
            "scope": p.scope_caveat(("C",)), "rows": rows,
            "intro": "Вовлечённость — сумма реакций и комментариев, делённая "
                     "на число подписчиков. Знаменатель один для всех типов, "
                     "поэтому их можно сравнивать между собой.",
            "note": "Диапазон показывает разброс внутри типа: широкий разброс "
                    "означает, что результат зависит не от формата. Разница "
                    "между типами не доказывает, что один работает лучше — "
                    "на такой выборке значимость не проверяется."}


#: Пять строк архитектуры прогрева для ленты — в том же порядке, что
#: в актуальных. Эксперт и личность — порознь (подтип expert).
FEED_WARM = (("niche", "Ниша и проблема"), ("expert", "Эксперт"),
             ("personality", "Личность"), ("product", "Продукт"),
             ("objection", "Возражения"))


def post_warmups(item: dict) -> tuple[list[str], bool]:
    """На что прогревает публикация: ключи из FEED_WARM.

    Описание бесплатного материала прогревом на продукт не считается:
    лид-магнит — не продукт (решение Ланы, 26.10.2026). Такие места
    возвращаются вторым значением, чтобы сказать о них, а не прятать."""
    keys, lm_only = [], False
    for w in item.get("warmups") or []:
        if not isinstance(w, dict):
            w = {"type": w}
        t = w.get("type") or ""
        if t == "expert" and w.get("subtype") == "personality":
            t = "personality"
        if t == "product" and w.get("target") == "lead_magnet":
            lm_only = True
            continue
        if t in dict(FEED_WARM) and t not in keys:
            keys.append(t)
    order = [k for k, _ in FEED_WARM]
    return sorted(keys, key=order.index), lm_only


def feed_warmups(sig: dict, p: Passport) -> dict[str, Any]:
    """Сводка по ленте: сколько публикаций прогревают каждую строку.
    Актуальные сюда не входят — у них свой пункт 5.4."""
    items = _uniq_items(sig, p)
    if not items:
        return {"available": False}
    names = dict(FEED_WARM)
    counts = {k: 0 for k in names}
    none = lm_only = 0
    for it in items.values():
        keys, lm = post_warmups(it)
        for k in keys:
            counts[k] += 1
        none += not keys
        lm_only += lm and not any(k == "product" for k in keys)
    total = len(items)
    rows = [{"key": k, "name": names[k], "count": counts[k],
             "share": round(100 * counts[k] / total, 1)} for k in names]
    missing = [r["name"].lower() for r in rows if not r["count"]]
    return {
        "available": True, "total": total, "rows": rows, "none": none,
        "lm_only": lm_only,
        "summary": (f"Из {total} публикаций ленты: "
                    + ", ".join(f"{r['name'].lower()} — {r['count']}"
                                for r in rows) + "."
                    + (f" Не прогревают ни одну строку: {none}." if none else "")
                    + (f" Без единой публикации: {', '.join(missing)}."
                       if missing else "")),
        "note": "Одна публикация может прогревать несколько строк, поэтому "
                "сумма больше числа публикаций. Описание бесплатного "
                "материала прогревом на продукт не считается"
                + (f" — таких публикаций {lm_only}." if lm_only else "."),
    }


def lines(sig: dict, ctx: dict, p: Passport,
          declared: list[dict] | None = None) -> dict[str, Any]:
    """Тематические линии: доля, вовлечённость, лид-магниты и призывы.

    Линия — это тема, а не формат: «лид-магниты» линией не являются, потому
    что материал с лид-магнитом всё равно о чём-то рассказывает. Поэтому
    лид-магнит и призыв считаются **долей внутри линии**, а не отдельной
    линией: так видно, какие темы зовут к действию, а какие просто читаются.

    Связь с предложением показывается как факт, а не как требование: часть
    линий и не должна вести к продаже, иначе блог превращается в витрину.
    """
    items = _uniq_items(sig, p)
    if not items:
        return {"available": False,
                "reason": "Материалы к линиям в этом разборе "
                          "не привязывались."}
    posts = _index(ctx, p)
    followers = (ctx.get("profile") or {}).get("followersCount")
    declared = declared or []
    desc = {(d.get("name") or ""): d.get("description") or "" for d in declared}

    by: dict[str, list[str]] = {}
    for sid, it in items.items():
        by.setdefault((it.get("line") or "").strip(), []).append(sid)
    unassigned = len(by.pop("", []))

    def share(n: int, total: int) -> float | None:
        return round(100 * n / total, 1) if total else None

    def excerpt(sid: str) -> str:
        """О чём материал.

        Озвучка идёт первой, а подпись второй. У блога, где почти всё —
        Reels, подписи сплошь призывы «по ссылке в шапке»: список линии
        из таких выдержек повторяет один и тот же призыв и о содержании
        не говорит ничего. Смысл материала звучит голосом.
        """
        u = p.units.get(sid)
        if not u:
            return ""
        speech = " ".join(" ".join(seg.get("text", "")
                                   for seg in (u.transcript or [])).split())
        if speech:
            return speech[:220]
        parts = [" ".join((u.text or "").split()),
                 " ".join((u.ocr or "").split())]
        return " · ".join(x for x in parts if x)[:220]

    rows = []
    for name, sids in by.items():
        group = [posts[s] for s in sids if s in posts]
        dates = sorted((p.units[s].published_at or "")[:10] for s in sids
                       if p.units[s].published_at)
        lm = [s for s in sids if items[s].get("lead_magnet")]
        linked = [s for s in sids if items[s].get("related_to_offer")]
        pw = {s: post_warmups(items[s])[0] for s in sids}
        # На что прогревает линия: доля её публикаций по каждой строке.
        warm = [{"name": nm, "count": n,
                 "share": share(n, len(sids))}
                for k, nm in FEED_WARM
                for n in [sum(k in pw[s] for s in sids)] if n]
        rows.append({
            "name": name,
            "description": desc.get(name, ""),
            "count": len(sids),
            "share": share(len(sids), len(items)),
            # Призыв и лид-магнит в отчёте — одно: показываем лид-магнит.
            "lead_magnet": len(lm),
            "lead_magnet_share": share(len(lm), len(sids)),
            "linked": len(linked),
            "warmups": warm,
            "first": dates[0] if dates else "",
            "last": dates[-1] if dates else "",
            # Материалы линии — чтобы можно было проверить разметку глазами,
            # а не верить доле на слово.
            "items": sorted(
                [{"id": sid,
                  "date": (p.units[sid].published_at or "")[:10],
                  "url": p.units[sid].permalink or "",
                  "text": excerpt(sid),
                  "lm": bool(items[sid].get("lead_magnet")),
                  "warm": [dict(FEED_WARM)[k] for k in pw[sid]],
                  "linked": bool(items[sid].get("related_to_offer")),
                  "er": _er(posts[sid], followers) if sid in posts else None}
                 for sid in sids],
                key=lambda x: x["date"], reverse=True),
            **_metrics(group, followers),
        })
    rows.sort(key=lambda r: -r["count"])

    all_dates = sorted((u.published_at or "")[:10] for u in p.units.values()
                       if u.source_type == "C" and u.published_at)
    period = ""
    if all_dates:
        period = (f"с {_ru_date(all_dates[0])} по {_ru_date(all_dates[-1])}"
                  if all_dates[0] != all_dates[-1] else _ru_date(all_dates[0]))

    with_lm = sum(r["lead_magnet"] for r in rows)

    summary = (f"{len(items)} материалов распределились по {len(rows)} "
               f"{'линии' if len(rows) == 1 else 'линиям'}. "
               f"Лид-магнит есть в {share(with_lm, len(items))}% материалов.")
    if unassigned:
        summary += f" Ещё {unassigned} материалов ни к одной линии не отнесены."

    # Разница между собранным и разобранным объясняется, а не замалчивается:
    # «29 материалов» рядом с «30 собрано» читается как потеря.
    collected = sum(1 for u in p.units.values() if u.source_type == "C")
    dropped = collected - len(items)

    return {
        "available": True, "total": len(items), "unassigned": unassigned,
        "collected": collected, "dropped": dropped,
        "dropped_why": (f"{dropped} исключено как повтор или часть другой "
                        f"публикации" if dropped else ""),
        "period": period, "sample": len(all_dates),
        "scope": p.scope_caveat(("C",)), "rows": rows, "summary": summary,
        "intro": "Линия блога — повторяющаяся тема, к которой автор "
                 "возвращается раз за разом. Линии показывают, о чём блог "
                 "на самом деле, а не о чём он заявлен, и какие темы зовут "
                 "читателя к действию.",
        "note": "Доли считаются по разобранной выборке, а не по всей истории "
                "аккаунта. Не каждая линия обязана вести к продукту: "
                "часть тем держит внимание, а не продаёт.",
    }


_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля",
           "августа", "сентября", "октября", "ноября", "декабря")


def _ru_date(iso: str) -> str:
    try:
        y, m, d = iso.split("-")
        return f"{int(d)} {_MONTHS[int(m) - 1]} {y}"
    except (ValueError, IndexError):
        return iso
