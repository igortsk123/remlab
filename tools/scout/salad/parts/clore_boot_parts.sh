#!/usr/bin/env bash
# PartLLM на открытом pytorch/pytorch:2.8.0-cuda12.8 (только Clore): то же, что Dockerfile.partllm, но на живой машине, по ssh.
# Зачем: закрытый образ 17 ГБ на Clore не разворачивается (2 машины из 2). Зовёт clore_driver (`rules/clore.json` chasti_baza); готово — /opt/w/ustanovka.ok.
# Строки «ZAMER …» драйвер переносит в свой лог: сколько секунд занял каждый этап и с какой скоростью скачались веса.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1 PATH=/opt/conda/bin:$PATH
CODE_COMMIT=e17509bc6d3e45a0b8641df9052085b97232346c
MODEL_REV=0c546a88ca52cced296200e173c8961b8f2ca0ba
PYG=https://data.pyg.org/whl/torch-2.8.0%2Bcu128
FLASH=https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3/flash_attn-2.8.3%2Bcu12torch2.8cxx11abiTRUE-cp311-cp311-linux_x86_64.whl
t0=$(date +%s)
zamer() { echo "ZAMER $1: $(( $(date +%s) - t0 )) с от начала установки"; }

apt-get update -qq
apt-get install -y -qq --no-install-recommends ca-certificates curl git libgl1 libglib2.0-0 libgomp1 > /dev/null
zamer "пакеты системы"

mkdir -p /opt/PartLLM
curl -fsSL --retry 3 "https://github.com/czvvd/PartLLM/archive/$CODE_COMMIT.tar.gz" | tar xz -C /opt/PartLLM --strip-components=1
cd /opt/PartLLM
# Ограничения версий — как в образе Salad (/opt/BUILD_INFO_PARTS.txt, рецепт Dockerfile.partllm): без них pip берёт свежие, и однажды
# установка упадёт или посчитает иначе. На первой пробе без них разошлись ray (2.61.0 против 2.60.0) и timm (1.0.32 против 1.0.31).
OGR=/opt/PartLLM/ogranicheniya.txt
printf '%s\n' numpy==1.26.4 peft==0.22.0 pymeshlab==2025.7.post1 ray==2.60.0 spconv-cu120==2.3.6 timm==1.0.31 torch==2.8.0 transformers==4.57.3 > "$OGR"
python -m pip install -q -c "$OGR" -r requirements.txt
python -m pip install -q -c "$OGR" "$PYG/torch_scatter-2.1.2%2Bpt28cu128-cp311-cp311-linux_x86_64.whl" "$PYG/torch_cluster-1.6.3%2Bpt28cu128-cp311-cp311-linux_x86_64.whl" spconv-cu120 pymeshlab
python -m pip install -q --no-deps "$FLASH"
python -m pip install -q -c "$OGR" -e .
python scripts/patch_transformers.py && python scripts/patch_transformers.py --check
zamer "зависимости PartLLM"

v0=$(date +%s)
python -c "from huggingface_hub import snapshot_download as s; s('Czvvd/PartLLM', revision='$MODEL_REV', local_dir='/opt/weights/partllm')"
sek=$(( $(date +%s) - v0 + 1 ))
bayt=$(du -sb /opt/weights/partllm | cut -f1)
echo "ZAMER веса: $(( bayt / 1048576 )) МиБ за $sek с = $(( bayt * 8 / 1000000 / sek )) Мбит/с"
test -s /opt/weights/partllm/model-00001-of-00002.safetensors
test -s /opt/weights/partllm/model-00002-of-00002.safetensors

python -c "import torch, spconv.pytorch, torch_scatter, torch_cluster, flash_attn, transformers, pymeshlab, trimesh; assert torch.cuda.is_available(), 'нет CUDA'"
# версии пакетов этой машины — в лог драйвера: по ним закрепляем (otvet-62); не вышло — установку не роняем
python -m pip list --format=freeze 2>/dev/null | tr '\n' ' ' | fold -s -w 900 | sed 's/^/ZAMER versii: /' || true
echo
zamer "готово"
touch /opt/w/ustanovka.ok
