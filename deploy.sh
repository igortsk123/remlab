#!/usr/bin/env bash
# remlab deploy: локальная сборка образа -> перенос на exit-fi -> compose up -> smoke -> откат при провале.
# Использование: REMLAB_VOROTA_RESHENIE=<решение.json> ./deploy.sh --vladelec-razreshil [tag]   (tag по умолчанию — короткая метка времени, передаётся аргументом)
#
# Z172-n1 (28.12, слово владельца TG 7549–7560: «на основной сайт — только когда я согласую»): ПРЯМОЙ выкладки на прод без владельца больше нет.
# Скрипт отказывает (код 64/65), пока нет ОБОИХ: явного флага `--vladelec-razreshil` и решения, подписанного ключом ворот (то же решение, что исполняет
# `infra/vorota/vorota_exec.py`; кнопка бота выкладки). Решение проверяется кодом ворот (`infra/vorota/proverit_ruchnoj.py`): подпись, срок, SHA = HEAD этой копии,
# nonce не использован. Рабочее дерево (отслеживаемые файлы) должно быть чистым: собираем ровно согласованный коммит. Основной путь на прод — ворота, не этот файл.
# Таблица путей на прод — `~/remlab-logs/T-20261228-z172/puti-na-prod.md`; сторож — tests/unit/deploy-scripts.test.ts, tools/ops/tests/test_deploy_vorota.py.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "${1:-}" != "--vladelec-razreshil" ]; then
  printf '%s\n' "ОТКАЗ: ручная выкладка на прод без слова владельца запрещена." \
    "Прод выкладывается кнопкой бота выкладки (infra/vorota). Если владелец разрешил ручной путь: REMLAB_VOROTA_RESHENIE=<решение.json> ./deploy.sh --vladelec-razreshil [tag]" >&2
  exit 64
fi
shift
if [ -z "${REMLAB_VOROTA_RESHENIE:-}" ] || [ ! -r "${REMLAB_VOROTA_RESHENIE}" ] || [ ! -r "${REMLAB_VOROTA_RESHENIE}.sig" ]; then
  printf '%s\n' "ОТКАЗ: нет подписанного решения ворот. Нужны REMLAB_VOROTA_RESHENIE=<файл.json> и рядом <файл.json>.sig (их выдаёт бот выкладки по кнопке владельца)." >&2
  exit 65
fi
if [ -n "$(git -C "$SCRIPT_DIR" status --porcelain --untracked-files=no)" ]; then
  printf '%s\n' "ОТКАЗ: в рабочей копии есть непринятые правки отслеживаемых файлов — выкладывается только согласованный коммит." >&2
  exit 65
fi
HEAD_SHA="$(git -C "$SCRIPT_DIR" rev-parse HEAD)"
python3 "$SCRIPT_DIR/infra/vorota/proverit_ruchnoj.py" "$REMLAB_VOROTA_RESHENIE" "${REMLAB_VOROTA_ALLOWED:-/etc/remlab-vorota/vorota_allowed_signers}" "$HEAD_SHA" \
  "${REMLAB_VOROTA_NONCE_LOG:-$HOME/.remlab-deploy-nonce.log}" || exit 65

SERVER="${REMLAB_SERVER:-root@89.167.127.0}"
REMOTE_DIR="/opt/remlab"
DOMAIN="remont-lab.online"
TAG="${1:-$(date +%Y%m%d-%H%M%S)}"
IMAGE="remlab-app"
PLATFORM="linux/arm64"   # exit-fi = Hetzner ARM (aarch64). Локальная машина amd64 -> кросс-сборка под эмуляцией.

echo "==> [0] Проверка кросс-сборки arm64 (binfmt + buildx builder)"
docker buildx inspect remlabx >/dev/null 2>&1 || docker buildx create --name remlabx --driver docker-container >/dev/null
docker run --privileged --rm tonistiigi/binfmt --install arm64 >/dev/null 2>&1 || true

echo "==> [1/6] Локальная кросс-сборка образа $IMAGE:$TAG под $PLATFORM (APP_VERSION=$TAG)"
docker buildx build --builder remlabx --platform "$PLATFORM" --provenance=false --sbom=false \
  --build-arg APP_VERSION="$TAG" -t "$IMAGE:$TAG" -t "$IMAGE:latest" --load .

# [2] Цель отката больше не тегируется здесь: её ставит серверный deploy-remote.sh по образу
# РАБОТАЮЩЕГО контейнера (шаг 5). Прежняя строка `docker tag $IMAGE:latest $IMAGE:prev` брала
# локальный тег, которого при CI-выкатах на сервере не бывает — `prev` протух на 6 недель.

echo "==> [3/6] Перенос образа на сервер"
# МЕСТО НУЖНО ДО docker load, а не после smoke (04.09): 135 тегов от CI забили диск до 88%,
# приёмник мешей ушёл в 507. Cleanup и деплой — под одним замком, чтобы не перечислять образы,
# которые в этот момент тегируются.
ssh "$SERVER" "flock -w 600 /opt/remlab/.deploy.lock true && [ -x /opt/remlab/scripts/cleanup.sh ] && /opt/remlab/scripts/cleanup.sh || true"
ssh "$SERVER" "use=\$(df --output=pcent / | tail -1 | tr -dc 0-9); [ \"\$use\" -lt 85 ] || { echo \"FATAL: диск \$use% — сперва освободи (cleanup не помог)\"; exit 1; }"
docker save "$IMAGE:$TAG" "$IMAGE:latest" | gzip | ssh "$SERVER" 'gunzip | docker load'

