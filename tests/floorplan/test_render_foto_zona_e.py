"""Z177 зона Е (c3): решение воркера по комнатам тура → сайт (`render_foto.zakaz_kadrov_ex`, `reporter`, `prichina`; сайт: `POST /api/trial/worker/foto-status`, `lib/trial/foto-actual.ts`).
Без сети, машины рендера и данных DEV (CI, job planner): подставной `render_tour`, подставной `post`.
  + `zakaz_kadrov_ex` возвращает {'ordered', 'rooms'}: заказанная комната — queued с её вариантами; камера — refused с кодом camera_*; нет ракурсов — refused no_cams; сбой службы — failed render_failed;
  + прежняя `zakaz_kadrov` даёт то же число, что раньше (обёртка);
  + отчёт сайту: тело {id, bundleSha = sha256 байтов версии, rooms[...]}; сбой отправки заказ не ломает; без `report` ничего не шлётся;
  + словарь причин: каждый код, что ставит воркер, есть в `rules/foto-prichiny.json` (его же читает сайт).
  − заказ ушёл, а сайт получил «готово» (готово определяет сайт); отчёт шлёт чужой id."""
import copy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import render_foto as RF  # noqa: E402

RULES = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'render-foto.json').read_text(encoding='utf-8'))
JID = 'J' * 22
PARA = [{'name': 'C1', 'x': 100, 'y': 150, 'rot': 90, 'fov': 70, 'pose': 3}, {'name': 'C2', 'x': 300, 'y': 150, 'rot': 270, 'fov': 70, 'pose': 3}]
DALEKO = {'role': 'шкаф', 'x': 380, 'y': 40, 'w': 40, 'd': 40, 'h': 200, 'rot': 0, 'sku': {'sid': 's2'}}
TESNO = {**DALEKO, 'x': 120, 'y': 150}


def _tur(**kw):
    """Гостиная 400×300 (всё в порядке) + спальня; `spalnya` — вариант спальни (items, cams)."""
    bed = {'id': 'opus-bed', 'room_id': 'bed', 'items': [copy.deepcopy(DALEKO)], 'cams': copy.deepcopy(PARA)}
    bed.update(kw.get('spalnya') or {})
    return {'room': {'w': 400, 'd': 300}, 'apartment_rooms': [{'id': 'living'}, {'id': 'bed'}],
            'variants': [{'id': 'opus-living', 'room_id': 'living', 'items': [copy.deepcopy(DALEKO)], 'cams': copy.deepcopy(PARA)}, bed]}


class _RT:
    def __init__(self, ok=True):
        self.ok, self.calls = ok, []

    def begin(self, jid, py, log=print):
        self.calls.append('begin')

    def publish(self, jid, data, tag, log=print):
        self.calls.append('publish')
        return self.ok


def _ex(data, rt=None, report=None, rules=None, tmp=None):
    return RF.zakaz_kadrov_ex(JID, data, rt or _RT(), 'py', rules or RULES, log=lambda *a: None, status_dir=tmp, report=report)


def test_reshenie_po_komnatam_zakazannye_queued_so_svoimi_variantami(tmp_path):
    out = _ex(_tur(), tmp=str(tmp_path))
    assert out['ordered'] == 2
    assert out['rooms'] == {'living': {'state': 'queued', 'code': '', 'variants': ['opus-living']}, 'bed': {'state': 'queued', 'code': '', 'variants': ['opus-bed']}}


def test_kamera_komnaty_refused_s_kodom_drugaya_komnata_zakazana(tmp_path):
    out = _ex(_tur(spalnya={'items': [copy.deepcopy(TESNO)]}), tmp=str(tmp_path))
    assert out['ordered'] == 1
    assert out['rooms']['living']['state'] == 'queued'
    bed = out['rooms']['bed']
    assert bed['state'] == 'refused' and bed['code'].startswith('camera_') and bed['variants'] == []
    assert RF.prichina(bed['code'])['code'] == bed['code'], 'код камеры есть в едином словаре'


def test_net_rakursov_refused_no_cams(monkeypatch, tmp_path):
    monkeypatch.setattr(RF, 'dopisat_rakursy', lambda data, log=print, **kw: (data, 1))      # ракурсы не досчитались
    out = _ex(_tur(spalnya={'cams': []}), tmp=str(tmp_path))
    assert out['rooms']['bed'] == {'state': 'refused', 'code': 'no_cams', 'variants': []}
    assert out['rooms']['living']['state'] == 'queued' and out['ordered'] == 2


def test_sluzhba_kadrov_ne_prinyala_zakaz_failed_render_failed(tmp_path):
    rt = _RT(ok=False)
    out = _ex(_tur(), rt=rt, tmp=str(tmp_path))
    assert out['ordered'] == 0 and rt.calls == ['begin', 'publish']
    assert {r['state'] for r in out['rooms'].values()} == {'failed'} and {r['code'] for r in out['rooms'].values()} == {'render_failed'}


