"""Z4439 (p15) · этап 5 «Корпус»: маски деталей на кадре рендера — по ГРАНЯМ, а не по цвету (подход Z4373, r10: деталь = её грани, минус чужие грани).
Зачем. Правило «целая деталь» (Z4337, ostavlennyj_kusok.tselaya_detal) смотрит на маску деталей вида: кадр меток, 0 — нет детали. Маска r18 на живых кадрах закрывала 10–50 % тела: грани,
которые паспорт (`paki/pack-nNN/detali.json`) отнёс к деталям, — лишь 6–48 % граней модели, остальное лежало в метке 0, и правило на товарах не срабатывало.
Что делает модуль (чистые функции numpy/scipy; GLB читает только CLI на cpu1, в тестах не нужен):
  1. СЕГМЕНТЫ ПО ГРАНЯМ: грани, соседние по общему ребру, считаются одной деталью, пока угол между нормалями не больше UGOL_GRAN; острое ребро режет поверхность. Мелкие сегменты
     (< MIN_DOLYA площади) сливаются с соседом по самой длинной общей границе, число меток не больше MAX_METOK. Каждая грань модели получает метку — «остатка» без детали нет.
  2. ФУРНИТУРА паспорта (роль из ROLI_TOCHNO) остаётся своей меткой по ТОЧНЫМ граням паспорта: мера «цвет фурнитуры сменён» (Z4337) считает только по ней.
  3. РОЛЬ СЕГМЕНТА — по голосам граней паспорта внутри сегмента (самая частая роль, доля ≥ GOLOS_MIN, паспортных граней ≥ GOLOS_GRANEJ_MIN от сегмента); нет голосов — роль пустая.
     Поэтому «доля тела в деталях» (≈100 %) и «доля тела в деталях с ролью паспорта» (как была, 6–48 %) — РАЗНЫЕ числа, оба идут в строку «маска деталей» (detektor_kadry).
  4. РЕНДЕР: каждой метке — свой цвет (у цвета есть нулевой канал, тон-маппинг «neutral» смещения не даёт); кадры снимает тот же model-viewer и те же камеры, что кадры этапа (render/p4m.html).
     Снятый кадр → `dekodirovat`: чистые пиксели по палитре, край (сглаживание смешивает цвета двух меток) — по ближайшему чистому пикселю; силуэт сверяется с кадром «до» (`silhuet_iou`).
Запуск (cpu1, из корня своей копии): python3 -B tools/scout/korpus_rovno/maski_granej.py met <R> nNN [nNN ...]   → R/maski/met-nNN.bin, nNN-detali.json, palitra.json, zad-<pk|tel>.json
                                       python3 -B tools/scout/korpus_rovno/maski_granej.py dekod <R> nNN [nNN ...] → R/kadry-flat/nNN-detali-<вид>.png + nNN-detali.json (рядом с кадрами до/после)
Номеров товаров в коде нет."""
import heapq
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

