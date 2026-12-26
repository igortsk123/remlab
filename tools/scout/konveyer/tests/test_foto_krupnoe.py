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


def test_dopusk_10_procentov_ravnye_kadry_pervyj_po_nomeru():
    """Z136 (директор ❓79): тумба — закрытый кадр 2148 px, кадр с открытыми дверцами 2262 px (+5 %): считаются равными → главный кадр, а не «побольше»."""
    v = FK.vybrat([kadr(0, 2148, 1432, "gotovo"), kadr(1, 2100, 1400, "interyer"), kadr(5, 2262, 1508, "gotovo")], dict(R, ravnye_dolya=0.1))
    assert v["i"] == 0 and v["prichina"] == ""


def test_dopusk_granica_rovno_10_procentov_ravny_a_dalshe_net():
    r = dict(R, ravnye_dolya=0.1)
    assert FK.vybrat([kadr(0, 1800, 1200, "gotovo"), kadr(1, 2000, 1333, "gotovo")], r)["i"] == 0        # ровно −10 % — равны
    assert FK.vybrat([kadr(0, 1799, 1200, "gotovo"), kadr(1, 2000, 1333, "gotovo")], r)["i"] == 1        # чуть дальше границы — крупный выигрывает
    assert FK.vybrat([kadr(0, 1800, 1200, "gotovo"), kadr(1, 2000, 1333, "interyer"), kadr(2, 1850, 1233, "studiya")], r)["i"] == 0   # граница — от самого крупного ГОДНОГО, интерьер её не двигает


def test_dopusk_ravnye_ne_beret_negodnyj_pervyj():
    v = FK.vybrat([kadr(0, 2100, 1400, "interyer"), kadr(1, 2000, 1333, "gotovo"), kadr(2, 2200, 1467, "studiya")], dict(R, ravnye_dolya=0.1))
    assert v["i"] == 1                                                                               # 2000 и 2200 равны, первый по номеру из годных — 1; интерьер 0 не берётся


def test_dopusk_nol_prezhnee_pravilo_i_znachenie_iz_pravila():
    """Допуск 0 — как до Z136: побеждает самый крупный; а число 10 % лежит в rules/foto-krupnoe.json (и в умолчании на случай пустого правила)."""
    assert FK.vybrat([kadr(0, 2148, 1432, "gotovo"), kadr(1, 2262, 1508, "gotovo")], dict(R, ravnye_dolya=0))["i"] == 1
    assert FK.pravila()["ravnye_dolya"] == 0.1 and FK.UMOLCHANIYA["ravnye_dolya"] == 0.1
    with open(FK.PRAVILA, encoding="utf-8") as f:
        assert json.load(f)["ravnye_dolya"] == 0.1                                                   # само правило, а не умолчание кода
    assert FK.vybrat([kadr(0, 2148, 1432, "gotovo"), kadr(1, 2262, 1508, "gotovo")], R)["i"] == 0        # в R допуска нет — берётся умолчание 10 %
