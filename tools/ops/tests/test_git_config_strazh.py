"""Z180-n33ф2 (c6): тесты сторожа «ОБЩИЙ .git/config» — `obhod_rabochie.git_config_strazh` (директор 30.12 07:28: core.worktree в общем config подменил дерево всем копиям).
Три слоя:
1) САМА КОМАНДА `GIT_CONFIG_CMD` на НАСТОЯЩЕМ git (файл config во временной папке, `git config --file`; общий .git/config и репозитории не трогаются):
   норма (core.bare=false, repositoryformatversion, filemode, sshCommand, user.*) не попадает в вывод; core.worktree / hooksPath / bare=true / sparseCheckout / gitdir — попадают; git не отвечает — вывод пуст;
2) РАЗБОР вывода `git_config_strazh`: норма молчит, опасное даёт ОДНУ строку ключу `dir git-config`, регистр ключей, пустой вывод, код ≠ 0, OSError;
3) ЧАСТОТА: `pisat_direktoru(raz_min=GIT_CONFIG_RAZ_MIN)` и `main` — не чаще раза в 15 мин, одна строка за запуск.
ВАЖНО: под хуком git в окружении стоят GIT_DIR/GIT_WORK_TREE — `git -C tmp config` писал бы в НАСТОЯЩИЙ репозиторий (test_git_config_untouched.py); здесь только `--file` и очищенное окружение."""
import json
import os
import re
import subprocess
import sys
import time
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402

REMLAB = '/home/pakar/igor/remlab'
KOMANDA_GIT = 'git -C /home/pakar/igor/remlab config --local'
TEKST_OPASNOE = '❗ ОБЩИЙ git config pakardev'
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
BUSY = ['● Правлю тест', '✢ Manifesting… (3m 4s · ↓ 3.6k tokens)', '❯ ', '  ⏵⏵ accept edits on (shift+tab to cycle) · esc to interrupt']


@pytest.fixture(autouse=True)
def vremennoe_zhivoe(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))


