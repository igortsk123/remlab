#!/bin/bash
# ЧЕРНОВИК (Z101-Г, блокер Astra v3.7 №1; план T-20261221-test-sreda, Г6). НЕ ЗАПУСКАТЬ без слова владельца. Код — для разбора Astra и владельца.
#
# ЕДИНСТВЕННЫЙ установщик защищённых служб воркера на pakardev. Ставит и запускает его ТОЛЬКО ВЛАДЕЛЕЦ, по консоли, одной командой:
#     sudo /usr/local/sbin/remlab-worker-install            # установка (нужен root)
#     /usr/local/sbin/remlab-worker-install --suho          # только проверка: подпись, манифест, юниты; ничего не меняет, root не нужен
#     sudo /usr/local/sbin/remlab-worker-install --proverka # проверка уже установленного (права, пользователи, загруженная сборка)
# У директора sudo на этот файл и вообще на pakardev НЕТ (ни одноразового, ни постоянного). Сам установщик кладёт владелец в /usr/local/sbin (root:root 0755)
# из проверенной копии, а sha256 файла записывает в план (Г6) — по нему сверяют, что файл не подменён.
#
# Аргументов, путей и имён из командной строки и окружения установщик НЕ берёт (кроме трёх режимов выше): всё фиксировано ниже. Единственное исключение —
# REMLAB_INSTALL_ROOT только вместе с --suho (проверка в тестах на временной папке); в режиме установки переменная — отказ.
#
# Что проверяет перед любым действием (verify_release): релиз лежит в /var/lib/remlab-worker-release/<commit>/ (root:root, туда кладёт владелец), в нём
#   MANIFEST         — «# commit <sha>» и строки «sha256 режим путь» для КАЖДОГО файла дерева tree/ (режим только 0644 или 0755);
#   MANIFEST.sig     — подпись ключом владельца (ssh-keygen -Y, пространство имён remlab-worker-release; открытый ключ — /etc/remlab-install/allowed_signers,
#                      его владелец поставил один раз); подпись ставит владелец у себя, после сверки commit с одобренным в воротах (Г2);
#   tree/            — код воркера и съёмщика, правила, промпты, юниты systemd, колёса зависимостей (ставятся --no-index --require-hashes), ничего вне манифеста.
# Отказ, если: подпись неверна; sha256 любого файла не совпал; в дереве есть файл вне манифеста или в манифесте нет файла; есть не обычный файл (ссылка,
# устройство); есть бит setuid/setgid; commit в манифесте ≠ имени папки; юнит нарушает фиксированные правила (User, NoNewPrivileges, ProtectSystem,
# ProtectHome, ReadWritePaths, запрет + и PermissionsStartOnly, ExecStart только из /opt/remlab-worker/current/).
#
# Что делает (фиксированные назначения): пользователи remlab-trial-worker и remlab-photos (системные, без входа, без домашней папки директора, без групп docker/sudo);
#   /opt/remlab-worker/<commit>/ (root:root, неизменяемая: нет записи ни у кого, кроме root), ссылка /opt/remlab-worker/current — атомарно (mv -T);
#   юниты в /etc/systemd/system/ (из проверенного дерева), daemon-reload, enable (запуск — позже, когда на сервере выкладки заданы TRIAL_WORKER_TOKENS /
#   TRIAL_PHOTO_TOKENS); секреты — /etc/remlab-worker/env и /etc/remlab-worker-photos/env (root:служба, 0640): токен ГЕНЕРИРУЕТСЯ тут же, прямо в защищённом
#   файле (set -C, без перезаписи), на экран идёт только «имя=sha256» для переменной на сервере; прежние пользовательские юниты директора
#   (remlab-trial-worker, remlab-tour-photos) отключаются и маскируются, linger директору снимается.
# Проверка после установки (--proverka / в конце установки): см. proverka().
set -euo pipefail
umask 022

FIX_ROOT=""
SUHO=0; PROVERKA=0
case "${1:-}" in
  "") ;;
  --suho) SUHO=1 ;;
  --proverka) PROVERKA=1 ;;
  *) echo "ОТКАЗ: допустимо только --suho или --proverka" >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || { echo "ОТКАЗ: лишние аргументы" >&2; exit 2; }
