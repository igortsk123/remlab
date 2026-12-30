"""Z180-f3-pul-okon (f3a/f3b, a16): общий пул окон — потребность и распределение --suho (tools/direktor/raspredelenie_okon.py).
Потребность (минимум/добавки/части), 7 направлений, приоритет 1/2/3–5 и слоты, чужое окно, две машины, нехватка окон, недоступная машина, конфиг fail-closed,
перезапуск (идемпотентность), гонка захвата задачи, --suho ничего не пишет."""
import json
import os
import sqlite3
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402

yaml = pytest.importorskip('yaml')

KONF = R.proverit_konfig({})
LIMITY = 'm1       10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\nm2       10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 1 ГБ\n'
RES = R.razobrat_limity(LIMITY)


def Z(z, n, prior=5, sost='gotova', kto=None, id_=None, t=0):
    return dict(z=z, napr=n, prioritet=prior, sost=sost, ispolnitel=kto, id=id_ or abs(hash(z)) % 100000, sozd_t=t)


def okno(i, n=None, m='m1', vid='prostoj', mins=30):
    return dict(mashina=m, okno=f'work:remlab-a{i}', vid=vid, minuty=mins, napravlenie=n)


def zadachi_po(*, na_napr=2, napr=range(1, 8), prior=5):
    return [Z(f'Z{n}{i}', n, prior=prior, id_=n * 10 + i, t=n * 10 + i) for n in napr for i in range(na_napr)]


def raspr(zadachi, okna, **kw):
    return R.raspredelit(zadachi, okna, kw.pop('ved', {}), kw.pop('res', RES), kw.pop('konf', KONF), **kw)


# ── f3a: потребность ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_obychnoe_napravlenie_minimum_dva_pri_dvuh_gotovyh():
    t = R.potrebnost(zadachi_po(na_napr=3, napr=[4]), KONF)['4']
    assert (t['minimum'], t['chasti'], t['dobavka'], t['potrebnost'], t['nuzhno_min']) == (2, 3, 0, 2, 2)


def test_odna_nedelimaya_zadacha_potrebnost_odin_ne_dva():
    t = R.potrebnost([Z('Z1', 3)], KONF)['3']
    assert t['potrebnost'] == 1 and t['nuzhno_min'] == 1


def test_net_raboty_potrebnost_nol():
    assert R.potrebnost([], KONF)['5']['potrebnost'] == 0


@pytest.mark.parametrize('prior,dob', [(1, 3), (2, 2), (3, 0), (4, 0), (5, 0), (9, 0)])
def test_dobavka_po_prioritetu(prior, dob):
    zs = [Z('ZP', 6, prior=prior, id_=1)] + [Z(f'Zn{i}', 6, id_=10 + i) for i in range(5)]
    t = R.potrebnost(zs, KONF)['6']
    assert t['dobavka_max'] == dob and t['potrebnost'] == 2 + dob


def test_prioritetnaya_odna_chast_dobavka_ne_rabotaet_cap_chastyami():
    t = R.potrebnost([Z('ZP', 1, prior=1)], KONF)['1']
    assert t['dobavka_max'] == 3 and t['potrebnost'] == 1 and t['dobavka'] == 0


def test_prioritetnaya_tri_slota_tri_okna_dobavka_odin_raz():
    zs = [Z('ZP', 1, 1, id_=1), Z('ZP.2', 1, 1, id_=2), Z('ZP.3', 1, 1, id_=3)]
    t = R.potrebnost(zs, KONF)['1']
    assert t['dobavka_max'] == 3 and len(t['prioritetnye']) == 1 and t['potrebnost'] == 3


def test_prioritet_1_i_2_dve_zadachi_dobavki_skladyvayutsya():
    zs = [Z('A', 2, 1, id_=1), Z('B', 2, 2, id_=2)] + [Z(f'x{i}', 2, id_=10 + i) for i in range(8)]
    assert R.potrebnost(zs, KONF)['2']['potrebnost'] == 2 + 3 + 2


