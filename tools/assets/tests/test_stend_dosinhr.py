#!/usr/bin/env python3
"""Досинхронизация «прод → стенд», только добавление (Z183-sinhr, фаза 1): `tools/assets/stend_dosinhr.py`. Без сети: прод подменён.
Проверяем: нет файла → кладём (model.glb и -lite), права 0644, нет половинных/временных файлов; файл уже есть — не трогаем (содержимое прежнее, даже если источник другой
того же размера; другой размер — строка РАСХОЖДЕНИЕ, файл прежний); `--polnaya-sverka` ловит разницу при равном размере; источника на pakardev нет → берём с «прода»;
нет нигде → строка НЕТ-НИГДЕ, не ошибка (код 0), нужный туру → код 4; не GLB / плохой sid → отказ, на стенд не попадает; потолок ГБ → ничего не записано, код 3;
`--proba` ничего не пишет и с прода берёт только HEAD; удалений нет (чужой файл на стенде цел); `--zapros` кладёт файл-запрос; publish_rt.sh и mesh_publish.py зовут один общий вызов.
Правки по приёмке 30.12: (1) отрицательная память — второй запуск с тем же списком делает 0 запросов к проду по «нет нигде», TTL и сброс работают, сбой сети не запоминается,
5 сбоев подряд останавливают обращения к проду; режим таймера (`--bez-proda`) — 0 запросов к проду вообще (сеть в тесте запрещена), список sid локальный; (2) сбор плана не качает
тел с прода (только HEAD), запись — по одному файлу, обрыв/мусор в теле → отказ без половинного файла.
Запуск: python tools/assets/tests/test_stend_dosinhr.py"""
import contextlib
import io
import os
import stat
import sys
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.append(os.path.join(HERE, '..', '..', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_stend_dosinhr')
import tempfile  # noqa: E402

import stend_dosinhr as S  # noqa: E402

FAILS = []


def ok(name, cond, extra=''):
    print(('ok   ' if cond else 'FAIL ') + name + ('' if cond else f'  {extra}'))
    if not cond:
        FAILS.append(name)


def glb(tag: bytes, n: int = 2000) -> bytes:
    return b'glTF' + tag * n


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(data)


root = tempfile.mkdtemp(prefix='dosinhr-')
gal, rt, stend = (os.path.join(root, d) for d in ('gal', 'rt', 'stend'))
os.makedirs(stend)
logs = []
PROD_FILES = {}          # url → байты «на проде»
EVENTS = []              # 'H:url' / 'S:url' в порядке вызова
OUTAGE = {'on': False}   # сбой сети (не 404)
STREAM_BODY = {}         # url → тело, отличное от того, что обещал HEAD
STREAM_FAIL = set()      # url, где тело обрывается


def fake_head(url, timeout=60):
    EVENTS.append('H:' + url)
    if OUTAGE['on']:
        raise OSError('нет сети')
    if url in PROD_FILES:
        return len(PROD_FILES[url])
    raise urllib.error.HTTPError(url, 404, 'nf', {}, None)


def fake_stream(url, f, limit, timeout=120):
    EVENTS.append('S:' + url)
    if url in STREAM_FAIL:
        f.write(b'glTF' + b'x' * 10)
        raise OSError('обрыв')
    data = STREAM_BODY.get(url, PROD_FILES.get(url))
    f.write(data)
    return len(data)


def sync(**kw):
    logs.clear()
    kw.setdefault('pause', 0)
    return S.Sync(stend, gallery=gal, rt_dir=rt, prod='http://prod', head=fake_head, stream=fake_stream, log=logs.append, sleep=lambda x: None, **kw)


def heads(sub=''):
    return [e for e in EVENTS if e.startswith('H:') and sub in e]


def streams():
    return [e for e in EVENTS if e.startswith('S:')]


# 11_1: есть и в галерее, и в rt; 11_2: на стенде уже лежит (другое содержимое, того же размера); 11_3: на стенде другой размер;
# 11_4: источника нет на pakardev, есть на «проде»; 11_5: нет нигде; 11_6: битый (не GLB); 11_7: больше потолка файла
put(os.path.join(gal, '11_1', 'model.glb'), glb(b'A'))
put(os.path.join(rt, '11_1-lite.glb'), glb(b'a'))
put(os.path.join(gal, '11_2', 'model.glb'), glb(b'B'))
put(os.path.join(stend, 'mesh-pilot10', '11_2', 'model.glb'), glb(b'X'))              # стенд: то же число байт, другое содержимое
put(os.path.join(gal, '11_3', 'model.glb'), glb(b'C'))
put(os.path.join(stend, 'mesh-pilot10', '11_3', 'model.glb'), glb(b'C', 100))         # стенд: другой размер
PROD_FILES['http://prod/test/mesh-pilot10/11_4/model.glb'] = glb(b'D')
PROD_FILES['http://prod/rt/11_4-lite.glb'] = glb(b'd')
put(os.path.join(gal, '11_6', 'model.glb'), b'not a glb ' * 300)
put(os.path.join(gal, '11_7', 'model.glb'), glb(b'G', 12 * 1024 * 1024))             # 12 МБ > 10 МБ
put(os.path.join(stend, 'mesh-pilot10', 'чужой', 'model.glb'), glb(b'Z'))             # чужое на стенде: не удаляем
ids = ['11_1', '11_2', '11_3', '11_4', '11_5', '11_6', '11_7', '../etc', '11_1']

# --proba: ничего не пишет, но план виден; с прода только HEAD
s = sync(proba=True, tur=['11_5'])
rc = s.run(['11_1', '11_5'])
sync(proba=True).run(ids)
files_after_proba = sorted(os.path.relpath(os.path.join(d, f), stend) for d, _, fs in os.walk(stend) for f in fs)
ok('proba: на стенд ничего не записано', not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_1')) and not os.path.exists(os.path.join(stend, 'rt')), str(files_after_proba))
ok('proba: в журнале БУДЕТ-ДОБАВЛЕНО для 11_1 (model и lite) и 11_4', sum('БУДЕТ-ДОБАВЛЕНО' in x for x in logs) >= 4, '\n'.join(logs))
ok('proba: нужный туру 11_5 нет нигде → код 4', rc == 4, str(rc))
ok('proba: с прода только HEAD, тело не качали (S 0)', not streams() and heads(), str(EVENTS))

# боевой запуск; заодно — порядок: сбор плана (все HEAD) раньше записи (все тела), тела по одному
del EVENTS[:]
s = sync(tur=['11_5'])
rc = s.run(ids)
txt = '\n'.join(logs)
m1, l1 = (os.path.join(stend, 'mesh-pilot10', '11_1', 'model.glb'), os.path.join(stend, 'rt', '11_1-lite.glb'))
ok('добавлен model.glb и -lite для 11_1, содержимое = источник', os.path.isfile(m1) and open(m1, 'rb').read() == glb(b'A') and open(l1, 'rb').read() == glb(b'a'))
ok('права 0644', stat.S_IMODE(os.stat(m1).st_mode) == 0o644 and stat.S_IMODE(os.stat(l1).st_mode) == 0o644, oct(os.stat(m1).st_mode))
ok('11_2: стенд не перезаписан (содержимое прежнее)', open(os.path.join(stend, 'mesh-pilot10', '11_2', 'model.glb'), 'rb').read() == glb(b'X'))
ok('11_2 при равном размере в журнал не пишется (размер совпал)', 'РАСХОЖДЕНИЕ ' + os.path.join(stend, 'mesh-pilot10', '11_2') not in txt)
ok('11_3: другой размер → РАСХОЖДЕНИЕ в журнале, файл прежний', 'РАСХОЖДЕНИЕ' in txt and open(os.path.join(stend, 'mesh-pilot10', '11_3', 'model.glb'), 'rb').read() == glb(b'C', 100))
ok('11_4: с «прода», когда на pakardev нет', open(os.path.join(stend, 'mesh-pilot10', '11_4', 'model.glb'), 'rb').read() == glb(b'D') and os.path.isfile(os.path.join(stend, 'rt', '11_4-lite.glb')))
ok('11_5: НЕТ-НИГДЕ с пометкой ТУР', 'НЕТ-НИГДЕ' in txt and 'ТУР' in txt and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_5')))
ok('11_6 (не GLB) и 11_7 (больше 10 МБ) — отказ, на стенде нет', not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_6')) and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_7')) and txt.count('ОТКАЗ ') >= 2, txt)
ok('плохой sid отвергнут шаблоном', 'ОТКАЗ-ID' in txt and not os.path.exists(os.path.join(root, 'etc')))
ok('код 1 при отказах (остальное сделано)', rc == 1, str(rc))
ok('чужой файл на стенде цел, удалений нет', os.path.isfile(os.path.join(stend, 'mesh-pilot10', 'чужой', 'model.glb')))
left = [f for d, _, fs in os.walk(stend) for f in fs if f.startswith('.dosinhr') or f.endswith('.tmp')]
ok('временных файлов не осталось', not left, str(left))
ok('в итоге: добавлено, есть, расхождений 1', 'ИТОГО' in txt and 'расхождений 1' in txt, txt)
kinds = ''.join(e[0] for e in EVENTS)
ok('сбор плана не качает тела: все HEAD раньше первого тела; тел ровно 2 (11_4 model и lite), по одному',
   kinds.count('S') == 2 and kinds.rindex('H') < kinds.index('S'), kinds)

# повтор: ничего нового, ничего не меняется
before = {f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, fs in os.walk(stend) for f in fs}
s = sync()
rc2 = s.run(['11_1', '11_4'])
after = {f: os.stat(os.path.join(d, f)).st_mtime_ns for d, _, fs in os.walk(stend) for f in fs}
ok('повтор: добавлено 0, файлы не тронуты', s.c['dobavleno'] == 0 and s.c['est'] == 4 and before == after and rc2 == 0, str(s.c))

# --polnaya-sverka ловит разницу содержимого при равном размере
s = sync(polnaya=True)
s.run(['11_2'])
ok('полная сверка: 11_2 (тот же размер, другое содержимое) → РАСХОЖДЕНИЕ sha256, файл прежний',
   any('sha256' in x for x in logs) and open(os.path.join(stend, 'mesh-pilot10', '11_2', 'model.glb'), 'rb').read() == glb(b'X'), '\n'.join(logs))

# --bez-proda: недостающее с «прода» не берём и к проду не ходим
del EVENTS[:]
PROD_FILES['http://prod/test/mesh-pilot10/11_8/model.glb'] = glb(b'H')
s = sync(iz_prod=False)
s.run(['11_8'])
ok('--bez-proda: к «проду» 0 запросов, 11_8 → НЕТ-НИГДЕ (счётчик), на стенде нет', s.c['net_nigde'] >= 1 and not EVENTS and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_8')), str(EVENTS))

# потолок: ничего не записано, код 3
put(os.path.join(gal, '22_1', 'model.glb'), glb(b'P', 200000))
put(os.path.join(gal, '22_2', 'model.glb'), glb(b'Q', 200000))
s = sync(max_gb=0.0003)     # ~0,3 МБ при двух по 0,2 МБ
rc3 = s.run(['22_1', '22_2'])
ok('потолок ГБ: код 3, ничего не записано', rc3 == 3 and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '22_1')) and 'ПОТОЛОК' in '\n'.join(logs), '\n'.join(logs))

# частота прода: пауза между запросами вызывается
slept = []
s = S.Sync(stend, gallery=gal, rt_dir=rt, prod='http://prod', head=fake_head, stream=fake_stream, log=lambda x: None, sleep=slept.append, pause=1.0)
s.run(['33_1', '33_2'])
ok('запросы к проду — с паузой (не чаще 1/с)', len(slept) >= 1, str(slept))

# --- ПРАВКА 1: отрицательная память ---
pam_path = os.path.join(root, 'state', 'net-nigde.json')
clock = [1000.0]
p = S.Pamyat(pam_path, 24.0, clock=lambda: clock[0], log=logs.append)
del EVENTS[:]
s = sync(pamyat=p)
s.run(['55_1', '55_2'])                                    # 4 файла, ни на pakardev, ни на проде
h1 = len(heads('/55_'))
ok('память: первый запуск спросил прод про каждый файл (4 HEAD)', h1 == 4 and s.c['net_nigde'] == 4 and s.c['iz_pamyati'] == 0, str((h1, s.c)))
ok('память: записана на диск', os.path.isfile(pam_path) and len(S.Pamyat(pam_path).d) == 4)
p2 = S.Pamyat(pam_path, 24.0, clock=lambda: clock[0], log=logs.append)
s = sync(pamyat=p2)
s.run(['55_1', '55_2'])
ok('память: второй запуск подряд — 0 новых запросов к проду по «нет нигде»', len(heads('/55_')) == h1 and s.c['iz_pamyati'] == 4 and s.c['net_nigde'] == 4, str((len(heads('/55_')), s.c)))
ok('память: по памяти построчных НЕТ-НИГДЕ нет (журнал не пухнет)', not any('НЕТ-НИГДЕ' in x for x in logs), '\n'.join(logs))
s = sync(pamyat=p2, tur=['55_1'])
rc5 = s.run(['55_1'])
ok('память: нужное туру по памяти всё равно видно (ТУР, код 4), запроса нет', rc5 == 4 and any('ТУР' in x for x in logs) and len(heads('/55_')) == h1, str(rc5))
clock[0] += 25 * 3600                                      # прошли сутки с лишним
p3 = S.Pamyat(pam_path, 24.0, clock=lambda: clock[0], log=logs.append)
s = sync(pamyat=p3)
s.run(['55_1', '55_2'])
ok('память: TTL 24 ч вышел → спросили заново (ещё 4 HEAD)', len(heads('/55_')) == h1 + 4, str(len(heads('/55_'))))
p3.sbros()
n_before = len(heads('/55_'))
s = sync(pamyat=p3)
s.run(['55_1'])
ok('память: --sbros-pamyati → снова спрашиваем', len(heads('/55_')) == n_before + 2 and S.Pamyat(pam_path).d.keys() == p3.d.keys(), str(len(heads('/55_')) - n_before))
# появился на проде → добавили → из памяти ушёл
PROD_FILES['http://prod/rt/55_1-lite.glb'] = glb(b'N')
p3.d[os.path.join(stend, 'rt', '55_1-lite.glb')] = clock[0] - 100 * 3600    # старая запись (протухла) — спросим и возьмём
s = sync(pamyat=p3)
s.run(['55_1'])
ok('память: появилось на проде → добавлено, запись забыта', os.path.isfile(os.path.join(stend, 'rt', '55_1-lite.glb')) and os.path.join(stend, 'rt', '55_1-lite.glb') not in p3.d)
# сбой сети (не 404) в память не попадает; 5 сбоев подряд — стоп, остальное пропущено
OUTAGE['on'] = True
p4 = S.Pamyat(os.path.join(root, 'state', 'drugaya.json'), 24.0, clock=lambda: clock[0], log=logs.append)
del EVENTS[:]
s = sync(pamyat=p4)
rc6 = s.run([f'66_{i}' for i in range(8)])                 # 16 файлов без источников
ok('сбой сети: запросов ровно 5, потом прод не трогаем', len(heads('/66_')) == 5 and s.prod_stop and s.c['sboj_proda'] == 5 and s.c['propusk'] == 11, str((len(heads('/66_')), s.c)))
ok('сбой сети: в память не попало, код 1, строка ПРОД-СБОЙ', not p4.d and rc6 == 1 and any('ПРОД-СБОЙ' in x for x in logs), str((p4.d, rc6)))
OUTAGE['on'] = False

# proba память не пишет (read-only): файл состояния не меняется
pp = os.path.join(root, 'state', 'proba.json')
pr = S.Pamyat(pp, 24.0, clock=lambda: clock[0], log=logs.append)
s = sync(pamyat=pr, proba=True)
s.run(['88_1'])
ok('proba: память не пишет (файл состояния не создан, записей нет)', not os.path.exists(pp) and not pr.d, str(pr.d))

# --- ПРАВКА 2: тело с прода — при записи, поточно; обрыв и мусор → отказ без половинного файла ---
PROD_FILES['http://prod/test/mesh-pilot10/77_1/model.glb'] = glb(b'M')
PROD_FILES['http://prod/test/mesh-pilot10/77_2/model.glb'] = glb(b'N')
PROD_FILES['http://prod/test/mesh-pilot10/77_3/model.glb'] = glb(b'O')
STREAM_FAIL.add('http://prod/test/mesh-pilot10/77_1/model.glb')
STREAM_BODY['http://prod/test/mesh-pilot10/77_2/model.glb'] = b'<html>' + b'x' * 3000                 # HEAD обещал GLB, пришёл мусор
s = sync()
rc7 = s.run(['77_1', '77_2', '77_3'])
left = [f for d, _, fs in os.walk(stend) for f in fs if f.startswith('.dosinhr') or f.endswith('.tmp')]
ok('поток: обрыв (77_1) и мусор в теле (77_2) → ОТКАЗ, файла на стенде нет, остатков нет; 77_3 добавлен',
   not os.path.exists(os.path.join(stend, 'mesh-pilot10', '77_1', 'model.glb')) and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '77_2', 'model.glb'))
   and open(os.path.join(stend, 'mesh-pilot10', '77_3', 'model.glb'), 'rb').read() == glb(b'O') and not left and rc7 == 1, '\n'.join(logs))

