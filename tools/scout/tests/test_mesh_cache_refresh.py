#!/usr/bin/env python3
"""Кэш мешей службы рендера берёт новую модель из галереи (директор 14.12: снимок рисовал старую модель). Без сети и пакетов."""
import ast
import hashlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_mesh_cache_refresh')

tmp = tempfile.TemporaryDirectory()
os.environ['SCENE_INPUTS_RUNTIME'] = os.path.join(tmp.name, 'runtime.json')
os.environ['SCENE3D_CACHE'] = os.path.join(tmp.name, 'cache')
os.environ['SCENE_INPUTS_GALLERY'] = os.path.join(tmp.name, 'gallery')
os.environ['SCENE_INPUTS_INDEX'] = os.path.join(tmp.name, 'idx', 'i.json')
import scene_inputs as SI  # noqa: E402


def put(path: str, data: bytes) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def read(path: str) -> bytes:
    with open(path, 'rb') as f:
        return f.read()


def cache(sid: str) -> str:
    return os.path.join(os.environ['SCENE3D_CACHE'], sid + '.glb')


def gallery(sid: str) -> str:
    return os.path.join(os.environ['SCENE_INPUTS_GALLERY'], sid, 'model.glb')


OLD, NEW, SAME_SIZE = b'a' * 2000, b'b' * 2500, b'c' * 2000
sha = lambda b: hashlib.sha256(b).hexdigest()[:16]  # noqa: E731 — длина как у `file_sha`

# новая модель другого размера: и хеш (а значит ключ кадра), и файл в кэше — новые
put(cache('s1'), OLD)
put(gallery('s1'), NEW)
assert SI.mesh_sha('s1') == sha(NEW), 'хеш ключа кадра остался от старой модели'
assert read(cache('s1')) == NEW

# тот же размер, другое содержимое
put(cache('s2'), OLD)
put(gallery('s2'), SAME_SIZE)
assert SI.mesh_file('s2') == cache('s2') and read(cache('s2')) == SAME_SIZE

# совпадают — кэш не переписываем
put(cache('s3'), OLD)
put(gallery('s3'), OLD)
os.utime(cache('s3'), (1000, 1000))
SI.sync_mesh('s3')
assert os.stat(cache('s3')).st_mtime == 1000

# модели в галерее нет или она обрывок — кэш как был; в кэше нет — не создаём (его наполняет загрузка службы)
put(cache('s4'), OLD)
SI.sync_mesh('s4')
put(gallery('s4'), b'x' * 10)
SI.sync_mesh('s4')
assert read(cache('s4')) == OLD
put(gallery('s5'), NEW)
SI.sync_mesh('s5')
assert not os.path.exists(cache('s5')) and SI.mesh_file('s5') == gallery('s5')

assert sorted(os.listdir(os.environ['SCENE3D_CACHE'])) == ['s1.glb', 's2.glb', 's3.glb', 's4.glb'], 'остались временные файлы'


def publish(records: dict, stamp: int) -> None:
    put(os.environ['SCENE_INPUTS_RUNTIME'], json.dumps({'meshes': {k: {'src_sha': v} for k, v in records.items()}}).encode())
    os.utime(os.environ['SCENE_INPUTS_RUNTIME'], (stamp, stamp))


# есть запись в реестре: кэш следит за опубликованной моделью
publish({'p1': 'aaaa', 'p2': 'aaaa'}, 1000)
put(cache('p1'), OLD)
put(gallery('p1'), NEW)
assert SI.mesh_sha('p1') == sha(NEW) and read(cache('p1')) == NEW
put(gallery('p1'), SAME_SIZE)                      # в галерее новее, но не опубликовано — на снимок не берём
SI.sync_mesh('p1')
assert read(cache('p1')) == NEW
publish({'p1': 'bbbb', 'p2': 'aaaa'}, 2000)        # опубликовали — берём
assert SI.mesh_sha('p1') == sha(SAME_SIZE)

