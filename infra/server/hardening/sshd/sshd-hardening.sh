#!/usr/bin/env bash
# Z101 · Б2/Б5 · правка sshd прода (exit-fi) drop-in-ом `00-remlab-hardening.conf`: без входа клавиатурным паролем, MaxAuthTries 3, без X11.
# Главное — не запереть сервер: проверка `sshd -t` ДО перезагрузки конфига, авто-откат на 5 минут ставится ДО правки, перезагрузка — `reload` (живые сессии не рвутся),
# после правки проверяется действующий конфиг (`sshd -T`): нужное применилось, а ключевое (root по ключу, порты 22 и 22222, проброс -R для туннеля 8601) не изменилось.
#
#   sshd-hardening.sh plan       печатает, что будет сделано (без root, ничего не меняет)
#   sshd-hardening.sh proverka   ТОЛЬКО ЧТЕНИЕ: действующие значения sshd, что должно остаться неизменным, слушатели 22/22222, ключи root, открытые сессии; выход ≠ 0 — отклонение
#   sshd-hardening.sh apply      (root) копия конфига → авто-откат 5 мин → drop-in → `sshd -t` → проверка `sshd -T` → `reload` → проверка; любая ошибка — откат
#   sshd-hardening.sh otkat      (root) убрать drop-in → `sshd -t` → `reload`
# Порядок, независимая проверка входа и откат — README.md этой папки. Тесты: tools/ops/tests/test_sshd_hardening.py (подставные sshd/systemctl/systemd-run).
set -u

HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
SELF="$(readlink -f "$0")"
SRC="${SRC:-$HERE/00-remlab-hardening.conf}"
SSHD="${SSHD:-sshd}"
SYSTEMCTL="${SYSTEMCTL:-systemctl}"
SYSRUN="${SYSRUN:-systemd-run}"
SS="${SS:-ss}"
SVC="${SVC:-ssh}"
SSHD_CONFIG="${SSHD_CONFIG:-/etc/ssh/sshd_config}"
DROPIN_DIR="${DROPIN_DIR:-/etc/ssh/sshd_config.d}"
DROPIN="$DROPIN_DIR/00-remlab-hardening.conf"
BACKUP_DIR="${BACKUP_DIR:-/root/sshd-backup-z101-b5}"
ROOT_AK="${ROOT_AK:-/root/.ssh/authorized_keys}"
TIMER_UNIT="z101-b5-revert"
TIMER_MIN=5

# что должно стать (ключ sshd -T в нижнем регистре → значение)
WANT=("passwordauthentication no" "kbdinteractiveauthentication no" "maxauthtries 3" "x11forwarding no")
# что должно остаться как было ДО правки (сравнивается «до» и «после»; расхождение — откат)
KEEP=(permitrootlogin pubkeyauthentication allowtcpforwarding allowstreamlocalforwarding gatewayports clientaliveinterval clientalivecountmax usepam permitemptypasswords authorizedkeysfile)
PORTS=(22 22222)

need_root() { [ "${B5_NO_ROOT_CHECK:-}" = "1" ] || [ "$(id -u)" = "0" ] || { echo "нужен root"; exit 2; }; }
eff() { "$SSHD" -T 2>/dev/null; }                       # действующая конфигурация (строки «ключ значение», ключи в нижнем регистре)
eff_get() { eff | awk -v k="$1" '$1 == k {sub(/^[^ ]+ /, ""); print}' | sort | tr '\n' ',' ; }   # все значения ключа (порты — несколько строк)

