#!/usr/bin/env python3
"""Проверка «прорези» (T-20261212-01 п.5–7, слово владельца TG 5030: «в корпусной мебели, если прорезей ящиков нет, — это брак»).

Что меряет. Карта глубины фасада СПЕРЕДИ (ортографически, по точкам на поверхности, ячейка по умолчанию 2 мм): у корпусной мебели ящики и дверцы
разделены щелями — узкие канавки на фасаде, глубже плоскости фасада. Щель = строка (или столбец) карты, где в середине фасада большая доля ячеек лежит глубже
плоскости фасада на ≥ `min_mm` и выше шума (3 × медианное отклонение). Соседние строки склеиваются. Результат — число горизонтальных и вертикальных швов,
их глубина, габарит фасада. Модель без швов у корпусной роли — `ne_proshla` («нет прорезей»); слабые швы (доля 0,3–0,6) — отдельно, в числах, глазом.

Что НЕ меряет. Сравнения с числом ящиков НА ФОТО нет (оно требует чтения фото; идёт глазом по листу «фото | перед»). Шов, нарисованный только текстурой
(геометрия плоская), этой проверкой виден как «нет прорезей» — это и есть брак по слову владельца (в браузере без normal-карты он не читается), но причину
(форма или текстура) различает шаг 1 документа владельца — промежуточные меши.
Фасад — та из двух сторон (±z после выравнивания), где швов больше; задняя стенка швов не имеет.

Статус — как у шагов (`kontrakt.STATUSY`): proshla · ne_proshla · ne_provereno (файл не читается, нет граней) · ne_primenyaetsya (роль не корпусная).

    python3 tools/scout/konveyer/proreza.py <glb> [--role комод] [--png карта.png]        один файл
    python3 tools/scout/konveyer/proreza.py --spisok список.tsv [--json отчёт.json]       glb<TAB>роль<TAB>имя
    python3 tools/scout/konveyer/proreza.py --selftest
Выход: 0 — у всех корпусных швы есть; 2 — нет. Деньги 0 долл., сеть не нужна."""
import argparse
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(SCOUT))
for _p in (ROOT, os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.scout.konveyer import kontrakt as K  # noqa: E402

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = K.STATUSY

def _pravila():
    """Пороги и корпусные роли — из rules/forma-check.json (разделы proreza и rear.roles): в коде чисел и своих списков ролей нет (совет 297 P1)."""
    with open(os.path.join(SCOUT, 'rules', 'forma-check.json'), encoding='utf-8') as fh:
        d = json.load(fh)
    R = {k: v for k, v in d['proreza'].items() if k != '_'}
    return R, tuple(str(x).lower() for x in d['rear']['roles'])


DEFAULTS, KORPUSNYE = _pravila()          # KORPUSNYE: точное совпадение роли (открытых стенок, витрин, стеллажей в rear.roles нет → ne_primenyaetsya, а не ложный брак)


def _tochki(v, f, n, rng):
    """n точек на поверхности, число на треугольник ∝ площади. → (n, 3) float32."""
    t = v[f]
    ar = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) / 2
    if ar.sum() <= 0:
        return np.zeros((0, 3), np.float32)
    idx = rng.choice(len(f), size=n, p=ar / ar.sum())
    r1, r2 = np.sqrt(rng.random(n)), rng.random(n)
    a, b, c = t[idx, 0], t[idx, 1], t[idx, 2]
    return ((1 - r1)[:, None] * a + (r1 * (1 - r2))[:, None] * b + (r1 * r2)[:, None] * c).astype(np.float32)


def karta_glubiny(v, f, storona=1, R=None, seed=0):
    """Карта глубины фасада со стороны storona (+1: смотрим с +z, −1: с −z). → (D мм от самой передней точки, занято, ячейка мм, (x0, y0)) или None."""
    R = R or DEFAULTS
    v = np.asarray(v, float)
    lo, hi = v.min(0), v.max(0)
    W, H, Dp = hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]
    if min(W, H, Dp) <= 0:
        return None
    cell = max(R['yachejka_mm'] / 1000.0, max(W, H) / R['max_yacheek'])
    nx, ny = int(W / cell) + 1, int(H / cell) + 1
    n = int(min(9e6, max(2e5, R['tochek_na_yachejku'] * W * H / cell ** 2 * 2.5)))
    rng = np.random.default_rng(seed)
    D = np.full(nx * ny, np.inf, np.float32)
    left = n
    while left > 0:                                                         # кусками: память
        k = min(left, 1_500_000)
        p = _tochki(v, np.asarray(f), k, rng)
        left -= k
        if not len(p):
            return None
        ix = np.clip(((p[:, 0] - lo[0]) / cell).astype(np.int64), 0, nx - 1)
        iy = np.clip(((p[:, 1] - lo[1]) / cell).astype(np.int64), 0, ny - 1)
        d = (hi[2] - p[:, 2]) if storona > 0 else (p[:, 2] - lo[2])         # глубина от передней плоскости габарита
        np.minimum.at(D, iy * nx + ix, d)
    D = D.reshape(ny, nx)
    occ = np.isfinite(D)
    return D * 1000.0, occ, cell * 1000.0, (float(lo[0]), float(lo[1])), float(Dp * 1000.0)