UGOL_GRAN = 6.0           # градусов между СГЛАЖЕННЫМИ нормалями соседних граней (см. sglazhennye_normali): больше — ребро режет поверхность на сегменты. Подбор по 4 корпусным (15° при сглаживании склеивает панели через скруглённые рёбра в один сегмент на 50–88 % тела; без сглаживания — рвёт плоскость шумом)
MIN_DOLYA = 0.004         # сегмент меньше этой доли площади модели сливается с соседом по самой длинной общей границе (бугры и крошка поверхности — не детали)
MAX_METOK = 36            # палитра рендера: цветов с нулевым каналом 36 (без чёрного); фурнитура паспорта + сегменты вместе не больше
ROLI_TOCHNO = ('furnitura',)   # роли паспорта, у которых метка — ТОЧНЫЕ грани паспорта (как ostavlennyj_kusok.ROLI_FURNITURY)
SGLAZH_ITER = 8           # сглаживание нормалей граней перед нарезкой: шаги (сетки трёхмерной генерации шумят: плоская панель «рябит» нормалями в несколько градусов и рассыпается на куски)
SGLAZH_STEPEN = 8         # вес соседа при сглаживании — cos угла между нормалями в этой степени (сосед под 30° почти не влияет, под 90° — совсем: рёбра коробки остаются острыми)
SOSED_DOLYA = 0.25        # при слиянии рассматриваются соседи с общей границей не короче этой доли самой длинной (среди них — с самой похожей средней нормалью)
GOLOS_MIN = 0.5           # роль сегмента — роль паспорта, за которую проголосовало не меньше этой доли паспортных граней сегмента
GOLOS_GRANEJ_MIN = 0.1    # …и паспортных граней в сегменте не меньше этой доли его граней (иначе «роль не известна»)
UROVNI = (0.0, 0.1, 0.3, 0.6)   # линейные уровни канала вершинного цвета; на кадре (sRGB) 0, 90, 149, 203
DOPUSK_TSVETA = 6         # пиксель кадра — «чистая» метка, если каждый канал отличается от цвета палитры не больше этого
ZALIVKA_PX = 8            # краевой пиксель берёт метку ближайшего чистого, если тот не дальше стольких px (у тонких деталей чистых пикселей нет вовсе — соседи-смеси); дальше — метка 0
SILHUET_IOU_MIN = 0.97    # маска снята с того же кадра, если силуэт рендера меток совпал с силуэтом кадра «до» не меньше чем на столько (IoU)
VIDY = ('pk1', 'pk2', 'pk3', 'tel1', 'tel2', 'tel3')


# ---------- палитра ----------

def _srgb8(lin):
    lin = np.asarray(lin, float)
    return np.rint(255 * np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * np.power(np.maximum(lin, 0), 1 / 2.4) - 0.055)).astype(int)


def palitra():
    """→ (lin (N, 3) линейный цвет метки для шейдера, px (N, 3) ожидаемый цвет пикселя кадра). Строка 0 — чёрный, «нет детали»; строки 1…36 — цвета с нулевым каналом (минимум канала 0)."""
    lin = [(0.0, 0.0, 0.0)]
    for i in range(4):
        for j in range(4):
            for k in range(4):
                if (i, j, k) != (0, 0, 0) and min(i, j, k) == 0:
                    lin.append((UROVNI[i], UROVNI[j], UROVNI[k]))
    lin = np.array(lin, float)
    return lin, _srgb8(lin)


# ---------- грани паспорта ----------

def grani_pasporta(pak):
    """Пак деталей (`detali.json`: granej_modeli, meshes [{mesh, granej}], detali [{id, rol, grani: {меш: [индексы]}}]) → [(id, rol, np.int64 индексы граней модели)].
    Индекс грани модели = сдвиг меша (граней в предыдущих мешах в порядке `meshes`) + индекс в мешe."""
    sdvig, s = {}, 0
    for m in pak.get('meshes') or []:
        sdvig[str(m['mesh'])] = s
        s += int(m['granej'])
    F = int(pak['granej_modeli'])
    out = []
    for d in pak['detali']:
        chasti = [np.asarray(v, np.int64) + sdvig.get(str(k), 0) for k, v in (d.get('grani') or {}).items()]
        fc = np.concatenate(chasti) if chasti else np.zeros(0, np.int64)
        out.append((d['id'], d.get('rol') or '', fc[(fc >= 0) & (fc < F)]))
    return out


# ---------- геометрия ----------

def svarit(tri):
    """(F, 3, 3) вершины граней → (F, 3) номера сваренных вершин (швы UV и дубли по координате — одна вершина), diag габарита."""
    tri = np.asarray(tri, float)
    pts = tri.reshape(-1, 3)
    diag = float(np.linalg.norm(pts.max(0) - pts.min(0))) or 1.0
    q = np.rint(pts / (diag * 1e-5)).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    return inv.reshape(-1, 3), diag


