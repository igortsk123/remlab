"""Формула размеров Z267 (владелец TG 870 ❓28: «длина и ширина ±20 % от карточки, ГЛУБИНУ не бракуем — подгоняем»; Astra otvet-napr7 2912-194636): `razmer_osi` и шесть мест.
Всё выключено (`rules/razmery-osi.json`: vkl=false) — без включения прежнее поведение (его держат тесты форма/растяжка); здесь — включённая формула и границы 20 % / 40 %.
Без сети, Salad и денег; в базу не пишет. ADR-0578: автопроверка ставит только «проверить человеком» + причина, слова «брак» в приговоре формулы нет."""
import json
import os

import numpy as np
import pytest

from tools.scout import mesh_rovno_razmer as RR
from tools.scout.konveyer import forma_razmery as FRZ
from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import razmer_osi as RO
from tools.scout.konveyer import shag_forma_post as FP
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import razmery_istochniki as RI
from tools.scout.konveyer import splyushch as SP
from tools.scout.konveyer import vhod_mcp as VM

NOMER = '112923:10588882839817258224'
HERE = os.path.dirname(os.path.abspath(__file__))
FACES = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]


def vkl(**izm):
    """Правила формулы, включённые для теста (файл на диске остаётся выключенным)."""
    return {**RO.pravila(), 'vkl': True, **izm}


def _tovar(tmp_path, gabarit_m, klin=None):
    papka = tmp_path / 't'
    papka.mkdir(exist_ok=True)
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], np.float32)
    if klin is not None:                                       # верх (y = +.5) уже по глубине: клин
        v[v[:, 1] > 0, 2] *= klin
    v = v * gabarit_m
    syroy, rgba = papka / 'syroy.glb', papka / 'rgba.png'
    syroy.write_bytes(G._glb_bytes(v, FACES, np.tile(np.float32([0, 0, 1]), (8, 1))))
    rgba.write_bytes(b'x')
    return K.Tovar(nomer=NOMER, papka=str(papka), fayly={'glb_syroy': str(syroy), 'rgba': str(rgba)})


@pytest.fixture
def stend(monkeypatch):
    def nastroit(rol, card, dims_source='scrape'):
        monkeypatch.setattr(FP.PS, 'postanovka', lambda *a, **k: {'status': 'godna', 'prichiny': [], 'ne_provereno': [], 'M': np.eye(3)})
        monkeypatch.setattr(FP.F, 'kartochka', lambda *a: {'role': rol, 'name': 'т', 'params': None, 'card_cm': card, 'istochnik': 'тест', 'dims_source': dims_source})
        monkeypatch.setattr(FP, 'proverki_formy', lambda *a: {'itog': 'ok', 'prichiny': [], 'ne_provereno': []})
    return nastroit


def _run(t, tmp_path, ro=None, **dop):
    if ro is not None:
        dop['forma'] = {'razmery_osi': ro}
    return FP.run(t, K.Kontekst(papka_progona=str(tmp_path), dop={'forma_razmery_v_post': True, **dop}))


def _s(sh, v, g):
    return [sh, v, g]


# ── правила: всё выключено ───────────────────────────────────────────────────────────────────────────────────
def test_pravila_vyklyucheny_i_polnye():
    ro = RO.pravila()
    assert ro['vkl'] is False and ro['osi_sudim'] == ['ширина', 'высота'] and ro['dopusk'] == 0.20 and ro['glubina_podgonka_max'] == 0.40
    assert RO.vkl(RO.iz_nastroek({})) is False and RO.vkl(RO.iz_nastroek({'razmery_osi': vkl()})) is True
    assert RO.indeksy(ro) == [0, 1] and 'проверить человеком' in RO.ADR_0578 and 'ADR-0578' in RO.ADR_0578


