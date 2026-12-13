"""Волнистость плоских граней корпусной мебели: мерка и выпрямление (T-20261212-08, вопрос владельца TG 5215: ровный фасад тумбы Дигарс 258224 вышел косыми волнами).
Мерка — ЧИСЛО, не глаз: по карте глубины фасада (та же, что у «прорези», `proreza.karta_glubiny`) подбирается плоскость фасада и считается широкая составляющая отклонения от неё:
остаток → медиана окном `mediana_mm` (узкие щели/швы окно съедает, они не волна) → гаусс `gauss_mm` → в центральной части фасада (отступ `kraj_dolya` от края) берутся
`vol_rms_mm` (среднеквадратичное) и `vol_p95_mm` (95-й процентиль модуля). Идеальный плоский фасад — 0; пороги и окна — `rules/forma-check.json:volnistost` (в коде чисел нет).
Выпрямление (код, без нейросети): та же широкая составляющая вычитается из вершин фасада вдоль нормали фасада (только вершины в слое `zona_mm` у плоскости, у краёв плавно на 0 на длине
`taper_mm`) — щели, ручки, рёбра и топология не трогаются.
    python tools/scout/konveyer/volnistost.py GLB РОЛЬ [--karta Ш,В,Г] [--out ВЫПРЯМЛЕННЫЙ.glb]      # мерка (и, с --out, выпрямленная модель)
Тест: tests/test_volnistost.py."""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import proreza as PR  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = K.STATUSY


def _pravila():
    with open(os.path.join(PR.SCOUT, 'rules', 'forma-check.json'), encoding='utf-8') as fh:
        d = json.load(fh)
    return {k: v for k, v in d['volnistost'].items() if k != '_'}


VR = _pravila()


def _ndi():
    import scipy.ndimage as ndi
    return ndi


def _ploskost_fasada(D, occ, cell_mm, Dp, V=None):
    """Плоскость фасада z = a + b·x + c·y (мм глубины) по карте D: старт — самая населённая глубина (мода, ячейки 1 мм в передней половине габарита), далее МНК с отсевом по `zona_mm`.
    → (a, b, c, маска ячеек фасада) или None."""
    V = V or VR
    zona = float(V['zona_mm'])
    ys, xs = np.nonzero(occ)
    if len(ys) < int(V['min_yacheek']):
        return None
    Z = D[ys, xs].astype(float)
    ok = Z < Dp * 0.5 + 1.0
    if ok.sum() < int(V['min_yacheek']):
        return None
    h, e = np.histogram(Z[ok], bins=max(8, int(np.ceil(Z[ok].max() - Z[ok].min()))))
    z0 = 0.5 * (e[int(np.argmax(h))] + e[int(np.argmax(h)) + 1])
    X, Y = xs * cell_mm, ys * cell_mm
    a, b, c = z0, 0.0, 0.0
    sel = np.abs(Z - z0) <= zona
    for it in range(4):
        if sel.sum() < int(V['min_yacheek']):
            return None
        a, b, c = np.linalg.lstsq(np.c_[np.ones(sel.sum()), X[sel], Y[sel]], Z[sel], rcond=None)[0]
        r = Z - (a + b * X + c * Y)
        s = max(1.0, float(np.std(r[sel])))
        sel = np.abs(r) <= max(zona * 0.6, 2.0 * s) if it < 3 else np.abs(r) <= zona
    mask = np.zeros(D.shape, bool)
    mask[ys[sel], xs[sel]] = True
    return float(a), float(b), float(c), mask


