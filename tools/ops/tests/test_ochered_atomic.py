"""Z180-n33 фаза 2 · атомарность очереди рабочих (tools/direktor/ochered_rabochih.py): ДОПОЛНЕНИЕ к test_ochered_rabochih.py (r14, чужой глаз, директор 07:41).
Здесь настоящие ПРОЦЕССЫ (multiprocessing fork, барьер на старте, у каждого своё соединение Q.otkryt) и жёсткое падение процесса (os._exit внутри транзакции):
(1) двое/восемь берут одну; (2) дважды одним окном; (3) перезапуск после захвата; (4) падение во время записи — откат целиком; (5) освобождение упавшего окна и «прежняя сдача»;
(6) возвращённая берётся по приоритету, причина видна; (7) неделимость dobavit. База — только tmp_path (OCHERED_DB), на живую очередь router не ходим.
Модуль: tools/direktor рядом; другая копия — переменная OCHERED_MODUL_DIR."""
import multiprocessing
import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.environ.get('OCHERED_MODUL_DIR') or os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402

CTX = multiprocessing.get_context('fork')      # на 3.14 по умолчанию forkserver — цели тестов там не picklable; потоков в процессе тестов нет


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def _put():
    return os.environ['OCHERED_DB']


def _sobytiya(c, z=None, dejstvie=None):
    q, a = 'SELECT * FROM sobytiya WHERE 1=1', []
    if z:
        q += ' AND z=?'
        a.append(z)
    if dejstvie:
        q += ' AND dejstvie=?'
        a.append(dejstvie)
    return [dict(r) for r in c.execute(q + ' ORDER BY id', a)]


def _zad(c, z):
    return {r['z']: r for r in Q.spisok(c)}[z]


# ---- цели процессов (верхний уровень: fork их видит) ----

def _p_vzyat(put, kto, napr, bar, out):
    c = Q.otkryt(put)
    bar.wait(30)
    try:
        r = Q.vzyat(c, kto, napr=napr)
        out.put((kto, r['z'] if r else None))
    except Exception as e:      # noqa: BLE001
        out.put((kto, f'ERR {type(e).__name__}: {e}'))


def _p_dobavit(put, z, bar, out):
    c = Q.otkryt(put)
    bar.wait(30)
    try:
        Q.dobavit(c, z, 3, kto='c2')
        out.put((z, 'ok'))
    except Q.OcheredError as e:
        out.put((z, f'OcheredError: {e}'))
    except Exception as e:      # noqa: BLE001
        out.put((z, f'ERR {type(e).__name__}: {e}'))


def _p_vzyal_i_ushel(put, kto, napr):
    """Процесс взял задачу и «упал» сразу после захвата: без close, без atexit."""
    c = Q.otkryt(put)
    r = Q.vzyat(c, kto, napr=napr)
    os._exit(0 if r else 3)


def _p_pachka(put, i, chislo, out):
    c = Q.otkryt(put)
    try:
        for k in range(chislo):
            Q.dobavit(c, f'Z{i}{k:02d}', 3, kto='c2')
        out.put((i, 'ok'))
    except Exception as e:      # noqa: BLE001
        out.put((i, f'ERR {type(e).__name__}: {e}'))


def _p_beret_mnogo(put, kto, chislo, out):
    c = Q.otkryt(put)
    got = []
    try:
        for _ in range(chislo):
            r = Q.vzyat(c, kto, napr=3)
            if not r:
                break
            got.append(r['z'])
            Q.sdat(c, r['z'], kto, 'ok')
    except Exception as e:      # noqa: BLE001
        got.append(f'ERR {type(e).__name__}: {e}')
    out.put((kto, got))


def _zapustit(celi_args):
    ps = [CTX.Process(target=t, args=a) for t, a in celi_args]
    [p.start() for p in ps]
    return ps


def _sobrat(ps, out, n, srok=60):
    res = [out.get(timeout=srok) for _ in range(n)]
    [p.join(timeout=srok) for p in ps]
    assert all(p.exitcode == 0 for p in ps), [p.exitcode for p in ps]
    return res


# ---- (1) двое берут одну ----

