"""Z180-ochered-s33 (a12; r13/директор 31.12): пул пишет ПРИЧИНУ каждого невыданного назначения — раньше журнал хранил только числа («назначено 2, выдано 0»).
В записи круга: otkazy=[{okno, z, prichina}] (текст отказа vzyat_z: предел s17/s28, «для aN», автор, пауза s20, «уже взята»), otsev=[{okno, prichina}] (простой < порога, ведущий, занят);
в строке «мерило пула» обхода — «не выдано N: окно Z причина; …» (первые 3). Настоящая очередь (SQLite во временной папке) + настоящий пул; подставные — ssh/tmux и время. Живое ~/.local не трогается."""
import json
import os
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
    return _dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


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


def obh(stroki, teper=None, suho=False, rc=0):
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': rc  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, HOD_TIHIJ, None if suho else zp, zv, {}, teper or _t(3, 40), suho=suho)


def dobavit(c, z, napr, tekst=None):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=tekst if tekst is not None else f'задача {z}')


def zhurnal(mir):
    p = mir / 'pul-zhurnal.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def merilo(rows):
    return [r['itog'] for r in rows if r['okno'] == 'пул: мерило']


def vzyat_s_oshibkoj(oshibka):
    def f(*a, **k):
        raise oshibka
    return f


# ───────────── otkazy: текст отказа vzyat_z ─────────────
def test_predel_vzyatyh_pishetsya_v_otkazy_s_tekstom(mir, monkeypatch):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    monkeypatch.setattr(Q, 'vzyat_z', vzyat_s_oshibkoj(Q.PredelVzyatyhError('a1: у окна уже 3 взятых (из них ждут 3), предел 3 — сдай, освободи (osvobodit) или верни лишние')))
    rows, osh = obh([okno_s(A(1))])
    assert osh is None
    z = zhurnal(mir)
    assert len(z) == 1 and z[0]['nazn'] == 1 and z[0]['vydano'] == 0
    assert len(z[0]['otkazy']) == 1
    o = z[0]['otkazy'][0]
    assert o['okno'] == 'algor ' + A(1) and o['z'] == 'Z400' and 'предел 3' in o['prichina'] and 'у окна уже 3 взятых' in o['prichina']


def test_uzhe_vzyata_pishetsya_v_otkazy(mir, monkeypatch):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    monkeypatch.setattr(Q, 'vzyat_z', vzyat_s_oshibkoj(Q.UzheVzyataError('a1: уже взята Z300 — сначала сдай её (sdat) или пометь ожидание (zhdet)')))
    rows, _ = obh([okno_s(A(1))])
    o = zhurnal(mir)[0]['otkazy']
    assert len(o) == 1 and o[0]['z'] == 'Z400' and 'уже взята Z300' in o[0]['prichina']


def test_drugie_oshibki_ocheredi_tozhe_s_tekstom(mir, monkeypatch):      # любой OcheredError: «для aN», автор, пауза — текст ошибки попадает как есть
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    monkeypatch.setattr(Q, 'vzyat_z', vzyat_s_oshibkoj(Q.OcheredError('Z400: для a14 — окну a1 не выдаётся (пауза s20)')))
    rows, _ = obh([okno_s(A(1))])
    o = zhurnal(mir)[0]['otkazy']
    assert len(o) == 1 and 'для a14' in o[0]['prichina'] and 'пауза s20' in o[0]['prichina']


def test_uzhe_ne_gotova_vzyata_drugim_tozhe_otkaz(mir, monkeypatch):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    monkeypatch.setattr(Q, 'vzyat_z', lambda *a, **k: None)
    rows, _ = obh([okno_s(A(1))])
    o = zhurnal(mir)[0]['otkazy']
    assert len(o) == 1 and o[0]['z'] == 'Z400' and 'уже не готова' in o[0]['prichina']


def test_vydannoe_ne_otkaz_i_otkazy_pusty(mir):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    rows, _ = obh([okno_s(A(1))])
    z = zhurnal(mir)[0]
    assert z['vydano'] == 1 and z['otkazy'] == []
    assert 'не выдано' not in merilo(rows)[0]


def test_ne_doshla_do_okna_tozhe_otkaz_s_prichinoj(mir):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    rows, _ = obh([okno_s(A(1))], rc=10)
    o = zhurnal(mir)[0]['otkazy']
    assert len(o) == 1 and o[0]['z'] == 'Z400' and 'не дошла' in o[0]['prichina']


def test_vydacha_napravlenij_ne_vklyuchena_prichina_v_otkazah(mir):      # 03:15: «назначено 2, выдано 0» — тот самый случай: назначено, но направление не включено
    (mir / 'napr.txt').write_text('2\n', encoding='utf-8')
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    rows, _ = obh([okno_s(A(1))])
    z = zhurnal(mir)[0]
    assert z['nazn'] == 1 and z['vydano'] == 0 and len(z['otkazy']) == 1
    assert 'не включено' in z['otkazy'][0]['prichina'] and z['otkazy'][0]['z'] == 'Z400'