def rebra(vid):
    """(F, 3) номера вершин → (a, b, v0, v1): грани a[i], b[i] делят ребро v0[i]–v1[i]. Рёбра не у двух граней (край, ребро у трёх) не берём."""
    F = len(vid)
    e = np.concatenate([vid[:, [0, 1]], vid[:, [1, 2]], vid[:, [2, 0]]])
    fi = np.tile(np.arange(F), 3)
    es = np.sort(e, axis=1)
    k = es[:, 0].astype(np.int64) * (int(es.max()) + 1) + es[:, 1]
    o = np.argsort(k, kind='stable')
    ks, fs, es = k[o], fi[o], es[o]
    novoe = np.r_[True, ks[1:] != ks[:-1]]
    nach = np.flatnonzero(novoe)
    dl = np.diff(np.r_[nach, len(ks)])
    dvoe = nach[dl == 2]
    return fs[dvoe], fs[dvoe + 1], es[dvoe, 0], es[dvoe, 1]


def normali_ploshchadi(tri):
    tri = np.asarray(tri, float)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    dl = np.linalg.norm(n, axis=1)
    return n / np.maximum(dl, 1e-18)[:, None], dl / 2


def sglazhennye_normali(n, pl, a, b, iter_=SGLAZH_ITER, stepen=SGLAZH_STEPEN):
    """Билатеральное сглаживание нормалей граней по соседям через ребро (a, b): вес = max(cos, 0)^stepen × площадь соседа. → (F, 3) единичные."""
    F = len(n)
    n = n.copy()
    for _ in range(iter_):
        c = np.clip((n[a] * n[b]).sum(1), 0, 1) ** stepen
        acc = n * pl[:, None]
        for k in range(3):
            acc[:, k] += np.bincount(a, weights=c * pl[b] * n[b, k], minlength=F) + np.bincount(b, weights=c * pl[a] * n[a, k], minlength=F)
        dl = np.linalg.norm(acc, axis=1)
        n = np.where(dl[:, None] > 1e-18, acc / np.maximum(dl, 1e-18)[:, None], n)
    return n


def segmenty_po_granyam(tri, ugol=UGOL_GRAN, min_dolya=MIN_DOLYA, maks=MAX_METOK):
    """Сегменты поверхности по острым рёбрам (см. шапку). tri (F, 3, 3) → (метка сегмента (F,) 0…K−1, K). Мелкие сливаются, K ≤ maks."""
    tri = np.asarray(tri, float)
    F = len(tri)
    if F == 0:
        return np.zeros(0, np.int64), 0
    vid, diag = svarit(tri)
    n, pl = normali_ploshchadi(tri)
    a, b, v0, v1 = rebra(vid)
    pts = np.zeros((int(vid.max()) + 1, 3))
    pts[vid.reshape(-1)] = tri.reshape(-1, 3)
    ns = sglazhennye_normali(n, pl, a, b)
    gladko = (ns[a] * ns[b]).sum(1) >= np.cos(np.radians(ugol))
    g = coo_matrix((np.ones(int(gladko.sum())), (a[gladko], b[gladko])), shape=(F, F))
    k, lab = connected_components(g, directed=False)
    dlina = np.linalg.norm(pts[v0] - pts[v1], axis=1)
    rez = ~gladko & (lab[a] != lab[b])
    sa, sb, w = lab[a[rez]], lab[b[rez]], dlina[rez]
    # сегменты, что граничат лишь через ребро у трёх и более граней или через одну вершину, по рёбрам не соседи — соединяем по общей вершине (вес ничтожный: слияние выберет их, только если других соседей нет)
    vs = np.unique(np.stack([vid.reshape(-1), np.repeat(lab, 3)], 1), axis=0)
    podr = vs[1:, 0] == vs[:-1, 0]
    sa = np.r_[sa, vs[:-1, 1][podr]]
    sb = np.r_[sb, vs[1:, 1][podr]]
    w = np.r_[w, np.full(int(podr.sum()), diag * 1e-7)]
    nsum = np.zeros((k, 3))
    np.add.at(nsum, lab, ns * pl[:, None])
    return _slit(lab, k, pl, nsum, sa, sb, w, min_dolya, maks)


