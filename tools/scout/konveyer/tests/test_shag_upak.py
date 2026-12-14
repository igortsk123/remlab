"""Шаг «упаковка» (P0-7): SSIM, лестница текстур, предел 5 000 000 байт, пропавшая деталь, «не проверено» ≠ «прошла». Без Chromium, без gltfpack: настоящие `optimise`/`shrink`/`phone`
подменяются; чтение GLB и SSIM — настоящие, на крошечных GLB, собранных здесь же."""
import importlib.util
import io
import json
import math
import os
import sys

import numpy as np
import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
KONV = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, os.path.abspath(os.path.join(KONV, '..', '..', 'assets')))
import runtime_mesh as RM  # noqa: E402

_spec = importlib.util.spec_from_file_location('konveyer_shag_upak', os.path.join(KONV, 'shag_upak.py'))
U = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(U)


def _noise(seed=1, n=256):
    """Ткань: яркость — зерно 4 px вокруг среднего, оттенок слабый (насыщенность как у обивки, не как у случайных ярких цветов)."""
    rng = np.random.default_rng(seed)
    g = rng.integers(70, 190, (n // 4, n // 4)).astype(np.float64)
    g = np.kron(g, np.ones((4, 4)))
    tint = np.array([1.0, 0.93, 0.85])
    return Image.fromarray(np.clip(g[..., None] * tint, 0, 255).astype(np.uint8))


def _gladkaya(n=512):
    x = np.linspace(0, 1, n)
    g = (60 + 140 * np.outer(x, x)).astype(np.uint8)
    return Image.fromarray(np.stack([g, g * 9 // 10, g * 8 // 10], axis=-1).astype(np.uint8))


def _png(im):
    b = io.BytesIO()
    im.save(b, 'PNG')
    return b.getvalue()


def _jpg(im, q):
    b = io.BytesIO()
    im.convert('RGB').save(b, 'JPEG', quality=q)
    return b.getvalue()


def _glb(path, images, mime='image/png'):
    """Крошечный GLB: по материалу на картинку, каждый с baseColorTexture."""
    blob, views, imgs, texs, mats = b'', [], [], [], []
    for i, raw in enumerate(images):
        pad = (4 - len(blob) % 4) % 4
        blob += b'\0' * pad
        views.append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw)})
        blob += raw
        imgs.append({'bufferView': i, 'mimeType': mime})
        texs.append({'source': i})
        mats.append({'pbrMetallicRoughness': {'baseColorTexture': {'index': i}}})
    js = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(blob)}], 'bufferViews': views, 'images': imgs, 'textures': texs, 'materials': mats}
    open(path, 'wb').write(RM.write_glb(js, blob))


# ---------- SSIM ----------

def test_ssim_odinakovye_ravny_edinice():
    a = np.asarray(_noise().convert('L'), dtype=np.float64)
    assert U.ssim_gray(a, a) == pytest.approx(1.0, abs=1e-9)


def test_ssim_shum_protiv_gladkogo_nizkiy():
    a = np.asarray(_noise().convert('L'), dtype=np.float64)
    assert U.ssim_gray(a, np.full_like(a, a.mean())) < 0.3


def test_ssim_jpeg82_prohodit_a_jpeg3_net():
    im = _noise(2, 512)
    good = Image.open(io.BytesIO(_jpg(im, 82)))
    bad = Image.open(io.BytesIO(_jpg(im.resize((24, 24)).resize((512, 512)), 3)))
    assert U.ssim_images(im, good) >= U.SSIM_MIN
    assert U.ssim_images(im, bad) < U.SSIM_MIN


def test_ssim_ne_zavisit_ot_razmera_kartinok():
    im = _gladkaya(512)
    small = im.resize((256, 256), Image.LANCZOS)
    assert U.ssim_images(im, small) > 0.98                       # то же изображение в половину стороны — сравнение идёт на общей стороне


# ---------- чтение GLB и SSIM файла ----------

