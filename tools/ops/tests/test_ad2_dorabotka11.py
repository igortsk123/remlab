"""AD2 · доработка-11 (Z109, Astra проход 11, 7 путей; `brief-dorabotka-11.md`). Что закрыто:
путь 7 — калитка `ad2_gate` открывается и закрывается только внутри явной транзакции (автокоммит → отказ);
пути 2–4 — запись взятия `ad2.plat.vzyatie` одноразовая и короткоживущая: НЕИСПОЛЬЗОВАННАЯ (после неё нет `claimed`), с тем же rev, не старше 5 секунд; все проверки, что могут упасть, — до неё;
путь 5 — дозаливка пересоздаёт триггеры барьера (DROP + CREATE), старое тело не остаётся; путь 6 — `s.connect` сверяет дайджест схемы как `s.tx`/`s.init`;
путь 1 (прямой вызов приватной `_pisat`) и сырой SQL — вне охраны, README это называет."""
import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import AD2, cep_k6, kontrol_chistyj, pv, stend_zakaza  # noqa: E402,F401
from test_ad2_dorabotka10 import _imena, _order_mimo, _sdelat_staroj  # noqa: E402

import resources as r11  # noqa: E402
import store as s  # noqa: E402

TRIGGERY = {'ad2_gate', 'ad2_history_plat', 'ad2_platnaya_sozdanie', 'ad2_platnaya_vzyatie'}

# тела триггера взятия из прежних SHA (как стояли в базах до доработки-11)
STARYJ_94C04E379 = ("CREATE TRIGGER ad2_platnaya_vzyatie BEFORE UPDATE OF status ON operations WHEN NEW.status='inflight' AND NEW.target IN ('salad','clore','vercel') "
                    "AND NOT EXISTS(SELECT 1 FROM history WHERE kind IN ('ad2.plat','ad2.plat.stend') AND subject=NEW.id) "
                    "BEGIN SELECT RAISE(ABORT,'ad2: платная операция без записи ad2.plat в работу не берётся'); END")
STARYJ_7A05A946B = ("CREATE TRIGGER ad2_platnaya_vzyatie BEFORE UPDATE OF status ON operations WHEN NEW.status='inflight' AND NEW.target IN ('salad','clore','vercel') "
                    "AND (SELECT count(*) FROM history WHERE kind='ad2.plat.vzyatie' AND subject=NEW.id) <= (SELECT count(*) FROM history WHERE kind='claimed' AND subject=NEW.id) "
                    "BEGIN SELECT RAISE(ABORT,'ad2: платная операция без свежей записи ad2.plat.vzyatie в работу не берётся'); END")


def _zakaz(db, t, job, ver, stend=False):
    with s.tx(db) as c0:
        if stend:
            pv.pometit_stend(c0)
        else:
            cep_k6(c0)
            kontrol_chistyj(c0)
        return pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)


def _staroe(c0, op, rev, sekund=60):
    """Тестовая подделка «давней» записи взятия: калитка вручную (сырой SQL — вне охраны, здесь лишь чтобы не ждать)."""
    c0.execute('INSERT INTO ad2_gate(k) VALUES(1)')
    c0.execute("INSERT INTO history(event_id,correlation,kind,actor,subject,details,at) VALUES(?,?,?,?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now',?))",
               (s.uid(), op, 'ad2.plat.vzyatie', 'proverka', op, s.encode(dict(rev=rev, stend=False)), '-%d seconds' % sekund))
    c0.execute('DELETE FROM ad2_gate')


def _rev(c0, op):
    return c0.execute('SELECT d.rev FROM operations o JOIN decisions d ON d.id=o.decision WHERE o.id=?', (op,)).fetchone()[0]


# ---------- путь 7: калитка и автокоммит ----------

def test_k11_7_pisat_v_avtokommite_otkaz_i_kalitka_pusta(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
    c = s.connect(db)                                                                                 # isolation_level=None: автокоммит, явной транзакции нет
    try:
        assert not c.in_transaction
        with pytest.raises(s.Conflict, match='явной транзакции'):
            pv._pisat(c, 'обычное_событие', 'x', 'service')
        with pytest.raises(s.Conflict, match='явной транзакции'):
            pv._pisat(c, 'ad2.plat.vzyatie', op, 'proverka', rev=1)
        assert c.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)
        assert c.execute("SELECT count(*) FROM history WHERE kind IN ('обычное_событие','ad2.plat.vzyatie')").fetchone() == (0,)
    finally:
        c.close()


def test_k11_7_kalitka_zakryvaetsya_pri_lyubom_iskhode(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
        with pytest.raises(Exception):
            pv._pisat(c0, 'ad2.plat.vzyatie', op, 'proverka', rev=object())                          # json не кодируется — сбой внутри записи
        assert c0.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)
        pv._pisat(c0, 'ad2.plat.vzyatie', op, 'proverka', rev=_rev(c0, op))                          # штатная запись
        assert c0.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)


def test_k11_7_posle_shtatnogo_zakaza_i_vzyatiya_kalitka_pusta(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    op = _zakaz(db, t, job, ver)
    with s.tx(db) as c0:
        pv.claim(c0, t, op, external=0)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)


