#!/usr/bin/env python3
"""ПУЛЬС ДИРЕКТОРА remlab — таймеры pakardev вместо CronCreate в сессии (T-20261213-pravila/4; совет 13.12 § 1, п.4).

CronCreate живёт только в сессии директора: после перезапуска или передачи обходы пропадали. Здесь таймер systemd --user на pakardev
(`infra/server/direktor/`) зовёт этот скрипт, а он вставляет текст из `tools/direktor/<вид>-prompt.txt` в окно tmux директора; машина —
из строки «Директор:» шапки плана (`kto.py`), чужая — по ssh.

    python3 tools/direktor/puls.py obhod|noch|utro|pamyat [--proba]     --proba: окно только посмотреть, ничего не печатать

Не печатает, если в окне открыт выбор/разрешение (клавиши выбрали бы пункт); обход (дневной и ночной) не ставится в очередь вторым,
пока прошлое сообщение ещё не прочитано. Коды: 0 — вставлено или пропущено из-за очереди; 1 — не вставлено (причина в журнале службы:
`journalctl --user -u 'remlab-direktor-puls@*'`).
"""
from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kto as KTO  # noqa: E402

VIDY = {'obhod': 'дневной обход', 'noch': 'ночной обход', 'utro': 'утренняя сводка', 'pamyat': 'свод памяти'}
BEZ_DUBLEY = ('obhod', 'noch')          # утро и свод памяти редкие — встают в очередь, а не пропадают
BUFER = 'remlab-puls'
OCHERED = 5
ZAMOK = 6
KODY = {3: 'в окне открыт выбор или запрос разрешения', 4: 'окна нет в tmux', OCHERED: 'прошлое сообщение ещё ждёт в очереди', ZAMOK: 'вставка в это окно занята другим текстом больше минуты'}


def tekst(vid: str, papka: str = HERE) -> str:
    with open(os.path.join(papka, f'{vid}-prompt.txt'), encoding='utf-8') as f:
        t = f.read().strip()
    if not t:
        raise ValueError(f'пустой {vid}-prompt.txt')
    return t


def skript(okno: str, vid: str, proba: bool = False, shapka: str | None = None, po_id: bool = False) -> str:
    """Команда для машины директора; текст сообщения приходит на stdin (многострочный — вставкой, не клавишами).
    po_id — «окно» это ID панели tmux (%N), а не «сессия:окно» (ответ директора рабочему, журнал-будильник); вставка та же."""
    imya = '#{pane_id}' if po_id else '#{session_name}:#{window_name}'
    # окно → ID панели ДО замка (Astra, п.4: замок по имени окна и по %ID одной панели были двумя разными замками)
    pr = ('LC_ALL=C.UTF-8; export LC_ALL; '
          f'p={shlex.quote(okno)}; tmux list-panes -a -F "{imya}" 2>/dev/null | grep -qxF "$p" || exit 4; '
          'p=$(tmux display-message -p -t "$p" "#{pane_id}") || exit 4; ')
    proverka = ('ekran=$(tmux capture-pane -p -t "$p") || exit 4; '
                'case "$ekran" in *"Enter to confirm"*|*"Esc to cancel"*) exit 3;; esac; ')
    s = pr + proverka
    if vid in BEZ_DUBLEY:
        s += f'case "$ekran" in *"to edit queued messages"*) exit {OCHERED};; esac; '
    if proba:
        return s + 'exit 0'
    if shapka is None:
        shapka = f'[пульс с pakardev · {VIDY[vid]}] Выполни текст ниже. '
    klavishi = f'tmux send-keys -t "$p" -l {shlex.quote(shapka)} && ' if shapka else ''   # '' — строка сама несёт свою метку
    # свой буфер на каждую отправку и замок на панель (24.12, советник A16): два параллельных текста не вставляют друг друга и не теряются; замок ждёт ≤60 с (код 6)
    # экран проверяется ещё раз ПОД замком: пока ждали очередь, в окне мог открыться выбор — Enter выбрал бы пункт (Astra, п.4)
    pod_zamkom = (proverka + (f'case "$ekran" in *"to edit queued messages"*) exit {OCHERED};; esac; ' if vid in BEZ_DUBLEY else ''))
    return s + (f'b={BUFER}-$$; l=/tmp/{BUFER}-$(printf %s "$p" | tr -c "A-Za-z0-9" _).lock; '
                f'( flock -w 60 9 || exit {ZAMOK}; {pod_zamkom}tmux load-buffer -b "$b" - && {klavishi}'
                f'tmux paste-buffer -p -d -b "$b" -t "$p" && sleep 2 && tmux send-keys -t "$p" Enter ) 9>"$l"')


