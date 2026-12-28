#!/usr/bin/env bash
# САМОПРОВЕРКА общей очереди тяжёлых прогонов (`tools/ops/heavy-slot.sh` / `heavy_slot.py`, T-20261105-57): во временной
# папке (свой замок, свой журнал, подменённый /proc/meminfo) — настоящую очередь машины и чужие процессы не трогает.
# Проверяет: два держателя идут по очереди; смерть держателя освобождает (и пока жива команда-потомок — нет);
# порог памяти ждёт; rc пробрасывается; --timeout → 124; вложенный вызов не ждёт сам себя; --no-slot обходит; питон и shell —
# одна очередь; чужой HEAVY_SLOT_HELD не пропускает. T-57/2: три ожидающих — строго по порядку прихода (и так же в --status);
# отпустивший и тут же вернувшийся не обгоняет ждущего; умерший ожидающий выбывает сам; уступка по памяти маленькой задаче
# и защита большой от голодания (после K уступок ждёт, держа очередь). T-57/3: ожидающий старой версии (без билета) получает
# билет-заместитель по времени прихода и никого не обгоняет; два слота — второй только при памяти (порог держателя + свой +
# запас, запас ≥ 10 % MemTotal), при нехватке — по одному; освободился первый при идущем втором — ждёт память на обоих;
# HEAVY_SLOT_SLOTS=1 — по одному при любой памяти, --status как прежде. T-74: допуск без двойного счёта (Σ max(порог − память
# дерева, 0) + свой + запас; одиночный — свой порог без запаса), три слота, порог по замеру (T-91: с 1 замера типа →
# min(объявл., k × пик), k = 2 при 1–2 замерах, 1,5 при 3+; превысивший порог держатель — доля max(объявл., пик) − память),
# сторож (свободно < запаса — никого нового, идущий доживает), замер пика памяти дерева и WARN долгого держания, --stats.
# T-79: обгон — голова не проходит по памяти, следующий проходящий берёт свободный слот; голова ждёт дольше
# HEAVY_SLOT_BACKFILL_MIN — обгон закрыт; одиночный — как прежде. T-20261109-31: приоритет интерактивных (--prio /
# HEAVY_SLOT_PRIO: 2 раньше 1 раньше 0, внутри класса — по приходу, видно в --status); порог памяти не обходит; держатель, ещё
# ждущий память, отдаёт слот старшему классу сразу и возвращается со своим билетом; ждущий дольше
# HEAVY_SLOT_PRIO_AGE_MIN — старший класс (голодания нет); класс вне 0…2 — отказ / в границы. T-20261110-29: резерв пробы
# (HEAVY_SLOT_PRIO_SLOTS) — класс ≥ 1 идёт сразу при занятых обычных слотах, обычный ждёт; `waiting(1)` — только класс ≥ 1.
# T-20261111-17: ядра — `--cores N` (без ключа 2), бюджет HEAVY_SLOT_CORES_BUDGET (по умолчанию nproc; здесь подменён):
# сверх бюджета ждёт при лишней памяти, в бюджете — параллельно; шире бюджета — ждёт в слоте 1 ухода держателей, бронь не
# пускает новых, идёт одна; класс ≥ 1 бюджет не ждёт; обгон по ядрам и защита головы; --status — ядра и строка ЯДРА.
# Долгие — `--long` / признак в команде (regress.py, playwright) → nice +10, `--short` — нет. T-17/2: без --cores ядра
# выводятся из команды, команда получает HEAVY_SLOT_CORES (целое ≤ объявленного, ≥ 1).
# T-20261112-75: ядра по факту — подменённый /proc/stat (HEAVY_SLOT_PROCSTAT, счётчики растут в фоне) и факт CPU держателя
# (HEAVY_SLOT_CPU_STUB): простой ядер — пускает сверх пяти, до жёсткого верха HEAVY_SLOT_MAX_SLOTS; ядра заняты по факту —
# ждёт при малых заявках; держатель в разгоне (стартовал, CPU окно ещё не видит) — по заявке; большая голова не голодает
# (защита головы); --status — факт у держателя и строка ЯДРА ПО ФАКТУ. Случаи до T-75 идут с HEAVY_SLOT_CPU_FACT=0 —
# правила по заявкам (они же — запасной путь, пока окна нет) проверяются как прежде.
# T-116/доп (урок 703): удалённый платный драйвер (класс ≥ 2, порог ≤ 1 ГБ, ядер ≤ 1) — допуск по ФАКТУ свободной памяти без вычета
# заявок держателей (и при закрытой защите головы); класс 1, порог > 1 ГБ, > 1 ядра и нехватка факта — по прежнему правилу.
# T-20261124-19: лёгкий держатель (удалённый платный драйвер) слот не занимает — 8 лёгких + тяжёлая 9 ГБ → тяжёлая входит.
# T-20261125-90: голова класса ≥ 1 не обгоняется младшими (тот же класс обгоняет как прежде, правило выключается), заказ покупателя — класс 3, --status: ДРАЙВЕР С ТЯЖЁЛОЙ БРОНЬЮ.
# T-162: отсчёт ожидания головы — от прихода в очередь (не от момента, как билет стал первым): пришёл старший класс, ушёл — голова
# снова первая, окно обгона не открывается заново, мелкий за ней не обгоняет.
# Временная папка — в REMLAB_TMP на диске (T-20261107-13: в /tmp их скопилось 25); успех — удаляется, провал или
# REMLAB_KEEP_TMP=1 — остаётся, путь в конце.
set -uo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
S="$DIR/heavy-slot.sh"
. "$DIR/remlab-tmp.sh"
T=$(remlab_tmp_dir heavy-slot-selftest) || { echo "heavy-slot selftest: нет временной папки в $REMLAB_TMP"; exit 1; }
remlab_tmp_trap "$T"
# Сторож места (disk_guard) зависит от диска хозяина: при <15 ГБ свободно heavy_slot отказывает (rc 3), и самопроверка очереди зависала/краснела (T-20261124-61). Здесь проверяется очередь, не место — выключен осознанно.
export DISK_GUARD=0 HEAVY_SLOT_VOROTA=0   # Z172-n15: ворота «не на pakardev» тут выключены — проверка очереди гоняет vitest/pytest -n как стенд (сами ворота — test_pakardev_vorota.py)
export HEAVY_SLOT_DIR="$T/slot" HEAVY_SLOT_LOG="$T/heavy-slot.log" HEAVY_SLOT_MEMINFO="$T/meminfo" HEAVY_SLOT_POLL=0.1 HEAVY_SLOT_REPORT=0
# бюджет ядер — подменой, не nproc машины (T-20261111-17): в CI 2–4 ядра, и до-ядерные случаи (по 2 ядра на задачу,
# до 6 держателей) упирались бы в процессор раннера; ядерные случаи ставят свой бюджет явно
export HEAVY_SLOT_CORES_BUDGET=64
# ядра по факту (T-75) — выключены до своего блока в конце: случаи выше проверяют правила по заявкам и потолок slots(), а
# настоящий /proc/stat раннера (занят чем угодно) их решать не должен
export HEAVY_SLOT_CPU_FACT=0 HEAVY_SLOT_STATUS_CPU_S=0
unset HEAVY_SLOT_HELD HEAVY_SLOT_NOSLOT HEAVY_SLOT_PRIO HEAVY_SLOT_CORES HEAVY_SLOT_PROCSTAT HEAVY_SLOT_CPU_STUB HEAVY_SLOT_MAX_SLOTS
fails=0
ok() {
  if [ "$2" = 0 ]; then echo "  [ ok ] $1"; return; fi
  echo "  [FAIL] $1"; fails=$((fails + 1))
  # в CI — строкой-аннотацией: журнал шага без входа в GitHub не прочесть, аннотации видны публично (11.11)
  [ -n "${GITHUB_ACTIONS:-}" ] && echo "::error title=heavy-slot selftest::FAIL: $1" || true
}
yes_if() { if eval "$1"; then echo 0; else echo 1; fi; }
# подмена /proc/meminfo — подменой файла (T-80): `>` сперва обнуляет, и ожидающий под нагрузкой читал пустой файл → «нет MemAvailable»
mem() { printf 'MemTotal:       16000000 kB\nMemAvailable:   %d kB\n' "$(( $1 * 1048576 ))" > "$HEAVY_SLOT_MEMINFO.tmp" && mv -f "$HEAVY_SLOT_MEMINFO.tmp" "$HEAVY_SLOT_MEMINFO"; }
memt() { awk -v t="$1" -v a="$2" 'BEGIN{printf "MemTotal: %d kB\nMemAvailable: %d kB\n", t*1048576, a*1048576}' > "$HEAVY_SLOT_MEMINFO.tmp" && mv -f "$HEAVY_SLOT_MEMINFO.tmp" "$HEAVY_SLOT_MEMINFO"; }
until_held() { for _ in $(seq 1 50); do "$S" --status | grep -q '^ДЕРЖИТ' && return 0; sleep 0.1; done; return 1; }
until_f() { for _ in $(seq 1 200); do eval "$1" && return 0; sleep 0.05; done; return 1; }
# держатель «до флага» вместо `sleep N` (T-20261204-31): под нагрузкой проверки не укладывались в отведённые держателю секунды; держит, пока проверяющий
# не положит $T/<имя> (потолок 60 с, чтобы сломанный самотест не висел)
do_flaga() { echo "i=0; while [ ! -e $T/$1 ] && [ \$i -lt 1200 ]; do sleep 0.05; i=\$((i+1)); done"; }
holdp() { echo "echo s$1 >> $T/$2; touch $T/$2.up-$1; while [ ! -e $T/$2.go-$1 ]; do sleep 0.05; done; echo e$1 >> $T/$2"; }
mem 8

"$S" t-rc -- sh -c 'exit 7'; rc=$?
ok "rc команды пробрасывается (7)" "$(yes_if '[ $rc = 7 ]')"
"$S" t-sig -- sh -c 'kill -9 $$'; rc=$?
ok "команду убили сигналом 9 → 137, как в shell" "$(yes_if '[ $rc = 137 ]')"

"$S" a -- sh -c "echo 'start a' >> $T/order; sleep 0.6; echo 'end a' >> $T/order" &
pa=$!
"$S" b -- sh -c "echo 'start b' >> $T/order; sleep 0.6; echo 'end b' >> $T/order" &
pb=$!
wait $pa $pb
o=$(tr '\n' '|' < "$T/order")
ok "два держателя параллельно — по очереди, без наложения ($o)" \
  "$(yes_if '[ "$o" = "start a|end a|start b|end b|" ] || [ "$o" = "start b|end b|start a|end a|" ]')"

"$S" hold -- sh -c "$(do_flaga hold.go)" &
ph=$!
until_held
"$S" waiter -- true &
pw=$!
until_f '"$S" --status | grep -q "waiter · pid $pw · очередь"'
st=$("$S" --status)
ok "--status: кто держит (метка, pid, с какого времени) и кто ждёт" \
  "$(yes_if 'grep -q "^ДЕРЖИТ: hold · pid $ph · работает с " <<<"$st" && grep -q "^ЖДУТ: 1" <<<"$st" && grep -q "waiter · pid $pw · очередь" <<<"$st"')"
"$S" t-to --timeout 0.5 -- sh -c "echo ran >> $T/timeout-ran"; rc=$?
ok "--timeout: не дождался → 124, команда не запускалась" "$(yes_if '[ $rc = 124 ] && [ ! -e $T/timeout-ran ]')"
HEAVY_SLOT_HELD=$ph "$S" t-leak --timeout 0.5 -- true; rc=$?
ok "чужой HEAVY_SLOT_HELD (держатель — не предок) очередь не обходит" "$(yes_if '[ $rc = 124 ]')"
"$S" t-free --no-slot -- true; rc=$?
still=$("$S" --status | grep -q "^ДЕРЖИТ: hold · " && echo 0 || echo 1)   # прошла, пока держатель ещё держит, — значит не ждала (без секунд)
ok "--no-slot: сразу, мимо очереди, строка в журнал" \
  "$(yes_if '[ $rc = 0 ] && [ $still = 0 ] && grep -q "t-free .*БЕЗ ОЧЕРЕДИ" "$HEAVY_SLOT_LOG"')"
touch "$T/hold.go"
wait $ph $pw

"$S" outer -- "$S" inner --timeout 2 -- sh -c 'exit 3'; rc=$?
ok "вложенный вызов под слотом не ждёт сам себя (rc изнутри — 3)" \
  "$(yes_if '[ $rc = 3 ] && grep -q "inner .*вложенный вызов" "$HEAVY_SLOT_LOG"')"

# T-97: --no-slot наследуется потомками — шаги команды, пущенной мимо очереди, сами в очередь не встают (очередь при этом занята)
"$S" ns-hold -- sh -c "$(do_flaga ns.go)" &
pnh=$!
until_held
"$S" ns-outer --no-slot -- "$S" ns-mid --timeout 2 -- "$S" ns-deep --timeout 2 -- sh -c 'exit 4'; rc=$?
still=$("$S" --status | grep -q "^ДЕРЖИТ: ns-hold · " && echo 0 || echo 1)
ok "вложенные под --no-slot (два уровня) не ждут занятую очередь (rc изнутри — 4), строка «без очереди по предку»" \
  "$(yes_if '[ $rc = 4 ] && [ $still = 0 ] && grep -q "ns-mid .*без очереди по предку pid=" "$HEAVY_SLOT_LOG" && grep -q "ns-deep .*без очереди по предку pid=" "$HEAVY_SLOT_LOG"')"
HEAVY_SLOT_NOSLOT=$pnh "$S" ns-fake --timeout 0.5 -- true; rc=$?
ok "чужой HEAVY_SLOT_NOSLOT (pid — не предок) очередь не обходит" "$(yes_if '[ $rc = 124 ] && ! grep -q "ns-fake .*без очереди" "$HEAVY_SLOT_LOG"')"
HEAVY_SLOT_NOSLOT=junk "$S" ns-junk --timeout 0.5 -- true; rc=$?
ok "мусор в HEAVY_SLOT_NOSLOT — как без признака (ждёт)" "$(yes_if '[ $rc = 124 ]')"
touch "$T/ns.go"
wait $pnh
"$S" ns-outer2 --no-slot -- sh -c 'printf %s "${HEAVY_SLOT_NOSLOT:-}" > '"$T"'/ns-env'; rc=$?
ok "признак потомкам выставлен на время команды и снят после (в env обёртки снаружи его нет)" \
  "$(yes_if '[ $rc = 0 ] && [ -s $T/ns-env ] && [ -z "${HEAVY_SLOT_NOSLOT:-}" ]')"