def test_vzyatye_schitayutsya_chastyami_i_rabotayuschimi():
    zs = [Z('A', 1, 5, 'vzyata', 'a9', 1), Z('B', 1, 5, id_=2), Z('C', 1, 5, id_=3)]
    t = R.potrebnost(zs, KONF)['1']
    assert t['vzyato'] == 1 and t['nuzhno_min'] == 1 and t['potrebnost'] == 2


def test_na_priemke_i_prinyata_ne_chasti():
    zs = [Z('A', 1, 5, 'na_priemke', 'a9', 1), Z('B', 1, 5, 'prinyata', 'a9', 2)]
    assert R.potrebnost(zs, KONF)['1']['chasti'] == 0


def test_iskljuchenie_po_napravleniyu():
    k = R.proverit_konfig({'iskljucheniya': {3: 1}})
    assert R.potrebnost(zadachi_po(na_napr=3, napr=[3, 4]), k)['3']['potrebnost'] == 1
    assert R.potrebnost(zadachi_po(na_napr=3, napr=[3, 4]), k)['4']['potrebnost'] == 2


def test_zadacha_bez_napravleniya_ne_vydaetsya():
    zs = [Z('Zx', None, id_=1), Z('Zy', 9, id_=2), Z('Zok', 2, id_=3)]
    r = raspr(zs, [okno(1), okno(2)])
    assert sorted(r['bez_napravleniya']) == ['Zx', 'Zy']
    assert [a['z'] for a in r['naznacheniya']] == ['Zok']


# ── f3b: распределение ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_sem_napravlenij_semi_okon_po_odnomu_kazhdomu_a_ne_po_dva_odnomu():
    zs = zadachi_po(na_napr=2)
    okna = [okno(i) for i in range(1, 8)]
    r = raspr(zs, okna)
    assert sorted(a['napr'] for a in r['naznacheniya']) == list('1234567')
    assert len({a['okno'] for a in r['naznacheniya']}) == 7


def test_chetyrnadcat_okon_semi_napravleniyam_po_dva():
    r = raspr(zadachi_po(na_napr=2), [okno(i) for i in range(1, 15)])
    sch = {}
    for a in r['naznacheniya']:
        sch[a['napr']] = sch.get(a['napr'], 0) + 1
    assert sch == {n: 2 for n in '1234567'}
    assert all(t['nehvataet'] == 0 for t in r['tablica'].values())


def test_nehvatka_okon_snachala_po_odnomu_potom_vtorye_po_srochnosti():
    zs = zadachi_po(na_napr=2, napr=[1, 2, 3])
    zs.append(Z('Zsrochno', 3, prior=1, id_=900, t=1))
    r = raspr(zs, [okno(i) for i in range(1, 5)])      # 4 окна, 3 направления: 3 первых + одно вторым срочному (№3, prioritet 1)
    sch = {}
    for a in r['naznacheniya']:
        sch[a['napr']] = sch.get(a['napr'], 0) + 1
    assert sch == {'1': 1, '2': 1, '3': 2}
    assert r['tablica']['1']['nehvataet'] == 1 and r['tablica']['2']['nehvataet'] == 1


def test_s_odnim_oknom_ono_idet_napravleniyu_bez_okon_a_ne_vtoroe_tomu_kto_uzhe_rabotaet():
    zs = [Z('A1', 1, 5, 'vzyata', 'a9', 1), Z('A2', 1, 5, id_=2), Z('B1', 2, 5, id_=3)]
    r = raspr(zs, [okno(1)])
    assert [a['napr'] for a in r['naznacheniya']] == ['2']


def test_dobavka_prioriteta_2_rezhetsya_pervoj():
    zs = [Z('P1', 1, 1, id_=1), Z('P2', 2, 2, id_=2)] + [Z(f'a{i}', 1, id_=10 + i) for i in range(4)] + [Z(f'b{i}', 2, id_=20 + i) for i in range(4)]
    okna = [okno(i) for i in range(1, 6)]      # 5 окон: минимумы 2+2, одна добавка — приоритету 1 (направление 1)
    r = raspr(zs, okna)
    dob = [a for a in r['naznacheniya'] if a['raund'] == 2]
    assert len(dob) == 1 and dob[0]['napr'] == '1'
    assert r['tablica']['2']['nehvataet'] >= 1


