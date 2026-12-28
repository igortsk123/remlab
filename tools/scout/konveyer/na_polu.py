"""Модель на странице стоит на полу (владелец TG 5453): низ — на y=0, центр — по x/z.

`postavit(копия, povorot, vershiny)` меняет только заголовок GLB копии для страницы (корневой узел: поворот шага «поставить» и сдвиг; у формы без
материалов — серый), исходники не трогаются, геометрия не переписывается.
`opora(v)` — грань выпуклой оболочки, на которой модель устойчиво стоит; `naklon(glb)` — на сколько градусов она наклонена.
"""
from __future__ import annotations

import json
import math
import os
import struct

import numpy as np

UZEL = 'na-polu'
POROG = 3.0                                                                          # градусы: больше — «низ не выровнен»
GLUBINA_UZLOV = 64                                                                   # глубже — считаем циклом
ROVNO = 'remlab_rovno'                                                               # узел с поворотом конвейера в самом файле
OPORA_MAX = 41.0                                                                     # круче этого грань опорой не считаем (как rules/postavit.json)
SERYJ = {'name': 'forma-seraya', 'pbrMetallicRoughness': {'baseColorFactor': [0.6, 0.6, 0.62, 1.0], 'metallicFactor': 0.0, 'roughnessFactor': 0.8}, 'doubleSided': True}
_TIP = {5120: ('i1', 127.0), 5121: ('u1', 255.0), 5122: ('<i2', 32767.0), 5123: ('<u2', 65535.0), 5125: ('<u4', 4294967295.0), 5126: ('<f4', 1.0)}

MYAGKIE = ('подушка', 'плед', 'штор', 'чехол', 'декоративный чехол')                                                # мягкий текстиль: низ круглый по природе, это не наклон


def myagkij(imya: str) -> bool:
    return (imya or '').strip().lower().startswith(MYAGKIE)


def _chitat(put: str) -> tuple[dict, bytes]:
    with open(put, 'rb') as f:
        b = f.read()
    if b[:4] != b'glTF' or b[16:20] != b'JSON':
        raise ValueError('не GLB')
    n = struct.unpack('<I', b[12:16])[0]
    return json.loads(b[20:20 + n]), b[20 + n:]


def _matrica(uzel: dict) -> np.ndarray:
    if 'matrix' in uzel:
        return np.array(uzel['matrix'], float).reshape(4, 4).T
    x, y, z, w = uzel.get('rotation', (0, 0, 0, 1))
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    m = np.eye(4)
    m[:3, :3] = r * np.array(uzel.get('scale', (1, 1, 1)), float)
    m[:3, 3] = uzel.get('translation', (0, 0, 0))
    return m


def _korni(j: dict) -> list:
    return j['scenes'][j.get('scene', 0)]['nodes']


def _primitivy(j: dict):
    """(номер POSITION-аксессора, матрица в мир) по всем узлам сцены."""
    stek = [(i, np.eye(4), 0) for i in _korni(j)]
    while stek:
        i, roditel, glub = stek.pop()
        if glub > GLUBINA_UZLOV:
            raise ValueError('цикл узлов или слишком глубокое дерево')                   # битый GLB: без этого обход не кончается
        uzel = j['nodes'][i]
        m = roditel @ _matrica(uzel)
        stek += [(c, m, glub + 1) for c in uzel.get('children', [])]
        if 'mesh' in uzel:
            for pr in j['meshes'][uzel['mesh']]['primitives']:
                yield pr['attributes']['POSITION'], m


def granicy(j: dict) -> tuple[np.ndarray, np.ndarray]:
    """Габарит сцены по min/max аксессоров (годится и для сжатых копий)."""
    tochki = []
    for a, m in _primitivy(j):
        acc = j['accessors'][a]
        k = _TIP[acc['componentType']][1] if acc.get('normalized') else 1.0
        lo, hi = np.array(acc['min'], float) / k, np.array(acc['max'], float) / k
        ugly = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
        tochki.append((ugly @ m.T)[:, :3])
    vse = np.vstack(tochki)
    return vse.min(0), vse.max(0)


def granicy_fakt(put: str) -> tuple[np.ndarray, np.ndarray]:
    """Габарит сцены файла по САМИМ вершинам (сжатую копию разжимает gltfpack); вершин не прочитать — по заявленным min/max (`granicy`).
    Заявленные min/max после чистки геометрии бывают устаревшими (Неста №6, 28.12: 34,3 см вместо 23,5) — для размера и k берём это, не `granicy`."""
    v = vershiny(put)
    if v is not None:
        return v.min(0), v.max(0)
    return granicy(_chitat(put)[0])


def _seryj(j: dict) -> bool:
    """Форма без материалов выглядит белым пятном — даём ей серый."""
    if j.get('materials'):
        return False
    j['materials'] = [SERYJ]
    for m in j.get('meshes', []):
        for pr in m['primitives']:
            pr['material'] = 0
    return True


