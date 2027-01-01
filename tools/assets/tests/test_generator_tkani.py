"""Тесты Z3473: генератор плиток букле/шенилл и правило породы по названию цвета. Номера товаров — только здесь (названия карточек как данные).
Запуск: pytest -n 2 (cpu1). Образцы полного размера строятся один раз на модуль."""
import os
import re
import sys

import numpy as np
import pytest

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")   # tools/assets
sys.path.insert(0, HERE)
import generator_tkani as G  # noqa: E402
import poroda_po_cvetu as P  # noqa: E402


@pytest.fixture(scope='module')
def polnye():
    return {kl: G.sobrat(kl, seed=10, nejtral='moloko') for kl in G.KLASSY}


def _obrazets_iz_L(L, klass='букле', plitka_mm=250.0, nit_mm=12.0):
    """Образец из массива L* (для проверки ворот): серое альбедо нужной светлоты."""
    c = np.clip(L, 0, 100)
    rgb = G._lab_to_rgb(c, np.zeros_like(c), np.zeros_like(c))
    return dict(klass=klass, seed=0, nejtral='svetlo-seryj', parametry=dict(plitka_mm=plitka_mm, nit_mm=nit_mm, px=c.shape[0], amplituda_mm=1.0),
                albedo=(rgb * 255 + 0.5).astype(np.uint8), normal=np.zeros(rgb.shape, np.uint8), rough=np.full(c.shape, 220, np.uint8), vysota_mm=np.zeros(c.shape, np.float32))


# ---------- образцы ----------
def test_obrazcy_prohodyat_vorota_i_vidny(polnye):
    for kl, o in polnye.items():
        ok, m, pr = G.proverit(o)
        assert ok, (kl, m, pr)
        assert m['zerno_sko_L'] >= G.ZERNO_MIN[kl]


def test_determinirovanno_i_zerna_raznye():
    a = G.sobrat('букле', seed=3, px=256)
    b = G.sobrat('букле', seed=3, px=256)
    c = G.sobrat('букле', seed=4, px=256)
    assert np.array_equal(a['albedo'], b['albedo'])
    assert not np.array_equal(a['albedo'], c['albedo'])


def test_beshovnost_tor():
    for kl in G.KLASSY:
        o = G.sobrat(kl, seed=5, px=512)
        H = o['vysota_mm']
        sx = np.abs(H[:, 0] - H[:, -1]).mean() / (np.abs(np.diff(H, axis=1)).mean() + 1e-9)
        sy = np.abs(H[0, :] - H[-1, :]).mean() / (np.abs(np.diff(H, axis=0)).mean() + 1e-9)
        assert max(sx, sy) < 1.5, (kl, sx, sy)


def test_normal_edinichnaya_rough_v_predelah_metallic_nol(polnye):
    for o in polnye.values():
        N = o['normal'].astype(np.float64) / 255 * 2 - 1
        dl = np.sqrt((N ** 2).sum(-1))
        assert abs(dl.mean() - 1.0) < 0.02
        r = o['rough'] / 255.0
        assert r.min() >= 0.70 - 0.01 and r.max() <= 1.0
        assert o['metallic'] == 0.0


def test_klass_tolko_bukle_i_shenill():
    with pytest.raises(KeyError):
        G.sobrat('рогожа', px=64)


def test_neutral_srednij_ton_ravnyj_zadannomu(polnye):
    m = G.izmerit(polnye['букле'])
    assert abs(m['L_srednij'] - G.NEJTRALI['moloko'][0]) < 1.0


# ---------- ворота: каждая причина ловится ----------
def test_vorota_gladkaya_plitka_fakturu_ne_vidno():
    o = _obrazets_iz_L(np.full((256, 256), 70.0))
    ok, m, pr = G.proverit(o)
    assert not ok and any('фактура не видна' in x for x in pr)