# --- ПРАВКА 1б: режим таймера через main(): сеть запрещена, список sid — локальный ---
g2, r2, st2 = (os.path.join(root, d) for d in ('g2', 'r2', 'st2'))
os.makedirs(st2)
put(os.path.join(g2, '44_1', 'model.glb'), glb(b'T'))
put(os.path.join(g2, '44_2', 'model.glb'), glb(b'U'))
put(os.path.join(r2, '44_2-lite.glb'), glb(b'u'))
put(os.path.join(g2, 'не-sid', 'model.glb'), glb(b'V'))
ok('sids_local: только sid по шаблону, из галереи и rt', S.sids_local(g2, r2) == ['44_1', '44_2'], str(S.sids_local(g2, r2)))


def boom(*a, **k):
    raise AssertionError('режим таймера полез в сеть')


real_urlopen = S.urllib.request.urlopen
S.urllib.request.urlopen = boom
try:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc8 = S.main(['--bez-proda', '--stend', st2, '--gallery', g2, '--rt', r2, '--pamyat', ''])
    out1 = buf.getvalue()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc9 = S.main(['--bez-proda', '--stend', st2, '--gallery', g2, '--rt', r2, '--pamyat', ''])
    out2 = buf.getvalue()
finally:
    S.urllib.request.urlopen = real_urlopen