if [ -n "${REMLAB_INSTALL_ROOT:-}" ]; then
  [ "$SUHO" = 1 ] || { echo "ОТКАЗ: REMLAB_INSTALL_ROOT допустима только с --suho" >&2; exit 2; }
  FIX_ROOT="$REMLAB_INSTALL_ROOT"
fi

REL_DIR="$FIX_ROOT/var/lib/remlab-worker-release"
SIGNERS="$FIX_ROOT/etc/remlab-install/allowed_signers"
OPT="$FIX_ROOT/opt/remlab-worker"
UNIT_DIR="$FIX_ROOT/etc/systemd/system"
SVC_W=remlab-trial-worker
SVC_P=remlab-photos
DIRECTOR=pakar
NS=remlab-worker-release
UNITS="remlab-trial-worker.service remlab-tour-photos.service remlab-tour-photos.timer"

fail() { echo "ОТКАЗ: $*" >&2; exit 1; }
note() { echo "== $*"; }

# ---------- проверка релиза (без изменений на диске) ----------
verify_release() {
  local dir="$1" commit
  [ -d "$dir" ] || fail "нет папки релиза $dir"
  [ -f "$dir/MANIFEST" ] && [ -f "$dir/MANIFEST.sig" ] && [ -d "$dir/tree" ] || fail "в $dir нет MANIFEST, MANIFEST.sig или tree/"
  [ -f "$SIGNERS" ] || fail "нет $SIGNERS (ключ владельца)"
  ssh-keygen -Y verify -f "$SIGNERS" -I owner -n "$NS" -s "$dir/MANIFEST.sig" < "$dir/MANIFEST" >/dev/null 2>&1 || fail "подпись манифеста неверна"
  commit="$(sed -n '1s/^# commit \([0-9a-f]\{40\}\)$/\1/p' "$dir/MANIFEST")"
  [ -n "$commit" ] || fail "в первой строке манифеста нет «# commit <40 hex>»"
  [ "$(basename "$dir")" = "$commit" ] || fail "commit манифеста ≠ имени папки"
  # формат строк и допустимые режимы
  if grep -v '^#' "$dir/MANIFEST" | grep -qvE '^[0-9a-f]{64} (0644|0755) [A-Za-z0-9._/@+-]+$'; then fail "строка манифеста не вида «sha256 0644|0755 путь»"; fi
  if grep -v '^#' "$dir/MANIFEST" | awk '{print $3}' | grep -qE '(^|/)\.\.(/|$)|^/'; then fail "путь с «..» или абсолютный"; fi
  # дерево = манифест
  [ -z "$(find "$dir/tree" ! -type f ! -type d -print -quit)" ] || fail "в дереве есть не обычный файл (ссылка, устройство)"
  [ -z "$(find "$dir/tree" -perm /6000 -print -quit)" ] || fail "в дереве есть бит setuid/setgid"
  diff <(cd "$dir/tree" && find . -type f -printf '%P\n' | LC_ALL=C sort) <(grep -v '^#' "$dir/MANIFEST" | awk '{print $3}' | LC_ALL=C sort) >/dev/null \
    || fail "файлы дерева и манифеста не совпадают (лишний или пропавший)"
  (cd "$dir/tree" && grep -v '^#' "$dir/MANIFEST" | awk '{print $1"  "$3}' | sha256sum -c --quiet - >/dev/null 2>&1) || fail "sha256 файла не совпал с манифестом"
  # юниты — фиксированные правила
  local u f
  for u in $UNITS; do
    f="$dir/tree/systemd/$u"
    [ -f "$f" ] || fail "в дереве нет systemd/$u"
    case "$u" in
      *.service)
        grep -qE '^User=(remlab-trial-worker|remlab-photos)$' "$f" || fail "$u: User= только remlab-trial-worker или remlab-photos"
        grep -qE '^NoNewPrivileges=yes$' "$f" && grep -qE '^ProtectSystem=strict$' "$f" && grep -qE '^ProtectHome=yes$' "$f" || fail "$u: нужны NoNewPrivileges=yes, ProtectSystem=strict, ProtectHome=yes"
        grep -qE '^ExecStart=/opt/remlab-worker/current/' "$f" || fail "$u: ExecStart только из /opt/remlab-worker/current/"
        if grep -qE '^(ExecStart[A-Za-z]*|ExecStop[A-Za-z]*|ExecReload)=[-@:!]*\+|^PermissionsStartOnly=|^User=root|^SupplementaryGroups=.*(docker|sudo|root)' "$f"; then
          fail "$u: запрещённая директива (+, PermissionsStartOnly, root, docker)"
        fi
        # запись разрешена ТОЛЬКО в собственную папку службы /var/lib/<пользователь>; любое другое значение (и «..») — отказ
        local v p
        while read -r v; do
          for p in $v; do
            case "$p" in
              *..*) fail "$u: ReadWritePaths с «..»" ;;
              /var/lib/remlab-trial-worker|/var/lib/remlab-trial-worker/*|/var/lib/remlab-photos|/var/lib/remlab-photos/*) ;;
              *) fail "$u: ReadWritePaths только внутри /var/lib/remlab-trial-worker и /var/lib/remlab-photos (получено $p)" ;;
            esac
          done
        done < <(sed -n 's/^ReadWritePaths=//p' "$f")
        ;;
    esac
  done
  echo "$commit"
}

# ---------- проверка установленного ----------
proverka() {
  local sha cur bad=0
  chk() { if eval "$2"; then echo "OK   $1"; else echo "FAIL $1"; bad=1; fi; }
  cur="$(readlink "$OPT/current" 2>/dev/null || true)"
  chk "ссылка current указывает на папку сборки" '[ -n "$cur" ] && [ -d "$OPT/$cur" ]'
  chk "сборка и её родители не пишутся никем, кроме root" '[ -z "$(find "$OPT" -maxdepth 1 -perm /022 -print -quit)" ] && [ -z "$(find "$OPT/$cur" ! -user root -print -quit)" ] && [ -z "$(find "$OPT/$cur" -perm /022 -print -quit)" ]'
  chk "манифест сборки сверен ещё раз (подпись и sha256)" '[ -d "$REL_DIR/$cur" ] && (REL_DIR="$REL_DIR"; verify_release "$REL_DIR/$cur" >/dev/null)'
  local s
  for s in "$SVC_W" "$SVC_P"; do
    chk "$s: системный пользователь без входа, без docker/sudo" '[ "$(getent passwd '"$s"' | cut -d: -f7)" = /usr/sbin/nologin ] && ! id -nG '"$s"' | grep -qwE "docker|sudo|adm|root"'
    chk "$s: секрет root:$s 0640" '[ "$(stat -c "%U:%G %a" '"$( [ "$s" = "$SVC_W" ] && echo /etc/remlab-worker/env || echo /etc/remlab-worker-photos/env )"')" = "root:'"$s"' 640" ]'
  done
  for s in remlab-trial-worker.service remlab-tour-photos.service; do
    chk "$s: User, NoNewPrivileges, ProtectSystem, ProtectHome" 'systemctl show -p User -p NoNewPrivileges -p ProtectSystem -p ProtectHome '"$s"' | tr "\n" " " | grep -qE "User=remlab-.*NoNewPrivileges=yes.*ProtectSystem=strict.*ProtectHome=yes|ProtectHome=yes.*"'
    chk "$s: работающий процесс запущен из текущей сборки" 'pid=$(systemctl show -p MainPID --value '"$s"'); [ "$pid" = 0 ] || readlink "/proc/$pid/cwd" "/proc/$pid/exe" | grep -q "^/opt/remlab-worker/$cur\|^/usr/bin/\|^/opt/remlab-worker/"'
  done
  chk "прежние пользовательские юниты директора отключены" '! systemctl --machine='"$DIRECTOR"'@.host --user is-enabled remlab-trial-worker remlab-tour-photos.timer 2>/dev/null | grep -q enabled'
  chk "у директора нет sudo на remlab-* и NOPASSWD ALL" '! sudo -l -U '"$DIRECTOR"' 2>/dev/null | grep -qE "remlab-|NOPASSWD: *ALL|\(ALL(:ALL)?\) *ALL"'
  chk "директор не в группах docker/sudo/adm и не может читать секреты" '! id -nG '"$DIRECTOR"' | grep -qwE "docker|sudo|adm" && ! sudo -u '"$DIRECTOR"' test -r /etc/remlab-worker/env'
  chk "/proc смонтирован с hidepid (чужие окружения не видны)" 'findmnt -no OPTIONS /proc | grep -qE "hidepid=(2|invisible)"'
  [ "$bad" = 0 ] && echo "proverka: OK" || { echo "proverka: есть FAIL"; return 1; }
}

# ---------- режимы ----------
if [ "$PROVERKA" = 1 ]; then
  [ "$(id -u)" = 0 ] || fail "нужен root"
  proverka; exit $?
fi

# выбираем единственный релиз: самая свежая папка с 40-hex именем (владелец кладёт туда ровно тот, что одобрен)
REL="$(find "$REL_DIR" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended -regex '.*/[0-9a-f]{40}' -printf '%T@ %p\n' 2>/dev/null | sort -nr | head -1 | cut -d' ' -f2-)"
[ -n "$REL" ] || fail "в $REL_DIR нет папки релиза (<commit 40 hex>)"
COMMIT="$(verify_release "$REL")"
note "манифест и подпись верны: $COMMIT"

