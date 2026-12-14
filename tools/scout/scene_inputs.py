#!/usr/bin/env python3
"""ВХОДЫ КАДРА, КОТОРЫХ НЕТ В СНИМКЕ (T-20261118-09/1, решение директора 18.11): хеши ФАЙЛОВ, которые сцена читает с диска или с сайта.
Кадр и подготовленная сцена зависят не только от расстановки, но и от содержимого файлов: меш товара (GLB), картинки окружения и материалов,
фото-текстуры (ковёр, картины). Раньше ключ их не видел — правка файла при том же `sid`/имени отдавала старые кадры. `render_snapshot.canonicalize`
кладёт эти хеши в `brief` (а значит в `scene_hash`): перегенерация меша или замена картинки сдвигает ключ только тех комнат, где они стоят.

  mesh_sha(sid)        sha256 GLB меша товара. Источники по порядку: кэш мешей сервиса (`SCENE3D_CACHE` / `rules/dev-tmp.json`) →
                       галерея `~/scout-scenes/mesh-pilot-gallery/<sid>/model.glb` (то же, что отдаёт сайт). Файла нет (кэш вытеснил старые) —
                       ПОСЛЕДНИЙ ИЗВЕСТНЫЙ хеш из индекса `~/scout-cache/scene-inputs-sha.json`: иначе вытеснение из кэша сдвигало бы ключ и
                       перерисовывало (за деньги) комнату, где ничего не менялось. Нигде нет — '' (в контейнере прода дисков мешей нет: ключ не зависит от них).
  env_sha()            одним хешем: `public/flat3d/{env,materials,plants}` и `public/scene/views` — окружение, материалы отделки, растения
                       (их сцена берёт с диска этой копии репо, `demo_scene_dump.mjs`). Нет папки — ''.
  img_sha(rel)         файл `img/…` витрины (фото товара: ковёр, картины) в `DEMO_LOCAL_DIR` (по умолчанию `~/scout-scenes/flat215-demo`); нет — ''.

Хеш файла кэшируется в памяти по (путь, размер, время) — повторный заказ ничего не читает с диска. Всё из окружения (`SCENE_INPUTS_*`) — для тестов.
"""
import hashlib
import json
import os
import shutil
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
_LOCK = threading.Lock()
_MEMO: dict = {}          # путь → ((размер, mtime_ns), sha)
_FULL_MEMO: dict = {}     # то же, полный sha256
_INDEX: dict | None = None
_ENV_MEMO: dict = {}
_REG: dict = {}           # реестр мешей: путь → (mtime_ns, записи)
_MISS: dict = {}          # sid → (отпечаток реестра, когда): сайт не отдал новую модель — не спрашиваем заново на каждом вызове
FETCH_TIMEOUT_S, MISS_S = 15, 600


def _public() -> str:
    return os.environ.get('SCENE_INPUTS_PUBLIC') or os.path.join(REPO, 'public')


def _index_path() -> str:
    return os.environ.get('SCENE_INPUTS_INDEX') or os.path.expanduser('~/scout-cache/scene-inputs-sha.json')


def _mesh_cache_dir() -> str:
    env = os.environ.get('SCENE3D_CACHE')
    if env:
        return env
    try:
        cfg = json.load(open(os.path.join(HERE, 'rules', 'dev-tmp.json'), encoding='utf-8'))
        disk = os.path.expanduser(cfg.get('mesh3d_cache_dir') or '')
        if disk and os.path.isdir(os.path.dirname(disk)):
            return disk
    except (OSError, ValueError):
        pass
    return '/tmp/mesh3d-cache'


def _gallery_dir() -> str:
    return os.environ.get('SCENE_INPUTS_GALLERY') or os.path.expanduser('~/scout-scenes/mesh-pilot-gallery')


def demo_dir() -> str:
    return os.environ.get('DEMO_LOCAL_DIR') or os.path.expanduser('~/scout-scenes/flat215-demo')


