"""Швы фасада кодом (T-20261212-fasad-shvy, TG 5389/5421): линии на синтетике, сверка «швов на фото = на форме ±2 %» (ловит и лишний, и пропавший шов),
правила шага, самопроверка модуля целиком (разбиение без висячих узлов, канавка нужной глубины, выравнивание волны, откат при несовпадении).
    pytest tools/scout/konveyer/tests/test_fasad_shvy.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_fasad_shvy')

import numpy as np  # noqa: E402
from tools.scout.konveyer import fasad_shvy as FS  # noqa: E402


def test_pravila_chitayutsya_i_v_dopustimyh_predelah():
    R = FS.rules()
    assert R['version'].startswith('fs-')
    assert 0 < R['glubina_dolya'] < R['shirina_dolya'] < 0.02          # канавка узкая и мельче своей ширины
    assert 0 < R['provera_dopusk_dolya'] <= 0.02                       # допуск проверки «фото = форма» — не шире 2 %
    assert R['razmer_max_mb'] <= 5.0                                   # предел файла конвейера
    assert R['max_shvov'] >= 3


def test_linii_nahodit_dve_vertikali_i_gorizontal():
    R = FS.rules()
    m = np.zeros((600, 1400), np.uint8)
    m[:, 500:504] = 1
    m[:, 1040:1043] = 1
    m[300:303, 500:1040] = 1
    sh = FS.linii(m, R)
    vid = sorted(s['vid'] for s in sh)
    assert vid == ['h', 'v', 'v'], vid


def test_linii_ne_beret_pyatno_i_korotkuyu_cherty():
    R = FS.rules()
    m = np.zeros((600, 1400), np.uint8)
    m[200:260, 300:420] = 1        # пятно (тень, рисунок) — не линия
    m[100:130, 900:903] = 1        # короче порога длины — ручка/засечка
    assert FS.linii(m, R) == []


def test_sovpalo_lovit_lishniy_i_propavshiy_shov():
    nx, ny = 1000, 500
    a = [{'vid': 'v', 'pos': 280.0, 'lo': 15, 'hi': 485}, {'vid': 'h', 'pos': 260.0, 'lo': 280, 'hi': 700}]
    same = [{'vid': 'v', 'pos': 285.0, 'lo': 15, 'hi': 485}, {'vid': 'h', 'pos': 265.0, 'lo': 280, 'hi': 700}]
    assert FS.sovpalo(a, same, nx, ny, 0.02)
    assert not FS.sovpalo(a, same[:1], nx, ny, 0.02)                                                    # пропал шов
    assert not FS.sovpalo(a, same + [{'vid': 'v', 'pos': 900.0, 'lo': 0, 'hi': 500}], nx, ny, 0.02)    # лишний шов
    assert not FS.sovpalo(a, [{**same[0], 'pos': 320.0}, same[1]], nx, ny, 0.02)                        # сдвиг больше допуска 2 %


def test_samoproverka_modulya():
    assert FS.selftest() == 0


def test_belyj_spisok_kategorij():
    R = FS.rules()
    for ok in ("шкаф", "комод", "тв-тумба", "тумба прикроватная", "обувница", "стенка", "Шкаф-купе "):
        assert FS.kategoriya_podhodit(ok, R), ok
    for no in ("диван", "стул", "кровать", "стеллаж", "полка", "зеркало", "люстра", "ковёр", "стол обеденный", "консоль", "витрина", "", None):
        assert not FS.kategoriya_podhodit(no, R), no
    raw = json.load(open(os.path.join(ROOT, "tools", "scout", "rules", "fasad-shvy.json"), encoding="utf-8"))
    assert set(raw["_kategorii_chisla"]) == set(raw["kategorii"])


def _seam(vid, pos, lo, hi):
    return {"vid": vid, "pos": float(pos), "lo": float(lo), "hi": float(hi)}


def test_opora_snimaet_otrezok_posredi_paneli_i_ostavlyaet_stykovku():
    R = FS.rules()
    nx, ny = 1400, 600
    real = [_seam("v", 700, 0, 600), _seam("h", 300, 0, 1400), _seam("h", 150, 700, 1400)]    # две сквозные + ящичный шов, упирающийся в вертикаль и в кромку
    grain = _seam("h", 450, 200, 500)                                                    # рисунок дерева: оба конца посреди панели
    keep, out = FS.opora(real + [grain], nx, ny, R)
    assert grain in out and all(s in keep for s in real)


def test_opora_snimaet_cepochkoj():
    R = FS.rules()
    a = _seam("h", 300, 200, 500)                  # конец упирается в b, другой — в воздух
    b = _seam("v", 500, 250, 350)                  # b висит на a и не доходит до кромки
    keep, out = FS.opora([a, b], 1400, 600, R)
    assert keep == [] and len(out) == 2


def test_proverka_realizovan_i_lishnij():
    R = FS.rules()
    nx, ny, d = 1000, 400, 0.001
    hm = np.zeros((ny, nx))
    hm[:, 498:502] = -d                             # канавка на месте шва
    sh = [_seam("v", 500, 0, ny)]
    pv = FS.proverka(sh, [_seam("v", 500, 0, ny)], hm, d, nx, ny, R)
    assert pv["ok"] and pv["realizovano"][0] >= 0.99
    assert not FS.proverka([_seam("v", 300, 0, ny)], [], hm, d, nx, ny, R)["ok"]          # шов фото на форме не прорезан
    pv2 = FS.proverka(sh, [_seam("v", 500, 0, ny), _seam("h", 200, 0, nx)], hm, d, nx, ny, R)
    assert not pv2["ok"] and pv2["lishnie_s_oporoj"] == 1                                 # лишняя сквозная линия на форме
