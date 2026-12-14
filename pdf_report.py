#!/usr/bin/env python3
"""PDF-версия отчёта: те же данные, что в app.html, свёрстанные для печати.

    python3 pdf_report.py <ник | путь к app.html> [out.pdf]

Берёт объект D из собранного app.html, строит A4-документ и печатает его
через Chrome без окна. Продающих блоков («Следующий шаг», CustDev) в PDF
нет — это документ, а не витрина (Лана, 29.10.2026).
"""
from __future__ import annotations

import html
import re
import json
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря")
TONE = {"passed": "ok", "partial": "warn", "failed": "bad"}


def e(x) -> str:
    return html.escape(str(x or ""))


def load(arg: str) -> dict:
    p = Path(arg)
    if not p.exists():
        p = ROOT / "data" / arg.lstrip("@") / "app.html"
    s = p.read_text(encoding="utf-8")
    i = s.index("const D = ") + len("const D = ")
    return json.JSONDecoder().raw_decode(s[i:])[0]


def ru_date(iso: str) -> str:
    try:
        d = date.fromisoformat(iso[:10])
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    except ValueError:
        return iso


def pill(c: dict) -> str:
    tone = TONE.get(c.get("status"), "na")
    return f'<span class="pill {tone}">{e(c.get("label"))}</span>'


def crit_row(c: dict) -> str:
    ev = [x for x in c.get("evidence") or [] if x.get("quote")][:2]
    quotes = "".join(f'<div class="q">«{e(x["quote"][:220])}»</div>' for x in ev)
    return f"""<div class="crit">
      <div class="ch">{pill(c)}<b>{e(c.get("title"))}</b></div>
      <p>{e(c.get("text"))}</p>{quotes}</div>"""


def section_elements(D: dict) -> str:
    out = []
    for el in D["elements"]:
        crits = list(el.get("criteria") or [])
        for g in el.get("groups") or []:
            crits += g.get("criteria") or []
        body = "".join(crit_row(c) for c in crits)
        for pr in el.get("products") or []:
            facts = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>"
                            for k, v in pr.get("facts") or [])
            checks = "".join(crit_row(c) for c in pr.get("checks") or [])
            body += f"""<div class="product"><div class="ch">{pill(pr)}
              <b>{e(pr.get("name"))}</b></div>
              <table class="facts">{facts}</table>{checks}</div>"""
        out.append(f"""<section class="el">
          <h3>{e(el["name"])} <span class="about">{e(el.get("about"))}</span></h3>
          {body}</section>""")
    return "".join(out)


def section_fixes(D: dict) -> str:
    rows = []
    for i, f in enumerate(D.get("fixes") or [], 1):
        tone = "bad" if f.get("priority") == "Важно" else "warn"
        where = ", ".join(f.get("where") or [])
        rows.append(f"""<div class="fix">
          <div class="num">{i}</div>
          <div class="fb">
            <div class="ch"><b>{e(f["title"])}</b>
              <span class="pill {tone}">{e(f.get("priority"))}</span></div>
            {f'<div class="where">Где: {e(where)}</div>' if where else ""}
            <dl>
              <dt>Сейчас</dt><dd>{e(f.get("found"))}</dd>
              <dt>Как должно быть</dt><dd>{e(f.get("add"))}</dd>
              <dt>Зачем</dt><dd>{e(f.get("why"))}</dd>
            </dl></div></div>""")
    return "".join(rows)


def section_audience(D: dict) -> str:
    A = D.get("audience")
    if not A:
        return ""
    tasks = "".join(f'<li>{e(t["text"])}{" <i>(обобщённо)</i>" if t.get("generic") else ""}</li>'
                    for t in A.get("tasks") or [])
    return f"""<section class="page-break"><h2>Аудитория и её потребности</h2>
      <p class="muted">Вывод по тому, что транслирует блог, — не исследование самой аудитории.</p>
      {f'<h4>Кому адресован блог</h4><p>{e(A["who"])}</p>' if A.get("who") else ""}
      {f'<h4>Какие задачи аудитории звучат в блоге</h4><ul>{tasks}</ul>' if tasks else
       '<p class="muted">Задачи аудитории в разобранных материалах не названы.</p>'}
    </section>"""


def section_content(D: dict) -> str:
    L = (D.get("diag") or {}).get("lines") or {}
    W = (D.get("diag") or {}).get("feed_warmups") or {}
    out = ""
    if L.get("available") and L.get("rows"):
        rows = "".join(f"""<tr><td><b>{e(r["name"])}</b><div class="muted">{e(r.get("description"))}</div></td>
            <td class="n">{r["count"]}</td><td class="n">{r["share"]:.0f}%</td></tr>"""
                       for r in L["rows"])
        # «Лид-магнит есть в 0.0% материалов» — шум, а не вывод.
        summ = re.sub(r"\s*Лид-магнит есть в 0(\.0)?% материалов\.", "",
                      L.get("summary") or "")
        out += f"""<h4>Линии блога</h4><p class="muted">{e(summ)} Период: {e(L.get("period"))}.</p>
          <table class="tbl"><tr><th>Линия</th><th class="n">Публикаций</th><th class="n">Доля</th></tr>{rows}</table>"""
    if W.get("available") and W.get("rows"):
        rows = "".join(f'<tr><td>{e(r["name"])}</td><td class="n">{r["count"]}</td>'
                       f'<td class="n">{r["share"]:.0f}%</td></tr>' for r in W["rows"])
        out += f"""<div class="keep"><h4>Что прогревает лента</h4><p class="muted">{e(W.get("summary"))}</p>
          <table class="tbl"><tr><th>Прогрев</th><th class="n">Публикаций</th><th class="n">Доля</th></tr>{rows}</table></div>"""
    return f'<section><h2>Контент</h2>{out}</section>' if out else ""


