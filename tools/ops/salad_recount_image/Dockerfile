# T-20261204-24: образ пересчётов /try без нейросети. Только зависимости (как venv-graf на pakardev: та же Ubuntu 26.04, python 3.14, те же версии пакетов).
# Кода и входов в образе НЕТ: код воркера едет в env группы (kit_worker.bundle), код конвейера по SHA и входы листа — телом задания.
FROM ubuntu:26.04
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /req.txt
RUN python3 -m venv /home/pakar/remlab-logs/venv-graf && /home/pakar/remlab-logs/venv-graf/bin/pip install --no-cache-dir -r /req.txt
ENV PATH=/home/pakar/remlab-logs/venv-graf/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
CMD ["python", "-c", "print('нет воркера: запускать с command из kit_worker.bundle')"]