def _ploskost(D, occ, cell_mm, z0, popytok=400, dopusk_mm=2.0, seed=1):
    """Наклонная плоскость фасада z = a + b·x + c·y (мм) по карте глубины: RANSAC, больше всего ячеек в пределах dopusk_mm. Берём лишь если она лучше постоянной z0
    (больше ячеек в допуске) — у ровного фасада остаётся z0. → массив той же формы, что D, или None."""
    ys, xs = np.nonzero(occ)
    if len(ys) < 300:
        return None
    rng = np.random.default_rng(seed)
    if len(ys) > 30000:
        k = rng.choice(len(ys), 30000, replace=False)
        ys, xs = ys[k], xs[k]
    X = xs * cell_mm
    Y = ys * cell_mm
    Z = D[ys, xs].astype(float)
    base = int((np.abs(Z - z0) <= dopusk_mm).sum())
    best, best_n = None, base
    for _ in range(popytok):
        i = rng.choice(len(Z), 3, replace=False)
        A = np.c_[np.ones(3), X[i], Y[i]]
        try:
            a, b, c = np.linalg.solve(A, Z[i])
        except np.linalg.LinAlgError:
            continue
        if abs(b) > 0.6 or abs(c) > 0.6:                                    # наклон круче ~30° — не фасад
            continue
        n = int((np.abs(Z - (a + b * X + c * Y)) <= dopusk_mm).sum())
        if n > best_n:
            best, best_n = (a, b, c), n
    if best is None or best_n < 1.5 * base:                                 # наклонную берём только при явном выигрыше — у ровного фасада остаётся постоянная z0
        return None
    m = np.abs(Z - (best[0] + best[1] * X + best[2] * Y)) <= dopusk_mm      # уточнение по внутренним точкам
    a, b, c = np.linalg.lstsq(np.c_[np.ones(m.sum()), X[m], Y[m]], Z[m], rcond=None)[0]
    gy, gx = np.mgrid[0:D.shape[0], 0:D.shape[1]]
    return (a + b * gx * cell_mm + c * gy * cell_mm).astype(np.float32)


def shvy(D, occ, cell_mm, glubina_mm, R=None):
    """Швы по карте глубины → словарь чисел."""
    R = R or DEFAULTS
    ny, nx = D.shape
    # плоскость фасада — самая частая глубина среди занятых ячеек (гистограмма по 1 мм)
    d = D[occ]
    if d.size < 100:
        return None
    hb = np.bincount(np.clip(d.astype(np.int64), 0, 100000))
    pk = float(np.argmax(np.convolve(hb, np.ones(3), 'same')))
    z0 = float(np.median(d[np.abs(d - pk - 0.5) <= 1.5]))
    best = _shvy_r(D - z0, occ, cell_mm, glubina_mm, R, z0)                 # + глубже плоскости фасада, − выступает
    plos = _ploskost(D, occ, cell_mm, z0)                                   # наклонная плоскость фасада (перекошенный корпус: фасад не по осям)
    if plos is not None:                                                    # берём вариант, где швов больше: у ровного фасада наклонная даёт ступени у краёв, у перекошенного — одна честная
        alt = _shvy_r(D - plos, occ, cell_mm, glubina_mm, R, z0)
        if alt is not None and (best is None or alt['gor_shvov'] + alt['vert_shvov'] > best['gor_shvov'] + best['vert_shvov']):
            alt['naklon'] = True
            best = alt
    return best


