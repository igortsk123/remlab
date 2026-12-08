"""Проверка кодом «нарисована другая квартира» ПО ПОЛОЖЕНИЮ точек (T-20261130-dk-kontrol цикл 2, совет 116, директор router 30.11): `try_pripiska.drugaya_kvartira` /
`drugaya_kvartira_v_result` (вызов — `try_etazhi.dk_v_result` из `build_result` сразу после `nomera_v_result`), точки всех квартир — `try_etazhi.tochki_kvartir` →
`komnaty.json → kvartira.tochki`. Без сети, моделей и данных DEV (идёт в CI).
`dolya(a)` = доля точек квартиры `a`, легших после подгонки по чернилам (`try_sverka.fit_T`) внутрь комнат плана. Срабатывает: у другой квартиры ≥ 0,6 И у взятой ≤ 0,2; у каждой
считаемой ≥ `min_strok` точек; иначе молчит. Флаги: `enabled` — меняет итог, `ten` — только строка в журнал; оба выкл — всё побайтно как было. Площадного условия нет.
  • синтетика (план-сетка 9 × 6,5 м на листе 1000 × 1000 px, своя подгонка): A|B, A|зеркало A, легли обе / ни одна / середина, < 3 точек, нет подгонки, пороги из json;
  • −контроль: `komnaty.json` на настоящих ответах 8b = побайтно как кодом `c47250cfe`, кроме нового `kvartira.tochki` (только при N ≥ 2); П4 и таблица не тронуты;
  • настоящие данные (`tests/floorplan/data/try_drugaya_kvartira/`): живое bWQn3SF1 и стенды — проходят через `dk_v_result` без падений, при выкл итог побайтно."""
import ast
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import try_etazhi as te  # noqa: E402
import try_pripiska as tpr  # noqa: E402

DATA = Path(__file__).parent / 'data' / 'try_drugaya_kvartira'
REPO_RULES = json.loads(Path(tpr.RULES_PATH).read_text(encoding='utf-8'))
BLOCK = REPO_RULES['drugaya_kvartira']
GRID = [(0, 0, 4, 3), (4, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)]
SHEET = (1000, 1000)
FIT = {'found': 'fit', 'scale_px_per_unit_cm': 0.5, 'shift_px': [100, 100], 'inliers_share_le_3px': 1.0, 'flipy': False, 'rot_deg': 0.0, 'sheet_px': [1000, 1000]}
# план на листе: x 100…550 px, y 100…425 px (50 px на метр) — точки внутри него «легли»
IN = [[200, 200], [400, 200], [200, 350], [450, 350]]
OUT = [[800, 800], [700, 900], [900, 700], [850, 600]]
MIR = [[1200 - x, y] for x, y in IN]                                        # отражение точек A относительно шва x = 600 (зеркальная копия справа от плана)


def _j(sid, name):
    return json.loads((DATA / f'{sid}.{name}.json').read_text(encoding='utf-8'))


def grid_plan():
    walls, rs = [], []
    for i, (x0, y0, x1, y1) in enumerate(GRID):
        rs.append({'id': 'r%d' % (i + 1), 'name': 'Комната', 'polygon': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], 'area': (x1 - x0) * (y1 - y0)})
        for a, b, ext in (((x0, y0), (x1, y0), y0 == 0), ((x1, y0), (x1, y1), x1 >= 9), ((x0, y1), (x1, y1), y1 == 6.5), ((x0, y0), (x0, y1), x0 == 0)):
            walls.append({'id': 'w%d' % (len(walls) + 1), 'from': list(a), 'to': list(b), 'kind': 'exterior' if ext else 'interior'})
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': rs}]}


def kom(t1, t2, vzyata=1):
    """komnaty.json с двумя квартирами листа; `tochki` — точки обеих (только для ДК)."""
    return {'stroki': [], 'kvartira': {'apartments': 2, 'vzyata': vzyata, 'tochki': {'1': t1, '2': t2}}}


def res_of(verdict='ready', rules=None, text='Готово: проверка не нашла, к чему придраться'):
    return {'etazhi': {'reader': 'etazhi', 'verdict': verdict, 'verdictText': text, 'rules': list(rules or [])}, 'panels': []}


