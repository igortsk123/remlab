"""Z177 · зона Д2: `tools/floorplan/affected_rooms.py` — какие комнаты задела правка (контракт `kontrakt-d2.md`).

«Замок»: для тех же входов результат прежний — `dirty_keys` равен прежней формуле конвейера (`room_edits.dirty_keys ∪ opening_edits.dirty_rooms`,
`conveyor.EditRebuild.__init__`), `page_rooms` равен прежнему `prog_kind` (копия прежнего цикла `_progress_init` ниже — эталон). Плюс `cause`, `why`,
чистота (вход не меняется), комната без id страницы и снятая комната. Платных вызовов нет, плана на диске нет."""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import affected_rooms as AR  # noqa: E402
import opening_edits as OE  # noqa: E402
import room_edits as RE  # noqa: E402


def _room(i, kind, x, y, w, d):
    return {'id': i, 'kind': kind, 'name': i.upper(), 'flags': [], 'areaM2': w * d / 1e4,
            'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}


def _res():
    # a (0..500) | b (510..810): перегородка 10 см; окно a — на верхней стене, дверь a–b — на перегородке; панель p1 — одна спальня c
    return {'panels': [{'id': 'p0', 'rooms': [_room('a', 'living', 0, 0, 500, 400), _room('b', 'bedroom', 510, 0, 300, 400)], 'walls': [],
                        'openings': [{'kind': 'window', 'c': [250.0, 0.0], 'widthCm': 150.0, 'exterior': True},
                                     {'kind': 'door', 'c': [505.0, 200.0], 'widthCm': 80.0, 'exterior': False}]},
                       {'id': 'p1', 'rooms': [_room('c', 'bedroom', 0, 0, 400, 400)], 'walls': [], 'openings': []}]}


def _e(src, panel='p0', w=None, d=None, name='', kind='', built=False, **extra):
    e = {'panel': panel, 'srcId': src, 'anchor': {'x': 0.5, 'y': 0.5}, 'name': name, 'kind': kind, 'wCm': w, 'dCm': d, 'built': built}
    e.update(extra)
    return e


def _op(key, kind='door', c=(0, 0), w=80, removed=False, panel='p0', src_c=None, built=False):
    return {'panel': panel, 'key': key, 'srcIdx': int(key[1:]) if key[0] == 's' else None, 'srcC': list(src_c) if src_c else None,
            'kind': kind, 'c': list(c), 'widthCm': w, 'removed': removed, 'built': built}


def _applied(edits=None, ops=None):
    res, done = RE.apply(_res(), edits or [])
    res, done_ops = OE.apply(res, ops or [])
    return res, done, done_ops


def _cur():
    """Собранная версия: id страницы ≠ id плана (src_id), гостиная — `living`, спальня — по виду, кухня — другое, комната без id — пропуск."""
    return {'apartment_rooms': [{'id': 'living', 'kind': 'living'}, {'id': 'bed-1', 'kind': 'bedroom'}, {'id': 'bed-2', 'kind': 'bedroom'}, {'id': 'kitchen', 'kind': 'kitchen'}],
            'trial': {'panels': [{'id': 'p0', 'rooms': [{'id': 'living', 'src_id': 'a'}, {'id': 'bed-1', 'src_id': 'b', 'kind': 'bedroom'}, {'id': '', 'src_id': 'zz'}]},
                                 {'id': 'p1', 'rooms': [{'id': 'bed-2', 'src_id': 'c'}, {'id': 'kitchen', 'src_id': 'k', 'kind': 'kitchen'}]}]}}


def _prog_kind_prezhnij(dirty, cur):
    """Эталон — прежний цикл `conveyor.EditRebuild._progress_init` (до выноса), слово в слово."""
    prog_kind = {}
    page_kind = {a.get('id'): a.get('kind') for a in cur.get('apartment_rooms') or []}
    for p in (cur.get('trial') or {}).get('panels') or []:
        for r in p.get('rooms') or []:
            if (p.get('id'), str(r.get('src_id'))) not in dirty or not r.get('id'):
                continue
            kind = 'living' if r['id'] == 'living' else 'bedroom' if (r.get('kind') or page_kind.get(r['id'])) == 'bedroom' else 'other'
            prog_kind[r['id']] = kind
    return prog_kind


# ── замок: прежнее поведение ──

def test_dirty_keys_ravno_prezhnej_formule_konveyera():
    for edits, ops in [([_e('b', w=360, d=320)], []), ([], [_op('s1', removed=True, src_c=(505, 200))]),
                       ([_e('a', name='Зал')], [_op('s0', kind='window', c=(120, 0), w=200, src_c=(250, 0))]), ([_e('a', w=520, d=400, built=True)], []), ([], [])]:
        res, done, done_ops = _applied(edits, ops)
        assert AR.dirty_keys(done, done_ops, res) == RE.dirty_keys(done) | OE.dirty_rooms(res, done_ops)


def test_page_rooms_ravno_prezhnemu_prog_kind():
    cur = _cur()
    dirty = {('p0', 'a'), ('p0', 'b'), ('p0', 'zz'), ('p1', 'c'), ('p1', 'k'), ('p1', 'net-takoj')}
    assert AR.page_rooms(dirty, cur) == _prog_kind_prezhnij(dirty, cur) == {'living': 'living', 'bed-1': 'bedroom', 'bed-2': 'bedroom', 'kitchen': 'other'}
    assert AR.page_rooms(set(), cur) == {} and AR.page_rooms(dirty, None) == {} and AR.page_rooms(dirty, {}) == {}


def test_vhod_ne_menyaetsya():
    res, done, done_ops = _applied([_e('b', w=360, d=320, name='Кабинет')], [_op('s1', removed=True, src_c=(505, 200))])
    before = copy.deepcopy((res, done, done_ops, _cur()))
    AR.affected(res, done, done_ops, _cur())
    assert (res, done, done_ops, _cur()) == before


# ── итог ──

def test_bez_versii_komnaty_neizvestny_s_versiej_idy_stranicy():
    res, done, done_ops = _applied([_e('b', w=360, d=320)])
    a = AR.affected(res, done, done_ops)
    assert a['rooms'] is None and a['keys'] == [('p0', 'b')] and a['why'] == {('p0', 'b'): ['dims']} and a['cause'] == 'edit_room'
    a = AR.affected(res, done, done_ops, _cur())
    assert a['rooms'] == ['bed-1'] and a['why'] == {'bed-1': ['dims']}


def test_cause_po_sostavu_pravok():
    res, done, ops = _applied([_e('b', w=360, d=320)], [_op('s1', removed=True, src_c=(505, 200))])
    assert AR.affected(res, done, ops)['cause'] == 'edit_room'                                    # и комнаты, и проёмы → комнаты
    res, done, ops = _applied([], [_op('s1', removed=True, src_c=(505, 200))])
    assert AR.affected(res, done, ops)['cause'] == 'edit_opening'                                 # только проёмы
    res, done, ops = _applied([], [])
    a = AR.affected(res, done, ops, _cur(), confirm=True)
    assert a['cause'] == 'recompute' and a['keys'] == [] and a['rooms'] == []                     # подтвердить без правок
    res, done, ops = _applied([_e('a', w=520, d=400, built=True)], [_op('s1', removed=True, src_c=(505, 200), built=True)])
    assert AR.affected(res, done, ops)['cause'] == 'recompute'                                    # всё уже построено — пересчёт без правок


def test_prichiny_po_polyam_pravki():
    res, done, ops = _applied([_e('a', name='Зал'), _e('b', kind='other'), _e('c', panel='p1', w=300, d=300, name='Дет')])
    why = AR.affected(res, done, ops)['why']
    assert why[('p0', 'a')] == ['name'] and why[('p0', 'b')] == ['purpose'] and why[('p1', 'c')] == ['name', 'dims']
    res, done, ops = _applied([_e('a', dimsOk=True)])
    assert AR.affected(res, done, ops)['why'] == {('p0', 'a'): ['dims_ok']}


def test_proyom_na_obshchej_stene_svoya_i_sosednyaya_storona():
    res, done, ops = _applied([], [_op('s1', removed=True, src_c=(505, 200))])
    a = AR.affected(res, done, ops)
    assert a['keys'] == [('p0', 'a'), ('p0', 'b')]
    assert sorted(w for ws in a['why'].values() for w in ws) == ['neighbor_opening', 'opening']      # одна — своя, другая — соседняя
    res, done, ops = _applied([], [_op('s0', kind='window', c=(120, 0), w=200, src_c=(250, 0))])
    a = AR.affected(res, done, ops)
    assert a['keys'] == [('p0', 'a')] and a['why'] == {('p0', 'a'): ['opening']}                       # наружное окно — спальню не трогаем


def test_snyataya_komnata_est_v_klyuchah_no_ne_v_komnatah_stranicy():
    res, done, ops = _applied([_e('b', removed=True)])
    cur = _cur()
    cur['trial']['panels'][0]['rooms'] = [r for r in cur['trial']['panels'][0]['rooms'] if r['src_id'] != 'b']      # на странице её уже нет
    a = AR.affected(res, done, ops, cur)
    assert a['keys'] == [('p0', 'b')] and a['rooms'] == []


def test_slovar_prichin_zakryt():
    res, done, ops = _applied([_e('a', name='Зал', kind='bedroom', w=520, d=410), _e('b', removed=True)], [_op('s1', removed=True, src_c=(505, 200))])
    for ws in AR.affected(res, done, ops)['why'].values():
        assert set(ws) <= set(AR.WHY)