def _shirokaya(D, occ, cell_mm, plos, V=None):
    """Широкая составляющая отклонения фасада от плоскости: (broad мм той же формы, что D, mask фасада, центральная маска)."""
    V = V or VR
    ndi = _ndi()
    a, b, c, mask = plos
    gy, gx = np.mgrid[0:D.shape[0], 0:D.shape[1]]
    P = a + b * gx * cell_mm + c * gy * cell_mm
    r = np.where(mask, D - P, 0.0).astype(np.float32)
    k = max(3, int(round(float(V['mediana_mm']) / cell_mm)) | 1)
    rm = ndi.median_filter(r, size=k, mode='nearest')
    sg = max(1.0, float(V['gauss_mm']) / cell_mm)
    num = ndi.gaussian_filter(np.where(mask, rm, 0.0), sg)
    den = ndi.gaussian_filter(mask.astype(np.float32), sg)
    broad = np.where(den > 1e-3, num / np.maximum(den, 1e-3), 0.0).astype(np.float32)
    ys, xs = np.nonzero(mask)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    mk = max(2, int(round(float(V['kraj_dolya']) * max(y1 - y0, x1 - x0))))
    core = np.zeros(D.shape, bool)
    core[y0 + mk:y1 - mk + 1, x0 + mk:x1 - mk + 1] = True
    core &= mask
    return broad, P, mask, core


def _storony(v):
    ext = v.max(0) - v.min(0)
    s = [('+z', v, 1), ('-z', v, -1)]
    if ext[0] < ext[2]:                                  # Ш < Г: фасад мог оказаться на боку (как у proreza)
        vx = np.stack([v[:, 2], v[:, 1], -v[:, 0]], axis=1)
        s += [('+x', vx, 1), ('-x', vx, -1)]
    return s


def _vstavki(D, occ, cell, Dp, plos, V):
    """Плоские участки не на уровне главной плоскости фасада — вставки купе на своей дорожке, утопленные полотна (директор 13.12, шкаф-купе: мерилась
    одна плоскость, третья дверца мимо). Плоскости ищутся по очереди среди оставшихся ячеек; мелкие (меньше `vstavka_min_dolya` лица) не меряются; края каждого куска
    отступают на `vstavka_otstup_mm` — ступенька у рамы не волна. → [{'p95', 'dolya', 'glubina_mm'}]."""
    ndi = _ndi()
    ost = occ & ~plos[3]
    vsego = max(1, int(occ.sum()))
    g0 = float(np.median(D[plos[3]]))
    otstup = max(1, int(round(float(V['vstavka_otstup_mm']) / cell)))
    out = []
    for _ in range(int(V['vstavok_max'])):
        if ost.sum() < float(V['vstavka_min_dolya']) * vsego:
            break
        pl = _ploskost_fasada(D, ost, cell, Dp, V)
        if pl is None:
            break
        m = pl[3] & ost
        if not m.any():
            break
        ost = ost & ~m
        if m.sum() < float(V['vstavka_min_dolya']) * vsego:
            continue
        broad, _P, _m, _core = _shirokaya(D, occ, cell, (pl[0], pl[1], pl[2], m), V)
        celoe = ndi.binary_closing(m, iterations=2) & occ                              # одиночные дырки растра не должны съедать всю середину при отступе
        core = ndi.binary_erosion(celoe, iterations=otstup) & m
        if core.sum() < int(V['min_yacheek']):
            continue
        out.append({'p95': round(float(np.percentile(np.abs(broad[core]), 95)), 2), 'dolya': round(float(m.sum()) / vsego, 3), 'glubina_mm': round(float(np.median(D[m])) - g0, 1)})
    return out


