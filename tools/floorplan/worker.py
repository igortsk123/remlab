#!/usr/bin/env python3
"""Воркер DEV пробы для агентов (план agent-trial-01-upload-grey-tour, T-B): сам ходит на прод по HTTPS.

Цикл: предохранитель → POST /api/trial/worker/claim → GET …/<id>/input (файл) → `pipeline.py job` отдельным процессом
(PDF → PNG, VLM, стенд под heavy_slot) → конвейер мебели `conveyor.py` (версии страницы 1 → 2 → 3 на POST …/bundle; выключить —
TRIAL_FURNISH=0) → POST …/result; heartbeat сразу после claim, сразу при смене шага и не реже
раза в 10 с (шаг из `<папка>/stage`, деньги из `<папка>/spent`; время шага прод метит только по heartbeat). Заданий одновременно — ПУЛ (ниже). Ошибка → POST …/fail {code, retryable}. 409 на любой ручке — аренда потеряна: процесс
стенда снимается, задание доделает тот, кто его забрал.
«Обустроить» (Р1): claim с `rebuilds: true` (при TRIAL_FURNISH) может вернуть `rebuild` вместо `job` — пересборка страницы готового
задания по кнопке агента (`process_rebuild` → `conveyor.Rebuild`: одна итоговая версия на …/rebuild/publish, аренда — …/rebuild/heartbeat,
сбой — …/rebuild/fail). Сервер ставит пересборки раньше новых загрузок, но не больше квоты подряд, пока загрузка ждёт.

Предохранитель (задание не брать, но отмечаться «жив» — claim с paused:true): MemAvailable < 3 ГБ; в общей очереди
тяжёлых ждут ≥ 2 класса пробы и выше (`tools/ops/heavy_slot.py:waiting`; наши обычные прогоны не в счёт — T-20261110-29); 3 сбоя подряд по нашей вине → пауза 10 мин; /api/health прода
не 200. Причина — только в журнал DEV (в базе её нет — поправка Codex 09.11).

Пул (T-20261202-9; владелец TG 3257–3266: «сколько угодно страниц одновременно», «потолок не 10, а по памяти и лимитам»): один процесс ведёт СКОЛЬКО ТЯНЕТ машина —
каждое взятое задание/пересборка идёт в своём потоке (своя папка, аренда, heartbeat, процесс стенда). Взять ещё одно можно, пока k < N, где N = min(по ОЗУ, по запасу
учёток, TRIAL_POOL_MAX): по ОЗУ — свободно сверх TRIAL_MEM_MIN_GB хватает на (k+1) листов по TRIAL_POOL_MB_NA_LIST (600 МБ; пик стенда C 0,43 ГБ, RSS 0,48; запас — и на
уже идущие, они ещё растут); по учёткам (путь Этажей) — сколько чтений ещё выдержат учётки до порога окна (`TRIAL_ETAZHI_FIVE_PAUSE`), по TRIAL_POOL_PCT_NA_CHTENIE (0,5 % на чтение у учётки с ёмкостью 1; делится на `emkost_5ch` учётки из rules/uchetki.json — у pakardev 4 → 0,125 %) на чтение.
Потолка нет по умолчанию; TRIAL_POOL_MAX — аварийный выключатель (1 — как раньше: по одному, прямо в потоке цикла). Не хватает — claim с paused, задание ждёт в очереди сервера.
Остановка службы — все задания назад в очередь без траты попытки (`why == 'stop'`). Строка журнала на каждое взятие: «пул k/N, ОЗУ свободно X ГБ».

Окружение: TRIAL_WORKER_TOKEN (обязателен; юнит берёт его из ~/.config/remlab/env), TRIAL_API_URL
(https://remont-lab.online), TRIAL_WORKER_ID (dev-<хост>), TRIAL_WORK_DIR (~/remlab-logs/trial), TRIAL_JOB_TIMEOUT_S (900),
TRIAL_MEM_MIN_GB (3), TRIAL_DEV_KEEP_HOURS (24 — рабочие папки заданий с файлом владельца; потом удаляются),
TRIAL_FP_CACHE (кэш analyze стенда, по умолчанию нет).
TRIAL_WORKER_LANE=partner — отдельный запуск для заданий партнёров API (план partner-api-01, ❓331, TG 4944): та же программа и снимок, имя только
`papi-…` (TRIAL_WORKER_ID), берёт только задания партнёров (сервер, `lib/partner-api/lane.ts`), без пересборок, фона мебели и фото тура (ступень 1 —
партнёру чертёж). Пусто или `try` — прежний воркер /try.
TRIAL_WORKER_LANE=reserve — запасной исполнитель вне дома (Z195-Э3, cpu1; имя только `rezerv-…`): сервер отдаёт ему задания людей и партнёров, только когда дом отключён
(`lib/partner-api/lane.ts: reservePick`), а читает он по API — подписочных учёток там нет, в окружении чтения стоит `TRIAL_DOM_MOLCHIT=1` (online — сразу API по потолку, queue — с 23-го часа).
Только путь Этажей (`TRIAL_READER=etazhi`), без пересборок, фона мебели и фото тура; прогоны — в свою подпапку `reserve-runs`.
Путь чтения (T-try-etazhi-1, ADR-0498): TRIAL_READER=legacy|etazhi (умолчание legacy — прежний `pipeline.py`). etazhi — чтение путём Этажей из снимка
(`try_etazhi.py job`: проверка SHA256SUMS снимка перед каждым заданием, агент Opus по подписке, сторож, переходник в result.json); первый проход —
только стены, фото тура нет; из пересборок — только `edit` (`etazhi_edit.EtazhiEdit`): правка окон и дверей владельца (С4 — одна версия «стены и
проёмы», затем план с правками для 3D, `send_edited_plan`) и «Подтвердить планировку» (`confirm`) → мебель гостиной и спален (T-try-mebel-etazhi,
TG 2362; TRIAL_ETAZHI_FURNISH=0 — откат: подтверждение без мебели; =2 — мебель по ответу нейросети, `opus_mebel_tur.py`, T-20261209-04); TRIAL_ETAZHI_SNAP — снимок (по умолчанию ZHIVOY), TRIAL_ETAZHI_DAY_CAP — прогонов агента в сутки на всю /try (100; стоп
недели снят, TG 1963/1966), TRIAL_ETAZHI_TIMEOUT_S (2400), TRIAL_ETAZHI_PY (питон раннера снимка).
С1 (план try-skvoznoy-02): сервер с экраном Э2 шлёт в claim `komnaty` → фаза `komnaty` (таблица комнат → POST …/komnaty, задание ЖДЁТ «Далее»,
агент не зовётся); после «Далее» — `build` в той же папке с журналом правок. В конце задания (готово или сбой) — шаги вызовов на POST …/trace
(generation_runs), копия фактуры в TRIAL_FAKTURA_DIR (~/remlab-logs/try-faktura/<id>/), план агента — POST …/<id>/plan (кнопка 3D).

  python tools/floorplan/worker.py            # цикл (так запускает юнит remlab-trial-worker.service)
  python tools/floorplan/worker.py --check    # настройки (без токена) и предохранитель сейчас; заданий не берёт
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'ops'))
sys.path.insert(0, str(HERE))
import conveyor  # noqa: E402 — стадии мебели после стен
import zamer_stadij  # noqa: E402 — замер «стадия → секунды» в папку задания (Z183-zamer)
import try_trace  # noqa: E402 — запись шагов /try и копия фактуры (С1)
import istochnik  # noqa: E402 — откуда ответ чтения: запись/кэш пакет партнёра не списывают (Z195-Э2, TG 611)
import vyzyvalshchik  # noqa: E402 — сроки online/queue: режим и возраст задания → окружение чтения (Z195-Э1)
from conveyor import child_failure  # noqa: E402

VERSION = 'trial-worker/1'
POVTOR = 'TRIAL_POVTOR_ZAPISI'   # = povtor_zapisi.PEREM: повтор записи стенда (Z101); на проде переменной нет — всё как было
INSTANCE = uuid.uuid4().hex   # номер ЭТОГО запуска: при TRIAL_WORKER_SINGLE=1 сервер пускает один живой запуск на workerId (Z101)
TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{22}$')       # = lib/token.ts:TOKEN_RE — id задания (и имя папки)
EXT = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp', 'image/avif': '.avif', 'application/pdf': '.pdf'}


FON_RULES = HERE / 'etazhi' / 'rules' / 'fon-try.json'


def fon_rule(name: str, path: Path | None = None) -> bool:
    """Выключатель `etazhi/rules/fon-try.json → <name>` (Z30): файла нет, он битый или значение не `true` — ВЫКЛ (откат — прежний путь «Подтвердить → мебель»)."""
    try:
        return json.loads((path or FON_RULES).read_text(encoding='utf-8')).get(name) is True
    except (OSError, ValueError, AttributeError):
        return False


INPUT_MAX = 15 * 1024 * 1024
STAGES = ('raster', 'labels', 'walls', 'repair', 'verify', 'redraw', 'export')   # verify/redraw — второй проход (T-20261205-27; = contracts/trial.ts:trialStage)
# = contracts/trial.ts:trialRebuildFailCode — коды сбоя пересборки «Обустроить»
REBUILD_CODES = ('stale', 'timeout', 'pipeline_error', 'internal', 'waiting_capacity', 'nothing_to_furnish', 'source_gone', 'no_match',
                 'cache_miss', 'edits_conflict', 'regress',   # последние три — «перечитать планировку» (T-20261111-02)
                 'pozzhe', 'otkaz_vne', 'zhurnal', 'model', 'sbor')   # «Поправить рамкой» (= contracts/trial-dorabotka-worker.ts:OBLAST_FAIL_CODES)
CLAIM_READ_MAX = 24 * 1024 * 1024    # claim `reparse` несёт и точные байты версии (≤ 8 МБ, экранированные в JSON) — как `reissue.READ_MAX`
USER_CODES = {'pdf_unreadable', 'unsupported', 'too_large', 'no_plan', 'not_plan', 'budget'}   # вина файла, не DEV: в серию сбоев не идут (not_plan — «это не план», T-try-ne-plan)
CODE_FALLBACK = {'read_timeout': 'timeout'}   # новый код отказа → прежний, если сайт отвечает 400 (контракт ещё не выложен; T-20261130-chtenie-10min)
PREVIEW_FILE = 'source.webp'         # = pipeline.PREVIEW_NAME
SOURCE_MAX = 3 * 1024 * 1024         # = lib/trial/storage.ts:PREVIEW_MAX_BYTES
KOMNATY_EKRAN = 'komnaty-ekran.json'  # = try_etazhi.EKRAN_FILE: экран Э2 (С1) — задание ждёт «Далее»
KOMNATY_KEEP_DAYS = 30               # папку ждущего «Далее» держим, пока жив файл задания на проде (`trialFileHours`): правки — к её номерам строк
PLAN_MAX = 2_000_000                 # план агента для «Посмотреть в 3D» (planwalk, Э4): = TRIAL_PLAN_MAX сервера (contracts/trial.ts), больше — не шлём
POTOLOK_EVERY_S = 30                 # статус суточного потолка и сторож 90 % — не чаще раза в 30 с
BASE_MAX = 9 * 1024 * 1024              # версия страницы-основа пересборки (Z30 Ф2б): потолок данных тура 8 МБ с запасом


def log(msg: str) -> None:
    print(time.strftime('%Y-%m-%d %H:%M:%S'), msg, flush=True)


_STREAK_LOCK = threading.Lock()


class NetError(Exception):
    pass


@dataclass
class Cfg:
    url: str = 'https://remont-lab.online'
    token: str = ''
    worker_id: str = ''
    base: Path = Path('~/remlab-logs/trial').expanduser()
    poll_s: float = 2.0
    heartbeat_s: float = 10.0
    # окно терпения (директор 23.12, сбой 07:36: DNS мигнул — задание потеряло аренду). Аренда на сервере — 60 с (`TRIAL_LEASE_SEC`), удар раз в 10 с;
    # запрос удара жил до 30 с, а разрешение имени в этот срок не входило — два зависших удара съедали аренду. Теперь: удар — не дольше heartbeat_http_s
    # (по часам, включая DNS), после сбоя сети повтор через heartbeat_retry_s (не через 10 с), сбой сети задание НИКОГДА не снимает (только 409 от сервера);
    # heartbeat_patience_s — когда писать в журнал «не проходит уже N с» (аренда истекает за 60 с)
    heartbeat_http_s: float = 8.0
    heartbeat_retry_s: float = 3.0
    heartbeat_patience_s: float = 45.0
    stage_poll_s: float = 0.25                     # как часто смотреть `<папка>/stage`: смена шага → heartbeat сразу
    job_timeout_s: float = 900.0
    mem_min_gb: float = 3.0
    heavy_wait_max: int = 2
    # пул (T-20261202-9): сколько заданий одновременно. None — без потолка (так включает боевой воркер, `from_env`); 1 — по одному прямо в потоке цикла
    # (прежний порядок: умолчание конструктора и аварийный выключатель TRIAL_POOL_MAX=1). N на каждом взятии — по ОЗУ и запасу учёток (`pool_limit`)
    pool_max: int | None = 1
    pool_mb: float = 600.0                          # ОЗУ на один лист, МБ (TRIAL_POOL_MB_NA_LIST)
    # % пятичасового окна учётки (ёмкость 1 = algor) на одно чтение агентом (TRIAL_POOL_PCT_NA_CHTENIE); на учётку делится на её `emkost_5ch`.
    # Замер 17.12 по журналу лимитов algor: полное 5-часовое окно ≈ 11,7 % недели (64 окна), планировка ≈ 35 тыс. токенов ×1,3 → 0,05 % недели ≈ 0,4 % окна; владелец TG 6618: «0,5» (было 3).
    pool_pct: float = 0.5
    fail_streak: int = 3
    fail_pause_s: float = 600.0
    health_every_s: float = 30.0
    keep_hours: float = 24.0
    vlm_keep_days: float = 30.0
    http_timeout: float = 30.0
    kill_grace_s: float = 10.0
    retry_s: float = 2.0
    meminfo: str = '/proc/meminfo'
    an_cache: str | None = None
    pipeline: list = field(default_factory=lambda: [sys.executable, str(HERE / 'pipeline.py')])
    # конвейер мебели после стен (`conveyor.py`): версии данных страницы 1 → 2 → 3, потом `done`
    furnish: bool = True
    python: str = sys.executable
    scenes_root: Path = Path(os.environ.get('TRIAL_SCENES_ROOT') or '~/scout-scenes/trial').expanduser()
    living_timeout_s: float = 1800.0             # с ожиданием общей очереди тяжёлых
    bedroom_timeout_s: float = 1800.0
    bundle_timeout_s: float = 180.0
    bundle_max_bytes: int = conveyor.BUNDLE_MAX_BYTES
    stage_cmds: dict | None = None               # тесты: свои команды стадий; None — настоящие скрипты
    # готовые снимки карточек комнат после итоговой версии (`cards.spawn`, T-20261112-29); по умолчанию выкл. — тесты не зовут systemd-run,
    # боевой воркер и перевыпуск включают из окружения (`from_env`, TRIAL_CARDS=0 — выключить)
    cards: bool = False
    # какой путь читает планировку (T-try-etazhi-1, ADR-0498): `legacy` — прежний `pipeline.py job` (умолчание), `etazhi` — путь Этажей из снимка
    # (`try_etazhi.py job`: агент Opus по подписке → чистка → сторож → переходник). При etazhi мебель и фото тура выключены; из пересборок —
    # только `edit` (окна и двери владельца, С4 — `etazhi_edit.py`), остальные виды — отказ `internal`.
    reader: str = 'legacy'
    etazhi_snap: str | None = None                 # TRIAL_ETAZHI_SNAP: папка снимка или файл-указатель; пусто — ZHIVOY
    etazhi_timeout_s: float = 2400.0               # агент + подписи + наложение + сторож (TRIAL_ETAZHI_TIMEOUT_S)
    # «Подтвердить планировку» на пути Этажей → мебель гостиной и спален (`etazhi_edit`, T-try-mebel-etazhi, TG 2362); TRIAL_ETAZHI_FURNISH=0 — откат:
    # подтверждение как правка окон и дверей («стены и проёмы»). Первый проход etazhi мебели не строит в любом случае (`furnish` выше).
    etazhi_furnish: bool = True
    # TRIAL_ETAZHI_FURNISH=2 — мебель по ответу нейросети (`opus_mebel_tur.py`, T-20261209-04, TG 4267) вместо старых стадий: 0 — без мебели, 1 — старый конвейер,
    # 2 — по нейросети (умолчание остаётся 1, пока директор не посмотрит кадры)
    etazhi_nejroset: bool = False
    # Z30 «фоновая сборка 3D» (`etazhi/rules/fon-try.json → mebel_srazu`, план советника plan-fon-try-07, Ф1): после версии «стены» сразу вторая — с мебелью
    # по ответу нейросети (нужен режим 2 и план агента); ворота клиента не трогает (их открывает только «Подтвердить»). По умолчанию выкл.
    fon_mebel: bool = False
    # Z152 (владелец TG 6329): задание партнёра API = планировка → 3D-тур с расставленной мебелью. `TRIAL_PARTNER_MEBEL=1` включает `fon_mebel` и для воркера партнёров (нужен режим
    # `TRIAL_ETAZHI_FURNISH=2`); по умолчанию выкл — прод не меняется до кнопки владельца. Включено — мебель не вышла: тур отдаём без неё, а планировка партнёру возвращается (сервер, `furniture: false`).
    partner_mebel: bool = False
    # Z30 Ф2б (`fon-try.json → kamery_iz_proshloj`): «Подтвердить» с правками считает ракурсы только правленых комнат — у прочих берёт из версии, от которой идёт
    # пересборка (с сервера: `rebuild/<id>/base`). По умолчанию выкл. Сбой скачивания — считаем всё, как раньше.
    fon_kamery: bool = False
    # чья очередь (TRIAL_WORKER_LANE): `try` — прежний воркер /try; `partner` — задания партнёров API, имя `papi-…` (сервер сверяет имя и очередь)
    lane: str = 'try'

    @classmethod
    def from_env(cls, env=os.environ) -> 'Cfg':
        def f(k, d):
            try:
                return float(env.get(k, d))
            except ValueError:
                return d
        pm = (env.get('TRIAL_POOL_MAX') or '').strip()
        try:
            pool_max = max(1, int(pm)) if pm else None   # пусто — без потолка; 0 и меньше — 1 (выключатель)
        except ValueError:
            pool_max = None
        reader = (env.get('TRIAL_READER') or 'legacy').strip().lower()
        if reader not in ('legacy', 'etazhi'):
            raise ValueError(f'TRIAL_READER={reader!r}: ждали legacy или etazhi')   # опечатка не должна молча дать прежний путь
        lane = (env.get('TRIAL_WORKER_LANE') or 'try').strip().lower()
        wid = env.get('TRIAL_WORKER_ID') or f'dev-{socket.gethostname()}'[:64]
        if lane not in ('try', 'partner', 'reserve'):
            raise ValueError(f'TRIAL_WORKER_LANE={lane!r}: ждали try, partner или reserve')   # опечатка не должна молча дать воркер /try
        if lane == 'reserve' and not wid.startswith('rezerv-'):
            raise ValueError(f'TRIAL_WORKER_LANE=reserve, а TRIAL_WORKER_ID={wid!r}: имя запасного исполнителя — только rezerv-… (по нему сервер не считает его «домом»)')
        if lane != 'reserve' and wid.startswith('rezerv-'):
            raise ValueError(f'TRIAL_WORKER_ID={wid!r} начинается с rezerv-, а TRIAL_WORKER_LANE={lane!r}: сервер такое имя не принимает без очереди reserve')
        if lane == 'reserve':
            pool_max = 1                          # по одному, прямо в потоке цикла: платное API; пул считает окна подписок (`pool_limit`), а учёток на cpu1 нет — он стоял бы вечно
        if lane == 'reserve' and reader != 'etazhi':
            raise ValueError(f'TRIAL_WORKER_LANE=reserve, а TRIAL_READER={reader!r}: запасной исполнитель читает только путём Этажей (прежний путь вызывальщика не знает)')
        if lane == 'partner' and not wid.startswith('papi-'):
            raise ValueError(f'TRIAL_WORKER_LANE=partner, а TRIAL_WORKER_ID={wid!r}: имя воркера партнёров — только papi-… (по нему /try не считает его своим)')
        partner_mebel = lane == 'partner' and (env.get('TRIAL_PARTNER_MEBEL') or '').strip() == '1' and not (env.get(POVTOR) or '').strip()
        if partner_mebel and (reader != 'etazhi' or env.get('TRIAL_ETAZHI_FURNISH', '1') != '2'):
            raise ValueError('TRIAL_PARTNER_MEBEL=1 нужен TRIAL_READER=etazhi и TRIAL_ETAZHI_FURNISH=2: иначе мебель не соберётся и каждое задание партнёра вернёт планировку')
        povtor = bool((env.get(POVTOR) or '').strip())          # повтор записи стенда (Z101): только путь Этажей, без мебели; фото тура — только при явном TRIAL_TOUR_WARM=1
        if povtor and reader != 'etazhi':
            raise ValueError(f'{POVTOR} задана, а TRIAL_READER={reader!r}: повтор записи — только на пути Этажей (прежний путь зовёт нейросеть)')
        return cls(url=env.get('TRIAL_API_URL', 'https://remont-lab.online').rstrip('/'),
                   token=env.get('TRIAL_WORKER_TOKEN', ''),
                   worker_id=wid, lane=lane,
                   base=Path(env.get('TRIAL_WORK_DIR') or '~/remlab-logs/trial').expanduser(),
                   job_timeout_s=f('TRIAL_JOB_TIMEOUT_S', 900.0), mem_min_gb=f('TRIAL_MEM_MIN_GB', 3.0),
                   pool_max=pool_max, pool_mb=max(1.0, f('TRIAL_POOL_MB_NA_LIST', 600.0)), pool_pct=max(0.1, f('TRIAL_POOL_PCT_NA_CHTENIE', 0.5)),
                   keep_hours=f('TRIAL_DEV_KEEP_HOURS', 24.0), an_cache=env.get('TRIAL_FP_CACHE') or None,
                   furnish=env.get('TRIAL_FURNISH', '1') != '0' and reader != 'etazhi',     # etazhi: мебели нет (слово владельца 4214)
                   reader=reader, etazhi_snap=env.get('TRIAL_ETAZHI_SNAP') or None, etazhi_timeout_s=f('TRIAL_ETAZHI_TIMEOUT_S', 2400.0),
                   etazhi_furnish=env.get('TRIAL_ETAZHI_FURNISH', '1') != '0' and not povtor,   # повтор записи: мебели в записи нет — подтверждение без мебели
                   etazhi_nejroset=env.get('TRIAL_ETAZHI_FURNISH', '1') == '2' and not povtor,
                   fon_mebel=fon_rule('mebel_srazu') and (lane == 'try' or partner_mebel), partner_mebel=partner_mebel, fon_kamery=fon_rule('kamery_iz_proshloj'),
                   scenes_root=Path(env.get('TRIAL_SCENES_ROOT') or '~/scout-scenes/trial').expanduser(),
                   living_timeout_s=f('TRIAL_LIVING_TIMEOUT_S', 1800.0), bedroom_timeout_s=f('TRIAL_BEDROOM_TIMEOUT_S', 1800.0),
                   bundle_timeout_s=f('TRIAL_BUNDLE_TIMEOUT_S', 180.0),          # Z183-sinhr п.5: стенд правил sed 180→600 — теперь окружением
                   cards=env.get('TRIAL_CARDS', '1') != '0')

    @property
    def vlm_root(self) -> Path:
        return self.base / 'vlm-cache'


def mem_available_gb(path: str = '/proc/meminfo') -> float:
    with open(path, encoding='ascii') as fh:
        for ln in fh:
            if ln.startswith('MemAvailable:'):
                return int(ln.split()[1]) / 1048576
    raise RuntimeError('MemAvailable not found')


def heavy_waiting() -> int:
    """Сколько ждут в общей очереди тяжёлых DEV КЛАССОМ НЕ НИЖЕ ПРОБЫ (`heavy_slot.waiting(SLOT_PRIO_TRIAL)`, T-20261110-29):
    наши обычные прогоны (класс 0) задание не задерживают — оно идёт впереди них и в резерв пробы; ждут другие задания
    агентов — их и считаем. Не прочитать — 0."""
    try:
        import heavy_slot as hs
        if hasattr(hs, 'waiting'):
            return int(hs.waiting(conveyor.SLOT_PRIO_TRIAL))
        buf = io.StringIO()                           # старая версия очереди — как раньше, все ждущие
        hs.status(out=buf)
        m = re.search(r'ЖДУТ: (\d+)', buf.getvalue())
        return int(m.group(1)) if m else 0
    except Exception as e:  # noqa: BLE001 — нет папки очереди и т. п.: предохранитель по очереди не срабатывает
        log(f'heavy-slot status: {type(e).__name__}: {e}')
        return 0


SAJT_FILE = 'sajt.json'               # «взято с сайта» для экрана Э2 — пишет `sajt_po_ssylke`, читает `send_komnaty`
SAJT_TEKST = 'sajt.txt'               # текст объявления с сайта — процессу Этажей (`try_etazhi.py --sajt-file`)


def sajt_po_ssylke(job: dict, wd: Path) -> dict | None:
    """В тексте объявления задания — ссылка Этажей (страница /try вписывает её по имени файла, человек может вставить сам) → объявление из наших
    index.csv (`etazhi/s_sajta.py`, T-try-imya-fajla, TG 2247/2267): {'tekst', 'sajt', …} и `<wd>/sajt.json` для строки «Взято с сайта»;
    не нашли — None, прошлый `sajt.json` убран. Сбой поиска — None и строка в журнал: задание идёт как без данных с сайта."""
    p = wd / SAJT_FILE
    p.unlink(missing_ok=True)
    if not str(job.get('listingText') or '').strip():
        return None
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import s_sajta
        got = s_sajta.dlya_teksta(job.get('listingText'))
    except Exception as e:  # noqa: BLE001 — поиск по ссылке не роняет задание
        log(f'{job.get("id")}: объявление по ссылке — {type(e).__name__}: {e}')
        return None
    if got:
        p.write_text(json.dumps(got['sajt'], ensure_ascii=False), encoding='utf-8')
        log(f'{job.get("id")}: объявление по ссылке {got["gorod"]}/{got["nomer"]} ({got["fajl"]}) — в таблицу текстом объявления')
    return got


def sajt_ekrana(wd: Path) -> dict | None:
    try:
        d = json.loads((wd / SAJT_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


class Api:
    def __init__(self, cfg: Cfg):
        self.cfg = cfg

    def call(self, method: str, path: str, body: dict | None = None, headers: dict | None = None,
             auth: bool = True, stream_to: Path | None = None, max_bytes: int = INPUT_MAX, read_max: int = 4 * 1024 * 1024):
        """→ (статус, JSON | None). stream_to — тело (файл) потоком на диск с потолком max_bytes. Сеть — NetError."""
        h = {'User-Agent': VERSION, **(headers or {})}
        if auth:
            h['Authorization'] = f'Bearer {self.cfg.token}'
        data = None
        if body is not None:
            data = json.dumps(body, separators=(',', ':')).encode()
            h['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.cfg.url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.http_timeout) as r:
                if stream_to is not None:
                    return r.status, self._stream(r, stream_to, max_bytes)
                raw = r.read(read_max)
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            try:
                raw = e.read(64 * 1024)
                return e.code, (json.loads(raw) if raw else None)
            except (ValueError, OSError):
                return e.code, None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise NetError(f'{method} {path}: {type(e).__name__}: {str(e)[:200]}') from None

    @staticmethod
    def _stream(r, dest: Path, max_bytes: int) -> dict:
        n = 0
        tmp = dest.with_name(dest.name + '.part')
        with open(tmp, 'wb') as fh:
            while True:
                b = r.read(1 << 16)
                if not b:
                    break
                n += len(b)
                if n > max_bytes:
                    return {'too_large': True, 'bytes': n}
                fh.write(b)
        os.replace(tmp, dest)
        return {'bytes': n}


class Heartbeat(threading.Thread):
    """Продление аренды раз в heartbeat_s: шаг — из `<папка>/stage`, деньги — из `<папка>/spent`. 409 → lost."""

    def __init__(self, w: 'Worker', lease: dict, wd: Path, path: str = '/api/trial/worker/heartbeat', with_stage: bool = True):
        super().__init__(daemon=True)
        self.w, self.lease, self.wd = w, lease, wd
        self.path, self.with_stage = path, with_stage        # пересборка «Обустроить» — своя ручка, без шага
        self.stop_ev, self.lost = threading.Event(), threading.Event()
        self.sent = []
        self.zamer_cur, self.zamer_t0 = None, 0.0           # Z183-zamer: текущая стадия и когда она началась (в `zamer.jsonl` пишется при смене и в конце)
        self.ask_sent = False
        self.net_n, self.net_t0, self.net_warned = 0, 0.0, False      # подряд не прошедшие удары: сколько, с какого времени, писали ли «уже долго»

    def _call(self, body: dict):
        """Запрос удара с потолком по ЧАСАМ (heartbeat_http_s): срок `urlopen` не покрывает DNS, а зависший запрос съедал аренду (07:36).
        Не уложился — NetError; брошенный поток доживёт сам (daemon), позднее его успех сервер примет как обычный удар."""
        box = {}

        def go():
            try:
                box['r'] = self.w.api.call('POST', self.path, body)
            except BaseException as e:                    # noqa: BLE001 — любое падение запроса отдаём вызывающему
                box['e'] = e

        t = threading.Thread(target=go, daemon=True)
        t.start()
        t.join(self.w.cfg.heartbeat_http_s)
        if t.is_alive():
            raise NetError(f'POST {self.path}: нет ответа за {self.w.cfg.heartbeat_http_s:g} с (сеть/DNS)')
        if 'e' in box:
            raise box['e']
        return box['r']

    def net_fail(self, e: Exception) -> None:
        now = time.time()
        if not self.net_n:
            self.net_t0, self.net_warned = now, False
        self.net_n += 1
        dur = now - self.net_t0
        if self.net_n == 1:
            log(f'{self.lease["id"]}: heartbeat: {e} — повторяю через {min(self.w.cfg.heartbeat_s, self.w.cfg.heartbeat_retry_s):g} с, задание не снимаю')
        elif dur >= self.w.cfg.heartbeat_patience_s and not self.net_warned:
            self.net_warned = True
            log(f'{self.lease["id"]}: heartbeat не проходит уже {dur:.0f} с ({self.net_n} раз) — аренда на сервере 60 с, продолжаю повторять')

    def net_ok(self) -> None:
        if self.net_n:
            log(f'{self.lease["id"]}: heartbeat снова проходит после {self.net_n} неудач за {time.time() - self.net_t0:.0f} с')
        self.net_n, self.net_warned = 0, False

    def stage(self) -> str:
        try:
            s = (self.wd / 'stage').read_text().strip()
        except OSError:
            s = ''
        return s if s in STAGES else 'raster'

    def progress(self) -> dict | None:
        """Ход пересборки по комнатам (`<папка>/progress.json`, пишет `conveyor.EditRebuild`; T-20261111-16) — только у пересборки."""
        if self.with_stage:
            return None
        try:
            got = json.loads((self.wd / 'progress.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        return got if isinstance(got, dict) and isinstance(got.get('rooms'), dict) else None

    def beat(self) -> bool:
        """Один удар. → False, если сеть не пропустила (или сервер ответил 5xx) — тогда следующий удар раньше обычного (`run`)."""
        body = {**self.lease, 'spentUsd': self.w.spent(self.wd)}
        if self.with_stage:
            body['stage'] = self.stage()
        prog = self.progress()
        if prog is not None:
            body['progress'] = prog
        self.sent.append((time.time(), body.get('stage')))
        try:
            st, _ = self._call(body)
        except NetError as e:
            self.net_fail(e)                                 # сбой сети задание не снимает: lost ставит только 409 сервера
            return False
        self.net_ok()
        if st == 409:
            log(f'{self.lease["id"]}: аренда потеряна (heartbeat 409)')
            self.lost.set()
        elif st != 200:
            log(f'{self.lease["id"]}: heartbeat {st}')
        return st < 500

    def ask_once(self) -> None:
        """Вопрос человеку (try-ploshchadi-01): читатель подписей лёг в кэш и написал `<папка>/ask.json` — на сайт один раз
        (`POST /api/trial/worker/ask`, аренда та же). Только у заданий (не у пересборок); не вышло — повтор на следующем ударе."""
        if self.ask_sent or not self.with_stage:
            return
        import ask_areas
        pl = ask_areas.ask_payload(self.wd)
        if pl is None:
            return
        try:
            st, _ = self.w.api.call('POST', '/api/trial/worker/ask', {**self.lease, **pl})
        except NetError as e:
            log(f'{self.lease["id"]}: ask: {e}')
            return
        if st == 409:
            self.lost.set()
        elif st == 200:
            self.ask_sent = True
        else:
            log(f'{self.lease["id"]}: ask {st}')
            self.ask_sent = st < 500                  # 4xx — повтор не поможет (не тот вид), не долбим

    def run(self) -> None:
        """Первый удар — сразу после claim (raster), дальше — при каждой смене шага (прод ставит метку времени шага
        только на heartbeat, `lib/trial/repo-worker.ts:heartbeat`) и не реже раза в heartbeat_s."""
        last_t, last_s, last_ok = 0.0, None, True
        while not self.stop_ev.is_set() and not self.lost.is_set():
            self.ask_once()
            s = (self.stage(), json.dumps(self.progress(), sort_keys=True))   # смена хода по комнатам — тоже удар сразу
            self.zamer_stage(s[0], now=self.zamer_moment())
            gap = self.w.cfg.heartbeat_s if last_ok else min(self.w.cfg.heartbeat_s, self.w.cfg.heartbeat_retry_s)   # не прошёл — повтор скорее, пока аренда жива
            if s != last_s or time.time() - last_t >= gap:
                last_ok = self.beat()
                last_t, last_s = time.time(), s
            self.stop_ev.wait(min(self.w.cfg.stage_poll_s, self.w.cfg.heartbeat_s))
        self.zamer_stage(None)                              # конец задания: закрыть последнюю стадию

    def zamer_stage(self, cur: str | None, now: float | None = None) -> None:
        """Z183-zamer: смена стадии (`<папка>/stage`) → строка «стадия, начало, конец, секунды» в `zamer.jsonl` задания. `cur=None` — закрыть текущую. Ошибки глотаются."""
        if not self.with_stage or cur == self.zamer_cur:
            return
        now = time.time() if now is None else now
        if self.zamer_cur is not None:
            zamer_stadij.zapisat(self.wd, f'stage:{self.zamer_cur}', self.zamer_t0, now)
        if cur is not None:
            zamer_stadij.zapisat_nachalo(self.wd, f'stage:{cur}', now)        # «начало» сразу: воркер убит посреди стадии — стадия не пропадёт (читатель считает её открытой)
        self.zamer_cur, self.zamer_t0 = cur, now

    def zamer_moment(self) -> float:
        """Z183-zamer, цикл 1 (З4): когда стадия СМЕНИЛАСЬ — mtime файла `<папка>/stage` (пишет сам шаг), а не «когда цикл заметил»: `beat()` синхронный, при зависшей сети граница съехала бы
        на десятки секунд. Нет файла / mtime старше начала текущей стадии (след прошлой фазы в той же папке) / первая стадия — берётся сейчас; не позже «сейчас»."""
        t = time.time()
        if self.zamer_cur is None:
            return t
        try:
            m = os.stat(self.wd / 'stage').st_mtime
        except OSError:
            return t
        return min(max(m, self.zamer_t0), t)


class Worker:
    def __init__(self, cfg: Cfg, api: Api | None = None, waiting=heavy_waiting):
        self.cfg, self.api, self.waiting = cfg, api or Api(cfg), waiting
        self.streak, self.pause_until = 0, 0.0
        self.health = (0.0, True)
        self.last_reason = None
        self.marks_at = 0.0                           # когда последний раз забирали отметки владельца (`sync_marks`)
        self.etazhi_seen: tuple = (0.0, None)         # (когда считали, причина «очередь занята»)
        self.last_clean = 0.0
        self.stop = threading.Event()
        self._tl = threading.local()                  # `child` и `trace_for` — свои у каждого задания пула (свой поток)
        self.child = None                            # процесс стадии этого задания (`run_child`)
        self.done: list = []                         # (id, итог) — для тестов и журнала
        self.trace_for = None                        # (аренда, папка, фаза) задания Этажей, чьи шаги ещё не записаны (`flush_trace`)
        self.lock = threading.Lock()                 # серия сбоев и таблица пула — общие для потоков
        self.active: dict[str, tuple[threading.Thread, str]] = {}   # единица пула (номер задания/пересборки) → (поток, номер задания)
        self.pool_hold = False                       # пул сейчас полон или не хватает памяти — для строки журнала по краю
        self.potolok_at = 0.0                         # когда писали статус суточного потолка (раз в POTOLOK_EVERY_S)
        self.potolok_armed = True                     # сторож 90 % потолка взведён: тревога один раз за переход через порог
        self.numbers_seen: tuple = (0.0, None)      # счётчик лимита лучшей учётки: (когда, числа | исключение)
        self.room_seen: tuple = (0.0, None)          # запас учёток в чтениях: (когда, число)
        self.foto_net_seen: set = set()              # задания, по которым уже записано «автофото не заказано» (одна строка на тур)
        self.postavil: dict = {}                     # задание → поставила ли его наша машина (`byMachine` из claim); нет записи — не знаем, фото не заказываем

    @property
    def child(self) -> 'subprocess.Popen | None':
        return getattr(self._tl, 'child', None)

    @child.setter
    def child(self, v) -> None:
        self._tl.child = v

    @property
    def trace_for(self) -> 'tuple | None':
        return getattr(self._tl, 'trace_for', None)

    @trace_for.setter
    def trace_for(self, v) -> None:
        self._tl.trace_for = v

    # ── предохранитель ──
    def health_ok(self) -> bool:
        at, ok = self.health
        if time.time() - at < self.cfg.health_every_s:
            return ok
        try:
            st, _ = self.api.call('GET', '/api/health', auth=False)
            ok = st == 200
        except NetError:
            ok = False
        self.health = (time.time(), ok)
        return ok

    def breaker(self) -> str | None:
        if time.time() < self.pause_until:
            return f'fail_streak (пауза до {time.strftime("%H:%M:%S", time.localtime(self.pause_until))})'
        try:
            mem = mem_available_gb(self.cfg.meminfo)
            if mem < self.cfg.mem_min_gb:
                return f'memory {mem:.1f} GB < {self.cfg.mem_min_gb:g}'
        except (OSError, RuntimeError, ValueError) as e:
            return f'meminfo: {e}'
        n = self.waiting()
        if n >= self.cfg.heavy_wait_max:
            return f'heavy_queue {n} waiting'
        if not self.health_ok():
            return 'prod_health'
        if self.cfg.reader == 'etazhi':
            busy = self.etazhi_busy()
            if busy:
                return f'etazhi_queue_busy: {busy}'   # задание остаётся в очереди («очередь занята, результат позже»), не отказ
        return None

    def sync_marks(self, now: float | None = None) -> int:
        """Отметки владельца на /try («можно строить / нужна правка» + комментарий) → журнал владельца (`owner_marks.sync`). Только при etazhi (отметки
        бывают лишь у результата с строкой итога), не чаще раза в 30 с; сеть/сервер недоступны — тихо до следующего раза. → сколько записано."""
        if self.cfg.reader != 'etazhi':
            return 0
        now = time.time() if now is None else now
        if now - self.marks_at < 30:
            return 0
        self.marks_at = now
        import owner_marks

        def get():
            try:
                st, body = self.api.call('GET', '/api/trial/worker/marks')
            except NetError:
                return None
            return (body or {}).get('marks') if st == 200 else None

        def post(ids):
            try:
                st, _ = self.api.call('POST', '/api/trial/worker/marks', {'ids': ids})
                return st
            except NetError:
                return None
        try:
            n = owner_marks.sync(get, post, log=log)
        except Exception as e:  # noqa: BLE001 — журнал не должен ронять цикл заданий
            log(f'отметки владельца: {type(e).__name__}: {e}')
            return 0
        if n:
            log(f'отметки владельца → журнал: {n}')
        return n

    def job_prefix(self) -> list:
        """Программа чтения листа: прежний `pipeline.py` или (TRIAL_READER=etazhi) `try_etazhi.py` — оба принимают `job --input … --workdir …`."""
        return [sys.executable, str(HERE / 'try_etazhi.py')] if self.cfg.reader == 'etazhi' else list(self.cfg.pipeline)

    def runs_base(self) -> Path:
        """Папка счёта прогонов агента (`etazhi-runs.jsonl`, фон-реестр). У воркера партнёров — своя подпапка: его прогоны не входят в 100 в сутки на /try (Z152, владелец TG 6329),
        даже если у двух воркеров одна `TRIAL_WORK_DIR`."""
        return self.cfg.base / 'partner-runs' if self.cfg.lane == 'partner' else self.cfg.base / 'reserve-runs' if self.cfg.lane == 'reserve' else self.cfg.base

    def bez_potolka(self) -> dict:
        """Доп. аргумент ворот `queue_busy`: только у воркера партнёров (Z152) и запасного (Z195-Э3: дом отключён, суточный счёт подписок не его) — суточного потолка нет; у воркера /try аргументов нет, вызов как был."""
        return {'bez_potolka': True} if self.cfg.lane in ('partner', 'reserve') else {}

    def etazhi_busy(self, now: float | None = None) -> str | None:
        """Потолок прогонов агента за сутки на ВСЮ /try и страж недели (`try_etazhi.queue_busy`). Счётчик лимита — не чаще раза в минуту."""
        now = time.time() if now is None else now
        with self.lock:
            flight = sorted(j for u, (_, j) in self.active.items() if u == j)      # только задания (у пересборки единица — её номер, не номер задания)
        import try_etazhi
        if flight:
            # пул: задания уже идут — счёт суток СЧИТАЕМ заново на каждом взятии, вместе с теми из них, что ещё не записали прогон в `etazhi-runs.jsonl`
            # (иначе k заданий, взятых подряд за минуту, все прошли бы мимо потолка: проверка-потом-запись). Дорогой счётчик лимита учёток — раз в минуту (`pool_numbers`)
            return try_etazhi.queue_busy(self.runs_base(), now=now, numbers=self.pool_numbers, pending=flight, **self.bez_potolka())
        at, why = self.etazhi_seen
        if now - at < 60:
            return why
        why = try_etazhi.queue_busy(self.runs_base(), now=now, **self.bez_potolka())
        self.etazhi_seen = (now, why)
        return why

    def potolok_tick(self, now: float | None = None) -> None:
        """Статус суточного потолка → `<base>/etazhi-potolok.json` (его читает `progon_sotnya` ДО подачи пачки) и сторож 90 % ДЕЙСТВУЮЩЕГО потолка (`TRIAL_ETAZHI_DAY_CAP`
        этого процесса) → строка в журнал директора (`try_etazhi.trevoga_file`) и в журнал воркера. Только путь Этажей; не чаще раза в POTOLOK_EVERY_S; сбой записи не роняет цикл."""
        if self.cfg.reader != 'etazhi' or getattr(self.cfg, 'lane', 'try') in ('partner', 'reserve'):      # у воркера партнёров (Z152) и запасного (Z195-Э3) суточного потолка нет — статуса и тревоги 90 % тоже
            return
        now = time.time() if now is None else now
        if now - self.potolok_at < POTOLOK_EVERY_S:
            return
        self.potolok_at = now
        import try_etazhi
        with self.lock:
            flight = sorted(j for u, (_, j) in self.active.items() if u == j)
        try:
            st = try_etazhi.write_potolok(self.cfg.base, now=now, pending=flight, queued=self.queue_size())
        except OSError as e:
            log(f'потолок: статус не записан: {e}')
            return
        self.potolok_armed, line = try_etazhi.potolok_trevoga(st, self.potolok_armed, now=now)
        if line:
            log(line)
            self.trevoga_thread = threading.Thread(target=self.trevoga_okno, args=(line,), daemon=True)   # вставка в окно директора — до 150 с, цикл не держим
            self.trevoga_thread.start()

    def queue_size(self) -> int | None:
        """Сколько заданий стоит в очереди сервера (`GET /api/trial/worker/queue`): остаток потолка для пачки вычитает их (в `used` их ещё нет). Сеть/сервер/старый сервер (404) — None, цикл не роняем."""
        try:
            st, body = self.api.call('GET', '/api/trial/worker/queue')
        except NetError:
            return None
        n = (body or {}).get('queued') if st == 200 else None
        return n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else None

    def trevoga_ozhidaniya(self, job_id: str, minut, detail: str, now: float | None = None) -> None:
        """Сайт закрыл задание по потолку ожидания мощности (Z120 шаг 4, `lib/trial/repo-worker.ts:failJob`): человек видит честный отказ «План слишком долго ждал»,
        директору — строка в журнал тревог (`try_etazhi.trevoga_file`) и в окно (`trevoga_okno`, в своём потоке). Причина ожидания — как прислал воркер
        (лимит подписки, нет денег API, DEV занят). Сбой записи цикл не роняет."""
        import try_etazhi
        now = time.time() if now is None else now
        line = (f'[{time.strftime("%Y-%m-%d %H:%M", time.gmtime(now))} UTC] ТРЕВОГА /try: задание {job_id} ждало мощности дольше {minut} мин — '
                f'закрыто честным отказом «слишком долго ждал». Причина ожидания: {(detail or "не указана")[:300]}')
        log(line)
        try:
            f = try_etazhi.trevoga_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            with open(f, 'a', encoding='utf-8') as fh:
                fh.write(line + '\n')
        except OSError as e:
            log(f'тревога ожидания: журнал не записан: {e}')
        self.trevoga_thread = threading.Thread(target=self.trevoga_okno, args=(line,), daemon=True)   # вставка в окно директора — до 150 с, задание не держим
        self.trevoga_thread.start()

    def trevoga_okno(self, line: str) -> None:
        import try_etazhi
        why = try_etazhi.trevoga_direktoru(line)
        log('потолок: тревога в окно директора — ' + ('вставлена' if not why else f'НЕ вставлена: {why} (строка осталась в журнале тревог)'))

    # ── пул ──
    def pool_numbers(self) -> tuple:
        """Числа лучшей учётки для ворот, не чаще раза в минуту (опрос идёт по ssh ко всем учёткам); сбой счётчика — тот же сбой для всех вызовов минуты."""
        now = time.time()
        at, val = self.numbers_seen
        if val is None or now - at >= 60:
            import try_etazhi
            try:
                val = try_etazhi.limit_numbers()
            except (ValueError, OSError, subprocess.SubprocessError) as e:
                val = e
            self.numbers_seen = (now, val)
        if isinstance(val, Exception):
            raise val
        return val

    def acct_room(self, now: float | None = None) -> int | None:
        """Сколько чтений агентом ещё выдержат учётки до порога окна: по каждой подходящей учётке (`uchetki.pick`, она же выбирает вызов) — (порог − % окна) / (`pool_pct` / `emkost_5ch` учётки)
        с округлением вниз. None — не считается (не путь Этажей: агент не зовётся). Не посчитали (учётки не ответили) — 1: по одному, а «пусто» решают ворота `queue_busy`.
        Опрос — раз в минуту."""
        if self.cfg.reader != 'etazhi':
            return None
        import api_opus
        if api_opus.put() == 'api':       # чтение по API: учётки подписки не ограничивают (остаются память и суточный потолок)
            return None
        now = time.time() if now is None else now
        at, val = self.room_seen
        if val is not None and now - at < 60:
            return val
        try:
            import try_etazhi
            import uchetki
            r = uchetki.pick()
            five = try_etazhi.five_pause()
            by = {s['name']: s for s in r['states']}
            val = sum(max(0, int((five - by[n]['p5']) // (self.cfg.pool_pct / by[n].get('emkost_5ch', 1)))) for n in r['order'])
            if r.get('blocked') and api_opus.avto_vkl():     # учёток нет совсем — задания пойдут по API Vercel (api_opus.otmetit_zadanie): подписка не ограничивает
                val = 10 ** 6                            # «без предела», но закэшировано на минуту (None кэшем не считается); держат память и суточный потолок
        except Exception as e:  # noqa: BLE001 — нет правил учёток / сбой опроса: не гоним пачкой
            log(f'пул: запас учёток не посчитан ({type(e).__name__}: {str(e)[:120]}) — по одному')
            val = 1
        self.room_seen = (now, val)
        return val

    def pool_limit(self, now: float | None = None) -> tuple[int, float]:
        """→ (N, свободно ГБ над порогом памяти): сколько заданий машина тянет одновременно СЕЙЧАС. N считается на каждом взятии. По ОЗУ — (свободно − TRIAL_MEM_MIN_GB) /
        `pool_mb` на лист, без постоянного потолка; по учёткам — `acct_room`; аварийный потолок `cfg.pool_max` (пусто — нет). Память не читается — 0."""
        try:
            free_gb = mem_available_gb(self.cfg.meminfo)
        except (OSError, RuntimeError, ValueError):
            return 0, 0.0
        n = int(max(0.0, free_gb - self.cfg.mem_min_gb) * 1024 // self.cfg.pool_mb)
        room = self.acct_room(now)
        if room is not None:
            n = min(n, room)
        if self.cfg.pool_max is not None:
            n = min(n, self.cfg.pool_max)
        return n, free_gb

    def _spawn(self, unit: str, jid: str, fn, arg) -> None:
        """Единица пула — в свой поток. Сбой кода внутри — строка в журнал (аренда без heartbeat истечёт, сервер отдаст задание снова), цикл и соседи живут."""
        def run():
            try:
                fn(arg)
            except BaseException as e:  # noqa: BLE001
                log(f'{jid}: пул: {type(e).__name__}: {str(e)[:300]}\n{traceback.format_exc()[-1500:]}')
            finally:
                with self.lock:
                    self.active.pop(unit, None)
        t = threading.Thread(target=run, name=f'pool-{unit[:6]}')
        with self.lock:
            self.active[unit] = (t, jid)
        t.start()

    def take(self, unit: str, jid: str, fn, arg) -> None:
        """Взять задание/пересборку: строка «пул k/N, ОЗУ свободно X ГБ» и запуск. Пул выключен (`pool_max == 1`) — прямо здесь, как раньше."""
        if self.cfg.pool_max == 1:                       # выключатель: учётки не опрашиваем, всё как до пула
            try:
                free = mem_available_gb(self.cfg.meminfo)
            except (OSError, RuntimeError, ValueError):
                free = 0.0
            log(f'{jid}: пул 1/1, ОЗУ свободно {free:.1f} ГБ')
            fn(arg)
            return
        n, free = self.pool_limit()
        with self.lock:
            k = len(self.active) + 1
        log(f'{jid}: пул {k}/{max(n, k)}, ОЗУ свободно {free:.1f} ГБ')
        self._spawn(unit, jid, fn, arg)

    def drain(self) -> None:
        """Ждать все задания пула (выход цикла: остановка службы — они уходят назад в очередь сами; конец проверки)."""
        while True:
            with self.lock:
                ts = [t for t, _ in self.active.values()]
            if not ts:
                return
            for t in ts:
                t.join()

    # ── цикл ──
    def loop(self, max_iter: int | None = None) -> None:
        try:
            self._loop(max_iter)
        finally:
            self.drain()

    def _loop(self, max_iter: int | None = None) -> None:
        it = 0
        while not self.stop.is_set() and (max_iter is None or it < max_iter):
            it += 1
            self.janitor()
            self.sync_marks()
            self.potolok_tick()
            reason = self.breaker()
            if reason != self.last_reason:
                log(f'предохранитель: {reason}' if reason else 'предохранитель: снят — беру задания')
                self.last_reason = reason
            hold = None                                   # пул: машина занята заданиями на пределе — claim с paused, задание ждёт в очереди сервера
            if not reason and self.cfg.pool_max != 1:
                n, free = self.pool_limit()
                with self.lock:
                    k = len(self.active)
                if k >= n:
                    hold = f'pool {k}/{n}, ОЗУ свободно {free:.1f} ГБ'
                if bool(hold) != self.pool_hold:
                    log(f'пул: {hold} — новые не беру' if hold else 'пул: есть место — беру задания')
                    self.pool_hold = bool(hold)
            pause = reason or hold
            try:
                st, body = self.api.call('POST', '/api/trial/worker/claim',
                                         {'workerId': self.cfg.worker_id, 'instance': INSTANCE, 'version': VERSION, 'paused': bool(pause), **({'pauseReason': str(pause)[:200]} if pause else {}),
                                          **self.rebuild_skills(), **({'lane': self.cfg.lane} if self.cfg.lane in ('partner', 'reserve') else {})},
                                         read_max=CLAIM_READ_MAX)
            except NetError as e:
                log(f'claim: {e}')
                self.stop.wait(max(self.cfg.poll_s, 5))
                continue
            if st != 200:
                log(f'claim: {st} {(body or {}).get("error", "")}')
                self.stop.wait(max(self.cfg.poll_s, 10))
                continue
            job, rb = (body or {}).get('job'), (body or {}).get('rebuild')
            if job and not pause:
                self.take(str(job.get('id', '')), str(job.get('id', '')), self.process, job)
                continue
            if rb and not pause:
                self.take(str(rb.get('id', '')), str(rb.get('jobId', '')), self.process_rebuild, rb)
                continue
            self.stop.wait(self.cfg.poll_s)

    @staticmethod
    def spent(wd: Path) -> float:
        try:
            return max(0.0, min(100.0, float((wd / 'spent').read_text())))
        except (OSError, ValueError):
            return 0.0

    def _post(self, path: str, body: dict, tries: int = 5, otvet: dict | None = None) -> int | None:
        """POST с повтором при обрыве (result идемпотентен: тот же хэш тела → 200). → статус или None; тело ответа — в `otvet['telo']`, если словарь дан."""
        for k in range(tries):
            try:
                st, resp = self.api.call('POST', path, body)
                if otvet is not None:
                    otvet['telo'] = resp
                if st < 500:
                    if st not in (200, 409):
                        log(f'{body.get("id")}: {path} {st} {json.dumps(resp, ensure_ascii=False)[:500]}')
                    return st
            except NetError as e:
                log(f'{body.get("id")}: {path}: {e}')
            if k + 1 < tries:
                time.sleep(min(30.0, self.cfg.retry_s * (k + 1)))
        return None

    @staticmethod
    def log(msg: str) -> None:
        log(msg)

    def post_json(self, path: str, body: dict, tries: int = 5) -> tuple[int | None, dict | None]:
        """Как `_post`, но с телом ответа (номер версии) — для `/bundle`. Повтор того же тела безопасен: тот же хэш → `repeated`."""
        for k in range(tries):
            try:
                st, resp = self.api.call('POST', path, body)
                if st < 500:
                    return st, resp
                self.log(f'{body.get("id")}: {path} {st}')
            except NetError as e:
                self.log(f'{body.get("id")}: {path}: {e}')
            if k + 1 < tries:
                time.sleep(min(30.0, self.cfg.retry_s * (k + 1)))
        return None, None

    def run_child(self, cmd: list, log_path: Path, timeout_s: float, hb: Heartbeat, env: dict | None = None) -> tuple[int | None, str | None]:
        """Процесс стадии в своей группе, вывод — в `log_path`. → (код выхода, причина снятия: lost | timeout | stop | None).
        Вывод Python — без буфера (`PYTHONUNBUFFERED`, T-20261110-05): процесс, убитый сигналом (OOM, earlyoom), оставляет в журнале
        всё, что успел напечатать (10.11 разбор листа упал через 456 с с пустым `pipeline.log`)."""
        env = {**(os.environ if env is None else env), 'PYTHONUNBUFFERED': '1'}
        with open(log_path, 'ab') as out:
            self.child = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, start_new_session=True,
                                          cwd=str(HERE.parent.parent), env=env)
            deadline = time.time() + timeout_s
            why = None
            while self.child.poll() is None:
                if hb.lost.is_set():
                    why = 'lost'
                elif time.time() > deadline:
                    why = 'timeout'
                elif self.stop.is_set():
                    why = 'stop'
                if why:
                    self._kill()
                    break
                time.sleep(0.2)
        rc, self.child = self.child.returncode, None
        if why is None and hb.lost.is_set():
            why = 'lost'
        return rc, why

    def fail(self, lease: dict, wd: Path, code: str, retryable: bool, detail: str = '', retry_after: int | None = None) -> None:
        if code != 'waiting_capacity':                # «позже» — не конец задания: шаги запишет попытка, которая его закончит
            self.flush_trace(lease, False, f'{code}: {detail}')
        body = {**lease, 'code': code, 'retryable': retryable, 'detail': detail[:2000], 'spentUsd': self.spent(wd)}
        if retry_after:
            body['retryAfterSec'] = int(retry_after)
        otvet: dict = {}
        st = self._post('/api/trial/worker/fail', body, otvet=otvet)
        if st == 400 and code in CODE_FALLBACK:          # сайт ещё не знает новый код (выкладка позже воркера) — шлём прежний, задание не виснет до конца аренды
            log(f'{lease["id"]}: fail {code} → 400, шлём {CODE_FALLBACK[code]}')
            code = body['code'] = CODE_FALLBACK[code]
            st = self._post('/api/trial/worker/fail', body, otvet=otvet)
        log(f'{lease["id"]}: fail {code} retryable={retryable} → {st}')
        telo = otvet.get('telo') if st == 200 else None
        if code == 'waiting_capacity' and isinstance(telo, dict) and telo.get('potolok') == 'ozhidanie':
            self.trevoga_ozhidaniya(lease['id'], telo.get('minut'), detail)
        self.done.append((lease['id'], f'fail:{code}:{st}'))
        if code != 'waiting_capacity' and code not in USER_CODES:
            with _STREAK_LOCK:                           # пул: сбои идут из разных потоков (замок общий на модуль: Worker.fail зовут и на заглушке без полей)
                self.streak += 1
                pause = self.streak >= self.cfg.fail_streak
                if pause:
                    self.pause_until = time.time() + self.cfg.fail_pause_s
                    n, self.streak = self.streak, 0
            if pause:
                log(f'{n} сбоя подряд — пауза {self.cfg.fail_pause_s:g} с')

    def _kill(self) -> None:
        p = self.child
        if p is None or p.poll() is not None:
            return
        try:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(self.cfg.kill_grace_s)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
        except ProcessLookupError:
            pass

    # ── фото тура (T-20261118-20/13/2): крючки воркера для `tools/scout/render_tour.py` — машина фото включается, как только задание взято, рендеры комнат ставятся по принятым версиям.
    # Любой сбой — строка в журнал: разбор и сборка тура от фото не зависят. ПО УМОЛЧАНИЮ ВЫКЛ (инцидент 28.11: тестовый воркер включил общую платную машину рендера); включить: `TRIAL_TOUR_WARM=1` (юнит remlab-trial-worker.service ставит её сам; любое другое значение и отсутствие — выкл); правила и срок жизни — `render_machine.tour` (salad-groups.json)
    def _tour_mod(self):
        if os.environ.get('TRIAL_TOUR_WARM', '0') != '1':                           # Z87-n3 шаг 7: и в повторе записи стенда фото заказываются — выключатель один, `TRIAL_TOUR_WARM=1`
            return None
        if self.cfg.lane == 'partner' and os.environ.get('TRIAL_PARTNER_FOTO') != '1':   # воркер партнёров: фото тура — только при TRIAL_PARTNER_FOTO=1 (Z177 Д3; иначе партнёру — чертёж)
            return None
        if self.cfg.lane == 'reserve':                                               # запасной вне дома: машины рендера у него нет — фото тура не заказывает (Z195-Э3)
            return None
        try:
            sc = str(HERE.parent / 'scout')
            if sc not in sys.path:
                sys.path.append(sc)
            import render_tour
            return render_tour
        except Exception as e:  # noqa: BLE001
            log(f'фото тура: модуль не загружен ({e!r}) — крючки выключены')
            return None

    def tour_begin(self, jid: str) -> None:
        """«Фото получено» → машина рендера на прогрев. Путь Этажей фото тура не строит совсем (первый проход — только стены; после «Подтвердить» — мебель без фото) →
        машину НЕ греем ни на одной фазе (T-20261202-6 ч. 0; владелец TG 3209/3212: «Машина рендера готова» пришла на этапе планировки). Условие — здесь, один раз; у вызовов его нет."""
        if self.cfg.reader == 'etazhi':
            return
        try:
            rt = self._tour_mod()
            if rt is not None:
                rt.begin(jid, self.cfg.python, log=log)
        except Exception as e:  # noqa: BLE001 — крючок не роняет разбор
            log(f'{jid}: фото тура — «фото получено» не сработало ({e!r})')

    @staticmethod
    def ekran_otkaz(wd: Path) -> bool:
        """Экран Э2 этого задания — экран отказа «не план» (поле `refusal`, T-try-ne-plan)? Нет файла/не читается — нет."""
        try:
            return bool((json.loads((Path(wd) / KOMNATY_EKRAN).read_text(encoding='utf-8')) or {}).get('refusal'))
        except (OSError, ValueError, AttributeError):
            return False

    def tour_publish(self, jid: str, data: bytes, tag: str) -> None:
        try:
            rt = self._tour_mod()
            if rt is not None:
                rt.publish(jid, data, tag, log=log)
        except Exception as e:  # noqa: BLE001
            log(f'{jid}: фото тура — «версия принята» не сработало ({e!r})')

    def tour_foto(self, jid: str, data: bytes, tag: str) -> int:
        """Путь Этажей: версия с расстановкой принята → заказ фото комнат на Salad (владелец 18.12, TG 7276/7281). Заказ — ОДНА общая функция
        `etazhi/render_foto.zakaz_kadrov`, та же, что у пакета/сотни; выключатели `rules/render-foto.json` (`enabled`, `posle_rasstanovki`) и `TRIAL_TOUR_WARM=1`.
        → число комнат, по которым заказ ушёл (0 — не заказывали). Любой сбой — строка в журнал: версия и разбор от фото не зависят."""
        try:
            rt = self._tour_mod()
            if rt is None:
                self.foto_ne_zakazano(jid, 'TRIAL_TOUR_WARM≠1 у службы воркера (крючки фото тура выключены)' if os.environ.get('TRIAL_TOUR_WARM', '0') != '1'
                                      else 'воркер партнёров — фото тура только при TRIAL_PARTNER_FOTO=1' if self.cfg.lane == 'partner'
                                      else 'модуль фото тура не загружен')
                return 0
            ef = str(HERE / 'etazhi')
            if ef not in sys.path:
                sys.path.append(ef)
            import render_foto
            r = render_foto.rules()
            kto = self.postavil.get(jid)
            if kto is not False:                      # автофото — только у заданий человека (владелец 19.12, TG 8095): сотня, замерщик, тесты — по ключу; не знаем кто — не заказываем
                self.foto_ne_zakazano(jid, 'задание поставила наша машина (сотня, замерщик, тесты), автофото — только у заданий человека' if kto
                                      else 'не известно, кто поставил задание (в claim нет byMachine), автофото — только у заданий человека')
                return 0
            if not int(r['posle_rasstanovki']):
                self.foto_ne_zakazano(jid, 'posle_rasstanovki=0 в rules/render-foto.json')
                return 0
            if not int(r['enabled']):
                self.foto_ne_zakazano(jid, 'enabled=0 в rules/render-foto.json')
                return 0
            return render_foto.zakaz_kadrov(jid, json.loads(data), rt, self.cfg.python, r, log=log)
        except Exception as e:  # noqa: BLE001
            log(f'{jid}: фото комнат после расстановки ({tag}) — заказ не ушёл ({e!r})')
            return 0

    def zapomnit_postavil(self, jid: str, claim: dict) -> None:
        """Из claim (задание или пересборка): `byMachine` — поставила наша машина по ключу. Нет поля (старый сервер) — запись не делаем: `tour_foto` не заказывает."""
        if isinstance(claim.get('byMachine'), bool):
            with self.lock:
                self.postavil[jid] = claim['byMachine']

    def foto_ne_zakazano(self, jid: str, why: str) -> None:
        """Автофото после расстановки пропущено выключателем — одна строка на тур (18.12: при `TRIAL_TOUR_WARM=0` 92 тура прошли без единой строки, пропуск не был виден)."""
        with self.lock:
            if jid in self.foto_net_seen:
                return
            self.foto_net_seen.add(jid)
        log(f'{jid}: автофото не заказано: {why}')

    def tour_end(self, jid: str) -> None:
        try:
            rt = self._tour_mod()
            if rt is not None:
                rt.finish(jid)
        except Exception as e:  # noqa: BLE001
            log(f'{jid}: фото тура — снятие метки не сработало ({e!r})')

    def process(self, job: dict) -> None:
        jid = str(job.get('id', ''))
        lease = {'id': jid, 'attempt': int(job.get('attempt', 0)), 'leaseToken': str(job.get('leaseToken', ''))}
        mime = job.get('inputMime')
        if not TOKEN_RE.match(jid) or mime not in EXT:
            log(f'claim: странное задание {jid[:40]!r} {mime!r}')
            self.fail(lease, self.cfg.base, 'internal', False, 'bad job id or mime')
            return
        self.zapomnit_postavil(jid, job)
        phase, prior = self.phase_of(job)
        wd = prior or self.cfg.base / jid / f'a{lease["attempt"]}-{time.strftime("%H%M%S")}'
        wd.mkdir(parents=True, exist_ok=True)
        log(f'{jid}: взял (попытка {lease["attempt"]}, {mime}, {job.get("inputBytes")} Б, фаза {phase}{", папка таблицы" if prior else ""})')
        self.tour_begin(jid)                          # ① фото планировки получено: машина фото — на прогрев, пока идут разбор и расстановка (путь Этажей — молчит, `tour_begin`)
        hb = Heartbeat(self, lease, wd)
        hb.start()
        t0 = time.time()
        try:
            self._process(job, lease, mime, wd, hb, phase)
        finally:
            hb.stop_ev.set()
            hb.join(5)
            self.tour_end(jid)
            log(f'{jid}: {time.time() - t0:.1f} с')

    def phase_of(self, job: dict) -> tuple[str, Path | None]:
        """С1 (план try-skvoznoy-02, Э2): сервер с экраном таблицы шлёт в claim `komnaty`. Нет «Далее» (state null) → фаза `komnaty`: таблица и
        ЖДАТЬ, агент не зовётся. `go` → `build` в папке, где лежит таблица (ответы читателей не перезапрашиваются, номера строк правок — её).
        Старый сервер (ключа нет) и не путь Этажей → `all`, как было: откат — одной настройкой `TRIAL_READER`."""
        km = job.get('komnaty')
        if self.cfg.reader != 'etazhi' or not isinstance(km, dict):
            return 'all', None
        if km.get('state') != 'go':
            return 'komnaty', None
        jd = self.cfg.base / str(job.get('id'))
        dirs = [d for d in jd.glob('a*') if d.is_dir() and not d.is_symlink() and (d / KOMNATY_EKRAN).is_file()
                and not (d / 'result.json').exists()] if jd.is_dir() else []
        return 'build', (max(dirs, key=lambda d: (d / KOMNATY_EKRAN).stat().st_mtime) if dirs else None)

    def _process(self, job: dict, lease: dict, mime: str, wd: Path, hb: Heartbeat, phase: str = 'all') -> None:
        # С1: шаги задания в базу и фактура за 24 ч — в конце (готово или сбой), ПОД арендой: `result`/`fail` сначала зовут `flush_trace`
        self.trace_for = (lease, wd, phase) if self.cfg.reader == 'etazhi' else None
        try:
            self._run_job(job, lease, mime, wd, hb, phase)
        finally:
            self.trace_for = None

    def _run_job(self, job: dict, lease: dict, mime: str, wd: Path, hb: Heartbeat, phase: str) -> None:
        jid = lease['id']
        inp = wd / ('input' + EXT[mime])
        try:
            st, info = self.api.call('GET', f'/api/trial/worker/{jid}/input', stream_to=inp,
                                     headers={'X-Trial-Attempt': str(lease['attempt']), 'X-Trial-Lease': lease['leaseToken']})
        except NetError as e:
            return self.fail(lease, wd, 'internal', True, f'input: {e}')
        if st == 409:
            log(f'{jid}: аренда потеряна (input 409)')
            return
        if st != 200:
            return self.fail(lease, wd, 'internal', st >= 500, f'input http {st}')
        if (info or {}).get('too_large'):
            return self.fail(lease, wd, 'too_large', False, f'input > {INPUT_MAX} B')
        etazhi = self.cfg.reader == 'etazhi'
        # путь Этажей (T-try-etazhi-1): тот же вид команды, но процесс — `try_etazhi.py job` (снимок по ZHIVOY, агент, сторож, переходник)
        cmd = self.job_prefix() + ['job', '--input', str(inp), '--mime', mime, '--workdir', str(wd),
                                   '--vlm-root', str(self.cfg.vlm_root), f'--job-id={jid}',   # id с «-» в начале — не флаг (T-20261111-07)
                                   '--cap-usd', str(min(float(job.get('budgetUsd') or 0.10), 0.10))]
        if job.get('listingText'):
            (wd / 'listing.txt').write_text(str(job['listingText'])[:5000])
            cmd += ['--listing-file', str(wd / 'listing.txt')]
        if etazhi and (sajt := sajt_po_ssylke(job, wd)):     # ссылка Этажей в тексте — объявление из наших index.csv (T-try-imya-fajla, TG 2267)
            (wd / SAJT_TEKST).write_text(sajt['tekst'][:5000], encoding='utf-8')
            cmd += ['--sajt-file', str(wd / SAJT_TEKST)]
        if self.cfg.an_cache:
            cmd += ['--an-cache', self.cfg.an_cache]
        if etazhi and job.get('partner') is True:         # задание партнёра API: «не план» — одним голосом Gemini, без экрана (TG 4851 ❓306)
            cmd += ['--partner']
        if etazhi:
            cmd += ['--runs-dir', str(self.runs_base())] + (['--snap', self.cfg.etazhi_snap] if self.cfg.etazhi_snap else [])
            if phase != 'all':
                cmd += ['--phase', phase]
            if phase == 'build':                     # журнал правок руками с экрана Э2 (можно пусто — «Далее» без правок)
                (wd / 'komnaty-pravki.json').write_text(json.dumps((job.get('komnaty') or {}).get('pravki') or [], ensure_ascii=False))
                kvn = (job.get('komnaty') or {}).get('kvartira')   # квартира, выбранная на Э2 (совет 106 § 3.4) → try_etazhi.vybor_cheloveka; пусто — по умолчанию
                (wd / 'komnaty-kvartira.txt').write_text(str(kvn) if isinstance(kvn, int) and not isinstance(kvn, bool) and kvn >= 1 else '', encoding='utf-8')
                if (wd / 'error.json').exists():     # повтор сборки в той же папке: отказ прошлой попытки — в сторону, не за новый
                    (wd / 'error.json').replace(wd / f'error-a{lease["attempt"]}-{time.strftime("%H%M%S")}.json')
        limit_s = self.cfg.etazhi_timeout_s if etazhi else self.cfg.job_timeout_s
        rc, why = self.run_child(cmd, wd / 'pipeline.log', limit_s, hb,   # стены — класс загрузки тура (T-31)
                                 env={**os.environ, 'HEAVY_SLOT_PRIO': str(conveyor.SLOT_PRIO_TRIAL), **vyzyvalshchik.okruzhenie(job.get('vyzov')),   # + режим и возраст задания для вызывальщика (Z195-Э1)
                                      'TRIAL_UCHET_ATTEMPT': str(lease['attempt']), 'TRIAL_UCHET_LEASE': str(lease['leaseToken']), 'TRIAL_WORKER_ID': self.cfg.worker_id,   # + аренда: общий учёт вызовов чтения (Z195-Э2)
                                      **({'TRIAL_DOM_MOLCHIT': '1'} if self.cfg.lane == 'reserve' else {})})   # запасной взят потому, что дом отключён (Z195-Э3): вызывальщик не ждёт подписку
        if why == 'lost':
            self.done.append((jid, 'lost'))
            return
        if why == 'timeout':
            self.plan_do_otkaza(jid, wd, etazhi)
            return self.fail(lease, wd, 'timeout', False, f'{"etazhi" if etazhi else "pipeline"} > {limit_s:g}s')
        if why == 'stop':                             # воркер останавливают: задание — назад в очередь без траты попытки
            return self.fail(lease, wd, 'waiting_capacity', True, 'worker stopping', 5)
        res_p, err_p = wd / 'result.json', wd / 'error.json'
        if rc == 0 and phase == 'komnaty' and (wd / KOMNATY_EKRAN).exists():
            return self.send_komnaty(lease, wd)
        if rc == 0 and res_p.exists():
            res = json.loads(res_p.read_text())
            last = None
            mebel = None
            if (res.get('source') or {}).get('preview'):   # картинка чертежа — до версий страницы, которые на неё ссылаются
                self.send_source(jid, wd)
            if etazhi:                                # план агента — для «Посмотреть в 3D» (planwalk) на странице итога
                self.send_plan(jid, wd)
            if self.cfg.furnish or etazhi:           # стены готовы → версии страницы по очереди (`conveyor.py`), `done` — последним; etazhi — только стены
                cv = conveyor.Conveyor(self, lease, wd, hb, res_p)
                end = cv.run() if self.cfg.furnish else cv.walls_only(self.fon_plan(jid, wd) if etazhi else None)
                last = cv.last
                if self.cfg.partner_mebel and etazhi:         # Z152: партнёру — тур с мебелью; не вышла — серверу `furniture: false` (тур без мебели отдаём, планировку возвращаем)
                    mebel = bool(cv.mebel_prinyata)
                    log(f'{jid}: партнёр — мебель в туре: {"есть" if mebel else "НЕТ, планировка вернётся"}')
                if end == 'lost':
                    self.done.append((jid, 'lost'))
                    return
                if end == 'stop':
                    return self.fail(lease, wd, 'waiting_capacity', True, 'worker stopping', 5)
            if self.result(lease, wd, res, mebel):
                conveyor.after_done(self, lease, wd, last)
            return
        if err_p.exists():
            e = json.loads(err_p.read_text())
            code = e.get('code') or 'pipeline_error'
            if code != 'waiting_capacity':                # «вернуть в очередь» — не отказ: плана не шлём
                self.plan_do_otkaza(jid, wd, etazhi)
            return self.fail(lease, wd, code, bool(e.get('retryable')), str(e.get('detail') or ''),
                             (int(e.get('retryAfterSec') or 0) or 30) if code == 'waiting_capacity' else None)   # etazhi: лимит подписки — позже, не через 30 с
        # убит сигналом (OOM, earlyoom) или упал без отчёта — один повтор (попыток 2); в причине — сигнал и хвост журнала
        why = child_failure('pipeline', rc, wd / 'pipeline.log')
        log(f'{jid}: {why}')
        self.plan_do_otkaza(jid, wd, etazhi)
        self.fail(lease, wd, 'pipeline_error', True, why)

    def plan_do_otkaza(self, jid: str, wd: Path, etazhi: bool) -> None:
        """Z120 (план устойчивости /try, слабое место 3): задание падает, а план агента уже построен (сбой в сверке, сборке 3D, по сроку) — шлём его на сервер ДО отказа,
        страница отказа покажет «Посмотреть планировку» (поле planReady, только у failed). Плана нет (упало на чтении листа) — ничего. Любой сбой отправки — только журнал: отказ
        задания от него не зависит и не прячется (fail вызывается следом всегда)."""
        if not etazhi:
            return
        try:
            if self.plan_file(wd, jid).is_file():
                log(f'{jid}: план агента есть — шлю до отказа ({"ok" if self.send_plan(jid, wd) else "не ушёл"})')
        except Exception as e:  # noqa: BLE001 — отправка плана не должна скрыть и подменить настоящий отказ
            log(f'{jid}: план до отказа не ушёл ({type(e).__name__}: {e})')

    def send_source(self, jid: str, d: Path) -> bool:
        """Превью чертежа (`<d>/source.webp`, `pipeline.add_preview`; T-20261112-52) → прод `POST …/<id>/source` (Bearer). Сбой — только
        журнал: тур без колонки чертежа (страница прячет её, если картинки нет)."""
        p = d / PREVIEW_FILE
        try:
            data = p.read_bytes()
        except OSError:
            return False
        if not data or len(data) > SOURCE_MAX:
            log(f'{jid}: превью чертежа {len(data)} Б — не шлю')
            return False
        st = self._post(f'/api/trial/worker/{jid}/source', {'id': jid, 'webp': base64.b64encode(data).decode('ascii')}, tries=3)
        log(f'{jid}: превью чертежа {len(data)} Б → {st}')
        return st == 200

    @staticmethod
    def plan_file(wd: Path, jid: str) -> Path:
        """План агента задания (`<задание>/etazhi/run/<sid>/opus/plan-clean.json`, где `try_etazhi.Ctx.opus`)."""
        return wd / 'etazhi' / 'run' / try_trace.sid_of(jid) / 'opus' / 'plan-clean.json'

    def agent_plan(self, jid: str, wd: Path) -> Path | None:
        """План агента для мебели по нейросети (режим 2): с сервера (`GET …/<id>/plan` — тот же, что воркер отправил `send_plan`), а не из папки первого
        прохода: у пересборки своя папка, а прежняя могла быть убрана или лежать на другой машине. → путь копии в папке пересборки | None (сбой —
        журнал: подтверждение уйдёт версией «стены и проёмы»)."""
        try:
            st, body = self.api.call('GET', f'/api/trial/worker/{jid}/plan', read_max=PLAN_MAX + 64 * 1024)
        except NetError as e:
            log(f'{jid}: план агента для мебели: {e}')
            return None
        plan = (body or {}).get('plan') if st == 200 else None
        if not isinstance(plan, dict):
            log(f'{jid}: плана агента для мебели нет ({st})')
            return None
        p = wd / 'plan-agent.json'
        p.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
        return p

    def base_bundle(self, jid: str, rid: str, lease: dict, wd: Path, guard: bool = False) -> Path | None:
        """Z30 Ф2б: версия данных страницы, от которой считает пересборка (`GET rebuild/<id>/base` под арендой), — для переноса ракурсов неправленых комнат.
        Только при `fon_kamery` и режиме 2. Любой сбой (сеть, 409/410, не данные тура) → None: считаем всё, как раньше — перенос ускорение, не условие."""
        if not (self.cfg.etazhi_furnish and self.cfg.etazhi_nejroset and (guard or self.cfg.fon_kamery)):   # guard — охрана «мебели не меньше, чем в действующей версии»
            return None
        dest = wd / ('bundle-guard.json' if guard else 'bundle-base.json')
        try:
            st, info = self.api.call('GET', f'/api/trial/worker/rebuild/{rid}/base', stream_to=dest, max_bytes=BASE_MAX,
                                     headers={'X-Trial-Attempt': str(lease['attempt']), 'X-Trial-Lease': lease['leaseToken']})
        except NetError as e:
            log(f'{jid}: версия-основа для ракурсов: {e} — считаем все ракурсы')
            return None
        if st != 200 or (info or {}).get('too_large') or not dest.is_file():
            log(f'{jid}: версии-основы нет (http {st}) — считаем все ракурсы')
            return None
        return dest

    def fon_plan(self, jid: str, wd: Path) -> Path | None:
        """Z30 Ф1: план агента для мебели сразу после стен — только при `fon_mebel` и режиме 2 (`TRIAL_ETAZHI_FURNISH=2`), иначе None (первый проход — как был:
        одна версия «стены»). План берём с сервера, как у подтверждения (`agent_plan`): воркер только что его отправил (`send_plan`)."""
        if not (self.cfg.fon_mebel and self.cfg.etazhi_furnish and self.cfg.etazhi_nejroset):
            return None
        return self.agent_plan(jid, wd)

    def send_plan(self, jid: str, wd: Path) -> bool:
        """План агента → прод `POST …/<id>/plan` (Bearer) — кнопка «Посмотреть в 3D» (planwalk) на Э4. Тело `{id, plan}`; файла нет или он
        больше 2 МБ — тихо пропустить (кнопки не будет); сбой — только журнал. Сервер хранит его и как ИСХОДНЫЙ (правки С4 ложатся на него)."""
        try:
            data = self.plan_file(wd, jid).read_bytes()
        except OSError:
            return False
        if not data or len(data) > PLAN_MAX:
            log(f'{jid}: план агента {len(data)} Б — не шлю')
            return False
        try:
            plan = json.loads(data)
        except ValueError:
            log(f'{jid}: план агента — не JSON, не шлю')
            return False
        return self._plan_out(jid, plan, edited=False)

    def _plan_out(self, jid: str, plan: dict, edited: bool) -> bool:
        """План → прод. Комнатам без площади с листа — площадь внутри стен (`plan_edits.fill_areas`): одно число для 3D и 2D (С4)."""
        import plan_edits
        try:
            plan = plan_edits.ubrat_sluzhebnoe(plan, log=lambda m: log(f'{jid}: {m}'))   # в Planwalk только ключи его строгой схемы (наши служебные — нет)
        except Exception as e:  # noqa: BLE001 — не отнимать кнопку 3D: план как есть
            log(f'{jid}: служебные поля плана не убраны ({type(e).__name__}: {e}) — шлю как есть')
        try:
            plan = plan_edits.fill_areas(plan)
        except Exception as e:  # noqa: BLE001 — кривой контур не должен отнять кнопку 3D: план как есть, Planwalk посчитает сам
            log(f'{jid}: площади плана не посчитаны ({type(e).__name__}: {e}) — шлю как есть')
        try:
            plan = plan_edits.vpisat_proyomy(plan, log=lambda m: log(f'{jid}: {m}'))   # проём — внутри своей стены (окно без высоты на парапете 1 м → E007 в Planwalk)
        except Exception as e:  # noqa: BLE001 — не отнимать кнопку 3D: план как есть
            log(f'{jid}: проёмы плана не приведены к стенам ({type(e).__name__}: {e}) — шлю как есть')
        try:
            import korobki
            plan = korobki.dobavit_v_plan(plan, log=lambda m: log(f'{jid}: {m}'))   # мебель в 3D: высота и «есть товар» (try-korobki.json; выкл — план тот же)
        except Exception as e:  # noqa: BLE001 — не отнимать кнопку 3D: план как есть
            log(f'{jid}: коробки мебели не добавлены ({type(e).__name__}: {e}) — шлю как есть')
        text = json.dumps(plan, ensure_ascii=False, separators=(',', ':'))
        if len(text) > PLAN_MAX:
            log(f'{jid}: план {len(text)} зн. — не шлю')
            return False
        st = self._post(f'/api/trial/worker/{jid}/plan', {'id': jid, 'plan': plan, **({'edited': True} if edited else {})}, tries=3)
        log(f'{jid}: план {"с правками окон и дверей " if edited else "агента "}{len(text)} зн. → {st}')
        return st == 200

    def send_edited_plan(self, jid: str, edited_result: dict) -> bool:
        """После пересборки правки (С4): исходный план агента с сервера (`GET …/<id>/plan`, Bearer) + итог проёмов `edited_result`
        (`plan_edits.from_result`) → план для 3D (`edited: true` — исходный на сервере не меняется). Сбой — журнал: 3D остаётся прежним."""
        import plan_edits
        try:
            st, body = self.api.call('GET', f'/api/trial/worker/{jid}/plan', read_max=PLAN_MAX + 64 * 1024)
        except NetError as e:
            log(f'{jid}: исходный план: {e}')
            return False
        plan = (body or {}).get('plan') if st == 200 else None
        if not isinstance(plan, dict):
            log(f'{jid}: исходного плана нет ({st}) — 3D без правок')
            return False
        try:
            plan = plan_edits.from_result(plan, edited_result, log=lambda m: log(f'{jid}: {m}'))
        except Exception as e:  # noqa: BLE001 — перенос правок не должен ронять воркер
            log(f'{jid}: правки на план 3D не легли ({type(e).__name__}: {e})')
            return False
        return self._plan_out(jid, plan, edited=True)

    def rebuild_skills(self) -> dict:
        """Что воркер умеет из пересборок (claim): прежний путь с мебелью — всё; путь Этажей — только `edit` (окна и двери владельца, С4)."""
        oblast = {'rebuilds': True, 'oblast': True} if os.environ.get('TRIAL_DORABOTKA') == '1' else {}   # «Поправить рамкой» (Z44 К5в): только при флаге
        if self.cfg.lane == 'partner':                                               # воркер партнёров (Z177 Д1): по умолчанию пересборок нет; правки агента (edit, «Сохранить» фоном, «Поправить рамкой») —
            if os.environ.get('TRIAL_PARTNER_REBUILDS') == '1' and self.cfg.reader == 'etazhi':   # только при TRIAL_PARTNER_REBUILDS=1 и на пути Этажей; listing/reparse/furnish партнёру сервер не отдаёт
                return {'rebuilds': True, 'edit': True, 'fon': True, **oblast}
            return {}
        if self.cfg.lane == 'reserve':                                               # запасной (Z195-Э3): только новые задания, пересборки остаются дому
            return {}
        if self.cfg.furnish:
            return {'rebuilds': True, 'listing': True, 'edit': True, 'reparse': True, **({'fon': True} if self.cfg.reader == 'etazhi' else {}), **oblast}
        if self.cfg.reader == 'etazhi':
            return {'rebuilds': True, 'edit': True, 'fon': True, **oblast}      # fon — фоновая пересборка по «Сохранить» (Z30 Ф8): без этого признака сервер её не отдаёт
        return oblast

    def send_komnaty(self, lease: dict, wd: Path) -> None:
        """Таблица комнат готова (фаза `komnaty`) → прод: задание ЖДЁТ «Далее» (аренда снимается, попытка не тратится). Сбой — задание в
        очередь заново (`internal`, повторяемый): таблицу соберёт следующая попытка по лежащим ответам читателей."""
        jid = lease['id']
        try:
            doc = json.loads((wd / KOMNATY_EKRAN).read_text(encoding='utf-8'))
        except (OSError, ValueError) as e:
            return self.fail(lease, wd, 'pipeline_error', False, f'komnaty-ekran: {e}')
        sajt = sajt_ekrana(wd)
        if sajt:                                     # «Взято с сайта» под таблицей (T-try-imya-fajla) — то, что ушло в таблицу текстом объявления
            doc['sajt'] = sajt
        st = self._post('/api/trial/worker/komnaty', {**lease, 'doc': doc, 'spentUsd': self.spent(wd)})
        if st == 200:
            self.streak = 0
            self.done.append((jid, 'komnaty'))
            log(f'{jid}: таблица комнат на экране — ждём «Далее»')
        elif st == 409:
            self.done.append((jid, 'lost'))
            log(f'{jid}: таблица не принята — аренда потеряна')
        elif st in (413, 422):
            self.fail(lease, wd, 'pipeline_error', False, f'komnaty rejected {st}')
        else:
            self.fail(lease, wd, 'internal', True, f'komnaty http {st}')

    def flush_trace(self, lease: dict, ok: bool, error: str | None = None) -> int | None:
        """Шаги задания (вызовы моделей, `try_trace.collect`; шаг = вызов) → `POST /api/trial/worker/trace` под ТЕКУЩЕЙ арендой — до result/fail
        (после них аренда закрыта). Отказы без вызова, правки руками, вердикт сторожа, путь фактуры — в meta прогона. Копия фактуры за пределы
        24 ч — `try_trace.faktura`. Один раз на задание; сбой — только журнал: задание от записи шагов не зависит. → номер прогона или None."""
        tf, self.trace_for = getattr(self, 'trace_for', None), None
        if not tf or tf[0]['id'] != lease['id']:
            return None
        _, wd, phase = tf
        jid = lease['id']
        try:
            steps = try_trace.collect(wd, jid)
            meta = {'phase': phase, 'faktura': try_trace.faktura(wd, jid, steps), 'otkazy': try_trace.otkazy(wd, jid),
                    'snap': self.cfg.etazhi_snap or None}
            pr = wd / 'komnaty-pravki.json'
            if pr.is_file():
                meta['pravki'] = json.loads(pr.read_text(encoding='utf-8'))
            try:
                e = json.loads((wd / 'result.json').read_text(encoding='utf-8')).get('etazhi') or {}
            except (OSError, ValueError):
                e = {}
            meta.update({k: e[k] for k in ('verdict', 'verdictText', 'snapshot') if k in e})
            body = try_trace.fit_body({**lease, 'status': 'ok' if ok else 'error', 'error': (error or '')[:2000] or None, 'steps': steps, 'meta': meta})
            st, resp = self.post_json('/api/trial/worker/trace', body, tries=3)
            seq = (resp or {}).get('seq') if st == 200 else None
            log(f'{jid}: запись шагов ({len(steps)}) → {st}{f", прогон {seq}" if seq else ""}; фактура {meta["faktura"]}')
            return seq
        except Exception as e:  # noqa: BLE001 — запись шагов не роняет задание
            log(f'{jid}: запись шагов — {type(e).__name__}: {e}')
            return None

    # ── пересборка «Обустроить» (план agent-trial-08, Р1; T-20261109-27) ──
    def process_rebuild(self, rb: dict) -> None:
        """Пересборка от claim: аренда своя (id пересборки), результат стен — из Postgres (в ответе claim), итог — одна версия
        (`conveyor.Rebuild`). Потеря аренды — процессы стадий снимаются (`run_child` по `hb.lost`), ничего не публикуется."""
        self.zapomnit_postavil(str(rb.get('jobId', '')), rb)
        if rb.get('kind') == 'oblast':               # «Поправить рамкой» (Z44 К5в): свой путь, claim отдаёт только при `TRIAL_DORABOTKA=1`
            return self.process_oblast(rb)
        rid, jid = str(rb.get('id', '')), str(rb.get('jobId', ''))
        lease = {'id': rid, 'attempt': int(rb.get('attempt', 0)), 'leaseToken': str(rb.get('leaseToken', ''))}
        if not TOKEN_RE.match(jid) or not TOKEN_RE.match(rid) or not isinstance(rb.get('result'), dict):
            log(f'claim: странная пересборка {rid[:40]!r} задания {jid[:40]!r}')
            self.fail_rebuild(lease, self.cfg.base, 'internal', False, 'bad rebuild id, job id or result')
            return
        wd = self.cfg.base / jid / f'r{lease["attempt"]}-{rid[:6]}-{time.strftime("%H%M%S")}'
        wd.mkdir(parents=True, exist_ok=True)
        res_p = wd / 'result.json'
        res_p.write_text(json.dumps(rb['result'], ensure_ascii=False))
        text, edit, reparse = rb.get('kind') == 'listing', rb.get('kind') == 'edit', rb.get('kind') == 'reparse'
        edits = rb.get('edits') if isinstance(rb.get('edits'), list) else []    # правки комнат агента — к любой пересборке (T-20261110-36)
        ops = rb.get('openingEdits') if isinstance(rb.get('openingEdits'), list) else []   # окна и двери агента — так же (T-20261110-39)
        mime = rb.get('inputMime')
        if text and (mime not in EXT or not str(rb.get('listingText') or '').strip()):
            log(f'claim: пересборка по тексту {rid} без листа/текста ({mime!r})')
            self.fail_rebuild(lease, wd, 'internal', False, 'listing rebuild without mime or text')
            return
        if reparse and (mime not in EXT or not isinstance(rb.get('bundle'), str)):
            log(f'claim: «перечитать планировку» {rid} без листа/версии ({mime!r})')
            self.fail_rebuild(lease, wd, 'internal', False, 'reparse without mime or bundle')
            return
        etazhi = self.cfg.reader == 'etazhi' and not self.cfg.furnish
        if etazhi and not edit:                      # путь Этажей строит только стены: из пересборок — правка окон и дверей (С4)
            log(f'claim: пересборка {rid} вида {rb.get("kind")!r} на пути Этажей не ведётся')
            self.fail_rebuild(lease, wd, 'internal', False, f'etazhi: only edit rebuilds (got {str(rb.get("kind"))[:20]})')
            return
        # текст агента в журнал не пишем — только его длину
        person = text and rb.get('listingSource') == 'person'      # «текст» — JSON чисел человека (try-ploshchadi-01)
        what = (f'числа человека ({len(rb["listingText"])} зн.)' if person else f'текст агента ({len(rb["listingText"])} зн.)') if text else ('правка комнаты' if edit else
                                                                          '«перечитать планировку»' if reparse else '«Обустроить»')
        log(f'{jid}: {what} {rid} (попытка {lease["attempt"]}, комнаты {rb.get("rooms")}, правок {len(edits)}, проёмов {len(ops)}, '
            f'версия страницы {rb.get("baseVersion")})')
        hb = Heartbeat(self, lease, wd, path='/api/trial/worker/rebuild/heartbeat', with_stage=False)
        hb.start()
        self.tour_begin(jid)                          # ① «Обустроить» / правка / текст агента: те же рендеры по новой версии — машину греем так же (путь Этажей: фото тура нет — `tour_begin` молчит)
        t0 = time.time()
        cv = None
        try:
            if reparse:
                cv = conveyor.Reparse(self, lease, wd, hb, res_p, jid, rb.get('rooms') or [], str(rb.get('listingText') or ''), mime,
                                      EXT[mime], rb['bundle'], edits=edits, opening_edits=ops, approved=self.reparse_approved(jid),
                                      draft_edits=rb.get('draftEdits') if isinstance(rb.get('draftEdits'), list) else [],
                                      draft_opening_edits=rb.get('draftOpeningEdits') if isinstance(rb.get('draftOpeningEdits'), list) else [])
                end = cv.rebuild()
            elif text:
                cv = conveyor.ListingRebuild(self, lease, wd, hb, res_p, jid, rb.get('rooms') or [], str(rb['listingText']),
                                             mime, EXT[mime], edits=edits, opening_edits=ops, person=person)
                end = cv.rebuild()
            elif edit and etazhi:
                import etazhi_edit
                # Z30 Ф8: фоновая пересборка по «Сохранить» (`fon` в ответе claim) собирается как подтверждение (мебель), но сервер её подтверждением не считает: ворота клиента, черновики и автофото — не её
                confirm_like = rb.get('confirm') is True or rb.get('fon') is True
                cv = etazhi_edit.EtazhiEdit(self, lease, wd, hb, res_p, jid, rb.get('rooms') or [], edits, opening_edits=ops,
                                            confirm=confirm_like, furnish=self.cfg.etazhi_furnish,
                                            nejroset=self.cfg.etazhi_nejroset,
                                            plan_path=self.agent_plan(jid, wd) if self.cfg.etazhi_nejroset and confirm_like else None)
                if cv.opus and cv.opus_plan is not None and (edits or ops):     # без правок («Всё верно») пересборку закрывает сервер сам (Ф2а); с ними — ракурсы прочих комнат из основы
                    cv.opus_old = self.base_bundle(jid, rid, lease, wd)
                if cv.opus:
                    cv.opus_base = self.base_bundle(jid, rid, lease, wd, guard=True)
                end = cv.rebuild()
            elif edit:
                end = conveyor.EditRebuild(self, lease, wd, hb, res_p, jid, rb.get('rooms') or [], edits, opening_edits=ops,
                                           confirm=rb.get('confirm') is True).rebuild()
            else:
                end = conveyor.Rebuild(self, lease, wd, hb, res_p, jid, rb.get('rooms') or [], edits=edits, opening_edits=ops).rebuild()
        except Exception as e:                       # noqa: BLE001 — сбой кода конвейера: пересборка failed с кодом, воркер живёт
            log(f'{jid}: пересборка {rid}: {type(e).__name__}: {e}')
            end = 'failed:internal'
        finally:
            hb.stop_ev.set()
            hb.join(5)
            if not etazhi:
                self.tour_end(jid)
        log(f'{jid}: пересборка {rid} → {end}, {time.time() - t0:.1f} с')
        if end == 'published':
            self.streak = 0
            self.done.append((rid, 'rebuilt'))
            # перечитанный план (текст агента, «перечитать планировку») принят с новым `result` — его превью чертежа (раскладка вырезов
            # в новом `result.source.preview`); прежнюю картинку до публикации не трогаем: не принятая версия не разведёт их
            nr = getattr(cv, 'new_result', None)
            if isinstance(nr, dict) and (nr.get('source') or {}).get('preview'):
                self.send_source(jid, wd / 'plan')
            if etazhi and cv is not None:            # С4: те же окна и двери — в план для «Посмотреть в 3D»
                self.send_edited_plan(jid, cv.result)
        elif end in ('stale', 'lost'):               # stale — сервер уже пометил пересборку; lost — она не наша
            self.done.append((rid, end))
        elif end == 'stop':
            self.fail_rebuild(lease, wd, 'waiting_capacity', True, 'worker stopping')
        else:
            code = end.split(':', 1)[1] if end.startswith('failed:') else 'pipeline_error'
            self.fail_rebuild(lease, wd, code, code in ('pipeline_error', 'internal'), getattr(cv, 'detail', '') or end)

    def process_oblast(self, rb: dict) -> None:
        """«Поправить рамкой» (Z44 К5в): запрос из очереди → правка → журнал → версия. Данные — под арендой строки (`GET rebuild/<id>/oblast|base`), модель и сборка —
        в дочернем процессе (`dorabotka_try_cikl.py`), журнал К3 уходит на сайт ДО публикации (иначе 409 `zhurnal_missing`) — и принятой, и сбойной правки.
        Исход: `publish` | `fail` с кодом из `OBLAST_FAIL_CODES`; потеря аренды — ничего не публикуется."""
        import dorabotka_try_cikl as oc
        rid, jid = str(rb.get('id', '')), str(rb.get('jobId', ''))
        lease = {'id': rid, 'attempt': int(rb.get('attempt', 0)), 'leaseToken': str(rb.get('leaseToken', ''))}
        ob = rb.get('oblast')
        if not TOKEN_RE.match(jid) or not TOKEN_RE.match(rid) or not isinstance(ob, dict) or not isinstance(ob.get('nomer'), int) or not isinstance(ob.get('oblasti'), list):
            log(f'claim: странная правка рамкой {rid[:40]!r} задания {jid[:40]!r}')
            self.fail_rebuild(lease, self.cfg.base, 'internal', False, 'bad oblast claim')
            return
        nomer = ob['nomer']
        wd = self.cfg.base / jid / f'o{lease["attempt"]}-{rid[:6]}-{time.strftime("%H%M%S")}'
        wd.mkdir(parents=True, exist_ok=True)
        hdr = {'X-Trial-Attempt': str(lease['attempt']), 'X-Trial-Lease': lease['leaseToken']}
        log(f'{jid}: правка рамкой №{nomer} {rid} (попытка {lease["attempt"]}, рамок {len(ob["oblasti"])}, версия страницы {ob.get("bazaVersion")})')
        hb = Heartbeat(self, lease, wd, path='/api/trial/worker/rebuild/heartbeat', with_stage=False)
        hb.start()
        t0 = time.time()
        try:
            end = self._oblast(oc, lease, wd, hdr, jid, nomer, ob, hb)
        except NetError as e:
            log(f'{jid}: правка рамкой {rid}: {e}')
            end = ('fail', 'internal', True, f'net: {e}'[:300])
        except Exception as e:                       # noqa: BLE001 — сбой кода: правка failed с кодом, воркер живёт
            log(f'{jid}: правка рамкой {rid}: {type(e).__name__}: {e}')
            end = ('fail', 'sbor', False, f'{type(e).__name__}: {e}'[:300])
        finally:
            hb.stop_ev.set()
            hb.join(5)
        log(f'{jid}: правка рамкой {rid} → {end[0] if end[0] != "fail" else "fail:" + end[1]}, {time.time() - t0:.1f} с')
        if end[0] == 'published':
            self.streak = 0
            self.done.append((rid, 'rebuilt'))
        elif end[0] in ('stale', 'lost'):
            self.done.append((rid, end[0]))
        else:
            self.fail_rebuild(lease, wd, end[1], end[2], end[3])

    def _oblast(self, oc, lease: dict, wd: Path, hdr: dict, jid: str, nomer: int, ob: dict, hb: Heartbeat) -> tuple:
        """→ ('published',) | ('stale',) | ('lost',) | ('fail', код, повторять?, подробности)."""
        rid = lease['id']
        st, inp = self.api.call('GET', f'/api/trial/worker/rebuild/{rid}/oblast', headers=hdr, read_max=CLAIM_READ_MAX)
        if st == 409:
            return ('lost',)
        if st == 410:
            return ('fail', 'sbor', False, 'плана показанной версии нет на томе сайта')
        if st != 200 or not isinstance(inp, dict) or not isinstance(inp.get('plan'), dict):
            return ('fail', 'internal', True, f'oblast http {st}')
        dest = wd / 'bundle-base.json'
        st, info = self.api.call('GET', f'/api/trial/worker/rebuild/{rid}/base', headers=hdr, stream_to=dest, max_bytes=BASE_MAX)
        if st == 409:
            return ('lost',)
        if st != 200 or (info or {}).get('too_large') or not dest.is_file():
            return ('fail', 'sbor', False, f'данных тура показанной версии нет (http {st})')
        try:
            bundle_baza = json.loads(dest.read_text(encoding='utf-8'))
        except ValueError:
            return ('fail', 'sbor', False, 'данные тура показанной версии — не JSON')
        wd_baza = oc.najti_osnovu(self.cfg.base, jid)
        if wd_baza is None:
            return ('fail', 'sbor', False, 'нет рабочей папки исходного листа на этой машине (чистится по сроку или задание считала другая машина)')
        oc.podgotovit(wd, jid, nomer, ob['oblasti'], inp, bundle_baza, wd_baza)
        cmd = (self.cfg.stage_cmds or {}).get('oblast') or oc.CHILD_CMD
        t_zamer, rc, why = time.time(), None, 'isklyuchenie'
        try:
            rc, why = self.run_child([*cmd, str(wd)], wd / 'pipeline.log', oc.srok_dochernego_s(oc.W.pravila()), hb)
        finally:                                          # Z183-zamer цикл 1 (З3): «правка рамкой» идёт мимо conveyor._stage — одна строка konveyer:ramka вокруг дочернего процесса
            zamer_stadij.zapisat(wd, 'konveyer:ramka', t_zamer, rc=rc, prichina=why)
        if why == 'lost':
            return ('lost',)
        if why == 'stop':
            return ('fail', 'waiting_capacity', True, 'worker stopping')
        if why == 'timeout':
            return ('fail', 'timeout', False, 'правка не уложилась в срок')
        try:
            itog = json.loads((wd / oc.ITOG).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return ('fail', 'sbor', False, f'дочерний процесс правки rc={rc} без итога (см. pipeline.log)')
        kind = itog.get('itog')
        code = None
        if kind == 'otkaz':
            code = oc.kod_sbya(itog.get('prichina'), itog.get('kod'))
        if kind != 'pozzhe':                         # журнал есть и у отказа (модель уже звали), и у принятой правки; у «позже» его нет
            files = oc.zhurnal_fajly(wd, nomer)
            if files is not None:
                st, resp = self.post_json(f'/api/trial/worker/rebuild/{rid}/zhurnal', {**lease, 'files': files})
                err = (resp or {}).get('error')
                if st == 409 and err == 'lease_lost':
                    return ('lost',)
                if st != 200:
                    log(f'{jid}: журнал правки №{nomer} не принят: http {st} {err}')
                    if kind == 'ok':
                        return ('fail', 'zhurnal', False, f'журнал правки не принят сайтом: http {st} {err}')
            elif kind == 'ok':
                return ('fail', 'zhurnal', False, 'журнал правки не записан на этой машине')
        if kind == 'pozzhe':
            return ('fail', 'pozzhe', False, str(itog.get('prichina'))[:300])
        if kind == 'otkaz':
            return ('fail', code, False, str(itog.get('prichina'))[:300])
        if kind != 'ok' or not isinstance(itog.get('tur'), dict) or not isinstance(itog.get('plan'), dict):
            return ('fail', 'sbor', False, f'итог правки не разобран: {str(kind)[:40]}')
        data = json.dumps(itog['tur'], ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        body = {**lease, 'jobId': jid, 'bundle': data.decode('utf-8'), 'sha256': hashlib.sha256(data).hexdigest(), 'plan': itog['plan'],
                'zametki': str(itog.get('zametki') or '')[:4000], 'spentUsd': self.spent(wd)}
        if isinstance(itog.get('result'), dict):
            body['result'] = itog['result']
        st, resp = self.post_json('/api/trial/worker/rebuild/publish', body)
        err = (resp or {}).get('error')
        if st == 200:
            log(f'{jid}: правка рамкой №{nomer} → версия {(resp or {}).get("version")}{" (повтор)" if (resp or {}).get("repeated") else ""}, {len(data)} Б')
            return ('published',)
        if st == 409 and err == 'stale':
            return ('stale',)
        if st == 409 and err == 'lease_lost':
            return ('lost',)
        if st == 409 and err == 'zhurnal_missing':
            return ('fail', 'zhurnal', False, 'сайт не нашёл журнал правки при публикации')
        if st in (413, 422, 409):
            return ('fail', 'sbor', False, f'сайт не принял версию: http {st} {err}')
        return ('fail', 'internal', True, f'publish http {st}')

    def reparse_approved(self, jid: str) -> list:
        """Одобренные ведущим находки сторожа «перечитать планировку» для тура (файл DEV `<base>/reparse-approve/<id>.json` — ключи
        `regress.guard_*`; пишет `reissue.py --reparse --approve`). Нет файла / битый — одобрений нет (разница не выходит)."""
        try:
            got = json.loads((self.cfg.base / 'reparse-approve' / f'{jid}.json').read_text(encoding='utf-8'))
            return [str(k) for k in got.get('keys') or []] if isinstance(got, dict) else []
        except (OSError, ValueError):
            return []

    def fail_rebuild(self, lease: dict, wd: Path, code: str, retryable: bool, detail: str = '') -> None:
        code = code if code in REBUILD_CODES else 'pipeline_error'
        st = self._post('/api/trial/worker/rebuild/fail',
                        {**lease, 'code': code, 'retryable': retryable, 'detail': detail[:2000], 'spentUsd': self.spent(wd)})
        log(f'{lease["id"]}: пересборка fail {code} retryable={retryable} → {st}')
        self.done.append((lease['id'], f'fail:{code}:{st}'))

    def istochnik_chteniya(self, lease: dict, wd: Path) -> str | None:
        """Источник ответа задания (`istochnik.opredelit`): запись стенда — по переменной повтора; платное — по тратам задания (`spent` > 0) и журналу переходов на API;
        иначе подписка. Только воркер партнёров: у воркера /try пакета нет, поле не шлём (прежнее поведение). Сбой определения — поля нет (сервер спишет как раньше), а не молчаливый «бесплатно»."""
        if not (self.cfg.lane == 'partner' or (self.cfg.lane == 'reserve' and lease.get('partner') is True)):   # запасной — только у заданий партнёров (у людей пакета нет)
            return None
        try:
            avto = False
            if not (os.environ.get(POVTOR) or '').strip():
                import api_opus
                avto = api_opus.perehodov_zadaniya(str(lease.get('id') or '')) > 0
            return istochnik.opredelit(bool((os.environ.get(POVTOR) or '').strip()), 1 if self.spent(wd) > 0 else 0, avto, 1)
        except Exception as e:          # noqa: BLE001 — определение источника не должно ронять сдачу результата
            log(f'{lease.get("id")}: источник чтения не определён ({type(e).__name__}) — поле не шлю')
            return None

    def result(self, lease: dict, wd: Path, res: dict, mebel: bool | None = None) -> bool:
        self.flush_trace(lease, True)
        body = {**lease, 'result': res, 'spentUsd': self.spent(wd), **({'furniture': mebel} if mebel is not None else {})}   # furniture — только воркер партнёров с мебелью (Z152)
        body = istochnik.telo_rezultata(body, self.istochnik_chteniya(lease, wd))   # откуда ответ (TG 611): запись/кэш пакет партнёра не списывают
        st = self._post('/api/trial/worker/result', body)
        if st == 200:
            self.streak = 0
            self.done.append((lease['id'], 'done'))
            log(f'{lease["id"]}: результат принят')
            return True
        if st == 409:
            self.done.append((lease['id'], 'lost'))
            log(f'{lease["id"]}: результат не принят — аренда потеряна')
        elif st in (413, 422):
            self.fail(lease, wd, 'pipeline_error', False, f'result rejected {st}')
        else:
            self.fail(lease, wd, 'internal', True, f'result http {st}')
        return False

    # ── уборка DEV: файл владельца не держим дольше прода ──
    def janitor(self, now: float | None = None) -> list:
        now = now or time.time()
        if now - self.last_clean < 3600:
            return []
        self.last_clean = now
        gone = []
        base = self.cfg.base
        if not base.is_dir():
            return gone
        for d in base.iterdir():
            if d.is_symlink() or not d.is_dir():
                continue
            if TOKEN_RE.match(d.name):
                # задание ждёт «Далее» на экране таблицы (С1) — папку с ответами читателей держим, пока на проде жив файл задания
                keep = KOMNATY_KEEP_DAYS * 86400 if _waits_next(d) else self.cfg.keep_hours * 3600
            elif d.name == 'vlm-cache':
                for v in d.iterdir():
                    if v.is_dir() and not v.is_symlink() and now - _newest(v) > self.cfg.vlm_keep_days * 86400:
                        shutil.rmtree(v, ignore_errors=True)
                        gone.append(str(v))
                continue
            else:
                continue
            if now - _newest(d) > keep:
                shutil.rmtree(d, ignore_errors=True)
                gone.append(str(d))
        if gone:
            log(f'уборка: удалено папок {len(gone)}')
        return gone


def _waits_next(d: Path) -> bool:
    """В папке задания есть попытка с экраном таблицы и без итога — задание ждёт «Далее» (С1)."""
    return any(a.is_dir() and not a.is_symlink() and (a / KOMNATY_EKRAN).is_file() and not (a / 'result.json').exists()
               and not (a / 'error.json').exists() for a in d.glob('a*'))


def _newest(d: Path) -> float:
    t = d.stat().st_mtime
    for p in d.rglob('*'):
        try:
            t = max(t, p.lstat().st_mtime)
        except OSError:
            pass
    return t


def sverit_vybor(cfg) -> None:
    """При старте: выбор учёток выше стопа читалки снимка → ❗ в журнал (советник 17 § 4; та же функция даёт строку в обход через snimok_sverka)."""
    if cfg.reader != 'etazhi':
        return
    try:
        import snimok_sverka
        why = snimok_sverka.vybor_vyshe_stopa(cfg.etazhi_snap)
    except Exception as e:  # noqa: BLE001
        why = f'выбор учёток и стоп читалки не сверены: {type(e).__name__}: {str(e)[:200]}'
    if why:
        log(f'❗ {why}')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='настройки и предохранитель; заданий не брать')
    a = ap.parse_args(argv)
    cfg = Cfg.from_env()
    import povtor_zapisi as PZ                                 # повтор записи стенда (Z101): ВСЕМ детям воркера (чтение, комментарии, доработка) — заглушка вместо claude
    os.environ.update(PZ.env_agenta())                         # и счётчика лимита; без TRIAL_POVTOR_ZAPISI — пусто, ничего не меняется
    if not cfg.token:
        log('нет TRIAL_WORKER_TOKEN в окружении (юнит: EnvironmentFile=%h/.config/remlab/env) — выход')
        return 2
    w = Worker(cfg)
    sverit_vybor(cfg)
    if a.check:
        log(f'url={cfg.url} worker={cfg.worker_id} base={cfg.base} token=задан ({len(cfg.token)} симв.)')
        log(f'предохранитель: {w.breaker() or "нет — брал бы задания"}')
        if cfg.pool_max != 1:
            n, free = w.pool_limit()
            log(f'пул: потолок {cfg.pool_max or "нет"}, на {cfg.pool_mb:g} МБ/лист; сейчас потянул бы {n} одновременно (ОЗУ свободно {free:.1f} ГБ, учётки: {w.acct_room() if cfg.reader == "etazhi" else "не считаются"})')
        return 0

    def _stop(sig, _frm):
        log(f'сигнал {sig}: останавливаюсь')
        w.stop.set()
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, _stop)
    cfg.base.mkdir(parents=True, exist_ok=True)
    log(f'{VERSION} старт: {cfg.url} как {cfg.worker_id}')
    if cfg.reader == 'etazhi':
        try:                              # рассылка трат по API — отдельный поток; её сбой воркеру не мешает
            import tg_money
            tg_money.start_fon(log)
        except Exception as e:  # noqa: BLE001
            log(f'бот трат не запущен: {type(e).__name__}')
    w.loop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
