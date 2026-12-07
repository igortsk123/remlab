"""«Пластилин» по стенам — после подтяжки и поиска формы (T-20261202-plastilin; план try-podtyazhka-sten-01 § 16–17; владелец TG 3398–3403, 02.12).

Слово владельца: красный вектор внизу не на линиях листа, «оно же не просто накладываться должно, а как пластилин двигаться».

  plastilin(plan, g, fit, R=None, Rp=None) → (план после — тот же объект, если ничего не сдвинуто; журнал {'steny': [...], 'svodka': {...}})

Чистая функция: план, лист и привязку не меняет, на диск не пишет. Числа и выключатель — `rules/plastilin.json`.
1. Для каждой стены вектора ищем СВОЮ линию листа: пара краёв полосы (края толщины стены, проёмы пропускаем) на чернилах; прямая задаётся смещением двух концов
   поперёк стены в пределах `plast_tol_m` (0,35 м, владелец TG 3428), поворот не больше `pl_ugol_grad`. Вторая такая линия рядом (почти как лучшая) — «неоднозначно», стена пары не даёт.
2. Стена уже на линии (смещение ≤ `pl_na_linii_px`) — опора, стоит. Остальные тянутся к своей линии; узел, в котором сходятся стены с найденными линиями, — на пересечении
   этих линий (МНК), с одной линией — вдоль её нормали.
3. Карта изгиба ПЛАНА — MLS (подобие, локально жёсткая) по парам «точка стены → точка её линии»; гнём весь план (концы стен, комнаты, мебель), не лист. Стена без линии не даёт пары
   и идёт за соседями по карте.
4. Сторож «форма сохраняется» (`podtyazhka.forma_iskazhenie`, § 16) против плана ДО шага, проёмы влезают в стену, чернил на стене не меньше, чем было; виновная стена откатывается
   (её пары снимаются, карта строится заново).
5. `vkl_pl_proem_bez_povorota` (T-20261203-14p, совет 163 п. 1): стена, у которой проём — большая часть длины, а своей полосы (замер подтяжки, `polosy`) и уверенной своей линии нет,
   Сторож формы откатил такую стену (длина, проём, форма) — запрет поворота с неё снимается и она считается как без правила.
   не поворачивается: слабую линию она не берёт, её концы получают один и тот же сдвиг поперёк неё (вдоль — свободно), так что она только едет вместе с соседями.
   Под-выключатель `pl_sledom_proem` (действует только вместе с основным): так же — стена с проёмом любой доли, идущая «следом» без своей полосы (совет 167): иначе общий узел с наклонной соседкой поворачивал её вопреки сдвигу «следом».
   Куски без проёма не запираем: запертый обрубок прятал поворот ведущей стены от сторожа формы.
   «Нет своей полосы» — замер полосы стену смотрел и покрытие мало или сплошной стены не нашлось (T-20261204-11, советы 184, 188): замер стену не смотрел — не «нет», правило не применяется (в журнале стены `bez_povorota_net`).
6. `pl_shirina_po_zameru` (T-20261203-14q, совет 179/180): стене, ширину которой уверенно измерила подтяжка (`polosy`), пластилин не берёт полосу шире `pl_shirina_ne_bolee` × замера:
   такая полоса выходит за измеренную грань и цепляет чужое (штриховку, соседнюю линию). Уже замера — как раньше. Замер двумя линиями (`kontur`) берётся только с покрытием
   ≥ `bezupr_pokrytie_min` (с пропусками это часто чужие линии: рамка подписи плюс грань стены). Замер, при котором не проходит ни одна ширина поиска
   (предел уже самой узкой из `pl_tolshchiny` × толщина стены), неправдоподобен: его не берём, стена считается как без правила (совет 184 п. 4, 189; в записи `shirina_net`).
7. `pl_pryamaya_vmeste` (T-20261203-14z, совет 172): «горб» на прямой. Куски одной прямой с общим узлом (угол ≤ `pl_pryamaya_ugol_grad`, толщина того же порядка): средний кусок хочет
   уйти поперёк дальше `pl_pryamaya_dopusk_cm`, а по обе стороны от него куски стоят на своих линиях (или заморожены человеком) — стоит вся группа: общий узел не «садится посередине»,
   косых кусков нет. Прочее расхождение (крайний кусок, наклон, дуга) не трогаем: лист там и правда под углом. Общий сдвиг на группу не навязываем — с 14p и шириной он давал каскад откатов.
8. `vkl_pl_pryamoe_ostaetsya` (T-20261207-04, владелец TG 3875/3877): прямая остаётся прямой. Сначала шаг считается как обычно; порчи прямых нет — итог он же. Есть — шаг считается заново: стена только переезжает поперёк себя (угол прежний, косая остаётся косой), куски одной прямой
   едут вместе, примыкания держатся. Стена, чья линия листа требует поворота, и цепочка, куски которой хотят в разные стороны, возвращаются на свою линию «до пластилина» (вдоль себя могут удлиниться
   за соседом). Узлы решаются с этими условиями как жёсткими (`_reshit_pryamo`); затем сторож `pryamye_linii.narusheniya` против входа шага: порча всё же есть — узлы виновных стен не двигаются вовсе."""
from __future__ import annotations

import copy
import json
import math
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RULES_PATH = HERE / 'rules' / 'plastilin.json'
UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}


def load_rules(path=None) -> dict:
    return json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))


def vklyucheno(R: dict) -> bool:
    return R.get('vkl_plastilin') is True


def _pt():
    import podtyazhka
    return podtyazhka


def _pryamo():
    import pryamye_linii
    return pryamye_linii


def _bilinear(dt, x, y):
    """значения dt в дробных точках (x, y); вне листа — большое."""
    h, w = dt.shape
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    ok = (x >= 0) & (x <= w - 1) & (y >= 0) & (y <= h - 1)
    xc, yc = np.clip(x, 0, w - 1.001), np.clip(y, 0, h - 1.001)
    x0, y0 = np.floor(xc).astype(int), np.floor(yc).astype(int)
    fx, fy = xc - x0, yc - y0
    v = (dt[y0, x0] * (1 - fx) * (1 - fy) + dt[y0, x0 + 1] * fx * (1 - fy) + dt[y0 + 1, x0] * (1 - fx) * fy + dt[y0 + 1, x0 + 1] * fx * fy)
    return np.where(ok, v, 1e3)


class _Stena:
    """стена в пикселях листа: концы p0, p1, ось u, нормаль n, толщина t_px, выборки t (доли длины, без проёмов)."""

    def __init__(self, w, wcm, opens, topx, s, k, R):
        self.id = w.get('id')
        P = np.asarray(topx([wcm[0], wcm[1]]), float)
        self.p0, self.p1 = P[0], P[1]
        self.L = float(np.hypot(*(self.p1 - self.p0)))
        self.u = (self.p1 - self.p0) / max(self.L, 1e-9)
        self.n = np.array([-self.u[1], self.u[0]])
        tu = float(w.get('thickness_px') or 0.0) if w.get('thickness_px_ok') else 0.0
        tu = tu or float(w.get('thickness') or 0.0)
        tcm = tu * k if tu else 12.0                                   # толщина в см: измеренная по листу, иначе по плану, иначе 12
        self.t_px = max(float(R['pl_tolshchina_min_px']), tcm * s)
        Lcm = float(np.hypot(*(wcm[1] - wcm[0])))
        n_s = min(max(8, int(self.L / float(R['pl_shag_px']))), int(R.get('pl_vyborok_max') or 10 ** 9))      # потолок выборок: на большом фото счёт ∝ s³ (ч. 0, 1wRz)
        t = np.linspace(float(R['pl_kraj_dolya']), 1.0 - float(R['pl_kraj_dolya']), n_s)
        keep = np.ones(n_s, bool)
        for off, wd in opens or []:
            lo, hi = (off - R['pl_proem_zapas_cm']) / max(Lcm, 1e-9), (off + wd + R['pl_proem_zapas_cm']) / max(Lcm, 1e-9)
            keep &= ~((t >= lo) & (t <= hi))
        self.t = t[keep]
        self.Lcm = Lcm


