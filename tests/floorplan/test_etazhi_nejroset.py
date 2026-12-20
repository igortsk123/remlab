"""Режим 2 `TRIAL_ETAZHI_FURNISH=2` — мебель /try по ответу нейросети (T-20261209-04, владелец TG 4267, план `plan-mebel-nejroset.md`).

Подтверждение плана на пути Этажей собирает версию `opus_mebel_tur.py` (центр, размер, поворот — из ответа нейросети, товар наш, нет товара — серая
коробка) вместо стадий гостиной (`trial_demo`) и спален (`trial_bedroom`). Воркер — против поддельного прода и поддельных стадий из `test_worker.py`
(`FAKE_OPUS` — подделка `opus_mebel_tur.py` с тем же контрактом командной строки); сети, агента и платного нет.

* режим 2: одна версия, её собрал `opus_mebel_tur` с планом агента, старые стадии не шли, комнаты не ждут «Подбираем»;
* плана агента нет / сборщик отказал — версия «стены и проёмы» (подтверждение не теряется), не отказ задания;
* −контроли: режим 1 (старый конвейер) и режим 0 (без мебели) — как были; значения настройки читаются по таблице."""
import json

import pytest

from test_etazhi_mebel import _ochered_svobodna, _rooms  # noqa: F401 — autouse-предохранитель лимита пути Этажей
from test_worker import JID, RID, _edit_rebuild, mk, prod  # noqa: F401 — фикстуры prod/mk поддельного прода
import worker as wk


def _plan(prod, est=True):
    """План агента задания на сервере (`GET …/<id>/plan`): пересборка берёт его оттуда, не из папки первого прохода."""
    prod.plan = {'levels': [], 'units': 'cm'} if est else None


def test_mode2_confirm_builds_opus_version_not_old_stages(prod, mk, tmp_path, monkeypatch):
    _plan(prod)
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and prod.by('/api/trial/worker/rebuild/fail') == []
    assert len(prod.bundles) == 1
    data = prod.bundles[0]['data']
    assert data['opus']['plan'] == 'plan-agent.json'                       # версию собрал сборщик «по нейросети» и с планом агента
    argv = data['opus']['argv']
    assert '--walls-only' not in argv and '--scene' not in argv and '--parts' not in argv and data['cams'] is True
    assert set(_rooms(data).values()) == {'ready'}                          # «Подбираем мебель» не висит ни у одной комнаты
    assert not (tmp_path / 'scenes' / JID / 'living-runs').exists()         # стадия гостиной (`trial_demo`) не шла
    assert not (next((tmp_path / 'trial' / JID).glob('r1-*')) / 'bedrooms-parts.json').exists()      # стадия спален — тоже


def _base(n_furnished):
    """Действующая версия страницы (`GET rebuild/<id>/base`): `n_furnished` комнат с мебелью и одна без."""
    rooms = [{'id': f'bedroom-{i}', 'furniture_state': 'ready', 'furniture_outcome': 'furnished'} for i in range(n_furnished)]
    rooms.append({'id': 'kitchen', 'furniture_state': 'not_furnished', 'furniture_outcome': None})
    return json.dumps({'apartment_rooms': rooms}).encode()


def _fails(prod):
    return [(f['code'], f['detail']) for f in prod.by('/api/trial/worker/rebuild/fail')]


def test_mode2_no_agent_plan_publishes_walls_only_if_base_has_no_furniture(prod, mk, tmp_path, monkeypatch):
    """Плана агента нет, у действующей версии мебели тоже нет — терять нечего: версия «стены и проёмы» уходит, сборщик «по нейросети» не звался."""
    _plan(prod, est=False)
    prod.base = _base(0)
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and len(prod.bundles) == 1
    data = prod.bundles[0]['data']
    assert 'opus' not in data and 'ready' not in _rooms(data).values()


def test_mode2_no_agent_plan_with_furnished_base_publishes_nothing(prod, mk, tmp_path, monkeypatch):
    """Плана агента нет, а у действующей версии мебель есть — версия без мебели её не затирает: failed, страница прежняя."""
    _plan(prod, est=False)
    prod.base = _base(2)
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert prod.bundles == [] and (RID, 'rebuilt') not in w.done
    assert [c for c, _d in _fails(prod)] == ['pipeline_error'] and 'в новой версии комнат с мебелью 0, в действующей 2' in _fails(prod)[0][1]


def test_mode2_builder_refusal_publishes_nothing(prod, mk, tmp_path, monkeypatch):
    """Сборщик «по нейросети» отказал (`no_rooms`) — версия НЕ публикуется (`-refused` не собирается), пересборка failed, а не done (лист 027, 18.12)."""
    _plan(prod)
    monkeypatch.setenv('FAKE_OPUS', 'refuse')
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert prod.bundles == [] and prod.by('/api/trial/worker/rebuild/publish') == [] and (RID, 'rebuilt') not in w.done
    assert [c for c, _d in _fails(prod)] == ['pipeline_error'] and 'no_rooms' in _fails(prod)[0][1]
    assert not list((tmp_path / 'trial' / JID).glob('r1-*/bundle-*-refused*'))                # запасная сборка даже не начиналась


