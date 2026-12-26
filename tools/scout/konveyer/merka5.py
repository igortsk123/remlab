"""Мерка покраски из пяти показателей (план пятен v2, Астра § 9, Z116 шаг 1) — наш код, процессор, платного нет, файлы не правит.

Прежняя `доля_пятен` и «нет на фото» остаются (`kraska_ochistka.izmerit`); эта мерка считает их ВМЕСТЕ с тремя новыми и пишет проходит/нет по каждому:
  1. пятна        — доля площади (`kraska_ochistka.dolya_pyaten_okno`: окно по поверхности, фактура ткани не пятно) ≤ `pyatna_max` (1 %) и крупнейшее
                    СВЯЗНОЕ пятно (грани с общим ребром) ≤ `pyatno_max` (0,1 % площади модели; калибровка по глазу владельца — позже);
  2. нет на фото  — как у шага цвета (`paint_color_check.chuzhie_grani`), но с запасом `net_na_foto_ratio` 1,5 вместо 2 (при 2 цвет, занявший всю модель, а на фото половину, давал 0), ≤ `net_na_foto_max` (2 %);
  3. цвет без света — устойчивый цвет предмета на фото (без бликов и глубокой тени) против центров материалов модели: у каждого основного материала
                    ΔE до ближайшего цвета фото ≤ `cvet_de_max` (5) и ΔL = L_фото − L_модели ≥ `cvet_dl_min` (−5; отрицательное — модель СВЕТЛЕЕ фото, как Венда +14 L);
                    «тур 0,9» — тем же счётом по кадру тура (`kadr_cvet`), рендер на процессоре нельзя — кадр приносят готовый;
  4. швы          — рёбра между гранями одной гладкой поверхности (нормали ≈ параллельны), где развёртка рвётся: доля длины шва с прыжком цвета > `shov_de`;
                    сравнивается с тем же числом на рёбрах ВНУТРИ острова развёртки (избыток = шов − внутри) ≤ `shov_max`;
  5. рисунок      — сохранность мелкой фактуры против исходной текстуры (`ref`): отношение σ высоких частот светлоты ≥ `risunok_min`, и новая решётка
                    (`kraska_ochistka.setka_maska`) не больше `setka_prirost` текстуры. Без `ref` — только решётка и отношение 1.
Пороги — `DEFAULTS`; ID товаров в коде нет.

  python merka5.py <glb> <фото-rgba.png> [--ref исходный.glb] [--kadr кадр-тура.png] [--otchet файл.json]
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import kraska_ochistka as K  # noqa: E402

DEFAULTS = {
    'pyatna_max': 0.01, 'pyatno_max': 0.001, 'net_na_foto_max': 0.02,
    'net_na_foto_ratio': 1.5,   # запас «цвет на модели не больше ratio × доли на фото — норма»: у шага цвета 2 (Тайрон 204907 при 2 даёт ложный ноль, при 1,5 — 14 %, при 1 — 25 %);
                                # 1 не берём: тыл, которого фото не видит, даёт 6–12 % у хороших (Маунт, букле)
    'cvet_de_max': 5.0, 'cvet_dl_min': -5.0, 'foto_percentil': 3.0, 'foto_percentil_verh': 97.0, 'osnovnoj_min': 0.08,
    'shov_de': 8.0, 'shov_cos': 0.9, 'shov_max': 0.05,   # по 6 опытным (A, UV применён): хорошие Брера 0,03 / Маунт 0,01 / букле 0,01, плохие Венда 0,32 / Тайрон 0,08–0,11; уточнить по глазу
    'risunok_min': 0.7, 'setka_prirost': 0.01, 'risunok_sigma': 6.0,
}


# ─────────────────────────── 1. крупнейшее связное пятно ───────────────────────────
def sklejka(V: np.ndarray) -> np.ndarray:
    """Номера вершин после склейки по положению (дубли на разрыве развёртки становятся одной вершиной)."""
    q = np.round(V / max(float(np.ptp(V, axis=0).max()), 1e-9) * 1e6).astype(np.int64)
    _u, inv = np.unique(q, axis=0, return_inverse=True)
    return inv.reshape(-1)


def rebra_granej(F: np.ndarray, kluch: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Пары граней с общим ребром по номерам `kluch` (склейка вершин; по умолчанию — как в F). → (a, b, индекс ребра у a в списке рёбер [0-1, 1-2, 2-0] всех граней).
    Ребро, где сошлись не ровно две грани, пропускаем."""
    K_ = F if kluch is None else kluch[F]
    e = np.concatenate([K_[:, [0, 1]], K_[:, [1, 2]], K_[:, [2, 0]]])
    lo, hi = e.min(1), e.max(1)
    n = int(hi.max()) + 1
    key = lo.astype(np.int64) * n + hi
    gr = np.tile(np.arange(len(F)), 3)
    o = np.argsort(key, kind='stable')
    ks, gs = key[o], gr[o]
    brk = np.nonzero(np.r_[True, ks[1:] != ks[:-1], True])[0]
    i = brk[:-1][np.diff(brk) == 2]
    return gs[i], gs[i + 1], o[i]