ok('таймер (--bez-proda): 0 обращений к сети, добавил 44_1 model, 44_2 model+lite с pakardev',
   rc8 == 0 and os.path.isfile(os.path.join(st2, 'mesh-pilot10', '44_1', 'model.glb')) and os.path.isfile(os.path.join(st2, 'rt', '44_2-lite.glb'))
   and os.path.isfile(os.path.join(st2, 'mesh-pilot10', '44_2', 'model.glb')), out1)
ok('таймер: построчных НЕТ-НИГДЕ нет (44_1-lite нет на pakardev — не шум)', 'НЕТ-НИГДЕ' not in out1, out1)
ok('таймер: повторный запуск без новостей — журнал пуст, код 0', rc9 == 0 and out2.strip() == '', out2)

# sids_from_index: словарь → ключи; список
ip = os.path.join(root, 'idx.json')
open(ip, 'w').write('{"1_1": {}, "1_2": {"a": 1}}')
ok('индекс-словарь → ключи', S.sids_from_index(ip) == ['1_1', '1_2'])
tp = os.path.join(root, 'tur.txt')
open(tp, 'w').write('ходит 5_5 и 6_6 строка\nпусто\n7_7\n')
ok('текстовый список: sid в любом месте строки', S.sids_from_text(tp) == ['5_5', '6_6', '7_7'])

