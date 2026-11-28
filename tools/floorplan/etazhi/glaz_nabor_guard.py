"""Общая проверка набора глаза ДО записи (T-171/urok-pustoy-nabor; урок верхушки 28.11: отбор записал контроль 0 из 10 и не упал).

Отборщик набора (верхушка, деление глаза, набор экзамена …) перед записью кадров зовёт ОДИН раз:

    import glaz_nabor_guard as GG
    GG.check([GG.Group('контроль', got=len(cand), of=len(calm), want=10, reason=GG.passport_reason(PL, calm))])

Правило (общее, для любого набора и любой группы):
- вход группы не пуст (of > 0), а взято 0 → СТОП «группа X пуста: 0 из N, причина …»;
- задано want, вход позволяет (of ≥ want), а взято меньше → СТОП «группа X неполна: k из want (вход N), причина …».
СТОП — SystemExit с текстом всех нарушений сразу; набор не пишется. Пустой вход (of = 0) — не СТОП здесь: отборщик сам решает, нужна ли группа.
Причину для подписей площади даёт passport_reason(): сколько листов группы без объявления (passport_load.NO_LISTING)."""
from dataclasses import dataclass


@dataclass
class Group:
    name: str
    got: int          # сколько взято в группу (кандидатов / подписей / кадров)
    of: int           # сколько было на входе группы
    want: int = 0     # сколько нужно по правилу отбора (0 — не задано)
    reason: str = ''  # почему могло выйти мало (если известно)


def problems(groups):
    """→ список строк-нарушений (пусто — набор годен)."""
    out = []
    for g in groups:
        why = g.reason or 'не указана'
        if g.of > 0 and g.got == 0:
            out.append('группа «%s» пуста: 0 из %d, причина: %s' % (g.name, g.of, why))
        elif g.want and g.of >= g.want and g.got < g.want:
            out.append('группа «%s» неполна: %d из %d (вход %d), причина: %s' % (g.name, g.got, g.want, g.of, why))
    return out


def check(groups, what='набор глаза'):
    """СТОП (SystemExit) с перечнем нарушений — до записи набора; иначе молча None."""
    bad = problems(groups)
    if bad:
        raise SystemExit('СТОП %s: %s' % (what, '; '.join(bad)))


def passport_reason(pl, sids):
    """Причина пустых подписей по модулю passport_load: сколько листов из sids без объявления (pl.NO_LISTING); '' — не в этом."""
    sids = list(sids)
    miss = [s for s in sids if s in getattr(pl, 'NO_LISTING', ())]
    if not miss:
        return ''
    return '%s — у %d из %d листов группы' % (getattr(pl, 'NO_LISTING_REASON', 'объявления листа нет'), len(miss), len(sids))