def dva_napr(p1, p2):
    """Направление 1: взято 2 (минимум закрыт) + приоритетная P1 (prioritet p1) + 3 обычных готовых; направление 2 — то же с P2 (prioritet p2). Нужны только добавки: +3/+2."""
    zs = [Z('V11', 1, 5, 'vzyata', 'x1', 101), Z('V12', 1, 5, 'vzyata', 'x2', 102), Z('P1', 1, p1, id_=1)] + [Z(f'a{i}', 1, id_=10 + i) for i in range(3)]
    zs += [Z('V21', 2, 5, 'vzyata', 'x3', 103), Z('V22', 2, 5, 'vzyata', 'x4', 104), Z('P2', 2, p2, id_=2)] + [Z(f'b{i}', 2, id_=20 + i) for i in range(3)]
    return zs


def po_napr(r):
    sch = {}
    for a in r['naznacheniya']:
        sch[a['napr']] = sch.get(a['napr'], 0) + 1
    return sch


# чужой глаз c7 (Z180-f3-pul-okon): добавка приоритета выдаётся ПОЛНОСТЬЮ (+3/+2), а не одним окном; «не хватает» — только когда окна кончились

def test_odna_prioritetnaya_pri_vosmi_oknah_pyat_naznachenij_prosby_net():
    zs = [Z('P1', 3, 1, id_=1)] + [Z(f'a{i}', 3, id_=10 + i) for i in range(5)]      # направление 3: 6 готовых, одна приоритета 1
    r = raspr(zs, [okno(i) for i in range(1, 9)])
    assert len(r['naznacheniya']) == 5 and sum(1 for a in r['naznacheniya'] if a['raund'] == 2) == 3 and r['prosba'] == []
    assert r['tablica']['3']['nehvataet'] == 0 and len(r['svobodno_ostalos']) == 3


def test_prioritet_2_dobavka_dva():
    zs = [Z('P2', 3, 2, id_=1)] + [Z(f'a{i}', 3, id_=10 + i) for i in range(5)]
    r = raspr(zs, [okno(i) for i in range(1, 9)])
    assert len(r['naznacheniya']) == 4 and sum(1 for a in r['naznacheniya'] if a['raund'] == 2) == 2 and r['prosba'] == []


def test_prosba_tolko_kogda_okna_konchilis_i_ravna_nedodannomu():
    zs = [Z('P1', 3, 1, id_=1)] + [Z(f'a{i}', 3, id_=10 + i) for i in range(5)]      # положено 5, окон 3
    r = raspr(zs, [okno(i) for i in range(1, 4)])
    assert len(r['naznacheniya']) == 3 and r['prosba'] == [('3', 2)] and not r['svobodno_ostalos']


def test_dve_prioritetnye_v_odnom_napravlenii_delyat_okna_po_srochnosti():
    zs = [Z('PA', 4, 1, id_=1, t=1), Z('PB', 4, 1, id_=2, t=2)] + [Z(f'a{i}', 4, id_=10 + i) for i in range(6)]      # минимум 2 + 3 + 3 = 8 частей
    r = raspr(zs, [okno(i) for i in range(1, 6)])      # окон 5: минимум 2 и три добавки; PA (срочнее по базовой Z) идёт первой в каждом проходе
    assert len(r['naznacheniya']) == 5 and [a['raund'] for a in r['naznacheniya']] == [1, 1, 2, 2, 2] and r['prosba'] == [('4', 3)]
    r = raspr(zs, [okno(i) for i in range(1, 12)])      # окон с запасом: потребность 8 закрыта полностью, просьбы нет
    assert len(r['naznacheniya']) == 8 and r['prosba'] == []


def test_prioritety_raznye_v_odnom_napravlenii_dobavki_skladyvayutsya_do_semi():
    zs = [Z('PA', 4, 1, id_=1), Z('PB', 4, 2, id_=2)] + [Z(f'a{i}', 4, id_=10 + i) for i in range(6)]
    r = raspr(zs, [okno(i) for i in range(1, 12)])
    assert len(r['naznacheniya']) == 7 and r['prosba'] == []


