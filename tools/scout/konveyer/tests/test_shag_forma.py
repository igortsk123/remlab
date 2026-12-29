"""Шаг «форма» (P0-5; р.6): ровно → размер → проверки как ворота; опоры касаются пола; габариты до растяжки в числах; растяжка > 20 % — переделка;
ne_provereno не «прошла»; glb_forma пишется только при proshla; карточка из паспорта доходит до forma_check; стадии (stadii.py). Без сети, без Salad, 0 долл.
`forma_check.check` (нужны cv2 и фото) подменяется заглушкой — настоящая сверка с глазом директора идёт на реальных GLB (отчёт в hod.txt), не здесь.
    python3 tools/scout/konveyer/tests/test_shag_forma.py          (или pytest tools/scout/konveyer/tests/test_shag_forma.py)"""
import json
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
sys.path.append(os.path.join(ROOT, 'tools', 'scout', 'salad', 'trellis'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_shag_forma')

import mesh_c_pose as MP  # noqa: E402
import mesh_c_dims as MD  # noqa: E402
import mesh_rovno_razmer as RR  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_forma as SF  # noqa: E402
from tools.scout.konveyer import stadii as SD  # noqa: E402

NOMER = '112923:10588882839817258224'
CARD = [140.0, 74.0, 60.0]                                    # Ш × В × Г, см
OK = {'итог': 'ok', 'причины': [], 'не_проверено': [], 'версия': 'stub', 'силуэт': {'iou': 0.9}}


def papka():
    import tempfile
    return tempfile.mkdtemp(prefix='shag-forma-')


def stol(poluchit_nogi=True, ne_dostayot_mm=0.0, srednyaya_mm=None):
    """Столешница + 4 ножки (вершины, метры, y вверх): ножка №0 может не доставать до пола на ne_dostayot_mm.
    srednyaya_mm — ещё пятая ножка посередине, короче на столько: стол стоит на четырёх, выравнивание её зазор не меняет."""
    parts = []
    top_v, top_f = MP._box([1.4, 0.04, 0.6])
    parts.append((top_v + [0, 0.72, 0], top_f))
    if poluchit_nogi:
        nogi = [(-0.62, -0.25), (0.62, -0.25), (-0.62, 0.25), (0.62, 0.25)] + ([] if srednyaya_mm is None else [(0.0, 0.0)])
        for i, (x, z) in enumerate(nogi):
            h = 0.70 - (ne_dostayot_mm / 1000 if i == 0 else 0.0) - (srednyaya_mm / 1000 if i == 4 else 0.0)
            lv, lf = MP._box([0.05, h, 0.05])
            parts.append((lv + [x, 0.70 - h / 2, z], lf))                  # верх ножки у столешницы (y = 0,70), низ — на h ниже
    v = np.concatenate([p[0] for p in parts])
    base, fs = 0, []
    for pv, pf in parts:
        fs.append(pf + base)
        base += len(pv)
    return v, np.concatenate(fs)


def fake_forma_check(itog='ok', **kw):
    mod = types.ModuleType('forma_check')
    mod.vyzovy = []

    def check(glb, photo, role=None, R=None, name=None, dims_h_cm=None, card_params=None):
        mod.vyzovy.append({'glb': glb, 'role': role, 'dims_h_cm': dims_h_cm, 'card_params': card_params})
        return dict(OK, итог=itog, **kw)
    mod.check = check
    mod.rules = lambda: json.load(open(os.path.join(ROOT, 'tools', 'scout', 'rules', 'forma-check.json'), encoding='utf-8'))      # шаг берёт правила и подставляет полосы клина
    return mod


def zapisat_glb(put, v, f):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    MP._glb(put, v, f)


def mk_tovar(v, f, role='стол', card=CARD, bez_rgba=False, bez_glb=False, passport=None):
    p = papka()
    t = K.Tovar(NOMER, os.path.join(p, '112923_10588882839817258224'))
    os.makedirs(t.papka, exist_ok=True)
    if not bez_glb:
        zapisat_glb(os.path.join(t.papka, 'src.glb'), v, f)
        t.fayly['glb_syroy'] = os.path.join(t.papka, 'src.glb')
    if not bez_rgba:
        rg = os.path.join(t.papka, 'rgba.png')
        open(rg, 'wb').write(b'x')                                   # заглушка: forma_check подменён
        t.fayly['rgba'] = rg
    if passport:
        json.dump(passport, open(os.path.join(t.papka, 'pasport.json'), 'w', encoding='utf-8'))
    dop = {"kartochki": {NOMER: {"role": role, "name": "Стол", "razmery_sm": card}}} if card else {}
    dop["forma"] = {"postanovka_obshchaya": False}                      # эти тесты — про прежний путь (rgba-заглушка); общая постановка — test_postanovka_shag.py
    return t, K.Kontekst(papka_progona=p, suho=True, dop=dop)


def s_zaglushkoj(fc, fn):
    old = sys.modules.get('forma_check')
    sys.modules['forma_check'] = fc
    try:
        return fn()
    finally:
        if old is None:
            sys.modules.pop('forma_check', None)
        else:
            sys.modules['forma_check'] = old


# ---------- опоры ----------

def test_nozhki_kasayutsya():
    v, f = stol()
    r = SF.nozhki_kasayutsya(v, f)
    assert r['primenimo'] and r['nozhek'] == 4 and r['ok'] and r['visyat'] == 0, r


def test_nozhka_ne_dostayot_do_pola():
    v, f = stol(ne_dostayot_mm=9.0)                               # одна ножка короче на 9 мм при высоте 74 см: допуск 7,4 мм
    r = SF.nozhki_kasayutsya(v, f)
    assert r['primenimo'] and not r['ok'] and r['visyat'] == 1 and 7.4 < max(z for z in r['zazory_mm'] if z) <= 11, r
    assert 'не касаются пола' in r['prichina']
    v, f = stol(ne_dostayot_mm=2.0)                               # 2 мм — в допуске
    assert SF.nozhki_kasayutsya(v, f)['ok']


def test_bez_nozhek_ne_primenimo():
    v, f = MP._box([1.4, 0.74, 0.6])                              # сплошной короб: цоколь, ножек нет
    r = SF.nozhki_kasayutsya(v, f)
    assert not r['primenimo'] and r['ok'], r


# ---------- карточка из паспорта ----------

def test_kartochka_iz_pasporta():
    v, f = stol()
    t, k = mk_tovar(v, f, card=None, passport={'vhod': {'razmery': {'sh': 140, 'g': 60, 'v': 74, 'istochnik': 'карточка'}}})
    kar = SF.kartochka(t, k)
    assert kar['card_cm'] == [140.0, 74.0, 60.0] and kar['istochnik'] == 'pasport.vhod.razmery', kar
    cm, why = MD.card_dims_flat(SF._fake_params(kar['card_cm']))       # то, что читает forma_prop: ни одна проверка не «не проверено» из-за пустой карточки
    assert cm == (140.0, 60.0, 74.0), (cm, why)


def _kartochka_iz_params(params, passport):
    v, f = stol()
    t, k = mk_tovar(v, f, card=None, passport={'vhod': {'razmery': passport}})
    k.dop = {"kartochki": {NOMER: {"role": "пуф", "name": "Банкетка", "params": params}}, "forma": {"postanovka_obshchaya": False}}
    return SF.kartochka(t, k)


def test_kartochka_ploskie_polya_bolshaya_storona_shirina():
    """Плоские поля: Длина 46, Ширина 122, Высота 45 → Ш 122, Г 46, В 45 (большая горизонталь — ширина); паспорт с sh=46, g=122 не берётся."""
    kar = _kartochka_iz_params({'Длина': '46см', 'Ширина': '122см', 'Высота': '45см'}, {'sh': 46, 'g': 122, 'v': 45})
    assert kar['card_cm'] == [122.0, 45.0, 46.0] and kar['istochnik'] == 'kontekst.params', kar


def test_kartochka_ploskie_polya_s_glubinoj_i_naoborot():
    """Глубина в карточке есть — она и есть Г; Длина/Ширина в любом порядке дают тот же Ш (большая из горизонталей)."""
    a = _kartochka_iz_params({'Длина': '60см', 'Ширина': '177см', 'Высота': '220см'}, {'sh': 60, 'g': 177, 'v': 220})
    b = _kartochka_iz_params({'Длина': '177см', 'Ширина': '60см', 'Высота': '220см'}, {'sh': 177, 'g': 60, 'v': 220})
    assert a['card_cm'] == b['card_cm'] == [177.0, 220.0, 60.0], (a, b)
    c = _kartochka_iz_params({'Длина': '46см', 'Ширина': '122см', 'Глубина': '50см', 'Высота': '45см'}, {})
    assert c['card_cm'] == [122.0, 45.0, 50.0], c


def test_kartochka_gabaritnye_polya_ne_menyayutsya():
    """Есть «Размеры: …габаритная» — берутся они, как и раньше (плоские — только когда основного разбора нет)."""
    p = {'Размеры: Длина габаритная': '205см', 'Размеры: Ширина габаритная': '112см', 'Размеры: Высота габаритная': '92см', 'Длина': '46см', 'Ширина': '300см'}
    kar = _kartochka_iz_params(p, {})
    assert kar['card_cm'] == [205.0, 92.0, 112.0], kar


def test_karta_idyot_v_forma_check():
    v, f = stol()
    t, k = mk_tovar(v, f, card=None, passport={'vhod': {'razmery': {'sh': 140, 'g': 60, 'v': 74}}})
    fc = fake_forma_check()
    s_zaglushkoj(fc, lambda: SF.run(t, k))
    assert fc.vyzovy and fc.vyzovy[0]['dims_h_cm'] == 74.0
    assert MD.card_dims_flat(fc.vyzovy[0]['card_params'])[0] == (140.0, 60.0, 74.0)


# ---------- статусы ----------

def test_proshla_pishet_glb_forma():
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'proshla' and list(r.vyhod) == ['glb_forma'] and os.path.isfile(r.vyhod['glb_forma']), (r.status, r.prichina)
    assert r.chisla['syroj_sm'] and r.chisla['ravnyj_sm'] and r.chisla['karta_sm'] == CARD            # габариты до растяжки записаны
    assert r.chisla['opory']['ok'] and r.chisla['opory']['nozhek'] == 4
    after = RR.vertices(r.vyhod['glb_forma'], papka())
    size = (after.max(0) - after.min(0)) * 100
    assert np.allclose(size, CARD, rtol=0.01), size


def test_naklon_snyat():
    v, f = stol()
    tilt = v @ MP.rx(8).T
    t, k = mk_tovar(tilt, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k))
    assert r.status == 'proshla', (r.status, r.prichina)
    q = RR.vertices(r.vyhod['glb_forma'], papka())
    _, deg, _ = RR.bottom(q)
    assert deg < 1.0, deg


def test_rastyazhka_bolshe_75_pct_peredelka():
    v, f = stol()
    t, k = mk_tovar(v, f, card=[140.0, 300.0, 60.0])               # высота карточки вчетверо больше формы: размер маскировал бы кривую форму
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and 'растяжка' in r.prichina and r.chisla['polosa'] == 'glazom' and r.chisla['myagkij_brak'] and not r.vyhod, (r.status, r.prichina)   # совет 312 В: сомнение, не брак
    assert not os.path.exists(t.novyj_put('glb_forma')), 'glb_forma не должен писаться без proshla'
    assert r.chisla['rastyazhka_max_pct'] > 75 and r.chisla['syroj_sm'] and r.chisla['ravnyj_sm']          # числа до растяжки — есть и при отказе


def test_rastyazhka_20_75_pct_glazom():
    v, f = stol()
    t, k = mk_tovar(v, f, card=[140.0, 74.0, 90.0])
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and r.chisla['polosa'] == 'glazom' and r.chisla['prichiny_kody'] == ['proporcii'] and list(r.vyhod) == ['glb_postavlen'], (r.status, r.prichina)
    assert 20 < r.chisla['rastyazhka_max_pct'] <= 75 and 'gruppa_peredelki' not in r.chisla and not os.path.exists(t.novyj_put('glb_forma'))
    assert os.path.basename(r.chisla['glb_na_glaz']) == 'glb_forma_glazom.glb' and os.path.getsize(r.chisla['glb_na_glaz']) > 0
    otkazy = ['лишние куски: 1', 'в модели лишнее вне силуэта фото: кусок 0.04 площади']
    t, k = mk_tovar(v, f, card=[140.0, 74.0, 90.0])                               # у растянутой эти отказы — глазу, с кодами
    r = s_zaglushkoj(fake_forma_check('огрех', причины=otkazy), lambda: SF.run(t, k))
    assert r.status == 'ne_provereno' and r.chisla['prichiny_kody'] == ['lishnij_kusok', 'proporcii'] and 'gruppa_peredelki' not in r.chisla, (r.status, r.prichina)
    t, k = mk_tovar(v, f)                                                         # без растяжки лишние куски — брак, как было
    r = s_zaglushkoj(fake_forma_check('огрех', причины=otkazy), lambda: SF.run(t, k))
    assert r.status == 'ne_proshla' and r.chisla['prichina_kod'] == 'lishnij_kusok', (r.status, r.prichina)
    t, k = mk_tovar(v, f, card=[140.0, 74.0, 90.0])                               # дыру растяжка не объясняет — брак и у растянутой
    r = s_zaglushkoj(fake_forma_check('огрех', причины=['дыры в оболочке: 1']), lambda: SF.run(t, k))
    assert r.status == 'ne_proshla' and r.chisla['prichina_kod'] == 'dyra', (r.status, r.prichina)
    v, f = stol(srednyaya_mm=30.0)
    t, k = mk_tovar(v, f, card=[140.0, 74.0, 90.0])                               # висящая нога растяжкой не объясняется — брак и у растянутой
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k))
    assert r.status == 'ne_proshla' and r.chisla['prichina_kod'] == 'visyashchaya_nozhka', (r.status, r.prichina)