def test_suho_vydal_by_ne_otkaz_v_stroke(mir):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    rows, _ = obh([okno_s(A(1))], suho=True)
    assert 'не выдано' not in merilo(rows)[0] and zhurnal(mir) == []


# ───────────── otsev: кто и почему вне выдачи ─────────────
def test_otsev_prostoj_menshe_poroga_i_vedushchij_vidny(mir):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    st = [okno_s(A(1)), okno_s(A(9), mins=2), okno_s('рабочие:r13', mashina='router')]      # a9: простой 2 мин < порога; r13 — ведущий №1
    rows, _ = obh(st)
    otsev = {x['okno']: x['prichina'] for x in zhurnal(mir)[0]['otsev']}
    assert 'algor ' + A(9) in otsev and 'router рабочие:r13' in otsev
    assert 'порог' in otsev['algor ' + A(9)] or 'простой' in otsev['algor ' + A(9)] or 'мин' in otsev['algor ' + A(9)]
    assert 'ведущ' in otsev['router рабочие:r13']
    assert 'algor ' + A(1) not in otsev      # получило и взяло — не отсев


def test_okno_bez_naznacheniya_pul_ne_naznachil_v_otseve(mir):
    Q.otkryt()      # очередь создана, готовых задач нет совсем
    rows, _ = obh([okno_s(A(1))])
    otsev = zhurnal(mir)[0]['otsev']
    assert len(otsev) == 1 and 'пул не назначил' in otsev[0]['prichina']


# ───────────── строка «мерило пула» ─────────────
def test_stroka_merila_pervye_tri_otkaza_i_mnogotochie():      # расчёт даёт мало назначений за круг, поэтому «первые 3» проверяем на готовой записи
    m0 = dict(krugov=1, okon=5, s_rez=5, nazn=5, vydano=0, dubli=0, petel=0, vtoryh=0, ved=0, dolya_rez=1.0, dolya_vyd=0.0, nenorma=[])
    ok = [dict(okno=f'algor w{i}', z=f'Z40{i}', prichina=f'не выдана: предел {i}') for i in range(5)]
    s = PM.stroka_merila(dict(m0, otkazy=ok), False)
    assert 'не выдано 5: algor w0 Z400 не выдана: предел 0; algor w1 Z401 не выдана: предел 1; algor w2 Z402 не выдана: предел 2 …' in s
    assert 'w3' not in s and 'w4' not in s
    assert ' …' not in PM.stroka_merila(dict(m0, otkazy=ok[:3]), False)      # ровно три — без многоточия


def test_stroka_merila_okno_z_prichina_v_odnom_otkaze(mir, monkeypatch):
    c = Q.otkryt()
    dobavit(c, 'Z400', 3)
    monkeypatch.setattr(Q, 'vzyat_z', vzyat_s_oshibkoj(Q.PredelVzyatyhError('a1: предел 3 — сдай')))
    rows, _ = obh([okno_s(A(1))])
    assert f'не выдано 1: algor {A(1)} Z400 не выдана: a1: предел 3 — сдай' in merilo(rows)[0] and ' …' not in merilo(rows)[0]


def test_stroka_merila_bez_otkazov_ne_menyaetsya_staraya_stroka():
    m = dict(krugov=1, okon=2, s_rez=2, nazn=2, vydano=2, dubli=0, petel=0, vtoryh=0, ved=0, dolya_rez=1.0, dolya_vyd=1.0, nenorma=[])      # старая запись/старый вызов без otkazy
    assert 'не выдано' not in PM.stroka_merila(m, False)
    assert PM.stroka_merila(dict(m, otkazy=[]), False) == PM.stroka_merila(m, False)


def test_staryj_zhurnal_bez_polej_chitaetsya_i_proverka_ne_padaet(mir):
    zap = dict(t=1, okon=1, s_rez=1, kand=1, gotovyh=1, nazn=1, vkl=True, vydano=1, dubli=[], ved=[], vtoraya=[], pary=[])      # запись прежнего вида
    prich, m = PM.proverka(zap, [])
    assert prich == [] and m['otkazy'] == []


def test_prichiny_obrezayutsya_i_otsev_ogranichen():
    rows = [dict(okno=f'o{i}', napr='?', z=None, itog='не выдаю: ' + 'я' * 500, molch=True) for i in range(PM.ZHURNAL_OTSEV + 20)]
    rows.append(dict(okno='x', napr='3', z=None, z_nazn='Z1', itog='не выдана: ' + 'ю' * 500, nazn=True))
    otkazy, otsev = PM.prichiny_kruga(rows)
    assert len(otsev) == PM.ZHURNAL_OTSEV and all(len(x['prichina']) <= PM.ZHURNAL_PRICHINA for x in otsev)
    assert len(otkazy) == 1 and len(otkazy[0]['prichina']) == PM.ZHURNAL_PRICHINA and otkazy[0]['z'] == 'Z1'