def test_mode2_builder_timeout_publishes_nothing(prod, mk, tmp_path, monkeypatch):
    """Шаг v1-final оборвался по сроку (027: 176 с под нагрузкой) — версия не растёт, пересборка failed с кодом `timeout`."""
    _plan(prod)
    prod.base = _base(3)
    monkeypatch.setenv('FAKE_OPUS', 'sleep')
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True, bundle_timeout_s=1.0)
    w.loop(max_iter=1)
    assert prod.bundles == [] and prod.by('/api/trial/worker/rebuild/publish') == [] and (RID, 'rebuilt') not in w.done
    assert [c for c, _d in _fails(prod)] == ['timeout'] and 'bundle_timeout' in _fails(prod)[0][1]


def test_mode2_less_furniture_than_current_publishes_with_alarm(prod, mk, tmp_path, monkeypatch):
    """П.9 (советник за владельца 20.12, TG 3709, ADR-0569): сборка прошла, а комнат с мебелью меньше (2 → 0) — версия ВЫХОДИТ, потеря — строкой в журнал тревог директора."""
    _plan(prod)
    prod.base = _base(2)
    monkeypatch.setenv('FAKE_OPUS', 'empty')
    monkeypatch.setenv('TRIAL_TREVOGA_OKNO', '0')
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'trevogi.log'))
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert len(prod.bundles) == 1 and (RID, 'rebuilt') in w.done and _fails(prod) == []
    assert 'комнат с мебелью было 2, стало 0' in (tmp_path / 'trevogi.log').read_text(encoding='utf-8')


def test_mode2_less_furniture_switch_off_publishes_nothing(prod, mk, tmp_path, monkeypatch):
    """−контроль: выключатель `publikaciya_po_sboyu` = false — как было: мебели меньше (2 → 0) — на страницу не уходит."""
    import sovetnik_0569 as S
    rules = tmp_path / 'sov.json'
    rules.write_text('{"publikaciya_po_sboyu": false}', encoding='utf-8')
    monkeypatch.setattr(S, 'RULES', rules)
    _plan(prod)
    prod.base = _base(2)
    monkeypatch.setenv('FAKE_OPUS', 'empty')
    monkeypatch.setenv('TRIAL_TREVOGA_OKNO', '0')
    monkeypatch.setenv('TRIAL_TREVOGA_FILE', str(tmp_path / 'trevogi.log'))
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert prod.bundles == [] and (RID, 'rebuilt') not in w.done
    assert [c for c, _d in _fails(prod)] == ['pipeline_error'] and 'в новой версии комнат с мебелью 0, в действующей 2' in _fails(prod)[0][1]
    assert not (tmp_path / 'trevogi.log').exists()


def test_mode2_not_less_furniture_publishes(prod, mk, tmp_path, monkeypatch):
    """−контроль: мебели не меньше (в действующей 2 комнаты, в новой — все) — версия уходит, пересборка done."""
    _plan(prod)
    prod.base = _base(2)
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and len(prod.bundles) == 1 and _fails(prod) == []


def test_mode2_edit_without_confirm_is_walls_only(prod, mk, tmp_path, monkeypatch):
    """−контроль: режим 2 касается только «Подтвердить планировку»; правка комнаты без подтверждения — как была («стены и проёмы», сборщик обычный)."""
    from test_worker import _edit
    _plan(prod)
    _edit_rebuild(prod, [_edit('b2', 450, 300)])
    w = mk(reader='etazhi', furnish=False, etazhi_nejroset=True)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and len(prod.bundles) == 1
    assert 'opus' not in prod.bundles[0]['data'] and 'ready' not in _rooms(prod.bundles[0]['data']).values()


def test_mode1_confirm_still_old_stages(prod, mk, tmp_path, monkeypatch):
    """−контроль (откат на 1): без `etazhi_nejroset` подтверждение идёт старым конвейером — стадия гостиной шла, сборщик «по нейросети» не звался."""
    _plan(prod)
    _edit_rebuild(prod, [], confirm=True)
    w = mk(reader='etazhi', furnish=False)
    w.loop(max_iter=1)
    assert w.done == [(RID, 'rebuilt')] and 'opus' not in prod.bundles[0]['data']
    assert (tmp_path / 'scenes' / JID / 'living-runs').read_text() == '1'


@pytest.mark.parametrize('val, furnish, nejroset', [(None, True, False), ('0', False, False), ('1', True, False), ('2', True, True), ('3', True, False)])
def test_furnish_setting_values(val, furnish, nejroset):
    """`TRIAL_ETAZHI_FURNISH`: пусто и 1 — старый конвейер, 0 — без мебели, 2 — по нейросети (умолчание 1 до слова директора)."""
    env = {} if val is None else {'TRIAL_ETAZHI_FURNISH': val}
    cfg = wk.Cfg.from_env(env)
    assert (cfg.etazhi_furnish, cfg.etazhi_nejroset) == (furnish, nejroset)