def test_rastyanutuyu_s_chuzhim_otkazom_vyravnivaniya_brakuem(monkeypatch):
    import mesh_rovno_razmer as RR
    predely = []

    def apply(src, dst, card, role='', force_level=False, pack=True, stretch_limit=None):
        predely.append(stretch_limit)
        return {'готово': False, 'статус': 'отказ', 'причина': 'стойки наклонены вбок на 25.0° (> 5°): форма переделывается',
                'наклон_стоек_град': [25.0, 0.0], 'растяжка_макс_%': 30.0}

    monkeypatch.setattr(RR, 'apply', apply)
    t, k = mk_tovar(*stol())
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k))
    assert r.status == 'ne_proshla' and r.chisla['prichina_kod'] == 'naklon', (r.status, r.prichina)
    assert predely == [SF.DEFAULTS['rastyazhka_peredelka']], 'apply получает предел растяжки из DEFAULTS шага'


def test_otkazy_vyravnivaniya_brak_ili_glazom():
    brak = lambda why, rep=None: SF._otkaz_brak(why, rep or {}, SF.DEFAULTS)
    assert not brak('стойки наклонены вбок на 13.5° (> 5°): форма переделывается', {'наклон_стоек_град': [13.5, 1.0]})
    assert not brak('стойки наклонены вбок на 15.6° (> 5°): форма переделывается', {'наклон_стоек_град': [15.6, 1.0]})
    assert brak('стойки наклонены вбок на 21.0° (> 5°): форма переделывается', {'наклон_стоек_град': [-21.0, 1.0]})
    assert not brak('зад уже переда на 9 % (> 5 %) у прямоугольного предмета: форма переделывается', {'зад_уже_переда_%': 9.0})
    assert brak('зад уже переда на 30 % (> 5 %) у прямоугольного предмета: форма переделывается', {'зад_уже_переда_%': 30.0})
    assert not brak('оси карточки переставлены? сходится только в порядке Г-В-Ш') and not brak('сторож углов: перед_верх 89.9° → 87.6°: хуже исходного')
    assert not brak('сторож: повёрнут в плане на 9° (допуск 2°)')
    assert brak('незнакомый отказ')