# ───────────── 1. КОМАНДА на настоящем git ─────────────
def _chistoe_okruzhenie(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(HOME=str(tmp_path), GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null', GIT_CONFIG_NOSYSTEM='1')
    return env


def _komanda_na_faile(fajl):
    """Настоящая команда сторожа, только вместо общего config — файл во временной папке."""
    assert O.GIT_CONFIG_CMD.count(KOMANDA_GIT) == 1, 'команда сторожа изменилась — поправить подмену'
    return O.GIT_CONFIG_CMD.replace(KOMANDA_GIT, f"git config --file '{fajl}'")


def _zapisat(fajl, env, *pary):
    for k, v in pary:
        subprocess.run(['git', 'config', '--file', str(fajl), k, v], env=env, check=True, capture_output=True)


def _vyvod_komandy(tmp_path, *pary, est_fajl=True):
    env = _chistoe_okruzhenie(tmp_path)
    fajl = tmp_path / 'config-proba'
    if est_fajl:
        _zapisat(fajl, env, *pary)
    p = subprocess.run(['bash', '-c', _komanda_na_faile(fajl)], env=env, capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout


NORMA = (('core.repositoryformatversion', '0'), ('core.filemode', 'true'), ('core.bare', 'false'), ('core.logallrefupdates', 'true'),
         ('core.sshCommand', 'ssh -i /home/x/.ssh/k'), ('user.name', 't'), ('user.email', 't@t'), ('remote.origin.url', 'git@x:y.git'),
         ('branch.main.remote', 'origin'), ('extensions.worktreeConfig', 'true'), ('core.worktreeprune', '1'))


def test_k1_komanda_norma_ne_popadaet_v_vyvod(tmp_path):
    rc, out = _vyvod_komandy(tmp_path, *NORMA)
    assert rc == 0
    klyuchi = {ln.split()[0] for ln in out.splitlines()}
    assert klyuchi <= {'core.bare'}, klyuchi      # repositoryformatversion, filemode, sshcommand, user.*, remote.*, branch.* — молчат; из ядра команда отдаёт только ключи из списка
    assert O.git_config_strazh(lambda m, k, v: (rc, out)) is None      # и вместе с разбором: норма — тишина


@pytest.mark.parametrize('klyuch,znachenie,imya', [
    ('core.worktree', '/home/pakar/remlab-logs/T-1/t', 'core.worktree'),
    ('core.hooksPath', '/tmp/hooks', 'core.hookspath'),
    ('core.bare', 'true', 'core.bare'),
    ('core.sparseCheckout', 'true', 'core.sparsecheckout'),
    ('core.gitdir', '/x/.git', 'core.gitdir'),
])
def test_k2_komanda_opasnoe_popadaet_v_vyvod_i_dayot_stroku_direktoru(tmp_path, klyuch, znachenie, imya):
    rc, out = _vyvod_komandy(tmp_path, *NORMA, (klyuch, znachenie))
    assert rc == 0 and imya in {ln.split()[0] for ln in out.splitlines()}, out
    r = O.git_config_strazh(lambda m, k, v: (rc, out))
    assert r and r[0] == 'dir git-config' and f'{imya}={znachenie}' in r[1] and TEKST_OPASNOE in r[1]


def test_k3_komanda_bare_false_ne_trevoga_a_bare_true_trevoga_na_odnom_file(tmp_path):
    rc, out = _vyvod_komandy(tmp_path, ('core.bare', 'false'))
    assert O.git_config_strazh(lambda m, k, v: (rc, out)) is None
    (tmp_path / 'b').mkdir()
    rc, out = _vyvod_komandy(tmp_path / 'b', ('core.bare', 'true'))
    assert O.git_config_strazh(lambda m, k, v: (rc, out))[1].count('core.bare=true') == 1


def test_k4_komanda_git_ne_otvetil_net_fajla_vyvod_pust_i_strazh_molchit(tmp_path):
    rc, out = _vyvod_komandy(tmp_path, est_fajl=False)      # git ругается в stderr; «; true» — код 0, вывод пуст
    assert rc == 0 and out == '' and O.git_config_strazh(lambda m, k, v: (rc, out)) is None


# ───────────── 2. РАЗБОР вывода ─────────────
def _gc(out, rc=0):
    return O.git_config_strazh(lambda m, k, v: (rc, out))


@pytest.mark.parametrize('out', ['', '\n', '   \n\n', 'core.bare false\n', 'core.bare False\n', 'core.bare 0\n', 'core.bare no\n', 'core.bare off\n', 'core.bare\n',
                                 'branch.worktree-x.remote origin\n', 'remote.origin.url git@x:y\n'])
def test_r1_chisto_ne_srabatyvaet(out):
    assert _gc(out) is None


@pytest.mark.parametrize('ln', ['core.worktree /home/pakar/x', 'core.hookspath /tmp/h', 'core.bare true', 'core.sparsecheckout true', 'core.gitdir /x'])
def test_r2_opasnyj_klyuch_dayot_odnu_stroku_s_klyuchom_i_znacheniem(ln):
    r = _gc('core.bare false\n' + ln + '\n')
    k, v = ln.split(' ', 1)
    assert r and r[0] == 'dir git-config' and f'{k}={v}' in r[1] and '\n' not in r[1] and r[1].startswith(TEKST_OPASNOE)
    assert 'core.bare=false' not in r[1]      # норма рядом не попадает в строку


@pytest.mark.parametrize('ln,ozhid', [('core.hooksPath /tmp/h', 'core.hookspath=/tmp/h'), ('CORE.WORKTREE /x', 'core.worktree=/x'), ('Core.SparseCheckout true', 'core.sparsecheckout=true'),
                                      ('core.GITDIR /d', 'core.gitdir=/d'), ('CORE.BARE TRUE', 'core.bare=TRUE'), ('core.bare  True', 'core.bare=True')])
def test_r3_registr_klyuchej_i_znachenij(ln, ozhid):
    r = _gc(ln + '\n')
    assert r and ozhid in r[1]


def test_r4_neskolko_opasnyh_vse_v_odnoj_stroke_znachenie_obrezano_do_80():
    r = _gc('core.worktree /a\ncore.hookspath /b\ncore.bare false\ncore.gitdir ' + 'x' * 200 + '\n')
    assert r[1].count('\n') == 0 and 'core.worktree=/a' in r[1] and 'core.hookspath=/b' in r[1] and 'core.gitdir=' + 'x' * 80 + ',' not in r[1]
    assert 'core.gitdir=' + 'x' * 80 in r[1] and 'x' * 81 not in r[1] and 'core.bare=false' not in r[1]


def test_r5_ne_otvetil_kod_ne_nol_i_oshibka_komandy_molchim_dazhe_s_vyvodom():
    assert _gc('core.worktree /x\n', rc=255) is None and _gc('core.worktree /x\n', rc=1) is None and _gc('fatal: not a git repository\n', rc=128) is None


def test_r6_oserror_ssh_molchim():
    def zapusk(m, k, v):
        raise OSError('ssh упал')
    assert O.git_config_strazh(zapusk) is None


def test_r7_spravshivaem_pakardev_i_imenno_nashu_komandu():
    zvano = []

    def zapusk(m, k, v):
        zvano.append((m, k, v))
        return 0, ''
    assert O.git_config_strazh(zapusk) is None and zvano == [('pakardev', O.GIT_CONFIG_CMD, '')]


def test_r8_stroka_pro_obshchij_config_nazyvaet_put_i_pravilo():
    r = _gc('core.worktree /x\n')
    assert '/home/pakar/igor/remlab/.git/config' in r[1] and 'не коммитить' in r[1] and 'git config --unset' in r[1]


# ───────────── 3. ЧАСТОТА ─────────────
def _pisat(sost, teper, tx='❗ ОБЩИЙ git config pakardev: core.worktree=/x'):
    calls = []

    def zapusk(m, k, v):
        calls.append((m, k))
        return 0
    itogi = O.pisat_direktoru([('dir git-config', tx)], zapusk, sost, teper, raz_min=O.GIT_CONFIG_RAZ_MIN)
    return calls, itogi


def test_c1_pisat_direktoru_ne_chashche_15_min_14_net_15_da():
    assert O.GIT_CONFIG_RAZ_MIN == 15 and O.DIR_RAZ_MIN == 60      # 15 — свой, часовой не годится (иначе сторож молчал бы час)
    t = 1_800_000_000.0
    calls, itogi = _pisat({'dir git-config': t - 14 * 60}, t)
    assert calls == [] and itogi[0][1] == 'недавно писали'
    sost = {'dir git-config': t - 15 * 60}
    calls, itogi = _pisat(sost, t)
    assert len(calls) == 1 and itogi[0][1] == 'записано в ХОД' and sost['dir git-config'] == t and 'core.worktree=/x' in calls[0][1]
    calls, _ = _pisat(sost, t + 60)      # сразу после записи — снова тишина
    assert calls == []


def test_c2_pisat_direktoru_ne_pomnit_zapisi_pri_oshibke_povtor_na_sleduyushchem_kruge():
    sost = {}
    t = 1_800_000_000.0
    itogi = O.pisat_direktoru([('dir git-config', 'x')], lambda m, k, v: 7, sost, t, raz_min=O.GIT_CONFIG_RAZ_MIN)
    assert itogi[0][1].startswith('не записано') and 'dir git-config' not in sost


def _main(tmp_path, monkeypatch, capsys, git_out, argv=(), sost=None, git_rc=0):
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] c2 → директору: готово\n')
    if sost is not None:
        (tmp_path / 'st.json').write_text(json.dumps(sost), encoding='utf-8')
    snimok = f'@@@NOW 18:05\n@@@W|work|remlab-a8|@1|{REMLAB}\n' + '\n'.join(BUSY) + '\n@@@Z\n\n@@@M\n\n@@@V\n\n'
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append((m, k))
        if k.startswith('find '):
            return 0, '14\n', ''
        if k == O.GIT_CONFIG_CMD:
            return git_rc, git_out, ''
        if m == 'algor' and k == 'bash -s':
            return 0, snimok, ''
        return 0, '', ''

    monkeypatch.setitem(sys.modules, 'napr', types.SimpleNamespace(zapusk=zapusk))
    assert O.main(list(argv)) == 0
    return capsys.readouterr().out, calls


def _v_hod(calls):
    return [k for m, k in calls if m == 'pakardev' and 'hod_vremya.py' in k and 'ОБЩИЙ git config' in k]


def test_c3_main_opasnoe_odna_stroka_direktoru_za_zapusk_s_obeimi_klyuchami(tmp_path, monkeypatch, capsys):
    out, calls = _main(tmp_path, monkeypatch, capsys, 'core.worktree /t\ncore.hookspath /h\ncore.bare false\n')
    zap = _v_hod(calls)
    assert len(zap) == 1 and 'core.worktree=/t' in zap[0] and 'core.hookspath=/h' in zap[0] and zap[0].count('ИИ-директор') == 1
    assert 'core.bare=false' not in zap[0]
    assert 'dir git-config' in json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))
    assert len([1 for m, k in calls if k == O.GIT_CONFIG_CMD]) == 1      # спросили общий config один раз


