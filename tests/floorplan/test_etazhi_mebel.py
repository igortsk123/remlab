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
for _v in _S_PREDMETAMI['variants']:       # пара ракурсов в данных (Z87): без неё заказ фото не уходит
    _v['cams'] = [{'name': 'C1'}, {'name': 'C2'}]


def test_rasstavil_zakaz_kadrov_est_vo_vseh_vetkah(prod, mk, tur, monkeypatch):
    """Владелец 18.12 (TG 7276/7281): расстановка принята → заказ фото комнат ушёл САМ, одной общей функцией; −контроли: без предметов, правило 0, крючки выкл."""
    w = mk(reader='etazhi', furnish=False)
    w.postavil.update({JID: False, 'other-job': False, 'job-enabled0': False})      # задания человека (byMachine=false)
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


def test_foto_ne_zakazano_stroka_raz_na_tur(prod, mk, tur, monkeypatch, capsys):
    """18.12: при выключенном автофото 92 тура прошли без единой строки. Теперь пропуск — одна строка «автофото не заказано: причина» на тур; −контроль: заказ ушёл — строки нет."""
    import render_foto
    w = mk(reader='etazhi', furnish=False)
    w.postavil.update({JID: False, 'other-job': False, 'job-enabled0': False})      # задания человека (byMachine=false)
    data = json.dumps(_S_PREDMETAMI).encode()
    assert w.tour_foto(JID, data, 'v2') == 1
    assert 'автофото не заказано' not in capsys.readouterr().out                    # заказ ушёл — пропуска нет

    with monkeypatch.context() as m:
        m.setattr(render_foto, 'rules', lambda *a, **k: {**render_foto.DEFAULTS, 'posle_rasstanovki': 0})
        assert w.tour_foto(JID, data, 'v1') == 0 and w.tour_foto(JID, data, 'v2') == 0     # два вызова на одном туре → одна строка
        assert w.tour_foto('other-job', data, 'v2') == 0                                   # другой тур → своя строка
    out = capsys.readouterr().out.splitlines()
    assert [x.split(' ', 2)[2] for x in out if 'автофото не заказано' in x] == [
        f'{JID}: автофото не заказано: posle_rasstanovki=0 в rules/render-foto.json',
        'other-job: автофото не заказано: posle_rasstanovki=0 в rules/render-foto.json']

    with monkeypatch.context() as m:
        m.setattr(render_foto, 'rules', lambda *a, **k: {**render_foto.DEFAULTS, 'posle_rasstanovki': 1, 'enabled': 0})
        assert w.tour_foto('job-enabled0', data, 'v2') == 0
    assert 'job-enabled0: автофото не заказано: enabled=0 в rules/render-foto.json' in capsys.readouterr().out


def test_foto_ne_zakazano_krjuchki_vykl(prod, mk, monkeypatch, capsys):
    """Боевой случай 18.12: `TRIAL_TOUR_WARM=0` — модуль не грузится, в журнале причина (раз на тур)."""
    monkeypatch.setenv('TRIAL_TOUR_WARM', '0')
    w = mk(reader='etazhi', furnish=False)
    data = json.dumps(_S_PREDMETAMI).encode()
    assert w.tour_foto(JID, data, 'v1') == 0 and w.tour_foto(JID, data, 'v2') == 0
    stroki = [x for x in capsys.readouterr().out.splitlines() if 'автофото не заказано' in x]
    assert len(stroki) == 1 and stroki[0].endswith(f'{JID}: автофото не заказано: TRIAL_TOUR_WARM≠1 у службы воркера (крючки фото тура выключены)')


def test_avtofoto_tolko_u_zadanij_cheloveka(prod, mk, tur, capsys):
    """Владелец TG 8095 (❓152): автофото ВКЛЮЧЕНО, но только у заданий, запущенных человеком; сотня, замерщик, тесты (ключ нашей машины) — без фото.
    Человек (`byMachine=false`) → заказ ушёл; наша машина (`true`) и «не знаем» (нет поля в claim — старый сервер) → заказа нет, в журнале причина, машина не будится."""
    w = mk(reader='etazhi', furnish=False)
    data = json.dumps(_S_PREDMETAMI).encode()
    w.postavil.update({'job-human': False, 'job-sotnya': True})
    assert w.tour_foto('job-human', data, 'v2') == 1 and tur == [('begin', 'job-human'), ('publish', 'etazhi')]
    tur.clear()
    assert w.tour_foto('job-sotnya', data, 'v2') == 0 and w.tour_foto('job-sotnya', data, 'v3') == 0 and tur == []
    assert w.tour_foto('job-neznau', data, 'v2') == 0 and tur == []
    out = [x.split(' ', 2)[2] for x in capsys.readouterr().out.splitlines() if 'автофото не заказано' in x]
    assert out == ['job-sotnya: автофото не заказано: задание поставила наша машина (сотня, замерщик, тесты), автофото — только у заданий человека',
                   'job-neznau: автофото не заказано: не известно, кто поставил задание (в claim нет byMachine), автофото — только у заданий человека']


