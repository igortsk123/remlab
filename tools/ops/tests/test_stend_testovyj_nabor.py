"""Z177-q31 · тестовый набор кабинета на стенде (tools/ops/stend_testovyj_nabor.py): чистые правила, проба не пишет, отказ на live,
и на ПУСТОЙ базе (TEST_DATABASE_URL, схема db/init) — запись, повтор, откат только своего."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import stend_testovyj_nabor as N  # noqa: E402

KOREN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))


class Zapis:
    """подмена базы стенда: запоминает SQL, отвечает заданным"""

    def __init__(self, live=0, schet=None):
        self.sql, self.live, self.schet = [], live, schet or [0] * len(N.SCHET)

    def psql(self, sql):
        self.sql.append(sql)
        if sql == N.sql_proverit_live():
            return f'{self.live}\n'
        if sql == N.sql_schet():
            return '|'.join(map(str, self.schet)) + '\n'
        return ''


def pishet(sql: str) -> bool:
    s = sql.lower()
    return any(w in s for w in ('insert ', 'delete ', 'update ', 'truncate', 'drop '))


def test_selftest():
    assert N._selftest() == 0


def test_id_zadanij_i_inn():
    ids = [N.job_id(i) for i in range(len(N.ZADANIYA))]
    assert len(set(ids)) == len(ids) and all(len(x) == 22 and x.startswith('tn1230') for x in ids)
    assert N.job_id(3) == N.job_id(3)                                       # повтор даёт те же id
    for seed in ('a', 'b', 'x'):
        d = [int(c) for c in N.inn10(seed)]
        assert len(d) == 10 and d[9] == sum(a * b for a, b in zip(d, [2, 4, 10, 3, 5, 9, 4, 6, 8])) % 11 % 10


def test_proba_nichego_ne_pishet(capsys):
    z = Zapis()
    assert N.proba(z) == 0
    assert z.sql and not any(pishet(s) for s in z.sql)
    assert 'ничего не пишу' in capsys.readouterr().out


def test_live_otkaz_bez_zapisi():
    z = Zapis(live=1)
    assert N.proba(z) == 2
    with pytest.raises(N.Otkaz, match='live'):
        N.vypolnit(z)
    assert not any(pishet(s) for s in z.sql)


def test_vypolnit_odna_tranzakciya():
    zhdu = N.ozhidaemo()
    z = Zapis(schet=[zhdu[t] if isinstance(zhdu[t], int) else 5 for t, _ in N.SCHET])
    assert N.vypolnit(z) == 0
    zap = [s for s in z.sql if pishet(s)]
    assert len(zap) == 1 and zap[0].startswith('begin;') and zap[0].rstrip().endswith('commit;')


def test_rashozhdenie_vidno(capsys):
    z = Zapis(schet=[1] * len(N.SCHET))
    assert N.vypolnit(z) == 3
    assert 'расходится' in capsys.readouterr().out


def test_bez_telefonov_klyuchej_i_fajlov():
    vs = N.sql_vstavit()
    assert 'code_hash' not in vs and 'partner_keys' not in vs and 'input_path' not in vs
    import re
    tel = re.findall(r"'(7\d{10})'", vs)
    assert len(tel) == len(N.SOTRUDNIKI) and len(set(tel)) == len(tel) and all(t.startswith('7000') for t in tel)   # только несуществующий код +7 000
    assert "'live'" not in vs and '@test-nabor.example.invalid' in vs


# ───────────── пустая база: только новая пустая (TEST_DATABASE_URL), никогда не стенд ─────────────

URL = os.environ.get('TEST_DATABASE_URL')
nuzhna_baza = pytest.mark.skipif(not URL or shutil.which('psql') is None, reason='нужна пустая база TEST_DATABASE_URL и psql')


class Baza:
    def psql(self, sql):
        r = subprocess.run(['psql', URL, '-X', '-q', '-tA', '-v', 'ON_ERROR_STOP=1'], input=sql, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise N.Otkaz(r.stderr.strip()[:500])
        return r.stdout


@pytest.fixture(scope='module')
def baza():
    b = Baza()
    if b.psql("select to_regclass('public.partners') is null;").strip() == 't':
        for f in sorted(glob.glob(os.path.join(KOREN, 'db', 'init', '*.sql'))):
            r = subprocess.run(['psql', URL, '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-f', f], capture_output=True, text=True, timeout=300)
            assert r.returncode == 0, (f, r.stderr[-400:])
    b.psql("insert into partners (id, name) values ('chuzhoj-1230', 'Чужая') on conflict do nothing;"
           "insert into trial_jobs (id, input_mime, input_bytes, partner_id) values ('chuzhoeZadanie00000001', 'image/jpeg', 1, 'chuzhoj-1230') on conflict do nothing;"
           "insert into partner_limit_ledger (partner_id, kind, qty) values ('chuzhoj-1230', 'test', 5);")
    return b


def chuzhoe(b):
    return b.psql("select (select count(*) from partners where id = 'chuzhoj-1230'), (select count(*) from trial_jobs where partner_id = 'chuzhoj-1230'),"
                  " (select count(*) from partner_limit_ledger where partner_id = 'chuzhoj-1230');").strip()


@nuzhna_baza
def test_baza_zapis_povtor_otkat(baza, capsys):
    do = chuzhoe(baza)
    assert N.vypolnit(baza) == 0, capsys.readouterr().out
    pervyj = N.razobrat_schet(baza.psql(N.sql_schet()))
    assert N.vypolnit(baza) == 0                                             # повтор — то же самое, без дублей
    assert N.razobrat_schet(baza.psql(N.sql_schet())) == pervyj
    # остаток пакетов по журналу: А 10+50−9 резервов+1 возврат = 52, Б 10−3+1 = 8; витрина использования видит все задания набора
    ost = baza.psql("select partner_id || ':' || sum(qty) from partner_limit_ledger where partner_id like 'test-nabor-1230%' group by partner_id order by partner_id;").split()
    assert ost == ['test-nabor-1230:52', 'test-nabor-1230-b:8']
    assert baza.psql("select count(*) from usage_jobs_v where partner_id like 'test-nabor-1230%';").strip() == str(len(N.ZADANIYA))
    assert baza.psql("select count(*) from partner_topup_requests where partner_id = 'test-nabor-1230' and status = 'done' and topup_ledger_id is not null;").strip() == '1'
    assert chuzhoe(baza) == do
    assert N.otkat(baza) == 0
    assert not any(N.razobrat_schet(baza.psql(N.sql_schet())).values())
    assert chuzhoe(baza) == do                                               # чужая компания, её задание и журнал на месте


@nuzhna_baza
def test_baza_otkat_snimaet_i_dobavlennoe_knopkami(baza):
    """строки, которые владелец добавит кнопками к тест-компании (визит, задание без журнала), откат тоже снимает — по partner_id / job_id набора"""
    assert N.vypolnit(baza) == 0
    baza.psql("insert into usage_events (event, partner_id, channel, is_test) values ('login.success', 'test-nabor-1230', 'lk', true);"
              f"insert into usage_events (event, channel, job_id, is_test) values ('buyer.open', 'buyer', '{N.job_id(0)}', true);")
    assert N.otkat(baza) == 0
    assert baza.psql("select count(*) from usage_events where partner_id like 'test-nabor-1230%' or job_id like 'tn1230%';").strip() == '0'
