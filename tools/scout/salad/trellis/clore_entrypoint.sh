#!/bin/bash
# СТАРТ КОНТЕЙНЕРА НА CLORE.AI: только sshd с нашим ключом, дальше контейнер ждёт. Кладётся слоем `Dockerfile.clore`.
# Воркер из основы НЕ запускаем (совет 330): он старый, свежий код и переменные (MODEL, HF_TOKEN) драйвер привозит по ssh и стартует сам — иначе старый
# воркер занял бы :8000 и память карты и начал бы качать веса не той модели.
# openssh ставится здесь из /opt/clore/debs (без сети): ключи хоста так рождаются на машине, а не лежат в открытом образе, и слой не переписывает
# базу пакетов основы. sshd не поднялся → причина в /var/log/clore-*.log и в журнале заказа; заказ гасит драйвер.
set -u
C=${CLORE_DIR:-/opt/clore}
if [ ! -x /usr/sbin/sshd ]; then
  DEBIAN_FRONTEND=noninteractive dpkg -i -E -G "$C"/debs/*.deb > /var/log/clore-dpkg.log 2>&1 || echo "clore: openssh не поставился — /var/log/clore-dpkg.log"
fi
if [ -x /usr/sbin/sshd ]; then
  mkdir -p /run/sshd /root/.ssh && chmod 700 /root/.ssh
  grep -qxFf "$C/authorized_keys" /root/.ssh/authorized_keys 2>/dev/null || cat "$C/authorized_keys" >> /root/.ssh/authorized_keys
  chmod 600 /root/.ssh/authorized_keys
  ssh-keygen -A > /dev/null
  # SetEnv: в сеансе по ssh то же окружение, что у образа (venv с torch, кэш весов), а не голое. Токены сюда не берём
  E=
  for v in PATH LD_LIBRARY_PATH CUDA_HOME HF_HOME OUT_DIR PIXAL3D_DIR ATTN_BACKEND SSL_CERT_FILE MODEL; do
    [ -n "${!v:-}" ] && E="$E $v=${!v}"
  done
  if /usr/sbin/sshd -E /var/log/clore-sshd.log -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no -o PermitRootLogin=prohibit-password -o "SetEnv=${E# }"; then
    echo "clore: sshd слушает 22"
  else
    echo "clore: sshd не поднялся — /var/log/clore-sshd.log"
  fi
fi
exec sleep infinity