def test_vosem_processov_berut_odnu_zadachu_rovno_odin():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    bar, out = CTX.Barrier(8), CTX.Queue()
    ps = _zapustit([(_p_vzyat, (_put(), f'a{i}', 3, bar, out)) for i in range(1, 9)])
    res = _sobrat(ps, out, 8)
    poluchili = [(k, z) for k, z in res if z == 'Z1']
    ostalnye = [z for k, z in res if z != 'Z1']
    assert len(poluchili) == 1 and ostalnye == [None] * 7      # остальные: «нет задач» (None), не ошибка и не дубль
    kto = poluchili[0][0]
    z = _zad(c, 'Z1')
    assert z['sost'] == 'vzyata' and z['ispolnitel'] == kto
    ev = _sobytiya(c, 'Z1', 'vzyata')
    assert len(ev) == 1 and ev[0]['kto'] == kto


def test_vosem_processov_dve_zadachi_rovno_dve_raznymi_oknami():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.dobavit(c, 'Z2', 3, kto='c2')
    Q.dobavit(c, 'Z9', 4, kto='c1')      # чужое направление
    bar, out = CTX.Barrier(8), CTX.Queue()
    ps = _zapustit([(_p_vzyat, (_put(), f'a{i}', 3, bar, out)) for i in range(1, 9)])
    res = _sobrat(ps, out, 8)
    vzyali = sorted((z, k) for k, z in res if z)
    assert [z for z, _ in vzyali] == ['Z1', 'Z2'] and len({k for _, k in vzyali}) == 2
    assert [z for k, z in res if not z] == [None] * 6
    assert len(_sobytiya(c, dejstvie='vzyata')) == 2 and _zad(c, 'Z9')['sost'] == 'gotova'


def test_vosem_processov_chuzhoe_napravlenie_ne_berut():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z9', 4, kto='c1')
    bar, out = CTX.Barrier(8), CTX.Queue()
    ps = _zapustit([(_p_vzyat, (_put(), f'a{i}', 3, bar, out)) for i in range(1, 9)])
    assert [z for k, z in _sobrat(ps, out, 8)] == [None] * 8 and _zad(c, 'Z9')['sost'] == 'gotova' and _sobytiya(c, dejstvie='vzyata') == []


def test_nagruzka_8_processov_po_5_dobavit_i_vzyat_bez_database_is_locked():
    c = Q.otkryt(_put())
    out = CTX.Queue()
    ps = _zapustit([(_p_pachka, (_put(), i, 5, out)) for i in range(1, 9)])
    assert sorted(_sobrat(ps, out, 8)) == [(i, 'ok') for i in range(1, 9)]
    assert len(Q.spisok(c)) == 40
    out2 = CTX.Queue()
    ps = _zapustit([(_p_beret_mnogo, (_put(), f'a{i}', 6, out2)) for i in range(1, 9)])      # 8×6 = 48 попыток на 40 задач
    res = _sobrat(ps, out2, 8, srok=90)
    vse = [z for k, got in res for z in got]
    assert not [z for z in vse if str(z).startswith('ERR')], vse
    assert len(vse) == 40 and len(set(vse)) == 40      # каждую взяли ровно один раз
    assert {r['sost'] for r in Q.spisok(c)} == {'na_priemke'} and len(_sobytiya(c, dejstvie='vzyata')) == 40


# ---- (2) дважды одним окном ----

def test_odno_okno_ne_beryot_vtoruyu_poka_ne_sdast_v_lyubom_napisanii():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.dobavit(c, 'Z2', 3, kto='c2')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z1'
    for kto in ('a1', 'work:remlab-a1', 'remlab-a1', 'A1'):
        with pytest.raises(Q.OcheredError, match='сначала сдай'):
            Q.vzyat(c, kto, napr=3)
    assert _zad(c, 'Z2')['sost'] == 'gotova' and len(_sobytiya(c, dejstvie='vzyata')) == 1
    Q.sdat(c, 'Z1', 'a1', 'сделано')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z2'


