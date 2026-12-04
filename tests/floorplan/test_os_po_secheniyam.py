"""T-20261204-42: где ось стены внутри нарисованной стены — смещение в долях ширины по сечениям (`etazhi/os_po_secheniyam.py`).
Листы синтетические: квартира 400×300 см, наружные стены 30 см, одна перегородка 12 см, масштаб 1 px/см."""
import sys
from pathlib import Path

import pytest

np = pytest.importorskip('numpy')
cv2 = pytest.importorskip('cv2')

FP = Path(__file__).resolve().parents[2] / 'tools' / 'floorplan'
for p in (str(FP), str(FP / 'etazhi')):
    if p not in sys.path:
        sys.path.insert(0, p)

import os_po_secheniyam as OS  # noqa: E402

FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [100.0, 100.0], 'flipy': False}
NARUZHNYE = {'verh': ((0, 0), (400, 0), (0, -1)), 'niz': ((0, 300), (400, 300), (0, 1)), 'levo': ((0, 0), (0, 300), (-1, 0)), 'pravo': ((400, 0), (400, 300), (1, 0))}
PEREGORODKA = ((250, 0), (250, 300))


def _plan(naruzhu=0.0, peregorodka_x=250, openings=()):
    """naruzhu — на сколько см сдвинуты наружу оси наружных стен плана (относительно нарисованных)."""
    walls = []
    for imya, (a, b, n) in NARUZHNYE.items():
        d = (n[0] * naruzhu, n[1] * naruzhu)
        walls.append({'id': imya, 'from': [a[0] + d[0], a[1] + d[1]], 'to': [b[0] + d[0], b[1] + d[1]], 'kind': 'exterior', 'thickness': 30})
    walls.append({'id': 'pereg', 'from': [peregorodka_x, 0], 'to': [peregorodka_x, 300], 'kind': 'partition', 'thickness': 12})
    return {'units': 'cm', 'levels': [{'id': 'l1', 'walls': walls, 'openings': list(openings), 'rooms': []}]}


def _px(x, y):
    return int(round(x + 100)), int(round(y + 100))


def _stena(g, a, b, tolshchina, vid):
    """нарисованная стена по оси a→b (вдоль x или y)."""
    h = tolshchina / 2.0
    gor = a[1] == b[1]

    def pr(o1, o2, ton=0):
        if gor:
            cv2.rectangle(g, _px(a[0] - h, a[1] + o1), _px(b[0] + h, a[1] + o2), ton, -1)
        else:
            cv2.rectangle(g, _px(a[0] + o1, a[1] - h), _px(a[0] + o2, b[1] + h), ton, -1)
    if vid == 'zalivka':
        pr(-h, h - 1)
    elif vid == 'odna':
        pr(-1, 1)
    else:                                                   # две линии пера 2 px по наружным краям; штриховка — между ними косые штрихи
        pr(-h, -h + 1)
        pr(h - 2, h - 1)
        if vid == 'shtrih':
            L = (b[0] - a[0]) if gor else (b[1] - a[1])
            for u in range(0, int(L), 5):
                p0 = (a[0] + u, a[1] - h + 2) if gor else (a[0] - h + 2, a[1] + u)
                p1 = (p0[0] + tolshchina - 5, p0[1] + tolshchina - 5)
                cv2.line(g, _px(*p0), _px(*p1), 0, 1)


def _list(vid='zalivka', peregorodka=True):
    g = np.full((500, 600), 255, np.uint8)
    for a, b, _n in NARUZHNYE.values():
        _stena(g, a, b, 30, vid)
    if peregorodka:
        _stena(g, *PEREGORODKA, 12, vid)
    return g


def _kak_skan(g):
    """чуть размыть: на листе из двух яркостей порог Оцу вырождается (чернил «нет»)."""
    return cv2.GaussianBlur(g, (0, 0), 0.7)


