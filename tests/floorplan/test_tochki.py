"""Точки читателя и концы размеров — подсказка места стен (T-20261207-17; советы 274, 275, 275b). Синтетика: лист рисуется здесь же."""
import copy
import json
import math
import os
import sys

import cv2
import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi', 'steny'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'tools', 'floorplan'))
import podtyazhka as P  # noqa: E402
import tochki as TC  # noqa: E402
import tolshchina as T  # noqa: E402

W_PX, H_PX = 800, 600
SDVIG = 100                                      # px = см плана + 100 (масштаб 1)
FIT = {'scale_px_per_unit_cm': 1.0, 'shift_px': [SDVIG, SDVIG]}
C = TC.chisla()


@pytest.fixture(autouse=True)
def _bez_env(monkeypatch):
    monkeypatch.delenv('VKL_TOCHKI', raising=False)
    monkeypatch.delenv('FORMA_STROGO', raising=False)


def _steny(px=300):
    def w(i, a, b, kind='partition'):
        return {'id': i, 'from': list(a), 'to': list(b), 'thickness': 10, 'kind': kind}
    return [w('top', (0, 0), (600, 0), 'exterior'), w('right', (600, 0), (600, 400), 'exterior'), w('bottom', (600, 400), (0, 400), 'exterior'),
            w('left', (0, 400), (0, 0), 'exterior'), w('q', (150, 0), (150, 400)), w('p', (px, 0), (px, 400)), w('u', (450, 0), (450, 400))]


def _plan(px=300):
    return {'units': 'cm', 'levels': [{'walls': _steny(px), 'openings': [], 'rooms': []}]}


def _list(px=300):
    g = np.full((H_PX, W_PX), 235, np.uint8)
    for w in _steny(px):
        cv2.line(g, tuple(int(v) + SDVIG for v in w['from']), tuple(int(v) + SDVIG for v in w['to']), 30, 10)
    return cv2.GaussianBlur(g, (0, 0), 0.8)              # край линии мягкий, как на скане: на чисто двухцветной картинке порог Оцу пуст


def _otvet(plan, p_na_liste=300, view='flat'):
    """ответ модели: метры — как в `plan`, пиксели — где нарисовано (перегородка p на x = p_na_liste)."""
    o = copy.deepcopy(plan)
    o['sheet_view'], o['image_px'] = view, [W_PX, H_PX]
    for w in o['levels'][0]['walls']:
        for pole, key in (('px_from', 'from'), ('px_to', 'to')):
            x, y = w[key]
            x = p_na_liste if w['id'] == 'p' else x
            w[pole] = [x + SDVIG, y + SDVIG]
    return o


PASPORT = {'razmer_do': [W_PX, H_PX], 'razmer_posle': [W_PX, H_PX]}


def _D(plan, p_na_liste=300, view='flat', koncy=()):
    D = TC.razobrat(_otvet(plan, p_na_liste, view), PASPORT)
    D.update(kriv=None, koncy=list(koncy))
    return D


def _razmery(p_na_liste):
    """два напечатанных размера: внутренняя грань q → грань p и грань p → грань u (концы — доли 0–1000)."""
    def d(x0, x1, y=300):
        return {'dir': 'h', 'value_m': (x1 - x0) / 100.0, 'p1': [x0 * 1000 / W_PX, y * 1000 / H_PX], 'p2': [x1 * 1000 / W_PX, y * 1000 / H_PX]}
    x = p_na_liste + SDVIG
    return TC.razobrat_koncy([d(150 + SDVIG + 5, x - 5), d(x + 5, 450 + SDVIG - 5)], W_PX, H_PX)


def _vrezka(D, g, pred_p=None):
    """Ш4 по одной стене p: план — p на x=300; → (строка pred стены p, сводка)."""
    plan = _plan()
    walls = plan['levels'][0]['walls']
    wcm = [(np.array(w['from'], float), np.array(w['to'], float)) for w in walls]
    topx, s = T.to_px_fn(FIT)
    i = [w['id'] for w in walls].index('p')
    pred = {(0, n): {'id': w['id'], 'kind': w['kind'], 'uroven': 0, 'reshenie': 'net'} for n, w in enumerate(walls)}
    if pred_p:
        pred[(0, i)].update(pred_p)
    sv = TC.vrezka(pred, {0: (walls, wcm, {})}, lambda li, n: P.Stena(topx, s, *wcm[n]), topx, P.ink_dt(g), s, D, (), P.load_rules(), 2.0)
    return pred[(0, i)], sv


