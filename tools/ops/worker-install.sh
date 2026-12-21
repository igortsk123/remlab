#!/bin/bash
# ЧЕРНОВИК (Z101-Г, блокер Astra v3.7 №1 и «что удерживает Г6» v3.8; план T-20261221-test-sreda, Г6). НЕ ЗАПУСКАТЬ без слова владельца. Код — для разбора Astra и владельца.
#
# ЕДИНСТВЕННЫЙ установщик защищённых служб воркера на pakardev. Ставит и запускает его ТОЛЬКО ВЛАДЕЛЕЦ, по консоли, одной командой:
#     sudo /usr/local/sbin/remlab-worker-install            # установка (нужен root)
#     /usr/local/sbin/remlab-worker-install --suho          # только проверка релиза и уже стоящей сборки; ничего не меняет, root не нужен
#     sudo /usr/local/sbin/remlab-worker-install --proverka # проверка установленного и ЗАПУЩЕННОГО (после запуска служб)
# У директора sudo на этот файл и вообще на pakardev НЕТ (ни одноразового, ни постоянного). Сам установщик кладёт владелец в /usr/local/sbin (root:root 0755)
# из проверенной копии, а sha256 файла записывает в план (Г6) — по нему сверяют, что файл не подменён.
#
# Аргументов, путей и имён из командной строки и окружения установщик НЕ берёт (кроме трёх режимов выше): всё фиксировано ниже. PATH в рабочем режиме
# закреплён. Единственное исключение — REMLAB_INSTALL_ROOT (корень для проверки на временной папке в тестах): допустима только с --suho / --proverka
# (они ничего не меняют) и для тестов (REMLAB_TEST_LIB=1: подключить функции без запуска); в режиме установки переменная — отказ.
#
# Что проверяет перед любым действием (verify_release): релиз лежит в /var/lib/remlab-worker-release/<commit>/ (root:root, туда кладёт владелец), в нём
#   MANIFEST         — «# commit <sha>» и строки «sha256 режим путь» для КАЖДОГО файла дерева tree/ (режим только 0644 или 0755);
#   MANIFEST.sig     — подпись ключом владельца (ssh-keygen -Y, пространство имён remlab-worker-release; открытый ключ — /etc/remlab-install/allowed_signers,
#                      его владелец поставил один раз); подпись ставит владелец у себя, после сверки commit с одобренным в воротах (Г2);
#   tree/            — код воркера и съёмщика, ИНТЕРПРЕТАТОРЫ (venv/bin/python и node/bin/node — копии внутри сборки, не ссылки наружу), правила, промпты,
#                      юниты systemd, колёса зависимостей (ставятся --no-index --require-hashes), ничего вне манифеста.
# Отказ, если: подпись неверна; sha256 любого файла не совпал; в дереве есть файл вне манифеста или в манифесте нет файла; есть не обычный файл (ссылка,
# устройство); есть бит setuid/setgid; commit в манифесте ≠ имени папки; юнит нарушает фиксированные правила (User= — ровно служебный пользователь этого юнита,
# полный набор защитных свойств REQ_PROPS, ReadWritePaths= только /var/lib/<пользователь>, ExecStart= ровно ожидаемый интерпретатор и путь из /opt/remlab-worker/current/).
#
# Уже стоящая сборка /opt/remlab-worker/<commit> НЕ принимается «как есть» (verify_installed): сверяются хеши, режимы, владельцы, лишние файлы и каталоги,
# ссылки, setuid; расхождение — стоп. Остаток прерванной установки (.new-*) — стоп, владелец убирает вручную.
#
# Что делает (фиксированные назначения): пользователи remlab-trial-worker и remlab-photos (системные, без входа, без домашней папки директора, без групп docker/sudo);
#   /opt/remlab-worker/<commit>/ (root:root, неизменяемая), ссылка /opt/remlab-worker/current — атомарно (mv -T);
#   юниты в /etc/systemd/system/ (из проверенного дерева), daemon-reload; секреты — /etc/remlab-worker/env и /etc/remlab-worker-photos/env (root:служба, 0640):
#   токен ГЕНЕРИРУЕТСЯ тут же, прямо в защищённом файле (set -C, без перезаписи), на экран идёт только «имя=sha256»; /proc с hidepid=2; прежние пользовательские
#   юниты директора (remlab-trial-worker, remlab-tour-photos) отключаются и маскируются, linger директору снимается — ЛЮБАЯ ошибка здесь — стоп.
#   Потом итоговая проверка (proverka ustanovka): не прошла — установка заканчивается ОШИБКОЙ и службы НЕ включаются. Запуск служб — после того, как на сервере
#   выкладки заданы TRIAL_WORKER_TOKENS / TRIAL_PHOTO_TOKENS / TRIAL_WORKER_SINGLE=1; после запуска владелец делает --proverka (требует MainPID>0 и сверяет процесс).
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
  [ "$SUHO" = 1 ] || [ "$PROVERKA" = 1 ] || [ "${REMLAB_TEST_LIB:-}" = 1 ] || { echo "ОТКАЗ: REMLAB_INSTALL_ROOT допустима только с --suho, --proverka (и в тестах)" >&2; exit 2; }
  FIX_ROOT="$REMLAB_INSTALL_ROOT"