def _po_id(plan, g, fit=FIT):
    return {r['id']: r for r in OS.izmerit(plan, _kak_skan(g), fit)['steny']}


@pytest.mark.parametrize('vid,imya', [('zalivka', 'zalivka'), ('dve', 'dve_linii'), ('shtrih', 'shtrihovka')])
def test_stena_na_meste_na_linii_v_lyubom_risunke(vid, imya):
    r = _po_id(_plan(), _list(vid))
    for i in NARUZHNYE:
        assert r[i]['klass'] == OS.NA_LINII and r[i]['naruzhnaya'] is True, (i, r[i])
        assert abs(r[i]['t'] - 0.5) < 0.1 and abs(r[i]['shirina_cm'] - 30) <= 3, r[i]
    assert r['verh']['vid'] == imya, r['verh']
    assert r['pereg']['naruzhnaya'] is False and r['pereg']['klass'] == OS.NA_LINII, r['pereg']


@pytest.mark.parametrize('vid', ['zalivka', 'dve'])
def test_os_na_naruzhnoj_grani_eto_kraj_a_ne_na_linii(vid):
    r = _po_id(_plan(naruzhu=14.0), _list(vid))
    for i in NARUZHNYE:
        assert r[i]['klass'] == OS.KRAJ_NAR and -0.25 <= r[i]['t'] < 0.25, (i, r[i])
        assert r[i]['smeshchenie_cm'] < -10, r[i]


def test_os_na_vnutrennej_grani():
    r = _po_id(_plan(naruzhu=-14.0), _list('zalivka'))
    for i in NARUZHNYE:
        assert r[i]['klass'] == OS.KRAJ_VNUTR and 0.75 < r[i]['t'] <= 1.25, (i, r[i])


def test_storona_ne_zavisit_ot_zerkala_lista():
    """flipy: ось плана y вверх — наружная грань всё равно наружная."""
    g = _list('zalivka')[::-1].copy()
    r = _po_id(_plan(naruzhu=14.0), g, dict(FIT, flipy=True, shift_px=[100.0, 399.0]))
    assert [r[i]['klass'] for i in NARUZHNYE] == [OS.KRAJ_NAR] * 4, r


def test_odna_liniya_na_osi_i_mimo_nee():
    g = _list('odna')
    r = _po_id(_plan(), g)
    assert r['verh']['klass'] == OS.NA_LINII and r['verh']['vid'] == 'odna_liniya' and r['verh']['shirina_cm'] is None, r['verh']
    r = _po_id(_plan(naruzhu=12.0), g)
    assert r['verh']['klass'] == OS.MIMO, r['verh']


def test_vydumannaya_peregorodka_mimo():
    r = _po_id(_plan(peregorodka_x=140), _list('zalivka'))
    assert r['pereg']['klass'] == OS.MIMO and r['pereg']['prichina'].startswith('у оси пусто'), r['pereg']
    assert r['verh']['klass'] == OS.NA_LINII


def test_plan_sdvinut_celikom_mimo():
    p = _plan()
    for w in p['levels'][0]['walls']:
        w['from'] = [w['from'][0] + 70, w['from'][1] + 60]
        w['to'] = [w['to'][0] + 70, w['to'][1] + 60]
    res = OS.izmerit(p, _kak_skan(_list('zalivka')), FIT)
    assert res['sten_na_linii'] == 0 and res['na_linii'] == 0.0, res


def test_okno_bez_proema_v_plane_ne_lomaet_stenu():
    g = _list('zalivka')
    cv2.rectangle(g, _px(80, -15), _px(200, 14), 255, -1)
    for o in (-15, -6, 4, 13):                              # рама и стёкла: четыре тонкие линии
        cv2.rectangle(g, _px(80, o), _px(200, o + 1), 0, -1)
    r = _po_id(_plan(), g)
    assert r['verh']['klass'] == OS.NA_LINII and abs(r['verh']['t'] - 0.5) < 0.1, r['verh']


