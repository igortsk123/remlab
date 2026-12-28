#!/usr/bin/env bash
# НУЖНА ЛИ ВЫКЛАДКА (T-20261106-66/2). Каждый зелёный push в main пересоздавал app/draft — и коммит только памяти
# тоже: 60 перезапусков сайта за сутки 05–06.11, в каждом 5–10 с ответов 502. Решение: сравнить ДЕРЕВО выкатанной
# версии (/api/health → version) с целевым коммитом; если различаются только пути из белого списка — выкладку
# пропустить. Сравниваем с тем, что РЕАЛЬНО на проде, а не с прошлым коммитом: отменённый в очереди прогон с кодом
# не потеряется — его изменения попадут в разницу следующего.
# Любое сомнение (версия не читается, кадры на другой версии, коммита нет, diff упал) → выкладка как раньше.
# ПОРЯДОК (T-20261110-01): выкладки встают в очередь по окончанию CI, а не по истории git — 10.11 CI c42d62d0 кончился
# позже, чем у его потомка 41a95452, и Deploy откатил прод на c42d62d0. Цель — строгий предок выкатанной версии →
# пропуск («её код уже на проде»). Проверка идёт ДО здоровья и кадров: известно-старая цель не выкатывается
# автоматически никогда, откат — только ручным workflow_dispatch. Порядок не доказан (история глубже HIST_DEPTH,
# докачка не удалась) или коммиты не связаны (форс-пуш) → цель НЕ считается старой, дальше обычные проверки: здоровье,
# кадры, сравнение деревьев — правка только доков → пропуск, кода → выкладка (в причине хвост «порядок не доказан»).
# Коммит прода не скачался вовсе → выкладка.
# actions/checkout берёт 1 коммит — коммит прода докачиваем с историей HIST_DEPTH (≈1 МБ сверху при 100).
#
#   deploy-need.sh <TARGET_SHA>   — решение для deploy.yml: stdout «deploy=true|false», причина — в stderr;
#                                   в CI дописывает $GITHUB_OUTPUT и $GITHUB_STEP_SUMMARY
#   deploy-need.sh --sborka <SHA> — СБОРКА ОБРАЗА ДЛЯ ТЕСТА (Z172-n5, шаг 8 плана Astra): всегда «deploy=true», состояние прода НЕ читается (ни /api/health, ни сравнение деревьев).
#                                   Стенд берёт самый новый зелёный выпуск и без образа этого SHA стоит («образа нет»): решение «катить ли на ПРОД» (режим <SHA> выше) выпуску на тест не мешает.
#   deploy-need.sh --status       — прод позади main? (сверка вместо «version == HEAD main»: после пропуска
#                                   прод законно стоит на последнем КОДОВОМ коммите)
#   deploy-need.sh --selftest     — сухой прогон на списках путей и временном репозитории (CI)
set -uo pipefail
SITE=${SITE:-https://remont-lab.online}
HIST_DEPTH=${HIST_DEPTH:-100}

# БЕЛЫЙ СПИСОК — только то, что не попадает ни в образ app/draft, ни на сервер (deploy.yml копирует compose,
# db/init, infra/server/*, tools/apply-db-init.sh, caddy/Caddyfile). Корневые *.md отсекает .dockerignore.
# tools/, tests/, e2e/, .github/ сюда НЕ входят: draft копирует tools/scout/*, сервер — tools/apply-db-init.sh.
# Z117 п. Г (директор, 24.12): + «зоны без TS» (список ZONY в tools/ops/ci_changes.py — те же каталоги): их нет ни в образе app (.dockerignore: tools, infra), ни в образе draft (COPY — только
# tools/scout/{rules/*.json,draft_*.py}, tools/ops/ustanovit_gltfpack.py, services/planner-solver), ни в списке файлов, что deploy.yml везёт на сервер. Сторож — tools/ops/tests/test_ci_minuty.py
# (test_zony_ne_vyezzhayut_na_server): строка ниже и ZONY совпадают, пути зон нет в deploy.yml/Dockerfile'ах/draft-Dockerfile. Новая зона — в оба списка и под сторож.
SKIP_RE='^(\.memory_bank/|docs/|\.claude/|\.vscode/|tools/scout/konveyer/|tools/scout/clore/|tools/azure/|tools/direktor/ad2/|tools/floorplan/prompty/|infra/server/hardening/|infra/ci-runner/|infra/azure-guard/|[^/]+\.md$)'

# stdin — список путей; 0 = все из белого списка (пустой список — деревья равны — тоже 0)
docs_only() {
  local f
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    [[ "$f" =~ $SKIP_RE ]] || { FIRST_CODE=$f; return 1; }
  done
  return 0
}

ver_of() { sed -n 's/.*"version": *"\([0-9a-f]\{40\}\)".*/\1/p' | head -1; }

# 0 — $1 строгий предок $2 (на проде код новее цели). 1 — доказано, что нет (история $2 скачана до корня; несвязанные
# коммиты). 2 — не доказано: история $2 обрезана мелким клоном (глубже HIST_DEPTH) или не докачалась.
# Мелкий клон может лишь НЕ найти связь, ложного «предок» он не даёт: обход идёт от $2 по настоящим родителям.
older_than_prod() {
  local sh
  [ "$1" != "$2" ] || return 1
  git merge-base --is-ancestor "$1" "$2" 2>/dev/null && return 0
  [ "$(git rev-parse --is-shallow-repository 2>/dev/null)" = true ] || return 1
  git fetch -q --depth="$HIST_DEPTH" origin "$2" 2>/dev/null || return 2
  git merge-base --is-ancestor "$1" "$2" 2>/dev/null && return 0
  # есть ли в истории $2 обрезанный край (коммит из файла shallow) — тогда «нет» не доказано
  sh=$(git rev-parse --git-path shallow 2>/dev/null)
  [ -s "$sh" ] || return 1
  git rev-list "$2" 2>/dev/null | grep -qxFf "$sh" && return 2
  return 1
}

# $1 — целевой коммит. stdout: «skip <версия прода>» | «old <версия прода>» | «deploy <причина>»
decide() {
  local target=$1 app_h draft_h app drv files have_app=0 order=1 tail=""
  app_h=${HEALTH_JSON-$(curl -s --max-time 10 "$SITE/api/health" || true)}
  draft_h=${DRAFT_JSON-$(curl -s --max-time 10 "$SITE/api/draft/health" || true)}
  app=$(printf '%s' "$app_h" | ver_of); drv=$(printf '%s' "$draft_h" | ver_of)
  [ -n "$app" ] || { echo "deploy версия сайта не читается"; return; }
  if [ "$app" != "$target" ]; then
    { git cat-file -e "$app^{commit}" 2>/dev/null || git fetch -q --depth="$HIST_DEPTH" origin "$app" 2>/dev/null; } && have_app=1
  fi
  # ПОРЯДОК — ДО здоровья, кадров и сравнения деревьев (T-20261110-01/2): известно-старая цель не выкатывается
  # автоматически НИКОГДА, даже на нездоровый прод; откат — только ручным запуском (workflow_dispatch).
  if [ "$have_app" = 1 ] && git cat-file -e "$target^{commit}" 2>/dev/null; then
    older_than_prod "$target" "$app"; order=$?
    [ "$order" = 0 ] && { echo "old $app"; return; }
    [ "$order" = 2 ] && tail="; порядок не доказан (история прода глубже HIST_DEPTH=$HIST_DEPTH) — выкладываем"
  fi
  printf '%s' "$app_h" | grep -q '"ok":true' || { echo "deploy сайт не здоров (ok≠true)$tail"; return; }
  [ "$drv" = "$app" ] || { echo "deploy кадры на другой версии (${drv:0:12}) — выкладка их выровняет$tail"; return; }
  [ "$app" != "$target" ] || { echo "deploy прод уже на целевой версии — повторный запуск, выкладываем как просили"; return; }
  [ "$have_app" = 1 ] || { echo "deploy коммит прода ${app:0:12} не нашёлся"; return; }
  git cat-file -e "$target^{commit}" 2>/dev/null || { echo "deploy целевой коммит не найден"; return; }
  # --no-renames: перенос app/x → docs/x должен показать и удаление из app/, иначе «только docs» и пропуск
  files=$(git diff --no-renames --name-only "$app" "$target" 2>/dev/null) || { echo "deploy сравнение не удалось$tail"; return; }
  FIRST_CODE=""
  if docs_only <<<"$files"; then echo "skip $app"; return; fi
  echo "deploy изменён код: $FIRST_CODE$tail"
}

# Сборка образа для теста: решение НЕ зависит от прода (Z172-n5). Единственное условие — валидный SHA (40 hex): иначе образ собрать не из чего.
# stdout: «true <причина>» | «false <причина>». Прод не читается вовсе — даже если сайт молчит, ответил «старее» или «только документы».
sborka() {
  [[ "$1" =~ ^[0-9a-f]{40}$ ]] || { echo "false SHA «${1:-}» не похож на коммит (40 hex)"; return; }
  echo "true образ для тестового стенда собирается всегда, состояние прода не смотрим"
}

# Z172-n3 (шаг 8 плана Astra): ОБРАЗ ДЛЯ ТЕСТА — отдельно от решения о проде. Раньше job `image` брал «выкладка нужна?» из decide() — сравнение с версией, что СЕЙЧАС на проде:
# коммит с одной правкой доков (или «цель старше прода») образа не получал, а стенд берёт образ по тегу = SHA и отказывал («образа нет»). Состояние прода тесту не указ.
# Теперь образ собирается ВСЕГДА, кроме одного случая: от предыдущей вершины ветки (before пуша) изменились только пути белого списка SKIP_RE — тогда образ предка
# получает новый тег (docker buildx imagetools create, без пересборки; APP_VERSION задаётся средой запуска, образ от этого не зависит — compose.yml стенда и docker-compose.yml прода).
# stdout: «reuse <before>» | «build <причина>». Любое сомнение (нет предка, нулевой SHA, коммит не найден, diff упал) — сборка. Есть ли образ предка в реестре — проверяет
# tools/ops/obraz-predka.sh (нет образа — тоже сборка).
obraz_testa() {
  local before=$1 target=$2 files c
  [[ "$before" =~ ^[0-9a-f]{40}$ ]] && ! [[ "$before" =~ ^0{40}$ ]] || { echo "build предыдущей вершины ветки нет"; return; }
  [ "$before" != "$target" ] || { echo "build предыдущая вершина = цель (повторный запуск)"; return; }
  for c in "$before" "$target"; do
    git cat-file -e "$c^{commit}" 2>/dev/null || git fetch -q --depth=1 origin "$c" 2>/dev/null
    git cat-file -e "$c^{commit}" 2>/dev/null || { echo "build коммит ${c:0:12} не найден"; return; }
  done
  files=$(git diff --no-renames --name-only "$before" "$target" 2>/dev/null) || { echo "build сравнение не удалось"; return; }
  FIRST_CODE=""
  if docs_only <<<"$files"; then echo "reuse $before"; else echo "build изменён код: $FIRST_CODE"; fi
}

selftest() {
  # из pre-push хука приходят GIT_DIR и др.: с ними «git -C временный» пишет в НАСТОЯЩИЙ репо (21.11 — ветка tgt)
  unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_COMMON_DIR GIT_PREFIX
  local fail=0 t s
  ok_() { echo "  ok: $1"; }
  bad() { echo "  FAIL: $1" >&2; fail=1; }
  check_list() { # $1 ожидание 0|1, $2 подпись, stdin список
    if docs_only; then r=0; else r=1; fi
    [ "$r" = "$1" ] && ok_ "$2" || bad "$2 (получили $r, ждали $1)"
  }
  printf '.memory_bank/plans/x.md\ndocs/a.md\n.claude/rules/r.md\nCLAUDE.md\n' | check_list 0 "только память/доки/правила"
  printf '' | check_list 0 "пустой список (деревья равны)"
  printf '.memory_bank/x.md\napp/page.tsx\n' | check_list 1 "память + код"
  printf 'app/README.md\n' | check_list 1 "md не в корне — не пропуск"
  printf 'docs2/a.md\n' | check_list 1 "похожий префикс docs2/"
  printf '.memory_bank_x/a\n' | check_list 1 "похожий префикс .memory_bank_x/"
  printf 'tools/scout/draft_service.py\n' | check_list 1 "tools/ (попадает в образ кадров)"
  printf 'tools/scout/konveyer/x_net.py\ntools/scout/clore/x_net.py\ninfra/server/hardening/x_net.sh\n' | check_list 0 "зоны без TS (п. Г Z117): конвейер, Clore, защита сервера"
  printf 'tools/scout/konveyer/x_net.py\ntools/scout/rules/asset-strategies.json\n' | check_list 1 "зона + правила, что едут в образ кадров"
  printf 'tools/scout/konveyer_x/x_net.py\n' | check_list 1 "похожий префикс зоны"
  printf 'infra/server/deploy-remote.sh\n' | check_list 1 "infra/server/* — едет на сервер"
  printf 'infra/draft/Dockerfile\n' | check_list 1 "infra/draft — сборка образа кадров"
  printf 'caddy/Caddyfile\n' | check_list 1 "Caddyfile (едет на сервер)"
  printf '.github/workflows/deploy.yml\n' | check_list 1 ".github/"

  t=$(mktemp -d); s=$(mktemp -d); trap 'rm -rf "$t" "$s"' RETURN
  # личность — окружением, не `git config` (общий .git/config делят все рабочие копии; T-20261211-gitconfig); selftest — отдельный процесс, утечки наружу нет
  export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
  (
    cd "$t" && git init -q
    mkdir -p app docs .memory_bank && echo a > app/x.ts && echo d > docs/d.md && git add . && git commit -qm c1
    echo m > .memory_bank/m.md && git add . && git commit -qm docs
    git mv app/x.ts docs/x.ts && git commit -qm moved
    echo 2 > app/y.ts && git add . && git commit -qm code
  ) >/dev/null
  local c1 c2 c3 c4 r
  c1=$(git -C "$t" rev-parse HEAD~3); c2=$(git -C "$t" rev-parse HEAD~2); c3=$(git -C "$t" rev-parse HEAD~1); c4=$(git -C "$t" rev-parse HEAD)
  h() { printf '{"ok":true,"version":"%s"}' "$1"; }
  dj() { printf '{"ok": true, "version": "%s"}' "$1"; }
  run() { (cd "$t" && HEALTH_JSON=$1 DRAFT_JSON=$2 decide "$3"); }
  expect() { case "$1" in "$2"*) ok_ "$3 → $1";; *) bad "$3 → «$1», ждали «$2…»";; esac; }
  expect "$(run "$(h "$c1")" "$(dj "$c1")" "$c2")" "skip $c1" "прод c1, цель — коммит памяти"
  expect "$(run "$(h "$c1")" "$(dj "$c1")" "$c3")" "deploy изменён код: app/x.ts" "перенос app→docs (без детекта переименований)"
  expect "$(run "$(h "$c2")" "$(dj "$c2")" "$c4")" "deploy изменён код" "прод отстал на кодовый коммит (отменённый прогон в очереди)"
  expect "$(run "" "$(dj "$c1")" "$c2")" "deploy версия сайта не читается" "сайт не ответил"
  expect "$(run '{"ok":true,"version":"prev"}' "$(dj "$c1")" "$c2")" "deploy версия сайта не читается" "откат на :prev"
  expect "$(run '{"ok":false,"version":"'"$c1"'"}' "$(dj "$c1")" "$c2")" "deploy сайт не здоров" "ok=false"
  expect "$(run "$(h "$c1")" "$(dj "$c2")" "$c2")" "deploy кадры на другой версии" "кадры отстали"
  expect "$(run "$(h "$c2")" "$(dj "$c2")" "$c2")" "deploy прод уже на целевой" "повторный запуск"
  expect "$(run "$(h "$(printf 'a%.0s' {1..40})")" "$(dj "$(printf 'a%.0s' {1..40})")" "$c2")" "deploy коммит прода" "коммита прода нет"

  # ПОРЯДОК (T-20261110-01): CI предка кончился позже CI потомка
  expect "$(run "$(h "$c4")" "$(dj "$c4")" "$c3")" "old $c4" "цель старше прода (ночь 10.11: прод c4, поздний CI c3)"
  expect "$(run "$(h "$c4")" "$(dj "$c4")" "$c1")" "old $c4" "цель старше прода на 3 коммита"
  expect "$(run "$(h "$c3")" "$(dj "$c3")" "$c4")" "deploy изменён код" "цель новее прода"
  expect "$(run "$(h "$c4")" "$(dj "$c4")" "$c4")" "deploy прод уже на целевой" "та же версия"
  expect "$(run "" "" "$c3")" "deploy версия сайта не читается" "цель старше, но версия не читается"
  expect "$(run '{"ok":false,"version":"'"$c4"'"}' "$(dj "$c4")" "$c3")" "old $c4" "цель старше, прод ok=false — всё равно не откатываем"
  expect "$(run "$(h "$c4")" "$(dj "$c3")" "$c3")" "old $c4" "цель старше, кадры на другой версии — не откатываем"
  local c5; c5=$(git -C "$t" commit-tree -m orphan "$c1^{tree}") # форс-пуш: та же правка без общей истории
  expect "$(run "$(h "$c5")" "$(dj "$c5")" "$c4")" "deploy изменён код" "несвязанные коммиты (прод — сирота)"
  expect "$(run "$(h "$c4")" "$(dj "$c4")" "$c5")" "deploy изменён код" "несвязанные коммиты (цель — сирота)"
  # как в CI: actions/checkout — 1 коммит цели, коммит прода докачивается с историей
  git -C "$t" branch -q tgt "$c3"
  git clone -q --depth=1 --branch tgt "file://$t" "$s/a" 2>/dev/null
  git clone -q --depth=1 --branch tgt "file://$t" "$s/b" 2>/dev/null
  git clone -q --depth=1 "file://$t" "$s/c" 2>/dev/null
  runin() { (cd "$1" && HIST_DEPTH=$2 HEALTH_JSON=$(h "$3") DRAFT_JSON=$(dj "$3") decide "$4"); }
  expect "$(runin "$s/a" 100 "$c4" "$c3")" "old $c4" "мелкий клон: цель старше — история докачана"
  expect "$(runin "$s/b" 1 "$c4" "$c3")" "deploy изменён код: app/y.ts; порядок не доказан" \
    "история глубже HIST_DEPTH (1) → выкладка, порядок не доказан"
  r=$(runin "$s/c" 100 "$c2" "$c4")
  [ "$r" = "deploy изменён код: app/x.ts" ] && ok_ "мелкий клон: цель новее (история прода до корня, без «не доказан») → $r" \
    || bad "мелкий клон: цель новее → «$r», ждали ровно «deploy изменён код: app/x.ts»"
  # СБОРКА ДЛЯ ТЕСТА (Z172-n5): ответ один и тот же при любом состоянии прода — старее прода, только документы, сайт молчит, не здоров
  expect "$(run "$(h "$c4")" "$(dj "$c4")" "$c3")" "old $c4" "(для сверки) решение о проде: цель старше"
  expect "$(cd "$t" && HEALTH_JSON=$(h "$c4") DRAFT_JSON=$(dj "$c4") sborka "$c3")" "true " "сборка для теста: цель старше прода — собираем"
  expect "$(cd "$t" && HEALTH_JSON=$(h "$c1") DRAFT_JSON=$(dj "$c1") sborka "$c2")" "true " "сборка для теста: на проде отличаются только документы — собираем"
  expect "$(cd "$t" && HEALTH_JSON='' DRAFT_JSON='' sborka "$c4")" "true " "сборка для теста: сайт молчит — собираем"
  expect "$(cd "$t" && HEALTH_JSON='{"ok":false}' DRAFT_JSON='' sborka "$c4")" "true " "сборка для теста: прод не здоров — собираем"
  expect "$(sborka "")" "false " "сборка для теста: SHA пустой — нечего собирать"
  expect "$(sborka "abc")" "false " "сборка для теста: SHA короткий — нечего собирать"
  # Z172-n3: образ для теста — от предыдущей вершины ветки (c1 → c2 только память; c2 → c3 перенос в docs/ с кодом; c3 → c4 код)
  expect "$(cd "$t" && obraz_testa "$c1" "$c2")" "reuse $c1" "тест: только память — образ предка"
  expect "$(cd "$t" && obraz_testa "$c1" "$c3")" "build изменён код: app/x.ts" "тест: перенос app→docs — сборка"
  expect "$(cd "$t" && obraz_testa "$c3" "$c4")" "build изменён код: app/y.ts" "тест: код — сборка"
  expect "$(cd "$t" && obraz_testa "$c2" "$c2")" "build предыдущая вершина = цель" "тест: повторный запуск — сборка"
  expect "$(cd "$t" && obraz_testa "0000000000000000000000000000000000000000" "$c2")" "build предыдущей вершины" "тест: новая ветка (нулевой SHA) — сборка"
  expect "$(cd "$t" && obraz_testa "" "$c2")" "build предыдущей вершины" "тест: before пуст — сборка"
  expect "$(cd "$t" && obraz_testa "$(printf 'b%.0s' {1..40})" "$c2")" "build коммит" "тест: предка нет в клоне — сборка"
  expect "$(cd "$t" && obraz_testa "$c2" "$c1")" "reuse $c2" "тест: откат памяти назад (разница — только доки) — образ вершины"
  [ "$fail" = 0 ] && { echo "deploy-need selftest ok"; return 0; }
  echo "deploy-need selftest FAIL" >&2; return 1
}