# ── два расчёта: «от среднего масштаба» и «±20 % от карточки по оси» (Astra п.2) ───────────────────────────────
def test_dva_rascheta_raznye_chisla():
    """Ш растянуть в 1,3 раза против В: от среднего Ш/В = ±14 % (проходит), от карточки по оси = 30 % (не проходит). Одна и та же модель — два разных приговора."""
    s = [1.3, 1.0, 1.0]
    ot = RO.otkloneniya(s, vkl())
    assert ot['ot_srednego_pct'][:2] == pytest.approx([14.0, -12.3], abs=0.1)
    assert ot['ot_kartochki_para_pct'] == pytest.approx(30.0, abs=0.1) and ot['ot_kartochki_pct'][0] == pytest.approx(30.0, abs=0.1) and ot['ot_kartochki_pct'][1] == pytest.approx(-23.1, abs=0.1)
    p1, t1 = RO.prigovor(ot, None, vkl(mera='ot_srednego'))
    p2, t2 = RO.prigovor(ot, None, vkl(mera='ot_kartochki'))
    assert p1 == 'glazom' and 'допуск' not in t1 and 'на глаз' in t1                       # 14 % — только глазом
    assert p2 == 'glazom' and 'допуск 20 %' in t2 and 'ot_kartochki' in t2                  # 30 % — человеку


@pytest.mark.parametrize('mera', ['ot_srednego', 'ot_kartochki'])
def test_granica_20_procentov_obeih_mer(mera):
    """Ровно 20 % — ещё в допуске (текст «на глаз», не «допуск»), 20,1 % — за допуском. Обе меры; симметрично по осям (Ш↔В)."""
    if mera == 'ot_srednego':
        q_ok, q_bad = 1.44, 1.4425                              # sqrt(q) = 1,2 и 1,2010
    else:
        q_ok, q_bad = 1.20, 1.2010
    ro = vkl(mera=mera)
    for q in (q_ok, 1 / q_ok):
        p, t = RO.prigovor(RO.otkloneniya([q, 1.0, 1.0], ro), None, ro)
        assert p == 'glazom' and 'допуск' not in t, (q, t)
    for q in (q_bad, 1 / q_bad):
        p, t = RO.prigovor(RO.otkloneniya([q, 1.0, 1.0], ro), None, ro)
        assert p == 'glazom' and 'допуск 20 %' in t, (q, t)
    for q in (1.0, 1.05, 1 / 1.05):                              # меньше 10 % — молчим
        assert RO.prigovor(RO.otkloneniya([q, 1.0, 1.0], ro), None, ro) == ('', '')


def test_priznak_brak_nigde_ne_pishetsya():
    ro = vkl()
    for s in ([1.0, 1.0, 1.0], [1.5, 1.0, 1.0], [3.0, 1.0, 5.0], [1.0, 1.0, 9.0]):
        ot = RO.otkloneniya(s, ro)
        gl = RO.glubina(ot, ro, False)
        p, t = RO.prigovor(ot, gl, ro)
        assert p in ('', 'glazom') and 'брак' not in t.lower()


# ── глубина: подгоняем до 40 %, выше — человеку, из среднего по типу — не подгоняем ─────────────────────────────
@pytest.mark.parametrize('dz,podgonyat,chelovek', [(0.0, True, False), (0.39, True, False), (0.40, True, False), (0.401, False, True), (-0.40, True, False), (-0.45, False, True), (1.5, False, True)])
def test_granica_podgonki_glubiny_40(dz, podgonyat, chelovek):
    ro = vkl()
    s = [1.0, 1.0, 1.0 + dz]                                     # Ш и В совпали → средний масштаб судимых = 1 → растяжка глубины = dz
    gl = RO.glubina(RO.otkloneniya(s, ro), ro, False)
    assert gl['podgonyat'] is podgonyat and gl['chelovek'] is chelovek and 'брак' not in gl['prichina'].lower()


