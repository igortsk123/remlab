-- Контур правленой комнаты в туре пробы (план try-redaktor-plana-01, S4; T-try-redaktor-ploshchad): тяга общей стены на странице даёт
-- комнате НОВЫЙ контур (вершины в см, координаты панели), правка сторон непрямоугольной комнаты масштабирует контур — хранить только
-- охват (`w_cm`/`d_cm`) мало. `contour` — массив вершин `[[x, y], …]` (3…64, число — `tools/scout/rules/plan-editor.json:contour_max_vertices`);
-- null — правка без контура (как раньше: только имя/вид/габариты). У строки с контуром `w_cm`/`d_cm` — охват этого контура (считает сервер).
-- Черновик подтверждённой строки несёт свой `contour` внутри `draft` (jsonb), как остальные поля. Только добавление: данные не удаляются.
-- Файл применяется на КАЖДОМ деплое — всё идемпотентно. Перед применением на проде — pg_dump. Откат (только руками, после pg_dump):
--   alter table trial_room_edits drop constraint if exists trial_room_edits_contour_chk;
--   alter table trial_room_edits drop column if exists contour;

alter table trial_room_edits add column if not exists contour jsonb;

alter table trial_room_edits drop constraint if exists trial_room_edits_contour_chk;
alter table trial_room_edits add constraint trial_room_edits_contour_chk
  check (contour is null or (jsonb_typeof(contour) = 'array' and jsonb_array_length(contour) between 3 and 64));