def test_mebel_u_steny_ne_menyaet_klass():
    g = _list('dve')
    cv2.rectangle(g, _px(30, 25), _px(150, 90), 0, 2)       # шкаф вдоль верхней стены
    r = _po_id(_plan(), g)
    assert r['verh']['klass'] == OS.NA_LINII, r['verh']


def test_pustoj_list_ne_izmerit_a_ne_mimo():
    res = OS.izmerit(_plan(), np.full((500, 600), 255, np.uint8), FIT)
    assert res['sten_ne_izmerit'] == res['sten'] == 5, res
    assert {r['prichina'] for r in res['steny']} == {'на листе нет чернил'}


def _pustotelaya(g, y0, y1, x0, x1, pero):
    """две грани пером `pero` px по наружным краям; координаты — см плана."""
    cv2.rectangle(g, _px(x0, y0), _px(x1, y0 + pero - 1), 0, -1)
    cv2.rectangle(g, _px(x0, y1 - pero), _px(x1, y1 - 1), 0, -1)


def _odna_stena(thickness, kind):
    return {'units': 'cm', 'levels': [{'id': 'l1', 'walls': [{'id': 'w', 'from': [0, 150], 'to': [400, 150], 'kind': kind, 'thickness': thickness}], 'openings': [], 'rooms': []}]}


def test_tolstye_linii_granej_eto_para_a_ne_propazha():
    """крупный лист: сама линия грани шире 6 см, но уже половины стены — это грань, а не выброшенный кусок."""
    g = np.full((500, 600), 255, np.uint8)
    _pustotelaya(g, 130, 170, 0, 400, 8)
    r = _po_id(_odna_stena(40, 'exterior'), g)['w']
    assert r['klass'] == OS.NA_LINII and r['vid'] == 'dve_linii' and abs(r['shirina_cm'] - 40) <= 3, r


def test_shirina_steny_ne_obrezana_dalnostyu_poiska():
    """у внутренней стены поиск ±30 см, а нарисована она шириной 40 см — ширину держит толщина плана, не дальность."""
    g = np.full((500, 600), 255, np.uint8)
    _pustotelaya(g, 130, 170, 0, 400, 2)
    cv2.rectangle(g, _px(0, 0), _px(400, 1), 0, -1)             # две чужие линии, чтобы стена не была крайней
    cv2.rectangle(g, _px(0, 299), _px(400, 300), 0, -1)
    p = _odna_stena(40, 'partition')
    p['levels'][0]['walls'] += [{'id': 'v', 'from': [0, 0], 'to': [400, 0], 'kind': 'exterior', 'thickness': 30},
                                {'id': 'n', 'from': [0, 300], 'to': [400, 300], 'kind': 'exterior', 'thickness': 30}]
    r = _po_id(p, g)['w']
    assert r['naruzhnaya'] is False and r['klass'] == OS.NA_LINII and r['vid'] == 'dve_linii', r


def test_uzkij_kusok_na_osi_eto_liniya_a_ne_pusto():
    g = np.full((500, 600), 255, np.uint8)
    cv2.rectangle(g, _px(0, 146), _px(400, 153), 0, -1)         # 8 см чернил на оси стены толщиной 30 см
    r = _po_id(_odna_stena(30, 'exterior'), g)['w']
    assert r['klass'] == OS.NA_LINII and r['vid'] == 'odna_liniya', r


def test_korotkaya_stena_ne_izmerit():
    p = _plan()
    p['levels'][0]['walls'].append({'id': 'melkaya', 'from': [100, 150], 'to': [130, 150], 'kind': 'partition', 'thickness': 10})
    r = _po_id(p, _list('zalivka'))
    assert r['melkaya']['klass'] == OS.NE_IZMERIT, r['melkaya']


def test_plan_i_list_ne_menyayutsya():
    p, g = _plan(), _kak_skan(_list('dve'))
    import copy
    p0, g0 = copy.deepcopy(p), g.copy()
    OS.izmerit(p, g, FIT)
    assert p == p0 and (g == g0).all()