def test_vorota_pyatna_tona():
    n = 256
    y, x = np.mgrid[0:n, 0:n]
    L = 70 + 6 * np.sin(2 * np.pi * x / n) * np.sin(2 * np.pi * y / n)       # одно крупное пятно на плитку, период = плитка (очень низкая частота)
    ok, m, pr = G.proverit(_obrazets_iz_L(L))
    assert not ok and any('пятна тона' in x for x in pr), (m, pr)


def test_vorota_shum():
    r = np.random.default_rng(1)
    L = 70 + 6 * r.standard_normal((256, 256))
    ok, m, pr = G.proverit(_obrazets_iz_L(L))
    assert not ok and any('шум' in x for x in pr), (m, pr)


def test_vorota_shov():
    n = 256
    r = np.random.default_rng(2)
    base = G._gauss_tor(r.standard_normal((n, n)), 3.0)
    base = base / base.std() * 3
    L = 70 + base + np.linspace(-6, 6, n)[None, :]     # плавный уклон по плитке: на стыке левый и правый край расходятся на 12 L*
    ok, m, pr = G.proverit(_obrazets_iz_L(L))
    assert m['shov'] > G.SHOV_MAX and any('шов плитки' in x for x in pr), (m, pr)
    assert m['shov'] < 99


def test_zatenenie_shchelej_svyazano_s_vysotoj(polnye):
    for kl, o in polnye.items():
        L = G.L_ot_rgb(o['albedo'].astype(np.float64) / 255.0)
        c = np.corrcoef(L.ravel(), o['vysota_mm'].ravel())[0, 1]
        assert c > {'велюр': 0.4, 'мех': 0.4}.get(kl, 0.6), (kl, c)     # у велюра волокна тонкие и перекрываются — связь слабее, но есть


@pytest.mark.parametrize('klass,imya', [('шенилл', 'vysota_shenill'), ('велюр', 'vysota_vorsa'), ('мех', 'vysota_vorsa')])
def test_skrutka_vliyaet_na_yarkost_volokon(klass, imya, monkeypatch):
    """Блик вдоль волокна (карта скрутки) меняет яркость — у шенилла, велюра и меха; у букле её нет."""
    nastoyashchaya = getattr(G, imya)

    def s_faktorom(f):
        def podmena(seed, **kw):
            H, T = nastoyashchaya(seed, **kw)
            return H, f(H, T)
        return podmena
    monkeypatch.setattr(G, imya, s_faktorom(lambda H, T: np.zeros_like(T)))
    a0 = G.sobrat(klass, seed=5, px=256)['albedo'].astype(int)
    monkeypatch.setattr(G, imya, s_faktorom(lambda H, T: H / max(H.max(), 1e-6)))
    a1 = G.sobrat(klass, seed=5, px=256)['albedo'].astype(int)
    assert np.abs(a0 - a1).mean() > 0.3, klass


def test_granitsa_zerna_a_ne_bolshe():
    for kl in G.KLASSY:
        assert G.ZERNO_MIN[kl] == {'букле': 1.5, 'шенилл': 1.0, 'велюр': 0.5, 'мех': 1.0}[kl]       # те же пороги, что у библиотеки Z3403 (мех — предложение: в Z3403 класса нет)


# ---------- паспорт образца ----------
def test_pasport_goden_tolko_posle_vorot_i_kadry_ne_vypolneny(polnye):
    o = polnye['букле']
    ok, m, pr = G.proverit(o)
    p = G.pasport_obraztsa(o, ok, m, pr, 'gen_x', glaza='prinyato')
    assert p['status'] == 'GODEN' and p['klass'] == 'букле' and p['masshtab']['sm'] == 25.0 and p['masshtab']['status'] == 'izvesten'
    assert p['proverka_kadrami'] == 'ne_vypolnena' and p['proverka_glazami'] == {'ploskij_kadr_vblizi': 'prinyato', 'na_modeli': 'ne_vypolnena'}
    # метрики зелёные, но глаза не смотрели или не приняли — не GODEN
    assert G.pasport_obraztsa(o, ok, m, pr, 'gen_g')['status'] == 'PROVERIT_KADRY'
    assert G.pasport_obraztsa(o, ok, m, pr, 'gen_h', glaza='ne_prinyato')['status'] == 'PROVERIT_KADRY'
    p2 = G.pasport_obraztsa(o, False, m, ['фактура не видна: σL 0.1 < 1.5'], 'gen_y')
    assert p2['status'] == 'FAKTURA_NE_VIDNA'
    p3 = G.pasport_obraztsa(o, False, m, ['шум: ...'], 'gen_z')
    assert p3['status'] == 'PROVERIT_KADRY'


