"""Проверка «сплющивание» (T-20261212-01): мера «габарит модели против размеров карточки по осях Ш/В/Г» без шагов, фото, сети и денег.
Таблица — реальные габариты сырых моделей ночи 11→12.12 (`mesh_rovno_razmer.plan` → `габарит_ровный_см`, м → боксом) и карточки; ожидание — по замеру.
Честно о границе: у 196107 и 508417 в папке лежит повтор (попытка 2) — габарит в пределах 20 %, меру они проходят; их брак — не габарит (клин / перепутанные Ш,Г),
это ловят сторожа углов и карточка `card_dims_flat`, не эта мера.
    python3 tools/scout/konveyer/tests/test_splyushch.py          (или pytest tools/scout/konveyer/tests/test_splyushch.py)"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
sys.path.append(os.path.join(ROOT, 'tools', 'scout', 'salad', 'trellis'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_splyushch')

import mesh_c_pose as MP  # noqa: E402
from tools.scout.konveyer import splyushch as SP  # noqa: E402

# номер → (габарит ровной сырой модели x,y,z в см, карточка Ш×В×Г см, брак по габариту?, ось с наибольшим отклонением)
BRAK = {
    '612839 диван (r3: похож с оговоркой)': ((67.5, 30.0, 98.7), [205, 92, 112], True, 'В'),
    '736557 обувница (r3: не похожа)': ((52.8, 83.5, 61.8), [60, 107, 23], True, 'В'),            # Ш +19 · В +57 · Г −47: сплющена по высоте, глубина раздута
    '576403 шкаф-купе (r3: не похож)': ((81.3, 87.1, 80.6), [177, 220, 60], True, 'В'),
}
NE_BRAK = {
    '196107 шкаф, повтор (клин, не габарит)': ((33.6, 88.4, 24.4), [87, 242, 52]),
    '508417 банкетка (ложный отказ был от Ш/Г карточки)': ((89.1, 33.6, 40.5), [122, 45, 46]),
    '258224 годный': ((88.5, 38.7, 25.7), [143, 60, 40]),
    '9993590 годный': ((81.4, 47.8, 61.8), [42, 25, 35]),
}


def korobka(sm):
    v, f = MP._box([a / 100.0 for a in sm])
    return v, f


def test_izvestnyj_brak_lovitsya():
    for imya, (gab, card, _, os_) in BRAK.items():
        v, f = korobka(gab)
        r = SP.izmerit(v, card, faces=f)
        assert r['status'] == SP.NE_PROSHLA, (imya, r)
        assert r['prichina'].startswith('splyushchivanie: '), r['prichina']
        assert r['chisla']['os'] == os_, (imya, r['chisla'])
        assert r['chisla']['max_pct'] > 100 * SP.POROG


def test_godnye_i_v_predelah_ne_lozhnye():
    for imya, (gab, card) in NE_BRAK.items():
        v, f = korobka(gab)
        r = SP.izmerit(v, card, faces=f)
        assert r['status'] == SP.PROSHLA, (imya, r)
        assert r['chisla']['max_pct'] <= 100 * SP.POROG


def test_znak_i_os():
    v, f = korobka((100, 50, 40))
    r = SP.izmerit(v, [100, 100, 40], faces=f)                                   # высота модели вдвое меньше карточки — сплющена по В (+)
    assert r['chisla']['otklonenie_pct'][1] > 0 and r['chisla']['splyushchena_po'] == ['В'], r
    r = SP.izmerit(v, [100, 50, 20], faces=f)                                    # глубина модели вдвое больше карточки — раздута по Г (−)
    assert r['chisla']['otklonenie_pct'][2] < 0 and r['chisla']['razduta_po'] == ['Г'], r


def test_obshchij_masshtab_ne_brak():
    v, f = korobka((100, 50, 40))
    for k in (0.1, 1.0, 7.3):
        assert SP.izmerit(v * k, [100, 50, 40], faces=f)['status'] == SP.PROSHLA


def test_poryadok_osej_zakonnoe_sh_menshe_g():
    v, f = korobka((40, 50, 100))                                                # карточка с Ш < Г (законно): не «перестановка», не брак
    r = SP.izmerit(v, [40, 50, 100], faces=f)
    assert r['status'] == SP.PROSHLA and r['chisla']['osi_pereputany'] is False, r


def test_ne_provereno_i_ne_primenyaetsya():
    v, f = korobka((100, 50, 40))
    assert SP.izmerit(v, None, faces=f)['status'] == SP.NE_PROVERENO
    assert SP.izmerit(v, [100, 0, 40], faces=f)['status'] == SP.NE_PROVERENO
    assert SP.izmerit(v, [100, 50, 40], 'ковёр', faces=f)['status'] == SP.NE_PRIMENYAETSYA
    r = SP.izmerit_glb(os.path.join(HERE, 'net-takogo-fajla.glb'), [100, 50, 40])
    assert r['status'] == SP.NE_PROVERENO and 'не прочитан' in r['prichina'], r  # «прошла» без измерения не бывает


def test_povernutyj_korob_ne_lozhnyj_otkaz():
    """Гипотеза владельца TG 5044: короб 122×45×46, повёрнутый вокруг вертикали на 20–35°, по осям сцены даёт ~126×108 — ложное «не сходится»."""
    import numpy as np
    bv, bf = MP._box([1.22, 0.45, 0.46])
    for yw in (35, -35, 20):
        rot = bv @ MP.ry(yw).T
        for faces, kak in ((bf, 'с гранями'), (np.zeros((1, 3), int), 'граней нет')):
            r = SP.izmerit(rot, [122, 45, 46], faces=faces)
            assert r['status'] == SP.PROSHLA and r['chisla']['max_pct'] < 3, (yw, kak, r['chisla'])
        assert SP.izmerit(rot, [122, 45, 46], faces=np.zeros((1, 3), int), yaw='staryj_forma')['status'] == SP.NE_PROSHLA   # как было до правки: ложный отказ
        assert SP.izmerit(rot, [122, 45, 46], faces=bf, yaw='bez_povorota')['status'] == SP.NE_PROSHLA                      # голый AABB


def test_porog_odin_istochnik_s_shagom_forma():
    from tools.scout.konveyer import shag_forma as SF
    assert SP.POROG == SF.DEFAULTS['rastyazhka_peredelka'] == 0.20


def test_samotest_modulya():
    assert SP.selftest() == 0


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('ok  ', name)
    print(f'ИТОГ: {n} из {n}')