def test_siluet_i_malyj_perekos_glazom():
    v, f = stol()
    ugly = lambda g: {'перед_бок': g, 'перед_верх': 90.0, 'бок_верх': 90.0}
    kosye = ['углы формы косые: перед–бок 87.45° (нужно 90 ± 2) (forma_pryamo.py)']
    for prichiny, gr, status, kod in ((['в модели лишнее вне силуэта фото: кусок 0.06 площади'], 90.0, 'ne_provereno', 'lishnij_kusok'),
                                      (['силуэт не совпадает с фото: IoU с допуском 0.7 < 0.85'], 90.0, 'ne_provereno', 'proporcii'),
                                      (kosye, 87.45, 'ne_provereno', 'perekos'), (kosye, 84.0, 'ne_provereno', 'perekos'),
                                      (['дыра в задней стенке: сквозное окно 0.02 силуэта'], 90.0, 'ne_proshla', 'dyra')):
        t, k = mk_tovar(v, f)
        r = s_zaglushkoj(fake_forma_check('огрех', причины=prichiny, углы=ugly(gr)), lambda: SF.run(t, k))
        assert r.status == status and r.chisla['prichina_kod'] == kod, (prichiny, gr, r.status, r.prichina)


def test_klin_glazom_ne_teryaetsya_iz_za_ryabi():
    v, f = stol()
    t, k = mk_tovar(v, f)
    klin = 'углы: глазом: противоположные грани не параллельны на 9.6° (от 8° до отказа 12°) — слабый клин, решает глаз'
    fc = fake_forma_check('огрех', причины=['рябь на плоской грани «перед»'], не_проверено=[klin])
    r = s_zaglushkoj(fc, lambda: SF.run(t, k))
    assert r.status == 'ne_provereno' and r.chisla['prichiny_kody'] == ['perekos'], (r.status, r.prichina)


