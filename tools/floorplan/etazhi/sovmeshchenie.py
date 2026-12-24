"""Шаг 0 подтяжки — совмещение ВСЕГО плана с листом по полосам (T-20261201-razmytaya-polosa; владелец TG 2967, 2971; директор router 01.12; ADR-0527 «весь план →
по стенам»). Выключатель `vkl_shag0` (свой, отдельно от `vkl_b_polosa`), числа — `shag0_*` в `rules/podtyazhka.json`. Зовёт `podtyazhka.podtyanut` до шага 1.

Стены закреплены вместе: ищется одно совмещение (сдвиг, масштаб, поворот) по максимуму совпадения со всеми полосами листа. Мелкий лист — увеличенный, как у Клода
(`polosa.uvelichit`), крупный — как есть. Полоса — та же логика, что у Б-полосы (`polosa`): R², толщина (ширина МИНУС перо — у «двух граней» своё перо, у заливки —
перо листа) в допуске T Клода, покрытие, уклон; середина полосы — прямой по кускам; подгонка формы не годна по R² — середина по провалу темноты
(`polosa.proval_c`, `shag0_proval`, владелец TG 2999). Уравнения: «смещение точки стены по нормали = середина полосы» (точки через
`shag0_tochka_cm`), неизвестные (tx, ty, масштаб, поворот). Поиск (первый круг): перебор троек длинных стен разных направлений × до `shag0_kandidatov` ближайших
полос → гипотезы в пределах сторожа → лучшая по длине совпавших стен (середина в `shag0_dopusk_cm`) → уточнение Тьюки по совпавшим. Дальше: перемер полос на
новой привязке и только уточнение; совпавших стало меньше — откат на прошлую привязку и стоп; до `shag0_iteracij` раз или пока шаг < `shag0_stop_*`.
Сторож (не принимается): стен с полосой < `shag0_sten_min`; полосы одного направления; не сошлось; в согласии < `shag0_soglasie_min` стен с полосой (критерий `shag0_soglasie`: «polosa» — ось Клода внутри своей полосы (ближайшая
по правилу пары) на доле длины ≥ `shag0_dolya_steny`, согласных больше, чем до, при равенстве — остаток меньше (TG 3020); «4sm» — середина в `shag0_dopusk_cm` и совпавших больше, чем до; в журнале оба, TG 2997/2999);
стен с полосой в итоге < `shag0_sten_dolya_min` от начала; поворот > `shag0_povorot_max_deg`; масштаб вне [`shag0_masshtab_min`, `shag0_masshtab_max`]; совпавших стен не больше, чем до (при равенстве — невязка не меньше).
Итог — привязка в формате fit-ruki (поворот вокруг центра плана), масштаб исходного листа. Чистая функция: входы не меняет, на диск не пишет."""
from __future__ import annotations

import math

import numpy as np


def _P():
    import podtyazhka
    return podtyazhka


def _PL():
    import polosa
    return polosa


def _kandidaty(g, geo, topx, s, TC, R, sg, pero, dlina=False):
    """[(Stena, [замеры полос, прошедших условия])] — по всем стенам длиной ≥ min_dlina всех уровней. Подгонка формы не годна по R² (или пиков нет) —
    середина по провалу темноты (`polosa.proval_c`, владелец TG 2999), если `shag0_proval`. dlina — мерить и длину полосы (для согласия «по правилу пары»)."""
    P, PL = _P(), _PL()
    out = []
    for walls, wcm, opens, k in geo:
        tl = [PL.t_klod(w, k) for w in walls]
        for i in range(len(walls)):
            st = P.Stena(topx, s, wcm[i][0], wcm[i][1])
            if st.L < R['min_dlina_cm']:
                continue
            st.T, st.opens, st.konec = tl[i], opens.get(i, []), PL.konec_info(i, wcm, tl)
            pr = PL.profil(g, st, P._bad(i, wcm, opens, TC, R), R)
            if pr is None:
                continue
            Dm, valid, half, paper = pr
            D = Dm[:, valid].mean(1)
            Tpx = st.T * st.s
            xs = np.arange(len(D), dtype=float) - half
            ok = []
            pk = PL.piki(D, xs, Tpx, st, R)
            for c0 in pk or ([0.0] if R.get('shag0_proval') else []):
                o = PL._zamer_c(g, D, Dm, valid, half, xs, Tpx, st, c0, sg, R, paper, dlina=dlina) if pk else {}
                if R.get('shag0_proval') and not ('r2' in o and PL.r2_ok(o, R)):
                    o = PL.proval_c(g, D, Dm, valid, half, xs, Tpx, st, c0, R, paper, dlina=dlina)
                if 'pokrytie' not in o or 'lin' not in o:
                    continue
                o['Weff_px'] = PL.w_eff(o, pero)
                if PL.r2_ok(o, R) and PL.tolshchina_ok(o, R, pero) \
                        and o['pokrytie'] >= R['shag0_pokrytie_min'] and abs(o['ugol']) <= R['polosa_ugol_dop']:
                    ok.append(o)
            if ok:
                out.append((st, ok))
    return out


