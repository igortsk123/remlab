"""Z1703: плитки переносимых предметов по `msid` из снимка (воркер стенда без каталога) + снимок `msid_tiles_snapshot`.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_carried_tiles_msid.py -q"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..'))
import msid_tiles_snapshot as MS  # noqa: E402
import trial_bundle as TB  # noqa: E402

PLITKA = 'img/00000000000a1b2c.jpg'
mk = lambda sku, role='диван': {'role': role, 'sku': sku}  # noqa: E731
NET_GOODS = lambda sid, role: None  # noqa: E731  (каталога нет: товар не найден)


def test_msid_snimok_stavit_plitku_bez_pid():
    vs = [{'items': [mk({'msid': '5_a'})], 'decor': [mk({'msid': '5_b', 'pid': TB.pid_of('5_zz')}, 'ковёр')]}]
    st = TB.carried_tiles(vs, lambda: {}, NET_GOODS, lambda img: True, {'5_a': PLITKA, '5_b': 'img/00000000000b2b2b.jpg'})
    assert vs[0]['items'][0]['sku']['img'] == PLITKA and vs[0]['decor'][0]['sku']['img'] == 'img/00000000000b2b2b.jpg'
    assert st['set'] == 2 and st['msid_set'] == 2 and st['no_pid'] == 0 and st['no_sid'] == 0 and st['no_tile'] == 0 and st['off_prod'] == 0


def test_msid_net_v_snimke_ostaetsya_kak_bylo():
    vs = [{'items': [mk({'msid': '5_a'}), mk({'pid': TB.pid_of('9_x'), 'msid': '9_x'})], 'decor': [mk({})]}]
    st = TB.carried_tiles(vs, lambda: {}, NET_GOODS, lambda img: True, {'7_q': PLITKA})
    assert all('img' not in it['sku'] for it in vs[0]['items'] + vs[0]['decor'])
    assert (st['set'], st['msid_set'], st['no_pid'], st['no_sid']) == (0, 0, 2, 1)


def test_msid_plitka_ne_na_prode_ne_stavitsya():
    vs = [{'items': [mk({'msid': '5_a'})]}]
    st = TB.carried_tiles(vs, lambda: {}, NET_GOODS, lambda img: False, {'5_a': PLITKA})
    assert 'img' not in vs[0]['items'][0]['sku'] and st['off_prod'] == 1 and st['set'] == 0 and st['msid_set'] == 0


def test_pid_put_ostaetsya_pervym_i_klyuch_msid_set_tolko_so_snimkom():
    pid = TB.pid_of('5_art')
    vs = [{'items': [mk({'pid': pid, 'msid': '5_art'})]}]
    goods = lambda sid, role: {'img': 'img/0000000000000a47.jpg'}  # noqa: E731
    st = TB.carried_tiles(vs, lambda: {'img/a.jpg': {'5_art'}}, goods, lambda img: True, {'5_art': PLITKA})
    assert vs[0]['items'][0]['sku']['img'] == 'img/0000000000000a47.jpg' and st['set'] == 1 and st['msid_set'] == 0   # прежний путь главнее снимка
    vs2 = [{'items': [mk({'pid': pid, 'msid': '5_art'})]}]
    st2 = TB.carried_tiles(vs2, lambda: {'img/a.jpg': {'5_art'}}, goods, lambda img: True)
    assert 'msid_set' not in st2 and st2['set'] == 1                                                                  # без снимка — ключей прежний набор


def test_msid_tiles_file_chitaet_tolko_horoshie_zapisi(tmp_path, monkeypatch):
    f = tmp_path / 'm.json'
    f.write_text(json.dumps({'5_a': PLITKA, '5_b': '../x.jpg', '5_c': 'img/ZZ.jpg', '5_d': 7}), encoding='utf-8')
    assert TB.msid_tiles_file(str(f)) == {'5_a': PLITKA}
    monkeypatch.delenv(TB.MSID_TILES_ENV, raising=False)
    assert TB.msid_tiles_file() == {} and TB.msid_tiles_file(str(tmp_path / 'net.json')) == {}
    (tmp_path / 'bad.json').write_text('{не json', encoding='utf-8')
    assert TB.msid_tiles_file(str(tmp_path / 'bad.json')) == {}
    monkeypatch.setenv(TB.MSID_TILES_ENV, str(f))
    assert TB.msid_tiles_file() == {'5_a': PLITKA}


def test_snimok_nahodit_plitku_po_msid_i_schitaet_ostalnoe(tmp_path):
    img = tmp_path / 'img'
    img.mkdir()
    u_est, u_net = 'https://shop/a.jpg', 'https://shop/b.jpg'
    (tmp_path / MS.tile_name(u_est)).write_bytes(b'x')   # плитка для первого лежит в витрине
    media = {('5', 'a'): {'img': u_est}, ('5', 'b'): {'img': u_net}}
    variants = [{'items': [mk({'msid': '5_a'}), mk({'msid': '5_b'}), mk({'msid': '5_gone'}), mk({'msid': '5_a'}), mk({'msid': '5_has', 'img': 'img/x.jpg'})]}]
    out, st = MS.snapshot(variants, lambda mid, eid: media.get((mid, eid)), {}, str(tmp_path), TB.goods_img_urls)
    assert out == {'5_a': MS.tile_name(u_est)} and st == {'msid': 3, 'найдено': 1, 'нет_товара': 1, 'нет_файла': 1}


def test_snimok_beret_adres_iz_ocheredi_kartinok(tmp_path):
    u = 'https://shop/q.jpg'
    (tmp_path / 'img').mkdir()
    (tmp_path / MS.tile_name(u)).write_bytes(b'x')
    out, st = MS.snapshot([{'items': [mk({'msid': '5_q'})]}], lambda mid, eid: None, {'5_q': [u]}, str(tmp_path), TB.goods_img_urls)
    assert out == {'5_q': MS.tile_name(u)} and st['найдено'] == 1
