"""Режим 2 (`opus_mebel_tur`): комната без единого предмета не может быть «ready» (живой дефект 16.12: сервер отклонял версию с мебелью —
`bundle_rejected 422 ready_without_items`, «Подтвердить планировку» падало `pipeline_error` на каждой попытке).

Причина была одна на все листы: сборщик ставил `ready` КАЖДОЙ комнате ответа, даже если предметов в ней не вышло (нейросеть ванную не обставляет;
нет модели вида — «не ставим»; всё убрано правилом дверей). Контракт (`contracts/trial-bundle.ts:bundleProblem`) требует: `ready` ⇒ в варианте
комнаты есть предметы. Тест берёт настоящий лист задания (результат и план агента — `tests/fixtures/opus-pustye-komnaty-*.json`), пустой каталог
(детерминированно: модели ни у кого нет, видов кодом — гостиная и кухня) и проверяет те же связи, что сервер."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'tools', 'scout'))

import opus_mebel_tur as T  # noqa: E402

FX = Path(__file__).resolve().parents[1] / 'fixtures'


def _build():
    res = json.loads((FX / 'opus-pustye-komnaty-result.json').read_text(encoding='utf-8'))
    plan = json.loads((FX / 'opus-pustye-komnaty-plan.json').read_text(encoding='utf-8'))
    return T.build('PustyeKomnaty0000000000', res, plan, catalog={})


def bundle_problem(b: dict):
    """Те же связи, что `contracts/trial-bundle.ts:bundleProblem` (последние четыре — про состояние мебели и предметы)."""
    textual = {'refused', 'not_furnished', 'awaiting_check', 'awaiting_confirm'}
    rooms = {v['room_id'] for v in b['variants']}
    if any(v['room_id'] not in b['rooms_geo'] for v in b['variants']):
        return 'variant_without_room'
    if any(r['furniture_state'] in textual and not (r.get('furniture_text') or '').strip() for r in b['apartment_rooms']):
        return 'refused_without_text'
    furnished = {v['room_id'] for v in b['variants'] if v['items']}
    if any(r['furniture_state'] == 'ready' and r['id'] not in furnished for r in b['apartment_rooms']):
        return 'ready_without_items'
    if any(r['furniture_state'] != 'ready' and r['id'] in furnished for r in b['apartment_rooms']):
        return 'items_in_unfurnished_room'
    if b['trial']['complete'] and any(r['furniture_state'] == 'pending' for r in b['apartment_rooms']):
        return 'complete_with_pending'
    return None if rooms else 'no_variants'


def test_pustye_komnaty_ne_ready_server_prinimaet():
    data, stats = _build()
    assert bundle_problem(data) is None                                     # до правки: ready_without_items (ванные, спальни без моделей, прихожая, прочее)
    state = {r['id']: r['furniture_state'] for r in data['apartment_rooms']}
    assert state['living'] == 'ready' and state['kitchen-1'] == 'ready'     # встали предметы — «ready», как раньше
    assert stats['rooms'] == 6 and stats['items'] > 0                       # владелец TG 8026: нет модели — серый брусок с пометкой, комнату не снимаем
    assert sorted(stats['pustye']) == ['bathroom-1', 'bathroom-2']          # ванные нейросеть не обставила — предметов нет вовсе
    assert stats['zaglushki'].get('кровать') == 2                          # учтено: без модели вида (в списке страницы — «пока без модели»)


def test_komnaty_s_predmetami_otveta_obstavleny_bruskami_pustye_ne_obstavlyaem():
    data, _ = _build()
    rooms = {r['id']: r for r in data['apartment_rooms']}
    for rid in ('bedroom-1', 'bedroom-2', 'hall-1', 'other-1'):             # предметы из ответа нейросети есть — комната «ready», места занимают бруски
        r = rooms[rid]
        assert r['furniture_state'] == 'ready' and rid in data['rooms_geo']
        v = next(v for v in data['variants'] if v['room_id'] == rid)
        assert v['items'] and all(it['strategy'] == T.BOX for it in v['items'])
    for rid in ('bathroom-1', 'bathroom-2'):                                # предметов нет вовсе — честно «не обставляем», без вида
        r = rooms[rid]
        assert r['furniture_state'] == 'not_furnished' and r['furniture_text'] and r['contentState'] == 'soon'
        assert all(v['room_id'] != rid for v in data['variants'])
    assert data['rooms_enabled'] == sorted(v['room_id'] for v in data['variants'])   # коробка без вида комнату «готовой» не делает
    summary = data['trial']['furniture_outcome']
    assert summary['total'] == 3 and summary['ready'] == 3 and summary['refused'] == []   # цели (гостиная и 2 спальни) обставлены


def test_pustaya_komnata_s_korobkoj():
    """T-20261220-kod-vs-nejroset: комната без предметов не пропадает из 3D — коробка с контуром и проёмами есть."""
    data, stats = _build()
    assert sorted(stats['pustye']) == ['bathroom-1', 'bathroom-2']
    for rid in ('bathroom-1', 'bathroom-2'):
        g = data['rooms_geo'][rid]
        assert g['w'] > 0 and g['d'] > 0 and len(g['poly']) >= 3 and 'poly_openings' in g


def test_pustoj_balkon_s_korobkoj(monkeypatch):
    """Пустой балкон и лоджия остаются в 3D: этот сборщик плиту у соседней комнаты не рисует, без коробки балкон пропадал целиком
    (кадр до/после T-20261220-isklyucheniya: после «без мебели на балконе» из 3D исчезли оба балкона). Живой тур с мебелью — так же."""
    import trial_bundle as TB
    res = json.loads((FX / 'opus-pustye-komnaty-result.json').read_text(encoding='utf-8'))
    plan = json.loads((FX / 'opus-pustye-komnaty-plan.json').read_text(encoding='utf-8'))
    baza = TB.build

    def s_balkonom(*a, **kw):
        data = baza(*a, **kw)
        next(r for r in data['apartment_rooms'] if r['id'] == 'bathroom-2')['outdoor'] = True
        return data

    monkeypatch.setattr(TB, 'build', s_balkonom)
    data, _ = T.build('PustyeKomnaty0000000000', res, plan, catalog={})
    g = data['rooms_geo']['bathroom-2']
    assert 'bathroom-1' in data['rooms_geo'] and g['w'] > 0 and g['d'] > 0 and len(g['poly']) >= 3


def test_kontrol_staryj_kod_daval_ready_bez_predmetov():
    """−контроль: правило проверки ловит именно прежнее поведение (все комнаты «ready»)."""
    data, _ = _build()
    for r in data['apartment_rooms']:
        r['furniture_state'] = 'ready'
    assert bundle_problem(data) == 'ready_without_items'
