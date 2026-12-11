"""Шаг `gen` — генерация формы и цвета одним воркфлоу ComfyUI на Salad (P0-2/P0-4, `konveyer-noch-razbivka.md` § 1–2).

Это тонкая обвязка над боевыми драйверами, а не новый драйвер:
  • одно фото  → `salad/trellis/trellis_trial.py` по шаблону владельца (`--model pixal3d-tex`, форма и цвет одним заданием, `PIXTEX_SHAPE_FROM=comfy`);
  • несколько  → драйвер mv (`kontekst.dop["mv_skript"]`: `build_mv` с повтором опроса и воротами p6; в репозитории его пока нет — нет пути = `ne_provereno`,
    по одному фото вместо mv форму НЕ подставляем), выход разворачивается на 180° вокруг вертикали (`turn_mv`: выход mv смотрит назад).
Путь выбирает не этот шаг, а `put`: сколько видов реально лежит в файле входа `rgba` (`views_gate.job_photos`) — столько и берём. Ворота внутри драйверов — вторая линия.

Договор: вход — только `rgba`; пишет `glb_syroy`; поле паспорта `gen` {graf_sha, vesa, vetka, seed, kamera, gpu, zapros_sha}. Деньги — из сводок группы (`cost_usd_est`).
Группа гасится ВСЕГДА (`--stop-only`, до 3 попыток) — после любого выхода драйвера, в т. ч. при исключении. Сбой сети, отказ машины, нет сводки — `ne_provereno` с причиной
(это не брак модели, P0-8), но потраченное записывается. Повтор и второе зерно решает не шаг, а `povtor.py`.

`kontekst.dop`: `vyrezki` (папка с inputs.json — строка товара копируется во вход драйвера), `gen_tex_align` ('fit' по умолчанию, 'fit+d1' — другое зерно формы),
`gen_potolok` (долл. на задание, по умолчанию 1.0), `gen_image` (образ), `mv_skript`, `zapusk` (функция (cmd, log, env, cwd) → rc; по умолчанию subprocess; в тестах — подставная),
`gen_python` (интерпретатор драйвера).
"""
import glob
import json
import os
import shutil
import struct
import subprocess
import sys
import time

import numpy as np

from . import kontrakt as K

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
TRELLIS_DIR = os.path.join(SCOUT, 'salad', 'trellis')
TRELLIS = os.path.join(TRELLIS_DIR, 'trellis_trial.py')
for _p in (SCOUT, TRELLIS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import views_gate as VG  # noqa: E402

IMAGE = 'ghcr.io/igortsk123/mesh-pixal3d-trial:pixal3d-bw'                          # образ шаблона владельца (T-20261211-vhod)
TEX = ['--model', 'pixal3d-tex', '--worker-env', 'PIXTEX_SHAPE_FROM=comfy', '--worker-env', 'PIXTEX_COMFY_QUANT=int8']
MV_ARGS = ['--model', 'pixal3d', '--card', 'RTX 5090 (32 GB)', '--decimation', '700000', '--texture', '4096']
SEED = 42
STOP_TRIES = 3


# ---------- мелкие GLB-помощники (без внешних библиотек) ----------

def _glb_bytes(positions, indices, normals=None) -> bytes:
    pos = np.asarray(positions, np.float32).reshape(-1, 3)
    idx = np.asarray(indices, np.uint16).reshape(-1)
    parts, views, accs, attrs = [], [], [], {}
    off = 0

    def add(buf: bytes, target: int):
        nonlocal off
        views.append({'buffer': 0, 'byteOffset': off, 'byteLength': len(buf), 'target': target})
        parts.append(buf + b'\0' * (-len(buf) % 4))
        off += len(parts[-1])
        return len(views) - 1
    vp = add(pos.tobytes(), 34962)
    accs.append({'bufferView': vp, 'componentType': 5126, 'count': len(pos), 'type': 'VEC3', 'min': pos.min(0).tolist(), 'max': pos.max(0).tolist()})
    attrs['POSITION'] = 0
    if normals is not None:
        nr = np.asarray(normals, np.float32).reshape(-1, 3)
        vn = add(nr.tobytes(), 34962)
        accs.append({'bufferView': vn, 'componentType': 5126, 'count': len(nr), 'type': 'VEC3'})
        attrs['NORMAL'] = len(accs) - 1
    vi = add(idx.tobytes(), 34963)
    accs.append({'bufferView': vi, 'componentType': 5123, 'count': len(idx), 'type': 'SCALAR'})
    js = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'mesh': 0}],
          'meshes': [{'primitives': [{'attributes': attrs, 'indices': len(accs) - 1}]}], 'accessors': accs, 'bufferViews': views, 'buffers': [{'byteLength': off}]}
    jb = json.dumps(js, separators=(',', ':')).encode()
    jb += b' ' * (-len(jb) % 4)
    binb = b''.join(parts)
    total = 12 + 8 + len(jb) + 8 + len(binb)
    return struct.pack('<III', 0x46546C67, 2, total) + struct.pack('<II', len(jb), 0x4E4F534A) + jb + struct.pack('<II', len(binb), 0x004E4942) + binb