def _shvy_r(r, occ, cell_mm, glubina_mm, R, z0):
    """Швы по карте отклонений от плоскости фасада r (мм)."""
    ny, nx = r.shape
    py, px = int(R['pole'] * ny), int(R['pole'] * nx)
    mid = np.zeros_like(occ)
    mid[py:ny - py, px:nx - px] = True
    fas = mid & occ & (np.abs(r) < 0.5 * max(glubina_mm, 1.0))              # ячейки, лежащие в слое фасада, не выступы и не дальние полки
    if fas.sum() < 100:
        return None
    noise = float(np.median(np.abs(r[fas & (np.abs(r) < 3.0)] - np.median(r[fas & (np.abs(r) < 3.0)])))) if (fas & (np.abs(r) < 3.0)).any() else 0.0
    porog = max(R['min_mm'], 3.0 * noise)
    shel = mid & ((r >= porog) & (r <= min(R['max_dolya_glubiny'] * glubina_mm, R['max_mm'])) | (~occ & True))   # щель: глубже порога, не глубже доли; дыра в выборке тоже — но считаем отдельно ниже
    shel &= occ                                                             # дыра без точек — не щель (нечего мерить)
    out = {'z0_mm': round(z0, 1), 'shum_mm': round(noise, 2), 'porog_mm': round(porog, 2)}
    for imya, ax in (('gor', 1), ('vert', 0)):
        zan = (mid & occ).sum(axis=ax).astype(float)                       # занятых серединных ячеек в строке (ax=1) / столбце (ax=0)
        dolya = np.where(zan > 0.5 * (nx if ax == 1 else ny) * (1 - 2 * R['pole']), shel.sum(axis=ax) / np.maximum(zan, 1), 0.0)
        for kl, lim in (('shvov', R['dolya_shva']), ('slabyh', R['dolya_slabogo'])):
            idx = np.where(dolya >= lim)[0]
            grp, cur, last = [], [], None
            for i in idx:
                if last is not None and i - last > R['sliyanie']:
                    grp.append(cur)
                    cur = []
                cur.append(int(i))
                last = int(i)
            if cur:
                grp.append(cur)
            grp = [g for g in grp if len(g) * cell_mm <= R['max_shirina_mm']]
            out[f'{imya}_{kl}'] = len(grp)
            if kl == 'shvov':
                gl = [float(np.median(r[i, mid[i] & occ[i]] if ax == 1 else r[mid[:, i] & occ[:, i], i])) for g in grp for i in g[:1]]
                out[f'{imya}_glubina_mm'] = [round(x, 1) for x in gl]
                out[f'{imya}_shirina_mm'] = [round(len(g) * cell_mm, 1) for g in grp]
    return out


def izmerit_vershiny(v, f, role='', R=None, png=None, vyrovneno=None):
    """Вершины/грани выровненной модели (м, y вверх) → {'status','prichina','chisla'}.
    `vyrovneno` — как выровнена модель: True (план шага «форма» сработал), False (выравнивание не удалось — мера идёт по невыровненной модели, порогам в мм верить нельзя), None (модель пришла уже выровненной)."""
    R = R or DEFAULTS
    role_l = (role or '').lower().strip()
    korp = role_l in KORPUSNYE
    chisla = {'rol': role, 'korpusnaya': korp, 'vyrovneno': vyrovneno}
    v = np.asarray(v, float)
    f = np.asarray(f)
    if not len(f):
        return {'status': NE_PROVERENO, 'prichina': 'в модели нет граней', 'chisla': chisla}
    best = None
    ext = v.max(0) - v.min(0)
    storony = [('+z', v, 1), ('-z', v, -1)]
    if ext[0] < ext[2]:                    # Ш < Г: при перепутанных осях фасад мог оказаться на боку (совет 297 P2) — смотрим и ±x (модель повёрнута на 90° вокруг вертикали)
        vx = np.stack([v[:, 2], v[:, 1], -v[:, 0]], axis=1)
        storony += [('+x', vx, 1), ('-x', vx, -1)]
    for nm, vv, st in storony:
        m = karta_glubiny(vv, f, st, R)
        if m is None:
            continue
        D, occ, cell, org, Dp = m
        s = shvy(D, occ, cell, Dp, R)
        if s is None:
            continue
        k = s['gor_shvov'] + s['vert_shvov']
        if best is None or k > best[0]:
            best = (k, nm, s, D, occ, cell, org)
    if best is None:
        return {'status': NE_PROVERENO, 'prichina': 'карта глубины фасада не построилась (мало точек)', 'chisla': chisla}
    k, nm, s, D, occ, cell, org = best
    chisla.update(s)
    chisla['fasad'] = nm
    chisla['yachejka_mm'] = round(cell, 2)
    chisla['shvov_vsego'] = k
    chisla['slabyh_vsego'] = s['gor_slabyh'] + s['vert_slabyh']
    if png:
        _png(D, occ, png)
    if not korp:
        return {'status': NE_PRIMENYAETSYA, 'prichina': 'роль не корпусная — прорези не требуются', 'chisla': chisla}
    if k == 0:
        slab = chisla['slabyh_vsego']
        return {'status': NE_PROSHLA, 'prichina': ('proreza: на фасаде нет прорезей (швов 0' + (f', слабых {slab} — смотреть глазом' if slab else '')
                                                  + '): ящики/дверцы не читаются — брак формы корпусной мебели'), 'chisla': chisla}
    return {'status': PROSHLA, 'prichina': '', 'chisla': chisla}