echo "==> [4/6] Синхронизация compose/caddy/db-init/env-check"
ssh "$SERVER" "mkdir -p $REMOTE_DIR/caddy $REMOTE_DIR/db/init"
scp docker-compose.yml "$SERVER:$REMOTE_DIR/docker-compose.yml"
# Caddyfile кладётся РЯДОМ (.new): предохранитель от ручных правок, validate, подмену и откат
# делает `infra/server/caddy-sync.sh` внутри deploy-remote.sh — один путь с автодеплоем (b2b-01).
scp caddy/Caddyfile "$SERVER:$REMOTE_DIR/caddy/Caddyfile.new"
# Список файлов больше не перечисляем руками (05.09): он отставал — 007-mesh-review копировался,
# но не применялся, а CI применял всё глобом. Оба пути теперь синхронизируют каталог целиком
# (`--delete` убирает файлы, удалённые из репозитория) и применяют его одним скриптом.
rsync -az --delete --include='*.sql' --exclude='*' db/init/ "$SERVER:$REMOTE_DIR/db/init/"
ssh "$SERVER" "mkdir -p $REMOTE_DIR/scripts"
scp tools/apply-db-init.sh infra/server/deploy-remote.sh infra/server/caddy-sync.sh infra/server/disk-watchdog.sh infra/server/manager-add.sh infra/server/partner-key-add.sh infra/server/health-watch.sh infra/server/prod-digest.sh infra/server/salad-deadman.py infra/server/direktor-deadman.py infra/server/cleanup.sh infra/server/db-backup.sh infra/server/scripts/catalog-watchdog.sh "$SERVER:$REMOTE_DIR/scripts/"
ssh "$SERVER" "chmod +x $REMOTE_DIR/scripts/apply-db-init.sh $REMOTE_DIR/scripts/deploy-remote.sh $REMOTE_DIR/scripts/caddy-sync.sh $REMOTE_DIR/scripts/disk-watchdog.sh $REMOTE_DIR/scripts/manager-add.sh $REMOTE_DIR/scripts/partner-key-add.sh $REMOTE_DIR/scripts/health-watch.sh $REMOTE_DIR/scripts/prod-digest.sh $REMOTE_DIR/scripts/salad-deadman.py $REMOTE_DIR/scripts/direktor-deadman.py $REMOTE_DIR/scripts/cleanup.sh $REMOTE_DIR/scripts/db-backup.sh $REMOTE_DIR/scripts/catalog-watchdog.sh"
ssh "$SERVER" "test -f $REMOTE_DIR/.env || { echo 'FATAL: нет $REMOTE_DIR/.env (скопируй из .env.example и задай POSTGRES_PASSWORD)'; exit 1; }"
ssh "$SERVER" "grep -q '^GEMINI_API_KEY=' $REMOTE_DIR/.env || { echo 'FATAL: в $REMOTE_DIR/.env нет GEMINI_API_KEY'; exit 1; }"

echo "==> [5/6] Запуск на сервере под замком (prev → образ → миграции → активация), APP_VERSION=$TAG"
# Тот же серверный скрипт, что и у автодеплоя: порядок «миграции ДО переключения приложения» и
# цель отката по работающему контейнеру не должны существовать в двух разных версиях.
ssh "$SERVER" "flock -w 900 $REMOTE_DIR/.deploy.lock \
  env REMLAB_IMAGE=$IMAGE:$TAG APP_VERSION=$TAG $REMOTE_DIR/scripts/deploy-remote.sh"

echo "==> [6/6] Smoke-test https://$DOMAIN (версия $TAG обязательна)"
# Z172-n4: 200 без совпадения версии — НЕ успех (раньше печаталось «OK» без «version=…» и код 0, а на проде оставалась старая версия): tools/ops/deploy-smoke.sh, код 0/1/2.
smoke=0
bash "$SCRIPT_DIR/tools/ops/deploy-smoke.sh" "$DOMAIN" "$TAG" || smoke=$?
if [ "$smoke" = "0" ]; then
  # очистка: держим последние 2 тега, убираем dangling (scoped)
  ssh "$SERVER" "docker image prune -f >/dev/null 2>&1 || true"
  echo "DEPLOY DONE: $IMAGE:$TAG"
elif [ "$smoke" = "1" ]; then
  echo "DEPLOY NOT DONE: сайт жив, но версия не $TAG — откат не делаем (он сменил бы живую версию на более старую), нужен разбор" >&2
  exit 1
else
  echo "SMOKE FAILED -> откат на remlab-app:prev"
  ssh "$SERVER" "cd $REMOTE_DIR && flock -w 300 $REMOTE_DIR/.deploy.lock \
    env REMLAB_IMAGE=remlab-app:prev APP_VERSION=prev docker compose up -d \
    && echo 'откат выполнен' || echo 'откат не удался — ручной разбор'"
  exit 1
fi