# машина без галереи берёт с сайта; сайт молчит — старая модель остаётся и отметка не ставится
put(cache('p2'), OLD)
os.environ['MESH_HTTP'] = 'file://' + os.path.join(tmp.name, 'site')
SI.sync_mesh('p2')
assert read(cache('p2')) == OLD and not os.path.exists(cache('p2')[:-4] + '.reg')
put(os.path.join(tmp.name, 'site', 'p2', 'model.glb'), NEW)
SI.sync_mesh('p2')
assert read(cache('p2')) == OLD, 'после отказа сайт спросили снова сразу'
SI.MISS_S = 0                                       # срок памяти об отказе прошёл
SI.sync_mesh('p2')
assert read(cache('p2')) == NEW and read(cache('p2')[:-4] + '.reg') == b'aaaa'

# реестр обновился раньше сайта: пришёл прежний файл — отметку не ставим и возьмём новый, когда появится
publish({'p1': 'bbbb', 'p2': 'cccc'}, 3000)
SI.sync_mesh('p2')
assert read(cache('p2')[:-4] + '.reg') == b'aaaa'
put(os.path.join(tmp.name, 'site', 'p2', 'model.glb'), SAME_SIZE)
SI.sync_mesh('p2')
assert read(cache('p2')) == SAME_SIZE and read(cache('p2')[:-4] + '.reg') == b'cccc'

assert not [n for n in os.listdir(os.environ['SCENE3D_CACHE']) if '.tmp-' in n], 'остались временные файлы'
tmp.cleanup()

# ——— смена записи реестра меняет ключ кадра (так вход комнаты берёт меш: `render_input.assets_of` → `mesh_file` → sha256)
import render_input as RI  # noqa: E402


def key_part(sid: str) -> str:
    out: list = []
    RI._asset('mesh', f'mesh:{sid}', SI.mesh_file(sid), out)
    return RI.sha(RI.canon(out))


publish({'k1': 'aaaa'}, 4000)
put(cache('k1'), OLD)
put(gallery('k1'), OLD)
before = key_part('k1')
put(gallery('k1'), NEW)
assert key_part('k1') == before, 'неопубликованное не должно менять ключ'
publish({'k1': 'bbbb'}, 5000)
assert key_part('k1') != before, 'реестр сменился, а ключ кадра прежний'

# ——— СТОРОЖ ЧТЕНИЙ ВЫГРУЗЧИКА (авария 14.12). Прежние проверки не поймали: реестр был временным файлом и без сторожа. Здесь реестр — НАСТОЯЩИЙ файл репозитория
SCOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, os.path.join(SCOUT, 'cycles_probe'))
import read_guard as RG  # noqa: E402

# ① настоящий выгрузчик берёт путь БЕЗ сверки с реестром
tree = ast.parse(read(os.path.join(SCOUT, 'cycles_probe', 'export_scene.py')).decode('utf-8'))
wired = [ast.unparse(k.value) for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n.func) == 'DR.HERMETIC.update'
         for k in n.keywords if k.arg == 'mesh_file' and ast.unparse(k.value) != 'None']
assert wired == ['SI.mesh_path'], wired

# ② под сторожем выгрузчика этот путь чист, а путь со сверкой — ловится (значит, проверка способна найти аварию)
del os.environ['SCENE_INPUTS_RUNTIME']
with open(os.path.join(SI.REPO, 'data', 'flat3d', 'runtime-meshes.json'), encoding='utf-8') as f:
    real = next(k for k, v in json.load(f)['meshes'].items() if v.get('src_sha') and '/' not in k)
put(cache(real), OLD)
put(gallery(real), OLD)
SI.mesh_file(real)                                  # служба: сверка и отметка — до выгрузчика
inputs = {'assets': [{'logical': f'mesh:{real}', 'sha256': SI.full_sha(SI.mesh_path(real))}]}


def under_guard(lookup) -> list:
    scene = os.path.join(tmp.name, 'job-' + lookup.__name__, 'scene')
    os.makedirs(scene)
    SI._REG.clear()                                 # выгрузчик — свежий процесс: памяти реестра у него нет
    assert RG.begin(scene, {'hermetic': 1})
    try:
        read(lookup(real))
    finally:
        report = RG.end(scene)
    return RI.check_reads_py(inputs, report)


assert under_guard(SI.mesh_path) == []
caught = under_guard(SI.mesh_file)
assert any('runtime-meshes.json' in b for b in caught), caught

print('passed: 11 случаев')
