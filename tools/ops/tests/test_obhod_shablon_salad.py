"""Строка «🖥 Salad N машин» шаблона обхода `~/.local/bin/obhod-shablon` (владелец TG 5276; правка директора 12.12 13:40: ложные ❗).
Без сети: список групп, реестр, процессы и строки ходов — подставные. Нет шаблона/`salad_live` на машине (CI) — тесты пропускаются.
  python -m pytest tools/ops/tests/test_obhod_shablon_salad.py -q
Что проверяем: «работает N мин» — от current_state.start_time, а не от update; признак жизни — запись реестра / процесс с именем группы (или `--suffix`) на любой машине / строка хода ≤ 10 мин;
❗ «простаивает — погасить» — только без всех признаков; render-* — кнопка фото (exit-fi), ❗ лишь после срока 240 мин."""
import importlib.machinery
import importlib.util
import os
import time

import pytest

SHABLON = os.path.expanduser('~/.local/bin/obhod-shablon')
if not os.path.exists(SHABLON) or not os.path.exists('/home/pakar/igor/remlab/tools/ops/salad_live.py'):
    pytest.skip('нет obhod-shablon или salad_live на этой машине', allow_module_level=True)

_ld = importlib.machinery.SourceFileLoader('obhod_shablon_t', SHABLON)
OS = importlib.util.module_from_spec(importlib.util.spec_from_loader('obhod_shablon_t', _ld))
_ld.exec_module(OS)
NOW = time.time()


def iso(mi_ago):
    return time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(NOW - mi_ago * 60))


def grp(name, status='running', start=30, upd=5000, run=1):
    return {'name': name, 'create_time': iso(upd), 'update_time': iso(upd),
            'current_state': {'status': status, 'start_time': iso(start),
                              'instance_status_counts': {'running_count': run if status == 'running' else 0, 'creating_count': run if status == 'deploying' else 0,
                                                         'allocating_count': 0, 'stopping_count': 0}}}


def run(items, registry=None, procs=None, hod=None, bad=None):
    txt = OS.stroki_salad({'items': items}, registry or {}, NOW, 'pakardev', lambda pid: '1', procs or [], hod or [], bad or [])
    return [t.replace('\\', '') for t in txt]


def test_vremya_ot_starta_mashiny_a_ne_ot_update_i_render_ne_trevoga():
    t = run([grp('render-4090m14', start=14, upd=4302)])
    assert 'работает 14 мин' in t[1] and '4302' not in t[1] and not t[1].startswith('❗') and 'exit-fi' in t[1]


def test_render_dolshe_sroka_trevoga():
    t = run([grp('render-4090m14', start=300)])
    assert t[1].startswith('❗') and 'погасить' in t[1]


def test_process_s_imenem_ili_suffix_zhivaya_gruppa():
    procs = [('pakardev', 11, 20, 'python tools/scout/salad/trellis/trellis_trial.py --model pixal3d-tex --skus 1:2 3:4 --suffix c2g1 --out x'),
             ('common', 22, 5, 'python drv.py trial-q-name-x')]
    t = run([grp('trial-pixal3d-tex-c2g1'), grp('trial-q-name-x'), grp('trial-pixal3d-tex-c2g12')], procs=procs)
    rows = {r.split(' · ')[0].lstrip('• ❗'): r for r in t[1:]}
    assert not rows['trial-pixal3d-tex-c2g1'].startswith('❗') and 'pakardev pid 11' in rows['trial-pixal3d-tex-c2g1'] and 'trellis_trial pixal3d-tex, 2 тов.' in rows['trial-pixal3d-tex-c2g1']
    assert not rows['trial-q-name-x'].startswith('❗') and 'common pid 22' in rows['trial-q-name-x']
    assert rows['trial-pixal3d-tex-c2g12'].startswith('❗'), 'суффикс c2g1 не должен совпадать с c2g12'


def test_trellis_trial_s_lyuboj_model_derzhit_gruppu_trial_model_metka():
    procs = [('pakardev', 2709113, 40, 'python3 tools/scout/salad/trellis/trellis_trial.py --model hunyuan21 --skus 1:2 --out x')]
    t = run([grp('trial-hunyuan21-1212140102-e222', upd=900), grp('trial-hunyuan3-1212140102-e222', upd=900), grp('trial-hunyuan21')], procs=procs)
    rows = {r.split(' · ')[0].lstrip('• ❗'): r for r in t[1:]}
    r = rows['trial-hunyuan21-1212140102-e222']
    assert not r.startswith('❗') and 'pakardev pid 2709113' in r and 'trellis_trial hunyuan21' in r
    assert rows['trial-hunyuan3-1212140102-e222'].startswith('❗'), 'другая модель — не наш держатель'
    assert rows['trial-hunyuan21'].startswith('❗'), 'без метки после модели — не совпадение'


def test_stroka_hoda_zhivaya_tolko_do_10_min_i_ne_pro_shablon():
    hod = [('common-8', 4.0, 'группа trial-a-fresh-1 запущена'), ('common-8', 30.0, 'группа trial-b-old-1 запущена'),
           ('algor-2', 1.0, 'obhod-shablon: строка про trial-c-self-1')]
    t = run([grp('trial-a-fresh-1'), grp('trial-b-old-1'), grp('trial-c-self-1')], hod=hod)
    rows = {r.split(' · ')[0].lstrip('• ❗'): r for r in t[1:]}
    assert not rows['trial-a-fresh-1'].startswith('❗') and 'ход [common-8]' in rows['trial-a-fresh-1']
    assert rows['trial-b-old-1'].startswith('❗') and rows['trial-c-self-1'].startswith('❗')


