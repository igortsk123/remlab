"""Проверка кодом «нарисована другая квартира» (T-20261130-pripiska-chuzhoe, совет 114 § 3, слово директора router 30.11): `try_pripiska.drugaya_kvartira` и
`drugaya_kvartira_v_result` (вызов — из `try_etazhi.nomera_v_result`). Без сети, моделей и данных DEV (идёт в CI).
  • настоящие готовые чтения Opus трёх листов rab-26 (`tests/floorplan/data/try_drugaya_kvartira/`: план, подгонка, таблица квартиры K = 2 — строки из ответа 8b, номера
    `nomera.sobrat`; это НЕ `komnaty.json` боевого задания, а сборка из тех же входов): kazan-10643283 (нарисована 3А при K = 1В) — срабатывает (+);
    spb-10463179 (привязка вырождена: «план» 3,5 % листа) и kazan-12618633 (4 из 4 точек легли) — молчит (−);
  • синтетика (сетка 2×2, как в test_nomera): своя квартира легла — «готово» не трогается; привязки нет — молчит; большинство мимо при лёгшей привязке — «на правку»;
  • выкл (нет файла / блока / enabled не true) — итог листа побайтно как был; пороги — в json (в коде чисел нет)."""
import ast
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import nomera as NM  # noqa: E402
import try_etazhi as te  # noqa: E402
import try_pripiska as tpr  # noqa: E402

DATA = Path(__file__).parent / 'data' / 'try_drugaya_kvartira'
REPO_RULES = json.loads(Path(tpr.RULES_PATH).read_text(encoding='utf-8'))
BLOCK = REPO_RULES['drugaya_kvartira']
GRID = [(0, 0, 4, 3), (4, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)]
FIT = {'found': 'fit', 'scale_px_per_unit_cm': 1.0, 'shift_px': [0, 0], 'inliers_share_le_3px': 0.9}      # 100 px на метр
SHEET = (1000, 1000)


def real(sid):
    j = lambda n: json.loads((DATA / f'{sid}.{n}.json').read_text(encoding='utf-8'))  # noqa: E731
    plan, fit, tab, meta = j('plan'), j('fit'), j('tab'), j('meta')
    kom = {**tab, 'kvartira': {'apartments': meta['N'], 'vzyata': meta['K']}}
    nsv = NM.sverit(tab['nomera'], tab, plan, fit=fit, sheet_px=tuple(meta['sheet_px']))
    return kom, nsv, plan, fit, tuple(meta['sheet_px'])


def grid_plan():
    walls, rs = [], []
    for i, (x0, y0, x1, y1) in enumerate(GRID):
        rs.append({'id': 'r%d' % (i + 1), 'name': 'Комната', 'polygon': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], 'area': (x1 - x0) * (y1 - y0)})
        for a, b, ext in (((x0, y0), (x1, y0), y0 == 0), ((x1, y0), (x1, y1), x1 >= 9), ((x0, y1), (x1, y1), y1 == 6.5), ((x0, y0), (x0, y1), x0 == 0)):
            walls.append({'id': 'w%d' % (len(walls) + 1), 'from': list(a), 'to': list(b), 'kind': 'exterior' if ext else 'interior'})
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': rs}]}


def grid_tab(pts=None, areas=True):
    st = []
    for i, (x0, y0, x1, y1) in enumerate(GRID):
        a = (x1 - x0) * (y1 - y0) if areas else None
        cell = {'znach': a, 'src': 'plan' if a is not None else None, 'plan': {'znach': a} if a is not None else None}
        st.append({'nomer': i, 'nazvanie': 'Помещение %d' % (i + 1), 'imya_na_liste': False, 'imya_iz_slov': False, 'iz_teksta': False,
                   'pt': (pts or {}).get(i) or [round(50 * (x0 + x1)), round(50 * (y0 + y1))], 'dlina': {'znach': None}, 'shirina': {'znach': None}, 'ploshchad': cell})
    tab = {'stroki': st, 'obshchaya': {'ploshchad': {'znach': None}}}
    tab['nomera'] = NM.sobrat(tab, {'rooms': []})
    return tab


