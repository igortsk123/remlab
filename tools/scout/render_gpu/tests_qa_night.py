"""Тесты НОЧНОГО ШАГА сторожа без рендера (`qa_night.py`, T-20261118-03/8): порядок и вердикты, брак по классам и слотам, дубль сцены, сбой сборки не роняет ночь, «снимок не принят» — своя строка,
потолок времени («не дошли»), память результатов (та же сцена и сторож — заново не собираем; сменился сторож — собираем), журнал пишется сразу, сводка и last.json, снимок тура по `pid`.
Без сети, Node и Chromium: сборка сцены — подмена, которая кладёт готовый мини-мир из `test_frame_qa._mk_world`.

Запуск: python tools/scout/render_gpu/tests_qa_night.py   (код 0 — чисто)"""
import os as _rt_os  # noqa: E402
import sys as _rt_sys  # noqa: E402
_rt_sys.path.append(_rt_os.path.join(_rt_os.path.dirname(_rt_os.path.abspath(__file__)), '..'))
import remlab_tmp  # noqa: E402,I001  — временное теста на диске и с уборкой при выходе (T-20261107-13)
remlab_tmp.use('tests_qa_night')
import contextlib
import functools
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
PROBE = os.path.join(SCOUT, 'cycles_probe')
TMP = tempfile.mkdtemp(prefix='qa-night-test-')
os.environ.update(RENDER_WORK=os.path.join(TMP, 'rwork'), RENDER_PREP_CACHE=os.path.join(TMP, 'prep'))
sys.path[:0] = [SCOUT, HERE, PROBE]
import qa_night as N  # noqa: E402
import render_exec as RE  # noqa: E402
import test_frame_qa as TF  # noqa: E402
import frame_qa as Q  # noqa: E402

BAD = []


def ok(name, cond):
    print(('OK   ' if cond else 'FAIL ') + name)
    if not cond:
        BAD.append(name)


# ——— миры: чистый, с потерей дивана в собранной сцене
WORLDS = {}
tx_by = {}
for name, kw in (('clean', {}), ('bad', {'drop_obj': True})):
    d = os.path.join(TMP, 'world-' + name)
    tx_by[d] = TF._mk_world(d, **kw)
    WORLDS[name] = d
orig_pf = Q.preflight


class QS:
    """Сторож с настоящей предпроверкой; путь к ткани — по миру, из которого собрана сцена."""
    load_rules = staticmethod(Q.load_rules)

    @staticmethod
    def preflight(dump, export, scene, rules=None):
        w = next(w for w in tx_by if dump.startswith(os.path.join(TMP, 'jobs')) and open(os.path.join(dump, '.world')).read() == w)
        return orig_pf(dump, export, scene, textile_path=tx_by[w], rules=rules)


class FakeEx:
    work = os.path.join(TMP, 'rwork')

    def __init__(self, clock=None, step=0.0):
        self.prepared, self.clock, self.step = [], clock, step

    def _prep_key(self, snap, bundle, pr):
        return 'pk-' + snap['scene_hash']

    def _bundle(self, log):
        return 'bundle'

    def _job_dir(self, prefix, snap):
        return os.path.join(TMP, 'jobs', prefix + snap['scene_hash'][:8])

    def _prepare(self, snap, job, log, pr, progress, timing):
        self.prepared.append(snap['scene_hash'])
        if self.clock:
            self.clock.t += self.step
        if snap.get('boom'):
            raise RE.RenderError('export_failed', 'ру', 'en')
        w = WORLDS[snap['world']]
        shutil.copytree(os.path.join(w, 'dump'), os.path.join(job, 'dump'))
        shutil.copytree(os.path.join(w, 'scene'), os.path.join(job, 'scene'))
        open(os.path.join(job, 'dump', '.world'), 'w').write(w)
        timing['prep_hit'] = 0
        return os.path.join(job, 'dump')


class Clock:
    t = 1_800_000_000.0

    def __call__(self):
        return self.t


@contextlib.contextmanager
def noslot(label, pr, timeout=None):
    yield {'waited_s': 0}


def snap(h, world='clean', **kw):
    return {'scene_hash': h * 64 if len(h) == 1 else (h + '0' * 64)[:64], 'world': world, **kw}


def night(ex, out, state=None, use_state=True, clock=None):
    return N.Night(ex, QS, Q.load_rules(), out, state if state is not None else {}, use_state, now=clock or Clock(), log=lambda *_: None, slot=noslot)