# ---------- пути 2–4: взятие «на потом» ----------

def test_k11_3_oshibka_tokena_vzyatie_ne_ostayotsya(tmp_path):
    """Путь Astra 3: pv.claim с неверным токеном, исключение поймано внутри s.tx, транзакция зафиксирована; в следующей `s.claim` с верным токеном — отказ."""
    db, t, job, ver = stend_zakaza(tmp_path)
    op = _zakaz(db, t, job, ver)
    plokhoj = (t[0], t[1], 'chuzhaya-sessiya', t[3])
    with s.tx(db) as c0:
        with pytest.raises(s.Conflict):
            pv.claim(c0, plokhoj, op, external=0)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat.vzyatie' AND subject=?", (op,)).fetchone() == (0,)      # запись не сделана: токен проверен ДО неё
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)


def test_k11_3_ne_vzyat_nesostoyanie_do_zapisi(tmp_path):
    """Все проверки claim, которые могут упасть (состояние «queued», «можно взять»), — до записи взятия: в журнале записей нет."""
    db, t, job, ver = stend_zakaza(tmp_path)
    op = _zakaz(db, t, job, ver)
    with s.tx(db) as c0:
        c0.execute("UPDATE operations SET status='cancelled' WHERE id=?", (op,))                    # не queued
    with s.tx(db) as c0:
        with pytest.raises(s.Conflict):
            pv.claim(c0, t, op, external=0)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat.vzyatie' AND subject=?", (op,)).fetchone() == (0,)


def test_k11_3_mezhdu_zapisyu_i_update_nichego_net():
    t = open(os.path.join(AD2, 'resources.py'), encoding='utf-8').read().splitlines()
    i = next(k for k, x in enumerate(t) if 'proverka.pered_vzyatiem(' in x)
    assert t[i + 1].strip() == 's.claim(c, t, op)' or t[i + 1].strip() == 's.claim(c,t,op)', t[i + 1]
    oc = t[:i]
    assert any('s.auth(c, t)' in x for x in oc[-6:]) and any("status='queued'" in x for x in oc[-6:]) and any('actionable' in x for x in oc[-6:])


def test_k11_2_vzyatie_na_potom_starshe_5_sekund_otkaz_real(tmp_path):
    """Путь Astra 2 + 4 по-настоящему: pered_vzyatiem, фиксация, копия базы; через 5,5 с взять нельзя ни в оригинале, ни в копии (запись стенда — тоже)."""
    db, t, job, ver = stend_zakaza(tmp_path)
    op = _zakaz(db, t, job, ver, stend=True)
    with s.tx(db) as c0:
        pv.pered_vzyatiem(c0, op, external=0)                                                         # стенд: mozhno пропущен, запись stend=true
    kopiya = tmp_path / 'kopiya.sqlite'
    src, dst = s.connect(db), sqlite3.connect(kopiya)
    src.backup(dst)
    dst.close()
    src.close()
    time.sleep(5.5)
    for baza in (db, kopiya):
        with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
            with s.tx(baza) as c0:
                s.claim(c0, t, op)
        with s.tx(baza, True) as c0:
            assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)


def test_k11_2_staraya_zapis_otkaz(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
        _staroe(c0, op, _rev(c0, op), 60)
    with pytest.raises(s.Conflict, match='5 секунд'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)


def test_k11_2_svezhaya_zapis_togo_zhe_rev_beretsya_odin_raz(tmp_path):
    """Окно 5 секунд — известная граница (в README): свежая неиспользованная запись допускает ОДНО взятие; после него запись использована (позже неё есть claimed)."""
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
        pv._pisat(c0, 'ad2.plat.vzyatie', op, 'proverka', rev=_rev(c0, op))
    with s.tx(db) as c0:
        s.claim(c0, t, op)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)


def test_k11_2_zapis_s_drugim_rev_otkaz(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
        pv._pisat(c0, 'ad2.plat.vzyatie', op, 'proverka', rev=_rev(c0, op) + 7)
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)


def test_k11_2_ispolzovannaya_zapis_ne_goditsya_vtoroj_raz(tmp_path):
    """Взяли → операция возвращена в queued (сырой REPLACE) → старая использованная запись не годится: нужна новая."""
    db, t, job, ver = stend_zakaza(tmp_path)
    op = _zakaz(db, t, job, ver)
    with s.tx(db) as c0:
        pv.claim(c0, t, op, external=0)
    c = s.connect(db)
    try:
        c.execute('PRAGMA recursive_triggers=OFF')
        c.execute('PRAGMA foreign_keys=OFF')
        cur = c.execute('SELECT * FROM operations WHERE id=?', (op,))
        names = [d[0] for d in cur.description]
        row = dict(zip(names, cur.fetchone()))
        row['status'] = 'queued'
        c.execute('INSERT OR REPLACE INTO operations(%s) VALUES(%s)' % (','.join(names), ','.join('?' * len(names))), [row[n] for n in names])
    finally:
        c.close()
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)


# ---------- путь 5: дозаливка не оставляет старое тело триггера ----------