def test_ssim_glb_proshla(tmp_path):
    im = _noise(4, 256)
    _glb(str(tmp_path / 'a.glb'), [_png(im)])
    _glb(str(tmp_path / 'b.glb'), [_jpg(im, 90)], 'image/jpeg')
    r = U.ssim_glb(str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb'))
    assert r['status'] == U.PROSHLA and r['ssim_min'] >= 0.95 and r['tekstur'] == 1


def test_ssim_glb_ne_proshla_kogda_tkan_isporchena(tmp_path):
    im = _noise(5, 256)
    _glb(str(tmp_path / 'a.glb'), [_png(im)])
    _glb(str(tmp_path / 'b.glb'), [_jpg(im.resize((16, 16)).resize((256, 256)), 3)], 'image/jpeg')
    r = U.ssim_glb(str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb'))
    assert r['status'] == U.NE_PROSHLA and r['prichina'] == U.P_SSIM and r['ssim_min'] < 0.95


def test_ssim_glb_hudshaya_iz_neskolkih_tekstur(tmp_path):
    a, b = _noise(6, 256), _noise(7, 256)
    _glb(str(tmp_path / 'a.glb'), [_png(a), _png(b)])
    _glb(str(tmp_path / 'b.glb'), [_jpg(a, 92), _jpg(b.resize((16, 16)).resize((256, 256)), 3)], 'image/jpeg')
    r = U.ssim_glb(str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb'))
    assert r['status'] == U.NE_PROSHLA and r['tekstur'] == 2 and r['po_tekstoram'][0] > 0.95 > r['po_tekstoram'][1] and r['ssim_min'] == r['po_tekstoram'][1]


def test_ssim_glb_bez_tekstur_ne_primenyaetsya(tmp_path):
    js = {'asset': {'version': '2.0'}, 'materials': [{'pbrMetallicRoughness': {'baseColorFactor': [1, 0, 0, 1]}}]}
    for n in ('a', 'b'):
        open(tmp_path / f'{n}.glb', 'wb').write(RM.write_glb(js, b''))
    assert U.ssim_glb(str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb'))['status'] == U.NE_PRIMENYAETSYA


def test_ssim_glb_ktx2_ne_provereno_a_ne_proshla(tmp_path):
    im = _noise(8, 128)
    _glb(str(tmp_path / 'a.glb'), [_png(im)])
    _glb(str(tmp_path / 'b.glb'), [b'KTX2'], 'image/ktx2')
    r = U.ssim_glb(str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb'))
    assert r['status'] == U.NE_PROVERENO and r['status'] != U.PROSHLA and 'декодера нет' in r['prichina']


def test_ssim_glb_raznoe_chislo_tekstur_ne_provereno(tmp_path):
    im = _noise(9, 128)
    _glb(str(tmp_path / 'a.glb'), [_png(im), _png(im)])
    _glb(str(tmp_path / 'b.glb'), [_jpg(im, 90)], 'image/jpeg')
    assert U.ssim_glb(str(tmp_path / 'a.glb'), str(tmp_path / 'b.glb'))['status'] == U.NE_PROVERENO


# ---------- шаг целиком, подставные упаковщик и сторож ----------

class Fakes:
    def __init__(self, size=3_000_000, ok=True, lost=None, ssims=None, phone_used='phone'):
        self.size, self.ok, self.lost, self.ssims, self.phone_used = size, ok, lost, list(ssims or [{'status': U.PROSHLA, 'prichina': '', 'ssim_min': 0.98, 'tekstur': 1, 'po_tekstoram': [0.98]}]), phone_used
        self.opt_calls, self.shrink_calls = [], []

    def optimise(self, data, side, q):
        self.opt_calls.append((side, q))
        return data, {}

    def shrink(self, src, dst, limit):
        self.shrink_calls.append(limit)
        if not self.ok:
            return {'ok': False, 'ratio': None, 'error': None, 'bytes': None, 'tried': [{}] * 3, 'lost': self.lost}
        open(dst, 'wb').write(b'x' * self.size)
        return {'ok': True, 'ratio': 1.0, 'error': None, 'bytes': self.size, 'tried': [{}], 'lost': None}

    def ssim(self, before, after):
        return self.ssims.pop(0) if len(self.ssims) > 1 else self.ssims[0]

    def phone(self, main):
        if self.phone_used == 'phone':
            p = main[:-4] + '-tel.glb'
            open(p, 'wb').write(b'y' * 1000)
            return {'used': 'phone', 'path': p, 'phone_tris': 140000}
        return {'used': 'main', 'path': main, 'reason': 'основная уже ≤ 150000 граней'}


def _go(tmp_path, f, **kw):
    src = tmp_path / 'in.glb'
    src.write_bytes(b'z' * 100)
    dst = tmp_path / 'out' / 'model.glb'
    os.makedirs(dst.parent)
    return U.upakovat(str(src), str(dst), optimise=f.optimise, shrink=f.shrink, ssim=f.ssim, phone=f.phone, **kw), dst


def test_shag_proshla_predel_5_000_000_i_telefon(tmp_path):
    f = Fakes(size=4_999_999)
    r, dst = _go(tmp_path, f)
    assert r['status'] == U.PROSHLA and r['chisla']['bytes'] == 4_999_999 <= U.LIMIT_BYTES == 5_000_000
    assert f.shrink_calls == [5_000_000]                        # сторожу детали отдан именно предел плана, не 5 МиБ
    assert r['vyhod']['glb'][0] == str(dst) and len(r['vyhod']['glb'][1]) == 64
    assert 'glb_tel' in r['vyhod'] and r['chisla']['bytes_tel'] == 1000 and r['chisla']['ssim_min'] == 0.98
    assert 'кадр не снимался' in r['chisla']['ssim_tel']        # подменённый телефон без кадров: записано, не замолчано


def test_shag_deltal_poteryana_ne_proshla_bez_vyhoda(tmp_path):
    f = Fakes(ok=False, lost=[{'где': 'ручка на фасаде', 'размер_см': [1.5, 6.0]}])
    r, dst = _go(tmp_path, f)
    assert r['status'] == U.NE_PROSHLA and r['prichina'] == U.P_DETAL and r['detali'] == ['ручка на фасаде [1.5, 6.0]']
    assert 'glb' not in r['vyhod'] and 'glb_tel' not in r['vyhod'] and not dst.exists()


def test_shag_ne_vlezlo_prichina_razmer(tmp_path):
    r, _ = _go(tmp_path, Fakes(ok=False, lost=None))
    assert r['status'] == U.NE_PROSHLA and r['prichina'] == U.P_RAZMER


def test_shag_storozh_vral_o_razmere_vse_ravno_ne_proshla(tmp_path):
    r, _ = _go(tmp_path, Fakes(size=5_000_001))
    assert r['status'] == U.NE_PROSHLA and r['prichina'] == U.P_RAZMER and 'glb_tel' not in r['vyhod']


LOW = {'status': U.NE_PROSHLA, 'prichina': U.P_SSIM, 'ssim_min': 0.90, 'tekstur': 1, 'po_tekstoram': [0.90]}
GOOD = {'status': U.PROSHLA, 'prichina': '', 'ssim_min': 0.97, 'tekstur': 1, 'po_tekstoram': [0.97]}
RUCHKA = [{'где': 'ручка на фасаде', 'размер_см': [1.5, 6.0]}]


class Lestnitsa(Fakes):
    """shrink отвечает по списку: True — копия влезла и деталь цела, False — деталь пропала (или не влезло, если lost=None)."""

    def __init__(self, otvety, lost=RUCHKA, **kw):
        super().__init__(**kw)
        self.otvety, self.lost_ = list(otvety), lost

    def shrink(self, src, dst, limit):
        self.shrink_calls.append(limit)
        if self.otvety.pop(0):
            open(dst, 'wb').write(b'x' * self.size)
            return {'ok': True, 'ratio': 0.7, 'error': None, 'bytes': self.size, 'tried': [{}], 'lost': None}
        return {'ok': False, 'ratio': None, 'error': None, 'bytes': None, 'tried': [{}] * 3, 'lost': self.lost_}


def test_stupeni_po_umolchaniyu_tri_tekstura_ubyvaet_2048_1024():
    assert len(U.STUPENI) == U.MAX_STUPENEY == 3
    assert [s for s, _ in U.STUPENI] == [2048, 1536, 1024] and U.STUPENI[0][0] == 2048 and U.STUPENI[-1][0] == 1024


def test_otkaz_pervoj_stupeni_vtoraya_stupen_tekstura_men_she_proshla(tmp_path):
    f = Lestnitsa([False, True], ssims=[GOOD])
    r, _ = _go(tmp_path, f)
    assert r['status'] == U.PROSHLA and f.opt_calls == [U.STUPENI[0], U.STUPENI[1]]            # деталь пропала → текстура 2048 → 1536
    assert r['chisla']['stupen'] == 2 and r['chisla']['storona_tekstur'] == 1536 and r['detali'] == []
    assert [x['stupen'] for x in r['popytki']] == [1, 2] and r['popytki'][0]['prichina'] == U.P_DETAL and r['popytki'][1]['ok']


def test_otkaz_dvuh_stupenej_tretya_1024_proshla(tmp_path):
    f = Lestnitsa([False, False, True], ssims=[GOOD])
    r, _ = _go(tmp_path, f)
    assert r['status'] == U.PROSHLA and [c[0] for c in f.opt_calls] == [2048, 1536, 1024] and r['chisla']['storona_tekstur'] == 1024
    assert 'glb' in r['vyhod'] and 'glb_tel' in r['vyhod']


def test_otkaz_vseh_tryoh_stupenej_ne_proshla_prichina_detal_ne_chetvyortogo_shaga(tmp_path):
    f = Lestnitsa([False, False, False, True, True], ssims=[GOOD])
    r, dst = _go(tmp_path, f)
    assert r['status'] == U.NE_PROSHLA and r['prichina'] == U.P_DETAL and len(f.opt_calls) == 3 == len(f.shrink_calls)     # больше трёх ступеней не бывает
    assert r['detali'] == ['ручка на фасаде [1.5, 6.0]'] and 'glb' not in r['vyhod'] and 'glb_tel' not in r['vyhod'] and not dst.exists()


def test_stupeni_parametrom_i_potolok_tri(tmp_path):
    f = Lestnitsa([False, True], ssims=[GOOD])
    r, _ = _go(tmp_path, f, stupeni=((2048, 82), (1024, 70)))
    assert [c for c in f.opt_calls] == [(2048, 82), (1024, 70)] and r['status'] == U.PROSHLA
    f = Lestnitsa([False] * 6, ssims=[GOOD])
    (tmp_path / 'b').mkdir()
    _go(tmp_path / 'b', f, stupeni=((4096, 90), (2048, 82), (1536, 80), (1024, 78), (512, 70)))
    assert len(f.opt_calls) == 3                                                                # лишние ступени параметра режутся до трёх


def test_otkaz_po_razmeru_tozhe_idet_vniz_po_lestnice(tmp_path):
    f = Lestnitsa([False, True], lost=None, ssims=[GOOD])
    r, _ = _go(tmp_path, f)
    assert r['status'] == U.PROSHLA and r['popytki'][0]['prichina'] == U.P_RAZMER


def test_ssim_nizkiy_perepro_buet_to_zhe_storonu_s_kachestvom_vyshe_i_prohodit(tmp_path):
    f = Lestnitsa([True, True], ssims=[LOW, GOOD])
    r, _ = _go(tmp_path, f)
    assert r['status'] == U.PROSHLA and f.opt_calls == [(2048, 82), (2048, 92)] and r['chisla']['kachestvo_jpeg'] == 92
    assert [x['stupen'] for x in r['popytki']] == [1, 1]                # это не новая ступень, а перепробовка той же


def test_ssim_nizkiy_dazhe_s_kachestvom_vyshe_ne_proshla_i_ne_spuskaetsya_po_tekstury(tmp_path):
    f = Lestnitsa([True, True], ssims=[LOW])
    r, _ = _go(tmp_path, f)
    assert r['status'] == U.NE_PROSHLA and r['prichina'] == U.P_SSIM and f.opt_calls == [(2048, 82), (2048, 92)] and 'glb_tel' not in r['vyhod']


def test_ssim_perepro_buet_ne_vlezla_ostayotsya_pervaya_kopiya_i_ssim_nizkiy(tmp_path):
    f = Lestnitsa([True, False], ssims=[LOW])
    r, dst = _go(tmp_path, f)
    assert r['status'] == U.NE_PROSHLA and r['prichina'] == U.P_SSIM and r['chisla']['ssim_min'] == 0.90


def test_shag_ne_provereno_ne_stanovitsya_proshla(tmp_path):
    f = Fakes(ssims=[{'status': U.NE_PROVERENO, 'prichina': 'сжатая копия: формат image/ktx2', 'ssim_min': None, 'tekstur': 1, 'po_tekstoram': []}])
    r, _ = _go(tmp_path, f)
    assert r['status'] == U.NE_PROVERENO and r['status'] != U.PROSHLA and 'glb' in r['vyhod']
    assert len(f.opt_calls) == 1                                # «не проверено» лестницу текстур не гонит


def test_shag_bez_tekstur_ne_primenyaetsya_ssim_no_fayl_est(tmp_path):
    f = Fakes(ssims=[{'status': U.NE_PRIMENYAETSYA, 'prichina': 'в модели нет цветовых текстур', 'ssim_min': None, 'tekstur': 0, 'po_tekstoram': []}])
    r, _ = _go(tmp_path, f)
    assert r['status'] == U.NE_PRIMENYAETSYA and 'glb' in r['vyhod']


def test_shag_telefon_ne_nuzhen_prichina_zapisana(tmp_path):
    r, _ = _go(tmp_path, Fakes(phone_used='main'))
    assert r['status'] == U.PROSHLA and 'glb_tel' not in r['vyhod'] and 'основная уже' in r['chisla']['telefon_prichina']


def test_shag_net_vhoda(tmp_path):
    r = U.upakovat(str(tmp_path / 'net.glb'), str(tmp_path / 'o.glb'))
    assert r['status'] == U.NE_PROVERENO and r['prichina'] == U.P_VHOD


def test_shag_pustoy_otvet_ssim_ne_menyaet_vhod(tmp_path):
    f = Fakes()
    src = tmp_path / 'in.glb'
    src.write_bytes(b'z' * 100)
    dst = tmp_path / 'o.glb'
    U.upakovat(str(src), str(dst), optimise=f.optimise, shrink=f.shrink, ssim=f.ssim, phone=f.phone)
    assert src.read_bytes() == b'z' * 100                      # исходный несжатый файл шагом не трогается


def test_nastoyashchiy_phone_i_shrink_podklyucheny_po_umolchaniyu():
    import detail_guard as DG
    import phone_copy as PC
    assert callable(DG.shrink_keep_details) and callable(PC.make) and callable(RM.optimise)
    assert json.dumps(U.STUPENI)                                # лестница — кортежи (сторона, качество)


def _snyat(tsveta):
    """Вместо Chromium: кадры «основной» и «телефонной» — квадрат-предмет на прозрачном фоне заданной картинкой."""
    def f(spec_path, timeout):
        spec = json.load(open(spec_path, encoding='utf-8'))
        for v, kartinka in zip(spec['views'], tsveta):
            kadr = Image.new('RGBA', (480, 520), (0, 0, 0, 0))
            kadr.paste(kartinka.convert('RGBA'), (100, 100))
            kadr.save(os.path.join(spec['out'], v['tag'] + '.png'))
        return {'rc': 0, 'tail': ''}
    return f


def test_kadr_telefona_ssim_po_siluetu():
    tkan = _gladkaya(256)
    r = U.kadr_tel('a.glb', 'b.glb', snyat=_snyat([tkan, tkan]))
    assert r == {'status': U.PROSHLA, 'ssim': 1.0, 'ssim_vnutri': 1.0, 'prichina': ''}
    r = U.kadr_tel('a.glb', 'b.glb', snyat=_snyat([tkan, _noise(3, 256)]))
    assert r['status'] == U.NE_PROSHLA and r['ssim'] < 0.5 and r['prichina'] == U.P_SSIM_TEL
    r = U.kadr_tel('a.glb', 'b.glb', snyat=lambda s, t: {'rc': 124, 'tail': 'таймаут'})
    assert r['status'] == U.NE_PROVERENO and r['ssim'] is None and 'rc=124' in r['prichina']


@pytest.mark.parametrize('val,pometka', [(0.99, None), (0.42, 'ssim_tel_nizkiy')])
def test_nizkiy_kadr_telefona_pometka_ne_stop(tmp_path, val, pometka):
    status = U.NE_PROSHLA if pometka else U.PROSHLA
    r, _ = _go(tmp_path, Fakes(), kadr=lambda a, b: {'status': status, 'ssim': val, 'prichina': ''})
    assert r['status'] == U.PROSHLA and 'glb_tel' in r['vyhod']
    assert r['chisla']['ssim_tel'] == val and r['chisla'].get('tel_pometka') == pometka


def test_porcha_tekstury_vnutri_silueta_ne_razbavlyaetsya_fonom():
    """Две узкие стойки по краям (между ними пусто): по рамке число высокое из-за фона, внутри силуэта порча видна."""
    def stojki(kartinka):
        im = Image.new('RGBA', (400, 300), (0, 0, 0, 0))
        for x in (0, 372):
            im.paste(kartinka.crop((0, 0, 28, 300)).convert('RGBA'), (x, 0))
        return im
    tkan = _gladkaya(512)
    a = np.asarray(tkan.convert('RGB')).astype(np.int16)
    porcha = Image.fromarray(np.clip(a + np.random.default_rng(5).integers(-25, 26, a.shape[:2])[..., None], 0, 255).astype(np.uint8))
    celaya, isporchena = stojki(tkan), stojki(porcha)
    po_ramke, vnutri = U.ssim_kadrov(celaya, isporchena), U.ssim_vnutri(celaya, isporchena)
    assert U.ssim_vnutri(celaya, celaya) == 1.0 and vnutri < po_ramke - 0.3, (po_ramke, vnutri)
    assert U.ssim_vnutri(Image.new('RGBA', (50, 50)), Image.new('RGBA', (50, 50))) is None


def test_syraya_forma_hunyuan_na_liste_v_razmer_iz_mcp(tmp_path, monkeypatch):
    """011458: форму забраковали до постановки — сырая сетка (~2 м) шла как есть в `glb`, из него — лист и страница."""
    import shutil
    trimesh = pytest.importorskip('trimesh')
    from tools.scout.konveyer import kontrakt as K, shag_upak as UP, sverka_razmera as SR

    def kak_est(vhod, dst, **kw):
        shutil.copyfile(vhod, dst)
        return {'status': 'proshla', 'prichina': '', 'vyhod': {'glb': dst}, 'chisla': {}, 'detali': [], 'popytki': []}

    monkeypatch.setattr(UP, 'upakovat', kak_est)
    monkeypatch.setattr(UP, '_rovno', lambda *a: None)
    papka = tmp_path / 'tovar'
    papka.mkdir()
    (papka / 'pasport.json').write_text(json.dumps({'vhod': {'razmery': {'sh': 32, 'g': 32, 'v': 41}}}), encoding='utf-8')
    syr = str(papka / 'glb_syroy.glb')
    trimesh.creation.box((1.992, 1.719, 1.483)).export(syr)
    t = K.Tovar('112923:1', str(papka), {'glb_syroy': syr, 'glb_cvet': syr})
    assert UP.dop_vhod(t, None) == {'syraya_po_razmeru_mcp': [32.0, 41.0, 32.0]}
    assert UP.mnozhitel_mcp(syr, [50.0, None, 40.0]) == pytest.approx(50 / 199.2, rel=1e-3)   # у MCP нет высоты (текстиль) — по большей горизонтали
    glb = UP.run(t, None).vyhod['glb']
    glb = glb[0] if isinstance(glb, (list, tuple)) else glb
    g = SR.gabarit(glb)                                                     # см; этот файл берут лист и страница
    assert g[1] == pytest.approx(41, abs=0.1) and g[0] == pytest.approx(41 * 1.992 / 1.719, abs=0.2), g
    assert SR.gabarit(syr)[1] == pytest.approx(171.9, abs=0.1)              # сырой файл не тронут
    trimesh.creation.box((0.32, 0.41, 0.32)).export(syr)                    # контроль: уже в размере — как есть, хеш входа прежний
    assert UP._v_razmer_kartochki(t, syr, str(tmp_path)) == (syr, '') and UP.dop_vhod(t, None) is None


def test_syraya_forma_na_stranice_v_razmer_iz_mcp(tmp_path):
    """Там, где upak не запускался (брак формы в к1/к2), страница берёт сырую сетку сама."""
    trimesh = pytest.importorskip('trimesh')
    from tools.scout.konveyer import stranica_konvejerov as ST, sverka_razmera as SR

    syr = str(tmp_path / 'glb_syroy.glb')
    trimesh.creation.box((1.992, 1.719, 1.483)).export(syr)
    out = str(tmp_path / 'out')
    os.makedirs(out)
    v = {'src': syr, 'sha': 'a' * 12, 'postavlena': False, 'gruppa': 'glaz', 'vid': 'brak', 'fajl': 'modeli/staraya.glb'}
    ST.gotovit('112923:1', v, out, [], True, ST.mery({'razmery': (32, 41, 32)}))
    kopiya = os.path.join(out, v['pokaz'])
    g = SR.gabarit(kopiya)
    assert g[1] == pytest.approx(41, abs=0.1) and v['fajl'] != 'modeli/staraya.glb', g
    j = ST.NP._chitat(kopiya)[0]
    assert ST.NP.granicy(j)[0][1] == pytest.approx(0, abs=1e-3)              # и стоит на полу, а не считана по двухметровой
    assert SR.gabarit(syr)[1] == pytest.approx(171.9, abs=0.1) and ST.syraya(v)  # сырой файл и пометка «без размера» — как были


def _naklonnyj_yashchik(put: str) -> None:
    """Коробка с пропорциями 32×41×32 втрое крупнее, заваленная на 15°: по осям файла она на 17 % выше самой себя."""
    import trimesh
    m = trimesh.creation.box((0.96, 1.23, 0.96))
    m.apply_transform(trimesh.transformations.rotation_matrix(math.radians(15), (1, 0, 0)))
    m.export(put)


@pytest.mark.parametrize('cherez', ['upak', 'stranica'])
def test_naklonennaya_syraya_forma_v_vysotu_mcp(tmp_path, monkeypatch, cherez):
    """otvet-55 §1: множитель считаем по поставленной на пол копии — высота равна MCP, а не занижена на наклон."""
    import shutil
    pytest.importorskip('trimesh')
    from tools.scout.konveyer import kontrakt as K, shag_upak as UP, stranica_konvejerov as ST

    syr = str(tmp_path / 'glb_syroy.glb')
    _naklonnyj_yashchik(syr)
    if cherez == 'upak':
        def kak_est(vhod, dst, **kw):
            shutil.copyfile(vhod, dst)
            return {'status': 'proshla', 'prichina': '', 'vyhod': {'glb': dst}, 'chisla': {}, 'detali': [], 'popytki': []}
        monkeypatch.setattr(UP, 'upakovat', kak_est)
        monkeypatch.setattr(UP, '_rovno', lambda *a: None)
        (tmp_path / 'pasport.json').write_text(json.dumps({'vhod': {'razmery': {'sh': 32, 'g': 32, 'v': 41}}}), encoding='utf-8')
        rez = UP.run(K.Tovar('112923:1', str(tmp_path), {'glb_syroy': syr, 'glb_cvet': syr}), None)
        glb = rez.vyhod['glb']
        kopiya = glb[0] if isinstance(glb, (list, tuple)) else glb
        podpis = ST.podpis_razmera({'iz_pasporta': True, 'src': kopiya, 'gotovaya': kopiya}, {'shagi': [{'imya': 'upak', 'chisla': rez.chisla}]})
        assert rez.chisla['razmer_mcp'][1] == 'высоте'
    else:
        out = str(tmp_path / 'out')
        os.makedirs(out)
        v = {'src': syr, 'sha': 'a' * 12, 'postavlena': False, 'gruppa': 'glaz', 'vid': 'brak'}
        ST.gotovit('112923:1', v, out, [], True, ST.mery({'razmery': (32, 41, 32)}))
        kopiya = os.path.join(out, v['pokaz'])
        podpis = ST.podpis_razmera(v)
    vv = ST.NP.vershiny(kopiya) * 100
    assert vv.max(0)[1] - vv.min(0)[1] == pytest.approx(41, abs=1) and vv.min(0)[1] == pytest.approx(0, abs=0.1)
    assert 'размер подогнан по высоте MCP ×0.333 — сырая форма' in podpis


def test_predel_vesa_odin_dlya_upakovki_i_stranicy():
    from tools.scout.konveyer import shag_upak, stranica
    assert shag_upak.LIMIT_BYTES == stranica.LIM == 5_000_000