def krupnejshee_pyatno(pyatno: np.ndarray, F: np.ndarray, area: np.ndarray, kluch: np.ndarray | None = None) -> float:
    """Доля площади модели самой большой СВЯЗНОЙ группы граней-пятен (общее ребро; с `kluch` — через разрыв развёртки). Нет пятен — 0."""
    from scipy import sparse
    from scipy.sparse import csgraph
    if not pyatno.any():
        return 0.0
    a, b, _ = rebra_granej(F, kluch)
    m = pyatno[a] & pyatno[b]
    n = len(F)
    G = sparse.coo_matrix((np.ones(int(m.sum())), (a[m], b[m])), shape=(n, n))
    _k, lab = csgraph.connected_components(G, directed=False)
    s = np.bincount(lab[pyatno], weights=area[pyatno])
    return float(s.max() / max(float(area.sum()), 1e-12))


def pyatna(g: dict, lab: np.ndarray, P: dict) -> tuple[float, float]:
    """(доля пятен по окну, крупнейшее связное пятно) — маска та же, что в `dolya_pyaten_okno` (грань И её окно далеки от центров)."""
    area = g['area']
    xyz = g['V'][g['F']].mean(1)
    c = K.tsentry_materialov(lab, area, P['pyatno_de'], P['centr_min_dolya'], int(P['centr_max']))
    k = int(P['okno_granej'])
    d_gran = np.linalg.norm(lab[:, None, :] - c[None, :, :], axis=2).min(1)
    if k > 1:
        d_okno = K.rasstoyanie_do_smesi(K.okno_srednee(lab, area, xyz, k), c)
        pyatno = (d_gran > P['pyatno_de']) & (d_okno > P['pyatno_de'])
    else:
        pyatno = d_gran > P['pyatno_de']
    return float(area[pyatno].sum() / max(float(area.sum()), 1e-12)), krupnejshee_pyatno(pyatno, g['F'], area, sklejka(g['V']))


# ─────────────────────────── 3. цвет без света ───────────────────────────
def ustojchivyj_cvet_foto(foto_lab: np.ndarray, M: dict) -> np.ndarray:
    """Основные цвета предмета на фото (Lab, до 3): без бликов (выше 97-й доли светлоты) и глубокой тени (ниже 3-й), те же центры материалов, что у модели."""
    L = foto_lab[:, 0]
    lo, hi = np.percentile(L, M['foto_percentil']), np.percentile(L, M['foto_percentil_verh'])
    x = foto_lab[(L >= lo) & (L <= hi)]
    if not len(x):
        x = foto_lab
    return K.tsentry_materialov(x, np.ones(len(x)), 10.0, M['osnovnoj_min'], 3)


