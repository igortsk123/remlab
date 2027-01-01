"""Тесты уборки диска DEV второго круга `tools/ops/disk_clean.py` — только на временной папке и подставных данных.

Настоящие данные, docker и база не трогаются: база и docker — подставными функциями, git — настоящий, но в своём временном репо.
Запуск: `python -m pytest tools/ops/tests/test_disk_clean.py -q`.
"""
from __future__ import annotations

import gzip
import re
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
DATED_LOG_RX = re.compile(r'^\d{4}-\d\d-\d\d_')     # датированный журнал — по шаблону, не по году (с 01.01.2027 прогон пишет журнал 2027-…)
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
    before = sorted(os.listdir(gens['aaaa0002']))
    freed, err = dc.remove(it, {})                       # дерево лежит в meshes-hunyuan — не удаляется (TG 4086)
    assert freed == 0 and dc.HUNYUAN_NO in err and sorted(os.listdir(gens['aaaa0002'])) == before
    other = home / 'plain' / 'gen'                        # само действие rmfiles вне Hunyuan работает: тяжёлое уходит, записи остаются
    mk(other / 'model.glb', b'x' * 100)
    mk(other / 'manifest.json', b'{}')
    freed, err = dc.remove({'rule': 'm', 'bytes': 100, 'act': ['rmfiles', str(other), str(other / 'model.glb')]}, {})
    assert err is None and freed > 0 and sorted(os.listdir(other)) == ['manifest.json']


def test_hunyuan_never_deleted_by_any_rule_or_list(home):
    inside = home / 'scout-scenes' / 'meshes-hunyuan' / 'x' / 'a.json'
    archive = home / 'logs' / 'old' / 'mesh-models-0911.tar.zst'
    holder = home / 'logs' / 'cache-1'                    # папка с копией моделей внутри
    plan_md = home / 'logs' / 'old' / 'mesh-models-trial-01.md'      # документ с похожим именем — не модели
    for f in (inside, archive, holder / 'mesh-models-1118' / 'a.glb', plan_md):
        mk(f, b'x' * 10)
        age(f, OLD)
    assert not dc.hunyuan(str(plan_md))
    link = home / 'logs' / 'link'
    os.symlink(inside.parent, link)
    assert dc.hunyuan(str(link / 'a.json')), 'через ссылку — тоже Hunyuan'
    for p in (inside, archive):
        st = os.lstat(p)
        assert dc.listed_problem(str(p), st.st_size, int(st.st_mtime), [str(home)]) == dc.HUNYUAN_NO
        freed, err = dc.remove({'rule': 'r', 'bytes': 1, 'act': ['rmlisted', str(p), st.st_size, int(st.st_mtime), [str(home)], 0, 0]}, {})
        assert freed == 0 and dc.HUNYUAN_NO in err and p.is_file()
    for p in (holder, inside.parent):
        freed, err = dc.remove({'rule': 'r', 'bytes': 1, 'act': ['rmtree', str(p)]}, {})
        assert freed == 0 and dc.HUNYUAN_NO in err and p.is_dir()
    rules = {'rules': [{'id': 'c', 'kind': 'cache_dirs', 'approved': True, 'globs': [str(home / 'logs' / 'cache-*')], 'idle_days': 0}]}
    items, kept = dc.plan(rules, now=time.time(), refs=NOREFS)
    assert items == [] and (('c', str(holder), dc.HUNYUAN_NO) in kept)


def test_hunyuan_rules_in_repo_are_off():
    rules = json.loads(Path(dc.REPO, 'tools', 'scout', 'rules', 'dev-disk-clean.json').read_text(encoding='utf-8'))
    old = next(r for r in rules['rules'] if r['id'] == 'mesh_old_gen')
    assert old['approved'] is False and '4086' in old['_why']
    assert 'shape_delete_allowed' not in json.loads(Path(dc.REPO, 'tools', 'scout', 'rules', 'dev-disk.json').read_text(encoding='utf-8'))
    for f in ('sink_keeper.sh', 'batch_show.py'):
        calls = [s for s in Path(dc.REPO, 'tools', 'scout', 'salad', f).read_text(encoding='utf-8').splitlines()
                 if 'prune_shapes.py' in s and not s.lstrip().startswith('#')]
        assert calls and not any('--apply' in s for s in calls), f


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


