"""Z180-pachka-p3 (p15): учёт пачек и передача c1 — pachka_uchet.py. Настоящая SQLite во временной папке, живая очередь не трогается."""
import os
import sqlite3
import subprocess
import sys
import threading

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))              # tools/direktor/ad2
import pachka_uchet as P  # noqa: E402

T0 = 1_800_000_000
MAIN = 'a' * 40
ZELENYE = {'typecheck': 'ok', 'lint': 'ok', 'testy': 'ok (41 passed)'}


def sha(ch):
    return (ch * 40)[:40]


@pytest.fixture
def c(tmp_path):
    return P.otkryt(str(tmp_path / 'q.sqlite'))


def novaya(c, zs=('Z1', 'Z2', 'Z3'), napr=1, **kw):
    return P.sozdat(c, napr, [(z, sha('%x' % (i + 1))) for i, z in enumerate(zs)], MAIN, teper=T0, **kw)


def do_odobrennoj(c, zs=('Z1', 'Z2', 'Z3'), **kw):
    n = novaya(c, zs, **kw)
    P.na_proverku(c, n, teper=T0 + 1)
    P.zapisat_proverki(c, n, sha('d'), MAIN, ZELENYE, teper=T0 + 2)
    P.odobrit(c, n, teper=T0 + 3)
    return n


def sost(c, n):
    return c.execute('SELECT sost FROM pachki WHERE id=?', (n,)).fetchone()[0]


# ───────────── создание, «одна Z — одна пачка», границы ─────────────

def test_sozdat_sobiraetsya_s_sostavom_v_poryadke(c):
    n = novaya(c, srochno=True)
    p = P.pokazat(c, n)
    assert p['sost'] == 'sobiraetsya' and p['srochno'] == 1 and p['main_sha'] == MAIN and p['napr'] == 1
    assert [x['z'] for x in p['z']] == ['Z1', 'Z2', 'Z3']
    assert c.execute("SELECT dejstvie FROM pachka_zhurnal WHERE pachka=?", (n,)).fetchone()[0] == 'sozdana'


def test_z_ne_mozhet_byt_v_dvuh_pachkah(c):
    novaya(c, ('Z1', 'Z2'))
    with pytest.raises(P.PachkaError, match='одна задача — одна пачка'):
        P.sozdat(c, 1, [('Z2', sha('5')), ('Z9', sha('6'))], MAIN, teper=T0)
    assert c.execute('SELECT COUNT(*) FROM pachki').fetchone()[0] == 1          # вторая пачка не осталась полусозданной


def test_zapreshcheno_v_baze_a_ne_tolko_v_kode(c):
    n = novaya(c, ('Z1',))
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO pachka_z (pachka, z, sha, poryadok) VALUES (?,?,?,?)", (n + 99, 'Z1', sha('9'), 1))


def test_granicy_sostava_1_do_5_bez_dublej(c):
    with pytest.raises(P.PachkaError, match='от 1 до 5'):
        P.sozdat(c, 1, [], MAIN)
    with pytest.raises(P.PachkaError, match='от 1 до 5'):
        P.sozdat(c, 1, [(f'Z{i}', sha('%x' % i)) for i in range(1, 7)], MAIN)
    assert P.sozdat(c, 1, [(f'Z{i}', sha('%x' % i)) for i in range(1, 6)], MAIN) == 1
    with pytest.raises(P.PachkaError, match='дважды'):
        P.sozdat(c, 1, [('Z20', sha('1')), ('Z20', sha('2'))], MAIN)
    with pytest.raises(P.PachkaError, match='SHA .* дважды'):
        P.sozdat(c, 1, [('Z21', sha('3')), ('Z22', sha('3'))], MAIN)


def test_plohie_sha_i_nomera_otkloneny(c):
    for bad in ('abc', 'G' * 40, 'a' * 39, ''):
        with pytest.raises(P.PachkaError):
            P.sozdat(c, 1, [('Z1', bad)], MAIN)
    with pytest.raises(P.PachkaError):
        P.sozdat(c, 1, [('Z1', sha('1'))], 'abc')
    with pytest.raises(P.PachkaError, match='не номер задачи'):
        P.sozdat(c, 1, [('хлам', sha('1'))], MAIN)