def rows(path):
    L = open(path, encoding='utf-8').read().splitlines()
    return [dict(zip(L[0].split('\t'), x.split('\t'))) for x in L[1:]]


PR = {'min_gb': 6}
RE.preset = lambda: PR

# ——— 1. порядок, вердикты, дубль, сбой, «не принят»
SC = [('demo', 'demo/set1', snap('a')), ('demo', 'demo/set4', snap('b', 'bad')), ('tour', 'tour:T1/set1', snap('a')),
      ('tour', 'tour:T1/bed', snap('c', boom=True)), ('tour', 'tour:T2/bed', snap('c', boom=True)), ('tour', 'tour:T1/bed2', snap('d'))]
REJ = [('tour', 'tour:T1/trial-living-2', 'bad_snapshot')]
out1 = os.path.join(TMP, 'o1')
ex = FakeEx()
n = night(ex, out1)
s = n.run(SC, 40, REJ)
R = rows(n.tsv)
v = [r['вердикт'] for r in R]
if os.environ.get('QA_DEBUG'):
    print(*[(r['метка'], r['вердикт'], r['брак (класс слот)'], r['предупреждения'], r['примечание']) for r in R], sep='\n')
ok('в журнале строка на каждую комнату, порядок «/demo → туры» сохранён', [r['метка'] for r in R][1:] == [x[1] for x in SC] and R[0]['вердикт'] == 'не принят')
ok('чистая комната — «чисто»; потеря дивана в сцене — «БРАК» с классом и слотом', v[1] == 'чисто' and v[2] == 'БРАК' and 'NOT_IN_SCENE' in R[2]['брак (класс слот)'] and 'диван#0' in R[2]['брак (класс слот)'])
ok('та же сцена в туре — «как <метка>» без второй сборки', R[3]['вердикт'] == 'чисто' and 'как demo/set1' in R[3]['примечание'] and ex.prepared.count(snap('a')['scene_hash']) == 1)
ok('сбой сборки — «не собрано» с причиной, ночь идёт дальше; дубль сбойной сцены пробует сам', R[4]['вердикт'] == 'не собрано' and 'RenderError' in R[4]['примечание'] and R[5]['вердикт'] == 'не собрано'
   and ex.prepared.count(snap('c')['scene_hash']) == 2 and R[6]['вердикт'] == 'чисто')
ok('снимок не принят — своя строка «не принят», а не «чисто»', R[0]['вердикт'] == 'не принят' and 'bad_snapshot' in R[0]['примечание'])
ok('каталоги заданий убраны после проверки', not os.path.isdir(os.path.join(TMP, 'jobs')) or not os.listdir(os.path.join(TMP, 'jobs')))
ok('сводка: счётчики и брак по классам со слотом и меткой', s['counts'] == {'не принят': 1, 'чисто': 3, 'БРАК': 1, 'не собрано': 2}
   and 'NOT_IN_SCENE' in s['by_code'] and 'demo/set4' in s['by_code']['NOT_IN_SCENE'][0] and s['brak'][0]['slot'] == 'диван#0')
buf = io.StringIO()
N.print_summary(s, lambda x: buf.write(x + '\n'))
ok('сводка в stdout: числа и строка по классу', 'БРАК 1' in buf.getvalue() and 'БРАК NOT_IN_SCENE: 1' in buf.getvalue() and 'снимок не принят 1' in buf.getvalue())

# ——— 2. память результатов
state: dict = {}
ex2 = FakeEx()
night(ex2, os.path.join(TMP, 'o2'), state).run(SC[:2], 40)
ok('результаты запомнены по ключу сцены и версии сторожа', len(state) == 2)
ex3 = FakeEx()
n3 = night(ex3, os.path.join(TMP, 'o3'), state)
n3.run(SC[:2], 40)
R3 = rows(n3.tsv)
ok('вторая ночь той же сценой и сторожем: сборки нет, вердикты из памяти (в том числе БРАК)', ex3.prepared == [] and [r['сборка'] for r in R3] == ['из памяти'] * 2 and R3[1]['вердикт'] == 'БРАК')
real_sig = RE.qa_signature
RE.qa_signature = lambda: 'другой-сторож'
ex4 = FakeEx()
night(ex4, os.path.join(TMP, 'o4'), state).run(SC[:2], 40)
RE.qa_signature = real_sig
ok('сменился сторож (подпись) — комнаты собираются и проверяются заново', len(ex4.prepared) == 2)
ex5 = FakeEx()
night(ex5, os.path.join(TMP, 'o5'), state, use_state=False).run(SC[:2], 40)
ok('--no-state: память не берём', len(ex5.prepared) == 2)