def _png(D, occ, path):
    """Карта глубины фасада как картинка (светлее — ближе; щели тёмные): для глаза. Сверху вниз как на фасаде."""
    from PIL import Image
    d = np.where(occ, D, np.nan)
    lo, hi = np.nanpercentile(d, 2), np.nanpercentile(d, 98)
    g = np.clip((hi - d) / max(hi - lo, 1e-6), 0, 1)
    g = np.nan_to_num(g, nan=0.0)
    Image.fromarray((255 * g[::-1]).astype(np.uint8)).save(path)


def izmerit_glb(glb, role='', R=None, png=None, karta_sm=None):
    """`karta_sm` — карточка Ш×В×Г, см: нужна для СЫРОЙ модели генератора (куб ≈ 1, фасад повёрнут в рамке камеры фото): модель выравнивается тем же `mesh_rovno_razmer.plan`, что шаг «форма»
    (низ, поворот в плане, масштаб), затем приводится к высоте карточки — пороги швов в мм честные. Без карточки — модель берётся как есть (уже выровненная шагом «форма»)."""
    import mesh_rovno_razmer as RR
    import mesh_c_pose as P
    import remlab_tmp
    with remlab_tmp.tmpdir('proreza-') as work:
        try:
            flat, _cut = RR.flatten(glb, work, keep_scale=True)
            v, f = P.load(flat)
        except Exception as e:  # noqa: BLE001
            return {'status': NE_PROVERENO, 'prichina': f'файл не прочитан: {type(e).__name__}: {str(e)[:160]}', 'chisla': {'rol': role}}
        vyr = None
        if karta_sm:
            v = np.asarray(v, float)
            vyr = False
            try:
                M, _sh, _rep, _why = RR.plan(v, list(karta_sm), role, force_level=True, stretch_limit=1e9, f=f, minrect=True)
                if M is not None:
                    v = v @ np.asarray(M).T
                    vyr = True
            except Exception:  # noqa: BLE001                      # не выровнялась — берём как есть (vyrovneno=False в числах), ниже масштаб по высоте
                vyr = False
            h = float(v[:, 1].max() - v[:, 1].min())
            if h > 0:
                v = v * (float(karta_sm[1]) / 100.0 / h)
        return izmerit_vershiny(v, f, role, R, png, vyrovneno=vyr)


def po_spisku(put, R=None, pngdir=None):
    out = []
    for line in open(put, encoding='utf-8'):
        a = line.rstrip('\n').split('\t')
        if len(a) < 3 or not a[0].strip():
            continue
        png = os.path.join(pngdir, a[2].replace(':', '_').replace(' ', '_')[:60] + '.png') if pngdir else None
        r = izmerit_glb(a[0], a[1], R, png)
        r['nomer'] = a[2]
        out.append(r)
    return out


def _stroka(r):
    c = r['chisla']
    return '%-44s %-15s швов г/в %s/%s слабых %s глубина %s/%s  %s' % (r.get('nomer', '')[:44], r['status'], c.get('gor_shvov', ''), c.get('vert_shvov', ''),
                                                                    c.get('slabyh_vsego', ''), c.get('gor_glubina_mm', ''), c.get('vert_glubina_mm', ''), r['prichina'][:80])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('glb', nargs='?')
    ap.add_argument('--role', default='')
    ap.add_argument('--png')
    ap.add_argument('--pngdir')
    ap.add_argument('--spisok')
    ap.add_argument('--json')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.spisok:
        rows = po_spisku(a.spisok, None, a.pngdir)
    elif a.glb:
        r = izmerit_glb(a.glb, a.role, None, a.png)
        r['nomer'] = os.path.basename(a.glb)
        rows = [r]
    else:
        ap.error('нужен <glb> или --spisok')
    for r in rows:
        print(_stroka(r))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=1)
    return 0 if rows and all(r['status'] in (PROSHLA, NE_PRIMENYAETSYA) for r in rows) else 2


