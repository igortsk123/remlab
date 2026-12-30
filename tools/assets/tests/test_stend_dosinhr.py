#!/usr/bin/env python3
"""Досинхронизация «прод → стенд», только добавление (Z183-sinhr, фаза 1): `tools/assets/stend_dosinhr.py`. Без сети: прод подменён.
Проверяем: нет файла → кладём (model.glb и -lite), права 0644, нет половинных/временных файлов; файл уже есть — не трогаем (содержимое прежнее, даже если источник другой
того же размера; другой размер — строка РАСХОЖДЕНИЕ, файл прежний); `--polnaya-sverka` ловит разницу при равном размере; источника на pakardev нет → берём с «прода»;
нет нигде → строка НЕТ-НИГДЕ, не ошибка (код 0), нужный туру → код 4; не GLB / плохой sid → отказ, на стенд не попадает; потолок ГБ → ничего не записано, код 3;
`--proba` ничего не пишет; удалений нет (чужой файл на стенде цел); `--zapros` кладёт файл-запрос; publish_rt.sh и mesh_publish.py зовут один общий вызов.
Запуск: python tools/assets/tests/test_stend_dosinhr.py"""
import os
import stat
import sys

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
gal, rt, stend, prod_calls = (os.path.join(root, d) for d in ('gal', 'rt', 'stend', 'prod_calls'))
os.makedirs(stend)
logs = []
PROD_FILES = {}


def fake_get(url, timeout=120):
    PROD_FILES.setdefault('_calls', []).append(url)
    if url in PROD_FILES:
        return PROD_FILES[url]
    raise OSError('404')


def fake_head(url, timeout=60):
    HEADS.append(url)
    return len(PROD_FILES[url]) if url in PROD_FILES else None


HEADS = []


def sync(**kw):
    logs.clear()
    kw.setdefault('pause', 0)
    s = S.Sync(stend, gallery=gal, rt_dir=rt, prod='http://prod', get=fake_get, head=fake_head, log=logs.append, sleep=lambda x: None, **kw)
    return s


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
put(os.path.join(gal, '11_7', 'model.glb'), glb(b'G', 6 * 1024 * 1024))              # 6 МБ > 5 МБ
put(os.path.join(stend, 'mesh-pilot10', 'чужой', 'model.glb'), glb(b'Z'))             # чужое на стенде: не удаляем
ids = ['11_1', '11_2', '11_3', '11_4', '11_5', '11_6', '11_7', '../etc', '11_1']

# --proba: ничего не пишет, но план виден
s = sync(proba=True, tur=['11_5'])
rc = s.run(['11_1', '11_5'])
sync(proba=True).run(ids)
files_after_proba = sorted(os.path.relpath(os.path.join(d, f), stend) for d, _, fs in os.walk(stend) for f in fs)
ok('proba: на стенд ничего не записано', not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_1')) and not os.path.exists(os.path.join(stend, 'rt')), str(files_after_proba))
ok('proba: в журнале БУДЕТ-ДОБАВЛЕНО для 11_1 (model и lite) и 11_4', sum('БУДЕТ-ДОБАВЛЕНО' in x for x in logs) >= 4, '\n'.join(logs))
ok('proba: нужный туру 11_5 нет нигде → код 4', rc == 4, str(rc))
ok('proba: с прода только HEAD, тело не качали (GET 0)', not [u for u in PROD_FILES.get('_calls', []) if u.startswith('http://prod')] and HEADS, str(PROD_FILES.get('_calls')))

# боевой запуск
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
ok('11_6 (не GLB) и 11_7 (больше 5 МБ) — отказ, на стенде нет', not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_6')) and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_7')) and txt.count('ОТКАЗ ') >= 2, txt)
ok('плохой sid отвергнут шаблоном', 'ОТКАЗ-ID' in txt and not os.path.exists(os.path.join(root, 'etc')))
ok('код 1 при отказах (остальное сделано)', rc == 1, str(rc))
ok('чужой файл на стенде цел, удалений нет', os.path.isfile(os.path.join(stend, 'mesh-pilot10', 'чужой', 'model.glb')))
left = [f for d, _, fs in os.walk(stend) for f in fs if f.startswith('.dosinhr') or f.endswith('.tmp')]
ok('временных файлов не осталось', not left, str(left))
ok('в итоге: добавлено, есть, расхождений 1', 'ИТОГО' in txt and 'расхождений 1' in txt, txt)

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

# --bez-proda: недостающее с «прода» не берём
s = sync(iz_prod=False)
s.run(['11_8'])
PROD_FILES['http://prod/test/mesh-pilot10/11_8/model.glb'] = glb(b'H')
s = sync(iz_prod=False)
s.run(['11_8'])
ok('--bez-proda: на «прод» не ходим, 11_8 → НЕТ-НИГДЕ', s.c['net_nigde'] >= 1 and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '11_8')))

# потолок: ничего не записано, код 3
put(os.path.join(gal, '22_1', 'model.glb'), glb(b'P', 200000))
put(os.path.join(gal, '22_2', 'model.glb'), glb(b'Q', 200000))
s = sync(max_gb=0.0003, max_mb=5)     # ~0,3 МБ при двух по 0,2 МБ
rc3 = s.run(['22_1', '22_2'])
ok('потолок ГБ: код 3, ничего не записано', rc3 == 3 and not os.path.exists(os.path.join(stend, 'mesh-pilot10', '22_1')) and 'ПОТОЛОК' in '\n'.join(logs), '\n'.join(logs))

# частота прода: пауза между GET вызывается
slept = []
s = S.Sync(stend, gallery=gal, rt_dir=rt, prod='http://prod', get=fake_get, log=lambda x: None, sleep=slept.append, pause=1.0)
s.run(['33_1', '33_2'])
ok('GET с прода — с паузой (не чаще 1/с)', len(slept) >= 1, str(slept))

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

print('FAIL: ' + ', '.join(FAILS) if FAILS else 'ВСЁ ЗЕЛЁНОЕ')
sys.exit(1 if FAILS else 0)
