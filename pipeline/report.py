#!/usr/bin/env python3
"""
Приоритизация и форматы выдачи. Раздел 5 спеки.

Балл описывает состояние, приоритеты — порядок действий. Это разные вещи,
и считаются они по разным правилам:

    приоритет = (2 − балл) × вес_блока × множитель_трудозатрат × уверенность

Отдельно — слот корневой причины, который считается **без множителя
трудозатрат**. Иначе формула всегда выносит наверх то, что чинится за час,
а фундамент уезжает вниз именно потому, что дорогой (спека, 5.4).
"""
from __future__ import annotations

import html
import json
from datetime import datetime, timezone

from .facts import Finding

# Матрица весов по архетипам, раздел 3.5 спеки.
WEIGHTS = {
    "expert_service":  {1: 1.0, 2: 1.2, 3: 1.5, 4: 1.5, 5: 1.0,
                        6: 1.4, 7: 1.2, 8: 0.9, 9: 0.7, 10: 1.5},
    "program_launch":  {1: 1.0, 2: 1.3, 3: 1.4, 4: 1.4, 5: 1.2,
                        6: 1.5, 7: 1.2, 8: 1.4, 9: 0.8, 10: 1.5},
    "digital_catalog": {1: 1.2, 2: 0.9, 3: 1.6, 4: 1.8, 5: 1.3,
                        6: 0.9, 7: 1.2, 8: 0.7, 9: 1.1, 10: 1.6},
    "subscription":    {1: 1.0, 2: 1.1, 3: 1.4, 4: 1.5, 5: 1.0,
                        6: 1.1, 7: 1.4, 8: 0.9, 9: 0.8, 10: 1.4},
}
EFFORT = {"low": 1.5, "medium": 1.0, "high": 0.6}
EFFORT_RU = {"low": "до часа", "medium": "до недели", "high": "недели"}

# Критерии, провал которых делает работу над остальными бессмысленной.
ROOT_CAUSE_IDS = ("1.1", "2.1", "2.5", "10.1", "10.2")

BLOCKS = {1: "ЦА и смыслы", 2: "Позиционирование", 3: "Шапка профиля",
          4: "Ссылка и воронка", 5: "Актуальные", 6: "Кейсы и доверие",
          7: "Контент", 8: "Прогрев", 9: "Визуальная упаковка",
          10: "Продажная ясность"}

BANDS = ((30, "Страница не продаёт: нет ясности, доверия или воронки"),
         (55, "Есть база, но смыслы и упаковка слабые"),
         (75, "Страница рабочая, но есть потери в доверии, CTA или контенте"),
         (90, "Хорошая упаковка, можно усиливать конверсию"),
         (101, "Сильная маркетинговая страница"))

ARTIFACTS = {
    "bio_variants": "три варианта шапки на вашей нише и цифрах",
    "link_structure": "структура ссылки: приоритетное действие и порядок остальных",
    "highlight_frame": "каркас продуктового актуального: для кого, результат, этапы, цена, призыв",
    "case_template": "шаблон кейса и разбор одного вашего поста по нему",
    "post_topics": "пять тем постов под незакрытые возражения",
    "product_description": "переписанное описание продукта",
    "engagement_plan": "план вовлечения",
}


def diagnosis(pct: float) -> str:
    for edge, text in BANDS:
        if pct <= edge:
            return text
    return BANDS[-1][1]


def totals(findings: list[Finding]) -> tuple[int, int, float, int]:
    scored = [f for f in findings if f.status == "scored"]
    got = sum(f.score or 0 for f in scored)
    mx = len(scored) * 2
    return got, mx, (got / mx * 100 if mx else 0.0), len(findings) - len(scored)


def by_block(findings: list[Finding]) -> dict[int, list[Finding]]:
    out: dict[int, list[Finding]] = {}
    for f in findings:
        out.setdefault(f.block, []).append(f)
    return dict(sorted(out.items()))


