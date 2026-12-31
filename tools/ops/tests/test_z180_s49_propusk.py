"""Z180-ochered-s49: три сторожа («без ВЫДАЧИ» обхода, AD2 «раздай» и «раздай_пусто») не считают окна машин из pinok-propusk.txt — КРОМЕ окон ведущих (okna.yaml, rol: vedushchij).
Условие одно: obhod_rabochie.okno_v_propuske; в коде ни одного номера окна."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
import obhod_rabochie as O  # noqa: E402
from test_obhod_rabochie import HOD_TIHIJ, VED7, _t_london, stroka  # noqa: E402
from test_zhurnal_epizody import m, h  # noqa: E402,F401  (h — фикстура)

YAML = """okna:
  - mashina: algor
    okno: a2
    rol: vedushchij
    napr: 2
  - mashina: algor
    okno: a1
    rol: rabochij
    napr: 3
  - mashina: router
    okno: r5
    rol: rabochij
    napr: 3
"""
PROPUSK_TXT = 'algor — постоянно (владелец TG 1430–1434; ведущие a2, a5 остаются)\n'


@pytest.fixture
def pf(tmp_path, monkeypatch):
    """Свои файлы пропуска и карты окон; кеш сброшен."""
    p, k = tmp_path / 'pinok-propusk.txt', tmp_path / 'okna.yaml'
    p.write_text(PROPUSK_TXT, encoding='utf-8')
    k.write_text(YAML, encoding='utf-8')
    monkeypatch.setattr(O, 'PROPUSK', str(p))
    monkeypatch.setattr(O, 'OKNA_YAML', str(k))
    monkeypatch.setattr(O, '_propusk_kesh', {})
    return p, k


def test_okno_v_propuske_pravilo():
    propusk, karta = {'algor'}, O.okna_yaml_iz_teksta(YAML)
    assert O.okno_v_propuske('algor', 'work:remlab-a1', propusk, karta) is True            # рабочий машины из пропуска
    assert O.okno_v_propuske('algor', 'work:remlab-a2', propusk, karta) is False           # ведущий по okna.yaml
    assert O.okno_v_propuske('router', 'рабочие:r5', propusk, karta) is False              # машина не в пропуске
    assert O.okno_v_propuske('algor', 'work:remlab-a1', set(), karta) is False             # пропуск пуст
    assert O.okno_v_propuske('algor', 'work:remlab-a9', propusk, None) is True             # карты нет: ведущего не знаем — машина гасится, как до правки (ведущих держат реестры)


def test_okno_v_propuske_vedushchij_iz_reestra_bez_karty():
    assert O.okno_v_propuske('algor', 'work:remlab-a2', {'algor'}, None, okna_ved={('algor', 'work:remlab-a2')}) is False


def test_bez_vydachi_okno_algor_v_propuske_molchit():
    a1 = stroka('algor', 'work:remlab-a1', mins=22)
    assert O.bez_vydachi([a1], HOD_TIHIJ, VED7, {}, _t_london(7, 30), propusk={'algor'}, karta=O.okna_yaml_iz_teksta(YAML)) is None
    assert O.bez_vydachi([a1], HOD_TIHIJ, VED7, {}, _t_london(7, 30)) is not None          # без пропуска — как раньше (контроль: тревога была)


def test_bez_vydachi_vedushchij_a2_i_router_trevoga():
    karta = O.okna_yaml_iz_teksta(YAML + '  - mashina: algor\n    okno: a7\n    rol: vedushchij\n    napr: 5\n')      # ведущий только в okna.yaml, в реестре VED7 его нет
    a7 = stroka('algor', 'work:remlab-a7', mins=22, n='3')
    res = O.bez_vydachi([a7], HOD_TIHIJ, VED7, {}, _t_london(7, 30), propusk={'algor'}, karta=karta)
    assert res and 'a7 22 мин' in res[1]
    assert O.bez_vydachi([a7], HOD_TIHIJ, VED7, {}, _t_london(7, 30), propusk={'algor'}, karta=O.okna_yaml_iz_teksta(YAML)) is None      # контроль: рабочим a7 бы тоже молчали
    r5 = stroka('router', 'рабочие:r5', mins=22, n='3')
    res = O.bez_vydachi([r5], HOD_TIHIJ, VED7, {}, _t_london(7, 30), propusk={'algor'}, karta=karta)
    assert res and 'r5 22 мин' in res[1]


def test_prop_dannye_chitaet_fajly_i_kesh(pf):
    propusk, karta = O.propusk_dannye(udalenno=False)
    assert propusk == {'algor'} and karta[('algor', 'a2')]['rol'] == 'vedushchij'
    pf[0].write_text('', encoding='utf-8')
    assert O.propusk_dannye(udalenno=False)[0] == {'algor'}                                 # кеш минуты
    assert O.propusk_dannye(udalenno=False, teper=10**12)[0] == set()                       # кеш истёк — перечитано


def test_prop_dannye_udalenno_cherez_ssh_odin_vyzov(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'PROPUSK', str(tmp_path / 'net-takogo.txt'))
    monkeypatch.setattr(O, '_propusk_kesh', {})
    monkeypatch.setenv('OBHOD_PROPUSK_SSH', '1')
    vyzovy = []

    class R_:
        returncode = 0
        stdout = PROPUSK_TXT + '@@@OKNA\n' + YAML

    import subprocess
    monkeypatch.setattr(subprocess, 'run', lambda cmd, **kw: vyzovy.append(cmd) or R_())
    propusk, karta = O.propusk_dannye(udalenno=True)
    assert propusk == {'algor'} and karta[('algor', 'a2')]['rol'] == 'vedushchij'
    O.propusk_dannye(udalenno=True)
    assert len(vyzovy) == 1 and vyzovy[0][0] == 'ssh' and 'common@192.168.0.195' in vyzovy[0]      # один ssh на router, второй вызов — из кеша


def test_prop_dannye_ssh_ne_otvechaet_nichego_ne_gasim(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'PROPUSK', str(tmp_path / 'net-takogo.txt'))
    monkeypatch.setattr(O, '_propusk_kesh', {})
    monkeypatch.setenv('OBHOD_PROPUSK_SSH', '1')
    import subprocess

    def padaet(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)
    monkeypatch.setattr(subprocess, 'run', padaet)
    assert O.propusk_dannye(udalenno=True) == (set(), None)


def _svobodno(h, now, okna, mashina, mn=20):
    h.snim(now - (m(mn) - m(0)), [(o, f'%{i}', 'zhdyot', 's' + o) for i, o in enumerate(okna, 10)], mashina=mashina)
    h.snim(now, [(o, f'%{i}', 'zhdyot', 's' + o, None) for i, o in enumerate(okna, 10)], mashina=mashina)


def test_ad2_razdaj_pusto_algor_v_propuske_molchit_a2_i_router_signal(h, pf):
    now = m(30)
    _svobodno(h, now, ['remlab-a1', 'remlab-a2'], 'algor')       # рабочий a1 в пропуске, ведущий a2 — нет
    _svobodno(h, now, ['remlab-r5'], 'router')
    h.shag(now)
    okna = {e['okno'] for e in h.eps('razdaj_pusto')}
    assert okna == {'algor/remlab-a2', 'router/remlab-r5'}, okna


def test_ad2_razdaj_algor_v_propuske_molchit_a2_i_router_signal(h, pf):
    from test_zhurnal_epizody import svobodnoe
    svobodnoe(h, m(30))                                           # очередь непустая — вид «раздай»
    now = m(30)
    _svobodno(h, now, ['remlab-a1', 'remlab-a2'], 'algor')
    _svobodno(h, now, ['remlab-r5'], 'router')
    h.shag(now)
    okna = {e['okno'] for e in h.eps('razdaj')}
    assert 'algor/remlab-a1' not in okna and 'algor/remlab-a2' in okna and 'router/remlab-r5' in okna, okna


def test_ad2_otkrytyj_epizod_pro_okno_propuska_gasnet(h, pf, monkeypatch):
    now = m(30)
    pf[0].write_text('', encoding='utf-8')                        # пока пропуска нет — эпизод открылся
    _svobodno(h, now, ['remlab-a1'], 'algor')
    h.shag(now)
    assert {e['okno'] for e in h.eps('razdaj_pusto', 'otkryt')} == {'algor/remlab-a1'}      # контроль: без пропуска тревога есть
    pf[0].write_text(PROPUSK_TXT, encoding='utf-8')               # пропуск включили — эпизод гаснет сам
    monkeypatch.setattr(O, '_propusk_kesh', {})
    _svobodno(h, m(36), ['remlab-a1'], 'algor')
    h.shag(m(36))
    assert not h.eps('razdaj_pusto', 'otkryt')