cmd_plan() {
  echo "# что будет сделано (root, по порядку):"
  echo "1. сверить: sshd -t проходит, у root есть ключи ($ROOT_AK), записать действующий конфиг «до»"
  echo "2. копия $SSHD_CONFIG и $DROPIN_DIR → $BACKUP_DIR"
  echo "3. авто-откат: $SYSRUN --on-active=${TIMER_MIN}m --unit=$TIMER_UNIT $SELF otkat"
  echo "4. положить $DROPIN (из $SRC):"
  sed -e 's/^/     /' "$SRC" | grep -v '^     #' | grep -v '^     $'
  echo "5. sshd -t; sshd -T: нужное применилось (${WANT[*]}), неизменным остаётся: ${KEEP[*]}; порты ${PORTS[*]}"
  echo "6. $SYSTEMCTL reload $SVC (живые сессии не рвутся; новые подключения уже по новому конфигу), повторная проверка sshd -T"
  echo "7. независимый вход (новая сессия по 22 и 22222) → $SYSTEMCTL stop $TIMER_UNIT.timer"
}

cmd_otkat() {
  need_root
  [ -e "$DROPIN" ] && { rm -f "$DROPIN" || { echo "ОШИБКА: не смог убрать $DROPIN"; exit 1; }; }
  "$SSHD" -t || { echo "ОШИБКА: sshd -t не проходит и без нашего файла — вернуть из $BACKUP_DIR вручную, reload не делаю"; exit 1; }
  "$SYSTEMCTL" reload "$SVC" || { echo "ОШИБКА: reload $SVC не прошёл"; exit 1; }
  echo "откат: $DROPIN убран, sshd перечитал конфиг"
}

fail_back() { echo "ОШИБКА: $1 — откатываю"; "$SELF" otkat; exit 1; }

cmd_apply() {
  need_root
  [ -r "$SRC" ] || { echo "ОШИБКА: нет файла $SRC"; exit 1; }
  "$SSHD" -t || { echo "ОШИБКА: sshd -t не проходит ДО правки — ничего не меняю"; exit 1; }
  grep -Eq '^[[:space:]]*[^#[:space:]]' "$ROOT_AK" 2>/dev/null || { echo "ОШИБКА: у root нет ключей в $ROOT_AK — отказ (вход держится только на ключе)"; exit 1; }
  local before; before="$(mktemp)" || exit 1
  eff > "$before"; [ -s "$before" ] || { echo "ОШИБКА: sshd -T пуст"; exit 1; }
  # копия «до» — один раз (повторный запуск её не затирает)
  if [ ! -e "$BACKUP_DIR" ]; then
    mkdir -p "$BACKUP_DIR" && chmod 700 "$BACKUP_DIR" \
      && { [ ! -e "$SSHD_CONFIG" ] || cp -a "$SSHD_CONFIG" "$BACKUP_DIR/"; } \
      && { [ ! -d "$DROPIN_DIR" ] || cp -a "$DROPIN_DIR" "$BACKUP_DIR/"; } \
      && cp -a "$before" "$BACKUP_DIR/sshd-T-do.txt" \
      || { echo "ОШИБКА: копия конфига в $BACKUP_DIR не сделана — ничего не меняю"; exit 1; }
  fi
  # авто-откат — ДО правки: не поставился — ничего не делаем
  "$SYSRUN" --on-active="${TIMER_MIN}m" --unit="$TIMER_UNIT" "$SELF" otkat >/dev/null 2>&1 \
    || { echo "ОШИБКА: авто-откат ($TIMER_UNIT) не поставился — ничего не менял. Уже стоит прежний? $SYSTEMCTL list-timers | grep $TIMER_UNIT"; exit 1; }
  echo "авто-откат через ${TIMER_MIN} мин поставлен ($TIMER_UNIT). Снять — только после независимого входа: $SYSTEMCTL stop $TIMER_UNIT.timer"
  # файл кладём под временным именем (не *.conf — sshd его не читает), потом переименование
  local tmp="$DROPIN_DIR/.00-remlab-hardening.tmp"
  cp "$SRC" "$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "$DROPIN" || fail_back "не удалось положить $DROPIN"
  "$SSHD" -t || fail_back "sshd -t не принял новый файл"
  check_effective "$before" || fail_back "действующий конфиг после правки не такой, как нужно"
  "$SYSTEMCTL" reload "$SVC" || fail_back "reload $SVC не прошёл"
  "$SYSTEMCTL" is-active --quiet "$SVC" || fail_back "служба $SVC не активна после reload"
  check_effective "$before" || fail_back "после reload конфиг не такой, как нужно"
  echo "готово: sshd перечитал конфиг. Дальше — НОВАЯ сессия по 22 и по 22222 ключом (старые сессии не доказательство), потом: $SYSTEMCTL stop $TIMER_UNIT.timer (иначе через ${TIMER_MIN} мин всё вернётся)."
}