def dk(k, fit=FIT, plan=None, R=BLOCK, sheet=SHEET):
    return tpr.drugaya_kvartira(k, plan or grid_plan(), fit, sheet, R)


@pytest.fixture
def flag(tmp_path, monkeypatch):
    """Файл правил во временной папке: как в репозитории, но `enabled` ВКЛ (`ten` выкл); `flag(doc)` перезаписывает."""
    p = tmp_path / 'try-pripiska.json'

    def put(doc):
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')
        monkeypatch.setattr(tpr, 'RULES_PATH', p)
        return p
    put({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, 'enabled': True}})
    put.path = p
    return put


def blok(flag, **kw):
    flag({**REPO_RULES, 'drugaya_kvartira': {**BLOCK, **kw}})


# ── правило в json ───────────────────────────────────────────────────────────────────────────────────────

def test_repo_flags_are_off_and_thresholds_live_in_json():
    assert BLOCK['enabled'] is False and BLOCK['ten'] is True and BLOCK['_why'] and 'совет 117' in BLOCK['_why']       # с цикла 3: тень вкл по умолчанию, итог не трогает; enabled выкл
    assert (BLOCK['min_strok'], BLOCK['dolya_drugoj_ne_menshe'], BLOCK['dolya_vzyatoj_ne_bolshe']) == (3, 0.6, 0.2)       # записано до мерки, на листах не подбиралось
    assert set(BLOCK) == {'_why', 'enabled', 'ten', 'min_strok', 'dolya_drugoj_ne_menshe', 'dolya_vzyatoj_ne_bolshe'}      # площадных ключей нет
    assert not hasattr(tpr, 'ploshchadi_plana')                                                                             # площадного условия в коде нет


def test_switch_registry_knows_both_keys():
    reg = json.loads((ROOT / 'tools' / 'scout' / 'rules' / 'switch-settings.json').read_text(encoding='utf-8'))
    flat = json.dumps(reg, ensure_ascii=False)
    assert 'try-pripiska.json#drugaya_kvartira.enabled' in flat and 'try-pripiska.json#drugaya_kvartira.ten' in flat


# ── склейки: A|B и A|зеркало A, взята 1 и взята 2 ───────────────────────────────────────────────────────

@pytest.mark.parametrize('b', [OUT, MIR], ids=['A|B', 'A|mirrorA'])
def test_spliced_taken_own_is_silent_taken_other_fires(b):
    own = dk(kom(IN, b, vzyata=1))                                       # взята A (она на плане) — молчит
    assert own['srabotalo'] is False and own['dolya'] == {1: [4, 4], 2: [0, 4]} and own['molchit']
    bad = dk(kom(IN, b, vzyata=2))                                       # взята B, план лёг на A — «нарисована другая»
    assert bad['srabotalo'] is True and bad['drugaya'] == 1 and bad['dolya'] == {1: [4, 4], 2: [0, 4]} and bad['molchit'] is None


def test_both_none_and_middle_are_silent():
    assert dk(kom(IN, IN, vzyata=2))['molchit'] == 'легли обе' and not dk(kom(IN, IN, vzyata=2))['srabotalo']        # план накрыл всё / подгонка вырождена
    assert dk(kom(IN, IN, vzyata=1))['srabotalo'] is False
    none = dk(kom(OUT, OUT[::-1], vzyata=2))
    assert none['srabotalo'] is False and none['molchit'] == 'не легла ни одна'
    mid = dk(kom(IN[:2] + OUT[:3], OUT, vzyata=2))                      # у другой 2 из 5 = 0,4 — «середина»
    assert mid['srabotalo'] is False and mid['molchit'] == 'середина — не уверены'
    mid_vz = dk(kom(IN, IN[:2] + OUT[:2], vzyata=2))                    # у взятой 0,5 > 0,2 — не «явно нет»
    assert mid_vz['srabotalo'] is False


def test_less_than_min_strok_is_silent():
    assert dk(kom(IN, OUT[:2], vzyata=2))['srabotalo'] is False                   # у взятой 2 точки — молчит
    assert dk(kom(IN[:2], OUT, vzyata=2)) ['srabotalo'] is False                  # у другой 2 точки — не считается
    r = dk(kom(IN[:2], OUT, vzyata=2))
    assert r['molchit'] == 'нет другой квартиры с достаточным числом точек' and 1 not in r['dolya']
    assert dk(kom(IN[:3], OUT[:3], vzyata=2))['srabotalo'] is True                # ровно 3 — считается


