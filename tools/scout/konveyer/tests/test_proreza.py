"""Проверка «прорези» (T-20261212-01, слово владельца TG 5030: у корпусной мебели нет прорезей ящиков — брак): тест на синтетических моделях.
Честно о границе: на реальных 22 корпусных моделях ночи число швов недосчитывается (комод с 3 ящиками даёт 1 шов из 2), поэтому проверка ловит НАЛИЧИЕ швов
(≥ 1), а не их число; сверка с глазом — в `plans/mesh-type-rules-01.md` (12.12, «прорези»).
    python3 tools/scout/konveyer/tests/test_proreza.py          (или pytest tools/scout/konveyer/tests/test_proreza.py)"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_proreza')

import numpy as np  # noqa: E402
from tools.scout.konveyer import proreza as PR  # noqa: E402


def test_tri_yashchika_dayut_shvy():
    v, f = PR.komod(3)
    r = PR.izmerit_vershiny(v, f, 'комод')
    assert r['status'] == PR.PROSHLA
    assert r['chisla']['gor_shvov'] == 2


def test_gladkij_korob_brak():
    v, f = PR.komod(1)
    r = PR.izmerit_vershiny(v, f, 'комод')
    assert r['status'] == PR.NE_PROSHLA and 'нет прорезей' in r['prichina']
    assert r['chisla']['shvov_vsego'] == 0


def test_kanavka_nizhe_poroga_ne_shov():
    v, f = PR.komod(3, glubina_mm=0.4)
    assert PR.izmerit_vershiny(v, f, 'комод')['chisla']['gor_shvov'] == 0


def test_shirokaya_nisha_ne_shov():
    v, f = PR.komod(3, glubina_mm=3.0, shirina_mm=60.0)                  # полоса 60 мм — не щель, а ниша
    assert PR.izmerit_vershiny(v, f, 'комод')['chisla']['gor_shvov'] == 0


def test_glubokaya_polosa_ne_shov():
    v, f = PR.komod(3, glubina_mm=40.0)                                  # глубже 10 мм — не щель, а полка/цоколь
    assert PR.izmerit_vershiny(v, f, 'комод')['chisla']['gor_shvov'] == 0


def test_chetyre_yashchika_tri_shva():
    v, f = PR.komod(4)
    assert PR.izmerit_vershiny(v, f, 'тумба')['chisla']['gor_shvov'] == 3


def test_perekoshennyj_fasad_shvy_vidny():
    v, f = PR.komod(3)
    v = v.copy()
    v[:, 2] += 0.12 * v[:, 0]                                            # фасад наклонён по оси x (перекошенный корпус, как у обувницы 736557)
    r = PR.izmerit_vershiny(v, f, 'комод')
    assert r['status'] == PR.PROSHLA, r


def test_roli_iz_pravil_rear_a_ne_svoj_spisok():
    import json
    d = json.load(open(os.path.join(ROOT, 'tools', 'scout', 'rules', 'forma-check.json'), encoding='utf-8'))
    assert PR.KORPUSNYE == tuple(x.lower() for x in d['rear']['roles'])
    assert PR.DEFAULTS['min_mm'] == d['proreza']['min_mm'] and 'ключ' not in PR.DEFAULTS
    v, f = PR.komod(1)
    for otkr in ('стенка', 'витрина', 'прихожая', 'стеллаж'):            # открытые конструкции в rear.roles нет — без швов это не брак
        assert PR.izmerit_vershiny(v, f, otkr)['status'] == PR.NE_PRIMENYAETSYA


def test_fasad_na_boku_pri_perepytannyh_osyah():
    v, f = PR.komod(3)
    v = np.stack([-v[:, 2], v[:, 1], v[:, 0]], axis=1)                   # фасад смотрит вдоль x, а габарит Ш < Г (оси перепутаны)
    r = PR.izmerit_vershiny(v, f, 'комод')
    assert r['status'] == PR.PROSHLA and r['chisla']['fasad'] in ('+x', '-x')


def test_vyrovneno_v_chislah():
    v, f = PR.komod(3)
    assert PR.izmerit_vershiny(v, f, 'комод')['chisla']['vyrovneno'] is None
    assert PR.izmerit_vershiny(v, f, 'комод', vyrovneno=False)['chisla']['vyrovneno'] is False


def test_rol_i_net_granej():
    v, f = PR.komod(1)
    assert PR.izmerit_vershiny(v, f, 'диван')['status'] == PR.NE_PRIMENYAETSYA
    assert PR.izmerit_vershiny(np.zeros((3, 3)), np.zeros((0, 3), int), 'комод')['status'] == PR.NE_PROVERENO


def test_selftest_modulya():
    assert PR.selftest() == 0


if __name__ == '__main__':
    bad = 0
    for k, fn in sorted(globals().items()):
        if k.startswith('test_') and callable(fn):
            try:
                fn()
                print('ok  ', k)
            except AssertionError as e:
                bad += 1
                print('FAIL', k, str(e)[:200])
    sys.exit(1 if bad else 0)