# --zapros
zp = os.path.join(root, 'zapros', 'z.req')
S.zapros(zp)
ok('--zapros кладёт файл-запрос', os.path.isfile(zp))

# одна общая точка вызова: оба места зовут stend_dosinhr.py --zapros
rtsh = open(os.path.join(HERE, '..', 'publish_rt.sh'), encoding='utf-8').read()
mp = open(os.path.join(HERE, '..', '..', 'scout', 'mesh_publish.py'), encoding='utf-8').read()
ok('publish_rt.sh зовёт stend_dosinhr.py --zapros', 'stend_dosinhr.py' in rtsh and '--zapros' in rtsh)
ok('mesh_publish.py зовёт stend_dosinhr.py --zapros', 'stend_dosinhr.py' in mp and '--zapros' in mp)

# юниты: таймер зовёт службу БЕЗ прода, .path — службу с продом (не наоборот)
ud = os.path.join(HERE, '..', '..', '..', 'infra', 'test-env', 'stend-dosinhr')
if os.path.isdir(ud):
    svc = open(os.path.join(ud, 'remlab-stend-dosinhr.service'), encoding='utf-8').read()
    svc_l = open(os.path.join(ud, 'remlab-stend-dosinhr-lokalno.service'), encoding='utf-8').read()
    tim = open(os.path.join(ud, 'remlab-stend-dosinhr.timer'), encoding='utf-8').read()
    pth = open(os.path.join(ud, 'remlab-stend-dosinhr.path'), encoding='utf-8').read()
    ok('юниты: служба по запросу — с продом (нет --bez-proda), с памятью в StateDirectory', '--bez-proda' not in svc and 'StateDirectory=remlab-stend-dosinhr' in svc)
    ok('юниты: служба таймера — --bez-proda', '--bez-proda' in svc_l)
    ok('юниты: таймер зовёт lokalno-службу, .path — службу по запросу',
       'Unit=remlab-stend-dosinhr-lokalno.service' in tim and 'Unit=remlab-stend-dosinhr.service' in pth, tim + pth)