def _cena(dt, st, da, db, tpx, cap):
    """cena [len(da), len(db)] — среднее по выборкам усечённого расстояния до чернил на обоих краях полосы толщины tpx со смещениями концов da, db (px); + доля выборок с обоими краями на чернилах."""
    t = st.t[None, None, :]
    d = da[:, None, None] * (1 - t) + db[None, :, None] * t
    px = st.p0[0] + st.u[0] * st.L * t + st.n[0] * (d)
    py = st.p0[1] + st.u[1] * st.L * t + st.n[1] * (d)
    c = 0.0
    both = np.ones(px.shape, bool)
    for e in (-0.5, 0.5):
        v = _bilinear(dt, px + st.n[0] * tpx * e, py + st.n[1] * tpx * e)
        c = c + np.minimum(v, cap)
        both &= v <= 1.8
    return (c / 2.0).mean(-1), both.mean(-1)


class SrokIstek(Exception):
    """срок шага `pl_srok_s` вышел (T-20261202-14 ч. 0: проба 1wRz упала по сроку задачи 2401 с — пластилин шёл 27 мин)."""


def _shirina_zamera(row, Rp):
    """ширина стены (см), уверенно измеренная полосой подтяжки, или None. row — запись стены из журнала подтяжки. Уверенно: замер прошёл все проверки (есть `prosli` или взят ступенью 2
    и причина — не «полоса: …»), опора ОБЕИХ граней и покрытие не ниже порогов самой подтяжки. Что стену потом не двинули (сверка формы, чернила, площадь), замеру не мешает.
    Форма `kontur` (две линии пера) собирается и из чужих линий — рамка подписи плюс грань соседней стены (№ 35 w16, T-20261204-16): ей покрытие нужно как у безупречной полосы, `bezupr_pokrytie_min`."""
    z = row.get('polosa_zamer') or {}
    op = z.get('opora') or ()
    if not z.get('W_cm') or not (z.get('prosli') or row.get('stupen') == 2) or str(row.get('prichina') or '').startswith('полоса:'):
        return None
    pokrytie_min = float(Rp['bezupr_pokrytie_min' if z.get('forma') == 'kontur' else 'polosa_pokrytie_min'])
    if len(op) != 2 or min(op) < float(Rp['polosa_opora_min']) or float(z.get('pokrytie') or 0.0) < pokrytie_min:
        return None
    return float(z['W_cm'])


def _predely_shiriny(polosy, li, R, Rp):
    """{id стены уровня li: наибольшая ширина полосы пластилина, см}; выключатель ВЫКЛ — пусто."""
    if R.get('pl_shirina_po_zameru') is not True:
        return {}
    k = float(R['pl_shirina_ne_bolee'])
    out = {r.get('id'): _shirina_zamera(r, Rp) for r in polosy or [] if r.get('uroven', 0) == li}
    return {wid: k * w for wid, w in out.items() if w is not None}


def nayti_liniyu(dt, st, s, R, srok=None, t_max=None):
    """своя линия стены → {'da','db' (px, вдоль нормали st.n), 'cena','dolya','cena0','dolya0','status'}; status: 'na_linii'|'tyanetsya'|'nejasno'|'net_linii'|'korotkaya'.
    t_max — наибольшая ширина полосы, px (замер подтяжки, `_predely_shiriny`); None — без предела. Предел уже самой узкой ширины поиска — замер неправдоподобен: не берём (`shirina_net` в записи)."""
    if st.L < float(R['pl_dlina_min_m']) * 100.0 * s or len(st.t) < 5:
        return {'status': 'korotkaya'}
    tol = float(R['plast_tol_m']) * 100.0 * s
    sh = float(R['pl_setka_px'])
    gr = np.arange(-tol, tol + 1e-6, sh)
    nh = int(R.get('pl_setka_n_max') or 0)
    if nh and len(gr) > 2 * nh + 1:                               # потолок сетки смещений: большое фото — шаг крупнее 1 px (тот же ~1,4 см, что у листа 1280×960), счёт ∝ G²
        gr = np.linspace(-tol, tol, 2 * nh + 1)
    tp = st.t_px
    best = None
    c_zapret = None                                           # лучшая цена среди полос с толщиной вне допуска (владелец TG 3432: ±40 %)
    dop = float(R['plast_tolshchina_dop'])
    c_shire = None                                            # лучшая цена среди полос шире замера (pl_shirina_po_zameru)
    zamer_net = {}
    if t_max is not None:                                     # замер, запрещающий ВСЕ ширины поиска, — не уверенный (совет 184 п. 4, 189): числа новых нет, самая узкая — из pl_tolshchiny
        uzhe = tp * min(float(kt) for kt in R['pl_tolshchiny'] if abs(float(kt) - 1.0) <= dop + 1e-9)
        if uzhe > t_max + 1e-6:
            zamer_net = {'shirina_net': 'замер неправдоподобен: предел уже самой узкой полосы поиска', 'predel_net_cm': round(t_max / s, 1), 'uzhe_cm': round(uzhe / s, 1)}
            t_max = None
    for kt in R['pl_tolshchiny']:
        if srok is not None:
            srok('поиск линии, стена %s' % st.id)
        cena, dol = _cena(dt, st, gr, gr, tp * float(kt), float(R['pl_cap_px']))
        cena = cena + float(R['pl_shtraf_smeshcheniya']) * (np.abs(gr)[:, None] + np.abs(gr)[None, :]) / max(tol, 1.0)
        ia, ib = np.unravel_index(np.argmin(cena), cena.shape)
        if abs(float(kt) - 1.0) > dop + 1e-9:
            if c_zapret is None or cena[ia, ib] < c_zapret:
                c_zapret = float(cena[ia, ib])
            continue
        if t_max is not None and tp * float(kt) > t_max + 1e-6:
            if c_shire is None or cena[ia, ib] < c_shire:
                c_shire = float(cena[ia, ib])
            continue
        if best is None or cena[ia, ib] < best[0]:
            best = (float(cena[ia, ib]), float(dol[ia, ib]), gr[ia], gr[ib], cena, dol, float(kt))
    c, dl, da, db, cena, dol, kt = best
    otsev = c_zapret is not None and c_zapret < c - float(R['pl_otsev_zapas'])   # полоса не той толщины легла бы лучше — отсеяна по толщине
    shirina = zamer_net if t_max is None else {'t_max_cm': round(t_max / s, 1), 'otsev_shiriny': c_shire is not None and c_shire < c}     # otsev_shiriny: без предела выиграла бы полоса шире замера
    ip = int(np.argmin(np.diag(cena)))                         # параллельный перенос (оба конца одинаково) — если не хуже поворота на запас: направление стены не трогаем без нужды
    if float(cena[ip, ip]) <= c + float(R['pl_parallel_zapas']):
        c, dl, da, db = float(cena[ip, ip]), float(dol[ip, ip]), gr[ip], gr[ip]
    i0 = int(np.argmin(np.abs(gr)))
    c0, d0 = float(cena[i0, i0]), float(dol[i0, i0])
    ang = math.degrees(math.atan2(abs(db - da), st.L))
    out = {'da': float(da), 'db': float(db), 'cena': round(c, 3), 'dolya': round(dl, 3), 'cena0': round(c0, 3), 'dolya0': round(d0, 3), 'ugol_grad': round(ang, 2), 'kt': kt, 'otsev_tolshchina': bool(otsev), **shirina}
    if dl < float(R['pl_dolya_min']) or c > float(R['pl_cena_max_px']):
        return dict(out, status='net_linii')
    if ang > float(R['pl_ugol_grad']) and abs(db - da) > float(R['pl_ugol_px']):
        return dict(out, status='net_linii', prichina='угол линии больше предела')
    # вторая линия: лучший минимум дальше pl_vtoraya_px от лучшего (по среднему смещению)
    m = (da + db) / 2.0
    sred = (gr[:, None] + gr[None, :]) / 2.0
    far = np.abs(sred - m) > float(R['pl_vtoraya_px'])
    if far.any():
        c2 = float(np.min(np.where(far, cena, 1e9)))
        if c2 <= c + float(R['pl_vtoraya_zapas']) and True:
            ia2, ib2 = np.unravel_index(np.argmin(np.where(far, cena, 1e9)), cena.shape)
            if float(dol[ia2, ib2]) >= float(R['pl_dolya_min']):
                m2 = (gr[ia2] + gr[ib2]) / 2.0
                if abs(abs(m) - abs(m2)) <= float(R['pl_ravnye_px']):        # две равные кандидатки — стену не двигаем (владелец TG 3428)
                    return dict(out, status='nejasno', vtoraya=round(c2, 3), vtoraya_px=round(abs(m2), 2))
                if abs(m2) < abs(m):                                         # две кандидатки — берём ближнюю (владелец TG 3428)
                    da, db, c, dl = float(gr[ia2]), float(gr[ib2]), c2, float(dol[ia2, ib2])
                    out.update(da=float(da), db=float(db), cena=round(c, 3), dolya=round(dl, 3), vtoraya=round(c2, 3), vtoraya_px=round(abs(m), 2))     # соперница — прежняя лучшая
                else:
                    out.update(vtoraya=round(c2, 3), vtoraya_px=round(abs(m2), 2))
    if abs(da) <= float(R['pl_na_linii_px']) and abs(db) <= float(R['pl_na_linii_px']):
        return dict(out, status='na_linii', da=0.0, db=0.0)
    if d0 >= float(R['pl_uzhe_dolya']) and c0 <= c + float(R['pl_uzhe_zapas']):
        return dict(out, status='na_linii', da=0.0, db=0.0)
    return dict(out, status='tyanetsya')