def grid(pts=None, fit=FIT, areas=True, n=2):
    tab, plan = grid_tab(pts, areas), grid_plan()
    nsv = NM.sverit(tab['nomera'], tab, plan, fit=fit, sheet_px=SHEET)
    return {**tab, 'kvartira': {'apartments': n, 'vzyata': 1}}, nsv, plan, fit, SHEET


OUT_PTS = {0: [990, 990], 1: [950, 990], 2: [990, 900], 3: [900, 990]}          # точки далеко за планом (в метрах — 9…10 м при плане 9 × 6,5)


def res_of(verdict='ready', rules=None, text='Готово: проверка не нашла, к чему придраться'):
    return {'etazhi': {'reader': 'etazhi', 'verdict': verdict, 'verdictText': text, 'rules': list(rules or [])}, 'panels': []}


@pytest.fixture
def flag(tmp_path, monkeypatch):
    """Файл правил во временной папке; по умолчанию как в репозитории, но ВКЛЮЧЁН блок drugaya_kvartira."""
    p = tmp_path / 'try-pripiska.json'

    def put(doc):
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        monkeypatch.setattr(tpr, 'RULES_PATH', p)
        return p
    put({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': True}})
    put.path = p
    return put


# ── настоящие чтения трёх листов ──────────────────────────────────────────────────────────────────────────

def test_repo_flag_is_off_and_thresholds_live_in_json():
    assert BLOCK['enabled'] is False and BLOCK['_why']
    assert 0 < BLOCK['dolya_mimo'] < 1 and 0 < BLOCK['plan_min_dolya_lista'] < 1


def test_real_kazan_10643283_drawn_other_apartment_fires():
    """3А нарисована при K = 1В: привязка легла (по чернилам), все 5 точек K мимо, план занимает 41 % листа → ДК."""
    kom, nsv, plan, fit, sh = real('kazan-10643283')
    assert nsv['privyazka']['kak'] == tpr.KAK_CHERNILA and nsv['itog']['net_privyazki'] is False
    d = tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK)
    assert d and d['tochek'] == 5 and d['mimo'] == 5 and d['dolya'] == 1.0 and d['dolya_plana'] > BLOCK['plan_min_dolya_lista']


def test_real_spb_10463179_degenerate_fit_is_silent_and_guard_is_what_silences_it():
    """Все 7 точек мимо, «привязка» есть (доля точек 1,0) — но план 3,5 % листа: провал привязки, не другая квартира → молчит. −контроль: без порога плана сработало бы."""
    kom, nsv, plan, fit, sh = real('spb-10463179')
    assert nsv['itog']['mimo'] == nsv['itog']['tochek'] == 7 and nsv['itog']['net_privyazki'] is False
    assert tpr.dolya_plana_na_liste(plan, fit, sh) < BLOCK['plan_min_dolya_lista']
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK) is None
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, {**BLOCK, 'plan_min_dolya_lista': 0.0}) is not None


def test_real_kazan_12618633_all_points_found_is_silent():
    kom, nsv, plan, fit, sh = real('kazan-12618633')
    assert nsv['itog']['mimo'] == 0 and nsv['itog']['svereno'] == nsv['itog']['tochek'] == 4
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK) is None


# ── синтетика ─────────────────────────────────────────────────────────────────────────────────────────────

def test_own_apartment_laid_ready_untouched(flag):
    kom, nsv, plan, fit, sh = grid()
    assert nsv['itog']['sovpali_vse'] and tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK) is None
    r = res_of()
    before = json.dumps(r, ensure_ascii=False)
    assert tpr.drugaya_kvartira_v_result(r, kom, nsv, plan, fit, sh) is None
    assert json.dumps(r, ensure_ascii=False) == before


