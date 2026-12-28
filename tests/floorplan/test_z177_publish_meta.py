"""Z177 Д1 шаг 4: публикация версии несёт `cause` и `affectedRooms` (`conveyor.EditRebuild.publish_extra`), ход комнат считает `affected_rooms.page_rooms`."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'scout')]
import conveyor  # noqa: E402


def _cur():
    return {'apartment_rooms': [{'id': 'bedroom-1', 'kind': 'bedroom'}],
            'trial': {'panels': [{'id': 'p1', 'rooms': [{'id': 'living', 'src_id': 'r1', 'kind': 'living'},
                                                        {'id': 'bedroom-1', 'src_id': 'r2', 'kind': 'bedroom'},
                                                        {'id': 'hall', 'src_id': 'r3', 'kind': 'hall'}]}]}}


def test_publish_extra_pravka_komnat_i_hod():
    """Правка комнаты → cause edit_room и id страницы; комнаты хода (мебель) добавляются; нет версии — без affectedRooms."""
    edit = ({'kind': 'bedroom', 'name': 'Спальня'}, 'p1', 'r2')
    cls = type('T', (conveyor.EditRebuild,), {'__init__': lambda s: None})   # без __init__: нужны только поля, что читает publish_extra
    t = cls()
    t.cur, t.applied, t.applied_ops, t.result, t.confirm, t.prog, t.log = _cur(), [edit], [], {'panels': []}, False, {'living': 'queued'}, lambda *_: None
    got = t.publish_extra()
    assert got['cause'] == 'edit_room'
    assert got['affectedRooms'] == ['bedroom-1', 'living']
    t.cur = None
    assert t.publish_extra()['cause'] == 'edit_room' and 'affectedRooms' not in t.publish_extra()


def test_publish_extra_bez_pravok_recompute():
    cls = type('T', (conveyor.EditRebuild,), {'__init__': lambda s: None})
    t = cls()
    t.cur, t.applied, t.applied_ops, t.result, t.confirm, t.prog, t.log = _cur(), [], [], {'panels': []}, True, None, lambda *_: None
    assert t.publish_extra() == {'cause': 'recompute', 'affectedRooms': []}


def test_publish_extra_sboj_ne_roniaet(monkeypatch):
    import affected_rooms as AR
    monkeypatch.setattr(AR, 'affected', lambda *a, **k: (_ for _ in ()).throw(ValueError('x')))
    cls = type('T', (conveyor.EditRebuild,), {'__init__': lambda s: None})
    t = cls()
    t.cur, t.applied, t.applied_ops, t.result, t.confirm, t.prog = _cur(), [], [], {}, False, None
    logs = []
    t.log = logs.append
    assert t.publish_extra() == {} and logs