def cube_glb(path: str) -> str:
    """Заглушка формы-куб: воркер comfy форму не читает, но драйвер требует файл в `--shape-dir`."""
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], np.float32)
    f = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    with open(path, 'wb') as fh:
        fh.write(_glb_bytes(v, f))
    return path


def turn_mv(src: str, dst: str) -> None:
    """Выход mv смотрит назад относительно шаблона: поворот на 180° вокруг вертикали (X и Z по POSITION/NORMAL/TANGENT × −1). Только сырой GLB без расширений
    (сжатый meshopt не трогаем: `ValueError` → шаг ответит ne_provereno)."""
    b = bytearray(open(src, 'rb').read())
    n = struct.unpack_from('<I', b, 12)[0]
    j = json.loads(bytes(b[20:20 + n]))
    start = 20 + n + 8
    if j.get('extensionsUsed') or not all(set(x) <= {'name', 'mesh'} for x in j['nodes']):
        raise ValueError(f'{src}: GLB с расширениями или трансформами узлов — развернуть нельзя')
    seen = set()
    for mesh in j['meshes']:
        for prim in mesh['primitives']:
            for name, i in prim['attributes'].items():
                if name not in ('POSITION', 'NORMAL', 'TANGENT') or i in seen:
                    continue
                seen.add(i)
                acc = j['accessors'][i]
                view = j['bufferViews'][acc['bufferView']]
                width = 4 if name == 'TANGENT' else 3
                if acc['componentType'] != 5126 or view.get('byteStride') not in (None, 4 * width):
                    raise ValueError(f'{src}: {name} не float32 без шага — развернуть нельзя')
                off = start + view.get('byteOffset', 0) + acc.get('byteOffset', 0)
                a = np.frombuffer(b, np.float32, acc['count'] * width, off).reshape(-1, width).copy()
                a[:, [0, 2]] *= -1
                b[off:off + a.nbytes] = a.tobytes()
    with open(dst, 'wb') as f:
        f.write(b)


# ---------- запуск драйвера ----------

def zapusk_po_umolchaniyu(cmd: list, log: str, env: dict | None = None, cwd: str | None = None) -> int:
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, 'ab') as f:
        return subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=cwd, env=env).returncode


def _suffix(k: str) -> str:
    return f'kv{time.strftime("%d%H%M")}p{os.getpid() % 1000}{k[-4:]}'