# --- ЦИКЛ 2 (приёмка a1, 30.12): под root не идём по симлинкам и не chown-им чужое; переполнение тела — не сбой прода ---
CHOWNS = []          # запись вызовов вместо настоящего chown (настоящий не зовём): ('chown'|'fchown', uid, gid)
_real = (os.chown, os.fchown)
os.chown = lambda *a, **k: CHOWNS.append(('chown',) + tuple(a[1:3]))
os.fchown = lambda fd, u, g: CHOWNS.append(('fchown', u, g))


def sync2(st, **kw):
    """Sync на отдельном стенде st; uid/gid заданы, как будто запуск под root (chown подменён записью вызовов)."""
    logs.clear()
    del CHOWNS[:]
    s = S.Sync(st, gallery=gal, rt_dir=rt, prod='http://prod', head=fake_head, stream=fake_stream, log=logs.append, sleep=lambda x: None, pause=0, **kw)
    s.uid = s.gid = 4242
    return s


def mk_stend(name):
    p = os.path.join(root, name)
    os.makedirs(p)
    return p


victim = os.path.join(root, 'chuzhoe')               # «root-овые» папки, куда remlab-test хотел бы утянуть запись
os.makedirs(victim)


def tree(p):
    return sorted(os.path.relpath(os.path.join(d, f), p) for d, ds, fs in os.walk(p) for f in fs + ds)