def file_sha(path: str) -> str:
    """sha256 файла (короткий, 16 знаков); нет файла — ''. Память по (размер, время изменения)."""
    try:
        st = os.stat(path)
    except OSError:
        return ''
    sig = (st.st_size, st.st_mtime_ns)
    with _LOCK:
        hit = _MEMO.get(path)
        if hit and hit[0] == sig:
            return hit[1]
    h = hashlib.sha256()
    try:
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
    except OSError:
        return ''
    sha = h.hexdigest()[:16]
    with _LOCK:
        _MEMO[path] = (sig, sha)
    return sha


def full_sha(path: str) -> str:
    """Полный sha256 файла (64 hex); нет файла — ''. Память по (размер, время изменения) — отдельная от `file_sha` (тот отдаёт 16 знаков). Для ключа кадра v2 (`render_input.py`)."""
    try:
        st = os.stat(path)
    except OSError:
        return ''
    sig = (st.st_size, st.st_mtime_ns)
    with _LOCK:
        hit = _FULL_MEMO.get(path)
        if hit and hit[0] == sig:
            return hit[1]
    h = hashlib.sha256()
    try:
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
    except OSError:
        return ''
    sha = h.hexdigest()
    with _LOCK:
        _FULL_MEMO[path] = (sig, sha)
    return sha


def published_sha(sid: str) -> str:
    """Отпечаток ОПУБЛИКОВАННОЙ модели из реестра мешей (`data/flat3d/runtime-meshes.json`, `src_sha` = исходник + рецепт) — тот же, что стоит в `?v=` у 3D; нет записи — ''."""
    p = os.environ.get('SCENE_INPUTS_RUNTIME') or os.path.join(REPO, 'data', 'flat3d', 'runtime-meshes.json')
    try:
        mt = os.stat(p).st_mtime_ns
        with _LOCK:
            hit = _REG.get(p)
        if not hit or hit[0] != mt:
            with open(p, encoding='utf-8') as f:
                hit = (mt, json.load(f).get('meshes') or {})
            with _LOCK:
                _REG[p] = hit
    except (OSError, ValueError, AttributeError):
        return ''
    return str((hit[1].get(sid) or {}).get('src_sha') or '')


def _fetch(sid: str, tmp: str) -> bool:
    """Модель с сайта (машина без галереи): тот же адрес, что у загрузки службы."""
    base = os.environ.get('MESH_HTTP', 'https://remont-lab.online/test/mesh-pilot10')
    try:
        req = urllib.request.Request(f'{base}/{sid}/model.glb', headers={'User-Agent': 'remlab-build'})
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as r, open(tmp, 'wb') as f:
            shutil.copyfileobj(r, f)
        return os.path.getsize(tmp) > 1000
    except (OSError, ValueError):
        return False


def sync_mesh(sid) -> None:
    """МОДЕЛЬ СМЕНИЛАСЬ — КЭШ БЕРЁТ НОВУЮ (директор 14.12: кэш сам не перекачивался никогда, снимок рисовал старую модель). «Новая в 3D» = «новая на снимке»:
    у модели есть запись в реестре мешей — кэш следит за её отпечатком (отметка `<sid>.reg` рядом с файлом; сменился — берём заново: галерея, нет её — сайт),
    непубликованное из галереи не берём. Порядок публикации — сперва галерея, потом реестр: `src_sha` считается из файла галереи
    (`tools/assets/runtime_mesh.py:fetch_source`). Сайт такого порядка не обещает: отметку ставим, только если с него пришёл другой файл;
    не пришёл — не спрашиваем `MISS_S`. Записи нет (3D грузит исходник) — следим за галереей: размер и sha. В кэше модели нет — ничего не делаем."""
    sid = str(sid or '')
    if not sid or '/' in sid or sid.startswith('.'):
        return
    src, dst = os.path.join(_gallery_dir(), sid, 'model.glb'), os.path.join(_mesh_cache_dir(), sid + '.glb')
    if not os.path.isfile(dst):
        return
    tmp, mark = f'{dst}.tmp-{os.getpid()}-{threading.get_ident()}', dst[:-4] + '.reg'
    reg = published_sha(sid)
    try:
        have_src = os.path.isfile(src) and os.path.getsize(src) > 1000
        if reg:
            if os.path.isfile(mark):
                with open(mark, encoding='utf-8') as f:
                    if f.read() == reg:
                        return
        elif not have_src:
            return
        if have_src:
            if os.path.getsize(src) != os.path.getsize(dst) or file_sha(src) != file_sha(dst):
                shutil.copyfile(src, tmp)
                os.replace(tmp, dst)
        else:
            miss = _MISS.get(sid)
            if miss and miss[0] == reg and time.monotonic() - miss[1] < MISS_S:
                return
            if not _fetch(sid, tmp) or (os.path.getsize(tmp) == os.path.getsize(dst) and file_sha(tmp) == file_sha(dst)):
                _MISS[sid] = (reg, time.monotonic())        # сеть молчит или отдаёт прежний файл — старая модель и без отметки: повторим позже
                if os.path.exists(tmp):
                    os.remove(tmp)
                return
            os.replace(tmp, dst)
        if reg:
            with open(mark, 'w', encoding='utf-8') as f:
                f.write(reg)
    except OSError:
        pass
    finally:
        if os.path.isfile(tmp):
            os.remove(tmp)


