---
tier: 1
topic: mesh-pipeline
scope: 3D-меши — генерация, учёт, приёмка
tier2: "../domain/viz-fidelity-playbook.md"
updated: 2026-12-12
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-09
review_after: 2027-01-09
---

# Конвейер 3D-мешей — Tier 1 сводка

> **КОВРЫ В 3D — НИКОГДА** (TG 4341): ковёр — плоскость с фото; зеркала и картины — кодом. Конвейер 75 — `tools/scout/konveyer/run.py` (ADR-0555, вход ADR-0556).
> **Прежде чем говорить или решать о товаре — журнал:** `python3 -m tools.scout.konveyer.zhurnal_tovara <номер>` (пробы, слова владельца, кадры; `--list` — где конвейер расходится со словом; слово записать — `--zapis`; TG 5204/5209).

**Генератор формы — TRELLIS.2 на Salad** (ADR-0455/0461; драйвер `tools/scout/salad/trellis/trellis_trial.py`,
ворота `tools/scout/rules/circle-origin.json:20` allowed trellis / denied hunyuan). Путь сейчас: вырезка → форма TRELLIS.2 → Ш0 → покраска
(канон `plans/paint-photo-fill-01.md`). Hunyuan3D 2.1 старого каталога (ADR-0131) — волн нет, не показывать (TG 2029).
Пул — [[mesh-pool]]; приёмка — [[mesh-owner-audit]]; прогон — [[mesh-run]]; цвет — [[mesh-color]].
**С 12.12 — три конвейера на одних 51 товарах** (ADR-0557), страница всех моделей с причиной брака; образы — по машинному рецепту (T-14).
**Форма — одна постановка на все конвейеры** (TG 5290–5298, план `forma-postanovka-01`): тело без оторванных кусков → низ → поворот в плане → перёд от камеры фото; мерки формы — в своих осях ДО растяжки по карточке; неясное — «не проверено», не брак.
**Вход** — крупное фото, сторож 512 px (ADR-0452). Вход в пакет — только свежей вырезки с чисткой тени (ADR-0547). Пробы покраски и вырезки — ADR-0454.

**`shape.glb`** (продукт — `model.glb`) полется у принятых (ADR-0233) или старше 14 сут (`dev-disk.json`; условия — `prune_shapes.py:classify`), кроме стоящих в перегон/перекраску.
**Ориентация:** на прод — только решённые (`tools/scout/orient_policy.py`; Tier 2 § «Ориентация мешей»).

**Учёт поколений (ADR-0188…0191).** Меш = строка `mesh_generations`; ревизия держит `current_generation_key`
(`tools/scout/salad/ingest_registry.py`), статус владельца живёт, пока поколение то же.

**Один меш на модель (ADR-0196).** Цвет/ткань — варианты семейства
(`tools/scout/mesh_family.py`, `mesh_family_rep` липкий); в очередь встаёт представитель,
варианты получают его меш и готовность (`tools/scout/mesh_bind.py`). `products.mesh_uri` =
`file://`-путь поколения; отказ владельца → товар без меша (ADR-0190).

**Очередь и старт волны** — [[mesh-run]]: снимок `mesh_priority.py --build-queue`, пересборка — только `tools/scout/mesh_wave_start.sh` (ADR-0241).

**Публикация (ADR-0243):** `mesh_publish.py`; индекс `/test/mesh-pilot10/mesh-index.json` живой.

**Автобрак:** `tools/scout/mesh_ready.py`; `ALIEN_CUT=0` в `tools/scout/salad/pipeline.py`.

**Tier 2:** `../domain/viz-fidelity-playbook.md` (история Hunyuan, ADR-0129…0197).