def test_glubina_iz_sredneho_po_tipu_ne_podgonyaetsya():
    ro = vkl()
    for src in ('prior:3 prior:1', 'prior:4', 'param:4 prior:1'):
        assert RO.glubina_iz_tipa(src, ro) is True
    for src in ('scrape', 'param:4', 'manual'):
        assert RO.glubina_iz_tipa(src, ro) is False
    assert RO.glubina_iz_tipa(None, ro) is True and RO.glubina_iz_tipa('', vkl(glubina_bez_istochnika='podgonyat')) is False       # источника нет — по правилу
    gl = RO.glubina(RO.otkloneniya([1.0, 1.0, 1.2], ro), ro, True)
    assert gl['podgonyat'] is False and gl['chelovek'] is False and gl['iz_tipa'] is True        # человеку не пишем: глубина карточки недостоверна
    s2, inf = RO.masshtaby([1.0, 1.0, 1.2], ro, 'prior:3')
    assert s2[2] == pytest.approx(1.0) and inf['glubina']['podgonyat'] is False                  # модель остаётся своей глубины
    s3, _ = RO.masshtaby([1.0, 1.0, 1.2], ro, 'scrape')
    assert s3[2] == pytest.approx(1.2)


# ── шаг «форма» (shag_forma_post) сквозь формулу ──────────────────────────────────────────────────────────────
def test_vyklyucheno_prezhnee_povedenie(tmp_path, stend):
    """Файл правил выключен → глубина 0,55 от нужной по-прежнему «брак» старого шага, а не «проверить человеком»."""
    stend('тумба', [200, 100, 50])
    rez = _run(_tovar(tmp_path, (1.0, 0.5, 0.1375)), tmp_path)
    assert rez.status == 'ne_proshla' and rez.prichina.startswith(FRZ.BRAK) and 'formula_razmerov' not in rez.chisla


def test_glubina_ne_brakuetsya_a_podgonyaetsya(tmp_path, stend):
    """Модель глубже нужного на 40 % (при Ш и В верных нужна глубина 0,5, у модели 0,7): сжатие глубины −28,6 % в пределах 40 % — встаёт ровно по карточке, «прошла», слова «брак» нет."""
    stend('диван', [200, 90, 100])
    rez = _run(_tovar(tmp_path, (1.0, 0.45, 0.7)), tmp_path, vkl())
    assert rez.chisla['gabarit_sm'] == pytest.approx([200.0, 90.0, 100.0], abs=0.6)         # глубину подогнали под 100 см
    f = rez.chisla['formula_razmerov']
    assert f['glubina']['podgonyat'] is True and f['glubina']['zhelaemaya_pct'] == pytest.approx(-28.6, abs=0.2)
    # a5 29.12: прежнее правило тут ставило брак по размеру (глубина −29 % против каталога) → формула «годна» не ставит, только «проверить человеком»
    assert rez.status == 'ne_proshla' and 'проверить человеком' in rez.prichina and 'прежнее правило' in rez.prichina, rez.prichina
    assert not rez.prichina.startswith('брак') and 'брак:' not in rez.prichina and rez.chisla['razmery_polosa'] == 'glazom'


def test_glubina_za_predelom_cheloveku_bez_braka(tmp_path, stend):
    """Модель мельче по глубине (0,275 вместо нужных 0,5): нужна растяжка +82 % (> 40 %) — подгонку не делаем, глубина своя (тот же масштаб, что у Ш и В), «проверить человеком до подгонки»,
    брака и платной переделки нет."""
    stend('диван', [200, 90, 100])
    rez = _run(_tovar(tmp_path, (1.0, 0.45, 0.275)), tmp_path, vkl())
    assert rez.status == 'ne_proshla' and 'проверить человеком' in rez.prichina and 'до подгонки' in rez.prichina, rez.prichina
    assert not rez.prichina.startswith('брак') and 'брак:' not in rez.prichina
    assert os.path.isfile(rez.vyhod['glb_forma']) and rez.chisla['formula_razmerov']['glubina']['podgonyat'] is False
    assert rez.chisla['gabarit_sm'][2] == pytest.approx(55.0, abs=0.6)                       # 0,275 × масштаб Ш и В (2) — своя глубина, не растянута до 100 см


