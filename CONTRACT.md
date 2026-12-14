# Контракт content-lens → ig-audit

Версия 1 · 04.10.2026

`content-lens` собирает и хранит данные, `ig-audit` считает скоринг. Между
ними — один HTTP-эндпоинт и эта схема.

## Эндпоинт

```
GET /api/audit/export?handle=<username>
Cookie: cl_session=…        — та же сессия, что у остального API
```

`handle` необязателен: без него берётся аккаунт текущего пользователя.

Ответ `200 application/json`. Если аккаунт не выбран или не синхронизирован —
`400` с `{"error": "…"}`.

## Схема

```json
{
  "schema_version": 1,
  "username": "irinarosenn",
  "collected_at": "2026-10-04T09:12:00.000Z",
  "profile": {
    "username": "irinarosenn",
    "fullName": "Ирина Розенн | Поле любви",
    "biography": "…",
    "followersCount": 9862,
    "followsCount": 27,
    "postsCount": 454,
    "verified": false,
    "businessCategoryName": null,
    "externalUrls": ["https://irinarosenn.com/magic"],
    "highlightReelCount": 10
  },
  "highlights": [],
  "posts": [
    {
      "id": "…", "shortCode": "…", "url": "…",
      "timestamp": "2026-07-29T19:28:24.000Z",
      "caption": "…", "hashtags": ["…"],
      "format": "reel",
      "likes": 67, "comments": 1, "views": 2569,
      "isPinned": false, "thumb": "https://…",
      "media": [
        { "type": "image", "url": "https://…" },
        { "type": "video", "url": "https://…", "poster": "https://…" }
      ],
      "latestComments": [{ "user": "…", "text": "…", "ts": "…" }]
    }
  ],
  "landing": null,
  "products": [],
  "sources": { "profile": "apify/instagram-profile-scraper", "posts": "apify/instagram-scraper" }
}
```

## Что откуда берётся

| Поле | Источник | Примечание |
|---|---|---|
| `profile.*` | `instagram-profile-scraper` | `externalUrls` — массив; актор отдаёт объекты `{title, url}`, в контракте остаются только URL |
| `profile.highlightReelCount` | тот же актор | **Только число папок.** Названий актор не отдаёт — проверено 04.10.2026 |
| `posts[]` | `instagram-scraper`, `resultsType=posts` | Нормализованы на стороне content-lens |
| `highlights` | **не из content-lens** | Приходит `[]`. Заполняет `ig-audit/pipeline/highlights.py` отдельным актором — см. ниже |
| `landing`, `products` | **нет источника** | Заполняет сборщик `ig-audit` или паспорт |

## Актуальные: решено отдельным актором

Профильный актор отдаёт только `highlightReelCount`. Названия и содержимое
собирает `ig-audit/pipeline/highlights.py` через community-акторы Apify
(по умолчанию `seemuapps/instagram-highlights-scraper`), логин не требуется.

Форма после нормализации:

```json
{
  "id": "17854360229135492",
  "title": "Магия",
  "cover_url": "https://…",
  "media_count": 12,
  "last_timestamp": 1774800158,
  "stories": [
    { "id": "…", "type": "image", "image_url": "https://…",
      "timestamp": 1774778766, "links": ["https://…"], "mentions": [] }
  ]
}
```

`stories[].links` — свайп-ссылки. Это точки выхода из актуального, то есть
дополнительные данные для блока 4 поверх ссылок шапки.

Критерии `facts.py` принимают и объекты, и простые строки названий.

## Почему адаптирует ig-audit, а не content-lens

1. Нормализация content-lens уже работает в проде — менять её ради второго
   потребителя значит рисковать живым интерфейсом.
2. Контракт отвязывает скоринг от сырой схемы Apify. Акторы меняют поля;
   пусть это ломает один адаптер, а не четырнадцать критериев.
3. `schema_version` даёт обеим сторонам точку синхронизации при изменениях.

## Совместимость

`schema_version` увеличивается при любом несовместимом изменении. `ig-audit`
отказывается работать с неизвестной версией явной ошибкой, а не молча.
