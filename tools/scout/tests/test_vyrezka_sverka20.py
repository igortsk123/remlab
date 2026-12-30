#!/usr/bin/env python3
"""Z498: сверка масок fal ↔ Salad (vyrezka_sverka20.py) — бесплатный тест на синтетике, без базы, сети и Salad.

Проверяет: идентичные маски → IoU 1,0; сдвиг → точное число; пусто (обе / одна); разные размеры; нет файла; порог медианы и минимума;
разбор списка набора; листы по 5; код возврата CLI. Запуск: python tools/scout/tests/test_vyrezka_sverka20.py (или pytest).
"""
import os
import sys
import tempfile

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_vyrezka_sverka20')
import vyrezka_sverka20 as V  # noqa: E402


def _sq(dx=0, size=40, a=10, b=30):
    m = np.zeros((size, size), bool)
    m[a:b, a + dx:b + dx] = True
    return m


def _save_rgba(path, mask):
    rgba = np.zeros(mask.shape + (4,), 'uint8')
    rgba[..., :3] = 200
    rgba[..., 3] = mask.astype('uint8') * 255
    Image.fromarray(rgba, 'RGBA').save(path)


def _save_l(path, mask):
    Image.fromarray(mask.astype('uint8') * 255, 'L').save(path)


def _pair(d, name, m_fal, m_salad):
    for sub in ('fal', 'salad'):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    _save_rgba(os.path.join(d, 'fal', name + '.png'), m_fal)
    _save_l(os.path.join(d, 'salad', name + '.png'), m_salad)         # Salad-маска может быть L, fal — RGBA (альфа)


def test_identical_is_one():
    assert V.iou(_sq(), _sq()) == (1.0, '')


def test_shift_exact():
    assert abs(V.iou(_sq(), _sq(dx=4))[0] - 320 / 480) < 1e-9


def test_empty_cases():
    z = np.zeros((10, 10), bool)
    assert V.iou(z, z) == (1.0, 'пусто (обе маски)')
    assert V.iou(_sq(), np.zeros_like(_sq()))[0] == 0.0
    assert V.iou(np.zeros_like(_sq()), _sq())[0] == 0.0


def test_size_mismatch_resized():
    big = np.kron(_sq(), np.ones((2, 2), bool))
    v, note = V.iou(_sq(), big)
    assert v == 1.0 and 'размер' in note


def test_files_rgba_vs_l_and_threshold_and_missing():
    with tempfile.TemporaryDirectory() as d:
        for i in range(3):
            _pair(d, f'ok{i}', _sq(), _sq())
        _pair(d, 'shift', _sq(), _sq(dx=2))                           # IoU 360/440
        os.makedirs(os.path.join(d, 'fal'), exist_ok=True)
        _save_rgba(os.path.join(d, 'fal', 'only_fal.png'), _sq())     # у Salad файла нет
        rows = V.sverit(os.path.join(d, 'fal'), os.path.join(d, 'salad'), ['ok0', 'ok1', 'ok2', 'shift', 'only_fal'])
        by = {r['sha']: r for r in rows}
        assert by['ok0']['iou'] == 1.0 and abs(by['shift']['iou'] - 360 / 440) < 1e-9
        assert by['only_fal']['iou'] is None and 'Salad' in by['only_fal']['note']
        it = V.itog(rows)
        assert it['sverheno'] == 4 and it['n'] == 5 and it['porog_vypolnen'] is False      # есть пара без файла и минимум < 0,95
        assert V.itog(rows[:3])['porog_vypolnen'] is True                                   # три идентичные: медиана 1,0, минимум 1,0


def test_thresholds_median_and_min():
    mk = lambda *v: [{'sha': str(i), 'iou': x, 'note': ''} for i, x in enumerate(v)]  # noqa: E731
    assert V.itog(mk(1.0, 0.99, 0.98))['porog_vypolnen'] is True
    assert V.itog(mk(1.0, 1.0, 1.0, 0.94))['porog_vypolnen'] is False      # минимум ниже 0,95
    assert V.itog(mk(0.97, 0.97, 0.97))['porog_vypolnen'] is False         # медиана ниже 0,98
    assert V.itog([])['porog_vypolnen'] is False


def test_spisok_tsv_and_dir():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'nabor.tsv')
        open(p, 'w', encoding='utf-8').write('n\tsource_sha\tsku\n1\taaa\tx\n2\tbbb\ty\n')
        assert V.spisok(d, p) == ['aaa', 'bbb']
        q = os.path.join(d, 'plain.tsv')
        open(q, 'w', encoding='utf-8').write('ccc\tx\nddd\ty\n')
        assert V.spisok(d, q) == ['ccc', 'ddd']
        os.makedirs(os.path.join(d, 'f'))
        _save_l(os.path.join(d, 'f', 'z.png'), _sq())
        _save_l(os.path.join(d, 'f', 'a.png'), _sq())
        assert V.spisok(os.path.join(d, 'f'), None) == ['a', 'z']


def test_sheets_five_per_sheet_and_cli_exit_codes():
    with tempfile.TemporaryDirectory() as d:
        names = [f'h{i:02d}' for i in range(20)]
        for n in names:
            _pair(d, n, _sq(), _sq())
        rows = V.sverit(os.path.join(d, 'fal'), os.path.join(d, 'salad'), names)
        paths = V.listy(os.path.join(d, 'fal'), os.path.join(d, 'salad'), rows, os.path.join(d, 'listy'))
        assert len(paths) == 4 and all(os.path.getsize(p) > 0 for p in paths)            # 20 товаров → 4 листа по 5
        assert Image.open(paths[0]).size == (3 * V.CELL + 6, 5 * (V.CELL + 28))
        argv = ['--fal', os.path.join(d, 'fal'), '--salad', os.path.join(d, 'salad'), '--listy', os.path.join(d, 'l2'),
                '--json', os.path.join(d, 'itog.json')]
        assert V.main(argv) == 0 and os.path.exists(os.path.join(d, 'itog.json'))
        _pair(d, 'h00', _sq(), _sq(dx=8))                                                # одна пара разъехалась — порог не выполнен
        assert V.main(argv) == 1
        assert V.main(['--fal', os.path.join(d, 'нет'), '--salad', d]) == 2


def test_selftest_runs():
    assert V.selftest() == 0


if __name__ == '__main__':
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('ok  ', name)
            except AssertionError as e:
                fails += 1
                print('FAIL', name, e)
    print('ошибок', fails)
    sys.exit(1 if fails else 0)