def test_glubina_iz_tipa_ne_podgonyaetsya_i_ne_zhaluetsya(tmp_path, stend):
    stend('диван', [200, 90, 100], dims_source='prior:3')
    rez = _run(_tovar(tmp_path, (1.0, 0.45, 0.7)), tmp_path, vkl())
    f = rez.chisla['formula_razmerov']['glubina']
    assert f['iz_tipa'] is True and f['podgonyat'] is False and f['chelovek'] is False       # сама формула глубину не судит и не подгоняет…
    assert rez.status == 'ne_proshla' and 'прежнее правило' in rez.prichina, rez.prichina    # …но прежнее правило ставило брак по размеру → минимум «проверить человеком», не «годна» (a5 29.12)
    assert rez.chisla['gabarit_sm'][2] == pytest.approx(140.0, abs=0.6)                      # 0,7 × масштаб Ш и В (2): к карточке (100 см) не тянули


def test_net_dims_source_glubinu_ne_podgonyaem(tmp_path, stend):
    stend('диван', [200, 90, 100], dims_source=None)
    rez = _run(_tovar(tmp_path, (1.0, 0.45, 0.7)), tmp_path, vkl())
    assert rez.chisla['formula_razmerov']['glubina']['iz_tipa'] is True


def test_dlina_plus_21_proc_cheloveku(tmp_path, stend):
    """Ш модели вытянута против В: по средней мере +21 % у Ш и −17,4 % у В (q = 1,4641) — допуск 20 % пройден → «проверить человеком», поосевой растяжки нет."""
    stend('диван', [200, 90, 100])
    t = _tovar(tmp_path, (1.0, 0.45 * 1.4641, 0.5))
    rez = _run(t, tmp_path, vkl())
    assert rez.status == 'ne_proshla' and 'проверить человеком' in rez.prichina and 'допуск 20 %' in rez.prichina, rez.prichina
    assert 'брак' not in rez.prichina.lower() and 'rastyazhka_otkazana' in rez.chisla


def test_dlina_plus_19_proc_prohodit_s_pometkoj_glazom(tmp_path, stend):
    stend('диван', [200, 90, 100])
    q = 1.19 ** 2                                               # sqrt(q) = 1,19: у Ш +19 % от среднего судимых
    t = _tovar(tmp_path, (1.0, 0.45 * q, 0.5))
    rez = _run(t, tmp_path, vkl())
    assert 'допуск 20 %' not in rez.prichina and 'rastyazhka_otkazana' not in rez.chisla     # в допуске: растянули по карточке
    assert rez.chisla['razmery_polosa'] in ('glazom', 'godna')


def test_oba_rascheta_v_chislah_pasporta(tmp_path, stend):
    stend('диван', [200, 90, 100])
    rez = _run(_tovar(tmp_path, (1.0, 0.45 * 1.3, 0.5)), tmp_path, vkl(mera='ot_srednego'))
    ot = rez.chisla['formula_razmerov']['otkloneniya']
    assert ot['ot_srednego_pct'] and ot['ot_kartochki_pct'] and ot['ot_kartochki_para_pct'] == pytest.approx(30.0, abs=0.5)


# ── корпус: клин от своей глубины, равномерное сплющивание, габарит по глубине не судится ────────────────────────
def test_korpus_klin_ostayotsya_ot_svoej_glubiny(tmp_path, stend):
    """Шкаф с клином (верх вдвое мельче по глубине) — «проверить человеком: клин … при типичной … см этой модели»; прежний порог 0,75 сохранён."""
    stend('тумба', [200, 100, 50])
    rez = _run(_tovar(tmp_path, (1.0, 0.5, 0.25), klin=0.4), tmp_path, vkl())
    assert rez.status == 'ne_proshla' and 'клин' in rez.prichina and 'этой модели' in rez.prichina, rez.prichina
    assert 'проверить человеком' in rez.prichina and not rez.prichina.startswith('брак')
    assert FRZ.pravila()['sloj_glubina_min'] == 0.75


def test_korpus_ravnomerno_sploshchen_ne_klin(tmp_path, stend):
    """Тумба целиком мельче по глубине (все слои равны, клина нет), нужная растяжка > 40 %: клин молчит, ловит отдельная проверка."""
    stend('тумба', [200, 100, 50])
    rez = _run(_tovar(tmp_path, (1.0, 0.5, 0.1375)), tmp_path, vkl())
    assert rez.status == 'ne_proshla' and 'равномерно сплющен' in rez.prichina and 'проверить человеком' in rez.prichina, rez.prichina
    assert 'клин: глубина в слое' not in rez.prichina and not rez.prichina.startswith('брак')