def mesh_file(sid) -> str | None:
    """Путь GLB меша для СЛУЖБЫ (вход комнаты и ключ кадра): сперва сверка кэша с реестром мешей (`sync_mesh`), затем `mesh_path`."""
    sync_mesh(sid)
    return mesh_path(sid)


def mesh_path(sid) -> str | None:
    """Путь GLB меша КАК ЕСТЬ — как его берёт дампер (`demo_scene_dump.mjs`): кэш мешей, затем галерея. Без «последнего известного» хеша из индекса: нет файла — None.
    Это путь ГЕРМЕТИЧНОГО ВЫГРУЗЧИКА: сверку с реестром служба уже сделала, когда считала вход, и в ключ вошёл сверенный файл. Выгрузчику реестр и отметки `.reg`
    читать нельзя (авария 14.12: каждый новый кадр падал `inputs_undeclared`), а менять файл после его хеша — тем более."""
    sid = str(sid or '')
    if not sid or '/' in sid or sid.startswith('.'):
        return None
    for p in (os.path.join(_mesh_cache_dir(), sid + '.glb'), os.path.join(_gallery_dir(), sid, 'model.glb')):
        if os.path.isfile(p) and os.path.getsize(p) > 1000:
            return p
    return None


def img_file(rel) -> str | None:
    rel = str(rel or '').lstrip('/')
    if not rel or '..' in rel.split('/'):
        return None
    p = os.path.join(demo_dir(), rel)
    return p if os.path.isfile(p) else None


def public_file(rel) -> str | None:
    """Файл `public/<rel>` (материалы, окружение, виды, растения)."""
    rel = str(rel or '').lstrip('/')
    if not rel or '..' in rel.split('/'):
        return None
    p = os.path.join(_public(), rel)
    return p if os.path.isfile(p) else None


def _load_index() -> dict:
    global _INDEX
    if _INDEX is None:
        try:
            _INDEX = json.load(open(_index_path(), encoding='utf-8'))
            if not isinstance(_INDEX, dict):
                _INDEX = {}
        except (OSError, ValueError):
            _INDEX = {}
    return _INDEX


def _save_index() -> None:
    try:
        p = _index_path()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = f'{p}.tmp-{os.getpid()}-{threading.get_ident()}'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(_INDEX, f, ensure_ascii=False, sort_keys=True)
        os.replace(tmp, p)
    except OSError:
        pass


