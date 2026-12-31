"""Z180-f3-avtosbornaya (r14): сигнал заливки — signal_sbornoj.sbornaya по файлу очереди c1 (настоящий формат c1: sha · kto · zadacha · prinyato_HHMM · status).
Пороги Astra: ≥4 пачек или ≥15 мин — строка c1 + шаблон окнам/ведущим; ≥8 или ≥30 мин — ❗ директору; конфликты ≥3 или >30 мин — ❗; снятие — 2 обхода подряд; сборная в v_sborke >25 мин — «зависла»;
файла нет, а в ХОД есть «В ОЧЕРЕДЬ c1» — «не ведётся». Окно с ждущей пачкой при уровне ≥1 — «ждёт сборную»: лестница простоя ему не идёт. Подставные zapusk/zapusk_vyvod и время, без ssh и без живого состояния."""
import datetime
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import signal_sbornoj as SB  # noqa: E402

T0 = datetime.datetime(2026, 12, 30, 11, 30, tzinfo=datetime.timezone.utc).timestamp()      # 11:30 по Лондону (зимой = UTC)
VED = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'), '5': ('router', 'рабочие:r12'),
       '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}


def hm(minut_nazad, t=T0):
    d = datetime.datetime.fromtimestamp(t - minut_nazad * 60, datetime.timezone.utc)
    return f'{d.hour:02d}:{d.minute:02d}'


def tsv(*stroki, mtime=None, t=T0):
    """stroki: (номер → ключ пачки «Z<номер>», окно, прочее, SHA, минут назад принята, состояние[, сборная[, причина-не-пишется]]) → настоящий формат c1: sha kto zadacha prinyato_HHMM status."""
    out = [f'@@@MTIME {mtime if mtime is not None else "auto"}', '@@@PUT /home/pakar/remlab-logs/ochered-zhdut-c1.tsv', 'sha\tkto\tzadacha\tprinyato_HHMM\tstatus']
    for r in stroki:
        r = list(r) + [''] * (8 - len(r))
        st = r[5].replace('_', '-') + (' ' + str(r[6]) if r[6] else '')
        out.append('\t'.join([r[3], r[1], f'Z{r[0]} описание задачи ({r[2]})', hm(r[4], t), st]))
    return '\n'.join(out) + '\n'


def okno(imya, ved_n='3', minut=20, mashina='common'):
    sess = 'common' if mashina == 'common' else 'work'
    return dict(mashina=mashina, okno=f'{sess}:remlab-{imya}', vid='prostoj', minuty=minut, z='Z1', last='…', ekran=f'ekran-{imya}', vedN=ved_n, ot=None, kesh=None, napravlenie=None, zhdet_s=False)


STROKI = [okno('c8'), okno('a5', ved_n='7', mashina='algor'), okno('a14', ved_n='2', mashina='algor'), okno('c7', ved_n='3')]


class Zapusk:
    def __init__(self, rc_po_oknu=None):
        self.vyzovy, self.rc_po_oknu = [], rc_po_oknu or {}

    def __call__(self, m, kom, vhod):
        self.vyzovy.append((m, kom))
        for k, rc in self.rc_po_oknu.items():
            if f'p={k};' in kom or f"p='{k}';" in kom or k in kom.split(';', 1)[0]:
                return rc
        return 0

    def okna(self):
        return [re.match(r"p=(\S+?);", k).group(1).strip("'") for _, k in self.vyzovy]


def zv(tekst='', hod=''):
    def f(m, kom, vhod):
        if kom == SB.SB_KOM:
            return 0, tekst
        if kom == O.HOD_CMD:
            return 0, hod
        return 1, ''
    return f


def prohod(tekst, sost, zapusk=None, teper=T0, stroki=None, hod=None, suho=False, hod_tekst=''):
    z = zapusk or Zapusk()
    tekst = tekst.replace('@@@MTIME auto', f'@@@MTIME {teper - 60}')      # файл «свежий» относительно текущего обхода (старше 15 мин — «не ведётся»)
    res = SB.sbornaya(z, zv(tekst, hod_tekst), STROKI if stroki is None else stroki, VED, hod or {}, sost, teper, suho=suho)
    return res, z


def chetyre(minut=(12, 9, 6, 3), avtory=('c8', 'a5', 'a14', 'c7'), t=T0, dop=()):
    return tsv(*[(i + 3, a, f'Z{900 + i}', f'abc{i}0000', m, 'zhdet') for i, (a, m) in enumerate(zip(avtory, minut))], *dop, t=t)


# ---------- разбор файла ----------

def test_razbor_tsv_kolonki_zagolovok_oshibki():
    t = tsv((3, 'c8', 'Z436', 'abcdef123456', 12, 'zhdet', '', ''), (4, 'remlab-a5 №7', 'Z1', 'ffff', 5, 'v-sborke', '359', ''), (5, 'a14', 'Z2', 'aaaa', 40, 'konflikt', '', 'конфликт в obhod_rabochie.py'),
            (6, 'c7', 'Z3', 'bbbb', 80, 'v_main'))
    t += 'мусорная строка без табов\n# комментарий\n\nabab\tc8\tZ9 x\t11:00\tсовсем-другое\n'
    t += 'p1\ta4/r12\tZ183-most-kadrov (READY)\t11:5x\tzhdet\np2\ta1\tZ420 x\t11:49\tzhdet-priemki\np3\ta10\tZ177-q10 x\t11:34\tzhdet-ispravleniya\np4\tc3\t№6 c3/n6-v-main\t10:30\tzhdet\n'
    r = SB.razbor_tsv(t)
    assert r['est'] and len(r['rows']) == 6 and len(r['oshibki']) == 2      # priemki/ispravleniya — не ошибка и не пачка
    assert [x['sost'] for x in r['rows']] == ['zhdet', 'v_sborke', 'konflikt', 'v_main', 'zhdet', 'zhdet']
    assert r['rows'][1]['okno'] == 'a5' and r['rows'][1]['sborka'] == '359'
    assert r['rows'][4]['okno'] == 'a4' and r['rows'][4]['pachka'] == 'Z183-most-kadrov' and r['rows'][4]['t'] is None      # kto «a4/r12» — автор первый; время «11:5x» — неизвестно
    assert r['rows'][5]['pachka'] == 'p4' and r['rows'][5]['z'] == ''      # без Z — ключ по sha
    assert r['rows'][0]['sha'] == 'abcdef123' and r['rows'][0]['t'] == 11 * 60 + 18 and r['put'].endswith('ochered-zhdut-c1.tsv')
    assert SB.razbor_tsv('@@@NET\n')['est'] is False and SB.razbor_tsv('')['est'] is False


def test_uroven_po_porogam():
    f = SB.uroven_syroj
    assert [f(n, v) for n, v in ((0, None), (1, 5), (3, 14), (3, 15), (4, 0), (7, 29), (2, 30), (8, 0), (10, 5))] == [0, 0, 0, 1, 1, 1, 2, 2, 2]
    assert f(3, None) == 0 and f(4, None) == 1
    # Astra high: ❗ по возрасту — 30 мин, если сборки нет, и 45 мин, если сборка идёт нормально
    assert [f(1, 44, True), f(1, 45, True), f(1, 30, False), f(1, 29, False), f(8, 0, True)] == [1, 2, 2, 1, 2]


