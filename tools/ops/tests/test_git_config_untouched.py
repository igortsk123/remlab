"""Тесты и скрипты не пишут `user.*` в общий `.git/config` (T-20261211-gitconfig).

Все рабочие копии делят один `.git/config`; тест, который делал `git config user.email t@t` не во временном репозитории (под git-хуком в окружении стоят GIT_DIR/GIT_INDEX_FILE/GIT_WORK_TREE,
и `git -C tmp config …` пишет в НАСТОЯЩИЙ репозиторий), оставил там автора «t <t@t>» — им подписаны тысячи коммитов (с 21.11). Источник — самопроверка стража паспортов, тест экспресс-замены промптов,
самопроверка deploy-need.sh. Правило: личность во временном репо — `-c user.*=…` или GIT_AUTHOR_*/GIT_COMMITTER_*, а не `git config`.

1) статически: ни один отслеживаемый файл tools/ tests/ .github/ не содержит записи `git config user.*`;
2) динамически: под окружением «хука» (GIT_DIR на подставной репозиторий) прогон трёх прежних источников не меняет ни конфиг подставного репо, ни `user.*` настоящего общего конфига;
контроль: тот же прогон с записью `git config user.email` ловится (иначе проверка пустая). Запуск: `python -m pytest tools/ops/tests/test_git_config_untouched.py -q`."""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SELF = Path(__file__).resolve()
pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='нужен git')

# запись личности в конфиг: `git config user.email …`, `git config --local user.name …`, `g('config', 'user.email', …)`, `['config', 'user.name', …]`
WRITE = re.compile(r"""git\s+(?:-C\s+\S+\s+)?config\s+(?:--local\s+)?user\.(?:email|name)\s+\S|['"]config['"]\s*,\s*['"]user\.(?:email|name)['"]\s*,""")


def tracked(*roots: str) -> list[str]:
    out = subprocess.run(['git', '-C', str(REPO), 'ls-files', '-z', '--', *roots], capture_output=True, check=True).stdout
    return [os.fsdecode(x) for x in out.split(b'\0') if x]


def test_static_no_user_config_writes():
    bad = []
    for rel in tracked('tools', 'tests', '.github'):
        if Path(REPO / rel).resolve() == SELF or rel.endswith(('.md', '.json', '.jsonl', '.pt', '.png', '.jpg', '.glb')):
            continue
        try:
            text = (REPO / rel).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if WRITE.search(line):
                bad.append(f'{rel}:{n}: {line.strip()[:120]}')
    assert not bad, 'запись user.* в git config (общий .git/config делят все рабочие копии): ' + '; '.join(bad)


def test_static_detector_catches_all_forms():
    for s in ('git config user.email t@t', "git -C x config --local user.name t", "g('config', 'user.email', 't@t')", '["git", "config", "user.name", "t"]'):
        assert WRITE.search(s), s
    for s in ("git -c user.email=t@t commit", "git config --get user.email", "g('config', '--get', 'user.email')", 'GIT_AUTHOR_EMAIL=t@t'):
        assert not WRITE.search(s), s


def shared_user() -> str:
    common = subprocess.run(['git', '-C', str(REPO), 'rev-parse', '--git-common-dir'], capture_output=True, text=True).stdout.strip()
    cfg = (Path(REPO) / common / 'config') if common else None
    if not cfg or not cfg.is_file():
        return ''
    return subprocess.run(['git', 'config', '--file', str(cfg), '--get-regexp', r'^user\.'], capture_output=True, text=True).stdout


def hook_env(h: Path) -> dict:
    env = dict(os.environ)
    env.update(GIT_DIR=str(h / '.git'), GIT_WORK_TREE=str(h), GIT_INDEX_FILE=str(h / '.git' / 'index'))
    return env


@pytest.fixture()
def hook_repo(tmp_path):
    h = tmp_path / 'hook-repo'
    h.mkdir()
    clean = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    clean.update(GIT_AUTHOR_NAME='h', GIT_AUTHOR_EMAIL='h@h', GIT_COMMITTER_NAME='h', GIT_COMMITTER_EMAIL='h@h')
    subprocess.run(['git', 'init', '-q', str(h)], check=True, env=clean)
    (h / 'f.txt').write_text('x')
    subprocess.run(['git', '-C', str(h), 'add', '-A'], check=True, env=clean)
    subprocess.run(['git', '-C', str(h), 'commit', '-qm', 'base'], check=True, env=clean)
    return h


def snapshot(h: Path) -> tuple:
    return ((h / '.git' / 'config').read_bytes(), (h / '.git' / 'HEAD').read_bytes(), shared_user())


def has(mod: str) -> bool:
    return importlib.util.find_spec(mod) is not None


def run_under_hook(h: Path, cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(REPO), env=hook_env(h), capture_output=True, text=True, timeout=timeout)


def test_control_writer_is_detected(hook_repo):
    before = snapshot(hook_repo)
    run_under_hook(hook_repo, ['git', 'config', 'user.email', 'zz@zz'])         # так писал прежний код под хуком
    assert snapshot(hook_repo) != before, 'проверка слепая: запись в конфиг «хука» не замечена'


def test_deploy_need_selftest_leaves_config(hook_repo):
    before = snapshot(hook_repo)
    p = run_under_hook(hook_repo, ['bash', 'tools/ops/deploy-need.sh', '--selftest'])
    assert p.returncode == 0, p.stdout[-300:] + p.stderr[-300:]
    assert snapshot(hook_repo) == before


@pytest.mark.skipif(not has('yaml'), reason='нужен pyyaml (как в job экспресс-замены промптов)')
def test_prompt_swap_leaves_config(hook_repo):
    before = snapshot(hook_repo)
    p = run_under_hook(hook_repo, [sys.executable, 'tools/ops/tests/test_prompt_swap.py'])
    assert p.returncode == 0, p.stdout[-300:] + p.stderr[-300:]
    assert snapshot(hook_repo) == before


@pytest.mark.skipif(not has('numpy'), reason='нужен numpy (job паспортов типов)')
def test_passport_guard_selftest_leaves_config(hook_repo):
    before = snapshot(hook_repo)
    p = run_under_hook(hook_repo, [sys.executable, 'tools/scout/tests/test_mesh_type_passports.py'], timeout=900)
    assert p.returncode == 0, p.stdout[-300:] + p.stderr[-300:]
    assert snapshot(hook_repo) == before
