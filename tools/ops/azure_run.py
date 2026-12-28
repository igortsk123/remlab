#!/usr/bin/env python3
"""Z172-n18 (1) · диспетчер `r`: лёгкое — на pakardev (в ограниченной группе памяти), тяжёлое — на cpu1; на pakardev тяжёлое не возвращается.
    azure_run.py [--azure] [--okno ИМЯ] [--local-heavy --reason ТЕКСТ] [--proba] -- <команда>
  --proba          только сказать, куда пойдёт команда и почему (ничего не запускает)
  --azure          принудительно на cpu1
  --local-heavy    тяжёлое на pakardev — ТОЛЬКО директору/ведущему (REMLAB_ROLE=директор|ведущий), с причиной, с записью и при свободной памяти
Коды: 0.. — код команды; 126 — отказ (тяжёлое без права / смешанная команда); 125 — cpu1 недоступен (на pakardev НЕ возвращаемся); 127 — нет команды.
Решение — по `pakardev_vorota.vid()` (один источник «что тяжёлое») + разрешительный список лёгкого. Незнакомое — на cpu1, смешение правки и тяжёлого — отказ с подсказкой разделить.
Доставка кода на cpu1 — функция `dostavit()` (рабочая копия на задание по SHA, План Astra § 2 — задача C); git bundle с уникальными именами + git diff --binary HEAD (без секретов/кешей, `cpu_kopiya.py`) + tar новых файлов."""
from __future__ import annotations

import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pakardev_vorota as V  # noqa: E402
import cpu_kopiya as K  # noqa: E402

