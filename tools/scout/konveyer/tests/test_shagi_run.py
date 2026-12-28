"""`run(tovar, kontekst)` шагов упаковки и листа против НАСТОЯЩЕГО договора `kontrakt.py` (P0-7): имена файлов, статусы, «не проверено без файлов», проход через `run.vypolnit_tovar`."""
import importlib
import json
import os
import struct
import sys

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, 'tools', 'assets'))

K = importlib.import_module('tools.scout.konveyer.kontrakt')
U = importlib.import_module('tools.scout.konveyer.shag_upak')
L = importlib.import_module('tools.scout.konveyer.list')

NOMER = '112923:736557'


def _tovar(tmp_path, **fayly):
    papka = tmp_path / '112923_736557'
    papka.mkdir()
    pu = {}
    for imya, soderzhimoe in fayly.items():
        f = papka / K.IMYA_FAYLA[imya]
        f.write_bytes(soderzhimoe)
        pu[imya] = str(f)
    return K.Tovar(NOMER, str(papka), pu, razresheno=None)


@pytest.fixture(autouse=True)
def _bez_zamera_krivo(monkeypatch):
    """Подставные GLB без геометрии замер «криво» не читает. Замер и его сбой в упаковке проверяет test_krivo.py."""
    from tools.scout.konveyer import krivo as KR
    monkeypatch.setattr(KR, 'dovorot_fajla', lambda *a, **k: (None, ''))
    monkeypatch.setattr(KR, 'izmerit', lambda *a, **k: {})


def _glb(chto: str) -> bytes:
    """Наименьший настоящий GLB: шаг пишет в отданные файлы метку происхождения, не GLB он не принимает."""
    js = json.dumps({'asset': {'version': '2.0', 'generator': chto}}).encode()
    js += b' ' * ((4 - len(js) % 4) % 4)
    return struct.pack('<4sIIII', b'glTF', 2, 20 + len(js), len(js), 0x4E4F534A) + js


def _fake_upakovat(status, vyhod_names=('glb', 'glb_tel'), prichina='', detali=()):
    def f(src, dst, **kw):
        vyhod = {}
        if 'glb' in vyhod_names:
            open(dst, 'wb').write(_glb('g'))
            vyhod['glb'] = [dst, K.sha_fayla(dst)]
        if 'glb_tel' in vyhod_names:
            tel = dst[:-4] + '-tel.glb'
            open(tel, 'wb').write(_glb('t'))
            vyhod['glb_tel'] = [tel, K.sha_fayla(tel)]
        return {'status': status, 'prichina': prichina, 'chisla': {'bytes': 10, 'vremya_s': 1.5}, 'vyhod': vyhod,
                'popytki': [{'stupen': 1, 'storona': 2048, 'kachestvo': 82, 'ok': True, 'dolya_granej': 1.0, 'ssim': 0.98}], 'detali': list(detali)}
    return f


def test_upak_proshla_imena_iz_dogovora(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb_cvet=b'c')
    monkeypatch.setattr(U, 'upakovat', _fake_upakovat(U.PROSHLA))
    r = U.run(t, K.Kontekst(str(tmp_path)))
    assert r.status == 'proshla' and set(r.vyhod) == {'glb', 'glb_tel'}
    assert os.path.basename(r.vyhod['glb']) == K.IMYA_FAYLA['glb'] and os.path.basename(r.vyhod['glb_tel']) == K.IMYA_FAYLA['glb_tel']   # glb.glb, glb-tel.glb
    assert r.popytki and 'ssim 0.98' in r.popytki[0] and r.dollary == 0.0
    metki = [importlib.import_module('tools.scout.konveyer.proishozhdenie').prochitat(r.vyhod[i]) for i in ('glb', 'glb_tel')]
    assert metki[0] == metki[1] and metki[0]['tovar'] == NOMER and r.chisla['bytes'] == os.path.getsize(r.vyhod['glb'])


def _mini_glb_bajty() -> bytes:
    """Настоящий минимальный GLB (отрезок 1 м): проходит обязательный QA материалов."""
    import json
    import struct
    js = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}], 'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
          'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 2, 'type': 'VEC3', 'min': [0.0, 0.0, 0.0], 'max': [1.0, 0.0, 0.0]}],
          'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 24}], 'buffers': [{'byteLength': 24}]}
    j = json.dumps(js).encode()
    j += b' ' * (-len(j) % 4)
    b = struct.pack('<6f', 0, 0, 0, 1, 0, 0)
    return struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(j) + 8 + len(b)) + struct.pack('<II', len(j), 0x4E4F534A) + j + struct.pack('<II', len(b), 0x004E4942) + b