def test_sovmestimo_s_vybrat_v2():
    import biblioteka_materialov_v2 as B   # v2 лежит рядом в репозитории, внешних путей нет
    o = G.sobrat('шенилл', seed=1, px=512)
    ok, m, pr = G.proverit(o)
    p = G.pasport_obraztsa(o, True, m, [], 'gen_c', glaza='prinyato')
    bib = {'obrazcy': [p]}
    assert B.vybrat(bib, 'tkan', 'шенилл')['id'] == 'gen_c'
    with pytest.raises(B.NetObraztsa):
        B.vybrat(bib, 'tkan', 'букле')            # образца другого класса не отдаёт


def test_net_nomerov_tovarov_v_kode():
    for f in ('generator_tkani.py', 'poroda_po_cvetu.py'):
        t = open(os.path.join(HERE, f), encoding='utf-8').read()
        assert not re.search(r'\bn\d{1,2}\b', t), f


# ---------- пороги ворот: значения литералами и границы (Z3473, возврат p1: выжили 3 мутанта SHUM/SHOV/НЧ) ----------
def test_porogi_vorot_literalami():
    assert G.NIZKAYA_CHASTOTA_MAX == 0.30
    assert G.SHUM_MAX == 0.12
    assert G.SHOV_MAX == 1.5


def _proverit_s(monkeypatch, klass='букле', **kw):
    m = dict(zerno_sko_L=5.0, dolya_nizkih_chastot=0.05, dolya_shuma=0.01, shov=1.0, korrelyaciya_mm=5.0, L_srednij=80.0)
    m.update(kw)
    monkeypatch.setattr(G, 'izmerit', lambda o: m)
    return G.proverit({'klass': klass})


@pytest.mark.parametrize('pole, porog, slovo', [
    ('dolya_nizkih_chastot', 0.30, 'пятна тона'),
    ('dolya_shuma', 0.12, 'шум'),
    ('shov', 1.5, 'шов'),
])
def test_vorota_granica_rovno_prohodit_chut_bolshe_net(monkeypatch, pole, porog, slovo):
    ok, _, pr = _proverit_s(monkeypatch, **{pole: porog})
    assert ok and pr == [], pole                             # ровно на пороге — проходит (строго «больше»)
    ok, _, pr = _proverit_s(monkeypatch, **{pole: porog + 0.01})
    assert not ok and len(pr) == 1 and slovo in pr[0], pole   # чуть больше — отказ, причина одна и названа
    ok, _, pr = _proverit_s(monkeypatch, **{pole: porog - 0.01})
    assert ok, pole


@pytest.mark.parametrize('kl, mn', [('букле', 1.5), ('шенилл', 1.0), ('велюр', 0.5), ('мех', 1.0)])
def test_vorota_zerno_granica_po_klassam(monkeypatch, kl, mn):
    assert _proverit_s(monkeypatch, klass=kl, zerno_sko_L=mn)[0]
    ok, _, pr = _proverit_s(monkeypatch, klass=kl, zerno_sko_L=mn - 0.01)
    assert not ok and 'фактура не видна' in pr[0]


def test_vorota_neskolko_prichin_srazu(monkeypatch):
    ok, _, pr = _proverit_s(monkeypatch, dolya_shuma=0.5, shov=9.0)
    assert not ok and len(pr) == 2


