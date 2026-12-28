#!/usr/bin/env bash
# ОБЩАЯ ОЧЕРЕДЬ ТЯЖЁЛЫХ ПРОГОНОВ DEV (T-20261105-57): одно тяжёлое за раз на машину + порог свободной памяти.
# Порядок — по приходу (билеты), интерактивные пробы — раньше (`--prio`/HEAVY_SLOT_PRIO: 1 загрузка тура, 2 «Обустроить»;
# только очередь, порог памяти тот же; ждущий > 30 мин — старший класс); ждущий память держатель через 10 мин уступает задаче
# с меньшим порогом (≤ 3 раз). Реализация одна — `tools/ops/heavy_slot.py` (замок flock и файлы состояния общие с питоновым
# `with heavy_slot(...)`).
#
# Ядра (T-20261111-17): `--cores N` — сколько ядер займёт задача (без ключа — выведено из команды, см. ниже; не узнала — 2);
# новая не стартует, пока Σ ядер держателей + свои > бюджета (HEAVY_SLOT_CORES_BUDGET, иначе nproc; память — как прежде,
# ядра — дополнительно); шире бюджета — одна. Команда получает HEAVY_SLOT_CORES = N: vitest берёт из неё число воркеров.
# С T-20261112-75 при других держателях — по ФАКТУ: свободно по /proc/stat за 20 с (минус «в разгоне» и запас 2) ≥ N, а заявки
# держателей вместе ≤ 1,5 × бюджета; слотов до HEAVY_SLOT_MAX_SLOTS (8); HEAVY_SLOT_CPU_FACT=0 — по заявкам, как раньше.
# Долгие (`--long`; без ключа — по признаку: regress.py, playwright, pnpm e2e; `--short` — не считать долгой) идут с nice 10.
#
#   tools/ops/heavy-slot.sh <метка> [--min-gb N] [--cores N] [--long|--short] [--timeout S] [--prio 0|1|2] [--no-slot] \
#       -- <команда…>                                                                     rc; 124 — не дождался
#   (Z172-n15: на pakardev next start/dev, playwright, vitest, pytest -n, prepush — отказ rc 126 «запусти на cpu1»; --na-pakardev — только директор)
#   tools/ops/heavy-slot.sh --status                                                       кто держит, кто ждёт, память, ядра
#   tools/ops/heavy-slot.sh --cancel <метка|pid|номер билета>                              снять СВОЙ билет без kill (T-20261125-74): ожидающий
#                                  сам выходит с rc 125; ждущий память — слот вернётся; идущий с командой — отказ. Билет живого, но не
#                                  бьющегося процесса (HEAVY_SLOT_BEAT_STALE, 120 с) очередь снимает сама.
#
# Пороги — реальные, не по умолчанию (6 ГБ держит других зря):
#   --min-gb: регресс разбора / pytest / typecheck / vitest — 2; сборка / Playwright — 3.
#   --cores:  без ключа выводится из команды (строка журнала «ядра выведены: N (по …)»): регресс разбора
#             `regress.py run … -j K` — K (без -j — 4); pnpm test / vitest — 3, pytest — 1 (-n K — K) (замер 11.11: 2,6 ядра в среднем;
#             воркеров vitest теперь ровно HEAVY_SLOT_CORES); Playwright — 6 (3D без видеокарты рисует процессор); прочее,
#             в т. ч. pnpm typecheck (замер 1,75), — 2. Ключ нужен, только если вывод не подходит (Playwright без 3D — 2).
#   tools/ops/heavy-slot.sh --stats                                                        замеры: пик памяти и держание по типу задачи
#   tools/ops/heavy-slot-selftest.sh                                                       самопроверка (во временной папке)
# Пример: tools/ops/heavy-slot.sh t36-vlm --min-gb 7 -- ~/venvs/scout/bin/python launch.py keys.txt 8
# Журнал «взял/отпустил/сколько ждал» — ~/remlab-logs/heavy-slot.log.
set -uo pipefail
# Z172-n15 (владелец 28.12): тяжёлое на pakardev не стартует — подсказка «запусти на cpu1» (pakardev_vorota.py; --na-pakardev — только директор, REMLAB_ROLE=директор).
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NA=""; ARGS=(); PRED=1
for a in "$@"; do
  [ "$a" = "--" ] && PRED=0
  if [ "$PRED" = 1 ] && [ "$a" = "--na-pakardev" ]; then NA="--na-pakardev"; continue; fi
  ARGS+=("$a")
done
python3 "$D/pakardev_vorota.py" ${NA:+"$NA"} "${ARGS[@]}" || exit $?
exec python3 "$D/heavy_slot.py" "${ARGS[@]}"
