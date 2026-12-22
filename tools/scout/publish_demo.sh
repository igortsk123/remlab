#!/usr/bin/env bash
# Публикация демо планировщика на прод-статик. Живой путь — /opt/remlab/demo (08.09, план
# demo-permalink: демо уехало из служебной /test в свою папку, адрес — /demo).
#
#   publish_demo.sh                    — опубликовать сборку (перед этим на сервере копия прежней: <папка>.prev-<метка>)
#   publish_demo.sh --list             — какие копии есть
#   publish_demo.sh --rollback [метка] — вернуть копию (без метки — самую свежую обычную; повтор — ещё на шаг назад);
#                                        то, что было до отката, ложится в `<папка>.prev-<метка>-undo` — отмена отката —
#                                        `--rollback <метка>-undo`, он её напечатает
#   publish_demo.sh --ekran            — ТОЛЬКО ЭКРАН: `index.html` из origin/main (сжатый `page_build.mjs`) и файл потока ракурсов;
#                                        наборы, картинки и движок на сайте не меняются, сборка витрины и замок ночи не нужны
#                                        (P-071, владелец TG 5506: мелкая доработка — на сайт сразу). Перед выкладкой новый экран
#                                        открывается браузером (`page-check.mjs`) на наборах, что СЕЙЧАС на сайте; не прошёл — отказ.
#                                        После выкладки туры перевыпускаются, как после полной (ниже, T-92)
#   publish_demo.sh --plitki           — ТОЛЬКО НЕДОСТАЮЩИЕ ПЛИТКИ ТОВАРОВ: файлы `img/*.jpg` локальной сборки, которых нет на сайте,
#                                        добавляются в `<папка>/img/` (ничего не заменяется и не удаляется, копия и откат не нужны).
#                                        Ночь зовёт сразу за `trial_images`, не дожидаясь ворот витрины: плитки скачаны локально,
#                                        а полная выкладка могла не пройти (ворота priced_3d с 16.12) — тур отдаёт их 302 на /demo/img/
#                                        и без этого получал 404 (T-20261218-siteno-404)
# Настройки (окружение): PUB_DIR — папка на сервере, `demo` (по умолчанию) или `test/<имя>` для пробы; PUB_SRC — что
# публиковать (по умолчанию ~/scout-scenes/flat215-demo); PUB_KEEP — сколько копий хранить (1, ❓40 владельца TG 3472); PUB_TMP — где собрать архив
# (по умолчанию ~/.cache/remlab-publish, на диске); PUB_PHOTOS_DONE=1 — фото нейросети этой сборки уже сняты (ставит ночь),
# без неё выкладка главной сперва снимает их (ниже, T-20261107-34). Для самопроверки —
# Перед выкладкой — сверка метки правил сборки с правилами этой копии (ниже, T-121; PUB_PYTHON — какой python3). Для самопроверки —
# PUB_ROOT, PUB_RTMP, PUB_CHOWN, PUB_URL, PUB_PHOTOS_CMD, PUB_OFF_FLAG, PUB_PRECOMPRESS_CMD, PUB_REISSUE_CMD (`tests/test_publish_demo.py`,
# ssh/scp/curl, съёмка, сжатие и перевыпуск туров подменены). PUB_REISSUE=0 — не перевыпускать туры после выкладки, только ночи (ниже, T-92).
#
# ТОП-СПРАЙТЫ ПЕРЕЖИВАЮТ ПУБЛИКАЦИЮ (01.09). `rm -rf flat215-demo` чистил и `topsprites/`,
# а туда виды сверху приезжают ОТДЕЛЬНО, прямым scp из мешевого конвейера
# (`salad/batch_show.py`, шаг «ориент-паблиш»), и в локальной сборке их всегда меньше:
# на замере 01.09 локально лежало 123 спрайта против 271 на проде — публикация стёрла бы 148,
# включая только что отрисованные. Та же болезнь, что у реестров (`salad/publish_merge.py`):
# частичная локальная копия ложится поверх более полной удалённой. Поэтому спрайты уносим в
# сторону, каталог обновляем начисто (чтобы удалённые файлы кода не оставались), и возвращаем
# спрайты объединением — свежая версия побеждает, старые не теряются.
# КАТАЛОГ ОБНОВЛЯЕМ НА МЕСТЕ, НЕ ПОДМЕНЯЕМ (08.09). `rm -rf demo && mv` менял inode каталога, а он
# смонтирован в контейнер Caddy (`./demo:/srv/demo:ro`): контейнер продолжал держать УДАЛЁННЫЙ
# каталог и отдавал 404, пока его не перезапустишь. rsync правит содержимое внутри той же точки
# монтирования. `--delete` убирает файлы, исчезнувшие из сборки, а `topsprites` исключены: виды
# сверху приезжают ОТДЕЛЬНО из мешевого конвейера (`salad/batch_show.py`), и локально их меньше.
#
# КОПИЯ ПРЕЖНЕЙ ВЕРСИИ И ОТКАТ (T-20261105-59). Раньше плохая ночная сборка ложилась поверх живого демо
# `rsync --delete`, и пути назад не было. Теперь перед rsync на сервере — полная копия текущей папки (без topsprites:
# они не наши и их не откатываем) в `<папка>.prev-<метка UTC>` рядом, вне точки монтирования; хранятся PUB_KEEP
# последних, старшие скрипт убирает сам — только папки по точному шаблону `<имя>.prev-ГГГГММДД-ЧЧММСС`.
# Копия полная, не жёсткими ссылками: файл живой папки, переписанный на месте (`cp` поверх, scp), поменял бы и копию.
# ОТКАТ — ПЕРЕНОСОМ (mv), НЕ rsync ПОВЕРХ, НО ВНУТРИ ТОЙ ЖЕ ПАПКИ: сам каталог `demo` подменять нельзя (inode и
# монтирование Caddy, абзац выше). Поэтому переставляем его СОДЕРЖИМОЕ: файл копии встаёт на место живого одним
# rename (атомарно, без мгновения «файла нет»); живой перед этим уходит жёсткой ссылкой в новую копию «до отката»;
# подпапки — двумя rename. Данные не копируются, откат занимает доли секунды и сам обратим.
# Публикация и откат одной папки не идут одновременно — flock на сервере.
#
# НЕ МОЛЧАТЬ И НЕ ЖИТЬ В /tmp (T-20261106-87). 06.11 ночная публикация упала с кодом 2 без единой строки: /tmp DEV —
# tmpfs ~788 МБ, занятый на ~77 % чужими папками; архив сборки (~87 МБ) в /tmp не влез, `tar` вернул 2, а его «No space
# left» ушло в журнал шага — тоже в /tmp. Теперь архив — на диск (PUB_TMP, по умолчанию ~/.cache/remlab-publish), до
# упаковки сверяется место, и любой сбой печатает строку, команду и код (ловушка ERR; `set -E` — и внутри функций).
set -Eeuo pipefail
on_err() { echo "publish_demo.sh: сбой в строке $2 (код $1): $3" >&2; }
trap 'on_err $? $LINENO "$BASH_COMMAND"' ERR
HOST=root@89.167.127.0
PORT=22222
PUB_DIR=${PUB_DIR:-demo}
PUB_SRC=${PUB_SRC:-$HOME/scout-scenes/flat215-demo}
PUB_KEEP=${PUB_KEEP:-1}
PUB_ROOT=${PUB_ROOT:-/opt/remlab}
PUB_RTMP=${PUB_RTMP:-/tmp}
PUB_CHOWN=${PUB_CHOWN-1000:1000}
PUB_TMP=${PUB_TMP:-$HOME/.cache/remlab-publish}
# куда можно: главная витрина или папка проб под /test/ — ничего другого скрипт не трогает (Caddy, приложение, VPN-нода)
[[ "$PUB_DIR" =~ ^(demo|test/[A-Za-z0-9][A-Za-z0-9._-]*)$ ]] && [[ "$PUB_DIR" != *..* ]] \
  || { echo "PUB_DIR=$PUB_DIR: можно только demo или test/<имя>"; exit 2; }
