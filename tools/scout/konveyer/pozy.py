"""Позы камер для пути mv — САМИ, без ручного скрипта (T-20261212-pozy, слово владельца TG 5440/5446: «мульти включается сам, где ≥ 2 годных ракурса»).

Заменяет `solve.py` + `angles.py` из `T-20261211-vhod/skript` (вне репозитория, пути машины). Вызывается шагом `put` (`shag_put.py`), когда пригодных ракурсов ≥ 2,
а готового входа mv (`<mv_входы>/<товар>.rgba.png`) нет; результат — тот же файл входа и строка с меткой происхождения в `<mv_входы>/inputs.json`
(их и читают `shag_put`/`shag_gen`: вход mv = вырезка + zip видов + позы).

Порядок (решение директора 12.12, TG): позы — ПРЯМО ПО ФОТО товара, одиночную форму для этого не генерируем (платно, ×2):
  1. VGGT (процессор, heavy-slot `--min-gb 4`, веса вне репозитория — `rules/pozy.json: vggt_dir`) → повороты кадров и облако точек предмета (глубина кадров под маской);
  2. проверка согласия: облако, сведённое по ВСЕМ кадрам, проектируется камерой каждого кадра, силуэт сравнивается с маской его фото (IoU ≥ `iou_min`,
     тот же счёт, что у `solve.py`); кадр, не сошедшийся с остальными, отбрасывается; взятых кадров < 2 → VGGT «не прошёл»;
  3. ЗАПАСНОЙ путь — только если VGGT не прошёл и у товара уже есть готовая форма (`forma_glb`): силуэт готовой модели (поиск азимута/высоты по IoU, как `solve.py`).
Не сошлось ни тем, ни другим — `ne_poschitano` с причиной: вход mv не создаётся (форму по одному фото вместо mv шаг `put` не подставляет — ворота ракурсов).
Числа и пороги — в `rules/pozy.json`, не в коде. Тяжёлое (VGGT) — отдельным процессом через heavy-slot; импорт этого модуля torch не тянет.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

from . import pozy_geom as G

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
REPO = os.path.abspath(os.path.join(SCOUT, '..', '..'))
RULES = os.path.join(SCOUT, 'rules', 'pozy.json')
HEAVY = os.path.join(REPO, 'tools', 'ops', 'heavy-slot.sh')
RUNNER = os.path.join(HERE, 'pozy_vggt.py')


def pravila(path: str | None = None) -> dict:
    with open(path or os.environ.get('POZY_RULES') or RULES, encoding='utf-8') as f:
        r = json.load(f)
    for k in ('vggt_dir', 'python'):
        if r.get(k):
            r[k] = os.path.expanduser(r[k])
    return r


def kesh_put(paths: list, r: dict) -> str:
    """Файл кэша ответа VGGT для набора кадров ('' — кэш выключен: нет `kesh_dir` в правилах)."""
    if not r.get('kesh_dir'):
        return ''
    h = hashlib.sha256(('|'.join(G.sha(open(p, 'rb').read()) for p in paths) + '|' + os.path.basename(os.path.realpath(r['vggt_dir']))).encode()).hexdigest()[:24]
    return os.path.join(os.path.expanduser(r['kesh_dir']), h + '.npz')


def zapusk_vggt(paths: list, r: dict) -> dict:
    """VGGT отдельным процессом через heavy-slot (очередь по памяти/ядрам). Возвращает словарь numpy-массивов (R, fov, pts, conf, kv)."""
    if not os.path.isdir(os.path.join(r['vggt_dir'], 'code', 'vggt')):
        raise RuntimeError(f'нет весов/кода VGGT: {r["vggt_dir"]} (правила pozy.json: vggt_dir)')
    kesh = kesh_put(paths, r)                   # тот же набор кадров — тот же ответ VGGT: повтор шага и подбор порогов не гонят 5 минут процессора заново
    if kesh:
        if os.path.isfile(kesh):
            with np.load(kesh) as z:
                return {k: z[k] for k in z.files}
    with tempfile.TemporaryDirectory(prefix='pozy-') as tmp:
        spec, out = os.path.join(tmp, 'vhod.json'), os.path.join(tmp, 'vyhod.npz')
        with open(spec, 'w', encoding='utf-8') as f:
            json.dump({'paths': paths, 'vggt_dir': r['vggt_dir'], 'cores': r['yadra']}, f)
        cmd = ['bash', HEAVY, 'pozy-vggt', '--min-gb', str(r['heavy_gb']), '--cores', str(r['yadra']), '--long', '--timeout', str(r['taim_s']), '--',
               r.get('python') or sys.executable, RUNNER, spec, out]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=r['taim_s'] + 600)
        if p.returncode != 0 or not os.path.isfile(out):
            raise RuntimeError(f'VGGT rc={p.returncode}: {(p.stderr or p.stdout)[-200:].strip()}')
        if kesh:
            os.makedirs(os.path.dirname(kesh), exist_ok=True)
            shutil.copyfile(out, kesh + '.tmp')
            os.replace(kesh + '.tmp', kesh)
        with np.load(out) as z:
            return {k: z[k] for k in z.files}


def oblako_vggt(vg: dict, r: dict) -> np.ndarray:
    """Облако точек предмета из глубины всех кадров: пиксели под маской (без каймы), уверенность выше квантиля; в мир входа mv."""
    rng = np.random.default_rng(0)
    take = []
    for i in range(len(vg['R'])):
        m = vg['kv'][i]
        for _ in range(int(r['kraj_px'])):
            m = G._morph(m.astype(np.uint8), np.minimum, 1).astype(bool)
        if not m.any():
            continue
        c = vg['conf'][i]
        ok = m & (c >= np.quantile(c[m], r['conf_kvantil']))
        take.append(vg['pts'][i][ok])
    if not take:
        raise ValueError('под масками нет точек: облако предмета пустое')
    pts = np.concatenate(take)
    pts = pts[np.isfinite(pts).all(1)]
    if len(pts) > r['tochek_max']:
        pts = pts[rng.permutation(len(pts))[:int(r['tochek_max'])]]
    return G.normalize_cloud(pts)


def _proverit(names: list, fotos: dict, vg: dict, r: dict, idx: list) -> dict:
    """Позы и проверка по маскам для подмножества кадров `idx` (кадр 0 — всегда первый: от него считаются позы). → {'poses','pts','d','fov','vidy'}"""
    sub = {k: vg[k][idx] for k in ('R', 'fov', 'pts', 'conf', 'kv')}
    nm = [names[i] for i in idx]
    pts = oblako_vggt(sub, r)
    poses = {n: G.rel_pose(sub['R'][0], sub['R'][j]) for j, n in enumerate(nm)}
    best = None
    for fov in [float(sub['fov'][0]), *r['fov_probnye']]:             # перспективу камеры орбиты подбираем (как solve.py): fov нейросети для облака сведённых кадров часто не лучший
        d = G.d_from_fov(fov)
        ious = {n: G.iou(fotos[n]['mask'], G.silhouette(pts, poses[n], d, int(r['zakr']))) for n in nm}
        mean = float(np.mean(list(ious.values())))
        if best is None or mean > best[0]:
            best = (mean, d, fov, ious)
    _, d, fov, ious = best
    vidy = []
    for n in nm:
        az, el = G.az_el(poses[n])
        vidy.append({'view': n, 'iou': round(ious[n], 3), 'az': round(az), 'el': round(el), 'vzyat': ious[n] >= r['iou_min']})
    return {'poses': poses, 'pts': pts, 'd': d, 'fov': round(fov), 'vidy': vidy}


def provesti_vggt(names: list, fotos: dict, vg: dict, r: dict) -> dict:
    """Позы по VGGT + проверка согласия по маскам. Все кадры вместе не сошлись (меньше двух годных) — ПОДБОР: кадр 0 + каждый другой, потом добавляем кадры, пока все остаются годными
    (один плохой кадр портил облако всем). → {'poses', 'pts', 'd', 'fov', 'vidy': [...]}; выброшенные подбором кадры — в vidy с `vybroshen`."""
    vse = list(range(len(names)))
    res = _proverit(names, fotos, vg, r, vse)
    if len(names) <= 2 or sum(v['vzyat'] for v in res['vidy']) >= 2:
        return res
    luchshij = None
    for j in vse[1:]:
        if not all(v['vzyat'] for v in _proverit(names, fotos, vg, r, [0, j])['vidy']):
            continue
        cur = [0, j]
        for m in vse[1:]:
            if m not in cur and all(v['vzyat'] for v in _proverit(names, fotos, vg, r, cur + [m])['vidy']):
                cur.append(m)
        if luchshij is None or len(cur) > len(luchshij):
            luchshij = cur
    if luchshij is None:
        return res
    res2 = _proverit(names, fotos, vg, r, luchshij)
    for i in vse:
        if i not in luchshij:
            res2['vidy'].append({'view': names[i], 'iou': 0.0, 'az': 0, 'el': 0, 'vzyat': False, 'vybroshen': True, 'prichina': 'выброшен подбором: с остальными кадрами в одно облако не сходится'})
    res2['podbor'] = [names[i] for i in luchshij]
    return res2


def vzyat_vidy(vidy: list, poses: dict, r: dict) -> list:
    """Годные кадры: прошли IoU, не дублируют уже взятый угол (< `min_ugol` градусов), не больше `max_vidov`; порядок как в карточке."""
    got = []
    for v in vidy:
        if not v['vzyat']:
            if v.get('vybroshen'):
                continue
            v['prichina'] = f'IoU {v["iou"]:.2f} < {r["iou_min"]}'
            continue
        if any(G.angle_between(poses[v['view']], poses[n]) < r['min_ugol'] for n in got):
            v['vzyat'], v['prichina'] = False, f'угол ближе {r["min_ugol"]}° к уже взятому'
            continue
        if len(got) >= int(r['max_vidov']):
            v['vzyat'], v['prichina'] = False, f'больше {r["max_vidov"]} видов во вход не берём'
            continue
        got.append(v['view'])
    return got


def etalon(forma_glb: str, r: dict) -> np.ndarray:
    """Облако готовой формы (glb) → мир входа mv. trimesh — только здесь (запасной путь)."""
    import trimesh
    mesh = list(trimesh.load(forma_glb).geometry.values())[0]
    pts, _ = trimesh.sample.sample_surface(mesh, int(r['tochek_max']), seed=0)
    pts = np.stack([pts[:, 0], -pts[:, 2], pts[:, 1]], 1)                  # glb (Y вверх, перёд +Z) → мир Z вверх, перёд −Y
    lo, hi = pts.min(0), pts.max(0)
    return ((pts - (lo + hi) / 2) * (0.95 / (hi - lo).max())).astype(np.float32)


def poisk_silueta(pts: np.ndarray, mask: np.ndarray, d: float, tilt: float) -> tuple:
    """Азимут/высота кадра по IoU силуэта эталона (грубо 6°, затем 2°) — как `search` в solve.py, без цветовой добавки."""
    sub = pts[np.random.default_rng(0).permutation(len(pts))[:60000]]            # порядок точек облака не обязан быть случайным
    got = sorted(((G.iou(mask, G.silhouette(sub, G.cam(az, el, tilt), d)), az, el) for az in range(-180, 180, 6) for el in range(-6, 43, 6)), reverse=True)
    fine = {}
    for _, az0, el0 in [g for g in got if g[0] >= got[0][0] - 0.04][:12]:
        for az in range(az0 - 4, az0 + 5, 2):
            for el in range(el0 - 4, el0 + 5, 2):
                if (az, el) not in fine:
                    fine[(az, el)] = G.iou(mask, G.silhouette(pts, G.cam(az, el, tilt), d))
    az, el = max(fine, key=fine.get)
    return az, el, fine[(az, el)]


def provesti_silyuetom(names: list, fotos: dict, forma_glb: str, r: dict) -> dict:
    """ЗАПАСНОЙ путь: позы по силуэту готовой формы (VGGT не прошёл, а одиночная модель уже есть)."""
    pts = etalon(forma_glb, r)
    tilt = float(r['tilt_umolch'])
    n0 = names[0]
    fov0 = max((poisk_silueta(pts, fotos[n0]['mask'], G.d_from_fov(f), tilt)[2], f) for f in r['fov_probnye'])[1]
    d = G.d_from_fov(fov0)
    poses, vidy = {}, []
    for n in names:
        az, el, v = poisk_silueta(pts, fotos[n]['mask'], d, tilt)
        poses[n] = G.cam(az, el, tilt)
        vidy.append({'view': n, 'iou': round(v, 3), 'az': az, 'el': el, 'vzyat': v >= r['iou_min']})
    return {'poses': poses, 'pts': pts, 'd': d, 'vidy': vidy}


def zapisat_vhod(k: str, nomer: str, cut_path: str, row: dict, order: list, res: dict, fotos: dict, mv_papka: str) -> str:
    """Собирает файл входа mv и пишет строку с меткой происхождения (`inputs.json` папки mv_vhody) — то, что читают `shag_put`/`shag_gen`."""
    with open(cut_path, 'rb') as f:
        cut = f.read()
    data, _ = G.sobrat_vhod(cut, order, res['poses'], fotos, res['pts'], res['d'], os.path.join(mv_papka, 'set', k))
    dst = os.path.join(mv_papka, k + '.rgba.png')
    tmp = dst + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, dst)
    ij = os.path.join(mv_papka, 'inputs.json')
    try:
        with open(ij, encoding='utf-8') as f:
            allrows = json.load(f)
    except (OSError, ValueError):
        allrows = {}
    allrows[nomer] = {**row, 'input_png_sha256': G.sha(data)}
    with open(ij + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(allrows, f, ensure_ascii=False, indent=1)
    os.replace(ij + '.tmp', ij)
    return dst


def posty(nomer: str, views: list, cut_path: str, row: dict, mv_papka: str, r: dict | None = None, forma_glb: str = '', zapusk=None) -> dict:
    """Считает позы и кладёт вход mv. views — [{'view','path'}] (годные ракурсы шага put, первый — главный).
    → {'status': 'ok' | 'ne_poschitano', 'istochnik': 'vggt'|'silhuet'|'', 'prichina', 'vidy': [...], 'vhod': путь | ''}. Не бросает исключений наружу."""
    r = r or pravila()
    k = nomer.replace(':', '_')
    otvet = {'status': 'ne_poschitano', 'istochnik': '', 'prichina': '', 'vidy': [], 'vhod': ''}
    if len(views) < 2:
        otvet['prichina'] = f'годных ракурсов {len(views)} < 2: позы не нужны'
        return otvet
    names, why = [v['view'] for v in views], []
    try:
        fotos = {v['view']: G.photo(v['path']) for v in views}
    except (OSError, ValueError) as e:
        otvet['prichina'] = f'кадры не читаются: {type(e).__name__}: {str(e)[:120]}'
        return otvet
    res = None
    try:
        vg = (zapusk or zapusk_vggt)([v['path'] for v in views], r)
        res = provesti_vggt(names, fotos, vg, r)
        got = vzyat_vidy(res['vidy'], res['poses'], r)
        if len(got) >= 2:
            otvet['istochnik'] = 'vggt'
        else:
            why.append(f'VGGT: годных кадров {len(got)} (' + '; '.join(f'{v["view"]} IoU {v["iou"]}' for v in res['vidy']) + ')')
            res = None
    except Exception as e:                      # сбой счёта — не падение шага: запасной путь или «не посчитано» с причиной
        why.append(f'VGGT не отработал: {type(e).__name__}: {str(e)[:160]}')
        res = None
    if res is None and forma_glb and os.path.isfile(forma_glb):
        try:
            res = provesti_silyuetom(names, fotos, forma_glb, r)
            got = vzyat_vidy(res['vidy'], res['poses'], r)
            if len(got) >= 2:
                otvet['istochnik'] = 'silhuet'
            else:
                why.append(f'силуэт готовой формы: годных кадров {len(got)}')
                res = None
        except Exception as e:
            why.append(f'силуэт формы не отработал: {type(e).__name__}: {str(e)[:160]}')
            res = None
    elif res is None:
        why.append('готовой формы для запасного пути нет')
    if res is None:
        otvet['prichina'] = 'позы не посчитаны: ' + '; '.join(why)
        return otvet
    otvet['vidy'] = res['vidy']
    order = [n for n in names if n in got]
    try:
        otvet['vhod'] = zapisat_vhod(k, nomer, cut_path, row, order, res, fotos, mv_papka)
    except Exception as e:
        otvet['prichina'] = f'вход mv не записан: {type(e).__name__}: {str(e)[:160]}'
        otvet['istochnik'] = ''
        return otvet
    otvet.update(status='ok', prichina=f'позы по {"фото (VGGT)" if otvet["istochnik"] == "vggt" else "силуэту готовой формы"}: взято {len(order)} из {len(names)} ({", ".join(order)})'
                 + ('' if not why else '; ' + '; '.join(why)))
    return otvet