def test_third_apartment_counted_and_best_chosen():
    k = kom(OUT, OUT, vzyata=1)
    k['kvartira']['tochki']['3'] = IN
    d = dk(k)
    assert d['srabotalo'] is True and d['drugaya'] == 3 and set(d['dolya']) == {1, 2, 3}


def test_no_fit_flipped_rotated_weak_or_no_sheet_is_silent_with_reason():
    k = kom(IN, OUT, vzyata=2)
    for fit in (None, {**FIT, 'found': 'none'}, {**FIT, 'flipy': True}, {**FIT, 'rot_deg': 5.0}, {**FIT, 'inliers_share_le_3px': 0.3}, {**FIT, 'scale_px_per_unit_cm': 0}):
        d = dk(k, fit=fit)
        assert d['srabotalo'] is False and d['molchit'] == 'нет надёжной подгонки плана к чернилам листа', fit
    assert dk(k, sheet=None)['molchit'] == 'размер листа неизвестен'
    assert dk(k, plan={'units': 'm', 'levels': [{'rooms': []}]})['molchit'] == 'в плане нет комнат'
    assert dk(k, plan={'units': 'парсек', 'levels': [{'rooms': []}]})['molchit'] == 'единицы плана неизвестны'


def test_thresholds_come_from_json():
    k = kom(IN[:3] + OUT[:2], OUT, vzyata=2)                                      # у другой 3 из 5 = 0,6 — РОВНО порог (нестрого «≥»)
    assert dk(k)['srabotalo'] is True
    assert dk(k, R={**BLOCK, 'dolya_drugoj_ne_menshe': 0.61})['srabotalo'] is False
    k2 = kom(IN, IN[:1] + OUT[:4], vzyata=2)                                      # у взятой 1 из 5 = 0,2 — РОВНО порог («≤»)
    assert dk(k2)['srabotalo'] is True
    assert dk(k2, R={**BLOCK, 'dolya_vzyatoj_ne_bolshe': 0.19})['srabotalo'] is False
    assert dk(kom(IN, OUT, vzyata=2), R={**BLOCK, 'min_strok': 5})['srabotalo'] is False


def test_garbage_input_is_none_or_silent():
    plan = grid_plan()
    for k in (None, {}, {'kvartira': None}, {'kvartira': {'vzyata': 1}}, {'kvartira': {'vzyata': 1, 'tochki': 'x'}}, {'kvartira': {'vzyata': 9, 'tochki': {'1': IN}}}):
        assert tpr.drugaya_kvartira(k, plan, FIT, SHEET, BLOCK) is None, k
    g = tpr.drugaya_kvartira({'kvartira': {'vzyata': 1, 'tochki': {'1': [[1]], '2': 5}}}, plan, FIT, SHEET, BLOCK)       # мусорные точки — пусто, молчит
    assert g['srabotalo'] is False and g['dolya'] == {}
    assert tpr.drugaya_kvartira(kom(IN, OUT), plan, FIT, SHEET, {}) is None                  # порогов в json нет — молчит
    assert tpr.drugaya_kvartira(kom(IN, OUT), plan, FIT, SHEET, {**BLOCK, 'min_strok': 0}) is None
    assert tpr.drugaya_kvartira(kom(IN, OUT), plan, FIT, SHEET, {**BLOCK, 'dolya_vzyatoj_ne_bolshe': 2}) is None
    assert tpr.drugaya_kvartira(kom(IN, OUT), None, FIT, SHEET, BLOCK)['molchit']
    d = tpr.drugaya_kvartira(kom([[1, 'x'], [float('nan'), 2]] + IN[:3], OUT, vzyata=2), plan, FIT, SHEET, BLOCK)
    assert d['dolya'][1] == [3, 3]                                                          # мусорные точки пропущены


