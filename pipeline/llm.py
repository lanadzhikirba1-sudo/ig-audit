#!/usr/bin/env python3
"""
Общая обвязка к модели: клиент, проверка ключа, запрос по строгой схеме.

Вынесено из vision.py, когда появился второй потребитель — semantic.py.
Публичные имена vision.py сохранены как псевдонимы, чтобы ничего не сломать.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL = "claude-opus-5"

#: Секунды на один запрос к модели. Крупные схемы с большим входом отвечают
#: десятки секунд; всё, что дольше, — зависание, а не медленная работа.
REQUEST_TIMEOUT = 180.0

#: Потолок ответа. Разметка тридцати публикаций с десятком полей на каждую
#: не умещалась в 8000 и обрывалась на середине строки — JSON переставал
#: разбираться, и причина была не видна (проверено 21.10.2026).
MAX_TOKENS = 32000


class LLMError(RuntimeError):
    pass


def key_from_env_file() -> str | None:
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("ANTHROPIC_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def validate_key(key: str | None) -> None:
    """Понятная ошибка вместо UnicodeEncodeError из глубины httpx.

    Ключ уходит в HTTP-заголовок, который кодируется в ASCII. Любой
    не-ASCII символ — например, оставшийся в .env плейсхолдер — роняет
    запрос трейсбеком, по которому причину не видно.
    """
    if not key:
        raise LLMError(
            "ANTHROPIC_API_KEY не найден. Положите его в ig-audit/.env "
            "или экспортируйте в окружение. В чат ключ не передавайте."
        )
    if not key.isascii():
        raise LLMError(
            "ANTHROPIC_API_KEY содержит не-ASCII символы — похоже, в .env "
            "остался текст-заполнитель вместо настоящего ключа. Ключ выглядит "
            "как sk-ant-… и состоит только из латиницы, цифр и дефисов."
        )
    if not key.startswith("sk-ant-"):
        raise LLMError(
            "ANTHROPIC_API_KEY не похож на ключ Anthropic: ожидается префикс "
            "sk-ant-. Проверьте, что скопировано значение целиком."
        )


def client():
    try:
        import anthropic
    except ImportError as e:
        raise LLMError(
            "Нет пакета anthropic. Создайте venv внутри ig-audit/ и поставьте:\n"
            "  python3 -m venv .venv && .venv/bin/pip install anthropic Pillow"
        ) from e
    key = os.environ.get("ANTHROPIC_API_KEY") or key_from_env_file()
    validate_key(key)
    # Таймаут обязателен. Без него зависший запрос не завершается никогда:
    # прогон висел 16 часов вместо минуты и не дал ни ошибки, ни результата
    # (проверено 16.10.2026). Молчаливое зависание хуже внятной ошибки.
    return anthropic.Anthropic(api_key=key, timeout=REQUEST_TIMEOUT,
                               max_retries=2)


def ask(cl, model: str, blocks: list[dict], schema: dict) -> dict:
    """Запрос со строгой схемой ответа.

    Схема, а не свободный текст: критерии считаются по булевым признакам и
    долям, которые из прозы надёжно не извлекаются.
    """
    # Потоком: таймаут клиента тогда считается от паузы между кусками
    # ответа, а не от всего ответа. Без потока большой разбор актуальных
    # не укладывался в 3 минуты и обрывался после двух повторов — через
    # 9 минут, на последнем шаге (@avavasilik, 27.10.2026). Зависание
    # по-прежнему ловится: молчание дольше таймаута — ошибка.
    with cl.messages.stream(
        model=model,
        max_tokens=MAX_TOKENS,
        output_config={"format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": blocks}],
    ) as st:
        resp = st.get_final_message()
    # Обрыв по лимиту даёт синтаксически битый JSON. Без явной проверки
    # причина выглядит как «сломался парсер», а не «ответ не поместился».
    if getattr(resp, "stop_reason", None) == "max_tokens":
        raise LLMError(
            f"Ответ не поместился в {MAX_TOKENS} токенов и оборван. "
            f"Уменьшите объём материалов в запросе или разбейте схему "
            f"на несколько проходов."
        )
    for b in resp.content:
        if b.type == "text":
            try:
                return json.loads(b.text)
            except json.JSONDecodeError as e:
                raise LLMError(
                    f"Модель вернула неразбираемый JSON ({e}). "
                    f"Длина ответа {len(b.text)} символов, "
                    f"stop_reason={getattr(resp, 'stop_reason', '?')}."
                ) from e
    raise LLMError("Модель не вернула текстовый блок")
