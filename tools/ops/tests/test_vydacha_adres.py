"""Z421 (владелец ❓542, TG 1025): адрес окна для ВЫДАЧИ задач кодом — не только шапка в панели.
Окно без шапки получает задачу направления, где оно РЕАЛЬНО работало (история очереди за 24 ч, его последняя «ВЫДАЧА» в ХОД); слабые признаки (ХОД, память, реестр) —
только если ≥2 согласны; спор — не выдаём и одна строка ведущим. 4 окна из лога 09:34–10:14: a11, a14, a15, r14 (+ a1 при готовой Z420 в №4).
Очередь настоящая (SQLite во временной папке), подставные — tmux/ssh, время, состояние, ХОД. Живое ~/.local и живая очередь не трогаются."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def vremennoe_zhivoe(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))


VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def okno_s(mashina, okno, napr_reestr='', kesh=None, kesh_src=None, mins=14):
    """Окно без шапки в панели: источники — только слабые (реестр Z, память, ХОД)."""
    s = dict(mashina=mashina, okno=okno, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=napr_reestr or None)
    if kesh:
        s['kesh'] = kesh
        s['kesh_src'] = kesh_src
    return s


def krug(c, s, hod=None, hod_tekst=HOD_TIHIJ, sost=None, teper=None):
    calls = []
    rows = O.vydacha_kruga([s], VED7, hod or {}, hod_tekst, lambda m, k, v='': calls.append((m, k)) or 0, {} if sost is None else sost,
                           teper or _t(10, 20), vkl={'all'}, Q=Q, c=c)
    return rows, calls


def _q(tmp_path):
    return Q.otkryt(str(tmp_path / 'q.sqlite'))


def rabotalo(c, z, napr, kto, chas=9, minuta=0, sdano=True):
    """Окно kto брало (и сдало) задачу z направления napr — след в истории очереди."""
    Q.dobavit(c, z, napr, kto='lead', teper=_t(chas, minuta) - 600)
    assert Q.vzyat(c, kto, napr=napr, teper=int(_t(chas, minuta)))['z'] == z
    if sdano:
        Q.sdat(c, z, kto, 'сделано', teper=int(_t(chas, minuta + 5)))


# ───────────── история очереди — главный признак ─────────────
def test_a1_bez_shapki_istoriya_4_gotovaya_z420_v_4_vydana(tmp_path):
    c = _q(tmp_path)
    rabotalo(c, 'Z419', 4, 'a1')
    Q.dobavit(c, 'Z420', 4, kto='c1', teper=_t(10, 0))
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a1'))
    assert [r['itog'] for r in rows] == ['выдана'] and rows[0]['z'] == 'Z420' and rows[0]['napr'] == '4' and len(calls) == 1


def test_a11_istoriya_7_slabyj_hod_4_sporit_ne_s_istoriej_vydano_po_istorii(tmp_path):
    """ХОД без «ВЫДАЧА» — слабый; история — свой признак и решает: a11 вышло бы №4 по ХОД, а работало в №7."""
    c = _q(tmp_path)
    rabotalo(c, 'Z414', 7, 'a11')
    Q.dobavit(c, 'Z415', 7, kto='a5', teper=_t(10, 0))
    Q.dobavit(c, 'Z999', 4, kto='c1', teper=_t(10, 0))
    rows, _ = krug(c, okno_s('algor', 'work:remlab-a11', napr_reestr='4'), hod={'a11': '4'})
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z415' and rows[0]['napr'] == '7'


def test_r14_oshibochno_4_po_keshu_istoriya_1_vydano_iz_1(tmp_path):
    c = _q(tmp_path)
    rabotalo(c, 'Z180-f2-a', 1, 'r14')
    Q.dobavit(c, 'Z180-f2-b', 1, kto='r13', teper=_t(10, 0))
    rows, _ = krug(c, okno_s('router', 'рабочие:r14', kesh='4', kesh_src='hod'))
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z180-f2-b' and rows[0]['napr'] == '1'


def test_a14_a15_istoriya_3_vydano(tmp_path):
    for okno_, z_ in (('a14', 'Z149-s1'), ('a15', 'Z149-s2')):
        c = _q(tmp_path)
        rabotalo(c, z_, 3, okno_, minuta=2 if okno_ == 'a14' else 3)
        Q.dobavit(c, 'Z149-s9' + okno_, 3, kto='c2', teper=_t(10, 0))
        rows, _ = krug(c, okno_s('algor', 'work:remlab-' + okno_))
        assert rows[0]['itog'] == 'выдана' and rows[0]['napr'] == '3', okno_


def test_osvobozhdennaya_i_staraya_zadacha_istoriej_ne_schitaetsya(tmp_path):
    c = _q(tmp_path)
    rabotalo(c, 'Z1', 3, 'a14', sdano=False)
    Q.osvobodit(c, 'Z1', 'a14', 'не моё', teper=int(_t(9, 10)))
    assert O.istoriya_napr(c, 'a14', _t(10, 20), Q) is None      # Z1 освобождена — не считается
    c2 = Q.otkryt(str(tmp_path / 'q2.sqlite'))
    Q.dobavit(c2, 'Z9001', 3, kto='c2', teper=_t(10, 0) - 30 * 3600)
    Q.vzyat(c2, 'a15', napr=3, teper=int(_t(10, 20)) - 30 * 3600)
    assert O.istoriya_napr(c2, 'a15', _t(10, 20), Q) is None      # 30 ч назад — старше суток
    assert O.istoriya_napr(c2, 'a15', _t(10, 20) - 29 * 3600, Q) == '3'


# ───────────── слабые признаки и спор ─────────────
def test_odin_slabyj_priznak_ne_vydaem_nomer_v_stroke(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 4, kto='c1', teper=_t(10, 0))
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a15'), hod={'a15': '4'})
    assert rows[0]['napr'] == '4' and rows[0]['itog'].startswith('не выдаю: направление окна определено слабым признаком') and not calls
    assert Q.spisok(c, napr='4')[0]['sost'] == 'gotova'


def test_dva_slabyh_soglasny_vydano(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 4, kto='c1', teper=_t(10, 0))
    rows, _ = krug(c, okno_s('algor', 'work:remlab-a15', napr_reestr='4'), hod={'a15': '4'})
    assert rows[0]['itog'] == 'выдана' and rows[0]['napr'] == '4'


def test_slabye_sporyat_ne_vydaem_i_odna_stroka_vedushchim_raz_v_30_min(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', teper=_t(10, 0))
    Q.dobavit(c, 'Z501', 4, kto='c1', teper=_t(10, 0))
    sost = {}
    s = okno_s('algor', 'work:remlab-a15', napr_reestr='4')
    rows, calls = krug(c, s, hod={'a15': '3'}, sost=sost)
    assert rows[0]['itog'].startswith('не выдаю: направление окна спорное') and rows[0]['hod'].startswith('АДРЕС ОКНА a15 СПОРНЫЙ') and not calls
    assert {r['sost'] for r in Q.spisok(c)} == {'gotova'}
    rows2, _ = krug(c, s, hod={'a15': '3'}, sost=sost, teper=_t(10, 40))      # +20 мин: строку не повторяем
    assert rows2[0]['hod'] is None and rows2[0]['itog'].startswith('не выдаю')
    rows3, _ = krug(c, s, hod={'a15': '3'}, sost=sost, teper=_t(11, 0))       # +40 мин: можно снова
    assert rows3[0]['hod'] and rows3[0]['hod'].startswith('АДРЕС ОКНА a15 СПОРНЫЙ')


def test_svoi_priznaki_sporyat_istoriya_7_i_vydacha_v_hod_3_ne_vydaem(tmp_path):
    c = _q(tmp_path)
    rabotalo(c, 'Z414', 7, 'a11')
    Q.dobavit(c, 'Z500', 3, kto='c2', teper=_t(10, 0))
    Q.dobavit(c, 'Z501', 7, kto='a5', teper=_t(10, 0))
    hod_tekst = '[08:00] ВЫДАЧА a11: Z149-s1 (из очереди направления 3, обход) — что-то\n'
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a11'), hod_tekst=hod_tekst)
    assert rows[0]['itog'].startswith('не выдаю: направление окна спорное') and 'очередь №7' in rows[0]['itog'] and 'строка ХОД №3' in rows[0]['itog'] and not calls


def test_vydacha_v_hod_edinstvennyj_svoj_priznak_vydaet_iz_ego_napravleniya(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', teper=_t(10, 0))
    hod_tekst = '[08:00] ВЫДАЧА a14: Z149-s0 (из очереди направления 3, обход) — что-то\n'
    rows, _ = krug(c, okno_s('algor', 'work:remlab-a14'), hod_tekst=hod_tekst)
    assert rows[0]['itog'] == 'выдана' and rows[0]['napr'] == '3'


def test_vydacha_v_hod_imya_celym_slovom_a1_ne_putaetsya_s_a11(tmp_path):
    ved = {k: v for k, v in VED7.items()}
    hod_tekst = '[08:00] ВЫДАЧА a11: Z1 (из очереди направления 7, обход) — x\n[08:10] ВЫДАЧА a1: Z2 (из очереди направления 4, обход) — y\n'
    t = _t(9, 0)
    assert O.vydacha_v_hod(hod_tekst, 'a1', ved, t) == '4' and O.vydacha_v_hod(hod_tekst, 'a11', ved, t) == '7' and O.vydacha_v_hod(hod_tekst, 'a2', ved, t) is None


def test_vydacha_v_hod_nomer_iz_serediny_stroki_ne_beretsya_novaya_stroka_c2_reshaet(tmp_path):
    """r14 п.2: «…c1 №4» из середины текста — не адрес; новая «ВЫДАЧА a11» от c2 (без №K) вытесняет старую a5 №7 — адрес по ведущему-автору (c2 → №3)."""
    ved = {k: v for k, v in VED7.items()}
    t = _t(10, 20)
    seredina = '[10:00] ВЫДАЧА a11: Z1 — см. c1 №4 про слияние\n'
    assert O.vydacha_v_hod(seredina, 'a11', ved, t) is None
    starye_i_novye = '[07:56] a5 №7 → a11 · ВЫДАЧА a11: Z414\n[10:10] c2 → a11 · ВЫДАЧА a11: Z149-s1 приёмка\n'
    assert O.vydacha_v_hod(starye_i_novye, 'a11', ved, t) == '3'
    avtor_ne_vedushchij = '[07:56] a5 №7 → a11 · ВЫДАЧА a11: Z414\n[10:10] a14 → a11 · ВЫДАЧА a11: Z1\n'
    assert O.vydacha_v_hod(avtor_ne_vedushchij, 'a11', ved, t) is None      # последняя строка решает: старую не ищем


def test_vydacha_v_hod_novaya_stroka_bez_z_sbrasyvaet_staruyu(tmp_path):
    """r14: a5 08:00 «ВЫДАЧА a11 Z388» и c2 10:10 «ВЫДАЧА a11 (стоял 20 мин)» без Z — адрес не старый №7, а None."""
    ved = {k: v for k, v in VED7.items()}
    hod_tekst = '[08:00] a5 №7 → a11 · ВЫДАЧА a11: Z388\n[10:10] c2 → a11 · ВЫДАЧА a11 (стоял 20 мин): дальше по плану\n'
    assert O.vydacha_v_hod(hod_tekst, 'a11', ved, _t(10, 20)) is None


def test_vydacha_v_hod_starshe_4_chasov_ne_priznak(tmp_path):
    ved = {k: v for k, v in VED7.items()}
    hod_tekst = '[07:56] ВЫДАЧА a11: Z414 (из очереди направления 7, обход) — x\n'
    assert O.vydacha_v_hod(hod_tekst, 'a11', ved, _t(11, 50)) == '7' and O.vydacha_v_hod(hod_tekst, 'a11', ved, _t(12, 10)) is None


def test_kesh_iz_hod_ne_vtoroj_slabyj_priznak_a10_odin_hod_dvazhdy(tmp_path):
    """r14 п.1: kesh_src=hod — это тот же ХОД; «ХОД + память» не согласие. Выдачи нет, а «слабый» остаётся слабым."""
    c = _q(tmp_path)
    Q.dobavit(c, 'Z149-s4', 3, kto='c2', teper=_t(10, 0))
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a10', kesh='3', kesh_src='hod'), hod={'a10': '3'})
    assert rows[0]['itog'].startswith('не выдаю: направление окна определено слабым признаком') and not calls


def test_stroka_adres_spornyj_ne_blokiruet_okno_hod_pro_okno_i_bez_vydachi(tmp_path):
    """r14 п.3: строка про спор не содержит ВЫДАЧА/ВЗЯЛ — hod_pro_okno её не видит и окно остаётся в «без ВЫДАЧИ»."""
    c = _q(tmp_path)
    s = okno_s('algor', 'work:remlab-a15', napr_reestr='4')
    rows, _ = krug(c, s, hod={'a15': '3'})
    stroka_hod = '[10:20] ' + rows[0]['hod'] + '\n'
    assert not O.hod_pro_okno(stroka_hod, 'a15', _t(10, 21))
    assert 'ВЗЯЛ' not in stroka_hod.upper() and 'ВЫДАЧА' not in stroka_hod.upper()


# ───────────── собственная строка окна в ХОД: «a1 → c1 №4, …» ─────────────
HOD_A1 = ('[09:50] a1 → a11, c1, c2 · ВЗЯЛ приёмку Z177-n83п\n'
          '[10:05] a1 → c1 №4, c5, директору · ЖДУ с проверкой: (1) c5 — кадры\n'
          '[10:09] c2 → a14, a15 · другое про №3\n')


def test_a1_svoya_stroka_c1_n4_slabyj_priznak_a_hod_i_reestr_3_spor_ne_vydaem(tmp_path):
    """Живой случай 10:14: все окна пишут «→ c1 №4» (c1 держит слияние) — это слабый признак; он спорит со слабыми ХОД+реестр №3 → спор, ничего не выдаём."""
    c = _q(tmp_path)
    Q.dobavit(c, 'Z420', 4, kto='c1', prioritet=1, teper=_t(10, 0))
    Q.dobavit(c, 'Z149-s4', 3, kto='c2', teper=_t(10, 0))
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a1', napr_reestr='3'), hod={'a1': '3'}, hod_tekst=HOD_A1)
    assert rows[0]['itog'].startswith('не выдаю: направление окна спорное') and 'своя строка №4' in rows[0]['itog'] and not calls


def test_svoya_stroka_v_soglasie_ne_schitaetsya_odin_reestr_plyus_svoya_ne_vydaem(tmp_path):
    """r14: своя строка и hod разбирают одну строку ХОД — двойной счёт; своя строка только противоречит, согласием не служит."""
    c = _q(tmp_path)
    Q.dobavit(c, 'Z420', 4, kto='c1', prioritet=1, teper=_t(10, 0))
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a1', napr_reestr='4'), hod_tekst=HOD_A1)
    assert rows[0]['itog'].startswith('не выдаю: направление окна определено слабым признаком') and not calls


def test_a8_prislal_priemku_c1_n4_pustaya_istoriya_ne_poluchaet_ochered_4(tmp_path):
    """r14 п.новый: «a8 → c1 №4, …» (приёмка у c1) → hod=№4 и «своя строка» №4 раньше давали «слабые согласны» — окно №3/№7 получало очередь №4."""
    c = _q(tmp_path)
    Q.dobavit(c, 'Z420', 4, kto='c1', prioritet=1, teper=_t(10, 0))
    hod_tekst = '[10:05] a8 → c1 №4, директору · сдал приёмку\n'
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a8'), hod={'a8': '4'}, hod_tekst=hod_tekst)
    assert rows[0]['itog'].startswith('не выдаю: направление окна определено слабым признаком') and rows[0]['napr'] == '4' and not calls


def test_vydacha_v_hod_tolko_stroka_s_z_itogovaya_stroka_vedushchego_ne_adres(tmp_path):
    ved = {k: v for k, v in VED7.items()}
    t = _t(10, 20)
    assert O.vydacha_v_hod('[10:10] r13 №1 · ВЫДАЧА a4 итог: 3 шт\n', 'a4', ved, t) is None
    assert O.vydacha_v_hod('[10:10] r13 №1 → a4 · ВЫДАЧА a4: Z420 принять\n', 'a4', ved, t) == '1'


def test_svoya_stroka_hod_tolko_yavnaya_para_vedushchij_nomer(tmp_path):
    ved = {str(k): v for k, v in VED7.items()}
    assert O.svoya_stroka_hod(HOD_A1, 'a1', ved) == '4'
    assert O.svoya_stroka_hod('[09:50] a1 → a11, c1, c2 · ВЗЯЛ\n', 'a1', ved) is None            # без «№K» — не признак
    assert O.svoya_stroka_hod('[10:05] a1 → c1 №4, c2 №3 · x\n', 'a1', ved) is None            # две пары, разные направления — не признак
    assert O.svoya_stroka_hod('[10:05] a1 → c2 №4 · x\n', 'a1', ved) is None                   # c2 — не ведущий №4
    assert O.svoya_stroka_hod('[10:05] a11 → c1 №4 · x\n', 'a1', ved) is None                  # чужая строка (a11, не a1)


# ───────────── шапка по-прежнему главная, нет признаков — молчим ─────────────
def test_shapka_v_panele_vazhnee_istorii(tmp_path):
    c = _q(tmp_path)
    rabotalo(c, 'Z414', 7, 'a11')
    Q.dobavit(c, 'Z500', 3, kto='c2', teper=_t(10, 0))
    s = dict(okno_s('algor', 'work:remlab-a11'), vedN='3')
    rows, _ = krug(c, s)
    assert rows[0]['itog'] == 'выдана' and rows[0]['napr'] == '3'


def test_net_nikakih_priznakov_okno_ne_vhodit_v_stroki(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', teper=_t(10, 0))
    rows, calls = krug(c, okno_s('algor', 'work:remlab-a20'))
    assert len(rows) == 1 and rows[0]['itog'].startswith('не выдаю: нет направления') and not calls      # Z180-vydacha-molch: строка вместо молчания


def test_suho_spor_ne_pishet_v_hod(tmp_path):
    c = _q(tmp_path)
    s = okno_s('algor', 'work:remlab-a15', napr_reestr='4')
    rows = O.vydacha_kruga([s], VED7, {'a15': '3'}, HOD_TIHIJ, None, {}, _t(10, 20), suho=True, vkl={'all'}, Q=Q, c=c)
    assert rows[0]['itog'].startswith('не выдаю: направление окна спорное') and rows[0]['hod'] is None