@pytest.mark.parametrize('okon,ozhid,prosba', [
    (6, {'1': 3, '2': 2}, []),                       # окон хватает на обе добавки
    (5, {'1': 3, '2': 2}, []),
    (4, {'1': 3, '2': 1}, [('2', 1)]),               # сперва режется добавка приоритета 2 (по одному окну), приоритет 1 цел
    (3, {'1': 3}, [('2', 2)]),                       # приоритета 2 нет вовсе, приоритет 1 цел
    (2, {'1': 2}, [('1', 1), ('2', 2)]),             # теперь режется и приоритет 1
    (0, {}, [('1', 3), ('2', 2)]),
])
def test_tri_okna_na_dva_napravleniya_snachala_rezhetsya_dobavka_prioriteta_2_potom_1(okon, ozhid, prosba):
    r = raspr(dva_napr(1, 2), [okno(i) for i in range(1, okon + 1)])
    assert po_napr(r) == ozhid and r['prosba'] == prosba


def test_odinakovyj_prioritet_v_raznyh_napravleniyah_delyat_porovnu():
    r = raspr(dva_napr(1, 1), [okno(i) for i in range(1, 5)])      # 4 окна: добавка 3 + 3 по одному за проход
    assert po_napr(r) == {'1': 2, '2': 2} and r['prosba'] == [('1', 1), ('2', 1)]


def test_prioritetnaya_zadacha_ne_beryot_bolshe_svoej_dobavki_chuzhomu_prioritetu_2_ostayutsya_okna():
    # направление 1: A (приоритет 1, +3) и B (приоритет 2, +2) — вместе добавка 5; направление 2: D (приоритет 2, +2). Окон 5: A берёт свои 3, дальше B и D по очереди
    zs = [Z('V11', 1, 5, 'vzyata', 'x1', 101), Z('V12', 1, 5, 'vzyata', 'x2', 102), Z('A', 1, 1, id_=1), Z('B', 1, 2, id_=2)] + [Z(f'a{i}', 1, id_=10 + i) for i in range(3)]
    zs += [Z('V21', 2, 5, 'vzyata', 'x3', 103), Z('V22', 2, 5, 'vzyata', 'x4', 104), Z('D', 2, 2, id_=3)] + [Z(f'b{i}', 2, id_=20 + i) for i in range(3)]
    r = raspr(zs, [okno(i) for i in range(1, 6)])
    assert po_napr(r) == {'1': 4, '2': 1}


def test_odinakovyj_prioritet_srochnee_po_imeni_bazovoj_zadachi():
    zs = [Z('V1', 4, 5, 'vzyata', 'x1', 101), Z('V2', 4, 5, 'vzyata', 'x2', 102), Z('ZB', 4, 1, id_=1), Z('a', 4, id_=2)]
    zs += [Z('V3', 5, 5, 'vzyata', 'x3', 103), Z('V4', 5, 5, 'vzyata', 'x4', 104), Z('ZA', 5, 1, id_=3), Z('b', 5, id_=4)]
    r = raspr(zs, [okno(1)])      # одно окно, две равные приоритетные задачи: сперва ZA (раньше по имени)
    assert po_napr(r) == {'5': 1}


def test_dobavka_pri_svoyom_okne_napravleniya_i_obshchem_rezerve():
    zs = [Z('P1', 3, 1, id_=1)] + [Z(f'a{i}', 3, id_=10 + i) for i in range(5)]
    okna = [okno(1, n='3'), okno(2, n='3'), okno(3), okno(4), okno(5), okno(6, n='5')]      # два своих, три в общем резерве, одно чужое сверх нужды
    r = raspr(zs, okna)
    assert len(r['naznacheniya']) == 5 and r['prosba'] == []


def test_chuzhoe_okno_poluchaet_zadachu_drugogo_napravleniya():
    zs = [Z('Z4a', 4, id_=1)]
    r = raspr(zs, [okno(1, n='2')])      # прежнее направление окна 2, работы у 2 нет → окно временно свободно, берёт задачу направления 4
    a = r['naznacheniya'][0]
    assert a['napr'] == '4' and a['bylo_napr'] == '2' and a['istochnik'] == 'из минимума'


