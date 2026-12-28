#!/usr/bin/env bash
# Z172-n3 (шаг 8 плана Astra): образ сайта для теста от ПРЕДКА — без пересборки, когда от предыдущей вершины ветки менялись только доки/память
# (решение — `deploy-need.sh --obraz`; здесь — реестр). Вызывается job `image` и `image-amd64` в ci.yml.
#
#   obraz-predka.sh <ОБРАЗ без тега> <BEFORE> <TARGET_SHA> [--sozdat]
#     код 0 — у образа предка (тег BEFORE) есть ОБЕ платформы (linux/arm64 и linux/amd64): им можно заменить сборку;
#             с --sozdat новому тегу TARGET_SHA поставлен ТОТ ЖЕ манифест (digest совпал — проверено)
#     код 1 — образа предка нет, он неполный или тег не встал: job обязана собрать образ как обычно (причина — на stdout)
# Только `docker buildx imagetools` (чтение и создание тега), ничего не пересобирается и не пушится слоями. `latest` не трогает.
set -uo pipefail
IMAGE=${1:?образ без тега}; BEFORE=${2:?BEFORE}; TARGET=${3:?TARGET_SHA}; MODE=${4:-}
[[ "$BEFORE" =~ ^[0-9a-f]{40}$ && "$TARGET" =~ ^[0-9a-f]{40}$ ]] || { echo "SHA не 40 hex — собираем"; exit 1; }

dig() { sed -n 's/^Digest:[[:space:]]*//p' <<<"$1" | head -1; }

out=$(docker buildx imagetools inspect "${IMAGE}:${BEFORE}" 2>&1) || { echo "образа предка ${IMAGE}:${BEFORE:0:12} нет — собираем"; exit 1; }
for p in linux/arm64 linux/amd64; do
  grep -Eq "Platform:[[:space:]]+${p}\$" <<<"$out" || { echo "в образе предка нет ${p} — собираем"; exit 1; }
done
[ "$MODE" = "--sozdat" ] || { echo "образ предка ${BEFORE:0:12} годится"; exit 0; }

docker buildx imagetools create -t "${IMAGE}:${TARGET}" "${IMAGE}:${BEFORE}" >/dev/null 2>&1 || { echo "тег ${TARGET:0:12} не поставился — собираем"; exit 1; }
new=$(docker buildx imagetools inspect "${IMAGE}:${TARGET}" 2>&1) || { echo "новый тег не читается — собираем"; exit 1; }
[ -n "$(dig "$out")" ] && [ "$(dig "$new")" = "$(dig "$out")" ] || { echo "digest нового тега ≠ предка — собираем"; exit 1; }
echo "образ ${IMAGE}:${TARGET:0:12} = образ предка ${BEFORE:0:12} ($(dig "$out")), пересборки нет"
