"""Воркер задания: HTTP-эндпоинт, который дёргает Job Queue SaladCloud.

Очередь Salad устроена так: контейнер поднимает порт, платформа кладёт задания в очередь и
сама разносит их по живым нодам с ретраями. Наше дело — отвечать на /health честно (иначе
битая нода продолжит получать задания) и делать задание идемпотентно (иначе ретрай после
прерывания сожжёт GPU второй раз на уже готовый товар).

Формат задания — строка из `mesh-pilot-sample.json`:
  {"sku","mid","eid","role","image_url","dims_cm",...,"seeds":[0]}
На каждый seed ставится ОТДЕЛЬНОЕ задание — так повтор на трёх seed не превращается в одно
длинное задание, которое прерывание убивает целиком.

  ОТЛАДКА ЛОКАЛЬНО (на арендованной карте):
    docker run --gpus all -p 8000:8000 --env-file .env remlab/mesh-hunyuan:cu121
    curl -X POST localhost:8000/generate -d @job.json -H 'Content-Type: application/json'
"""
import base64
import hashlib
import io
import json
import os
import shutil
import socket
import ssl
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request

from fastapi import FastAPI, HTTPException
from PIL import Image

import manifest as M
import pipeline as P
import preprocess as PRE
import storage as S

app = FastAPI()
STARTED = time.time()
# Режим ноды: mask_only — только оценка фото (/assess), Hunyuan в VRAM не поднимается.
# Определение ПОТЕРЯЛОСЬ при слиянии 29.08: поток прогрева умирал на NameError между двумя
# try, молча — нода вечно `warm=false` при живом порте. Отсюда же правило ниже: тело прогрева
# обёрнуто целиком, а warm ставится в finally.
MASK_ONLY = os.environ.get('MASK_ONLY', '0') == '1'
STATE = {'warm': False, 'phase': 'warming', 'done': 0, 'failed': 0, 'skipped': 0, 'gpu_seconds': 0.0}
# Задания в работе по job_id (04.09, Codex): обрыв SSH посреди генерации оставлял воркер считать,
# а отправитель, не видя маркера, мог прислать /generate второй раз — двойная оплата GPU.
# Теперь второй заход спрашивает `GET /job/<id>` и ждёт, а повторный /generate того же id
# получает 409, пока первый не закончил.
_INFLIGHT: set = set()
_INFLIGHT_LOCK = threading.Lock()

# МАШИНА ОТРЕЗАНА ОТ НАШЕГО СЕРВЕРА (06.11, T-20261106-85): машина 9a144255 прогрелась, а вход с `remont-lab.online/test/`
# рвался `Connection reset by peer` 4 раза из 4 и на повторе задания; до Caddy запросы не дошли (журнал пуст, fail2ban
# режет только ssh). Так же 05.09 машина mesh-low-4 не выгрузила меш в `/mesh-sink`. С такой машины не уйдёт и
# результат, поэтому: (1) прогрев кончается проверкой приёмника — не достаёт, машина не `ready` и заданий не берёт;
# (2) вход упал сетью (не HTTP-ответом) — тот же опрос приёмника; не достаёт — виновата машина (`CUT_OFF` в ошибке →
# `node_health.classify` = node: повтор на другой, товар не винить), и машина снимается с готовности.
CUT_OFF = 'node/cut_off'
SINK_HEALTH_PAUSES = (0, 5, 10)        # три попытки за ~15 с: разовый сбой сети не выводит машину из строя
_NET_ERRORS = (urllib.error.URLError, ConnectionError, TimeoutError, socket.timeout, ssl.SSLError)


