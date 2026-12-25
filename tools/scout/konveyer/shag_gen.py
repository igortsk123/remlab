"""Шаг `gen` — генерация формы и цвета одним воркфлоу ComfyUI на Salad (P0-2/P0-4, `konveyer-noch-razbivka.md` § 1–2).

Это тонкая обвязка над боевыми драйверами, а не новый драйвер:
  • одно фото  → `salad/trellis/trellis_trial.py` по шаблону владельца (`--model pixal3d-tex`, форма и цвет одним заданием, `PIXTEX_SHAPE_FROM=comfy`);
  • несколько  → драйвер mv (`salad/trellis/mv_driver.py` — в репозитории, T-20261212-09: повтор опроса, бэкенд Pixal3D MV в `worker_trellis.py`; образ `mv_image` с весами _mv;
    `dop.mv_skript` — только подмена в тестах; нет файла драйвера = `ne_provereno`, по одному фото вместо mv форму НЕ подставляем), выход разворачивается на 180° вокруг вертикали (`turn_mv`: выход mv смотрит назад).
Путь выбирает не этот шаг, а `put`: сколько видов реально лежит в файле входа `rgba` (`views_gate.job_photos`) — столько и берём. Ворота внутри драйверов — вторая линия.

ПАЧКА (совет 92, P1-А): `run_paket(tovary, kontekst) -> {номер: Rezultat}` — все товары одним запуском драйвера (`--skus a b c …`) на одной прогретой машине: холодный старт 7–25 мин
не платится на каждый товар. Товары с одним путём и зерном идут вместе; пачки по `dop["paket"]["max"]` (20) поровну (`min` — справочно: поровну куски ≥ max/2); до `grupp` (4) пачек одновременно. `run(tovar)` — пачка из одного.
Попытка переделки — `tovar.popytka` (плоский словарь `povtor.py`): `seed_formy_plus` → вариант зерна формы `fit+d<N>`, `seed_tekstury_plus` → `--seed 42+N`; в хеш входа шага
идёт через `shagi.json` (`popytka`), хеш считает `run.py`, в `vneshnij_vhod` её нет.

Договор: вход — только `rgba`; пишет `glb_syroy`; поле паспорта `gen` {graf_sha, vesa, vetka, seed, kamera, gpu, zapros_sha}. Деньги — из сводок группы (`cost_usd_est`), по товарам пачки.
Группа гасится ВСЕГДА (`--stop-only`, до 3 попыток) — после любого выхода драйвера, в т. ч. при исключении. Сбой сети, отказ машины, нет сводки — `ne_provereno` с причиной
(это не брак модели, P0-8), но потраченное записывается. Повтор и второе зерно решает не шаг, а `povtor.py`.

`kontekst.dop`: `vyrezki` (папка с inputs.json — строка товара копируется во вход драйвера), `gen_tex_align` ('fit' по умолчанию, 'fit+d1' — другое зерно формы),
`paket` ({min, max, grupp}), `gen_image` (образ), `mv_skript`, `zapusk` (функция (cmd, log, env, cwd) → rc; по умолчанию subprocess; в тестах — подставная),
`gen_python` (интерпретатор драйвера).

Другой конвейер той же командой (конвейер 2 «Pixal3D + Direct3D», T-20261212-12) — только ключами dop, без них всё как раньше:
`gen_worker_env` ({ИМЯ: значение} вместо PIXTEX_SHAPE_FROM=comfy), `gen_image` (образ с весами), `gen_vid` (какой файл задания брать: `<задание>.<вид>.glb`; тогда же
сверяется совмещение с сеткой до уточнения `<задание>.glb`, `sovmeshchenie.py`), `gen_gotovye` ([папки] с уже посчитанными файлами заданий — берём без машины, за 0 долл.),
`gen_max_min` / `gen_ready_min` (пределы драйвера в минутах, 100 / 45: большой пачке на одной машине мало; на Clore предела времени прогона нет).
"""
import glob
import json
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import kodom as KD
from . import kontrakt as K
from . import pamyat as PM
from . import shag_put as PUT
from . import sovmeshchenie as SOV
from . import storozh_loga as SL
from . import tarif as TF
from . import zamok as ZT