def _geo(plan, fit, R):
    PT = _pt()
    import tolshchina as TL
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    topx, s = TL.to_px_fn(fit)
    out = []
    for li, lv in enumerate(plan.get('levels') or []):
        walls, wcm, opens = PT._level_geom(lv, k)
        out.append((li, walls, wcm, opens))
    return k, topx, s, out


def _dt(g):
    PT = _pt()
    return PT.ink_dt(g)


def _uzly(items, cl):
    """узлы: концы стен ближе cl (см) — один узел. → (список центров [m,2] см, {(i, 0|1): индекс узла})."""
    cent, idx = [], {}
    for i, (a, b) in enumerate(items):
        for e, p in ((0, a), (1, b)):
            j = next((q for q, c in enumerate(cent) if float(np.hypot(*(c - p))) <= cl), None)
            if j is None:
                cent.append(p.copy())
                j = len(cent) - 1
            idx[(i, e)] = j
    return np.array(cent), idx


def _tochki(pair, st, wcm_i, topx_inv):
    pass


def _dolya_proema(opens_i, Lcm):
    """доля длины стены (см), занятая проёмами [(offset, width)]; наложившиеся не считаются дважды."""
    tot = konec = 0.0
    for a, b in sorted((off, off + wd) for off, wd in opens_i or []):
        a, b = max(a, konec, 0.0), min(b, Lcm)
        if b > a:
            tot += b - a
            konec = b
    return tot / max(Lcm, 1e-9)


NE_MERENO = 'не мерено — правило не применено'


def _pokrytie_polosy(zapis):
    """покрытие своей полосы по записи стены из журнала подтяжки. None — замер полосы стену не смотрел (нет polosa_zamer). Смотрел и сплошной стены не нашёл («мало столбцов», «полосы нет») —
    числа в записи нет, это 0.0. Смотрим на polosa_zamer, а не на prichina: причину потом переписывают («вместе с соосной», «вычислена по соседям»), запись замера остаётся."""
    z = zapis.get('polosa_zamer')
    return None if z is None else float(z.get('pokrytie') or 0.0)


def _net_polosy(r, wid, R, pokrytie):
    """своей полосы у стены нет: замер полосы стену смотрел и покрытие pokrytie[wid] < pl_proem_pokrytie_polosy. Не смотрел (None) — не «нет» (нет данных — статус, а не действие): False и причина в журнале стены."""
    p = pokrytie.get(wid)
    if p is None:
        r['bez_povorota_net'] = NE_MERENO
        return False
    return float(p) < float(R['pl_proem_pokrytie_polosy'])


def _bez_povorota(nl, sts, opens, R, pokrytie):
    """номера стен, которым не меняем угол: проём длиннее pl_proem_bolshe стены И полосы подтяжки нет (`_net_polosy`: замер смотрел, pokrytie {id: доля} мало)
    И нет уверенной своей линии (нет линии или доля чернил на ней < pl_proem_dolya_linii). Слабую линию, к которой такая стена тянулась бы, снимаем. Стены человека ('zamorozhena') не касаемся."""
    out = set()
    for i, r in enumerate(nl):
        if r['status'] == 'zamorozhena' or _dolya_proema(opens.get(i), sts[i].Lcm) <= float(R['pl_proem_bolshe']):
            continue
        if r['status'] != 'net_linii' and float(r.get('dolya') or 0.0) >= float(R['pl_proem_dolya_linii']):
            continue
        if not _net_polosy(r, sts[i].id, R, pokrytie):
            continue
        out.add(i)
        r['bez_povorota'] = True
        if r['status'] == 'tyanetsya':
            r.update(status='net_linii', status_linii='tyanetsya', prichina='проём без своей полосы: угол не меняем')
    return out


def _derzhat_ugol(smesh, A, lam, idx, wcm, lock, zhestko=()):
    """смещения узлов, при которых стены lock не поворачиваются: (d_b − d_a)·n = 0, а у узлов zhestko [(узел, нормаль, см)] смещение поперёк — заданное. Ближайшие к найденным по весу линий узла (A + λ): узел со своей линией поперёк стены стоит на ней, узел без неё едет за ним."""
    uzly = sorted({idx[(i, e)] for i in lock for e in (0, 1)} | {j for j, _nn, _v in zhestko})
    poz = {j: q for q, j in enumerate(uzly)}
    m, c = 2 * len(uzly), len(lock) + len(zhestko)
    K = np.zeros((m, m))
    C = np.zeros((c, m))
    d0 = np.concatenate([smesh[j] for j in uzly])
    for j, q in poz.items():
        K[2 * q:2 * q + 2, 2 * q:2 * q + 2] = A[j] + lam * np.eye(2)
    for row, i in enumerate(sorted(lock)):
        u = wcm[i][1] - wcm[i][0]
        nn = np.array([-u[1], u[0]]) / max(float(np.hypot(*u)), 1e-9)
        for e, znak in ((0, -1.0), (1, 1.0)):
            q = poz[idx[(i, e)]]
            C[row, 2 * q:2 * q + 2] += znak * nn
    v = np.zeros(c)
    for row, (j, nn, znach) in enumerate(zhestko, len(lock)):
        C[row, 2 * poz[j]:2 * poz[j] + 2] = nn
        v[row] = znach
    kkt = np.block([[K, C.T], [C, np.zeros((c, c))]])
    d = np.linalg.lstsq(kkt, np.concatenate([K @ d0, v]), rcond=None)[0][:m]
    out = smesh.copy()
    out[uzly] = d.reshape(-1, 2)
    return out


def _pryamye(walls, wcm, sts, idx, R):
    """группы кусков одной прямой [[номер самой длинной, …]]: общий узел (цепочкой), угол к самой длинной ≤ pl_pryamaya_ugol_grad (дуга цепочкой не набирается),
    толщины отличаются не больше чем в pl_pryamaya_tolshchina раз (иначе это разные полосы листа)."""
    ang = [math.degrees(math.atan2(*(w[1] - w[0])[::-1])) % 180.0 for w in wcm]
    po_dline = sorted(range(len(walls)), key=lambda i: -float(np.hypot(*(wcm[i][1] - wcm[i][0]))))
    vzyaty, out = set(), []
    for i in po_dline:
        if i in vzyaty:
            continue
        m = [i]
        vzyaty.add(i)
        while True:
            uzly = {idx[(a, e)] for a in m for e in (0, 1)}
            new = [j for j in po_dline if j not in vzyaty and {idx[(j, 0)], idx[(j, 1)]} & uzly
                   and abs((ang[i] - ang[j] + 90.0) % 180.0 - 90.0) <= float(R['pl_pryamaya_ugol_grad'])
                   and max(sts[i].t_px, sts[j].t_px) <= min(sts[i].t_px, sts[j].t_px) * float(R['pl_pryamaya_tolshchina'])]
            if not new:
                break
            m += new
            vzyaty.update(new)
        if len(m) > 1:
            out.append(m)
    return out


