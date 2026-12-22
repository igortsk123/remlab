"""Z87 шаг 2 (22.12) — `photo_ok` у комнат Этажей с расставленными предметами ставится в ОПУБЛИКОВАННОЙ версии (раньше — только в копии для заказа кадров).
Живой тур F2Xh_x…: у всех комнат `photo_ok=false` → страница не спрашивала кадры, `/api/trial/<id>/photo` отвечал 403 `photo_not_allowed`, а 2 кадра уже лежали в кэше.
Правило одно (`render_foto.photo_ok_po_predmetam`), воронка одна (`Conveyor.build`, путь с мебелью по ответу нейросети)."""
import json
import sys
from pathlib import Path

from test_fon_try import _cv, JID  # noqa: F401
from test_worker import mk, prod  # noqa: F401 — фикстуры поддельного прода

sys.path.append(str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan' / 'etazhi'))
import render_foto  # noqa: E402

# сборщик «мебель по ответу нейросети» с предметами только у гостиной; photo_ok у всех false — как у настоящего сборщика на листе без сверки масштаба
OPUS_S_PREDMETAMI = '''
import json, sys
a = sys.argv[1:]
out = a[a.index('--out') + 1]
rooms = [{'id': 'living', 'kind': 'living', 'furniture_state': 'ready', 'furniture_outcome': 'furnished', 'photo_ok': False},
         {'id': 'kitchen-1', 'kind': 'kitchen', 'furniture_state': 'ready', 'furniture_outcome': 'furnished', 'photo_ok': False},
         {'id': 'hall-1', 'kind': 'hall', 'furniture_state': 'ready', 'furniture_outcome': 'empty', 'photo_ok': False}]
variants = [{'id': 'opus-living', 'room_id': 'living', 'items': [{'sku': {'id': 's1'}}]},
            {'id': 'opus-kitchen-1', 'room_id': 'kitchen-1', 'items': []},
            {'id': 'bare-hall-1', 'room_id': 'hall-1'}]
json.dump({'apartment_rooms': rooms, 'variants': variants, 'trial': {'job_id': a[0], 'complete': True, 'furniture': 'ready', 'panels': []}}, open(out, 'w'))
print(json.dumps({'ok': True}))
'''


def _photo_ok(bundle):
    return {r['id']: r.get('photo_ok') for r in bundle['apartment_rooms']}


def test_pravilo_po_predmetam_prepare_to_zhe():
    data = {'apartment_rooms': [{'id': 'living', 'photo_ok': False}, {'id': 'k', 'photo_ok': True}, {'id': 'h'}],
            'variants': [{'room_id': 'living', 'items': [{'sku': {}}]}, {'room_id': 'k', 'items': []}, {'room_id': 'h'}]}
    kopiya, have = render_foto.prepare(data, {})
    assert have == {'living'}
    assert _photo_ok(kopiya) == {'living': True, 'k': False, 'h': False}            # заказ кадров — то же, что раньше
    assert _photo_ok(data) == {'living': False, 'k': True, 'h': None}               # вход не тронут
    z = json.loads(json.dumps(data))
    assert render_foto.photo_ok_po_predmetam(z) == {'living'} and _photo_ok(z) == _photo_ok(kopiya)


def test_pervyj_prohod_publikuet_photo_ok_u_komnat_s_predmetami(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    skript = tmp_path / 'opus_s_predmetami.py'
    skript.write_text(OPUS_S_PREDMETAMI)
    cv.cmds['opus'] = [sys.executable, str(skript)]
    assert cv.walls_only(plan) == 'result'
    walls, fon = prod.bundles[0]['data'], prod.bundles[1]['data']
    assert _photo_ok(fon) == {'living': True, 'kitchen-1': False, 'hall-1': False}   # на сервер ушла версия с правом на фото у гостиной (есть предметы)
    assert all(not r.get('photo_ok') for r in walls['apartment_rooms'])               # «стены» (v1) — прежняя, без мебели права нет


def test_bez_izmenenij_te_zhe_bajty(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    out = tmp_path / 'b.json'
    data = json.dumps({'apartment_rooms': [{'id': 'living', 'photo_ok': True}], 'variants': [{'room_id': 'living', 'items': [{'sku': {}}]}]}).encode()
    out.write_bytes(data)
    assert cv._foto_ok_po_predmetam(data, out) is data                               # уже верно — те же байты (sha повторов не сдвигается)
    plohie = b'{not json'
    assert cv._foto_ok_po_predmetam(plohie, out) == plohie                           # сбой правила версию не роняет