def doli_sten(K, R):
    """согласие стены — ДОЛЯ её длины, где ось Клода внутри своей полосы (владелец TG 3020: «стена может лечь куском»): своя полоса — ближайшая к оси из
    прошедших правило пары (угол, толщина ±60 %; с длиной ±10 % по обеим граням — второе число); доля = куски, чья середина полосы в пределах половины
    ширины от оси, на все куски стены. K — с длиной (`_kandidaty(..., dlina=True)`). → [(доля без длины, доля с длиной)] по стенам с полосой."""
    PL = _PL()

    def dolya(ok):
        if not ok:
            return 0.0
        o = min(ok, key=lambda o: abs(o['d_cm']))
        return round(sum(abs(c) <= o['W_px'] / 2 for c in o.get('kuski_c') or []) / max(o.get('kuskov') or 1, 1), 3)
    return [(dolya(ok), dolya([o for o in ok if PL.para_ok(o, R)])) for _st, ok in K]     # протяжённость: доля опоры (TG 3047) или длина ±10 % (ВЫКЛ)


def soglasnyh(doli, R):
    """число согласных стен: доля > 0 и ≥ `shag0_dolya_steny` (0 — хоть кусок; 0,25; 0,333); `shag0_polosa_dlina` — своя полоса и по длине ±10 %."""
    j = 1 if R.get('shag0_polosa_dlina') else 0
    return sum(1 for d in doli if d[j] > 0 and d[j] >= R.get('shag0_dolya_steny', 0.0))


def _stroki(K, C, R):
    """по стене: строки [вдоль x, вдоль y, масштаб, поворот] в её точках (через `shag0_tochka_cm`) и правые части — середина КАЖДОЙ её полосы-кандидата по нормали, px
    (ближние к оси первыми, не больше `shag0_kandidatov`)."""
    out = []
    for st, ok in K:
        upx = (st.pb - st.pa) / st.Lpx
        v = st.vpx
        xs = np.linspace(0.15, 0.85, max(2, int(round(st.L / R['shag0_tochka_cm'])))) * st.Lpx
        d = st.pa[None, :] + upx[None, :] * xs[:, None] - C
        A = np.stack([np.full(len(xs), v[0]), np.full(len(xs), v[1]), d @ v, -v[0] * d[:, 1] + v[1] * d[:, 0]], 1)   # поворот: v·(−d_y, d_x)
        bs = [o['lin'][0] * xs + o['lin'][1] for o in sorted(ok, key=lambda o: abs(o['d_cm']))[:int(R['shag0_kandidatov'])]]
        out.append((A, bs, st.L))
    return out


def _sovpadenie(S, X, tol):
    """для гипотез X (H×4): по стене — лучший кандидат (средняя |невязка| в точках) → (вес совпавших стен по длине H, невязка H×стены, выбор H×стены)."""
    res = np.full((X.shape[0], len(S)), np.inf)
    vyb = np.zeros((X.shape[0], len(S)), int)
    for n, (A, bs, _L) in enumerate(S):
        pr = A @ X.T                                                     # точки × H
        for c, b in enumerate(bs):
            r = np.abs(b[:, None] - pr).mean(0)
            m = r < res[:, n]
            res[m, n], vyb[m, n] = r[m], c
    L = np.array([L for _A, _b, L in S])
    return ((res < tol) * L[None, :]).sum(1) - 1e-3 * np.minimum(res, tol).sum(1), res, vyb