def test_c4_main_chisto_nichego_ne_pishet(tmp_path, monkeypatch, capsys):
    out, calls = _main(tmp_path, monkeypatch, capsys, 'core.bare false\n')
    assert _v_hod(calls) == [] and 'dir git-config' not in json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))


def test_c5_main_git_ne_otvetil_ne_pishet(tmp_path, monkeypatch, capsys):
    out, calls = _main(tmp_path, monkeypatch, capsys, 'core.worktree /t\n', git_rc=255)
    assert _v_hod(calls) == []


def test_c6_main_povtor_ne_chashche_15_min_14_net_16_da(tmp_path, monkeypatch, capsys):
    now = time.time()
    _, calls = _main(tmp_path, monkeypatch, capsys, 'core.worktree /t\n', sost={'dir git-config': now - 14 * 60})
    assert _v_hod(calls) == []
    _, calls = _main(tmp_path, monkeypatch, capsys, 'core.worktree /t\n', sost={'dir git-config': now - 16 * 60})
    assert len(_v_hod(calls)) == 1      # через 16 мин снова (а не через час: у сторожа свой интервал)


def test_c7_main_dva_zapuska_podryad_vtoroj_molchit(tmp_path, monkeypatch, capsys):
    _, calls = _main(tmp_path, monkeypatch, capsys, 'core.worktree /t\n')
    assert len(_v_hod(calls)) == 1
    st = json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))
    _, calls2 = _main(tmp_path, monkeypatch, capsys, 'core.worktree /t\n', sost=st)
    assert _v_hod(calls2) == []