def _reshit_pryamuyu(m, nl, sts, walls, wcm, topx, R):
    """«горб» на прямой из кусков m: кусок обоими концами хочет уйти поперёк дальше pl_pryamaya_dopusk_cm (см плана) в одну сторону, а и до, и после него вдоль прямой есть куски,
    стоящие на месте (хотения в допуске, или стена человека). → решение 'stoit' для всей группы; горба нет — None (группу не трогаем)."""
    ref = m[0]
    u = (wcm[ref][1] - wcm[ref][0]) / max(float(np.hypot(*(wcm[ref][1] - wcm[ref][0]))), 1e-9)
    nn, _ = _n_cm(sts[ref], wcm[ref], topx)
    dop = float(R['pl_pryamaya_dopusk_cm'])
    golosa, na_meste, hotyat, v = [], [], [], []
    for i in m:
        r = nl[i]
        t = float(((wcm[i][0] + wcm[i][1]) / 2.0 - wcm[ref][0]) @ u)
        if r['status'] == 'zamorozhena':
            na_meste.append(t)
        if r['status'] not in ('na_linii', 'tyanetsya'):
            continue
        ni, cm_px = _n_cm(sts[i], wcm[i], topx)
        znak = 1.0 if float(ni @ nn) >= 0 else -1.0
        golosa.append(i)
        dv = [znak * r['da'] * cm_px, znak * r['db'] * cm_px]
        v += dv
        if max(abs(x) for x in dv) <= dop:
            na_meste.append(t)
        elif min(dv) > dop or max(dv) < -dop:
            hotyat.append(t)
    if not any(any(q < t for q in na_meste) and any(q > t for q in na_meste) for t in hotyat):
        return None
    return {'steny': [walls[i].get('id') for i in m], 'nomera': m, 'golosa': golosa, 'n': nn, 'p0': wcm[ref][0], 'razmah_cm': round(float(max(v) - min(v)), 1), 'resh': 'stoit'}


def _po_pryamoj(G, nl):
    """группа стоит: хотения кусков обнуляются; хотевшие ехать — status 'gruppa_stoit' (нулевая цель узла)."""
    for i in G['nomera']:
        nl[i]['pryamaya'] = G['nomer']
        nl[i]['pryamaya_resh'] = G['resh']
    for i in G['golosa']:
        r = nl[i]
        if not (r['da'] or r['db']):
            continue
        r.update(da_svoj=float(r['da']), db_svoj=float(r['db']), status_do_pryamoj=r['status'], da=0.0, db=0.0,
                 status='na_linii' if r['status'] == 'na_linii' else 'gruppa_stoit')


def _uzly_pryamyh(pryamye, cent, idx):
    """[(узел, нормаль, см)] — каждый узел группы стоит на прямой самой длинной её стены. Общий узел двух соосных групп (разные толщины) держит та, что длиннее (раньше в списке)."""
    out, est = [], []
    for G in pryamye:
        for j in sorted({idx[(i, e)] for i in G['nomera'] for e in (0, 1)}):
            if any(q == j and abs(float(n_ @ G['n'])) > 0.99 for q, n_ in est):
                continue
            est.append((j, G['n']))
            out.append((j, G['n'], float((G['p0'] - cent[j]) @ G['n'])))
    return out


def _mls(X, a, b, eps, alpha):
    import vypryamlenie as VYP
    return VYP._mls(np.asarray(X, float), a, b, eps, alpha, 'podobie', 0.0)


def _pryamye_s_predelom(plan, fit, R, Rp, polosy):
    """прямые из кусков (`_pryamye`), где хотя бы у одного куска есть предел ширины: [(уровень, номера, id, точка и нормаль самой длинной, см)]."""
    k, topx, s, geo = _geo(plan, fit, R)
    out = []
    for li, walls, wcm, opens in geo:
        if len(walls) < 3:
            continue
        shir = _predely_shiriny(polosy, li, R, Rp)
        if not shir:
            continue
        sts = [_Stena(walls[i], wcm[i], opens.get(i), topx, s, k, R) for i in range(len(walls))]
        _cent, idx = _uzly([(w[0], w[1]) for w in wcm], float(R['pl_uzel_cm']))
        for m in _pryamye(walls, wcm, sts, idx, R):
            ids = [walls[i].get('id') for i in m]
            if not set(ids) & set(shir):
                continue
            u = wcm[m[0]][1] - wcm[m[0]][0]
            u = u / max(float(np.hypot(*u)), 1e-9)
            out.append((li, m, ids, wcm[m[0]][0], np.array([-u[1], u[0]])))
    return out


def _razmah_pryamoj(plan, fit, R, pr):
    """на сколько см куски прямой расходятся поперёк неё: разброс концов всех кусков по нормали самой длинной (по входу)."""
    li, m, _ids, p0, n = pr
    _k, _topx, _s, geo = _geo(plan, fit, R)
    wcm = next(g_[2] for g_ in geo if g_[0] == li)
    v = [float((wcm[i][e] - p0) @ n) for i in m for e in (0, 1)]
    return max(v) - min(v)


def _shirina_ne_gnet(res, plan, g, fit, R, Rp, bez, srok, polosy):
    """Предел ширины не должен гнуть прямую (T-20261204-18 п. 6, N10: предел был только у одного из двух кусков нижней стены — он уехал вверх, сосед вниз, стена вышла косой).
    Прямая из кусков, расходящаяся поперёк с пределом больше, чем без него (на pl_pryamaya_dopusk_cm), остаётся без предела."""
    gruppy = _pryamye_s_predelom(plan, fit, R, Rp, polosy)
    if not gruppy:
        return res

    def prohod(R_, polosy_):
        zh = {'steny': [], 'svodka': {'vsego': 0, 'na_linii_do': 0, 'na_linii_posle': 0, 'opory': 0, 'tyanetsya': 0, 'bez_linii': 0, 'nejasno': 0, 'otkat': 0}}
        return _plastilin_telo(plan, g, fit, R_, Rp, bez, zh, srok, polosy_)

    bez_predela = prohod(dict(R, pl_shirina_po_zameru=False), polosy)
    dop = float(R['pl_pryamaya_dopusk_cm'])
    gnet = lambda r: [pr for pr in gruppy if _razmah_pryamoj(r[0], fit, R, pr) > _razmah_pryamoj(bez_predela[0], fit, R, pr) + dop]  # noqa: E731
    plohie = gnet(res)
    if not plohie:
        res[1]['svodka']['shirina_gnet'] = []
        return res
    snyat = {(pr[0], w) for pr in plohie for w in pr[2]}
    polosy2 = [dict(r, polosa_zamer=dict(r['polosa_zamer'], W_cm=None)) if r.get('polosa_zamer') and (r.get('uroven', 0), r.get('id')) in snyat else r for r in polosy or []]
    res2 = prohod(R, polosy2)
    if gnet(res2):                       # всё ещё гнёт (узлы связывают прямые) — весь лист без предела
        res2 = bez_predela
        res2[1]['svodka']['shirina_gnet_ves_list'] = True
    res2[1]['svodka']['shirina_gnet'] = [pr[2] for pr in plohie]
    return res2


