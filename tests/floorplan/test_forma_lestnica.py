"""Защита формы — меньший поворот вместо отказа (T-20261203-14q, совет 163 п. 2; tools/floorplan/etazhi/podtyazhka.py menshij_povorot и лестница в podtyanut,
rules/podtyazhka.json vkl_forma_lestnica). Синтетика: у Клода перегородка прямая и сдвинута, на листе она чуть наклонена — полный поворот ломает пару с соседями.
  • половина поворота проходит сверку формы — берётся половина;
  • половина не проходит — только сдвиг;
  • где полный поворот проходит и где поворота нет — план тот же, что без правила; по умолчанию ВЫКЛ."""
import json
import math

import numpy as np
import pytest

import test_podtyazhka as TP
from test_podtyazhka import _plastilin_vykl  # noqa: F401  (autouse: пластилин ВЫКЛ)

P = TP.P
RL = dict(TP.RP, vkl_forma_lestnica=True, forma_iskazh=True)
RV = dict(RL, vkl_forma_lestnica=False)


def _naklon(grad, seredina=292.0):
    """лист: перегородка p наклонена на grad к вертикали, середина на x = seredina; у Клода — вертикаль x = 300."""
    d = 200.0 * math.tan(math.radians(grad))
    return TP._kosoj_list(seredina - d, seredina + d, 300.0, 300.0)


def _gon(grad, R):
    pk, g, fit = _naklon(grad)
    p3, zh = P.podtyanut(pk, g, fit, R)
    A, B = TP._p(p3)
    return math.degrees(math.atan2(B[0] - A[0], B[1] - A[1])), (A[0] + B[0]) / 2.0, {x["id"]: x for x in zh["steny"]}["p"], zh["svodka"].get("forma") or {}, p3


@pytest.mark.parametrize("grad,dolya", [(1.7, 0.5), (2.6, 0.0)])
def test_menshij_povorot_vmesto_otkaza(grad, dolya):
    ug0, x0, r0, _f0, _p0 = _gon(grad, RV)
    assert r0["reshenie"] == "net" and "повернулась" in r0["prichina"] and abs(x0 - 300) <= 0.5, (r0, x0)   # без правила стена брошена целиком
    ug, x, r, forma, _p = _gon(grad, RL)
    assert r["reshenie"] == "podtyanuta" and r["forma_dolya_povorota"] == dolya, r
    assert abs(x - 292) <= 2.0, x                                                                         # середина — на своей полосе
    assert abs(abs(ug) - dolya * grad) <= 0.4, ug
    assert not forma["ugly_narusheno"] and [s["stena"] for s in forma["lestnica"]].count("p") == (1 if dolya else 2), forma


def test_polnyj_povorot_i_sdvig_bez_izmenenij():
    """полный поворот проходит (косая по своей полосе) и сдвиг без поворота — правило ничего не меняет."""
    for pk, g, fit in (TP._kosoj_list(230, 370, 260.1, 339.9), TP._kosoj_list(292, 292, 300, 300)):
        a, za = P.podtyanut(pk, g, fit, RV)
        b, zb = P.podtyanut(pk, g, fit, RL)
        assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True) and za == zb and "lestnica" not in (zb["svodka"].get("forma") or {})
        assert za["svodka"]["podtyanuto"] >= 1


def test_dolya_povorota_geometriya():
    a0, b0 = np.array([0.0, 0.0]), np.array([400.0, 0.0])
    p = {"povorot": {"A": [3.0, 20.0], "B": [401.0, 40.0], "ugol_deg": 2.9}}
    celyj = P.menshij_povorot(p, a0, b0, 1.0)["povorot"]
    assert np.allclose(celyj["A"], [3.0, 20.0]) and np.allclose(celyj["B"], [401.0, 40.0])
    sdvig = P.menshij_povorot(p, a0, b0, 0.0)["povorot"]
    assert np.allclose(sdvig["A"], [0.0, 30.0]) and np.allclose(sdvig["B"], [400.0, 30.0]) and sdvig["ugol_deg"] == 0.0
    pol = P.menshij_povorot(p, a0, b0, 0.5)["povorot"]
    assert np.allclose(pol["A"], [1.5, 25.0]) and np.allclose(pol["B"], [400.5, 35.0]) and pol["ugol_deg"] == 1.45 and pol["ugol_polnyj_deg"] == 2.9


def test_po_umolchaniyu_vyklyucheno():
    assert P.load_rules()["vkl_forma_lestnica"] is False