def test_okno_s_pometkoj_zhdu_mozhet_vzyat_druguyu():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.dobavit(c, 'Z2', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.zhdet(c, 'Z1', 'a1', 'жду CI')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z2'      # по дизайну: ожидание не блокирует
    with pytest.raises(Q.OcheredError):      # третью — нет: Z2 без пометки
        Q.dobavit(c, 'Z3', 3, kto='c2')
        Q.vzyat(c, 'a1', napr=3)


# ---- (3) перезапуск после захвата ----

def test_perezapusk_posle_zahvata_zadacha_u_togo_zhe_okna_chuzhoe_ne_beryot_sdat_mozhno():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    r = Q.vzyat(c, 'a1', napr=3, teper=5000)
    c.close()
    c = Q.otkryt(_put())
    z = _zad(c, 'Z1')
    assert z['sost'] == 'vzyata' and z['ispolnitel'] == 'a1' and z['shag_t'] == 5000 and z['shag'] == 'взята' and z['id'] == r['id']
    assert Q.vzyat(c, 'a2', napr=3) is None
    Q.sdat(c, 'Z1', 'a1', 'сделано', teper=5100)
    assert _zad(c, 'Z1')['sost'] == 'na_priemke'


def test_process_upal_srazu_posle_zahvata_zadacha_ostalas_u_okna():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    p = CTX.Process(target=_p_vzyal_i_ushel, args=(_put(), 'a1', 3))
    p.start()
    p.join(30)
    assert p.exitcode == 0      # os._exit без close/atexit
    c2 = Q.otkryt(_put())
    z = _zad(c2, 'Z1')
    assert z['sost'] == 'vzyata' and z['ispolnitel'] == 'a1' and z['shag_t']
    assert Q.vzyat(c2, 'a2', napr=3) is None and len(_sobytiya(c2, 'Z1', 'vzyata')) == 1
    Q.shag(c2, 'Z1', 'a1', 'иду дальше')
    Q.sdat(c2, 'Z1', 'a1', 'ок')
    assert _zad(c2, 'Z1')['sost'] == 'na_priemke'
    assert c2.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'


# ---- (4) падение ВО ВРЕМЯ записи — откат целиком ----

class _Boom(RuntimeError):
    pass


def _boom(*a, **k):
    raise _Boom('падение на записи журнала')


def _snimok(c, z):
    r = _zad(c, z)
    return {k: r[k] for k in r.keys() if k != 'id'}


@pytest.mark.parametrize('kak', ['vzyat', 'sdat', 'vernut', 'osvobodit', 'sdat_posle_osvobozhdeniya', 'shag', 'zhdet', 'prinyat'])
def test_isklyuchenie_v_log_otkat_celikom_i_soedinenie_ne_zalipaet(monkeypatch, kak):
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2', teper=1000)
    if kak != 'vzyat':
        Q.vzyat(c, 'a1', napr=3, teper=1100)
    if kak in ('vernut', 'prinyat'):
        Q.sdat(c, 'Z1', 'a1', 'сделано', teper=1200)
    if kak == 'sdat_posle_osvobozhdeniya':
        Q.osvobodit(c, 'Z1', 'c2', 'окно упало', teper=1300)
    do = _snimok(c, 'Z1')
    n_do = len(_sobytiya(c))
    vyzov = dict(
        vzyat=lambda: Q.vzyat(c, 'a1', napr=3, teper=2000),
        sdat=lambda: Q.sdat(c, 'Z1', 'a1', 'ок', teper=2000),
        vernut=lambda: Q.vernut(c, 'Z1', 'c2', 'плохо', teper=2000),
        osvobodit=lambda: Q.osvobodit(c, 'Z1', 'c2', 'стоит', teper=2000),
        sdat_posle_osvobozhdeniya=lambda: Q.sdat(c, 'Z1', 'a1', 'доделал', teper=2000),      # пересадка прежнего исполнителя внутри той же транзакции
        shag=lambda: Q.shag(c, 'Z1', 'a1', 'шаг', teper=2000),
        zhdet=lambda: Q.zhdet(c, 'Z1', 'a1', 'жду', teper=2000),
        prinyat=lambda: Q.prinyat(c, 'Z1', 'c2', teper=2000),
    )[kak]
    orig = Q._log
    monkeypatch.setattr(Q, '_log', _boom)
    with pytest.raises(_Boom):
        vyzov()
    monkeypatch.setattr(Q, '_log', orig)
    assert not c.in_transaction      # ROLLBACK выполнен, соединение свободно
    assert _snimok(c, 'Z1') == do      # ни состояния, ни исполнителя, ни шага, ни причины — как было
    assert len(_sobytiya(c)) == n_do
    c2 = Q.otkryt(_put())      # другое соединение не заперто упавшей транзакцией
    t0 = time.time()
    Q.dobavit(c2, 'Z2', 3, kto='c2')
    assert time.time() - t0 < 5


@pytest.mark.parametrize('funk, podgotovka', [
    ('vzyat', None), ('sdat', 'vzyata'), ('vernut', 'na_priemke'), ('osvobodit', 'vzyata'), ('prinyat', 'na_priemke'), ('shag', 'vzyata'),
])
def test_process_umer_vnutri_tranzakcii_posle_update_do_commit_otkat_i_net_blokirovki(funk, podgotovka):
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2', teper=1000)
    if podgotovka:
        Q.vzyat(c, 'a1', napr=3, teper=1100)
    if podgotovka == 'na_priemke':
        Q.sdat(c, 'Z1', 'a1', 'сделано', teper=1200)
    do = _snimok(c, 'Z1')
    n_do = len(_sobytiya(c))
    args = dict(vzyat=('a1', ), sdat=('Z1', 'a1', 'ок'), vernut=('Z1', 'c2', 'плохо'), osvobodit=('Z1', 'c2', 'x'), prinyat=('Z1', 'c2'), shag=('Z1', 'a1', 'шаг'))[funk]
    kw = {'napr': 3} if funk == 'vzyat' else {}
    p = CTX.Process(target=_p_umer_v_zapisi, args=(_put(), funk, args, kw))
    p.start()
    p.join(30)
    assert p.exitcode == 9      # умер именно на записи журнала, внутри транзакции
    t0 = time.time()
    c2 = Q.otkryt(_put())
    assert _snimok(c2, 'Z1') == do and len(_sobytiya(c2)) == n_do      # недописанное не видно
    Q.dobavit(c2, 'Z2', 3, kto='c2')      # писать можно сразу: блокировка не залипла
    assert time.time() - t0 < 5
    assert c2.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    if funk == 'vzyat':      # и задачу можно спокойно взять другим окном
        assert Q.vzyat(c2, 'a2', napr=3)['z'] == 'Z1'


def _p_umer_v_zapisi(put, funk, args, kw):
    c = Q.otkryt(put)
    Q._log = lambda *a, **k: os._exit(9)
    getattr(Q, funk)(c, *args, **kw)
    os._exit(0)


# ---- (5) упавшее окно: освобождение и прежняя сдача ----

def test_osvobodit_zadacha_snova_gotova_beryot_drugoe_okno_staraya_sdacha_otkazana():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.osvobodit(c, 'Z1', 'c2', 'окно упало')
    z = _zad(c, 'Z1')
    assert z['sost'] == 'gotova' and z['ispolnitel'] is None
    assert Q.vzyat(c, 'a2', napr=3)['z'] == 'Z1'
    with pytest.raises(Q.OcheredError):      # a1 «ожил», но задачу уже ведёт a2
        Q.sdat(c, 'Z1', 'a1', 'доделал')
    z = _zad(c, 'Z1')
    assert z['sost'] == 'vzyata' and z['ispolnitel'] == 'a2' and z['rezultat'] in (None, '')


@pytest.mark.parametrize('kto', ['a1', 'work:remlab-a1', 'remlab-a1'])
def test_prezhnyaya_sdacha_prinimaetsya_poka_nikto_ne_vzyal(kto):
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.osvobodit(c, 'Z1', 'c2', 'окно упало')
    Q.sdat(c, 'Z1', kto, 'доделал после падения')
    z = _zad(c, 'Z1')
    assert z['sost'] == 'na_priemke' and z['ispolnitel'] == 'a1' and z['rezultat'] == 'доделал после падения'
    assert [e['dejstvie'] for e in _sobytiya(c, 'Z1')] == ['dobavlena', 'vzyata', 'osvobozhdena', 'sdana']


def test_prezhnyaya_sdacha_tolko_ot_posledneho_osvobozhdyonnogo_i_tolko_do_vzyatiya():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.osvobodit(c, 'Z1', 'c2', 'упало')
    with pytest.raises(Q.OcheredError):      # чужое окно сдать не может: оно не «бывший»
        Q.sdat(c, 'Z1', 'a2', 'ну я')
    assert _zad(c, 'Z1')['sost'] == 'gotova'
    Q.vzyat(c, 'a2', napr=3)
    Q.osvobodit(c, 'Z1', 'c2', 'и это окно упало')
    with pytest.raises(Q.OcheredError):      # последним освобождён a2 — a1 уже не «бывший»
        Q.sdat(c, 'Z1', 'a1', 'позже всех')
    Q.sdat(c, 'Z1', 'a2', 'доделал')
    assert _zad(c, 'Z1')['sost'] == 'na_priemke'


def test_osvobodit_ne_vzyatuyu_ili_bez_kto_otkaz():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    with pytest.raises(Q.OcheredError):
        Q.osvobodit(c, 'Z1', 'c2')      # ещё gotova
    Q.vzyat(c, 'a1', napr=3)
    with pytest.raises(Q.OcheredError):
        Q.osvobodit(c, 'Z1', '')
    Q.sdat(c, 'Z1', 'a1', 'ок')
    with pytest.raises(Q.OcheredError):
        Q.osvobodit(c, 'Z1', 'c2')      # уже на приёмке


def test_osvobodit_i_sdat_odnovremenno_processy_ne_dayut_dvuh_vladeltsev():
    """Гонка: ведущий освобождает, прежний исполнитель сдаёт, третье окно берёт — в конце у задачи один владелец и состояние согласовано с журналом."""
    for i in range(5):
        c = Q.otkryt(_put())
        z = f'Z{800 + i}'
        Q.dobavit(c, z, 3, kto='c2')
        Q.vzyat(c, 'a1', napr=3)
        bar, out = CTX.Barrier(3), CTX.Queue()
        ps = _zapustit([(_p_gonka, (_put(), z, rol, bar, out)) for rol in ('osv', 'sdat', 'vzyat')])
        res = dict(_sobrat(ps, out, 3))
        r = _zad(Q.otkryt(_put()), z)
        ev = [e['dejstvie'] for e in _sobytiya(c, z)]
        if r['sost'] == 'vzyata':
            assert r['ispolnitel'] in ('a1', 'a2')
        elif r['sost'] == 'na_priemke':
            assert r['ispolnitel'] == 'a1' and ev.count('sdana') == 1
        else:
            assert r['sost'] == 'gotova' and r['ispolnitel'] is None
        assert ev.count('sdana') <= 1 and ev.count('vzyata') <= 2
        assert not [v for v in res.values() if str(v).startswith('ERR')], res


def _p_gonka(put, z, rol, bar, out):
    c = Q.otkryt(put)
    bar.wait(30)
    try:
        if rol == 'osv':
            Q.osvobodit(c, z, 'c2', 'гонка')
        elif rol == 'sdat':
            Q.sdat(c, z, 'a1', 'гонка')
        else:
            Q.vzyat(c, 'a2', napr=3)
        out.put((rol, 'ok'))
    except Q.OcheredError as e:
        out.put((rol, f'отказ: {e}'))
    except Exception as e:      # noqa: BLE001
        out.put((rol, f'ERR {type(e).__name__}: {e}'))


# ---- (6) возвращённая ----

def test_vozvrashchennaya_beryotsya_po_prioritetu_prichina_vidna():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z10', 3, kto='c2', prioritet=5)
    Q.vzyat(c, 'a9', napr=3)
    Q.sdat(c, 'Z10', 'a9', 'сделал')
    Q.vernut(c, 'Z10', 'c2', 'нет теста на границу')
    Q.dobavit(c, 'Z11', 3, kto='c2', prioritet=5)      # позже по id, тот же приоритет
    r = Q.vzyat(c, 'a1', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)      # s32: чужое окно — после срока автора
    assert r['z'] == 'Z10' and r['sost'] == 'vzyata' and r['vozvrat'] == 'нет теста на границу' and r['ispolnitel'] == 'a1'
    assert _zad(c, 'Z11')['sost'] == 'gotova'


def test_vozvrashchennaya_ne_obgonyaet_zadachu_s_bolshim_prioritetom():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z10', 3, kto='c2', prioritet=5)
    Q.vzyat(c, 'a9', napr=3)
    Q.sdat(c, 'Z10', 'a9', 'сделал')
    Q.vernut(c, 'Z10', 'c2', 'переделать')
    Q.dobavit(c, 'Z12', 3, kto='c2', prioritet=1)
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z12'      # приоритет 1 первым, возвращённая идёт следом
    Q.sdat(c, 'Z12', 'a1', 'ок')
    r = Q.vzyat(c, 'a1', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)
    assert r['z'] == 'Z10' and r['vozvrat'] == 'переделать'


def test_vernut_tolko_s_priemki_i_ne_samim_ispolnitelem():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z10', 3, kto='c2')
    Q.vzyat(c, 'a9', napr=3)
    with pytest.raises(Q.OcheredError):
        Q.vernut(c, 'Z10', 'c2', 'рано')      # ещё не сдана
    Q.sdat(c, 'Z10', 'a9', 'готово')
    with pytest.raises(Q.OcheredError, match='принимает не исполнитель'):
        Q.vernut(c, 'Z10', 'a9', 'сам себе')
    assert _zad(c, 'Z10')['sost'] == 'na_priemke'
    Q.vernut(c, 'Z10', 'c2', 'причина')
    z = _zad(c, 'Z10')
    assert z['sost'] == 'vozvrashchena' and z['ispolnitel'] is None and z['vozvrat'] == 'причина'


# ---- (7) неделимость dobavit ----

def test_dva_processa_kladut_odin_z_odin_uspeh_odin_uzhe_est():
    c = Q.otkryt(_put())
    bar, out = CTX.Barrier(2), CTX.Queue()
    ps = _zapustit([(_p_dobavit, (_put(), 'Z77', bar, out)) for _ in range(2)])
    res = sorted(r for _, r in _sobrat(ps, out, 2))
    assert res[1] == 'ok' and 'уже есть в очереди' in res[0], res
    assert len(Q.spisok(c)) == 1 and len(_sobytiya(c, 'Z77', 'dobavlena')) == 1


def test_vosem_processov_kladut_odin_z_rovno_odna_zapis():
    c = Q.otkryt(_put())
    bar, out = CTX.Barrier(8), CTX.Queue()
    ps = _zapustit([(_p_dobavit, (_put(), 'Z77', bar, out)) for _ in range(8)])
    res = [r for _, r in _sobrat(ps, out, 8)]
    assert res.count('ok') == 1 and len([r for r in res if 'уже есть в очереди' in r]) == 7, res
    assert len(Q.spisok(c)) == 1 and len(_sobytiya(c)) == 1


def test_dobavit_otkat_pri_isklyuchenii_v_log_ne_ostavlyaet_zadachu(monkeypatch):
    c = Q.otkryt(_put())
    orig = Q._log
    monkeypatch.setattr(Q, '_log', _boom)
    with pytest.raises(_Boom):
        Q.dobavit(c, 'Z1', 3, kto='c2')
    monkeypatch.setattr(Q, '_log', orig)
    assert Q.spisok(c) == [] and not c.in_transaction
    Q.dobavit(c, 'Z1', 3, kto='c2')      # и можно положить заново
    assert len(Q.spisok(c)) == 1


def test_baza_posle_vsego_celaya_wal_chitaetsya_novym_soedineniem():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    ro = sqlite3.connect('file:' + _put() + '?mode=ro', uri=True)
    assert ro.execute("SELECT sost FROM zadachi WHERE z='Z1'").fetchone()[0] == 'vzyata'      # читатель видит закоммиченное без блокировки писателей
    assert ro.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'


# ---- vozvrat: очищается при сдаче и приёмке, vernut пишет новый (правка oc_vozvrat.py, r13 09:15) ----


def test_vozvrat_vidna_do_sdachi_a_sdat_obnulyaet():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.sdat(c, 'Z1', 'a1', 'v1')
    Q.vernut(c, 'Z1', 'c2', 'переделай')
    r = Q.vzyat(c, 'a2', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)
    assert r['vozvrat'] == 'переделай' and r['rezultat'] == 'v1'      # рабочий видит причину, пока работает
    assert _zad(c, 'Z1')['vozvrat'] == 'переделай'
    Q.sdat(c, 'Z1', 'a2', 'v2')
    z = _zad(c, 'Z1')
    assert z['sost'] == 'na_priemke' and not z['vozvrat'] and z['rezultat'] == 'v2'
    assert [e['tekst'] for e in _sobytiya(c, 'Z1', 'vozvrashchena')] == ['переделай']      # история в журнале остаётся


def test_prinyat_obnulyaet_vozvrat_i_vernut_pishet_novyj():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.sdat(c, 'Z1', 'a1', 'v1')
    Q.vernut(c, 'Z1', 'c2', 'первая причина')
    Q.vzyat(c, 'a2', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)
    Q.sdat(c, 'Z1', 'a2', 'v2')
    Q.vernut(c, 'Z1', 'c2', 'вторая причина')      # повторный возврат — новая причина, не старая
    assert _zad(c, 'Z1')['vozvrat'] == 'вторая причина'
    assert Q.vzyat(c, 'a3', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)['vozvrat'] == 'вторая причина'
    Q.sdat(c, 'Z1', 'a3', 'v3')
    Q.prinyat(c, 'Z1', 'c2')
    z = _zad(c, 'Z1')
    assert z['sost'] == 'prinyata' and not z['vozvrat']


def test_prinyat_bez_vozvrata_vozvrat_pust_i_prezhnyaya_sdacha_tozhe_obnulyaet():
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.sdat(c, 'Z1', 'a1', 'v1')
    Q.vernut(c, 'Z1', 'c2', 'причина')
    Q.vzyat(c, 'a2', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)
    Q.osvobodit(c, 'Z1', 'c2', 'окно упало')
    assert _zad(c, 'Z1')['vozvrat'] == 'причина'      # освобождение причину возврата не трогает: задача вернётся в работу с ней
    Q.sdat(c, 'Z1', 'a2', 'доделал')      # сдача прежнего исполнителя (пересадка) тоже обнуляет
    z = _zad(c, 'Z1')
    assert z['sost'] == 'na_priemke' and not z['vozvrat']
    Q.prinyat(c, 'Z1', 'c2')
    assert not _zad(c, 'Z1')['vozvrat']


def test_isklyuchenie_v_log_pri_sdache_ne_obnulyaet_vozvrat(monkeypatch):
    c = Q.otkryt(_put())
    Q.dobavit(c, 'Z1', 3, kto='c2')
    Q.vzyat(c, 'a1', napr=3)
    Q.sdat(c, 'Z1', 'a1', 'v1')
    Q.vernut(c, 'Z1', 'c2', 'причина')
    Q.vzyat(c, 'a2', napr=3, teper=int(time.time()) + (Q.VOZVRAT_AVTORU_MIN + 1) * 60)
    do = _snimok(c, 'Z1')
    orig = Q._log
    monkeypatch.setattr(Q, '_log', _boom)
    with pytest.raises(_Boom):
        Q.sdat(c, 'Z1', 'a2', 'ок')
    monkeypatch.setattr(Q, '_log', orig)
    assert _snimok(c, 'Z1') == do and do['vozvrat'] == 'причина'      # откат: причина на месте, задача у a2


def test_staraya_zapis_na_priemke_so_staroj_prichinoj_prinyat_i_vernut_chistyat():
    """Данные до правки: задача на приёмке со «зависшей» причиной (сдана прежним кодом). prinyat чистит, vernut заменяет, а не дописывает."""
    c = Q.otkryt(_put())
    for z in ('Z1', 'Z2'):
        Q.dobavit(c, z, 3, kto='c2')
        Q.vzyat(c, 'a1', napr=3)
        Q.sdat(c, z, 'a1', 'v1')
        c.execute("UPDATE zadachi SET vozvrat='старая причина' WHERE z=?", (z,))
    Q.prinyat(c, 'Z1', 'c2')
    assert _zad(c, 'Z1')['sost'] == 'prinyata' and not _zad(c, 'Z1')['vozvrat']
    Q.vernut(c, 'Z2', 'c2', 'новая')
    assert _zad(c, 'Z2')['vozvrat'] == 'новая'