def test_korpus_dopusk_gabarita_po_glubine_ne_sudit(tmp_path):
    """forma_razmery: глубина модели 0,55 от каталога — без формулы отказ по габариту глубины, с формулой (глубину не судим, сплющивания нет в вводе) — ок."""
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], float) * (2.0, 1.0, 0.275)
    f = np.asarray(FACES).reshape(-1, 3)
    bez = FRZ.proverit(v, f, [200, 100, 50], 'тумба')
    s_f = FRZ.proverit(v, f, [200, 100, 50], 'тумба', formula=vkl())
    assert bez['ok'] is False and any('глубина' in p for p in bez['prichina'].split(';'))
    assert s_f['ok'] is False and s_f['prichina'].startswith(FRZ.HUMAN_FORMA) and 'прежнее правило' in s_f['prichina']      # прежний брак формула в «годна» не переводит (a5 29.12)
    v2 = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], float) * (2.0, 1.0, 0.5)
    ok = FRZ.proverit(v2, f, [200, 100, 50], 'тумба', formula=vkl())
    assert ok['ok'] is True and not ok['prichina']                                                                       # прежнего брака нет — формула ничего не добавляет


# ── mesh_rovno_razmer.plan/apply и splyushch ─────────────────────────────────────────────────────────────────────
def test_plan_s_formuloj_ne_otkazyvaet_po_rastyazhke_glubiny(tmp_path):
    """Без формулы растяжка > предела — отказ; с формулой глубина — подгонка или своя (> 40 % — остаётся), судимые оси в порядке: отказа нет, масштаб глубины = средний судимых."""
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], float) * (2.0, 1.0, 0.05)
    M0, _sh0, rep0, why0 = RR.plan(v, [200, 100, 50], 'тумба', force_level=True, stretch_limit=0.75)
    assert M0 is None and 'растяжка' in why0
    M, _sh, rep, why = RR.plan(v, [200, 100, 50], 'тумба', force_level=True, stretch_limit=0.75, formula=vkl(), dims_source='scrape')
    assert M is not None and not why and rep['формула']['glubina']['podgonyat'] is False
    assert np.diag(M)[2] == pytest.approx(np.diag(M)[0], rel=1e-6)                              # глубина — тем же масштабом, что Ш и В (своя форма)
    M2, _s2, rep2, _w2 = RR.plan(v, [200, 100, 50], 'тумба', force_level=True, stretch_limit=0.75, formula=vkl(), dims_source='prior:1')
    assert rep2['формула']['glubina']['iz_tipa'] is True and M2 is not None


def test_splyushch_formula_glubinu_ne_flagit():
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], float) * (2.0, 1.0, 0.3)
    bez = SP.izmerit(v, [200, 100, 50], 'тумба')
    s_f = SP.izmerit(v, [200, 100, 50], 'тумба', formula=vkl(), dims_source='scrape')
    assert bez['status'] == 'ne_proshla' and 'splyushchivanie' in bez['prichina']
    assert s_f['status'] == 'ne_proshla' and 'до подгонки' in s_f['prichina'] and 'брак' not in s_f['prichina'].lower()        # глубина 0,3 → нужно +67 % > 40 %: человеку
    r_p = SP.izmerit(v, [200, 100, 50], 'тумба', formula=vkl(), dims_source='prior:2')                                      # глубина из среднего по типу: формула не жалуется и не подгоняет,
    assert r_p['status'] == 'ne_proshla' and 'прежнее правило' in r_p['prichina']                                          # но прежний брак «годна» не становится (a5 29.12)
    v2 = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], float) * (2.0, 1.0, 0.45)
    assert SP.izmerit(v2, [200, 100, 50], 'тумба', formula=vkl(), dims_source='scrape')['status'] == 'proshla'              # +11 % по глубине — подгоняется
    assert SP.izmerit(v2, [200, 100, 50], 'тумба')['status'] == 'proshla'                                                   # и прежней мерой (≤ 20 %) годна: формула не ужесточает


