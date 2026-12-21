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
# устройство); есть бит setuid/setgid; commit в манифесте ≠ имени папки; юнит не укладывается в СТРОГИЙ РАЗРЕШИТЕЛЬНЫЙ шаблон (unit_template_check: допустимы только перечисленные секции, ключи и значения;
# любой лишний ключ, в том числе ExecStartPre/Post, ExecStop*, ExecReload, Environment вне списка, — отказ; User= — ровно служебный пользователь, полный набор
# защитных свойств REQ_PROPS, ReadWritePaths= ровно /var/lib/<пользователь>, ExecStart= ровно ожидаемый интерпретатор и путь из /opt/remlab-worker/current/).
# Граница доверия (verify_release_trust): сам релиз и ВСЕ его родители, а также ключ владельца и его каталог — root:root без записи у группы и прочих.
#
# Уже стоящая сборка /opt/remlab-worker/<commit> НЕ принимается «как есть» (verify_installed): сверяются хеши, режимы, владельцы, лишние файлы и каталоги,
# ссылки, setuid; расхождение — стоп. Остаток прерванной установки (.new-*) — стоп, владелец убирает вручную.
#
# Что делает (фиксированные назначения): пользователи remlab-trial-worker и remlab-photos (системные, без входа, без домашней папки директора, без групп docker/sudo);
#   /opt/remlab-worker/<commit>/ (root:root, неизменяемая), ссылка /opt/remlab-worker/current — атомарно (mv -T);
#   юниты в /etc/systemd/system/ (из проверенной копии В СБОРКЕ, не из исходного релиза), daemon-reload; секреты — /etc/remlab-worker/env и /etc/remlab-worker-photos/env (root:служба, 0640):
#   токен ГЕНЕРИРУЕТСЯ тут же, прямо в защищённом файле (set -C, без перезаписи), на экран идёт только «имя=sha256»; прежние пользовательские
#   юниты директора (remlab-trial-worker, remlab-tour-photos) отключаются и маскируются, linger директору снимается — ЛЮБАЯ ошибка здесь — стоп.
#   hidepid=2 на /proc установщик только ПРОВЕРЯЕТ (/proc и /etc/fstab не меняет): нет — отказ до любых изменений («сначала шаг владельца hidepid», план Г6, шаг 0).
#   Ошибка связи с systemd (пользовательским директора и системным) — отказ, не «служб нет». Потом итоговая проверка (proverka ustanovka): не прошла — установка заканчивается ОШИБКОЙ и службы НЕ включаются. Запуск служб — после того, как на сервере
#   выкладки заданы TRIAL_WORKER_TOKENS / TRIAL_PHOTO_TOKENS / TRIAL_WORKER_SINGLE=1; после запуска владелец делает --proverka (демон: ActiveState=active, MainPID>0, /proc/<pid>/exe и cmdline; таймерная служба: таймер и последний запуск).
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
unit_spec() {   # unit_spec <юнит> → U, INTERP (путь от корня сборки), ARGS (абсолютные, через current), KIND (daemon|timer), KTYPE (Type=), ENVF
  KIND=daemon
  case "$1" in
    remlab-trial-worker.service) U=remlab-trial-worker; INTERP=venv/bin/python; ARGS="-u $CUR_LINK/tools/floorplan/worker.py"; KTYPE=simple; ENVF=/etc/remlab-worker/env ;;
    remlab-tour-photos.service) U=remlab-photos; INTERP=node/bin/node; ARGS="$CUR_LINK/tools/ops/tour-auto-photos.mjs --claim"; KTYPE=oneshot; ENVF=/etc/remlab-worker-photos/env; KIND=timer ;;
    *) fail "нет описания юнита $1" ;;
  esac
}

