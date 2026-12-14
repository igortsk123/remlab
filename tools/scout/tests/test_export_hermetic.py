#!/usr/bin/env python3
"""Герметичный выгрузчик: без сторожа чтений в режим не войти; меш берётся без сверки с реестром; под сторожем настоящий путь выгрузчика к мешу чист
(реестр — НАСТОЯЩИЙ файл репозитория). Без сети."""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_export_hermetic')

tmp = tempfile.TemporaryDirectory()
os.environ.pop('SCENE_INPUTS_RUNTIME', None)                    # реестр — настоящий: на временном авария 14.12 не ловилась
os.environ['SCENE3D_CACHE'] = os.path.join(tmp.name, 'cache')
os.environ['SCENE_INPUTS_GALLERY'] = os.path.join(tmp.name, 'gallery')
os.environ['SCENE_INPUTS_INDEX'] = os.path.join(tmp.name, 'idx', 'i.json')

sys.path.insert(0, HERE)
from hermetic_export import DR, ES, RG, hermetic  # noqa: E402
import render_input as RI  # noqa: E402
import scene_inputs as SI  # noqa: E402

with open(os.path.join(SI.REPO, 'data', 'flat3d', 'runtime-meshes.json'), encoding='utf-8') as f:
    sid = next(k for k, v in json.load(f)['meshes'].items() if v.get('src_sha') and '/' not in k)
for p in (os.path.join(os.environ['SCENE3D_CACHE'], sid + '.glb'), os.path.join(os.environ['SCENE_INPUTS_GALLERY'], sid, 'model.glb')):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as f:
        f.write(b'a' * 2000)
SI.mesh_file(sid)                                               # служба: сверка и отметка — до выгрузчика
inputs = {'assets': [{'logical': f'mesh:{sid}', 'sha256': SI.full_sha(SI.mesh_path(sid))}]}

# ① без сторожа в герметичный режим не войти
try:
    ES.hermetic_hooks({})
except RuntimeError as e:
    assert 'без сторожа' in str(e)
else:
    raise AssertionError('герметичный режим включился без сторожа чтений')

# ② настоящий путь выгрузчика к мешу (`draft_render._scene3d_glb`) под сторожем чист
SI._REG.clear()                                                 # выгрузчик — свежий процесс: памяти реестра у него нет
with hermetic(os.path.join(tmp.name, 'job1')) as report:
    assert RG.active() and DR.HERMETIC['on'] and DR.HERMETIC['mesh_file'] is not SI.mesh_file, 'выгрузчик снова сверяется с реестром'
    with open(DR._scene3d_glb(sid), 'rb') as f:
        assert f.read(1) == b'a'
assert not RG.active() and DR.HERMETIC['on'] is False
assert report['reads'] and RI.check_reads_py(inputs, report) == [], RI.check_reads_py(inputs, report)

# ③ контроль: сверка с реестром внутри выгрузчика ловится — значит, ② способен найти аварию
SI._REG.clear()
with hermetic(os.path.join(tmp.name, 'job2')) as report:
    SI.mesh_file(sid)
assert any('runtime-meshes.json' in b for b in RI.check_reads_py(inputs, report)), report

# ④ другой дороги в герметичный режим в коде и тестах нет
SCOUT = os.path.join(HERE, '..')
allowed = {os.path.join('cycles_probe', 'export_scene.py'), os.path.join('tests', 'hermetic_export.py'), os.path.join('tests', 'test_export_hermetic.py')}
pat = re.compile(r"""HERMETIC(\.update\(|\[['"]on['"]\]\s*=)""")
other = []
for sub_dir in ('.', 'tests', 'cycles_probe', 'render_gpu'):
    d = os.path.join(SCOUT, sub_dir)
    for name in sorted(os.listdir(d)):
        rel = os.path.normpath(os.path.join(sub_dir, name))
        if name.endswith('.py') and rel not in allowed:
            with open(os.path.join(d, name), encoding='utf-8') as f:
                if pat.search(f.read()):
                    other.append(rel)
assert other == [], f'герметичный режим включают мимо `export_scene.hermetic_hooks`: {other}'
print('passed: герметичный выгрузчик — 4 случая')