fi
[ -n "$FIX_ROOT" ] || export PATH=/usr/sbin:/usr/bin:/sbin:/bin

REL_DIR="$FIX_ROOT/var/lib/remlab-worker-release"
SIGNERS="$FIX_ROOT/etc/remlab-install/allowed_signers"
OPT="$FIX_ROOT/opt/remlab-worker"
UNIT_DIR="$FIX_ROOT/etc/systemd/system"
PROC="$FIX_ROOT/proc"
SVC_W=remlab-trial-worker
SVC_P=remlab-photos
DIRECTOR=pakar
NS=remlab-worker-release
UNITS="remlab-trial-worker.service remlab-tour-photos.service remlab-tour-photos.timer"
SERVICES="remlab-trial-worker.service remlab-tour-photos.service"
# владелец файлов установленного: root:root (в тестах на временной папке — пользователь теста)
OWN_U=root; OWN_G=root
if [ -n "$FIX_ROOT" ]; then OWN_U="${REMLAB_TEST_OWNER_U:-root}"; OWN_G="${REMLAB_TEST_OWNER_G:-root}"; fi
# полный набор защитных свойств службы (и в файле юнита, и в `systemctl show` работающей службы)
REQ_PROPS="NoNewPrivileges=yes ProtectSystem=strict ProtectHome=yes PrivateTmp=yes ProtectKernelTunables=yes ProtectKernelModules=yes ProtectControlGroups=yes RestrictSUIDSGID=yes LockPersonality=yes"
CUR_LINK=/opt/remlab-worker/current     # путь, как он записан в юнитах (не зависит от FIX_ROOT)

fail() { echo "ОТКАЗ: $*" >&2; exit 1; }
note() { echo "== $*"; }