case "${1:-}" in
  --selftest) selftest; exit $? ;;
  --sborka)
    d=$(sborka "${2:-}")
    need=${d%% *}; why=${d#* }
    echo "deploy=$need"; echo "сборка для теста: $need — $why" >&2
    [ -n "${GITHUB_OUTPUT:-}" ] && echo "deploy=$need" >> "$GITHUB_OUTPUT"
    [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "**Сборка для теста: $need** — $why" >> "$GITHUB_STEP_SUMMARY"
    [ "$need" = true ] || exit 2
    exit 0 ;;
  --obraz)   # deploy-need.sh --obraz <BEFORE> <TARGET_SHA> — для job `image`/`image-amd64` ci.yml: stdout «mode=reuse|build», причина — в stderr, $GITHUB_OUTPUT дописывается
    d=$(obraz_testa "${2:-}" "${3:-}")
    mode=${d%% *}
    echo "mode=$mode"; echo "образ для теста: $mode — ${d#* }" >&2
    [ -n "${GITHUB_OUTPUT:-}" ] && echo "mode=$mode" >> "$GITHUB_OUTPUT"
    [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "**Образ для теста: $mode** — ${d#* }" >> "$GITHUB_STEP_SUMMARY"
    exit 0 ;;
  --status)
    git fetch -q origin main 2>/dev/null || true
    main=$(git rev-parse origin/main 2>/dev/null) || { echo "нет origin/main"; exit 2; }
    d=$(decide "$main")
    case "$d" in
      "skip "*) echo "прод не позади main: на ${d#skip }, до main ${main:0:12} — только документы/память"; exit 0 ;;
      "deploy прод уже на целевой"*) echo "прод не позади main: на ${main:0:12}"; exit 0 ;;
      "old "*) echo "прод ВПЕРЕДИ main: на ${d#old }, а main ${main:0:12} — его предок (main откатили?)"; exit 1 ;;
      *) echo "прод ПОЗАДИ main ${main:0:12}: ${d#deploy }"; exit 1 ;;
    esac ;;
  ""|-*) echo "usage: deploy-need.sh <TARGET_SHA> | --sborka <SHA> | --status | --selftest" >&2; exit 2 ;;
  *)
    d=$(decide "$1")
    case "$d" in
      "skip "*) need=false; why="на проде ${d#skip }, до ${1:0:12} изменены только документы/память — app и draft не пересоздаём" ;;
      "old "*) p=${d#old }; need=false; why="цель ${1:0:12} старше прода ${p:0:12} (уже входит в его историю) — CI закончились не по порядку, автоматически на старый коммит не откатываем; откат — только ручным запуском Deploy (workflow_dispatch)" ;;
      *) need=true; why=${d#deploy } ;;
    esac
    echo "deploy=$need"; echo "выкладка: $need — $why" >&2
    [ -n "${GITHUB_OUTPUT:-}" ] && echo "deploy=$need" >> "$GITHUB_OUTPUT"
    [ -n "${GITHUB_STEP_SUMMARY:-}" ] && echo "**Выкладка: $need** — $why" >> "$GITHUB_STEP_SUMMARY"
    [ "$need" = false ] && echo "::notice title=Выкладка пропущена::$why"
    exit 0 ;;
esac
