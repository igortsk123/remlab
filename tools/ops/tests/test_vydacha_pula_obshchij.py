"""Z180-ochered-s23 (c7; Astra п.4–5): общий пул окон — чужая работа, когда своей нет; окно после сдачи — снова родное (okna.yaml); №3 — только с отметкой «файлы»; не ведущим и не своя приёмка;
мерило за 30 мин / 6 кругов и ОТКАТ (пул выключается сам). Настоящая очередь (SQLite во временной папке), настоящий расчёт и пул; подставные — tmux/ssh и время. Живое ~/.local и живая очередь не трогаются."""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import pul_merilo as PM  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def krug(c, stroki, vkl=('3', '2'), teper=None, suho=False, rc=0, calls=None, konf=KONF, karta=None, sost=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return rc

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {} if sost is None else sost, teper or _t(7, 30), suho=suho, vkl=set(vkl), Q=Q, c=c, konf=konf, resursy=RES, karta=karta)


def obh(stroki, teper=None, suho=False, rc=0, calls=None):
    calls = [] if calls is None else calls
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': (calls.append((m, k)), rc)[1]  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, HOD_TIHIJ, None if suho else zp, zv, {}, teper or _t(7, 30), suho=suho)


def dobavit(c, z, napr, tekst=None, kto='c2', prioritet=5):
    Q.dobavit(c, z, napr, kto=kto, prioritet=prioritet, tekst=tekst if tekst is not None else f'задача {z}')


def sost_z(c):
    return {r['z']: r['sost'] for r in Q.spisok(c)}


def vydano(rows):
    return [r for r in rows if r['itog'] == 'выдана']


def merilo(rows):
    return [r['itog'] for r in rows if r['okno'] == 'пул: мерило']


def zhurnal(mir):
    p = mir / 'pul-zhurnal.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


# ───────────── чужая работа, когда своей нет; окно после сдачи снова родное ─────────────
KARTA2 = {('algor', 'a1'): dict(rol='rabochij', napr='2')}


def test_okno_beryot_chuzhuyu_zadachu_kogda_svoej_net_i_posle_sdachi_snova_rodnoe(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)
    rows = krug(c, [okno_s(A(1), n='2')], karta=KARTA2)
    assert [r['z'] for r in vydano(rows)] == ['Z300'] and sost_z(c)['Z300'] == 'vzyata'      # у №2 работы нет — окно №2 берёт задачу №3
    assert krug(c, [okno_s(A(1), n='2')], karta=KARTA2, teper=_t(7, 40)) is not None and sost_z(c) == {'Z300': 'vzyata'}      # пока занято — ничего не получает
    Q.sdat(c, 'Z300', 'a1', 'ok', teper=int(_t(7, 45)))
    dobavit(c, 'Z200', 2)
    dobavit(c, 'Z301', 3)
    rows = krug(c, [okno_s(A(1), n='2')], karta=KARTA2, teper=_t(8, 0))
    assert [r['z'] for r in vydano(rows)] == ['Z200']      # после сдачи окно снова родное: сперва работа №2, а не следующая №3


def test_zadacha_v_rabote_u_drugogo_okna_ne_vydayotsya_dvazhdy(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)
    st = [okno_s(A(1), n='2'), okno_s(A(8), n='2')]
    karta = {('algor', 'a1'): dict(rol='rabochij', napr='2'), ('algor', 'a8'): dict(rol='rabochij', napr='2')}
    assert len(vydano(krug(c, st, karta=karta))) == 1
    assert vydano(krug(c, st, karta=karta, teper=_t(7, 40))) == []
    assert [r['ispolnitel'] for r in Q.spisok(c) if r['sost'] == 'vzyata'] and len([r for r in Q.spisok(c) if r['sost'] == 'vzyata']) == 1