def test_no_fit_no_registration_is_silent_even_if_all_points_miss():
    kom, nsv, plan, fit, sh = grid(pts=OUT_PTS, fit=None, areas=False)
    assert nsv['itog']['net_privyazki'] is True
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK) is None
    forced = copy.deepcopy(nsv)                                               # −контроль самого условия: даже если бы «мимо» насчитали — net_privyazki молчит
    forced['itog']['mimo'] = forced['itog']['tochek']
    assert tpr.drugaya_kvartira(kom, forced, plan, fit, sh, BLOCK) is None
    forced['itog']['net_privyazki'] = False
    assert tpr.drugaya_kvartira(kom, forced, plan, FIT, SHEET, BLOCK) is not None


def test_majority_miss_with_laid_binding_fires_and_ready_becomes_fix(flag):
    kom, nsv, plan, fit, sh = grid(pts=OUT_PTS)
    assert nsv['itog']['net_privyazki'] is False and nsv['itog']['mimo'] == 4
    r = res_of()
    d = tpr.drugaya_kvartira_v_result(r, kom, nsv, plan, fit, sh)
    assert d and d['mimo'] == 4
    e = r['etazhi']
    assert e['verdict'] == 'fix' and e['verdictText'] == 'На правку: нарисована другая квартира' and e['rules'] == [{'code': 'ДК', 'text': 'нарисована другая квартира'}]


def test_exactly_half_is_not_majority_and_below_threshold_silent():
    kom, nsv, plan, fit, sh = grid(pts={0: [990, 990], 1: [950, 990]})            # 2 из 4 мимо — ровно половина
    assert nsv['itog']['mimo'] == 2 and nsv['itog']['tochek'] == 4
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK) is None
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, {**BLOCK, 'dolya_mimo': 0.4}) is not None


def test_one_apartment_or_no_kvartira_is_silent():
    kom, nsv, plan, fit, sh = grid(pts=OUT_PTS, n=1)
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK) is None
    kom.pop('kvartira')
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, BLOCK) is None
    assert tpr.drugaya_kvartira(None, nsv, plan, fit, sh, BLOCK) is None and tpr.drugaya_kvartira(kom, None, plan, fit, sh, BLOCK) is None


def test_missing_threshold_in_json_is_silent_no_numbers_in_code():
    kom, nsv, plan, fit, sh = grid(pts=OUT_PTS)
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, {'enabled': True}) is None
    assert tpr.drugaya_kvartira(kom, nsv, plan, fit, sh, {**BLOCK, 'dolya_mimo': 'half'}) is None


def test_fix_already_adds_reason_refused_untouched_dk_not_doubled(flag):
    kom, nsv, plan, fit, sh = grid(pts=OUT_PTS)
    r = res_of('fix', [{'code': 'П7', 'text': 'площадь комнаты не сходится с цифрой на листе'}], 'На правку: площадь комнаты не сходится с цифрой на листе')
    tpr.drugaya_kvartira_v_result(r, kom, nsv, plan, fit, sh)
    tpr.drugaya_kvartira_v_result(r, kom, nsv, plan, fit, sh)                    # повтор не дублирует
    e = r['etazhi']
    assert [x['code'] for x in e['rules']] == ['П7', 'ДК'] and e['verdict'] == 'fix'
    assert e['verdictText'] == 'На правку: площадь комнаты не сходится с цифрой на листе; нарисована другая квартира'
    rr = res_of('refused', text='Прочитать не удалось')
    before = json.dumps(rr, ensure_ascii=False)
    assert tpr.drugaya_kvartira_v_result(rr, kom, nsv, plan, fit, sh) is None and json.dumps(rr, ensure_ascii=False) == before
    rp = res_of('partial', text='Готово, но проверено не всё')
    tpr.drugaya_kvartira_v_result(rp, kom, nsv, plan, fit, sh)
    assert rp['etazhi']['verdict'] == 'fix'


