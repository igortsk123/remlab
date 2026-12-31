---
tier: 1
topic: pipeline-order
scope: Порядок конвейера — от фида до расстановки
tier2: "../domain/pipeline-order-details.md"
updated: 2026-12-08
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-31
review_after: 2027-01-07
---

# Порядок конвейера — Tier 1 сводка

**Этап зависит только от предыдущих** (владелец 29.08).

| # | Этап | Чем | На выходе (замер 11.10) |
|---|---|---|---|
| 1 | Фиды → каталог (до него `drawing_dims --cache-only`; кэш негоден → СТОП прогона) | `load3.py` | 22 075 (активных 20 382) |
| 2 | Обогащение GPT: роль, функция, **стиль**, качество | `enrich.py`, `enrich_bridge.py` | — |
| 3 | **Отбор**: наличие, живое фото, цена, обогащение, `quality ≥ 0.65` (`enrich_bridge.py`, `candidates.py`) | `slot_contract.py` | **≈14 360** |
| 4 | **Обрезка фото** | `cutout_sync.py` | вердикт: ok · collage · bad_cutout · tiny_object · photo_too_small (ADR-0452) · unknown |
| 5 | **Очередь мешей** — годное после обрезки, минус мягкий декор | `mesh_queue.demand_from_cut_pool` | **4 669** |
| 6 | Генерация → приёмка → ориентация → «меш есть»; прогон ПОСЛЕ стилей — [[mesh-run]] | `salad/*`, `mesh_ready.py` | — |
| 7 | **Сборка сетов** по стилям; «меш готов» как фильтр — только при `MESH_GATE_PHASE` `hard_new`/`rolling`/`full` (`mesh_ready.py:gate_active`), для разрыва ничьей — всегда (`compose_gates.py:mesh_ready`) | `compose2.py` | 126 комплектов |
| 8 | Судья (по команде, не в ежедневном прогоне): выбивающиеся предметы → замена из запасных | `judge.py` | — |
| 9 | Расстановка под планировку | солвер | сцены — `tools/scout/acceptance-scenes.json` (12.11: 277) |

**Стыки (ADR-0272):** `tools/scout/rules/pipeline-map.json` → `tools/scout/pipeline_map.py` → `/test/pipeline/` — Tier 2.

**Этап 4 — ворота:** срезанное не войдёт в меш. **Очередь ≠ генерация:** генерим только под демо (ADR-0314).

**Банк (ADR-0318)** — писатель `bank_refresh.py` только при целой цепочке (`tools/scout/refresh_daily.sh:bank_chain_ok`); **демо** — `tools/scout/publish_demo.sh` (`--rollback`); **комнаты** — `tools/scout/room_profile.py:CAPABILITIES` — подробно Tier 2.

**13.10 (ADR-0247):** живость фото (`pool_photos`) — ДО стиля, стиль — ДО отбора и вырезки (`tools/scout/refresh_daily.sh`).

**Tier 2:** `../domain/pipeline-order-details.md` · ADR-0131/0133/0134 · [[mesh-pipeline]].
