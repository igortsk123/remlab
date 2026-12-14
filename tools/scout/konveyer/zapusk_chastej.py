"""Как и где запускать платные «части» (Salad или Clore): площадка, ожидание машины, потолок заказа. На результат шагов не влияет —
поэтому модуль служебный (`otpechatok.SLUZHEBNYE`): иначе `shag_gen` через `shag_chasti` попал бы в отпечатки цвета, упаковки и листа."""
from __future__ import annotations

from tools.scout.konveyer import shag_gen as G


def na_clore(dop: dict) -> bool:
    """Площадка «частей» — свой ключ `chasti_ploshchadka` (`ploshchadka` у к3/к4 — про покраску)."""
    return G.na_clore({'ploshchadka': (dop or {}).get('chasti_ploshchadka')})


def ozhidanie_salad(dop: dict) -> list:
    """`--running-min` для parts_trial: то же число, что у формы; без ключа драйвер ждал бы 60 мин вместо 30 (P-072)."""
    w = G.ozhidanie_mashiny(dop)
    return ['--running-min', str(int(float(w[1])))] if w else []


def potolok_clore(cap: float, platno: bool) -> float:
    """На Clore потолок Salad не помеха (TG 6165), как у формы."""
    return G.potolok_clore(cap, cap, platno)
