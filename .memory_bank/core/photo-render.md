---
tier: 1
topic: photo-render
scope: Фото по кнопке — рендер
tier2: "../domain/viz-fidelity-playbook.md"
updated: 2026-12-29
importance: high
source: manual
status: working
source_of_truth: canonical
review_after: "2027-01-15"
last_verified: 2026-12-11
---

# Фото по кнопке — рендер и улучшение

**Поток (ADR-0428), /demo и туры:** 3D → «Сделать фото» → рендер Cycles 2 ракурсов → «Фото» → «Улучшить фото» (нейросеть).

**Где код:** маршруты `tools/scout/draft_service.py` (`POST /render/cycles`), `app/api/trial/[id]/photo/route.ts`; снимок
`tools/scout/render_snapshot.py`; очередь `tools/scout/render_jobs.py`; исполнитель `tools/scout/render_exec.py` по `RENDER_EXECUTOR` из юнита
`tools/scout/systemd/remlab-render.service` (урок 702); рендер `tools/scout/cycles_probe/render_cycles.py` (пресет v6 с 16.12: 128 spp, pct 75,
HDRI + портал, sheen, плетение, 28 мм `--lens-fit`, экспозиция +0,85; ассеты — `data/flat3d/render-assets/`, в ключе кадра и в пакете Salad).
После смены кода/пресета службу `remlab-render` ПЕРЕЗАПУСКАТЬ — версии читаются при старте. «Улучшить» — `tools/scout/improve_mode.py`.

**Машина:** Salad 4090, автостоп 20 мин; заказ человека включает её; заготовка /demo и прогрев тура — за флагами (умолч. ВЫКЛ).
**Фото страницы показа — только заказом `set: "pokaz"`**: с 12.12 `RENDER_PREWARM=0`, очередь тура (SPOOL) не считает — машина простаивает.
Подробно (группа, флаги, пути кадров, заказ из тура, ожидание) — tier2 § «Рендер по кнопке».

**Какое фото в окне (ADR-0434):** только снимок текущего состава — `tools/scout/flat215-demo/index.html:realPubPick` +
`tools/scout/rules/demo-photo-pick.json`. Ключ кадра по комнате — `tools/scout/render_input.py`.
**Сторож кадров:** `tools/scout/cycles_probe/frame_qa.py` (выкл `RENDER_QA_GATE=0`).

**Фото комнат после расстановки на /try (Z87, 28.12):** `Conveyor._foto_posle_fona` → `Worker.tour_foto` → `etazhi/render_foto.zakaz_kadrov` → SPOOL → Salad 4090.
Предмет без товара (`kit: box`) — «нет модели»; подменённая камера — кадр не заказывается; кадр ≈ 0,006 долл., сессия машины ≈ 0,12 долл.; правка комнаты — кадры только её (28.12).
Человек видит «готово N из M» и причины: `render_tour.status_write` → `GET /render/cycles/tour-status` → `lib/trial/foto-status.ts` → `/api/trial/<id>/photos` поле `status`.
Ворота, числа, канал статуса — tier2 § «Фото комнат после расстановки на /try».