def test_kraj_polosy_nozhek_ne_nozhka():
    v, f = stol(srednyaya_mm=80.0)                                # «пятая ножка» на 80 мм выше пола при полосе ~89 мм — это перекладина, не ножка
    r = SF.nozhki_kasayutsya(v, f)
    assert r['ok'] and r['nozhek'] == 4, r


def test_etalony_vladelca_ne_v_brak():
    """TG 5174: «дыры не вижу» (шкаф Моррис, «провал» 0,0359 — на деле полоски по краям силуэта) и «отличный стол» (Трикси: ножки выше пола до 6,1 мм при высоте 76 см)."""
    t, k = mk_tovar(*stol())
    fc = fake_forma_check('огрех', причины=['в модели провал там, где в фото предмет: кусок 0.0359 площади'])
    r = s_zaglushkoj(fc, lambda: SF.run(t, k))
    assert r.status == 'ne_provereno' and r.chisla['polosa'] == 'glazom' and 'gruppa_peredelki' not in r.chisla, (r.status, r.prichina)
    t, k = mk_tovar(*stol(srednyaya_mm=6.1))
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k))
    assert r.status == 'proshla' and r.chisla['opory']['polosa'] == 'godna', (r.status, r.prichina)


def test_perestavlennye_osi_kartochki_glazom():
    v, f = stol()
    t, k = mk_tovar(v, f, card=[60.0, 74.0, 140.0])
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and r.chisla['polosa'] == 'glazom' and 'оси карточки переставлены' in r.prichina, (r.status, r.prichina)


def test_ogrekh_formy_ne_proshla():
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check('огрех', причины=['подложка снизу']), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and 'подложка' in r.prichina and not os.path.exists(t.novyj_put('glb_forma'))


def test_ne_provereno_forma_check_ne_proshla():
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check('не проверено', не_проверено=['силуэт не измерен']), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and list(r.vyhod) == ['glb_postavlen'] and not os.path.exists(t.novyj_put('glb_forma'))


def test_nozhka_v_vozduhe_ne_proshla():
    v, f = stol(srednyaya_mm=30.0)
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and 'опоры' in r.prichina and list(r.vyhod) == ['glb_postavlen'], (r.status, r.prichina)


def test_podvesnoe_nozhek_ne_zhdyom(monkeypatch):
    # тест про опоры: геометрия — стол под ролью тумбы, сверку формы с размерами каталога (forma_razmery, своя проверка — test_forma_razmery) здесь не судим
    from tools.scout.konveyer import forma_razmery as FRZ
    monkeypatch.setattr(FRZ, 'proverit_glb', lambda *a, **k: {'primenimo': False, 'ok': True, 'prichina': '', 'chisla': {}})
    v, f = stol(srednyaya_mm=30.0)
    t, k = mk_tovar(v, f, role='подвесная тумба')
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k))
    assert r.status == 'proshla' and r.chisla['opory']['primenimo'] is False, (r.status, r.prichina)