# у каждой службы: пользователь, интерпретатор (внутри сборки) и аргументы — ровно эти
unit_spec() {   # unit_spec <юнит> → U, INTERP (путь от корня сборки), ARGS (абсолютные, через current)
  case "$1" in
    remlab-trial-worker.service) U=remlab-trial-worker; INTERP=venv/bin/python; ARGS="-u $CUR_LINK/tools/floorplan/worker.py" ;;
    remlab-tour-photos.service) U=remlab-photos; INTERP=node/bin/node; ARGS="$CUR_LINK/tools/ops/tour-auto-photos.mjs" ;;
    *) fail "нет описания юнита $1" ;;
  esac
}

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
  local u f U INTERP ARGS prop v p
  for u in $UNITS; do
    f="$dir/tree/systemd/$u"
    [ -f "$f" ] || fail "в дереве нет systemd/$u"
    case "$u" in
      *.service)
        unit_spec "$u"
        grep -qxF "User=$U" "$f" || fail "$u: User= ровно $U"
        for prop in $REQ_PROPS; do grep -qxF "$prop" "$f" || fail "$u: нет обязательного свойства $prop"; done
        grep -qxF "CapabilityBoundingSet=" "$f" || fail "$u: нужно пустое CapabilityBoundingSet="
        [ "$(grep -c '^ExecStart=' "$f")" = 1 ] && grep -qxF "ExecStart=$CUR_LINK/$INTERP $ARGS" "$f" || fail "$u: ExecStart= только ровно «$CUR_LINK/$INTERP $ARGS»"
        if grep -qE '^(ExecStart[A-Za-z]*|ExecStop[A-Za-z]*|ExecReload)=[-@:!]*\+|^PermissionsStartOnly=|^User=root|^SupplementaryGroups=.*(docker|sudo|root)' "$f"; then
          fail "$u: запрещённая директива (+, PermissionsStartOnly, root, docker)"
        fi
        # запись разрешена ТОЛЬКО в собственную папку службы /var/lib/<пользователь>; любое другое значение (и «..») — отказ
        while read -r v; do
          for p in $v; do
            case "$p" in
              *..*) fail "$u: ReadWritePaths с «..»" ;;
              "/var/lib/$U"|"/var/lib/$U"/*) ;;
              *) fail "$u: ReadWritePaths только внутри /var/lib/$U (получено $p)" ;;
            esac
          done
        done < <(sed -n 's/^ReadWritePaths=//p' "$f")
        ;;
    esac
  done
  echo "$commit"
}

# ---------- уже стоящая сборка: сверка с подписанным манифестом (никакого «используем как есть») ----------
verify_installed() {   # verify_installed <папка сборки> <папка релиза с проверенным MANIFEST>
  local inst="$1" rel="$2" m
  m="$rel/MANIFEST"
  [ -d "$inst" ] && [ ! -L "$inst" ] || fail "$inst — не обычный каталог (ссылка или нет)"
  [ -z "$(find "$inst" ! -type f ! -type d -print -quit)" ] || fail "в установленной сборке есть не обычный файл (ссылка, устройство): $(find "$inst" ! -type f ! -type d -print -quit)"
  [ -z "$(find "$inst" -perm /6000 -print -quit)" ] || fail "в установленной сборке есть бит setuid/setgid: $(find "$inst" -perm /6000 -print -quit)"
  [ -z "$(find "$inst" \( ! -user "$OWN_U" -o ! -group "$OWN_G" \) -print -quit)" ] || fail "в установленной сборке владелец не $OWN_U:$OWN_G: $(find "$inst" \( ! -user "$OWN_U" -o ! -group "$OWN_G" \) -print -quit)"
  [ -z "$(find "$inst" -type d ! -perm 0755 ! -perm 0555 -print -quit)" ] || fail "в установленной сборке режим каталога не 0755/0555: $(find "$inst" -type d ! -perm 0755 ! -perm 0555 -print -quit)"
  diff <(cd "$inst" && find . -type f -printf '%P\n' | LC_ALL=C sort) <(grep -v '^#' "$m" | awk '{print $3}' | LC_ALL=C sort) >/dev/null \
    || fail "установленная сборка $inst: файлы не совпадают с манифестом (лишний или пропавший)"
  diff <(cd "$inst" && find . -mindepth 1 -type d -printf '%P\n' | LC_ALL=C sort) \
       <(grep -v '^#' "$m" | awk '{n=split($3,a,"/"); p=""; for(i=1;i<n;i++){p=p a[i]; print p; p=p "/"}}' | LC_ALL=C sort -u) >/dev/null \
    || fail "установленная сборка $inst: лишний каталог"
  (cd "$inst" && grep -v '^#' "$m" | awk '{print $1"  "$3}' | sha256sum -c --quiet - >/dev/null 2>&1) || fail "установленная сборка $inst: sha256 файла не совпал с манифестом"
  diff <(cd "$inst" && find . -type f -printf '%m %P\n' | LC_ALL=C sort) <(grep -v '^#' "$m" | awk '{x=$2; sub(/^0/,"",x); print x" "$3}' | LC_ALL=C sort) >/dev/null \
    || fail "установленная сборка $inst: режим файла не совпал с манифестом"
}

# ---------- проверка установленного и работающего ----------
BAD=0
ok()  { echo "OK   $1"; }
bad() { echo "FAIL $1"; BAD=1; }
chk() { local d="$1"; shift; if "$@"; then ok "$d"; else bad "$d"; fi; }

c_cur_target() {   # current → <OPT>/<утверждённый commit>
  [ "$(readlink -f "$OPT/current" 2>/dev/null)" = "$(readlink -f "$OPT")/$COMMIT" ]
}
c_perm_target() {  # права — у ЦЕЛИ ссылки current (у самой ссылки всегда 0777), и у каталога сборок и его родителя
  local tgt top par
  tgt="$(readlink -f "$OPT/current")" || return 1
  top="$(readlink -f "$OPT")"; par="$(dirname "$top")"
  [ -d "$tgt" ] || return 1
  [ -z "$(find "$tgt" -perm /022 -print -quit)" ] || return 1                                   # цель: ни у кого нет записи
  [ -z "$(find "$tgt" \( ! -user "$OWN_U" -o ! -group "$OWN_G" \) -print -quit)" ] || return 1
  [ -z "$(find "$top" -mindepth 1 -maxdepth 1 ! -type l -perm /022 -print -quit)" ] || return 1 # прочие сборки рядом
  [ -z "$(find "$top" "$par" -maxdepth 0 \( -perm /022 -o ! -user "$OWN_U" \) -print -quit)" ] || return 1
  [ "$(stat -c %U "$OPT/current")" = "$OWN_U" ]                                                  # сама ссылка — только хозяин root
}
c_installed_tree() { ( verify_installed "$OPT/$COMMIT" "$REL" ) >/dev/null 2>&1; }
c_release() { ( verify_release "$REL" ) >/dev/null 2>&1; }
c_user() {   # системный пользователь: без входа, без docker/sudo/adm/root
  [ "$(getent passwd "$1" | cut -d: -f7)" = /usr/sbin/nologin ] && ! id -nG "$1" | grep -qwE "docker|sudo|adm|root"
}
c_secret() { local g="$2"; [ -z "$FIX_ROOT" ] || g="$OWN_G"; [ "$(stat -c '%U:%G %a' "$1")" = "$OWN_U:$g 640" ]; }
c_unit_file() {   # установленный юнит = юнит из проверенного дерева, root 0644
  [ -f "$UNIT_DIR/$1" ] && cmp -s "$UNIT_DIR/$1" "$REL/tree/systemd/$1" && [ "$(stat -c '%U:%G %a' "$UNIT_DIR/$1")" = "$OWN_U:$OWN_G 644" ]
}
c_old_units_off() {
  local out
  out="$(systemctl --machine="$DIRECTOR"@.host --user is-enabled remlab-trial-worker.service remlab-tour-photos.service remlab-tour-photos.timer 2>/dev/null || true)"
  ! printf '%s\n' "$out" | grep -qE '^(enabled|linked|alias)'
}
c_director_sudo() { ! sudo -l -U "$DIRECTOR" 2>/dev/null | grep -qE "remlab-|NOPASSWD: *ALL|\(ALL(:ALL)?\) *ALL"; }
c_director_groups() { ! id -nG "$DIRECTOR" | grep -qwE "docker|sudo|adm" && ! sudo -u "$DIRECTOR" test -r "$FIX_ROOT/etc/remlab-worker/env"; }
c_hidepid() { findmnt -no OPTIONS /proc | grep -qE "hidepid=(2|invisible)"; }

# службы: фактически загруженные свойства, а не только файл юнита
svc_check() {   # svc_check <юнит> <ustanovka|polnaya>
  local u="$1" mode="$2" U INTERP ARGS props pid exe want want_path ex prop
  unit_spec "$u"
  props="$(systemctl show -p User -p MainPID -p ActiveState -p FragmentPath -p DropInPaths -p NeedDaemonReload -p ExecStart -p SupplementaryGroups \
           -p CapabilityBoundingSet -p ReadWritePaths -p NoNewPrivileges -p ProtectSystem -p ProtectHome -p PrivateTmp -p ProtectKernelTunables \
           -p ProtectKernelModules -p ProtectControlGroups -p RestrictSUIDSGID -p LockPersonality "$u" 2>/dev/null)" || { bad "$u: systemctl show не ответил"; return; }
  get() { printf '%s\n' "$props" | sed -n "s/^$1=//p" | head -1; }
  [ "$(get User)" = "$U" ] && ok "$u: User=$U" || bad "$u: User=$(get User) (ожидалось ровно $U)"
  for prop in $REQ_PROPS; do
    [ "$(get "${prop%%=*}")" = "${prop#*=}" ] && ok "$u: $prop" || bad "$u: $prop (загружено: «$(get "${prop%%=*}")»)"
  done
  [ -z "$(get CapabilityBoundingSet)" ] && ok "$u: CapabilityBoundingSet пусто" || bad "$u: CapabilityBoundingSet=$(get CapabilityBoundingSet)"
  [ -z "$(get SupplementaryGroups)" ] && ok "$u: без дополнительных групп" || bad "$u: SupplementaryGroups=$(get SupplementaryGroups)"
  [ "$(get ReadWritePaths)" = "/var/lib/$U" ] && ok "$u: ReadWritePaths=/var/lib/$U" || bad "$u: ReadWritePaths=«$(get ReadWritePaths)»"
  [ "$(get FragmentPath)" = "/etc/systemd/system/$u" ] && ok "$u: юнит из /etc/systemd/system" || bad "$u: FragmentPath=$(get FragmentPath)"
  [ -z "$(get DropInPaths)" ] && ok "$u: нет drop-in файлов" || bad "$u: есть drop-in: $(get DropInPaths)"
  [ "$(get NeedDaemonReload)" = no ] && ok "$u: daemon-reload не требуется" || bad "$u: NeedDaemonReload=$(get NeedDaemonReload)"
  ex="$(get ExecStart)"
  want_path="$CUR_LINK/$INTERP"
  if [ "$(printf '%s' "$ex" | grep -o 'path=' | wc -l)" = 1 ] \
     && [ "$(printf '%s' "$ex" | sed -n 's/^{ path=\([^ ]*\) ;.*/\1/p')" = "$want_path" ] \
     && [ "$(printf '%s' "$ex" | sed -n 's/.*argv\[\]=\(.*\) ; ignore_errors=.*/\1/p')" = "$want_path $ARGS" ]; then
    ok "$u: ExecStart — ровно $want_path $ARGS"
  else
    bad "$u: ExecStart не тот (ожидалось ровно «$want_path $ARGS»; загружено: $ex)"
  fi
  pid="$(get MainPID)"
  if [ "${pid:-0}" -gt 0 ] 2>/dev/null; then
    exe="$(readlink "$PROC/$pid/exe" 2>/dev/null || true)"
    want="$(readlink -f "$OPT")/$COMMIT/$INTERP"
    [ "$exe" = "$want" ] && ok "$u: процесс $pid запущен из утверждённой сборки ($COMMIT)" || bad "$u: процесс $pid запущен из «$exe», ожидалось $want"
    [ "$(awk '/^Uid:/{print $2" "$3}' "$PROC/$pid/status" 2>/dev/null)" = "$(id -u "$U") $(id -u "$U")" ] && ok "$u: процесс от пользователя $U" || bad "$u: процесс $pid не от пользователя $U"
  elif [ "$mode" = polnaya ]; then
    bad "$u: MainPID=${pid:-?} — служба не запущена (--proverka проверяет работающую)"
  else
    echo "--   $u: не запущена — проверка процесса после запуска: sudo /usr/local/sbin/remlab-worker-install --proverka"
  fi
}

