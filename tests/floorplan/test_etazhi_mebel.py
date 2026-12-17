"""«Подтвердить планировку» → мебель на пути Этажей (T-try-mebel-etazhi; владелец TG 2362, совет 101): воркер `TRIAL_READER=etazhi` против
поддельного прода и поддельных стадий из `test_worker.py` (тот же контракт ручек и командной строки; сети, агента и платного нет).

* подтверждение (`confirm`) → стадии гостиной и спален и ОДНА итоговая версия с мебелью; ход «N из M» — гостиная и спальни (`progress.json` → пульс);
* комнаты, что ждут проверки размера, обставляются «как есть» (`approx_consent`) — человек подтвердил план;
* контроли: без подтверждения (правка окон/комнат) — без мебели; `TRIAL_ETAZHI_FURNISH=0` — подтверждение как правка, версия та же байт в байт;
  пустое подтверждение при выключенной настройке — `no_match`; первый проход etazhi мебели не строит; фото тура на пути Этажей не греется."""
import json
from pathlib import Path

import pytest

from test_worker import JID, RID, _boxed, _edit, _edit_rebuild, mk, prod  # noqa: F401 — фикстуры prod/mk поддельного прода
import worker as wk


@pytest.fixture(autouse=True)
def _ochered_svobodna(monkeypatch):
    """Предохранитель лимита пути Этажей (`try_etazhi.queue_busy`: потолок суток + счётчик `limit-tekst`) — заглушкой «свободно», как в test_try_etazhi:
    в CI нет `~/.local/bin/limit-tekst` (пустой HOME), без заглушки воркер не берёт задание (`etazhi_queue_busy`, 6 красных 29.11). Сам предохранитель
    проверяет test_try_etazhi (test_queue_busy*, test_worker_program_and_busy_pause)."""
    import try_etazhi
    monkeypatch.setattr(try_etazhi, 'queue_busy', lambda base, now=None: None)


def _wd(tmp_path):
    return next((tmp_path / 'trial' / JID).glob('r1-*'))


def _rooms(bundle):
    return {r['id']: r['furniture_state'] for r in bundle['apartment_rooms']}


@pytest.fixture
def tur(monkeypatch):
    """Крючки фото тура включены (`TRIAL_TOUR_WARM=1`), модуль — подделка: что воркер позвал."""
    calls = []

    class RT:
        @staticmethod
        def begin(jid, py, log=None):
            calls.append(('begin', jid))

        @staticmethod
        def publish(jid, data, tag, log=None):
            calls.append(('publish', tag))
            return True                                                  # как у render_tour.publish: True — положено в очередь

        @staticmethod
        def finish(jid):
            calls.append(('finish', jid))

    monkeypatch.setenv('TRIAL_TOUR_WARM', '1')
    monkeypatch.setattr(wk.Worker, '_tour_mod', lambda self: RT)
    return calls


def test_confirm_etazhi_furnishes_living_and_bedrooms_one_version(prod, mk, tmp_path, tur):
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and prod.by('/api/trial/worker/rebuild/fail') == []
    assert len(prod.by('/api/trial/worker/rebuild/publish')) == 1 and len(prod.bundles) == 1
    data = prod.bundles[0]['data']
    assert data['cams'] is True and _rooms(data) == {'living': 'ready', 'kitchen-1': 'not_furnished', 'bedroom-1': 'ready', 'bedroom-2': 'ready'}
    assert (tmp_path / 'scenes' / JID / 'living-runs').read_text() == '1'
    prog = json.loads((_wd(tmp_path) / 'progress.json').read_text())
    assert prog == {'rooms': {'living': 'ready', 'bedroom-1': 'ready', 'bedroom-2': 'ready'}, 'done': 3, 'total': 3}
    beats = [h['progress'] for h in prod.by('/api/trial/worker/rebuild/heartbeat') if 'progress' in h]
    assert beats and all(b['total'] == 3 for b in beats)                 # «Расставляем мебель · N из 3» — серверу пульсом
    t = prod.by('/api/trial/worker/rebuild/publish')[0]['timings']
    assert {'living_s', 'bedrooms_s', 'publish_s'} <= set(t)            # минуты на задание — в замерах публикации
    assert tur == []                                                     # −контроль: стадии пустые (предметов в версии нет) — заказывать нечего, машину не будим


