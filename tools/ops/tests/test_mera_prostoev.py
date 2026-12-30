"""Z180-ochered-s9 (a12): мера «система работает» — окна, стоящие >10 мин без обоснованной причины; норма 0–2; ≥3 два обхода подряд — будить, ≥6 за обход — сразу.
Настоящая очередь (SQLite во временной папке); подставные — окна (строки обхода), время, ХОД, запись в ХОД. Живое состояние и ХОД не трогаются."""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import mera_prostoev as MP  # noqa: E402
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import svodka_prostoev as SP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
T0 = 1_800_000_000.0
NOCH = 300.0      # следующий обход


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    return tmp_path


def okno_s(n_okna, n='3', mins=12, mashina='algor', vid='prostoj'):
    return dict(mashina=mashina, okno=f'work:remlab-a{n_okna}', vid=vid, minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def zadachi(c, napr, *zs):
    for z in zs:
        Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}')
        c.execute('UPDATE zadachi SET sozd_t=? WHERE z=?', (int(T0 - 7200), z))
        c.execute('UPDATE sobytiya SET t=? WHERE z=?', (int(T0 - 7200), z))


def hm(teper, minut_nazad=0):
    t = O.minuta_londona(teper) - minut_nazad
    return f'{(t // 60) % 24:02d}:{t % 60:02d}'


def okna_i_mera(stroki, c, hod='', teper=T0, propusk=()):
    okna = SP.klassifikatsiya(stroki, [dict(r) for r in Q.spisok(c)], VED7, {}, hod, c, Q, teper, propusk)
    return okna, MP.mera_okon(stroki, okna, VED7, hod, teper, propusk)


