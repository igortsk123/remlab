#!/bin/bash
# AD2 · выпуски кода (Z140): vypusk.sh sobrat <sha> | pereklyuchit <sha|--nazad> | status — подробности и состав выпуска в vypusk.py.
# Ничего не удаляет и не трогает службы. Запускает директор на pakardev из любой копии (код читает тот же каталог, что и скрипт).
PY="${AD2_PY:-$HOME/venvs/ci-ops/bin/python}"
exec "$PY" -B "$(cd "$(dirname "$0")" && pwd -P)/vypusk.py" "$@"