# ---------- сценарии 357/359 ----------

def test_357_chetyre_pachki_za_12_min_stroka_c1_i_shablon_bez_vosklicaniya():
    sost = {}
    res, z = prohod(chetyre(), sost)
    assert res['uroven'] == 1 and res['dir'] == []
    kto = [a['kto'] for a in res['adresaty']]
    assert kto[0].startswith('c1') and 'окно c8' in kto and 'ведущий c2' in kto
    tx = {a['kto']: a['tekst'] for a in res['adresaty']}
    assert 'ждут 4 пачек, старшая 12 мин' in tx['c1 (№4)'] and 'Z3, Z4, Z5, Z6' in tx['c1 (№4)']
    assert tx['окно c8'] == '[обход заливки] ⏳ Ждём сборную c1. Пачку Z3 не дробить, не пересобирать и повторно не отправлять. Берите следующую независимую задачу.'
    assert res['ozhidayut'] == {('common', 'common:remlab-c8'), ('algor', 'work:remlab-a5'), ('algor', 'work:remlab-a14'), ('common', 'common:remlab-c7')}
    assert 'remlab-c1' in z.vyzovy[0][1] and z.vyzovy[0][0] == 'common'


def test_359_tri_pachki_no_starshaya_15_min_uroven_1():
    res, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 15, 'zhdet'), (2, 'a5', 'Z2', 'b', 4, 'zhdet'), (3, 'c7', 'Z3', 'c', 2, 'zhdet')), {})
    assert res['uroven'] == 1 and res['dir'] == [] and 'старшая 15 мин' in res['adresaty'][0]['tekst']


def test_dve_pachki_i_svezhie_uroven_0_nichego_ne_shlem():
    sost = {}
    res, z = prohod(tsv((1, 'c8', 'Z1', 'a', 14, 'zhdet'), (2, 'a5', 'Z2', 'b', 4, 'zhdet')), sost)
    assert res['uroven'] == 0 and res['adresaty'] == [] and res['dir'] == [] and not z.vyzovy and res['ozhidayut'] == set()
    assert sost['sbornaya']['uroven'] == 0


def test_vosem_pachek_dir_i_povtor_raz_v_30_minut():
    t = tsv(*[(i, ['c8', 'a5', 'a14', 'c7'][i % 4], f'Z{i}', f's{i}', 5 + i, 'zhdet') for i in range(8)])
    sost, z = {}, Zapusk()
    res, _ = prohod(t, sost)
    assert res['uroven'] == 2 and [d[0] for d in res['dir']] == ['sb-dir'] and 'в очереди 8 готовых пачек' in res['dir'][0][1] and res['dir'][0][2] == 30
    i1 = O.pisat_direktoru([(d[0], d[1]) for d in res['dir']], z, sost, T0, raz_min=30)
    assert i1[0][1] == 'записано в ХОД'
    res2, _ = prohod(t, sost, teper=T0 + 600)
    assert O.pisat_direktoru([(d[0], d[1]) for d in res2['dir']], z, sost, T0 + 600, raz_min=30)[0][1] == 'недавно писали'      # без перехода — раз в 30 мин
    res3, _ = prohod(t, sost, teper=T0 + 31 * 60)
    assert O.pisat_direktoru([(d[0], d[1]) for d in res3['dir']], z, sost, T0 + 31 * 60, raz_min=30)[0][1] == 'записано в ХОД'


def test_odna_pachka_30_min_uroven_2_esli_sborki_net_a_pri_sborke_45():
    res, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 30, 'zhdet'), (2, 'a5', 'Z2', 'b', 4, 'zhdet')), {})
    assert res['uroven'] == 2 and 'старшая 30 мин' in res['dir'][0][1] and 'порог ❗: ≥8 или ≥30 мин' in res['dir'][0][1]
    idet = lambda v: tsv((1, 'c8', 'Z1', 'a', v, 'zhdet'), (2, 'a5', 'Z2', 'b', 4, 'zhdet'), (3, 'c7', 'Z3', 'c', 5, 'v_sborke', '360'))      # noqa: E731
    r, _ = prohod(idet(44), {})
    assert r['uroven'] == 1 and r['dir'] == []       # сборка идёт нормально — ждём до 45 мин
    r, _ = prohod(idet(45), {})
    assert r['uroven'] == 2 and 'порог ❗: ≥8 или ≥45 мин' in r['dir'][0][1]


def test_krasnyj_ci_pachka_srazu_vozvrashchaetsya_vedushchemu_a_ne_konflikt():
    sost = {}
    t = tsv((1, 'c8', 'Z1', 'a', 5, 'ci_krasnyj', '360', 'CI main красный: test_rules_label'), (2, 'a5', 'Z2', 'b', 4, 'ci-krasnyj'), (3, 'c7', 'Z3', 'c', 3, 'ci_krasnyj'))
    r, z = prohod(t, sost)
    assert r['dir'] == [] and r['n_ci'] == 3 and r['n_kon'] == 0 and r['uroven'] == 0       # красный CI — не конфликты: ❗ по конфликтам не идёт
    a = [x for x in r['adresaty'] if '(красный CI)' in x['kto']]
    assert len(a) == 3 and 'пачка Z1 (c8) вернулась на разбор: красный CI (причину пишет c1)' in a[0]['tekst']
    assert a[0]['kto'] == 'ведущий c2 (красный CI)' and any('(причину пишет c1)' in x['tekst'] for x in a)
    n = len(z.vyzovy)
    r, _ = prohod(t, sost, z, teper=T0 + 300)
    assert r['adresaty'] == [] and len(z.vyzovy) == n       # раз на пачку



def test_perekhod_vverh_snova_pishet_srazu_a_ne_cherez_30_min():
    t8 = tsv(*[(i, 'c8', f'Z{i}', f's{i}', 6, 'zhdet') for i in range(8)])
    t1 = chetyre()
    sost, z = {}, Zapusk()
    res, _ = prohod(t8, sost)
    O.pisat_direktoru([(d[0], d[1]) for d in res['dir']], z, sost, T0, raz_min=30)
    prohod(t1, sost, teper=T0 + 300)       # ниже: 1-й обход — уровень держится
    prohod(t1, sost, teper=T0 + 600)       # 2-й подряд — снят до 1
    assert sost['sbornaya']['uroven'] == 1
    res, _ = prohod(t8, sost, teper=T0 + 900)
    assert res['uroven'] == 2 and 'sb-dir' not in sost            # ключ сброшен — ❗ уйдёт сразу
    assert O.pisat_direktoru([(d[0], d[1]) for d in res['dir']], z, sost, T0 + 900, raz_min=30)[0][1] == 'записано в ХОД'


