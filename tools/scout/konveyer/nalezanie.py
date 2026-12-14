"""Налезание краски (владелец TG 2987, директор 14.12): сдвиг цвета идёт только по точкам своего материала, после шага — проверка, что чужой цвет и металл целы.

Случаи: шкаф 531761 (к3) — светлая металлическая штанга стала белой: «ровный блеск» снял с неё металл; стол 935022 (к4) — деревянная кромка попала в часть «рама»
и получила сдвиг белой рамы."""
from __future__ import annotations

import io

import numpy as np

DL, AB = 25.0, 14.0     # свой материал части: тень и рисунок не дальше этого по светлоте и по цветности
KRAJ = 0.4              # плавный край, чтобы не было рваной границы
METALL = 180            # канал B карты блеска: настоящий металл (у пятен генератора ≈ 100)
SDVINUT = 8.0           # ΔE: чужую точку заметно утянули
CHUZHAYA = 20.0         # ΔE от главного цвета части: точка другого материала
POROG = 0.005           # доля поверхности
MELKAYA = 0.2           # металла меньше этой доли вещи или части — это деталь (штанга, фурнитура): её цвет не сдвигаем


def glavnyj(lab: np.ndarray, ves: np.ndarray | None = None) -> np.ndarray:
    from .shag_cvet_k2 import centr_materiala
    lab = lab.reshape(-1, 3)
    ves = np.ones(len(lab)) if ves is None else ves
    if len(lab) > 20000:
        lab, ves = lab[:: len(lab) // 20000], ves[:: len(ves) // 20000]
    return np.asarray(centr_materiala(lab, ves), float)


def ves_svoego(lab: np.ndarray, c: np.ndarray) -> np.ndarray:
    """1 — точка того же материала, что и цвет `c`; 0 — другого; между ними плавно."""
    d = np.maximum(np.abs(lab[..., 0] - c[0]) / DL, np.hypot(lab[..., 1] - c[1], lab[..., 2] - c[2]) / AB)
    return np.clip((1.0 + KRAJ - d) / KRAJ, 0.0, 1.0)


def metall(j: dict, binc: bytes, forma) -> np.ndarray | None:
    """Точки картинки цвета (размер `forma`), где по карте блеска настоящий металл; None — карты блеска нет."""
    import a1_tone as A
    from PIL import Image
    m = ((j.get('materials') or [{}])[0].get('pbrMetallicRoughness') or {}).get('metallicRoughnessTexture')
    if not m:
        return None
    b = Image.open(io.BytesIO(A.image_bytes(j, binc, j['textures'][m['index']]['source']))).convert('RGB').split()[2]
    if b.size != (forma[1], forma[0]):
        b = b.resize((forma[1], forma[0]), Image.NEAREST)
    return np.array(b) > METALL


def detal(metall_maska: np.ndarray | None, sredi: np.ndarray) -> np.ndarray:
    """Точки металла внутри `sredi`, если это мелкая деталь; металлическая вещь или часть целиком — пусто (её цвет правится как обычно)."""
    if metall_maska is None:
        return np.zeros_like(sredi)
    m = sredi & metall_maska
    return m if m.sum() < MELKAYA * max(int(sredi.sum()), 1) else np.zeros_like(sredi)


def dolya_utyanutogo(lab_do, lab_posle, ploshchad, chast=None, metall_do=None, metall_posle=None) -> float:
    """Доля поверхности, где точку ДРУГОГО материала утянуло за частью или пропал металл. Всё — по граням; `chast` — номер части грани (нет — вся вещь одна)."""
    chast = np.zeros(len(ploshchad), int) if chast is None else np.asarray(chast)
    plohie = np.zeros(len(ploshchad), bool)
    for p in np.unique(chast):
        sel = chast == p
        c = glavnyj(lab_do[sel], ploshchad[sel])
        chuzhie = np.linalg.norm(lab_do[sel] - c, axis=1) > CHUZHAYA
        plohie[np.flatnonzero(sel)[chuzhie & (np.linalg.norm(lab_posle[sel] - lab_do[sel], axis=1) > SDVINUT)]] = True
    if metall_do is not None and metall_posle is not None:
        plohie |= (np.asarray(metall_do) > METALL) & (np.asarray(metall_posle) <= METALL)
    return float(ploshchad[plohie].sum() / max(float(ploshchad.sum()), 1e-12))


def _metall_granej(glb: str, uvc) -> np.ndarray | None:
    import a1_tone as A
    import color_fidelity as CF
    from PIL import Image
    j, b = A.read_glb(glb)
    m = ((j.get('materials') or [{}])[0].get('pbrMetallicRoughness') or {}).get('metallicRoughnessTexture')
    if not m:
        return None
    tex = np.array(Image.open(io.BytesIO(A.image_bytes(j, b, j['textures'][m['index']]['source']))).convert('RGB'))
    return np.asarray(CF.face_colors(tex, uvc))[:, 2]


def utyanuto(glb_do: str, glb_posle: str, chast=None) -> float | None:
    """То же по двум файлам (сетка одна и та же) → доля поверхности; None — сетки разные, сравнить нельзя."""
    import color_fidelity as CF
    _j, _b, _i, tex1, V, F, uvc1 = CF.load_glb(glb_do)
    _j2, _b2, _i2, tex2, _V2, F2, uvc2 = CF.load_glb(glb_posle)
    if len(F) != len(F2):
        return None
    metki_ne_te = chast is not None and len(chast) != len(F)     # метки от другой сетки: цвет по частям сверить не с чем — остаётся металл
    plosh = np.linalg.norm(np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]]), axis=1) / 2
    lab1, lab2 = (CF.rgb_to_lab(np.asarray(CF.face_colors(t, u), np.uint8)) for t, u in ((tex1, uvc1), (tex2, uvc2)))
    return dolya_utyanutogo(lab1, lab1 if metki_ne_te else lab2, plosh, None if metki_ne_te else chast, _metall_granej(glb_do, uvc1), _metall_granej(glb_posle, uvc2))