def plastilin(plan, g, fit, R=None, Rp=None, bez=(), chasy=time.monotonic, polosy=None):
    """См. модуль. bez — id стен, которые не трогаем (двигал человек); polosy — записи стен из журнала подтяжки ({'id','uroven','polosa_zamer':{'pokrytie'}}), нужны только правилу стен-проёмов. → (план, журнал).
    Срок шага `pl_srok_s` (с, 0 — без срока): вышел — откат, план — ТОТ ЖЕ объект, что вошёл, в журнале svodka.srok_istek (чистая функция: на диск не пишет, запись — у вызывающего)."""
    R = R or load_rules()
    zh = {'steny': [], 'svodka': {'vsego': 0, 'na_linii_do': 0, 'na_linii_posle': 0, 'opory': 0, 'tyanetsya': 0, 'bez_linii': 0, 'nejasno': 0, 'otkat': 0}}
    if not vklyucheno(R):
        zh['svodka']['vyklyucheno'] = True
        return plan, zh
    srok_s = float(R.get('pl_srok_s') or 0.0)
    t0 = chasy()
    etap = ['start']

    def srok(chto):
        etap[0] = chto
        if chasy() - t0 > srok_s:
            raise SrokIstek(chto)
    def prohod(R_, zh_):
        res = _plastilin_telo(plan, g, fit, R_, Rp, bez, zh_, srok if srok_s > 0 else None, polosy)
        if R_.get('pl_shirina_po_zameru') is True:
            res = _shirina_ne_gnet(res, plan, g, fit, R_, Rp, bez, srok if srok_s > 0 else None, polosy)
        return res
    try:
        res = prohod(dict(R, vkl_pl_pryamoe_ostaetsya=False), zh)
        if R.get('vkl_pl_pryamoe_ostaetsya') is True and res[0] is not plan:
            porcha = _pryamo().schet(plan, res[0], _geo(plan, fit, R)[2], R)
            if porcha['krivyh']:                          # обычный проход гнёт прямые — считаем заново с прямизной как условием
                zh = {'steny': [], 'svodka': dict.fromkeys(('vsego', 'na_linii_do', 'na_linii_posle', 'opory', 'tyanetsya', 'bez_linii', 'nejasno', 'otkat'), 0)}
                res = prohod(R, zh)
                res[1]['svodka']['pryamoe_bez_pravila_krivyh'] = porcha['krivyh']
        return res
    except SrokIstek:
        sv = dict(zh['svodka'])
        sv.update(srok_istek=True, srok_s=srok_s, proshlo_s=round(chasy() - t0, 1), etap=etap[0], otkat_celikom=True, tyanetsya=0, otkat=0, na_linii_posle=sv.get('na_linii_do', 0))
        return plan, {'steny': [], 'svodka': sv, 'srok_istek': True}