[[ "$PUB_KEEP" =~ ^[1-9][0-9]?$ ]] || { echo "PUB_KEEP=$PUB_KEEP: число 1..99"; exit 2; }
for v in "$PUB_ROOT" "$PUB_RTMP" "$PUB_CHOWN"; do   # идут в командную строку ssh — только простые символы
  [[ "$v" =~ ^[A-Za-z0-9/._:-]*$ ]] || { echo "недопустимые символы в настройке: $v"; exit 2; }
done
if [ -z "${PUB_URL:-}" ]; then
  if [ "$PUB_DIR" = demo ]; then PUB_URL=https://remont-lab.online/demo/; else PUB_URL="https://remont-lab.online/$PUB_DIR/"; fi
fi
# Ключ хоста — ЗАКРЕПЛЁН файлом в репо (Z101 Б3): StrictHostKeyChecking=yes + свой known_hosts; без записи «приму любой» (no / accept-new / keyscan).
# Нет файла или ключ не совпал — выкладка не идёт (молча не доверяем). Другой файл — REMLAB_KNOWN_HOSTS (тест).
KH=${REMLAB_KNOWN_HOSTS:-$(cd "$(dirname "$0")/../.." && pwd)/infra/server/hardening/ssh-keys/known_hosts}
[ -s "$KH" ] || { echo "нет закреплённого ключа хоста: $KH"; exit 2; }
HKO=(-o StrictHostKeyChecking=yes -o "UserKnownHostsFile=$KH" -o GlobalKnownHostsFile=/dev/null)
SSH=(ssh -p "$PORT" "${HKO[@]}" "$HOST")
# >>> ТОЛЬКО ОСНОВНАЯ КОПИЯ (22.12, директор): тест из рабочей копии дошёл до отката и перевыпуска туров на проде (`tools/ops/tour-reissue.sh`
# — там та же защита). Настоящий /demo (PUB_ROOT=/opt/remlab, PUB_DIR=demo) меняют — выкладка, --rollback, --ekran, --plitki — только из
# ~/igor/remlab и не под pytest/CI; --list и пробы под /test/<имя> — откуда угодно; самопроверка подменяет PUB_ROOT. Отказ — код 3 до ssh.
# Сторож и мутация — `tools/ops/tests/test_tury_tolko_glavnaya.py`.
if [ "$PUB_ROOT" = /opt/remlab ] && [ "$PUB_DIR" = demo ] && [ "${1:-}" != --list ]; then
  kopiya=$(cd "$(dirname "$0")/../.." && pwd -P)
  glavnaya=$(cd "$HOME/igor/remlab" 2>/dev/null && pwd -P || true)
  if [ "$kopiya" != "$glavnaya" ]; then
    echo "publish_demo: отказ — /demo на проде меняют только из основной копии $HOME/igor/remlab (эта копия: $kopiya)"; exit 3
  fi
  if [ -n "${PYTEST_CURRENT_TEST:-}" ] || [ "${GITHUB_ACTIONS:-}" = true ]; then
    echo "publish_demo: отказ — под тестом/CI прод не трогаем (самопроверка — PUB_ROOT и подставные ssh/scp/curl)"; exit 3
  fi
