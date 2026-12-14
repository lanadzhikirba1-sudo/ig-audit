#!/usr/bin/env python3
"""
Справочник правил: что проверяется в каждом блоке и как ИИ принимает решение.

Собирается из кода, а не пишется руками: реестр критериев, промпты извлечения
и документация функций скоринга — единственные источники. Справочник,
набранный отдельно, разойдётся с кодом при первой же правке.

Нумерация сквозная и устойчивая, чтобы правки можно было давать адресно:

    А-<id>   критерий чек-листа (А-5.3)
    Б-<n>.<m>  инструкция извлечения: проход и поле внутри него
    В-<n>    раздел без баллов

    .venv/bin/python gen_rules_doc.py > ui/rules.html
"""
from __future__ import annotations

import html
import re

from pipeline import cases, checklist, score, signals, stats, warmup
from pipeline import context as ctxmod

PASSES = (
    ("Шапка профиля", signals.PROFILE_PROMPT,
     "Видит только био, имя, категорию и ссылки. Публикации намеренно "
     "не показываются: критерий 3.1 запрещает засчитывать сведения, "
     "найденные в постах."),
    ("Понимание блога", ctxmod.PROMPT,
     "Кто автор, о чём блог, кому адресован, какие сюжетные линии. "
     "Баллов на этом шаге нет."),
    ("Предложения", ctxmod.OFFERS_PROMPT,
     "Что предлагается, платно или бесплатно, цена и целевое действие."),
    ("Признаки блога", signals.PAGE_PROMPT,
     "Адресат, задачи аудитории, особенности, основания доверия, "
     "представление автора и порядок работы. Читает шапку, публикации, "
     "комментарии и содержимое актуальных."),
    ("Признаки предложений", signals.OFFERS_PROMPT,
     "Польза, цена, состав покупки, целевое действие и типы призывов "
     "по каждому предложению отдельно."),
    ("Разметка контента", signals.CONTENT_PROMPT,
     "По каждой публикации: связь с предложением, функции, линия блога, "
     "лид-магнит, призыв, типы прогрева и кейс."),
    ("Актуальные", signals.HIGHLIGHT_PROMPT,
     "По каждой папке: о чём она, отзывы и результаты клиентов, "
     "какие вопросы покупателя закрывает."),
)

SECTIONS = (
    ("Линии блога", stats.lines.__doc__),
    ("Прогревы по размещению", warmup.coverage.__doc__ or warmup.__doc__),
    ("Кейсы и доказательства", cases.summary.__doc__ or cases.__doc__),
)

CSS = """
:root{--bg:#fafafa;--card:#fff;--ink:#262626;--body:#3c3c43;--muted:#6e6e6e;
 --faint:#b0b0b0;--line:#dbdbdb;--soft:#f3f3f3;--brand:#c13584;
 --grad:linear-gradient(135deg,#405de6,#833ab4,#c13584,#e1306c,#f77737,#fcaf45);
 --f:"Inter",system-ui,sans-serif;--m:ui-monospace,"SF Mono",Menlo,monospace}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){
 --bg:#0f0f0f;--card:#171717;--ink:#fafafa;--body:#d4d4d4;--muted:#a3a3a3;
 --faint:#5c5c5c;--line:#2a2a2a;--soft:#1e1e1e;--brand:#e1306c;
 color-scheme:dark}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--body);font:15px/1.6 var(--f)}
.wrap{max-width:900px;margin:0 auto;padding:30px 18px 80px}
h1{font:700 27px/1.2 var(--f);color:var(--ink);margin:0 0 6px;
 letter-spacing:-.02em}
.sub{color:var(--muted);margin:0 0 4px}
h2{font:700 20px/1.25 var(--f);color:var(--ink);margin:40px 0 6px;
 padding-top:18px;border-top:3px solid transparent;
 border-image:var(--grad) 1;letter-spacing:-.01em}
h3{font:600 16px/1.3 var(--f);color:var(--ink);margin:26px 0 8px}
.n{font:600 12px/1 var(--m);color:var(--brand);background:var(--soft);
 border-radius:5px;padding:4px 7px;margin-right:8px;white-space:nowrap}
table{border-collapse:collapse;width:100%;margin:12px 0 0;font-size:14px}
th,td{text-align:left;vertical-align:top;padding:9px 10px;
 border-bottom:1px solid var(--line)}
th{font:600 11.5px/1.3 var(--m);text-transform:uppercase;letter-spacing:.05em;
 color:var(--faint);white-space:nowrap}
td.id{font:600 12px/1.5 var(--m);color:var(--brand);white-space:nowrap}
td.src{font:500 12px/1.5 var(--m);color:var(--muted);white-space:nowrap}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
 padding:14px 16px;margin:10px 0}
.card .lb{font:600 11px/1 var(--m);text-transform:uppercase;
 letter-spacing:.06em;color:var(--faint);margin-bottom:5px}
pre{margin:0;white-space:pre-wrap;font:13px/1.55 var(--m);color:var(--body)}
.tw{overflow-x:auto}
.note{color:var(--muted);font-size:13.5px}
.toc{background:var(--card);border:1px solid var(--line);border-radius:12px;
 padding:14px 18px;margin:20px 0 0}
.toc a{display:block;padding:4px 0;color:var(--body);text-decoration:none}
.toc a:hover{color:var(--brand)}
"""