def komanda(mashina: str, sh: str) -> list[str]:
    host = KTO.MASHINY[mashina].ssh
    return ['bash', '-c', sh] if host is None else ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', host, sh]


def ekran_paneli(mashina: str, panel: str, run=subprocess.run) -> str | None:
    """Текст экрана панели (последние 300 строк, переносы склеены) | None — панели нет, машина не ответила, чтение не удалось. Только чтение."""
    sh = f'p={shlex.quote(panel)}; tmux list-panes -a -F "#{{pane_id}}" 2>/dev/null | grep -qxF "$p" || exit 4; tmux capture-pane -p -J -S -300 -t "$p"'
    try:
        r = run(komanda(mashina, sh), capture_output=True, encoding='utf-8', errors='replace', timeout=60)
    except (KeyError, OSError, subprocess.SubprocessError):
        return None
    return (r.stdout or '') if r.returncode == 0 else None


def stroka_direktoru(stroka: str, plan: str = KTO.PLAN, run=subprocess.run, shapka: str = '[конвейер] ') -> str:
    """Строка от конвейера или сторожа в окно директора — той же вставкой, что пульс. → '' — вставлена, иначе причина."""
    try:
        mashina = KTO.iz_plana(plan)
        sh = skript(KTO.MASHINY[mashina].okno, 'stroka', shapka=shapka)
        r = run(komanda(mashina, sh), input=stroka, capture_output=True, encoding='utf-8', errors='replace', timeout=90)
    except (KTO.NeOpredelen, OSError, subprocess.SubprocessError) as e:
        return f'{type(e).__name__}: {e}'[:200]
    return '' if r.returncode == 0 else KODY.get(r.returncode, f'код {r.returncode} {(r.stderr or "").strip()[-120:]}')


def main(argv=None, run=subprocess.run) -> int:
    ap = argparse.ArgumentParser(description='пульс директора remlab')
    ap.add_argument('vid', choices=tuple(VIDY))
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--plan', default=KTO.PLAN)
    a = ap.parse_args(argv)
    try:
        mashina = KTO.iz_plana(a.plan)
        t = tekst(a.vid)
    except (KTO.NeOpredelen, OSError, ValueError) as e:
        print(f'❗ пульс «{VIDY[a.vid]}» не ушёл: {e}')
        return 1
    okno = KTO.MASHINY[mashina].okno
    try:
        r = run(komanda(mashina, skript(okno, a.vid, a.proba)), input='' if a.proba else t, capture_output=True,
                encoding='utf-8', errors='replace', timeout=90)
        kod, oshibka = r.returncode, (r.stderr or '').strip()[-200:]
    except (OSError, subprocess.SubprocessError) as e:
        kod, oshibka = -1, f'{type(e).__name__}: {e}'[:200]
    kuda = f'директор {mashina}, окно {okno}'
    if kod == 0:
        print(f'пульс «{VIDY[a.vid]}»: {kuda} — ' + (f'ПРОБА: окно свободно, не печатал ({len(t)} знаков)' if a.proba else f'вставлено {len(t)} знаков'))
        return 0
    prichina = KODY.get(kod, f'код {kod} {oshibka}'.strip())
    print(('' if kod == OCHERED else '❗ ') + f'пульс «{VIDY[a.vid]}» не вставлен: {kuda} — {prichina}')
    return 0 if kod == OCHERED else 1


if __name__ == '__main__':
    sys.exit(main())