def test_mekh_kandidat_do_kadra_na_3d():
    o = G.sobrat('мех', seed=1, px=256)
    m = dict(zerno_sko_L=5.0, dolya_nizkih_chastot=0.05, dolya_shuma=0.01, shov=1.0, korrelyaciya_mm=5.0, L_srednij=80.0)
    p = G.pasport_obraztsa(o, True, m, [], 'gen_m', glaza='prinyato')
    assert p['status'] == 'KANDIDAT' and 'длинного меха нет' in p['pometka']
    p = G.pasport_obraztsa(o, True, m, [], 'gen_m', glaza='prinyato', na_modeli='vypolnena')
    assert p['status'] == 'GODEN' and p['proverka_glazami']['na_modeli'] == 'vypolnena'
    assert G.pasport_obraztsa(o, True, m, [], 'gen_m', glaza='ne_smotrela', na_modeli='vypolnena')['status'] == 'PROVERIT_KADRY'
    b = G.sobrat('букле', seed=1, px=256)
    assert G.pasport_obraztsa(b, True, m, [], 'gen_b', glaza='prinyato')['status'] == 'GODEN'   # у букле кадра на 3D не требуется


# ---------- порода по названию цвета ----------
@pytest.mark.parametrize('nazvanie, poroda, uv', [
    ('Береза', 'берёза', 'nazvana'),
    ('Письменный стол divan.ru Лесли-2 130x120 Береза', 'берёза', 'nazvana'),
    ('Дуб Барбера/Белый', 'дуб', 'nazvana'),
    ('Дуб натуральный', 'дуб', 'nazvana'),
    ('Орех Карини', 'орех', 'nazvana'),
    ('Журнальный стол divan.ru Лори Ореx', 'орех', 'nazvana'),          # латинская x
    ('Ясень натуральный', 'ясень', 'nazvana'),
    ('Пихтовый', 'пихта', 'nazvana'),
    ('Дуб Сонома', 'дуб', 'nazvana'),
    ('Сонома', 'дуб', 'dekor'),
    ('Буковый', 'бук', 'nazvana'),
    ('Бук', 'бук', 'nazvana'),
])
def test_poroda_nashli(nazvanie, poroda, uv):
    r = P.poroda_po_cvetu(nazvanie)
    assert r['poroda'] == poroda and r['uverennost'] == uv, r


@pytest.mark.parametrize('nazvanie', [
    'Древесный натуральный/Бежевый', 'Стол детский divan.ru Трикси 215x55 Лес', 'Диван Онте Букле Молочный', 'Шкаф Флавир Букле Кремовый',
    'Письменный стол Лесли-2 130x120 Коричневый/Оливковый', 'Кремовый', '', None, 'Дуб/Ясень',
])
def test_poroda_ne_nashli_ili_neodnoznachno(nazvanie):
    r = P.poroda_po_cvetu(nazvanie)
    assert r['poroda'] == 'неизвестна', r


def test_bukle_ne_bukovoe_derevo():
    assert P.poroda_po_cvetu('Букле Желтый')['poroda'] == 'неизвестна'
    assert P.poroda_po_cvetu('Букле Желтый')['uverennost'] == 'net'


def test_poroda_v_biblioteke_flag():
    assert P.poroda_po_cvetu('Береза')['v_biblioteke'] is True
    assert P.poroda_po_cvetu('Пихтовый')['v_biblioteke'] is False          # пихты в библиотеке нет: честное «образцов нет»
    assert P.poroda_po_cvetu('Венге')['v_biblioteke'] is False


def test_poroda_dvuhslovnaya_krasnoe_derevo():
    r = P.poroda_po_cvetu('Тумба Красное дерево')
    assert r['poroda'] == 'красное дерево' and r['v_biblioteke'] is True


def test_poroda_dve_porody_neodnoznachno():
    r = P.poroda_po_cvetu('Дуб/Ясень')
    assert r['poroda'] == 'неизвестна' and 'несколько' in r['prichina']