def test_okno_bez_vedushchego_uchastvuet_naravne():
    r = raspr([Z('Zn', 5, id_=1)], [okno(1, n=None)])
    assert r['naznacheniya'][0]['istochnik'] == 'резерв'


def test_svoyo_okno_snachala_svoemu_napravleniyu():
    zs = [Z('A', 2, id_=1), Z('B', 3, id_=2)]
    r = raspr(zs, [okno(1, n='3'), okno(2, n=None)])
    assert {a['okno'].split()[1]: a['napr'] for a in r['naznacheniya']} == {'work:remlab-a1': '3', 'work:remlab-a2': '2'}


def test_zanyatoe_chuzhoe_okno_ne_otbiraetsya_okno_sverh_nuzhdy_otdaetsya():
    zs = [Z('A1', 2, 5, id_=1), Z('B1', 3, 5, id_=2), Z('B2', 3, 5, id_=3), Z('B3', 3, 5, 'vzyata', 'a9', 4), Z('B4', 3, 5, 'vzyata', 'a8', 5)]
    # у №3 минимум закрыт двумя взятыми; его свободное окно сверх нужды уходит №2
    r = raspr(zs, [okno(1, n='3')])
    assert [(a['napr'], a['istochnik']) for a in r['naznacheniya']] == [('2', 'сверх')]
    # окно, чьё направление само нуждается, чужому не отдаётся
    zs2 = [Z('A1', 2, 5, id_=1), Z('B1', 3, 5, id_=2)]
    r2 = raspr(zs2, [okno(1, n='3')])
    assert [a['napr'] for a in r2['naznacheniya']] == ['3'] and r2['tablica']['2']['nehvataet'] == 1


def test_dve_mashiny_okno_s_bolshim_ozu_pervym():
    r = raspr([Z('A', 1, id_=1)], [okno(1, m='m2'), okno(2, m='m1')])
    assert r['naznacheniya'][0]['okno'].startswith('m1 ')


def test_mashina_bez_dannyh_ili_nizhe_porogov_isklyuchena():
    res = dict(RES, m3=dict(nedelya_pct=98, ozu_gb=5, okno5ch_pct=None), m4=dict(nedelya_pct=10, ozu_gb=0.2, okno5ch_pct=None), m5=dict(nedelya_pct=10, ozu_gb=5, okno5ch_pct=85))
    okna = [okno(1, m='m3'), okno(2, m='m4'), okno(3, m='m5'), okno(4, m='nedostupna'), okno(5, m='m1')]
    r = raspr([Z(f'A{i}', 1, id_=i) for i in range(5)], okna, res=res)
    assert [a['okno'] for a in r['naznacheniya']] == ['m1 work:remlab-a5']
    prichiny = dict(r['otsev'])
    assert 'неделя' in prichiny['m3 work:remlab-a1'] and 'ОЗУ' in prichiny['m4 work:remlab-a2'] and 'окно 5 ч' in prichiny['m5 work:remlab-a3']
    assert prichiny['nedostupna work:remlab-a4'] == 'нет данных о ресурсах машины'
    assert r['tablica']['1']['nehvataet'] == 1


def test_okna_vedushchih_propusk_zanyatye_ne_v_pule():
    stroki = [okno(1), okno(2, m='m2'), okno(3), okno(4, mins=3), okno(5, vid='rabotaet')]
    zs = [Z('A', 1, id_=1), Z('B', 1, id_=2), Z('C', 1, 5, 'vzyata', 'a3', 3)]
    r = raspr(zs, stroki, ved={'1': ('m1', 'work:remlab-a1')}, propusk=('m2',))
    assert r['naznacheniya'] == []
    assert {nm for nm, _ in r['otsev']} == {f'm1 work:remlab-a{i}' for i in (1, 3, 4, 5)} | {'m2 work:remlab-a2'}


def test_novoe_okno_tolko_prosba_okna_ne_zapuskayutsya():
    r = raspr(zadachi_po(na_napr=2, napr=[1]), [])
    assert r['naznacheniya'] == [] and r['prosba'] == [('1', 2)]


