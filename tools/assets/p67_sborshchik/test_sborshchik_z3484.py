"""Тесты Z3484 (sborshchik_glb_z3484): единый сборщик GLB из слоёв. Номера товаров — только здесь. Запуск на cpu1:
/home/remlab/venvs/scout/bin/python -I -B test_sborshchik_z3484.py   (нужны numpy, PIL с AVIF). Временные папки — /tmp/sbor-test-* (сам код ничего не удаляет)."""
import io
import itertools
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
N41 = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, N41)
import numpy as np  # noqa: E402
import sborshchik_glb_z3484 as S  # noqa: E402
import test_ves_v_dopusk_c4 as TV  # noqa: E402  (фикстура GLB: картинка 384² + «геометрия»)
import vorota_vesa as V  # noqa: E402
from n60_glb_zamena import Glb  # noqa: E402

KONF = dict(S.prochitat_konfig(), sosedi_p99_maks=2.0)          # крошечная картинка 384² — кодек меняет соседей сильнее, чем на реальном атласе (см. sosedi_kommentarij)
BAZA_MN = 4          # в тестах база веса = размер входа × 4: вес не мешает там, где проверяется другое
ZERNO = 3
SPEEDY = (4,)
SHKALY = (1.0,)


def vhod(materialy=3):
    bio = io.BytesIO()
    TV.kartinka(zerno=ZERNO).save(bio, 'AVIF', quality=95, speed=4)           # зерно мелкое: у реальных атласов шум не белый
    data = TV.sobrat_glb(bio.getvalue(), np.random.RandomState(9).bytes(20000))
    G = Glb(data)
    G.js['materials'] = [{'name': 'm%d' % i, 'pbrMetallicRoughness': {'metallicFactor': 0.0, 'roughnessFactor': 0.5, 'baseColorFactor': [1, 1, 1, 1]}} for i in range(materialy)]
    return G.build(G.img_bytes)


def papka():
    return tempfile.mkdtemp(prefix='sbor-test-')