def _luchshee(S, s, R, perebor=True):
    """максимум совпадения всего плана с полосами: перебор троек стен (длинные, разных направлений) × их кандидатов → гипотезы (tx, ty, масштаб, поворот) в пределах
    сторожа; лучшая по длине совпавших стен → уточнение Тьюки по совпавшим (3 раза). → (x, совпавшие стены, невязка по стенам в px)."""
    import itertools
    tol = R['shag0_dopusk_cm'] * s
    top = sorted(range(len(S)), key=lambda n: -S[n][2])[:int(R['shag0_sten_perebor'])]
    hyp = [np.zeros(4)]
    th_max, e_max = math.radians(R['shag0_povorot_max_deg']), max(1 - R['shag0_masshtab_min'], R['shag0_masshtab_max'] - 1)
    for tri in (itertools.combinations(top, 3) if perebor else ()):
        V = np.array([S[n][0][0, :2] for n in tri])
        if max(abs(V[a, 0] * V[b, 1] - V[a, 1] * V[b, 0]) for a, b in ((0, 1), (0, 2), (1, 2))) < 0.5:
            continue
        A = np.vstack([S[n][0] for n in tri])
        for cc in itertools.product(*[range(len(S[n][1])) for n in tri]):
            b = np.concatenate([S[n][1][c] for n, c in zip(tri, cc)])
            x = np.linalg.lstsq(A, b, rcond=None)[0]
            if abs(x[3]) <= th_max and abs(x[2]) <= e_max:
                hyp.append(x)
    X = np.array(hyp)
    sc, res, vyb = _sovpadenie(S, X, tol)
    x = X[int(np.argmax(sc))]
    for _ in range(3):
        _sc, res, vyb = _sovpadenie(S, x[None, :], tol)
        ins = [n for n in range(len(S)) if res[0, n] < tol]
        if len(ins) < 2:
            break
        A = np.vstack([S[n][0] for n in ins])
        b = np.concatenate([S[n][1][vyb[0, n]] for n in ins])
        x, _w = tukey(A, b, s, R)
    _sc, res, _v = _sovpadenie(S, x[None, :], tol)
    return x, [n for n in range(len(S)) if res[0, n] < tol], res[0]


def tukey(A, b, s, R):
    """устойчивые наименьшие квадраты (Тьюки, 4,685σ; σ не уже `shag0_sigma_min_cm`) → (x, вес строк)."""
    w = np.ones(len(b))
    x = np.zeros(A.shape[1])
    for _ in range(20):
        x = np.linalg.lstsq(A * w[:, None], b * w, rcond=None)[0]
        r = b - A @ x
        c = 4.685 * max(1.4826 * float(np.median(np.abs(r))), R['shag0_sigma_min_cm'] * s)
        w = np.where(np.abs(r) < c, (1 - (r / c) ** 2) ** 2, 0.0)
    return x, w


def _fit_po_tochkam(fit, p, q, rc):
    """привязка формата fit-ruki (поворот вокруг rc, см; масштаб; сдвиг), переводящая точки плана p (см) в пиксели q (Прокруст без отражения)."""
    pc, qc = p - p.mean(0), q - q.mean(0)
    U, S, Vt = np.linalg.svd(pc.T @ qc)
    Rm = (U @ Vt).T
    if np.linalg.det(Rm) < 0:
        return None
    sc = float(S.sum() / (pc ** 2).sum())
    sh = q.mean(0) - sc * (Rm @ (p.mean(0) - rc)) - sc * rc
    return dict(fit, scale_px_per_unit_cm=sc, shift_px=[float(sh[0]), float(sh[1])], rot_deg=math.degrees(math.atan2(Rm[1, 0], Rm[0, 0])),
                rot_center_cm=[float(rc[0]), float(rc[1])])


def _ostatok(K, s):
    """медиана |середина полосы − ось| по стенам с полосой (ближайший кандидат), см."""
    return round(float(np.median([abs(min(ok, key=lambda o: abs(o['d_cm']))['d_cm']) for _st, ok in K])), 2) if K else None


def _ostatok_sovp(K, s, R):
    """невязка по СОВПАВШИМ при текущей привязке стенам (медиана, см) и их число — «не стал ли лист хуже»."""
    S = _stroki(K, np.zeros(2), R)
    _sc, res, _v = _sovpadenie(S, np.zeros((1, 4)), R['shag0_dopusk_cm'] * s)
    m = res[0] < R['shag0_dopusk_cm'] * s
    return (round(float(np.median(res[0][m])) / s, 2) if m.any() else None), int(m.sum())


def otkhod_cm(fa, fb, pts):
    """расхождение двух привязок по точкам плана pts (см): (медиана, максимум), см листа по fa."""
    TL = _P()._tl()
    ta, sa = TL.to_px_fn(fa)
    tb, _sb = TL.to_px_fn(fb)
    d = np.hypot(*((np.asarray(ta(pts)) - np.asarray(tb(pts))) / sa).T)
    return round(float(np.median(d)), 2), round(float(d.max()), 2)


