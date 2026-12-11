"""Шаг «лист» (P0-7): вид «перед» строго спереди, два ряда (без света и свет сайта), three.js 0.186.1, «не нарисовано» ≠ «прошла». Chromium не нужен: `sides_sheet.batch` подменяется."""
import importlib.util
import json
import os
import sys

import pytest
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
KONV = os.path.abspath(os.path.join(HERE, '..'))
ASSETS = os.path.abspath(os.path.join(KONV, '..', '..', 'assets'))
sys.path.insert(0, ASSETS)
import sides_sheet as SS  # noqa: E402

_spec = importlib.util.spec_from_file_location('konveyer_list', os.path.join(KONV, 'list.py'))
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)


class FakeBatch:
    """Вместо Chromium: пишет <out>/m.png нужного размера и отвечает как sides_sheet.batch; помнит, с каким светом и правилами его звали."""

    def __init__(self, fail_light=None, size=(2940, 444)):
        self.calls, self.fail_light, self.size = [], fail_light, size

    def __call__(self, items, out, node='node', rules=None, light=None, **kw):
        self.calls.append({'light': light, 'rules': rules, 'items': items, 'out': out})
        os.makedirs(out, exist_ok=True)
        if light == self.fail_light:
            return {'m': {'ok': False, 'seconds': 1, 'notes': ['нет playwright']}}
        Image.new('RGB', self.size, (200, 100 if light == 'fit' else 50, 0)).save(os.path.join(out, 'm.png'))
        return {'m': {'ok': True, 'seconds': 1, 'notes': []}}


def _glb(tmp_path):
    p = tmp_path / 'm.glb'
    p.write_bytes(b'glTF')
    return str(p)


def test_pravila_perednyaya_storona_strogo_spereda_ostalnye_ne_tronuty():
    sh = SS.load_rules()
    r = L.rules_for_list(sh)
    by = {v['name']: v for v in r['views']}
    assert by['перед']['elev'] == 0
    assert [v['elev'] for v in r['views'] if v['name'] != 'перед'] == [v['elev'] for v in sh['views'] if v['name'] != 'перед']
    assert [v for v in sh['views'] if v['name'] == 'перед'][0]['elev'] != 0, 'исходные правила листа менять нельзя'
    assert len(r['views']) == 6                                  # 6 сторон


def test_versiya_three_v_pravilah_0_186_1():
    assert L.three_ok(SS.load_rules()) and L.THREE_VERSION == '0.186.1'
    assert json.load(open(os.path.join(KONV, '..', '..', '..', 'package.json'), encoding='utf-8'))['dependencies']['three'] == L.THREE_VERSION   # та же версия, что у тура


def test_svet_sayta_tur_09_v_pravilah():
    site = SS.load_rules()['site']
    assert site['light']['exposure'] == 0.9                      # свет тура (владелец TG 5433): экспозиция 0,9


def test_list_dva_ryada_bez_sveta_i_svet_sayta(tmp_path):
    fb = FakeBatch()
    r = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), az=15.0, batch=fb)
    assert r['status'] == L.PROSHLA and [c['light'] for c in fb.calls] == ['fit', 'site']
    assert all(c['items'][0]['az'] == 15.0 for c in fb.calls)
    assert all(next(v for v in c['rules']['views'] if v['name'] == 'перед')['elev'] == 0 for c in fb.calls)    # оба ряда: перед строго спереди
    png = r['vyhod']['list'][0]
    im = Image.open(png)
    assert im.size == (2940, 888) and os.path.basename(png) == 'list.png' and len(r['vyhod']['list'][1]) == 64
    assert r['chisla']['vidov_v_ryadu'] == 6 and r['chisla']['three'] == '0.186.1' and r['chisla']['svet_sayta']['exposure'] == 0.9
    top, bottom = im.getpixel((10, 10)), im.getpixel((10, 600))
    assert top != bottom                                         # верхний ряд — свет подгонки, нижний — свет сайта


def test_list_ne_narisovan_ryad_ne_proshla(tmp_path):
    r = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), batch=FakeBatch(fail_light='site'))
    assert r['status'] == L.NE_PROVERENO and r['status'] != L.PROSHLA and r['prichina'] == L.P_VID
    assert 'list' not in r['vyhod'] and r['chisla']['zametki']['svet_sayta'] == ['нет playwright']


def test_list_net_glb(tmp_path):
    r = L.sdelat_list(str(tmp_path / 'net.glb'), None, str(tmp_path / 'o'), batch=FakeBatch())
    assert r['status'] == L.NE_PROVERENO and r['prichina'] == L.P_VHOD


def test_list_ne_ta_versiya_three(tmp_path):
    sh = SS.load_rules()
    sh = json.loads(json.dumps(sh).replace('three@0.186.1/', 'three@0.150.0/'))
    fb = FakeBatch()
    r = L.sdelat_list(_glb(tmp_path), None, str(tmp_path / 'o'), batch=fb, rules=sh)
    assert r['status'] == L.NE_PROVERENO and r['prichina'] == L.P_THREE and fb.calls == []


def test_list_foto_peredaetsya_v_batch(tmp_path):
    fb = FakeBatch()
    foto = tmp_path / 'f.png'
    Image.new('RGBA', (10, 10)).save(foto)
    L.sdelat_list(_glb(tmp_path), str(foto), str(tmp_path / 'o'), batch=fb)
    assert fb.calls[0]['items'][0]['photo'] == str(foto)