def prioritize(findings: list[Finding], archetype: str = "expert_service"
               ) -> tuple[list[tuple[Finding, float]], Finding | None]:
    """Возвращает топ-3 задач и корневую причину (или None)."""
    w = WEIGHTS.get(archetype, WEIGHTS["expert_service"])
    ranked = []
    for f in findings:
        if f.status != "scored" or f.score is None or f.score >= 2:
            continue
        if f.confidence < 0.6:          # спека 1.6: в топ не попадают никогда
            continue
        eff = EFFORT.get((f.fix or {}).get("effort", "medium"), 1.0)
        ranked.append((f, (2 - f.score) * w.get(f.block, 1.0) * eff * f.confidence))
    ranked.sort(key=lambda x: -x[1])

    root = None
    cands = [f for f in findings
             if f.id in ROOT_CAUSE_IDS and f.status == "scored"
             and f.score is not None and f.score <= 1 and f.confidence >= 0.6]
    if cands:
        root = max(cands, key=lambda f: (2 - f.score) * w.get(f.block, 1.0) * f.confidence)

    top = [x for x in ranked if x[0] is not root][:3]
    return top, root


# ────────────────────────────────  Markdown  ─────────────────────────────────

def to_markdown(ctx: dict, findings: list[Finding],
                archetype: str = "expert_service") -> str:
    got, mx, pct, skipped = totals(findings)
    top, root = prioritize(findings, archetype)
    p = ctx.get("profile") or {}
    L = [f"# Аудит @{ctx.get('username','')}",
         "",
         f"**{got} из {mx} — {pct:.0f}%**  ·  {diagnosis(pct)}",
         "",
         f"{p.get('fullName') or '—'}  ·  {p.get('followersCount') or '—'} подписчиков"
         f"  ·  {p.get('postsCount') or '—'} публикаций",
         f"Оценено критериев: {len(findings)-skipped}, не оценено: {skipped}",
         ""]

    if root:
        L += ["## Корневая причина", "",
              f"**{root.title}** — {root.rationale}", "",
              "Чинится не за вечер. Но пока это так, задачи ниже дадут меньше, "
              "чем могли бы.", ""]

    if top:
        L += ["## Что делать в первую очередь", ""]
        for i, (f, _) in enumerate(top, 1):
            eff = EFFORT_RU.get((f.fix or {}).get("effort", "medium"), "")
            art = ARTIFACTS.get((f.fix or {}).get("artifact", ""), "")
            L.append(f"**{i}. {f.title}** — {eff}")
            L.append(f"   {f.rationale}")
            if art:
                L.append(f"   Материал: {art}")
            L.append("")

    L += ["## По блокам", "", "| Блок | Балл | |", "|---|---|---|"]
    for b, items in by_block(findings).items():
        sc = [f for f in items if f.status == "scored"]
        if not sc:
            L.append(f"| {b}. {BLOCKS[b]} | — | не оценивался |")
            continue
        s, m = sum(f.score for f in sc), len(sc) * 2
        bar = "█" * round(s / m * 10) + "░" * (10 - round(s / m * 10))
        L.append(f"| {b}. {BLOCKS[b]} | {s}/{m} | `{bar}` |")
    L.append("")

    L += ["## Полный разбор", ""]
    for b, items in by_block(findings).items():
        scored = [f for f in items if f.status == "scored"]
        if not scored:
            continue
        L.append(f"### {b}. {BLOCKS[b]}")
        L.append("")
        for f in scored:
            mark = {0: "✗", 1: "~", 2: "✓"}[f.score]
            src = {"fact": "факт", "judgement": "оценка"}.get(f.source, f.source)
            warn = "  ⚠ низкая уверенность" if f.confidence < 0.7 else ""
            L.append(f"- **{mark} {f.id} {f.title}** ({src}){warn}")
            L.append(f"  {f.rationale}")
        L.append("")

    nf = [f for f in findings if f.status != "scored"]
    if nf:
        L += ["## Не оценивалось", ""]
        for f in nf:
            L.append(f"- **{f.id} {f.title}** — {f.rationale}")
        L.append("")

    L += ["---", "",
          f"Архетип принят как `{archetype}` — паспорт блога не заполнен, "
          "веса приоритизации взяты по умолчанию.",
          f"Собрано {ctx.get('collected_at') or '—'}, "
          f"отчёт {datetime.now(timezone.utc).strftime('%d.%m.%Y')}."]
    return "\n".join(L)


