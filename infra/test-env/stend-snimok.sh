#!/usr/bin/env bash
# Z101 · снимок кода чтения на стенде = живой снимок прода (стенд обязан читать тем же кодом, что прод).
# Источник — указатель прода voronka/ZHIVOY (папка снимка и sha256 его SHA256SUMS); ничего не зашито. Указатель прода не трогаем.
# Зачем: 24.12 стенд остался на снимке v17 без пути «API», прод уже жил на z120 → задание стенда упало pipeline_error. Тревогу даёт сторож `tools/ops/snimok_sverka.py`
# (строка «❗ снимок СТЕНДА … отстал от прода»); лечит этот лист — только с sudo, только директор (папки стенда — root, закрытый контур).
#   sudo bash infra/test-env/stend-snimok.sh proba      — ничего не меняет: сверка суммы, место, нет ли заданий, видит ли служба снимок
#   sudo bash infra/test-env/stend-snimok.sh ustanovit  — копия снимка → привязка в службу (drop-in) → указатель стенда → перезапуск воркера (не стартует при идущем задании)
#   sudo bash infra/test-env/stend-snimok.sh otkat      — указатель стенда из бэкапа ZHIVOY.do-<снимок>, drop-in снят, перезапуск воркера
# Переопределения для проб: PROD_VORONKA, STEND_ROOT, SERVICE.
set -euo pipefail
PROD=${PROD_VORONKA:-/home/pakar/remlab-logs/etazhi-walls/voronka}
ST=${STEND_ROOT:-/mnt/test-sreda/stend}
SERVICE=${SERVICE:-remlab-stend-worker}
V=$ST/voronka
D=/etc/systemd/system/$SERVICE.service.d
[ "$(id -u)" -eq 0 ] || { echo "ОТКАЗ: через sudo"; exit 1; }
[ -r "$PROD/ZHIVOY" ] || { echo "ОТКАЗ: нет указателя прода $PROD/ZHIVOY"; exit 1; }
S=$(basename "$(sed -n 1p "$PROD/ZHIVOY")")      # имя папки живого снимка прода
SUM=$(sed -n 2p "$PROD/ZHIVOY")
case "$S" in ''|*[!A-Za-z0-9._-]*) echo "ОТКАЗ: странное имя снимка: $S"; exit 1;; esac
echo "$SUM" | grep -Eq '^[0-9a-f]{64}$' || { echo "ОТКАЗ: строка 2 указателя прода — не sha256"; exit 1; }
H=$PROD/versii-kandidat/$S                        # путь снимка внутри службы (зашит в код снимка)
KOPIJA=$V/versii-kandidat/$S
DROP=$D/z101-snimok-$S.conf
BAK=$V/ZHIVOY.do-$S

zadanie_idet() {   # у воркера идёт задание: процессы чтения под его пользователем
  ps -u remlab-stend-worker -o pid=,args= | grep -E 'try_etazhi\.py|run_sb100|agent-fon' | grep -v grep || true
}

sverka_istochnika() {
  echo "-- снимок прода: $S, sha256(SHA256SUMS) ${SUM:0:16}…"
  [ -d "$H" ] || { echo "ОТКАЗ: нет папки снимка прода $H"; exit 1; }
  [ "$(sha256sum "$H/SHA256SUMS" | cut -d' ' -f1)" = "$SUM" ] || { echo "ОТКАЗ: SHA256SUMS снимка прода не совпал с его указателем"; exit 1; }
  echo "-- место: $(df -h --output=avail "$ST" | tail -1 | tr -d ' ') свободно; снимок $(du -sh "$H" | cut -f1)"
}

