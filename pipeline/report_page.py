#!/usr/bin/env python3
"""
Отчёт одной страницей. Мобильный приоритет, самодостаточный HTML.

Порядок разделов — из ТЗ: сначала понимание, потом числа.

    1. Как мы поняли блог      кто, кому, о чём
    2. Сюжетные линии          структура ленты
    3. Что продаётся           предложения с основаниями
    4. Чего не хватает         поля с основанием unknown
    5. Проверка по чек-листу   критерии со статусами
    6. Границы проверки        что не смотрели и почему

Пользователь сначала видит, правильно ли его поняли, и только потом оценку.
Понял неверно — дальше читать незачем.
"""
from __future__ import annotations

import html
from datetime import datetime, timezone

BASIS_RU = {"stated": "заявлено", "inferred": "вывод", "unknown": "не определено"}
BLOCKS = {1: "ЦА и основные идеи", 2: "Позиционирование", 3: "Шапка профиля",
          4: "Ссылка и воронка", 5: "Актуальные", 6: "Кейсы и доверие",
          7: "Контент", 8: "Прогрев", 10: "Продажная ясность"}

CSS = """
:root{
  --bg:#fcfbf9;--card:#fff;--fg:#17150f;--mut:#75706a;--line:#e7e3db;
  --ok:#2e7d50;--mid:#b07c21;--bad:#b23f2b;--unk:#8b8681;
  --accent:#17150f;--chip:#f2efe9;
}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){
  --bg:#121110;--card:#1a1816;--fg:#efebe4;--mut:#9b958c;
  --line:#2b2824;--ok:#6cbf8b;--mid:#d9ab51;--bad:#e08168;--unk:#8b8681;
  --accent:#efebe4;--chip:#232120;
}}
*{box-sizing:border-box;-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);
  font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:680px;margin:0 auto;padding:28px 16px 72px}
header{margin-bottom:26px}
h1{font-size:26px;line-height:1.15;margin:0 0 6px;letter-spacing:-.02em}
.who{color:var(--mut);font-size:15px;margin:0}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.09em;color:var(--mut);
  margin:38px 0 12px;font-weight:600}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;
  padding:16px 18px;margin-bottom:10px}
.lead{font-size:17px;line-height:1.5;margin:0 0 10px}
.q{color:var(--mut);font-size:14px;font-style:italic;margin:8px 0 0;
  padding-left:11px;border-left:2px solid var(--line)}
.chip{display:inline-block;font-size:11px;letter-spacing:.04em;text-transform:uppercase;
  background:var(--chip);color:var(--mut);border-radius:20px;padding:3px 9px;
  margin-right:6px;white-space:nowrap}
.chip.unk{color:var(--bad)}
.kv{display:flex;gap:10px;padding:9px 0;border-bottom:1px solid var(--line);
  font-size:15px;align-items:baseline}
.kv:last-child{border-bottom:0}
.kv b{min-width:84px;flex:0 0 84px;color:var(--mut);font-weight:500;font-size:13px}
.line{margin-bottom:13px}
.line .top{display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.line .nm{font-weight:600;font-size:15px}
.line .pc{color:var(--mut);font-size:13px;font-variant-numeric:tabular-nums}
.line .ds{color:var(--mut);font-size:14px;margin-top:2px}
.track{height:7px;background:var(--line);border-radius:4px;margin-top:7px;overflow:hidden}
.track i{display:block;height:100%;background:var(--accent);opacity:.8;border-radius:4px}
.offer .nm{font-size:17px;font-weight:650;margin-bottom:9px}
.crit{padding:13px 0;border-bottom:1px solid var(--line)}
.crit:last-child{border-bottom:0}
.crit .hd{display:flex;gap:9px;align-items:baseline}
.m{flex:0 0 auto;font-weight:700;font-size:15px}
.ok{color:var(--ok)}.mid{color:var(--mid)}.bad{color:var(--bad)}.unk{color:var(--unk)}
.crit .tt{font-weight:600;font-size:15px}
.crit .rs{color:var(--mut);font-size:14px;margin-top:5px;padding-left:24px}
.crit .why{color:var(--fg);opacity:.85}
.crit .act{margin:8px 0 2px 24px;padding:9px 12px;background:var(--chip);
  border-radius:9px;font-size:14px;line-height:1.45}
.crit .act::before{content:"Что сделать: ";color:var(--mut);font-size:12px;
  text-transform:uppercase;letter-spacing:.05em;display:block;margin-bottom:3px}
.blk{margin:22px 0 6px;font-size:14px;font-weight:650}
.warn{background:var(--chip);border-radius:12px;padding:14px 16px;font-size:14px;
  color:var(--mut);margin-bottom:10px}
.foot{margin-top:46px;padding-top:16px;border-top:1px solid var(--line);
  color:var(--mut);font-size:12.5px;line-height:1.5}
ul{margin:6px 0 0;padding-left:20px;font-size:14.5px}
li{margin-bottom:5px}
@media(max-width:420px){.wrap{padding:20px 13px 60px}h1{font-size:23px}
  .kv{flex-direction:column;gap:2px}.kv b{flex:none}}
"""


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _basis_chip(d: dict) -> str:
    b = (d or {}).get("basis", "unknown")
    cls = " unk" if b == "unknown" else ""
    return f'<span class="chip{cls}">{BASIS_RU.get(b, b)}</span>'


def _field_card(label: str, d: dict) -> str:
    d = d or {}
    val = d.get("value") or "не определено"
    q = (d.get("quote") or "").strip()
    return (f'<div class="card"><div class="chip">{_e(label)}</div>'
            f'{_basis_chip(d)}<p class="lead" style="margin-top:9px">{_e(val)}</p>'
            + (f'<p class="q">{_e(q)}</p>' if q else "") + "</div>")