def izmerit_vershiny(v, f, role='', V=None, R=None, storona=None):
    """Мерка волнистости фасада выровненной модели (м, y вверх) → {'status','prichina','chisla'}; чисел-порогов нет в коде — `rules/forma-check.json:volnistost`.
    `storona` ('+z' …) — фасад задан извне (перёд из постановки, З21 13.12: комод 15473120 — по числу ровных ячеек выбирался зад с волной 3,1 мм вместо перёда с изломом 5,3 мм);
    None — прежнее: сторона, где больше ровных ячеек (нужно, когда перёд неизвестен: `vypryamit`, лист волн)."""
    V = V or VR
    role_l = (role or '').lower().strip()
    korp = role_l in PR.KORPUSNYE
    chisla = {'rol': role, 'korpusnaya': korp}
    if not korp:
        return {'status': NE_PRIMENYAETSYA, 'prichina': f'роль «{role}» не корпусная (rear.roles): плоских фасадов не требуем', 'chisla': chisla}
    v = np.asarray(v, float)
    f = np.asarray(f)
    best = None
    for nm, vv, st in _storony(v):
        if storona is not None and nm != storona:
            continue
        m = PR.karta_glubiny(vv, f, st, R)
        if m is None:
            continue
        D, occ, cell, org, Dp = m
        plos = _ploskost_fasada(D, occ, cell, Dp, V)
        if plos is None:
            continue
        n = int(plos[3].sum())
        if best is None or n > best[0]:
            best = (n, nm, D, occ, cell, Dp, plos)
    if best is None:
        return {'status': NE_PROVERENO, 'prichina': 'плоскость фасада не найдена (мало ячеек)' + (f' на стороне {storona}' if storona else ''), 'chisla': chisla}
    n, nm, D, occ, cell, Dp, plos = best
    broad, P, mask, core = _shirokaya(D, occ, cell, plos, V)
    if core.sum() < int(V['min_yacheek']):
        return {'status': NE_PROVERENO, 'prichina': 'центральная часть фасада слишком мала', 'chisla': {**chisla, 'fasad': nm}}
    bb = broad[core]
    rms = float(np.sqrt(np.mean(bb ** 2)))
    p95 = float(np.percentile(np.abs(bb), 95))
    gy_, gx_ = np.gradient(broad, cell)                                              # уклон волны: мм на мм → градусы (на глаз волну даёт именно он — свет скользит по граням)
    ugol = np.degrees(np.arctan(np.hypot(gx_, gy_)))[core]
    chisla.update({'ugol_p95_grad': round(float(np.percentile(ugol, 95)), 3), 'fasad': nm, 'vol_rms_mm': round(rms, 2), 'vol_p95_mm': round(p95, 2), 'vol_razmah_mm': round(float(np.percentile(bb, 97.5) - np.percentile(bb, 2.5)), 2),
                   'naklon_mm_na_m': round(1000.0 * float(np.hypot(plos[1], plos[2])), 1), 'yacheek_fasada': n, 'yachejka_mm': round(float(cell), 2)})
    vst = _vstavki(D, occ, cell, Dp, plos, V)
    chisla['vstavki'] = vst
    lim, lim_v = float(V['max_volna_mm']), float(V['vstavki_max_volna_mm'])
    hudshaya = max((x['p95'] for x in vst), default=0.0)
    chisla['vstavki_p95_mm'] = hudshaya
    if p95 > lim:
        return {'status': NE_PROSHLA, 'prichina': f'волнистость фасада {p95:.1f} мм (95-й процентиль) > {lim:g} мм', 'chisla': chisla}
    if hudshaya > lim_v:
        return {'status': NE_PROSHLA, 'prichina': f'волны на ровной вставке: волнистость {hudshaya:.1f} мм (95-й процентиль) > {lim_v:g} мм', 'chisla': chisla}
    return {'status': PROSHLA, 'prichina': '', 'chisla': chisla}


