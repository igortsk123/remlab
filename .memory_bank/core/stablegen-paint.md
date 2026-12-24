---
tier: 1
topic: stablegen-paint
scope: Покраска мешей v3 — этапы, код, статус
tier2: "../plans/paint-photo-fill-01.md"
updated: 2026-12-24
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-09
review_after: 2027-01-09
---

# Покраска мешей — конвейер v3 (Tier 1)

**Новая схема 24.11 — свод правил: [[paint-material-01]] § «ПРАВИЛА НОВОЙ ПОКРАСКИ».**

**Канон — блок «Как сейчас» в начале `plans/paint-photo-fill-01.md` (ADR-0463/0464/0465, владелец TG 1679).**
Описывать конвейер владельцу, в бриф, советнику — только по нему; отменённое не упоминать.

## Этапы (конвейер к5: 06/07)
1. **Форма** — TRELLIS.2 по одному фото фида (Salad 5060 Ti, тяжёлые → 5090). Краска TRELLIS не используется.
2. **Ш0 приёмка формы** — правила `tools/scout/salad/render/form_checks.py` + `form_gate.py` (сам после `tools/ops/forms_render.py --accept`).
3. **03 части** — PartLLM (мягкая), SegviGen (фасады, проба); P3-SAM — эталон (ADR-0460).
4. **04 камера** — силуэт формы ↔ маска фото (`tools/scout/salad/trellis/pose_fit.py`, `camera_check.py`).
5. **06 фото на форму** — проекция камерой 04 на UV (`tex_visible.py`, Lanczos, подгонка регистрации).
6. **Ш8 UltraTex (к5)** — выключен по умолчанию (ADR-0466); в к6/к6т UltraTex — действующий шаг покраски (ADR-0581).
7. **07 заливка** (`tools/scout/salad/trellis/tex_fill.py`) — видимое с фото; невидимое — тон группы материала + зерно фото,
   вид невидимых сторон — по типу (паспорт `paint_policy`, `plans/type-rules-code-01.md`); затем шов (ADR-0465).
8. **Мерки** — строгая доля прошедших, check 07 по итоговой текстуре, 30 известных 3D-моделей.

## Конвейеры к6 / к6т
к6/к6т — граф владельца: форма (Pixal3D / TRELLIS.2) → UltraTex → запекание; цвет к фото, пиксели не переносим. Канон — `plans/k6-trellis-01.md`.

## Деньги и узкие места
06+07 — Salad CPU ≈$0,0003/товар; форма ≈$0,007; UltraTex ≈$0,01. Узкое место — наши ядра → P-072: каждая задача сперва
«Salad или ядра?»; срез кода на Salad = локально (ленивые импорты — в срез, ImportError = отказ).

## Открытое (пауза с 08.12 — фокус владельца на /try, TG 5337)
m4 (`t187/pipeline-1122`): полоса стула, пятна шкафа/комода, ровный тон вазы, UltraTex при `ut_align` uncertain, торшеры; уроки 868–869.
StableGen (`tools/scout/stablegen/`) — архив до ADR-0455.

**Tier 2:** `../plans/paint-photo-fill-01.md` · `../domain/viz-fidelity-playbook.md` · [[mesh-pipeline]].