def render(ctx: dict, page: dict, findings: list | None = None,
           applicability: dict | None = None) -> str:
    p = ctx.get("profile") or {}
    u = ctx.get("username", "")
    findings = findings or []
    applicability = applicability or {}

    H = [f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Разбор @{_e(u)}</title><style>{CSS}</style></head><body><div class="wrap">
<header><h1>@{_e(u)}</h1>
<p class="who">{_e(p.get('fullName') or '')} · {p.get('followersCount') or '—'} подписчиков
 · {p.get('postsCount') or '—'} публикаций</p></header>"""]

    # 1. понимание
    H.append("<h2>Как мы поняли ваш блог</h2>")
    H.append(_field_card("Кто это", page.get("author")))
    H.append(_field_card("Ниша", page.get("niche")))
    H.append(_field_card("Кому адресован", page.get("audience")))

    tasks = page.get("audience_tasks") or []
    if tasks:
        H.append('<div class="card"><div class="chip">Задачи аудитории</div><ul>')
        for t in tasks:
            H.append(f"<li>{_e((t or {}).get('value'))}</li>")
        H.append("</ul></div>")

    # 2. сюжетные линии
    lines = page.get("story_lines") or []
    if lines:
        H.append("<h2>О чём блог</h2><div class='card'>")
        for s in sorted(lines, key=lambda x: -(x.get("share_pct") or 0)):
            pc = max(0, min(100, int(s.get("share_pct") or 0)))
            H.append(f"""<div class="line"><div class="top">
<span class="nm">{_e(s.get('name'))}</span><span class="pc">{pc}%</span></div>
<div class="ds">{_e(s.get('description'))}</div>
<div class="track"><i style="width:{pc}%"></i></div></div>""")
        H.append("</div>")

    # 3. предложения
    offers = page.get("offers") or []
    H.append("<h2>Что продаётся</h2>")
    if page.get("no_offer_found") or not offers:
        H.append('<div class="warn">В доступных материалах коммерческое '
                 'предложение не обозначено. Это не значит, что вы не продаёте — '
                 'значит, по профилю этого не видно.</div>')
    for o in offers:
        H.append(f'<div class="card offer"><div class="nm">{_e(o.get("name"))}</div>'
                 f'<div class="chip">{_e(o.get("product_type"))}</div>')
        for key, lab in (("benefit", "Польза"), ("format", "Формат"),
                         ("price", "Цена"), ("target_action", "Действие")):
            d = o.get(key) or {}
            v = d.get("value") or "не определено"
            H.append(f'<div class="kv"><b>{lab}</b><span>{_e(v)} '
                     f'{_basis_chip(d)}</span></div>')
        H.append("</div>")

    # 4. чего не хватает
    unknown = []
    for key, lab in (("author", "кто автор"), ("niche", "ниша"),
                     ("audience", "кому адресован блог")):
        if (page.get(key) or {}).get("basis") == "unknown":
            unknown.append(lab)
    for o in offers:
        for key, lab in (("benefit", "польза"), ("format", "формат"),
                         ("price", "цена"), ("target_action", "целевое действие")):
            if (o.get(key) or {}).get("basis") == "unknown":
                unknown.append(f"{lab} — {o.get('name')}")
    if unknown:
        H.append("<h2>Чего не видно в профиле</h2><div class='card'><ul>")
        for x in unknown:
            H.append(f"<li>{_e(x)}</li>")
        H.append("</ul></div>")

    # 5. критерии
    scored = [f for f in findings if getattr(f, "status", "") == "scored"]
    if findings:
        H.append("<h2>Проверка по чек-листу</h2>")
        cur = None
        for f in sorted(findings, key=lambda x: [int(i) for i in x.id.split(".")]):
            b = f.block
            if b != cur:
                cur = b
                H.append(f'<div class="blk">{b}. {_e(BLOCKS.get(b, b))}</div>')
            if f.status != "scored":
                cls, mark = "unk", "—"
            else:
                cls, mark = [("bad", "✗"), ("mid", "~"), ("ok", "✓")][f.score]
            obs = getattr(f, "observation", "") or f.rationale
            why = getattr(f, "why", "")
            act = getattr(f, "action", "")
            H.append(f'<div class="crit"><div class="hd"><span class="m {cls}">{mark}</span>'
                     f'<span class="tt">{_e(f.title)}</span></div>'
                     f'<div class="rs">{_e(obs)}</div>'
                     + (f'<div class="rs why">{_e(why)}</div>' if why else "")
                     + (f'<div class="act">{_e(act)}</div>' if act else "")
                     + '</div>')

    # 6. границы
    H.append("<h2>Границы проверки</h2><div class='card'><ul>"
             "<li>Анализ только по Instagram. Внешние сайты, страницы оплаты и "
             "мессенджеры не открывались — видимая ссылка не доказывает, что "
             "страница работает и содержит обещанное.</li>"
             "<li>Выводы ограничены разобранной выборкой, а не всей историей "
             "аккаунта.</li>"
             "<li>Наличие заявления подтверждается, его истинность — нет. "
             "«В био указан опыт 10 лет» не равно «подтверждён опыт 10 лет».</li>"
             "</ul></div>")

    if page.get("notes"):
        H.append(f'<div class="warn">{_e(page["notes"])}</div>')

    H.append(f"""<div class="foot">
Собрано {_e((ctx.get('collected_at') or '')[:10])} ·
разбор {datetime.now(timezone.utc).strftime('%d.%m.%Y')}<br>
Оценивается содержание доступных материалов. Это не измерение продаж,
конверсии или доверия аудитории и не прогноз.</div>
</div></body></html>""")
    return "".join(H)