def vypryamit(v, f, role='', V=None, R=None):
    """Выпрямление фасада корпусной мебели: → (новые вершины, отчёт {'primeneno','prichina','vol_do_p95_mm','vol_posle_p95_mm', 'dvinuto_vershin'}). Не корпусная роль или нет плоскости — вершины как есть."""
    V = V or VR
    v = np.asarray(v, float)
    role_l = (role or '').lower().strip()
    if role_l not in PR.KORPUSNYE:
        return v, {'primeneno': False, 'prichina': 'роль не корпусная'}
    ndi = _ndi()
    do = izmerit_vershiny(v, f, role, V, R)
    nm = do['chisla'].get('fasad')
    if nm is None:
        return v, {'primeneno': False, 'prichina': do['prichina']}
    st = 1 if nm.startswith('+') else -1
    vv = {k: x for k, x, _s in _storony(v)}[nm]
    m = PR.karta_glubiny(vv, f, st, R)
    D, occ, cell, org, Dp = m
    plos = _ploskost_fasada(D, occ, cell, Dp, V)
    broad, P, mask, core = _shirokaya(D, occ, cell, plos, V)
    # вес: у края фасада плавно к нулю
    dist = ndi.distance_transform_edt(ndi.binary_fill_holes(ndi.binary_closing(mask, iterations=max(2, int(round(float(V["mediana_mm"]) / cell))))))* cell
    w = np.clip(dist / max(1.0, float(V['taper_mm'])), 0.0, 1.0)
    corr = broad * w                                                                 # мм: на сколько фасад «бугрится» от плоскости
    lo = vv.min(0)
    ix = np.clip(((vv[:, 0] - lo[0]) * 1000.0 / cell).astype(int), 0, D.shape[1] - 1)
    iy = np.clip(((vv[:, 1] - lo[1]) * 1000.0 / cell).astype(int), 0, D.shape[0] - 1)
    hi_z, lo_z = vv[:, 2].max(), vv[:, 2].min()
    dv = ((hi_z - vv[:, 2]) if st > 0 else (vv[:, 2] - lo_z)) * 1000.0               # глубина вершины от передней плоскости габарита, мм
    sel = mask[iy, ix] & (np.abs(dv - P[iy, ix]) <= float(V['zona_mm']))
    dz = corr[iy, ix] * sel                                                          # мм глубины, которые надо убрать
    vn = vv.copy()
    vn[:, 2] += (dz / 1000.0) if st > 0 else (-dz / 1000.0)                          # глубина уменьшается: к «передней» стороне для +z это +z
    # обратно в исходные оси
    if nm[1] == 'z':
        out = vn
    else:                                                                            # '+x'/'-x': vx = (z, y, -x) → x = -vx[2], z = vx[0]
        out = np.stack([-vn[:, 2], vn[:, 1], vn[:, 0]], axis=1)
    posle = izmerit_vershiny(out, f, role, V, R)
    return out, {'primeneno': True, 'fasad': nm, 'vol_do_p95_mm': do['chisla'].get('vol_p95_mm'), 'vol_posle_p95_mm': posle['chisla'].get('vol_p95_mm'),
                 'vol_do_rms_mm': do['chisla'].get('vol_rms_mm'), 'vol_posle_rms_mm': posle['chisla'].get('vol_rms_mm'), 'dvinuto_vershin': int(sel.sum()),
                 'max_smeshenie_mm': round(float(np.abs(dz).max()), 2), 'shvy_do': do['chisla'].get('vol_razmah_mm')}


def zagruzit(glb, role='', karta_sm=None):
    """GLB → (v, f) выровненной модели (как `proreza.izmerit_glb`: сырая модель — по карточке Ш,В,Г см; готовая — как есть)."""
    import mesh_rovno_razmer as RR
    import mesh_c_pose as P
    import remlab_tmp
    with remlab_tmp.tmpdir('volnistost-') as work:
        flat, _cut = RR.flatten(glb, work, keep_scale=True)
        v, f = P.load(flat)
    v = np.asarray(v, float)
    if karta_sm:
        try:
            M, _sh, _rep, _why = RR.plan(v, list(karta_sm), role, force_level=True, stretch_limit=1e9, f=f, minrect=True)
            if M is not None:
                v = v @ np.asarray(M).T
        except Exception:  # noqa: BLE001
            pass
        h = float(v[:, 1].max() - v[:, 1].min())
        if h > 0:
            v = v * (float(karta_sm[1]) / 100.0 / h)
    return v, f


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('glb')
    ap.add_argument('role')
    ap.add_argument('--karta', default='', help='Ш,В,Г см — для СЫРОЙ модели генератора')
    ap.add_argument('--out', default='', help='записать выпрямленную модель (геометрия, без текстуры) в этот GLB')
    a = ap.parse_args(argv)
    karta = [float(x) for x in a.karta.split(',')] if a.karta else None
    v, f = zagruzit(a.glb, a.role, karta)
    r = izmerit_vershiny(v, f, a.role)
    print(json.dumps(r, ensure_ascii=False))
    if a.out:
        import trimesh
        vn, rep = vypryamit(v, f, a.role)
        print(json.dumps(rep, ensure_ascii=False))
        trimesh.Trimesh(vertices=vn, faces=np.asarray(f), process=False).export(a.out)
        trimesh.Trimesh(vertices=v, faces=np.asarray(f), process=False).export(a.out[:-4] + '-do.glb')      # та же геометрия до выпрямления — для кадра «до/после»
    return 0


if __name__ == '__main__':
    sys.exit(main())