def test_stroka_zhurnala_format():
    d = dk(kom(OUT, IN, vzyata=1))
    assert tpr.stroka_zhurnala(d) == 'ДК: взята 1: 0/4; кв. 2: 4/4 | привязка: по чернилам | вывод: другая (нарисована кв. 2, взята 1)'
    assert tpr.stroka_zhurnala(dk(kom(IN, OUT, vzyata=1))) == 'ДК: взята 1: 4/4; кв. 2: 0/4 | привязка: по чернилам | вывод: своя (взятая легла)'
    assert tpr.stroka_zhurnala(None) is None
    # порядок: взятая первой, потом остальные по номеру; доли — «легло/точек» у каждой
    k = kom(IN[:3] + OUT[:2], OUT[:4], vzyata=2)
    k['kvartira']['tochki']['3'] = IN
    assert tpr.stroka_zhurnala(dk(k)).startswith('ДК: взята 2: 0/4; кв. 1: 3/5; кв. 3: 4/4 | привязка: по чернилам | вывод: ')


def test_vyvod_words_for_every_case():
    """Вывод строки тени — одно слово: другая / своя / середина / не легла (+ обе / мало точек / нет подгонки / нет данных)."""
    cases = {
        'другая': dk(kom(IN, OUT, vzyata=2)),
        'своя': dk(kom(IN, OUT, vzyata=1)),
        'середина': dk(kom(IN[:2] + OUT[:3], OUT, vzyata=2)),
        'не легла': dk(kom(OUT, OUT[::-1], vzyata=2)),
        'обе': dk(kom(IN, IN, vzyata=2)),
        'мало точек': dk(kom(IN[:2], OUT, vzyata=2)),
        'нет подгонки': dk(kom(IN, OUT, vzyata=2), fit=None),
        'нет данных': dk(kom(IN, OUT, vzyata=2), sheet=None),
    }
    for word, d in cases.items():
        assert d['vyvod'] == word, (word, d)
        assert ('| вывод: %s (' % word) in tpr.stroka_zhurnala(d)
    assert cases['другая']['srabotalo'] is True and all(not d['srabotalo'] for w, d in cases.items() if w != 'другая')
    mid_vz = dk(kom(IN, IN[:2] + OUT[:2], vzyata=2))                                    # у взятой 0,5, у другой 1,0 — обе
    assert mid_vz['vyvod'] == 'обе'
    mid_own = dk(kom(IN[:1] + OUT[:3], OUT, vzyata=1))                                  # у взятой 0,25 (между 0,2 и 0,6), другой нет — середина, не «своя»
    assert mid_own['vyvod'] == 'середина' and not mid_own['srabotalo']


def test_privyazka_and_dolya_shown_when_no_fit():
    """Нет подгонки — доли не считались («—/N»), вид привязки назван, причина в скобках; точки считаются и без подгонки."""
    s = tpr.stroka_zhurnala(dk(kom(IN, OUT[:3], vzyata=2), fit=None))
    assert s == 'ДК: взята 2: —/3; кв. 1: —/4 | привязка: нет подгонки | вывод: нет подгонки (нет надёжной подгонки плана к чернилам листа)'
    s2 = tpr.stroka_zhurnala(dk(kom(IN, OUT[:2], vzyata=2)))                              # у взятой 2 точки < min_strok — «—/2», у другой посчитано
    assert s2.startswith('ДК: взята 2: —/2; кв. 1: 4/4 | привязка: по чернилам | вывод: мало точек')
    s3 = tpr.stroka_zhurnala(dk(kom(IN, OUT, vzyata=2), plan={'units': 'парсек', 'levels': []}))
    assert 'привязка: не определена' in s3 and 'вывод: нет данных' in s3


def test_vid_privyazki_is_one_place():
    assert tpr.vid_privyazki({'ax': 1}) == 'по чернилам' and tpr.vid_privyazki(None) == 'нет подгонки'
    src = Path(te.__file__).read_text(encoding='utf-8')
    assert 'вывод:' not in src and 'привязка:' not in src                                  # строки тени в try_etazhi нет — только вызов stroka_zhurnala
    tree = ast.parse(src)
    fn = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'dk_v_result'][0]
    assert 'stroka_zhurnala' in ast.get_source_segment(src, fn)


# ── v_result: итог, выключатели, ten ─────────────────────────────────────────────────────────────────────