def komod(sloty=3, glubina_mm=3.0, shirina_mm=6.0, w=0.9, h=0.8, d=0.45):
    """Тест-модель: короб w×h×d (м), на передней грани (+z) sloty-1 горизонтальных канавок (ящики). Канавка — вырезанная полоса: передняя грань собрана
    из слоёв, между ящиками полоса отодвинута на glubina_mm. → (v, f)."""
    v, f = [], []

    def quad(p0, p1, p2, p3):
        b = len(v)
        v.extend([p0, p1, p2, p3])
        f.extend([[b, b + 1, b + 2], [b, b + 2, b + 3]])
    g, s = glubina_mm / 1000.0, shirina_mm / 1000.0
    ys = [0.0]
    for i in range(1, sloty):
        ys += [h * i / sloty - s / 2, h * i / sloty + s / 2]
    ys.append(h)
    z = d / 2
    for i in range(0, len(ys), 2):                                          # ящики — передняя плоскость z = d/2
        y0, y1 = ys[i], ys[i + 1]
        quad((-w / 2, y0, z), (w / 2, y0, z), (w / 2, y1, z), (-w / 2, y1, z))
        quad((-w / 2, y0, -z), (-w / 2, y1, -z), (w / 2, y1, -z), (w / 2, y0, -z))                  # зад
        quad((-w / 2, y0, -z), (-w / 2, y0, z), (-w / 2, y1, z), (-w / 2, y1, -z))                  # бок
        quad((w / 2, y0, -z), (w / 2, y1, -z), (w / 2, y1, z), (w / 2, y0, z))
    if sloty > 1 and g > 0:
        for i in range(1, len(ys) - 1, 2):                                  # полосы канавок: дно на g глубже + стенки
            y0, y1 = ys[i], ys[i + 1]
            quad((-w / 2, y0, z - g), (w / 2, y0, z - g), (w / 2, y1, z - g), (-w / 2, y1, z - g))
            quad((-w / 2, y0, z), (w / 2, y0, z), (w / 2, y0, z - g), (-w / 2, y0, z - g))
            quad((-w / 2, y1, z - g), (w / 2, y1, z - g), (w / 2, y1, z), (-w / 2, y1, z))
    else:
        pass
    quad((-w / 2, 0, -z), (w / 2, 0, -z), (w / 2, 0, z), (-w / 2, 0, z))
    quad((-w / 2, h, -z), (-w / 2, h, z), (w / 2, h, z), (w / 2, h, -z))
    return np.array(v, float), np.array(f, int)


def selftest():
    ok = True

    def chk(name, cond):
        nonlocal ok
        print(('ok   ' if cond else 'FAIL ') + name)
        ok = ok and bool(cond)
    v, f = komod(3)
    r = izmerit_vershiny(v, f, 'комод')
    chk('комод с 3 ящиками: 2 горизонтальных шва, статус proshla (%s)' % {k: r['chisla'].get(k) for k in ('gor_shvov', 'vert_shvov', 'gor_glubina_mm')}, r['status'] == PROSHLA and r['chisla']['gor_shvov'] == 2)
    v, f = komod(1)
    r = izmerit_vershiny(v, f, 'комод')
    chk('гладкий короб без прорезей: ne_proshla «нет прорезей»', r['status'] == NE_PROSHLA and 'нет прорезей' in r['prichina'] and r['chisla']['shvov_vsego'] == 0)
    v, f = komod(3, glubina_mm=0.4)
    chk('канавка 0,4 мм (ниже порога) — не шов', izmerit_vershiny(v, f, 'комод')['chisla']['gor_shvov'] == 0)
    v, f = komod(4)
    chk('4 ящика — 3 шва', izmerit_vershiny(v, f, 'тумба')['chisla']['gor_shvov'] == 3)
    v, f = komod(1)
    chk('не корпусная роль — ne_primenyaetsya', izmerit_vershiny(v, f, 'диван')['status'] == NE_PRIMENYAETSYA)
    chk('нет граней — ne_provereno', izmerit_vershiny(np.zeros((3, 3)), np.zeros((0, 3), int), 'комод')['status'] == NE_PROVERENO)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
