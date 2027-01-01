#!/usr/bin/env python3
"""Z172-n18 п.5 · отдельная копия git на cpu1 на КАЖДОЕ задание (план Astra «тяжёлое на Azure» § 2, ~/remlab-logs/T-20261228-azure-prioritet/otvet.md).

Зачем. `azure_z154_cpu.py sinhr` делает общий bundle, общую ссылку и `git checkout -f` в ОДНУ папку `/home/remlab/repo`: два рабочих затирают код друг друга.
Здесь у каждого задания своя папка `/home/remlab/jobs/<окно>/<job-id>/` — отдельный `git worktree --detach` на одной общей базе `/home/remlab/jobs-baza.git`; `checkout -f` нигде нет.

Что делает `podgotovit` (код, который читает pakardev, ходит на cpu1 по ssh, Azure API не нужен):
  1. SHA задания (по умолчанию HEAD рабочей копии) и история `origin/main`; сколько истории уже есть на cpu1 (`refs/mirror/main` в базе) — столько в bundle не кладём.
  2. Bundle с УНИКАЛЬНЫМИ именем файла и ссылкой (`refs/jobs/<окно>/<job-id>/code`, суффикс случайный) — чужой bundle/ссылку перезаписать нельзя.
  3. Незакоммиченное: `git diff --binary <sha>` (правки, удаления, двоичные) + tar новых файлов; секреты, кеши, `.git`, `.next`, `node_modules`, виртуальные окружения, ссылки, крупные файлы — НЕ едут (названия пропущенного — в ответе, содержимое никогда).
  4. На cpu1: проверка места (≥ 15 ГБ, как `start_min_free_gb` в dev-disk.json), `git worktree add --detach`, наложение правок; ошибка наложения — копия снимается, следов не остаётся.
  5. Запись в реестр `/home/remlab/jobs/.reestr/<окно>__<job-id>.json` (когда, SHA, кто) — по нему чистят.
`ochistit` снимает копию, только если в ней не работает ни один процесс (cwd), и удаляет ссылку и запись реестра. `spisok` — что лежит. `--proba` — только план: ничего не отправляет.
`ubrat-starye` (a1, 28.12) — снять всё из реестра старше --chasov (24) без живых процессов; на самой cpu1 — `--lokalno` (раз в сутки из crontab,
ставит `ustanovit-uborku`: у remlab нет Linger — таймер systemd --user без входа не сработает, а crontab работает без sudo).
`ochistit --baza base.git --bez-reestra` — снять копию старого диспетчера (до реестра; только для явно названных окна и job).

Зависимости на cpu1 (venv, node_modules) — по lock-файлу, отдельно: `/home/remlab/venv-scout`; код тут их не копирует. Результаты назад — отдельно (разрешённые артефакты).
Секреты и боевые адреса: `.env*`, `*.env`, ключи, `.claude/` не едут; тестовые настройки cpu1 — свои, права 0600.
Адрес cpu1 — `--adres` / переменная `CPU1_ADRES`; иначе спросит Azure через azure_z154_cpu.adres() (нужен ключ чтения из окружения)."""
from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time

KOREN = '/home/remlab'
BAZA = 'jobs-baza.git'
JOBS = 'jobs'
VHOD = 'jobs-in'
REESTR = 'jobs/.reestr'
KLYUCH = os.path.expanduser('~/.ssh/remlab_azure')
MIN_SVOBODNO_GB = 15                      # как start_min_free_gb в tools/scout/rules/dev-disk.json
MAKS_PRAVOK_MB = 50
MAKS_FAJL_MB = 10
MAKS_NOVYH_MB = 50
IMYA_RX = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$')
# Z3807: временные файлы тестов — в ОЗУ (/dev/shm), не на журналируемый ext4 `/` (там io-давление full 56–60 %). Один источник для azure_run и уборки.
SHM = '/dev/shm'
SHM_PODPAPKA = 'na-azure'
SHM_MIN_SVOBODNO_GB = 25                  # свободно в SHM меньше — TMPDIR остаётся на диске (общий потолок ≈20 ГБ из 63)
SHA_RX = re.compile(r'^[0-9a-f]{40}$')
# Z3947: сама КОПИЯ кода задания (`git worktree`, сотни МБ; с .next/node_modules — гигабайты) — в ОЗУ, а не на системный диск (замер 01.01 08:49: nvme0n1 %util 99,5, запись 568 оп/с, jobs/ — 26 ГБ).
# Копия создаётся по-настоящему в <SHM>/na-azure-jobs/<окно>/<job>, а на привычном месте <КОРЕНЬ>/jobs/<окно>/<job> лежит ССЫЛКА на неё — реестр, уборка и `ochistit` ходят по старому адресу.
# В ОЗУ — только если на cpu1 доступно ≥ KOPII_MIN_OZU_GB (MemAvailable) и общий размер копий в ОЗУ меньше KOPII_PREDEL_MB МБ (на момент создания; растущую копию не урезаем); иначе — на диск, как раньше.
SHM_KOPII = 'na-azure-jobs'
KOPII_MIN_OZU_GB = 30
KOPII_PREDEL_MB = 20 * 1024
KOREN_BOEVOJ = '/home/remlab'             # «в ОЗУ» включено только на боевой cpu1 (корень задан не подменённым) или принудительно (тесты); NA_AZURE_KOPII_NA_DISK=1 — выключить (разбор)
KOPII_V_OZU_PRINUD = False
MEMINFO = '/proc/meminfo'

