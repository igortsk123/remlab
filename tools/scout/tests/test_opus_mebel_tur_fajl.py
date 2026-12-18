"""T-20261218-mesh-bez-fajla: модель в туре — только если у рендера есть её файл (`scene_inputs.mesh_path`). Иначе «Сделать фото» даёт 409 inputs_missing
(тур 1wXzLsK0rQfL0TbJks3Geg: Вегар, Енссон, Glasar, Тебар — на сайте есть, в галерее/кэше рендера нет). Без сети и банка: модули сайта/рендера подставлены.
    ~/venvs/scout/bin/python -m pytest tools/scout/tests/test_opus_mebel_tur_fajl.py -q
Живая сверка на pakardev (список «новые первыми» и каталог): MESH_FAJL_LIVE=1 — по умолчанию пропуск (в CI нет галереи и банка)."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
import opus_dekor as ODK  # noqa: E402
import opus_mebel_tur as O  # noqa: E402

CFG = O.rules()
ROWS = [['стул', '1', 'a', 'Стул с файлом', '45', '45', '90', 'u', None, None], ['стул', '1', 'b', 'Стул без файла', '45', '50', '90', 'u', None, None]]


def fake_site(monkeypatch, files):
    """Сайт знает обе модели (индекс, цвет); файл у рендера — только из `files`."""
    import flat215_demo as FD
    import scene_inputs as SI
    import trial_demo as TD
    monkeypatch.setattr(FD, '_msid', lambda sid: sid)
    monkeypatch.setattr(FD, '_mesh_base', lambda m: None)
    monkeypatch.setattr(FD, 'decor_model', lambda it: ({'w': 10, 'd': 10, 'h': 10}, None))
    monkeypatch.setattr(TD, 'item_has_mesh', lambda it: True)
    monkeypatch.setattr(SI, 'mesh_path', lambda sid: f'/g/{sid}/model.glb' if sid in files else None)


def test_tovar_bez_fajla_ne_stanovitsya_modelyu(monkeypatch):
    fake_site(monkeypatch, {'1_a'})
    got = O.load_catalog(CFG, fetch=lambda sql: ROWS if 'from products' in sql else [])
    assert {p['sid']: p['msid'] for p in got['стул']} == {'1_a': '1_a', '1_b': None}


def test_kontrol_s_faylom_obe_modeli_kak_prezhde(monkeypatch):
    fake_site(monkeypatch, {'1_a', '1_b'})
    got = O.load_catalog(CFG, fetch=lambda sql: ROWS if 'from products' in sql else [])
    assert {p['sid']: p['msid'] for p in got['стул']} == {'1_a': '1_a', '1_b': '1_b'}


def test_dekor_bez_fajla_ne_beryom(monkeypatch):
    fake_site(monkeypatch, {'1_a'})
    seen = {}

    def fetch(sql):
        if 'dia_cm from products' in sql and "cat_role = '" in sql:
            return [['1', 'a', 'Люстра с файлом', '40', '40', '30', '40'], ['1', 'b', 'Люстра без файла', '40', '40', '30', '40']]
        return []

    got = ODK.load_kandidaty(fetch=fetch)
    for role, pool in got.items():
        seen.update({p['eid']: p['msid'] for p in pool if isinstance(p, dict) and 'eid' in p and p.get('msid')})
    assert seen == {'a': '1_a'}


@pytest.mark.skipif(os.environ.get('MESH_FAJL_LIVE') != '1', reason='нужны банк, индекс прода и галерея pakardev')
def test_zhivoj_spisok_i_katalog_imeyut_fajl():
    """Каждая модель, которую сайт отдаёт товару из списка «новые первыми» и из каталога тура, лежит и у рендера (шаг 1: файлы из mesh-pilot10 в галерею)."""
    import flat215_demo as FD
    import scene_inputs as SI
    import trial_demo as TD
    cat = O.load_catalog(CFG, has_mesh=lambda mid, eid, name: FD._msid(f'{mid}_{eid}') if TD.item_has_mesh({'mid': mid, 'eid': eid, 'name': name}) else None)
    novye = set(json.load(open(os.path.join(HERE, '..', 'rules', 'opus-mebel-tur-novye.json'), encoding='utf-8'))['sid'])
    bez = sorted({p['msid'] for pool in cat.values() for p in pool if p['msid'] and not SI.mesh_path(p['msid'])})
    bez_spisok = sorted({p['msid'] for pool in cat.values() for p in pool if p['sid'] in novye and p['msid'] and not SI.mesh_path(p['msid'])})
    assert not bez_spisok, f'из списка без файла у рендера: {bez_spisok[:5]}'
    assert not bez, f'в каталоге тура без файла у рендера: {bez[:5]}'
