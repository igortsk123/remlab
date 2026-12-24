"""Шаг конвейера — так же, как штатный запуск: чистый python из корня репозитория, пути никто не добавляет.

13.12: тесты сами клали папку конвейера в sys.path и скрыли `No module named 'postanovka'` — в бою шаг «форма» падал на 19 товарах из 36."""
import ast
import json
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
KONV = os.path.join(ROOT, 'tools', 'scout', 'konveyer')

ZAPUSK_FORMY = '''
import json, os, sys
import trimesh
from PIL import Image
from tools.scout.konveyer import kontrakt as K, run as R
papka, shagi = sys.argv[1], sys.argv[2]
f, _, prichina = R.najti_shag('forma', R.zagruzit_konfig(os.path.join('tools', 'scout', 'konveyer', shagi))['shagi']['forma'])
assert f, prichina
nomer = '112923:1111111111111111'
fayly = {'glb_syroy': os.path.join(papka, 'syroy.glb'), 'rgba': os.path.join(papka, 'rgba.png')}
def yashchik(razmer, centr):                                     # много граней — «тело» измеряется; уступ слева сверху — перёд отличим от зада
    m = trimesh.creation.box(extents=razmer)
    for _ in range(4):
        m = m.subdivide()
    m.apply_translation(centr)
    return m
trimesh.util.concatenate([yashchik((0.8, 0.5, 0.4), (0, 0.25, 0)), yashchik((0.3, 0.15, 0.4), (-0.25, 0.575, 0))]).export(fayly['glb_syroy'])
foto = Image.new('RGBA', (256, 256), (0, 0, 0, 0))              # вырезка того же предмета спереди, прозрачный фон
for ramka in ((48, 93, 208, 193), (48, 63, 108, 93)):
    foto.paste((120, 90, 60, 255), ramka)
foto.save(fayly['rgba'])
ctx = K.Kontekst(papka, suho=True, dop={'kartochki': {nomer: {'role': 'тумба', 'name': 'Тумба', 'razmery_sm': [80, 65, 40]}}})
r = f(K.Tovar(nomer=nomer, papka=papka, fayly=fayly), ctx)
print(json.dumps({'status': r.status, 'prichina': r.prichina, 'chisla': sorted(r.chisla)}, ensure_ascii=False))
'''

PROVERKA_SOSEDEJ = '''
import importlib, importlib.util, json, sys
importlib.import_module('tools.scout.konveyer.' + sys.argv[1])
print(json.dumps([m for m in sys.argv[2:] if m not in sys.modules and importlib.util.find_spec(m) is None]))
'''


def chisto(kod, *args):
    """Запустить код отдельным процессом из корня репозитория без PYTHONPATH → последняя строка вывода как JSON."""
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    p = subprocess.run([sys.executable, '-c', kod, *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-2000:]
    return json.loads(p.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize('shagi', ['shagi.json', 'shagi-k2.json', 'shagi-k3.json', 'shagi-k4.json', 'shagi-k5.json', 'shagi-k6.json', 'shagi-k6t.json'])
def test_shag_forma_zapuskaetsya_kak_v_boyu(tmp_path, shagi):
    r = chisto(ZAPUSK_FORMY, str(tmp_path), shagi)
    assert 'sverhu' in r['chisla'], r                    # дошли до проверок после постановки (они и импортируют соседей внутри функций)


def sosedi_po_korotkomu_imeni(modul):
    """Имена соседних модулей конвейера, которые файл импортирует коротко (`import postanovka`); запасная ветка `except ImportError` не в счёт."""
    with open(os.path.join(KONV, modul + '.py'), encoding='utf-8') as f:
        derevo = ast.parse(f.read())
    zapas = {id(n) for h in ast.walk(derevo) if isinstance(h, ast.ExceptHandler) for n in ast.walk(h)}
    svoi = {f[:-3] for f in os.listdir(KONV) if f.endswith('.py')}
    return sorted({a.name for n in ast.walk(derevo) if isinstance(n, ast.Import) and id(n) not in zapas for a in n.names if a.name in svoi})


@pytest.mark.parametrize('modul', sorted(f[:-3] for f in os.listdir(KONV) if f.endswith('.py') and sosedi_po_korotkomu_imeni(f[:-3])))
def test_korotkie_importy_sosedej_nahodyatsya(modul):
    assert chisto(PROVERKA_SOSEDEJ, modul, *sosedi_po_korotkomu_imeni(modul)) == [], f'{modul}: добавь папку конвейера в sys.path или импортируй от пакета'
