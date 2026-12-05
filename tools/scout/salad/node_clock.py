#!/usr/bin/env python3
"""ЧАСЫ НОДЫ (T-20261205-20, советник 249): внешний предохранитель вместо `timeout` вокруг драйвера Salad. Срок жизни ноды считается от ВЫДАЧИ МАШИНЫ (первый running), а не от создания
группы: пока машины нет, денег нет — тарифная лестница (`kit_driver.TierLadder`) должна успеть подняться.

    node_clock.py --mark <файл> --wait-s <S> --life-s <S> -- <команда драйвера…>

Драйвер (kit_driver) пишет в `<файл>` (переменная окружения NODE_CLOCK_MARK, ставится здесь) пульс: `waiting <метка>` — жив, машины нет; `running` — машина выдана (один раз, назад не возвращается).
Режем (SIGTERM, через `--kill-after-s` SIGKILL; код 124, как у `timeout`):
  • была выдана машина — через `--life-s` после этого;
  • машины нет — драйвер молчит дольше `--life-s` (завис: за молчащим драйвером нода могла выйти в running) или ждём всего дольше `--wait-s` (0 — без общего предела).
Группу в Salad эти часы НЕ гасят — это делает вызывающий (`stage_trial --stop-only`), как и после `timeout`. Своих чисел здесь нет: пределы приходят ключами."""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time

ENV = 'NODE_CLOCK_MARK'
RUNNING = 'running'
EXIT_CUT = 124


class Beat:
    """Сторона драйвера: пульс в файл часов. Без часов (переменной нет) — ничего не делает."""

    def __init__(self, path: str | None = None):
        self.path = os.environ.get(ENV, '') if path is None else path
        self.running = False

    def __call__(self, running: bool) -> None:
        if not self.path or self.running:
            return
        self.running = bool(running)
        try:
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(RUNNING if self.running else f'waiting {time.time_ns()}')       # метка меняется на каждом пульсе, и после смены ступени тоже
        except OSError as exc:                                     # не записали — часы увидят молчание и срежут по `--life-s`: ошибка в сторону денег
            print(f'!! часы ноды: пульс не записан: {exc}', flush=True)


class Deadline:
    """Правило срезки на подставных часах: `step(now, mark)` → причина или ''. `mark` — содержимое файла часов ('' — ещё нет)."""

    def __init__(self, t0: float, wait_s: float, life_s: float):
        self.t0, self.wait_s, self.life_s = t0, float(wait_s), float(life_s)
        self.mark, self.beat_at, self.run_at = '', t0, None

    def step(self, now: float, mark: str) -> str:
        if mark and mark != self.mark:
            self.mark, self.beat_at = mark, now
            if mark == RUNNING and self.run_at is None:
                self.run_at = now
        if self.run_at is not None:
            return f'{self.life_s / 60:.0f} мин с выдачи машины' if now - self.run_at >= self.life_s else ''
        if now - self.beat_at >= self.life_s:
            return f'машины нет, драйвер молчит {self.life_s / 60:.0f} мин'
        if self.wait_s > 0 and now - self.t0 >= self.wait_s:
            return f'машины нет {self.wait_s / 60:.0f} мин — предел ожидания'
        return ''


def read_mark(path: str) -> str:
    try:
        with open(path, encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return ''


def run(cmd: list[str], mark: str, wait_s: float, life_s: float, kill_after_s: float = 20.0, poll_s: float = 5.0) -> int:
    os.makedirs(os.path.dirname(os.path.abspath(mark)), exist_ok=True)
    with open(mark, 'w', encoding='utf-8'):                        # пустой: пульс прежнего запуска не считается
        pass
    proc = subprocess.Popen(cmd, env={**os.environ, ENV: os.path.abspath(mark)})
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):     # нас остановили — передаём драйверу, как `timeout`
        signal.signal(sig, lambda s, _f: proc.send_signal(s))
    clock = Deadline(time.monotonic(), wait_s, life_s)
    while True:
        try:
            rc = proc.wait(timeout=poll_s)
            return rc if rc >= 0 else 128 - rc
        except subprocess.TimeoutExpired:
            pass
        why = clock.step(time.monotonic(), read_mark(mark))
        if why:
            print(f'!! часы ноды: {why} — режу драйвер (группу гасит вызывающий)', flush=True)
            proc.terminate()
            try:
                proc.wait(timeout=kill_after_s)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            return EXIT_CUT


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if '--' not in argv:
        print('node_clock: нужна команда после «--»', file=sys.stderr)
        return 2
    cut = argv.index('--')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--mark', required=True)
    ap.add_argument('--wait-s', type=float, required=True)
    ap.add_argument('--life-s', type=float, required=True)
    ap.add_argument('--kill-after-s', type=float, default=20.0)
    ap.add_argument('--poll-s', type=float, default=5.0)
    a = ap.parse_args(argv[:cut])
    return run(argv[cut + 1:], a.mark, a.wait_s, a.life_s, a.kill_after_s, a.poll_s)


if __name__ == '__main__':
    sys.exit(main())
