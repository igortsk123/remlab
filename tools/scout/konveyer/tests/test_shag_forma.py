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


def stol(poluchit_nogi=True, ne_dostayot_mm=0.0):
    """Столешница + 4 ножки (вершины, метры, y вверх): ножка №0 может не доставать до пола на ne_dostayot_mm."""
    parts = []
    top_v, top_f = MP._box([1.4, 0.04, 0.6])
    parts.append((top_v + [0, 0.72, 0], top_f))
    if poluchit_nogi:
        for i, (x, z) in enumerate([(-0.62, -0.25), (0.62, -0.25), (-0.62, 0.25), (0.62, 0.25)]):
            h = 0.70 - (ne_dostayot_mm / 1000 if i == 0 else 0.0)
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
    dop = {'kartochki': {NOMER: {'role': role, 'name': 'Стол', 'razmery_sm': card}}} if card else {}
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
    v, f = stol(ne_dostayot_mm=8.0)                               # одна ножка короче на 8 мм при допуске 4
    r = SF.nozhki_kasayutsya(v, f)
    assert r['primenimo'] and not r['ok'] and r['visyat'] == 1 and 6 <= max(z for z in r['zazory_mm'] if z) <= 10, r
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
    k.dop = {'kartochki': {NOMER: {'role': 'пуф', 'name': 'Банкетка', 'params': params}}}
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


def test_rastyazhka_bolshe_20_pct_peredelka():
    v, f = stol()
    t, k = mk_tovar(v, f, card=[140.0, 74.0, 90.0])                # глубина карточки на 50 % больше формы: размер маскировал бы кривую форму
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and 'растяжка' in r.prichina and not r.vyhod, (r.status, r.prichina)
    assert not os.path.exists(t.novyj_put('glb_forma')), 'glb_forma не должен писаться при ne_proshla'
    assert r.chisla['rastyazhka_max_pct'] > 20 and r.chisla['syroj_sm'] and r.chisla['ravnyj_sm']          # числа до растяжки — есть и при отказе


def test_ogrekh_formy_ne_proshla():
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check('огрех', причины=['подложка снизу']), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and 'подложка' in r.prichina and not os.path.exists(t.novyj_put('glb_forma'))


def test_ne_provereno_forma_check_ne_proshla():
    v, f = stol()
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check('не проверено', не_проверено=['силуэт не измерен']), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_provereno' and not r.vyhod and not os.path.exists(t.novyj_put('glb_forma'))


def test_nozhka_v_vozduhe_ne_proshla():
    v, f = stol(ne_dostayot_mm=9.0)
    t, k = mk_tovar(v, f)
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and 'опоры' in r.prichina and not r.vyhod, (r.status, r.prichina)


def test_podvesnoe_nozhek_ne_zhdyom():
    v, f = stol(ne_dostayot_mm=9.0)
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
    k.dop['forma'] = {'nizy_neyasen_povtor': False}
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
    t, k = mk_tovar(v, f, card=[140.0, 74.0, 90.0])                               # растяжка > 20 %
    r = s_zaglushkoj(fake_forma_check(), lambda: SF.run(t, k)).proverit()
    assert r.status == 'ne_proshla' and r.prichina.startswith('proporcii: ') and r.chisla['prichina_kod'] == 'proporcii' and r.chisla['gruppa_peredelki'] == 'A', r.prichina
    v, f = stol(ne_dostayot_mm=9.0)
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
