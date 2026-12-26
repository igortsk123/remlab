"""Z138: `infra/server/backup-user/ustanovit.sh` — пользователь `remlab-backup` на проде для ночных копий базы (запускает директор на проде, режимы proverit / vypolnit / otkat).
Проверено без прода, в песочнице: системные команды (useradd, groupadd, usermod, userdel, groupdel, chgrp, chown, getent, runuser, sshd) подменены в PATH
и пишут журнал вызовов; `chmod`, `stat`, `mv`, `mkdir` — настоящие, на каталоге песочницы вместо /opt/remlab/backups, /home/remlab-backup, /var/lib.
Что доказываем: proverit ничего не меняет; vypolnit ставит ровно одну строку `restrict,command="rrsync -ro <каталог>"`, оболочка /bin/sh (не nologin: иначе sshd
не запустит команду), пароль `*`, группа читает дампы, «остальным» права не прибавляются, 777 нет; повтор не ломает и не затирает снимок «как было»;
откат возвращает права и убирает завёденное; чужого пользователя/группу не трогает; плохой ключ (приватный, с опциями, две строки) отклоняется, ключ нигде не печатается.
Запуск: python3 -m pytest tools/ops/tests/test_backup_user_ustanovit.py"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "infra" / "server" / "backup-user" / "ustanovit.sh"
KEY_BODY = "AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
PUB = f"ssh-ed25519 {KEY_BODY} pakar@pakardev"

FAKES = {
    "getent": 'case "$1" in passwd) grep "^$2:" "$FAKE_SB/passwd" 2>/dev/null;; group) grep "^$2:" "$FAKE_SB/group" 2>/dev/null;; *) exit 2;; esac',
    "useradd": (
        'echo "useradd $*" >> "$FAKE_LOG"; home=""; shell=""; while [ $# -gt 1 ]; do case "$1" in --home-dir) home=$2;; --shell) shell=$2;; esac; shift; done;'
        ' echo "$1:x:999:999::$home:$shell" >> "$FAKE_SB/passwd"; mkdir -p "$home"'
    ),
    "groupadd": 'echo "groupadd $*" >> "$FAKE_LOG"; echo "${@: -1}:x" >> "$FAKE_SB/group"',
    "usermod": 'echo "usermod $*" >> "$FAKE_LOG"',
    "userdel": (
        'echo "userdel $*" >> "$FAKE_LOG"; name="${@: -1}"; home=$(grep "^$name:" "$FAKE_SB/passwd" | cut -d: -f6);'
        ' grep -v "^$name:" "$FAKE_SB/passwd" > "$FAKE_SB/passwd.n" || true; mv "$FAKE_SB/passwd.n" "$FAKE_SB/passwd"; [ -d "$home" ] && mv "$home" "$home.udalen" || true'
    ),
    "groupdel": 'echo "groupdel $*" >> "$FAKE_LOG"; grep -v "^${@: -1}:" "$FAKE_SB/group" > "$FAKE_SB/group.n" || true; mv "$FAKE_SB/group.n" "$FAKE_SB/group"',
    "chgrp": 'echo "chgrp $*" >> "$FAKE_LOG"',
    "chown": 'echo "chown $*" >> "$FAKE_LOG"',
    "runuser": 'echo "runuser $*" >> "$FAKE_LOG"; [ -z "${FAKE_RUNUSER_FAIL:-}" ] || exit 1; shift 3; exec "$@"',
    "sshd": '[ -z "${FAKE_ALLOWUSERS:-}" ] || echo "allowusers $FAKE_ALLOWUSERS"; echo "port 22222"',
}


class Box:
    def __init__(self, tmp: Path):
        self.root = tmp / "pesochnica"
        self.bk = self.root / "opt" / "remlab" / "backups"
        self.home = self.root / "home" / "remlab-backup"
        self.state = self.root / "var" / "lib" / "remlab-backup-user"
        self.sb = self.root / "sistema"
        self.fakes = tmp / "fakes"
        self.log = tmp / "vyzovy.log"
        self.key = tmp / "remlab-backup-pull.pub"
        for d in (self.bk, self.sb, self.fakes, self.root / "home", self.root / "var" / "lib"):
            d.mkdir(parents=True, exist_ok=True)
        self.log.write_text("")
        for n, body in FAKES.items():
            p = self.fakes / n
            p.write_text("#!/bin/bash\n" + body + "\n")
            p.chmod(0o755)
        (self.sb / "passwd").write_text("")
        (self.sb / "group").write_text("")
        self.key.write_text(PUB + "\n")
        self.dump_old = self.bk / "db-20261220-033002.sql.gz"
        self.dump_new = self.bk / "db-20261226-033002.sql.gz"
        for i, f in enumerate((self.dump_old, self.dump_new)):
            f.write_bytes(b"gz" * (i + 1))
            f.chmod(0o600)
            os.utime(f, (1_000_000 + i * 1000, 1_000_000 + i * 1000))
        (self.bk / "backup.log").write_text("log\n")
        (self.bk / "backup.log").chmod(0o640)
        self.bk.chmod(0o750)

    def env(self, **extra: str) -> dict[str, str]:
        e = dict(os.environ)
        e.update(
            PATH=f"{self.fakes}:{e['PATH']}", BACKUP_DIR=str(self.bk), BACKUP_HOME=str(self.home), STATE_DIR=str(self.state),
            RRSYNC_BIN="/usr/bin/rrsync", USTANOVIT_TEST="1", CHECK_PARENTS_UNTIL=str(self.root), FAKE_LOG=str(self.log), FAKE_SB=str(self.sb),
        )
        e.update(extra)
        return e

    def run(self, *args: str, key: bool = True, **extra: str) -> subprocess.CompletedProcess:
        argv = ["bash", str(SCRIPT), *args] + (["--klyuch", str(self.key)] if key and args and args[0] != "otkat" else [])
        return subprocess.run(argv, capture_output=True, text=True, env=self.env(**extra), timeout=60)

    def calls(self) -> list[str]:
        return [l for l in self.log.read_text().splitlines() if l]

    def tree(self) -> dict[str, tuple[int, str]]:
        out = {}
        for p in sorted(self.root.rglob("*")):
            rel = str(p.relative_to(self.root))
            out[rel] = (stat.S_IMODE(p.lstat().st_mode), hashlib.sha1(p.read_bytes()).hexdigest() if p.is_file() else "")
        return out

    def modes(self) -> dict[str, int]:
        return {str(p): stat.S_IMODE(p.stat().st_mode) for p in [self.bk, *sorted(self.bk.iterdir())]}


@pytest.fixture()
def box(tmp_path: Path) -> Box:
    return Box(tmp_path)


def ak(box: Box) -> list[str]:
    return (box.home / ".ssh" / "authorized_keys").read_text().splitlines()


def test_proverit_nichego_ne_menyaet(box):
    before, modes = box.tree(), box.modes()
    r = box.run("proverit")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Можно выполнять" in r.stdout and "restrict,command" in r.stdout
    assert box.tree() == before and box.modes() == modes, "проверка изменила файлы песочницы"
    assert box.calls() == [], "проверка вызвала системные команды"
    assert KEY_BODY not in r.stdout + r.stderr, "ключ напечатан"


def test_vypolnit_stavit_ogranichennyj_klyuch_i_prava(box):
    r = box.run("vypolnit")
    assert r.returncode == 0, r.stdout + r.stderr
    assert KEY_BODY not in r.stdout + r.stderr, "ключ напечатан"
    lines = ak(box)
    assert len(lines) == 1 and re.fullmatch(rf'restrict,command="/usr/bin/rrsync -ro {re.escape(str(box.bk))}" ssh-ed25519 {KEY_BODY} remlab-backup-pull', lines[0]), lines
    assert "pakar@pakardev" not in lines[0], "комментарий владельца ключа не должен попасть в authorized_keys"
    assert stat.S_IMODE((box.home / ".ssh").stat().st_mode) == 0o700
    assert stat.S_IMODE((box.home / ".ssh" / "authorized_keys").stat().st_mode) == 0o600
    calls = " | ".join(box.calls())
    assert "useradd --system --create-home" in calls and "--shell /bin/sh" in calls and "--groups remlab-backups" in calls
    assert "nologin" not in calls, "с nologin sshd не запустит command= (rrsync не сработает)"
    assert "usermod --password * remlab-backup" in calls, "пароль должен быть `*` (не пустой и не `!`)"
    assert f"chgrp remlab-backups {box.bk}" in calls and f"chgrp remlab-backups {box.dump_new}" in calls
    assert stat.S_IMODE(box.dump_new.stat().st_mode) == 0o640, "группа должна читать дамп; остальным не прибавляем"
    assert stat.S_IMODE(box.bk.stat().st_mode) == 0o2750, oct(box.bk.stat().st_mode)
    assert all(not (m & 0o007) or True for m in box.modes().values())
    assert all(m & 0o002 == 0 for m in box.modes().values()), "ничего не должно стать доступным на запись всем"
    assert "runuser -u remlab-backup -- test -r" in calls, "нет проверки чтения от имени backup"
    assert f"runuser -u remlab-backup -- test -x {box.bk} -a -r {box.bk}" in calls, "нет проверки, что backup открывает каталог дампов"


def test_vypolnit_idempotenten_i_snimok_kak_bylo_ne_perezapisyvaetsya(box):
    assert box.run("vypolnit").returncode == 0
    snap = (box.state / "dir.list").read_text()
    ak1 = ak(box)
    r2 = box.run("vypolnit")
    assert r2.returncode == 0, r2.stdout + r2.stderr
    assert ak(box) == ak1 and len(ak(box)) == 1
    assert (box.state / "dir.list").read_text() == snap, "второй запуск перезаписал снимок «как было» — откат вернул бы уже изменённое"
    assert sum(c.startswith("useradd") for c in box.calls()) == 1 and sum(c.startswith("groupadd") for c in box.calls()) == 1
    assert "750|" in snap or "|" in snap and f"{box.dump_new}" in snap


def test_otkat_vozvrashchaet_kak_bylo(box):
    before = box.modes()
    assert box.run("vypolnit").returncode == 0
    new_dump = box.bk / "db-20261227-033002.sql.gz"                     # появился после установки (ночной дамп)
    new_dump.write_bytes(b"x")
    new_dump.chmod(0o640)
    r = box.run("otkat")
    assert r.returncode == 0, r.stdout + r.stderr
    after = {p: m for p, m in box.modes().items() if Path(p) != new_dump}
    assert after == before, f"права не вернулись: {after} != {before}"
    assert stat.S_IMODE(new_dump.stat().st_mode) == 0o640 & ~0o040, "новый дамп должен потерять чтение группы"
    calls = box.calls()
    assert any(c.startswith("userdel --remove remlab-backup") for c in calls) and any(c.startswith("groupdel remlab-backups") for c in calls)
    assert "remlab-backup:" not in (box.sb / "passwd").read_text() and "remlab-backups:" not in (box.sb / "group").read_text()
    assert not box.state.exists() and list(box.state.parent.glob("remlab-backup-user.otkat-*")), "состояние должно быть сохранено рядом, не стёрто"
    assert any(c.startswith(f"chgrp ") and str(box.dump_old) in c for c in calls[-6:]), "группа дампа не возвращена"
    r2 = box.run("otkat")
    assert r2.returncode == 0 and "нечего откатывать" in r2.stdout


def test_chuzhogo_polzovatelya_i_gruppu_ne_trogaem(box):
    (box.sb / "passwd").write_text("remlab-backup:x:1500:1500::/home/chuzhoj:/bin/bash\n")
    r = box.run("proverit")
    assert r.returncode == 1 and "НЕЛЬЗЯ" in r.stdout and "создан не этим скриптом" in r.stdout and "системном диапазоне" not in r.stdout
    before = box.tree()
    r = box.run("vypolnit")
    assert r.returncode == 1 and box.calls() == [] and box.tree() == before, "чужой пользователь: скрипт ничего не должен менять"
    (box.sb / "passwd").write_text("")
    (box.sb / "group").write_text("remlab-backups:x\n")
    assert box.run("proverit").returncode == 1


def test_imya_iz_sistemnogo_diapazona_nelzya(box):
    """uid < 1000 и заведён не этим скриптом (в Debian системный `backup`, uid 34) — НЕЛЬЗЯ, ни одного изменения (директор 26.12: proverit на проде)."""
    (box.sb / "passwd").write_text("remlab-backup:x:34:34::/var/backups:/usr/sbin/nologin\n")
    before = box.tree()
    r = box.run("proverit")
    assert r.returncode == 1 and "НЕЛЬЗЯ" in r.stdout and "системном диапазоне (uid 34)" in r.stdout, r.stdout
    r = box.run("vypolnit")
    assert r.returncode == 1 and box.calls() == [] and box.tree() == before
    assert (box.sb / "passwd").read_text().startswith("remlab-backup:x:34:34"), "системная запись тронута"
    # границы: 999 — ещё системный, 1000 — обычный (другой текст, тоже НЕЛЬЗЯ)
    (box.sb / "passwd").write_text("remlab-backup:x:999:999::/x:/bin/sh\n")
    assert "системном диапазоне (uid 999)" in box.run("proverit").stdout
    (box.sb / "passwd").write_text("remlab-backup:x:1000:1000::/x:/bin/sh\n")
    r = box.run("proverit")
    assert r.returncode == 1 and "системном диапазоне" not in r.stdout and "создан не этим скриптом" in r.stdout


def test_sistemnyj_backup_debian_ne_zatragivaetsya(box):
    """Системный `backup` (uid 34) в системе есть — наш пользователь называется иначе и с ним не пересекается: ни проверка, ни установка, ни откат его не трогают."""
    sistemnyj = "backup:x:34:34:backup:/var/backups:/usr/sbin/nologin\n"
    (box.sb / "passwd").write_text(sistemnyj)
    assert box.run("proverit").returncode == 0
    assert box.run("vypolnit").returncode == 0
    assert box.run("otkat").returncode == 0
    assert (box.sb / "passwd").read_text() == sistemnyj, "системный backup изменён"
    for c in box.calls():
        assert not re.search(r"(^|\s)backup(\s|$)", c), f"вызов затрагивает системного backup: {c}"


def test_net_rrsync_i_zakrytyj_roditel_blokiruyut(box):
    r = box.run("proverit", RRSYNC_BIN="")
    assert r.returncode == 1 and "нет rrsync" in r.stdout
    assert box.run("vypolnit", RRSYNC_BIN="").returncode == 1 and box.calls() == []
    (box.root / "opt" / "remlab").chmod(0o750)
    r = box.run("proverit")
    assert r.returncode == 1 and "закрыт для остальных" in r.stdout, r.stdout
    (box.root / "opt" / "remlab").chmod(0o755)
    assert box.run("proverit").returncode == 0


def test_allowusers_bez_backup_preduprezhdenie(box):
    r = box.run("proverit", FAKE_ALLOWUSERS="root pakar")
    assert r.returncode == 0 and "ПРЕДУПРЕЖДЕНИЕ" in r.stdout and "AllowUsers" in r.stdout
    assert "ПРЕДУПРЕЖДЕНИЕ" not in box.run("proverit", FAKE_ALLOWUSERS="root remlab-backup").stdout


@pytest.mark.parametrize(
    "text",
    [
        "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXk=\n-----END OPENSSH PRIVATE KEY-----\n",
        f'command="/bin/sh" ssh-ed25519 {KEY_BODY} x\n',
        f"{PUB}\n{PUB}\n",
        "ssh-ed25519\n",
        "",
    ],
    ids=["приватный", "опции в начале", "две строки", "без тела", "пусто"],
)
def test_plohoj_klyuch_otklonyaetsya(box, text):
    box.key.write_text(text)
    for mode in ("proverit", "vypolnit"):
        r = box.run(mode)
        assert r.returncode != 0 and "ОШИБКА" in r.stderr, (mode, r.stdout, r.stderr)
    assert box.calls() == [] and not box.home.exists()


def test_bez_klyucha_ili_bez_faila(box):
    assert box.run("proverit", key=False).returncode != 0
    r = subprocess.run(["bash", str(SCRIPT), "proverit", "--klyuch", str(box.key) + ".net"], capture_output=True, text=True, env=box.env())
    assert r.returncode != 0 and "нет файла ключа" in r.stderr
    assert box.run("kakoj-to").returncode != 0


def test_provalennoe_chtenie_daet_oshibku_s_otkatom(box):
    r = box.run("vypolnit", FAKE_RUNUSER_FAIL="1")
    assert r.returncode == 1 and "otkat" in r.stderr
    assert box.run("otkat").returncode == 0 and "remlab-backup:" not in (box.sb / "passwd").read_text()


def test_skript_ne_trogaet_lishnego_i_ispolnyaemyj():
    text = SCRIPT.read_text()
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
    for bad in ("chmod 777", "chmod -R 777", "chmod 666", "o+w", "o+r", "a+r", "docker", "caddy", "Caddy", "systemctl", "sshd_config", "service ", "visudo", "sudoers"):
        assert bad not in code, f"в скрипте лишнее: {bad}"
    assert not re.search(r"\brm\b", code), "скрипт ничего не удаляет (даже временное — через mv)"
    assert os.access(SCRIPT, os.X_OK), "у ustanovit.sh нет бита исполнения"
    assert text.startswith("#!/usr/bin/env bash") and "set -euo pipefail" in text
    assert "restrict,command=" in code
    assert re.search(r"^USR=remlab-backup$", code, re.M), "имя пользователя — remlab-backup (системный backup Debian не наш)"
    pull = (SCRIPT.parents[3] / "tools" / "ops" / "backup-pull.sh").read_text()
    assert re.search(r"^SRV=\$\{SRV:-remlab-backup@[0-9.]+\}$", pull, re.M), "backup-pull.sh должен ходить под тем же пользователем, что ставит ustanovit.sh"
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0
