#!/bin/bash
# Установка одноразового раннера GitHub на Ubuntu 24.04 x64 (Azure spot, Z117). Запуск — root, один раз:
# cloud-init (cloud-init.yaml кладёт файлы в /usr/local/lib/ci-runner/ и зовёт этот скрипт) или при сборке образа для галереи Azure.
# Ставит: Docker (job с services: postgres и docker build), клиент postgres, git, python3-venv, сборочные пакеты, раннер GitHub
# (версия и sha256 закреплены), его системные зависимости; пользователь runner; две службы — раннер и сторож вытеснения.
# Python и Node нужных версий job ставят сами (setup-python / setup-node) в /opt/hostedtoolcache.
set -euo pipefail
VERSIYA=2.339.1
SHA256=54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f   # с релиза actions/runner v2.339.1, linux-x64
D=/usr/local/lib/ci-runner
R=/opt/actions-runner
TGZ=/var/tmp/actions-runner-$VERSIYA.tgz

# Системные пакеты Chromium для e2e — список `playwright install-deps chromium` той версии, что в package.json
# (playwright-core/lib/server/registry/nativeDeps.js, ubuntu24.04-x64: tools + chromium). Подняли playwright — сверить список
# (тест test_ci_runner_azure сверяет версию с package.json). В образе GitHub они уже стоят, а ci.yml при сбое install-deps молча
# ставит браузер без них (строки «install-deps не прошёл») — поэтому ставим заранее.
PLAYWRIGHT=1.51.1
PW_PAKETY="xvfb fonts-noto-color-emoji fonts-unifont libfontconfig1 libfreetype6 xfonts-cyrillic xfonts-scalable fonts-liberation
  fonts-ipafont-gothic fonts-wqy-zenhei fonts-tlwg-loma-otf fonts-freefont-ttf
  libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libcairo2 libcups2t64 libdbus-1-3 libdrm2 libgbm1
  libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libx11-6 libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2"

export DEBIAN_FRONTEND=noninteractive
# Автообновления Ubuntu держат замок apt первые минуты после загрузки: тогда `playwright install-deps` в job падает.
# Машина одноразовая (живёт до часа) — автообновления ей не нужны: гасим до своего apt и больше не запускаем.
systemctl disable --now apt-daily.timer apt-daily-upgrade.timer 2>/dev/null || true
systemctl stop apt-daily.service apt-daily-upgrade.service unattended-upgrades.service 2>/dev/null || true
systemctl mask apt-daily.service apt-daily-upgrade.service unattended-upgrades.service 2>/dev/null || true
APT=(apt-get -o DPkg::Lock::Timeout=600 -y -q)   # успевший начаться апдейт — дождаться, а не упасть
"${APT[@]}" update
# shellcheck disable=SC2086
"${APT[@]}" install --no-install-recommends \
  ca-certificates curl git jq unzip zstd xz-utils rsync util-linux sudo build-essential pkg-config \
  python3 python3-venv python3-pip postgresql-client docker.io docker-buildx docker-compose-v2 $PW_PAKETY

id runner >/dev/null 2>&1 || useradd -m -s /bin/bash runner
usermod -aG docker runner
# sudo без пароля, как у раннеров GitHub: job ставят системные пакеты (playwright install-deps). Машина одноразовая и без ключей,
# группа docker и так даёт root — отдельной границы sudo здесь не держит.
printf 'runner ALL=(ALL) NOPASSWD:ALL\n' > /etc/sudoers.d/90-ci-runner
chmod 440 /etc/sudoers.d/90-ci-runner
visudo -cf /etc/sudoers.d/90-ci-runner

mkdir -p "$R" /opt/hostedtoolcache /var/lib/ci-runner
curl -fsSL --retry 3 -o "$TGZ" "https://github.com/actions/runner/releases/download/v$VERSIYA/actions-runner-linux-x64-$VERSIYA.tar.gz"
echo "$SHA256  $TGZ" | sha256sum -c -
tar xzf "$TGZ" -C "$R"
rm -f "$TGZ"
"$R/bin/installdependencies.sh"
# setup-python / setup-node на своих раннерах ищут и кладут версии сюда (как /opt/hostedtoolcache у GitHub)
printf 'AGENT_TOOLSDIRECTORY=/opt/hostedtoolcache\nRUNNER_TOOL_CACHE=/opt/hostedtoolcache\n' > "$R/.env"
chown -R runner:runner "$R" /opt/hostedtoolcache

chmod 755 "$D/ci-runner.sh" "$D/storozh_vytesneniya.py"
install -m 644 "$D/ci-runner.service" "$D/ci-runner-storozh.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable docker.service ci-runner-storozh.service ci-runner.service
echo "ci-runner: установлен раннер $VERSIYA; службы включены (стартуют при загрузке машины)"
