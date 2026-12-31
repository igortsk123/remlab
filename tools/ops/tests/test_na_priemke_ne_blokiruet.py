"""Z180-ochered-s43 (a4; r13/директор 31.12 07:29): сданная задача (na_priemke) окно НЕ держит — ни выдачу пула, ни простой.
Поводом был лог пула «a15 … блокирует Z163-itog-stranica-karkas» при Z163 уже на приёмке: дефекта кода нет — на момент отсева Z163 была vzyata (a15: взята 06:56 → сдана 07:15).
Тест закрепляет это правило, чтобы оно не сломалось: занятость окна = только vzyata БЕЗ «жду» (u_okno_aktivnaya), на трёх путях:
  1. obhod_rabochie.aktivnye_okna / vydacha_prichina (круг выдачи и пул: O.vydacha_prichina, vydacha_pula.okna_pula);
  2. raspredelenie_okon.svobodnye (расчёт пула);
  3. obhod_rabochie.prostoj_s_zadachej (s37: пинок на 15-й минуте и освобождение через 30 — не по сданной).
Настоящая очередь (SQLite во временной папке), настоящие функции; панели окон, ХОД и отправка — подставные. Живая очередь и ~/.local не трогаются."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED = {'1': ('router', 'рабочие:r13'), '3': ('common', 'common:remlab-c2')}
OKNA_VED = {(m, ok) for m, ok in VED.values()}
HOD = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
KARTA = {('algor', 'a15'): {'napr': '3'}}
T0 = 1_800_000_000      # взяли «вторую» задачу; сдача первой — за минуту до этого
OKNO = 'work:remlab-a15'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    return tmp_path


def okno_s(minuty=20):
    return dict(mashina='algor', okno=OKNO, vid='prostoj', minuty=minuty, last='', z='Z177', napravlenie='3', vedN='3')


def sdana(c, z='Z163', kto='a15'):
    """Задача, взятая окном и сданная: na_priemke, исполнитель — это окно."""
    Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'задача {z}')
    Q.vzyat_z(c, kto, z, teper=T0 - 20 * 60)
    Q.sdat(c, z, kto, 'сделано', teper=T0 - 60)
    return z


def vzyata(c, z='Z500', kto='a15', zhdu=''):
    Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'задача {z}')
    Q.vzyat_z(c, kto, z, teper=T0)
    if zhdu:
        Q.zhdet(c, z, kto, zhdu, teper=T0 + 60)
    return z


def sost_z(c, z):
    return dict(c.execute('SELECT sost, ispolnitel FROM zadachi WHERE z=?', (z,)).fetchone())


def prichina(c, minuty=20):
    return O.vydacha_prichina(okno_s(minuty), OKNA_VED, HOD, {}, T0 + 3600, (), Q, c, None, KARTA)


def pul(c, minuty=20):
    return VP.okna_pula([okno_s(minuty)], VED, {}, HOD, {}, T0 + 3600, c, Q, (), KONF, mesto_gb=None, karta=KARTA)


def raschet(c, minuty=20):
    stroki = [okno_s(minuty)]
    return R.svobodnye(stroki, Q.spisok(c), VED, RES, KONF)


class Otpravka:
    def __init__(self):
        self.vyzovy = []

    def __call__(self, mashina, cmd, vhod):
        self.vyzovy.append((mashina, cmd))
        return 0


def prostoj(c, minuty, mi=None, sost=None, zapusk=None):
    """mi — минут от T0 (по умолчанию = minuty)."""
    sost = {} if sost is None else sost
    zapusk = Otpravka() if zapusk is None else zapusk
    teper = T0 + (minuty if mi is None else mi) * 60
    rows = O.prostoj_s_zadachej([okno_s(minuty)], VED, teper, Q, c, sost, zapusk=zapusk)
    return rows, sost, zapusk


# ── 1–2. выдача: круг и пул ────────────────────────────────────────────────────────────────

def test_aktivnye_okna_schitaet_tolko_vzyatuyu_bez_zhdu(mir):
    c = Q.otkryt()
    sdana(c)
    assert O.aktivnye_okna(Q, c, 'a15') == []      # только сданная — окно свободно
    vzyata(c, 'Z500', zhdu='жду ключ владельца')
    assert O.aktivnye_okna(Q, c, 'a15') == []      # взятая в «жду» — тоже
    assert O.aktivnye_okna(Q, c, 'a9') == []      # чужое окно
    Q.osvobodit(c, 'Z500', 'a15', 'не моя', teper=T0 + 120)
    vzyata(c, 'Z501')
    assert O.aktivnye_okna(Q, c, 'a15') == ['Z501']      # взятая без «жду» — активная; сданная Z163 в список не попадает


def test_okno_s_odnoj_sdannoj_ne_blokiruet_vydachu(mir):
    c = Q.otkryt()
    z = sdana(c)
    assert sost_z(c, z) == dict(sost='na_priemke', ispolnitel='a15')
    assert prichina(c) == (None, [])
    gody, otsev = pul(c)
    assert [s['okno'] for s in gody] == [OKNO] and otsev == []
    gody_r, otsev_r = raschet(c)
    assert [o['okno'] for o in gody_r] == [OKNO] and otsev_r == []


def test_sdannaya_plyus_vzyataya_v_zhdu_okno_svobodno(mir):
    c = Q.otkryt()
    sdana(c)
    vzyata(c, 'Z500', zhdu='жду стенд')
    assert sost_z(c, 'Z500')['sost'] == 'vzyata'
    assert prichina(c) == (None, [])
    gody, otsev = pul(c)
    assert [s['okno'] for s in gody] == [OKNO] and otsev == []
    gody_r, otsev_r = raschet(c)
    assert [o['okno'] for o in gody_r] == [OKNO] and otsev_r == []


def test_vzyataya_bez_zhdu_blokiruet_tolko_ona_a_ne_sdannaya(mir):
    c = Q.otkryt()
    sdana(c)
    vzyata(c, 'Z500')
    pr, blok = prichina(c)
    assert pr and 'активная задача' in pr and blok == ['Z500']      # в блокирующих — только взятая, сданной Z163 там нет
    gody, otsev = pul(c)
    assert gody == [] and len(otsev) == 1 and 'блокирует Z500' in otsev[0][1] and 'Z163' not in otsev[0][1]
    gody_r, otsev_r = raschet(c)
    assert gody_r == [] and len(otsev_r) == 1 and 'Z500' in otsev_r[0][1] and 'Z163' not in otsev_r[0][1]


def test_odna_vzyataya_bez_zhdu_blokiruet(mir):
    c = Q.otkryt()
    vzyata(c, 'Z500')
    assert prichina(c)[1] == ['Z500']
    assert pul(c)[0] == [] and raschet(c)[0] == []


def test_sdannaya_chuzhogo_okna_ne_zanimaet_eto(mir):
    c = Q.otkryt()
    sdana(c, 'Z163', kto='a9')      # сдала другое окно
    assert prichina(c) == (None, [])
    assert [o['okno'] for o in raschet(c)[0]] == [OKNO]


def test_pauza_posle_otkaza_uzhe_vzyata_snimaetsya_sdachej(mir):
    """Третий путь с тем же правилом: пауза 15 мин после отказа «у окна уже взята задача» (O.pauza_vzyata) держится, пока у окна есть взятая без «жду»; сданная её не держит."""
    c = Q.otkryt()
    kv = 'vzy algor ' + OKNO
    teper = T0 + 3600

    def pauza():
        sost = {kv: teper - 60}      # отказ был минуту назад; снятая пауза стирает ключ — каждый раз новое состояние
        return O.pauza_vzyata(sost, kv, teper, Q, c, 'a15'), kv in sost

    sdana(c)
    assert pauza() == (False, False)      # только сданная — пауза снята (ключ стёрт)
    vzyata(c, 'Z500', zhdu='жду стенд')
    assert pauza() == (False, False)      # взятая в «жду» — тоже
    Q.osvobodit(c, 'Z500', 'a15', 'не моя', teper=T0 + 120)
    vzyata(c, 'Z501')
    assert pauza() == (True, True)      # активная взятая без «жду» — пауза держится


# ── 3. простой с задачей (s37) ─────────────────────────────────────────────────────────────

def test_prostoj_okna_s_odnoj_sdannoj_ne_pinaem_i_ne_osvobozhdaem(mir):
    c = Q.otkryt()
    z = sdana(c)
    for minuty, mi in ((15, 15), (45, 45), (90, 90)):
        rows, sost, zap = prostoj(c, minuty, mi)
        assert rows == [] and zap.vyzovy == [] and sost == {}
    assert sost_z(c, z) == dict(sost='na_priemke', ispolnitel='a15')


def test_prostoj_okna_sdannaya_plyus_vzyataya_v_zhdu_ne_trogaem(mir):
    c = Q.otkryt()
    z = sdana(c)
    vzyata(c, 'Z500', zhdu='жду стенд')
    rows, sost, zap = prostoj(c, 90, 90)
    assert rows == [] and zap.vyzovy == [] and sost == {}
    assert sost_z(c, z)['sost'] == 'na_priemke' and sost_z(c, 'Z500')['sost'] == 'vzyata'


def test_prostoj_s_aktivnoj_vzyatoj_pinok_i_osvobozhdenie_tolko_ee_sdannaya_ostaetsya(mir):
    c = Q.otkryt()
    z = sdana(c)
    vzyata(c, 'Z500')
    rows, sost, zap = prostoj(c, 15)
    assert [(r['okno'], r['z'], r['itog']) for r in rows] == [('a15', ['Z500'], 'пинок отправлен')]      # в пинке только взятая
    assert len(zap.vyzovy) == 1 and 'Z500' in zap.vyzovy[0][1] and z not in zap.vyzovy[0][1]
    rows, sost, zap = prostoj(c, 45, 45, sost=sost, zapusk=zap)      # 30 мин без ответа
    assert rows[0]['z'] == ['Z500'] and rows[0]['osvobozhdeno'] is True and 'Z163' not in rows[0]['hod']
    assert sost_z(c, 'Z500')['sost'] == 'gotova'
    assert sost_z(c, z) == dict(sost='na_priemke', ispolnitel='a15')      # сданная не тронута