# ---------- строгий РАЗРЕШИТЕЛЬНЫЙ шаблон юнита (Astra v3.9): допустимы только перечисленные секции, ключи и значения; всё прочее — отказ ----------
unit_value_ok() {   # unit_value_ok <юнит> <Секция.Ключ> <значение> → 0, если ЭТО значение этого ключа есть в шаблоне
  local u="$1" k="$2" v="$3" U INTERP ARGS KTYPE ENVF KIND tok name val
  case "$u" in
    *.service)
      unit_spec "$u"
      if [ "${k%%.*}" = Service ]; then for tok in $REQ_PROPS; do [ "$tok" = "${k#Service.}=$v" ] && return 0; done; fi
      case "$k" in
        Unit.Description) [[ "$v" != *[\`\$\\%]* ]] && [ -n "$v" ] ;;
        Unit.After|Unit.Wants) [ "$v" = network-online.target ] ;;
        Unit.StartLimitIntervalSec) [ "$v" = 0 ] ;;
        Service.Type) [ "$v" = "$KTYPE" ] ;;
        Service.User|Service.Group) [ "$v" = "$U" ] ;;
        Service.WorkingDirectory|Service.ReadWritePaths) [ "$v" = "/var/lib/$U" ] ;;
        Service.EnvironmentFile) [ "$v" = "$ENVF" ] ;;
        Service.ExecStart) [ "$v" = "$CUR_LINK/$INTERP $ARGS" ] ;;     # ExecStartPre/Post, ExecStop*, ExecReload, ExecCondition — шаблоном не предусмотрены: ключа нет
        Service.CapabilityBoundingSet) [ -z "$v" ] ;;
        Service.Environment)
          [[ "$v" =~ ^[A-Za-z0-9_.:/=@\ -]+$ ]] || return 1          # без кавычек, %, $ и знаков раскрытия
          for tok in $v; do
            name="${tok%%=*}"; val="${tok#*=}"
            case "$name" in
              TRIAL_API_URL) [[ "$val" =~ ^https://[A-Za-z0-9.-]+$ ]] || return 1 ;;
              TRIAL_WORK_DIR|TMPDIR) [[ "$val" =~ ^/var/lib/$U(/[A-Za-z0-9._-]+)*$ ]] || return 1 ;;
              PYTHONUNBUFFERED|TRIAL_WORKER_SINGLE) [ "$val" = 1 ] || return 1 ;;
              TRIAL_TOUR_WARM) [[ "$val" =~ ^[01]$ ]] || return 1 ;;
              TOUR_SLOT_CORES) [[ "$val" =~ ^[0-9]$ ]] || return 1 ;;
              TRIAL_WORKER_ID|TRIAL_PHOTO_WORKER_ID) [[ "$val" =~ ^[A-Za-z0-9_.:-]{1,64}$ ]] || return 1 ;;
              *) return 1 ;;
            esac
            [ "$tok" != "$name" ] || return 1
          done ;;
        Service.Restart) [[ "$v" =~ ^(always|on-failure|no)$ ]] ;;
        Service.RestartSec|Service.TimeoutStopSec|Service.TimeoutStartSec) [[ "$v" =~ ^[0-9]+(s|min|h)?$ ]] ;;
        Service.KillMode) [[ "$v" =~ ^(mixed|control-group|process)$ ]] ;;
        Service.Nice) [[ "$v" =~ ^[0-9]{1,2}$ ]] ;;
        Service.IOSchedulingClass) [[ "$v" =~ ^(idle|best-effort)$ ]] ;;
        Service.CPUQuota) [[ "$v" =~ ^[0-9]+%$ ]] ;;
        Service.MemoryHigh|Service.MemoryMax|Service.MemorySwapMax) [[ "$v" =~ ^([0-9]+[KMG]?|infinity)$ ]] ;;
        Service.OOMScoreAdjust) [[ "$v" =~ ^[0-9]{1,4}$ ]] ;;
        Service.StandardOutput|Service.StandardError) [[ "$v" =~ ^(journal|null)$ ]] ;;
        Service.SyslogIdentifier) [[ "$v" =~ ^remlab-[a-z-]+$ ]] ;;
        Service.UMask) [[ "$v" =~ ^00[0-7]7$ ]] ;;
        Service.PrivateDevices) [ "$v" = yes ] ;;
        Service.SystemCallArchitectures) [ "$v" = native ] ;;
        Service.RestrictAddressFamilies) [ "$v" = "AF_UNIX AF_INET AF_INET6" ] ;;
        Install.WantedBy) [ "$v" = multi-user.target ] ;;
        *) return 1 ;;
      esac ;;
    remlab-tour-photos.timer)
      case "$k" in
        Unit.Description) [[ "$v" != *[\`\$\\%]* ]] && [ -n "$v" ] ;;
        Timer.OnBootSec|Timer.OnUnitInactiveSec|Timer.OnUnitActiveSec|Timer.AccuracySec|Timer.RandomizedDelaySec) [[ "$v" =~ ^[0-9]+(s|min|h)?$ ]] ;;
        Timer.OnCalendar) [[ "$v" =~ ^[A-Za-z0-9\ :*,./-]+$ ]] ;;
        Timer.Persistent) [[ "$v" =~ ^(yes|no)$ ]] ;;
        Timer.Unit) [ "$v" = remlab-tour-photos.service ] ;;
        Install.WantedBy) [ "$v" = timers.target ] ;;
        *) return 1 ;;
      esac ;;
    *) return 1 ;;
  esac
}

unit_template_check() {   # unit_template_check <юнит> <файл>
  local u="$1" f="$2" line sect="" key val
  local -A cnt=()
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in ""|"#"*) continue ;; esac
    [[ "$line" != *\\ ]] || fail "$u: перенос строки «\\» не допускается шаблоном"
    [[ ! "$line" =~ ^[[:space:]]|[[:space:]]$ ]] || fail "$u: пробел в начале или в конце строки не допускается: «$line»"
    if [[ "$line" =~ ^\[([A-Za-z]+)\]$ ]]; then
      sect="${BASH_REMATCH[1]}"
      case "$sect" in Unit|Service|Install|Timer) ;; *) fail "$u: секция [$sect] не из шаблона" ;; esac
      continue
    fi
    [[ "$line" == *=* ]] || fail "$u: строка не вида ключ=значение: «$line»"
    [ -n "$sect" ] || fail "$u: ключ вне секции: «$line»"
    key="${line%%=*}"; val="${line#*=}"
    unit_value_ok "$u" "$sect.$key" "$val" || fail "$u: ключ [$sect] $key= или его значение «$val» не из разрешительного шаблона (лишний ключ — отказ)"
    cnt["$sect.$key"]=$(( ${cnt["$sect.$key"]:-0} + 1 ))
    if [ "${cnt["$sect.$key"]}" -gt 1 ] && [ "$sect.$key" != Service.Environment ]; then fail "$u: ключ [$sect] $key= повторяется"; fi
  done < "$f"
}

# ---------- граница доверия релиза: сам релиз и ВСЕ его родители — root:root, без записи для группы и прочих ----------
verify_release_trust() {   # verify_release_trust <папка релиза>
  local dir="$1" p stop real
  real="$(readlink -f "$dir")"; [ -n "$real" ] && [ -d "$real" ] || fail "нет папки релиза $dir"
  stop="$(readlink -f "${FIX_ROOT:-/}")"
  [ -z "$(find "$real" ! -type f ! -type d -print -quit)" ] || fail "в релизе есть ссылка или не обычный файл: $(find "$real" ! -type f ! -type d -print -quit)"
  [ -z "$(find "$real" \( ! -user "$OWN_U" -o ! -group "$OWN_G" -o -perm /022 \) -print -quit)" ] \
    || fail "релиз не root:root без записи у группы и прочих (нельзя доверять подписанному, но подменяемому): $(find "$real" \( ! -user "$OWN_U" -o ! -group "$OWN_G" -o -perm /022 \) -print -quit)"
  p="$real"
  while :; do
    [ -z "$(find "$p" -maxdepth 0 \( ! -user "$OWN_U" -o ! -group "$OWN_G" -o -perm /022 \) -print -quit)" ] \
      || fail "родитель релиза $p не root:root или доступен на запись группе/прочим"
    { [ "$p" = "$stop" ] || [ "$p" = / ]; } && break
    p="$(dirname "$p")"
  done
  for p in "$SIGNERS" "$(dirname "$SIGNERS")"; do
    [ ! -L "$p" ] || fail "$p (ключ владельца) — ссылка; нужен обычный файл и обычный каталог"
    [ -z "$(find "$p" -maxdepth 0 \( ! -user "$OWN_U" -o ! -group "$OWN_G" -o -perm /022 \) -print -quit)" ] || fail "$p (ключ владельца) не root:root или доступен на запись группе/прочим"
  done
}

# ---------- проверка релиза (без изменений на диске) ----------
verify_release() {
  local dir="$1" commit
  [ -d "$dir" ] || fail "нет папки релиза $dir"
  [ -f "$SIGNERS" ] || fail "нет $SIGNERS (ключ владельца)"
  verify_release_trust "$dir"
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
  # юниты — строгий разрешительный шаблон (unit_template_check), затем обязательные свойства
  local u f U INTERP ARGS KIND KTYPE ENVF prop
  for u in $UNITS; do
    f="$dir/tree/systemd/$u"
    [ -f "$f" ] || fail "в дереве нет systemd/$u"
    unit_template_check "$u" "$f"
    case "$u" in
      *.service)
        unit_spec "$u"
        grep -qxF "User=$U" "$f" || fail "$u: User= ровно $U"
        for prop in $REQ_PROPS; do grep -qxF "$prop" "$f" || fail "$u: нет обязательного свойства $prop"; done
        grep -qxF "CapabilityBoundingSet=" "$f" || fail "$u: нужно пустое CapabilityBoundingSet="
        grep -qxF "ReadWritePaths=/var/lib/$U" "$f" || fail "$u: нужно ReadWritePaths=/var/lib/$U"
        [ "$(grep -c '^ExecStart=' "$f")" = 1 ] && grep -qxF "ExecStart=$CUR_LINK/$INTERP $ARGS" "$f" || fail "$u: ExecStart= только ровно «$CUR_LINK/$INTERP $ARGS»"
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
  [ -z "$(find "$inst" -type d ! -perm 0755 -print -quit)" ] || fail "в установленной сборке режим каталога не 0755: $(find "$inst" -type d ! -perm 0755 -print -quit)"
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
c_unit_file() {   # установленный юнит = юнит из ПРОВЕРЕННОЙ СБОРКИ (/opt/remlab-worker/<commit>/systemd), root 0644
  [ -f "$UNIT_DIR/$1" ] && cmp -s "$UNIT_DIR/$1" "$OPT/$COMMIT/systemd/$1" && [ "$(stat -c '%U:%G %a' "$UNIT_DIR/$1")" = "$OWN_U:$OWN_G 644" ]
}
userbus_ok() {   # есть ли живая связь с пользовательским systemd директора; нет — это отказ, а не «служб нет»
  systemctl --machine="$DIRECTOR"@.host --user show -p Version --value >/dev/null 2>&1
}
USERBUS_MSG="нет связи с пользовательским systemd директора ($DIRECTOR): состояние его служб неизвестно, это НЕ «служб нет». Запустите менеджер (sudo systemctl start user@\$(id -u $DIRECTOR).service) и запустите установщик снова"
c_old_units_off() {   # КАЖДЫЙ из трёх прежних юнитов: постоянная маска (ровно masked; masked-runtime пропадает при перезагрузке) И не работает; иной ответ или сбой связи — не успех
  local u st act
  userbus_ok || return 1
  for u in remlab-trial-worker.service remlab-tour-photos.service remlab-tour-photos.timer; do
    st="$(systemctl --machine="$DIRECTOR"@.host --user is-enabled "$u" 2>&1 || true)"
    [ "$st" = masked ] || return 1
    act="$(systemctl --machine="$DIRECTOR"@.host --user is-active "$u" 2>&1 || true)"
    case "$act" in inactive|failed) ;; *) return 1 ;; esac
  done
}
c_director_sudo() {   # ответ sudo должен быть распознан: сбой sudo — не «прав нет»
  local out
  out="$(sudo -l -U "$DIRECTOR" 2>&1 || true)"
  printf '%s\n' "$out" | grep -qE "may run the following|is not allowed to run sudo" || return 1
  ! printf '%s\n' "$out" | grep -qE "remlab-|NOPASSWD: *ALL|\(ALL(:ALL)?\) *ALL"
}
c_director_groups() {   # директор вне docker/sudo/adm и вне групп служб — секреты (root:служба 0640) ему не читаются
  local g
  g="$(id -nG "$DIRECTOR")" || return 1
  [ -n "$g" ] || return 1
  ! printf '%s\n' "$g" | grep -qwE "docker|sudo|adm|proc-view|remlab-trial-worker|remlab-photos"
}
hidepid_on() { local o; o="$(findmnt -no OPTIONS /proc 2>/dev/null)" || return 1; printf '%s\n' "$o" | grep -qE "(^|,)hidepid=(2|invisible)(,|$)"; }
c_hidepid() { hidepid_on; }
require_director_not_in_proc_view() {   # шаг 0 владельца: группа proc-view видит чужие процессы — директору в ней нельзя; проверяется ДО установки
  local g
  g="$(id -nG "$DIRECTOR")" || fail "не удалось получить группы директора $DIRECTOR (id -nG) — установка не начата"
  ! printf '%s\n' "$g" | grep -qw proc-view || fail "директор $DIRECTOR состоит в группе proc-view (видит чужие процессы — hidepid обессмыслен). Уберите: gpasswd -d $DIRECTOR proc-view. Установка не начата, ничего не изменено"
}
require_hidepid() {   # установщик /proc и fstab НЕ меняет: только проверяет; нет — отказ ДО любых изменений
  hidepid_on || fail "/proc смонтирован без hidepid=2 (или параметры /proc не прочитались). Нужно сначала шаг владельца hidepid (план Г6, шаг 0: копия fstab, проверка совместимости, откат одной строкой), потом установщик. Установка не начата, ничего не изменено"
}

# службы: фактически загруженные свойства, а не только файл юнита
timer_check() {   # timer_check <служба> <MainPID службы>: таймер включён и ждёт, последний запуск закончился успехом (вместо живого MainPID между запусками)
  local svc="$1" spid="$2" t="${1%.service}.timer" tp sp nr nm last
  tp="$(systemctl show -p LoadState -p ActiveState -p UnitFileState -p Unit -p NextElapseUSecRealtime -p NextElapseUSecMonotonic -p LastTriggerUSec \
        -p FragmentPath -p DropInPaths -p NeedDaemonReload "$t" 2>/dev/null)" || { bad "$t: systemctl show не ответил"; return; }
  tget() { printf '%s\n' "$tp" | sed -n "s/^$1=//p" | head -1; }
  [ "$(tget LoadState)" = loaded ] && ok "$t: загружен" || bad "$t: LoadState=$(tget LoadState)"
  [ "$(tget ActiveState)" = active ] && ok "$t: таймер active" || bad "$t: ActiveState=$(tget ActiveState) (таймер должен быть active)"
  [ "$(tget UnitFileState)" = enabled ] && ok "$t: включён (enabled)" || bad "$t: UnitFileState=$(tget UnitFileState)"
  [ "$(tget Unit)" = "$svc" ] && ok "$t: запускает ровно $svc" || bad "$t: Unit=$(tget Unit) (ожидалось $svc)"
  [ "$(tget FragmentPath)" = "/etc/systemd/system/$t" ] && ok "$t: юнит из /etc/systemd/system" || bad "$t: FragmentPath=$(tget FragmentPath)"
  [ -z "$(tget DropInPaths)" ] && ok "$t: нет drop-in файлов" || bad "$t: есть drop-in: $(tget DropInPaths)"
  [ "$(tget NeedDaemonReload)" = no ] && ok "$t: daemon-reload не требуется" || bad "$t: NeedDaemonReload=$(tget NeedDaemonReload)"
  nr="$(tget NextElapseUSecRealtime)"; nm="$(tget NextElapseUSecMonotonic)"; last="$(tget LastTriggerUSec)"
  case "$nr$nm" in
    ""|n/an/a|n/a0|0n/a|00|0|n/a) [ "${spid:-0}" -gt 0 ] 2>/dev/null && ok "$t: сейчас идёт запуск" || bad "$t: следующий запуск не назначен" ;;
    *) ok "$t: следующий запуск назначен" ;;
  esac
  case "$last" in
    ""|n/a|0) echo "--   $t: ещё ни разу не срабатывал — результат последнего запуска проверить нечем; боевое включение — только после первого успешного запуска (повторить --proverka)" ;;
    *)
      if [ "${spid:-0}" -gt 0 ] 2>/dev/null; then echo "--   $svc: запуск идёт сейчас; итог предыдущего проверяется после его конца"
      else
        sp="$(systemctl show -p Result -p ExecMainStatus "$svc" 2>/dev/null)" || { bad "$svc: systemctl show (последний запуск) не ответил"; return; }
        [ "$(printf '%s\n' "$sp" | sed -n 's/^Result=//p' | head -1)" = success ] && [ "$(printf '%s\n' "$sp" | sed -n 's/^ExecMainStatus=//p' | head -1)" = 0 ] \
          && ok "$svc: последний запуск завершился успешно (Result=success, статус 0)" \
          || bad "$svc: последний запуск не успешен ($(printf '%s' "$sp" | tr '\n' ' '))"
      fi ;;
  esac
}

svc_check() {   # svc_check <юнит> <ustanovka|polnaya>
  local u="$1" mode="$2" U INTERP ARGS KIND KTYPE ENVF props pid st exe want want_path ex prop cmd wantcmd
  unit_spec "$u"
  props="$(systemctl show -p LoadState -p User -p MainPID -p ActiveState -p FragmentPath -p DropInPaths -p NeedDaemonReload -p ExecStart -p SupplementaryGroups \
           -p CapabilityBoundingSet -p ReadWritePaths -p NoNewPrivileges -p ProtectSystem -p ProtectHome -p PrivateTmp -p ProtectKernelTunables \
           -p ProtectKernelModules -p ProtectControlGroups -p RestrictSUIDSGID -p LockPersonality "$u" 2>/dev/null)" || { bad "$u: systemctl show не ответил (нет связи с systemd — это отказ)"; return; }
  get() { printf '%s\n' "$props" | sed -n "s/^$1=//p" | head -1; }
  [ "$(get LoadState)" = loaded ] && ok "$u: загружен" || { bad "$u: LoadState=$(get LoadState) (юнит не загружен)"; return; }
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
  pid="$(get MainPID)"; st="$(get ActiveState)"
  if [ "${pid:-0}" -gt 0 ] 2>/dev/null; then
    # служба работает: ActiveState (у oneshot во время запуска — activating), фактическая командная строка процесса, образ из утверждённой сборки, пользователь
    case "$KIND:$st" in
      daemon:active|timer:active|timer:activating) ok "$u: ActiveState=$st, MainPID=$pid" ;;
      *) bad "$u: MainPID=$pid, но ActiveState=$st" ;;
    esac
    exe="$(readlink "$PROC/$pid/exe" 2>/dev/null || true)"
    want="$(readlink -f "$OPT")/$COMMIT/$INTERP"
    [ "$exe" = "$want" ] && ok "$u: процесс $pid запущен из утверждённой сборки ($COMMIT)" || bad "$u: процесс $pid запущен из «$exe», ожидалось $want"
    cmd="$({ tr '\0' ' ' < "$PROC/$pid/cmdline"; } 2>/dev/null | sed 's/ $//' || true)"      # только для показа
    wantcmd="$want_path $ARGS"
    # сравнение — по байтам с границами аргументов (NUL): один аргумент «-u /путь» не равен двум аргументам «-u» и «/путь»
    cmp -s <(printf '%s\0' $wantcmd) "$PROC/$pid/cmdline" && ok "$u: фактическая командная строка процесса — ровно утверждённая" || bad "$u: командная строка процесса $pid «$cmd» ≠ утверждённой «$wantcmd»"
    [ "$(awk '/^Uid:/{print $2" "$3}' "$PROC/$pid/status" 2>/dev/null)" = "$(id -u "$U") $(id -u "$U")" ] && ok "$u: процесс от пользователя $U" || bad "$u: процесс $pid не от пользователя $U"
  else
    case "$KIND:$mode" in
      daemon:polnaya) bad "$u: служба не работает (MainPID=${pid:-?}, ActiveState=$st) — --proverka проверяет работающую" ;;
      daemon:ustanovka)
        if [ "$st" = failed ] || [ "$st" = active ]; then bad "$u: до запуска ожидалось inactive, получено ActiveState=$st"
        else echo "--   $u: не запущена (ActiveState=$st) — проверка процесса после запуска: sudo /usr/local/sbin/remlab-worker-install --proverka"; fi ;;
      timer:polnaya) [ "$st" = failed ] && bad "$u: ActiveState=failed" || ok "$u: между запусками (ActiveState=$st) — проверяю таймер и последний запуск" ;;
      timer:ustanovka) echo "--   $u: запускается таймером; до включения таймера не проверяется" ;;
    esac
  fi
  if [ "$KIND" = timer ] && [ "$mode" = polnaya ]; then timer_check "$u" "${pid:-0}"; fi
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
  chk "директор не в группах docker/sudo/adm/proc-view и не читает секреты" c_director_groups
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

stop_old_unit() {   # прежний пользовательский юнит директора: отключить и замаскировать; ошибка или непонятный ответ systemd — стоп
  local u="$1" st act
  userbus_ok || fail "$USERBUS_MSG"
  st="$(systemctl --machine="$DIRECTOR"@.host --user is-enabled "$u" 2>&1 || true)"
  case "$st" in
    masked) ;;      # уже замаскирован навсегда; работает ли он ещё — проверяется ниже
    masked-runtime)   # маска «до перезагрузки» не считается: снять временную и поставить постоянную
      systemctl --machine="$DIRECTOR"@.host --user unmask --runtime "$u" || fail "не удалось снять временную маску прежней службы директора $u. Установка остановлена; снимите вручную (systemctl --user -M $DIRECTOR@ unmask --runtime $u) и запустите установщик снова"
      systemctl --machine="$DIRECTOR"@.host --user mask "$u" || fail "не удалось замаскировать прежнюю службу директора $u. Установка остановлена; замаскируйте вручную (systemctl --user -M $DIRECTOR@ mask $u) и запустите установщик снова" ;;
    enabled|enabled-runtime|linked|linked-runtime|alias)
      systemctl --machine="$DIRECTOR"@.host --user disable --now "$u" || fail "не удалось отключить прежнюю службу директора $u. Установка остановлена; отключите её вручную (systemctl --user -M $DIRECTOR@ disable --now $u) и запустите установщик снова — он повторяем"
      systemctl --machine="$DIRECTOR"@.host --user mask "$u" || fail "не удалось замаскировать прежнюю службу директора $u. Установка остановлена; замаскируйте вручную (systemctl --user -M $DIRECTOR@ mask $u) и запустите установщик снова" ;;
    disabled|static|indirect|generated|not-found|"Failed to get unit file state for $u: No such file or directory")
      systemctl --machine="$DIRECTOR"@.host --user mask "$u" || fail "не удалось замаскировать прежнюю службу директора $u. Установка остановлена; замаскируйте вручную (systemctl --user -M $DIRECTOR@ mask $u) и запустите установщик снова" ;;
    *) fail "непонятный ответ пользовательского systemd директора на is-enabled $u: «$st» — это НЕ «служб нет». Разберите вручную и запустите установщик снова" ;;
  esac
  st="$(systemctl --machine="$DIRECTOR"@.host --user is-enabled "$u" 2>&1 || true)"
  case "$st" in masked) ;; *) fail "после mask прежняя служба директора $u не в постоянном состоянии masked («$st») — разберите вручную и запустите установщик снова" ;; esac
  act="$(systemctl --machine="$DIRECTOR"@.host --user is-active "$u" 2>&1 || true)"
  case "$act" in
    inactive|failed|unknown) ;;
    active|activating|reloading|deactivating) fail "прежняя служба директора $u всё ещё работает ($act) — остановите её вручную и запустите установщик снова" ;;
    *) fail "непонятный ответ пользовательского systemd директора на is-active $u: «$act» — это НЕ «не работает». Разберите вручную и запустите установщик снова" ;;
  esac
}

disable_old() {
  local u
  for u in remlab-trial-worker.service remlab-tour-photos.service remlab-tour-photos.timer; do stop_old_unit "$u"; done
  loginctl disable-linger "$DIRECTOR" || fail "не удалось снять linger у $DIRECTOR (loginctl disable-linger $DIRECTOR) — сделайте вручную и запустите установщик снова"
}

install_units() {   # юниты — из проверенной копии В СБОРКЕ (verify_installed уже сверил её с манифестом), НЕ из исходного дерева релиза
  local u
  for u in $UNITS; do install -o "$OWN_U" -g "$OWN_G" -m 0644 "$OPT/$COMMIT/systemd/$u" "$UNIT_DIR/$u"; done
  systemctl daemon-reload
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
  echo "  секреты /etc/remlab-worker/env, /etc/remlab-worker-photos/env (создаются, если нет); отключение пользовательских юнитов $DIRECTOR; снятие linger"
  if hidepid_on; then echo "  hidepid=2 на /proc: есть"; else echo "  ВНИМАНИЕ: hidepid=2 на /proc нет — установка откажет до шага владельца hidepid (план Г6, шаг 0)"; fi
  exit 0
fi

[ "$(id -u)" = 0 ] || fail "нужен root (запускает владелец: sudo /usr/local/sbin/remlab-worker-install)"

note "hidepid (только проверка; /proc и fstab установщик не меняет)"
require_hidepid
require_director_not_in_proc_view
userbus_ok || fail "$USERBUS_MSG"

note "пользователи"
for s in "$SVC_W" "$SVC_P"; do
  id "$s" >/dev/null 2>&1 || useradd --system --user-group --no-create-home --home-dir "/var/lib/$s" --shell /usr/sbin/nologin "$s"
  install -d -o "$s" -g "$s" -m 0750 "/var/lib/$s"
done

note "сборка $OPT/$COMMIT"
install_tree

note "юниты (из проверенной копии в сборке)"
install_units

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

note "прежние службы директора отключаются"
disable_old

note "итоговая проверка (до включения)"
finish_install

systemctl enable remlab-trial-worker.service remlab-tour-photos.timer
note "готово. Запуск — после того, как на сервере выкладки заданы TRIAL_WORKER_TOKENS / TRIAL_PHOTO_TOKENS / TRIAL_WORKER_SINGLE=1 (хеши выше). После запуска: sudo /usr/local/sbin/remlab-worker-install --proverka"
