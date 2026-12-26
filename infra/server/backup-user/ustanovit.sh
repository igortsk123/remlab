#!/usr/bin/env bash
# Z138 · пользователь `remlab-backup` на проде для ночных копий базы (слово владельца: ❓385 «да, заведи», TG 5707, 26.12).
# Зачем: `tools/ops/backup-pull.sh` с 21.12 ходит `backup@<прод>:22222` (Z101 Б3), а пользователя на сервере не было — копия базы вне сервера 4 дня не обновлялась.
# Запускает ДИРЕКТОР от root НА ПРОДЕ; из репо на прод этот скрипт сам не попадает и ничего не ставит.
#
#   ustanovit.sh proverit --klyuch <файл.pub>   что сделает, ничего не меняя (нельзя продолжать — код 1 и список причин)
#   ustanovit.sh vypolnit --klyuch <файл.pub>   завести пользователя, группу, права, authorized_keys; повторный запуск ничего не ломает
#   ustanovit.sh otkat                          вернуть как было (пользователь, группа, права на дампы)
#
# Что ставится:
#   • группа `remlab-backups`; в неё входит `remlab-backup`. Каталог дампов получает эту группу и права g+rx (+setgid: новые файлы наследуют группу);
#     у существующих `db-*` — группа и g+r. chmod 777 нет; «остальным» права не добавляются.
#   • пользователь `remlab-backup`: системный, пароль не ставится и НЕ пустой (в shadow `*` — пароль не подходит никакой, но и учётка не «заблокирована»,
#     иначе sshd откажет и по ключу), домашний каталог `/home/remlab-backup`.
#   • ВАЖНО про оболочку: sshd запускает команду из authorized_keys (`command=`) через оболочку пользователя — с /usr/sbin/nologin она не запустится
#     («This account is currently not available»), и rrsync не отработает. Поэтому оболочка /bin/sh, а входа с оболочкой нет: ключ с
#     `restrict` (без pty, проброса, агента) и `command="rrsync -ro <каталог>"` — любой запрос превращается в чтение этого каталога rsync'ом.
#   • в `/home/remlab-backup/.ssh/authorized_keys` — ОДНА строка с ключом из файла `--klyuch` (только публичный; файл читается, ключ нигде не печатается).
# Чего НЕ делает: Caddy, docker, службы, sshd_config, чужие ключи, root-вход — не трогает. Ничего не удаляет, кроме того, что завёл сам (откат).
#
# Проверка без прода: tools/ops/tests/test_backup_user_ustanovit.py (подмена команд в PATH, песочница вместо /opt, /home, /var/lib).
set -euo pipefail
export LC_ALL=C

USR=remlab-backup
GRP=remlab-backups
BK=${BACKUP_DIR:-/opt/remlab/backups}
HOME_DIR=${BACKUP_HOME:-/home/$USR}
STATE=${STATE_DIR:-/var/lib/remlab-backup-user}
LABEL=remlab-backup-pull
KEY_FILE=${KEY_FILE:-}
KEYTYPES='ssh-ed25519|ecdsa-sha2-nistp256|ssh-rsa'

say() { printf '%s\n' "$*"; }
die() { printf 'ОШИБКА: %s\n' "$*" >&2; exit 1; }

