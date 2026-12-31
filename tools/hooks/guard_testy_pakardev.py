#!/usr/bin/env python3
"""Z2265 · шаг 5 плана Астры `T-20261231-testy-azure/astra-1/otvet.md` §3, уровни 1–2: ворота «тесты работников — только Azure cpu1».

Один классификатор на все ворота: `azure_run.dlya_r` (тот же разбор, что у диспетчера `r`/`na-azure`; расходиться нечему) + добавка здесь (`dop_tyazheloe`):
скрипты запуска мутантов (`mutanty*.sh`, `mutants.py`, `check_mutants.py`…) и `eslint`/`pnpm lint` — по таблице §3 они тоже на cpu1.

Как подключается:
  • Уровень 2 — хук Claude `PreToolUse`, matcher «Bash» (строка в `.claude/settings.json`, вставка у ведущего/директора: `python3 "$CLAUDE_PROJECT_DIR/tools/hooks/guard_testy_pakardev.py"`):
      stdin — JSON события; работник (`REMLAB_ROLE=рабочий`) + тяжёлая команда → в stderr «ОТКАЗ 126 … запусти: bash ~/remlab-logs/na-azure …», выход 2 (инструмент не запускается),
      строка `etap=otkaz` в журнал `~/remlab-logs/na-azure-zhurnal.jsonl` (для «отказы локальным командам» из §6). Директор, ведущий, окно без роли — выход 0, ничего не пишется.
  • Уровень 1 — обёртки `~/.local/lib/remlab-worker-bin/{python,python3,pytest,pnpm,npx,vitest,playwright,next,na-azure}` (исходники — `tools/ops/worker-bin/`):
      вызывают `guard_testy_pakardev.py --argv <имя> <аргументы…>` → код 126 + подсказка «na-azure …», иначе запускают настоящую программу.
Сбой самих ворот (битый вход, нет azure_run, любое исключение) — выход 0: ворота не должны ронять работника (fail-open); «слабое место» — уровень 3 (`tools/ops/sledit_potomkov.py`).
Абсолютной границы при общем пользователе нет (§3 плана): `bash -c` через вложенный скрипт статически не разобрать.
Тест: python tools/hooks/guard_testy_pakardev_test.py
"""
from __future__ import annotations