# ── правило a5 29.12 (Astra п.5, ADR-0578): формула никогда не переводит прежний размерный брак в «годна» ──────────
@pytest.mark.parametrize('p,staroe,ozhid', [('', True, 'glazom'), ('', False, ''), ('glazom', True, 'glazom'), ('glazom', False, 'glazom')])
def test_staroe_brak_minimum_tablica(p, staroe, ozhid):
    r, t = RO.staroe_brak_minimum(p, 'своя причина' if p else '', staroe, 'прежнее правило: тест')
    assert r == ozhid
    if staroe and not p:
        assert t.startswith(RO.HUMAN) and 'прежнее правило: тест' in t and 'брак:' not in t       # причина — размер, слово брак окончательным не звучит
    if p:
        assert t == 'своя причина'


def test_pravilo_zapisano_v_fajle_pravil():
    assert RO.pravila()['staroe_brak_minimum'] == 'chelovek' and RO.pravila()['vkl'] is False


def test_postavka_ne_menyaet_godnu_na_prezhnij_brak(tmp_path, stend):
    """Шаг «форма-постановка»: Ш и В в допуске, глубина −29 % подогнана; прежнее правило ставило брак по растяжке → полоса «glazom» (не «godna»), модель при этом поставлена и подогнана."""
    stend('диван', [200, 90, 100])
    rez = _run(_tovar(tmp_path, (1.0, 0.45, 0.7)), tmp_path, vkl())
    assert rez.chisla['staroe_pravilo']['zhel_pct'] and rez.chisla['razmery_polosa'] == 'glazom'
    assert os.path.isfile(rez.vyhod['glb_forma'])
    # то же без прежнего брака: глубина 0,45 вместо нужных 0,5 → оба правила согласны, «годна»
    ok = _run(_tovar(tmp_path, (1.0, 0.45, 0.45)), tmp_path, vkl())
    assert ok.status == 'proshla' and ok.chisla['razmery_polosa'] == 'godna', ok.prichina


def test_plan_otdaet_prezhnyuyu_rastyazhku(tmp_path):
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], float) * (2.0, 1.0, 0.7)
    M, shift, rep, why = RR.plan(v, [200, 100, 100], 'диван', formula=vkl(), dims_source='scrape')
    assert not why and rep['прежняя_растяжка_макс_%'] > 20 and 'формула' in rep               # прежнее правило здесь ставило бы брак: вызывающий его не теряет


# ── Z292-2б: круглая карточка → круглая модель в плане ──────────────────────────────────────────────────────────
@pytest.mark.parametrize('rol,sh,g,q,ozhid', [
    ('кашпо', 39, 39, 3.04, True),        # «два горшка» (Z268 №53): Г/Ш модели ×3 против карточки
    ('торшер', 29, 29, 0.50, True),
    ('кашпо', 39, 39, 1.39, False),       # внутри допуска ±40 %
    ('кашпо', 39, 39, 0.59, True),
    ('кашпо', 39, 39, 1.40, False),       # граница включительно
    ('диван', 90, 90, 3.0, False),        # не круглая роль
    ('кашпо', 39, 60, 3.0, False),        # карточка не круглая (Ш ≠ Г)
    ('кашпо', None, 39, 3.0, False),      # нет данных — молчим
    ('кашпо', 39, 39, 0, False),
])
def test_krugloe_vytyanuto(rol, sh, g, q, ozhid):
    t = RO.krugloe_vytyanuto(rol, sh, g, q, vkl())
    assert bool(t) is ozhid
    if ozhid:
        assert t.startswith(RO.HUMAN) and 'брак' not in t.replace('«брак»', '')


def test_krugloe_vyklyucheno_pravilom():
    assert RO.krugloe_vytyanuto('кашпо', 39, 39, 3.0, vkl(krugloe={**RO.pravila()['krugloe'], 'porog': None})) == ''
    assert RO.pravila()['krugloe']['porog'] == 0.40 and RO.pravila()['vkl'] is False


