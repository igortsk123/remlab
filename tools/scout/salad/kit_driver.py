#!/usr/bin/env python3
"""НАБОР SALAD — ДРАЙВЕР ПЛАТНЫХ ПРОБ (T-20261121-178/2). Всё, что уроки пула мешей и проб Salad (724, 734, 737, 740, 748, 754, 755…) требуют от драйвера, — в ОДНОМ месте.
Новая проба пишет только функцию модели (`Spec`: тело группы, что послать, как проверить результат); охрана денег, ожидание образа, сторожа и гашение — отсюда.

ЧТО ДАЁТ (урок → функция):
  • 755 «создано = 201 + группа видна»; 504/обрыв → ищем группу по имени (подхват, не второй create), 502/503 → один повтор, name_conflict после 504 → подхват; счётчики retries_create/adopted_after_504 (T-20261123-03/1; правила — rules/salad-groups.json → api_retry) `api_retry`, `orphan_check`, `create_and_start` (старт на большой образ → HTTP 400 → ждём бесплатно до `wait_s`, e022e305)
  • ADR-0137 образ только по digest + сжатый размер ≤ 35 ГиБ до /start .... `check_image` (манифест реестра, бесплатно)
  • 737 деньги по ЖИВОЙ цене, потолок пробы и общий ......................... `gpu_class`, `cost_usd`, `Watch` (`money`/`probe_cap`)
  • 724/754 «running, started=false, 503»: ждать started, не running ........ `Watch` (`no_start` от running, `no_health` от started)
  • 734/740 докачка весов стоит .............................................. `weights_slow`/`weights_stalled` (`download_stalled`)
  • 734/357 докачка ОБРАЗА медленная (прогноз >15 мин через 8) → пересадка ... `pull_verdict`, `PullGuard` (общий бюджет `node_health`, ≤3, обе медленные → ждём)
  • 748/755 молчащая платная нода .............................................. журнал раз в минуту (`say`), `not_ready`, `time`, `no_machine`
  • 578/700 стоп с проверкой «0 нод», в `finally` ................................ `stop_and_verify`
  • правило р.5 («--no-slot») платное только под `heavy-slot --prio 2` ....... `require_slot`
  • расход каждой пробы — строка в общий учёт ............................... `ledger_append` (`SALAD_PROBE_LEDGER`)
Сторож набора: `tests_kit.py` — каждый драйвер проб в tools/scout обязан импортировать этот модуль, каждый воркер — идти через `kit_worker` (или свой сокет `::`).
"""
from __future__ import annotations

import argparse
import base64  # noqa: F401 — модели удобно иметь под рукой
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import env_predel as EP  # noqa: E402 — код воркера частями и сторож размера переменных тела (Z99 к6: 135 576 байт одной переменной → E2BIG, Exited:255)

UA = 'remlab-mesh/1.0'                  # без User-Agent API Salad и Cloudflare отвечают 403 (урок 748)
MAX_IMAGE_GIB = 35.0                    # сжатый размер образа: предел Salad 35 ГБ (https://docs.salad.com/container-engine/explanation/infrastructure-platform/container-registries, «может измениться») и канон ADR-0137 «веса вшиты, лимит 35»; 30 был строже канона без основания (21.11, решение директора). Медленную докачку большого образа ловит PullGuard (норма от размера)
DIGEST_RE = re.compile(r'^[A-Za-z0-9._\-/:]+@sha256:[0-9a-f]{64}$')
DEFAULT_API_RULES = {'retries': 1, 'status_codes': [502, 503], 'pauses_s': [20], 'timeout_codes': [504, 599], 'lookup_pauses_s': [5, 15, 30], 'timeout_retries': 1,
                     'conflict_codes': [400, 409], 'conflict_type': 'name_conflict'}     # запасные числа; живые — rules/salad-groups.json → api_retry
API_COUNTERS = {'retries_create': 0, 'retries_start': 0, 'adopted_after_504': 0, 'adopted_after_503': 0, 'orphans_stopped': 0, 'retries_post': 0, 'foreign_conflicts': 0}   # счётчики итога прогона: каждый повтор/подхват — не молча
CEILING_REFUSED = 429                  # псевдокод отказа ворот предела (salad_ceiling.REFUSED): группа не создана/не стартована, платного нет
NO_ANSWER = 599                        # псевдокод «ответа нет» (обрыв, таймаут сокета): MG.api в этих случаях бросает исключение, а код ≥ 300 нужен всем вызывающим
SLOT_PRIO = 2                           # платные пробы — heavy-slot --prio 2 (P-038)
SAFE_PREFIXES = ('mesh-', 'render-', 'trial-')       # чужие боевые группы не трогаем и не считаем «посторонними»
HOLD = 'hold'                                         # before_job вернул HOLD → очередное задание пока не отправляем (нода прогрета и ждёт решения), цикл идёт дальше


def say(*a) -> None:
    print(time.strftime('%H:%M:%S'), *a, flush=True)


_HR_MOD = None


def _hr():
    """Реестр держателей групп (`holder_registry.py`, T-20261124-42/1, урок 929). Не нашли модуль — None, драйвер идёт без записи (платное не падает из-за учёта).
    Модуль грузится один раз на процесс: в нём нити пульса аренды (Р11) — второй экземпляр завёл бы вторую нить на ту же группу."""
    global _HR_MOD
    if _HR_MOD is not None:
        return _HR_MOD
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('holder_registry', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'holder_registry.py'))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _HR_MOD = m
        return m
    except Exception as e:  # noqa: BLE001
        say(f'!! реестр держателей недоступен ({type(e).__name__}) — идём без записи')
        return None


def holder_do(fn: str, *args, **kw) -> None:
    """`holder_registry.<fn>(*args)`; любая ошибка — строка в журнал, драйвер идёт дальше."""
    try:
        m = _hr()
        if m is not None:
            getattr(m, fn)(*args, **kw)
    except Exception as e:  # noqa: BLE001
        say(f'!! реестр держателей: {fn} не удалось ({type(e).__name__}: {str(e)[:80]})')


# ── T-20261212-17 (владелец TG 5195/5220, совет 301): сторожа Salad, общие для ВСЕХ драйверов, что создают группу.
# Урок 902 (12.12): сбой DNS на pakardev уронил опрос исключением, группа жила без хозяина (≈ 2 долл.); `trial-pixal3d-*` не гасил никто.
NET_PAUSES_S = (10, 30, 60, 120)        # паузы повтора опроса при сбое СВЯЗИ у нас (последняя повторяется)
NET_LOST_AFTER_S = 300                  # связи нет столько секунд подряд → net_lost: гасим группу, ❗ в hod
NET_MAX_TRIES = 12                      # страховка: не больше стольких попыток, даже если часы стоят
STOP_VERIFY_MAX_S = 1800                # гашение повторяется до подтверждения «0 нод» не дольше этого
STOP_VERIFY_PAUSE_S = 30
STOP_FALSE_RETRIES = 2                  # «стоп не подтвердился» без сбоя сети — столько повторов
TRIAL_BEAT_DIR = '/opt/remlab/meshes/trialguard'     # отметки держателей на приёмнике; читает infra/server/trial-guard.py
TRIAL_BEAT_EVERY_S = 60.0
SERVER_SSH = ['ssh', '-o', 'ConnectTimeout=10', '-o', 'BatchMode=yes', '-p', '22222', 'root@89.167.127.0']


class NetLost(Exception):
    """Связь с Salad (опрос группы) не вернулась за `NET_LOST_AFTER_S`: драйвер гасит группу и пишет ❗."""


def net_error(exc: BaseException) -> bool:
    """Сбой СВЯЗИ у нас (DNS, отказ соединения, таймаут), а не ответ Salad: HTTPError — ответ, его не повторяем."""
    return isinstance(exc, (urllib.error.URLError, socket.gaierror, TimeoutError, ConnectionError)) and not isinstance(exc, urllib.error.HTTPError)


def alert(text: str, say_fn=say) -> None:
    """❗ в журнал драйвера и, если задан `SALAD_ALERT_FILE` (hod директора), строкой в файл."""
    say_fn('❗', text)
    path = os.environ.get('SALAD_ALERT_FILE')
    if path:
        try:
            with open(path, 'a', encoding='utf-8') as f:
                f.write(f'[salad-сторож] {time.strftime("%H:%M")} · ❗ {text}\n')
        except OSError:
            pass


def net_retry(fn, *args, what: str = 'запрос Salad', say_fn=say, sleep=time.sleep, clock=time.time, pauses=NET_PAUSES_S, lost_after_s: float = NET_LOST_AFTER_S,
              max_tries: int = NET_MAX_TRIES, **kw):
    """`fn(*args)` с повтором при сбое связи (паузы 10/30/60/120 с). Не вернулась за `lost_after_s` → `NetLost`. Любая другая ошибка — наверх сразу."""
    t0, n = clock(), 0
    while True:
        try:
            return fn(*args, **kw)
        except Exception as e:  # noqa: BLE001
            if not net_error(e):
                raise
            n += 1
            waited = clock() - t0
            if waited >= lost_after_s or n >= max_tries:
                raise NetLost(f'{what}: связи нет {waited:.0f} с, {n} попыток ({type(e).__name__})') from e
            pause = pauses[min(n - 1, len(pauses) - 1)]
            say_fn(f'!! {what}: сбой связи ({type(e).__name__}) — повтор через {pause} с ({n}/{max_tries}, без связи {waited:.0f} с из {lost_after_s:.0f})')
            sleep(pause)


class NetSafeBR:
    """Обёртка над `bench_run`: чтение группы/нод переживает сбой сети (`net_retry`), остальное — как есть. Без неё `BR.group_state` падал исключением и бросал платную группу."""

    def __init__(self, br, say_fn=say, sleep=time.sleep, clock=time.time):
        self._br, self._say, self._sleep, self._clock = br, say_fn, sleep, clock

    def __getattr__(self, name):
        return getattr(self._br, name)

    def group_state(self, name):
        return net_retry(self._br.group_state, name, what='состояние группы', say_fn=self._say, sleep=self._sleep, clock=self._clock)

    def instances(self, name):
        return net_retry(self._br.instances, name, what='ноды группы', say_fn=self._say, sleep=self._sleep, clock=self._clock)


def stop_until_verified(stop_fn, name: str, say_fn=say, sleep=time.sleep, clock=time.time, max_s: float = STOP_VERIFY_MAX_S, pause_s: float = STOP_VERIFY_PAUSE_S,
                        false_retries: int = STOP_FALSE_RETRIES) -> bool:
    """Гашение, которое повторяется до подтверждения «0 нод» (`stop_fn()` → True). Сбой сети — повтор через `pause_s` до `max_s`; «не подтвердилось» без сбоя — ещё `false_retries` раз.
    Не подтвердили вовсе — ❗ (группа может быть жива и платная: гасить руками)."""
    t0, n_false = clock(), 0
    while True:
        try:
            if stop_fn():
                return True
            n_false += 1
            if n_false > false_retries:
                break
            say_fn(f'!! остановка группы {name} не подтверждена — повтор {n_false} из {false_retries}')
        except Exception as e:  # noqa: BLE001
            if not net_error(e):
                raise
            say_fn(f'!! остановка группы {name}: сбой связи ({type(e).__name__}) — повтор через {pause_s:.0f} с')
        if clock() - t0 >= max_s:
            break
        sleep(pause_s)
    alert(f'группа {name}: остановка НЕ подтверждена за {clock() - t0:.0f} с — проверить и погасить вручную (платная сирота)', say_fn)
    return False


_last_beat: dict = {}


def server_beat(name: str, now: float | None = None, run=subprocess.run, every_s: float = TRIAL_BEAT_EVERY_S) -> bool:
    """Отметка «группу веду я» на приёмнике (`TRIAL_BEAT_DIR/holder-<группа>.json`, время — по mtime): по ней сторож на сервере (`infra/server/trial-guard.py`) гасит
    брошенную группу, даже если pakardev ослеп. Раз в `every_s`; ошибка связи не роняет драйвер. В тестах (pytest) и при `TRIAL_GUARD_BEAT=0` — не отмечается."""
    if os.environ.get('TRIAL_GUARD_BEAT') == '0' or os.environ.get('PYTEST_CURRENT_TEST') or os.path.basename(sys.argv[0] or '').startswith(('tests_', 'test_')):
        return False
    now = time.time() if now is None else now
    if now - _last_beat.get(name, 0.0) < every_s:
        return False
    _last_beat[name] = now
    body = json.dumps({'ts': int(now), 'group': name})
    try:
        r = run(SERVER_SSH + [f"mkdir -p {TRIAL_BEAT_DIR} && echo '{body}' > {TRIAL_BEAT_DIR}/holder-{name}.json"], capture_output=True, text=True, timeout=20)
        return r.returncode == 0
    except (subprocess.SubprocessError, OSError):
        return False


class ServerBeater:
    """Поток отметки «веду я» (раз в `every_s`, по умолчанию 30 с): идёт, пока жив ПРОЦЕСС драйвера, даже когда главный цикл стоит на скачивании GLB (таймаут до 900 с) или ждёт задание.
    Процесс умер — поток умер вместе с ним, отметка протухает, серверный сторож гасит группу. `stop()` — после подтверждённого гашения (отметку снимает сам сторож по остановленной группе)."""

    def __init__(self, name: str, every_s: float = 30.0, beat=None):
        self.name, self.every_s, self._stop_ev = name, every_s, threading.Event()
        self._beat = beat or (lambda n: server_beat(n, every_s=0.0))
        self.t = threading.Thread(target=self._loop, name=f"beat-{name}", daemon=True)

    def _loop(self) -> None:
        while not self._stop_ev.is_set():
            try:
                self._beat(self.name)
            except Exception:  # noqa: BLE001 — отметка не должна ронять драйвер
                pass
            self._stop_ev.wait(self.every_s)

    def start(self) -> "ServerBeater":
        self.t.start()
        return self

    def stop(self) -> None:
        self._stop_ev.set()


def stopped_by_line(stops) -> str:
    """Сводка причин остановки групп прогона одной строкой: «pull_slow ×2, no_machine ×0, net_lost ×1» (фиксированные причины всегда, прочие — если были)."""
    from collections import Counter
    c = Counter(str(x) for x in stops if x)
    keys = ['pull_slow', 'no_machine', 'net_lost']
    keys += sorted(k for k in c if k not in keys and k != 'done')
    return ', '.join(f'{k} ×{c.get(k, 0)}' for k in keys) + f' (всего групп {sum(1 for _ in stops)}, done ×{c.get("done", 0)})'