SCOUT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SALAD_DIR = os.path.join(SCOUT, 'salad')
TRELLIS_DIR = os.path.join(SCOUT, 'salad', 'trellis')
TRELLIS = os.path.join(TRELLIS_DIR, 'trellis_trial.py')
CLORE_DRAJVER = os.path.join(SCOUT, 'clore', 'clore_driver.py')                      # вторая площадка машин: те же ключи после `trial`
PLOSHCHADKI = ('salad', 'clore')
PLOSHCHADKA_FAYL = {p: os.path.join(SCOUT, 'rules', f) for p, f in (('salad', 'salad-mashiny.json'), ('clore', 'clore.json'))}
CLORE_MIN_POTOLOK = 0.5     # долл. на заказ Clore не меньше (комиссия 0,10 + развёртывание, предел — rules/clore.json), но не больше остатка прогона
for _p in (SCOUT, TRELLIS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import views_gate as VG  # noqa: E402

IMAGE = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:3d554a2a9c63ab1482cae907b4f52c34347452ca67cb51efb83e5dd14950e204'   # образ прогона 52 с весами шаблона владельца; только digest (рецепт образа, совет 299)
TEX = ['--model', 'pixal3d-tex', '--worker-env', 'PIXTEX_SHAPE_FROM=comfy', '--worker-env', 'PIXTEX_COMFY_QUANT=int8']
MV_DRIVER = os.path.join(TRELLIS_DIR, 'mv_driver.py')                                # драйвер «несколько фото» — в репозитории (T-20261212-09); `dop.mv_skript` — только подмена (тесты)
MV_IMAGE = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:18f58234199ec22822c1f8a0776a3a6719ecff332a24ad48774eb69d02befc8c'   # образ с весами _mv и einops (Dockerfile.pixal3d-mv, сборка 12.12 19:21 UTC, метка рецепта 1d309c9528b3); ТОЛЬКО digest — драйвер mv отказывает по тегу (13.12 20:47: дорога оборвана у товара без `dop.mv_image`); один источник, как IMAGE; `dop.mv_image` — лишь подмена и в запрос gen идёт только если задан
K6_IMAGE = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:0f5b04672879604339b6320d016093afe544ae22b947ebda747c4b29e064d663'   # образ конвейера 6 v2 (Dockerfile.k6: все 12 весов графа внутри; сборка build-k6-trial 50861918132 21.12 18:11, сжато 29,81 ГиБ; Z99)
K6T_IMAGE = ''          # образ конвейера 6т (Z116, Dockerfile.k6t: веса графа к6т внутри; сборка build-k6t-trial пушем в trial/k6t) — digest после сборки; пусто — на Salad шаг машину не запускает
K6_CLORE_IMAGE = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:8682842936feb6500b95721cdb388b58f98df8960fd9a0ab3eab8c2ad0079605'   # к6 для Clore без весов (Dockerfile.k6-clore + слой sshd, тег k6-clore-sshd-1, 23.12; веса режима качает скрипт драйвера Clore)
MV_ARGS = ['--model', 'pixal3d','--card', 'RTX 5090 (32 GB)', '--decimation', '700000', '--texture', '4096']
SEED = 42
STOP_TRIES = 3
PAKET_MAX = 20              # товаров в одном запуске драйвера (одна прогретая машина)
PARALLELI = 4               # пачек одновременно (лестница, ≤ 10 машин)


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
    if '--stop-only' not in cmd and PM.vklyucheno():          # гашение группы очередь не ждёт никогда: это деньги
        if PM.otkaz_pod_slotom(cmd, log):
            return PM.RC_ZHDET
        cmd = PM.cherez_slot(cmd,'konv-salad-' + os.path.splitext(os.path.basename(log))[0].removeprefix('salad-'))
    with open(log, 'ab') as f, SL.StorozhLoga(log):           # pass_fds: пока драйвер жив, замок по списку держится и без run.py
        return PM.zapustit(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=cwd, env=env, pass_fds=ZT.fd_dlya_drajverov()).returncode


def _suffix(k: str, i: int = 0) -> str:
    return f'kv{time.strftime("%d%H%M")}p{os.getpid() % 1000}{i}{k[-3:]}'


tolko_low = TF.tolko_low                                                               # один сторож тарифа — tarif.py (совет 9)


def na_clore(dop: dict) -> bool:
    """Площадка конвейера — ключ `ploshchadka`: «salad» (по умолчанию) или «clore». Другое значение — ошибка, а не тихий Salad."""
    p = (dop or {}).get('ploshchadka') or 'salad'
    if p not in PLOSHCHADKI:
        raise ValueError(f'неизвестная площадка {p!r}: ploshchadka = {" | ".join(PLOSHCHADKI)}')
    return p == 'clore'


def nastrojki_ploshchadki(ploshchadka: str) -> dict:
    """Свой файл площадки (TG 2463): {'obrazy': {модель: образ}, 'env': {…}, …}. Читается на каждом запуске."""
    with open(PLOSHCHADKA_FAYL[ploshchadka], encoding='utf-8') as f:
        return json.load(f)


def obraz_ploshchadki(ploshchadka: str, model: str, inache: str) -> str:
    """Образ ЗАПУСКА на этой площадке; в ключ gen не входит — смена не пересчитывает готовое за деньги."""
    return nastrojki_ploshchadki(ploshchadka).get('obrazy', {}).get(model) or inache


def env_ploshchadki(ploshchadka: str) -> list:
    return [x for imya, zn in sorted(nastrojki_ploshchadki(ploshchadka).get('env', {}).items()) for x in ('--worker-env', f'{imya}={zn}')]


def obraz_k1(dop: dict) -> str:
    """Образ запуска пути «одно фото» (к1, к2): явный `gen_image` главнее файла площадки."""
    return dop.get('gen_image') or obraz_ploshchadki('clore' if na_clore(dop) else 'salad', TEX[1], IMAGE)


def drajver_trellis(dop: dict) -> list:
    """Начало команды замера: скрипт и ключи площадки. Дальше — ключи `trellis_trial.py`, одинаковые на обеих."""
    if not na_clore(dop):
        return [TRELLIS]
    cena, konvejer = dop.get('clore_cena_max_h'), dop.get('clore_konvejer')
    return [CLORE_DRAJVER, 'trial', *(['--cena-max-h', str(cena)] if cena else []), *(['--konvejer', str(konvejer)] if konvejer else []),
            *(['--mashin', str(clore_mashin(dop))] if konvejer or clore_mashin(dop) > 1 else []), *(['--derzhat', '1'] if clore_derzhat(dop) else [])]


def clore_derzhat(dop: dict) -> bool:
    """Ключ `clore_derzhat`: машину после прогона не снимать, следующий прогон того же `clore_konvejer` берёт её же (TG 2656) — пока есть работа:
    простоявшую `prostoj_max_min` (rules/clore.json) снимает сторож (TG 6241); сразу — `clore_driver.py snyat <конвейер>`. Непонятное значение — ошибка: это деньги."""
    v = str((dop or {}).get('clore_derzhat') or '').lower()
    if v not in ('', '0', 'false', '1', 'true'):
        raise ValueError(f'clore_derzhat: только true или false, а не {v!r}')
    return v in ('1', 'true')


def clore_mashin(dop: dict) -> int:
    """Сколько машин Clore можно конвейеру одновременно — ключ `clore_mashin` настроек конвейера (к4 — 1, к3 — до 3, владелец TG 5995)."""
    return max(1, int((dop or {}).get('clore_mashin') or 1))


def porcii_clore(spisok: list, dop: dict) -> list:
    """Clore: поровну на `clore_mashin` машин, как у к3 (TG 6180); меньше 4 товаров на развёртывание машины не делим."""
    n = max(1, min(clore_mashin(dop), len(spisok) // 4))
    return [spisok[i::n] for i in range(n)] if spisok else []


def potolok_clore(potolok: float, ostatok: float, platno: bool = False) -> float:
    """`--cap` заказа Clore. Платный прогон (`Kontekst.clore_platno`) — не меньше CLORE_MIN_POTOLOK, что бы ни осталось под общим потолком (TG 6165: предел —
    баланс; драйвер по деньгам не гасит). Прямой вызов шага без `vypolnit` — в пределах остатка."""
    return max(potolok, CLORE_MIN_POTOLOK if platno else min(CLORE_MIN_POTOLOK, ostatok))


def ozhidanie_mashiny(dop: dict) -> list:
    """Сколько драйверу ждать машину Salad до стопа `no_machine`: `dop.gen_node_wait_min`, иначе `zhdat_mashinu_min` площадки — один на все конвейеры формы.
    Только для команд Salad: по площадке конвейера не судим — формы к3 идут на Salad и при `ploshchadka=clore` (иначе ждали вечно). У Clore своё ожидание
    (rules/clore.json), команды Clore этих ключей не берут — решает зовущий."""
    zhdat = dop.get('gen_node_wait_min') or nastrojki_ploshchadki('salad').get('zhdat_mashinu_min')
    return ['--node-wait-min', str(zhdat)] if zhdat else []


def komanda(put: str, dop: dict, stage: str, skus, out: str, suf: str, potolok: float, variant: str, seed: int = SEED, obhod: dict | None = None) -> tuple[list, list]:
    """→ (команда запуска, команда гашения той же группы). `skus` — один номер или список (пачка: один запуск, одна прогретая машина). Гашение — тот же драйвер
    с теми же общими ключами (модель, образ, env), `--stop-only` и суффиксом группы."""
    skus = [skus] if isinstance(skus, str) else list(skus)
    py = dop.get('gen_python') or sys.executable
    obshchie = ['--image', obraz_k1(dop)]
    clore = na_clore(dop)
    ploshchadka = 'clore' if clore else 'salad'
    if clore:                                      # группы, тарифы и ожидания создания — только про Salad (`--tier` без `--reuse` драйвер отвергнет)
        dop = {k: v for k, v in dop.items() if k not in ('gen_create_wait_min', 'gen_node_wait_min', 'gen_tier', 'gen_reuse', 'gen_keep_warm', 'gen_storage_gib')}
    tolko_low(dop, 'gen_tier')                                     # после отбора Clore: тариф — только про Salad
    if put == 'mv':
        skript, model = [dop.get('mv_skript') or MV_DRIVER], MV_ARGS
        obshchie = ['--image', dop.get('mv_image') or MV_IMAGE]      # веса _mv — в своём образе (Dockerfile.pixal3d-mv); боевой запуск — по digest (ключ mv_image)
        dop_klyuchi = ['--inputs', stage]
    else:
        skript, model = drajver_trellis(dop), TEX
        if dop.get('gen_worker_env'):
            model = TEX[:2] + [x for imya, zn in sorted(dop['gen_worker_env'].items()) for x in ('--worker-env', f'{imya}={zn}')]
        model = [*model, *env_ploshchadki(ploshchadka)]
        dop_klyuchi = ['--inputs', stage, '--shape-dir', os.path.join(stage, 'forma-c'), '--tex-align', variant]
    obshchie_vse = [*model, *obshchie] if put == 'odno' else [*obshchie, *model]
    start = [py, '-u', *skript, *obshchie_vse, *dop_klyuchi, '--skus', *skus, '--seed', str(seed), '--job-timeout', '30', '--cap', f'{K.cap_drajveru(potolok):.2f}', *([] if clore else ['--max-min', str(dop.get('gen_max_min') or 100)]), '--ready-min', str(dop.get('gen_ready_min') or 45),
             '--suffix', suf, '--out', out, '--apply']
    if dop.get('gen_create_wait_min'):                                 # образ с весами (≈23,5 ГиБ): группа создаётся дольше 10 мин; ключа нет — прежняя команда байт в байт
        start += ['--create-wait-min', str(dop['gen_create_wait_min'])]
    start += [] if clore else ozhidanie_mashiny(dop)
    if dop.get('gen_reuse'):                                            # Salad 12.12 не поднимает НОВЫЕ группы: берём готовую stopped (тот же образ), под замком; после работы драйвер её гасит
        start += ['--reuse'] if dop['gen_reuse'] is True else ['--reuse', str(dop['gen_reuse'])]
    if dop.get('gen_storage_gib'):                                     # диск машины Salad, ГиБ (21.12: к6 v2 на 80 ГиБ три машины встали на распаковке) — только Salad, Clore отфильтрован выше
        start += ['--storage-gib', f'{float(dop["gen_storage_gib"]):g}']
    if dop.get('gen_keep_warm') and put != 'mv':                       # тёплая машина (TG 4144/4145): после «done» группу не гасить — хранитель гасит после N мин простоя; следующая пачка берёт её
        start += ['--keep-warm', f'{float(dop["gen_keep_warm"]):g}']
    for nom, prichina in (obhod or {}).items():                       # обход ворот, принятый шагом put: драйвер проверяет ворота сам и без ключа откажет «в задании одно фото» (р.1, 12.12)
        start += ['--views-bypass', f'{VG.norm(nom)}={prichina}']
    stop = [py, '-u', *skript, *obshchie_vse, '--stop-only', '--suffix', suf]
    return start, stop

def drajver_zakryl(svodki: list) -> bool:
    """Драйвер закрыл свою группу сам: в каждом итоге гашение подтверждено или группа оставлена тёплой под хранителем (`kept_warm`). Итогов нет — False."""
    return bool(svodki) and all(x.get('stop_verified') or x.get('kept_warm') for x in svodki)


def _svodki(out: str) -> list:
    res = []
    for p in sorted(glob.glob(os.path.join(out, 'summary*.json'))):
        try:
            with open(p, encoding='utf-8') as f:
                res.append(json.load(f))
        except (OSError, ValueError):
            pass
    return res


def _otkazy(out: str) -> dict:
    """{товар: причина} — кого драйвер не взял в пачку до группы (`otkazy-*.json`, trellis_trial): остальные посчитаны, денег за этих нет."""
    res = {}
    for p in sorted(glob.glob(os.path.join(out, 'otkazy-*.json'))):
        try:
            with open(p, encoding='utf-8') as f:
                res.update(json.load(f))
        except (OSError, ValueError):
            pass
    return res


def obhod_iz_pasporta(tovar: K.Tovar) -> str:
    """Причина обхода ворот, записанная шагом put (`put.obhod` и `put.prichina` в паспорте товара); нет обхода — ''. Читается так же, как шаг «форма» читает размеры."""
    try:
        with open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8') as f:
            p = json.load(f).get('put') or {}
    except (OSError, ValueError):
        return ''
    return str(p.get('prichina') or 'обход ворот (причина в паспорте put)').replace('\n', ' ') if p.get('obhod') else ''


def vneshnij_vhod(tovar: K.Tovar, kontekst: K.Kontekst) -> dict:
    """Что ещё, кроме `rgba`, меняет результат: вариант зерна, образ, путь mv-скрипта и ПОПЫТКА товара (зерно формы/текстуры из `povtor.py`) — сменилась, шаг пересчитывается."""
    dop = kontekst.dop or {}
    res = {'variant': dop.get('gen_tex_align', 'fit'), 'image': dop.get('gen_image') or IMAGE, 'mv_skript': dop.get('mv_skript') or '', 'obhod': obhod_iz_pasporta(tovar)}
    res.update({klyuch: dop[klyuch] for klyuch in ('gen_worker_env', 'gen_vid') if dop.get(klyuch)})      # ключей нет — вход прежний, посчитанное не пересчитывается
    got = gotovyj_glb(tovar.nomer, dop)
    if got:
        res['gotovyj'] = K.sha_fayla(got[0])
    if dop.get('mv_image') and put_iz_pasporta(tovar) == 'mv':        # образ mv меняет только товары пути mv: готовые «одно фото» от него не пересчитываются
        res['mv_image'] = dop['mv_image']
    return res


def put_iz_pasporta(tovar: K.Tovar) -> str:
    """Путь, выбранный шагом put (`put.put` в паспорте товара): 'mv' | 'odno' | ''."""
    try:
        with open(os.path.join(tovar.papka, 'pasport.json'), encoding='utf-8') as f:
            return str((json.load(f).get('put') or {}).get('put') or '')
    except (OSError, ValueError):
        return ''


def _hvost(dop: dict) -> str:
    return f'.{dop["gen_vid"]}.glb' if dop.get('gen_vid') else '.glb'


def _vetka(dop: dict, put: str) -> str:
    return 'pixal3d-mv' if put == 'mv' else 'pixal3d-tex/' + (dop.get('gen_worker_env') or {}).get('PIXTEX_SHAPE_FROM', 'comfy')


def variant_zakaza(dop: dict | None, seed_formy: int = 0) -> str:
    """Вариант зерна формы заказа: `gen_tex_align` шага ('fit' по умолчанию) и, при переделке «зерно формы +N», `<база>+dN`. Один источник для шага и защиты gen (Z102)."""
    base = (dop or {}).get('gen_tex_align', 'fit')
    return base if not seed_formy else f'{base}+d{int(seed_formy)}'


def sufiks_varianta(variant: str) -> str:
    """Что вариант дописывает к имени файла задания: 'fit' — ничего, 'fit+d1' → '-fit-d1' (`…-0-tex-fit-d1.glb`)."""
    return '' if variant == 'fit' else '-' + variant.replace('+', '-')


def gotovyj_glb(nomer: str, dop: dict, seed_formy: int = 0) -> tuple[str, str] | None:
    """Уже посчитанный файл задания из `gen_gotovye` → (нужный файл, сетка до уточнения) | None. Файл — по ВАРИАНТУ заказа (`variant_zakaza`: `gen_tex_align` и зерно переделки `seed_formy` = N → `<база>+dN`, `…-0-tex-fit-dN.glb`; 2-е зерно к6т, 24.12) — без других вариантов d3…"""
    if dop.get('proba') is True:                       # проба — свой заказ: чужие готовые модели не подставляем (Z102, проба Марти-2)
        return None
    hvost = _hvost(dop)
    variant = variant_zakaza(dop, seed_formy)              # заказ с gen_tex_align='fit+d1' ищет файл d1, а не базовый (r9, 25.12)
    zerno = '(-tex)?(-fit)?' if variant == 'fit' else rf'(-tex)?{re.escape(sufiks_varianta(variant))}'
    imya = re.compile(rf'^{re.escape(nomer.replace(":", "_", 1))}-1024-{SEED}-0{zerno}{re.escape(hvost)}$')
    for shablon in dop.get('gen_gotovye') or []:
        for p in sorted(glob.glob(os.path.join(os.path.expanduser(shablon), '*.glb'))):
            if imya.match(os.path.basename(p)):
                return p, p[:-len(hvost)] + '.glb'
    return None


ZAPROSY = 'zaprosy-oplaty.json'    # в папке `out-*` пачки: {k: ключ оплаты} — что именно заказано; пишется ДО запуска машины (драйвер остановили — запись уже есть)


def klyuch_oplaty(dop: dict, put: str, variant: str, rgba: str, seed: int) -> str:
    """Хеш платного заказа `gen`: фото (sha файла `rgba`), путь, зерно формы и текстуры, образ, ветка, вид файла, окружение воркера. Совпал — заказ тот же, второй раз не платим.
    Нужны ВСЕ поля: образ или зерно другие — модель другая, берём новую."""
    return K.sha_dannyh({'put': put, 'variant': variant if put == 'odno' else 'mv', 'image': dop.get('gen_image') or IMAGE, 'rgba': K.sha_fayla(rgba), 'seed': seed,
                         'vetka': _vetka(dop, put), 'vid': dop.get('gen_vid') or '', 'env': dop.get('gen_worker_env') or {}})


def _zapisat_zaprosy(out: str, spisok: list, dop: dict) -> None:
    """До запуска машины: в `out/zaprosy-oplaty.json` — ключ оплаты каждого товара пачки. Нет записи (диск, права) — защита по этой пачке не сработает, но прогон идёт."""
    p = os.path.join(out, ZAPROSY)
    try:
        try:
            with open(p, encoding='utf-8') as f:
                zapisano = json.load(f)
        except (OSError, ValueError):
            zapisano = {}
        for x in spisok:
            zapisano[x['k']] = klyuch_oplaty(dop, x['put'], x['variant'], x['rgba'], x['seed'])
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(zapisano, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except OSError:
        pass


def _glb_celyj(p: str) -> bool:
    """Файл дописан до конца: заголовок glTF и длина в заголовке = размер файла (обрыв посреди записи не пройдёт)."""
    try:
        with open(p, 'rb') as f:
            zagolovok = f.read(12)
        return len(zagolovok) == 12 and zagolovok[:4] == b'glTF' and struct.unpack('<I', zagolovok[8:12])[0] == os.path.getsize(p)
    except OSError:
        return False


def poschitannyj_glb(tovar: K.Tovar, kontekst: K.Kontekst) -> tuple[str, str] | None:
    """Защита «посчитанный gen не оплачивается повторно» (❓20, пакет 12 — пачка ушла на Salad второй раз). Платным шагом перед заказом: в соседних запусках ТОГО ЖЕ пакета
    (`<пакет>/*/gen-paket/out-*`, плюс `dop.gen_poisk` — шаблоны путей) ищем пачку, где этому товару уже заказан ТОТ ЖЕ платный заказ (`klyuch_oplaty`) и лежит
    целый файл. → (нужный файл, сетка до уточнения) | None. Отключается `dop.gen_bez_zashchity` (нарочный платный повтор)."""
    dop = kontekst.dop or {}
    if dop.get('gen_bez_zashchity') or KD.est(tovar):
        return None
    try:
        rgba = tovar.fayl('rgba')
        pop = PUT.popytka_tovara(tovar)
    except K.NetFayla:
        return None
    variant = variant_zakaza(dop, pop['seed'])
    seed = SEED + int(pop['seed_tex'])
    k = tovar.nomer.replace(':', '_', 1)
    nuzhen = klyuch_oplaty(dop, 'odno', variant, rgba, seed)
    shablony = [os.path.join(os.path.dirname(os.path.abspath(kontekst.papka_progona)), '*', 'gen-paket', 'out-*')] + [os.path.expanduser(s) for s in dop.get('gen_poisk') or []]
    hvost, vid = _hvost(dop), dop.get('gen_vid') or ''
    for shablon in shablony:
        for papka in sorted(glob.glob(shablon)):
            try:
                with open(os.path.join(papka, ZAPROSY), encoding='utf-8') as f:
                    if json.load(f).get(k) != nuzhen:
                        continue
            except (OSError, ValueError, AttributeError):
                continue
            p = _najti_glb(papka, k, 'odno', seed, vid)
            baza = p[:-len(hvost)] + '.glb' if p and p.endswith(hvost) else None
            if p and _glb_celyj(p) and (not vid or (baza and _glb_celyj(baza))):
                return p, baza or p
    return None


def gotovyj_tovara(tovar: K.Tovar, kontekst: K.Kontekst) -> tuple[str, str] | None:
    """Готовый файл товара без оплаты: заданный вызывающим (`gen_gotovye`: базовое задание или то же зерно формы `-fit-dN`) → найденный защитой по хешу заказа."""
    pop = PUT.popytka_tovara(tovar)
    if not pop['seed_tex']:                            # другое зерно текстуры — другой файл, готового нет; зерно формы — файл `-fit-dN` (его проверила защита gotovye_gen)
        yavnyj = gotovyj_glb(tovar.nomer, kontekst.dop or {}, pop['seed'])
        if yavnyj:
            return yavnyj
    return poschitannyj_glb(tovar, kontekst)


def gotovo_bez_mashiny(tovar: K.Tovar, kontekst: K.Kontekst) -> bool:
    """`run.py`: посчитанному товару машина и деньги не нужны. Переделка с другим зерном — новый расчёт, если такой же заказ не лежит посчитанным (хеш заказа)."""
    return gotovyj_tovara(tovar, kontekst) is not None


def _sovmeshchenie(dop: dict, baza: str, glb: str) -> tuple[dict, str]:
    """Уточнённая сетка на месте исходной? (только при `gen_vid`; краска берётся из исходной). → (числа, причина брака или '')."""
    if not dop.get('gen_vid'):
        return {}, ''
    try:
        s = SOV.sravnit_faily(baza, glb)
    except Exception as e:  # noqa: BLE001 — не измерилось ≠ брак; пачку не роняем
        return {'sovmeshchenie': f'не проверено: {type(e).__name__}: {str(e)[:100]}'}, ''
    if s['verdict'] != 'ok':
        return {'iou_min': s['min']}, f'уточнённая сетка не совмещается с исходной: IoU силуэта {s["min"]} < {SOV.POROG} — краска не с того места'
    return {'iou_min': s['min']}, ''


def _iz_gotovogo(tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    dop = kontekst.dop or {}
    glb, baza = gotovyj_tovara(tovar, kontekst)
    chisla, otkaz = _sovmeshchenie(dop, baza, glb)
    gen = {'vesa': dop.get('gen_image') or IMAGE, 'vetka': _vetka(dop, 'odno'), 'seed': SEED, 'istochnik': glb}
    pop = PUT.popytka_tovara(tovar)
    if pop['seed'] or pop['seed_tex']:                                         # переделка: заказ с этим зерном уже оплачен ранее — берём его; зерно пишем как при платном заходе
        zerno = SEED + int(pop['seed_tex'])
        gen['seed'] = f'{zerno}:{dop.get("gen_tex_align", "fit")}+d{pop["seed"]}' if pop['seed'] else zerno
    if otkaz:
        return K.Rezultat(status='ne_proshla', prichina=otkaz, chisla=chisla, pasport={'gen': gen})
    dst = tovar.novyj_put('glb_syroy')
    shutil.copyfile(glb, dst)
    return K.Rezultat(status='proshla', vyhod={'glb_syroy': dst}, pasport={'gen': gen}, popytki=['odno: взято уже посчитанное'],
                      chisla={**chisla, 'dollary': 0.0, 'put': 'odno', 'sha_glb_syroy': K.sha_fayla(dst)[:16]})


def _porcii(spisok: list, dop: dict) -> list:
    """Делит товары группы на пачки по `dop["paket"]["max"]` (20) поровну: хвоста-обрезка не оставляем — прогрев машины окупается только на пачке."""
    pk = dop.get('paket') or {}
    mx = max(1, int(pk.get('max', PAKET_MAX)))
    n = len(spisok)
    chastej = -(-n // mx)                      # максимум — жёсткий; поровну дают куски ≥ max/2, т. е. выше min, кроме общей мелочи (n < min — одна пачка)
    baza, ostatok = divmod(n, chastej)
    res, i = [], 0
    for j in range(chastej):
        d = baza + (1 if j < ostatok else 0)
        res.append(spisok[i:i + d])
        i += d
    return res


def _podgotovit(tovar: K.Tovar, kontekst: K.Kontekst):
    """Всё, что нужно до запуска: вход, строка товара, путь, вариант зерна. → словарь задания или готовый `Rezultat` (отказ без трат)."""
    if KD.est(tovar):                                                           # зеркало, картина: модель кодом, машина не нужна
        return KD.model(tovar, kontekst)
    dop = kontekst.dop or {}
    nomer, k = tovar.nomer, tovar.nomer.replace(':', '_', 1)
    try:
        rgba = tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    if gotovo_bez_mashiny(tovar, kontekst):
        return _iz_gotovogo(tovar, kontekst)
    try:
        with open(os.path.join(dop.get('vyrezki') or '', 'inputs.json'), encoding='utf-8') as f:
            row = json.load(f).get(nomer)
    except (OSError, ValueError):
        row = None
    if not row:
        return K.ne_provereno('нет строки товара в inputs.json вырезок (драйверу нужны роль и название)')
    row = PUT.stroka_popytki(tovar, row, rgba)
    probe = os.path.join(tovar.papka, 'gen', 'vhod-probe')
    os.makedirs(probe, exist_ok=True)
    shutil.copyfile(rgba, os.path.join(probe, k + '.rgba.png'))
    n_foto, jnote = VG.job_photos(nomer, probe)
    if n_foto < 1:
        return K.ne_provereno(f'во входе нет фото: {jnote}')
    put = 'mv' if n_foto >= 2 else 'odno'
    if put == 'mv' and na_clore(dop):
        return K.ne_provereno('не подключено: путь «несколько фото» на Clore (драйвер mv — только Salad), нужна ploshchadka=salad')   # оборванная дорога видна (dorogi.py)
    if put == 'mv' and not os.path.isfile(dop.get('mv_skript') or MV_DRIVER):
        return K.ne_provereno(f'путь «несколько фото»: нет файла драйвера mv {dop.get("mv_skript") or MV_DRIVER} — форму по одному фото не подставляем')
    if put == 'mv':          # файл mv — не одиночная вырезка (к PNG приклеен zip): метка происхождения у него своя, в inputs.json папки mv_vhody
        try:
            with open(os.path.join(dop.get('mv_vhody') or '', 'inputs.json'), encoding='utf-8') as f:
                row_mv = json.load(f).get(nomer)
        except (OSError, ValueError):
            row_mv = None
        if not row_mv:
            return K.ne_provereno('путь «несколько фото»: у входа mv нет строки с меткой происхождения (inputs.json папки mv_vhody)')
        row = row_mv
    pop = PUT.popytka_tovara(tovar)
    variant = variant_zakaza(dop, pop['seed'])
    return {'tovar': tovar, 'nomer': nomer, 'k': k, 'rgba': rgba, 'row': row, 'put': put, 'n_foto': n_foto, 'variant': variant, 'obhod': obhod_iz_pasporta(tovar),
            'seed': SEED + int(pop['seed_tex']), 'popytka': pop}


def _kletka(spisok: list) -> tuple:
    return spisok[0]['put'], spisok[0]['variant'], spisok[0]['seed']


def _zapustit(nomer_zadaniya: int, spisok: list, kontekst: K.Kontekst, potolok: float, gruppa: str | None = None) -> dict:
    """Одна пачка = один запуск драйвера (`--skus` со всеми товарами пачки) на одной прогретой машине + гашение группы. → {номер: Rezultat}.
    `gruppa` — своя готовая группа этой пачки (когда `gen_reuse` — список)."""
    dop = kontekst.dop or {}
    if gruppa:
        dop = {**dop, 'gen_reuse': gruppa}
    put, variant, seed = _kletka(spisok)
    t0 = time.time()
    root = os.path.join(kontekst.papka_progona, 'gen-paket')
    suf = _suffix(spisok[0]['k'], nomer_zadaniya)
    stage, out = os.path.join(root, f'vhod-{suf}'), os.path.join(root, f'out-{suf}')
    os.makedirs(os.path.join(stage, 'forma-c'), exist_ok=True)
    os.makedirs(out, exist_ok=True)
    _zapisat_zaprosy(out, spisok, dop)                                          # ДО запуска машины: остановят драйвер — следующий запуск по ключу найдёт посчитанное и не заплатит снова
    rows = {}
    for x in spisok:
        shutil.copyfile(x['rgba'], os.path.join(stage, x['k'] + '.rgba.png'))
        rows[x['nomer']] = x['row']
        if put == 'odno':
            cube_glb(os.path.join(stage, 'forma-c', f'{x["k"]}-1024-{seed}-0.clean.glb'))
    with open(os.path.join(stage, 'inputs.json'), 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    nomera = [x['nomer'] for x in spisok]
    cmd, stop_cmd = komanda(put, dop, stage, nomera, out, suf, potolok, variant, seed, obhod={x['nomer']: x['obhod'] for x in spisok if x.get('obhod')})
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
        pogashena = ne_zapuskali = rc == PM.RC_ZHDET                            # слот/диск не пустили команду: машину не заказывали, гасить нечего
        svoya_gruppa = bool(dop.get('gen_reuse')) and not na_clore(dop)
        teplaya = bool(dop.get('gen_keep_warm')) and not na_clore(dop) and put != 'mv'
        if teplaya and not svoya_gruppa:                                  # тёплая: драйвер сам погасил или отдал хранителю — гашение по суффиксу убило бы тёплую машину; итога нет (драйвер упал) — гасим как обычно
            svoya_gruppa = drajver_zakryl(_svodki(out))
        for i in range(0 if svoya_gruppa or ne_zapuskali else STOP_TRIES):       # reuse: группу гасит сам драйвер (stop_verified в summary), своей по suffix нет
            try:
                if zapusk(stop_cmd, log, env, TRELLIS_DIR) == 0:
                    pogashena = True
                    break
            except Exception:  # noqa: BLE001
                pass
            if i + 1 < STOP_TRIES:
                time.sleep(float(dop.get('gen_stop_pauza_s', 30)))
    svodki, otkazy = _svodki(out), _otkazy(out)
    if svoya_gruppa and not ne_zapuskali:
        pogashena = drajver_zakryl(svodki) or not svodki and set(nomera) <= set(otkazy)      # отклонены все — группу не брали; тёплая под хранителем — не брошена
    if not pogashena:
        PM.ne_pogashena(kontekst, f'gen, заход {suf}')
    _stroka_prichin(log, svodki)
    vsego = round(sum(float(s.get('cost_usd_est') or 0) for s in svodki), 4)
    jobs = [j for s in svodki for j in (s.get('jobs') or [])]
    dollary = _delit_dengi(vsego, jobs, [n for n in nomera if n not in otkazy])
    vremya = round((time.time() - t0) / max(1, len(spisok)), 1)
    gruppa = svodki[0].get('group') if svodki else ''
    gpu = next((str(s.get('card')) for s in svodki if s.get('card')), '')
    graf = _graf_sha()
    res = {}
    for x in spisok:
        nomer, k, tovar = x['nomer'], x['k'], x['tovar']
        zapros = K.sha_dannyh({'put': put, 'variant': variant if put == 'odno' else 'mv', 'image': dop.get('gen_image') or IMAGE, 'rgba': K.sha_fayla(x['rgba']), 'seed': x['seed']})
        gen = {'graf_sha': graf, 'vesa': dop.get('gen_image') or IMAGE, 'vetka': _vetka(dop, put), 'env': dict(dop.get('gen_worker_env') or {}),
               'seed': x['seed'] if variant == 'fit' or put == 'mv' else f'{x["seed"]}:{variant}', 'kamera': 'fit' if put == 'odno' else 'mv-pozy',
               'gpu': gpu, 'zapros_sha': zapros, 'gruppa': gruppa, 'pogashena': pogashena, 'paket': len(spisok), 'popytka': x['popytka']}
        if put == 'odno' and obraz_k1(dop) != (dop.get('gen_image') or IMAGE):
            gen['obraz_zapuska'] = obraz_k1(dop)
        popytki = [f'{put}: {variant if put == "odno" else "по позам"}']
        gen['predupr'] = '' if pogashena else f'{PM.NE_POGASHENA} — проверить руками'      # '' перекрывает старое предупреждение: паспортные поля шага сливаются (slit_polya), ключ без значения жил бы вечно (13.12)
        vnimanie = _vnimanie([j for j in jobs if _tovar_zadaniya(j, nomer, k)])
        if vnimanie:
            gen['vnimanie'] = vnimanie
        d = dollary.get(nomer, 0.0)
        glb = _najti_glb(out, k, put, x['seed'], dop.get('gen_vid') or '')
        if not glb:
            if nomer in otkazy:
                kod, pr = 'otkaz_drajvera', f'otkaz_drajvera: {otkazy[nomer]}'
            else:
                kod, pr = ('drajver_upal', f'drajver_upal: {oshibka}') if oshibka else _prichina_kod(svodki, [j for j in jobs if _tovar_zadaniya(j, nomer, k)] or jobs, rc, log, nomer)
            res[nomer] = K.Rezultat(status='ne_provereno', prichina=pr + ('' if pogashena else f'; ❗ {PM.NE_POGASHENA}'), dollary=d, vremya_s=vremya,
                                    pasport={'gen': gen}, popytki=popytki, chisla={'dollary': d, 'prichina_kod': kod})
            continue
        sovm, otkaz = _sovmeshchenie(dop, glb[:-len(_hvost(dop))] + '.glb', glb) if put == 'odno' else ({}, '')
        if otkaz:
            res[nomer] = K.Rezultat(status='ne_proshla', prichina=otkaz, dollary=d, vremya_s=vremya, pasport={'gen': gen}, popytki=popytki, chisla={**sovm, 'dollary': d})
            continue
        dst = tovar.novyj_put('glb_syroy')
        try:
            if put == 'mv':
                turn_mv(glb, dst)
            else:
                shutil.copyfile(glb, dst)
        except (ValueError, OSError, KeyError, struct.error) as e:
            res[nomer] = K.Rezultat(status='ne_provereno', prichina=f'GLB получен, но не обработан: {type(e).__name__}: {str(e)[:150]}', dollary=d, pasport={'gen': gen}, popytki=popytki)
            continue
        res[nomer] = K.Rezultat(status='proshla', vyhod={'glb_syroy': dst}, dollary=d, vremya_s=vremya, pasport={'gen': gen}, popytki=popytki,
                                chisla={**sovm, 'dollary': d, 'put': put, 'sha_glb_syroy': K.sha_fayla(dst)[:16], 'fotografij': x['n_foto'], 'paket': len(spisok)})
    if not pogashena:
        for r in res.values():
            r.chisla['ne_pogashena'] = True
    if na_clore(dop):
        for r in res.values():
            r.dollary_clore = r.dollary
    return res


bez_mashiny = KD.est                                                            # run.py: таким товарам ни --suho, ни потолок денег не помеха


def run_paket(tovary: list, kontekst: K.Kontekst) -> dict:
    """Пачка (совет 92, P1-А): все переданные товары — одним запуском на прогретой машине. → {номер: Rezultat}; запись `gen` у КАЖДОГО.
    Товары с одинаковыми путём и зерном идут вместе (`--skus` со всеми); пачки по `paket.max` (20) поровну, до `paket.grupp` (4) пачек одновременно.
    Денежных пределов на товар и пачку нет (TG 6234): пачке идёт её доля остатка прогона; деньги пачки делятся по товарам по сводке."""
    dop = kontekst.dop or {}
    try:
        clore = na_clore(dop)
    except ValueError as e:
        return {t.nomer: K.ne_provereno(str(e)) for t in tovary}
    rez, gotovye = {}, []
    for t in tovary:
        x = _podgotovit(t, kontekst)
        if isinstance(x, K.Rezultat):
            rez[t.nomer] = x
        else:
            gotovye.append(x)
    gruppy: dict = {}
    for x in gotovye:
        gruppy.setdefault((x['put'], x['variant'], x['seed']), []).append(x)
    # Clore: своя оплата развёртывания на каждый заказ — клетка делится только на число машин конвейера (`clore_mashin`), не по paket.max
    zadaniya = [porciya for lst in gruppy.values() for porciya in (porcii_clore(lst, dop) if clore else _porcii(lst, dop))]
    vsego = sum(len(p) for p in zadaniya) or 1
    ostatok = max(kontekst.ostatok(), 0.0)

    paralleli = int((dop.get('paket') or {}).get('grupp', PARALLELI))
    svobodnye = None
    if clore:
        paralleli = clore_mashin(dop)
    if not clore and isinstance(dop.get('gen_reuse'), list):   # готовые группы списком: каждая пачка берёт свободную и возвращает — две пачки на одной машине не окажутся, чужую не возьмём
        svobodnye = queue.Queue()
        for g in dop['gen_reuse']:
            svobodnye.put(g)
        paralleli = min(paralleli, len(dop['gen_reuse']))

    def odno(i_p):
        i, p = i_p
        potolok = ostatok * len(p) / vsego                  # доля остатка; потолка нет — бесконечность (TG 6234)
        if clore:
            potolok = potolok_clore(potolok, ostatok / max(1, min(paralleli, len(zadaniya))), kontekst.clore_platno)   # одновременные заказы вместе не выходят за остаток
        gruppa = svobodnye.get() if svobodnye else None
        try:
            return _zapustit(i, p, kontekst, potolok, gruppa=gruppa)
        except Exception as e:  # noqa: BLE001 — сбой одной пачки не роняет остальные
            return {x['nomer']: K.ne_provereno(f'пачка не запущена: {type(e).__name__}: {str(e)[:150]}') for x in p}
        finally:
            if gruppa:
                svobodnye.put(gruppa)
    if zadaniya:
        with ThreadPoolExecutor(max_workers=max(1, min(paralleli, len(zadaniya)))) as ex:
            for r in ex.map(odno, list(enumerate(zadaniya))):
                rez.update(r)
    return rez


def run(tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    """Один товар = пачка из одного (тот же код)."""
    return run_paket([tovar], kontekst)[tovar.nomer]


def _delit_dengi(vsego: float, jobs: list, nomera: list) -> dict:
    """Деньги пачки по товарам: у задания есть своя оценка — берём её; иначе поровну между товарами пачки (сводка отдаёт сумму группы)."""
    sobstv = {}
    for j in jobs:
        sku = j.get('sku')
        if sku in nomera and j.get('cost_usd_est') is not None:
            sobstv[sku] = sobstv.get(sku, 0.0) + float(j['cost_usd_est'])
    if len(sobstv) == len(nomera):
        return {n: round(v, 4) for n, v in sobstv.items()}
    dolya = round(vsego / max(1, len(nomera)), 4)
    return {n: dolya for n in nomera}


def _vnimanie(zadaniya: list) -> str:
    """Строка паспорта «внимание», если форму посчитали запасным вниманием (worker_trellis `d3d_zapasnoe_vnimanie`); обычный товар — пусто."""
    for j in zadaniya:
        prichina = (j.get('metrics') or {}).get('vnimanie')
        if prichina:
            return f'запасное sdpa, {prichina}'
    return ''


def _tovar_zadaniya(j: dict, nomer: str, k: str) -> bool:
    return j.get('sku') == nomer or str(j.get('job_id', '')).startswith(k)


def _graf_sha() -> str:
    try:
        import trellis_trial as TT
        g = TT.worker_graph()
        return TT.graph_canon_sha(g) if g else 'neizvestno'
    except Exception:  # noqa: BLE001
        return 'neizvestno'


def _najti_glb(out: str, k: str, put: str, seed: int = SEED, vid: str = '') -> str | None:
    if put == 'mv':
        p = os.path.join(out, f'{k}-1024-{seed}-0.glb')
        return p if os.path.isfile(p) else None
    got = sorted(glob.glob(os.path.join(out, f'{k}-1024-*-tex*.{vid}.glb' if vid else f'{k}-1024-*-tex*.glb')))
    return got[0] if got else None


def _stroka_prichin(log: str, svodki: list) -> None:
    """Сводка «pull_slow ×N, no_machine ×N, net_lost ×N» — одной строкой в лог пакета (T-20261212-17, п.5); сбой записи шаг не роняет."""
    try:
        if SALAD_DIR not in sys.path:
            sys.path.append(SALAD_DIR)
        import kit_driver as KD
        with open(log, 'a', encoding='utf-8') as f:
            f.write('stopped_by: ' + KD.stopped_by_line([s.get('stopped_by') for s in svodki]) + '\n')
    except Exception:  # noqa: BLE001 — сводка справочная
        pass


_ISKLYUCHENIE = re.compile(r'^(?:[A-Za-z_][\w.]*\.)?[A-Za-z_]\w*(?:Error|Exception|Interrupt|Exit)\b.*$')
_SET = re.compile(r'urlerror|name resolution|connectionerror|connection reset|connection refused|gaierror|ssl|remotedisconnected|timed out|temporary failure', re.I)
KODY_GEN = ('net_mashiny', 'set', 'taimaut', 'net_fajla', 'uvatlas', 'oom_ram', 'oom_gpu', 'shape_changed', 'cuda', 'other', 'drajver_upal', 'drajver_bez_svodki', 'gruppa_upala', 'otkaz_drajvera', 'neizvestno')


def _isklyuchenie_iz_loga(log: str) -> str:
    """Последняя строка-исключение из хвоста лога драйвера группы («urllib.error.URLError: <urlopen error …>»); нет — ''."""
    try:
        with open(log, 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 12000))
            tail = f.read().decode('utf-8', errors='replace').splitlines()
    except OSError:
        return ''
    for line in reversed(tail):
        if _ISKLYUCHENIE.match(line.strip()):
            return line.strip()[:200]
    return ''


def _klass_oshibki(err: str) -> str:
    """Код по тексту ошибки задания, когда сводка не дала fail_class (те же категории, что trellis_trial.classify_failure, плюс таймаут)."""
    low = err.lower()
    if 'uvatlas' in low:
        return 'uvatlas'
    if re.search(r'(код|returncode|exit code|rc)\s*[=:]?\s*(-9|137)\b', low) or (re.search(r'\bkilled\b', low) and re.search(r'(?<![\w.-])(-9|137)(?![\w.])', low)):
        return 'oom_ram'
    if 'out of memory' in low or 'outofmemory' in low:
        return 'oom_gpu'
    if re.search(r'таймаут|timeout|timed out|не дождал', low):
        return 'taimaut'
    if 'cuda' in low:
        return 'cuda'
    return 'other'


def _prichina_kod(svodki: list, jobs: list, rc, log: str, nomer: str | None = None) -> tuple[str, str]:
    """Почему форма от машины не получена → (код, текст «код: …»). Код — из словаря `povtor.PRICHINY` (шаг gen: net_mashiny, set, taimaut, net_fajla) или класс отказа
    задания (`trellis_trial.FAIL_CLASSES`: uvatlas, oom_ram, oom_gpu, shape_changed, cuda, other); «причина не указана» больше не бывает (c6, 12.12: 24 из 75 без причины).
    Порядок: свой отказ товара в сводке (by_sku / jobs) → группа остановлена по причине (stopped_by) → исключение из лога драйвера → не дошла до запуска → прочее."""
    konec = f'(код выхода {rc}); лог {log}'
    if not svodki:
        isk = _isklyuchenie_iz_loga(log)
        kod = 'set' if isk and _SET.search(isk) else 'drajver_bez_svodki'
        return kod, f'{kod}: форма не получена — драйвер не оставил сводки{": " + isk if isk else ""} {konec}'
    po_sku = {}
    for sv in svodki:
        po_sku.update(sv.get('by_sku') or {})
    moj = po_sku.get(nomer) if nomer else None
    zad = [j for j in jobs if j.get('error') or j.get('status') == 'failed']
    if moj and moj.get('status') == 'failed':
        kod = moj.get('fail_class') or 'other'
        return kod, f'{kod}: форма не получена — задание {moj.get("job_id")}: {str(moj.get("error"))[:200]} {konec}'
    if zad:
        j = zad[0]
        err = str(j.get('error') or j.get('status'))[:200]
        kod = j.get('fail_class') or _klass_oshibki(err)
        return kod, f'{kod}: форма не получена — задание {j.get("job_id")}: {err} {konec}'
    sb = next((sv.get('stopped_by') for sv in svodki if sv.get('stopped_by')), None)
    ne_zapushcheno = bool(moj and moj.get('status') == 'not_run') or sum((sv.get('fail_classes') or {}).get('not_run', 0) for sv in svodki) > 0
    isk = _isklyuchenie_iz_loga(log)
    if sb == 'stopped_outside':
        return 'net_mashiny', f'net_mashiny: не дошёл: машины погашены; форма не получена — группа остановлена: {sb}{", до запуска не дошла" if ne_zapushcheno else ""} {konec}'
    if sb and sb != 'done':
        return 'net_mashiny', f'net_mashiny: форма не получена — группа остановлена: {sb}{", до запуска не дошла" if ne_zapushcheno else ""} {konec}'
    if ne_zapushcheno:
        kod = 'set' if isk and _SET.search(isk) else 'gruppa_upala'
        return kod, f'{kod}: форма не получена — группа остановилась, задание не запускалось{": " + isk if isk else ""} {konec}'
    if sb == 'done':
        return 'net_fajla', f'net_fajla: форма не получена — группа закончила работу, GLB товара в выходе нет {konec}'
    return 'neizvestno', f'neizvestno: форма не получена — сводка без причины{": " + isk if isk else ""} {konec}'


def _prichina(svodki: list, jobs: list, rc, log: str, nomer: str | None = None) -> str:
    return _prichina_kod(svodki, jobs, rc, log, nomer)[1]