def sink_reachable(timeout: float = 15) -> tuple[bool, str]:
    """Достаёт ли машина до НАШЕГО приёмника: GET `MESH_SINK_URL/health` (без ключа). Любой HTTP-ответ — сеть есть.
    Приёмник не наш (`STORAGE_BACKEND` не http) или адреса нет (локальная отладка) — проверять нечего, True."""
    base = os.environ.get('MESH_SINK_URL', '').rstrip('/')
    if not base or S.BACKEND != 'http':
        return True, ''
    last = ''
    for pause in SINK_HEALTH_PAUSES:
        if pause:
            time.sleep(pause)
        try:
            req = urllib.request.Request(base + '/health', headers={'User-Agent': 'remlab-mesh/1.0'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                r.read()
            return True, ''
        except urllib.error.HTTPError:
            return True, ''                # сервер ответил: TCP и TLS до него у машины работают
        except Exception as e:  # noqa: BLE001 — сеть, TLS, таймаут: следующая попытка
            last = f'{type(e).__name__}: {str(e)[:160]}'
    return False, last


def input_failed(sku, e: Exception, label: str = '') -> dict:
    """Ответ `input_failed`. Сбой входа СЕТЬЮ (не HTTP-ответ сервера) — опрос приёмника: не достаёт и до него — машина
    отрезана: ошибка с `CUT_OFF`, машина снимается с готовности (`/ready` 503, `/generate` 503 — очередь отдаст задания
    другим, раздатчик пересадит её по потере готовности)."""
    msg = f'{label}{str(e)[:280]}'
    if isinstance(e, _NET_ERRORS) and not isinstance(e, urllib.error.HTTPError):
        ok, why = sink_reachable()
        if not ok:
            STATE['warm'] = False
            STATE['phase'] = 'failed'
            STATE['warmup_error'] = f'{CUT_OFF}: приёмник недоступен ({why})'
            return {'sku': sku, 'status': 'input_failed', 'error': f'{CUT_OFF}: {msg} · приёмник: {why}'[:400]}
    return {'sku': sku, 'status': 'input_failed', 'error': msg}


@app.get('/health')
def health():
    """ЖИВ ли процесс — всегда 200. Прогрет ли — в теле, поле `warm`.

    Раньше здесь отдавался 503 до конца прогрева, и это стоило нам ноды: у проверки
    готовности Salad бюджет ограничен (задержка максимум 1200с), а старт занимает ~35 минут
    (только веса качаются 32). Проверка исчерпывала лимит отказов раньше, чем воркер
    прогревался, и инстанс НАВСЕГДА помечался неготовым при живом и здоровом сервисе —
    шлюз отдавал 503 наружу (поймано 28.08).

    Гейт перенесён туда, где он и должен быть: задания отклоняет `/generate`, а отправщик
    их штатно повторяет. Раздачей всё равно управляем мы, а не платформа.
    """
    return {'ok': True, 'uptime_s': round(time.time() - STARTED), **STATE}


@app.get('/ready')
def ready():
    """200 — только когда прогрев ПРОШЁЛ. `/health` остаётся 200 всегда (контракт с платформой,
    см. выше); а «готов ли брать задания» — отдельный ответ, честный (04.09)."""
    if STATE.get('phase') == 'ready':
        return {'ok': True, 'phase': 'ready', 'inflight': len(_INFLIGHT)}
    raise HTTPException(503, f'phase={STATE.get("phase")}: {(STATE.get("warmup_error") or "")[-200:]}')


@app.get('/job/{jid}')
def job_state(jid: str):
    """`inflight` — считается сейчас (отправитель ждёт, не шлёт заново); `unknown` — этот воркер
    о таком не знает (не начиналось или уже сдано — смотри `already_done` на приёмнике)."""
    with _INFLIGHT_LOCK:
        return {'job_id': jid, 'state': 'inflight' if jid in _INFLIGHT else 'unknown'}


@app.on_event('startup')
def start_warmup():
    """Прогрев уходит в ФОНОВЫЙ поток — иначе сервер не слушает порт.

    Обработчик запуска выполняется ДО того, как uvicorn начнёт принимать соединения. Пока в
    нём качались веса (32 минуты), порт 8000 не отвечал никому: платформа видела инстанс
    неготовым, шлюз отдавал 503 наружу, нода тарифицировалась и не работала (поймано на живой
    ноде 29.08: `/opt/weights` рос, процесс жил, а localhost:8000 давал connection refused).
    Перенос гейта в `/generate` тут не помогал — отвечать было нечему.

    Теперь порт слушается сразу: `/health` честно говорит `warm=false`, `/generate` отдаёт
    503, отправщик ждёт. Платформа считает ноду живой, и она попадает в балансировку.
    """
    threading.Thread(target=warmup, daemon=True).start()


def warmup():
    """Один прогревочный прогон на синтетической картинке: компиляция ядер и загрузка весов
    не должны попасть в замер первого настоящего задания.

    ВСЁ тело — в одном try, warm ставится в finally. Урок 29.08: одна строка между двумя
    try (NameError на потерянном имени) убила поток молча, и нода вечно осталась «греющейся»
    при живом порте. Теперь любой сбой прогрева виден в warmup_error, а нода всё равно
    открывается: настоящие задания упадут ГРОМКО и покажут причину, это лучше вечного 503.
    """
    try:
        import fetch_weights
        STATE['weights'] = fetch_weights.ensure()   # пусто, если веса вшиты в образ
        STATE['mode'] = 'mask_only' if MASK_ONLY else 'generate'
        if MASK_ONLY:
            # Прогрев генератора здесь был бы прямым вредом: он поднял бы Hunyuan в VRAM ради
            # режима, в котором тот не нужен, и съел бы весь смысл дешёвого прохода.
            # Но готовность нужна: без `phase=ready` проба `/ready` вечно 503, и очередь не отдаст ни одного задания
            # (T-20261119-104: режим был объявлен 29.08 и ни разу не поднимался). Грузим ТОЛЬКО BiRefNet и гоняем его на
            # синтетическом кадре — компиляция ядер не должна попасть в замер первого настоящего фото.
            t0 = time.time()
            PRE.cutout(Image.new('RGB', (512, 512), (200, 180, 160)))
            STATE['warmup_s'] = round(time.time() - t0, 1)
            STATE['warm'] = True
            STATE['phase'] = 'ready'
            return
        t0 = time.time()
        # RGBA, а не RGB: контракт входа — альфа И ЕСТЬ маска товара. На сером RGB форма
        # возвращает None, и прогрев падает — компиляцию ядер оплатило бы первое задание.
        img = Image.new('RGBA', (512, 512), (0, 0, 0, 0))
        from PIL import ImageDraw
        ImageDraw.Draw(img).ellipse((128, 128, 384, 384), fill=(200, 180, 160, 255))
        with tempfile.TemporaryDirectory() as d:
            P.generate(img, d, seed=0, params={'num_inference_steps': 5,
                                               'octree_resolution': 128})
        ok, why = sink_reachable()          # отрезанная от приёмника машина не сдаст ни одного меша — не берём задания
        if not ok:
            raise RuntimeError(f'{CUT_OFF}: приёмник недоступен с машины ({why})')
        STATE['warmup_s'] = round(time.time() - t0, 1)
        STATE['warm'] = True
        STATE['phase'] = 'ready'
    except Exception:  # noqa: BLE001 — причина в warmup_error; порт живёт, но задания не берём
        STATE['warmup_error'] = traceback.format_exc()[-800:]
        # 04.09: раньше warm ставился в finally и после провала — «тёплая» нода с мёртвыми
        # моделями часами стояла оплаченной (03.09: 225 и 169 минут). Теперь warm=False и
        # phase=failed: отправитель видит это в /health и снимает ноду.
        STATE['warm'] = False
        STATE['phase'] = 'failed'


@app.post('/assess')
def assess(job: dict):
    """Оценка пригодности фото: вырезка, измерения, вердикт. Меш не генерируется.

    Отдаём измерения ЦЕЛИКОМ, а не только вердикт: пороги пригодности ещё калибруются по ролям,
    и при их смене не хочется заново считать маски всему пулу.
    """
    if not job.get('image_url'):
        raise HTTPException(status_code=400, detail='нет image_url')
    t0 = time.time()
    try:
        input_hash, info = PRE.assess(job['image_url'])
    except Exception as e:  # noqa: BLE001 — мёртвое фото не должно ронять ноду
        return {'sku': job.get('sku'), 'status': 'input_failed', 'error': str(e)[:300]}
    STATE['assessed'] = STATE.get('assessed', 0) + 1
    return {'sku': job.get('sku'), 'status': 'assessed', 'source_sha': input_hash,
            'assessor_version': PRE.ASSESSOR_VERSION, 'metrics': info,
            'secs': round(time.time() - t0, 2)}


def mask_job(job: dict) -> dict:
    """РЕЖИМ `mask_only` (T-20261119-104): фото → маска BiRefNet (PNG, один канал, размер кадра) и больше ничего.

    Остальную цепочку вырезки (гибрид, связность, ореол — `cutout_sync.chain`) считает приёмная сторона у себя: правка цепочки
    не требует новой оплаты Salad, а маска хранится рядом с результатом. Ответ несёт sha256 ПОЛНЫХ байт фото — получатель
    сверяет его со своим (фото могли подменить между выборкой и скачиванием нодой). Hunyuan не трогается; сеть и `/generate`
    очереди те же, поэтому `queue_connection` группы менять не надо."""
    sku = job.get('sku')
    t0 = time.time()
    try:
        raw = PRE.fetch(job['image_url'])
        src = Image.open(io.BytesIO(raw)).convert('RGB')
        fp32 = job.get('mask_precision') == 'fp32'          # T-20261208-42 (совет 290): маска в float32, как на ядрах; без ключа — прежний fp16
        alpha = PRE.mask_fp32(src) if fp32 else PRE.cutout(src).getchannel('A')
        buf = io.BytesIO()
        alpha.save(buf, 'PNG', optimize=True)
        extra = {}
        if fp32:
            import torch
            extra = {'precision': 'fp32', 'device': torch.cuda.get_device_name(0), 'torch': torch.__version__, 'weights': PRE.weights_digest()}
    except Exception as e:  # noqa: BLE001 — мёртвое фото не должно ронять ноду; причина уходит в ответ
        STATE['failed'] += 1
        return input_failed(sku, e)
    STATE['done'] += 1
    return {'sku': sku, 'status': 'mask', 'sha256': hashlib.sha256(raw).hexdigest(), 'size': list(src.size),
            'mask_png_b64': base64.b64encode(buf.getvalue()).decode(), 'secs': round(time.time() - t0, 2), **extra}


@app.post('/generate')
def generate(job: dict):
    if not STATE['warm']:
        # 503 именно здесь: отправщик повторяет 5xx, а нода тем временем догревается.
        raise HTTPException(status_code=503, detail='прогрев не закончен')
    sku = job.get('sku')
    if not sku or not job.get('image_url'):
        raise HTTPException(status_code=400, detail='нет sku или image_url')
    if MASK_ONLY:
        return mask_job(job)
    # СТРАХОВКА КАНОНА (Codex q27): воркер пересчитывает стратегию сам и отклоняет чужое
    # ДО вырезки и GPU — новый источник заданий не сможет обойти реестр.
    try:
        import asset_strategy as AS
        if AS.strategy(job.get('role')) != 'hunyuan3d':
            return {'sku': sku, 'status': 'not_generator_eligible',
                    'strategy': AS.strategy(job.get('role')),
                    'policy_version': AS.policy_version()}
    except Exception:  # noqa: BLE001 — нет реестра в образе: работаем, фильтр у отправителя
        pass
    seed = int(job.get('seed', 0))
    params = job.get('params') or {}
    t0 = time.time()

    try:
        # Роль из задания включает точечные правки цепочки (ковёр — рост маски,
        # ваза/кашпо/статуэтка — силуэт вместо прозрачности). Без неё нода режет «вообще»,
        # и результат разойдётся с тем, что мы проверили на дев-машине.
        shape_img, paint_img, cut_rgba, input_hash, mask_info = PRE.prepare(
            job['image_url'], role=job.get('role'))
    except PRE.BadCutout as e:
        # Отдельный статус: это не сбой ноды и не мёртвое фото, а брак ВЫРЕЗКИ. Такие товары
        # надо видеть списком — они лечатся другой вырезкой, а не повтором генерации.
        STATE['bad_cutout'] = STATE.get('bad_cutout', 0) + 1
        return {'sku': sku, 'status': 'bad_cutout', 'error': str(e)[:300]}
    except Exception as e:  # noqa: BLE001 — мёртвое фото не должно ронять ноду
        STATE['failed'] += 1
        return input_failed(sku, e)

    # ТОЛЬКО ПОКРАСКА ГОТОВОЙ ФОРМЫ (план mesh-color-03, О1; T-20261106-85): `shape_url` → болванка `shape.glb` прошлого
    # прогона, стадия формы пропускается (`pipeline.generate(shape_glb=…)`). Хеш болванки — в params ДО номера задания:
    # иначе перекраска совпала бы номером с полной генерацией того же фото и приёмник отдал бы её как «уже сделано».
    shape_bytes = None
    if job.get('shape_url'):
        try:
            shape_bytes = PRE.fetch(job['shape_url'])
        except Exception as e:  # noqa: BLE001 — мёртвая ссылка на болванку = брак входа (или отрезанная машина)
            STATE['failed'] += 1
            return input_failed(sku, e, 'shape_url: ')
        if not shape_bytes or shape_bytes[:4] != b'glTF':
            STATE['failed'] += 1
            return {'sku': sku, 'status': 'input_failed', 'error': 'shape_url: не GLB (нет сигнатуры glTF)'}
        params['_shape'] = M.sha(shape_bytes)
    jid = M.job_id(sku, input_hash, params, seed)
    prefix = M.prefix(sku, jid)

    done = S.already_done(prefix)
    if done:                       # ретрай после прерывания — работа уже сделана
        STATE['skipped'] += 1
        return {'sku': sku, 'status': 'cached', 'job_id': jid, 'prefix': prefix}
    with _INFLIGHT_LOCK:
        if jid in _INFLIGHT:
            raise HTTPException(409, f'задание {jid} уже считается на этой ноде')
        _INFLIGHT.add(jid)

    work = tempfile.mkdtemp(prefix='mesh-')
    try:
        # PNG держит альфу — именно она и есть маска товара для генератора (ADR-0133).
        shape_img.save(os.path.join(work, 'input.png'))          # что видит стадия формы
        cut_rgba.save(os.path.join(work, 'cutout.png'))          # вырезка с альфой — на просмотр
        # Исходник ДО обрезки — в комплект каждой версии (владелец 30.08: «связка
        # фотка-меш», прослеживать баги вырезки). Best-effort: CDN уже отвечал секунду
        # назад, но его недоступность не должна валить задание.
        try:
            # Байты СНАЧАЛА, файл потом. Раньше файл открывался до загрузки, и оборвавшийся
            # CDN оставлял на диске пустой source.jpg: он попадал в комплект, `storage._check`
            # заворачивал весь ассет («пустой файл: source.jpg»), и УЖЕ ПОТРАЧЕННАЯ генерация
            # сгорала со статусом `failed` (01.09: так погибли 4 задания).
            _src = PRE.fetch(job['image_url'])
            if _src:
                with open(os.path.join(work, 'source.jpg'), 'wb') as _f:
                    _f.write(_src)
        except Exception:  # noqa: BLE001 — исходник вторичен, задание из-за него не роняем
            _sp = os.path.join(work, 'source.jpg')
            if os.path.exists(_sp) and os.path.getsize(_sp) == 0:
                os.remove(_sp)
        params['_dims'] = job.get('dims_cm') or {}
        params['_square_role'] = job.get('role') in ('кашпо', 'ваза', 'торшер', 'лампа', 'пуф')
        shape_in = None
        if shape_bytes:
            shape_in = os.path.join(work, 'shape.in.glb')
            with open(shape_in, 'wb') as _f:
                _f.write(shape_bytes)
        try:
            res = P.generate(shape_img, work, seed=seed, params=params, paint_image=paint_img,
                             role=job.get('role'), shape_glb=shape_in)
        except (P.FlatShape, P.SlabSuspect) as e:
            # Codex q28: paint не тратим; shape-диагностика УЕЗЖАЕТ на приёмник до очистки
            # каталога — иначе разбирать нечего. Дальше решает волна лечения (1 reseed).
            status = 'flat_shape' if isinstance(e, P.FlatShape) else 'slab_suspect'
            STATE[status] = STATE.get(status, 0) + 1
            files = {'manifest.json': None}
            man = M.asset_manifest({**job, 'seed': seed, 'params': params}, jid, input_hash,
                                   {'shape_only': True}, {'gate': status})
            man['gate_reason'] = str(e)[:200]
            mp = os.path.join(work, 'manifest.json')
            json.dump(man, open(mp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            fs = {'manifest.json': mp}
            sg = os.path.join(work, 'shape.glb')
            if os.path.exists(sg):
                fs['shape.glb'] = sg
            try:
                S.publish(prefix, fs, {'sku': sku, 'job_id': jid, 'status': status})
            except Exception:  # noqa: BLE001 — диагностика вторична, статус важнее
                pass
            return {'sku': sku, 'status': status, 'job_id': jid, 'error': str(e)[:200]}

        files = {'model.glb': res['glb']}
        # у перекраски болванка — наш же вход (лежит у нас), второй раз её не возим
        for name in ('albedo.png', 'orm.png', 'normal.png', *(() if shape_in else ('shape.glb',)), 'cutout.png',
                     'source.jpg'):
            p = os.path.join(work, name)
            if os.path.exists(p):
                files[name] = p
        files['input.png'] = os.path.join(work, 'input.png')
        dd = res.get('dump_dir')
        if dd and os.path.isdir(dd):                 # промежуточные шаги покраски — плоскими именами `dbg-*`
            for name in sorted(os.listdir(dd)):
                if name.startswith('dbg-'):
                    files[name] = os.path.join(dd, name)

        man = M.asset_manifest({**job, 'seed': seed, 'params': params}, jid, input_hash,
                               res['timings'], res['gpu'])
        man['mask'] = mask_info      # отчёт вырезки в паспорт: по нему видно, сработал ли
                                     # гибрид и сколько тонких деталей он вернул
        man['mode'] = res.get('mode', 'full')         # full | paint_only (T-20261106-85)
        man['view_guard'] = res.get('view_guard')     # сторож пустых видов (T-20261118-04/13): какие виды сеть отдала пустыми
        if shape_in:
            man['shape_url'] = job['shape_url']
        mp = os.path.join(work, 'manifest.json')
        json.dump(man, open(mp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        files['manifest.json'] = mp

        sizes = S.publish(prefix, files, {'sku': sku, 'job_id': jid,
                                          'timings_s': res['timings'], 'gpu': res['gpu']})
        STATE['done'] += 1
        STATE['gpu_seconds'] += time.time() - t0
        return {'sku': sku, 'status': 'ok', 'job_id': jid, 'prefix': prefix,
                'timings_s': res['timings'], 'gpu': res['gpu'], 'sizes': sizes, 'view_guard': res.get('view_guard')}
    except S.SinkError as e:
        # Отказ ПРИЁМНИКА, не генерации: стадия и HTTP-код едут отправителю — он спросит
        # приёмник и закроет пачку как инфра-сбой, а не будет винить ноду (04.09)
        STATE['failed'] += 1
        return {'sku': sku, 'status': 'failed', 'job_id': jid, 'stage': e.stage,
                'http_status': e.http_status, 'host': e.host,
                'error': f'SinkError {e.stage} HTTP {e.http_status}: {str(e)[:240]}'}
    except Exception as e:  # noqa: BLE001 — задание падает, нода живёт и берёт следующее
        STATE['failed'] += 1
        return {'sku': sku, 'status': 'failed', 'job_id': jid, 'stage': 'generate',
                'error': f'{type(e).__name__}: {str(e)[:300]}',
                'trace': traceback.format_exc()[-1200:]}
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT.discard(jid)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='0.0.0.0', port=int(os.environ.get('PORT', 8000)), log_level='info')