def test_bez_priznakov_trevoga_novaya_gruppa_net_i_zapis_reestra():
    now = NOW
    reg = {'trial-r-reg-1': {'host': 'pakardev', 'pid': 5, 'pid_start': None, 'task': 'T-1 пачка', 'started_at': now - 600, 'heartbeat_at': now - 60}}
    t = run([grp('trial-r-reg-1'), grp('trial-n-none-1', start=40), grp('trial-n-new-1', status='deploying', start=3)], registry=reg, bad=['algor'])
    rows = {r.split(' · ')[0].lstrip('• ❗'): r for r in t[1:]}
    assert 'не опрошены: algor' in t[0]
    assert not rows['trial-r-reg-1'].startswith('❗') and 'T-1 пачка' in rows['trial-r-reg-1']
    assert rows['trial-n-none-1'].startswith('❗') and 'простаивает — погасить' in rows['trial-n-none-1']
    assert not rows['trial-n-new-1'].startswith('❗')


def test_obraz_na_vydannoj_mashine_zhdem_bez_sroka_bez_trevogi():
    """P-072 (владелец TG 2459, директор 14.12): образ качается на УЖЕ выданной машине — ждём без срока, денег не берёт: строка «•», не ❗, даже при 40 мин > 30."""
    procs = [('pakardev', 7, 40, 'python trellis_trial.py --model pixal3d-tex --skus 1:2 --suffix d3dt4')]
    t = run([grp('trial-pixal3d-tex-d3dt4', status='deploying', start=40), grp('trial-pixal3d-tex-c2g1', status='deploying', start=20)], procs=procs + [('pakardev', 8, 20, 'python trellis_trial.py --suffix c2g1')])
    rows = {r.split(' · ')[0].lstrip('• ❗'): r for r in t[1:]}
    d3 = rows['trial-pixal3d-tex-d3dt4']
    assert not d3.startswith('❗') and 'качает образ 40 мин' in d3 and 'ждём без срока' in d3 and 'нода медленная' not in d3
    assert not rows['trial-pixal3d-tex-c2g1'].startswith('❗') and 'качает образ 20 мин' in rows['trial-pixal3d-tex-c2g1']
    assert not any(r.startswith('❗') for r in t[1:])


def grp_bez_mashiny(name, start):
    """Группа deploying: Salad ещё ищет узел (allocating 1), экземпляра нет."""
    g = grp(name, status='deploying', start=start, run=0)
    g['current_state']['instance_status_counts']['allocating_count'] = 1
    return g


def test_mashiny_net_bolshe_30_min_otdelnaya_trevoga_clore():
    """Машины Salad нет (allocating, экземпляра нет) дольше 30 мин — ❗ «машины нет», пачка уходит на Clore (P-072); до 30 мин — без ❗.
    Строка про «нет машины» не называется «качает образ» (это про выданную машину — без ❗)."""
    procs = [('pakardev', 7, 45, 'python trellis_trial.py --suffix nm45'), ('pakardev', 8, 10, 'python trellis_trial.py --suffix nm10')]
    t = run([grp_bez_mashiny('trial-pixal3d-tex-nm45', 45), grp_bez_mashiny('trial-pixal3d-tex-nm10', 10)], procs=procs)
    rows = {r.split(' · ')[0].lstrip('• ❗'): r for r in t[1:]}
    nm = rows['trial-pixal3d-tex-nm45']
    assert nm.startswith('❗') and 'ждёт машину 45 мин' in nm and 'машины нет 45 мин' in nm and 'Clore' in nm and 'качает образ' not in nm
    assert not rows['trial-pixal3d-tex-nm10'].startswith('❗') and 'ждёт машину 10 мин' in rows['trial-pixal3d-tex-nm10']


def test_derzhatel_zhiv_po_protsessu_pri_starom_pulse_i_recount_bez_zapisi():
    now = NOW
    rec = {'host': 'pakardev', 'pid': 2539393, 'pid_start': '9', 'task': 'salad_recount.py', 'started_at': now - 3000, 'heartbeat_at': now - 1500}
    procs = [('pakardev', 2539393, 40, 'python3 tools/ops/salad_recount.py run --spec /x/spec-b.json --out /x/out-b2')]
    txt = OS.stroki_salad({'items': [grp('trial-recount-1212133532-94bc-1', start=40), grp('trial-recount-1212133532-ffff-1', start=40), grp('trial-recount-dead-1', start=40)]},
                          {'trial-recount-1212133532-94bc-1': rec, 'trial-recount-dead-1': dict(rec, pid=1)}, NOW, 'pakardev', lambda pid: '9' if pid == 2539393 else None, procs, [], [])
    t = [x.replace('\\', '') for x in txt]
    rows = {r.split(' · ')[0].lstrip('• ❗'): r for r in t[1:]}
    assert not rows['trial-recount-1212133532-94bc-1'].startswith('❗') and 'держатель жив' in rows['trial-recount-1212133532-94bc-1'] and 'пульс 25 мин' in rows['trial-recount-1212133532-94bc-1']
    assert not rows['trial-recount-1212133532-ffff-1'].startswith('❗') and 'salad_recount.py run' in rows['trial-recount-1212133532-ffff-1']
    procs2 = []
    t2 = OS.stroki_salad({'items': [grp('trial-recount-dead-1', start=40)]}, {'trial-recount-dead-1': dict(rec, pid=1)}, NOW, 'pakardev', lambda pid: None, procs2, [], [])
    assert t2[1].startswith('❗') and 'погасить' in t2[1]
