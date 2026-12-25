#!/usr/bin/env bash
# Z101/Z120 · Г1: поставить в /opt/remlab-test файлы набора Я7 (FAJLY_USTANOVKI) ТОЙ ЖЕ версии, что применена на стенде, и повторить Г1.
# Набор файлов — ТОЛЬКО FAJLY_USTANOVKI из g1_proverki.py самого выпуска (одно место истины; своего списка в листе нет — 25.12 зашитый
# руками список из 13 разошёлся с выпуском после d1c1696cd, лист отказал, compose в /opt остался старым и app не получил TRIAL_OWN_KEY/PARTNER_API).
# Лечит красное «g1_ustanovka: файлы Г1 в /opt не от этой версии (N из M)».
# Режимы:  proba [SHA]     — по умолчанию: ничего не менять, показать, какие файлы набора разошлись с выпуском.
#                            Код: 0 — все совпадают, 3 — есть что ставить, 1 — отказ (не проверено);
#          ustanovit [SHA] — поставить разошедшиеся (старые — в бэкап), сверить все, затем `test_env_update.py --povtor-g1` под remlab-test;
#          spisok <папка>  — без sudo и без изменений: напечатать набор из <папка>/g1_proverki.py (для проверки и тестов).
# SHA — полный; по умолчанию тот, что сейчас применён на стенде (state/applied.json). Другой SHA — отказ: Г1 сверяет /opt именно с применённым выпуском.
# Файлы берутся из распаковки выпуска /mnt/test-sreda/stend/release/<SHA> (её же сверяет Г1) и ДО установки сверяются по sha256 с git-коммитом.
# Запуск:  sudo bash <этот файл> proba|ustanovit [SHA]   (из учётки pakar). Канон — infra/test-env/stend-g1-ustanovka.sh в репо; директор
# запускает копию ~/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh (её зовут sudo-stend-primenit-g1.sh и stend-papi-ustanovka.sh).
# Журнал: рядом с копией, sudo-g1-ustanovka.log. Env, юниты, app, базу — не трогает. Ничего не удаляет (rm нет).
set -euo pipefail
cd /

MODE="${1:-proba}"
ARG_SHA="${2:-}"

# набор из g1_proverki.py в папке $1: по строке, отсортирован; пути — только относительные, без «..», без пробелов
spisok_iz() {
  python3 -I -B -c '
import re, sys
sys.path.insert(0, sys.argv[1])
import g1_proverki as G
f = list(G.FAJLY_USTANOVKI)
assert f and len(f) == len(set(f)), "пусто или повторы"
for x in f:
    assert re.fullmatch(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*", x) and ".." not in x.split("/"), "странный путь: " + x
print("\n".join(sorted(f)))' "$1"
}

if [ "$MODE" = spisok ]; then
  [ -n "$ARG_SHA" ] && [ -f "$ARG_SHA/g1_proverki.py" ] || { echo "ОТКАЗ: spisok <папка с g1_proverki.py>"; exit 1; }
  spisok_iz "$ARG_SHA"
  exit 0
fi

# Пути. В проде (sudo) переопределить нельзя: sudo чистит окружение, а без G1U_TEST=1 переменные ниже не читаются.
if [ "${G1U_TEST:-0}" = 1 ]; then K="${G1U_KOREN:?G1U_TEST=1 без G1U_KOREN}"; else K=""; fi
STEND=$K/mnt/test-sreda/stend
USTK=$K/opt/remlab-test
OPT=$USTK/infra/test-env
VOROTA=$K/opt/remlab-vorota
REPO=$K/home/pakar/igor/remlab
LOG=$K/home/pakar/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.log
TS=$(date +%Y%m%d-%H%M%S)-$$
BAK=$USTK/bak-g1ust-$TS

case "$MODE" in proba|ustanovit) ;; *) echo "ОТКАЗ: режим proba | ustanovit | spisok"; exit 1;; esac
if [ "${G1U_TEST:-0}" != 1 ]; then
  [ "$(id -u)" -eq 0 ] || { echo "ОТКАЗ: запускать через sudo"; exit 1; }
  WHO="${SUDO_USER:-}"
  if [ -z "$WHO" ] || [ "$WHO" = root ]; then echo "ОТКАЗ: нужен SUDO_USER (sudo bash <файл> <режим> из учётки pakar)"; exit 1; fi
else
  WHO=$(id -un)
fi
mkdir -p "$(dirname "$LOG")"
exec > >(tee -a "$LOG") 2>&1
trap 'chown "$WHO" "$LOG" 2>/dev/null || true' EXIT
log() { printf '%s %s\n' "$(date '+%F %T')" "$*"; }
fail() { log "ОТКАЗ: $*"; exit 1; }
as_who() { if [ "${G1U_TEST:-0}" = 1 ]; then "$@"; else sudo -n -u "$WHO" "$@"; fi; }
as_stend() {
  if [ "${G1U_TEST:-0}" = 1 ]; then env TEST_ENV_DIR="$STEND" "$@"; return; fi
  sudo -n -u remlab-test env -i HOME=/mnt/test-sreda/home TMPDIR=/mnt/test-sreda/tmp TEST_ENV_DIR="$STEND" \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin "$@"
}
inst() { if [ "${G1U_TEST:-0}" = 1 ]; then local a=() s=0; for x in "$@"; do if [ $s = 1 ]; then s=0; continue; fi; case $x in -o|-g) s=1;; *) a+=("$x");; esac; done; install "${a[@]}"; else install "$@"; fi; }