def test_sveden_v_itog_i_komanda(tmp_path):
    import json
    cv2.imwrite(str(tmp_path / 'list.png'), _kak_skan(_list('zalivka')))
    (tmp_path / 'plan.json').write_text(json.dumps(_plan(naruzhu=14.0)), encoding='utf-8')
    (tmp_path / 'fit.json').write_text(json.dumps(FIT), encoding='utf-8')
    assert OS.main(['--plan', str(tmp_path / 'plan.json'), '--sheet', str(tmp_path / 'list.png'), '--fit', str(tmp_path / 'fit.json'), '--out', str(tmp_path / 'o.json')]) == 0
    res = json.loads((tmp_path / 'o.json').read_text(encoding='utf-8'))
    assert res['sten_na_krayu'] == 4 and res['sten_na_linii'] == 1 and res['na_linii_s_kraem'] == 1.0 and res['na_linii'] < 0.2, res


def _dver(stubs=((15, 45), (255, 285)), x=250):
    """перегородка по x=250 — не сплошная: огрызки (от, до по y) и дверное полотно наискосок."""
    g = _list('zalivka', peregorodka=False)
    for a, b in stubs:
        cv2.rectangle(g, _px(x - 6, a), _px(x + 5, b), 0, -1)
    cv2.line(g, _px(x, 100), _px(x + 90, 190), 0, 2)
    return g


def test_proem_s_kosyakami_schitaetsya_na_linii():
    res = OS.izmerit(_plan(), _kak_skan(_dver()), FIT)
    r = {x['id']: x for x in res['steny']}['pereg']
    assert r['klass'] == OS.PROEM and res['sten_proem'] == 1, r
    assert res['sten_na_linii'] == 5 and res['na_linii'] == 1.0, res


def test_kosyaki_chertami_bez_ogryzkov():
    r = _po_id(_plan(), _dver(stubs=((18, 22), (278, 282))))['pereg']
    assert r['klass'] == OS.PROEM, r


@pytest.mark.parametrize('g,plan', [
    (_dver(stubs=()), _plan()),                                  # перегородка по пустой комнате: упирается только в поперечные стены
    (_dver(stubs=((15, 45),)), _plan()),                         # огрызок лишь с одной стороны
    (_dver(), _plan(peregorodka_x=272)),                         # стена плана рядом с дверью, не на ней
], ids=['pustaya', 'odin-kosyak', 'ryadom'])
def test_bez_oboih_kosyakov_net_podderzhki(g, plan):
    r = _po_id(plan, g)['pereg']
    assert r['klass'] in (OS.MIMO, OS.NE_IZMERIT) and 'нет визуальной поддержки' in r['prichina'], r


def test_korotkaya_stena_meritsya_vtoroj_stupenyu():
    g = _list('zalivka', peregorodka=False)
    cv2.rectangle(g, _px(244, 0), _px(255, 80), 0, -1)
    p = _plan()
    p['levels'][0]['walls'][-1]['to'] = [250, 80]
    r = _po_id(p, g)['pereg']
    assert r['klass'] == OS.NA_LINII and r['stupen'] == 2 and r['secheniy'] >= 3, r


# ---------- две правки T-20261204-52 (совет 216 § 2) ----------

def _hod(n, naklon=0.0, shirina=12.0):
    return [[(i * naklon - shirina / 2, i * naklon + shirina / 2)] for i in range(n)]