r=$(python3 -c "
import os, sys; sys.path.insert(0, '$DIR'); import heavy_slot as H
os.environ.pop('HEAVY_SLOT_NOSLOT', None)
with H.heavy_slot('ns-py', no_slot=True) as a:
    inside = os.environ.get('HEAVY_SLOT_NOSLOT') == str(os.getpid())
    with H.heavy_slot('ns-py-in', timeout=0.5) as b:
        nested = b.get('no_slot_parent') == os.getpid()
print(int(inside and nested and 'HEAVY_SLOT_NOSLOT' not in os.environ))")
ok "питон: with heavy_slot(no_slot=True) — вложенный with без очереди, после выхода признак снят" "$(yes_if '[ "$r" = 1 ]')"

"$S" dying -- sleep 30 &
pd=$!
until_held
child=$(ps -o pid= --ppid "$pd" | tr -d ' ')
kill -9 "$pd"; wait "$pd" 2>/dev/null
st=$("$S" --status)
ok "обёртку убили, команда жива — очередь всё ещё занята, видно, кто держит" \
  "$(yes_if 'grep -q "процесса уже нет" <<<"$st" && grep -q "pid $child " <<<"$st"')"
kill -9 "$child"
sleep 0.2
"$S" after --timeout 3 -- true; rc=$?
ok "смерть держателя освобождает очередь (следующий взял)" "$(yes_if '[ $rc = 0 ] && grep -q "after .*взял" "$HEAVY_SLOT_LOG"')"

mem 1
"$S" t-mem --min-gb 2 --timeout 10 -- sh -c "echo ran > $T/mem-ran" &
pm=$!
sleep 0.6
st=$("$S" --status)
ok "порог: при 1 ГБ < 2 команда не стартует, держатель — «память»" \
  "$(yes_if '[ ! -e $T/mem-ran ] && grep -q "^ДЕРЖИТ: t-mem .* память с " <<<"$st"')"
mem 3
wait $pm; rc=$?
ok "порог: память освободилась (3 ГБ ≥ 2; одиночный — без запаса) — команда пошла; в журнале сторож (1 < запаса 1,5)" \
  "$(yes_if '[ $rc = 0 ] && [ -e $T/mem-ran ] && grep -q "t-mem .*ждёт память: сторож: свободно 1.0 ГБ < запаса 1.5" "$HEAVY_SLOT_LOG"')"
mem 8
"$S" t-lone --min-gb 7 --timeout 2 -- true; rc=$?
ok "одиночный — как до T-74, без запаса: порог 7 при свободных 8 — идёт сразу" \
  "$(yes_if '[ $rc = 0 ] && grep -q "t-lone .*взял: ждал 0" "$HEAVY_SLOT_LOG"')"
mem 2
"$S" t-lone2 --min-gb 2.5 --timeout 0.5 -- true; rc=$?
ok "одиночный: 2 < 2,5 — ждёт, в журнале «одиночный — без запаса»" \
  "$(yes_if '[ $rc = 124 ] && grep -q "t-lone2 .*ждёт память: свободно 2.0 ГБ < свой 2.5 (одиночный — без запаса)" "$HEAVY_SLOT_LOG"')"
mem 8

"$S" sh-holder -- sh -c "$(do_flaga py.go)" &
ps1=$!
until_held
out=$(python3 - "$DIR" "$T/py.go" <<'EOF'
import sys, threading, time
sys.path.insert(0, sys.argv[1])
from heavy_slot import heavy_slot, SlotTimeout
try:
    with heavy_slot('py-short', timeout=0.3):
        print('short-ran')
except SlotTimeout:
    print('short-timeout')
t = time.time()
threading.Timer(0.6, lambda: open(sys.argv[2], 'w').close()).start()   # держателя отпускаем сами, уже после отказа короткому
with heavy_slot('py-step', min_gb=2, timeout=10) as i:   # 6 + 2 + запас 1,5 > 8 — второй слот не дают, ждёт
    print('step-ran', round(time.time() - t, 1) >= 0.3, i['free_gb'] >= 2)
EOF
)
wait $ps1
ok "питон и shell — одна очередь: with heavy_slot ждёт держателя shell, таймаут — SlotTimeout" \
  "$(yes_if '[ "$out" = "short-timeout
step-ran True True" ]')"
# --- T-57/2: строгий порядок прихода (билеты), повторный захват, умерший ожидающий, уступка по памяти
# держатель — на флаге, следующий ожидающий — после билета предыдущего (T-75/2: под нагрузкой ~35 «sleep 1.5» и «через 0,3 с»
# не гарантировали ни «держатель ещё держит», ни порядок прихода — проверка падала по времени, не по правилу)
nt() { echo $(( $(ls "$HEAVY_SLOT_DIR/wait" | grep -c "^[0-9]\{8\}-") - ${nt0:-0} )); }   # новых билетов с отметки nt0
"$S" q-hold -- sh -c "while [ ! -e $T/q-go ]; do sleep 0.05; done" &
pq=$!
until_held
i=0; nt0=0; nt0=$(nt)
for w in w1 w2 w3; do i=$((i + 1)); "$S" "$w" -- sh -c "echo $w >> $T/order3" & eval "p_$w=$!"; until_f "[ \$(nt) -ge $i ]"; done
st=$("$S" --status)
touch "$T/q-go"
ok "--status: очередь по порядку прихода (1. w1, 2. w2, 3. w3)" \
  "$(yes_if 'grep -q "^ЖДУТ: 3 (по порядку прихода)" <<<"$st" && grep -q "^  1\. w1 " <<<"$st" && grep -q "^  2\. w2 " <<<"$st" && grep -q "^  3\. w3 " <<<"$st"')"
wait $pq $p_w1 $p_w2 $p_w3
o=$(tr '\n' '|' < "$T/order3")
ok "три ожидающих проходят строго по порядку прихода ($o)" "$(yes_if '[ "$o" = "w1|w2|w3|" ]')"

# --- T-20261109-31: приоритет интерактивных — класс билета (2 «Обустроить», 1 загрузка тура, 0 обычный) меняет ТОЛЬКО очередь
mem 8
gate() { echo "while [ ! -e $T/$1 ]; do sleep 0.05; done"; }
"$S" p-hold -- sh -c "$(gate p-go)" &
pph=$!
until_held
nt0=0; nt0=$(nt)
"$S" p-n1 -- sh -c "echo n1 >> $T/order-p1" & pn1=$!; until_f '[ $(nt) -ge 1 ]'     # следующий — после билета предыдущего
"$S" p-u1 --prio 1 -- sh -c "echo u1 >> $T/order-p1" & pu1=$!; until_f '[ $(nt) -ge 2 ]'
HEAVY_SLOT_PRIO=2 "$S" p-r1 -- sh -c "echo r1 >> $T/order-p1" & pr1=$!; until_f '[ $(nt) -ge 3 ]'
"$S" p-u2 --prio 1 -- sh -c "echo u2 >> $T/order-p1" & pu2=$!; until_f '[ $(nt) -ge 4 ]'
"$S" p-r2 --prio 2 -- sh -c "echo r2 >> $T/order-p1" & pr2=$!; until_f '[ $(nt) -ge 5 ]'
st=$("$S" --status)
touch "$T/p-go"
wait $pph $pn1 $pu1 $pr1 $pu2 $pr2
ok "--status: порядок выдачи — класс, потом приход (r1, r2, u1, u2, n1), класс виден" \
  "$(yes_if 'grep -q "^ЖДУТ: 5 (по порядку выдачи: приоритет, потом приход)" <<<"$st" && grep -q "^  1\. p-r1 .*приоритет 2" <<<"$st" && grep -q "^  2\. p-r2 .*приоритет 2" <<<"$st" && grep -q "^  3\. p-u1 .*приоритет 1" <<<"$st" && grep -q "^  4\. p-u2 " <<<"$st" && grep -q "^  5\. p-n1 " <<<"$st" && ! grep -q "p-n1 .*приоритет" <<<"$st"')"
o=$(tr '\n' '|' < "$T/order-p1")
ok "приоритет: «Обустроить» (2, флаг и переменная) раньше загрузки тура (1), обе раньше обычной; внутри класса — по приходу ($o)" \
  "$(yes_if '[ "$o" = "r1|r2|u1|u2|n1|" ] && grep -q "p-r1 .*взял: .*приоритет 2" "$HEAVY_SLOT_LOG" && grep -q "p-u1 .*ждёт очередь: .*приоритет 1" "$HEAVY_SLOT_LOG"')"

# приоритет не обходит порог памяти: «Обустроить» с порогом 7 при 5 ГБ берёт очередь первым и ждёт память (обычный с порогом 1
# сзади тоже не стартует: доля держателя 7 не оставляет места); память освободилась — идёт он, потом обычный
mem 5
"$S" m-hold --min-gb 4 -- sh -c "$(gate m-go)" &
pmh=$!
until_held
nt0=0; nt0=$(nt)                                   # T-75/2: следующий — после билета предыдущего, не «через 0,3 с»
"$S" m-n --min-gb 1 -- sh -c "echo n >> $T/order-p2" & pmn=$!; until_f '[ $(nt) -ge 1 ]'
"$S" m-r --min-gb 7 --prio 2 -- sh -c "echo r >> $T/order-p2" & pmr=$!; until_f '[ $(nt) -ge 2 ]'
touch "$T/m-go"
wait $pmh
until_f '"$S" --status | grep -q "^ДЕРЖИТ: m-r .* память "'; held_mem=$?
sleep 0.6
early=$([ -s "$T/order-p2" ] && echo 1 || echo 0)
mem 8
wait $pmn $pmr
o=$(tr '\n' '|' < "$T/order-p2")
ok "приоритет не обходит порог памяти: при 5 ГБ «Обустроить» (порог 7) держит очередь в ожидании памяти, никто не запущен; 8 ГБ — он, потом обычный ($o)" \
  "$(yes_if '[ $held_mem = 0 ] && [ $early = 0 ] && [ "$o" = "r|n|" ] && grep -q "m-r .*держит очередь, ждёт память" "$HEAVY_SLOT_LOG"')"

# держатель, ещё ждущий память, отдаёт слот пришедшему старшего класса сразу и встаёт со СВОИМ билетом: при 5 ГБ обычный y-h
# (порог 7) держит слот в ожидании памяти, за ним обычный y-n (порог 3); пришёл y-r (2, порог 1) — идёт сразу; дальше голова
# снова y-h (номер раньше y-n): y-n при 5 ГБ не стартует; 8 ГБ — y-h, потом y-n. Встань y-h в конец — было бы r|n|h.
# Порог y-n 3, не 1 (T-20261111-10): пока y-r держит слот 1, место рядом с ним 5 − 1 − запас 1,5 = 2,5 — y-n с порогом 1
# по праву ОБГОНА (T-79: голова y-h не проходит, хвост проходит) брал слот 2 при 5 ГБ; мигало ~1 из 4 — когда опрос y-n
# попадал в доли секунды держания y-r. 3 > 2,5 — обгона нет, проверяется только возврат y-h со своим билетом
mem 5
"$S" y-h --min-gb 7 -- sh -c "echo h >> $T/order-p4" & pyh=$!
until_f '"$S" --status | grep -q "^ДЕРЖИТ: y-h .* память "'; yh_mem=$?
nt0=0; nt0=$(nt)
"$S" y-n --min-gb 3 -- sh -c "echo n >> $T/order-p4" & pyn=$!; until_f '[ $(nt) -ge 1 ]'
"$S" y-r --min-gb 1 --prio 2 -- sh -c "echo r >> $T/order-p4" & pyr=$!
wait $pyr
sleep 0.8
early=$(tr '\n' '|' < "$T/order-p4")
until_f '"$S" --status | grep -q "^ДЕРЖИТ: y-h .* память "'; yh_back=$?
mem 8
wait $pyh $pyn
o=$(tr '\n' '|' < "$T/order-p4")
ok "держатель, ждущий память, сразу отдал слот «Обустроить» и вернулся со своим билетом впереди равных (до 8 ГБ: $early; итог $o)" \
  "$(yes_if '[ $yh_mem = 0 ] && [ $yh_back = 0 ] && [ "$early" = "r|" ] && [ "$o" = "r|h|n|" ] && grep -q "y-h .*отдал слот старшему классу: y-r .*приоритет 2.*своим билетом" "$HEAVY_SLOT_LOG"')"

# защита от голодания: ждущий дольше HEAVY_SLOT_PRIO_AGE_MIN — старший класс; приоритетный, пришедший позже, его не обгоняет
export HEAVY_SLOT_PRIO_AGE_MIN=0.0002             # 12 мс: обычный «состарился» ещё до прихода приоритетного
"$S" a-hold -- sh -c "$(gate a-go)" &
pah=$!
until_held
nt0=0; nt0=$(nt)
"$S" a-n -- sh -c "echo n >> $T/order-p3" & pan=$!; until_f '[ $(nt) -ge 1 ]'
"$S" a-r --prio 2 -- sh -c "echo r >> $T/order-p3" & par=$!; until_f '[ $(nt) -ge 2 ]'
touch "$T/a-go"
wait $pah $pan $par
unset HEAVY_SLOT_PRIO_AGE_MIN
o=$(tr '\n' '|' < "$T/order-p3")
ok "защита от голодания: обычный, ждущий дольше HEAVY_SLOT_PRIO_AGE_MIN, идёт раньше пришедшего позже приоритетного ($o)" \
  "$(yes_if '[ "$o" = "n|r|" ]')"

# T-20261110-29: резерв пробы — обычные держат ВСЕ обычные слоты (2), памяти много; задание класса 1 идёт в резерв сразу,
# обычный ждёт; без резерва (HEAVY_SLOT_PRIO_SLOTS=0) класс 1 при занятых слотах ждёт (таймаут → 124)
mem 16
export HEAVY_SLOT_SLOTS=2
"$S" v-h1 --min-gb 1 -- sh -c "$(gate v-go)" & pv1=$!
until_held
"$S" v-h2 --min-gb 1 -- sh -c "$(gate v-go)" & pv2=$!
until_f '"$S" --status | grep -q "^ДЕРЖИТ: v-h2 .* · слот 2$"'; v2_up=$?
nt0=0; nt0=$(nt)
"$S" v-n --min-gb 1 -- sh -c "echo n >> $T/order-v" & pvn=$!; until_f '[ $(nt) -ge 1 ]'
HEAVY_SLOT_PRIO_SLOTS=0 "$S" v-x --min-gb 1 --prio 1 --timeout 1 -- sh -c "echo x >> $T/order-v"; rc_x=$?
"$S" v-u --min-gb 1 --prio 1 -- sh -c "echo u >> $T/order-v" & pvu=$!
wait $pvu
early=$(tr '\n' '|' < "$T/order-v")
st=$("$S" --status)
touch "$T/v-go"
wait $pv1 $pv2 $pvn
unset HEAVY_SLOT_SLOTS
o=$(tr '\n' '|' < "$T/order-v")
ok "резерв пробы: оба обычных слота заняты — класс 1 идёт в резерв (слот 3) сразу, обычный ждёт; без резерва класс 1 ждёт (rc $rc_x) ($early → $o)" \
  "$(yes_if '[ $v2_up = 0 ] && [ $rc_x = 124 ] && [ "$early" = "u|" ] && [ "$o" = "u|n|" ] && grep -q "v-u .*взял: .*приоритет 1; слот 3" "$HEAVY_SLOT_LOG" && grep -q "^СЛОТОВ: 2 .*резерв пробы 1" <<<"$st"')"
wv() { python3 -c "import sys; sys.path.insert(0, '$DIR'); import heavy_slot as h; print(h.waiting($1))"; }
mem 8                                              # 8 < 6 + 6 + запас: дополнительные слоты не открываются, оба ждут
"$S" w-h -- sh -c "$(gate w-go)" & pwh=$!
until_held
"$S" w-n -- true & pwn=$!
"$S" w-u --prio 1 -- true & pwu=$!
until_f '[ "$(wv 0)" = 2 ]'; w_all=$?
w_cls=$(wv 1)
touch "$T/w-go"
wait $pwh $pwn $pwu
ok "waiting(1) считает только ждущих класса ≥ 1 (предохранитель воркера пробы): всех 2, класса ≥ 1 — $w_cls" \
  "$(yes_if '[ $w_all = 0 ] && [ "$w_cls" = 1 ]')"

"$S" bad-prio --prio 5 -- true 2>"$T/bad-prio.err"; rc=$?
pv() { HEAVY_SLOT_PRIO="$1" python3 -c "import sys; sys.path.insert(0, '$DIR'); from heavy_slot import prio_env; print(prio_env())"; }
ok "класс вне 0…3: --prio 5 → rc 2 с подсказкой; HEAVY_SLOT_PRIO=abc → 0, 9 → 3, -1 → 0 (T-20261125-90: 3 — заказ покупателя)" \
  "$(yes_if '[ $rc = 2 ] && grep -q "нужно 0…3" "$T/bad-prio.err" && [ "$(pv abc) $(pv 9) $(pv -1)" = "0 3 0" ]')"

# T-20261124-19/2: раньше ждущий приходил через `sleep 0.3` после старта цикла — под нагрузкой (питон стартует дольше) цикл успевал снова
# встать первым: loop0|loop1|w. Теперь первый шаг цикла держит слот, пока ждущий не встал в очередь (метка) — порядок не зависит от тайминга.
python3 - "$DIR" "$T/regrab" "$T/regrab.queued" <<'EOF' &
import os, sys, time
sys.path.insert(0, sys.argv[1])
from heavy_slot import heavy_slot
for i in range(2):                      # длинный цикл берёт слот на шаг и сразу просит снова
    with heavy_slot('loop', min_gb=1):
        open(sys.argv[2], 'a').write(f'loop{i}\n')
        if i == 0:
            t = time.time()
            while not os.path.exists(sys.argv[3]) and time.time() - t < 60:
                time.sleep(0.05)
        else:
            time.sleep(0.8)
EOF
pl=$!
until_f "[ -e $T/regrab ]"
"$S" w-regrab --min-gb 7 -- sh -c "echo w >> $T/regrab" & pw=$!   # 7 + (1 − память loop) + запас 1,5 > 8 — не вторым слотом
for _ in $(seq 1 400); do grep -q ' w-regrab pid=[0-9]* ждёт очередь' "$HEAVY_SLOT_LOG" && break; sleep 0.05; done
touch "$T/regrab.queued"
wait $pl $pw
o=$(tr '\n' '|' < "$T/regrab")
ok "отпустивший и тут же вернувшийся не обгоняет ждущего ($o)" "$(yes_if '[ "$o" = "loop0|w|loop1|" ]')"

# держатель отпускает слот только ПОСЛЕ убийства ожидающего (файл-сигнал), а не через фиксированную паузу: под нагрузкой
# старт питона ожидающих дольше 1,2 с — держатель уходил раньше, «умерший» успевал взять слот и выполниться (T-20261106-95)
"$S" d-hold -- sh -c "while [ ! -e $T/dead-killed ]; do sleep 0.05; done" &
pdh=$!
until_held
"$S" d-dead -- sh -c "echo dead >> $T/dead" &
pdd=$!
sleep 0.3
"$S" d-next --timeout 5 -- sh -c "echo next >> $T/dead" &
pdn=$!
sleep 0.2
kill -9 "$pdd"; wait "$pdd" 2>/dev/null; touch "$T/dead-killed"
wait $pdh $pdn; rc=$?
ok "умерший ожидающий выбывает сам: следующий за ним прошёл (rc $rc)" "$(yes_if '[ $rc = 0 ] && [ "$(cat $T/dead)" = next ]')"

mem 3
HEAVY_SLOT_YIELD=0.5 HEAVY_SLOT_MAX_YIELDS=1 "$S" big --min-gb 4 -- sh -c "echo big >> $T/yield" &
pbig=$!
until_held
"$S" small1 --min-gb 2 -- sh -c "echo small1 >> $T/yield" &
ps1=$!
wait $ps1
ok "уступка: большая ждёт память дольше HEAVY_SLOT_YIELD — маленькая с меньшим порогом прошла" \
  "$(yes_if '[ "$(cat $T/yield)" = small1 ] && grep -q "big .*уступил очередь: .* small1 .* встаю в конец (уступка 1 из 1)" "$HEAVY_SLOT_LOG"')"
for _ in $(seq 1 50); do "$S" --status | grep -q '^ДЕРЖИТ: big .*уступок 1' && break; sleep 0.1; done
"$S" small2 --min-gb 2 -- sh -c "echo small2 >> $T/yield" &
ps2=$!
sleep 1.5
ok "защита от голодания: после K уступок большая ждёт память, держа очередь — вторая маленькая не прошла" \
  "$(yes_if '[ "$(tr "\n" "|" < $T/yield)" = "small1|" ] && grep -q "big .*уступок 1 из 1 — дальше жду память, держа очередь" "$HEAVY_SLOT_LOG"')"
mem 5
wait $pbig $ps2
o=$(tr '\n' '|' < "$T/yield")
ok "память пришла: большая, затем вторая маленькая ($o)" "$(yes_if '[ "$o" = "small1|big|small2|" ]')"
mem 8

# --- T-57/3: ожидающий без билета (процесс старой версии: `wait/<pid>`, опрос замка раз в 1 с, билетов не знает)
cat > "$T/old_waiter.py" <<'OLDW'
import fcntl, os, sys, time
d, lab, out = os.environ['HEAVY_SLOT_DIR'], sys.argv[1], sys.argv[2]
def kv(p, x):
    t = f'{p}.tmp-{os.getpid()}'
    open(t, 'w').write(''.join(f'{k}={v}\n' for k, v in x.items()))
    os.replace(t, p)
me = dict(label=lab, pid=os.getpid(), since=int(time.time()), min_gb=6, cmd='old')
w = os.path.join(d, 'wait', str(os.getpid()))
kv(w, dict(me, stage='очередь'))
fd = os.open(os.path.join(d, 'slot.lock'), os.O_RDWR | os.O_CREAT, 0o644)
while True:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        break
    except BlockingIOError:
        open(out + '.tick', 'a').write('t\n')   # самопроверке: «только что опросил» — следующий опрос через 1 с
        time.sleep(1.0)
os.unlink(w)
kv(os.path.join(d, 'holder'), dict(me, stage='работает'))
open(out, 'a').write(lab + '\n')
time.sleep(0.2)
os.unlink(os.path.join(d, 'holder'))
OLDW
export HEAVY_SLOT_HEAD_POLL=0.005
# (двое старых между собой порядок не держат — билетов не читают; поэтому в каждом случае старый один)
# детерминированно (T-20261111-10; было sleep 1,5 / 0,3 — мигало): старый ловит замок опросом раз в 1 с, и когда его опрос
# совпадал с отпусканием o-hold, он брал слот раньше n1 (o1|n1|n2) — та самая оговорка «переходного периода» из heavy_slot.py,
# не поломка очереди. Поэтому приход — по факту (строка «ждёт очередь» / файл wait/<pid>), а o-hold отпускает сразу ПОСЛЕ
# очередного опроса старого: до следующего у n1 (опрос раз в 5 мс) целая секунда
ticks() { cat "$1" 2>/dev/null | wc -l; }
"$S" o-hold -- sh -c "$(gate o-go)" &
poh=$!
until_held
"$S" n1 -- sh -c "echo n1 >> $T/order4" & pn1=$!
until_f 'grep -q " n1 pid=[0-9]* ждёт очередь" "$HEAVY_SLOT_LOG"'
python3 "$T/old_waiter.py" o1 "$T/order4" & po1=$!
until_f "[ -e $HEAVY_SLOT_DIR/wait/$po1 ]"
"$S" n2 -- sh -c "echo n2 >> $T/order4" & pn2=$!
until_f 'grep -q " n2 pid=[0-9]* ждёт очередь" "$HEAVY_SLOT_LOG"'
st=$("$S" --status)
t0k=$(ticks "$T/order4.tick")
until_f "[ \$(ticks $T/order4.tick) -gt $t0k ]"
touch "$T/o-go"
ok "--status: пришедший без билета получил билет по времени прихода (n1, o1, n2)" \
  "$(yes_if 'grep -q "^ЖДУТ: 3 " <<<"$st" && grep -q "^  1\. n1 " <<<"$st" && grep -q "^  2\. o1 .*за старую версию" <<<"$st" && grep -q "^  3\. n2 " <<<"$st" && ! grep -q "без билета$" <<<"$st"')"
wait $poh $pn1 $po1 $pn2
o=$(tr '\n' '|' < "$T/order4")
ok "без билета не обгоняет пришедшего раньше и не голодает: строго по приходу ($o)" "$(yes_if '[ "$o" = "n1|o1|n2|" ]')"
"$S" o-hold2 -- sleep 1 &
poh=$!
until_held
python3 "$T/old_waiter.py" o0 "$T/order5" & po0=$!
until_f "[ -e $HEAVY_SLOT_DIR/wait/$po0 ]"
"$S" n3 -- sh -c "echo n3 >> $T/order5" & pn3=$!
wait $poh $po0 $pn3
o=$(tr '\n' '|' < "$T/order5")
ok "без билета, пришедший раньше, получает билет до нового и идёт первым ($o)" \
  "$(yes_if '[ "$o" = "o0|n3|" ] && [ -z "$(ls $HEAVY_SLOT_DIR/wait)" ]')"
unset HEAVY_SLOT_HEAD_POLL

pair() { pairx "$1" "$2" "--min-gb $3" "$4" "--min-gb $5"; }   # <файл> <метка1> <порог1> <метка2> <порог2>
pairx() {  # <файл> <метка1> "<ключи1>" <метка2> "<ключи2>" → порядок start/end двух задач; --status — в <файл>.st
  # детерминированно (T-80; было sleep 0,4 / 0,8 — мигало под нагрузкой): команда держит слот до своего флага «отпускай»;
  # снимок --status — когда второй стартовал или, попробовав допуск, встал ждать («ждёт очередь» пишется после первой
  # неудачной попытки; память и бюджет ядер подменены и не меняются — дальше так же); отпускаем по одному: сперва первый,
  # потом второй
  local f="$T/$1"
  # shellcheck disable=SC2086  # ключи — строкой, делим на слова намеренно
  "$S" "$2" $3 -- sh -c "$(holdp "$2" "$1")" & local p1=$!
  until_f "[ -e $f.up-$2 ]"
  # shellcheck disable=SC2086
  "$S" "$4" $5 -- sh -c "$(holdp "$4" "$1")" & local p2=$!
  until_f "[ -e $f.up-$4 ] || grep -q ' $4 pid=[0-9]* ждёт очередь' '$HEAVY_SLOT_LOG'"
  "$S" --status > "$f.st"
  touch "$f.go-$2"
  until_f "grep -qx 'e$2' '$f'"
  touch "$f.go-$4"
  wait $p1 $p2
  tr '\n' '|' < "$f"
}
mem 14
o=$(pair two c1 4 c2 4)
ok "два слота: памяти хватает (14 ≥ 4 + (4 − память c1) + запас 1,5 — 10 % от 15,3 ГБ) — второй идёт параллельно ($o)" \
  "$(yes_if '[ "$o" = "sc1|sc2|ec1|ec2|" ] && grep -q "c2 .*взял: .*слот 2: свободно 14.0 ГБ ≥ свой 4 + держатели c1 4−0.0=4.0 + запас 1.5" "$HEAVY_SLOT_LOG"')"
ok "--status: оба держателя (второй — «слот 2») и число слотов" \
  "$(yes_if 'grep -q "^ДЕРЖИТ: c1 · pid .* работает с " "$T/two.st" && grep -q "^ДЕРЖИТ: c2 · pid .* работает с .* · слот 2$" "$T/two.st" && grep -q "^СЛОТОВ: 5 .*запас 1.5 ГБ" "$T/two.st" && ! grep -q "^СВОБОДНО" "$T/two.st"')"
mem 8
o=$(pair short c3 4 c4 4)
ok "два слота: памяти мало (8 < 4 + 4 + 1,5) — строго по одному ($o)" "$(yes_if '[ "$o" = "sc3|ec3|sc4|ec4|" ]')"
memt 40 11
o=$(pair res c5 4 c6 4)
ok "запас не меньше 10 % памяти: при 40 ГБ запас 4 — 11 < 4 + 4 + 4, по одному (при 5 % пошли бы вдвоём) ($o)" \
  "$(yes_if '[ "$o" = "sc5|ec5|sc6|ec6|" ] && grep -q "^СЛОТОВ: 5 .*запас 4.0 ГБ" "$T/res.st"')"
mem 14
o=$(HEAVY_SLOT_SLOTS=1; export HEAVY_SLOT_SLOTS; pair one c7 4 c8 4)
ok "HEAVY_SLOT_SLOTS=1: по одному даже при лишней памяти, --status без строки слотов ($o)" \
  "$(yes_if '[ "$o" = "sc7|ec7|sc8|ec8|" ] && ! grep -q "СЛОТОВ\|слот 2" "$T/one.st" && [ $(grep -c "^ДЕРЖИТ" "$T/one.st") = 1 ]')"

# детерминированно (T-75; было sleep 0,5 / 0,3 — под нагрузкой f2 стартовал после конца f1, мигало sf1|ef1|sf2|…): держат до
# флага; f1 отпускает, когда f3 встал в очередь; f2 — когда f3 в слоте 1 ждёт память на обоих
"$S" f1 --min-gb 4 -- sh -c "$(holdp f1 free1)" & pf1=$!
until_f "[ -e $T/free1.up-f1 ]"
"$S" f2 --min-gb 4 -- sh -c "$(holdp f2 free1)" & pf2=$!
until_f "[ -e $T/free1.up-f2 ]"
"$S" f3 --min-gb 10 -- sh -c "echo sf3 >> $T/free1" & pf3=$!
until_f 'grep -q " f3 pid=[0-9]* ждёт очередь" "$HEAVY_SLOT_LOG"'
touch "$T/free1.go-f1"
until_f 'grep -q "f3 .*держит очередь, ждёт память" "$HEAVY_SLOT_LOG"'
touch "$T/free1.go-f2"
wait $pf1 $pf2 $pf3
o=$(tr '\n' '|' < "$T/free1")
ok "первый слот освободился при идущем втором — следующий ждёт память на обоих (14 < 10 + 4 + 1,5), идёт после ($o)" \
  "$(yes_if '[ "$o" = "sf1|sf2|ef1|ef2|sf3|" ] && grep -q "f3 .*ждёт память: свободно 14.0 ГБ < свой 10 + держатели f2 4−0.0=4.0 + запас 1.5" "$HEAVY_SLOT_LOG"')"
mem 8

# --- T-74: допуск без двойного счёта, три слота, порог по замеру, сторож, замер пика, долгое держание, --stats
export HEAVY_SLOT_MEM_STUB="$T/memstub"
: > "$HEAVY_SLOT_MEM_STUB"
mem 8
echo "dc-h 5" >> "$HEAVY_SLOT_MEM_STUB"           # держатель уже занял 5 из своих 6 — они уже вычтены из свободных 8
o=$(pair dbl dc-h 6 dc-x 4)
ok "без двойного счёта: держатель 6 ГБ уже взял 5 → 8 ≥ (6 − 5) + 4 + 1,5 — второй идёт параллельно ($o)" \
  "$(yes_if '[ "$o" = "sdc-h|sdc-x|edc-h|edc-x|" ] && grep -q "dc-x .*взял: .*слот 2: свободно 8.0 ГБ ≥ свой 4 + держатели dc-h 6−5.0=1.0 + запас 1.5" "$HEAVY_SLOT_LOG"')"
echo "dc-h2 1" >> "$HEAVY_SLOT_MEM_STUB"          # взял только 1 из 6 — ещё 5 может взять: 5 + 4 + 1,5 > 8
o=$(pair dbl2 dc-h2 6 dc-y 4)
ok "без двойного счёта, обратная сторона: держатель взял 1 из 6 — 8 < 5 + 4 + 1,5, по одному ($o)" "$(yes_if '[ "$o" = "sdc-h2|edc-h2|sdc-y|edc-y|" ]')"

mem 14
printf 's3-a 3.5\ns3-b 3.5\ns3-c 3.5\ns3-d 3.5\ns3-e 3.5\n' >> "$HEAVY_SLOT_MEM_STUB"
# детерминированно (T-74/3: на занятой машине снимок по sleep мигал): каждая команда ставит флаг «стартовала» и держит слот,
# пока нет флага «отпускай»; снимок --status — когда пятеро стартовали и шестой стоит первым в очереди.
# Слотов по умолчанию 5 (владелец 11.11, T-20261111-07; было 3 — T-74)
hold3() { echo "echo s$1 >> $T/$2; touch $T/up-$2-$1; while [ ! -e $T/go-$2 ]; do sleep 0.05; done; echo e$1 >> $T/$2"; }
for x in a b c d e f; do
  "$S" "s3-$x" --min-gb 4 -- sh -c "$(hold3 $x three)" & eval "p3_$x=$!"
  [ $x = f ] || until_f "[ -e $T/up-three-$x ]"
done
until_f '"$S" --status | grep -q "^  1\. s3-f "'
"$S" --status > "$T/three.st"
f_early=$([ -e "$T/up-three-f" ] && echo 1 || echo 0)
touch "$T/go-three"
wait $p3_a $p3_b $p3_c $p3_d $p3_e $p3_f
o=$(tr '\n' '|' < "$T/three")
ok "пять слотов (по умолчанию): 14 ≥ 4 × 0,5 + 4 + 1,5 — пятеро параллельно, шестой ждёт слот ($o)" \
  "$(yes_if '[ $f_early = 0 ] && [[ "$o" =~ ^sa\|sb\|sc\|sd\|se\|(e[abcde]\|)+sf\| ]] && [ $(grep -c "^ДЕРЖИТ" "$T/three.st") = 5 ] && grep -q "^ДЕРЖИТ: s3-e .* · слот 5$" "$T/three.st" && grep -q "^  1\. s3-f " "$T/three.st"')"
export HEAVY_SLOT_SLOTS=2
for x in a b c; do
  "$S" "s3-$x" --min-gb 4 -- sh -c "$(hold3 $x two3)" & eval "q_$x=$!"
  [ $x = c ] || until_f "[ -e $T/up-two3-$x ]"
done
until_f '"$S" --status | grep -q "^  1\. s3-c "'
c_early=$([ -e "$T/up-two3-c" ] && echo 1 || echo 0)
touch "$T/go-two3"
wait $q_a $q_b $q_c
unset HEAVY_SLOT_SLOTS
o=$(tr '\n' '|' < "$T/two3")
ok "HEAVY_SLOT_SLOTS=2: та же память — третий ждёт, пока не отпустит первый ($o)" "$(yes_if '[ $c_early = 0 ] && [[ "$o" =~ ^sa\|sb\|(e[ab]\|)+sc\| ]]')"

mem 3
"$S" m-old --min-gb 6 --timeout 1 -- true; rc=$?
ok "без замеров — объявленный порог: 3 < 6, не дождался (124)" "$(yes_if '[ $rc = 124 ]')"
P="$HEAVY_SLOT_DIR/peaks.tsv"
# T-91: порог по замеру — с 1 засчитанного замера; множитель 2 при 1–2 замерах, 1,5 при 3+
printf '2026-11-06 10:00:00\tparity\tparity-x\t0.3\t0.3\t100.0\t6\t6\n' >> "$P"
"$S" parity-a --min-gb 6 --timeout 3 -- true; rc=$?
ok "один замер parity (пик 0,3) → порог min(6, 2 × 0,3) = 0,6: 3 ≥ 0,6 — пошла" \
  "$(yes_if '[ $rc = 0 ] && grep -q "parity-a .*порог по замеру: объявлен 6, тип parity, замеров 1, наибольший пик 0.30 ГБ × 2 → 0.60" "$HEAVY_SLOT_LOG"')"
printf '2026-11-06 10:00:00\tparity\tparity-x\t0.5\t0.5\t100.0\t6\t6\n' >> "$P"
printf '2026-11-06 10:00:00\tparity\tparity-y\t0.4\t0.4\t5.0\t6\t6\n' >> "$P"   # держал 5 с < 30 — не засчитан
"$S" parity-b --min-gb 6 --timeout 3 -- true; rc=$?
ok "два замера (короткое держание < 30 с не в счёт) → 2 × 0,5 = 1,0" \
  "$(yes_if '[ $rc = 0 ] && grep -q "parity-b .*порог по замеру: объявлен 6, тип parity, замеров 2, наибольший пик 0.50 ГБ × 2 → 1.00" "$HEAVY_SLOT_LOG"')"
printf '2026-11-06 10:00:00\tparity\tparity-z\t0.4\t0.4\t200.0\t6\t6\n' >> "$P"
"$S" parity-c --min-gb 6 --timeout 3 -- true; rc=$?
ok "три замера parity, пик 0,5 → множитель 1,5: порог min(6, 0,75): 3 ≥ 0,75 — пошла" \
  "$(yes_if '[ $rc = 0 ] && grep -q "parity-c .*порог по замеру: объявлен 6, тип parity, замеров 3, наибольший пик 0.50 ГБ × 1.5 → 0.75" "$HEAVY_SLOT_LOG"')"
# множитель решает допуск: gates, пик 1,0 — при 2 замерах порог 2,0 (> 1,8 свободных — 124), при 3 — 1,5 (пошла)
memt 15.26 1.8                                     # запас — 10 % от 15,26 = 1,53 < 1,8: сторож пускает
for v in 0.6 1.0; do printf '2026-11-06 10:00:00\tgates\tt9-gates\t%s\t%s\t100.0\t3\t3\n' $v $v >> "$P"; done
"$S" t91-gates --min-gb 3 --timeout 1 -- true; rc=$?
ok "два замера gates (пик 1,0) → 2 × 1,0 = 2,0 > 1,8 свободных — не дождался (124)" \
  "$(yes_if '[ $rc = 124 ] && grep -q "t91-gates .*замеров 2, наибольший пик 1.00 ГБ × 2 → 2.00" "$HEAVY_SLOT_LOG"')"
printf '2026-11-06 10:00:00\tgates\tt9-gates\t0.9\t0.9\t100.0\t3\t3\n' >> "$P"
HEAVY_SLOT_LOG="$T/gates-b.log" "$S" t91-gates --min-gb 3 --timeout 3 -- true; rc=$?
ok "третий замер gates → 1,5 × 1,0 = 1,5 ≤ 1,8 — пошла" \
  "$(yes_if '[ $rc = 0 ] && grep -q "t91-gates .*замеров 3, наибольший пик 1.00 ГБ × 1.5 → 1.50" "$T/gates-b.log"')"
ok "eff_threshold напрямую: 0 замеров — объявленный; 1 → ×2; 2 → ×2; 3+ → ×1,5; пол 0,5; не выше объявленного" \
  "$(yes_if '[ "$(python3 -c "
import sys; sys.path.insert(0, \"$DIR\"); import heavy_slot as H
r = lambda *p: [dict(type=\"t\", peak_gb=x, hold_s=100.0) for x in p]
print(*[round(H.eff_threshold(\"\", \"t\", 6, x)[0], 2) for x in (r(), r(1), r(1, 1.2), r(1, 1.2, 0.8), r(0.1), r(5))], *[H.eff_mult(n) for n in (0, 1, 2, 3, 10)])
")" = "6 2.0 2.4 1.8 0.5 6 0.0 2.0 2.0 1.5 1.5" ]')"
mem 8
echo "parity-h 0.2" >> "$HEAVY_SLOT_MEM_STUB"
o=$(pair eff parity-h 6 e-x 5.5)
ok "доля держателя — по ЕГО эффективному порогу: 8 ≥ (0,75 − 0,2) + 5,5 + 1,5 — параллельно; --status: «по замеру 0.75» ($o)" \
  "$(yes_if '[ "$o" = "sparity-h|se-x|eparity-h|ee-x|" ] && grep -q "^ДЕРЖИТ: parity-h .*порог 6.0 ГБ (по замеру 0.75)" "$T/eff.st"')"
# T-91: превышение — держатель взял больше своего порога по замеру; без защиты его доля 0 (память уже вычтена) — пустили бы
echo "parity-ov 2" >> "$HEAVY_SLOT_MEM_STUB"
o=$(pair ovr parity-ov 6 ov-x 4)
ok "превышение: parity (порог по замеру 0,75) взял 2 → доля max(6, 2) − 2 = 4: 8 < 4 + 4 + 1,5 — по одному (без защиты 0 + 4 + 1,5 ≤ 8 — пустили бы) ($o)" \
  "$(yes_if '[ "$o" = "sparity-ov|eparity-ov|sov-x|eov-x|" ] && grep -q "держатели могут взять ещё 4.0 ГБ" "$T/ovr.st" && grep -q "parity-ov .*WARN: превысил свой порог 0.75 ГБ (пик 2.00)" "$HEAVY_SLOT_LOG"')"
# пик прогона выше, чем память сейчас (память скачет): доля — от пика, который замер записал в запись держателя
echo "parity-pk 2" >> "$HEAVY_SLOT_MEM_STUB"
"$S" parity-pk --min-gb 6 -- sh -c "$(holdp parity-pk pk)" & ppk=$!
until_f "[ -e $T/pk.up-parity-pk ]"
until_f 'grep -q "^peak_gb=2" "$HEAVY_SLOT_DIR/holder"'; pk_w=$?
echo "parity-pk 0.3" >> "$HEAVY_SLOT_MEM_STUB"     # сейчас 0,3 — по старому правилу доля 0,75 − 0,3 = 0,45, пустили бы 4
"$S" pk-x --min-gb 4 -- sh -c "$(holdp pk-x pk)" & ppx=$!
until_f "[ -e $T/pk.up-pk-x ] || grep -q ' pk-x pid=[0-9]* ждёт очередь' '$HEAVY_SLOT_LOG'"
"$S" --status > "$T/pk.st"
touch "$T/pk.go-parity-pk"; until_f "grep -qx 'eparity-pk' '$T/pk'"; touch "$T/pk.go-pk-x"
wait $ppk $ppx
o=$(tr '\n' '|' < "$T/pk")
ok "превышение по пику: пик прогона 2 записан, сейчас 0,3 → доля max(6, 2) − 0,3 = 5,7 — по одному; --status: «превысил порог: пик 2.00» ($o)" \
  "$(yes_if '[ $pk_w = 0 ] && [ "$o" = "sparity-pk|eparity-pk|spk-x|epk-x|" ] && grep -q "держатели могут взять ещё 5.7 ГБ" "$T/pk.st" && grep -q "^ДЕРЖИТ: parity-pk .*(по замеру 0.75) · превысил порог: пик 2.00 ГБ — доля по факту" "$T/pk.st"')"
for v in 0.01 0.02 0.01; do printf '2026-11-06 10:00:00\tcutout\tt9-cutout\t%s\t%s\t100.0\t4\t4\n' $v $v >> "$P"; done
"$S" cutout-f --min-gb 4 -- true
ok "пол порога по замеру 0,5 ГБ (дерево не видит память контейнеров)" "$(yes_if 'grep -q "cutout-f .*порог по замеру: .* → 0.50" "$HEAVY_SLOT_LOG"')"

# --- T-20261124-14: ПЕРЕБОР — держатель заявил мало, взял много (≥ factor × заявки из rules/heavy-slot.json): предупреждение держателю (stderr) и в журнал с рекомендацией --min-gb,
# строка в --status, итог в «отпустил»; мелочь и порог из конфига — без шума
mem 8
export HEAVY_SLOT_SAMPLE=0.1
overrun_case() {  # <метка> <заявка> <GБ по заглушке> <файл> → ждёт ~1 с замеров, снимает --status, отпускает; stderr держателя — <файл>.err
  echo "$1 $3" >> "$HEAVY_SLOT_MEM_STUB"
  "$S" "$1" --min-gb "$2" -- sh -c "$(holdp "$1" "$4")" 2> "$T/$4.err" & local pp=$!
  until_f "[ -e $T/$4.up-$1 ]"
  sleep 1
  "$S" --status > "$T/$4.st"
  touch "$T/$4.go-$1"; wait $pp
}
overrun_case ov14-h 3 7 ov14
ok "ПЕРЕБОР: заявил 3, взял 7 (×2,3 ≥ 2) — журнал с рекомендацией --min-gb 8,5; stderr держателя; --status: строка ПЕРЕБОР; «отпустил»: итог" \
  "$(yes_if 'grep -q "ov14-h .*WARN: ПЕРЕБОР ×2.3: заявил 3 ГБ, дерево взяло 7.0 ГБ (порог ×2 — rules/heavy-slot.json); .*рекомендую --min-gb 8.5" "$HEAVY_SLOT_LOG" && grep -q "^heavy-slot: ov14-h: ПЕРЕБОР ×2.3: заявил 3 ГБ" "$T/ov14.err" && grep -q "^  ПЕРЕБОР ×2.3: заявил 3 ГБ, пик 7.0 ГБ — рекомендую --min-gb 8.5" "$T/ov14.st" && grep -q "ov14-h .*отпустил: .*; ПЕРЕБОР ×2.3 (заявил 3, пик 7.0) — в следующий раз --min-gb 8.5" "$HEAVY_SLOT_LOG" && [ "$(grep -c "ov14-h .*WARN: ПЕРЕБОР" "$HEAVY_SLOT_LOG")" = 1 ]')"
overrun_case ov14-n 3 5.9 ov14n
ok "ПЕРЕБОР: заявил 3, взял 5,9 (×1,97 < 2) — тихо: ни журнала, ни stderr, ни строки в --status" \
  "$(yes_if '! grep -q "ov14-n .*ПЕРЕБОР" "$HEAVY_SLOT_LOG" && ! grep -q ПЕРЕБОР "$T/ov14n.err" "$T/ov14n.st"')"
overrun_case ov14-s 0.3 1.2 ov14s
ok "ПЕРЕБОР: мелочь (заявил 0,3, взял 1,2: ×4, но сверх заявки 0,9 < 1 ГБ) — тихо" "$(yes_if '! grep -q "ov14-s .*ПЕРЕБОР" "$HEAVY_SLOT_LOG" && ! grep -q ПЕРЕБОР "$T/ov14s.st"')"
printf '{"overrun": {"factor": 4}}' > "$T/rules14.json"
HEAVY_SLOT_RULES="$T/rules14.json" overrun_case ov14-c 3 7 ov14c
ok "ПЕРЕБОР: порог из конфига (factor 4 вместо 2): взял 7 при заявке 3 (×2,3) — тихо" "$(yes_if '! grep -q "ov14-c .*ПЕРЕБОР" "$HEAVY_SLOT_LOG" && ! grep -q ПЕРЕБОР "$T/ov14c.st"')"
HEAVY_SLOT_OVERRUN_X=0 overrun_case ov14-o 3 7 ov14o
ok "ПЕРЕБОР: HEAVY_SLOT_OVERRUN_X=0 выключает сторож" "$(yes_if '! grep -q "ov14-o .*ПЕРЕБОР" "$HEAVY_SLOT_LOG" && ! grep -q ПЕРЕБОР "$T/ov14o.st"')"
ok "ПЕРЕБОР: overrun_of(3, 12.7) → ×4,2, рекомендация 15; (3, 5.9) → нет; (0, 1.2) → ×2,4 / 1,5; без файла правил — умолчания" \
  "$(yes_if '[ "$(HEAVY_SLOT_RULES=$T/нет.json python3 -c "
import sys; sys.path.insert(0, \"$DIR\"); import heavy_slot as H
a = H.overrun_of(3, 12.7); b = H.overrun_of(3, 5.9); c = H.overrun_of(0, 1.2)
print(round(a[0], 1), a[1], b, round(c[0], 1), c[1], H.overrun_cfg()[\"factor\"])
")" = "4.2 15.0 None 2.4 1.5 2.0" ]')"
unset HEAVY_SLOT_SAMPLE

mem 8
"$S" g-run --min-gb 2 -- sh -c "sleep 0.8; echo done >> $T/guard" & pg=$!
until_held
mem 1
"$S" g-new --min-gb 0 --timeout 1 -- sh -c "echo new >> $T/guard"; rc=$?
wait $pg; rcg=$?
ok "сторож: свободно 1 < запаса 1,5 — новый (даже с порогом 0) не пущен, идущий доработал" \
  "$(yes_if '[ $rc = 124 ] && [ $rcg = 0 ] && [ "$(cat $T/guard)" = done ] && grep -q "g-new .*сторож: свободно 1.0 ГБ < запаса 1.5" "$HEAVY_SLOT_LOG"')"
"$S" g-lone --min-gb 0.5 --timeout 0.5 -- true; rc=$?
ok "сторож и для одиночного: 1 ≥ порога 0,5, но < запаса 1,5 — не пущен" "$(yes_if '[ $rc = 124 ] && grep -q "g-lone .*сторож" "$HEAVY_SLOT_LOG"')"
mem 8

# --- T-79: обгон головы (backfill) и защита головы от голодания; детерминированно — флаги «стартовал»/«отпускай», без sleep
mem 7
echo "bf-h 2" >> "$HEAVY_SLOT_MEM_STUB"          # держатель 4 ГБ уже взял 2: место следующим 7 − (4 − 2) − 1,5 = 3,5
bf_case() {   # <имя>: bf-h (порог 4) держит до флага go-<имя>; голова <имя>-a (6) встала первой; хвост <имя>-b (2) — за ней
  local f=$1 h=${2:-$1-a}; shift; [ $# -gt 0 ] && shift       # h — метка головы, остальное — её ключи
  "$S" bf-h --min-gb 4 -- sh -c "$(hold3 h "$f")" & eval "pbh_$f=$!"
  until_f "[ -e $T/up-$f-h ]"
  "$S" "$h" --min-gb 6 "$@" -- sh -c "echo sa >> $T/$f" & eval "pba_$f=$!"
  until_f '"$S" --status | grep -q "^  1\. '"$h"' "'
  "$S" "$f-b" --min-gb 2 -- sh -c "$(hold3 b "$f")" & eval "pbb_$f=$!"
}
bf_case bfo
until_f "[ -e $T/up-bfo-b ]"; tail_up=$?
"$S" --status > "$T/bfo.st"
a_early=$(grep -q '^sa$' "$T/bfo" && echo 1 || echo 0)
touch "$T/go-bfo"
wait $pbh_bfo $pba_bfo $pbb_bfo
o=$(tr '\n' '|' < "$T/bfo")
ok "обгон: голова 6 не проходит (7 < 2 + 6 + 1,5), хвост 2 проходит (место 3,5) — идёт при держателе, голова после ($o)" \
  "$(yes_if '[ $tail_up = 0 ] && [ $a_early = 0 ] && [[ "$o" =~ ^sh\|sb\|e[hb]\|e[hb]\|sa\|$ ]] && grep -q "bfo-b .*взял: .*слот 2: обогнал голову bfo-a (порог 6 не проходит: место 3.5 ГБ" "$HEAVY_SLOT_LOG"')"
ok "--status: у обогнавшего «обогнал голову», строка «ОБГОН: открыт»" \
  "$(yes_if 'grep -q "^ДЕРЖИТ: bfo-b · .* · обогнал голову bfo-a · слот 2$" "$T/bfo.st" && grep -q "^ОБГОН: открыт — голова bfo-a ждёт 0 мин из 20" "$T/bfo.st"')"
export HEAVY_SLOT_BACKFILL_MIN=0.0002             # 12 мс: голова ждёт дольше ещё до прихода хвоста
bf_case bfc
until_f 'grep -q "bfc-b .*обгон закрыт: голова bfc-a ждёт" "$HEAVY_SLOT_LOG"'; closed=$?
"$S" --status > "$T/bfc.st"
b_early=$([ -e "$T/up-bfc-b" ] && echo 1 || echo 0)
touch "$T/go-bfc"
wait $pbh_bfc $pba_bfc $pbb_bfc
unset HEAVY_SLOT_BACKFILL_MIN
o=$(tr '\n' '|' < "$T/bfc")
ok "защита головы: голова ждёт дольше HEAVY_SLOT_BACKFILL_MIN — хвост не обгоняет, идёт после неё ($o)" \
  "$(yes_if '[ $closed = 0 ] && [ $b_early = 0 ] && [ "$o" = "sh|eh|sa|sb|eb|" ] && grep -q "^ОБГОН: обгон закрыт: голова bfc-a ждёт 0 мин (≥ 0.0002)" "$T/bfc.st" && ! grep -q "обогнал голову" "$T/bfc.st"')"
# T-20261204-28: фоновая голова (тип из rules → background, здесь настоящий warm-prep) ждёт дольше предела — обгон открыт, хотя держатель свежий («пройдёт в окно»);
# предел не вышел — закрыт, как у всех; заказ покупателя (photo-render, класс 3) при тех же настройках по-прежнему не обгоняется
export HEAVY_SLOT_BACKFILL_MIN=0.0002 HEAVY_SLOT_BG_CLOSE_MAX_MIN=0.0002
bf_case bgo warm-prep
until_f "[ -e $T/up-bgo-b ]"; tail_up=$?
"$S" --status > "$T/bgo.st"
a_early=$(grep -q '^sa$' "$T/bgo" && echo 1 || echo 0)
touch "$T/go-bgo"
wait $pbh_bgo $pba_bgo $pbb_bgo
o=$(tr '\n' '|' < "$T/bgo")
ok "фоновая голова (warm-prep) ждёт дольше предела — хвост идёт мимо при держателе, голова после ($o); в журнале и в --status «открыт, хотя»" \
  "$(yes_if '[ $tail_up = 0 ] && [ $a_early = 0 ] && [[ "$o" =~ ^sh\|sb\|e[hb]\|e[hb]\|sa\|$ ]] && grep -q "bgo-b .*обгон открыт, хотя голова warm-prep ждёт.*фоновая задача" "$HEAVY_SLOT_LOG" && grep -q "^ОБГОН: открыт, хотя голова warm-prep ждёт.*фоновая задача" "$T/bgo.st"')"
export HEAVY_SLOT_BG_CLOSE_MAX_MIN=600
bf_case bgc warm-prep
until_f 'grep -q "bgc-b .*обгон закрыт: голова warm-prep ждёт" "$HEAVY_SLOT_LOG"'; closed=$?
b_early=$([ -e "$T/up-bgc-b" ] && echo 1 || echo 0)
touch "$T/go-bgc"
wait $pbh_bgc $pba_bgc $pbb_bgc
o=$(tr '\n' '|' < "$T/bgc")
ok "фоновая голова в пределах своего срока защищена как все: хвост не обгоняет ($o)" \
  "$(yes_if '[ $closed = 0 ] && [ $b_early = 0 ] && [ "$o" = "sh|eh|sa|sb|eb|" ]')"
export HEAVY_SLOT_BG_CLOSE_MAX_MIN=0.0002
bf_case bgp photo-render-0abc1234 --prio 3
until_f 'grep -q "bgp-b .*не обгоняю голову photo-render-0abc1234" "$HEAVY_SLOT_LOG"'; held=$?
"$S" --status > "$T/bgp.st"
b_early=$([ -e "$T/up-bgp-b" ] && echo 1 || echo 0)
touch "$T/go-bgp"
wait $pbh_bgp $pba_bgp $pbb_bgp
unset HEAVY_SLOT_BACKFILL_MIN HEAVY_SLOT_BG_CLOSE_MAX_MIN
o=$(tr '\n' '|' < "$T/bgp")
ok "заказ покупателя не стал хуже: photo-render класса 3 не фоновый — младший не обгоняет, заказ идёт первым ($o)" \
  "$(yes_if '[ $held = 0 ] && [ $b_early = 0 ] && [ "$o" = "sh|eh|sa|sb|eb|" ] && grep -q "^ГОЛОВА СТАРШЕГО КЛАССА: photo-render-0abc1234 (класс 3)" "$T/bgp.st"')"
"$S" bf-solo --min-gb 6 -- true; rc=$?
ok "одиночный — как раньше: 7 ≥ 6 сразу, без обгона" \
  "$(yes_if '[ $rc = 0 ] && grep -q "bf-solo .*взял: ждал 0" "$HEAVY_SLOT_LOG" && ! grep -q "bf-solo .*обг" "$HEAVY_SLOT_LOG"')"

# T-20261204-39: фон (warm-prep из rules → background), который только ЖДЁТ память, не бронирует против других свой порог (04.12: 8 ГБ при факте 0,05
# держали 10 задач); стартует он по-прежнему только при полном пороге и, стартовав, считается по полному; не фон и фон в пределах своего срока — как прежде
mem 5
bm_wait() {   # <имя> <метка>: ждущий (порог 8, свободно 5) держит слот 1 в ожидании памяти; стартовав, держит до флага <имя>.go-w
  "$S" "$2" --min-gb 8 --timeout 60 -- sh -c "$(holdp w "$1")" & pw_bm=$!
  until_f "\"\$S\" --status | grep -q \"^ДЕРЖИТ: $2 · .* · память\""
}
bm_wait bm1 warm-prep
"$S" bm1-small --min-gb 1 --timeout 60 -- sh -c "$(holdp small bm1)" & ps_bm=$!
until_f "[ -e $T/bm1.up-small ]"; small_up=$?
"$S" --status > "$T/bm1.st"
w_early=$([ -e "$T/bm1.up-w" ] && echo 1 || echo 0)
ok "фон ждёт память: малый идёт рядом (свободно 5, порог фона 8), --status говорит про запас вместо порога" \
  "$(yes_if '[ $small_up = 0 ] && [ $w_early = 0 ] && grep -q "ФОН ЖДЁТ ПАМЯТЬ: другим считается только запас 0.5 ГБ вместо порога 8" "$T/bm1.st"')"
mem 9                                          # фону мало: 8 + доля малого + запас > 9 — честный порог на старте
sleep 1
w_early=$([ -e "$T/bm1.up-w" ] && echo 1 || echo 0)
touch "$T/bm1.go-small"
until_f "[ -e $T/bm1.up-w ]"; w_up=$?
"$S" bm1-after --min-gb 2 --timeout 1 -- true; rc=$?       # фон уже работает — его порог 8 снова в счёте: 8 + 2 + запас > 9
ok "фон стартует только при полном пороге, а стартовав — считается по полному (новый на 2 ГБ не идёт, rc=$rc)" \
  "$(yes_if '[ $w_early = 0 ] && [ $w_up = 0 ] && [ $rc = 124 ]')"
touch "$T/bm1.go-w"
wait $pw_bm $ps_bm
mem 5
bm_wait bm2 warm-prep
HEAVY_SLOT_BG_CLOSE_MAX_MIN=600 "$S" bm2-small --min-gb 1 --timeout 1.5 -- true; rc2=$?
mem 9; touch "$T/bm2.go-w"; wait $pw_bm
mem 5
bm_wait bm3 render-x
"$S" bm3-small --min-gb 1 --timeout 1.5 -- true; rc3=$?
mem 9; touch "$T/bm3.go-w"; wait $pw_bm
ok "контроль: фон в пределах своего срока (rc=$rc2) и не фон (rc=$rc3) держат порог как прежде" "$(yes_if '[ $rc2 = 124 ] && [ $rc3 = 124 ]')"
# перед стартом фон бронирует порог снова (claim) и проверяет ещё раз; не прошёл — снимает заявку и ждёт дальше
out=$(python3 -c '
import os, sys, time
sys.path.insert(0, sys.argv[1])
import heavy_slot as HS
now = time.time()
h = {"stage": "память", "label": "warm-prep", "since": str(int(now) - 5), "min_gb": "8"}
r = [HS.bg_released(h, now), HS.bg_released(dict(h, claim="1"), now), HS.bg_released(dict(h, stage="работает"), now), HS.bg_released(dict(h, label="render-x"), now)]
os.environ["HEAVY_SLOT_BG_CLOSE_MAX_MIN"] = "600"
r.append(HS.bg_released(h, now))
del os.environ["HEAVY_SLOT_BG_CLOSE_MAX_MIN"]
seen, real = [], HS._need
def need(d, k, own, n, cores=2, prio=0):
    seen.append(str((HS._read_kv(HS._holder_file(d, 1)) or {}).get("claim") or 0))
    if len(seen) == 2:
        return False, "проверка: память забрали", 0.0, "память"
    return real(d, k, own, n, cores, prio)
HS._need = need
with HS.heavy_slot("warm-prep", min_gb=0.1, poll=0.05, timeout=20):
    pass
print("".join("1" if x else "0" for x in r), "".join(seen))
' "$DIR")
ok "bg_released: только ждущий фон без заявки; на старте — заявка и повторная проверка ($out)" "$(yes_if '[ "$out" = "10000 0101" ]')"
mem 8

# --- T-20261125-74 (А): доля долгого держателя — по живому пику, а не по заявке (25.11: 4 шарда по 3 ГБ держали 0,3–0,65, «бронь» 10,7 ГБ держала голову 47 мин)
mem 6
export HEAVY_SLOT_SAMPLE=0.1
printf 'al0-h 0.3\nal-h 0.3\n' >> "$HEAVY_SLOT_MEM_STUB"
# контроль: сторож выключен (min_s 0) — держатель 3 ГБ при факте 0,3: доля 2,7 → 4 + 2,7 + 1,5 > 6, второй НЕ идёт
"$S" al0-h --min-gb 3 -- sh -c "$(hold3 h al0)" & pal0=$!
until_f "[ -e $T/up-al0-h ]"
HEAVY_SLOT_LIVE_MIN_S=0 "$S" al0-x --min-gb 4 --timeout 30 -- sh -c "echo sx >> $T/al0x" & pal0x=$!
sleep 2
x_early0=$([ -e "$T/al0x" ] && echo 1 || echo 0)
touch "$T/go-al0"
wait $pal0 $pal0x
ok "без живого пика (min_s 0): заявка 3 при факте 0,3 держит «бронь» — второй (4) не идёт, пока держатель не ушёл" "$(yes_if '[ $x_early0 = 0 ] && [ -e $T/al0x ]')"
# А: держатель держит ≥ min_s (1 с) — его доля max(2 × 0,3, 0,5) − 0,3 = 0,3, и 4 + 0,3 + 1,5 ≤ 6 — второй идёт при держателе
"$S" al-h --min-gb 3 -- sh -c "$(hold3 h al)" & pal=$!
until_f "[ -e $T/up-al-h ]"
HEAVY_SLOT_LIVE_MIN_S=1 "$S" al-x --min-gb 4 --timeout 30 -- sh -c "$(hold3 x al)" & palx=$!
until_f "[ -e $T/up-al-x ]"; x_up=$?
h_alive=$([ ! -e "$T/go-al" ] && kill -0 $pal 2>/dev/null && echo 1 || echo 0)
touch "$T/go-al"
wait $pal $palx
o=$(tr '\n' '|' < "$T/al")
ok "живой пик: держатель 3 ГБ держит 0,3 уже ≥ 1 с — доля 0,3, второй (4) идёт при нём, не ждёт ухода ($o)" \
  "$(yes_if '[ $x_up = 0 ] && [ $h_alive = 1 ] && [[ "$o" =~ ^sh\|sx\|e[hx]\|e[hx]\|$ ]] && grep -q "al-x .*слот 2: .*al-h (по живому пику 0.30) 0.6−0.3=0.3" "$HEAVY_SLOT_LOG"')"
unset HEAVY_SLOT_SAMPLE
mem 7

# --- T-20261125-76: --rebook — держатель перезаявляет бронь по живому пику; ожидающий СТАРОГО кода (живой пик выключен: HEAVY_SLOT_LIVE_MIN_S=0 — доля по заявке) после этого проходит
mem 6
export HEAVY_SLOT_SAMPLE=0.1 HEAVY_SLOT_REBOOK_GAP=0.05 HEAVY_SLOT_REBOOK_VERIFY_S=0.3
printf 'rbk-h 0.3\nrbg-h 0.3\n' >> "$HEAVY_SLOT_MEM_STUB"
"$S" rbk-h --min-gb 3 -- sh -c "$(hold3 h rbk)" & prbh=$!
until_f "[ -e $T/up-rbk-h ]"
sleep 1.3                                                                     # держит ≥ 1 с (HEAVY_SLOT_LIVE_MIN_S=1 у команды)
HEAVY_SLOT_LIVE_MIN_S=0 "$S" rbk-x --min-gb 4 --timeout 40 -- sh -c "echo sx >> $T/rbkx" & prbx=$!
sleep 1.5
x_early=$([ -e "$T/rbkx" ] && echo 1 || echo 0)
dry=$(HEAVY_SLOT_LIVE_MIN_S=1 "$S" --rebook)
still=$(grep -cE '^eff_gb=3(\.0+)?$' "$HEAVY_SLOT_DIR/holder")
x_dry=$([ -e "$T/rbkx" ] && echo 1 || echo 0)
ok "--rebook без --apply — сухо: показывает «заявка 3 → 0.6», запись держателя не тронута, старый ждущий (4) по-прежнему стоит" \
  "$(yes_if '[ $x_early = 0 ] && [ $x_dry = 0 ] && [ $still = 1 ] && grep -q "слот 1 · rbk-h: заявка 3 → 0.6 ГБ (живой пик 0.30" <<<"$dry" && grep -q "БЫЛО БЫ ЗАПИСАНО" <<<"$dry" && ! grep -q "^rebook=" "$HEAVY_SLOT_DIR/holder"')"
app=$(HEAVY_SLOT_LIVE_MIN_S=1 "$S" --rebook --apply)
until_f "[ -e $T/rbkx ]"; x_up=$?
h_alive=$([ ! -e "$T/go-rbk" ] && kill -0 $prbh 2>/dev/null && echo 1 || echo 0)
touch "$T/go-rbk"
wait $prbh $prbx
ok "--rebook --apply: в записи держателя eff_gb 0.6 и rebook=3, старый ждущий (4) проходит при живом держателе, не дожидаясь его ухода" \
  "$(yes_if '[ $x_up = 0 ] && [ $h_alive = 1 ] && grep -q "ЗАПИСАНО" <<<"$app" && grep -q "итог слот 1 · rbk-h: eff_gb=0.6 закреплено" <<<"$app" && grep -q "rbk-h pid=[0-9]* --rebook: заявка 3 → 0.6 ГБ по живому пику" "$HEAVY_SLOT_LOG" && grep -q "rbk-x .*rbk-h 0.6−0.3=0.3" "$HEAVY_SLOT_LOG"')"
# держатель потом вырос — доля вернулась к заявке (T-91 «превышение»), не к урезанной
"$S" rbg-h --min-gb 3 -- sh -c "$(hold3 h rbg)" & prgh=$!
until_f "[ -e $T/up-rbg-h ]"
sleep 1.3
HEAVY_SLOT_LIVE_MIN_S=1 "$S" --rebook --apply > "$T/rbg.app"
printf 'rbg-h 2.9\n' >> "$HEAVY_SLOT_MEM_STUB"                                   # держатель вырос с 0,3 до 2,9 ГБ
HEAVY_SLOT_LIVE_MIN_S=0 "$S" rbg-x --min-gb 4 --timeout 40 -- sh -c "echo sx >> $T/rbgx" & prgx=$!
until_f "[ -e $T/rbgx ]"; gx_up=$?
touch "$T/go-rbg"
wait $prgh $prgx
ok "после --rebook держатель вырос до 2,9 ГБ — ждущий считает его долю по заявке 3 (3−2.9=0.1, «превысил»), а не по урезанным 0.6" \
  "$(yes_if '[ $gx_up = 0 ] && grep -q "итог слот 1 · rbg-h: eff_gb=0.6 закреплено" "$T/rbg.app" && grep -q "rbg-x .*rbg-h(превысил: пик 2.9) 3−2.9=0.1" "$HEAVY_SLOT_LOG"')"
# недержавшим дольше min_s и ждущим память — не трогаем; повышать не умеет (заявка не выше живого пика — «оставлен»)
"$S" rbn-h --min-gb 3 -- sh -c "$(hold3 h rbn)" & prnh=$!
until_f "[ -e $T/up-rbn-h ]"
nrb=$(HEAVY_SLOT_LIVE_MIN_S=600 "$S" --rebook)
touch "$T/go-rbn"
wait $prnh
ok "держит меньше live_share.min_s (600 с) — «оставлен», записать нечего" "$(yes_if 'grep -q "rbn-h: оставлен — держит" <<<"$nrb" && grep -q "нечего менять" <<<"$nrb"')"
unset HEAVY_SLOT_SAMPLE HEAVY_SLOT_REBOOK_GAP HEAVY_SLOT_REBOOK_VERIFY_S
mem 7

# --- T-20261125-74 (Б): защита головы закрывает обгон, только если голова пройдёт в окно (по замерам / по возрасту держателей)
export HEAVY_SLOT_BACKFILL_MIN=0.0002 HEAVY_SLOT_HEAD_ETA_MIN=0.0002     # голова ждёт дольше окна сразу; окно прогноза 12 мс — держатель его уже пережил
bf_case bfe
until_f "[ -e $T/up-bfe-b ]"; tail_up=$?
"$S" --status > "$T/bfe.st"
a_early=$(grep -q '^sa$' "$T/bfe" && echo 1 || echo 0)
touch "$T/go-bfe"
wait $pbh_bfe $pba_bfe $pbb_bfe
unset HEAVY_SLOT_BACKFILL_MIN HEAVY_SLOT_HEAD_ETA_MIN
o=$(tr '\n' '|' < "$T/bfe")
ok "держатель держит дольше окна прогноза, замеров нет — голова «не пройдёт в окно»: обгон ОТКРЫТ, хвост идёт при держателе, голова после ($o)" \
  "$(yes_if '[ $tail_up = 0 ] && [ $a_early = 0 ] && [[ "$o" =~ ^sh\|sb\|e[hb]\|e[hb]\|sa\|$ ]] && grep -q "bfe-b .*обгон открыт, хотя голова bfe-a ждёт" "$HEAVY_SLOT_LOG" && grep -q "bfe-b .*взял: .*обогнал голову bfe-a" "$HEAVY_SLOT_LOG" && ! grep -q "bfe-b .*обгон закрыт" "$HEAVY_SLOT_LOG"')"
ok "--status говорит то же, что обгон (T-20261204-28): «открыт, хотя голова ждёт» — не «закрыт» по одним минутам" \
  "$(yes_if 'grep -q "^ОБГОН: открыт, хотя голова bfe-a ждёт" "$T/bfe.st" && ! grep -q "обгон закрыт" "$T/bfe.st"')"
# по замерам: тип держателя держал по peaks.tsv 5000 с — до его ухода ≫ окна 20 мин, обгон открыт и при обычном окне
[ -f "$HEAVY_SLOT_DIR/peaks.tsv" ] && cp "$HEAVY_SLOT_DIR/peaks.tsv" "$T/peaks.bak"
printf '2026-11-25 00:00:00\tbf-h\tbf-h\t2.000\t2.000\t5000.0\t4\t4.000\n' >> "$HEAVY_SLOT_DIR/peaks.tsv"
export HEAVY_SLOT_BACKFILL_MIN=0.0002
bf_case bfk
until_f "[ -e $T/up-bfk-b ]"; tail_up=$?
touch "$T/go-bfk"
wait $pbh_bfk $pba_bfk $pbb_bfk
unset HEAVY_SLOT_BACKFILL_MIN
if [ -f "$T/peaks.bak" ]; then mv -f "$T/peaks.bak" "$HEAVY_SLOT_DIR/peaks.tsv"; else rm -f "$HEAVY_SLOT_DIR/peaks.tsv"; fi
o=$(tr '\n' '|' < "$T/bfk")
ok "по замерам типа (держит 5000 с, голова ждёт > 20 мин не пройдёт) — обгон открыт ($o)" \
  "$(yes_if '[ $tail_up = 0 ] && [[ "$o" =~ ^sh\|sb\|e[hb]\|e[hb]\|sa\|$ ]] && grep -q "bfk-b .*обгон открыт, хотя голова bfk-a ждёт" "$HEAVY_SLOT_LOG"')"
# выключатель HEAVY_SLOT_HEAD_ETA=0 — как до T-74 (закрыт всегда); существующая проверка «защита головы» выше идёт при включённом прогнозе: держатель моложе окна — закрыт
ok "прогноз головы (_eta_from): по порядку ухода; дольше окна и недостижимо — None; уже проходит — 0" \
  "$(yes_if 'PYTHONPATH="$DIR" python3 -c "
import heavy_slot as H
r = [{\"rem\": 600, \"back\": 3}, {\"rem\": 1500, \"back\": 3}, {\"rem\": None, \"back\": 5}]
assert H._eta_from(r, 2, 4, 1200) == 600
assert H._eta_from(r, 2, 7, 1200) is None
assert H._eta_from(r, 2, 20, 1200) is None
assert H._eta_from(r, 2, 1, 1200) == 0.0
assert H._eta_from(r, 2, 7, 2000) == 1500
"')"
mem 8

unset HEAVY_SLOT_MEM_STUB
HEAVY_SLOT_SAMPLE=0.1 HEAVY_SLOT_LONG_S=0.4 HEAVY_SLOT_MEASURE_MIN_S=0 \
  "$S" t74-build-real --min-gb 1 -- python3 -c "import time; b = bytearray(300 << 20); b[::4096] = b'x' * len(b[::4096]); time.sleep(0.9)"
ln=$(grep "t74-build-real .*отпустил" "$HEAVY_SLOT_LOG")
pk=$(sed -n 's/.*пик памяти дерева \([0-9.]*\) ГБ.*/\1/p' <<<"$ln")
ok "замер: пик памяти дерева с потомком (300 МБ) — ${pk} ГБ, тип build; WARN долгого держания в журнале; строка в peaks.tsv" \
  "$(yes_if 'awk -v p="$pk" "BEGIN{exit !(p >= 0.28 && p < 1)}" && grep -q "тип build" <<<"$ln" && grep -q "WARN: держание дольше" <<<"$ln" && grep -q "t74-build-real .*WARN: держит слот дольше" "$HEAVY_SLOT_LOG" && grep -q "	build	t74-build-real	" "$P"')"
printf '2026-11-06 10:00:00\tshadow\tt56-shadow\t0.78\t0.78\t900.0\t5\t5\n' >> "$P"
st=$(HEAVY_SLOT_LONG_S=0.4 "$S" --stats)
ok "--stats: множитель на тип — parity 3 засчитано: 6 → 0.75 (× 1,5); shadow 1 замер: 5 → 1.56 (× 2); build (держал < 30 с) — нет засчитанных; долгие" \
  "$(yes_if 'grep -q "^parity .* ( 3) .*6 → 0.75  (× 1.5)" <<<"$st" && grep -q "^shadow .* 1 ( 1) .*5 → 1.56  (× 2 — 1–2 замера)" <<<"$st" && grep -q "^build .*(нет засчитанных)" <<<"$st" && grep -q "^ДОЛГИЕ" <<<"$st"')"
ok "тип задачи по метке" "$(yes_if '[ "$(python3 -c "import sys; sys.path.insert(0, \"$DIR\"); from heavy_slot import task_type as t; print(\" \".join(t(x) for x in [\"parity-72\", \"parity-hall-exam\", \"t73-build\", \"t69-live\", \"parity-living-demo\", \"t51-look\", \"t73-hall-snap2\"]))")" = "parity exam build live parity look hall-snap" ]')"

# --- T-20261111-17: ядра (--cores, бюджет HEAVY_SLOT_CORES_BUDGET подменён — не nproc раннера) и долгие (nice).
# Детерминированно: память подменена с запасом (14 ГБ, пороги 1), бюджет фиксирован; каждый держатель — до своего флага
# «отпускай»; снимки и проверки — по факту (флаг «стартовал», строка журнала «ждёт очередь/ядра»), без sleep
mem 14
gone() { until_f "grep -qx 'e$1' '$T/$2'"; }   # <метка> <файл>: держатель отпустил (строка «e<метка>» в файле порядка)
export HEAVY_SLOT_CORES_BUDGET=4
o=$(pairx cpu1 k-a "--min-gb 1 --cores 3" k-b "--min-gb 1 --cores 2")
ok "ядра: бюджет 4, держит 3 — второй (2) ждёт при лишней памяти, идёт после ($o); --status: ядра держателя, ожидающего и сумма" \
  "$(yes_if '[ "$o" = "sk-a|ek-a|sk-b|ek-b|" ] && grep -q "^ДЕРЖИТ: k-a .* · ядер 3$" "$T/cpu1.st" && grep -q "^  1\. k-b .* · ядер 2 · билет" "$T/cpu1.st" && grep -q "^ЯДРА: держатели 3 из 4 (HEAVY_SLOT_CORES_BUDGET; новый ждёт, если держатели + свои > 4" "$T/cpu1.st"')"
export HEAVY_SLOT_CORES_BUDGET=5
o=$(pairx cpu2 k-c "--min-gb 1 --cores 3" k-d "--min-gb 1 --cores 2")
ok "ядра: бюджет 5 — 3 + 2 ≤ 5, второй параллельно ($o), в журнале «ядра 3 + свои 2 ≤ 5»; ЯДРА 5 из 5" \
  "$(yes_if '[ "$o" = "sk-c|sk-d|ek-c|ek-d|" ] && grep -q "k-d .*взял: .*ядер 2; слот 2: свободно 14.0 ГБ ≥ .*; ядра 3 + свои 2 ≤ 5" "$HEAVY_SLOT_LOG" && grep -q "^ЯДРА: держатели 5 из 5 " "$T/cpu2.st"')"
export HEAVY_SLOT_CORES_BUDGET=4
o=$(pairx cpu3 k-e "--min-gb 1" k-f "--min-gb 1")
ok "без --cores — по 2 (старые вызовы как раньше): бюджет 4 — двое параллельно ($o)" \
  "$(yes_if '[ "$o" = "sk-e|sk-f|ek-e|ek-f|" ] && [ $(grep -c "^ДЕРЖИТ: k-[ef] .* · ядер 2" "$T/cpu3.st") = 2 ] && grep -q "^ЯДРА: держатели 4 из 4 " "$T/cpu3.st"')"
r=$(env -u HEAVY_SLOT_CORES_BUDGET python3 -c "
import os, sys; sys.path.insert(0, '$DIR'); import heavy_slot as H
print(int(H.cores_budget() == len(os.sched_getaffinity(0))), H.cores_of({}), H.cores_of({'cores': '7'}), H.cores_of({'cores': 'x'}))")
ok "бюджет по умолчанию — nproc; запись без ядер (старая версия) и мусор — 2 ($r)" "$(yes_if '[ "$r" = "1 2.0 7.0 2.0" ]')"

# шире бюджета (6 > 4): в дополнительный слот не идёт; дошла очередь — берёт слот 1 и бронирует ядра: новый (1 ядро) рядом не
# встаёт, хотя 1 + 1 ≤ 4 было бы; держатели стекли — идёт одна; после неё — новый. Не ждёт вечно
"$S" w-a --min-gb 1 --cores 1 -- sh -c "$(holdp w-a wide)" & pwa=$!
until_f "[ -e $T/wide.up-w-a ]"
"$S" w-b --min-gb 1 --cores 1 -- sh -c "$(holdp w-b wide)" & pwb=$!
until_f "[ -e $T/wide.up-w-b ]"
"$S" w-w --min-gb 1 --cores 6 -- sh -c "$(holdp w-w wide)" & pww=$!
until_f 'grep -q " w-w pid=[0-9]* ждёт очередь" "$HEAVY_SLOT_LOG"'
touch "$T/wide.go-w-a"; gone w-a wide
until_f 'grep -q "w-w .*держит очередь, ждёт ядра: .*ядра: свои 6 > бюджета 4 — только одна, жду, пока уйдут держатели (у них 1)" "$HEAVY_SLOT_LOG"'; w_wait=$?
"$S" w-c --min-gb 1 --cores 1 -- sh -c "$(holdp w-c wide)" & pwc=$!
until_f 'grep -q " w-c pid=[0-9]* ждёт очередь" "$HEAVY_SLOT_LOG"'
c_early=$([ -e "$T/wide.up-w-c" ] && echo 1 || echo 0)
touch "$T/wide.go-w-b"
until_f "[ -e $T/wide.up-w-w ]"; w_up=$?
"$S" --status > "$T/wide.st"
c_mid=$([ -e "$T/wide.up-w-c" ] && echo 1 || echo 0)
touch "$T/wide.go-w-w"; until_f "[ -e $T/wide.up-w-c ]"; touch "$T/wide.go-w-c"
wait $pwa $pwb $pww $pwc
o=$(tr '\n' '|' < "$T/wide")
ok "шире бюджета (6 > 4): ждёт ухода держателей в слоте 1, бронь не даёт встать новому, идёт одна, потом новый ($o)" \
  "$(yes_if '[ $w_wait = 0 ] && [ $w_up = 0 ] && [ $c_early = 0 ] && [ $c_mid = 0 ] && [ "$o" = "sw-a|sw-b|ew-a|ew-b|sw-w|ew-w|sw-c|ew-c|" ] && [ $(grep -c "^ДЕРЖИТ: " "$T/wide.st") = 1 ] && grep -q "^ДЕРЖИТ: w-w .* · ядер 6$" "$T/wide.st" && grep -q "^ЯДРА: держатели 6 из 4 " "$T/wide.st"')"

# класс ≥ 1 (проба агента) бюджет ядер не ждёт: бюджет 2 занят целиком — обычный ждёт, проба идёт сразу
export HEAVY_SLOT_CORES_BUDGET=2
"$S" x-h --min-gb 1 --cores 2 -- sh -c "$(holdp x-h prc)" & pxh=$!
until_f "[ -e $T/prc.up-x-h ]"
"$S" x-n --min-gb 1 --cores 1 -- sh -c "echo n >> $T/prc" & pxn=$!
until_f 'grep -q " x-n pid=[0-9]* ждёт очередь" "$HEAVY_SLOT_LOG"'
"$S" x-u --min-gb 1 --cores 1 --prio 1 -- sh -c "echo u >> $T/prc"; rc_u=$?
early=$(tr '\n' '|' < "$T/prc")
touch "$T/prc.go-x-h"
wait $pxh $pxn
o=$(tr '\n' '|' < "$T/prc")
ok "приоритет 1 бюджет ядер не ждёт (бюджет 2 занят): проба сразу, обычный — после держателя ($early → $o)" \
  "$(yes_if '[ $rc_u = 0 ] && [ "$early" = "sx-h|u|" ] && [ "$o" = "sx-h|u|ex-h|n|" ] && grep -q "x-u .*взял: .*; ядра 2 + свои 1 из 2 (приоритет 1 — бюджет ядер не ждёт)" "$HEAVY_SLOT_LOG"')"

# обгон по ядрам (T-79 + ядра): голова (3 ядра) не проходит при держателе 2 из 4, хвост (2) проходит — идёт рядом; голова после
export HEAVY_SLOT_CORES_BUDGET=4
cbf_case() {   # <имя>: держатель <имя>-h (2 ядра) до флага; голова <имя>-a (3) первой в очереди; хвост <имя>-b (2) за ней
  local f=$1
  "$S" "$f-h" --min-gb 1 --cores 2 -- sh -c "$(holdp "$f-h" "$f")" & eval "pch_$f=$!"
  until_f "[ -e $T/$f.up-$f-h ]"
  "$S" "$f-a" --min-gb 1 --cores 3 -- sh -c "echo s$f-a >> $T/$f" & eval "pca_$f=$!"
  until_f '"$S" --status | grep -q "^  1\. '"$f"'-a "'
  "$S" "$f-b" --min-gb 1 --cores 2 -- sh -c "$(holdp "$f-b" "$f")" & eval "pcb_$f=$!"
}
cbf_case cbo
until_f "[ -e $T/cbo.up-cbo-b ]"; tail_up=$?
"$S" --status > "$T/cbo.st"
a_early=$(grep -q '^scbo-a$' "$T/cbo" && echo 1 || echo 0)
touch "$T/cbo.go-cbo-h" "$T/cbo.go-cbo-b"
wait $pch_cbo $pca_cbo $pcb_cbo
o=$(tr '\n' '|' < "$T/cbo")
ok "обгон по ядрам: голова 3 не проходит (2 + 3 > 4), хвост 2 проходит — рядом с держателем, голова после ($o)" \
  "$(yes_if '[ $tail_up = 0 ] && [ $a_early = 0 ] && [[ "$o" =~ ^scbo-h\|scbo-b\|(ecbo-[hb]\|){2}scbo-a\|$ ]] && grep -q "cbo-b .*взял: .*обогнал голову cbo-a (ядер 3 не проходит: свободно ядер 2 из 4" "$HEAVY_SLOT_LOG" && grep -q "^ДЕРЖИТ: cbo-b .* · ядер 2 · обогнал голову cbo-a · слот 2$" "$T/cbo.st" && grep -q "^ЯДРА: держатели 4 из 4 " "$T/cbo.st"')"
export HEAVY_SLOT_BACKFILL_MIN=0.0002             # защита головы T-79 действует и для ядер
cbf_case cbc
until_f 'grep -q "cbc-b .*обгон закрыт: голова cbc-a ждёт" "$HEAVY_SLOT_LOG"'; closed=$?
b_early=$([ -e "$T/cbc.up-cbc-b" ] && echo 1 || echo 0)
touch "$T/cbc.go-cbc-h"; until_f "grep -qx 'scbc-a' '$T/cbc'"; until_f "[ -e $T/cbc.up-cbc-b ]"; touch "$T/cbc.go-cbc-b"
wait $pch_cbc $pca_cbc $pcb_cbc
unset HEAVY_SLOT_BACKFILL_MIN
o=$(tr '\n' '|' < "$T/cbc")
ok "защита головы и для ядер: голова ждёт дольше HEAVY_SLOT_BACKFILL_MIN — хвост не обгоняет ($o)" \
  "$(yes_if '[ $closed = 0 ] && [ $b_early = 0 ] && [ "$o" = "scbc-h|ecbc-h|scbc-a|scbc-b|ecbc-b|" ]')"
export HEAVY_SLOT_CORES_BUDGET=64

# долгие: --long / по признаку в команде → nice +10 у команды; --short — признак не брать; обычная — как есть
b0=$(nice); bl=$(( b0 + 10 > 19 ? 19 : b0 + 10 ))
echo "const { chromium } = require('playwright');" > "$T/pw.cjs"
"$S" lg-a --min-gb 1 --long -- sh -c "nice > $T/nice-a"
"$S" lg-b --min-gb 1 -- sh -c "nice > $T/nice-b" regress.py
"$S" lg-c --min-gb 1 --short -- sh -c "nice > $T/nice-c" regress.py
"$S" lg-d --min-gb 1 -- sh -c "nice > $T/nice-d"
"$S" lg-p --min-gb 1 -- sh -c "nice > $T/nice-p" "$T/pw.cjs"
r="$(cat "$T/nice-a") $(cat "$T/nice-b") $(cat "$T/nice-c") $(cat "$T/nice-d") $(cat "$T/nice-p")"
ok "долгие: --long, regress.py, скрипт с playwright → nice $bl; --short и обычная → $b0 ($r)" \
  "$(yes_if '[ "$r" = "$bl $bl $b0 $b0 $bl" ] && grep -q "lg-b .*долгая по признаку (в команде «regress.py») — пойдёт с nice 10" "$HEAVY_SLOT_LOG" && grep -q "lg-p .*долгая по признаку (скрипт pw.cjs подключает playwright)" "$HEAVY_SLOT_LOG" && grep -q "lg-a .*взял: .*, ядер 2, долгая" "$HEAVY_SLOT_LOG" && ! grep -q "lg-c .*долгая" "$HEAVY_SLOT_LOG"')"
export HEAVY_SLOT_CORES_BUDGET=4                   # 3 + 2 > 4: второй долгий ждёт — виден в очереди
"$S" lg-s --min-gb 1 --long --cores 3 -- sh -c "$(holdp lg-s lgs)" & pls=$!
until_f "[ -e $T/lgs.up-lg-s ]"
"$S" lg-w --min-gb 1 --long -- true & plw=$!
until_f '"$S" --status | grep -q "^  1\. lg-w "'
"$S" --status > "$T/lgs.st"
touch "$T/lgs.go-lg-s"
wait $pls $plw
export HEAVY_SLOT_CORES_BUDGET=64
ok "--status: у долгого держателя «ядер 3 · долгая, nice $bl», у ожидающего «долгая»" \
  "$(yes_if 'grep -q "^ДЕРЖИТ: lg-s .* · ядер 3 · долгая, nice $bl$" "$T/lgs.st" && grep -q "^  1\. lg-w .* · ядер 2 · долгая · билет" "$T/lgs.st"')"

# T-17/2: без --cores ядра ВЫВОДЯТСЯ из команды (регресс -j K → K, без -j → 4; playwright → 6; pnpm test/vitest/pytest → 3;
# прочее → 2), команда получает HEAVY_SLOT_CORES (vitest берёт из неё число воркеров); --cores перекрывает вывод
cenv() { echo "printf %s \"\$HEAVY_SLOT_CORES\" > $T/cenv-$1"; }
"$S" ci-j --min-gb 1 -- sh -c "$(cenv j)" regress.py run x -j 3
"$S" ci-4 --min-gb 1 -- sh -c "$(cenv 4)" regress.py run x
"$S" ci-p --min-gb 1 -- sh -c "$(cenv p)" "$T/pw.cjs"
"$S" ci-t --min-gb 1 -- sh -c "$(cenv t)" vitest run
"$S" ci-o --min-gb 1 -- sh -c "$(cenv o)"
"$S" ci-k --min-gb 1 --cores 5 -- sh -c "$(cenv k)" regress.py run x -j 3
"$S" ci-y --min-gb 1 -- sh -c "$(cenv y)" pytest tools/scout -q       # T-75/2: pytest без xdist — 1 ядро (замер 12.11)
"$S" ci-x --min-gb 1 -- sh -c "$(cenv x)" pytest -n 4 tools/scout      # с xdist -n K — K
r="$(cat "$T/cenv-j") $(cat "$T/cenv-4") $(cat "$T/cenv-p") $(cat "$T/cenv-t") $(cat "$T/cenv-o") $(cat "$T/cenv-k")"
ry="$(cat "$T/cenv-y") $(cat "$T/cenv-x")"
ok "ядра выведены: pytest без xdist → 1, pytest -n 4 → 4 ($ry)" \
  "$(yes_if '[ "$ry" = "1 4" ] && grep -q "ci-y .*ядра выведены: 1 (по pytest без xdist" "$HEAVY_SLOT_LOG" && grep -q "ci-x .*ядра выведены: 4 (по pytest -n 4" "$HEAVY_SLOT_LOG"')"
ok "ядра выведены из команды: регресс -j 3 → 3, без -j → 4, playwright → 6, vitest → 3, прочее → 2, --cores 5 перекрывает; HEAVY_SLOT_CORES у команды ($r)" \
  "$(yes_if '[ "$r" = "3 4 6 3 2 5" ] && grep -q "ci-j .*ядра выведены: 3 (по регрессу разбора -j 3)" "$HEAVY_SLOT_LOG" && grep -q "ci-4 .*ядра выведены: 4 (по регрессу разбора -j 4, умолчание regress.py)" "$HEAVY_SLOT_LOG" && grep -q "ci-p .*ядра выведены: 6 (по Playwright" "$HEAVY_SLOT_LOG" && grep -q "ci-j .*взял: .*, ядер 3," "$HEAVY_SLOT_LOG" && ! grep -q "ci-[ok] .*ядра выведены" "$HEAVY_SLOT_LOG" && [ -z "${HEAVY_SLOT_CORES:-}" ]')"
# T-20261124-40 (урок 930): потоки numpy/BLAS/OpenMP команды = заявке ядер; явно заданное не перетирается
tenv() { echo "printf '%s %s %s %s %s %s' \"\$OMP_NUM_THREADS\" \"\$OPENBLAS_NUM_THREADS\" \"\$MKL_NUM_THREADS\" \"\$NUMEXPR_NUM_THREADS\" \"\$VECLIB_MAXIMUM_THREADS\" \"\$OPENCV_FOR_THREADS_NUM\" > $T/tenv-$1"; }
env -u OMP_NUM_THREADS -u OPENBLAS_NUM_THREADS -u MKL_NUM_THREADS -u NUMEXPR_NUM_THREADS -u VECLIB_MAXIMUM_THREADS -u OPENCV_FOR_THREADS_NUM "$S" th-3 --min-gb 1 --cores 3 -- sh -c "$(tenv 3)"
env -u OPENBLAS_NUM_THREADS -u MKL_NUM_THREADS -u NUMEXPR_NUM_THREADS -u VECLIB_MAXIMUM_THREADS -u OPENCV_FOR_THREADS_NUM OMP_NUM_THREADS=1 "$S" th-x --min-gb 1 --cores 3 -- sh -c "$(tenv x)"
env -u OMP_NUM_THREADS -u OPENBLAS_NUM_THREADS -u MKL_NUM_THREADS -u NUMEXPR_NUM_THREADS -u VECLIB_MAXIMUM_THREADS -u OPENCV_FOR_THREADS_NUM "$S" th-f --min-gb 1 --cores 2.7 -- sh -c "$(tenv f)"
r="$(cat "$T/tenv-3")|$(cat "$T/tenv-x")|$(cat "$T/tenv-f")"
ok "потоки математики команды = заявке ядер (3 → все шесть переменных 3; 2,7 → 2); явный OMP_NUM_THREADS=1 сохранён, остальные — 3 ($r)" \
  "$(yes_if '[ "$r" = "3 3 3 3 3 3|1 3 3 3 3 3|2 2 2 2 2 2" ]')"
r=$(python3 -c "
import os, sys; sys.path.insert(0, '$DIR'); import heavy_slot as H
os.environ.pop('HEAVY_SLOT_CORES', None)
with H.heavy_slot('ce-py', min_gb=1, cores=2.7) as a:
    inside = os.environ.get('HEAVY_SLOT_CORES')
print(inside, os.environ.get('HEAVY_SLOT_CORES'), H.cores_env(0.3))")
ok "питон: на время with HEAVY_SLOT_CORES = целое ≤ объявленного (2,7 → 2), после — снята; меньше 1 → 1 ($r)" "$(yes_if '[ "$r" = "2 None 1" ]')"
"$S" bad-c1 --cores abc -- true 2>"$T/badc.err"; rc1=$?
"$S" bad-c2 --cores -1 -- true 2>>"$T/badc.err"; rc2=$?
ok "кривой --cores: abc / -1 → rc 2" "$(yes_if '[ $rc1 = 2 ] && [ $rc2 = 2 ] && [ $(grep -c "нужно число ≥ 0" "$T/badc.err") = 2 ]')"
mem 8

# --- T-20261112-75: ядра по факту. /proc/stat подменён: фон пишет счётчики, которые растут по «<ядер машины> <занято>» из
# cpucfg (доля простоя точная при любом темпе записи); факт CPU держателя — HEAVY_SLOT_CPU_STUB («метка ядер»). Окно 0,5 с,
# замер держателя — 0,1 с; детерминированно — по флагам «стартовал»/«отпускай» и строкам журнала, sleep — только «окно уже
# видит новую нагрузку» (≥ окна после смены cpucfg)
cpucfg() { echo "$1 $2" > "$T/cpucfg.tmp" && mv -f "$T/cpucfg.tmp" "$T/cpucfg"; }
cpugen() {
  local tot=0 idl=0 n b i s
  while [ -e "$T/cpugen.on" ]; do
    read -r n b < "$T/cpucfg"
    tot=$((tot + n * 10)); idl=$((idl + (n - b) * 10))
    s="cpu  $((tot - idl)) 0 0 $idl 0 0 0 0 0 0"
    for i in $(seq 0 $((n - 1))); do s="$s
cpu$i 0 0 0 0 0 0 0 0 0 0"; done
    printf '%s\n' "$s" > "$HEAVY_SLOT_PROCSTAT.tmp" && mv -f "$HEAVY_SLOT_PROCSTAT.tmp" "$HEAVY_SLOT_PROCSTAT"
    sleep 0.05
  done
}
until_l() { for _ in $(seq 1 400); do eval "$1" && return 0; sleep 0.05; done; return 1; }   # до 20 с
ups() { ls "$T" | grep -c "^up-$1-" ; }
export HEAVY_SLOT_CPU_FACT=1 HEAVY_SLOT_PROCSTAT="$T/procstat" HEAVY_SLOT_CPU_STUB="$T/cpustub" HEAVY_SLOT_CPU_WINDOW=0.5 \
  HEAVY_SLOT_SAMPLE=0.1 HEAVY_SLOT_CPU_WARM=0.3 HEAVY_SLOT_CORES_BUDGET=8 HEAVY_SLOT_CPU_MARGIN=1 HEAVY_SLOT_CORES_OVERCOMMIT=2
: > "$HEAVY_SLOT_CPU_STUB"
mem 14
cpucfg 8 1
touch "$T/cpugen.on"
cpugen & pgen=$!
until_f "[ -s $HEAVY_SLOT_PROCSTAT ]"

# простой ядер: машина занята на 1 из 8, держатели берут по 0,2 при заявке 2 — по заявкам вошли бы четверо (4 × 2 = 8), по
# факту — сверх пяти слотов, до жёсткого верха (здесь HEAVY_SLOT_MAX_SLOTS=6); седьмой ждёт слот
export HEAVY_SLOT_MAX_SLOTS=6
for x in 1 2 3 4 5 6 7; do echo "fx-$x 0.2" >> "$HEAVY_SLOT_CPU_STUB"; done
for x in 1 2 3 4 5 6 7; do "$S" "fx-$x" --min-gb 1 --cores 2 -- sh -c "$(hold3 $x fx)" & eval "pfx_$x=$!"; done
until_l '[ "$(ups fx)" -ge 6 ]'; six=$?
until_l '"$S" --status | grep -q "^  1\. fx-"'
"$S" --status > "$T/fx.st"
n_up=$(ups fx)
touch "$T/go-fx"
wait $pfx_1 $pfx_2 $pfx_3 $pfx_4 $pfx_5 $pfx_6 $pfx_7
unset HEAVY_SLOT_MAX_SLOTS
ok "по факту: простой ядер (занято 1 из 8, заявки 6 × 2 = 12 > 8) — шестеро сразу, сверх пяти (слот 7), седьмой ждёт жёсткий верх 6 ($n_up)" \
  "$(yes_if '[ $six = 0 ] && [ "$n_up" = 6 ] && [ $(grep -c "^ДЕРЖИТ" "$T/fx.st") = 6 ] && grep -q "^ДЕРЖИТ: fx-. .* · слот 7$" "$T/fx.st" && grep -q "^  1\. fx-" "$T/fx.st" && grep -q "fx-. .*взял: .*слот 7: .*ядра по факту: занято 1.0 из 8" "$HEAVY_SLOT_LOG"')"
ok "--status по факту: у держателя «ядер 2 · факт 0.2», строка ЯДРА ПО ФАКТУ (занято 1.0 из 8 → свободно по факту 7.0 ядер), верх слотов 6" \
  "$(yes_if '[ $(grep -c "^ДЕРЖИТ: fx-. .* · ядер 2 · факт 0.2" "$T/fx.st") = 6 ] && grep -q "^ЯДРА ПО ФАКТУ: занято 1.0 из 8 за .* → свободно по факту 7.0 ядер; .*войдёт задача до" "$T/fx.st" && grep -q "^СЛОТОВ: 5 .*по факту ядер — до 6 обычных" "$T/fx.st"')"

# ядра заняты по факту (чужая нагрузка 7 из 8): заявки 1 + 1 ≤ 8 — по заявкам прошёл бы, по факту ждёт; нагрузка ушла — идёт
cpucfg 8 7
echo "bz-h 0.1" >> "$HEAVY_SLOT_CPU_STUB"
"$S" bz-h --min-gb 1 --cores 1 -- sh -c "$(holdp bz-h bz)" & pbh=$!
until_f "[ -e $T/bz.up-bz-h ]"
sleep 0.6                                          # окно (0,5 с) видит только новую нагрузку
until_f 'grep -q "^fbusy=7" "$HEAVY_SLOT_DIR/holder"'  # держатель пишет замер — у второго факт есть с первой попытки
"$S" bz-b --min-gb 1 --cores 1 -- sh -c "$(holdp bz-b bz)" & pbb=$!
until_l 'grep -q "bz-b .*дополнительный слот не даю — жду ядра: .*ядра по факту: занято 7.0 из 8" "$HEAVY_SLOT_LOG"'; bz_w=$?
b_early=$([ -e "$T/bz.up-bz-b" ] && echo 1 || echo 0)
cpucfg 8 2
until_l "[ -e $T/bz.up-bz-b ]"; bz_up=$?
touch "$T/bz.go-bz-h" "$T/bz.go-bz-b"
wait $pbh $pbb
o=$(tr '\n' '|' < "$T/bz")
ok "по факту: ядра заняты (7 из 8) — ждёт при малых заявках (1 + 1 ≤ 8), нагрузка 2 из 8 — идёт рядом с держателем ($o)" \
  "$(yes_if '[ $bz_w = 0 ] && [ $b_early = 0 ] && [ $bz_up = 0 ] && [[ "$o" =~ ^sbz-h\|sbz-b\| ]]')"

# в разгоне: держатель (заявка 4) стартовал, CPU окно ещё не видит (факт 0) — считается по заявке: 8 − 1 − 4 − запас 1 = 2 < 4,
# второй ждёт (без этого прошёл бы сразу: 8 − 1 − 1 = 6); разгон кончился (HEAVY_SLOT_CPU_WARM 3 с) — идёт рядом
cpucfg 8 1
sleep 0.6
export HEAVY_SLOT_CPU_WARM=3
echo "wa-h 0" >> "$HEAVY_SLOT_CPU_STUB"
"$S" wa-h --min-gb 1 --cores 4 -- sh -c "$(holdp wa-h wa)" & pwh=$!
until_f "[ -e $T/wa.up-wa-h ]"
until_f 'grep -q "^fbusy=" "$HEAVY_SLOT_DIR/holder"'; wa_pub=$?   # держатель уже пишет замер — у второго факт есть сразу
"$S" wa-b --min-gb 1 --cores 4 -- sh -c "$(holdp wa-b wa)" & pwb=$!
until_l 'grep -q "wa-b .*дополнительный слот не даю — жду ядра: .*в разгоне 4.0 (wa-h 4.0)" "$HEAVY_SLOT_LOG"'; wa_w=$?
b_early=$([ -e "$T/wa.up-wa-b" ] && echo 1 || echo 0)
until_l "[ -e $T/wa.up-wa-b ]"; wa_up=$?
h_alive=$(grep -qx 'ewa-h' "$T/wa" && echo 0 || echo 1)
touch "$T/wa.go-wa-h" "$T/wa.go-wa-b"
wait $pwh $pwb
export HEAVY_SLOT_CPU_WARM=0.3
ok "в разгоне — по заявке: стартовавший без CPU держит свои 4 ядра, второй ждёт (свободно 2 < 4); после разгона — рядом, пока первый идёт" \
  "$(yes_if '[ $wa_pub = 0 ] && [ $wa_w = 0 ] && [ $b_early = 0 ] && [ $wa_up = 0 ] && [ $h_alive = 1 ]')"

# большая голова не голодает: занято 4 из 8, держатель (1); голова (6) по факту не проходит (место 3), хвост (1) проходит,
# но голова ждёт дольше HEAVY_SLOT_BACKFILL_MIN — обгон закрыт; держатель ушёл — голова идёт (одиночная), хвост после неё.
# Кто из двух первым написал строку в $T/gh — гонка запуска (после головы хвосту есть место, стартуют почти разом): порядок не сверяем (T-20261204-31),
# «обгона не было» — по тому, что хвост не стартовал при держателе и в журнале нет «обогнал голову»
cpucfg 8 4
sleep 0.6
echo "gh-h 0.1" >> "$HEAVY_SLOT_CPU_STUB"
export HEAVY_SLOT_BACKFILL_MIN=0.0002
"$S" gh-h --min-gb 1 --cores 1 -- sh -c "$(holdp gh-h gh)" & pgh=$!
until_f "[ -e $T/gh.up-gh-h ]"
until_f 'grep -q "^fbusy=4" "$HEAVY_SLOT_DIR/holder"'
"$S" gh-a --min-gb 1 --cores 6 -- sh -c "$(holdp gh-a gh)" & pga=$!
until_l 'grep -q "gh-a .*дополнительный слот не даю — жду ядра: .*ядра по факту: занято 4.0 из 8" "$HEAVY_SLOT_LOG"'; gh_aw=$?
"$S" gh-b --min-gb 1 --cores 1 -- sh -c "$(holdp gh-b gh)" & pgb=$!
until_l 'grep -q "gh-b .*обгон закрыт: голова gh-a ждёт" "$HEAVY_SLOT_LOG"'; gh_cl=$?
b_early=$([ -e "$T/gh.up-gh-b" ] && echo 1 || echo 0)
touch "$T/gh.go-gh-h"
until_l "[ -e $T/gh.up-gh-a ]"; gh_up=$?
touch "$T/gh.go-gh-a"
until_l "[ -e $T/gh.up-gh-b ]"
touch "$T/gh.go-gh-b"
wait $pgh $pga $pgb
unset HEAVY_SLOT_BACKFILL_MIN
o=$(tr '\n' '|' < "$T/gh")
ok "по факту большая голова не голодает: хвост (1) проходит, но обгон закрыт — голова (6) идёт первой, когда стекли держатели ($o)" \
  "$(yes_if '[ $gh_aw = 0 ] && [ $gh_cl = 0 ] && [ $b_early = 0 ] && [ $gh_up = 0 ] && [[ "$o" =~ ^sgh-h\|egh-h\|.*sgh-a\| ]] && [[ "$o" =~ sgh-b\| ]] && ! grep -q "gh-b .*обогнал голову" "$HEAVY_SLOT_LOG"')"

# T-20261204-29: прогноз головы по ядрам. Голова (6) ждёт ядра, держатель долгий (дольше окна прогноза) и сам не уйдёт — обгон открыт:
# хвост (1) идёт мимо, хотя голова ждёт дольше HEAVY_SLOT_BACKFILL_MIN; держатель ушёл — голова идёт
cpucfg 8 4
sleep 0.6
echo "yd-h 0.1" >> "$HEAVY_SLOT_CPU_STUB"
export HEAVY_SLOT_BACKFILL_MIN=0.0002 HEAVY_SLOT_HEAD_ETA_MIN=0.0002
"$S" yd-h --min-gb 1 --cores 1 -- sh -c "$(holdp yd-h yd)" & pyh=$!
until_f "[ -e $T/yd.up-yd-h ]"
until_f 'grep -q "^fbusy=4" "$HEAVY_SLOT_DIR/holder"'
"$S" yd-a --min-gb 1 --cores 6 -- sh -c "$(holdp yd-a yd)" & pya=$!
until_l 'grep -q "yd-a .*дополнительный слот не даю — жду ядра" "$HEAVY_SLOT_LOG"'; yd_aw=$?
"$S" yd-b --min-gb 1 --cores 1 -- sh -c "$(holdp yd-b yd)" & pyb=$!
until_l "[ -e $T/yd.up-yd-b ]"; yd_bf=$?
"$S" --status > "$T/yd.st"
a_early=$([ -e "$T/yd.up-yd-a" ] && echo 1 || echo 0)
touch "$T/yd.go-yd-h" "$T/yd.go-yd-b"
until_l "[ -e $T/yd.up-yd-a ]"; yd_up=$?
touch "$T/yd.go-yd-a"
wait $pyh $pya $pyb
unset HEAVY_SLOT_BACKFILL_MIN HEAVY_SLOT_HEAD_ETA_MIN
o=$(tr '\n' '|' < "$T/yd")
ok "прогноз по ядрам (T-20261204-29): голова ждёт ядра, держатель не уйдёт — обгон открыт, хвост идёт мимо; в --status и журнале «ядра: свои 6» ($o)" \
  "$(yes_if '[ $yd_aw = 0 ] && [ $yd_bf = 0 ] && [ $a_early = 0 ] && [ $yd_up = 0 ] && grep -q "^ОБГОН: открыт, хотя голова yd-a .*ядра: свои 6" "$T/yd.st" && grep -q "yd-b .*обгон открыт, хотя голова yd-a" "$HEAVY_SLOT_LOG"')"

# те же числа без процессов: уход держателя освобождает его факт CPU (чужая нагрузка остаётся); все ушли — голова одиночная;
# заказ покупателя (класс ≥ 1) ядра не держат; фоновому подогреву — срок ожидания, заказу — нет
python3 -B -c "
import sys; sys.path.insert(0, '$DIR'); import heavy_slot as H
H._holders_cores = lambda *a, **k: (8.0, True)
H._warm_reserve = lambda *a, **k: (0.0, [])
H.cpu_fact = lambda d, n: (13.0, 30.0, 'проба')
H.fact_on = lambda: True
H.cores_budget, H.cpu_margin, H.cores_overcommit = (lambda: 15.0), (lambda: 2.0), (lambda: 2.0)
row = lambda f, rem: dict(cores=4.0, fcpu=f, warm=0.0, back=1.0, rem=rem)
a, b, c = row(1.0, 60), row(3.0, 120), row(0.5, None)
fit, note = H._head_cores_fit('d', 0, 3, dict(cores='4'), 1, [a, b, c])
assert not fit([]) and not fit([a]) and fit([a, b]) and note.startswith('ядра: свои 4, свободно 0.0'), (note,)
assert H._eta_from([a, b, c], 10, 1, 1200, fit) == 120 and H._eta_from([a, b, c], 10, 1, 90, fit) is None
assert H._eta_from([a, c], 10, 1, 1200, fit) is None and H._eta_from([a, c], 10, 1, 1200) == 0.0
solo = H._head_cores_fit('d', 0, 3, dict(cores='14'), 1, [a])[0]
assert not solo([]) and solo([a])
assert H._head_cores_fit('d', 0, 3, dict(cores='4', prio='3'), 1, [a]) == (None, '')
assert H.background_timeout_s('warm-prep') == 1800 and H.background_timeout_s('photo-render-0a1b2c3d') is None
"; yu=$?
ok "прогноз по ядрам: уход держателя освобождает его CPU, чужая нагрузка остаётся; класс заказа ядра не держат; срок ожидания — только фоновому" "$yu"

# два почти одновременных допуска (совет Codex): занято 1 из 8, держатель (1); двое по 4 стартуют разом — место 8 − 1 − 1 = 6
# каждому по отдельности, вдвоём — нет: первый вошёл (в разгоне 4) — второй ждёт ядра; держатель и первый ушли — второй идёт
cpucfg 8 1
sleep 0.6
for x in cc-h cc-a cc-b; do echo "$x 0.1" >> "$HEAVY_SLOT_CPU_STUB"; done
export HEAVY_SLOT_CPU_WARM=5
"$S" cc-h --min-gb 1 --cores 1 -- sh -c "$(holdp cc-h cc)" & pch=$!
until_f "[ -e $T/cc.up-cc-h ]"
until_f 'grep -q "^fbusy=1" "$HEAVY_SLOT_DIR/holder"'
"$S" cc-a --min-gb 1 --cores 4 -- sh -c "$(holdp cc-a cc)" & pca=$!
"$S" cc-b --min-gb 1 --cores 4 -- sh -c "$(holdp cc-b cc)" & pcb=$!
until_l '[ -e $T/cc.up-cc-a ] || [ -e $T/cc.up-cc-b ]'; cc_one=$?
until_l 'grep -q "cc-[ab] .*жду ядра: .*в разгоне .*cc-[ab] [34]\." "$HEAVY_SLOT_LOG"'; cc_w=$?
cc_n=$(ls "$T" | grep -c "^cc\.up-cc-[ab]$")
touch "$T/cc.go-cc-h" "$T/cc.go-cc-a" "$T/cc.go-cc-b"
wait $pch $pca $pcb
export HEAVY_SLOT_CPU_WARM=0.3
ok "по факту два допуска разом: по отдельности проходят оба (6 ≥ 4), вдвоём — один, второй ждёт ядра «в разгоне» ($cc_n из 2 сразу)" \
  "$(yes_if '[ $cc_one = 0 ] && [ $cc_w = 0 ] && [ "$cc_n" = 1 ] && [ $(grep -c "^ecc-[ab]$" "$T/cc") = 2 ]')"

# переход (совет Codex): ждёт процесс версии до T-75 (билет без «v») — слоты сверх 6 он не видит, их не выдают: из шести
# новых по факту входят пятеро (1…5, шестой — резерв пробы), шестой ждёт; старый ушёл — шестой берёт слот 7
export HEAVY_SLOT_MAX_SLOTS=6
sh -c "while [ ! -e $T/lgo.go ]; do sleep 0.05; done" & plo=$!
python3 -c "import sys, time; sys.path.insert(0, '$DIR'); import heavy_slot as H
p = int(sys.argv[1]); H._write_kv(sys.argv[2] + '/wait/99999990-%d' % p, {'label': 'lg-old', 'pid': p, 'since': int(time.time()),
    'min_gb': 30, 'ticket': 99999990, 'start': H._starttime(p), 'stage': 'очередь'})" "$plo" "$HEAVY_SLOT_DIR"
until_l '"$S" --status | grep -q "lg-old"'; lg_seen=$?
for x in 1 2 3 4 5 6; do echo "lg-$x 0.2" >> "$HEAVY_SLOT_CPU_STUB"; done
for x in 1 2 3 4 5 6; do "$S" "lg-$x" --min-gb 1 --cores 2 -- sh -c "$(hold3 $x lg)" & eval "plg_$x=$!"; done
until_l '[ "$(ups lg)" -ge 5 ]'
until_l 'grep -q "lg-. .*дополнительный слот не даю — жду слоты сверх 6: ждёт процесс старой версии" "$HEAVY_SLOT_LOG"'; lg_w=$?
lg_n=$(ups lg)
touch "$T/lgo.go"
wait $plo
until_l '[ "$(ups lg)" -ge 6 ]'; lg_up=$?
"$S" --status > "$T/lg.st"
touch "$T/go-lg"
wait $plg_1 $plg_2 $plg_3 $plg_4 $plg_5 $plg_6
unset HEAVY_SLOT_MAX_SLOTS
ok "переход: ждёт старая версия — слоты сверх 6 закрыты (вошли $lg_n из 6), ушла — шестой в слоте 7" \
  "$(yes_if '[ $lg_seen = 0 ] && [ $lg_w = 0 ] && [ "$lg_n" = 5 ] && [ $lg_up = 0 ] && grep -q "^ДЕРЖИТ: lg-. .* · слот 7$" "$T/lg.st"')"

mv -f "$T/cpugen.on" "$T/cpugen.off"
wait $pgen
export HEAVY_SLOT_CPU_FACT=0 HEAVY_SLOT_CORES_BUDGET=64
unset HEAVY_SLOT_PROCSTAT HEAVY_SLOT_CPU_STUB HEAVY_SLOT_CPU_WINDOW HEAVY_SLOT_SAMPLE HEAVY_SLOT_CPU_WARM HEAVY_SLOT_CPU_MARGIN \
  HEAVY_SLOT_CORES_OVERCOMMIT
mem 8

# T-116/доп (урок 703): удалённый платный драйвер (класс ≥ 2, порог ≤ 1 ГБ, ядер ≤ 1) допускается по ФАКТУ свободной памяти —
# без вычета неизрасходованных заявок держателей; остальные — как прежде. Держатель заявил 7 ГБ, взял 0,5: места по заявкам
# 8 − (7 − 0,5) − запас 1,5 = 0, по факту 8 ≥ 1 + 1,5.
export HEAVY_SLOT_MEM_STUB="$T/memstub"
: > "$HEAVY_SLOT_MEM_STUB"
mem 8
printf 'rm-h1 0.5\nrm-h2 0.5\nrm-h3 0.5\nrm-h4 0.5\nrm-h5 0.1\nrm-h6 0.5\nrm-h7 0.5\n' >> "$HEAVY_SLOT_MEM_STUB"
pairx rm1 rm-h1 "--min-gb 7" rm-d1 "--min-gb 1 --prio 2 --cores 1" > /dev/null; o=$(tr '\n' '|' < "$T/rm1")
ok "удалённый драйвер (класс 2, 1 ГБ, 1 ядро): держатель заявил 7, взял 0,5 — идёт параллельно по факту ($o)" \
  "$(yes_if '[ "$o" = "srm-h1|srm-d1|erm-h1|erm-d1|" ] && grep -q "rm-d1 .*взял ЛЁГКИЙ замок [0-9]* (мимо очереди и заявок): ждал [0-9.]* с, свободно 8.0 ГБ ≥ свой 1 + запас 1.5 — удалённый платный драйвер (приоритет 2, ядер 1); заявки обычных держателей не вычитаю" "$HEAVY_SLOT_LOG"')"
ok "--status: строка про удалённый драйвер и допуск по факту" \
  "$(yes_if 'grep -q "^  удалённый платный драйвер = лёгкий держатель, слота не занимает (до 24 замков за обычными; приоритет ≥ 2, порог ≤ 1 ГБ, ядер ≤ 1): по факту — войдёт, если свободно ≥ свой порог + запас 1.5 ГБ" "$T/rm1.st"')"
o=$(pairx rm2 rm-h2 "--min-gb 7" rm-d2 "--min-gb 1 --prio 1 --cores 1")
ok "тот же драйвер класса 1 — по прежнему правилу: 8 < 6,5 + 1 + 1,5, по одному ($o)" "$(yes_if '[ "$o" = "srm-h2|erm-h2|srm-d2|erm-d2|" ]')"
o=$(pairx rm3 rm-h3 "--min-gb 7" rm-d3 "--min-gb 4 --prio 2 --cores 1")
ok "класс 2, но порог 4 ГБ (не малая заявка) — по прежнему правилу, по одному ($o)" "$(yes_if '[ "$o" = "srm-h3|erm-h3|srm-d3|erm-d3|" ]')"
o=$(pairx rm4 rm-h4 "--min-gb 7" rm-d4 "--min-gb 1 --prio 2 --cores 2")
ok "класс 2, 1 ГБ, но 2 ядра (не удалённый драйвер) — по прежнему правилу, по одному ($o)" "$(yes_if '[ "$o" = "srm-h4|erm-h4|srm-d4|erm-d4|" ]')"
mem 2
o=$(pairx rm5 rm-h5 "--min-gb 1" rm-d5 "--min-gb 1 --prio 2 --cores 1")
ok "по факту, не безусловно: свободно 2 < свой 1 + запас 1,5 — удалённый драйвер ждёт, по одному ($o)" \
  "$(yes_if '[ "$o" = "srm-h5|erm-h5|srm-d5|erm-d5|" ]')"
mem 8
# обгон: голова класса 2 с порогом 6 не проходит; удалённый драйвер за ней проходит по факту — и при «закрытом» обгоне (голова
# ждёт дольше HEAVY_SLOT_BACKFILL_MIN) защита головы его не закрывает; обычный той же очереди (порог 2) — закрывает
export HEAVY_SLOT_BACKFILL_MIN=0.0002
rm_case() {   # <файл> <метка хвоста> <ключи хвоста>: rm-h6 (порог 7) держит; голова rm-hd (6, класс 2) первая; хвост — за ней
  local f=$1
  "$S" rm-h6 --min-gb 7 -- sh -c "$(hold3 h "$f")" & eval "prh_$f=$!"
  until_f "[ -e $T/up-$f-h ]"
  "$S" "rm-hd-$f" --min-gb 6 --prio 2 --cores 1 -- sh -c "echo sa >> $T/$f" & eval "prd_$f=$!"
  until_f '"$S" --status | grep -q "^  1\. rm-hd-'"$f"' "'
  # shellcheck disable=SC2086
  "$S" "$2" $3 -- sh -c "$(hold3 b "$f")" & eval "prb_$f=$!"
}
rm_case rmf rm-r1 "--min-gb 1 --prio 2 --cores 1"
until_f "[ -e $T/up-rmf-b ]"; r_up=$?
a_early=$(grep -q '^sa$' "$T/rmf" && echo 1 || echo 0)
touch "$T/go-rmf"
wait $prh_rmf $prd_rmf $prb_rmf
o=$(tr '\n' '|' < "$T/rmf")
# T-20261124-19/2 (гонка в CI 24.11: порядок sh|sb|eh|sa|eb вместо sh|sb|e?|e?|sa): лёгкий держатель слота не занимает и в допуске
# головы не участвует — его реальную память уже вычитает MemAvailable, заявка 1 ГБ в долях держателей не считается (так задумано T-19).
# Поэтому голова входит, как только ушёл rm-h6 (слот 1), и НЕ ждёт конца лёгкого: после sh|sb допустимы eh|sa|eb, eh|eb|sa, eb|eh|sa.
# Неизменно: лёгкий стартует сразу, при ещё занятом слоте 1 и ждущей голове (r_up, a_early — до команды «отпускай»); голова — только
# после ухода rm-h6 (sa строго после eh).
ok "лёгкий драйвер идёт мимо головы 6 (слот не занимает), голова входит только после ухода держателя слота 1 ($o)" \
  "$(yes_if '[ $r_up = 0 ] && [ $a_early = 0 ] && [[ "$o" =~ ^sh\|sb\|(eh\|sa\|eb|eh\|eb\|sa|eb\|eh\|sa)\|$ ]] && grep -q "rm-r1 .*взял ЛЁГКИЙ замок" "$HEAVY_SLOT_LOG" && ! grep -q "rm-r1 .*обогнал" "$HEAVY_SLOT_LOG"')"
rm_case rmg rm-r2 "--min-gb 2 --prio 2 --cores 1"
until_f "grep -q ' rm-r2 pid=[0-9]* ждёт очередь' '$HEAVY_SLOT_LOG'"
b_early=$([ -e "$T/up-rmg-b" ] && echo 1 || echo 0)
touch "$T/go-rmg"
wait $prh_rmg $prd_rmg $prb_rmg
o=$(tr '\n' '|' < "$T/rmg")
ok "контроль: обычный (порог 2) при той же закрытой защите головы не обгоняет, идёт после головы ($o)" \
  "$(yes_if '[ $b_early = 0 ] && [ "$o" = "sh|eh|sa|sb|eb|" ] && ! grep -q "rm-r2 .*обогнал" "$HEAVY_SLOT_LOG"')"
unset HEAVY_SLOT_BACKFILL_MIN HEAVY_SLOT_MEM_STUB
mem 8

# T-20261124-19 (24.11: 8 платных драйверов Salad — заявка 0,3 ГБ / 1 ядро, по факту ~0 — заняли все 8 обычных слотов, локальные задачи
# стояли 20–35 мин при 15 ГБ и 13 ядрах свободно): лёгкий держатель (класс ≥ 2, ≤ 1 ГБ, ≤ 1 ядра) слот НЕ занимает — отдельный замок за
# обычными слотами, мимо очереди и заявок. 8 лёгких + тяжёлая 9 ГБ → тяжёлая входит сразу; обычные слоты свободны; --status видит лёгких.
export HEAVY_SLOT_CPU_FACT=1 HEAVY_SLOT_MAX_SLOTS=8
mem 16
for x in 1 2 3 4 5 6 7 8; do
  "$S" "lg-d$x" --min-gb 0.3 --prio 2 --cores 1 -- sh -c "$(hold3 d$x lgt)" & eval "plg_$x=$!"
done
for x in 1 2 3 4 5 6 7 8; do until_f "[ -e $T/up-lgt-d$x ]"; done
"$S" lg-big --min-gb 9 --cores 2 -- sh -c "echo sbig >> $T/lgb; touch $T/up-lgb; while [ ! -e $T/go-lgb ]; do sleep 0.05; done; echo ebig >> $T/lgb" & plgb=$!
until_f "[ -e $T/up-lgb ]"; big_up=$?
"$S" lg-mid --min-gb 2 --cores 2 -- sh -c "echo smid >> $T/lgm; touch $T/up-lgm" & plgm=$!
until_f "[ -e $T/up-lgm ]"; mid_up=$?
"$S" --status > "$T/lg.st"
nl=$(grep -c "^ЛЁГКИЙ:" "$T/lg.st")
touch "$T/go-lgt" "$T/go-lgb"
wait $plgb $plgm
for x in 1 2 3 4 5 6 7 8; do wait $(eval echo \$plg_$x); done
ok "8 лёгких драйверов (класс 2, 0,3 ГБ, 1 ядро) + тяжёлая 9 ГБ: тяжёлая входит сразу, обычная 2 ГБ тоже ($big_up/$mid_up)" \
  "$(yes_if '[ $big_up = 0 ] && [ $mid_up = 0 ]')"
ok "--status: восемь строк ЛЁГКИЙ, обычные слоты не заняты ими ($nl)" \
  "$(yes_if '[ "$nl" = 8 ] && grep -q "^ДЕРЖИТ: lg-big " "$T/lg.st" && ! grep -q "^ДЕРЖИТ: lg-d" "$T/lg.st"')"
st=$("$S" --status)
ok "после лёгких: очередь свободна, лёгких в статусе нет" "$(yes_if 'grep -q "^СВОБОДНО" <<<"$st" && ! grep -q "^ЛЁГКИЙ:" <<<"$st"')"
# лёгкий ждёт факт: свободно 2 < 1 + запас 1,5 при обычном держателе — стоит, не лезет (память — по факту, не безусловно)
mem 2
"$S" lg-h --min-gb 1 -- sh -c "$(hold3 h lgq)" & plgh=$!
until_f "[ -e $T/up-lgq-h ]"
"$S" lg-d9 --min-gb 1 --prio 2 --cores 1 --timeout 1 -- true; rc_l=$?
ok "лёгкий при нехватке факта памяти (2 < 1 + 1,5) не лезет: таймаут 124" "$(yes_if '[ $rc_l = 124 ]')"
touch "$T/go-lgq"; wait $plgh
mem 8
export HEAVY_SLOT_CPU_FACT=0
unset HEAVY_SLOT_MAX_SLOTS

# T-162: отсчёт ожидания головы — от прихода процесса в очередь, а не от момента, как билет стал первым. Голова (порог 6) ждёт дольше окна
# обгона; приходит старший класс (становится первым), уходит по таймауту — прежняя голова снова первая, и счётчик НЕ обнуляется: мелкий за
# ней не обгоняет (раньше окно открывалось заново — поток мелких держал большую задачу часами, 94 мин при «ждёт 11 мин из 20»)
export HEAVY_SLOT_MEM_STUB="$T/memstub"
: > "$HEAVY_SLOT_MEM_STUB"
echo "rh-h 2" >> "$HEAVY_SLOT_MEM_STUB"           # держатель 4 ГБ взял 2: место мелкому 8 − (4 − 2) − 1,5 = 4,5, голове 6 — нет
mem 8
export HEAVY_SLOT_BACKFILL_MIN=0.0167             # ≈ 1 с
"$S" rh-h --min-gb 4 -- sh -c "$(hold3 h rhs)" & prh=$!
until_f "[ -e $T/up-rhs-h ]"
"$S" rh-a --min-gb 6 --prio 1 -- sh -c "echo sa >> $T/rhs" & pra=$!
until_f '"$S" --status | grep -q "^  1\. rh-a "'
sleep 1.4                                          # голова ждёт дольше окна обгона
"$S" rh-b --min-gb 6 --prio 2 --timeout 1 -- true; rc_b=$?     # старший класс встал первым и ушёл по таймауту: голова rh-a снова первая
"$S" rh-t --min-gb 2 -- sh -c "$(hold3 b rhs)" & prt=$!
# T-20261125-90: голова класса 1 — младшие её не обгоняют и до окна, отказ пишется строкой «не обгоняю голову» (после hold_max_wait_min — прежняя «обгон закрыт»)
until_f 'grep -qE "rh-t .*(обгон закрыт: голова rh-a ждёт|не обгоняю голову rh-a)" "$HEAVY_SLOT_LOG"'; closed=$?
t_early=$([ -e "$T/up-rhs-b" ] && echo 1 || echo 0)
"$S" --status > "$T/rhs.st"
touch "$T/go-rhs"
wait $prh $pra $prt
unset HEAVY_SLOT_BACKFILL_MIN HEAVY_SLOT_MEM_STUB
o=$(tr '\n' '|' < "$T/rhs")
ok "голова не голодает: ждала дольше окна, старший класс пришёл и ушёл — счётчик не обнулился, мелкий не обгоняет, голова идёт первой ($o)" \
  "$(yes_if '[ $rc_b = 124 ] && [ $closed = 0 ] && [ $t_early = 0 ] && [ "$o" = "sh|eh|sa|sb|eb|" ] && ! grep -q "rh-t .*обогнал" "$HEAVY_SLOT_LOG"')"
mem 8

# T-20261125-90: голова старшего класса не обгоняется младшими; заказ покупателя — класс 3; драйвер с тяжёлой бронью — предупреждение в --status.
# (25.11 заказы «Фото по кнопке» — класс 1, 8 ГБ — ждали 20+ мин: обычные по 1–3 ГБ брали освободившуюся память.)
export HEAVY_SLOT_MEM_STUB="$T/memstub-90"
: > "$HEAVY_SLOT_MEM_STUB"
echo "hp-h 2" >> "$HEAVY_SLOT_MEM_STUB"           # держатель 4 ГБ взял 2: место мелкому 8 − (4 − 2) − 1,5 = 4,5, голове 6 — нет
mem 8
"$S" hp-h --min-gb 4 -- sh -c "$(hold3 h hps)" & prh=$!
until_f "[ -e $T/up-hps-h ]"
"$S" hp-a --min-gb 6 --prio 1 -- sh -c "echo sa >> $T/hps" & pra=$!
until_f '"$S" --status | grep -q "^  1\. hp-a "'
"$S" hp-t --min-gb 2 -- sh -c "$(hold3 b hps)" & prt=$!
until_f 'grep -q "hp-t .*не обгоняю голову hp-a" "$HEAVY_SLOT_LOG"'; hold_say=$?
t_early=$([ -e "$T/up-hps-b" ] && echo 1 || echo 0)
"$S" --status > "$T/hps.st"
touch "$T/go-hps"
wait $prh $pra $prt
o=$(tr '\n' '|' < "$T/hps")
ok "голова класса 1 (порог 6, не проходит): обычный (порог 2, проходит) её НЕ обгоняет, идёт после неё ($o); в журнале «не обгоняю голову», в --status строка ГОЛОВА СТАРШЕГО КЛАССА" \
  "$(yes_if '[ $hold_say = 0 ] && [ $t_early = 0 ] && [ "$o" = "sh|eh|sa|sb|eb|" ] && ! grep -q "hp-t .*обогнал" "$HEAVY_SLOT_LOG" && grep -q "^ГОЛОВА СТАРШЕГО КЛАССА: hp-a (класс 1)" "$T/hps.st"')"

: > "$HEAVY_SLOT_MEM_STUB"
echo "hq-h 2" >> "$HEAVY_SLOT_MEM_STUB"
"$S" hq-h --min-gb 4 -- sh -c "$(hold3 h hqs)" & prh=$!
until_f "[ -e $T/up-hqs-h ]"
"$S" hq-a --min-gb 6 --prio 1 -- sh -c "echo sa >> $T/hqs" & pra=$!
until_f '"$S" --status | grep -q "^  1\. hq-a "'
"$S" hq-t --min-gb 2 --prio 1 -- sh -c "$(hold3 b hqs)" & prt=$!
until_f "[ -e $T/up-hqs-b ]"; same_up=$?
touch "$T/go-hqs"
wait $prh $pra $prt
ok "тот же класс обгоняет, как прежде: хвост класса 1 (порог 2) идёт рядом с держателем, не дожидаясь головы ($same_up)" \
  "$(yes_if '[ $same_up = 0 ] && grep -q "hq-t .*обогнал голову hq-a" "$HEAVY_SLOT_LOG"')"

: > "$HEAVY_SLOT_MEM_STUB"
echo "hr-h 2" >> "$HEAVY_SLOT_MEM_STUB"
HEAVY_SLOT_HOLD_PRIO=0 "$S" hr-h --min-gb 4 -- sh -c "$(hold3 h hrs)" & prh=$!
until_f "[ -e $T/up-hrs-h ]"
HEAVY_SLOT_HOLD_PRIO=0 "$S" hr-a --min-gb 6 --prio 1 -- sh -c "echo sa >> $T/hrs" & pra=$!
until_f '"$S" --status | grep -q "^  1\. hr-a "'
HEAVY_SLOT_HOLD_PRIO=0 "$S" hr-t --min-gb 2 -- sh -c "$(hold3 b hrs)" & prt=$!
until_f "[ -e $T/up-hrs-b ]"; off_up=$?
touch "$T/go-hrs"
wait $prh $pra $prt
unset HEAVY_SLOT_MEM_STUB
ok "правило выключается (hold_min_prio 0 / HEAVY_SLOT_HOLD_PRIO=0): обычный обгоняет голову класса 1, как до T-90 ($off_up)" \
  "$(yes_if '[ $off_up = 0 ] && grep -q "hr-t .*обогнал голову hr-a" "$HEAVY_SLOT_LOG"')"
mem 8

"$S" oc-hold -- sh -c "$(gate oc-go)" & pch=$!
until_held
nt0=0; nt0=$(nt)
"$S" oc-2 --prio 2 -- sh -c "echo p2 >> $T/order-oc" & pc2=$!; until_f '[ $(nt) -ge 1 ]'
"$S" oc-3 --prio 3 -- sh -c "echo p3 >> $T/order-oc" & pc3=$!; until_f '[ $(nt) -ge 2 ]'
touch "$T/oc-go"
wait $pch $pc2 $pc3
o=$(tr '\n' '|' < "$T/order-oc")
oc=$(python3 -c "import sys; sys.path.insert(0, '$DIR'); import heavy_slot as h; print(h.order_class())")
ok "заказ покупателя (класс $oc из правил) идёт раньше «Обустроить» (2), пришедшего раньше ($o)" "$(yes_if '[ "$oc" = 3 ] && [ "$o" = "p3|p2|" ]')"

fn=$(python3 - "$DIR" <<'PYEOF'
import sys, time
sys.path.insert(0, sys.argv[1])
import heavy_slot as h
old = {"prio": "0", "since": str(time.time() - 99999)}
t = [(1, "x", {"pid": "5", "min_gb": "2", "prio": "0", "since": str(time.time())}), (2, "y", {"pid": "6", "min_gb": "2", "prio": "1", "since": str(time.time())})]
h._tickets = lambda d, clean=False: t
print(h._cls(old, time.time(), 60.0), h._fits_now("d", 99, 4.5)["pid"], h._fits_now("d", 99, 4.5, min_cls=1)["pid"], h._fits_now("d", 99, 4.5, min_cls=2))
PYEOF
)
ok "старение поднимает только до 2: ждущий обычный не становится заказом (3); _fits_now: младший класс не в счёт при min_cls ($fn)" "$(yes_if '[ "$fn" = "2 5 6 None" ]')"

export HEAVY_SLOT_DRIVER_WARN_S=0
"$S" dr-h --min-gb 6 --cores 1 -- sh -c "$(gate dr-go)" & pdr=$!
until_f '"$S" --status | grep -q "ДРАЙВЕР С ТЯЖЁЛОЙ БРОНЬЮ: заявка 6 ГБ"'; dr_warn=$?
touch "$T/dr-go"
wait $pdr
"$S" dr-c --min-gb 6 --cores 2 -- sh -c "$(gate dr-go2)" & pdc=$!
until_f '"$S" --status | grep -q "^ДЕРЖИТ: dr-c .* работает"'; dr_up=$?
sleep 0.3
dr_ctl=$("$S" --status | grep -c "ДРАЙВЕР С ТЯЖЁЛОЙ БРОНЬЮ")
touch "$T/dr-go2"
wait $pdc
unset HEAVY_SLOT_DRIVER_WARN_S
ok "--status: драйвер (1 ядро, факт < 1 ГБ) с заявкой 6 ГБ — строка ДРАЙВЕР С ТЯЖЁЛОЙ БРОНЬЮ с --rebook; та же заявка при 2 ядрах (как photo-render) — без неё ($dr_warn/$dr_up/$dr_ctl)" \
  "$(yes_if '[ $dr_warn = 0 ] && [ $dr_up = 0 ] && [ "$dr_ctl" = 0 ]')"
mem 8

# T-20261120-162: команда оставила осиротевшего потомка (так Xvfb от xvfb-run держал слот часами) — после ЕЁ нормального конца слот
# свободен сразу: LOCK_UN в finally отпускает замок для всех копий fd; следующий берёт без ожидания, фантома «замок без записи» нет
"$S" t-orph -- sh -c "sleep 30 & echo \$! > $T/orph.pid"; rc=$?
orph=$(cat "$T/orph.pid" 2>/dev/null)
st=$("$S" --status)
ok "осиротевший потомок команды слот НЕ держит: после конца команды очередь свободна, фантома нет" \
  "$(yes_if '[ $rc = 0 ] && [ -n "$orph" ] && kill -0 "$orph" 2>/dev/null && grep -q "^СВОБОДНО" <<<"$st" && ! grep -q "унаследовали" <<<"$st"')"
"$S" t-after --timeout 3 -- true; rc=$?
ok "…и следующий задачу берёт сразу (rc 0, не 124)" "$(yes_if '[ $rc = 0 ]')"
[ -n "$orph" ] && kill "$orph" 2>/dev/null; true

# T-20261125-74 (урок 875): снять СВОЙ билет без kill; билет живого, но не бьющегося процесса очередь снимает сама
# 1) держатель слота 1 ждёт ПАМЯТЬ → --cancel возвращает слот, rc 125, команда не стартовала
mem 1
"$S" cx-mem --min-gb 5 --timeout 30 -- sh -c "echo ran >> $T/cx.mem" &
pcm=$!
until_f 'grep -q "cx-mem .*держит очередь, ждёт память" "$HEAVY_SLOT_LOG"'
out=$("$S" --cancel cx-mem); rc_c=$?
wait $pcm; rc_m=$?
ok "--cancel держателя, ждущего память: rc 0, процесс вышел сам с rc 125, команда не запускалась, слот свободен" \
  "$(yes_if '[ $rc_c = 0 ] && [ $rc_m = 125 ] && [ ! -e $T/cx.mem ] && grep -q "^ОТМЕНЕНО: cx-mem .*ждёт память" <<<"$out" && "$S" --status | grep -q "^СВОБОДНО"')"
mem 8
# 2) ожидающий в очереди → билет снят сразу, голова идёт дальше; идущего с командой и неизвестного — отказ / не найден
"$S" cx-hold -- sh -c "$(holdp 1 cx)" &
pch=$!
until_f "[ -e $T/cx.up-1 ]"
"$S" cx-w1 --timeout 30 -- sh -c "echo w1 >> $T/cx.run" &
pc1=$!
until_f '"$S" --status | grep -q "^ЖДУТ: 1"'
"$S" cx-w2 --timeout 30 -- sh -c "echo w2 >> $T/cx.run" &
pc2=$!
until_f '"$S" --status | grep -q "^ЖДУТ: 2"'
out=$("$S" --cancel cx-hold); rc_h=$?
ok "--cancel идущего с командой: отказ (rc 3, «ВЫПОЛНЯЕТ»), держатель не тронут" \
  "$(yes_if '[ $rc_h = 3 ] && grep -q "ВЫПОЛНЯЕТ" <<<"$out" && kill -0 $pch 2>/dev/null')"
"$S" --cancel нет-такого >/dev/null 2>&1; rc_n=$?
ok "--cancel неизвестной метки: rc 1 (не найден)" "$(yes_if '[ $rc_n = 1 ]')"
out=$("$S" --cancel cx-w1); rc_c=$?
wait $pc1; rc_1=$?
st=$("$S" --status)
ok "--cancel ожидающего: билет снят сразу (ЖДУТ: 1), процесс вышел сам с rc 125, без kill" \
  "$(yes_if '[ $rc_c = 0 ] && [ $rc_1 = 125 ] && grep -q "^ОТМЕНЕНО: cx-w1 " <<<"$out" && grep -q "^ЖДУТ: 1" <<<"$st" && [ ! -e $T/cx.run ]')"
touch "$T/cx.go-1"
wait $pch; wait $pc2; rc_2=$?
o=$(tr '\n' '|' < "$T/cx.run")
ok "после отмены следующий проходит, отменённый не запускался ($o)" "$(yes_if '[ $rc_2 = 0 ] && [ "$o" = "w2|" ]')"
ok "метка отмены убрана вышедшим процессом" "$(yes_if '[ -z "$(ls $HEAVY_SLOT_DIR/cancel 2>/dev/null)" ]')"
# 3) билет живого, но НЕ бьющегося процесса (остановлен) очередь снимает сама; очнувшийся встаёт в конец заново
export HEAVY_SLOT_BEAT=0.1 HEAVY_SLOT_BEAT_STALE=2
"$S" sb-hold -- sh -c "$(holdp 1 sb)" &
psh=$!
until_f "[ -e $T/sb.up-1 ]"
"$S" sb-w1 --timeout 40 -- sh -c "echo w1 >> $T/sb.run" &
ps1=$!
until_f '"$S" --status | grep -q "^ЖДУТ: 1"'
"$S" sb-w2 --timeout 40 -- sh -c "echo w2 >> $T/sb.run" &
ps2=$!
until_f '"$S" --status | grep -q "^ЖДУТ: 2"'
kill -STOP $ps1
sleep 3.2
st=$("$S" --status)
ok "живой, но не бьющийся ожидающий снят из очереди сам (ЖДУТ: 1), без kill" "$(yes_if 'grep -q "^ЖДУТ: 1" <<<"$st" && ! grep -q "sb-w1 · pid" <<<"$st"')"
touch "$T/sb.go-1"
until_f "[ -e $T/sb.run ]"
o1=$(tr '\n' '|' < "$T/sb.run")
kill -CONT $ps1
wait $psh; wait $ps2; wait $ps1; rc_s1=$?
o=$(tr '\n' '|' < "$T/sb.run")
ok "следующий прошёл мимо замершей головы ($o1); очнувшаяся голова увидела, что билета нет, встала заново и выполнилась ($o)" \
  "$(yes_if '[ "$o1" = "w2|" ] && [ "$o" = "w2|w1|" ] && [ $rc_s1 = 0 ] && grep -q "sb-w1 .*билет снят (нет биения" "$HEAVY_SLOT_LOG"')"
unset HEAVY_SLOT_BEAT HEAVY_SLOT_BEAT_STALE
mem 8

# T-20261125-90/2 (живая проверка 25.11 16:33): служба держит warm-prep (8 ГБ) и сама же ждёт заказ класса 3 (8 ГБ) — брала собственную бронь против себя, голова «не проходила по памяти»,
# защита головы открывалась (бронь долго держит — прогноз «не в окне»), и обычная задача (класс 0) обгоняла заказ. Бронь своего же процесса (тот же pid/предок/потомок) не считается против него.
export HEAVY_SLOT_MEM_STUB="$T/memstub-902"
: > "$HEAVY_SLOT_MEM_STUB"
echo "sw-warm 0.2" >> "$HEAVY_SLOT_MEM_STUB"
export HEAVY_SLOT_HEAD_ETA_MIN=0.03              # окно прогноза 1,8 с: warm-prep, державший дольше, «не в окне» — как служба держит часами
mem 14
python3 -c "
import os, sys, time
sys.path.insert(0, '$DIR'); import heavy_slot as H
with H.heavy_slot('sw-warm', min_gb=8):
    open('$T/sw.up', 'w').close()
    time.sleep(4)
    os.environ.pop('HEAVY_SLOT_HELD', None)           # поток службы звал слот сам, не как потомок под слотом
    t = time.time()
    with H.heavy_slot('sw-ord', min_gb=8, prio=3, timeout=20):
        open('$T/sw.dt', 'w').write('%.2f' % (time.time() - t))
        while not os.path.exists('$T/sw.go'):
            time.sleep(0.05)
" & psw=$!
until_f "[ -e $T/sw.up ]"
sleep 4.6
"$S" sw-b --min-gb 2 -- sh -c "echo b >> $T/sw.b" & psb=$!
until_f "[ -e $T/sw.dt ]"; got_dt=$?
dt=$(cat "$T/sw.dt" 2>/dev/null || echo 99)
touch "$T/sw.go"
wait $psw $psb
unset HEAVY_SLOT_MEM_STUB HEAVY_SLOT_HEAD_ETA_MIN
ok "бронь своего процесса не считается против него: держатель A (warm-prep 8) сам ждёт заказ класса 3 (8) — берёт сразу ($dt с, не ждёт A), младший B (класс 0) его не обгоняет" \
  "$(yes_if '[ $got_dt = 0 ] && awk -v x="$dt" "BEGIN{exit !(x < 2.0)}" && ! grep -q "sw-b .*обогнал голову sw-ord" "$HEAVY_SLOT_LOG"')"
mem 8
r=$(python3 -c "
import sys; sys.path.insert(0, '$DIR'); import heavy_slot as H
print(H.task_type('photo-render-abfc0fd5'), H.task_type('photo-render-76e91455'), H.task_type('t51-look'), H.task_type('pm5x-135772'))
print(H.task_type('t2485-06G-off-366429'), H.task_type('t2487-C5-06-455399389'), H.task_type('t2487-big6-C2'), H.task_type('t2485-06H-iw-604609'))
rows = [{'type': 'photo-render', 'hold_s': 1.2, 'peak_gb': 1.4}] * 3 + [{'type': 'other', 'hold_s': 1.2, 'peak_gb': 1.4}] * 3
print(len(H._counted(rows, 'photo-render')), len(H._counted(rows, 'other')), round(H.eff_threshold('/x', 'photo-render', 8.0, rows)[0], 2))
")
ok "тип заказа без хеша, замер короткого шага засчитывается: «photo-render photo-render look pm5x»; хвост снимается один раз (t2487-C5-06-455399389 → c5-06, t2487-big6-C2 → big6-c, как до правки); 3 замера photo-render по 1,4 ГБ → порог 2,1 из 8, чужой короткий тип не считается ($(tr '\n' '/' <<<"$r"))" \
  "$(yes_if '[ "$r" = "photo-render photo-render look pm5x
06g-off c5-06 big6-c 06h-iw
3 0 2.1" ]')"

st=$("$S" --status)
ok "после всех: очередь свободна, ожидающих нет" "$(yes_if 'grep -q "^СВОБОДНО" <<<"$st" && grep -q "^ЖДУТ: 0" <<<"$st"')"

if [ "$fails" = 0 ]; then echo "heavy-slot selftest: OK"; exit 0; fi
echo "heavy-slot selftest: $fails FAIL"; exit 1
