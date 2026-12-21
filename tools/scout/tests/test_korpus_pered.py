"""Перед корпусной мебели по форме (Z95 п.7, директор 20.12; TG 5786): шкафы, витрины, тумбы, комоды стояли на сайте задом/боком —
каскад отдавал их VLM, тот путал перед и зад (review_pending), а прод брал поворот такой записи.
Без сети и базы: модель — синтетический корпус с ручками (`korpus_pered._cabinet`), записанный во временный GLB.

  1) `orient_worker.decide`: ручки на стороне фото (φ 0) и перед канона там же → `orienter+korpus_agree` без VLM; перед канона
     сзади или сбоку → канон доворачивается к стороне фото (`korpus_fix`), кватернион пересчитан, прежнее — в evidence;
     ручки не на стороне фото (рамка задней стенки) и гладкий корпус → форме не верим, VLM как раньше.
  2) `yaw_guard` пропускает исправление по форме; согласие, меняющее опубликованный поворот, сторожа не минует.
  3) `korpus_guard`: решение человека не берёт (только нерешённые), без --apply не пишет, с --apply пишет `store`.
    ~/venvs/scout/bin/python tools/scout/tests/test_korpus_pered.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_korpus_pered')

import tempfile  # noqa: E402

import trimesh  # noqa: E402

import korpus_pered as KP  # noqa: E402
import orient_worker as W  # noqa: E402

fails = 0


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    fails += 0 if cond else 1


D = tempfile.mkdtemp(prefix='korpus-')


def glb(front: str | None) -> str:
    parts = KP._cabinet(front) if front else [trimesh.creation.box(extents=(1.0, 1.8, 0.45))]
    p = os.path.join(D, f'{front or "glad"}.glb')
    trimesh.Scene(parts).export(p)
    return p


UP = {'R': [[-1, 0, 0], [0, 1, 0], [0, 0, -1]], 'quat_wxyz': [0.0, 0.0, 1.0, 0.0], 'flip_prob': 0.6, 'pset_size': 1}
W.role_of = lambda sku: ('шкаф', 'Шкаф Тест', '')
vlm_called = []
W.vlm_side = lambda parts, role: vlm_called.append(1) or ('перед', 0.9)
W.canonical_parts = lambda glb, R: {}
check('0) перед канона UP — сторона 0 файла', W.front_yaw_from_R(UP['R'])[0] == 0)

# ---------------------------------------------------------------- 1) каскад
r = W.decide('x:1', glb('+z'), UP, use_vlm=True)
check('1) ручки у +Z (φ 0) = перед канона → auto_resolved orienter+korpus_agree, VLM не звали',
      r['status'] == 'auto_resolved' and r['source'] == 'orienter+korpus_agree' and not vlm_called and r['R'] == UP['R'], f"{r['status']} {r['source']}")
# сайт держал другую сторону (180 — задом, 90/270 — боком), ручки — на стороне фото (φ 0) → доворот к ней
for was in (180, 90, 270):
    R0 = W.HB.rotate_R(UP['R'], -was % 360)          # канон, у которого перед на сайте = was (ry(d)·R сдвигает yaw на −d)
    r0 = {**UP, 'R': R0}
    check(f'1) канон пробы: перед на сайте {was}', W.front_yaw_from_R(R0)[0] == was, W.front_yaw_from_R(R0))
    r = W.decide('x:2', glb('+z'), r0, use_vlm=True)
    want = W.HB.rotate_R(R0, KP.fix_deg(was, 0))
    check(f'1) было {was}, ручки у стороны фото → korpus_fix, перед на сайте = 0',
          r['status'] == 'auto_resolved' and r['source'] == 'korpus_fix' and r['legacy_front_yaw'] == 0, f"{r['source']} {r['legacy_front_yaw']}")
    check('1)   R = ry(legacy − φ)·R, кватернион пересчитан, прежнее — в evidence',
          r['R'] == want and r['raw_to_canonical_quat_wxyz'] == W.HB.quat_wxyz(want) and r['evidence']['korpus']['prev']['yaw'] == was)
r = W.decide('x:2c', glb('+z'), {**UP, 'R': W.HB.rotate_R(UP['R'], 180)}, use_vlm=True)   # перед из R — 180
r = W.apply_korpus({**r, 'legacy_front_yaw': 90.0, 'source': 'vlm_unsure', 'evidence': {}}, {'status': 'confident', 'front': 0})
check('1) legacy и R расходятся (90 против 180) → перед на сайте всё равно = стороне фото 0, как у решения человека',
      r['source'] == 'korpus_fix' and r['legacy_front_yaw'] == 0, r.get('legacy_front_yaw'))
vlm_called.clear()
r = W.decide('x:2b', glb('-z'), UP, use_vlm=True)
check('1) ручки сзади (не сторона фото) → форме не верим, сайт не разворачиваем, дальше VLM',
      r['source'] == 'orienter+vlm_agree' and vlm_called and r['evidence']['korpus'].get('shape_front') == 180, r['source'])
r = W.decide('x:3', glb(None), UP, use_vlm=True)
check('1) гладкий корпус → не уверен, дальше VLM как раньше', r['source'] == 'orienter+vlm_agree' and vlm_called, r['source'])
BAD = os.path.join(D, 'bad.glb')
open(BAD, 'wb').write(b'glTF-fake')
vlm_called.clear()
r = W.decide('x:3a', BAD, UP, use_vlm=True)
check('1) модель не читается → свидетель «неясно», каскад не падает, дальше VLM', r['evidence']['korpus']['status'] == 'unsure' and vlm_called)
W.role_of = lambda sku: ('стул', 'Стул Тест', '')
vlm_called.clear()
W.infer_seat_front = lambda parts, role, has_back=True: {'status': 'unsure'}
r = W.decide('x:3b', glb('-z'), UP, use_vlm=True)
check('1) не корпусная роль — свидетель корпуса не зовётся', 'korpus' not in r['evidence'] and r['source'] != 'korpus_fix')
W.role_of = lambda sku: ('шкаф', 'Шкаф Тест', '')

# ---------------------------------------------------------------- 2) сторож поворота
fix = W.decide('x:5', glb('+z'), {**UP, 'R': W.HB.rotate_R(UP['R'], 180)}, use_vlm=True)
pub = {'x_5': {'yaw': 180.0, 'orient_sig': 'a|0123456789abcdef|p3'}}
g = W.yaw_guard(fix, 'x:5|0123456789abcdef|orient-v1', pub, None)
check('2) yaw_guard пропускает исправление по форме (прод получит перед)', g['status'] == 'auto_resolved' and g['source'] == 'korpus_fix', g.get('source'))
g = W.yaw_guard({**fix, 'source': 'orienter+korpus_agree'}, 'x:5|0123456789abcdef|orient-v1', pub, None)
check('2) согласие, меняющее опубликованный поворот, сторожа не минует', g['source'] == 'yaw_change_guard')
g = W.yaw_guard({**fix, 'evidence': {'korpus': {'status': 'unsure'}}}, 'x:5|0123456789abcdef|orient-v1', pub, None)
check('2) korpus_fix без уверенного свидетеля — сторож держит', g['source'] == 'yaw_change_guard')

# ---------------------------------------------------------------- 3) сторож нерешённых
base = {'R': UP['R'], 'quat_wxyz': UP['quat_wxyz'], 'legacy_front_yaw': 0, 'role': 'витрина', 'evidence': {}}
zad = {**base, 'R': W.HB.rotate_R(UP['R'], 180), 'legacy_front_yaw': 180}
rows = [('v:1|aaaaaaaaaaaaaaaa|orient-v1', 'v:1', 'review_pending', {**zad, 'source': 'vlm_disagree'}, glb('+z')),
        ('v:2|bbbbbbbbbbbbbbbb|orient-v1', 'v:2', 'review_pending', {**base, 'source': 'vlm_unsure'}, glb('+z')),
        ('v:3|cccccccccccccccc|orient-v1', 'v:3', 'vlm_pending', {**base, 'source': 'awaiting_vlm'}, glb(None)),
        ('v:4|dddddddddddddddd|orient-v1', 'v:4', 'review_pending', {**base, 'source': 'vlm_unsure'}, os.path.join(D, 'net.glb'))]
W.korpus_rows = lambda: rows
W.published_orient = lambda: {}
W.state_index = lambda: (set(), set(), {})
stored = []
W.store = lambda rk, sku, res, *a, **k: stored.append((rk, res['status'], res['source'], res['legacy_front_yaw']))
out = W.korpus_guard(False)
check('3) сухо: ничего не пишет', stored == [])
check('3) задом → fixed, верно → promoted, гладкий → unsure, нет файла → no_mesh',
      [r['action'] for r in out] == ['fixed', 'promoted', 'unsure', 'no_mesh'], [r['action'] for r in out])
W.korpus_guard(True)
check('3) с --apply пишет только решённые: задом → 0, верно → 0',
      stored == [('v:1|aaaaaaaaaaaaaaaa|orient-v1', 'auto_resolved', 'korpus_fix', 0),
                 ('v:2|bbbbbbbbbbbbbbbb|orient-v1', 'auto_resolved', 'orienter+korpus_agree', 0)], stored)
check('3) в выборку сторожа — только нерешённые статусы', W.KORPUS_OPEN == ('review_pending', 'vlm_pending'))

print('итог:', 'FAIL' if fails else 'ok')
sys.exit(1 if fails else 0)