def test_confirm_etazhi_furnishes_rooms_awaiting_size_check(prod, mk, tmp_path):
    """Масштаб «не подтверждён», гостиная ждёт проверки размера: подтверждение плана = согласие «как есть» — гостиная обставлена."""
    res = _boxed()
    res['scale'] = {'status': 'not_verified'}
    res['panels'][0]['rooms'][0]['flags'] = ['dims_mismatch']
    _edit_rebuild(prod, [], confirm=True, result=res)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and _rooms(prod.bundles[0]['data'])['living'] == 'ready'
    r1 = json.loads((_wd(tmp_path) / 'result-consent.json').read_text())['panels'][0]['rooms'][0]
    assert 'approx_consent' in r1['flags']


def test_etazhi_edit_without_confirm_no_furniture(prod, mk, tmp_path):
    """−контроль: правка комнаты/окна без «Подтвердить» — одна версия «стены и проёмы», стадий мебели нет."""
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and len(prod.bundles) == 1
    assert not (tmp_path / 'scenes' / JID / 'living-runs').exists() and not (_wd(tmp_path) / 'bedrooms-parts.json').exists()
    assert 'ready' not in _rooms(prod.bundles[0]['data']).values()


def test_furnish_off_confirm_is_byte_same_as_edit(prod, mk, tmp_path):
    """`TRIAL_ETAZHI_FURNISH=0`: подтверждение с правкой = прежняя правка байт в байт (одна версия «стены и проёмы»), мебели нет."""
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    mk(reader='etazhi', furnish=False).loop(max_iter=1)
    _edit_rebuild(prod, [_edit('b2', 450, 300)], confirm=True, leaseToken='S' * 32)
    w = mk(reader='etazhi', furnish=False, etazhi_furnish=False)
    w.loop(max_iter=1)
    assert len(prod.bundles) == 2
    assert [b['sha'] for b in prod.bundles][0] == prod.bundles[1]['sha']
    assert not (tmp_path / 'scenes' / JID / 'living-runs').exists()


def test_furnish_off_empty_confirm_no_match(prod, mk, tmp_path):
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_furnish=False)
    w.loop(max_iter=1)
    assert [f['code'] for f in prod.by('/api/trial/worker/rebuild/fail')] == ['no_match'] and prod.bundles == []
    assert not (tmp_path / 'scenes' / JID / 'living-runs').exists()


_S_PREDMETAMI = {'apartment_rooms': [{'id': 'living'}, {'id': 'bedroom-1'}],
                 'variants': [{'id': 'opus-living', 'room_id': 'living', 'items': [{'role': 'диван', 'sku': {'sid': 's1'}}]},
                              {'id': 'opus-bedroom-1', 'room_id': 'bedroom-1', 'items': []}]}


def test_rasstavil_zakaz_kadrov_est_vo_vseh_vetkah(prod, mk, tur, monkeypatch):
    """Владелец 18.12 (TG 7276/7281): расстановка принята → заказ фото комнат ушёл САМ, одной общей функцией; −контроли: без предметов, правило 0, крючки выкл."""
    w = mk(reader='etazhi', furnish=False)
    data = json.dumps(_S_PREDMETAMI).encode()
    assert w.tour_foto(JID, data, 'v2') == 1 and tur == [('begin', JID), ('publish', 'etazhi')]      # комнат с предметами 1 (спальня пуста)
    tur.clear()
    assert w.tour_foto(JID, json.dumps({'apartment_rooms': [{'id': 'living'}], 'variants': []}).encode(), 'v1') == 0 and tur == []
    import render_foto
    with monkeypatch.context() as m:
        m.setattr(render_foto, 'rules', lambda *a, **k: {**render_foto.DEFAULTS, 'posle_rasstanovki': 0})
        assert w.tour_foto(JID, data, 'v2') == 0 and tur == []           # выключатель rules/render-foto.json → posle_rasstanovki=0


