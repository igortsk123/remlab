"""Z4407 (p21, напр. 1): 01.01 21:15 пул «выдал Z4045 двум окнам за один круг» и выключился сам; 1 ч 40 мин никто ничего не выдавал (~20 окон простаивали).
Разбор по журналу очереди: r27 взяла Z4045 и за 12 с освободила («зависимость №037 не принята»), повтор круга (POVTOR_V_KRUGE) выдал её r38 — ДУБЛЯ (двух окон сразу) не было.
Две починки, обе проверяются на настоящей очереди (SQLite во временной папке) и настоящем журнале пула; подставные — только ssh/tmux:
(1) pul_merilo.dubli_nastoyashchie: выдача второму окну после того, как первое Z отдало (osvobozhdena/sdana/vozvrashchena/snyata между выдачами), — не дубль; настоящий дубль (нет события между выдачами) — по-прежнему откат;
(2) obhod_rabochie.pul_otkat_direktoru: пул выключился сам — ❗ сразу вставкой в окно директора (не только в ХОД), сбой отправки — повтор, пока выключен — напоминание раз в 30 мин, включили — сброс;
Замечание вне правки (в отчёт ведущему): автобудильник Z4333 разбудил Z4045 при принятой одной Z3854, хотя в причине паузы был ещё «№037» (Z4044, не принята) — тест test_bez_usloviy_budit r13 это поведение закрепляет, решение за ведущим."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import kto as KTO  # noqa: E402
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import pul_merilo as PM  # noqa: E402
import puls  # noqa: E402
import raspredelenie_okon as R  # noqa: E402

T0 = 1798838101      # 01.01.2027 21:15:01 UTC — начало круга из журнала пула


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    monkeypatch.setattr(KTO, 'iz_plana', lambda plan=None: 'common')      # окно директора — общий «common:tg-remlab», план репозитория не читаем
    return tmp_path


@pytest.fixture
def c():
    c = Q.otkryt()
    Q.dobavit(c, 'Z900', 3, kto='c2', prioritet=5, tekst='задача Z900', teper=T0 - 600)
    return c


def vzyat(c, okno, t):
    return Q.vzyat_z(c, okno, 'Z900', teper=t, metka=Q.METKA_VYDACHA)


def rows_dvum(*okna):
    return [dict(okno=f'router рабочие:{o}', z='Z900', z_nazn='Z900', nazn=True, itog='выдана') for o in okna]


STROKI = [dict(mashina='router', okno='рабочие:r27'), dict(mashina='router', okno='рабочие:r38')]
SVODKA = dict(kandidatov=2, gotovyh=1, nazn=2, vkl=True)


def zapis(c, okna=('r27', 'r38')):
    return PM.zapis_kruga(rows_dvum(*okna), STROKI, {}, SVODKA, c, T0 + 150)


def prichiny(zap):
    return PM.proverka(zap, [])[0]


# ───────────── (1) дубль — только одновременная выдача двум окнам ─────────────
def test_vtoraya_vydacha_posle_osvobozhdeniya_pervym_oknom_ne_dubl(c):
    vzyat(c, 'r27', T0)
    Q.osvobodit(c, 'Z900', 'r27', 'зависимость №037 не принята; вернуть после её принятия', teper=T0 + 132)
    vzyat(c, 'r38', T0)      # t выдачи — начало круга, как в журнале (освобождение записано настоящим временем): порядок — по id
    zap = zapis(c)
    assert zap['dubli'] == [] and zap['vydano'] == 2
    assert prichiny(zap) == []


def test_nastoyashchij_dubl_bez_osvobozhdeniya_po_prezhnemu_otkat(c):
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, 'r27', 'vzyata', 'vydacha'))
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, 'r38', 'vzyata', 'vydacha'))
    c.commit()
    zap = zapis(c)
    assert zap['dubli'] == ['Z900']
    assert any('дубль: Z900' in p for p in prichiny(zap))


@pytest.mark.parametrize('dejstvie', ['sdana', 'vozvrashchena', 'snyata', 'osvobozhdena'])
def test_lyuboe_snyatie_mezhdu_vydachami_zakonno(c, dejstvie):
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, 'r27', 'vzyata', 'vydacha'))
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0 + 5, 'Z900', 3, 'r27', dejstvie, ''))
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, 'r38', 'vzyata', 'vydacha'))
    c.commit()
    assert zapis(c)['dubli'] == []


def test_dubl_iz_treh_vydach_osvobozhdeno_tolko_mezhdu_pervoj_i_vtoroj_nastoyashchij(c):
    for kto, d in (('r27', 'vzyata'), ('r27', 'osvobozhdena'), ('r38', 'vzyata'), ('r40', 'vzyata')):      # между второй и третьей выдачей снятия нет
        c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, kto, d, 'vydacha'))
    c.commit()
    zap = PM.zapis_kruga(rows_dvum('r27', 'r38', 'r40'), STROKI, {}, SVODKA, c, T0 + 150)
    assert zap['dubli'] == ['Z900']


def test_dubl_iz_treh_vydach_osvobozhdeno_tolko_mezhdu_vtoroj_i_tretyej_nastoyashchij(c):
    for kto, d in (('r27', 'vzyata'), ('r38', 'vzyata'), ('r38', 'osvobozhdena'), ('r40', 'vzyata')):      # первая и вторая выдачи — одновременно
        c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, kto, d, 'vydacha'))
    c.commit()
    assert PM.zapis_kruga(rows_dvum('r27', 'r38', 'r40'), STROKI, {}, SVODKA, c, T0 + 150)['dubli'] == ['Z900']


def test_dubl_iz_treh_vydach_osvobozhdeno_mezhdu_vsemi_zakonno(c):
    for kto, d in (('r27', 'vzyata'), ('r27', 'osvobozhdena'), ('r38', 'vzyata'), ('r38', 'osvobozhdena'), ('r40', 'vzyata')):
        c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, kto, d, 'vydacha'))
    c.commit()
    assert PM.zapis_kruga(rows_dvum('r27', 'r38', 'r40'), STROKI, {}, SVODKA, c, T0 + 150)['dubli'] == []


def test_osvobozhdenie_drugoj_zadachi_ne_spasaet(c):
    Q.dobavit(c, 'Z901', 3, kto='c2', prioritet=5, tekst='другая', teper=T0 - 600)
    vzyat(c, 'r27', T0)
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0 + 5, 'Z901', 3, 'r27', 'osvobozhdena', ''))
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, 'r38', 'vzyata', 'vydacha'))
    c.commit()
    assert zapis(c)['dubli'] == ['Z900']


def test_bez_bazy_i_bez_tablicy_dubl_schitaetsya_po_prezhnemu():
    import sqlite3
    assert PM.dubli_nastoyashchie(None, {'Z900': 2}) == ['Z900']
    assert PM.dubli_nastoyashchie(sqlite3.connect(':memory:'), {'Z900': 2}) == ['Z900']      # таблицы sobytiya нет
    assert PM.dubli_nastoyashchie(sqlite3.connect(':memory:'), {}) == []


def test_v_zhurnale_ocheredi_net_dvuh_vydach_dubl_ostaetsya(c):
    zap = zapis(c)      # события выдач в базе не писались — не доказано, что первое окно Z отдало
    assert zap['dubli'] == ['Z900']


# ───────────── (2) самовыключение пула — сразу в окно директора ─────────────
class Run:
    """Подставной subprocess.run: запоминает команду и вставляемый текст."""

    def __init__(self, rc=0):
        self.rc, self.vyzovy = rc, []

    def __call__(self, cmd, **kw):
        self.vyzovy.append((cmd, kw.get('input')))
        return type('R', (), dict(returncode=self.rc, stdout='', stderr=''))()


def otkat_rows(c):
    """Настоящий откат пула: дубль без освобождения → PM.krug пишет `off` и строку «пул: откат» с ❗."""
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, 'r27', 'vzyata', 'vydacha'))
    c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)", (T0, 'Z900', 3, 'r38', 'vzyata', 'vydacha'))
    c.commit()
    return PM.krug(rows_dvum('r27', 'r38'), STROKI, {}, SVODKA, c, T0 + 150, False)


def test_samovyklyuchenie_ot_nastoyashchego_kruga_srazu_v_okno_direktora(c, mir):
    rows = otkat_rows(c)
    assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'off'
    run, sost = Run(), {}
    itogi = O.pul_otkat_direktoru(rows, sost, T0 + 150, run=run)
    assert len(run.vyzovy) == 1 and 'ПУЛ ВЫКЛЮЧЕН САМ' in run.vyzovy[0][1] and 'Z900' in run.vyzovy[0][1]
    assert itogi and itogi[0][1] == 'вставлено в окно директора'
    assert run.vyzovy[0][0][:1] == ['ssh'] and 'common@192.168.0.45' in run.vyzovy[0][0]      # окно директора на common по kto.py
    assert sost['pul-otkat-poslano'] == float(T0 + 150)


def test_bez_otkata_nichego_ne_shlem(c):
    run = Run()
    rows = [dict(okno='router рабочие:r27', itog='выдана', hod=None)]
    assert O.pul_otkat_direktoru(rows, {}, T0, run=run) == [] and run.vyzovy == []


def test_stroka_otkata_bez_znaka_avarii_ne_shlem():
    run = Run()
    rows = [dict(okno='пул: откат', itog='в боевом режиме пул выключился бы сам: дубль', hod='справка без знака аварии')]
    assert O.pul_otkat_direktoru(rows, {}, T0, run=run) == [] and run.vyzovy == []


def test_karantin_ne_vyklyuchenie_ne_shlem():
    run = Run()
    rows = [dict(okno='пул: карантин', itog='…', hod='❗ ПУЛ: пара выдана повторно — в карантин на 60 мин')]
    assert O.pul_otkat_direktoru(rows, {}, T0, run=run) == [] and run.vyzovy == []


def test_suhoj_obhod_ne_shlet():
    run = Run()
    rows = [dict(okno='пул: откат', itog='…', hod='❗ ПУЛ ВЫКЛЮЧЕН САМ: дубль')]
    assert O.pul_otkat_direktoru(rows, {}, T0, suho=True, run=run) == [] and run.vyzovy == []


OTKAT = [dict(okno='пул: откат', itog='ПУЛ ВЫКЛЮЧЕН САМ: дубль: Z900', hod='❗ ПУЛ ВЫКЛЮЧЕН САМ (откат по мерилу, Astra п.5): дубль: Z900 выдана нескольким окнам за один круг.')]


def test_ne_doshlo_povtor_v_sleduyushchij_obhod_bez_novoj_strochki():
    run, sost = Run(rc=5), {}
    it = O.pul_otkat_direktoru(OTKAT, sost, T0, run=run)
    assert 'не дошло' in it[0][1] and sost['pul-otkat-poslano'] == 0.0
    run2 = Run()
    it2 = O.pul_otkat_direktoru([], sost, T0 + 300, pul_vkl=False, run=run2)      # строки отката больше нет, пул выключен — повтор той же строки
    assert len(run2.vyzovy) == 1 and it2[0][1] == 'вставлено в окно директора' and 'ПУЛ ВЫКЛЮЧЕН САМ' in run2.vyzovy[0][1]
    assert O.pul_otkat_direktoru([], sost, T0 + 600, pul_vkl=False, run=run2) == [] and len(run2.vyzovy) == 1      # дошло — до напоминания тихо


def test_napominanie_raz_v_30_minut_poka_pul_vyklyuchen():
    run, sost = Run(), {}
    O.pul_otkat_direktoru(OTKAT, sost, T0, run=run)
    assert O.pul_otkat_direktoru([], sost, T0 + 29 * 60, pul_vkl=False, run=run) == [] and len(run.vyzovy) == 1
    it = O.pul_otkat_direktoru([], sost, T0 + 31 * 60, pul_vkl=False, run=run)
    assert len(run.vyzovy) == 2 and 'ВСЁ ЕЩЁ ВЫКЛЮЧЕН' in run.vyzovy[1][1] and 'уже 31 мин' in run.vyzovy[1][1] and 'Z900' in run.vyzovy[1][1] and it
    assert O.pul_otkat_direktoru([], sost, T0 + 50 * 60, pul_vkl=False, run=run) == [] and len(run.vyzovy) == 2      # следующее напоминание — через 30 мин после предыдущего


def test_pul_vklyuchili_sostoyanie_sbrasyvaetsya():
    run, sost = Run(), {}
    O.pul_otkat_direktoru(OTKAT, sost, T0, run=run)
    assert O.pul_otkat_direktoru([], sost, T0 + 40 * 60, pul_vkl=True, run=run) == [] and len(run.vyzovy) == 1
    assert not any(k.startswith('pul-otkat') for k in sost)
    assert O.pul_otkat_direktoru([], sost, T0 + 100 * 60, pul_vkl=False, run=run) == [] and len(run.vyzovy) == 1      # включён и снова выключен без новой строки отката — не напоминаем чужое


def test_napominanie_chitaet_fajl_vklyucheniya_kogda_pul_vkl_ne_zadan(mir):
    run, sost = Run(), {}
    O.pul_otkat_direktoru(OTKAT, sost, T0, run=run)
    (mir / 'pul.txt').write_text('off\n', encoding='utf-8')
    O.pul_otkat_direktoru([], sost, T0 + 31 * 60, run=run)
    assert len(run.vyzovy) == 2
    (mir / 'pul.txt').write_text('on\n', encoding='utf-8')
    O.pul_otkat_direktoru([], sost, T0 + 70 * 60, run=run)
    assert len(run.vyzovy) == 2 and 'pul-otkat-t' not in sost


def test_pul_otkat_podklyuchen_v_obhod_posle_vydachi():
    src = open(os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'obhod_rabochie.py'), encoding='utf-8').read()
    i = src.index("vyd_rows, vyd_oshibka = vydacha_obhoda(")
    j = src.index("print('РЕЖИМ ВЫДАЧИ: '", i)
    assert 'pul_otkat_direktoru(vyd_rows, sost, teper)' in src[i:j]
    assert puls.stroka_direktoru      # тот же путь, что пульс и авто-Астра
