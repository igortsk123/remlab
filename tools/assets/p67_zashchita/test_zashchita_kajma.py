"""Тесты каймы 2 px в zashchita_sosedej.ocenit (Z4308, Астра №11 «ножки чистые»): синтетика на масках, без GLB. Номера товаров — только здесь."""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import zashchita_sosedej as Z  # noqa: E402

FORMA_OK = dict(status='ok', prichina='')
SHAPE = (200, 200)
PAS = dict(product_id='tst', parts=[dict(part_id='d0', pack_ids=['d0'], material='metal', status='planned'),
                                    dict(part_id='ostatok', pack_ids=[], material='velour', status='planned')])
D0 = np.zeros(SHAPE, bool)
D0[0:100, 0:100] = True                      # металл
OBIV = np.zeros(SHAPE, bool)
OBIV[0:100, 100:200] = True                  # обивка вплотную справа: шов на колонке 100
MASKS = {'d0': D0, '': OBIV}


def polosa(c0, c1):
    m = np.zeros(SHAPE, bool)
    m[0:100, c0:c1] = True
    return m


def stroka(izm, **kw):
    rows = Z.ocenit(izm | OBIV, MASKS, Z.zashchishchennye(PAS, 'tkan'), **kw)
    return {r['id']: r for r in rows}['d0']


def test_rasshirit_na_dva_pixelya():
    m = np.zeros((11, 11), bool)
    m[5, 5] = True
    assert int(Z.rasshirit(m, 0).sum()) == 1 and int(Z.rasshirit(m, 1).sum()) == 9 and int(Z.rasshirit(m, 2).sum()) == 25
    assert Z.rasshirit(m, 2)[3:8, 3:8].all()


def test_tkan_v_kajme_2px_ne_schitaetsya_i_chislo_vyvoditsya():
    r = stroka(polosa(98, 100))
    assert r['status'] == 'ok' and r['kajma_tekselej'] == 200 and r['tekselej'] == 9800 and r['stik_tekselej'] == 0
    assert r['izm_chistaya'] == 0.0
    st, pr = Z.itog([r, dict(id='', zashch=False, status='razresheno')], FORMA_OK)
    assert st == 'OK'


def test_tkan_dalshe_kajmy_na_metalle_fail():
    r = stroka(polosa(96, 100))                       # 4 px: два за каймой
    assert r['status'] == 'FAIL' and r['izm_chistaya'] > Z.DOLYA_MAX


def test_tkan_na_metalle_daleko_ot_shva_fail():
    z = np.zeros(SHAPE, bool)
    z[20:60, 10:50] = True                            # 1600 текселей в глубине детали
    assert stroka(z)['status'] == 'FAIL'


def test_bez_kajmy_shov_dayot_fail():
    r = stroka(polosa(98, 100), kajma=0)              # прежнее поведение: шов считался изменением
    assert r['status'] == 'FAIL' and r['kajma_tekselej'] == 0 and r['tekselej'] == 10000


def test_obshchij_uv_otnoshenie_ne_sdvigaetsya_kajmoj():
    """доля общих текселей считается от всех текселей детали: кайма её не раздувает и не прячет"""
    p = dict(product_id='tst', parts=[dict(part_id='d0', pack_ids=['d0'], material='metal', status='planned'),
                                      dict(part_id='ostatok', pack_ids=[], material='velour', status='planned')])
    d0 = np.zeros(SHAPE, bool)
    d0[0:100, 50:150] = True
    obiv = np.zeros(SHAPE, bool)
    obiv[0:200, 100:200] = True
    rows = Z.ocenit(obiv, {'d0': d0, '': obiv}, Z.zashchishchennye(p, 'tkan'))
    r0 = {r['id']: r for r in rows}['d0']
    assert (r0['stik_tekselej'], r0['kajma_tekselej'], r0['tekselej']) == (5000, 200, 4800) and r0['status'] == 'ok'


def test_tkan_berutsya_iz_repo_a_ne_iz_mnt():
    """_tkan() в чистом процессе (без TKAN_KOD, без наших путей в sys.path) находит модуль в tools/assets/p67_tkan рядом с репо — один источник"""
    import subprocess
    pytest = __import__('pytest')
    import cv2  # noqa: F401 — в CI есть (requirements-ci-scout-selftest.txt); молчаливый пропуск не допускаем
    kod = ("import sys; sys.path.insert(0, %r); import zashchita_sosedej as Z; T = Z._tkan(); print(T.__file__)" % HERE)
    env = {k: v for k, v in os.environ.items() if k not in ('TKAN_KOD', 'PYTHONPATH')}
    out = subprocess.run([sys.executable, '-I', '-c', kod], capture_output=True, text=True, env=env, cwd='/')
    assert out.returncode == 0, out.stderr[-500:]
    put = os.path.realpath(out.stdout.strip().splitlines()[-1])
    assert put == os.path.realpath(os.path.join(os.path.dirname(HERE), 'p67_tkan', 'tkan_ne_na_metall.py'))