def _slit(lab, k, pl, nsum, sa, sb, w, min_dolya, maks):
    """Слияние мелких сегментов. sa, sb, w — пары соседних сегментов и длина общей границы, nsum — сумма нормалей граней на сегмент, взвешенная площадью. → (метки 0…K−1, K).
    Мелкий сегмент уходит к соседу с ПОХОЖЕЙ средней нормалью (среди соседей с границей не короче SOSED_DOLYA самой длинной): у сгенерированных сеток плоская панель из-за шума нормалей
    рассыпается на куски, и «самая длинная граница» раздаёт их чужим панелям."""
    nsum = nsum.copy()
    plos = np.bincount(lab, weights=pl, minlength=k).astype(float)
    raznye = sa != sb
    sa, sb, w = sa[raznye], sb[raznye], w[raznye]
    sosed = [dict() for _ in range(k)]
    for x, y, d in zip(sa.tolist(), sb.tolist(), w.tolist()):
        sosed[x][y] = sosed[x].get(y, 0.0) + d
        sosed[y][x] = sosed[y].get(x, 0.0) + d
    zhiv = np.ones(k, bool)
    rod = np.arange(k)
    min_pl = min_dolya * float(pl.sum())
    kuch = [(plos[s], s) for s in range(k)]
    heapq.heapify(kuch)
    chislo = k
    bez_soseda = set()
    while kuch:
        p, s = heapq.heappop(kuch)
        if not zhiv[s] or p != plos[s] or s in bez_soseda:
            continue
        if p >= min_pl and chislo <= maks:
            break
        if not sosed[s]:
            bez_soseda.add(s)        # сегмент ни с чем не граничит (отдельный кусок) — слить не с кем
            continue
        dl_max = max(sosed[s].values())
        ns = nsum[s] / (np.linalg.norm(nsum[s]) or 1.0)
        t = max((u for u in sosed[s] if sosed[s][u] >= SOSED_DOLYA * dl_max),
                key=lambda u: (float(ns @ nsum[u]) / (np.linalg.norm(nsum[u]) or 1.0), sosed[s][u], -u))
        for u, d in sosed[s].items():
            if u == t:
                continue
            sosed[t][u] = sosed[t].get(u, 0.0) + d
            sosed[u][t] = sosed[u].get(t, 0.0) + d
            del sosed[u][s]
        del sosed[t][s]
        sosed[s] = {}
        plos[t] += plos[s]
        nsum[t] += nsum[s]
        zhiv[s] = False
        rod[s] = t
        chislo -= 1
        heapq.heappush(kuch, (plos[t], t))
    for s in range(k):        # корень цепочки слияний
        r = s
        while rod[r] != r:
            r = rod[r]
        rod[s] = r
    sv = np.unique(rod[lab], return_inverse=True)[1]
    return sv.reshape(-1).astype(np.int64), int(sv.max()) + 1


# ---------- метки граней ----------

