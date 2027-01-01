#!/usr/bin/env python3
"""detali_maski.py — Z3404 (Z-A03, Астра §8.2, R03–R06): геометрия и маски деталей ОДНИМ шагом для паспорта деталей (Z3199).

Вход: геометрия GLB (позиции, UV, грани), паспорт `<товар>.parts.json`, пак деталей a7 (`detali.json`), части SAM2 (`parts.npz` + `parts.json`), при другом порядке
граней у пака/SAM2 — геометрия источника. Выход: маска PNG каждой детали паспорта в развёртке (UV) + маска остатка + защита чужих материалов + причины.
Делает в одном проходе то, что раньше жило порознь: маски по частям SAM2 (Z2183), целость частей (Z2184/f4), перенос граней (R03), остаток (обивка вне деталей пака), UV-конфликты (R06).

Правила (общие, номеров товаров в коде нет):
  R03 порядок граней пака/SAM2 доказан отпечатком граней; иначе перенос по центрам и нормалям (медиана ≤ 1 мм, p99 ≤ 3 мм и ≤ 0,001 диагонали); неоднозначная грань → «неизвестно», не угадываем.
  R04 маска детали = грани детали пака; остаток = грани вне деталей пака, из них убраны грани, где SAM2 видит не-обивку (ножки и др.) или часть, лежащую и в остатке, и в деталях пака;
      деталь, в которой SAM2 видит несколько ролей, — смешанная → UNKNOWN. НЕТ пака и НЕТ SAM2 → маски нет, вся модель НЕ красится.
  R05 целость: число связных кусков детали; у тонких опор (ножки, крестовины) ≥ MIN_GRANEJ_TONKOJ граней; габарит и неизменные треугольники до/после — `proverit_gabarit`.
  R06 UV: тексели, куда пишут детали разных семейств материала, выкидываются из масок обеих; доля выкинутого > 1 % детали → UNKNOWN; тонкие детали рисуются заливкой + контуром (ни одна грань не пропадает).

Паспорт читаем и не меняем: `vstavit_v_pasport` отдаёт КОПИЮ с блоком `maski` в каждой детали (чужие блоки не трогает). Запись масок на диск — только `zapisat`, в указанную папку.
Запуск (cpu1, под nice 19): python3 tools/assets/detali_maski.py --dekod <папка pos/uv/idx.bin> --pasport <n.parts.json> --pak <detali.json> [--sam <папка parts>] [--istochnik-dekod <папка>] --out <папка>"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts_vote as pv  # noqa: E402

RULES_VERSION = "geom-1"
SHIFT = 4                       # подпиксельная точность закраски
MM_MEDIANA, MM_P99, DOLYA_DIAG = 1.0, 3.0, 0.001   # R03, допуски переноса граней (Д)
NEODN_MAX = 0.01                # доля граней без однозначного соответствия, выше — перенос не годен
COS_NORMALI = 0.5               # нормали грани и найденного образца не дальше 60°
POKRYTIE_MIN, CHISTOTA_MIN = 0.95, 0.99   # R04 (П, стартовые)
GABARIT_MAX = 0.001             # R05: изменение габарита после нанесения
MIN_GRANEJ_TONKOJ = 8
TONKIE_ROLI = frozenset({"nozhka", "krestovina", "opora", "tonkaya_opora", "list_tonkij"})
ROLI_OBIVKA = frozenset({"body"})   # роли SAM2, где остаток — обивка; всё прочее (legs, unknown…) из остатка вынимается
ROLI_OSTATOK = frozenset({"ostatok", "vse"})
SHARE_SMESH = 0.10              # роль SAM2 занимает ≥ 10 % граней детали пака — деталь смешанная, если таких ролей ≥ 2
OSTATOK_CHIST = 0.9             # часть SAM2 считается «остатком», если ≥ 90 % её граней вне деталей пака


# ───────────────────────── геометрия ─────────────────────────
def statistika_granej(pos, idx):
    """(центры (F,3), единичные нормали (F,3), площади (F,))"""
    a, b, c = pos[idx[:, 0]], pos[idx[:, 1]], pos[idx[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    return (a + b + c) / 3.0, n / np.maximum(ln, 1e-30)[:, None], 0.5 * ln


def diagonal(pos):
    return float(np.linalg.norm(pos.max(axis=0) - pos.min(axis=0))) if len(pos) else 0.0


def tozhdestvo_affinno(src_pos, src_idx, dst_pos, dst_idx, tol=1e-6):
    """R03, точное доказательство порядка граней при другом масштабе/сдвиге узла («вписали по размерам»): индексы граней совпадают до единицы, а позиции вершин
    по каждой оси связаны dst = a·src + b (a > 0) с остатком ≤ tol·размаха. Возвращает {ok, a, b, ostatok}; не совпало — ok False (дальше работает перенос по центрам)."""
    src_pos, dst_pos = np.asarray(src_pos, float), np.asarray(dst_pos, float)
    if src_idx.shape != dst_idx.shape or src_pos.shape != dst_pos.shape or not len(dst_idx) or not np.array_equal(src_idx, dst_idx):
        return {"ok": False, "a": None, "b": None, "ostatok": None}
    a, b, ost = [], [], 0.0
    for k in range(3):
        x, y = src_pos[:, k], dst_pos[:, k]
        sx, sy = float(x.max() - x.min()), float(y.max() - y.min())
        if sx <= 0 or sy <= 0:
            if sx <= 0 and sy <= 0 and abs(float(y.max()) - float(x.max())) <= tol:
                a.append(1.0)
                b.append(float(y.max() - x.max()))
                continue
            return {"ok": False, "a": None, "b": None, "ostatok": None}
        ak = sy / sx
        bk = float(y.min()) - ak * float(x.min())
        ost = max(ost, float(np.abs(ak * x + bk - y).max()) / sy)
        a.append(ak)
        b.append(bk)
    return {"ok": bool(ost <= tol and min(a) > 0), "a": a, "b": b, "ostatok": ost}


def perenos_granej(src_pos, src_idx, dst_pos, dst_idx, ed_v_metre=1.0, _masshtab=None):
    """R03. Карта «грань приёмника → грань источника» (-1 — неоднозначно). Тот же порядок граней доказан отпечатком (parts_vote.face_fingerprint) → тождество; иначе — по центрам и нормалям.
    ed_v_metre — единиц геометрии в метре (GLB — 1.0). Возвращает {ok, metod, karta, mediana_mm, p99_mm, max_mm, neodnoznachnyh, neodn_dolya, povtorov_istochnika, prichina}."""
    src_pos, dst_pos = np.asarray(src_pos, float), np.asarray(dst_pos, float)
    nd = len(dst_idx)
    if src_idx.shape == dst_idx.shape and nd:
        m = pv.fingerprint_match(pv.face_fingerprint(src_pos, src_idx), pv.face_fingerprint(dst_pos, dst_idx))
        if m["ok"]:
            return {"ok": True, "metod": "poryadok", "karta": np.arange(nd, dtype=np.int64), "mediana_mm": 0.0, "p99_mm": 0.0, "max_mm": 0.0,
                    "neodnoznachnyh": 0, "neodn_dolya": 0.0, "povtorov_istochnika": 0, "prichina": None}
    af = tozhdestvo_affinno(src_pos, src_idx, dst_pos, dst_idx)
    if af["ok"]:
        return {"ok": True, "metod": "poryadok_affin", "karta": np.arange(nd, dtype=np.int64), "mediana_mm": 0.0, "p99_mm": 0.0, "max_mm": 0.0,
                "neodnoznachnyh": 0, "neodn_dolya": 0.0, "povtorov_istochnika": 0, "prichina": None, "masshtab": af["a"]}
    pustoj = {"ok": False, "metod": "centry", "karta": np.full(nd, -1, dtype=np.int64), "mediana_mm": None, "p99_mm": None, "max_mm": None,
              "neodnoznachnyh": nd, "neodn_dolya": 1.0 if nd else 0.0, "povtorov_istochnika": 0}
    if not nd or not len(src_idx):
        return dict(pustoj, prichina="нет граней у источника или приёмника")
    ds, dd = diagonal(src_pos), diagonal(dst_pos)
    if ds <= 0 or dd <= 0 or abs(ds - dd) > DOLYA_DIAG * max(ds, dd):
        # модель «вписали по размерам» (свой коэффициент по каждой оси): габарит приёмника подгоняем к габариту источника и прогоняем ТУ ЖЕ строгую проверку центров и нормалей; не сошлось — не доказано
        ext_s, ext_d = src_pos.max(axis=0) - src_pos.min(axis=0), dst_pos.max(axis=0) - dst_pos.min(axis=0)
        if _masshtab is None and ds > 0 and dd > 0 and (ext_s > 0).all() and (ext_d > 0).all():
            a_ = ext_d / ext_s
            if ((a_ > 0.5) & (a_ < 2.0)).all():
                nd_pos = (dst_pos - dst_pos.min(axis=0)) / a_ + src_pos.min(axis=0)
                r = perenos_granej(src_pos, src_idx, nd_pos, dst_idx, ed_v_metre, _masshtab=[float(x) for x in a_])
                if r["metod"] == "centry":
                    r["metod"] = "centry_gabarit"
                return r
        return dict(pustoj, prichina="диагонали источника и приёмника различаются больше 0,001 — не одна система координат" + (" и подгонка габарита не сработала" if _masshtab is not None else ""))
    from scipy.spatial import cKDTree
    cs, ns, _ = statistika_granej(src_pos, src_idx)
    cd, nn, _ = statistika_granej(dst_pos, dst_idx)
    k = min(4, len(cs))
    dist, ind = cKDTree(cs).query(cd, k=k)
    dist, ind = dist.reshape(nd, k), ind.reshape(nd, k)
    obratnaya = False
    if k >= 2:
        # обход граней обращён ЦЕЛИКОМ (конвертация осей/зеркало): у однозначных граней (ближайший центр явно один) нормали ≥ 95 % противоположны → нормали приёмника разворачиваем разом
        odna = dist[:, 1] > 2.0 * dist[:, 0] + 1e-9 * dd
        d0 = np.einsum("fj,fj->f", ns[ind[:, 0]], nn)
        if odna.sum() >= 0.5 * nd and float((d0[odna] < -COS_NORMALI).mean()) >= 0.95:
            nn, obratnaya = -nn, True
    dots = np.einsum("fkj,fj->fk", ns[ind], nn)
    godnye = dots >= COS_NORMALI
    pervyj = np.argmax(godnye, axis=1)
    est = godnye.any(axis=1)
    rows = np.arange(nd)
    karta = np.where(est, ind[rows, pervyj], -1).astype(np.int64)
    d = dist[rows, pervyj][est]
    mm = d * 1000.0 / ed_v_metre
    neodn = int((~est).sum())
    med = float(np.median(mm)) if mm.size else None
    p99 = float(np.percentile(mm, 99)) if mm.size else None
    mx = float(mm.max()) if mm.size else None
    povt = int(len(karta[karta >= 0]) - len(np.unique(karta[karta >= 0])))
    prich = []
    if med is None:
        prich.append("ни одной грани не нашлось пары по центру и нормали")
    else:
        if med > MM_MEDIANA:
            prich.append("медиана расхождения %.3f мм > %.1f" % (med, MM_MEDIANA))
        if p99 > MM_P99:
            prich.append("p99 расхождения %.3f мм > %.1f" % (p99, MM_P99))
        if (p99 / 1000.0 * ed_v_metre) > DOLYA_DIAG * dd:
            prich.append("p99 больше 0,001 диагонали")
    if nd and neodn / nd > NEODN_MAX:
        prich.append("неоднозначных граней %.2f %% > %.0f %%" % (100.0 * neodn / nd, 100 * NEODN_MAX))
    return {"ok": not prich, "metod": "centry", "karta": karta, "mediana_mm": med, "p99_mm": p99, "max_mm": mx, "neodnoznachnyh": neodn,
            "neodn_dolya": neodn / nd, "povtorov_istochnika": povt, "prichina": "; ".join(prich) or None, "obhod_obratnyj": obratnaya, "masshtab": _masshtab}


def komponenty(pos, idx, vybor):
    """R05. (метки куска для граней vybor, число кусков): куски — связность по сваренным вершинам (швы UV не рвут деталь)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    f = np.nonzero(vybor)[0]
    if not f.size:
        return np.zeros(0, dtype=np.int64), 0
    p = pos[idx[f].reshape(-1)]
    q = np.round(p / max(diagonal(pos) * 1e-6, 1e-12)).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = np.asarray(inv).reshape(-1).reshape(-1, 3)
    n = int(inv.max()) + 1
    r = np.concatenate([inv[:, 0], inv[:, 1], inv[:, 2]])
    c = np.concatenate([inv[:, 1], inv[:, 2], inv[:, 0]])
    nc, lab = connected_components(coo_matrix((np.ones(len(r), dtype=np.int8), (r, c)), shape=(n, n)), directed=False)
    return lab[inv[:, 0]], int(nc)


