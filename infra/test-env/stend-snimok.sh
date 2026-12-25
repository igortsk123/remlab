#!/usr/bin/env bash
# Z101 · снимок кода чтения на стенде = живой снимок прода (стенд обязан читать тем же кодом, что прод).
# Источник — указатель прода voronka/ZHIVOY (папка снимка и sha256 его SHA256SUMS); ничего не зашито. Указатель прода не трогаем.
# Зачем: 24.12 стенд остался на снимке v17 без пути «API», прод уже жил на z120 → задание стенда упало pipeline_error. Тревогу даёт сторож `tools/ops/snimok_sverka.py`
# (строка «❗ снимок СТЕНДА … отстал от прода»); лечит этот лист — только с sudo, только директор (папки стенда — root, закрытый контур).
#   sudo bash infra/test-env/stend-snimok.sh proba      — ничего не меняет: сверка суммы, место, нет ли заданий, видит ли служба снимок
#   sudo bash infra/test-env/stend-snimok.sh ustanovit  — копия снимка → привязка в службу (drop-in) → указатель стенда → перезапуск воркера (не стартует при идущем задании)
#   sudo bash infra/test-env/stend-snimok.sh dopolnit   — доделать УЖЕ установленный снимок: ключ шлюза в копию + привязка tools/scout (см. ниже), перезапуск воркера
#   sudo bash infra/test-env/stend-snimok.sh otkat      — указатель стенда из бэкапа ZHIVOY.do-<снимок>, drop-in снят, перезапуск воркера
# Два отличия стенда от прода (24.12, проба тура Zwy4ZncvMwtXvJLPYT3n7w упала export «нет ключа VERCEL_AI_GATEWAY_KEY»):
#  1) ключ шлюза: opus_agent.clean_env вычищает ВСЕ имена с ключом из окружения чтения, прод находит ключ файлом tools/scout/.env основной копии (env_keys.get), у
#     стенда основной копии нет → ключ кладётся файлом `<копия снимка>/tools/scout/.env` (0640 root:remlab-stend-worker, строка из /etc/remlab-stend-worker/env, не печатается);
#  2) reader_v2.py снимка зашивает sys.path /home/pakar/igor/remlab/tools/scout (llm_gateway, подсказка labels5) — в службе стенда этого пути нет → привязка tools/scout копии на него.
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
ENVF=/etc/remlab-stend-worker/env
SCOUT_VNUTRI=/home/pakar/igor/remlab/tools/scout        # путь, зашитый в reader_v2.py снимка

zadanie_idet() {   # у воркера идёт задание: процессы чтения под его пользователем
  ps -u remlab-stend-worker -o pid=,args= | grep -E 'try_etazhi\.py|run_sb100|agent-fon' | grep -v grep || true
}

sverka_istochnika() {
  echo "-- снимок прода: $S, sha256(SHA256SUMS) ${SUM:0:16}…"
  [ -d "$H" ] || { echo "ОТКАЗ: нет папки снимка прода $H"; exit 1; }
  [ "$(sha256sum "$H/SHA256SUMS" | cut -d' ' -f1)" = "$SUM" ] || { echo "ОТКАЗ: SHA256SUMS снимка прода не совпал с его указателем"; exit 1; }
  echo "-- место: $(df -h --output=avail "$ST" | tail -1 | tr -d ' ') свободно; снимок $(du -sh "$H" | cut -f1)"
}

klyuch_v_kopiyu() {   # строка ключа из env службы → tools/scout/.env копии (значение не печатается)
  grep -q '^VERCEL_AI_GATEWAY_KEY=' "$ENVF" || { echo "ОТКАЗ: в $ENVF нет VERCEL_AI_GATEWAY_KEY"; exit 1; }
  ( umask 077; grep -m1 '^VERCEL_AI_GATEWAY_KEY=' "$ENVF" > "$KOPIJA/tools/scout/.env.novyj" )   # файл с ключом ни на миг не читается чужими
  chown root:remlab-stend-worker "$KOPIJA/tools/scout/.env.novyj"; chmod 640 "$KOPIJA/tools/scout/.env.novyj"
  mv -f "$KOPIJA/tools/scout/.env.novyj" "$KOPIJA/tools/scout/.env"
  echo "-- ключ шлюза положен в копию снимка (tools/scout/.env, 0640)"
}

