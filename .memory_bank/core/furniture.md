---
tier: 1
topic: furniture
scope: Мебель — сеты, визуализация
tier2: "../domain/viz-fidelity-playbook.md"
updated: 2026-11-19
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-11-18
review_after: 2026-12-05
---

# Мебельный трек — Tier 1 сводка

**Статус:** разведка в `tools/scout/`; в app-слое — корзина сертификата `lib/basket/basket.ts` (demo-16), подбор сетов там не начат (ADR-0042); конфигуратор `/flat` — [[apartment-configurator]].

- **Каталог**: dev-БД `remlab-devdb`, cron 10:40 UTC `refresh_daily.sh`. Состав/дыры — [[catalog]] (`../core/catalog.md`).
- **Сеты**: v2 «как дизайнер» (ADR-0044/0046); «сперва допустимость, потом красота» (ADR-0064..0066): пропорции и
  подтип жёстко фильтруют до скоринга (`proportions.json`, `item_function.py`), ковёр по двум схемам или его нет.
- **Стили** (ADR-0047/0048): 6 паспортов + стиль-скор → `sets3.json`; судья, замены. `../domain/interior-styles.md`.
- **Состав от посадочных групп (ADR-0074)**: группа по площади диктует состав; столик 55–75% дивана; обеденная — при
  свободном регионе по числу мест 2 → 3 м², 4 → 6 м², 6 → 8 м² (`services/planner-solver/rules/zones.json:dining_region_m2`); поле `group` в сете.
- **Расстановка**: дефолт **zoned** (ADR-0075, приёмка 239 vs 119 из 252) — см. [[layout]].
- **Визуализация — двухпроходная (28.08, ADR-0128..0130):** проход А — сценовый z-buffer
  рендер 3D-моделей товаров (`scene_mesh.py`; приёмка `mesh_gate`, фронт — `mesh_front`+`orient_selftest`, VLM-фоллбэк — `tools/scout/orient_worker.py:61`); проход Б — «только улучшить» (с 17.10 gpt-image-2.5-sunburst medium — `tools/scout/systemd/remlab-render.service`; промпт improve-v3 по умолчанию, в сервисе v4 по `IMPROVE_PROMPT=v4` — ADR-0302/0305, Tier 2). Ремонт по кропам
  (ADR-0127) — страховка. Демо — [[demo-planner]] (на плане — SVG-схемы, `index.html:shape`).
- **В списке = в 3D (ADR-0417):** ткани — `tools/scout/textile_abstract.py`; мерка — `tools/scout/priced_vs_3d.py`.
- **Меши:** форма — TRELLIS.2 на Salad (ADR-0455/0461, с 20–22.11; Hunyuan3D 2.1 ADR-0131 — старый каталог) — [[mesh-pipeline]]. **А4/А6:** `viz_qa.py` гейтит батчи (exit 3); A/B `viz_ab.py`.

**Фото нейросети:** sunburst medium (ADR-0302, бенч 07.11 подтвердил); досъёмка — `tools/scout/publish_demo.sh`.
**Растения:** ADR-0423/0426. **Камера рендера:** ADR-0424. Сцена 3D — [[apartment-configurator]].
**Tier 2** (там и ветка B, ADR-0061..0063): `../domain/viz-fidelity-playbook.md` · `../domain/lr-composition-guide.md` · `../domain/integrations.md`.