def sloj(data, stage, tip, kvadrat, rgb=(200, 60, 60), alfa=255, raz=None, base=None, materialy=None, razresheno_materialy=None, shum=False, seed=1):
    """Слой: прямоугольник (y0, y1, x0, x1) цвета rgb; raz — прямоугольник разрешения (по умолчанию = квадрат слоя)."""
    G = Glb(data)
    h, w = np.array(G.image()).shape[:2]
    y0, y1, x0, x1 = kvadrat
    a = np.zeros((h, w), np.uint8)
    a[y0:y1, x0:x1] = alfa
    c = np.zeros((h, w, 3), np.uint8)
    c[y0:y1, x0:x1] = rgb
    if shum:
        yy, xx = np.mgrid[y0:y1, x0:x1]                                    # плавный «узор» (белый шум кодек не держит ни у кого)
        uz = 18 * np.sin(xx / (5.0 + seed)) * np.cos(yy / 7.0)
        c[y0:y1, x0:x1] = np.clip(np.array(rgb)[None, None, :] + uz[..., None], 0, 255).astype(np.uint8)
    r = np.zeros((h, w), bool)
    ry0, ry1, rx0, rx1 = raz or kvadrat
    r[ry0:ry1, rx0:rx1] = True
    d = papka()
    np.savez(os.path.join(d, 'sloj.npz'), rgb=c, alfa=a, razresheno=r)
    meta = {'stage': stage, 'product_id': 'n99', 'base_sha256': base or S.sha(data), 'tip': tip}
    if materialy:
        meta['materialy'] = materialy
        meta['razresheno_materialy'] = razresheno_materialy if razresheno_materialy is not None else [int(i) for i in materialy]
    json.dump(meta, open(os.path.join(d, 'sloj.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    return d


A, B, C = (0, 96, 0, 96), (0, 96, 288, 384), (288, 384, 0, 96)


def sobrat(data, papki, baza=None, konf=None):
    return S.sobrat(data, papki, baza or len(data) * BAZA_MN, konf or KONF, shkaly=SHKALY, speedy=SPEEDY)


def trio(data):
    return [sloj(data, 'cvet', 'cvet', A, (180, 40, 40)), sloj(data, 'tkan', 'tkan', B, (60, 120, 60), shum=True), sloj(data, 'metall', 'metall', C, (150, 150, 160))]


def test_sobiraetsya_odin_glb_geometriya_bajt_v_bajt():
    data = vhod()
    rep, gl = sobrat(data, trio(data))
    assert rep['status'] == 'СОБРАНО', rep.get('prichina')
    assert Glb(gl).rest == Glb(data).rest
    assert rep['geometriya_ta_zhe'] is True
    assert rep['ves']['status'] == 'ОК' and rep['kodirovanij_itogovyh'] == 1
    assert rep['poryadok'] == ['cvet', 'metall', 'tkan']                  # ранг, потом имя — не порядок подачи
    assert rep['izmeneno_pikselej'] > 0


def test_vhod_dekodiruetsya_odin_raz():
    data = vhod()
    chisla = []

    class Schet(Glb):
        def image(self):
            chisla.append(1)
            return Glb.image(self)
    rep, gl = S.sobrat(data, trio(data), len(data) * BAZA_MN, KONF, glb_cls=Schet, shkaly=SHKALY, speedy=SPEEDY)
    assert rep['status'] == 'СОБРАНО'
    assert len(chisla) == 1


def test_poryadok_nezavisimyh_sloev_ne_menyaet_rezultat():
    data = vhod()
    papki = trio(data)
    shi = set()
    for perm in itertools.permutations(papki):
        rep, gl = sobrat(data, list(perm))
        assert rep['status'] == 'СОБРАНО', rep.get('prichina')
        shi.add(S.sha(gl))
    assert len(shi) == 1


def test_sosedi_vne_sloev_ne_menyayutsya_ni_na_bit_do_kodirovaniya():
    data = vhod()
    img = np.array(Glb(data).image())
    sl = [S.zagruzit_sloj(p, S.sha(data), img.shape[:2], KONF, 3) for p in trio(data)]
    itog = S.nalozhit(img, S.poryadok(sl))
    zan = np.zeros(img.shape[:2], bool)
    for s in sl:
        zan |= s['alfa'] > 0
    assert zan.any() and (itog[~zan] == img[~zan]).all()
    assert (itog[zan] != img[zan]).any()


def test_sosedi_posle_kodirovaniya_blizki_k_kontrolyu_i_porog_rabotaet():
    data = vhod()
    papki = trio(data)
    rep, gl = sobrat(data, papki)
    assert rep['status'] == 'СОБРАНО' and rep['vybrano']['sosedi']['de00_p99'] <= KONF['sosedi_p99_maks']
    strogij = dict(KONF, sosedi_p99_maks=-1.0)          # порог, которого не пройти: код обязан отказать, а не отдать файл
    rep2, gl2 = sobrat(data, papki, konf=strogij)
    assert rep2['status'] == 'СОСЕДИ_ИЗМЕНИЛИСЬ' and gl2 is None


def test_zapis_vne_razresheniya_otkaz():
    data = vhod()
    d = sloj(data, 'tkan', 'tkan', B, raz=(0, 96, 300, 384))         # слой шире разрешения
    rep, gl = sobrat(data, [d])
    assert rep['status'] == 'ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ' and gl is None
    pustoe = sloj(data, 'derevo', 'derevo', A, raz=(0, 1, 0, 1))      # разрешения почти нет — запрещено всё остальное
    assert sobrat(data, [pustoe])[0]['status'] == 'ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ'


def test_staryj_sloj_ne_prinimaetsya():
    data = vhod()
    d = sloj(data, 'cvet', 'cvet', A, base='0' * 64)
    rep, gl = sobrat(data, [d])
    assert rep['status'] == 'СТАРЫЙ_СЛОЙ' and gl is None


def test_konflikt_odnogo_ranga_i_nakladka_raznyh_rangov_po_rangu():
    data = vhod()
    a = sloj(data, 'tkan', 'tkan', (0, 96, 0, 96))
    b = sloj(data, 'derevo', 'derevo', (48, 144, 48, 144))            # тот же ранг, пересечение 48×48
    rep, gl = sobrat(data, [a, b])
    assert rep['status'] == 'КОНФЛИКТ_СЛОЁВ' and gl is None
    # разные ранги на одних точках — ничего страшного: цвет → ткань, итог не зависит от порядка подачи
    c = sloj(data, 'cvet', 'cvet', (0, 96, 0, 96), (10, 200, 10))
    t = sloj(data, 'tkan', 'tkan', (0, 96, 0, 96), (200, 10, 10))
    r1, g1 = sobrat(data, [c, t])
    r2, g2 = sobrat(data, [t, c])
    assert r1['status'] == r2['status'] == 'СОБРАНО' and S.sha(g1) == S.sha(g2)
    img = np.array(Glb(data).image())
    sl = [S.zagruzit_sloj(p, S.sha(data), img.shape[:2], KONF, 3) for p in (t, c)]
    itog = S.nalozhit(img, S.poryadok(sl))
    assert tuple(itog[10, 10]) == (200, 10, 10)                         # поверх цвета легла ткань


def test_dubl_i_neizvestnyj_tip():
    data = vhod()
    a1, a2 = sloj(data, 'cvet', 'cvet', A), sloj(data, 'cvet', 'cvet', B)
    assert sobrat(data, [a1, a2])[0]['status'] == 'ДУБЛЬ_СЛОЯ'
    x = sloj(data, 'chto-to', 'volshebstvo', A)
    assert sobrat(data, [x])[0]['status'] == 'ОШИБКА_СЛОЯ'


def test_pustye_sloi_vozvrashchayut_vhod_bajt_v_bajt():
    data = vhod()
    assert sobrat(data, [])[1] == data
    nol = sloj(data, 'cvet', 'cvet', A, alfa=0)
    rep, gl = sobrat(data, [nol])
    assert rep['status'] == 'KEEP' and gl == data


def test_materialy_pravyatsya_tolko_nazvannye_klyuchi_nazvannyh_materialov():
    data = vhod()
    z = sloj(data, 'zerkalo', 'zerkalo', C, (200, 200, 210), materialy={'1': {'metallicFactor': 1.0, 'roughnessFactor': 0.05}})
    rep, gl = sobrat(data, [z])
    assert rep['status'] == 'СОБРАНО', rep.get('prichina')
    j0, j1 = Glb(data).js['materials'], Glb(gl).js['materials']
    assert j1[0] == j0[0] and j1[2] == j0[2]
    assert j1[1]['pbrMetallicRoughness']['metallicFactor'] == 1.0 and j1[1]['pbrMetallicRoughness']['roughnessFactor'] == 0.05
    assert j1[1]['pbrMetallicRoughness']['baseColorFactor'] == [1, 1, 1, 1] and j1[1]['name'] == 'm1'
    chuzhoj = sloj(data, 'metall', 'metall', C, materialy={'0': {'metallicFactor': 1.0}}, razresheno_materialy=[1])
    assert sobrat(data, [chuzhoj])[0]['status'] == 'ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ'
    lishnij = sloj(data, 'metall', 'metall', C, materialy={'0': {'doubleSided': True}})
    assert sobrat(data, [lishnij])[0]['status'] == 'ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ'
    netu = sloj(data, 'metall', 'metall', C, materialy={'7': {'metallicFactor': 1.0}})
    assert sobrat(data, [netu])[0]['status'] == 'ОШИБКА_СЛОЯ'
    vne = sloj(data, 'metall', 'metall', C, materialy={'0': {'metallicFactor': 7}})
    assert sobrat(data, [vne])[0]['status'] == 'ОШИБКА_СЛОЯ'


def test_konflikt_materiala_raznye_znacheniya_i_odinakovye():
    data = vhod()
    a = sloj(data, 'metall', 'metall', C, materialy={'1': {'metallicFactor': 1.0}})
    b = sloj(data, 'zerkalo', 'zerkalo', B, materialy={'1': {'metallicFactor': 0.0}})
    assert sobrat(data, [a, b])[0]['status'] == 'КОНФЛИКТ_МАТЕРИАЛА'
    b2 = sloj(data, 'zerkalo', 'zerkalo', B, materialy={'1': {'metallicFactor': 1.0}})
    assert sobrat(data, [a, b2])[0]['status'] == 'СОБРАНО'


def test_ves_ne_vlezaet_i_ves_vsegda_v_vorotah():
    data = vhod()
    rep, gl = sobrat(data, trio(data), baza=len(Glb(data).rest) + 600)       # база меньше самой геометрии — картинке места нет
    assert rep['status'] == 'ВЕС_НЕ_ВЛЕЗАЕТ' and gl is None
    rep, gl = sobrat(data, trio(data), baza=len(data))
    if rep['status'] == 'СОБРАНО':                                                # сжалось в +5 % — тогда вес обязан быть в допуске
        assert len(gl) <= V.MAKS_BAYT and len(gl) * 100 <= len(data) * (100 + V.MAKS_PRIROST_PROC)
    else:
        assert rep['status'] in ('ПОТЕРЯ_ВИДНА', 'СОСЕДИ_ИЗМЕНИЛИСЬ', 'ВЕС_НЕ_ВЛЕЗАЕТ') and gl is None


def test_polupozrachnyj_sloj_smeshivaetsya_s_osnovoj():
    data = vhod()
    img = np.array(Glb(data).image())
    d = sloj(data, 'pyatna', 'pyatna', A, (200, 100, 0), alfa=128)
    s = S.zagruzit_sloj(d, S.sha(data), img.shape[:2], KONF, 3)
    itog = S.nalozhit(img, [s])
    ozh = (img[20, 20].astype(int) * 127 + np.array([200, 100, 0]) * 128 + 127) // 255
    assert (itog[20, 20].astype(int) == ozh).all()
    assert (itog[200:, 200:] == img[200:, 200:]).all()


def test_geometriya_isportilas_otkaz():
    data = vhod()

    class Isporchennyj(Glb):
        def __init__(self, d):
            Glb.__init__(self, d)
            self.rest = self.rest[:-4]                      # сборка потеряет хвост геометрии
    rep, gl = S.sobrat(data, trio(data), len(data) * BAZA_MN, KONF, glb_cls=Isporchennyj, shkaly=SHKALY, speedy=SPEEDY)
    assert rep['status'] == 'ГЕОМЕТРИЯ_ИЗМЕНИЛАСЬ' and gl is None


def test_json_vne_kartinki_i_materialov_ne_dolzhen_menyatsya():
    data = vhod()

    class Lishnee(Glb):
        def __init__(self, d):
            Glb.__init__(self, d)
            self.js['asset'] = {'version': '2.0', 'generator': 'chuzhoj'}          # сборка «случайно» правит постороннее поле
    rep, gl = S.sobrat(data, trio(data), len(data) * BAZA_MN, KONF, glb_cls=Lishnee, shkaly=SHKALY, speedy=SPEEDY)
    assert rep['status'] == 'ГЕОМЕТРИЯ_ИЗМЕНИЛАСЬ' and gl is None


def test_sloj_ne_togo_formata_otkaz():
    data = vhod()
    h, w = np.array(Glb(data).image()).shape[:2]
    for rgb, alfa, raz in ((np.zeros((h - 1, w, 3), np.uint8), np.zeros((h, w), np.uint8), np.zeros((h, w), bool)),
                           (np.zeros((h, w, 3), np.float32), np.zeros((h, w), np.uint8), np.zeros((h, w), bool)),
                           (np.zeros((h, w, 3), np.uint8), np.zeros((h, w), np.uint8), np.zeros((h, w), np.uint8))):
        d = papka()
        np.savez(os.path.join(d, 'sloj.npz'), rgb=rgb, alfa=alfa, razresheno=raz)
        json.dump({'stage': 'cvet', 'product_id': 'n99', 'base_sha256': S.sha(data), 'tip': 'cvet'}, open(os.path.join(d, 'sloj.json'), 'w'))
        rep, gl = sobrat(data, [d])
        assert rep['status'] == 'ОШИБКА_СЛОЯ' and gl is None
    d = papka()
    assert sobrat(data, [d])[0]['status'] == 'ОШИБКА_СЛОЯ'                             # пустая папка


def test_net_bazy_otkaz():
    data = vhod()
    rep, gl = S.sobrat(data, trio(data), None, KONF)
    assert rep['status'] == 'НЕТ_БАЗЫ' and gl is None


def test_main_vyhod_tolko_v_p67_i_sborka_pishetsya():
    data = vhod()
    d = papka()
    glbp = os.path.join(d, 'vhod.glb')
    open(glbp, 'wb').write(data)
    assert S.main(['--glb', glbp, '--sloi'] + trio(data) + ['--baza', str(len(data) * BAZA_MN), '--out', d]) == 2       # /tmp — не p67/


def test_otchet_pishet_hesh_konfiga():
    data = vhod()
    rep, gl = sobrat(data, trio(data))
    assert rep['konfig_sha256'] == KONF['_sha256'] and rep['versiya'] == KONF['versiya']
    assert S.prochitat_konfig()['sosedi_p99_maks'] == 1.0                      # рабочий порог — как у проверки нанесения


# ───────── Z3484, возврат приёмки p21 (мутации A B C D E F G I выжили): защитные места, на каждое — свой тест ─────────

def _lab():
    import n60_lab_dovodka as lab
    return lab


def _sosedi_dvuh(izmenit):
    """Две одинаковые картинки 384² (итог и контроль); izmenit(итог) правит итог. Все точки — «соседи». -> результат S._sosedi."""
    rng = np.random.RandomState(5)
    kontrol = rng.randint(40, 200, (384, 384, 3)).astype(np.uint8)
    itog = kontrol.copy()
    izmenit(itog)
    return S._sosedi(itog, kontrol, np.ones((384, 384), bool), _lab())


def test_A_slabyj_sloj_vne_razresheniya_otkaz_pri_lyuboj_alfe():
    data = vhod()
    for alfa in (1, 2, 64, 127, 128, 129, 255):                      # граница «> 0», а не «> 128»: слабый слой тоже пишет на чужую деталь
        d = sloj(data, 'tkan', 'tkan', B, alfa=alfa, raz=(0, 96, 300, 384))
        rep, gl = sobrat(data, [d])
        assert rep['status'] == 'ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ' and gl is None, alfa
    ok = sloj(data, 'tkan', 'tkan', B, alfa=1)                        # внутри разрешения alfa=1 — не отказ (отказывает не любая слабая запись)
    assert sobrat(data, [ok])[0]['status'] != 'ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ'


def test_B_kayma_sloya_zahvatyvaet_sosedej_v_lyubuyu_storonu():
    konf = S.prochitat_konfig()
    blok = konf['kayma_blok']
    h = w = 384
    a = np.zeros((h, w), np.uint8)
    a[2 * blok:3 * blok, 2 * blok:3 * blok] = 255                     # один блок в середине сетки 6×6 блоков
    mask = S.maska_s_kajmoj([{'alfa': a}], (h, w), blok)
    zhdem = np.zeros((h, w), bool)
    zhdem[blok:4 * blok, blok:4 * blok] = True                        # сам блок + по одному блоку во все 8 сторон (слева, справа, сверху, снизу, углы)
    assert (mask == zhdem).all()
    assert mask[2 * blok + blok // 2, blok] and mask[2 * blok + blok // 2, 4 * blok - 1]          # левый и правый соседи (именно боковая кайма)
    assert mask[blok, 2 * blok + blok // 2] and mask[4 * blok - 1, 2 * blok + blok // 2]          # верхний и нижний
    assert mask[blok, blok] and mask[4 * blok - 1, 4 * blok - 1]                            # углы
    assert not mask[0, 0] and not mask[:, 4 * blok:].any() and not mask[:blok, :].any()     # дальше каймы — не захватывается


def test_C_sosedi_smotryat_vsyu_kartinku_a_ne_pervye_tochki():
    def konec(itog):
        itog[-10:, :, :] = 255 - itog[-10:, :, :]                    # 10 строк из 384 (2,6 % точек) — в самом конце массива точек
    s = _sosedi_dvuh(konec)
    assert s['tochek'] > 100000                                       # взяты все точки, а не первые 1000
    assert s['de00_p99'] > 5.0


def test_I_redkoe_silnoe_izmenenie_sosedej_lovitsya_p99_a_ne_mediana():
    def redkoe(itog):
        rng = np.random.RandomState(11)
        idx = rng.choice(384 * 384, int(384 * 384 * 0.02), replace=False)              # 2 % точек, остальные 98 % — без изменений
        plosk = itog.reshape(-1, 3)
        plosk[idx] = 255 - plosk[idx]
    s = _sosedi_dvuh(redkoe)
    assert s['de00_mediana'] == 0.0                                    # медиана редкого изменения не видит
    assert s['de00_p99'] > KONF['sosedi_p99_maks'] * 3                 # а p99 — видит и проваливает порог
    assert s['de00_p99'] > S.prochitat_konfig()['sosedi_p99_maks']


def test_D_iz_kandidatov_beretsya_s_menshej_mediannoj_poterej():
    data = vhod()
    baza = len(data) + 4000                                            # место есть, но quality упирается в предел по-разному у разных скоростей кодека
    rep, gl = S.sobrat(data, trio(data), baza, KONF, shkaly=SHKALY, speedy=(1, 4, 8))
    assert rep['status'] == 'СОБРАНО', rep.get('prichina')
    dobrye = [c for c in rep['kandidaty'] if c['status'] == 'ok' and c['kachestvo_ok'] and c['sosedi_ok']]
    meds = sorted({c['de00_mediana'] for c in dobrye})
    assert len(dobrye) >= 2 and len(meds) >= 2, 'проба ничего не проверяет: кандидаты не различаются по медиане %s' % meds
    assert rep['vybrano']['de00_mediana'] == meds[0]                   # не худший и не первый попавшийся


def _materialy_otkaz(data, patch, idx='1'):
    d = sloj(data, 'metall', 'metall', C, materialy={idx: patch}, razresheno_materialy=[int(idx)])
    return sobrat(data, [d])


def test_E_cvet_materiala_tolko_chetyre_chisla():
    data = vhod()
    assert _materialy_otkaz(data, {'baseColorFactor': [0.5, 0.5, 0.5]})[0]['status'] == 'ОШИБКА_СЛОЯ'             # 3 числа
    assert _materialy_otkaz(data, {'baseColorFactor': [0.5, 0.5, 0.5, 1.0, 1.0]})[0]['status'] == 'ОШИБКА_СЛОЯ'   # 5 чисел
    assert _materialy_otkaz(data, {'baseColorFactor': [0.5]})[0]['status'] == 'ОШИБКА_СЛОЯ'
    assert _materialy_otkaz(data, {'baseColorFactor': 0.5})[0]['status'] == 'ОШИБКА_СЛОЯ'                          # одно число вместо списка
    rep, gl = _materialy_otkaz(data, {'baseColorFactor': [0.5, 0.25, 0.75, 1.0]})                                   # ровно 4 — принимается
    assert rep['status'] == 'СОБРАНО', rep.get('prichina')
    assert Glb(gl).js['materials'][1]['pbrMetallicRoughness']['baseColorFactor'] == [0.5, 0.25, 0.75, 1.0]


def test_F_znacheniya_materiala_tolko_ot_0_do_1_vklyuchitelno():
    data = vhod()
    for plohoe in (1.01, 1.5, 2, -0.01, -1, True, '0.5'):
        assert _materialy_otkaz(data, {'metallicFactor': plohoe})[0]['status'] == 'ОШИБКА_СЛОЯ', plohoe
    assert _materialy_otkaz(data, {'baseColorFactor': [0, 0, 1.01, 1]})[0]['status'] == 'ОШИБКА_СЛОЯ'
    for kraj in (0, 1, 0.0, 1.0):                                       # границы входят
        assert _materialy_otkaz(data, {'roughnessFactor': kraj})[0]['status'] == 'СОБРАНО', kraj


def test_G_indeks_materiala_ravnyj_chislu_materialov_otkaz():
    data = vhod(materialy=3)                                            # индексы 0, 1, 2
    assert _materialy_otkaz(data, {'metallicFactor': 1.0}, idx='3')[0]['status'] == 'ОШИБКА_СЛОЯ'      # ровно «число материалов» — такого материала нет
    assert _materialy_otkaz(data, {'metallicFactor': 1.0}, idx='4')[0]['status'] == 'ОШИБКА_СЛОЯ'
    rep, gl = _materialy_otkaz(data, {'metallicFactor': 1.0}, idx='2')                                 # последний существующий — можно
    assert rep['status'] == 'СОБРАНО', rep.get('prichina')


# ───────── Z3484, возврат приёмки p21 (попутно): вход — «последняя допустимая версия» из манифеста Z3401 (колонка 14) ─────────

def _manifest(d, strok_n16, baza=12345):
    """Манифест в формате manifest-67-baza.tsv: нужны колонки n, baza_bajt и колонка 14; strok_n16 — её значение у товара 16 (None — товара в файле нет)."""
    p = os.path.join(d, 'manifest.tsv')
    sh = ['n', 'baza_bajt', S.KOLONKA_POSLEDNYAYA]
    rows = ['\t'.join(sh), '\t'.join(['15', '1', 'gotovo1230:1:' + '0' * 16 + ':/x/n15.glb'])]
    if strok_n16 is not None:
        rows.append('\t'.join(['16', str(baza), strok_n16]))
    open(p, 'w', encoding='utf-8').write('\n'.join(rows) + '\n')
    return p


def test_vhod_svoditsya_s_manifestom_posledner_dopustimoj_versii():
    data = vhod()
    d = papka()
    verno = 'gotovo1230:%d:%s:/x/n16.glb' % (len(data), S.sha(data)[:16])
    assert S.svesti_vhod_s_manifestom(data, _manifest(d, verno), 16) is None
    inoj = data[:-1] + bytes([data[-1] ^ 1])                                         # тот же размер, другой байт → другой sha
    assert 'не последняя допустимая версия' in S.svesti_vhod_s_manifestom(inoj, _manifest(d, verno), 16)
    dlinnee = data + b'\x00'                                                         # другой размер
    assert 'не последняя допустимая версия' in S.svesti_vhod_s_manifestom(dlinnee, _manifest(d, verno), 16)
    sha_chuzhoj = 'gotovo1230:%d:%s:/x/n16.glb' % (len(data), S.sha(inoj)[:16])      # размер тот, sha другой
    assert 'не последняя допустимая версия' in S.svesti_vhod_s_manifestom(data, _manifest(d, sha_chuzhoj), 16)
    razmer_chuzhoj = 'gotovo1230:%d:%s:/x/n16.glb' % (len(data) + 1, S.sha(data)[:16])   # sha тот, размер другой
    assert 'не последняя допустимая версия' in S.svesti_vhod_s_manifestom(data, _manifest(d, razmer_chuzhoj), 16)
    assert 'нет товара 16' in S.svesti_vhod_s_manifestom(data, _manifest(d, None), 16)
    for plohaya in ('', 'gotovo1230:12:abc:/x', 'gotovo1230:dvenadcat:%s:/x' % ('a' * 16), 'gotovo1230:%d:%s' % (len(data), S.sha(data)[:16])):
        assert 'нет последней допустимой версии' in S.svesti_vhod_s_manifestom(data, _manifest(d, plohaya), 16), plohaya
    i_dvoetochie = 'gotovo1230:%d:%s:/x/papka:s:dvoetochiem/n16.glb' % (len(data), S.sha(data)[:16])     # путь может содержать «:»
    assert S.svesti_vhod_s_manifestom(data, _manifest(d, i_dvoetochie), 16) is None


def test_main_s_manifestom_otkazyvaet_ne_tot_vhod_i_propuskaet_tot(monkeypatch=None):
    data = vhod()
    d = papka()
    staroe = S.HERE
    S.HERE = d                                                                        # выход — внутри «p67/» этого теста
    try:
        glbp = os.path.join(d, 'vhod.glb')
        open(glbp, 'wb').write(data)
        konf_p = os.path.join(d, 'konf.json')
        json.dump({k: v for k, v in KONF.items() if not k.startswith('_')}, open(konf_p, 'w', encoding='utf-8'), ensure_ascii=False)
        verno = 'gotovo1230:%d:%s:%s' % (len(data), S.sha(data)[:16], glbp)
        ne_to = 'gotovo1230:%d:%s:%s' % (len(data), '0' * 16, glbp)
        out1, out2 = os.path.join(d, 'out1'), os.path.join(d, 'out2')
        rc = S.main(['--glb', glbp, '--sloi'] + trio(data) + ['--manifest', _manifest(d, ne_to, len(data) * BAZA_MN), '--pid', 'n16', '--out', out1, '--imya', 'x', '--konfig', konf_p])
        rep = json.load(open(os.path.join(out1, 'x-sborka.json'), encoding='utf-8'))
        assert rc == 1 and rep['status'] == 'ВХОД_НЕ_ПОСЛЕДНИЙ' and not os.path.exists(os.path.join(out1, 'x.glb'))
        rc = S.main(['--glb', glbp, '--manifest', _manifest(d, verno, len(data) * BAZA_MN), '--pid', 'n16', '--out', out2, '--imya', 'x', '--konfig', konf_p])      # тот вход, слоёв нет
        rep = json.load(open(os.path.join(out2, 'x-sborka.json'), encoding='utf-8'))
        assert rc == 0 and rep['status'] == 'KEEP' and rep['vhod_sverono_s_manifestom'] is True
    finally:
        S.HERE = staroe


def test_v_kode_net_nomerov_tovarov():
    for f in ('sborshchik_glb_z3484.py', 'sborshchik_z3484.json'):
        t = open(os.path.join(HERE, f), encoding='utf-8').read()
        t = re.sub(r'"""[\s\S]*?"""', '', t)
        assert not re.search(r'\bn\d+\b', t), f


if __name__ == '__main__':
    k = 0
    for nm, f in sorted(globals().items()):
        if nm.startswith('test_') and callable(f):
            f()
            print('ok', nm)
            k += 1
    print('# тестов', k)