# ───────────── что считается ─────────────
def test_pustaya_ocheredj_slabyj_adres_ustranimyj_schitayutsya(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    stroki = [okno_s(1, '3'), okno_s(4, '6'), dict(okno_s(9), napravlenie=None, vedN=None)]
    _o, m = okna_i_mera(stroki, c)
    assert m['n'] == 3 and m['vsego'] == 3
    pr = {x['kto']: x['prichina'] for x in m['spisok']}
    assert pr['a1'] == 'готовая задача ждёт' and pr['a4'] == 'пустая очередь'
    assert 'слабый адрес' in pr['a9'] or pr['a9'] in ('пустая очередь', 'слабый адрес (направление не определено)')      # направление окна как у выдачи (шапка/история/ХОД)


def test_porog_10_min_ne_vyshe(mir):
    c = Q.otkryt()
    _o, m = okna_i_mera([okno_s(1, mins=9), okno_s(3, mins=10), okno_s(4, mins=11)], c)
    assert [x['kto'] for x in m['spisok']] == ['a4']


def test_vedushchie_ne_schitayutsya_i_ne_v_znamenatele(mir):
    c = Q.otkryt()
    _o, m = okna_i_mera([okno_s(2), okno_s(5), okno_s(1)], c)      # a2 и a5 — окна ведущих (VED7)
    assert m['n'] == 1 and m['vsego'] == 1 and m['spisok'][0]['kto'] == 'a1'


def test_zanyato_zadachej_ocheredi_ne_schitaetsya_a_priemka_zadachej_tozhe(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z500-priemka')
    Q.vzyat(c, 'a8', napr=3)
    _o, m = okna_i_mera([okno_s(8), okno_s(1)], c)
    assert [x['kto'] for x in m['spisok']] == ['a1'] and m['iskl']['взята задача очереди (в т.ч. приёмка задачей)'] == 1


def test_priemka_podtverzhdena_stroka_vzyal_v_hod(mir):
    c = Q.otkryt()
    hod = f'{hm(T0, 8)} a12 №7 для a5: ВЗЯЛ приёмку Z1631 (a3) · срок 17:00\n'
    _o, m = okna_i_mera([okno_s(12), okno_s(1)], c, hod)
    assert [x['kto'] for x in m['spisok']] == ['a1'] and m['iskl']['приёмка подтверждена (ВЗЯЛ в ХОД)'] == 1
    # приёмка кончилась — окно снова в счёте
    hod2 = hod + f'{hm(T0, 3)} a12 №7 для a5: ПРИЁМКА Z1631 → READY TO MERGE · СДАЛ вердикт\n'
    assert 'a12' in [x['kto'] for x in okna_i_mera([okno_s(12)], c, hod2)[1]['spisok']]
    # чужая строка про приёмку не защищает чужое окно
    hod3 = f'{hm(T0, 8)} a9 №7 для a5: ВЗЯЛ приёмку Z1631\n'
    assert 'a12' in [x['kto'] for x in okna_i_mera([okno_s(12)], c, hod3)[1]['spisok']]


def test_ozhidanie_do_sroka_ne_schitaetsya(mir):
    c = Q.otkryt()
    hod = f'{hm(T0, 5)} a12 №7 для a5: ЖДУ слот Salad · до {hm(T0, -60)}\n'
    _o, m = okna_i_mera([okno_s(12), okno_s(1)], c, hod)
    assert [x['kto'] for x in m['spisok']] == ['a1'] and m['iskl']['ждёт до срока («ЖДУ … до ЧЧ:ММ»)'] == 1


def test_propushchennaya_mashina_limit_ne_schitaetsya(mir):
    c = Q.otkryt()
    stroki = [okno_s(1), okno_s(3, mashina='common'), okno_s(4, mashina='common')]
    _o, m = okna_i_mera(stroki, c, propusk={'common'})
    assert m['n'] == 1 and m['vsego'] == 1


def test_vydacha_v_hod_no_okno_vse_eshche_stoit_schitaetsya_kak_vydacha_bez_nachala(mir):
    c = Q.otkryt()
    hod = f'{hm(T0, 11)} ИИ-директор ВЫДАЧА a12 №7: Z518-s10\n'
    _o, m = okna_i_mera([okno_s(12, mins=14)], c, hod)
    assert m['n'] == 1 and m['spisok'][0]['prichina'] == 'выдача без начала работы'      # считаем ФАКТИЧЕСКОЕ начало работы, а не отправленную команду


def test_rabotayushchee_okno_ne_prostoj(mir):
    c = Q.otkryt()
    _o, m = okna_i_mera([okno_s(1, vid='rabotaet', mins=None), okno_s(3)], c)
    assert [x['kto'] for x in m['spisok']] == ['a3']


# ───────────── пороги и состояние ─────────────
def test_sem_okon_bez_prichiny_srazu(mir):
    c = Q.otkryt()
    stroki = [okno_s(i) for i in (1, 3, 4, 6, 8, 9, 10)]
    sost = {}
    okna = SP.klassifikatsiya(stroki, [], VED7, {}, '', c, Q, T0)
    m = MP.izmerit(stroki, okna, VED7, '', T0, sost)
    assert m['n'] == 7 and m['reshenie'] == 'srazu' and m['dir'] and 'СРАЗУ' in m['stroka']
    assert '≥6 окон за один обход' in m['dir'] and '7 из 7' in m['dir']
    assert sost['mp']['shest'] == 1 and sost['mp']['mx'] == 7


def test_tri_okna_odin_obhod_ne_budit_vtoroj_obhod_budit(mir):
    c = Q.otkryt()
    stroki = [okno_s(i) for i in (1, 3, 4)]
    sost = {}
    okna = SP.klassifikatsiya(stroki, [], VED7, {}, '', c, Q, T0)
    m1 = MP.izmerit(stroki, okna, VED7, '', T0, sost)
    assert m1['n'] == 3 and m1['reshenie'] is None and m1['dir'] is None
    m2 = MP.izmerit(stroki, okna, VED7, '', T0 + NOCH, sost)
    assert m2['reshenie'] == 'budit' and m2['dir'] and '≥3 окон два обхода подряд' in m2['dir']
    assert 'БУДИТЬ' in m2['stroka']


def test_norma_0_2_ne_budit_i_sbrasyvaet_podryad(mir):
    c = Q.otkryt()
    sost = {}
    tri = [okno_s(i) for i in (1, 3, 4)]
    dva = [okno_s(i) for i in (1, 3)]
    MP.izmerit(tri, SP.klassifikatsiya(tri, [], VED7, {}, '', c, Q, T0), VED7, '', T0, sost)
    m = MP.izmerit(dva, SP.klassifikatsiya(dva, [], VED7, {}, '', c, Q, T0 + NOCH), VED7, '', T0 + NOCH, sost)
    assert m['n'] == 2 and m['reshenie'] is None and 'норма' in m['stroka'] and sost['mp']['podryad'] == 0
    m = MP.izmerit(tri, SP.klassifikatsiya(tri, [], VED7, {}, '', c, Q, T0 + 2 * NOCH), VED7, '', T0 + 2 * NOCH, sost)
    assert m['reshenie'] is None      # три после нормы — снова первый обход, а не второй подряд
    assert MP.izmerit([], [], VED7, '', T0 + 3 * NOCH, sost)['n'] == 0


def test_povtornyj_vyzov_v_predelah_2_min_ne_dvoit_schetchiki(mir):
    c = Q.otkryt()
    stroki = [okno_s(i) for i in (1, 3, 4)]
    sost = {}
    okna = SP.klassifikatsiya(stroki, [], VED7, {}, '', c, Q, T0)
    MP.izmerit(stroki, okna, VED7, '', T0, sost)
    m = MP.izmerit(stroki, okna, VED7, '', T0 + 30, sost)
    assert m['reshenie'] is None and sost['mp']['zamerov'] == 1 and sost['mp']['podryad'] == 1


def test_sutochnyj_pokazatel_i_smena_dnya(mir):
    c = Q.otkryt()
    sost = {}
    for k, n in enumerate((0, 1, 4, 7)):
        stroki = [okno_s(i) for i in (1, 3, 4, 6, 8, 9, 10)][:n]
        MP.izmerit(stroki, SP.klassifikatsiya(stroki, [], VED7, {}, '', c, Q, T0 + k * NOCH), VED7, '', T0 + k * NOCH, sost)
    mp = sost['mp']
    assert (mp['zamerov'], mp['summa'], mp['mx'], mp['tri'], mp['shest']) == (4, 12, 7, 2, 1)
    assert 'среднее 3.0' in MP.stroka_sutok(mp) and 'максимум 7' in MP.stroka_sutok(mp)
    zavtra = T0 + 86400
    MP.izmerit([], [], VED7, '', zavtra, sost)
    assert sost['mp']['zamerov'] == 1 and sost['mp']['vchera']['zamerov'] == 4 and 'вчера' in MP.stroka_sutok(sost['mp'])


# ───────────── --suho и обход ─────────────
def test_suho_nichego_ne_pishet(mir):
    c = Q.otkryt()
    stroki = [okno_s(i) for i in (1, 3, 4, 6, 8, 9, 10)]
    okna = SP.klassifikatsiya(stroki, [], VED7, {}, '', c, Q, T0)
    sost = {'mp': MP.novoe(MP.den_londona(T0))}
    do = copy.deepcopy(sost)
    m = MP.izmerit(stroki, okna, VED7, '', T0, sost, suho=True)
    assert m['reshenie'] == 'srazu' and sost == do      # решение посчитано, состояние не тронуто
    pusto = {}
    MP.izmerit(stroki, okna, VED7, '', T0, pusto, suho=True)
    assert pusto == {}


def test_svodka_prostoev_nesyot_meru_i_suho_ne_pishet_sostoyanie(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    stroki = [okno_s(1), okno_s(4, '6')]
    sost = {}
    r = SP.svodka_prostoev(stroki, VED7, {}, '', None, sost, T0, suho=True, Q=Q, c=c)
    assert r['mera']['n'] == 2 and 'МЕРА «система работает»' in r['stroka'] and sost == {}
    r = SP.svodka_prostoev(stroki, VED7, {}, '', lambda *a: (0, ''), sost, T0, Q=Q, c=c)
    assert r['mera']['n'] == 2 and sost['mp']['zamerov'] == 1 and 'sp' in sost


def test_sboj_mery_ne_lomaet_zamer_prostoev(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')

    def boom(*a, **k):
        raise RuntimeError('мера упала')
    monkeypatch.setattr(MP, 'izmerit', boom)
    r = SP.svodka_prostoev([okno_s(1)], VED7, {}, '', None, {}, T0, suho=True, Q=Q, c=c)
    assert 'RuntimeError' in r['mera']['oshibka'] and r['stroka'].startswith('ПРОСТОИ по направлениям')


def test_dir_stroka_pishetsya_obhodom_ne_chashche_raza_v_30_min(mir):
    c = Q.otkryt()
    stroki = [okno_s(i) for i in (1, 3, 4, 6, 8, 9, 10)]
    m = MP.izmerit(stroki, SP.klassifikatsiya(stroki, [], VED7, {}, '', c, Q, T0), VED7, '', T0, {}, suho=True)
    zapisi = []
    sost = {}

    def zapusk(mashina, kom, vhod):
        zapisi.append(kom)
        return 0
    it = O.pisat_direktoru([('dir mera-prostoev', m['dir'])], zapusk, sost, T0, raz_min=O.MERA_DIR_RAZ_MIN)
    assert it[0][1] == 'записано в ХОД' and len(zapisi) == 1
    it = O.pisat_direktoru([('dir mera-prostoev', m['dir'])], zapusk, sost, T0 + 600, raz_min=O.MERA_DIR_RAZ_MIN)
    assert it[0][1] == 'недавно писали' and len(zapisi) == 1
    it = O.pisat_direktoru([('dir mera-prostoev', m['dir'])], zapusk, sost, T0 + 31 * 60, raz_min=O.MERA_DIR_RAZ_MIN)
    assert it[0][1] == 'записано в ХОД' and len(zapisi) == 2


def test_spisok_obrezan_i_stroka_chitaema(mir):
    c = Q.otkryt()
    stroki = [okno_s(i, mins=11 + i) for i in range(10, 25)]
    _o, m = okna_i_mera(stroki, c)
    s = MP.stroka_mery(m, MP.novoe(MP.den_londona(T0)), 'srazu')
    assert 'и ещё 3' in s and s.startswith('МЕРА «система работает»: 15 из 15')