# ───────────── путь по состояниям ─────────────

def test_polnyj_put_do_zakrytiya_i_z_svobodny(c):
    n = do_odobrennoj(c)
    assert sost(c, n) == 'odobrena'
    s = P.peredat_c1(c, n, teper=T0 + 4)
    assert sost(c, n) == 'u_c1'
    P.vliv(c, n, f'- {sha("1")}\n- {sha("2")}\n', teper=T0 + 5)
    assert sost(c, n) == 'v_main'
    rez = P.zakryt(c, n, True, teper=T0 + 6)
    assert sost(c, n) == 'zakryta' and len(rez) == 3 and rez[0].startswith('принять Z1 ') and 'направления 1' in rez[0]
    assert s.startswith(f'пачка {n}: Z1, Z2, Z3, SHA {sha("d")}, main {MAIN}, проверки ')
    assert novaya(c, ('Z1', 'Z2', 'Z3'))          # после закрытия те же Z снова можно в новую пачку
    assert [r[0] for r in c.execute("SELECT dejstvie FROM pachka_zhurnal WHERE pachka=? ORDER BY id", (n,))] == [
        'sozdana', 'na_proverku', 'proverki', 'odobrena', 'peredana_c1', 'v_main', 'zakryta']


def test_stroka_c1_odna_stroka_s_polyami(c):
    n = do_odobrennoj(c)
    s = P.stroka_c1(c, n)
    assert '\n' not in s
    assert f'SHA {sha("d")}' in s and f'main {MAIN}' in s and 'typecheck ok' in s and 'testy ok (41 passed)' in s and s.startswith(f'пачка {n}: ')


def test_stroki_net_poka_ne_odobrena(c):
    n = novaya(c)
    with pytest.raises(P.PachkaError, match='строки для c1 нет'):
        P.stroka_c1(c, n)
    P.na_proverku(c, n)
    with pytest.raises(P.PachkaError, match='строки для c1 нет'):
        P.stroka_c1(c, n)


def test_na_proverku_tolko_iz_sobiraetsya_i_nepustoj(c):
    n = novaya(c)
    P.na_proverku(c, n)
    with pytest.raises(P.PachkaError, match='только из'):
        P.na_proverku(c, n)
    m = novaya(c, ('Z7',))
    with pytest.raises(P.PachkaError, match='от 1 до 5'):
        P.izmenit_sostav(c, m, ubrat=['Z7'])                  # последнюю задачу убрать нельзя — отмена пачки делается otmenit
    assert [x['z'] for x in P.pokazat(c, m)['z']] == ['Z7']
    c.execute('UPDATE pachka_z SET aktivna=0 WHERE pachka=?', (m,))      # пустую пачку может оставить только ручная правка базы — всё равно не пускаем
    with pytest.raises(P.PachkaError, match='пуста'):
        P.na_proverku(c, m)


# ───────────── проверки и одобрение ─────────────

def test_odobrit_bez_proverok_nelzya(c):
    n = novaya(c)
    P.na_proverku(c, n)
    with pytest.raises(P.PachkaError, match='проверок итогового дерева нет'):
        P.odobrit(c, n)


def test_krasnye_proverki_zapisyvayutsya_no_ne_odobryayutsya(c):
    n = novaya(c)
    P.na_proverku(c, n)
    assert P.zapisat_proverki(c, n, sha('d'), MAIN, {'typecheck': 'ok', 'testy': 'FAIL 2 failed'}) is False
    with pytest.raises(P.PachkaError, match='не зелёные'):
        P.odobrit(c, n)
    assert sost(c, n) == 'proveryaetsya'
    assert P.zapisat_proverki(c, n, sha('e'), MAIN, ZELENYE) is True          # перепроверили — новые результаты вытесняют прежние
    P.odobrit(c, n)
    assert sost(c, n) == 'odobrena' and P.pokazat(c, n)['sha_pachki'] == sha('e')


def test_zelenye_pravilo():
    assert P.zelenye({'a': 'ok'}) and P.zelenye({'a': 'OK (5)', 'b': ' ok'})
    assert not P.zelenye({}) and not P.zelenye({'a': 'ok', 'b': ''}) and not P.zelenye({'a': 'not ok'}) and not P.zelenye({'a': 'fail'})


