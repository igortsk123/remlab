"""Z167 ночь 27→28.12: модуль материалов 67 — контракт частей/материалов, manifest, QA и экспорт AVIF с картами. ВЫКЛЮЧЕН по умолчанию.

Задание владельца («Автоматическое восстановление материалов мебели», `T-20261227-noch67/zadanie-vladelca-materialy.md` §2, §8) и сводный план Astra (`plan-svodnyj-astra.md`).
Решает четыре вещи, чтобы a1/a2/a6 работали на ОДНОЙ разметке, а результат нельзя было принять молча:
  • `vklyuchen(nastroiki)` — один флаг `materialy_modul`; нет ключа или не `True` → модуль не работает, форма и исходная покраска не затронуты (никто в конвейере его сам не зовёт);
  • `proverit_kontrakt` — разметка граней: каждая размеченная грань принадлежит части, каждая часть — ровно одному материалу, номера граней относятся к ОДНОЙ сетке (число граней и sha GLB);
  • `sobrat_manifest` / `proverit_manifest` — material_manifest.json: источники, группы, способ выбора, альтернативы, масштаб, поворот, параметры, версии, причина отката; оригинал не перезаписывается;
  • `qa_glb` — qa.json: pass/review/fail по файлу кандидата (размер ≤ 5 000 000 байт, оригинал не изменён, расширения объявлены, картинки открываются, карты данных не в AVIF/WebP);
  • `eksport_avif` — цветовые карты (альбедо, sheenColor…) в AVIF, normal/MR остаются PNG (glb_teksturi.s_kartinkoj, § 9 плана ночи).
Зависимости: numpy (разметка), PIL (проверка картинок), glb_teksturi. Без ID товаров и без чисел качества кодека — их задаёт вызывающий.
"""
from __future__ import annotations

import hashlib
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import glb_teksturi as GT  # noqa: E402
import mesh_c_glb as MG  # noqa: E402

FLAG = 'materialy_modul'
LIMIT_GLB = 5_000_000                       # задание владельца §8: стартовый предел, пока проект не задал другой
DOLYA_NERAZMECHENO_REVIEW = 0.05            # больше — предупреждение (часть граней без части)
DOLYA_NERAZMECHENO_FAIL = 0.30              # больше — разметка негодна
DOLYA_ODNOGO_KLASSA = 0.95                  # часть должна почти целиком иметь один класс a2 (cls)
DOPUSK_MASSHTABA = 0.03                     # длинная сторона после упаковки/доворота: квантование и упрощение ≤0,5 %, доворот ровняет на градусы — 3 % с запасом
POLYA_GRUPPY = ('material_id', 'part_ids', 'istochnik', 'sposob', 'alternativy', 'masshtab', 'povorot', 'parametry', 'prichina_otkata')


def vklyuchen(nastroiki: dict | None) -> bool:
    """Только явное `True` включает модуль (строка «false», 1, пустой словарь — выключено)."""
    return (nastroiki or {}).get(FLAG) is True