def cvet_materialov(lab: np.ndarray, area: np.ndarray, foto_lab: np.ndarray, M: dict, P: dict) -> dict:
    """Каждый основной материал модели (центр, доля площади ≥ `osnovnoj_min`) → ближайший цвет фото: ΔE и ΔL = L_фото − L_модели. Пройдено, если у ВСЕХ ΔE ≤ порога и ΔL ≥ порога."""
    ctr = K.tsentry_materialov(lab, area, P['pyatno_de'], P['centr_min_dolya'], int(P['centr_max']))
    ph = ustojchivyj_cvet_foto(foto_lab, M)
    sv = area.sum()
    d_ctr = np.linalg.norm(lab[:, None, :] - ctr[None, :, :], axis=2)
    port = d_ctr.argmin(1)
    out = []
    for i, c in enumerate(ctr):
        dolya = float(area[port == i].sum() / max(float(sv), 1e-12))
        if dolya < M['osnovnoj_min']:
            continue
        de = np.linalg.norm(ph - c[None, :], axis=1)
        j = int(de.argmin())
        out.append({'доля': round(dolya, 3), 'модель_L': round(float(c[0]), 1), 'фото_L': round(float(ph[j][0]), 1), 'dE': round(float(de[j]), 1), 'dL': round(float(ph[j][0] - c[0]), 1)})
    if not out:
        return {'материалы': [], 'проходит': False, 'причина': 'нет основных материалов'}
    worst = max(out, key=lambda r: r['dE'])
    pale = min(out, key=lambda r: r['dL'])
    # ΔE (евклид в Lab) ≥ |ΔL|, так что при ΔE ≤ 5 и ΔL ≥ −5 уже верно; ΔL оставлен явным условием плана и отдельным числом в отчёте (сколько светлее фото)
    return {'материалы': out, 'dE_худший': worst['dE'], 'dL_худший': pale['dL'],
            'проходит': bool(worst['dE'] <= M['cvet_de_max'] and pale['dL'] >= M['cvet_dl_min'])}


def kadr_cvet(kadr: str, foto_lab: np.ndarray, M: dict, P: dict) -> dict:
    """«Тур 0,9»: тот же счёт цвета по готовому кадру тура (PNG; предмет — по прозрачности, без неё — всё, что не белый фон)."""
    import paint_color_check as PCC
    from PIL import Image
    im = Image.open(kadr).convert('RGBA')
    a = np.asarray(im)
    m = a[..., 3] > 128 if a[..., 3].min() < 128 else (a[..., :3].min(axis=2) < 245)
    lab = PCC.srgb_to_lab(a[..., :3][m].reshape(-1, 3))
    if not len(lab):
        return {'материалы': [], 'проходит': False, 'причина': 'на кадре нет предмета'}
    return cvet_materialov(lab, np.ones(len(lab)), foto_lab, M, P)


