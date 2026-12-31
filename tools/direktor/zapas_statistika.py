"""Z2371 (p13): норма запаса выдаваемых задач на 3 ч вперёд — по статистике окон и активной длительности задач (ответ Астры T-20261231-zapas-zadach/astra-1/otvet.md §1).

Норма направления = max(W, ceil(W × 180 / T)): W — число рабочих окон (медиана трёх последних снимков обхода), T — средняя АКТИВНАЯ длительность одной попытки, минут.
Попытка — пара vzyata → sdana одной Z и одного исполнителя; время «жду» (zhdet) вычитается; оборванные владения (освобождение, возврат, снятие, перевзятие) и приёмки не берутся.
Среднее — с обрезкой выбросов по P10/P90. Меньше 20 попыток за 24 ч — окно 7 суток; всё ещё мало — все направления вместе (7 суток); данных нет совсем — 30 мин с пометкой «оценка».
Запас R здесь НЕ считается: общая функция очереди Q.dostupnye_po_napr (s54: без приёмок, пауз, сроков, недоступных адресатов) — тот же счёт, что у пула и наполнителя.
Чистые функции, база — только чтение. Ничего не пишет."""
import math
import os
import sys
import time

_Д = os.path.dirname(os.path.abspath(__file__))
if _Д not in sys.path:
    sys.path.insert(0, _Д)
import ochered_rabochih as Q  # noqa: E402

GORIZONT_MIN = 180         # запас на 3 ч работы вперёд
OKNO_STAT_CH = 24          # основное окно статистики длительности
OKNO_STAT_RASHIR_CH = 24 * 7
MIN_POPYTOK = 20           # меньше — расширяем выборку
BEZ_DANNYH_MIN = 30.0      # данных нет совсем — 30 мин, с пометкой «оценка»
MIN_DLIT_MIN = 1.0         # короче минуты — мусор: не занижаем среднюю до нуля
SNIMKOV_W = 3              # W — медиана последних трёх обходов


def popytki(c, napr=None, teper=None, chasov=OKNO_STAT_CH):
    """[минуты активной работы] по завершённым попыткам за последние `chasov` ч (napr=None — все направления). Попытка = vzyata → sdana той же Z тем же исполнителем без обрыва между ними;
    интервалы «жду» (zhdet с причиной → zhdet без причины/сдача) вычитаются; приёмки (имя …-priemka) не считаются."""
    t1 = int(teper if teper is not None else time.time())
    t0 = t1 - int(chasov * 3600)
    q = "SELECT id, t, z, kto FROM sobytiya WHERE dejstvie='vzyata' AND t>=? AND t<=?"
    a = [t0, t1]
    if napr is not None:
        q += ' AND napr=?'
        a.append(int(napr))
    res = []
    for v in c.execute(q + ' ORDER BY id', a).fetchall():
        if Q.PRIEMKA_RE.search(str(v['z'])):
            continue
        zhdu_s, zhdu_min = None, 0.0
        konec = None
        for e in c.execute('SELECT t, kto, dejstvie, tekst FROM sobytiya WHERE z=? AND id>? ORDER BY id', (v['z'], v['id'])).fetchall():
            d = e['dejstvie']
            if d == 'zhdet':
                if (e['tekst'] or '').strip():
                    zhdu_s = zhdu_s if zhdu_s is not None else e['t']
                elif zhdu_s is not None:
                    zhdu_min += (e['t'] - zhdu_s) / 60.0
                    zhdu_s = None
                continue
            if d == 'sdana' and Q.kto_norm(e['kto']) == Q.kto_norm(v['kto']) and e['t'] <= t1:
                if zhdu_s is not None:
                    zhdu_min += (e['t'] - zhdu_s) / 60.0
                konec = e['t']
            break      # любое другое событие (освобождение, возврат, снятие, перевзятие, чужая сдача) — попытка оборвана
        if konec is not None:
            res.append(max(MIN_DLIT_MIN, (konec - v['t']) / 60.0 - zhdu_min))
    return res


def srednee_obrezannoe(xs):
    """Среднее после обрезки выбросов по P10/P90 (значения за границами подтягиваются к границе); пусто — None."""
    if not xs:
        return None
    s = sorted(xs)
    n = len(s)
    lo, hi = s[int(0.1 * (n - 1))], s[int(math.ceil(0.9 * (n - 1)))]
    return sum(min(max(x, lo), hi) for x in s) / n


def t_min(c, napr, teper=None):
    """→ (T мин, число попыток, источник): 'napr24' · 'napr7d' (мало за сутки) · 'vse7d' (мало и за неделю — все направления) · 'ocenka' (данных нет: 30 мин)."""
    for ist, n_, ch in (('napr24', napr, OKNO_STAT_CH), ('napr7d', napr, OKNO_STAT_RASHIR_CH), ('vse7d', None, OKNO_STAT_RASHIR_CH)):
        xs = popytki(c, n_, teper, ch)
        if len(xs) >= MIN_POPYTOK or (ist == 'vse7d' and xs):
            return srednee_obrezannoe(xs), len(xs), ist
    return BEZ_DANNYH_MIN, 0, 'ocenka'


def norma(okna, t_minuty, gorizont=GORIZONT_MIN):
    """max(W, ceil(W × 180 / T)); окон нет — 0. T ≤ 0 — как «нет данных» (30 мин)."""
    if not okna or okna <= 0:
        return 0
    t = t_minuty if t_minuty and t_minuty > 0 else BEZ_DANNYH_MIN
    return max(int(okna), int(math.ceil(okna * gorizont / t - 1e-9)))


def okna_mediana(c):
    """{напр: W} — медиана числа рабочих окон по трём последним снимкам обхода (ведущие и закрытые не считаются); снимков нет — {}."""
    ts = [r[0] for r in c.execute('SELECT DISTINCT t FROM snimki ORDER BY t DESC LIMIT ?', (SNIMKOV_W,))]
    po = {}
    for t in ts:
        for n, k in c.execute("SELECT napr, COUNT(*) FROM snimki WHERE t=? AND rol='rabochij' AND vid<>'zakryt' AND napr>0 GROUP BY napr", (t,)):
            po.setdefault(int(n), []).append(int(k))
    res = {}
    for n, v in po.items():
        v = v + [0] * (len(ts) - len(v))      # снимок без окон направления = 0 окон в нём
        res[n] = sorted(v)[len(v) // 2]
    return res


def po_napr(c, teper=None, zhivye=None):
    """{напр: dict(okna, t_min, popytok, istochnik, w, r)} по направлениям, где окна известны. w — норма на 3 ч, r — выдаваемые (общая функция s54: Q.dostupnye_po_napr)."""
    okna = okna_mediana(c)
    r = Q.dostupnye_po_napr(c, teper, zhivye if zhivye is not None else Q.zhivye_okna(c))
    out = {}
    for n, o in sorted(okna.items()):
        if o <= 0:
            continue
        t, k, ist = t_min(c, n, teper)
        out[n] = dict(okna=o, t_min=round(t, 1), popytok=k, istochnik=ist, w=norma(o, t), r=r.get(n, 0))
    return out


def stroka_svodki(st):
    """Одна строка «№N: R/W» по словарю po_napr только там, где R < W; дефицита нет — пусто."""
    return '; '.join(f'№{n}: {d["r"]}/{d["w"]}' for n, d in sorted(st.items()) if d['r'] < d['w'])