def _x_steny(plan, wid='p'):
    w = next(w for w in plan['levels'][0]['walls'] if w['id'] == wid)
    return (w['from'][0] + w['to'][0]) / 2


def _x_posle(row):
    """куда встанет p по строке подтяжки, см плана: нормаль стены (0,0)→(0,400) смотрит в −x."""
    return 300 - row['d_cm']


# ---------- Ш1, Ш2 ----------

def test_bez_polej_tochek_nichego(tmp_path):
    plan = _plan()
    assert TC.razobrat(plan, PASPORT) is None
    f = tmp_path / 'plan.png'
    cv2.imwrite(str(f), _list())
    assert TC.zapisat(tmp_path, plan, PASPORT, f) is None and not (tmp_path / TC.FAJL).exists()


def test_razmer_ne_tot_i_bez_pasporta():
    o = _otvet(_plan())
    assert TC.razobrat(o, None)['ok'] is False
    o['image_px'] = [W_PX // 2, H_PX // 2]
    r = TC.razobrat(o, PASPORT)
    assert r['ok'] is False and r['prichina'].startswith('точки: размер не тот')


def test_perevod_v_pikseli_lista_i_vybrosy():
    o = _otvet(_plan())
    for w in o['levels'][0]['walls']:
        w['px_from'], w['px_to'] = [v / 2 for v in w['px_from']], [v / 2 for v in w['px_to']]
    o['image_px'] = [W_PX // 2, H_PX // 2]
    o['levels'][0]['walls'][0]['px_from'] = [5000, 5]
    r = TC.razobrat(o, {'razmer_do': [W_PX, H_PX], 'razmer_posle': [W_PX // 2, H_PX // 2]})
    assert r['ok'] and r['vykinuto']['vne_kartinki'] == 1 and r['steny'][0]['q'] == [None, [700.0, 100.0]] and r['steny'][0]['byli']


def test_spor_uzla_vykidyvaet_tochki():
    o = _otvet(_plan())
    o['levels'][0]['walls'][0]['px_from'] = [300, 300]          # угол (0,0): у left тот же узел на месте
    r = TC.razobrat(o, PASPORT)
    assert r['vykinuto']['uzel_spor'] == 1 and r['steny'][0]['q'][0] is None and r['steny'][3]['q'][1] is None


def test_sverka_godnost():
    v = TC.sverit(_D(_plan())['steny'])
    assert v['goden'] and v['dolya'] == 1.0 and abs(v['sim'][0] - 1.0) < 1e-6
    D = _D(_plan())
    for i, w in enumerate(D['steny']):                          # половина точек — куда попало
        if i % 2:
            w['q'] = [[q[0] + 40 + 25 * i, q[1] - 30 - 20 * i] for q in w['q']]
    assert TC.sverit(D['steny'])['goden'] is False
    assert TC.sverit(_D(_plan())['steny'][:1])['goden'] is False


def test_kosoj_list():
    D = _D(_plan())
    assert TC.kosoj_list(D) is None
    assert TC.kosoj_list(dict(D, sheet_view='perspective')) and TC.kosoj_list(dict(D, sheet_view=None)) and TC.kosoj_list(dict(D, kriv=True))
    assert TC.kosoj_list(dict(D, sheet_view='bent', kriv=True, vypryamlen=True)) is None


def test_golos_vypryamleniya_do_chteniya(monkeypatch, tmp_path):
    from types import SimpleNamespace
    f = tmp_path / 'plan.png'
    cv2.imwrite(str(f), _list())
    monkeypatch.setitem(sys.modules, 'vypryamlenie_do', None)                       # модуля нет — голоса нет
    assert TC.zamer_krivizny(f) is None and TC.vypryamlen_do(tmp_path) is False
    VD = SimpleNamespace(load_rules=lambda: {}, otrezki=lambda g, R: g.shape, zamer=lambda S, R: S, nuzhno=lambda m, R: m == (H_PX, W_PX),
                         vypryamlen=lambda wd: wd == tmp_path)
    monkeypatch.setitem(sys.modules, 'vypryamlenie_do', VD)
    assert TC.zamer_krivizny(f) is True and TC.vypryamlen_do(tmp_path) is True and TC.vypryamlen_do(None) is False


# ---------- Ш4 ----------

def test_b_tochka_vybiraet_liniyu():
    row, sv = _vrezka(_D(_plan(), 320), _list(320), {'reshenie': 'dvigat', 'd_cm': 20.0})          # подтяжка хочет в −x, линия и точка — в +x
    assert row['tochka'] == 'b' and abs(_x_posle(row) - 320) <= 2 and sv['predlozheno_b'] == 1


def test_b_net_linii_u_tochki_zapret():
    row, sv = _vrezka(_D(_plan(), 340), _list(320), {'reshenie': 'dvigat', 'd_cm': 25.0})
    assert row['reshenie'] == 'net' and row['zapret_tochki'] and sv['zapreshcheno_b'] == 1


def test_v_odin_golos_ne_dvigaet_dva_dvigayut():
    g = _list(320)
    row, sv = _vrezka(_D(_plan(), 320), g)
    assert row['reshenie'] == 'net' and sv['predlozheno_v'] == 0
    row, sv = _vrezka(_D(_plan(), 320, koncy=_razmery(320)), g)
    assert sv['sten_s_koncom'] >= 1 and row['tochka'] == 'v' and abs(_x_posle(row) - 320) <= 2


def test_gemini_odin_ne_dvigaet_no_zapreshchaet():
    D = _D(_plan(), 320, koncy=_razmery(320))
    for w in D['steny']:
        if w['id'] == 'p':
            w['q'] = [None, None]
    g = _list(320)
    assert _vrezka(D, g)[0]['reshenie'] == 'net' and 'tochka' not in _vrezka(D, g)[0]
    row, sv = _vrezka(D, g, {'reshenie': 'dvigat', 'd_cm': 25.0})
    assert row['zapret_tochki'] and sv['zapret_gemini'] == 1


def test_spor_istochnikov_i_kosoj_list_molchat():
    zayavka = {'reshenie': 'dvigat', 'd_cm': 25.0}
    row, _sv = _vrezka(_D(_plan(), 260, koncy=_razmery(320)), _list(320), zayavka)           # точка и конец расходятся на 60 см
    assert row['d_cm'] == 25.0 and 'tochka' not in row and 'zapret_tochki' not in row
    row, sv = _vrezka(_D(_plan(), 340, view='perspective'), _list(320), zayavka)
    assert row['d_cm'] == 25.0 and 'zapret_tochki' not in row and sv['kosoj']


def test_stena_na_linii_ne_trogaetsya():
    row, sv = _vrezka(_D(_plan(), 320, koncy=_razmery(320)), _list(300), {'reshenie': 'dvigat', 'd_cm': -20.0})
    assert row['d_cm'] == -20.0 and sv['predlozheno_b'] == sv['predlozheno_v'] == 0


# ---------- подтяжка целиком ----------

def _gon(g, D, vkl):
    R = dict(P.load_rules(), vkl_tochki=vkl, vkl_b=True, vkl_b_polosa=True)      # T-20261207-28 Ф1: Б в бою ВЫКЛ (TG 4404), точки живут внутри Б — тест включает её сам
    return P.podtyanut(_plan(), g, FIT, R, **({'tochki': D} if D else {}))


def test_vse_na_linii_vkl_pobajtno_kak_bez_tochek():
    g = _list()
    a, _z = _gon(g, None, True)
    b, zh = _gon(g, _D(_plan(), koncy=_razmery(300)), True)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True) and zh['svodka']['tochki']['goden']


def test_vykl_pobajtno_i_ugly_cely_pri_vkl():
    g = _list(320)
    a, _z = _gon(g, None, False)
    b, zh = _gon(g, _D(_plan(), 320), False)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True) and zh['svodka']['tochki']['vkl'] is False
    c, _zc = _gon(g, _D(_plan(), 320, koncy=_razmery(320)), True)
    for w in c['levels'][0]['walls']:                              # угол 90° до — 90° после (±0,5°)
        ugol = math.degrees(math.atan2(w['to'][1] - w['from'][1], w['to'][0] - w['from'][0]))
        assert abs((ugol + 45) % 90 - 45) <= 0.5, w['id']


# ---------- форма ----------

def test_zaprety_sdviga_sosedi():
    def plan(vtoraya_k, ugol_deg):
        n = [math.cos(math.radians(ugol_deg)) * 200, math.sin(math.radians(ugol_deg)) * 200]
        return {'units': 'cm', 'levels': [{'walls': [
            {'id': 'w', 'from': [0, 0], 'to': [0, 300], 'thickness': 10}, {'id': 'n', 'from': [0, 0], 'to': [-200, 0], 'thickness': 10},
            {'id': 'm', 'from': [0, 300], 'to': [vtoraya_k * n[0], 300 + n[1]], 'thickness': 10}], 'openings': [], 'rooms': []}]}
    import hold_b as HB
    for ugol in (90.0, 45.0):
        a = plan(-1, ugol)
        b = HB.hold_fit(a, [{'id': 'w', 'a': np.array([0.0, 0.0]), 'b': np.array([0.0, 300.0]), 'd': (15.0, 0.0), 'tol': 9.0}], 1.0)
        for w0, w1 in zip(a['levels'][0]['walls'], b['levels'][0]['walls']):              # соседи ⊥ и косой 45°: углы те же до 0,01°
            u0, u1 = (math.atan2(w['to'][1] - w['from'][1], w['to'][0] - w['from'][0]) for w in (w0, w1))
            assert abs(math.degrees(u1 - u0)) <= 0.01, (ugol, w0['id'])
        assert _x_steny(b, 'w') == pytest.approx(15.0)
        assert TC.zaprety_sdviga(a, b, 0, ['w'], 15.0, 1.0, set()) is None
        assert 'держится' in TC.zaprety_sdviga(a, b, 0, ['w'], 15.0, 1.0, {'n'})
    ostryj = plan(-1, 75.0)
    ostryj['levels'][0]['walls'][2]['to'] = [-68.4, 488.0]                               # 20° к стене w
    assert 'под углом' in TC.zaprety_sdviga(ostryj, ostryj, 0, ['w'], 15.0, 1.0, set())


def test_sverka_formy_lovit_sdvig_po_tochke():
    a = _plan()
    b = copy.deepcopy(a)
    for w in b['levels'][0]['walls']:
        if w['id'] == 'p':
            w['from'], w['to'] = [350, 0], [350, 400]
    R = P.load_rules()
    assert any(wid == 'p' and 'поперёк' in why for _li, wid, why in P.sverka_formy(a, b, 1.0, {(0, 'p'): 30.0}, R))


def test_forma_strogo_meryaet_kosuyu(monkeypatch):
    def plan(grad):
        t = math.radians(45.0 + grad)
        return {'units': 'cm', 'levels': [{'walls': [{'id': 'a', 'from': [0, 0], 'to': [500, 0]}, {'id': 'k', 'from': [500, 0], 'to': [500 + 500 * math.cos(t), 500 * math.sin(t)]}]}]}
    R = P.load_rules()
    assert not P.strogo(R)
    assert not P.forma_iskazhenie(plan(0), plan(1.0), R)['ugly_narusheno']
    strogaya = dict(R, forma_strogo=True, forma_strogo_s=1.0)
    assert P.forma_iskazhenie(plan(0), plan(1.0), strogaya)['ugly_narusheno'] and not P.forma_iskazhenie(plan(0), plan(0.2), strogaya)['ugly_narusheno']
    monkeypatch.setenv('FORMA_STROGO', '1')
    assert P.strogo(R)


# ---------- файл и концы (p1/p2 в labels6-try.json пишет читатель, T-20261207-16) ----------

def test_fajl_koncy_i_stolbcy(tmp_path):
    f, drugoj = tmp_path / 'plan.png', tmp_path / 'drugoj.png'
    cv2.imwrite(str(f), _list(320))
    cv2.imwrite(str(drugoj), _list(300))
    TC.zapisat(tmp_path, _otvet(_plan(), 320), PASPORT, f)
    labels = tmp_path / 'labels6-try.json'
    x = lambda v: v * 1000 / W_PX
    labels.write_text(json.dumps({'dims': [{'dir': 'h', 'value_m': 1.6, 'p1': [x(255), 500], 'p2': [x(415), 500]}, {'dir': 'h', 'value_m': 1.0, 'p1': None, 'p2': None}]}), encoding='utf-8')
    assert TC.dobavit_koncy(tmp_path, labels, drugoj) == 0 and TC.dobavit_koncy(tmp_path, labels, f) == 1
    D = TC.dlya_lista(tmp_path, f)
    assert D['koncy'][0]['cm'] == 160.0 and TC.dlya_lista(tmp_path, drugoj) is None
    topx, s = T.to_px_fn(FIT)
    segs = [(*w['from'], *w['to'], 10, w['id']) for w in _steny()]
    sv, po_stene = TC.stolbec(D, segs, topx, s)
    assert sv['goden'] and po_stene['p'] > 1.0 and po_stene['top'] == 0.0
    assert TC.stolbec_koncov(D, segs, topx, s, P.ink_dt(_list(320)))['q'] == 0.0


# ---------- вшивки: замер (Ш3, Ш5) и сборка tochki.json в /try ----------

def test_zamer_vetka_fit_so_stolbcami_i_bez(tmp_path):
    import csv
    import subprocess
    f = tmp_path / 'plan.png'
    cv2.imwrite(str(f), _list())
    plan = tmp_path / 'plan.json'
    plan.write_text(json.dumps(_plan()), encoding='utf-8')
    skript = os.path.join(HERE, '..', '..', 'tools', 'floorplan', 'etazhi', 'steny', 'work', 'vetka_fit.py')

    def zamer(out, vkl):
        r = subprocess.run([sys.executable, '-B', skript, '--plan', str(plan), '--sheet', str(f), '--out', str(tmp_path / out)], capture_output=True, text=True, timeout=600,
                           env=dict(os.environ, VKL_TOCHKI=vkl, CI='true'))
        assert r.returncode == 0, r.stderr[-600:]
        rows = list(csv.DictReader(open(tmp_path / out / 'walls.csv', encoding='utf-8')))
        return json.loads(r.stdout.strip().splitlines()[-1]), rows
    j0, bez = zamer('bez', '1')
    assert 'tochki' not in j0 and 'tochka_tau' not in bez[0]
    TC.zapisat(tmp_path, _otvet(_plan()), PASPORT, f)
    labels = tmp_path / 'labels6-try.json'
    labels.write_text(json.dumps({'dims': [{'dir': 'h', 'value_m': 1.4, 'p1': [255 * 1000 / W_PX, 500], 'p2': [395 * 1000 / W_PX, 500]}]}), encoding='utf-8')
    assert TC.dobavit_koncy(tmp_path, labels, f) == 1
    for out, vkl in (('vykl', '0'), ('vkl', '1')):
        j, rows = zamer(out, vkl)
        assert j['fit'] == j0['fit'] and j['tochki']['goden'] and j['tochki']['start_vzyat'] is False      # всё на линии: место то же, что без точек
        assert all('tochka_tau' in r and 'konec_gemini_tau' in r for r in rows)
        assert [{k: v for k, v in r.items() if k not in ('tochka_tau', 'konec_gemini_tau')} for r in rows] == bez


def test_try_etazhi_sobiraet_tochki_zadaniya(tmp_path):
    from types import SimpleNamespace
    import try_etazhi as TE
    f = tmp_path / 'sheet.png'
    cv2.imwrite(str(f), _list(320))
    run = tmp_path / 'run'
    opus = run / 'sid-1' / 'opus'
    for d in (opus, run / 'vetka-a', run / 'vlm6' / 'sid-1'):
        d.mkdir(parents=True)
    ctx = SimpleNamespace(run=run, sid='sid-1')
    pc = opus / 'plan-clean.json'
    (opus / 'plan.json').write_text(json.dumps(_plan()), encoding='utf-8')
    assert TE.tochki_zadaniya(ctx, pc, f, f, None) is None and not (opus / TC.FAJL).exists()             # ответ без точек — ничего
    (opus / 'plan.json').write_text(json.dumps(_otvet(_plan(), 320)), encoding='utf-8')
    (run / 'vetka-a' / 'calls.jsonl').write_text(json.dumps(dict(PASPORT, id='sid-1__b')) + '\n', encoding='utf-8')
    (run / 'vlm6' / 'sid-1' / 'labels6-try.json').write_text(
        json.dumps({'dims': [{'dir': 'h', 'value_m': 1.6, 'p1': [255 * 1000 / W_PX, 500], 'p2': [415 * 1000 / W_PX, 500]}]}), encoding='utf-8')
    D = TE.tochki_zadaniya(ctx, pc, f, f, None)
    assert D['ok'] and D['sheet_view'] == 'flat' and len(D['koncy']) == 1
