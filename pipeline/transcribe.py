#!/usr/bin/env python3
"""
Расшифровка озвучки Reels через Apify.

Зачем вообще. Разметка контента до сих пор читала только подписи. У блога,
где 27 публикаций из 30 — Reels, это означает, что смысл материала остаётся
непрочитанным: в подписи «Пиши слово ПРОМПТ», а весь разбор звучит голосом.
Прогрев, который идёт озвучкой, не засчитывался, а линия определялась
по призыву вместо темы. Ошибка была систематической, а не случайной.

Почему Apify, а не локальный whisper. Сервис самообслуживания не может
зависеть от чьего-то ноутбука: обработка обязана идти на стороне. Акторы
принимают ссылку на ролик и возвращают текст, ffmpeg при этом не нужен
ни локально, ни на сервере.

Акторы community, поэтому список запасных и пустой результат как валидный
исход — то же правило, что в `highlights.py`. Молчание актора не означает,
что в ролике нет речи: это `unrecognized` в паспорте, а не пустая строка.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

from .collect import run_actor

#: Перебираются по порядку. Первый отдавший результат — победил.
#: Цены на 21.10.2026: invideoiq $0.035 за ролик до 10 минут,
#: viralanalyzer $0.015 за минуту.
#: Порядок не случаен: viralanalyzer прямо заявляет whisper, а invideoiq
#: на живом прогоне вернул подпись вместо озвучки — он последний и остаётся
#: только как запасной.
DEFAULT_ACTORS = (
    "viralanalyzer/video-transcriber",
    "tubetext/instagram-reels-transcript",
    "invideoiq/video-transcriber",
)

#: Ключи, под которыми акторы отдают текст и ссылку. Единого формата
#: у community-акторов нет, поэтому разбираем по известным вариантам.
_TEXT_KEYS = ("transcript", "text", "transcription", "caption", "content",
              "subtitles", "srt")
_URL_KEYS = ("url", "videoUrl", "inputUrl", "postUrl", "link", "reelUrl",
             "shortCode", "shortcode", "id")


def _first(d: dict, keys: Iterable[str]) -> str:
    for k in keys:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
        # Некоторые акторы отдают сегменты списком {start, text}.
        if isinstance(v, list) and v and isinstance(v[0], dict):
            parts = [str(x.get("text") or "").strip() for x in v]
            joined = " ".join(p for p in parts if p)
            if joined:
                return joined
    return ""


def _key(url_or_code: str) -> str:
    """Шорткод из ссылки — общий знаменатель для сшивки с постами."""
    s = (url_or_code or "").strip().rstrip("/")
    for marker in ("/reel/", "/p/", "/tv/"):
        if marker in s:
            s = s.split(marker, 1)[1]
            break
    return s.split("/")[0].split("?")[0]


def videos(posts: list[dict], limit: int | None = None) -> list[dict]:
    """Публикации с озвучкой: Reels и видео. Фото и карусели не трогаем."""
    out = []
    for p in posts:
        is_video = p.get("type") == "Video" or p.get("productType") == "clips"
        if not is_video:
            continue
        url = p.get("url") or (f"https://www.instagram.com/reel/{p['shortCode']}/"
                               if p.get("shortCode") else None)
        if url:
            out.append({"shortCode": p.get("shortCode") or _key(url),
                        "url": url,
                        "videoUrl": p.get("videoUrl"),
                        "duration": p.get("videoDuration")})
    return out[:limit] if limit else out


def _looks_like_caption(text: str, caption: str) -> bool:
    """Вернул ли актор подпись вместо озвучки.

    Проверено на живом прогоне 21.10.2026: `invideoiq/video-transcriber`
    отдаёт подпись дословно, включая хэштеги. Без этой проверки подпись
    попала бы в расшифровку и удвоила вес того же текста в разметке —
    молчаливый подлог, который в числах выглядит как успешный разбор.
    """
    def norm(x: str) -> str:
        return " ".join((x or "").split()).lower()
    t, c = norm(text), norm(caption)
    if not t or not c:
        return False
    return t == c or (len(t) > 40 and (t in c or c in t))


#: Пачки. Актор расшифровывает ролики по одному, ~1 мин на ролик: 20 роликов
#: одним запуском — 19 мин (@maria_lazich, 29.10.2026). Пачки по CHUNK идут
#: одновременно. Память не урезаем: у Apify CPU пропорционален памяти, а у
#: актора 4 ГБ = одно ядро. MAX_CHUNKS × 4 ГБ — доля проверки в 64 ГБ аккаунта;
#: не хватит — запуск ждёт в run_actor (01.11.2026).
CHUNK = 3
MAX_CHUNKS = 7


def _chunks(targets: list[dict]) -> list[list[dict]]:
    """Ролики по пачкам, длинные первыми — чтобы пачки кончались вместе."""
    n = min(MAX_CHUNKS, max(1, -(-len(targets) // CHUNK)))
    out: list[list[dict]] = [[] for _ in range(n)]
    load = [0.0] * n
    for t in sorted(targets, key=lambda t: -(t.get("duration") or 60)):
        i = load.index(min(load))
        out[i].append(t)
        load[i] += t.get("duration") or 60
    return [c for c in out if c]


def fetch(posts: list[dict], token: str, *, actors: tuple[str, ...] = DEFAULT_ACTORS,
          limit: int | None = None) -> tuple[dict[str, dict], dict[str, Any]]:
    """Расшифровки по шорткоду и отчёт о прогоне.

    Возвращает три разных исхода, и смешивать их нельзя:

        transcribed  речь распознана, есть текст
        no_speech    речи в ролике нет — это факт о контенте, а не сбой:
                     ролик под музыку
        failed       получить не удалось

    `no_speech` и `failed` различаются в паспорте: из первого можно делать
    вывод («материал без озвучки»), из второго — нельзя.

    Сначала Groq (свой whisper по прямой ссылке на файл, секунды на ролик),
    что не вышло — акторами Apify пачками (01.11.2026).
    """
    targets = videos(posts, limit)
    report: dict[str, Any] = {"requested": len(targets), "attempts": [],
                              "used": None, "billed_minutes": 0.0}
    if not targets:
        return {}, report

    out: dict[str, dict] = {}
    used: list[str] = []
    rest = targets
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if key:
        got, grep_ = fetch_groq(targets, key)
        out.update(got)
        report["attempts"].append(grep_)
        if got:
            used.append(f"groq/{GROQ_MODEL}")
        rest = [t for t in targets if t["shortCode"] not in got]

    if rest:
        captions = {p.get("shortCode"): p.get("caption") or "" for p in posts}
        chunks = _chunks(rest)
        report["chunks"] = len(chunks)
        with ThreadPoolExecutor(max_workers=len(chunks)) as ex:
            parts = list(ex.map(lambda c: _fetch_chunk(c, captions, token, actors),
                                chunks))
        for got, rep in parts:
            out.update(got)
            report["attempts"] += rep["attempts"]
            report["billed_minutes"] += rep["billed_minutes"]
            if rep["used"] and rep["used"] not in used:
                used.append(rep["used"])
    report["used"] = ", ".join(used) or None
    report["billed_minutes"] = round(report["billed_minutes"], 2)
    report["songs"] = drop_songs(out)
    return _fill_missing(out, targets), report


# ─────────────────────────────  песни  ───────────────────────────────────────

#: Whisper распознаёт песню на фоне как речь: «Бесконечное лето…» попадало
#: в озвучку и путало разметку линий и прогрева. Песни вырезаются (Лана,
#: 01.11.2026). Решает модель по фразам: строки, рифма, припев, повторы.
SONG_MODEL = "claude-haiku-4-5-20251001"
SONG_SCHEMA = {
    "type": "object",
    "properties": {"song": {"type": "array", "items": {"type": "string"}}},
    "required": ["song"],
    "additionalProperties": False,
}
_SONG_PROMPT = """Ниже расшифровки озвучки роликов Instagram, разбитые на фразы.
Формат строки: <id> <фраза>. Расшифровка автоматическая: в неё попадает и речь
автора, и текст песни, играющей на фоне.