def test_ustranimyj_prostoj_schitaetsya_tolko_pri_gotovoj_rabote():
    # готовая Z №1 одна, свободных окон три: одно берёт её (свое/резерв), остальные свободны — простой считается, пока есть ещё ГОТОВАЯ работа
    zs = [Z('A', 1, id_=1), Z('B', 1, id_=2)]
    r = raspr(zs, [okno(1, n='5', mins=40), okno(2, n='6', mins=25)], konf=R.proverit_konfig({'minimum': 1}))
    assert [a['z'] for a in r['naznacheniya']] == ['A'] and r['prostoj'] == {'6': 25}      # B ждёт при свободном окне: минимум 1 закрыт, добавки нет → не устранено кодом, видно как простой
    r2 = raspr([], [okno(1, n='5', mins=40)])      # работы нет — простой не «устранимый»
    assert r2['prostoj'] == {'5': 0}


def test_pereraspredelenie_idempotentno_i_posle_zakrepleniya_ne_dublirut():
    """«Перезапуск»: расчёт — чистая функция от очереди/окон; второй вызов тот же. Применили выдачу (Z взята, окно занято) — те же Z/окна больше не предлагаются."""
    zs = zadachi_po(na_napr=2, napr=[1, 2])
    okna = [okno(1), okno(2), okno(3)]
    r1, r2 = raspr(zs, okna), raspr(zs, okna)
    assert r1['naznacheniya'] == r2['naznacheniya']
    vzyato = {a['z']: a['kto'] for a in r1['naznacheniya']}
    zs2 = [dict(z, sost='vzyata', ispolnitel=vzyato[z['z']]) if z['z'] in vzyato else z for z in zs]
    r3 = raspr(zs2, okna)
    assert not ({a['z'] for a in r3['naznacheniya']} & set(vzyato)) and not ({a['okno'] for a in r3['naznacheniya']} & {a['okno'] for a in r1['naznacheniya']})


def test_net_dvojnoj_vydachi_okno_ili_zadacha_dvazhdy():
    r = raspr(zadachi_po(na_napr=3, prior=1), [okno(i) for i in range(1, 12)])
    zz = [a['z'] for a in r['naznacheniya']]
    oo = [a['okno'] for a in r['naznacheniya']]
    assert len(zz) == len(set(zz)) and len(oo) == len(set(oo))


# ── конфиг, fail-closed ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_konfig_chitaetsya_i_neizvestnye_klyuchi_otvergayutsya(tmp_path):
    p = tmp_path / 'r.yaml'
    p.write_text('minimum: 3\niskljucheniya: {2: 1}\ndobavka: {1: 4}\n')
    k, why = R.chitat_konfig(str(p))
    assert why == '' and k['minimum'] == 3 and k['iskljucheniya'] == {'2': 1} and k['dobavka'] == {1: 4}
    p.write_text('minimum: 2\nlishnee: 1\n')
    assert R.chitat_konfig(str(p))[0] is None


@pytest.mark.parametrize('text', ['minimum: [1\n', 'minimum: -1\n', 'minimum: abc\n', '- 1\n', 'iskljucheniya: {9: 1}\n', 'dobavka: {1: 99}\n', 'poroga: {x: 1}\n'])
def test_konfig_bityj_fail_closed(tmp_path, text):
    p = tmp_path / 'r.yaml'
    p.write_text(text)
    k, why = R.chitat_konfig(str(p))
    assert k is None and why
    r = R.raspredelit([Z('A', 1)], [okno(1)], {}, RES, k)
    assert r['ok'] is False and r['naznacheniya'] == []


def test_konfig_net_faila_i_net_modulya(tmp_path, monkeypatch):
    assert R.chitat_konfig(str(tmp_path / 'net.yaml'))[0] is None
    monkeypatch.setattr(R, 'yaml', None)
    k, why = R.chitat_konfig(str(tmp_path / 'net.yaml'))
    assert k is None and 'yaml' in why