def node_beat() -> Callable[[bool], None]:
    """Пульс для внешних «часов ноды» (`node_clock.py`: срок жизни — от выдачи машины). Не загрузились — без пульса: часы срежут по молчанию (ошибка в сторону денег)."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('node_clock', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'node_clock.py'))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m.Beat()
    except Exception as e:  # noqa: BLE001
        say(f'!! часы ноды недоступны ({type(e).__name__}) — без пульса')
        return lambda running: None


_SC_MOD = None


def _sc():
    """Ворота предела живых машин (`salad_ceiling.py`): общий для всех проб замок и счёт по ВСЕМ группам аккаунта. Не нашли модуль — None → создание ЗАПРЕЩЕНО (на деньгах «не знаю» = отказ).
    Модуль грузится ОДИН раз на процесс (T-58/3): в нём живёт серия процесса (`bind_series`) и момент старта — повторная загрузка их бы обнулила."""
    global _SC_MOD
    if _SC_MOD is not None:
        return _SC_MOD
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('salad_ceiling', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'salad_ceiling.py'))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _SC_MOD = m
        return m
    except Exception as e:  # noqa: BLE001
        say(f'!! ворота предела Salad недоступны ({type(e).__name__}: {str(e)[:80]})')
        return None


def ceiling_admit(MG, name: str, need: int | None, **kw) -> tuple[bool, str]:
    """Перед КАЖДЫМ create/start группы: можно ли поднять ещё `need` машин под общим пределом (`salad_ceiling` в rules/loop5.json). Нет → (False, причина), группа не создаётся."""
    m = _sc()
    if m is None:
        return False, 'Salad: ворота предела недоступны — группу не создаю'
    try:
        return m.admit(MG, name, need, **kw)
    except Exception as e:  # noqa: BLE001 — сбой ворот = отказ, не «свободно»
        return False, f'Salad: ворота предела упали ({type(e).__name__}: {str(e)[:100]}) — группу не создаю'


def ceiling_release(name: str) -> None:
    """Снять резерв места под группу (погашена с «0 нод» или не создалась). Не бросает."""
    try:
        m = _sc()
        if m is not None:
            m.release(name)
    except Exception as e:  # noqa: BLE001
        say(f'!! резерв предела: снять не удалось ({type(e).__name__}: {str(e)[:80]})')


def series_stop_reason() -> str:
    """Стоп серии (T-20261124-58/3): причина, если штатная команда стопа серии записала метку ПОСЛЕ старта этого процесса; пусто — идём дальше. Не бросает. Метку читают и ворота (`admit`)."""
    m = _sc()
    try:
        return m.series_stopped() if m is not None else ''
    except Exception:  # noqa: BLE001 — не прочитали метку: решают ворота (они же её читают при каждом создании)
        return ''


def series_bind(key: str) -> None:
    """Объявить серию процесса (драйвер, `--series`): ворота этого процесса начинают видеть метку стопа серии. Повторный вызов с тем же ключом момент старта не сдвигает."""
    m = _sc()
    if m is not None and key and m.series_key() != key:
        m.bind_series(key)


def image_digest(image: str) -> str:
    mm = re.search(r'sha256:([0-9a-f]{64})', image or '')
    return mm.group(1) if mm else ''


def worker_version(image: str, worker_file: str = '') -> str:
    """Короткая версия воркера (6 hex): дайджест образа + код воркера (файл `worker_file`). Едет в записи тёплой ноды и (по умолчанию) в имени группы; тёплая нода другой версии не берётся
    (T-20261124-58/3: ночью 24.11 тёплые ноды держали образ без этапа 07b → HTTP 400, а по имени группы версию было не видно)."""
    h = hashlib.sha1()
    h.update((image_digest(image) or image or '').encode())
    try:
        with open(worker_file, 'rb') as f:
            h.update(f.read())
    except (OSError, TypeError, ValueError):
        pass
    return h.hexdigest()[:6]


# ---------------------------------------------------------------- деньги
def cost_usd(running_s: float, price: float, reserve_s: float = 60.0) -> float:
    """Начисления по времени `running` + запас на отставание счёта (платим с момента running)."""
    return max(0.0, running_s + (reserve_s if running_s > 0 else 0.0)) / 3600.0 * price


def effective_cap(first_done: bool, probe_cap: float, cap: float) -> float:
    """До первого готового задания действует потолок пробы, после — общий."""
    return cap if first_done else min(probe_cap, cap)


def _get_json(url: str, headers: dict | None = None, timeout: int = 60) -> dict:
    hdr = {'User-Agent': UA, **(headers or {})}
    auth = hdr.pop('Authorization', None)
    req = urllib.request.Request(url, headers=hdr)
    if auth:
        req.add_unredirected_header('Authorization', auth)      # конфиг образа реестр отдаёт редиректом на хранилище — туда токен не несём
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b'{}')


_VRAM_NAME_RE = re.compile(r'\((\d+)\s*GB\)')
_VRAM_FIELDS = ('vram_gb', 'memory_gb', 'gpu_memory_gb')         # числовое поле памяти, если Salad его когда-нибудь добавит; сегодня в gpu-classes его НЕТ (id, name, prices, is_high_demand, gpu_class_type)


def gpu_vram_gb(item) -> int | None:
    """ЕДИНСТВЕННОЕ место, где узнаём видеопамять класса Salad из ОТВЕТА API `gpu-classes` (Z116, владелец TG 6547: «не по именам из профиля»).
    Числовое поле памяти (если API его отдаст) — приоритет; сегодня память только в скобках имени класса из того же ответа: «RTX 5090 (32 GB)» → 32.
    Строку-имя тоже принимаем (старые вызовы). Не разобрать — None: вызывающий ОТКАЗЫВАЕТ, а не «берёт»."""
    if isinstance(item, dict):
        for k in _VRAM_FIELDS:
            v = item.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return int(v)
        name = item.get('name')
    else:
        name = item
    m = _VRAM_NAME_RE.search(name or '') if isinstance(name, str) else None
    return int(m.group(1)) if m else None


def vram_refusal(items, names, min_vram_gb) -> str:
    """'' — можно; иначе причина отказа ДО создания группы: каждый из `names` обязан быть в ответе API `items`, иметь разобранную память и не меньше порога `min_vram_gb`
    (профиль: `rules/salad-resources.json` → `min_vram_gb`). Порога нет (None) — проверки нет (рендер кадров и прочее, как прежде). Нет ответа API — отказ: памяти не знаем."""
    if min_vram_gb is None:
        return ''
    by_name = {str(c.get('name')): c for c in (items or []) if isinstance(c, dict)}
    for n in [x for x in names if x]:
        c = by_name.get(n)
        if c is None:
            return f'класс «{n}» не найден в ответе gpu-classes — память карты неизвестна, группу не создаю'
        gb = gpu_vram_gb(c)
        if gb is None:
            return f'у класса «{n}» в ответе gpu-classes нет памяти карты — группу не создаю'
        if gb < min_vram_gb:
            return f'класс «{n}» — {gb} ГБ видеопамяти, профилю нужно от {min_vram_gb} ГБ — группу не создаю'
    return ''


def _vram_kw(prof: dict | None) -> dict:
    """{'min_vram_gb': N} из профиля, если порог задан; нет порога — пусто (вызов `gpu_class` как прежде)."""
    mv = (prof or {}).get('min_vram_gb')
    return {} if mv is None else {'min_vram_gb': mv}


def gpu_class(MG, name: str, tier: str, fetch: Callable[[str, dict], dict] | None = None, min_vram_gb: int | None = None) -> tuple[str | None, float | None]:
    """Класс карты по имени → (id, ЖИВАЯ цена $/ч на тарифе). Снимок цен в rules/ устаревает (19.11: 4090 high $0,44 против $0,33). Нет класса/ответа — (None, None).
    `min_vram_gb` (из профиля): память класса в ответе API меньше порога или не разобрана — тоже (None, None): отказ, не «взять» (Z116)."""
    try:
        svoi = getattr(MG, 'gpu_items', None)          # площадка со своими ценами (Clore): за классами Salad не ходим и ключ Salad ей не шлём
        if svoi:
            d = {'items': svoi()}
        else:
            url = MG.API.split('/projects/')[0] + '/gpu-classes'
            d = (fetch or (lambda u, h: _get_json(u, h)))(url, {'Salad-Api-Key': os.environ['SALAD_API_KEY']})
        for c in d.get('items') or []:
            if c.get('name') == name and c.get('id'):
                if min_vram_gb is not None and not (gpu_vram_gb(c) or 0) >= min_vram_gb:
                    return None, None
                price = None
                for x in c.get('prices') or []:
                    if str(x.get('priority')).lower() == tier:
                        price = float(x['price'])
                return c['id'], price
    except Exception:  # noqa: BLE001 — нет сети/ключа/формата: класс не найден, группу не создаём
        pass
    return None, None


# ---------------------------------------------------------------- сверка архитектуры CUDA образа с картой ДО группы (урок 742)
CARD_ARCH = (('RTX 50', '12.0'), ('RTX 40', '8.9'), ('RTX 30', '8.6'), ('RTX 20', '7.5'), ('GTX 16', '7.5'), ('A100', '8.0'), ('H100', '9.0'))


def card_arch(card: str) -> str | None:
    """Вычислительная архитектура карты по имени класса Salad («RTX 5090 (32 GB)» → '12.0'); незнакомая карта — None (не блокируем, а говорим)."""
    return next((arch for key, arch in CARD_ARCH if key in (card or '')), None)


def arch_refusal(card: str, image_archs) -> str:
    """'' — можно; иначе причина отказа ДО создания группы. `image_archs` — архитектуры, под которые собран образ (``('12.0',)``); пусто — модель не заявила, проверка не делается.
    Урок 742: образ под 8.9 на картах 8.6 и 12.0 — «no kernel image», ≈$0,05 впустую; здесь отказ до денег."""
    if not image_archs:
        return ''
    arch = card_arch(card)
    if arch is None:
        return ''
    if arch not in {str(x) for x in image_archs}:
        return f'образ собран под CUDA-архитектуры {sorted(map(str, image_archs))}, карта «{card}» — {arch}: «no kernel image» (урок 742); группу не создаю'
    return ''


# ---------------------------------------------------------------- образ: digest и размер из манифеста
class ImageRefused(RuntimeError):
    pass


def split_image(image: str) -> tuple[str, str, str]:
    """`ghcr.io/owner/name@sha256:…` → (реестр, репозиторий, ссылка). Не digest — ImageRefused (ADR-0137: тег может уехать, образ по тегу не воспроизводится)."""
    if not DIGEST_RE.fullmatch(image or ''):
        raise ImageRefused(f'образ «{image}» не по digest (нужно имя@sha256:<64 hex>; ADR-0137)')
    name, _, digest = image.partition('@')
    first, _, rest = name.partition('/')
    if '.' in first or ':' in first:
        host, repo = first, rest
    else:
        host, repo = 'docker.io', name
    repo = repo.split(':')[0] if '@' not in repo else repo
    return host, repo, digest


def image_manifest(get: Callable[[str, dict], dict], repo: str, ref: str, arch: str = 'amd64') -> dict:
    """Манифест образа. Индекс (мультиархитектура) → берём linux/<arch>. `get(путь, заголовки)` → JSON (подставляется в тестах)."""
    accept = ', '.join(['application/vnd.oci.image.index.v1+json', 'application/vnd.docker.distribution.manifest.list.v2+json',
                        'application/vnd.oci.image.manifest.v1+json', 'application/vnd.docker.distribution.manifest.v2+json'])
    m = get(f'/v2/{repo}/manifests/{ref}', {'Accept': accept})
    if m.get('manifests'):
        pick = next((x for x in m['manifests'] if (x.get('platform') or {}).get('os') == 'linux' and (x.get('platform') or {}).get('architecture') == arch), None)
        if pick is None:
            raise ImageRefused(f'в индексе образа нет linux/{arch}')
        m = get(f'/v2/{repo}/manifests/{pick["digest"]}', {'Accept': accept})
    if not m.get('layers'):
        raise ImageRefused('манифест без слоёв — размер не определить')
    return m


def _manifest_size(m: dict) -> int:
    return int((m.get('config') or {}).get('size') or 0) + sum(int(x.get('size') or 0) for x in m['layers'])


def manifest_bytes(get: Callable[[str, dict], dict], repo: str, ref: str, arch: str = 'amd64') -> int:
    """Сжатый размер образа по манифесту: config + слои."""
    return _manifest_size(image_manifest(get, repo, ref, arch))


# ---------------------------------------------------------------- рецепт образа: метка remlab.recipe = печать rules/salad-image-recipe.json (T-20261212-14, TG 5157)
RECIPE_LABEL = 'remlab.recipe'
RECIPE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'salad-image-recipe.json')


def recipe_problems(get: Callable[[str, dict], dict], repo: str, manifest: dict, gib: float) -> tuple[list, list]:
    """(жёсткие, мягкие). Жёсткие — печати нет вовсе (нет метки, метка или рецепт не читаются): платный запуск — отказ всегда (Z103/1, владелец TG 3914).
    Мягкие — старая печать, размер больше предела рецепта: отказ или предупреждение по salad-groups.json → image_recipe.mode."""
    try:
        with open(RECIPE_PATH, encoding='utf-8') as fh:
            recipe = json.load(fh)
        seal, limit = recipe['_seal'], float(recipe['predely']['max_compressed_gib'])
    except (OSError, ValueError, KeyError) as exc:
        return [f'рецепт образа не прочитан ({type(exc).__name__})'], []
    hard, soft = [], ([f'сжатый {gib:.1f} ГиБ больше {limit:g} ГиБ по рецепту'] if gib > limit else [])
    try:
        digest = (manifest.get('config') or {}).get('digest')
        config = get(f'/v2/{repo}/blobs/{digest}', {}) if digest else {}
        label = ((config.get('config') or {}).get('Labels') or {}).get(RECIPE_LABEL)
        if not label:
            hard.append(f'у образа нет метки {RECIPE_LABEL} — собран не по рецепту')
        elif label != seal and label not in recipe.get('_godnye', []):     # `_godnye` — прежние печати, после которых правила не ужесточались (recipe_seal.py)
            soft.append(f'метка {RECIPE_LABEL} старая ({label[:12]}, действующий рецепт {seal[:12]}) — пересобрать')
    except Exception as exc:  # noqa: BLE001
        hard.append(f'метку образа не прочитал ({type(exc).__name__}: {str(exc)[:100]})')
    return hard, soft


def recipe_problem(get: Callable[[str, dict], dict], repo: str, manifest: dict, gib: float) -> str:
    """'' — образ собран по действующему рецепту; иначе что не так. Метку ставит сборка после линтера tools/ops/image_recipe_check.py."""
    hard, soft = recipe_problems(get, repo, manifest, gib)
    return '; '.join(hard + soft)


def legacy_unlabeled(ref: str) -> bool:
    """Образ из списка «старые без метки» (salad-groups.json → image_recipe.starye_bez_metki): собран до рецепта 12.12 и ещё работает в конвейере.
    Список только убавляют (сторож — tests_kit.py): новый образ без метки в него не попадёт, его отказывают."""
    return ref in (salad_rules('image_recipe').get('starye_bez_metki') or [])


# ---------------------------------------------------------------- сеть на ноде: флаги докачки (Z103/1, владелец TG 3914; рецепт Р2)
FETCH_FLAG = re.compile(r'[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*_FETCH')
FETCH_OFF = ('', '0', 'false', 'no', 'off')


def net_exception_flags(path: str | None = None) -> set:
    """Флаги, которым запечатанный рецепт разрешил сеть на ноде (ключ isklyucheniya_seti, запись советника с pochemu и sovetnik). Печать сломана — пусто."""
    import importlib.util
    try:
        with open(path or RECIPE_PATH, encoding='utf-8') as fh:
            text = fh.read()
        spec = importlib.util.spec_from_file_location('conveyor_seal', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ops', 'conveyor_seal.py'))
        seal = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(seal)
        if seal.verify_text(text) is not True:
            return set()
        rows = json.loads(text).get('isklyucheniya_seti') or []
    except (OSError, ValueError, AttributeError):
        return set()
    return {x['flag'] for x in rows if isinstance(x, dict) and x.get('flag') and x.get('pochemu') and x.get('sovetnik')}


def fetch_flags(obj) -> list:
    """Включённые флаги докачки `*_FETCH` в теле группы/задании/аргументах: ключ словаря или строка `ИМЯ=значение` (значение не 0/пусто/false)."""
    found = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if isinstance(k, str) and FETCH_FLAG.fullmatch(k) and str(v).strip().lower() not in FETCH_OFF:
                    found.append(k)
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, str) and '_FETCH=' in x:                 # тела с картинками/кодом в base64 — без разбора регуляркой
            for m in re.finditer(r'(?<![A-Za-z0-9_])(' + FETCH_FLAG.pattern + r')=([^\s;&|"\']*)', x):
                if m.group(2).strip().lower() not in FETCH_OFF:
                    found.append(m.group(1))
    walk(obj)
    allowed = net_exception_flags() if found else set()
    return sorted({f for f in found if f not in allowed})


def group_fetch_refusal(body: dict, what: str = 'тело группы') -> str:
    """Тело группы Salad: env контейнера и короткие части команды (`env X_FETCH=1 python …`); исходник воркера в команде (общий набор) — не разбираем."""
    c = (body or {}).get('container') or {}
    return fetch_refusal({'env': c.get('environment_variables') or {}, 'command': [x for x in (c.get('command') or []) if isinstance(x, str) and len(x) < 2000]}, what)


def fetch_refusal(obj, what: str = 'тело группы') -> str:
    """'' — флагов докачки нет; иначе причина отказа ДО денег."""
    bad = fetch_flags(obj)
    if not bad:
        return ''
    return (f'{what}: флаг докачки на ноде {", ".join(bad)} — нода в сеть за весами/кодом не ходит (рецепт Р2, владелец TG 3914); '
            'исключение — только записью советника в запечатанном рецепте (isklyucheniya_seti), не брифом')


def registry_getter(host: str, repo: str, auth: dict | None) -> Callable[[str, dict], dict]:
    """Читатель манифестов реестра (бесплатно): токен по Basic из `registry_authentication` группы (для ghcr.io — /token), дальше Bearer."""
    basic = (auth or {}).get('basic') or {}
    state = {'tok': None}

    def token() -> str | None:
        if host != 'ghcr.io':
            return None
        hdr = {}
        if basic.get('username'):
            hdr['Authorization'] = 'Basic ' + base64.b64encode(f'{basic["username"]}:{basic["password"]}'.encode()).decode()
        return _get_json(f'https://ghcr.io/token?service=ghcr.io&scope=repository:{repo}:pull', hdr).get('token')

    def get(path: str, headers: dict) -> dict:
        if state['tok'] is None:
            state['tok'] = token() or ''
        h = dict(headers)
        if state['tok']:
            h['Authorization'] = f'Bearer {state["tok"]}'
        return _get_json(f'https://{host}{path}', h)
    return get


TOLKO_CLORE_LABEL = 'remlab.tolko_clore'      # образ только для Clore (k6-clore: веса качает скрипт драйвера Clore; исключение из Р2/Р3 советника — только для него)


def image_labels(get: Callable[[str, dict], dict], repo: str, manifest: dict) -> dict:
    """Метки образа из его config-блоба (тот же путь, что у метки рецепта)."""
    digest = (manifest.get('config') or {}).get('digest')
    config = get(f'/v2/{repo}/blobs/{digest}', {}) if digest else {}
    return (config.get('config') or {}).get('Labels') or {}


def tolko_clore_refusal(image: str = '', labels: dict | None = None) -> str:
    """'' — образ можно на Salad; иначе причина отказа ДО заказа группы: метка remlab.tolko_clore (образ digest-ный — тег в ссылке не виден) или `k6-clore` в ссылке (тегом)."""
    if str((labels or {}).get(TOLKO_CLORE_LABEL, '')).strip().lower() in ('1', 'true', 'yes') or 'k6-clore' in (image or ''):
        return (f'образ только для Clore (метка {TOLKO_CLORE_LABEL}=1): весов в нём нет, их качает скрипт драйвера Clore; на Salad такой образ не запускаем '
                '(ответ советника 310: исключение из Р2/Р3 только для Clore)')
    return ''


def check_image(image: str, auth: dict | None = None, max_gib: float = MAX_IMAGE_GIB, getter: Callable | None = None,
                recipe_mode: str | None = None, dlya: str = 'salad') -> tuple[bool, str, float | None]:
    """ДО /start: образ по digest, сжатый размер ≤ max_gib и метка рецепта. Возвращает (годится, пояснение, ГиБ). Не смогли прочитать манифест — НЕ годится (платное без проверки не запускаем).
    `dlya='salad'` (по умолчанию, все вызовы Salad): образ с меткой remlab.tolko_clore=1 — отказ; `dlya='clore'` — только драйвер Clore.
    Рецепт: `recipe_mode`, иначе `rules/salad-groups.json` → image_recipe.mode; 'warn' (и когда не задан) — только предупреждение в пояснении, любое другое значение — отказ."""
    try:
        host, repo, ref = split_image(image)
        get = getter or registry_getter(host, repo, auth)
        manifest = image_manifest(get, repo, ref)
        n = _manifest_size(manifest)
    except ImageRefused as exc:
        return False, str(exc), None
    except Exception as exc:  # noqa: BLE001
        return False, f'манифест образа не прочитан ({type(exc).__name__}: {str(exc)[:100]}) — без проверки размера не запускаю', None
    gib = n / 2 ** 30
    if gib > max_gib:
        return False, f'сжатый образ {gib:.1f} ГиБ больше {max_gib:.0f} ГиБ — Salad будет держать pending слишком долго; сперва вынести веса/слои', round(gib, 2)
    if dlya != 'clore':
        try:
            why_clore = tolko_clore_refusal(image, image_labels(get, repo, manifest))
        except Exception as exc:  # noqa: BLE001 — метку не прочитали: не знаем, чей это образ; платное без проверки не запускаем
            return False, f'метку {TOLKO_CLORE_LABEL} образа не прочитал ({type(exc).__name__}: {str(exc)[:100]}) — без неё не запускаю', round(gib, 2)
        if why_clore:
            return False, why_clore, round(gib, 2)
    good = f'образ по digest, сжатый {gib:.2f} ГиБ (≤ {max_gib:.0f})'
    hard, soft = recipe_problems(get, repo, manifest, gib)
    why = '; '.join(hard + soft)
    if not why:
        return True, f'{good}; метка рецепта совпала', round(gib, 2)
    if hard and not legacy_unlabeled(ref):                         # печати нет — платный запуск запрещён при любом mode (Z103/1)
        return False, f'рецепт образа: {why} — без печати рецепта платно не запускаю (Z103/1)', round(gib, 2)
    if hard:
        why += ' (старый образ из salad-groups.json → image_recipe.starye_bez_metki)'
    if (recipe_mode or salad_rules('image_recipe').get('mode') or 'warn') == 'warn':
        return True, f'{good}; ❗ ПРЕДУПРЕЖДЕНИЕ по рецепту образа: {why} (отказ пока выключен: salad-groups.json → image_recipe.mode)', round(gib, 2)
    return False, f'рецепт образа: {why}', round(gib, 2)


# ---------------------------------------------------------------- платное только под heavy-slot --prio 2
class SlotRefused(RuntimeError):
    pass


def require_slot(prio: int = SLOT_PRIO, env=None, proc_root: str = '/proc') -> None:
    """Платная проба идёт ТОЛЬКО под `heavy-slot --prio 2` (P-038; урок р.5 с `--no-slot`). heavy-slot кладёт в окружение ребёнка `HEAVY_SLOT_HELD=<pid>`; по
    pid читаем командную строку держателя и сверяем `--prio`. Нет слота, `HEAVY_SLOT_NOSLOT` или другой приоритет — SlotRefused (деньги не тратим)."""
    env = os.environ if env is None else env
    if env.get('HEAVY_SLOT_NOSLOT'):
        raise SlotRefused('heavy-slot запущен с --no-slot (мимо очереди) — платное так не запускаем')
    pid = (env.get('HEAVY_SLOT_HELD') or '').strip()
    if not pid.isdigit():
        raise SlotRefused('нет heavy-slot (HEAVY_SLOT_HELD пуст): запускать `heavy-slot.sh <метка> --prio 2 -- …`')
    try:
        cmd = open(f'{proc_root}/{pid}/cmdline', 'rb').read().split(b'\0')
    except OSError:
        raise SlotRefused(f'держатель слота pid {pid} не найден — окружение чужое')
    args = [c.decode('utf-8', 'replace') for c in cmd]
    got = None
    for i, c in enumerate(args):
        if c == '--prio' and i + 1 < len(args):
            got = args[i + 1]
        elif c.startswith('--prio='):
            got = c.split('=', 1)[1]
    if got is None or not got.isdigit() or int(got) != prio:
        raise SlotRefused(f'heavy-slot с приоритетом {got!r}, нужен --prio {prio}')
    if env is os.environ:                                                 # боевой вызов (тесты подставляют свой env — диск не трогают)
        disk_guard_require('платный запуск Salad/RunPod')
        pravila_dereva_require()


def pravila_dereva_require() -> None:
    """T-20261219-staryj-snimok (TG 8103): драйвер читает rules/*.json из СВОЕЙ копии git — копия, отставшая от main по правилам (порог недели, тарифы, сроки), запускает платное по старым
    числам. Отстала — SlotRefused до создания группы (деньги не тратим). Осознанно — SNIMOK_OTSTAVANIE=«TG N: причина». Срез кода для нод проверяет stage_trial.preflight."""
    ops = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ops'))
    if ops not in sys.path:
        sys.path.insert(0, ops)
    try:
        import snimok_pravila as SP
    except ImportError:
        return
    why = SP.otkaz_dereva(os.path.abspath(os.path.join(ops, '..', '..')))
    if why:
        raise SlotRefused(why)


def disk_guard_require(label: str) -> None:
    """T-20261123-35: места на `/` меньше порога (rules/dev-disk.json start_min_free_gb) — платное не стартует (23.11 09 упал на «No space left on device» уже после оплаты).
    ❗ в журнал и Telegram пишет сам `tools/ops/disk_guard.py`; здесь только отказ (SlotRefused — деньги не тратим). `DISK_GUARD=0` выключает осознанно."""
    import sys
    ops = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ops'))
    if ops not in sys.path:
        sys.path.insert(0, ops)
    try:
        import disk_guard as DG
    except ImportError:
        return
    ok, msg = DG.check(label)
    if not ok:
        raise SlotRefused(msg)


# ---------------------------------------------------------------- Salad API
def api_rules(rules: dict | None = None) -> dict:
    """Правила повтора: запасные в коде ← `rules/salad-groups.json` → api_retry ← явные `rules` вызывающего (у sg_salad свои)."""
    return {**DEFAULT_API_RULES, **salad_rules('api_retry'), **(rules or {})}


def bump(counters: dict | None, key: str, n: int = 1) -> None:
    if counters is not None:
        counters[key] = counters.get(key, 0) + n


def _api_call(MG, path: str, method: str, body):
    """Один запрос к API групп; обрыв/таймаут → (599, ...), а не исключение: драйвер не падает, решение — в api_retry."""
    try:
        return MG.api(path, method, body) if body is not None else MG.api(path, method)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return NO_ANSWER, {'detail': f'нет ответа: {type(e).__name__} {str(e)[:100]}'}


def _group_state(MG, name: str) -> tuple[bool, str | None]:
    """(группа видна по имени, её состояние)."""
    try:
        c, g = MG.api(f'/{name}')
    except (urllib.error.URLError, TimeoutError, OSError):
        return False, None
    return c == 200, (((g or {}).get('current_state') or {}).get('status') if c == 200 else None)


def _is_conflict(r: dict, code: int, resp) -> bool:
    return code in r['conflict_codes'] and r['conflict_type'] in json.dumps(resp, ensure_ascii=False)[:600]


NAME_TRIES = 3                          # занятое имя (name_conflict с первой попытки) → другое имя, не больше стольких раз подряд
_STAMP_TAIL = re.compile(r'^(\d{10}-)[0-9a-f]{4}(?=$|-)')        # форма суффикса, выданного `new_suffix` (можно с «-v<версия>» после): только такой меняем при name_conflict


def name_tail() -> str:
    """Случайный хвост имени группы (16 бит) — ЕДИНСТВЕННОЕ место, где он берётся: драйверы и пересчёты не заводят свои."""
    return secrets.token_hex(2)


_ISSUED: set[str] = set()               # выданные этим процессом суффиксы: в одну секунду два вызова не получат один и тот же хвост


def new_suffix() -> str:
    """Суффикс имени группы по умолчанию: секунда + случайный хвост (`ММДДччммсс-xxxx`). Два запуска в одну секунду не сталкиваются (05.12: суффикс был «минута» —
    опоздавший при name_conflict гасил чужую группу). Заданный руками `--suffix` не трогаем: по нему гасят (`--stop-only`) и подхватывают тёплую ноду."""
    stamp = time.strftime('%m%d%H%M%S', time.gmtime())
    while True:
        s = f'{stamp}-{name_tail()}'
        if s not in _ISSUED:
            _ISSUED.add(s)
            return s


def renamed_suffix(suffix: str) -> str | None:
    """Тот же суффикс с новым хвостом — «другое имя» после name_conflict. Меняем ТОЛЬКО суффикс, выданный `new_suffix` (форма `_STAMP_TAIL`). Заданный руками / детерминированный (`loop5`: `l5<прогон>s<нода>`,
    тёплая `w<нода>-…`, `--keep-warm`, `--suffix X`) → None: имя — ключ, по которому группу гасят снаружи (`stage_trial --stop-only --suffix …`) и подхватывают; переименованную никто не найдёт, она осталась бы платной сиротой."""
    if _STAMP_TAIL.match(suffix):
        return _STAMP_TAIL.sub(lambda m: m.group(1) + name_tail(), suffix, count=1)
    return None


def foreign_conflict(code: int, resp, tries: int, rules: dict | None = None) -> bool:
    """create вернул name_conflict с ПЕРВОЙ попытки (повторов своего POST не было): под этим именем стоит не наша группа — её не гасим, место в пределе и запись держателя не трогаем.
    После 504/повтора своего же POST тот же ответ значит «группа от первого вызова» — это наша сирота (её подхватывает/гасит api_retry и orphan_check)."""
    return (not tries) and _is_conflict(api_rules(rules), code, resp)


def foreign_holder(name: str, vzyavshiy: int | None = None) -> bool:
    """В реестре держателей этой машины под именем записан ДРУГОЙ живой процесс — группа не наша. Реестр недоступен/записи нет — False (решает правило первой попытки)."""
    try:
        m = _hr()
        rec = m.read(name) if m is not None else None
        return bool(rec) and rec.get('pid') not in (os.getpid(), vzyavshiy) and m.holder_state(rec) == 'alive'
    except Exception:  # noqa: BLE001 — реестр не должен ронять платный драйвер
        return False


def abandoned_holder(name: str) -> bool:
    """Группа `name` — НАША брошенная: в реестре держателей ЭТОЙ машины под этим именем есть запись, процесс-держатель мёртв (`holder_state` = dead: нет процесса или pid занят другим). Запись другой машины (`foreign`),
    живой держатель, записи нет — не наша / не знаем → False. Тёплая нода, оставленная намеренно (`warm_until` в будущем), — не брошенная. Держатель пишется после `/start`, поэтому у каждой платной своей группы запись есть."""
    try:
        m = _hr()
        rec = m.read(name) if m is not None else None
        if not rec or m.holder_state(rec) != 'dead':
            return False
        return not (rec.get('warm_until') and float(rec['warm_until']) > time.time())
    except Exception:  # noqa: BLE001 — реестр не должен ронять платный драйвер
        return False


def stop_abandoned(BR, name: str, say_fn=say, counters: dict | None = None) -> bool | None:
    """Имя занято группой, чей держатель по реестру мёртв (`abandoned_holder`) → это наша брошенная, платная: гасим с проверкой «0 нод» (`stop_and_verify`: стирает запись держателя и снимает место в пределе),
    счётчики `orphans_stopped` и `orphan_stop_verified`. Возвращает результат остановки; None — группа не наша брошенная (чужая / записи нет), ничего не делали."""
    if not abandoned_holder(name):
        return None
    say_fn(f'имя {name} занято, а держатель по реестру мёртв — это наша брошенная группа: гашу с проверкой (платная сирота), потом другое имя')
    bump(counters, 'orphans_stopped')
    v = stop_and_verify(BR, name)
    if counters is not None:
        counters['orphan_stop_verified'] = v
    return v


def api_retry(MG, path: str, method: str, body, name: str, say_fn=say, sleep=time.sleep, rules: dict | None = None, counters: dict | None = None):
    """Общий вход create/start группы Salad (`_api_retry` ниже) + АРЕНДА (рецепт Р11, otvet-309): группа создана (201) — тем же ходом аренда
    `~/remlab-logs/salad-arenda/<группа>.json` с пульсом раз в минуту (`holder_registry.write`). Через эту точку создают группу ВСЕ драйверы (kit_driver, trellis_trial,
    sg_salad, render_machine, bench_run, salad_recount), поэтому аренда — у каждого без своих правок; без аренды сторож групп (`tools/ops/salad_storozh_grupp.py`) группу гасит."""
    code, resp, n = _api_retry(MG, path, method, body, name, say_fn, sleep, rules, counters)
    if method == 'POST' and path == '' and code == 201 and not getattr(MG, 'svoy_predel', False):     # Clore (свои ворота) — не Salad, аренда не его
        image = ((body or {}).get('container') or {}).get('image') if isinstance(body, dict) else None
        holder_do('write', name, digest=image)
    elif method == 'POST' and path.endswith('/start') and code == 202 and not getattr(MG, 'svoy_predel', False):
        holder_do('write', name, zhdat_snova=True)   # новый /start (перезапуск тёплой, пересадка) — машину ждём заново от этого часа
    return code, resp, n


def _api_retry(MG, path: str, method: str, body, name: str, say_fn=say, sleep=time.sleep, rules: dict | None = None, counters: dict | None = None):
    """create/start группы Salad с повтором (T-20261123-03/1; правила — `rules/salad-groups.json` → api_retry). Возвращает (код, ответ, число_повторов); обрыв/таймаут → код 599.
      • 504 / нет ответа: Salad мог выполнить действие. НЕ повторяем вслепую: ищем группу по имени (GET, несколько проб — список отстаёт). Создание — группа есть → подхват (`adopted_after_504`), второй create не шлём;
        старт — состояние не «stopped» → уже стартовала. Не нашли — `timeout_retries` повтор (`retries_create`/`retries_start`). Повтор вернул name_conflict → снова ищем и подхватываем (группа от первого вызова).
      • 502/503: `retries` повтор(ов) через `pauses_s`; перед повтором — тот же поиск (`adopted_after_503`). 400/401/прочее — без повторов.
    Каждый повтор и подхват — строка в журнал (`say_fn`) и счётчик в `counters` (словарь итога)."""
    r = api_rules(rules)
    is_create = method == 'POST' and path == ''
    if is_create and isinstance(body, dict):                  # TG 5947: тело с тарифом выше low не уходит в Salad, кто бы его ни собрал
        bad = group_fetch_refusal(body, f'группа {name}')          # Z103/1: флаг докачки на ноде (*_FETCH) в env/команде — группу не создаём, кто бы её ни собрал
        if bad:
            say_fn(f'Salad: группу {name} не создаю — {bad}')
            return CEILING_REFUSED, {'ceiling_refused': True, 'detail': bad}, 0
        bad = tolko_clore_refusal((body.get('container') or {}).get('image') or '')       # образ k6-clore (весов нет) — только Clore
        if bad:
            say_fn(f'Salad: группу {name} не создаю — {bad}')
            return CEILING_REFUSED, {'ceiling_refused': True, 'detail': bad}, 0
        for t in (body.get('priority'), (body.get('container') or {}).get('priority')):
            bad = group_tier_forbidden(name, t) if t is not None else None
            if bad:
                say_fn(f'Salad: группу {name} не создаю — {bad}')
                return CEILING_REFUSED, {'ceiling_refused': True, 'detail': bad}, 0
    if is_create:                                             # Z99 к6 (21.12): переменная ≥ 120 000 байт — контейнер не запустит ни одной программы (E2BIG → Exited:255); и Salad, и Clore (CloreMG) — до денег
        bad = EP.otkaz_tela(body)
        if bad:
            say_fn(f'группу {name} не создаю — {bad}')
            return CEILING_REFUSED, {'ceiling_refused': True, 'env_predel': True, 'detail': bad}, 0
    if not (method == 'GET' or is_create or path.endswith(('/start', '/stop'))):                 # T-20261212-17 п.4: повтор только GET и /start|/stop; создание — с поиском по имени (выше);
        c0, r0 = _api_call(MG, path, method, body)                                               # прочий POST (задание) — один вызов, повтор вслепую = двойная генерация; задание шлёт `post_job`
        return c0, r0, 0
    if (is_create or (method == 'POST' and path.endswith('/start'))) and not getattr(MG, 'svoy_predel', False):   # T-20261124-58: предел живых машин Salad — перед КАЖДЫМ create/start,
        # под общим замком; площадка со своими воротами (`clore/clore_driver.CloreMG`) мест Salad не занимает и в них не упирается (владелец TG 5968)
        okc, why = ceiling_admit(MG, name, (int(body.get('replicas') or 1) if isinstance(body, dict) else 1) if is_create else None)
        say_fn(why)
        if not okc:
            return CEILING_REFUSED, {'ceiling_refused': True, 'detail': why}, 0
    what = path or 'создание'
    rk = 'retries_create' if is_create else 'retries_start'

    def found() -> tuple[bool, str | None]:
        ok_, st = _group_state(MG, name)
        return ok_ and (is_create or st not in (None, 'stopped')), st

    def lookup(pauses) -> tuple[bool, str | None]:
        for i, ps in enumerate(pauses):
            sleep(float(ps))
            hit, st = found()
            if hit:
                return True, st
            say_fn(f'{method} {what}: группы {name} по имени пока не видно (проба {i + 1}/{len(pauses)})')
        return False, None

    def adopt(key: str, code: int, st, n: int, resp):
        bump(counters, key)
        say_fn(f'{method} {what}: ответ {code}, но группа уже есть (состояние {st}) — подхватываю, второй запрос не шлю [{key}]')
        return (201 if is_create else 202), resp, n

    code, resp = _api_call(MG, path, method, body)
    n, left_status, left_timeout, after_timeout = 0, int(r['retries']), int(r['timeout_retries']), False
    while True:
        if code in r['timeout_codes']:
            after_timeout = True
            hit, st = lookup(r['lookup_pauses_s'])
            if hit:
                return adopt('adopted_after_504', code, st, n, resp)
            if left_timeout <= 0:
                break
            left_timeout -= 1
        elif code in r['status_codes']:
            if left_status <= 0:
                break
            left_status -= 1
            ps = r['pauses_s']
            sleep(float(ps[min(n, len(ps) - 1)]))
            hit, st = found()
            if hit:
                return adopt('adopted_after_503', code, st, n, resp)
        elif is_create and after_timeout and _is_conflict(r, code, resp):
            hit, st = lookup(r['lookup_pauses_s'])                       # name_conflict после «504»: группа от первого вызова, список просто отстаёт
            if hit:
                return adopt('adopted_after_504', code, st, n, resp)
            say_fn(f'{method} {what}: {code} {r["conflict_type"]}, а группы {name} не видно — не подхватываю (возможно, чужая/старая); решает вызывающий')
            break
        else:
            break
        n += 1
        bump(counters, rk)
        say_fn(f'{method} {what}: ответ {code} — повтор {n} (retries={r["retries"]}, timeout_retries={r["timeout_retries"]}) [{rk}]')
        code, resp = _api_call(MG, path, method, body)
    return code, resp, n


def orphan_check(MG, BR, name: str, say_fn=say, counters: dict | None = None, create_result: tuple | None = None) -> bool | None:
    """После НЕудачного create: группа могла всё же появиться (504, потерянный ответ). Видна → гасим с проверкой «0 нод» (ничьей машины без присмотра). Возвращает stop_verified или None, если группы нет
    (или её гасить нельзя). `create_result=(код, ответ, число_повторов)` — то, что вернул `api_retry`: name_conflict с первой попытки — группа ЧУЖАЯ, не гасим (`foreign_conflicts`);
    чужой живой держатель в реестре — тоже. Без `create_result` — прежнее поведение (оставлено для старых вызовов; новые обязаны передавать)."""
    if create_result is not None and (foreign_conflict(*create_result) or foreign_holder(name)):
        if foreign_conflict(*create_result) and not foreign_holder(name):
            v = stop_abandoned(BR, name, say_fn, counters)           # занято НАШЕЙ брошенной группой (держатель мёртв по реестру) — гасим; чужую / без записи — нет
            if v is not None:
                return v
        bump(counters, 'foreign_conflicts')
        say_fn(f'создание: имя {name} занято не нами (name_conflict с первой попытки / чужой держатель) — чужую группу не гашу, место в пределе не снимаю')
        return None
    hit, st = _group_state(MG, name)
    if not hit:
        return None
    say_fn(f'!! создание отказало, но группа {name} видна (состояние {st}) — после своего повтора/504 это наша сирота: гашу с проверкой, сирот не оставляю')
    bump(counters, 'orphans_stopped')
    return bool(BR.stop_and_verify(name))


def create_and_start(MG, BR, name: str, body: dict, say_fn=say, sleep=time.sleep, clock=time.time, wait_s: float = 2400, rules: dict | None = None, counters: dict | None = None, existing: bool = False, keep_conflict: bool = True) -> tuple[bool, float, str]:
    """Создать группу (201 + видна в списке), ЖДАТЬ образ бесплатно (состояние stopped), стартовать. `/start` раньше времени на большой образ — HTTP 400 (р.5 e022e305; образ 22 ГиБ ≈ 25 мин):
    повторяем до `wait_s`, пока не 202. Возвращает (ок, время /start, причина отказа). `counters` — словарь итога: retries_create/retries_start/adopted_after_504/orphans_stopped;
    отказ create с видимой группой → она гасится здесь (`orphans_stopped`, `orphan_stop_verified`).
    `keep_conflict` (по умолчанию ДА, T-20261205-26) — name_conflict с ПЕРВОЙ же попытки значит, что группа с этим именем не наша: не гасим её и не снимаем место в пределе, причина `name_conflict`
    (вызывающий берёт другое имя: `climb_tiers` / `renamed_suffix`). Имя уже держит другой живой процесс (реестр держателей) — то же, без POST. Своя сирота после 504/повтора — гасится, как раньше."""
    if existing:                                                   # тёплая группа (T-34): она уже создана, образ в кэше — без POST создания
        say_fn('группа уже создана — только старт', name)
    else:
        if keep_conflict and foreign_holder(name):
            bump(counters, 'foreign_conflicts')
            say_fn(f'имя {name} уже держит другой живой процесс (реестр держателей) — группу не создаю, чужую не трогаю')
            return False, 0.0, 'name_conflict'
        code, resp, tries = api_retry(MG, '', 'POST', body, name, say_fn, sleep, rules, counters)
        say_fn('POST создание', code, str(resp)[:200] if code >= 300 else 'ok')
        if keep_conflict and foreign_conflict(code, resp, tries, rules):
            if stop_abandoned(BR, name, say_fn, counters) is None:       # наша брошенная (держатель мёртв по реестру) погашена; иначе — чужая, не трогаем
                bump(counters, 'foreign_conflicts')
                say_fn(f'name_conflict с первой попытки: группа {name} не наша — не гашу, место в пределе не снимаю')
            return False, 0.0, 'name_conflict'
        if code == CEILING_REFUSED and isinstance(resp, dict) and resp.get('ceiling_refused'):
            return False, 0.0, f'salad_ceiling: {resp.get("detail")}'           # группы нет, машин нет, резерва нет (ворота его не записали)
        if code >= 300:
            ceiling_release(name)
            v = orphan_check(MG, BR, name, say_fn, counters, create_result=(code, resp, tries) if keep_conflict else None)
            if v is not None and counters is not None:
                counters['orphan_stop_verified'] = v
            return False, 0.0, f'create_http_{code}'
    t_wait = clock()
    seen = False
    last_note = t_wait
    failed_polls = 0                                               # `failed` — терминальное состояние (Salad сам завалил группу, w3 круга 2: «Service Unavailable» через 0 с, 0 экземпляров); ждать образ незачем
    while clock() - t_wait < wait_s:
        c, g = MG.api(f'/{name}')
        st = None
        if c == 200:
            seen = True
            _, st, _c = BR.group_state(name)
            if st == 'stopped':
                break
            failed_polls = failed_polls + 1 if st == 'failed' else 0
            if failed_polls >= 3:
                desc = str(((g or {}).get('current_state') or {}).get('description') or 'без описания')[:120]
                say_fn(f'группа {name} в состоянии failed ({failed_polls} опроса подряд): {desc} — ждать нечего, отказ (экземпляров нет, денег не потрачено)')
                return False, 0.0, f'group_failed: {desc}'
        if clock() - last_note >= 60:                              # b2k 21.11: 8 мин тишины, пока Salad готовит образ в кэше (группа pending, $0) — строка раз в минуту, лог живой (п.12 рецепта)
            last_note = clock()
            say_fn(f'ждём образ в кэше Salad (бесплатно): группа {st or "не видна"}, {clock() - t_wait:.0f} с от создания, предел {wait_s:.0f} с')
        sleep(5)
    else:
        return False, 0.0, 'create_wait_timeout' if seen else 'group_not_listed'
    t_start = clock()
    while True:
        code, resp, _ = api_retry(MG, f'/{name}/start', 'POST', None, name, say_fn, sleep, rules, counters)
        if code < 300:
            say_fn('start HTTP', code)
            holder_do('write', name)                               # урок 929: кто держит группу — pid, задача, время (читает tools/ops/salad_live.py)
            return True, t_start, ''
        if code == 400 and clock() - t_wait < wait_s:
            say_fn('start HTTP 400 — образ ещё готовится (бесплатно), жду 30 с')
            sleep(30)
            continue
        say_fn('start HTTP', code, str(resp)[:200])
        if code == CEILING_REFUSED and isinstance(resp, dict) and resp.get('ceiling_refused'):
            return False, t_start, f'start_http_{code}: {resp.get("detail")}'    # группа создана и ждёт в stopped ($0): вызывающий гасит её через stop_and_verify
        return False, t_start, f'start_http_{code}'


def stop_and_verify(BR, name: str) -> bool:
    """Остановить группу и убедиться, что нод 0 (урок 578: pending = кэш образа, /stop не нужен, но 0 нод проверяем всегда).
    Группа в `failed` (терминальное состояние Salad: /stop даёт HTTP 400, в «stopped» она не придёт — цикл ждал бы весь потолок, р.2 23.11 w3b) и нод в ней 0 → уже «остановлена»:
    возвращаем True сразу, без /stop и ожидания. Есть живые ноды или состояние не прочитано — прежний путь."""
    gs = getattr(BR, 'group_state', None)
    if gs is not None:
        try:
            _code, st, cnt = gs(name)
        except Exception:  # noqa: BLE001 — не прочитали: идём прежним путём (стоп + проверка)
            st, cnt = None, None
        if st == 'failed' and isinstance(cnt, dict) and not sum(int(cnt.get(k, 0) or 0) for k in ('allocating_count', 'creating_count', 'running_count', 'stopping_count')):
            say(f'группа {name}: failed (терминальное), нод 0 — стоп не нужен')
            holder_do('clear', name)
            ceiling_release(name)
            return True
    ok = bool(BR.stop_and_verify(name))
    if ok:
        holder_do('clear', name)                                   # «0 нод» подтверждено — держателя больше нет
        ceiling_release(name)                                      # и место под группу в пределе освобождено
    return ok


def ladder_variants(BR, name: str) -> tuple[list, list]:
    """Группы той же пробы на ступенях выше (`<имя>m`, `<имя>h`, их создаёт лестница): → (есть в Salad, не прочитаны). 404 — такой группы нет."""
    found, unknown = [], []
    gs = getattr(BR, 'group_state', None)
    if gs is None:
        return found, unknown
    for suf in TIER_SUFFIX.values():
        try:
            code = gs(name + suf)[0]
        except Exception:  # noqa: BLE001 — не прочитали: не «нет группы», а «не знаю»
            code = None
        if code == 200:
            found.append(name + suf)
        elif code != 404:
            unknown.append(name + suf)
    return found, unknown


def stop_ladder(BR, name: str, reuse: str | None = None) -> bool:
    """`--stop-only` всех драйверов: гасим ТОЛЬКО своё (урок 1361). `name` — имя, под которым прогон создал бы группу; `reuse` — значение `--reuse`.
    Своё — это группа `name` (со ступенями выше) или готовые группы, взятые этим прогоном под замок (`group_reuse.vzyatye`). Названную в `--reuse` группу, которую
    этот прогон не брал (занята другим, отказ, не дошёл до неё), не трогаем: гасить нечего → True."""
    import group_reuse as GR
    vzyal = GR.vzyatye(name)
    if reuse and reuse != 'auto' and reuse not in vzyal:
        say(f'группу {reuse} этот прогон не брал (занята другим, отказ или до неё не дошёл) — не гашу')
    ok = True
    for g in vzyal or ([] if reuse else [name]):
        if g in vzyal and foreign_holder(g, GR.kto_vzyal(g)):   # метка нового взявшего могла не записаться; свой ещё живой драйвер (гашение «не поднялась за 30 мин») — не чужой
            say(f'группу {g} сейчас держит другой живой драйвер — не гашу')
            continue
        ok = _stop_s_lestnicej(BR, g) and ok
    return ok


def _stop_s_lestnicej(BR, name: str) -> bool:
    """Гасим группу И её ступени выше. Драйвер, убитый внешним таймаутом после подъёма тарифа, сам их не погасит, а вызывающий знает только исходное имя (T-20261205-19).
    True — все существующие погашены с проверкой «0 нод»; непрочитанная ступень — False (гасить вручную)."""
    ok = stop_and_verify(BR, name)
    found, unknown = ladder_variants(BR, name)
    for v in found:
        say(f'группа ступени выше {v}: гашу вместе с {name}')
        ok = stop_and_verify(BR, v) and ok
    for v in unknown:
        say(f'!! группа {v}: состояние не прочитано — проверь вручную')
    return ok and not unknown


ZADANIE_EVERY_S = 30.0
_last_zadanie = [0.0]


def mark_zadanie(path: str, now: float | None = None) -> bool:
    """Р11: обращение к ноде с заданием (всё, кроме /health) — отметка `zadanie_at` в аренде групп этого процесса, не чаще раза в 30 с.
    По ней сторож групп видит простой «машина работает, а заданий нет дольше idle_min». Опрос /health простоем не считается заданием."""
    if str(path).startswith('/health'):
        return False
    t = time.time() if now is None else now
    if t - _last_zadanie[0] < ZADANIE_EVERY_S:
        return False
    _last_zadanie[0] = t
    holder_do('zadanie')
    return True


class Gateway:
    """HTTP к ноде через шлюз группы (`https://<dns>`) с ключом Salad; без падения на сетевых сбоях (код -1)."""

    def __init__(self, base: str, key: str):
        self.base, self.key = base.rstrip('/'), key

    def call(self, method: str, path: str, body: dict | None = None, timeout: int = 60, raw: bool = False):
        data = json.dumps(body).encode() if body is not None else None
        h = {'Salad-Api-Key': self.key, 'User-Agent': UA}
        if data is not None:
            h['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        mark_zadanie(path)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                b = r.read()
                return r.status, (b if raw else (json.loads(b) if b else {}))
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b'{}')
            except ValueError:
                return e.code, {}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            return -1, {}


def salad_rules(key: str) -> dict:
    """Раздел `key` из `rules/salad-groups.json` (числа сторожей — в правилах, не в коде); нет файла/раздела — пустой словарь, действуют умолчания в коде."""
    try:
        return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'salad-groups.json'), encoding='utf-8')).get(key) or {}
    except (OSError, ValueError):
        return {}


def gateway_post_rules() -> dict:
    """Правила POST задания к шлюзу Salad: `gateway_post` {base_s, per_mb_s, max_s, retry_http}."""
    return salad_rules('gateway_post')


# ---------------------------------------------------------------- профиль ресурсов по типу работы (T-186/1; владелец TG 1456/1457/1470)
class ProfileRefused(RuntimeError):
    """Группу Salad создаём ТОЛЬКО по профилю типа работы (`rules/salad-resources.json`). Нет профиля, свои числа мимо него, запрещённый тариф, карта вне профиля → отказ ДО создания группы (код 3)."""


PROFILE_REQUIRED = ('card', 'cpu', 'memory_mb', 'storage_gb', 'shm_mb', 'tier', 'expect', 'basis')


def resources_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'salad-resources.json')


def ladder_rules(path: str | None = None) -> tuple[list, float, float]:
    """Тарифная лестница — ОДНО место: `tier_ladder`, `tier_wait_min`, `tier_top_wait_min` в `rules/salad-resources.json` (T-20261205-19, владелец 05.12 TG 5372).
    → (ступени снизу вверх, минут ждать машину на ступени, минут ждать ещё, когда подняться уже некуда/нельзя; 0 — без предела).
    `batch` ступенью не бывает. Нет файла/списка — пустая лестница = отказ всем тарифам (в коде тарифов нет)."""
    try:
        d = json.load(open(path or resources_path(), encoding='utf-8'))
        v = d.get('tier_ladder')
        wait = float(d.get('tier_wait_min', 30) or 0)
        top = float(d.get('tier_top_wait_min', 240) or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return [], 0.0, 0.0
    return ([str(x) for x in v if str(x) != 'batch'] if isinstance(v, list) else []), wait, top


def allowed_tiers(path: str | None = None) -> list:
    """Разрешённые тарифы Salad = ступени лестницы (`ladder_rules`)."""
    return ladder_rules(path)[0]


def tier_forbidden(tier, path: str | None = None) -> str | None:
    """Единственная проверка «такой тариф вообще можно» перед созданием/стартом группы Salad: тариф вне лестницы → строка отказа, иначе None."""
    ok = allowed_tiers(path)
    if tier in ok:
        return None
    return (f'тариф «{tier}» запрещён (владелец TG 5947: повышение не работает; нет машин — другой поставщик), '
            f'только {", ".join(ok) or "— список tier_ladder в rules/salad-resources.json пуст"}')


def groups_rules_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'salad-groups.json')


def group_tier_forbidden(name: str, tier) -> str | None:
    """`tier_forbidden` для конкретной группы. Одно исключение — текущая группа машины рендера «Сделать фото» на тарифе из своего блока
    `render_machine` (`rules/salad-groups.json`): живая служба покупателей, её тариф меняется только словом владельца (владелец 13.12 TG 5977)."""
    bad = tier_forbidden(tier)
    if not bad:
        return None
    try:
        rm = json.load(open(groups_rules_path(), encoding='utf-8')).get('render_machine') or {}
    except (OSError, ValueError, AttributeError):
        return bad
    own = bool(name) and name == rm.get('group') and str(tier).lower() == str(rm.get('tier') or '').lower()
    return None if own else bad


def tier_arg(value: str) -> str:
    """`type=` для `--tier` всех драйверов: тариф вне разрешённых → отказ разбора аргументов с причиной."""
    bad = tier_forbidden(value)
    if bad:
        raise argparse.ArgumentTypeError(bad)
    return value


def ladder_wait_max_min(path: str | None = None) -> float:
    """Сколько всего минут лестница может ждать машину: по `tier_wait_min` на каждой ступени и ещё `tier_top_wait_min` там, откуда выше не подняться; 0 — без предела."""
    ladder, wait_min, top_min = ladder_rules(path)
    return len(ladder) * wait_min + top_min if ladder and top_min > 0 else 0.0


def next_tier(tier: str, path: str | None = None) -> str | None:
    """Ступень выше `tier`; верх лестницы или тариф не из неё — None."""
    ladder = allowed_tiers(path)
    i = ladder.index(tier) if tier in ladder else len(ladder)
    return ladder[i + 1] if i + 1 < len(ladder) else None


def load_profiles(path: str | None = None) -> dict:
    try:
        return json.load(open(path or resources_path(), encoding='utf-8')).get('profiles') or {}
    except (OSError, ValueError):
        return {}


def profile_problems(prof: dict) -> list[str]:
    """Чем строка профиля негодна (пусто — годна): все поля на месте, `tier` — нижняя ступень лестницы (выше поднимает только сама лестница), `basis` честный (measured — дата и лог)."""
    out = [f'нет поля «{k}»' for k in PROFILE_REQUIRED if k not in prof]
    start = allowed_tiers()[:1]
    if 'tier' in prof and [prof['tier']] != start:
        out.append(f'tier={prof["tier"]!r}: старт только с нижней ступени лестницы ({"".join(start) or "лестница пуста"}); выше поднимает только tier_ladder при «нет машин»')
    if prof.get('basis') not in ('measured', 'estimate'):
        out.append('basis: measured или estimate')
    elif prof['basis'] == 'measured':
        m = prof.get('measured') or {}
        if not (m.get('date') and m.get('log')):
            out.append('basis=measured без measured.date и measured.log (откуда числа)')
    elif not prof.get('basis_note'):
        out.append('basis=estimate без basis_note (что именно не мерили)')
    mv = prof.get('min_vram_gb')                           # порог видеопамяти (покраска ≥32, Z116): число > 0, а карты профиля по именам уже не меньше — иначе правила спорят сами с собой
    if mv is not None:
        if isinstance(mv, bool) or not isinstance(mv, (int, float)) or mv <= 0:
            out.append('min_vram_gb: положительное число ГБ')
        else:
            for c in filter(None, [prof.get('card'), *(prof.get('card_fallbacks') or [])]):
                if (gpu_vram_gb(c) or 0) < mv:
                    out.append(f'min_vram_gb {mv}: карта «{c}» профиля — {gpu_vram_gb(c)} ГБ (нет «(N GB)» в имени или меньше порога)')
    only = prof.get('cards_only')                          # образ собран не под все карты: запасные — только из этого списка
    if only is not None and not set(filter(None, [prof.get('card'), *(prof.get('card_fallbacks') or [])])) <= set(only):
        out.append(f'cards_only {only}: card и card_fallbacks — только из этого списка (под остальные образ не собран)')
    rule = prof.get('card_rule')
    if rule is not None:                                     # правило выбора карты (T-186/1): малая карта для лёгких, большая — для тяжёлых и тех, что упали по памяти
        cards = [prof.get('card'), *(prof.get('card_fallbacks') or [])]
        if rule.get('small') not in cards or not rule.get('large') or any(c not in cards for c in rule['large']):
            out.append('card_rule: small и large — только карты из card/card_fallbacks профиля, large не пуст')
        if prof.get('gruppa_vse_karty'):                     # все карты сразу — малая карта не выбирается, повтор «на большой» терял бы смысл
            out.append('gruppa_vse_karty вместе с card_rule нельзя: группа с малой и большой картой сразу ломает выбор карты по памяти')
    return out


def resource_profile(work_type: str, path: str | None = None) -> dict:
    """Строка профиля типа работы; нет типа/строки/поля — `ProfileRefused` с понятным текстом."""
    if not work_type:
        raise ProfileRefused('не указан тип работы (`work_type`): группу Salad создаём только по профилю `rules/salad-resources.json`')
    prof = load_profiles(path).get(work_type)
    if not isinstance(prof, dict):
        raise ProfileRefused(f'нет профиля «{work_type}» в rules/salad-resources.json — добавь строку (карта, vCPU, RAM, диск, shm, тариф, basis) и только потом создавай группу')
    bad = profile_problems(prof)
    if bad:
        raise ProfileRefused(f'профиль «{work_type}» негоден: ' + '; '.join(bad))
    return prof


def profile_resources(prof: dict, variant: str = '') -> dict:
    """`resources` тела группы — ТОЛЬКО из профиля (вариант `variants.<имя>` перекрывает отдельные поля, например диск диагностики)."""
    v = {**prof, **((prof.get('variants') or {}).get(variant) or {})} if variant else prof
    return {'cpu': int(v['cpu']), 'memory': int(v['memory_mb']), 'storage_amount': int(v['storage_gb']) * 2 ** 30, 'shm_size': int(v['shm_mb'])}


def tier_refusal(prof: dict, tier: str) -> str | None:
    bad = tier_forbidden(tier)
    if bad:
        return bad
    if tier != prof['tier'] and tier not in _GRANTED:
        return f'тариф «{tier}» вне профиля: старт только на {prof["tier"]}; выше — только лестницей tier_ladder при «нет машин»'
    return None


# ---------------------------------------------------------------- тарифная лестница: нет машин → ступень выше (T-20261205-19, владелец 05.12 TG 5372)
_GRANTED: set = set()                     # ступени выше стартовой, открытые лестницей этому процессу; прямым выбором тарифа выше старта не пройти
DIRECTOR_MARK = '!! ДИРЕКТОРУ:'            # строка журнала пробы, которую вызывающий (loop5) повторяет в свой вывод
TIER_SUFFIX = {'medium': 'm', 'high': 'h'}          # группа на другой ступени — другая группа (тариф у созданной не меняется): суффикс имени


def tier_suffix(base: str, tier: str) -> str:
    return f'{base}{TIER_SUFFIX.get(tier, "-" + tier)}'


def grant_tier(tier: str) -> None:
    _GRANTED.add(tier)


def revoke_tiers() -> None:
    _GRANTED.clear()


class TierLadder:
    """Ожидание машины на ОДНОЙ ступени (одна группа). Само ничего не гасит и не создаёт: `step(t, ins, run_since)` → True, когда пора погасить группу и поднять тариф на `self.to`.
    «Нет машин» — у группы нет ни одного экземпляра (или только `allocating`); экземпляр качает образ/создаётся — машина есть, тариф ни при чём (докачку судят PullGuard и сторож running_min).
    Машина хоть раз вышла в running — лестница выключается до конца группы (задания уже идут, пересоздавать нечего). `holding` — машины нет и сторож «нода не выдана» гасить не должен: ждём мы.
    `check(тариф)` → (цена, причина отказа или ''): потолок денег пробы по фактической цене новой ступени и ворота предела. Отказ или верх лестницы — строка в журнал, ждём ещё столько же.
    Не вечно: подняться некуда/нельзя и машин нет уже `tier_wait_min` + `tier_top_wait_min` → `give_up` (драйвер гасит группу, stopped_by no_machine) — иначе драйвер срежет внешний таймаут, а группа останется без присмотра."""

    def __init__(self, tier: str, price: float, t0: float, check: Callable[[str], tuple], say_fn=say, path: str | None = None, name: str = ''):
        ladder, wait_min, top_min = ladder_rules(path)
        self.tier, self.price, self.check, self.say = tier, price, check, say_fn
        self.name, self.top, self.told = name, (ladder[-1] if ladder else None), False
        self.top_wait_min = wait_min + top_min if top_min > 0 else 0.0
        self.to, self.to_price = next_tier(tier, path), None
        self.wait_s = wait_min * 60.0
        self.one = len(ladder) == 1                       # ступень одна (TG 5947): не поднимаем, но предел ожидания машины действует
        self.off = tier not in ladder or self.wait_s <= 0
        self.since: float | None = t0
        self.holding, self.give_up = False, False
        self.waited_min = 0.0
        self.limit_min = wait_min + top_min if top_min > 0 else 0.0

    def step(self, t: float, ins: list, run_since: float | None) -> bool:
        if self.off or run_since is not None or any(i.get('state') == 'running' for i in ins or []):
            self.off, self.holding = True, False
            return False
        if any(i.get('state') != 'allocating' for i in ins or []):
            self.since, self.holding = None, False
            return False
        if self.since is None:
            self.since = t
        self.holding = True
        if t - self.since < self.wait_s:
            return False
        self.waited_min += (t - self.since) / 60.0
        self.since = t
        head_ = f'Salad: на {self.tier} нет машин {self.waited_min:.0f} мин'
        why = 'выше ступени нет'
        if self.one:
            why = 'тариф не поднимаем (TG 5947)'
            self._tell_director(f'на {self.tier}, тариф не поднимаем (TG 5947) — нужен другой поставщик')
        if self.to is not None:
            price, refusal = self.check(self.to)
            if not refusal:
                self.to_price = price
                self.say(f'{head_} → {self.to}, цена {self.price} → {price} долл./ч')
                if self.to == self.top:
                    self._tell_director(f'вышли на верхнюю ступень {self.to} ({price} долл./ч)')
                return True
            why = f'на {self.to} не поднимаюсь — {refusal}'
            self._tell_director(f'выше {self.tier} не поднимаюсь — {refusal}')
        if self.limit_min and self.waited_min >= self.limit_min:
            self.give_up, self.holding = True, False
            self.say(f'{head_}, {why} — ждать дальше незачем (предел {self.limit_min:.0f} мин, tier_top_wait_min), гашу')
            return False
        self.say(f'{head_}, {why} — жду дальше на {self.tier}')
        return False

    def _tell_director(self, what: str) -> None:
        """Одна строка директору за пробу (советник 249): дальше ждать можно часами, и это не должно пройти молча. Канал — тот же, что у прочих бед драйвера: строка «!!» в журнале."""
        if self.told:
            return
        self.told = True
        limit = f'жду там до {self.top_wait_min:.0f} мин, потом гашу' if self.top_wait_min else 'жду без предела'
        self.say(f'{DIRECTOR_MARK} Salad{" " + self.name if self.name else ""} — нет машин: {what}; {limit}. Задания стоят — решить, ждать или снять')


def tier_climb_check(MG, card: str, prof: dict, old_name: str, new_name: Callable[[str], str], caps: list) -> Callable[[str], tuple]:
    """Можно ли подняться: тариф разрешён, у карты есть живая цена, одно задание по этой цене укладывается в потолок (меньший из `caps`), ворота предела пускают новую группу ВМЕСТО старой (без записи резерва)."""
    def check(tier: str) -> tuple:
        bad = tier_forbidden(tier)
        if bad:
            return None, bad
        _cls, price = gpu_class(MG, card, tier, **_vram_kw(prof))
        if price is None:
            return None, f'цены карты «{card}» на {tier} нет'
        limits = [float(c) for c in caps if c]
        need = cost_usd(float((prof.get('expect') or {}).get('job_s') or 0), price)
        if limits and need >= min(limits):
            return price, f'потолок: одно задание на {tier} ≈{need:.3f} долл. ≥ потолка {min(limits)} долл.'
        ok, why = ceiling_admit(MG, new_name(tier), 1, replacing=old_name, dry=True)
        return price, '' if ok else f'ворота предела: {why}'
    return check


def card_refusal(prof: dict, card: str) -> str | None:
    cards = [prof['card'], *(prof.get('card_fallbacks') or [])]
    return None if card in cards else f'карта «{card}» вне профиля (разрешены: {", ".join(cards)})'


def zapasnye_v_gruppu(prof: dict, card: str) -> list[str]:
    """Классы, которые группа просит ВМЕСТЕ с основной картой (Salad даёт любую машину из списка): только при `gruppa_vse_karty` профиля и только когда группа идёт
    на основной карте профиля — названная руками другая карта остаётся одна. Без флага — пусто, как прежде (запасные идут лишь в повтор по памяти, `retry_card`).
    T-20261220-salad-noch (владелец TG 3698): 5090 на low часами не выдаётся, 5090 D и PRO 5000 — то же поколение и не меньше памяти."""
    if not prof.get('gruppa_vse_karty') or card != prof.get('card'):
        return []
    return [c for c in (prof.get('card_fallbacks') or []) if c and c != card]


OOM_MARKERS = ('out of memory', 'cudacachingallocator', 'handles_.at', 'cublas_status_alloc_failed', 'cuda error: out of memory')


def is_oom_error(err) -> bool:
    """Задание упало из-за памяти КАРТЫ (а не из-за входа/кода): «CUDA out of memory» или сбой аллокатора CUDA (`INTERNAL ASSERT … CUDACachingAllocator`, замер T-186/1: так падали тяжёлые на 16 ГБ)."""
    t = str(err or '').lower()
    return any(m in t for m in OOM_MARKERS)


def retry_card(prof: dict, card: str) -> str | None:
    """Карта для ОДНОГО повтора задания, упавшего по памяти: у профиля есть `card_rule`, задание шло на его малой карте → первая из `large`; иначе None (повтор не нужен — карта уже большая или правила нет)."""
    rule = prof.get('card_rule') or {}
    large = rule.get('large') or []
    return large[0] if card == rule.get('small') and large and card not in large else None


def body_refusal(prof: dict, body: dict, variant: str = '') -> str | None:
    """Готовое тело группы сверяем с профилем: драйвер, собравший тело мимо `group_body(work_type=…)`, ловится здесь, до создания группы."""
    c = (body or {}).get('container') or {}
    got = {k: (c.get('resources') or {}).get(k) for k in ('cpu', 'memory', 'storage_amount', 'shm_size')}
    want = profile_resources(prof, variant)
    if got != want:
        return f'ресурсы тела группы {got} не равны профилю {want} — числа только из rules/salad-resources.json'
    for k in (c.get('priority'), (body or {}).get('priority')):
        bad = tier_refusal(prof, k)
        if bad:
            return bad
    return None


def basis_text(prof: dict) -> str:
    if prof.get('basis') == 'measured':
        m = prof.get('measured') or {}
        return f'замер {m.get("date")}, {m.get("log")}'
    return 'по оценке'


def post_timeout_s(body_chars: int, override: int = 0, rules: dict | None = None) -> int:
    """Таймаут POST задания по размеру тела: base_s + per_mb_s × МБ (base64), не больше max_s — из `gateway_post` (T-178 22.11: шлюз Salad отвечает 76–90+ с на холодной ноде,
    зашитые 90/120 с срывали первое задание). `override` > 0 — явное значение; нет правила — 90 + 30/МБ, ≤ 300."""
    if override and override > 0:
        return int(override)
    g = gateway_post_rules() if rules is None else rules
    base, per_mb, top = float(g.get('base_s', 90)), float(g.get('per_mb_s', 30)), float(g.get('max_s', 300))
    return int(min(top, base + per_mb * body_chars / 2 ** 20))


GATEWAY_CODES = frozenset({502, 503, 504, 520, 521, 522, 523, 524})       # ответы ШЛЮЗА (HTML-страница), не воркера: 524 — шлюз не дождался ответа на крупное тело (T-220/1 23.11, POST 36 МБ)
GATEWAY_WAIT_DEFAULT ={'codes': [502, 503], 'pauses_s': [10, 20, 30, 60, 60], 'health_path': '/health'}      # запасные; живые — rules/salad-groups.json → gateway_post.gateway_wait


def post_job(gw, path: str, body: dict, check_path: str, override: int = 0, say_fn=say, rules: dict | None = None, sleep=time.sleep, counters: dict | None = None) -> tuple[int, dict, dict | None]:
    """ОДИН общий вход «отправить задание» для обоих драйверов (trellis_trial, salad_trial): POST с таймаутом по размеру тела. Нет ответа (код -1) или ошибка ШЛЮЗА
    (код из `gateway_post.retry_http`, по умолчанию 502/503/504 — HTML-страница шлюза, T-178 22.11) — это НЕ отказ воркера: спросить его `GET check_path` (его запись о задании).
    200 → задание принято (вернём 202); иначе вернём исходный код, а повтор — решает вызывающий (один раз, в конец очереди той же ноды; второй раз → «не принято» с кодом в причине).
    502/503 шлюза («шлюз ещё не принял ноду», T-20261123-04/1; `gateway_post.gateway_wait`): НЕ отказ задания — пауза → /health ноды → повтор POST (job_id идемпотентен), всего в пределах `pauses_s`;
    принял воркер (`check_path` 200 или повтор → 202/409) — задание принято. Исчерпали и /health 200 → в сведениях `reason='gateway_503'` (отказ ЭТОГО задания, не пробы). 504 и −1 сюда не входят (шлюз мог принять) — только вопрос воркеру.
    Возвращает (код, ответ, сведения или None); сведения (`job_id`, `code`, `timeout_s`, `worker_saw_job`, `retries_post`, `reason`) — для сводки; `worker_saw_job` False = повторять можно.
    Повторы POST — счётчик `retries_post` в `counters` (или в `gw.counters`, куда драйвер кладёт словарь итога)."""
    g = gateway_post_rules() if rules is None else rules
    retry_http = {int(x) for x in g.get('retry_http', [502, 503, 504])} | {-1}
    wait = {**GATEWAY_WAIT_DEFAULT, **(g.get('gateway_wait') or {})}
    counters = counters if counters is not None else getattr(gw, 'counters', None)
    bad = fetch_refusal(body, f'задание {body.get("job_id")}')        # Z103/1: флаг докачки в задании — не шлём
    if bad:
        say_fn(bad)
        return 400, {'error': bad, 'fetch_refused': True}, None
    to = post_timeout_s(sum(len(v) for v in body.values() if isinstance(v, str)), override, g)
    c, r = gw.call('POST', path, body, timeout=to)
    if c not in retry_http:
        return c, r, None
    jid = body.get('job_id')
    cj, _ = gw.call('GET', check_path, timeout=30)
    info = {'job_id': jid, 'code': c, 'timeout_s': to, 'worker_saw_job': cj == 200, 'retries_post': 0}
    if cj == 200:
        say_fn('задание', jid, f'→ POST: нет ответа/код {c} (таймаут {to} с), но воркер задание принял ({check_path} 200) — продолжаю')
        return 202, {}, info
    if c in {int(x) for x in wait['codes']}:
        c1 = c
        for i, pause in enumerate(wait['pauses_s']):
            sleep(float(pause))
            ch, _ = gw.call('GET', wait['health_path'], timeout=20)
            if ch != 200:
                say_fn('задание', jid, f'→ шлюз {c1}: пауза {pause} с, /health ноды {ch} — жду ({i + 1}/{len(wait["pauses_s"])})')
                continue
            cj, _ = gw.call('GET', check_path, timeout=30)
            if cj == 200:
                info['worker_saw_job'] = True
                say_fn('задание', jid, f'→ шлюз {c1}, но воркер задание принял ({check_path} 200) — продолжаю')
                return 202, {}, info
            info['retries_post'] += 1
            bump(counters, 'retries_post')
            say_fn('задание', jid, f'→ шлюз {c1}: /health 200, повтор POST {info["retries_post"]} после паузы {pause} с [retries_post]')
            c, r = gw.call('POST', path, body, timeout=to)
            info['code'] = c
            if c in (202, 409):                                                  # 409 — воркер уже держит этот job_id (первый POST дошёл): принято
                info['worker_saw_job'] = True
                return 202, r, info
            if c not in {int(x) for x in wait['codes']}:
                break
        else:
            ch, _ = gw.call('GET', wait['health_path'], timeout=20)
            info['gateway_health'] = ch
            if ch == 200:
                info['reason'] = 'gateway_503'
                say_fn('задание', jid, f'→ шлюз {c}: {len(wait["pauses_s"])} пауз исчерпано, /health 200 — отказ задания (gateway_503), проба идёт дальше')
                return c, r, info
    say_fn('задание', jid, f'→ POST: нет ответа/код {c} (таймаут {to} с), воркер задание не видит')
    return c, r, info


def head(url: str, token: str = '') -> int:
    h = {'User-Agent': UA}
    if token:
        h['Authorization'] = f'Bearer {token}'
    req = urllib.request.Request(url, method='HEAD', headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, TimeoutError, OSError):
        return -1


STARTUP_PERIOD_S = 10   # рецепт Hunyuan/TRELLIS.2 fast (урок 802): период стартовой пробы 10 с, не 60 — «контейнер запущен» виден за секунды (прогрев 1323 → 195 с). /health отвечает 200, пока процесс жив, поэтому частая проба не перезапускает прогрев


def probes(port: int, path: str = '/health') -> tuple[dict, dict]:
    """Пробы готовности и старта на `/health` (200, пока процесс жив; в теле — фаза и ход докачки). API Salad: failure_threshold ≤ 20 (иначе HTTP 400, урок 724)."""
    http = {'path': path, 'port': port, 'scheme': 'http', 'headers': []}
    return ({'http': http, 'initial_delay_seconds': 30, 'period_seconds': 10, 'timeout_seconds': 5, 'success_threshold': 1, 'failure_threshold': 3},
            {'http': http, 'initial_delay_seconds': 10, 'period_seconds': STARTUP_PERIOD_S, 'timeout_seconds': 5, 'success_threshold': 1, 'failure_threshold': 20})


def group_body(name: str, image: str, tier: str, class_id: str, port: int, env: dict, auth: dict, command: list | None = None, *, work_type: str = '', variant: str = '',
               card: str | None = None, resources: dict | None = None) -> dict:
    """Тело временной группы пробы: 1 нода, без автостарта и перезапуска, шлюз с ключом, пробы на /health. Ресурсы — ТОЛЬКО из профиля типа работы (`work_type`,
    `rules/salad-resources.json`): свои `resources` → `ProfileRefused`, как и нет профиля, тариф не из `tier_ladder` или выше нижней ступени без лестницы, карта вне профиля."""
    if resources is not None:
        raise ProfileRefused('ресурсы группы нельзя передавать мимо профиля: правь строку типа работы в rules/salad-resources.json')
    prof = resource_profile(work_type)
    bad = tier_refusal(prof, tier) or (card_refusal(prof, card) if card else None)
    if bad:
        raise ProfileRefused(bad)
    readiness, startup = probes(port)
    container = {'image': image, **({'command': command} if command else {}),
                 'resources': {**profile_resources(prof, variant), 'gpu_classes': [class_id]}, 'priority': tier, 'environment_variables': env, 'image_caching': True,
                 'registry_authentication': auth}
    return {'name': name, 'display_name': name, 'container': container, 'autostart_policy': False, 'restart_policy': 'never', 'replicas': 1, 'priority': tier,
            'country_codes': [],
            'networking': {'protocol': 'http', 'port': port, 'auth': True, 'load_balancer': 'round_robin', 'single_connection_limit': False,
                           'client_request_timeout': 100000, 'server_response_timeout': 100000},
            'readiness_probe': readiness, 'startup_probe': startup}


def safe_print(body: dict, z_keys: tuple = ()) -> None:
    """Тело группы в печать без секретов (TOKEN/KEY/SECRET/PASS) и без кода воркера (только длина)."""
    b = json.loads(json.dumps(body))
    b['container'].pop('registry_authentication', None)
    env = b['container'].get('environment_variables', {})
    for k in list(env):
        if k in z_keys or EP.eto_kod(k):
            env[k] = f'<код воркера, {len(env[k])} знаков>'
        elif any(s in k for s in ('TOKEN', 'KEY', 'SECRET', 'PASS')):
            env[k] = '<скрыто>'
    print(json.dumps(b, ensure_ascii=False, indent=1))


# ---------------------------------------------------------------- докачка весов
def weights_slow(hist: list, window_s: float, min_gb_min: float) -> float | None:
    """Скорость докачки весов за последние window_s секунд, если она ниже min_gb_min ГБ/мин (иначе None). hist — [(время_с, ГБ)] по возрастанию; нужна выборка, покрывающая всё окно."""
    if len(hist) < 2:
        return None
    t1, g1 = hist[-1]
    old = [(t, g) for t, g in hist if t <= t1 - window_s]
    if not old:
        return None                                             # окно ещё не набралось
    t0, g0 = old[-1]
    rate = (g1 - g0) / ((t1 - t0) / 60)
    return rate if rate < min_gb_min else None


def weights_stalled(hist: list[tuple[float, float]], window_s: float, min_gb: float) -> bool:
    """Докачка стоит: за последние `window_s` секунд папка выросла меньше чем на `min_gb` ГБ. То же, что `weights_slow` с порогом min_gb за окно."""
    return weights_slow(hist, window_s, min_gb * 60.0 / window_s) is not None


# ---------------------------------------------------------------- сторож докачки ОБРАЗА (уроки 734/740/357; владелец 21.11, TG 1069/1070)
# Образ тянется ДО running и не оплачивается, но 21.11 (проба d2) нода «downloading» 30 мин, у соседней пробы было 6,7 мин: драйвер ждал только running и погас по no_machine.
# Здесь общее решение (чистая функция, тестируется без сети) и исполнитель: пересадка через ОБЩИЙ бюджет `node_health` (6/ч на пул мешей и пробы), не копия логики пула.
_PGR = salad_rules('pull_guard')                       # числа — `rules/salad-groups.json` → pull_guard (T-178 22.11: общий сторож и для TRELLIS.2, и для UltraTex)
PULL_AFTER_S = float(_PGR.get('after_s', 480.0))                      # судить не раньше 8-й минуты наблюдений (урок 734)
PULL_HEALTHY_MB_S = float(_PGR.get('healthy_mb_s', 17.5))             # здоровая нода: образ UltraTex 6,87 ГиБ за ≈6,7 мин (проба d1 21.11) ≈ 17,5 МБ/с ≈ 15 % образа в минуту
PULL_SLOW_FACTOR = float(_PGR.get('slow_factor', 2.5))                # ожидаемое время × 2,5 — нода медленная (владелец 21.11); ступени пула мешей (20 мин→5 % для образа 26 ГБ) для малого образа не годятся
PULL_FLOOR_MIN = float(_PGR.get('floor_min', 10.0))                   # не строже 10 минут полной докачки (разброс сети)
PULL_MIN_ETA_MIN = float(_PGR.get('min_eta_min', 3.0))                # осталось меньше — доедет, пересадка с нуля дороже
PULL_WINDOW_S = float(_PGR.get('window_s', 300.0))                    # темп — по последним 5 минутам, не по среднему с начала
PULL_MIN_GIB_MIN = float(_PGR.get('min_gib_min', 0.0))                # порог скорости докачки образа, ГиБ/мин (0 — выключен): темп по окну ниже → пересадка, даже если укладывается в допуск по времени
PULL_MAX_CULLS = int(_PGR.get('max_culls', 3))                        # пересадок на запуск (общий бюджет node_health — отдельно)


STUCK_MIN = 10.0        # задание «зависло»: шаг не менялся и GPU < STUCK_GPU_PCT непрерывно дольше N мин (урок b1 21.11, P3-SAM: 15 мин молчания). Параметр `--stuck-min`; 0 — выключить
STUCK_GPU_PCT = 5.0


def progress_problems(text: str) -> list[str]:
    """Воркер платной пробы обязан отдавать живой ход задания (шаг, секунды шага, GPU %, последняя строка) в /health: `begin_job` + `step`/`on_step`/`note`.
    Без этого «считает или завис» не отличить (b1: 15 мин молчания). Пусто — хода нет в коде воркера."""
    out = []
    if 'begin_job(' not in text:
        out.append('воркер не открывает ход задания (`state.begin_job(id)`) — /health.job будет пуст')
    if not re.search(r'\.step\(|on_step|\.note\(|set_step\(', text):
        out.append('воркер не сообщает шаги (`state.step(имя)` / `engine.on_step = state.step`) — не видно, где задание')
    return out


def worker_progress_refusal(path: str) -> str:
    """'' — ход в коде воркера есть; иначе причина отказа (проверка ДО создания группы, деньги не тратятся). Нет файла — отказ."""
    try:
        text = open(path, encoding='utf-8').read()
    except OSError as exc:
        return f'код воркера не читается ({path}): {exc}'
    bad = progress_problems(text)
    return '; '.join(bad)


# ===== T-20261211-konveyer · P0-2 «Salad без потерь» (ночь 11→12.12, советник): опрос с повтором, журнал заданий на диске, таймаут 2,5×, пачка ≥ 4, запись запроса и sha входа =====
POLL_DEFAULT = {'tries': 6, 'pauses_s': [5, 10, 20, 30, 60], 'codes': [-1, 502, 503, 504, 520, 521, 522, 523, 524, 599]}       # запасные; живые — rules/salad-groups.json → poll_retry
JOB_TIMEOUT_FACTOR = 2.5                # задание ждём не дольше 2,5 × обычного времени (P0-2 плана 11.12)
MIN_BATCH = 4                           # пачка на прогрев: меньше 4 заданий на холодную машину не посылаем (27 из 27 за 0,889 долл. — на одной прогретой)
BIG_FIELD = 2000                        # строковое поле запроса длиннее — в журнале только sha256 и размер (картинка base64 не копируется)
LEDGER_VERSION = 1


def poll_rules() -> dict:
    return {**POLL_DEFAULT, **salad_rules('poll_retry')}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_json(obj) -> str:
    """sha256 канонического JSON (ключи по порядку, юникод как есть) — одинаков у одинакового запроса."""
    return sha256_bytes(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def job_timeout_s(normal_s: float, factor: float = JOB_TIMEOUT_FACTOR) -> float:
    """Потолок ожидания одного задания: 2,5 × обычное время (`normal_s` > 0)."""
    if normal_s <= 0:
        raise ValueError('обычное время задания должно быть > 0')
    return float(normal_s) * float(factor)


def batch_refusal(n_jobs: int, warm: bool = False, min_batch: int = MIN_BATCH) -> str | None:
    """Пачка меньше `min_batch` на ХОЛОДНУЮ машину — отказ с причиной (прогрев стоит дороже заданий); на уже прогретую — можно любое число. Нет заданий — тоже отказ."""
    if n_jobs <= 0:
        return 'нет заданий'
    if not warm and n_jobs < min_batch:
        return f'пачка {n_jobs} < {min_batch}: холодную машину ради неё не греем (нужна прогретая или пачка ≥ {min_batch})'
    return None


def poll_job(gw, path: str, say_fn=say, sleep=time.sleep, rules: dict | None = None, counters: dict | None = None, timeout: int = 30) -> tuple[int, dict, int]:
    """GET `path` у ноды с повтором при обрыве сети и ответах шлюза (T-20261211 P0-2): код из `poll_retry.codes` (в т. ч. −1 — нет ответа) → пауза из `pauses_s` → ещё раз, всего `tries` попыток.
    Обрыв НЕ означает «задание потеряно» и ничего не пересылает: только опрос. Возвращает (код, ответ, число_повторов); исчерпали — последний код (−1 = сеть так и не вернулась), решает вызывающий.
    Каждый повтор — строка в журнал (`say_fn`) и счётчик `retries_poll` в `counters`."""
    r = rules if rules is not None else poll_rules()
    codes = {int(x) for x in r['codes']}
    pauses = r['pauses_s']
    n = 0
    code, resp = gw.call('GET', path, timeout=timeout)
    while code in codes and n + 1 < int(r['tries']):
        pause = float(pauses[min(n, len(pauses) - 1)])
        n += 1
        bump(counters, 'retries_poll')
        say_fn(f'опрос {path}: ответ {code} — повтор {n}/{int(r["tries"]) - 1} через {pause:g} с [retries_poll]')
        sleep(pause)
        code, resp = gw.call('GET', path, timeout=timeout)
    return code, resp, n


def node_state(gw, ready_probe: Callable[[], bool] | None = None) -> str:
    """«жив» отвечает сразу (GET /health 200 — процесс слушает), «готов» — только рабочий запрос `ready_probe` (например, крошечное задание); без него готовность не доказана → 'жив'.
    Возвращает 'нет ответа' / 'жив' / 'готов' / 'сломан' (health сообщает broken или ok=false)."""
    c, h = gw.call('GET', '/health', timeout=20)
    if c != 200:
        return 'нет ответа'
    if isinstance(h, dict) and (h.get('broken') or h.get('ok') is False):
        return 'сломан'
    if ready_probe is None:
        return 'жив'
    try:
        return 'готов' if ready_probe() else 'жив'
    except Exception:  # noqa: BLE001 — рабочий запрос упал: живой, но не готовый
        return 'жив'


def request_record(body: dict) -> dict:
    """Что пишем в журнал о запросе: поля тела (крупные строки — вместо них sha256 и размер) + `zapros_sha` (sha ПОЛНОГО тела) + sha каждого крупного поля.
    Картинка входа в журнал не копируется, но по sha видно, ровно ли тот же вход подан повторно."""
    brief, big = {}, {}
    for k, v in body.items():
        if isinstance(v, str) and len(v) > BIG_FIELD:
            big[k] = {'sha256': sha256_bytes(v.encode('utf-8')), 'chars': len(v)}
            brief[k] = f'<{k}: sha256 {big[k]["sha256"][:12]}…, {len(v)} симв.>'
        else:
            brief[k] = v
    return {'zapros': brief, 'zapros_sha': sha256_json(body), 'krupnye': big}


class JobLedger:
    """Журнал заданий и групп на ДИСКЕ (`<папка прогона>/zadaniya.json`, запись атомарная: временный файл → os.replace). Нужен, чтобы после обрыва/перезапуска драйвера:
      • выполненное с тем же sha входа НЕ посылалось (и не оплачивалось) второй раз — `plan` → 'skip';
      • отправленное, но не дождавшееся — опрашивалось, а не посылалось снова — `plan` → 'poll';
      • группы, созданные драйвером, были известны и погашены — `live_groups`.
    По заданию: `vhod_sha` (sha входа), `zapros` + `zapros_sha` (запрос без крупных полей, sha полного), `posts` (сколько раз ДОШЛО до POST — должно быть 1), `status`, `group`."""

    def __init__(self, path: str, clock: Callable[[], float] = time.time):
        self.path, self.clock = path, clock
        self.data = {'version': LEDGER_VERSION, 'jobs': {}, 'groups': {}}
        if os.path.exists(path):
            with open(path, encoding='utf-8') as f:
                loaded = json.load(f)
            if loaded.get('version') != LEDGER_VERSION:
                raise ValueError(f'журнал {path}: версия {loaded.get("version")} ≠ {LEDGER_VERSION}')
            self.data = loaded

    def save(self) -> None:
        d = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(d, exist_ok=True)
        tmp = f'{self.path}.tmp{os.getpid()}'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def job(self, job_id: str) -> dict | None:
        return self.data['jobs'].get(job_id)

    def plan(self, job_id: str, vhod_sha: str) -> str:
        """'skip' — задание выполнено с этим же входом; 'poll' — отправлено с этим входом и не закончено; 'post' — нового нет или вход сменился (прежняя запись снимается: новый вход = новое задание)."""
        j = self.job(job_id)
        if not j or j.get('vhod_sha') != vhod_sha:
            return 'post'
        if j.get('status') == 'done':
            return 'skip'
        if j.get('status') in ('submitted', 'running', 'lost'):      # lost = опрос не дозвонился: сперва спросить ноду, не слать заново (задание могло дойти и идти)
            return 'poll'
        return 'post'                                              # failed/timeout — можно перезапустить (платится осознанно; счётчик `posts` покажет)

    def start(self, job_id: str, vhod_sha: str, body: dict, group: str = '') -> None:
        """Перед POST: записываем запрос и sha входа (запись — ДО отправки, чтобы обрыв не оставил задание без следа)."""
        prev = self.job(job_id) or {}
        same = prev.get('vhod_sha') == vhod_sha
        self.data['jobs'][job_id] = {'vhod_sha': vhod_sha, **request_record(body), 'group': group, 'status': 'submitted', 'submitted_at': self.clock(),
                                     'posts': (int(prev.get('posts', 0)) if same else 0) + 1}
        self.save()

    def update(self, job_id: str, **fields) -> None:
        self.data['jobs'][job_id].update(fields)
        self.save()

    def add_group(self, name: str) -> None:
        self.data['groups'][name] = {'state': 'live', 'since': self.clock()}
        self.save()

    def group_stopped(self, name: str) -> None:
        g = self.data['groups'].setdefault(name, {})
        g.update(state='stopped', stopped_at=self.clock())
        self.save()

    def live_groups(self) -> list[str]:
        return sorted(n for n, g in self.data['groups'].items() if g.get('state') != 'stopped')

    def repaid(self) -> list[str]:
        """Задания, у которых POST ушёл больше одного раза с одним входом (повторная оплата)."""
        return sorted(k for k, j in self.data['jobs'].items() if int(j.get('posts', 0)) > 1)


def stop_ledger_groups(BR, ledger: JobLedger, say_fn=say) -> dict:
    """Гасит КАЖДУЮ группу журнала, не помеченную остановленной (код, а не «мёртвая рука»: она ловит только сирот). Возвращает {имя: True/False}; не погашенная остаётся «live» в журнале и в отчёте."""
    res = {}
    for name in ledger.live_groups():
        try:
            ok = bool(stop_and_verify(BR, name))
        except Exception as e:  # noqa: BLE001 — одна группа не должна мешать погасить остальные
            say_fn(f'!! группа {name}: гашение упало: {type(e).__name__} {str(e)[:100]}')
            ok = False
        res[name] = ok
        if ok:
            ledger.group_stopped(name)
        else:
            say_fn(f'!! группа {name}: «0 нод» не подтверждено — остаётся живой в журнале')
    return res


def run_batch(gw, jobs: list[dict], ledger: JobLedger, normal_job_s: float, say_fn=say, sleep=time.sleep, clock=time.time, rules: dict | None = None,
              counters: dict | None = None, poll_every_s: float = 10.0, group: str = '', warm: bool = True, min_batch: int = MIN_BATCH, post_rules: dict | None = None) -> dict:
    """Пачка заданий на ОДНОЙ (прогретой) ноде, без потерь (P0-2): каждое задание — [журнал → POST (`post_job`) → опрос с повтором (`poll_job`) до done/failed или 2,5 × `normal_job_s`].
    `jobs`: [{'job_id', 'path' ('/generate'), 'body', 'vhod_sha'}]. Что делает при ПЕРЕЗАПУСКЕ с тем же журналом: 'skip' (выполнено) — не посылает и не оплачивает; 'poll' (отправлено) — только опрашивает.
    Обрыв сети при опросе — повтор опроса, НЕ повтор задания. Возвращает {'results': {job_id: статус}, 'posted', 'skipped', 'resumed', 'retries_poll', 'repaid'}.
    Статусы: done · failed (воркер сообщил) · timeout (2,5 × без ответа done/failed) · lost (опрос не дозвонился после всех повторов — задание НЕ перепосылается, разбор вручную)."""
    why = batch_refusal(len(jobs), warm=warm, min_batch=min_batch)
    if why:
        raise ValueError(why)
    counters = counters if counters is not None else {}
    limit = job_timeout_s(normal_job_s)
    out = {'results': {}, 'posted': 0, 'skipped': 0, 'resumed': 0}
    for jb in jobs:
        jid, sha = jb['job_id'], jb['vhod_sha']
        what = ledger.plan(jid, sha)
        if what == 'skip':
            out['skipped'] += 1
            out['results'][jid] = 'done'
            say_fn('задание', jid, '→ уже выполнено с тем же входом (журнал), не посылаю и не оплачиваю')
            continue
        tries_net = int((rules if rules is not None else poll_rules())['tries'])
        reposted = False
        status = None
        while status is None:
            if what == 'post':
                ledger.start(jid, sha, jb['body'], group)
                c, r, info = post_job(gw, jb.get('path', '/generate'), jb['body'], '/job/' + jid, say_fn=say_fn, rules=post_rules, sleep=sleep, counters=counters)
                out['posted'] += 1
                if c not in (200, 202, 409):
                    ledger.update(jid, status='failed', error=f'POST {c} {str((info or {}).get("reason") or r)[:120]}')
                    status = 'failed'
                    break
            else:
                out['resumed'] += 1
                say_fn('задание', jid, '→ уже отправлено (журнал): только опрашиваю, второй POST не шлю')
            t0 = ledger.job(jid).get('submitted_at') if what == 'poll' else clock()
            t0 = t0 if isinstance(t0, (int, float)) else clock()
            while status is None:
                c, r, _n = poll_job(gw, '/job/' + jid, say_fn=say_fn, sleep=sleep, rules=rules, counters=counters)
                if c == 200 and r.get('status') in ('done', 'failed'):
                    status = r['status']
                    ledger.update(jid, status=status, finished_at=clock(), metrics=r.get('metrics'), error=r.get('error'))
                elif c == 404 and what == 'poll' and not reposted:
                    reposted = True                                # воркер задание не знает (другая машина): ОДИН раз посылаем заново — `posts`=2 попадёт в `repaid`, видно в отчёте
                    what = 'post'
                    say_fn('задание', jid, '→ воркер такого задания не знает (404) — один раз посылаю заново [repost]')
                    break
                elif c in poll_rules()['codes'] if rules is None else c in {int(x) for x in rules['codes']}:
                    status = 'lost'                                # опрос не дозвонился после всех повторов: НЕ перепосылаем (оплата), разбор вручную
                    ledger.update(jid, status='lost', error=f'опрос: код {c} после {tries_net} попыток')
                elif c == 404 or clock() - t0 > limit:
                    status = 'timeout' if c != 404 else 'lost'
                    ledger.update(jid, status=status, error=(f'нет done/failed за {limit:g} с (2,5 × {normal_job_s:g})' if c != 404 else 'воркер задание не знает (404)'))
                else:
                    sleep(poll_every_s)
                    if clock() - t0 > limit:
                        status = 'timeout'
                        ledger.update(jid, status='timeout', error=f'нет done/failed за {limit:g} с (2,5 × {normal_job_s:g})')
        out['results'][jid] = status
    out['retries_poll'] = counters.get('retries_poll', 0)
    out['repaid'] = ledger.repaid()
    return out


class JobStall:
    """Сторож зависшего задания по ходу из /health (`State.job_view`): шаг тот же и GPU < порога подряд дольше `stuck_min` → причина стопа. Время подаёт вызывающий."""

    def __init__(self, stuck_min: float = STUCK_MIN, gpu_pct: float = STUCK_GPU_PCT):
        self.stuck_s = stuck_min * 60
        self.gpu_pct = gpu_pct
        self.key: tuple | None = None
        self.since: float | None = None

    def step(self, t: float, jv: dict | None) -> str | None:
        if not self.stuck_s or not jv:
            self.key = self.since = None
            return None
        key = (jv.get('id'), jv.get('step'))
        util = jv.get('gpu_util')
        if key != self.key or util is None or util >= self.gpu_pct:
            self.key, self.since = key, (t if util is not None and util < self.gpu_pct else None)
            return None
        if self.since is None:
            self.since = t
        if t - self.since >= self.stuck_s:
            return (f'задание «{jv.get("id")}» зависло: шаг «{jv.get("step")}» не меняется, GPU {util:g} % уже {(t - self.since) / 60:.0f} мин '
                    f'(порог {self.stuck_s / 60:g} мин); последняя строка: {jv.get("line")}')
        return None


def pull_txt(inst: dict) -> str:
    """« 37%» — доля скачанного образа в минутной строке журнала (d2 21.11: «downloading» без процента — не видно, ползёт или стоит)."""
    p = inst.get('pulling_progress')
    return f' {float(p):.0%}' if inst.get('state') == 'downloading' and p is not None else ''


def max_total_for_image(image_gib: float | None, healthy_mb_s: float = PULL_HEALTHY_MB_S, factor: float = PULL_SLOW_FACTOR, floor_min: float = PULL_FLOOR_MIN) -> float:
    """Допустимое полное время докачки образа (мин) = ожидаемое при здоровой скорости × factor, не меньше floor_min. Размер неизвестен — 15 мин.
    Образ 6,87 ГиБ → 16,7 мин; образ 26 ГиБ (меши, ≈3 %/мин) → ≈63 мин."""
    if not image_gib:
        return 15.0
    return max(floor_min, factor * image_gib * 1024.0 / healthy_mb_s / 60.0)


def pull_verdict(obs: list, after_s: float = PULL_AFTER_S, max_total_min: float = 15.0, min_eta_min: float = PULL_MIN_ETA_MIN,
                 window_s: float = PULL_WINDOW_S, min_rate: float | None = None, image_gib: float | None = None) -> str | None:
    """Медленная ли докачка образа. obs — [(время_с, доля 0..1)] по возрастанию. max_total_min — из `max_total_for_image`. Причина пересадки или None.
    Догрузившую (≥0,999) не трогаем никогда (05.09: выбросить готовую ноду = заплатить за прогрев дважды)."""
    if len(obs) < 2:
        return None
    t1, p1 = obs[-1]
    if p1 >= 0.999:
        return None
    age = t1 - obs[0][0]
    if age < after_s:
        return None
    ta, pa = next(o for o in obs if t1 - o[0] <= window_s)
    if t1 - ta < 120.0:
        return None
    rate = (p1 - pa) / ((t1 - ta) / 60.0)                   # доля образа в минуту
    eta = (1.0 - p1) / rate if rate > 1e-6 else float('inf')
    if eta < min_eta_min:
        return None
    if min_rate and rate < min_rate:                           # min_rate — доля образа в минуту (= min_gib_min / размер образа): нода медленнее порога скорости
        gib = f' ({rate * image_gib:.2f} ГиБ/мин)' if image_gib else ''
        return f'образ {p1:.0%} за {age / 60:.0f} мин, темп {max(rate, 0):.1%}/мин{gib} < порога {min_rate:.1%}/мин — нода медленная'
    total = age / 60.0 + eta
    if total > max_total_min:
        eta_txt = 'не растёт' if eta == float('inf') else f'ещё {eta:.0f} мин'
        return f'образ {p1:.0%} за {age / 60:.0f} мин, темп {max(rate, 0):.1%}/мин ({eta_txt}) — прогноз докачки дольше {max_total_min:.0f} мин'
    return None


class PullGuard:
    """Исполнитель сторожа докачки образа. На каждом шаге получает экземпляры Salad (`pulling_progress`, `state`) и при медленной докачке пересаживает ноду.
    Режим ОДНОЙ ноды (у пробы одна реплика; `MIN_WORKING_TO_CULL` пула мешей сюда не применяется). Урок 357: исчерпаны все пересадки, а следующая нода тоже медленная —
    медленен образ или сеть, а не машина: `give_up` (драйвер гасит пробу, $0 — до running не списывается), по кругу не пересаживаем.
    `take_slot()` — общий бюджет пересадок (`node_health.take_cull_slot`), `realloc(group, iid, why)` — `node_health.reallocate`; оба подменяются в тестах."""

    def __init__(self, group: str, max_culls: int = PULL_MAX_CULLS, take_slot: Callable[[], int] | None = None, realloc: Callable[[str, str, str], bool] | None = None,
                 say_fn=say, **verdict_kw):
        self.group, self.max_culls, self.verdict_kw, self.say = group, max_culls, verdict_kw, say_fn
        self.take_slot, self.realloc = take_slot, realloc
        self.hist: dict = {}
        self.slow: set = set()
        self.culls = 0
        self.noted: set = set()
        self.give_up = ''                                        # причина, по которой пересадки закончились при всё ещё медленной ноде (стоп драйвера)

    def configure(self, image_gib: float | None) -> None:
        """Норма от размера образа и здоровой скорости; явный max_total_min (тесты, особый образ) не перекрывается."""
        self.verdict_kw.setdefault('max_total_min', max_total_for_image(image_gib))
        if PULL_MIN_GIB_MIN > 0 and image_gib:
            self.verdict_kw.setdefault('min_rate', PULL_MIN_GIB_MIN / image_gib)
            self.verdict_kw.setdefault('image_gib', image_gib)

    def _nh(self):
        if self.take_slot is None or self.realloc is None:
            import sys
            here = os.path.dirname(os.path.abspath(__file__))
            if here not in sys.path:
                sys.path.insert(0, here)
            import node_health as NH
            self.take_slot = self.take_slot or NH.take_cull_slot
            self.realloc = self.realloc or NH.reallocate

    def _note(self, key: str, msg: str) -> None:
        if key not in self.noted:
            self.noted.add(key)
            self.say(msg)

    def step(self, t: float, ins: list) -> bool:
        """True — ноду пересадили на этом шаге (драйвер сбрасывает отсчёт «нода не выдана»)."""
        for i in ins:
            iid, prog = i.get('id'), i.get('pulling_progress')
            if not iid or i.get('state') != 'downloading' or prog is None:
                continue
            obs = self.hist.setdefault(iid, [])
            if obs and float(prog) < obs[-1][1] - 0.10:         # откат >10 п.п. — загрузка началась заново
                obs.clear()
            obs.append((t, float(prog)))
            if len(obs) > 200:
                del obs[1:len(obs) - 150]                        # первое наблюдение держим (возраст), хвост — для темпа
            why = pull_verdict(obs, **self.verdict_kw)
            if not why:
                continue
            self.slow.add(iid)
            if self.culls >= self.max_culls:
                self.give_up = f'медленно качают все {len(self.slow)} ноды подряд (пересадок {self.culls}) — это образ или сеть, а не машина (урок 357): {why}'
                self._note('max', f'сторож докачки: {self.give_up} — останавливаю пробу')
                continue
            self._nh()
            if not self.take_slot():
                self._note('slot', f'сторож докачки: общий бюджет пересадок на час исчерпан — жду: {why}')
                continue
            self.say(f'сторож докачки: нода {iid[:8]} — {why} → пересаживаю (№{self.culls + 1} из {self.max_culls})')
            if self.realloc(self.group, iid, why):
                self.culls += 1
                self.hist.pop(iid, None)
                return True
        return False


# ---------------------------------------------------------------- ворота драйвера ноды (директор 13.12: mv на драйвере 621.14 — OOM при 26 из 32 ГиБ свободных)
BAD_DRIVER_MAX_CULLS = 3


class DriverGate:
    """Нода с негодным для ПУТИ драйвером пересаживается ДО заданий (и до докачки весов). Список версий — в профиле пути (`rules/salad-resources.json`), не номера машин.
    `check(t, ins, info)` → 'ok' (годится) · 'culled' (пересажена, ждать новую) · 'stop' (пересадить нельзя — гасить). Все увиденные ноды — в `nodes` (id машины и драйвер).
    `take_slot()` и `realloc(group, iid, why)` — как у PullGuard, подменяются в тестах."""

    STALE_S = 120.0                                          # столько после пересадки старая машина ещё может числиться running — не принимаем её за новую

    def __init__(self, group: str, bad: list, max_culls: int = BAD_DRIVER_MAX_CULLS, take_slot: Callable[[], int] | None = None,
                 realloc: Callable[[str, str, str], bool] | None = None, say_fn=say):
        self.group, self.bad, self.max_culls, self.say = group, {str(v) for v in bad}, max_culls, say_fn
        self.take_slot, self.realloc = take_slot, realloc
        self.passed, self.culls, self.nodes, self.give_up = False, 0, [], ''
        self._culled: dict = {}

    _nh = PullGuard._nh

    def fresh(self, t: float, ins: list) -> list:
        """Экземпляры без только что пересаженной машины."""
        return [i for i in ins if t - self._culled.get(i.get('machine_id') or i.get('id'), -1e12) >= self.STALE_S]

    def reset(self) -> None:
        self.passed = False                                  # нода сменилась — проверяем заново

    def check(self, t: float, ins: list, info: dict | None) -> str:
        i = next((x for x in ins if x.get('state') == 'running'), {})
        driver = str(((info or {}).get('gpu') or {}).get('driver') or '')
        node = {'machine_id': i.get('machine_id'), 'instance_id': i.get('id'), 'driver': driver or None}
        self.nodes.append(node)
        gde = f'машина {node["machine_id"] or "?"}, экземпляр {node["instance_id"] or "?"}, драйвер {driver or "не назван"}'
        if driver not in self.bad:
            self.passed = True
            self.say(f'нода проверена: {gde} — годится')
            return 'ok'
        why = f'драйвер {driver} негоден для этого пути'
        if self.culls < self.max_culls and i.get('id'):
            self._nh()
            if self.take_slot():
                self.say(f'нода: {gde} — {why} → пересаживаю (№{self.culls + 1} из {self.max_culls})')
                if self.realloc(self.group, i['id'], why):
                    self.culls += 1
                    self._culled[i.get('machine_id') or i['id']] = t
                    return 'culled'
        self.give_up = f'{why} ({gde}); пересадить нельзя (пересадок {self.culls} из {self.max_culls})'
        return 'stop'


# ---------------------------------------------------------------- нехватка памяти на СВОБОДНОЙ карте — сбой ноды, а не задания (совет 326)
OOM_SVOBODNO_RAZ = 4.0                                       # свободно ≥ 4 × запрошенного, а выделить не смогли — отказывает драйвер или нода
_OOM_RE = re.compile(r'Tried to allocate ([\d.]+) ([KMG]iB).*?of which ([\d.]+) ([KMG]iB) is free', re.S)
_GIB = {'KiB': 1 / 2 ** 20, 'MiB': 1 / 2 ** 10, 'GiB': 1.0}


def oom_na_svobodnoj(error: str | None) -> bool:
    """OOM, при котором свободной памяти в разы больше запрошенной (13.12: просил 24 МиБ — 1 ГиБ при 26 из 32 ГиБ свободных). От версии драйвера не зависит."""
    m = _OOM_RE.search(error or '')
    if not m:
        return False
    nuzhno, svobodno = float(m[1]) * _GIB[m[2]], float(m[3]) * _GIB[m[4]]
    return nuzhno > 0 and svobodno >= OOM_SVOBODNO_RAZ * nuzhno


class BadNodeGate(DriverGate):
    """Пересадка ноды по симптому (`oom_na_svobodnoj`); бюджет пересадок и отсев старой машины — как у ворот драйвера."""

    def __init__(self, group: str, **kw):
        super().__init__(group, [], **kw)

    def cull(self, t: float, ins: list) -> bool:
        i = next((x for x in ins if x.get('state') == 'running'), {})
        gde = f'машина {i.get("machine_id") or "?"}, экземпляр {i.get("id") or "?"}'
        if self.culls < self.max_culls and i.get('id'):
            self._nh()
            if self.take_slot():
                self.say(f'!! нехватка памяти на свободной карте — нода негодна ({gde}) → пересаживаю (№{self.culls + 1} из {self.max_culls}), задание повторяю')
                if self.realloc(self.group, i['id'], 'bad_node_oom'):
                    self.culls += 1
                    self._culled[i.get('machine_id') or i['id']] = t
                    return True
        self.give_up = f'bad_node_oom ({gde}); пересадить нельзя (пересадок {self.culls} из {self.max_culls})'
        return False


# ---------------------------------------------------------------- чёрный список машин Salad (директор 21.12, ❓8; как у Clore — clore/clore_api.chernyj_spisok)
SALAD_MASHINY = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rules', 'salad-mashiny.json')
CHERNYJ_MAX_CULLS = 3


def salad_chernyj(path: str | None = None) -> tuple[dict, int]:
    """(чёрный список {machine_id: «когда — почему»}, предел пересадок на прогон) из `rules/salad-mashiny.json` (`chernyj_spisok`, `chernyj_peresadok_max`).
    Номеров машин в коде нет; ключи с `_` — комментарии. Нет файла или раздела — пустой список (ворота ничего не делают)."""
    try:
        d = json.load(open(path or SALAD_MASHINY, encoding='utf-8'))
    except (OSError, ValueError):
        return {}, CHERNYJ_MAX_CULLS
    spisok = {}
    for m, v in (d.get('chernyj_spisok') or {}).items():
        if m.startswith('_'):
            continue
        v = v if isinstance(v, dict) else {'pochemu': str(v)}
        spisok[m.strip().lower()] = ' — '.join(str(x) for x in (v.get('kogda'), v.get('pochemu')) if x)
    return spisok, max(0, int(d.get('chernyj_peresadok_max', CHERNYJ_MAX_CULLS)))


class ChernyjGate(DriverGate):
    """Экземпляр Salad выдан на машину из чёрного списка — пересаживаем (`node_health.reallocate`) в ЛЮБОМ состоянии: такие машины срываются на старте,
    до running (21.12: одна машина — «Instance Start Failure: Other» в трёх группах к6 подряд). Предел пересадок на прогон (`chernyj_peresadok_max`), бюджет —
    общий (`take_cull_slot`); предел исчерпан, а Salad снова даёт ту же машину — `give_up` (драйвер гасит: до running денег нет).
    `step(t, ins)` → экземпляры без пересаженных машин. `take_slot()` и `realloc(group, iid, why)` — как у ворот драйвера, подменяются в тестах."""

    def __init__(self, group: str, spisok: dict | None = None, max_culls: int | None = None, path: str | None = None, **kw):
        if spisok is None or max_culls is None:                  # не задано явно (тесты) — из файла правил
            sp, mx = salad_chernyj(path)
            spisok, max_culls = sp if spisok is None else spisok, mx if max_culls is None else max_culls
        super().__init__(group, [], max_culls=max_culls, **kw)
        self.spisok = {k.strip().lower(): v for k, v in spisok.items()}
        self.noted: set = set()

    def step(self, t: float, ins: list) -> list:
        out = []
        for i in self.fresh(t, ins):
            m = str(i.get('machine_id') or '').strip().lower()
            if not m or m not in self.spisok or not i.get('id'):
                out.append(i)
                continue
            gde = f'машина {m}, экземпляр {i["id"]}, состояние {i.get("state") or "?"}'
            if self.culls >= self.max_culls:
                self.give_up = f'Salad снова выдал машину из чёрного списка ({gde}); пересадок уже {self.culls} из {self.max_culls}'
                out.append(i)
                continue
            self._nh()
            if not self.take_slot():
                if m not in self.noted:
                    self.noted.add(m)
                    self.say(f'машина в чёрном списке ({gde}), но общий бюджет пересадок на час исчерпан — жду')
                out.append(i)
                continue
            self.say(f'машина в чёрном списке — пересадка: {gde}; запись: {self.spisok[m]} (№{self.culls + 1} из {self.max_culls})')
            if self.realloc(self.group, i['id'], 'машина в чёрном списке'):
                self.culls += 1
                self._culled[i.get('machine_id')] = t
            else:
                out.append(i)
        return out


# ---------------------------------------------------------------- сторож медленного ДИСКА ноды (T-186/1: t178c качал веса 0,95 ГБ/мин при норме 7,5, а run_probe не звал weights_slow)
_DGR = salad_rules('disk_guard')                        # числа — `rules/salad-groups.json` → disk_guard; нижняя скорость профиля `expect.weights_gb_min_min` перекрывает
DISK_WINDOW_S = float(_DGR.get('window_s', 300.0))
DISK_MIN_GB_MIN = float(_DGR.get('min_gb_min', 2.0))
DISK_MAX_RECREATE = int(_DGR.get('max_recreations', 2))


class DiskGuard:
    """Идёт фаза `weights` (воркер отдаёт `root_gb` в /health), а скорость за окно ниже нормы — нода с медленным диском: пересаживаем (≤ max_recreations за пробу), потом `give_up`
    (драйвер гасит: медленно качают все ноды — это образ/сеть/диск группы, а не одна машина). Деньги и число медленных нод идут в сводку (`disk_culls`, `disk_slow_rates`).
    `realloc(group, iid, why)` и `take_slot()` — как у PullGuard (общий бюджет node_health), подменяются в тестах."""

    def __init__(self, group: str, min_gb_min: float = DISK_MIN_GB_MIN, window_s: float = DISK_WINDOW_S, max_recreations: int = DISK_MAX_RECREATE,
                 take_slot: Callable[[], int] | None = None, realloc: Callable[[str, str, str], bool] | None = None, say_fn=say):
        self.group, self.min_gb_min, self.window_s, self.max_recreations, self.say = group, min_gb_min, window_s, max_recreations, say_fn
        self.take_slot, self.realloc = take_slot, realloc
        self.culls = 0
        self.rates: list = []                                   # скорости медленных нод, ГБ/мин — в сводку
        self.give_up = ''

    def _nh(self):
        if self.take_slot is None or self.realloc is None:
            import sys
            here = os.path.dirname(os.path.abspath(__file__))
            if here not in sys.path:
                sys.path.insert(0, here)
            import node_health as NH
            self.take_slot = self.take_slot or NH.take_cull_slot
            self.realloc = self.realloc or NH.reallocate

    def step(self, t: float, hist: list, ins: list) -> bool:
        """True — ноду пересадили (вызывающий чистит `hist`). `hist` = [(время, ГБ папки весов)] текущей ноды."""
        rate = weights_slow(hist, self.window_s, self.min_gb_min)
        if rate is None:
            return False
        iid = next((i.get('id') for i in ins if i.get('id')), None)
        why = f'веса качаются {rate:.2f} ГБ/мин за {self.window_s / 60:.0f} мин (норма от {self.min_gb_min} ГБ/мин) — медленный диск/сеть ноды'
        if self.culls >= self.max_recreations:
            self.give_up = f'{why}; пересадок уже {self.culls} — гашу'
            return False
        if not iid:
            return False
        self._nh()
        if not self.take_slot():
            self.say(f'сторож диска: общий бюджет пересадок на час исчерпан — жду: {why}')
            return False
        self.say(f'сторож диска: нода {str(iid)[:8]} — {why} → пересаживаю (№{self.culls + 1} из {self.max_recreations})')
        if self.realloc(self.group, iid, why):
            self.culls += 1
            self.rates.append(round(rate, 3))
            return True
        return False


# ---------------------------------------------------------------- сторож пробы (чистое решение, тестируется без сети)
@dataclass
class Watch:
    """Сторож платной ноды. Ничего не делает сам: на каждом шаге получает время, экземпляры Salad, ответ /health и цену — возвращает причину стопа или None.
    Исходы: probe_cap, money, time, no_machine, no_start, no_health, download_stalled, warm_failed, not_ready (+ done/fail_streak/first_failed ставит драйвер)."""
    t_start: float
    price: float
    probe_cap: float
    cap: float
    max_min: float = 120
    running_min: float = 30
    start_min: float = 20
    health_min: float = 8
    ready_min: float = 30
    stall_min: float = 5
    stall_gb: float = 0.05
    slow_window_s: float = 0                         # сторож медленной сборки весов на running-ноде (0 — выключен): окно, с
    slow_gb_min: float = 2.0                         # …и порог ГБ/мин (здоровая нода ≈7,5, медленная ≈0,95 — замер 22.11)
    banked: float = 0.0                              # деньги, уже потраченные на пересаженные ноды (running_s считается заново на новой)
    last_cull: float | None = None                   # пересадка ноды при медленной докачке образа: «нода не выдана» считаем заново от неё
    run_since: float | None = None
    started_since: float | None = None
    ready_at: float | None = None
    ever_ok: bool = False
    first_done: bool = False
    gb_hist: list = field(default_factory=list)
    events: list = field(default_factory=list)       # (ключ, значение) для итога: to_first_running_s, to_container_started_s, to_ready_s, weights_gb…

    def running_s(self, t: float) -> float:
        return (t - self.run_since) if self.run_since is not None else 0.0

    def cost(self, t: float) -> float:
        return self.banked + cost_usd(self.running_s(t), self.price)

    def cap_now(self) -> float:
        return effective_cap(self.first_done, self.probe_cap, self.cap)

    def money_time(self, t: float, ins: list) -> tuple[str | None, str]:
        """Деньги/время/нет машины. Отмечает первый running и started."""
        if self.run_since is None and any(i.get('state') == 'running' for i in ins):
            self.run_since = t
            self.events.append(('to_first_running_s', round(t - self.t_start, 1), f'первый running: t+{t - self.t_start:.0f} с от /start'))
        if self.run_since is not None and self.started_since is None and any(i.get('started') for i in ins):
            self.started_since = t
            self.events.append(('to_container_started_s', round(t - self.run_since, 1), f'контейнер запущен: через {t - self.run_since:.0f} с после running'))
        if self.cost(t) >= self.cap_now():
            return ('money' if self.first_done else 'probe_cap'), f'≈${self.cost(t):.3f}, потолок ${self.cap_now()}'
        if self.run_since is not None and self.running_s(t) > self.max_min * 60:
            return 'time', f'{self.max_min} мин с running'
        if self.run_since is None and (t - max(self.t_start, self.last_cull or 0.0)) > self.running_min * 60:
            return 'no_machine', f'{self.running_min} мин нода не выдана'
        return None, ''

    def health(self, t: float, ins: list, code: int | None, body: dict | None) -> tuple[str | None, str]:
        """Шаг по ответу /health (code None — не спрашивали). Порядок как у проверенных пробок: докачка → сломан → готов → no_start → no_health → not_ready."""
        h = body if isinstance(body, dict) else {}
        if code == 200:
            self.ever_ok = True
            if h.get('phase') == 'weights' and h.get('root_gb') is not None:
                self.gb_hist.append((t, float(h['root_gb'])))
                self.events.append(('weights_gb', h['root_gb'], ''))
                if weights_stalled(self.gb_hist, self.stall_min * 60, self.stall_gb):
                    return 'download_stalled', f'докачка весов не растёт {self.stall_min} мин (папка {h["root_gb"]} ГБ)'
            if h.get('phase') == 'weights' and self.slow_window_s > 0:
                rate = weights_slow(self.gb_hist, self.slow_window_s, self.slow_gb_min)
                if rate is not None:
                    return 'weights_slow', f'веса собираются {rate:.2f} ГБ/мин < {self.slow_gb_min} за {self.slow_window_s / 60:.0f} мин (папка {h["root_gb"]} ГБ) — нода медленная'
            if h.get('phase') == 'broken' or h.get('error'):
                self.events.append(('warm_error', h.get('error'), ''))
                return 'warm_failed', f'воркер сломан: {h.get("error")} (фаза {h.get("phase")})'
            if h.get('phase') == 'ready' and self.ready_at is None:
                self.ready_at = t
                self.events.append(('to_ready_s', round(t - self.t_start, 1), f'нода готова: t+{t - self.t_start:.0f} с от /start'))
                return None, 'ready'
        if self.run_since is not None and not self.ever_ok and self.started_since is None and self.running_s(t) > self.start_min * 60:
            return 'no_start', f'{self.start_min} мин после running контейнер так и не запустился (started=False)'
        if self.started_since is not None and not self.ever_ok and t - self.started_since > self.health_min * 60:
            return 'no_health', f'{self.health_min} мин после запуска контейнера воркер не отвечает'
        if self.run_since is not None and self.ready_at is None and self.running_s(t) > self.ready_min * 60:
            return 'not_ready', f'{self.ready_min} мин после running модель не прогрелась'
        return None, ''


STOPPED_OUTSIDE_S = 60                                        # «stopped» (или 404 — удалена) столько подряд у группы, уже бывшей в работе, — её погасили снаружи

NEVER_UP_S = 600                                              # после СВОЕГО перезапуска столько подряд только «stopped»/404 — группа уже не поднимется (запаздывание Salad — минуты)


class StoppedOutside:
    """Группу погасили мимо этого драйвера (`--stop-only`, серверный сторож, кабинет): сама она не стартует, ждать нечего (14.12: драйвер ждал пустую stopped-группу ещё
    46 мин). Пока после старта группа читается только «stopped» (запаздывание Salad) — молчим; после своего перезапуска — `reset`, и тогда «только stopped» ждём не дольше `never_up_s`.
    Удалённая группа читается без состояния с ответом 404. Иной ответ без состояния (5xx, 429, сеть) — сбой чтения, не гашение: живую платную группу из-за него не бросаем."""

    def __init__(self, after_s: float = STOPPED_OUTSIDE_S, never_up_s: float = NEVER_UP_S):
        self.after_s, self.never_up_s = after_s, never_up_s
        self.seen, self.since, self.restarted = False, None, False

    def reset(self) -> None:
        self.seen, self.since, self.restarted = False, None, True

    def step(self, t: float, st: str | None, code: int = 200) -> bool:
        if st != 'stopped' and not (st is None and code == 404):
            self.seen, self.since = self.seen or st is not None, None
            return False
        if not self.seen and not self.restarted:
            return False
        if self.since is None:
            self.since = t
        return t - self.since >= (self.after_s if self.seen else self.never_up_s)

    def slovami(self, st: str | None) -> str:
        chto = 'читается stopped' if st else 'удалена, 404'
        return f'остановлена снаружи ({chto})' if self.seen else f'не поднялась после /start: {self.never_up_s / 60:.0f} мин только это ({chto})'


class DeployGuard:
    """Сторож «группа в deploying без ноды» (T-20261125-58/5): после /start Salad иногда не выдаёт машину десятки минут (замер 21–25.11: 274 группы, p90 30 мин, макс 53), а деньги ещё не идут —
    ждать незачем. `step` → True, когда группа в deploying и экземпляров НЕТ дольше `after_min` (от /start или от прошлого пересоздания) и пересозданий меньше `max_restarts`; драйвер гасит группу
    и стартует её снова через те же ворота счёта (`create_and_start(existing=True)`), затем зовёт `restarted`. Экземпляр есть (creating/downloading/running) — не наш случай (докачку судит PullGuard).
    after_min <= 0 или нет правила — выключен. Числа — `rules/salad-groups.json` → `deploy_guard`."""

    def __init__(self, after_min: float, max_restarts: int, t0: float):
        self.after_s, self.max_restarts, self.since, self.restarts = float(after_min or 0) * 60.0, int(max_restarts or 0), t0, 0

    @classmethod
    def from_rules(cls, rules: dict | None, t0: float) -> 'DeployGuard':
        r = rules if rules is not None else salad_rules('deploy_guard')
        return cls(r.get('after_min', 0), r.get('max_restarts', 0), t0)

    def waited_min(self, t: float) -> float:
        return (t - self.since) / 60.0

    def step(self, t: float, st: str | None, ins: list, run_since: float | None) -> bool:
        if self.after_s <= 0 or self.restarts >= self.max_restarts or run_since is not None:
            return False
        if st != 'deploying' or ins:
            self.since = max(self.since, t) if ins else self.since                   # экземпляр появился — машина выдана, отсчёт «без ноды» не копим
            return False
        return t - self.since >= self.after_s

    def restarted(self, t: float) -> None:
        self.restarts += 1
        self.since = t


class SilenceGuard:
    """Сторож тишины (P-039, T-178 22.11: нода 37 мин без готовых заданий — узнали только на обходе). «Ход» — готовое задание, новая готовность ноды, перезапуск ноды. Нет хода дольше
    `minutes` (до готовности ноды — ×`warm_factor`: подъём ноды законно долог) — `step` возвращает минуты тишины, повтор тревоги — каждые `minutes`. minutes=0 — выключен."""

    def __init__(self, minutes: float, t0: float, warm_factor: float = 2.5):
        self.limit, self.warm, self.last, self.alerts = float(minutes or 0) * 60.0, warm_factor, t0, 0
        self.seen = (0, None, 0)

    def step(self, t: float, n_done: int, ready_at, restarts: int):
        cur = (n_done, ready_at, restarts)
        if cur != self.seen:
            self.seen, self.last, self.alerts = cur, t, 0
            return None
        if self.limit <= 0:
            return None
        lim = self.limit * (self.warm if ready_at is None else 1.0) * (self.alerts + 1)
        if t - self.last > lim:
            self.alerts += 1
            return (t - self.last) / 60.0
        return None


def node_reset(w: 'Watch', t: float) -> None:
    """Нода сменилась (пересадка или Salad перезапустил её сам): потраченное уходит в `banked`, отсчёты «running/started/ответ/готова/веса» — заново на новой ноде."""
    w.banked = w.cost(t)
    w.run_since = w.started_since = w.ready_at = None
    w.ever_ok = False
    w.gb_hist = []
    w.last_cull = t


def node_lost_step(w: 'Watch', t: float, ins: list, lost_obs: int, cur, pending: list, max_restarts: int, restarts: int, need_obs: int = 3):
    """Нода пропала у прогретой группы (22.11, t178a: Salad перезапустил экземпляр — state снова downloading, /health 503 — и 12 заданий подряд получили 503 как «отказы»).
    Возвращает (lost_obs, restarts, action): action None — нода на месте; 'wait' — нет running, наблюдений меньше need_obs (не дёргаться на одном провале запроса);
    'restart' — нода потеряна: прерванное задание вернулось в начало очереди (не отказ), деньги ноды в banked, отсчёты заново; 'stop' — перезапусков больше max_restarts."""
    if w.ready_at is None or any(i.get('state') == 'running' for i in ins):
        return 0, restarts, None
    lost_obs += 1
    if lost_obs < need_obs:
        return lost_obs, restarts, 'wait'
    if restarts >= max_restarts:
        return lost_obs, restarts, 'stop'
    if cur is not None:
        pending.insert(0, cur['key'])
    node_reset(w, t)
    return 0, restarts + 1, 'restart'


def gateway_node_swap(w: 'Watch', t: float, ins: list, group: str, series: int, swaps: int, rules: dict, swap: Callable[[str, str, str], bool] | None = None,
                      take_slot: Callable[[], int] | None = None, say_fn=say) -> bool:
    """Нода «заклинена» шлюзом (T-20/2, 23.11: 524 на POST шва при /health 200 — 3 серии повторов, 33 мин тишины): ПОТОЛОК повторов на ноду — `gateway_post.node_series_max` серий
    (по умолчанию 1 серия = пауза-/health-повтор из `gateway_wait`, исчерпана → нода в отказ). Нода пересаживается (Salad выдаёт свежую; деньги старой — в `banked`, отсчёты заново),
    задание возвращает вызывающий (в начало очереди). Не более `gateway_post.node_swap_max` пересадок за пробу и в пределах общего часового бюджета пересадок (`node_health.take_cull_slot`).
    False — пересаживать не нужно/нельзя (потолок серий не достигнут, бюджет исчерпан, нет running-ноды): остаётся прежний путь `requeue_max`."""
    cap = int(rules.get('node_series_max', 0) or 0)
    if cap <= 0 or series < cap or swaps >= int(rules.get('node_swap_max', 2)):
        return False
    run = [i for i in ins if i.get('state') == 'running' and i.get('id')]
    if not run:
        return False
    if take_slot is None or swap is None:
        import sys
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import node_health as NH
        take_slot = take_slot or NH.take_cull_slot
        swap = swap or NH.reallocate
    if not take_slot():
        say_fn('шлюз заклинил ноду, но общий бюджет пересадок на час исчерпан — прежний путь повторов')
        return False
    iid = run[0]['id']
    say_fn(f'шлюз не принимает POST ({series} серий повторов при /health 200): нода {iid[:8]} в отказ → пересаживаю (№{swaps + 1}), задание — на свежую ноду')
    if not swap(group, iid, 'gateway_stuck'):
        return False
    node_reset(w, t)
    return True


def disk_guard_wanted(a) -> bool:
    """DiskGuard (профиль, включён по умолчанию) и сторож `Watch.slow_window_s` (--slow-window-min, T-178/3) делают одно и то же: работает ОДИН. Явное окно сторожа весов выключает DiskGuard; `a.disk_guard=False` выключает его всегда."""
    return bool(getattr(a, 'disk_guard', True)) and not float(getattr(a, 'slow_window_s', 0) or 0) > 0


def weights_cull(w: 'Watch', guard, t: float, ins: list, why: str, say_fn=say) -> bool:
    """Медленная сборка весов на running-ноде: пересадить (тот же бюджет `max_culls`, что у медленной докачки образа). Потраченное на эту ноду уходит в `banked`,
    отсчёты «running/started/ответ/веса» начинаются заново на новой ноде. False — пересаживать нельзя (нет сторожа, бюджет исчерпан, нет running-инстанса): драйвер гасит группу."""
    if guard is None or guard.culls >= guard.max_culls:
        return False
    run = [i for i in ins if i.get('state') == 'running' and i.get('id')]
    if not run:
        return False
    guard._nh()
    if not guard.take_slot():
        say_fn('сторож весов: общий бюджет пересадок на час исчерпан — гашу')
        return False
    iid = run[0]['id']
    say_fn(f'сторож весов: нода {iid[:8]} — {why} → пересаживаю (№{guard.culls + 1} из {guard.max_culls})')
    if not guard.realloc(guard.group, iid, why):
        return False
    guard.culls += 1
    node_reset(w, t)
    return True


# ---------------------------------------------------------------- общий учёт денег проб
def ledger_path() -> str:
    return os.environ.get('SALAD_PROBE_LEDGER') or os.path.expanduser('~/scout-scenes/salad-probe-spend.jsonl')


def ledger_append(rec: dict, path: str | None = None) -> str | None:
    """ОДНА строка на пробу в общий учёт (как у мешей `pool_ledger`/`money_guard`: чтобы пробы не жили вне счёта). Ошибку записи не глотаем молча — возвращаем текст."""
    p = path or ledger_path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'ts': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), **rec}, ensure_ascii=False, default=str) + '\n')
        return None
    except OSError as exc:
        return f'учёт не записан: {exc}'


def ledger_total(since: str = '', path: str | None = None) -> float:
    """Сумма `cost_usd_est` по учёту проб (с метки `since` вида 2026-11-21, включительно)."""
    p = path or ledger_path()
    total = 0.0
    try:
        for line in open(p, encoding='utf-8'):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get('ts', '')) >= since:
                total += float(r.get('cost_usd_est') or 0)
    except OSError:
        pass
    return round(total, 4)


def ledger_window(seconds: float = 86400, path: str | None = None, now: float | None = None) -> tuple[int, float]:
    """(число проб, сумма `cost_usd_est`) за последние `seconds` секунд — для общего отчёта денег (`money_guard.heartbeat`)."""
    p = path or ledger_path()
    since = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime((now if now is not None else time.time()) - seconds))
    n, total = 0, 0.0
    try:
        for line in open(p, encoding='utf-8'):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get('ts', '')) >= since:
                n += 1
                total += float(r.get('cost_usd_est') or 0)
    except OSError:
        pass
    return n, round(total, 2)


def ledger_line(seconds: float = 86400, path: str | None = None, now: float | None = None) -> str:
    """Одна строка для отчёта: «пробы Salad за сутки: N, ≈$X» (счёт проб отдельный, итог читает общий отчёт)."""
    n, usd = ledger_window(seconds, path, now)
    return f'пробы Salad за сутки: {n} шт ≈ ${usd:.2f}'


# ---------------------------------------------------------------- общий цикл пробы
@dataclass
class Spec:
    """Что знает о пробе только модель. Всё остальное делает `run_probe`."""
    prefix: str                                                    # имя группы: <prefix>-<метка>
    card: str                                                      # «RTX 5090 (32 GB)»
    model: str                                                     # для учёта денег
    jobs: list[str]
    build_body: Callable[[str, str, dict], dict]                   # (имя, class_id, auth) → тело группы
    submit: Callable[[Gateway, str, float], tuple[dict | None, dict]]    # (шлюз, ключ, t) → (cur с 'key','id','t0' или None, пояснение отказа)
    poll: Callable[[Gateway, dict, float], tuple[str, dict]]       # (шлюз, cur, t) → ('running'|'done'|'failed', запись о задании)
    preflight: Callable[[], tuple[bool, str]] | None = None        # бесплатные проверки до создания группы (допуск к весам, входные файлы)
    health_keys: tuple = ('phase', 'root_gb', 'weights', 'cuda', 'error')
    ready_keys: tuple = ('version',)
    z_keys: tuple = ()
    worker_file: str = ''                                          # код воркера пробы: ОБЯЗАТЕЛЕН — до создания группы проверяем, что он отдаёт ход задания в /health (урок b1); пусто → отказ до группы (код 3)
    allow_no_worker_check: bool = False                            # пропуск проверки хода — ТОЛЬКО для тестов драйвера с поддельным воркером; в боевой пробе не ставить
    before_job: Callable[[str, float, float], str | None] | None = None   # (следующий ключ, деньги сейчас $, потолок сейчас $) → причина планового стопа или None: --max-meshes, файл-стоп,
                                                                           # «по средней длительности не успеет до потолка», первый провал (платное не шлём впустую); стоп = 'planned:<причина>', код 0
    cuda_archs: tuple = ()                                         # архитектуры CUDA образа ('12.0',): пусто — сверка с картой не делается (урок 742)
    ordered: bool = False                                          # задания зависимы и идут строго по порядку (этапы 06→07→шов→08): повтор после сбоя шлюза — в начало очереди с паузой, не в конец
    work_type: str = ''                                            # тип работы → профиль ресурсов `rules/salad-resources.json` (T-186/1): ОБЯЗАТЕЛЕН, пусто/нет профиля → отказ до группы (код 3)
    variant: str = ''                                              # вариант профиля (`variants.<имя>`, например диск диагностики)


WARM_DIR = '~/remlab-logs/warm-nodes'


def warm_files(a, name: str) -> tuple[str, str]:
    d = os.path.expanduser(getattr(a, 'warm_dir', '') or WARM_DIR)
    return os.path.join(d, f'{name}.json'), os.path.join(d, f'{name}.lock')


def warm_lock(path: str):
    """Один прогон на тёплую ноду: flock на файле-замке (держится до конца прогона). Занято → None."""
    import fcntl
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fh = open(path, 'a')                                           # noqa: SIM115 — держим до конца прогона
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def warm_mark_used(path: str, now: float) -> None:
    """Конец прогона на тёплой ноде: записать `last_used` — от него считает простой `warm_sweep`."""
    try:
        with open(path, encoding='utf-8') as f:
            st = json.load(f)
        st['last_used'] = now
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(st, f)
    except (OSError, ValueError):
        pass


def warm_set_owner(path: str, owner: str, now: float) -> None:
    """Метка владельца в записи тёплой ноды (подхват/создание под flock): кто последним взял ноду и когда."""
    try:
        with open(path, encoding='utf-8') as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    st['owner'], st['claimed_at'] = owner, now
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(st, f)
    except OSError:
        pass


def warm_stop(warm_dir: str, name: str, stop: Callable[[str], bool], owner: str = '') -> tuple[str, str]:
    """Остановить группу, не отбирая ноду у чужого прогона (инцидент 23.11 19:43: стоп ×5 пришёлся на ноды, которые прогон р.2 в ту же минуту подхватил → его прогон завис).
    Нет записи тёплой ноды → обычная остановка. Есть → flock на .lock НЕ БЛОКИРУЯ: занято (чей-то прогон держит) → отказ; взяли → читаем метку `owner` ПОД замком: задана `owner` и она другая → отказ
    с сообщением; иначе стоп прямо под замком (подхват в этот миг ждать не будет — получит «занята»: стоп и подхват не пересекаются).
    → ('stopped' | 'failed' | 'refused', сообщение)."""
    d = os.path.expanduser(warm_dir)
    p = os.path.join(d, name + '.json')
    if not os.path.isfile(p):
        return ('stopped' if stop(name) else 'failed'), 'записи тёплой ноды нет — обычная остановка'
    lp = os.path.join(d, name + '.lock')
    fh = warm_lock(lp)
    if fh is None:
        try:
            cur = json.load(open(p, encoding='utf-8')).get('owner') or '—'
        except (OSError, ValueError):
            cur = '—'
        return 'refused', f'ОТКАЗ: нода {name} занята прогоном (замок {lp}, владелец {cur}) — не гашу'
    try:
        try:
            cur = json.load(open(p, encoding='utf-8')).get('owner') or ''
        except (OSError, ValueError):
            cur = ''
        if owner and cur != owner:
            return 'refused', f'ОТКАЗ: у ноды {name} метка владельца «{cur or "—"}», а гасит «{owner}» — чужая нода, не гашу'
        ok = bool(stop(name))
        if ok:
            try:
                os.remove(p)
            except OSError:
                pass
        return ('stopped' if ok else 'failed'), ('остановлена, «0 нод» подтверждено' if ok else 'ОСТАНОВКА НЕ ПОДТВЕРЖДЕНА')
    finally:
        fh.close()


def warm_release(warm_dir: str, owner: str, stop: Callable[[str], bool]) -> list[tuple[str, str, str]]:
    """Конец прогона `owner`: погасить ТОЛЬКО его тёплые ноды (метка владельца = он) — чтобы не простаивали до предела жизни. Ноду, которую уже подхватил другой прогон, не трогает.
    → [(группа, статус warm_stop, сообщение)]."""
    out: list[tuple[str, str, str]] = []
    d = os.path.expanduser(warm_dir)
    if not owner or not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith('.json'):
            continue
        try:
            st = json.load(open(os.path.join(d, fn), encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if st.get('owner') != owner:
            continue
        name = st.get('name') or fn[:-5]
        status, msg = warm_stop(warm_dir, name, stop, owner)
        out.append((name, status, msg))
    return out


def warm_sweep(warm_dir: str, now: float, stop: Callable[[str], bool], grace_s: float = 120.0, locked: Callable[[str], bool] | None = None) -> list[tuple[str, str, bool]]:
    """Погасить тёплые ноды, которым пора: предел жизни (`expires_at`) вышел или простой > idle_min + запас (от `last_used`; нет `last_used` — по простою не трогаем).
    ЗАЧЕМ (T-34, замер 23.11): воркер при простое/пределе жизни ВЫХОДИТ, но Salad поднимает контейнер заново (restart_policy never этого не удержал: обе ноды w0b/w1b перезапустились
    ровно через ≈20 мин простоя, uptime обнулился) — нода живёт и платит бесконечно и занимает потолок 10. Гасить надо с нашей стороны, через API.
    Занятые прогоном (flock на .lock) пропускаются. → [(группа, причина, остановлена и запись убрана)]."""
    out: list[tuple[str, str, bool]] = []
    d = os.path.expanduser(warm_dir)
    if not os.path.isdir(d):
        return out
    for fn in sorted(os.listdir(d)):
        if not fn.endswith('.json'):
            continue
        p = os.path.join(d, fn)
        try:
            with open(p, encoding='utf-8') as f:
                st = json.load(f)
        except (OSError, ValueError):
            continue
        name = st.get('name') or fn[:-5]
        lp = os.path.join(d, fn[:-5] + '.lock')
        if locked is not None:
            busy = locked(lp)
        else:
            fh = warm_lock(lp)
            busy = fh is None
            if fh is not None:
                fh.close()
        if busy:
            continue
        why = ''
        if st.get('expires_at') and now >= float(st['expires_at']):
            why = 'предел жизни воркера вышел'
        elif st.get('last_used') and st.get('idle_min') and now >= float(st['last_used']) + float(st['idle_min']) * 60 + grace_s:
            why = f'простой {(now - float(st["last_used"])) / 60:.0f} мин > {float(st["idle_min"]):.0f} мин'
        if not why:
            continue
        ok = bool(stop(name))
        if ok:
            try:
                os.remove(p)
            except OSError:
                pass
        out.append((name, why, ok))
    return out


def warm_decide(status: str | None, state: dict, image: str, now: float, min_left_s: float, ver: str | None = None, group_image: str | None = None) -> tuple[str, str]:
    """Что делать с тёплой группой по её состоянию в Salad и записи: create | adopt | restart | restart_stop | refuse (+ причина).
    adopt — нода жива, тот же образ, до предела жизни воркера (MAX_LIFETIME_S) ≥ min_left; restart — группа остановлена (воркер ушёл по простою): старт заново, образ в кэше;
    restart_stop — жива, но записи нет/мало жизни/не та: гасим и стартуем заново; refuse — чужой образ или группа в переходном состоянии.
    T-20261124-58/3: `ver` (версия воркера) и `group_image` (образ, который у группы на самом деле, из GET) — тёплую ноду ЧУЖОЙ версии не берём в любом состоянии (refuse: новая группа — только через
    ворота предела, под другим --suffix); у живой ноды без записанной версии — тоже refuse (неизвестно, какой воркер внутри). None — проверка не делается (старые вызовы)."""
    if status is None:
        return 'create', 'группы нет'
    gd, wd = image_digest(group_image or ''), image_digest(image)
    if gd and wd and gd != wd:
        return 'refuse', f'у группы другой образ ({gd[:12]}…, нужен {wd[:12]}…) — версия воркера не та: другой --suffix или погасите её (--stop-only)'
    bad_ver = bool(ver and state.get('worker_ver') and state['worker_ver'] != ver)
    bad_msg = f'у тёплой группы другая версия воркера ({state.get("worker_ver")}, нужна {ver}) — не беру: другой --suffix или погасите её (--stop-only)'
    if status in ('stopped', 'pending', 'failed'):
        if bad_ver:
            return 'refuse', bad_msg
        return 'restart', f'группа {status}: старт заново (образ в кэше Salad)'
    if status != 'running':
        return 'refuse', f'группа в состоянии «{status}» — повторите позже'
    if state.get('image') != image:
        return 'refuse', 'у живой тёплой группы другой образ — возьмите другой --suffix или погасите её (--stop-only)'
    if bad_ver:
        return 'refuse', bad_msg
    if ver and not state.get('worker_ver'):
        return 'refuse', f'у живой тёплой группы версия воркера не записана (нужна {ver}) — не беру: другой --suffix или погасите её (--stop-only)'
    if not state.get('expires_at'):
        return 'restart_stop', 'записи о сроке жизни нет — перезапуск'
    left = float(state['expires_at']) - now
    if left < min_left_s:
        return 'restart_stop', f'до предела жизни воркера {left / 60:.0f} мин < {min_left_s / 60:.0f} — перезапуск'
    return 'adopt', f'нода жива, до предела жизни {left / 60:.0f} мин'


def climb_tiers(a, once: Callable[[str], tuple]) -> int:
    """Цикл подъёма по тарифной лестнице — ОДИН на все драйверы: `once(base)` делает заход на `a.tier`/`a.suffix` → (код, итог захода). Итог с `tier_up` → тот же замер новой группой ступенью выше
    (`a.tier`/`a.suffix` меняются на месте — замыкания драйверов читают `a`); право на ступени выше снимается по выходу."""
    base = str(getattr(a, 'suffix', ''))
    tier0, renames = getattr(a, 'tier', None), 0
    try:
        while True:
            rc, s = once(base)
            if s.get('stopped_by') == 'name_conflict' and renames < NAME_TRIES:       # имя занято чужой группой (её не гасили): то же место под другим именем
                new_base = renamed_suffix(base)
                if new_base is None:                                                  # суффикс задан руками / детерминированный (loop5, --keep-warm): имя не меняем — отказ без гашения
                    say(f'имя занято (суффикс {getattr(a, "suffix", "")} задан, не выдан new_suffix) — другое не беру: по этому имени группу гасят снаружи; отказ name_conflict, чужую не трогаю')
                    return rc
                renames += 1
                old_name = getattr(a, 'suffix', '')
                base = new_base
                a.suffix = base if getattr(a, 'tier', None) == tier0 else tier_suffix(base, a.tier)
                say(f'имя занято (суффикс {old_name}) — другое: {a.suffix} (попытка {renames}/{NAME_TRIES}); чужую группу не трогаю')
                continue
            to = s.get('tier_up')
            if not to:
                return rc
            why_stop = series_stop_reason()
            if why_stop:                                                              # T-58/3: серия остановлена — новую группу не создаём (ночь 24.11: драйверы остановленной серии пересоздали группы сами)
                say(f'на {to} не поднимаюсь: {why_stop}')
                return rc
            if not s.get('stop_verified'):
                say(f'на {to} не поднимаюсь: остановка прежней группы не подтверждена')
                return rc
            grant_tier(to)
            a.tier, a.suffix = to, tier_suffix(base, to)
    finally:
        revoke_tiers()


def run_probe(a, MG, BR, spec: Spec, **kw) -> int:
    """Платная проба по профилю типа работы. Старт — на тарифе профиля (низ лестницы). Нет машин `tier_wait_min` минут → группа гасится и создаётся новая ступенью выше (`TierLadder`, `rules/salad-resources.json`
    → `tier_ladder`; тоже через ворота предела); на верху ждём. `a.tier_fallback=False` — без лестницы (прежний стоп `no_machine`).
    ВАЖНО: `a.tier`/`a.suffix` меняются на месте (замыкания `build_body` драйверов читают `a`)."""
    def once(base: str) -> tuple:
        res: dict = {}
        rc = _run_probe_once(a, MG, BR, spec, result=res, ladder_base=base, **kw)
        return rc, res.get('summary') or {}

    return climb_tiers(a, once)


def _run_probe_once(a, MG, BR, spec: Spec, gw_factory=Gateway, sleep=time.sleep, clock=time.time, slot_check=require_slot,
                    image_check=check_image, ledger=ledger_append, wait_s: float = 2400, pull_guard: Callable[[str], PullGuard] | None = None,
                    disk_guard: Callable[[str], DiskGuard] | None = None, result: dict | None = None, ladder_base: str = '',
                    gw_swap: Callable[[str, str, str], bool] | None = None, gw_take_slot: Callable[[], int] | None = None) -> int:
    """Платная проба на Salad по общему образцу. `a`: image, suffix, tier, apply, cap, probe_cap, max_min, running_min, start_min, health_min, ready_min, stall_min, stall_gb,
    job_min, out. Без `--apply` — только разбор (тело без секретов, группа НЕ создаётся)."""
    name = f'{spec.prefix}-{a.suffix}'
    series_bind(str(getattr(a, 'series', '') or ''))         # T-58/3: серия процесса — ворота и цикл видят метку стопа серии
    ver = worker_version(a.image, spec.worker_file)
    try:                                                     # профиль ресурсов — ДО всего (в т.ч. до разбора без --apply): нет профиля/чужой тариф/чужая карта → отказ
        prof = resource_profile(spec.work_type)
        refuse = tier_refusal(prof, a.tier) or card_refusal(prof, spec.card)
    except ProfileRefused as exc:
        prof, refuse = None, str(exc)
    if refuse:
        say('ОТКАЗ по профилю ресурсов:', refuse)
        say('группу НЕ создаю, денег не потрачено')
        return 3
    MG.env_from_file()
    class_id, price = gpu_class(MG, spec.card, a.tier, **_vram_kw(prof))
    if class_id is None:
        say(f'класс карты «{spec.card}» не найден у Salad (или памяти карты меньше {prof.get("min_vram_gb")} ГБ / она неизвестна) — стоп, денег не потрачено')
        return 3
    try:
        body = spec.build_body(name, class_id, MG.ghcr_auth())
        refuse = body_refusal(prof, body, spec.variant)
    except ProfileRefused as exc:
        refuse = str(exc)
    if refuse:
        say('ОТКАЗ по профилю ресурсов:', refuse)
        say('группу НЕ создаю, денег не потрачено')
        return 3
    say('версия воркера', ver, '(дайджест образа + код воркера)')
    say('группа', name, spec.card, 'тариф', a.tier, 'цена $/ч', price, 'задания', spec.jobs, f'потолок пробы ${a.probe_cap}, общий ${a.cap}')
    if not a.apply:
        safe_print(body, spec.z_keys)
        ok, why, _g = image_check(a.image, MG.ghcr_auth())
        say('образ:', why if ok else f'НЕ ГОДИТСЯ — {why}')
        if spec.preflight:                                         # те же бесплатные проверки входов, что перед платным стартом: провал в --dry = код 3 (раньше dry молча давал 0 и «готово»: круг 2, 18:59)
            ok_pf, why_pf = spec.preflight()
            say('проверки до создания (бесплатно):', why_pf)
            if not ok_pf:
                say('❗ входы не готовы — платный запуск не пройдёт; группу НЕ создаю')
                return 3
        return 0
    why_stop = series_stop_reason()
    if why_stop:
        say(f'ОТКАЗ: {why_stop} — группу НЕ создаю, денег не потрачено')
        return 4
    try:
        slot_check()
    except SlotRefused as exc:
        say(f'ОТКАЗ: {exc}')
        return 4
    if price is None:
        say('цены класса нет — стоп (деньги без цены не считаем)')
        return 2
    ok, why, image_gib = image_check(a.image, MG.ghcr_auth())
    say('образ:', why)
    if not ok:
        return 3
    bad_arch = arch_refusal(spec.card, spec.cuda_archs)
    if bad_arch:
        say('ОТКАЗ:', bad_arch)
        say('группу НЕ создаю, денег не потрачено')
        return 3
    if not spec.worker_file and not spec.allow_no_worker_check:
        say('ОТКАЗ: у пробы не указан код воркера (`Spec.worker_file`) — без него не проверить, что воркер отдаёт ход задания (урок b1: 15 мин молчания). Укажи путь к файлу воркера')
        say('группу НЕ создаю, денег не потрачено')
        return 3
    if spec.worker_file:
        bad_prog = worker_progress_refusal(spec.worker_file)
        if bad_prog:
            say('ОТКАЗ: нет живого хода задания в воркере —', bad_prog)
            say('группу НЕ создаю, денег не потрачено')
            return 3
    if spec.preflight:
        ok, why = spec.preflight()
        say('проверки до создания (бесплатно):', why)
        if not ok:
            say('группу НЕ создаю, денег не потрачено')
            return 3
    code, d = MG.api('')
    live = [g['name'] for g in d.get('items', []) if (g.get('current_state') or {}).get('status') not in ('stopped', 'failed', None) and not g['name'].startswith(SAFE_PREFIXES)]
    if live:
        say(f'живые чужие группы {live} — стоп')
        return 2
    reuse, reused = getattr(a, 'reuse', None), False
    if reuse:                                                      # готовая stopped-группа под замком (group_reuse): окружение и команда — наши; после работы stop, НЕ delete (совет 320 ❓1)
        import group_reuse as GR
        picked, why_not = GR.pick(MG, body, None if reuse == 'auto' else reuse, say_fn=say)
        if not picked:
            say(f'готовой группы нет ({why_not}) — новую НЕ создаю (встанет в очередь Salad); без --reuse — создаст новую')
            return 2
        name, reused = picked, True
        a.tier_fallback = False                                    # лестница тарифов создаёт НОВЫЕ группы — они в той же очереди
    code, g = MG.api(f'/{name}')
    keep_warm = float(getattr(a, 'keep_warm', 0) or 0)             # минут простоя до самостоятельной остановки воркера (IDLE_S); 0 — не греть между прогонами
    warm_fh, adopt, restart, warm_state_path, warm_life_s = None, False, False, '', float(getattr(a, 'warm_life_min', 120) or 120) * 60
    warm_owner = str(getattr(a, 'warm_owner', '') or f'pid{os.getpid()}')      # метка владельца тёплой ноды (loop5 — его run-id)
    if keep_warm:
        warm_state_path, lock_path = warm_files(a, name)
        warm_fh = warm_lock(lock_path)
        if warm_fh is None:
            say(f'ОТКАЗ: тёплая нода {name} занята другим прогоном (замок {lock_path})')
            return 4
        if code == 200:
            _, st0, _c0 = BR.group_state(name)
            try:
                state = json.load(open(warm_state_path, encoding='utf-8'))
            except (OSError, ValueError):
                state = {}
            gimg = ((g or {}).get('container') or {}).get('image') if isinstance(g, dict) else None
            action, why = warm_decide(st0, state, a.image, clock(), float(getattr(a, 'warm_min_left_min', 25)) * 60, ver=ver, group_image=gimg)
            if action == 'adopt':                                  # группа «running», но воркер мог уйти по простою (экземпляр остановлен) — без живого экземпляра подхватывать нечего
                _ci, ins0 = BR.instances(name)
                if not any(i.get('state') == 'running' and i.get('started') for i in (ins0 or [])):
                    action, why = 'restart_stop', 'группа running, а живого экземпляра нет (воркер ушёл по простою) — перезапуск'
            say(f'тёплая нода {name}: {action} — {why}')
            if action == 'refuse':
                warm_fh.close()
                return 2
            if action == 'restart_stop' and not stop_and_verify(BR, name):
                warm_fh.close()
                say('перезапуск тёплой ноды: остановка не подтверждена — стоп')
                return 2
            adopt, restart = action == 'adopt', action in ('restart', 'restart_stop')
    elif code == 200 and not reused:
        say(f'группа {name} уже есть — не пересоздаю молча (другая --suffix)')
        return 2
    os.makedirs(a.out, exist_ok=True)
    summary = {'group': name, 'image': a.image, 'image_gib': image_gib, 'tier': a.tier, 'price_usd_h': price, 'cap_usd': a.cap, 'probe_cap_usd': a.probe_cap,
               'work_type': spec.work_type, 'profile': prof, 'profile_basis': basis_text(prof), 'jobs': {}, 'failed': 0, 'stop_verified': False, 'stopped_by': None,
               'reused': reused, **API_COUNTERS, **(getattr(a, 'no_3d', None) or {})}      # no_3d: пропуски «ковёр — не 3D» драйвера пробы (no_3d_skipped, no_3d_by_role, no_3d_keys) — в итог прогона (T-20261210-p-kovry)
    if result is not None:
        result['summary'] = summary
    if adopt:
        ok_create, t_start, refuse = True, clock(), ''
        summary['adopted_warm'] = True
        warm_set_owner(warm_state_path, warm_owner, clock())                   # метка владельца под замком подхвата: чужой стоп/освобождение теперь видит, чья нода
        say(f'тёплая нода {name} подхвачена — прогрева нет')
        holder_do('write', name)                                               # новый держатель — этот процесс (старая метка «тёплая» снимается)
    else:
        ok_create, t_start, refuse = create_and_start(MG, BR, name, body, say, sleep, clock, wait_s, counters=summary, existing=restart or reused)
        if ok_create and keep_warm:
            os.makedirs(os.path.dirname(warm_state_path), exist_ok=True)
            json.dump({'name': name, 'image': a.image, 'worker_ver': ver, 'started_at': t_start, 'expires_at': t_start + warm_life_s, 'idle_min': keep_warm, 'owner': warm_owner, 'claimed_at': clock()},
                      open(warm_state_path, 'w', encoding='utf-8'))
    if not ok_create:
        if warm_fh is not None:
            warm_fh.close()
        summary['stopped_by'] = refuse
        ok_stop = True if refuse.startswith('group_failed') else (stop_and_verify(BR, name) if refuse.startswith(('start_http', 'create_wait')) else summary.get('orphan_stop_verified', True))   # create отказал, но группа была видна (504) — её уже погасили в create_and_start
        summary['stop_verified'] = ok_stop
        json.dump(summary, open(os.path.join(a.out, f'summary-{name}.json'), 'w'), ensure_ascii=False, indent=1, default=str)
        say('ИТОГ', json.dumps({k: summary.get(k) for k in ('group', 'stopped_by', 'stop_verified', *API_COUNTERS)}, ensure_ascii=False))
        return 1
    w = Watch(t_start, price, a.probe_cap, a.cap, a.max_min, a.running_min, a.start_min, a.health_min, a.ready_min, a.stall_min, a.stall_gb)
    w.slow_window_s = float(getattr(a, 'slow_window_s', 0) or 0)
    w.slow_gb_min = float(getattr(a, 'slow_gb_min', 2.0) or 2.0)
    ladder = None                                                      # тарифная лестница: нет машин → ступень выше (подхваченной тёплой ноде не нужна — она уже running)
    if getattr(a, 'tier_fallback', True) and not adopt:
        base = ladder_base or a.suffix
        ladder = TierLadder(a.tier, price, t_start, tier_climb_check(MG, spec.card, prof, name, lambda tier: f'{spec.prefix}-{tier_suffix(base, tier)}', [a.probe_cap, a.cap]), say, name=name)
    guard = (pull_guard or PullGuard)(name) if getattr(a, 'pull_guard', True) else None      # --no-pull-guard выключает (a.pull_guard=False)
    dguard = (disk_guard or (lambda n: DiskGuard(n, min_gb_min=float((prof.get('expect') or {}).get('weights_gb_min_min') or DISK_MIN_GB_MIN))))(name) if disk_guard_wanted(a) else None
    if guard is not None:
        guard.configure(image_gib)                                                           # норма докачки — от размера образа (ожидаемое × 2,5), не константы мешей
    dep_guard = DeployGuard.from_rules(None, t_start)                  # группа в deploying без ноды дольше N мин → стоп и повторный старт через ворота (T-20261125-58/5)
    gone = StoppedOutside()
    gone.reset()                                                       # свой /start уже был: не поднялась за NEVER_UP_S — выходим
    gw = None
    streak = 0
    busy_waits = 0
    post_tries: dict = {}                                              # ключ → сколько раз уже повторён после POST без ответа/5xx шлюза (потолок — gateway_post.requeue_max)
    gw_rules = gateway_post_rules()
    gw_series, gw_swaps = 0, 0                                         # серий повторов шлюза на ТЕКУЩЕЙ ноде без принятого задания; пересадок нод из-за шлюза за пробу (T-20/2)
    last_job_look = 0.0
    stall = JobStall(getattr(a, 'stuck_min', STUCK_MIN))
    lost_obs, node_restarts = 0, 0
    silence = SilenceGuard(float(getattr(a, 'silence_min', 10) or 0), clock())
    pending = list(spec.jobs)
    cur = None
    last_say = 0.0
    last_ins: list = []
    last_h: tuple = (None, {})
    seen_ev = 0
    finished_ok = False                                                # тёплую ноду оставляем ТОЛЬКО при чистом конце цикла заданий (любой иной выход — гасим с проверкой)
    beat = node_beat()                                                 # внешние часы ноды (node_clock): срок жизни — от выдачи машины
    try:
        while True:
            t = clock()
            why_stop = series_stop_reason()
            if why_stop:                                                   # T-58/3: стоп серии — гашу свои группы с проверкой «0 нод» и выхожу сам (finally ниже); новых групп не создаю
                say(f'!! {why_stop} — гашу {name} и выхожу')
                summary['stopped_by'], summary['planned_reason'] = 'planned', f'series_stop: {why_stop}'
                break
            code_g, st, _cnt = BR.group_state(name)
            _, ins = BR.instances(name)
            last_ins = ins
            if gone.step(t, st, code_g):
                say(f'!! группа {name} {gone.slovami(st)} — ждать нечего, выхожу')
                summary['stopped_by'] = 'stopped_outside'
                break
            if guard is not None and w.run_since is None and guard.step(t, ins):       # образ качается слишком медленно → пересадка (бесплатно: до running не списывается)
                w.last_cull = t
                summary['pull_culls'] = guard.culls
            if guard is not None and guard.give_up and w.run_since is None:
                say(f'!! {guard.give_up} — гашу')
                summary['stopped_by'] = 'pull_slow'
                break
            if dep_guard.step(t, st, ins, w.run_since):
                n_dep = dep_guard.restarts + 1
                say(f'!! группа {name} {dep_guard.waited_min(t):.0f} мин в deploying, Salad не выдал машину (правило deploy_guard: {dep_guard.after_s / 60:.0f} мин) — гашу и стартую снова через ворота счёта (№{n_dep} из {dep_guard.max_restarts}, $0)')
                summary['deploy_restarts'] = n_dep
                summary.setdefault('deploy_waits_min', []).append(round(dep_guard.waited_min(t), 1))
                if not stop_and_verify(BR, name):
                    say('!! остановка не подтверждена — повторный старт не делаю, гашу')
                    summary['stopped_by'] = 'deploy_stop_unverified'
                    break
                ok_r, _t_new, why_r = create_and_start(MG, BR, name, body, say, sleep, clock, wait_s, counters=summary, existing=True)
                if not ok_r:
                    say(f'!! повторный старт не прошёл ({why_r}) — гашу')
                    summary['stopped_by'] = why_r
                    break
                dep_guard.restarted(clock())
                gone.reset()
                w.last_cull = clock()                                      # «нода не выдана» (running_min) считаем заново, как после пересадки
                continue
            lost_obs, node_restarts, lost_act = node_lost_step(w, t, ins, lost_obs, cur, pending, int(getattr(a, 'max_node_restarts', 3)), node_restarts)
            if lost_act == 'restart':
                say(f'!! нода пропала у прогретой группы (Salad перезапустил экземпляр, перезапуск №{node_restarts}) — прерванное задание в начало очереди, жду новую ноду')
                if cur is not None:
                    summary['jobs'].pop(cur['key'], None)
                    summary.setdefault('interrupted', []).append(cur['key'])
                cur = None
                gw = None
                last_h = (None, {})
                seen_ev = len(w.events)
                summary['node_restarts'] = node_restarts
            elif lost_act == 'stop':
                say(f'!! нода пропала снова — перезапусков уже {node_restarts} — гашу')
                summary['stopped_by'] = 'node_lost'
                break

            if dguard is not None and w.run_since is not None and w.ready_at is None:           # платная фаза докачки весов: медленный диск → пересадка, потом стоп
                if dguard.step(t, w.gb_hist, ins):
                    w.gb_hist.clear()
                    summary['disk_culls'], summary['disk_slow_rates'] = dguard.culls, dguard.rates
                if dguard.give_up:
                    say(f'!! {dguard.give_up}')
                    summary['stopped_by'] = 'disk_slow'
                    break
            q_min = silence.step(t, sum(1 for v in summary['jobs'].values() if v.get('status') == 'done'), w.ready_at, node_restarts)
            if q_min:
                i0 = ins[0] if ins else {}
                say(f'!! ТИШИНА {q_min:.0f} мин: готовых заданий нет · группа {st} · экземпляр {i0.get("state")}{pull_txt(i0)} started={i0.get("started")} ready={i0.get("ready")} '
                    f'· в очереди {len(pending)} · ≈${w.cost(t):.2f} — разбор (P-039): лог ноды, причина, решение')
                summary['silence_alerts'] = summary.get('silence_alerts', 0) + 1
            if ladder is not None:
                if ladder.step(t, ins, w.run_since):
                    summary['stopped_by'], summary['tier_up'] = 'tier_wait', ladder.to
                    break
                if ladder.give_up:
                    summary['stopped_by'] = 'no_machine'
                    break
                if ladder.holding:
                    w.last_cull = t                                    # машины нет — ждёт лестница, а не сторож «нода не выдана» (на верху ждём дальше)
            why, detail = w.money_time(t, ins)
            beat(w.run_since is not None)
            summary['cost_usd_est'] = round(w.cost(t), 3)
            if why:
                say(f'!! стоп по причине «{why}» ({detail}) — гашу')
                summary['stopped_by'] = why
                break
            if t - last_say >= 60:
                last_say = t
                holder_do('beat', name)                            # пульс держателя раз в минуту, вместе со строкой журнала
                i0 = ins[0] if ins else {}
                hc, hb = last_h
                hs = {k: hb.get(k) for k in spec.health_keys if isinstance(hb, dict) and k in hb}
                say(f'мин: группа {st} · экземпляр {i0.get("state")}{pull_txt(i0)} started={i0.get("started")} ready={i0.get("ready")} · ≈${summary["cost_usd_est"]:.2f} из ${w.cap_now()} · /health {hc} {json.dumps(hs, ensure_ascii=False)[:300]}')
            if w.run_since is not None and gw is None:
                dns = ((MG.api(f'/{name}')[1].get('networking') or {}).get('dns') or '')
                if dns:
                    gw = gw_factory(f'https://{dns}', os.environ['SALAD_API_KEY'])
                    gw.counters = summary                                          # post_job кладёт сюда retries_post
                    summary['gateway'] = dns
                    say('шлюз группы получен')
            if gw is not None and w.ready_at is None:
                c, h = gw.call('GET', '/health', timeout=20)
                last_h = (c, h)
                why, detail = w.health(t, ins, c, h)
                if why == 'weights_slow' and weights_cull(w, guard, t, ins, detail, say):
                    gw = None                                              # новая нода — новый шлюз, отсчёт заново
                    last_h = (None, {})
                    summary['weights_culls'] = guard.culls
                    why = None                                             # пересадили — дальше обычный шаг цикла (пауза в конце)
                if why:
                    say(f'!! {detail} — гашу')
                    summary['stopped_by'] = why
                    break
                if w.ready_at is not None:
                    summary['health'] = {k: h.get(k) for k in spec.ready_keys + ('offload', 'sparse') if k in h}
                    say(f'нода готова: t+{t - t_start:.0f} с от /start', summary['health'])
            elif gw is None or w.ready_at is None:
                why, detail = w.health(t, ins, None, None)
                if why:
                    say(f'!! {detail} — гашу')
                    summary['stopped_by'] = why
                    break
            for k, v, msg in w.events[seen_ev:]:
                summary[k] = v
                if msg and msg != 'ready':
                    say(msg)
            seen_ev = len(w.events)
            if w.ready_at is not None:
                held = False                                                     # before_job вернул HOLD: задание пока не шлём (ждём решения, нода прогрета)
                if cur is None and pending and spec.before_job:
                    why_plan = spec.before_job(pending[0], w.cost(t), w.cap_now())
                    held = why_plan == HOLD
                    if why_plan and not held:
                        say(f'новые задания не отправляю: {why_plan} — гашу')
                        summary['stopped_by'] = 'planned' if not str(why_plan).startswith('!') else str(why_plan)[1:]       # «!причина» — аварийный стоп (код 1), иначе плановый
                        summary['planned_reason'] = str(why_plan)
                        break
                if cur is None and pending and not held:
                    k = pending.pop(0)
                    cur, info = spec.submit(gw, k, t)
                    if cur is not None:
                        gw_series = 0                                          # шлюз принял задание — нода здорова, серии считаем заново
                    if cur is None and info.get('http') == 429:
                        # «занят»: нода ещё считает прежнее задание (p4 21.11: Сакура получила 429 и сожгла серию провалов, пока комод считался) — не провал: ключ в начало очереди, ждём
                        pending.insert(0, k)
                        busy_waits += 1
                        if busy_waits in (1, 6) or busy_waits % 30 == 0:
                            say(f'задание {k}: нода занята (429) — жду, не провал (ожидание №{busy_waits})')
                    elif (cur is None and (info.get('post') or {}).get('worker_saw_job') is False
                          and (gw_series := gw_series + 1) and gateway_node_swap(w, t, ins, name, gw_series, gw_swaps, gw_rules, gw_swap, gw_take_slot)):
                        # потолок повторов на ноду исчерпан (`gateway_post.node_series_max`): нода в отказ, задание — в начало очереди на свежую ноду, его счёт повторов — заново
                        gw_swaps += 1
                        gw_series = 0
                        summary['gateway_swaps'] = gw_swaps
                        summary.setdefault('post_timeouts', []).append({'key': k, 'swapped': True, **(info.get('post') or {})})
                        post_tries.pop(k, None)
                        pending.insert(0, k)
                        cur = None
                        gw = None
                        last_h = (None, {})
                        seen_ev = len(w.events)
                    elif cur is None and (info.get('post') or {}).get('worker_saw_job') is False and post_tries.get(k, 0) < int(gw_rules.get('requeue_max', 1)):
                        # POST без ответа/5xx шлюза и воркер задание не видит (T-178 22.11): не провал — повтор той же ноды (до `gateway_post.requeue_max`, по умолчанию 1).
                        # Независимые задания — в конец очереди; зависимые по порядку (`spec.ordered`, этапы 06→07→шов→08) — в НАЧАЛО с паузой: иначе следующий этап берёт пустой вход и жжёт серию отказов (T-220/1 23.11)
                        post_tries[k] = post_tries.get(k, 0) + 1
                        summary.setdefault('post_timeouts', []).append({'key': k, **(info.get('post') or {})})
                        if spec.ordered:
                            pause = float(gw_rules.get('requeue_pause_s', 0) or 0)
                            say(f'задание {k}: POST без ответа — повтор {post_tries[k]} в начале очереди после паузы {pause:.0f} с (этапы по порядку)')
                            if pause > 0:
                                sleep(pause)
                            pending.insert(0, k)
                        else:
                            pending.append(k)
                            say(f'задание {k}: POST без ответа — ' + ('один повтор' if post_tries[k] == 1 else f'повтор {post_tries[k]}') + ' в конец очереди')
                    elif cur is None:
                        post_i = info.get('post') or {}
                        gw_down = post_i.get('reason') == 'gateway_503' or info.get('http') in GATEWAY_CODES or post_i.get('code') in GATEWAY_CODES
                        cascade = bool(info.get('nothing_to_send')) and summary.get('gateway_refused', 0) > 0     # следующий этап без входа из-за отказа шлюза выше — не отдельный провал
                        if gw_down:
                            summary['gateway_refused'] = summary.get('gateway_refused', 0) + 1
                        elif not cascade:
                            streak += 1                                  # ошибка шлюза (502/503/504/52x) — не отказ задания и не отказ набора: серию не копим, нода гасится потолком/временем
                        summary['jobs'][k] = {'status': 'not_accepted', **info}
                        say(f'задание {k}: не принято', str(info)[:160] + (' [шлюз — в серию отказов не идёт]' if gw_down or cascade else ''))
                elif cur is not None:
                    if t - last_job_look >= 60:                   # ход задания из /health воркера (kit_worker State.job): какой шаг, сколько идёт — видно, считает или завис
                        last_job_look = t
                        hc, hb = gw.call('GET', '/health', timeout=20)
                        jv = (hb or {}).get('job') if hc == 200 else None
                        if jv:
                            say(f'ход задания {cur["key"]}: шаг «{jv.get("step")}» {jv.get("step_s")} с, всего {jv.get("elapsed_s")} с, GPU {jv.get("gpu_util")} % / {jv.get("gpu_mem_mb")} МБ, ядер CPU {jv.get("cores_now")}; '
                                f'строка: {jv.get("line")}; пройдено {jv.get("done")}')
                        elif hc == 200:
                            say(f'ход задания {cur["key"]}: /health.job пуст — воркер не отдаёт ход (урок b1)')
                        why_stuck = stall.step(t, jv)
                        if why_stuck:
                            say(f'!! {why_stuck} — гашу')
                            summary['jobs'][cur['key']] = {'status': 'stuck', 'error': why_stuck}
                            summary['stopped_by'] = 'job_stuck'
                            break
                    status, info = spec.poll(gw, cur, t)
                    if status == 'running' and a.job_min and t - cur['t0'] > a.job_min * 60:       # job_min=0 (по умолчанию) — задание живёт до потолка пробы; срезать только явным --job-min
                        status, info = 'failed', {'status': 'timeout'}
                        say(f'задание {cur["key"]}: дольше {a.job_min} мин — снимаю')
                    if status == 'done':
                        summary['jobs'][cur['key']] = {'status': 'done', 'wall_s': round(t - cur['t0'], 1), **info}
                        say(f'задание {cur["key"]}: ГОТОВО за {t - cur["t0"]:.0f} с', json.dumps(info.get('metrics') or {}, ensure_ascii=False)[:400])
                        w.first_done = True
                        streak = 0
                        cur = None
                    elif status == 'failed':
                        streak += 1
                        summary['jobs'][cur['key']] = {'status': info.get('status', 'failed'), **{k: v for k, v in info.items() if k != 'status'}}
                        if info.get('status') != 'timeout':
                            say(f'задание {cur["key"]}: ОШИБКА', info.get('error') or info.get('status'))
                        cur = None
                summary['failed'] = sum(1 for v in summary['jobs'].values() if v.get('status') != 'done')
                max_streak = int(getattr(a, 'fail_streak', 2) or 2)                # сколько отказов подряд до стопа (по умолчанию 2; пакет — --fail-streak 3)
                if streak >= max_streak:
                    summary['stopped_by'] = 'fail_streak'
                    say(f'!! {max_streak} задания подряд не удались — гашу (чинить в коде)')
                    break
                if cur is None and not pending:
                    gw503 = any(v.get('reason') == 'gateway_503' for v in summary['jobs'].values())        # шлюз не принял ноду за все паузы при живом /health (T-20261123-04/1) — причина названа, не «первое упало»
                    summary['stopped_by'] = 'done' if w.first_done and summary['failed'] == 0 else (('gateway_503' if gw503 else 'first_failed') if not w.first_done else 'done_with_failures')
                    finished_ok = summary['stopped_by'] in ('done', 'done_with_failures')
                    break
            sleep(10)
    finally:
        if keep_warm and finished_ok:
            summary['stop_verified'] = False
            summary['kept_warm'] = {'idle_min': keep_warm, 'worker_stops_itself_after_idle': False, 'needs_sweep': True}
            if warm_state_path:
                warm_mark_used(warm_state_path, clock())
            holder_do('mark_warm', name, min(t_start + warm_life_s, clock() + keep_warm * 60) + 600)   # намеренно тёплая: держатель — метка, гасит sweep (+10 мин запаса)
            say(f'тёплая нода {name} ОСТАВЛЕНА на {keep_warm:.0f} мин простоя: воркер при простое только выходит, а Salad поднимает его снова — гасит `stage_trial.py --sweep-warm` '
                f'(loop5.sh --warm-sweep, он же в начале каждого круга); погасить сразу: stage_trial.py --stop-only --suffix {a.suffix}')
        else:
            summary['stop_verified'] = stop_and_verify(BR, name)
            if keep_warm and warm_state_path:
                try:
                    os.remove(warm_state_path)
                except OSError:
                    pass
        if warm_fh is not None:
            warm_fh.close()
        summary['last_instances'] = last_ins
        summary['last_health'] = {'http': last_h[0], 'body': {k: v for k, v in (last_h[1] or {}).items() if k != 'weights'} if isinstance(last_h[1], dict) else None}
        summary['running_s'] = round((clock() - w.run_since), 1) if w.run_since is not None else 0.0
        summary['cost_usd_est'] = round(w.banked + cost_usd(summary['running_s'], price), 3)       # banked — деньги пересаженных/перезапущенных нод (без них ИТОГ и журнал занижали расход)
        json.dump(summary, open(os.path.join(a.out, f'summary-{name}.json'), 'w'), ensure_ascii=False, indent=1, default=str)
        if dguard is not None:
            summary['disk_culls'], summary['disk_slow_rates'] = dguard.culls, dguard.rates
        warn = ledger({'group': name, 'model': spec.model, 'work_type': spec.work_type, 'profile_basis': basis_text(prof), 'profile': prof, 'card': spec.card, 'tier': a.tier, 'image': a.image, 'running_s': summary['running_s'], 'price_usd_h': price,
                       'cost_usd_est': summary['cost_usd_est'], 'stopped_by': summary['stopped_by'], 'stop_verified': summary['stop_verified'],
                       'jobs_done': sum(1 for v in summary['jobs'].values() if v.get('status') == 'done'), 'jobs_failed': summary['failed'], 'driver': 'kit_driver'})
        if warn:
            say('!!', warn)
        say('ИТОГ', json.dumps({k: summary.get(k) for k in ('group', 'stopped_by', 'stop_verified', 'failed', 'running_s', 'cost_usd_est', *API_COUNTERS)}, ensure_ascii=False))
    return 0 if (summary['stop_verified'] or summary.get('kept_warm')) and summary['stopped_by'] in ('done', 'planned') and not summary['failed'] else 1