def sbitye_starty(fit, pts, rc, R):
    """сбитые старты сторожа: исходная привязка, сдвинутая на shag0_starty_sdvig_cm по диагоналям (45°, 135°, …) с поворотом ± shag0_starty_povorot_deg
    (знак чередуется) вокруг центра плана; детерминированно, без случайности. → [привязка формата fit-ruki]."""
    TL = _P()._tl()
    topx, s = TL.to_px_fn(fit)
    q = np.asarray(topx(pts), float)
    C = np.asarray(topx([rc]), float)[0]
    out = []
    for j in range(int(R['shag0_starty'])):
        a = math.radians(45.0 + 360.0 * j / int(R['shag0_starty']))
        th = math.radians(R['shag0_starty_povorot_deg'] * (1 if j % 2 == 0 else -1))
        c, si = math.cos(th), math.sin(th)
        q2 = C + (q - C) @ np.array([[c, si], [-si, c]]) + R['shag0_starty_sdvig_cm'] * s * np.array([math.cos(a), math.sin(a)])
        f1 = _fit_po_tochkam(dict(fit), pts, q2, rc)
        if f1 is not None:
            out.append(f1)
    return out


def sverka_startov(plan, g, fit, itog, pts, rc, R, TC, sheet):
    """сторож «согласие стартов» (директор router 01.12, Воронеж a1-211010): шаг 0 из сбитых стартов (`sbitye_starty`) должен прийти к тому же итогу —
    медиана расхождения по концам стен ≤ shag0_starty_dopusk_cm у КАЖДОГО; иначе на листе несколько равноправных совмещений (изгиб страницы, у стен без
    замера нет голоса) и принятый итог — случайный. Сам итог старта может быть и не принят — важно, куда пришёл. → (сошлись ли, журнал стартов)."""
    zz = []
    for f1 in sbitye_starty(fit, pts, rc, R):
        _o, z1 = sovmestit(plan, g, f1, dict(R, shag0_starty=0), TC, sheet)
        fk = z1.get('fit_kandidat')
        med, mx = otkhod_cm(itog, fk, pts) if fk else (None, None)
        zz.append({'otkhod_cm': med, 'otkhod_max_cm': mx, 'prinyat': bool(z1.get('prinyat'))})
    return all(z['otkhod_cm'] is not None and z['otkhod_cm'] <= R['shag0_starty_dopusk_cm'] for z in zz), zz