# ─────────────────────────── 4. швы ───────────────────────────
def shvy(g: dict, lab: np.ndarray, M: dict) -> dict:
    """Рёбра между гранями одной гладкой поверхности (cos нормалей > `shov_cos`), склеив вершины по положению. Шов развёртки — ребро, где у граней разные вершины
    (дубли на разрыве UV). Прыжок цвета — ΔE между цветами граней > `shov_de`. → доли по длине ребра: на швах, внутри островов, избыток."""
    V, F = g['V'], g['F']
    sklei = sklejka(V)
    a, b, ei = rebra_granej(F, sklei)
    if not len(a):
        return {'шов_доля': 0.0, 'внутри_доля': 0.0, 'избыток': 0.0, 'проходит': True, 'швов_длина_доля': 0.0}
    N = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-12)
    gladko = np.einsum('ij,ij->i', N[a], N[b]) > M['shov_cos']
    # ребро в «склеенных» вершинах → то же в исходных: шов, если у соседа те же две склеенные вершины стоят на других исходных вершинах
    pairs = np.array([[0, 1], [1, 2], [2, 0]])
    ev = np.concatenate([F[:, pairs[k]] for k in range(3)])[ei]                 # исходные вершины ребра у грани a
    ga, gb = sklei[ev[:, 0]], sklei[ev[:, 1]]
    iv = np.zeros(len(a), dtype=bool)
    Fb = F[b]
    for t in range(3):                                                           # у грани b найти исходные вершины с теми же склеенными номерами
        m0 = sklei[Fb[:, t]] == ga
        m1 = sklei[Fb[:, t]] == gb
        iv |= (m0 & (Fb[:, t] != ev[:, 0])) | (m1 & (Fb[:, t] != ev[:, 1]))
    dlina = np.linalg.norm(V[ev[:, 0]] - V[ev[:, 1]], axis=1)
    de = np.linalg.norm(lab[a] - lab[b], axis=1)
    ok = gladko & (dlina > 0)
    shov, vnutr = ok & iv, ok & ~iv

    def dolya(m):
        return float(dlina[m & (de > M['shov_de'])].sum() / max(float(dlina[m].sum()), 1e-12)) if m.any() else 0.0
    s, v = dolya(shov), dolya(vnutr)
    return {'шов_доля': round(s, 4), 'внутри_доля': round(v, 4), 'избыток': round(s - v, 4), 'проходит': bool(s - v <= M['shov_max']),
            'швов_длина_доля': round(float(dlina[shov].sum() / max(float(dlina[ok].sum()), 1e-12)), 4)}


# ─────────────────────────── 5. рисунок ───────────────────────────
def melkaya_faktura(tex: np.ndarray, maska: np.ndarray, sigma: float) -> float:
    """σ высоких частот светлоты (L минус размытие на `sigma` текселей) по текселям под моделью."""
    import cv2
    L = K.svetlota(tex).astype(np.float32)
    hp = L - cv2.GaussianBlur(L, (0, 0), float(sigma))
    return float(hp[maska].std()) if maska.any() else 0.0


def risunok(g: dict, tex_ref: np.ndarray | None, M: dict, P: dict) -> dict:
    """Рисунок ткани: отношение σ мелкой фактуры к исходной текстуре (нет ref — 1) и доля текстуры под решёткой (прирост против ref)."""
    tex = g['tex']
    H, W = tex.shape[:2]
    vse = K.rastr_granej(g['uv'], g['F'], np.ones(len(g['F']), dtype=bool), H, W)
    s = melkaya_faktura(tex, vse, M['risunok_sigma'])
    sref = melkaya_faktura(tex_ref, vse, M['risunok_sigma']) if tex_ref is not None else s
    otn = s / sref if sref > 1e-9 else 1.0
    nv = max(int(vse.sum()), 1)
    set_ = float((K.setka_maska(K.svetlota(tex), P) & vse).sum()) / nv
    set_ref = float((K.setka_maska(K.svetlota(tex_ref), P) & vse).sum()) / nv if tex_ref is not None else set_
    return {'фактура_отношение': round(float(otn), 3), 'решётка_доля': round(set_, 4), 'решётка_прирост': round(set_ - set_ref, 4),
            'проходит': bool(otn >= M['risunok_min'] and set_ - set_ref <= M['setka_prirost'])}


# ─────────────────────────── размер: форма и текстура (владелец TG 6538: ≤ 5 МБ, сжимаем ТОЛЬКО форму) ───────────────────────────
def razmer_glb(glb: str) -> dict:
    """Размер файла и из чего он: текстуры (картинки в GLB) и форма (всё остальное в двоичной части: сетка, UV, нормали). Доли — от размера файла."""
    import struct
    with open(glb, 'rb') as f:
        raw = f.read()
    dlina_json = struct.unpack('<I', raw[12:16])[0]
    j = json.loads(raw[20:20 + dlina_json].decode('utf-8'))
    bv = j.get('bufferViews', [])
    tex = sum(int(bv[im['bufferView']]['byteLength']) for im in j.get('images', []) if 'bufferView' in im)
    n = len(raw)
    forma = max(n - tex, 0)
    return {'байт': n, 'МБ': round(n / 1048576, 2), 'текстура_байт': tex, 'доля_текстуры': round(tex / max(n, 1), 3), 'форма_байт': forma,
            'доля_формы': round(forma / max(n, 1), 3), 'до_5_МБ': bool(n <= 5 * 1048576)}