def test_proverki_ot_drugogo_main_otkloneny(c):
    n = novaya(c)
    P.na_proverku(c, n)
    with pytest.raises(P.PachkaError, match='проверяли от main'):
        P.zapisat_proverki(c, n, sha('d'), 'b' * 40, ZELENYE)
    with pytest.raises(P.PachkaError, match='проверок нет'):
        P.zapisat_proverki(c, n, sha('d'), MAIN, {})


def test_proverki_tolko_v_proveryaetsya(c):
    n = novaya(c)
    with pytest.raises(P.PachkaError, match='только в «proveryaetsya»'):
        P.zapisat_proverki(c, n, sha('d'), MAIN, ZELENYE)


# ───────────── смена состава / SHA снимает одобрение ─────────────

@pytest.mark.parametrize('izm', ['dobavit', 'ubrat', 'sha', 'main'])
def test_smena_sostava_ili_sha_snimaet_odobrenie(c, izm):
    n = do_odobrennoj(c)
    kw = {'dobavit': dict(dobavit=[('Z9', sha('9'))]), 'ubrat': dict(ubrat=['Z3']), 'sha': dict(novye_sha={'Z2': sha('f')}), 'main': dict(novyj_main='c' * 40)}[izm]
    assert P.izmenit_sostav(c, n, teper=T0 + 10, **kw) is True
    p = P.pokazat(c, n)
    assert p['sost'] == 'proveryaetsya' and p['sha_pachki'] is None and p['proverki'] is None and p['odobrena_t'] is None
    with pytest.raises(P.PachkaError):
        P.peredat_c1(c, n)                      # одобрение снято — передать нельзя
    with pytest.raises(P.PachkaError, match='проверок итогового дерева нет'):
        P.odobrit(c, n)
    assert 'odobrenie_snyato' in [r[0] for r in c.execute('SELECT dejstvie FROM pachka_zhurnal WHERE pachka=?', (n,))]


def test_izmenenie_ne_menyayushchee_nichego_odobrenie_ne_snimaet(c):
    n = do_odobrennoj(c)
    assert P.izmenit_sostav(c, n, novye_sha={'Z1': sha('1')}, novyj_main=MAIN) is False
    assert sost(c, n) == 'odobrena' and P.pokazat(c, n)['proverki'] == ZELENYE


def test_v_sobiraetsya_smena_sostava_svobodna_i_poryadok_sohranyaetsya(c):
    n = novaya(c, ('Z1', 'Z2'))
    assert P.izmenit_sostav(c, n, dobavit=[('Z5', sha('5'))], ubrat=['Z1']) is False
    assert [x['z'] for x in P.pokazat(c, n)['z']] == ['Z2', 'Z5'] and sost(c, n) == 'sobiraetsya'
    assert 'odobrenie_snyato' not in [r[0] for r in c.execute('SELECT dejstvie FROM pachka_zhurnal WHERE pachka=?', (n,))]
    P.izmenit_sostav(c, n, dobavit=[('Z1', sha('1'))])            # убранную можно вернуть
    assert [x['z'] for x in P.pokazat(c, n)['z']] == ['Z2', 'Z5', 'Z1']


def test_pri_smene_sostava_chuzhaya_z_i_limit_5_i_dubli(c):
    n = novaya(c, ('Z1', 'Z2', 'Z3', 'Z4', 'Z5'))
    with pytest.raises(P.PachkaError, match='от 1 до 5'):
        P.izmenit_sostav(c, n, dobavit=[('Z6', sha('6'))])
    assert len(P.pokazat(c, n)['z']) == 5                         # отказ откатил всю правку
    m = novaya(c, ('Z10',))
    with pytest.raises(P.PachkaError, match='одна задача — одна пачка'):
        P.izmenit_sostav(c, m, dobavit=[('Z3', sha('9'))])
    with pytest.raises(P.PachkaError, match='уже в пачке'):
        P.izmenit_sostav(c, m, dobavit=[('Z10', sha('a'))])
    with pytest.raises(P.PachkaError, match='нет в пачке'):
        P.izmenit_sostav(c, m, ubrat=['Z404'])
    with pytest.raises(P.PachkaError, match='дважды'):
        P.izmenit_sostav(c, m, novye_sha={'Z10': sha('1')}, dobavit=[('Z11', sha('1'))])


