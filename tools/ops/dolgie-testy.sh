#!/usr/bin/env bash
# Долгие тесты этажей (T-20261212-testy15, директор 13.12): в обычный полный набор не входят. Идут ночью отсюда (зовёт tools/scout/nightly_exam.sh)
# и в крюке при правке конвейера планов (prepush_check.py, DOLGIJ_KOD). Упали — сообщение через tools/scout/alert.sh.
#   bash tools/ops/dolgie-testy.sh [цели pytest]     (ALERT_DRY=1 — сообщение в stdout)
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
PY="$HOME/venvs/ci-floorplan/bin/python"; [ -x "$PY" ] || PY="$HOME/venvs/scout/bin/python"
[ $# -gt 0 ] || set -- tests/floorplan/test_pipeline.py
TRIAL_TEST_DOLGIE=1 bash tools/ops/heavy-slot.sh dolgie-testy --min-gb 4 --cores 2 --timeout 3600 -- nice -n 10 "$PY" -m pytest "$@" -q -rs -p no:cacheprovider
rc=$?
if [ $rc -ne 0 ]; then bash tools/scout/alert.sh "remlab: долгие тесты этажей упали (rc=$rc), лог — tools/scout/nightly.log" || true; fi
echo "долгие тесты этажей rc=$rc"
exit $rc