# ──────────────────────────────────  HTML  ───────────────────────────────────

_CSS = """
:root{--bg:#fbfaf8;--fg:#1c1a17;--mut:#6b6761;--line:#e4e0d9;--card:#fff;
--ok:#2f7d4f;--mid:#b8832a;--bad:#b4442e;--acc:#1c1a17}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){
--bg:#14130f;--fg:#ece8e1;--mut:#9a948b;--line:#2c2a25;--card:#1b1a16;
--ok:#6fbf8c;--mid:#d6a84a;--bad:#e2806a;--acc:#ece8e1}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 -apple-system,
BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
.wrap{max-width:780px;margin:0 auto;padding:48px 16px 80px}
h1{font-size:28px;margin:0 0 4px;letter-spacing:-.01em}
h2{font-size:19px;margin:44px 0 14px;letter-spacing:-.01em}
h3{font-size:15px;margin:26px 0 8px;color:var(--mut);font-weight:600;
text-transform:uppercase;letter-spacing:.06em}
.sub{color:var(--mut);margin:0 0 28px;font-size:14px}
.score{display:flex;align-items:baseline;gap:14px;flex-wrap:wrap;
padding:22px 24px;background:var(--card);border:1px solid var(--line);
border-radius:14px;margin-bottom:8px}
.num{font-size:42px;font-weight:650;letter-spacing:-.03em;line-height:1}
.diag{color:var(--mut);font-size:15px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:18px 20px;margin-bottom:10px}
.root{border-left:3px solid var(--bad)}
.task{display:flex;gap:14px}
.n{font-size:13px;color:var(--mut);font-weight:600;min-width:18px;padding-top:2px}
.t{font-weight:600;margin-bottom:4px}
.meta{font-size:12px;color:var(--mut);text-transform:uppercase;
letter-spacing:.05em;margin-bottom:6px}
.why{color:var(--mut);font-size:14px}
.art{margin-top:8px;font-size:13px;padding-top:8px;border-top:1px solid var(--line)}
table{width:100%;border-collapse:collapse;font-size:14px}
td{padding:9px 0;border-bottom:1px solid var(--line);vertical-align:middle}
td.v{text-align:right;color:var(--mut);white-space:nowrap;font-variant-numeric:tabular-nums}
.bar{display:inline-block;width:92px;height:6px;border-radius:3px;
background:var(--line);overflow:hidden;margin-left:10px;vertical-align:middle}
.bar i{display:block;height:100%;border-radius:3px}
.crit{padding:11px 0;border-bottom:1px solid var(--line);font-size:14px}
.crit:last-child{border-bottom:0}
.m{display:inline-block;width:17px;font-weight:700}
.ok{color:var(--ok)}.mid{color:var(--mid)}.bad{color:var(--bad)}
.tag{font-size:11px;color:var(--mut);border:1px solid var(--line);
border-radius:4px;padding:1px 6px;margin-left:7px;text-transform:uppercase;
letter-spacing:.04em}
.foot{margin-top:52px;padding-top:18px;border-top:1px solid var(--line);
color:var(--mut);font-size:13px}
"""


def _bar_color(ratio: float) -> str:
    return "var(--ok)" if ratio >= .75 else "var(--mid)" if ratio >= .4 else "var(--bad)"