def sovmestit(plan, g, fit, R, TC=None, sheet=None):
    """→ (привязка после шага 0 или None — не принята / нечего; журнал {'prinyat', 'prichina', 'dx_cm', 'dy_cm', 'masshtab', 'povorot_deg', 'sten_s_polosoj',
    'v_soglasii', 'ostatok_do_cm', 'ostatok_posle_cm', 'iteracii'})."""
    P, PL = _P(), _PL()
    TL = P._tl()
    TC = TC or TL.load_cfg()
    zh = {'prinyat': False}
    if fit.get('flipy'):
        return None, dict(zh, prichina='зеркальная привязка')
    geo = []
    for lv in plan.get('levels') or []:
        k = P.UNIT.get(plan.get('units', 'cm'), 1.0)
        walls, wcm, opens = P._level_geom(lv, k)
        geo.append((walls, wcm, opens, k))
    pts = np.array([p for _w, wcm, _o, _k in geo for ab in wcm for p in ab], float).reshape(-1, 2)
    if len(pts) < 4:
        return None, dict(zh, prichina='стен нет')
    rc = pts.mean(0)
    _t, s0 = TL.to_px_fn(fit)
    kk, g2, f = 1.0, g, dict(fit)
    if s0 < R['min_masshtab_px_cm']:
        up = PL.uvelichit(g, fit, sheet)
        if up is not None:
            g2, f, kk = up
    zh['k_uvelich'] = round(kk, 3)
    f0 = f
    sg = pero = None
    hist, soshlos, K = [], False, []
    for it in range(int(R['shag0_iteracij']) + 1):
        topx, s = TL.to_px_fn(f)
        K = _kandidaty(g2, geo, topx, s, TC, R, sg, pero, dlina=(it == 0))     # в начале — и длина полос (согласие «по правилу пары» до)
        sgs = [o['sg'] for _st, ok in K for o in ok]
        ps = [o['p_px'] for _st, ok in K for o in ok if o['forma'] == 'kontur']
        sg = float(np.median(sgs)) if sgs else sg
        pero = float(np.median(ps)) if ps else pero
        m = _ostatok_sovp(K, s, R)[1] if K else 0                       # совпало стен при этой привязке (перемер)
        if it == 0:
            zh['ostatok_do_cm'] = _ostatok(K, s)
            zh['sovp_ostatok_do_cm'], zh['sovpalo_do'] = _ostatok_sovp(K, s, R) if K else (None, 0)
            zh['sten_s_polosoj_do'] = len(K)
            zh['doli_do'] = doli_sten(K, R)
            zh['soglasnyh_polosa_do'] = soglasnyh(zh['doli_do'], R)
        elif m < m_pred:                                                 # уточнение ухудшило перемер — назад на прошлую привязку, стоп (не бродить)  # noqa: F821 — ветка elif только при it ≥ 1; прошлые f/K/s/m записаны строкой 279 на it = 0 (иначе return/break выше), ruff не видит порядок витков; Z122, ложная находка
            f, K, s, soshlos = f_pred, K_pred, s_pred, True  # noqa: F821 — ветка elif только при it ≥ 1; прошлые f/K/s/m записаны строкой 279 на it = 0 (иначе return/break выше), ruff не видит порядок витков; Z122, ложная находка
            hist.append({'it': it, 'otkat': 'совпало %d < %d' % (m, m_pred)})  # noqa: F821 — ветка elif только при it ≥ 1; прошлые f/K/s/m записаны строкой 279 на it = 0 (иначе return/break выше), ruff не видит порядок витков; Z122, ложная находка
            break
        if len(K) < R['shag0_sten_min']:
            return None, dict(zh, prichina='стен с полосой %d < %d' % (len(K), R['shag0_sten_min']), sten_s_polosoj=len(K))
        if soshlos or it == int(R['shag0_iteracij']):
            break
        f_pred, K_pred, s_pred, m_pred = f, K, s, m
        C = topx([rc])[0]
        nn = np.array([st.vpx for st, _ok in K])
        if np.linalg.eigvalsh(nn.T @ nn / len(nn)).min() < R['shag0_napravleniya_min']:
            return None, dict(zh, prichina='полосы одного направления', sten_s_polosoj=len(K))
        x, ins, _res = _luchshee(_stroki(K, C, R), s, R, perebor=(it == 0))   # перебор — один раз; дальше только уточнение у найденного
        tx, ty, e, th = (float(v) for v in x)
        q0 = topx(pts)
        d = q0 - C
        f = _fit_po_tochkam(f, pts, q0 + [tx, ty] + e * d + th * np.stack([-d[:, 1], d[:, 0]], 1), rc)
        if f is None:
            return None, dict(zh, prichina='отражение')
        shag = math.hypot(tx, ty) / s
        hist.append({'it': it, 'sten': len(K), 'sovpalo': len(ins), 'tx_cm': round(tx / s, 2), 'ty_cm': round(ty / s, 2), 'e': round(e, 5), 'theta_deg': round(math.degrees(th), 3)})
        soshlos = shag < R['shag0_stop_cm'] and abs(math.degrees(th)) < R['shag0_stop_deg'] and abs(e) < R['shag0_stop_e']
    topx, s = TL.to_px_fn(f)
    _sc, res, _v = _sovpadenie(_stroki(K, topx([rc])[0], R), np.zeros((1, 4)), R['shag0_dopusk_cm'] * s)
    sogl = int((res[0] < R['shag0_dopusk_cm'] * s).sum())             # совпали при итоговой привязке
    t0, _s = TL.to_px_fn(f0)
    c0, c1 = t0([rc])[0], topx([rc])[0]
    sd = np.hypot(*((topx(pts) - t0(pts)) / s0 / kk).T)
    zh.update({'iteracii': hist, 'sten_s_polosoj': len(K), 'v_soglasii': sogl, 'ostatok_posle_cm': _ostatok(K, s),
               'dx_cm': round(float(c1[0] - c0[0]) / (s0 * kk), 1), 'dy_cm': round(float(c1[1] - c0[1]) / (s0 * kk), 1),
               'masshtab': round(f['scale_px_per_unit_cm'] / f0['scale_px_per_unit_cm'], 4), 'sdvig_tochek_cm': [round(float(np.median(sd)), 1), round(float(sd.max()), 1)]})
    rot0 = (f0.get('rot_deg') or 0.0) if f0.get('rot_center_cm') else 0.0
    zh['povorot_deg'] = round(f['rot_deg'] - rot0, 3)
    zh['sovp_ostatok_posle_cm'], zh['sovpalo_posle'] = _ostatok_sovp(K, s, R)
    zh['doli_posle'] = doli_sten(_kandidaty(g2, geo, topx, s, TC, R, sg, pero, dlina=True), R)
    sogl_p = soglasnyh(zh['doli_posle'], R)
    zh.update({'v_soglasii_4sm': sogl, 'v_soglasii_polosa': sogl_p})
    obshch = None                                                        # сторож, общий для обоих критериев согласия
    if not soshlos:
        obshch = 'не сошлось за %d шагов' % int(R['shag0_iteracij'])
    elif len(K) < R['shag0_sten_dolya_min'] * zh['sten_s_polosoj_do']:  # верное совмещение находит полос не меньше, чем сбитое (стенд: «сжатие» на внутренние грани)
        obshch = 'стен с полосой %d из %d в начале — меньше %d %%' % (len(K), zh['sten_s_polosoj_do'], round(100 * R['shag0_sten_dolya_min']))
    elif abs(zh['povorot_deg']) > R['shag0_povorot_max_deg']:
        obshch = 'поворот %.2f° больше предела' % zh['povorot_deg']
    elif not R['shag0_masshtab_min'] <= zh['masshtab'] <= R['shag0_masshtab_max']:
        obshch = 'масштаб %.3f вне предела' % zh['masshtab']
    p4 = pp = obshch
    if not p4 and sogl < R['shag0_soglasie_min'] * len(K):
        p4 = 'в согласии (4 см) %d из %d стен с полосой' % (sogl, len(K))
    if not p4 and not (zh['sovpalo_posle'] > zh['sovpalo_do'] or (zh['sovpalo_posle'] == zh['sovpalo_do'] and zh['sovp_ostatok_do_cm'] is not None
                                                                  and zh['sovp_ostatok_posle_cm'] < zh['sovp_ostatok_do_cm'])):
        p4 = 'совпало стен %d (было %d) — не лучше' % (zh['sovpalo_posle'], zh['sovpalo_do'])
    if not pp and sogl_p < R['shag0_soglasie_min'] * len(K):
        pp = 'в согласии (внутри полосы) %d из %d стен с полосой' % (sogl_p, len(K))
    if not pp and not (sogl_p > zh['soglasnyh_polosa_do'] or (sogl_p == zh['soglasnyh_polosa_do'] and zh['ostatok_do_cm'] is not None
                                                               and zh['ostatok_posle_cm'] is not None and zh['ostatok_posle_cm'] < zh['ostatok_do_cm'])):
        pp = 'согласных (внутри полосы) %d, было %d — не лучше' % (sogl_p, zh['soglasnyh_polosa_do'])   # при равенстве решает остаток (директор 01.12)
    zh['obshch'] = obshch
    zh.update({'prinyat_4sm': not p4, 'prinyat_polosa': not pp, 'prichina_4sm': p4, 'prichina_polosa': pp})
    kr = R.get('shag0_soglasie', 'oba')                                  # oba — приняли оба (директор 01.12, сетка TG 3020: 6/21, ложных 0 из 63); polosa / 4sm — для стенда
    zh['v_soglasii'] = sogl if kr == '4sm' else sogl_p
    prichina = pp if kr == 'polosa' else p4 if kr == '4sm' else (pp or p4)
    out = dict(fit, scale_px_per_unit_cm=f['scale_px_per_unit_cm'] / kk, shift_px=[v / kk for v in f['shift_px']], rot_deg=f['rot_deg'], rot_center_cm=f['rot_center_cm'])
    if fit.get('sheet_px'):
        out['sheet_px'] = list(fit['sheet_px'])
    zh['fit_kandidat'] = out                                             # итог поиска и при отказе — для замеров порогов (сетка TG 3020); в работу не идёт
    if not prichina and int(R.get('shag0_starty', 0)) > 0:             # сторож «согласие стартов» — только для принятого (директор router 01.12)
        soshlis, zh['starty'] = sverka_startov(plan, g, fit, out, pts, rc, R, TC, sheet)
        if not soshlis:
            prichina = 'сбитые старты не сходятся: расхождение %s см (допуск %.1f)' % (
                ', '.join('—' if z['otkhod_cm'] is None else '%.1f' % z['otkhod_cm'] for z in zh['starty']), R['shag0_starty_dopusk_cm'])
    if prichina:
        return None, dict(zh, prichina=prichina)
    zh['prinyat'] = True
    return out, zh
