#!/usr/bin/env python3
"""ПЕРЕСЧЁТЫ НА SALAD: пачка одинаковых расчётов без нейросети на дешёвых машинах (T-20261204-24, план uskorenie-01 Ш2, владелец TG 4879).

ЗАЧЕМ. Пересчёт 138 листов держал 6 наших ядер ~2,5 ч и стоял в очереди heavy-slot. Проба 04.12: 20 прогонов на 2 машинах, итоги байт в байт как локально.

ЗАДАНИЕ — файл JSON («что считать» — не в коде этого инструмента):
    {"sha": "<коммит>", "code_paths": ["tools/floorplan", …], "code_dir": "/abs",          код репозитория по SHA и куда распаковать
     "common_files": ["/abs/runner.py"], "cmd": ["python", "-B", "/abs/runner.py", "{data}", "{arg}"], "env": {…}, "timeout_s": 1800,
     "ignore_keys": ["sek"], "time_text_keys": ["log"],                                    что не считается различием
     "control": "<id задания>", "control_ref": "/",                                        контрольное задание и откуда брать эталон
     "procs": 3,                        сколько заданий одновременно на машине, если задание тяжёлое по памяти (по умолчанию — по числу vCPU)
     "jobs": [{"id": "…", "files": ["/abs/вход"], "data": {…}, "args": {"arg": "q0"}, "outputs": ["/abs/папка"], "weight": 190}]}
Пути на машине те же, что локально; выход складывается в `--out/<путь без ведущей «/»>`.

КОНТРОЛЬНОЕ ЗАДАНИЕ. Каждая машина (и каждая новая после замены или перезапуска) сперва считает его; выход сверяется с готовым локальным эталоном.
Не совпало — машина гасится, пачку она не получает (процессоры разные: последние знаки могут расходиться).
ГАШЕНИЕ. Имя группы записывается ДО создания; любой выход — конец очереди, потолок, ошибка, SIGINT/SIGTERM/SIGHUP — проходит через гашение всех записанных групп
с проверкой «0 нод» и повторами. Не подтвердилось — ❗ и код выхода 4. SIGKILL перехватить нельзя: держатель записан ДО создания группы, и cron `idle_guard.sh` (`salad_live.py --stop-orphans`, раз в 10 мин) гасит
`trial-recount-*` с мёртвым держателем; без свежей отметки этого сторожа `--apply` не стартует.
ДЕНЬГИ считаются сверху: от `/start` каждой группы до подтверждённого стопа, по цене ЕЁ тарифа; потолок времени идёт с начала создания групп.
ТАРИФ — с 13.12 только low (TG 5947): в `tier_ladder` одна ступень, подъём ниже не срабатывает. Общая лестница `kit_driver.TierLadder` (`rules/salad-resources.json` → `tier_ladder`, владелец TG 5372): старт с нижней ступени; у группы нет машины `tier_wait_min` мин → она гасится
с проверкой и создаётся новая ступенью выше (имя `…m`, `…h`). Пока машины нет ни у одной группы, часы потолка времени стоят (пределы ожидания — у лестницы). Имена групп уникальны
(секунда + случайный хвост); занятое имя (`name_conflict`) → другое имя, чужую группу не трогаем.
ЧУЖИЕ МАШИНЫ. Это домашние ПК: из ответа принимаются только файлы внутри объявленных `outputs`, ничего из них не исполняется; `.pkl` не берутся вовсе
(открытие pickle исполняет код) и в сверке не участвуют.

    python3 tools/ops/salad_recount.py check   --spec s.json                       # бесплатно: всё ли на месте
    python3 tools/ops/salad_recount.py run     --spec s.json --out DIR --local http://127.0.0.1:8123          # бесплатно: воркер в контейнере здесь
    set -a; . ~/scout-scenes/salad.env; set +a
    tools/ops/heavy-slot.sh recount --prio 2 --cores 1 --min-gb 0.5 -- python3 tools/ops/salad_recount.py run --spec s.json --out DIR \\
        --image ghcr.io/…@sha256:… --groups 5 --cap 0.3 --apply                    # платно (без --apply — сухой прогон)
    python3 tools/ops/salad_recount.py compare --spec s.json --out DIR             # весь выход против локальных файлов, где они есть
    python3 tools/ops/salad_recount.py run --spec s.json --out DIR --stop          # погасить группы этого прогона на всех ступенях (и остановить живой драйвер)
Всё про деньги, профиль машины, ворота «≤10», реестр держателей — `tools/scout/salad/kit_driver.py`. Образ — `tools/ops/salad_recount_image/`.
Коды выхода: 0 всё посчитано · 1 не всё · 2 задание негодно · 3 образ/карта/контроль/сторож не прошли · 4 остановка групп не подтверждена."""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..', '..'))
SALAD = os.path.join(REPO, 'tools', 'scout', 'salad')
sys.path[:0] = [SALAD, os.path.join(REPO, 'tools', 'scout', 'render_gpu'), os.path.join(REPO, 'tools', 'scout')]
import kit_driver as KD  # noqa: E402
import kit_worker as KW  # noqa: E402
sys.path.insert(0, HERE)
import salad_live as SL  # noqa: E402

WORKER = os.path.join(HERE, 'salad_recount_worker.py')
WORK_TYPE, VARIANT, PORT = 'cpu_stage', 'big', 8000          # тариф — не здесь: лестница `tier_ladder` в rules/salad-resources.json
GROUPS_FILE, STOP_FILE, NAME_TRIES = 'groups.json', 'STOP', 3
NOT_TAKEN = ('.pkl', '.pickle')           # файл с чужой машины, открытие которого исполняет код, не берём и не сверяем
TIME_RE = re.compile(r'\d+(?:[.,]\d+)?\s*(?:мс|сек|мин|ms|с|s)\b')
NO_MACHINE_S, NO_MACHINE_WITH_OTHERS_S, NO_HEALTH_S = 900, 600, 600
API_FAIL_MAX = 3                                  # столько сбоев API подряд на `instances` — и «машины нет» считается по сторожу NO_MACHINE_S (иначе часы стоят)
JOB_TRIES = 2