def test_net_karty_i_net_fayla():
    v, f = stol()
    t, k = mk_tovar(v, f, card=None)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and 'размеров' in r.prichina
    t, k = mk_tovar(v, f, bez_rgba=True)
    try:
        SF.run(t, k)
        assert False, 'ждали NetFayla'
    except K.NetFayla:
        pass
    t, k = mk_tovar(v, f, bez_glb=True)
    try:
        SF.run(t, k)
        assert False, 'ждали NetFayla'
    except K.NetFayla:
        pass


def test_kovyor_ne_primenyaetsya():
    v, f = stol()
    t, k = mk_tovar(v, f, role='ковёр')
    r = SF.run(t, k).proverit()
    assert r.status == 'ne_primenyaetsya' and not r.vyhod


def test_nizkij_net_pustogo_proshla_bez_providok():
    """Контроль минус: ни один статус, кроме proshla, не отдаёт файл (договор), а proshla без forma_check не бывает."""
    v, f = stol()
    t, k = mk_tovar(v, f)
    fc = fake_forma_check()
    r = s_zaglushkoj(fc, lambda: SF.run(t, k))
    assert r.status == 'proshla' and len(fc.vyzovy) == 1


def test_vneshnij_vhod_menyaetsya():
    v, f = stol()
    t1, k1 = mk_tovar(v, f)
    t2, k2 = mk_tovar(v, f, card=[140.0, 74.0, 61.0])
    assert K.sha_dannyh(SF.vneshnij_vhod(t1, k1)) != K.sha_dannyh(SF.vneshnij_vhod(t2, k2))
    assert K.sha_dannyh(SF.vneshnij_vhod(t1, k1)) == K.sha_dannyh(SF.vneshnij_vhod(t1, k1))


# ---------- стадии ----------

def test_stadii_chetyre():
    v, f = stol()
    tilt = v @ MP.rx(8).T
    p = papka()
    glb = os.path.join(p, 'x.glb')
    MP._glb(glb, tilt, f)
    st = SD.stadii(glb, CARD, 'стол')
    assert [s['stadiya'] for s in st] == list(SD.STADII), st
    assert all('zamer' in s for s in st), st
    assert st[0]['zamer']['naklon_niza_grad'] > 5 and st[1]['zamer']['naklon_niza_grad'] < 1 and st[2]['zamer']['naklon_niza_grad'] < 1.5     # перекос в сыром, снят на «ровно»
    assert np.allclose(st[2]['zamer']['gabarit_sm'], CARD, rtol=0.02), st[2]['zamer']
    md = SD.tablica({'тест': st})
    assert md.count('\n') == 6 and 'upakovano' in md


def test_ryab_myagkaya_ne_vorota():
    v, f = stol()
    t, k = mk_tovar(v, f)
    ryab = 'рябь на плоской грани «перед»: нормали гуляют на 2.55° (медиана; порог 1.5°)'
    r = s_zaglushkoj(fake_forma_check('огрех', причины=[ryab]), lambda: SF.run(t, k)).proverit()
    assert r.status == 'proshla' and r.chisla['forma_myagkie'] == [ryab], (r.status, r.prichina)
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check('огрех', причины=[ryab, 'дыры в оболочке: 1']), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and 'дыры' in r.prichina and 'рябь' not in r.prichina and r.chisla['prichina_kod'] == 'dyra', r.prichina


def test_niz_neyasen_povtor_s_glavnoj_gran():
    sv, sf = MP._sphere()
    t, k = mk_tovar(sv, sf, role='пуф', card=[50.0, 50.0, 50.0])
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert 'nizy_neyasen' in r.chisla and 'низ неясен' in r.chisla['nizy_neyasen'], r.chisla      # без повтора это был бы ne_provereno «низ неясен» на любом круглом
    t, k = mk_tovar(sv, sf, role='пуф', card=[50.0, 50.0, 50.0])
    k.dop["forma"] = {"nizy_neyasen_povtor": False, "postanovka_obshchaya": False}
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and 'низ неясен' in r.prichina and not r.vyhod


# ---------- код причины для povtor.py (совет 91, § 6) ----------

def test_kod_prichiny_po_paragrafu_6():
    est = {
        'дыры в оболочке: 2 контура': 'dyra', 'нет полки: ниши': 'net_polki', 'пропорции не сходятся с карточкой: глубина': 'proporcii',
        'зад уже переда на 30 %': 'trapeciya', 'опоры: ножки не касаются пола': 'visyashchaya_nozhka',
        'лишние куски: 2': 'lishnij_kusok', 'подложка снизу: плита': 'lishnij_kusok', 'низ наклонён на 3°': 'naklon', 'сторож углов: перед_верх хуже': 'perekos',
        'повёрнут в плане на 90°': 'povorot_v_plane', 'что-то новое': 'forma_drugoe',
    }
    for tekst, kod in est.items():
        assert SF.kod_prichiny(tekst) == kod, (tekst, SF.kod_prichiny(tekst))
    assert {SF.GRUPPA[k] for k in ('dyra', 'proporcii', 'trapeciya', 'visyashchaya_nozhka')} == {'A'}
    assert {SF.GRUPPA[k] for k in ('lishnij_kusok', 'naklon', 'perekos')} == {'B'} and SF.GRUPPA['povorot_v_plane'] == 'V'


