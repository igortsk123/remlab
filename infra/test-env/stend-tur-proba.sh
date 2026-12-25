#!/bin/bash
# Z101 · живая проверка тура на стенде БЕЗ владельца (24.12): загрузить записанный лист, нажать «Далее», дождаться итога, показать bundleVersion.
# Запуск (директор): sudo -u remlab-test bash /путь/stend-tur-proba.sh /tmp/z47-001.jpg   (лист скопировать в /tmp: remlab-test не читает /home/pakar)
# Кука стенда читается из stend.env и НЕ печатается. Ключ правки задания (editKey) печатается в конце (по слову директора 25.12 — чтобы открыть страницу и снять кадры).
# Одна загрузка (лимит сайта — 10 в час). Чтение листа — по API Vercel (платно, около 0,06 долл. 25.12). После done — кадры (см. конец; нужен stend-kadry.cjs рядом).
set -u
F="${1:?лист: путь к jpg}"
U=https://192.168.0.44:8443
set -a; . /mnt/test-sreda/stend/stend.env; set +a
[ -n "${TEST_ACCESS_TOKEN:-}" ] || { echo "нет TEST_ACCESS_TOKEN"; exit 2; }
C="Cookie: rt_k=$TEST_ACCESS_TOKEN"
J() { python3 -c 'import sys,json
try:
    d=json.load(sys.stdin)
except Exception:
    d={}
v=d
for k in sys.argv[1].split("."):
    v=v.get(k) if isinstance(v,dict) else None
print("" if v is None else v)' "$1"; }
R=$(curl -sk -m 60 -H "$C" -F "file=@$F;type=image/jpeg" -F consent=yes -F "listing=" -w '\n%{http_code}' "$U/api/trial")
CODE=${R##*$'\n'}; BODY=${R%$'\n'*}
[ "$CODE" = 201 ] || { echo "загрузка: код $CODE $(printf '%s' "$BODY" | J error)"; exit 1; }
ID=$(printf '%s' "$BODY" | J id); K=$(printf '%s' "$BODY" | J editKey)
echo "задание: $ID"
REQ="proba$(date +%s)"
GO=0
for i in $(seq 1 60); do
  S=$(curl -sk -m 20 -H "$C" "$U/api/trial/$ID?k=$K")
  ST=$(printf '%s' "$S" | J job.status); SG=$(printf '%s' "$S" | J job.stage)
  if [ "$GO" = 0 ]; then
    GC=$(curl -sk -m 20 -o /dev/null -w '%{http_code}' -H "$C" -H 'Content-Type: application/json' -d "{\"k\":\"$K\",\"request_id\":\"$REQ\",\"pravki\":[]}" "$U/api/trial/$ID/komnaty")
    [ "$GC" = 202 ] && { GO=1; echo "«Далее» принято (202)"; }
  fi
  echo "$(date +%T) статус=$ST стадия=$SG"
  case "$ST" in done|failed|expired) break;; esac
  sleep 10
done
S=$(curl -sk -m 20 -H "$C" "$U/api/trial/$ID?k=$K")
echo "ИТОГ: статус=$(printf '%s' "$S" | J job.status) bundleVersion=$(printf '%s' "$S" | J job.bundleVersion) errorCode=$(printf '%s' "$S" | J job.errorCode) читатель=$(printf '%s' "$S" | J job.reader)"
RS=$(curl -sk -m 30 -H "$C" "$U/api/trial/$ID/result?k=$K")
printf '%s' "$RS" | python3 -c 'import sys,json
try:
    d=json.load(sys.stdin)
except Exception:
    d=None
want={"spent_usd","spentUsd","worker_id","workerId","effort","istochnik","model","reader","wallSec","elapsedSec"}
def go(v,p):
    if isinstance(v,dict):
        for k,x in v.items():
            if k in want and not isinstance(x,(dict,list)):
                print("  результат:",p+k,"=",x)
            go(x,p+k+".")
    elif isinstance(v,list):
        for i,x in enumerate(v[:50]):
            go(x,p)
if d is None:
    print("  результат: не прочитан")
else:
    go(d,"")'
echo "страница для проверки глазами (нужна кука стенда): $U/try/$ID"
echo "ключ правки задания (editKey) — для ссылок ниже, в логе по слову директора 25.12: $K"
echo "ссылка: $U/try/$ID/tour?lang=ru&k=$K (до «Всё верно» — проверка планировки, после — тур; отдельной страницы /check нет)"
# Кадры: после done сама снимает ПК 1440×900 и телефон 375×667 (проверка «фото | 3D план», тур 3D, вкладка «План квартиры»). KADRY=0 — не снимать.
# Папка — KADRY_DIR или /tmp/kadry-ГГММДД-ЧЧММ (читаема всем; кука в кадры и вывод не попадает). Браузер — из stend.env (G1_NODE_MODULES, PLAYWRIGHT_BROWSERS_PATH).
if [ "$(printf '%s' "$S" | J job.status)" = done ] && [ "${KADRY:-1}" != 0 ]; then
  JS="${KADRY_JS:-$(cd "$(dirname "$0")" && pwd)/stend-kadry.cjs}"
  KD="${KADRY_DIR:-/tmp/kadry-$(date +%y%m%d-%H%M)}"
  if [ ! -f "$JS" ]; then echo "кадры: нет $JS (скопируйте рядом с листом или задайте KADRY_JS)"
  elif [ -z "${G1_NODE_MODULES:-}" ]; then echo "кадры: в stend.env нет G1_NODE_MODULES — не сняты"
  else
    umask 022
    STEND_BASE_URL="${TEST_PUBLIC_URL:-$U}" STEND_KUKA="$TEST_ACCESS_TOKEN" STEND_K="$K" timeout 300 node "$JS" "$ID" "$KD" 2>&1 | sed "s#$TEST_ACCESS_TOKEN#***#g" || true
    chmod -R a+rX "$KD" 2>/dev/null || true
    echo "кадры: $KD ($(ls "$KD" 2>/dev/null | wc -l) файлов)"
  fi
fi