proverka() {   # proverka <ustanovka|polnaya>; возвращает 1, если есть хоть один FAIL
  local mode="$1" s u
  BAD=0
  chk "ссылка current указывает на сборку утверждённого commit $COMMIT" c_cur_target
  chk "права у цели current, каталога сборок и родителя: root, записи нет ни у кого" c_perm_target
  chk "подписанный манифест релиза верен" c_release
  chk "установленная сборка = манифест (хеши, режимы, владельцы, лишние файлы, ссылки, setuid)" c_installed_tree
  for s in "$SVC_W" "$SVC_P"; do
    chk "$s: системный пользователь без входа, без docker/sudo" c_user "$s"
  done
  chk "секрет воркера $OWN_U:$SVC_W 0640" c_secret "$FIX_ROOT/etc/remlab-worker/env" "$SVC_W"
  chk "секрет съёмщика $OWN_U:$SVC_P 0640" c_secret "$FIX_ROOT/etc/remlab-worker-photos/env" "$SVC_P"
  for u in $UNITS; do chk "$u: установленный файл = файл из проверенной сборки" c_unit_file "$u"; done
  for u in $SERVICES; do svc_check "$u" "$mode"; done
  chk "прежние пользовательские юниты директора отключены" c_old_units_off
  chk "у директора нет sudo на remlab-* и NOPASSWD ALL" c_director_sudo
  chk "директор не в группах docker/sudo/adm и не читает секреты" c_director_groups
  chk "/proc смонтирован с hidepid (чужие окружения не видны)" c_hidepid
  if [ "$BAD" = 0 ]; then echo "proverka: OK"; return 0; fi
  echo "proverka: есть FAIL"; return 1
}