# 1. симлинк вместо папки sid
put(os.path.join(gal, '91_1', 'model.glb'), glb(b'S'))
st = mk_stend('st-sim-sid')
os.makedirs(os.path.join(st, 'mesh-pilot10'))
os.symlink(victim, os.path.join(st, 'mesh-pilot10', '91_1'))
s = sync2(st)
rc = s.run(['91_1'])
ok('симлинк вместо <sid>/ → ОТКАЗ-СИМЛИНК, 0 записей, 0 chown, чужая папка пуста',
   any('ОТКАЗ-СИМЛИНК' in x for x in logs) and not tree(victim) and not CHOWNS and s.c['dobavleno'] == 0 and rc == 1, '\n'.join(logs) + str((tree(victim), CHOWNS)))
# 1б. то же, симлинк «в никуда» (dangling): по нему ничего не создаётся
st = mk_stend('st-sim-dangling')
os.makedirs(os.path.join(st, 'mesh-pilot10'))
os.symlink(os.path.join(victim, 'net-takoj'), os.path.join(st, 'mesh-pilot10', '91_1'))
s = sync2(st)
s.run(['91_1'])
ok('симлинк в никуда вместо <sid>/ → отказ, по нему ничего не создано', any('ОТКАЗ-СИМЛИНК' in x for x in logs) and not tree(victim) and not CHOWNS, str(tree(victim)))
# 2. симлинк вместо rt/
put(os.path.join(rt, '91_2-lite.glb'), glb(b'L'))
st = mk_stend('st-sim-rt')
os.symlink(victim, os.path.join(st, 'rt'))
s = sync2(st)
s.run(['91_2'])
ok('симлинк вместо rt/ → ОТКАЗ-СИМЛИНК, 0 записей, 0 chown', any('ОТКАЗ-СИМЛИНК' in x and '-lite.glb' in x for x in logs) and not tree(victim) and not CHOWNS, '\n'.join(logs) + str(tree(victim)))
# 3. симлинк вместо самого mesh-pilot10 (корень модели)
put(os.path.join(gal, '91_3', 'model.glb'), glb(b'R'))
st = mk_stend('st-sim-root')
os.symlink(victim, os.path.join(st, 'mesh-pilot10'))
s = sync2(st)
s.run(['91_3'])
ok('симлинк вместо mesh-pilot10/ → ОТКАЗ-СИМЛИНК, 0 записей, 0 chown', any('ОТКАЗ-СИМЛИНК' in x for x in logs) and not tree(victim) and not CHOWNS, '\n'.join(logs) + str(tree(victim)))
# 4. симлинк на месте самого файла: «есть», не пишем, не следуем
secret = os.path.join(victim, 'sekret.bin')
open(secret, 'wb').write(b'SECRET')
st = mk_stend('st-sim-dest')
os.makedirs(os.path.join(st, 'rt'))
os.symlink(secret, os.path.join(st, 'rt', '91_2-lite.glb'))
s = sync2(st)
rc = s.run(['91_2'])
ok('симлинк на месте файла → «есть», не пишем и не chown-им, цель цела',
   os.path.islink(os.path.join(st, 'rt', '91_2-lite.glb')) and open(secret, 'rb').read() == b'SECRET' and s.c['dobavleno'] == 0 and s.c['est'] == 1 and s.c['rashozhdenie'] == 0 and not CHOWNS and not any('ОТКАЗ' in x for x in logs),
   '\n'.join(logs) + str(CHOWNS))