# ───────────── №3 — чужому окну только с отметкой «файлы» ─────────────
def test_konfig_vneshnee_s_fajlami_proverka_i_umolchanie():
    assert R.proverit_konfig({})['vneshnee_s_fajlami'] == []
    assert R.proverit_konfig({'vneshnee_s_fajlami': [3, '3', 1]})['vneshnee_s_fajlami'] == ['1', '3']
    for plokho in ('3', [9], [None], {'3': 1}):
        with pytest.raises(ValueError):
            R.proverit_konfig({'vneshnee_s_fajlami': plokho})


def test_nomer_3_chuzhomu_oknu_tolko_s_otmetkoj_fajly(mir):
    konf = R.proverit_konfig({'vneshnee_s_fajlami': [3]})
    c = Q.otkryt()
    dobavit(c, 'Z300', 3, tekst='без отметки')
    rows = krug(c, [okno_s(A(1), n='2')], karta=KARTA2, konf=konf)
    assert vydano(rows) == [] and sost_z(c)['Z300'] == 'gotova'
    c.execute("UPDATE zadachi SET tekst='правка: файлы: tools/direktor/a.py' WHERE z='Z300'")
    assert [r['z'] for r in vydano(krug(c, [okno_s(A(1), n='2')], karta=KARTA2, konf=konf, teper=_t(7, 40)))] == ['Z300']
    res = R.raspredelit([dict(z='Z301', napr=3, sost='gotova', prioritet=5, id=1, tekst='без отметки')], [okno_s(A(1), n='2')], VED7, RES, konf)
    assert res['naznacheniya'] == [] and res['otkazy'] and 'файлы' in res['otkazy'][0][1]


def test_svoyo_okno_nomera_3_beryot_zadachu_bez_otmetki_dazhe_pri_pravile(mir):
    konf = R.proverit_konfig({'vneshnee_s_fajlami': [3]})
    c = Q.otkryt()
    dobavit(c, 'Z300', 3, tekst='без отметки')
    assert [r['z'] for r in vydano(krug(c, [okno_s(A(1), n='3')], konf=konf))] == ['Z300']


def test_pravilo_fajlov_ne_trogaet_drugie_napravleniya(mir):
    konf = R.proverit_konfig({'vneshnee_s_fajlami': [3]})
    c = Q.otkryt()
    dobavit(c, 'Z500', 5, tekst='без отметки')
    assert [r['z'] for r in vydano(krug(c, [okno_s(A(1), n='2')], vkl=('all',), karta=KARTA2, konf=konf))] == ['Z500']


# ───────────── ведущим и своя приёмка ─────────────
def test_okno_vedushchego_ne_poluchaet_zadachu(mir):
    c = Q.otkryt()
    dobavit(c, 'Z200', 2)
    rows = krug(c, [okno_s(A(2), n='2')])
    assert vydano(rows) == [] and sost_z(c) == {'Z200': 'gotova'}
    karta = {('algor', 'a7'): dict(rol='vedushchij', napr='7')}
    assert vydano(krug(c, [okno_s(A(7), n='7')], karta=karta, vkl=('all',))) == [] and sost_z(c) == {'Z200': 'gotova'}


def test_svoyu_priemku_okno_ne_beryot_a_drugoe_beryot(mir):
    c = Q.otkryt()
    dobavit(c, 'Z500', 3)
    Q.vzyat_z(c, 'a1', 'Z500', teper=1000)
    Q.sdat(c, 'Z500', 'a1', 'ok', teper=1001)
    Q.dobavit(c, 'Z500-priemka', 3, kto='obhod', tekst='[приёмка] Z500', teper=1002)
    assert vydano(krug(c, [okno_s(A(1))])) == []      # автор приёмку своей сдачи не получает
    assert [r['okno'] for r in vydano(krug(c, [okno_s(A(8))], teper=_t(7, 40)))] == ['algor work:remlab-a8']


# ───────────── Z4324: отсев кодом limit — «ждёт: лимит проверяющих A/L», а не «нужно новое окно» ─────────────
def _itogi(rows):
    return [r['itog'] for r in rows]