def komanda(put: str, dop: dict, stage: str, sku: str, out: str, suf: str, potolok: float, variant: str) -> tuple[list, list]:
    """→ (команда запуска, команда гашения той же группы). Гашение — тот же драйвер с теми же общими ключами (модель, образ, env), `--stop-only` и суффиксом группы."""
    py = dop.get('gen_python') or sys.executable
    obshchie = ['--image', dop.get('gen_image') or IMAGE]
    if put == 'mv':
        skript, model = dop.get('mv_skript'), MV_ARGS
        dop_klyuchi = ['--inputs', stage]
    else:
        skript, model = TRELLIS, TEX
        dop_klyuchi = ['--inputs', stage, '--shape-dir', os.path.join(stage, 'forma-c'), '--tex-align', variant]
    obshchie_vse = [*model, *obshchie] if put == 'odno' else [*obshchie, *model]
    start = [py, '-u', skript, *obshchie_vse, *dop_klyuchi, '--skus', sku, '--job-timeout', '30', '--cap', f'{potolok:.2f}', '--max-min', '100', '--ready-min', '45',
             '--suffix', suf, '--out', out, '--apply']
    stop = [py, '-u', skript, *obshchie_vse, '--stop-only', '--suffix', suf]
    return start, stop


def _svodki(out: str) -> list:
    res = []
    for p in sorted(glob.glob(os.path.join(out, 'summary*.json'))):
        try:
            with open(p, encoding='utf-8') as f:
                res.append(json.load(f))
        except (OSError, ValueError):
            pass
    return res


def vneshnij_vhod(tovar: K.Tovar, kontekst: K.Kontekst) -> dict:
    """Что ещё, кроме `rgba`, меняет результат: вариант зерна, образ, путь mv-скрипта. Сменился — пересчёт (иначе повтор стоит 0)."""
    dop = kontekst.dop or {}
    return {'variant': dop.get('gen_tex_align', 'fit'), 'image': dop.get('gen_image') or IMAGE, 'mv_skript': dop.get('mv_skript') or ''}