def test_kod_prichiny_v_rezultate():
    v, f = stol()
    t, k = mk_tovar(v, f, card=[140.0, 300.0, 60.0])                              # растяжка > 75 %
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and r.prichina.startswith('решает глаз (proporcii): ') and r.chisla['prichina_kod'] == 'proporcii' and 'gruppa_peredelki' not in r.chisla, r.prichina
    v, f = stol(srednyaya_mm=30.0)
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k))
    assert r.chisla['prichina_kod'] == 'visyashchaya_nozhka' and r.prichina.startswith('visyashchaya_nozhka: ')
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check('огрех', причины=['лишние куски: 1 (самый крупный 90 граней)', 'дыры в оболочке: 1']), lambda: SF.run(t, k))
    assert r.chisla['prichina_kod'] == 'lishnij_kusok' and r.chisla['prichiny_kody'] == ['dyra', 'lishnij_kusok'] and r.chisla['gruppa_peredelki'] == 'B'
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k))
    assert r.status == 'proshla' and 'prichina_kod' not in r.chisla                # у прошедшей кода отказа нет


# ---------- три полосы и коды (план доработки конвейера § 4.1, § 6) ----------

def test_polosy_nozhek():
    """Высота 74 см: годна до 7,4 мм, глазом до 14,8 мм, дальше брак (5032: 4–6 мм — не брак; висит 2 см — брак)."""
    for mm, polosa in ((0.0, 'godna'), (4.0, 'godna'), (6.0, 'godna'), (10.0, 'glazom'), (13.0, 'glazom'), (20.0, 'brak')):
        v, f = stol(ne_dostayot_mm=mm)
        r = SF.nozhki_kasayutsya(v, f)
        assert r['polosa'] == polosa and r['ok'] == (polosa == 'godna'), (mm, r)


def test_nozhka_glazom_bez_platnoj_peredelki():
    v, f = stol(srednyaya_mm=10.0)
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and r.prichina.startswith('глазом: опоры:') and list(r.vyhod) == ['glb_postavlen'], (r.status, r.prichina)
    assert r.chisla['polosa'] == 'glazom' and r.chisla['prichina_kod'] == 'visyashchaya_nozhka' and 'gruppa_peredelki' not in r.chisla
    assert not os.path.exists(t.novyj_put('glb_forma'))


def test_somnenie_po_forme_ne_pryachet_visyashchuyu_nogu():
    klin = 'углы: глазом: противоположные грани не параллельны на 10.42° (от 8° до отказа 12°) — слабый клин, решает глаз'
    fc = fake_forma_check('не проверено', не_проверено=[klin])
    v, f = stol(srednyaya_mm=30.0)
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fc, lambda: SF.run(t, k))
    assert r.status == 'ne_proshla' and r.chisla['polosa'] == 'brak' and r.chisla['prichina_kod'] == 'visyashchaya_nozhka', (r.status, r.prichina)
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fc, lambda: SF.run(t, k))
    assert r.status == 'ne_provereno' and r.chisla['polosa'] == 'glazom' and r.chisla['prichiny_kody'] == ['perekos'] and 'gruppa_peredelki' not in r.chisla, r.chisla


def test_ne_izmereno_bez_koda_defekta():
    """«Не проверить» — нехватка замера: кода дефекта нет, хотя в тексте есть «спинка»."""
    v, f = stol()
    t, k = mk_tovar(v, f)
    fc = fake_forma_check('не проверено', не_проверено=['мягкая мебель: камера подогнана на 60° — спинку и пустоту внутри не проверить'])
    r = s_zaglushkoj(fc, lambda: SF.run(t, k))
    assert r.status == 'ne_provereno' and r.chisla['polosa'] == 'glazom' and 'prichina_kod' not in r.chisla, r.chisla


def test_polosy_klina():
    """Полосы клина — из DEFAULTS шага: ≤ 8° годна, 8–12° глазом (Ивейн 10,42°, Дигарс 9,6°), > 12° брак; код — perekos."""
    import forma_pryamo as FPY
    Ry = SF._pravila_formy(fake_forma_check(), SF.DEFAULTS)['pryamo']
    assert (Ry['parallel_eye'], Ry['parallel_tol']) == (SF.DEFAULTS['klin_glazom_grad'], SF.DEFAULTS['klin_brak_grad']) == (8.0, 12.0)
    for klin, polosa in ((5.0, 'godna'), (7.9, 'godna'), (9.6, 'glazom'), (10.42, 'glazom'), (12.5, 'brak')):
        ang = {'круглое': False, 'перед_бок': 90.0, 'перед_верх': 90.0, 'бок_верх': 90.0, 'доля_верха': 0.3, 'заполнение_плана': 1.0, 'поворот_плана': 0.0,
               'верх_от_горизонта': 0.0, 'непараллельно_перед': klin, 'непараллельно_бок': 0.0}
        why, unm = FPY.guard(ang, Ry, straightened=True)
        assert ('brak' if why else 'glazom' if unm else 'godna') == polosa, (klin, why, unm)
        for tekst in why + unm:
            assert SF.kod_prichiny(tekst) == 'perekos', tekst