def test_pul_vkluchen_tolko_po_on(tmp_path):
    p = tmp_path / 'vydacha-pul.txt'
    assert R.pul_vkluchen(str(p)) is False
    p.write_text('on\n')
    assert R.pul_vkluchen(str(p)) is True
    p.write_text('off')
    assert R.pul_vkluchen(str(p)) is False
    p.write_text('')
    assert R.pul_vkluchen(str(p)) is False
    for plokho in ('on off', 'on x', 'yes', '1', 'off on'):
        p.write_text(plokho)
        assert R.pul_vkluchen(str(p)) is False, plokho
    p.write_bytes(b'\xff\xfe\x00on')      # не читается как текст — тоже выключено, а не исключение
    assert R.pul_vkluchen(str(p)) is False
    p.write_text('ON\n')
    assert R.pul_vkluchen(str(p)) is True


def test_limity_razbor_i_stroka_napravleniya():
    assert RES['m1'] == dict(nedelya_pct=10.0, ozu_gb=3.0, okno5ch_pct=None)
    assert R.razobrat_limity('мусор\n') == {}
    r = raspr([Z('P', 1, 1, id_=1)] + [Z(f'a{i}', 1, id_=10 + i) for i in range(5)], [okno(1), okno(2)], konf=R.proverit_konfig({'imena': {1: 'ИИ директор'}}))
    s = R.stroka(r['tablica']['1'], R.proverit_konfig({'imena': {1: 'ИИ директор'}}))
    assert s.startswith('№1 ИИ директор · минимум 2 · сейчас 0 · приоритетных 1 · добавка +') and 'из 3 · не хватает' in s and s.endswith(' мин')


# ── гонка захвата (на текущем ochered_rabochih.vzyat — стыковка отдельным шагом) ───────────────────────────────────────────────────────────────

def test_gonka_dva_okna_odna_zadacha_odno_poluchaet(tmp_path):
    db = str(tmp_path / 'o.sqlite')
    c0 = Q.otkryt(db)
    Q.dobavit(c0, 'Z900', 3, kto='t', teper=1000)
    itog, bar = [], threading.Barrier(2)

    def okno_(kto):
        c = Q.otkryt(db)
        bar.wait()
        try:
            itog.append((kto, (Q.vzyat(c, kto, napr=3, teper=1001) or {}).get('z')))
        except Q.OcheredError as e:
            itog.append((kto, f'err:{e}'))
    th = [threading.Thread(target=okno_, args=(k,)) for k in ('a1', 'a2')]
    [t.start() for t in th]
    [t.join() for t in th]
    poluchili = [k for k, z in itog if z == 'Z900']
    assert len(poluchili) == 1
    assert c0.execute("SELECT COUNT(*) FROM zadachi WHERE z='Z900' AND sost='vzyata'").fetchone()[0] == 1


def test_odin_ispolnitel_dve_zadachi_podryad_otkaz(tmp_path):
    c = Q.otkryt(str(tmp_path / 'o.sqlite'))
    Q.dobavit(c, 'Z1', 3, kto='t', teper=1)
    Q.dobavit(c, 'Z2', 3, kto='t', teper=1)
    assert Q.vzyat(c, 'a1', napr=3, teper=2)['z'] == 'Z1'
    with pytest.raises(Q.OcheredError):
        Q.vzyat(c, 'a1', napr=3, teper=3)


# ── --suho: ничего не пишет ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _prigotovit(tmp_path):
    db = str(tmp_path / 'o.sqlite')
    c = Q.otkryt(db)
    for i in range(3):
        Q.dobavit(c, f'Z10{i}', 1, kto='t', prioritet=1 if i == 0 else 5, teper=100 + i)
    c.close()
    (tmp_path / 'okna.json').write_text(json.dumps([okno(1), okno(2, n='1'), okno(3)]))
    (tmp_path / 'limity.txt').write_text(LIMITY)
    (tmp_path / 'k.yaml').write_text('minimum: 2\n')
    return db


def _snimok(tmp_path, db):
    c = sqlite3.connect(db)
    s = (c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0], c.execute("SELECT group_concat(sost) FROM zadachi").fetchone()[0])
    c.close()
    return s, {f: (os.path.getmtime(tmp_path / f), (tmp_path / f).read_bytes()) for f in os.listdir(tmp_path) if f != 'o.sqlite-wal' and f != 'o.sqlite-shm'}


