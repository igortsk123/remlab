#!/usr/bin/env python3
"""Тесты сторожа пути С (T-20261209-02-g; владелец TG 4338/4340/4341/4349/4348): шаблон владельца как есть, старый режим запрещён, ковёр и картина — не в пакет мешей.

  python3 tools/scout/salad/trellis/tests_put_c_guard.py
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', '..')))
import trellis_trial as T  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def ns(**kw):
    d = dict(model='trellis2', shape_dir=None, tex_align=None)
    d.update(kw)
    return types.SimpleNamespace(**d)


def run_main(argv, env=None):
    """main() с подменой argv/окружения; печать — в буфер. Возвращает (код, текст)."""
    old_argv, old_env = sys.argv, dict(os.environ)
    sys.argv = ['trellis_trial.py'] + argv
    os.environ.pop('PUT_C_STARY_REZHIM_TG', None)
    os.environ.update(env or {})
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = T.main()
    except SystemExit as e:
        rc = e.code
    finally:
        sys.argv = old_argv
        os.environ.clear()
        os.environ.update(old_env)
    return rc, buf.getvalue()


R = T.put_c_rules()
print('[1] правило put-c-shablon.json')
ok('поля на месте', all(k in R for k in ('shablon_graf', 'sha256', 'zapret_rezhimy', 'ploskie_tipy', 'ploskie_ne_otsekat', 'tg', 'pochemu', 'obhod_env')), sorted(R))
ok('sha256 — 64 hex', len(R['sha256']) == 64 and all(c in '0123456789abcdef' for c in R['sha256']), R['sha256'])
ok('запрещён pixal3d-tex', 'pixal3d-tex' in R['zapret_rezhimy'], R['zapret_rezhimy'])
_graf = os.path.expanduser(R['shablon_graf'])
if os.path.exists(_graf):
    ok('sha256 графа совпадает с файлом', hashlib.sha256(open(_graf, 'rb').read()).hexdigest() == R['sha256'], _graf)
else:
    print(f'  – файл графа вне репо ({R["shablon_graf"]}), сверка sha пропущена')
import asset_strategy as AS  # noqa: E402
ok('ковёр и картина — плоскости канона asset-strategies', all(AS.strategy(x) == 'procedural_plane' for x in ('ковёр', 'ковер', 'картина')), None)
ok('плоские типы — только ковёр и картина (зеркало не отсекается, TG 4348)', set(R['ploskie_tipy']) == {'ковёр', 'ковер', 'картина'} and 'зеркало' not in R['ploskie_tipy'] and R['ploskie_ne_otsekat'] == ['зеркало'], R)

print('[2] отказ старого режима')
ok('--model pixal3d-tex → отказ с текстом', 'путь С: только шаблон владельца как есть (TG 4338); старый режим запрещён' in (T.put_c_guard(ns(model='pixal3d-tex'), {}) or ''), None)
ok('--shape-dir → отказ', 'старый режим запрещён' in (T.put_c_guard(ns(shape_dir='/x'), {}) or ''), None)
ok('--tex-align → отказ', 'старый режим запрещён' in (T.put_c_guard(ns(tex_align='fit'), {}) or ''), None)
ok('trellis2 / pixal3d без флагов — не трогаем', T.put_c_guard(ns(), {}) is None and T.put_c_guard(ns(model='pixal3d'), {}) is None, None)
ok('обход: PUT_C_STARY_REZHIM_TG=номер → пропуск', T.put_c_guard(ns(model='pixal3d-tex'), {'PUT_C_STARY_REZHIM_TG': '4999'}) is None, None)
ok('обход не-число / пусто → отказ остаётся', all(T.put_c_guard(ns(model='pixal3d-tex'), {'PUT_C_STARY_REZHIM_TG': v}) for v in ('да', '', 'abc1')), None)
rc, out = run_main(['--model', 'pixal3d-tex', '--image', 'x:1'])
ok('main: pixal3d-tex → код ≠ 0 и текст отказа', rc not in (0, None) and 'старый режим запрещён' in out, (rc, out))
rc, out = run_main(['--shape-dir', '/x', '--image', 'x:1'])
ok('main: --shape-dir → код ≠ 0', rc not in (0, None) and 'старый режим запрещён' in out, (rc, out))
rc, out = run_main(['--tex-align', 'fit', '--image', 'x:1'])
ok('main: --tex-align → код ≠ 0', rc not in (0, None) and 'старый режим запрещён' in out, (rc, out))
rc, out = run_main(['--model', 'pixal3d-tex', '--shape-dir', '/x', '--image', 'x:1'], {'PUT_C_STARY_REZHIM_TG': '4999'})
ok('main: обход пишет в лог номер TG', 'PUT_C_STARY_REZHIM_TG=4999' in out and 'старый режим запрещён' not in out, (rc, out))

print('[3] плоские типы вне пакета')
inp = {'a:1': {'role': 'ковёр'}, 'a:2': {'role': 'картина'}, 'a:3': {'role': 'зеркало'}, 'a:4': {'role': 'шкаф с зеркальными дверцами'}, 'a:5': {'role': 'диван'}, 'a:6': {}, 'a:7': {'role': 'ковер'}}
keep, skip = T.drop_ploskie(list(inp), inp, {'a:6': {'role': 'картина'}})
ok('ковёр, картина, ковер, картина из набора — отсеяны', keep == ['a:3', 'a:4', 'a:5'] and len(skip) == 4, (keep, skip))
ok('зеркало и шкаф с зеркалом — проходят', 'a:3' in keep and 'a:4' in keep, keep)
ok('строка «плоский тип: пропуск»', all(s.startswith('плоский тип: пропуск ') for s in skip), skip)
ok('роли нет нигде — остаётся', T.drop_ploskie(['z'], {'z': {}}, {})[0] == ['z'], None)

print('ИТОГО: ' + ('всё в норме' if not bad else f'провалов {bad}'))
sys.exit(1 if bad else 0)
