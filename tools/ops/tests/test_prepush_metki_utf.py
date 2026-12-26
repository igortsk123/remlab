"""Z146 (26.12, Z139): prepush не должен падать, когда в пушимом диапазоне файл НЕ в UTF-8 (cp1251, двоичный: УПД, шрифт — байт 0xd4).
`metki_konflikta` зовёт `git diff --check`; тот печатает строки файлов как есть, и чтение вывода как строгого UTF-8 роняло UnicodeDecodeError. Здесь — настоящий git во временном репо:
(−) файл cp1251 с пробелом в конце — метки нет, падения нет; (+) метка «|||||||» после такой строки — найдена с путём и строкой."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'ops'))
import prepush_check as pc  # noqa: E402


def _git(d, *a):
    return subprocess.run(['git', '-C', str(d), '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *a],
                          capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    _git(tmp_path, 'init', '-q')
    (tmp_path / 'a.md').write_text('начало\n', encoding='utf-8')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'a')
    c0 = _git(tmp_path, 'rev-parse', 'HEAD')
    _git(tmp_path, 'update-ref', 'refs/remotes/origin/main', c0)
    return c0


def test_fajl_ne_v_utf8_v_diapazone_ne_ronyaet_i_metka_nahoditsya(tmp_path):
    c0 = _repo(tmp_path)
    (tmp_path / 'b.txt').write_bytes(b'\xd4\xd0\xc4 \n')                      # cp1251 «ФРД» и пробел в конце: `diff --check` печатает эту строку
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'cp1251')
    c1 = _git(tmp_path, 'rev-parse', 'HEAD')
    assert pc.metki_konflikta(str(tmp_path), [f'refs/heads/x {c1} refs/heads/main {c0}']) == []          # (−) не падает, меток нет
    with open(tmp_path / 'b.txt', 'ab') as fh:
        fh.write(b'||||||| base\n')
    _git(tmp_path, 'add', '-A')
    _git(tmp_path, 'commit', '-qm', 'cp1251+marker')
    c2 = _git(tmp_path, 'rev-parse', 'HEAD')
    assert pc.metki_konflikta(str(tmp_path), [f'refs/heads/x {c2} refs/heads/main {c0}']) == ['b.txt:2']   # (+) метка после строки не в UTF-8 найдена
    assert pc.metki_konflikta(str(tmp_path), []) == ['b.txt:2']                                            # ручной запуск (origin/main...HEAD) — то же
