---
tier: 1
topic: etazhi-plans
scope: Этажи — РФ-планы → 3D: чтение нейросетью, проверки, набор
tier2: ../domain/etazhi-vneshnee-issledovanie-2026-11-26.md
last_verified: 2026-12-04
updated: 2026-12-04
importance: high
source: manual
status: working
review_after: 2026-12-10
---

# Этажи: плохие планировки → 3D — Tier 1

Приоритет владельца 26.11 (TG 2958). План — `plans/etazhi-walls-model-01.md`; решения — ADR-0485…0488 (набор, чтение, проверки), 0492/0493 (экзамен, цикл), 0499–0502.

## Как устроено (скрипты — `~/remlab-logs/etazhi-walls/voronka/`; подробно — план)
- Читает агент Opus по подписке (`tools/floorplan/opus_agent.py`, $0; TG 3717) → plan.v1; вход — `tools/floorplan/cleanup.py` (выкл); лист перед моделью /try увеличивается `tools/floorplan/uvelich.py` (с 30.11).
- Привязка `vetka_fit.py`; правка положения (`vetka_correct.py`) — выкл.
- «Проверено» = А (`a_rooms_v2.py`) + Б (`b_check_v2.py`) + состав; паспорт ≤3 % (`passport_sverka.py`). Имена — по словам листа (`words_on_sheet.py`).
- Сторож (ADR-0493): `tools/floorplan/etazhi/storozh.py` + `storozh_rules.json`; живое — снимок по указателю voronka/ZHIVOY (с 02.12 13:01 — `20261202-1155-prompt-3`: запрос v5 + v6/v7 советника владельца, TG 3358; журнал и откат — `ZHIVOY-ZHURNAL.md`; мерка A v5 / B — ~/remlab-logs/algor-manager/prompt, папка run3).
- Контур — по осям стен; чистая площадь = контур минус полтолщины (уроки 1085, 1101, 1172) — сравнивать с листом только её.
- 30.11 (ADR-0519): «Погрешность планировки N %», «подтверждён» ≤5 %; цифра комнаты «2 из 3» — решение ADR-0519, в коде не найдено (сверка 04.12).
- Глаз — `tools/floorplan/etazhi/glaz/BRIEF-glazu-v2r2.md` (TG 4129), эталон `~/remlab-logs/etazhi-walls/glaz/glaz-etalon.tsv`; правки, меняющие ответ, — слепыми парами (урок 1088).
- 28–29.11 (ADR-0499…0501): «готово» — покупателю без человека; экзамен 99 главный.
- 02.12 (ADR-0531; 07.12 промпт и точки — ADR-0540): двери по листу — `tools/floorplan/etazhi/proemy_lista.py`; приёмка — живым туром (урок 1193).
- 29.11 (ADR-0502): плохих в готово ≤5 %, сдвиг от 50 см; проверка общей площадью отклонена.

## Принцип и набор (ADR-0488)
- Ошибки — проверкой наложением и кодом (TG 3485); просьбы владельца — ещё и строкой в запрос, пересматривать (TG 3299); цифра на листе главнее рисунка (TG 3494). 
- Стенд 88 (`~/remlab-logs/etazhi-walls/ru-plans/`); набор 1000 для настройки (`ru_collect_1000.py`).

## Внешнее
- Исследование и записка → tier2.