# 5. обычный путь работает как раньше; chown — только созданных папок и своего файла, существующие папки не трогаем
put(os.path.join(gal, '91_4', 'model.glb'), glb(b'N'))
put(os.path.join(rt, '91_4-lite.glb'), glb(b'n'))
st = mk_stend('st-ok')
os.makedirs(os.path.join(st, 'rt'))                  # rt/ уже есть (чужой владелец) — её не chown-им
s = sync2(st)
rc = s.run(['91_4'])
modes = [stat.S_IMODE(os.stat(os.path.join(st, *p)).st_mode) for p in (('mesh-pilot10', '91_4', 'model.glb'), ('rt', '91_4-lite.glb'))]
ok('обычный путь: оба файла добавлены, 0644, код 0', rc == 0 and s.c['dobavleno'] == 2 and modes == [0o644, 0o644]
   and open(os.path.join(st, 'rt', '91_4-lite.glb'), 'rb').read() == glb(b'n') and not any(f.startswith('.dosinhr') for d, _, fs in os.walk(st) for f in fs), '\n'.join(logs) + str(modes))
ok('chown: mesh-pilot10 и <sid> (созданы запуском) + 2 файла = 4 вызова fchown; существующий rt/ не тронут; настоящий chown не звали',
   CHOWNS == [('fchown', 4242, 4242)] * 4, str(CHOWNS))
# 6. повторный запуск: папки уже есть — ни одного chown
s = sync2(st)
rc = s.run(['91_4'])
ok('повтор: всё есть → 0 записей, 0 chown', rc == 0 and s.c['dobavleno'] == 0 and s.c['est'] == 2 and not CHOWNS, str(CHOWNS))
# 7. без root (uid не задан) chown вообще не зовётся, симлинки отвергаются так же
st = mk_stend('st-nonroot')
os.makedirs(os.path.join(st, 'mesh-pilot10'))
os.symlink(victim, os.path.join(st, 'mesh-pilot10', '91_1'))
s = sync2(st)
s.uid = s.gid = None
s.run(['91_1'])
ok('не root: симлинк отвергается так же, chown не зовётся', any('ОТКАЗ-СИМЛИНК' in x for x in logs) and tree(victim) == ['sekret.bin'] and not CHOWNS, str(tree(victim)))
os.chown, os.fchown = _real