fi
# <<< только основная копия

# Серверная часть — одним скриптом через stdin (аргументы позиционные, без подстановки в текст команды).
remote() {  # remote <действие> [метка]
  "${SSH[@]}" "bash -s -- '$1' '${2:-}' '$PUB_ROOT' '$PUB_DIR' '$PUB_KEEP' '$PUB_CHOWN' '$PUB_RTMP'" <<'REMOTE'
set -euo pipefail
ACT=$1 ARG=$2 ROOT=$3 DIR=$4 KEEP=$5 OWN=$6 RTMP=$7
LIVE="$ROOT/$DIR"; PAR=$(dirname "$LIVE"); NAME=$(basename "$LIVE")
STAGE="$PAR/.$NAME-new"; TGZ="$RTMP/remlab-pub-$NAME.tgz"
NAME_RE=$(printf '%s' "$NAME" | sed 's/[.]/\\./g')
mkdir -p "$PAR"
exec 9>"$PAR/.$NAME.publish.lock"
flock -w 600 9 || { echo "папка $DIR занята другой публикацией/откатом дольше 10 мин"; exit 1; }
stamp() { date -u +%Y%m%d-%H%M%S; }
# копии: `<имя>.prev-<метка>` — перед публикацией; `<имя>.prev-<метка>-undo` — «до отката» (откат без метки их не берёт,
# поэтому второй --rollback подряд уходит ещё на шаг назад, а не возвращает плохую версию)
KIND_RE='^[0-9]{8}-[0-9]{6}$'; UNDO_RE='^[0-9]{8}-[0-9]{6}-undo$'
prevs() {  # prevs reg|undo|all — копии этой папки, старые → новые (только точный шаблон)
  local d b t
  for d in "$PAR/$NAME".prev-*; do
    b=$(basename "$d"); t=${b#"$NAME".prev-}
    [ -d "$d" ] && [[ "$b" =~ ^${NAME_RE}\.prev- ]] || continue
    case "$1" in
      reg) [[ "$t" =~ $KIND_RE ]] || continue ;;
      undo) [[ "$t" =~ $UNDO_RE ]] || continue ;;
      *) [[ "$t" =~ $KIND_RE || "$t" =~ $UNDO_RE ]] || continue ;;
    esac
    echo "$d"
  done | sort   # (`continue` последним — код 0: под pipefail ложная проверка в конце цикла валила бы скрипт)
}
prune() {  # хранить KEEP обычных и KEEP «до отката»; старшие — убрать (только по точному шаблону из prevs)
  local k n
  for k in reg undo; do
    n=$(prevs "$k" | wc -l)
    [ "$n" -gt "$KEEP" ] || continue
    # `sed -n 1,Np` дочитывает вход до конца: `head -n` закрывал бы канал раньше, prevs получил бы SIGPIPE (141) и под
    # pipefail упал бы весь серверный скрипт после публикации (T-20261112-50, тот же сбой, что у publish_rt.sh)
    prevs "$k" | sed -n "1,$((n - KEEP))p" | while read -r d; do rm -rf -- "$d"; echo "убрана старая копия: $(basename "$d")"; done
  done
}
newprev() {  # newprev [суффикс] — свободное имя копии «сейчас» (две операции в одну секунду — ждём следующую)
  local t; t=$(stamp)
  while [ -e "$PAR/$NAME.prev-$t${1:-}" ] || [ -e "$PAR/$NAME.prev-$t${1:-}.part" ]; do sleep 1; t=$(stamp); done
  echo "$PAR/$NAME.prev-$t${1:-}"
}
own() { [ -z "$OWN" ] || chown -R "$OWN" "$1"; }
case "$ACT" in
  publish)
    rm -rf -- "$STAGE" && mkdir -p "$STAGE" "$LIVE"
    tar xzf "$TGZ" -C "$STAGE" --strip-components=1
    [ -f "$STAGE/index.html" ] || { echo "в архиве нет index.html — не публикуем"; rm -rf -- "$STAGE" "$TGZ"; exit 1; }
    if [ -f "$LIVE/index.html" ]; then
      P=$(newprev)
      rsync -a --exclude topsprites/ "$LIVE/" "$P.part/"
      mv -T "$P.part" "$P"
      echo "копия прежней версии: $(basename "$P")"
    else
      echo "прежней версии нет (первая публикация) — копию не делаем"
    fi
    # --checksum: сверка по содержимому, не «размер+время» — файл того же размера, записанный в ту же секунду, иначе
    # остался бы старым (поймано сухим прогоном T-59 на /test/: lib/scene.js не обновился); витрина без topsprites ~70 МБ
    rsync -a --checksum --delete --exclude topsprites/ "$STAGE/" "$LIVE/"
    rm -rf -- "$STAGE" "$TGZ"
    own "$LIVE"
    prune
    ;;
  rollback)
    if [ -n "$ARG" ]; then
      [[ "$ARG" =~ $KIND_RE || "$ARG" =~ $UNDO_RE ]] || { echo "метка $ARG: нужен вид ГГГГММДД-ЧЧММСС[-undo]"; exit 2; }
      SRC="$PAR/$NAME.prev-$ARG"
    else
      SRC=$(prevs reg | tail -n 1)
    fi
    [ -n "$SRC" ] && [ -d "$SRC" ] || { echo "копии ${ARG:-любой} нет — откатывать не на что"; prevs all | sed 's|.*/|  есть: |'; exit 1; }
    [ -f "$SRC/index.html" ] || { echo "в копии $(basename "$SRC") нет index.html — не откатываем"; exit 1; }
    [ -d "$LIVE" ] || mkdir -p "$LIVE"
    U=$(newprev -undo); mkdir "$U.part"
    isdir() { [ -d "$1" ] && [ ! -L "$1" ]; }
    shopt -s dotglob nullglob
    declare -A INSRC=()
    for e in "$SRC"/*; do INSRC[$(basename "$e")]=1; done
    # 1) живые файлы → копия «до отката» жёсткой ссылкой: на месте они остаются до своей подмены (подпапки — в шаге 2)
    for e in "$LIVE"/*; do
      b=$(basename "$e"); [ "$b" = topsprites ] && continue
      isdir "$e" || ln -- "$e" "$U.part/$b"
    done
    # 2) содержимое копии → на место: файл — одним rename поверх живого; живую подпапку — сперва в копию «до»
    for e in "$SRC"/*; do
      b=$(basename "$e"); [ "$b" = topsprites ] && continue
      if isdir "$LIVE/$b"; then mv -T -- "$LIVE/$b" "$U.part/$b"
      elif isdir "$e" && [ -e "$LIVE/$b" -o -L "$LIVE/$b" ]; then rm -f -- "$LIVE/$b"   # файл на месте папки: он уже в «до»
      fi
      mv -T -- "$e" "$LIVE/$b"
    done
    # 3) чего в копии не было — из живой папки уходит (подпапка — переносом в «до», файл там уже есть ссылкой)
    for e in "$LIVE"/*; do
      b=$(basename "$e"); [ "$b" = topsprites ] && continue
      [ -n "${INSRC[$b]:-}" ] && continue
      if isdir "$e"; then mv -T -- "$e" "$U.part/$b"; else rm -f -- "$e"; fi
    done
    shopt -u dotglob nullglob
    rmdir -- "$SRC" 2>/dev/null || echo "WARN: в копии $(basename "$SRC") осталось лишнее — папка не убрана"
    mv -T "$U.part" "$U"
    own "$LIVE"
    echo "откат на $(basename "$SRC") сделан; копия того, что было до отката: $(basename "$U")"
    echo "отменить откат: publish_demo.sh --rollback ${U##*.prev-}"
    prune
    ;;
  plitki-ls)   # какие плитки уже на сайте (имена файлов); нет витрины — пусто, решает вызывающий
    [ -f "$LIVE/index.html" ] || { echo "на сайте нет index.html — плитки класть некуда" >&2; exit 1; }
    ls -1 "$LIVE/img" 2>/dev/null || true
    ;;
  plitki)      # добавить новые плитки из архива; существующие не трогать (--ignore-existing), лишнее не удалять
    TGZ="$RTMP/remlab-plitki-$NAME.tgz"; STAGE="$PAR/.$NAME-plitki"
    [ -f "$LIVE/index.html" ] || { echo "на сайте нет index.html — плитки класть некуда"; rm -f -- "$TGZ"; exit 1; }
    rm -rf -- "$STAGE" && mkdir -p "$STAGE" "$LIVE/img"
    tar xzf "$TGZ" -C "$STAGE"
    own "$STAGE"
    rsync -a --ignore-existing "$STAGE/" "$LIVE/img/"
    echo "плиток на сайте теперь: $(ls -1 "$LIVE/img" | wc -l)"
    rm -rf -- "$STAGE" "$TGZ"
    ;;
  ekran-get)   # что СЕЙЧАС на сайте: страница, наборы и манифест — на них проверяется новый экран
    [ -f "$LIVE/index.html" ] && [ -f "$LIVE/demo-data.json" ] && [ -d "$LIVE/lib" ] || { echo "на сайте нет index.html, demo-data.json или lib/" >&2; exit 1; }
    tar czf - -C "$LIVE" index.html demo-data.json lib
    ;;
  ekran)       # ARG — sha256 страницы, которую брали для проверки; в архиве только файлы экрана
    TGZ="$RTMP/remlab-ekran-$NAME.tgz"; STAGE="$PAR/.$NAME-ekran"
    have=$(sha256sum "$LIVE/index.html"); have=${have%% *}
    [ "$have" = "$ARG" ] || { echo "на сайте уже другая страница (пока проверяли, прошла другая публикация) — повтори"; rm -f -- "$TGZ"; exit 1; }
    rm -rf -- "$STAGE" && mkdir -p "$STAGE"
    tar xzf "$TGZ" -C "$STAGE"
    [ -f "$STAGE/index.html" ] || { echo "в архиве нет index.html — не публикуем"; rm -rf -- "$STAGE" "$TGZ"; exit 1; }
    own "$STAGE"
    P=$(newprev)
    rsync -a --exclude topsprites/ "$LIVE/" "$P.part/"
    mv -T "$P.part" "$P"
    echo "копия прежней версии: $(basename "$P")"
    # сперва то, на что ссылается страница (поток ракурсов), потом сама страница, потом манифест; каждый файл — одним
    # rename. Сжатой копии в архиве нет — старую убираем: Caddy отдал бы по ней прежний текст
    for f in "$STAGE"/lib/camfit.*; do if [ -f "$f" ]; then mv -f -- "$f" "$LIVE/lib/$(basename "$f")"; fi; done
    for f in index.html lib/scene.json; do
      [ -f "$STAGE/$f" ] || continue
      for x in br gz; do
        if [ -f "$STAGE/$f.$x" ]; then mv -f -- "$STAGE/$f.$x" "$LIVE/$f.$x"; else rm -f -- "$LIVE/$f.$x"; fi
      done
      mv -f -- "$STAGE/$f" "$LIVE/$f"
    done
    rm -rf -- "$STAGE" "$TGZ"
    prune
    ;;
  list)
    prevs all | while read -r d; do echo "$(basename "$d")  $(du -sh "$d" | cut -f1)"; done
    ;;
  *) echo "неизвестное действие $ACT"; exit 2 ;;
esac
REMOTE
}

check_http() {
  local code
  code=$(curl -s -o /dev/null -m 25 -w '%{http_code}' "${PUB_URL}?v=$(date +%s)") || true
  [ "$code" = 200 ] || { echo "страница не подтвердилась: HTTP $code ($PUB_URL)"; return 1; }
}

HERE=$(cd "$(dirname "$0")" && pwd)
# АВТОПЕРЕВЫПУСК ТУРОВ (T-20261112-92, план tour-auto-reissue-01; владелец 12.11 TG 873: «поправил тумбу — это должно везде
# автоматически работать»). После выкладки главной витрины и после отката — все живые туры агентов пересобираются «как есть» на
# то, что теперь на /demo (`tools/ops/tour-reissue.sh`: замок и «ещё проход», очередь тяжёлых прогонов, проверка «демо = туры»,
# тревога при отказе). `--bg` — фоном своим юнитом (без systemd — setsid): выкладка не ждёт сборки туров и переживает закрытие
# сессии; итог — строкой в ~/remlab-logs/trial/reissue.log. Сбой запуска выкладку не валит — строка WARN. Проба под /test/ — не
# зовёт. PUB_REISSUE_CMD — подмена для самопроверки.
# PUB_REISSUE=0 — ТОЛЬКО НОЧИ (T-20261112-92/11): ночь зовёт перевыпуск своим шагом сразу за публикацией (`refresh_daily.sh`,
# `tour_reissue`) и ставит REFRESH_DAILY_RUN = pid своего прогона (экспорт в начале прогона, не в строке публикации — копия
# строки в ручной скрипт его не унесёт). Без живого прогона ночи PUB_REISSUE=0 не выключает перевыпуск: туры перевыпускаются,
# в вывод — WARN. Причина: 13.11 ручные скрипты выкладки, списанные с ночной строки, оставили все 18 туров на старой витрине.
# Придержать туры — только файлом задержки `~/scout-scenes/tour-reissue-hold.txt` (`tools/ops/tour-reissue.sh`), его видят все.
reissue_tours() {
  [ "$PUB_DIR" = demo ] || return 0
  if [ "$PUB_ROOT" != /opt/remlab ] && [ -z "${PUB_REISSUE_CMD:-}" ]; then   # сервер подменён (самопроверка) — настоящий проход не зовём (22.12)
    echo "WARN:publish_demo: сервер подменён (PUB_ROOT=$PUB_ROOT) — настоящий перевыпуск туров не зовём"; return 0
  fi
  if [ "${PUB_REISSUE:-1}" = 0 ]; then
    local rd=${REFRESH_DAILY_RUN:-}
    [[ "$rd" =~ ^[0-9]+$ ]] && [ -d "/proc/$rd" ] && return 0
    echo "WARN:publish_demo: PUB_REISSUE=0 принимается только от ночного прогона (refresh_daily) — перевыпуск туров всё равно" \
      "запущен; придержать туры — файлом ~/scout-scenes/tour-reissue-hold.txt"
  fi
  local cmd=(bash "$HERE/../ops/tour-reissue.sh" --bg)
  [ -n "${PUB_REISSUE_CMD:-}" ] && cmd=("$PUB_REISSUE_CMD")
  "${cmd[@]}" --why "$1" || echo "WARN:publish_demo: перевыпуск туров — код $?"
}

# ЗАРАНЕЕ СЖАТЫЕ КОПИИ (T-20261110-43/2): рядом с текстами сборки — `.br` (brotli 11) и `.gz` (gzip 9), Caddy отдаёт их по
# `precompressed` (разметка /demo 411 → 290 КБ, данные 161 → 99 КБ против сжатия на лету). Копии пересоздаются, когда исходник
# переписан, сироты убираются (`precompress.mjs`). PUB_PRECOMPRESS_CMD — подмена для самопроверки.
# node: в кроне PATH короткий (/usr/bin:/bin), а node на DEV — /usr/local/bin; нет нигде — ветка WARN (как раньше)
NODE_BIN=$(command -v node 2>/dev/null || true)
if [ -z "$NODE_BIN" ] && [ -x /usr/local/bin/node ]; then NODE_BIN=/usr/local/bin/node; fi
PRECOMPRESS=("${NODE_BIN:-node}" "$HERE/precompress.mjs")
if [ -n "${PUB_PRECOMPRESS_CMD:-}" ]; then PRECOMPRESS=("$PUB_PRECOMPRESS_CMD"); fi

# ТОЛЬКО ЭКРАН (`--ekran`, шапка). Отказы — `exit 1` изнутри (вызов без `||`, чтобы `set -e` действовал и внутри функции).
page_build() {  # page_build <исходник> <папка сборки>
  if [ -n "${PUB_PAGE_BUILD_CMD:-}" ]; then "$PUB_PAGE_BUILD_CMD" "$1" "$2"
  else bash -c '. "$0/../ops/node-env.sh" && exec node "$0/page_build.mjs" "$1" "$2"' "$HERE" "$1" "$2"; fi
}
page_check() {  # page_check <папка сборки> — без `--src`: не прошла → код 1, а не подмена несжатым исходником
  if [ -n "${PUB_PAGE_CHECK_CMD:-}" ]; then "$PUB_PAGE_CHECK_CMD" --stage "$1"
  else bash -c '. "$0/../ops/node-env.sh" && exec node "$0/../ops/demo-walk/page-check.mjs" --stage "$1"' "$HERE" "$1"; fi
}
ekran_publish() {
  local src=${PUB_EKRAN_SRC:-} old new f
  [ -d "$PUB_SRC" ] || { echo "нет локальной сборки $PUB_SRC (картинки для проверки в браузере)"; exit 1; }
  EKRAN_W=$(mktemp -d "$(dirname "$PUB_SRC")/.ekran.XXXXXX")
  trap 'rm -rf -- "$EKRAN_W"' EXIT
  local stage=$EKRAN_W/stage live=$EKRAN_W/live
  if [ -z "$src" ]; then
    # экран берётся прямо из origin/main, а не из рабочей копии: влитое — на сайт, а копию (во время ночи её не трогают) менять не надо
    src=$EKRAN_W/index.html
    git -C "$HERE" fetch -q origin main && git -C "$HERE" show origin/main:./flat215-demo/index.html > "$src" \
      || { echo "ОТКАЗ: экран из origin/main не прочитан"; exit 1; }
  fi
  [ -s "$src" ] || { echo "нет экрана $src"; exit 1; }
  cp -al "$PUB_SRC" "$stage"              # картинки — жёсткими ссылками, без копии сотен мегабайт
  mkdir "$live"
  remote ekran-get > "$EKRAN_W/live.tgz"
  tar xzf "$EKRAN_W/live.tgz" -C "$live"
  tar xzf "$EKRAN_W/live.tgz" -C "$stage" # наборы и манифест — те, что на сайте; tar заменяет файл новым, локальную сборку не переписывает
  old=$(sha256sum "$stage/index.html"); old=${old%% *}
  page_build "$src" "$stage"
  new=$(sha256sum "$stage/index.html"); new=${new%% *}
  [ "$new" != "$old" ] || { echo "экран на сайте уже этот — выкладывать нечего"; exit 0; }
  python3 -c 'import json,sys
a, b = (json.load(open(p, encoding="utf-8")) for p in sys.argv[1:])
a.pop("camfit", None); b.pop("camfit", None)
sys.exit(0 if a == b else 1)' "$live/lib/scene.json" "$stage/lib/scene.json" \
    || { echo "ОТКАЗ: сборка экрана поменяла не только поток ракурсов в lib/scene.json — нужна полная выкладка"; exit 1; }
  echo "проверка нового экрана на наборах, что сейчас на сайте (браузер)"
  page_check "$stage" || { echo "ОТКАЗ: новый экран с наборами сайта не прошёл проверку — сайт не тронут, нужна полная выкладка"; exit 1; }
  if ! "${PRECOMPRESS[@]}" "$stage"; then
    echo "WARN:publish_demo: заранее сжать не вышло — Caddy сожмёт на лету"
    rm -f -- "$stage"/index.html.br "$stage"/index.html.gz "$stage"/lib/scene.json.br "$stage"/lib/scene.json.gz "$stage"/lib/camfit.*.br "$stage"/lib/camfit.*.gz
  fi
  local files=(index.html)
  for f in index.html.br index.html.gz; do [ ! -f "$stage/$f" ] || files+=("$f"); done
  for f in "$stage"/lib/scene.json* "$stage"/lib/camfit.*; do
    [ -f "$f" ] || continue
    cmp -s "$f" "$live/lib/$(basename "$f")" || files+=("lib/$(basename "$f")")
  done
  echo "выкладываю только: ${files[*]}"
  tar czf "$EKRAN_W/ekran.tgz" -C "$stage" "${files[@]}"
  scp -P "$PORT" "${HKO[@]}" "$EKRAN_W/ekran.tgz" "$HOST:$PUB_RTMP/remlab-ekran-$(basename "$PUB_DIR").tgz"
  remote ekran "$old"
  check_http || { echo "публикация не подтвердилась. Вернуть прежнюю версию: PUB_DIR=$PUB_DIR $0 --rollback"; exit 1; }
  echo "экран опубликован: $PUB_URL (наборы и картинки не менялись)"
  # та же страница — в локальную сборку: собранная, но ещё не выложенная полная выкладка не вернёт прежний экран
  if [ "$PUB_DIR" = demo ]; then page_build "$src" "$PUB_SRC" || echo "WARN:publish_demo: локальная сборка $PUB_SRC осталась с прежним экраном"; fi
  local main=${PUB_MAIN_SCREEN:-$HOME/igor/remlab/tools/scout/flat215-demo/index.html}
  if [ "$PUB_DIR" = demo ] && [ -f "$main" ] && ! cmp -s "$src" "$main"; then
    echo "WARN:publish_demo: в основной копии экран другой — подтяни её до ночной сборки, иначе она вернёт прежний экран"
  fi
  reissue_tours "только экран"
}

# ТОЛЬКО НЕДОСТАЮЩИЕ ПЛИТКИ (`--plitki`, шапка): сравнить имена `img/*.jpg` локальной сборки с сайтом и довезти разницу.
plitki_publish() {
  local w n first code
  [ -d "$PUB_SRC/img" ] || { echo "нет локальной папки плиток $PUB_SRC/img"; exit 1; }
  mkdir -p "$PUB_TMP"
  PLITKI_W=$(mktemp -d "$PUB_TMP/plitki.XXXXXX"); w=$PLITKI_W
  trap 'rm -rf -- "$PLITKI_W"' EXIT
  remote plitki-ls | LC_ALL=C sort > "$w/live.txt"
  find "$PUB_SRC/img" -maxdepth 1 -type f -size +0 -name '*.jpg' -printf '%f\n' | grep -E '^[0-9A-Za-z._-]+\.jpg$' | LC_ALL=C sort > "$w/local.txt" || true
  LC_ALL=C comm -23 "$w/local.txt" "$w/live.txt" > "$w/new.txt"
  n=$(wc -l < "$w/new.txt")
  echo "плитки: локально $(wc -l < "$w/local.txt"), на сайте $(wc -l < "$w/live.txt"), довезти $n"
  [ "$n" -gt 0 ] || { echo "плиток для доставки нет"; exit 0; }
  tar czf "$w/plitki.tgz" -C "$PUB_SRC/img" -T "$w/new.txt"
  scp -P "$PORT" "${HKO[@]}" "$w/plitki.tgz" "$HOST:$PUB_RTMP/remlab-plitki-$(basename "$PUB_DIR").tgz"
  remote plitki
  first=$(head -n 1 "$w/new.txt")
  code=$(curl -s -o /dev/null -m 25 -w '%{http_code}' "${PUB_URL}img/$first?v=$(date +%s)") || true
  [ "$code" = 200 ] || { echo "плитка $first после доставки не отвечает: HTTP $code"; exit 1; }
  echo "плиток довезено: $n (витрина и туры не менялись)"
}

case "${1:-}" in
  --list) remote list; exit 0 ;;
  --plitki) plitki_publish; exit 0 ;;
  --rollback)
    [[ -z "${2:-}" || "$2" =~ ^[0-9]{8}-[0-9]{6}(-undo)?$ ]] || { echo "метка $2: нужен вид ГГГГММДД-ЧЧММСС[-undo]"; exit 2; }
    remote rollback "${2:-}"
    check_http || { echo "после отката страница не отвечает — смотри сервер"; exit 1; }
    echo "демо после отката: $PUB_URL"; reissue_tours откат; exit 0 ;;
  --ekran) ekran_publish; exit 0 ;;
  "") ;;
  *) echo "неизвестный ключ $1 (есть: --list, --rollback [метка], --ekran, --plitki)"; exit 2 ;;
esac

[ -f "$PUB_SRC/index.html" ] || { echo "нет $PUB_SRC/index.html — сборка не выполнялась"; exit 1; }
# СБОРКА = ПРАВИЛА ЭТОЙ КОПИИ (T-20261112-121, план conveyor-guards-01 шаг 5; владелец TG 1366/1370: «всё по конвейеру»). Метка
# `build` в demo-data.json (`build_stamp.py`: правила, которые читает сборка витрины, — список `DEMO_INPUTS`, в т.ч. шаблоны комнат; чужое
# новое правило в rules/** метку не двигает, T-121/2) должна совпасть с правилами
# копии, из которой публикуют: иначе на витрину уехала бы сборка по старым правилам или чужая/правленная руками. Нет метки или
# не та — отказ ДО платной съёмки и упаковки, витрина не тронута; лечится пересборкой `flat215_demo.py`. Обхода нет.
"${PUB_PYTHON:-python3}" "$HERE/build_stamp.py" --check-data "$PUB_SRC/demo-data.json" || exit 1
# БЕЗ РАКУРСОВ НЕ ВЫКЛАДЫВАЕМ (T-20261113-17/2, П1.59): шаг ракурсов сборки не уложился в срок — у вариантов нет `v.cams`, и телефон
# считал бы пару сам, зависая на десятки секунд при старте и в каждом окне комнаты (`cams_gate.py`). Отказ — код 1 до съёмки и
# упаковки, на проде прежняя витрина, строка `DIGEST:!` — в ночную сводку. Лечится пересборкой `flat215_demo.py`. Обхода нет.
"${PUB_PYTHON:-python3}" "$HERE/cams_gate.py" --check "$PUB_SRC/demo-data.json" || exit 1
# В ЦЕНЕ — ЗНАЧИТ В 3D (T-20261113-23, П1.62): строка списка с ценой без места в сцене (кодом сцены страницы, `priced_vs_3d.py
# --guard`) — отказ код 1 до съёмки, на проде прежняя витрина, `DIGEST:!`; во всех комнатах, спальни тоже (после T-22); сам сторож
# не сработал (нет node) — WARN, выкладку не держит
"${PUB_PYTHON:-python3}" "$HERE/priced_vs_3d.py" --guard "$PUB_SRC/demo-data.json" || exit 1
# НА /demo — ТОЛЬКО ДОПУЩЕННОЕ ГЛАЗОМ (otvet-59 §6): предмет вне data/demo/dopushcheny.json, брак или нет списка — отказ
if [ "$PUB_DIR" = demo ]; then "${PUB_PYTHON:-python3}" "$HERE/demo_dopusk.py" --check "$PUB_SRC/demo-data.json" || exit 1; fi
# ФОТО НЕЙРОСЕТИ ДО ВЫКЛАДКИ — И У РУЧНОЙ ТОЖЕ (план photo-before-publish-01, T-20261107-34; владелец 07.11 TG 341: «нельзя без
# визуалки ничего показывать в 3D»). Ночь снимает фото новой сборки сама и зовёт публикацию с `PUB_PHOTOS_DONE=1`; ручная выкладка
# главной без этой отметки сперва снимает те же фото тем же шагом (`tools/ops/demo-real.sh` с `DEMO_LOCAL=<сборка>`: потолок,
# очередь тяжёлых прогонов, повтор «сервер обновлялся» — как ночью), обхода днём нет. Публикацию фото НЕ держат (TG 378): не
# досняли — WARN, страница покажет прежнее фото варианта. Платные шаги выключены (`openai.off` рядом) — без съёмки, с WARN.
# Проба под /test/ — без съёмки (её фото главной не нужны). Для самопроверки — PUB_PHOTOS_CMD (вместо demo-real.sh), PUB_OFF_FLAG.
if [ "$PUB_DIR" = demo ] && [ "${PUB_PHOTOS_DONE:-0}" != 1 ]; then
  if [ -f "${PUB_OFF_FLAG:-$HERE/openai.off}" ]; then
    echo "WARN:publish_demo: платные шаги выключены (openai.off) — фото нейросети новой сборки не сняты, варианты покажут прежнее фото"
  else
    echo "фото нейросети новой сборки — до выкладки (demo-real.sh, DEMO_LOCAL=$PUB_SRC; может ждать очередь тяжёлых прогонов)"
    photos_rc=0
    DEMO_LOCAL="$PUB_SRC" bash "${PUB_PHOTOS_CMD:-$HERE/../ops/demo-real.sh}" || photos_rc=$?
    [ "$photos_rc" = 0 ] || echo "WARN:publish_demo: досъёмка фото — код $photos_rc; публикую, не досняли — варианты покажут прежнее фото"
  fi
fi
# Сжатие (выше): не вышло целиком (нет node и т.п.) — убираем ВСЕ наши копии: устаревшая сжатая копия хуже сжатия на лету
# (Caddy отдал бы старый текст).
if ! "${PRECOMPRESS[@]}" "$PUB_SRC"; then
  echo "WARN:publish_demo: заранее сжать не вышло — сжатые копии убраны, Caddy сожмёт на лету"
  find "$PUB_SRC" \( -path "$PUB_SRC/topsprites" -o -path "$PUB_SRC/img" \) -prune -o -type f \
    \( -name '*.html.br' -o -name '*.html.gz' -o -name '*.json.br' -o -name '*.json.gz' -o -name '*.js.br' -o -name '*.js.gz' \
       -o -name '*.mjs.br' -o -name '*.mjs.gz' -o -name '*.css.br' -o -name '*.css.gz' -o -name '*.svg.br' -o -name '*.svg.gz' \) \
    -exec rm -f -- {} +
fi
mkdir -p "$PUB_TMP"
# место под архив: сборка в основном картинки — сжатие почти не уменьшает, берём её размер + 20 МБ запаса
need=$(( $(du -sm "$PUB_SRC" | cut -f1) + 20 ))
free=$(df -Pm "$PUB_TMP" | awk 'NR==2{print $4}')
[ "${free:-0}" -ge "$need" ] || { echo "мало места под архив в $PUB_TMP: свободно ${free:-?} МБ, нужно ~$need МБ — не публикуем"; exit 1; }
TGZ=$(mktemp "$PUB_TMP/flat215-demo.XXXX.tgz")
trap 'rm -f "$TGZ"' EXIT
tar czf "$TGZ" -C "$(dirname "$PUB_SRC")" "$(basename "$PUB_SRC")"
scp -P "$PORT" "${HKO[@]}" "$TGZ" "$HOST:$PUB_RTMP/remlab-pub-$(basename "$PUB_DIR").tgz"
remote publish
check_http || { echo "публикация не подтвердилась. Вернуть прежнюю версию: PUB_DIR=$PUB_DIR $0 --rollback"; exit 1; }
echo "демо опубликовано: $PUB_URL"
reissue_tours выкладка