def to_html(ctx: dict, findings: list[Finding],
            archetype: str = "expert_service") -> str:
    e = html.escape
    got, mx, pct, skipped = totals(findings)
    top, root = prioritize(findings, archetype)
    p = ctx.get("profile") or {}
    u = ctx.get("username", "")

    out = [f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Аудит @{e(u)}</title><style>{_CSS}</style></head><body><div class="wrap">
<h1>@{e(u)}</h1>
<p class="sub">{e(str(p.get('fullName') or '—'))} · {p.get('followersCount') or '—'} подписчиков
 · {p.get('postsCount') or '—'} публикаций</p>
<div class="score"><span class="num">{pct:.0f}%</span>
<span class="diag">{got} из {mx} · {e(diagnosis(pct))}</span></div>
<p class="sub">Оценено {len(findings)-skipped} критериев, не оценено {skipped}.</p>"""]

    if root:
        out.append(f"""<h2>Корневая причина</h2>
<div class="card root"><div class="t">{e(root.title)}</div>
<div class="why">{e(root.rationale)}</div>
<div class="art">Чинится не за вечер. Но пока это так, задачи ниже дадут
меньше, чем могли бы.</div></div>""")

    if top:
        out.append("<h2>Что делать в первую очередь</h2>")
        for i, (f, _) in enumerate(top, 1):
            eff = EFFORT_RU.get((f.fix or {}).get("effort", "medium"), "")
            art = ARTIFACTS.get((f.fix or {}).get("artifact", ""), "")
            out.append(f"""<div class="card task"><div class="n">{i}</div><div>
<div class="meta">{e(eff)} · блок {f.block}</div>
<div class="t">{e(f.title)}</div><div class="why">{e(f.rationale)}</div>
{f'<div class="art">Материал: {e(art)}</div>' if art else ''}</div></div>""")

    out.append("<h2>По блокам</h2><table>")
    for b, items in by_block(findings).items():
        sc = [f for f in items if f.status == "scored"]
        if not sc:
            out.append(f'<tr><td>{b}. {e(BLOCKS[b])}</td>'
                       f'<td class="v">не оценивался</td></tr>')
            continue
        s, m = sum(f.score for f in sc), len(sc) * 2
        r = s / m
        out.append(f'<tr><td>{b}. {e(BLOCKS[b])}</td><td class="v">{s}/{m}'
                   f'<span class="bar"><i style="width:{r*100:.0f}%;'
                   f'background:{_bar_color(r)}"></i></span></td></tr>')
    out.append("</table>")

    out.append("<h2>Полный разбор</h2>")
    for b, items in by_block(findings).items():
        sc = [f for f in items if f.status == "scored"]
        if not sc:
            continue
        out.append(f"<h3>{b}. {e(BLOCKS[b])}</h3>")
        for f in sc:
            cls, mark = [("bad", "✗"), ("mid", "~"), ("ok", "✓")][f.score]
            src = {"fact": "факт", "judgement": "оценка"}.get(f.source, f.source)
            warn = '<span class="tag">низкая уверенность</span>' if f.confidence < .7 else ""
            out.append(f"""<div class="crit"><span class="m {cls}">{mark}</span>
<b>{e(f.title)}</b><span class="tag">{e(src)}</span>{warn}
<div class="why">{e(f.rationale)}</div></div>""")

    nf = [f for f in findings if f.status != "scored"]
    if nf:
        out.append("<h2>Не оценивалось</h2>")
        for f in nf:
            out.append(f'<div class="crit"><b>{e(f.id)} {e(f.title)}</b>'
                       f'<div class="why">{e(f.rationale)}</div></div>')

    out.append(f"""<div class="foot">Архетип принят как <code>{e(archetype)}</code>:
паспорт блога не заполнен, веса приоритизации взяты по умолчанию.<br>
Собрано {e(str(ctx.get('collected_at') or '—'))},
отчёт {datetime.now(timezone.utc).strftime('%d.%m.%Y')}.</div>
</div></body></html>""")
    return "".join(out)


def to_json(ctx: dict, findings: list[Finding],
            archetype: str = "expert_service") -> str:
    got, mx, pct, skipped = totals(findings)
    top, root = prioritize(findings, archetype)
    return json.dumps({
        "username": ctx.get("username"),
        "collected_at": ctx.get("collected_at"),
        "archetype": archetype,
        "score": {"got": got, "max": mx, "pct": round(pct, 1),
                  "diagnosis": diagnosis(pct), "not_assessed": skipped},
        "root_cause": root.as_dict() if root else None,
        "top": [f.as_dict() for f, _ in top],
        "findings": [f.as_dict() for f in findings],
    }, ensure_ascii=False, indent=2)
