"""Z180-n35: живой или мёртвый «шелл» окна (shell_zhiv.py). Деревья — настоящие снимки SNIPPET_SHELL с algor/common/router 30.12 01:38 (fixtures/shell_zhiv_snimki.json,
IP кроме 192.168.* затёрты), плюс короткие собранные деревья на каждое правило."""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import shell_zhiv as S  # noqa: E402

FIX = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', 'shell_zhiv_snimki.json'), encoding='utf-8'))
UD = S.razbor_udalennye(FIX['ps_pakardev'])
OB = "/bin/bash -c source /home/x/.claude/shell-snapshots/snapshot-bash-1.sh 2>/dev/null || true && eval 'komanda'"


def derevo(*listy, obertka_vozr=100000):
    """listy: (args, vozrast, cpu) — каждый лист висит прямо на обёртке (pid 100, ppid 1 — claude вне списка)."""
    s = ['100|1|%d|0.0|Ss|%s' % (obertka_vozr, OB)]
    for i, (a, v, c) in enumerate(listy):
        s.append('%d|100|%d|%s|S|%s' % (200 + i, v, c, a))
    return S.razbor_derevo('\n'.join(s) + '\n')


def verd(*listy, **kw):
    ud = kw.pop('ud', None)
    return S.zhiv_ili_mertv(derevo(*listy), udalennye=ud, **kw)


def okno(imya, ud=None):
    return S.zhiv_ili_mertv(S.razbor_derevo(FIX['okna'][imya]), udalennye=ud)


STAR = 3 * 3600


# ───────────────────────── настоящие окна ─────────────────────────
@pytest.mark.parametrize('w,ozhid', [
    ('remlab-a3', 'mertv'), ('remlab-a4', 'mertv'), ('remlab-a5w1', 'mertv'), ('remlab-a13', 'mertv'), ('r12', 'mertv'), ('r13', 'mertv'),
    ('remlab-a1', 'zhiv'), ('remlab-c1', 'zhiv'), ('remlab-c3', 'zhiv'), ('remlab-c8', 'zhiv'),
])
def test_okna_sverki_bez_ps(w, ozhid):
    """Вердикты сверки otchet-sverka.md совпадают, удалённый ps не нужен."""
    assert okno(w)[0] == ozhid, okno(w)


@pytest.mark.parametrize('w', ['remlab-a9', 'remlab-a10', 'remlab-a12', 'remlab-c4'])
def test_ssh_к_удалённой_команде_без_ps_неизвестно(w):
    """ssh на pakardev: без списка процессов pakardev не решаем (как сейчас — фон)."""
    assert okno(w)[0] == 'neizvestno'


@pytest.mark.parametrize('w', ['remlab-a10', 'remlab-a12', 'remlab-c4'])
def test_ssh_к_удалённой_команде_с_ps_живой(w):
    v, pr = okno(w, UD)
    assert v == 'zhiv' and 'удалённой' in pr


def test_a9_grep_завис_в_диске_мёртв():
    """Настоящее дерево pakardev: bash -lc → grep -rln в D (0,4 % CPU) + head -5 рядом; 284 мин."""
    v, pr = okno('remlab-a9', UD)
    assert v == 'mertv' and 'завис в диске' in pr and 'grep' in pr


def test_окно_без_шеллов_и_непонятное_не_мертвы():
    assert okno('remlab-a11')[0] == 'neizvestno' and 'нет' in okno('remlab-a11')[1]
    assert okno('remlab-c7', UD)[0] == 'zhiv'      # c7 на момент снимка: sleep 60
    assert verd(('mystery thing', STAR, 0.0), ud=UD)[0] == 'neizvestno'


def test_причины_называют_что_нашли():
    assert 'python3 -' in okno('remlab-a3')[1]
    assert 'cat' in okno('remlab-a4')[1]
    assert 'pgrep' in okno('remlab-a13')[1]
    assert 'cat' in okno('r12')[1]
    assert 'timeout' in okno('r13')[1]


def test_a13_две_петли_обе_найдены():
    pr = S.razbor_derevo(FIX['okna']['remlab-a13'])
    assert len([1 for lst, _ in S.listya_shellov(pr) if lst['comm'] == 'ssh']) == 2


