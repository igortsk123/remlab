---
tier: 1
topic: mesh-run
scope: Прогон мешей — РАБОЧИЙ вариант, старт, остановка
tier2: "../domain/mesh-run-playbook.md"
updated: 2026-12-02
importance: high
source: manual
status: working
source_of_truth: canonical
last_verified: 2026-12-09
review_after: 2027-01-09
---

# Прогон мешей — рабочий вариант и процедура

Что НЕ повторять — Tier 2 §5.

> **С 20–22.11 формы делает TRELLIS.2** (ADR-0455/0461, `tools/scout/salad/trellis/trellis_trial.py`, ворота `tools/scout/rules/circle-origin.json`);
> ниже — ИСТОРИЯ Hunyuan: группа снята 07.11, волн нет (`wave_guard` — `stopped_by_owner`, `~/scout-scenes/wave-guard.log`, 02.12; сверка 28.11 `~/remlab-logs/common-manager/report-sverka-generator.md`).

## История: вариант Hunyuan (образ с 23.10)
- Образ `mesh-hunyuan:memtrim-d8c51952` (`tools/scout/salad/migrate_groups.py:42`); карты ≥16 ГБ кроме 50xx/4090 (ADR-0315/0316);
  группа `mesh-q-low-1` (снята 07.11), SSH-запас не работает; только профиль `demo` (ADR-0314); 0,92 ₽/меш, потолок 2 ₽ (ADR-0370). Деньги — [[mesh-pool]].

> **Путь С (09.12):** пакет = запуск пробы по шаблону владельца (SHA графа в отчёте); ковёр и картина — не меш нейросетью (урок 1274).

## Три команды
- **Старт** (единственный законный): `tools/scout/mesh_wave_start.sh --launch --rub-cap N` (₽ обязателен вручную);
  автоволны — крон `tools/scout/salad/wave_guard.py` (15 мин) по `wave-lease.json` (нехватка — продлевать самим, ADR-0437/0438).
- **Наблюдение:** лог `$MESH_BATCH_LOG`; цена — `tools/scout/salad/mesh_price.py`.
- **Остановка:** `touch ~/scout-scenes/mesh-batch.PAUSE` — выход на границе пачки; конец работы гасит группы сразу
  (`batch_show.py:wave_tail`); `mesh-draining` групп НЕ гасит; срочно — стоп группы через API. Лечение — только `--heal`.

**Перед стартом — чек-лист Tier 2 § 1.**

## Запреты (каждый уже стоил денег или часов)
- **НЕ собирать снимок очереди руками** и не обнулять курсор: он позиционный, новый снимок
  переставит сделанные меши (`tools/scout/mesh_wave_start.sh`).
- **НЕ `kill -9` / `pkill -f`** по конвейеру (сироты, убьёт сессию).
- **НЕ менять образ/ресурсы/GPU у живой группы** — только новой (`tools/scout/salad/recreate_group.py`; ADR-0154). **НЕ удалять с приёмника мимо API** (ADR-0178). **НЕ лечить цвет перегоном
  по seed** — он уходит только в форму (ADR-0145).


**Tier 2:** `../domain/mesh-run-playbook.md` (чек-лист, остановка, тупики с ценой) ·
[[mesh-pipeline]] · [[mesh-pool]] · [[mesh-owner-audit]] · [[pipeline-order]].
