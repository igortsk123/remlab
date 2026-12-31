#!/usr/bin/env python3
"""Наблюдатель за запусками проверок работников на pakardev (Z2264, шаг 2 плана Астры `T-20261231-testy-azure/astra-1/otvet.md`).

Только ПИШЕТ, ничего не запрещает: выход всегда 0, любая своя ошибка — молча (fail-open). Режим наблюдения; отказ локальным тестам — шаг 5 (r13).
Подключается в `.claude/settings.json` тремя строками (PreToolUse, PostToolUse, PostToolUseFailure; matcher «Bash») — вставка у ведущего/директора.
  PreToolUse           → строка etap=zapusk (kod=null): команда ТЯЖЁЛАЯ по тому же разбору, что у диспетчера (`azure_run.klass` == tyazheloe) и идёт на pakardev;
  PostToolUse          → строка etap=konec (kod из ответа инструмента, иначе 0);
  PostToolUseFailure   → строка etap=konec (kod из ответа, иначе 1).
Пара строк связана полем `id` (tool_use_id). Команды через `na-azure` / `azure_run.py` / `r` не пишутся: их пишет сам `na-azure` (gde=cpu1).
Журнал — тот же, что у `na-azure`: `~/remlab-logs/na-azure-zhurnal.jsonl` (или $NA_AZURE_ZHURNAL); поля те же: t (Лондон), okno, kopiya, gde, kod, sek, mashina, komanda ≤300 знаков.
Здесь gde=pakardev; окно — $REMLAB_OKNO, иначе имя tmux-окна по $TMUX_PANE, иначе имя папки копии.
Тест: python3 tools/hooks/zhurnal_testov_test.py
"""
import json
import os
import re
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))

# быстрый отсев: команда без этих слов тяжёлой быть не может — разбор диспетчера не зовём (хук идёт на КАЖДУЮ Bash-команду)
SLOVA_RX = re.compile(r'pytest|vitest|playwright|\btsc\b|\bnext\b|\bpnpm\b|\bnpm\b|\bnpx\b|\bpython3?(\.\d+)?\b|\bnode\b|\bjest\b|\beslint\b|mutant|docker|pip3?\b|\.venv|venvs|\btsx\b|bash\b|\bsh\b')
SVOI_RX = re.compile(r'na-azure|azure_run|(^|[\s;&|(])r\s')
MAKS = 300


def zhurnal_put() -> str:
    return os.environ.get('NA_AZURE_ZHURNAL') or os.path.expanduser('~/remlab-logs/na-azure-zhurnal.jsonl')


def vremya() -> str:
    try:
        return subprocess.run(['date', '+%Y-%m-%dT%H:%M:%S%z'], env={'TZ': 'Europe/London'}, capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        return ''


def okno_imya(kopiya: str) -> str:
    o = os.environ.get('REMLAB_OKNO', '')
    pane = os.environ.get('TMUX_PANE', '')
    if not o and pane:
        try:
            o = subprocess.run(['tmux', 'display-message', '-p', '-t', pane, '#W'], capture_output=True, text=True, timeout=3).stdout.strip()
        except Exception:
            o = ''
    o = re.sub(r'[^A-Za-z0-9._-]', '_', o or kopiya)
    return o[:48]


def tyazheloe(cmd: str, cwd: str) -> bool:
    """Та же классификация, что у диспетчера `r`: один источник «что тяжёлое»."""
    if not cmd.strip() or SVOI_RX.search(cmd) or not SLOVA_RX.search(cmd):
        return False
    import azure_run  # noqa: E402  (импорт после быстрого отсева — хук не должен тормозить обычные команды)
    kl, _ = azure_run.klass(cmd, azure_run.koren_git(cwd))
    return kl == 'tyazheloe'


def kod_otveta(resp, po_umolchaniyu: int):
    """Код выхода из ответа инструмента, если он там есть; иначе значение по умолчанию (0 — успех, 1 — сбой)."""
    if isinstance(resp, dict):
        for k in ('exit_code', 'exitCode', 'returncode', 'return_code', 'code'):
            v = resp.get(k)
            if isinstance(v, int) and not isinstance(v, bool):
                return v
        if resp.get('interrupted') is True:
            return 130
    return po_umolchaniyu


def stroka(d: dict, t0: float | None = None):
    """Строка журнала для события хука `d` или None (не наше / не тяжёлое)."""
    ev = d.get('hook_event_name', '')
    if d.get('tool_name') != 'Bash' or ev not in ('PreToolUse', 'PostToolUse', 'PostToolUseFailure'):
        return None
    cmd = (d.get('tool_input') or {}).get('command') or ''
    cwd = d.get('cwd') or os.getcwd()
    if not os.path.isdir(cwd):
        cwd = os.getcwd()
    if not tyazheloe(cmd, cwd):
        return None
    try:
        koren = subprocess.run(['git', '-C', cwd, 'rev-parse', '--show-toplevel'], capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        koren = ''
    kopiya = os.path.basename(koren) or os.path.basename(cwd)
    s = {'t': vremya(), 'okno': okno_imya(kopiya), 'kopiya': kopiya, 'gde': 'pakardev', 'kod': None, 'sek': None,
         'mashina': socket.gethostname(), 'komanda': cmd[:MAKS], 'etap': 'zapusk', 'id': d.get('tool_use_id', '')}
    if ev == 'PostToolUse':
        s.update(etap='konec', kod=kod_otveta(d.get('tool_response'), 0))
    elif ev == 'PostToolUseFailure':
        s.update(etap='konec', kod=kod_otveta(d.get('tool_response'), 1))
    return s


def main() -> int:
    try:
        d = json.load(sys.stdin)
        s = stroka(d)
        if s:
            p = zhurnal_put()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, 'a', encoding='utf-8') as f:
                f.write(json.dumps(s, ensure_ascii=False) + '\n')
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
