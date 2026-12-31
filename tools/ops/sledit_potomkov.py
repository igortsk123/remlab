#!/usr/bin/env python3
"""Z2265 · уровень 3 ворот «тесты работников — только Azure cpu1» (план Астры T-20261231-testy-azure/astra-1/otvet.md §3): наблюдатель за потомками рабочих окон.

Что смотрит: процессы этого пользователя, которые принадлежат рабочему окну — в окружении `REMLAB_ROLE=рабочий` (его наследуют все потомки claude окна) ИЛИ в cgroup-области
`remlab-workers.slice` (окна под `okno-predel`; имя окна — из `remlab-okno-<метка>-<время>.scope`, иначе `REMLAB_OKNO`, иначе по `TMUX_PANE` процесса — имя окна tmux). Окружение читается из /proc/<pid>/environ (только свои процессы).
Что находит:
  • «тяжёлое» — известный тестовый/сборочный процесс (pytest, vitest, playwright, tsc, next build, xdist-исполнители, мутанты…) по ТОМУ ЖЕ разбору, что у диспетчера (`azure_run.dlya_r`) + запасные слова;
  • «долгое» — любой python/node работника дольше `--predel` секунд (по умолчанию 60: лёгкая проверка ≤30 с по слову директора 13:24 + запас) — лёгкое не должно жить минутами.
Что исключает: claude, ssh/scp/rsync, tmux, оболочки без дела, `na-azure` и `azure_run.py` (их тяжёлое идёт на cpu1, локально только транспорт), сам наблюдатель, ведущих/директора (у них нет роли «рабочий»).
Что делает: по умолчанию ТОЛЬКО ПИШЕТ — строка в `~/remlab-logs/potomki-zhurnal.jsonl` (t Лондон, okno, pid, vid, prichina, deistvie, komanda ≤300); одно событие на процесс (pid+время старта).
  `--ostanovit` — «тяжёлое» останавливается: SIGTERM; если через `--ozhidanie` секунд (по умолчанию 20) тот же процесс жив — SIGKILL, но только ему самому и только если он всё ещё рабочий и тот же (pid+старт).
  `--ostanovit-dolgoe` — то же для «долгого» (отдельный ключ: долгий скрипт бывает законным). Без ключей ничего не останавливается.
Запуск: python3 tools/ops/sledit_potomkov.py [--odin-raz | --tsikl 15] [--ostanovit] [--ostanovit-dolgoe] [--predel 60] [--zhurnal путь]; под nice -n 19. Сам по расписанию не ставится
(таймер — решение директора). Тест: python tools/ops/sledit_potomkov_test.py
"""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (HERE, os.path.join(ROOT, 'tools', 'hooks')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

ROL = 'рабочий'
IGNOR = {'claude', 'ssh', 'scp', 'sftp', 'rsync', 'tmux', 'sshd', 'sleep'}
OBOLOCHKI = {'bash', 'sh', 'zsh', 'dash'}      # оболочка с командой в -c: тяжёлое считаем по её потомку, а не по тексту команды
SVOI_RX = re.compile(r'na-azure|azure_run\.py|okno-predel|sledit_potomkov')
ZAPASNYE_RX = re.compile(r'(^|[\s/])(pytest|vitest|playwright|jest|tsc)(\s|$)|-m\s+pytest|execnet|xdist|next\s+build|mutant[a-z0-9_.-]*\.(sh|py|mjs)', re.I)
DOLGIE_RX = re.compile(r'^(python3?(\.\d+)?|node)$')
SCOPE_RX = re.compile(r'remlab-okno-(.+?)-\d+\.scope')
MAKS = 300


def zhurnal_put() -> str:
    return os.environ.get('POTOMKI_ZHURNAL') or os.path.expanduser('~/remlab-logs/potomki-zhurnal.jsonl')


def chitat_proc(pid: int, proc: str = '/proc') -> dict | None:
    """Снимок процесса из /proc: dict(pid, argv, start, comm, rol, okno, cgroup) или None (нет процесса/доступа). start — тики с загрузки (с pid отличает повторное использование pid)."""
    try:
        with open(f'{proc}/{pid}/cmdline', 'rb') as f:
            argv = [x.decode('utf-8', 'replace') for x in f.read().split(b'\0') if x]
        with open(f'{proc}/{pid}/stat', encoding='utf-8', errors='replace') as f:
            st = f.read()
        comm = st[st.index('(') + 1:st.rindex(')')]
        start = int(st[st.rindex(')') + 2:].split()[19])
        with open(f'{proc}/{pid}/cgroup', encoding='utf-8', errors='replace') as f:
            cg = f.read()
    except (OSError, ValueError, IndexError):
        return None
    env = {}
    try:
        with open(f'{proc}/{pid}/environ', 'rb') as f:
            for x in f.read().split(b'\0'):
                k, _, v = x.decode('utf-8', 'replace').partition('=')
                if k in ('REMLAB_ROLE', 'REMLAB_OKNO', 'TMUX_PANE'):
                    env[k] = v
    except OSError:
        pass
    m = SCOPE_RX.search(cg)
    rabochij = env.get('REMLAB_ROLE') == ROL or 'remlab-workers.slice' in cg
    return {'pid': pid, 'argv': argv, 'start': start, 'comm': comm, 'rol': ROL if rabochij else '', 'okno': (m.group(1) if m else env.get('REMLAB_OKNO', '')), 'pane': env.get('TMUX_PANE', ''), 'cgroup': cg.strip()}


def okna_tmux() -> dict:
    """{pane_id: имя окна tmux} одним вызовом: у окон, начатых без REMLAB_OKNO, имя берётся по TMUX_PANE процесса. Нет tmux — пусто."""
    try:
        r = subprocess.run(['tmux', 'list-panes', '-a', '-F', '#{pane_id} #{window_name}'], capture_output=True, text=True, timeout=5)
        return {ln.split(' ', 1)[0]: ln.split(' ', 1)[1] for ln in r.stdout.splitlines() if ' ' in ln}
    except Exception:  # noqa: BLE001
        return {}


def snimki(proc: str = '/proc', okna: dict | None = None) -> list[dict]:
    out = []
    mine = os.getpid()
    for n in os.listdir(proc):
        if n.isdigit() and int(n) != mine:
            s = chitat_proc(int(n), proc)
            if s and s['rol']:
                out.append(s)
    if okna is None:
        okna = okna_tmux() if proc == '/proc' and any(not s['okno'] for s in out) else {}
    for s in out:
        s['okno'] = s['okno'] or okna.get(s['pane'], '') or '?'
    return out


def vid(s: dict) -> tuple[str, str]:
    """('tyazheloe'|'', причина) для снимка процесса. Исключения — claude/ssh/свой транспорт."""
    argv = s['argv']
    if not argv:
        return '', ''
    imya = os.path.basename(argv[0])
    tekst = ' '.join(argv)
    if imya in IGNOR or s['comm'] in IGNOR or 'claude' in imya or SVOI_RX.search(tekst):
        return '', ''
    try:
        import azure_run
        kod, _ = azure_run.dlya_r(shlex.join(argv), ROL, ROOT)
    except Exception:  # noqa: BLE001
        kod = 0
    if kod:
        return 'tyazheloe', 'тест/сборка по разбору диспетчера (azure_run.dlya_r)'
    try:
        from guard_testy_pakardev import dop_tyazheloe
        r = dop_tyazheloe(shlex.join(argv))
        if r:
            return 'tyazheloe', r
    except Exception:  # noqa: BLE001
        pass
    if imya not in OBOLOCHKI and ZAPASNYE_RX.search(tekst):
        return 'tyazheloe', 'тестовый процесс (запасной разбор по слову в командной строке)'
    return '', ''


def vozrast_s(s: dict, tiki_v_s: int, ot_zagruzki_s: float) -> float:
    return max(0.0, ot_zagruzki_s - s['start'] / tiki_v_s)


def reshit(snimki_: list[dict], tiki_v_s: int, ot_zagruzki_s: float, predel_s: int = 60) -> list[dict]:
    """События по снимкам: dict(pid, start, okno, vid 'tyazheloe'|'dolgoe', prichina, komanda). Чистая функция."""
    out = []
    for s in snimki_:
        v, prichina = vid(s)
        if not v:
            argv = s['argv']
            if argv and DOLGIE_RX.match(os.path.basename(argv[0])) and not SVOI_RX.search(' '.join(argv)) and vozrast_s(s, tiki_v_s, ot_zagruzki_s) > predel_s:
                v, prichina = 'dolgoe', f'python/node работника живёт дольше {predel_s} с (лёгкая проверка ≤30 с; дольше — на cpu1)'
        if v:
            out.append({'pid': s['pid'], 'start': s['start'], 'okno': s['okno'], 'vid': v, 'prichina': prichina, 'komanda': ' '.join(s['argv'])[:MAKS]})
    return out


def vremya() -> str:
    try:
        return subprocess.run(['date', '+%Y-%m-%dT%H:%M:%S%z'], env={'TZ': 'Europe/London'}, capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:  # noqa: BLE001
        return ''


def zapisat(put: str, ev: dict, deistvie: str) -> None:
    os.makedirs(os.path.dirname(put), exist_ok=True)
    s = {'t': vremya(), 'okno': ev['okno'], 'pid': ev['pid'], 'vid': ev['vid'], 'prichina': ev['prichina'], 'deistvie': deistvie, 'mashina': socket.gethostname(), 'komanda': ev['komanda']}
    with open(put, 'a', encoding='utf-8') as f:
        f.write(json.dumps(s, ensure_ascii=False) + '\n')


class Nablyudatel:
    """Состояние между проходами: что уже записано, кому послан SIGTERM (чтобы не писать дважды и дать 20 с до SIGKILL)."""

    def __init__(self, put: str, ostanovit: bool = False, ostanovit_dolgoe: bool = False, predel_s: int = 60, ozhidanie_s: int = 20,
                 snimki_fn=None, ubit=None, teper=time.time, proc: str = '/proc') -> None:
        self.put, self.ostanovit, self.ostanovit_dolgoe, self.predel_s, self.ozhidanie_s = put, ostanovit, ostanovit_dolgoe, predel_s, ozhidanie_s
        self.snimki_fn = snimki_fn or (lambda: snimki(proc))
        self.ubit = ubit or (lambda pid, sig: os.kill(pid, sig))
        self.teper, self.proc = teper, proc
        self.zapisano: set[tuple[int, int]] = set()
        self.term: dict[tuple[int, int], float] = {}

    def _uptime(self) -> float:
        with open(f'{self.proc}/uptime', encoding='utf-8') as f:
            return float(f.read().split()[0])

    def prohod(self, tiki_v_s: int | None = None, ot_zagruzki_s: float | None = None) -> list[dict]:
        tiki = tiki_v_s or os.sysconf('SC_CLK_TCK')
        up = self._uptime() if ot_zagruzki_s is None else ot_zagruzki_s
        sn = self.snimki_fn()
        zhivye = {(s['pid'], s['start']) for s in sn}
        self.term = {k: t for k, t in self.term.items() if k in zhivye}          # умерли — забыть
        itog = []
        for ev in reshit(sn, tiki, up, self.predel_s):
            k = (ev['pid'], ev['start'])
            stop = (ev['vid'] == 'tyazheloe' and self.ostanovit) or (ev['vid'] == 'dolgoe' and self.ostanovit_dolgoe)
            if k not in self.zapisano:
                self.zapisano.add(k)
                zapisat(self.put, ev, 'tolko-zapis' if not stop else 'sigterm')
                itog.append(ev)
                if stop:
                    self.term[k] = self.teper()
                    self._signal(ev['pid'], signal.SIGTERM)
            elif stop and k in self.term and self.teper() - self.term[k] >= self.ozhidanie_s:
                # тот же процесс (pid+старт) всё ещё жив и всё ещё рабочий — один раз SIGKILL ему самому
                self.term[k] = float('inf')
                zapisat(self.put, ev, 'sigkill')
                self._signal(ev['pid'], signal.SIGKILL)
        return itog

    def _signal(self, pid: int, sig) -> None:
        try:
            self.ubit(pid, sig)
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)

    def opt(n, d):
        return type(d)(a[a.index(n) + 1]) if n in a and a.index(n) + 1 < len(a) else d
    n = Nablyudatel(opt('--zhurnal', zhurnal_put()), '--ostanovit' in a, '--ostanovit-dolgoe' in a, opt('--predel', 60), opt('--ozhidanie', 20))
    if '--tsikl' in a:
        pauza = opt('--tsikl', 15)
        while True:
            n.prohod()
            time.sleep(pauza)
    for ev in n.prohod():
        print(f'{ev["okno"]} pid {ev["pid"]} {ev["vid"]}: {ev["prichina"]} :: {ev["komanda"][:120]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