# ---------- Z4347: петля букле должна читаться на кадре 375 ----------
def _proverit_petlya(monkeypatch, klass, nit):
    m = dict(zerno_sko_L=5.0, dolya_nizkih_chastot=0.05, dolya_shuma=0.01, shov=1.0, korrelyaciya_mm=5.0, L_srednij=80.0)
    monkeypatch.setattr(G, 'izmerit', lambda o: m)
    return G.proverit({'klass': klass, 'parametry': {'nit_mm': nit}})


def test_petlya_bukle_granica_rovno_prohodit_chut_menshe_net(monkeypatch):
    assert _proverit_petlya(monkeypatch, 'букле', G.PETLYA_MIN_MM)[0]                        # ровно 1,5 px на кадре 375 — проходит
    ok, _, pr = _proverit_petlya(monkeypatch, 'букле', G.PETLYA_MIN_MM - 0.01)
    assert not ok and len(pr) == 1 and 'петля не читается на кадре 375' in pr[0]
    assert _proverit_petlya(monkeypatch, 'букле', G.PETLYA_MIN_MM + 0.01)[0]


def test_petlya_prezhnie_3_5_mm_ne_prohodyat_i_eto_polpiksel(monkeypatch):
    ok, _, pr = _proverit_petlya(monkeypatch, 'букле', 3.5)
    assert not ok and '0.52 px' in pr[0]                                                      # то, что «сглаживалось» на телефоне: полпикселя


def test_petlya_pravilo_tolko_dlya_bukle(monkeypatch):
    for kl in ('шенилл', 'велюр', 'мех'):
        assert _proverit_petlya(monkeypatch, kl, 0.3)[0], kl                                   # у этих классов нить мельче петли — правило не про них


def test_petlya_zagotovka_bukle_prohodit_svoe_pravilo_s_zapasom():
    nit = G.ZAGOTOVKI['букле']['nit_mm']
    assert nit / G.MM_PX_375 >= G.PETLYA_MIN_PX_375 and nit / 2.0 >= 3.0                        # 375: ≥1,5 px; ПК (~2 мм/px): ≥3 px


def test_glubina_kwarg_menyaet_zerno_a_umolchanie_po_klassu():
    glub = G.sobrat('букле', seed=2, px=256, glubina=0.95)
    tonk = G.sobrat('букле', seed=2, px=256, glubina=0.40)
    assert G.izmerit(glub)['zerno_sko_L'] > G.izmerit(tonk)['zerno_sko_L'] * 1.5
    assert 'glubina' not in G.sobrat('букле', seed=2, px=256)['parametry']                     # не утекает в параметры образца
    a = G.sobrat('шенилл', seed=2, px=256)
    b = G.sobrat('шенилл', seed=2, px=256, glubina=0.45)                                      # 0,45 — значение по умолчанию шенилла
    assert (a['albedo'] == b['albedo']).all()


def test_bukle_po_umolchaniyu_glubina_shchelej_090_a_ne_prezhnie_062():
    o = G.sobrat('букле', seed=2, px=256, nejtral='svetlo-seryj')
    prezhnij = G.sobrat('букле', seed=2, px=256, nejtral='svetlo-seryj', glubina=0.62)
    assert G.izmerit(o)['zerno_sko_L'] > G.izmerit(prezhnij)['zerno_sko_L'] * 1.3            # щели глубже: петля читается и в малом кадре
    assert (o['albedo'] == G.sobrat('букле', seed=2, px=256, nejtral='svetlo-seryj', glubina=0.90)['albedo']).all()


def test_petlya_porogi_literalami_i_granitsa_v_millimetrah(monkeypatch):
    assert G.PETLYA_MIN_PX_375 == 1.5 and G.MM_PX_375 == 6.7                                   # пороги названы, под результат не менять
    assert not _proverit_petlya(monkeypatch, 'букле', 10.0)[0]                                 # 10,0 мм = 1,49 px на 375
    assert _proverit_petlya(monkeypatch, 'букле', 10.1)[0]                                     # 10,1 мм = 1,51 px
