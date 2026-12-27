"""Z166 · защита после 27.12 (директор: импорт 13 задач дал 13 тревог «новая»; Z137 сделана, а в журнале ОЧЕРЕДЬ; «ochered --prover-do» молча
терял срок; «sdal Z --sha X «текст»» — unrecognized arguments; боевая копия AD2 16 коммитов позади main — «Работников: 2» вместо 10).
п. 1 — импорт: «кто» реестра → НАЗНАЧЕНА+ПРИНЯЛ в окно, иначе ОЧЕРЕДЬ; п. 2 — сделанное до журнала (100 %, без поручения) → ЗАКРЫТ импортом;
п. 3 — после импорта ни одной НОВОЙ (тревог «новая» нет); п. 4 — ochered --prover-do, лишний ключ — отказ, текст после ключей;
п. 5 — сверка учёта: копия кода AD2 позади main дольше часа → ❗ директору."""
import io
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(TESTS, '..', '..', 'direktor'), os.path.join(TESTS, '..', '..', 'direktor', 'ad2')]
import kto  # noqa: E402
import sverka_ucheta as su  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402

DT = 'KLYUCH-DIREKTORA'
NOW = datetime(2026, 12, 27, 11, 0, tzinfo=timezone.utc)
SHA1 = 'a' * 40


@pytest.fixture
def d(tmp_path):
    dd = str(tmp_path / 'zz')
    ZZ.vypolnit('nachat', dict(dt=DT, novyj=DT, id='nachalo'), dd, NOW)
    return dd


def reestr(tmp_path, *stroki):
    p = tmp_path / 'zadachi.tsv'
    p.write_text('# реестр\n' + ''.join(f'{z}\tРаздел\tсуть {z}\t{pct}\t{kto_}\t7000\t~/remlab-logs/{z}\n' for z, pct, kto_ in stroki), encoding='utf-8')
    return str(p)


def st(d, z):
    return ZZ.sostoyanie(d)[0]['z'][z]


# ── п. 1: «кто» реестра → окно ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('z, kto_, okno, nomer, spor', [
    ('Z165', '27.12 10:18 r12 router (после Z155)', 'router/r12', 0, False),                         # строки живого реестра 27.12
    ('Z135', '26.12 08:12 назначена c6 (pakardev), Z135-n1', 'pakardev/c6', 1, False),
    ('Z165', 'r12 router: Z165-n2 лист воркеров', 'router/r12', 2, False),
    ('Z163', '27.12 08:55 раздано algor a1–a4 (С1–С6)', None, 0, True),                              # диапазон — не выбираем
    ('Z147', 'r9: f8aff8f8f в main, 2c03f15f1 на приёмке', None, 0, True),                            # окно без машины; хеш — не окно
    ('Z164', 'очередь', None, 0, False),
    ('Z1', 'algor a1 и router r12', None, 0, True),                                                   # два окна
    ('Z1', '', None, 0, False),
])
def test_okno_iz_kto(z, kto_, okno, nomer, spor):
    o, n, pochemu = ZZ.okno_iz_kto(z, kto_)
    assert (o, n, bool(pochemu)) == (okno, nomer, spor)


def test_mashiny_kto_odin_spisok():
    assert set(ZZ.MASHINY_IMEN) == set(kto.MASHINY)


def test_import_kto_naznachaet_i_prinimaet(d, tmp_path):
    p = reestr(tmp_path, ('Z165', 5, 'r12 router: Z165-n2 лист воркеров'), ('Z164', 0, 'очередь'), ('Z163', 10, 'раздано algor a1–a4'))
    r = ZZ.import_tsv(p, dict(dt=DT, kto='д'), d, NOW)
    assert r['sozdano'] == ['Z163', 'Z164', 'Z165'] and r['naznacheno'] == [dict(Z='Z165', okno='router/r12', poruchenie='Z165-n2')]
    assert r['v_ochered'] == ['Z163', 'Z164'] and [x['Z'] for x in r['spornye']] == ['Z163']
    s = st(d, 'Z165')
    assert s['status'] == 'PRINYAL' and s['okno'] == 'router/r12' and s['por'] == 'Z165-n2'            # номер поручения — из реестра: ХОД «Z165-n2» из hod.txt ляжет на него
    # окно может писать дальше своим ключом (тот же, что у naznacheno: из ключа директора)
    ZZ.vypolnit('hod', dict(Z='Z165', id='h1', poruchenie='Z165-n2', nz=ZZ.nz_dlya(DT, 'Z165-n2'), kto='r12', tekst='дальше'), d, NOW)
    assert st(d, 'Z165')['status'] == 'HOD' and ZZ.proverit(d) == []
    n = len(ZZ.chitat(d)[0])
    r2 = ZZ.import_tsv(p, dict(dt=DT, kto='д'), d, NOW)                                                 # повтор — ничего нового
    assert r2['sozdano'] == r2['naznacheno'] == r2['v_ochered'] == [] and len(ZZ.chitat(d)[0]) == n