# ——— 3. потолок времени
clk = Clock()
ex6 = FakeEx(clk, 600.0)          # каждая сборка «длится» 10 мин
n6 = night(ex6, os.path.join(TMP, 'o6'), clock=clk)
many = [('demo' if i < 2 else 'tour', f'room{i}', snap(chr(ord('e') + i))) for i in range(6)]
s6 = n6.run(many, 15)
R6 = rows(n6.tsv)
ok('потолок 15 мин при 10 мин на комнату: сделаны две (после второй время вышло), остальные «не дошли»', [r['вердикт'] for r in R6] == ['чисто', 'чисто'] + ['не дошли'] * 4 and len(ex6.prepared) == 2)
ok('«не дошли» не считаются проверенными и не пишутся в память', s6['counts'].get('не дошли') == 4 and len(n6.state) == 2)
ok('журнал дописывается сразу: файл с шапкой и строками есть без финала', open(n6.tsv, encoding='utf-8').read().startswith('время\t'))

# ——— 4. main: правила (потолок — данные), last.json, коды выхода
out7 = os.path.join(TMP, 'o7')
os.environ['QA_NIGHT_STATE'] = os.path.join(TMP, 'st7.json')
N.STATE_FILE = os.environ['QA_NIGHT_STATE']
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = N.main(['--out', out7], ex=FakeEx(), scenes_fn=lambda: (SC[:2], REJ), qa=QS, slot=noslot)
last = json.load(open(os.path.join(out7, 'last.json'), encoding='utf-8'))
ok('main: код 0, last.json с итогом и списком брака, состояние сохранено', rc == 0 and last['counts']['БРАК'] == 1 and last['brak'][0]['code'] == 'NOT_IN_SCENE' and os.path.isfile(N.STATE_FILE))
ok('потолок времени и охват туров — данные правил сторожа', Q.load_rules()['night']['maxMinutes'] > 0 and 'toursMax' in Q.load_rules()['night'] and last['max_minutes'] == Q.load_rules()['night']['maxMinutes'])
with contextlib.redirect_stdout(io.StringIO()):
    ok('нет комнат — код 2', N.main(['--out', out7], ex=FakeEx(), scenes_fn=lambda: ([], []), qa=QS) == 2)
    ok('--list ничего не собирает', N.main(['--list'], ex=FakeEx(), scenes_fn=lambda: (SC[:2], REJ), qa=QS) == 0)

# ——— 5. публичный бандл тура: заказ называет товар ключом `pid` (T-20261118-03/9), без подмен данных
import render_snapshot as RS  # noqa: E402
pa = 'p1:' + 'a' * 24
tour = {'apartment_id': 't', 'build': 'b', 'room': {'w': 400, 'd': 300}, 'rules': {}, 'rooms_geo': {}, 'variants': [{'id': 'tv', 'room_id': 'living', 'style': 'x', 'cams': [
    {'name': 'C1', 'x': 50, 'y': 40, 'rot': 105, 'fov': 90}, {'name': 'C2', 'x': 300, 'y': 200, 'rot': -69, 'fov': 90}], 'decor': [],
    'items': [{'role': 'ковёр', 'x': 200, 'y': 150, 'rot': 0, 'w': 230, 'd': 160, 'h': 1, 'sku': {'name': 'К', 'msid': None, 'pid': pa, 'w': 230, 'd': 160, 'h': 1}}]}]}
okk, badd = N.snaps(tour, 'tour', 'T')
ok('тур с `pid` (ковёр без msid и sid) — снимок принят как есть, без подмены `sid`', len(okk) == 1 and not badd)
old_tour = json.loads(json.dumps(tour))
del old_tour['variants'][0]['items'][0]['sku']['pid']
okk, badd = N.snaps(old_tour, 'tour', 'T')
ok('тур до `pid`: ковёр без ключа — снимок принят по `ref` (плоский предмет: данные из бандла)', okk and not badd)
sofa_tour = json.loads(json.dumps(tour))
sofa_tour['variants'][0]['items'] = [{'role': 'диван', 'x': 200, 'y': 150, 'rot': 0, 'w': 200, 'd': 90, 'h': 80, 'sku': {'name': 'Д', 'msid': 'm1', 'w': 200, 'd': 90, 'h': 80}}]
okk, badd = N.snaps(sofa_tour, 'tour', 'T')
ok('тур до `pid`: мебель с меш-ключом, но без `pid` — «не принят» (bad_item): живой дефект виден ночью, а не прячется', not okk and badd and badd[0][2] == 'bad_item')

