"""Z180-ochered-s42 (a13): порог простоя окна пула при запасе готовых задач (tools/direktor/raspredelenie_okon.py: porog_prostoya, ключ prostoj_min_pri_zapase).
Готовых к выдаче ≥ числа простаивающих окон → порог prostoj_min_pri_zapase (5 мин, не выше prostoj_min); иначе прежний prostoj_min (10)."""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
sys.path.insert(0, os.path.dirname(__file__))
import raspredelenie_okon as R  # noqa: E402
import test_raspredelenie_okon as T  # noqa: E402  (помощники Z, okno, RES, KONF — только имена, тесты не собираются повторно)

KONF = R.proverit_konfig({})


def gotovye(k):
    return [T.Z(f'Z9{i}', 1 + i % 7, id_=i + 1, t=i) for i in range(k)]


def okna(k, mins):
    return [T.okno(i + 1, mins=mins) for i in range(k)]


def kto_poluchil(zadachi, stroki, konf=KONF, modul=R):
    gody, _otsev = modul.svobodnye(stroki, zadachi, {}, T.RES, konf)
    return len(gody)


def test_umolchanie_5_i_validaciya_0_120():
    assert KONF['prostoj_min_pri_zapase'] == 5 and KONF['prostoj_min'] == 10
    assert R.proverit_konfig({'prostoj_min_pri_zapase': 0})['prostoj_min_pri_zapase'] == 0
    assert R.proverit_konfig({'prostoj_min_pri_zapase': 120})['prostoj_min_pri_zapase'] == 120
    for plohoe in (-1, 121, 'пять', True):
        with pytest.raises(ValueError):
            R.proverit_konfig({'prostoj_min_pri_zapase': plohoe})


def test_zapas_5_gotovyh_3_prostaivayushchih_prostoj_6_okno_poluchaet():
    assert kto_poluchil(gotovye(5), okna(3, 6)) == 3


def test_net_zapasa_2_gotovyh_3_prostaivayushchih_prostoj_6_okno_ne_poluchaet():
    gody, otsev = R.svobodnye(okna(3, 6), gotovye(2), {}, T.RES, KONF)
    assert gody == [] and all(p == 'не простаивает ≥ порога' for _o, p in otsev)


def test_ravno_gotovyh_i_prostaivayushchih_eto_zapas_granica_ge():
    assert kto_poluchil(gotovye(3), okna(3, 6)) == 3      # ровно 3 из 3 — запас (≥); мутант «>» это ломает
    assert kto_poluchil(gotovye(2), okna(3, 6)) == 0


def test_granica_porogov_5_i_10_minut():
    # Z180-ochered-s54: окно, дошедшее до порога до следующего круга пула (krug_vpered_min=1), берётся в текущий — граница на минуту раньше
    assert kto_poluchil(gotovye(5), okna(3, 5)) == 3      # запас: 5 мин — получает
    assert kto_poluchil(gotovye(5), okna(3, 4)) == 3      # запас: 4 мин + 1 до круга = порог 5 — получает в этом круге
    assert kto_poluchil(gotovye(5), okna(3, 3)) == 0      # запас: 3 мин — нет
    assert kto_poluchil(gotovye(2), okna(3, 8)) == 0      # без запаса: 8 мин — нет
    assert kto_poluchil(gotovye(2), okna(3, 9)) == 3      # без запаса: 9 + 1 = прежние 10 мин — да
    assert kto_poluchil(gotovye(2), okna(3, 10)) == 3


def test_prostoj_min_ne_ponizhaetsya_zapasom_vyshe_nego():
    konf = R.proverit_konfig({'prostoj_min': 3})
    assert kto_poluchil(gotovye(5), okna(3, 3), konf) == 3      # порог при запасе не поднимается выше prostoj_min
    assert kto_poluchil(gotovye(5), okna(3, 2), konf) == 3      # 2 мин + 1 до круга = порог 3 (s54)
    assert kto_poluchil(gotovye(5), okna(3, 1), konf) == 0


def test_okna_ne_prostaivayushchie_i_vedushchego_ne_schitayutsya():
    stroki = okna(2, 6) + [T.okno(7, vid='rabota', mins=40)]
    assert kto_poluchil(gotovye(2), stroki) == 2      # простаивающих 2, готовых 2 → запас; рабочее окно в счёт не идёт
    ved = {'1': ('m1', 'work:remlab-a1')}
    gody, otsev = R.svobodnye(okna(2, 6), gotovye(2), ved, T.RES, KONF)
    assert [o['okno'] for o in gody] == ['work:remlab-a2'] and any(p == 'окно ведущего' for _o, p in otsev)


def test_cherez_raspredelit_okno_poluchaet_zadachu_pri_zapase():
    zad = T.zadachi_po(na_napr=1, napr=range(1, 8))      # 7 готовых
    r = R.raspredelit(zad, okna(3, 6), {}, T.RES, KONF)
    assert len(r['naznacheniya']) == 3
    r2 = R.raspredelit(zad[:2], okna(3, 6), {}, T.RES, KONF)      # 2 готовых при 3 окнах — порог 10, простой 6 → никто
    assert r2['naznacheniya'] == []


def test_mutant_ge_na_gt_ubit_testami():
    """мутант: «gotovo >= prost» → «gotovo > prost» — граница 3/3 должна упасть."""
    src = open(R.__file__, encoding='utf-8').read()
    assert src.count('gotovo >= prost') == 1
    mut = types.ModuleType('raspredelie_mut')
    mut.__file__ = R.__file__
    exec(compile(src.replace('gotovo >= prost', 'gotovo > prost'), R.__file__, 'exec'), mut.__dict__)
    assert kto_poluchil(gotovye(3), okna(3, 6), KONF, mut) == 0      # мутант не даёт окнам порог 5 при равенстве
    assert kto_poluchil(gotovye(3), okna(3, 6)) == 3      # оригинал даёт — тест границы различает