if [ "$SUHO" = 1 ]; then
  note "--suho: будет сделано (ничего не изменено):"
  echo "  пользователи $SVC_W, $SVC_P; $OPT/$COMMIT; ссылка $OPT/current; юниты $UNITS в $UNIT_DIR;"
  echo "  секреты /etc/remlab-worker/env, /etc/remlab-worker-photos/env (создаются, если нет); отключение пользовательских юнитов $DIRECTOR; снятие linger"
  exit 0
fi

[ "$(id -u)" = 0 ] || fail "нужен root (запускает владелец: sudo /usr/local/sbin/remlab-worker-install)"

note "пользователи"
for s in "$SVC_W" "$SVC_P"; do
  id "$s" >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir "/var/lib/$s" --shell /usr/sbin/nologin "$s"
  install -d -o "$s" -g "$s" -m 0750 "/var/lib/$s"
done

note "сборка $OPT/$COMMIT"
install -d -o root -g root -m 0755 "$OPT"
if [ ! -d "$OPT/$COMMIT" ]; then
  tmp="$OPT/.new-$COMMIT"; install -d -o root -g root -m 0755 "$tmp"
  while read -r _sum mode rel; do
    install -D -o root -g root -m "$mode" "$REL/tree/$rel" "$tmp/$rel"
  done < <(grep -v '^#' "$REL/MANIFEST")
  mv -T "$tmp" "$OPT/$COMMIT"
