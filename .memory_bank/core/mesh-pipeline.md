---
tier: 1
topic: mesh-pipeline
scope: 3D-меши — генерация, учёт, приёмка
tier2: "../domain/viz-fidelity-playbook.md"
updated: 2026-12-02
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-09
review_after: 2027-01-09
---

# Конвейер 3D-мешей — Tier 1 сводка

**Генератор формы — TRELLIS.2 на Salad** (ADR-0455/0461, с 20–22.11; драйвер `tools/scout/salad/trellis/trellis_trial.py`,
ворота `tools/scout/rules/circle-origin.json:20` allowed trellis / denied hunyuan). Путь сейчас: вырезка → форма TRELLIS.2 → Ш0 → покраска
(канон `plans/paint-photo-fill-01.md`). Hunyuan3D 2.1 (ADR-0131) — только старый каталог; волн нет (`wave_guard: stopped_by_owner`, 02.12), не показывать (TG 2029).
Пул — [[mesh-pool]]; приёмка — [[mesh-owner-audit]]; прогон — [[mesh-run]].
История Hunyuan (пост-шаги `batch_show.py:post_steps`, ADR-0129/0133/0143/0182) — Tier 2. Цвет — [[mesh-color]].
**Вход** — крупное фото, сторож 512 px (ADR-0452). Покраска и вырезка (пробы) — ADR-0454, уроки 765–768.

**`shape.glb`** (продукт — `model.glb`) полется у принятых (ADR-0233) или старше 14 сут (`dev-disk.json`; условия — `prune_shapes.py:classify`), кроме стоящих в перегон/перекраску.
**Ориентация:** на прод — только решённые (`tools/scout/orient_policy.py`; Tier 2 § «Ориентация мешей»).

**Учёт поколений (ADR-0188…0191).** Физический меш = строка `mesh_generations`; ревизия держит
`current_generation_key` (`tools/scout/salad/ingest_registry.py`), статус владельца живёт, пока
поколение то же (тест `tools/scout/tests/mesh_owner_audit_dbtest.py`).

**Один меш на модель (ADR-0196).** Цвет/ткань — варианты семейства
(`tools/scout/mesh_family.py`, `mesh_family_rep` липкий); в очередь встаёт представитель,
варианты получают его меш и готовность (`tools/scout/mesh_bind.py`). `products.mesh_uri` =
`file://`-путь поколения; отказ владельца → товар без меша (ADR-0190).

**Очередь и старт волны.** Снимок пишет `mesh_priority.py --build-queue` атомарно, курсор —
`<снимок>.progress.json`; пересборка — только `tools/scout/mesh_wave_start.sh`;
профиль демо — `MESH_QUEUE_PROFILE=demo` (ADR-0241). Подробно — [[mesh-run]].

**Публикация на прод (ADR-0243):** `mesh_publish.py` перед сборкой витрины; индекс
`/test/mesh-pilot10/mesh-index.json` пересобирается по серверу. Только товары банка.

**Автобрак:** `generated` = годный (`tools/scout/mesh_ready.py`); `ALIEN_CUT=0` в `tools/scout/salad/pipeline.py`.

**Tier 2:** `../domain/viz-fidelity-playbook.md` · ADR-0129…0134, 0146, 0168–0178, 0182, 0188–0197.