def metki_granej(tri, pak, maks=MAX_METOK):
    """Метка каждой грани модели: 1…K (0 — нет детали; после сегментации нулевых граней нет). tri (F, 3, 3), pak — пак деталей (см. `grani_pasporta`).
    → dict(metka (F,) uint8, roli {метка: роль паспорта или ''}, istochnik {метка: 'pasport' | 'segment'}, chisla {метка: граней}, pasport_granej (F,) bool — грани, названные паспортом)."""
    tri = np.asarray(tri, float)
    F = len(tri)
    det = grani_pasporta(pak)
    if int(pak['granej_modeli']) != F:
        raise ValueError('граней в геометрии %d, в паке %d — порядок граней не доказан' % (F, int(pak['granej_modeli'])))
    metka = np.zeros(F, np.int32)
    roli, ist = {}, {}
    sled = 0
    pasp = np.zeros(F, bool)
    rol_grani = np.full(F, -1, np.int64)      # индекс детали паспорта на грань (последняя перекрывает)
    for i, (_, rol, fc) in enumerate(det):
        pasp[fc] = True
        rol_grani[fc] = i
    tochnye = [(did, rol, fc) for did, rol, fc in det if rol in ROLI_TOCHNO and len(fc)]
    tochnye = tochnye[:max(maks - 1, 0)]
    seg, k = segmenty_po_granyam(tri, maks=max(maks - len(tochnye), 1))
    for s in range(k):
        sled += 1
        metka[seg == s] = sled
        ist[sled] = 'segment'
        roli[sled] = ''
    sv_nom = {}
    for s in range(1, sled + 1):
        gs = np.flatnonzero(metka == s)
        pr = rol_grani[gs]
        pr = pr[pr >= 0]
        pr = np.array([i for i in pr if det[i][1] not in ROLI_TOCHNO], np.int64)
        if len(gs) and len(pr) >= GOLOS_GRANEJ_MIN * len(gs):
            rr = [det[i][1] for i in pr]
            u, c = np.unique(rr, return_counts=True)
            if c.max() >= GOLOS_MIN * len(pr) and u[c.argmax()]:
                roli[s] = str(u[c.argmax()])
        sv_nom[s] = len(gs)
    for did, rol, fc in tochnye:
        sled += 1
        metka[fc] = sled
        ist[sled] = 'pasport'
        roli[sled] = rol
    for s in range(1, sled + 1):
        sv_nom[s] = int((metka == s).sum())
    for s in [s for s in range(1, sled + 1) if sv_nom[s] == 0]:      # сегмент целиком перекрыт точными гранями — метка пуста, в палитре не держим
        del roli[s]
        del ist[s]
        del sv_nom[s]
    tek = sorted(sv_nom)
    perenum = {s: i + 1 for i, s in enumerate(tek)}
    nov = np.zeros(F, np.int32)
    for s, i in perenum.items():
        nov[metka == s] = i
    return dict(metka=nov.astype(np.uint8), roli={perenum[s]: roli[s] for s in tek}, istochnik={perenum[s]: ist[s] for s in tek}, chisla={perenum[s]: sv_nom[s] for s in tek}, pasport_granej=pasp)


def tsvet_granej(metka):
    """(F,) метки → (F, 3) линейные цвета вершин для шейдера (граней не больше, чем цветов палитры)."""
    lin, _ = palitra()
    metka = np.asarray(metka, np.int64)
    if metka.size and (metka.min() < 0 or metka.max() >= len(lin)):
        raise ValueError('метка %d вне палитры (0…%d)' % (metka.max(), len(lin) - 1))
    return lin[metka]


# ---------- кадр рендера → маска ----------

