"""Z2371 (p13): норма запаса выдаваемых задач на 3 ч вперёд — по статистике окон и активной длительности задач (ответ Астры T-20261231-zapas-zadach/astra-1/otvet.md §1).

Норма направления = min(max(W, ceil(W × 180 / T)), 2 × W, 12): формула Астры, потолок «не больше двойного числа окон» и общий потолок K=12 (слово директора 31.12 15:31).
W — число ЖИВЫХ рабочих окон, взявших задачи ЭТОГО направления за последние 3 ч (по снимку обхода окно не закрыто); медиана трёх последних снимков. Не окон всего и не окон по okna.yaml.
T — средняя АКТИВНАЯ длительность одной попытки, минут. Попытки короче N=2 мин (OTSECHKA_MIN) в среднее не берутся.
Попытка — пара vzyata → sdana одной Z и одного исполнителя; время «жду» (zhdet) вычитается; шаги (shag) и подъёмы (razbudil) между ними попытку не рвут; оборванные владения (освобождение, возврат, снятие, перевзятие, чужая сдача) и приёмки не берутся.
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
OTSECHKA_MIN = 2.0         # N: попытки короче N мин — мусор (взяла и тут же сдала/пустая), в T не берутся (параметр)
POTOLOK_NORMY = 12         # K: норма направления не больше K (слово директора 31.12 15:31)
MNOZH_OKNA = 2             # …и не больше 2 × W
SNIMKOV_W = 3              # W — медиана последних трёх обходов
OKNO_W_CH = 3              # W — окна, взявшие задачи направления за последние 3 ч
SHAGI_NE_RVUT = ('shag', 'razbudil')      # записи хода внутри попытки — попытку не обрывают


def popytki(c, napr=None, teper=None, chasov=OKNO_STAT_CH, otsechka=OTSECHKA_MIN):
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
            if d in SHAGI_NE_RVUT:
                continue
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
            dl = (konec - v['t']) / 60.0 - zhdu_min
            if dl >= otsechka:
                res.append(dl)
    return res


def srednee_obrezannoe(xs):
    """Среднее после обрезки выбросов по P10/P90 (значения за границами подтягиваются к границе); пусто — None."""
    if not xs:
        return None
    s = sorted(xs)
    n = len(s)
    lo, hi = s[int(0.1 * (n - 1))], s[int(math.ceil(0.9 * (n - 1)))]
    return sum(min(max(x, lo), hi) for x in s) / n


def t_min(c, napr, teper=None, otsechka=OTSECHKA_MIN):
    """→ (T мин, число попыток, источник): 'napr24' · 'napr7d' (мало за сутки) · 'vse7d' (мало и за неделю — все направления) · 'ocenka' (данных нет: 30 мин). Попытки короче otsechka мин не считаются."""
    for ist, n_, ch in (('napr24', napr, OKNO_STAT_CH), ('napr7d', napr, OKNO_STAT_RASHIR_CH), ('vse7d', None, OKNO_STAT_RASHIR_CH)):
        xs = popytki(c, n_, teper, ch, otsechka)
        if len(xs) >= MIN_POPYTOK or (ist == 'vse7d' and xs):
            return srednee_obrezannoe(xs), len(xs), ist
    return BEZ_DANNYH_MIN, 0, 'ocenka'


def norma(okna, t_minuty, gorizont=GORIZONT_MIN, potolok=POTOLOK_NORMY, mnozh=MNOZH_OKNA):
    """min(max(W, ceil(W × 180 / T)), 2 × W, 12); окон нет — 0. T ≤ 0 — как «нет данных» (30 мин)."""
    if not okna or okna <= 0:
        return 0
    t = t_minuty if t_minuty and t_minuty > 0 else BEZ_DANNYH_MIN
    f = max(int(okna), int(math.ceil(okna * gorizont / t - 1e-9)))
    return min(f, int(mnozh) * int(okna), int(potolok))


def okna_mediana(c, teper=None, chasov=OKNO_W_CH):
    """{напр: W} — W = число ЖИВЫХ рабочих окон, взявших (vzyata) задачи ЭТОГО направления за последние `chasov` ч до снимка; медиана трёх последних снимков обхода.
    Живое окно — рабочее, не закрытое по снимку; приёмки (…-priemka) не считаются. Снимков нет — {}; направление без взявших в снимке = 0 в нём."""
    t1 = int(teper) if teper is not None else None
    ts = [r[0] for r in c.execute('SELECT DISTINCT t FROM snimki' + (' WHERE t<=?' if t1 is not None else '') + ' ORDER BY t DESC LIMIT ?', ((t1,) if t1 is not None else ()) + (SNIMKOV_W,))]
    po = {}
    for t in ts:
        zhivye = {Q.kto_norm(r[0]) for r in c.execute("SELECT okno FROM snimki WHERE t=? AND rol='rabochij' AND vid<>'zakryt'", (t,))}
        vzyali = {}
        for n, kto, z in c.execute("SELECT napr, kto, z FROM sobytiya WHERE dejstvie='vzyata' AND napr>0 AND t>? AND t<=?", (t - int(chasov * 3600), t)):
            if not Q.PRIEMKA_RE.search(str(z)) and Q.kto_norm(kto) in zhivye:
                vzyali.setdefault(int(n), set()).add(Q.kto_norm(kto))
        for n, s in vzyali.items():
            po.setdefault(n, {})[t] = len(s)
    res = {}
    for n, d in po.items():
        v = sorted(d.get(t, 0) for t in ts)      # снимок, где направление никто не брал, = 0 окон в нём
        res[n] = v[len(v) // 2]
    return res


def po_napr(c, teper=None, zhivye=None):
    """{напр: dict(okna, t_min, popytok, istochnik, w, r)} по направлениям, где окна известны. w — норма на 3 ч, r — выдаваемые (общая функция s54: Q.dostupnye_po_napr)."""
    okna = okna_mediana(c, teper)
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
