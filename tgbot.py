"""
Telegram: бот, мини-приложение и вход на сайте — один аккаунт везде.

Бот: ник или ссылка → проверка; /history — свои проверки. Мини-приложение —
стартовая страница сайта внутри Telegram, вход по подписанному initData.
Сайт — кнопка «Войти через Telegram» (Login Widget); для неё в BotFather
нужен /setdomain с адресом сервиса.

Окружение: TG_BOT_TOKEN, PUBLIC_URL.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import urllib.request
from urllib.parse import parse_qsl

TOKEN = os.environ.get("TG_BOT_TOKEN", "").strip()
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")
#: Ник бота — для кнопки входа на сайте. Узнаётся у Telegram при старте.
BOT_USERNAME = os.environ.get("TG_BOT_USERNAME", "").strip().lstrip("@")
#: Секрет вебхука выводится из токена: чужой POST на /tg/webhook не пройдёт.
WEBHOOK_SECRET = hashlib.sha256(("wh:" + TOKEN).encode()).hexdigest()[:48]

#: Фразы ожидания по шагам проверки (согласованы с Ланой 27.10.2026).
#: Внутри шага идут по кругу; шаг — настоящий, из вывода audit.py.
WAIT = (
    ("Заглядываем в шапку профиля…",
     "Листаем ленту — последние 30 публикаций…",
     "Смотрим актуальные…",
     "Считаем лайки и комментарии…",
     "Читаем текст на слайдах каруселей…"),
    ("Слушаем, что говорится в роликах…",
     "Расшифровываем Reels — подпись это ещё не всё…",
     "Интересная мысль раскрывается, хм…"),
    ("Формулируем, как поняли, о чём на самом деле блог…",
     "Раскладываем публикации по темам…",
     "Ищем, что здесь продаётся…",
     "Проверяем, понятно ли, как купить…",
     "Сверяем цену, состав и пользу продуктов…",
     "Отделяем лид-магниты от продуктов…",
     "Ищем кейсы и отзывы клиентов…"),
    ("Проверяем архитектуру прогрева…",
     "Ищем, чем снимаются сомнения…",
     "Отделяем опыт эксперта от личных историй…"),
    ("Перепроверяем, что ничего не пропустили…",
     "Подбираем формулировки, чтобы было понятно…",
     "Расставляем доработки по важности…",
     "Тормошим разработчиков, чтобы отчёт собирался быстрее…"),
)

HELLO = ("Пришли ник или ссылку на профиль Instagram — разберу шапку, "
         "актуальные, ленту и продукты и покажу, что есть и чего не хватает, "
         "чтобы страница продавала.\n\nТвои проверки — /history.")


def enabled() -> bool:
    return bool(TOKEN and PUBLIC_URL)


def api(method: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read())
    except Exception as e:                                       # noqa: BLE001
        return {"ok": False, "error": str(e)}


def setup() -> None:
    """Вебхук, кнопка меню с мини-приложением, ник бота."""
    global BOT_USERNAME
    if not enabled():
        return
    me = api("getMe", {})
    if me.get("ok"):
        BOT_USERNAME = me["result"].get("username") or BOT_USERNAME
    api("setWebhook", {"url": f"{PUBLIC_URL}/tg/webhook",
                       "secret_token": WEBHOOK_SECRET,
                       "allowed_updates": ["message"]})
    api("setChatMenuButton", {"menu_button": {
        "type": "web_app", "text": "Аудит",
        "web_app": {"url": f"{PUBLIC_URL}/"}}})
    api("setMyCommands", {"commands": [
        {"command": "start", "description": "Как пользоваться"},
        {"command": "history", "description": "Мои проверки"}]})


def check_init_data(init_data: str, max_age: int = 86400) -> dict | None:
    """Пользователь мини-приложения, если подпись initData верна.
    Ключ — HMAC-SHA256("WebAppData", токен)."""
    if not (TOKEN and init_data):
        return None
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    got = pairs.pop("hash", "")
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    want = hmac.new(key, dcs.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(got, want):
        return None
    if time.time() - int(pairs.get("auth_date") or 0) > max_age:
        return None
    try:
        return json.loads(pairs.get("user") or "{}")
    except ValueError:
        return None


def check_login_widget(data: dict, max_age: int = 86400) -> dict | None:
    """Пользователь из Telegram Login Widget, если подпись верна.
    Ключ — SHA256(токен), в отличие от мини-приложения."""
    if not (TOKEN and isinstance(data, dict) and data.get("hash")):
        return None
    pairs = {k: str(v) for k, v in data.items() if k != "hash" and v is not None}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    key = hashlib.sha256(TOKEN.encode()).digest()
    want = hmac.new(key, dcs.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(str(data["hash"]), want):
        return None
    if time.time() - int(pairs.get("auth_date") or 0) > max_age:
        return None
    return {k: data.get(k) for k in ("id", "first_name", "last_name", "username")}


def _markup(buttons):
    return {"inline_keyboard": [[{"text": t, "web_app": {"url": u}}]
                                for t, u in buttons]} if buttons else None


def send(chat_id, text: str, buttons: list[tuple[str, str]] | None = None):
    """Отправить сообщение; вернуть его id (нужен, чтобы потом менять)."""
    payload = {"chat_id": chat_id, "text": text,
               "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = _markup(buttons)
    r = api("sendMessage", payload)
    return (r.get("result") or {}).get("message_id")


def edit(chat_id, message_id, text: str,
         buttons: list[tuple[str, str]] | None = None) -> bool:
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text,
               "disable_web_page_preview": True}
    if buttons:
        payload["reply_markup"] = _markup(buttons)
    r = api("editMessageText", payload)
    # «message is not modified» — не ошибка: текст просто совпал.
    return r.get("ok") or "not modified" in str(r.get("description", ""))


def progress_text(nick: str, state: str, step_i: int, tick: int,
                  started: float | None) -> str:
    """Сообщение ожидания: фраза текущего шага и строка прогресса."""
    if state == "queued" or step_i < 0:
        return f"Проверяем @{nick}\n\nВ очереди — скоро начнём…"
    phrases = WAIT[min(step_i, len(WAIT) - 1)]
    mins = int((time.time() - (started or time.time())) // 60)
    return (f"Проверяем @{nick}\n\n{phrases[tick % len(phrases)]}\n\n"
            f"Шаг {step_i + 1} из {len(WAIT)} · прошло {mins} мин")


def report_url(nick: str) -> str:
    # Через главную: мини-приложение там входит и открывает отчёт.
    return f"{PUBLIC_URL}/?open={nick}"


def handle(update: dict, touch_user, request_audit, history_of, clean_user) -> None:
    msg = update.get("message") or {}
    chat = (msg.get("chat") or {}).get("id")
    frm = msg.get("from") or {}
    text = (msg.get("text") or "").strip()
    if not chat or not text or not frm.get("id"):
        return
    uid = touch_user(frm)
    if text.startswith(("/start", "/help")):
        send(chat, HELLO, [("Открыть аудит", f"{PUBLIC_URL}/")])
        # Отчёт мог быть отдан заранее по нику Telegram — показать сразу.
        ready = [x for x in history_of(uid) if x["state"] == "done"][:5]
        if ready:
            send(chat, "Твой отчёт готов:" if len(ready) == 1 else
                 "Твои отчёты готовы:",
                 [(f"@{x['u']}", report_url(x["u"])) for x in ready])
        return
    if text.startswith("/history"):
        h = [x for x in history_of(uid) if x["state"] == "done"][:10]
        if not h:
            send(chat, "Проверок пока нет. Пришли ник — начнём.")
            return
        send(chat, "Твои проверки:",
             [(f"@{x['u']}", report_url(x["u"])) for x in h])
        return
    nick = clean_user(text)
    if not nick:
        send(chat, "Не похоже на ник Instagram. Пришли ник, например "
                   "goar_bagdasarova, или ссылку на профиль.")
        return
    # Свежий отчёт отправляется сразу; иначе сервер заводит одно сообщение
    # ожидания и сам меняет его по ходу проверки.
    request_audit(uid, nick, chat)


def notify(chats, nick: str, ok: bool, error: str | None,
           msgs: dict | None = None) -> None:
    """Итог проверки — во все чаты, откуда её запросили. Сообщение
    ожидания превращается в итог; если его нет — новое сообщение.
    Сбой клиенту не раскрывается (Лана, 09.11.2026): error идёт только Лане."""
    for chat in chats or []:
        text = (f"Отчёт по @{nick} готов." if ok else
                f"Проверка @{nick} занимает больше времени, чем обычно. "
                f"Пришлём отчёт сюда, как только он будет готов.")
        buttons = [("Открыть отчёт", report_url(nick))] if ok else None
        mid = (msgs or {}).get(chat)
        if not (mid and edit(chat, mid, text, buttons)):
            send(chat, text, buttons)