@pytest.mark.parametrize('stolbcy,zhdu', [
    (_hod(4), True),                                   # ровный кусок вдоль оси
    (_hod(3), False),                                  # короче четырёх столбцов — поперечная черта
    (_hod(12, 0.1), True),                             # около 6° — вдоль
    (_hod(12, 0.35), False),                           # около 19° — наискось
    (_hod(8, 1.0), False),                             # 45°
    (_hod(3) + [[]] + _hod(3), False),                 # разрыв: подряд меньше четырёх
    ([c + [(9.0 + i, 15.0 + i)] for i, c in enumerate(_hod(6))], True),     # рядом косая полоса, но есть и ровная
], ids=['rovno', 'korotko', 'chut-pod-uglom', 'naiskos', '45', 'razryv', 'dve-polosy'])
def test_opora_vdol_osi(stolbcy, zhdu):
    assert OS._vdol_osi(stolbcy, 4) is zhdu


def test_kosye_steny_u_koncov_ne_kosyaki():
    """по оси плана пусто, а у обоих концов её пересекают косые стены: в одном столбце они «полоса на оси», вдоль оси не идут."""
    g = _list('zalivka', peregorodka=False)
    for y in (35, 265):
        cv2.line(g, _px(215, y - 35), _px(285, y + 35), 0, 12)
    r = _po_id(_plan(), g)['pereg']
    assert r['klass'] != OS.PROEM and 'нет визуальной поддержки' in r['prichina'], r


def test_secheniya_v_odnom_meste_ne_izmerit():
    """почти вся стена плана — проём, сечения остаются на кусочке у конца: о всей стене по ним не судим."""
    g = _list('zalivka', peregorodka=False)
    cv2.rectangle(g, _px(244, 200), _px(255, 300), 0, -1)
    r = _po_id(_plan(openings=[{'wall': 'pereg', 'type': 'door', 'offset': 0, 'width': 220}]), g)['pereg']
    assert r['klass'] == OS.NE_IZMERIT and r['prichina'].startswith('сечения покрывают меньше половины'), r
    r = _po_id(_plan(openings=[{'wall': 'pereg', 'type': 'door', 'offset': 40, 'width': 40}]), _list('zalivka'))['pereg']      # обычный проём правилу не мешает
    assert r['klass'] == OS.NA_LINII, r


# T-20261204-52, режим Д (совет 219 § 2): новая мерка только добавляет стены в счёт «на линии»
NYN = {'a': 'на линии', 'b': 'на линии', 'c': 'на линии', 'd': 'на линии', 'e': 'мимо', 'f': 'мимо', 'g': 'мимо', 'h': 'мимо', 'i': 'мимо'}
NOV = [{'id': i, 'klass': k} for i, k in (('a', OS.MIMO), ('b', OS.KRAJ), ('c', OS.NE_IZMERIT), ('d', OS.NA_LINII), ('e', OS.NA_LINII), ('f', OS.PROEM),
                                          ('g', OS.KRAJ_NAR), ('h', OS.NE_IZMERIT), ('i', OS.MIMO), ('chuzhaya', OS.NA_LINII))]


def test_d_vyklyuchen_po_umolchaniyu(monkeypatch):
    assert OS.STENY_D_VKL is False
    nyn = {'na_linii': ['a', 'b', 'c', 'd'], 'dobavleny': [], 'vsego': 9}
    assert OS.steny_na_linii(NYN, NOV) == nyn == OS.steny_na_linii(NYN, [])                  # ВЫКЛ — новая мерка не читается вовсе
    monkeypatch.setattr(OS, 'STENY_D_VKL', True)
    assert OS.steny_na_linii(NYN, NOV)['dobavleny'] == ['e', 'f']


def test_d_novaya_ne_snimaet_i_dobavlyaet_tolko_liniyu_i_proyom():
    d = OS.steny_na_linii(NYN, NOV, vkl=True)
    assert d['na_linii'][:4] == ['a', 'b', 'c', 'd']                                          # «мимо», «край», «не измерить» новой не снимают
    assert d['dobavleny'] == ['e', 'f'] and d['vsego'] == 9                                   # край и «не измерить» не добавляют; чужой стены нет
    assert OS.steny_na_linii(NYN, [], vkl=True)['na_linii'] == ['a', 'b', 'c', 'd']