# ───────────────────────── разбор ─────────────────────────
def test_razbor_derevo_поля_и_дети():
    pr = S.razbor_derevo('10|1|50|0.5|Ss|bash -c x\n11|10|40|2.5|S|sleep 5\n12|10|30|0.0|S|cat\nмусор\n\n@@@S\n')
    assert [p['pid'] for p in pr] == [10, 11, 12]
    assert pr[0]['deti'] == 2 and pr[1]['deti'] == 0
    assert pr[1]['vozrast'] == 40 and pr[1]['cpu'] == 2.5 and pr[1]['comm'] == 'sleep'
    assert S.razbor_derevo('') == [] and S.razbor_derevo(None) == []


def test_razbor_comm_берёт_имя_без_пути():
    assert S.razbor_derevo('1|0|5|0.0|S|/usr/bin/python3 -\n')[0]['comm'] == 'python3'


def test_razbor_udalennye():
    u = S.razbor_udalennye('  123 1  456  0.4 D   bash -lc ls\n  7 123 8 12.5 Ss sleep 1\nпросто текст\n  9 8 77 bash -lc прежний формат\n')
    assert [x['pid'] for x in u] == [123, 7]
    assert (u[0]['ppid'], u[0]['vozrast'], u[0]['cpu'], u[0]['stat']) == (1, 456, 0.4, 'D') and u[1]['comm'] == 'sleep' and u[1]['cpu'] == 12.5


def test_snippet_udalennye_поля():
    assert 'ppid=' in S.SNIPPET_UDALENNYE and 'stat=' in S.SNIPPET_UDALENNYE and 'pcpu=' in S.SNIPPET_UDALENNYE


# ── удалённая команда: «завис в диске» (синтетические ps pakardev) ──
SSHK = "ssh pakar@192.168.0.44 bash -lc grep\\ -rln\\ ZZZ-unikalnoe-slovo\\ /big/archive/*/\\ |\\ head\\ -5"


def ud_ps(*rows):
    """rows: (pid, ppid, etimes, pcpu, stat, args)"""
    return S.razbor_udalennye('\n'.join('%d %d %d %s %s %s' % r for r in rows) + '\n')


KORN = (500, 1, 9000, 0.0, 'Ss', 'bash -lc grep -rln ZZZ-unikalnoe-slovo /big/archive/*/ | head -5')


def test_завис_D_без_cpu_мёртв():
    ud = ud_ps(KORN, (501, 500, 9000, 0.4, 'D', 'grep -rln ZZZ-unikalnoe-slovo /big/archive/a/'), (502, 500, 9000, 0.0, 'S', 'head -5'))
    v, pr = verd((SSHK, STAR, 0.0), ud=ud)
    assert v == 'mertv' and pr.startswith('завис в диске (D, CPU<1 %) 150 мин')