def test_vykluchen_ili_net_modulya_pustoj_itog():
    assert RF.zakaz_kadrov_ex(JID, _tur(), None, 'py', RULES, log=lambda *a: None) == {'ordered': 0, 'rooms': {}}
    assert RF.zakaz_kadrov_ex(JID, _tur(), _RT(), 'py', {**RULES, 'enabled': 0}, log=lambda *a: None) == {'ordered': 0, 'rooms': {}}


def test_staraya_zakaz_kadrov_chislo_kak_ranshe(tmp_path):
    assert RF.zakaz_kadrov(JID, _tur(), _RT(), 'py', RULES, log=lambda *a: None, status_dir=str(tmp_path)) == 2


def test_otchyot_sajtu_telo_sha_bajtov_versii_bez_gotovo(monkeypatch, tmp_path):
    monkeypatch.setattr(RF, 'dopolnit_kadrami', lambda jid, prep, rooms, log=print, **kw: [rooms['living'].update(frame_keys=['k1'], reused=False), rooms['bed'].update(frame_keys=['k2'], reused=True)])
    data = json.dumps(_tur(), ensure_ascii=False).encode('utf-8')
    sent = []
    rep = RF.reporter(JID, data, lambda body: sent.append(body) or 200, cause='fon', log=lambda *a: None)
    out = _ex(_tur(), report=rep, tmp=str(tmp_path))
    assert out['ordered'] == 2 and len(sent) == 1
    b = sent[0]
    assert b['id'] == JID and b['bundleSha'] == hashlib.sha256(data).hexdigest() and b['cause'] == 'fon'
    by = {r['room']: r for r in b['rooms']}
    assert by['living'] == {'room': 'living', 'state': 'queued', 'variants': ['opus-living'], 'frameKeys': ['k1'], 'reused': False}
    assert by['bed']['reused'] is True
    assert all(r['state'] in ('queued', 'refused', 'failed') for r in b['rooms']), '«готово» воркер не шлёт: его определяет сайт'


def test_otchyot_ne_lomaet_zakaz_sboj_otpravki_stroka_v_zhurnal(tmp_path):
    logs = []

    def plokho(rooms):
        raise OSError('сети нет')
    out = RF.zakaz_kadrov_ex(JID, _tur(), _RT(), 'py', RULES, log=logs.append, status_dir=str(tmp_path), report=plokho)
    assert out['ordered'] == 2 and any('отчёт сайту' in x and 'не ушёл' in x for x in logs)


def test_bez_report_nichego_ne_shlyotsya_i_kesh_ne_schitaetsya(monkeypatch, tmp_path):
    monkeypatch.setattr(RF, 'frames_of', lambda *a, **k: (_ for _ in ()).throw(AssertionError('кэш считать не должны')))
    assert _ex(_tur(), tmp=str(tmp_path))['ordered'] == 2


def test_dopolnit_kadrami_otsev_snimka_i_kesh(monkeypatch):
    prep = {'variants': [{'id': 'a'}, {'id': 'b'}, {'id': 'c'}]}
    rooms = {'r1': {'state': 'queued', 'code': '', 'variants': ['a']}, 'r2': {'state': 'queued', 'code': '', 'variants': ['b']}, 'r3': {'state': 'queued', 'code': '', 'variants': ['c']}}
    monkeypatch.setattr(RF, 'frames_of', lambda data, name, log=print: ({'a': 'dga'}, {'b': 'снимок не принят: предмет без ключа каталога (серая коробка)', 'c': 'inputs_missing: x'}))
    monkeypatch.setattr(RF, 'ready_keys', lambda digs, results, jobs: {'a': 'KA'})
    monkeypatch.setattr(RF, 'key_of_digest', lambda d, jobs: 'KA')
    RF.dopolnit_kadrami(JID, prep, rooms, log=lambda *a: None, results='/x', jobs_path='/y')
    assert rooms['r1'] == {'state': 'queued', 'code': '', 'variants': ['a'], 'frame_keys': ['KA'], 'reused': True}
    assert (rooms['r2']['state'], rooms['r2']['code']) == ('refused', 'bad_item')
    assert (rooms['r3']['state'], rooms['r3']['code']) == ('refused', 'inputs_missing')


def test_dopolnit_kadrami_sboj_ne_govorit_gotovo(monkeypatch):
    rooms = {'r1': {'state': 'queued', 'code': '', 'variants': ['a']}}
    monkeypatch.setattr(RF, 'frames_of', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('нет службы')))
    logs = []
    RF.dopolnit_kadrami(JID, {}, rooms, log=logs.append)
    assert 'reused' not in rooms['r1'] and 'frame_keys' not in rooms['r1'] and any('не посчитан' in x for x in logs)


def test_slovar_prichin_kody_vorkera_est_i_nepoznyj_unknown():
    for c in ('camera_outside', 'camera_near_furniture', 'camera_view', 'no_cams', 'bad_item', 'inputs_missing', 'render_failed', 'no_model'):
        p = RF.prichina(c)
        assert p['code'] == c and p['ru'] and p['en'], c
    assert RF.prichina('что-то-новое')['code'] == 'unknown' and RF.prichina(None)['code'] == 'unknown'
