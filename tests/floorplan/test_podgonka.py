"""Вырожденная подгонка плана к листу (T-20261130-podgonka-vyrozhd; совет 117 § 1; `tools/floorplan/etazhi/podgonka.py` + `try_sverka.fit_T/privyazka` + `nomera.sverit`).
Без сети, моделей и данных DEV (идёт в CI, job planner). Лист рисуется в тесте (cv2), план — сетка 2×2 как в test_nomera.
  • признак: рамка плана после подгонки / рамка чернил листа < 0,15 → вырождена; масштаб против масштаба по площадям > 2× — вырождена тоже (второй, независимый);
    порог читается из json и не выходит за коридор 0,035…0,4; здоровая подгонка — ТОТ ЖЕ объект fit (побайтно);
  • вырожденная → вторая попытка той же подгонки (масштаб по площадям ±30 %): ложится — `ispravlena`, масштаб ≈ настоящему; не ложится — `vyrozhdena`, масштаб/сдвиг прежние;
    вторая попытка — ОДИН раз на задание (память по пути fit.json); нет картинки — рамка точек 8b, второй попытки нет;
  • потребители: `fit_T` на `vyrozhdena` → None (ДК молчит); `privyazka` для номеров — запасная «по площадям (подгонка вырождена)», для положения — T = None; нет и её —
    `kak = «вырождена»`, номера `net_privyazki` с причиной, а не «сверено 0 из N»; `ispravlena` — как здоровая; блока нет — как было (−контроль);
  • −контроль: на базе (`fit_T` без чтения блока) эти проверки красные."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import nomera as NM  # noqa: E402
import podgonka as PG  # noqa: E402
import try_sverka as TS  # noqa: E402

GRID = [(0, 0, 4, 3), (4, 0, 9, 3), (0, 3, 4, 6.5), (4, 3, 9, 6.5)]
S_TRUE, SHIFT = 0.9, [150.0, 100.0]                      # px на см; лист 1200×900: план 9×6,5 м → 810×585 px
SHEET_PX = [1200, 900]
V = PG.rules()


def plan(rooms=GRID):
    walls = []
    for (x0, y0, x1, y1) in rooms:
        for a, b, ext in (((x0, y0), (x1, y0), y0 == 0), ((x1, y0), (x1, y1), x1 >= 9), ((x0, y1), (x1, y1), y1 == 6.5), ((x0, y0), (x0, y1), x0 == 0)):
            walls.append({'id': 'w%d' % (len(walls) + 1), 'from': list(a), 'to': list(b), 'kind': 'exterior' if ext else 'interior'})
    rs = [{'id': 'r%d' % (i + 1), 'name': 'Комната', 'polygon': [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], 'area': (x1 - x0) * (y1 - y0)} for i, (x0, y0, x1, y1) in enumerate(rooms)]
    return {'version': 1, 'units': 'm', 'levels': [{'id': 'L0', 'walls': walls, 'openings': [], 'rooms': rs}]}


def fit_of(s=S_TRUE, shift=SHIFT, inl=0.95, **kw):
    return {'found': 'fit', 'scale_px_per_unit_cm': s, 'shift_px': list(shift), 'residual_mean_px_capped': 0.5, 'residual_median_px': 0.4, 'inliers_share_le_3px': inl,
            'flipy': False, 'sheet_px': list(SHEET_PX), 'start': {'s0': 1.0}, 'rot_deg': 0.0, 'rot_center_cm': None, **kw}


def sheet_png(tmp_path, name='sheet.png', diagonal=False):
    cv2 = pytest.importorskip('cv2')
    np = pytest.importorskip('numpy')
    pytest.importorskip('scipy')
    rng = np.random.default_rng(1)                          # серая «бумага» с шумом: на чисто-белом листе Оцу даёт порог 0 и чернил нет
    img = np.clip(236 + rng.normal(0, 3, (SHEET_PX[1], SHEET_PX[0], 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
    ink = (30, 30, 30)
    if diagonal:                                          # чужой рисунок: диагонали, к стенам плана не подходят
        for i in range(-900, 1200, 70):
            cv2.line(img, (i, 0), (i + 900, 900), ink, 3)
    else:
        for (x0, y0, x1, y1) in GRID:
            cv2.rectangle(img, (int(round(150 + x0 * 100 * S_TRUE)), int(round(100 + y0 * 100 * S_TRUE))),
                          (int(round(150 + x1 * 100 * S_TRUE)), int(round(100 + y1 * 100 * S_TRUE))), ink, 3)
    img = cv2.GaussianBlur(img, (0, 0), 1.2)                # сглаживание, как у скана: на резком двухуровневом листе Оцу берёт порог на самом тёмном уровне и чернил нет
    p = tmp_path / name
    assert cv2.imwrite(str(p), img) and p.stat().st_size > 0      # тихий отказ записи (диск/квота) иначе даёт «листа нет» и подгонку как была
    return p


def tab(areas=True, drop=()):
    st = []
    for i, (x0, y0, x1, y1) in enumerate(GRID):
        if i in drop:
            continue
        a = (x1 - x0) * (y1 - y0) if areas else None
        st.append({'nomer': i, 'nazvanie': 'Помещение %d' % (i + 1), 'imya_na_liste': False, 'imya_iz_slov': False, 'iz_teksta': False,
                   'pt': [round(50 * (x0 + x1)), round(50 * (y0 + y1))], 'dlina': {'znach': None, 'src': None, 'plan': None}, 'shirina': {'znach': None, 'src': None, 'plan': None},
                   'ploshchad': {'znach': a, 'src': 'plan' if a else None, 'plan': {'znach': a} if a else None}})
    return {'stroki': st, 'obshchaya': {'ploshchad': {'znach': None}}}


# ── правила: коридор и _why ───────────────────────────────────────────────────────────────────────────────────

def test_porog_iz_json_v_koridore():
    lo, hi = V['koridor_dolya_ramki']
    assert (lo, hi) == (0.035, 0.4) and V['min_dolya_ramki'] == 0.15 and lo <= PG.porog(V) <= hi
    assert PG.porog({**V, 'min_dolya_ramki': 0.9}) == 0.4 and PG.porog({**V, 'min_dolya_ramki': 0.001}) == 0.035      # вне коридора — ближайшая граница
    for k in ('min_dolya_ramki', 'koridor', 'max_otnoshenie_masshtaba', 'dopusk_masshtaba', 'min_tochek_8b'):
        assert len(V['_why_' + k]) > 60, k
    assert len(V['_why']) > 200


# ── признак: чистые части (без cv2) ─────────────────────────────────────────────────────────────────────────

SEGS = [(0.0, 0.0, 900.0, 0.0, 0.0, 'a'), (900.0, 0.0, 900.0, 650.0, 0.0, 'b'), (0.0, 650.0, 900.0, 650.0, 0.0, 'c'), (0.0, 0.0, 0.0, 650.0, 0.0, 'd')]
INK = (150.0, 100.0, 960.0, 685.0)


def test_priznak_dolya_ramki_i_masshtab_po_ploshchadyam():
    ok = PG.priznaki(fit_of(), SEGS, INK, 58.5, V)
    assert not ok['vyrozhdena'] and abs(ok['dolya_ramki'] - 1.0) < 0.01 and abs(ok['otnoshenie_masshtaba'] - 1.0) < 0.01
    kus = PG.priznaki(fit_of(s=0.024, shift=[500.0, 400.0]), SEGS, INK, 58.5, V)                 # план — кусочек листа
    assert kus['p1'] and kus['p2'] and kus['vyrozhdena'] and kus['dolya_ramki'] < 0.01
    # граница признака 1: доля ровно на пороге — не вырождена («меньше»), чуть ниже — вырождена
    s_gr = 0.9 * (0.15 ** 0.5)
    assert not PG.priznaki(fit_of(s=s_gr * 1.001), SEGS, INK, None, V)['p1'] and PG.priznaki(fit_of(s=s_gr * 0.999), SEGS, INK, None, V)['p1']
    # второй признак независим: рамка в норме (≥ 0,15), а масштаб вдвое больше масштаба по площадям — вырождена
    big = PG.priznaki(fit_of(s=1.9), SEGS, INK, 58.5, V)
    assert not big['p1'] and big['p2'] and big['vyrozhdena']
    assert PG.priznaki(fit_of(), SEGS, None, 58.5, V)['vyrozhdena'] is False                        # рамки нет — признак не определён, не «вырождена»


def test_ramka_tochek_8b_porog_tochek():
    assert PG.ramka_tochek(tab(), (1000, 1000), 3) == (200.0, 150.0, 650.0, 475.0)
    assert PG.ramka_tochek(tab(drop=(0, 1)), (1000, 1000), 3) is None                                  # две точки — мало


# ── proverit: лист рисуется в тесте ─────────────────────────────────────────────────────────────────────────

def test_zdorovaya_podgonka_tot_zhe_obekt(tmp_path):
    f = fit_of()
    f0 = copy.deepcopy(f)
    assert PG.proverit(f, plan(), sheet_png(tmp_path), tab()) is f and f == f0 and 'vyrozhd' not in f      # −контроль: невырожденная — побайтно та же


def test_vyrozhdennaya_vtoraya_popytka_lozhitsya(tmp_path):
    f = fit_of(s=0.024, shift=[500.0, 400.0], inl=0.97)
    f0 = copy.deepcopy(f)
    out = PG.proverit(f, plan(), sheet_png(tmp_path), tab())
    assert f == f0 and out is not f                                                                    # вход не меняется
    b = out['vyrozhd']
    assert b['itog'] == 'ispravlena' and b['popytka'] == 2 and b['bylo']['scale'] == 0.024 and b['bylo']['p1'] and b['bylo']['p2']
    assert abs(out['scale_px_per_unit_cm'] - S_TRUE) / S_TRUE < 0.05 and out['inliers_share_le_3px'] >= 0.8
    assert abs(out['shift_px'][0] - SHIFT[0]) < 15 and abs(out['shift_px'][1] - SHIFT[1]) < 15
    T = TS.fit_T(out, TS.rules()['privyazka'])                                                         # исправленная — как здоровая: привязка есть
    assert T is not None and abs(T['ax'] * 100 * S_TRUE - 1.0) < 0.06
    assert TS.vyrozhdena(out) is None


def test_vtoraya_ne_legla_vyrozhdena_masshtab_i_sdvig_prezhnie(tmp_path):
    f = fit_of(s=0.024, shift=[500.0, 400.0], inl=0.97)
    out = PG.proverit(f, plan(), sheet_png(tmp_path, diagonal=True), tab())
    b = out['vyrozhd']
    assert b['itog'] == 'vyrozhdena' and 'вырождена' in b['prichina'] and 'не легла' in b['prichina']
    assert out['scale_px_per_unit_cm'] == 0.024 and out['shift_px'] == [500.0, 400.0]                  # fit.json «до» не подменяем
    assert TS.vyrozhdena(out) and TS.fit_T(out, TS.rules()['privyazka']) is None                      # ДК, читающая fit_T, молчит


def test_pamyat_na_zadanie_vtoraya_popytka_odin_raz(tmp_path, monkeypatch):
    n = []
    real = PG._vtoraya
    monkeypatch.setattr(PG, '_vtoraya', lambda *a, **k: (n.append(1), real(*a, **k))[1])
    sheet = sheet_png(tmp_path)
    f = fit_of(s=0.024, shift=[500.0, 400.0], inl=0.97)
    a = PG.proverit(f, plan(), sheet, tab(), kljuch='/x/overlay/fit.json')
    b = PG.proverit(copy.deepcopy(f), plan(), sheet, tab(), kljuch='/x/overlay/fit.json')            # второе место читает тот же fit.json
    assert a is b and len(n) == 1
    PG.proverit(fit_of(s=0.025, shift=[500.0, 400.0], inl=0.97), plan(), sheet, tab(), kljuch='/x/overlay/fit.json')   # fit другой — считаем заново
    assert len(n) == 2


def test_bez_kartinki_ramka_tochek_8b_vtoroj_popytki_net():
    pytest.importorskip('cv2')
    pytest.importorskip('scipy')
    t = tab()                                                                                              # рамка точек ≈ 540×292 px листа 1200×900; здоровый план (810×585) в 3 раза больше
    kus = fit_of(s=0.024, shift=[500.0, 400.0], inl=0.97)
    out = PG.proverit(kus, plan(), None, t)
    assert out['vyrozhd']['itog'] == 'vyrozhdena' and 'второй попытки нет' in out['vyrozhd']['prichina'] and out['vyrozhd']['bylo']['ramka'] == 'точки 8b'
    ok = fit_of()
    assert PG.proverit(ok, plan(), None, t) is ok                                                        # здоровая и без картинки — как была
    assert PG.proverit(kus, plan(), None, None) is kus                                                   # ни картинки, ни точек — признак не определён, подгонка как была


def test_ne_primenimaya_podgonka_ne_trogaem(tmp_path):
    for bad in (None, {}, fit_of(found='не проверено'), fit_of(flipy=True), fit_of(rot_deg=3.0), fit_of(s=0), {'found': 'fit', 'scale_px_per_unit_cm': 1.0}):
        assert PG.proverit(bad, plan(), None, tab()) is bad


# ── потребители блока ─────────────────────────────────────────────────────────────────────────────────────────

FIT100 = {'found': 'fit', 'scale_px_per_unit_cm': 1.0, 'shift_px': [0, 0], 'inliers_share_le_3px': 0.97, 'flipy': False, 'rot_deg': 0.0, 'sheet_px': [1000, 1000]}
VYR = {'v': 1, 'itog': 'vyrozhdena', 'prichina': 'подгонка плана к листу вырождена (площадь плана после подгонки — 0,3 % от рамки чернил листа)', 'popytka': 2, 'bylo': {}}


def test_fit_T_na_vyrozhdennoj_none_ispravlennaya_kak_zdorovaya():
    PV = TS.rules()['privyazka']
    assert TS.fit_T(FIT100, PV) is not None                                                              # −контроль: блока нет — как было
    assert TS.fit_T(dict(FIT100, vyrozhd=VYR), PV) is None and TS.vyrozhdena(dict(FIT100, vyrozhd=VYR)) == VYR['prichina']
    isp = dict(FIT100, vyrozhd=dict(VYR, itog='ispravlena'))
    assert TS.fit_T(isp, PV) is not None and TS.vyrozhdena(isp) is None


def test_privyazka_dlya_nomerov_po_ploshchadyam_dlya_polozheniya_none():
    f = dict(FIT100, vyrozhd=VYR)
    n = TS.privyazka(tab(), plan(), sheet_px=(1000, 1000), fit=f)                                         # номера: запасная по площадям остаётся
    assert n['T']['how'] == 'по площадям (подгонка вырождена)' and n['T']['n'] == 4 and n['vyrozhdena']
    p = TS.privyazka(tab(), plan(), sheet_px=(1000, 1000), fit=f, dlya='polozhenie')                        # положение: по площадям не подставляем
    assert p['T'] is None and 'вырождена' in p['prichina'] and 'по положению не проверяем' in p['prichina']
    z = TS.privyazka(tab(), plan(), sheet_px=(1000, 1000), fit=FIT100)                                     # −контроль: здоровая — по чернилам первой
    assert z['T']['how'] == 'по чернилам' and z['vyrozhdena'] is None


def test_sverka_C5_na_vyrozhdennoj_molchit_s_prichinoj():
    res = TS.sverit(tab(), plan(), sheet_px=(1000, 1000), fit=dict(FIT100, vyrozhd=VYR))
    assert res['privyazka']['kak'] == 'вырождена' and res['pometki'] == [] and res['itog']['strok_s_komnatoj'] == 0
    assert all('вырождена' in r['ne_sverino'][0] for r in res['stroki'])
    ok = TS.sverit(tab(), plan(), sheet_px=(1000, 1000), fit=FIT100)                                       # −контроль
    assert ok['privyazka']['kak'] == 'по чернилам' and ok['itog']['strok_s_komnatoj'] == 4


def test_nomera_vyrozhdena_po_ploshchadyam_svereny_a_net_nichego_net_privyazki_s_prichinoj():
    f = dict(FIT100, vyrozhd=VYR)
    nom = NM.sobrat(tab())
    sv = NM.sverit(nom, tab(), plan(), fit=f, sheet_px=(1000, 1000))
    assert sv['privyazka']['kak'] == 'по площадям (подгонка вырождена)' and sv['sverennye'] == [0, 1, 2, 3]       # «сверено» растёт: на вырожденной было 0
    t2 = tab(areas=False)
    nom2 = NM.sobrat(t2)
    sv2 = NM.sverit(nom2, t2, plan(), fit=f, sheet_px=(1000, 1000))
    assert sv2['privyazka']['kak'] == 'вырождена' and sv2['sverennye'] == []
    (r,) = sv2['raskhozhdeniya']
    assert r['vid'] == 'net_privyazki' and 'вырождена' in r['tekst'] and sv2['itog']['net_privyazki'] is True
    sv3 = NM.sverit(nom2, t2, plan(), fit=FIT100, sheet_px=(1000, 1000))                                    # −контроль: блока нет — по чернилам, все сверены
    assert sv3['privyazka']['kak'] == 'по чернилам' and sv3['sverennye'] == [0, 1, 2, 3]


# ── тёмный край фото и тусклый чертёж (находка шага 3: bWQn3S, lCS4S5) ────────────────────────────────────────

def sheet_dark_png(tmp_path, strip=True, name='dark.png'):
    """Тёмное малоконтрастное фото: бумага ~165, линии ~125, слева тёмная полоса (как стол/скрепка у края)."""
    cv2 = pytest.importorskip('cv2')
    np = pytest.importorskip('numpy')
    pytest.importorskip('scipy')
    rng = np.random.default_rng(2)
    img = np.clip(165 + rng.normal(0, 2, (SHEET_PX[1], SHEET_PX[0], 1)), 0, 255).astype(np.uint8).repeat(3, axis=2)
    if strip:
        img[:, :70] = 25
    for (x0, y0, x1, y1) in GRID:
        cv2.rectangle(img, (int(round(150 + x0 * 100 * S_TRUE)), int(round(100 + y0 * 100 * S_TRUE))),
                      (int(round(150 + x1 * 100 * S_TRUE)), int(round(100 + y1 * 100 * S_TRUE))), (125, 125, 125), 3)
    img = cv2.GaussianBlur(img, (0, 0), 1.0)
    p = tmp_path / name
    cv2.imwrite(str(p), img)
    return p


def test_temnyj_kraj_ramka_chernil_eto_chertezh_a_ne_polosa(tmp_path, monkeypatch):
    p = sheet_dark_png(tmp_path)
    plain = PG.chernila(p, SHEET_PX)                                                                     # обычная маска: тёмное поле убирает сама vetka_fit.ink_mask (T-20261201-ink-kraj)
    akk = PG.chernila(p, SHEET_PX, akkuratno=True)
    assert plain is not None and plain[0][0] > 100 and abs(plain[0][2] - (150 + 9 * 100 * S_TRUE)) < 20   # рамка — сам чертёж
    assert akk is not None and akk[0][0] > 100 and abs(akk[0][2] - (150 + 9 * 100 * S_TRUE)) < 20       # рамка — сам чертёж
    monkeypatch.setattr(PG._vf(), 'INK_KRAJ', {})                                                       # −контроль: шаг поля выключен — чернила = полоса у края (дефект виден)
    old = PG.chernila(p, SHEET_PX)
    assert old is not None and old[0][2] < 100


def test_vyrozhdennaya_na_temnom_liste_ispravlyaetsya_po_akkuratnoj_maske(tmp_path):
    f = fit_of(s=0.03, shift=[10.0, 10.0], inl=1.0)
    out = PG.proverit(f, plan(), sheet_dark_png(tmp_path), tab())
    b = out['vyrozhd']
    assert b['itog'] == 'ispravlena' and abs(out['scale_px_per_unit_cm'] - S_TRUE) / S_TRUE < 0.1
    ok = PG.proverit(fit_of(), plan(), sheet_dark_png(tmp_path), tab())                                  # −контроль: настоящая подгонка на том же листе — тот же объект
    assert 'vyrozhd' not in ok


def test_pomoshchniki_akkuratnoj_maski(tmp_path):
    cv2 = pytest.importorskip('cv2')
    np = pytest.importorskip('numpy')
    g = np.full((200, 300), 200, np.uint8)
    g[:, :40] = 20                                                                                       # тёмная полоса у края
    out = PG._bez_temnogo_kraya(g, V)
    assert int(out[:, :40].max()) == 200 and int(out[:, 60:].min()) == 200                              # полоса → бумага, остальное то же
    g2 = np.full((200, 300), 200, np.uint8)
    cv2.line(g2, (0, 100), (299, 100), 30, 1)                                                          # тонкая линия, касающаяся края, — не «край»
    assert (PG._bez_temnogo_kraya(g2, V) == g2).all()
    ink = np.zeros((200, 300), bool)
    ink[:, :30] = True                                                                                   # сплошное пятно у края — убрать
    ink[100:102, 100:250] = True                                                                         # тонкая линия — оставить
    ink[50, 40:300] = True                                                                               # тонкая линия, касающаяся правого края, — оставить
    r = PG._bez_pyaten_u_kraya(ink, V)
    assert not r[:, :30].any()
    assert r[100:102, 100:250].all() and r[50, 40:300].all()


# ── признак 3: «мало точек в 3 px» (T-20261201-podgonka-plosh; a1-015850 после ink-kraj) ─────────────────────────────────────────

ROW = [SHIFT[0], SHIFT[1] + 300 * S_TRUE]                # план целиком на ряд комнат ниже: рамка и масштаб в норме (не вырождена), стены мимо чернил


def test_malo_tochek_pravila_porog_odin_istochnik():
    assert 0 < V['malo_tochek_min_prirost'] < 0.5 and len(V['_why_malo_tochek_min_prirost']) > 60
    assert 'fit_min_doli_3px' not in V                                                                 # порог доли — только privyazka.fit_min_doli_3px, без копии в vyrozhd


def test_malo_tochek_legla_ne_tuda_ispravlyaetsya(tmp_path):
    f = fit_of(shift=ROW, inl=0.35)
    f0 = copy.deepcopy(f)
    sh = sheet_png(tmp_path)
    assert not PG.priznaki(f, PG._vf().segs_of(plan()), PG.chernila(sh, SHEET_PX)[0], 58.5, V)['vyrozhdena']     # признаки 1–2 молчат: ловит только признак 3
    out = PG.proverit(f, plan(), sh, tab())
    assert f == f0 and out is not f
    b = out['vyrozhd']
    assert b['itog'] == 'ispravlena' and b['popytka'] == 2 and b['bylo']['p3'] and not b['bylo']['p1'] and not b['bylo']['p2'] and 'мало точек' in b['prichina']
    assert abs(out['scale_px_per_unit_cm'] - S_TRUE) / S_TRUE < 0.05 and out['inliers_share_le_3px'] >= 0.8
    assert abs(out['shift_px'][0] - SHIFT[0]) < 15 and abs(out['shift_px'][1] - SHIFT[1]) < 15
    assert out['inliers_share_le_3px'] >= b['bylo']['inliers_ta_zhe_maska'] + V['malo_tochek_min_prirost']
    assert TS.vyrozhdena(out) is None and TS.fit_T(out, TS.rules()['privyazka']) is not None
    assert TS.fit_T(f, TS.rules()['privyazka']) is None                                                # было: доля ниже порога — /try привязки не давал


def test_malo_tochek_minus_kontrol_bez_priznaka_3(tmp_path, monkeypatch):
    f = fit_of(shift=ROW, inl=0.35)
    monkeypatch.setattr(PG, '_malo_tochek', lambda fit, *a, **k: fit)                                  # прежнее поведение: здоровая по рамке — та же, «легла не туда» остаётся
    assert PG.proverit(f, plan(), sheet_png(tmp_path), tab()) is f


def test_malo_tochek_porog_iz_privyazki(tmp_path):
    p3 = TS.rules()['privyazka']['fit_min_doli_3px']
    sh = sheet_png(tmp_path)
    assert PG.proverit(fit_of(shift=ROW, inl=p3), plan(), sh, tab()) == fit_of(shift=ROW, inl=p3)    # ровно на пороге — не «мало» (сравнение «меньше»)
    assert PG.proverit(fit_of(shift=ROW, inl=p3 - 0.01), plan(), sh, tab())['vyrozhd']['bylo']['p3']


@pytest.mark.parametrize('kak', ['chuzhoj-risunok', 'prirost-mal', 'net-doli', 'net-lista'])
def test_malo_tochek_horoshij_molchit(tmp_path, kak):
    f = fit_of(shift=ROW, inl=0.35)
    if kak == 'chuzhoj-risunok':                                                                       # вторая попытка не легла выше порога — подгонка как была, без блока
        out = PG.proverit(f, plan(), sheet_png(tmp_path, diagonal=True), tab())
    elif kak == 'prirost-mal':                                                                         # прирост меньше порога из правил — как была
        out = PG.proverit(f, plan(), sheet_png(tmp_path), tab(), R={**V, 'malo_tochek_min_prirost': 1.0})
    elif kak == 'net-doli':                                                                            # доли в fit нет — признак не определён
        f = fit_of(shift=ROW, inl=None)
        out = PG.proverit(f, plan(), sheet_png(tmp_path), tab())
    else:                                                                                              # картинки нет — второй попытки нет
        out = PG.proverit(f, plan(), None, tab())
    assert out is f and 'vyrozhd' not in out


DEV_015850 = Path('/home/pakar/remlab-logs/rab-podtyazhka/b-povtor/jobs/a1-015850')


@pytest.mark.skipif(not (DEV_015850 / 'sheet.jpg').exists(), reason='копия листа /try a1-015850 есть только на DEV')
def test_malo_tochek_015850_posle_ink_kraj():
    """a1-015850: vetka_fit после ink-kraj кладёт план на ряд комнат ниже (0,345); признак 3 → вторая попытка = сегодняшнее спасение (0,625, масштаб 0,431)."""
    pytest.importorskip('cv2')
    pytest.importorskip('scipy')
    f = {'found': 'fit', 'scale_px_per_unit_cm': 0.44084, 'shift_px': [91.8, 540.9], 'residual_mean_px_capped': 11.34, 'residual_median_px': 16.13,
         'inliers_share_le_3px': 0.345, 'flipy': False, 'sheet_px': [562, 1000], 'start': {'s0': 0.6141}, 'rot_deg': 0.0, 'rot_center_cm': None}
    out = PG.proverit(f, json.loads((DEV_015850 / 'opus' / 'plan.json').read_text(encoding='utf-8')), DEV_015850 / 'sheet.jpg')
    assert out['vyrozhd']['itog'] == 'ispravlena' and out['vyrozhd']['bylo']['p3']
    assert out['inliers_share_le_3px'] >= 0.6 and abs(out['scale_px_per_unit_cm'] - 0.431) < 0.01


def test_malo_tochek_otryv_chertezh_protiv_faktury():
    """Отрыв (контроль фактуры): на чертеже сдвиг копии роняет долю, на частой сетке (окна дома на фото) — нет."""
    cv2 = pytest.importorskip('cv2')
    np = pytest.importorskip('numpy')
    vf = PG._vf()
    P, _o = vf.sample(PG._vf().segs_of(plan()), 5.0)
    v = {'s': S_TRUE, 'tx': SHIFT[0], 'ty': SHIFT[1]}

    def dt_of(img):
        return cv2.distanceTransform((img != 0).astype(np.uint8), cv2.DIST_L2, 3)      # расстояние до чернил (0 — чернила), как в _vtoraya
    ch = np.full((SHEET_PX[1], SHEET_PX[0]), 255, np.uint8)                                        # чертёж: только стены плана
    for (x0, y0, x1, y1) in GRID:
        cv2.rectangle(ch, (int(round(150 + x0 * 90)), int(round(100 + y0 * 90))), (int(round(150 + x1 * 90)), int(round(100 + y1 * 90))), 0, 3)
    fk = np.full((SHEET_PX[1], SHEET_PX[0]), 255, np.uint8)                                        # фактура: сетка окон с шагом 6 px
    fk[:, ::6] = 0
    fk[::6, :] = 0
    for img, ok in ((ch, True), (fk, False)):
        dt = dt_of(img)
        vv = dict(v, **PG._ocenka(vf, P, dt, S_TRUE, SHIFT[0], SHIFT[1]))
        assert vv['inliers'] >= 0.9
        assert (PG._otryv(vf, P, dt, vv, V) >= V['malo_tochek_min_otryv']) is ok


def test_malo_tochek_otryv_porog_iz_pravil(tmp_path):
    f = fit_of(shift=ROW, inl=0.35)
    assert PG.proverit(f, plan(), sheet_png(tmp_path), tab(), R={**V, 'malo_tochek_min_otryv': 1.0}) is f      # отрыв не набран — как была
    s2 = sheet_png(tmp_path, name='s2.png')
    assert PG.chernila(s2, SHEET_PX) and PG.chernila(s2, SHEET_PX, akkuratno=True), 'чернила листа не нашлись: проверка вернёт fit без блока'
    out = PG.proverit(f, plan(), s2, tab())
    assert 'vyrozhd' in out, 'вторая попытка не дала блока: fit вернулся как был (причину смотри в Captured log)'
    assert out['vyrozhd']['stalo']['otryv'] >= V['malo_tochek_min_otryv'] and len(V['_why_malo_tochek_otryv']) > 60


DEV_KAZAN = Path('/home/pakar/remlab-logs/etazhi-walls/sb100/ekz-20261128/kazan-9827157')


@pytest.mark.skipif(not (DEV_KAZAN / 'opus' / 'overlay' / 'fit.json').exists(), reason='лист экзамена kazan-9827157 есть только на DEV')
def test_malo_tochek_kazan_9827157_okna_doma_ne_berem():
    """Рекламный лист с фото дома: вторая попытка ложится на окна (0,767), отрыв 0,08 — подгонка остаётся как была (честное «не легла» на /try)."""
    pytest.importorskip('cv2')
    pytest.importorskip('scipy')
    H = Path('/home/pakar/remlab-logs/etazhi-walls')
    sheet = next((H / b / 'kazan-9827157' / n for b in ('ru-plans-svezhie', 'ru-plans', 'sb100/ekz-20261128') for n in ('plan.png', 'plan.jpg', 'plan.jpeg', 'plan.webp')
                  if (H / b / 'kazan-9827157' / n).exists()), None)
    if sheet is None:
        pytest.skip('картинки листа нет')
    f = json.loads((DEV_KAZAN / 'opus' / 'overlay' / 'fit.json').read_text(encoding='utf-8'))
    assert PG.proverit(f, json.loads((DEV_KAZAN / 'opus' / 'plan.json').read_text(encoding='utf-8')), sheet) is f
