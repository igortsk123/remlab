"""«Б не хуже А»: выбор между сайтом (А) и новым путём (Б) по группам стен и признак «сайт не нашёл квартиру» (T-20261203-14n; советник 158, совет 148).

ЗАЧЕМ. Новый путь (chamfer + подгонка углов) выигрывает там, где сайт положил план мимо квартиры, но портит часть листов, где сайт был прав: балконную стену тянет на перила или раму,
идёт полпути, сдвигает стены на несколько точек. Оценка листа целиком этого не видит — решать надо по частям, и по умолчанию не хуже того, что уже есть на сайте.

Правило 1 (`vkl_sajt_mimo`): признак «сайт не нашёл квартиру» = независимый судья принял у А меньше `sm_dolya_max` стен И chamfer нашёл ДРУГОЕ место И это место однозначно: итог поиска из `sm_statusy_bez_otryva` (подписи площадей подтвердили,
равного соперника нет — тогда числовой отрыв ни о чём не говорит, бывает и отрицательным) или отрыв оценки от второго кандидата не меньше `sm_otryv_min`.
Правило 2 (`vkl_vybor_grupp`): группа стен — прямая цепочка (общий узел, угол < `vg_ugol_grad`). Группа остаётся как у А, если судья принял у А стену, которую не принял у Б, или доля Б по длине
хуже на ≥ `vg_porog`; иначе Б. Балконная группа берётся из Б, только если судья принял в новом месте стену, не принятую у А (его тонкая черта ограждения), иначе как у А.
Узел между группами из разных вариантов — пересечение их прямых. Геометрия сломалась (пересечения, схлопнутая стена, контур комнаты) — виновные группы возвращаются к А.
А и Б в РАЗНЫХ местах листа (медиана расхождения концов > `vg_odno_mesto_cm`) — стены не смешиваются: берётся один план целиком, Б только при заметно большей принятой доле.
То же, если подгонка Б стартовала от найденного chamfer'ом положения, а не от сайта (`vg_celikom_starty`): привязка сайта там не принята.

Правка человека главнее обоих вариантов (`bez` — те же id стен, что `zam` пути сайта): эти стены и их общие вершины остаются как у А, судья их не оценивает и в счёт не берёт.
Подгонку Б вызывать с тем же `bez` — иначе план Б, взятый целиком, правку потеряет. Тот же `bez` — в `sajt_mimo`: раз человек правил стены на сайте, квартиру сайт нашёл.

Судья — `sudya_nezavisimyj` с тонкой чертой балконов и «окном» (14j), здесь он и выбирает, и меряет: приёмка шага — только глазом по кадрам.
Числа — `rules/vybor_ab.json`. Выключено → возвращается А/Б как были. В конвейер /try не встроено."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import numpy as np

import list_plana as LP
import podgonka_vershin as PV
import sudya_balkony as SB
import sudya_nezavisimyj as SN

HERE = Path(__file__).resolve().parent


def load_rules(path=None) -> dict:
    return json.loads(Path(path or HERE / 'rules' / 'vybor_ab.json').read_text(encoding='utf-8'))


def cfg_sudi(R: dict) -> dict:
    """настройки судьи для выбора: балконы по тонкой черте и «окно потеряно» включены здесь явно (в файле судьи они выключены)."""
    return dict(SB.load_rules(), **{k: k.split('_', 1)[1] in R['vg_sudya'] for k in SB.KEYS})


def sudit(plan, g, fit, R, ref=None, maski=None, bez=()) -> dict:
    RS = SN.load_rules()
    return SN.sudya(plan, g, fit, RS, maski=maski or SN.Maski(g, RS), plan_ref=ref, balkony=cfg_sudi(R), bez=bez)


def dolya_sten(sd: dict) -> float:
    n = sd['list']['steny_vsego']
    return sd['list']['steny_na_meste'] / n if n else 0.0


def sajt_mimo(sd_a: dict, odno_mesto, otryv, R=None, status=None, bez=()) -> dict:
    """sd_a — суд итога А; odno_mesto — найденное chamfer'ом положение совпадает с привязкой сайта (None — положения нет); otryv — оценка второго кандидата минус лучшего (None — соперника нет);
    status — итог поиска chamfer; bez — id стен, которые двигал человек: он смотрел план на сайте и принял его положение, поэтому признак молчит.
    → {'srabotal', 'dolya_a', 'odno_mesto', 'otryv', 'vyklyucheno'?}."""
    R = R or load_rules()
    out = {'srabotal': False, 'dolya_a': round(dolya_sten(sd_a), 3), 'odno_mesto': odno_mesto, 'otryv': None if otryv is None else round(float(otryv), 3)}
    if not R.get('vkl_sajt_mimo'):
        return dict(out, vyklyucheno=True)
    if bez:
        return dict(out, pravka_cheloveka=sorted(bez))
    out['srabotal'] = bool(out['dolya_a'] < float(R['sm_dolya_max']) and odno_mesto is False and (status in R['sm_statusy_bez_otryva'] or otryv is None or float(otryv) >= float(R['sm_otryv_min'])))
    return out


def _affine(fit):
    import tolshchina as TL
    topx, _s = TL.to_px_fn(LP.trebovat_prostuyu(fit, 'выбор А/Б'))
    q = topx(np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]]))
    return np.column_stack([q[1] - q[0], q[2] - q[0]]), q[0]


def _steny_cm(plan, li):
    k = SN.UNIT.get(plan.get('units', 'cm'), 1.0)
    walls = plan['levels'][li].get('walls') or []
    return walls, [(np.asarray(w['from'], float) * k, np.asarray(w['to'], float) * k) for w in walls], k


def _v_koordinaty_a(pb, fb, fa, li):
    """{id: (a, b)} стен Б в координатах плана А (см) — через пиксели листа."""
    Ja, ca = _affine(fa)
    Jb, cb = _affine(fb)
    Ji = np.linalg.inv(Ja)
    walls, wcm, _k = _steny_cm(pb, li)
    return {w.get('id'): tuple((Jb @ p + cb - ca) @ Ji.T for p in ab) for w, ab in zip(walls, wcm)}


def rashozhdenie_cm(pa, fa, pb, fb) -> float:
    """медиана расхождения одноимённых концов стен А и Б, см (на листе)."""
    d = []
    for li in range(min(len(pa['levels']), len(pb['levels']))):
        walls, wcm, _k = _steny_cm(pa, li)
        v = _v_koordinaty_a(pb, fb, fa, li)
        for w, ab in zip(walls, wcm):
            if w.get('id') in v:
                d += [float(np.hypot(*(v[w.get('id')][e] - ab[e]))) for e in (0, 1)]
    return float(np.median(d)) if d else float('inf')


def gruppy(wcm, idx, ugol_grad) -> list:
    """прямые цепочки: стены с общим узлом и углом между направлениями < ugol_grad. → список групп (списки индексов стен)."""
    n = len(wcm)
    par = list(range(n))

    def f(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    ug = []
    for a, b in wcm:
        d = b - a
        ug.append(math.degrees(math.atan2(d[1], d[0])) % 180.0)
    for i in range(n):
        for j in range(i + 1, n):
            if {idx[(i, 0)], idx[(i, 1)]} & {idx[(j, 0)], idx[(j, 1)]} and abs((ug[i] - ug[j] + 90.0) % 180.0 - 90.0) < ugol_grad:
                par[f(i)] = f(j)
    out = {}
    for i in range(n):
        out.setdefault(f(i), []).append(i)
    return list(out.values())


def reshenie_gruppy(stroki: list, balkon: bool, porog: float) -> tuple[str, str]:
    """stroki — [(длина см, статус А, доля А, статус Б, доля Б)] стен группы. → ('a'|'b', причина)."""
    ok = lambda s: s == 'na_meste'  # noqa: E731
    a_luchshe = any(ok(sa) and not ok(sb) for _L, sa, _da, sb, _db in stroki)
    b_luchshe = any(ok(sb) and not ok(sa) for _L, sa, _da, sb, _db in stroki)
    if a_luchshe:
        return 'a', 'судья принял у А, у Б нет'
    if balkon:
        return ('b', 'балкон: черта видна в новом месте') if b_luchshe else ('a', 'балкон: новой черты судья не видит')
    Ls = sum(L for L, _sa, da, _sb, db in stroki if da is not None and db is not None)
    if Ls > 0:
        raznica = sum(L * (da - db) for L, _sa, da, _sb, db in stroki if da is not None and db is not None) / Ls
        if raznica >= porog:
            return 'a', 'доля Б хуже на %.2f' % raznica
    return 'b', 'Б не хуже'


def _uzel(q, inc, istochnik, kontsy, X_a, idx, R):
    """положение узла q при выбранных источниках стен inc: все из А — узел А; все из Б — среднее концов Б; смесь — пересечение прямых."""
    src = {istochnik[i] for i in inc}
    if src == {'a'}:
        return X_a[q]
    pts = [kontsy[istochnik[i]][i][e] for i in inc for e in (0, 1) if idx[(i, e)] == q]
    x0 = np.mean(pts, axis=0)
    if src == {'b'}:
        return x0
    A, c = [], []
    for i in inc:
        p1, p2 = kontsy[istochnik[i]][i]
        d = p2 - p1
        L = float(np.hypot(*d))
        if L < 1e-6:
            continue
        nr = np.array([-d[1], d[0]]) / L
        A.append(nr)
        c.append(float(nr @ p1))
    lam = float(R['vg_prityazhenie'])
    A = np.vstack([np.array(A).reshape(-1, 2), lam * np.eye(2)])
    c = np.concatenate([np.array(c), lam * x0])
    x = np.linalg.lstsq(A, c, rcond=None)[0]
    hod = max(float(np.hypot(*(kontsy['b'][i][e] - kontsy['a'][i][e]))) for i in inc for e in (0, 1) if idx[(i, e)] == q)
    if float(np.hypot(*(x - X_a[q]))) > 1.5 * hod + float(R['vg_zapas_cm']):            # почти параллельные прямые уводят пересечение далеко — оставить А
        return X_a[q]
    return x


def vybor_grupp(g, do, pa, fa, pb, fb, R=None, sa=None, sb=None, start_rezhim=None, bez=()) -> tuple[dict, dict, dict]:
    """→ (план, привязка, журнал). do — план агента (эталон формы судьи). start_rezhim — откуда стартовала подгонка Б (`svodka.start.rezhim`); bez — id стен, которые двигал человек. Выключено → Б как есть."""
    R = R or load_rules()
    if not R.get('vkl_vybor_grupp'):
        return pb, fb, {'vyklyucheno': True}
    bez = set(bez or ())
    sa = sa or sudit(pa, g, fa, R, ref=do, bez=bez)
    sb = sb or sudit(pb, g, fb, R, ref=do, bez=bez)

    def dolya_dliny(sd):
        v = [x for wid, x in sd['steny'].items() if x['dolya'] is not None and wid not in bez]
        L = sum(x['L_px'] for x in v)
        return sum(x['L_px'] for x in v if x['status'] == 'na_meste') / L if L > 0 else 0.0
    rash = rashozhdenie_cm(pa, fa, pb, fb)
    zh = {'rashozhdenie_cm': round(rash, 1), 'dolya_a': round(dolya_dliny(sa), 3), 'dolya_b': round(dolya_dliny(sb), 3)}
    if bez:
        zh['pravka_cheloveka'] = sorted(bez)
    if rash > float(R['vg_odno_mesto_cm']) or start_rezhim in R['vg_celikom_starty']:     # Б построен от другого положения — стены А ему не соседи
        b = zh['dolya_b'] >= zh['dolya_a'] + float(R['vg_celikom_porog'])
        zh.update(rezhim='celikom_b' if b else 'celikom_a')
        return (pb, fb, zh) if b else (pa, fa, zh)
    RP = PV.load_rules()
    cfg = cfg_sudi(R)
    out, gr_zh, vse, sshito = copy.deepcopy(pa), [], [], False
    for li in range(len(pa['levels'])):
        walls, wcm, k = _steny_cm(pa, li)
        n = len(walls)
        if n == 0:
            continue
        X_a, idx = PV._uzly(wcm, float(RP['pv_uzel_cm']))
        zhest = PV._zhestkie(wcm, idx, [w.get('id') for w in walls], bez)
        for q, p_ in zhest.items():
            X_a[q] = p_
        vb = _v_koordinaty_a(pb, fb, fa, li) if li < len(pb['levels']) else {}
        kontsy = {'a': [tuple(X_a[idx[(i, e)]] for e in (0, 1)) for i in range(n)]}
        kontsy['b'] = [vb.get(w.get('id'), kontsy['a'][i]) for i, w in enumerate(walls)]
        vidy = SB.vidy_sten(pa, cfg)
        G = gruppy([(np.asarray(a), np.asarray(b)) for a, b in kontsy['a']], idx, float(R['vg_ugol_grad']))
        istochnik = ['a'] * n
        zapisi = []
        for gr in G:
            stroki = []
            svob = [i for i in gr if walls[i].get('id') not in bez]          # стены человека в решении группы не участвуют и остаются как у А
            for i in svob:
                wid = walls[i].get('id')
                x, y = sa['steny'].get(wid) or {}, sb['steny'].get(wid) or {}
                stroki.append((float(np.hypot(*(wcm[i][1] - wcm[i][0]))), x.get('status'), x.get('dolya'), y.get('status'), y.get('dolya')))
            balkon = any((vidy.get(walls[i].get('id')) or {}).get('balkon') for i in svob)
            if not svob:
                kto, pochemu = 'a', 'правка человека'
            elif any(walls[i].get('id') not in vb for i in svob):
                kto, pochemu = 'a', 'в Б такой стены нет'
            else:
                kto, pochemu = reshenie_gruppy(stroki, balkon, float(R['vg_porog']))
            for i in svob:
                istochnik[i] = kto
            zapisi.append({'steny': [walls[i].get('id') for i in gr], 'vzyato': kto, 'pochemu': pochemu, 'balkon': balkon})
        rooms0, rooms_idx = [], []
        for r in pa['levels'][li].get('rooms') or []:
            P = np.array(r.get('polygon') or [], float).reshape(-1, 2) * k
            ids_ = None
            if len(P) >= 3:
                ids_ = []
                for p in P:
                    d = [float(np.hypot(*(cc - p))) for cc in X_a]
                    q = int(np.argmin(d))
                    ids_.append(q if d[q] <= float(RP['pv_uzel_cm']) else None)
            rooms0.append(P)
            rooms_idx.append(ids_)
        tcm = [float(w.get('thickness') or 0.0) * k or 12.0 for w in walls]
        inc = [[i for i in range(n) if q in (idx[(i, 0)], idx[(i, 1)])] for q in range(len(X_a))]
        otkaty = []
        ids = [w.get('id') for w in walls]

        def narush(Y):
            return set(PV._proverki(wcm, Y, idx, n, rooms0, rooms_idx, X_a, RP, lambda P: PV._warp(P, X_a, Y), tcm)[0])
        styki = ([], [])
        for _shag in range(len(G) + 1):
            X = np.array([X_a[q] if q in zhest else _uzel(q, inc[q], istochnik, kontsy, X_a, idx, R) for q in range(len(X_a))])
            if all(s == 'a' for s in istochnik):
                styki = ([], [])
                break
            if RP.get('pv_styk_seredina'):          # стена из одного варианта, хозяйка из другого — стык не рвётся; до проверки геометрии, иначе «прошла насквозь» откатит группу
                bylo_pl = narush(X)
                X, *styki = PV.sshit_styki(X_a, X, idx, n, tcm, RP, ids, bez, lambda Y: bool(narush(Y) - bylo_pl))
            cul, why = PV._proverki(wcm, X, idx, n, rooms0, rooms_idx, X_a, RP, lambda P: PV._warp(P, X_a, X), tcm)
            plohie = [z for z, gr in zip(zapisi, G) if z['vzyato'] == 'b' and set(gr) & set(cul)]
            if not why:
                break
            if not plohie:                                        # виновные уже из А, а геометрию ломают соседи по узлу
                sosedi = {j for i in cul for q in (idx[(i, 0)], idx[(i, 1)]) for j in inc[q]}
                plohie = [z for z, gr in zip(zapisi, G) if z['vzyato'] == 'b' and set(gr) & sosedi] or [z for z in zapisi if z['vzyato'] == 'b']
            for z in plohie:
                z.update(vzyato='a', pochemu='откат: ' + why[:80])
                for i in G[zapisi.index(z)]:
                    istochnik[i] = 'a'
            otkaty.append(why[:120])
        if styki[0] or styki[1]:
            st = zh.setdefault('styki', {'sshity': [], 'ne_sshity': []})
            st['sshity'] += styki[0]
            st['ne_sshity'] += styki[1]
            sshito = sshito or bool(styki[0])                      # план уже не дословный А/Б
        gr_zh += zapisi
        vse += istochnik
        if otkaty:
            zh.setdefault('otkaty', []).extend(otkaty)
        if any(s == 'b' for s in istochnik):
            nov = PV._primenit(pa, li, X_a, X, idx, walls, k, RP)
            lv = nov['levels'][li]
            ob = {o.get('id'): o for o in (pb['levels'][li].get('openings') or [])}
            wl = {w.get('id'): w for w in lv.get('walls') or []}
            iz_b = {walls[i].get('id') for i in range(n) if istochnik[i] == 'b'}
            kb = SN.UNIT.get(pb.get('units', 'cm'), 1.0)
            for o in lv.get('openings') or []:                    # проёмы стен из Б — место и ширина как в Б, но не за концом стены
                q = ob.get(o.get('id'))
                if q is None or o.get('wall') not in iz_b or q.get('offset') is None or q.get('width') is None:
                    continue
                L = float(np.hypot(*(np.array(wl[o['wall']]['to'], float) - np.array(wl[o['wall']]['from'], float))))
                sh = min(float(q['width']) * kb / k, L)
                o['width'] = round(sh, 4)
                o['offset'] = round(max(0.0, min(float(q['offset']) * kb / k, L - sh)), 4)
            out['levels'][li] = lv
    zh.update(rezhim='po_gruppam', grupp=len(gr_zh), iz_b=sum(1 for z in gr_zh if z['vzyato'] == 'b'), gruppy=gr_zh)
    if vse and all(s == 'b' for s in vse) and not sshito:          # весь план из Б — отдать Б дословно
        return pb, fb, dict(zh, rezhim='vse_iz_b')
    if not vse or all(s == 'a' for s in vse):
        return pa, fa, dict(zh, rezhim='vse_iz_a')
    return out, fa, zh