def postavit(put: str, povorot=None, vershiny=None) -> bool:
    """Поворот povorot (3×3) вокруг начала координат, затем дно — на y=0, середина — в x=z=0. `vershiny` — вершины в мире для точного пола
    (без них габарит повёрнутой модели берётся по углам коробки). Уже так поставлена или не читается — False."""
    try:
        j, hvost = _chitat(put)
        korni = _korni(j)
        uzel = next((j['nodes'][i] for i in korni if j['nodes'][i].get('name') == UZEL), None)
        kod = None if povorot is None else [round(float(x), 5) for x in np.ravel(povorot)]
        if uzel is not None and (kod is None or (uzel.get('extras') or {}).get('povorot') == kod):
            return False
        deti = list(uzel['children']) if uzel is not None else list(korni)
        if uzel is None:
            uzel = {'name': UZEL, 'children': deti}
            j['nodes'].append(uzel)
            nomer = len(j['nodes']) - 1
        else:
            nomer = j['nodes'].index(uzel)
        for k in ('matrix', 'translation', 'rotation', 'scale', 'extras'):
            uzel.pop(k, None)
        j['scenes'][j.get('scene', 0)]['nodes'] = deti
        _seryj(j)
        R = np.eye(3) if povorot is None else np.array(povorot, float).reshape(3, 3)
        if vershiny is not None:
            v = vershiny @ R.T
            lo, hi = v.min(0), v.max(0)
        else:
            lo, hi = granicy(j)
            ugly = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) @ R.T
            lo, hi = ugly.min(0), ugly.max(0)
    except (OSError, ValueError, KeyError, IndexError):
        return False
    sdvig = [float(-(lo[0] + hi[0]) / 2), float(-lo[1]), float(-(lo[2] + hi[2]) / 2)]
    if kod is None:
        uzel['translation'] = sdvig
    else:
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = R, sdvig
        uzel['matrix'] = [float(x) for x in M.T.ravel()]
        uzel['extras'] = {'povorot': kod}
    j['scenes'][j.get('scene', 0)]['nodes'] = [nomer]
    _zapisat(put, j, hvost)
    return True


def _zapisat(put: str, j: dict, hvost: bytes) -> None:
    js = json.dumps(j, separators=(',', ':')).encode()
    js += b' ' * (-len(js) % 4)
    with open(put + '.tmp', 'wb') as f:
        f.write(struct.pack('<4sII', b'glTF', 2, 20 + len(js) + len(hvost)) + struct.pack('<I4s', len(js), b'JSON') + js + hvost)
    os.replace(put + '.tmp', put)


def dovernut_li(put: str) -> bool:
    """В файл уже записан поворот конвейера (`dovernut`) — страница его второй раз не ставит на пол."""
    try:
        j = _chitat(put)[0]
        return any(j['nodes'][i].get('name') == ROVNO for i in _vse_korni(j))
    except (OSError, ValueError, KeyError, IndexError):
        return False


def zapisannyj_povorot(put: str) -> np.ndarray | None:
    """Поворот 3×3, записанный конвейером в файл (`dovernut`); не записан или не прочитать — None."""
    try:
        j = _chitat(put)[0]
        for i in _vse_korni(j):
            if j['nodes'][i].get('name') == ROVNO:
                return np.array(j['nodes'][i]['matrix'], float).reshape(4, 4).T[:3, :3]
    except (OSError, ValueError, KeyError, IndexError):
        pass
    return None


def _vse_korni(j: dict) -> list:
    """Корни сцены и дети узла страницы над ними."""
    out = []
    for i in _korni(j):
        out.append(i)
        if j['nodes'][i].get('name') == UZEL:
            out += j['nodes'][i].get('children', [])
    return out


def dovernut(put: str, povorot) -> bool:
    """Поворот (3×3) — в сам файл: узел ROVNO над прежними корнями, низ на y=0, середина в x=z=0. Геометрия, сжатие и материалы не трогаются, любой
    просмотрщик glTF видит модель ровной. Уже записан или вершины не прочитать — False."""
    try:
        v = vershiny(put)
        j, hvost = _chitat(put)
        korni = _korni(j)
        if v is None or dovernut_li(put):
            return False
        R = np.array(povorot, float).reshape(3, 3)
        w = v @ R.T
        lo, hi = w.min(0), w.max(0)
        M = np.eye(4)
        M[:3, :3], M[:3, 3] = R, [-(lo[0] + hi[0]) / 2, -lo[1], -(lo[2] + hi[2]) / 2]
        j['nodes'].append({'name': ROVNO, 'children': list(korni), 'matrix': [float(x) for x in M.T.ravel()]})
        j['scenes'][j.get('scene', 0)]['nodes'] = [len(j['nodes']) - 1]
        _zapisat(put, j, hvost)
    except (OSError, ValueError, KeyError, IndexError):
        return False
    return True