import json
import os
import re
import shlex
import socket
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (HERE, os.path.join(ROOT, 'tools', 'ops')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

ROL = 'рабочий'
OBERTKI = {'nice', 'timeout', 'env', 'time', 'command', 'exec', 'stdbuf', 'ionice'}
SHELLS = {'bash', 'sh', 'zsh', 'dash'}
INTERPRETATORY_RX = re.compile(r'^(python3?(\.\d+)?|node|tsx|bun)$')
MUTANTY_RX = re.compile(r'(mutant[a-z0-9_.-]*|(^|[_-])mut\d*)\.(sh|py|mjs|cjs|js|ts)$', re.I)
SVOI = ('na-azure', 'azure_run.py', 'r')
MAKS = 300


def _tokeny(seg: str) -> list[str]:
    try:
        return shlex.split(seg)
    except ValueError:
        return seg.split()


def _bez_obertok(tok: list[str]) -> list[str]:
    """Убирает в начале VAR=…, nice/timeout/env/time… и их параметры (числа, -флаги); остаётся «команда аргументы…»."""
    i = 0
    while i < len(tok):
        t = tok[i]
        if re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', t):
            i += 1
        elif os.path.basename(t) in OBERTKI:
            i += 1
            while i < len(tok) and (tok[i].startswith('-') or re.match(r'^[\d.]+[smhd]?$', tok[i])):
                i += 1
        else:
            break
    return tok[i:]


def dop_tyazheloe(cmd: str, glub: int = 0) -> str:
    """Что ещё тяжёлое, чего не знает `azure_run.dlya_r`: скрипты мутантов и eslint/pnpm lint. → короткая причина или ''. Слово в тексте (grep mutanty) тяжёлым не считается."""
    if glub > 4 or not cmd.strip():
        return ''
    from zhurnal_testov import segmenty, svoj_pusk
    for seg in segmenty(cmd):
        if svoj_pusk(seg):
            continue
        tok = _bez_obertok(_tokeny(seg))
        if not tok:
            continue
        c = os.path.basename(tok[0])
        arg = tok[1:]
        if c in SHELLS:
            if '-c' in arg and arg.index('-c') + 1 < len(arg):
                r = dop_tyazheloe(arg[arg.index('-c') + 1], glub + 1)
                if r:
                    return r
                continue
            sk = next((a for a in arg if not a.startswith('-')), '')
            if sk and MUTANTY_RX.search(os.path.basename(sk)):
                return f'скрипт мутантов {os.path.basename(sk)}'
        elif INTERPRETATORY_RX.match(c):
            sk = next((a for a in arg if not a.startswith('-')), '')
            if sk and MUTANTY_RX.search(os.path.basename(sk)):
                return f'скрипт мутантов {os.path.basename(sk)}'
        elif MUTANTY_RX.search(c):
            return f'скрипт мутантов {c}'
        elif c == 'eslint' or (c in ('pnpm', 'npx', 'npm', 'yarn') and any(a in ('lint', 'eslint') for a in arg[:3])):
            return 'eslint / pnpm lint'
    return ''


def podskazka(cmd: str, korotko: bool = False) -> str:
    """«запусти: …»: из хука — `bash ~/remlab-logs/na-azure …` (работает в любом окне), из обёртки на PATH — просто `na-azure …`."""
    import azure_run
    chto = azure_run._podskazka(cmd)
    return f'na-azure {chto}' if korotko else f'bash ~/remlab-logs/na-azure {chto}'


def proverit(cmd: str, rol: str, cwd: str | None = None, korotko: bool = False) -> tuple[int, str]:
    """(0, '') — можно на pakardev; (126, текст отказа) — работнику тяжёлое на pakardev нельзя. Не работник → (0, '')."""
    if rol != ROL or not cmd.strip():
        return 0, ''
    import azure_run
    koren = azure_run.koren_git(cwd or os.getcwd())
    kod, tekst = azure_run.dlya_r(cmd, rol, koren)
    if kod == 0:
        prichina = dop_tyazheloe(cmd)
        if not prichina:
            return 0, ''
        tekst = f'запусти: {podskazka(cmd, korotko)}   (тяжёлое — {prichina}; тесты работников — только Azure cpu1, слово владельца TG 1512/1515; из корня своей копии)'
    elif korotko:
        tekst = tekst.replace('bash ~/remlab-logs/na-azure', 'na-azure')
    return 126, 'ОТКАЗ 126. Тесты работников выполняются на Azure cpu1, на pakardev — нет.\n' + tekst


def zhurnal_otkaza(cmd: str, okno: str | None = None) -> None:
    """Строка etap=otkaz в общий журнал na-azure (для часовой сводки «отказы локальным командам»). Любой сбой записи — молча."""
    try:
        import zhurnal_testov as Z
        p = Z.zhurnal_put()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        s = {'t': Z.vremya(), 'okno': okno or os.environ.get('REMLAB_OKNO') or 'okno', 'kopiya': os.path.basename(os.getcwd()), 'gde': 'pakardev', 'kod': 126, 'sek': None,
             'mashina': socket.gethostname(), 'komanda': cmd[:MAKS], 'etap': 'otkaz'}
        with open(p, 'a', encoding='utf-8') as f:
            f.write(json.dumps(s, ensure_ascii=False) + '\n')
    except Exception:  # noqa: BLE001
        pass


def reshenie_hooka(d: dict, env: dict | None = None) -> tuple[int, str]:
    """Событие PreToolUse → (код выхода хука, текст в stderr). 2 — не запускать."""
    env = os.environ if env is None else env
    if d.get('tool_name') != 'Bash':
        return 0, ''
    cmd = (d.get('tool_input') or {}).get('command') or ''
    cwd = d.get('cwd') if d.get('cwd') and os.path.isdir(d.get('cwd')) else os.getcwd()
    kod, tekst = proverit(cmd, env.get('REMLAB_ROLE', ''), cwd)
    if kod:
        zhurnal_otkaza(cmd, env.get('REMLAB_OKNO'))
        return 2, tekst
    return 0, ''


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    try:
        if a and a[0] == '--argv':                      # из обёртки на PATH: --argv <имя> <аргументы…>
            cmd = shlex.join(a[1:])
            kod, tekst = proverit(cmd, os.environ.get('REMLAB_ROLE', ''), os.getcwd(), korotko=True)
            if kod:
                zhurnal_otkaza(cmd, os.environ.get('REMLAB_OKNO'))
                print(tekst, file=sys.stderr)
                return 126
            return 0
        d = json.load(sys.stdin)
        kod, tekst = reshenie_hooka(d)
        if kod:
            print(tekst, file=sys.stderr)
        return kod
    except Exception:  # noqa: BLE001 — fail-open: сбой ворот не должен ронять работника
        return 0


if __name__ == '__main__':
    sys.exit(main())