SHABLONY = {                                   # начало каждого шаблона отказа/замечания forma_check, mesh_rovno_razmer, shag_forma, splyushch → код
    'подложка снизу: плита 2× площади тела': 'lishnij_kusok',
    'лишние куски: 2 (самый крупный 90 граней, 0.2 габарита)': 'lishnij_kusok',
    'дыры в оболочке: 1 контуров ≥ 0.06 габарита': 'dyra',
    'углы формы косые: перед–бок 84° (нужно 90 ± 2) (forma_pryamo.py)': 'perekos',
    'углы формы косые: перед–верх 84° (нужно 90 ± 2) (forma_pryamo.py)': 'perekos',
    'углы формы косые: бок–верх 84° (нужно 90 ± 2) (forma_pryamo.py)': 'perekos',
    'форма клином: противоположные грани не параллельны на 14° (допуск 12°) (forma_pryamo.py)': 'perekos',
    'форма наклонена: верх от горизонта 3° (не больше 1)': 'naklon',
    'углы: глазом: углы перед–верх 93° (нужно 90 ± 2) (forma_pryamo.py)': 'perekos',
    'углы: глазом: перед–верх 93° у круглой формы (больше 2°) — спинка и конус ножки у стула наклонены законно, решает глаз': 'perekos',
    'углы: глазом: план повёрнут на 4° относительно осей': 'povorot_v_plane',
    'углы: поворот 41° больше 40° — какая из четырёх граней «перёд», решает глаз': 'povorot_v_plane',
    'углы: глазом: верх от горизонта 2° (больше 1°, до отказа 3°) — сиденье, спинка/сиденье наклонены законно': 'naklon',
    'силуэт не совпадает с фото: IoU с допуском 0.8 < 0.85 (IoU 0.7)': 'proporcii',
    'в модели провал там, где в фото предмет: кусок 0.02 площади': 'dyra',
    'в модели лишнее вне силуэта фото: кусок 0.05 площади': 'lishnij_kusok',
    'нет задней стенки: 40% силуэта сзади лежит глубже четверти глубины корпуса — сзади видна изнанка дверей и боковин (forma_rear.py)': 'dyra',
    'пропорции не сходятся с карточкой: глубина/длина у модели 0.9, у карточки 0.4 (в 2.2 раза; порог 1.65) (forma_prop.py)': 'proporcii',
    'пустая коробка: ниши глубже 0.2 габарита занимают 0.01 силуэта': 'net_polki',
    'дыра в задней стенке: сквозное окно 0.02 силуэта': 'dyra',
    'вмятины/волна на плоской грани «верх»: нормали гуляют на 3°': 'perekos',
    'рябь на плоской грани «перед»: нормали гуляют на 2.55°': 'perekos',
    'нет сиденья: в середине модели нет поверхности — две плиты или пустая рама': 'dyra',
    'нет спинки: у задней кромки над сиденьем мало клеток': 'net_polki',
    'пустота внутри: между передом и задом верх ниже сиденья на 0.3 высоты': 'dyra',
    'стойки наклонены вбок на 7° (> 5°): форма переделывается': 'naklon',
    'зад уже переда на 12 % (> 5 %) у прямоугольного предмета: форма переделывается': 'trapeciya',
    'оси карточки переставлены? сходится только в порядке Г-В-Ш': 'proporcii',
    'растяжка по оси 60 % > 40 % от равного масштаба: форма «проверить»': 'proporcii',
    'растяжка по оси Ш 25 % > 20 % от равного масштаба': 'proporcii',
    'сторож: габарит расходится с карточкой на 5 % (допуск 3 %)': 'proporcii',
    'сторож: низ наклонён на 3° (допуск 1°)': 'naklon',
    'сторож: повёрнут в плане на 9° (допуск 2°)': 'povorot_v_plane',
    'сторож: прямые углы в плане стали 87° (допуск 90 ± 2°)': 'perekos',
    'сторож углов: перед_бок 90° → 87°: хуже исходного': 'perekos',
    'опоры: ножки не касаются пола: 1 из 4 выше пола на 20 мм': 'visyashchaya_nozhka',
    'ножки не как на фото: legs_match': 'visyashchaya_nozhka',
    'splyushchivanie: по оси В модель сплющена на 30 % > 20 % против карточки; форма переделывается, размер её не маскирует': 'proporcii',
}


def test_kazhdyj_shablon_so_svoim_kodom():
    plohie = {t: (SF.kod_prichiny(t), kod) for t, kod in SHABLONY.items() if SF.kod_prichiny(t) != kod}
    assert not plohie, plohie
    for t in SHABLONY:
        assert SF._prichiny_porozn(t) == [t] or ';' in t, t
    assert SF._prichiny_porozn('пропорции не сходятся (в 2 раза; порог 1.65); дыры') == ['пропорции не сходятся (в 2 раза; порог 1.65)', 'дыры']


# ---------- прорези: мерка в паспорте, не ворота (совет 297; TG 5030) ----------

CARD_KOMOD = [90.0, 80.0, 45.0]


def _forma_komod(v, f, role='комод'):
    t, k = mk_tovar(v, f, role=role, card=CARD_KOMOD)
    return s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()


def test_prorezi_komod_s_yashchikami_chisla_v_pasporte():
    from tools.scout.konveyer import proreza as PR
    v, f = PR.komod(sloty=3)
    r = _forma_komod(v, f)
    pr = r.chisla['prorezi']
    assert r.status == 'proshla', (r.status, r.prichina)
    assert pr['status'] == 'proshla' and pr['chisla']['korpusnaya'] and pr['chisla']['gor_shvov'] == 2, pr          # 3 ящика = 2 шва; число в паспорте, ключ — тот, что ищет сверка эталонов
    assert set(pr['chisla']) <= set(SF.PROREZI_CHISLA)