# нужное применилось; неизменяемое — осталось как в файле «до» ($1)
check_effective() {
  local before="$1" w k ok=0 cur old
  for w in "${WANT[@]}"; do
    k="${w%% *}"
    [ "$(eff_get "$k")" = "${w#* }," ] || { echo "  не так: $k = «$(eff_get "$k")», нужно «${w#* }»"; ok=1; }
  done
  for k in "${KEEP[@]}"; do
    cur="$(eff_get "$k")"
    old="$(awk -v k="$k" '$1 == k {sub(/^[^ ]+ /, ""); print}' "$before" | sort | tr '\n' ',')"
    [ "$cur" = "$old" ] || { echo "  изменилось, а не должно: $k было «$old», стало «$cur»"; ok=1; }
  done
  for p in "${PORTS[@]}"; do
    eff | grep -qx "port $p" || { echo "  пропал порт $p"; ok=1; }
  done
  return "$ok"
}

cmd_proverka() {
  local bad=0 w k
  echo "== действующие значения sshd -T =="
  [ -n "$(eff)" ] || { echo "ОШИБКА: sshd -T не отвечает"; return 1; }
  for w in "${WANT[@]}"; do
    k="${w%% *}"
    if [ "$(eff_get "$k")" = "${w#* }," ]; then echo "ok: $k ${w#* }"; else echo "НЕ ПРИМЕНЕНО: $k = «$(eff_get "$k")» (нужно «${w#* }»)"; bad=1; fi
  done
  echo "== должно остаться =="
  for k in "${KEEP[@]}"; do echo "$k: $(eff_get "$k")"; done
  case "$(eff_get permitrootlogin)" in without-password,|prohibit-password,|forced-commands-only,) ;; *) echo "ОШИБКА: permitrootlogin не «по ключу»"; bad=1 ;; esac
  [ "$(eff_get allowtcpforwarding)" = "yes," ] || { echo "ОШИБКА: allowtcpforwarding не yes — туннель 8601 (-R) не поднимется"; bad=1; }
  [ "$(eff_get gatewayports)" = "clientspecified," ] || { echo "ОШИБКА: gatewayports не clientspecified — 172.18.0.1:8601 не откроется"; bad=1; }
  local p
  for p in "${PORTS[@]}"; do
    eff | grep -qx "port $p" && echo "ok: порт $p в конфиге" || { echo "ОШИБКА: порта $p нет в конфиге"; bad=1; }
    "$SS" -H -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]$p\$" && echo "ok: порт $p слушается" || { echo "ОШИБКА: порт $p не слушается"; bad=1; }
  done
  echo "== ключи root и сессии =="
  echo "ключей у root: $(grep -Ec '^[[:space:]]*[^#[:space:]]' "$ROOT_AK" 2>/dev/null || echo 0)"
  echo "открытых ssh-соединений (22 и 22222): $("$SS" -H -tn state established 2>/dev/null | awk '{print $3}' | grep -Ec ':(22|22222)$')"
  echo "файл правки: $([ -e "$DROPIN" ] && echo "стоит ($DROPIN)" || echo 'не стоит')"
  return "$bad"
}

case "${1:-}" in
  plan) cmd_plan ;;
  proverka) cmd_proverka ;;
  apply) cmd_apply ;;
  otkat) cmd_otkat ;;
  *) echo "режимы: plan | proverka | apply | otkat"; exit 2 ;;
esac