# ---------- шаги установки ----------
install_tree() {
  local tmp rel mode _sum
  [ ! -e "$OPT/.new-$COMMIT" ] || fail "остаток прерванной установки $OPT/.new-$COMMIT — владелец убирает вручную (mv в ~/remlab-logs/_k-ubore/) и запускает снова"
  install -d -o root -g root -m 0755 "$OPT"
  if [ -e "$OPT/$COMMIT" ] || [ -L "$OPT/$COMMIT" ]; then
    note "сборка $OPT/$COMMIT уже есть — сверяю с манифестом"
    verify_installed "$OPT/$COMMIT" "$REL"
  else
    tmp="$OPT/.new-$COMMIT"; install -d -o root -g root -m 0755 "$tmp"
    while read -r _sum mode rel; do
      install -D -o root -g root -m "$mode" "$REL/tree/$rel" "$tmp/$rel"
    done < <(grep -v '^#' "$REL/MANIFEST")
    verify_installed "$tmp" "$REL"
    mv -T "$tmp" "$OPT/$COMMIT"
  fi
  ln -sfn "$COMMIT" "$OPT/.current.new" && mv -T "$OPT/.current.new" "$OPT/current"
}

stop_old_unit() {   # прежний пользовательский юнит директора: отключить и замаскировать; ошибка — стоп с понятным текстом
  local u="$1" st
  st="$(systemctl --machine="$DIRECTOR"@.host --user is-enabled "$u" 2>&1 || true)"
  case "$st" in
    masked*) ;;      # уже замаскирован; работает ли он ещё — проверяется ниже
    *)
      case "$st" in
        enabled*|linked*|alias*|static*)
          systemctl --machine="$DIRECTOR"@.host --user disable --now "$u" || fail "не удалось отключить прежнюю службу директора $u. Установка остановлена; отключите её вручную (systemctl --user -M $DIRECTOR@ disable --now $u) и запустите установщик снова — он повторяем" ;;
      esac
      systemctl --machine="$DIRECTOR"@.host --user mask "$u" || fail "не удалось замаскировать прежнюю службу директора $u. Установка остановлена; замаскируйте вручную (systemctl --user -M $DIRECTOR@ mask $u) и запустите установщик снова" ;;
  esac
  if systemctl --machine="$DIRECTOR"@.host --user is-active "$u" >/dev/null 2>&1; then
    fail "прежняя служба директора $u всё ещё работает — остановите её вручную и запустите установщик снова"
  fi
}