def e(x) -> str:
    return html.escape(str(x or ""))


def _blocks(prompt: str) -> list[tuple[str, str]]:
    """Промпт по полям: **имя** — текст. Нумеруются отдельно, чтобы правку
    можно было дать адресно, а не «во втором абзаце»."""
    out: list[tuple[str, str]] = []
    parts = re.split(r"\n(?=\*\*)", prompt.strip())
    for p in parts:
        m = re.match(r"\*\*(.+?)\*\*", p.strip())
        out.append((m.group(1) if m else "общее", p.strip()))
    return out


def main() -> None:
    L = [f"<!doctype html><meta charset=utf-8><title>Правила проверки</title>",
         "<meta name=viewport content='width=device-width,initial-scale=1'>",
         f"<style>{CSS}</style><div class=wrap>",
         "<h1>Правила проверки</h1>",
         f"<p class=sub>Чек-лист версии {checklist.CHECKLIST_VERSION} · "
         f"{len(checklist.CRITERIA)} критериев · собрано из кода</p>",
         "<p class=note>Нумерация устойчивая: <b>А-5.3</b> — критерий, "
         "<b>Б-4.2</b> — инструкция извлечения, <b>В-1</b> — раздел "
         "без баллов. Правки удобно давать по номерам.</p>",
         "<div class=toc><a href='#a'>А. Что проверяется</a>"
         "<a href='#b'>Б. Как ИИ принимает решение</a>"
         "<a href='#v'>В. Разделы без баллов</a></div>",
         "<h2 id=a>А. Что проверяется</h2>"]

    for b in checklist.blocks_present():
        L.append(f"<h3>Блок {b}. {e(checklist.BLOCKS[b])}</h3>")
        L.append("<div class=tw><table><thead><tr><th>№</th><th>Критерий</th>"
                 "<th>Источники</th><th>Как решается</th>"
                 "<th>Эталон</th></tr></thead><tbody>")
        for c in checklist.of_block(b):
            fn = (score.SIGNAL_CRITERIA.get(c.id) or (None,))[0]
            doc = (fn.__doc__ or "").strip().split("\n\n")[0] if fn else ""
            if c.id in ("6.2", "6.3", "6.4"):
                doc = (score.case_criterion.__doc__ or "").strip().split("\n\n")[0]
            rule = " ".join(doc.split())
            L.append(
                f"<tr><td class=id>А-{e(c.id)}</td>"
                f"<td><b>{e(c.title)}</b>"
                + (f"<br><span class=note>{e(c.notes)}</span>" if c.notes else "")
                + f"</td><td class=src>{', '.join(c.required_sources) or '—'}"
                + ("<br>без промежуточного балла" if not c.partial_allowed else "")
                + f"</td><td class=note>{e(c.evaluation_method)}"
                + (f"<br><br>{e(rule)}" if rule else "")
                + f"</td><td class=note>{e(c.ideal)}"
                + (f"<br><br><b>За что отвечает.</b> {e(c.value)}" if c.value else "")
                + "</td></tr>")
        L.append("</tbody></table></div>")

    L.append("<h2 id=b>Б. Как ИИ принимает решение</h2>"
             "<p class=note>Дословные инструкции, которые получает модель. "
             "Код применяет по ним рубрику, но сами признаки извлекаются "
             "этими текстами.</p>")
    for i, (name, prompt, about) in enumerate(PASSES, 1):
        L.append(f"<h3><span class=n>Б-{i}</span>{e(name)}</h3>")
        L.append(f"<p class=note>{e(about)}</p>")
        for j, (field, text) in enumerate(_blocks(prompt), 1):
            L.append(f"<div class=card><div class=lb>Б-{i}.{j} · {e(field)}</div>"
                     f"<pre>{e(text)}</pre></div>")

    L.append("<h2 id=v>В. Разделы без баллов</h2>"
             "<p class=note>Считаются кодом по размеченным признакам "
             "и в шкалу не входят.</p>")
    for i, (name, doc) in enumerate(SECTIONS, 1):
        L.append(f"<h3><span class=n>В-{i}</span>{e(name)}</h3>"
                 f"<div class=card><pre>{e((doc or '').strip())}</pre></div>")

    L.append("</div>")
    print("\n".join(L))


if __name__ == "__main__":
    main()
