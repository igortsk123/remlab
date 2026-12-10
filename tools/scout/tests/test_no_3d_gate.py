"""КОВЁР — НЕ 3D НИКОГДА (слово владельца TG 4964, 4299/4300, 4341 от 09.12; TG 4611 от 10.12: «сколько раз повторять»; T-20261210-p-kovry).

Запрет живёт в КОДЕ входов, а не только в памяти: один список ролей в каноне (`rules/asset-strategies.json` → `no_3d_roles`), одна функция
(`asset_strategy.drop_no_3d`) и на КАЖДОМ входе генерации формы и покраски — громкий отказ строкой «<роль> — не 3D (слово владельца), пропущен» и счётчик в итог.

  1) канон: ковёр, ковер, картина — в списке; зеркало — нет (TG 4348); обе копии канона и модуля побайтно равны; второго списка в правиле пути С нет;
  2) `drop_no_3d`: ковёр отсечён, диван и зеркало проходят, счётчик по ролям, строка на каждого, роли нет — товар остаётся;
  3) `no_3d_gate.gate`: роль из строки входа → каталога → БД; роль не найдена — счётчик «не проверен»;
  4) КАЖДЫЙ вход: trellis_trial, stage_trial (06/07/шов/08), loop5, sg_salad, sg_runpod, UltraTex (salad_trial, runpod_trial), mesh_pilot, ssh_run (боевая очередь), mesh_queue;
  5) ковры из очереди и из итога: диван проходит на каждом входе.

    NO_3D_DB=0 python tools/scout/tests/test_no_3d_gate.py     (без БД и сети, без платного)"""
import argparse
import json
import os
import sys
import tempfile
import types

os.environ['NO_3D_DB'] = '0'            # роли — только из строк входа, каталога и подмены: БД в тесте не трогаем
HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.normpath(os.path.join(HERE, '..'))
ROOT = os.path.normpath(os.path.join(SCOUT, '..', '..'))
for p in (SCOUT, os.path.join(SCOUT, 'salad'), os.path.join(SCOUT, 'salad', 'trellis'), os.path.join(SCOUT, 'salad', 'stage'), os.path.join(SCOUT, 'stablegen'),
          os.path.join(SCOUT, 'runpod', 'ultratex'), os.path.join(ROOT, 'tools', 'assets')):
    sys.path.insert(0, p)
import asset_strategy as AS  # noqa: E402
import no_3d_gate as NG  # noqa: E402

fails = 0
LINE = '— не 3D (слово владельца), пропущен'


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    fails += 0 if cond else 1


def read(*parts):
    return open(os.path.join(SCOUT, *parts), 'rb').read()


print('[1] канон')
check('ковёр, ковер, картина — «не 3D»', AS.no_3d_roles() == {'ковёр', 'ковер', 'картина'}, AS.no_3d_roles())
check('зеркало — не в списке (TG 4348: настенное зеркало делаем)', not AS.is_no_3d('зеркало') and not AS.is_no_3d('зеркало в ванную'))
check('«ковёр 2» (с номером) — тоже', AS.is_no_3d('ковёр 2') and AS.is_no_3d('Ковёр') and not AS.is_no_3d('диван') and not AS.is_no_3d(None) and not AS.is_no_3d(''))
check('ковёр в каноне — плоскость (стратегия procedural_plane), не меш', all(AS.strategy(r) == 'procedural_plane' for r in ('ковёр', 'ковер', 'картина')) and not AS.has_mesh('ковёр'))
check('каждая роль «не 3D» — не hunyuan3d: список не противоречит стратегиям', all(AS.strategy(r) != 'hunyuan3d' for r in AS.no_3d_roles()))
check('канон и модуль в salad/ — копии побайтно (образ воркера и драйверы видят одно)', read('rules', 'asset-strategies.json') == read('salad', 'asset-strategies.json') and read('asset_strategy.py') == read('salad', 'asset_strategy.py'))
put_c = json.load(open(os.path.join(SCOUT, 'rules', 'put-c-shablon.json'), encoding='utf-8'))
check('второго списка «плоских типов» в правиле пути С нет (источник один)', 'ploskie_tipy' not in put_c and 'ploskie_ne_otsekat' not in put_c, sorted(put_c))