def tonkaya_po_forme(pos, idx, vybor):
    """тонкая деталь по форме: два меньших размера габарита детали < 0,04 диагонали модели (ножка, прут) — роль паспорта не нужна"""
    f = np.nonzero(vybor)[0]
    if not f.size:
        return False
    p = pos[idx[f].reshape(-1)]
    e = np.sort(p.max(axis=0) - p.min(axis=0))
    return bool(e[1] < 0.04 * max(diagonal(pos), 1e-12))


def proverit_gabarit(pos_do, idx_do, pos_posle, idx_posle):
    """R05 после нанесения: габарит (диагональ) изменился ≤ 0,001 и треугольники не тронуты. {ok, izmenenie_gabarita, treugolniki_ravny, prichina}"""
    d0, d1 = diagonal(np.asarray(pos_do, float)), diagonal(np.asarray(pos_posle, float))
    izm = abs(d1 - d0) / max(d0, 1e-12)
    ravny = np.asarray(idx_do).shape == np.asarray(idx_posle).shape and bool((np.asarray(idx_do) == np.asarray(idx_posle)).all())
    pr = []
    if izm > GABARIT_MAX:
        pr.append("габарит изменился на %.3f %% > %.1f %%" % (100 * izm, 100 * GABARIT_MAX))
    if not ravny:
        pr.append("треугольники изменены")
    return {"ok": not pr, "izmenenie_gabarita": izm, "treugolniki_ravny": ravny, "prichina": "; ".join(pr) or None}