def test_import_okno_zanyato_v_ochered(d, tmp_path):
    b = tmp_path / 'b.md'
    b.write_text('бриф', encoding='utf-8')
    ZZ.vypolnit('novaya', dict(Z='Z9', dt=DT, ver=0, id='n9', tekst='держит окно'), d, NOW)
    ZZ.vypolnit('naznacheno', dict(Z='Z9', dt=DT, ver=1, id='z9', okno='router/r12', brief=str(b)), d, NOW)
    r = ZZ.import_tsv(reestr(tmp_path, ('Z165', 5, 'r12 router'), ('Z9', 50, 'r12 router')), dict(dt=DT, kto='д'), d, NOW)
    assert r['naznacheno'] == [] and r['v_ochered'] == ['Z165'] and st(d, 'Z165')['status'] == 'OCHERED'
    assert any(x['Z'] == 'Z165' and 'занято Z9' in x['chto'] for x in r['spornye'])


# ── п. 2: сделанное до журнала ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_import_zakryvaet_sdelannoe_do_zhurnala(d, tmp_path):
    for z in ('Z137', 'Z50'):
        ZZ.vypolnit('import_novaya', dict(Z=z, dt=DT, ver=0, id=f'import-{z}', tekst='импорт из zadachi.tsv'), d, NOW)
    ZZ.vypolnit('ochered', dict(Z='Z137', dt=DT, ver=1, id='o137'), d, NOW)
    b = tmp_path / 'b.md'
    b.write_text('бриф', encoding='utf-8')
    ZZ.vypolnit('naznacheno', dict(Z='Z50', dt=DT, ver=1, id='z50', okno='algor/a2', brief=str(b)), d, NOW)
    r = ZZ.import_tsv(reestr(tmp_path, ('Z137', 100, '27.12 11:50 в main (420c6fb59, 7da45a431, 6f924b329)'), ('Z50', 100, 'в main')), dict(dt=DT, kto='д'), d, NOW)
    assert r['zakryto'] == ['Z137'] and st(d, 'Z137')['status'] == 'ZAKRYT' and st(d, 'Z137')['zakryt_importom']
    assert st(d, 'Z50')['status'] == 'NAZNACHENA' and any(x['Z'] == 'Z50' and 'закрывает приёмка' in x['chto'] for x in r['spornye'])   # в работе — только приёмкой
    assert ZZ.proverit(d) == []                                                                         # закрытая импортом — не «закрыто без приёмки»
    with pytest.raises(ZZ.Otkaz, match='только задача без поручения'):
        ZZ.vypolnit('import_zakryt', dict(Z='Z50', dt=DT, ver=st(d, 'Z50')['ver'], id='zz50', tekst='в реестре 100 %: в main'), d, NOW)
    ZZ.vypolnit('novaya', dict(Z='Z137', dt=DT, ver=st(d, 'Z137')['ver'], id='nn137', tekst='снова открыта'), d, NOW)
    assert not st(d, 'Z137')['zakryt_importom']                                                        # заново открытая — флаг снят


def test_import_zakryt_trebuet_osnovanie(d):
    ZZ.vypolnit('import_novaya', dict(Z='Z7', dt=DT, ver=0, id='i7', tekst='импорт из zadachi.tsv'), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='чем сделано'):
        ZZ.vypolnit('import_zakryt', dict(Z='Z7', dt=DT, ver=1, id='z7', tekst='100 %'), d, NOW)
    with pytest.raises(ZZ.Otkaz, match='нужен верный --dt'):
        ZZ.vypolnit('import_zakryt', dict(Z='Z7', dt='чужой', ver=1, id='z7', tekst='в реестре 100 %: сделано'), d, NOW)