print('[2] drop_no_3d')
said = []
items = [('1_a', 'ковёр'), ('1_b', 'диван'), ('1_c', 'зеркало'), ('1_d', ''), ('1_e', 'картина'), ('1_f', 'ковер 3')]
keep, res = AS.drop_no_3d(items, lambda x: x[1], key_of=lambda x: x[0], say=said.append)
check('ковёр, картина, ковер 3 отсечены; диван, зеркало, товар без роли — проходят', [k for k, _ in keep] == ['1_b', '1_c', '1_d'], keep)
check('счётчик: 3, по ролям', res['no_3d_skipped'] == 3 and res['no_3d_by_role'] == {'ковёр': 1, 'картина': 1, 'ковер': 1} and res['no_3d_keys'] == ['1_a', '1_e', '1_f'], res)
check('строка на каждого: «<роль> — не 3D (слово владельца), пропущен: <ключ>»', len(said) == 3 and said[0] == f'ковёр {LINE}: 1_a', said)
check('диван один — счётчик 0, строк нет', AS.drop_no_3d([('x', 'диван')], lambda x: x[1], say=said.append)[1]['no_3d_skipped'] == 0 and len(said) == 3)

print('[3] no_3d_gate.gate: откуда роль')
with tempfile.TemporaryDirectory() as d:
    cat = os.path.join(d, 'catalog.json')
    json.dump([{'sid': '10_1', 'role': 'ковёр'}, {'sid': '10_2', 'role': 'диван'}], open(cat, 'w', encoding='utf-8'))
    said = []
    keep, res = NG.gate(['10_1', '10_2', '10_3', '10:4@r2b1', '10_5'], rows={'10_3': {'role': 'картина'}}, catalog_path=cat, say=said.append,
                        roles_db=lambda skus: {'10_4': 'ковёр', '10_5': 'шкаф'})
    check('строка входа, каталог и БД: ковёр (каталог), картина (строка), ковёр (БД, ключ «магазин:id@форма») отсечены; диван и шкаф — идут', keep == ['10_2', '10_5'] and res['no_3d_skipped'] == 3, (keep, res))
    check('роль у всех найдена — «не проверен» 0', res['no_3d_role_unknown'] == 0 and not any('не определена' in s for s in said), said)
    said = []
    keep, res = NG.gate(['99_1', '99_2'], rows={}, catalog_path=None, say=said.append, roles_db=lambda s: {})
    check('роли нигде нет — товар остаётся, но громко: «ковёр не проверен у 2»', keep == ['99_1', '99_2'] and res['no_3d_role_unknown'] == 2 and any('не определена у 2' in s for s in said), (res, said))
    check('нет файла каталога — не падаем', NG.gate(['1_1'], rows={'1_1': {'role': 'ковёр'}}, catalog_path=os.path.join(d, 'нет.json'), say=lambda s: None)[1]['no_3d_skipped'] == 1)

print('[4] каждый вход')
# 4.1 trellis_trial (замер формы на Salad)
import trellis_trial as TT  # noqa: E402
inp = {'5_1': {'role': 'ковёр'}, '5_2': {'role': 'диван'}, '5_3': {}}
keep, res = TT.drop_no_3d_skus(['5_1', '5_2', '5_3'], inp, {'5_3': {'role': 'картина'}}, lambda s: None)
check('trellis_trial: ковёр и картина отсечены, диван идёт, счётчик', keep == ['5_2'] and res['no_3d_skipped'] == 2, (keep, res))