def test_enabled_changes_verdict_ten_only_logs(flag):
    k, plan = kom(OUT, IN, vzyata=1), grid_plan()
    r = res_of()
    d = tpr.drugaya_kvartira_v_result(r, k, plan, FIT, SHEET)
    assert d['srabotalo'] and r['etazhi']['verdict'] == 'fix' and r['etazhi']['verdictText'] == 'На правку: нарисована другая квартира'
    assert r['etazhi']['rules'] == [{'code': 'ДК', 'text': 'нарисована другая квартира'}]
    blok(flag, enabled=False, ten=True)                                                      # только тень: считает, итог не трогает
    r2 = res_of()
    d2 = tpr.drugaya_kvartira_v_result(r2, k, plan, FIT, SHEET)
    assert d2['srabotalo'] and json.dumps(r2, ensure_ascii=False) == json.dumps(res_of(), ensure_ascii=False)
    assert tpr.ten_vklyuchena() is True and tpr.dk_vklyucheno() is True


@pytest.mark.parametrize('doc', [None, 'no_block', 'both_false', 'string', 'garbage'])
def test_both_off_result_byte_for_byte_and_nothing_computed(flag, doc, monkeypatch):
    if doc is None:
        flag.path.write_text('{ битый json', encoding='utf-8')
    elif doc == 'no_block':
        flag({k: v for k, v in REPO_RULES.items() if k != 'drugaya_kvartira'})
    elif doc == 'both_false':
        blok(flag, enabled=False, ten=False)
    elif doc == 'string':
        blok(flag, enabled='true', ten='true')
    else:
        flag({**REPO_RULES, 'drugaya_kvartira': 'вкл'})
    monkeypatch.setattr(tpr, 'drugaya_kvartira', lambda *a, **k: (_ for _ in ()).throw(AssertionError('при выкл не считать')))
    r = res_of()
    before = json.dumps(r, ensure_ascii=False)
    assert tpr.drugaya_kvartira_v_result(r, kom(OUT, IN), grid_plan(), FIT, SHEET) is None
    assert json.dumps(r, ensure_ascii=False) == before


def test_fix_adds_reason_refused_untouched_dk_not_doubled(flag):
    k, plan = kom(OUT, IN, vzyata=1), grid_plan()
    r = res_of('fix', [{'code': 'П7', 'text': 'площадь комнаты не сходится с цифрой на листе'}], 'На правку: площадь комнаты не сходится с цифрой на листе')
    tpr.drugaya_kvartira_v_result(r, k, plan, FIT, SHEET)
    tpr.drugaya_kvartira_v_result(r, k, plan, FIT, SHEET)                                    # повтор не дублирует
    e = r['etazhi']
    assert [x['code'] for x in e['rules']] == ['П7', 'ДК'] and e['verdict'] == 'fix'
    assert e['verdictText'] == 'На правку: площадь комнаты не сходится с цифрой на листе; нарисована другая квартира'
    rr = res_of('refused', text='Прочитать не удалось')
    before = json.dumps(rr, ensure_ascii=False)
    tpr.drugaya_kvartira_v_result(rr, k, plan, FIT, SHEET)
    assert json.dumps(rr, ensure_ascii=False) == before
    rp = res_of('partial', text='Готово, но проверено не всё')
    tpr.drugaya_kvartira_v_result(rp, k, plan, FIT, SHEET)
    assert rp['etazhi']['verdict'] == 'fix'


def test_v_result_never_raises_on_garbage(flag):
    for args in ((None, None, None, None), ({}, {}, {}, 5), ('x', 1, 'f', 'z'), ({'kvartira': {'tochki': 5}}, {'levels': 7}, FIT, SHEET)):
        assert tpr.drugaya_kvartira_v_result(res_of(), *args) is None
    assert tpr.drugaya_kvartira_v_result(None, {}, {}, None, None) is None


# ── вызов: dk_v_result из build_result, файлы на диске ───────────────────────────────────────────────────

def _wd(tmp_path, k):
    wd = tmp_path / 'wd'
    wd.mkdir(parents=True, exist_ok=True)
    (wd / 'komnaty.json').write_text(json.dumps(k, ensure_ascii=False), encoding='utf-8')
    (wd / 'plan.json').write_text(json.dumps(grid_plan()), encoding='utf-8')
    (wd / 'fit.json').write_text(json.dumps(FIT), encoding='utf-8')
    return SimpleNamespace(wd=wd, sheet=wd / 'sheet.png'), wd / 'plan.json', wd / 'fit.json'