# ---------- повторный обход, снятие ----------

def test_povtornyj_obhod_ne_dubliruet_a_novaya_pachka_idet_odna():
    sost, z = {}, Zapusk()
    prohod(chetyre(), sost, z)
    n = len(z.vyzovy)
    assert n >= 4
    res, _ = prohod(chetyre(), sost, z, teper=T0 + 300)
    assert len(z.vyzovy) == n and res['adresaty'] == []
    t = chetyre() + 'zzz\tc8\tZ99 x\t' + hm(1) + '\tzhdet\n'
    res, _ = prohod(t, sost, z, teper=T0)
    novye = [a for a in res['adresaty'] if a['kto'] == 'окно c8']
    assert len(novye) == 1 and 'Z99' in novye[0]['tekst'] and 'Z3' not in novye[0]['tekst']      # только новая пачка


def test_snyatie_dva_obhoda_podryad_i_gisterezis_sbrasyvaetsya():
    sost = {}
    prohod(chetyre(), sost)
    pusto = tsv((3, 'c8', 'Z1', 'a', 2, 'v_main'))
    r1, _ = prohod(pusto, sost, teper=T0 + 300)
    assert r1['uroven'] == 1 and r1['syroj'] == 0 and sost['sbornaya']['nizko'] == 1
    r_vverh, _ = prohod(chetyre(), sost, teper=T0 + 600)      # снова ≥4 — счёт «ниже» сброшен
    assert r_vverh['uroven'] == 1 and sost['sbornaya']['nizko'] == 0
    prohod(pusto, sost, teper=T0 + 900)
    r2, _ = prohod(pusto, sost, teper=T0 + 1200)
    assert r2['uroven'] == 0 and r2['ozhidayut'] == set() and 'c1_t' not in sost['sbornaya']


def test_snyato_dir_tolko_esli_dir_byl():
    sost = {}
    prohod(chetyre(), sost)       # уровень 1, ❗ не было
    pusto = tsv()
    prohod(pusto, sost, teper=T0 + 300)
    r, _ = prohod(pusto, sost, teper=T0 + 600)
    assert r['uroven'] == 0 and r['dir'] == []
    sost = {}
    prohod(tsv(*[(i, 'c8', f'Z{i}', f's{i}', 6, 'zhdet') for i in range(8)]), sost)       # ❗ было
    prohod(pusto, sost, teper=T0 + 300)
    r, _ = prohod(pusto, sost, teper=T0 + 600)
    assert r['uroven'] == 0 and [d[0] for d in r['dir']] == ['sb-snyato'] and r['dir'][0][2] == 0


# ---------- зависание c1, конфликты ----------

def test_sborka_zavisla_dolshe_25_min():
    sost = {}
    v = tsv((1, 'c8', 'Z1', 'a', 20, 'v_sborke', '360'), (2, 'a5', 'Z2', 'b', 18, 'v_sborke', '360'))
    r, _ = prohod(v, sost)
    assert r['dir'] == [] and r['uroven'] == 0
    r, _ = prohod(v, sost, teper=T0 + 44 * 60)
    assert r['dir'] == []
    r, _ = prohod(v, sost, teper=T0 + 46 * 60)
    assert [d[0] for d in r['dir']] == ['sb-zavisla'] and 'сборная 360' in r['dir'][0][1] and 'дольше 45 мин' in r['dir'][0][1] and r['dir'][0][2] == 30
    r, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 20, 'v_main', '360')), sost, teper=T0 + 47 * 60)      # сборная прошла — след забыт
    assert sost['sbornaya']['sborka_t'] == {} and r['dir'] == []


def test_sborka_novaya_nachinaet_otschyot_zanovo():
    sost = {}
    prohod(tsv((1, 'c8', 'Z1', 'a', 20, 'v_sborke', '360')), sost)
    prohod(tsv((1, 'c8', 'Z1', 'a', 30, 'v_main', '360')), sost, teper=T0 + 600)
    r, _ = prohod(tsv((2, 'a5', 'Z2', 'b', 5, 'v_sborke', '361')), sost, teper=T0 + 46 * 60)
    assert r['dir'] == []


def test_konflikty_tri_dir_a_odin_svezhij_tolko_vedushchemu():
    sost = {}
    tri = tsv((1, 'c8', 'Z1', 'a', 10, 'konflikt'), (2, 'a5', 'Z2', 'b', 9, 'konflikt'), (3, 'c7', 'Z3', 'c', 8, 'konflikt'))
    r, _ = prohod(tri, sost)
    assert [d[0] for d in r['dir']] == ['sb-konf'] and 'конфликтных пачек 3' in r['dir'][0][1]
    sost = {}
    r, z = prohod(tsv((1, 'c8', 'Z1', 'a', 10, 'konflikt', '', 'конфликт в ochered_rabochih.py')), sost)
    assert r['dir'] == [] and len(r['adresaty']) == 1
    a = r['adresaty'][0]
    assert a['kto'] == 'ведущий c2 (конфликт)' and 'пачка Z1 (c8) вернулась из сборной c1: конфликт (причину пишет c1)' in a['tekst']
    r, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 10, 'konflikt', '', 'конфликт в ochered_rabochih.py')), sost, z, teper=T0 + 300)
    assert r['adresaty'] == []       # раз на пачку


def test_odin_konflikt_starshe_30_min_ot_pervogo_vida_dir():
    sost = {}
    k = tsv((1, 'c8', 'Z1', 'a', 10, 'konflikt'))
    prohod(k, sost)
    r, _ = prohod(k, sost, teper=T0 + 29 * 60)
    assert r['dir'] == []
    r, _ = prohod(k, sost, teper=T0 + 31 * 60)
    assert [d[0] for d in r['dir']] == ['sb-konf'] and 'дольше 30 мин' in r['dir'][0][1]


# ---------- окна и лестница простоя ----------

def test_okno_s_zhdushchej_pachkoj_vypadaet_iz_lestnicy_i_stupeni_sbrasyvayutsya():
    sost = {'lest common common:remlab-c8': {'ep_t': T0 - 1200, 'sig': 'ekran-c8', 'm': 20, 't': T0 - 60, 'r1': T0 - 600}}
    res, _ = prohod(chetyre(), sost)
    ostalnye = SB.ozhidayut_sbornuyu(STROKI, res['ozhidayut'], sost)
    assert ostalnye == [] and 'lest common common:remlab-c8' not in sost
    z = Zapusk()
    assert O.lestnica(ostalnye, VED, {}, z, T0, sost) == [] and not z.vyzovy
    # без сигнала (уровень 0) лестница идёт как раньше: окно простояло 20 мин — окну пинок
    z2 = Zapusk()
    rows = O.lestnica(SB.ozhidayut_sbornuyu(STROKI, set(), sost), VED, {}, z2, T0, {})
    assert len(rows) == 4 and z2.vyzovy