def test_otsev_limitom_pishet_zhdet_limit_a_ne_novoe_okno(mir, monkeypatch):
    c = Q.otkryt()
    dobavit(c, 'Z600', 3)
    monkeypatch.setattr(Q, 'dopusk_okna', lambda *a, **k: (False, 'limit'))
    monkeypatch.setattr(Q, 'priemka_aktivno_limit', lambda c_, spisok=None: (25, 25))
    rows = krug(c, [okno_s(A(8))])
    it = _itogi(rows)
    assert vydano(rows) == []
    assert any(i.startswith('ждёт: лимит проверяющих 25/25') and 'направление 3' in i for i in it)
    assert not any(i.startswith('нужно новое окно') for i in it)


def test_otsev_drugim_kodom_prosba_novogo_okna_ostayotsya_a_zhdet_limit_net(mir, monkeypatch):
    c = Q.otkryt()
    dobavit(c, 'Z601', 3)
    monkeypatch.setattr(Q, 'dopusk_okna', lambda *a, **k: (False, 'avtor'))
    it = _itogi(krug(c, [okno_s(A(8))]))
    assert any(i.startswith('нужно новое окно: направление 3') for i in it)
    assert not any(i.startswith('ждёт: лимит проверяющих') for i in it)


def test_bez_otseva_okno_beryot_zadachu_ni_zhdet_limit_ni_prosby(mir):
    c = Q.otkryt()
    dobavit(c, 'Z602', 3)
    rows = krug(c, [okno_s(A(8))])
    it = _itogi(rows)
    assert [r['okno'] for r in vydano(rows)] == ['algor work:remlab-a8']
    assert not any(i.startswith('ждёт: лимит проверяющих') or i.startswith('нужно новое окно') for i in it)



# ───────────── мерило ─────────────
def test_merilo_posle_boevogo_kruga_pishet_zhurnal_i_stroku(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)
    dobavit(c, 'Z301', 3)
    rows, osh = obh([okno_s(A(1)), okno_s(A(8))])
    assert osh is None and len(vydano(rows)) == 2
    m = merilo(rows)
    assert len(m) == 1 and 'выдано 2 из 2 назначенных (100 %)' in m[0] and 'окон с объяснённым результатом 100 %' in m[0] and 'дублей 0, петель 0, вторых активных 0, назначений ведущим 0' in m[0] and 'НИЖЕ' not in m[0]
    z = zhurnal(mir)
    assert len(z) == 1 and z[0]['okon'] == 2 and z[0]['s_rez'] == 2 and z[0]['nazn'] == 2 and z[0]['vydano'] == 2 and z[0]['vkl'] is True and z[0]['dubli'] == [] and len(z[0]['pary']) == 2
    assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'on'


def test_merilo_suho_ne_pishet_zhurnal_i_pul_ne_vyklyuchaet(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)
    rows, osh = obh([okno_s(A(1))], suho=True)
    assert osh is None and '(сухо — журнал не пишется)' in merilo(rows)[0] and zhurnal(mir) == []
    assert sost_z(c) == {'Z300': 'gotova'}


def test_okna_bez_rezultata_ponizhayut_dolyu_i_pokazyvayut_nenormu():
    zap = dict(t=1, okon=4, s_rez=3, kand=2, gotovyh=2, nazn=4, popytok=4, vkl=True, vydano=3, dubli=[], ved=[], vtoraya=[], pary=['a z1', 'b z2', 'c z3'])
    prich, m = PM.proverka(zap, [])
    assert prich == [] and m['dolya_rez'] == 0.75 and m['dolya_vyd'] == 0.75
    assert any('75 % < 100 %' in x for x in m['nenorma']) and any('< 90 %' in x for x in m['nenorma'])
    assert 'НИЖЕ НОРМЫ' in PM.stroka_merila(m, False)


def test_vosem_okon_trebuyut_semi_vydach():
    def k(n, v):
        return dict(t=1, okon=8, s_rez=8, kand=8, gotovyh=8, nazn=n, popytok=n, vkl=True, vydano=v, dubli=[], ved=[], vtoraya=[], pary=[f'o{i} z{i}' for i in range(v)])
    assert not any('меньше 7' in x for x in PM.proverka(k(8, 7), [])[1]['nenorma'])
    assert any('меньше 7' in x for x in PM.proverka(k(8, 6), [])[1]['nenorma'])
    assert not any('меньше 7' in x for x in PM.proverka(k(7, 5), [])[1]['nenorma'])


