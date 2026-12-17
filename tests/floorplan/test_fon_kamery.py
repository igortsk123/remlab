"""Z30 Ф2б — «Подтвердить» с правками считает ракурсы только правленых комнат (`etazhi/rules/fon-try.json → kamery_iz_proshloj`, план fon-try-07).

Воркер берёт у сервера версию страницы, от которой идёт пересборка (`GET rebuild/<id>/base` под арендой), и отдаёт её сборщику мебели (`opus_mebel_tur --old`);
сборщик переносит пары ракурсов комнат с тем же ключом входов (`trial_bundle.reuse_cams`), считает только остальные. Любой сбой скачивания — считаем всё, как раньше.

* выключатель выкл / нет режима 2 — основу не качаем; вкл — файл в папке пересборки; 409/410/сеть/слишком большая — None, пересборка идёт;
* конвейер: `--old` у команды сборщика мебели есть, пока основа есть и ракурсы нужны; без основы или без ракурсов (`--no-cams`) — нет;
* сборщик: `--old` читается и доходит до `add_cams(old=…)`; нет файла — `None`, считаем всё;
* поставляемый выключатель — выкл."""
import json
import sys
from pathlib import Path

import pytest

from test_worker import JID, mk, prod  # noqa: F401 — фикстуры поддельного прода
from test_fon_try import LEASE, _cv
import worker as wk

RID = 'R' * 22
RLEASE = {'id': RID, 'attempt': 2, 'leaseToken': 'M' * 32}
BASE = json.dumps({'variants': [{'id': 'opus-living', 'cams_key': 'k', 'cams': [{}, {}]}]}).encode()


def _w(prod, mk, **over):
    prod.lease = dict(RLEASE)
    return mk(reader='etazhi', furnish=False, etazhi_nejroset=True, fon_kamery=True, **over)


def test_base_bundle_downloads_under_lease(prod, mk, tmp_path):
    prod.base = BASE
    got = _w(prod, mk).base_bundle(JID, RID, dict(RLEASE), tmp_path)
    assert got == tmp_path / 'bundle-base.json' and got.read_bytes() == BASE
    hdr = [h for p, _b, h in prod.reqs if p == f'/api/trial/worker/rebuild/{RID}/base'][0]
    assert hdr['X-Trial-Attempt'] == '2' and hdr['X-Trial-Lease'] == 'M' * 32


def test_base_bundle_needs_switch_and_mode2(prod, mk, tmp_path):
    prod.base = BASE
    prod.lease = dict(RLEASE)
    for over in ({'fon_kamery': False}, {'etazhi_nejroset': False}, {'etazhi_furnish': False}):
        kw = dict(reader='etazhi', furnish=False, etazhi_nejroset=True, fon_kamery=True)
        kw.update(over)
        assert mk(**kw).base_bundle(JID, RID, dict(RLEASE), tmp_path) is None, over
    assert not [p for p, _b, _h in prod.reqs if p.endswith('/base')]                      # выкл — на сервер даже не ходили


@pytest.mark.parametrize('why', ['lease', 'gone', 'big'])
def test_base_bundle_failures_mean_compute_everything(prod, mk, tmp_path, monkeypatch, why):
    w = _w(prod, mk)
    if why == 'lease':
        prod.base = BASE
        lease = {**RLEASE, 'leaseToken': 'X' * 32}                                           # чужая аренда → 409
    elif why == 'gone':
        prod.base = None                                                                     # файла версии нет → 410
        lease = dict(RLEASE)
    else:
        prod.base = BASE
        monkeypatch.setattr(wk, 'BASE_MAX', 5)                                               # больше потолка
        lease = dict(RLEASE)
    assert w.base_bundle(JID, RID, lease, tmp_path) is None


def test_conveyor_passes_old_to_furniture_builder(prod, mk, tmp_path):
    w, cv, plan = _cv(prod, mk, tmp_path)
    cv.opus_plan = plan
    argv = lambda: json.loads(Path(cv.wd / f'bundle-{cv.n}-t.json').read_text())['opus']['argv']   # noqa: E731
    cv.build('t')
    assert '--old' not in argv()                                                             # основы нет — как было
    old = tmp_path / 'bundle-base.json'
    old.write_bytes(BASE)
    cv.opus_old = old
    cv.build('t')
    a = argv()
    assert a[a.index('--old') + 1] == str(old)
    cv.build('t', cams=False)
    assert '--old' not in argv() and '--no-cams' in argv()                                   # ракурсы не нужны — основа тоже


