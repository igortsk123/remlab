#!/usr/bin/env python3
"""Z122 (ruff F821): две ветки вклейки, где имя не было определено и ветка падала NameError.
  1. viz_final.main (запрос одного кадра, --print-prompt): `merged` из pair_prompt → список кадра `legend`.
  2. viz_paste --finish: `ids` убрали из main 04.08 → маска предметов `ids_full > 0`, кайма — finish_band.
Запуск: python tools/scout/tests/test_viz_f821.py (нужны numpy, pillow, scipy)."""
import contextlib
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, SCOUT)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(SCOUT)), 'services', 'planner-solver'))

import remlab_tmp  # noqa: E402
remlab_tmp.use('test_viz_f821')     # tempfile теста — в свою папку rt-* (гигиена временного, test_tmp_hygiene)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import viz_final  # noqa: E402
import viz_paste  # noqa: E402

bad = []


def ok(cond, msg):
    print(('  ✓ ' if cond else '  ✗ ') + msg)
    if not cond:
        bad.append(msg)


def entry(n, role):
    return {'n': n, 'товар': f'товар {n}', 'роль': role, 'габариты_см': [100, 40, 50], 'положение': 'у стены',
            'видимость': 'виден целиком', 'ориентация': 'к камере'}


def prompt_of(legend):
    """viz_final.main с --print-prompt: сцену и картинки подменяем заглушками, возвращаем напечатанный запрос."""
    td = tempfile.mkdtemp(prefix='test_viz_f821_')
    for name in ('a.jpg', 'm.jpg'):
        Image.new('RGB', (64, 48), (200, 200, 200)).save(os.path.join(td, name))
    names = ('build', 'room_brief', 'openings_brief', 'style_name', 'style_brief', 'SCENE_DIR')
    saved = {k: getattr(viz_final, k) for k in names}
    argv0 = sys.argv
    viz_final.build = lambda n, cam: (os.path.join(td, 'a.jpg'), os.path.join(td, 'm.jpg'), legend)
    viz_final.room_brief = lambda n: 'ROOM'
    viz_final.openings_brief = lambda n, cam: 'OPENINGS'
    viz_final.style_name = lambda n: 'STYLE'          # sets3.json — данные сцен, в чистой копии их нет
    viz_final.style_brief = lambda n: 'STYLE BRIEF'
    viz_final.SCENE_DIR = td
    sys.argv = ['viz_final.py', '21', '--cam', 'C1', '--no-angled', '--print-prompt']
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            viz_final.main()
    finally:
        for k, v in saved.items():
            setattr(viz_final, k, v)
        sys.argv = argv0
    return buf.getvalue()


def test_final_prompt():
    print('1. viz_final: запрос одного кадра собирается; про телевизор — только если в списке есть ТВ-тумба')
    with_tv = prompt_of([entry(1, 'диван'), entry(2, 'тв-тумба')])
    ok('a TV on or above a listed TV stand;' in with_tv, 'есть ТВ-тумба → в «разрешённом» есть телевизор')
    no_tv = prompt_of([entry(1, 'диван')])
    ok(len(no_tv) > 500 and 'a TV on or above a listed TV stand;' not in no_tv,
       '−контроль: ТВ-тумбы нет → фразы про телевизор нет (запрос при этом собирается)')


def test_finish_band():
    print('2. viz_paste: кайма доводки — вокруг предметов, сами предметы (глубже 5 px) не трогает')
    obj = np.zeros((200, 200), bool)
    obj[80:120, 80:120] = True
    band = viz_paste.finish_band(obj)
    ok(band.shape == obj.shape and band[100, 78] and band[100, 125], 'у границы предмета снаружи (в пределах 26 px) — кайма')
    ok(not band[100, 100] and not band[90, 90], 'сердцевина предмета — вне каймы')
    ok(not band[100, 10] and not band[10, 10], 'далёкая стена — вне каймы')
    ok(not viz_paste.finish_band(np.zeros((50, 50), bool)).any(), '−контроль: предметов нет → каймы нет')
    src = open(os.path.join(SCOUT, 'viz_paste.py'), encoding='utf-8').read()
    ok('finish_band(ids_full > 0)' in src and 'obj = ids > 0' not in src, '--finish берёт маску предметов из ids_full (имя `ids` в main не определено)')


if __name__ == '__main__':
    test_final_prompt()
    test_finish_band()
    print(f'test_viz_f821: ошибок {len(bad)}')
    sys.exit(1 if bad else 0)