HEX_A, HEX_B, HEX_C, HEX_D, HEX_E = ('a' * 64, 'b' * 64, 'c' * 64, 'd' * 64, 'e' * 64)


def anon_volumes(now):
    """Безымянные тома без контейнера: A чужой 3 сут, B чужой полсуток, C наш 30 сут (кандидат на удаление), D с именем, E наш 3 сут (моложе порога удаления)."""
    return {'ls': (0, '\n'.join([HEX_A, HEX_B, HEX_C, 'pw-cache', HEX_E]) + '\n'),
            'sizes': {HEX_A: 3 * 10 ** 9, HEX_B: 5 * 10 ** 9, HEX_C: 150 * 10 ** 6, 'pw-cache': 7 * 10 ** 9, HEX_E: 10 ** 9},
            'created': {HEX_A: now - 3 * 86400, HEX_B: now - 43200, HEX_C: now - 30 * 86400, 'pw-cache': now - 90 * 86400, HEX_E: now - 3 * 86400},
            'owner': {HEX_A: 'pg17 без наших маркеров', HEX_B: 'не postgres', HEX_C: 'наш', 'pw-cache': 'не postgres', HEX_E: 'наш'}}


def test_anon_volumes_without_container_older_than_day_are_reported():
    now = time.time()
    items, kept = dc.rule_docker_volumes({'id': 'pg_volumes', 'min_age_days': 7}, NOREFS, now, docker=anon_volumes(now))
    assert [i['target'] for i in items] == [f'том {HEX_C}'], 'кандидат на удаление — прежний: наш и старше 7 суток'
    warn = [(t, w) for t, w in kept if '(WARN)' in w]
    assert len(warn) == 1, kept                                             # одна строка на все тома, не по строке на том
    w = warn[0][1]
    assert '2 шт.' in w and '4.00 ГБ' in w and 'старше 1 сут' in w, w       # A (3 ГБ) и E (1 ГБ); B моложе суток, C — кандидат, D с именем
    assert HEX_A[:12] in w and HEX_E[:12] in w and HEX_B[:12] not in w and HEX_C[:12] not in w and 'pw-cache' not in w
    assert 'pg17 без наших маркеров ×1' in w and 'наш ×1' in w and 'вручную' in w


def test_anon_volumes_report_threshold_and_switch_off():
    now = time.time()
    R = {'id': 'pg_volumes', 'min_age_days': 7}
    _, kept = dc.rule_docker_volumes({**R, 'warn_anon_days': 5}, NOREFS, now, docker=anon_volumes(now))
    assert not any('(WARN)' in w for _, w in kept), 'порог 5 суток: тома A и E (3 сут) ещё не в отчёте'
    _, kept = dc.rule_docker_volumes({**R, 'warn_anon_days': 0}, NOREFS, now, docker=anon_volumes(now))
    assert not any('(WARN)' in w for _, w in kept), 'warn_anon_days 0 — отчёт выключен'
    _, kept = dc.rule_docker_volumes({**R, 'warn_anon_days': 0.2}, NOREFS, now, docker=anon_volumes(now))
    assert '3 шт.' in [w for _, w in kept if '(WARN)' in w][0], 'порог 0,2 суток: к A и E добавляется B (полсуток)'


def test_anon_volumes_never_become_candidates_and_nothing_to_report_when_clean():
    now = time.time()
    d = anon_volumes(now)
    items, _ = dc.rule_docker_volumes({'id': 'pg_volumes', 'min_age_days': 7}, NOREFS, now, docker=d)
    assert all(i['act'][0] == 'docker-vol' and i['act'][1] == HEX_C for i in items), 'отчёт ничего не добавляет к удалению'
    d['ls'] = (0, 'pw-cache\n')
    assert not any('(WARN)' in w for _, w in dc.rule_docker_volumes({'id': 'x'}, NOREFS, now, docker=d)[1])
    d['ls'] = (0, '')
    assert dc.rule_docker_volumes({'id': 'x'}, NOREFS, now, docker=d) == ([], [])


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
    assert why[str(kit)] == dc.HUNYUAN_NO and why[str(glb)] == 'запрещён правилом (never_re)'     # Hunyuan — раньше правила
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
    assert '2026-01-01_000000.log' not in left and 'чужой.log' in left and len([x for x in left if DATED_LOG_RX.match(x)]) == 2