# ───────────────────────── UV и растр ─────────────────────────
def uv_iz_gltf(j):
    """KHR_texture_transform baseColor из JSON GLB → (offset(2), scale(2)); нет — (0,0),(1,1); поворот ≠ 0 или не первый набор UV — ValueError"""
    for m in j.get("meshes", []):
        for pr in m["primitives"]:
            mi = pr.get("material")
            if mi is None:
                continue
            bt = (j["materials"][mi].get("pbrMetallicRoughness") or {}).get("baseColorTexture")
            if not bt:
                continue
            tr = (bt.get("extensions") or {}).get("KHR_texture_transform") or {}
            if abs(float(tr.get("rotation", 0.0))) > 1e-12:
                raise ValueError("KHR_texture_transform с поворотом не поддержан")
            if int(tr.get("texCoord", bt.get("texCoord", 0))) != 0:
                raise ValueError("baseColor не с первого набора UV")
            return np.array(tr.get("offset", [0.0, 0.0]), float), np.array(tr.get("scale", [1.0, 1.0]), float)
    return np.zeros(2), np.ones(2)


def treugolniki_px(uv, idx, W, H, offset=(0.0, 0.0), scale=(1.0, 1.0)):
    t = uv[idx] * np.asarray(scale, float) + np.asarray(offset, float)
    t[..., 0] *= W
    t[..., 1] *= H
    return t


