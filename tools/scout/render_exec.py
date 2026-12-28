#!/usr/bin/env python3
"""ИСПОЛНИТЕЛИ РЕНДЕРА «СДЕЛАТЬ ФОТО» (T-20261117-19/1, шаг 3 плана `photo-render-first-01`).

Исполнитель — интерфейс: `render(snap, out_dir, progress) -> {'timing': {...}}`. Вход — снимок расстановки (`render_snapshot.canonicalize`),
выход — каталог `out_dir` с `C1.jpg`, `C2.jpg` и `meta.json` (кэш по ключу; пишется последним, подменой — читатель видит либо всё, либо
ничего). Какой исполнитель работает — настройка `RENDER_EXECUTOR`, без особых случаев в очереди:
  local-cpu  — Blender Cycles на процессоре DEV под общей очередью тяжёлых прогонов (`tools/ops/heavy_slot.py`);
  salad-gpu  — своя группа Salad под рендер (план директора): тот же вход/выход; пока машина не настроена — `ExecutorUnavailable`;
  salad-gpu,local-cpu — основной и запасной: машину вытеснили/занята (`ExecutorUnavailable`) — честное ожидание на процессоре DEV.

Конвейер local-cpu (те же шаги и те же программы, что у проб `cycles_probe`, но сборка сцены — по снимку):
  1. данные из ОДНОГО варианта снимка (`render_snapshot.synthetic_data`) → `export_scene.py` (меши мебели, полы, проёмы, камеры);
  2. `demo_scene_dump.mjs` — сцена /demo движком страницы (headless Chromium): декор (шторы группой, картины, люстра, подушки, растения,
     радиаторы) и `scene-export.json` (отделка стен и пола) — «теми же правилами выгрузки», что у живой 3D;
  3. `render_cycles.py` в Blender — по кадру на ракурс C1, C2, настройки — `cycles_probe/render-preset.json` (в ключе кэша).
Блендер и выгрузчик запускаются отдельными процессами в своей группе: по таймауту, памяти (RSS дерева) — убивается всё дерево.
"""
import contextlib
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
PROBE = os.path.join(HERE, 'cycles_probe')
PRESET_FILE = os.path.join(PROBE, 'render-preset.json')
CAMS = ('C1', 'C2')
LIVE_MAX_SIDE = 1600                  # длинная сторона готового кадра «как на экране», px (otvet-49): больше — уменьшаем масштаб, не отказываем
# Предметы сцены, без которых фото не снимаем (директор 14.12: на первом кадре «как на экране» молча пропали 6 предметов из 11)
ITEM_LOST_CODES = ('NOT_IN_SCENE', 'EXPORT_MISSING', 'GEOM_MISSING', 'GEOM_EMPTY')


def frame_cams(snap: dict) -> tuple:
    """Ракурсы заказа: «как на экране» (`live_cam`) — один кадр C1, обычный — пара."""
    return ('C1',) if snap.get('live_cam') else CAMS


def live_flags(snap: dict, pr: dict) -> list:
    """Камера с экрана → флаги `render_cycles.py`. Строкой, а не файлом: воркер машины путей в аргументах не подставляет (образ не меняется), а в задании
    разрешены только `[A-Za-z0-9_.,:=+- ]` до 100 знаков — поэтому `v=` и 13 чисел. Нет камеры — пусто."""
    c = snap.get('live_cam')
    if not c:
        return []
    nums = [round(float(x), 3) for x in c['pos']] + [round(float(x), 4) for x in (*c['dir'], *c['up'])]
    nums += [round(float(c['vfov']), 2), int(c['w']), int(c['h']), round(float(c.get('off_y') or 0), 4)]
    scale = min(2.0, int(LIVE_MAX_SIDE * 100000 / (max(c['w'], c['h']) * pr['pct'])) / 1000.0)
    return ['--live-cam', 'v=' + ','.join(f'{x:g}' for x in nums), '--live-scale', f'{scale:g}']


def lost_items(dump: str, scene_dir: str) -> list:
    """Оплачиваемые предметы, которых нет в собранной сцене (по предпроверке сторожа), — названия для человека. Не зависит от выключателя ворот
    сторожа: кадр без стульев не нужен никому. Сломалась сама проверка — пусто (пишем в журнал)."""
    try:
        r = frame_qa_mod().preflight(dump, os.path.join(dump, 'scene-export.json'), scene_dir)
        return sorted({f['slot'].split('#')[0] for f in r['findings'] if f['level'] == 'error' and f['code'] in ITEM_LOST_CODES and f.get('slot')})
    except Exception as e:  # noqa: BLE001
        print(f'рендер: проверка «все предметы на месте» не выполнена ({e!r})', flush=True)
        return []


def bez_modeli(dump: str, scene_dir: str) -> list:
    """Предметы без товара (коробки габарита): кадр считается без них — названия для человека, в мету кадра (`no_model`). Сломалась проверка — пусто."""
    try:
        r = frame_qa_mod().preflight(dump, os.path.join(dump, 'scene-export.json'), scene_dir)
        return sorted({e['slot'].split('#')[0] for e in r.get('exempt', []) if e.get('box')})
    except Exception as e:  # noqa: BLE001
        print(f'рендер: список «без модели» не собран ({e!r})', flush=True)
        return []


def floor_lost(dump: str, floor: dict | None) -> bool:
    """Заказ несёт пол с экрана, а собранная сцена положила другой (директор 14.12: на первом фото был пол по умолчанию)."""
    if not floor:
        return False
    try:
        with open(os.path.join(dump, 'scene-export.json'), encoding='utf-8') as f:
            color = (json.load(f)['rooms'][0]['floor'].get('maps') or {}).get('color')
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return True                                   # пол в выгрузке не прочитать — тот же понятный отказ `floor_lost`, а не KeyError
    return color not in {u for u in (floor['baseColorUrl'], floor.get('baseColorLiteUrl')) if u}     # лёгкая выгрузка кладёт лёгкую карту


def check_items_found(job: str, floor: dict | None = None) -> None:
    if floor_lost(os.path.join(job, 'dump'), floor):
        print(f'рендер: фото не снимаем — в сцене не тот пол, что на экране ({floor["id"]})', flush=True)
        raise RenderError('floor_lost', 'Фото не сделано: пол не совпал бы с тем, что на экране.', 'The photo was not made: the floor would not match the screen.')
    lost = lost_items(os.path.join(job, 'dump'), os.path.join(job, 'scene'))
    if lost:
        print(f'рендер: фото не снимаем — в сцене нет предметов: {", ".join(lost)}', flush=True)
        raise RenderError('items_missing', f'Фото не сделано: не нашлись модели — {", ".join(lost)}.',
                          f'The photo was not made: {len(lost)} item model(s) could not be found.')
sys.path.append(os.path.join(HERE, 'render_gpu'))     # jobs_proto (протокол заданий машины рендера); render_machine — через LocalMachine


class RenderError(Exception):
    """Сбой рендера по существу: код для страницы и пара текстов (`retry` — всегда да, рендер повторяем)."""

    def __init__(self, code: str, ru: str, en: str):
        super().__init__(ru)
        self.code, self.ru, self.en = code, ru, en


class RenderBrak(RenderError):
    """Сторож кадров (render-qa-gate-01, шаг 5, T-20261118-03/7) нашёл БРАК: заказ не считаем / кадр не публикуем и не кладём в кэш. Для покупателя — тот же экран, что у обычной
    ошибки рендера (те же тексты RU/EN); код `render_brak` и список находок `brak` ([{where: preflight|slot|frame, code, slot, why, cam?}]) — только журналу и статусу задания."""

    def __init__(self, brak: list, where: str):
        super().__init__('render_brak', 'Рендер не удался. Нажмите «Повторить».', 'The render failed. Press "Retry".')
        self.brak, self.where = brak, where

    def line(self) -> str:
        return f'брак сторожа ({self.where}): ' + '; '.join(f"{b.get('code')} {b.get('slot') or ''}".strip() for b in self.brak[:6])


def qa_gate_on() -> bool:
    """Ворота сторожа кадров включены (по умолчанию); `RENDER_QA_GATE=0` — прежнее поведение: отчёт пишется, заказ и кадр не блокируются."""
    return os.environ.get('RENDER_QA_GATE', '1') != '0'


_QA = None