# ── п. 3: импорт не оставляет НОВЫХ ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_import_13_zadach_ni_odnoj_novoj(d, tmp_path):
    stroki = [(f'Z{n}', 10, kto_) for n, kto_ in zip(list(range(147, 155)) + list(range(163, 168)),
              ['r9: f8aff8f8f в main', 'очередь', '', 'план', 'r12 router', 'c6 (pakardev)', 'algor a1–a4', '—'] + ['27.12 a7 algor', 'очередь', 'r12 router', 'd1 algor', 'r13 router'])]
    r = ZZ.import_tsv(reestr(tmp_path, *stroki), dict(dt=DT, kto='д'), d, NOW)
    s = ZZ.sostoyanie(d)[0]['z']
    assert len(r['sozdano']) == 13 and not [z for z in r['sozdano'] if s[z]['status'] == 'NOVAYA']     # будильнику нечего звать «новой»
    assert {x['Z'] for x in r['naznacheno']} | set(r['v_ochered']) == set(r['sozdano'])
    assert sorted(x['okno'] for x in r['naznacheno']) == ['algor/a7', 'algor/d1', 'pakardev/c6', 'router/r12', 'router/r13']   # r12 у Z165 — уже занято Z151: в очередь
    assert any(x['Z'] == 'Z165' and 'занято Z151' in x['chto'] for x in r['spornye'])


# ── п. 4: срок перепроверки в очереди, лишний ключ, текст после ключей ──────────────────────────────────────────────────────────────

def main(d, *argv):
    out = io.StringIO()
    return ZZ.main(list(argv), d=d, now=NOW, out=out), out.getvalue()


def test_ochered_perenosit_srok_perepoverki(d):
    ZZ.vypolnit('novaya', dict(Z='Z102', dt=DT, ver=0, id='n', tekst='задача'), d, NOW)
    rc, _ = main(d, 'ochered', 'Z102', '--prover-do', '2026-12-28T08:00Z', '--id', 'o1', '--ver', '1', '--dt', DT)
    assert rc == 0 and st(d, 'Z102')['prover_do'] == '2026-12-28T08:00Z'
    rc, _ = main(d, 'ochered', 'Z102', '--mesto', '2', '--id', 'o2', '--ver', '2', '--dt', DT)
    assert rc == 0 and st(d, 'Z102')['prover_do'] == '2026-12-28T08:00Z'                                # без ключа срок не трогает
    for srok in ('2026-12-28T12:00Z', '2026-12-27T10:00Z'):                                             # дальше 24 ч / в прошлом
        with pytest.raises(ZZ.Otkaz, match='срок перепроверки'):
            ZZ.vypolnit('ochered', dict(Z='Z102', dt=DT, ver=3, id='o-' + srok, prover_do=srok), d, NOW)


def test_lishnij_klyuch_otkaz_a_ne_poterya(d, capsys):
    ZZ.vypolnit('novaya', dict(Z='Z1', dt=DT, ver=0, id='n', tekst='задача'), d, NOW)
    n = len(ZZ.chitat(d)[0])
    rc, _ = main(d, 'ochered', 'Z1', '--sha', SHA1, '--id', 'o1', '--ver', '1', '--dt', DT)
    assert rc == 2 and 'не использует --sha' in capsys.readouterr().err and len(ZZ.chitat(d)[0]) == n
    rc, _ = main(d, 'hod', 'Z1', 'текст', '--do', '2026-12-27T12:00Z', '--id', 'h1')
    assert rc == 2 and 'не использует --do' in capsys.readouterr().err
    for cmd, kl in ZZ.KLYUCHI_KOMANDY.items():                                                           # каждый ключ из таблицы команда и правда читает
        for k in kl:
            assert k in ZZ.DANNYE, (cmd, k)