MODE=${1:-}
[ $# -gt 0 ] && shift
while [ $# -gt 0 ]; do
  case "$1" in
    --klyuch) [ $# -ge 2 ] || die "--klyuch без файла"; KEY_FILE=$2; shift 2 ;;
    *) die "неизвестный аргумент: $1 (нужно: proverit|vypolnit|otkat [--klyuch файл.pub])" ;;
  esac
done

# ── состояние отката: простые строки ключ=значение (не source — чужой файл не исполняем) ──
st_get() { [ -f "$STATE/state.env" ] && sed -n "s/^$1=//p" "$STATE/state.env" | head -n 1 || true; }
st_set() {
  local tmp="$STATE/state.env.tmp"
  mkdir -p "$STATE"
  { [ -f "$STATE/state.env" ] && grep -v "^$1=" "$STATE/state.env" || true; printf '%s=%s\n' "$1" "$2"; } > "$tmp"
  mv "$tmp" "$STATE/state.env"
}
user_exists() { getent passwd "$USR" >/dev/null 2>&1; }
group_exists() { getent group "$GRP" >/dev/null 2>&1; }

# ── ключ: ровно одна строка, публичный, без опций; печатать нельзя ──
KEY_TYPE=""; KEY_BODY=""
read_key() {
  [ -n "$KEY_FILE" ] || die "не указан файл публичного ключа: --klyuch <файл.pub>"
  [ -f "$KEY_FILE" ] || die "нет файла ключа: $KEY_FILE"
  if grep -q 'PRIVATE' "$KEY_FILE"; then die "в файле ключа приватный ключ — нужен только публичный (.pub)"; fi
  local n line
  n=$(grep -c . "$KEY_FILE" || true)
  [ "$n" = 1 ] || die "в файле ключа должна быть ровно одна строка (сейчас $n)"
  line=$(grep . "$KEY_FILE")
  if [[ $line =~ ^($KEYTYPES)\ ([A-Za-z0-9+/]+=*)(\ .*)?$ ]]; then
    KEY_TYPE=${BASH_REMATCH[1]}; KEY_BODY=${BASH_REMATCH[2]}
  else
    die "строка в файле ключа не похожа на публичный ключ ($KEYTYPES), опций в начале строки быть не должно"
  fi
}

[[ $BK =~ ^/[A-Za-z0-9._/-]+$ ]] || die "каталог дампов должен быть абсолютным путём без пробелов и кавычек: $BK"
RRSYNC=${RRSYNC_BIN-$(command -v rrsync || true)}          # RRSYNC_BIN="" (задан, но пуст) — «rrsync нет»: для теста

PROBLEMS=(); WARNS=()
prechecks() {
  local installed p m
  installed=$(st_get CREATED_USER)
  [ -n "$RRSYNC" ] || PROBLEMS+=("на сервере нет rrsync (apt install rsync; Debian: /usr/bin/rrsync) — без него ключ нельзя ограничить чтением каталога")
  [ -d "$BK" ] || PROBLEMS+=("нет каталога дампов $BK")
  p=$BK
  while :; do
    p=$(dirname "$p"); [ "$p" = / ] && break
    [ "$p" = "${CHECK_PARENTS_UNTIL:-/}" ] && break          # граница проверки родителей (в тесте — песочница; на проде не задаётся)
    m=$(stat -c %a "$p" 2>/dev/null || echo 0)
    if [ $(( 8#$m & 1 )) -eq 0 ]; then PROBLEMS+=("каталог $p закрыт для остальных (права $m, нет x): $USR не дойдёт до дампов — открыть x осознанно, скрипт чужие права не расширяет"); fi
  done
  if [ -z "$installed" ]; then
    if user_exists; then
      uid=$(getent passwd "$USR" | cut -d: -f3)
      if [ "${uid:-1000}" -lt 1000 ]; then
        PROBLEMS+=("пользователь $USR уже есть в системном диапазоне (uid $uid) и создан не этим скриптом — системные учётки (в Debian есть свой «backup», uid 34) не трогаем никогда; нужно другое имя")
      else
        PROBLEMS+=("пользователь $USR уже есть и создан не этим скриптом — не трогаю, разобрать вручную")
      fi
    fi
    group_exists && PROBLEMS+=("группа $GRP уже есть и создана не этим скриптом — не трогаю")
  fi
  if command -v sshd >/dev/null 2>&1; then
    local au
    au=$(sshd -T 2>/dev/null | grep -iE '^(allowusers|allowgroups) ' || true)
    if [ -n "$au" ] && ! grep -qiw "$USR" <<<"$au"; then
      WARNS+=("sshd: задан AllowUsers/AllowGroups без $USR — вход по ключу будет отклонён; добавить $USR вручную (настройки sshd скрипт не правит)")
    fi
  else
    WARNS+=("sshd не найден в PATH — разрешения sshd не сверены")
  fi
}

plan_text() {
  say "Будет сделано (проверка ничего не меняет):"
  say "  1. группа $GRP (если нет), пользователь $USR: системный, оболочка /bin/sh, пароль не подходит никакой, дом $HOME_DIR"
  say "  2. каталог $BK: группа $GRP, права g+rx и setgid; существующим db-* — группа $GRP и g+r; остальным права не добавляются"
  say "  3. $HOME_DIR/.ssh/authorized_keys: одна строка restrict,command=\"${RRSYNC:-rrsync} -ro $BK\" + ключ из файла (не печатается), права 700/600"
  say "  4. проверка: $USR читает каталог и самый свежий дамп"
  say "  Состояние для отката — $STATE; откат: $0 otkat"
}

case "$MODE" in
  proverit)
    read_key
    prechecks
    plan_text
    say "Сейчас: пользователь $USR $(user_exists && echo есть || echo нет), группа $GRP $(group_exists && echo есть || echo нет), состояние отката $([ -f "$STATE/state.env" ] && echo есть || echo нет)."
    for w in "${WARNS[@]}"; do say "ПРЕДУПРЕЖДЕНИЕ: $w"; done
    if [ ${#PROBLEMS[@]} -gt 0 ]; then
      for pr in "${PROBLEMS[@]}"; do say "НЕЛЬЗЯ: $pr"; done
      exit 1
    fi
    say "Можно выполнять: $0 vypolnit --klyuch <файл.pub>"
    ;;

  vypolnit)
    [ "$(id -u)" = 0 ] || [ "${USTANOVIT_TEST:-}" = 1 ] || die "запускать от root на проде"
    read_key
    prechecks
    for w in "${WARNS[@]}"; do say "ПРЕДУПРЕЖДЕНИЕ: $w"; done
    if [ ${#PROBLEMS[@]} -gt 0 ]; then
      for pr in "${PROBLEMS[@]}"; do printf 'НЕЛЬЗЯ: %s\n' "$pr" >&2; done
      exit 1
    fi
    mkdir -p "$STATE"
    # снимок прав «как было» — один раз (второй запуск его не перезаписывает, иначе откат вернул бы уже изменённое)
    if [ ! -f "$STATE/dir.list" ]; then
      { stat -c '%a|%G|%n' "$BK"; for f in "$BK"/*; do [ -e "$f" ] && stat -c '%a|%G|%n' "$f"; done; } > "$STATE/dir.list.tmp" || true
      mv "$STATE/dir.list.tmp" "$STATE/dir.list"
      say "снимок прав каталога дампов: $STATE/dir.list"
    fi
    if ! group_exists; then groupadd --system "$GRP"; st_set CREATED_GROUP 1; say "группа $GRP создана"; fi
    [ -n "$(st_get CREATED_GROUP)" ] || st_set CREATED_GROUP 0
    if ! user_exists; then
      useradd --system --create-home --home-dir "$HOME_DIR" --shell /bin/sh --groups "$GRP" --comment "remlab: ночная копия базы (rsync, только чтение)" "$USR"
      st_set CREATED_USER 1; say "пользователь $USR создан"
    else
      usermod --append --groups "$GRP" "$USR"
      [ -n "$(st_get CREATED_USER)" ] || st_set CREATED_USER 1
    fi
    usermod --password '*' "$USR"
    # права на дампы: группа и чтение для группы; «остальным» ничего не добавляется
    chgrp "$GRP" "$BK"; chmod g+rx,g+s "$BK"
    for f in "$BK"/*; do
      [ -f "$f" ] || continue
      chgrp "$GRP" "$f"; chmod g+r "$f"
    done
    # authorized_keys: одна строка, атомарно
    AK_DIR="$HOME_DIR/.ssh"
    mkdir -p "$AK_DIR"; chmod 700 "$AK_DIR"
    printf 'restrict,command="%s -ro %s" %s %s %s\n' "$RRSYNC" "$BK" "$KEY_TYPE" "$KEY_BODY" "$LABEL" > "$AK_DIR/authorized_keys.tmp"
    chmod 600 "$AK_DIR/authorized_keys.tmp"
    mv "$AK_DIR/authorized_keys.tmp" "$AK_DIR/authorized_keys"
    chown -R "$USR:$USR" "$AK_DIR"
    say "authorized_keys: 1 строка ($KEY_TYPE, метка $LABEL), права 700/600"
    if command -v ssh-keygen >/dev/null 2>&1; then say "отпечаток ключа: $(ssh-keygen -lf "$AK_DIR/authorized_keys" 2>/dev/null | cut -d' ' -f1-2 || echo не прочитан)"; fi
    # проверка: $USR читает каталог и самый свежий дамп
    newest=""
    for f in "$BK"/db-*.sql.gz; do [ -f "$f" ] || continue; if [ -z "$newest" ] || [ "$f" -nt "$newest" ]; then newest=$f; fi; done
    runuser -u "$USR" -- test -x "$BK" -a -r "$BK" || die "$USR не может открыть $BK — откат: $0 otkat"
    if [ -n "$newest" ]; then
      runuser -u "$USR" -- test -r "$newest" || die "$USR не читает $newest — откат: $0 otkat"
      say "проверка: $USR читает каталог и $(basename "$newest")"
    else
      say "ПРЕДУПРЕЖДЕНИЕ: дампов db-*.sql.gz в $BK нет — чтение проверено только на каталоге"
    fi
    say "ГОТОВО. Дальше на pakardev: tools/ops/backup-pull.sh вручную, затем gzip -t на скачанном дампе. Откат: $0 otkat"
    ;;

  otkat)
    [ "$(id -u)" = 0 ] || [ "${USTANOVIT_TEST:-}" = 1 ] || die "запускать от root на проде"
    if [ ! -f "$STATE/state.env" ] && [ ! -f "$STATE/dir.list" ]; then say "нечего откатывать: $STATE нет"; exit 0; fi
    # права дампов — как были; файлы, которых не было в снимке (новые дампы), получают группу каталога
    if [ -f "$STATE/dir.list" ]; then
      bkgrp=$(head -n 1 "$STATE/dir.list" | cut -d'|' -f2)
      while IFS='|' read -r mode grp name; do
        [ -e "$name" ] || continue
        chgrp "$grp" "$name"; chmod "$(printf '%05d' "$mode")" "$name"      # 5 цифр: иначе GNU chmod у каталога оставляет setgid
      done < "$STATE/dir.list"
      for f in "$BK"/*; do
        [ -f "$f" ] || continue
        grep -qxF "$f" <(cut -d'|' -f3- "$STATE/dir.list") || { chgrp "$bkgrp" "$f"; chmod g-r "$f"; }
      done
      say "права каталога дампов возвращены по снимку"
    fi
    if [ "$(st_get CREATED_USER)" = 1 ] && user_exists; then userdel --remove "$USR"; say "пользователь $USR удалён вместе с $HOME_DIR"; fi
    if [ "$(st_get CREATED_GROUP)" = 1 ] && group_exists; then groupdel "$GRP"; say "группа $GRP удалена"; fi
    mv "$STATE" "$STATE.otkat-$(date +%Y%m%d-%H%M%S)"
    say "ОТКАТ ГОТОВ. Снимок состояния оставлен рядом: $STATE.otkat-*"
    ;;

  *) die "режим: proverit | vypolnit | otkat  (см. шапку скрипта)" ;;
esac
