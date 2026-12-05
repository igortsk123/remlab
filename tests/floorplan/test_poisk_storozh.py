"""Сторож места, принятого поиском формы (T-20261204-55 ч. 1; tools/floorplan/etazhi/vypryamlenie.py::storozh_poiska, выключатель vkl_storozh_poiska).
«хороший молчит / плохой ловит»: план на своём чертеже проходит; план на «фасаде» (частая сетка переплётов) и план-точка — нет; ВЫКЛ — сторож не зовётся, результат тот же; не посчитался — поиск не принят."""
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podgonka as PG  # noqa: E402
import test_poisk_formy as TF  # noqa: E402  (тот же синтетический план и лист)
import vypryamlenie as V  # noqa: E402

RV = TF.RV


def _fasad():
    img = np.full(TF.SHAPE, 255, np.uint8)
    for x in range(20, 640, 14):
        cv2.line(img, (x, 20), (x, 540), 0, 4, cv2.LINE_AA)           # мягкий край: на чисто чёрно-белой картинке маска чернил пуста
    for y in range(20, 560, 14):
        cv2.line(img, (20, y), (620, y), 0, 4, cv2.LINE_AA)
    return img


def _X(g):
    return V._kontekst_poiska(TF._plan(), g, TF.FIT, RV)


def _na_meste(Q):
    return np.asarray(Q, float)


def test_v_repozitorii_vklyucheno():
    """С 05.12 в репозитории ВКЛ (пачка «место», T-20261204-68; откат — false); «ВЫКЛ — как раньше» проверяет следующий тест на копии правил без ключа."""
    d = V.load_rules()
    assert d['vkl_storozh_poiska'] is True and d['_vkl_storozh_poiska'].startswith('ВКЛ с 05.12')


def test_vykl_ne_zovyotsya_i_rezultat_tot_zhe(monkeypatch):
    plan, g = TF._plan(), cv2.rotate(TF._sheet(), cv2.ROTATE_180)
    bez_klyucha = {k: v for k, v in RV.items() if k != 'vkl_storozh_poiska'}

    def nelzya(*a, **k):
        raise AssertionError('при ВЫКЛ сторож не зовётся')

    monkeypatch.setattr(V, 'storozh_poiska', nelzya)
    a = V.poisk_formy(plan, g, TF.FIT, dict(RV, vkl_storozh_poiska=False))
    ia = V.poisk_formy.info
    b = V.poisk_formy(plan, g, TF.FIT, bez_klyucha)
    assert a is not None and repr(a) == repr(b) and repr(ia) == repr(V.poisk_formy.info)
    assert 'storozh' not in ia


def test_vkl_vernoe_mesto_ostayotsya():
    plan, g = TF._plan(), cv2.rotate(TF._sheet(), cv2.ROTATE_180)
    bylo = V.poisk_formy(plan, g, TF.FIT, dict(RV, vkl_storozh_poiska=False))
    stalo = V.poisk_formy(plan, g, TF.FIT, dict(RV, vkl_storozh_poiska=True))
    assert stalo is not None, V.poisk_formy.prichina
    assert stalo['gomografiya'] == bylo['gomografiya']
    assert stalo['poisk']['storozh']['otryv'] >= PG.rules()['malo_tochek_min_otryv']


def test_fasad_ne_prokhodit():
    prichina, chisla = V.storozh_poiska(TF._plan(), TF.FIT, _X(_fasad()), _na_meste)
    assert prichina and 'отрыв' in prichina, chisla
    assert chisla['otryv_reshaet'] is True and chisla['dolya_3px'] > 0.9      # фасад именно «весь в линиях», а не пустая маска
    assert chisla['otryv'] < PG.rules()['malo_tochek_min_otryv']
    prichina, chisla = V.storozh_poiska(TF._plan(), TF.FIT, _X(TF._sheet()), _na_meste)
    assert prichina is None, (prichina, chisla)


def test_malo_linij_otryv_ne_reshaet():
    """бледный лист: маска видит лишь верхнюю стену — доля точек в 3 px мала, отрыв не судит (совет 225, А2)."""
    g = np.full(TF.SHAPE, 255, np.uint8)
    g[:130] = TF._sheet()[:130]
    prichina, chisla = V.storozh_poiska(TF._plan(), TF.FIT, _X(g), _na_meste)
    assert chisla['dolya_3px'] < PG.TS.rules()['privyazka']['fit_min_doli_3px'] and chisla['otryv_reshaet'] is False
    assert prichina is None, (prichina, chisla)


def test_plan_tochka_ne_prokhodit():
    X = _X(TF._sheet())
    c = X['c']
    prichina, chisla = V.storozh_poiska(TF._plan(), TF.FIT, X, lambda Q: c + 0.05 * (np.asarray(Q, float) - c))
    assert prichina and 'меньше' in prichina and chisla['dolya_lista'] < 0.05, (prichina, chisla)


def test_vkl_otkaz_i_ne_poschitalsya(monkeypatch):
    plan, g = TF._plan(), cv2.rotate(TF._sheet(), cv2.ROTATE_180)
    Rv = dict(RV, vkl_storozh_poiska=True)
    monkeypatch.setattr(PG, '_otryv', lambda *a: 0.0)                 # доля в 3 px на этом листе высокая — отрыв судит
    assert V.poisk_formy(plan, g, TF.FIT, Rv) is None
    assert 'сторож поиска: отрыв' in V.poisk_formy.prichina and V.poisk_formy.prichina.endswith('поиск не принят')

    def upal(*a):
        raise RuntimeError('нет данных')

    monkeypatch.setattr(PG, '_otryv', upal)
    assert V.poisk_formy(plan, g, TF.FIT, Rv) is None
    assert 'не посчитан' in V.poisk_formy.prichina
