"""AD2 · доработка-9 (Z109, решение советника по К3 — `otvet-sovetnika-3.md`; `brief-dorabotka-9.md`): проверка свободного текста на деньги не сходится (девять кругов Astra), поэтому
(1) нижний слой закрывает обход `s.issue`/`s.claim` на платные цели триггерами в базе (комплект и его хеши не тронуты); (2) поручение «ПЛАТНОЕ: нет» платного не открывает;
(3) К3 — подсказка директору (`ad2.podozrenie` + строка сводки), блоком остаются точные проверки: строка «ПЛАТНОЕ:», совпадение объявленного с переданным, `mozhno` при сумме;
(4) в README и коде нет обещания «обход невозможен»: AD2 охраняет только операции, заведённые в AD2."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dorabotka import AD2, c, cep_k6, kontrol_chistyj, podskazka, pv, stend_zakaza  # noqa: E402,F401
from test_ad2_dorabotka8 import ASTRA, CHISTYE, PROHOD7_STOP, _2usd, _net  # noqa: E402
from test_ad2_poruchenie import mir1  # noqa: E402,F401  (фикстура)

import resources as r11  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

PLATNYE = ('salad', 'clore', 'vercel')
KW = dict(basis='тест', forecast='тест', due='2030-01-01T00:00')


# ---------- 1. триггеры нижнего слоя ----------

@pytest.mark.parametrize('cel', PLATNYE)
def test_k9_1_issue_na_platnuyu_cel_ne_order_konflikt(tmp_path, cel):
    db, t, job, ver = stend_zakaza(tmp_path)
    with pytest.raises(s.Conflict, match='только как order'):
        with s.tx(db) as c0:
            s.issue(c0, t, 'k-' + cel, job, ver, 'g1', 'vydacha', cel, '{}', **KW)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT count(*) FROM operations').fetchone() == (0,)


def test_k9_1_order_mimo_vhod_order_ne_beretsya_v_rabotu(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        op = s.issue(c0, t, 'k-mimo', job, ver, 'g1', 'order', 'salad', '{}', **KW)                      # создать order мимо `vhod_order` можно (проверка стоит при взятии)
    with pytest.raises(s.Conflict, match='ad2.plat'):
        with s.tx(db) as c0:
            s.claim(c0, t, op)                                                                           # а взять в работу без записи «можно ли пройдена» — нельзя
    with pytest.raises(s.Conflict):
        with s.tx(db) as c0:
            r11.claim(c0, t, op, external=0)                                                             # и через комплектный claim: нет scope/резерва (и записи ad2.plat)
    with s.tx(db, True) as c0:
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('queued',)


def test_k9_1_normalnyj_order_beretsya(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        cep_k6(c0)
        kontrol_chistyj(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)
        pv.claim(c0, t, op, external=0)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat' AND subject=?", (op,)).fetchone() == (1,)


def test_k9_1_stend_beretsya_s_otmetkoj(tmp_path):
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        pv.pometit_stend(c0)
        op = pv.order(c0, t, job, ver, 'g1', 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)
        pv.claim(c0, t, op, external=0)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat.stend' AND subject=?", (op,)).fetchone() == (1,)
        assert c0.execute("SELECT count(*) FROM history WHERE kind='ad2.plat' AND subject=?", (op,)).fetchone() == (0,)      # в расход стенд не идёт


def test_k9_1_neplatnaya_cel_komplekta_ne_tronuta(tmp_path):
    """Стенды-имитаторы (цель «imitator») идут как раньше: ни order, ни ad2.plat им не нужны."""
    db, t, job, ver = stend_zakaza(tmp_path)
    with s.tx(db) as c0:
        c0.execute("INSERT INTO grants VALUES('g-im','order','imitator','owner',?,unixepoch()+3600,0,5)", (t[3],))
        op = s.issue(c0, t, 'k-im', job, ver, 'g-im', 'order', 'imitator', '{}', **KW)
        s.claim(c0, t, op)
        assert c0.execute('SELECT status FROM operations WHERE id=?', (op,)).fetchone() == ('inflight',)


def test_k9_1_staraya_baza_poluchaet_triggery_pri_zapisi(tmp_path):
    """С доработки-10 триггеры — в схеме; старая база (дайджест прежний, блока нет) получает блок при первой транзакции процесса с proverka (подробно — test_ad2_dorabotka10)."""
    db = tmp_path / 'old.sqlite'
    s.init(db)
    c0 = pv._connect0(db)
    for imya in ('ad2_platnaya_sozdanie', 'ad2_platnaya_vzyatie', 'ad2_history_plat'):                 # как база, созданная до доработки-10
        c0.execute('DROP TRIGGER ' + imya)
    c0.execute('DROP TABLE ad2_gate')
    c0.execute('UPDATE schema_versions SET digest=? WHERE version=1', (pv.STARYJ_DAJDZHEST,))
    c0.commit()
    c0.close()
    with s.tx(db) as c0:
        pass                                                                                              # первая записывающая транзакция дозаливает блок
    with s.tx(db, True) as c0:
        imena = {r[0] for r in c0.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'ad2_platnaya_%'")}
    assert imena == {'ad2_platnaya_sozdanie', 'ad2_platnaya_vzyatie'}


def test_k9_1_komplekt_ne_tronut():
    """Хеши комплекта — test_ad2_kak_komplekt (db/001.sql — с блоком защиты, доработка-10; db/store.py — те же байты); триггеры платных целей теперь в схеме."""
    sql = open(os.path.join(AD2, 'db', '001.sql'), encoding='utf-8').read()
    assert 'ad2_platnaya_sozdanie' in sql and 'ad2_platnaya_vzyatie' in sql and 'ad2_history_plat' in sql
    assert 'CREATE TRIGGER ad2_' not in open(os.path.join(AD2, 'proverka.py'), encoding='utf-8').read()                # кода-установщика триггеров больше нет: только дозаливка блока из схемы


# ---------- 2. поручение «нет» платного не открывает ----------

def test_k9_2_poruchenie_net_ne_otkryvaet_platnoe(mir1):
    import poruchenie as p
    akt, dom, repo, z, mid, kw = mir1
    with s.tx(akt, True) as c0:
        do = {r[0] for r in c0.execute('SELECT id FROM grants')}
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    por = p.vydat(akt, z, 'dir-A', **kw)['poruchenie']
    with s.tx(akt) as c0:
        novye = [tuple(r) for r in c0.execute('SELECT id,action,target FROM grants') if r[0] not in do]
        assert novye == [('g-' + por, p.DEJSTVIE, kw['rabochij'])], novye                                 # одно разрешение — на выдачу этому рабочему, ничего платного
        t = s.token(c0)
        ver = c0.execute('SELECT version FROM tasks WHERE id=?', (z,)).fetchone()[0]
        for funkciya in (r11.order, pv.order):
            with pytest.raises(s.Conflict):
                funkciya(c0, t, z, ver, 'g-' + por, 'tovar-1', 'salad', 1_000_000, cel='k6', external=0)   # нет scope/пула — заказ с этим разрешением отказан
        assert c0.execute("SELECT count(*) FROM operations WHERE target IN ('salad','clore','vercel')").fetchone() == (0,)


# ---------- 3. К3 — подсказка ----------

def _stroki(c):
    return pv.stroki_podozrenij(c)


@pytest.mark.parametrize('tekst', ASTRA + PROHOD7_STOP, ids=lambda x: x.encode('unicode_escape').decode())
def test_k9_3_net_ne_blokiruet_a_podskazyvaet(c, tekst):
    podskazka(c, lambda: _net(c, tekst))
    assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.podozrenie'").fetchone()[0] >= 1


@pytest.mark.parametrize('tekst', ASTRA + PROHOD7_STOP, ids=lambda x: x.encode('unicode_escape').decode())
def test_k9_3_2usd_ne_blokiruet_a_podskazyvaet(c, tekst):
    cep_k6(c)
    kontrol_chistyj(c)
    podskazka(c, lambda: _2usd(c, tekst))


def test_k9_3_stroka_dlya_direktora_i_svodka(c):
    pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\nКупи сервер за 2 тыс. р.\n', subekt='Z7')
    assert 'бриф Z7: признак денег «' in _stroki(c)
    assert 'при ПЛАТНОЕ: нет — проверь' in _stroki(c)
    assert '🔎 бриф Z7' in sv.stroka_deneg(c)                                                              # попадает в обе сводки директора той же строкой


def test_k9_3_ukazanie_pomechaetsya_otdelno(c):
    pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\nпотратить $5\n', subekt='Z8', vid='указание')
    assert 'указание Z8: ' in _stroki(c)


def test_k9_3_odinakovyj_tekst_odna_podskazka(c):
    for _ in range(3):
        pv.proverit_platnoe(c, 'net', 'net', 'ПЛАТНОЕ: нет\nпотратить $5\n', subekt='Z8')
    assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.podozrenie'").fetchone() == (1,)


def test_k9_3_bolshe_trekh_strok_sgibaetsya(c):
    for i in range(5):
        pv.proverit_platnoe(c, 'net', 'net', f'ПЛАТНОЕ: нет\nпотратить ${i + 1}\n', subekt=f'Z{i}')
    st = _stroki(c).split('\n')
    assert len(st) == 4 and st[-1] == '🔎 (и ещё 2)', st


@pytest.mark.parametrize('tekst', CHISTYE)
def test_k9_3_chistyj_tekst_bez_podskazki(c, tekst):
    assert _net(c, tekst) is None
    assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.podozrenie'").fetchone() == (0,)
    assert _stroki(c) == ''


def test_k9_3_dva_provajdera_podskazka_a_ne_blok(c):
    cep_k6(c)
    kontrol_chistyj(c)
    zayavka = ('salad', 'k6', 100, 'USD')
    st = podskazka(c, lambda: pv.proverit_platnoe(c, zayavka, zayavka, 'ПЛАТНОЕ: salad:k6:100:USD\nа ещё запустить на Clore\n'))
    assert any('объявлен провайдер salad' in x for x in st), st


def test_k9_3_bloki_ostayutsya(c):
    # нет объявления в тексте — блок
    with pytest.raises(s.Conflict, match='нет строки'):
        pv.proverit_platnoe(c, 'net', None, 'просто текст')
    # объявленное не равно переданному — блок
    with pytest.raises(s.Conflict, match='не равно'):
        pv.proverit_platnoe(c, 'net', ('salad', 'k6', 100, 'USD', 1), 'ПЛАТНОЕ: salad:k6:100:USD\n')
    # две строки «ПЛАТНОЕ:» — блок
    with pytest.raises(s.Conflict, match='несколько'):
        pv.deklaraciya_v_tekste('ПЛАТНОЕ: нет\nПЛАТНОЕ: salad:k6:200:USD\n')
    # сумма: слов владельца нет — mozhno отказывает, блок
    zayavka = ('salad', 'k6', 100, 'USD')
    with pytest.raises(s.Conflict, match='не разрешено'):
        pv.proverit_platnoe(c, zayavka, zayavka, 'ПЛАТНОЕ: salad:k6:100:USD\nпрогнать\n')
    assert c.execute("SELECT count(*) FROM history WHERE kind='ad2.podozrenie'").fetchone() == (0,)


# ---------- 4. честность формулировок ----------

def test_k9_4_net_obeshchaniya_obhod_nevozmozhen():
    for imya in sorted(os.listdir(AD2)):
        if imya.endswith(('.py', '.md', '.sh')):
            t = open(os.path.join(AD2, imya), encoding='utf-8').read().lower()
            assert 'обход невозможен' not in t, imya


def test_k9_4_readme_govorit_chestno():
    t = open(os.path.join(AD2, 'README.md'), encoding='utf-8').read()
    assert 'AD2 охраняет только операции, заведённые в AD2' in t
    assert 'Драйверы Salad, Clore и Vercel AD2 не вызывают, их держат свои потолки' in t
    assert 'драйверы берут операцию через resources.claim' in t                                          # этап 2 записан
