"""Z177 · зона Д2, матрица Д5: «что должно пересчитаться / что должно сохраниться» при 9 событиях (план Astra § 2.5; `kontrakt-d.md` § 5, `kontrakt-d2.md`).

Бесплатно, без записей и без стадий: проверяется то, что решает ЧТО пересобирать, — `affected_rooms` (ключи затронутых комнат) и повтор незатронутого в стадии
спален (`trial_bedroom._reusable` по тому же отпечатку `room_fp`). Живая гостиная (`conveyor.reuse_scene`: `main in dirty` → заново) читает те же ключи.

Расхождение с планом — дефект Д, строка в spor.md (спор Д2-1); тест, ждущий поведения плана, помечен `xfail(strict=True)`: починят — тест упадёт и потребует снять метку."""
import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'scout')]
import affected_rooms as AR  # noqa: E402
import opening_edits as OE  # noqa: E402
import room_edits as RE  # noqa: E402
import trial_bedroom as TB  # noqa: E402


def _room(i, kind, x, y, w, d):
    return {'id': i, 'kind': kind, 'name': i.upper(), 'flags': [], 'areaM2': w * d / 1e4,
            'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}


def _flat():
    """Гостиная a | спальня b (общая перегородка на x 500..510) | спальня c (через стену 810..820) и спальня d на другой панели."""
    return {'panels': [{'id': 'p0', 'walls': [], 'rooms': [_room('a', 'living', 0, 0, 500, 400), _room('b', 'bedroom', 510, 0, 300, 400),
                                                           _room('c', 'bedroom', 820, 0, 300, 400)],
                        'openings': [{'kind': 'door', 'c': [505.0, 200.0], 'widthCm': 80.0, 'exterior': False},
                                     {'kind': 'window', 'c': [250.0, 0.0], 'widthCm': 150.0, 'exterior': True}]},
                       {'id': 'p1', 'walls': [], 'openings': [], 'rooms': [_room('d', 'bedroom', 0, 0, 400, 400)]}]}


def _e(src, panel='p0', w=None, d=None, name='', kind='', built=False):
    return {'panel': panel, 'srcId': src, 'anchor': {'x': 0.5, 'y': 0.5}, 'name': name, 'kind': kind, 'wCm': w, 'dCm': d, 'built': built}


def _op(key, kind='door', c=(0, 0), w=80, removed=False, src_c=None):
    return {'panel': 'p0', 'key': key, 'srcIdx': int(key[1:]) if key[0] == 's' else None, 'srcC': list(src_c) if src_c else None, 'kind': kind, 'c': list(c), 'widthCm': w,
            'removed': removed, 'built': False}


def _prev(flat):
    """Прежний `bedrooms.json`: у каждой спальни своя мебель и отпечаток прежней комнаты."""
    return {'rooms': [{'panel': p['id'], 'src_id': r['id'], 'room_id': f'bedroom-{i}', 'name': r['name'], 'area_m2': r['areaM2'], '_fp': TB.room_fp(r),
                       'variants': [{'style': 's', 'style_id': 's', 'room_id': f'bedroom-{i}', 'id': f'bedroom-{i}-s'}], 'outcome': {'state': 'furnished'}}
                      for i, (p, r) in enumerate(((p, r) for p in flat['panels'] for r in p['rooms'] if r['kind'] == 'bedroom'), 1)]}


def _run(edits=(), ops=()):
    """→ (affected, какие спальни стадия возьмёт из прежней записи как есть: {id плана})."""
    flat = _flat()
    prev = _prev(flat)
    res, done = RE.apply(flat, list(edits))
    res, done_ops = OE.apply(res, list(ops))
    aff = AR.affected(res, done, done_ops)
    dirty = set(map(tuple, aff['keys']))
    kept = {str(r['id']) for p in res['panels'] for r in p['rooms'] if r['kind'] == 'bedroom' and TB._reusable(prev, p, r, dirty) is not None}
    return aff, kept


def test_nazvanie_bez_smeny_naznacheniya_pomechena_kak_tolko_podpis():
    aff, _kept = _run([_e('a', name='Зал')])
    assert aff['keys'] == [('p0', 'a')] and aff['labels_only'] == [('p0', 'a')] and aff['why'] == {('p0', 'a'): ['name']}


@pytest.mark.xfail(strict=True, reason='спор Д2-1: план § 2.5 — «название: подписи; мебель, камеры, фото сохраняются»; сегодня имя входит в отпечаток спальни и комната dirty — мебель пересобирается')
def test_nazvanie_spalni_meblyu_sohranyaet():
    _aff, kept = _run([_e('b', name='Кабинет')])
    assert 'b' in kept and kept == {'b', 'c', 'd'}


def test_spalnya_v_detskuyu_tolko_eta_komnata():
    aff, kept = _run([_e('b', name='Детская', kind='bedroom')])
    assert aff['keys'] == [('p0', 'b')] and aff['cause'] == 'edit_room'
    assert kept == {'c', 'd'}                                                   # соседняя спальня и спальня другой панели — прежняя мебель
    aff, kept = _run([_e('b', kind='other')])
    assert aff['why'] == {('p0', 'b'): ['purpose']} and kept == {'c', 'd'}      # спальня стала кабинетом: в спальнях её больше нет, остальные — как были


def test_gabarity_komnaty_tolko_eta_komnata_gostinaya_ne_trogaetsya():
    aff, kept = _run([_e('b', w=340, d=380)])
    assert aff['keys'] == [('p0', 'b')] and aff['why'] == {('p0', 'b'): ['dims']}
    assert ('p0', 'a') not in aff['keys'] and kept == {'c', 'd'}                # гостиную `reuse_scene` берёт прежней: её ключа в dirty нет
    aff, _ = _run([_e('a', w=520, d=400)])
    assert aff['keys'] == [('p0', 'a')]                                         # правка гостиной — гостиная заново, спальни не задеты


def test_obshchaya_stena_dver_obe_storony_ostalnye_net():
    aff, kept = _run(ops=[_op('s0', removed=True, src_c=(505, 200))])
    assert aff['keys'] == [('p0', 'a'), ('p0', 'b')] and aff['cause'] == 'edit_opening'
    assert kept == {'c', 'd'}
    aff, kept = _run(ops=[_op('uNEWDOOR1', kind='door', c=(505, 330), w=90)])
    assert aff['keys'] == [('p0', 'a'), ('p0', 'b')] and kept == {'c', 'd'}


def test_okno_naruzhnoj_steny_tolko_svoya_komnata():
    aff, kept = _run(ops=[_op('s1', kind='window', c=(120, 0), w=200, src_c=(250, 0))])
    assert aff['keys'] == [('p0', 'a')] and aff['why'] == {('p0', 'a'): ['opening']} and kept == {'b', 'c', 'd'}


def test_zamena_divana_i_otdelka_ne_perestrojka():
    aff, kept = _run()
    assert aff['keys'] == [] and aff['cause'] == 'recompute' and kept == {'b', 'c', 'd'}      # геометрия не менялась — пересборки плана нет (путь Ж/Е)


def test_podtverdit_bez_pravok_tolko_status():
    flat = _flat()
    res, done = RE.apply(flat, [])
    res, done_ops = OE.apply(res, [])
    aff = AR.affected(res, done, done_ops, confirm=True)
    assert aff == {'rooms': None, 'keys': [], 'why': {}, 'cause': 'recompute', 'labels_only': []}


def test_postroennye_pravki_ne_pereschityvayutsya():
    aff, _kept = _run([_e('b', w=340, d=380, built=True)])
    assert aff['keys'] == [] and aff['cause'] == 'recompute' and aff['labels_only'] == []
    flat = _flat()
    snap = copy.deepcopy(flat)
    RE.apply(flat, [_e('b', w=340, d=380)])
    assert flat == snap                                                          # канон не меняется
