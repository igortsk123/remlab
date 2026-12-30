"""Z180-ochered-s10 (c6): вердикты приёмки ведущему пачкой и эскалации 10/20 мин. Настоящая очередь (SQLite во временной папке), настоящие priemka_zadachami / vzyat / sdat; живая очередь не трогается.
Состояние пинков (`sost`) — обычный словарь; «zapusk» — запись вызовов."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import priemka_verdikty as V  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402

T0 = 1_800_000_000
MIN = 60
VED = {'3': ('router', 'rab:v3'), '5': ('router', 'rab:v5')}


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setattr(PZ, 'PRIEMKA_VKL', str(tmp_path / 'priemka.txt'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def zhdet_verdikt(c, z, napr=3, kto='a5', t_verdikta=T0 + 20 * MIN, tekst='✔ PASS · SHA abc', t_sdachi=T0):
    """Z сдана в t_sdachi, обход создал приёмку, окно a6 сдало вердикт в t_verdikta — ведущий ещё не решил."""
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst='бриф', teper=t_sdachi - 3600)
    Q.vzyat_z(c, kto, z, teper=t_sdachi - 1800)
    Q.sdat(c, z, kto, 'SHA abc123', teper=t_sdachi)
    PZ.priemka_zadachami(c, Q, t_sdachi + 15 * MIN, vkl={'all'})
    imya = [r['z'] for r in c.execute("SELECT z FROM zadachi WHERE z GLOB ? ORDER BY id", (z + '-priemka*',))][-1]
    Q.vzyat_z(c, 'a6', imya, teper=t_sdachi + 16 * MIN)
    Q.sdat(c, imya, 'a6', tekst, teper=t_verdikta)
    return imya


class Zapusk:
    def __init__(self, rc=0):
        self.vyzovy, self.rc = [], rc

    def __call__(self, mashina, komanda, vhod):
        self.vyzovy.append((mashina, komanda))
        return self.rc


# ── что считается вердиктом ───────────────────────────────────────────────────
def test_verdikt_pass_i_changes_required_i_bez_slova(c):
    zhdet_verdikt(c, 'Z900', tekst='✔ PASS · всё чисто')
    zhdet_verdikt(c, 'Z901', tekst='CHANGES REQUIRED: нет теста')
    zhdet_verdikt(c, 'Z902', tekst='посмотрел, вроде нормально')
    vs = V.verdikty(c, Q, T0 + 30 * MIN)
    assert {v['z']: v['itog'] for v in vs} == {'Z900': 'PASS', 'Z901': 'CHANGES REQUIRED', 'Z902': '?'}
    assert all(v['napr'] == 3 for v in vs)


def test_vozrast_ot_sdachi_vserdikta(c):
    zhdet_verdikt(c, 'Z900', t_verdikta=T0 + 20 * MIN)
    assert V.verdikty(c, Q, T0 + 31 * MIN)[0]['min'] == 11


def test_prinyataya_i_vozvrashchennaya_ne_vserdikt(c):
    zhdet_verdikt(c, 'Z900')
    zhdet_verdikt(c, 'Z901')
    Q.prinyat(c, 'Z900', 'r13', teper=T0 + 22 * MIN)
    Q.vernut(c, 'Z901', 'r13', 'нет теста', teper=T0 + 22 * MIN)
    assert V.verdikty(c, Q, T0 + 30 * MIN) == []


def test_prezhnyaya_priemka_posle_vozvrata_i_novoj_sdachi_ne_vserdikt(c):
    zhdet_verdikt(c, 'Z900')
    Q.vernut(c, 'Z900', 'r13', 'правки', teper=T0 + 22 * MIN)
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 23 * MIN)
    Q.sdat(c, 'Z900', 'a5', 'SHA new', teper=T0 + 40 * MIN)
    assert V.verdikty(c, Q, T0 + 45 * MIN) == []      # старый вердикт — про прежнюю сдачу


def test_odna_zhdushchaya_na_Z_novejshaya(c):
    zhdet_verdikt(c, 'Z900', tekst='CHANGES REQUIRED: x')
    Q.vernut(c, 'Z900', 'r13', 'правки', teper=T0 + 22 * MIN)
    Q.vzyat_z(c, 'a5', 'Z900', teper=T0 + 23 * MIN)
    Q.sdat(c, 'Z900', 'a5', 'SHA new', teper=T0 + 40 * MIN)
    PZ.priemka_zadachami(c, Q, T0 + 56 * MIN, vkl={'all'})
    Q.vzyat_z(c, 'a7', 'Z900-priemka2', teper=T0 + 57 * MIN)
    Q.sdat(c, 'Z900-priemka2', 'a7', '✔ PASS', teper=T0 + 60 * MIN)
    vs = V.verdikty(c, Q, T0 + 65 * MIN)
    assert [(v['priemka'], v['itog']) for v in vs] == [('Z900-priemka2', 'PASS')]


def test_obychnaya_zadacha_s_pohozhim_imenem_ne_vserdikt(c):
    Q.dobavit(c, 'Z910', 3, kto='dir', prioritet=3, tekst='бриф', teper=T0)
    Q.dobavit(c, 'Z910-priemka', 3, kto='dir', prioritet=3, tekst='бриф', teper=T0)      # имя похоже, но автор события не «obhod»
    Q.vzyat_z(c, 'a5', 'Z910', teper=T0 + 60)
    Q.sdat(c, 'Z910', 'a5', 'x', teper=T0 + 120)
    Q.vzyat_z(c, 'a6', 'Z910-priemka', teper=T0 + 180)
    Q.sdat(c, 'Z910-priemka', 'a6', '✔ PASS', teper=T0 + 240)
    assert V.verdikty(c, Q, T0 + 20 * MIN) == []


def test_starshe_48_chasov_ne_shumim(c):
    zhdet_verdikt(c, 'Z900')
    assert V.verdikty(c, Q, T0 + 20 * MIN + 49 * 3600) == []


# ── чистое решение: пачка / служебная / директору ──────────────────────────────
def V_(z, napr, min_, itog='PASS', t=None):
    return dict(z=z, priemka=z + '-priemka', napr=napr, itog=itog, t=(t or T0), min=min_, kto='a6', nom=1)


def test_tri_verdikta_raznogo_vozrasta_odna_stroka_pachkoj():
    vs = [V_('Z1', 3, 1), V_('Z2', 3, 3, 'CHANGES REQUIRED'), V_('Z3', 3, 4)]
    rows = V.reshit(vs, {}, T0)
    assert [r['vid'] for r in rows] == ['pachka'] and rows[0]['napr'] == 3
    t = rows[0]['tekst']
    assert 'Z1 PASS 1 мин' in t and 'Z2 CHANGES REQUIRED 3 мин' in t and 'Z3 PASS 4 мин' in t and '3 вердикта' in t


def test_pachka_ne_chashche_raza_v_5_minut():
    vs = [V_('Z1', 3, 1)]
    assert V.reshit(vs, {'verd pachka 3': T0 - 4 * MIN}, T0) == []
    assert [r['vid'] for r in V.reshit(vs, {'verd pachka 3': T0 - 5 * MIN}, T0)] == ['pachka']


def test_pachka_po_odnoj_na_napravlenie():
    vs = [V_('Z1', 3, 1), V_('Z2', 5, 2), V_('Z3', 5, 3)]
    rows = V.reshit(vs, {}, T0)
    assert sorted((r['napr'], r['vid']) for r in rows) == [(3, 'pachka'), (5, 'pachka')]


def test_vserdikt_11_minut_odna_sluzhebnaya_bez_dublej():
    vs = [V_('Z1', 3, 11)]
    rows = V.reshit(vs, {}, T0)
    assert [r['vid'] for r in rows] == ['sluzhebnaya'] and 'прими 1 вердикт' in rows[0]['tekst']
    sost = {k: T0 for k in rows[0]['kl']}
    sost['verd pachka 3'] = T0
    assert V.reshit(vs, sost, T0 + 4 * MIN) == []      # служебная уже была и пачка этого круга отмечена; повтор пачкой — не раньше чем через 5 минут


def test_pachka_prodolzhaetsya_posle_sluzhebnoj_cherez_5_minut():
    vs = [V_('Z1', 3, 11)]
    rows = V.reshit(vs, {}, T0)
    sost = {k: T0 for k in rows[0]['kl']}
    sost['verd pachka 3'] = T0
    assert [r['vid'] for r in V.reshit(vs, sost, T0 + 5 * MIN)] == ['pachka']


def test_novyj_staryj_vserdikt_novaya_sluzhebnaya_tolko_o_nem():
    vs = [V_('Z1', 3, 11, t=T0), V_('Z2', 3, 12, t=T0 + 1)]
    sost = {V._kl_sluzh(vs[0]): T0}
    rows = V.reshit(vs, sost, T0)
    assert [(r['vid'], r['zs']) for r in rows] == [('sluzhebnaya', ['Z2'])]


def test_vserdikt_21_minuta_stroka_direktoru():
    vs = [V_('Z1', 3, 21)]
    rows = V.reshit(vs, {V._kl_sluzh(vs[0]): T0, 'verd pachka 3': T0}, T0)
    assert [r['vid'] for r in rows] == ['direktoru']
    assert rows[0]['tekst'].startswith('❗ №3:') and 'Z1' in rows[0]['tekst'] and rows[0]['kl'] == 'verd-dir 3'


def test_do_20_minut_direktoru_ne_pishem():
    assert all(r['vid'] != 'direktoru' for r in V.reshit([V_('Z1', 3, 19)], {}, T0))
    assert any(r['vid'] == 'direktoru' for r in V.reshit([V_('Z1', 3, 20)], {}, T0))


def test_perechen_bolshe_vosmi_svertyvaetsya():
    vs = [V_(f'Z{i}', 3, 1) for i in range(12)]
    t = V.reshit(vs, {}, T0)[0]['tekst']
    assert 'и ещё 4' in t and 'Z7 ' in t and 'Z8 ' not in t


@pytest.mark.parametrize('n,slovo', [(1, 'вердикт'), (2, 'вердикта'), (5, 'вердиктов'), (11, 'вердиктов'), (21, 'вердикт'), (12, 'вердиктов')])
def test_slovo(n, slovo):
    assert V._slovo(n) == slovo


def test_schetchik():
    vs = [V_('Z1', 3, 1), V_('Z2', 3, 10), V_('Z3', 3, 25)]
    assert V.schetchik(vs) == (3, 2, 1)
    assert V.stroka_schetchika(vs) == 'вердикты приёмки ждут: 3 (старше 10 мин: 2, старше 20 мин: 1)'


# ── отправка ──────────────────────────────────────────────────────────────────
def test_otpravka_pachki_vedushchemu_i_otmetka():
    z, sost = Zapusk(), {}
    out = V.verdikty_kruga([V_('Z1', 3, 2)], VED, z, sost, T0)
    assert [(r['vid'], r['itog']) for r in out] == [('pachka', 'отправлено ведущему')]
    assert len(z.vyzovy) == 1 and z.vyzovy[0][0] == 'router' and 'rab:v3' in z.vyzovy[0][1]
    assert sost['verd pachka 3'] == T0
    z2 = Zapusk()
    assert V.verdikty_kruga([V_('Z1', 3, 3)], VED, z2, sost, T0 + MIN) == [] and z2.vyzovy == []      # раньше 5 минут — не повторяем


def test_ne_doshlo_otmetki_net_i_povtor_v_sleduyushchem_kruge():
    z, sost = Zapusk(rc=7), {}
    out = V.verdikty_kruga([V_('Z1', 3, 11)], VED, z, sost, T0)
    assert out[0]['itog'] == 'не дошло (код 7)' and sost == {}
    z2 = Zapusk()
    out2 = V.verdikty_kruga([V_('Z1', 3, 12)], VED, z2, sost, T0 + MIN)
    assert out2[0]['vid'] == 'sluzhebnaya' and out2[0]['itog'] == 'отправлено ведущему' and len(z2.vyzovy) == 1


def test_sluzhebnaya_zamenyaet_pachku_v_etom_kruge():
    z, sost = Zapusk(), {}
    out = V.verdikty_kruga([V_('Z1', 3, 11)], VED, z, sost, T0)
    assert [r['vid'] for r in out] == ['sluzhebnaya'] and len(z.vyzovy) == 1 and sost['verd pachka 3'] == T0


def test_vedushchij_ne_opredelen():
    z, sost = Zapusk(), {}
    out = V.verdikty_kruga([V_('Z1', 4, 2)], VED, z, sost, T0)      # у №4 нет ведущего в списке
    assert out[0]['itog'] == 'ведущий не определён' and z.vyzovy == [] and sost == {}


def test_direktoru_odin_raz_v_polchasa_cherez_pisat_direktoru():
    z, sost = Zapusk(), {}
    vs = [V_('Z1', 3, 21)]
    o1 = V.verdikty_kruga(vs, VED, z, sost, T0)
    hod = [x for x in z.vyzovy if 'pakardev' == x[0]]
    assert any(r['vid'] == 'direktoru' and r['itog'] == 'записано в ХОД' for r in o1) and len(hod) == 1 and 'ИИ-директор ❗ №3' in hod[0][1]
    z2 = Zapusk()
    vs2 = [V_('Z1', 3, 25)]
    o2 = V.verdikty_kruga(vs2, VED, z2, sost, T0 + 5 * MIN)
    assert [r['itog'] for r in o2 if r['vid'] == 'direktoru'] == ['недавно писали'] and not [x for x in z2.vyzovy if x[0] == 'pakardev']
    z3 = Zapusk()
    o3 = V.verdikty_kruga(vs2, VED, z3, sost, T0 + 31 * MIN)
    assert any(r['vid'] == 'direktoru' and r['itog'] == 'записано в ХОД' for r in o3)


def test_direktoru_idet_dazhe_kogda_vedushchego_net():
    z, sost = Zapusk(), {}
    out = V.verdikty_kruga([V_('Z1', 4, 25)], VED, z, sost, T0)
    assert any(r['vid'] == 'direktoru' for r in out) and any(x[0] == 'pakardev' for x in z.vyzovy)


def test_suho_nichego_ne_shlet_i_ne_otmechaet():
    z, sost = Zapusk(), {}
    out = V.verdikty_kruga([V_('Z1', 3, 11), V_('Z2', 3, 25), V_('Z3', 5, 2)], VED, z, sost, T0, suho=True)
    assert z.vyzovy == [] and sost == {} and len(out) >= 3 and all(r['itog'].startswith('сухо') for r in out)


# ── обёртка обхода и неприкосновенность очереди ────────────────────────────────
def snimok(c):
    return ([tuple(r) for r in c.execute('SELECT * FROM zadachi ORDER BY id')], [tuple(r) for r in c.execute('SELECT * FROM sobytiya ORDER BY id')])


def test_obhoda_ochered_ne_menyaetsya(c):
    zhdet_verdikt(c, 'Z900')
    do = snimok(c)
    z, sost = Zapusk(), {}
    rows, schet, osh = V.verdikty_obhoda(VED, z, sost, T0 + 40 * MIN)
    assert osh is None and rows and 'ждут: 1' in schet
    assert snimok(Q.otkryt()) == do      # ни prinyat, ни vernut, ни добавлений


def test_obhoda_suho_ochered_i_sostoyanie_ne_menyayutsya(c):
    zhdet_verdikt(c, 'Z900')
    do = snimok(c)
    z, sost = Zapusk(), {}
    rows, schet, osh = V.verdikty_obhoda(VED, z, sost, T0 + 40 * MIN, suho=True)
    assert osh is None and z.vyzovy == [] and sost == {} and snimok(Q.otkryt()) == do


def test_sboj_chteniya_ne_valit_obhod(monkeypatch):
    def vzryv(*a, **k):
        raise RuntimeError('база недоступна')
    monkeypatch.setattr(Q, 'otkryt_chtenie', vzryv)
    rows, schet, osh = V.verdikty_obhoda(VED, Zapusk(), {}, T0)
    assert rows == [] and schet is None and 'RuntimeError' in osh


def test_ochered_nedostupna_na_etoj_mashine(monkeypatch):
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert V.verdikty_obhoda(VED, Zapusk(), {}, T0) == ([], None, None)


def test_net_vserdiktov_schetchik_nol(c):
    rows, schet, osh = V.verdikty_obhoda(VED, Zapusk(), {}, T0)
    assert rows == [] and osh is None and schet == 'вердикты приёмки ждут: 0 (старше 10 мин: 0, старше 20 мин: 0)'


def test_dve_zhdushchie_priemki_odnoj_Z_beretsya_novejshaya(c):
    """Обычным путём такого не бывает (новая приёмка — только после новой сдачи), но вручную поставленная вторая не должна давать два вердикта на одну Z."""
    zhdet_verdikt(c, 'Z920', tekst='CHANGES REQUIRED: x')
    Q.dobavit(c, 'Z920-priemka2', 3, kto=PZ.KTO, prioritet=3, tekst='[приёмка] Z920', teper=T0 + 21 * MIN)
    Q.vzyat_z(c, 'a7', 'Z920-priemka2', teper=T0 + 22 * MIN)
    Q.sdat(c, 'Z920-priemka2', 'a7', '✔ PASS', teper=T0 + 25 * MIN)
    vs = V.verdikty(c, Q, T0 + 30 * MIN)
    assert [(v['priemka'], v['itog']) for v in vs] == [('Z920-priemka2', 'PASS')]


def test_modul_podklyuchen_k_obhodu():
    assert O.modul_verdiktov() is V
    istochnik = open(os.path.join(os.path.dirname(O.__file__), 'obhod_rabochie.py'), encoding='utf-8').read()
    assert istochnik.count('modul_verdiktov().verdikty_obhoda(') == 2      # основной круг и проба --vydacha-suho
    assert 'verdikty_obhoda(ved, zapusk, sost, teper)' in istochnik and 'suho=True)' in istochnik.split('modul_verdiktov().verdikty_obhoda(ved, None, {}, teper,')[1].split('\n')[0]