def test_postavka_krugloe_vytyanuto_idet_cheloveku(tmp_path, stend):
    """Сквозь шаг: кашпо Ш = Г = 40, высота 38; модель вытянута по глубине ×3 → Ш и В в допуске, но «проверить человеком: круглое…»; ровное круглое — годна."""
    stend('кашпо', [40, 38, 40], dims_source='prior:1 title:3')
    rez = _run(_tovar(tmp_path, (0.4, 0.38, 1.2)), tmp_path, vkl())
    assert rez.chisla['razmery_polosa'] == 'glazom' and 'круглое' in rez.prichina and rez.chisla['razmery_kruglogo']['q'] > 2.9, rez.prichina
    ok = _run(_tovar(tmp_path, (0.4, 0.38, 0.4)), tmp_path, vkl())
    assert ok.chisla['razmery_polosa'] == 'godna' and 'круглое' not in (ok.prichina or ''), ok.prichina
    stend('диван', [40, 38, 40])
    d = _run(_tovar(tmp_path, (0.4, 0.38, 1.2)), tmp_path, vkl())
    assert 'круглое' not in (d.prichina or '')                       # не круглая роль — проверка молчит


# ── конфиги: формула нигде не включена ──────────────────────────────────────────────────────────────────────────
def test_formula_nigde_ne_vklyuchena():
    assert RO.pravila()['vkl'] is False
    for f in ('shagi-k6.json', 'shagi-k6t.json', 'shagi-k2.json', 'shagi-k3.json', 'shagi-k4.json', 'shagi-k5.json'):
        with open(os.path.join(HERE, '..', f), encoding='utf-8') as fh:
            dop = json.load(fh).get('dop') or {}
        assert 'razmery_osi' not in json.dumps(dop.get('forma') or {}), f


# ── Z269: источник размеров (dims_source) во входе прогона ──────────────────────────────────────────────────────
def _db_istochnikov(sql):
    assert 'from products' in sql and "'112923:1'" in sql
    return [['112923:1', 'scrape'], ['112923:2', 'prior:3 prior:1'], ['112923:3', '']]


def test_istochnik_razmerov_iz_products():
    assert RI.istochnik_razmerov(['112923:1', '112923:2', '112923:3'], db=_db_istochnikov) == {'112923:1': 'scrape', '112923:2': 'prior:3 prior:1'}
    assert RI.istochnik_razmerov(['abc', 'x:y'], db=lambda s: pytest.fail('базу без верных номеров не трогаем')) == {}


def test_vhod_dopisyvaet_istochnik_tolko_pri_vklyuchennoj_formule():
    nomera = ['112923:1', '112923:2', '112923:3']
    vyklyuchena = {'kartochki': {'112923:1': {'name': 'диван'}}}
    assert VM.dopisat_istochnik(vyklyuchena, nomera, db=lambda s: pytest.fail('выключено — базу не читаем')) == 0
    assert vyklyuchena == {'kartochki': {'112923:1': {'name': 'диван'}}}                 # вход прогона прежний: отпечатки шагов не меняются
    vklyuchena = {'forma': {'razmery_osi': vkl()}, 'kartochki': {'112923:1': {'name': 'диван'}, '112923:2': {'dims_source': 'param:4'}}}
    assert VM.dopisat_istochnik(vklyuchena, nomera, db=_db_istochnikov) == 1
    k = vklyuchena['kartochki']
    assert k['112923:1'] == {'name': 'диван', 'dims_source': 'scrape'}
    assert k['112923:2']['dims_source'] == 'param:4'                                     # вписанное руками не затираем
    assert '112923:3' not in k                                                           # пустой источник — записи нет


def test_istochnik_iz_vhoda_dohodit_do_podgonki_glubiny():
    """Сквозь шаг: с dims_source из входа глубина подгоняется, из типа — нет (то, ради чего правка)."""
    dop = {'forma': {'razmery_osi': vkl()}, 'kartochki': {'112923:1': {}, '112923:2': {}}}
    VM.dopisat_istochnik(dop, ['112923:1', '112923:2'], db=_db_istochnikov)
    ro = RO.iz_nastroek(dop['forma'])
    assert RO.glubina_iz_tipa(dop['kartochki']['112923:1']['dims_source'], ro) is False
    assert RO.glubina_iz_tipa(dop['kartochki']['112923:2']['dims_source'], ro) is True
    assert RO.glubina_iz_tipa(None, ro) is True                                          # без вписанного источника — как раньше: не подгоняем