def test_okno_bez_pachek_i_ved_s_drugimi_pachkami_lestnicu_prohodit():
    t = tsv(*[(i, 'c8', f'Z{i}', f's{i}', 6, 'zhdet') for i in range(4)])
    res, _ = prohod(t, {})
    assert res['ozhidayut'] == {('common', 'common:remlab-c8')}
    assert [s['okno'] for s in SB.ozhidayut_sbornuyu(STROKI, res['ozhidayut'], {})] == ['work:remlab-a5', 'work:remlab-a14', 'common:remlab-c7']


def test_posle_v_main_ozhidanie_snimaetsya_okno_vozvrashchaetsya_v_lestnicu():
    sost = {}
    prohod(chetyre(), sost)
    r, _ = prohod(tsv(*[(i + 3, a, 'Z', 's', 14, 'v_main') for i, a in enumerate(('c8', 'a5', 'a14', 'c7'))]), sost, teper=T0 + 300)
    assert r['ozhidayut'] == set() or r['uroven'] == 1      # по гистерезису уровень ещё держится, но ждущих пачек нет → окна не помечены
    assert r['ozhidayut'] == set()


def test_okno_avtora_zanyato_ne_zapisyvaem_dostavlennym_i_povtoryaem_do_predela():
    sost = {}
    z = Zapusk({'common:remlab-c8': 5})
    prohod(chetyre(), sost, z)
    assert 'okno c8' not in sost['sbornaya']['opov'] and sost['sbornaya']['opov']['okno a5'] == ['Z4']
    n0 = z.okna().count('common:remlab-c8')
    for i in range(1, SB.SB_POPYTOK + 2):
        prohod(chetyre(), sost, z, teper=T0 + 300 * i)
    assert z.okna().count('common:remlab-c8') == SB.SB_POPYTOK and n0 == 1
    assert sost['sbornaya']['opov']['okno c8'] == ['Z3']      # отступились, но не спамим дальше


def test_nezhivoe_okno_avtora_i_net_c1_sredi_vedushchikh():
    sost = {}
    res = SB.sbornaya(Zapusk(), zv(chetyre()), [okno('c8')], {k: v for k, v in VED.items() if k != '4'}, {}, sost, T0)
    itogi = {a['kto']: a['itog'] for a in res['adresaty']}
    assert itogi['c1'] == 'исполнитель c1 среди ведущих не найден' and itogi['a5'].startswith('окна нет среди живых') and res['ozhidayut'] == {('common', 'common:remlab-c8')}


# ---------- файла нет / формат ----------

HOD_Q = '[11:12] r13 №1 В ОЧЕРЕДЬ c1 (вне очереди): Z180-f2-kod5 SHA f0975b383\n'


def test_fajla_net_a_v_hod_ochered_c1_dir_ne_vedetsya():
    r, _ = prohod('@@@NET\n', {}, hod_tekst=HOD_Q)
    assert [d[0] for d in r['dir']] == ['sb-ne-vedetsya'] and 'файла ochered-zhdut-c1.tsv нет, а в ХОД 11:12' in r['dir'][0][1] and r['uroven'] == 0 and r['adresaty'] == []
    r, _ = prohod('@@@NET\n', {}, hod_tekst='[11:12] c1 №4 принято к пушу\n')
    assert r['dir'] == [] and 'файла очереди c1 нет' in r['stroki'][0]
    r, _ = prohod('@@@NET\n', {}, hod_tekst='[11:25] r13 №1 В ОЧЕРЕДЬ c1: x\n')       # строка моложе SB_LAG_MIN — c1 ещё не успел внести
    assert r['dir'] == []
    r, _ = prohod('@@@NET\n', {}, hod_tekst='[09:00] r13 №1 В ОЧЕРЕДЬ c1: x\n')       # старше часа — не повод
    assert r['dir'] == []


def test_fajl_staree_stroki_v_hod_ne_vedetsya_a_novee_net():
    star = tsv((1, 'c8', 'Z1', 'a', 5, 'zhdet'), mtime=T0 - 30 * 60)
    r, _ = prohod(star, {}, hod_tekst=HOD_Q)
    assert [d[0] for d in r['dir']] == ['sb-ne-vedetsya'] and 'не менялся 30 мин' in r['dir'][0][1] and r['uroven'] == 0
    nov = tsv((1, 'c8', 'Z1', 'a', 5, 'zhdet'), mtime=T0 - 5 * 60)
    r, _ = prohod(nov, {}, hod_tekst=HOD_Q)
    assert r['dir'] == []
    star2 = tsv((1, 'c8', 'Z1', 'a', 5, 'zhdet'), mtime=T0 - 16 * 60)
    r, _ = prohod(star2, {}, hod_tekst='[11:20] r13 что-то другое\n')
    assert [d[0] for d in r['dir']] == ['sb-ne-vedetsya'] and r['dir'][0][2] == 30      # Astra high: старше 15 мин без обновления — не ведётся, даже без строк в ХОД; ❗ раз в 30 мин
    r, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 5, 'zhdet'), mtime=T0 - 14 * 60), {})
    assert r['dir'] == []


def test_ustarevshij_fajl_ne_pustaya_ochered_uroven_i_ozhidanie_ne_trogaem():
    sost, z = {}, Zapusk()
    prohod(chetyre(), sost, z)
    assert sost['sbornaya']['uroven'] == 1
    zh = dict(sost['sbornaya'])
    n = len(z.vyzovy)
    for i in (1, 2, 3):
        r, _ = prohod(tsv(mtime=T0 - 20 * 60), sost, z, teper=T0 + 300 * i)       # «пустой» файл 20 мин назад — не повод снять уровень
        assert r['ozhidayut'] == set() and r['adresaty'] == [] and [d[0] for d in r['dir']] == ['sb-ne-vedetsya'] and 'уровни не пересчитываю' in r['stroki'][0]
    assert sost['sbornaya'] == zh and len(z.vyzovy) == n
    r, _ = prohod(chetyre(t=T0 + 1800), sost, z, teper=T0 + 1800)       # файл ожил — уровень прежний, повторов нет
    assert r['uroven'] == 1 and sost['sbornaya']['nizko'] == 0


def test_ne_razobran_formaty():
    r, _ = prohod('@@@MTIME %d\nмусор\nещё мусор\n' % (T0 - 60), {})
    assert [d[0] for d in r['dir']] == ['sb-format'] and r['oshibki_formata'] == 2
    r, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 5, 'zhdet')) + 'мусор\n', {})
    assert r['dir'] == [] and r['oshibki_formata'] == 1 and any('не разобрано 1' in s for s in r['stroki'])


def test_fajl_ne_prochitan_rc():
    r = SB.sbornaya(Zapusk(), lambda m, k, v: (255, ''), STROKI, VED, {}, {}, T0)
    assert r['uroven'] == 0 and 'не прочитан (код 255)' in r['stroki'][0] and r['dir'] == []


# ---------- сухо, обёртка, тексты ----------

