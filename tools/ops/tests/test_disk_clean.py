"""Тесты уборки диска DEV второго круга `tools/ops/disk_clean.py` — только на временной папке и подставных данных.

Настоящие данные, docker и база не трогаются: база и docker — подставными функциями, git — настоящий, но в своём временном репо.
Запуск: `python -m pytest tools/ops/tests/test_disk_clean.py -q`.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import disk_clean as dc  # noqa: E402

OLD = time.time() - 30 * 86400
NOREFS = ([], [])


def age(path, t=OLD):
    for dp, dn, fn in os.walk(path, topdown=False):
        for n in fn:
            os.utime(os.path.join(dp, n), (t, t), follow_symlinks=False)
        os.utime(dp, (t, t))


def mk(p: Path, body=b'x' * 5000):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    return p


@pytest.fixture(autouse=True)
def _no_git_hook_env(monkeypatch):
    """Из git-хука (pre-push) приходят GIT_DIR/GIT_INDEX_FILE/GIT_WORK_TREE: и тест, и сам disk_clean (git -C …) читали бы НАСТОЯЩИЙ репозиторий (T-20261121-184)."""
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(k)


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('DISK_CLEAN_HOME', str(tmp_path))
    return tmp_path


def git(*a, cwd):
    # из git-хука пришли бы GIT_DIR/GIT_INDEX_FILE и `init` лёг бы в НАСТОЯЩИЙ репозиторий (21.11, T-20261121-184): GIT_* убираем, свои ставим
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    subprocess.run(['git', *a], cwd=cwd, check=True, capture_output=True, env=env)


@pytest.fixture()
def repo(home):
    r = home / 'igor' / 'remlab'
    r.mkdir(parents=True)
    git('init', '-q', '-b', 'main', cwd=r)
    mk(r / 'a.txt')
    git('add', '.', cwd=r)
    git('commit', '-qm', 'init', cwd=r)
    wt = r / '.claude' / 'worktrees'
    for name in ('merged', 'unmerged', 'dirty', 'untracked', 'fresh', 'picked', 'busy'):
        git('worktree', 'add', '-q', '-b', f'worktree-{name}', str(wt / name), cwd=r)
    git('commit', '-q', '--allow-empty', '-m', 'своё', cwd=wt / 'unmerged')
    mk(wt / 'picked' / 'p.txt')                               # коммит ветки перенесён в main cherry-pick'ом
    git('add', '.', cwd=wt / 'picked')
    git('commit', '-qm', 'перенос', cwd=wt / 'picked')
    git('cherry-pick', 'worktree-picked', cwd=r)
    mk(wt / 'dirty' / 'a.txt', b'changed')
    mk(wt / 'untracked' / 'draft.md')
    for name in ('merged', 'unmerged', 'dirty', 'untracked', 'picked', 'busy'):
        age(wt / name)
    return r


RULE_WT = {'id': 'worktrees', 'kind': 'worktree', 'repo': '~/igor/remlab', 'dir': '.claude/worktrees', 'main': 'main', 'idle_h': 48}


def test_worktree_only_merged_clean_idle(repo):
    busy = str(repo / '.claude' / 'worktrees' / 'busy')
    items, kept = dc.rule_worktree(RULE_WT, ([busy + '/sub'], []), time.time())
    got = {os.path.basename(i['target']) for i in items}
    assert got == {'merged', 'picked'}, got
    why = {os.path.basename(t): w for t, w in kept}
    assert 'не влита' in why['unmerged'] and '1 коммитов' in why['unmerged']
    assert 'незакоммиченное' in why['dirty']
    assert 'незакоммиченное' in why['untracked'], 'неотслеживаемый черновик держит копию'
    assert 'менялась' in why['fresh']
    assert why['busy'] == 'в ней работает процесс'
    assert all(i['act'][0] == 'git-wt' for i in items)


def test_worktree_node_modules_link(repo, home):
    """Ссылка node_modules → основная копия: не «правка»; при удалении снимается ссылка, цель цела."""
    target = home / 'shared-nm'
    mk(target / 'pkg' / 'index.js')
    wt = repo / '.claude' / 'worktrees'
    git('worktree', 'add', '-q', '-b', 'worktree-linked', str(wt / 'linked'), cwd=repo)
    os.symlink(target, wt / 'linked' / 'node_modules')
    age(wt / 'linked')
    os.utime(wt / 'linked' / 'node_modules', (OLD, OLD), follow_symlinks=False)
    rule = dict(RULE_WT, untracked_links=['node_modules'])
    items, kept = dc.rule_worktree(rule, NOREFS, time.time())
    it = next(i for i in items if i['target'].endswith('linked'))
    assert it['act'][3:] == [str(wt / 'linked' / 'node_modules')]
    items2, kept2 = dc.rule_worktree(RULE_WT, NOREFS, time.time())   # без untracked_links — та же ссылка держит копию
    assert 'незакоммиченное' in dict((os.path.basename(t), w) for t, w in kept2)['linked']
    freed, err = dc.remove(it, {})
    assert err is None and not (wt / 'linked').exists() and (target / 'pkg' / 'index.js').exists()


def test_worktree_keep_and_locked(repo):
    git('worktree', 'lock', str(repo / '.claude' / 'worktrees' / 'picked'), cwd=repo)
    busy = str(repo / '.claude' / 'worktrees' / 'busy')
    items, kept = dc.rule_worktree(dict(RULE_WT, keep=['merged']), ([busy], []), time.time())
    assert not items
    why = {os.path.basename(t): w for t, w in kept}
    assert why['merged'] == 'в списке keep' and why['picked'] == 'locked'


def test_worktree_remove_keeps_branch(repo):
    items, _ = dc.rule_worktree(RULE_WT, NOREFS, time.time())
    it = next(i for i in items if i['target'].endswith('merged'))
    freed, err = dc.remove(it, {})
    assert err is None and not os.path.exists(it['target'])
    out = subprocess.run(['git', 'branch', '--list', 'worktree-merged'], cwd=repo, capture_output=True, text=True).stdout
    assert 'worktree-merged' in out, 'ветка остаётся'


def test_worktree_remove_refuses_dirty(repo):
    p = str(repo / '.claude' / 'worktrees' / 'dirty')
    freed, err = dc.remove({'rule': 'worktrees', 'target': p, 'bytes': 1, 'act': ['git-wt', str(repo), p]}, {})
    assert err and os.path.isdir(p), 'грязную копию git без --force не отдаёт, даже если кандидат подсунут'


def test_cache_dirs(home):
    old = home / 'remlab-logs' / 'floorplan-bench' / 'cache-t01'
    mk(old / 'an-1.pkl')
    age(old)
    new = home / 'remlab-logs' / 'floorplan-bench' / 'cache-t02'
    mk(new / 'an-2.pkl')
    held = home / 'remlab-logs' / 'floorplan-bench' / 'cache-t03'
    mk(held / 'an-3.pkl')
    age(held)
    keep = home / 'remlab-logs' / 'floorplan-bench' / 'inputs'
    mk(keep / 'A.jpg')
    age(keep)
    R = {'id': 'bench_cache', 'kind': 'cache_dirs', 'globs': ['~/remlab-logs/floorplan-bench/cache-*'], 'idle_days': 7}
    items, kept = dc.rule_cache_dirs(R, ([], [f'FP_CACHE={held} python bench.py']), time.time())
    assert [os.path.basename(i['target']) for i in items] == ['cache-t01']
    assert {os.path.basename(t) for t, _ in kept} == {'cache-t02', 'cache-t03'}
    assert items[0]['bytes'] > 0
    again, _ = dc.rule_cache_dirs(R, NOREFS, time.time())
    assert 'cache-t01' in {os.path.basename(i['target']) for i in again}, 'свой обход (atime папки) не делает кэш «свежим»'


def test_cache_read_recently_is_kept(home):
    p = home / 'c' / 'cache-x'
    f = mk(p / 'an.pkl')
    age(p)
    os.utime(f, (time.time(), OLD))     # читали сейчас, писали давно
    items, _ = dc.rule_cache_dirs({'id': 'c', 'globs': ['~/c/cache-*'], 'idle_days': 7}, NOREFS, time.time())
    assert not items


def mesh_tree(home):
    root = home / 'scout-scenes' / 'meshes-hunyuan' / 'meshes' / 'hunyuan21' / 'v2'
    gens = {}
    for sku, gs in {'112923_1': ['aaaa0001', 'aaaa0002', 'aaaa0003'], '112923_2': ['bbbb0001', 'bbbb0002'],
                    '112923_3': ['cccc0001'], '112923_4': ['dddd0001', 'dddd0002'], '112923_5': ['eeee0001', 'eeee0002']}.items():
        for k, g in enumerate(gs):
            d = root / sku / g
            for f in ('model.glb', 'shape.glb', 'input.png', 'cutout.png', 'source.jpg'):
                mk(d / f)
            mk(d / 'manifest.json', b'{}')
            mk(d / 'verdict.json', b'{}')
            age(d, OLD + k * 3600)       # последнее — самое свежее
            gens[g] = d
    mk(gens['bbbb0001'] / 'repair.json', b'{}')
    age(gens['bbbb0001'], OLD)
    return root, gens


def test_mesh_old_generations(home):
    root, gens = mesh_tree(home)
    mk(home / 'reg.json', json.dumps({'a': {'local_path': f'{root}/112923_5/eeee0001/model.glb'}}).encode())
    R = {'id': 'mesh_old_gen', 'root': '~/scout-scenes/meshes-hunyuan/meshes/hunyuan21/v2', 'min_age_days': 14,
         'heavy': ['*.glb', 'input.png', 'cutout.png', 'source.jpg'], 'keep_markers': ['repair.json'],
         'refs_sql': ['q1'], 'keep_sku_sql': ['q2'], 'refs_files': ['~/reg.json']}

    def db(sqls):
        if sqls == ['q1']:
            return [f'file://{root}/112923_1/aaaa0001/model.glb']
        return ['112923:4']          # товар в очереди переделки — sku в базе через двоеточие

    items, kept = dc.rule_mesh_generations(R, NOREFS, time.time(), db=db)
    got = {os.path.basename(i['target']) for i in items}
    assert got == {'aaaa0002'}, got
    why = {os.path.basename(t): w for t, w in kept}
    assert 'база' in why['aaaa0001'] and 'база' in why['eeee0001']
    assert why['bbbb0001'] == 'есть запись починки'
    assert why['dddd0001'] == 'товар в очереди переделки'
    assert 'cccc0001' not in why and 'aaaa0003' not in why, 'единственное и самое свежее — не кандидаты и не шум'
    it = items[0]
    assert {os.path.basename(f) for f in it['act'][2:]} == {'model.glb', 'shape.glb', 'input.png', 'cutout.png', 'source.jpg'}
    freed, err = dc.remove(it, {})
    assert err is None and freed > 0
    left = sorted(os.listdir(gens['aaaa0002']))
    assert left == ['manifest.json', 'verdict.json'], 'json-записи остаются'


def test_mesh_db_down_gives_nothing(home):
    mesh_tree(home)
    R = {'id': 'm', 'root': '~/scout-scenes/meshes-hunyuan/meshes/hunyuan21/v2', 'refs_sql': ['q'], 'keep_sku_sql': ['q']}
    items, kept = dc.rule_mesh_generations(R, NOREFS, time.time(), db=lambda s: None)
    assert not items and '(WARN)' in kept[0][1]


def test_mesh_young_generation_kept(home):
    root, gens = mesh_tree(home)
    os.utime(gens['aaaa0002'] / 'verdict.json')
    R = {'id': 'm', 'root': '~/scout-scenes/meshes-hunyuan/meshes/hunyuan21/v2', 'min_age_days': 14}
    items, kept = dc.rule_mesh_generations(R, NOREFS, time.time(), db=lambda s: [])
    assert 'aaaa0002' not in {os.path.basename(i['target']) for i in items}
    assert 'aaaa0001' in {os.path.basename(i['target']) for i in items}


def test_docker_volumes_only_ours_and_old():
    now = time.time()
    d = {'ls': (0, 'v-ours-old\nv-ours-new\nv-foreign\nv-unknown\n'),
         'sizes': {'v-ours-old': 150 * 10 ** 6, 'v-ours-new': 10, 'v-foreign': 10 ** 9},
         'created': {'v-ours-old': now - 30 * 86400, 'v-ours-new': now - 86400, 'v-foreign': now - 90 * 86400},
         'owner': {'v-ours-old': 'наш', 'v-ours-new': 'наш', 'v-foreign': 'pg чужой'}}
    items, kept = dc.rule_docker_volumes({'id': 'pg_volumes', 'min_age_days': 7}, NOREFS, now, docker=d)
    assert [i['target'] for i in items] == ['том v-ours-old'] and items[0]['act'] == ['docker-vol', 'v-ours-old']
    assert len(kept) == 3 and any('не проверен' in w for _, w in kept)


def test_docker_containers():
    now = time.time()
    d = {'ps': (0, 't31-pg\texited\nt33-pg\trunning\nremlab-devdb\texited\ntamara-api\texited\nremlab-trial-pages-pg\texited\n'),
         'finished': {'t31-pg': now - 10 * 86400, 'remlab-trial-pages-pg': now - 86400}}
    R = {'id': 'pg_stands', 'name_re': r'^(t\d+[a-z]?-pg|remlab-[\w-]+-pg)$', 'never': ['remlab-devdb'], 'exited_days': 7}
    items, kept = dc.rule_docker_containers(R, NOREFS, now, docker=d)
    assert [i['target'] for i in items] == ['контейнер t31-pg']
    assert not any('tamara' in t for t, _ in kept), 'чужие имена даже не рассматриваются'


def test_forbidden_paths(home):
    for p in ('igor/remlab/.memory_bank/x', 'a/_secrets/b', 'a/.env.local'):
        assert dc.forbidden(str(home / p))
    assert not dc.forbidden(str(home / 'remlab-logs' / 'x'))
    p = home / 'igor' / 'remlab' / '.memory_bank' / 'cache-1'
    mk(p / 'f')
    freed, err = dc.remove({'rule': 'x', 'target': str(p), 'bytes': 1, 'act': ['rmtree', str(p)]}, {})
    assert err and p.exists()


def test_history_rate(tmp_path):
    now = time.time()
    (tmp_path / 'free.tsv').write_text(f'{now - 86400:.0f}\t{50 * dc.GB}\t0\n')
    rate = dc.history(str(tmp_path), 40 * dc.GB, 0, now)
    assert round(rate) == 10
    assert dc.history(str(tmp_path / 'none'), 1, 0, now, write=False) is None


def write_rules(home, approved):
    old = home / 'remlab-logs' / 'floorplan-bench' / 'cache-t01'
    mk(old / 'an.pkl')
    age(old)
    rules = {'log_dir': '~/remlab-logs/disk-clean', 'log_keep': 2, 'forecast_warn_days': 3,
             'rules': [{'id': 'bench_cache', 'kind': 'cache_dirs', 'approved': approved,
                        'globs': ['~/remlab-logs/floorplan-bench/cache-*'], 'idle_days': 7}]}
    p = home / 'rules.json'
    p.write_text(json.dumps(rules))
    return p, old


def run(home, rules, *args):
    env = dict(os.environ, DISK_CLEAN_HOME=str(home), DISK_CLEAN_RULES=str(rules))
    return subprocess.run([sys.executable, str(Path(dc.__file__)), *args], capture_output=True, text=True, env=env, timeout=120)


def test_main_dry_and_digest(home):
    rules, old = write_rules(home, approved=False)
    r = run(home, rules, '--digest')
    assert r.returncode == 0, r.stderr
    assert old.exists(), 'сухой прогон ничего не удаляет'
    assert 'уберу [bench_cache, ждёт одобрения]' in r.stdout
    assert 'DIGEST:диск-уборка (сухо, правила ждут одобрения)' in r.stdout and 'одобрено правил 0/1' in r.stdout
    logs = os.listdir(home / 'remlab-logs' / 'disk-clean')
    assert 'free.tsv' in logs and any(x.endswith('.log') for x in logs)


def test_main_apply_needs_approval(home):
    rules, old = write_rules(home, approved=False)
    run(home, rules, '--apply')
    assert old.exists(), '--apply без одобрения правила ничего не удаляет'
    rules, old = write_rules(home, approved=True)
    r = run(home, rules, '--apply', '--digest')
    assert r.returncode == 0 and not old.exists() and 'удаляю [bench_cache]' in r.stdout and 'убрано' in r.stdout


# ── согласованный список (kind spisok) ────────────────────────────────────────────────────────────────────────────

JOB = '{:016x}'.format


def listed_tree(home, extra=()):
    """Склад из пяти поколений с source.jpg + список на них (и на `extra`); реестр называет файл поколения 2."""
    root = home / 'store' / 'v2'
    src = {n: mk(root / f'112923_{n}' / JOB(n) / 'source.jpg') for n in range(1, 6)}
    for n in range(1, 6):
        mk(root / f'112923_{n}' / JOB(n) / 'model.glb')
    reg = mk(home / 'reg.json', json.dumps({'a': f'{src[2]}', 'b': f'{root}/112923_1/{JOB(1)}/model.glb'}).encode())
    rows = ['файл\tбайт_на_диске\tдлина\tmtime\tпочему']
    for p in [*src.values(), *extra]:
        st = os.stat(p)
        rows.append(f'{p}\t{st.st_blocks * 512}\t{st.st_size}\t{int(st.st_mtime)}\tтест')
    lst = mk(home / 'ubrat.tsv', ('\n'.join(rows) + '\n').encode())
    R = {'id': 'agreed_list', 'kind': 'spisok', 'list': str(lst), 'sha256': hashlib.sha256(lst.read_bytes()).hexdigest(),
         'roots': ['~/store/v2'], 'refs_files': [str(reg)]}
    return root, src, R


def listed_plan(R, refs=NOREFS, db=lambda s: [], held=frozenset(), sink=lambda: set()):
    return dc.rule_spisok(R, refs, time.time(), db=db, held=held, sink=sink)


def test_spisok_removes_only_listed_and_writes_journal(home):
    root, src, R = listed_tree(home)
    items, kept = listed_plan(R)
    assert sorted(i['target'] for i in items) == sorted(str(src[n]) for n in (1, 3, 4, 5))
    assert kept == [(str(src[2]), 'на него есть ссылка: reg.json')]
    for it in items:
        freed, err = dc.remove(it, {'log_dir': '~/log'})
        assert err is None and freed > 0
    assert [n for n in src if src[n].exists()] == [2], 'названный в реестре остался'
    assert len(list(root.glob('*/*/model.glb'))) == 5, 'не из списка — не трогаем'
    journal = (home / 'log' / 'spisok-udaleno.tsv').read_text().splitlines()
    assert len(journal) == 4 and all('\tудаляю\tagreed_list\t' in x for x in journal)
    items2, kept2 = listed_plan(R)
    assert not items2 and (R['list'], 'файла уже нет: 4 из списка') in kept2


def test_spisok_keeps_links_outside_roots_and_forbidden(home):
    outside = mk(home / 'other' / JOB(9) / 'source.jpg')
    secret = mk(home / 'store' / 'v2' / '_secrets' / JOB(8) / 'source.jpg')
    sneaky = f"{home}/store/v2/../../other/{JOB(9)}/source.jpg"
    root, src, R = listed_tree(home, extra=[outside, secret, sneaky])
    target = mk(home / 'elsewhere' / 'photo.jpg', src[3].read_bytes())
    src[3].unlink()
    src[3].symlink_to(target)                                   # сам файл стал ссылкой
    moved = home / 'moved'
    src[4].parent.rename(moved)
    src[4].parent.symlink_to(moved)                             # ссылка выше по пути
    os.link(src[5], home / 'second-name.jpg')                   # жёсткая ссылка
    src[2].unlink()
    mk(src[2] / 'inside.txt')                                   # на месте файла — каталог
    items, kept = listed_plan(R)
    assert [i['target'] for i in items] == [str(src[1])]
    why = dict(kept)
    assert why[str(src[2])] == 'не обычный файл' and (src[2] / 'inside.txt').exists()
    freed, err = dc.remove({'rule': 'x', 'target': str(src[2]), 'bytes': 1,
                            'act': ['rmlisted', str(src[2]), 1, 1, [str(root)], 0]}, {'log_dir': '~/log'})
    assert freed == 0 and err and src[2].is_dir(), 'каталог не удаляется, даже если подсунуть действие'
    assert why[str(outside)] == 'вне корней правила' and why[str(secret)] == 'запретный путь'
    assert why[sneaky] == 'путь не в нормальном виде'
    assert why[str(src[3])] == 'это ссылка' and why[str(src[4])] == 'в пути есть ссылка на другое место'
    assert 'жёсткая' in why[str(src[5])]
    assert outside.exists() and target.exists() and (moved / 'source.jpg').exists()


def test_spisok_keeps_db_named_open_and_busy(home):
    root, src, R = listed_tree(home)
    items, kept = listed_plan(R, refs=([str(src[4].parent)], [f'convert {src[5]} out.png']),
                              db=lambda s: [f'file://{src[1]}'], held={str(src[3])})
    assert not items
    why = dict(kept)
    assert why[str(src[1])] == 'на него есть ссылка: база' and why[str(src[3])] == 'открыт процессом'
    assert 'работает процесс' in why[str(src[4])] and 'работает процесс' in why[str(src[5])]


def test_spisok_keeps_kit_on_receiver_and_recently_read(home):
    root, src, R = listed_tree(home)
    for p in src.values():
        os.utime(p, (OLD, os.stat(p).st_mtime))                 # давно не читали, запись не менялась
    os.utime(src[4], (time.time(), os.stat(src[4]).st_mtime))   # этот читали только что
    rule = dict(R, receiver_kits=True, idle_days=7)
    items, kept = listed_plan(rule, sink=lambda: {f'112923_3/{JOB(3)}'})
    assert sorted(i['target'] for i in items) == sorted(str(src[n]) for n in (1, 5))
    why = dict(kept)
    assert why[str(src[3])] == 'комплект ещё на приёмнике' and why[str(src[4])] == 'его недавно читали'
    os.utime(src[1], (time.time(), os.stat(src[1]).st_mtime))   # прочитали между планом и удалением
    it = next(i for i in items if i['target'] == str(src[1]))
    freed, err = dc.remove(it, {'log_dir': '~/log'})
    assert freed == 0 and 'недавно читали' in err and src[1].exists()
    items, kept = listed_plan(rule, sink=lambda: None)          # приёмник молчит
    assert not items and '(WARN)' in kept[0][1]


def test_spisok_no_journal_no_removal(home):
    root, src, R = listed_tree(home)
    items, _ = listed_plan(R)
    mk(home / 'not-a-dir')                                      # на месте папки журнала — файл
    freed, err = dc.remove(items[0], {'log_dir': '~/not-a-dir'})
    assert freed == 0 and err and os.path.exists(items[0]['target']), 'без записи в журнал не удаляем'


def test_spisok_recheck_right_before_removal(home):
    root, src, R = listed_tree(home)
    items, _ = listed_plan(R)
    it = {i['target']: i for i in items}
    src[1].write_bytes(b'new photo')                            # переписан после плана
    holder = subprocess.Popen([sys.executable, '-c', 'import sys,time; f=open(sys.argv[1],"rb"); print(1,flush=True); time.sleep(60)',
                               str(src[3])], stdout=subprocess.PIPE)           # другой процесс открыл файл после плана
    try:
        holder.stdout.readline()
        for n, word in ((1, 'изменился'), (3, 'открыт процессом')):
            freed, err = dc.remove(it[str(src[n])], {'log_dir': '~/log'})
            assert freed == 0 and word in err and src[n].exists()
    finally:
        holder.terminate()
        holder.wait()
    assert not (home / 'log' / 'spisok-udaleno.tsv').exists()


def test_spisok_gives_nothing_without_sources(home):
    root, src, R = listed_tree(home)
    for rule, db in ((dict(R, sha256='0' * 64), lambda s: []),                      # список подменён
                     (dict(R, list='~/нет.tsv'), lambda s: []),
                     (dict(R, refs_files=['~/нет.json']), lambda s: []),
                     (dict(R, refs_newest=['~/bindings-*.json']), lambda s: []),
                     (dict(R, refs_files=[]), lambda s: []),                        # источники ссылок не заданы
                     (dict(R, refs_sql=['q']), lambda s: []),                       # база вернула пусто
                     (R, lambda s: None)):                                          # база молчит
        items, kept = listed_plan(rule, db=db)
        assert not items and '(WARN)' in kept[0][1], kept
    assert all(p.exists() for p in src.values())


def test_spisok_main_dry_then_approved_apply(home):
    root, src, R = listed_tree(home)
    rules = home / 'rules.json'

    def write(approved):
        rules.write_text(json.dumps({'log_dir': '~/log', 'rules': [dict(R, approved=approved)]}))

    write(False)
    for args in ((), ('--apply',)):
        r = run(home, rules, *args)
        assert r.returncode == 0, r.stderr
        assert 'после перепроверки к удалению 4 файлов' in r.stdout and 'отказов 1; на него есть ссылка: reg.json ×1' in r.stdout
        assert 'уберу [agreed_list' not in r.stdout, 'построчный список — в журнале, не на экране'
        assert all(p.exists() for p in src.values()) and not (home / 'log' / 'spisok-udaleno.tsv').exists()
    logs = ''.join(p.read_text() for p in (home / 'log').glob('*.log'))
    assert f'уберу [agreed_list, ждёт одобрения]: {src[1]}' in logs
    write(True)
    r = run(home, rules)
    assert all(p.exists() for p in src.values()), 'без --apply одобренное тоже не удаляется'
    r = run(home, rules, '--apply')
    assert r.returncode == 0, r.stderr
    assert 'список [agreed_list]: удалено 4 файлов' in r.stdout
    assert [n for n in src if src[n].exists()] == [2]


def test_spisok_gz_list_and_never_re(home):
    kit = mk(home / 'store' / 'v2' / 'mesh-models-1118' / 'a.png')
    glb = mk(home / 'store' / 'v2' / 'run' / 'sofa.glb')
    root, src, R = listed_tree(home, extra=[kit, glb])
    packed = home / 'ubrat.tsv.gz'
    packed.write_bytes(gzip.compress(open(R['list'], 'rb').read(), mtime=0))
    rule = dict(R, list=str(packed), sha256=hashlib.sha256(packed.read_bytes()).hexdigest(),
                never_re=r'(?i)hunyuan|mesh-models|\.glb$')
    items, kept = listed_plan(rule)
    assert sorted(i['target'] for i in items) == sorted(str(src[n]) for n in (1, 3, 4, 5))
    why = dict(kept)
    assert why[str(kit)] == why[str(glb)] == 'запрещён правилом (never_re)'
    items, kept = listed_plan(dict(rule, never_re='('))           # битый запрет — не удаляется ничего
    assert not items and '(WARN)' in kept[0][1]
    packed.write_bytes(b'not gzip')
    items, kept = listed_plan(dict(rule, sha256=hashlib.sha256(b'not gzip').hexdigest()))
    assert not items and '(WARN)' in kept[0][1]


def test_spisok_named_keys_one_pass(home):
    keys = {'a/plan.png', 'b/c.json', 'dir x/фото 1.png', 'k/lost.txt'}
    text = 'см. /root/a/plan.png. и ["x/b/c.json"]; /tmp/dir x/фото 1.png; k/lost.txt.bak'
    assert dc.named_keys(keys, text) == {'a/plan.png', 'b/c.json', 'dir x/фото 1.png'}
    many = {f'd{n}/f{n}.png' for n in range(300000)}
    t0 = time.time()
    assert dc.named_keys(many, 'x d7/f7.png y ' * 2000) == {'d7/f7.png'} and time.time() - t0 < 5


def test_spisok_big_list_log_is_short(home):
    root, src, R = listed_tree(home)
    rules = home / 'rules.json'
    rules.write_text(json.dumps({'log_dir': '~/log', 'log_quiet_max': 2, 'rules': [dict(R, approved=True, open_every_s=5)]}))
    r = run(home, rules)
    assert r.returncode == 0, r.stderr
    logs = ''.join(p.read_text() for p in (home / 'log').glob('*.log'))
    assert 'построчно не пишу: 4 файлов' in logs and 'уберу [agreed_list' not in logs and 'отказов 1' in logs
    r = run(home, rules, '--apply')
    assert 'удалено 4 файлов' in r.stdout and [n for n in src if src[n].exists()] == [2]


def test_log_rotation(home):
    rules, _ = write_rules(home, approved=False)
    d = home / 'remlab-logs' / 'disk-clean'
    d.mkdir(parents=True, exist_ok=True)
    for x in ('2026-01-01_000000.log', '2026-01-02_000000.log', '2026-01-03_000000.log', 'чужой.log'):
        (d / x).write_text('x')
    run(home, rules)
    left = sorted(os.listdir(d))
    assert '2026-01-01_000000.log' not in left and 'чужой.log' in left and len([x for x in left if x.startswith('2026-')]) == 2


# ── старые папки прогонов без ручных списков (kind run_dirs, T-20261207-20) ─────────────────────────────────────

RUN_GLOBS = ['T-*', 't[0-9]*', 'wt-*', 'mw-*', 'router-wt/*', '*-manager/*', 'mesh-models-*']


@pytest.fixture()
def runs(home):
    """Подставные ~/remlab-logs и репозиторий: старый прогон без ссылок и по «плохому» на каждое условие."""
    repo = home / 'igor' / 'remlab'
    repo.mkdir(parents=True)
    git('init', '-q', '-b', 'main', cwd=repo)
    mk(repo / 'tools' / 'a.py', b"P = '~/remlab-logs/T-ref/out'\nQ = os.path.join(LOGS, 'T-quoted')\n# T-comment: see the passport\nR = 'x/T-sub-no.txt'\n")
    mk(repo / 'docs.md', b'~/remlab-logs/T-doc')
    mk(repo / '.memory_bank' / 'n.json', b'"remlab-logs/T-bank"')
    git('add', '.', cwd=repo)
    git('commit', '-qm', 'init', cwd=repo)
    logs = home / 'remlab-logs'
    for name in ('T-old', 'T-comment', 'T-doc', 'T-bank', 'T-ref', 'T-quoted', 'T-keep', 'T-fresh', 'T-hy', 'T-env', 'T-busy', 'T-open', 'T-cron',
                 'router-manager/old', 'router-manager/keepme', 'common-manager/holds', 'mesh-models-1', 'trial', 'T-dirty', 'T-wt', 'T-clone'):
        mk(logs / name / 'res.bin')
    mk(logs / 'T-old' / 'brief.txt', b'brief text')
    mk(logs / 'T-old' / 'prompts' / 'p1.json', b'{"p": 1}')
    mk(logs / 'common-manager' / 'holds' / 'bedno.sh')
    mk(logs / 'T-hy' / 'meshes-hunyuan' / 'm.json')
    mk(logs / 'T-env' / '.env.local', b'KEY=1')
    git('worktree', 'add', '-q', '-b', 'b-dirty', str(logs / 'T-dirty' / 'wt'), cwd=repo)
    mk(logs / 'T-dirty' / 'wt' / 'new.py')
    git('worktree', 'add', '-q', '-b', 'b-clean', str(logs / 'T-wt' / 'wt'), cwd=repo)
    git('commit', '-q', '--allow-empty', '-m', 'не влито', cwd=logs / 'T-wt' / 'wt')
    git('init', '-q', '-b', 'main', cwd=logs / 'T-clone')
    git('add', '.', cwd=logs / 'T-clone')
    git('commit', '-qm', 'только здесь', cwd=logs / 'T-clone')
    for name in ('T-linked', 'T-linked-fresh', 'T-hyarc', 'T-self', 'T-copy', 'T-dump', 'T-envbak', 'T-bankcopy', 'T-ownmodel'):
        mk(logs / name / 'res.bin')
    mk(home / 'scout-scenes' / 'meshes-hunyuan' / 'a' / 'model.glb', b'hunyuan-bytes')
    mk(logs / 'T-copy' / 'cache' / '31_item.glb', b'hunyuan-bytes')                  # та же модель под другим именем
    mk(logs / 'T-ownmodel' / 'out.glb', b'another-bytes')                            # своя модель того же размера — не держит
    mk(logs / 'T-dump' / 'remlab-before.sql.gz')
    mk(logs / 'T-envbak' / 'worker-env.bak-1')
    mk(logs / 'T-bankcopy' / '.memory_bank' / 'a.md')
    mk(logs / 'T-hyarc' / 'hunyuan-pack.tar.zst')
    os.symlink(logs / 'T-linked' / 'res.bin', logs / 'T-keep' / 'in.bin')          # оставляемое смотрит внутрь старой папки
    os.symlink(logs / 'T-self' / 'res.bin', logs / 'T-self' / 'again.bin')         # ссылка на себя не держит
    age(logs)
    mk(logs / 'T-fresh' / 'now.txt')
    os.symlink(logs / 'T-keep', logs / 'T-link')
    os.symlink(logs / 'T-linked-fresh', logs / 'T-fresh' / 'src')                  # свежая задача берёт вход из старой
    os.symlink(logs / 'T-old', logs / 'T-alias')                                   # ссылка прямо в корне — перенос, не держит
    keep = mk(home / 'keep.json', json.dumps({'keep': [{'path': p} for p in ('T-keep', 'router-manager/keepme', 'common-manager/holds/bedno.sh', 'trial')]}).encode())
    rule = {'id': 'auto_progony', 'kind': 'run_dirs', 'approved': True, 'repo': '~/igor/remlab', 'keep_file': str(keep),
            'ref_skip_re': r'(^\.memory_bank/|\.md$)', 'never_re': '(?i)hunyuan|hy3d|mesh-models',
            'never_copies_of': ['~/scout-scenes/meshes-hunyuan'], 'prompts_dir': '~/remlab-logs/prompty-arhiv',
            'roots': [{'path': '~/remlab-logs', 'idle_days': 5, 'globs': RUN_GLOBS}]}
    return logs, repo, rule


def run_plan(runs, **kw):
    logs, repo, rule = runs
    kw.setdefault('held', {str(logs / 'T-open' / 'res.bin')})
    kw.setdefault('cron', f'0 * * * * {logs}/T-cron/run.sh')
    items, kept = dc.rule_run_dirs(dict(rule), ([str(logs / 'T-busy')], []), time.time(), **kw)
    rel = lambda p: os.path.relpath(p, logs)
    return {rel(i['target']): i for i in items}, {rel(t): w for t, w in kept}


def test_runs_good_old_unreferenced_is_removed(runs):
    items, kept = run_plan(runs)
    assert sorted(items) == ['T-bank', 'T-comment', 'T-doc', 'T-old', 'T-ownmodel', 'T-self', 'T-wt', 'router-manager/old'], (sorted(items), kept)


def test_runs_bad_each_condition_keeps(runs):
    items, why = run_plan(runs)
    assert why['T-keep'].startswith('в списке «оставить»')
    assert why['router-manager/keepme'].startswith('в списке «оставить»')
    assert why['common-manager/holds'].startswith('в списке «оставить»'), 'внутри лежит названное в списке'
    assert why['T-ref'].startswith('ссылка из кода: tools/a.py') and why['T-quoted'].startswith('ссылка из кода')
    assert why['T-cron'].startswith('ссылка из кода: расписание')
    assert why['T-fresh'] == 'свежая'
    assert why['T-hy'].startswith('внутри Hunyuan') and why['mesh-models-1'].startswith('Hunyuan')
    assert why['T-env'].startswith('внутри секреты')
    assert why['T-busy'] == why['T-open'] == 'с ней работает процесс'
    assert 'незакоммиченное' in why['T-dirty']
    assert 'невыложенными' in why['T-clone']
    assert 'T-link' not in items and 'T-link' not in why, 'ссылки не трогаются'
    assert why['T-linked'].startswith('на неё ведёт символическая ссылка') and why['T-linked-fresh'].startswith('на неё ведёт')
    assert why['T-hyarc'].startswith('внутри Hunyuan'), 'архив моделей Hunyuan — тоже НИКОГДА'
    assert why['T-copy'].startswith('внутри копия защищённой модели')
    assert why['T-dump'] == 'внутри дамп базы' and why['T-envbak'].startswith('внутри секреты')
    assert why['T-bankcopy'] == 'внутри банк памяти вне git'


def test_runs_prompts_copied_then_removed_and_journal(runs, home):
    logs, repo, rule = runs
    items, _ = run_plan(runs)
    freed, err = dc.remove(items['T-old'], {'log_dir': str(home / 'log')})
    assert err is None and freed > 0 and not (logs / 'T-old').exists()
    arh = logs / 'prompty-arhiv' / 'T-old'
    assert (arh / 'brief.txt').read_bytes() == b'brief text' and (arh / 'prompts' / 'p1.json').read_bytes() == b'{"p": 1}'
    assert not (arh / 'res.bin').exists(), 'копируются только промпты'
    line = (home / 'log' / 'progony-udaleno.tsv').read_text(encoding='utf-8')
    assert str(logs / 'T-old') in line and 'промптов в архиве 2' in line


def test_runs_other_prompt_in_archive_is_not_overwritten(runs, home):
    logs, repo, rule = runs
    mk(logs / 'prompty-arhiv' / 'T-old' / 'brief.txt', b'earlier brief')
    items, _ = run_plan(runs)
    assert dc.remove(items['T-old'], {'log_dir': str(home / 'log')})[1] is None
    copies = sorted(p.read_bytes() for p in (logs / 'prompty-arhiv' / 'T-old').glob('brief.txt*'))
    assert copies == [b'brief text', b'earlier brief']


def test_runs_no_prompt_copy_no_removal(runs, home):
    logs, repo, rule = runs
    items, _ = run_plan(runs)
    mk(logs / 'prompty-arhiv', b'not a folder')                  # архив не создать
    freed, err = dc.remove(items['T-old'], {'log_dir': str(home / 'log')})
    assert freed == 0 and 'не удаляю' in err and (logs / 'T-old' / 'brief.txt').exists()


def test_runs_clean_worktree_removed_by_git_branch_stays(runs, home):
    logs, repo, rule = runs
    items, _ = run_plan(runs)
    assert dc.remove(items['T-wt'], {'log_dir': str(home / 'log')})[1] is None
    assert not (logs / 'T-wt').exists()
    out = subprocess.run(['git', '-C', str(repo), 'worktree', 'list'], capture_output=True, text=True, check=True).stdout
    assert 'T-wt' not in out and 'T-dirty' in out
    subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', 'b-clean'], check=True, capture_output=True)


def test_runs_recheck_right_before_removal(runs, home):
    logs, repo, rule = runs
    items, _ = run_plan(runs)
    mk(logs / 'T-old' / 'new.txt')
    assert 'изменилась' in dc.remove(items['T-old'], {'log_dir': str(home / 'log')})[1] and (logs / 'T-old').exists()
    mk(logs / 'T-wt' / 'wt' / 'late.py')
    age(logs / 'T-wt')
    freed, err = dc.remove(items['T-wt'], {'log_dir': str(home / 'log')})
    assert freed == 0 and 'незакоммиченное' in err and (logs / 'T-wt' / 'wt' / 'late.py').exists()


@pytest.mark.parametrize('lomka', ['keep_missing', 'keep_empty', 'no_cron', 'no_repo', 'no_originals'])
def test_runs_gives_nothing_when_a_source_is_missing(runs, home, lomka):
    logs, repo, rule = runs
    kw = {'held': set(), 'cron': ''}
    if lomka == 'keep_missing':
        rule['keep_file'] = str(home / 'nope.json')
    elif lomka == 'keep_empty':
        mk(Path(rule['keep_file']), b'{"keep": []}')
    elif lomka == 'no_cron':
        kw['cron'] = lambda: None
    elif lomka == 'no_originals':
        rule['never_copies_of'] = [str(home / 'nope')]
    else:
        rule['repo'] = str(home / 'nope')
    items, kept = dc.rule_run_dirs(rule, NOREFS, time.time(), **kw)
    assert items == [] and len(kept) == 1 and '(WARN)' in kept[0][1]


def test_runs_main_dry_then_apply(runs, home, monkeypatch, capsys):
    logs, repo, rule = runs
    rules = mk(home / 'r.json', json.dumps({'log_dir': str(home / 'log'), 'rules': [rule]}).encode())
    monkeypatch.setenv('DISK_CLEAN_RULES', str(rules))
    monkeypatch.setattr(dc.rule_run_dirs, '__defaults__', (None, lambda: ''))
    assert dc.main(['--only', 'auto_progony']) == 0
    out = capsys.readouterr().out
    assert 'прогоны [auto_progony]: к удалению' in out and 'git-копия: незакоммиченное ×1' in out and (logs / 'T-old').exists()
    assert dc.main(['--apply', '--only', 'auto_progony']) == 0
    assert not (logs / 'T-old').exists() and (logs / 'T-dirty' / 'wt' / 'new.py').exists() and (logs / 'T-ref').exists()


def test_runs_real_rule_and_keep_list():
    root = Path(__file__).resolve().parents[3]
    rules = json.loads((root / 'tools' / 'scout' / 'rules' / 'dev-disk-clean.json').read_text(encoding='utf-8'))
    R = next(r for r in rules['rules'] if r['id'] == 'auto_progony')
    assert R['kind'] in dc.KINDS and R['approved'] is True and 'TG 4097/4121' in R['_approved_by']
    assert [d['idle_days'] for d in R['roots']] == [5, 10, 10]
    keep = [k['path'] for k in json.loads((root / R['keep_file']).read_text(encoding='utf-8'))['keep']]
    assert R['never_copies_of'] == ['~/scout-scenes/meshes-hunyuan']
    for name in ('T-20261206-23', 'T-20261206-20', 'sovet-router', 'etazhi-walls', 'trial', 'prompty-arhiv', 'mesh-models-*',
                 'router-manager/bekap-bd', 'router-manager/vrn-etalony'):
        assert name in keep, name
    for rel in ('T-20261206-23', 'etazhi-walls/otladka', 'mesh-models-1126', 'trial', 'router-transkripty-arhiv-20261207', 'etazhi-walls-ru-plans-svezhie2-_raw'):
        assert dc.kept_by_list('/nonexistent', rel, keep), rel
    assert not dc.kept_by_list('/nonexistent', 'T-20261201-05', keep)