disable_old() {
  local u
  for u in remlab-trial-worker.service remlab-tour-photos.service remlab-tour-photos.timer; do stop_old_unit "$u"; done
  loginctl disable-linger "$DIRECTOR" || fail "не удалось снять linger у $DIRECTOR (loginctl disable-linger $DIRECTOR) — сделайте вручную и запустите установщик снова"
}

set_hidepid() {   # /proc с hidepid=2: сразу и в fstab (только если строки proc там ещё нет; иная — владельцу)
  if ! findmnt -no OPTIONS /proc | grep -qE "hidepid=(2|invisible)"; then
    mount -o remount,hidepid=2 /proc || fail "не удалось смонтировать /proc с hidepid=2"
  fi
  if ! grep -qE '^[^#]*[[:space:]]/proc[[:space:]]' /etc/fstab; then
    printf 'proc /proc proc defaults,hidepid=2 0 0\n' >> /etc/fstab
  elif ! grep -E '^[^#]*[[:space:]]/proc[[:space:]]' /etc/fstab | grep -qE "hidepid=(2|invisible)"; then
    fail "в /etc/fstab есть строка /proc без hidepid=2 — допишите вручную (hidepid=2) и запустите установщик снова"
  fi
}

finish_install() {   # итоговая проверка: не прошла — ошибка установки, службы не включаются
  proverka ustanovka || fail "итоговая проверка не пройдена (FAIL выше) — службы НЕ включены. Устраните и запустите установщик снова"
}