drop_in() {           # привязки службы: копия снимка на путь прода и её tools/scout на зашитый путь
  install -d "$D"
  printf '[Service]\nProtectHome=tmpfs\nBindReadOnlyPaths=%s:%s\nBindReadOnlyPaths=%s:%s\n' "$KOPIJA" "$H" "$KOPIJA/tools/scout" "$SCOUT_VNUTRI" > "$DROP"
}

proba_privyazki() {   # служба видит снимок, llm_gateway импортируется, ключ находится (печатаем только да/нет)
  systemd-run --quiet --wait --pipe --uid=remlab-stend-worker -p ProtectHome=tmpfs -p ProtectSystem=strict \
    -p BindReadOnlyPaths=$KOPIJA:$H -p BindReadOnlyPaths=$KOPIJA/tools/scout:$SCOUT_VNUTRI sh -c \
    "cd $H && sha256sum --quiet -c SHA256SUMS && echo ok-суммы && cd $SCOUT_VNUTRI && /opt/remlab-stend-worker/venv/bin/python -I -c 'import sys; sys.path.insert(0, \".\"); import llm_gateway, env_keys; print(\"llm_gateway: импорт ok; ключ шлюза: \" + (\"найден\" if env_keys.get(\"VERCEL_AI_GATEWAY_KEY\") else \"НЕТ\"))'"
}

proba() {
  sverka_istochnika
  echo "-- указатель стенда сейчас: $(sed -n 1p "$V/ZHIVOY" 2>/dev/null || echo нет)"
  echo "-- копия на стенде: $( [ -d "$KOPIJA" ] && echo есть || echo нет )"
  echo "-- процессов задания у воркера: $(zadanie_idet | wc -l) (ждём 0)"
  zadanie_idet
  echo "-- ключ шлюза в env службы: $(grep -c '^VERCEL_AI_GATEWAY_KEY=' "$ENVF" 2>/dev/null || echo 0) раз; файл ключа в копии: $( [ -f "$KOPIJA/tools/scout/.env" ] && echo есть || echo нет )"
  if [ -d "$KOPIJA" ]; then
    proba_privyazki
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
  klyuch_v_kopiyu
  echo "-- проба привязок до перезапуска"
  proba_privyazki
  drop_in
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

dopolnit() {   # снимок уже установлен прежней версией листа: ключ в копию + вторая привязка + перезапуск
  sverka_istochnika
  n=$(zadanie_idet | wc -l)
  [ "$n" -eq 0 ] || { echo "ОТКАЗ: у воркера идёт задание ($n процессов) — перезапуск только без задания"; zadanie_idet; exit 1; }
  [ -d "$KOPIJA" ] || { echo "ОТКАЗ: копии $KOPIJA нет — сперва ustanovit"; exit 1; }
  (cd "$KOPIJA" && sha256sum --quiet -c SHA256SUMS) || { echo "ОТКАЗ: файлы копии не сошлись с SHA256SUMS"; exit 1; }
  klyuch_v_kopiyu
  echo "-- проба привязок до перезапуска"
  proba_privyazki
  drop_in
  systemctl daemon-reload
  systemctl restart "$SERVICE"
  sleep 5
  systemctl show "$SERVICE" -p ActiveState -p MainPID
  journalctl -u "$SERVICE" --no-pager -n 5 | cut -c1-200
  echo "ГОТОВО. Аренда нового экземпляра воркера освободится за ~60 с (409 worker_instance_conflict в журнале — норма). Дальше: stend-tur-proba.sh."
}

otkat() {
  n=$(zadanie_idet | wc -l)
  [ "$n" -eq 0 ] || { echo "ОТКАЗ: у воркера идёт задание ($n процессов)"; exit 1; }
  [ -e "$BAK" ] || { echo "ОТКАЗ: нет бэкапа указателя $BAK"; exit 1; }
  cp -a "$BAK" "$V/ZHIVOY"
  rm -f "$DROP"
  for f in "$V"/versii-kandidat/*/tools/scout/.env; do   # ключ шлюза из копий снимков снять (файл опустошается, не удаляется)
    [ -f "$f" ] && install -o root -g root -m 600 /dev/null "$f" && echo "-- ключ снят: $f"
  done
  systemctl daemon-reload
  systemctl restart "$SERVICE"
  sleep 5
  systemctl show "$SERVICE" -p ActiveState
  echo "откат сделан; указатель стенда: $(sed -n 1p "$V/ZHIVOY")"
}

case "${1:-}" in
  proba) proba ;;
  ustanovit) ustanovit ;;
  dopolnit) dopolnit ;;
  otkat) otkat ;;
  *) echo "режимы: proba | ustanovit | dopolnit | otkat"; exit 2 ;;
esac
