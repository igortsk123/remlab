"""AD2 · доработка-10 (Z109, Astra проход 10: «барьер не держит», 7 путей; `brief-dorabotka-10.md`). Барьер платных целей стоит в САМОЙ СХЕМЕ `db/001.sql` (триггеры + калитка `ad2_gate`),
а не в коде, который надо загрузить: чужой код без `proverka.py` упирается в те же триггеры. Взятие платной операции в работу — только по СВЕЖЕЙ записи `ad2.plat.vzyatie`, которую пишет
`proverka.pered_vzyatiem` в той же транзакции прямо перед UPDATE; записи `ad2.plat*` пишет только приватная `proverka._pisat`.
Тест на каждый путь Astra (1–7); сырая запись SQL (путь «INSERT в history» напрямую) — вне охраны, это названо в README, тест это проверяет."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import AD2, cep_k6, kontrol_chistyj, pv, stend_zakaza  # noqa: E402,F401

import resources as r11  # noqa: E402
import store as s  # noqa: E402

PLATNYE = ('salad', 'clore', 'vercel')
KW = dict(basis='тест', forecast='тест', due='2030-01-01T00:00')


def _bez_proverka(db, kod, *argv):
    """Отдельный процесс, где загружен ТОЛЬКО комплектный `store` (без proverka.py и без обёрток) — «чужой код»."""
    pre = ("import sys; sys.path[:0] = [%r, %r]\nimport sqlite_vybor\nimport store as s\nassert 'proverka' not in sys.modules\n" % (AD2, os.path.join(AD2, 'db')))
    r = subprocess.run([sys.executable, '-I', '-c', pre + kod, str(db), *argv], capture_output=True, text=True, timeout=120)
    return r.returncode, (r.stdout + r.stderr)


def _order_mimo(c0, t, job, ver, cel='salad', k='k-mimo', g='g1'):
    return s.issue(c0, t, k, job, ver, g, 'order', cel, '{}', **KW)         # queued без mozhno: допустимо, ничего не тратит (путь 1)


def _grant(c0, t, cel):
    gid = 'g-' + cel
    c0.execute("INSERT INTO grants VALUES(?,?,?,'owner',?,unixepoch()+3600,0,5)", (gid, 'order', cel, t[3]))
    return gid


# ---------- путь 1: issue → queued без mozhno; взять без свежей записи нельзя ----------

@pytest.mark.parametrize('cel', PLATNYE)
def test_k10_1_queued_bez_mozhno_ne_beretsya(tmp_path, cel):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        g = 'g1' if cel == 'salad' else _grant(c0, t, cel)
        op = _order_mimo(c0, t, job, ver, cel, 'k-' + cel, g)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)
    with pytest.raises(s.Conflict):
        with s.tx(db) as c0:
            r11.claim(c0, t, op, external=0)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)


# ---------- путь 2: подделка записи в history ----------

@pytest.mark.parametrize('kind', ['ad2.plat', 'ad2.plat.stend', 'ad2.plat.vzyatie', 'AD2.PLAT.VZYATIE', 'ad2.plat.stop'])
def test_k10_2_zapis_ad2_plat_cherez_store_audit_otkaz(tmp_path, kind):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
    with pytest.raises(s.Conflict, match='пишет только проверка'):
        with s.tx(db) as c0:
            s.audit(c0, kind, op, 'чужой')
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)                                                                   # подделки нет — взять нельзя
    with s.tx(db, True) as c0:
        assert c0.execute("SELECT count(*) FROM history WHERE lower(kind) LIKE 'ad2.plat%'").fetchone() == (0,)


def test_k10_2_zapis_i_bez_proverka_chuzhoj_kod(tmp_path):
    """Тот же отказ у кода БЕЗ proverka.py (тип ошибки — сырой IntegrityError, не Conflict)."""
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = _order_mimo(c0, t, job, ver)
    kod = ("db, op = sys.argv[1], sys.argv[2]\nimport sqlite3\n"
           "try:\n    with s.tx(db) as c:\n        s.audit(c, 'ad2.plat.stend', op)\n    print('PROSHLO')\n"
           "except sqlite3.IntegrityError as e:\n    print('OTKAZ', e)\n")
    rc, out = _bez_proverka(db, kod, op)
    assert 'OTKAZ' in out and 'ad2.plat*' in out and 'PROSHLO' not in out, out


def test_k10_2_ad2_plat_pishet_tolko_pisat():
    """Структура: ни одного `s.audit(...)` с видом ad2.plat* в AD2-файлах — только `_pisat` в proverka.py."""
    plokho = []
    for imya in sorted(os.listdir(AD2)):
        if imya.endswith('.py'):
            for i, stroka in enumerate(open(os.path.join(AD2, imya), encoding='utf-8'), 1):
                if re.search(r'\baudit\(', stroka) and re.search(r"ad2\.plat|KIND_PLAT", stroka):
                    plokho.append(f'{imya}:{i}')
    assert not plokho, plokho
    assert 'def _pisat' in open(os.path.join(AD2, 'proverka.py'), encoding='utf-8').read()


# ---------- путь 3: старое разрешение / повторная проверка при взятии ----------

def test_k10_3_staroe_razreshenie_ne_beret_v_rabotu(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        cep_k6(c0)
        kontrol_chistyj(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)     # заказ разрешён: запись ad2.plat есть
    with pytest.raises(s.Conflict):
        with s.tx(db) as c0:
            pv.claim(c0, t, op, external=50)                                                         # парк вырос — mozhno отказывает
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)                                                                       # прямой claim по старой записи заказа — отказ (нужна СВЕЖАЯ запись)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat.vzyatie' AND subject=?", (op,)).fetchone() == (0,)


def test_k10_3_vzyatie_pishetsya_v_toj_zhe_tx_pered_update(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        cep_k6(c0)
        kontrol_chistyj(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)
        pv.claim(c0, t, op, external=0)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)
        e = c0.execute("SELECT details FROM history WHERE kind='ad2.plat.vzyatie' AND subject=?", (op,)).fetchall()
        assert len(e) == 1 and 'rev' in json.loads(e[0][0]) and json.loads(e[0][0])['stend'] is False
        k = [r[0] for r in c0.execute("SELECT kind FROM history WHERE subject=? ORDER BY seq", (op,))]
        assert k.index('ad2.plat.vzyatie') < k.index('claimed')                                       # запись взятия — до самого перехода


# ---------- путь 4: свежая и старая база без proverka ----------

def test_k10_4_svezhaya_baza_cherez_odin_store_init_triggery_stoyat(tmp_path):
    db = tmp_path / 'fresh.sqlite'
    kod = ("s.init(sys.argv[1])\nc = s.connect(sys.argv[1])\n"
           "print(sorted(r[0] for r in c.execute(\"SELECT name FROM sqlite_master WHERE name LIKE 'ad2_%'\")))\n"
           "print(c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone()[0])\n")
    rc, out = _bez_proverka(db, kod)
    assert rc == 0, out
    assert "'ad2_gate'" in out and "'ad2_history_plat'" in out and "'ad2_platnaya_sozdanie'" in out and "'ad2_platnaya_vzyatie'" in out, out
    assert s.sha(s.SQL.read_text(encoding='utf8')) in out                                          # дайджест — новой схемы


def test_k10_4_chuzhoj_kod_ne_beret_platnuyu_v_rabotu(tmp_path):
    """Путь Astra 4 дословно: отдельный процесс только со `store`: issue → claim на платную цель — отказ триггера."""
    db, t, job, ver = stend_zakaza(tmp_path)
    kod = ("db, job, ver = sys.argv[1], sys.argv[2], int(sys.argv[3])\nimport sqlite3\n"
           "kw = dict(basis='т', forecast='т', due='2030-01-01T00:00')\n"
           "with s.tx(db) as c:\n    t = s.token(c)\n    op = s.issue(c, t, 'k-chuzhoj', job, ver, 'g1', 'order', 'salad', '{}', **kw)\n"
           "try:\n    with s.tx(db) as c:\n        s.claim(c, t, op)\n    print('PROSHLO')\n"
           "except sqlite3.IntegrityError as e:\n    print('OTKAZ', e)\n"
           "try:\n    with s.tx(db) as c:\n        s.issue(c, t, 'k-vydacha', job, ver, 'g1', 'vydacha', 'salad', '{}', **kw)\n    print('PROSHLO2')\n"
           "except sqlite3.IntegrityError as e:\n    print('OTKAZ2', e)\n")
    rc, out = _bez_proverka(db, kod, job, str(ver))
    assert rc == 0 and 'PROSHLO' not in out and 'OTKAZ ad2:' in out and 'OTKAZ2 ad2:' in out, out
    with s.tx(db, True) as c0:
        assert c0.execute("SELECT status FROM operations WHERE target='salad'").fetchone() == ('queued',)


def _sdelat_staroj(db):
    """База как до доработки-10: без блока защиты, дайджест — прежний."""
    c = pv._connect0(db)
    try:
        for imya in ('ad2_platnaya_sozdanie', 'ad2_platnaya_vzyatie', 'ad2_history_plat'):
            c.execute('DROP TRIGGER ' + imya)
        c.execute('DROP TABLE ad2_gate')
        c.execute("UPDATE schema_versions SET digest=? WHERE version=1", (pv.STARYJ_DAJDZHEST,))
        c.commit()
    finally:
        c.close()


def _imena(db):
    c = pv._connect0(db)
    try:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'ad2_%'")}, c.execute('SELECT digest FROM schema_versions WHERE version=1').fetchone()[0]
    finally:
        c.close()


def test_k10_4_staraya_baza_dozalivaetsya_odnoj_tx_i_chuzhoj_kod_ee_ne_otkroet(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    _sdelat_staroj(db)
    assert _imena(db)[0] == set()
    rc, out = _bez_proverka(db, "try:\n    with s.tx(sys.argv[1]) as c:\n        print('PROSHLO')\nexcept Exception as e:\n    print('OTKAZ', e)\n")
    assert 'PROSHLO' not in out and 'migration mismatch' in out, out                                 # без нашего кода старая база закрыта, не открыта
    with s.tx(db, True) as c0:                                                                        # первая транзакция (даже чтение) в процессе с proverka дозаливает
        pass
    imena, digest = _imena(db)
    assert imena == {'ad2_gate', 'ad2_history_plat', 'ad2_platnaya_sozdanie', 'ad2_platnaya_vzyatie'}
    assert digest == s.sha(s.SQL.read_text(encoding='utf8'))
    assert pv.dozalit_bazu(db) is False                                                               # повтор — ничего
    with s.tx(db) as c0:                                                                              # и база снова работает; платную мимо проверки не взять
        op = _order_mimo(c0, t, job, ver)
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)


def test_k10_4_init_na_staroj_baze_dozalivaet(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    _sdelat_staroj(db)
    s.init(db)
    assert _imena(db)[0] >= {'ad2_gate', 'ad2_history_plat'}


def test_k10_4_blok_v_sxeme_a_staryj_dajdzhest_ravno_sxeme_bez_bloka():
    sql = s.SQL.read_text(encoding='utf8')
    assert s.sha(sql[:sql.index(pv.BLOK_NACHALO)]) == pv.STARYJ_DAJDZHEST                          # дозаливка меняет ТОЛЬКО блок: остальная схема — прежняя
    assert sql.rstrip().endswith(pv.BLOK_KONEC)
    assert sql.count("IN ('salad','clore','vercel')") == 2 and tuple(pv.PLATNYE) == ('salad', 'clore', 'vercel')


# ---------- путь 5: гонка при инициализации ----------

def test_k10_5_gonka_dvuh_dozalivok_i_chuzhoj_pisatel(tmp_path):
    """Окна «init сделан, триггеров ещё нет» больше нет: схема приходит вместе с init. Гонка двух дозаливок старой базы — без ошибок и в одно итоговое состояние."""
    db, t, job, ver = stend_zakaza(tmp_path)
    _sdelat_staroj(db)
    oshibki, rez = [], []
    bar = threading.Barrier(4)

    def rabotnik():
        try:
            bar.wait()
            rez.append(pv.dozalit_bazu(db))
        except Exception as e:      # noqa: BLE001
            oshibki.append(repr(e))

    potoki = [threading.Thread(target=rabotnik) for _ in range(4)]
    [x.start() for x in potoki]
    [x.join() for x in potoki]
    assert not oshibki, oshibki
    assert any(rez)
    imena, digest = _imena(db)
    assert imena == {'ad2_gate', 'ad2_history_plat', 'ad2_platnaya_sozdanie', 'ad2_platnaya_vzyatie'} and digest == s.sha(s.SQL.read_text(encoding='utf8'))
    rc, out = _bez_proverka(db, "with s.tx(sys.argv[1]) as c:\n    print('OTKRYTA')\n")
    assert 'OTKRYTA' in out, out                                                                      # новый дайджест — база открывается и чужим кодом, но уже С триггерами


# ---------- путь 6: копия стенда ----------

def test_k10_6_zakaz_stenda_v_kopii_ne_beretsya(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        pv.pometit_stend(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat.stend' AND subject=?", (op,)).fetchone() == (1,)
    kopiya = tmp_path / 'kopiya.sqlite'
    src, dst = s.connect(db), sqlite3.connect(kopiya)
    src.backup(dst)
    dst.close()
    src.close()
    with pytest.raises(s.Conflict):
        with s.tx(kopiya) as c0:
            s.claim(c0, t, op)                                                                       # запись стенда права на взятие не даёт
    with pytest.raises(s.Conflict, match='мимо проверки|ad2.plat'):
        with s.tx(kopiya) as c0:
            pv.claim(c0, t, op, external=0)                                                          # не стенд (метка на чужом пути): нужна боевая запись ad2.plat
    with s.tx(kopiya, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)
    with s.tx(db) as c0:                                                                             # на самом стенде заказ берётся — по свежей записи, помеченной stend
        pv.claim(c0, t, op, external=0)
        e = json.loads(c0.execute("SELECT details FROM history WHERE kind='ad2.plat.vzyatie' AND subject=?", (op,)).fetchone()[0])
        assert e['stend'] is True


def test_k10_6_odna_otmetka_stenda_bez_vzyatiya_ne_dayot_prava(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        pv.pometit_stend(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)                                                                       # даже на самом стенде: прямой claim без свежего взятия — отказ


# ---------- путь 7: повтор через REPLACE ----------

def test_k10_7_replace_ne_daet_vzyat_povtorno(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        cep_k6(c0)
        kontrol_chistyj(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)
        pv.claim(c0, t, op, external=0)
    c = s.connect(db)                                                                                # «чужое» соединение: recursive_triggers=OFF, REPLACE вместо UPDATE
    try:
        c.execute('PRAGMA recursive_triggers=OFF')
        c.execute('PRAGMA foreign_keys=OFF')
        cur = c.execute('SELECT * FROM operations WHERE id=?', (op,))
        names = [d[0] for d in cur.description]
        row = dict(zip(names, cur.fetchone()))
        row['status'] = 'queued'
        c.execute('INSERT OR REPLACE INTO operations(%s) VALUES(%s)' % (','.join(names), ','.join('?' * len(names))), [row[n] for n in names])
        c.commit()
    finally:
        c.close()
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)
    with pytest.raises(s.Conflict, match='ad2.plat.vzyatie'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)                                                                       # прежняя запись (и ad2.plat, и первое vzyatie) на второй переход не годится


# ---------- нормальный путь и граница ----------

@pytest.mark.parametrize('cel', PLATNYE)
def test_k10_normalnyj_put_tolko_cherez_proverku_dlya_vseh_celej(tmp_path, cel):
    """Клор/Вёрсел: штатного `order` с mozhno в тестовой базе нет (нужны цепь и пул) — для них проверяем, что триггер требует свежее взятие и что оно, будучи записанным
    единственным разрешённым путём (`_pisat` внутри `pered_vzyatiem`), снимает запрет."""
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        g = 'g1' if cel == 'salad' else _grant(c0, t, cel)
        op = _order_mimo(c0, t, job, ver, cel, 'k-n-' + cel, g)
        pv._pisat(c0, pv.KIND_PLAT_VZYATIE, op, 'proverka', rev=1, stend=False)                       # приватная запись «взятие» — триггер пускает операцию
        s.claim(c0, t, op)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)
        assert c0.execute('SELECT count(*) FROM ad2_gate').fetchone() == (0,)                         # калитка после записи закрыта


def test_k10_neplatnaya_cel_ne_tronuta(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        c0.execute("INSERT INTO grants VALUES('g-im','order','imitator','owner',?,unixepoch()+3600,0,5)", (t[3],))
        op = s.issue(c0, t, 'k-im', job, ver, 'g-im', 'order', 'imitator', '{}', **KW)
        s.claim(c0, t, op)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)


def test_k10_readme_nazyvaet_syruyu_zapis_vne_ohrany():
    t = open(os.path.join(AD2, 'README.md'), encoding='utf-8').read()
    assert 'сырая запись SQL в базу' in t and 'вне охраны AD2' in t
    assert 'на боевой базе пишет только код AD2' in t
    assert 'права файла базы' in t and 'этап 2' in t
    assert 'REPLACE с recursive_triggers=OFF' in t and 'INSERT в history' in t and 'правка схемы' in t
