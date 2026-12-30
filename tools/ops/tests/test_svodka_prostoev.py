"""Z180-f3-svodka-prostoev (f3d, r14): простои по направлениям из очереди и замеров обхода, раз в час строка в ХОД; устранимый простой и пустая очередь — отдельно.
Настоящая очередь (SQLite во временной папке); подставные только окна (строки обхода), время и запись в ХОД (zapusk_vyvod). Живое состояние и ХОД не трогаются."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import svodka_prostoev as SP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
KONF = R.proverit_konfig({})
T0 = 1_800_000_000.0


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    return tmp_path


def okno_s(n_okna, n='3', mins=12, mashina='algor', vid='prostoj'):
    return dict(mashina=mashina, okno=f'work:remlab-a{n_okna}', vid=vid, minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def zadachi(c, napr, *zs, prioritet=5, gotova_t=None):
    """Готовые задачи; время «стали готовы» — T0 − 2 ч (чтобы возраст работы не ограничивал ожидание), если не задано иначе."""
    for z in zs:
        Q.dobavit(c, z, napr, kto='c2', prioritet=prioritet, tekst=f'задача {z}')
        t = int(T0 - 7200 if gotova_t is None else gotova_t)
        c.execute('UPDATE zadachi SET sozd_t=? WHERE z=?', (t, z))
        c.execute('UPDATE sobytiya SET t=? WHERE z=?', (t, z))


class Hod:
    def __init__(self, rc=0):
        self.calls, self.rc = [], rc

    def __call__(self, m, kom, vhod):
        self.calls.append((m, kom, vhod))
        return self.rc, ''


def klass(c, stroki, **kw):
    return SP.klassifikatsiya(stroki, [dict(r) for r in Q.spisok(c)], VED7, {}, '', c, Q, T0, **kw)


# ───────────── классификация окон ─────────────
def test_gotovaya_zadacha_i_svobodnoe_okno_ustranimyj_prostoj(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    o = klass(c, [okno_s(1)])
    assert [(x['klass'], x['napr']) for x in o] == [('ustranimyj', '3')]


def test_gotovyh_net_pustaya_ochered_otdelno(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    Q.vzyat(c, 'a8', napr=3)      # единственная готовая ушла другому окну
    o = klass(c, [okno_s(1)])
    assert [x['klass'] for x in o] == ['pusto']
    assert [x['klass'] for x in klass(Q.otkryt(str(mir / 'drugaya.sqlite')), [okno_s(1)])] == ['pusto']      # совсем пустая очередь — тоже «пусто»


def test_okno_s_vzyatoj_zadachej_zanyato_a_ne_prostoj(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    Q.vzyat(c, 'a1', napr=3)
    assert [x['klass'] for x in klass(c, [okno_s(1)])] == ['zanyato']


def test_okno_bez_napravleniya_otdelno(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    s = okno_s(1)
    s.pop('vedN')
    s.pop('napravlenie')
    assert [x['klass'] for x in klass(c, [s])] == ['bez_napr']


def test_ne_prostoj_vedushchij_i_propusk_ne_schitayutsya(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    ved_okno = dict(okno_s(2), okno='work:remlab-a2')      # окно ведущего №2 (algor work:remlab-a2)
    assert klass(c, [okno_s(1, vid='rabotaet'), ved_okno, okno_s(3, mashina='common')], propusk=('common',)) == []


# ───────────── счёт минут ─────────────
def test_zamer_dobavlyaet_minuty_ne_bolshe_potolka_i_raznesyon_po_klassam(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    okna = klass(c, [okno_s(1), okno_s(8, n='5')])
    sp = SP.novoe(T0)
    SP.zamer(sp, okna, T0 + 300)
    assert sp['ust'] == {'3': 5.0} and sp['pust'] == {'5': 5.0} and sp['zamerov'] == 1
    SP.zamer(sp, okna, T0 + 300 + 3 * 3600)      # обходы пропали на 3 часа — больше SP_DT_MAX_MIN не додумываем
    assert sp['ust']['3'] == 5.0 + SP.SP_DT_MAX_MIN and sp['pust']['5'] == 5.0 + SP.SP_DT_MAX_MIN


def test_zhdyot_do_schitaetsya_ot_pervogo_zamera_i_sbrasyvaetsya_kogda_okno_zanyato(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    okna = klass(c, [okno_s(1, mins=2)])
    sp = SP.novoe(T0)
    SP.zamer(sp, okna, T0)
    assert sp['mx']['3'] == 2.0      # окно свободно 2 мин, работа лежит давно — ждёт 2 мин уже в первом замере
    SP.zamer(sp, klass(c, [okno_s(1, mins=8)]), T0 + 360)
    assert sp['mx']['3'] == 8.0
    SP.zamer(sp, [], T0 + 420)      # окно занято — отсчёт ожидания заново
    assert sp['ozhid'] == {}
    SP.zamer(sp, klass(c, [okno_s(1, mins=1)]), T0 + 480)
    assert sp['mx']['3'] == 8.0 and sp['ozhid'] == {'algor work:remlab-a1': T0 + 480 - 60}


def test_stroka_hod_polya_i_cel_5_minut(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    zadachi(c, 3, 'Z900', prioritet=1)
    sp = SP.novoe(T0)
    SP.zamer(sp, klass(c, [okno_s(1, mins=1)]), T0)
    SP.zamer(sp, klass(c, [okno_s(1, mins=4)]), T0 + 240)
    tab = R.potrebnost([dict(r) for r in Q.spisok(c)], KONF)
    st = SP.stroka_hod(sp, tab, KONF)
    assert st.startswith('ПРОСТОИ по направлениям за 4 мин (замеров: 2')
    assert '№3 минимум 2 · работают 0 · приоритетных 1 · добавка +1 из 3 · простой 4 мин (устранимый 4, ждал до 5)' in st
    assert '№1 минимум 2 · работают 0 · приоритетных 0 · добавка +0 из 0 · простой 0 мин (устранимый 0) · очередь пуста' in st
    assert 'цель ≤5 мин достигнута' in st and 'без направления 0 мин' in st
    SP.zamer(sp, klass(c, [okno_s(1, mins=9)]), T0 + 400)
    assert '❗ цель ≤5 мин НЕ достигнута' in SP.stroka_hod(sp, tab, KONF)


def test_stroka_hod_ne_soderzhit_slov_kotorye_chitaet_vydacha(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    sp = SP.novoe(T0)
    SP.zamer(sp, klass(c, [okno_s(1)]), T0 + 300)
    st = SP.stroka_hod(sp, R.potrebnost([dict(r) for r in Q.spisok(c)], KONF), KONF)
    assert not re.search(r'ВЗЯЛ|ВЫДАЧА|СДАЛ|СДАН|ЖДУ|ГОТОВО', st.upper()) and not re.search(r'Z\d', st)      # иначе выдача примет её за «окно занято»


# ───────────── раз в час, ХОД, сбои ─────────────
def tick(c, sost, hod, t, stroki=None, **kw):
    return SP.svodka_prostoev(stroki if stroki is not None else [okno_s(1)], VED7, {}, '', hod, sost, t, Q=Q, c=c, konf=KONF, **kw)


def test_v_hod_raz_v_chas_i_schet_zanovo(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    sost, hod = {}, Hod()
    for k in range(0, 55, 5):
        r = tick(c, sost, hod, T0 + k * 60)
        assert not r['zapisano']
    assert not hod.calls and sost['sp']['zamerov'] == 11
    r = tick(c, sost, hod, T0 + 55 * 60)
    assert r['zapisano'] and len(hod.calls) == 1
    m, kom, vhod = hod.calls[0]
    assert m == 'pakardev' and kom == SP.HOD_ZAPIS_KOM and vhod.startswith('ПРОСТОИ по направлениям за 55 мин (замеров: 12')
    assert sost['sp']['t0'] == T0 + 55 * 60 and sost['sp']['zamerov'] == 0 and sost['sp']['ust'] == {}      # час записан — счёт заново
    tick(c, sost, hod, T0 + 60 * 60)
    assert len(hod.calls) == 1      # следующая строка — через час


def test_zapis_v_hod_ne_udalas_schetchiki_sohranyayutsya_i_povtor_v_sleduyushchem_obhode(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    sost, hod = {}, Hod(rc=1)
    tick(c, sost, hod, T0)
    r = tick(c, sost, hod, T0 + 56 * 60)
    assert not r['zapisano'] and 'запись в ХОД не удалась' in r['oshibka'] and sost['sp']['t0'] == T0
    hod.rc = 0
    r = tick(c, sost, hod, T0 + 61 * 60)
    assert r['zapisano'] and len(hod.calls) == 2


def test_zapis_v_hod_isklyuchenie_ne_lomaet_obhod(mir):
    c = Q.otkryt()
    sost = {}
    tick(c, sost, Hod(), T0)

    def plohoj(m, k, v):
        raise OSError('ssh упал')

    r = tick(c, sost, plohoj, T0 + 3600)
    assert not r['zapisano'] and 'OSError' in r['oshibka'] and sost['sp']['t0'] == T0


def test_suho_nichego_ne_pishet_i_ne_shlyot(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    sost, hod = {}, Hod()
    r = tick(c, sost, hod, T0 + 7200, suho=True)
    assert sost == {} and not hod.calls and not r['zapisano'] and r['stroka'].startswith('ПРОСТОИ') and r['okna'][0]['klass'] == 'ustranimyj'
    sost = {'sp': dict(SP.novoe(T0))}
    sp0 = repr(sost)
    tick(c, sost, hod, T0 + 7200, suho=True)
    assert repr(sost) == sp0 and not hod.calls      # состояние обхода не тронуто


def test_nuzhen_q_i_net_ocheredi_ne_router_tishina(mir):
    assert SP.svodka_prostoev([okno_s(1)], VED7, {}, '', Hod(), {}, T0, Q=None, c=None)['stroka'] is None


def test_porchenoe_sostoyanie_nachinaet_schyot_zanovo(mir):
    c = Q.otkryt()
    sost, hod = {'sp': {'chto-to': 1}}, Hod()
    r = tick(c, sost, hod, T0)
    assert not r['oshibka'] and sost['sp']['t0'] == T0 and sost['sp']['zamerov'] == 1


def test_obhoda_obertka_slovlyvaet_sboi_i_rabotaet_na_vremennoj_baze(mir, monkeypatch):
    Q.otkryt().close()      # сухая проба открывает очередь только на чтение — база должна уже быть
    r, osh = SP.svodka_prostoev_obhoda([okno_s(1)], VED7, {}, '', Hod(), {}, T0, suho=True)
    assert osh is None and r['stroka'].startswith('ПРОСТОИ')
    monkeypatch.setattr(SP, 'svodka_prostoev', lambda *a, **k: 1 / 0)
    assert SP.svodka_prostoev_obhoda([], VED7, {}, '', Hod(), {}, T0) == (None, 'ZeroDivisionError: division by zero')
    monkeypatch.setattr(O, 'modul_svodki', lambda: (_ for _ in ()).throw(ImportError('нет модуля')))
    assert O.svodka_obhoda([], VED7, {}, '', Hod(), {}, T0) == (None, 'ImportError: нет модуля')


def test_minuty_okna_ogranichivayut_shag_zamera(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    sp = SP.novoe(T0)
    SP.zamer(sp, klass(c, [okno_s(1, mins=1), okno_s(8, n='5', mins=2)]), T0 + 300)
    assert sp['ust'] == {'3': 1.0} and sp['pust'] == {'5': 2.0}      # шаг 5 мин, но окна свободны 1 и 2 мин (чужой глаз a16, правка 1)


def test_ozhidanie_ne_dlinnee_vozrasta_gotovoj_raboty(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', gotova_t=T0 - 7 * 60)      # готова 7 мин назад, окно свободно 40 мин — ждали только 7
    o = klass(c, [okno_s(1, mins=40)])[0]
    assert o['zhdet_min'] == 7.0
    sp = SP.novoe(T0)
    SP.zamer(sp, [o], T0)
    assert sp['mx']['3'] == 7.0
    c.execute('UPDATE zadachi SET sozd_t=?', (int(T0 - 3 * 3600),))
    c.execute('UPDATE sobytiya SET t=?', (int(T0 - 120),))      # старая задача, но её вернули/освободили 2 мин назад — готова заново
    assert klass(c, [okno_s(1, mins=40)])[0]['zhdet_min'] == 2.0
    c.execute('UPDATE sobytiya SET t=?', (int(T0 - 3 * 3600),))
    assert klass(c, [okno_s(1, mins=40)])[0]['zhdet_min'] == 40.0      # работа лежит давно — ждёт всё время, пока окно свободно


def test_ozhidanie_po_samoj_staroj_gotovoj_zadache_napravleniya(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', gotova_t=T0 - 3 * 60)
    zadachi(c, 3, 'Z501', gotova_t=T0 - 30 * 60)
    assert klass(c, [okno_s(1, mins=60)])[0]['zhdet_min'] == 30.0


def test_chasy_poshli_nazad_minuty_ne_uhodyat_v_minus(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    sp = SP.novoe(T0)
    SP.zamer(sp, klass(c, [okno_s(1)]), T0 - 600)
    assert sp['ust'].get('3', 0.0) == 0.0


def test_cel_rovno_5_minut_dostignuta_a_5_s_lishnim_net(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    tab = R.potrebnost([dict(r) for r in Q.spisok(c)], KONF)
    sp = SP.novoe(T0)
    SP.zamer(sp, klass(c, [okno_s(1, mins=1)]), T0)
    SP.zamer(sp, klass(c, [okno_s(1, mins=5)]), T0 + 240)      # свободно с T0−60 с → ждёт ровно 5 мин
    assert sp['mx']['3'] == 5.0 and 'цель ≤5 мин достигнута' in SP.stroka_hod(sp, tab, KONF)
    SP.zamer(sp, klass(c, [okno_s(1, mins=6)]), T0 + 301)
    assert 'НЕ достигнута' in SP.stroka_hod(sp, tab, KONF)


def test_bez_napravleniya_i_zanyatye_schitayutsya_otdelno_v_stroke(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    Q.vzyat(c, 'a8', napr=3)
    bez = dict(okno_s(1))
    bez.pop('vedN')
    bez.pop('napravlenie')
    okna = klass(c, [bez, okno_s(8)])
    assert sorted(o['klass'] for o in okna) == ['bez_napr', 'zanyato']
    sp = SP.novoe(T0)
    SP.zamer(sp, okna, T0 + 300)
    st = SP.stroka_hod(sp, R.potrebnost([dict(r) for r in Q.spisok(c)], KONF), KONF)
    assert 'без направления 5 мин' in st and 'заняты задачей (не простой) 5 мин' in st


def test_vozvrashchyonnaya_zadacha_tozhe_gotovaya_rabota(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    Q.vzyat(c, 'a8', napr=3)
    Q.sdat(c, 'Z500', 'a8', 'abc1234')
    Q.vernut(c, 'Z500', 'direktor', 'доработать')
    assert [r['sost'] for r in Q.spisok(c)] == ['vozvrashchena']
    assert [x['klass'] for x in klass(c, [okno_s(1)])] == ['ustranimyj']


def test_pechat_okon_pokazyvaet_klass_i_napravlenie(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    ln = SP.pechat_okon(klass(c, [okno_s(1)]))
    assert ln == ['  algor work:remlab-a1 · простой 12 мин · устранимый простой · №3']