# ---------------------------------------------------------------- задание
def load_spec(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        spec = json.load(f)
    spec.setdefault('env', {})
    spec.setdefault('timeout_s', 1800)
    spec.setdefault('ignore_keys', [])
    spec.setdefault('time_text_keys', [])
    spec.setdefault('control_ref', '/')
    spec.setdefault('common_files', [])
    return spec


def _bad_path(p) -> bool:
    return not isinstance(p, str) or not p.startswith('/') or p.startswith('//') or '..' in p.split('/') or p.rstrip('/') == ''


def under(root: str, path: str) -> str:
    return os.path.join(root, path.lstrip('/'))


def spec_problems(spec: dict) -> list[str]:
    """Чем задание негодно (пусто — годно). Всё проверяется ДО создания групп, бесплатно: поля, пути, входы на месте, эталон контроля есть."""
    out = [f'нет поля «{k}»' for k in ('sha', 'code_paths', 'code_dir', 'cmd', 'jobs', 'control') if not spec.get(k)]
    if out:
        return out
    if _bad_path(spec['code_dir']):
        out.append(f'code_dir не абсолютный путь: {spec["code_dir"]!r}')
    ids = [j.get('id') for j in spec['jobs']]
    if len(set(ids)) != len(ids):
        out.append('повторяющиеся id заданий')
    for p in spec['common_files']:
        if _bad_path(p) or not os.path.isfile(p):
            out.append(f'common_files: нет файла {p!r}')
    taken: dict[str, str] = {}
    for j in spec['jobs']:
        jid = j.get('id')
        if not jid or not re.fullmatch(r'[A-Za-z0-9._-]+', str(jid)) or str(jid).startswith('_'):
            out.append(f'id задания негоден: {jid!r} (латиница, цифры, . _ -; не с «_»)')
            continue
        if not j.get('outputs'):
            out.append(f'{jid}: нет outputs')
        for p in j.get('files') or []:
            if _bad_path(p) or not os.path.isfile(p):
                out.append(f'{jid}: нет входа {p!r}')
        for p in j.get('outputs') or []:
            if _bad_path(p):
                out.append(f'{jid}: выход не абсолютный путь: {p!r}')
            elif taken.setdefault(p.rstrip('/'), jid) != jid:
                out.append(f'{jid}: выход {p} занят заданием {taken[p.rstrip("/")]}')
    # прежний выход воркер отодвигает перед счётом — вход, общий файл или код внутри выхода уехал бы вместе с ним
    inputs = [p for j in spec['jobs'] for p in j.get('files') or []] + spec['common_files'] + [spec['code_dir']]
    for p in sorted({str(x) for x in inputs}):
        if any(p == o or p.startswith(o + '/') for o in taken):
            out.append(f'вход или код внутри выхода: {p}')
    control = next((j for j in spec['jobs'] if j.get('id') == spec['control']), None)
    if control is None:
        out.append(f'control: нет задания {spec["control"]!r}')
    else:
        for p in control.get('outputs') or []:
            if not _bad_path(p) and not os.path.exists(under(spec['control_ref'], p)):
                out.append(f'control: нет локального эталона {under(spec["control_ref"], p)} — сначала посчитать контрольное задание у себя')
    return out


def procs_mashiny(spec: dict, cpu: int) -> int:
    """Сколько заданий одновременно на машине: `procs` из задания (тяжёлые по памяти), не больше числа vCPU."""
    return max(1, min(int(spec.get('procs') or cpu), cpu))


def pack(paths: list[str]) -> str:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        for p in paths:
            t.add(p, arcname=p.lstrip('/'))
    return base64.b64encode(buf.getvalue()).decode()


def code_pack(sha: str, code_paths: list[str], repo: str = REPO) -> str:
    tgz = subprocess.run(['git', '-C', repo, 'archive', '--format=tar.gz', sha, *code_paths], capture_output=True, check=True).stdout
    return base64.b64encode(tgz).decode()


def code_body(spec: dict, code_z: str) -> dict:
    return {'sha': spec['sha'], 'code_z': code_z, 'code_dir': spec['code_dir'], 'common_z': pack(spec['common_files']), 'cmd': spec['cmd'], 'env': spec['env'],
            'timeout_s': spec['timeout_s']}


def job_body(job: dict, jid: str) -> dict:
    return {'id': jid, 'files_z': pack(job.get('files') or []), 'data': job.get('data'), 'args': job.get('args') or {}, 'outputs': job['outputs']}


def take_result(raw: bytes, outputs: list[str], dest: str) -> None:
    """Распаковать ответ машины в `dest`. Принимаются только обычные файлы и папки внутри объявленных выходов — иначе ValueError и ничего не пишется."""
    allowed = [p.strip('/') for p in outputs]
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as t:
        members = t.getmembers()
        for m in members:
            name = m.name.rstrip('/')
            if not (m.isfile() or m.isdir()) or '..' in name.split('/') or not any(name == a or name.startswith(a + '/') for a in allowed):
                raise ValueError(f'в ответе машины лишнее: {m.name!r}')
        os.makedirs(dest, exist_ok=True)
        t.extractall(dest, members=[m for m in members if not m.name.lower().endswith(NOT_TAKEN)], filter='data')


# ---------------------------------------------------------------- сверка
def _plain(x, ignore: set, time_keys: set, in_time: bool = False):
    if isinstance(x, dict):
        return {k: _plain(v, ignore, time_keys, in_time or k in time_keys) for k, v in x.items() if k not in ignore}
    if isinstance(x, list):
        return [_plain(v, ignore, time_keys, in_time) for v in x]
    return TIME_RE.sub('<время>', x) if in_time and isinstance(x, str) else x


def same_file(a: str, b: str, ignore: set, time_keys: set) -> bool:
    """Байт в байт, а для JSON — равенство без полей из `ignore` и с замазанными «N с» внутри `time_keys`."""
    ra, rb = Path(a).read_bytes(), Path(b).read_bytes()
    if ra == rb:
        return True
    if not a.endswith('.json') or not (ignore or time_keys):
        return False
    try:
        return _plain(json.loads(ra), ignore, time_keys) == _plain(json.loads(rb), ignore, time_keys)
    except ValueError:
        return False


def _files(path: str) -> list[str]:
    if os.path.isfile(path):
        return ['']
    return sorted(os.path.relpath(os.path.join(d, f), path) for d, _s, ff in os.walk(path) for f in ff if not f.lower().endswith(NOT_TAKEN))


def compare(spec: dict, outputs: list[str], ref_root: str, got_root: str) -> tuple[list[str], int]:
    """(расхождения, сколько файлов сверено). Сверяются списки файлов и содержимое; выход без эталона — расхождение, пустая сверка не «совпало»."""
    ignore, time_keys = set(spec['ignore_keys']), set(spec['time_text_keys'])
    bad, n = [], 0
    for p in outputs:
        ref, got = under(ref_root, p), under(got_root, p)
        if not os.path.exists(ref):
            bad.append(f'{p}: нет эталона')
            continue
        if not os.path.exists(got):
            bad.append(f'{p}: нет выхода')
            continue
        a, b = _files(ref), _files(got)
        bad += [f'{p}/{x}: у машины нет' for x in a if x not in b] + [f'{p}/{x}: лишний у машины' for x in b if x not in a]
        for rel in a:
            if rel in b:
                n += 1
                x, y = (os.path.join(ref, rel), os.path.join(got, rel)) if rel else (ref, got)
                if not same_file(x, y, ignore, time_keys):
                    bad.append(f'{p}/{rel}: различается' if rel else f'{p}: различается')
    if not n and not bad:
        bad.append('сверять нечего (0 файлов)')
    return bad, n


# ---------------------------------------------------------------- имена групп
def group_names(n: int, stamp: str) -> list[str]:
    """Имена групп прогона: секунда + СЛУЧАЙНЫЙ хвост — два запуска в одну секунду не сталкиваются (05.12: пакеты p5-1 и p5-5 получили одни имена, 0 из 145)."""
    tail = KD.name_tail()
    return [f'{SL.ORPHAN_PREFIX}{stamp}-{tail}-{i + 1}' for i in range(n)]


def renamed(base: str) -> str:
    """То же место в прогоне под другим именем — после `name_conflict`."""
    head, _tail, i = base.rsplit('-', 2)
    return f'{head}-{KD.name_tail()}-{i}'


# ---------------------------------------------------------------- машины
class Node:
    def __init__(self, name: str, base: str = '', tier: str = ''):
        self.name = name
        self.base, self.tier = base or name, tier        # base — имя на нижней ступени: от него имена ступеней выше
        self.ladder = None
        self.gw = None
        self.dead = False
        self.verified = False
        self.boot = None
        self.control_sent = False
        self.inflight: dict[str, tuple[dict, float]] = {}
        self.run_since = None
        self.running_s = 0.0
        self.started = 0.0
        self.last_sign = 0.0
        self.done = 0
        self.info: dict = {}
        self.api_fail = 0                                # сбоев `instances` подряд

    def total_running(self, now: float) -> float:
        return self.running_s + (now - self.run_since if self.run_since is not None else 0.0)


def quiet(fn):
    """Печать в журнал не должна ничего ронять: труба закрыта (обёртку убили) — гашение всё равно идёт дальше."""
    def wrapped(*a):
        try:
            fn(*a)
        except (OSError, ValueError):
            pass
    return wrapped


class Halted(Exception):
    """Пачка остановлена (потолок, --stop, стоп серии), пока ждали образ новой группы: ожидание прерываем ДО `/start` (группа остаётся в stopped — её гасит `launch`)."""


class Run:
    """Цикл пачки. `cloud`: create(name) → (ok, причина, время /start или 0.0, если его не посылали); gateway(name) → .call(...); running(name) → True/False/None (не узнали); request_stop(name) → «стоп» послан;
    stop(name) → остановка подтверждена; beat(name). С лестницей (`make_ladder(name, base, tier, price, t0)` → `KD.TierLadder`) ещё instances(name) → экземпляры или None;
    `prepare(name, tier)` готовит группу этого тарифа и возвращает его цену; `rename(base)` — другое имя после name_conflict."""

    def __init__(self, spec: dict, cloud, out: str, code: dict, *, price: float = 0.0, cap: float = 0.0, max_s: float = 3600, max_fail: int = 3, silent_s: float = 900,
                 clock=time.time, sleep=time.sleep, say=print, tick_s: float = 10, stop_reason=lambda: '', tier: str = '', make_ladder=None, prepare=None, rename=None):
        self.spec, self.cloud, self.out, self.code = spec, cloud, out, code
        self.price, self.cap, self.max_s, self.max_fail, self.silent_s = price, cap, max_s, max_fail, silent_s
        self.clock, self.sleep, self.say, self.tick_s, self.stop_reason = clock, sleep, quiet(say), tick_s, stop_reason
        self.control_ok = self.control_bad = False
        self.todo = sorted(spec['jobs'], key=lambda j: -float(j.get('weight') or 0))      # тяжёлые первыми — короче хвост
        self.total = len(self.todo)
        self.control = next(j for j in spec['jobs'] if j['id'] == spec['control'])
        self.nodes: list[Node] = []
        self.created: list[str] = []                    # всё, что надо погасить: пишется ДО создания
        self.unverified: list[str] = []
        self.results: dict[str, dict] = {}
        self.tries: dict[str, int] = {}
        self.failures = 0
        self.events: list[dict] = []
        self.halt = ''
        self.billed: dict[str, list] = {}               # группа → [время /start, время подтверждённого стопа или None]
        self.t0 = 0.0
        self.tier, self.make_ladder, self.prepare, self.rename = tier, make_ladder, prepare, rename
        self.prices: dict[str, float] = {}              # группа → цена её тарифа, долл./ч
        self.tiers: dict[str, str] = {}
        self.bases: list[str] = []                      # имена на нижней ступени — для `--stop` (файл groups.json)
        self.climbs: list[tuple[str, str]] = []         # (base, тариф): прежняя группа погашена, новую ещё не создавали
        self.free_s = 0.0                               # сколько ждали, не имея НИ ОДНОЙ машины: в потолок времени не идёт

    def billed_s(self, now: float) -> dict[str, float]:
        return {name: (t1 if t1 is not None else now) - t0 for name, (t0, t1) in self.billed.items()}

    def money(self) -> float:
        """Оценка СВЕРХУ: от `/start` до подтверждённого стопа, а не по замеченному «running» (совет 197, условие 2)."""
        return sum(KD.cost_usd(s, self.prices.get(name, self.price)) for name, s in self.billed_s(self.clock()).items())

    def limit(self) -> str:
        if self.cap and self.money() >= self.cap * 0.9:
            return f'потолок денег: ≈{self.money():.3f} из {self.cap}'
        if self.clock() - self.t0 - self.free_s > self.max_s:
            return f'потолок времени {self.max_s / 60:.0f} мин'
        if self.failures >= self.max_fail:
            return f'отказов {self.failures} — предел {self.max_fail}'
        return self.stop_reason()

    def event(self, node: Node | None, what: str, extra: str = '') -> None:
        self.events.append({'group': node.name if node else None, 'what': what, 'extra': extra[:300]})
        self.say(f'{node.name if node else "пачка"}: {what} {extra[:300]}')

    def requeue(self, node: Node) -> None:
        for job, _t in node.inflight.values():
            self.todo.insert(0, job)
        node.inflight.clear()
        node.verified, node.control_sent, node.boot = False, False, None

    def stop_group(self, name: str) -> bool:
        ok = False
        for attempt in range(3):
            try:
                ok = bool(self.cloud.stop(name))
            except Exception as exc:                    # noqa: BLE001 — сбой гашения одной группы не должен оставить остальные
                self.say(f'{name}: стоп не удался ({type(exc).__name__}: {str(exc)[:120]})')
                ok = False
            if ok:
                break
            if attempt < 2:
                self.sleep(self.tick_s)
        if name in self.created:
            self.created.remove(name)
        if ok and name in self.billed and self.billed[name][1] is None:
            self.billed[name][1] = self.clock()         # не подтверждён — счёт идёт дальше
        if not ok and name not in self.unverified:
            self.unverified.append(name)
        self.say(f'{name}: ' + ('остановка подтверждена' if ok else '❗ ОСТАНОВКА НЕ ПОДТВЕРЖДЕНА — проверить tools/ops/salad_live.py и погасить руками'))
        return ok

    def retire(self, node: Node, why: str) -> None:
        self.event(node, 'стоп', why)
        now = self.clock()
        if node.run_since is not None:
            node.running_s, node.run_since = node.total_running(now), None
        self.requeue(node)
        node.dead = True
        self.stop_group(node.name)

    def stop_all(self) -> None:
        for name in list(self.created):                 # сперва «стоп» всем сразу: подтверждение долгое, и если нас убьют на первой группе, остальные уже гаснут
            try:
                self.cloud.request_stop(name)
            except Exception as exc:                    # noqa: BLE001
                self.say(f'{name}: «стоп» не отправлен ({type(exc).__name__}: {str(exc)[:120]})')
        for node in self.nodes:
            if not node.dead:
                self.retire(node, 'конец прогона')
        for name in list(self.created):                 # создана (или создавалась), но узла не получила
            self.stop_group(name)

    def remember(self, base: str, forget: bool = False) -> None:
        """Список имён прогона на диске — ДО создания: `--stop` гасит их и ступени выше, даже если драйвер уже мёртв."""
        if forget:
            self.bases.remove(base)
        elif base not in self.bases:
            self.bases.append(base)
        Path(self.out, GROUPS_FILE).write_text(json.dumps(self.bases), encoding='utf-8')

    def start(self, names: list[str]) -> None:
        for name in names:
            why = self.limit() if self.billed else ''    # пока ждём образ следующей, первые уже платные
            if why:
                self.halt = why
                self.event(None, 'остальные группы не создаю', why)
                break
            self.launch(name, self.tier)

    def launch(self, base: str, tier: str) -> None:
        """Одна группа на тарифе `tier` (выше нижней ступени — имя с суффиксом). Имя занято → другое имя; чужую группу не гасим.
        В `groups.json` (список для `--stop`), `tiers` и `prices` имя попадает только ПОСЛЕ create: занятое чужое имя нигде не остаётся (T-20261205-26, совет 255)."""
        for _try in range(NAME_TRIES):
            name = base if tier == self.tier else KD.tier_suffix(base, tier)
            price = self.prepare(name, tier) if self.prepare else self.price
            self.created.append(name)                    # в памяти: `stop_all` погасит и недосозданную группу
            try:
                ok, why, t_start = self.cloud.create(name)
            except Halted as exc:                        # --stop/потолок, пока ждали образ: `/start` не слали, группа в stopped
                ok, why, t_start = False, f'ожидание прервано: {exc}', 0.0
            if why != 'name_conflict':
                break
            self.created.remove(name)
            self.event(None, f'{name}: имя занято (name_conflict) — чужую группу не трогаю')
            if not self.rename:
                return
            base = self.rename(base)
        else:
            self.event(None, f'группу не создал: имя занято {NAME_TRIES} раза подряд')
            return
        self.remember(base)                              # имя наше (группа могла появиться): теперь его знает `--stop`
        self.prices[name], self.tiers[name] = price, tier
        if t_start:
            self.billed[name] = [t_start, None]
        if not ok:
            self.event(None, f'{name} не запущена', why)
            self.stop_group(name)
            return
        node = Node(name, base, tier)
        node.gw = self.cloud.gateway(name)
        node.started = node.last_sign = self.clock()
        if self.make_ladder:
            node.ladder = self.make_ladder(name, base, tier, price, node.started)
        self.nodes.append(node)

    def _send(self, node: Node, job: dict, jid: str) -> bool:
        code, resp = node.gw.call('POST', '/job', job_body(job, jid), timeout=180)
        if code == 202:
            return True
        self.say(f'{node.name}: POST /job {jid} → {code} {str(resp)[:200]}')
        if code == 409:                                 # воркер перезапущен и кода не имеет
            self.requeue(node)
        return False

    def _result(self, node: Node, jid: str, job: dict, dest: str) -> str:
        code, raw = node.gw.call('GET', f'/result/{jid}', timeout=180, raw=True)
        if code != 200:
            return f'не забран ({code})'
        try:
            take_result(raw, job['outputs'], dest)
        except (ValueError, tarfile.TarError, OSError) as exc:
            return f'негоден: {exc}'
        return ''

    def wait_machine(self, node: Node, climb: bool) -> None:
        """Машины ещё не было ни разу и лестница включена: ждать, подняться или сдаться."""
        now, ladder = self.clock(), node.ladder
        if climb:
            if not self.todo:
                self.retire(node, 'машины не дали, а очередь пуста')
                return
            self.retire(node, f'на {node.tier} нет машин — ступенью выше ({ladder.to})')
            if node.name in self.unverified:             # две группы на одно место не держим
                self.event(None, f'на {ladder.to} не поднимаюсь', f'остановка {node.name} не подтверждена')
                return
            self.climbs.append((node.base, ladder.to))
        elif ladder.give_up:
            self.retire(node, 'машины не дали: лестница тарифов кончилась')
        elif ladder.holding:
            node.started = now                           # ждёт лестница; прежний сторож «машины не дали» считает от конца её ожидания
        elif now - node.started > NO_MACHINE_S:          # экземпляр есть, но до running не дошёл
            self.retire(node, 'машины не дали')

    def step(self, node: Node) -> None:
        now = self.clock()
        ladder = node.ladder
        if ladder is not None and not ladder.off and node.run_since is None:
            ins = self.cloud.instances(node.name)
            if ins is None:                              # сбой API: один-два раза ждём; третий подряд — «машины нет» по сторожу NO_MACHINE_S, часы времени идут
                node.api_fail += 1
                if node.api_fail >= API_FAIL_MAX:
                    ladder.holding = False
                    if now - node.started > NO_MACHINE_S:
                        self.retire(node, f'API не отвечает ({node.api_fail} сбоев подряд), машины не видно {NO_MACHINE_S / 60:.0f} мин')
                return
            node.api_fail = 0
            running = any(i.get('state') == 'running' for i in ins)
            climb = ladder.step(now, ins, None)          # увидела running — выключается до конца группы
            if not running:
                self.wait_machine(node, climb)
                return
        else:
            running = self.cloud.running(node.name)
        if running is None:
            return
        if not running:
            if node.run_since is not None:               # машину забрали (тариф low): задания назад, новая машина снова пройдёт контроль
                node.running_s, node.run_since = node.total_running(now), None
                self.requeue(node)
                node.started = now
                self.event(node, 'машина пропала')
            else:
                others = any(x.verified and not x.dead for x in self.nodes if x is not node)
                if now - node.started > (NO_MACHINE_WITH_OTHERS_S if others else NO_MACHINE_S):
                    self.retire(node, 'машины не дали')
            return
        if node.run_since is None:
            node.run_since = node.last_sign = now
            self.event(node, 'машина работает')
        code, view = node.gw.call('GET', '/jobs', timeout=40)
        if code != 200:
            if now - node.last_sign > max(NO_HEALTH_S, self.silent_s if node.verified else 0):
                self.retire(node, 'воркер не отвечает')
            return
        node.info = {k: view.get(k) for k in ('procs', 'cpus', 'cpu', 'load')}
        if node.boot is not None and view['boot'] != node.boot:
            self.requeue(node)
            self.event(node, 'воркер перезапущен — контроль заново')
        node.boot = view['boot']
        if view.get('sha') != self.spec['sha']:
            c, resp = node.gw.call('POST', '/code', self.code, timeout=300)
            if c != 200:
                self.say(f'{node.name}: POST /code → {c} {str(resp)[:200]}')
                if now - node.last_sign > NO_HEALTH_S:
                    self.retire(node, 'код не принят')
                return
            node.verified, node.control_sent, node.last_sign = False, False, now
        if not node.verified:
            self._control(node, view)
            return
        self._collect(node, view)
        procs = int(node.info.get('procs') or 1)
        while self.todo and len(node.inflight) < procs and not node.dead:
            job = self.todo[0]
            if job['id'] in node.inflight or not self._send(node, job, job['id']):
                break
            self.todo.pop(0)
            node.inflight[job['id']] = (job, self.clock())
        if node.inflight and now - node.last_sign > self.silent_s:
            self.retire(node, f'молчит {self.silent_s / 60:.0f} мин: ни одного готового задания')
        elif not self.todo and not node.inflight:
            self.retire(node, 'заданий не осталось')

    def _control(self, node: Node, view: dict) -> None:
        jid = f'_control-{self.control["id"]}'
        now = self.clock()
        if not node.control_sent:
            if self._send(node, self.control, jid):
                node.control_sent, node.last_sign = True, now
            return
        j = view['jobs'].get(jid)
        if j is None or j['status'] in ('queued', 'running'):
            if now - node.last_sign > self.silent_s:
                self.retire(node, 'контрольное задание не досчиталось')
            return
        if j['status'] != 'done':
            self.control_bad = True
            self.retire(node, f'контроль: отказ — {j["note"]}')
            return
        dest = os.path.join(self.out, '_control', f'{node.name}-{view["boot"]}')
        bad = self._result(node, jid, self.control, dest)
        if bad:
            self.retire(node, f'контроль: результат {bad}')
            return
        diff, n = compare(self.spec, self.control['outputs'], self.spec['control_ref'], dest)
        if diff:
            self.control_bad = True
            self.retire(node, f'контроль НЕ совпал: {len(diff)} расхождений из {n} файлов — {"; ".join(diff[:3])}')
            return
        node.verified, node.last_sign, self.control_ok = True, now, True
        self.event(node, 'контроль совпал', f'файлов {n}, процессор {node.info.get("cpu")}')

    def _collect(self, node: Node, view: dict) -> None:
        for jid, (job, sent) in list(node.inflight.items()):
            j = view['jobs'].get(jid)
            if j is None or j['status'] not in ('done', 'failed'):
                continue
            note = j['note']
            ok = j['status'] == 'done'
            if ok:
                bad = self._result(node, jid, job, self.out)
                if bad.startswith('не забран'):
                    continue
                ok, note = not bad, bad or note
            node.inflight.pop(jid)
            node.last_sign = self.clock()
            if ok:
                node.done += 1
                self.results[jid] = {'status': 'done', 'sek': j['sek'], 'node': node.name, 'wall_s': round(self.clock() - sent, 1)}
                self.say(f'{node.name}: {jid} готово {j["sek"]} с')
                continue
            self.failures += 1
            self.tries[jid] = self.tries.get(jid, 0) + 1
            self.results[jid] = {'status': 'failed', 'sek': j['sek'], 'node': node.name, 'note': note[:600]}
            self.say(f'{node.name}: {jid} ОТКАЗ ({self.failures} всего): {note[:300]}')
            if self.tries[jid] < JOB_TRIES:
                self.todo.append(job)

    def live(self) -> list[Node]:
        return [n for n in self.nodes if not n.dead]

    def serve(self) -> None:
        """Один обход живых машин (раздать, забрать). Зовётся и пока ждём образ группы ступенью выше: иначе остальные машины стояли бы платно и без заданий."""
        for node in self.live():
            self.cloud.beat(node.name)
            self.step(node)

    def serve_while_creating(self) -> None:
        why = self.halt or self.limit()
        if why:                                          # потолок/--stop настал, пока ждали образ — работающие гасим сразу, ожидание прерываем (Halted): `/start` погашенной группе не шлём
            self.halt = why
            for node in self.live():
                self.retire(node, why)
            raise Halted(why)
        self.serve()

    def climb(self) -> None:
        while self.climbs and not self.halt and (self.todo or any(n.inflight for n in self.live())):
            base, tier = self.climbs.pop(0)
            why = self.limit()                           # потолок денег/времени, стоп серии или --stop — новую группу не создаём
            if why:
                self.climbs.insert(0, (base, tier))
                return
            self.cloud.on_wait = self.serve_while_creating
            try:
                self.launch(base, tier)
            finally:
                self.cloud.on_wait = None

    def no_machine_anywhere(self) -> bool:
        return bool(self.make_ladder) and all(n.ladder is not None and n.ladder.holding for n in self.live())

    def loop(self) -> None:
        last, waiting = self.clock(), False
        while (self.todo or any(n.inflight for n in self.live())) and (self.live() or self.climbs):
            now = self.clock()
            if waiting:
                self.free_s += now - last
            last = now
            self.halt = self.halt or self.limit()
            if self.halt:
                self.event(None, 'стоп пачки', self.halt)
                return
            self.serve()
            waiting = self.no_machine_anywhere()
            self.climb()
            self.say(f'ход: готово {self.done_count()}/{self.total}, в очереди {len(self.todo)}, на машинах {[len(n.inflight) for n in self.live()]}, '
                     f'отказов {self.failures}, ≈{self.money():.3f} долл.')
            self.sleep(self.tick_s)

    def done_count(self) -> int:
        return sum(r['status'] == 'done' for r in self.results.values())

    def execute(self, names: list[str]) -> int:
        """Вся пачка; гашение — в `finally`, на любом выходе. Возвращает код выхода."""
        os.makedirs(self.out, exist_ok=True)
        self.t0 = self.clock()                          # потолок времени — вместе с созданием групп
        try:
            self.start(names)
            self.loop()
        finally:
            self.stop_all()
            self.write_summary()
        done = self.done_count()
        self.say(f'ИТОГ: готово {done} из {self.total}, отказов {self.failures}, не сделано {self.total - done}, расход ≈{self.money():.3f} долл.'
                 + (f' · ❗ не подтверждён стоп: {self.unverified}' if self.unverified else ''))
        if self.unverified:
            return 4
        if done == self.total:
            return 0
        return 3 if self.control_bad and not self.control_ok else 1

    def write_summary(self) -> None:
        now = self.clock()
        data = {'sha': self.spec['sha'], 'total': self.total, 'done': self.done_count(), 'failures': self.failures, 'halt': self.halt, 'usd': round(self.money(), 4),
                'price_h': self.price, 'running_s': {n.name: round(n.total_running(now)) for n in self.nodes},
                'billed_s': {name: round(s) for name, s in self.billed_s(now).items()}, 'tiers': self.tiers, 'prices_h': self.prices, 'waited_no_machine_s': round(self.free_s),
                'nodes': {n.name: {**n.info, 'done': n.done} for n in self.nodes}, 'unverified_stop': self.unverified, 'events': self.events, 'jobs': self.results}
        Path(self.out, 'summary.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


class LocalCloud:
    """Воркер уже запущен здесь (контейнер): бесплатная проверка того же цикла, что на Salad."""

    def __init__(self, url: str):
        self.url = url

    def create(self, name):
        return True, '', time.time()

    def gateway(self, name):
        return KD.Gateway(self.url, 'local')

    def running(self, name):
        return True

    def request_stop(self, name):
        pass

    def stop(self, name):
        return True

    def beat(self, name):
        pass


class SaladCloud:
    def __init__(self, MG, BR, bodies: dict, key: str, say=print, wait_s: float = 1500):
        self.MG, self.BR, self.bodies, self.key, self.say, self.wait_s = MG, BR, bodies, key, say, wait_s
        self.on_wait = None                              # что делать, пока ждём образ новой группы (ставит Run на время подъёма тарифа)

    def create(self, name):
        rec = SL.HR.read(name)
        if rec and rec.get('pid') != os.getpid():       # имя уже держит другой прогон — его запись не переписываем (иначе сторож погасил бы чужую живую группу)
            return False, 'name_conflict', 0.0
        KD.holder_do('write', name, 'salad_recount')     # ДО создания: убьют драйвер на любом шаге — cron увидит группу с мёртвым держателем
        if (SL.HR.read(name) or {}).get('pid') != os.getpid():
            return False, 'держатель не записан в реестр — без него группу не создаю', 0.0
        def nap(s):
            time.sleep(s)
            if self.on_wait:
                self.on_wait()
        ok, t_start, why = KD.create_and_start(self.MG, self.BR, name, self.bodies[name], say_fn=lambda *a: self.say(' '.join(str(x) for x in a)), wait_s=self.wait_s, sleep=nap,
                                               keep_conflict=True)
        if why == 'name_conflict':
            KD.holder_do('clear', name)                  # записали только что сами, а группа не наша
        return ok, why, t_start

    def gateway(self, name):
        _code, g = self.MG.api(f'/{name}')
        return KD.Gateway('https://' + ((g or {}).get('networking') or {}).get('dns', ''), self.key)

    def instances(self, name):
        code, g = self.MG.api(f'/{name}/instances')
        if code != 200:
            return None
        return (g or {}).get('instances') or (g or {}).get('items') or []

    def running(self, name):
        ins = self.instances(name)
        return None if ins is None else any(i.get('state') == 'running' for i in ins)

    def request_stop(self, name):
        self.MG.api(f'/{name}/stop', 'POST')

    def stop(self, name):
        code, _g = self.MG.api(f'/{name}')
        if code == 404:                                  # создания не было; список Salad отстаёт — смотрим ещё раз
            time.sleep(10)
            code, _g = self.MG.api(f'/{name}')
            if code == 404:
                KD.holder_do('clear', name)              # группы нет — запись держателя не нужна
                return True
        return KD.stop_and_verify(self.BR, name)

    def beat(self, name):
        KD.holder_do('beat', name)


def guard_problem(registry: str | None = None) -> str:
    """Почему платно стартовать нельзя из-за сторожа брошенных групп; пусто — сторож на посту (cron `idle_guard.sh` → `salad_live.py --stop-orphans`)."""
    age = SL.beat_age(registry)
    if age is None:
        return 'сторож брошенных групп здесь ни разу не отмечался (cron idle_guard.sh с этим кодом не стоит)'
    if age > SL.BEAT_MAX_S:
        return f'сторож брошенных групп молчит {age / 60:.0f} мин'
    return ''


def install_signals() -> None:
    """SIGINT/SIGTERM/SIGHUP → обычное исключение (сработает `finally` с гашением); повторный сигнал во время гашения не прерывает его."""
    seen = []

    def handler(num, _frame):
        if seen:
            return
        seen.append(num)
        raise SystemExit(128 + num)

    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, handler)


def say(*a) -> None:
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def run_cmd(a, spec: dict) -> int:
    if os.path.exists(os.path.join(a.out, 'summary.json')) or os.path.exists(os.path.join(a.out, STOP_FILE)):
        say(f'в {a.out} уже есть прогон — задайте новую папку --out')
        return 2
    code = code_body(spec, code_pack(spec['sha'], spec['code_paths'], a.repo))
    heaviest = max((float(j.get('weight') or 0) for j in spec['jobs']), default=0.0)
    silent_s = max(a.silent_min * 60, heaviest * 1.5)
    say(f'заданий {len(spec["jobs"])}, контроль {spec["control"]}, код {spec["sha"][:9]} {len(code["code_z"]) / 1e6:.1f} МБ, порог молчания {silent_s / 60:.0f} мин')
    install_signals()
    if a.local:
        return Run(spec, LocalCloud(a.local), a.out, code, max_s=a.max_min * 60, max_fail=a.max_fail, silent_s=silent_s, say=say, tick_s=3).execute(['local'])
    if not a.image or not a.cap or a.groups < 1:
        say('для Salad нужны --image (по digest), --cap (потолок, долл.) и --groups')
        return 2
    import bench_run as BR
    import migrate_groups as MG
    MG.env_from_file()
    ok_img, why, _gib = KD.check_image(a.image, MG.ghcr_auth())
    say('образ:', why)
    if not ok_img:
        return 3
    prof = KD.resource_profile(a.work_type)
    tier = (KD.allowed_tiers() or ['low'])[0]           # старт — нижняя ступень лестницы; пустую лестницу отвергнет group_body
    card, class_id, price = None, None, None
    for c in ([a.card] if a.card else [prof['card'], *prof['card_fallbacks']]):
        class_id, price = KD.gpu_class(MG, c, tier)
        if class_id and price:
            card = c
            break
    if not card:
        say('нет карты из профиля', a.work_type)
        return 3
    resources = KD.profile_resources(prof, VARIANT)
    command, worker_z = KW.bundle(WORKER)
    stamp = time.strftime('%m%d%H%M%S', time.gmtime())
    names = group_names(a.groups, stamp)
    env = {'PORT': str(PORT), 'KIT_WORKER_Z': worker_z, 'PROCS': str(procs_mashiny(spec, resources['cpu'])), 'MAX_LIFETIME_S': str(int(a.max_min * 60) + 300), 'IDLE_S': '600'}

    def body(name, t, cid):
        return KD.group_body(name, a.image, t, cid, PORT, env, MG.ghcr_auth(), command, work_type=a.work_type, variant=VARIANT, card=card)
    bodies = {n: body(n, tier, class_id) for n in names}
    say(f'карта {card}, {tier} {price} долл./ч (нет машин — выше по лестнице {" → ".join(KD.allowed_tiers())}), {resources["cpu"]} vCPU, групп {a.groups}, потолок {a.cap} долл., '
        f'потолок времени {a.max_min} мин')
    no_guard = guard_problem()
    say(no_guard or 'сторож брошенных групп на посту')
    if not a.apply:
        say('сухой прогон: группы не созданы, 0 долл.')
        return 0
    if no_guard:
        say('платный запуск запрещён: убитый драйвер оставил бы машины платиться')
        return 3
    KD.require_slot()
    KD.series_bind(a.series or f'recount-{stamp}')
    cloud = SaladCloud(MG, BR, bodies, os.environ['SALAD_API_KEY'], say)
    prices = {tier: (class_id, price)}

    def prepare(name, t):
        if t not in prices:
            prices[t] = KD.gpu_class(MG, card, t)       # цену и наличие уже проверила лестница (tier_climb_check)
        if name not in cloud.bodies:
            if t != tier:
                KD.grant_tier(t)                        # выше нижней ступени тело собирается только по праву лестницы
            try:
                cloud.bodies[name] = body(name, t, prices[t][0])
            finally:
                KD.revoke_tiers()
        return prices[t][1]

    def make_ladder(name, base, t, price_h, t0):
        check = KD.tier_climb_check(MG, card, {'expect': {'job_s': heaviest}}, name, lambda up: KD.tier_suffix(base, up), [a.cap])
        return KD.TierLadder(t, price_h, t0, check, say, name=name)

    def stop_reason():
        return KD.series_stop_reason() or ('стоп по команде --stop' if os.path.exists(os.path.join(a.out, STOP_FILE)) else '')

    run = Run(spec, cloud, a.out, code, price=price, cap=a.cap, max_s=a.max_min * 60, max_fail=a.max_fail, silent_s=silent_s, say=say, stop_reason=stop_reason,
              tier=tier, make_ladder=make_ladder, prepare=prepare, rename=renamed)
    try:
        return run.execute(names)
    finally:
        KD.revoke_tiers()
        err = KD.ledger_append({'task': a.series or 'recount', 'what': 'salad_recount', 'groups': list(run.tiers) or names, 'card': card, 'price_h': price, 'usd': round(run.money(), 4),
                                'done': run.done_count(), 'total': run.total, 'unverified_stop': run.unverified})
        if err:
            say(err)


def stop_cmd(a) -> int:
    """`--stop`: погасить группы прогона `--out` на всех ступенях лестницы (`KD.stop_ladder`). Живой драйвер видит метку STOP, новых групп не создаёт и гасит свои."""
    try:
        bases = json.loads(Path(a.out, GROUPS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        say(f'нет списка групп в {a.out} ({type(exc).__name__}) — гасить нечего; проверить: tools/ops/salad_live.py')
        return 2
    Path(a.out, STOP_FILE).write_text(time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), encoding='utf-8')
    import bench_run as BR
    import migrate_groups as MG
    MG.env_from_file()
    ok = True
    for base in bases:
        try:
            if BR.group_state(base)[0] == 404:           # нижней нет (не создалась) — всё равно смотрим ступени выше
                found, unknown = KD.ladder_variants(BR, base)
                for name in found:
                    ok = KD.stop_and_verify(BR, name) and ok
                ok = ok and not unknown
            else:
                ok = KD.stop_ladder(BR, base) and ok
        except Exception as exc:                         # noqa: BLE001 — сбой на одной группе не оставляет остальные
            say(f'{base}: стоп не удался ({type(exc).__name__}: {str(exc)[:120]})')
            ok = False
    say(f'групп в списке {len(bases)}: ' + ('все погашены' if ok else '❗ не все остановки подтверждены — проверить tools/ops/salad_live.py'))
    return 0 if ok else 4


def compare_cmd(a, spec: dict) -> int:
    bad_jobs, files, checked = [], 0, 0
    for j in spec['jobs']:
        refs = [p for p in j['outputs'] if os.path.exists(under(spec['control_ref'], p))]
        if not refs:
            continue
        checked += 1
        diff, n = compare(spec, j['outputs'], spec['control_ref'], a.out)
        files += n
        if diff:
            bad_jobs.append(j['id'])
            say(f'{j["id"]}: ' + '; '.join(diff[:4]) + (f' … ещё {len(diff) - 4}' if len(diff) > 4 else ''))
    say(f'СВЕРКА: заданий с эталоном {checked} из {len(spec["jobs"])}, файлов {files}, разошлись {len(bad_jobs)}')
    return 0 if checked and not bad_jobs else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('what', choices=('check', 'run', 'compare'))
    ap.add_argument('--spec', required=True)
    ap.add_argument('--out')
    ap.add_argument('--repo', default=REPO, help='репозиторий, из которого берётся код по sha')
    ap.add_argument('--local', help='адрес уже запущенного здесь воркера (бесплатно)')
    ap.add_argument('--image')
    ap.add_argument('--groups', type=int, default=0)
    ap.add_argument('--cap', type=float, default=0.0)
    ap.add_argument('--card')
    ap.add_argument('--work-type', default=WORK_TYPE, help='строка профиля ресурсов (rules/salad-resources.json): vyrezka_gpu — расчёты с видеокартой')
    ap.add_argument('--series', help='метка серии (штатный стоп: salad_ceiling.py --stop-series)')
    ap.add_argument('--max-min', type=float, default=45)
    ap.add_argument('--max-fail', type=int, default=3)
    ap.add_argument('--silent-min', type=float, default=15)
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--stop', '--stop-only', dest='stop', action='store_true', help='погасить группы прогона --out на всех ступенях тарифа')
    a = ap.parse_args(argv)
    if a.stop:                                           # гашение не зависит от того, годно ли ещё задание
        if not a.out:
            ap.error('нужен --out')
        return stop_cmd(a)
    spec = load_spec(a.spec)
    if a.what == 'compare':
        if not a.out:
            ap.error('нужен --out')
        return compare_cmd(a, spec)
    bad = spec_problems(spec)
    if bad:
        say(f'задание негодно ({len(bad)}): ' + ' | '.join(bad[:8]))
        return 2
    if a.what == 'check':
        say(f'задание годно: заданий {len(spec["jobs"])}, контроль {spec["control"]}')
        return 0
    if not a.out:
        ap.error('нужен --out')
    return run_cmd(a, spec)


if __name__ == '__main__':
    sys.exit(main())