def vne_atlasa(tri_px, W, H):
    """грань, у которой хоть одна вершина за пределами листа — в маске её тексели не определены"""
    x, y = tri_px[..., 0], tri_px[..., 1]
    return ((x < -0.5) | (x > W + 0.5) | (y < -0.5) | (y > H + 0.5)).any(axis=1)


def zakrasit(tri_px, vybor, W, H):
    """маска uint8 (H,W): заливка + контур граней vybor — грань меньше текселя не пропадает (тонкие опоры)"""
    import cv2
    img = np.zeros((H, W), dtype=np.uint8)
    f = np.nonzero(vybor)[0]
    if f.size:
        poly = [np.round(tri_px[k] * (1 << SHIFT)).astype(np.int32) for k in f]
        cv2.fillPoly(img, poly, 255, lineType=cv2.LINE_8, shift=SHIFT)
        cv2.polylines(img, poly, True, 255, 1, lineType=cv2.LINE_8, shift=SHIFT)
    return img


def semejstvo(material):
    """семейство материала для R06: что можно писать в один тексель вместе"""
    m = material or "unknown"
    if m in ("chrome", "black_metal", "metal", "mirror"):
        return "metall"
    if m.startswith("wood_") or m.startswith("panel_"):
        return "derevo"
    if m in ("velour", "velvet", "rogozhka", "boucle", "chenille", "faux_fur", "fabric", "fabric_unknown"):
        return "tkan"
    if m in ("ecoleather", "leather"):
        return "kozha"
    if m == "glass":
        return "steklo"
    if m == "plastic":
        return "plastik"
    return "unknown"


# ───────────────────────── вход: пак, SAM2, декод ─────────────────────────
def grani_pak(pak):
    """{id детали: массив граней в нумерации источника}, число граней источника. Несходство чисел — ValueError."""
    meshes = pak.get("meshes") or [{"mesh": "0", "granej": pak.get("granej_modeli", 0)}]
    offs, o = {}, 0
    for m in meshes:
        offs[str(m["mesh"])] = o
        o += int(m["granej"])
    total = int(pak.get("granej_modeli", o))
    if total != o:
        raise ValueError("пак: granej_modeli %d ≠ сумма по meshes %d" % (total, o))
    out = {}
    for d in pak.get("detali", []):
        parts = []
        for k, v in (d.get("grani") or {}).items():
            if str(k) not in offs:
                raise ValueError("пак: деталь %s ссылается на неизвестный меш %s" % (d.get("id"), k))
            parts.append(np.asarray(v, dtype=np.int64) + offs[str(k)])
        a = np.concatenate(parts) if parts else np.zeros(0, dtype=np.int64)
        if a.size and (a.min() < 0 or a.max() >= total):
            raise ValueError("пак: у детали %s грань вне диапазона 0..%d" % (d.get("id"), total - 1))
        out[str(d["id"])] = a
    return out, total


def chitat_dekod(papka):
    """pos (с узловым преобразованием), uv, idx из pos/uv/idx.bin + meta.json (n60_glb_dekod.cjs)"""
    ct = {5123: np.uint16, 5125: np.uint32, 5126: np.float32, 5121: np.uint8, 5120: np.int8, 5122: np.int16}
    meta = json.load(open(os.path.join(papka, "meta.json"), encoding="utf-8"))

    def arr(name, nc):
        a = meta[name]
        x = np.fromfile(os.path.join(papka, name + ".bin"), dtype=ct[a["componentType"]]).astype(np.float64)
        if a.get("normalized") and a["componentType"] in (5123, 5121):
            x /= 65535.0 if a["componentType"] == 5123 else 255.0
        return x.reshape(-1, nc) if nc else x
    pos, uv = arr("pos", 3), arr("uv", 2)
    idx = arr("idx", 0).astype(np.int64).reshape(-1, 3)
    nodes = meta.get("nodes") or []
    if nodes:
        nd = nodes[0]
        pos = pos * np.asarray(nd.get("scale", [1, 1, 1]), float) + np.asarray(nd.get("translation", [0, 0, 0]), float)
    return pos, uv, idx, meta


