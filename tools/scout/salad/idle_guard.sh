#!/usr/bin/env bash
# СТОРОЖ ПРОСТОЯ: гасит группы Salad, если конвейера нет, а машины крутятся.
#
# Зачем. Тарифицируется состояние `running`, а не работа (ADR-0135/0142). Штатный финал
# (`finale()`) гасит группы сам, но он не отрабатывает, если процесс убит сигналом или
# машина ушла в перезагрузку — тогда прогретые ноды будут капать в счёт всю ночь.
#
# Ложных срабатываний избегаем двумя проверками подряд: одиночный перезапуск конвейера
# (10–15 секунд между kill и стартом) сторож не заметит, а настоящую пропажу — да.
#
# Ставится в cron: */10 * * * * /home/pakar/igor/remlab/tools/scout/salad/idle_guard.sh
#
# ЧТО ЭТОТ СТОРОЖ НЕ ДЕЛАЕТ (04.09, свод правил стопоров — план mesh-pool-hardening):
# - НЕ пишет стоп-файл сторожа денег: «конвейера нет» — не «пул не выдаёт», лечится перезапуском
#   конвейера, который сам поднимет разрешённые группы. Стоп-файл здесь запер бы пул до человека.
# - НЕ различает группы по окну: гасит всё, что работает без конвейера, — платится всё одинаково.
# - Конвейер — это и `batch_show.py`, и ручной `ssh_run.py`: раньше ручной прогон он считал
#   простоем и гасил пул под ним.
# Владельца оповещает через alert.sh — молчаливое гашение уже стоило нам ночи (03.09).
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="${MESH_GUARD_STATE:-$HOME/scout-scenes/.mesh-idle-guard}"
LOG="${MESH_GUARD_LOG:-$HOME/scout-scenes/idle-guard.log}"
PY="${MESH_PY:-$HOME/venvs/scout/bin/python}"
ENVFILE="${MESH_ENV:-$HOME/scout-scenes/salad.env}"
ALERT="${MESH_ALERT:-$HERE/../alert.sh}"

[ -f "$ENVFILE" ] && { set -a; . "$ENVFILE"; set +a; }
log() { echo "$(date '+%F %H:%M') $*" >> "$LOG"; }

# CLORE (владелец TG 6241): машина без работы снимается. Обычно это делает сторож самого заказа; здесь — на случай, если он умер (перезагрузка).
# Ключ Clore драйвер читает сам и только когда есть что снимать.
CLORE=$("$PY" "$HERE/../clore/clore_driver.py" prostoj 2>&1); CLORE_RC=$?
[ -n "$CLORE" ] && log "$CLORE"
[ "$CLORE_RC" -ne 0 ] && { bash "$ALERT" "🔴 Clore: машину без работы снять не вышло, возможно идёт оплата — проверьте кабинет clore.ai. $CLORE" || true; }

# ПЕРЕСЧЁТЫ /try (trial-recount-*, T-20261204-24, совет 197): драйвер убит (SIGKILL, OOM, перезагрузка) — его гашение не выполнится, держатель мёртв →
# гасим здесь. К конвейеру мешей отношения не имеет, поэтому стоит ДО проверки SALAD_GROUP. salad_live заодно ставит отметку «сторож на посту».
if [ -n "${SALAD_API_KEY:-}" ]; then
  ORPHANS=$("$PY" "$HERE/../../ops/salad_live.py" --stop-orphans 2>&1); ORPHANS_RC=$?
  [ -n "$ORPHANS" ] && log "$ORPHANS"
  case $ORPHANS_RC in
    3) bash "$ALERT" "Остановил забытую платную машину Salad: программа, которая её запускала, умерла, а машина осталась. Платить за неё перестали — от вас ничего не нужно." || true ;;   # подробности (группа, причина) — только в журнал выше ($ORPHANS, строка log), не в Telegram (Z102, spisok.md)
    5) bash "$ALERT" "🔴 Пересчёты на Salad: брошенная группа не принимает «стоп», идёт оплата — проверьте портал Salad. $ORPHANS" || true ;;
  esac
fi

: "${SALAD_GROUP:?нет SALAD_GROUP (положи в $ENVFILE) — умолчаний нет, тихая старая группа хуже отказа}"
: "${SALAD_API_KEY:?нет SALAD_API_KEY (положи в $ENVFILE)}"

# `mesh_wave_start.sh` — тоже конвейер (05.09): процедура старта волны длится 20+ минут (сироты,
# drain, реестр, семейства, привязка, приёмник), и без неё в шаблоне сторож гасил бы пул сам себе.
if pgrep -f "[b]atch_show.py|[s]sh_run.py|[m]esh_wave_start.sh" > /dev/null; then
  rm -f "$STATE"          # конвейер жив — счётчик подозрений сбрасываем
  exit 0
fi

RUNNING=$("$PY" - <<'EOF'
import json, os, urllib.request
K = os.environ['SALAD_API_KEY']
n = 0
for g in [x.strip() for x in os.environ['SALAD_GROUP'].split(',') if x.strip()]:
    try:
        req = urllib.request.Request(
            f'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers/{g}/instances',
            headers={'Salad-Api-Key': K, 'User-Agent': 'remlab-mesh/1.0'})
        ins = json.loads(urllib.request.urlopen(req, timeout=30).read()).get('instances') or []
        n += sum(1 for i in ins if i.get('state') == 'running')
    except Exception:
        pass                      # сеть недоступна — молчим, решение примет следующий заход
print(n)
EOF
)

[ "${RUNNING:-0}" -eq 0 ] && { rm -f "$STATE"; exit 0; }

if [ ! -f "$STATE" ]; then       # первое подозрение — ждём подтверждения следующим заходом
  date +%s > "$STATE"
  log "конвейера нет, машин в работе: $RUNNING — проверю ещё раз"
  exit 0
fi

log "конвейера нет два захода подряд, машин в работе: $RUNNING — ГАШУ ГРУППЫ"
# код выхода = все группы подтвердили `stopped` (ssh_run.stop_group проверяет, conv-11): раньше сторож
# сообщал «погасил» даже при отказе /stop
if "$PY" - <<EOF >> "$LOG" 2>&1
import sys
sys.path.insert(0, "$HERE")
import ssh_run
sys.exit(0 if ssh_run.stop_group() else 1)
EOF
then
  rm -f "$STATE"
  bash "$HERE/../alert.sh" "Меши: конвейера нет 20 мин, а машин в работе было $RUNNING — погасил группы ($SALAD_GROUP), остановка подтверждена. Перезапуск конвейера поднимет разрешённые по окну сам." || true
else
  # STATE оставляем: следующий заход (через 10 мин) попробует снова
  bash "$HERE/../alert.sh" "🔴 Меши: конвейера нет, машин в работе было $RUNNING — группы НЕ подтвердили остановку ($SALAD_GROUP). Идёт оплата: проверь портал Salad. Повторю через 10 мин." || true
fi