def _vershiny(j: dict, hvost: bytes) -> np.ndarray | None:
    """Вершины в мире; сжатая геометрия (meshopt/draco) — None."""
    if {'KHR_draco_mesh_compression', 'EXT_meshopt_compression'} & set(j.get('extensionsUsed') or []):
        return None
    dannye, out = hvost[8:], []
    for a, m in _primitivy(j):
        acc = j['accessors'][a]
        bv = j['bufferViews'][acc['bufferView']]
        tip, k = _TIP[acc['componentType']]
        razmer = np.dtype(tip).itemsize
        shag = bv.get('byteStride') or 3 * razmer
        nachalo = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
        syrye = np.frombuffer(dannye, np.uint8, (acc['count'] - 1) * shag + 3 * razmer, nachalo)
        idx = np.arange(acc['count'])[:, None] * shag + np.arange(3 * razmer)[None, :]
        v = syrye[idx].copy().view(tip).reshape(-1, 3).astype(float)
        if acc.get('normalized'):
            v /= k
        out.append(v @ m[:3, :3].T + m[:3, 3])
    return np.vstack(out) if out else None


def opora(v: np.ndarray, max_grad: float = OPORA_MAX) -> np.ndarray | None:
    """Наружная нормаль грани оболочки, на которой модель устойчиво стоит (середина проецируется внутрь грани вдоль её нормали), самой пологой и не
    круче max_grad; None — опоры нет. Условие не зависит от того, как модель повёрнута."""
    from scipy.spatial import ConvexHull

    try:
        h = ConvexHull(v)
    except Exception:  # noqa: BLE001  плоская или битая сетка
        return None
    maska = h.equations[:, 1] <= -math.cos(math.radians(max_grad))
    if not maska.any():
        return None
    ur, tri = h.equations[maska], v[h.simplices[maska]]
    n, c = ur[:, :3], v.mean(0)

    def vnutri(a, b, t, norm):
        z = np.stack([np.einsum('ij,ij->i', np.cross(b[:, i], t - a[:, i]), norm) for i in range(3)], axis=1)
        return (z >= -1e-12).all(1) | (z <= 1e-12).all(1)

    storony = np.roll(tri, -1, axis=1) - tri
    nashlis = vnutri(tri, storony, c - n * (n @ c + ur[:, 3])[:, None], n)
    if not nashlis.any():                                                            # узкая высокая мебель в наклоне: середина по нормали чуть мимо
        niz = np.array([0.0, -1.0, 0.0])                                             # ножек — берём грань под серединой по вертикали (после поворота совпадает)
        plosko = tri * [1.0, 0.0, 1.0]
        nashlis = vnutri(plosko, np.roll(plosko, -1, axis=1) - plosko, c * [1.0, 0.0, 1.0], np.broadcast_to(niz, n.shape))
    if not nashlis.any():
        return None
    k = n[nashlis]
    luchshaya = k[np.argmin(k[:, 1])]
    if luchshaya[1] > -math.cos(math.radians(KRUTO)) and verh_rovnyj(v):             # крышка ровная — модель уже стоит, крутая грань не низ
        return np.array([0.0, -1.0, 0.0])
    return luchshaya.copy()


KRUTO = 20.0            # опора круче этого — уже не «слегка кривые ножки» (= niz_max_grad постановки)


def verh_rovnyj(v: np.ndarray, tolshchina: float = 0.01, dolya: float = 0.6) -> bool:
    """Крышка ровная и широкая: верхний слой (1 % высоты) занимает ≥ 60 % габарита в плане по обеим осям. Обувница на двух передних ножках с задней
    тумбой у стены (Торвалль, владелец TG 2977) стоит ровно, а по грани «ножки — тумба» её клали на 38°. У опрокинутой модели такого слоя нет."""
    v = np.asarray(v, dtype=float)
    h, plan = float(np.ptp(v[:, 1])), np.ptp(v[:, [0, 2]], axis=0)
    if h <= 0 or (plan <= 0).any():
        return False
    sloj = v[v[:, 1] >= v[:, 1].max() - tolshchina * h][:, [0, 2]]
    return bool((np.ptp(sloj, axis=0) >= dolya * plan).all())


def ugol_opory(v: np.ndarray, max_grad: float = OPORA_MAX) -> float | None:
    n = opora(v, max_grad)
    return None if n is None else math.degrees(math.acos(min(1.0, -n[1])))


def vershiny(put: str) -> np.ndarray | None:
    """Вершины модели в мире; сжатая (meshopt/draco) — через gltfpack, если он есть; не прочитать — None."""
    try:
        v = _vershiny(*_chitat(put))
        if v is None:
            import sys
            import tempfile

            if (scout := os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) not in sys.path:
                sys.path.append(scout)
            import mesh_rovno_razmer as RR

            with tempfile.TemporaryDirectory(prefix='na-polu-') as d:
                v = RR.vertices(put, d)
        return v if v is not None and len(v) >= 4 else None
    except Exception:  # noqa: BLE001  битый файл или нет распаковщика
        return None


def naklon(put: str) -> float | None:
    """Градусы наклона опорной грани; None — определить нечем (не читается или опоры под серединой нет)."""
    v = vershiny(put)
    return None if v is None else ugol_opory(v)