# 4.2 stage_trial (этапы 06/07/шов/08)
import stage_trial as ST  # noqa: E402
a = argparse.Namespace(catalog='')
st_in = {'6_1': {'glb': 'x', 'role': 'ковёр'}, '6_2': {'glb': 'y', 'role': 'диван'}}
out = ST.gate_no_3d(a, st_in)
check('stage_trial: в пакет 06/07/08 идёт только диван; счётчик в a.no_3d (его кладёт в итог kit_driver.run_probe)', list(out) == ['6_2'] and a.no_3d['no_3d_skipped'] == 1, (out, getattr(a, 'no_3d', None)))
import kit_driver as KD  # noqa: E402
src = open(os.path.join(SCOUT, 'salad', 'kit_driver.py'), encoding='utf-8').read()
check("kit_driver.run_probe кладёт a.no_3d в итог прогона (summary)", "**(getattr(a, 'no_3d', None) or {})" in src)

# 4.3 loop5 (круг на золотых)
import loop5 as L5  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    cat = os.path.join(d, 'c.json')
    json.dump([{'sid': '7_1', 'role': 'ковёр'}, {'sid': '7_2', 'role': 'комод'}], open(cat, 'w', encoding='utf-8'))
    keep, res = L5.gate_skus({'catalog': cat}, ['7_1', '7_2'], rows={})
    check('loop5: ковёр не попадает в деление по нодам, комод идёт, счётчик', keep == ['7_2'] and res['no_3d_skipped'] == 1, (keep, res))
l5 = open(os.path.join(ROOT, 'tools', 'assets', 'loop5.py'), encoding='utf-8').read()
check('loop5: счётчик в summary.json круга', "'skus': {r['sku']: r['status'] for r in rows}, **no_3d," in l5)

# 4.4 sg_salad и sg_runpod (покраска StableGen)
import sg_salad as SG  # noqa: E402
NG.db_roles, _orig_db = (lambda skus: {'8_1': 'ковёр', '8_2': 'диван'}), NG.db_roles
runs, res = SG.drop_no_3d_runs([('8_1@r2b1', 'q2509q5'), ('8_2', 'q2509q5'), ('8_1', 'q2511q5')], say_fn=lambda s: None)
check('sg_salad: прогоны ковра (оба варианта, ключ с @) убраны ДО группы и денег; диван — идёт', runs == [('8_2', 'q2509q5')] and res['no_3d_skipped'] == 2, (runs, res))      # 2 = два ключа ковра («8_1@r2b1» и «8_1»), не два варианта
sgs = open(os.path.join(SCOUT, 'stablegen', 'sg_salad.py'), encoding='utf-8').read()
sgr = open(os.path.join(SCOUT, 'stablegen', 'sg_runpod.py'), encoding='utf-8').read()
check('sg_salad: отказ, если все прогоны — ковёр; счётчик в итог', 'drop_no_3d_runs(runs)' in sgs and '**KD.API_COUNTERS, **no_3d}' in sgs)
check('sg_runpod: тот же сторож и счётчик в итог', 'S.drop_no_3d_runs(runs)' in sgr and "'terminated': False, **no_3d}" in sgr)

# 4.5 UltraTex: salad_trial (Salad) и runpod_trial (RunPod)
import salad_trial as UT  # noqa: E402
NG.db_roles = lambda skus: {'9_1': 'ковёр'}
try:
    UT.make_spec(argparse.Namespace(jobs='9_1,9_1@fast', diag=False, variants=''))
    check('salad_trial: пакет из одних ковров — отказ до группы', False)
except SystemExit as e:
    check('salad_trial: пакет из одних ковров — отказ до группы', 'не 3D' in str(e), e)
import runpod_trial as RT  # noqa: E402
NG.db_roles = lambda skus: {'9_1': 'ковёр', '9_2': 'диван'}
ra = argparse.Namespace(skus=['9_1', '9_2'], steps_by_sku={'9_1': [25], '9_2': [25]})
RT.gate_skus(ra)
check('runpod_trial: ковёр убран, диван идёт, шаги ковра убраны, счётчик в args.no_3d', ra.skus == ['9_2'] and ra.steps_by_sku == {'9_2': [25]} and ra.no_3d['no_3d_skipped'] == 1, (ra.skus, ra.steps_by_sku, getattr(ra, 'no_3d', None)))
check('runpod_trial: счётчик в итог прогона', "**(getattr(args, 'no_3d', None) or {})}" in open(os.path.join(SCOUT, 'runpod', 'ultratex', 'runpod_trial.py'), encoding='utf-8').read())
NG.db_roles = _orig_db