# подключение функций в тестах (только с корнем-заменой; в рабочем режиме FIX_ROOT пуст и это не действует)
if [ "${REMLAB_TEST_LIB:-}" = 1 ] && [ -n "$FIX_ROOT" ]; then return 0 2>/dev/null || exit 0; fi

# ---------- режимы ----------
# выбираем единственный релиз: самая свежая папка с 40-hex именем (владелец кладёт туда ровно тот, что одобрен)
REL="$(find "$REL_DIR" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended -regex '.*/[0-9a-f]{40}' -printf '%T@ %p\n' 2>/dev/null | sort -nr | head -1 | cut -d' ' -f2-)"
[ -n "$REL" ] || fail "в $REL_DIR нет папки релиза (<commit 40 hex>)"
COMMIT="$(verify_release "$REL")"
note "манифест и подпись верны: $COMMIT"

if [ "$PROVERKA" = 1 ]; then
  [ -n "$FIX_ROOT" ] || [ "$(id -u)" = 0 ] || fail "нужен root"
  proverka polnaya; exit $?
fi

if [ "$SUHO" = 1 ]; then
  if [ -e "$OPT/$COMMIT" ] || [ -L "$OPT/$COMMIT" ]; then
    verify_installed "$OPT/$COMMIT" "$REL"
    note "уже стоящая сборка $OPT/$COMMIT сверена с манифестом"
  fi
  note "--suho: будет сделано (ничего не изменено):"
  echo "  пользователи $SVC_W, $SVC_P; $OPT/$COMMIT; ссылка $OPT/current; юниты $UNITS в $UNIT_DIR;"
  echo "  секреты /etc/remlab-worker/env, /etc/remlab-worker-photos/env (создаются, если нет); /proc с hidepid=2; отключение пользовательских юнитов $DIRECTOR; снятие linger"
  exit 0
fi

[ "$(id -u)" = 0 ] || fail "нужен root (запускает владелец: sudo /usr/local/sbin/remlab-worker-install)"

note "пользователи"
for s in "$SVC_W" "$SVC_P"; do
  id "$s" >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir "/var/lib/$s" --shell /usr/sbin/nologin "$s"
  install -d -o "$s" -g "$s" -m 0750 "/var/lib/$s"
done

note "сборка $OPT/$COMMIT"
install_tree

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

note "/proc с hidepid=2"
set_hidepid

note "прежние службы директора отключаются"
disable_old

note "итоговая проверка (до включения)"
finish_install

systemctl enable remlab-trial-worker.service remlab-tour-photos.timer
note "готово. Запуск — после того, как на сервере выкладки заданы TRIAL_WORKER_TOKENS / TRIAL_PHOTO_TOKENS / TRIAL_WORKER_SINGLE=1 (хеши выше). После запуска: sudo /usr/local/sbin/remlab-worker-install --proverka"