def run(tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    dop = kontekst.dop or {}
    rgba = tovar.fayl('rgba')
    nomer, k = tovar.nomer, tovar.nomer.replace(':', '_', 1)
    t0 = time.time()
    root = os.path.join(tovar.papka, 'gen')
    suf = _suffix(k)
    stage, out = os.path.join(root, f'vhod-{suf}'), os.path.join(root, f'out-{suf}')
    os.makedirs(os.path.join(stage, 'forma-c'), exist_ok=True)
    os.makedirs(out, exist_ok=True)
    shutil.copyfile(rgba, os.path.join(stage, k + '.rgba.png'))
    try:
        with open(os.path.join(dop.get('vyrezki') or '', 'inputs.json'), encoding='utf-8') as f:
            row = json.load(f).get(nomer)
    except (OSError, ValueError):
        row = None
    if not row:
        return K.ne_provereno('нет строки товара в inputs.json вырезок (драйверу нужны роль и название)')
    with open(os.path.join(stage, 'inputs.json'), 'w', encoding='utf-8') as f:
        json.dump({nomer: row}, f, ensure_ascii=False, indent=1)
    n_foto, jnote = VG.job_photos(nomer, stage)
    put = 'mv' if n_foto >= 2 else 'odno'
    if n_foto < 1:
        return K.ne_provereno(f'во входе нет фото: {jnote}')
    if put == 'mv' and not dop.get('mv_skript'):
        return K.ne_provereno('путь «несколько фото»: драйвер mv не подключён (kontekst.dop["mv_skript"]; build_mv ещё не в репозитории) — форму по одному фото не подставляем')
    if put == 'mv' and not os.path.isfile(dop['mv_skript']):
        return K.ne_provereno(f'путь «несколько фото»: нет файла драйвера mv {dop["mv_skript"]}')
    variant = dop.get('gen_tex_align', 'fit')
    if put == 'odno':
        cube_glb(os.path.join(stage, 'forma-c', f'{k}-1024-{SEED}-0.clean.glb'))
    potolok = min(max(kontekst.ostatok(), 0.0), float(dop.get('gen_potolok', 1.0)))
    cmd, stop_cmd = komanda(put, dop, stage, nomer, out, suf, potolok, variant)
    zapusk = dop.get('zapusk') or zapusk_po_umolchaniyu
    log = os.path.join(root, f'salad-{suf}.log')
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    env.pop('TMPDIR', None)
    rc, oshibka = None, ''
    try:
        rc = zapusk(cmd, log, env, TRELLIS_DIR)
    except Exception as e:  # noqa: BLE001 — гашение группы в finally всё равно будет
        oshibka = f'драйвер упал: {type(e).__name__}: {str(e)[:150]}'
    finally:
        pogashena = False
        for i in range(STOP_TRIES):
            try:
                if zapusk(stop_cmd, log, env, TRELLIS_DIR) == 0:
                    pogashena = True
                    break
            except Exception:  # noqa: BLE001
                pass
            if i + 1 < STOP_TRIES:
                time.sleep(float(dop.get('gen_stop_pauza_s', 30)))
    svodki = _svodki(out)
    dollary = round(sum(float(s.get('cost_usd_est') or 0) for s in svodki), 4)
    jobs = [j for s in svodki for j in (s.get('jobs') or [])]
    zapros = K.sha_dannyh({'put': put, 'variant': variant if put == 'odno' else 'mv', 'image': dop.get('gen_image') or IMAGE, 'rgba': K.sha_fayla(rgba), 'seed': SEED})
    gen = {'graf_sha': _graf_sha(), 'vesa': dop.get('gen_image') or IMAGE, 'vetka': 'pixal3d-tex/comfy' if put == 'odno' else 'pixal3d-mv',
           'seed': SEED if put == 'mv' or variant == 'fit' else f'{SEED}:{variant}', 'kamera': 'fit' if put == 'odno' else 'mv-pozy',
           'gpu': next((str(s.get('card')) for s in svodki if s.get('card')), ''), 'zapros_sha': zapros, 'gruppa': (svodki[0].get('group') if svodki else ''), 'pogashena': pogashena}
    popytki = [f'{put}: {variant if put == "odno" else "по позам"}']
    if not pogashena:
        gen['predupr'] = 'гашение группы не подтверждено — проверить руками'
    glb = _najti_glb(out, k, put)
    if not glb:
        pr = oshibka or _prichina(svodki, jobs, rc, log)
        return K.Rezultat(status='ne_provereno', prichina=pr + ('' if pogashena else '; ❗ гашение группы не подтверждено'), dollary=dollary, vremya_s=round(time.time() - t0, 1),
                          pasport={'gen': gen}, popytki=popytki, chisla={'dollary': dollary})
    dst = tovar.novyj_put('glb_syroy')
    try:
        if put == 'mv':
            turn_mv(glb, dst)
        else:
            shutil.copyfile(glb, dst)
    except (ValueError, OSError, KeyError, struct.error) as e:
        return K.Rezultat(status='ne_provereno', prichina=f'GLB получен, но не обработан: {type(e).__name__}: {str(e)[:150]}', dollary=dollary,
                          pasport={'gen': gen}, popytki=popytki)
    return K.Rezultat(status='proshla', vyhod={'glb_syroy': dst}, dollary=dollary, vremya_s=round(time.time() - t0, 1), pasport={'gen': gen}, popytki=popytki,
                      chisla={'dollary': dollary, 'put': put, 'sha_glb_syroy': K.sha_fayla(dst)[:16], 'fotografij': n_foto})


def _graf_sha() -> str:
    try:
        import trellis_trial as TT
        g = TT.worker_graph()
        return TT.graph_canon_sha(g) if g else 'neizvestno'
    except Exception:  # noqa: BLE001
        return 'neizvestno'


def _najti_glb(out: str, k: str, put: str) -> str | None:
    if put == 'mv':
        p = os.path.join(out, f'{k}-1024-{SEED}-0.glb')
        return p if os.path.isfile(p) else None
    got = sorted(glob.glob(os.path.join(out, f'{k}-1024-*-tex*.glb')))
    return got[0] if got else None


def _prichina(svodki: list, jobs: list, rc, log: str) -> str:
    if not svodki:
        return f'драйвер не оставил сводки (код выхода {rc}); лог {log}'
    for j in jobs:
        if j.get('error'):
            return f'задание {j.get("job_id")}: {str(j.get("error"))[:200]}'
    sb = next((s.get('stopped_by') for s in svodki if s.get('stopped_by')), None)
    return f'форма не получена: {sb or "причина не указана"} (код выхода {rc}); лог {log}'