CPU1_HOST = os.environ.get('AZURE_RUN_HOST', 'remlab@51.12.86.134')      # в тестах/пробе недоступности — другой адрес
KOREN = os.environ.get('AZURE_RUN_KOREN', '/home/remlab')                  # корень на cpu1; в тестах — временная папка
MIN_SVOBODNO_GB = 15
CPU1 = ['ssh', '-i', os.path.expanduser('~/.ssh/remlab_azure'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', CPU1_HOST]
OTKAZY = os.path.expanduser('~/remlab-logs/heavy-slot-otkazy.log')
GRUPPA = ['-p', 'MemoryHigh=2G', '-p', 'MemoryMax=3G', '-p', 'MemorySwapMax=512M']   # План Astra § 1: стартовые пределы, суммарно на команду
LEGKIE = {'git', 'ls', 'cat', 'head', 'tail', 'grep', 'rg', 'sed', 'awk', 'wc', 'sort', 'uniq', 'cut', 'tr', 'echo', 'printf', 'test', '[', 'true', 'false',
          'cd', 'pwd', 'date', 'stat', 'du', 'df', 'diff', 'jq', 'mkdir', 'touch', 'cp', 'mv', 'tee', 'basename', 'dirname', 'readlink', 'realpath', 'file',
          'ps', 'free', 'uptime', 'sleep', 'env', 'export', 'set', 'timeout', 'xargs', 'nl', 'md5sum', 'sha256sum', 'comm', 'paste', 'column', 'ln', 'chmod', 'find',
          'gh', 'curl', 'ssh', 'scp', 'systemctl', 'journalctl', 'zhurnal-vladeltsa'}
LEGKIE_PY = ('memory-audit', 'memory_audit', 'project-audit', 'conveyor_check', 'conveyor_ids', 'test_tmp_hygiene', 'zhurnal', 'push-direktora', 'deploy-need',
             'prepush_check.py --dry', 'prepush_check.py --help', 'rules_json', 'memory-conflicts', 'check_ci')
PRAVKA = re.compile(r'(^|\s)(sed\s+-i|tee\b|mv\b|cp\b|touch\b|mkdir\b|ln\b|chmod\b|git\s+(add|commit|checkout|switch|apply|am|merge|rebase|cherry-pick|reset|stash|restore|rm|mv))|[^<>|&]>{1,2}[^&]')


def segmenty(cmd: str) -> list[str]:
    return [s.strip() for s in re.split(r'&&|\|\||;|\||\n', cmd) if s.strip()]


def pervoe_slovo(seg: str) -> str:
    for w in seg.split():
        if '=' in w and not w.startswith(('-', '/')):
            continue  # VAR=значение перед командой
        return os.path.basename(w.strip('"\'(){}'))
    return ''


def klass(cmd: str) -> tuple[str, str]:
    """('legkoe'|'tyazheloe'|'smeshannoe'|'neizvestnoe', подсказка)."""
    v = V.vid(cmd)
    sukho = bool(re.search(r'prepush[-_]check\S*\s.*--(dry|help)\b', cmd))
    if sukho:
        v = None
    if not sukho and re.search(r'\b(tsc|tsx|next\s+build|pnpm\s+(-\S+\s+)*(run\s+)?(build|typecheck|lint|install|i|test|e2e)\b|prepush[-_]check\b|npm\s+(ci|install|test|run)\b|docker\s+(build|buildx|compose\s+up)\b|pip\s+install|pytest|playwright|vitest)\b', cmd):
        v = v or 'сборка/тесты'
    if v:
        pravka = any(PRAVKA.search(s) for s in segmenty(cmd) if not V.vid(s) and pervoe_slovo(s) in LEGKIE)
        if pravka:
            return 'smeshannoe', f'«{v}» (тяжёлое) вместе с правкой файлов в одной команде — раздели: правку — отдельным `r`, тяжёлое — отдельным'
        return 'tyazheloe', v
    heavy_py = False
    for s in segmenty(cmd):
        w = pervoe_slovo(s)
        if w in LEGKIE:
            continue
        if re.fullmatch(r'python3?(\.\d+)?', w) or w.endswith('.py') or w in ('node', 'pnpm', 'npm', 'npx', 'bash', 'sh'):
            if any(k in s for k in LEGKIE_PY):
                continue
            heavy_py = True
            continue
        return 'neizvestnoe', f'незнакомая команда «{w}» — на cpu1; нужна на pakardev — добавь в LEGKIE (tools/ops/azure_run.py) или --local-heavy (директору)'
    if heavy_py:
        return 'tyazheloe', 'вычисления python/node/pnpm'
    return 'legkoe', ''


def reshit(argv_cmd: str, *, azure: bool = False, local_heavy: bool = False, reason: str = '', role: str = '', host: str = 'pakardev',
           mem_avail_gb: float = 99.0, swap_used_gb: float = 0.0) -> tuple[str, str]:
    """('pakardev'|'cpu1'|'otkaz', почему)."""
    k, podskazka = klass(argv_cmd)
    if k == 'smeshannoe':
        return 'otkaz', podskazka
    if azure or k in ('tyazheloe', 'neizvestnoe'):
        if local_heavy:
            if role not in ('директор', 'ведущий'):
                return 'otkaz', '--local-heavy — только директору/ведущему (REMLAB_ROLE=директор|ведущий)'
            if not reason.strip():
                return 'otkaz', '--local-heavy требует --reason ТЕКСТ (задача/причина — пишется в журнал)'
            if mem_avail_gb < 4 or swap_used_gb > 6:
                return 'otkaz', f'--local-heavy: на pakardev нет памяти (доступно {mem_avail_gb:.1f} ГБ, подкачка {swap_used_gb:.1f} ГБ) — на cpu1'
            return 'pakardev-tyazheloe', reason.strip()
        return 'cpu1', podskazka or 'тяжёлое'
    return 'pakardev', ''


def pamyat() -> tuple[float, float]:
    m = {}
    try:
        for ln in open('/proc/meminfo'):
            a, b = ln.split(':', 1)
            m[a] = int(b.split()[0])
    except OSError:
        return 99.0, 0.0
    return m.get('MemAvailable', 0) / 1048576, (m.get('SwapTotal', 0) - m.get('SwapFree', 0)) / 1048576


def zapisat(s: str) -> None:
    try:
        os.makedirs(os.path.dirname(OTKAZY), exist_ok=True)
        with open(OTKAZY, 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%F %T")} azure_run {s[:400]}\n')
    except OSError:
        pass


def lokalno(cmd: str, v_gruppe: bool = True) -> int:
    pref = ['systemd-run', '--user', '--scope', '-q', *GRUPPA, '--'] if v_gruppe and os.path.exists('/usr/bin/systemd-run') else []
    env = dict(os.environ)
    env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
    return subprocess.call(pref + ['bash', '-c', cmd], env=env)


def sh(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, **kw)


def _tmp_dir() -> str | None:
    """Где собирать bundle/патч на pakardev: у pakar на /tmp квота, bundle всей истории туда не лезет (Z172-n18, живой прогон)."""
    for k in (os.environ.get('CPU_ZADANIE_TMP'), os.path.expanduser('~/remlab-scratch')):
        if k and os.path.isdir(k):
            return k
    return None


def dostavit(okno: str) -> str:
    """Рабочая копия на cpu1 по SHA: <КОРЕНЬ>/jobs/<окно>/<job>/. Возвращает путь на cpu1 или бросает RuntimeError (cpu1 недоступен/нет места).
    Уникальны имя bundle, ссылка и job-id (два окна с одним SHA в одну секунду не столкнутся); правки без секретов/кешей; новые файлы едут (tar);
    при сбое после создания копия снимается."""
    if not K.IMYA_RX.match(okno or ''):
        raise RuntimeError(f'окно «{okno}»: только буквы, цифры, «.», «_», «-», до 48 знаков')
    koren = sh(['git', 'rev-parse', '--show-toplevel']).stdout.strip() or '.'
    sha = sh(['git', 'rev-parse', 'HEAD']).stdout.strip()
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise RuntimeError('не git-папка')
    job = f'{sha[:10]}-{int(time.time())}-{secrets.token_hex(3)}'
    kor = f'{KOREN}/jobs/{okno}/{job}'
    kq = shlex.quote(kor)
    bq = shlex.quote(f'{KOREN}/base.git')
    r = sh(CPU1 + [f'df -BG --output=avail {shlex.quote(KOREN)} | tail -1'], timeout=60)
    if r.returncode or int(re.sub(r'\D', '', r.stdout) or 0) < MIN_SVOBODNO_GB:
        raise RuntimeError(f'cpu1: свободно меньше {MIN_SVOBODNO_GB} ГБ или нет связи ({r.stdout.strip()} {r.stderr.strip()[:80]})')
    tmp = tempfile.mkdtemp(prefix='azure-run-', dir=_tmp_dir())
    nb = f'azure-run-{okno}-{job}.bundle'                                                       # уникальное имя и на pakardev, и на cpu1
    bu = shlex.quote(f'{KOREN}/jobs-in-{nb}')
    sozdan = False
    try:
        b = os.path.join(tmp, nb)
        pravki = K.pravki(koren)
        tar, _, _ = K.novye(koren, tmp)
        om = sh(['git', 'merge-base', 'HEAD', 'origin/main']).stdout.strip()                    # общая точка: её cpu1 уже знает (refs/known), если брала раньше
        est = sh(CPU1 + [f'git -C {bq} rev-parse -q --verify refs/known^{{commit}} 2>/dev/null || true']).stdout.strip()
        ot = ['--not', est] if re.fullmatch(r'[0-9a-f]{40}', est) and sh(['git', 'cat-file', '-e', est + '^{commit}']).returncode == 0 else []
        uzhe = bool(ot) and sh(['git', 'merge-base', '--is-ancestor', 'HEAD', est]).returncode == 0     # SHA уже внутри известной cpu1 истории
        if not uzhe:
            if sh(['git', 'bundle', 'create', b, 'HEAD', *ot]).returncode:
                raise RuntimeError('не получилось собрать bundle (git ошибся)')
            with open(b, 'rb') as f:
                if subprocess.run(CPU1 + [f'cat > {bu}'], stdin=f, capture_output=True, timeout=900).returncode:
                    raise RuntimeError('cpu1: не доехал bundle')
        ref = shlex.quote(f'refs/jobs/{okno}/{job}')
        fetch = '' if uzhe else f'git -C {bq} fetch -q {bu} HEAD:{ref}; '
        cmd = (f'set -e; [ -d {bq} ] || git init -q --bare {bq}; {fetch}mkdir -p {shlex.quote(f"{KOREN}/jobs/{okno}")}; '
               f'git -C {bq} worktree add -q --detach {kq} {sha}; rm -f {bu}'
               + (f'; git -C {bq} update-ref refs/known {om}' if re.fullmatch(r'[0-9a-f]{40}', om) else ''))
        r = sh(CPU1 + [cmd], timeout=900)
        if r.returncode:
            raise RuntimeError(f'cpu1: worktree не создан: {r.stderr.strip()[:200]}')
        sozdan = True
        # зависимости: общий node_modules cpu1 (<КОРЕНЬ>/repo) — только если lock-файл тот же; иначе `pnpm install --frozen-lockfile` делает сама команда рабочего
        rp = shlex.quote(f'{KOREN}/repo')
        sh(CPU1 + [f'cd {kq} && [ -d {rp}/node_modules ] && cmp -s pnpm-lock.yaml {rp}/pnpm-lock.yaml && ln -s {rp}/node_modules node_modules || true'], timeout=60)
        if pravki:
            r = subprocess.run(CPU1 + [f'cd {kq} && git apply --whitespace=nowarn -'], input=pravki, capture_output=True, timeout=300)
            if r.returncode:
                raise RuntimeError('cpu1: незакоммиченные правки не наложились')
        if tar:
            with open(tar, 'rb') as f:
                r = subprocess.run(CPU1 + [f'tar -xf - -C {kq}'], stdin=f, capture_output=True, timeout=300)
            if r.returncode:
                raise RuntimeError('cpu1: новые файлы не распаковались')
        return kor
    except BaseException:
        sh(CPU1 + [f'rm -f {bu}; ' + (f'git -C {bq} worktree remove --force {kq} 2>/dev/null; git -C {bq} update-ref -d refs/jobs/{okno}/{job} 2>/dev/null; ' if sozdan else '') + 'true'], timeout=120)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def na_cpu1(cmd: str, okno: str) -> int:
    try:
        kor = dostavit(okno)
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as x:
        print(f'azure_run: cpu1 недоступен — {x}. На pakardev тяжёлое НЕ возвращается; повтори позже.', file=sys.stderr)
        zapisat(f'cpu1 недоступен: {x}')
        return 125
    print(f'azure_run: cpu1 {kor}', file=sys.stderr)
    return subprocess.call(CPU1 + [f'cd {shlex.quote(kor)} && {cmd}'])


def main(argv: list[str]) -> int:
    if '--' not in argv:
        print(__doc__, file=sys.stderr)
        return 127
    fl, rest = argv[:argv.index('--')], argv[argv.index('--') + 1:]
    cmd = rest[0] if len(rest) == 1 else shlex.join(rest)       # одна строка (r 'a && b') — как есть; несколько слов — с кавычками
    okno = fl[fl.index('--okno') + 1] if '--okno' in fl else os.path.basename(os.getcwd())
    reason = fl[fl.index('--reason') + 1] if '--reason' in fl else ''
    m, sw = pamyat()
    kuda, pochemu = reshit(cmd, azure='--azure' in fl, local_heavy='--local-heavy' in fl, reason=reason,
                           role=os.environ.get('REMLAB_ROLE', ''), host=socket.gethostname(), mem_avail_gb=m, swap_used_gb=sw)
    if '--proba' in fl:
        print(f'{kuda}: {pochemu}')
        return 0
    if kuda == 'otkaz':
        print(f'azure_run: отказ — {pochemu}', file=sys.stderr)
        zapisat(f'отказ: {pochemu} :: {cmd}')
        return 126
    if kuda == 'pakardev-tyazheloe':
        zapisat(f'--local-heavy ({os.environ.get("REMLAB_ROLE")}) причина «{pochemu}»; память {m:.1f} ГБ, подкачка {sw:.1f} :: {cmd}')
        return lokalno(cmd)
    if kuda == 'cpu1':
        return na_cpu1(cmd, okno)
    return lokalno(cmd)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