# ─────────────────────────── сборка ───────────────────────────
def izmerit5(glb: str, foto: str, ref_glb: str | None = None, kadr: str | None = None, P: dict | None = None, M: dict | None = None) -> dict:
    """Пять показателей на одной модели. → отчёт {пятна, нет_на_фото, цвет, цвет_тур, швы, рисунок, проходит, не_прошло}. Нет ракурса фото — «ne_provereno» и причина."""
    import paint_color_check as PCC
    P = {**K.DEFAULTS, **(P or {})}
    M = {**DEFAULTS, **(M or {})}
    g = K.zagruzit(glb)
    rep: dict = {'glb': glb}
    plokho = K.proverka_uv(g['uv'])
    if plokho:
        rep.update({'статус': 'ne_provereno', 'причина': plokho})
        return rep
    kam, otkaz = K.kamera_foto(g, foto)
    if kam is None:
        rep.update({'статус': 'ne_provereno', 'причина': 'ракурс фото не найден: ' + otkaz})
        return rep
    rules = PCC.load_rules()
    with tempfile.TemporaryDirectory(prefix='merka5-') as td:
        foto_px = K.tsveta_foto(foto, rules, td)
    if not len(foto_px):
        rep.update({'статус': 'ne_provereno', 'причина': 'предмет на фото не выделился'})
        return rep
    rules_m = copy.deepcopy(rules)
    rules_m.setdefault('color_excess', {})['ratio'] = float(M['net_na_foto_ratio'])
    ch = K.izmerit(g, foto_px, [kam], rules_m, np.zeros(len(g['F']), dtype=np.int64), P)
    dola, krup = pyatna(g, g['lab'], P)
    rep['пятна'] = {'доля': round(dola, 4), 'крупнейшее': round(krup, 5), 'прежняя_доля': ch['доля_пятен'], 'проходит': bool(dola <= M['pyatna_max'] and krup <= M['pyatno_max'])}
    rep['нет_на_фото'] = {'доля': ch['нет_на_фото'], 'ratio': float(M['net_na_foto_ratio']), 'проходит': bool(ch['нет_на_фото'] <= M['net_na_foto_max'])}
    rep['цвет'] = cvet_materialov(g['lab'], g['area'], foto_px, M, P)
    if kadr:
        rep['цвет_тур'] = kadr_cvet(kadr, foto_px, M, P)
    rep['швы'] = shvy(g, g['lab'], M)
    rep['размер'] = razmer_glb(glb)
    ref = K.zagruzit(ref_glb)['tex'] if ref_glb else None
    rep['рисунок'] = risunok(g, ref, M, P)
    prov = {k: bool(rep[k]['проходит']) for k in ('пятна', 'нет_на_фото', 'цвет', 'швы', 'рисунок')}
    if 'цвет_тур' in rep:
        prov['цвет_тур'] = bool(rep['цвет_тур']['проходит'])
    rep['не_прошло'] = [k for k, v in prov.items() if not v]
    rep['проходит'] = not rep['не_прошло']
    rep['статус'] = 'ok'
    return rep


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description='Мерка покраски из пяти показателей (Z116)')
    ap.add_argument('glb')
    ap.add_argument('foto')
    ap.add_argument('--ref')
    ap.add_argument('--kadr')
    ap.add_argument('--otchet')
    a = ap.parse_args(argv)
    rep = izmerit5(a.glb, a.foto, a.ref, a.kadr)
    s = json.dumps(rep, ensure_ascii=False, indent=1)
    if a.otchet:
        with open(a.otchet, 'w', encoding='utf-8') as f:
            f.write(s)
    print(s)
    return 0


if __name__ == '__main__':
    sys.exit(main())