# ───────────── откат ─────────────
def zap0(**kw):
    d = dict(t=1000, okon=2, s_rez=2, kand=2, gotovyh=2, nazn=2, popytok=2, vkl=True, vydano=2, dubli=[], ved=[], vtoraya=[], pary=['a Z1', 'b Z2'])
    d.update(kw)
    return d


@pytest.mark.parametrize('kw,slovo', [(dict(dubli=['Z1']), 'дубль'), (dict(ved=['algor work:remlab-a2']), 'ведущего'), (dict(vtoraya=['a1']), 'две активные')])
def test_pervyj_dubl_vedushchij_vtoraya_aktivnaya_trebuyut_otkata(kw, slovo):
    prich, _ = PM.proverka(zap0(**kw), [])
    assert len(prich) == 1 and slovo in prich[0]
    assert PM.proverka(zap0(), [])[0] == []


def test_petlya_para_okno_z_dvazhdy_v_okne_merila():
    prich, _ = PM.proverka(zap0(pary=['a Z1']), [zap0(pary=['a Z1', 'b Z2'])])
    assert len(prich) == 1 and 'петля' in prich[0] and 'a Z1' in prich[0]
    assert PM.proverka(zap0(pary=['a Z3']), [zap0(pary=['a Z1', 'b Z2'])])[0] == []


def test_dva_kruga_podryad_bez_vydach_otkat_a_odin_ili_vydano_ili_vykl_net():
    pusto = dict(vydano=0, pary=[])
    assert PM.proverka(zap0(**pusto), [])[0] == []      # один круг — рано
    prich, _ = PM.proverka(zap0(**pusto), [zap0(**pusto)])
    assert len(prich) == 1 and 'два круга подряд без выдач' in prich[0]
    assert PM.proverka(zap0(**pusto), [zap0()])[0] == []      # прежний круг выдавал
    assert PM.proverka(zap0(**pusto), [zap0(vkl=False, **pusto)])[0] == []      # выдача направлений выключена — пул «сухой», это не отказ
    assert PM.proverka(zap0(nazn=0, **pusto), [zap0(nazn=0, **pusto)])[0] == []      # назначать было нечего — не «свободные окна и задачи»


def staraya_baza_dve_aktivnye(put):
    d = sqlite3.connect(put)
    d.executescript(Q.SCHEMA)
    d.execute("INSERT INTO zadachi (z, napr, sost, ispolnitel, sozd_t) VALUES ('Z1', 3, 'vzyata', 'a1', 1), ('Z2', 3, 'vzyata', 'a1', 2), ('Z3', 3, 'gotova', NULL, 3)")
    d.commit()
    d.close()


def test_vtoraya_aktivnaya_vyklyuchaet_pul_sam_i_pishet_v_hod(mir):
    staraya_baza_dve_aktivnye(os.environ['OCHERED_DB'])
    rows, osh = obh([okno_s(A(8))])
    assert osh is None
    otk = [r for r in rows if r['okno'] == 'пул: откат']
    assert len(otk) == 1 and otk[0]['itog'].startswith('ПУЛ ВЫКЛЮЧЕН САМ') and 'две активные' in otk[0]['itog']
    assert otk[0]['hod'].startswith('❗ ПУЛ ВЫКЛЮЧЕН САМ') and 'printf on >' in otk[0]['hod']
    assert (mir / 'pul.txt').read_text(encoding='utf-8') == 'off\n' and not R.pul_vkluchen()
    assert obh([okno_s(A(8))], teper=_t(7, 40))[0] is None      # пул выключен — прежняя выдача
    c = Q.otkryt_chtenie(os.environ['OCHERED_DB'])
    assert {r['z']: r['sost'] for r in c.execute('SELECT z, sost FROM zadachi')} == {'Z1': 'vzyata', 'Z2': 'vzyata', 'Z3': 'gotova'}      # закрепления в очереди после отката на месте
    assert zhurnal(mir)[-1]['otkat'] == int(_t(7, 30))