# ——— 5б. ложные отказы (20.12: 843 пустые комнаты туров и 320 комнат уже снятых туров числились «не принят»)
def empty(state, problem=None, vid='tv'):
    d = json.loads(json.dumps(tour))
    d['variants'] = [{'id': vid, 'room_id': 'living', 'items': [], 'furniture_state': state, **({'furniture_problem': problem} if problem else {})}]
    return d


got = [N.snaps(empty(st, pr), 'tour', 'T')[1][0][2] for st, pr in (('awaiting_confirm', None), ('failed', {'code': 'no_products'}), ('failed', {'codes': ['style_rejected']}))]
ok(f'пустая комната тура без мебели — не отказ снимка, а «без мебели» с причиной ({got})', got == ['no_furniture:awaiting_confirm', 'no_furniture:failed:no_products', 'no_furniture:failed:style_rejected'])
ok('пустая комната «ready» в туре и пустая комната /demo — по-прежнему «не принят»', N.snaps(empty('ready'), 'tour', 'T')[1][0][2] == 'bad_snapshot' and N.snaps(empty('awaiting_confirm'), 'demo', 'demo')[1][0][2] == 'bad_snapshot')

import showcase_assets as SA  # noqa: E402
root = os.path.join(TMP, 'reissue')
mixed = json.loads(json.dumps(sofa_tour))          # в туре есть и принятая комната, и отказ, и пустая
mixed['variants'] = [tour['variants'][0], {**sofa_tour['variants'][0], 'id': 'sofa'}, empty('awaiting_check', vid='empty')['variants'][0]]
for i, (tid, d) in enumerate((('AAAAAAAAlive', mixed), ('BBBBBBBBgone', mixed), ('CCCCCCCCmute', mixed), ('DDDDDDDDmute', mixed), ('EEEEEEEEmute', mixed), ('FFFFFFFFfine', tour))):
    p = os.path.join(root, 'run', tid)
    os.makedirs(p)
    json.dump(d, open(os.path.join(p, 'bundle-new.json'), 'w'))
    os.utime(os.path.join(p, 'bundle-new.json'), (2_000_000 - i, 2_000_000 - i))          # порядок туров: по свежести
SA.DEMO_DATA, SA.REISSUE_ROOT = os.path.join(TMP, 'net-demo.json'), root
asked, said = [], []


def fake_gone(tid):
    asked.append(tid[:1])
    return {'A': False, 'B': True}.get(tid[:1])


okk, badd = N.build_scenes(0, False, said.append, gone=fake_gone)
codes = {lb: c for _, lb, c in badd}
ok(f'спрашиваем только про туры с отказом; сайт дважды молчит — больше не спрашиваем ({asked})', asked == ['A', 'B', 'C', 'D'] and any('не отвечает' in x for x in said))
ok('открытый тур: отказ остаётся отказом, принятая комната проверяется', codes['tour:AAAAAAAA/sofa'] == 'bad_item' and any(lb == 'tour:AAAAAAAA/tv' for _, lb, _ in okk))
ok('снятый тур: все комнаты «тур снят», в сборку не идут', codes['tour:BBBBBBBB/sofa'] == 'tour_gone:bad_item' and codes['tour:BBBBBBBB/tv'] == 'tour_gone' and not any('BBBBBBBB' in lb for _, lb, _ in okk))
ok('не узнали, открыт ли тур, — отказ не прячем', codes['tour:CCCCCCCC/sofa'] == codes['tour:EEEEEEEE/sofa'] == 'bad_item')

n10 = night(FakeEx(), os.path.join(TMP, 'o10'))
s10 = n10.run([], 40, badd)
buf = io.StringIO()
N.print_summary(s10, lambda x: buf.write(x + '\n'))
ok(f'в журнале и сводке «без мебели» и «тур снят» — отдельно от «не принят» ({s10["counts"]})', s10['counts'] == {'не принят': 4, 'без мебели': 5, 'тур снят': 2}
   and 'снимок не принят 4' in buf.getvalue() and 'без мебели 5 (из них подбор не удался 0), тур снят 2' in buf.getvalue())


def answer(code, body):
    def opener(req, timeout=None):
        if code == 200:
            return io.BytesIO(body)
        if code is None:
            raise OSError('нет сети')
        raise N.urllib.error.HTTPError(req.full_url, code, 'x', {}, io.BytesIO(body))
    return opener


