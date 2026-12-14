#!/usr/bin/env python3
"""
Сборка мобильного отчёта: данные из объекта ТЗ 9 → полезная нагрузка → страница.

Разметка и стили живут в `ui/report.tpl.html`, а не в строках Python. Шаблон
правится и открывается в браузере как обычная страница, и правка вёрстки
не требует прогона пайплайна.

Здесь только отбор и сжатие полей. Никаких оценок и формулировок: всё, что
читает пользователь, уже посчитано в `score.py` и `result.py` — отчёт
не вправе ничего добавлять от себя.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import result as R
from .checklist import BLOCKS, BY_ID, MANUAL_ANALYSIS

TEMPLATE = Path(__file__).resolve().parent.parent / "ui" / "report.tpl.html"
PLACEHOLDER = "/*__DATA__*/"

#: Поля критерия в коротких ключах: страница встраивается в HTML целиком,
#: и полные имена раздувают её на треть без пользы для читателя.
_MAX_QUOTE = 260


def _field(page: dict, key: str) -> dict:
    f = page.get(key) or {}
    return {"value": f.get("value") or "", "quote": f.get("quote") or "",
            "basis": f.get("basis") or "unknown"}


def _criterion(c: dict) -> dict:
    out: dict[str, Any] = {
        "id": c["criterion_id"], "b": c["block"], "t": c["title"],
        "s": c["status"], "sc": c["score"],
        "o": c.get("observation") or "", "w": c.get("why") or "",
        "r": c.get("limitation") or c.get("applicability_reason") or "",
        "src": c.get("required_sources") or [],
    }
    # Эталон и ценность берутся из реестра, а не из результата прогона:
    # они одинаковы для всех аккаунтов и к данным не относятся.
    spec = BY_ID.get(c["criterion_id"])
    if spec:
        out["ideal"] = spec.ideal
        out["val"] = spec.value
        # Пункты вне автоматического разбора отчёт не показывает строкой
        # «не оценено»: они собраны в предложение ручного разбора.
        if spec.manual_only:
            out["manual"] = True
    # Вопросы покупателя показываются поимённо: «ни один из семи не раскрыт»
    # без списка не говорит, о чём вообще спрашивали.
    qs = [x for x in (c.get("mandatory_checks") or [])
          if x.get("check") == "buyer_question"]
    if qs:
        cls = {"раскрыт": "full", "раскрыт частично": "partial",
               "не раскрыт": "none"}
        out["checks"] = [{"text": q.get("text") or "",
                          "status": q.get("status") or "",
                          "cls": cls.get(q.get("status"), "none"),
                          "missing": q.get("missing") or ""} for q in qs]
    quote = next((e.get("quote") for e in (c.get("evidence_refs") or [])
                  if e.get("quote")), "")
    if quote:
        out["q"] = quote[:_MAX_QUOTE]
    # Измерение с нулевым знаменателем показывать нечего: доля не рассчитана.
    ms = [m for m in (c.get("measurements") or []) if m.get("evaluated_count")]
    if ms:
        out["m"] = [{"n": m["metric_name"], "a": m["matched_count"],
                     "b": m["evaluated_count"], "p": m["ratio_percent"],
                     "u": m.get("unknown_count") or 0} for m in ms]
    return out


_TOTAL_KEYS = ("full_count", "partial_count", "failed_count", "unknown_count",
               "not_applicable_count", "evaluated_count", "earned_points",
               "available_points", "score_percent", "fully_met_percent",
               "coverage_percent", "diagnosis")


def payload(run: R.Run, page: dict | None = None,
            profile: dict | None = None) -> dict:
    page, profile = page or {}, profile or {}
    d = run.as_dict()
    # Цена и формат живут в контексте страницы, а не в результате оценки:
    # блок продуктов описывает, что продаётся, а не как это оценено.
    extra = {o.get("offer_id"): o for o in (page.get("offers") or [])}

    def _v(o: dict, key: str) -> str:
        return ((extra.get(o["offer_id"]) or {}).get(key) or {}).get("value") or ""
    return {
        "profile": {"u": run.profile_id, "name": profile.get("fullName") or "",
                    "followers": profile.get("followersCount"),
                    "posts": profile.get("postsCount")},
        "collected": (run.collected_at or "")[:10],
        "scope": run.scope,
        "version": run.checklist_version,
        "blocks": {str(k): v for k, v in BLOCKS.items()},
        "ctx": {
            "author": _field(page, "author"),
            "niche": _field(page, "niche"),
            "audience": _field(page, "audience"),
            "tasks": [(t or {}).get("value", "")
                      for t in (page.get("audience_tasks") or [])][:5],
            "lines": [{"n": s.get("name", ""), "d": s.get("description", ""),
                       "p": s.get("share_pct") or 0}
                      for s in (page.get("story_lines") or [])],
        },
        "passport": [{"t": s["source_type"], "st": s["availability_status"],
                      "d": s["discovered_count"], "f": s["fetched_count"],
                      "why": s.get("truncation_reason") or ""}
                     for s in d["passport"]["availability"]],
        "diag": d.get("diagnostics") or {},
        "manual": [{"n": m["name"], "w": m["what"], "y": m["why"]}
                   for m in MANUAL_ANALYSIS],
        "offers": [{
            "id": o["offer_id"], "name": o["name"],
            "benefit": o.get("benefit") or "",
            "action": o.get("target_action") or "",
            "price": _v(o, "price"),
            "format": _v(o, "format"),
            "kind": (extra.get(o["offer_id"]) or {}).get("product_type") or "",
            # Лид-магнит или платный продукт — в отчёте это разные списки.
            "paid": (extra.get(o["offer_id"]) or {}).get("kind") or "unknown",
            "note": o.get("inference_notes") or "",
            "tot": {k: o["totals"][k] for k in _TOTAL_KEYS},
            "bt": {k: {"e": v["earned_points"], "a": v["available_points"],
                       "n": v["evaluated_count"]}
                   for k, v in o["block_totals"].items()},
            "crit": [_criterion(c) for c in o["criteria"]],
        } for o in d["offers"]],
    }


def render(run: R.Run, page: dict | None = None,
           profile: dict | None = None) -> str:
    """Готовая страница. Принимает только валидный результат (ТЗ 9)."""
    tpl = TEMPLATE.read_text(encoding="utf-8")
    if PLACEHOLDER not in tpl:
        raise RuntimeError(f"в шаблоне {TEMPLATE.name} нет метки {PLACEHOLDER}")
    data = json.dumps(payload(run, page, profile), ensure_ascii=False,
                      separators=(",", ":"))
    # Закрывающий тег внутри строки оборвал бы <script> страницы.
    data = data.replace("</", "<\\/")
    return tpl.replace(PLACEHOLDER, data)
