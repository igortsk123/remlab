"""Z172-n18 · что НЕ едет на cpu1 вместе с кодом задания (общий источник для azure_run.dostavit).
Секреты (.env*, ключи, токены), кеши, зависимости и `.git` не копируются; крупные и нестандартные файлы — тоже. Содержимое пропущенного не читается и не печатается."""
from __future__ import annotations

import os
import re
import subprocess
import tarfile

IMYA_RX = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$')      # окно/job: попадает в путь и в команду cpu1
MAKS_PRAVOK_MB = 50
MAKS_FAJL_MB = 10
MAKS_NOVYH_MB = 50
KATALOGI = ('.git', '.next', 'node_modules', '.venv', 'venv', '__pycache__', '.cache', '.pytest_cache', '.claude', 'secrets', '.ruff_cache', '.mypy_cache')
MASKI = ('.env', '.env.*', '*.env', '*.pem', '*.key', 'id_rsa*', 'id_ed25519*', '*.pyc', '*.token', '.npmrc', '.netrc')
_MASKI_RE = [re.compile('^' + re.escape(m).replace(r'\*', '.*') + '$') for m in MASKI]


def isklyuchen(put: str) -> str | None:
    """Причина, по которой файл не едет на cpu1, или None. `put` — относительный, через «/»."""
    chasti = [c for c in put.split('/') if c]
    for c in chasti[:-1]:
        if c in KATALOGI or c.startswith('venv-'):
            return 'каталог ' + c
    imya = chasti[-1] if chasti else ''
    if imya in KATALOGI:
        return 'каталог ' + imya
    if any(r.match(imya) for r in _MASKI_RE):
        return 'секрет/кеш по имени'
    return None


def pathspec_isklyuchenij() -> list[str]:
    """Те же правила — для `git diff` (правки отслеживаемых файлов с секретами в патч не попадают)."""
    return [f':(exclude,glob)**/{k}/**' for k in KATALOGI] + [f':(exclude,glob)**/{m}' for m in MASKI] + [':(exclude,glob)**/venv-*/**']


def pravki(koren: str) -> bytes:
    """`git diff --binary HEAD` (правки, удаления, двоичные) без исключённого; слишком большой — отказ."""
    r = subprocess.run(['git', '-C', koren, 'diff', '--binary', 'HEAD', '--', '.', *pathspec_isklyuchenij()], capture_output=True)
    if r.returncode:
        raise RuntimeError('git diff не прошёл: ' + r.stderr.decode('utf-8', 'replace').strip()[:150])
    if len(r.stdout) > MAKS_PRAVOK_MB * 1024 * 1024:
        raise RuntimeError(f'правки больше {MAKS_PRAVOK_MB} МБ — закоммитьте или уберите лишнее')
    return r.stdout


def novye(koren: str, tmp: str) -> tuple[str | None, int, dict]:
    """tar новых (неотслеживаемых и не игнорируемых) файлов. Возврат (путь tar или None, число файлов, {причина пропуска: сколько})."""
    r = subprocess.run(['git', '-C', koren, 'ls-files', '--others', '--exclude-standard', '-z'], capture_output=True)
    if r.returncode:
        raise RuntimeError('git ls-files не прошёл')
    propusk: dict = {}
    vzyali, summa = [], 0
    for rel in (x for x in r.stdout.decode('utf-8', 'surrogateescape').split('\0') if x):
        pr = isklyuchen(rel)
        if pr is None:
            p = os.path.join(koren, rel)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if os.path.islink(p):
                pr = 'ссылка'
            elif not os.path.isfile(p):
                pr = 'не файл'
            elif st.st_size > MAKS_FAJL_MB * 1024 * 1024:
                pr = f'файл больше {MAKS_FAJL_MB} МБ'
            elif summa + st.st_size > MAKS_NOVYH_MB * 1024 * 1024:
                pr = f'новых файлов больше {MAKS_NOVYH_MB} МБ'
            else:
                summa += st.st_size
        if pr:
            propusk[pr] = propusk.get(pr, 0) + 1
        else:
            vzyali.append(rel)
    if not vzyali:
        return None, 0, propusk
    tar = os.path.join(tmp, 'novye.tar')
    with tarfile.open(tar, 'w') as t:
        for rel in vzyali:
            t.add(os.path.join(koren, rel), arcname=rel, recursive=False)
    return tar, len(vzyali), propusk
