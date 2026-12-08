"""Балкон по двум площадям и имена комнатам без подписи (T-20261130-dver-balkona, ответ советника 123 § 3–4; владелец TG 2730/2732/2744: «если пишут — стоит включить»).
Без сети, моделей и данных DEV (CI, job planner). Сначала «плохой ловится» (нашли — иначе дыра FgdM8: у дроби «4.1/2.1» `area_m2` пусто и балкон пропадал), потом «хороший молчит».
  правка 1 `komnaty_tablica.dve_ploshchadi` / `build`: две площади → ploshchad (большая) / privedennaya / koef / ulica, только у строк комнат (итог «31.1 / 61.7 (63.8)» — нет);
  правка 2 `try_etazhi.stroki_po_chitatelyu` + правка 3 `plan_pravila.pometit_ulicu`: строка ↔ комната плана по большей ИЛИ меньшей площади, одна пометка `use: balcony`;
  правка 4 `neutral_names.po_pravilam_bez_podpisi` / `imya_po_vidu`: Прихожая/Коридор/сантехника комнатам без подписи при любом флаге слов; подписанное — не трогаем;
  правка 5 выключатели `etazhi/rules/imena.json` (`ulica_po_privedennoj`, `bez_podpisi_po_pravilam`): выкл — побайтно как до правила."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import komnaty_tablica as KT  # noqa: E402
import plan_pravila as PP  # noqa: E402
import try_etazhi as TE  # noqa: E402

OFF = {'enabled': False}


def l5(*rooms):
    return {'rooms': [dict({'name': None, 'type': 'other', 'area_m2': None, 'area_text': None, 'area_reduced_text': None}, **r) for r in rooms], 'dims': [], 'totals': {}}


def tabl(rooms):
    return KT.build(l5(*rooms), [], R=KT.rules())


def vykl(tmp_path, monkeypatch, **kw):
    """Файл правил имён с выключенными переключателями `kw` (imena.json ключ → False), остальное как в боевом."""
    d = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))
    for k in kw:
        d[k] = {'enabled': False}
    f = tmp_path / 'imena.json'
    f.write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(KT, 'IMENA_PATH', f)
    monkeypatch.setattr(PP, 'dva_tualeta_vklyucheno', lambda: True)             # «два туалета» тоже выключено (TG 4562)


@pytest.fixture(autouse=True)
def _imena_vklyucheny(tmp_path_factory, monkeypatch):
    """На /try имена кодом выключены (владелец TG 4528, 4562–4570) — тесты поведения включают их сами в копии imena.json."""
    d = json.loads(KT.IMENA_PATH.read_text(encoding='utf-8'))
    for k in ('ulica_po_privedennoj', 'bez_podpisi_po_pravilam', 'ulica_bez_ploshchadi'):
        d[k] = dict(d[k], enabled=True)
    f = tmp_path_factory.mktemp('imena') / 'imena.json'
    f.write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(KT, 'IMENA_PATH', f)
    monkeypatch.setattr(PP, 'dva_tualeta_vklyucheno', lambda: True)             # «два туалета» тоже выключено (TG 4562)


def test_pravila_vykl_i_u_kazhdogo_poroga_why():
    d = json.loads((ROOT / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'imena.json').read_text(encoding='utf-8'))      # живой файл, не копия фикстуры
    for k in ('ulica_po_privedennoj', 'bez_podpisi_po_pravilam'):
        assert d[k]['enabled'] is False and d['_why_' + k] and 'TG 4562' in d['_why_vykl_0812']
    u = d['ulica_po_privedennoj']
    assert u['polosa'] == [0.25, 0.55] and u['_polosa_why'] and u['_lodzhiya_ot_why']
    assert KT.ulica_po_privedennoj() and KT.bez_podpisi_po_pravilam() is True


# ── правка 1: плохой лист ловится ───────────────────────────────────────────
@pytest.mark.parametrize('text, reduced, big, small, imya', [
    ('4.1/2.1', None, 4.1, 2.1, 'Лоджия'),                 # FgdM8: area_m2 пусто, дробь в тексте → лоджия (≈ 0,5)
    ('4.1 / 2.1 м²', None, 4.1, 2.1, 'Лоджия'),
    ('1,54/0,46', None, 1.54, 0.46, 'Балкон'),             # ≈ 0,3 → балкон
    ('7,2/2,4', None, 7.2, 2.4, 'Балкон'),
    ('4,48 (1,34)', None, 4.48, 1.34, 'Балкон'),            # приведённая в скобках
    ('1.98', '3.95', 3.95, 1.98, 'Лоджия'),                 # «1.98 | red 3.95» — порядок перепутан: большая площадь всё равно 3,95
    ('4.1/2.1', '2.1', 4.1, 2.1, 'Лоджия'),                 # читатель дал и дробь, и приведённую
])
def test_plohoj_lovitsya_dve_ploshchadi(text, reduced, big, small, imya):
    dv = KT.dve_ploshchadi(text, reduced)
    assert dv and dv['A'] == big and dv['B'] == small and KT.dve_v_polose(dv) and KT.imya_ulicy(dv) == imya


def test_plohoj_lovitsya_v_tablice_komnat_FgdM8():
    t = tabl([{'name': 'Кухня', 'type': 'kitchen', 'area_m2': 13.4, 'area_text': '13.4'}, {'type': 'balcony', 'area_text': '4.1/2.1'}, {'type': 'wc', 'area_m2': 1.5, 'area_text': '1.5'}])
    k = t['stroki'][1]
    assert k['ulica'] is True and k['ploshchad']['znach'] == 4.1 and k['privedennaya'] == 2.1 and k['koef'] == 0.512 and k['nazvanie'] == 'Лоджия'
    assert 'koef' not in t['stroki'][0] and t['stroki'][0]['ulica'] is False and t['stroki'][2]['ulica'] is False


def test_perepytan_poryadok_ploshchad_stroki_bolshaya():
    k = tabl([{'type': 'balcony', 'area_text': '1.98', 'area_reduced_text': '3.95'}])['stroki'][0]
    assert k['ulica'] is True and k['ploshchad']['znach'] == 3.95 and k['privedennaya'] == 1.98


# ── правка 1: хороший молчит ────────────────────────────────────────────────
@pytest.mark.parametrize('text, reduced', [
    ('2 31.1 / 61.7 (63.8)', None),         # строка итогов листа: «жилая / общая (…)» — не комната
    ('31.1 / 61.7 (63.8)', None),
    ('4,1×2,1', None),                       # размеры, не пара площадей
    ('2/9', None),                           # этажность
    ('13.0', None),                          # одна площадь
    ('4.1/4.1', None),                       # равные числа
    ('9/3', None),                           # два целых — этаж/дом, не площади
    (None, None), ('', '2.1'),
])
def test_horoshij_molchit_ne_para(text, reduced):
    assert KT.dve_ploshchadi(text, reduced) is None


def test_horoshij_molchit_vne_polosy_i_s_imenem():
    assert KT.dve_ploshchadi('13.0/9.0') and KT.dve_v_polose(KT.dve_ploshchadi('13.0/9.0')) is None      # 0,69 — вне полосы 0,25–0,55
    assert KT.dve_v_polose(KT.dve_ploshchadi('20/3.0')) is None                                          # 0,15
    t = tabl([{'name': 'Сплит-рум', 'type': 'storage', 'area_m2': 0.77, 'area_text': '0.77', 'area_reduced_text': '0.39'}])
    k = t['stroki'][0]
    assert k['ulica'] is False and 'koef' not in k and k['nazvanie'] == 'Сплит-рум'                       # имя на листе — вид и имя как были
    k = tabl([{'name': 'Спальня', 'type': 'bedroom', 'area_m2': 13.0, 'area_text': '13.0/9.0'}])['stroki'][0]
    assert k['ulica'] is False and k['nazvanie'] == 'Спальня'


def test_vyklyuchatel_ulica_po_privedennoj_pobajtno(tmp_path, monkeypatch):
    rooms = [{'name': 'Кухня', 'type': 'kitchen', 'area_m2': 13.4, 'area_text': '13.4'}, {'type': 'other', 'area_text': '4.1/2.1'}, {'type': 'wc', 'area_m2': 1.5, 'area_text': '1.5'}]
    vykl(tmp_path, monkeypatch, ulica_po_privedennoj=1, bez_podpisi_po_pravilam=1)
    k = tabl(rooms)['stroki'][1]
    assert k['ulica'] is False and 'koef' not in k and 'privedennaya' not in k and k['nazvanie'] == 'Помещение 2' and KT.ulica_po_privedennoj() == {}


# ── правки 2–3: строка ↔ комната плана, одна пометка use ─────────────────────
def plan_fgdm8(imena=(' 4', ' 3'), ceiling=None):
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return {'version': 'plan.v1', 'units': 'm', 'levels': [{'id': 'L0', 'walls': [], 'openings': [], 'rooms': [
        {'id': 'r1', 'name': 'Общая комната', 'polygon': sq(0, 1, 4, 7), 'area': 19.4},
        {'id': 'r7', 'name': imena[0], 'polygon': sq(3, 0, 7, 1), 'area': 4.1, **({'ceiling': ceiling} if ceiling is not None else {})},
        {'id': 'r6', 'name': imena[1], 'polygon': sq(4, 6, 11, 7), 'area': 13.0}]}]}


L5_FGDM8 = l5({'name': 'Общая комната', 'type': 'living', 'area_m2': 19.4, 'area_text': '19.4'}, {'type': 'balcony', 'area_text': '4.1/2.1'},
              {'type': 'hall', 'area_m2': 13.0, 'area_text': '13.0'})


def test_stroki_po_chitatelyu_nahodyat_balkon_po_bolshoj_ploshchadi(tmp_path):
    st = TE.stroki_po_chitatelyu(plan_fgdm8(), L5_FGDM8, tmp_path)
    assert st['r7']['ulica'] is True and st['r7']['imya'] == 'Лоджия' and st['r7']['koef'] == 0.512 and st['r7']['dve'] == '4,1/2,1'
    assert 'r1' not in st and 'r6' not in st or all(not v.get('ulica') for k, v in st.items() if k != 'r7')   # подписанная — не уличная


def test_stroki_po_chitatelyu_po_menshej_ploshchadi_terrasa_22_09(tmp_path):
    """«Терраса 6.63/22.09»: строка 6,63, комната плана 22,09 — связываем по любому из двух чисел."""
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    plan = {'units': 'm', 'levels': [{'rooms': [{'id': 'r_t', 'name': ' 9', 'polygon': sq(0, 0, 5, 4), 'area': 22.09}, {'id': 'r_k', 'name': 'Кухня', 'polygon': sq(5, 0, 9, 4), 'area': 7.64}]}]}
    st = TE.stroki_po_chitatelyu(plan, l5({'name': 'Терраса', 'type': 'balcony', 'area_m2': 6.63, 'area_text': '6.63/22.09'}, {'name': 'Кухня', 'type': 'kitchen', 'area_m2': 7.64, 'area_text': '7.64'}), tmp_path)
    assert st['r_t']['ulica'] is True and not st.get('r_k', {}).get('ulica')


def test_stroki_neodnoznachno_ne_berem(tmp_path):
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    plan = {'units': 'm', 'levels': [{'rooms': [{'id': 'a', 'name': ' 1', 'polygon': sq(0, 0, 2, 2), 'area': 4.1}, {'id': 'b', 'name': ' 2', 'polygon': sq(2, 0, 4, 2), 'area': 4.1}]}]}
    assert TE.stroki_po_chitatelyu(plan, l5({'type': 'balcony', 'area_text': '4.1/2.1'}), tmp_path) == {}      # две комнаты одной площади — не гадаем
    plan2 = {'units': 'm', 'levels': [{'rooms': [{'id': 'a', 'name': ' 1', 'polygon': sq(0, 0, 2, 2), 'area': 4.1}]}]}
    assert TE.stroki_po_chitatelyu(plan2, l5({'type': 'balcony', 'area_text': '4.1/2.1'}, {'type': 'living', 'area_m2': 4.1, 'area_text': '4.1'}), tmp_path) == {}   # другая подпись с той же площадью


def test_pometka_use_i_imya_odnoj_pravkoj_do_pravil_plana(tmp_path):
    plan = plan_fgdm8()
    raw = json.dumps(plan, sort_keys=True)
    notes = []
    st = TE.stroki_po_chitatelyu(plan, L5_FGDM8, tmp_path)
    p = PP.pometit_ulicu(plan, st, notes)
    assert json.dumps(plan, sort_keys=True) == raw and p is not plan
    r7 = next(r for r in p['levels'][0]['rooms'] if r['id'] == 'r7')
    assert r7['use'] == 'balcony' and r7['name'] == 'Лоджия' and len(notes) == 1 and 'use=balcony' in notes[0] and '4,1/2,1' in notes[0]
    again = PP.pometit_ulicu(p, st, [])
    assert again is p                                                                                          # повторно — тот же объект (идемпотентно)


def test_uzhe_ulichnaya_ne_trogaem_pobajtno(tmp_path):
    for plan in (plan_fgdm8(imena=('Балкон', ' 3')), plan_fgdm8(imena=('Лоджия', ' 3'))):
        st = TE.stroki_po_chitatelyu(plan, L5_FGDM8, tmp_path)
        assert PP.pometit_ulicu(plan, st, []) is plan                                                          # у Opus уже уличная (слово в имени) — как было
    plan = plan_fgdm8(ceiling=False)                                                                           # ceiling:false — уличная без слова: use не ставим, только имя вместо « 4»
    p = PP.pometit_ulicu(plan, TE.stroki_po_chitatelyu(plan, L5_FGDM8, tmp_path), [])
    r7 = next(r for r in p['levels'][0]['rooms'] if r['id'] == 'r7')
    assert r7['name'] == 'Лоджия' and 'use' not in r7 and r7['ceiling'] is False


# ── правки 4: имена безымянным ──────────────────────────────────────────────
def test_imya_po_vidu_i_stroka_tablicy_bez_podpisi():
    assert [KT_n for KT_n in map(lambda k: KT._nn().imya_po_vidu(k), ['balcony', 'loggia', 'terrace', 'bathroom', 'wc', 'kitchen', 'hall', 'living', None])] == \
        ['', '', '', 'Санузел', 'Туалет', 'Кухня', '', '', '']                                         # балкон/лоджия/терраса по виду — не имя (ч.3 T-20261202-10): слово на листе, две площади или стена
    t = tabl([{'type': 'kitchen', 'area_m2': 9.0, 'area_text': '9.0'}, {'type': 'wc', 'area_m2': 1.5, 'area_text': '1.5'}, {'type': 'bathroom', 'area_m2': 2.7, 'area_text': '2.7'},
              {'type': 'living', 'area_m2': 18.0, 'area_text': '18.0'}, {'name': 'Спальня', 'type': 'kitchen', 'area_m2': 12.0, 'area_text': '12.0'}])
    assert [s['nazvanie'] for s in t['stroki']] == ['Кухня', 'Туалет', 'Санузел', 'Помещение 4', 'Спальня']      # подписанное на листе — как было; гостиную без подписи не угадываем


def test_vyklyuchatel_bez_podpisi_pobajtno(tmp_path, monkeypatch):
    vykl(tmp_path, monkeypatch, bez_podpisi_po_pravilam=1)
    t = tabl([{'type': 'kitchen', 'area_m2': 9.0, 'area_text': '9.0'}, {'type': 'wc', 'area_m2': 1.5, 'area_text': '1.5'}])
    assert [s['nazvanie'] for s in t['stroki']] == ['Помещение 1', 'Помещение 2'] and KT.bez_podpisi_po_pravilam() is False


def plan_proemy(ids_net_okna=True):
    """Прихожая H (без окна, у входной двери на наружной стене, 2 двери), гостиная L (окно), коридор C (узкий, без окна, 2 двери), подписанная «Спальня» S у входной двери."""
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    walls = [{'id': 'w_out', 'from': [0, 0], 'to': [0, 3], 'kind': 'exterior'}, {'id': 'w_out2', 'from': [0, 3], 'to': [0, 6], 'kind': 'exterior'},
             {'id': 'w_win', 'from': [2, 0], 'to': [8, 0], 'kind': 'exterior'}, {'id': 'w_in', 'from': [2, 0], 'to': [2, 3], 'kind': 'interior'},
             {'id': 'w_c1', 'from': [2, 3], 'to': [8, 3], 'kind': 'interior'}, {'id': 'w_c2', 'from': [2, 3], 'to': [2, 4], 'kind': 'interior'}]
    ops = [{'id': 'd_in', 'wall': 'w_out', 'type': 'door', 'offset': 0.5, 'width': 0.9}, {'id': 'd_h', 'wall': 'w_in', 'type': 'door', 'offset': 1.0, 'width': 0.9},
           {'id': 'win', 'wall': 'w_win', 'type': 'window', 'offset': 1.0, 'width': 1.5},
           {'id': 'd_c1', 'wall': 'w_c1', 'type': 'door', 'offset': 1.0, 'width': 0.9}, {'id': 'd_c2', 'wall': 'w_c2', 'type': 'door', 'offset': 0.05, 'width': 0.9},
           {'id': 'd_s', 'wall': 'w_out2', 'type': 'door', 'offset': 0.5, 'width': 0.9}]
    rooms = [{'id': 'H', 'name': ' 1', 'polygon': sq(0, 0, 2, 3), 'area': 6.0}, {'id': 'L', 'name': 'Гостиная', 'polygon': sq(2, 0, 8, 3), 'area': 18.0},
             {'id': 'C', 'name': ' 2', 'polygon': sq(2, 3, 8, 4), 'area': 6.0}, {'id': 'S', 'name': 'Спальня', 'polygon': sq(0, 3, 2, 6), 'area': 6.0}]
    return {'version': 'plan.v1', 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': ops, 'rooms': rooms}]}


def test_po_pravilam_bez_podpisi_prihozhaya_i_podpisannaya_ne_trogaetsya():
    pytest.importorskip('shapely')
    nn = PP._neutral_names()
    plan = plan_proemy()
    p, got = nn.po_pravilam_bez_podpisi(plan, ['H', 'C'])                                                         # «без подписи» — только H и C; гостиная и подписанная «Спальня» в список не входят
    imena = {r['id']: r['name'] for r in p['levels'][0]['rooms']}
    assert imena == {'H': 'Прихожая', 'L': 'Гостиная', 'C': 'Коридор', 'S': 'Спальня'}
    assert sorted(g[2] for g in got) == ['Коридор', 'Прихожая']
    p2, got2 = nn.po_pravilam_bez_podpisi(plan, ['H'])
    assert {r['id']: r['name'] for r in p2['levels'][0]['rooms']}['C'] == ' 2' and [g[2] for g in got2] == ['Прихожая']
    p3, got3 = nn.po_pravilam_bez_podpisi(plan, [])
    assert p3 is plan and got3 == []                                                                              # никого «без подписи» — тот же объект


def test_slovo_vida_u_opus_ne_trogaem_studiya_ne_kuhnya():
    """Реплей ekz-20261128 (до правки): «Студия»/«Комната-студия» с плитой → «Кухня» ×3 — ложь. Имя со словом вида не трогаем; безымянной «Комнате 4» имя даём."""
    pytest.importorskip('shapely')
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    mk = lambda nm: {'version': 'plan.v1', 'units': 'm', 'levels': [{'id': 'L0', 'walls': [], 'openings': [{'id': 'w', 'wall': 'x', 'type': 'window', 'offset': 0, 'width': 1}],
                     'rooms': [{'id': 'k', 'name': nm, 'polygon': sq(0, 0, 4, 4), 'area': 16}], 'furniture': [{'type': 'stove', 'center': [1, 1]}]}]}
    st = {'k': {'ulica': False, 'bez_podpisi': True}}
    for nm in ('Студия', 'Комната-студия', 'Санузел 1', 'Гостиная'):
        p, *_ = PP.primenit(mk(nm), '', None, None, podpisi='', ulichnye=None, stroki=st)
        assert p['levels'][0]['rooms'][0]['name'] == nm
    for nm in ('Комната 4', ' 4', ''):
        p, *_, notes = PP.primenit(mk(nm), '', None, None, podpisi='', ulichnye=None, stroki=st)
        assert p['levels'][0]['rooms'][0]['name'] == 'Кухня' and any('имя без подписи' in n for n in notes)


# ── T-20261202-10 ч.2: «Прихожая» без подписи — по доказательству после build, слово Opus без доказательства снимается ──
def _imena(p):
    return {r['id']: r['name'] for r in p['levels'][0]['rooms']}


def _prihozhaya_opus(plan, nm='Прихожая'):
    p = copy.deepcopy(plan)
    next(r for r in p['levels'][0]['rooms'] if r['id'] == 'H')['name'] = nm
    return p


def test_snyat_dogadku_vhod_bez_okna_podtverzhdaet_slovo_opus():
    pytest.importorskip('shapely')
    nn = PP._neutral_names()
    plan = _prihozhaya_opus(plan_proemy())
    p, got = nn.po_pravilam_bez_podpisi(plan, ['H'], snyat_dogadku=True)
    assert p is plan and got == [] and _imena(p)['H'] == 'Прихожая'                                              # у входной двери, без окна — слово Opus остаётся
    p2, got2 = nn.po_pravilam_bez_podpisi(plan_proemy(), ['H'], snyat_dogadku=True)                              # безымянная с тем же доказательством — «Прихожая»
    assert _imena(p2)['H'] == 'Прихожая' and [g[2] for g in got2] == ['Прихожая']


def test_snyat_dogadku_s_oknom_prihozhaya_ne_podtverzhdena():
    pytest.importorskip('shapely')
    nn = PP._neutral_names()
    plan = _prihozhaya_opus(plan_proemy())
    plan['levels'][0]['openings'].append({'id': 'win_h', 'wall': 'w_out', 'type': 'window', 'offset': 1.8, 'width': 0.8})   # окно в самой прихожей
    p, got = nn.po_pravilam_bez_podpisi(plan, ['H'], snyat_dogadku=True)
    assert _imena(p)['H'] == 'Помещение 1' and 'без доказательства' in got[0][3]
    p0, got0 = nn.po_pravilam_bez_podpisi(plan, ['H'])                                                           # без флага — как было (побайтно)
    assert p0 is plan and got0 == []


def test_snyat_dogadku_v_plane_net_okon_bezymyannuyu_ne_nazyvaem():
    pytest.importorskip('shapely')
    nn = PP._neutral_names()
    plan = plan_proemy()
    plan['levels'][0]['openings'] = [o for o in plan['levels'][0]['openings'] if o['type'] != 'window']          # окна не прочитаны — «без окна» судить нельзя
    p, got = nn.po_pravilam_bez_podpisi(plan, ['H', 'C'], snyat_dogadku=True)
    assert p is plan and got == []                                                                               # безымянные остаются «безымянными»
    liar = copy.deepcopy(plan)                                                                                   # а слово Opus у комнаты БЕЗ входа (коридор C) — снимается
    next(r for r in liar['levels'][0]['rooms'] if r['id'] == 'C')['name'] = 'Прихожая'
    p2, _ = nn.po_pravilam_bez_podpisi(liar, ['C'], snyat_dogadku=True)
    assert _imena(p2)['C'] == 'Помещение 1'


def test_garderob_bez_vhoda_ostayotsya_pomeshcheniem():
    pytest.importorskip('shapely')
    nn = PP._neutral_names()
    plan = plan_proemy()
    plan['levels'][0]['openings'] = [o for o in plan['levels'][0]['openings'] if o['id'] != 'd_in']              # входной двери у H нет: две соседние комнаты, окна нет — гардероб/кладовая
    next(r for r in plan['levels'][0]['rooms'] if r['id'] == 'H')['name'] = 'Помещение 1'
    p, got = nn.po_pravilam_bez_podpisi(plan, ['H'], snyat_dogadku=True)
    assert p is plan and got == [] and _imena(p)['H'] == 'Помещение 1'


def test_tablica_e2_golyj_nomer_s_vidom_hall_ostayotsya_kak_bylo():
    pytest.importorskip('shapely')                                   # Э2 идёт до плана и не трогается (ТЗ ч.2): побайтно как было, пин test_try_drugaya_kvartira
    nn = PP._neutral_names()
    assert [nn.table_name('6', k) for k in ('corridor', 'hall', None)] == ['Комната 6'] * 3 and nn.table_name('6', 'bathroom') == 'Санузел 6'


def test_primenit_snimaet_slovo_opus_tolko_u_stroki_bez_podpisi():
    pytest.importorskip('shapely')
    plan = _prihozhaya_opus(plan_proemy())
    plan['levels'][0]['openings'].append({'id': 'win_h', 'wall': 'w_out', 'type': 'window', 'offset': 1.8, 'width': 0.8})
    p, *_, notes = PP.primenit(plan, '', None, None, podpisi='', ulichnye=None, stroki={'H': {'ulica': False, 'bez_podpisi': True}})
    assert _imena(p)['H'] == 'Помещение 1' and any('имя без подписи' in n for n in notes)
    p2, *_ = PP.primenit(plan, '', None, None, podpisi='', ulichnye=None, stroki={'H': {'ulica': False, 'bez_podpisi': False}})
    assert _imena(p2)['H'] == 'Прихожая'                                                                         # подпись на листе главнее


def plan_5c2f(stena_polnaya=False, imya_polosy=''):
    """Геометрия листа 5c2F44 («ОСКАР», студия; T-20261202-10 ч.3): полоса r1 4,4 м² над комнатой r2; между ними стена w5 — только 15 % общей границы (3,3…3,875 из 3,75 м);
    `stena_polnaya` — w5 по всей ширине (настоящий балкон). Дверь балкона и окно полосы сняты: их дорисует или не дорисует правило."""
    walls = [{'id': 'w1', 'from': [0.125, 0.225], 'to': [3.875, 0.225], 'kind': 'exterior', 'thickness': 0.45},
             {'id': 'w2', 'from': [3.875, 0.225], 'to': [3.875, 8.415], 'kind': 'exterior', 'thickness': 0.25},
             {'id': 'w3', 'from': [3.875, 8.415], 'to': [0.125, 8.415], 'kind': 'exterior', 'thickness': 0.25},
             {'id': 'w4', 'from': [0.125, 8.415], 'to': [0.125, 0.225], 'kind': 'exterior', 'thickness': 0.25},
             {'id': 'w5', 'from': [0.125 if stena_polnaya else 3.3, 1.6], 'to': [3.875, 1.6], 'kind': 'interior', 'thickness': 0.15},
             {'id': 'w6', 'from': [1.96, 5.42], 'to': [3.875, 5.42], 'kind': 'interior', 'thickness': 0.12},
             {'id': 'w8', 'from': [1.96, 5.42], 'to': [1.96, 8.415], 'kind': 'interior', 'thickness': 0.12}]
    rooms = [{'id': 'r1', 'name': imya_polosy, 'polygon': [[0.125, 0.225], [3.875, 0.225], [3.875, 1.6], [0.125, 1.6]], 'area': 4.4},
             {'id': 'r2', 'name': 'Комната 2', 'polygon': [[0.125, 1.6], [3.875, 1.6], [3.875, 3.96], [1.96, 3.96], [1.96, 5.78], [0.125, 5.78]], 'area': 11.8},
             {'id': 'r3', 'name': 'Кухня', 'polygon': [[1.96, 3.96], [3.875, 3.96], [3.875, 5.42], [1.96, 5.42]], 'area': 2.8},
             {'id': 'r4', 'name': 'Прихожая', 'polygon': [[0.125, 5.78], [1.96, 5.78], [1.96, 8.415], [0.125, 8.415]], 'area': 4.8},
             {'id': 'r5', 'name': 'Санузел', 'polygon': [[1.96, 5.42], [3.875, 5.42], [3.875, 8.415], [1.96, 8.415]], 'area': 5.7}]
    ops = [{'id': 'd1', 'wall': 'w3', 'type': 'door', 'offset': 2.19, 'width': 0.95}, {'id': 'd2', 'wall': 'w8', 'type': 'door', 'offset': 1.12, 'width': 0.72},
           {'id': 'win_r2', 'wall': 'w4', 'type': 'window', 'offset': 2.0, 'width': 1.2}]
    return {'units': 'm', 'levels': [{'id': 'L1', 'walls': walls, 'rooms': rooms, 'openings': ops}]}


STROKA_ULICA_PO_VIDU = {'r1': {'ulica': True, 'imya': 'Балкон', 'koef': None, 'dve': None, 'bez_podpisi': True, 'tip': 'balcony'}}


def test_ulica_po_vidu_polosa_bez_steny_ne_balkon_bez_use_okon_i_dveri():
    pytest.importorskip('shapely')
    plan = plan_5c2f()
    p, *_, notes = PP.primenit(plan, '', None, None, podpisi='', ulichnye={'r1'}, stroki=copy.deepcopy(STROKA_ULICA_PO_VIDU))
    r1 = next(r for r in p['levels'][0]['rooms'] if r['id'] == 'r1')
    assert 'use' not in r1 and r1['name'] == 'Помещение 1'                                                         # стена 29 % < 80 % → «Помещение N», не «Балкон», use нет
    assert not any(o.get('src') in ('okna_balkona_kodom', 'dver_balkona_kodom') for o in p['levels'][0]['openings'])    # окон и двери балкона не дорисовано (дверь в наружную w2 — было)
    assert any('улица по виду без стены' in n for n in notes) and len(p['levels'][0]['rooms']) == 5                # комнату не сливали, строка 4.4 на месте


def test_ulica_po_vidu_stena_80_procentov_i_bolshe_balkon_use_okna_i_dver_na_obshchej(monkeypatch):
    pytest.importorskip('shapely')
    import dver_balkona
    monkeypatch.setitem(dver_balkona.PRAVILA, 'enabled', True)                       # дверь балкона кодом на /try ВЫКЛ (TG 4562)
    p, *_, notes = PP.primenit(plan_5c2f(stena_polnaya=True), '', None, None, podpisi='', ulichnye={'r1'}, stroki=copy.deepcopy(STROKA_ULICA_PO_VIDU))
    r1 = next(r for r in p['levels'][0]['rooms'] if r['id'] == 'r1')
    assert r1['use'] == 'balcony' and r1['name'] == 'Балкон'
    dv = [o for o in p['levels'][0]['openings'] if o.get('src') == 'dver_balkona_kodom']
    assert len(dv) == 1 and dv[0]['wall'] == 'w5'                                                                   # дверь — на стене между балконом и комнатой, не на наружной w2


def test_ulica_slovo_na_liste_i_dve_ploshchadi_kak_ranshe():
    pytest.importorskip('shapely')
    sl = plan_5c2f(imya_polosy='Лоджия')                                                                            # слово есть в плане (с листа) — доказательство, стены не требуем
    p, *_, notes = PP.primenit(sl, '', None, None, podpisi='', ulichnye={'r1'}, stroki=copy.deepcopy(STROKA_ULICA_PO_VIDU))
    r1 = next(r for r in p['levels'][0]['rooms'] if r['id'] == 'r1')
    assert r1['name'] == 'Лоджия' and not any('без стены' in n for n in notes)                                      # слово Opus/листа — уличная как была (побайтно: use не ставим, имя то же)
    st = {'r1': dict(STROKA_ULICA_PO_VIDU['r1'], imya='Лоджия', koef=0.51, dve='4.1/2.1')}                           # две площади — доказательство
    p2, *_ = PP.primenit(plan_5c2f(), '', None, None, podpisi='', ulichnye={'r1'}, stroki=st)
    r1 = next(r for r in p2['levels'][0]['rooms'] if r['id'] == 'r1')
    assert r1['name'] == 'Лоджия' and r1['use'] == 'balcony'


def test_tablica_e2_golyj_nomer_i_vid_ulicy_pomeshchenie():
    pytest.importorskip('shapely')
    nn = PP._neutral_names()
    assert [nn.table_name('2a', k) for k in ('balcony', 'loggia', 'terrace')] == ['Помещение 2a'] * 3             # y2DTU: «2a» + вид «балкон» без слова
    assert nn.table_name('5', 'bathroom') == 'Санузел 5' and nn.table_name('Балкон 2', 'balcony') == 'Балкон 2'    # сантехника по виду и слово на листе — как было
    assert nn.imya_po_vidu('balcony') == '' and nn.imya_po_vidu('terrace') == '' and nn.imya_po_vidu('wc') == 'Туалет'


def plan_dva_tualeta(*imena_ploshchadi, mebel=None):
    """Уровень: гостиная и помещения (имя, ширина × 2 м) в ряд — для правила двух «туалетов» (лист 0tK4D, T-20261202-10 ч.4)."""
    rooms, x = [{'id': 'L', 'name': 'Комната 1', 'polygon': [[0, 0], [5, 0], [5, 4], [0, 4]], 'area': 20}], 5
    for i, (nm, w) in enumerate(imena_ploshchadi):
        rooms.append({'id': f't{i}', 'name': nm, 'polygon': [[x, 0], [x + w, 0], [x + w, 2], [x, 2]], 'area': 2 * w})
        x += w
    return {'units': 'm', 'levels': [{'id': 'L0', 'walls': [], 'openings': [], 'rooms': rooms, 'furniture': mebel or []}]}


def test_dva_tualeta_bolshee_vannaya_menshee_tualet_podpis_na_liste_glavnee():
    pytest.importorskip('shapely')
    plan = plan_dva_tualeta(('Туалет 1', 1.5), ('Туалет 2', 0.9))                                                    # лист владельца: два «туалета», слов сантехники на листе нет
    p, *_, notes = PP.primenit(plan, '', None, None, podpisi='', ulichnye=None, stroki=None)
    assert _imena(p) == {'L': 'Комната 1', 't0': 'Ванная', 't1': 'Туалет'} and any('два туалета' in n for n in notes)
    p1, *_ = PP.primenit(plan, '', None, None, podpisi='Туалет\nСпальня', ulichnye=None, stroki=None)               # слово сантехники напечатано на листе — подпись главнее
    p2, *_ = PP.primenit(plan, '', None, None, podpisi=None, ulichnye=None, stroki=None)                              # подписи неизвестны — как до правила
    assert _imena(p1) == _imena(plan) and _imena(p2) == _imena(plan)
    p3, *_ = PP.primenit(plan_dva_tualeta(('Ванная', 2.0), ('Туалет', 0.9)), '', None, None, podpisi='', ulichnye=None, stroki=None)
    assert _imena(p3)['t0'] == 'Ванная' and _imena(p3)['t1'] == 'Туалет'                                           # уже правильно — без изменений


def test_dva_tualeta_podpis_ne_privyazana_kak_bez_slov_privyazana_glavnee():
    """Ч.5 (job LIUSx2 листа 0tK4D): на листе «Ванна» (pt, type bathroom), комнатам Opus дал «Туалет 1/2» — слово не носит ни одна комната → как без слов."""
    pytest.importorskip('shapely')
    plan = plan_dva_tualeta(('Туалет 1', 1.5), ('Туалет 2', 0.9))
    p, *_, notes = PP.primenit(plan, '', None, None, podpisi='Ванна', ulichnye=None, stroki=None)
    assert _imena(p) == {'L': 'Комната 1', 't0': 'Ванная', 't1': 'Туалет'} and any('два туалета' in n for n in notes)
    p1, *_ = PP.primenit(plan, '', None, None, podpisi='Ванна\nТуалет', ulichnye=None, stroki=None)                  # на листе оба слова: «Туалет» носят комнаты, «Ванна» нет → всё равно не привязана
    assert _imena(p1)['t0'] == 'Ванная' and _imena(p1)['t1'] == 'Туалет'
    p2, *_ = PP.primenit(plan_dva_tualeta(('Ванная', 1.5), ('Туалет', 0.9)), '', None, None, podpisi='Ванна\nТуалет', ulichnye=None, stroki=None)
    assert _imena(p2)['t0'] == 'Ванная' and _imena(p2)['t1'] == 'Туалет'                                            # слова носят комнаты — привязаны, без правки
    p3, *_ = PP.primenit(plan_dva_tualeta(('Туалет 1', 1.5), ('Туалет 2', 0.9)), '', None, None, podpisi='Санузел', ulichnye=None, stroki=None)
    assert _imena(p3)['t0'] == 'Туалет 1' and _imena(p3)['t1'] == 'Туалет 2'                                        # «Санузел» на листе — подпись главнее, как раньше
    p4, *_ = PP.primenit(plan_dva_tualeta(('Ванная', 0.9), ('Туалет', 1.5)), '', None, None, podpisi='Ванна', ulichnye=None, stroki=None)
    assert _imena(p4)['t0'] == 'Ванная' and _imena(p4)['t1'] == 'Туалет'                                            # «Ванна» носит комната пары (даже если не большая) — подпись привязана, не трогаем


def test_dva_tualeta_tri_pomeshcheniya_i_ne_trogaem_pri_sanitarii_ili_ravnoj_ploshchadi():
    pytest.importorskip('shapely')
    p, *_ = PP.primenit(plan_dva_tualeta(('Туалет', 0.9), ('Туалет 2', 1.8), ('Туалет 3', 1.2)), '', None, None, podpisi='', ulichnye=None, stroki=None)
    assert _imena(p) == {'L': 'Комната 1', 't0': 'Туалет 2', 't1': 'Ванная', 't2': 'Туалет 1'}                       # самая большая — «Ванная», остальные по убыванию
    unitazy = [{'type': 'toilet', 'center': [5.5, 1]}, {'type': 'toilet', 'center': [7.0, 1]}]                      # унитаз в обоих — это и есть «2 туалета» владельца (лист 0tK4D): по площади
    p1, *_ = PP.primenit(plan_dva_tualeta(('Туалет 1', 1.5), ('Туалет 2', 0.9), mebel=unitazy), '', None, None, podpisi='', ulichnye=None, stroki=None)
    assert _imena(p1)['t0'] == 'Ванная' and _imena(p1)['t1'] == 'Туалет'
    vanna = [{'type': 'bathtub', 'center': [5.5, 1]}]                                                               # ванна видна — имя по ней (`po_pravilam_bez_podpisi`), не по размеру
    p2, *_ = PP.primenit(plan_dva_tualeta(('Туалет 1', 1.5), ('Туалет 2', 0.9), mebel=vanna), '', None, None, podpisi='', ulichnye=None, stroki=None)
    assert _imena(p2)['t0'] == 'Туалет 1' and _imena(p2)['t1'] == 'Туалет 2'
    p3, *_ = PP.primenit(plan_dva_tualeta(('Туалет 1', 1.2), ('Туалет 2', 1.2)), '', None, None, podpisi='', ulichnye=None, stroki=None)
    assert _imena(p3)['t0'] == 'Туалет 1' and _imena(p3)['t1'] == 'Туалет 2'                                        # равные — оснований нет
    p4, *_ = PP.primenit(plan_dva_tualeta(('Туалет', 1.5), ('Спальня', 2.0)), '', None, None, podpisi='', ulichnye=None, stroki=None)
    assert _imena(p4)['t0'] == 'Туалет'                                                                             # один туалет — не пара


def test_po_pravilam_bez_podpisi_mebel_i_ulichnye():
    pytest.importorskip('shapely')
    nn = PP._neutral_names()
    sq = lambda x0, y0, x1, y1: [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    plan = {'units': 'm', 'levels': [{'walls': [], 'openings': [{'id': 'w', 'wall': 'x', 'type': 'window', 'offset': 0, 'width': 1}], 'rooms': [
        {'id': 'k', 'name': ' 1', 'polygon': sq(0, 0, 3, 3), 'area': 9}, {'id': 's', 'name': ' 2', 'polygon': sq(3, 0, 6, 3), 'area': 9}, {'id': 'b', 'name': ' 3', 'polygon': sq(6, 0, 9, 3), 'area': 9},
        {'id': 't', 'name': ' 4', 'polygon': sq(9, 0, 12, 3), 'area': 9}, {'id': 'u', 'name': ' 5', 'polygon': sq(12, 0, 15, 3), 'area': 9, 'use': 'balcony'}],
        'furniture': [{'type': 'stove', 'center': [1, 1]}, {'type': 'toilet', 'center': [4, 1]}, {'type': 'bath', 'center': [4.5, 2]}, {'type': 'bath', 'center': [7, 1]}, {'type': 'toilet', 'center': [10, 1]},
                      {'type': 'toilet', 'center': [13, 1]}]}]}
    p, got = nn.po_pravilam_bez_podpisi(plan, ['k', 's', 'b', 't', 'u'])
    imena = {r['id']: r['name'] for r in p['levels'][0]['rooms']}
    assert imena == {'k': 'Кухня', 's': 'Санузел', 'b': 'Ванная', 't': 'Туалет', 'u': ' 5'}                       # уличную (use) — не трогаем