log "=== Г1: файлы /opt ↔ выпуск, режим $MODE, пользователь $WHO"
PRIMENEN=$(python3 -I -B -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["sha"])' "$STEND/state/applied.json") || fail "не прочитал $STEND/state/applied.json"
SHA="${ARG_SHA:-$PRIMENEN}"
[ "${#SHA}" -eq 40 ] || fail "SHA должен быть полным (40 знаков): $SHA"
case "$SHA" in *[!0-9a-f]*) fail "странный SHA: $SHA";; esac
[ "$SHA" = "$PRIMENEN" ] || fail "на стенде применён $PRIMENEN, а не $SHA — Г1 сверяет /opt с применённым выпуском; ждать применения или указать применённый"
REL="$STEND/release/$SHA"
[ -f "$REL/infra/test-env/g1_proverki.py" ] || fail "нет $REL/infra/test-env/g1_proverki.py — распаковки выпуска нет или выпуск без Г1"
[ -d "$OPT" ] || fail "нет установленной копии $OPT"
as_who git -C "$REPO" cat-file -e "$SHA^{commit}" 2>/dev/null || fail "в $REPO нет коммита $SHA (git fetch origin)"
log "применён на стенде: $PRIMENEN; выпуск: $REL"

# набор — FAJLY_USTANOVKI самого выпуска; g1_proverki.py выпуска сперва сверяю с коммитом (его код исполняется при чтении набора)
a=$(sha256sum "$REL/infra/test-env/g1_proverki.py" | cut -d' ' -f1)
b=$(as_who git -C "$REPO" show "$SHA:infra/test-env/g1_proverki.py" | sha256sum | cut -d' ' -f1)
[ "$a" = "$b" ] || fail "g1_proverki.py выпуска ≠ коммиту $SHA — распаковка повреждена или подменена, набор не читаю"
spisok=$(as_who bash -c "$(declare -f spisok_iz); spisok_iz \"\$1\"" _ "$REL/infra/test-env") || fail "не прочитал FAJLY_USTANOVKI из выпуска"
mapfile -t FAJLY < <(printf '%s\n' "$spisok")
N=${#FAJLY[@]}
log "набор Я7 из выпуска (FAJLY_USTANOVKI): $N файлов"

# источник — выпуск, но он обязан быть ровно коммитом
raznye=()
for f in "${FAJLY[@]}"; do
  [ -f "$REL/$f" ] || fail "нет в выпуске: $f"
  a=$(sha256sum "$REL/$f" | cut -d' ' -f1)
  b=$(as_who git -C "$REPO" show "$SHA:$f" | sha256sum | cut -d' ' -f1)
  [ "$a" = "$b" ] || fail "$f: файл выпуска ≠ коммиту $SHA — распаковка повреждена или подменена, не ставлю"
  if [ -f "$USTK/$f" ] && cmp -s "$REL/$f" "$USTK/$f"; then :; else raznye+=("$f"); fi
done
log "выпуск = коммит по sha256: $N из $N. В /opt отличаются от выпуска: ${#raznye[@]} из $N${raznye:+ — ${raznye[*]}}"
if [ -f "$VOROTA/zelenyj.py" ]; then
  cmp -s "$REL/infra/test-env/zelenyj.py" "$VOROTA/zelenyj.py" && log "ворота: $VOROTA/zelenyj.py = выпуск" || log "ВНИМАНИЕ: $VOROTA/zelenyj.py ≠ выпуску — ворота сверяют запись по своему zelenyj.py; обновить отдельным шагом директора (этим листом не трогаю)"
fi

if [ "$MODE" = proba ]; then
  if [ "${#raznye[@]}" -eq 0 ]; then log "=== proba: ничего не менял; /opt = выпуск, ставить нечего"; exit 0; fi
  log "=== proba: ничего не менял. Поставить: sudo bash $0 ustanovit $SHA"
  exit 3
fi

if [ "${#raznye[@]}" -eq 0 ]; then log "всё уже совпадает — ставить нечего"; else
  inst -d -m 755 -o root -g root "$BAK"
  for f in "${raznye[@]}"; do
    dst="$USTK/$f"
    [ -d "$(dirname "$dst")" ] || fail "нет папки $(dirname "$dst")"
    if [ -f "$dst" ]; then inst -d -m 755 -o root -g root "$BAK/$(dirname "$f")"; cp -p "$dst" "$BAK/$f"; fi
    rezhim=$(as_who git -C "$REPO" ls-tree "$SHA" "$f" | cut -c1-6)
    if [ "$rezhim" = 100755 ]; then mode=755; else mode=644; fi
    inst -m "$mode" -o root -g root "$REL/$f" "$dst"
    cmp -s "$REL/$f" "$dst" || fail "$f: после install файл не совпал"
    log "установлен: $f (режим $mode; прежний — в $BAK)"
  done
fi
for f in "${FAJLY[@]}"; do cmp -s "$REL/$f" "$USTK/$f" || fail "после установки $f не совпал с выпуском"; done
log "после установки: $N из $N совпали с $SHA"

log "== test_env_update.py --povtor-g1 (под remlab-test; app и база не трогаются)"
rc=0
out=$(as_stend /usr/bin/python3 "$OPT/test_env_update.py" --povtor-g1 2>&1) || rc=$?
printf '%s\n' "$out" | tail -n 12 | cut -c1-300
log "--povtor-g1 rc=$rc (0 = зелёный целиком; 1 = красный или нечего повторять)"
log "last_result: $(python3 -I -B -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); print(d.get("zeleny"), "|", d.get("line"))' "$STEND/state/last_result.json" 2>&1 | cut -c1-420)"
log "=== готово. Откат: файлы из $BAK вернуть тем же install (журнал выше)"
exit "$rc"
