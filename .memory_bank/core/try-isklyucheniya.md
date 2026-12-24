---
tier: 1
topic: try-isklyucheniya
scope: "Исключения /try"
tier2: ../domain/try-isklyucheniya.md
last_verified: 2026-12-20
updated: 2026-12-24
importance: high
source: T-20261220-isklyucheniya (Z97)
status: working
review_after: 2027-01-20
---

# Исключения /try поверх ответа нейросети — Tier 1

- Владелец TG 3704: всё, что делает код вместо ответа нейросети, записано в одном месте — `../domain/try-isklyucheniya.md`, а не ищется по коду.
- Новое исключение или переключение выключателя — сначала строка там; сторож — `tests/floorplan/test_try_isklyucheniya.py`.
- Мебель на балконе пока не показываем (TG 3704).
- Задание партнёра API: «нет» читателя — отказ одним голосом, без экрана «Всё равно попробовать», генерация не списывается; задания людей /try — прежние (Z119, 24.12).
