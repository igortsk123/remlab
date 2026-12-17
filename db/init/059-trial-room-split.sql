-- Разрез комнаты новой стеной в туре пробы (план Z44, К9; владелец TG 6501 «Стена» как в макете): человек рисует стену от стены до стены,
-- комната делится на две. Часть А — штатная правка исходной комнаты (`contour`, строка с её `room_key`), часть Б — НОВАЯ комната: своя
-- строка `trial_room_edits` с новым `src_id` (`s` + 8 знаков `request_id`) и этим столбцом. `split` = {"of": "<room_key родителя>",
-- "line": [[x, y], [x, y]]} (см, координаты панели; концы линии на контуре родителя): по нему воркер (`tools/floorplan/room_edits.py`)
-- создаёт комнату Б и полосу стены в панели, а страница рисует разрез из черновика. null — обычная правка. Обе строки пишутся в одной
-- транзакции под замком задания; снятие разреза до «Подтвердить планировку» удаляет неподтверждённую дочернюю строку (`dropRoomDraft`).
-- Только добавление: данные не удаляются. Файл применяется на КАЖДОМ деплое — всё идемпотентно. Перед применением на проде — pg_dump.
-- Откат (только руками, после pg_dump):
--   alter table trial_room_edits drop constraint if exists trial_room_edits_split_chk;
--   alter table trial_room_edits drop column if exists split;

alter table trial_room_edits add column if not exists split jsonb;

alter table trial_room_edits drop constraint if exists trial_room_edits_split_chk;
alter table trial_room_edits add constraint trial_room_edits_split_chk
  check (split is null or (jsonb_typeof(split) = 'object' and jsonb_typeof(split->'of') = 'string'
    and jsonb_typeof(split->'line') = 'array' and jsonb_array_length(split->'line') = 2));