def dekodirovat(rgba):
    """Кадр рендера меток (h, w, 4 uint8, фон — альфа 0) → (маска меток (h, w) uint8; 0 — фон и «нет детали»), сведения dict(telo px, chistyh, zapolneno, ne_nashli).
    Пиксель чистый, если цвет совпал с палитрой (DOPUSK_TSVETA) и все 8 соседей того же цвета; остальные пиксели тела (край, где сглаживание смешало две метки) берут метку ближайшего чистого
    не дальше ZALIVKA_PX; дальше — 0."""
    a = np.asarray(rgba)
    if a.ndim != 3 or a.shape[2] != 4:
        raise ValueError('нужен кадр RGBA (h, w, 4)')
    h, w = a.shape[:2]
    telo = a[..., 3] > 0
    _, px = palitra()
    d = np.abs(a[..., None, :3].astype(int) - px[None, None, :, :]).max(-1)        # (h, w, N)
    blizh = d.argmin(-1)
    sovpalo = (d.min(-1) <= DOPUSK_TSVETA) & (a[..., 3] == 255)
    m = np.where(sovpalo, blizh, -1).astype(np.int16)
    mx = ndi.maximum_filter(m, size=3, mode='nearest')
    mn = ndi.minimum_filter(m, size=3, mode='nearest')
    chist = sovpalo & (mx == mn)
    if not chist.any():
        return np.zeros((h, w), np.uint8), dict(telo=int(telo.sum()), chistyh=0, zapolneno=0, ne_nashli=int(telo.sum()))
    dist, (iy, ix) = ndi.distance_transform_edt(~chist, return_indices=True)
    det = np.where(dist <= ZALIVKA_PX, m[iy, ix], 0)
    det = np.where(chist, m, det)
    det = np.where(telo & (det > 0), det, 0).astype(np.uint8)
    zap = telo & ~chist & (dist <= ZALIVKA_PX)
    return det, dict(telo=int(telo.sum()), chistyh=int((chist & telo).sum()), zapolneno=int(zap.sum()), ne_nashli=int((telo & ~chist & (dist > ZALIVKA_PX)).sum()))


def silhuet_iou(a_render, a_kadr):
    """Силуэт рендера меток против силуэта кадра «до»: IoU двух масок (альфа > 127). Размеры разные — 0.0."""
    r, k = np.asarray(a_render) > 127, np.asarray(a_kadr) > 127
    if r.shape != k.shape:
        return 0.0
    u = int((r | k).sum())
    return 1.0 if u == 0 else float((r & k).sum()) / u


def dolya_v_detalyah(det, telo, roli=None):
    """Доля тела кадра (`telo` bool), закрытая метками (> 0); с `roli` ({метка: роль}) — вторая доля: только метки с непустой ролью паспорта. → (доля, доля с ролью)."""
    n = int(telo.sum())
    if n == 0:
        return 0.0, 0.0
    v = float(((det > 0) & telo).sum()) / n
    if roli is None:
        return v, v
    s_rol = np.array([0] + [1 if roli.get(i) else 0 for i in range(1, 256)], bool)
    return v, float((s_rol[det] & telo).sum()) / n


# ---------- CLI (cpu1): метки граней, кадры, декод ----------

def _geom(R, nid):
    """Путь к «геометрии» GLB (распакованному, как в run_korpus): R/vyhod/geom/nNN.glb; нет — собрать a13_sohr_prep.py из R/bylo."""
    geom = os.path.join(R, 'vyhod', 'geom', nid + '.glb')
    if not os.path.exists(geom):
        os.makedirs(os.path.dirname(geom), exist_ok=True)
        subprocess.run([sys.executable, '-B', os.path.join(R, 'kod', 'a13_sohr_prep.py'), os.path.join(R, 'bylo', nid + '.glb'), geom], check=True, capture_output=True)
    return geom


def _tri_iz_glb(put, R):
    sys.path.insert(0, os.path.join(R, 'kod'))
    os.environ.setdefault('N41_DIR', os.path.join(R, 'kod'))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import etap7_svetlota as E7   # noqa: E402  (N41, только cpu1)
    import steny as ST            # noqa: E402
    g, binb = E7.chitat_glb(put)
    return ST.poz_granej(g, binb)


