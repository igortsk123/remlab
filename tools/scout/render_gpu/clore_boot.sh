#!/bin/bash
# МАШИНА CLORE НА ОТКРЫТОМ БАЗОВОМ ОБРАЗЕ (clore_render.py кладёт этот файл и код воркера по ssh): то же, что Dockerfile.render
# (стадии base + code + worker). Образ машины рендера закрытый, а входить в реестр Clore не умеет — поэтому ставим на месте.
# Blender — официальный архив, тот же по sha256, что в образе. Сбой = отметки готовности нет, заказ снимется по boot_max_min.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
step() { echo "$(date -u +%T) $*"; }
step apt
apt-get -o DPkg::Lock::Timeout=120 update -qq                  # autossh Clore сам ставит ssh через apt
apt-get -o DPkg::Lock::Timeout=120 install -y -qq --no-install-recommends python3-minimal ca-certificates curl xz-utils libgl1 libegl1 libxi6 libxrender1 libxxf86vm1 \
    libxfixes3 libxkbcommon0 libsm6 libx11-6 libxext6 libgomp1 > /dev/null
step blender
mkdir -p /opt/blender
curl -fsS --retry 3 --connect-timeout 20 -o /tmp/blender.tar.xz https://download.blender.org/release/Blender5.3/blender-5.3.0-linux-x64.tar.xz
echo "dacb8264197a3f7fda6001285a5a506fc97ee943881261c2c3bd63c882f22e05  /tmp/blender.tar.xz" | sha256sum -c -
tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1
rm -f /tmp/blender.tar.xz
step worker
cd /app
exec /opt/blender/5.3/python/bin/python3.13 -u render_worker.py
