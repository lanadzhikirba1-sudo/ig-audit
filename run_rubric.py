#!/usr/bin/env python3
"""
Прогон по рубрике ТЗ 1.1. Отдельно от `run_audit.py`, который считает
прежнюю рубрику и пока работает: смешивать две шкалы в одном прогоне нельзя,
их проценты несопоставимы.

    # бесплатно: по сохранённым признакам
    .venv/bin/python run_rubric.py egorkuzminxr --signals-from data/egorkuzminxr/signals.json

    # платно: два обращения к модели за признаками
    .venv/bin/python run_rubric.py egorkuzminxr --with-signals

Без `--with-signals` и без `--signals-from` критерии, требующие признаков,
останутся «недостаточно данных» — прогон всё равно состоится и покажет
честное покрытие. Это сделано намеренно: обращение к модели стоит денег
и не должно происходить само по себе.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from pipeline import context as ctxmod
from pipeline import (cases as casemod, report_app, report_ui,
                      result as R, score as S, signals, stats, warmup)
from pipeline.llm import DEFAULT_MODEL, LLMError
from pipeline.passport import from_collection

ROOT = Path(__file__).resolve().parent


def _media(transcripts: dict, ocr_text: dict) -> dict[str, dict]:
    """Озвучка и текст с изображений по шорткоду — в материалы для разметки."""
    out: dict[str, dict] = {}
    for code, v in (transcripts or {}).items():
        if v.get("state") == "transcribed" and v.get("text"):
            out.setdefault(code, {})["speech"] = v["text"]
        elif v.get("state") == "no_speech":
            out.setdefault(code, {})["silent"] = True
    for code, text in (ocr_text or {}).items():
        if text:
            out.setdefault(code, {})["ocr"] = text
    return out


def _load(path: Path) -> dict:
    if not path.exists():
        raise SystemExit(f"нет файла {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _opt(path: Path) -> dict:
    """Необязательный файл: нет — пусто. niche_ideals.json появляется
    только после разметки (audit.py, шаг 5), а отчёт собирается и до него
    (09.11.2026: первый прогон падал «нет файла niche_ideals.json»)."""
    return _load(path) if path.exists() else {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("username")
    ap.add_argument("--limit", type=int, default=30,
                    help="объём выборки публикаций, заявленный для запуска")
    ap.add_argument("--with-signals", action="store_true",
                    help="извлечь признаки через Claude (платно, два запроса)")
    ap.add_argument("--signals-from", metavar="PATH",
                    help="взять признаки из сохранённого файла (бесплатно)")
    ap.add_argument("--with-context", action="store_true",
                    help="заново выделить линии блога и продукты через "
                         "Claude (платно, два запроса)")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    user = args.username.lstrip("@")
    data = ROOT / "data" / user
    ctx = _load(data / "context.json")
    # Папки актуальных без кадров посетитель не видит: Instagram пустые
    # актуальные не показывает, а актор их иногда отдаёт (архивные,
    # служебные). В разбор они не идут. Если отброшено всё — актуальных
    # у профиля нет, и это подтверждённое отсутствие (Лана, 27.10.2026).
    raw_hl = ctx.get("highlights") or []
    ctx["highlights"] = [h for h in raw_hl if isinstance(h, dict)
                         and ((h.get("media_count") or 0) > 0 or h.get("stories"))]
    if raw_hl and not ctx["highlights"]:
        ctx.setdefault("profile", {})["highlightReelCount"] = 0

    # Озвучка и текст с изображений — такие же источники, как подпись.
    # Собираются отдельными прогонами и кладутся рядом с контекстом:
    # ссылки на медиа у Apify живут часы, поэтому читать изображения
    # можно только в момент сбора, а не при каждом разборе.
    def _side(name: str) -> dict:
        p = data / name
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    transcripts, ocr_text = _side("transcripts.json"), _side("ocr.json")

    # Паспорт данных — что мы реально видели.
    passport = from_collection(ctx, limit=args.limit,
                               highlights=ctx.get("highlights") or None,
                               transcripts=transcripts, ocr=ocr_text)
    if transcripts or ocr_text:
        spoken = sum(1 for v in transcripts.values()
                     if v.get("state") == "transcribed")
        print(f"[медиа]    озвучка распознана у {spoken} роликов, "
              f"текст с изображений у {len(ocr_text)} материалов")
    print("ПАСПОРТ ДАННЫХ")
    for c in passport.captions():
        print("  " + c)

    # Контекст страницы: предложения и применимость. Берём сохранённый,
    # чтобы не платить за повторное извлечение.
    page_file = data / "page_context.json"
    if args.with_context:
        print(f"\n[контекст] модель {args.model}, два запроса — платный прогон")
        page = ctxmod.extract(ctx, args.model,
                              media=_media(transcripts, ocr_text)).raw
        page_file.write_text(json.dumps(page, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        print(f"[контекст] сохранён в {page_file}")
    else:
        page = _load(page_file) if page_file.exists() else {}
    if not page:
        print("\n[контекст] page_context.json нет — предложений не будет, "
              "продуктовые критерии уйдут в «неприменимо»", file=sys.stderr)
    pc = ctxmod.Context(raw=page)
    applicability = ctxmod.applicability(pc, ctx) if page else {}

    # Признаки под рубрики.
    sig: dict = {"profile": {}, "page": {}}
    if args.signals_from:
        sig = _load(Path(args.signals_from))
        print(f"\n[признаки] из файла {args.signals_from}")
    elif args.with_signals:
        print(f"\n[признаки] модель {args.model}, два запроса — платный прогон")
        try:
            sig = signals.extract(ctx, pc.offers, args.model,
                                  lines=page.get("story_lines") or [],
                                  media=_media(transcripts, ocr_text),
                                  ocr=ocr_text)
            out = data / "signals.json"
            # Разметка актуальных — отдельный проход (highlight_signals),
            # extract() её не делает. Без переноса перезапись файла стёрла бы
            # прогревы, и архитектура прогрева показала бы «не размечалось».
            if out.exists() and "highlights" not in sig:
                old = _load(out).get("highlights")
                if old:
                    sig["highlights"] = old
                    print("[признаки] разметка актуальных перенесена "
                          "из прежнего файла")
            out.write_text(json.dumps(sig, ensure_ascii=False, indent=2),
                           encoding="utf-8")
            print(f"[признаки] сохранены в {out}")
        except LLMError as e:
            print(f"[признаки] пропущены: {e}", file=sys.stderr)
    else:
        print("\n[признаки] не извлекались: нужен --with-signals (платно) "
              "или --signals-from")

    # Кейсы для 6.2–6.4 — из сохранённого разбора vision, без новых расходов.
    vis_file = data / "vision_raw.json"
    cases, unknown = [], 0
    if vis_file.exists():
        v = _load(vis_file)
        cases, unknown = v.get("cases") or [], v.get("slides_missing") or 0
        print(f"[кейсы]    из vision_raw.json: {len(cases)} разобрано, "
              f"нечитаемых {unknown}")

    run = R.start_run(
        ctx, page, passport,
        run_id=f"{user}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}",
        scope=f"{len(ctx.get('posts') or [])} публикаций, "
              f"{len(ctx.get('highlights') or [])}"
              + (f" из {ctx['profile']['highlightsTotal']}"
                 if (ctx.get("profile") or {}).get("highlightsTotal") else "")
              + " актуальных",
        model_version=args.model,
    )
    for offer in run.offers:
        S.score_offer(offer, sig, passport, cases=cases, cases_unknown=unknown,
                      applicability=applicability)

    # Разделы без баллов: объясняют оценку, но в шкалу не входят.
    run.diagnostics["warmups"] = warmup.coverage(sig, passport, pc.offers)
    all_cases = (cases + S.text_cases(sig, passport)
                 + S.highlight_cases(sig, passport))
    run.diagnostics["cases"] = casemod.summary(
        sig, passport, all_cases,
        searched=bool(cases) or bool((sig.get("content") or {}).get("items")))
    run.diagnostics["lines"] = stats.lines(sig, ctx, passport,
                                           page.get("story_lines") or [])
    run.diagnostics["feed_warmups"] = stats.feed_warmups(sig, passport)

    problems = R.validate(run)
    if problems:
        print(f"\nРЕЗУЛЬТАТ НЕ ПРОШЁЛ ПРОВЕРКУ СХЕМЫ ({len(problems)}):",
              file=sys.stderr)
        for p in problems[:20]:
            print("  - " + p, file=sys.stderr)
        return 1

    for offer in run.offers:
        t = offer.totals
        print(f"\n── {offer.name}  [{offer.offer_id}]")
        for v in t.captions().values():
            print("   " + v)
        print("   " + R.safe_diagnosis(t))
        print()
        for r in offer.sorted_results():
            if r.implementation_status == "not_implemented":
                continue
            mark = {R.PASSED: "2", R.PARTIAL: "1", R.FAILED: "0",
                    R.INSUFFICIENT: "—", R.NOT_APPLICABLE: "·"}[r.status]
            print(f"   {mark}  {r.criterion_id:5} {r.title[:58]}")
            note = r.observation or r.reason
            if note:
                print(f"         {note[:88]}")
        ni = [r.criterion_id for r in offer.sorted_results()
              if r.implementation_status == "not_implemented"]
        if ni:
            print(f"\n   ещё не реализовано ({len(ni)}): {', '.join(ni)}")

    w = run.diagnostics.get("warmups") or {}
    print("\n── Прогревы (без баллов)")
    if not w.get("available"):
        print("   " + (w.get("reason") or "нет данных"))
    else:
        print("   " + w["summary"])
        for t in w["types"]:
            where = []
            if t["in_highlights"]:
                where.append("актуальные: " + ", ".join(t["folders"][:3]))
            if t["in_feed"]:
                where.append(f"лента: {t['in_feed']} матер.")
            print(f"   {'✓' if where else '—'} {t['name']:16} "
                  + ("; ".join(where) if where else t["gap"][:66]))
        print("   " + w["pinned_note"][:88])

    ln = run.diagnostics.get("lines") or {}
    if ln.get("available"):
        print("\n── Линии блога (без баллов)")
        print("   " + ln["summary"])
        for r in ln["rows"]:
            e = r.get("er") or {}
            rng = f"{e['min']}–{e['max']}%" if e else "—"
            print(f"   {r['name'][:26]:27} {r['share']:>5}%  "
                  f"ЛМ {str(r['lead_magnet_share']) + '%':>6}  "
                  f"вовл. {rng}")

    out = data / "result.json"
    out.write_text(json.dumps(run.as_dict(), ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"\nрезультат: {out}")

    # Отчёт строится только из валидного результата: ТЗ 9 требует отклонять
    # невалидный до показа пользователю, а не помечать оговоркой.
    valid = R.ensure_valid(run)
    html_path = data / "report.html"
    html_path.write_text(report_ui.render(valid, page, ctx.get("profile")),
                         encoding="utf-8")
    print(f"отчёт:     {html_path}")

    # Отчёт-приложение: те же данные, другой способ читать.
    app_tpl = ROOT / "ui" / "app.tpl.html"
    if app_tpl.exists():
        payload = json.dumps(
            report_app.build(valid, page, ctx.get("profile") or {}, sig,
                             _opt(data / "niche_ideals.json").get("ideals")),
            ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        app_path = data / "app.html"
        app_path.write_text(
            app_tpl.read_text(encoding="utf-8").replace("/*__DATA__*/", payload),
            encoding="utf-8")
        print(f"приложение: {app_path}")
        # Копия последней сборки по постоянному адресу: открывать всегда
        # один файл, а не искать папку аккаунта и не путать с шаблоном.
        latest = ROOT / "ui" / "app.html"
        latest.write_text(app_path.read_text(encoding="utf-8"),
                          encoding="utf-8")
        print(f"последняя:  {latest}")

    drift = R.implementation_drift(run)
    if drift:
        print(f"\nреестр расходится с кодом ({len(drift)}) — обновить "
              f"implementation_status в checklist.py:")
        for d in drift:
            print("  - " + d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