def test_c8_vydacha_suho_pechataet_sostoyanie_config_i_ne_pishet_v_hod(tmp_path, monkeypatch, capsys):
    out, calls = _main(tmp_path, monkeypatch, capsys, 'core.worktree /t\n', argv=['--vydacha-suho'])
    assert TEKST_OPASNOE in out and 'core.worktree=/t' in out and _v_hod(calls) == [] and not (tmp_path / 'st.json').exists()
    out2, _ = _main(tmp_path, monkeypatch, capsys, 'core.bare false\n', argv=['--vydacha-suho'])
    assert 'общий git config pakardev: чисто' in out2


def test_c9_komanda_zakryta_na_core_klyuchi_i_regex_znaet_pyat_klyuchej():
    rx = re.compile(r'"\^(.*)\$"').search(O.GIT_CONFIG_CMD).group(1)
    for k in ('core.worktree', 'core.bare', 'core.hookspath', 'core.sparsecheckout', 'core.gitdir'):
        assert re.fullmatch(rx, k), k
    for k in ('core.filemode', 'core.repositoryformatversion', 'core.sshcommand', 'core.worktreeprune', 'user.name', 'extensions.worktreeconfig'):
        assert not re.fullmatch(rx, k), k
    assert '--local' in O.GIT_CONFIG_CMD and O.GIT_CONFIG_CMD.rstrip().endswith('; true')