# ───────────────────────── результат ─────────────────────────
class Rezultat:
    """маски хранятся упакованными по битам (4096² → 2 МБ), `maska(part_id)` → uint8 0/255"""

    def __init__(self, shape):
        self.shape = shape
        self.chasti = {}        # part_id → dict статуса
        self.perenos = None
        self.konflikty = []
        self.neopredelennye = 0
        self.gotovo = False
        self.prichiny_ostanovki = []
        self.bez_pasporta = []  # детали пака, которых нет в паспорте — их грани из остатка вынуты
        self.det_of_face = None   # на каждую грань модели id детали пака ('' — детали нет); порядок граней — как в модели, не как в источнике
        self.part_of_face = None  # на каждую грань part_id паспорта ('' — часть не доказана, грань неоднозначна или вне частей)
        self._m = {}
        self._zashita = {}

    def _put(self, part_id, m):
        self._m[part_id] = np.packbits(m > 0)

    def maska(self, part_id):
        if part_id not in self._m:
            return None
        H, W = self.shape
        return (np.unpackbits(self._m[part_id])[: H * W].reshape(H, W) * 255).astype(np.uint8)

    def maska_nanesenia(self, part_id):
        """None, если грани детали не доказаны (status unknown): красить нечего, всю модель вместо неё красить нельзя"""
        c = self.chasti.get(part_id)
        if not c or c["status"] != "ok":
            return None
        return self.maska(part_id)

    def zashita_dlya(self, family):
        """маска «сюда не писать» для исполнителя семейства: маски всех деталей ДРУГИХ семейств, неопределённые грани и 1-пиксельный пояс (только в свободных текселях)"""
        return self._zashita.get(family)


def _vse_unknown(pasport, prichina, shape):
    r = Rezultat(shape)
    for p in pasport.get("parts", []):
        r.chasti[p["part_id"]] = {"status": "unknown", "prichina": prichina, "metod": "net", "granej": 0, "tekseli": 0, "pokrytie": None, "chistota": None}
    r.prichiny_ostanovki.append(prichina)
    return r


