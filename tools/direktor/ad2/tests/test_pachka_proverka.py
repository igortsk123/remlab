"""Z180-pachka-p2 (p13): общая проверка пачки — pachka_proverka.py. Настоящий git во временной папке; прогон na-azure подменён «runner» (без cpu1 и сети)."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import pachka_proverka as P  # noqa: E402


def g(cwd, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    p = subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false'] + list(a), cwd=cwd, capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def vetka(repo, imya, fajly, ot='main'):
    """Ветка imya от ot с файлами {путь: текст}; → SHA. Возвращается на main."""
    g(repo, 'checkout', '-q', '-b', imya, ot)
    for f, t in fajly.items():
        os.makedirs(os.path.dirname(os.path.join(repo, f)) or repo, exist_ok=True)
        with open(os.path.join(repo, f), 'w') as h:
            h.write(t)
        g(repo, 'add', f)
    g(repo, 'commit', '-q', '-m', imya)
    sha = g(repo, 'rev-parse', 'HEAD')
    g(repo, 'checkout', '-q', 'main')
    return sha


@pytest.fixture
def repo(tmp_path):
    r = str(tmp_path / 'repo')
    os.makedirs(r)
    g(r, 'init', '-q', '-b', 'main')
    with open(os.path.join(r, 'obshchee.txt'), 'w') as h:
        h.write('one\n')
    g(r, 'add', '.')
    g(r, 'commit', '-q', '-m', 'start')
    return r


class Runner:
    """Подмена na-azure: смотрит файлы в копии. rc=1, если есть хоть один «bad*.flag»; если есть оба x.flag и y.flag — тоже (взаимодействие). Пишет, какие копии видел."""
    def __init__(self, nedostupno=False, padaet=None):
        self.zvanyh, self.kopii, self.skripty, self.nedostupno, self.padaet = 0, [], [], nedostupno, padaet

    def __call__(self, kopiya, skript, okno, t):
        self.zvanyh += 1
        self.kopii.append(kopiya)
        with open(os.path.join(kopiya, skript)) as h:
            self.skripty.append(h.read())
        if self.nedostupno:
            return 125, 'azure_run: cpu1 недоступен — на cpu1 мало места'
        fl = {f for f in os.listdir(kopiya) if f.endswith('.flag')}
        plohoj = any(f.startswith('bad') for f in fl) or {'x.flag', 'y.flag'} <= fl
        if self.padaet:
            plohoj = plohoj or self.padaet(fl)
        return (1, '== shag pytest\nFAILED\n== rc pytest 1\n== itog 1\n') if plohoj else (0, '== shag pytest\nok\n== rc pytest 0\n== itog 0\n')


def proverka(repo, runner, tmp_path, **kw):
    return P.Proverka(repo, 'main', fetch=False, koren=str(tmp_path / 'kopii'), runner=runner, log=lambda s: None, **kw)


def net_kopij(repo, tmp_path):
    spisok = g(repo, 'worktree', 'list', '--porcelain')
    return 'pachka-' not in spisok and not (tmp_path / 'kopii').exists() or not any(n.startswith('pachka-') for n in os.listdir(tmp_path / 'kopii'))


# ── happy path ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_vse_zelenye_odin_progon_derevo_sovpadaet(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    b = vetka(repo, 'zb', {'tests/test_b.py': 'b\n'})
    main0 = g(repo, 'rev-parse', 'main')
    r = Runner()
    itog = proverka(repo, r, tmp_path).proverit([('Z1', a), ('Z2', b)])
    assert r.zvanyh == 1                      # ОДИН прогон на всю пачку
    assert [v['status'] for v in itog['rezultat'].values()] == ['ok', 'ok']
    assert itog['vse_ok'] and itog['itog_ok'] and P.kod_vozvrata(itog) == 0
    assert itog['main_sha'] == main0          # собрано от main, SHA названа
    assert len(itog['itogovoe_derevo']) == 40 and itog['itogovoe_derevo'] != main0
    assert itog['progony'][0]['z'] == ['Z1', 'Z2']
    assert net_kopij(repo, tmp_path) and itog['kopij_ostalos'] == []


def test_kopiya_ot_svezhego_main_a_ne_ot_vetki(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    with open(os.path.join(repo, 'novoe-v-main.txt'), 'w') as h:      # main ушёл вперёд после ветки
        h.write('x\n')
    g(repo, 'add', '.')
    g(repo, 'commit', '-q', '-m', 'main ushel')
    seen = []

    def padaet(fl):
        return False
    r = Runner(padaet=padaet)
    orig = r.__call__

    def zapomnit(kopiya, skript, okno, t):
        seen.append(os.path.exists(os.path.join(kopiya, 'novoe-v-main.txt')))
        return orig(kopiya, skript, okno, t)
    itog = proverka(repo, zapomnit, tmp_path).proverit([('Z1', a)])
    assert seen == [True]                                             # в копии есть файл, которого в ветке нет — значит копия от свежего main
    assert itog['main_sha'] == g(repo, 'rev-parse', 'main')


# ── конфликты ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_konfliktnaya_otdelena_prichina_fajl_ostalnye_ok(repo, tmp_path):
    a = vetka(repo, 'za', {'obshchee.txt': 'from A\n'})
    c = vetka(repo, 'zc', {'obshchee.txt': 'from C\n'})
    b = vetka(repo, 'zb', {'tests/test_b.py': 'b\n'})
    r = Runner()
    itog = proverka(repo, r, tmp_path).proverit([('Z1', a), ('Z2', c), ('Z3', b)])
    rez = itog['rezultat']
    assert rez['Z1']['status'] == 'ok' and rez['Z3']['status'] == 'ok'
    assert rez['Z2']['status'] == 'konflikt' and 'obshchee.txt' in rez['Z2']['prichina']
    assert itog['progony'][0]['z'] == ['Z1', 'Z3']                    # конфликтная в проверяемое дерево не вошла
    assert not itog['vse_ok'] and itog['itog_ok'] and P.kod_vozvrata(itog) == 1
    assert r.zvanyh == 1 and net_kopij(repo, tmp_path)
    assert not os.path.exists(os.path.join(repo, '.git', 'MERGE_HEAD'))


def test_net_takogo_sha_eto_konflikt_a_ne_padenie(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', a), ('Z2', 'deadbeef' * 5)])
    assert itog['rezultat']['Z2']['status'] == 'konflikt' and 'нет в репозитории' in itog['rezultat']['Z2']['prichina']
    assert itog['rezultat']['Z1']['status'] == 'ok'


# ── падения и деление ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_odna_plohaya_iz_chetyrekh_delim_i_nahodim(repo, tmp_path):
    sh = [vetka(repo, f'z{i}', {f'tests/test_{i}.py': 'x\n', **({'bad1.flag': '1'} if i == 3 else {})}) for i in range(1, 5)]
    r = Runner()
    itog = proverka(repo, r, tmp_path).proverit([(f'Z{i}', s) for i, s in enumerate(sh, 1)])
    st = {z: v['status'] for z, v in itog['rezultat'].items()}
    assert st == {'Z1': 'ok', 'Z2': 'ok', 'Z3': 'upala', 'Z4': 'ok'}
    assert 'pytest' in itog['rezultat']['Z3']['prichina']
    # 1 общий + половина [Z1,Z2] + половина [Z3,Z4] + по одной Z3 (глубина 2: четвертинки = одиночки) + итоговая проверка ok-набора
    assert r.zvanyh <= 1 + 2 + 2 + 1 + 1
    assert itog['itog_ok'] and not itog['vse_ok'] and P.kod_vozvrata(itog) == 1
    assert itog['progony'][-1]['z'] == ['Z1', 'Z2', 'Z4']             # итоговое дерево — только из ok
    assert net_kopij(repo, tmp_path)


def test_delenij_ne_bolshe_dvuh_potom_po_odnoj(repo, tmp_path):
    sh = [vetka(repo, f'z{i}', {f'tests/test_{i}.py': 'x\n', **({'bad1.flag': '1'} if i in (1, 8) else {})}) for i in range(1, 9)]
    r = Runner()
    itog = proverka(repo, r, tmp_path, final=False).proverit([(f'Z{i}', s) for i, s in enumerate(sh, 1)])
    razm = [len(p['z']) for p in itog['progony']]
    assert razm[0] == 8 and razm[1] == 4                              # первое деление — пополам
    assert set(razm) <= {8, 4, 2, 1}                                  # делений два (8→4→2), дальше — по одной; четвёрок-осколков по 3 нет
    assert [z for z, v in itog['rezultat'].items() if v['status'] == 'upala'] == ['Z1', 'Z8']
    assert sum(1 for v in itog['rezultat'].values() if v['status'] == 'ok') == 6


def test_kazhdaya_zelenaya_po_odnoj_vmeste_padaet_vzaimodejstvie(repo, tmp_path):
    x = vetka(repo, 'zx', {'x.flag': '1', 'tests/test_x.py': 'x\n'})
    y = vetka(repo, 'zy', {'y.flag': '1', 'tests/test_y.py': 'y\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', x), ('Z2', y)])
    assert {v['status'] for v in itog['rezultat'].values()} == {'ok'}
    assert itog['vzaimodejstvie'] and 'взаимодействие' in itog['rezultat']['Z1']['prichina']
    assert not itog['itog_ok'] and not itog['vse_ok'] and 'вместе' in itog['zamechanie']     # итоговое дерево красное — пачку вливать нельзя


def test_odinochnaya_padayushchaya_upala(repo, tmp_path):
    a = vetka(repo, 'za', {'bad1.flag': '1', 'tests/test_a.py': 'a\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', a)])
    assert itog['rezultat']['Z1']['status'] == 'upala' and itog['itogovoe_derevo'] is None and not itog['itog_ok']


# ── cpu1 недоступна ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_cpu1_nedostupna_zadachi_ne_vinovaty(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    b = vetka(repo, 'zb', {'tests/test_b.py': 'b\n'})
    r = Runner(nedostupno=True)
    itog = proverka(repo, r, tmp_path).proverit([('Z1', a), ('Z2', b)])
    assert {v['status'] for v in itog['rezultat'].values()} == {'ne_proveryeno'}
    assert P.kod_vozvrata(itog) == 2 and r.zvanyh == 1 and not itog['itog_ok']      # не деление и не «упала»
    assert 'cpu1' in itog['rezultat']['Z1']['prichina'] and net_kopij(repo, tmp_path)


def test_kopiya_ubrana_dazhe_esli_runner_upal_isklyucheniem(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})

    def vzryv(kopiya, skript, okno, t):
        raise RuntimeError('boom')
    with pytest.raises(RuntimeError):
        proverka(repo, vzryv, tmp_path).proverit([('Z1', a)])
    assert net_kopij(repo, tmp_path) and 'pachka-' not in g(repo, 'worktree', 'list')


# ── входные данные ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_pustaya_i_dvojnaya_pachka_otkaz(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    with pytest.raises(P.PachkaProverkaError):
        proverka(repo, Runner(), tmp_path).proverit([])
    with pytest.raises(P.PachkaProverkaError):
        proverka(repo, Runner(), tmp_path).proverit([('Z1', a), ('Z1', a)])


def test_fetch_ne_udalsya_pachku_ne_sobiraem(repo, tmp_path):
    with pytest.raises(P.PachkaProverkaError):
        P.svezhij_main(repo, 'nigde/main', True)           # такого удалённого нет — молча брать старый main нельзя


# ── что запускаем ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_klassy_faylov():
    k = P.klassy(['tools/direktor/ad2/tests/test_x.py', 'tools/direktor/ad2/x.py', 'tests/unit/a.test.ts', 'tests/unit/b.test.tsx', 'app/c.tsx', 'README.md', 'tests/unit/a.test.ts'])
    assert k['pytest'] == ['tools/direktor/ad2/tests/test_x.py'] and k['py_kod'] == ['tools/direktor/ad2/x.py']
    assert k['vitest'] == ['tests/unit/a.test.ts']            # .test.tsx vitest не запускает
    assert k['ts'] == ['tests/unit/a.test.ts', 'tests/unit/b.test.tsx', 'app/c.tsx']


def test_plan_i_skript_tolko_po_suschestvuyushchim_faylam(tmp_path):
    for f in ('t/tests/test_m.py', 't/m.py', 'tests/unit/a.test.ts', 'app/c.tsx'):
        os.makedirs(os.path.dirname(tmp_path / f), exist_ok=True)
        (tmp_path / f).write_text('x')
    plan = P.plan_proverok(str(tmp_path), ['t/m.py', 'tests/unit/a.test.ts', 'app/c.tsx', 'app/net-takogo.tsx', 'tests/unit/net.test.ts'])
    assert plan == dict(typecheck=True, eslint=['tests/unit/a.test.ts', 'app/c.tsx'], pytest=['t/tests/test_m.py'], vitest=['tests/unit/a.test.ts'])
    s = P.tekst_skripta(plan)
    assert 'pnpm typecheck' in s and 'eslint tests/unit/a.test.ts app/c.tsx' in s and 'pytest -q -x t/tests/test_m.py' in s and 'vitest run tests/unit/a.test.ts' in s
    assert s.count('== rc ') == 4 and s.rstrip().endswith('exit $itog')
    pusto = P.tekst_skripta(P.plan_proverok(str(tmp_path), ['README.md']))
    assert '== nechego' in pusto and 'pnpm' not in pusto


def test_razbor_vyvoda():
    assert P.razobrat_vyvod('== rc typecheck 0\n== rc pytest 1\n== itog 1\n') == ({'typecheck': 0, 'pytest': 1}, True)
    assert P.razobrat_vyvod('мусор') == ({}, False)


def test_obryv_vyvoda_bez_itoga_ne_zelyonoe(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    itog = proverka(repo, lambda k, s, o, t: (0, 'обрыв'), tmp_path).proverit([('Z1', a)])
    assert itog['rezultat']['Z1']['status'] == 'upala'        # код 0 без строки «== itog» — не «зелёное»


def test_tekst_i_kod_vozvrata():
    itog = dict(main_sha='a' * 40, itogovoe_derevo='b' * 40, vse_ok=False, rezultat={'Z1': dict(status='ok', prichina='', sha='s'), 'Z2': dict(status='konflikt', prichina='obshchee.txt', sha='t')}, zamechanie='', kopij_ostalos=[])
    t = P.tekst(itog)
    assert 'Z2: konflikt — obshchee.txt' in t and 'ЕСТЬ ПРОБЛЕМЫ' in t and P.kod_vozvrata(itog) == 1



# ── Z180-pachka-p2, круг 2 (CR p17): настоящий remote, состав из базы, ссылка на дерево, «нечего запускать» ──────────────────────────────
import sqlite3  # noqa: E402


@pytest.fixture
def s_remote(repo, tmp_path):
    """repo с НАСТОЯЩИМ origin (локальный bare-репо): origin/main существует. → (repo, путь к bare)."""
    bare = str(tmp_path / 'origin.git')
    g(str(tmp_path), 'clone', '-q', '--bare', repo, bare)
    g(repo, 'remote', 'add', 'origin', bare)
    g(repo, 'fetch', '-q', 'origin')
    return repo, bare


def test_fetch_beret_svezhij_main_s_nastoyashchego_remote(s_remote, tmp_path):
    repo, bare = s_remote
    staryj = g(repo, 'rev-parse', 'origin/main')
    drugoj = str(tmp_path / 'drugoj')
    g(str(tmp_path), 'clone', '-q', bare, drugoj)
    with open(os.path.join(drugoj, 'novoe.txt'), 'w') as h:
        h.write('n\n')
    g(drugoj, 'add', '.')
    g(drugoj, 'commit', '-q', '-m', 'novyj main')
    novyj = g(drugoj, 'rev-parse', 'HEAD')
    g(drugoj, 'push', '-q', 'origin', 'HEAD:main')
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'}, ot='origin/main')
    itog = P.Proverka(repo, 'origin/main', fetch=True, koren=str(tmp_path / 'kopii'), runner=Runner(), log=lambda s: None).proverit([('Z1', a)])
    assert novyj != staryj and itog['main_sha'] == novyj        # свежий main подтянут, а не старый origin/main


def test_fetch_upal_pri_sushchestvuyushchej_ssylke_origin_main_otkaz(s_remote, tmp_path):
    repo, bare = s_remote
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'}, ot='origin/main')
    assert g(repo, 'rev-parse', '--verify', 'origin/main')      # СТАРАЯ ссылка на месте
    os.rename(bare, bare + '-udalen')                             # remote пропал после клона: fetch упадёт
    r = Runner()
    with pytest.raises(P.PachkaProverkaError, match='fetch'):
        P.Proverka(repo, 'origin/main', fetch=True, koren=str(tmp_path / 'kopii'), runner=r, log=lambda s: None).proverit([('Z1', a)])
    assert r.zvanyh == 0                                          # старый origin/main не взят, ничего не запускалось
    assert not (tmp_path / 'kopii').exists() or not os.listdir(tmp_path / 'kopii')


def _baza(tmp_path, stroki=None, tablica=True):
    f = str(tmp_path / 'ochered.sqlite')
    c = sqlite3.connect(f)
    if tablica:
        c.execute('CREATE TABLE pachka_z (pachka INTEGER, z TEXT, sha TEXT, aktivna INTEGER, poryadok INTEGER)')
        c.executemany('INSERT INTO pachka_z VALUES (?,?,?,?,?)', stroki or [])
    c.commit()
    c.close()
    return f


def test_sostav_iz_bazy_po_poryadku_tolko_aktivnye(tmp_path):
    f = _baza(tmp_path, [(1, 'Z2', 'bb', 1, 2), (1, 'Z1', 'aa', 1, 1), (1, 'Z3', 'cc', 0, 3), (2, 'Z9', 'dd', 1, 1)])
    assert P.sostav_iz_bazy(f, 1) == [('Z1', 'aa'), ('Z2', 'bb')]


def test_net_tablicy_pachka_z_ponyatnyj_otkaz_kod_3_bez_trassirovki(tmp_path, capsys):
    f = _baza(tmp_path, tablica=False)
    with pytest.raises(P.PachkaProverkaError, match='pachka_z'):
        P.sostav_iz_bazy(f, 1)
    assert P.main(['proverit', '--pachka', '1', '--db', f]) == 3
    err = capsys.readouterr().err
    assert '❗' in err and 'pachka_z' in err and 'Traceback' not in err


def test_net_bazy_otkaz_kod_3_i_pustoj_fajl_ne_sozdan(tmp_path, capsys):
    f = str(tmp_path / 'net-takoj.sqlite')
    assert P.main(['proverit', '--pachka', '1', '--db', f]) == 3
    assert not os.path.exists(f)                                  # чтение не создаёт пустую базу
    assert 'Traceback' not in capsys.readouterr().err


def test_itogovoe_derevo_derzhitsya_ssylkoj_posle_uborki_kopii_i_gc(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    b = vetka(repo, 'zb', {'tests/test_b.py': 'b\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', a), ('Z2', b)])
    derevo = itog['itogovoe_derevo']
    assert itog['ssylka_dereva'] == f'refs/pachka-proverka/{derevo}'
    assert g(repo, 'rev-parse', itog['ssylka_dereva']) == derevo
    g(repo, 'reflog', 'expire', '--expire=now', '--all')
    g(repo, 'gc', '-q', '--prune=now')
    g(repo, 'cat-file', '-e', derevo + '^{commit}')               # копия убрана, gc прошёл — c1 всё ещё может взять дерево по SHA
    assert net_kopij(repo, tmp_path)


def test_ssylka_tolko_pri_zelenom_itogovom_dereve(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    b = vetka(repo, 'zb', {'bad.flag': 'x\n', 'tests/test_b.py': 'b\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', a), ('Z2', b)])
    assert itog['rezultat']['Z2']['status'] == 'upala'
    assert itog['itog_ok'] and itog['ssylka_dereva']              # итоговое дерево ok-задач (Z1) зелёное — ссылка есть
    assert itog['ssylka_dereva'].endswith(itog['itogovoe_derevo'])
    plohoj = proverka(repo, Runner(), tmp_path).proverit([('Z2', b)])
    assert not plohoj['itog_ok'] and plohoj['ssylka_dereva'] is None


def test_nechego_zapuskat_otdelnyj_priznak_ne_ok(repo, tmp_path):
    a = vetka(repo, 'za', {'README.md': 'tolko tekst\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', a)])
    assert itog['rezultat']['Z1']['status'] == P.NECHEGO == 'nechego_zapuskat'
    assert itog['rezultat']['Z1']['status'] != 'ok'
    assert itog['nechego_zapuskat'] == ['Z1']
    assert 'ничего не запускалось' in P.tekst(itog) and 'Z1' in P.tekst(itog)


def test_plan_obshchij_na_pachku_nechego_tolko_kogda_net_ni_odnoj_proverki(repo, tmp_path):
    a = vetka(repo, 'za', {'tests/test_a.py': 'a\n'})
    b = vetka(repo, 'zb', {'README.md': 'tolko tekst\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', a), ('Z2', b)])
    assert itog['rezultat']['Z1']['status'] == 'ok' and itog['rezultat']['Z2']['status'] == 'ok'     # прогон один на всю пачку: тест Z1 покрывает и дерево с Z2
    assert itog['nechego_zapuskat'] == []


def test_nechego_zapuskat_ne_lomaet_itog_kod_vozvrata_nol(repo, tmp_path):
    a = vetka(repo, 'za', {'README.md': 'tolko tekst\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', a)])
    assert itog['vse_ok'] and itog['itog_ok'] and P.kod_vozvrata(itog) == 0      # не упала и не в конфликте — но признак отдельный (см. выше)


def test_nechego_zapuskat_vhodit_v_itogovyj_nabor_posle_deleniya(repo, tmp_path):
    bad = vetka(repo, 'zbad', {'bad.flag': 'x\n', 'tests/test_bad.py': 'b\n'})
    doc = vetka(repo, 'zdoc', {'README.md': 'tolko tekst\n'})
    itog = proverka(repo, Runner(), tmp_path).proverit([('Z1', bad), ('Z2', doc)])
    assert itog['rezultat']['Z1']['status'] == 'upala'
    assert itog['rezultat']['Z2']['status'] == P.NECHEGO          # в одиночку у README проверять нечего
    assert itog['itog_ok'] and itog['itogovoe_derevo']            # итоговый набор — не пустой: в него входит и Z2
    assert itog['ssylka_dereva'].endswith(itog['itogovoe_derevo'])