def test_suho_otkat_ne_vyklyuchaet_a_pokazyvaet(mir):
    staraya_baza_dve_aktivnye(os.environ['OCHERED_DB'])
    rows, osh = obh([okno_s(A(8))], suho=True)
    assert osh is None and any(r['okno'] == 'пул: откат' and r['itog'].startswith('в боевом режиме пул выключился бы сам') for r in rows)
    assert (mir / 'pul.txt').read_text(encoding='utf-8') == 'on\n' and zhurnal(mir) == []


def test_dva_kruga_bez_dostavki_vyklyuchayut_pul(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)
    rows, _ = obh([okno_s(A(1))], rc=4)      # окна нет в tmux — не дошло
    assert not [r for r in rows if r['okno'] == 'пул: откат'] and R.pul_vkluchen()
    rows, _ = obh([okno_s(A(1))], rc=4, teper=_t(7, 40))
    otk = [r for r in rows if r['okno'] == 'пул: откат']
    assert len(otk) == 1 and 'два круга подряд без выдач' in otk[0]['itog'] and not R.pul_vkluchen()
    assert sost_z(c) == {'Z300': 'gotova'}


def test_posle_otkata_i_povtornogo_vklyucheniya_staryj_zhurnal_ne_otkatyvaet_srazu(mir):
    PM.zapisat(zap0(t=int(_t(7, 20)), vydano=0, pary=[]))
    PM.zapisat(dict(otkat=int(_t(7, 25)), prichina='x'))
    assert PM.chitat(_t(7, 30)) == []
    PM.zapisat(zap0(t=int(_t(7, 28))))
    assert [d['t'] for d in PM.chitat(_t(7, 30))] == [int(_t(7, 28))]


def test_chitat_zhurnal_okno_30_minut_6_krugov_i_bitye_stroki(mir):
    for i in range(8):
        PM.zapisat(zap0(t=int(_t(7, 0)) + i * 60))
    with open(os.environ['PUL_ZHURNAL'], 'a', encoding='utf-8') as f:
        f.write('мусор\n[1]\n')
    PM.zapisat(zap0(t=int(_t(5, 0))))      # слишком давно
    chet = PM.chitat(_t(7, 12))
    assert len(chet) == 6 and chet[-1]['t'] == int(_t(7, 0)) + 7 * 60 and chet[0]['t'] == int(_t(7, 0)) + 2 * 60
    assert all(d['t'] >= int(_t(7, 12)) - 30 * 60 for d in chet)
    assert PM.chitat(_t(9, 0)) == [] and PM.chitat(_t(7, 12), put=str(mir / 'net.jsonl')) == []


def test_vykl_pul_pishet_off_atomarno_i_otchityvaetsya_ob_oshibke(mir, tmp_path):
    assert PM.vykl_pul() == '' and (mir / 'pul.txt').read_text(encoding='utf-8') == 'off\n'
    assert [p.name for p in mir.iterdir() if '.tmp' in p.name] == []
    bad = tmp_path / 'fajl'
    bad.write_text('x', encoding='utf-8')
    assert PM.vykl_pul(str(bad / 'pul.txt')) != ''      # «папка» — файл: ошибка текстом, а не исключением


def test_sboj_merila_ne_roniyaet_krug_i_pokazyvaetsya(mir, monkeypatch):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)

    def plokho(*a, **k):
        raise RuntimeError('журнал недоступен')
    monkeypatch.setattr(PM, 'krug', plokho)
    rows, osh = obh([okno_s(A(1))])
    assert osh is None and [r['z'] for r in vydano(rows)] == ['Z300'] and any(r['itog'].startswith('мерило не посчитано: RuntimeError') for r in rows)