def test_suho_nichego_ne_shlet_i_ne_pishet():
    sost = {}
    res, z = prohod(chetyre(), sost, suho=True)
    assert sost == {} and not z.vyzovy and res['uroven'] == 1
    assert all(a['itog'] == 'сухо: не шлём' for a in res['adresaty']) and len(res['adresaty']) >= 5
    pe = SB.pechat_adresatov(res)
    assert any('Ждём сборную c1' in s for s in pe) and any('пачка Z3' in s for s in res['stroki'])


def test_suho_pokazyvaet_dir_i_ne_trogaet_klyuchi_dir():
    sost = {'sb-dir': 123.0}
    prohod(tsv(*[(i, 'c8', f'Z{i}', f's{i}', 6, 'zhdet') for i in range(8)]), sost, suho=True)
    assert sost == {'sb-dir': 123.0}


def test_obertka_lovit_oshibku():
    def plokho(m, k, v):
        raise ValueError('boom')
    res, osh = SB.sbornaya_obhoda(Zapusk(), plokho, STROKI, VED, {}, {}, T0)
    assert res is None and osh == 'ValueError: boom'


def test_stroki_direktoru_bez_slov_vzyal_vydacha_sdal_zhdu_i_bez_nomerov_z():
    t = tsv(*[(i, ['c8', 'a5'][i % 2], f'Z{900 + i}', f's{i}', 40, 'zhdet') for i in range(9)]) + '\n'.join([f'x{i}\tc8\tZ7{i} x\t' + hm(40) + '\tkonflikt' for i in range(3)]) + '\n'
    res, _ = prohod(t, {})
    assert {d[0] for d in res['dir']} >= {'sb-dir', 'sb-konf'}
    dop, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 5, 'zhdet'), mtime=T0 - 20 * 60), {})
    dop2, _ = prohod('@@@NET\n', {}, hod_tekst=HOD_Q)
    for _, tx, _r in res['dir'] + dop['dir'] + dop2['dir']:
        assert not re.search(r'\b(ВЗЯЛ|ВЫДАЧА|СДАЛ|СДАН|ГОТОВО|ЖДУ)\b', tx, re.I) and not O.HOD_Z.search(tx), tx
        assert not O.hod_pro_okno(f'[{hm(0)}] ИИ-директор {tx}', 'c8', T0)
        assert not O.zhdu_do(f'[{hm(0)}] ИИ-директор {tx}', 'c8', T0)


def test_komandy_okno_avtora_zanyato_ne_ok_a_vedushchemu_i_c1_ok():
    """Автору в ходе пинок не лезет (код 5 — занято, повтор), c1 и ведущему — как ступени лестницы (ведущие почти всегда в ходе): zanyato_ok."""
    _, z = prohod(chetyre(), {})
    kom = {O_: k for O_, (_, k) in zip(z.okna(), z.vyzovy)}
    assert 'Compact conversation' not in kom['common:remlab-c8'] and 'Compact conversation' in kom['common:remlab-c1'] and 'Compact conversation' in kom['common:remlab-c2']      # маркер zanyato_ok: код 5 только при сжатии контекста


def test_stroka_c1_povtoryaetsya_cherez_30_min_bez_sborki_i_ne_pri_sborke():
    sost, z = {}, Zapusk()
    prohod(chetyre(), sost, z)
    n_c1 = lambda: z.okna().count('common:remlab-c1')      # noqa: E731
    assert n_c1() == 1
    t1 = T0 + 1200
    prohod(chetyre(minut=(32, 29, 26, 23), t=t1), sost, z, teper=t1)
    assert n_c1() == 1       # 20 мин — рано
    t2 = T0 + 31 * 60
    prohod(chetyre(minut=(43, 40, 37, 34), t=t2, dop=[(77, 'a5', 'Z77', 'x', 5, 'v_sborke', '361')]), sost, z, teper=t2)
    assert n_c1() == 1       # идёт сборная — c1 не дёргаем
    prohod(chetyre(minut=(43, 40, 37, 34), t=t2), sost, z, teper=t2)
    assert n_c1() == 2       # сборной нет, прошло 31 мин, очередь не убавилась — повтор


def test_gisterezis_posle_snyatiya_schetchik_sbrasyvaetsya():
    st = {}
    assert [SB.histereziz(x, st) for x in (2, 1, 1, 0, 0)] == [2, 2, 1, 1, 0]      # после спуска 2→1 для 1→0 снова нужны два обхода подряд


def test_vozrast_vremya_pachki_vperedi_obhoda_gonka_chasov_ne_1439_min():
    # чужой глаз c7: время пачки на 1–3 мин впереди минуты обхода — возраст 0, а не 1439 (ложный ❗ директору и шаблон окнам)
    for vperedi in (1, 3, 5):
        r, z = prohod(tsv((1, 'c8', 'Z1', 'a', -vperedi, 'zhdet'), (2, 'a5', 'Z2', 'b', -vperedi, 'zhdet')), {})
        assert r['vozrast'] == 0 and r['uroven'] == 0 and r['dir'] == [] and r['adresaty'] == [] and not z.vyzovy, vperedi
    assert [SB.vozrast_pachki(10, 10 + k) for k in (1, 3, 5)] == [0, 0, 0]
    assert SB.vozrast_pachki(10, 10) == 0 and SB.vozrast_pachki(10, 0) == 10
    assert SB.vozrast_pachki(10, 23 * 60 + 50) == 20      # 23:50 при «сейчас» 00:10
    assert SB.vozrast_pachki(10 * 60, 10 * 60 + 6) is None and SB.vozrast_pachki(10 * 60, 21 * 60 + 59) is None      # впереди 6 мин … 11 ч 59 мин — время из будущего
    assert SB.vozrast_pachki(10 * 60, 22 * 60 + 1) == 11 * 60 + 59 and SB.vozrast_pachki(10 * 60, 22 * 60) == 12 * 60      # впереди больше 12 ч — вчера через полночь (возраст 11 ч 59 мин)
    # впереди 30 мин — не разобрано: возраст неизвестен, ❗ нет, строка в печать
    r, _ = prohod(tsv((1, 'c8', 'Z1', 'a', -30, 'zhdet')), {})
    assert r['vozrast'] is None and r['oshibki_formata'] == 1 and any('впереди обхода' in s_ for s_ in r['stroki']) and r['dir'] == []
    # с настоящими пачками рядом: будущая пачка не считается ждущей по возрасту, остальные считаются как обычно
    r, _ = prohod(tsv((1, 'c8', 'Z1', 'a', -30, 'zhdet'), (2, 'a5', 'Z2', 'b', 20, 'zhdet')), {})
    assert r['vozrast'] == 20 and r['uroven'] == 1


def test_isklyuchenie_zapuska_na_otpravke_ne_ronyaet_i_ne_teryaet_sostoyanie():
    class Padayushchij(Zapusk):
        def __call__(self, m, kom, vhod):
            if 'remlab-c8' in kom:
                raise OSError('ssh упал')
            return super().__call__(m, kom, vhod)
    sost = {}
    z = Padayushchij()
    r, _ = prohod(chetyre(), sost, z)
    itogi = {a['kto']: a['itog'] for a in r['adresaty']}
    assert itogi['окно c8'] == 'не дошло (исключение OSError)' and itogi['окно a5'] == 'отправлено'
    assert 'okno c8' not in sost['sbornaya']['opov'] and 'okno a5' in sost['sbornaya']['opov'] and sost['sbornaya']['popytki']['okno c8'] == 1      # c8 — повтор в следующий обход, остальные записаны