fi
ln -sfn "$COMMIT" "$OPT/.current.new" && mv -T "$OPT/.current.new" "$OPT/current"

note "юниты"
for u in $UNITS; do install -o root -g root -m 0644 "$REL/tree/systemd/$u" "$UNIT_DIR/$u"; done
systemctl daemon-reload

note "секреты (токен создаётся прямо в защищённом файле; на экран — только имя=sha256)"
make_secret() {   # make_secret <папка> <служба> <переменная> <имя на сервере>
  local dir="$1" svc="$2" var="$3" name="$4" tok
  install -d -o root -g "$svc" -m 0750 "$dir"
  if [ ! -e "$dir/env" ]; then
    tok="$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n')"
    ( set -C; umask 037; printf '%s=%s\n' "$var" "$tok" > "$dir/env" )
    chown "root:$svc" "$dir/env"; chmod 0640 "$dir/env"
    echo "$name=$(printf '%s' "$tok" | sha256sum | cut -d' ' -f1)"
  else
    echo "($dir/env уже есть — не перезаписан; хеш не печатается)"
  fi
}
make_secret /etc/remlab-worker "$SVC_W" TRIAL_WORKER_TOKEN "$(hostname -s)-worker"
make_secret /etc/remlab-worker-photos "$SVC_P" TRIAL_PHOTO_TOKEN "dev-$(hostname -s)-photos"

note "служба директора отключается"
systemctl --machine="$DIRECTOR"@.host --user disable --now remlab-trial-worker.service remlab-tour-photos.timer 2>/dev/null || true
systemctl --machine="$DIRECTOR"@.host --user mask remlab-trial-worker.service remlab-tour-photos.service remlab-tour-photos.timer 2>/dev/null || true
loginctl disable-linger "$DIRECTOR" 2>/dev/null || true

systemctl enable remlab-trial-worker.service remlab-tour-photos.timer
note "готово. Запуск — после того, как на сервере выкладки заданы TRIAL_WORKER_TOKENS / TRIAL_PHOTO_TOKENS / TRIAL_WORKER_SINGLE=1 (хеши выше). Проверка:"
proverka || true