# 4.6 ssh_run (боевая очередь Hunyuan на Salad)
import ssh_run as SR  # noqa: E402
import io  # noqa: E402
import contextlib  # noqa: E402
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    ok_jobs = SR._mesh_eligible([{'sku': '3_1', 'role': 'ковёр'}, {'sku': '3_2', 'role': 'диван'}, {'sku': '3_3', 'role': 'картина'}, {'sku': '3_4', 'role': 'зеркало'}])
check('ssh_run: боевая очередь — ковёр и картина вне задания, диван идёт, зеркало (плоскость канона) — не меш', [j['sku'] for j in ok_jobs] == ['3_2'], ok_jobs)
check('ssh_run: строка на каждого + счётчик «не 3D»', f'ковёр {LINE}: 3_1' in buf.getvalue() and f'картина {LINE}: 3_3' in buf.getvalue() and 'из них «не 3D» (ковёр, картина; слово владельца): 2' in buf.getvalue(), buf.getvalue())

# 4.7 mesh_queue (автоочередь мешей по спросу)
import mesh_queue as MQ  # noqa: E402
check('mesh_queue: ковёр и картина меш не нужен, диван и подушка — нужен', not MQ._mesh_needed('ковёр') and not MQ._mesh_needed('картина') and MQ._mesh_needed('диван') and MQ._mesh_needed('подушка'))
mq = open(os.path.join(SCOUT, 'mesh_queue.py'), encoding='utf-8').read()
check('mesh_queue: последний сторож спроса и счётчик в итоговой строке', '_AS.drop_no_3d(list(want.items())' in mq and 'прорвалось в спрос и отсечено' in mq)

# 4.8 mesh_pilot (пилот: выборка по сетам)
import mesh_pilot as MPL  # noqa: E402
check('mesh_pilot: собственного списка ковра больше нет (SKIP_ROLES — только мягкое)', not ({'ковёр', 'ковер'} & MPL.SKIP_ROLES))
with tempfile.TemporaryDirectory() as d:
    sets_f, idx_f, smp_f = (os.path.join(d, n) for n in ('sets.json', 'idx.json', 'sample.json'))
    json.dump([{'style': 's', 'm2': 20, 'tier': 1, 'items': {'диван': {'mid': 1, 'eid': 'sofa'}, 'ковёр': {'mid': 1, 'eid': 'rug'}, 'ковёр 2': {'mid': 1, 'eid': 'rug2'}, 'картина': {'mid': 1, 'eid': 'pic'}}}], open(sets_f, 'w'))
    mk = lambda n: {'img': f'http://x/{n}.png', 'role': 'диван', 'name': n, 'shop': 's', 'url': 'u', 'w': 200, 'd': 90, 'h': 80, 'materials': []}   # noqa: E731
    json.dump({'items': {'1:sofa': mk('sofa'), '1:rug': mk('rug'), '1:rug2': mk('rug2'), '1:pic': mk('pic')}}, open(idx_f, 'w'))
    old = (MPL.SETS, MPL.INDEX, MPL.SAMPLE, MPL.from_db)
    MPL.SETS, MPL.INDEX, MPL.SAMPLE, MPL.from_db = sets_f, idx_f, smp_f, (lambda pids: {})
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            smp = MPL.build_sample()
    finally:
        MPL.SETS, MPL.INDEX, MPL.SAMPLE, MPL.from_db = old
check('mesh_pilot: в выборку попал только диван; ковёр, ковёр 2, картина — нет', [j['sku'] for j in smp['jobs']] == ['1:sofa'], smp['jobs'])
check('mesh_pilot: счётчик в итоге выборки и строка на каждого', smp['no_3d_skipped'] == 3 and smp['no_3d_by_role'] == {'ковёр': 2, 'картина': 1} and buf.getvalue().count(LINE) == 3, (smp.get('no_3d_by_role'), buf.getvalue()))

print('ИТОГО: ' + ('всё в норме' if not fails else f'провалов {fails}'))
sys.exit(1 if fails else 0)