def komanda_met(R, nids):
    papka = os.path.join(R, 'maski')
    os.makedirs(papka, exist_ok=True)
    lin, px = palitra()
    with open(os.path.join(papka, 'palitra.json'), 'w', encoding='utf-8') as f:
        json.dump({'lin': lin.tolist(), 'px': px.tolist()}, f)
    zad = {'pk': [], 'tel': []}
    for nid in nids:
        tri = _tri_iz_glb(_geom(R, nid), R)
        pak = json.load(open(os.path.join(R, 'paki', 'pack-n%d' % int(nid[1:]), 'detali.json'), encoding='utf-8'))
        r = metki_granej(tri, pak)
        r['metka'].tofile(os.path.join(papka, 'met-%s.bin' % nid))
        with open(os.path.join(papka, '%s-detali.json' % nid), 'w', encoding='utf-8') as f:
            json.dump({'roli': {str(k): v for k, v in r['roli'].items()}, 'istochnik': {str(k): v for k, v in r['istochnik'].items()}, 'granej': {str(k): v for k, v in r['chisla'].items()},
                       'granej_modeli': len(tri), 'pasport_granej': int(r['pasport_granej'].sum())}, f, ensure_ascii=False, indent=1)
        for tip in zad:
            zad[tip].append({'glb': os.path.join(R, 'bylo', nid + '.glb'), 'met': 'met-%s.bin' % nid, 'out': os.path.join(R, 'maski', 'render', '%s-%s' % (nid, tip))})
        print('%s: граней %d, меток %d (паспорт называет %.0f %% граней), фурнитура точно: %d, роли: %s' % (
            nid, len(tri), len(r['roli']), 100 * r['pasport_granej'].mean(), sum(1 for v in r['istochnik'].values() if v == 'pasport'), sorted(set(v for v in r['roli'].values() if v))))
    for tip in zad:
        vidy = [{'n': '%s%d' % (tip, i + 1), 'az': az, 'el': 20, 'k': 1.0, 'ty': None} for i, az in enumerate((40, 160, 280))]
        with open(os.path.join(papka, 'zad-%s.json' % tip), 'w', encoding='utf-8') as f:
            json.dump({'mode': 'chistyj', 'pal': 'palitra.json', 'viewport': {'width': 375, 'height': 667} if tip == 'tel' else {'width': 640, 'height': 640}, 'vidy': vidy, 'zadaniya': zad[tip]}, f)


def komanda_dekod(R, nids):
    kf = os.path.join(R, 'kadry-flat')
    for nid in nids:
        js = json.load(open(os.path.join(R, 'maski', '%s-detali.json' % nid), encoding='utf-8'))
        iou = {}
        for v in VIDY:
            tip = 'pk' if v.startswith('pk') else 'tel'
            p = os.path.join(R, 'maski', 'render', '%s-%s' % (nid, tip), v + '.png')
            pdo = os.path.join(kf, '%s-do-%s.png' % (nid, v))
            if not os.path.exists(p):
                print('%s %s: нет кадра меток' % (nid, v))
                continue
            rgba = np.asarray(Image.open(p).convert('RGBA'))
            det, sv = dekodirovat(rgba)
            if os.path.exists(pdo):
                iou[v] = round(silhuet_iou(rgba[..., 3], np.asarray(Image.open(pdo).convert('RGBA'))[..., 3]), 4)
            Image.fromarray(det, 'L').save(os.path.join(kf, '%s-detali-%s.png' % (nid, v)))
            telo = rgba[..., 3] > 0
            print('%s %s: тело %d px, в деталях %.1f %% (с ролью паспорта %.1f %%), чистых %d, залито %d, не нашли %d, силуэт с кадром «до» IoU %s' % (
                nid, v, sv['telo'], 100 * dolya_v_detalyah(det, telo, {int(k): x for k, x in js['roli'].items()})[0], 100 * dolya_v_detalyah(det, telo, {int(k): x for k, x in js['roli'].items()})[1],
                sv['chistyh'], sv['zapolneno'], sv['ne_nashli'], iou.get(v, '—')))
        js['silhuet_iou'] = iou
        with open(os.path.join(kf, '%s-detali.json' % nid), 'w', encoding='utf-8') as f:
            json.dump(js, f, ensure_ascii=False, indent=1)


def main():
    if len(sys.argv) < 4 or sys.argv[1] not in ('met', 'dekod'):
        raise SystemExit('python3 maski_granej.py met|dekod <R> nNN [nNN ...]')
    (komanda_met if sys.argv[1] == 'met' else komanda_dekod)(sys.argv[2], sys.argv[3:])


if __name__ == '__main__':
    main()