def test_dk_v_result_modes_through_files(tmp_path, flag, monkeypatch):
    ctx, plan, fit = _wd(tmp_path, kom(OUT, IN, vzyata=1))
    logs = []
    monkeypatch.setattr(te, 'log', lambda m: logs.append(m))
    blok(flag, enabled=True, ten=False)
    r = res_of()
    te.dk_v_result(ctx, r, plan, fit)                                                        # enabled без ten: итог «на правку», журнал молчит
    assert r['etazhi']['verdict'] == 'fix' and logs == []
    blok(flag, enabled=False, ten=True)                                                       # ten: итог тот же, одна строка в журнал
    r2 = res_of()
    te.dk_v_result(ctx, r2, plan, fit)
    assert json.dumps(r2, ensure_ascii=False) == json.dumps(res_of(), ensure_ascii=False)
    assert logs == ['ДК: взята 1: 0/4; кв. 2: 4/4 | привязка: по чернилам | вывод: другая (нарисована кв. 2, взята 1)']
    blok(flag, enabled=False, ten=False)                                                      # оба выкл: ни итога, ни журнала, файлы не читаются
    logs.clear()
    r3 = res_of()
    te.dk_v_result(SimpleNamespace(wd=tmp_path / 'net', sheet=None), r3, tmp_path / 'net.json', tmp_path / 'net2.json')
    te.dk_v_result(ctx, r3, plan, fit)
    assert json.dumps(r3, ensure_ascii=False) == json.dumps(res_of(), ensure_ascii=False) and logs == []
    blok(flag, enabled=True, ten=True)                                                        # оба: итог меняется и строка есть
    r4 = res_of()
    te.dk_v_result(ctx, r4, plan, fit)
    assert r4['etazhi']['verdict'] == 'fix' and len(logs) == 1


def test_dk_v_result_no_fit_file_is_silent_reason_in_log(tmp_path, flag, monkeypatch):
    ctx, plan, _fit = _wd(tmp_path, kom(OUT, IN, vzyata=1))
    blok(flag, enabled=True, ten=True)
    logs = []
    monkeypatch.setattr(te, 'log', lambda m: logs.append(m))
    r = res_of()
    te.dk_v_result(ctx, r, plan, None)
    assert json.dumps(r, ensure_ascii=False) == json.dumps(res_of(), ensure_ascii=False)
    assert logs == ['ДК: взята 1: —/4; кв. 2: —/4 | привязка: нет подгонки | вывод: нет подгонки (нет надёжной подгонки плана к чернилам листа)']


def test_repo_default_ten_on_enabled_off_result_and_komnaty_byte_for_byte(tmp_path, monkeypatch):
    """−контроль цикла 3: правила из РЕПОЗИТОРИЯ как есть (ten вкл, enabled выкл) — итог листа и komnaty.json побайтно как на 671ce1afa; в журнал ровно одна строка тени."""
    monkeypatch.setattr(tpr, 'RULES_PATH', Path(tpr.RULES_PATH))
    assert tpr._pravila_dk()['ten'] is True and tpr._pravila_dk()['enabled'] is False
    ctx, plan, fit = _wd(tmp_path, kom(OUT, IN, vzyata=1))
    kb, pb, fb = (ctx.wd / 'komnaty.json').read_bytes(), plan.read_bytes(), fit.read_bytes()
    logs = []
    monkeypatch.setattr(te, 'log', lambda m: logs.append(m))
    for verdict in ('ready', 'partial', 'fix', 'refused'):
        r = res_of(verdict)
        before = json.dumps(r, ensure_ascii=False)
        te.dk_v_result(ctx, r, plan, fit)
        assert json.dumps(r, ensure_ascii=False) == before
    assert len(logs) == 4 and all(s.startswith('ДК: взята 1: 0/4; кв. 2: 4/4 | привязка: по чернилам | вывод: другая') for s in logs)
    assert (ctx.wd / 'komnaty.json').read_bytes() == kb and plan.read_bytes() == pb and fit.read_bytes() == fb
    logs.clear()                                                                              # лист с одной квартирой (нет tochki) — тень молчит
    one = {'stroki': [], 'kvartira': {'apartments': 1, 'vzyata': 1}}
    ctx1, plan1, fit1 = _wd(tmp_path / 'one', one)
    te.dk_v_result(ctx1, res_of(), plan1, fit1)
    te.dk_v_result(SimpleNamespace(wd=tmp_path / 'net', sheet=None), res_of(), plan1, fit1)
    assert logs == []