def test_posle_peredachi_sostav_menyat_nelzya(c):
    n = do_odobrennoj(c)
    P.peredat_c1(c, n)
    for kw in (dict(ubrat=['Z1']), dict(dobavit=[('Z9', sha('9'))]), dict(novye_sha={'Z1': sha('f')}), dict(novyj_main='c' * 40)):
        with pytest.raises(P.PachkaError, match='состав менять нельзя'):
            P.izmenit_sostav(c, n, **kw)
    assert sost(c, n) == 'u_c1'


# ───────────── передача c1 — один раз ─────────────

def test_povtornaya_peredacha_nevozmozhna(c):
    n = do_odobrennoj(c)
    s1 = P.peredat_c1(c, n)
    with pytest.raises(P.PachkaError, match='повторная передача невозможна'):
        P.peredat_c1(c, n)
    assert c.execute('SELECT peredacha FROM pachki WHERE id=?', (n,)).fetchone()[0] == s1
    assert [r[0] for r in c.execute("SELECT dejstvie FROM pachka_zhurnal WHERE pachka=? AND dejstvie='peredana_c1'", (n,))] == ['peredana_c1']


def test_peredat_tolko_odobrennuyu(c):
    n = novaya(c)
    with pytest.raises(P.PachkaError, match='только «odobrena»'):
        P.peredat_c1(c, n)
    P.na_proverku(c, n)
    with pytest.raises(P.PachkaError, match='только «odobrena»'):
        P.peredat_c1(c, n)


