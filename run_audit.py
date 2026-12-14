#!/usr/bin/env python3
"""Прогон слоёв аудита по собранному context.json.

    python3 pipeline/collect.py <username> --posts-from … --profile-from …
    python3 run_audit.py <username>

Сейчас реализован только детерминированный слой. Паспорт и семантика
подключаются сюда же, порядок — из раздела 6 спеки.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from pipeline import contract, facts, highlights as hl, report, semantic, vision  # noqa: E402


def collect_token() -> str:
    from pipeline.collect import load_token
    return load_token()


def _from_content_lens(args) -> dict:
    payload = (contract.load(Path(args.from_file)) if args.from_file
               else contract.fetch(args.from_content_lens, args.username,
                                   args.session))
    ctx = contract.adapt(payload)
    out = ROOT / "data" / ctx["username"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "context.json").write_text(
        json.dumps(ctx, ensure_ascii=False, indent=2), encoding="utf-8")
    return ctx


def _from_local(username: str) -> dict:
    ctx_path = ROOT / "data" / username / "context.json"
    if not ctx_path.exists():
        raise SystemExit(
            f"Нет контекста: {ctx_path}\n"
            "Запустите pipeline/collect.py либо укажите --from-content-lens.")
    ctx = json.loads(ctx_path.read_text(encoding="utf-8"))
    if "posts" not in ctx:          # формат собственного сборщика
        ctx["posts"] = json.loads(
            (ROOT / ctx["posts_file"]).read_text(encoding="utf-8"))
    return ctx


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("username")
    ap.add_argument("--from-content-lens", metavar="URL",
                    help="базовый URL работающего content-lens")
    ap.add_argument("--from-file", metavar="PATH",
                    help="сохранённый ответ /api/audit/export")
    ap.add_argument("--session", metavar="COOKIE",
                    help="значение cl_session для авторизации")
    ap.add_argument("--with-highlights", action="store_true",
                    help="собрать актуальные через Apify (платно, ~$0.015/шт)")
    ap.add_argument("--report", default="md,html",
                    help="форматы отчёта через запятую: md, html, json")
    ap.add_argument("--archetype", default="expert_service",
                    choices=sorted(report.WEIGHTS),
                    help="пока паспорта нет — задаётся вручную")
    ap.add_argument("--with-semantic", action="store_true",
                    help="🟣-критерии по тексту через Claude (платно, копейки)")
    ap.add_argument("--with-vision", action="store_true",
                    help="разобрать карусели и сетку через Claude (платно)")
    ap.add_argument("--vision-model", default=vision.DEFAULT_MODEL)
    ap.add_argument("--carousels", type=int, default=vision.MAX_CAROUSELS,
                    help="сколько каруселей разбирать (влияет на стоимость)")
    args = ap.parse_args()

    try:
        ctx = (_from_content_lens(args)
               if (args.from_content_lens or args.from_file)
               else _from_local(args.username.lstrip("@")))
    except contract.ContractError as e:
        print(f"Ошибка контракта: {e}", file=sys.stderr)
        return 1

    posts = ctx["posts"]
    ctx_path = ROOT / "data" / ctx["username"] / "context.json"

    if args.with_highlights and not ctx.get("highlights"):
        print("\n[актуальные]  Apify, community-актор — это платный прогон")
        try:
            token = collect_token()
            items, report = hl.fetch(ctx["username"], token)
            ctx["highlights"] = items
            links = hl.swipe_links(items)
            if links:
                ctx.setdefault("landing_candidates", []).extend(links)
            print(f"[актуальные]  актор {report['used'] or '—'}: "
                  f"{len(items)} шт., свайп-ссылок {len(links)}")
            for a in report["attempts"]:
                if not a["ok"]:
                    print(f"              ✗ {a['actor']}: {a['error'][:60]}")
            ctx_path.parent.mkdir(parents=True, exist_ok=True)
            ctx_path.write_text(json.dumps(ctx, ensure_ascii=False, indent=2),
                                encoding="utf-8")
        except Exception as e:
            print(f"[актуальные]  пропущены: {e}", file=sys.stderr)

    findings = facts.run(
        ctx["profile"], posts, ctx["highlights"], ctx.get("products") or [],
        landing_links=None,   # классификация ссылок лендинга — семантический слой
    )

    if args.with_semantic:
        try:
            findings += semantic.run(ctx, args.vision_model)
            print("[semantic] текстовые критерии посчитаны")
        except Exception as e:
            print(f"[semantic] пропущен: {e}", file=sys.stderr)

    vision_raw = None
    if args.with_vision:
        print(f"\n[vision]  модель {args.vision_model}, "
              f"каруселей до {args.carousels} — это платный прогон")
        try:
            vf, vision_raw = vision.run(ctx, args.vision_model, args.carousels)
            findings += vf
            print(f"[vision]  разобрано каруселей: {vision_raw['carousels_analyzed']}, "
                  f"кейсов найдено: {vision_raw['cases_found']}")
        except vision.VisionError as e:
            print(f"[vision]  пропущен: {e}", file=sys.stderr)

    findings.sort(key=lambda f: [int(x) for x in f.id.split(".")])
    got, maximum, skipped = facts.totals(findings)

    print(f"@{ctx['username']}  ·  собрано {ctx['collected_at']}")
    print(f"Постов: {len(posts)}  ·  актуальных: {len(ctx['highlights'])}"
          f"  ·  лендинг: {'да' if ctx.get('landing', {}) else 'нет'}")
    for note in ctx.get("notes") or []:
        print(f"  ⚠ {note}")
    print(f"\nДетерминированный слой: {got} из {maximum} "
          f"по {len(findings) - skipped} критериям, не оценено {skipped}\n")

    for f in findings:
        if f.status != "scored":
            continue
        bar = "●" * f.score + "○" * (2 - f.score)
        flag = "  ⚠" if f.confidence < 0.7 else ""
        print(f"  {f.id:<5} {bar}  {f.title}{flag}")

    print("\n  Ждут других слоёв:")
    for f in findings:
        if f.status == "scored":
            continue
        print(f"  {f.id:<5} ──  {f.title}")

    if vision_raw is not None:
        (ctx_path.parent / "vision_raw.json").write_text(
            json.dumps(vision_raw, ensure_ascii=False, indent=2), encoding="utf-8")

    fmts = {f.strip() for f in (args.report or "").split(",") if f.strip()}
    renderers = {"md": (report.to_markdown, "report.md"),
                 "html": (report.to_html, "report.html"),
                 "json": (report.to_json, "report.json")}
    for fmt in fmts:
        if fmt not in renderers:
            print(f"  неизвестный формат: {fmt}", file=sys.stderr); continue
        fn, name = renderers[fmt]
        dest = ctx_path.parent / name
        dest.write_text(fn(ctx, findings, args.archetype), encoding="utf-8")
        print(f"  отчёт: {dest.relative_to(ROOT)}")

    out = ctx_path.parent / "findings.json"
    out.write_text(
        json.dumps([f.as_dict() for f in findings], ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"\nСохранено: {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