def test_prorezi_net_shvov_merka_ne_vorota():
    v, f = MP._box([0.9, 0.8, 0.45])                              # гладкий короб: ящиков нет — «нет прорезей»
    r = _forma_komod(v, f)
    assert r.chisla['prorezi']['status'] == 'ne_proshla' and 'нет прорезей' in r.chisla['prorezi']['prichina'], r.chisla['prorezi']
    assert r.chisla['prorezi']['chisla']['shvov_vsego'] == 0
    assert r.status == 'proshla' and list(r.vyhod) == ['glb_forma'], 'мерка, не ворота: форма из-за прорезей не отклоняется (решает глаз по листу)'


def test_prorezi_ne_korpusnaya_rol_ne_primenyaetsya():
    v, f = MP._box([0.9, 0.8, 0.45])
    r = _forma_komod(v, f, role='диван')
    assert r.chisla['prorezi']['status'] == 'ne_primenyaetsya' and r.chisla['prorezi']['chisla']['korpusnaya'] is False, r.chisla['prorezi']
    assert r.status == 'proshla'


def test_prorezi_sboj_izmeritelya_ne_roniet_shag():
    from tools.scout.konveyer import proreza as PR
    old = PR.izmerit_glb

    def upast(*a, **kw):
        raise RuntimeError('нет памяти')
    PR.izmerit_glb = upast
    try:
        v, f = PR.komod(sloty=3)
        r = _forma_komod(v, f)
    finally:
        PR.izmerit_glb = old
    pr = r.chisla['prorezi']
    assert pr['status'] == 'ne_provereno' and 'RuntimeError' in pr['prichina'] and r.status == 'proshla', (pr, r.status)


def test_prorezi_poroghi_iz_rules_a_ne_iz_koda():
    """Пороги и корпусные роли — `rules/forma-check.json` (совет 297 P1): в коде своих чисел и списков ролей нет."""
    from tools.scout.konveyer import proreza as PR
    d = json.load(open(os.path.join(ROOT, 'tools', 'scout', 'rules', 'forma-check.json'), encoding='utf-8'))
    assert PR.DEFAULTS == {k: v for k, v in d['proreza'].items() if k != '_'}
    assert PR.KORPUSNYE == tuple(str(x).lower() for x in d['rear']['roles'])


if __name__ == '__main__':
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
            n += 1
            print('ok  ', name)
    print(f'ИТОГ: {n} из {n}')

def test_visyachaya_nozhka_stoit_na_ostalnyh_po_postanovke_ne_brak():
    """Совет 322: комод 15473120 в к1/к3/к4 — сырая мерка опор ставила брак при одной короткой ножке, хотя общая постановка показала «стоит на остальных»."""
    v, f = stol(srednyaya_mm=30.0)
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and 'опоры' in r.prichina, (r.status, r.prichina)               # без вывода постановки — брак, как было
    for stoit, status in ((True, 'ne_provereno'), (False, 'ne_proshla')):
        v, f = stol(srednyaya_mm=30.0)
        t, k = mk_tovar(v, f)
        k.dop['forma'] = {'postanovka_obshchaya': True}

        def fake_postavit(glb_syroy, rgba, kar, flat0, td, chisla, _s=stoit):
            chisla['postanovka'] = {'status': 'godna', 'shagi': {'opory': {'stoit_na_ostalnyh': {'stoit': _s}}}}
            return None, '', glb_syroy, []
        old = SF._postavit
        SF._postavit = fake_postavit
        try:
            r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
        finally:
            SF._postavit = old
        assert r.status == status, (stoit, r.status, r.prichina)
        if stoit:
            assert r.prichina.startswith('глазом: опоры:') and 'стоит на остальных' in r.prichina and r.chisla['opory']['polosa'] == 'glazom' and list(r.vyhod) == ['glb_postavlen'], r.prichina
        else:
            assert 'опоры' in r.prichina and r.chisla['polosa'] == 'brak'


# ---------- Z322: в карточке нет Ш или В — прежний путь с формулой ----------

def test_formula_net_osi_prezhnij_put_cheloveku(monkeypatch):
    """Формула включена, у вазы в карточке нет ширины (число «с модели») → «проверить человеком: нет размера по оси», не «прошла»; полная карточка — прошла, ключа нет."""
    from tools.scout.konveyer import razmer_osi as RO
    v, f = stol()
    for card, ozhid in (([None, 74.0, 60.0], 'ne_provereno'), (CARD, 'proshla')):            # «глазом» прежнего шага — ne_provereno с причиной «глазом: …»
        t, k = mk_tovar(v, f, role='ваза')
        k.dop['forma']['razmery_osi'] = {**RO.pravila(), 'vkl': True}
        monkeypatch.setattr(SF, 'kartochka', lambda *a, _c=card: {'role': 'ваза', 'name': 'В', 'params': None, 'card_cm': _c, 'istochnik': 'тест', 'dims_source': 'scrape'})
        r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
        assert r.status == ozhid, (card, r.status, r.prichina)
        if ozhid != 'proshla':
            assert r.chisla['net_osi'] == ['ширина'] and 'нет размера по оси «ширина»' in r.prichina, r.prichina
        else:
            assert 'net_osi' not in r.chisla