def test_gonka_dvuh_peredach_odna_uspevaet(tmp_path):
    put = str(tmp_path / 'g.sqlite')
    c0 = P.otkryt(put)
    n = do_odobrennoj(c0)
    itog = []

    def rab():
        cc = P.otkryt(put)
        try:
            itog.append(('ok', P.peredat_c1(cc, n)))
        except P.PachkaError as e:
            itog.append(('otkaz', str(e)))
    ts = [threading.Thread(target=rab) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(x[0] for x in itog) == ['ok'] + ['otkaz'] * 5
    assert c0.execute("SELECT COUNT(*) FROM pachka_zhurnal WHERE pachka=? AND dejstvie='peredana_c1'", (n,)).fetchone()[0] == 1


# ───────────── влив и закрытие ─────────────

def test_vliv_cherry_plyus_otkaz_pustoj_otkaz_minus_ok(c):
    n = do_odobrennoj(c)
    P.peredat_c1(c, n)
    with pytest.raises(P.PachkaError, match='ещё нет коммитов'):
        P.vliv(c, n, f'- {sha("1")}\n+ {sha("2")}\n')
    with pytest.raises(P.PachkaError, match='git cherry пуст'):
        P.vliv(c, n, '')
    with pytest.raises(P.PachkaError, match='git cherry пуст'):
        P.vliv(c, n, 'мусор без знаков\n')
    assert sost(c, n) == 'u_c1'
    P.vliv(c, n, f'- {sha("1")}\n- {sha("2")}\n')
    assert sost(c, n) == 'v_main'


def test_vliv_tolko_u_c1(c):
    n = do_odobrennoj(c)
    with pytest.raises(P.PachkaError, match='только у «u_c1»'):
        P.vliv(c, n, f'- {sha("1")}\n')


def test_razobrat_cherry():
    assert P.razobrat_cherry(f'- {sha("1")}\n+ {sha("2")}\n  - {"3" * 7}\n') == ([sha('1'), '3' * 7], [sha('2')])
    assert P.razobrat_cherry('') == ([], []) and P.razobrat_cherry(None) == ([], [])


def test_zakryt_tolko_pri_zelenom_gate_i_posle_vliva(c):
    n = do_odobrennoj(c)
    with pytest.raises(P.PachkaError, match='закрыть можно только после влива'):
        P.zakryt(c, n, True)
    P.peredat_c1(c, n)
    P.vliv(c, n, f'- {sha("1")}\n')
    for bad in (False, None, 'zelenyj', 1):
        with pytest.raises(P.PachkaError, match='gate не зелёный'):
            P.zakryt(c, n, bad)
    assert sost(c, n) == 'v_main'
    with pytest.raises(P.PachkaError):
        novaya(c)                                     # пока пачка не закрыта, Z заняты (влитые, но не принятые)
    P.zakryt(c, n, True)
    assert sost(c, n) == 'zakryta'


def test_otmena_osvobozhdaet_z_a_posle_peredachi_nelzya(c):
    n = novaya(c)
    with pytest.raises(P.PachkaError, match='причина обязательна'):
        P.otmenit(c, n, ' ')
    P.otmenit(c, n, 'провал, делим', teper=T0)
    assert sost(c, n) == 'zakryta' and novaya(c)
    m = do_odobrennoj(c, ('Z70',))
    P.peredat_c1(c, m)
    with pytest.raises(P.PachkaError, match='отменять поздно'):
        P.otmenit(c, m, 'поздно')


def test_spisok_i_pokazat(c):
    a = novaya(c, ('Z1', 'Z2'))
    b = do_odobrennoj(c, ('Z5',), napr=3)
    assert [(r['id'], r['sost']) for r in P.spisok(c)] == [(a, 'sobiraetsya'), (b, 'odobrena')]
    P.peredat_c1(c, b)
    P.vliv(c, b, f'- {sha("1")}\n')
    P.zakryt(c, b, True)
    assert [r['id'] for r in P.spisok(c)] == [a] and [r['id'] for r in P.spisok(c, vse=True)] == [a, b]
    assert [x['z'] for x in P.pokazat(c, b)['z']] == ['Z5']          # закрытая пачка помнит состав
    with pytest.raises(P.PachkaError, match='пачки 99 нет'):
        P.pokazat(c, 99)


# ───────────── база: совместимость с pachka_podbor (p1) и повторное открытие ─────────────

def test_dobavlyaet_stolbcy_k_tablicam_podbora_i_povtor_bezvreden(tmp_path):
    put = str(tmp_path / 'p1.sqlite')
    x = sqlite3.connect(put)
    x.executescript('''
CREATE TABLE pachki (id INTEGER PRIMARY KEY AUTOINCREMENT, napr INTEGER NOT NULL, sost TEXT NOT NULL DEFAULT 'sobiraetsya', sozd_t INTEGER NOT NULL, izm_t INTEGER NOT NULL,
  prichina TEXT, srochno INTEGER NOT NULL DEFAULT 0, main_sha TEXT);
CREATE TABLE pachka_z (pachka INTEGER NOT NULL, z TEXT NOT NULL, sha TEXT NOT NULL, poryadok INTEGER NOT NULL, aktivna INTEGER NOT NULL DEFAULT 1);
CREATE UNIQUE INDEX u_pachka_z_aktivnaya ON pachka_z (z) WHERE aktivna=1;
INSERT INTO pachki (napr, sozd_t, izm_t, main_sha) VALUES (2, 1, 1, '%s');
INSERT INTO pachka_z VALUES (1, 'Z77', '%s', 1, 1);''' % (MAIN, sha('7')))
    x.commit()
    x.close()
    c = P.otkryt(put)
    P.otkryt(put)
    kol = {r[1] for r in c.execute('PRAGMA table_info(pachki)')}
    assert {'sha_pachki', 'proverki', 'peredana_t', 'peredacha', 'vliv_t', 'zakryta_t', 'odobrena_t'} <= kol
    assert [x['z'] for x in P.pokazat(c, 1)['z']] == ['Z77']               # чужая (p1) строка читается
    with pytest.raises(P.PachkaError, match='одна задача — одна пачка'):
        P.sozdat(c, 1, [('Z77', sha('8'))], MAIN)


# ───────────── git cherry по-настоящему и CLI ─────────────

def _git(repo, *a):
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *a], capture_output=True, text=True, check=True).stdout.strip()


def head_cherry(r):
    """SHA коммита пачки, как его печатает git cherry (это SHA самого коммита пачки, а не копии в main)."""
    return _git(r, 'rev-parse', 'pachka')