Верни id фраз, которые являются текстом песни (поются: рифма, строчки куплета,
припев, повторы строк, лирика, не связанная с тем, что автор говорит в кадре).
Речь автора, даже эмоциональную или с цитатой, не отмечай. Сомневаешься —
не отмечай: потерять слова автора хуже, чем оставить строчку песни.

"""


def _phrases(text: str) -> list[str]:
    import re
    out = []
    for p in re.split(r"(?<=[.!?…])\s+", text.strip()):
        w = p.split()
        # Песни часто без знаков препинания — длинный кусок режем по 15 слов.
        for i in range(0, len(w), 15):
            out.append(" ".join(w[i:i + 15]))
    return [p for p in out if p]


def drop_songs(out: dict[str, dict]) -> dict:
    """Вырезает из расшифровок текст песен. Ролик, где была только песня,
    становится no_speech. Сбой модели — расшифровки остаются как есть."""
    rows, lines = {}, []
    for code, v in out.items():
        if v.get("state") != "transcribed":
            continue
        for i, ph in enumerate(_phrases(v["text"])):
            pid = f"{code}.{i}"
            rows[pid] = (code, ph)
            lines.append(f"{pid} {ph}")
    if not lines:
        return {"checked": 0}
    try:
        from .llm import ask, client
        res = ask(client(), SONG_MODEL,
                  [{"type": "text", "text": _SONG_PROMPT + "\n".join(lines)}],
                  SONG_SCHEMA)
    except Exception as e:                          # noqa: BLE001
        print(f"               ⚠ песни не отсеяны: {e}")
        return {"checked": 0, "error": str(e)[:200]}
    song = {x for x in res.get("song") or [] if x in rows}
    touched: dict[str, list[str]] = {}
    for pid, (code, ph) in rows.items():
        touched.setdefault(code, [])
        if pid not in song:
            touched[code].append(ph)
    only_song = 0
    for code, keep in touched.items():
        if not any(pid.startswith(code + ".") for pid in song):
            continue
        v = out[code]
        v["song_phrases"] = sum(1 for pid in song if pid.startswith(code + "."))
        if keep:
            v["text"] = " ".join(keep)
            v["words"] = len(v["text"].split())
        else:
            out[code] = {"state": "no_speech", "text": "", "why": "только песня"}
            only_song += 1
    return {"checked": len(touched), "phrases": len(song), "only_song": only_song}


# ───────────────────────────────  Groq  ──────────────────────────────────────

#: Groq: whisper-large-v3-turbo, $0.04 за час звука, минимум 10 с на запрос;
#: mp4 принимает как есть, файл до 25 МБ, больше — по ссылке. Бесплатный
#: тариф: 20 запросов/мин, 7200 с звука в час — для прода нужен Developer
#: (проверено по console.groq.com/docs 01.11.2026).
GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_MODEL = "whisper-large-v3-turbo"
GROQ_WORKERS = 4
GROQ_MAX_BYTES = 25 * 1024 * 1024
#: Сегмент, где whisper сам считает речь маловероятной, — не речь.
NO_SPEECH_PROB = 0.6
#: Что whisper «слышит» в музыке и тишине: титры из обучающих субтитров.
#: Без фильтра ролик под музыку выглядел бы как озвученный.
_HALLUCINATIONS = ("субтитры сделал", "субтитры создавал", "редактор субтитров",
                   "корректор", "продолжение следует", "спасибо за просмотр",
                   "подписывайтесь на канал", "thanks for watching",
                   "thank you for watching", "amara.org")
_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def fetch_groq(targets: list[dict], key: str) -> tuple[dict[str, dict], dict]:
    """Расшифровки через Groq. Возвращает только ролики с исходом
    transcribed / no_speech; сбойные в словарь не попадают — их доделает Apify."""
    t0 = time.time()
    out: dict[str, dict] = {}
    errors: list[str] = []

    def one(t: dict):
        try:
            return t["shortCode"], _groq_one(t, key)
        except Exception as e:                      # noqa: BLE001
            return t["shortCode"], f"{type(e).__name__}: {str(e)[:120]}"

    with ThreadPoolExecutor(max_workers=GROQ_WORKERS) as ex:
        for code, res in ex.map(one, targets):
            if isinstance(res, dict):
                out[code] = res
            else:
                errors.append(f"{code}: {res}")
    rep = {"actor": f"groq/{GROQ_MODEL}", "ok": bool(out),
           "transcribed": sum(1 for v in out.values() if v["state"] == "transcribed"),
           "no_speech": sum(1 for v in out.values() if v["state"] == "no_speech"),
           "failed": len(errors), "seconds": int(time.time() - t0)}
    if errors:
        rep["errors"] = errors[:5]
    return out, rep


_groq_blocked_until = 0.0


def _groq_one(t: dict, key: str) -> dict:
    if time.time() < _groq_blocked_until:
        raise RuntimeError("Groq: лимит исчерпан")
    src = t.get("videoUrl")
    if not src:
        raise ValueError("нет прямой ссылки на файл")
    fields = {"model": GROQ_MODEL, "response_format": "verbose_json",
              "temperature": "0"}
    res = _groq_post(fields, src, key)

    segs = res.get("segments") or []
    if segs:
        parts = [str(x.get("text") or "").strip() for x in segs
                 if float(x.get("no_speech_prob") or 0) < NO_SPEECH_PROB]
    else:
        parts = [str(res.get("text") or "").strip()]
    # Титры-галлюцинации вырезаются из любого места текста, а не только когда
    # ими исчерпывается ролик (@maria_lazich, 01.11.2026: посреди песни).
    text = " ".join(p for p in parts
                    if p and not any(h in p.lower() for h in _HALLUCINATIONS))
    if len(text) < 3:
        return {"state": "no_speech", "text": ""}
    return {"state": "transcribed", "text": text,
            "lang": res.get("language") or "", "words": len(text.split())}


def _retry(fn):
    """Обрыв соединения при параллельных запросах — не сбой ролика: CDN и Groq
    рвут часть соединений, повтор через пару секунд проходит (01.11.2026)."""
    for attempt in range(4):
        try:
            return fn()
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            if isinstance(e, urllib.error.HTTPError) or attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def _groq_post(fields: dict, src: str, key: str) -> dict:
    """Ролик качается потоком прямо в тело multipart-запроса на диске: в памяти
    не держим ни файл, ни его копию — при 10 проверках одновременно это
    сотни МБ (01.11.2026). Больше 25 МБ — Groq получает ссылку вместо файла."""
    import tempfile
    boundary = uuid.uuid4().hex
    with tempfile.TemporaryFile() as body:
        if not _retry(lambda: _write_body(body, fields, src, boundary)):
            body.seek(0)
            body.truncate()
            _write_body(body, {**fields, "url": src}, None, boundary)
        size = body.tell()
        for attempt in range(6):
            body.seek(0)
            req = urllib.request.Request(GROQ_URL, data=body, method="POST", headers={
                "Authorization": f"Bearer {key}", "User-Agent": _UA,
                "Content-Length": str(size),
                "Content-Type": f"multipart/form-data; boundary={boundary}"})
            try:
                return _retry(lambda: _read_json(req, body))
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503) and attempt < 5:
                    wait = float(e.headers.get("Retry-After") or 0) or 5 * (attempt + 1)
                    # Кончился часовой лимит звука (бесплатный тариф) — не ждём,
                    # ролики сразу уходят в Apify (01.11.2026).
                    if wait > 30:
                        global _groq_blocked_until
                        _groq_blocked_until = time.time() + wait
                        raise RuntimeError(f"Groq: лимит исчерпан на {int(wait)} с")
                    time.sleep(wait)
                    continue
                raise RuntimeError(f"Groq HTTP {e.code}: "
                                   f"{e.read()[:200].decode('utf-8', 'ignore')}")
    raise RuntimeError("Groq: лимит запросов не отпустил")


def _write_body(fh, fields: dict, src: str | None, boundary: str) -> bool:
    """Пишет multipart в fh. False — файл больше лимита Groq."""
    fh.seek(0)
    fh.truncate()
    for k, v in fields.items():
        fh.write((f"--{boundary}\r\nContent-Disposition: form-data; "
                  f"name=\"{k}\"\r\n\r\n{v}\r\n").encode())
    if src:
        fh.write((f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                  f"filename=\"reel.mp4\"\r\nContent-Type: video/mp4\r\n\r\n").encode())
        req = urllib.request.Request(src, headers={"User-Agent": _UA})
        got = 0
        with urllib.request.urlopen(req, timeout=120) as r:
            if int(r.headers.get("Content-Length") or 0) > GROQ_MAX_BYTES:
                return False
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > GROQ_MAX_BYTES:
                    return False
                fh.write(chunk)
        fh.write(b"\r\n")
    fh.write(f"--{boundary}--\r\n".encode())
    return True


def _read_json(req, body=None) -> dict:
    if body is not None:
        body.seek(0)
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.loads(r.read().decode())


def _fetch_chunk(targets: list[dict], captions: dict[str, str], token: str,
                 actors: tuple[str, ...]) -> tuple[dict[str, dict], dict[str, Any]]:
    """Одна пачка роликов через очередь акторов."""
    report: dict[str, Any] = {"attempts": [], "used": None, "billed_minutes": 0.0}
    urls = [t["url"] for t in targets]

    for actor in actors:
        try:
            items = run_actor(actor, _input_for(actor, urls), token)
        except (NameError, TypeError, AttributeError):
            # Опечатка в своём коде не должна выдаваться за сбой актора:
            # именно так `_INPUT_KEY` «не определён» три раза подряд
            # выглядел как отказ трёх разных акторов.
            raise
        except Exception as e:                      # noqa: BLE001
            report["attempts"].append({"actor": actor, "ok": False,
                                       "error": str(e)[:200]})
            continue

        out: dict[str, dict] = {}
        echoed = 0
        billed = 0.0
        for it in items or []:
            if not isinstance(it, dict):
                continue
            code = _key(_first(it, _URL_KEYS))
            if not code:
                continue
            billed += float(it.get("billedMinutes") or 0)

            # Актор сам сообщает, что речи нет, — это валидный исход.
            if (it.get("errorCode") or "").upper() == "NO_SPEECH":
                out[code] = {"state": "no_speech", "text": ""}
                continue
            if it.get("_dataQuality") == "error":
                out[code] = {"state": "failed", "text": "",
                             "why": (it.get("errorMessage") or "")[:160]}
                continue

            text = _first(it, _TEXT_KEYS)
            if not text:
                continue
            # Подпись вместо озвучки — молчаливый подлог, см. ниже.
            if _looks_like_caption(text, captions.get(code, "")):
                echoed += 1
                continue
            out[code] = {"state": "transcribed", "text": text,
                         "lang": it.get("language") or "",
                         "words": it.get("wordCount")}

        report["billed_minutes"] += billed
        got = sum(1 for v in out.values() if v["state"] == "transcribed")
        report["attempts"].append({"actor": actor, "ok": bool(out),
                                   "transcribed": got,
                                   "no_speech": sum(1 for v in out.values()
                                                    if v["state"] == "no_speech"),
                                   "echoed_caption": echoed})
        # Запасной актор пробуется, пока ни один ролик не разобран. Заглушки
        # «не вернулось» ставятся только в самом конце: заполни их здесь —
        # и первый же актор «победит» пустым результатом, а очередь запасных
        # перестанет работать.
        if got or any(v["state"] == "no_speech" for v in out.values()):
            report["used"] = actor
            return out, report

    return {}, report


def _fill_missing(out: dict[str, dict], targets: list[dict]) -> dict[str, dict]:
    """Ролик, по которому ничего не вернулось, — неизвестный исход.

    Молча пропав из словаря, он выглядел бы как успешно разобранный материал
    без озвучки, и паспорт отчитался бы за него как за проверенный.
    """
    for t in targets:
        out.setdefault(t["shortCode"], {"state": "failed", "text": "",
                                        "why": "актор не вернул запись"})
    return out


#: Ключ списка ссылок у каждого актора свой — взято из их схем входа
#: (`/v2/acts/<id>/builds/default`, проверено 21.10.2026). Угаданный ключ
#: актор молча игнорирует и возвращает пустой датасет, поэтому только точные.
_INPUT_KEY = {
    "invideoiq/video-transcriber": "video_urls",
    "viralanalyzer/video-transcriber": "mediaUrls",
    "tubetext/instagram-reels-transcript": "urls",
}


def _input_for(actor: str, urls: list[str]) -> dict:
    key = _INPUT_KEY.get(actor)
    if not key:
        raise ValueError(f"не известен ключ входа для актора {actor!r}")
    return {key: urls}