def test_dk_v_result_failure_does_not_drop_result(tmp_path, flag, monkeypatch):
    ctx, plan, fit = _wd(tmp_path, kom(OUT, IN, vzyata=1))
    r = res_of()
    before = json.dumps(r, ensure_ascii=False)
    te.dk_v_result(ctx, r, tmp_path / 'net-takogo-plana.json', fit)
    assert json.dumps(r, ensure_ascii=False) == before
    monkeypatch.setattr(tpr, 'drugaya_kvartira_v_result', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('сбой')))
    te.dk_v_result(ctx, r, plan, fit)
    assert json.dumps(r, ensure_ascii=False) == before
    te.dk_v_result(SimpleNamespace(wd=tmp_path / 'pusto', sheet=None), r, plan, fit)         # нет komnaty.json — молчит
    assert json.dumps(r, ensure_ascii=False) == before


def test_build_result_calls_dk_once_after_numbers_with_fit():
    src = Path(te.__file__).read_text(encoding='utf-8')
    tree = ast.parse(src)
    fn = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert 'try_pripiska' not in ast.get_source_segment(src, fn['nomera_v_result'])
    calls = [n for n in ast.walk(fn['build_result']) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    names = [c.func.id for c in calls]
    assert names.count('dk_v_result') == 1 and names.index('nomera_v_result') < names.index('dk_v_result')
    dkc = [c for c in calls if c.func.id == 'dk_v_result'][0]
    assert len(dkc.args) == 4                                                                # (ctx, res, план до правок, fit)


# ── точки всех квартир в komnaty.json и −контроль ────────────────────────────────────────────────────────

def _komnaty(sid, tmp_path):
    src = json.loads((DATA / f'8b-{sid}.json').read_text(encoding='utf-8'))
    wd = tmp_path / sid
    wd.mkdir()
    (wd / 'sheet.png').write_bytes(b'x')
    ctx = SimpleNamespace(wd=wd, sheet=wd / 'sheet.png', listing_text='', vdir=wd / 'nosnap', runs_base=None, t={}, run=wd / 'run', sid='try-1')
    te.komnaty_step(ctx, {'rooms': [], 'dims': [], 'totals': []}, lambda c, s=src: s, lambda c, l: None, ocr='kesh', ocr_lines=lambda c, run=True: None)
    return src, json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))


def test_imena_novye_pravila_na_zolotom_otvete(tmp_path, monkeypatch):
    """Правила имён (совет 123) на настоящем ответе 8b kazan-10643283: две лоджии «A/B» с B≈0,5·A и санузлы без подписи получают имя; остальное — как в золоте."""
    import komnaty_tablica as KT
    d = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))                           # на /try ВЫКЛ (TG 4528/4562) — тест включает сам
    for k in ('ulica_po_privedennoj', 'bez_podpisi_po_pravilam'):
        d[k] = dict(d[k], enabled=True)
    (tmp_path / 'imena.json').write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(KT, 'IMENA_PATH', tmp_path / 'imena.json')
    _src, got = _komnaty('kazan-10643283', tmp_path)
    gold = json.loads((DATA / 'zoloto-komnaty-kazan-10643283.json').read_text(encoding='utf-8'))
    ime = {r['nomer']: r['nazvanie'] for r in got['stroki']}
    gim = {r['nomer']: r['nazvanie'] for r in gold['stroki']}
    assert [ime[n] for n in (4, 5, 8, 9)] == ['Санузел', 'Туалет', 'Лоджия', 'Лоджия']
    assert all(ime[n] == gim[n] for n in ime if n not in (4, 5, 8, 9))
    assert [r['ulica'] for r in got['stroki'] if r['nomer'] in (8, 9)] == [True, True] and all(r['koef'] == 0.5 for r in got['stroki'] if r['nomer'] in (8, 9))


