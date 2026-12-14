#!/usr/bin/env python3
"""
Аудит Instagram-аккаунта одной командой: сбор → расшифровки → разметка →
отчёт. Точка входа сервиса: кто угодно вводит любой ник.

    .venv/bin/python audit.py <username> --allow-paid

Шаги и что в них платно:

    1. профиль, 30 публикаций, актуальные     Apify
       + текст с картинок (каруселей, папок)    Claude — сразу: ссылки на
                                                медиа у Apify живут часы
    2. озвучка роликов                          Apify
    3. линии блога и продукты                   Claude, 2 запроса
    4. признаки                                 Claude, 4 запроса
    5. прогревы и отзывы в актуальных           Claude, 1 запрос
    6. отчёт                                    бесплатно

Каждый шаг пишет свой файл в data/<username>/ и при повторном запуске
пропускается, если файл уже есть: упавший прогон доделывается, а не
оплачивается заново. --refresh собирает всё с нуля.

Без --allow-paid скрипт не тратит денег: работает только на уже собранном
и пишет, каких шагов не хватает.

Закрытый или несуществующий аккаунт останавливает прогон после первого
запроса — дальше платить не за что.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from pipeline import collect as col                      # noqa: E402
from pipeline import highlights as hl                    # noqa: E402
from pipeline import hlselect                            # noqa: E402
from pipeline import ocr as ocrmod                       # noqa: E402
from pipeline import signals                             # noqa: E402
from pipeline import transcribe                          # noqa: E402

LIMIT = 30
#: Порог «мало материала»: меньше MIN_POSTS публикаций или последняя старше
#: MAX_AGE_DAYS — прогон останавливается до платных запросов к Claude.
#: Значения предварительные (предложены 27.10.2026, ждут решения Ланы).
#: Если актуальные получены, порог не останавливает прогон.
MIN_POSTS = 6
MAX_AGE_DAYS = 180


def _dt(t0: float) -> str:
    """Сколько прошло с t0 — в журнал, чтобы видеть, где уходит время."""
    d = int(time.time() - t0)
    return f"{d // 60} мин {d % 60} с" if d >= 60 else f"{d} с"


class Stop(Exception):
    """Прогон дальше не имеет смысла: аккаунт закрыт, не найден и т. п."""


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _save(p: Path, data) -> None:
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                 encoding="utf-8")


def _env() -> None:
    """ANTHROPIC_API_KEY из ig-audit/.env, если не задан в окружении."""
    import os
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"\''))


# ─────────────────────────────  1. сбор  ─────────────────────────────────────

def step_collect(user: str, data: Path, paid: bool) -> None:
    ctx_file = data / "context.json"
    if ctx_file.exists():
        print("[1 сбор]       есть, пропускаю")
        return
    if not paid:
        raise Stop("нет context.json — нужен сбор через Apify (--allow-paid)")
    token = col.load_token()

    print("[1 сбор]       профиль")
    try:
        raw = col.fetch_profile(user, token)
    except col.CollectError as e:
        raise Stop(f"аккаунт @{user} не найден или недоступен: {e}")
    _save(data / "profile_raw.json", raw)
    if raw.get("private") or raw.get("isPrivate"):
        raise Stop(f"аккаунт @{user} закрыт — публичных данных для аудита нет")
    profile, _ = col._normalize_profile(raw)
    # Сколько папок актуальных видит посетитель — по профилю. Нужно, чтобы
    # отличать «актуальных нет» от «не удалось получить».
    profile["highlightReelCount"] = raw.get("highlightReelCount")

    # Публикации и актуальные — одновременно: каждый актор Apify минуту-две
    # только запускается, и ждать их по очереди незачем.
    print(f"[1 сбор]       публикации (до {LIMIT}) и актуальные — одновременно")
    t = time.time()

    def _hl():
        try:
            items, rep = hl.fetch(user, token)
            return items, rep.get("used") or "нет"
        except Exception as e:                  # акторы community нестабильны
            return [], f"ошибка: {e}"

    with ThreadPoolExecutor(max_workers=2) as ex:
        f_posts = ex.submit(col.fetch_posts, user, LIMIT, token)
        f_hl = ex.submit(_hl)
        posts = f_posts.result()
        items, hl_src = f_hl.result()
    print(f"               папок актуальных: {len(items)} ({hl_src}) · {_dt(t)}")
    # Больше LIMIT папок — читаем отобранные по названию, остальные
    # перечисляются в отчёте как непроверенные (Лана, 29.10.2026).
    total = len(items)
    items, skipped, how = hlselect.choose(items, profile.get("biography") or "")
    if skipped:
        profile["highlightsTotal"] = total
        profile["highlightsSkipped"] = [h.get("title") or "" for h in skipped]
        print(f"               отобрано {len(items)} из {total} ({how}): "
              + ", ".join(h.get("title") or "?" for h in items))
    posts = [p for p in posts if not p.get("error")]
    posts.sort(key=lambda p: p.get("timestamp") or "", reverse=True)
    posts = posts[:LIMIT]
    if not posts:
        raise Stop(f"у @{user} не получено ни одной публикации")
    last = (posts[0].get("timestamp") or "")[:10]
    age = None
    if last:
        try:
            age = (datetime.now(timezone.utc).date()
                   - datetime.fromisoformat(last).date()).days
        except ValueError:
            pass
    # Лента скудная, но есть актуальные — материала хватает: блог продаёт
    # и через них (@thaisenbarna, 29.10.2026: 7 постов + 6 папок).
    thin = len(posts) < MIN_POSTS or (age is not None and age > MAX_AGE_DAYS)
    if thin and not items:
        _save(data / "too_little.json", {"posts": len(posts), "last": last})
        raise Stop(f"мало материала для аудита: публикаций {len(posts)}, "
                   f"последняя {last or 'без даты'}")

    # Текст с картинок (ссылки на медиа истекают — только сейчас) и озвучка
    # роликов — одновременно: друг от друга они не зависят.
    print("[2 озвучка]    текст с картинок и озвучка роликов — одновременно")
    t = time.time()

    gaps: list[str] = []

    def _ocr():
        out = {}
        try:
            with ThreadPoolExecutor(max_workers=2) as ex2:
                fc = ex2.submit(ocrmod.carousels, posts, failed=gaps)
                fh = ex2.submit(ocrmod.highlights, items, failed=gaps)
                out.update(fc.result())
                out.update(fh.result())
        except Exception as e:
            print(f"               ⚠ OCR не завершён: {e}")
            gaps.append(f"текст с картинок: чтение прервалось ({e})")
        return out

    def _speech():
        try:
            return transcribe.fetch(posts, token)
        except Exception as e:
            print(f"               ⚠ озвучка не получена: {e}")
            return None, {}

    with ThreadPoolExecutor(max_workers=2) as ex:
        f_ocr, f_sp = ex.submit(_ocr), ex.submit(_speech)
        ocr = f_ocr.result()
        speech, srep = f_sp.result()
    _save(data / "ocr.json", ocr)
    _mark_ocr(data, posts, items, ocr, gaps)
    if speech is not None:
        _save(data / "transcripts.json", speech)
        spoken = sum(1 for v in speech.values() if v.get("state") == "transcribed")
        print(f"               озвучка: роликов {srep.get('requested', 0)}, "
              f"распознано {spoken}, пачек {srep.get('chunks', 0)} · {_dt(t)}")
    print(f"               текст с картинок у {len(ocr)} · {_dt(t)}")

    _save(ctx_file, {
        "username": user,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "profile": profile,
        "posts": posts,
        "highlights": items,
        "posts_count": len(posts),
        "sources": {"posts": f"apify/instagram-scraper, limit={LIMIT}",
                    "profile": "apify/instagram-profile-scraper",
                    "highlights": hl_src},
    })
    print(f"               публикаций {len(posts)}")


def _mark_ocr(data: Path, posts: list, items: list, ocr: dict,
              gaps: list | None = None) -> None:
    """Картинки были, а текста не прочитано ни у одной — сбой, а не «текста
    нет». Отметка не даёт серверу считать проверку готовой.

    gaps — материалы, которые не скачались или не прочитались. С ними отчёт
    пользователю не уходит, сервер пишет Лане (решение Ланы, 29.10.2026:
    отправлять, только если проверены все материалы)."""
    gf = data / "gaps.json"
    if gaps:
        _save(gf, {"unread": gaps})
        for g in gaps:
            print(f"               ⚠ не прочитано: {g}")
    else:
        gf.unlink(missing_ok=True)
    from pipeline.vision import _slide_urls
    had = (any(len(_slide_urls(p)) >= 2 for p in posts)
           or any(h.get("stories") for h in items))
    flag = data / "ocr_failed.json"
    if had and not ocr:
        _save(flag, {"at": time.time()})
        print("               ⚠ текст с картинок не прочитан ни у одного материала")
    else:
        flag.unlink(missing_ok=True)


def redo_ocr(data: Path) -> None:
    """Перечитать картинки и сбросить разметку, которая на них опиралась.
    Сбор и расшифровка не повторяются. Ссылки Apify на медиа живут часы:
    после этого перечитать уже нечем."""
    ctx = _load(data / "context.json")
    posts, items = ctx.get("posts") or [], ctx.get("highlights") or []
    print("[redo-ocr]     перечитываем картинки")
    t = time.time()
    gaps: list[str] = []
    with ThreadPoolExecutor(max_workers=2) as ex:
        fc = ex.submit(ocrmod.carousels, posts, failed=gaps)
        fh = ex.submit(ocrmod.highlights, items, failed=gaps)
        ocr = {**fc.result(), **fh.result()}
    _save(data / "ocr.json", ocr)
    _mark_ocr(data, posts, items, ocr, gaps)
    print(f"               текст с картинок у {len(ocr)} · {_dt(t)}")
    for name in ("page_context.json", "signals.json", "done.json",
                 "niche_ideals.json"):
        (data / name).unlink(missing_ok=True)


# ─────────────────────────────  2. озвучка  ──────────────────────────────────

def step_transcripts(data: Path, paid: bool) -> None:
    f = data / "transcripts.json"
    if f.exists():
        print("[2 озвучка]    есть, пропускаю")
        return
    if not paid:
        raise Stop("нет transcripts.json — нужна расшифровка (--allow-paid)")
    posts = _load(data / "context.json").get("posts") or []
    print(f"[2 озвучка]    роликов: {len(transcribe.videos(posts))}")
    out, rep = transcribe.fetch(posts, col.load_token())
    _save(f, out)
    spoken = sum(1 for v in out.values() if v.get("state") == "transcribed")
    print(f"               распознано {spoken}, актор {rep.get('used')}")


# ───────────────────  3–4. линии, продукты, признаки  ────────────────────────

def step_rubric(user: str, data: Path, paid: bool) -> None:
    need_ctx = not (data / "page_context.json").exists()
    need_sig = not (data / "signals.json").exists()
    if not (need_ctx or need_sig):
        print("[3–4 разметка] есть, пропускаю")
        return
    if (need_ctx or need_sig) and not paid:
        raise Stop("нет разметки — нужны запросы к Claude (--allow-paid)")
    args = [sys.executable, str(ROOT / "run_rubric.py"), user]
    if need_ctx:
        args.append("--with-context")
    if need_sig:
        args.append("--with-signals")
    else:
        args += ["--signals-from", str(data / "signals.json")]
    print(f"[3–4 разметка] {'линии и продукты, ' if need_ctx else ''}"
          f"{'признаки' if need_sig else 'из сохранённого'}")
    log = data / "run.log"
    t = time.time()
    with log.open("w", encoding="utf-8") as fh:
        r = subprocess.run(args, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT)
    print(f"               · {_dt(t)}")
    if r.returncode:
        raise Stop(f"разбор не прошёл проверку — подробности в {log}")


# ──────────────────────  5. актуальные: прогревы и отзывы  ───────────────────

def step_highlights(data: Path, paid: bool) -> None:
    sig = _load(data / "signals.json")
    if "highlights" in sig:
        print("[5 актуальные] есть, пропускаю")
        return
    ctx = _load(data / "context.json")
    items = ctx.get("highlights") or []
    if not items:
        print("[5 актуальные] папок нет — пропускаю")
        return
    if not paid:
        raise Stop("актуальные не размечены — нужен запрос к Claude (--allow-paid)")
    print("[5 актуальные] прогревы и отзывы")
    t = time.time()
    sig["highlights"] = signals.highlight_signals(
        items, _load(data / "ocr.json"),
        page=_load(data / "page_context.json"), sig=sig)
    print(f"               · {_dt(t)}")
    _save(data / "signals.json", sig)


# ─────────────────────  5¼. темы папок актуальных по названию  ─────────────────

def step_hltopics(data: Path, paid: bool) -> None:
    """Явная ли папка для отзывов, метода, рассказа об авторе (Лана,
    19.11.2026). Один короткий запрос по названиям; без него проверки
    явности не применяются, отчёт остаётся полным."""
    sig = _load(data / "signals.json")
    folders = (sig.get("highlights") or {}).get("folders") or []
    from pipeline import hltopics
    if not folders or hltopics.known(folders) or not paid:
        return
    prof = _load(data / "context.json").get("profile") or {}
    bio = " · ".join(x for x in (prof.get("fullName"), prof.get("biography"))
                     if x)
    print("[5 актуальные] темы папок по названию")
    try:
        topics = hltopics.label([f.get("title") or "" for f in folders], bio)
    except Exception as e:                                       # noqa: BLE001
        print(f"               ⚠ темы папок не получены: {e}")
        return
    for f, t in zip(folders, topics):
        f["topics"] = t
    _save(data / "signals.json", sig)
    print("               " + "; ".join(f"{f.get('title')}: {','.join(t)}"
                                        for f, t in zip(folders, topics)))


# ───────────────────  5½. примеры в «Что добавить» под нишу  ─────────────────

def step_ideals(data: Path, paid: bool) -> None:
    f = data / "niche_ideals.json"
    if f.exists() or not paid:
        return
    from pipeline import niche_ideals
    print("[5 актуальные] примеры под нишу")
    t = time.time()
    try:
        out = niche_ideals.rewrite(_load(data / "page_context.json"))
    except Exception as e:                                       # noqa: BLE001
        # Без них отчёт полный: останутся общие примеры.
        print(f"               ⚠ примеры под нишу не получены: {e}")
        return
    if out:
        _save(f, {"ideals": out})
    print(f"               пунктов {len(out)} · {_dt(t)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("username")
    ap.add_argument("--allow-paid", action="store_true",
                    help="разрешить запросы к Apify и Claude")
    ap.add_argument("--refresh", action="store_true",
                    help="собрать заново, не используя сохранённое")
    ap.add_argument("--redo-ocr", action="store_true",
                    help="перечитать картинки и заново разметить (платно)")
    a = ap.parse_args()
    user = a.username.strip().lstrip("@").rstrip("/").split("/")[-1].lower()
    data = ROOT / "data" / user
    data.mkdir(parents=True, exist_ok=True)
    _env()
    if a.refresh:
        for name in ("context.json", "ocr.json", "transcripts.json",
                     "page_context.json", "signals.json", "profile_raw.json",
                     "niche_ideals.json"):
            (data / name).unlink(missing_ok=True)
    try:
        if a.redo_ocr:
            if not a.allow_paid:
                raise Stop("перечитать картинки — запросы к Claude (--allow-paid)")
            redo_ocr(data)
        step_collect(user, data, a.allow_paid)
        step_transcripts(data, a.allow_paid)
        step_rubric(user, data, a.allow_paid)
        try:
            step_highlights(data, a.allow_paid)
        except Stop:
            raise
        except Exception as e:                                   # noqa: BLE001
            # Без разбора актуальных отчёт всё равно полезен: пункты про
            # актуальные честно скажут, что получить их не удалось.
            print(f"               ⚠ актуальные не разобраны: {e}")
        step_hltopics(data, a.allow_paid)
        step_ideals(data, a.allow_paid)
        # 6. Финальная сборка — бесплатно, с разметкой актуальных.
        print("[6 отчёт]")
        r = subprocess.run([sys.executable, str(ROOT / "run_rubric.py"), user,
                            "--signals-from", str(data / "signals.json")],
                           cwd=ROOT, capture_output=True, text=True)
        tail = [l for l in r.stdout.splitlines()
                if l.startswith(("приложение:", "последняя:"))]
        print("\n".join(tail) or r.stdout[-2000:] + r.stderr[-2000:])
        return r.returncode
    except Stop as e:
        print(f"\nОСТАНОВЛЕНО: {e}", file=sys.stderr)
        return 2
    except Exception as e:                                       # noqa: BLE001
        import traceback
        traceback.print_exc()
        print(f"\nОСТАНОВЛЕНО: внутренняя ошибка ({type(e).__name__})",
              file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
