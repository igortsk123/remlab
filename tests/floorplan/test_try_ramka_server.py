"""План try-ramka-kvartiry-01, Ш2 (T-20261205-23): рамка покупателя — сторона воркера. Выключатель и условия — `tools/scout/rules/try-ramka.json` (ВЫКЛ по умолчанию).
Решение в одном месте (`try_etazhi.ramka_nuzhna`), в документ Э2 — `ramka_v_dokument` (`ramkaNuzhna`, `ramkaList` = размер `sheet.png`); сверка OCR их не теряет;
воркер кладёт рамку из claim в `komnaty-oblast.json` рядом с `komnaty-kvartira.txt`. Сети и моделей нет. Сторона сервера — tests/unit/trial-komnaty-ramka.test.ts."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_labels8b as T8  # noqa: E402  — `_dve` (лист с двумя квартирами), `_vhod_sverki`
import test_plan_pravila as TPP  # noqa: E402
import try_etazhi as te  # noqa: E402
import worker as wk  # noqa: E402
from test_try_s1 import mk, prod  # noqa: E402,F401 — фикстуры воркера против поддельного прода
import test_try_s1 as S1  # noqa: E402

sheet = TPP.sheet                                                   # фикстура листа 400×300
SOURCE = {'imageW': 400, 'imageH': 300}
USL = {'apartments_min': 2, 'kind': ['building_floor']}


def _pravila(tmp_path, enabled=True, usloviya=USL, **extra):
    p = tmp_path / 'try-ramka.json'
    p.write_text(json.dumps({'enabled': enabled, 'usloviya': usloviya, **extra}), encoding='utf-8')
    return p


def _tab(apartments=1, kind=None):
    return {'apartments': apartments, **({'chitatel_plan': {'kind': kind}} if kind is not None else {})}


DOC = {'v': 1, 'rows': [], 'total': {}}


# ── выключатель в репозитории ─────────────────────────────────────────────────────────────────────────────────

def test_v_repo_vyklyucheno_i_uslovie_iz_briefa():
    """Файл правил лежит ВЫКЛ (до Ш5), условия — как в брифе; код их не зашивает (читает отсюда)."""
    j = json.loads(te.RAMKA_RULES.read_text(encoding='utf-8'))
    assert j['enabled'] is False and j['usloviya'] == {'apartments_min': 2, 'kind': ['building_floor']}
    assert '_why' in j and '_why_usloviya' in j
    assert te.ramka_nuzhna(_tab(3, 'building_floor')) is False       # по настоящему файлу — выкл: ни число квартир, ни вид рамку не включают


def test_vykl_dokument_bez_klyuchej_ramki(tmp_path):
    """ВЫКЛ (−контроль для вкл): документ — тот же объект и те же байты; ни `ramkaNuzhna`, ни `ramkaList`."""
    was = json.dumps(DOC, sort_keys=True)
    out = te.ramka_v_dokument(copy.deepcopy(DOC), _tab(3, 'building_floor'), SOURCE, 'image/png', _pravila(tmp_path, enabled=False))
    assert json.dumps(out, sort_keys=True) == was and not set(te.RAMKA_KLYUCHI) & set(out)


# ── условие ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_vkl_neskolko_kvartir_stavit_ramku(tmp_path):
    out = te.ramka_v_dokument(copy.deepcopy(DOC), _tab(3), SOURCE, 'image/png', _pravila(tmp_path))
    assert out['ramkaNuzhna'] is True and out['ramkaList'] == {'w': 400, 'h': 300}
    assert {k: v for k, v in out.items() if k not in te.RAMKA_KLYUCHI} == DOC             # больше документ не менялся


@pytest.mark.parametrize('tab, nuzhna', [
    (_tab(2), True), (_tab(20), True),                 # порог: apartments ≥ apartments_min
    (_tab(1), False), (_tab(1, 'floor_plan'), False),  # одна квартира и обычный вид — не спрашиваем
    (_tab(1, 'building_floor'), True),                 # вид из списка — ИЛИ-условие
    (_tab(2, 'floor_plan'), True),
    ({}, False), ({'apartments': None}, False), ({'apartments': '3'}, False), ({'apartments': True}, False),
    ({'apartments': 1, 'chitatel_plan': None}, False), ({'apartments': 1, 'chitatel_plan': {'kind': 5}}, False),
])
def test_uslovie_po_otvetu_chitatelya(tmp_path, tab, nuzhna):
    assert te.ramka_nuzhna(tab, 'image/png', _pravila(tmp_path)) is nuzhna


def test_uslovie_chitaetsya_iz_fajla_a_ne_zashito(tmp_path):
    tab = _tab(3, 'building_floor')
    assert te.ramka_nuzhna(tab, 'image/png', _pravila(tmp_path, usloviya={'apartments_min': 4, 'kind': []})) is False
    assert te.ramka_nuzhna(tab, 'image/png', _pravila(tmp_path, usloviya={'apartments_min': 3, 'kind': []})) is True
    assert te.ramka_nuzhna(_tab(1, 'render_3d'), 'image/png', _pravila(tmp_path, usloviya={'kind': ['render_3d']})) is True


@pytest.mark.parametrize('rules', [
    None,                                   # файла нет
    '{не json',                             # битый
    '[]', '"enabled"',                      # не объект
    '{"usloviya": {"apartments_min": 2}}',  # нет enabled
    '{"enabled": "true", "usloviya": {"apartments_min": 2}}', '{"enabled": 1, "usloviya": {"apartments_min": 2}}',   # enabled — только булево true
    '{"enabled": true}', '{"enabled": true, "usloviya": []}',                                                       # условий нет — нечему срабатывать
    '{"enabled": true, "usloviya": {"apartments_min": 0, "kind": "building_floor"}}',                              # 0 и строка — не по форме
])
def test_minus_ploxoj_fajl_pravil_ramki_net(tmp_path, rules):
    p = tmp_path / 'r.json'
    if rules is not None:
        p.write_text(rules, encoding='utf-8')
    assert te.ramka_nuzhna(_tab(5, 'building_floor'), 'image/png', p) is False


def test_pdf_ramku_ne_poluchaet(tmp_path):
    """Экрана листа у PDF нет (`/api/trial/<id>/sheet` 404) — рамку не просим, как сейчас."""
    p = _pravila(tmp_path)
    assert te.ramka_nuzhna(_tab(3), 'application/pdf', p) is False and te.ramka_nuzhna(_tab(3), 'image/jpeg', p) is True


def test_bez_razmera_lista_ili_s_otkazom_ramki_net(tmp_path):
    """Размера листа нет — серверу нечем проверить рамку; экран отказа «не план» — просить обвести нечего."""
    p = _pravila(tmp_path)
    for src in (None, {}, {'imageW': 400}, {'imageW': 0, 'imageH': 300}, {'imageW': 400.5, 'imageH': 300}, {'imageW': True, 'imageH': True}):
        assert not set(te.RAMKA_KLYUCHI) & set(te.ramka_v_dokument(copy.deepcopy(DOC), _tab(3), src, 'image/png', p))
    otkaz = {**DOC, 'refusal': {'put': 'kod+chitatel'}}
    assert not set(te.RAMKA_KLYUCHI) & set(te.ramka_v_dokument(otkaz, _tab(3), SOURCE, 'image/png', p))


# ── документ Э2 из настоящей сборки ───────────────────────────────────────────────────────────────────────────

def _komnaty(tmp_path, sheet, monkeypatch, rules):
    tmp_path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv('TRIAL_ETAZHI_PY', sys.executable)
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    monkeypatch.setattr(te, 'RAMKA_RULES', rules)
    a = TPP.T.job_args(tmp_path, sheet, phase='komnaty')
    assert te.run_job(a, {**TPP.T.fake_chain(tmp_path), 'labels6': lambda ctx: T8._dve()}) == 0
    return json.loads((Path(a.workdir) / te.EKRAN_FILE).read_text(encoding='utf-8'))


def test_ekran_dvuh_kvartir_vkl_nesyot_ramku(tmp_path, sheet, monkeypatch):
    """Лист с двумя квартирами (labels8b `apartments: 2`), правило ВКЛ: экран Э2 несёт `ramkaNuzhna` и размер листа (`sheet.png` 400×300) — рядом с переключателем квартир."""
    doc = _komnaty(tmp_path, sheet, monkeypatch, _pravila(tmp_path))
    assert doc['apartments'] == 2 and doc['ramkaNuzhna'] is True and doc['ramkaList'] == {'w': 400, 'h': 300}
    assert [k['apt'] for k in doc['kvartiry']] == [1, 2]


def test_minus_ekran_dvuh_kvartir_vykl_kak_bylo(tmp_path, sheet, monkeypatch):
    """−контроль: правило ВЫКЛ — тот же экран, ключей рамки нет; остальной документ совпадает с вкл (рамка ничего другого не трогает)."""
    off = _komnaty(tmp_path / 'off', sheet, monkeypatch, _pravila(tmp_path, enabled=False))
    on = _komnaty(tmp_path / 'on', sheet, monkeypatch, _pravila(tmp_path))
    assert not set(te.RAMKA_KLYUCHI) & set(off) and {k: v for k, v in on.items() if k not in te.RAMKA_KLYUCHI} == off


def test_sverka_ocr_ne_teryaet_ramku(tmp_path):
    """Фоновая сверка OCR пересобирает экран (подсветка) и шлёт его на сайт: «нужна рамка» и размер листа с прежнего экрана остаются."""
    T8._vhod_sverki(tmp_path)
    te.run_sverka(tmp_path, lambda: None, None, wait_s=1, poll_s=0.01)
    was = json.loads((tmp_path / te.EKRAN_FILE).read_text(encoding='utf-8'))
    assert not set(te.RAMKA_KLYUCHI) & set(was)
    (tmp_path / te.EKRAN_FILE).write_text(json.dumps({**was, 'ramkaNuzhna': True, 'ramkaList': {'w': 400, 'h': 300}}, ensure_ascii=False), encoding='utf-8')
    T8._vhod_sverki(tmp_path)                                         # сверка снова идёт
    sent = []
    te.run_sverka(tmp_path, lambda: None, lambda d: (sent.append(d), 200)[1], wait_s=1, poll_s=0.01)
    assert sent[0]['ramkaNuzhna'] is True and sent[0]['ramkaList'] == {'w': 400, 'h': 300}
    assert [k['apt'] for k in sent[0]['kvartiry']] == [1, 2]          # переключатель квартир остался на месте


# ── воркер: рамка из claim → файл в папке задания ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize('km, ozhid', [
    ({'oblast': [10, 20, 300, 250]}, [10, 20, 300, 250]),
    ({'oblast': [0, 0, 1, 1]}, [0, 0, 1, 1]),
    ({}, None), (None, None), ({'oblast': None}, None),
    ({'oblast': [10, 20, 300]}, None), ({'oblast': [10, 20, 300, 250, 1]}, None), ({'oblast': 'x'}, None),   # не по форме — рамки нет
    ({'oblast': [10, 20, 5, 250]}, None), ({'oblast': [10, 20, 300, 20]}, None), ({'oblast': [-1, 0, 5, 5]}, None),
    ({'oblast': [10.5, 20, 300, 250]}, None), ({'oblast': [True, 0, 5, 5]}, None), ({'oblast': ['1', 0, 5, 5]}, None),
])
def test_oblast_iz_claim(km, ozhid):
    assert wk.oblast_iz_claim(km) == ozhid


@pytest.mark.parametrize('oblast', [[10, 20, 300, 250], None])
def test_daleye_kladyot_oblast_v_papku_zadaniya(prod, mk, oblast):
    """«Далее» с рамкой: воркер пишет `komnaty-oblast.json` (4 числа) рядом с `komnaty-kvartira.txt`. Без рамки (выкл) файла нет — как до плана; след прошлой сборки в этой
    папке (другая рамка) здесь не проверяем: рамка одна на задание."""
    prod.add_job(komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    first = next((w.cfg.base / S1.JID).glob('a*'))
    prod.add_job(attempt=1, leaseToken='M' * 32, komnaty={'state': 'go', 'pravki': [], **({'oblast': oblast} if oblast else {})})
    w.loop(max_iter=2)
    assert w.done[-1] == (S1.JID, 'done')
    f = first / wk.OBLAST_FAJL
    assert wk.OBLAST_FAJL == 'komnaty-oblast.json'
    if oblast:
        assert json.loads(f.read_text(encoding='utf-8')) == oblast
    else:
        assert not f.exists()
    assert (first / 'komnaty-kvartira.txt').exists()                  # прежний файл на месте