def test_vozrast_cherez_polnoch():
    t = datetime.datetime(2026, 12, 31, 0, 5, tzinfo=datetime.timezone.utc).timestamp()
    f = f'@@@MTIME {t - 60}\nsha1\tc8\tZ1 x\t23:50\tzhdet\nsha2\ta5\tZ2 x\t00:01\tzhdet\n'
    r = SB.sbornaya(Zapusk(), zv(f), STROKI, VED, {}, {}, t)
    assert r['vozrast'] == 15 and r['uroven'] == 1


def test_dobavka_pokrytie_mutantov_perekhody_i_sostoyanie():
    # красный CI/зависшая сборка: возраст ❗ при зависшей сборке считается как «сборки нет» (30 мин)
    sost = {'sbornaya': {'sborka_t': {'360': T0 - 46 * 60}}}
    r, _ = prohod(tsv((1, 'c8', 'Z1', 'a', 35, 'zhdet'), (2, 'a5', 'Z2', 'b', 5, 'v_sborke', '360')), sost)
    assert r['uroven'] == 2 and {d[0] for d in r['dir']} == {'sb-dir', 'sb-zavisla'}
    # конфликт ушёл и вернулся — отсчёт «>30 мин» начинается заново
    sost = {}
    k = tsv((1, 'c8', 'Z1', 'a', 10, 'konflikt'))
    prohod(k, sost)
    prohod(tsv(), sost, teper=T0 + 600)
    assert sost['sbornaya']['konf_t'] == {} and 'konf 1' not in sost['sbornaya']['opov']
    r, _ = prohod(k, sost, teper=T0 + 31 * 60)
    assert r['dir'] == [] and len(r['adresaty']) == 1       # заново «первый вид» и заново строка ведущему
    # ❗ по конфликтам: ушёл ниже порога и вернулся в течение 30 мин — пишется сразу (ключ сброшен)
    tri = tsv((1, 'c8', 'Z1', 'a', 10, 'konflikt'), (2, 'a5', 'Z2', 'b', 9, 'konflikt'), (3, 'c7', 'Z3', 'c', 8, 'konflikt'))
    sost, z = {}, Zapusk()
    r, _ = prohod(tri, sost, z)
    O.pisat_direktoru([(d[0], d[1]) for d in r['dir']], z, sost, T0, raz_min=30)
    assert 'sb-konf' in sost
    prohod(tsv(), sost, z, teper=T0 + 300)
    r, _ = prohod(tri, sost, z, teper=T0 + 600)
    assert 'sb-konf' not in sost and [d[0] for d in r['dir']] == ['sb-konf']
    sost, z = {}, Zapusk()
    r, _ = prohod(tri, sost, z)
    O.pisat_direktoru([(d[0], d[1]) for d in r['dir']], z, sost, T0, raz_min=30)
    r, _ = prohod(tri, sost, z, teper=T0 + 300)
    assert O.pisat_direktoru([(d[0], d[1]) for d in r['dir']], z, sost, T0 + 300, raz_min=30)[0][1] == 'недавно писали'      # пока конфликты держатся — раз в 30 мин, не каждый обход
    r, _ = prohod(chetyre(), {})
    tx = {a['kto']: a['tekst'] for a in r['adresaty']}
    assert 'Пачку Z3, Z6 не дробить' in tx['ведущий c2'] and '(окна: c8 Z3, c7 Z6)' in tx['ведущий c2']
    # «снято» — один раз за перегрузку
    sost = {}
    prohod(tsv(*[(i, 'c8', f'Z{i}', f's{i}', 6, 'zhdet') for i in range(8)]), sost)
    prohod(tsv(), sost, teper=T0 + 300)
    r, _ = prohod(tsv(), sost, teper=T0 + 600)
    assert [d[0] for d in r['dir']] == ['sb-snyato'] and sost['sbornaya']['dir_poslan'] is False
    prohod(chetyre(), sost, teper=T0 + 900)
    prohod(tsv(), sost, teper=T0 + 1200)
    r, _ = prohod(tsv(), sost, teper=T0 + 1500)
    assert r['dir'] == [] and r['uroven'] == 0
    # хвосты состояния чистятся: ушедшие пачки не оставляют записей
    sost = {}
    prohod(chetyre(), sost)
    assert sost['sbornaya']['opov'] and 'okno a5' not in sost['sbornaya']['popytki']      # доставлено — счётчик попыток сброшен
    prohod(tsv(), sost, teper=T0 + 300)
    assert sost['sbornaya']['opov'] == {}


def test_avtor_v_sborke_tozhe_zhdet_a_sam_sebe_ne_vedushchij_i_neskolko_pachek_v_odnoj_stroke():
    t = chetyre(avtory=('c8', 'a5', 'c8', 'a5'), dop=[(77, 'a14', 'Z77', 'x', 5, 'v_sborke', '360')])
    r, _ = prohod(t, {})
    assert ('algor', 'work:remlab-a14') in r['ozhidayut']      # пачка только в сборке — автор тоже «ждёт сборную»
    tx = {a['kto']: a['tekst'] for a in r['adresaty']}
    assert 'Пачку Z3, Z5 не дробить' in tx['окно c8'] and 'Пачку Z77 не дробить' in tx['окно a14']
    # автор — он же свой ведущий: строки «ведущему» себе не шлём
    st2 = STROKI + [okno('c1')]
    r2 = SB.sbornaya(Zapusk(), zv(tsv(*[(i, 'c1', f'Z{i}', f's{i}', 6, 'zhdet') for i in range(4)]).replace('@@@MTIME auto', f'@@@MTIME {T0 - 60}')), st2, VED, {}, {}, T0)
    assert [a['kto'] for a in r2['adresaty']] == ['c1 (№4)', 'окно c1']


def test_popytki_ostayutsya_do_poryadka_6_i_c1_ne_poluchil_stroku_povtor_v_sleduyushchij_obhod():
    sost = {}
    z = Zapusk({'common:remlab-c1': 5})
    prohod(chetyre(), sost, z)
    assert 'c1_t' not in sost['sbornaya']
    z2 = Zapusk()
    prohod(chetyre(), sost, z2, teper=T0 + 300)
    assert 'common:remlab-c1' in z2.okna() and sost['sbornaya']['c1_t'] == T0 + 300
    z3 = Zapusk({'common:remlab-c8': 5})
    s3 = {}
    for i in range(10):
        prohod(chetyre(), s3, z3, teper=T0 + 60 * i)
    assert z3.okna().count('common:remlab-c8') == 6      # ровно 6 попыток, потом отступились


