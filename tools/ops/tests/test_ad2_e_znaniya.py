"""AD2 · E: знания (tools/direktor/ad2/e_znaniya.py, T-20261217-ai-director-2 E; kit/stage08).
Блокнот и недоставленные записи копий → knowledge proposed без повторов; исход I08 только с коммитом-предком и якорем;
финальный исход не переписывается; репетиция E21/E22 комплекта на подставном блокноте с тремя открытыми делами."""
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import BLOKNOT, srez  # noqa: E402  (remlab_tmp.use и путь к ad2 — там)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import e_znaniya as e  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import store as s  # noqa: E402


def baza(tmp_path):
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, srez(tmp_path / 'vhod'))
    return db


def test_predlozhit_bez_povtorov(tmp_path):
    db = baza(tmp_path)
    b = tmp_path / 'bloknot.md'
    b.write_text(BLOKNOT, encoding='utf-8')
    k = tmp_path / 'kopii.tsv'
    k.write_text('/wt-x\t- 2026-12-17 20:00 — недоставленное\n/wt-y\t- 2026-12-10 21:13 — дело 1\n', encoding='utf-8')
    r = e.predlozhit(db, b, k)
    assert r == dict(novyh=5, uzhe=1, iz_kopiy=1, vsego=6)          # дело 1 из копии = та же запись основной
    assert e.predlozhit(db, b, k)['novyh'] == 0                     # повторная доставка ничего не меняет
    with s.tx(db, True) as c:
        assert c.execute("SELECT count(*) FROM knowledge WHERE resolution='proposed'").fetchone() == (5,)


def test_nedostavlennoe_mimo_claude(tmp_path):
    repo = tmp_path / 'repo'
    put = '.memory_bank/_intake/session-scratch.md'
    g = lambda *a, cwd=repo: subprocess.check_output(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *a],  # noqa: E731
                                                     cwd=cwd, text=True)
    (repo / '.memory_bank/_intake').mkdir(parents=True)
    (repo / put).write_text(BLOKNOT, encoding='utf-8')
    g('init', '-q'); g('add', '.'); g('commit', '-qm', 'x')
    for w in (tmp_path / 'wt-a', repo / '.claude' / 'worktrees' / 'agent'):
        g('worktree', 'add', '-q', '--detach', str(w))
        with open(w / put, 'a', encoding='utf-8') as f:
            f.write(f'- 2026-12-17 22:00 — запись из {w.name}\n')
    nd = e.nedostavlennoe(repo)
    assert [z for _, z in nd] == ['- 2026-12-17 22:00 — запись из wt-a']
    k = tmp_path / 'kopii.tsv'
    k.write_text(f'{repo}/.claude/worktrees/agent\t- 2026-12-17 22:00 — x\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='.claude'):
        e.predlozhit(baza(tmp_path), repo / put, k)


def test_reshit_tolko_s_kommitom(tmp_path):
    db = baza(tmp_path)
    b = tmp_path / 'bloknot.md'
    b.write_text(BLOKNOT, encoding='utf-8')
    e.predlozhit(db, b)
    repo = tmp_path / 'repo'
    repo.mkdir()
    g = lambda *a: subprocess.check_output(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *a],  # noqa: E731
                                           cwd=repo, text=True).strip()
    g('init', '-q')
    (repo / 'core.md').write_text('якорь дела 1\n', encoding='utf-8')
    g('add', 'core.md'); g('commit', '-qm', 'x')
    rev = g('rev-parse', 'HEAD')
    with s.tx(db, True) as c:
        key = c.execute("SELECT id FROM knowledge WHERE artifact_version=?", (s.sha('- 2026-12-10 21:13 — дело 1'),)).fetchone()[0]
    with pytest.raises(RuntimeError, match='anchor'):
        e.reshit(db, repo, key, 'merged', 'перенесено', revision=rev, anchor='нет такого', target='core.md')
    e.reshit(db, repo, key, 'merged', 'перенесено', revision=rev, anchor='якорь дела 1', target='core.md')
    e.reshit(db, repo, key, 'merged', 'перенесено', revision=rev, anchor='якорь дела 1', target='core.md')   # повтор — без изменений
    with pytest.raises(RuntimeError, match='final decision'):
        e.reshit(db, repo, key, 'rejected', 'передумал')


@pytest.mark.skipif(shutil.which('node') is None, reason='нужен node: repeticiya запускает проверку через node (Z447)')
def test_repeticiya_e21_e22(tmp_path):
    b = tmp_path / 'bloknot.md'
    b.write_text(BLOKNOT, encoding='utf-8')
    out = e.repeticiya(b)
    assert out[0].startswith('E21 PASS') and out[1].startswith('E22 PASS')
    b.write_text('# пусто\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='три открытых дела'):
        e.repeticiya(b)