# 7б. подложенный временный файл (симлинк на месте имени tmp): O_EXCL|O_NOFOLLOW — не открывается, цель цела, файл не добавлен
_ur = os.urandom
os.urandom = lambda n: b'\0' * n
st = mk_stend('st-tmp-sim')
os.makedirs(os.path.join(st, 'rt'))
os.symlink(secret, os.path.join(st, 'rt', f'.dosinhr-{os.getpid()}-00000000.tmp'))
s = sync2(st)
s.uid = s.gid = None
s.run(['91_2'])
os.urandom = _ur
ok('подложенный tmp-симлинк: запись через него не идёт (O_EXCL|O_NOFOLLOW), цель цела, файл не добавлен',
   open(secret, 'rb').read() == b'SECRET' and not os.path.exists(os.path.join(st, 'rt', '91_2-lite.glb')) and any('ОТКАЗ' in x for x in logs), '\n'.join(logs))

# 8. тело больше потолка (Content-Length соврал) — отдельная строка, это не сбой прода: счётчик сбоев не растёт, прод не останавливается
for i in range(7):
    PROD_FILES[f'http://prod/rt/92_{i}-lite.glb'] = glb(b'B')


def fake_stream_big(url, f, limit, timeout=120):
    EVENTS.append('S:' + url)
    f.write(b'glTF' + b'z' * 100)
    raise S.TeloBolshe(f'тело больше {limit} Б — оборвано')


st = mk_stend('st-big')
s = S.Sync(st, gallery=gal, rt_dir=rt, prod='http://prod', head=fake_head, stream=fake_stream_big, log=logs.append, sleep=lambda x: None, pause=0)
logs.clear()
rc = s.run([f'92_{i}' for i in range(7)])
ok('переполнение тела: 7 отказов «тело больше потолка», сбоев прода 0, серия не копится, прод не остановлен, остатков нет',
   s.c['otkaz'] == 7 and s.sboev == 0 and not s.prod_stop and s.c['sboj_proda'] == 0 and rc == 1
   and sum('тело больше потолка' in x for x in logs) == 7 and not tree(os.path.join(st, 'rt')) , '\n'.join(logs[:3]) + str(s.c))
PROD_FILES['http://prod/rt/93_1-lite.glb'] = glb(b'C')
STREAM_FAIL.add('http://prod/rt/93_1-lite.glb')                                           # обычный обрыв сети по-прежнему считается сбоем прода
st = mk_stend('st-obryv')
s = S.Sync(st, gallery=gal, rt_dir=rt, prod='http://prod', head=fake_head, stream=fake_stream, log=logs.append, sleep=lambda x: None, pause=0)
s.run(['93_1'])
ok('контроль: обычный обрыв потока (не переполнение) — по-прежнему сбой прода в серию', s.sboev == 1, str(s.sboev))


class _Resp:
    def __init__(self, n):
        self.n = n

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, k):
        k = min(k, self.n)
        self.n -= k
        return b'q' * k


_uo = S.urllib.request.urlopen
S.urllib.request.urlopen = lambda req, timeout=0: _Resp(300000)
try:
    sink = io.BytesIO()
    try:
        S.http_stream('http://prod/x', sink, 100000)
        got = None
    except Exception as e:  # noqa: BLE001
        got = e
finally:
    S.urllib.request.urlopen = _uo
ok('http_stream: тело сверх потолка → TeloBolshe (не обычный OSError сети)', isinstance(got, S.TeloBolshe), repr(got))

# 9. запасной адрес прода и юниты
src = open(os.path.join(HERE, '..', 'stend_dosinhr.py'), encoding='utf-8').read()
ok("прод по умолчанию — rem-lab.online (ADR-0571)", "'MESH_HTTP_ROOT', 'https://rem-lab.online'" in src and 'remont-lab.online' not in src.split('PROD = ')[1].split('\n')[0])
if os.path.isdir(ud):
    for fn in ('remlab-stend-dosinhr.service', 'remlab-stend-dosinhr-lokalno.service', 'variant-b/remlab-stend-dosinhr.service', 'variant-b/remlab-stend-dosinhr-lokalno.service'):
        ok(f'юнит {fn}: MESH_HTTP_ROOT=https://rem-lab.online', 'Environment=MESH_HTTP_ROOT=https://rem-lab.online' in open(os.path.join(ud, fn), encoding='utf-8').read())

print('FAIL: ' + ', '.join(FAILS) if FAILS else 'ВСЁ ЗЕЛЁНОЕ')
sys.exit(1 if FAILS else 0)