got = [N.tour_gone('t', 'http://site', answer(c, b)) for c, b in ((410, b'{"error":"expired"}'), (404, b'{"error":"not_found"}'), (200, b'{}'), (403, b'{"error":"not_active"}'),
                                                                   (404, b'<html>404</html>'), (429, b''), (500, b''), (None, b''))]
ok(f'снят — только по ответу самого сервиса; чужая 404, 429, 5xx и нет сети — «не узнали» ({got})', got == [True, True, False, False, None, None, None, None])

# ——— 6. очередь тяжёлых занята (ночь 20.12: чужой держатель, сторож стоял 83 мин и был убит пределом службы): в очереди — не дольше остатка потолка
import subprocess  # noqa: E402
import time  # noqa: E402
sys.path.insert(0, os.path.join(SCOUT, "..", "ops"))
import heavy_slot as HS  # noqa: E402
left = []
clk = Clock()


@contextlib.contextmanager
def busy_after_first(label, pr, timeout=None):
    left.append(timeout)
    if len(left) > 1:
        raise HS.SlotTimeout(label)
    yield {'waited_s': 0}


ex8 = FakeEx(clk, 60.0)
n8 = N.Night(ex8, QS, Q.load_rules(), os.path.join(TMP, 'o8'), {}, True, now=clk, log=lambda *_: None, slot=busy_after_first)
s8 = n8.run(many, 15)
R8 = rows(n8.tsv)
ok('в очередь уходит остаток потолка, а не «ждать без срока»', left == [900.0, 840.0])
ok('не пустили — «не дошли» с причиной, дальше в очередь не встаём', [r['вердикт'] for r in R8] == ['чисто'] + ['не дошли'] * 5 and 'очередь тяжёлых не пустила' in R8[1]['примечание'] and len(left) == 2)
ok('сводка называет очередь; сделанное не теряется', 'очередь' in (s8.get("queue_blocked") or "") and s8['built'] == 1 and len(n8.state) == 1)

# настоящая очередь в своей папке: держатель жив, памяти на двоих нет
for k in ('HEAVY_SLOT_HELD', 'HEAVY_SLOT_NOSLOT', 'HEAVY_SLOT_PRIO'):
    os.environ.pop(k, None)
MEM = os.path.join(TMP, 'meminfo')
open(MEM, 'w').write(f'MemTotal: {20 * 1048576} kB\nMemAvailable: {5 * 1048576} kB\n')
os.environ.update(HEAVY_SLOT_DIR=os.path.join(TMP, 'hs'), HEAVY_SLOT_LOG=os.path.join(TMP, 'hs.log'), HEAVY_SLOT_MEMINFO=MEM, HEAVY_SLOT_POLL='0.2')
os.environ['DISK_GUARD'] = '0'     # Z87 (26.12): сторож места слота (disk_guard: на / меньше 15 ГБ — слот не даёт, ❗ в Telegram) к очереди отношения не имеет; без этого тест краснел на заполненном диске
holder = subprocess.Popen([sys.executable, HS.__file__, 'chuzhoy-progon', '--min-gb', '3', '--', 'sleep', '12'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(100):
    if (HS._read_kv(HS._holder_file(HS.slot_dir(), 1)) or {}).get("label") == "chuzhoy-progon":
        break
    time.sleep(0.1)
out9 = os.path.join(TMP, 'o9')
N.STATE_FILE = os.path.join(TMP, 'st9.json')
buf = io.StringIO()
t9 = time.time()
with contextlib.redirect_stdout(buf):
    rc = N.main(['--out', out9, '--max-min', '0.05'], ex=FakeEx(), scenes_fn=lambda: (SC[:2], []), qa=QS)
took = time.time() - t9
last9 = json.load(open(os.path.join(out9, 'last.json'), encoding='utf-8'))
ok(f'настоящая очередь занята: прогон кончается сам у потолка 3 с (занял {took:.1f} с), пока держатель ещё работает', took < 9 and holder.poll() is None)
ok(f'ничего не проверено — код 75, last.json написан и называет держателя (rc={rc}, {last9["counts"]})', rc == 75 and last9['counts'] == {'не дошли': 2} and 'chuzhoy-progon' in (last9['queue_blocked'] or ''))
holder.wait(timeout=60)
os.environ.pop('DISK_GUARD', None)

shutil.rmtree(TMP, ignore_errors=True)
print('\nВСЕГО провалов:', len(BAD))
sys.exit(1 if BAD else 0)