def test_fajl_net_stroka_net_pri_prichine_i_ochered_bez_v_v_hod_ne_povod():
    r, _ = prohod('@@@NET\n', {}, hod_tekst=HOD_Q)
    assert r['dir'] and not any('файла очереди c1 нет' in s for s in r['stroki'])
    r, _ = prohod('@@@NET\n', {}, hod_tekst='[11:12] r13 очередь c1 принята, №4\n')
    assert r['dir'] == []       # не «В ОЧЕРЕДЬ c1» — не тот признак


def test_nomer_pachki_so_znakom_nomera():
    r = SB.razbor_tsv('@@@MTIME 1\nsha\tkto\tzadacha\tprinyato_HHMM\tstatus\nabc\tc8\tZ1 x\t11:00\tzhdet\n# комментарий\n')
    assert [x['pachka'] for x in r['rows']] == ['Z1']


# ---------- проводка в main ----------

@pytest.fixture
def glavnyj(tmp_path, monkeypatch):
    """main() без сети: napr.zapusk — подставной, опрос окон — готовый список, состояние и журнал — во временную папку."""
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'napravleniya'))
    import napr
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'pinki.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zhdet.json'))
    monkeypatch.setattr(O, 'opros', lambda zv_, du_nuzhno=(), du=None: ([dict(s) for s in STROKI], []))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED)
    monkeypatch.setattr(O, 'pustaya_ochered_obhoda', lambda *a, **k: ([], None))
    monkeypatch.setattr(O, 'vydacha_obhoda', lambda *a, **k: ([], None))
    monkeypatch.setattr(O, 'z_dvazhdy_obhoda', lambda *a, **k: ([], None))
    monkeypatch.setattr(O, 'git_config_strazh', lambda zv_: None)
    monkeypatch.setattr(O, 'kopii_git', lambda zv_: 0)
    monkeypatch.setattr(O, 'zapisat_snimok', lambda *a, **k: 0)
    class FakeDT(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(T0, tz)
    monkeypatch.setattr(O.datetime, 'datetime', FakeDT)
    vyz = []

    def zapusk(m, kom, vhod, taimaut=60):
        vyz.append((m, kom, vhod))
        if kom == SB.SB_KOM:
            return 0, chetyre().replace('@@@MTIME auto', f'@@@MTIME {T0 - 60}'), ''
        if kom == O.HOD_CMD:
            return 0, '', ''
        return 0, '', ''
    monkeypatch.setattr(napr, 'zapusk', zapusk)
    return dict(vyz=vyz, tmp=tmp_path)


def test_main_kruzhok_shlet_shablon_i_zapisyvaet_sostoyanie(glavnyj, capsys):
    assert O.main([]) == 0
    out = capsys.readouterr().out
    assert 'сборная: уровень 1' in out and '→ c1 (№4): отправлено' in out and '→ окно c8: отправлено' in out
    kom = [k for _, k, _ in glavnyj['vyz']]
    assert any('Ждём сборную c1' in k and 'remlab-c8' in k for k in kom)
    import json
    sost = json.load(open(glavnyj['tmp'] / 'pinki.json', encoding='utf-8'))
    assert sost['sbornaya']['uroven'] == 1 and sost['sbornaya']['opov']['okno c8'] == ['Z3']
    # окна c8/a5/a14/c7 — «ждут сборную»: лестница простоя для них не шла (ключей lest нет)
    assert not [k for k in sost if k.startswith('lest ')]
    n = len(glavnyj['vyz'])
    O.main([])
    assert not [k for _, k, _ in glavnyj['vyz'][n:] if 'Ждём сборную' in k]       # второй обход — без повторов


def test_main_bez_pinkov_pokazyvaet_i_ne_shlet(glavnyj, capsys):
    assert O.main(['--bez-pinkov']) == 0
    out = capsys.readouterr().out
    assert 'сборная: уровень' in out and 'сухо: не шлём' in out and 'Ждём сборную c1' in out
    assert not [k for _, k, _ in glavnyj['vyz'] if 'send-keys' in k] and 'sbornaya' not in (glavnyj['tmp'] / 'pinki.json').read_text(encoding='utf-8')      # kesh ведущих пишет прежний код --bez-pinkov, наше состояние — нет


def test_main_sbornaya_suho_na_fajle_fikstury(glavnyj, capsys, tmp_path):
    f = tmp_path / 'fix.tsv'
    f.write_text('sha\tkto\tzadacha\tprinyato_HHMM\tstatus\nabc\tc8\tZ1 x\t11:10\tzhdet\nabd\ta5\tZ2 x\t11:12\tzhdet\nabe\tc7\tZ3 x\t11:20\tzhdet\nabf\ta14\tZ4 x\t11:25\tzhdet\n', encoding='utf-8')
    assert O.main(['--sbornaya-suho', str(f), '11:30']) == 0
    out = capsys.readouterr().out
    assert 'сборная: уровень 1' in out and 'старшая 20 мин' in out and 'пачка Z1 c8' in out
    assert not [k for _, k, _ in glavnyj['vyz'] if 'send-keys' in k] and not (glavnyj['tmp'] / 'pinki.json').exists()


# ---------- Z180-ochered-s56: общая пачка директора (auto_batch) ----------
# Правило (Astra S52): ровно «≥6 РАЗНЫХ ждущих пачек, каждая СТАРШЕ 60 мин»; ранние пороги c1 (≥4 / ≥15 мин) не меняются.

def s56(starye, svezhie=0, vozrast=61, dop=(), t=T0):
    """starye разных пачек возраста vozrast мин + svezhie пачек по 5 мин (настоящий формат c1)."""
    rows = [(3 + i, f'c{i}', f'Z{700 + i}', f'a{i:02d}000000', vozrast, 'zhdet') for i in range(starye)]
    rows += [(30 + i, f'a{i}', f'Z{800 + i}', f'b{i:02d}000000', 5, 'zhdet') for i in range(svezhie)]
    return tsv(*rows, *dop, t=t)


def avto(tekst, st=None, teper=T0):
    res, _ = prohod(tekst, {'sbornaya': st} if st else {}, teper=teper)
    return res['avto']


def test_s56_pyat_staryh_i_dvadcat_svezhih_ne_zapuskayut():
    a = avto(s56(5, svezhie=20))
    assert a['uslovie'] is False and a['zapusk'] is False and a['vse_starye'] == 5
    # ранний сигнал c1 при этом работает как раньше (≥4 ждущих → уровень 2 при ≥8)
    res, _ = prohod(s56(5, svezhie=20), {})
    assert res['uroven'] == 2 and res['avto']['zapusk'] is False


def test_s56_shest_staryh_zapuskayut_starejshie_pervymi():
    a = avto(s56(6, svezhie=3))
    assert a['uslovie'] is True and a['zapusk'] is True and a['zanyato'] == '' and len(a['starye']) == 6
    assert all(r['vozrast'] == 61 for r in a['starye']) and {r['pachka'] for r in a['starye']} == {f'Z{3 + i}' for i in range(6)}
    a = avto(s56(8))      # восемь старых — в общую пачку не больше SB_AUTO_MAKS, остальные остаются
    assert a['vse_starye'] == 8 and len(a['starye']) == SB.SB_AUTO_MAKS == 6


def test_s56_granica_60_i_61_minuta():
    assert avto(s56(6, vozrast=60))['uslovie'] is False      # ровно час — ещё нет
    assert avto(s56(6, vozrast=61))['uslovie'] is True
    smes = tsv(*[(3 + i, f'c{i}', f'Z{i}', f'a{i:02d}000000', 61, 'zhdet') for i in range(5)], (9, 'c9', 'Z9', 'a09000000', 60, 'zhdet'))
    a = avto(smes)
    assert a['uslovie'] is False and a['vse_starye'] == 5      # пять старше часа и одна ровно час — не шесть
    assert (SB.SB_AUTO_N, SB.SB_AUTO_MIN) == (6, 60)


def test_s56_dubl_odnoj_pachki_ne_schitaetsya_dvazhdy():
    t = s56(5, vozrast=70, dop=[(9, 'c0', 'Z700', 'a00000000', 70, 'zhdet')])      # шестая строка — тот же SHA a00000000, что у первой
    a = avto(t)
    assert a['uslovie'] is False and a['vse_starye'] == 5
    assert avto(s56(5, vozrast=70, dop=[(9, 'c9', 'Z709', 'a09000000', 70, 'zhdet')]))['uslovie'] is True      # а шестая другая — запуск


def test_s56_ne_beryom_pachki_s_nomerom_vmain_i_bez_vremeni():
    # у одной из шести c1 уже расписал сборную (zhdet-381), у другой есть строка v-main — остаётся четыре
    t = tsv(*[(3 + i, f'c{i}', f'Z{700 + i}', f'a{i:02d}000000', 90, 'zhdet') for i in range(4)], (20, 'c4', 'Z720', 'a04000000', 90, 'zhdet', '381'), (21, 'c5', 'Z721', 'a05000000', 90, 'zhdet'), (21, 'c5', 'Z721', 'a05000000', 80, 'v_main'))
    a = avto(t)
    assert a['vse_starye'] == 4 and a['uslovie'] is False
    t2 = s56(5) + 'ccc00000\tc9\tZ99 x\t11:5x\tzhdet\n'      # шестая — время не разобрано: возраст неизвестен, не считаем
    assert avto(t2)['vse_starye'] == 5


def test_s56_c1_uzhe_sobiraet_zapusk_ne_idyot():
    a = avto(s56(6, dop=[(40, 'a14', 'Z999', 'dd0000000', 10, 'v_sborke', '359')]))
    assert a['uslovie'] is True and a['zapusk'] is False and '359' in a['zanyato']


def test_s56_polnoch_vremya_chasy_minuty():
    t = datetime.datetime(2026, 12, 31, 0, 55, tzinfo=datetime.timezone.utc).timestamp()      # 00:55; пачки приняты 23:50…23:54 вчера — 61…65 мин
    rows = [(3 + i, f'c{i}', f'Z{i}', f'a{i:02d}000000', 61 + i, 'zhdet') for i in range(6)]
    assert avto(tsv(*rows, t=t), teper=t)['uslovie'] is True
    assert avto(tsv(*[(3 + i, f'c{i}', f'Z{i}', f'a{i:02d}000000', 60, 'zhdet') for i in range(6)], t=t), teper=t)['uslovie'] is False      # 23:55 → ровно 60
    pyat = [(3 + i, f'c{i}', f'Z{i}', f'a{i:02d}000000', 61 + i, 'zhdet') for i in range(5)] + [(9, 'c9', 'Z9', 'a09000000', 59, 'zhdet')]
    assert avto(tsv(*pyat, t=t), teper=t)['uslovie'] is False      # шестая — 59 мин (23:56)


def test_s56_vremya_s_datoj_tochnyj_vozrast_cherez_sutki():
    t = datetime.datetime(2026, 12, 31, 10, 0, tzinfo=datetime.timezone.utc).timestamp()
    stroki_ = ['sha\tkto\tzadacha\tprinyato\tstatus\tversiya'] + [f'a{i:02d}000000a{i:02d}000000a{i:02d}0000\tc{i}\tZ{700 + i} (PASS)\t2026-12-30 09:30\tzhdet\t{100 + i}' for i in range(6)]
    rez = SB.razbor_tsv('\n'.join(stroki_) + '\n')
    assert len(rez['rows']) == 6 and rez['rows'][0]['versiya'] == '100' and rez['rows'][0]['polnyj'].startswith('a00000000') and rez['rows'][0]['abs_t'] is not None
    res, _ = prohod('\n'.join(stroki_) + '\n', {}, teper=t)
    assert res['avto']['uslovie'] is True and res['avto']['starye'][0]['vozrast'] == 24 * 60 + 30      # 30.12 09:30 → 31.12 10:00: 24 ч 30 мин
    # то же время без даты («09:30») показало бы 30 мин и пачка считалась бы свежей: дата делает возраст точным
    assert SB.vozrast_pachki(10 * 60, 9 * 60 + 30) == 30
    budushchee = ['sha\tkto\tzadacha\tprinyato\tstatus', 'a00000000\tc0\tZ1 x\t2027-01-02 11:30\tzhdet']
    assert SB.sbornaya(lambda *a: 0, zv('@@@MTIME %d\n' % (t - 60) + '\n'.join(budushchee) + '\n'), STROKI, VED, {}, {}, t)['rows'][0]['vozrast'] is None


def test_s56_nomer_sleduyushchij_i_schyotchik_sostoyaniya():
    a = avto(s56(6, dop=[(50, 'c1', 'Z950', 'ee0000000', 5, 'v_main', '380'), (51, 'c2', 'Z951', 'ee1000000', 5, 'zhdet', '379')]))
    assert a['nomer'] == 381
    assert avto(s56(6))['nomer'] == 1      # номеров в файле нет
    assert avto(s56(6), st={'auto_posl': 400})['nomer'] == 401      # счётчик состояния не даёт номеру повториться, даже когда файл «забыл» резерв


def test_s56_obyavlenie_tekst_i_adresaty():
    tx = SB.tekst_obshchej(381, ['Z1', 'Z2', 'Z3'])
    assert 'общую пачку №381: Z1, Z2, Z3' in tx and 'Повторно эти SHA не отправлять' in tx and 'c1' in tx
    pachki = [dict(okno='c8'), dict(okno='a5'), dict(okno='c8')]
    ad = SB.adresaty_obshchej(STROKI, VED, pachki)
    imena = [a[3] for a in ad]
    assert imena[:7] == [f'ведущий №{n} {O.korotkoe(VED[str(n)][1])}' for n in range(1, 8)]      # все семь ведущих первыми
    assert imena[7:] == ['окно c8'] and len({a[0] for a in ad}) == len(ad)      # затем авторы без повторов; a5 — это ведущий №7, второй раз не пишем