def mesh_sha(sid) -> str:
    sid = str(sid or '')
    if not sid or '/' in sid or sid.startswith('.'):
        return ''
    sync_mesh(sid)                                        # новая модель → новый хеш → новый ключ кадра: старый готовый снимок не вернётся
    for p in (os.path.join(_mesh_cache_dir(), sid + '.glb'), os.path.join(_gallery_dir(), sid, 'model.glb')):
        if os.path.isfile(p) and os.path.getsize(p) > 1000:      # как `_scene3d_glb`: огрызок меньше 1 КБ — не меш
            sha = file_sha(p)
            if sha:
                with _LOCK:
                    idx = _load_index()
                    if idx.get(sid) != sha:
                        idx[sid] = sha
                        _save_index()
                return sha
    with _LOCK:
        return str(_load_index().get(sid) or '')


ENV_TTL_S = 20.0           # обход ~300 файлов — не на каждый заказ; правка картинки подхватывается за секунды, не мгновенно


def env_sha() -> str:
    root = _public()
    with _LOCK:
        hit = _ENV_MEMO.get(root)
    if hit and time.time() - hit[0] < ENV_TTL_S:
        return hit[1]
    sha = _env_sha(root)
    with _LOCK:
        _ENV_MEMO[root] = (time.time(), sha)
    return sha


def _env_sha(root: str) -> str:
    parts = []
    for sub in ('flat3d/env', 'flat3d/materials', 'flat3d/plants', 'scene/views'):
        base = os.path.join(root, sub)
        for dp, dn, fs in os.walk(base):
            dn.sort()
            for f in sorted(fs):
                p = os.path.join(dp, f)
                parts.append(f'{os.path.relpath(p, root)}:{file_sha(p)}')
    if not parts:
        return ''
    return hashlib.sha256('\n'.join(parts).encode()).hexdigest()[:16]


def img_sha(rel) -> str:
    """`rel` — путь фото товара как в данных (`img/<файл>` без ведущего слэша); защита от выхода из папки."""
    rel = str(rel or '').lstrip('/')
    if not rel or '..' in rel.split('/'):
        return ''
    return file_sha(os.path.join(demo_dir(), rel))


# ——— разворот мешей (`orient.json` прода): живой файл сайта → закреплённая копия на диске → в входе комнаты (T-20261118-04/17/1)
ORIENT_URL = os.environ.get('RENDER_ORIENT_URL') or 'https://remont-lab.online/test/mesh-pilot10/orient.json'
ORIENT_TTL_S = float(os.environ.get('RENDER_ORIENT_TTL_S', '300'))
_ORIENT: dict = {'t': 0.0, 'data': None}


def orient_path() -> str:
    return os.environ.get('SCENE_INPUTS_ORIENT') or os.path.expanduser('~/scout-cache/orient-prod.json')


def orient_table(fetch: bool = True) -> dict | None:
    """Таблица `sid → запись разворота` прода. Вход комнаты закрепляет из неё записи своих мешей (`render_input.build`), Python-выгрузчик читает ТОЛЬКО закреплённое:
    живой файл сайта в герметичном режиме не читается. Копия на диске освежается не чаще `ORIENT_TTL_S` (сеть не доступна — берётся последняя копия); нет ни того, ни другого — None
    (комната не заказывается: раньше выгрузчик молча считал «разворотов нет» и рисовал мебель не тем боком)."""
    with _LOCK:
        if _ORIENT['data'] is not None and time.time() - _ORIENT['t'] < ORIENT_TTL_S:
            return _ORIENT['data']
    path = orient_path()
    data = None
    if fetch and os.environ.get('RENDER_ORIENT_FETCH', '1') != '0':
        try:
            import urllib.request
            raw = urllib.request.urlopen(ORIENT_URL, timeout=10).read()
            data = json.loads(raw)
            if isinstance(data, dict) and data:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp = f'{path}.{os.getpid()}.tmp'
                with open(tmp, 'wb') as f:
                    f.write(raw)
                os.replace(tmp, path)
            else:
                data = None
        except Exception:  # noqa: BLE001 — сайт недоступен: берём последнюю копию
            data = None
    if data is None:
        try:
            data = json.load(open(path, encoding='utf-8'))
            data = data if isinstance(data, dict) and data else None
        except (OSError, ValueError):
            data = None
    with _LOCK:
        _ORIENT.update(t=time.time(), data=data)
    return data