def test_claim_zapominaet_kto_postavil_zadanie(prod, mk):
    """`byMachine` из claim задания и пересборки доходит до `Worker.postavil`; без поля — записи нет (фото не заказывается)."""
    prod.add_job(byMachine=True)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.postavil == {JID: True}
    w2 = mk(reader='etazhi', furnish=False)
    w2.zapomnit_postavil('jb', {'byMachine': False})
    w2.zapomnit_postavil('jc', {})
    w2.zapomnit_postavil('jd', {'byMachine': 'false'})
    assert w2.postavil == {'jb': False}


def test_pereborka_cheloveka_i_mashiny_do_tour_foto(prod, mk, tur, monkeypatch):
    """Сквозь настоящий claim пересборки: подтверждение мебели у задания человека — заказ кадров уходит, у задания нашей машины — нет."""
    import render_foto
    zakazy = []
    monkeypatch.setattr(render_foto, 'zakaz_kadrov', lambda jid, *a, **k: zakazy.append(jid) or 1)
    _edit_rebuild(prod, [], confirm=True, byMachine=False)
    mk(reader='etazhi', furnish=False).loop(max_iter=1)
    assert zakazy and set(zakazy) == {JID}, zakazy             # человек: заказ ушёл
    zakazy.clear()
    _edit_rebuild(prod, [], confirm=True, byMachine=True, leaseToken='S' * 32)
    mk(reader='etazhi', furnish=False).loop(max_iter=1)
    assert zakazy == []                                         # наша машина: версия с мебелью принята, заказа нет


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


def test_kod_ne_naznachaet_tip_komnaty_17_12():
    """Владелец 17.12 (TG 7381/7391): тип комнаты — только из ответа нейросети. Комнаты «Комната N» (kind other) спальней не становятся ни по площади,
    ни по окну; гостиная не назначается самой большой; лестница в комнате флага не ставит. −контроль: явная «Спальня» и «Гостиная» из имени нейросети — как были."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools' / 'floorplan' / 'etazhi'))
    import plan_to_result as PTR
    lv = {'id': 'L1', 'walls': [], 'openings': [{'kind': 'window', 'from': [0.5, 0], 'to': [1.7, 0]}],
          'rooms': [{'id': 'a', 'name': 'Комната 1', 'polygon': [[6.6, 0], [10.75, 0], [10.75, 2.85], [6.6, 2.85]]},
                    {'id': 'b', 'name': 'Комната 2', 'polygon': [[0, 0], [6.6, 0], [6.6, 2.85], [0, 2.85]]},
                    {'id': 'c', 'name': 'Спальня', 'polygon': [[0, 2.85], [3, 2.85], [3, 5], [0, 5]]}],
          'stairs': [{'id': 'st2', 'from': [6.95, 2.65], 'to': [6.95, 0.95], 'width': 0.65, 'steps': 6}]}
    notes = []
    got = PTR.convert_level(lv, 100.0, 0, notes)
    kinds = {r['name']: r['kind'] for r in got['rooms']}
    assert kinds == {'Комната 1': 'other', 'Комната 2': 'other', 'Спальня': 'bedroom'}, kinds
    assert all('living_assigned_largest' not in r['flags'] and 'stairs' not in r['flags'] for r in got['rooms'])
    assert not hasattr(PTR, 'living_candidate') and not hasattr(PTR, 'is_diner_combo')
    lv['rooms'][0]['name'] = 'Гостиная'
    assert {r['name']: r['kind'] for r in PTR.convert_level(lv, 100.0, 0, [])['rooms']}['Гостиная'] == 'living'


def test_spalni_po_kodu_net():
    """Правило «спальня по площади и окну» (`etazhi_edit.spalni`, совет 104) убрано: ни функции, ни порогов."""
    import etazhi_edit as EE
    assert not hasattr(EE, 'spalni') and not hasattr(EE, 'SPALNI')
    assert not (Path(__file__).resolve().parents[2] / 'tools' / 'scout' / 'rules' / 'etazhi-spalni.json').exists()


def test_confirm_etazhi_does_not_assign_bedrooms(prod, mk, tmp_path):
    """Подтверждение на пути Этажей: «Комната N» (kind other) спальней не становится (код тип не назначает, TG 7391): ни спален в пакете, ни
    `result-spalni.json`; канон задания не тронут."""
    res = _boxed()
    for r, nm in zip(res['panels'][0]['rooms'][2:], ('Комната 3', 'Комната 4')):
        r.update(kind='other', name=nm)
    _edit_rebuild(prod, [], confirm=True, result=res)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')]
    data = prod.bundles[0]['data']
    assert [r for r in data['apartment_rooms'] if r['kind'] == 'bedroom'] == []
    assert not (_wd(tmp_path) / 'result-spalni.json').exists()
    assert all(r['kind'] == 'other' for r in res['panels'][0]['rooms'][2:])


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