def build(D: dict) -> str:
    P = D["profile"]
    pv = next((el.get("preview") for el in D["elements"] if el.get("preview")), {}) or {}
    H = D["headline"]
    parts = H.get("parts") or {}
    good = "".join(f'<li>{e(x["text"])}<span class="tag">{e(x["where"])}</span></li>'
                   for x in H.get("good") or [])
    bad = "".join(f'<li>{e(x["text"])}<span class="tag">{e(x["where"])}</span></li>'
                  for x in H.get("bad") or [])
    reasons = "".join(f"<li>{e(r)}</li>" for r in parts.get("reasons") or [])
    stats = " · ".join(x for x in (
        f'{pv["followers"]} подписчиков' if pv.get("followers") is not None else "",
        e(D.get("scope"))) if x)
    bio = e(pv.get("bio")).replace("\n", "<br>")
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>Отчёт @{e(P["u"])}</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
@page {{ size: A4; margin: 16mm 15mm 18mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: Inter, -apple-system, Helvetica, Arial, sans-serif; color: #1d1d1f;
  font-size: 10pt; line-height: 1.45; margin: 0; }}
h1 {{ font-size: 22pt; margin: 0 0 2mm; letter-spacing: -.3px; }}
h2 {{ font-size: 15pt; margin: 9mm 0 3mm; padding-bottom: 2mm; border-bottom: 2px solid #ece6f5; }}
h3 {{ font-size: 12.5pt; margin: 6mm 0 2mm; }}
h4 {{ font-size: 10.5pt; margin: 4mm 0 1.5mm; }}
p {{ margin: 1mm 0 2mm; }}
.muted, .about {{ color: #6e6e73; font-weight: 400; font-size: 9pt; }}
.cover {{ display: flex; gap: 6mm; align-items: center; padding: 7mm; border-radius: 5mm;
  background: linear-gradient(120deg, #4f5bd5, #962fbf 45%, #d62976 75%, #fa7e1e);
  color: #fff; }}
.av {{ width: 22mm; height: 22mm; border-radius: 50%; background: rgba(255,255,255,.18);
  border: 2px solid rgba(255,255,255,.7); display: flex; align-items: center;
  justify-content: center; font-size: 17pt; font-weight: 700; flex: none; }}
.cover .k {{ font-size: 9pt; opacity: .85; text-transform: uppercase; letter-spacing: 1px; }}
.cover .nm {{ font-size: 11pt; opacity: .95; }}
.cover .st {{ font-size: 9pt; opacity: .85; margin-top: 1.5mm; }}
.bio {{ margin-top: 4mm; padding: 4mm 5mm; background: #f6f5f8; border-radius: 3mm;
  font-size: 9pt; color: #3a3a3c; }}
.main {{ margin-top: 6mm; padding: 5mm 6mm; border-radius: 4mm; background: #fdf0ea; }}
.main .strong {{ color: #1f7a4d; font-weight: 600; margin-bottom: 2mm; }}
.main .prob {{ color: #b0441a; font-weight: 700; font-size: 11.5pt; }}
.main ul {{ margin: 1.5mm 0 0; padding-left: 5mm; }}
.cols {{ display: grid; grid-template-columns: 1fr 1fr; gap: 5mm; margin-top: 5mm; }}
.box {{ border-radius: 4mm; padding: 4mm 5mm; }}
.box.ok {{ background: #eaf6ef; }} .box.bad {{ background: #fdf0ea; }}
.box h4 {{ margin-top: 0; text-transform: uppercase; font-size: 8.5pt; letter-spacing: .8px; }}
.box.ok h4 {{ color: #1f7a4d; }} .box.bad h4 {{ color: #b0441a; }}
.box ul {{ margin: 0; padding-left: 4.5mm; }} .box li {{ margin-bottom: 2mm; }}
.tag {{ display: block; color: #8e8e93; font-size: 8pt; }}
.pill {{ display: inline-block; font-size: 7.5pt; font-weight: 600; padding: .6mm 2.4mm;
  border-radius: 10mm; white-space: nowrap; }}
.pill.ok {{ background: #dff3e7; color: #1f7a4d; }}
.pill.warn {{ background: #fdf0d5; color: #9a6400; }}
.pill.bad {{ background: #fde3da; color: #b0441a; }}
.pill.na {{ background: #ececf0; color: #6e6e73; }}
.fix {{ display: flex; gap: 4mm; padding: 4mm 0; border-bottom: 1px solid #eee; break-inside: avoid; }}
.num {{ flex: none; width: 8mm; height: 8mm; border-radius: 50%; background: #962fbf; color: #fff;
  font-weight: 700; display: flex; align-items: center; justify-content: center; }}
.fb {{ flex: 1; }}
.ch {{ display: flex; gap: 2.5mm; align-items: baseline; flex-wrap: wrap; }}
.where {{ color: #8e8e93; font-size: 8.5pt; margin-top: .5mm; }}
dl {{ display: grid; grid-template-columns: 30mm 1fr; gap: 1.2mm 3mm; margin: 2mm 0 0; }}
dt {{ color: #6e6e73; font-size: 8.5pt; padding-top: .3mm; }} dd {{ margin: 0; }}
.el {{ break-inside: auto; }}
.crit {{ padding: 2.5mm 0 2mm; border-bottom: 1px solid #f0f0f2; break-inside: avoid; }}
.crit p {{ margin: 1mm 0 0; color: #3a3a3c; }}
.q {{ margin-top: 1.2mm; padding-left: 3mm; border-left: 2px solid #e2d6f0; color: #6e6e73;
  font-size: 8.5pt; font-style: italic; }}
.product {{ margin-top: 3mm; padding: 4mm; border: 1px solid #ece6f5; border-radius: 3mm; }}
.facts {{ width: 100%; border-collapse: collapse; margin: 2mm 0; font-size: 9pt; }}
.facts th {{ text-align: left; color: #6e6e73; font-weight: 500; width: 32mm; vertical-align: top;
  padding: 1mm 2mm 1mm 0; }}
.facts td {{ padding: 1mm 0; }}
.tbl {{ width: 100%; border-collapse: collapse; font-size: 9pt; margin-bottom: 3mm;
  break-inside: avoid; table-layout: fixed; }}
.tbl th.n, .tbl td.n {{ width: 26mm; text-align: right; }}
.keep {{ break-inside: avoid; }}
.tbl th {{ text-align: left; font-weight: 600; color: #6e6e73; border-bottom: 1px solid #ddd;
  padding: 1.5mm 2mm 1.5mm 0; }}
.tbl td {{ border-bottom: 1px solid #f0f0f2; padding: 2mm 2mm 2mm 0; vertical-align: top; }}
.n {{ text-align: right; white-space: nowrap; }}
.page-break {{ break-before: page; }}
.foot {{ margin-top: 10mm; padding-top: 3mm; border-top: 1px solid #eee; color: #8e8e93; font-size: 8pt; }}
</style></head><body>

<div class="cover"><div class="av">{e(P.get("initials"))}</div><div>
  <div class="k">Аудит Instagram-профиля</div>
  <h1>@{e(P["u"])}</h1>
  <div class="nm">{e(P.get("name"))}</div>
  <div class="st">{stats} · проверено {ru_date(D.get("collected") or "")}</div>
</div></div>
{f'<div class="bio">{bio}</div>' if bio else ""}

<div class="main">
  {f'<div class="strong">{e(parts.get("strong"))}</div>' if parts.get("strong") else ""}
  {f'<div class="prob">{e(parts.get("problem"))}</div><ul>{reasons}</ul>' if reasons else ""}
</div>

<div class="cols">
  <div class="box ok"><h4>Что работает</h4><ul>{good or "<li>—</li>"}</ul></div>
  <div class="box bad"><h4>Что мешает продажам</h4><ul>{bad or "<li>—</li>"}</ul></div>
</div>

<section class="page-break"><h2>Что доработать — {len(D.get("fixes") or [])} шагов</h2>
<p class="muted">По порядку важности: сначала то, что сильнее всего мешает покупке.</p>
{section_fixes(D)}</section>

<section class="page-break"><h2>Разбор по разделам профиля</h2>
{section_elements(D)}</section>

{section_audience(D)}
{section_content(D)}

<div class="foot">Проверено: {e(D.get("scope"))}, данные на {ru_date(D.get("collected") or "")}.
Отчёт показывает наличие и содержание информации в проверенных материалах;
он не измеряет продажи и не прогнозирует их.</div>
</body></html>"""


def main() -> None:
    if len(sys.argv) < 2:
        sys.exit("python3 pdf_report.py <ник | app.html> [out.pdf]")
    D = load(sys.argv[1])
    out = Path(sys.argv[2] if len(sys.argv) > 2 else
               ROOT / "data" / D["profile"]["u"] / "report.pdf").resolve()
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False,
                                     encoding="utf-8") as f:
        f.write(build(D))
    subprocess.run([CHROME, "--headless=new", "--disable-gpu",
                    "--no-pdf-header-footer", "--virtual-time-budget=5000",
                    f"--print-to-pdf={out}", f"file://{f.name}"],
                   check=True, capture_output=True)
    print(out)


if __name__ == "__main__":
    main()