def test_D_но_моложе_порога_не_завис():
    ud = ud_ps((500, 1, 600, 0.0, 'Ss', KORN[5]), (501, 500, 600, 0.4, 'D', 'grep -rln ZZZ-unikalnoe-slovo /big/archive/a/'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'


def test_D_с_cpu_живой():
    ud = ud_ps(KORN, (501, 500, 9000, 1.0, 'D', 'grep -rln ZZZ-unikalnoe-slovo /x/'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'
    ud = ud_ps(KORN, (501, 500, 9000, 0.0, 'D', 'grep -rln ZZZ-unikalnoe-slovo /x/'), (502, 500, 9000, 3.0, 'R', 'grep ZZZ'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'


def test_лист_в_S_не_завис():
    ud = ud_ps(KORN, (501, 500, 9000, 0.0, 'D', 'grep -rln ZZZ-unikalnoe-slovo /x/'), (502, 500, 9000, 0.0, 'S', 'ssh remlab@cpu1 sleep 99'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'
    ud = ud_ps(KORN, (501, 500, 9000, 0.0, 'S', 'grep -rln ZZZ-unikalnoe-slovo /x/'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'


def test_tail_f_рядом_не_фильтр():
    ud = ud_ps(KORN, (501, 500, 9000, 0.0, 'D', 'grep -rln ZZZ-unikalnoe-slovo /x/'), (502, 500, 9000, 0.0, 'S', 'tail -F /x/log'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'


def test_фильтр_в_другом_конвейере_не_считается():
    ud = ud_ps(KORN, (501, 500, 9000, 0.0, 'D', 'grep -rln ZZZ-unikalnoe-slovo /x/'), (510, 500, 9000, 0.0, 'Ss', 'bash x'), (502, 510, 9000, 0.0, 'S', 'head -5'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'


def test_cpu_у_промежуточного_процесса_живой():
    ud = ud_ps(KORN, (510, 500, 9000, 7.0, 'S', 'bash x'), (501, 510, 9000, 0.0, 'D', 'grep -rln ZZZ-unikalnoe-slovo /x/'))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'


def test_скрипт_на_удалённой_в_D_без_cpu_мёртв_с_cpu_жив():
    a = "ssh pakar@192.168.0.44 cd\\ /x\\ &&\\ nohup\\ bash\\ nochnoj_zapusk_v9.sh\\ &"
    rows = [(600, 1, 9000, 0.0, 'D', 'bash nochnoj_zapusk_v9.sh')]
    assert verd((a, STAR, 0.0), ud=ud_ps(*rows))[0] == 'mertv'
    rows = [(600, 1, 9000, 2.0, 'D', 'bash nochnoj_zapusk_v9.sh')]
    assert verd((a, STAR, 0.0), ud=ud_ps(*rows))[0] == 'zhiv'


def test_порог_для_удалённой_берётся_из_параметра():
    ud = ud_ps((500, 1, 600, 0.0, 'D', KORN[5]))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'zhiv'
    assert verd((SSHK, STAR, 0.0), ud=ud, porog_min=5)[0] == 'mertv'


def test_snippet_udalennye_не_режет_список():
    assert 'head' not in S.SNIPPET_UDALENNYE and 'grep' not in S.SNIPPET_UDALENNYE


def test_без_потомков_корень_в_D():
    ud = ud_ps((500, 1, 9000, 0.0, 'D', KORN[5]))
    assert verd((SSHK, STAR, 0.0), ud=ud)[0] == 'mertv'


def test_процессы_вне_обёртки_шеллом_не_считаются():
    pr = S.razbor_derevo('5|1|9999|0.0|S|node mcp-server.js\n6|1|9999|0.0|S|cat\n')
    assert S.zhiv_ili_mertv(pr)[0] == 'neizvestno'


def test_обёртка_без_детей_лист_сама():
    assert S.zhiv_ili_mertv(derevo())[0] == 'neizvestno'


# ───────────────────────── мёртвые ─────────────────────────
def test_cat_без_аргументов_старый_мёртв():
    assert verd(('cat', STAR, 0.0))[0] == 'mertv'
    assert verd(('cat -', STAR, 0.0))[0] == 'mertv'


def test_cat_с_файлом_не_мёртв():
    assert verd(('cat /var/log/big.log', STAR, 0.0))[0] == 'neizvestno'


def test_cat_моложе_порога_не_мёртв():
    assert verd(('cat', 29 * 60, 0.0))[0] == 'neizvestno'
    assert verd(('cat', 31 * 60, 0.0))[0] == 'mertv'


def test_порог_параметр():
    assert verd(('cat', 29 * 60, 0.0), porog_min=10)[0] == 'mertv'
    assert verd(('cat', 29 * 60, 0.0), porog_min=60)[0] == 'neizvestno'


def test_python_stdin_мёртв():
    assert verd(('python3 -', STAR, 0.0))[0] == 'mertv'
    assert verd(('python3 -', 100, 0.0))[0] == 'neizvestno'
    assert verd(('python3 script.py', STAR, 0.0))[0] == 'neizvestno'


def test_ssh_cat_в_конце_мёртв():
    a = "ssh -o BatchMode=yes pakar@192.168.0.44 cd\\ /x\\ &&\\ bash\\ -lc\\ cd\\ y\\ &&\\ cat\\ >>\\ /dev/null"
    assert verd((a, STAR, 0.0))[0] == 'mertv'
    a2 = "ssh -o BatchMode=yes pakar@192.168.0.44 bash -lc cat > /tmp/f.sh"
    assert verd((a2, STAR, 0.0))[0] == 'mertv'


def test_ssh_cat_в_конце_конвейера_не_мёртв():
    a = "ssh pakar@192.168.0.44 bash -lc 'ls | cat'"
    assert verd((a, STAR, 0.0))[0] == 'neizvestno'


def test_ssh_timeout_давно_вышел_мёртв():
    a = "ssh pakar@192.168.0.44 bash -lc nice\\ -n\\ 15\\ timeout\\ 100\\ find\\ /x\\ -name\\ y"
    assert verd((a, 100 + S.ZAPAS_TIMEOUT_S + 5, 0.0))[0] == 'mertv'
    assert verd((a, 100 + 30, 0.0))[0] == 'neizvestno'


def test_pgrep_f_сам_себя_мёртв():
    a = 'ssh pakar@192.168.0.44 bash -lc while\\ pgrep\\ -f\\ a13_sohr_zapusk.sh\\ >/dev/null;\\ do\\ sleep\\ 10;\\ done;\\ tail\\ -1\\ x'
    v, pr = verd((a, STAR, 0.0))
    assert v == 'mertv' and 'a13_sohr_zapusk.sh' in pr


def test_pgrep_f_с_приёмом_скобки_не_сам_себя():
    a = 'ssh pakar@192.168.0.44 bash -lc while\\ pgrep\\ -f\\ "[a]13_sohr_zapusk.sh"\\ >/dev/null;\\ do\\ sleep\\ 10;\\ done'
    assert verd((a, STAR, 0.0))[0] != 'mertv'


def test_ssh_cat_молодой_не_мёртв():
    a = "ssh -o BatchMode=yes pakar@192.168.0.44 bash -lc cd\\ y\\ &&\\ cat\\ >>\\ /dev/null"
    assert verd((a, 60, 0.0))[0] == 'neizvestno'


def test_ssh_cat_после_конвейера_не_мёртв():
    a = "ssh -o BatchMode=yes pakar@192.168.0.44 bash -lc ls\\ /x\\ |\\ cat"
    assert verd((a, STAR, 0.0))[0] == 'neizvestno'


def test_не_bash_с_eval_в_строке_не_обёртка():
    pr = S.razbor_derevo('100|1|99999|0.0|S|python3 -c shell-snapshots eval\n101|100|99999|0.0|S|cat\n')
    assert S.zhiv_ili_mertv(pr) == ('neizvestno', 'шеллов нет')


def test_локальная_петля_pgrep_f_сама_себя_лист_sleep_молодой():
    """Лист — вечно свежий sleep 10, а петля выше (bash -c в обёртке) ждёт сама себя: мёртв по шеллу, не по листу."""
    loop = "/bin/bash -c source /h/.claude/shell-snapshots/s.sh && eval 'while pgrep -f nochnoj.sh >/dev/null; do sleep 10; done'"
    pr = S.razbor_derevo('100|1|%d|0.0|Ss|%s\n101|100|%d|0.0|S|sleep 10\n' % (STAR, loop, 4))
    v, pr_ = S.zhiv_ili_mertv(pr)
    assert v == 'mertv' and 'nochnoj.sh' in pr_


def test_обёртка_без_листьев_неизвестно():
    assert S.zhiv_ili_mertv(S.razbor_derevo('100|1|99999|0.0|Ss|%s\n' % OB)) == ('neizvestno', 'шеллов нет')


def test_pgrep_без_f_не_самоссылка():
    a = 'bash -c while pgrep a13_sohr >/dev/null; do sleep 10; done'
    assert verd((a, STAR, 0.0))[0] == 'neizvestno'


def test_pgrep_самоссылка_но_шелл_молодой_неизвестно():
    a = 'ssh pakar@192.168.0.44 bash -lc while\\ pgrep\\ -f\\ zzz.sh;\\ do\\ sleep\\ 1;\\ done'
    v = S.zhiv_ili_mertv(derevo((a, 120, 0.0), obertka_vozr=300))
    assert v[0] == 'neizvestno'


def test_ssh_к_команде_которой_нет_мёртв_с_ps():
    a = "ssh pakar@192.168.0.44 bash -lc grep\\ Z999\\ /nope/file.txt;\\ cat\\ /x/y"
    assert verd((a, STAR, 0.0), ud=UD)[0] == 'mertv'
    assert verd((a, STAR, 0.0))[0] == 'neizvestno'
    assert verd((a, 100, 0.0), ud=UD)[0] == 'neizvestno'


def test_все_листья_мёртвы_мёртвое_окно():
    assert verd(('cat', STAR, 0.0), ('python3 -', STAR, 0.0))[0] == 'mertv'


# ───────────────────────── живые ─────────────────────────
@pytest.mark.parametrize('a', ['sleep 2580', 'tail -F /x/log', 'tail -f /x/log', 'find / -name x', 'pytest -q tools', '/usr/bin/python3 -m pytest -q x', 'node build.js', 'git fetch'])
def test_рабочие_листья_живые(a):
    assert verd((a, STAR, 0.0))[0] == 'zhiv'


def test_любой_лист_с_cpu_живой():
    assert verd(('cat', STAR, 5.0))[0] == 'zhiv'
    assert verd(('python3 -', STAR, 1.0))[0] == 'zhiv'
    assert verd(('weirdtool --x', STAR, 12.3))[0] == 'zhiv'
    assert verd(('cat', STAR, 0.9))[0] == 'mertv'


def test_ssh_монитор_tail_живой():
    a = 'ssh pakar@192.168.0.44 tail\\ -n0\\ -F\\ /x/ochered.log\\ |\\ grep\\ --line-buffered\\ y'
    assert verd((a, STAR, 0.0))[0] == 'zhiv'


def test_мёртвый_и_живой_лист_окно_живое():
    assert verd(('cat', STAR, 0.0), ('sleep 60', 10, 0.0))[0] == 'zhiv'


def test_мёртвый_и_неизвестный_лист_неизвестно():
    assert verd(('cat', STAR, 0.0), ('mystery thing', STAR, 0.0))[0] == 'neizvestno'


def test_ssh_с_живой_удалённой_командой():
    a = "ssh pakar@192.168.0.44 cd\\ /h/remlab-logs/T-20261229-z203\\ &&\\ nohup\\ setsid\\ bash\\ nochnye_popytki_v3.sh\\ >\\ /dev/null\\ &"
    assert verd((a, STAR, 0.0), ud=UD)[0] == 'zhiv'


def test_ssh_на_другой_хост_по_ps_pakardev_не_решаем():
    """Команды нет в ps pakardev, но ssh идёт на cpu1 — ps pakardev тут ни при чём."""
    a = "ssh -i /h/.ssh/k remlab@10.0.0.1 bash -lc ./sborka.sh\\ --long"
    assert verd((a, STAR, 0.0), ud=UD)[0] == 'neizvestno'
    a2 = "ssh common@192.168.0.45 bash -lc ./sborka.sh\\ --long"
    assert verd((a2, STAR, 0.0), ud=UD)[0] == 'neizvestno'


def test_ssh_неизвестное_без_ps():
    assert verd(('ssh pakar@192.168.0.44 some-command', STAR, 0.0))[0] == 'neizvestno'


# ───────────────────────── SNIPPET ─────────────────────────
def test_snippet_синтаксис_bash():
    r = subprocess.run(['bash', '-n'], input=S.SNIPPET_SHELL, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_snippet_только_чтение():
    for bad in ('kill', 'rm ', 'send-keys', '>>', 'tee ', 'sudo'):
        assert bad not in S.SNIPPET_SHELL


def test_snippet_на_живом_дереве_процессов():
    """Настоящий bash с детьми: tmux — заглушка, отдаёт pid корня; SNIPPET должен вернуть потомков и разобраться."""
    p = subprocess.Popen(['bash', '-c', 'sleep 4 & sleep 5; wait'], stdout=subprocess.DEVNULL)
    try:
        import time
        time.sleep(0.6)
        sk = "tmux() { echo %d; }\ni=x:y\n%s" % (p.pid, S.SNIPPET_SHELL)
        out = subprocess.run(['bash', '-c', sk], capture_output=True, text=True).stdout
        assert out.startswith('@@@S')
        pr = S.razbor_derevo(out)
        assert sorted(x['comm'] for x in pr) == ['sleep', 'sleep']
        assert all(0 <= x['vozrast'] < 10 and x['ppid'] == p.pid for x in pr)
        assert S.zhiv_ili_mertv(pr)[0] == 'neizvestno'     # это не обёртка Claude, шеллов нет
    finally:
        p.wait(timeout=10)


def test_snippet_без_панели_пусто():
    out = subprocess.run(['bash', '-c', "tmux() { return 1; }\ni=x\n" + S.SNIPPET_SHELL], capture_output=True, text=True).stdout
    assert S.razbor_derevo(out) == []