# что НЕ едет на cpu1: каталоги — по имени на любом уровне; файлы — по маске имени
KATALOGI = ('.git', '.next', 'node_modules', '.venv', 'venv', '__pycache__', '.cache', '.pytest_cache', '.claude', 'secrets', '.ruff_cache', '.mypy_cache')
MASKI = ('.env', '.env.*', '*.env', '*.pem', '*.key', 'id_rsa*', 'id_ed25519*', '*.pyc', '*.token', '.npmrc', '.netrc')


class Oshibka(Exception):
    pass


# ── что исключаем ────────────────────────────────────────────────────────────────────────────────────────────────────
def _maska_v_re(m: str) -> re.Pattern:
    return re.compile('^' + re.escape(m).replace(r'\*', '.*') + '$')


_MASKI_RE = [_maska_v_re(m) for m in MASKI]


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
    """Те же правила — для `git diff` (отслеживаемые файлы с секретами в правки не попадают)."""
    return [f':(exclude,glob)**/{k}/**' for k in KATALOGI] + [f':(exclude,glob)**/{m}' for m in MASKI] + [':(exclude,glob)**/venv-*/**']


# ── git ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _git(papka: str, *a: str, vhod: bytes | None = None, ok=(0,)) -> bytes:
    r = subprocess.run(['git', '-C', papka, *a], input=vhod, capture_output=True)
    if r.returncode not in ok:
        raise Oshibka(f'git {a[0]} не прошёл: ' + r.stderr.decode('utf-8', 'replace').strip()[:200])
    return r.stdout


def _git_kod(papka: str, *a: str) -> int:
    return subprocess.run(['git', '-C', papka, *a], capture_output=True).returncode


def proverit_imya(x: str, chto: str) -> str:
    if not IMYA_RX.match(x or ''):
        raise Oshibka(f'{chto}: только буквы, цифры, «.», «_», «-», до 48 знаков, первая — буква или цифра (получено: {x!r})')
    return x