def _plastilin_telo(plan, g, fit, R, Rp, bez, zh, srok, polosy=None):
    import tolshchina as TL
    PT = _pt()
    Rp = Rp or PT.load_rules()
    k, topx, s, geo = _geo(plan, fit, R)
    dt = _dt(g)
    cl = float(R['pl_uzel_cm'])
    zapret = set(bez or ())
    plan1 = plan
    for li, walls, wcm, opens in geo:
        n = len(walls)
        if n < 3:
            continue
        sts = [_Stena(walls[i], wcm[i], opens.get(i), topx, s, k, R) for i in range(n)]
        shir = _predely_shiriny(polosy, li, R, Rp)
        nl = [nayti_liniyu(dt, st, s, R, srok, t_max=None if walls[i].get('id') not in shir else shir[walls[i].get('id')] * s)
              if walls[i].get('id') not in zapret else {'status': 'zamorozhena'} for i, st in enumerate(sts)]
        if R.get('pl_shirina_po_zameru') is True:
            zh['svodka']['otsev_shiriny'] = zh['svodka'].get('otsev_shiriny', 0) + sum(1 for r in nl if r.get('otsev_shiriny'))
            zh['svodka']['shirina_net'] = zh['svodka'].get('shirina_net', 0) + sum(1 for r in nl if r.get('shirina_net'))
        lock = set()
        if R.get('vkl_pl_proem_bez_povorota') is True:
            pokr = {s_.get('id'): _pokrytie_polosy(s_) for s_ in polosy or [] if s_.get('uroven', 0) == li}
            lock = _bez_povorota(nl, sts, opens, R, pokr)
            zh['svodka']['bez_povorota'] = zh['svodka'].get('bez_povorota', 0) + len(lock)
        cent, idx = _uzly([(w[0], w[1]) for w in wcm], cl)
        pryamye, gruppy = [], []
        if R.get('pl_pryamaya_vmeste') is True:         # куски одной прямой с общим узлом — одно решение (до «следом»: наружу уходит уже согласованный сдвиг)
            gruppy = _pryamye(walls, wcm, sts, idx, R)
            for m in gruppy:
                G = _reshit_pryamuyu(m, nl, sts, walls, wcm, topx, R)
                if G is None:
                    continue
                G['nomer'] = len(pryamye)
                _po_pryamoj(G, nl)
                pryamye.append(G)
        if R.get('pl_sled') is True:
            _sledom(nl, sts, walls, s, R)
        if R.get('vkl_pl_proem_bez_povorota') is True and R.get('pl_sledom_proem') is True:       # «следом» с проёмом без своей полосы: сдвиг соседа — без поворота от общего узла
            for i, r in enumerate(nl):
                if i not in lock and r['status'] == 'sledom' and _dolya_proema(opens.get(i), sts[i].Lcm) > 0 and _net_polosy(r, sts[i].id, R, pokr):
                    lock.add(i)
                    r['bez_povorota'] = r['bez_povorota_sledom'] = True      # sledom — чтобы в журнале было видно, что сделало расширение
                    zh['svodka']['bez_povorota'] += 1
        if R.get('vkl_pl_proem_bez_povorota') is True:
            zh['svodka']['bez_povorota_ne_mereno'] = zh['svodka'].get('bez_povorota_ne_mereno', 0) + sum(1 for r in nl if r.get('bez_povorota_net'))
        sv = zh['svodka']
        sv['vsego'] += n
        sv['na_linii_do'] += sum(1 for r in nl if r['status'] == 'na_linii')
        sv['nejasno'] += sum(1 for r in nl if r['status'] == 'nejasno')
        sv['bez_linii'] += sum(1 for r in nl if r['status'] in ('net_linii', 'korotkaya', 'zamorozhena'))
        sv['otsev_tolshchina'] = sum(1 for r in nl if r.get('otsev_tolshchina'))     # кандидаток отсеяно по толщине (владелец TG 3432)
        otkat = {}
        derzhim, porcha = set(), []                      # vkl_pl_pryamoe_ostaetsya: узлы, возвращённые на место, и найденная порча прямых (последнего круга)
        pryam = None
        if R.get('vkl_pl_pryamoe_ostaetsya') is True:    # желания стен приводятся к тем, что не гнут прямых (один раз: от круга сторожа формы они не меняются)
            pryam = _zhelaniya_pryamyh(nl, sts, walls, wcm, topx, R)
        topx_f = topx
        for krug in range(int(R['pl_otkat_max']) + 1):
            if srok is not None:
                srok('карта и сторож формы, круг %d' % krug)
            # цели узлов: стены с линией (na_linii — нулевое смещение, опора; tyanetsya — к линии)
            A = [np.zeros((2, 2)) for _ in cent]
            bvec = [np.zeros(2) for _ in cent]
            nw = [0] * len(cent)
            for i, r in enumerate(nl):
                if r['status'] not in ('na_linii', 'tyanetsya', 'sledom', 'gruppa_stoit') or walls[i].get('id') in otkat:
                    continue
                st = sts[i]
                nn, cm_px = _n_cm(st, wcm[i], topx)
                for e, dpx in ((0, r['da']), (1, r['db'])):
                    j = idx[(i, e)]
                    wt = float(R['pl_sled_ves']) if r['status'] == 'sledom' else 1.0
                    A[j] += wt * np.outer(nn, nn)
                    bvec[j] += wt * nn * (dpx * cm_px)
                    nw[j] += 1
            lam = float(R['pl_lambda_uzla'])
            smesh = np.zeros_like(cent)
            imeet = np.zeros(len(cent), bool)
            for j in range(len(cent)):
                if nw[j] == 0:
                    continue
                M = A[j] + lam * np.eye(2)
                d = np.linalg.solve(M, bvec[j])
                lim = float(R['plast_tol_m']) * 100.0 * float(R['pl_uzel_predel'])
                nd = float(np.hypot(*d))
                if nd > lim:
                    d = d * lim / nd
                smesh[j] = d
                imeet[j] = True
            if not imeet.any() or not np.any(np.hypot(*smesh.T) > 0.5):
                break
            if R.get('pl_garmonika') is True:                # узлы без своих линий идут за соседями по стенам (среднее по соседям: короткая стена у сдвинутого угла едет, а не поворачивается)
                smesh = _garmonika(len(cent), idx, n, smesh, imeet)
            zhestko = _uzly_pryamyh([G for G in pryamye if G['resh'] != 'otpushchena'], cent, idx)
            if lock or zhestko:                              # проём без своей полосы: оба конца — один сдвиг поперёк; куски одной прямой: узлы на ней; остальные свободные узлы заново идут за соседями
                smesh = _derzhat_ugol(smesh, A, lam, idx, wcm, lock, zhestko)
                imeet = imeet.copy()
                imeet[[idx[(i, e)] for i in lock for e in (0, 1)] + [j for j, _n, _v in zhestko]] = True
                if R.get('pl_garmonika') is True:
                    smesh = _garmonika(len(cent), idx, n, smesh, imeet)
            if pryam is None:
                plan2 = _karta(plan, geo, li, cent, smesh, imeet, k, R)
            else:
                smesh = _reshit_pryamo(smesh, A, lam, idx, wcm, topx, sts, pryam, R)
                plan2 = _postavit(plan, geo, li, cent, idx, smesh, np.ones(len(cent), bool), k, R)
                plan2, derzhim, porcha = _derzhat_pryamye(plan, plan2, geo, li, cent, idx, smesh, k, s, R)
            fm = PT.forma_iskazhenie(plan, plan2, dict(Rp, forma_iskazh_para_grad=float(R["pl_forma_para_grad"]), forma_fasad_cm=float(R["pl_forma_fasad_cm"])))
            dl_cm = {w_.get('id'): float(np.hypot(*(wcm[q][1] - wcm[q][0]))) for q, w_ in enumerate(walls)}
            fm['ugly_narusheno'] = [v for v in fm['ugly_narusheno'] if v['tip'] != 'para' or
                                    math.sin(math.radians(abs(v['grad']))) * min(dl_cm.get(x, 1e9) for x in v['steny']) > float(R['pl_forma_para_cm'])]   # короткая стена: угол мал по смыслу, мерим сдвигом конца в см
            plohie = _plohie(plan, plan2, geo, li, k, R)
            vin = []
            for v in sorted(fm['ugly_narusheno'], key=lambda v: -abs(v['grad'])) + sorted(fm['fasad_narusheno'], key=lambda v: -v['cm']):
                cand = [x for x in v['steny'] if x not in otkat and any(walls[i].get('id') == x and nl[i]['status'] in ('tyanetsya', 'sledom') for i in range(n))]
                if not cand:
                    continue
                cena_w = {walls[i].get('id'): nl[i].get('cena', 9.0) for i in range(n)}
                vin.append((max(cand, key=lambda x: cena_w.get(x, 9.0)), 'форма: %s %s' % ('–'.join(v['steny']), ('%.1f°' % abs(v['grad'])) if 'grad' in v else ('фасад %.0f см' % v['cm']))))
            for wid, why in plohie:
                if wid not in vin:
                    vin.append((wid, why))
            vin = [(x if isinstance(x, tuple) else (x, 'форма')) for x in vin]
            vin = [x for x in vin if x[0] not in otkat]
            if not vin:
                plan1 = plan2
                zh['forma'] = {kl: fm[kl] for kl in ('ugol_max_grad', 'para_max_grad', 'fasad_max_cm', 'ostatok_rms_dolya')}
                break
            if krug >= int(R['pl_otkat_max']):
                plan1 = plan
                zh['svodka']['otkat_celikom'] = True
                for r in nl:
                    if r['status'] in ('tyanetsya', 'sledom'):
                        r['status'] = 'otkat'
                break
            wid, why = vin[0]
            otkat[wid] = why
            for i, r in enumerate(nl):
                if walls[i].get('id') == wid:
                    r.update(status_do=r['status'], status='otkat', prichina='откат: ' + why)
                    if i in lock:      # сторож откатил запертую стену — запрет поворота снят: иначе угол уезжает вдоль соседки, а жалобу на откаченную стену больше не слушают
                        lock.discard(i)
                        r.pop('bez_povorota', None)
                        r['povorot_vozvraschen'] = True
                        sv['bez_povorota_snyat'] = sv.get('bez_povorota_snyat', 0) + 1
            sv['otkat'] += 1
            for G in pryamye:                    # сторож жалуется на кусок стоящей прямой — прямую отпускаем (узлы свободны, хотения остаются нулевыми)
                if wid in G['steny'] and G['resh'] != 'otpushchena':
                    G['resh'] = 'otpushchena'
                    for i in G['nomera']:
                        nl[i]['pryamaya_resh'] = G['resh']
        if R.get('vkl_pl_pryamoe_ostaetsya') is True:
            vozvrat = {i: why for i, why in pryam['stoyat'].items()}
            vozvrat.update({i: 'прямая: сторож (поворот, излом или примыкание)' for i in range(n) if idx[(i, 0)] in derzhim and idx[(i, 1)] in derzhim})
            for i, why in vozvrat.items():
                if nl[i].get('status_do_pryamogo') in ('tyanetsya', 'sledom') or nl[i]['status'] in ('tyanetsya', 'sledom'):
                    nl[i].update(status_do=nl[i].get('status_do_pryamogo') or nl[i]['status'], status='otkat', prichina='откат: ' + why)
            sv['pryamoe_uzlov'] = sv.get('pryamoe_uzlov', 0) + len(derzhim)
            sv['pryamoe_sten'] = sv.get('pryamoe_sten', 0) + sum(1 for i in vozvrat if nl[i]['status'] == 'otkat')
            zh.setdefault('pryamoe', []).extend({'tip': v['tip'], 'uroven': li, 'steny': [walls[i].get('id') for i in v['nomera']], 'px': v['px']} for v in porcha)
        if R.get('pl_pryamaya_vmeste') is True:
            pr = sv.setdefault('pryamye', {'grupp': 0, 'srabotalo': 0, 'stoit': 0, 'otpushchena': 0, 'spisok': []})
            pr['grupp'] += len(gruppy)
            for G in pryamye:
                pr[G['resh']] += 1
                pr['srabotalo'] += 1
                pr['spisok'].append({'steny': G['steny'], 'resh': G['resh'], 'razmah_cm': G['razmah_cm'], 'izmeneny': [walls[i].get('id') for i in G['nomera'] if 'da_svoj' in nl[i]]})
        for i, r in enumerate(nl):
            zh['steny'].append(dict(id=walls[i].get('id'), **{kl: (round(v, 2) if isinstance(v, float) else v) for kl, v in r.items()}))
    sv = zh['svodka']
    sv['opory'] = sum(1 for r in zh['steny'] if r['status'] == 'na_linii')
    t_old = float(R['pl_tol_staryj_m']) * 100.0 * s                   # стены, взятые в полосе дальше прежнего допуска 0,25 м (владелец TG 3428): сколько и куда встали
    dal = [dict(id=r['id'], status=r['status'], smeshchenie_cm=round(max(abs(r['da']), abs(r['db'])) / s, 1), smeshchenie_cm_koncy=[round(r['da'] / s, 1), round(r['db'] / s, 1)])
           for r in zh['steny'] if r.get('da') is not None and r.get('status_do', r['status']) == 'tyanetsya' and max(abs(r['da']), abs(r['db'])) > t_old]
    sl = [dict(id=r['id'], smeshchenie_cm=round((r['da'] + r['db']) / 2.0 / s, 1), ot=r.get('ot'), razryv_cm=r.get('razryv_cm')) for r in zh['steny'] if r['status'] == 'sledom']
    sv['sledom'] = {'vzyato': len(sl), 'sred_cm': round(float(np.mean([abs(x['smeshchenie_cm']) for x in sl])), 1) if sl else 0.0, 'steny': sl}     # стены, идущие следом за параллельными
    sv['v_polose_dalshe'] ={'granica_m': float(R['pl_tol_staryj_m']), 'vzyato': len(dal), 'vstali': sum(1 for d in dal if d['status'] == 'tyanetsya'), 'steny': dal}
    sv['tyanetsya'] = sum(1 for r in zh['steny'] if r['status'] == 'tyanetsya')
    if plan1 is not plan:
        _, topx2, s2, geo2 = _geo(plan1, fit, R)
        for li, walls, wcm, opens in geo2:
            shir = _predely_shiriny(polosy, li, R, Rp)
            nl2 = [nayti_liniyu(dt, _Stena(walls[i], wcm[i], opens.get(i), topx2, s2, k, R), s2, R, srok,
                                t_max=None if walls[i].get('id') not in shir else shir[walls[i].get('id')] * s2) for i in range(len(walls))]
            sv['na_linii_posle'] += sum(1 for r in nl2 if r['status'] == 'na_linii')
    else:
        sv['na_linii_posle'] = sv['na_linii_do']
    return plan1, zh