def test_tekst_posle_klyuchej(d, tmp_path):
    b = tmp_path / 'b.md'
    b.write_text('бриф', encoding='utf-8')
    ZZ.vypolnit('novaya', dict(Z='Z137', dt=DT, ver=0, id='n', tekst='задача'), d, NOW)
    o = ZZ.vypolnit('naznacheno', dict(Z='Z137', dt=DT, ver=1, id='z', okno='algor/a2', brief=str(b)), d, NOW)
    W = ['--poruchenie', o['poruchenie'], '--nz', o['nz'], '--kto', 'a2']
    assert main(d, 'prinyal', 'Z137', '--otpechatok', o['otpechatok'][:12], '--id', 'p', *W)[0] == 0
    rc, _ = main(d, 'sdal', 'Z137', '--sha', SHA1, 'за a2 по READY в hod 11:35', *W, '--id', 's')       # форма из kvit-1227.sh, упавшая 27.12
    assert rc == 0 and st(d, 'Z137')['status'] == 'SDAL'
    assert [e for e in ZZ.chitat(d)[0] if e['cmd'] == 'sdal'][0]['tekst'] == 'за a2 по READY в hod 11:35'


# ── п. 5: копия кода AD2 позади main ────────────────────────────────────────────────────────────────────────────────────────────────────

def git(pozadi):
    def run(argv, **kw):
        if 'rev-list' in argv:
            return subprocess.CompletedProcess(argv, 0 if pozadi is not None else 128, f'{pozadi}\n' if pozadi is not None else '', '')
        return subprocess.CompletedProcess(argv, 0, '/home/x/remlab-wt/ad2-boevaya\n', '')
    return run


def test_boevaya_pozadi_main_dolshe_chasa(tmp_path):
    put = '/home/x/remlab-wt/ad2-boevaya'
    s1, l1 = su.boevaya(None, NOW, put, git(16))
    assert s1 == dict(put=put, pozadi=16, s=NOW.isoformat(timespec='seconds')) and l1 == []            # только что отстала — ждём час
    s2, l2 = su.boevaya(s1, NOW + timedelta(minutes=59), put, git(17))
    assert l2 == [] and s2['s'] == s1['s']                                                              # счёт с первого замера
    s3, l3 = su.boevaya(s2, NOW + timedelta(minutes=61), put, git(17))
    assert len(l3) == 1 and l3[0].startswith('❗ AD2: боевая копия /home/x/remlab-wt/ad2-boevaya позади origin/main на 17') and 'checkout -q --detach origin/main' in l3[0]
    s4, l4 = su.boevaya(s3, NOW + timedelta(minutes=62), put, git(0))
    assert s4['s'] is None and l4 == []                                                                 # догнала — молчит, счёт заново
    s5, l5 = su.boevaya(s4, NOW + timedelta(minutes=63), put, git(2))
    assert l5 == [] and s5['s'] == (NOW + timedelta(minutes=63)).isoformat(timespec='seconds')
    assert su.boevaya(None, NOW, None, git(16)) == (dict(put=None, pozadi=None, s=None), [])           # выпуск (не git) — не проверяем
    assert su.boevaya(None, NOW, put, git(None))[1] == []                                               # git не ответил — не выдумываем


def test_boevaya_v_obhode_sverki(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    srez = tmp_path / 'srez'
    srez.mkdir()
    (srez / 'zadachi.tsv').write_text('Z1\tР\tсуть\t50\tr12 router\t7000\t~/x\n', encoding='utf-8')
    (srez / 'plan-zadach.md').write_text('# План\nДиректор: pakardev\n', encoding='utf-8')
    baza = str(tmp_path / 'ad2.sqlite')
    sost = {'z': {'Z1': dict(status='HOD')}}
    r1 = su.obhod(baza, str(srez), NOW, esli_staree=60, st=sost, git_run=git(16))
    assert r1['boevaya']['pozadi'] == 16 and not any('боевая копия' in x for x in r1['stroki'])
    r2 = su.obhod(baza, str(srez), NOW + timedelta(minutes=61), esli_staree=60, st=sost, git_run=git(16))
    assert any(x.startswith('❗ AD2: боевая копия /home/x/remlab-wt/ad2-boevaya позади origin/main на 16') for x in r2['stroki'])
