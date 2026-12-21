"""ПОЗА КАМЕРЫ К ФОТО — один код на все конвейеры (план konveyer-75-vse-01, a2). Две дороги, один модуль:

1. ОДНО ФОТО, готовая форма (доворот к3, TG 5597/5602): ровная форма → поворот под камеру фото (`pod_kameru`) → покраска → обратный доворот (`v_komnatu`).
   Узел покраски Pixal3D считает камеру фронтальной (азимут 0, высота 0, почти без перспективы), поэтому ровно стоящая форма совмещается с фото хуже косой:
   на тумбе Дигарс 87 % против 95 % после доворота. Порог совмещения (IoU силуэтов < 0,90 — брак `sovmeshchenie`) меряется на ДОВЁРНУТОЙ форме, до денег.
   Код этой дороги взят из `poza_k3.py` (r3, ветка t-20261212-18-k3konv, 7ad9a7dd4) как есть; r3 оставляет у себя только вызовы.
2. НЕСКОЛЬКО ФОТО, mv (`pozy_vidov`): позы камер между кадрами по самим фото (VGGT, запасной путь — силуэт готовой формы) и вход mv — см. `pozy.py`.

CLI (перед пакетом покраски): python3 -m tools.scout.konveyer.poza --forma ровная.glb --rgba вырезка.png --vyhod под_камеру.glb
  пишет GLB и рядом `<vyhod>.poza.json`; код выхода 0 — годна, 2 — брак совмещения (в пакет не брать)."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile

import numpy as np

_SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_SCOUT, os.path.join(_SCOUT, 'salad', 'trellis')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

KOD_BRAKA = 'sovmeshchenie'
_IMENA = {'IOU_MIN': 'poza_iou_min', 'HOLST': 'poza_holst', 'GRANEJ': 'poza_granej', 'NEVYAZKA_MAX': 'poza_nevyazka_max'}   # пороги — в rules/pozy.json (не в коде)


def _pr() -> dict:
    try:
        from tools.scout.konveyer import pozy as PZ
    except ImportError:
        import pozy as PZ
    return PZ.pravila()


def __getattr__(imya):                                  # старые имена (poza_k3.IOU_MIN и др.) читают то же правило
    if imya in _IMENA:
        return _pr()[_IMENA[imya]]
    raise AttributeError(imya)


def _libs():
    import mesh_c_pose as P
    import mesh_rovno_razmer as RR
    return P, RR


def chitat(glb: str, work: str):
    """→ (путь к плоской несжатой модели, вершины, грани)."""
    P, RR = _libs()
    flat, _ = RR.flatten(glb, work, keep_scale=True)
    V, F = P.load(flat)
    return flat, np.asarray(V, float), np.asarray(F)


def povorot(az: float, el: float) -> np.ndarray:
    """Матрица, переносящая камеру (азимут, высота; градусы) в положение «спереди»: v' = v @ M.T."""
    a, b = np.radians(-az), np.radians(el)
    Ry = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    Rx = np.array([[1, 0, 0], [0, np.cos(b), -np.sin(b)], [0, np.sin(b), np.cos(b)]])
    return Rx @ Ry


MERKA = 2   # по какой мерке силуэта считана камера: 1 (без поля) — рамка растянута в квадрат, 2 — дополнена полями