def _sledom(nl, sts, walls, s, R):
    """СООСНОЕ ПРОДОЛЖЕНИЕ сдвинутой стены идёт следом (владелец TG 3429, 3438, 3439): если кусок стены сдвинулся, а дальше та же стена продолжается по той же линии (в т.ч. за проёмом/дверью), продолжение получает
    тот же сдвиг, даже без своей полосы. Передача — вдоль стены по цепочке кусков: остановка на изломе (другой угол — не соосна) и на уступе (линия смещена вбок больше pl_ustup_cm — не соосна).
    Параллельные стены других комнат сдвиг сами по себе не получают. Статус 'sledom', да=дб=сдвиг, 'ot' — от какой стены."""
    n = len(sts)
    ang = [math.degrees(math.atan2(st.u[1], st.u[0])) % 180.0 for st in sts]
    ustup = float(R['pl_ustup_cm']) * s
    razryv = float(R['pl_razryv_cm']) * s
    src = {j for j in range(n) if nl[j]['status'] == 'tyanetsya' and abs((nl[j]['da'] + nl[j]['db']) / 2.0) >= float(R['pl_sled_min_px'])}
    for _ in range(n):                                              # цепочка: кусок, получивший сдвиг, передаёт его дальше
        novye = {}
        for i in range(n):
            if nl[i]['status'] not in ('net_linii', 'korotkaya', 'nejasno') or nl[i].get('pryamaya') is not None:      # кусок прямой — по решению группы
                continue
            best = None
            for j in src:
                da_ = abs(ang[i] - ang[j])
                if min(da_, 180.0 - da_) > float(R['pl_os_grad']):
                    continue                                        # излом
                a, b = sts[j], sts[i]
                perp = [abs(float((p - a.p0) @ a.n)) for p in (b.p0, b.p1)]
                if max(perp) > ustup:
                    continue                                        # уступ
                pr = [float((p - a.p0) @ a.u) for p in (b.p0, b.p1)]
                gap = max(0.0, min(pr) - a.L, -max(pr))
                if gap > razryv:
                    continue                                        # не продолжение: далеко (за проёмом — можно)
                if best is None or gap < best[0]:
                    best = (gap, j, (nl[j]['da'] + nl[j]['db']) / 2.0 * float(a.n @ b.n))
            if best is not None:
                novye[i] = best
        if not novye:
            break
        for i, (gap, j, d) in novye.items():
            nl[i] = dict(nl[i], status='sledom', status_do=nl[i]['status'], da=d, db=d, ot=walls[j].get('id'), razryv_cm=round(gap / max(s, 1e-9), 1))
            src.add(i)


def _garmonika(m, idx, n, smesh, imeet):
    """смещение свободных узлов — гармоническое продолжение по графу стен (каждый свободный узел — среднее своих соседей); закреплённые — как заданы. Компонента без закреплённых — 0."""
    nb = [set() for _ in range(m)]
    for i in range(n):
        a, b = idx[(i, 0)], idx[(i, 1)]
        if a != b:
            nb[a].add(b)
            nb[b].add(a)
    free = [j for j in range(m) if not imeet[j]]
    if not free:
        return smesh
    pos = {j: q for q, j in enumerate(free)}
    Lm = np.zeros((len(free), len(free)))
    rhs = np.zeros((len(free), 2))
    for j in free:
        q = pos[j]
        Lm[q, q] = max(len(nb[j]), 1) + 1e-6
        for o in nb[j]:
            if o in pos:
                Lm[q, pos[o]] -= 1.0
            else:
                rhs[q] += smesh[o]
    out = smesh.copy()
    out[free] = np.linalg.solve(Lm, rhs)
    return out


def _karta(plan, geo, li, cent, smesh, imeet, k, R):
    """план после карты по смещениям узлов: с гармоникой пары — все узлы, без неё — только узлы с целью."""
    if R.get('pl_garmonika') is True:
        a_src, b_dst = cent, cent + smesh
    else:
        a_src = cent[imeet]
        b_dst = cent[imeet] + smesh[imeet]
    return _gnut(plan, geo, li, a_src, b_dst, k, max(float(R['pl_mls_eps_cm']), 1e-3), float(R['pl_mls_alpha']), R)


def _postavit(plan, geo, li, cent, idx, smesh, imeet, k, R):
    """план по смещениям узлов: комнаты и мебель — картой, концы стен — РОВНО на смещение своего узла (карта у опорной точки точна лишь приближённо, а прямая требует точности)."""
    out = _karta(plan, geo, li, cent, smesh, imeet, k, R)
    w0, w1 = plan['levels'][li].get('walls') or [], out['levels'][li].get('walls') or []
    for i, (a, b) in enumerate(zip(w0, w1)):
        for e, kl in ((0, 'from'), (1, 'to')):
            d = smesh[idx[(i, e)]] / k
            b[kl] = list(a[kl]) if not np.any(np.abs(d) > 1e-9) else [round(float(a[kl][q] + d[q]), 4) for q in (0, 1)]
    wl = {w.get('id'): w for w in w1}
    for o0, o1 in zip(plan['levels'][li].get('openings') or [], out['levels'][li].get('openings') or []):
        w = wl.get(o0.get('wall'))
        if w is None or o0.get('offset') is None or o0.get('width') is None:
            continue
        L = float(np.hypot(*(np.array(w['to'], float) - np.array(w['from'], float))))
        o1['offset'] = o0['offset'] if float(o0['offset']) + float(o0['width']) <= L else round(max(0.0, L - float(o0['width'])), 4)
    return out


def _zhelaniya_pryamyh(nl, sts, walls, wcm, topx, R):
    """желания стен (da, db — px поперёк) приводятся к тем, что не гнут прямых; меняет nl на месте.
    Стена: концы хотят уехать по-разному больше pl_pryamo_px — поворот, стена стоит (кроме выравнивания почти ровной в ось плана); меньше — чистый переезд на среднее.
    Цепочка соосных кусков: хотения всех кусков на общей нормали расходятся больше порога — стоит вся цепочка; иначе один общий переезд.
    → {'stoyat': {номер: причина}, 'povorot': {номер: разность смещений концов, см вдоль нормали стены}, 'cepi': [номера], 'cepi_stoyat': set(номер цепи)}"""
    PR = _pryamo()
    N = float(R['pl_pryamo_px'])
    W = [(w[0], w[1]) for w in wcm]
    cepi = PR.cepochki(W, R)
    os0 = PR.os_plana(W)
    est = ('na_linii', 'tyanetsya', 'sledom', 'gruppa_stoit')
    stoyat, povorot, cepi_stoyat = {}, {}, set()
    v_cepi = {i for m in cepi for i in m}
    for q, m in enumerate(cepi):
        ref = max(m, key=lambda i: float(np.hypot(*(W[i][1] - W[i][0]))))
        nn, cm_ref = _n_cm(sts[ref], wcm[ref], topx)
        golosa, ves = [], []
        for i in m:
            if nl[i]['status'] not in est:
                continue
            ni, cm_px = _n_cm(sts[i], wcm[i], topx)
            znak = 1.0 if float(ni @ nn) >= 0 else -1.0
            golosa.append((i, znak, cm_px, [znak * nl[i]['da'] * cm_px, znak * nl[i]['db'] * cm_px]))
            ves.append(float(np.hypot(*(W[i][1] - W[i][0]))))
        if not golosa:
            continue
        vse = [x for g_ in golosa for x in g_[3]]
        stoit = (max(vse) - min(vse)) / cm_ref > N
        obshch = 0.0 if stoit else float(np.average([np.mean(g_[3]) for g_ in golosa], weights=ves))
        if stoit:
            cepi_stoyat.add(q)
        for i, znak, cm_px, _v in golosa:
            nl[i]['status_do_pryamogo'] = nl[i]['status']
            if stoit:
                stoyat[i] = 'прямая: куски одной прямой хотят в разные стороны'
            nl[i]['da'] = nl[i]['db'] = znak * obshch / cm_px
    for i, r in enumerate(nl):
        if i in v_cepi or r['status'] not in est:
            continue
        r['status_do_pryamogo'] = r['status']
        if abs(r['da'] - r['db']) <= N:
            r['da'] = r['db'] = (r['da'] + r['db']) / 2.0
            continue
        nn, cm_px = _n_cm(sts[i], wcm[i], topx)
        a, b = wcm[i][0] + nn * r['da'] * cm_px, wcm[i][1] + nn * r['db'] * cm_px
        bylo, stalo = abs(PR._raznost(PR._ugol(*W[i]), os0, 90.0)), abs(PR._raznost(PR._ugol(a, b), os0, 90.0))
        if stalo <= float(R['pl_pryamo_os_grad']) and stalo < bylo <= float(R['pl_pryamo_vyravnivanie_grad']):
            povorot[i] = float((r['db'] - r['da']) * cm_px)
            continue
        stoyat[i] = 'прямая: своя линия требует поворота стены'
        r['da'] = r['db'] = 0.0
    return {'stoyat': stoyat, 'povorot': povorot, 'cepi': cepi, 'cepi_stoyat': cepi_stoyat}