# ── транспорт ────────────────────────────────────────────────────────────────────────────────────────────────────────
class Lokalno:
    """Транспорт «на самой cpu1» (уборка из crontab): команды — локальным bash, файлы — копией."""

    def run(self, cmd: str, timeout: int = 900) -> tuple[int, str]:
        r = subprocess.run(['bash', '-c', cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr)

    def put(self, lokalno: str, udalenno: str) -> None:
        r = subprocess.run(['cp', '--', lokalno, udalenno], capture_output=True, text=True)
        if r.returncode != 0:
            raise Oshibka('не скопировал файл: ' + r.stderr.strip()[:200])


class Ssh:
    def __init__(self, adres: str, klyuch: str = KLYUCH, polzovatel: str = 'remlab'):
        self.adres, self.klyuch, self.u = adres, klyuch, polzovatel
        self.opts = ['-i', klyuch, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=10']

    def run(self, cmd: str, timeout: int = 900) -> tuple[int, str]:
        r = subprocess.run(['ssh', *self.opts, f'{self.u}@{self.adres}', cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr)

    def put(self, lokalno: str, udalenno: str) -> None:
        r = subprocess.run(['scp', '-q', *self.opts, lokalno, f'{self.u}@{self.adres}:{udalenno}'], capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            raise Oshibka('не передал файл на cpu1: ' + r.stderr.strip()[:200])


def adres_cpu1(yavno: str | None = None) -> str:
    a = yavno or os.environ.get('CPU1_ADRES')
    if a:
        return a
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import azure_z154_cpu as Z       # noqa: PLC0415 — только если адрес не дали: нужен ключ чтения Azure в окружении
    a = Z.adres()
    if not a:
        raise Oshibka('адрес cpu1 не получен (машина остановлена?)')
    return a


# ── пути на cpu1 ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _p(*chasti: str) -> str:
    return '/'.join([KOREN, *chasti])


def put_zadaniya(okno: str, job: str) -> str:
    return _p(JOBS, okno, job)


def _reestr(okno: str, job: str) -> str:
    return _p(REESTR, f'{okno}__{job}.json')


def _q(x: str) -> str:
    return shlex.quote(x)


def _tmp_koren() -> str | None:
    """Где собирать bundle/патч: CPU_ZADANIE_TMP, иначе ~/remlab-scratch (на /tmp у pakar квота — bundle всей истории туда не лезет), иначе системная."""
    for k in (os.environ.get('CPU_ZADANIE_TMP'), os.path.expanduser('~/remlab-scratch')):
        if k and os.path.isdir(k):
            return k
    return None


# ── подготовка ───────────────────────────────────────────────────────────────────────────────────────────────────────
def sobrat_novye(koren: str, tmp: str) -> tuple[str | None, int, dict]:
    """tar новых (неотслеживаемых и не игнорируемых) файлов. Возврат (путь tar или None, число файлов, {причина: сколько})."""
    sp = _git(koren, 'ls-files', '--others', '--exclude-standard', '-z').decode('utf-8', 'surrogateescape').split('\0')
    propusk: dict = {}
    vzyali, summa = [], 0
    for rel in (x for x in sp if x):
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
            continue
        vzyali.append(rel)
    if not vzyali:
        return None, 0, propusk
    tar = os.path.join(tmp, 'novye.tar')
    with tarfile.open(tar, 'w') as t:
        for rel in vzyali:
            t.add(os.path.join(koren, rel), arcname=rel, recursive=False)
    return tar, len(vzyali), propusk


ZAMOK_S = 900                                    # ждать замок базы до 15 мин; не дождались — «жду: Azure — база занята», код 125 у azure_run (Z3366)
ZAMOK_FAJL = 'podgotovka.lock'                  # файл-замок в папке базы (не в репо); flock на дескрипторе 9 живёт до выхода из команды
SBOJ_BUNDLE_RX = re.compile(r'prerequisite commits|did not send all necessary|not connected|bad object|did not receive expected object|missing (?:blob|tree|commit)|index-pack failed', re.I)


# Битая ссылка refs/jobs/* валит КАЖДЫЙ fetch в общую базу («bad object refs/jobs/…», «did not send all necessary objects»): либо файл ссылки пустой (0 байт — запись прервалась;
# git его не снимает даже `update-ref -d`, «reference broken»), либо sha без объекта. Под замком снимаем только такие ссылки по ЛУЗНЫМ файлам refs/jobs/*/code:
# пустой — убираем файл, sha без объекта — `update-ref -d`. Живые refs/jobs, refs/mirror и копии не трогаем (Z3366, найдено 31.12 23:06: 19 пустых из 66 ссылок).
LECHENIE_BITYH = ('for f in $(find "$B/refs/jobs" -type f -name code 2>/dev/null); do s=$(tr -d "[:space:]" < "$f"); '
                  'if [ -z "$s" ]; then rm -f -- "$f"; elif ! git -C "$B" cat-file -e "$s" 2>/dev/null; then git -C "$B" update-ref -d "${f#$B/}" || true; fi; done; ')


def zamok_cmd(B: str) -> str:
    """Начало удалённой команды: взять замок базы (B уже в кавычках, как `$B`). Не дождались — код 7. Все, кто пишет refs/worktrees базы (подготовка и снятие копий), идут через него."""
    return f'if [ -d "{B}" ]; then exec 9>"{B}/{ZAMOK_FAJL}"; flock -w {ZAMOK_S} 9 || {{ echo ZAMOK; exit 7; }}; fi; '      # базы нет (старый диспетчер, снимать нечего) — замок не нужен


def _postroit_bundle(koren: str, tmp: str, ud: str, transport, refs: dict, sha: str, glav: str | None, zerkalo: str, polnyj: bool, n: int):
    """Пакет объектов для cpu1: от `^zerkalo` (только новое) или полный (polnyj / mirror нет на pakardev). → (путь|None, выход_полный, prer)."""
    vyhod_nuzhna = polnyj or zerkalo == '-' or _git_kod(koren, 'cat-file', '-e', zerkalo + '^{commit}') != 0
    prer = [] if vyhod_nuzhna else [f'^{zerkalo}']
    ostalos = int(_git(koren, 'rev-list', '--count', sha, *prer).decode().strip() or 0) + (int(_git(koren, 'rev-list', '--count', glav, *prer).decode().strip() or 0) if glav else 0)
    bundle = None
    if ostalos:
        for r, h in refs.items():
            _git(koren, 'update-ref', r, h)
        try:
            bundle = os.path.join(tmp, 'kod.bundle' if n == 0 else f'kod{n}.bundle')
            _git(koren, 'bundle', 'create', bundle, *refs, *prer)
        finally:
            for r in refs:
                _git_kod(koren, 'update-ref', '-d', r)
        transport.put(bundle, f'{ud}/{os.path.basename(bundle)}')
    return bundle, vyhod_nuzhna, prer


def kopii_v_ozu_vkl() -> bool:
    """Z3947: можно ли вообще класть копии заданий в ОЗУ (на боевом корне — да, если не выключено NA_AZURE_KOPII_NA_DISK=1; в тестах — только принудительно)."""
    if os.environ.get('NA_AZURE_KOPII_NA_DISK') == '1':
        return False
    return KOPII_V_OZU_PRINUD or KOREN == KOREN_BOEVOJ


def shm_kopiya(okno: str, job: str) -> str:
    """Настоящий адрес копии, когда она в ОЗУ: <SHM>/na-azure-jobs/<окно>/<job> (имена проверены IMYA_RX — ни «/», ни «..»)."""
    proverit_imya(okno, 'окно')
    proverit_imya(job, 'job-id')
    return f'{SHM}/{SHM_KOPII}/{okno}/{job}'


def _vybor_mesta(okno: str, job: str) -> str:
    """Кусок удалённой команды (ПОД замком базы): `T` — куда ставить копию. Пусто — на диск (ОЗУ мало, предел копий в ОЗУ выбран, выключено). Проверки и создание каталога — тут, чтобы два окна не перебрали предел."""
    if not kopii_v_ozu_vkl():
        return 'T=; '
    kat = f'{SHM}/{SHM_KOPII}'
    return (f'T=; mem=$(awk \'/^MemAvailable:/ {{print int($2/1048576)}}\' {_q(MEMINFO)} 2>/dev/null); used=$(du -sm {_q(kat)} 2>/dev/null | cut -f1); '
            f'if [ "${{mem:-0}}" -ge {KOPII_MIN_OZU_GB} ] && [ "${{used:-0}}" -lt {KOPII_PREDEL_MB} ] && mkdir -p {_q(kat + "/" + okno)}; then T={_q(shm_kopiya(okno, job))}; fi; ')


def _snyat_polukopiyu(okno: str, job: str, D: str, B: str) -> str:
    """Удалённый кусок: убрать остаток прошлой попытки — копию (по ссылке на месте `D` и в ОЗУ по адресу задания), ссылку, записи git (D и B уже в кавычках)."""
    s = f'git -C "{B}" worktree remove --force {D} 2>/dev/null || true; '
    if kopii_v_ozu_vkl():
        s += f'git -C "{B}" worktree remove --force {_q(shm_kopiya(okno, job))} 2>/dev/null || true; '
    return s + f'[ ! -L {D} ] || rm -f -- {D}; git -C "{B}" worktree prune; '


def _komanda_kopii(okno: str, job: str, sha: str, glav: str | None, ud: str, bundle: str | None, refs: dict, koren: str, prer: list, zerkalo: str, popytka: int) -> str:
    """ОДНА удалённая команда под замком базы: (при пакете от ^mirror) сверить MIRROR → fetch → worktree add → ссылки → сдвинуть refs/mirror/main ТОЛЬКО вперёд (потомок текущего).
    Коды: 6 — MIRROR уже другой (в выводе `MIRROR_SDVINUL <новый>`), 7 — замок не взят за ZAMOK_S с."""
    D, B = _q(put_zadaniya(okno, job)), _q(_p(BAZA))
    s = f'set -e; B={B}; {zamok_cmd("$B")}{LECHENIE_BITYH}'
    if popytka:                                      # прошлая попытка могла оставить полу-копию: убрать до повтора
        s += _snyat_polukopiyu(okno, job, D, '$B')
    if prer:                                         # пакет построен от ^zerkalo: тот же mirror должен быть в базе сейчас, под замком, и объект на месте
        s += (f'cur=$(git -C "$B" rev-parse -q --verify refs/mirror/main || echo -); [ "$cur" = {_q(zerkalo)} ] || {{ echo "MIRROR_SDVINUL $cur"; exit 6; }}; '
              f'git -C "$B" cat-file -e {_q(zerkalo)}^{{commit}} 2>/dev/null || {{ echo "MIRROR_SDVINUL -"; exit 6; }}; ')
    if bundle:
        est = {x.split()[1] for x in _git(koren, 'bundle', 'list-heads', bundle).decode().splitlines() if len(x.split()) > 1}
        specs = [f'{r}:refs/jobs/{okno}/{job}/{r.rsplit("/", 1)[1]}' for r in refs if r in est]
        s += f'git -C "$B" fetch -q {_q(ud + "/" + os.path.basename(bundle))} ' + ' '.join(_q(x) for x in specs) + '; '
    # Z3947: место выбирается ПОД замком (предел копий в ОЗУ не перебрать двум окнам сразу): T — копия в ОЗУ + ссылка на привычном месте, пусто — на диск, как раньше
    s += (_vybor_mesta(okno, job)
          + f'if [ -n "$T" ]; then git -C "$B" worktree add -q --detach "$T" {sha}; ln -s "$T" {D}; else git -C "$B" worktree add -q --detach {D} {sha}; fi; '
          f'git -C "$B" update-ref refs/jobs/{okno}/{job}/code {sha}; echo "KOPIYA ${{T:-{put_zadaniya(okno, job)}}}"; ')
    if glav:                                         # mirror — только вперёд: нет его, или он предок нашего origin/main; иначе не трогаем (другое окно с другим main)
        s += (f'cur=$(git -C "$B" rev-parse -q --verify refs/mirror/main || echo -); '
              f'if [ "$cur" = - ] || git -C "$B" merge-base --is-ancestor "$cur" {glav}; then git -C "$B" update-ref refs/mirror/main {glav}; fi; ')
    return s + 'echo ok'


def podgotovit(okno: str, job: str, sha: str | None = None, rabota: str = '.', transport=None, proba: bool = False, kto: str = '') -> dict:
    proverit_imya(okno, 'окно')
    proverit_imya(job, 'job-id')
    koren = _git(rabota, 'rev-parse', '--show-toplevel').decode().strip()
    sha = _git(koren, 'rev-parse', '--verify', f'{sha or "HEAD"}^{{commit}}').decode().strip()
    if not SHA_RX.match(sha):
        raise Oshibka('SHA не разобрался')
    glav = _git(koren, 'rev-parse', '-q', '--verify', 'refs/remotes/origin/main^{commit}', ok=(0, 1)).decode().strip() or None
    plan = {'okno': okno, 'job': job, 'sha': sha, 'main': glav, 'put': put_zadaniya(okno, job)}
    with tempfile.TemporaryDirectory(prefix='cpu-zadanie-', dir=_tmp_koren()) as tmp:
        # незакоммиченное принадлежит HEAD рабочей копии: на другой SHA его накладывать нельзя (в diff попали бы чужие коммиты)
        s_pravkami = sha == _git(koren, 'rev-parse', 'HEAD').decode().strip()
        patch = _git(koren, 'diff', '--binary', sha, '--', '.', *pathspec_isklyuchenij()) if s_pravkami else b''
        if len(patch) > MAKS_PRAVOK_MB * 1024 * 1024:
            raise Oshibka(f'правки больше {MAKS_PRAVOK_MB} МБ — закоммитьте или уберите лишнее')
        tar, n_novyh, propusk = sobrat_novye(koren, tmp) if s_pravkami else (None, 0, {})
        plan['pravki'] = 'с копии HEAD' if s_pravkami else 'не взяты: SHA не равен HEAD рабочей копии (код чисто по SHA)'
        plan.update(patch_bajt=len(patch), novyh_failov=n_novyh, propushcheno=propusk)
        if proba:
            plan['proba'] = True
            return plan
        if transport is None:
            raise Oshibka('нет транспорта (ssh) — только --proba без него')
        ud = _p(VHOD, f'{okno}__{job}__{sha[:12]}__{secrets.token_hex(3)}')       # уникальный каталог входа: чужое не перезапишешь
        try:
            rc, out = transport.run(
                f'set -e; B={_q(_p(BAZA))}; [ -d "$B" ] || {{ git init --bare -q "$B"; git -C "$B" config gc.auto 0; }}; mkdir -p {_q(_p(JOBS, okno))} {_q(_p(REESTR))} {_q(_p(VHOD))} {_q(ud)}; '
                f'[ ! -e {_q(put_zadaniya(okno, job))} ] && [ ! -L {_q(put_zadaniya(okno, job))} ] || {{ echo EXISTS; exit 3; }}; '       # ссылка на копию в ОЗУ (Z3947) — тоже «уже есть», даже если сама копия пропала
                f'free=$(df --output=avail -BG {_q(KOREN)} | tail -1 | tr -dc 0-9); [ "${{free:-0}}" -ge {MIN_SVOBODNO_GB} ] || {{ echo "DISK $free"; exit 4; }}; '
                f'echo "MIRROR $(git -C "$B" rev-parse -q --verify refs/mirror/main || echo -)"')
            if rc == 3:
                raise Oshibka(f'задание {okno}/{job} уже есть на cpu1 — возьмите новый job-id или снимите старое: ochistit')
            if rc == 4:
                raise Oshibka('на cpu1 мало места (' + out.strip().splitlines()[-1] + f' ГБ свободно, нужно ≥ {MIN_SVOBODNO_GB}) — копия не сделана')
            if rc != 0:
                raise Oshibka('cpu1 не ответила: ' + out.strip()[-200:])
            zerkalo = next((x.split()[1] for x in out.splitlines() if x.startswith('MIRROR ')), '-')
            ukaz = f'refs/jobs/{okno}/{job}/{secrets.token_hex(3)}'                  # локальные временные ссылки: уникальные, снимаем в finally
            refs = {f'{ukaz}/code': sha, **({f'{ukaz}/main': glav} if glav else {})}
            bundle, vyhod_nuzhna, prer = _postroit_bundle(koren, tmp, ud, transport, refs, sha, glav, zerkalo, False, 0)
            if bundle:
                plan['bundle_bajt'] = os.path.getsize(bundle)
            plan['bundle_polnyj'] = bool(bundle) and vyhod_nuzhna
            if patch:
                pf = os.path.join(tmp, 'pravki.patch')
                with open(pf, 'wb') as f:
                    f.write(patch)
                transport.put(pf, f'{ud}/pravki.patch')
            if tar:
                transport.put(tar, f'{ud}/novye.tar')
            zapis = os.path.join(tmp, 'reestr.json')
            with open(zapis, 'w', encoding='utf-8') as f:
                json.dump({'okno': okno, 'job': job, 'sha': sha, 'put': plan['put'], 'sozdano': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'kto': kto}, f, ensure_ascii=False)
                f.write('\n')
            transport.put(zapis, f'{ud}/reestr.json')
            # Весь ряд «проверить MIRROR → fetch → worktree add → сдвинуть MIRROR» — под одним замком базы; MIRROR, от которого построен bundle, сверяется ВНУТРИ замка.
            # Сдвинули (rc 6) → один пересбор от нового MIRROR; «не connected / bad object / did not send» → ОДИН повтор полным пакетом; второй сбой — Oshibka (Z3366).
            popytka, peresobrano, polnyj = 0, False, vyhod_nuzhna
            while True:
                rc, out = transport.run(_komanda_kopii(okno, job, sha, glav, ud, bundle, refs, koren, prer, zerkalo, popytka), timeout=ZAMOK_S + 120)
                if rc == 0:
                    plan['put'] = next((x.split(None, 1)[1].strip() for x in out.splitlines() if x.startswith('KOPIYA ')), plan['put'])      # Z3947: настоящий адрес копии (ОЗУ или диск)
                    plan['v_ozu'] = plan['put'] != put_zadaniya(okno, job)
                    break
                tekst = out.strip()
                if rc == 7:
                    transport.run(f'rm -rf -- {_q(ud)}')
                    raise Oshibka(f'жду: Azure — база занята (замок {ZAMOK_S} с не дождались): копия не создана')
                novyj = next((x.split()[1] for x in tekst.splitlines() if x.startswith('MIRROR_SDVINUL ')), None) if rc == 6 else None
                if rc == 6 and novyj is not None and not peresobrano and not polnyj:
                    peresobrano, zerkalo = True, novyj                 # mirror сдвинули другим окном: перестроить от нового
                elif not polnyj and (rc == 6 or SBOJ_BUNDLE_RX.search(tekst)):
                    zerkalo, polnyj = '-', True                        # один повтор полным пакетом
                else:
                    transport.run(f'rm -rf -- {_q(ud)}')
                    raise Oshibka('копия не создана: ' + tekst[-300:])
                popytka += 1
                bundle, vyhod_nuzhna, prer = _postroit_bundle(koren, tmp, ud, transport, refs, sha, glav, zerkalo, polnyj, popytka)
                plan['bundle_bajt'] = os.path.getsize(bundle) if bundle else plan.get('bundle_bajt', 0)
                plan['bundle_polnyj'] = bool(bundle) and vyhod_nuzhna
            plan['popytok'] = popytka + 1
            D = _q(plan['put'])
            nalozhit = ''
            if patch:
                nalozhit += f'git -C {D} apply --binary --whitespace=nowarn {_q(ud + "/pravki.patch")}; '
            if tar:
                nalozhit += f'tar -xf {_q(ud + "/novye.tar")} -C {D}; '
            rc, out = transport.run(f'set -e; {nalozhit}cp {_q(ud + "/reestr.json")} {_q(_reestr(okno, job))}; rm -rf -- {_q(ud)}; echo "HEAD $(git -C {D} rev-parse HEAD)"; echo "IZM $(git -C {D} status --porcelain | wc -l)"')
            if rc != 0:
                ochistit(okno, job, transport, _posle_sboya=True)
                transport.run(f'rm -rf -- {_q(ud)}')
                raise Oshibka('правки не легли на копию, копия снята: ' + out.strip()[-300:])
            plan['head'] = next((x.split()[1] for x in out.splitlines() if x.startswith('HEAD ')), None)
            plan['izmeneno_na_cpu1'] = int(next((x.split()[1] for x in out.splitlines() if x.startswith('IZM ')), '0'))
            if plan['head'] != sha:
                raise Oshibka(f'на cpu1 HEAD {plan["head"]} ≠ ожидаемому {sha} — копию не использовать')
        except BaseException:
            transport.run(f'rm -rf -- {_q(ud)}')            # сбой на любом шаге: каталог входа не оставляем сиротой
            raise
    return plan


def shm_dir(okno: str, job: str) -> str:
    """Каталог временных файлов запуска в ОЗУ: <SHM>/na-azure/<окно>-<job> (имена проверены IMYA_RX — ни «/», ни «..»)."""
    proverit_imya(okno, 'окно')
    proverit_imya(job, 'job-id')
    return f'{SHM}/{SHM_PODPAPKA}/{okno}-{job}'


def ochistit(okno: str, job: str, transport, _posle_sboya: bool = False, baza: str | None = None, bez_reestra: bool = False) -> dict:
    """baza/bez_reestra — только для копий старого диспетчера (base.git, до реестра): снимаются по явному окну и job, с той же проверкой процессов."""
    proverit_imya(okno, 'окно')
    proverit_imya(job, 'job-id')
    if baza is not None and not IMYA_RX.match(baza):
        raise Oshibka(f'база: только имя папки в {KOREN} (получено: {baza!r})')
    D, B, R = _q(put_zadaniya(okno, job)), _q(_p(baza or BAZA)), _q(_reestr(okno, job))
    dp = _q(put_zadaniya(okno, job))
    reg = '' if (_posle_sboya or bez_reestra) else f'[ -f {R} ] || {{ echo NET_V_REESTRE; exit 3; }}; '
    if bez_reestra:
        reg = f'git -C {B} worktree list --porcelain | grep -qxF "worktree "{dp} || {{ echo NET_V_BAZE; exit 3; }}; '
    # Z3947: на привычном месте может лежать ссылка на копию в ОЗУ — настоящий адрес (REAL) читаем здесь; процессы сидят в настоящей папке (cwd в /proc — без ссылок), поэтому ищем по обоим адресам
    real = f'REAL=$(readlink -f {D} 2>/dev/null || echo {D}); '
    zan = '' if _posle_sboya else (f'busy=$(for p in /proc/[0-9]*; do c=$(readlink "$p/cwd" 2>/dev/null) || true; case "$c" in {dp}|{dp}/*|"$REAL"|"$REAL"/*) echo x;; esac; done | wc -l); '
                                   '[ "${busy:-0}" = 0 ] || { echo "ZANYATO $busy"; exit 5; }; ')
    rc, out = transport.run(
        f'set -e; B={B}; {zamok_cmd("$B")}{reg}{real}{zan}'
        f'if [ -d "$REAL" ]; then git -C {B} worktree remove --force "$REAL"; else git -C {B} worktree prune; fi; [ ! -L {D} ] || rm -f -- {D}; '       # копии в ОЗУ не стало (перезагрузка) — только записи git и ссылка
        f'rm -rf -- {_q(shm_dir(okno, job))}; '        # страховка Z3807: каталог временных файлов ЭТОЙ копии в ОЗУ (штатно его снимает сам запуск)
        f'for r in $(git -C {B} for-each-ref --format="%(refname)" refs/jobs/{okno}/{job}/); do git -C {B} update-ref -d "$r"; done; '
        + (f'git -C {B} update-ref -d refs/jobs/{okno}/{job} 2>/dev/null || true; ' if bez_reestra else '')   # у старого диспетчера ссылка — сам refs/jobs/<окно>/<job>
        + f'rm -f -- {R}; echo ok')
    if rc == 7 and not _posle_sboya:
        raise Oshibka(f'жду: Azure — база занята (замок {ZAMOK_S} с не дождались), копия {okno}/{job} не снята — снимет штатная уборка')
    if rc == 3:
        raise Oshibka(f'{okno}/{job} нет в ' + ('базе ' + str(baza) if bez_reestra else 'реестре') + ' — чужое или уже снято, не трогаю')
    if rc == 5:
        raise Oshibka(f'в копии {okno}/{job} работают процессы ({out.strip().splitlines()[-1]}) — не снимаю')
    if rc != 0 and not _posle_sboya:
        raise Oshibka('снять не вышло: ' + out.strip()[-300:])
    return {'okno': okno, 'job': job, 'snyato': rc == 0}


def spisok(transport) -> list[dict]:
    rc, out = transport.run(f'for f in {_q(_p(REESTR))}/*.json; do [ -f "$f" ] && cat "$f"; done; true')
    itog = []
    for s in out.splitlines():
        try:
            itog.append(json.loads(s))
        except ValueError:
            pass
    return itog


def ubrat_starye(transport, chasov: float = 24, seichas: float | None = None) -> dict:
    """Снять копии из реестра старше `chasov`; занятые процессами и битые записи — оставить (с причиной). Чужое без записи не трогает."""
    gran = (time.time() if seichas is None else seichas) - chasov * 3600
    itog: dict = {'snyato': [], 'ostavleno': []}
    for z in spisok(transport):
        okno, job = str(z.get('okno', '')), str(z.get('job', ''))
        try:
            kogda = calendar.timegm(time.strptime(str(z.get('sozdano', '')), '%Y-%m-%dT%H:%M:%SZ'))
        except ValueError:
            itog['ostavleno'].append(f'{okno}/{job}: нет даты')
            continue
        if kogda > gran:
            continue
        try:
            ochistit(okno, job, transport)
            itog['snyato'].append(f'{okno}/{job}')
        except Oshibka as e:
            itog['ostavleno'].append(f'{okno}/{job}: {e}')
    return itog


CRON_METKA = '# remlab cpu_zadanie ubrat-starye (Z172-n18)'


def stroka_crona(chasov: float = 24) -> str:
    """Раз в сутки (03:17 UTC) на самой cpu1; журнал — jobs/.ubrat.log."""
    return (f'17 3 * * * python3 {_q(_p("bin", "cpu_zadanie.py"))} ubrat-starye --lokalno --chasov {chasov:g} --json '
            f'>> {_q(_p(JOBS, ".ubrat.log"))} 2>&1 {CRON_METKA}')


def ustanovit_uborku(transport, chasov: float = 24) -> dict:
    """Положить этот файл в <KOREN>/bin/ и строку в crontab remlab (одну: прежняя с меткой заменяется, чужие строки не трогаются)."""
    transport.run(f'mkdir -p {_q(_p("bin"))} {_q(_p(JOBS))}')
    transport.put(os.path.abspath(__file__), _p('bin', 'cpu_zadanie.py'))
    rc, out = transport.run(f'{{ crontab -l 2>/dev/null | grep -vF {_q(CRON_METKA)}; echo {_q(stroka_crona(chasov))}; }} | crontab - && crontab -l | grep -cF {_q(CRON_METKA)}')
    if rc != 0 or out.strip().splitlines()[-1:] != ['1']:
        raise Oshibka('crontab не обновился: ' + out.strip()[-200:])
    return {'ustanovleno': _p('bin', 'cpu_zadanie.py'), 'cron': stroka_crona(chasov)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sp = ap.add_subparsers(dest='k', required=True)
    for k in ('podgotovit', 'ochistit', 'spisok', 'ubrat-starye', 'ustanovit-uborku'):
        s = sp.add_parser(k)
        s.add_argument('--adres')
        s.add_argument('--json', action='store_true')
        s.add_argument('--lokalno', action='store_true', help='на самой cpu1 (без ssh)')
        if k in ('ubrat-starye', 'ustanovit-uborku'):
            s.add_argument('--chasov', type=float, default=24)
        if k in ('podgotovit', 'ochistit'):
            s.add_argument('--okno', required=True)
            s.add_argument('--job', required=True)
    p = sp.choices['podgotovit']
    p.add_argument('--sha')
    p.add_argument('--rabota', default='.')
    p.add_argument('--proba', action='store_true')
    p.add_argument('--kto', default='')
    sp.choices['ochistit'].add_argument('--baza', help='база старого диспетчера, напр. base.git (только с --bez-reestra)')
    sp.choices['ochistit'].add_argument('--bez-reestra', action='store_true')
    a = ap.parse_args(argv)
    if a.k == 'ochistit' and bool(a.baza) != a.bez_reestra:
        print('ОШИБКА: --baza и --bez-reestra — только вместе', file=sys.stderr)
        return 2

    def tr():
        return Lokalno() if a.lokalno else Ssh(adres_cpu1(a.adres))
    try:
        if a.k == 'podgotovit':
            res = podgotovit(a.okno, a.job, a.sha, a.rabota, None if a.proba else tr(), a.proba, a.kto)
        elif a.k == 'ochistit':
            res = ochistit(a.okno, a.job, tr(), baza=a.baza, bez_reestra=a.bez_reestra)
        elif a.k == 'ubrat-starye':
            res = ubrat_starye(tr(), a.chasov)
        elif a.k == 'ustanovit-uborku':
            res = ustanovit_uborku(tr(), a.chasov)
        else:
            res = spisok(tr())
    except Oshibka as e:
        print('ОШИБКА:', e, file=sys.stderr)
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=None if a.json else 1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
