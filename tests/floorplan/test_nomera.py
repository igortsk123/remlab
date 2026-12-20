"""Номера комнат — один источник (`tools/floorplan/etazhi/nomera.py`; совет 96 ❓2, шаги 3–4; директор router 29.11). Без сети, моделей и данных DEV (идёт в CI):
синтетика — сетка 2×2 комнаты на осях стен (как test_try_sverka), лист 1000×1000 px при 100 px на метр, подпись в центре комнаты.
  • sobrat: номер листа («2», «2а», «1ж», «5 (room)», «с/у 4», «III») — его; нет или повтор — наш, следующий свободный, сверху вниз, слева направо;
    чужой «1» на листе не повторяем («Помещение 1» без имени на листе получает свободный номер); строка из слов человека — без номера;
  • sverit: чистая сетка — все сверены, расхождений нет; Opus слил две комнаты → `slilis`, обе строки не сверены; потерял комнату → `mimo`;
    нашёл комнату без точки → `bez_tochki` и новый свободный номер (мелкая < 2 м² — не считается); привязки нет → `net_privyazki`, сверенных 0;
  • входы не меняются; CLI пишет оба файла."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import nomera as NM  # noqa: E402

GRID = [(0, 0, 4, 3), (4, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)]
FIT = {'found': 'fit', 'scale_px_per_unit_cm': 1.0, 'shift_px': [0, 0], 'inliers_share_le_3px': 0.9}    # 100 px на метр, без сдвига
SHEET = (1000, 1000)


def _area(x0, y0, x1, y1):
    return (x1 - x0) * (y1 - y0)


def plan(rooms=GRID, names=None):
    walls = []
    for (x0, y0, x1, y1) in rooms:
        for a, b, ext in (((x0, y0), (x1, y0), y0 == 0), ((x1, y0), (x1, y1), x1 >= 9), ((x0, y1), (x1, y1), y1 == 6.5), ((x0, y0), (x0, y1), x0 == 0)):
            walls.append({'id': 'w%d' % (len(walls) + 1), 'from': list(a), 'to': list(b), 'kind': 'exterior' if ext else 'interior'})
    rs = [{'id': 'r%d' % (i + 1), 'name': (names or {}).get(i, 'Комната'), 'polygon': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
           'area': _area(x0, y0, x1, y1)} for i, (x0, y0, x1, y1) in enumerate(rooms)]
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': rs}]}


def cell(v):
    return {'znach': v, 'src': 'plan' if v is not None else None, 'plan': {'znach': v} if v is not None else None}


def tab(names=None, sheet=None, drop=(), areas=True):
    """Таблица на сетке GRID: строка i — подпись в центре комнаты i. names — имя строки, sheet — имя с листа (imya_na_liste)."""
    st = []
    for i, (x0, y0, x1, y1) in enumerate(GRID):
        if i in drop:
            continue
        nm = (names or {}).get(i, 'Помещение %d' % (i + 1))
        st.append({'nomer': i, 'nazvanie': nm, 'imya_na_liste': i in (sheet or ()), 'imya_iz_slov': False, 'iz_teksta': False,
                   'pt': [round(50 * (x0 + x1)), round(50 * (y0 + y1))], 'dlina': cell(None), 'shirina': cell(None),
                   'ploshchad': cell(_area(x0, y0, x1, y1) if areas else None)})
    return {'stroki': st, 'obshchaya': {'ploshchad': {'znach': None}}}


def l5(*names):
    return {'rooms': [{'name': n} for n in names]}


def metki(doc):
    return {n['stroka']: (n['metka'], n['otkuda']) for n in doc['nomera']}


# ── sobrat ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('name,m', [('2', '2'), ('2а', '2а'), ('2 А', '2а'), ('1ж', '1'), ('5 (room)', '5'), ('17 Room', '17'), ('1 Комната', '1'),
                                    ('с/у 4', '4'), ('III', 'III'), ('Кухня', None), ('11,5', None), ('14.2 м²', None), ('', None), (None, None)])
def test_metka_lista(name, m):
    assert NM.metka_lista(name) == m


def test_sobrat_nomera_lista_pervymi_nashi_svobodnye_po_poryadku_chteniya():
    t = tab(names={1: 'Кухня', 0: 'Комната 2', 3: 'Комната 4'}, sheet={0, 1, 3})
    t['stroki'].append({'nomer': 4, 'nazvanie': 'Кладовая', 'iz_teksta': True, 'pt': None})          # из слов человека — точки нет
    doc = NM.sobrat(t, l5('2', 'Кухня', '', '4'))
    assert metki(doc) == {0: ('2', 'list'), 1: ('1', 'nash'), 2: ('3', 'nash'), 3: ('4', 'list')}
    assert [n['stroka'] for n in doc['nomera']] == [0, 1, 2, 3]                                       # сверху вниз, слева направо
    assert {n['stroka']: n['nazvanie_na_liste'] for n in doc['nomera']} == {0: None, 1: 'Кухня', 2: None, 3: None}
    assert doc['nomera'][0]['pt'] == [200.0, 150.0] and doc['v'] == 1


def test_sobrat_povtor_nomera_lista_i_chuzhoe_pomeshchenie_1():
    assert metki(NM.sobrat(tab(), l5('2', '2', '', ''))) == {0: ('2', 'list'), 1: ('1', 'nash'), 2: ('3', 'nash'), 3: ('4', 'nash')}
    # без ответа читателя — номер из имени строки, только если имя с листа; «Помещение 1» (имени на листе нет) не забирает «1» у листа
    doc = NM.sobrat(tab(names={0: 'Помещение 1', 1: 'Комната 1', 2: 'Балкон 2а', 3: 'Кухня'}, sheet={1, 2, 3}))
    assert metki(doc) == {0: ('2', 'nash'), 1: ('1', 'list'), 2: ('2а', 'list'), 3: ('3', 'nash')}
    assert {n['stroka']: n['nazvanie_na_liste'] for n in doc['nomera']} == {0: None, 1: None, 2: 'Балкон 2а', 3: 'Кухня'}


def test_sobrat_poryadok_ryada_ne_lomaetsya_ot_nebolshogo_sdviga():
    items = [{'pt': [700, 160]}, {'pt': [100, 170]}, {'pt': [400, 120]}, {'pt': [100, 500]}, {'pt': [50, 200]}]
    assert [t['pt'] for t in NM.poryadok(items, 60)] == [[100, 170], [400, 120], [700, 160], [50, 200], [100, 500]]   # 200 − 120 > 60 — новый ряд


# ── sverit ─────────────────────────────────────────────────────────────────────────────────────────────────

def run(t, p, **kw):
    kw.setdefault('sheet_px', SHEET)
    nom = NM.sobrat(t)
    t0, p0, n0 = copy.deepcopy(t), copy.deepcopy(p), copy.deepcopy(nom)
    sv = NM.sverit(nom, t, p, **kw)
    assert (t, p, nom) == (t0, p0, n0)                                                                # входы не меняются
    return nom, sv


def test_chistaya_setka_vse_sverenye():
    nom, sv = run(tab(), plan())
    assert sv['privyazka']['kak'] == 'по площадям'
    assert sv['sverennye'] == [0, 1, 2, 3] and sv['raskhozhdeniya'] == [] and sv['itog']['sovpali_vse']
    assert sv['komnaty'] == {str(j): {'metka': m, 'stroka': j} for j, (m, _o) in metki(nom).items()}


def test_opus_slil_dve_komnaty():
    p = plan([(0, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)])
    _nom, sv = run(tab(), p, fit=FIT)
    assert sv['sverennye'] == [2, 3] and sv['komnaty'] == {'1': {'metka': '3', 'stroka': 2}, '2': {'metka': '4', 'stroka': 3}}
    assert sv['slitye'] == {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}}
    (r,) = sv['raskhozhdeniya']
    assert r['vid'] == 'slilis' and r['j'] == 0 and r['tekst'] == 'номера 1 и 2: на плане одна комната (слились)'
    assert not sv['itog']['sovpali_vse'] and sv['itog']['slilis'] == 2


def test_opus_poteryal_komnatu_mimo():
    _nom, sv = run(tab(), plan(GRID[:3]), fit=FIT)
    assert sv['sverennye'] == [0, 1, 2]
    (r,) = sv['raskhozhdeniya']
    assert r['vid'] == 'mimo' and r['stroki'] == [3] and r['vne_plana'] is False and 'не попала ни в одну комнату' in r['tekst']


def test_komnata_bez_tochki_novyj_nomer_melkaya_ne_schitaetsya():
    p = plan(GRID + [(9, 0, 10, 1)], names={2: 'Гардеробная'})                 # комната 2 — без подписи на листе; 4 — 1 м², ниша
    _nom, sv = run(tab(drop={2}), p, fit=FIT)
    assert sv['sverennye'] == [0, 1, 3] and sv['novye'] == {'2': '4'}                  # наши номера 1, 2, 3 заняты — новый «4»
    (r,) = sv['raskhozhdeniya']
    assert r['vid'] == 'bez_tochki' and r['j'] == 2 and r['tekst'] == 'комната плана «Гардеробная» (14 м²) без номера на листе — новый номер 4'


def test_net_privyazki_nichego_ne_svereno():
    _nom, sv = run(tab(areas=False), plan())                                           # площадей нет (по площадям нечем), fit не дан
    assert sv['privyazka']['kak'] == 'не привязать' and sv['sverennye'] == [] and sv['komnaty'] == {}
    (r,) = sv['raskhozhdeniya']
    assert r['vid'] == 'net_privyazki' and r['metki'] == ['1', '2', '3', '4'] and r['tekst'].startswith('номера не сверены: нет привязки')
    _nom, sv = run(tab(areas=False), plan(), fit=FIT)                                   # по чернилам — сверены
    assert sv['privyazka']['kak'] == 'по чернилам' and sv['sverennye'] == [0, 1, 2, 3]


def test_pustoj_list_i_net_tochek():
    assert NM.sobrat({'stroki': []})['nomera'] == [] and NM.sobrat(None)['nomera'] == []
    sv = NM.sverit({'nomera': []}, {'stroki': []}, plan(), sheet_px=SHEET)
    assert sv['sverennye'] == [] and sv['itog']['sovpali_vse'] is False


def test_cli(tmp_path):
    (tmp_path / 'komnaty.json').write_text(json.dumps(tab(), ensure_ascii=False), encoding='utf-8')
    (tmp_path / 'plan.json').write_text(json.dumps(plan()), encoding='utf-8')
    assert NM.main(['sobrat', '--komnaty', str(tmp_path / 'komnaty.json'), '--out', str(tmp_path / 'nomera.json')]) == 0
    assert NM.main(['sverit', '--nomera', str(tmp_path / 'nomera.json'), '--komnaty', str(tmp_path / 'komnaty.json'), '--plan', str(tmp_path / 'plan.json'),
                    '--sheet-px', '1000', '1000', '--out', str(tmp_path / 'sv.json')]) == 0
    assert json.loads((tmp_path / 'sv.json').read_text(encoding='utf-8'))['sverennye'] == [0, 1, 2, 3]


# ── правки человека — только на сверенные по номеру комнаты (plan_ruki.sopostavit, совет 96 ❓2; шаг 3) ────────────────────────────

def _s_pravkoj(t, stroka, v):
    t = copy.deepcopy(t)
    for r in t['stroki']:
        if r['nomer'] == stroka:
            r['ploshchad'] = {'znach': v, 'src': 'ruki', 'plan': {'znach': r['ploshchad']['znach']}}
    return t


def _ruki(t, p):
    import plan_ruki as PR
    return PR.primenit(p, t, None, FIT, sheet_px=SHEET)[2]


def test_ruki_po_nomeru_tolko_sverennye():
    t = tab()
    t['nomera'] = NM.sobrat(t)
    zh = _ruki(_s_pravkoj(t, 2, 10.5), plan())
    p = zh['pravki'][0]
    assert (p['komnata'], p['privyazka']) == (2, 'po_nomeru') and zh['nomera']['itog']['sovpali_vse'] is True and zh['bez_komnaty'] == []


def test_ruki_slitaya_komnata_ne_sverena_i_stroka_bez_komnaty():
    t = tab()
    t['nomera'] = NM.sobrat(t)
    slit = plan([(0, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)])          # Opus слил строки 0 и 1 — правка строки 0 никуда не ложится
    zh = _ruki(_s_pravkoj(t, 0, 12.5), slit)
    p = zh['pravki'][0]
    assert (p['komnata'], p['status'], p['prichina']) == (None, 'ne_ulozhilos', 'ne_sverena')
    assert zh['nomera']['itog']['slilis'] == 2 and zh['komnaty'] == {}
    [b] = zh['bez_komnaty']
    assert b['stroka'] == 0 and 'комната с этим номером на плане не сошлась' in b['tekst'] and 'did not match' in b['tekst_en']


def test_ruki_s_nomerami_po_ploshchadi_ne_ishchem_bez_nomerov_kak_bylo():
    t = tab()
    t['stroki'][3]['pt'] = None                                         # точки нет — номера нет; площадь 5×3,5 = 17,5 одна такая
    t['nomera'] = NM.sobrat(t)
    zh = _ruki(_s_pravkoj(t, 3, 18.0), plan())
    assert (zh['pravki'][0]['komnata'], zh['pravki'][0]['prichina']) == (None, 'ne_sverena')
    staraya = _s_pravkoj(t, 3, 18.0)
    del staraya['nomera']                                               # старая таблица без номеров — прежняя пара по площади (−контроль)
    p = _ruki(staraya, plan())['pravki'][0]
    assert (p['komnata'], p['privyazka']) == (3, 'po_ploshchadi')


# ── кружки номеров на листе Э2 — внутри своей комнаты (`etazhi/kruzhki.py`; директор router 30.11) ────────────────────────────────────────
# Лист `tests/fixtures/nomera-kruzhki-list.png` — лист объявления без надписей комнат (3 комнаты, 8 подписей: 7 площадей и коридор), уменьшен
# вдвое (сетка 0–1000 от размера не зависит). Комнаты — прямоугольники по внутренним граням стен, сняты глазом с листа (сетка 0–1000).
LIST_KR = ROOT / 'tests' / 'fixtures' / 'nomera-kruzhki-list.png'
KR_PT = {'1': [712, 106], '2': [676, 274], '3': [463, 349], '4': [258, 423], '5': [725, 439], '6': [211, 611], '7': [492, 626], '8': [259, 794]}
KR_KOMNATY = {'1': [(591, 37, 830, 149)], '2': [(573, 175, 773, 366)], '3': [(352, 175, 561, 555)], '4': [(164, 309, 340, 555)],
              '5': [(662, 378, 773, 487)], '6': [(164, 573, 254, 646)], '8': [(164, 660, 337, 944)],
              '7': [(349, 573, 650, 680), (573, 366, 650, 573), (263, 573, 349, 660)]}       # коридор Г-образный: три прямоугольника


def _vnutri(m, c, r):
    """центр кружка внутри своей комнаты и от её стен не ближе 0,9 r (допуск на снятые глазом границы)"""
    return any(x0 + 0.9 * r <= c[0] <= x1 - 0.9 * r and y0 + 0.9 * r <= c[1] <= y1 - 0.9 * r for (x0, y0, x1, y1) in KR_KOMNATY[m])


def test_kruzhki_vnutri_svoih_komnat_na_live_liste():
    import kruzhki as KR
    R = KR.rules()
    r = 1000 * float(R['r_dolya'])                                           # лист квадратный: радиус в сетке одинаков по осям
    kr = dict(zip(KR_PT, KR.mesta(LIST_KR, list(KR_PT.values()))))
    assert {m: _vnutri(m, c, r) for m, c in kr.items()} == {m: True for m in KR_PT}, kr
    # над подписью, где помещается (площадь на листе видна), — у жилых и кухни
    assert all(kr[m][1] < KR_PT[m][1] - r for m in ('2', '3', '4', '8')), kr
    # −контроль: прежняя страница ставила кружок на 1,7 r выше подписи вслепую — 6 вышел на стену над туалетом, 7 — в дверной проём
    naivno = {m: [p[0], p[1] - float(R['nad_podpisyu']) * r] for m, p in KR_PT.items()}
    assert {m for m in KR_PT if not _vnutri(m, naivno[m], r)} >= {'6', '7'}


def _list_sinteticheskij(dver_px):
    """Лист 600×400: две комнаты (стена x = 300, толщина 12), в стене дверной проём `dver_px`; у левой комнаты в стене подпись-текст тонкими линиями."""
    import numpy as np
    im = np.full((400, 600), 255, np.uint8)
    im[:12, :] = im[-12:, :] = im[:, :12] = im[:, -12:] = 40
    im[:, 294:306] = 40
    im[200 - dver_px // 2:200 + dver_px // 2, 294:306] = 255
    im[132:133, 60:140] = 0                                                        # «текст подписи» — штрих 1 px (0,25 % листа; у букв листов ≈ 0,2 %), не стена
    return im


def test_kruzhok_ne_uhodit_v_sosednyuyu_komnatu_cherez_stenu_ili_uzkij_proyom():
    import kruzhki as KR
    R = dict(KR.rules(), r_min_px=40, r_dolya=0.0)                                # r = 40 px: левая комната 282 px — помещается
    im = _list_sinteticheskij(60)                                                # проём 60 px < 2r — диск не пройдёт
    (kr,) = KR.mesta(im, [[480, 50]], R)                                         # подпись у самой стены, в 15 px от перегородки
    x, y = kr[0] * 600 / 1000, kr[1] * 400 / 1000
    assert 12 + 39 <= x <= 294 - 39 and 12 + 39 <= y <= 400 - 12 - 39, kr       # своя (левая) комната, от стен ≥ r (допуск 1 px — округление)
    (kr2,) = KR.mesta(im, [[150, 330]], R)                                      # подпись на «тексте»: тонкие линии стеной не считаются
    assert abs(kr2[0] - 150) < 2 and kr2[1] < 330 - 1.6 * 100, kr2                           # над подписью


def test_kruzhok_v_tesnoj_komnate_v_eyo_centre():
    import numpy as np
    import kruzhki as KR
    R = dict(KR.rules(), r_min_px=40, r_dolya=0.0)
    im = np.full((400, 600), 255, np.uint8)
    im[:12, :] = im[-12:, :] = im[:, :12] = im[:, -12:] = 40
    im[:, 94:106] = 40                                                           # чулан 82 px шириной: диск 80 px едва помещается
    im[180:240, 94:106] = 255                                                    # проём в большую комнату
    (kr,) = KR.mesta(im, [[30, 500]], R)                                         # подпись в чулане у левой стены
    x = kr[0] * 600 / 1000
    assert 12 <= x <= 94, kr                                                     # остался в чулане, не ушёл в большую комнату


def test_kruzhki_v_tablice_i_ekrane(tmp_path):
    import shutil
    FP = ROOT / 'tools' / 'floorplan'
    sys.path.insert(0, str(FP))
    import komnaty_tablica as KT
    import try_etazhi as TE
    l5 = {'rooms': [{'name': '', 'area_text': a, 'area_m2': None, 'pt': p, 'type': 'other', 'unsure': False}
                    for a, p in (('9,0', KR_PT['2']), ('2', KR_PT['6']))], 'dims': [], 'totals': []}
    shutil.copy(LIST_KR, tmp_path / 'sheet.png')
    t = KT.build(l5, None)
    TE.nomera_v_tablicu(t, l5, tmp_path / 'sheet.png')
    rows = {tuple(r['pt']): r for r in KT.ekran(t)['rows']}
    assert rows[(676.0, 274.0)]['kr'][1] < 274 and rows[(211.0, 611.0)]['kr'] != [211.0, 611.0 - 44.2]   # кухня — над подписью
    r = 1000 * 0.026
    assert _vnutri('6', rows[(211.0, 611.0)]['kr'], r) and _vnutri('2', rows[(676.0, 274.0)]['kr'], r)
    t2 = KT.build(l5, None)
    TE.nomera_v_tablicu(t2, l5, tmp_path / 'net.png')                            # листа нет — номера есть, мест нет: страница ставит в pt
    assert [r.get('kr') for r in KT.ekran(t2)['rows']] == [None, None] and all(r.get('metka') for r in KT.ekran(t2)['rows'])


# Лист `tests/fixtures/nomera-kruzhki-foto-fon.png` — ФОТО листа на сиреневом фоне (прод 30.11, lCS4S5wHXL7NN_2hzom_0w, spb-10463179), уменьшен до 500 px;
# точки подписей — из его komnaty.json. Медиана 165 < fon_porog 200: старым порогом весь лист «стена» → все кружки в [0, 0].
LIST_FOTO = ROOT / 'tests' / 'fixtures' / 'nomera-kruzhki-foto-fon.png'
FOTO_PT = [[267.0, 269.0], [718.0, 218.0], [496.0, 295.0], [713.0, 321.0], [232.0, 412.0], [676.0, 381.0], [757.0, 359.0]]


def test_kruzhki_na_foto_lista_s_cvetnym_fonom():
    """Порог фона — от самого листа: кружки у своих подписей (не дальше poisk_r радиусов), ни одного в углу. −контроль: старый порог
    (всегда fon_porog, без предохранителя доли) — у точек нет свободного места: None, не [0, 0] (код origin/main давал [0, 0]); предохранитель (доля стен выше порога) — все None, строка в журнал, не [0, 0]."""
    import cv2
    import kruzhki as KR
    R = KR.rules()
    img = cv2.imread(str(LIST_FOTO))
    H, W = img.shape[:2]
    r = KR.radius_px(W, H, R)
    lim = R['poisk_r'] * r / min(W, H) * 1000 + 1
    m = KR.mesta(img, FOTO_PT)
    assert all(c is not None for c in m)
    assert all(abs(c[0] - p[0]) <= lim and abs(c[1] - p[1]) <= lim for c, p in zip(m, FOTO_PT)), m
    assert all(c[0] > 50 and c[1] > 50 for c in m), m
    staroe = dict(R, fon_kontrast=-1000, steny_max_dolya=1.01)
    assert KR.mesta(img, FOTO_PT, staroe) == [None] * len(FOTO_PT)              # старый порог: весь лист «стена» — у точки нет места; было [0, 0] (origin/main)
    zh = []
    assert KR.mesta(img, FOTO_PT, dict(R, steny_max_dolya=0.01), log=zh.append) == [None] * len(FOTO_PT)
    assert len(zh) == 1 and 'кружки в точках подписей' in zh[0]


def test_porog_fona_svetlyj_list_kak_byl():
    """Светлый лист — порог fon_porog, как было (прежние фикстуры: живой лист и синтетика); тёмный фон — ниже медианы не меньше чем на fon_kontrast."""
    import cv2
    import kruzhki as KR
    R = KR.rules()
    for im in (cv2.imread(str(LIST_KR), cv2.IMREAD_GRAYSCALE), _list_sinteticheskij(60)):
        assert KR.porog_fona(im, R) == R['fon_porog']
    g = cv2.imread(str(LIST_FOTO), cv2.IMREAD_GRAYSCALE)
    import numpy as np
    assert KR.porog_fona(g, R) <= float(np.median(g)) - R['fon_kontrast']



@pytest.fixture(autouse=True)
def imya_iz_tablicy_vkl(monkeypatch):
    """Эти проверки — про имя из строки таблицы (выключатель `imya_iz_tablicy`, сейчас выкл: test_imya_nejroseti.py)."""
    import komnaty_tablica as KT
    monkeypatch.setattr(KT, 'imya_iz_tablicy', lambda R=None: True)


@pytest.fixture
def imena_staroe(monkeypatch):
    """Имена по-старому (выключатель `imena_bez_nomera` выкл — слово + номер листа побайтно): эти проверки — контроль «выкл = как раньше»;
    правило ВКЛ — `test_imena_bez_nomera.py`."""
    import komnaty_tablica as KT
    monkeypatch.setattr(KT, 'imena_bez_nomera', lambda R=None: False)


# ── имена комнат итога по номерам (коммит 5; директор router 30.11, совет 113 § 3) ─────────────────────────────────────────────

def _list_nVW():
    """Панель итога листа без надписей nVWykO (фикстура правила спален): имена kod-d «Комната N», kind other — до спален."""
    fx = json.loads((ROOT / 'tests' / 'fixtures' / 'etazhi-spalni-list-bez-nadpisej.json').read_text(encoding='utf-8'))
    return fx, {'panels': [copy.deepcopy(fx['panel'])]}


def _kom(imena):
    """Таблица Э2: строка на подпись (имя листа как прочитано), номер листа — по порядку строк с 1 (как `nomera.sobrat` без цифр на листе)."""
    st = [{'nomer': i, 'nazvanie': n, 'imya_na_liste': n not in ('', 'Помещение')} for i, n in enumerate(imena)]
    return {'stroki': st, 'nomera': {'nomera': [{'stroka': i, 'metka': str(i + 1), 'pt': [100.0 * (i + 1), 500.0]} for i in range(len(imena))]}}


# строки таблицы nVWykO → комнаты плана (p0-r{j}): 0 Кухня → r2, 1 Комната → r1 (гостиная), 2 Комната → r0 (11,4), 3 Ванная → r3, 4 Туалет → r5,
# 5 Комната → r6 (13,3), 6 «Помещение» вне квартиры → r8 (балкон); r7 16,75 м² — без точки (свободный номер 8), r4 2,6 м² — малая, без номера
KOM_NVW = _kom(['Кухня', 'Комната', 'Комната', 'Ванная', 'Туалет', 'Комната', 'Помещение'])
NSV_NVW = {'komnaty': {'2': {'metka': '1', 'stroka': 0}, '1': {'metka': '2', 'stroka': 1}, '0': {'metka': '3', 'stroka': 2},
                       '3': {'metka': '4', 'stroka': 3}, '5': {'metka': '5', 'stroka': 4}, '6': {'metka': '6', 'stroka': 5},
                       '8': {'metka': '7', 'stroka': 6}},
           'slitye': {}, 'novye': {'7': '8'}}


def test_imena_itoga_po_nomeram_spalni_ne_naznachayutsya(imena_staroe):
    """Имя комнаты итога = имя строки таблицы с номером (как на Э2); нейтральное у таблицы, а у итога имя по правилу (Балкон) — оно с номером
    листа; комната без точки — нейтральное слово со свободным номером. Спальни код не назначает (17.12, TG 7391): «Комната N» остаётся other. −контроль: без сверки номеров имена не меняются."""
    import try_etazhi as TE
    fx, res = _list_nVW()
    got = TE.imena_po_nomeram(res, KOM_NVW, NSV_NVW)
    im = {r['id']: r['name'] for r in res['panels'][0]['rooms']}
    assert im == {'p0-r0': 'Комната 3', 'p0-r1': 'Комната 2', 'p0-r2': 'Кухня 1', 'p0-r3': 'Ванная 4', 'p0-r4': 'Комната 9',
                  'p0-r5': 'Туалет 5', 'p0-r6': 'Комната 6', 'p0-r7': 'Комната 8', 'p0-r8': 'Балкон 7'}, im
    assert ('p0-r6', 'Комната 4', 'Комната 6') in got and all(a != b for _i, a, b in got)
    assert len(set(im.values())) == len(im)                                      # двух комнат с одним именем нет (малая 2,6 м² — свободный номер 9)
    assert [r for r in res['panels'][0]['rooms'] if r['kind'] == 'bedroom'] == []
    kinds = {r['name']: r['kind'] for r in res['panels'][0]['rooms']}
    assert kinds['Кухня 1'] == 'kitchen' and kinds['Ванная 4'] == 'bathroom' and kinds['Туалет 5'] == 'bathroom' and kinds['Балкон 7'] == 'other'
    assert kinds['Комната 8'] == 'other'
    _fx, res2 = _list_nVW()
    assert TE.imena_po_nomeram(res2, KOM_NVW, None) == [] and res2['panels'][0]['rooms'] == _fx['panel']['rooms']
    # −контроль: привязки нет (сверено 0) — номера листа ни с чем не связаны, имена kod-d как были (не «Комната 9» в трёшке); и с novye (lCS4S5, фото-лист:
    # «Комната 1» → «Комната 8» при живой «Комнате 8»)
    assert TE.imena_po_nomeram(res2, KOM_NVW, {'komnaty': {}, 'slitye': {}, 'novye': {}}) == [] and res2['panels'][0]['rooms'] == _fx['panel']['rooms']
    assert TE.imena_po_nomeram(res2, KOM_NVW, {'komnaty': {}, 'slitye': {}, 'novye': {'0': '8', '7': '9'}}) == [] and res2['panels'][0]['rooms'] == _fx['panel']['rooms']
    # предохранитель: переименование дало два одинаковых имени — откат всех переименований задания
    res3 = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r0', 'name': 'Кухня'}, {'id': 'p0-r1', 'name': 'Кухня 1'}]}]}
    got3 = TE.imena_po_nomeram(res3, _kom(['Кухня']), {'komnaty': {'0': {'metka': '1', 'stroka': 0}}, 'slitye': {}, 'novye': {}})
    assert got3[0][:2] == ('откат', 'одинаковые имена') and [r['name'] for r in res3['panels'][0]['rooms']] == ['Кухня', 'Кухня 1']


def test_imya_po_pravilu_vyshe_nejtralnogo_nomer_sohranyaetsya(imena_staroe):
    """Контракт с правилами имён (router-1, neutral_names): «Прихожая/Коридор/Спальня» итога выше нейтрального «Помещение/Комната N» таблицы,
    номер — листа («Прихожая 5», EN «Hall 5»); имя таблицы с видом («Кухня-ниша») выше нейтрального имени итога; слитые Opus — через « + »."""
    import try_etazhi as TE
    sys.path.insert(0, str(ROOT / 'tools' / 'scout'))
    import trial_bundle as TB
    kom = _kom(['Кухня-ниша', 'Комната', 'Помещение', 'Помещение', 'Комната'])
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r0', 'name': 'Комната 1'}, {'id': 'p0-r1', 'name': 'Прихожая'},
                                             {'id': 'p0-r2', 'name': 'Коридор 2'}, {'id': 'p0-r3', 'name': 'Комната 3'}]}]}
    nsv = {'komnaty': {'0': {'metka': '1', 'stroka': 0}, '1': {'metka': '3', 'stroka': 2}, '2': {'metka': '4', 'stroka': 3}},
           'slitye': {}, 'zony': {'3': {'metki': ['2', '5'], 'stroki': [1, 4]}}, 'novye': {}}   # зона открытого пространства: « + » доказан; слитые Opus — одна строка (test_imena_skleyka)
    TE.imena_po_nomeram(res, kom, nsv)
    im = [r['name'] for r in res['panels'][0]['rooms']]
    assert im == ['Кухня-ниша 1', 'Прихожая 3', 'Коридор 4', 'Комната 2 + Комната 5'], im
    # лист без надписей (строка — только номер или пусто): слово итога с номером листа, не голая цифра; старое имя «Комната 2 2» — нейтральное;
    # имя таблицы с маленькой буквы — с заглавной
    kom2 = _kom(['2', '', 'Комната 2', 'кухня'])
    res2 = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r0', 'name': 'Гостиная'}, {'id': 'p0-r1', 'name': 'Комната 3'},
                                              {'id': 'p0-r2', 'name': 'Комната 2 2'}, {'id': 'p0-r3', 'name': 'Кухня'}]}]}
    nsv2 = {'komnaty': {str(i): {'metka': str(i + 1), 'stroka': i} for i in range(4)}, 'slitye': {}, 'novye': {}}
    TE.imena_po_nomeram(res2, kom2, nsv2)
    assert [r['name'] for r in res2['panels'][0]['rooms']] == ['Гостиная 1', 'Комната 2', '3 · Комната 2', 'Кухня 4']
    assert [TB.room_titles(n, k) for n, k in zip(im, ('kitchen', 'hall', 'hall', 'other'))] == [
        ('Кухня-ниша 1', 'Kitchen 1'), ('Прихожая 3', 'Hall 3'), ('Коридор 4', 'Corridor 4'), ('Комната 2 + Комната 5', 'Room 2 + Room 5')]


def test_imena_s_nomerom_ne_lomayut_sopostavlenie_s_tekstom():
    """`conveyor.carry_over`/`listing.match` (сопоставление имён комнат с текстом объявления): имена итога с номером («Кухня 1», «Санузел 4»,
    «Комната 2») находят те же строки текста, что имена без номера (по виду комнаты), «Спальня 2» — по имени; повторов и потерь нет."""
    sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
    import listing as L
    rows = L.parse_listing('Кухня - 3,0 x 3,3 м\nСанузел - 1,5 x 2,0 м\nКомната - 3,2 x 4,0 м\nСпальня 2 - 3 x 4 м')
    bez, rest0 = L.match([{'name': n, 'dims': None} for n in ('Кухня', 'Санузел', 'Комната', 'Спальня 2')], rows)
    s_nom, rest1 = L.match([{'name': n, 'dims': None} for n in ('Кухня 1', 'Санузел 4', 'Комната 2', 'Спальня 2')], rows)
    assert rest0 == rest1 == []
    assert [x['dims'] for x in s_nom] == [x['dims'] for x in bez] == [(3.0, 3.3), (1.5, 2.0), (3.2, 4.0), (3.0, 4.0)]
    assert all(not x.get('text_flags') for x in s_nom)


# ── § 2: перенос точки за краем и зона открытого пространства (совет 113, директор router 30.11) ─────────────────────────────

def _list_steny(stena_x=None):
    """Лист 1000×1000 (сетка = пиксели, FIT: 100 px на метр): наружный контур; stena_x — внутренняя стена (толщина 12 px) по x от y = 0 до 300."""
    import numpy as np
    im = np.full((1000, 1000), 255, np.uint8)
    im[:12, :] = im[:, :12] = im[:, -12:] = 40
    im[640:652, :] = 40
    if stena_x is not None:
        im[:300, stena_x - 6:stena_x + 6] = 40
    return im


def test_perenos_podpis_za_kraem_svoej_komnaty():
    """Подпись комнаты 0 легла в 0,3 м за её край — внутрь комнаты 1 (samara-10758858: «Кухня-ниша»); комната 0 без точки, площадь строки
    с ней сходится → точка переносится, все 4 сверены, строка «перенесена» в журнал. −контроль: за 1,5 м (дальше perenos.do_m) или площадь строки
    не сходится (30 м² против 12) — «слились» и комната без точки, как было."""
    t = tab()
    t['stroki'][0]['pt'] = [430, 150]
    _nom, sv = run(t, plan(), fit=FIT)
    assert sv['sverennye'] == [0, 1, 2, 3] and sv['slitye'] == {} and sv['novye'] == {} and sv['itog']['sovpali_vse']
    assert sv['komnaty']['0'] == {'metka': '1', 'stroka': 0} and sv['itog']['pereneseno'] == 1
    (r,) = sv['raskhozhdeniya']
    assert r['vid'] == 'perenos' and r['j'] == 0 and r['iz_j'] == 1 and r['do_m'] == 0.3
    assert r['tekst'] == 'номер 1: точка легла за край комнаты «Комната» (0,3 м) — перенесена в неё'
    t2 = tab()
    t2['stroki'][0]['pt'] = [550, 150]
    _nom, sv2 = run(t2, plan(), fit=FIT)
    assert sv2['slitye'] == {'1': {'metki': ['1', '2'], 'stroki': [0, 1]}} and sv2['novye'] == {'0': '5'} and sv2['itog']['pereneseno'] == 0
    t3 = tab()
    t3['stroki'][0]['pt'] = [430, 150]
    t3['stroki'][0]['ploshchad'] = cell(30.0)
    _nom, sv3 = run(t3, plan(), fit=FIT)
    assert sv3['slitye'] == {'1': {'metki': ['1', '2'], 'stroki': [0, 1]}} and sv3['itog']['pereneseno'] == 0
    # −контроль (совет 114): в комнате-источнике три точки — после переноса осталось бы две; не переносим, все три «слились»
    t4 = tab()
    t4['stroki'][0]['pt'] = [430, 150]
    t4['stroki'][2]['pt'] = [800, 250]
    _nom, sv4 = run(t4, plan(), fit=FIT)
    assert sv4['itog']['pereneseno'] == 0 and sv4['slitye']['1']['stroki'] == [0, 1, 2] and set(sv4['novye']) == {'0', '2'}


def test_perenos_stroka_v_zhurnal_zadaniya(tmp_path, monkeypatch, imena_staroe):
    """Совет 114: каждый перенос — строка в журнал задания (частота по журналам), имена итога — как при сверке."""
    import json
    import try_etazhi as TE
    t = tab()
    t['stroki'][0]['pt'] = [430, 150]
    t['nomera'] = NM.sobrat(t)
    (tmp_path / 'komnaty.json').write_text(json.dumps(t, ensure_ascii=False), encoding='utf-8')
    (tmp_path / 'plan.json').write_text(json.dumps(plan()), encoding='utf-8')
    (tmp_path / 'fit.json').write_text(json.dumps(dict(FIT, sheet_px=list(SHEET))), encoding='utf-8')
    zh = []
    monkeypatch.setattr(TE, 'log', zh.append)
    monkeypatch.setattr(TE, 'imena_opus_zadaniya', lambda p: {})      # проверка имён по строкам: «Комната» здесь — не имя из ответа агента (правило v3 — test_imena_v3.py)
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r%d' % i, 'name': 'Комната'} for i in range(4)]}]}
    import types
    TE.nomera_v_result(types.SimpleNamespace(wd=str(tmp_path), sheet=None), res, tmp_path / 'plan.json', tmp_path / 'fit.json')
    assert 'номера листа: номер 1: точка легла за край комнаты «Комната» (0,3 м) — перенесена в неё' in zh, zh
    assert [r['name'] for r in res['panels'][0]['rooms']] == ['Помещение 1', 'Помещение 2', 'Помещение 3', 'Помещение 4']


def test_zona_bez_steny_i_ploshchad_skhoditsya():
    """Opus слил комнаты 0 и 1 в одну 27 м²: на листе между подписями стены нет, 12 + 15 = 27 → зона, оба номера сверены с комнатой вместе,
    не расхождение; имя итога — «Помещение 1 + Помещение 2». −контроль: на листе стена между подписями — «слились»; без листа — «слились», как было;
    площади строк не сходятся (5 + 5 против 27) — «слились»."""
    import try_etazhi as TE
    p = plan([(0, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)])
    _nom, sv = run(tab(), p, fit=FIT, sheet=_list_steny())
    assert sv['zony'] == {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}} and sv['slitye'] == {} and sv['raskhozhdeniya'] == []
    assert sv['sverennye'] == [0, 1, 2, 3] and sv['itog']['v_zone'] == 2 and sv['itog']['slilis'] == 0 and sv['itog']['sovpali_vse']
    assert '0' not in sv['komnaty']                                              # правка человека на строку зоны комнату не находит (одна точка — одна комната)
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r0', 'name': 'Комната'}]}]}
    TE.imena_po_nomeram(res, {'stroki': tab()['stroki'], 'nomera': _nom}, sv)
    assert res['panels'][0]['rooms'][0]['name'] == 'Помещение 1 + Помещение 2'
    for kw, t in (({'sheet': _list_steny(400)}, tab()), ({}, tab())):
        _n, s2 = run(t, p, fit=FIT, **kw)
        assert s2['zony'] == {} and s2['slitye'] == {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}} and s2['itog']['slilis'] == 2
    t = tab()
    t['stroki'][0]['ploshchad'] = t['stroki'][1]['ploshchad'] = cell(5.0)
    _n, s3 = run(t, p, fit=FIT, sheet=_list_steny())
    assert s3['zony'] == {} and s3['itog']['slilis'] == 2


def test_dve_zony_bez_tolstoj_linii_mezhdu_tochkami():
    """Совет 114: две зоны на одном листе (синтетика). Opus нарисовал два открытых пространства 9×3 и 9×3,5; на листе между ними толстая стена,
    внутри каждого — только пунктир зоны (2 px, тоньше стены): обе пары номеров — зоны, сверены 4 из 4, «слились» 0, имена через « + ».
    −контроль: в нижнем пространстве между подписями толстая стена (12 px) — нижнее «слились», верхнее зона, как было."""
    import try_etazhi as TE
    p = plan([(0, 0, 9, 3), (0, 3, 9, 6.5)])
    im = _list_steny()
    im[294:306, :] = 40                                                           # стена между пространствами
    for y in range(12, 640, 20):
        im[y:y + 10, 399:401] = 40                                                # пунктир зоны 2 px по x = 4 м
    _nom, sv = run(tab(), p, fit=FIT, sheet=im)
    assert sv['zony'] == {'0': {'metki': ['1', '2'], 'stroki': [0, 1]}, '1': {'metki': ['3', '4'], 'stroki': [2, 3]}}, sv['zony']
    assert sv['slitye'] == {} and sv['raskhozhdeniya'] == [] and sv['itog']['v_zone'] == 4 and sv['itog']['sovpali_vse']
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r0', 'name': 'Комната'}, {'id': 'p0-r1', 'name': 'Комната'}]}]}
    TE.imena_po_nomeram(res, {'stroki': tab()['stroki'], 'nomera': _nom}, sv)
    assert [r['name'] for r in res['panels'][0]['rooms']] == ['Помещение 1 + Помещение 2', 'Помещение 3 + Помещение 4']
    im2 = im.copy()
    im2[306:640, 394:406] = 40
    _n, s2 = run(tab(), p, fit=FIT, sheet=im2)
    assert set(s2['zony']) == {'0'} and s2['slitye'] == {'1': {'metki': ['3', '4'], 'stroki': [2, 3]}} and s2['itog']['slilis'] == 2


def test_stena_mezhdu_po_maske_kruzhkov():
    """Маска стен одна на кружки и зону (`kruzhki.steny`): стена 12 px — граница, штрих текста 1 px — нет."""
    import kruzhki as KR
    w, _s, _p = KR.steny(_list_steny(400))
    assert KR.stena_mezhdu(w, [200, 150], [650, 150]) and not KR.stena_mezhdu(w, [200, 400], [650, 400])
    w2, _s, _p = KR.steny(_list_sinteticheskij(0))
    assert not KR.stena_mezhdu(w2, [100, 300], [100, 360])                       # через «текст подписи» (y 132 на листе 400) — не стена


def test_golaya_cifra_opus_nomer_v_imya_tolko_so_sverkoj(imena_staroe):
    """T-20261130-golaya-cifra (bWQn3SF1: выбрана кв.1, Opus нарисовал кв.2 и назвал комнаты номерами её листа 1, 5, 7, 8): голая цифра Opus —
    номер листа, не имя. Сверено 0 — в итоге ни одного номера листа Opus; сверено — номер возвращает сверка номеров (по таблице), не Opus."""
    import try_etazhi as TE
    NN = NM._nn()
    chuzhoj = plan(names={0: '5', 1: '7', 2: '8', 3: '9'})
    pc, rep = NN.neutral(chuzhoj, False)
    imena = [r['name'] for r in pc['levels'][0]['rooms']]
    assert len(rep['номер_листа_снят']) == 4 and not any(n.split()[-1] in ('5', '7', '8', '9') for n in imena), imena
    res = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r%d' % i, 'name': n} for i, n in enumerate(imena)]}]}
    assert TE.imena_po_nomeram(res, {'stroki': tab()['stroki']}, {'komnaty': {}, 'slitye': {}, 'novye': {'0': '5'}}) == []
    assert [r['name'] for r in res['panels'][0]['rooms']] == imena                    # без сверки имена как дал план — без чужих номеров
    svoj = plan(names={0: '3', 1: '1', 2: '4', 3: '2'})
    pc2, _r = NN.neutral(svoj, False)
    assert [r['name'] for r in pc2['levels'][0]['rooms']] == ['Комната 1', 'Комната 2', 'Комната 3', 'Комната 4']   # номер листа Opus — не в имени
    t2 = tab(names={0: 'Кухня', 1: 'Спальня', 2: 'Санузел', 3: 'Гостиная'})
    nom, sv = run(t2, pc2)
    assert sv['sverennye'] == [0, 1, 2, 3]
    res2 = {'panels': [{'id': 'p0', 'rooms': [{'id': 'p0-r%d' % i, 'name': r['name']} for i, r in enumerate(pc2['levels'][0]['rooms'])]}]}
    TE.imena_po_nomeram(res2, {'stroki': t2['stroki'], 'nomera': nom}, sv)
    assert [r['name'] for r in res2['panels'][0]['rooms']] == ['Кухня 1', 'Спальня 2', 'Санузел 3', 'Гостиная 4']   # сверено — номер листа (таблицы), не Opus 3, 1, 4, 2
