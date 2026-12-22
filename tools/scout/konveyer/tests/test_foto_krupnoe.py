"""Z99 к6-10, владелец TG 4431: фото на вход — самое крупное с родной прозрачностью или чистым фоном, длинная сторона не меньше порога (foto_krupnoe.py)."""
import json
import os

from PIL import Image, ImageDraw

from tools.scout.konveyer import foto_krupnoe as FK

R = {'enabled': True, 'min_dlinnaya': 1500, 'klassy_godnye': ['gotovo', 'studiya']}


def kadr(i, w, h, klass):
    return {'i': i, 'size': (w, h), 'klass': klass, 'pochemu': 'тест'}


def test_pravilo_v_json_a_ne_v_kode():
    r = FK.pravila()
    assert r['enabled'] is True and r['min_dlinnaya'] == 1500
    assert set(r['klassy_godnye']) == {'gotovo', 'studiya'}
    with open(FK.PRAVILA, encoding='utf-8') as f:
        assert json.load(f)['min_dlinnaya'] == 1500


def test_samoe_krupnoe_godnoe():
    v = FK.vybrat([kadr(0, 2000, 1333, 'gotovo'), kadr(1, 3000, 2000, 'studiya'), kadr(2, 2500, 1667, 'gotovo')], R)
    assert v['i'] == 1 and v['prichina'] == ''


def test_porovnu_pervyj_po_nomeru():
    v = FK.vybrat([kadr(0, 2500, 1667, 'gotovo'), kadr(1, 2500, 1667, 'gotovo')], R)
    assert v['i'] == 0


def test_melkoe_beretsya_sleduyushchee():
    v = FK.vybrat([kadr(0, 1400, 900, 'gotovo'), kadr(1, 1500, 1000, 'gotovo')], R)
    assert v['i'] == 1                                                   # ровно порог — годен


def test_pod_porog_foto_melkoe():
    v = FK.vybrat([kadr(0, 1499, 1000, 'gotovo'), kadr(1, 800, 800, 'studiya')], R)
    assert v['i'] is None and v['prichina'] == 'foto_melkoe' and '1499' in v['tekst']


def test_interyer_ne_beretsya_dazhe_krupnyj():
    v = FK.vybrat([kadr(0, 4000, 3000, 'interyer'), kadr(1, 1600, 1200, 'studiya')], R)
    assert v['i'] == 1
    v = FK.vybrat([kadr(0, 4000, 3000, 'interyer'), kadr(1, 1200, 900, 'studiya')], R)
    assert v['i'] is None and v['prichina'] == 'net_chistogo_kadra'      # чистый есть, но мелкий — крупного чистого нет


def test_net_kadrov():
    v = FK.vybrat([], R)
    assert v['i'] is None and v['prichina'] == 'net_foto'


def test_vykluchatel():
    v = FK.vybrat([kadr(0, 500, 400, 'interyer'), kadr(1, 3000, 2000, 'gotovo')], dict(R, enabled=False))
    assert v['i'] == 0 and v['prichina'] == ''                           # выключено — v0 как раньше


def test_dlinnaya_storona_i_vertikalnyj_kadr():
    v = FK.vybrat([kadr(0, 1000, 1600, 'gotovo')], R)                    # длинная сторона — высота
    assert v['i'] == 0


def test_razobrat_s_diska(tmp_path):
    # предмет на прозрачном, не касается рамки → gotovo; снимок с рябым фоном → interyer
    a = Image.new('RGBA', (1600, 1200), (0, 0, 0, 0))
    ImageDraw.Draw(a).ellipse((300, 300, 1300, 1000), fill=(120, 80, 60, 255))
    a.save(tmp_path / 'a.png')
    b = Image.effect_noise((1600, 1200), 80).convert('RGB')
    b.save(tmp_path / 'b.png')
    k = FK.razobrat([str(tmp_path / 'a.png'), str(tmp_path / 'b.png')])
    assert k[0]['klass'] == 'gotovo' and k[0]['size'] == (1600, 1200)
    assert k[1]['klass'] == 'interyer'
    v = FK.vybrat(k, R)
    assert v['i'] == 0
