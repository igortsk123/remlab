"""Правка по приёмке 64 (Codex, 11.12) к `tools/ops/logs_archive.py`: ссылки на папку логов в коде бывают собраны кодом (`Path.home() / "remlab-logs" / имя`, `ROOT / имя`) — подстроки
`remlab-logs/имя` в них нет. ПЕРЕНОС (на месте остаётся ссылка) судит узко, по пути; УДАЛЕНИЕ с HDD (необратимо) — широко: любое упоминание имени держит папку.
Только временные папки. Запуск: `python -m pytest tools/ops/tests/test_logs_archive_priemka64.py -q`."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import logs_archive as la  # noqa: E402
from test_logs_archive_priemka62 import NOW, DAY, _g, lists, plain, put_on_hdd, world  # noqa: E402,F401

BUILT = [
    ('home', 'from pathlib import Path\nP = Path.home() / "remlab-logs" / "kept-work"\n'),
    ('root', 'ROOT = "/x"\nP = ROOT / "kept-work"\n'),
    ('join', 'import os\nP = os.path.join(base, "kept-work", "out.json")\n'),
]


def add_code(repo: Path, text: str) -> None:
    (repo / 'tools').mkdir(exist_ok=True)
    (repo / 'tools' / 'user.py').write_text(text)
    _g(repo, 'add', '.')
    _g(repo, 'commit', '-qm', 'код ссылается на папку')


@pytest.mark.parametrize('kind,text', BUILT, ids=[k for k, _ in BUILT])
def test_repo_refs_narrow_for_move_broad_for_delete(world, kind, text):
    src, dst, repo, r = world
    add_code(repo, text)
    assert la.repo_refs(['kept-work'], str(repo)) == set()                       # перенос: подстроки пути нет — узко не видит (ссылка на месте — не опасно)
    assert la.repo_refs(['kept-work'], str(repo), broad=True) == {'kept-work'}   # удаление: упоминание имени держит
    assert la.repo_refs(['other-dir'], str(repo), broad=True) == set()           # контроль: не упомянутое не держится


@pytest.mark.parametrize('kind,text', BUILT, ids=[k for k, _ in BUILT])
def test_hdd_candidates_keeps_name_built_by_code(world, kind, text):
    src, dst, repo, r = world
    add_code(repo, text)
    put_on_hdd(src, dst, 'kept-work', plain)
    put_on_hdd(src, dst, 'free-work', plain)                                     # контроль: нигде не упомянута — удаляется
    todo, skipped = lists(world, now=NOW + 15 * DAY)
    assert 'kept-work' not in todo and 'kept-work' in skipped, (todo, skipped)
    assert 'free-work' in todo


def test_prune_one_refuses_name_in_code_even_if_candidate_was_picked_before(world):
    src, dst, repo, r = world
    p = put_on_hdd(src, dst, 'kept-work', plain)
    ok, line = la.prune_one({'name': 'kept-work', 'path': str(p), 'total': 1}, r, now=NOW + 15 * DAY, live=lambda: {}, repo=str(repo))
    assert ok and not p.exists(), line                                           # контроль: код имени не упоминает — удалено
    p2 = put_on_hdd(src, dst, 'kept-work2', plain)
    add_code(repo, 'from pathlib import Path\nP = Path.home() / "remlab-logs" / "kept-work2"\n')
    ok, line = la.prune_one({'name': 'kept-work2', 'path': str(p2), 'total': 1}, r, now=NOW + 15 * DAY, live=lambda: {}, repo=str(repo))
    assert not ok and p2.exists() and 'упомянуто в коде' in line, line
