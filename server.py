#!/usr/bin/env python3
"""
Веб-сервис аудита: пользователи, у каждого своя история проверок.

    GET  /                 стартовая страница: вход, поле для ника, история
    GET  /api/me           кто вошёл и его история
    POST /api/tg-login     вход на сайте через Telegram Login Widget
    POST /api/tg-session   вход из мини-приложения (initData) — ставит cookie
    POST /api/logout
    POST /api/audit        {"username": "..."} — проверить ник
    GET  /audit/<u>        отчёт — только тому, у кого он в истории
    POST /tg/webhook       бот
    GET  /healthz          для Fly
    GET  /busy             сколько проверок в очереди и идёт (для deploy.sh)
    POST /admin/retry      {"username": "..."} — перезапуск застрявшей проверки,
                           только с самой машины (retry.py)

Сбой проверки клиенту не показывается (решение Ланы, 09.11.2026): ему
приходит «занимает больше времени», в истории проверка висит как идущая,
подробности и лог уходят Лане. Застрявшая проверка лежит в
data/<ник>/stuck.json; перезапуск — python3 retry.py <ник>, отчёт придёт
в те же чаты.

Идущие и ждущие проверки пишутся в data/_jobs.json: после рестарта машины
(деплой, падение) сервер ставит их обратно в очередь и доделывает из
сохранённых шагов, не оплачивая собранное снова (29.10.2026: деплой
посреди проверки убил её молча, в боте осталось «в процессе»).

Пользователь — это аккаунт Telegram: один и тот же в боте, мини-приложении
и на сайте (решение Ланы, 27.10.2026). Запускать проверки может любой.

Каждый запрос ника — новая полная проверка, даже если отчёт свежий
(решение Ланы, 29.10.2026: прежний отчёт после правок профиля или
обновления сервиса вводил в заблуждение). Каждый повтор платный.

Проверок одновременно — не больше MAX_PARALLEL (решение Ланы, 29.10.2026:
люди не должны ждать друг друга часами). Потолок задают память машины
(одна проверка ≈ 260 МБ, замер 29.10) и Apify (32 одновременных запуска
акторов на тарифе, проверка держит до трёх).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import tgbot

ROOT = Path(__file__).resolve().parent
# DATA_DIR — только для локальных проверок; на Fly /app/data → том.
DATA = Path(os.environ.get("DATA_DIR") or ROOT / "data")
USERS = DATA / "_users.json"
JOBS = DATA / "_jobs.json"
#: Отчёты, отданные человеку по нику Telegram до его первого входа:
#: {"ник_telegram": ["ник_instagram", ...]}. Пользователь заводится по id,
#: а id неизвестен, пока человек сам не зайдёт. Применяется один раз.
GRANTS = DATA / "_grants.json"
#: Сколько раз доделывать проверку после рестартов. Если машину роняет
#: сама проверка (память), бесконечный круг рестартов хуже отказа.
MAX_RESUMES = 2
HOME = ROOT / "ui" / "home.html"
PORT = int(os.environ.get("PORT", "8080"))
SESSION_DAYS = 30
#: Ключ подписи сессий — из токена бота: отдельный секрет не нужен,
#: а смена токена разлогинивает всех, как и должно быть.
SESSION_KEY = hashlib.sha256(("session:" + tgbot.TOKEN).encode()).digest()

STEPS = (("[1 сбор]", "Собираем профиль, публикации и актуальные"),
         ("[2 озвучка]", "Расшифровываем ролики"),
         ("[3–4 разметка]", "Разбираем линии, продукты и признаки"),
         ("[5 актуальные]", "Разбираем актуальные"),
         ("[6 отчёт]", "Собираем отчёт"))

USER_RE = re.compile(r"^[a-z0-9._]{1,30}$")
jobs: dict[str, dict] = {}            # ник → идущая проверка
work: "queue.Queue[str]" = queue.Queue()
#: Сколько проверок идёт одновременно. По умолчанию одна: на 512 МБ
#: вторая не помещается. Поднимать вместе с памятью машины (fly.toml).
PARALLEL = max(1, int(os.environ.get("MAX_PARALLEL") or 1))
lock = threading.Lock()
#: Куда писать о любой сложной ситуации: проверка не прошла или прочитаны
#: не все материалы (решение Ланы, 29.10.2026). Чат Ланы в Telegram.
ADMIN_CHAT = os.environ.get("ADMIN_CHAT", "").strip()
#: Кому не показывать блоки «Следующий шаг — упаковать…» и CustDev
#: (id Telegram через запятую). Daria — решение Ланы, 29.10.2026.
HIDE_CONSULT = {x.strip() for x in os.environ.get("HIDE_CONSULT_FOR", "").split(",")
                if x.strip()}


def tell_admin(text: str) -> None:
    if ADMIN_CHAT:
        tgbot.send(ADMIN_CHAT, text)


_API_ERR = re.compile(r"Error code: (\d+).*?'message': '([^']+)'")


def log_hint(nick: str) -> str:
    """Первая ошибка внешнего API из лога: «не удалось прочитать картинки»
    само по себе прячет настоящую причину (09.11: истёк ключ Anthropic)."""
    try:
        m = _API_ERR.search((DATA / nick / "service.log").read_text(encoding="utf-8"))
    except OSError:
        return ""
    return f"\nПричина в логе: {m.group(1)} {m.group(2)}" if m else ""


def park(nick: str, j: dict) -> None:
    """Проверка не прошла: клиент ждёт, Лана разбирается."""
    (DATA / nick).mkdir(parents=True, exist_ok=True)
    (DATA / nick / "stuck.json").write_text(json.dumps(
        {"at": time.time(), "chats": j.get("chats"), "msgs": j.get("msgs"),
         "error": j.get("error")}, ensure_ascii=False), encoding="utf-8")
    tell_admin(f"@{nick}: проверка не прошла — {j.get('error')}.{log_hint(nick)}\n"
               f"Клиенту написано, что проверка задерживается.\n"
               f"Лог: data/{nick}/service.log\n"
               f"Перезапустить: python3 retry.py {nick}")


# ───────────────────────────────  пользователи  ──────────────────────────────

def _load_users() -> dict:
    try:
        return json.loads(USERS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


users: dict = {}


def _save_users() -> None:
    tmp = USERS.with_suffix(".tmp")
    tmp.write_text(json.dumps(users, ensure_ascii=False), encoding="utf-8")
    tmp.replace(USERS)


def touch_user(tg: dict) -> str:
    """Завести или обновить пользователя по данным Telegram. Вернуть id."""
    uid = str(tg.get("id"))
    with lock:
        u = users.setdefault(uid, {"history": [], "since": time.time()})
        u["name"] = " ".join(x for x in (tg.get("first_name"),
                                         tg.get("last_name")) if x)
        u["tg"] = tg.get("username") or ""
        _apply_grants(u)
        _save_users()
    return uid


def _apply_grants(u: dict) -> None:
    """Добавить в историю отчёты, отданные по нику Telegram. Под lock."""
    tg = (u.get("tg") or "").lower()
    if not tg:
        return
    try:
        grants = json.loads(GRANTS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    key = next((k for k in grants if k.lstrip("@").lower() == tg), None)
    if not key:
        return
    have = {x["u"] for x in u["history"]}
    for nick in grants.pop(key):
        if nick not in have:
            u["history"].insert(0, {"u": nick, "at": time.time()})
    tmp = GRANTS.with_suffix(".tmp")
    tmp.write_text(json.dumps(grants, ensure_ascii=False), encoding="utf-8")
    tmp.replace(GRANTS)


def add_history(uid: str, nick: str) -> None:
    with lock:
        h = users.setdefault(uid, {"history": []})["history"]
        h[:] = [x for x in h if x["u"] != nick]
        h.insert(0, {"u": nick, "at": time.time()})
        _save_users()


def owns(uid: str | None, nick: str) -> bool:
    with lock:
        return bool(uid) and any(x["u"] == nick for x in
                                 (users.get(uid) or {}).get("history", []))


def sign(uid: str) -> str:
    ts = str(int(time.time()))
    mac = hmac.new(SESSION_KEY, f"{uid}.{ts}".encode(), hashlib.sha256).hexdigest()
    return f"{uid}.{ts}.{mac}"


def unsign(val: str) -> str | None:
    try:
        uid, ts, mac = val.split(".")
    except ValueError:
        return None
    want = hmac.new(SESSION_KEY, f"{uid}.{ts}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, want):
        return None
    if time.time() - int(ts) > SESSION_DAYS * 86400:
        return None
    return uid


# ─────────────────────────────────  очередь  ─────────────────────────────────

def clean_user(raw: str) -> str:
    """Ник из «@ник», «ник» или ссылки на профиль."""
    s = (raw or "").strip()
    s = re.sub(r"^https?://(www\.)?instagram\.com/", "", s, flags=re.I)
    s = s.split("?")[0].strip("/").split("/")[0].lstrip("@").lower()
    return s if USER_RE.match(s) else ""


def finished(nick: str) -> Path | None:
    """Отметка полностью прошедшей проверки. app.html для этого не годится:
    его собирает и промежуточный шаг, ещё без разбора актуальных."""
    f = DATA / nick / "done.json"
    return f if f.exists() and (DATA / nick / "app.html").exists() else None



def _save_jobs() -> None:
    """Живые проверки — на том. Вызывать под lock."""
    live = {n: {k: j.get(k) for k in ("chats", "msgs", "queued_at", "resumes")}
            for n, j in jobs.items() if j["state"] in ("queued", "running")}
    tmp = JOBS.with_suffix(".tmp")
    tmp.write_text(json.dumps(live, ensure_ascii=False), encoding="utf-8")
    tmp.replace(JOBS)


def resume_jobs() -> None:
    """После рестарта: оборванные проверки — снова в очередь, по порядку."""
    try:
        saved = json.loads(JOBS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    gave_up = []
    with lock:
        for nick, s in sorted(saved.items(), key=lambda x: x[1].get("queued_at") or 0):
            chats = [int(c) for c in s.get("chats") or []]
            msgs = {int(c): m for c, m in (s.get("msgs") or {}).items()}
            resumes = (s.get("resumes") or 0) + 1
            j = jobs[nick] = {"state": "queued", "step": "В очереди", "step_i": -1,
                              "chats": chats, "msgs": msgs, "resumes": resumes,
                              "queued_at": s.get("queued_at") or time.time()}
            if resumes > MAX_RESUMES:
                j.update(state="failed", error="проверка несколько раз прервалась")
                gave_up.append(dict(j, nick=nick))
            else:
                work.put(nick)
        _save_jobs()
    for j in gave_up:
        park(j["nick"], j)
        tgbot.notify(j["chats"], j["nick"], False, j["error"], j["msgs"])
    if saved:
        print(f"после рестарта: доделываем {len(saved) - len(gave_up)}, "
              f"сняли {len(gave_up)}")


def retry_audit(nick: str) -> str:
    """Перезапуск застрявшей проверки Ланой: в очередь с чатами клиента."""
    stuck = DATA / nick / "stuck.json"
    if not stuck.exists():
        return f"@{nick}: застрявшей проверки нет"
    with lock:
        j = jobs.get(nick)
        if j and j["state"] in ("queued", "running"):
            return f"@{nick}: уже в работе"
        jobs[nick] = {"state": "queued", "step": "В очереди", "step_i": -1,
                      "chats": [], "msgs": {}, "queued_at": time.time()}
        _save_jobs()
    work.put(nick)
    return f"@{nick}: поставлена в очередь, итог придёт клиенту"


def request_audit(uid: str, nick: str, chat=None) -> dict:
    """Проверка ника для пользователя: всегда новая, в общую очередь."""
    add_history(uid, nick)
    with lock:
        j = jobs.get(nick)
        new = not (j and j["state"] in ("queued", "running"))
        if new:
            j = jobs[nick] = {"state": "queued", "step": "В очереди",
                              "step_i": -1, "chats": [], "msgs": {},
                              "queued_at": time.time()}
        if chat and chat not in j["chats"]:
            j["chats"].append(chat)
        _save_jobs()
        out = {k: v for k, v in j.items() if k not in ("chats", "msgs")}
        state, step_i, started = j["state"], j["step_i"], j.get("started")
    if chat:
        # Одно сообщение ожидания на чат: дальше его меняет ticker().
        mid = tgbot.send(chat, tgbot.progress_text(nick, state, step_i, 0, started))
        if mid:
            with lock:
                jobs[nick]["msgs"][chat] = mid
                _save_jobs()
        # Мини-приложение закрывается, только если прогресс виден в чате
        # (Лана, 19.11.2026).
        out["in_chat"] = bool(mid)
    if new:
        work.put(nick)
    return out


def ticker() -> None:
    """Раз в 3 секунды меняет сообщения ожидания в Telegram (Лана, 27.10).
    Лимит Telegram — около 30 сообщений в секунду на бота, то есть
    одновременно ждущих чатов до ~90; дальше нужен шаг реже."""
    tick = 0
    while True:
        time.sleep(3)
        tick += 1
        with lock:
            live = [(n, dict(j), dict(j.get("msgs") or {})) for n, j in jobs.items()
                    if j["state"] in ("queued", "running") and j.get("msgs")]
        for nick, j, msgs in live:
            text = tgbot.progress_text(nick, j["state"], j.get("step_i", -1),
                                       tick, j.get("started"))
            for chat, mid in msgs.items():
                tgbot.edit(chat, mid, text)


def worker() -> None:
    while True:
        nick = work.get()
        with lock:
            jobs[nick].update(state="running", step="Начинаем", step_i=0,
                              started=time.time())
            _save_jobs()
        log = DATA / nick / "service.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        args = [sys.executable, str(ROOT / "audit.py"), nick, "--allow-paid"]
        # Есть прошлый отчёт — собираем заново. Нет отчёта, но есть
        # части прошлого прогона — доделываем, не оплачивая собранное снова.
        # Оборванный рестартом прогон сюда попадает без done.json, то есть
        # доделывается: --refresh стёр старое в самом начале.
        if finished(nick):
            args.append("--refresh")
        (DATA / nick / "done.json").unlink(missing_ok=True)
        (DATA / nick / "held.json").unlink(missing_ok=True)
        # Застрявшая прошлая проверка: её ждущие получат итог этой.
        stuck = DATA / nick / "stuck.json"
        if stuck.exists():
            try:
                s = json.loads(stuck.read_text(encoding="utf-8"))
            except ValueError:
                s = {}
            with lock:
                j = jobs[nick]
                for c in s.get("chats") or []:
                    c = int(c)
                    if c not in j["chats"]:
                        j["chats"].append(c)
                for c, m in (s.get("msgs") or {}).items():
                    j["msgs"].setdefault(int(c), m)
                _save_jobs()
            stuck.unlink(missing_ok=True)
        held = False
        try:
            with log.open("w", encoding="utf-8") as fh:
                p = subprocess.Popen(args, cwd=ROOT, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True)
                for line in p.stdout:
                    fh.write(line)
                    fh.flush()
                    for i, (prefix, label) in enumerate(STEPS):
                        if line.startswith(prefix):
                            with lock:
                                jobs[nick].update(step=label, step_i=i)
                    if line.startswith("ОСТАНОВЛЕНО:"):
                        with lock:
                            jobs[nick]["error"] = line.split(":", 1)[1].strip()
                p.wait()
            ok = (p.returncode == 0 and (DATA / nick / "app.html").exists()
                  and not (DATA / nick / "ocr_failed.json").exists())
            if (DATA / nick / "ocr_failed.json").exists():
                with lock:
                    jobs[nick]["error"] = "не удалось прочитать текст с картинок"
            gaps = []
            try:
                gaps = json.loads((DATA / nick / "gaps.json").read_text(
                    encoding="utf-8")).get("unread") or []
            except (OSError, ValueError):
                pass
            # Не все материалы прочитаны — отчёт пользователю не отдаём,
            # решает Лана: python3 release.py <ник> (29.10.2026).
            held = ok and bool(gaps)
            if held:
                with lock:
                    j = jobs[nick]
                    (DATA / nick / "held.json").write_text(json.dumps(
                        {"at": time.time(), "chats": j.get("chats"),
                         "msgs": j.get("msgs"), "unread": gaps},
                        ensure_ascii=False), encoding="utf-8")
                tell_admin(f"@{nick}: отчёт собран, но прочитано не всё — "
                           f"пользователю не отправлен.\n• " + "\n• ".join(gaps)
                           + f"\nОтправить: python3 release.py {nick}")
            elif ok:
                (DATA / nick / "done.json").write_text(
                    json.dumps({"at": time.time()}), encoding="utf-8")
            with lock:
                jobs[nick].update(state="held" if held else "done" if ok else "failed",
                                  error=None if ok else (jobs[nick].get("error")
                                                         or "ошибка на нашей стороне"))
        except Exception as e:                                   # noqa: BLE001
            with lock:
                jobs[nick].update(state="failed", error=str(e))
        finally:
            with lock:
                j = dict(jobs[nick])
                _save_jobs()
            if j["state"] == "failed":
                park(nick, j)
            if j["state"] != "held":
                tgbot.notify(j.get("chats"), nick, j["state"] == "done",
                             j.get("error"), j.get("msgs"))
            work.task_done()


def history_of(uid: str) -> list[dict]:
    with lock:
        items = list((users.get(uid) or {}).get("history", []))
        live = {n: dict(j) for n, j in jobs.items()}
    out = []
    for it in items:
        nick = it["u"]
        j = live.get(nick) or {}
        ctx = {}
        try:
            ctx = json.loads((DATA / nick / "context.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        app = DATA / nick / "app.html"
        state = j.get("state") if j.get("state") in ("queued", "running") else (
            "done" if finished(nick) else
            "running" if ((DATA / nick / "held.json").exists()
                          or (DATA / nick / "stuck.json").exists()) else
            (j.get("state") or "failed"))
        if state == "running" and not j.get("step"):
            j["step"] = "Проверяем отчёт"
        # Место в очереди: сколько проверок стоит раньше этой, плюс одна
        # из идущих, если все места заняты.
        ahead = None
        if state == "queued":
            mine = j.get("queued_at") or 0
            earlier = sum(1 for n, x in live.items() if n != nick
                          and x.get("state") == "queued"
                          and (x.get("queued_at") or 0) < mine)
            running = sum(1 for x in live.values() if x.get("state") == "running")
            ahead = earlier + max(0, running - PARALLEL + 1)
        out.append({"u": nick, "name": (ctx.get("profile") or {}).get("fullName") or "",
                    "at": app.stat().st_mtime if app.exists() else it["at"],
                    "state": state, "step": j.get("step"), "ahead": ahead,
                    "error": None})
    return out


# ──────────────────────────────────  HTTP  ───────────────────────────────────

class H(BaseHTTPRequestHandler):
    server_version = "ig-audit"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.command, self.path.split("?")[0]))

    def _send(self, code: int, body: bytes, ctype: str, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data, extra=None):
        self._send(code, json.dumps(data, ensure_ascii=False).encode(),
                   "application/json; charset=utf-8", extra)

    def _uid(self) -> str | None:
        """Кто вошёл: cookie сессии или подпись мини-приложения."""
        c = cookies.SimpleCookie(self.headers.get("Cookie") or "")
        if c.get("sid"):
            uid = unsign(c["sid"].value)
            if uid:
                return uid
        tg = tgbot.check_init_data(self.headers.get("X-TG-Init") or "")
        return touch_user(tg) if tg and tg.get("id") else None

    def _session(self, uid: str) -> dict:
        return {"Set-Cookie": f"sid={sign(uid)}; Path=/; "
                              f"Max-Age={SESSION_DAYS * 86400}; HttpOnly; "
                              "Secure; SameSite=Lax"}

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/healthz":
            return self._send(200, b"ok", "text/plain")
        if path == "/busy":
            with lock:
                n = sum(1 for j in jobs.values() if j["state"] in ("queued", "running"))
            return self._json(200, {"busy": n})
        if path == "/":
            return self._send(200, HOME.read_bytes(), "text/html; charset=utf-8")
        if path == "/api/me":
            uid = self._uid()
            if not uid:
                return self._json(200, {"user": None,
                                        "bot": tgbot.BOT_USERNAME})
            with lock:
                u = dict(users.get(uid) or {})
            return self._json(200, {"user": {"id": uid, "name": u.get("name"),
                                             "tg": u.get("tg")},
                                    "bot": tgbot.BOT_USERNAME,
                                    "history": history_of(uid)})
        m = re.match(r"^/audit/([^/]+)/?$", path)
        if m:
            nick = clean_user(m.group(1))
            f = DATA / nick / "app.html"
            uid = self._uid()
            if nick and finished(nick) and owns(uid, nick):
                body = f.read_bytes()
                if uid in HIDE_CONSULT:
                    # Шаблон не рисует блоки, если ссылки пусты.
                    body = re.sub(rb'"(consult|custdev)": ?\{[^{}]*\}',
                                  rb'"\1": null', body)
                return self._send(200, body, "text/html; charset=utf-8")
            # Нет входа или чужой отчёт: на главную, там вход и своя история.
            return self._send(302, b"", "text/plain",
                              {"Location": f"/?open={nick}"})
        return self._send(404, b"not found", "text/plain")

    def do_POST(self):
        path = self.path.split("?")[0]
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(min(n, 20_000)).decode("utf-8", "replace")
        try:
            body = json.loads(raw) if raw.strip() else {}
        except ValueError:
            body = {}

        if path == "/admin/retry":
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                return self._send(403, b"forbidden", "text/plain")
            nick = str(body.get("username") or "").lstrip("@").lower()
            return self._json(200, {"result": retry_audit(nick)})

        if path == "/tg/webhook":
            if not tgbot.enabled() or not hmac.compare_digest(
                    self.headers.get("X-Telegram-Bot-Api-Secret-Token") or "",
                    tgbot.WEBHOOK_SECRET):
                return self._send(403, b"forbidden", "text/plain")
            threading.Thread(target=tgbot.handle, daemon=True,
                             args=(body, touch_user, request_audit,
                                   history_of, clean_user)).start()
            return self._send(200, b"ok", "text/plain")

        if path == "/api/tg-login":
            tg = tgbot.check_login_widget(body)
            if not tg:
                return self._json(403, {"error": "Не удалось войти через Telegram"})
            uid = touch_user(tg)
            return self._json(200, {"ok": True}, self._session(uid))

        if path == "/api/tg-session":
            tg = tgbot.check_init_data(self.headers.get("X-TG-Init") or "")
            if not tg or not tg.get("id"):
                return self._json(403, {"error": "Нет данных Telegram"})
            uid = touch_user(tg)
            return self._json(200, {"ok": True}, self._session(uid))

        if path == "/api/logout":
            return self._json(200, {"ok": True},
                              {"Set-Cookie": "sid=; Path=/; Max-Age=0"})

        if path == "/api/audit":
            uid = self._uid()
            if not uid:
                return self._json(401, {"error": "Войди через Telegram"})
            nick = clean_user(body.get("username") or "")
            if not nick:
                return self._json(400, {"error": "Не похоже на ник Instagram"})
            # Из мини-приложения и с сайта — тоже с сообщениями в личку бота:
            # id пользователя Telegram = id личного чата. Без этого не было ни
            # «Проверяем…», ни «Отчёт готов» (Лана, 02.11.2026). Кто бота не
            # запускал, тому Telegram не даст написать — send вернёт None.
            chat = int(uid) if uid.isdigit() else None
            return self._json(200, {"u": nick, **request_audit(uid, nick, chat)})
        return self._send(404, b"not found", "text/plain")


def main() -> None:
    global users
    DATA.mkdir(parents=True, exist_ok=True)
    users = _load_users()
    resume_jobs()
    for _ in range(PARALLEL):
        threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=tgbot.setup, daemon=True).start()
    threading.Thread(target=ticker, daemon=True).start()
    print(f"ig-audit на :{PORT}, пользователей {len(users)}, "
          f"бот {'@' + tgbot.BOT_USERNAME if tgbot.BOT_USERNAME else 'не настроен'}")
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()


if __name__ == "__main__":
    main()
