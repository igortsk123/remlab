---
tier: 1
topic: mesh-pipeline
scope: 3D-меши — генерация, учёт, приёмка
tier2: "../domain/viz-fidelity-playbook.md"
updated: 2026-12-14
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-14
review_after: 2027-01-09
---

# Конвейер 3D-мешей — Tier 1 сводка

> **КОВРЫ В 3D — НИКОГДА** (TG 4341): ковёр — плоскость с фото; зеркала и картины — кодом. Конвейер 75 — `tools/scout/konveyer/run.py` (ADR-0555, вход ADR-0556).
> **Прежде чем говорить или решать о товаре — журнал:** `python3 -m tools.scout.konveyer.zhurnal_tovara <номер>` (`--list` — расхождения со словом владельца, `--zapis` — записать слово; TG 5204/5209).

**Генераторы — Salad или Clore** (`ploshchadka`, `tools/scout/konveyer/shag_gen.py:PLOSHCHADKI`); ворота перед кругом покраски — `tools/scout/rules/circle-origin.json`; покраска — `plans/paint-photo-fill-01.md`.
Пул — [[mesh-pool]]; приёмка — [[mesh-owner-audit]]; прогон — [[mesh-run]]; цвет — [[mesh-color]].
**Конвейеры к1–к4** — по 75 моделей, брак с пометкой (ADR-0557…0559).
**Страница конвейеров** (`tools/scout/konveyer/stranica_konvejerov.py:pokazat`, TG 2683): карточка на товар к1–к5; «годен» — только человек (P-064), иначе «ждёт глаза»; кубов нет: форма — «покраски нет», нет формы — «модели нет» (P-065); «годен» — только поставленной версии (урок 1364).
**Форма — одна постановка на все конвейеры** (TG 5290–5298, план `forma-postanovka-01`): тело без оторванных кусков → низ → поворот в плане → перёд от камеры фото; мерки — в своих осях ДО растяжки; неясное — «не проверено», не брак.
**Вход** — крупное фото, сторож 512 px (ADR-0452). В пакет — свежая вырезка с чисткой тени (ADR-0547); пробы — ADR-0454.

**Учёт мешей (эпоха Hunyuan, ADR-0188…0243):** поколение — `current_generation_key` (`tools/scout/salad/ingest_registry.py`), статус владельца живёт, пока поколение то же; семья берёт меш представителя (`mesh_bind.py:propagate_family`, ADR-0196); очередь — `mesh_priority.py --build-queue` и `tools/scout/mesh_wave_start.sh` ([[mesh-run]]); публикация — `mesh_publish.py`, «есть годный меш» — `tools/scout/mesh_ready.py`; `shape.glb` — `prune_shapes.py:classify` (принятые или >14 сут); на прод — только решённая ориентация (`tools/scout/orient_policy.py`).

**Tier 2:** `../domain/viz-fidelity-playbook.md` (история Hunyuan, ADR-0129…0197).
