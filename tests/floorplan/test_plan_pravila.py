"""Правила владельца к плану агента перед 3D /try (T-v98-kod-a; TG 2288/2310; `tools/floorplan/etazhi/plan_pravila.py`):
высота потолка с листа в 3D только в 2,4–3,5 м (иначе прежняя), лестница на одноуровневом плане без слов «двухуровневая» — подъезд, убрать.
Модуль — без нейросетей и файлов; сквозной — `try_etazhi.run_job` с подменой агента (как test_try_etazhi): plan-clean.json, ceilingCm, стены.
  python -m pytest tests/floorplan/test_plan_pravila.py -q   (CI, job planner)"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan_pravila as PP  # noqa: E402
import test_try_etazhi as T  # noqa: E402  — заглушка снимка, подмена агента, аргументы задания
import try_etazhi as te  # noqa: E402

sheet = T.sheet                                                     # фикстура листа


def lv(id_, rooms=1, stairs=0, **kw):
    return {'id': id_, 'walls': [], 'openings': [], 'rooms': [{'name': f'К{i}', 'polygon': T.sq(i * 4, 0, 4, 3)} for i in range(rooms)],
            'stairs': [{'id': f's{i}', 'from': [0, 0], 'to': [0, 3], 'width': 1, 'steps': 14} for i in range(stairs)], 'furniture': [], **kw}


def plan(*levels, units='m'):
    return {'units': units, 'levels': list(levels)}


# ── высота ──────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('h,units,want', [(2.55, 'm', 2.55), (3.0, 'm', 3.0), (2.2, 'm', None), (3.6, 'm', None), (25.5, 'm', None),
                                          (255, 'cm', 2.55), (2550, 'mm', 2.55), (2.55, 'cm', None), ('x', 'm', None)])
def test_vysota_plana_v_predelah(h, units, want):
    assert PP.vysota_plana(plan(lv('L0', height=h), units=units)) == want


def test_vysota_plana_net_i_pervyj_s_komnatami():
    assert PP.vysota_plana(plan(lv('L0'))) is None
    assert PP.vysota_plana(plan(lv('L1', rooms=0, height=3.4), lv('L0', height=2.7))) == 2.7       # уровень без комнат не в счёт


@pytest.mark.parametrize('t,want', [('H=2,55', 2.55), ('h=2.50 м', 2.5), ('H=2550', 2.55), ('255 см', 2.55), ('H=2,2', None),
                                    ('H=3,6', None), ('', None), (None, None), ('H=2,55 / 2,70', None), (2.8, 2.8)])
def test_vysota_teksta(t, want):
    assert PP.vysota_teksta(t) == want


def test_primenit_vysota_istochniki_i_predely():
    # «H=» есть, объявления нет → высота листа; в плане для 3D та же
    p, h, src, notes = PP.primenit(plan(lv('L0', height=3.0)))
    assert (h, src) == (3.0, 'лист (Opus)') and p['levels'][0]['height'] == 3.0
    # 2,2 — вне пределов → прежняя (нет), из плана для 3D высота убрана, вход не тронут
    src_plan = plan(lv('L0', height=2.2))
    p, h, src, notes = PP.primenit(src_plan)
    assert h is None and 'height' not in p['levels'][0] and src_plan['levels'][0]['height'] == 2.2
    assert any('вне 2.4–3.5' in n for n in notes)
    # без «H=» — без изменений
    p0 = plan(lv('L0'))
    p, h, src, notes = PP.primenit(p0)
    assert p is p0 and h is None and notes == []
    # объявление (прежний путь) главнее листа; число одно для обоих 3D
    p, h, src, _ = PP.primenit(plan(lv('L0', height=2.55)), h_teksta=2.7)
    assert (h, src) == (2.7, 'объявление') and p['levels'][0]['height'] == 2.7
    # Opus молчит — Gemini; Gemini вне пределов — прежняя
    assert PP.primenit(plan(lv('L0')), gemini='H=2,65')[1:3] == (2.65, 'лист (Gemini)')
    assert PP.primenit(plan(lv('L0')), gemini='H=2,2')[1] is None
    # единицы плана: см
    p, h, _, _ = PP.primenit(plan(lv('L0'), units='cm'), gemini='H=2,55')
    assert h == 2.55 and p['levels'][0]['height'] == 255.0


# ── лестницы ────────────────────────────────────────────────────────────────────────────────────────────────

def test_odnourovnevyj_s_lestnicej_bez(monkeypatch):
    monkeypatch.setattr(PP, 'lestnica_vklyucheno', lambda: True)                      # на /try ВЫКЛ (TG 4562) — тест включает сам
    src_plan = plan(lv('L0', stairs=2), lv('L1', rooms=0, stairs=1, elevation=3.0))
    p, h, src, notes = PP.primenit(src_plan, 'Продаётся 2-комн. квартира, 5 этаж из 9')
    assert [x['id'] for x in p['levels']] == ['L0'] and p['levels'][0]['stairs'] == []
    assert any('лестниц убрано 3, лишних уровней 1' in n for n in notes)
    assert len(src_plan['levels']) == 2 and len(src_plan['levels'][0]['stairs']) == 2          # вход не тронут


def test_uroven_s_komnatami_ostaetsya_i_stoit_na_polu():
    p, _ = PP.bez_lestnic(plan(lv('L0', rooms=0, stairs=1), lv('L1', stairs=1, elevation=3.0)), '')
    assert [x['id'] for x in p['levels']] == ['L1'] and 'elevation' not in p['levels'][0] and p['levels'][0]['stairs'] == []


@pytest.mark.parametrize('tekst', ['Двухуровневая квартира 120 м²', 'двухэтажная квартира', 'квартира в 2 уровня', '2-х уровневая',
                                   'Duplex apartment', 'two-level flat', 'Maisonette with garden'])
def test_dvuhurovnevyj_po_slovam_s_lestnicej(tekst):
    src_plan = plan(lv('L0', stairs=1))
    p, n = PP.bez_lestnic(src_plan, tekst)
    assert p is src_plan and n is None


def test_dvuhurovnevye_potolki_ne_uroven():
    """«Двухуровневые (натяжные) потолки» — отделка: лестницу подъезда всё равно убираем."""
    for t in ('двухуровневые потолки', 'Двухуровневые натяжные потолки, ремонт'):
        p, n = PP.bez_lestnic(plan(lv('L0', stairs=1)), t)
        assert p['levels'][0]['stairs'] == [] and n


def test_dvuhurovnevyj_po_planu_i_bez_lestnic():
    two = plan(lv('L0', stairs=1), lv('L1', stairs=1, elevation=3.0))         # комнаты на двух уровнях — двухуровневый, без изменений
    assert PP.bez_lestnic(two, '') == (two, None)
    one = plan(lv('L0'))                                                       # нет лестниц и лишних уровней — без изменений
    assert PP.bez_lestnic(one, '') == (one, None)


# ── сквозной: задание /try с подменой агента ────────────────────────────────────────────────────────────────

def _run(tmp_path, sheet, monkeypatch, plan_in, listing=None):
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_razbor', lambda ctx, src: None)          # платный разбор слов моделью не зовём
    kw = {}
    if listing is not None:
        lf = tmp_path / 'listing.txt'
        lf.write_text(listing, encoding='utf-8')
        kw['listing_file'] = str(lf)
    a = T.job_args(tmp_path, sheet, **kw)
    assert te.run_job(a, T.fake_chain(tmp_path, plan=plan_in)) == 0
    res = json.loads((Path(a.workdir) / 'result.json').read_text(encoding='utf-8'))
    pcs = list(Path(a.workdir).rglob('opus/plan-clean.json'))
    assert len(pcs) == 1
    return res, json.loads(pcs[0].read_text(encoding='utf-8')), pcs[0]


def with_level(**kw):
    p = json.loads(json.dumps(T.PLAN))
    p['levels'][0].update(kw)
    return p


def test_job_vysota_s_lista_v_3d(tmp_path, sheet, monkeypatch):
    res, pc, _ = _run(tmp_path, sheet, monkeypatch, with_level(height=3.0))
    assert res['ceilingCm'] == 300.0 and res['panels'][0]['walls'][0]['z1'] == 300.0 and pc['levels'][0]['height'] == 3.0


def test_job_vysota_vne_predelov_prezhnyaya(tmp_path, sheet, monkeypatch):
    res, pc, p = _run(tmp_path, sheet, monkeypatch, with_level(height=2.2))
    assert 'ceilingCm' not in res and res['panels'][0]['walls'][0]['z1'] == 260.0 and 'height' not in pc['levels'][0]
    assert json.loads(p.with_name('plan-clean.do-pravil.json').read_text(encoding='utf-8'))['levels'][0]['height'] == 2.2   # прежний — рядом


def test_job_obyavlenie_glavnee_lista(tmp_path, sheet, monkeypatch):
    res, pc, _ = _run(tmp_path, sheet, monkeypatch, with_level(height=2.55), listing='квартира 41 м², высота потолков 3,1 м')
    assert res['ceilingCm'] == 310.0 and pc['levels'][0]['height'] == 3.1


def test_job_lestnica_podezda_ubrana(tmp_path, sheet, monkeypatch):
    monkeypatch.setattr(PP, 'lestnica_vklyucheno', lambda: True)                      # на /try ВЫКЛ (TG 4562) — тест включает сам
    p = with_level(stairs=[{'id': 's1', 'from': [0, 0], 'to': [0, 3], 'width': 1, 'steps': 14}])
    p['levels'].append({'id': 'L2', 'rooms': [], 'walls': [], 'stairs': [{'id': 's2', 'from': [0, 0], 'to': [0, 3], 'width': 1, 'steps': 14}]})
    res, pc, path = _run(tmp_path, sheet, monkeypatch, p)
    assert [x['id'] for x in pc['levels']] == ['L1'] and pc['levels'][0]['stairs'] == [] and len(res['panels']) == 1
    assert len(json.loads(path.with_name('plan-clean.do-pravil.json').read_text(encoding='utf-8'))['levels']) == 2


def test_job_dvuhurovnevaya_s_lestnicej(tmp_path, sheet, monkeypatch):
    p = with_level(stairs=[{'id': 's1', 'from': [0, 0], 'to': [0, 3], 'width': 1, 'steps': 14}])
    _, pc, path = _run(tmp_path, sheet, monkeypatch, p, listing='Двухуровневая квартира 41 м²')
    assert len(pc['levels'][0]['stairs']) == 1 and not path.with_name('plan-clean.do-pravil.json').exists()


def test_job_bez_izmenenij_fajl_ne_perepisan(tmp_path, sheet, monkeypatch):
    _, pc, path = _run(tmp_path, sheet, monkeypatch, T.PLAN)
    assert pc == T.PLAN and not path.with_name('plan-clean.do-pravil.json').exists()