def _staraya_s_telom(db, telo, dajdzhest):
    c = pv._connect0(db)
    try:
        for imya in ('ad2_platnaya_vzyatie', 'ad2_history_plat'):
            c.execute('DROP TRIGGER ' + imya)
        c.execute('DROP TABLE ad2_gate')
        c.execute(telo)                                                                               # старое тело — остаётся в базе, как было до доработки
        c.execute('UPDATE schema_versions SET digest=? WHERE version=1', (dajdzhest,))
        c.commit()
    finally:
        c.close()


@pytest.mark.parametrize('telo,dajdzhest', [(STARYJ_94C04E379, pv.STARYJ_DAJDZHEST), (STARYJ_7A05A946B, pv.DAJDZHEST_10)], ids=['94c04e379', '7a05a946b'])
def test_k11_5_dozalivka_menyaet_telo_triggera(tmp_path, telo, dajdzhest):
    db, t, job, ver = stend_zakaza(tmp_path)
    _staraya_s_telom(db, telo, dajdzhest)
    c = pv._connect0(db)
    assert 'julianday' not in c.execute("SELECT sql FROM sqlite_master WHERE name='ad2_platnaya_vzyatie'").fetchone()[0]                # подготовка: тело старое
    c.close()
    with s.tx(db, True) as c0:
        pass                                                                                          # любой вход дозаливает
    c = pv._connect0(db)
    try:
        sql = c.execute("SELECT sql FROM sqlite_master WHERE name='ad2_platnaya_vzyatie'").fetchone()[0]
        assert 'julianday' in sql and 'max(seq)' in sql
        assert {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'ad2_%'")} == TRIGGERY
        assert c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone() == (s.sha(s.SQL.read_text(encoding='utf8')),)
    finally:
        c.close()


@pytest.mark.parametrize('telo,dajdzhest', [(STARYJ_94C04E379, pv.STARYJ_DAJDZHEST), (STARYJ_7A05A946B, pv.DAJDZHEST_10)], ids=['94c04e379', '7a05a946b'])
def test_k11_5_put_astra_stend_bez_mozhno_posle_dozalivki_otkaz(tmp_path, telo, dajdzhest):
    """Шаги Astra 1–6: старая база с уязвимым телом → dozalit_bazu → issue → posle_order(stend) → s.claim: отказ."""
    db, t, job, ver = stend_zakaza(tmp_path)
    _staraya_s_telom(db, telo, dajdzhest)
    assert pv.dozalit_bazu(db) is True
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
        pv.posle_order(c0, t, op, {'stend': True})                                                    # пишет ad2.plat.stend
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)


# ---------- путь 6: s.connect сверяет дайджест ----------

@pytest.mark.parametrize('dajdzhest', [pv.STARYJ_DAJDZHEST, pv.DAJDZHEST_10], ids=['D1', 'D2'])
def test_k11_6_connect_na_staroj_baze_dozalivaet_do_issue(tmp_path, dajdzhest):
    db, t, job, ver = stend_zakaza(tmp_path)
    _sdelat_staroj(db)
    c = pv._connect0(db)
    c.execute('UPDATE schema_versions SET digest=? WHERE version=1', (dajdzhest,))
    c.commit()
    c.close()
    assert _imena(db)[0] == set()
    c = s.connect(db)                                                                                 # путь Astra 6: открыть до дозаливки через s.connect
    try:
        assert {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'ad2_%'")} == TRIGGERY
        tt = s.token(c)
        op = s.issue(c, tt, 'k-c', job, ver, 'g1', 'order', 'salad', '{}', basis='т', forecast='т', due='2030-01-01T00:00')
        with pytest.raises((sqlite3.IntegrityError, s.Conflict)):
            s.claim(c, tt, op)
        assert c.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)
    finally:
        c.close()


def test_k11_6_connect_na_chuzhoj_sheme_otkaz(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    c = pv._connect0(db)
    c.execute("UPDATE schema_versions SET digest='chuzhoj' WHERE version=1")
    c.commit()
    c.close()
    with pytest.raises(s.Conflict, match='migration mismatch'):
        s.connect(db)
    with pytest.raises(s.Conflict, match='migration mismatch'):
        with s.tx(db):
            pass


def test_k11_6_connect_novoj_i_pustoj_bazy_ne_lomaetsya(tmp_path):
    c = s.connect(tmp_path / 'novaya.sqlite')                                                         # пустой файл: user_version=0 — это дело s.init
    c.close()
    s.init(tmp_path / 'novaya.sqlite')
    assert _imena(tmp_path / 'novaya.sqlite')[0] == TRIGGERY


# ---------- границы в README ----------

def test_k11_readme_nazyvaet_granicy():
    t = open(os.path.join(AD2, 'README.md'), encoding='utf-8').read()
    assert 'вызов приватных функций `_*` модулей AD2 и ручная запись в ad2_gate' in t
    assert 'не старше 5 секунд' in t
    assert 'стендовое взятие живёт не дольше 5 секунд' in t
    assert 'внутри явной транзакции' in t
    assert 'DROP TRIGGER IF EXISTS' in t