def frame_qa_mod():
    """Модуль `cycles_probe/frame_qa.py` по пути файла (только стандартная библиотека; Blender для предпроверки и разбора отчёта не нужен)."""
    global _QA
    if _QA is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location('frame_qa', os.path.join(PROBE, 'frame_qa.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _QA = mod
    return _QA


def qa_signature() -> str:
    """Версия сторожа (код + правила): метка брака, поставленная другой версией, не действует — починили сторож, комнату считаем заново."""
    return _sha(os.path.join(PROBE, 'frame_qa.py'), os.path.join(REPO, 'data', 'flat3d', 'frame-qa-rules.json'))


def qa_preflight_brak(dump: str, scene_dir: str) -> list:
    """Предпроверка сторожа до рендера (секунды, без Blender): ошибки → список находок; сломалась сама проверка — не блокируем (молча терять заказы из-за сторожа нельзя), пишем в журнал."""
    try:
        Q = frame_qa_mod()
        r = Q.preflight(dump, os.path.join(dump, 'scene-export.json'), scene_dir)
        return [{'where': 'preflight', 'code': f['code'], 'slot': f.get('slot', ''), 'why': f.get('why', '')} for f in r['findings'] if f['level'] == 'error']
    except Exception as e:  # noqa: BLE001
        print(f'сторож: предпроверка не выполнена ({e!r}) — заказ идёт без неё', flush=True)
        return []


def qa_frame_brak(report: dict | None, cam: str) -> list:
    """Находки отчёта сторожа по кадру, запрещающие публикацию (`frame_qa.blocking`); нет отчёта — не блокируем (старая машина/версия)."""
    if not isinstance(report, dict):
        return []
    try:
        return [{**b, 'cam': cam} for b in frame_qa_mod().blocking(report)]
    except Exception as e:  # noqa: BLE001
        print(f'сторож: отчёт кадра {cam} не разобран ({e!r}) — кадр не блокируем', flush=True)
        return []


def qa_read_report(png: str) -> dict | None:
    try:
        with open(png + '.qa.json', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


class ExecutorUnavailable(RenderError):
    """Исполнитель сейчас не может (машина рендера занята/вытеснена/не настроена) — не сбой сцены; запасной путь решает `Fallback`."""


def preset() -> dict:
    return json.load(open(PRESET_FILE, encoding='utf-8'))


def _sha(*paths) -> str:
    h = hashlib.sha256()
    for p in paths:
        try:
            h.update(open(p, 'rb').read())
        except OSError:
            h.update(b'?')
    return h.hexdigest()[:12]


def render_version(blender: str = '') -> dict:
    """Версии, из которых складывается ключ кэша: пресет, программа рендера, выгрузчики, формат экспорта сцены, Blender."""
    exp_ver = ''
    try:
        import re
        m = re.search(r'SCENE_EXPORT_VERSION\s*=\s*(\d+)', open(os.path.join(REPO, 'lib', 'viewer3d', 'scene-export.ts'), encoding='utf-8').read())
        exp_ver = m.group(1) if m else ''
    except OSError:
        pass
    out = {'preset': _sha(PRESET_FILE), 'render_cycles': _sha(os.path.join(PROBE, 'render_cycles.py'), os.path.join(PROBE, 'shell_geom.py')),
           'export_scene': _sha(os.path.join(PROBE, 'export_scene.py')), 'dump': _sha(os.path.join(PROBE, 'demo_scene_dump.mjs'),
                                                                                   os.path.join(PROBE, 'demo_scene_entry.ts')),
           'scene_export': exp_ver, 'blender': os.path.basename(os.path.dirname(blender)) if blender else ''}
    if key_v2_on():       # КЛЮЧ КАДРА ПО КОМНАТЕ (T-20261118-04/16/1): программа без каталогов-данных + эффективный пресет; прежние поля остаются для показа и ключа подготовки сцены
        import render_input as RI
        out.update(space=RI.SPACE, renderer_digest=RI.renderer_digest(out['blender']), preset_digest=RI.preset_digest(preset()))
    return out


def key_v2_on() -> bool:
    """Ключ кадров v2 (`room-frame/v2`, `render_input.py`): `RENDER_KEY_V2=1`. Выключен — всё как раньше (`scene_hash` с меткой выкладки). Включает директор после приёмки."""
    return os.environ.get('RENDER_KEY_V2', '0') == '1'


def prep_fast() -> bool:
    """Быстрая подготовка сцены (T-20261118-09/1): страница не ждёт 1,5 с вслепую, окружение и меши из галереи — с диска. `RENDER_PREP_FAST=0` — прежнее поведение целиком."""
    return os.environ.get('RENDER_PREP_FAST', '1') != '0'


EXPORT_KEEP_GB = float(os.environ.get('RENDER_EXPORT_KEEP_GB', '1.5'))      # потолок памяти постоянной выгрузки (Python) после заказа
DUMP_KEEP_GB = float(os.environ.get('RENDER_DUMP_KEEP_GB', '2.4'))          # то же для Node + Chromium (сам Chromium со сценой ≈1,2 ГБ)
# ПРОГРЕВ МЕШЕЙ В ПРОСТОЕ (T-20261118-10/5, `render_hotwarm.py`): постоянные процессы заранее разбирают меши горячего списка. Потолок прогрева = потолок после заказа минус запас на сам заказ
# (иначе первый же заказ поднимал бы память выше потолка и процесс гасился бы после него); при прогреве выше потолка — стоп. `RENDER_HOT_WARM=0` — без прогрева.
HOT_WARM = os.environ.get('RENDER_HOT_WARM', '1') != '0'
HOT_HEADROOM_GB = float(os.environ.get('RENDER_HOT_HEADROOM_GB', '0.4'))
PREP_IDLE_S = float(os.environ.get('RENDER_PREP_IDLE_S', '1200'))             # постоянные процессы подготовки живут столько тишины (раньше 120 с: заказ через >2 мин после прошлого платил холодный старт +10…14 с, замер T-10/6)
HOT_IDLE_S = float(os.environ.get('RENDER_HOT_IDLE_S', '1.5'))              # прогрев начинается, когда после заказа прошло столько тишины


def ximg_on() -> bool:
    """Картинки декора — отдельными файлами `dump/img/<хеш>.<png|jpg>` (T-20261118-10, контракт с дампером): GLB остаётся малым и одинаковым у сцен с тем же декором,
    а картинки — ассеты по хешу (горячий список машины). `RENDER_XIMG=0` — прежнее поведение (картинки внутри `demo_nodes.glb`); дампер без поддержки флаг игнорирует."""
    return os.environ.get('RENDER_XIMG', '1') != '0'


def persistent_on() -> bool:
    """Постоянные процессы выгрузки и дампа (T-20261118-09/1 шаг 6). `RENDER_EXPORT_SERVER=0` — только отдельные процессы на заказ."""
    return os.environ.get('RENDER_EXPORT_SERVER', '1') != '0'


def parse_trace(text: str) -> dict:
    """Строки трассы подготовки сцены (T-20261118-09/1) → {'py': {шаг: сек}, 'node': {...}, 'page': {...}}. `TRACE <кто> <шаг> <значение> [n=<число вызовов>]`;
    у накопителей (`acc:<функция>`) — [сек, вызовов]. Повтор шага (второй проход экспорта) — побеждает последний. Мусор и чужие строки пропускаются."""
    out: dict = {}
    for ln in text.splitlines():
        if not ln.startswith('TRACE '):
            continue
        p = ln.split()
        if len(p) < 4 or p[1] not in ('py', 'node', 'page'):
            continue
        try:
            v = float(p[3])
        except ValueError:
            continue
        n = next((int(x[2:]) for x in p[4:] if x.startswith('n=') and x[2:].isdigit()), None)
        out.setdefault(p[1], {})[p[2]] = [v, n] if n is not None else v
    return out


def cache_key(scene_hash: str, versions: dict) -> str:
    """Ключ кэша кадров: хеш снимка + все версии рендера. Сменилось любое — кадры считаются заново.
    `versions` с `space = room-frame/v2` (включён `RENDER_KEY_V2`): `scene_hash` — это scene_digest комнаты; ключ = digest + программа + пресет (`render_input.frame_key`)."""
    if versions.get('space') == 'room-frame/v2':
        import render_input as RI
        return RI.frame_key(scene_hash, versions['renderer_digest'], versions['preset_digest'])
    raw = scene_hash + '|' + json.dumps(versions, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def frame_key_of(snap: dict, versions: dict) -> str:
    """Ключ кадров комнаты по снимку заказа (одна точка для страницы, заказа и заготовки). v2: нет файла, который сцена читает, — отказ (`inputs_missing`), не пустой хеш."""
    if versions.get('space') == 'room-frame/v2':
        miss = (snap.get('frame_inputs') or {}).get('missing')
        if miss:
            raise RenderError('inputs_missing', 'Для фото не хватает файлов сцены. Попробуйте позже.', 'Some scene files are missing for the photo. Try again later.')
        return cache_key(snap['scene_digest'], versions)
    return cache_key(snap['scene_hash'], versions)


# ——— процессы: таймаут, память, остановка дерева
def _children(pid: int) -> list:
    """Потомки процесса по /proc (psutil на DEV нет)."""
    kids: dict = {}
    try:
        for n in os.listdir('/proc'):
            if not n.isdigit():
                continue
            try:
                st = open(f'/proc/{n}/stat', 'rb').read().decode('utf-8', 'replace')
                ppid = int(st[st.rindex(')') + 2:].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            kids.setdefault(ppid, []).append(int(n))
    except OSError:
        return []
    out, stack = [], [pid]
    while stack:
        for c in kids.get(stack.pop(), []):
            out.append(c)
            stack.append(c)
    return out


def tree_rss_gb(pid: int) -> float:
    kb = 0
    for p in [pid] + _children(pid):
        try:
            for ln in open(f'/proc/{p}/status', encoding='utf-8'):
                if ln.startswith('VmRSS:'):
                    kb += int(ln.split()[1])
                    break
        except OSError:
            continue
    return kb / 1048576.0


def kill_tree(proc: subprocess.Popen) -> None:
    """Остановить процесс и всех его потомков: своя группа процессов (start_new_session) — сперва вежливо, затем жёстко."""
    try:
        pgid = os.getpgid(proc.pid)
    except OSError:
        return
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
        try:
            os.killpg(pgid, sig)
        except OSError:
            return
        t0 = time.time()
        while time.time() - t0 < wait:
            if proc.poll() is not None:
                return
            time.sleep(0.2)


def run_step(cmd: list, log_path: str, timeout_s: float, max_rss_gb: float, env: dict | None = None, cwd: str | None = None,
             what: str = 'шаг') -> None:
    """Запуск шага: вывод — в файл, потолок времени и памяти дерева; превышение — дерево убито, RenderError."""
    with open(log_path, 'ab') as lf:
        proc = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, cwd=cwd, env={**os.environ, **(env or {})}, start_new_session=True)
        t0 = time.time()
        reason = ''
        while proc.poll() is None:
            time.sleep(0.2)      # было 1 с: до секунды на каждый шаг (T-24/4)
            if time.time() - t0 > timeout_s:
                reason = f'время вышло ({int(timeout_s)} с)'
            elif tree_rss_gb(proc.pid) > max_rss_gb:
                reason = f'память дерева выше {max_rss_gb:g} ГБ'
            if reason:
                kill_tree(proc)
                break
        rc = proc.returncode
    if reason:
        print(f'рендер: {what} остановлен — {reason}', flush=True)
        raise RenderError('render_timeout', 'Рендер занял слишком много времени или памяти. Нажмите «Повторить».',
                          'The render took too long or too much memory. Press "Retry".')
    if rc != 0:
        tail = ''
        try:
            tail = open(log_path, 'rb').read()[-600:].decode('utf-8', 'replace')
        except OSError:
            pass
        print(f'рендер: {what} rc={rc}: {tail}', flush=True)
        raise RenderError('render_failed', 'Рендер не удался. Нажмите «Повторить».', 'The render failed. Press "Retry".')


class DevTimeline:
    """Линейка времени заказа на стороне DEV (T-20261118-09/5 ❷): метки этапов (`mark`) и каждое обращение к приёмнику (`wrap` оборачивает клиент: что, когда от начала заказа, сколько) —
    чтобы «остальное» между известными частями заказа (подготовка, выгрузка, Blender, кадры) стало видно по секундам. В `timing['dev']`: `marks` {этап: с от начала} и `calls`
    [{op, t, s}] — опросы `result.json`/`progress.json` схлопнуты в одну строку «опрос ×N» (число, сумма секунд, первый и последний момент). Только измерение, заказ не меняется."""
    LABEL = {'result.json': 'result', 'progress.json': 'progress', 'job.json': 'job.json', 'job-clore.json': 'job.json', 'cancel.json': 'cancel'}

    def __init__(self, now, t0: float):
        self.now, self.t0 = now, t0
        self.lock = threading.Lock()
        self.items: list = []
        self.marks: dict = {}

    def mark(self, name: str) -> None:
        with self.lock:
            self.marks.setdefault(name, round(self.now() - self.t0, 2))

    def _op(self, meth: str, args: tuple) -> str:
        rel = str(args[0]) if args and isinstance(args[0], str) else ''
        base = rel.rsplit('/', 1)[-1]
        if meth == 'have_assets':
            return 'have'
        if meth == 'put_asset':
            return 'PUT ассет'
        if meth in ('get_json', 'get', 'get_to'):
            return ('GET ' + self.LABEL.get(base, base))[:40]
        if meth in ('put', 'put_file'):
            return ('PUT ' + ('пакет' if base.startswith('bundle') else self.LABEL.get(base, base)))[:40]
        return meth.upper() if meth in ('delete', 'ls') else meth

    def wrap(self, sink):
        tl = self

        class Timed:
            def __getattr__(self, name):
                f = getattr(sink, name)
                if not callable(f):
                    return f

                def run(*a, **k):
                    t = tl.now()
                    try:
                        return f(*a, **k)
                    finally:
                        with tl.lock:
                            tl.items.append((tl._op(name, a), t - tl.t0, tl.now() - t))
                return run
        return Timed()

    def snapshot(self) -> dict:
        with self.lock:
            it = sorted(self.items, key=lambda x: x[1])
        out, polls = [], {}
        for op, ts, d in it:
            if op in ('GET result', 'GET progress'):
                q = polls.setdefault(op, {'op': f'опрос {op[4:]} ×0', 'n': 0, 't': round(ts, 2), 's': 0.0, 'last': 0.0})
                q['n'] += 1
                q['s'] = round(q['s'] + d, 2)
                q['last'] = round(ts, 2)
                continue
            out.append({'op': op, 't': round(ts, 2), 's': round(d, 2)})
        for q in polls.values():
            q['op'] = q['op'].rsplit(' ×', 1)[0] + f" ×{q.pop('n')}"
            out.append(q)
        out.sort(key=lambda x: x['t'])
        return {'t0': round(self.t0, 2), 'marks': dict(self.marks), 'calls': out}      # t0 — начало заказа по часам DEV (для сверки с `timing.loop.t_job` воркера)


class ExportClient:
    """Клиент постоянного процесса (T-20261118-09/1 шаг 6): выгрузка мешей `cycles_probe/export_server.py` (Python) и дамп сцены `demo_scene_dump.mjs --serve` (Node + Chromium).
    Один на (команда, окружение) в процессе сервиса. Заказы идут по одному (замок). Поднимается при первом заказе, выходит сам после простоя. Ошибки — те же `RenderError`,
    что у `run_step`: время вышло / память выше потолка — процесс убит (следующий заказ поднимет новый), сбой — `render_failed`. `RENDER_EXPORT_SERVER=0` — не использовать."""
    _inst: dict = {}
    _glock = threading.Lock()

    @classmethod
    def get(cls, python: str, env: dict, cwd: str):
        return cls.of([python, os.path.join(PROBE, 'export_server.py')], env, cwd)

    @classmethod
    def of(cls, cmd: list, env: dict, cwd: str, slot: str | None = None, keep_gb: float = 0.0, hot_gb: float = 0.0):
        """Клиент по (команда, окружение, папка). `slot` — «место»: новый клиент того же места (другая сборка выгрузчика) гасит прежний, иначе старый процесс
        с памятью жил бы до простоя рядом с новым."""
        key = (tuple(cmd), tuple(sorted(env.items())), cwd)
        with cls._glock:
            if key not in cls._inst:
                if slot:
                    for k, old in list(cls._inst.items()):
                        if old.slot == slot:
                            old.kill()
                            del cls._inst[k]
                cls._inst[key] = cls(cmd, env, cwd)
                cls._inst[key].slot, cls._inst[key].keep_gb = slot, keep_gb
            cls._inst[key].hot_gb = hot_gb if HOT_WARM else 0.0
            return cls._inst[key]

    def __init__(self, cmd: list, env: dict, cwd: str):
        self.cmd, self.env, self.cwd = list(cmd), env, cwd
        self.slot = None
        self.keep_gb = 0.0          # после заказа дерево процесса тяжелее — гасим (следующий заказ поднимет свежий): память постоянных процессов под потолком
        self.lock = threading.Lock()
        self.proc = None
        self.rss_mb = 0.0
        self.hot_gb = 0.0           # >0 — прогревать меши горячего списка в простое, пока дерево процесса ниже этого потолка
        self.waiting = 0            # заказов, ждущих замок: прогрев при них не стартует (заказ важнее)
        self._wlock = threading.Lock()
        self.last_end = time.time()
        self.hot_done: set = set()  # меши, о которых этот процесс уже ответил (прогрет/был/нет файла); новый процесс — список заново
        self._hot_thr = None

    def _alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _read_line(self, deadline: float, max_rss_gb: float) -> str | None:
        """Строка ответа или None при выходе времени/памяти (процесс убит)."""
        import select
        buf = b''
        fd = self.proc.stdout.fileno()
        while time.time() < deadline:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                ch = os.read(fd, 65536)
                if not ch:
                    return ''                                   # процесс закрыл вывод (упал)
                buf += ch
                if b'\n' in buf:
                    return buf.split(b'\n', 1)[0].decode('utf-8', 'replace')
            elif self.proc.poll() is not None:
                return ''
            elif tree_rss_gb(self.proc.pid) > max_rss_gb:
                return None
        return None

    def _spawn(self, timeout_s: float, max_rss_gb: float) -> None:
        self.proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=self.cwd,
                                     env={**os.environ, **self.env}, start_new_session=True)
        line = self._read_line(time.time() + timeout_s, max_rss_gb)
        if not line:
            self.kill()
            raise RenderError('render_failed', 'Рендер не удался. Нажмите «Повторить».', 'The render failed. Press "Retry".')

    def kill(self) -> None:
        proc, self.proc = self.proc, None                      # локально: kill зовут из заказа, прогрева и из `_rewarm` — друг другу не мешают
        if proc is not None:
            if proc.poll() is None:
                kill_tree(proc)
            for f in (proc.stdin, proc.stdout):
                try:
                    f.close()
                except (OSError, AttributeError):
                    pass
        self.hot_done = set()

    def export(self, data_path: str, job: str, log: str, timeout_s: float, max_rss_gb: float) -> dict:
        return self.call({'cmd': 'export', 'data': data_path, 'idx': 0, 'out': job, 'log': log}, timeout_s, max_rss_gb)

    def call(self, request: dict, timeout_s: float, max_rss_gb: float) -> dict:
        with self._wlock:
            self.waiting += 1
        self.lock.acquire()
        with self._wlock:
            self.waiting -= 1
        try:
            return self._call_locked(request, timeout_s, max_rss_gb)
        finally:
            self.last_end = time.time()
            self.lock.release()
            self._hot_start()

    def _call_locked(self, request: dict, timeout_s: float, max_rss_gb: float) -> dict:
        if not self._alive():
            self._spawn(timeout_s, max_rss_gb)
        req = json.dumps(request) + '\n'
        try:
            self.proc.stdin.write(req.encode())
            self.proc.stdin.flush()
        except (OSError, ValueError):
            self.kill()                                       # процесс вышел по простою между заказами — поднимаем новый и повторяем один раз
            self._spawn(timeout_s, max_rss_gb)
            self.proc.stdin.write(req.encode())
            self.proc.stdin.flush()
        line = self._read_line(time.time() + timeout_s, max_rss_gb)
        if line is None:
            self.kill()
            print(f'рендер: постоянный процесс остановлен — время ({int(timeout_s)} с) или память выше {max_rss_gb:g} ГБ', flush=True)
            raise RenderError('render_timeout', 'Рендер занял слишком много времени или памяти. Нажмите «Повторить».',
                              'The render took too long or too much memory. Press "Retry".')
        try:
            res = json.loads(line) if line else {}
        except ValueError:
            res = {}
        if not res.get('ok'):
            self.kill()
            print(f'рендер: постоянный процесс, сбой: {res.get("error") or "процесс упал"}', flush=True)
            raise RenderError('render_failed', 'Рендер не удался. Нажмите «Повторить».', 'The render failed. Press "Retry".')
        self.rss_mb = float(res.get('rss_mb') or 0)
        if self.keep_gb and tree_rss_gb(self.proc.pid) > self.keep_gb:
            self.kill()
            threading.Thread(target=self._rewarm, daemon=True).start()      # свежий процесс поднимается в простое — следующий заказ не платит за холодный старт
        return res

    def _hot_start(self) -> None:
        """Фоновый прогрев (один поток на клиента): после заказа и после подъёма процесса. Список — `render_hotwarm.hot_sids`; уступает заказу: ни одного прогрева при ждущем заказе."""
        if self.hot_gb <= 0 or self._hot_thr is not None or not self._alive():
            return
        t = threading.Thread(target=self._hot_loop, daemon=True)
        self._hot_thr = t
        t.start()

    def _hot_loop(self) -> None:
        try:
            import render_hotwarm as HW
            for sid in HW.hot_sids():
                if sid in self.hot_done:
                    continue
                while True:                                     # тишина после заказа; пришёл заказ — прогрев на паузу (до следующего заказа поток заведут заново)
                    if self.waiting or not self._alive():
                        return
                    if time.time() - self.last_end >= HOT_IDLE_S:
                        break
                    time.sleep(0.2)
                with self.lock:
                    if self.waiting or not self._alive() or tree_rss_gb(self.proc.pid) >= self.hot_gb:
                        return
                    req = {'cmd': 'hot', 'sid': sid, 'max_rss_mb': self.hot_gb * 1024.0}
                    try:
                        self.proc.stdin.write((json.dumps(req) + '\n').encode())
                        self.proc.stdin.flush()
                    except (OSError, ValueError):
                        self.kill()
                        return
                    line = self._read_line(time.time() + 30, self.hot_gb + 1.0)
                    if not line:                                 # завис/умер/память: процесс убираем, заказ поднимет свежий
                        self.kill()
                        return
                    try:
                        state = json.loads(line).get('state')
                    except ValueError:
                        state = 'error'
                    if state in ('ceiling', 'cold'):
                        return
                    self.hot_done.add(sid)
        except Exception:  # noqa: BLE001 — прогрев необязателен
            pass
        finally:
            self._hot_thr = None

    def ensure(self) -> None:
        """Поднять и прогреть процесс, если он не жив (фоном, до заказа): заказ, пришедший раньше, подождёт замок — не дольше холодного старта. Живой — ничего."""
        if not self._alive():
            self._rewarm()

    def _rewarm(self) -> None:
        """Фоном: поднять свежий процесс и прогреть (`warm`: браузер/импорты) под тем же замком — заказ, пришедший раньше, подождёт его готовности (не дольше холодного старта)."""
        with self.lock:
            try:
                if not self._alive():
                    self._spawn(90, 4.0)
                    self.proc.stdin.write((json.dumps({'cmd': 'warm'}) + '\n').encode())
                    self.proc.stdin.flush()
                    if self._read_line(time.time() + 90, 4.0) is None:
                        self.kill()
            except Exception:  # noqa: BLE001 — прогрев необязателен: заказ поднимет процесс сам
                self.kill()
        self.last_end = time.time()
        self._hot_start()


def _dir_mb(path: str) -> float:
    tot = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                tot += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return tot / 1048576.0


def skipped_meshes(text: str) -> list:
    """Роли, чей меш экспорт пропустил (`draft_render` печатает «  scene3d: <роль> пропущен (<причина>)»). «Вид за проёмом пропущен» — не предмет."""
    import re as _re
    return sorted({m.group(1).strip() for m in _re.finditer(r'scene3d: (.+?) пропущен \(', text) if not m.group(1).startswith('вид за проёмом')})


class SceneExecutor:
    """Общая часть исполнителей (T-20261117-24/2): сборка сцены ПО СНИМКУ (меши и камеры, декор и отделка движком страницы) и сохранение результата
    (JPEG + meta подменой каталога). Одна и та же для процессора DEV и для машины на Salad — правило сборки сцены одно, различается только то,
    ГДЕ считается Blender (`LocalCpuExecutor`, `SaladGpuExecutor`)."""
    name = 'base'

    # ——— вторая площадка машины фото (план render-salad-clore-01, часть 1). Выключатель `clore.enabled` выкл — всё как раньше
    def clore_cfg(self, rules: dict) -> dict:
        cr = rules.get('clore') or {}
        return cr if cr.get('enabled') is True else {}

    def clore_live(self, rules: dict, st: dict) -> dict | None:
        """Машина Clore, готовая сейчас (запись её заказа из состояния контроллера), или None."""
        cr = self.clore_cfg(rules)
        if not cr:
            return None
        import clore_rules as CL
        stale = max(float(rules.get('ready_stale_s', 120)), float(rules.get('silent_min', 0)) * 60)      # порог, по которому контроллер сам снимает молчащий заказ
        return CL.live(st.get('clore'), cr, self.now(), stale)

    def clore_booting(self, rules: dict, st: dict) -> dict | None:
        cr = self.clore_cfg(rules)
        if not cr:
            return None
        import clore_rules as CL
        return CL.booting(st.get('clore'), cr)

    def pulse(self, m, rules: dict, busy_s: float, human: bool) -> None:
        """Отметка активности. Заказ ЧЕЛОВЕКА при включённой второй площадке помечаем особо: по нему Clore вступает в гонку и продлевает аренду."""
        if human and self.clore_cfg(rules):
            m.pulse(busy_s=busy_s, kind='order')
        else:
            m.pulse(busy_s=busy_s)

    # ——— включение машины по заказу человека (T-20261118-10/7)
    def wake_cfg(self, rules: dict | None = None) -> tuple:
        """(включать ли по заказу, потолок ожидания прогрева с, типичный прогрев с) — из правил `executor`; нет ключа `wake_on_order` — не включаем (как раньше: запасной сразу)."""
        ex = ((rules if rules is not None else self.machine().rules()).get('executor')) or {}
        return bool(ex.get('wake_on_order')), float(ex.get('wake_max_s', WAKE_MAX_S)), float(ex.get('wake_typical_s', WAKE_TYPICAL_S))

    def photo_next_s(self) -> float:
        """Сколько занимает следующий снимок на прогретой машине (правила `render_machine.executor.photo_next_s`, замер 18.11 ≈25 с) — для «далее ≈S сек»."""
        try:
            return float(((self.machine().rules().get('executor')) or {}).get('photo_next_s') or PHOTO_NEXT_S)
        except (TypeError, ValueError):
            return PHOTO_NEXT_S

    def wake_phase(self) -> str:
        """Что с машиной сейчас, по данным контроллера: `ready` (годна), `warming` (включена, прогревается), `off_wakeable` (выключена — заказ её включит), `cap` (выключена, дневной предел
        исчерпан), `disabled` (выключена, включение по заказу выключено правилом), `degraded` (не отвечает / деградация — запасной). Чистое чтение, Salad не трогает."""
        import jobs_proto as JP
        m = self.machine()
        rules, st = m.rules(), m.state() or {}
        ok, why = JP.machine_verdict(st, self.now(), rules)
        if ok or self.clore_live(rules, st):             # готова ЛЮБАЯ площадка
            return 'ready'
        if self.clore_booting(rules, st):
            return 'warming'
        if why not in ('off', 'warming'):
            return 'degraded'
        if not self.wake_cfg(rules)[0]:
            return 'disabled'                            # включение по заказу выключено правилом: решение прежнее (запасной сразу, с причиной «выключена/прогревается»)
        if why == 'warming':
            return 'warming'
        return 'cap' if float(st.get('spent_usd') or 0) >= float(rules.get('day_cap_usd', 1e9)) else 'off_wakeable'

    def wake(self, by: str = 'order') -> str:
        """Включить машину (`render_machine.py on --by <кто>`), идемпотентно под замком: уже включена — ничего. → `ok` | `already` | `refused` (контроллер отказал: предел дня, замок, ошибка)."""
        with self._wake_lock:
            m = self.machine()
            if (m.state() or {}).get('desired') == 'on':
                return 'already'
            txt = m.turn_on(by)
            print(f'рендер: заказ включает машину ({by}) → {txt[:120]}', flush=True)
            return 'ok' if (m.state() or {}).get('desired') == 'on' else 'refused'

    def wake_for_order(self) -> None:
        """Зовёт очередь при заказе человека (в фоне): машина выключена и включение по заказу разрешено — включаем; сбой в журнал (заказ дальше разберётся сам)."""
        try:
            self.warm_prep()                                  # процессы подготовки — к заказу готовы (сцена готовится параллельно прогреву машины)
            if self.wake_phase() == 'off_wakeable':
                self.wake('order')
        except Exception as e:  # noqa: BLE001
            print(f'рендер: включение по заказу не вышло: {e!r}', flush=True)

    def will_use(self) -> bool:
        """Возьмёт ли заказ машина (годна, прогревается или заказ её включит) — тогда срок считается по ней, плюс остаток прогрева; иначе — запасной."""
        try:
            return self.wake_phase() in ('ready', 'warming', 'off_wakeable')
        except Exception:  # noqa: BLE001
            return False

    def wake_wait(self) -> tuple:
        """(ожидаемо, мин, макс) секунд до готовности машины: прогревается или заказ её включит. Опора — типичный прогрев и потолок из правил, но не меньше 20 с."""
        try:
            m = self.machine()
            rules, st = m.rules(), m.state() or {}
            phase = self.wake_phase()
            if phase not in ('warming', 'off_wakeable'):
                return (0, 0, 0)
            _, ceil_s, typ_s = self.wake_cfg(rules)
            boot = self.clore_booting(rules, st) if st.get('desired') != 'on' else None      # ждём Clore: отсчёт — от его заказа
            since = boot.get('ordered_at') if boot else st.get('on_at')
            el = max(0.0, self.now() - float(since or self.now())) if phase == 'warming' else 0.0
            eta = typ_s - el if el < typ_s else min(120.0, ceil_s - el)
            return (int(max(20.0, eta)), int(max(20.0, typ_s * 0.6 - el)), int(max(30.0, ceil_s - el)))
        except Exception:  # noqa: BLE001
            return (0, 0, 0)

    def machine_info(self) -> dict | None:
        """Для страницы (`machine` в ответах заказа и опроса): {state: warming|ready|fallback, text, text_en, eta_s}; тексты — от сервера."""
        try:
            phase = self.wake_phase()
        except Exception:  # noqa: BLE001
            return None
        if phase == 'ready':
            return {'state': 'ready', 'text': '', 'text_en': '', 'eta_s': 0}
        if phase in ('warming', 'off_wakeable'):
            # ПОКА МАШИНА НЕ ГОТОВА — честный текст про запуск, БЕЗ отсчёта (владелец 10.12, TG 4589/4596): 10.12 надпись «≈20 сек» висела 12 минут, потому что срок
            # прогрева (`wake_wait`) не опускается ниже 20 с — отсчёт был выдуман. Срок и проценты страница получает только когда состояние `ready` (рендер пошёл):
            # из ответа сервера (`eta`, `percent`). `eta_s` у прогрева 0 — страница не рисует ни полосу, ни убывающий срок.
            import render_jobs as RJ
            m = self.machine()
            cr = self.clore_cfg(m.rules())
            if cr:                                                   # вторая площадка включена: честно про срок (до boot_max_min), а не «запускается рендер» на 3 мин
                ru, en = RJ.clore_text(cr.get('boot_max_min', 45))
            else:
                ru, en = RJ.starting_text(self.wake_cfg()[2])
            return {'state': 'warming', 'text': ru, 'text_en': en, 'eta_s': 0}
        # запасной путь: текст и срок («Снимок будет готов через ≈N мин…») подставляет очередь по замерам запасного исполнителя (`RenderQueue._fill`); причина — в журнале и коде
        return {'state': 'fallback', 'text': '', 'text_en': '', 'eta_s': 0}

    def _gate_or_wake(self, human: bool = True) -> tuple:
        """→ (правила, готова ли машина сейчас). Не годна, но заказ может её дождаться — включаем (выключена) и ждём прогрева после подготовки сцены; иначе `ExecutorUnavailable`."""
        try:
            return self.gate(), True
        except ExecutorUnavailable:
            phase = self.wake_phase()
            second = human and bool(self.clore_cfg(self.machine().rules()))      # Salad не дождаться — заказ человека ещё может взять Clore
            if phase == 'warming':
                return self.machine().rules(), False
            if phase == 'off_wakeable':
                if self.wake('order') in ('ok', 'already') or second:
                    return self.machine().rules(), False
                raise ExecutorUnavailable(*(WAKE_TEXT['cap'] if self.wake_phase() == 'cap' else WAKE_TEXT['wake_failed'])) from None
            if second and phase in ('cap', 'degraded'):
                return self.machine().rules(), False
            if phase == 'cap':
                raise ExecutorUnavailable(*WAKE_TEXT['cap']) from None
            raise

    def wait_ceiling(self, rules: dict, ceil_s: float) -> float:
        """Потолок ожидания машины от заказа человека: обычный (`wake_max_s`, 6 мин) — но пока поднимается Clore (Salad отказал), заказ не закрываем по 6 мин, а ждём срок подъёма Clore
        (`clore.boot_max_min`, как у c7 — 45 мин; TG 5721). Контроллер сам снимет заказ Clore по этому сроку — тогда заказ закроется честным отказом."""
        return max(ceil_s, float(self.clore_cfg(rules).get('boot_max_min', 0)) * 60.0)      # безусловно, пока Clore включён: не от «booting» (его может ещё/уже не быть)

    def both_refused(self, rules: dict, st: dict, human: bool = True) -> bool:
        """Обе площадки отказали ОКОНЧАТЕЛЬНО и только что: Salad без кредитов, Clore без сервера/денег/попыток. Тогда заказ закрываем сразу, а не через 45 минут."""
        if not human or not self.clore_cfg(rules):
            return False
        fresh = float(rules.get('refusal_fresh_s', 180))
        now = self.now()
        sal = (st or {}).get('salad_refused') or {}
        clo = ((st or {}).get('clore') or {}).get('refused') or {}
        return bool(sal.get('at') and clo.get('at') and now - float(sal['at']) <= fresh and now - float(clo['at']) <= fresh)

    def _await_ready(self, rules: dict, t_order: float, progress, busy_s: float, human: bool = True) -> dict:
        """Ждать, пока машина прогреется, не дольше потолка от начала заказа (`wake_max_s`). Погасили/сбой/потолок — `ExecutorUnavailable` с честным текстом (запасной). → правила."""
        _, ceil_s, _ = self.wake_cfg(rules)
        poll = max(0.5, float((rules.get('executor') or {}).get('poll_s', 3)))
        note = getattr(progress, 'note', None)
        announced = False
        t_wait = self.now()
        grace = float(self.clore_cfg(rules).get('order_grace_s', 0)) if human else 0.0      # столько ждём, пока контроллер закажет Clore (отметка раз в минуту)
        while True:
            try:
                return self.gate()
            except ExecutorUnavailable:
                phase = self.wake_phase()
                if phase == 'ready':
                    continue
                if phase != 'warming' and not self.now() - t_wait < grace:
                    raise ExecutorUnavailable(*GATE_TEXT['off' if phase in ('off_wakeable', 'disabled') else 'degraded']) from None
            if self.both_refused(rules, self.machine().state() or {}, human):
                raise ExecutorUnavailable(*WAKE_TEXT['no_machine'])
            if self.now() - t_order >= self.wait_ceiling(rules, ceil_s):
                raise ExecutorUnavailable(*WAKE_TEXT['warm_timeout'])
            if not announced:
                progress('machine')                          # стадия «ждём машину»: процента у неё нет (очередь отдаёт `machine.state = warming`)
                announced = True
            self.pulse(self.machine(), rules, busy_s, human)             # ждём — машину не гасим
            self.sleep(poll)

    def available(self) -> bool:
        """Возьмёт ли исполнитель заказ СЕЙЧАС (для честного срока на странице); обычный — всегда."""
        return True

    def expected(self) -> str:
        """Имя того, кто посчитает заказ, поставленный сейчас."""
        return self.name

    def __init__(self, env=os.environ):
        self.blender = env.get('RENDER_BLENDER') or os.path.expanduser('~/opt/blender-5.3.0-linux-x64/blender')
        self.node = env.get('RENDER_NODE') or shutil.which('node') or '/usr/local/bin/node'
        self.python = env.get('RENDER_PYTHON') or sys.executable
        self.work = env.get('RENDER_WORK') or os.path.expanduser('~/scout-scenes/render-cycles')
        self.public = os.path.join(REPO, 'public')
        os.makedirs(self.work, exist_ok=True)

    def versions(self) -> dict:
        return render_version(self.blender)

    def _job_dir(self, prefix: str, snap: dict) -> str:
        """Каталог задания — СВОЙ на каждый прогон (хеш сцены + случайный хвост): два прогона одной сцены не сносят друг другу файлы;
        оставшиеся от сбоев каталоги старше 6 ч убираются при следующем заказе."""
        os.makedirs(self.work, exist_ok=True)
        now = time.time()
        for d in os.listdir(self.work):
            if d.startswith(('job-', 'gjob-')):
                try:
                    if now - os.path.getmtime(os.path.join(self.work, d)) > 6 * 3600:
                        shutil.rmtree(os.path.join(self.work, d), ignore_errors=True)
                except OSError:
                    pass
        return os.path.join(self.work, f"{prefix}{snap['scene_hash'][:16]}-{uuid.uuid4().hex[:6]}")

    # ——— сборка выгрузчика сцены (esbuild) — кэш по исходникам
    def _bundle(self, log: str) -> str:
        srcs = [os.path.join(PROBE, 'demo_scene_entry.ts'), os.path.join(PROBE, 'build_entry.mjs')]
        for root in (os.path.join(REPO, 'lib', 'viewer3d'), os.path.join(REPO, 'lib', 'configurator'), os.path.join(REPO, 'data', 'flat3d')):
            for dp, _, fs in os.walk(root):
                srcs += [os.path.join(dp, f) for f in fs if f.endswith(('.ts', '.tsx', '.json'))]
        h = hashlib.sha256()
        for p in sorted(srcs):
            try:
                st = os.stat(p)
                h.update(f'{p}:{st.st_size}:{int(st.st_mtime)}'.encode())
            except OSError:
                pass
        out = os.path.join(self.work, 'bundle-' + h.hexdigest()[:12])
        if not os.path.isfile(os.path.join(out, 'entry.js')):
            # СБОРКА ВО ВРЕМЕННУЮ ПАПКУ И ПОДМЕНА ЦЕЛИКОМ (рабочий 1, 17.11: «bundle-…» подменили посреди чужого прогона — дамп упал): прежняя версия
            # писала прямо в итоговый каталог и сносила все «чужие» bundle-* — прогон со старыми исходниками терял каталог из-под рук
            tmp = f'{out}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}'
            try:
                run_step([self.node, os.path.join(PROBE, 'build_entry.mjs'), tmp], log, 300, 4, what='сборка выгрузчика')
                try:
                    os.replace(tmp, out)         # занято (другой прогон успел раньше) — берём его: содержимое одно и то же по хешу исходников
                except OSError:
                    shutil.rmtree(tmp, ignore_errors=True)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        try:
            os.utime(out)                        # «в ходу» — для уборки по возрасту
        except OSError:
            pass
        now = time.time()
        for old in os.listdir(self.work):        # уборка — только старого и не текущего: свежие каталоги могут быть в работе у соседних прогонов
            op = os.path.join(self.work, old)
            if old.startswith('bundle-') and op != out and '.tmp-' not in old:
                try:
                    if now - os.path.getmtime(op) > 6 * 3600:
                        shutil.rmtree(op, ignore_errors=True)
                except OSError:
                    pass
        return out

    # ——— кэш подготовленной сцены (T-20261117-24/10): каталоги `scene/` и `dump/` по ключу снимка. Экспорт (6–9 с на DEV) для уже виденного варианта — ссылки на файлы
    # вместо пересчёта; кладёт первый, кто собрал сцену (заказ или подогрев витрины `render_gpu/showcase_assets.py`), берёт любой заказ. Файлы кэша только читаются.
    def _prep_root(self) -> str:
        return os.environ.get('RENDER_PREP_CACHE') or os.path.expanduser('~/scout-cache/render-prepared')

    def _code_sha(self) -> str:
        """Хеш кода, из которого собирается сцена (экспорт, расстановка, меши, проёмы): сменился код — старые подготовленные сцены не годятся. Читается заново каждый заказ (8 МБ, ~15 мс)."""
        h = hashlib.sha256()
        for d in (os.path.join(REPO, 'tools', 'scout'), os.path.join(REPO, 'services', 'planner-solver', 'planner'), PROBE):
            try:
                names = sorted(n for n in os.listdir(d) if n.endswith('.py'))
            except OSError:
                names = []
            for n in names:
                try:
                    h.update(n.encode() + b'\0' + open(os.path.join(d, n), 'rb').read() + b'\0')
                except OSError:
                    h.update(n.encode() + b'?')
        return h.hexdigest()[:12]

    def _prep_key(self, snap: dict, bundle: str, pr: dict) -> str:
        v = self.versions()
        part = {k: v.get(k) for k in ('export_scene', 'dump', 'scene_export')}
        try:
            bsha = _sha(os.path.join(bundle, 'entry.js'))          # по СОДЕРЖИМОМУ сборки выгрузчика, не по имени каталога (имя зависит от пути и времени файлов: рабочая копия ≠ основная)
        except OSError:
            bsha = os.path.basename(bundle)
        part.update(code=self._code_sha(), bundle=bsha, dump_export=pr['dumpExport'], prep=PREP_CACHE_VERSION)
        if ximg_on():
            part['ximg'] = 1                    # другой состав dump/ (картинки отдельно) — другая запись; выкл. — ключ прежний
        return cache_key(snap['scene_hash'], part)

    @staticmethod
    def _link_tree(src: str, dst: str) -> None:
        """Каталог ссылками на файлы (жёсткие; нельзя — копия). Дерево каталогов — своё."""
        for dp, _, fs in os.walk(src):
            out = os.path.join(dst, os.path.relpath(dp, src))
            os.makedirs(out, exist_ok=True)
            for f in fs:
                try:
                    os.link(os.path.join(dp, f), os.path.join(out, f))
                except OSError:
                    shutil.copyfile(os.path.join(dp, f), os.path.join(out, f))

    def _prep_load(self, hit: str, job: str) -> bool:
        try:
            for d in ('scene', 'dump'):
                self._link_tree(os.path.join(hit, d), os.path.join(job, d))
            os.utime(os.path.join(hit, '.ok'))
            return True
        except OSError:
            for d in ('scene', 'dump'):
                shutil.rmtree(os.path.join(job, d), ignore_errors=True)
            return False

    def _prep_store(self, root: str, key: str, job: str) -> None:
        tmp = os.path.join(root, f'{key}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}')
        try:
            os.makedirs(tmp)
            for d in ('scene', 'dump'):
                self._link_tree(os.path.join(job, d), os.path.join(tmp, d))
            open(os.path.join(tmp, '.ok'), 'w').close()
            try:
                os.replace(tmp, os.path.join(root, key))         # занято (параллельный прогон записал раньше) — оставляем его, свой убираем
            except OSError:
                pass
        except OSError:
            pass
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self._prep_prune(root)

    def _prep_prune(self, root: str) -> None:
        """Общее правило уборки: свежие по `.ok` остаются, пока сумма размеров (по видимому размеру файлов, ссылки считаются каждая) не выше предела, МБ
        (`RENDER_PREP_CACHE_MB`, по умолчанию `PREP_CACHE_MB`); остальные удаляются."""
        try:
            cap = float(os.environ.get('RENDER_PREP_CACHE_MB') or PREP_CACHE_MB) * 2 ** 20
            ents = []
            for e in os.scandir(root):
                ok = os.path.join(e.path, '.ok')
                if e.is_dir() and '.tmp-' not in e.name and os.path.isfile(ok):
                    ents.append((os.path.getmtime(ok), e.path))
            total = 0
            for i, (_, path) in enumerate(sorted(ents, reverse=True)):
                size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(path) for f in fs)
                total += size
                if total > cap and i > 0:             # самая свежая запись остаётся всегда
                    shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass

    def prep_has(self, snap: dict) -> bool:
        """Есть ли подготовленная сцена этого снимка в кэше (для подогрева витрины: сборка из кэша ассетов её не кладёт — собрать заново, если нет)."""
        try:
            pr = preset()
            key = self._prep_key(snap, self._bundle(os.path.join(self.work, 'prep-has.log')), pr)
            return os.path.isfile(os.path.join(self._prep_root(), key, '.ok'))
        except OSError:
            return False

    def _prepare(self, snap: dict, job: str, log: str, pr: dict, progress, timing: dict) -> str:
        """Шаги 1–2 с кэшем подготовленной сцены: есть по ключу — ссылки на файлы (`export` ≈ 0 с, `prep_hit` 1), нет — `_prepare_fresh` и в кэш. → каталог dump."""
        t1 = time.time()
        root = key = None
        try:
            root = self._prep_root()
            key = self._prep_key(snap, self._bundle(log), pr)
            hit = os.path.join(root, key)
            if os.path.isfile(os.path.join(hit, '.ok')) and self._prep_load(hit, job):
                check_items_found(job, snap.get('variant', {}).get('floor'))
                progress('scene')
                timing['export'], timing['dump'], timing['prep_hit'] = round(time.time() - t1, 1), 0.0, 1
                return os.path.join(job, 'dump')
        except OSError:
            root = None
        dump = self._prepare_fresh(snap, job, log, pr, progress, timing)
        check_items_found(job, snap.get('variant', {}).get('floor'))              # до кэша: неполную сцену не запоминаем
        timing['prep_hit'] = 0
        if root and key:
            self._prep_store(root, key, job)
        return dump

    def _prep_env(self) -> dict:
        return {'PYTHONPATH': os.pathsep.join([os.path.join(REPO, 'tools', 'scout'), os.path.join(REPO, 'services', 'planner-solver')]),
                'EXPORT_PREVIEW': '0' if prep_fast() else '1', 'EXPORT_SERVER_IDLE_S': f'{PREP_IDLE_S:g}'}      # быстрая подготовка: превью кадра не рисуем; простой постоянного процесса — PREP_IDLE_S

    def _export_client(self, env: dict | None = None):
        return ExportClient.of([self.python, os.path.join(PROBE, 'export_server.py')], env or self._prep_env(), os.path.join(REPO, 'tools', 'scout'), keep_gb=EXPORT_KEEP_GB, hot_gb=EXPORT_KEEP_GB - HOT_HEADROOM_GB)

    def _dump_client(self, bundle: str):
        return ExportClient.of([self.node, os.path.join(PROBE, 'demo_scene_dump.mjs'), '--serve', bundle], {'DUMP_SERVER_IDLE_S': f'{PREP_IDLE_S:g}'}, os.path.join(REPO, 'tools', 'scout'), slot='dump', keep_gb=DUMP_KEEP_GB, hot_gb=DUMP_KEEP_GB - HOT_HEADROOM_GB)

    def warm_prep(self) -> None:
        """Поднять и прогреть постоянные процессы подготовки (Python-выгрузка, Node+Chromium) ДО заказа — при старте сервиса и когда заказ включает машину; фоном, сбой не страшен
        (заказ поднимет сам). Раньше первый заказ после тишины платил холодный старт (экспорт 16 с вместо 2–3; замер T-20261118-10/6)."""
        if not (prep_fast() and persistent_on()):
            return

        def go():
            try:
                bundle = self._bundle(os.path.join(self.work, 'warm-prep.log'))
                for c in (self._export_client(), self._dump_client(bundle)):
                    c.ensure()
                self._warm_scene()
            except Exception as e:  # noqa: BLE001 — прогрев необязателен
                print(f'рендер: прогрев процессов подготовки не вышел: {type(e).__name__}: {str(e)[:100]}', flush=True)
        threading.Thread(target=go, name='render-warm-prep', daemon=True).start()

    def _warm_scene(self) -> None:
        """Один настоящий прогон подготовки (первый вариант витрины, результат выбрасываем): страница Chromium строит первую сцену (шейдеры, текстуры) и Python разбирает первые меши ДО заказа —
        иначе первый заказ платит +3 с (дамп 5 с против 2,5 на втором; замер T-20261118-10/8). Низкий приоритет в очереди тяжёлых прогонов; нет данных витрины — молча пропускаем."""
        try:
            import showcase_assets as SA
            scenes = SA.build_scenes(SA.DEMO_DATA, SA.REISSUE_ROOT, None, True, lambda *a: None)
        except Exception:  # noqa: BLE001
            return
        if not scenes:
            return
        snap = scenes[0][1]
        pr = preset()
        job = self._job_dir('gjob-w-', snap)
        shutil.rmtree(job, ignore_errors=True)
        os.makedirs(job)
        try:
            with (self._slot('warm-prep', pr, 0) if hasattr(self, '_slot') else contextlib.nullcontext()):
                self._prepare(snap, job, os.path.join(job, 'run.log'), pr, lambda s: None, {})
        finally:
            shutil.rmtree(job, ignore_errors=True)

    def _prepare_fresh(self, snap: dict, job: str, log: str, pr: dict, progress, timing: dict) -> str:
        """Шаги 1–2: данные варианта → `export_scene.py` (job/scene) → `demo_scene_dump.mjs` (job/dump). → каталог dump."""
        lim = pr['limits']
        t1 = time.time()
        fi = snap.get('frame_inputs') or {}
        v2 = key_v2_on() and bool(fi)
        if v2 and fi.get('missing'):       # ключ v2: нет файла, который сцена читает — отказ ДО подготовки (иначе кадр лёг бы под ключом без этого файла)
            raise RenderError('inputs_missing', 'Для фото не хватает файлов сцены. Попробуйте позже.', 'Some scene files are missing for the photo. Try again later.')
        key_in = hashlib.sha256(json.dumps(fi.get('assets'), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24] if v2 else ''
        # 1) данные одного варианта → меши и камеры
        data = {'room': snap['room'], 'rooms_geo': {snap['variant'].get('room_id') or 'living': snap['room']},
                'rules': snap.get('rules') or {}, 'apartment_id': snap['brief'].get('apartment'), 'build': snap['brief'].get('build'),
                'variants': [snap['variant']]}
        if v2:       # ключ v2: Python-выгрузчик герметичен — файлы только из входа комнаты, разворот мешей — закреплённые записи (`draft_render.HERMETIC`, `cycles_probe/read_guard.py`)
            data.update(hermetic=1, orient=(fi.get('scene') or {}).get('orient') or {})
        data_path = os.path.join(job, 'data.json')
        json.dump(data, open(data_path, 'w', encoding='utf-8'), ensure_ascii=False)
        progress('scene')
        env = self._prep_env()
        bundle = self._bundle(log)
        dump = os.path.join(job, 'dump')
        dlog = log + '.dump'
        # ЭКСПОРТ МЕШЕЙ и ДАМП СЦЕНЫ независимы (оба читают только data.json) — идут ПАРАЛЛЕЛЬНО (T-24/4: 22 + 9 с → max). Журналы раздельные:
        # «пропущен» читается только из журнала экспорта
        timing_d = {}

        def do_dump():
            t2 = time.time()
            self._dump_cached(data_path, bundle, dump, dlog, pr, lim, key_in)
            timing_d['dump'] = round(time.time() - t2, 1)

        def do_export():
            # МЕШ НЕ ПРОПУСКАЕМ МОЛЧА (T-20261117-19/2: в set4 диван выпал из кадра, подушка повисла в воздухе, а рендер «получился»): экспорт при сбое
            # меша печатает «<роль> пропущен» и идёт дальше. Один повтор (GLB уже докачан в кэш) — и если предмет снова пропущен, отказ ДО Blender'а
            miss = []
            for attempt in (1, 2):
                pos = os.path.getsize(log) if os.path.exists(log) else 0
                t_py = time.time()
                one_shot = lambda: run_step([self.python, os.path.join(PROBE, 'export_scene.py'), '--out', job, '--scene', 'scene=0', '--data', data_path], log,  # noqa: E731
                                            lim['exportSec'], lim['maxRssGb'], env=env, cwd=os.path.join(REPO, 'tools', 'scout'), what='меши и камеры')
                if prep_fast() and persistent_on():                # постоянный процесс: без импортов и разбора уже виденных мешей; сбой (не время) — один раз отдельным процессом, как раньше
                    try:
                        self._export_client(env).export(data_path, job, log, lim['exportSec'], lim['maxRssGb'])
                    except RenderError as e:
                        if e.code == 'render_timeout':
                            raise
                        one_shot()
                else:
                    one_shot()
                timing_d['export_py'] = round(time.time() - t_py, 2)               # стена времени процесса Python (с его запуском и выходом)
                miss = skipped_meshes(open(log, encoding='utf-8', errors='replace').read()[pos:])
                if not miss:
                    break
                print(f'рендер: меш не взят ({", ".join(miss)}), попытка {attempt}', flush=True)
            if miss:
                raise RenderError('mesh_missing', 'Не удалось загрузить модель мебели для фото. Нажмите «Повторить».',
                                  'A furniture model could not be loaded for the photo. Press "Retry".')

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as ex:
            fe, fd = ex.submit(do_export), ex.submit(do_dump)
            errs = [f.exception() for f in (fe, fd)]
        for e in errs:
            if e is not None:
                raise e
        check_ximg(dump)                                   # манифест картинок декора сходится с файлами (ximg), иначе отказ до отправки
        if v2:
            check_dump_reads(dump, fi)                     # сторож чтений: страница читала только то, что в ключе кадра (T-20261118-04/16/1)
            check_export_reads(job, fi)                    # то же для Python-выгрузчика: файлы — из входа, сеть не трогал (T-20261118-04/17/1)
            check_blender_inputs(dump, fi)                 # карты материалов, что возьмёт Blender (`maps` в scene-export.json), — активы комнаты (T-20261118-04/18/1)
        timing['export'] = round(time.time() - t1, 1)      # оба шага параллельно: стена времени
        timing['dump'] = timing_d.get('dump', 0.0)
        timing['export_py'] = timing_d.get('export_py', 0.0)
        tr: dict = {}                                      # трасса по шагам (T-20261118-09/1): что внутри Python-экспорта и внутри браузерной выгрузки (дамп из кэша — без `node`)
        for path, skip in ((log, None), (dlog, 'py')):
            try:
                tr.update({k: v for k, v in parse_trace(open(path, encoding='utf-8', errors='replace').read()).items() if k != skip})
            except OSError:
                pass
        if tr:
            timing['trace'] = tr
        try:
            with open(log, 'ab') as lf, open(dlog, 'rb') as df:
                lf.write(df.read())
            os.remove(dlog)
        except OSError:
            pass
        return dump

    def _dump_cached(self, data_path: str, bundle: str, dump: str, dlog: str, pr: dict, lim: dict, key_in: str = '') -> None:
        """Дамп сцены (Chromium, ~9 с) — кэш по хешу входа: данные варианта + сборка выгрузчика + режим. Повтор того же варианта — копия файлов (жёсткие ссылки)."""
        # по СОДЕРЖИМОМУ сборки выгрузчика (sha entry.js), не по имени каталога (имя — от пути и времени файлов: пересборка без правок кода кэш не терялась) — решение директора 18.11;
        # быстрый режим (`RENDER_PREP_FAST`) и содержимое файлов окружения, что страница читает с диска (`scene_inputs.env_sha`), — в хеш: смена режима/картинки — новый дамп
        try:
            bsha = _sha(os.path.join(bundle, 'entry.js'))
        except OSError:
            bsha = os.path.basename(bundle)
        import scene_inputs as _SI
        h = hashlib.sha256(open(data_path, 'rb').read() + b'|' + bsha.encode() + b'|' + str(pr['dumpExport']).encode() + b'|' + b'fast=' + str(int(prep_fast())).encode()
                           + b'|' + _SI.env_sha().encode() + (b'|ximg=1' if ximg_on() else b'') + (b'|v2=' + key_in.encode() if key_in else b'')).hexdigest()[:24]
        root = os.environ.get('RENDER_DUMP_CACHE') or os.path.expanduser('~/scout-cache/render-dump')
        hit = os.path.join(root, h)
        if os.path.isfile(os.path.join(hit, '.ok')):
            os.makedirs(dump, exist_ok=True)
            for f in os.listdir(hit):
                if f == '.ok':
                    continue
                if os.path.isdir(os.path.join(hit, f)):                  # dump/img/ — картинки декора (ximg): дерево ссылок
                    self._link_tree(os.path.join(hit, f), os.path.join(dump, f))
                    continue
                try:
                    os.link(os.path.join(hit, f), os.path.join(dump, f))
                except OSError:
                    shutil.copyfile(os.path.join(hit, f), os.path.join(dump, f))
            os.utime(os.path.join(hit, '.ok'))
            return
        extra = ['export=' + pr['dumpExport'], *([] if prep_fast() else ['local=0', 'settle=0']), *(['ximg=1'] if ximg_on() else []), *(['hermetic=1'] if key_in else [])]
        one_shot = lambda: run_step([self.node, os.path.join(PROBE, 'demo_scene_dump.mjs'), data_path, '0', bundle, dump, *extra], dlog,  # noqa: E731
                                    lim['dumpSec'], lim['maxRssGb'], what='декор и отделка')
        if prep_fast() and persistent_on():                        # постоянный Chromium со страницей: без запуска и без повторного разбора мешей; сбой (не время) — отдельным процессом, как раньше
            try:
                self._dump_client(bundle).call(
                    {'cmd': 'dump', 'data': data_path, 'idx': 0, 'out': os.path.dirname(dump), 'log': dlog, 'extra': extra}, lim['dumpSec'], lim['maxRssGb'])
            except RenderError as e:
                if e.code == 'render_timeout':
                    raise
                one_shot()
        else:
            one_shot()
        try:
            os.makedirs(root, exist_ok=True)
            tmp = f'{hit}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}'
            os.makedirs(tmp)
            for dp, _dn, fs in os.walk(dump):                  # с подкаталогом img/ (ximg)
                out = os.path.join(tmp, os.path.relpath(dp, dump))
                os.makedirs(out, exist_ok=True)
                for f in fs:
                    shutil.copyfile(os.path.join(dp, f), os.path.join(out, f))
                    os.chmod(os.path.join(out, f), 0o444)      # после записи — только чтение (прогоны держат жёсткие ссылки на эти файлы)
            open(os.path.join(tmp, '.ok'), 'w').close()
            try:
                os.replace(tmp, hit)             # занято (параллельный прогон записал раньше) — оставляем его, свой убираем
            except OSError:
                shutil.rmtree(tmp, ignore_errors=True)
            # держим 60 последних (по `.ok`), остальное — прочь
            ents = sorted((e for e in os.scandir(root) if e.is_dir() and '.tmp-' not in e.name),
                          key=lambda e: os.path.getmtime(os.path.join(e.path, '.ok')) if os.path.isfile(os.path.join(e.path, '.ok')) else 0, reverse=True)
            for e in ents[60:]:
                shutil.rmtree(e.path, ignore_errors=True)
        except OSError:
            pass

    def _finish(self, snap: dict, outs: dict, out_dir: str, pr: dict, timing: dict, t0: float, job: str) -> dict:
        """Шаг 4: JPEG и мета — каталогом по ключу (подменой, meta последней); стадия `save` объявлена вызывающим."""
        from PIL import Image  # noqa: F811
        tmp = out_dir + '.tmp'
        shutil.rmtree(tmp, ignore_errors=True)
        os.makedirs(tmp)
        size, sha = None, {}
        for cam, png in outs.items():
            im = Image.open(png)
            jp = os.path.join(tmp, f'{cam}.jpg')
            if im.format == 'JPEG':
                size = [im.width, im.height]
                shutil.copyfile(png, jp)               # T-24/11: JPEG с машины (кодировал Blender) кладём как есть — перекодирование не нужно
            else:
                im = im.convert('RGB')
                size = [im.width, im.height]
                im.save(jp, 'JPEG', quality=pr['jpegQuality'], optimize=True)
            sha[cam] = hashlib.sha256(open(jp, 'rb').read()).hexdigest()     # имя кадра для «Улучшить» (как у кадров браузера: sha256 JPEG)
            mk = os.path.splitext(png)[0] + '.mask.png'
            if os.path.isfile(mk):
                pack_mask(mk, os.path.join(tmp, f'{cam}.mask.png'))              # маска поверхностей рядом с кадром (приглушение солнечных пятен «Улучшить»), палитрой
        timing['total'] = round(time.time() - t0, 1)
        meta = {'scene_hash': snap['scene_hash'], 'snapshot_version': snap['v'], 'size': size, 'sha': sha, 'versions': self.versions(), 'timing': timing,
                'executor': self.name, 'ts': int(time.time()), 'source': snap.get('source')}
        if snap.get('live_cam'):
            meta['cams'] = list(frame_cams(snap))
        nm = bez_modeli(os.path.join(job, 'dump'), os.path.join(job, 'scene'))
        if nm:
            meta['no_model'] = nm             # предметы без товара: на кадре их нет (страница скажет человеку, Z87 шаг 4)
        if snap.get('scene_digest') and self.versions().get('space'):       # ключ v2: что лежит под ключом — отпечаток сцены и версии программы (сверка принятого кадра — этап 2)
            meta.update(space=self.versions()['space'], scene_digest=snap['scene_digest'])
        json.dump(meta, open(os.path.join(tmp, 'meta.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        shutil.rmtree(out_dir, ignore_errors=True)
        os.replace(tmp, out_dir)
        shutil.rmtree(job, ignore_errors=True)
        return {'timing': timing, 'executor': self.name}


def masks_wanted() -> bool:
    """Маски поверхностей (пол/стена) после кадров — для приглушения «солнечных пятен» в «Улучшить» (T-20261118-05). Только по `RENDER_MASKS=1` (не пресет:
    пресет входит в ключ кэша кадров, а маска кадр не меняет). Пока считает только `LocalCpuExecutor`; машина Salad — отдельной задачей."""
    return os.environ.get('RENDER_MASKS') == '1'


def pack_mask(src: str, dst: str) -> None:
    """Маска поверхностей → PNG с палитрой из четырёх цветов (чёрный — прочее, красный — пол, зелёный — стена, синий — акцентная стена): каждый пиксель — к ближайшему
    (края сглаживания Blender не дают «полупол»); 1/4 кадра ≈ 2 КБ вместо 24 КБ RGB (655 КБ у полного размера). Не читается — оставляем как есть."""
    from PIL import Image
    import numpy as np
    try:
        a = np.asarray(Image.open(src).convert('RGB'))
        cls = np.where(a.max(axis=2) < 128, 0, 1 + a.argmax(axis=2)).astype('uint8')       # 0 прочее, 1 R пол, 2 G стена, 3 B акцент
        im = Image.fromarray(cls, 'P')
        im.putpalette([0, 0, 0, 255, 0, 0, 0, 255, 0, 0, 0, 255] + [0] * (768 - 12))
        im.save(dst, 'PNG', optimize=True)
    except Exception:  # noqa: BLE001
        shutil.copyfile(src, dst)


class LocalCpuExecutor(SceneExecutor):
    """Blender Cycles на процессоре DEV под общей очередью тяжёлых прогонов (`heavy_slot`): задание держит слот на ВЕСЬ путь
    (сцена + оба кадра) — между шагами память и ядра не отдаём, чтобы пара не растянулась из-за чужих прогонов."""
    name = 'local-cpu'

    def render(self, snap: dict, out_dir: str, progress) -> dict:
        import render_snapshot as RS  # noqa: F401
        pr = preset()
        lim = pr['limits']
        if not os.path.isfile(self.blender):
            raise ExecutorUnavailable('render_unavailable', 'Снимок сейчас недоступен. Попробуйте позже.', 'The photo is unavailable right now. Try again later.')
        sys.path.insert(0, os.path.join(REPO, 'tools', 'ops'))
        import heavy_slot as HS
        job = self._job_dir('job-', snap)
        os.makedirs(job)
        log = os.path.join(job, 'run.log')
        t0, timing = time.time(), {}
        with HS.heavy_slot('photo-render-' + snap['scene_hash'][:8], min_gb=pr['min_gb'], cores=pr['cores'], prio=HS.order_class()) as hs:
            timing['slot_wait'] = round(float(hs.get('waited_s', 0)), 1) if isinstance(hs, dict) else 0
            dump = self._prepare(snap, job, log, pr, progress, timing)
            if qa_gate_on():          # ворота (шаг 5): ошибка предпроверки — Blender не запускаем
                brak = qa_preflight_brak(dump, os.path.join(job, 'scene'))
                if brak:
                    raise RenderBrak(brak, 'до рендера')
            # 3) Blender по кадру на ракурс
            outs = {}
            for cam in frame_cams(snap):
                progress(cam)
                t1 = time.time()
                png = os.path.join(job, f'{cam}.png')
                cmd = [self.blender, '-b', '-P', os.path.join(PROBE, 'render_cycles.py'), '--', '--scene-dir', os.path.join(job, 'scene'),
                       '--cam', cam, '--out', png, '--samples', str(pr['samples']), '--pct', str(pr['pct']), '--threads', str(pr['threads']),
                       '--demo-glb', os.path.join(dump, 'demo_nodes.glb'), '--demo-nodes', os.path.join(dump, 'demo_nodes_uuids.json'),
                       '--export', os.path.join(dump, 'scene-export.json'), '--public', self.public, *pr['flags'], *live_flags(snap, pr)]
                if masks_wanted():
                    import jobs_proto as _JP
                    cmd += ['--mask-out', os.path.join(job, f'{cam}.mask.png'), '--mask-scale', str(_JP.MASK_SCALE)]     # маска пола/стен 1/4 размера после кадра — для «Улучшить»
                run_step(cmd, log, lim['blenderSecPerFrame'], lim['maxRssGb'], what=f'кадр {cam}')
                if not os.path.isfile(png):
                    raise RenderError('render_failed', 'Рендер не дал кадра. Нажмите «Повторить».', 'The render produced no frame. Press "Retry".')
                timing[cam] = round(time.time() - t1, 1)
                outs[cam] = png
                if qa_gate_on():      # кадровый брак: второй кадр не считаем, пара не публикуется и в кэш не ложится (`_finish` не вызывается)
                    brak = qa_frame_brak(qa_read_report(png), cam)
                    if brak:
                        raise RenderBrak(brak, f'кадр {cam}')
            if _dir_mb(job) > lim['maxJobDiskMb']:
                raise RenderError('render_failed', 'Рендер не удался. Нажмите «Повторить».', 'The render failed. Press "Retry".')
        progress('save')
        return self._finish(snap, outs, out_dir, pr, timing, t0, job)


class LocalMachine:
    """Связь исполнителя с контроллером машины рендера (`render_gpu/render_machine.py`): состояние — чтение файла `state.json` (без Salad и без
    блокировки: запись подменой), событие заказа — `pulse`. Подменяется в тестах."""

    def __init__(self):
        import render_machine as RM
        self.RM = RM

    def rules(self) -> dict:
        return self.RM.load_rules()

    def state(self) -> dict:
        try:
            return json.load(open(os.path.join(self.RM.STATE_DIR, 'state.json'), encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def pulse(self, busy_s: float = 0.0, kind: str | None = None) -> None:
        self.RM.pulse(busy_s, kind=kind)

    def turn_on(self, by: str) -> str:
        """Включить машину тем же путём, что кнопка бота (`render_machine.py on`): предел дня и замок — в контроллере. → строка ответа."""
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(HERE, 'render_gpu', 'render_machine.py'), 'on', '--by', by], capture_output=True, text=True, timeout=180)
        return (r.stdout or r.stderr or '').strip()[:300]

    def turn_off(self, by: str) -> str:
        """Выключить машину (`render_machine.py off`, остановка подтверждается контроллером). → строка ответа."""
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(HERE, 'render_gpu', 'render_machine.py'), 'off', '--by', by], capture_output=True, text=True, timeout=300)
        return (r.stdout or r.stderr or '').strip()[:300]

    def set_note(self, text: str) -> None:
        self.RM.set_note(text)


# причина «машина не годна» → (код, RU, EN). Текст для человека — про снимок, без слов «машина/рендер/запасной» (владелец 18.11, TG 1892); причина — в КОДЕ и журнале.
# Пока заказ считается на запасном, надпись ожидания строит очередь (`RenderQueue._fill`: «Снимок будет готов через ≈N мин…»); эти тексты видны, только если запасного нет (отказ заказа)
NO_PHOTO = ('Снимок сейчас сделать не получается. Попробуйте чуть позже.',
            'The photo cannot be made right now. Please try again a little later.')
GATE_TEXT = {
    'off': ('gpu_off',) + NO_PHOTO,
    'warming': ('gpu_warming',) + NO_PHOTO,
    'degraded': ('gpu_degraded',) + NO_PHOTO,
    'controller_silent': ('gpu_degraded',) + NO_PHOTO,
}
# отказ включить/дождаться машину по заказу человека → (код, RU, EN) (T-20261118-10/7)
WAKE_TEXT = {
    'cap': ('gpu_day_cap',) + NO_PHOTO,
    'wake_failed': ('gpu_wake_failed',) + NO_PHOTO,
    'warm_timeout': ('gpu_warm_timeout',) + NO_PHOTO,
    'no_machine': ('gpu_no_machine',) + NO_PHOTO,      # обе площадки отказали окончательно (Salad без кредитов, у Clore нет сервера/денег): ждать 45 мин незачем
}
PHOTO_NEXT_S = 25.0                              # запас, если в правилах нет `photo_next_s` (источник — правила)
WAKE_MAX_S, WAKE_TYPICAL_S = 360.0, 180.0      # потолок ожидания прогрева заказом и типичный прогрев (замеры 18.11: 2,1 и 6,4 мин); настройка — `render_machine.executor.wake_max_s/wake_typical_s`

GPU_FAILED = NO_PHOTO


class _Moved(Exception):
    """Площадку задания сняли, а результата нет: задание отменено, его надо отдать заново (новый номер) другой площадке."""


class _CapsOf:
    """Заявленное воркером Clore (`caps` отметки готовности) в том же виде, что `state.frames` / `state.masks` машины Salad."""

    def __init__(self, order: dict):
        self.order = order

    def state(self) -> dict:
        import render_machine as RM
        return {'frames': RM.caps_frames(self.order), 'masks': RM.caps_masks(self.order)}


class _Fmt2Skip(Exception):
    """fmt 2 сейчас недоступен (приёмник без ассетов, сбой выгрузки): заказ уходит по fmt 1 — до задания машине дело не дошло."""


_SHA_MEMO: dict = {}          # (путь, размер, mtime_ns, inode) → sha256: файлы кэша PNG/дампа неизменны (read-only, жёсткие ссылки), повторный заказ хеша не считает


def file_sha256(path: str) -> tuple:
    """(sha256, размер) файла; хеш помнится по (путь, размер, mtime, inode)."""
    import jobs_proto as JP
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime_ns, st.st_ino)
    h = _SHA_MEMO.get(key)
    if h is None:
        if len(_SHA_MEMO) > 4000:
            _SHA_MEMO.clear()
        h = _SHA_MEMO[key] = JP.sha256_file(path)
    return h, st.st_size


PREP_CACHE_MB = 3000            # предел кэша подготовленных сцен (видимый размер, ссылки считаются каждая; на диске ≈ в 6 раз меньше: текстуры — ссылки на общие файлы)
PREP_CACHE_VERSION = 1          # формат записи кэша подготовленных сцен: сменился состав каталога — вверх
ASSET_RULES = 3                # версия правила «что ассет» (`asset_kind`/`asset_min_bytes`): растёт при его смене — кэш сборки витрины (`showcase_assets.py`) её учитывает
NPZ_ASSET_MIN = 64 * 1024      # мелкие npz (стены, проёмы — десятки байт…КБ) остаются в пакете: на ассет они дороже, чем в архиве
IMG_ASSET_MIN = 16 * 1024      # картинки декора `dump/img/` (ximg): мелкие едут в пакете, от 16 КБ — ассеты по хешу


def check_blender_inputs(dump: str, inputs: dict) -> None:
    """Карты, что Blender возьмёт из `public/` по `dump/scene-export.json`, должны быть во входе комнаты (`render_input.check_blender_maps`); иначе отказ ДО Blender."""
    import render_input as RI
    try:
        with open(os.path.join(dump, 'scene-export.json'), encoding='utf-8') as f:
            exp = json.load(f)
    except (OSError, ValueError):
        raise RenderError('reads_missing', 'Сцену для фото не удалось проверить. Нажмите «Повторить».', 'The photo scene could not be verified. Press "Retry".')
    bad = RI.check_blender_maps(inputs, exp)
    if bad:
        print('рендер: сторож входа Blender — ' + '; '.join(bad[:6]), flush=True)
        raise RenderError('inputs_undeclared', 'Сцену для фото не удалось проверить. Нажмите «Повторить».', 'The photo scene could not be verified. Press "Retry".')


def check_export_reads(job: str, inputs: dict) -> None:
    """Сторож чтений Python-выгрузчика (ключ кадра v2): `<job>/reads-py.json` (`cycles_probe/read_guard.py`) сверяется с входом комнаты (`render_input.check_reads_py`).
    Нет файла или нарушение (чтение вне входа, другой sha256, попытка сети) — отказ ДО рендера, как у дампера."""
    import render_input as RI
    try:
        with open(os.path.join(job, 'reads-py.json'), encoding='utf-8') as f:
            reads = json.load(f)
    except (OSError, ValueError):
        raise RenderError('reads_missing', 'Сцену для фото не удалось проверить. Нажмите «Повторить».', 'The photo scene could not be verified. Press "Retry".')
    bad = RI.check_reads_py(inputs, reads)
    if bad:
        print('рендер: сторож чтений выгрузчика — ' + '; '.join(bad[:6]), flush=True)
        raise RenderError('inputs_undeclared', 'Сцену для фото не удалось проверить. Нажмите «Повторить».', 'The photo scene could not be verified. Press "Retry".')


def check_dump_reads(dump: str, inputs: dict) -> None:
    """Сторож чтений дампера (ключ кадра v2): `dump/reads.json` сверяется с активами комнаты (`render_input.check_reads`). Нет файла или нарушение — отказ ДО рендера:
    кадр под ключом, который не видит прочитанный файл, хуже отсутствующего."""
    import render_input as RI
    try:
        with open(os.path.join(dump, 'reads.json'), encoding='utf-8') as f:
            reads = json.load(f)
    except (OSError, ValueError):
        raise RenderError('reads_missing', 'Сцену для фото не удалось проверить. Нажмите «Повторить».', 'The photo scene could not be verified. Press "Retry".')
    bad = RI.check_reads(inputs, reads)
    if bad:
        print('рендер: сторож чтений дампера — ' + '; '.join(bad[:6]), flush=True)
        raise RenderError('inputs_undeclared', 'Сцену для фото не удалось проверить. Нажмите «Повторить».', 'The photo scene could not be verified. Press "Retry".')


def check_ximg(dump: str) -> None:
    """Контракт с дампером (T-20261118-10): `dump/demo_images.json` = {v:1, images:[{file:'img/<32 hex>.<png|jpg>', sha256, bytes}]}; каждая запись — файл в dump/img с тем же размером,
    хеш содержимого совпадает, имя = первые 32 hex хеша; лишних файлов в dump/img нет. Манифеста нет — картинки внутри GLB (как раньше), проверять нечего. Расхождение — отказ подготовки
    (молча пропустить нельзя: машина получила бы GLB с битыми ссылками)."""
    mp = os.path.join(dump, 'demo_images.json')
    if not os.path.isfile(mp):
        return
    bad = None
    try:
        man = json.load(open(mp, encoding='utf-8'))
        listed = set()
        for it in man.get('images') or []:
            f, sha, n = it['file'], it['sha256'], int(it['bytes'])
            if not (f.startswith('img/') and '/' not in f[4:] and f[4:].split('.')[0] == sha[:32] and f.rsplit('.', 1)[-1] in ('png', 'jpg')):
                bad = f'имя {f}'
                break
            p = os.path.join(dump, f)
            h, size = file_sha256(p)
            if size != n or h != sha:
                bad = f'содержимое {f}'
                break
            listed.add(f[4:])
        if bad is None:
            extra = set(os.listdir(os.path.join(dump, 'img'))) - listed if os.path.isdir(os.path.join(dump, 'img')) else set()
            if extra:
                bad = f'лишние файлы {sorted(extra)[:3]}'
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        bad = f'{type(e).__name__}: {str(e)[:80]}'
    if bad:
        print(f'рендер: картинки декора — манифест не сходится ({bad})', flush=True)
        raise RenderError('render_failed', 'Рендер не удался. Нажмите «Повторить».', 'The render failed. Press "Retry".')


def asset_min_bytes(rel: str) -> int:
    """Меньше этого размера файл вида `asset_kind` в ассеты не идёт (едет в маленьком пакете)."""
    if rel.startswith('dump/img/'):
        return IMG_ASSET_MIN
    return NPZ_ASSET_MIN if rel.endswith('.npz') else 1


def asset_kind(rel: str) -> str | None:
    """Что из файлов задания — НЕИЗМЕНЯЕМЫЙ ассет (по хешу на приёмнике и машине), а что едет в маленьком пакете. Правило общее, без особых случаев:
    текстуры сцены (PNG), GLB декора, карты отделки (public/), программа рендера и её данные. Меши предметов сцены (`scene/m*.npz` от 64 КБ, T-24/8) — тоже ассеты. Карта сцены, мелкие npz, отделка и uuid — в пакете."""
    if rel.startswith('scene/tex/'):
        return 'tex'
    if rel.startswith('scene/') and rel.endswith('.npz'):
        return 'glb'                 # меш предмета сцены (T-24/8): тот же вид, что GLB декора — «меш»; отдельного вида нет, чтобы не пересобирать образ воркера
    if rel == 'dump/demo_nodes.glb':
        return 'glb'
    if rel.startswith('dump/img/'):
        return 'tex'                 # картинки декора отдельными файлами (ximg, T-20261118-10): имя = хеш содержимого, лежат рядом с GLB, машина держит горячими
    if rel.startswith('public/'):
        return 'map'
    if rel.startswith('tools/scout/') and rel.endswith('.py'):
        return 'code'
    if (rel.startswith('data/flat3d/') or rel.startswith('tools/scout/rules/')) and rel.endswith('.json'):
        return 'data'                # правила, которые читает код рендера (rules/flat-orient.json, 10.12) — тоже данные-ассет, не в маленький пакет
    return None


def JP_verdict(ex) -> tuple:
    """(годна ли, причина) по данным контроллера — для текстов страницы."""
    import jobs_proto as JP
    m = ex.machine()
    return JP.machine_verdict(m.state() or {}, ex.now(), m.rules())


class SaladGpuExecutor(SceneExecutor):
    """Машина рендера на Salad (T-20261117-24/2): сцена собирается на DEV тем же правилом, что у `local-cpu` (`SceneExecutor._prepare`), уходит пакетом
    в хранилище приёмника (`renderjobs/<задание>/`), воркер на машине (`render_gpu/render_worker.py`) считает ПАРУ ракурсов одним Blender
    (`--cam C1,C2 --persistent 1`) и кладёт кадры обратно; исполнитель их забирает и сохраняет как `local-cpu` (JPEG + meta). Ход % — те же стадии
    (`scene`, `C1`, `C2`, `save`): стадии C1/C2 — по `progress.json` воркера.
    Машина не включена/не прогрелась/не отвечает/не взяла задание/сбой — `ExecutorUnavailable` (решение — ДАННЫМИ из `state.json` контроллера и
    ответов воркера), запасной путь решает `Fallback`. Автостоп машины от последнего события: заказ и конец пары зовут `pulse`; пока пара в работе,
    ждущий исполнитель продлевает «занято» (`pulse --busy`)."""
    name = 'salad-gpu'

    def __init__(self, env=os.environ, sink=None, machine=None, clock=time.time, sleep=time.sleep):
        super().__init__(env)
        self.env, self._sink, self._machine, self.now, self.sleep = env, sink, machine, clock, sleep
        self._fmt2_dead_until = 0.0      # приёмник без ассетов (404 на /have): до этого момента fmt 2 не пробуем
        self._wake_lock = threading.Lock()   # включение машины по заказу: одно на все ждущие заказы

    # ——— зависимости (лениво: DEV без машины рендера не должен падать при создании исполнителя)
    def machine(self):
        if self._machine is None:
            self._machine = LocalMachine()
        return self._machine

    def sink(self):
        if self._sink is None:
            sys.path.append(os.path.join(HERE, 'salad'))
            import jobs_proto as JP
            tok = self.env.get('RENDER_SINK_TOKEN') or self.env.get('MESH_SINK_TOKEN') or ''
            base = self.env.get('RENDER_SINK_URL') or self.env.get('MESH_SINK_URL') or 'https://remont-lab.online/mesh-sink'
            if not tok:
                try:
                    import migrate_groups
                    import sink_health
                    migrate_groups.env_from_file()      # ключ Salad и SALAD_GROUP — из salad.env (вне git), как у сторожей; токен приёмника — из группы-донора
                    tok = sink_health.sink_token()
                except Exception:  # noqa: BLE001 — нет токена = нет хранилища = запасной путь
                    tok = ''
            if not tok:
                raise ExecutorUnavailable('gpu_no_sink', *GATE_TEXT['degraded'][1:])
            self._sink = JP.Sink(base, tok)
        return self._sink

    def gate(self) -> dict:
        """Годна ли машина СЕЙЧАС (данные контроллера) → правила; иначе `ExecutorUnavailable` с парой RU/EN."""
        import jobs_proto as JP
        m = self.machine()
        rules = m.rules()
        st = m.state()
        ok, why = JP.machine_verdict(st, self.now(), rules)
        if not ok and not self.clore_live(rules, st or {}):
            raise ExecutorUnavailable(*GATE_TEXT.get(why, GATE_TEXT['degraded']))
        return rules

    def platform(self, m, rules: dict) -> tuple:
        """Кому отдать задание СЕЙЧАС → (площадка, чьи `caps` читать): годный Salad; иначе готовый Clore; ни того ни другого — Salad (приговор вынесет `_wait`)."""
        import jobs_proto as JP
        if not self.clore_cfg(rules):
            return 'salad', m
        st = m.state() or {}
        order = None if JP.machine_verdict(st, self.now(), rules)[0] else self.clore_live(rules, st)
        return ('clore', _CapsOf(order)) if order else ('salad', m)

    def available(self) -> bool:
        """Машина годна сейчас по данным контроллера (то же решение, что `gate`, без исключения). Сбой чтения — «нет»: срок честнее длинный."""
        try:
            self.gate()
            return True
        except Exception:  # noqa: BLE001
            return False

    def warm_ok(self) -> bool:
        """Заготовка кадров (T-20261118-07) берётся, только пока машина годна (прогрета); выключена — заготовка ждёт, процессор DEV не занимает."""
        return self.available()

    def _slot(self, label: str, pr: dict, prio: int | None = None):
        """Общая очередь тяжёлых прогонов — только на сборку сцены на DEV (ожидание машины рендера процессор DEV не занимает). `prio` по умолчанию — класс заказа покупателя (`heavy_slot.order_class()`, правила heavy-slot.json → priority);
        фоновые шаги (подогрев витрины, `render_gpu/showcase_assets.py`) берут 0 и уступают заказам."""
        sys.path.insert(0, os.path.join(REPO, 'tools', 'ops'))
        import heavy_slot as HS
        return HS.heavy_slot(label, min_gb=pr['min_gb'], cores=2, prio=HS.order_class() if prio is None else prio, timeout=HS.background_timeout_s(label),   # фоновый подогрев не стоит в очереди бесконечно (T-20261204-29)
                             no_slot=os.environ.get('RENDER_SLOT') == '0')   # `RENDER_SLOT=0` — только платные пробы на машине: очередь чужих прогонов её не держит

    def _gpu_unavailable(self, code: str) -> ExecutorUnavailable:
        return ExecutorUnavailable(code, *GPU_FAILED)

    def _bundle_files(self, job: str) -> dict:
        """Состав пакета: сцена, декор/отделка, программа рендера и её данные, карты материалов, на которые ссылается отделка."""
        dump = os.path.join(job, 'dump')
        files = {'scene': os.path.join(job, 'scene'),
                 'tools/scout/cycles_probe/render_cycles.py': os.path.join(PROBE, 'render_cycles.py'),
                 'tools/scout/wall_art.py': os.path.join(REPO, 'tools', 'scout', 'wall_art.py'),      # render_cycles.py с 17.11 берёт правило картин оттуда (только stdlib)
                 'data/flat3d/wall-art.json': os.path.join(REPO, 'data', 'flat3d', 'wall-art.json'),
                 'tools/scout/flat_orient.py': os.path.join(REPO, 'tools', 'scout', 'flat_orient.py'),      # wall_art/mirror_plane с 10.12 берут правило ориентации плоских (a1)
                 'tools/scout/rules/flat-orient.json': os.path.join(REPO, 'tools', 'scout', 'rules', 'flat-orient.json'),
                 'tools/scout/remlab_tmp.py': os.path.join(REPO, 'tools', 'scout', 'remlab_tmp.py'),      # импорт селфтеста flat_orient (только stdlib): test_render_bundle_guard требует везти всё, что импортируется
                 # сторож кадров (render-qa-gate-01, 18.11): render_cycles.py импортирует frame_qa всегда; правила и классы штор — данными
                 'tools/scout/cycles_probe/frame_qa.py': os.path.join(PROBE, 'frame_qa.py'),
                 'tools/scout/cycles_probe/shell_geom.py': os.path.join(PROBE, 'shell_geom.py'),      # оболочка комнаты по контуру (T-20261217-z68-foto-kontur): render_cycles.py импортирует при комнате с shell
                 'data/flat3d/frame-qa-rules.json': os.path.join(REPO, 'data', 'flat3d', 'frame-qa-rules.json'),
                 'data/flat3d/textile.json': os.path.join(REPO, 'data', 'flat3d', 'textile.json')}
        for n in ('demo_nodes.glb', 'demo_nodes_uuids.json', 'scene-export.json', 'scene_info.json', 'dump_keys.json'):   # последние два — для сторожа кадров: снимок оплачиваемых позиций и ключи выгрузки (без них предпроверка на машине слепа)
            files['dump/' + n] = os.path.join(dump, n)
        if os.path.isfile(os.path.join(dump, 'demo_images.json')):        # ximg: манифест и картинки декора (рядом с GLB, uri `img/<имя>`)
            files['dump/demo_images.json'] = os.path.join(dump, 'demo_images.json')
        if os.path.isdir(os.path.join(dump, 'img')):
            files['dump/img'] = os.path.join(dump, 'img')
        try:
            exp = json.load(open(os.path.join(dump, 'scene-export.json'), encoding='utf-8'))
        except (OSError, ValueError):
            exp = {}
        seen, stack = set(), [exp]
        while stack:                                     # карты — любые строки-пути в отделке, которые есть в public/
            v = stack.pop()
            if isinstance(v, dict):
                stack.extend(v.values())
            elif isinstance(v, list):
                stack.extend(v)
            elif isinstance(v, str) and v.startswith('/') and len(v) < 200 and v not in seen:
                seen.add(v)
                p = os.path.normpath(os.path.join(self.public, v.lstrip('/')))
                if p.startswith(self.public + os.sep) and os.path.isfile(p):
                    files['public/' + v.lstrip('/')] = p
        pf = [str(x) for x in preset().get('flags', [])]
        for flag in ('--hdri', '--fabric'):           # небо (HDRI) и карта ткани пресета: голое имя файла; сам файл — `data/flat3d/render-assets/`, в пакете — `public/render-assets/` (ассет вида map, кэш машины; render_cycles.py:_asset_path)
            nm = pf[pf.index(flag) + 1] if flag in pf and pf.index(flag) + 1 < len(pf) else ''
            src = os.path.join(REPO, 'data', 'flat3d', 'render-assets', nm) if nm and os.path.basename(nm) == nm else ''
            if src and os.path.isfile(src):
                files['public/render-assets/' + nm] = src
        return files

    def _split_assets(self, files: dict) -> tuple:
        """`_bundle_files` → (маленький пакет {путь в архиве: файл}, ассеты [ссылки {path, sha256, size, kind}], {sha256: файл на DEV}).
        Ассетом файл становится, только если путь годится как плоское имя (`valid_rel_path`), размер в пределах и число ассетов не больше потолка; иначе едет в пакете."""
        import jobs_proto as JP
        small, assets, src = {}, [], {}
        items = []
        for arc, p in files.items():
            if os.path.isdir(p):
                for dp, dn, fs in os.walk(p):
                    dn.sort()
                    items += [(os.path.join(arc, os.path.relpath(os.path.join(dp, f), p)).replace(os.sep, '/'), os.path.join(dp, f)) for f in sorted(fs)
                              if not os.path.islink(os.path.join(dp, f))]
            elif os.path.isfile(p):
                items.append((arc, p))
        for rel, p in sorted(items):
            kind = asset_kind(rel)
            if kind and len(assets) < JP.ASSET_MAX_N and JP.valid_rel_path(rel):
                sha, size = file_sha256(p)
                if asset_min_bytes(rel) <= size <= JP.ASSET_MAX_MB * 2 ** 20:
                    assets.append(JP.asset_ref(rel, sha, size, kind))
                    src.setdefault(sha, p)
                    continue
            small[rel] = p
        return small, assets, src

    def _send_fmt1(self, sink, job: str, jid: str, pr: dict, ex: dict, timing: dict, masks: bool = False, cams: tuple = CAMS, extra: tuple = (), name: str = 'job.json') -> None:
        """fmt 1: всё одним пакетом (как в T-24/2). Не принял приёмник — `gpu_upload`; пакет больше потолка — `gpu_bundle_big`."""
        import jobs_proto as JP
        t1 = self.now()
        tgz = os.path.join(job, 'bundle.tgz')
        sha = JP.pack_bundle(self._bundle_files(job), tgz)
        bundle = f'bundle-{sha}.tgz'
        timing['pack'] = round(self.now() - t1, 1)
        cap_mb = float(ex.get('bundle_max_mb', 95))      # приёмник и Caddy не примут больше (Caddy режет тело на 100 МБ): откат на CPU сразу и с понятной причиной
        if os.path.getsize(tgz) > cap_mb * 2 ** 20:
            print(f'рендер: пакет сцены {os.path.getsize(tgz) / 2 ** 20:.0f} МБ > {cap_mb:g} МБ — на машину не отдаём', flush=True)
            raise self._gpu_unavailable('gpu_bundle_big') from None
        t1 = self.now()
        try:
            sink.put_file(f'{JP.PREFIX}/{jid}/{bundle}', tgz)
            jobj = JP.new_job(jid, bundle, sha, ['--samples', pr['samples'], '--pct', pr['pct'], '--threads', pr['threads'], *pr['flags'], *extra],
                              {'blenderSec': pr['limits']['blenderSecPerFrame']}, cams=cams, now=self.now(), masks=masks)
            sink.put(f'{JP.PREFIX}/{jid}/{name}', json.dumps(jobj, ensure_ascii=False).encode())       # ПОСЛЕДНИМ
        except JP.SinkError as e:
            print(f'рендер: хранилище не приняло пакет: {e}', flush=True)
            raise self._gpu_unavailable('gpu_upload') from None
        timing['upload'] = round(self.now() - t1, 1)

    def _send_fmt2(self, sink, job: str, jid: str, pr: dict, ex: dict, timing: dict, frames: str = 'png', masks: bool = False, cams: tuple = CAMS, extra: tuple = (), name: str = 'job.json') -> None:
        """fmt 2 (T-20261117-24/5): ассеты — по хешу в `renderassets` приёмника (спросили «каких нет» и досылаем недостающее ДО `job.json`), маленький пакет —
        в каталог задания, `job.json` (v=2, манифест) ПОСЛЕДНИМ. Любой сбой до задания — `_Fmt2Skip` (заказ пойдёт по fmt 1), машине ничего не ушло."""
        import jobs_proto as JP
        t1 = self.now()
        small, assets, src = self._split_assets(self._bundle_files(job))
        timing['hash'] = round(self.now() - t1, 1)
        t1 = self.now()
        uniq = [{'sha256': h, 'size': next(a['size'] for a in assets if a['sha256'] == h)} for h in src]
        try:
            missing = list(sink.have_assets(uniq))
        except JP.SinkError as e:
            if e.code in (404, 405):                      # приёмник без ассетов (старый): не спрашиваем снова 5 минут
                self._fmt2_dead_until = self.now() + 300
            raise _Fmt2Skip(f'have: {e}') from None
        timing['have'] = round(self.now() - t1, 1)
        timing['asset_n'], timing['asset_miss'] = len(uniq), len(missing)
        timing['asset_up_mb'] = round(sum(u['size'] for u in uniq if u['sha256'] in set(missing)) / 2 ** 20, 1)
        t1 = self.now()
        par = max(1, int(ex.get('upload_par', 4)))
        try:
            with ThreadPoolExecutor(max_workers=par) as pool:
                futs = [pool.submit(sink.put_asset, h, src[h]) for h in missing]
                tp = self.now()
                tgz = os.path.join(job, 'bundle2.tgz')
                JP.pack_bundle(small, tgz)                                  # пока ассеты уходят, пакет собирается
                bsha = JP.sha256_file(tgz)
                bsize = os.path.getsize(tgz)
                timing['pack'] = round(self.now() - tp, 1)
                if bsize > float(ex.get('bundle_max_mb', 95)) * 2 ** 20:
                    raise _Fmt2Skip(f'маленький пакет {bsize / 2 ** 20:.0f} МБ — слишком велик')
                bundle = {'name': f'bundle-{bsha[:16]}.tgz', 'sha256': bsha, 'size': bsize}
                sink.put_file(f'{JP.PREFIX}/{jid}/{bundle["name"]}', tgz)
                for f in futs:
                    f.result()                                              # недостающие ассеты — ДО задания
            render = hashlib.sha256(json.dumps(self.versions(), sort_keys=True).encode()).hexdigest()[:16]
            jobj = JP.new_job2(jid, bundle, assets, ['--samples', pr['samples'], '--pct', pr['pct'], '--threads', pr['threads'], *pr['flags'], *extra],
                               {'blenderSec': pr['limits']['blenderSecPerFrame']}, render, cams=cams, now=self.now(), frames=frames, jpeg_q=int(pr['jpegQuality']), masks=masks)
            sink.put(f'{JP.PREFIX}/{jid}/{name}', json.dumps(jobj, ensure_ascii=False).encode())       # ПОСЛЕДНИМ
        except JP.SinkError as e:
            raise _Fmt2Skip(f'выгрузка: {e}') from None
        timing['upload'] = round(self.now() - t1, 1)
        timing['bundle_kb'] = round(bsize / 1024)

    @staticmethod
    def _frames_for(m, ex: dict) -> str:
        """Формат кадров заказа (T-24/11): `jpg`, если машина это заявила (`state.frames` из ready.json → `caps.frames`) и правило `executor.frames` не `png`;
        старый образ без поля — `png`, как раньше."""
        if str(ex.get('frames', 'auto')) == 'png':
            return 'png'
        fr = m.state().get('frames')
        return 'jpg' if isinstance(fr, list) and 'jpg' in fr else 'png'

    @staticmethod
    def _masks_for(m) -> bool:
        """Маски поверхностей в заказе (T-20261118-05/3): `RENDER_MASKS=1` И машина заявила `caps.masks` (ready.json → `state.masks`); старый образ — без масок."""
        return masks_wanted() and bool(m.state().get('masks'))

    @staticmethod
    def _check_frame(path: str, fmt: str) -> None:
        """Скачанный кадр — действительно тот формат, что в имени (иначе ValueError → gpu_download): PIL открывает, формат совпадает, размер ненулевой."""
        from PIL import Image
        with Image.open(path) as im:
            if im.format != {'jpg': 'JPEG', 'png': 'PNG'}[fmt] or im.width < 16 or im.height < 16:
                raise ValueError(f'кадр {os.path.basename(path)}: формат {im.format} {im.width}×{im.height}')

    def render(self, snap: dict, out_dir: str, progress) -> dict:
        import jobs_proto as JP
        pr = preset()
        t_order = self.now()
        human = not getattr(progress, 'warm', False)      # заготовка кадров — не заказ человека: вторую площадку ради неё не заказываем
        rules, ready = self._gate_or_wake(human)     # машина выключена/прогревается — заказ её включает/ждёт (T-20261118-10/7), подготовка сцены идёт параллельно прогреву
        ex = rules.get('executor') or {}
        busy_s, poll_s = float(ex.get('busy_s', 90)), float(ex.get('poll_s', 3))
        pickup_s, pair_max_s = float(ex.get('pickup_s', 90)), float(ex.get('pair_max_s', 900))
        sink = self.sink()
        m = self.machine()
        job = self._job_dir('gjob-', snap)
        shutil.rmtree(job, ignore_errors=True)
        os.makedirs(job)
        log = os.path.join(job, 'run.log')
        t0, timing = self.now(), {}
        tl = DevTimeline(self.now, t0)
        sink = tl.wrap(sink)           # линейка обращений к приёмнику (timing['dev']); сам клиент и порядок вызовов те же
        jids: list = []
        self.pulse(m, rules, 600, human)      # ЗАКАЗ = событие: отсчёт простоя с этого момента, и пока задание в работе — машину не гасим
        try:
            with self._slot('photo-render-' + snap['scene_hash'][:8], pr) as hs:
                timing['slot_wait'] = round(float(hs.get('waited_s', 0)), 1) if isinstance(hs, dict) else 0
                self._prepare(snap, job, log, pr, progress, timing)
            tl.mark('prep_end')
            if not ready:
                t_w = self.now()
                rules = self._await_ready(rules, t_order, progress, busy_s, human)
                ex = rules.get('executor') or {}
                timing['machine_wait'] = round(self.now() - t_w, 1)       # сколько после подготовки ждали прогрев (в срок заказа на прогретой не входит)
                timing['woke'] = 1
                tl.mark('machine_ready')
            if qa_gate_on():          # ворота (шаг 5): ошибка предпроверки — на машину не шлём (ни GPU, ни запасной процессор: деньги не тратим)
                brak = qa_preflight_brak(os.path.join(job, 'dump'), os.path.join(job, 'scene'))
                if brak:
                    raise RenderBrak(brak, 'до рендера')
            use2 = bool(ex.get('fmt2')) and self.now() >= self._fmt2_dead_until
            res = None
            fmts, moves = [2, 1] if use2 else [1], 0
            while fmts:
                fmt = fmts[0]
                plat, caps = self.platform(m, rules)          # задание — ровно одной площадке
                import clore_rules as CL
                jid = f"{snap['scene_hash'][:12]}-{int(self.now())}-{uuid.uuid4().hex[:4]}"      # хвост: два заказа одной сцены в одну секунду не делят каталог заданий
                jids.append(jid)
                tl.mark('send_start')
                if fmt == 2:
                    try:
                        self._send_fmt2(sink, job, jid, pr, ex, timing, frames=self._frames_for(caps, ex), masks=self._masks_for(caps),
                                        cams=frame_cams(snap), extra=live_flags(snap, pr), name=CL.JOB_FILES[plat])
                    except _Fmt2Skip as e:
                        print(f'рендер: fmt 2 не вышел ({e}) — шлю по fmt 1', flush=True)
                        fmts.pop(0)
                        continue
                else:
                    self._send_fmt1(sink, job, jid, pr, ex, timing, masks=self._masks_for(caps), cams=frame_cams(snap), extra=live_flags(snap, pr),
                                    name=CL.JOB_FILES[plat])
                tl.mark('job_sent')
                try:
                    res = self._wait(sink, m, jid, progress, busy_s, poll_s, pickup_s, pair_max_s, tl=tl, plat=plat, since=t_order, human=human)
                except _Moved:
                    moves += 1
                    if moves > 2:                             # площадки меняются по кругу — не гоняем заказ без конца
                        raise self._gpu_unavailable('gpu_off') from None
                    rules = self._await_ready(rules, t_order, progress, busy_s, human)
                    timing['moved'] = moves
                    continue
                except ExecutorUnavailable as e:
                    if fmt == 2 and e.code in ('gpu_asset', 'gpu_bad_job'):      # машина не приняла ассеты/версию — тот же заказ по fmt 1, не сразу на процессор
                        print(f'рендер: машина не приняла fmt 2 ({e.code}) — шлю по fmt 1', flush=True)
                        fmts.pop(0)
                        continue
                    raise
                timing['fmt'] = fmt
                if self.clore_cfg(rules):
                    timing['platform'] = plat
                break
            if res is None:
                raise self._gpu_unavailable('gpu_upload')
            if qa_gate_on():          # кадровый брак по отчёту машины (`result.json:qa` — урезанный `.qa.json` каждого кадра): кадры не скачиваем и не публикуем
                brak = [b for cam in frame_cams(snap) for b in qa_frame_brak((res.get('qa') or {}).get(cam), cam)]
                if brak:
                    raise RenderBrak(brak, 'кадр машины рендера')
            tl.mark('result_seen')
            t1 = self.now()
            outs = {}
            rf = res.get('frames') if res.get('frames') in ('jpg', 'png') else 'png'      # что фактически положила машина (имя = формат)
            timing['frames'] = rf

            def get_frame(cam):
                fp = os.path.join(job, f'{cam}.{rf}')
                sink.get_to(f'{JP.PREFIX}/{jid}/{cam}.{rf}', fp)
                self._check_frame(fp, rf)
                return cam, fp

            def get_mask(cam):
                # маски необязательны: не скачалась или не картинка — кадр идёт без неё (приглушение пятен просто не сработает)
                try:
                    mp = os.path.join(job, JP.mask_name(cam))
                    sink.get_to(f'{JP.PREFIX}/{jid}/{JP.mask_name(cam)}', mp)
                    from PIL import Image
                    with Image.open(mp) as im_:
                        if im_.format != 'PNG' or im_.width < 8:
                            raise ValueError('маска не PNG')
                except Exception as e:  # noqa: BLE001
                    print(f'рендер: маска {cam} не принята: {repr(e)[:100]}', flush=True)
                    try:
                        os.remove(os.path.join(job, JP.mask_name(cam)))
                    except OSError:
                        pass
            tl.mark('frames_start')
            try:
                with ThreadPoolExecutor(max_workers=max(2, len(frame_cams(snap)) * 2)) as dl:          # кадры и маски — параллельно (каждый вызов ≈ один заход на приёмник)
                    ff = [dl.submit(get_frame, cam) for cam in frame_cams(snap)]
                    mf = [dl.submit(get_mask, cam) for cam in (res.get('masks') or {})]
                    for f in ff:
                        cam, fp = f.result()
                        outs[cam] = fp
                    for f in mf:
                        f.result()
            except (JP.SinkError, ValueError, OSError) as e:
                print(f'рендер: кадры не скачались: {e}', flush=True)
                raise self._gpu_unavailable('gpu_download') from None
            timing['download'] = round(self.now() - t1, 1)
            for k, v in (res.get('timing') or {}).items():          # C1, C2, fetch, render — как у local-cpu (кадры), плюс загрузка сцены машиной
                if isinstance(v, (int, float)):
                    timing[k] = v
            if isinstance(res.get('assets'), dict):                  # fmt 2: сколько ассетов машине пришлось докачать (0 — кэш/подогрев сработал) — для замера «подогрева»
                timing['asset_dl_n'], timing['asset_dl_mb'] = res['assets'].get('downloaded'), res['assets'].get('dl_mb')
            print(f"рендер: пара на машине, устройство {res.get('device')}, {timing.get('render')} с Blender", flush=True)
            tl.mark('frames_done')
            if isinstance(res.get('calls'), list):
                timing['wcalls'] = res['calls']                   # обращения воркера к приёмнику (его часть линейки: от начала задания на машине)
            if isinstance(res.get('loop'), dict):
                timing['loop'] = res['loop']                      # журнал кругов выбора и пауз воркера (T-20261118-09/9)
            timing['dev'] = tl.snapshot()
            return self._finish(snap, outs, out_dir, pr, timing, t0, job)
        finally:
            shutil.rmtree(job, ignore_errors=True)

            def cleanup():
                for j in jids:
                    try:
                        sink.delete(f'{JP.PREFIX}/{j}')      # своё задание убираем сразу (место общее с мешами); не вышло — уберёт jobs_purge по сроку
                    except Exception:  # noqa: BLE001
                        pass
            if jids and os.environ.get('RENDER_DELETE_ASYNC', '1') != '0':
                th = threading.Thread(target=cleanup, name='render-cleanup', daemon=True)      # результат заказа не ждёт ответа приёмника на уборку (≈0,2 с)
                th.start()
                self._bg = [t for t in getattr(self, '_bg', []) if t.is_alive()] + [th]
            else:
                cleanup()
            self.pulse(m, rules, 0, human)                 # конец пары (или отказ) — тоже событие; «занято» снято, до автостопа 20 мин от этого момента

    def _platform_gone(self, m, jid: str, plat: str, since: float, now: float) -> str:
        """'' — площадка задания на месте; 'gpu_off' — сняли и ждать некого (запасной); 'gpu_moved' — отдать другой (или той, что поднимается)."""
        import jobs_proto as JP
        rules, st = m.rules(), m.state()
        ok, reason = JP.machine_verdict(st, now, rules)
        if not self.clore_cfg(rules):
            return 'gpu_off' if not ok and reason == 'off' else ''
        if plat == 'salad' and reason != 'off':
            return ''
        import clore_rules as CL
        live = [p for p, up in (('salad', ok), ('clore', self.clore_live(rules, st or {}))) if up]
        move = CL.assign({jid: {'machine': plat, 'since': since}}, live, now)
        if jid not in move:
            return ''
        if move[jid] in ('salad', 'clore') or (move[jid] is None and (reason == 'warming' or self.clore_booting(rules, st or {}))):
            return 'gpu_moved'
        return 'gpu_off'

    def drain_bg(self, timeout: float = 30) -> None:
        """Дождаться фоновой уборки заданий на приёмнике (тесты, остановка сервиса)."""
        for t in list(getattr(self, '_bg', [])):
            t.join(timeout)

    def _wait(self, sink, m, jid: str, progress, busy_s: float, poll_s: float, pickup_s: float, pair_max_s: float, tl=None, plat: str = 'salad', since: float | None = None,
              human: bool = True) -> dict:
        """Ждать result.json: ход — по progress.json воркера; не взяли за pickup_s / не уложились в pair_max_s / машину выключили — снять задание
        (`cancel.json`) и `ExecutorUnavailable`. Пока ждём — продлеваем «занято» (автостоп не сработает)."""
        import jobs_proto as JP
        t0 = last_beat = t_pick = self.now()
        since = t0 if since is None else since
        stage = None
        progress('pickup')                       # задание на машине, она его ещё не начала: страница честно пишет очередь, если машина доделывает заготовку (render_jobs.ahead_of)
        while True:
            now = self.now()
            if now - last_beat >= 15:
                self.pulse(m, m.rules(), busy_s, human)
                last_beat = now
            try:
                res = sink.get_json(f'{JP.PREFIX}/{jid}/result.json')
            except JP.SinkError as e:
                res = None
                if e.code not in (0, 404, 500, 502, 503, 504):
                    raise self._gpu_unavailable('gpu_result') from None
            if res is not None:
                if not res.get('ok'):
                    code = (res.get('error') or {}).get('code') or 'failed'
                    print(f"рендер: машина не справилась ({code}): {res.get('note') or res.get('tail') or ''}", flush=True)
                    raise self._gpu_unavailable(code if code.startswith('gpu_') else 'gpu_' + code)
                if stage != 'save':
                    progress('save')
                return res
            try:
                pg = sink.get_json(f'{JP.PREFIX}/{jid}/progress.json')
            except JP.SinkError:
                pg = None
            if pg and pg.get('stage') in ('C1', 'C2', 'save') and pg['stage'] != stage:
                stage = pg['stage']
                if tl is not None:
                    tl.mark('stage_' + stage)
                progress(stage)
            elapsed = now - t0
            why = ''
            if pg is None:
                # машина берёт задания по одному, начатую заготовку не прервать (T-20261210-p-demofoto/2, Codex): заготовка, которую машина ещё не взяла, уступает человеку
                # (снимаем её — очередь вернёт её в ожидание), а заказ человека не считается «не взятым», пока машина доделывает чужую заготовку
                if getattr(progress, 'warm', False) and callable(getattr(progress, 'humans_waiting', None)) and progress.humans_waiting():
                    print(f'рендер: заготовка уступает заказу человека (машина её ещё не взяла, {elapsed:.0f} с) — снимаю задание', flush=True)
                    try:
                        sink.put(f'{JP.PREFIX}/{jid}/cancel.json', json.dumps({'why': 'gpu_preempted', 'ts': now}).encode())
                    except JP.SinkError:
                        pass
                    raise self._gpu_unavailable('gpu_preempted')
                if not getattr(progress, 'warm', False) and callable(getattr(progress, 'warm_running', None)) and progress.warm_running():
                    t_pick = now
            if pg is None and now - t_pick > pickup_s:
                why = 'gpu_no_pickup'
            elif elapsed > pair_max_s:
                why = 'gpu_timeout'
            else:
                try:
                    why = self._platform_gone(m, jid, plat, since, now)
                except Exception:  # noqa: BLE001
                    why = ''
            if why:
                print(f'рендер: {why} через {elapsed:.0f} с — снимаю задание, ' + ('отдаю другой площадке' if why == 'gpu_moved' else 'запасной путь'), flush=True)
                try:
                    sink.put(f'{JP.PREFIX}/{jid}/cancel.json', json.dumps({'why': why, 'ts': now}).encode())
                except JP.SinkError:
                    pass
                if why == 'gpu_moved':
                    raise _Moved()
                raise self._gpu_unavailable(why)
            self.sleep(min(poll_s, 0.15) if stage == 'save' else min(poll_s, 0.3) if stage == 'C2' else poll_s)       # результат вот-вот: чаще (запросы на готовом соединении дешёвые)


class Fallback:
    """Основной исполнитель, а если он `ExecutorUnavailable` — запасной. Ключ кэша зависит от версий ОСНОВНОГО (картинка должна быть той же)."""

    def __init__(self, primary, backup):
        self.primary, self.backup = primary, backup
        self.name = f'{primary.name}>{backup.name}'

    def versions(self) -> dict:
        return self.primary.versions() if hasattr(self.primary, 'versions') else {}

    def expected(self) -> str:
        """Кто возьмёт заказ СЕЙЧАС: основной, если он годен, иначе запасной."""
        try:
            f = getattr(self.primary, 'will_use', None)          # машина годна, прогревается или заказ её включит — считать по ней
            ok = bool(f()) if callable(f) else self.primary.available()
        except Exception:  # noqa: BLE001
            ok = False
        return self.primary.name if ok else self.backup.name

    def machine_info(self):
        f = getattr(self.primary, 'machine_info', None)
        return f() if callable(f) else None

    def wake_wait(self) -> tuple:
        f = getattr(self.primary, 'wake_wait', None)
        return tuple(f()) if callable(f) else (0, 0, 0)

    def wake_for_order(self) -> None:
        f = getattr(self.primary, 'wake_for_order', None)
        if callable(f):
            f()

    def warm_prep(self) -> None:
        f = getattr(self.primary, 'warm_prep', None)
        if callable(f):
            f()

    def warm_ok(self) -> bool:
        f = getattr(self.primary, 'warm_ok', None)
        return bool(f()) if callable(f) else False

    def render(self, snap: dict, out_dir: str, progress) -> dict:
        try:
            return self.primary.render(snap, out_dir, progress)
        except ExecutorUnavailable as e:
            print(f'рендер: {self.primary.name} недоступен ({e.code}) — запасной {self.backup.name}', flush=True)
            note = getattr(progress, 'note', None)
            if callable(note):                         # странице — честная причина (RU/EN от сервера), пока заказ считается на запасном
                note({'state': 'fallback', 'text': e.ru, 'text_en': e.en, 'eta_s': 0})
            return self.backup.render(snap, out_dir, progress)


def make_executor(env=os.environ):
    """По настройке `RENDER_EXECUTOR`: `salad-gpu` (по умолчанию — процессор DEV для кадров не берём, владелец 18.12 TG 7257), `local-cpu` (только если назван явно), либо цепочка через запятую — первый основной, второй запасной."""
    names = [n.strip() for n in (env.get('RENDER_EXECUTOR') or 'salad-gpu').split(',') if n.strip()]
    table = {'local-cpu': LocalCpuExecutor, 'salad-gpu': SaladGpuExecutor}
    ex = []
    for n in names:
        if n not in table:
            raise ValueError(f'неизвестный исполнитель рендера: {n}')
        ex.append(table[n](env))
    return ex[0] if len(ex) == 1 else Fallback(ex[0], ex[1])


def _selftest() -> int:
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp; папка убирается при выходе (T-20261107-13)
    remlab_tmp.use('render_exec-selftest')
    bad = 0

    def ok(c, name):
        nonlocal bad
        print(('ok   ' if c else 'FAIL ') + name)
        bad += 0 if c else 1
    v = render_version('/x/blender-5.3/blender')
    ok(all(v[k] for k in ('preset', 'render_cycles', 'export_scene', 'dump', 'scene_export', 'blender')), 'версии рендера собраны (пресет, программа, выгрузчики, формат, Blender)')
    k1 = cache_key('h', v)
    ok(k1 == cache_key('h', dict(v)) and k1 != cache_key('h2', v) and k1 != cache_key('h', {**v, 'preset': 'other'}), 'ключ кэша: хеш снимка и каждая версия')
    log = '  scene3d: диван пропущен (string is not a file: x)\n  scene3d: вид за проёмом пропущен (e)\n  scene3d: стул 2 пропущен (boom)\n  объектов 51\n'
    ok(skipped_meshes(log) == ['диван', 'стул 2'], 'пропущенный меш предмета найден в логе экспорта, «вид за проёмом» — не предмет')
    ok(skipped_meshes('  объектов 51, ковров 1\n') == [], 'чистый лог — пропусков нет')
    pr = preset()
    ok(pr['samples'] > 0 and pr['flags'] and '--cam-h' not in pr['flags'], 'пресет: поза — умолчание Б (без своих --cam-h/--level)')
    ex = make_executor({'RENDER_EXECUTOR': 'salad-gpu,local-cpu'})
    ok(isinstance(ex, Fallback) and ex.primary.name == 'salad-gpu', 'цепочка исполнителей: основной и запасной')
    for e0 in ({}, {'RENDER_EXECUTOR': ''}):
        d0 = make_executor(e0)
        ok(d0.name == 'salad-gpu' and not isinstance(d0, (Fallback, LocalCpuExecutor)), f'настройки нет ({e0}): по умолчанию машина Salad, процессор не выбирается')
    try:
        make_executor({'RENDER_EXECUTOR': 'nope'})
        ok(False, 'неизвестный исполнитель — ошибка настройки')
    except ValueError:
        ok(True, 'неизвестный исполнитель — ошибка настройки')

    class Boom:
        name = 'a'

        def render(self, *a):
            raise ExecutorUnavailable('gpu_unavailable', 'ру', 'en')

    class Good:
        name = 'b'

        def render(self, *a):
            return {'timing': {'x': 1}}
    ok(Fallback(Boom(), Good()).render({}, '', None) == {'timing': {'x': 1}}, 'недоступный основной — запасной без вмешательства очереди')
    try:
        Fallback(Boom(), Boom()).render({}, '', None)
        ok(False, 'оба недоступны — отказ')
    except ExecutorUnavailable:
        ok(True, 'оба недоступны — отказ с кодом')
    # run_step: таймаут и память убивают дерево, плохой код — ошибка
    import tempfile
    d = tempfile.mkdtemp()
    lg = os.path.join(d, 'l.log')
    try:
        run_step([sys.executable, '-c', 'import time; time.sleep(30)'], lg, 1.5, 5, what='сон')
        ok(False, 'таймаут шага — RenderError')
    except RenderError as e:
        ok(e.code == 'render_timeout' and e.ru and e.en, 'таймаут шага: дерево остановлено, RenderError с парой RU/EN')
    try:
        run_step([sys.executable, '-c', 'import sys; sys.exit(3)'], lg, 10, 5, what='код')
        ok(False, 'rc≠0 — RenderError')
    except RenderError as e:
        ok(e.code == 'render_failed', 'ненулевой код шага — RenderError')
    run_step([sys.executable, '-c', 'print(1)'], lg, 10, 5, what='ок')
    ok(True, 'успешный шаг проходит')
    # дерево: потомок в своей группе процессов уходит вместе с родителем
    marker = os.path.join(d, 'child.pid')
    code = ('import subprocess, sys, time; p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]); '
            f'open({marker!r}, "w").write(str(p.pid)); time.sleep(60)')
    try:
        run_step([sys.executable, '-c', code], lg, 2, 5, what='дерево')
    except RenderError:
        pass
    time.sleep(0.5)
    try:
        cp = int(open(marker).read())
        alive = os.path.exists(f'/proc/{cp}') and open(f'/proc/{cp}/stat').read().split(')')[-1].split()[0] != 'Z'
    except (OSError, ValueError):
        alive = False
    ok(not alive, 'остановка дерева: потомок убит вместе с родителем')
    shutil.rmtree(d, ignore_errors=True)
    print('итог:', 'чисто' if not bad else f'{bad} провал(ов)')
    return 1 if bad else 0


if __name__ == '__main__' and '--selftest' in sys.argv:
    sys.exit(_selftest())