def test_vydacha_obhoda_stroki_meril_ne_lomayut_vyvod_obhoda(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    rows, osh = O.vydacha_obhoda([okno_s(A(1))], VED7, {}, HOD_TIHIJ, lambda m, k, v='': 0, {}, _t(7, 30), zapusk_vyvod=zv)
    assert osh is None and len(vydano(rows)) == 1 and merilo(rows) and all({'okno', 'napr', 'itog'} <= set(r) for r in rows)


# ───────────── добавки по выжившим мутантам ─────────────
def test_vtorye_aktivnye_ne_schitaet_zadachu_s_prichinoj_zhdu(mir):
    c = Q.otkryt()
    dobavit(c, 'Z1', 3)
    dobavit(c, 'Z2', 3)
    Q.vzyat_z(c, 'a1', 'Z1', teper=1000)
    Q.zhdet(c, 'Z1', 'a1', 'ЖДУ сборку c1', teper=1001)
    Q.vzyat_z(c, 'a1', 'Z2', teper=1002)      # у окна одна «жду» и одна рабочая — законно
    assert PM.vtorye_aktivnye(c) == []
    c.execute('DROP INDEX IF EXISTS u_okno_aktivnaya')      # старая база без индекса: причина снимается, и активных две
    Q.zhdet(c, 'Z1', 'a1', '', teper=1003)
    assert PM.vtorye_aktivnye(c) == ['a1']


def test_vydannye_tolko_nazvachennye_pulom_s_vydachej_ili_bez_otveta():
    rows = [dict(okno='m o1', z='Z1', itog='выдана', nazn=True), dict(okno='m o2', z='Z2', itog='ответ не получен (таймаут или ssh) — …', nazn=True),
            dict(okno='m o3', z='Z3', itog='выдана'), dict(okno='m o4', z='Z4', itog='не выдаю: …', nazn=True), dict(okno='m o5', z=None, itog='выдана', nazn=True)]
    assert [r['z'] for r in PM.vydannye(rows)] == ['Z1', 'Z2']


def test_zapis_kruga_okna_s_rezultatom_dubli_i_okna_vedushchih(mir):
    c = Q.otkryt()
    stroki = [dict(mashina='algor', okno=A(1)), dict(mashina='algor', okno=A(8)), dict(mashina='common', okno='common:remlab-c2')]
    rows = [dict(okno='algor ' + A(1), z='Z1', itog='выдана', nazn=True), dict(okno='algor ' + A(8), z='Z1', itog='выдана', nazn=True),
            dict(okno='common common:remlab-c2', z='Z9', itog='выдана', nazn=True), dict(okno='пул: мерило', z=None, itog='…'), dict(okno='пул окон', z=None, itog='…')]
    zap = PM.zapis_kruga(rows, stroki, VED7, dict(kandidatov=3, gotovyh=4, nazn=3, vkl=True), c, 1000)
    assert zap['okon'] == 3 and zap['s_rez'] == 3 and zap['dubli'] == ['Z1'] and zap['ved'] == ['common common:remlab-c2'] and zap['kand'] == 3 and zap['gotovyh'] == 4
    zap = PM.zapis_kruga(rows[:1] + rows[3:], stroki, VED7, dict(), c, 1000)
    assert zap['s_rez'] == 1 and zap['ved'] == [] and zap['dubli'] == []      # посторонние строки круга («пул: мерило», «пул окон») в окна с результатом не входят


def test_svodka_kruga_vkl_gotovyh_i_suho(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 3)
    dobavit(c, 'Z301', 3)
    sv = {}
    VP.vydacha_pula([okno_s(A(1))], VED7, {}, HOD_TIHIJ, lambda m, k, v='': 0, {}, _t(7, 30), vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=RES, svodka=sv)
    assert sv == dict(kandidatov=1, gotovyh=2, nazn=1, vkl=True)
    sv = {}
    VP.vydacha_pula([okno_s(A(8))], VED7, {}, HOD_TIHIJ, lambda m, k, v='': 0, {}, _t(7, 40), suho=True, vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=RES, svodka=sv)
    assert sv['vkl'] is False and sv['gotovyh'] == 1      # сухо — «выдача идёт» не значит
    sv = {}
    VP.vydacha_pula([okno_s(A(8))], VED7, {}, HOD_TIHIJ, lambda m, k, v='': 0, {}, _t(7, 50), suho=True, vkl=set(), Q=Q, c=c, konf=KONF, resursy=RES, svodka=sv)
    assert sv['vkl'] is False
    sv = {}
    VP.vydacha_pula([okno_s(A(8))], VED7, {}, HOD_TIHIJ, lambda m, k, v='': 0, {}, _t(8, 0), vkl=set(), Q=Q, c=c, konf=KONF, resursy=RES, svodka=sv)
    assert sv['vkl'] is False      # выдача направлений не включена — «пустые» круги отказом не считаются


def test_okno_bez_napravleniya_beryot_bez_otmetki_fajly_dazhe_pri_pravile():
    konf = R.proverit_konfig({'vneshnee_s_fajlami': [3]})
    res = R.raspredelit([dict(z='Z301', napr=3, sost='gotova', prioritet=5, id=1, tekst='без отметки')], [okno_s(A(1), n=None)], VED7, RES, konf)
    assert [a['z'] for a in res['naznacheniya']] == ['Z301'] and res['otkazy'] == []


# ───────────── Z180-ochered-s24: окно с взятыми задачами в «жду» — свободно; активная (без «жду») — занято ─────────────

def test_s24_dve_vzyatye_v_zhdet_okno_poluchaet_ODNU_zadachu(mir):      # две «жду» — ниже предела s17 (VZYATO_PREDEL_OKNA=3, «жду» считается): окно свободно
    c = Q.otkryt()
    for i, z in enumerate(('Z300', 'Z301')):
        dobavit(c, z, 2)
        assert Q.vzyat_z(c, 'a1', z, teper=1000 + i)['ispolnitel'] == 'a1'
        Q.zhdet(c, z, 'a1', 'ждёт c1', teper=1100 + i)
    dobavit(c, 'Z400', 3)
    dobavit(c, 'Z401', 3)
    rows = krug(c, [okno_s(A(1), n='3')])
    assert [r['z'] for r in vydano(rows)] == ['Z400']      # ровно одна, не по числу взятых и не «ничего»
    assert sost_z(c)['Z401'] == 'gotova'


def test_s24_tri_vzyatye_v_zhdet_predel_s17_okno_ne_beret(mir):      # граница: три «жду» — предел s17, пул новую не даёт (Z3913: окно на пределе отсеяно уже в расчёте, в назначения не попадает — строки отказа нет)
    c = Q.otkryt()
    for i, z in enumerate(('Z300', 'Z301', 'Z302')):
        dobavit(c, z, 2)
        assert Q.vzyat_z(c, 'a1', z, teper=1000 + i)['ispolnitel'] == 'a1'
        Q.zhdet(c, z, 'a1', 'ждёт c1', teper=1100 + i)
    dobavit(c, 'Z400', 3)
    rows = krug(c, [okno_s(A(1), n='3')])
    assert not vydano(rows)
    assert sost_z(c)['Z400'] == 'gotova'
    assert not any(r.get('nazn') for r in rows if A(1) in r['okno'])      # Z3913: окно на пределе не получило назначение (раньше — назначение и отказ «предел 3»)
    assert not any(r.get('okno_ne_gotovo') for r in rows)      # и отказа при выдаче не было: круг не «выдача, которая не дошла»


def test_s24_aktivnaya_vzyata_okno_zanyato_s_nomerom_z(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300', 2)
    Q.vzyat_z(c, 'a1', 'Z300', teper=1000)
    dobavit(c, 'Z400', 3)
    rows = krug(c, [okno_s(A(1), n='3')])
    assert vydano(rows) == [] and sost_z(c)['Z400'] == 'gotova'
    assert any('Z300' in r['itog'] and 'актив' in r['itog'] for r in rows if A(1) in r['okno'])