def sha256_baytov(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_fajla(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for kusok in iter(lambda: f.read(1 << 20), b''):
            h.update(kusok)
    return h.hexdigest()


def _celoe(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


# ───────────────────────────── контракт разметки ─────────────────────────────
def proverit_kontrakt(gruppy: list[dict], part, n_granej_setki: int | None = None, klass=None, glb_sha: str | None = None, glb_sha_ozhid: str | None = None) -> tuple[list[str], list[str]]:
    """Разметка граней против списка групп. `gruppy` — [{material_id, part_ids:[…]}…]; `part` — номер части на КАЖДУЮ грань (0 = не размечена);
    `klass` — необязательный класс a2 на грань (0 = неизвестно). Возвращает (ошибки, предупреждения); пустые ошибки — контракт выполнен."""
    import numpy as np
    err, warn = [], []
    part = np.asarray(part)
    if part.ndim != 1 or part.size == 0:
        return ['part: ждали непустой одномерный массив (номер части на каждую грань)'], warn
    if n_granej_setki is not None and part.size != n_granej_setki:
        err.append(f'граней в разметке {part.size}, в сетке {n_granej_setki}: номера граней относятся к другой сетке')
    if glb_sha and glb_sha_ozhid and glb_sha != glb_sha_ozhid:
        err.append('sha GLB не совпал с тем, на котором размечали: сетка изменилась после разметки (после remesh/decimate метки переносить и проверять заново)')
    material_po_chasti: dict[int, str] = {}
    vidennye = set()
    for g in gruppy or []:
        mid, pids = g.get('material_id'), g.get('part_ids', g.get('part_id'))          # a2 пишет part_id, задание владельца — part_ids
        if not isinstance(mid, str) or not mid:
            err.append(f'группа без material_id: {g!r:.80}')
            continue
        if mid in vidennye:
            err.append(f'material_id «{mid}» повторяется — одна обивка = ОДНА группа с несколькими part_id')
        vidennye.add(mid)
        if not isinstance(pids, list) or not pids or not all(_celoe(p) and p > 0 for p in pids):
            err.append(f'«{mid}»: part_ids — непустой список целых > 0 (0 — «не размечено»)')
            continue
        for p in pids:
            if p in material_po_chasti and material_po_chasti[p] != mid:
                err.append(f'часть {p} в двух материалах: «{material_po_chasti[p]}» и «{mid}»')
            material_po_chasti[p] = mid
    est = {int(p): int((part == p).sum()) for p in np.unique(part) if p != 0}
    for p, n in sorted(est.items()):
        if p not in material_po_chasti:
            err.append(f'часть {p} ({n} граней) без материала')
    for p in sorted(material_po_chasti):
        if p not in est:
            err.append(f'часть {p} («{material_po_chasti[p]}») указана в группах, но ни одной грани с ней нет')
    ne_razmecheno = float((part == 0).sum()) / part.size
    if ne_razmecheno > DOLYA_NERAZMECHENO_FAIL:
        err.append(f'не размечено {ne_razmecheno:.0%} граней (предел {DOLYA_NERAZMECHENO_FAIL:.0%})')
    elif ne_razmecheno > DOLYA_NERAZMECHENO_REVIEW:
        warn.append(f'не размечено {ne_razmecheno:.0%} граней — исходная покраска остаётся на них, review')
    if klass is not None:
        klass = np.asarray(klass)
        if klass.shape != part.shape:
            err.append('klass и part разной длины')
        else:
            for p, n in sorted(est.items()):
                v = klass[part == p]
                top = int(np.bincount(v.astype(np.int64) - int(v.min())).max()) / n
                if top < DOLYA_ODNOGO_KLASSA:
                    warn.append(f'часть {p}: {top:.0%} граней одного класса (< {DOLYA_ODNOGO_KLASSA:.0%}) — несколько материалов внутри части, разделить или review')
    return err, warn


# ───────────────────────────── manifest ─────────────────────────────
def sobrat_manifest(original: dict, kandidat: dict, setka: dict, gruppy: list[dict], versii: dict | None = None, parametry: dict | None = None) -> dict:
    """material_manifest.json. `original`/`kandidat` — {path, sha256, bytes}; `setka` — {n_faces, glb_sha256}; `gruppy` — как в контракте + поля POLYA_GRUPPY
    (нет поля — кладём None, а `proverit_manifest` скажет, чего не хватает). Оригинал не перезаписывается: пути должны различаться."""
    out_g = []
    for g in gruppy:
        r = {k: g.get(k) for k in POLYA_GRUPPY}
        r['alternativy'] = g.get('alternativy') if g.get('alternativy') is not None else []
        r.update({k: v for k, v in g.items() if k not in r})
        out_g.append(r)
    return {'original': dict(original), 'kandidat': dict(kandidat), 'setka': dict(setka), 'gruppy': out_g, 'versii': dict(versii or {}), 'parametry': dict(parametry or {})}


def proverit_manifest(m: dict) -> list[str]:
    err = []
    o, k = m.get('original') or {}, m.get('kandidat') or {}
    for nm, d in (('original', o), ('kandidat', k)):
        for f in ('path', 'sha256', 'bytes'):
            if not d.get(f):
                err.append(f'{nm}.{f} не заполнено')
    if o.get('path') and o.get('path') == k.get('path'):
        err.append('кандидат записан поверх оригинала (один путь) — оригинал не перезаписываем')
    if o.get('sha256') and o.get('sha256') == k.get('sha256'):
        err.append('sha кандидата равен sha оригинала: изменений нет (или записан оригинал)')
    s = m.get('setka') or {}
    if not _celoe(s.get('n_faces')) or not s.get('glb_sha256'):
        err.append('setka: нужны n_faces и glb_sha256 — номера граней действуют только на этой сетке')
    if not m.get('gruppy'):
        err.append('нет ни одной группы')
    for g in m.get('gruppy') or []:
        mid = g.get('material_id') or '?'
        for f in POLYA_GRUPPY:
            if g.get(f) is None and f not in ('prichina_otkata', 'alternativy'):
                err.append(f'группа «{mid}»: нет поля {f}')
        if g.get('prichina_otkata') is not None and not str(g['prichina_otkata']).strip():
            err.append(f'группа «{mid}»: prichina_otkata пустая строка — None или причина')
    return err


# ───────────────────────────── QA ─────────────────────────────
def qa_glb(kandidat: bytes, original_sha_ozhid: str | None = None, original_bajty: bytes | None = None, limit: int = LIMIT_GLB,
           vremya_sek: dict | None = None, vram_mb: float | None = None, stoimost: float | None = None,
           original_sha_posle: str | None = None, sha_kandidata_ozhid: str | None = None, masshtab_ozhid: float | None = None, dopusk_masshtaba: float = DOPUSK_MASSHTABA) -> dict:
    """qa.json кандидата: `status` fail > review > pass; `proverki` — [{imya, status, tekst}]. Оригинал (если передан) — его sha против ожидаемого
    (`original_bajty` — сами байты, или `original_sha_posle` — sha, посчитанный вызывающим после работы: оригинал в память не тянем).
    `sha_kandidata_ozhid` — sha файла, как его записал шаг: другой sha у файла на диске = подмена/порча после записи (fail).
    `masshtab_ozhid` — длинная сторона модели в метрах (вход упаковки): у кандидата она должна совпасть в `dopusk_masshtaba`; не измерить (нет min/max) — review, не pass (урок 923).
    В ответе всегда `sha256` и `masshtab_dlinnaya_m` кандидата."""
    pr: list[dict] = []

    def add(imya, status, tekst):
        pr.append({'imya': imya, 'status': status, 'tekst': tekst})

    if original_sha_ozhid and (original_bajty is not None or original_sha_posle):
        ok = (sha256_baytov(original_bajty) if original_bajty is not None else original_sha_posle) == original_sha_ozhid
        add('original_ne_izmenen', 'pass' if ok else 'fail', 'sha оригинала совпал' if ok else 'sha оригинала НЕ совпал: оригинал перезаписан или подменён')
    add('razmer', 'pass' if len(kandidat) <= limit else 'fail', f'{len(kandidat)} байт, предел {limit}')
    sha_k = sha256_baytov(kandidat)
    if sha_kandidata_ozhid:
        add('hash_finalnoj', 'pass' if sha_k == sha_kandidata_ozhid else 'fail',
            f'sha256 файла {sha_k[:12]}… совпал с записанным шагом' if sha_k == sha_kandidata_ozhid else f'sha256 файла {sha_k[:12]}… ≠ записанного {sha_kandidata_ozhid[:12]}…: файл изменён после записи')
    try:
        js, binb = GT.razobrat(kandidat)
    except Exception as e:  # noqa: BLE001 — любая порча контейнера = fail, не падение QA
        add('glb_chitaetsya', 'fail', f'GLB не разбирается: {e}')
        return {**_itog(pr, len(kandidat), [], vremya_sek, vram_mb, stoimost), 'sha256': sha_k, 'masshtab_dlinnaya_m': None}
    add('glb_chitaetsya', 'pass', 'контейнер разобран')
    dlinnaya = None
    try:
        gab, istochnik = _gabarit(js, binb)
        dlinnaya = round(max(gab), 4) if gab else None
    except Exception:  # noqa: BLE001 — не измерили: ниже review, не падение
        gab, istochnik = None, None
    if masshtab_ozhid:
        if not dlinnaya:
            add('masshtab', 'review', 'масштаб не измерен: у позиций нет min/max или нет геометрии')
        else:
            d = abs(dlinnaya - masshtab_ozhid) / masshtab_ozhid
            add('masshtab', 'pass' if d <= dopusk_masshtaba else 'fail',
                f'длинная сторона {dlinnaya} м ({"по вершинам" if istochnik == "vershiny" else "по заявленным min/max: вершины не прочитать"}), '
                f'ожидалась {round(masshtab_ozhid, 4)} м (расхождение {d:.1%}, допуск {dopusk_masshtaba:.0%})')
    objav = set(js.get('extensionsUsed') or [])
    ispolzovano = _ispolzovannye_rasshireniya(js)
    net = sorted(ispolzovano - objav)
    add('rasshireniya_obyavleny', 'fail' if net else 'pass', f'не объявлены в extensionsUsed: {", ".join(net)}' if net else 'все используемые расширения объявлены')
    tr = js.get('extensionsRequired') or []
    lishnie = sorted(set(tr) - objav)
    add('required_v_used', 'fail' if lishnie else 'pass', f'extensionsRequired без extensionsUsed: {", ".join(lishnie)}' if lishnie else 'required ⊆ used')
    tekstury = []
    for i, t in enumerate(js.get('textures') or []):
        src = GT.istochnik(t)
        imgs = js.get('images') or []
        rol = sorted(GT.roli_tekstury(js, i))
        rasshirenie = GT.rasshirenie_tekstury(t)
        raw = GT.bajty_kartinki(imgs[src], js, binb) if isinstance(src, int) and src < len(imgs) else None
        fmt = GT.format_po_bajtam(raw) if raw else None
        tekstury.append({'tekstura': i, 'roli': rol, 'format': fmt, 'rasshirenie': rasshirenie, 'bajty': len(raw) if raw else 0})
        if raw is None:
            add(f'tekstura_{i}_kartinka', 'fail', 'у текстуры нет картинки в файле (внешний файл или пустой source)')
            continue
        try:
            from PIL import Image
            Image.open(io.BytesIO(raw)).load()
            add(f'tekstura_{i}_kartinka', 'pass', f'{fmt}, {len(raw)} байт')
        except Exception as e:  # noqa: BLE001
            add(f'tekstura_{i}_kartinka', 'fail', f'картинка не открывается: {e}')
        nelinejnye = [r for r in rol if r not in GT.CVETOVYE_KARTY]                       # «не цветовая» = всё, чего нет в списке цветовых карт glb_teksturi (clearcoat, sheenRoughness… тоже)
        if fmt in ('avif', 'webp') and nelinejnye:
            add(f'tekstura_{i}_karta_dannyh', 'fail', f'карта данных ({", ".join(nelinejnye)}) в {fmt} с потерями — должна быть PNG')
        if fmt == 'jpeg' and nelinejnye:
            add(f'tekstura_{i}_karta_dannyh', 'review', f'карта данных ({", ".join(nelinejnye)}) в JPEG — проверить потери')
    return {**_itog(pr, len(kandidat), tekstury, vremya_sek, vram_mb, stoimost), 'sha256': sha_k, 'masshtab_dlinnaya_m': dlinnaya, 'masshtab_istochnik': istochnik}


def _gabarit(js: dict, binb: bytes | None) -> tuple:
    """([dx, dy, dz] м | None, источник): 'vershiny' — по самим вершинам (с матрицами узлов), 'zayavleno' — по заявленным min/max (вершины не прочитать:
    сжатие meshopt/draco, нет бинарной части), None — не измерено."""
    if binb is not None:
        g = MG.granicy_vershin(js, binb)
        if g is not None:
            return [float(x) for x in g[1] - g[0]], 'vershiny'
    gab = _po_zayavlennym(js)
    return gab, ('zayavleno' if gab else None)


def masshtab_glb(js: dict, binb: bytes | None = None) -> list | None:
    """Габарит сцены в метрах [dx, dy, dz]: по самим вершинам (есть бинарная часть `binb` и она читается), иначе по заявленным min/max позиций.
    Заявленные min/max после чистки геометрии бывают устаревшими (Неста №6, 28.12: 34,3 см вместо 23,5) — вершинам верим больше. None — не измерено."""
    return _gabarit(js, binb)[0]


def _po_zayavlennym(js: dict) -> list | None:
    """Габарит сцены в метрах [dx, dy, dz] по min/max позиций (accessor) с матрицами узлов: масштабы узлов и квантование gltfpack (KHR_mesh_quantization)
    учтены, декодировать меш не надо. Нет геометрии или у POSITION нет min/max (спецификация требует) — None («не измерено»)."""
    import numpy as np
    acc, meshes, nodes = js.get('accessors') or [], js.get('meshes') or [], js.get('nodes') or []
    scena = (js.get('scenes') or [{}])[js.get('scene', 0)] if js.get('scenes') else {}
    korni = scena.get('nodes')
    if korni is None:
        deti = {c for n in nodes for c in (n.get('children') or [])}
        korni = [i for i in range(len(nodes)) if i not in deti]
    tochki: list = []
    nesmerili = [False]
    NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}

    def matrica(n):
        if n.get('matrix'):
            return np.array(n['matrix'], float).reshape(4, 4).T
        t, q, s = n.get('translation', [0, 0, 0]), n.get('rotation', [0, 0, 0, 1]), n.get('scale', [1, 1, 1])
        x, y, z, w = q
        R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
        M = np.eye(4)
        M[:3, :3] = R * np.array(s)
        M[:3, 3] = t
        return M

    def hod(i, M, glub=0):
        if glub > 64 or not isinstance(i, int) or not 0 <= i < len(nodes):
            return
        n = nodes[i]
        M = M @ matrica(n)
        if isinstance(n.get('mesh'), int) and 0 <= n['mesh'] < len(meshes):
            for pr in meshes[n['mesh']].get('primitives') or []:
                ai = (pr.get('attributes') or {}).get('POSITION')
                a = acc[ai] if isinstance(ai, int) and 0 <= ai < len(acc) else None
                if not a or not a.get('min') or not a.get('max'):
                    nesmerili[0] = True
                    continue
                k = NORM.get(a.get('componentType')) if a.get('normalized') else 1.0
                lo, hi = np.array(a['min'][:3], float) / (k or 1.0), np.array(a['max'][:3], float) / (k or 1.0)
                for dx in (lo[0], hi[0]):
                    for dy in (lo[1], hi[1]):
                        for dz in (lo[2], hi[2]):
                            tochki.append((M @ np.array([dx, dy, dz, 1.0]))[:3])
        for c in n.get('children') or []:
            hod(c, M, glub + 1)
    for r in korni:
        hod(r, np.eye(4))
    if nesmerili[0] or not tochki:
        return None
    p = np.array(tochki)
    return [float(x) for x in (p.max(axis=0) - p.min(axis=0))]


def masshtab_fajla(put: str) -> float | None:
    """Длинная сторона габарита GLB-файла в метрах (None — не измерить): по самим вершинам, а сжатую копию — по заявленным min/max."""
    with open(put, 'rb') as f:
        dannye = f.read()
    if dannye[:4] != b'glTF':
        return None
    js, binb = GT.razobrat(dannye)
    gab = masshtab_glb(js, binb)
    return round(max(gab), 4) if gab else None


def _ispolzovannye_rasshireniya(js: dict) -> set:
    nashli = set()

    def hod(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == 'extensions' and isinstance(v, dict):
                    nashli.update(v.keys())
                hod(v)
        elif isinstance(node, list):
            for v in node:
                hod(v)
    for kl in ('materials', 'textures', 'meshes', 'nodes', 'bufferViews'):
        hod(js.get(kl) or [])
    return nashli


def _itog(pr, razmer, tekstury, vremya_sek, vram_mb, stoimost) -> dict:
    sts = {p['status'] for p in pr}
    status = 'fail' if 'fail' in sts else 'review' if 'review' in sts else 'pass'
    return {'status': status, 'proverki': pr, 'razmer_bajt': razmer, 'tekstury': tekstury,
            'vremya_sek': vremya_sek or {}, 'vram_mb': vram_mb, 'stoimost': stoimost}


# ───────────────────────────── экспорт AVIF ─────────────────────────────
def eksport_avif(glb: bytes, karty: dict, limit: int = LIMIT_GLB) -> bytes:
    """`karty` — {индекс текстуры: байты AVIF}. Только цветовые карты (иначе ValueError из s_kartinkoj); normal/MR остаются как есть.
    Результат больше `limit` — ValueError (сначала убирать дубли и лишние карты, задание §8), файл не отдаём."""
    out = glb
    for tekstura in sorted(karty):
        out = GT.s_kartinkoj(out, karty[tekstura], GT.AVIF, tekstura=tekstura)
    if len(out) > limit:
        raise ValueError(f'GLB {len(out)} байт > предела {limit}: убрать дубли и лишние карты')
    return out
