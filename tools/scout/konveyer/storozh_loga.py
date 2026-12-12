"""Сторож «лог молчит > 10 мин» (канва, шаг 3; T-20261212-z11, З10): пока платный драйвер пишет в свой лог — тихо; замолчал — ❗ в вывод прогона
и в `<лог>.molchit`, повтор каждые 10 минут. Драйвер и группу сам НЕ трогает: долгая тишина бывает и на прогреве, решает разбор (план: ≤ 15 мин)."""
from __future__ import annotations

import os
import sys
import threading
import time

POROG_S = 600.0
SHAG_S = 30.0


class StorozhLoga:
    def __init__(self, log: str, porog_s: float = POROG_S, shag_s: float = SHAG_S, say=None, clock=time.monotonic):
        self.log, self.porog_s, self.shag_s, self.clock = log, porog_s, shag_s, clock
        self.say = say or (lambda s: print(s, file=sys.stderr, flush=True))
        self.stop = threading.Event()
        self.potok = None
        self.razmer = self._razmer()
        self.s_teh_por = self.sleduyushchij = None
        self._ozhil()

    def _razmer(self) -> int:
        try:
            return os.path.getsize(self.log)
        except OSError:
            return -1

    def _ozhil(self) -> None:
        self.s_teh_por = self.clock()
        self.sleduyushchij = self.porog_s

    def _skazat(self, tekst: str) -> None:
        self.say(tekst)
        try:
            with open(self.log + '.molchit', 'a', encoding='utf-8') as f:
                f.write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {tekst}\n')
        except OSError:
            pass

    def proverit(self) -> bool:
        """Один взгляд на лог; True — сейчас поднял тревогу."""
        razmer = self._razmer()
        if razmer != self.razmer:
            if self.sleduyushchij > self.porog_s:
                self._skazat(f'сторож: лог {self.log} снова пишет')
            self.razmer = razmer
            self._ozhil()
            return False
        molchit = self.clock() - self.s_teh_por
        if molchit < self.sleduyushchij:
            return False
        self.sleduyushchij = molchit + self.porog_s
        self._skazat(f'❗ сторож: лог {self.log} молчит {int(molchit // 60)} мин — драйвер ещё жив, деньги могут идти: разобрать за 15 мин '
                     f'(погасить группу — та же команда драйвера с --stop-only)')
        return True

    def _krug(self) -> None:
        while not self.stop.wait(self.shag_s):
            self.proverit()

    def __enter__(self):
        self.razmer = self._razmer()
        self._ozhil()
        self.stop.clear()
        self.potok = threading.Thread(target=self._krug, name='storozh-loga', daemon=True)
        self.potok.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.potok.join(timeout=5)
        return False