@pytest.mark.parametrize('sid', ['spb-10463179', 'kazan-10643283', 'kazan-12618633', 'kazan-14425754'])
def test_komnaty_json_byte_for_byte_as_c47250cfe_except_tochki(tmp_path, sid, monkeypatch):
    """−контроль: золото — komnaty.json, который кодом `c47250cfe` получился из того же ответа 8b. N ≥ 2: отличается ТОЛЬКО `kvartira.tochki`; N = 1: файл побайтно.
    Проверяется выбор квартиры, а не имена: правила имён T-20261130-dver-balkona (балкон по двум площадям, имя без подписи) выключены — их итог на этом же ответе смотрит
    test_imena_novye_pravila_na_zolotom_otvete (выкл = побайтно как до них)."""
    import komnaty_tablica as kt
    monkeypatch.setattr(kt, 'ulica_po_privedennoj', lambda R=None: {})
    monkeypatch.setattr(kt, 'bez_podpisi_po_pravilam', lambda R=None: False)
    src, got = _komnaty(sid, tmp_path)
    gold = json.loads((DATA / f'zoloto-komnaty-{sid}.json').read_text(encoding='utf-8'))
    if src.get('apartments', 1) >= 2:
        t = got['kvartira'].pop('tochki')
        assert t and set(t) <= {'1', '2', '3'} and all(len(p) == 2 for pts in t.values() for p in pts)
    else:
        assert 'kvartira' not in got
    for d in (got, gold):                                                       # версия правил и флаг OCR — свойство боевого komnaty_rules.json, не вывода: флаг меняют без падений (урок 1140, TG 2516)
        d.pop('pravila', None)
        d.pop('proverka_ocr', None)
    assert json.dumps(got, ensure_ascii=False, sort_keys=True) == json.dumps(gold, ensure_ascii=False, sort_keys=True)


def test_tochki_kvartir_all_apartments_and_input_untouched():
    src = json.loads((DATA / '8b-spb-10463179.json').read_text(encoding='utf-8'))
    before = json.dumps(src, ensure_ascii=False, sort_keys=True)
    t = te.tochki_kvartir(src)
    assert set(t) == {'1', '2'} and sum(len(v) for v in t.values()) == sum(1 for r in src['rooms'] if r.get('pt'))
    assert json.dumps(src, ensure_ascii=False, sort_keys=True) == before
    assert te.tochki_kvartir(None) == {} and te.tochki_kvartir({'rooms': [{'pt': 'x'}, {'name': 'a'}]}) == {}


# ── настоящие данные: живое bWQn3SF1 ─────────────────────────────────────────────────────────────────────

def test_real_live_task_through_dk_v_result_off_is_byte_for_byte(tmp_path, flag):
    """Боевое задание bWQn3SF1 (прод bb29bba7c): его komnaty.json — до цикла 2, `tochki` нет → ДК молчит при любых флагах; выкл — побайтно."""
    wd = tmp_path / 'wd'
    wd.mkdir()
    k = _j('live-bWQn3SF1', 'komnaty')
    assert 'tochki' not in k['kvartira']
    (wd / 'komnaty.json').write_text(json.dumps(k, ensure_ascii=False), encoding='utf-8')
    ctx = SimpleNamespace(wd=wd, sheet=wd / 'sheet.png')
    blok(flag, enabled=True, ten=True)
    r = res_of()
    te.dk_v_result(ctx, r, DATA / 'live-bWQn3SF1.plan.json', DATA / 'live-bWQn3SF1.fit.json')
    assert json.dumps(r, ensure_ascii=False) == json.dumps(res_of(), ensure_ascii=False)


def test_new_code_has_no_numeric_thresholds():
    tree = ast.parse(Path(tpr.__file__).read_text(encoding='utf-8'))
    allowed = {0, 1, 2}                                # границы доли 0…1, «≥ 2», индексы пары (x, y), размер листа; порогов (0,6 / 0,2 / 3) в коде нет — они в try-pripiska.json
    allowed_big = {1000.0}                             # сетка 0…1000 листа Gemini — единица измерения, не порог
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name in ('_pravila_dk', 'dk_vklyucheno', 'ten_vklyuchena', '_dolya', 'tochki_po_kvartiram', 'drugaya_kvartira', 'stroka_zhurnala',
                                                           'drugaya_kvartira_v_result'):
            bad = [n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool)
                   and n.value not in allowed and n.value not in allowed_big]
            assert not bad, (fn.name, bad)
