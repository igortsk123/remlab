"""Z87 (a4, 28.12): предмет без товара (`kit: box` — кухня-ряд, холодильник, ванна, унитаз, раковина) не считается потерянным при предпроверке сторожа.
Раньше он давал NOT_IN_SCENE («нет узла в demo_nodes.glb»; у коробки узла не бывает) → отказ items_missing на всю комнату: 37 отказов 22–25.12 на кухнях и санузлах.
Теперь: комната считается с остальными предметами, коробка — «нет модели» (exempt, мета кадра `no_model`); обычный предмет без узла/выгрузки по-прежнему отказ."""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'render_gpu'))
sys.path.insert(0, os.path.join(HERE, '..', 'cycles_probe'))
import remlab_tmp             # noqa: E402 — временное теста на диске, не в /tmp
remlab_tmp.use('test_z87_kit_box')
import render_exec as RE      # noqa: E402
import test_frame_qa as TF    # noqa: E402 — готовый мир: снимок, выгрузка, scene.json, GLB

BOXES = ('ванна#0', 'холодильник#0')


def _world_with_boxes(d, in_export=True):
    tx = TF._mk_world(d)
    sp = os.path.join(d, 'dump', 'scene_info.json')
    si = json.load(open(sp, encoding='utf-8'))
    for s in BOXES:
        si['slots'].append({'slotId': s, 'role': s.split('#')[0], 'kind': 'kit', 'kit': 'box', 'unplaced': False})
    json.dump(si, open(sp, 'w', encoding='utf-8'), ensure_ascii=False)
    if in_export:
        ep = os.path.join(d, 'dump', 'scene-export.json')
        ex = json.load(open(ep, encoding='utf-8'))
        ex['kits'] += [{'slotId': s, 'kit': 'box', 'role': s.split('#')[0], 'placement': {'x': 1, 'y': 1}} for s in BOXES]
        json.dump(ex, open(ep, 'w', encoding='utf-8'), ensure_ascii=False)
    return tx


def test_box_without_node_is_no_model_not_lost():
    d = tempfile.mkdtemp()
    try:
        tx = _world_with_boxes(d)
        r = TF._pf(d, tx)
        assert r['ok'] and not TF._codes(r), r['findings']
        assert not any(s in r['expect'] for s in BOXES), 'коробку не ждём как модель в кадре'
        assert sorted(e['slot'] for e in r['exempt'] if e.get('box')) == sorted(BOXES)
        assert sorted(s for c, s in TF._codes(r, 'info') if c == 'BOX_NO_MODEL') == sorted(BOXES)
        assert 'диван#0' in r['expect'] and 'картина#0' in r['expect'], 'остальные предметы проверяются как раньше'
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_order_is_not_refused_and_names_go_to_meta():
    d = tempfile.mkdtemp()
    try:
        _world_with_boxes(d)
        assert RE.lost_items(os.path.join(d, 'dump'), os.path.join(d, 'scene')) == []
        RE.check_items_found(d, None)                    # не бросает items_missing
        assert RE.bez_modeli(os.path.join(d, 'dump'), os.path.join(d, 'scene')) == ['ванна', 'холодильник']
        brak = RE.qa_preflight_brak(os.path.join(d, 'dump'), os.path.join(d, 'scene'))
        assert not [b for b in brak if b['slot'] in BOXES], brak
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_box_missing_from_export_is_still_lost():
    d = tempfile.mkdtemp()
    try:
        _world_with_boxes(d, in_export=False)
        names = RE.lost_items(os.path.join(d, 'dump'), os.path.join(d, 'scene'))
        assert names == ['ванна', 'холодильник'], names
        try:
            RE.check_items_found(d, None)
        except RE.RenderError as e:
            assert e.code == 'items_missing'
        else:
            raise AssertionError('позиция, которой нет в выгрузке, прошла')
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_plain_item_without_model_is_not_exempt():
    d = tempfile.mkdtemp()
    try:
        tx = TF._mk_world(d, drop_slot='диван#0')            # обычный предмет выпал из выгрузки
        r = TF._pf(d, tx)
        assert ('EXPORT_MISSING', 'диван#0') in TF._codes(r) and not any(e.get('box') for e in r['exempt'])
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == '__main__':
    n = 0
    for k, v in sorted(globals().items()):
        if k.startswith('test_') and callable(v):
            v()
            n += 1
    print(f'test_z87_kit_box: ок ({n})')