def test_git_cherry_nastoyashchij(tmp_path):
    r = tmp_path / 'r'
    r.mkdir()
    _git(r, 'init', '-q', '-b', 'main')
    (r / 'a').write_text('1\n')
    _git(r, 'add', 'a')
    _git(r, 'commit', '-q', '-m', 'base')
    _git(r, 'checkout', '-q', '-b', 'pachka')
    (r / 'b').write_text('2\n')
    _git(r, 'add', 'b')
    _git(r, 'commit', '-q', '-m', 'pachka commit')
    head = _git(r, 'rev-parse', 'HEAD')
    assert P.razobrat_cherry(P.git_cherry(r, head, 'main'))[1] != []          # в main ещё нет
    assert P.git_predok(r, head, 'main') is False
    # cherry-pick-влив при продвинувшемся main: коммит другой (SHA не предок), но cherry видит тот же патч знаком «-»
    _git(r, 'checkout', '-q', 'main')
    (r / 'c').write_text('3\n')
    _git(r, 'add', 'c')
    _git(r, 'commit', '-q', '-m', 'main ушёл вперёд')
    _git(r, 'cherry-pick', head)
    assert P.git_predok(r, head, 'main') is False
    assert P.razobrat_cherry(P.git_cherry(r, head, 'main')) == ([head_cherry(r)], [])
    _git(r, 'reset', '-q', '--hard', 'HEAD~2')
    _git(r, 'merge', '-q', '--ff-only', 'pachka')
    vl, net = P.razobrat_cherry(P.git_cherry(r, head, 'main'))
    assert net == [] and vl == []                       # ff-влив: коммит тот же, cherry ПУСТ — поэтому влив подтверждается ещё и «SHA — предок main»
    assert P.git_predok(r, head, 'main') is True
    with pytest.raises(P.PachkaError, match='git cherry rc'):
        P.git_cherry(r, 'deadbeef' * 5, 'main')
    with pytest.raises(P.PachkaError, match='git merge-base rc'):
        P.git_predok(r, 'deadbeef' * 5, 'main')


def test_vliv_ff_pustoj_cherry_s_predkom_ok(c):
    n = do_odobrennoj(c)
    P.peredat_c1(c, n)
    with pytest.raises(P.PachkaError, match='не предок main'):
        P.vliv(c, n, '', predok=False)
    with pytest.raises(P.PachkaError, match='не предок main'):
        P.vliv(c, n, '', predok=1)                      # только настоящее True
    with pytest.raises(P.PachkaError, match='ещё нет коммитов'):
        P.vliv(c, n, f'+ {sha("2")}\n', predok=True)     # «+» сильнее предка
    P.vliv(c, n, '', predok=True)
    assert sost(c, n) == 'v_main'


def test_cli_koda_i_sostoyaniya(tmp_path, capsys):
    db = str(tmp_path / 'cli.sqlite')
    base = ['--db', db]
    assert P.main(base + ['sozdat', '1', f'Z1={sha("1")},Z2={sha("2")}', '--main', MAIN]) == 0
    assert P.main(base + ['sozdat', '1', f'Z2={sha("3")}', '--main', MAIN]) == 3            # Z2 уже занята
    assert P.main(base + ['na-proverku', '1']) == 0
    assert P.main(base + ['odobrit', '1']) == 3                                              # проверок нет
    assert P.main(base + ['proverki', '1', '--sha', sha('d'), '--main', MAIN, '--p', 'typecheck=ok', '--p', 'testy=ok']) == 0
    assert P.main(base + ['odobrit', '1']) == 0
    assert P.main(base + ['peredat', '1']) == 0
    out = capsys.readouterr().out
    assert f'пачка 1: Z1, Z2, SHA {sha("d")}, main {MAIN}, проверки testy ok, typecheck ok' in out
    assert P.main(base + ['peredat', '1']) == 3
    f = tmp_path / 'cherry.txt'
    f.write_text(f'+ {sha("1")}\n')
    assert P.main(base + ['vliv', '1', '--cherry', str(f)]) == 3
    f.write_text(f'- {sha("1")}\n')
    assert P.main(base + ['vliv', '1', '--cherry', str(f)]) == 0
    assert P.main(base + ['zakryt', '1', '--gate', 'krasnyj']) == 3
    assert P.main(base + ['zakryt', '1', '--gate', 'zelenyj']) == 0
    assert 'принять Z1' in capsys.readouterr().out
    assert P.main(base + ['spisok', '--vse']) == 0
