"""Z136 (директор ❓13): правило крупного фото (Z99 к6-10, владелец TG 4431) подключено ко входу — foto_mcp.vybrat_kadr / dokachat."""
import io
import json
import os

from PIL import Image, ImageDraw

from tools.scout.konveyer import foto_mcp as FM

CDN = 'https://cdn.servicecdn.ru/@wmp-core/img/v1/'
R = {'enabled': True, 'min_dlinnaya': 1500, 'klassy_godnye': ['gotovo', 'studiya']}


def _png(im):
    b = io.BytesIO()
    im.save(b, 'PNG')
    return b.getvalue()


def studiya(w, h):
    im = Image.new('RGB', (w, h), (245, 245, 245))
    ImageDraw.Draw(im).rectangle((w // 4, h // 4, w * 3 // 4, h * 3 // 4), fill=(90, 60, 40))
    return _png(im)


def interer(w, h):
    im = Image.frombytes('L', (w, h), (bytes(range(256)) * (w // 256 + 1))[:w] * h).convert('RGB')
    return _png(im)


KADRY = {CDN + 'AAAA.png': studiya(800, 600), CDN + 'BBBB.png': interer(2400, 1600), CDN + 'CCCC.png': studiya(1600, 1200), CDN + 'DDDD.png': studiya(1500, 1000)}
TOVAR = {'images': [CDN + 'rs:fit:254:254/AAAA.jpg', CDN + 'BBBB.jpg', CDN + 'CCCC.jpg', CDN + 'DDDD.jpg'], 'image': CDN + 'AAAA.jpg'}


def kachat(url):
    return KADRY[url]


def test_beret_samoe_krupnoe_godnoe_a_ne_pervoe():
    url, b, info = FM.vybrat_kadr(TOVAR, CDN + 'AAAA.jpg', kachat, R)
    assert url == CDN + 'CCCC.png' and b == KADRY[url]
    assert info['prichina'] == '' and info['staryj'] == CDN + 'AAAA.png'


def test_vyklyuchatel_prezhnij_vybor_bez_skachivaniya():
    zapr = []
    url, b, info = FM.vybrat_kadr(TOVAR, CDN + 'AAAA.jpg', lambda u: zapr.append(u) or KADRY[u], {**R, 'enabled': False})
    assert url == CDN + 'AAAA.png' and b is None and zapr == [] and info['pravilo'] == 'выключено'


def test_net_godnogo_prezhnij_vybor_i_prichina():
    tovar = {'images': [CDN + 'AAAA.jpg', CDN + 'BBBB.jpg']}
    url, b, info = FM.vybrat_kadr(tovar, None, kachat, R)
    assert url == CDN + 'AAAA.png' and b == KADRY[url]
    assert info['prichina'] == 'net_chistogo_kadra' or info['prichina'] == 'foto_melkoe'
    url, b, info = FM.vybrat_kadr({'images': [CDN + 'AAAA.jpg']}, None, kachat, R)
    assert url == CDN + 'AAAA.png' and info['prichina'] == 'foto_melkoe'
    url, b, info = FM.vybrat_kadr({'images': []}, None, kachat, R)
    assert url is None and info['prichina'] == 'net_foto'


def test_odin_kadr_ne_chitaetsya_ostalnye_idut():
    def kach(u):
        if u.endswith('BBBB.png'):
            raise OSError('сеть')
        return KADRY[u]
    url, _, _ = FM.vybrat_kadr(TOVAR, None, kach, R)
    assert url == CDN + 'CCCC.png'


def test_dokachat_kladyot_vybrannyj_kadr_i_zhurnal(tmp_path):
    kesh = str(tmp_path / 'kesh')
    n = FM.dokachat(['112923:1'], kesh, katalog=lambda ns: {'112923:1': ('https://www.divan.ru/product/x', CDN + 'AAAA.jpg')}, mcp=lambda slug: TOVAR, kachat=kachat)
    assert n == 1
    assert Image.open(FM.original('112923:1', kesh)).size == (1600, 1200)
    with open(os.path.join(kesh, 'otkuda.json'), encoding='utf-8') as f:
        z = json.load(f)['112923:1']
    assert z['url'] == CDN + 'CCCC.png' and z['foto_pravilo']['prichina'] == '' and z['razmer'] == [1600, 1200]