def test_upak_metka_ne_legla_idet_s_pometkoj(tmp_path, monkeypatch):
    """Метка не записалась (не метка ворота) — файл всё равно идёт с пометкой «без метки». Файл настоящий GLB: обязательный QA материалов его пропускает."""
    PR = importlib.import_module('tools.scout.konveyer.proishozhdenie')
    glb = _mini_glb_bajty()

    def pishet(src, dst, **kw):
        open(dst, 'wb').write(glb)
        return {'status': U.PROSHLA, 'prichina': '', 'chisla': {'bytes': 0}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)]}, 'popytki': [], 'detali': []}

    def ne_legla(put, metka):
        raise ValueError('метка не легла')
    monkeypatch.setattr(U, 'upakovat', pishet)
    monkeypatch.setattr(PR, 'postavit', ne_legla)
    r = U.run(_tovar(tmp_path, glb_cvet=b'c'), K.Kontekst(str(tmp_path)))
    assert r.status == 'proshla' and 'без метки' in r.prichina and r.chisla['метка'] == r.prichina, r
    assert open(r.vyhod['glb'], 'rb').read() == glb and r.chisla['bytes'] == len(glb) and r.chisla['qa_materialov']['status'] == 'pass', r


def test_upak_plohaya_telefonnaya_kopiya_ne_otdaetsya(tmp_path, monkeypatch):
    """Обязательный QA смотрит КАЖДЫЙ отдаваемый файл: основной хороший, телефонный не GLB → ne_proshla, файлов нет (a4: мутант «только glb» должен краснеть)."""
    glb = _mini_glb_bajty()
    t = _tovar(tmp_path, glb_cvet=b'c')

    def pishet(src, dst, **kw):
        tel = t.novyj_put('glb_tel')
        os.makedirs(os.path.dirname(tel), exist_ok=True)
        open(dst, 'wb').write(glb)
        open(tel, 'wb').write(b'g' * 10)
        return {'status': U.PROSHLA, 'prichina': '', 'chisla': {'bytes': 0}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)], 'glb_tel': [tel, K.sha_fayla(tel)]}, 'popytki': [], 'detali': []}
    monkeypatch.setattr(U, 'upakovat', pishet)
    r = U.run(t, K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_proshla' and r.vyhod == {} and 'glb_tel' in r.prichina and 'glb_chitaetsya' in r.prichina, r
    assert r.chisla['qa_materialov']['status'] == 'fail' and r.chisla['qa_materialov']['fajly']['glb']['status'] == 'pass', ('основной файл хороший, плох только телефонный', r.chisla)


def _kodom_vklyuchen(monkeypatch):
    KD = importlib.import_module('tools.scout.konveyer.kodom')
    monkeypatch.setattr(KD, 'est', lambda tovar: True)
    monkeypatch.setattr(KD, 'zapis', lambda tovar: {'role': 'test'})
    return KD


def test_upak_kodom_plohoj_glb_ne_otdaetsya(tmp_path, monkeypatch):
    """Модель «из кода» (сжимать нечего) тоже проходит обязательный QA: файл не GLB → ne_proshla без файлов."""
    _kodom_vklyuchen(monkeypatch)
    r = U.run(_tovar(tmp_path, glb_cvet=b'g' * 10), K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_proshla' and r.vyhod == {} and r.prichina.startswith('qa_materialov') and 'glb_chitaetsya' in r.prichina, r


def test_upak_kodom_horoshij_glb_qa_est_masshtab_ne_sveryaetsya(tmp_path, monkeypatch):
    _kodom_vklyuchen(monkeypatch)
    glb = _mini_glb_bajty()
    r = U.run(_tovar(tmp_path, glb_cvet=glb), K.Kontekst(str(tmp_path)))
    qa = r.chisla.get('qa_materialov') or {}
    assert r.status == 'ne_primenyaetsya' and set(r.vyhod) == {'glb', 'glb_tel'}, r
    assert qa.get('status') == 'pass' and qa['masshtab_vhoda_m'] is None and set(qa['fajly']) == {'glb', 'glb_tel'}, ('QA есть у обоих файлов; входа нет — масштаб не сверяется', qa)
    assert all(f['sha256'] == K.sha_fayla(r.vyhod[i]) for i, f in qa['fajly'].items()), 'sha256 финала = sha файла на диске'


def test_upak_ne_glb_obyazatelnyj_qa_ne_otdaet_fajl(tmp_path, monkeypatch):
    """Раньше «не GLB» шёл дальше с пометкой «без метки»; теперь обязательный QA материалов: файл, который не открывается как GLB, не отдаётся (ne_proshla, файлов нет)."""
    def ne_glb(src, dst, **kw):
        open(dst, 'wb').write(b'g' * 10)
        return {'status': U.PROSHLA, 'prichina': '', 'chisla': {'bytes': 0}, 'vyhod': {'glb': [dst, K.sha_fayla(dst)]}, 'popytki': [], 'detali': []}
    monkeypatch.setattr(U, 'upakovat', ne_glb)
    r = U.run(_tovar(tmp_path, glb_cvet=b'c'), K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_proshla' and r.prichina.startswith('qa_materialov') and 'glb_chitaetsya' in r.prichina and r.vyhod == {}, r


def test_upak_stupeni_iz_konteksta_dohodyat_do_upakovat(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb_cvet=b'c')
    videno = {}

    def spy(src, dst, **kw):
        videno.update(kw)
        return _fake_upakovat(U.PROSHLA)(src, dst)
    monkeypatch.setattr(U, 'upakovat', spy)
    U.run(t, K.Kontekst(str(tmp_path), dop={'upak_stupeni': [[2048, 82], [1024, 70]]}))
    assert videno['stupeni'] == ((2048, 82), (1024, 70))
    PR = importlib.import_module('tools.scout.konveyer.proishozhdenie')
    assert videno['limit'] == U.LIMIT_BYTES - PR.ZAPAS_METKI           # вес с меткой не выйдет за предел
    U.run(t, K.Kontekst(str(tmp_path)))
    assert videno['stupeni'] == U.STUPENI


def test_upak_net_vhoda_ne_provereno_bez_faylov(tmp_path):
    r = U.run(_tovar(tmp_path), K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_provereno' and r.prichina and not r.vyhod


def test_upak_ne_provereno_ne_otdaet_faily(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb_cvet=b'c')
    monkeypatch.setattr(U, 'upakovat', _fake_upakovat(U.NE_PROVERENO, prichina='сжатая копия: формат image/ktx2'))
    r = U.run(t, K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_provereno' and r.vyhod == {}                  # договор: непроверенное не выглядит готовым


def test_upak_detal_poteryana_prichina_s_detalyu(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb_cvet=b'c')
    monkeypatch.setattr(U, 'upakovat', _fake_upakovat(U.NE_PROSHLA, vyhod_names=(), prichina=U.P_DETAL, detali=['ручка на фасаде [1.5, 6.0]']))
    r = U.run(t, K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_proshla' and r.prichina.startswith(U.P_DETAL) and 'ручка' in r.prichina and r.vyhod == {}


def test_upak_ne_primenyaetsya_otdaet_glb_i_prichina_est(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb_cvet=b'c')
    monkeypatch.setattr(U, 'upakovat', _fake_upakovat(U.NE_PRIMENYAETSYA, prichina='в модели нет цветовых текстур'))
    r = U.run(t, K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_primenyaetsya' and 'glb' in r.vyhod


def test_upak_razresheno_tolko_glb_cvet(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb_cvet=b'c', rgba=b'r')
    t.razresheno = frozenset({'glb_cvet'})                               # как делает run.py по shagi.json
    monkeypatch.setattr(U, 'upakovat', _fake_upakovat(U.PROSHLA))
    assert U.run(t, K.Kontekst(str(tmp_path))).status == 'proshla'


def test_list_proshla_pishet_jpg_s_imenem_dogovora(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb=b'g', rgba=b'r')

    def fake(glb, foto, papka, az=0.0, **kw):
        png = os.path.join(papka, 'list.png')
        Image.new('RGB', (100, 60), (10, 200, 30)).save(png)
        return {'status': L.PROSHLA, 'prichina': '', 'chisla': {'vremya_s': 2.0}, 'vyhod': {'list': [png, 'x']}}
    monkeypatch.setattr(L, 'sdelat_list', fake)
    r = L.run(t, K.Kontekst(str(tmp_path)))
    assert r.status == 'proshla' and os.path.basename(r.vyhod['list']) == 'list.jpg'
    assert Image.open(r.vyhod['list']).size == (100, 60) and sorted(os.listdir(t.papka)) == ['glb.glb', 'list.jpg', 'rgba.png']   # в папке товара — только файлы шага


def test_list_ne_narisovan_ne_provereno_bez_faylov(tmp_path, monkeypatch):
    t = _tovar(tmp_path, glb=b'g', rgba=b'r')
    monkeypatch.setattr(L, 'sdelat_list', lambda *a, **k: {'status': L.NE_PROVERENO, 'prichina': L.P_VID, 'chisla': {}, 'vyhod': {}})
    r = L.run(t, K.Kontekst(str(tmp_path)))
    assert r.status == 'ne_provereno' and r.vyhod == {} and not os.path.exists(os.path.join(t.papka, 'list.jpg'))


def test_list_net_vhoda(tmp_path):
    assert L.run(_tovar(tmp_path, glb=b'g'), K.Kontekst(str(tmp_path))).status == 'ne_provereno'      # нет rgba


def test_shagi_podklyucheny_v_shagi_json_i_vhody_sovpadayut():
    import json
    cfg = json.load(open(os.path.join(REPO, 'tools', 'scout', 'konveyer', 'shagi.json'), encoding='utf-8'))
    assert cfg['shagi']['upak']['modul'] == 'tools.scout.konveyer.shag_upak' and cfg['shagi']['upak']['vhod'] == ['glb_cvet']
    assert cfg['shagi']['list']['modul'] == 'tools.scout.konveyer.list' and cfg['shagi']['list']['vhod'] == ['glb', 'rgba']
    assert callable(U.run) and callable(L.run)