proba() {
  sverka_istochnika
  echo "-- указатель стенда сейчас: $(sed -n 1p "$V/ZHIVOY" 2>/dev/null || echo нет)"
  echo "-- копия на стенде: $( [ -d "$KOPIJA" ] && echo есть || echo нет )"
  echo "-- процессов задания у воркера: $(zadanie_idet | wc -l) (ждём 0)"
  zadanie_idet
  if [ -d "$KOPIJA" ]; then
    systemd-run --quiet --wait --pipe --uid=remlab-stend-worker -p ProtectHome=tmpfs -p ProtectSystem=strict \
      -p BindReadOnlyPaths=$KOPIJA:$H sh -c "cd $H && sha256sum --quiet -c SHA256SUMS && echo ok-суммы-по-привязке"
  else
    echo "   (копии нет — проба привязки после ustanovit)"
  fi
}

ustanovit() {
  sverka_istochnika
  n=$(zadanie_idet | wc -l)
  [ "$n" -eq 0 ] || { echo "ОТКАЗ: у воркера идёт задание ($n процессов) — перезапуск только без задания"; zadanie_idet; exit 1; }
  install -d -o root -g root -m 755 "$V" "$V/versii-kandidat"
  if [ ! -d "$KOPIJA" ]; then
    echo "-- копирую снимок"
    cp -r --no-preserve=ownership "$H" "$V/versii-kandidat/"
    chown -R root:root "$KOPIJA"; chmod -R go-w "$KOPIJA"
  fi
  (cd "$KOPIJA" && sha256sum --quiet -c SHA256SUMS) || { echo "ОТКАЗ: файлы копии не сошлись с SHA256SUMS"; exit 1; }
  [ "$(sha256sum "$KOPIJA/SHA256SUMS" | cut -d' ' -f1)" = "$SUM" ] || { echo "ОТКАЗ: SHA256SUMS копии не тот"; exit 1; }
  echo "-- проба привязки до перезапуска"
  systemd-run --quiet --wait --pipe --uid=remlab-stend-worker -p ProtectHome=tmpfs -p ProtectSystem=strict \
    -p BindReadOnlyPaths=$KOPIJA:$H sh -c "cd $H && sha256sum --quiet -c SHA256SUMS"
  install -d "$D"
  printf '[Service]\nProtectHome=tmpfs\nBindReadOnlyPaths=%s:%s\n' "$KOPIJA" "$H" > "$DROP"
  [ ! -e "$V/ZHIVOY" ] || [ -e "$BAK" ] || cp -a "$V/ZHIVOY" "$BAK"          # бэкап прежнего указателя — только первый раз
  printf '%s\n%s\n' "$H" "$SUM" > "$V/ZHIVOY.novyj"
  install -o root -g root -m 644 "$V/ZHIVOY.novyj" "$V/ZHIVOY"; rm -f "$V/ZHIVOY.novyj"
  systemctl daemon-reload
  systemctl restart "$SERVICE"
  sleep 5
  systemctl show "$SERVICE" -p ActiveState -p MainPID
  echo "-- указатель стенда: $(sed -n 1p "$V/ZHIVOY")"
  journalctl -u "$SERVICE" --no-pager -n 5 | cut -c1-200
  echo "ГОТОВО. Дальше: живая проба тура (stend-tur-proba.sh) — решает директор."
}

otkat() {
  n=$(zadanie_idet | wc -l)
  [ "$n" -eq 0 ] || { echo "ОТКАЗ: у воркера идёт задание ($n процессов)"; exit 1; }
  [ -e "$BAK" ] || { echo "ОТКАЗ: нет бэкапа указателя $BAK"; exit 1; }
  cp -a "$BAK" "$V/ZHIVOY"
  rm -f "$DROP"
  systemctl daemon-reload
  systemctl restart "$SERVICE"
  sleep 5
  systemctl show "$SERVICE" -p ActiveState
  echo "откат сделан; указатель стенда: $(sed -n 1p "$V/ZHIVOY")"
}

case "${1:-}" in
  proba) proba ;;
  ustanovit) ustanovit ;;
  otkat) otkat ;;
  *) echo "режимы: proba | ustanovit | otkat"; exit 2 ;;
esac
