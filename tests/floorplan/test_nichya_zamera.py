"""Ничья двух вариантов замера стены решается правилом, а не порядком обхода множества (T-20261203-14u, находка 14s, совет 165).

Порядок множества строк меняется с PYTHONHASHSEED, а на сайте каждое задание — свой интерпретатор. Один и тот же вход гоняется настоящими
функциями (`polosa._kuski_zamer` — форма полосы, `podtyazhka.predlozhenie_a` — вид линии по окнам) в интерпретаторах с разными зёрнами:
ответ один. Зёрна 0 и 2 дают разный порядок {'zalivka','kontur'}, но один и тот же {'один','пара'} — поэтому берётся ещё зерно 1.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ETAZHI = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan' / 'etazhi'
ZERNA = ('0', '1', '2')

PROGON = r'''
import json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, sys.argv[1])
import podtyazhka as PT
import polosa as PL

R = json.loads((Path(sys.argv[1]) / 'rules' / 'podtyazhka.json').read_text(encoding='utf-8'))
s = 2.0
st = PT.Stena(lambda pts: np.array(pts, float) * s, s, np.array([100.0, 100.0]), np.array([300.0, 100.0]))


def forma(kuski):
    """kuski — [(форма, R², ширина)]: точки на одной прямой, различаются только формой, R² и шириной."""
    pts = [(n, 60.0 + 80.0 * n, 160.0, w, 2.0, fm, 1.0, r2) for n, (fm, r2, w) in enumerate(kuski)]
    o = PL._kuski_zamer(None, st, dict(R, polosa_opora=False), None, pts, len(pts), np.zeros((321, 400)), None, 20.0)
    return [o['forma'], o['W_px'], o['r2']]


def vid(okna):
    """okna — по окнам вдоль стены (шесть по 60 px и хвост 40 px): 'один' / 'пара' / None (линии в окне нет). → какой вид взят."""
    otvety = iter(None if v is None else {'c': 10.0, 'w': 20.0, 'vid': v, 'amb': False} for v in okna)
    doli, dopuski = iter([0.0, 1.0]), []

    def share(dt, p0, p1, tol, skip_t):                   # вид виден по допуску «после»: у пары — половина ширины, у одной линии — как «до»
        dopuski.append(tol)
        return next(doli)
    PT._okno_a, PT.share = lambda *a: next(otvety), share
    o = PT.predlozhenie_a(np.full((600, 800), 255, np.uint8), None, st, [], 'interior', R)
    assert o['reshenie'] == 'dvigat' and len(dopuski) == 2, o
    return 'один' if dopuski[1] == dopuski[0] else 'пара'


Z, K = 'zalivka', 'kontur'
O, P = 'один', 'пара'
print(json.dumps({
    'poryadok': [list({Z, K}), list({O, P})],
    'forma_r2_kontur': forma([(Z, .85, 20.0), (K, .99, 12.0), (Z, .85, 20.0), (K, .99, 12.0)]),
    'forma_r2_zalivka': forma([(Z, .99, 20.0), (K, .85, 12.0), (Z, .99, 20.0), (K, .85, 12.0)]),
    'forma_polnaya_nichya': forma([(Z, .90, 20.0), (K, .90, 12.0), (Z, .90, 20.0), (K, .90, 12.0)]),
    'forma_bolshinstvo': forma([(K, .81, 12.0), (K, .81, 12.0), (K, .81, 12.0), (Z, .99, 20.0)]),
    'vid_dlinnee_odin': vid([O, O, O, P, P, None, P]),
    'vid_dlinnee_para': vid([P, P, P, O, O, None, O]),
    'vid_polnaya_nichya': vid([O, O, O, P, P, P, None]),
    'vid_bolshinstvo': vid([O, O, O, O, P, P, P]),
}))
'''


def _progon(zerno):
    r = subprocess.run([sys.executable, '-c', PROGON, str(ETAZHI)], env=dict(os.environ, PYTHONHASHSEED=zerno, PYTHONDONTWRITEBYTECODE='1'),
                       capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_nichya_odin_otvet_pri_lyubom_zerne():
    rez = [_progon(z) for z in ZERNA]
    poryadki = [r.pop('poryadok') for r in rez]
    for n in (0, 1):                                      # контроль: порядок обхода обоих множеств в этих зёрнах правда разный
        assert len({tuple(p[n]) for p in poryadki}) > 1, poryadki
    assert rez[0] == rez[1] == rez[2]
    assert rez[0] == {
        'forma_r2_kontur': ['kontur', 12.0, 0.99],        # поровну точек — выше R²
        'forma_r2_zalivka': ['zalivka', 20.0, 0.99],
        'forma_polnaya_nichya': ['zalivka', 20.0, 0.9],   # и R² поровну — по имени
        'forma_bolshinstvo': ['kontur', 12.0, 0.81],      # большинство точек важнее R²
        'vid_dlinnee_odin': 'один',                       # поровну окон — больше суммарная длина
        'vid_dlinnee_para': 'пара',
        'vid_polnaya_nichya': 'пара',                     # и длина поровну — по имени
        'vid_bolshinstvo': 'один',
    }
