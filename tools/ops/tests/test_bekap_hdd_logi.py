"""Z102 (директор 22.12, строка 8): `bekap-hdd` (перенос логов ~/remlab-logs на HDD) НЕ дописывает `.hddmove-old` повторно.
Было: старая копия переименовывалась в `<имя>.hddmove-old` и удалялась; не удалилась (внутри каталог без права записи, `_klyuch` с режимом 500) —
остаток через 7 суток снова считался «старой папкой» и получал ещё один суффикс (t171-rezerv74 — 11 раз, router-3 — 9).
Стенд без сети и без настоящего HDD: HOME и BEKAP_H — во временной папке, `mountpoint` — заглушка. Уже раздутые имена на живом диске тест не трогает.
Запуск: python3 -m pytest tools/ops/tests/test_bekap_hdd_logi.py"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("BEKAP_SCRIPT") or Path(__file__).resolve().parents[1] / "bekap-hdd")
pytestmark = pytest.mark.skipif(not (shutil.which("rsync") and shutil.which("ionice")), reason="нужны rsync и ionice")
DAYS20 = time.time() - 20 * 86400


def stare(p: Path) -> None:
    """Всё внутри — «20 дней назад» (иначе свежий файл держит папку на месте)."""
    for dp, dn, fn in os.walk(p, topdown=False):
        for n in fn + dn:
            os.utime(os.path.join(dp, n), (DAYS20, DAYS20), follow_symlinks=False)
    os.utime(p, (DAYS20, DAYS20), follow_symlinks=False)


@pytest.fixture()
def st(tmp_path: Path):
    home, hdd, bin_ = tmp_path / "home", tmp_path / "hdd", tmp_path / "bin"
    (home / "remlab-logs").mkdir(parents=True)
    hdd.mkdir()
    bin_.mkdir()
    (bin_ / "mountpoint").write_text("#!/bin/bash\nexit 0\n")
    (bin_ / "mountpoint").chmod(0o755)
    env = {**os.environ, "HOME": str(home), "BEKAP_H": str(hdd), "PATH": f"{bin_}:{os.environ['PATH']}"}
    s = type("S", (), {"home": home, "logs": home / "remlab-logs", "hdd": hdd, "env": env, "tmp": tmp_path})
    yield s
    for dp, dn, fn in os.walk(tmp_path):                     # папки с режимом 500 pytest не удалит — вернуть запись
        for n in dn:
            try:
                os.chmod(os.path.join(dp, n), 0o755)
            except OSError:
                pass


def mk(d: Path, files: dict[str, str]) -> Path:
    for rel, body in files.items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    return d


def bekap(st, *args):
    return subprocess.run(["bash", str(SCRIPT), *args], env=st.env, capture_output=True, text=True, timeout=120)


def names(st) -> list:
    return sorted(os.listdir(st.logs))


def test_ostatok_hddmove_old_ne_perenositsya_snova(st):
    """Ядро: настоящая старая папка `X.hddmove-old` (остаток прошлого переноса) — не кандидат, суффикс не растёт, данные на месте."""
    ost = mk(st.logs / "t171.hddmove-old", {"a.txt": "данные остатка"})
    stare(ost)
    for _ in range(3):                                       # три «недели» подряд
        r = bekap(st)
        assert "hddmove-old.hddmove-old" not in " ".join(names(st)), names(st)
    assert names(st) == ["t171.hddmove-old"] and ost.is_dir() and not ost.is_symlink()
    assert (ost / "a.txt").read_text() == "данные остатка"
    assert not (st.hdd / "remlab-logs" / "t171.hddmove-old").exists()       # и на HDD копию не плодит
    p = bekap(st, "--proba")
    assert "t171.hddmove-old — остаток прошлого переноса, пропуск" in p.stdout and "→ " + str(st.hdd) not in p.stdout


def test_obychnaya_staraya_papka_perenositsya_kak_prezhde(st):
    """Контроль: обычная старая папка уезжает на HDD, на месте ссылка, свежая не трогается, остатка нет."""
    mk(st.logs / "T-old", {"a.txt": "старое", "sub/b.txt": "и это"})
    stare(st.logs / "T-old")
    mk(st.logs / "T-fresh", {"x.txt": "свежее"})
    r = bekap(st)
    assert (st.logs / "T-old").is_symlink() and os.readlink(st.logs / "T-old") == f"{st.hdd}/remlab-logs/T-old"
    assert (st.hdd / "remlab-logs" / "T-old" / "sub" / "b.txt").read_text() == "и это"
    assert (st.logs / "T-fresh").is_dir() and not (st.logs / "T-fresh").is_symlink()
    assert names(st) == ["T-fresh", "T-old"], names(st)
    assert "лог T-old → HDD" in (st.hdd / "backups" / "bekap-hdd.log").read_text()


def rm_ne_beret_staroe(st) -> None:
    """Заглушка `rm`: на `*.hddmove-old` отказывает (как если бы не помог и chmod — чужой владелец); остальное — настоящий rm."""
    real = shutil.which("rm")
    stub = st.tmp / "bin" / "rm"
    stub.write_text('#!/bin/bash\nfor a in "$@"; do case "$a" in *.hddmove-old) exit 1;; esac; done\nexec %s "$@"\n' % real)
    stub.chmod(0o755)


@pytest.mark.skipif(os.geteuid() == 0, reason="root удаляет и каталоги без права записи — остатка не будет")
def test_papka_s_katalogom_500_udalyaetsya_do_konca(st):
    """Z102б: внутри каталог с режимом 500 (как `_klyuch`) → прежний `rm -rf` падал и оставлял остаток. Теперь chmod u+w и повторное удаление:
    остатка нет, на месте ссылка, на HDD копия со всем содержимым, в журнале «→ HDD» без «осталась»."""
    mk(st.logs / "T-key", {"ok.txt": "a", "glaz/_klyuch/secret.txt": "k"})
    stare(st.logs / "T-key")
    os.chmod(st.logs / "T-key" / "glaz" / "_klyuch", stat.S_IRUSR | stat.S_IXUSR)      # 500
    bekap(st)
    assert names(st) == ["T-key"], names(st)
    assert (st.logs / "T-key").is_symlink()
    assert (st.hdd / "remlab-logs" / "T-key" / "glaz" / "_klyuch" / "secret.txt").read_text() == "k"
    log = (st.hdd / "backups" / "bekap-hdd.log").read_text()
    assert "лог T-key → HDD" in log and "осталась" not in log


def test_ne_udalilas_staraya_kopiya_ostayotsya_odin_raz(st):
    """Если не помог и chmod (заглушка `rm` отказывает на `*.hddmove-old`): остаток один; через неделю — снова: суффикс не растёт."""
    rm_ne_beret_staroe(st)
    mk(st.logs / "T-key", {"ok.txt": "a", "glaz/_klyuch/secret.txt": "k"})
    stare(st.logs / "T-key")
    os.chmod(st.logs / "T-key" / "glaz" / "_klyuch", stat.S_IRUSR | stat.S_IXUSR)      # 500
    bekap(st)
    assert names(st) == ["T-key", "T-key.hddmove-old"], names(st)
    assert (st.logs / "T-key").is_symlink() and (st.logs / "T-key.hddmove-old").is_dir()
    assert "старая копия осталась как T-key.hddmove-old" in (st.hdd / "backups" / "bekap-hdd.log").read_text()
    stare(st.logs / "T-key.hddmove-old")                     # «прошла неделя»
    bekap(st)
    bekap(st)
    assert names(st) == ["T-key", "T-key.hddmove-old"], names(st)