def test_zakaz_kadrov_krjuchki_vykl_po_umolchaniyu(prod, mk, monkeypatch):
    monkeypatch.delenv('TRIAL_TOUR_WARM', raising=False)
    w = mk(reader='etazhi', furnish=False)
    assert w.tour_foto(JID, json.dumps(_S_PREDMETAMI).encode(), 'v2') == 0      # TRIAL_TOUR_WARM не 1 — модуль не загружается, машину не включаем


def test_etazhi_edit_posle_versii_s_mebelyu_zovet_tour_foto(prod, mk, monkeypatch):
    """Проводка: принятая версия на пути Этажей доходит до `Worker.tour_foto` (раньше `_tour` возвращал None — фото не заказывались никогда)."""
    seen = []
    monkeypatch.setattr(wk.Worker, 'tour_foto', lambda self, jid, data, tag: seen.append((jid, tag, json.loads(data).get('cams'))) or 0)
    _edit_rebuild(prod, [], confirm=True)
    mk(reader='etazhi', furnish=False).loop(max_iter=1)
    assert seen and all(j == JID for j, _t, _c in seen) and seen[-1][2] is True      # версия с мебелью (cams) принята → заказ кадров запрошен


def test_legacy_edit_still_warms_tour(prod, mk, tur):
    """+контроль крючков: старый путь — как был (машина фото греется на пересборку)."""
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    w = mk(furnish=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and ('begin', JID) in tur and ('finish', JID) in tur


def _box(i, kind, name, x, y, w, d, flags=()):
    return {'id': i, 'kind': kind, 'name': name, 'flags': list(flags), 'areaM2': round(w * d / 1e4, 2),
            'bbox': {'x': x, 'y': y, 'w': w, 'd': d}, 'contour': [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]}


def _flat(okna=True):
    """Квартира Этажей после kod-d: гостиная — самая большая «Комната 1»; прочие жилые — «Комната N», kind other (совет 104 § 3)."""
    rooms = [_box('p0-r0', 'living', 'Комната 1', 0, 0, 500, 400), _box('p0-r1', 'other', 'Комната 2', 500, 0, 350, 300),
             _box('p0-r2', 'other', 'Комната 3', 850, 0, 260, 260),                   # 6,76 м² < 7 — не спальня
             _box('p0-r3', 'other', 'Помещение 4', 0, 400, 300, 300),                  # нейтральное имя kod-d, 9 м², окно — спальня (имя не решает)
             _box('p0-r4', 'other', 'Комната 5', 300, 400, 300, 300, ['outdoor']),     # балкон
             _box('p0-r5', 'other', 'Комната 6', 600, 400, 300, 300),                  # без окна
             _box('p0-r6', 'kitchen', 'Кухня', 900, 400, 300, 300), _box('p0-r7', 'other', 'Гардероб', 1200, 0, 300, 300),
             _box('p0-r8', 'other', '', 1200, 300, 300, 300)]                          # безымянная, с окном
    ops = [{'kind': 'window', 'c': [250, 0], 'widthCm': 120}, {'kind': 'window', 'c': [675, 0], 'widthCm': 120},
           {'kind': 'window', 'c': [980, 0], 'widthCm': 90}, {'kind': 'window', 'c': [150, 700], 'widthCm': 90},
           {'kind': 'window', 'c': [450, 700], 'widthCm': 90}, {'kind': 'window', 'c': [1500, 450], 'widthCm': 90},
           {'kind': 'door', 'c': [750, 400], 'widthCm': 80}]
    return {'version': 1, 'units': 'cm', 'fake': True, 'scale': {'status': 'verified'},
            'panels': [{'id': 'p0', 'rooms': rooms, 'openings': ops if okna else []}]}


def test_spalni_rule_living_candidates_with_window_and_7m2():
    """Совет 104 § 3: спальня для мебели — жилая-кандидат (нейтральное имя: «Комната N», «Помещение N», безымянная), не балкон, ≥ 7 м², с окном
    (окна известны); имя не меняется. −контроль: < 7 м², балкон, без окна, кухня, гардероб — не спальни."""
    import etazhi_edit as EE
    res = _flat()
    got = EE.spalni(res)
    assert [g[1] for g in got] == ['p0-r1', 'p0-r3', 'p0-r8']
    rooms = {r['id']: r for r in res['panels'][0]['rooms']}
    assert rooms['p0-r1']['kind'] == 'bedroom' and rooms['p0-r1']['name'] == 'Комната 2' and 'bedroom_assigned' in rooms['p0-r1']['flags']
    assert all(rooms[i]['kind'] != 'bedroom' and 'bedroom_assigned' not in rooms[i]['flags']
               for i in ('p0-r2', 'p0-r4', 'p0-r5', 'p0-r6', 'p0-r7'))
    assert rooms['p0-r0']['kind'] == 'living'
    # окна не распознаны — условие окна не проверяется (+контроль): «Комната 6» без окна тоже спальня
    assert [g[1] for g in EE.spalni(_flat(okna=False))] == ['p0-r1', 'p0-r3', 'p0-r5', 'p0-r8']
    assert EE.SPALNI['spalnya_min_m2'] == 7.0 and all(len(EE.SPALNI['_' + k]) > 40 for k in ('spalnya_min_m2', 'imya', 'okno_cm'))
    assert 'ne_zhilaya_imya' not in EE.SPALNI                                       # имя спальню не решает (директор router 30.11)


def test_spalni_one_room_flat_and_no_living_zero():
    """Однушка (жилая — одна гостиная) — 0 спален; панель без гостиной — 0 (правило не придумывает гостиную)."""
    import etazhi_edit as EE
    one = _flat()
    one['panels'][0]['rooms'] = [r for r in one['panels'][0]['rooms'] if r['id'] in ('p0-r0', 'p0-r6', 'p0-r7')]
    assert EE.spalni(one) == []
    nol = _flat()
    nol['panels'][0]['rooms'][0]['kind'] = 'other'
    assert EE.spalni(nol) == []


def test_confirm_etazhi_assigns_bedrooms_and_furnishes_them(prod, mk, tmp_path):
    """Подтверждение на пути Этажей: «Комната N» → спальня для мебели (`result-spalni.json`, канон не тронут), спальни обставлены,
    имя не меняется; без подтверждения правило не действует (−контроль). Итог `trial.furniture_outcome` — тест сборщика и `test_furniture_summary_states`."""
    res = _boxed()
    for r, nm in zip(res['panels'][0]['rooms'][2:], ('Комната 3', 'Комната 4')):
        r.update(kind='other', name=nm)
    _edit_rebuild(prod, [], confirm=True, result=res)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    data = prod.bundles[0]['data']
    beds = [r for r in data['apartment_rooms'] if r['kind'] == 'bedroom']
    assert len(beds) == 2 and all(r['furniture_state'] == 'ready' for r in beds)
    sp = json.loads((_wd(tmp_path) / 'result-spalni.json').read_text())['panels'][0]['rooms']
    assert [r['id'] for r in sp if 'bedroom_assigned' in r['flags']] == ['b1', 'b2']
    assert [r['name'] for r in sp][2:] == ['Комната 3', 'Комната 4']               # имя на странице — как было
    assert all(r['kind'] == 'other' for r in res['panels'][0]['rooms'][2:])       # канон задания не тронут
    _edit_rebuild(prod, [_edit('r1', 450, 300)], result=res, leaseToken='S' * 32)
    mk(reader='etazhi', furnish=False).loop(max_iter=1)
    assert [r['kind'] for r in prod.bundles[1]['data']['apartment_rooms']].count('bedroom') == 0


def test_furniture_summary_states():
    """`trial.furniture_outcome`: none — подтвердили, а ни одна цель не встала (строка «Мебель не получилось расставить»), с причинами."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'scout'))
    from trial_bundle import furniture_summary as fs
    L = {'id': 'living', 'kind': 'living', 'furniture_state': 'refused', 'furniture_outcome': 'no_space', 'furniture_code': 'no_space'}
    B = {'id': 'bedroom-1', 'kind': 'bedroom', 'furniture_state': 'refused', 'furniture_outcome': 'no_products', 'furniture_code': 'no_products'}
    K = {'id': 'kitchen-1', 'kind': 'kitchen', 'furniture_state': 'not_furnished'}
    O = {'id': 'living-2', 'kind': 'living', 'furniture_state': 'not_furnished', 'outdoor': True}
    got = fs([L, B, K, O])
    assert got['state'] == 'none' and got['total'] == 2 and got['ready'] == 0
    assert got['refused'] == [{'room': 'living', 'kind': 'living', 'outcome': 'no_space', 'code': 'no_space'},
                              {'room': 'bedroom-1', 'kind': 'bedroom', 'outcome': 'no_products', 'code': 'no_products'}]
    assert fs([{**L, 'furniture_state': 'ready'}, B])['state'] == 'partial'
    assert fs([{**L, 'furniture_state': 'pending'}, B])['state'] == 'pending'
    assert fs([K])['state'] == 'no_rooms'


def test_cfg_etazhi_furnish_env():
    base = {'TRIAL_READER': 'etazhi'}
    c = wk.Cfg.from_env(base)
    assert c.etazhi_furnish is True and c.furnish is False            # первый проход — только стены, подтверждение — с мебелью
    assert wk.Cfg.from_env({**base, 'TRIAL_ETAZHI_FURNISH': '0'}).etazhi_furnish is False
    assert wk.Cfg.from_env({**base, 'TRIAL_ETAZHI_FURNISH': '1'}).etazhi_furnish is True
    assert wk.Cfg.from_env({}).furnish is True                         # старый путь не меняется


# ── спальни уже в ПЕРВОМ результате (дефект на живом 29.11: до «Подтвердить» спальни листа без надписей — «Эту комнату не обставляем») ──

def _list_bez_nadpisej():
    from pathlib import Path
    fx = json.loads((Path(__file__).resolve().parents[1] / 'fixtures' / 'etazhi-spalni-list-bez-nadpisej.json').read_text(encoding='utf-8'))
    return fx, {'panels': [json.loads(json.dumps(fx['panel']))]}


def test_spalni_list_bez_nadpisej_kak_v_tablice():
    """Лист без надписей: правило даёт спальнями ровно те комнаты, что таблица комнат (11,4 и 13,3 м²); «Комната 5» 16,75 м² без окна у стены,
    «Комната 3» 2,6 м², балкон, кухня, санузлы — нет. −контроль: в первом результате задания все они были kind other (спален 0)."""
    import etazhi_edit as EE
    fx, res = _list_bez_nadpisej()
    assert [r for r in res['panels'][0]['rooms'] if r['kind'] == 'bedroom'] == []
    got = EE.spalni(res)
    assert sorted(a for _p, _i, _n, a in got) == fx['spalni_po_tablice_m2'] == [11.4, 13.3]
    assert all(r['name'].startswith('Комната') for r in res['panels'][0]['rooms'] if r['kind'] == 'bedroom')    # имя не меняется


def test_pervyj_rezultat_etazhej_uzhe_so_spalnyami(tmp_path, monkeypatch):
    """Проход задания Этажей (`try_etazhi.run_job`, агент подменён): result.json — сразу со спальнями по тому же правилу, а не только после
    «Подтвердить» (тогда тур до подтверждения писал у спален «не обставляем»). Комнаты и проёмы — с листа без надписей."""
    import copy

    import test_try_etazhi as T
    import try_etazhi as te
    from PIL import Image
    import importlib
    import sys
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    # `run_job` делает `import pipeline`: одноимённый модуль есть и в tools/scout (ему нужен sets.json DEV). Соседний test_try_etazhi кладёт
    # tools/scout в начало пути — без этого тест краснел только в общем прогоне с ним; берём модуль Этажей явно (в CI файлы идут отдельно)
    fp = str(Path(te.__file__).resolve().parent)
    monkeypatch.syspath_prepend(fp)
    if str(Path(getattr(sys.modules.get('pipeline'), '__file__', '') or '').resolve().parent) != fp:
        monkeypatch.delitem(sys.modules, 'pipeline', raising=False)
        importlib.import_module('pipeline')
    fx, _ = _list_bez_nadpisej()
    orig = te.to_result

    def to_result(ctx, col, status):
        r = orig(ctx, col, status)
        r['panels'] = [dict(r['panels'][0], rooms=copy.deepcopy(fx['panel']['rooms']), openings=copy.deepcopy(fx['panel']['openings']))]
        return r
    monkeypatch.setattr(te, 'to_result', to_result)
    sheet = tmp_path / 'in.png'
    Image.new('RGB', (400, 300), 'white').save(sheet)
    a = T.job_args(tmp_path, sheet)
    assert te.run_job(a, T.fake_chain(tmp_path)) == 0
    res = json.loads((tmp_path / 'wd' / 'result.json').read_text(encoding='utf-8'))
    beds = sorted(r['areaM2'] for r in res['panels'][0]['rooms'] if r['kind'] == 'bedroom')
    assert beds == fx['spalni_po_tablice_m2']
    assert all('bedroom_assigned' in r['flags'] for r in res['panels'][0]['rooms'] if r['kind'] == 'bedroom')


# ── имя спальню не решает (директор router 30.11): правила имён переименуют «Комната N → Помещение N» — спальни должны остаться ──────────────

def _pereim(res, slovo):
    """нейтральные имена «Комната N» / «Помещение N» → «<slovo> N» (как снимок правил имён router-1); прочие имена не трогаем"""
    import re
    for p in res['panels']:
        for r in p['rooms']:
            r['name'] = re.sub(r'^(Комната|Помещение)(\s+\d+)?$', lambda m: slovo + (m.group(2) or ''), r['name'])
    return res


@pytest.mark.parametrize('slovo', ['Комната', 'Помещение'])
def test_spalni_ne_zavisyat_ot_nejtralnogo_imeni(slovo):
    """«Комната 2» и «Помещение 2» дают спальню одинаково: синтетика (те же id) и лист без надписей — спальни 11,4 и 13,3, а кухня, санузлы,
    балкон («Помещение 1 вне квартиры» — флаг outdoor), «Комната/Помещение 3» 2,6 м² и 5 (16,75 м² без окна) — нет.
    −контроль (прошлый код с запретом «помещени»): при slovo = «Помещение» спален 0 — переименование сняло бы их."""
    import etazhi_edit as EE
    assert [g[1] for g in EE.spalni(_pereim(_flat(), slovo))] == ['p0-r1', 'p0-r3', 'p0-r8']
    fx, res = _list_bez_nadpisej()
    res = _pereim(res, slovo)
    balk = next(r for r in res['panels'][0]['rooms'] if 'outdoor' in r['flags'])
    balk['name'] = 'Помещение 1'                                                     # вне квартиры — как строка таблицы «Помещение 1 вне квартиры»
    got = EE.spalni(res)
    assert sorted(a for _p, _i, _n, a in got) == fx['spalni_po_tablice_m2'] == [11.4, 13.3]
    kinds = {r['name']: r['kind'] for r in res['panels'][0]['rooms']}
    assert kinds['Кухня'] == 'kitchen' and kinds['Ванная'] == 'bathroom' and kinds['Туалет'] == 'bathroom' and kinds['Помещение 1'] == 'other'
    assert kinds[slovo + ' 3'] == 'other' and kinds[slovo + ' 5'] == 'other'
    assert all(r['name'].startswith(slovo) for r in res['panels'][0]['rooms'] if r['kind'] == 'bedroom')    # имя не меняется