def test_builder_reads_old_and_hands_it_to_add_cams(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'scout'))
    import opus_mebel_tur as T
    import trial_bundle as TB
    res, plan, old, out = (tmp_path / n for n in ('r.json', 'p.json', 'old.json', 'out.json'))
    res.write_text('{}')
    plan.write_text('{}')
    old.write_text(BASE.decode())
    seen = []
    monkeypatch.setattr(T, 'build', lambda *a, **k: ({}, {}))
    monkeypatch.setattr(T, 'save', lambda data, o, cams=True, old=None: seen.append((o, cams, old)))
    assert T.main(['J' * 22, str(res), str(plan), '--out', str(out), '--old', str(old)]) == 0
    assert seen[-1][2] == json.loads(BASE) and seen[-1][1] is True
    assert T.main(['J' * 22, str(res), str(plan), '--out', str(out), '--old', str(tmp_path / 'нет.json')]) == 0
    assert seen[-1][2] is None                                                               # нет файла — считаем всё
    assert T.main(['J' * 22, str(res), str(plan), '--out', str(out)]) == 0
    assert seen[-1][2] is None
    got = []
    monkeypatch.undo()
    monkeypatch.setattr(TB, 'add_cams', lambda path, tokens, runner=None, old=None: got.append(old) or '')
    T.save({'variants': [], 'room': {}}, str(out), True, {'variants': []})
    assert got == [{'variants': []}]                                                         # `save` отдаёт её `add_cams`


def test_unchanged_rooms_keep_cams_changed_room_recomputed(tmp_path):
    """Посылка Ф2б на настоящем листе (две спальни, гостиная, кухня): передвинули одну кровать — у остальных вариантов ключ входов тот же, пары ракурсов переносятся."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'scout'))
    import copy

    import opus_mebel_tur as T
    import trial_bundle as TB
    from test_opus_bez_povtorov import tov
    fx = Path(__file__).resolve().parents[1] / 'fixtures'
    res = json.loads((fx / 'opus-pustye-komnaty-result.json').read_text(encoding='utf-8'))
    plan = json.loads((fx / 'opus-pustye-komnaty-plan.json').read_text(encoding='utf-8'))
    cat = {'кровать': [tov('bed1', 200, 160)], 'шкаф': [tov('wardrobe', 120, 55)], 'диван': [tov('sofa', 200, 90)], 'тв-тумба': [tov('tv', 140, 45)],
           'тумба прикроватная': [tov('nt', 45, 40)], 'стол обеденный': [tov('tbl', 80, 60)], 'стул': [tov('chair', 45, 45)]}

    def built(name, pl):
        data, _st = T.build('PustyeKomnaty0000000000', res, pl, catalog=cat)
        p = tmp_path / name
        TB.write_atomic(str(p), data)
        return p

    p1 = built('v1.json', plan)
    TB.reuse_cams(str(p1), None, 'fit')                                 # ключи входов всем вариантам (как делает каждая сборка)
    old = json.loads(p1.read_text(encoding='utf-8'))
    for v in old['variants']:
        v['cams'] = [{'x': 1}, {'x': 2}]                                # «посчитанные» пары прежней версии
    plan2 = copy.deepcopy(plan)
    bed = next(f for f in plan2['levels'][0]['furniture'] if f['type'] == 'кровать')
    bed['center'][0] += 0.3                                             # правка: кровать одной спальни сдвинули
    p2 = built('v2.json', plan2)
    got = TB.reuse_cams(str(p2), old, 'fit')
    new = json.loads(p2.read_text(encoding='utf-8'))
    ids = {v['id'] for v in new['variants']}
    items = lambda d: {v['id']: json.dumps(v['items'], sort_keys=True) for v in d['variants']}   # noqa: E731
    changed = {i for i, t in items(new).items() if t != items(old)[i]}
    assert len(ids) >= 3 and len(changed) == 1, (ids, changed)          # правлена одна комната
    assert got == ids - changed                                         # ракурсы остальных перенесены, считается одна


def test_switch_ships_off():
    shipped = json.loads(wk.FON_RULES.read_text(encoding='utf-8'))
    assert shipped['kamery_iz_proshloj'] is False
    assert wk.Cfg.from_env({'TRIAL_READER': 'etazhi'}).fon_kamery is False
