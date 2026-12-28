"""Z191 п.1: проверка фото и вырезки — известные числа на маленьком наборе; только чтение; пороги из кода, нового не придумано."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

import foto_proverka as F  # noqa: E402

RULES = {'min_cut_side_px': 512, 'measure': 'long'}
BASE = dict(sku='1:a', shop='divan.ru', role='диван', status='active', mesh_status='none', job_status='', demand_status='', url='1', hd='1', collage_flag='0',
            cur_sha='h1', demand_sha='h1', assessed='1', verdict='ok', coverage='0.5', frame_w='800', frame_h='800', obj_w='700', obj_h='600', rev_n='0', rev_fresh='0', job_n='0')


def row(**kw):
    r = {**BASE, **kw}
    return [str(r[c]) for c in F.COLS]


def test_chistoe_foto_bez_prichin():
    res = F.razobrat([row(mesh_status='ready', rev_n='1', rev_fresh='1')], RULES)
    assert res[0]['gruppa'] == 'gotova' and res[0]['prichiny'] == [] and res[0]['plohoe'] == []


def test_kazhdaya_prichina():
    cases = {
        'net_url': dict(url='0', hd='0'),
        'net_tekushchego': dict(cur_sha='', assessed='0', verdict=''),
        'ne_otseneno': dict(assessed='0', verdict='', coverage='', frame_w='', frame_h='', obj_w='', obj_h=''),
        'kadr_mal': dict(frame_w='450', frame_h='450'),
        'predmet_mal': dict(verdict='photo_too_small'),
        'predmet_mal_po_pravilu': dict(obj_w='500', obj_h='300'),                  # вердикт ok, но длинная сторона предмета 500 < 512 по ТЕКУЩЕМУ порогу
        'kollazh': dict(verdict='collage'),
        'kollazh_photo_bg': dict(collage_flag='1'),
        'maska_brak': dict(verdict='bad_cutout'),
        'predmet_kroshechnyj': dict(verdict='tiny_object'),
        'maska_pusta': dict(coverage='0.004'),
        'ustarelo': dict(rev_n='2', rev_fresh='0'),
    }
    for want, kw in cases.items():
        r = F.razobrat([row(**kw)], RULES)[0]
        assert want in r['prichiny'], (want, r['prichiny'])
    # граница 512: ровно 512 — годно, 511 — мало
    assert 'kadr_mal' not in F.razobrat([row(frame_w='512', frame_h='900')], RULES)[0]['prichiny']
    assert 'kadr_mal' in F.razobrat([row(frame_w='511', frame_h='900')], RULES)[0]['prichiny']
    assert 'predmet_mal_po_pravilu' not in F.razobrat([row(obj_w='512', obj_h='100')], RULES)[0]['prichiny']


def test_probely_dannyh_ne_plohoe_foto():
    r = F.razobrat([row(assessed='0', verdict='', coverage='', frame_w='', frame_h='')], RULES)[0]
    assert r['prichiny'] == ['ne_otseneno'] and r['plohoe'] == []


def test_gruppy():
    rows = [row(sku='1:a', mesh_status='ready'), row(sku='1:b', job_n='1', job_status='queued'), row(sku='1:c', rev_n='1', rev_fresh='1'),
            row(sku='1:d', mesh_status='stale'), row(sku='1:e', demand_status='wanted')]
    g = [r['gruppa'] for r in F.razobrat(rows, RULES)]
    assert g == ['gotova', 'v_zadanii', 'revizii', 'revizii', 'v_sprose']


def test_schet_izvestnye_chisla():
    rows = [row(sku='1:a', mesh_status='ready', verdict='collage'), row(sku='1:b', mesh_status='ready', rev_n='1', rev_fresh='1'),
            row(sku='1:c', job_n='1', job_status='queued', verdict='photo_too_small'), row(sku='1:d', demand_status='wanted', assessed='0', verdict='', coverage='')]
    t = F.schet(F.razobrat(rows, RULES))
    assert t['vsego'] == 4 and t['gruppy'] == {'gotova': 2, 'v_zadanii': 1, 'revizii': 0, 'v_sprose': 1}
    assert t['plohoe_po_gruppam'] == {'gotova': 1, 'v_zadanii': 1, 'revizii': 0, 'v_sprose': 0}
    assert t['prichiny']['kollazh']['gotova'] == 1 and t['prichiny']['predmet_mal']['v_zadanii'] == 1 and t['prichiny']['ne_otseneno']['v_sprose'] == 1
    md = F.otchet(F.razobrat(rows, RULES))
    assert 'моделей собрано из плохого фото: **2** из 3 ушедших в генерацию' in md
    tv = F.tsv(F.razobrat(rows, RULES)).splitlines()
    assert tv[0].startswith('sku\tshop') and len(tv) == 4        # чистых нет → строки у трёх товаров с причинами


def test_odno_foto_raznye_roli_spravochno():
    rows = [row(sku='1:a', role='диван', cur_sha='same'), row(sku='1:b', role='стул', cur_sha='same'), row(sku='1:c', role='диван', cur_sha='other')]
    r = F.razobrat(rows, RULES)
    assert [x['odno_foto_raznye_roli'] for x in r] == [True, True, False]
    assert all(not x['plohoe'] for x in r)                        # справочный признак, не вердикт: «плохим» не считается


def test_tolko_chtenie_i_bez_seti():
    assert 'default_transaction_read_only=on' in ' '.join(F.PSQL)
    for slovo in ('insert ', 'update ', 'delete ', 'drop ', 'alter ', 'truncate ', 'create '):
        assert slovo not in F.SQL.lower()
    src = open(F.__file__, encoding='utf-8').read()
    for sled in ('import urllib', 'import requests', 'import openai', 'http.client', 'import socket', 'cutout_sync', 'fal_client'):
        assert sled not in src.replace('`cutout_sync`', '')


def test_poroga_beretsya_iz_koda():
    assert F.MIN_FRAME_SIDE == 512 and F.MP.load_rules().get('min_cut_side_px') == 512