def _ramka(maska: np.ndarray) -> np.ndarray:
    """Силуэт по своей рамке, по центру квадрата; до квадрата — пустыми полями. Растягивать рамку в квадрат нельзя: пропорции пропадают из сравнения, и камера
    «находится» сверху у снимка спереди (диван 112923:13755710248006612839: 23°, совпадение 98 %, а силуэт на 40 % выше фото)."""
    import cv2
    ys, xs = np.where(maska)
    c = maska[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    h, w = c.shape
    n = max(h, w)
    kv = np.zeros((n, n), np.uint8)
    kv[(n - h) // 2:(n - h) // 2 + h, (n - w) // 2:(n - w) // 2 + w] = c
    return cv2.resize(kv, (_pr()['poza_holst'],) * 2, interpolation=cv2.INTER_LINEAR) > 127


def maska_foto(rgba: str) -> np.ndarray:
    from PIL import Image
    return _ramka(np.array(Image.open(rgba).convert('RGBA'))[..., 3] > 200)


def iou_speredi(V: np.ndarray, F: np.ndarray, foto: np.ndarray) -> float:
    """IoU силуэта «спереди» (камера узла, fov 0,1 рад) с силуэтом фото, рамки совмещены."""
    m = maska_speredi(V, F)
    return float((m & foto).sum() / max(1, (m | foto).sum()))


def iou_s_dopuskom(m: np.ndarray, foto: np.ndarray, dolya: float) -> float:
    """IoU силуэтов, обе маски расширены на `dolya` габарита (рамка силуэта = холст): сдвиг тонкой ножки на 1–2 px не съедает совпадение (стулья, директор 21.12)."""
    import cv2
    r = max(1, round(dolya * _pr()['poza_holst']))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    a, b = (cv2.dilate(x.astype(np.uint8), k) > 0 for x in (m, foto))
    return float((a & b).sum() / max(1, (a | b).sum()))


def maska_speredi(V: np.ndarray, F: np.ndarray) -> np.ndarray:
    """Силуэт формы камерой узла (fov 0,1 рад) по своей рамке на холсте — тот, что `iou_speredi` сравнивает с фото."""
    import cv2
    Ft = F[:: -(-len(F) // _pr()['poza_granej'])] if len(F) > _pr()['poza_granej'] else F
    P = V - (V.min(0) + V.max(0)) / 2
    d = (np.linalg.norm(V.max(0) - V.min(0)) / 2) / np.sin(0.05)
    z = d - P[:, 2]
    xy = np.stack([P[:, 0] * d / z, -P[:, 1] * d / z], 1)
    xy -= xy.min(0)
    xy *= (_pr()['poza_holst'] - 8) / xy.max()
    pts = np.round((xy + 4) * 16).astype(np.int32)[Ft]
    m = np.zeros((_pr()['poza_holst'],) * 2, np.uint8)
    for t in pts:
        cv2.fillConvexPoly(m, t, 255, lineType=cv2.LINE_8, shift=4)
    return _ramka(cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)) > 0)


def _rasst(V: np.ndarray, fov: float) -> float:
    """Расстояние камеры с углом fov, при котором модель входит в кадр (тот же счёт, что в `iou_speredi`)."""
    return float((np.linalg.norm(V.max(0) - V.min(0)) / 2) / np.sin(fov / 2))


def _rastyazhka(P: np.ndarray, k: dict) -> np.ndarray:
    d_u, d_k = k['d_uzla'], k['d_kadra']
    return (d_k / (d_k - P[:, 2])) * ((d_u - P[:, 2]) / d_u)


def pod_perspektivu(V: np.ndarray, fov: float) -> tuple[np.ndarray, dict]:
    """Форма, которую камера узла покраски видит так же, как камера кадра с углом `fov` видит исходную: x и y тянутся по глубине, z не меняется. → (вершины, числа растяжки)."""
    c = (V.min(0) + V.max(0)) / 2
    k = {'fov': float(fov), 'd_uzla': _rasst(V, _pr()['poza_fov_uzla']), 'd_kadra': _rasst(V, fov), 'c': c.tolist()}
    P = V - c
    P[:, :2] *= _rastyazhka(P, k)[:, None]
    return P + c, k


def bez_perspektivy(V: np.ndarray, k: dict) -> np.ndarray:
    """Обратное к `pod_perspektivu`."""
    P = V - np.asarray(k['c'], float)
    P[:, :2] /= _rastyazhka(P, k)[:, None]
    return P + np.asarray(k['c'], float)


def najti_kameru(V: np.ndarray, F: np.ndarray, foto: np.ndarray, fov: float | None = None) -> tuple[float, int, int]:
    """→ (IoU, азимут, высота): грубо по обычной сетке (`poza_setka`), затем по 1° вокруг лучшего. Лучший упёрся в край обычной — тот же грубый поиск по широкой
    (`poza_setka_shirokaya`): снятое сбоку или сверху не должно получать камеру «у края» (кровать 112923:649887378626656061: у края 0,89, на 65° — 0,96).
    `fov` — камера кадра с перспективой (None — камера узла покраски)."""
    def po_setke(s):
        return max(_ball(V, F, foto, fov, a, e) for a in range(-s['az'], s['az'] + 1, s['shag']) for e in range(s['el'][0], s['el'][1] + 1, s['shag']))

    s = _pr()['poza_setka']
    luchshij = po_setke(s)
    if abs(luchshij[1]) >= s['az'] or not s['el'][0] < luchshij[2] < s['el'][1]:
        luchshij = max(luchshij, po_setke(_pr()['poza_setka_shirokaya']))
    _, a0, e0 = luchshij
    return _vokrug(V, F, foto, fov, a0, e0)


def _ball(V: np.ndarray, F: np.ndarray, foto: np.ndarray, fov: float | None, a: int, e: int) -> tuple[float, int, int]:
    W = V @ povorot(a, e).T
    return iou_speredi(pod_perspektivu(W, fov)[0] if fov else W, F, foto), a, e


def _vokrug(V: np.ndarray, F: np.ndarray, foto: np.ndarray, fov: float | None, a0: int, e0: int) -> tuple[float, int, int]:
    """Лучшая камера по 1° вокруг (a0, e0)."""
    return max(_ball(V, F, foto, fov, a, e) for a in range(a0 - 3, a0 + 4) for e in range(e0 - 3, e0 + 4))


def zerkalo(V: np.ndarray, F: np.ndarray, foto: np.ndarray, iou: float, az: int, el: int, fov: float) -> tuple[float, int, int, dict]:
    """Силуэт коробки при повороте az и −az почти один. → (IoU, азимут, высота, отметка): из выбранного и зеркального берётся БОЛЬШИЙ IoU (грубая сетка может пройти мимо:
    обувница 112923:…275262 — выбранный 0,972, зеркальный и верный глазом 0,978), а разница меньше `poza_zerkalo_raznica` — лево и право по контуру не различить, такой угол
    не считаем решённым молча (ответ советника 21): отметка {'zerkalo': '?', 'zerkalo_ugly': [взятый, другой]}, иначе {}."""
    if abs(az) <= _pr()['poza_zerkalo_az']:
        return iou, az, el, {}
    pervyj = (iou, az, el)
    vtoroj = _vokrug(V, F, foto, None if fov == _pr()['poza_fov_uzla'] else fov, -az, el)
    if vtoroj[0] > iou:
        pervyj, vtoroj = vtoroj, pervyj
    if pervyj[0] - vtoroj[0] >= _pr()['poza_zerkalo_raznica']:
        return *pervyj, {}
    return *pervyj, {'zerkalo': '?', 'zerkalo_ugly': [{'az': a, 'el': e, 'iou': round(i, 4)} for i, a, e in (pervyj, vtoroj)]}


def _ocenit(V: np.ndarray, F: np.ndarray, foto: np.ndarray) -> tuple[float, int, int, float, float, bool]:
    """Камера фото у всех товаров одной меркой: → (IoU, азимут, высота, угол камеры, IoU камерой узла, камера не оценена). Угол фото неизвестен;
    перспектива — только при заметном выигрыше. «Не оценена» — лучший угол на краю списка, не дошедшего до предела, и совмещение к краю ещё растёт."""
    iou, az, el = najti_kameru(V, F, foto)
    spisok = _pr()['poza_fov_kadra']
    kandidaty = [najti_kameru(V, F, foto, f) + (f,) for f in spisok]
    luchshij = max(kandidaty)
    ne_ocenena = (spisok[-1] < _pr()['poza_fov_predel'] and luchshij[3] == spisok[-1] and luchshij[0] > iou
                  and (len(kandidaty) < 2 or luchshij[0] > kandidaty[-2][0]))
    if luchshij[0] - iou >= _pr()['poza_fov_vyigrysh']:
        return luchshij[0], luchshij[1], luchshij[2], luchshij[3], iou, ne_ocenena
    return iou, az, el, _pr()['poza_fov_uzla'], iou, ne_ocenena


def _verdikt(iou: float, fov: float, bez: float, ne_ocenena: bool) -> dict:
    """Поля позы про ворота и камеру — одни для `pod_kameru` и `poza_foto`; `fov_spisok` — по какой мерке считано (сменится список — кэш перемерят)."""
    porog = _pr()['poza_iou_min']
    out = {'iou': round(iou, 4), 'porog': porog, 'godna': iou >= porog and not ne_ocenena, 'fov_kadra': fov, 'iou_bez_perspektivy': round(bez, 4),
           'fov_spisok': list(_pr()['poza_fov_kadra']), 'merka': MERKA}
    if ne_ocenena:
        out['kamera_ne_ocenena'] = True
    elif porog <= iou < porog + _pr()['poza_na_poroge']:
        out['na_poroge'] = True
    return out


def _kamera(V: np.ndarray, F: np.ndarray, foto: np.ndarray) -> tuple[float, int, int, dict]:
    """Камера фото целиком — одна для `pod_kameru` и `poza_foto`: → (IoU, азимут, высота, поля вердикта с отметкой «зеркало?»)."""
    iou, az, el, fov, bez, ne_ocenena = _ocenit(V, F, foto)
    iou, az, el, zerk = zerkalo(V, F, foto, iou, az, el, fov)
    if fov == _pr()['poza_fov_uzla']:
        bez = iou
    return iou, az, el, {**_verdikt(iou, fov, bez, ne_ocenena), **zerk}


def _na_pol(V: np.ndarray) -> np.ndarray:
    """Сдвиг: низ на y = 0, центр по x и z."""
    return -np.array([(V[:, 0].min() + V[:, 0].max()) / 2, V[:, 1].min(), (V[:, 2].min() + V[:, 2].max()) / 2])


def _kopiya_poiska(V: np.ndarray, F: np.ndarray) -> tuple:
    """Копия формы для перебора камеры (`poza_kamera_granej`; 0 — вся форма): сотни поворотов по 700 тыс. вершин — минуты на товар."""
    import shape_align as SA
    return SA.uproshit(V, F, int(_pr().get('poza_kamera_granej', 0)))


def pod_kameru(forma: str, rgba: str, vyhod: str) -> dict:
    """Ровная форма → форма под камерой фото (файл `vyhod`) + `vyhod.poza.json`. → словарь позы."""
    P, _ = _libs()
    foto = maska_foto(rgba)
    with tempfile.TemporaryDirectory(prefix='poza-k3-') as work:
        flat, V, F = chitat(forma, work)
        rovno = iou_speredi(V, F, foto)
        _iou, az, el, verdikt = _kamera(*_kopiya_poiska(V, F), foto)
        fov = verdikt['fov_kadra']
        M = povorot(az, el)
        k = None
        if fov != _pr()['poza_fov_uzla']:
            W, k = pod_perspektivu(V @ M.T, fov)
            sdvig = _na_pol(W)
            k['c'] = (np.asarray(k['c']) + sdvig).tolist()
            P._glb(vyhod, W + sdvig, F)
        else:
            P.bake(flat, vyhod, M, _na_pol(V @ M.T))
    poza = {'az': az, 'el': el, 'iou_rovno': round(rovno, 4), **verdikt}
    if k:
        poza['perekos'] = k
    with open(vyhod + '.poza.json', 'w', encoding='utf-8') as f:
        json.dump(poza, f, ensure_ascii=False, indent=1)
    return poza


def _cuboty():
    import itertools
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            m = np.zeros((3, 3))
            for r, (c, s) in enumerate(zip(perm, signs)):
                m[r, c] = s
            if np.linalg.det(m) > 0:
                yield m


def sovmestit_osi(V_pokr: np.ndarray, V_vhod: np.ndarray) -> tuple[np.ndarray, float]:
    """Узел может вернуть сетку в других осях и масштабе: → (матрица покрашенная → вход без сдвига, невязка)."""
    from scipy.spatial import cKDTree
    def norm(V):
        c = (V.min(0) + V.max(0)) / 2
        s = float((V.max(0) - V.min(0)).max())
        return (V - c) / s, s
    A, sa = norm(V_pokr)
    B, sb = norm(V_vhod)
    A = A[:: max(1, len(A) // 3000)]
    tree = cKDTree(B[:: max(1, len(B) // 60000)])
    d, Q = min(((float(tree.query(A @ q.T)[0].mean()), q) for q in _cuboty()), key=lambda t: t[0])
    return Q * (sb / sa), d


def v_komnatu(pokrashen: str, forma_pod_kameru: str, vyhod: str) -> dict:
    """Покрашенная сетка → ровная поза комнаты (наклон 0, перёд к +Z, низ на y = 0). Поза берётся из `forma_pod_kameru.poza.json`."""
    P, _ = _libs()
    with open(forma_pod_kameru + '.poza.json', encoding='utf-8') as f:
        poza = json.load(f)
    R = povorot(poza['az'], poza['el'])
    with tempfile.TemporaryDirectory(prefix='poza-k3-a-') as wa, tempfile.TemporaryDirectory(prefix='poza-k3-b-') as wb:
        flat, V, _F = chitat(pokrashen, wa)
        _, V_in, _ = chitat(forma_pod_kameru, wb)
        A, nevyazka = sovmestit_osi(V, V_in)
        if nevyazka > _pr()['poza_nevyazka_max']:
            return {'ok': False, 'nevyazka': round(nevyazka, 4), 'prichina': f'оси покрашенной сетки не совмещены с формой на входе (невязка {nevyazka:.4f})'}
        M = R.T @ A                                       # покрашенная → оси входа → обратный доворот
        tochki, W = None, V @ M.T
        k = poza.get('perekos')
        if k:                                             # растяжка под камеру кадра снимается в осях входа, потом доворот
            sdvig = (V_in.min(0) + V_in.max(0)) / 2 - ((V.min(0) + V.max(0)) / 2) @ A.T
            def tochki(X):
                return bez_perspektivy(X @ R.T + sdvig, k) @ R
            W = tochki(W)
        tmp = vyhod + '.tmp.glb'
        P.bake(flat, tmp, M, _na_pol(W), tochki=tochki)
        os.replace(tmp, vyhod)
    return {'ok': True, 'nevyazka': round(nevyazka, 4), 'az': poza['az'], 'el': poza['el'], 'iou': poza['iou']}


def poza_foto(forma: str, rgba: str) -> dict:
    """Поза камеры к фото БЕЗ записи файлов: те же поля, что у `pod_kameru` (az, el, iou, iou_rovno, porog, godna) + `istochnik`: 'silhuet'."""
    foto = maska_foto(rgba)
    with tempfile.TemporaryDirectory(prefix='poza-f-') as work:
        _flat, V, F = chitat(forma, work)
        rovno = iou_speredi(V, F, foto)
        _iou, az, el, verdikt = _kamera(*_kopiya_poiska(V, F), foto)
    return {'az': az, 'el': el, 'iou_rovno': round(rovno, 4), 'istochnik': 'silhuet', **verdikt}


def peremerit(forma: str, rgba: str) -> str | None:
    """Кэш формы, померенный по старой мерке (нет полей камеры, другой список углов или другая `MERKA`): вердикт ворот пересчитывается на той же форме, без новой
    формы и покраски. → чем вердикт сменился (тогда кэш не трогаем), иначе None, и поза.json дописывается, чтобы не считать второй раз. Записанные `az/el/iou`
    не переписываются никогда: по ним `v_komnatu` разворачивает уже покрашенную модель; камера по новой мерке — в `peremerena`."""
    put = forma + '.poza.json'
    with open(put, encoding='utf-8') as f:
        poza = json.load(f)
    if poza.get('merka') == MERKA and 'fov_kadra' in poza and 'iou_bez_perspektivy' in poza and poza.get('fov_spisok') == _pr()['poza_fov_kadra']:
        return None
    novaya = poza_foto(forma, rgba)
    bylo = poza['iou'] >= _pr()['poza_iou_min'] and not poza.get('kamera_ne_ocenena')
    if novaya['godna'] != bylo:
        slovo = {True: 'годна', False: 'не годна'}
        return f'было «{slovo[bylo]}» (IoU {poza["iou"] * 100:.1f} %), по новой «{slovo[novaya["godna"]]}» (IoU {novaya["iou"] * 100:.1f} %, угол {novaya["fov_kadra"]})'
    poza.setdefault('fov_kadra', _pr()['poza_fov_uzla'])               # форма в кэше поставлена под этот угол
    poza.setdefault('iou_bez_perspektivy', poza['iou'])
    poza.update(fov_spisok=list(_pr()['poza_fov_kadra']), merka=MERKA,
                peremerena={'iou': novaya['iou'], 'fov_kadra': novaya['fov_kadra'], 'az': novaya.get('az'), 'el': novaya.get('el'),
                             **{k: novaya[k] for k in ('zerkalo', 'zerkalo_ugly') if k in novaya}})
    with open(put, 'w', encoding='utf-8') as f:
        json.dump(poza, f, ensure_ascii=False, indent=1)
    return None


def dopusk_kraya(rol: str) -> float:
    """Допуск края для мерки совмещения у роли товара (`poza_dopusk_kraya`: {роль: доля габарита}); роли нет в списке — 0 (мерка без допуска)."""
    return float((_pr().get('poza_dopusk_kraya') or {}).get((rol or '').strip().lower(), 0.0))


def iou_dopusk(forma: str, rgba: str, rol: str) -> float | None:
    """Совмещение с допуском края для тонкого каркаса (стул, кресло — паспорт типов, директор 21.12): та же поза, обе маски расширены на долю габарита.
    Считается по форме под камерой (`forma`, как её видит узел) один раз и дописывается в `forma.poza.json` (`iou_dopusk`, `dopusk_dolya`, `dopusk_rol`);
    `az/el/iou` не трогает — по ним уже покрашенная модель разворачивается в комнату. → IoU с допуском или None (роль без допуска, мерка и так прошла)."""
    dolya = dopusk_kraya(rol)
    put = forma + '.poza.json'
    with open(put, encoding='utf-8') as f:
        poza = json.load(f)
    if not dolya or poza['iou'] >= _pr()['poza_iou_min']:
        return None
    if poza.get('dopusk_dolya') == dolya and 'iou_dopusk' in poza:
        return poza['iou_dopusk']
    with tempfile.TemporaryDirectory(prefix='poza-d-') as work:
        _flat, V, F = chitat(forma, work)
        val = round(iou_s_dopuskom(maska_speredi(V, F), maska_foto(rgba), dolya), 4)
    poza.update(iou_dopusk=val, dopusk_dolya=dolya, dopusk_rol=(rol or '').strip().lower())
    with open(put, 'w', encoding='utf-8') as f:
        json.dump(poza, f, ensure_ascii=False, indent=1)
    return val


def pozy_vidov(nomer: str, views: list, vyrezka: str, row: dict, mv_papka: str, forma_glb: str = '', pravila: dict | None = None, zapusk=None) -> dict:
    """Несколько фото → позы между кадрами и вход mv. views — [{'view','path'}] (годные ракурсы шага put, первый — главный); vyrezka — вырезка главного кадра;
    row — строка товара (метка входа). Основной путь — VGGT по фото (кэш, heavy-slot), запасной — силуэт готовой формы `forma_glb`.
    → {'status': 'ok' | 'ne_poschitano', 'istochnik': 'vggt' | 'silhuet' | '', 'prichina', 'vidy': [{view, az, el, iou, vzyat}], 'vhod': путь | ''}. Не бросает исключений."""
    try:
        from tools.scout.konveyer import pozy as PZ
    except ImportError:
        import pozy as PZ
    return PZ.posty(nomer, views, vyrezka, row, mv_papka, pravila, forma_glb, zapusk)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--forma', required=True)
    ap.add_argument('--rgba', required=True)
    ap.add_argument('--vyhod', required=True)
    a = ap.parse_args(argv)
    r = pod_kameru(a.forma, a.rgba, a.vyhod)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r['godna'] else 2


if __name__ == '__main__':
    sys.exit(main())
