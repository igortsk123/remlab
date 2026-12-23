#!/usr/bin/env bash
# ruff по изменённым .py (T-20261223-sup2-analiz, шаг 3 разбора sup2): правила — только поломки, набор в ruff.toml (корень репо).
# Без формата и без --fix: только находит. Файл проверяется целиком (для набора поломок «по строкам» дало то же — замер 300 коммитов).
# База — RUFF_BASE (CI: base.sha PR или github.event.before); пусто, нули или нет в истории → прошлый коммит; нет прошлого → все .py.
# Коды: 0 — чисто или нет .py; 1 — найдены поломки; 2 — нет ruff или ruff сломался.
#   bash tools/ops/ruff_changed.sh              проверка (CI, job ruff)
#   bash tools/ops/ruff_changed.sh --selftest   самопроверка на временной копии git
# ruff: RUFF (путь) → ruff в PATH → ~/venvs/scout/bin/ruff (pakardev, для prepush); версия — как в job ruff (.github/workflows/ci.yml).
set -uo pipefail

find_ruff() {
  if [ -n "${RUFF:-}" ]; then [ -x "$RUFF" ] && echo "$RUFF"; return; fi
  command -v ruff && return
  [ -x "$HOME/venvs/scout/bin/ruff" ] && echo "$HOME/venvs/scout/bin/ruff"
}

check() {   # $1 — корень копии git
  local ruff base files rc
  ruff="$(find_ruff)" || true
  if [ -z "$ruff" ]; then
    echo "ruff_changed: нет ruff — проверка НЕ запущена (pip install ruff==0.17.8; на pakardev — в ~/venvs/scout)" >&2
    return 2
  fi
  cd "$1" || return 2
  base="${RUFF_BASE:-}"
  if [ -z "$base" ] || [ -z "${base//0/}" ] || ! git cat-file -e "$base^{commit}" 2>/dev/null; then
    [ -n "$base" ] && echo "ruff_changed: базы $base нет в истории — сравниваю с прошлым коммитом"
    if git rev-parse -q --verify 'HEAD~1^{commit}' >/dev/null; then base='HEAD~1'; else base="$(git hash-object -t tree /dev/null)"; fi
  fi
  mapfile -d '' files < <(git -c core.quotepath=off diff -z --name-only --diff-filter=ACMR "$base" HEAD -- '*.py')
  echo "ruff_changed: база $(git rev-parse --short "$base"), изменённых .py: ${#files[@]}"
  [ "${#files[@]}" -eq 0 ] && return 0
  "$ruff" check --no-cache -- "${files[@]}"
  rc=$?
  [ "$rc" -le 1 ] && return "$rc"
  return 2
}

selftest() {
  local here t fail=0 out rc
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
  t="$(mktemp -d "${TMPDIR:-/tmp}/ruff-changed-selftest.XXXXXX")" || return 2
  trap 'rm -rf "$t"' RETURN
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE git init -q "$t/r" || return 2
  g() { git -C "$t/r" -c user.name=t -c user.email=t@t "$@"; }
  put() { mkdir -p "$(dirname "$t/r/$1")"; printf '%s\n' "$2" > "$t/r/$1"; }
  commit() { g add -A; g commit -q -m "$1"; }
  expect() {   # ожидаемый код, имя случая, [что должно быть в выводе]
    out="$(cd "$t/r" && check "$t/r" 2>&1)"; rc=$?
    if [ "$rc" -ne "$1" ] || { [ -n "${3:-}" ] && ! grep -qF -- "$3" <<< "$out"; }; then
      echo "FAIL $2: код $rc, ждали $1${3:+, в выводе «$3»}"; echo "$out" | sed 's/^/    /'; fail=1
    else
      echo "ok   $2"
    fi
  }
  cp "$here/ruff.toml" "$t/r/ruff.toml" || return 2
  put ok.py 'import os
print(os.sep)'
  commit c0
  unset RUFF_BASE
  expect 0 'первый коммит: все .py чистые'

  put bad.py 'def f():
    return hashlib.sha256(b"x")'
  commit c1
  expect 1 'неизвестное имя (F821) → красный' 'F821'
  local c1; c1="$(g rev-parse HEAD)"

  put bad.py 'import hashlib
def f():
    return hashlib.sha256(b"x")'
  commit c2
  expect 0 'починили — зелёный'

  RUFF_BASE="$(g rev-parse HEAD~2)" expect 0 'база на 2 коммита назад: файл в итоге чистый'
  RUFF_BASE=0000000000000000000000000000000000000000 expect 0 'база из нулей → прошлый коммит' 'база '

  put style.py 'import json; import sys
l = 1
def g(x=[]):
    return x'
  commit c3
  expect 0 'стиль, лишний import, изменяемое значение по умолчанию — не поломки, не красный'

  g rm -q bad.py; commit c4
  expect 0 'только удаление — зелёный' 'изменённых .py: 0'

  put 'папка с пробелом/файл кириллица.py' 'print(нет_такого)'
  commit c5
  expect 1 'пробел и кириллица в пути' 'кириллица.py'
  put 'папка с пробелом/файл кириллица.py' 'print(1)'
  commit c6

  printf 'skryto/\n' > "$t/r/.gitignore"
  put skryto/k.py 'x = y'
  g add .gitignore; g add -f skryto/k.py; g commit -q -m c7
  expect 1 'файл из папки в .gitignore (git add -f) проверяется' 'skryto/k.py'

  put b2.py 'for i in range(2):
    pass
break'
  commit c8
  RUFF_BASE=deadbeefdeadbeefdeadbeefdeadbeefdeadbeef expect 1 'базы нет в истории → прошлый коммит; break вне цикла (F701)' 'нет в истории'
  RUFF_BASE="$c1" expect 1 'база старше: в диапазоне все изменения, поломки c7 и c8' 'k.py'

  RUFF=/nonexistent/ruff expect 2 'нет ruff — код 2 и «НЕ запущена», не зелёный' 'НЕ запущена'

  [ "$fail" -eq 0 ] && echo "ruff_changed --selftest: всё ok" || echo "ruff_changed --selftest: ЕСТЬ ОШИБКИ"
  return "$fail"
}

if [ "${1:-}" = "--selftest" ]; then
  selftest
  exit $?
fi
check "$(git rev-parse --show-toplevel)"