def postroit(geom, atlas, pasport, pak=None, sam=None, istochnik=None, uv_offset=(0.0, 0.0), uv_scale=(1.0, 1.0), poryadok_dokazan=False, ed_v_metre=1.0, ozhid_kuskov=None):
    """Один шаг: маски деталей паспорта.
    geom = (pos (V,3), uv (V,2), idx (F,3)); atlas = (W, H); pak — словарь `detali.json`; sam = {'part': (F_ist,) метки частей, 'roles': {id: роль}};
    istochnik = (pos, idx) модели, на которой посчитаны пак и SAM2 (нет — порядок граней пака принимается, только если poryadok_dokazan=True: отпечаток снят снаружи);
    ozhid_kuskov = {part_id: сколько связных кусков ждём}. Возвращает Rezultat."""
    pos, uv, idx = (np.asarray(geom[0], float), np.asarray(geom[1], float), np.asarray(geom[2], np.int64))
    W, H = int(atlas[0]), int(atlas[1])
    F = len(idx)
    parts = pasport.get("parts", [])
    if not F:
        return _vse_unknown(pasport, "в модели нет граней", (H, W))
    # 1. порядок граней (R03)
    pak_g, total = ({}, 0)
    try:
        if pak is not None:
            pak_g, total = grani_pak(pak)
    except ValueError as e:
        return _vse_unknown(pasport, "пак не читается: %s" % e, (H, W))
    nsrc = total if pak is not None else (len(sam["part"]) if sam is not None else 0)
    if sam is not None and pak is not None and len(sam["part"]) != total:
        return _vse_unknown(pasport, "граней у SAM2 %d, у пака %d — разные модели" % (len(sam["part"]), total), (H, W))
    pr = None
    if pak is None and sam is None:
        karta = np.arange(F, dtype=np.int64)
        pr = {"ok": True, "metod": "net_istochnika", "mediana_mm": None, "p99_mm": None, "max_mm": None, "neodnoznachnyh": 0, "neodn_dolya": 0.0, "povtorov_istochnika": 0, "prichina": None}
    elif istochnik is not None:
        pr = perenos_granej(istochnik[0], np.asarray(istochnik[1], np.int64), pos, idx, ed_v_metre)
        karta = pr["karta"]
        if nsrc != len(istochnik[1]):
            return _vse_unknown(pasport, "граней у пака/SAM2 %d, у модели-источника %d" % (nsrc, len(istochnik[1])), (H, W))
    else:
        if nsrc != F:
            return _vse_unknown(pasport, "граней у пака/SAM2 %d, в модели %d, геометрии источника нет — порядок граней не доказан" % (nsrc, F), (H, W))
        ok = bool(poryadok_dokazan)
        pr = {"ok": ok, "metod": "dano_snaruzhi" if ok else "ne_dokazan", "mediana_mm": None, "p99_mm": None, "max_mm": None, "neodnoznachnyh": 0, "neodn_dolya": 0.0,
              "povtorov_istochnika": 0, "prichina": None if ok else "порядок граней пака/SAM2 не доказан (нет геометрии источника и отпечатка)"}
        karta = np.arange(F, dtype=np.int64)
    r = Rezultat((H, W))
    r.perenos = {k: v for k, v in pr.items() if k != "karta"}
    if not pr["ok"]:
        out = _vse_unknown(pasport, "порядок граней пака/SAM2: %s" % pr["prichina"], (H, W))
        out.perenos = r.perenos
        return out
    sootv = karta >= 0

    def v_priemnik(src_bool):
        """булев массив граней источника → булев массив граней модели"""
        return src_bool[np.where(sootv, karta, 0)] & sootv

    r.neopredelennye = int((~sootv).sum())
    tri = treugolniki_px(uv, idx, W, H, uv_offset, uv_scale)
    vne = vne_atlasa(tri, W, H)
    _, _, ploshad = statistika_granej(pos, idx)
    # 2. остаток: грани источника вне деталей пака; из него вынимаются грани «не обивка» и «и там и там» по SAM2
    v_pake = np.zeros(nsrc, dtype=bool)
    for a in pak_g.values():
        v_pake[a] = True
    claimed = {pid for p in parts for pid in (p.get("pack_ids") or [])}
    r.bez_pasporta = sorted(set(pak_g) - claimed)
    sam_lab, sam_role = None, {}
    if sam is not None:
        sam_lab = np.asarray(sam["part"], np.int64)
        sam_role = {int(k): v for k, v in (sam.get("roles") or {}).items()}
    ostatok_src = ~v_pake if pak is not None else np.zeros(nsrc, dtype=bool)
    vynuto = np.zeros(nsrc, dtype=bool)
    if sam_lab is not None and pak is not None:
        for k in np.unique(sam_lab[sam_lab >= 0]):
            gk = sam_lab == k
            v_ost = float((gk & ostatok_src).sum()) / max(int(gk.sum()), 1)
            if v_ost >= OSTATOK_CHIST and sam_role.get(int(k)) in ROLI_OBIVKA:
                continue
            vynuto |= gk & ostatok_src            # не обивка (ножки…) или часть лежит и в остатке, и в деталях пака
        ostatok_src &= ~vynuto
    # 3. грани каждой детали паспорта (в нумерации источника) и причины
    grani_src, metod, prich = {}, {}, {}
    for p in parts:
        pid, ids = p["part_id"], list(p.get("pack_ids") or [])
        if pid in ROLI_OSTATOK:
            if pak is not None:
                grani_src[pid], metod[pid] = ostatok_src.copy(), ("pak+sam2" if sam_lab is not None else "pak")
            elif sam_lab is not None:
                tel = np.isin(sam_lab, [k for k, ro in sam_role.items() if ro in ROLI_OBIVKA])
                grani_src[pid], metod[pid] = tel, "sam2"
            else:
                grani_src[pid], metod[pid] = np.zeros(nsrc, dtype=bool), "net"
                prich[pid] = "нет пака деталей и частей SAM2: вся модель НЕ красится"
        elif ids:
            if pak is None:
                grani_src[pid], metod[pid] = np.zeros(nsrc, dtype=bool), "net"
                prich[pid] = "нет пака деталей — грани детали неизвестны"
            else:
                net = [i for i in ids if i not in pak_g]
                m = np.zeros(nsrc, dtype=bool)
                for i in ids:
                    if i in pak_g:
                        m[pak_g[i]] = True
                grani_src[pid], metod[pid] = m, ("pak" if not net else "pak_nepolnyj")
                if net:
                    prich[pid] = "в паке нет деталей: %s" % ", ".join(net)
        else:
            grani_src[pid], metod[pid] = np.zeros(nsrc, dtype=bool), "net"
            prich[pid] = "у детали нет pack_ids"
    # 4. по каждой детали: грани модели, целость, смесь ролей SAM2
    gr = {}
    dvojnye = np.zeros(F, dtype=bool)
    vladelec = np.full(F, -1, dtype=np.int64)
    for i, p in enumerate(parts):
        pid = p["part_id"]
        m = v_priemnik(grani_src[pid]) if grani_src[pid].any() else np.zeros(F, dtype=bool)
        gr[pid] = m
        sec = m & (vladelec >= 0)
        if sec.any():
            same = np.array([semejstvo(parts[int(o)].get("material")) == semejstvo(p.get("material")) for o in vladelec[sec]])
            dv = np.nonzero(sec)[0][~same]
            dvojnye[dv] = True
        vladelec[m & (vladelec < 0)] = i
    st = {}
    for p in parts:
        pid, m = p["part_id"], gr[p["part_id"]]
        c = {"status": "ok", "prichina": None, "metod": metod[pid], "granej": int(m.sum()), "tekseli": 0, "pokrytie": None, "chistota": None, "kuskov": None, "tonkaya": False}
        plohie = []
        if pid in prich:
            plohie.append(prich[pid])
        if not m.any() and pid not in prich:
            plohie.append("у детали ни одной грани")
        if m.any():
            _, nk = komponenty(pos, idx, m)
            c["kuskov"] = nk
            ok_nk = (ozhid_kuskov or {}).get(pid)
            if ok_nk is not None and nk != ok_nk:
                plohie.append("кусков %d, ждали %d (разрыв или лишнее)" % (nk, ok_nk))
            tonk = p.get("role") in TONKIE_ROLI or tonkaya_po_forme(pos, idx, m)
            c["tonkaya"] = bool(tonk)
            if tonk and int(m.sum()) < MIN_GRANEJ_TONKOJ:
                plohie.append("тонкая опора: %d граней < %d — потеряна" % (int(m.sum()), MIN_GRANEJ_TONKOJ))
            ar = float(ploshad[m].sum())
            c["pokrytie"] = (float(ploshad[m & ~vne].sum()) / ar) if ar > 0 else 0.0
            if c["pokrytie"] < POKRYTIE_MIN:
                plohie.append("в листе только %.0f %% площади детали (UV вне листа)" % (100 * c["pokrytie"]))
            ndv = int((m & dvojnye).sum())
            if ndv:
                plohie.append("%d граней назначены и другому семейству материала" % ndv)
            if sam_lab is not None and metod[pid] in ("pak", "pak+sam2") and pid not in ROLI_OSTATOK:
                ist = grani_src[pid]
                roli = {}
                for k in np.unique(sam_lab[ist & (sam_lab >= 0)]):
                    ro = sam_role.get(int(k), "unknown")
                    roli[ro] = roli.get(ro, 0) + int((ist & (sam_lab == k)).sum())
                znachimye = [ro for ro, n in roli.items() if n / max(int(ist.sum()), 1) >= SHARE_SMESH]
                if len(znachimye) >= 2:
                    plohie.append("смешанная деталь: SAM2 видит роли %s" % ", ".join(sorted(znachimye)))
        c["status"] = "unknown" if plohie else "ok"
        c["prichina"] = "; ".join(plohie) or None
        if p.get("status") == "not_applicable":
            c["status"], c["prichina"] = "not_applicable", p.get("prichina")
        st[pid] = c
    # 5. растр, UV-конфликты (R06)
    fam_maski, chast_maski = {}, {}
    for p in parts:
        pid = p["part_id"]
        m = gr[pid] & ~vne & ~dvojnye
        if not m.any():
            continue
        z = zakrasit(tri, m, W, H) > 0
        chast_maski[pid] = np.packbits(z)
        f = semejstvo(p.get("material"))
        fam_maski[f] = (fam_maski[f] | z) if f in fam_maski else z.copy()
    tot = np.zeros((H, W), dtype=np.uint8)
    for z in fam_maski.values():
        tot += z.astype(np.uint8)
    konf_sem = {f: z & (tot > 1) for f, z in fam_maski.items()}
    for i, f1 in enumerate(sorted(fam_maski)):
        for f2 in sorted(fam_maski)[i + 1:]:
            n = int((fam_maski[f1] & fam_maski[f2]).sum())
            if n:
                r.konflikty.append({"a": f1, "b": f2, "tekseli": n})
    for p in parts:
        pid = p["part_id"]
        c = st[pid]
        if pid not in chast_maski:
            r.chasti[pid] = c
            continue
        z = np.unpackbits(chast_maski[pid])[: H * W].reshape(H, W) > 0
        f = semejstvo(p.get("material"))
        do = int(z.sum())
        z &= ~konf_sem.get(f, np.zeros_like(z))
        po = int(z.sum())
        c["tekseli"] = po
        c["chistota"] = (po / do) if do else 1.0
        if c["chistota"] < CHISTOTA_MIN and c["status"] == "ok":
            c["status"] = "unknown"
            c["prichina"] = "общих текселей с другим материалом %.1f %% > %.0f %%" % (100 * (1 - c["chistota"]), 100 * (1 - CHISTOTA_MIN))
        r._put(pid, z)
        r.chasti[pid] = c
    for p in parts:
        r.chasti.setdefault(p["part_id"], st[p["part_id"]])
    # 6. защита: маски других семейств + неопределённые грани + пояс в свободных текселях
    import cv2
    neopr = (~sootv) | dvojnye | vynuto_v_priemnik(vynuto, karta, sootv, nsrc)
    zneopr = zakrasit(tri, neopr & ~vne, W, H) > 0 if neopr.any() else np.zeros((H, W), dtype=bool)
    zanyato = np.zeros((H, W), dtype=bool)
    for z in fam_maski.values():
        zanyato |= z
    for f in fam_maski:
        chuzhie = zneopr.copy()
        for f2, z in fam_maski.items():
            if f2 != f:
                chuzhie |= z
        pojas = cv2.dilate(chuzhie.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        r._zashita[f] = np.packbits(chuzhie | (pojas & ~zanyato))
    r.neopredelennye = int(neopr.sum())
    # 6б. карты «грань → деталь» в нумерации модели (для потребителей цвета). Пусто = детали нет / не доказана; «вся модель» не подставляется
    r.det_of_face = np.full(F, "", dtype="<U32")
    v_detalyah = np.zeros(F, dtype=np.int64)
    for did in sorted(pak_g):
        mk = np.zeros(nsrc, dtype=bool)
        mk[pak_g[did]] = True
        mm = v_priemnik(mk)
        r.det_of_face[mm] = did
        v_detalyah += mm
    r.det_of_face[v_detalyah > 1] = ""      # грань в двух деталях пака — детали нет (не угадываем)
    r.part_of_face = np.full(F, "", dtype="<U32")
    for p in parts:
        if r.chasti[p["part_id"]]["status"] == "ok":
            r.part_of_face[gr[p["part_id"]] & (r.part_of_face == "") & ~dvojnye] = p["part_id"]
    # 7. готовность
    if r.konflikty and any(c["status"] == "unknown" and c.get("chistota") is not None and c["chistota"] < CHISTOTA_MIN for c in r.chasti.values()):
        r.prichiny_ostanovki.append("UV: деталей разных материалов в одних текселях")
    for p in parts:
        c = r.chasti[p["part_id"]]
        if c["status"] == "unknown" and p.get("status", "planned") == "planned":
            r.prichiny_ostanovki.append("деталь %s: %s" % (p["part_id"], c["prichina"]))
    r.gotovo = not r.prichiny_ostanovki
    return r


def vynuto_v_priemnik(vynuto, karta, sootv, nsrc):
    """грани источника, вынутые из остатка (не обивка / лежат и там и там), → булев массив граней модели; пусто — нули"""
    if not vynuto.any():
        return np.zeros(len(karta), dtype=bool)
    return vynuto[np.where(sootv, karta, 0)] & sootv


def zashita_png(rez, family):
    z = rez._zashita.get(family)
    if z is None:
        return None
    H, W = rez.shape
    return (np.unpackbits(z)[: H * W].reshape(H, W) * 255).astype(np.uint8)


# ───────────────────────── паспорт и запись ─────────────────────────
def sha_maski(m):
    return hashlib.sha256(np.ascontiguousarray(m).tobytes()).hexdigest()


def vstavit_v_pasport(pasport, rez, papka_png=None, product_id=None):
    """КОПИЯ паспорта: в каждой детали блок `maski`, наверху блок `geom`. Чужие блоки и поля не меняются."""
    out = copy.deepcopy(pasport)
    for p in out.get("parts", []):
        c = rez.chasti.get(p["part_id"])
        if c is None:
            continue
        b = {k: c[k] for k in ("status", "prichina", "metod", "granej", "tekseli", "pokrytie", "chistota", "kuskov", "tonkaya") if k in c}
        m = rez.maska(p["part_id"])
        b["maska_sha256"] = sha_maski(m) if m is not None else None
        b["maska_png"] = (os.path.join(papka_png, "%s-%s.png" % (product_id or out.get("product_id", "x"), p["part_id"])) if (papka_png and m is not None) else None)
        b["rules_version"] = RULES_VERSION
        p["maski"] = b
    out["geom"] = {"rules_version": RULES_VERSION, "gotovo": rez.gotovo, "prichiny_ostanovki": list(rez.prichiny_ostanovki), "perenos": rez.perenos,
                   "konflikty": rez.konflikty, "neopredelennyh_granej": rez.neopredelennye, "bez_pasporta": list(rez.bez_pasporta)}
    return out


def zapisat(rez, pasport, papka, product_id):
    """маски PNG и паспорт-копия `<id>.maski.json` — только в papka (создаётся). Возвращает путь json."""
    import cv2
    os.makedirs(papka, exist_ok=True)
    for p in pasport.get("parts", []):
        m = rez.maska(p["part_id"])
        if m is not None:
            cv2.imwrite(os.path.join(papka, "%s-%s.png" % (product_id, p["part_id"])), m)
    for f in rez._zashita:
        cv2.imwrite(os.path.join(papka, "%s-zashita-%s.png" % (product_id, f)), zashita_png(rez, f))
    if rez.det_of_face is not None:
        zam = {"metod_perenosa": (rez.perenos or {}).get("metod"), "perenos_ok": (rez.perenos or {}).get("ok"), "rules_version": RULES_VERSION,
               "chasti": {k: {"status": c["status"], "metod": c["metod"], "tonkaya": c.get("tonkaya"), "prichina": c["prichina"]} for k, c in rez.chasti.items()}}
        np.savez_compressed(os.path.join(papka, "%s.grani.npz" % product_id), det_of_face=rez.det_of_face, part_of_face=rez.part_of_face,
                            zametka=np.array(json.dumps(zam, ensure_ascii=False)))
    put = os.path.join(papka, "%s.maski.json" % product_id)
    with open(put, "w", encoding="utf-8") as fh:
        json.dump(vstavit_v_pasport(pasport, rez, papka, product_id), fh, ensure_ascii=False, indent=1)
    return put


def main(argv):
    def opt(n, d=None):
        return argv[argv.index(n) + 1] if n in argv else d
    dekod, pasp, out = opt("--dekod"), opt("--pasport"), opt("--out")
    if not (dekod and pasp and out):
        print(__doc__)
        return 2
    pos, uv, idx, meta = chitat_dekod(dekod)
    pasport = json.load(open(pasp, encoding="utf-8"))
    pak = json.load(open(opt("--pak"), encoding="utf-8")) if opt("--pak") else None
    sam = None
    if opt("--sam"):
        sp = opt("--sam")
        pj = json.load(open(os.path.join(sp, "parts.json"), encoding="utf-8"))
        sam = {"part": np.load(os.path.join(sp, "parts.npz"))["part"], "roles": {int(x["id"]): x.get("role") for x in pj["parts"]}}
    ist = None
    if opt("--istochnik-dekod"):
        ip, _, ii, _ = chitat_dekod(opt("--istochnik-dekod"))
        ist = (ip, ii)
    tr = ((meta.get("material") or {}).get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}
    tr = (tr.get("extensions") or {}).get("KHR_texture_transform") or {}
    W, H = (int(x) for x in (opt("--atlas", "4096x4096")).split("x"))
    rez = postroit((pos, uv, idx), (W, H), pasport, pak, sam, ist, tr.get("offset", (0.0, 0.0)), tr.get("scale", (1.0, 1.0)))
    pid = pasport.get("product_id", "x")
    put = zapisat(rez, pasport, out, pid)
    for k, c in rez.chasti.items():
        print("%s\t%s\t%s\tграней=%s\ttекселей=%s\t%s" % (k, c["status"], c["metod"], c["granej"], c["tekseli"], c["prichina"] or "-"))
    print("gotovo=%s\t%s" % (rez.gotovo, put))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