def test_suho_nichego_ne_pishet_i_pechataet_stroki(tmp_path):
    db = _prigotovit(tmp_path)
    vyvod = []
    bylo = _snimok(tmp_path, db)
    rc = R.main(['--suho', '--ochered', db, '--okna', str(tmp_path / 'okna.json'), '--limity', str(tmp_path / 'limity.txt'), '--konfig', str(tmp_path / 'k.yaml')], pech=vyvod.append)
    assert rc == 0 and _snimok(tmp_path, db) == bylo
    txt = '\n'.join(vyvod)
    assert 'СУХО' in txt and '← Z100' in txt and '№1 · минимум 2' in txt


def test_bez_suho_otkaz_i_konfig_ne_prinyat_rc1(tmp_path):
    db = _prigotovit(tmp_path)
    a = ['--ochered', db, '--okna', str(tmp_path / 'okna.json'), '--limity', str(tmp_path / 'limity.txt')]
    out = []
    assert R.main(a, pech=out.append) == 2 and 'только --suho' in out[0]
    out2 = []
    assert R.main(['--suho', *a, '--konfig', str(tmp_path / 'net.yaml')], pech=out2.append) == 1
    assert any('прежняя выдача' in x for x in out2)


# ── Z180-ochered-s24: окно занято только АКТИВНОЙ взятой задачей (vzyata БЕЗ zhdet_prichina) ────────────────────────────────────────────────────

def vz(z, kto, id_, zhdet=None, n=1):
    return dict(Z(z, n, sost='vzyata', kto=kto, id_=id_), zhdet_prichina=zhdet)


def test_s24_vzyatye_v_zhdet_okno_ne_zanimayut_vydacha_odna():
    zs = [vz('W1', 'a1', 101, 'ждёт c1', 2), vz('W2', 'a1', 102, 'ждёт срока', 2), vz('W3', 'a1', 103, 'ждёт ответа', 2), Z('G1', 1, id_=1), Z('G2', 1, id_=2)]
    r = raspr(zs, [okno(1, n='1')])
    assert not any('активная' in p for _, p in r['otsev'])
    assert [a['okno'] for a in r['naznacheniya']] == ['m1 work:remlab-a1']      # окно годно и получает ровно ОДНУ задачу
    assert len(r['naznacheniya']) == 1


def test_s24_aktivnaya_vzyata_bez_zhdet_otsev_s_nomerom_z():
    zs = [vz('W1', 'a1', 101, 'ждёт c1'), vz('W2', 'a1', 102, None), Z('G1', 1, id_=1)]
    r = raspr(zs, [okno(1, n='1')])
    assert r['naznacheniya'] == []
    prichina = dict(r['otsev'])['m1 work:remlab-a1']
    assert 'W2' in prichina and 'активная' in prichina and 'W1' not in prichina
    r2 = raspr([vz('W3', 'a1', 103, ''), Z('G1', 1, id_=1)], [okno(1, n='1')])      # пустая строка «жду» = нет «жду»
    assert r2['naznacheniya'] == [] and 'W3' in dict(r2['otsev'])['m1 work:remlab-a1']


def test_s24_vedushchemu_ne_vydaetsya_dazhe_s_zhdet():
    zs = [vz('W1', 'a1', 101, 'ждёт c1'), Z('G1', 1, id_=1)]
    ved = {'1': ('m1', 'work:remlab-a1')}
    r = raspr(zs, [okno(1, n='1')], ved=ved)
    assert r['naznacheniya'] == [] and dict(r['otsev'])['m1 work:remlab-a1'] == 'окно ведущего'


def test_s24_zanyato_iz_hod_otdelnaya_prichina():
    r = raspr([Z('G1', 1, id_=1)], [okno(1, n='1'), okno(2, n='1')], zanyato=['a1'])
    assert [a['okno'] for a in r['naznacheniya']] == ['m1 work:remlab-a2']
    assert dict(r['otsev'])['m1 work:remlab-a1'] == 'за окном занято по ХОД'


def test_s24_ne_vzyataya_zadacha_s_ispolnitelem_okno_ne_zanimaet():
    r = raspr([Z('X1', 2, sost='gotova', kto='a1', id_=7), Z('G1', 1, id_=1)], [okno(1, n='1')])
    assert [a['okno'] for a in r['naznacheniya']] == ['m1 work:remlab-a1']