# ── Z322: в карточке нет Ш или В — «годна» формула не ставит (a5 29.12, итог Z310) ───────────────────────────────
@pytest.mark.parametrize('rol, card, ozhid', [
    ('ваза', [None, 30.0, 22.0], ['ширина']),
    ('ваза', [22.0, None, 22.0], ['высота']),
    ('диван', [200.0, 0, 90.0], ['высота']),
    ('диван', [None, None, 90.0], ['ширина', 'высота']),
    ('диван', [200.0, 90.0, None], []),                    # глубину не судим — её нет, не беда
    ('диван', [200.0, 90.0, 95.0], []),                    # все оси есть — как раньше
    ('подушка', [50.0, None, 50.0], []),                   # текстиль без высоты по природе (слово владельца TG 5048)
    ('подушка', [None, 8.0, 50.0], ['ширина']),            # а ширины нет и у подушки
    ('диван', None, []),                                   # карточки нет вовсе — шаг и так «не проверено»
])
def test_net_osi_tablica(rol, card, ozhid):
    assert RO.net_osi(card, rol, vkl()) == ozhid


def test_net_osi_pravila_klyuchi():
    assert RO.net_osi([50.0, None, 50.0], 'подушка', vkl(net_osi={'minimum': 'chelovek', 'tekstil_bez_vysoty': 'chelovek'})) == ['высота']
    assert RO.net_osi([None, 30.0, 22.0], 'ваза', vkl(net_osi={'minimum': 'net'})) == []              # minimum != chelovek — проверка не действует
    n = RO.pravila()['net_osi']
    assert n['minimum'] == 'chelovek' and n['tekstil_bez_vysoty'] == 'propustit'
    assert 'брак' not in RO.tekst_net_osi(['высота']).replace('«брак»', '') and RO.HUMAN in RO.tekst_net_osi(['высота'])


def test_postavka_net_osi_cheloveku(tmp_path, stend):
    """Сквозь шаг: у вазы в карточке нет ширины → формула «годна» не ставит, минимум «проверить человеком»; с полной карточкой — годна, ключа net_osi в числах нет."""
    stend('ваза', [None, 30.0, 22.0])
    rez = _run(_tovar(tmp_path, (0.22, 0.30, 0.22)), tmp_path, vkl())
    assert rez.chisla['net_osi'] == ['ширина'] and rez.chisla['razmery_polosa'] == 'glazom' and 'нет размера по оси «ширина»' in rez.prichina, rez.prichina
    assert rez.status == 'ne_proshla' and 'брак' not in rez.prichina.lower().replace('прежнее правило', '')
    stend('ваза', [22.0, 30.0, 22.0])
    ok = _run(_tovar(tmp_path, (0.22, 0.30, 0.22)), tmp_path, vkl())
    assert 'net_osi' not in ok.chisla and ok.chisla['razmery_polosa'] == 'godna', ok.prichina


def test_net_osi_vyklyucheno_formuloj(tmp_path, stend):
    """Формула выключена (файл правил) — карточка без ширины ничего не меняет: ни ключа, ни приговора."""
    stend('ваза', [None, 30.0, 22.0])
    rez = _run(_tovar(tmp_path, (0.22, 0.30, 0.22)), tmp_path)
    assert 'net_osi' not in rez.chisla and 'нет размера по оси' not in (rez.prichina or '')


def test_s_proverkami_ne_provereno_ne_godna():
    """Камин (Z291 B13): forma_check «не проверено: в карточке нет высоты габаритной» — шаг такую пометку «годна» не оставляет (в живой линии камин идёт «глазом»)."""
    p, t = FP.s_proverkami('godna', '', {'itog': 'ne_provereno', 'prichiny': [], 'ne_provereno': ['пропорции: в карточке нет высоты габаритной — не тянуть']})
    assert p == 'glazom' and 'нет высоты габаритной' in t
