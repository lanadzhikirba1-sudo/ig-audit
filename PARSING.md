# Сбор данных Instagram без сервера

Веб-сервис ig-audit-ava на Fly остановлен 15.12.2026. Сбор данных работает локально, сервер для него не нужен.

Нужен `.env` в корне с `APIFY_API_TOKEN`. Для расшифровки, разметки и отчёта ещё нужны `ANTHROPIC_API_KEY` и `GROQ_API_KEY`.
Без `--allow-paid` скрипты ничего не скачивают и работают только с тем, что уже лежит в `data/<ник>/`.

| Что нужно | Команда |
|---|---|
| Только сбор: профиль, посты, ссылки, медиа | `PYTHONPATH=. .venv/bin/python pipeline/collect.py <ник> --allow-paid` |
| Актуальные | `pipeline/highlights.py` |
| Весь цикл до отчёта | `PYTHONPATH=. .venv/bin/python audit.py <ник> --allow-paid` |

Результат сохраняется в `data/<ник>/`, итоговый файл — `context.json`. Папка `data/` в git не попадает.

Чтобы поднять сервис обратно: `fly scale count 1 -a ig-audit-ava`. Том `ig_audit_data` с данными на Fly сохранён. Копия кода и данных прода лежит в `_prod-snapshot-2026-12-15/` (локально, не в git).
