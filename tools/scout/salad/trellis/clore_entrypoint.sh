#!/bin/bash
# СТАРТ КОНТЕЙНЕРА НА CLORE.AI: sshd с нашим ключом + наш воркер (:8000). Кладётся слоем `Dockerfile.clore`.
# openssh ставится здесь из /opt/clore/debs (без сети): ключи хоста так рождаются на машине, а не лежат в открытом образе, и слой не переписывает
# базу пакетов основы. Лога контейнера в API Clore нет — вывод воркера и sshd пишется в /var/log/clore-*.log (читать по ssh).
# Воркер вышел → контейнер живёт дальше (sshd остаётся для разбора); заказ гасит драйвер.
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
  # SetEnv: в сеансе по ssh то же окружение, что у образа (venv с torch, кэш весов), а не голое. Токены сюда не берём — они остаются у процесса воркера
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
python3 -u /app/worker_trellis.py 2>&1 | tee -a /var/log/clore-worker.log
echo "clore: воркер вышел (код ${PIPESTATUS[0]}), контейнер держу для разбора по ssh"
exec sleep infinity