def _reshit_pryamo(smesh, A, lam, idx, wcm, topx, sts, pryam, R):
    """смещения узлов (см), ближайшие к желаемым по весу линий узла (A + λ), при жёстких условиях прямизны:
    стена не поворачивается (кроме выравнивания в ось), стоящая — не уходит поперёк себя, узлы цепочки смещаются поперёк неё одинаково, примыкающий конец идёт за стеной, к которой примыкает."""
    m, n = len(smesh), len(wcm)
    nn = [_n_cm(sts[i], wcm[i], topx)[0] for i in range(n)]
    rows, vals = [], []

    def uslovie(pary, val=0.0):
        c = np.zeros(2 * m)
        for j, vec in pary:
            c[2 * j:2 * j + 2] += vec
        rows.append(c)
        vals.append(val)
    for i in range(n):
        a, b = idx[(i, 0)], idx[(i, 1)]
        if a != b:
            uslovie([(b, nn[i]), (a, -nn[i])], pryam['povorot'].get(i, 0.0))
        if i in pryam['stoyat']:
            uslovie([(a, nn[i])])
    for q, chain in enumerate(pryam['cepi']):
        ref = max(chain, key=lambda i: float(np.hypot(*(wcm[i][1] - wcm[i][0]))))
        j0 = idx[(ref, 0)]
        for j in sorted({idx[(i, e)] for i in chain for e in (0, 1)} - {j0}):
            uslovie([(j, nn[ref]), (j0, -nn[ref])])
        if q in pryam['cepi_stoyat']:
            uslovie([(j0, nn[ref])])
    styk = float(R['pl_pryamo_styk_cm'])
    for i in range(n):
        for e in (0, 1):
            for q in range(n):
                u = wcm[q][1] - wcm[q][0]
                L = float(np.hypot(*u))
                j = idx[(i, e)]
                if q == i or L < 1e-6 or j in (idx[(q, 0)], idx[(q, 1)]):
                    continue
                tt = float((wcm[i][e] - wcm[q][0]) @ u) / L ** 2
                if styk / L < tt < 1.0 - styk / L and float(np.hypot(*(wcm[i][e] - wcm[q][0] - u * tt))) <= styk:
                    uslovie([(j, nn[q]), (idx[(q, 0)], -nn[q])])
    K = np.zeros((2 * m, 2 * m))
    for j in range(m):
        K[2 * j:2 * j + 2, 2 * j:2 * j + 2] = A[j] + lam * np.eye(2)
    C, v = np.array(rows), np.array(vals)
    kkt = np.block([[K, C.T], [C, np.zeros((len(v), len(v)))]])
    d = np.linalg.lstsq(kkt, np.concatenate([K @ smesh.reshape(-1), v]), rcond=None)[0][:2 * m]
    d[np.abs(d) < 1e-6] = 0.0
    return d.reshape(-1, 2)


def _derzhat_pryamye(plan, plan2, geo, li, cent, idx, smesh, k, s, R):
    """сторож: пока после шага есть порча (`pryamye_linii.narusheniya` против входа шага), узлы виновных стен не двигаются вовсе.
    → (план, удержанные узлы, найденная порча). Удержание только растёт; держать больше нечего — уровень не трогаем весь."""
    PT = _pt()
    wcm = next(g_[2] for g_ in geo if g_[0] == li)
    derzhim, porcha = set(), []
    while True:
        wcm2 = PT._level_geom(plan2['levels'][li], k)[1]
        bad = _pryamo().narusheniya([(w[0], w[1]) for w in wcm], [(w[0], w[1]) for w in wcm2], s, R)
        if not bad:
            return plan2, derzhim, porcha
        porcha += [v for v in bad if v not in porcha]
        novye = {idx[(i, e)] for v in bad for i in v['nomera'] for e in (0, 1)} - derzhim
        derzhim |= novye if novye else set(range(len(cent)))
        if len(derzhim) == len(cent):
            return copy.deepcopy(plan), derzhim, porcha
        sm = smesh.copy()
        sm[sorted(derzhim)] = 0.0
        plan2 = _postavit(plan, geo, li, cent, idx, sm, np.ones(len(cent), bool), k, R)


def _n_cm(st, wc, topx):
    """нормаль st.n (px листа) → (единичная нормаль в плане, см на 1 px). Привязка — подобие: сдвиг d px вдоль st.n = d·см_на_px вдоль нормали плана."""
    q = np.asarray(topx([wc[0], wc[0] + np.array([10.0, 0.0]), wc[0] + np.array([0.0, 10.0])]), float)
    J = np.stack([(q[1] - q[0]) / 10.0, (q[2] - q[0]) / 10.0], 1)       # px = J @ cm + const
    v = np.linalg.solve(J, st.n)
    h = float(np.hypot(*v))
    return v / max(h, 1e-9), h


def _gnut(plan, geo, li, a_src, b_dst, k, eps, alpha, R):
    """план после карты изгиба: концы стен, комнаты, мебель — через MLS; проёмы остаются на стенах (offset вдоль стены не трогаем)."""
    out = copy.deepcopy(plan)
    lv = out['levels'][li]

    def f(P):
        P = np.asarray(P, float).reshape(-1, 2) * k
        Q = _mls(P, a_src, b_dst, eps, alpha) if len(a_src) >= 1 else P
        return Q / k
    for w in lv.get('walls') or []:
        P = f([w['from'], w['to']])
        w['from'], w['to'] = [round(float(v), 4) for v in P[0]], [round(float(v), 4) for v in P[1]]
    for r in lv.get('rooms') or []:
        if r.get('polygon'):
            r['polygon'] = [[round(float(v), 4) for v in p] for p in f(r['polygon'])]
    wl = {w.get('id'): w for w in lv.get('walls') or []}
    for o in lv.get('openings') or []:                       # проём не вылезает за стену, укоротившуюся на пару см
        w = wl.get(o.get('wall'))
        if w is not None and o.get('offset') is not None and o.get('width') is not None:
            L = float(np.hypot(*(np.array(w['to'], float) - np.array(w['from'], float))))
            if float(o['offset']) + float(o['width']) > L:
                o['offset'] = round(max(0.0, L - float(o['width'])), 4)
    for fu in lv.get('furniture') or []:
        if fu.get('center'):
            fu['center'] = [round(float(v), 4) for v in f([fu['center']])[0]]
    return out


def _plohie(plan0, plan1, geo, li, k, R):
    """стены, у которых после карты проёмы не влезают или длина изменилась сверх предела."""
    out = []
    w1 = {w.get('id'): w for w in plan1['levels'][li].get('walls') or []}
    lv0 = plan0['levels'][li]
    ids = {w.get('id'): w for w in lv0.get('walls') or []}
    pro = {}
    for o in lv0.get('openings') or []:
        pro.setdefault(o.get('wall'), []).append(o)
    for wid, w in ids.items():
        v = w1[wid]
        L0 = float(np.hypot(*(np.array(w['to']) - np.array(w['from'])))) * k
        L1 = float(np.hypot(*(np.array(v['to']) - np.array(v['from'])))) * k
        if abs(L1 - L0) > float(R['pl_dlina_izm_cm']):
            out.append((wid, 'длина стены изменилась на %.0f см' % abs(L1 - L0)))
            continue
        for o in pro.get(wid, []):
            if (float(o.get('offset', 0)) + float(o.get('width', 0))) * k > L1 + float(R['pl_proem_dopusk_cm']):
                out.append((wid, 'проём не влезает'))
                break
    return out