# ── выключатель ───────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('doc', [None, 'no_block', 'enabled_false', 'enabled_string', 'block_garbage'])
def test_flag_off_result_byte_for_byte(flag, doc):
    kom, nsv, plan, fit, sh = grid(pts=OUT_PTS)
    if doc is None:
        flag.path.write_text('{ битый json', encoding='utf-8')
    elif doc == 'no_block':
        flag({k: v for k, v in REPO_RULES.items() if k != 'drugaya_kvartira'})
    elif doc == 'enabled_false':
        flag({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': False}})
    elif doc == 'enabled_string':
        flag({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': 'true'}})
    else:
        flag({**REPO_RULES, 'drugaya_kvartira': 'вкл'})
    r = res_of()
    before = json.dumps(r, ensure_ascii=False)
    assert tpr.drugaya_kvartira_v_result(r, kom, nsv, plan, fit, sh) is None
    assert json.dumps(r, ensure_ascii=False) == before


def test_v_result_never_raises_on_garbage(flag):
    for args in ((None, None, None, None, None), ({}, {}, {}, {}, 5), ('x', 'y', 1, 2, 3)):
        assert tpr.drugaya_kvartira_v_result(res_of(), *args) is None
    assert tpr.drugaya_kvartira_v_result(None, {}, {}) is None


def test_kak_chernila_is_the_string_sverka_writes():
    kom, nsv, plan, fit, sh = real('kazan-10643283')
    assert nsv['privyazka']['kak'] == tpr.KAK_CHERNILA


def test_new_code_has_no_numeric_thresholds():
    tree = ast.parse(Path(tpr.__file__).read_text(encoding='utf-8'))
    allowed = {0, 1, 2, 3, 100.0}                      # границы доли 0…1, N ≥ 2, округление, см → м; порогов (0,5 / 0,15) в коде нет
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name in ('_pravila_dk', '_dolya', 'dolya_plana_na_liste', 'drugaya_kvartira', 'drugaya_kvartira_v_result'):
            bad = [n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool) and n.value not in allowed]
            assert not bad, (fn.name, bad)


# ── через try_etazhi.nomera_v_result: настоящий вызов места подключения ────────────────────────────────────

def _job(tmp_path, sid):
    j = lambda n: json.loads((DATA / f'{sid}.{n}.json').read_text(encoding='utf-8'))  # noqa: E731
    tab, meta = j('tab'), j('meta')
    wd = tmp_path / 'wd'
    wd.mkdir()
    (wd / 'komnaty.json').write_text(json.dumps({**tab, 'kvartira': {'apartments': meta['N'], 'vzyata': meta['K']}}, ensure_ascii=False), encoding='utf-8')
    return SimpleNamespace(wd=wd, sheet=wd / 'sheet.png'), DATA / f'{sid}.plan.json', DATA / f'{sid}.fit.json'


def test_nomera_v_result_flag_on_kazan_10643283_goes_to_fix_and_off_is_byte_for_byte(tmp_path, flag):
    ctx, plan_p, fit_p = _job(tmp_path, 'kazan-10643283')
    r_on = res_of()
    te.nomera_v_result(ctx, r_on, plan_p, fit_p)
    assert r_on['etazhi']['verdict'] == 'fix' and r_on['etazhi']['rules'][-1]['code'] == 'ДК'
    flag({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': False}})
    r_off, r_base = res_of(), res_of()
    te.nomera_v_result(ctx, r_off, plan_p, fit_p)
    assert json.dumps(r_off, ensure_ascii=False) == json.dumps(r_base, ensure_ascii=False)


@pytest.mark.parametrize('sid', ['spb-10463179', 'kazan-12618633'])
def test_nomera_v_result_flag_on_other_two_sheets_untouched(tmp_path, flag, sid):
    ctx, plan_p, fit_p = _job(tmp_path, sid)
    r, base = res_of(), res_of()
    te.nomera_v_result(ctx, r, plan_p, fit_p)
    assert json.dumps(r, ensure_ascii=False) == json.dumps(base, ensure_ascii=False)
