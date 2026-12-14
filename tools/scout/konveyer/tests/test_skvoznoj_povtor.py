"""Сквозной тест договора попытки (приёмка 94 P1-1/P1-2): НАСТОЯЩИЕ `povtor.reshit` (р.1) + НАСТОЯЩИЕ put/gen (р.4) + `run.py`, подставные — только драйвер Salad и шаг формы.
Форма отказывает «перекос» → povtor выбирает рычаг «зерно +1» → run.py кладёт его `parametry` в `tovar.popytka` → gen на ВТОРОМ запуске драйвера получает другое зерно формы
(`--tex-align fit+d1`), а не тот же `fit`; put при этом не пересчитывается (его ключи не менялись). Нет povtor.py / put-gen в сборке — тест пропускается (ветки ещё не слиты).
    python3 -m pytest tools/scout/konveyer/tests/test_skvoznoj_povtor.py"""
import json
import os
import pathlib
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', '..', '..')))
try:
    from tools.scout.konveyer import povtor  # noqa: F401
    import test_shag_put_gen as TP  # noqa: E402
    import test_sverka_razmera as TSR
except ImportError as e:                                                         # ветки konv-povtor / konv-salad не в сборке
    pytest.skip(f'нет povtor.py или put/gen в сборке: {e}', allow_module_level=True)

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import pasport as P  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402

CFG = {'poryadok': ['put', 'gen', 'forma'], 'obyazatelnye': ['put', 'gen', 'forma'], 'ostanovka_posle_otkaza': True,
       'shagi': {'put': {'modul': 'tools.scout.konveyer.shag_put', 'vhod': [], 'popytka': ['put', 'foto_glavnoe'], 'mashina': False, 'versiya': '1'},
                 'gen': {'modul': 'tools.scout.konveyer.shag_gen', 'vhod': ['rgba'], 'popytka': ['put', 'foto_glavnoe', 'seed_formy_plus', 'seed_tekstury_plus'], 'mashina': True,
                         'ocenka_dollary': 0.12, 'versiya': '1'},
                 'forma': {'modul': 'x.forma', 'vhod': ['glb_syroy'], 'popytka': ['povorot_kodom'], 'mashina': False, 'versiya': '1'}}}


def _forma_otkazyvaet_odin_raz(chisl):
    def forma(t, k):
        chisl.append(1)
        t.fayl('glb_syroy')
        if len(chisl) == 1:
            return K.Rezultat('ne_proshla', prichina='perekos: перекос 14°')
        p = t.novyj_put('glb')
        TSR._glb(pathlib.Path(p), (TP.RAZ['sh'], TP.RAZ['v'], TP.RAZ['g']))     # настоящий GLB в размере карточки: «готово» это проверяет
        return K.Rezultat('proshla', vyhod={'glb': p})
    return forma


def _zapuski(z):
    return [c for c in z.calls if '--stop-only' not in c]


def test_posle_otkaza_formy_vtoroj_zapusk_drajvera_s_drugim_zernom():
    z = TP.Zapusk()
    kt = TP.kont(zapusk=z, gen_stop_pauza_s=0)
    chisl = []
    podmena = {'forma': (_forma_otkazyvaet_odin_raz(chisl), '1')}
    s = R.vypolnit([TP.SK[TP.B]], kt, CFG, podmena, log=lambda *a: None)
    z1 = s['tovary'][TP.SK[TP.B]]
    zapuski = _zapuski(z)
    assert len(zapuski) == 2 and len(chisl) == 2, (z1, len(zapuski), len(chisl))
    a, b = (c[c.index('--tex-align') + 1] for c in zapuski)
    assert a == 'fit' and b == 'fit+d1', f'второй запуск обязан получить другое зерно формы: {a!r} → {b!r}'
    assert z1['itog'] == 'gotovo' and z1['schitano'] == ['put', 'gen', 'forma', 'gen', 'forma'], z1        # put второй раз не считался: его ключи не менялись
    assert [pas0['status'] for pas0 in P.Pasport.otkryt(K.papka_tovara(kt.papka_progona, TP.SK[TP.B]), TP.SK[TP.B]).d['shagi']] == ['proshla', 'proshla', 'proshla']
    pas = P.Pasport.otkryt(K.papka_tovara(kt.papka_progona, TP.SK[TP.B]), TP.SK[TP.B])
    zap = [p for p in pas.d['popytki'] if 'parametry' in p]
    assert len(zap) == 1, pas.d['popytki']                                            # остальные записи — журнал самого gen («odno: fit+d1»)
    zap = zap[0]
    assert zap['parametry'].get('seed_formy_plus') == 1 and zap['generaciya'] is True and zap['vernut_na'] == 'gen', zap
    assert zap['prichina'].startswith('shag=forma; kod=perekos; rychag=zerno_plus1'), 'povtor читает эту строку обратно — run.py пишет её как есть: ' + zap['prichina']
    assert 'popytka' not in kt.dop and 'popytka_po_nomeram' not in kt.dop
    # повтор той же команды стоит 0: параметры попытки взяты из паспорта, хеши сходятся
    n = len(z.calls)
    s2 = R.vypolnit([TP.SK[TP.B]], kt, CFG, podmena, log=lambda *a: None)
    assert len(z.calls) == n and s2['tovary'][TP.SK[TP.B]]['schitano'] == [], s2['tovary']


def test_put_ne_peresschityvaetsya_pri_smene_zerna_a_gen_da():
    kt = TP.kont(zapusk=TP.Zapusk(), gen_stop_pauza_s=0)
    t0, t1 = K.Tovar(TP.SK[TP.B], '/x', {}), K.Tovar(TP.SK[TP.B], '/x', {}, popytka={'seed_formy_plus': 1})
    for imya, ozhidanie in (('put', True), ('gen', False)):
        h0 = R.vhod_shaga(imya, CFG['shagi'][imya], '1', t0, None, kt)
        h1 = R.vhod_shaga(imya, CFG['shagi'][imya], '1', t1, None, kt)
        assert (h0 == h1) is ozhidanie, imya
