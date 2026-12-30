#!/usr/bin/env python3
"""T-try-etazhi-1 (ADR-0498; владелец TG 4214/4216/4233): /try читает планировку ПУТЁМ ЭТАЖЕЙ — тем, что мы отлаживаем, а не прежним `pipeline.py`.

Включается настройкой воркера `TRIAL_READER=etazhi` (`worker.py`; умолчание `legacy` — всё как было). Этот файл — процесс-«задание» вместо
`pipeline.py job` (те же аргументы, те же файлы выхода: `stage`, `spent`, `result.json`, `error.json`, `source.webp`), поэтому воркер, сердцебиение и
сайт не знают разницы. Весь код чтения — из СНИМКА (папка `voronka/versii/<время>` по указателю ZHIVOY, или путь из `TRIAL_ETAZHI_SNAP`); ни строки
из живой `voronka`. Перед КАЖДЫМ прогоном SHA256SUMS снимка сверяется (и хеш самого списка — с указателем): не сошлось — явный отказ задания с причиной.

Цепочка одного листа (всё — готовые части снимка, здесь только склейка):
  лист → `pipeline.prepare` (PDF/картинка → sheet.png) → папка листа `plans/<id>/{plan.png,listing.json}` (добавка для агента — только объявление по ссылке,
  иначе NO_LISTING; слова человека агенту не идут — урок 1103)
  → ОДИН вызов читателя подписей `reader_v2` (labels5, ≈ $0,0046) → таблица комнат `komnaty.json` (читатель `labels6-try` ≈ $0,003 + `komnaty_tablica`)
  → [фаза `komnaty`: экран Э2 `komnaty-ekran.json`, конец; фаза `build` после «Далее» — с правками `komnaty-pravki.json`, дальше] → `run_sb100.agent.py` снимка: агент Opus по подписке (`opus_agent`) →
  чистка → сверка с подписями (labels5 того же вызова) → статус наложения → сторож → `plan_to_result.py` снимка → `result.json`.
Ответ labels5 идёт и сторожу, и экранам площадей: `labels5_as_labels4` — тонкий вид «как у labels4» для `ask_areas` (логику экранов не трогаем).

Масштаб (`decide_scale`): по общей площади — человека / объявления / подписей листа (статус `area`), когда сумма комнат ответа сходится с ней; нет площади
или не сошлось — «масштаб не подтверждён» (`not_verified`, страница: лист | ответ без 3D в метрах). Типовой масштаб не подставляется.
Мебели и фото тура на этом пути нет (воркер: furnish выкл); «перечитать / текст / числа» воркер при etazhi не берёт (claim без пересборок).

  python tools/floorplan/try_etazhi.py job --input … --mime … --workdir … --job-id … [--listing-file …] [--sajt-file …] [--person-file …] [--snap …] [--phase all|komnaty|build]
  python tools/floorplan/try_etazhi.py check [--snap …]          # снимок и очередь сейчас (задание не берёт)
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'ops'))
sys.path.insert(0, str(HERE))
import povtor_zapisi as PZ  # noqa: E402 — повтор записи стенда (Z101): без TRIAL_POVTOR_ZAPISI ничего не меняет
import srok_vniz as SV  # noqa: E402 — срок вниз (Z120): крайний час агента для учёток и API

ZHIVOY_DEFAULT = '~/remlab-logs/etazhi-walls/voronka/ZHIVOY'   # строка 1 — папка снимка (от папки указателя), строка 2 — sha256 его SHA256SUMS
RUNNER = 'run_sb100.agent.py'
READER_PY_DEFAULT = '~/venvs/nc-models/bin/python'             # как у экзамена (KAK-ZAPUSKAT / run_rezerv); нет файла — тот же питон, что у воркера
DAY_CAP_DEFAULT = 100                                          # прогонов агентом за 24 ч на ВСЮ /try (TRIAL_ETAZHI_DAY_CAP; С1 — 100, TG 1963/1966)
FIVE_PAUSE_DEFAULT = 70                                        # % пятичасового окна (как opus_agent.FIVE_PAUSE); стопа недели у /try нет (TG 1963/1966)
LABELS5_CAP_USD = 0.30                                         # потолок денег на ОДИН лист: один вызов labels5 (≈ $0,005, худший $0,054)
NO_LISTING = 'no listing text was provided for this sheet; the sheet itself is all there is'
LISTING_MAX = 1500                                             # знаков текста объявления в добавке для агента
SCALE_RULES_PATH = HERE / 'try_scale_rules.json'               # пороги масштаба по площади внутри стен (один источник; SCALE_LIN по осям снят 30.11)
AGENT_SROK_DEFAULT = 600.0                                     # с: срок чтения листа агентом (TRIAL_AGENT_SROK_S) — ответа нет → обрыв без второй попытки (TG 2561)
SENTINEL_AGENT_WAIT = 'agent'
# С1 (план try-skvoznoy-02): задание в две фазы. `komnaty` — подписи и таблица комнат → `komnaty-ekran.json` (экран Э2), агент НЕ зовётся;
# `build` — после «Далее» человека (правки — `komnaty-pravki.json`), в той же папке: лежащие ответы читателей не перезапрашиваются. `all` — одним ходом (проверка руками).
PHASES = ('all', 'komnaty', 'build')
EKRAN_FILE = 'komnaty-ekran.json'


class EtazhiError(Exception):
    """Сбой задания на пути Этажей: код — из закрытого списка сайта (`trialErrorCode`), `retryable` — повторит ли воркер."""

    def __init__(self, code: str, retryable: bool, detail: str, retry_after: int | None = None):
        super().__init__(detail)
        self.code, self.retryable, self.detail, self.retry_after = code, retryable, detail, retry_after


def log(msg: str) -> None:
    print(f'[try_etazhi] {msg}', flush=True)


def _atomic(path: Path, text: str) -> None:
    tmp = path.with_name('.' + path.name + '.tmp')
    tmp.write_text(text, encoding='utf-8')
    os.replace(tmp, path)


def sha_file(p) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


# ── снимок ──────────────────────────────────────────────────────────────────────────────────────────────────

def verify_snapshot(d) -> tuple[int | None, list]:
    """SHA256SUMS снимка = его копии (образец — `run_sb100.verify_snapshot`). → (число файлов, расхождения); нет списка — (None, ['нет SHA256SUMS'])."""
    d = str(d)
    p = d + '/SHA256SUMS'
    if not os.path.exists(p):
        return None, ['нет SHA256SUMS']
    bad, n = [], 0
    for ln in open(p, encoding='utf-8'):
        if not ln.strip():
            continue
        h, f = ln.split(None, 1)
        f = f.strip().lstrip('*')
        n += 1
        if not os.path.exists(d + '/' + f) or sha_file(d + '/' + f) != h:
            bad.append(f)
    return n, bad


def snapshot_date(name: str) -> str:
    m = re.match(r'^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})$', name)
    return f'{m.group(3)}.{m.group(2)}.{m.group(1)} {m.group(4)}:{m.group(5)} (Лондон)' if m else name


SNAP_NAME_MAX, SNAP_DATE_MAX = 40, 60       # `contracts/trial.ts` → etazhi.snapshot: длиннее — сайт отвечает 422 и лист падает на export (z47-002, 17.12)


def snap_dlya_result(snap: dict) -> dict:
    """Снимок для result.json: имя и дата — по пределам контракта сайта (имя снимка может быть длиннее: «…-pripiska-plosk»), полное имя — в журнале."""
    return {'name': snap['name'][:SNAP_NAME_MAX], 'sha256': snap['sums_sha'], 'date': snap['date'][:SNAP_DATE_MAX]}


SNAP_NUZHNYE = (RUNNER,'reader_v2.py', 'plan_to_result.py')   # без этих файлов снимок читать нечем (проверяет и resolve_snapshot, и сторож snimok_sverka)


def snapshot_dir(spec: str | None = None, zhivoy: str | None = None) -> tuple:
    """ГДЕ лежит снимок: `spec` (TRIAL_ETAZHI_SNAP) — папка снимка или файл-указатель; пусто — ZHIVOY (`zhivoy` / TRIAL_ETAZHI_ZHIVOY / ZHIVOY_DEFAULT).
    → (папка снимка, sha256 его SHA256SUMS из указателя | None); снимка нет / указатель пуст — EtazhiError. Единственное место, где решается «какой снимок живой»:
    им пользуются `resolve_snapshot` (каждое задание сайта) и сторож `tools/ops/snimok_sverka.py` (T-20261206-02)."""
    zp = Path(os.path.expanduser(zhivoy or os.environ.get('TRIAL_ETAZHI_ZHIVOY') or ZHIVOY_DEFAULT))
    src = Path(os.path.expanduser(spec)) if spec else zp
    ptr_sha = None
    if src.is_file():
        lines = [x.strip() for x in src.read_text(encoding='utf-8').splitlines() if x.strip()]
        if not lines:
            raise EtazhiError('pipeline_error', False, f'etazhi: указатель снимка {src} пуст')
        d = (src.parent / lines[0]).resolve()
        ptr_sha = lines[1] if len(lines) > 1 else None
    elif src.is_dir():
        d = src.resolve()
    else:
        raise EtazhiError('pipeline_error', False, f'etazhi: снимок {src} не найден')
    return d, ptr_sha


def resolve_snapshot(spec: str | None = None, zhivoy: str | None = None) -> dict:
    """Снимок кода для чтения: `spec` (TRIAL_ETAZHI_SNAP) — папка снимка или файл-указатель; пусто — ZHIVOY. Сверяет SHA256SUMS всех файлов и (у указателя)
    хеш самого списка. → {'dir', 'name', 'sums_sha', 'files', 'date'}; не сошлось — EtazhiError(pipeline_error, без повтора) с причиной."""
    d, ptr_sha = snapshot_dir(spec, zhivoy)
    n, bad = verify_snapshot(d)
    if n is None or bad:
        raise EtazhiError('pipeline_error', False, f'etazhi: снимок {d.name} не сошёлся с SHA256SUMS: {", ".join(bad[:8])}{" …" if len(bad) > 8 else ""}')
    sums = sha_file(d / 'SHA256SUMS')
    if ptr_sha and sums != ptr_sha:
        raise EtazhiError('pipeline_error', False, f'etazhi: SHA256SUMS снимка {d.name} ({sums[:12]}…) ≠ указатель ({ptr_sha[:12]}…)')
    for need in SNAP_NUZHNYE:
        if not (d / need).exists():
            raise EtazhiError('pipeline_error', False, f'etazhi: в снимке {d.name} нет {need}')
    if spec:
        pravila_snimka(d)
    return {'dir': str(d), 'name': d.name, 'sums_sha': sums, 'files': n, 'date': snapshot_date(d.name)}


def pravila_snimka(d) -> None:
    """Явный снимок (--snap, TRIAL_ETAZHI_SNAP) держит правила не как main → pipeline_error с причиной и командой пересборки (T-20261219-staryj-snimok: проба балкона шла со стопом
    недели 60 % вместо принятого 97 %). Живой ZHIVOY отсюда не проверяется (его сторожит `snimok_sverka`, задания сайта не роняем). Осознанное отставание — SNIMOK_OTSTAVANIE='TG N: причина'."""
    sys.path.insert(0, str(HERE.parent / 'ops'))
    import snimok_pravila as SP
    try:
        r = SP.proverit(d, SP.chitat_main_git(os.environ.get('SNIMOK_PRAVILA_REF') or 'origin/main'))
    except (SP.NeSvereno, OSError, ValueError, SyntaxError) as e:
        if SP.otstavanie():
            return
        raise EtazhiError('pipeline_error', False, f'etazhi: правила снимка {Path(d).name} не сверены с main: {e}') from e
    if not r['ok'] and not SP.otstavanie():
        raise EtazhiError('pipeline_error', False, 'etazhi: ' + SP.tekst_otkaza(Path(d).name, r, os.environ.get('SNIMOK_PRAVILA_REF') or 'origin/main'))


# ── потолок прогонов и страж недели ────────────────────────────────────────────────────────────────────────────

def runs_file(base) -> Path:
    return Path(base) / 'etazhi-runs.jsonl'


def runs_last_day(base, now: float | None = None) -> int:
    now = time.time() if now is None else now
    n = 0
    try:
        for ln in open(runs_file(base), encoding='utf-8'):
            try:
                if now - float(json.loads(ln).get('t', 0)) < 86400:
                    n += 1
            except (ValueError, TypeError, AttributeError):
                continue
    except OSError:
        pass
    return n


def record_run(base, job_id: str, now: float | None = None) -> None:
    Path(base).mkdir(parents=True, exist_ok=True)
    with open(runs_file(base), 'a', encoding='utf-8') as f:
        f.write(json.dumps({'t': time.time() if now is None else now, 'job': job_id}) + '\n')


def runs_ids_last_day(base, now: float | None = None) -> set:
    """Номера заданий, чей прогон агента уже записан за 24 ч (`record_run`) — чтобы пул воркера не считал их дважды как «ещё не записанные» (`queue_busy(pending=…)`)."""
    now = time.time() if now is None else now
    ids = set()
    try:
        for ln in open(runs_file(base), encoding='utf-8'):
            try:
                row = json.loads(ln)
                if now - float(row.get('t', 0)) < 86400 and row.get('job') is not None:
                    ids.add(str(row['job']))
            except (ValueError, TypeError, AttributeError):
                continue
    except OSError:
        pass
    return ids


def day_cap(env=os.environ) -> int:
    """Действующий суточный потолок прогонов: `TRIAL_ETAZHI_DAY_CAP` процесса (drop-in `day-cap.conf` — после перезапуска воркера), иначе DAY_CAP_DEFAULT."""
    try:
        return int(env.get('TRIAL_ETAZHI_DAY_CAP', DAY_CAP_DEFAULT))
    except ValueError:
        return DAY_CAP_DEFAULT


def runs_times_last_day(base, now: float | None = None) -> list:
    """Времена записанных прогонов за 24 ч, по возрастанию."""
    now = time.time() if now is None else now
    ts = []
    try:
        for ln in open(runs_file(base), encoding='utf-8'):
            try:
                t = float(json.loads(ln).get('t', 0))
                if now - t < 86400:
                    ts.append(t)
            except (ValueError, TypeError, AttributeError):
                continue
    except OSError:
        pass
    return sorted(ts)


def cap_status(base, env=os.environ, now: float | None = None, pending=()) -> dict:
    """Состояние суточного потолка: {cap, used, left, free_at}. `used` — записанные за 24 ч + ещё не записанные из `pending` (как в `queue_busy`);
    `left` = cap − used (может быть < 0); `free_at` — время (epoch), когда освободится место, если потолок упёрт: прогон, чей срок в 24 ч истекает
    первым из тех, что держат потолок. Если упор целиком из незаписанных заданий в пути — None (время неизвестно)."""
    now = time.time() if now is None else now
    cap = day_cap(env)
    ts = runs_times_last_day(base, now)
    wait = {str(p) for p in pending}
    if wait:
        wait -= runs_ids_last_day(base, now)
    used = len(ts) + len(wait)
    free_at = None
    if used >= cap:
        i = used - cap
        if i < len(ts):
            free_at = ts[i] + 86400
    return {'cap': cap, 'used': used, 'left': cap - used, 'free_at': free_at, 'in_flight': len(wait)}


def free_at_text(free_at: float | None) -> str:
    """Для причины паузы: « — освободится в ЧЧ:ММ UTC; свободно с 2026-12-18T08:12:00Z» (сайт берёт вторую часть) или пусто."""
    if free_at is None:
        return ''
    g = time.gmtime(free_at)
    return f' — освободится в {time.strftime("%H:%M", g)} UTC; свободно с {time.strftime("%Y-%m-%dT%H:%M:%SZ", g)}'


POTOLOK_FILE = 'etazhi-potolok.json'
POTOLOK_ALARM_PCT = 90                                       # тревога директору при потолке ≥ 90 % действующего (владелец TG 7431/7433)


def potolok_file(base) -> Path:
    return Path(base) / POTOLOK_FILE


def write_potolok(base, env=os.environ, now: float | None = None, pending=(), queued: int | None = None) -> dict:
    """Статус потолка для страницы сотни/сторожей: `<base>/etazhi-potolok.json` {t, cap, used, left, free_at (ISO UTC или null), in_flight, queued}; пишет воркер, потолок — ДЕЙСТВУЮЩИЙ (его env).
    `queued` — сколько заданий стоит в очереди сервера (воркер их ещё не взял, в `used` их нет); None — не узнали (сервер не отвечает / старый сервер).
    Запись атомарная (временный файл → rename): читатель не увидит половину. Возвращает словарь статуса (free_at — epoch)."""
    now = time.time() if now is None else now
    st = cap_status(base, env, now, pending)
    out = {**st, 't': now, 'queued': queued, 'free_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(st['free_at'])) if st['free_at'] else None}
    Path(base).mkdir(parents=True, exist_ok=True)
    tmp = potolok_file(base).with_suffix('.tmp')
    tmp.write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, potolok_file(base))
    return st


def read_potolok(base, now: float | None = None, max_age_s: float = 300) -> dict | None:
    """Свежий статус воркера или None (нет файла / старше max_age_s / не разобран — воркер не пишет, потолок неизвестен)."""
    now = time.time() if now is None else now
    try:
        d = json.loads(potolok_file(base).read_text(encoding='utf-8'))
        if now - float(d['t']) > max_age_s:
            return None
        q = d.get('queued')
        return {k: d[k] for k in ('cap', 'used', 'left')} | {'free_at': d.get('free_at'), 't': float(d['t']), 'queued': q if isinstance(q, int) and q >= 0 else None}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def trevoga_file(env=os.environ) -> Path:
    return Path(env.get('TRIAL_TREVOGA_FILE') or Path.home() / 'remlab-logs' / 'trevogi-direktora.log')


def potolok_trevoga(st: dict, armed: bool, env=os.environ, now: float | None = None) -> tuple[bool, str | None]:
    """Сторож потолка: ≥ POTOLOK_ALARM_PCT % действующего потолка → ОДНА строка тревоги в журнал директора (`trevoga_file`) за переход через порог; опустился ниже —
    сторож взводится снова. → (взведён ли сторож дальше, строка или None). `armed` — можно слать тревогу."""
    pct = 100.0 * st['used'] / st['cap'] if st['cap'] > 0 else 100.0
    if pct < POTOLOK_ALARM_PCT:
        return True, None
    if not armed:
        return False, None
    now = time.time() if now is None else now
    line = (f'[{time.strftime("%Y-%m-%d %H:%M", time.gmtime(now))} UTC] ТРЕВОГА /try: суточный потолок прогонов {st["used"]} из {st["cap"]} ({pct:.0f} %)'
            + (f', освободится в {time.strftime("%H:%M", time.gmtime(st["free_at"]))} UTC' if st.get('free_at') else '') + '; упрёмся — новые задания встанут «очередь занята»')
    try:
        f = trevoga_file(env)
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, 'a', encoding='utf-8') as fh:
            fh.write(line + '\n')
    except OSError:
        pass
    return False, line


from trevoga_okno import trevoga_direktoru  # noqa: E402,F401 — строка в окно директора: тело в малом модуле (его берёт и svodka_try, не втаскивая сюда путь Этажей); это тот же объект


def limit_numbers(cmd: str | None = None) -> tuple[int, int, int, int]:
    """`limit-tekst --chisla` → (п5, сброс5, п7, сброс7) — тот же счётчик, что у `opus_agent`. Нет/не разобран — ValueError (без счётчика не гоним).
    По умолчанию — ЛУЧШАЯ из учёток по запасу (`uchetki.best_numbers`, список — rules/uchetki.json): ворота смотрят на ту же учётку, что выберет вызов, а не на отдельную логику
    (T-20261130-uchetki-perebor). OPUS_AGENT_LIMIT_CMD (счётчик одной учётки или обёртка перебора) и аргумент cmd — как раньше."""
    cmd = cmd or os.environ.get('OPUS_AGENT_LIMIT_CMD')
    if PZ.vkl():                                                # повтор записи стенда: подписка не тратится, учётки не опрашиваем (сети у стенда нет)
        cmd = PZ.ZAGLUSHKA
    if not cmd:
        import uchetki
        return uchetki.best_numbers()
    if not os.path.exists(cmd):
        raise ValueError(f'нет счётчика лимита {cmd}')
    p = subprocess.run([cmd, '--chisla'], capture_output=True, text=True, timeout=60)
    a = [int(x) for x in p.stdout.split()]
    if p.returncode != 0 or len(a) != 4:
        raise ValueError(f'счётчик лимита ответил не «п5 сброс5 п7 сброс7» (rc={p.returncode}): {p.stdout[:80]!r}')
    return tuple(a)  # type: ignore[return-value]


def five_pause(env=os.environ) -> int:
    """Порог паузы пятичасового окна у /try, %: `TRIAL_ETAZHI_FIVE_PAUSE`, иначе FIVE_PAUSE_DEFAULT. ОДИН источник: им пользуются ворота (`queue_busy`) и прогон агента
    (в его окружение уходит `OPUS_AGENT_FIVE_PAUSE` = это число) — агент внутри прогона не засыпает раньше, чем закрылись ворота."""
    try:
        return int(env.get('TRIAL_ETAZHI_FIVE_PAUSE', FIVE_PAUSE_DEFAULT))
    except ValueError:
        return FIVE_PAUSE_DEFAULT


def agent_five_env(env=os.environ) -> dict:
    """Добавка окружения прогона агента: порог паузы окна, как на воротах. Вне 1…100 — прежние 70 (агент такое значение не примет)."""
    v = five_pause(env)
    return {'OPUS_AGENT_FIVE_PAUSE': v if 1 <= v <= 100 else FIVE_PAUSE_DEFAULT}


def queue_busy(base, env=os.environ, now: float | None = None, numbers=limit_numbers, pending=(), bez_potolka: bool = False) -> str | None:
    """Причина «очередь занята, результат позже» или None (можно брать задание): потолок прогонов за сутки на всю /try и пятичасовое окно
    ≥ FIVE_PAUSE % (как у обёртки экзамена `opus_agent`). Стопа недели у /try нет (С1, TG 1963/1966). Счётчик не читается — занято (без него не гоним).
    `pending` — номера заданий, которые воркер (пул, T-20261202-9) ведёт СЕЙЧАС: прогон агента пишется в `etazhi-runs.jsonl` уже внутри задания, поэтому k заданий, взятых подряд,
    при голой проверке «записано < потолка» все прошли бы мимо потолка (проверка-потом-запись). Ещё не записанные из них считаются как уже сделанные. Сама запись — одна строка
    в режиме добавления (`record_run`): параллельные записи строк не теряют.
    `bez_potolka` — воркер партнёров API (Z152, владелец TG 6329: «дневного потолка денег нет»): суточное число прогонов его не держит и в 100 прогонов /try не входит; остаётся
    только пятичасовое окно подписки (защита учёток), как у /try."""
    now = time.time() if now is None else now
    st = cap_status(base, env, now, pending)
    n, cap, wait = st['used'], st['cap'], st['in_flight']
    if n >= cap and not bez_potolka:
        return f'потолок прогонов за сутки: {n} из {cap}' + (f' (в пути, ещё не записаны: {wait})' if wait else '') + free_at_text(st['free_at'])
    import api_opus
    if api_opus.put(env) == 'api':        # чтение по API (рубильник): окна подписки ни при чём, остаётся суточный потолок прогонов
        return None
    five = five_pause(env)
    try:
        p5, r5, _p7, _r7 = numbers()
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        return None if bez_uchetok(env) else f'счётчик лимита недоступен: {e}'
    if p5 >= five and r5 > now:
        return None if bez_uchetok(env) else f'пятичасовое окно {p5} % ≥ {five} % (сброс {time.strftime("%H:%M UTC", time.gmtime(r5))})'
    return None


def bez_uchetok(env=os.environ) -> bool:
    """Ворота закрылись по окну/счётчику подписки — а свободной учётки нет совсем (T-20261215-try-api, TG 3624/3625): задание всё равно берём, оно пойдёт по API Vercel
    (`api_opus.otmetit_zadanie`). Есть учётка с запасом (даже выше порога паузы) — как раньше: очередь ждёт."""
    import api_opus
    return api_opus.avto_vkl(env) and api_opus.net_uchetok() is not None


# ── подписи листа ───────────────────────────────────────────────────────────────────────────────────────────

def _f(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if v == v else None
    if isinstance(v, str):
        try:
            return float(v.strip().replace(',', '.'))
        except ValueError:
            return None
    return None


def labels5_as_labels4(l5: dict | None) -> dict:
    """Ответ читателя labels5 → вид, который понимают экраны площадей (`ask_areas.build_ask`, ответ `labels4`): `rooms` (название, точка в сетке 0–1000,
    площадь, «не уверен») и `areas` — напечатанные общие площади (`totals`). Размеры labels5 (`dims`) экранам не нужны. Поля, которого экрану не хватает,
    нет: название, точка, цифра и «не уверен» у labels5 есть все."""
    l5 = l5 or {}
    rooms = []
    for r in l5.get('rooms') or []:
        if not isinstance(r, dict):
            continue
        pt = r.get('pt')
        rooms.append({'name': r.get('name'), 'area_m2': _f(r.get('area_m2')), 'dims_m': None,
                      'pt': list(pt) if isinstance(pt, (list, tuple)) and len(pt) == 2 else None, 'unsure': bool(r.get('unsure')), 'type': r.get('type')})
    areas = []
    for t in l5.get('totals') or []:
        if isinstance(t, dict) and _f(t.get('text')) and _f(t.get('text')) > 0:
            areas.append({'label': str(t.get('label') or ''), 'm2': _f(t.get('text'))})
    return {'rooms': rooms, 'areas': areas}


def write_ask(wd: Path, sheet: Path, l5: dict | None) -> dict | None:
    """Экран площадей из ответа labels5 (тот же `ask.json` + `ask-sheet.jpg`, что у прежнего пути; воркер шлёт их на сайт один раз). Ничего не бросает."""
    try:
        import ask_areas
        raw = Path(wd) / 'labels5-as-labels4.txt'
        _atomic(raw, json.dumps(labels5_as_labels4(l5), ensure_ascii=False))
        return ask_areas.write_ask(Path(wd), sheet, raw)
    except Exception as e:  # noqa: BLE001 — сбой вопроса не роняет чтение
        log(f'ask: {type(e).__name__}: {e}')
        return None


# ── таблица комнат (ход А, план try-dva-hoda-01 этап 1а) ──────────────────────────────────────────────────────────

def _ocr_where(ctx) -> tuple[Path, Path | None]:
    """(кэш OCR, папка words_on_sheet): движок и правила снимка (нет в снимке — замороженная копия репозитория), кэш по sha256 листа — общий на прогоны."""
    ws = Path(ctx.vdir) if (Path(ctx.vdir) / 'words_on_sheet.py').exists() else None
    base = Path(ctx.runs_base) if ctx.runs_base else Path(ctx.wd)
    base.mkdir(parents=True, exist_ok=True)
    return base / 'ocr-stroki.json', ws


def _komnaty_ocr(ctx, run: bool = True) -> list | None:
    """Строки OCR листа (повороты — `ocr_povoroty` правил, ДОП 4). `run=False` — только из кэша (OCR не запускается: нет в кэше — None)."""
    import komnaty_tablica as KT
    cache, ws = _ocr_where(ctx)
    if not run:
        import ocr_stroki as OS
        return OS.cache_get(cache, ctx.sheet, ws or KT.WS_DIR_DEFAULT, list(KT.rules().get('ocr_povoroty') or [0]))
    return KT.ocr_stroki(ctx.sheet, cache, ws)


# ── сверка с листом в фоне (T-try-bystro-tablica; владелец TG 2265–2276: «человек ждать не должен») ──────────────────────────────
# OCR листа с поворотами — около минуты, а он только ПОДСВЕТКА (TG 1997). Фаза `komnaty` поэтому не ждёт его: таблица уходит на экран сразу после читателей
# с мягкой пометкой «сверяем с листом» (`sverka_tekst` правил), а OCR считает отдельный процесс `try_etazhi.py sverka`, запущенный в начале фазы. Досчитал →
# та же `KT.build` с теми же входами (`komnaty-vhod.json`) и строками OCR → `komnaty.json` и экран атомарно → `POST /api/trial/worker/komnaty/sverka`
# (сервер меняет документ, только пока задание ждёт «Далее» и строки те же; правки человека живут на странице до «Далее» и не теряются).
# «Далее» уже нажато (есть `komnaty-pravki.json`) — сверка ничего не трогает. Фаза `build` OCR не запускает: берёт кэш, если сверка успела, иначе без подсветки.
VHOD_FILE = 'komnaty-vhod.json'
SVERKA_LOG = 'sverka.log'
SVERKA_WAIT_S = 600                                            # сколько фоновая сверка ждёт таблицу (вход) после своего OCR
SVERKA_POST_S = 180                                            # сколько повторять отправку, пока воркер ещё не отдал таблицу (ответ 425 not_yet)


def ocr_ready() -> bool:
    """Установлен ли OCR (venv ocr-trial, как `komnaty_tablica.ocr_stroki`): нет — фон не запускаем, пометки «сверяем» нет (её некому снять)."""
    import komnaty_tablica as KT
    return os.path.exists(os.path.expanduser(os.environ.get('OCR_TRIAL_PY') or KT.OCR_PY_DEFAULT))


def ocr_mode(phase: str) -> str:
    """Как таблица берёт OCR: `all` — ждёт его (как было, одним ходом), `komnaty` — не ждёт (фон), `build` — только кэш."""
    return {'komnaty': 'fon', 'build': 'kesh'}.get(phase, 'zhdat')


def spawn_sverka(ctx, a) -> bool:
    """Фоновая сверка `try_etazhi.py sverka` — своя сессия (воркер её не ждёт и не гасит вместе с заданием), вывод — в `<задание>/sverka.log`."""
    cmd = [sys.executable, str(Path(__file__).resolve()), 'sverka', '--workdir', str(ctx.wd), f'--job-id={ctx.job_id}', '--sheet', str(ctx.sheet),
           '--snap-dir', str(ctx.vdir)] + (['--runs-dir', str(ctx.runs_base)] if ctx.runs_base else [])
    try:
        with open(Path(ctx.wd) / SVERKA_LOG, 'a', encoding='utf-8') as out:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True, cwd=str(ctx.wd))
        return True
    except OSError as e:
        log(f'сверка: не запустилась — {e}')
        return False


def sverka_doc(tab: dict, R: dict | None = None) -> dict:
    """Документ экрана Э2 + пометка «сверяем с листом», пока подсветка OCR считается (`tab['sverka'] == 'idet'`)."""
    import komnaty_tablica as KT
    R = R or KT.rules()
    doc = KT.ekran(tab, R)
    if (((tab or {}).get('obshchaya') or {}).get('ploshchad') or {}).get('kvartira') and doc.get('total'):   # общая — сумма комнат квартиры
        doc['total']['cell']['why'] = json.loads(KVARTIRA_VYBOR.read_text(encoding='utf-8')).get('obshchaya_kvartiry_tekst') or doc['total']['cell']['why']
    doc['sverka'] = (R.get('sverka_tekst') or None) if tab and tab.get('sverka') == 'idet' else None
    np_ = (tab or {}).get('ne_plan') or {}
    if np_.get('otkaz'):                                        # T-try-ne-plan: экран отказа вместо таблицы («Загрузить другой» / «Всё равно попробовать» = то же «Далее»)
        doc['refusal'] = {'put': str(np_.get('put') or '')}
    if tab and isinstance(tab.get('apartments'), int):          # T-gemini-labels8b: число квартир на листе и квартира строки (слова «несколько квартир» — у страницы)
        doc['apartments'] = tab['apartments']
        apt = {s.get('nomer'): s.get('apt') for s in tab.get('stroki') or [] if isinstance(s, dict)}
        for r in doc.get('rows') or []:
            if isinstance(apt.get(r.get('n')), int):
                r['apt'] = apt[r['n']]
    return doc


def post_sverka(url: str, token: str, job_id: str, doc: dict, wait_s: float = SVERKA_POST_S, pause_s: float = 3.0) -> int | None:
    """Документ с подсветкой → `POST /api/trial/worker/komnaty/sverka`. 425 (воркер ещё не отдал таблицу) — повтор до wait_s; → код ответа или None (сеть)."""
    import urllib.error
    import urllib.request
    body = json.dumps({'id': job_id, 'doc': doc}, ensure_ascii=False).encode('utf-8')
    t0, st = time.time(), None
    while True:
        req = urllib.request.Request(url.rstrip('/') + '/api/trial/worker/komnaty/sverka', data=body, method='POST',
                                     headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                st = r.status
        except urllib.error.HTTPError as e:
            st = e.code
        except (urllib.error.URLError, OSError):
            st = None
        if st not in (425, None) or time.time() - t0 >= wait_s:
            return st
        time.sleep(pause_s)


def run_sverka(wd: Path, ocr, post=None, wait_s: float = SVERKA_WAIT_S, poll_s: float = 0.5) -> str:
    """Тело фоновой сверки: OCR → дождаться входа таблицы → пересобрать с подсветкой → файлы атомарно → отправить. → исход строкой (журнал, тесты).
    `ocr()` — строки OCR (None — сбой: таблица остаётся без подсветки, как при выключенном OCR); `post(doc)` — отправка (None — не отправлять)."""
    import komnaty_tablica as KT
    wd = Path(wd)
    t0 = time.time()
    lines = ocr()
    t_ocr = round(time.time() - t0, 1)
    vp = wd / VHOD_FILE
    while not vp.exists() and time.time() - t0 < wait_s:
        time.sleep(poll_s)
    try:
        vhod = json.loads(vp.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return f'нет входа таблицы за {wait_s:g} с (OCR {t_ocr} с) — ничего не меняю'
    if vhod.get('sverka') != 'idet':
        return f'таблица уже с OCR (OCR {t_ocr} с) — ничего не меняю'
    if (wd / 'komnaty-pravki.json').exists():
        return f'«Далее» уже нажато (OCR {t_ocr} с) — ничего не меняю'
    # OCR не получился — таблица та же, без подсветки (как при выключенном OCR), но пометку «сверяем» снять: иначе она висела бы на странице
    tab = KT.build(vhod['src'], lines, person_text=vhod.get('person_text') or '', listing_text=vhod.get('listing_text') or '',
                   chitatel=vhod.get('chitatel'),
                   person_parsed=vhod.get('pp'), edits=None)
    tab.update(vhod.get('npl') or {})                           # T-try-ne-plan: решение «не план» не теряется при пересборке (экран отказа остаётся)
    kvartiry_v_tablicu(tab, vhod['src'])                        # T-gemini-labels8b: квартиры — как в первой сборке
    nomera_v_tablicu(tab, vhod['src'], wd / 'sheet.png')        # T-nomera-komnat: номера и места кружков — как в первой сборке (тот же вход и лист)
    if vhod.get('kvartira'):
        obshchaya_kvartiry(tab, vhod['kvartira'])               # общая и жилая — взятой квартиры, как в первой сборке
        tab['kvartira'] = vhod['kvartira']                      # совет 106 § 2.1: какая квартира взята — не теряется при пересборке
    tab['sverka'] = 'gotovo' if lines is not None else 'sboj'
    doc = sverka_doc(tab)
    try:
        was = json.loads((wd / EKRAN_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        was = None
    if was is not None and [r['n'] for r in was.get('rows') or []] != [r['n'] for r in doc['rows']]:
        return f'строки таблицы с OCR другие ({len(doc["rows"])} против {len(was.get("rows") or [])}) — ничего не меняю'
    if (wd / 'komnaty-pravki.json').exists():                  # «Далее» пришло, пока считали
        return f'«Далее» уже нажато (OCR {t_ocr} с) — ничего не меняю'
    if was is not None and was.get('zadaniya'):                 # кнопка «Задание» (Gemini) не теряется, если воркер шлёт уже этот экран
        doc['zadaniya'] = was['zadaniya']
    var = None
    if vhod.get('src_vse') and vhod.get('kvartira'):           # совет 106 § 3.4: варианты по квартирам — с той же подсветкой; сбой — прежние остаются
        try:
            var = varianty_kvartir(vhod['src_vse'], vhod['kvartira'],
                                   lambda s: _variant_tab(KT, s, lines, vhod.get('person_text') or '', vhod.get('listing_text') or '',
                                                          vhod.get('chitatel'), vhod.get('pp'), vhod.get('npl'), tab['sverka']),
                                   vhod.get('listing_text') or '', vhod.get('person_text') or '', wd / 'sheet.png')
        except Exception:  # noqa: BLE001 — сверка служебная: варианты без подсветки лучше, чем сбой сверки
            var = None
    if var:
        s_variantami(doc, var)
    elif was is not None and was.get('kvartiry'):              # переключатель квартир не пропадает со страницы
        doc.update({k: was[k] for k in ('kvartiry', 'kvartira', 'vyborNuzhen') if was.get(k) is not None})
    _atomic(wd / 'komnaty.json', json.dumps(tab, ensure_ascii=False))
    _atomic(wd / EKRAN_FILE, json.dumps(doc, ensure_ascii=False))
    if var:
        _atomic(wd / VARIANTY_FILE, json.dumps(var, ensure_ascii=False))
    _atomic(vp, json.dumps({**vhod, 'sverka': tab['sverka']}, ensure_ascii=False))
    what = 'подсветка готова' if lines is not None else 'OCR не получился — таблица без подсветки, пометка снята'
    if post is None:
        return f'{what} (OCR {t_ocr} с), отправки нет'
    st = post(doc)
    return f'{what} (OCR {t_ocr} с, всего {time.time() - t0:.1f} с) → сайт {st}'


LABELS6 = 'reader_labels6_try.py'                               # читатель таблицы: задание labels5 + запреты A8 (владелец TG 1980), в репозитории рядом


def labels6_dir(ctx) -> Path:
    return Path(ctx.run) / 'vlm6'                               # своя папка: calls.jsonl labels5 (labels5_usd) не смешивается


def nomera_v_tablicu(tab: dict | None, src: dict | None, sheet=None) -> None:
    """T-nomera-komnat (совет 96 ❓2): номера комнат — поле `nomera` таблицы (`etazhi/nomera.sobrat`: номер листа или наш свободный);
    из него строки Э2, кружки на листе и сверка после Opus. Есть лист (`sheet.png`) — у номера ещё `kr`: место кружка внутри своей комнаты,
    от стены не ближе радиуса (`etazhi/kruzhki.py`, директор router 30.11). Сбой — таблица без номеров (или без `kr`: кружок в точке подписи)."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import nomera as NM
        if not isinstance(tab, dict):
            return
        tab['nomera'] = NM.sobrat(tab, src)
    except Exception as e:  # noqa: BLE001 — номера не роняют таблицу
        log(f'номера комнат: сбой {type(e).__name__}: {e} — таблица без номеров')
        return
    try:
        spisok = [n for n in (tab['nomera'] or {}).get('nomera') or [] if isinstance(n, dict) and n.get('pt')]
        if spisok and sheet and Path(sheet).exists():
            import kruzhki as KR
            for n, kr in zip(spisok, KR.mesta(Path(sheet), [n['pt'] for n in spisok], log=log)):
                if kr:
                    n['kr'] = kr
    except Exception as e:  # noqa: BLE001 — кружки не роняют таблицу
        log(f'кружки номеров: сбой {type(e).__name__}: {e} — кружки в точках подписей')


def kvartiry_v_tablicu(tab: dict | None, src: dict | None) -> dict | None:
    """T-gemini-labels8b (ответ 98б): "apt"/"apartments" ответа Gemini → `komnaty.json`: `apartments` (сколько целых квартир на листе) и у строки
    `apt` — квартира её комнаты листа (по точке `pt`, она переходит в строку из ответа). Старый ответ без ключей → apartments 1, apt 1;
    строка без точки листа (из слов человека) — apt None. Какую квартиру показать — решает таблица (`komnaty_tablica`, рабочий rab-18)."""
    import reader_labels6_try as L6
    if not isinstance(tab, dict):
        return tab
    k = L6.kvartiry(src if isinstance(src, dict) else {'rooms': []})
    po_pt = {}
    for r in k.get('rooms') or []:
        pt = r.get('pt') if isinstance(r, dict) else None
        if isinstance(pt, list) and len(pt) == 2 and all(isinstance(x, (int, float)) for x in pt):
            po_pt.setdefault((float(pt[0]), float(pt[1])), r['apt'])
    tab['apartments'] = k['apartments']
    for s in tab.get('stroki') or []:
        pt = s.get('pt') if isinstance(s, dict) else None
        if isinstance(s, dict):
            s['apt'] = (po_pt.get((float(pt[0]), float(pt[1])), 1) if isinstance(pt, list) and len(pt) == 2
                        and all(isinstance(x, (int, float)) for x in pt) else None)
    return tab


KVARTIRA_VYBOR = HERE / 'labels_try' / 'kvartira-vybor.json'    # правило выбора квартиры (с _why), совет 106 § 2.1 / директор 29.11


def _chislo_m2(s) -> float | None:
    """Площадь из строки листа ('43,5', '43.5 м²') → число; '?' / нет цифр → None."""
    import re
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return float(s)
    m = re.search(r'\d+(?:[.,]\d+)?', str(s or '')) if '?' not in str(s or '') else None
    return float(m.group(0).replace(',', '.')) if m else None


def _m2(v: float) -> str:
    return ('%.2f' % v).rstrip('0').rstrip('.').replace('.', ',')


def _ulica_fn():
    """Комната читателя → балкон/лоджия/терраса? Та же проверка, что у таблицы комнат (`komnaty_tablica.ulica`, правила `komnaty_rules.json`)."""
    import komnaty_tablica as KT
    R = KT.rules()
    return lambda r: KT.ulica(str(r.get('name') or ''), r.get('type'), R)


KVARTIRA_FAJL = 'komnaty-kvartira.txt'      # выбор человека на Э2 — номер квартиры (кладёт воркер при «Далее» из claim `komnaty.kvartira`; пусто — по умолчанию)
VARIANTY_FILE = 'komnaty-varianty.json'     # таблица на КАЖДУЮ квартиру листа (фаза komnaty) — для переключателя на Э2 без новых вызовов Gemini


def vybor_cheloveka(wd) -> int | None:
    """Номер квартиры, выбранной человеком на Э2 (`<задание>/komnaty-kvartira.txt`): нет файла / не целое ≥ 1 — None (квартира по умолчанию)."""
    try:
        t = (Path(wd) / KVARTIRA_FAJL).read_text(encoding='utf-8').strip()
    except OSError:
        return None
    return int(t) if t.isdigit() and int(t) >= 1 else None


def odna_kvartira(src: dict | None, listing_text: str = '', person_text: str = '', vzyat: int | None = None) -> tuple:
    """Лист с несколькими целыми квартирами (ответ Gemini 8b: apartments ≥ 2, apt у комнат) → ответ только с комнатами ОДНОЙ квартиры, чтобы
    таблица не смешивала квартиры: той, чья сумма площадей комнат ближе к общей площади из объявления (нет — из слов человека); общей нет →
    `bez_obshchej_apt`. Почти равные суммы (`ravenstvo_m2`) — меньший номер. Размеры чужих комнат уходят, индексы `room` перенумерованы;
    несколько итогов листа — остаётся ближайший к сумме взятой. → (ответ, {'apartments', 'vzyata', 'po_umolchaniyu', 'prichina', 'summy'} | None).
    `vzyat` — квартира, выбранная человеком на Э2 (совет 106 § 3.4): есть на листе — берётся она; нет такой — по умолчанию, причина в строке.
    Одна квартира или старый ответ без ключей — (ответ как есть, None). Вход не меняется."""
    import listing
    import reader_labels6_try as L6
    if not isinstance(src, dict):
        return src, None
    k = L6.kvartiry(src)
    n = k.get('apartments') or 1
    rooms = k.get('rooms') or []
    if n < 2 or not rooms:
        return src, None
    R = json.loads(KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    apts = sorted({r['apt'] for r in rooms if isinstance(r, dict)})
    ulica = _ulica_fn() if R.get('summa_bez_ulicy') else (lambda r: False)      # общая — без балконов и лоджий (как в объявлении и БТИ)
    summy = {a: round(sum(v for r in rooms if isinstance(r, dict) and r['apt'] == a and not ulica(r)
                          for v in [_chislo_m2(r.get('area_m2') if r.get('area_m2') is not None else r.get('area_text'))] if v), 2)
             for a in apts}
    tot, otkuda = None, ''
    for text, gde in ((listing_text, 'объявления'), (person_text, 'слов человека')):
        t = listing.total_area(text or '')
        if t:
            tot, otkuda = float(t['m2']), gde
            break
    nuzhen = False                                               # ни одна квартира не совпала с общей — по умолчанию не выбираем (директор 29.11, совет 112)
    if tot is None:
        a = int(R['bez_obshchej_apt']) if int(R['bez_obshchej_apt']) in apts else apts[0]
        prichina = 'общей площади в объявлении нет — первая'
    else:
        best = min(abs(summy[x] - tot) for x in apts)
        a = min(x for x in apts if abs(summy[x] - tot) <= best + float(R['ravenstvo_m2']))
        drugie = ', '.join('кв. %d — %s' % (x, _m2(summy[x])) for x in apts if x != a)
        if tot > 0 and best > float(R.get('sovpadenie_dolya', 1e9)) * tot:
            nuzhen = True
            prichina = ('ни одна квартира не совпала с общей %s м² из %s (ближе всех кв. %d — %s м², %s) — выбор человека; без него таблица кв. %d'
                        % (_m2(tot), otkuda, a, _m2(summy[a]), drugie, a))
        else:
            prichina = 'сумма комнат %s м² ближе к общей %s м² из %s (%s)' % (_m2(summy[a]), _m2(tot), otkuda, drugie)
    umolch = None if nuzhen else a
    if vzyat is not None:
        if isinstance(vzyat, int) and not isinstance(vzyat, bool) and vzyat in apts:
            prichina = ('выбрал человек' if vzyat == umolch else 'выбрал человек; ' + (prichina if nuzhen else 'по умолчанию была бы %d: %s' % (a, prichina)))
            a = vzyat
        else:
            prichina += '; выбор человека %r — нет такой квартиры на листе, взята %s' % (vzyat, 'ближайшая' if nuzhen else 'по умолчанию')
    novyj = {}
    keep = []
    for i, r in enumerate(src.get('rooms') or []):
        if isinstance(r, dict) and i < len(rooms) and isinstance(rooms[i], dict) and rooms[i]['apt'] == a:
            novyj[i] = len(keep)
            keep.append(r)
    dims = []
    for d in src.get('dims') or []:
        if not isinstance(d, dict):
            continue
        ri = d.get('room')
        if isinstance(ri, int) and not isinstance(ri, bool):
            if ri not in novyj:
                continue
            d = {**d, 'room': novyj[ri]}
        dims.append(d)
    totals = [t for t in src.get('totals') or [] if isinstance(t, dict)]
    if R.get('itogi_blizhe_k_summe') and len(totals) > 1:
        import komnaty_tablica as KT                        # итог из нескольких чисел («46.62/83.35/87.30») — его общая по тому же правилу KT.itog
        dol = float(KT.rules()['dopusk_dolya'])
        chis = [(abs(v - summy[a]), j) for j, t in enumerate(totals)
                for v in [((KT.itog(t.get('text'), summy[a], None, dol)['obshchaya'] or {}).get('znach'))] if v]
        if chis:
            totals = [totals[min(chis)[1]]]
    out = {**src, 'rooms': keep, 'dims': dims, 'totals': totals, 'apartments': n}
    return out, {'apartments': n, 'vzyata': a, 'po_umolchaniyu': umolch, 'prichina': prichina, 'summy': {str(x): summy[x] for x in apts},
                 **({'vybor_nuzhen': True} if nuzhen else {})}


def tochki_kvartir(src: dict | None) -> dict:
    """Точки `pt` (сетка листа 0–1000) комнат ответа 8b со ВСЕМИ квартирами листа: {'<apt>': [[x, y], …]} — только для проверки ДК по положению (`try_pripiska.drugaya_kvartira`,
    совет 116), в таблицу, П4 и задание Opus не идут. Комнаты без `pt` пропускаются; квартира берётся из `reader_labels6_try.kvartiry` (как в `odna_kvartira`). Вход не меняется."""
    import reader_labels6_try as L6
    if not isinstance(src, dict):
        return {}
    out: dict = {}
    for r0, r in zip(src.get('rooms') or [], L6.kvartiry(src).get('rooms') or []):
        pt = r0.get('pt') if isinstance(r0, dict) else None
        if isinstance(pt, (list, tuple)) and len(pt) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pt) and isinstance(r, dict):
            out.setdefault(str(r['apt']), []).append([float(pt[0]), float(pt[1])])
    return out


def obshchaya_kvartiry(tab: dict | None, kv: dict | None, R: dict | None = None) -> dict | None:
    """Лист с несколькими квартирами (`kv` от `odna_kvartira`): общая и жилая таблицы — ВЗЯТОЙ квартиры (директор router 30.11, правило
    `kvartira-vybor.json` obshchaya_kvartiry). Общая объявления / итога листа отличается от суммы комнат квартиры (без балконов) больше
    `sovpadenie_dolya` — чужая: в клетку сумма комнат (src calc, жёлтая, пометка `obshchaya_kvartiry_tekst` — `sverka_doc`), жилая — сумма строк
    `zhilye_tipy`, переспрос «сумма больше общей» снят. Правка руками и слова человека — главнее, не трогаем. Одна квартира (kv None) — как было.
    Меняет `tab` на месте; → {'bylo', 'stalo', 'zhilaya'} | None (не меняли)."""
    import komnaty_tablica as KT
    if not kv or not isinstance(tab, dict):
        return None
    R = R or json.loads(KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    obsh = tab.get('obshchaya')
    ko = (obsh or {}).get('ploshchad')
    if not R.get('obshchaya_kvartiry') or not isinstance(ko, dict) or ko.get('src') in ('ruki', 'person'):
        return None

    def chislo(k):
        v = (k or {}).get('znach')
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None
    stroki = [r for r in tab.get('stroki') or [] if isinstance(r, dict)]
    vz = [v for r in stroki if not r.get('ulica') for v in [chislo(r.get('ploshchad'))] if v is not None]
    if not vz:
        return None
    summa = round(sum(vz), 2)
    bylo = chislo(ko)
    import try_ploshchad
    if bylo is not None and not try_ploshchad.drugoj_kvartiry(bylo, summa, R):   # одно правило «общая другой квартиры» с П4 (совет 114 § ❗)
        return None
    zt = set(R.get('zhilye_tipy') or [])
    zh = [v for r in stroki if not r.get('ulica') and r.get('tip') in zt for v in [chislo(r.get('ploshchad'))] if v is not None]
    zhilaya = round(sum(zh), 2) if zh else None
    ko.update({'znach': summa, 'src': 'calc', 'zhyoltoe': KT.ZH_OBSH, 'perespros': None, 'polshaga': None,
               'na_plane': ko.get('na_plane') or (ko.get('plan') or {}).get('tekst'),
               'kvartira': {'bylo': bylo, 'summa': summa, 'apt': kv.get('vzyata')}})
    obsh['zhilaya'] = {'znach': zhilaya, 'citata': None, 'iz': 'stroki_kvartiry'} if zhilaya is not None else None
    tab['pereprosy'] = [p for p in tab.get('pereprosy') or [] if not (isinstance(p, dict) and (p.get('vid') == 'summa' or p.get('stroka') == 'obshchaya'))]
    tab['schet'] = KT.schet(stroki, obsh)
    return {'bylo': bylo, 'stalo': summa, 'zhilaya': zhilaya}


def obshchaya_dlya_masshtaba(wd) -> float | None:
    """Общая площадь квартиры для масштаба 3D: `komnaty.json` с общей, сложенной из комнат взятой квартиры (`obshchaya_kvartiry`), → число;
    иначе None (масштаб — как раньше, по объявлению / словам человека)."""
    try:
        ko = json.loads((Path(wd) / 'komnaty.json').read_text(encoding='utf-8'))['obshchaya']['ploshchad']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    v = ko.get('znach') if isinstance(ko, dict) and ko.get('kvartira') else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def varianty_kvartir(src: dict | None, kv: dict | None, sobrat, listing_text: str = '', person_text: str = '', sheet=None) -> dict | None:
    """Таблица на КАЖДУЮ квартиру листа (совет 106 § 3.4, директор 29.11): переключатель на Э2 покажет её сразу, без нового вызова Gemini.
    `src` — ответ читателя со ВСЕМИ квартирами, `kv` — выбор по умолчанию (`odna_kvartira`), `sobrat(ответ одной квартиры)` → таблица
    (`KT.build` с теми же строками OCR, словами и разбором). Дальше — ТОТ ЖЕ путь, что у таблицы по умолчанию: квартиры строк и номера комнат
    с кружками на листе `sheet` (`nomera_v_tablicu`; директор router 30.11 — иначе при переключении квартиры имена теряли номер: «Кухня» вместо
    «Кухня 1»). Квартир больше `variantov_max` — None (только строка «несколько квартир»).
    → {'apartments', 'po_umolchaniyu', 'varianty': [{'apt', 'summa', 'tab'}]} | None."""
    import reader_labels6_try as L6
    if not isinstance(src, dict) or not kv:
        return None
    R = json.loads(KVARTIRA_VYBOR.read_text(encoding='utf-8'))
    apts = sorted({r['apt'] for r in L6.kvartiry(src).get('rooms') or [] if isinstance(r, dict)})
    if len(apts) < 2 or len(apts) > int(R['variantov_max']):
        return None
    out = []
    for a in apts:
        s, info = odna_kvartira(src, listing_text, person_text, vzyat=a)
        tab = sobrat(s)
        kvartiry_v_tablicu(tab, s)
        nomera_v_tablicu(tab, s, sheet)
        obshchaya_kvartiry(tab, info)                             # общая и жилая — этой квартиры (директор router 30.11)
        tab['kvartira'] = {**info, 'prichina': 'вариант для выбора на Э2'}
        out.append({'apt': a, 'summa': info['summy'][str(a)], 'tab': tab})
    return {'apartments': kv['apartments'], 'po_umolchaniyu': kv['po_umolchaniyu'], 'varianty': out}


def s_variantami(doc: dict, var: dict | None) -> dict:
    """Документ Э2 + переключатель квартир (совет 106 § 3.4): `kvartiry` — экран КАЖДОЙ квартиры (та же сборка `sverka_doc`, без заданий моделей),
    `kvartira` — какая взята по умолчанию (её экран — сам документ). Нет вариантов — документ как есть. Номера строк `n` — внутри своей квартиры:
    правки человека на Э2 идут к экрану выбранной, сайт сверяет их с ним (`repo-komnaty.fitDocOf`)."""
    if not var or not var.get('varianty'):
        return doc
    doc['kvartiry'] = [{'apt': v['apt'], 'summa': v.get('summa'), 'doc': {k: x for k, x in sverka_doc(v['tab']).items() if k != 'zadaniya'}}
                       for v in var['varianty']]
    if var.get('po_umolchaniyu') is None:                        # ни одна не совпала с общей (kvartira-vybor.json sovpadenie_dolya): без выбора «Далее» не уходит
        doc.pop('kvartira', None)
        doc['vyborNuzhen'] = True
    else:
        doc['kvartira'] = var['po_umolchaniyu']
        doc.pop('vyborNuzhen', None)
    return doc


def _variant_tab(KT, s, lines, person_text, listing_text, chit, pp, npl, sverka) -> dict:
    """Таблица одной квартиры — той же сборкой, что таблица по умолчанию (`komnaty_step` / `run_sverka`): правок руками у варианта нет."""
    tab = KT.build(s, lines, person_text=person_text, listing_text=listing_text, chitatel=chit, person_parsed=pp, edits=None)
    tab.update(npl or {})
    if sverka:
        tab['sverka'] = sverka
    return tab


def gemini_podpisi(ctx) -> str:
    """Подписи листа по ответу Gemini одной строкой: имена помещений (всех квартир) и итоги (подпись и число) — для слов о двух уровнях
    на листе (`plan_pravila.dva_urovnya_na_liste`, совет 102 (а)). Нет ответа — пусто."""
    try:
        d = json.loads((labels6_dir(ctx) / ctx.sid / 'labels6-try.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    if not isinstance(d, dict):
        return ''
    out = [r.get('name') for r in d.get('rooms') or [] if isinstance(r, dict)]
    out += [t.get(k) for t in d.get('totals') or [] if isinstance(t, dict) for k in ('label', 'text')]
    return '\n'.join(x for x in out if isinstance(x, str) and x.strip())


# ── задания моделей владельцу (кнопки «Задание» на Э2/Э4; T-try-S3 ч.2, совет 104 п.1): текст — КАК УШЁЛ модели ───────────────────────────────
ZADANIE_MAX = 40_000                                            # = contracts/trial.ts TRIAL_ZADANIE_MAX: длиннее — сервер отбросил бы весь список


def _zadanie(shag: str, nazvanie: str, model: str, versiya: str, text) -> dict | None:
    """Запись задания по контракту `trialZadanie`; пустой или длиннее ZADANIE_MAX текст — None (не обрезаем: md5 тогда был бы не того текста)."""
    if not isinstance(text, str) or not text or len(text) > ZADANIE_MAX:
        return None
    return {'shag': shag, 'nazvanie': nazvanie[:80], 'model': str(model or '').split('/')[-1][:60], 'versiya': str(versiya or '')[:60],
            'md5': hashlib.md5(text.encode('utf-8')).hexdigest()[:8], 'text': text}


def zadanie_labels(ctx) -> dict | None:
    """Задание Gemini таблицы комнат, как ушло: трасса читателя labels6-try (`vlm6/<id>/trace-try.jsonl` — promptText, promptVersion, model —
    пишет сам читатель в момент вызова). Нет трассы или текста — None (кнопки у шага нет)."""
    try:
        rows = [json.loads(x) for x in (labels6_dir(ctx) / ctx.sid / 'trace-try.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]
    except (OSError, ValueError):
        return None
    s = next((r for r in reversed(rows) if isinstance(r, dict) and r.get('promptText')), None)
    return _zadanie('labels', 'Таблица комнат (Gemini)', s.get('model'), s.get('promptVersion'), s['promptText']) if s else None


def _iz_runnera(src: str):
    """Из исходника раннера снимка — РАЗБОРОМ, не импортом (импорт исполнил бы прогон): путь задания (`prompt0 = open('…/PROMPT.md'…).read()`) и
    функция приписки `addendum(plans, sid)`. → (путь | None, функция | None)."""
    import ast
    put = fn = None
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'prompt0' for t in node.targets):
            c = node.value
            if (isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Call) and c.func.value.args
                    and isinstance(c.func.value.args[0], ast.Constant) and isinstance(c.func.value.args[0].value, str)):
                put = c.func.value.args[0].value
        elif isinstance(node, ast.FunctionDef) and node.name == 'addendum':
            fn = node
    if fn is None:
        return put, None
    ns = {'json': json, 'os': os}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), RUNNER, 'exec'), ns)   # noqa: S102 — код снимка, сверенного по SHA256SUMS
    return put, ns['addendum']


def _dobavki(ctx, addendum) -> list:
    """Приписки `addendum(plans, sid)` кодом раннера — с той добавкой, что ушла агенту. После агента `try_ploshchad` (П4) кладёт в `listing.json`
    свою строку «общая N м²», а исходную добавку агента — ключом `try_ploshchad.AGENT_KEY` (живой 43a40: агенту — «no listing…», в файле —
    «общая 31 м²»): есть ключ — приписка с ним (во временной папке листа); затем — с нынешним файлом как есть (П4 ещё не писал). → [str, …]"""
    import tempfile

    import try_ploshchad
    out = []
    p = Path(ctx.plans) / ctx.sid / 'listing.json'
    with contextlib.suppress(OSError, ValueError, AttributeError):
        j = json.loads(p.read_text(encoding='utf-8'))
        ob = j.get('obyavlenie') or {}
        if try_ploshchad.AGENT_KEY in ob:
            with tempfile.TemporaryDirectory(prefix='zad-listing-') as t:
                (Path(t) / ctx.sid).mkdir()
                (Path(t) / ctx.sid / 'listing.json').write_text(
                    json.dumps({**j, 'obyavlenie': {**ob, 'dlya_llm': ob[try_ploshchad.AGENT_KEY]}}, ensure_ascii=False), encoding='utf-8')
                out.append(addendum(t, ctx.sid))
    with contextlib.suppress(OSError, ValueError, AttributeError):
        if p.exists():
            out.append(addendum(str(ctx.plans), ctx.sid))
    return out


def lista_dlya_modeli(ctx) -> dict | None:
    """Лист ДЛЯ МОДЕЛИ (T-20261130-risuyushchij-v5, TG 2671/2680) → `etazhi.lista` результата: размер до/после, p10 зазора между стенами до/после, k и почему, контраст —
    из строки вызова агента (`vetka-a/calls.jsonl`, id `<лист>__b`; поля кладёт раннер снимка из `uvelich.for_model`). Раннер прежний (полей нет), вызова не было, строка
    битая — None: строки на странице нет, чтение не страдает."""
    try:
        rows = [json.loads(x) for x in open(ctx.run / 'vetka-a' / 'calls.jsonl', encoding='utf-8') if x.strip()]
    except (OSError, ValueError):
        return None
    rec = next((r for r in reversed(rows) if isinstance(r, dict) and r.get('id') == f'{ctx.sid}__b' and r.get('called') is not False
                and r.get('razmer_do') and r.get('razmer_posle') and r.get('k')), None)
    if rec is None:
        return None
    try:
        why = str(rec.get('k_pochemu') or '')

        def p10(x):
            return round(float(x), 1) if isinstance(x, (int, float)) and not isinstance(x, bool) else None
        return {'razmerDo': [int(v) for v in rec['razmer_do']], 'razmerPosle': [int(v) for v in rec['razmer_posle']], 'k': round(float(rec['k']), 3),
                'pochemu': 'prokhody' if why.startswith('проходы') else 'maloe' if why.startswith('правило 800') else 'ne_trogali',
                'maska': 'vyklyuchena' if 'проходы выключены' in why else 'pusta' if 'маска стен пуста' in why else 'ok',
                'p10Do': p10(rec.get('p10_do')), 'p10Posle': p10(rec.get('p10_posle')), 'kontrast': rec.get('kontrast') == 'да'}
    except (TypeError, ValueError, KeyError) as e:
        log(f'лист для модели: строка вызова не разобрана ({type(e).__name__}: {e}) — строки на странице не будет')
        return None


def zadanie_reader(ctx) -> dict | None:
    """Задание Opus (чтение плана), как ушло: текст = задание PROMPT.md + приписка из объявления — тем же кодом раннера снимка (`prompt0 + addendum`).
    Отдаём, ТОЛЬКО если sha256 собранного текста = `text_sha256` вызова агента (`vetka-a/calls.jsonl`, id `<лист>__b`): иначе (другой раннер,
    вызова не было) — None и строка в журнал. Версия — `P-` + начало md5 PROMPT.md, md5 — начало md5 всего текста."""
    try:
        rows = [json.loads(x) for x in open(ctx.run / 'vetka-a' / 'calls.jsonl', encoding='utf-8') if x.strip()]
    except (OSError, ValueError):
        return None
    rec = next((r for r in reversed(rows) if isinstance(r, dict) and r.get('id') == f'{ctx.sid}__b' and r.get('text_sha256')), None)
    if rec is None:
        return None
    try:
        d = Path(ctx.snap['dir'])
        put, addendum = _iz_runnera((d / RUNNER).read_text(encoding='utf-8'))
        dops = _dobavki(ctx, addendum) if addendum else []
        for p in dict.fromkeys(x for x in (put, str(d / 'planwalk-src' / 'repo' / 'docs' / 'PROMPT.md')) if x):
            try:
                prompt = Path(p).read_text(encoding='utf-8')
            except OSError:
                continue
            ushlo = prompt                                  # T-20261207-16: раннер подставил {W} x {H} = размер присланной картинки (razmer_posle вызова)
            if rec.get('razmer_posle'):
                ushlo = prompt.replace('{W}', str(rec['razmer_posle'][0])).replace('{H}', str(rec['razmer_posle'][1]))
            gem = ''
            with contextlib.suppress(OSError):
                gem = (Path(ctx.plans) / ctx.sid / GEMINI_PRIPISKA_FILE).read_text(encoding='utf-8')
            for dop in dict.fromkeys(d_ + g_ for d_ in (dops or ['']) for g_ in (gem, '')):
                if hashlib.sha256((ushlo + dop).encode('utf-8')).hexdigest() == rec['text_sha256']:
                    return _zadanie('reader', 'Чтение плана (Opus)', rec.get('model'), 'P-' + hashlib.md5(prompt.encode('utf-8')).hexdigest()[:8], ushlo + dop)
        log(f'задание Opus: собранный текст не сошёлся с text_sha256 вызова ({rec["text_sha256"][:12]}…) — кнопке не отдаю')
    except Exception as e:  # noqa: BLE001 — задание владельцу не роняет чтение
        log(f'задание Opus: сбой {type(e).__name__}: {e} — кнопке не отдаю')
    return None


GEMINI_NET = 'подсказка Gemini не получена'


def gemini_net(kto: str, prichina) -> None:
    """Gemini — только подсказка (владелец TG 7079): нет денег, тайм-аут, ошибка — лист НЕ падает, идёт дальше без неё; в журнал — эта строка."""
    p = ' '.join(str(prichina).split())
    if 'NoCredits' in p:
        p = 'нет денег на всех каналах LLM (NoCredits)'
    log(f'{GEMINI_NET}: {kto}: {p[-200:]}')


def _gemini_otvet(p: Path, kto: str) -> dict | None:
    """Готовый ответ читателя из файла; не читается — None (строка в журнал), лист идёт дальше."""
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        gemini_net(kto, f'{type(e).__name__}: {e}')
        return None


def gemini_podskazka(chitat, ctx, kto: str):
    """Вызов читателя Gemini (labels5 / labels6-try) так, чтобы любой сбой не ронял лист: исключение → None + строка «подсказка Gemini не получена»."""
    try:
        return chitat(ctx)
    except Exception as e:  # noqa: BLE001 — Gemini только подсказка, лист идёт дальше без неё
        gemini_net(kto, f'{type(e).__name__}: {e}')
        return None


def _komnaty_labels6(ctx) -> dict | None:
    """ОДИН вызов читателя `labels6-try` по листу (≈ $0,003, потолок LABELS5_CAP_USD) → ответ того же вида, что labels5, или None (сбой — строка в журнал, лист не падает)."""
    d = labels6_dir(ctx)
    have = d / ctx.sid / 'labels6-try.json'
    if have.exists():                                    # фаза `build` после «Далее» — та же папка: ответ уже есть, второй платный вызов не нужен
        return _gemini_otvet(have, 'labels6-try')
    if PZ.vkl():                                         # повтор записи: ответа нет — не зовём (запись кладётся до первого шага, сюда не дойдёт)
        gemini_net('labels6-try', PZ.NET_ZAPISI + ' (повтор записи стенда) — не зову')
        return None
    try:
        r = subprocess.run([ctx.py, '-I', str(HERE / LABELS6), '--cap', f'{LABELS5_CAP_USD:.3f}', '--plans', str(ctx.plans), '--out', str(d), ctx.sid],
                           env=_env(ctx), capture_output=True, text=True, timeout=400)
    except (subprocess.SubprocessError, OSError) as e:
        gemini_net('labels6-try', f'{type(e).__name__}: {e}')
        return None
    if not have.exists():
        gemini_net('labels6-try', r.stdout + r.stderr)
        return None
    return _gemini_otvet(have, 'labels6-try')


def labels6_usd(ctx) -> float:
    try:
        return round(sum(float(json.loads(x).get('usd') or 0.0) for x in open(labels6_dir(ctx) / ctx.sid / 'calls.jsonl', encoding='utf-8') if x.strip()), 6)
    except (OSError, ValueError, AttributeError):
        return 0.0


def trace_path(ctx) -> Path:
    """Шаги трейсинга /try этого задания (владелец TG 2011; в generation_runs /try пока не пишет — отдельный шаг плана)."""
    return labels6_dir(ctx) / ctx.sid / 'trace-try.jsonl'


def slova_cheloveka(ctx) -> str:
    """Слова загрузившего без ссылок Этажей (T-try-imya-fajla, TG 2267: страница сама вписывает ссылку по имени файла): цифры адреса — не размеры,
    иначе разбор позвал бы платную модель на номер объявления, а площадь взялась бы из него. Сами данные объявления — `ctx.sajt_text`.
    Сбой правил ссылок — текст как есть (таблица не падает)."""
    t = ctx.listing_text or ''
    if 'etagi' not in t.lower():
        return t
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))               # в конец: модули tools/floorplan не заслоняет
        import s_sajta
        return s_sajta.bez_ssylok(t)
    except Exception as e:  # noqa: BLE001
        log(f'ссылки Этажей в тексте — {type(e).__name__}: {e}')
        return t


def tekst_dlya_chisla(ctx, najti) -> str:
    """Для площади и потолка (`najti` — `listing.total_area` / `ceiling_height`): слова человека, а нет в них числа — объявление с сайта.
    Не складываем: две разные площади дали бы None — человек главнее."""
    s, sajt = slova_cheloveka(ctx), getattr(ctx, 'sajt_text', '') or ''
    return s if not sajt.strip() or najti(s) is not None else sajt


def _komnaty_razbor(ctx, l6: dict | None, chat=None) -> dict | None:
    """Слова человека: код `listing.py` разобрал не всё → ОДИН вызов модели разбора по тексту + списку строк листа (ответ 88 ❓1).
    Цена — строкой в calls.jsonl читателя (входит в labels6_usd → costUsd/spent), шаг — в trace-try.jsonl. Ответ — <задание>/komnaty-razbor.json.
    Объявление с сайта (`ctx.sajt_text`) модель не зовёт: оно разбирается только кодом ($0)."""
    import komnaty_tablica as KT
    slova = slova_cheloveka(ctx)
    if not slova.strip() or not KT.nuzhen_razbor(slova, l6):
        return None
    cache = Path(ctx.wd) / 'komnaty-razbor.json'
    key = hashlib.sha256((slova + '\0' + json.dumps(l6, sort_keys=True, ensure_ascii=False)).encode('utf-8')).hexdigest()
    try:                                                         # фаза «строим» после «Далее» — тот же разбор, второй платный вызов не нужен
        was = json.loads(cache.read_text(encoding='utf-8'))
        if was.get('_kluch') == key:
            return {**was['otvet'], 'model': was['model'], 'versiya': was['versiya']}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    if PZ.vkl():                                                 # повтор записи: разбора слов нет в записи — модель не зовём, честный отказ
        raise EtazhiError('pipeline_error', False, f'etazhi: {PZ.NET_ZAPISI} разбора слов человека (повтор записи стенда) — нейросеть не зову')
    res = KT.razbor(slova, l6, chat=chat, trace=trace_path(ctx))
    d = labels6_dir(ctx) / ctx.sid
    d.mkdir(parents=True, exist_ok=True)
    with open(d / 'calls.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps({'id': ctx.sid, 'versiya': res['versiya'], 'model': res['model'], 'usd': res['usd'], 'sec': res['sec'], 'json_ok': res['json_ok']},
                           ensure_ascii=False) + '\n')
    _atomic(cache, json.dumps({**res, '_kluch': key}, ensure_ascii=False))
    return {**res['otvet'], 'model': res['model'], 'versiya': res['versiya']}


NE_PLAN_ZHURNAL ='ne-plan-zhurnal.json'                       # T-try-ne-plan: решение «не план» по заданию — для мерки и разбора (перезаписывается по фазам)


def _kod_lista(ctx) -> dict | None:
    """Голос КОДА (ступень 0 «похоже, не план» + «фото» ред.5, `etazhi/ne_plan.py`) по картинке листа; листа нет — None."""
    import cv2
    p = str(getattr(ctx, 'sheet', '') or '')
    bgr = cv2.imread(p, cv2.IMREAD_COLOR) if p and os.path.exists(p) else None
    if bgr is None:
        return None
    et = str(HERE / 'etazhi')
    if et not in sys.path:
        sys.path.append(et)                                      # append: рядом лежат одноимённые чужим модули — не затенять
    import ne_plan as NP
    return NP.kod_govorit(bgr)


def ne_plan_step(ctx, l6: dict | None, kod=None) -> dict:
    """Два голоса «это не план»: читатель `labels7-try` (plan/kind/what) + код листа → {'chitatel_plan', 'ne_plan': {'otkaz', 'put', 'kod', 'zhurnal'}}.
    Ничего не бросает: сбой кода листа — голос молчит (отказа без двух голосов не бывает), сбой читателя — отказа нет. Решение — в `<задание>/ne-plan-zhurnal.json`."""
    et = str(HERE / 'etazhi')
    if et not in sys.path:
        sys.path.append(et)
    import ne_plan as NP
    R = NP.rules()
    chit = NP.chitatel_plan(l6, R)
    k = None
    if l6 is not None:
        try:
            k = (kod or _kod_lista)(ctx)
        except Exception as e:  # noqa: BLE001 — код листа не роняет чтение
            log(f'ne_plan: код листа — {type(e).__name__}: {e}')
    res = NP.reshenie(k, chit, l6, R, partner=bool(getattr(ctx, 'partner', False)))
    out = {'chitatel_plan': {x: chit[x] for x in ('plan', 'plan_raw', 'kind', 'what')},
           'ne_plan': {'otkaz': res['otkaz'], 'put': res['put'], 'kod': k, 'zhurnal': res['zhurnal']}}
    try:
        _atomic(Path(ctx.wd) / NE_PLAN_ZHURNAL, json.dumps(out, ensure_ascii=False))
    except OSError as e:
        log(f'ne_plan: журнал не записан — {e}')
    return out


def komnaty_step(ctx, l5: dict, labels6=None, razbor=None, ocr: str = 'zhdat', ocr_lines=None, kod=None) -> dict | None:
    """Подписи листа читателем `labels6-try` (не ответил — таблица по labels5 с пометкой `chitatel`) + OCR листа с поворотами (только подсветка,
    TG 1997) + слова человека (код, затем модель по тексту — `razbor`, ответ 88 ❓1) + журнал правок руками `<задание>/komnaty-pravki.json`
    (экран Э2, «Далее» — план try-skvoznoy-02) → `<задание>/komnaty.json`. Лист и подписи не правит. Объявление по ссылке Этажей — из наших
    index.csv (`ctx.sajt_text`: воркер нашёл строку по ссылке в тексте, T-try-imya-fajla) — столбцом «объявление»; живой сайт — этап 2.
    `ocr` (`ocr_mode`): `zhdat` — ждать OCR (как было), `fon` — не ждать: нет в кэше — таблица без подсветки с пометкой `sverka: idet` (досчитает
    фоновая сверка по `komnaty-vhod.json`), `kesh` — только кэш. `ocr_lines` — подмена получения строк OCR (тесты): (ctx, run) → строки | None.
    Ничего не бросает: сбой — строка в журнал, чтение идёт дальше (сбой разбора — таблица без него)."""
    try:
        import komnaty_tablica as KT
        t0 = time.time()
        l6 = (labels6 or _komnaty_labels6)(ctx)
        src, chit = (l6, 'labels6-try') if l6 is not None else (l5, 'labels5')
        try:                                                     # T-try-ne-plan: «план ли это» — читатель + код; сбой не роняет таблицу
            npl = ne_plan_step(ctx, l6, kod)
        except Exception as e:  # noqa: BLE001
            log(f'ne_plan: {type(e).__name__}: {e}')
            npl = {}
        if (npl.get('chitatel_plan') or {}).get('plan') == 'no':   # читатель сказал «нет»: что он вписал в rooms/dims/totals — не брать (ответ 97 ❓2)
            src = {**src, 'rooms': [], 'dims': [], 'totals': []}
        kv, src_vse = None, src
        try:                                                     # совет 106 § 2.1: несколько квартир на листе — в таблицу комнаты одной (выбор человека на Э2 — § 3.4)
            src, kv = odna_kvartira(src, getattr(ctx, 'sajt_text', '') or '', slova_cheloveka(ctx), vzyat=vybor_cheloveka(ctx.wd))
        except Exception as e:  # noqa: BLE001 — сбой выбора не роняет таблицу (останутся все комнаты, как до 8b)
            log(f'komnaty: выбор квартиры — {type(e).__name__}: {e}')
        if kv:                                                   # точки ВСЕХ квартир листа — для ДК по положению (совет 116); `odna_kvartira` и таблица не меняются
            kv = {**kv, 'tochki': tochki_kvartir(src_vse)}
        if kv:
            log(f'на листе {kv["apartments"]} квартир, взята {kv["vzyata"]}: {kv["prichina"]}')
        on = bool(KT.rules().get('proverka_ocr'))
        get = ocr_lines or _komnaty_ocr
        lines = get(ctx, ocr == 'zhdat') if on else None
        sverka = 'idet' if on and ocr == 'fon' and lines is None else None
        try:
            pp = (razbor or _komnaty_razbor)(ctx, src)
        except Exception as e:  # noqa: BLE001 — без разбора текста таблица всё равно строится
            log(f'komnaty: разбор текста — {type(e).__name__}: {e}')
            pp = None
        pr = Path(ctx.wd) / 'komnaty-pravki.json'
        edits = json.loads(pr.read_text(encoding='utf-8')) if pr.exists() else None
        tab = KT.build(src, lines, person_text=slova_cheloveka(ctx), listing_text=getattr(ctx, 'sajt_text', '') or '', chitatel=chit,
                       person_parsed=pp, edits=edits)
        tab.update(npl)                                          # T-try-ne-plan: chitatel_plan (plan/kind/what) и ne_plan (отказ, путь, журнал расхождений) — в komnaty.json
        kvartiry_v_tablicu(tab, src)                             # T-gemini-labels8b: apartments и apt строк (старый ответ → 1)
        nomera_v_tablicu(tab, src, getattr(ctx, 'sheet', None))  # T-nomera-komnat: номера комнат (совет 96 ❓2) и места кружков на листе
        if kv:
            ok = obshchaya_kvartiry(tab, kv)                     # общая и жилая — взятой квартиры; масштаб 3D — от неё (build_result)
            if ok:
                log(f'общая кв. {kv["vzyata"]}: {ok["bylo"]} → {_m2(ok["stalo"])} м² (сумма её комнат), жилая {ok["zhilaya"]}')
            tab['kvartira'] = kv                                 # какая квартира взята и почему (журнал; кнопка выбора — потом)
        if sverka:
            tab['sverka'] = sverka
        if kv and edits is None:                                 # фаза komnaty (до «Далее»): таблица на каждую квартиру — переключатель на Э2 (§ 3.4)
            try:
                pt_, lt_ = slova_cheloveka(ctx), getattr(ctx, 'sajt_text', '') or ''
                var = varianty_kvartir(src_vse, kv, lambda s: _variant_tab(KT, s, lines, pt_, lt_, chit, pp, npl, sverka), lt_, pt_,
                                       getattr(ctx, 'sheet', None))
                if var:
                    _atomic(Path(ctx.wd) / VARIANTY_FILE, json.dumps(var, ensure_ascii=False))
                    ctx.varianty = var                               # → документ Э2 (`s_variantami` в run_job): переключатель квартир
                    log(f'варианты таблицы по квартирам: {", ".join("кв. %d — %s м²" % (v["apt"], _m2(v["summa"])) for v in var["varianty"])}')
            except Exception as e:  # noqa: BLE001 — без вариантов таблица по умолчанию остаётся
                log(f'komnaty: варианты по квартирам — {type(e).__name__}: {e}')
        if ocr == 'fon':                                         # вход фоновой сверки (та же сборка, только со строками OCR) — пишет run_job ПОСЛЕ экрана
            ctx.vhod = {'src': src, 'chitatel': chit, 'pp': pp, 'person_text': slova_cheloveka(ctx),
                       'listing_text': getattr(ctx, 'sajt_text', '') or '', 'sverka': sverka or 'gotovo', 'npl': npl,   # npl — чтобы сверка не затёрла экран отказа
                       'kvartira': kv,                                                                   # src уже одной квартиры
                       **({'src_vse': src_vse} if kv else {})}                                          # все квартиры — сверка пересоберёт варианты

        _atomic(Path(ctx.wd) / 'komnaty.json', json.dumps(tab, ensure_ascii=False))
        ctx.t['komnaty'] = round(time.time() - t0, 1)
        return tab
    except Exception as e:  # noqa: BLE001 — таблица не роняет чтение
        log(f'komnaty: {type(e).__name__}: {e}')
        return None


# ── ответ сторожа бытовыми словами ───────────────────────────────────────────────────────────────────────────────

RULE_WORDS = {
    'П1': 'число комнат в ответе не сходится с числом подписей на листе',
    'П2': 'на плане слиты или лишние комнаты',
    'П3': 'у комнаты нет входа',
    'П4': 'сумма площадей комнат не сходится с площадью объявления',
    'П7': 'площадь комнаты не сходится с цифрой на листе',
    'П7с': 'контур комнаты не держится на стенах',
    'П10': 'лишняя маленькая комната вне плана',
    'Нал': 'начерченный план не лёг на лист',
}


def human_guard(verdict: str, g: dict | None = None) -> dict:
    """Ярлык сторожа (`storozh.verdict`: «проверено …» / «проверено частично (…)» / «звонок П3,П7 …» / «отказ») → {'state': ready|partial|fix|refused,
    'text': бытовыми словами, 'rules': [{'code', 'text'}]}. Коды правил — из ярлыка; что не так — словами из `RULE_WORDS`."""
    v = (verdict or '').strip()
    g = g or {}
    if v.startswith('проверено частично'):
        why = re.search(r'\(([^)]*)\)', v)
        extra = why.group(1) if why else ''
        return {'state': 'partial', 'text': 'Готово, но проверено не всё' + (f': {extra}' if extra else ''), 'rules': []}
    if v.startswith('проверено'):
        return {'state': 'ready', 'text': 'Готово: проверка не нашла, к чему придраться', 'rules': []}
    if v.startswith('звонок'):
        codes = [c for c in re.split(r'[,\s]+', v[len('звонок'):].split('(')[0]) if c]
        rules = [{'code': c, 'text': RULE_WORDS.get(c, 'признак из правил проверки')} for c in codes]
        what = '; '.join(r['text'] for r in rules) or 'проверка нашла расхождение'
        return {'state': 'fix', 'text': f'На правку: {what}', 'rules': rules}
    why = str(g.get('исход') or '').strip()
    return {'state': 'refused', 'text': 'Прочитать не удалось' + (f': {why}' if why else ''), 'rules': []}


# ── масштаб ──────────────────────────────────────────────────────────────────────────────────────────────────

def _ring_m2(contour: list) -> float:
    s = 0.0
    for i, (x1, y1) in enumerate(contour):
        x2, y2 = contour[(i + 1) % len(contour)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0 / 1e4


def scale_rules() -> dict:
    return json.loads(SCALE_RULES_PATH.read_text(encoding='utf-8'))


def scale_tier(dev: float, rules: dict | None = None) -> str:
    """`confirmed` (|N| ≤ confirmed_max) / `approx` (до approx_max) / `off` — по доле площади, начерченной внутри стен, от опоры (`try_scale_rules.json`)."""
    r = rules or scale_rules()
    a = abs(dev)
    return 'confirmed' if a <= float(r['confirmed_max']) + 1e-9 else 'approx' if a <= float(r['approx_max']) + 1e-9 else 'off'


def drawn_inside_m2(res: dict, plan: dict, excl) -> float | None:
    """Площадь начерченного ВНУТРИ стен, м²: контур комнаты плана минус полоса полутолщины каждой стены (`try_sverka.wall_cut`; толщины — `storozh_rules.json`
    p4.wall_thickness_m, как у П4 сторожа). Те же комнаты, что у прежней суммы: балконы/лоджии (`outdoor`) и исключённое подписью не считаются. Комнаты ответа
    сопоставляются с комнатами плана по номеру `p<уровень>-r<номер>` (так их называет переходник). Нет ни одной комнаты — None."""
    import pipeline
    import try_sverka
    from shapely.geometry import Polygon
    kk = {'cm': 0.01, 'm': 1.0, 'mm': 0.001}.get(str(plan.get('units') or 'cm'), 0.01)
    sr = try_sverka.storozh_rules()
    by_id = {str(r.get('id')): r for p in res.get('panels', []) for r in p.get('rooms', [])}
    total, n = 0.0, 0
    for pi, lv in enumerate(plan.get('levels') or []):
        cut = try_sverka.wall_cut({'levels': [lv]}, kk, sr)
        for j, r in enumerate(lv.get('rooms') or []):
            rr = by_id.get(f'p{pi}-r{j}')
            pts = r.get('polygon') or []
            if rr is None or len(pts) < 3:
                continue
            if 'outdoor' in (rr.get('flags') or []) or pipeline._excluded([str(rr.get('name') or '')], excl):
                continue
            g = Polygon([(float(x) * kk, float(y) * kk) for x, y in pts])
            g = g if g.is_valid else g.buffer(0)
            if g.is_empty:
                continue
            total += float((g if cut is None else g.difference(cut)).area)
            n += 1
    return total if n else None


def parts_area(l5: dict | None) -> dict | None:
    """Общей площади на листе нет — сумма напечатанных площадей комнат (без лоджий/балконов), но только когда у КАЖДОЙ названной комнаты цифра прочитана
    (иначе сумма неполная — не опора). Флаг `area_sum_of_parts`."""
    rows = [r for r in (l5 or {}).get('rooms') or [] if isinstance(r, dict) and (r.get('name') or r.get('area_text') or r.get('area_m2') is not None)]
    inner = [r for r in rows if str(r.get('type') or '') != 'balcony' and not re.search(r'лодж|балкон|terrace|balcon', str(r.get('name') or ''), re.I)]
    if len(inner) < 3 or any(_f(r.get('area_m2')) is None or r.get('unsure') for r in inner):
        return None
    v = round(sum(_f(r['area_m2']) for r in inner), 2)   # type: ignore[misc]
    return {'m2': v, 'src': 'sheet', 'approx': False, 'excl': [], 'conv': 'rooms', 'raw': 'сумма площадей комнат листа', 'flags': ['area_sum_of_parts']}


def decide_scale(res: dict, l5: dict | None, listing_text: str = '', person: dict | None = None, plan: dict | None = None) -> dict:
    """Опора масштаба по общей площади → {'status': area|not_verified, 'areaM2', 'areaSrc', 'flags', 'lin', 'dev', 'drawnM2', 'tier'}.
    Площадь: человек (`person.total`) → объявление (`listing.total_area`) → подписи листа (labels5 `totals`, а нет — сумма комнат листа), сведённые
    `listing.pick_area` (разошлись > 5 % — не угадываем). Начерченное — сумма комнат плана (без лоджий и исключённого подписью) ВНУТРИ стен (`drawn_inside_m2`;
    `plan` — plan.v1 до правок человека); `dev` = начерчено / опора − 1 по площади. Пороги — `try_scale_rules.json`: ≤ 5 % `confirmed`, до 15 % `approx` (оба —
    статус `area`, 3D как раньше), больше — `off` = `not_verified` (+ `scale_area_conflict`; нет опоры — `scale_no_area`). Без `plan` (старые вызовы) — по осям
    стен по контурам ответа + флаг `scale_axes_only`. Размеры ответа НЕ пересчитываются: масштаб либо подтверждён, либо нет."""
    import listing
    import pipeline
    sheet_a = listing.sheet_area(labels5_as_labels4(l5)['areas']) or parts_area(l5)
    text_a = listing.total_area(listing_text or '')
    fl: list = []
    mine = None
    if person and person.get('total') is not None:
        cyr = any(re.search(r'[а-яё]', str(r.get('name') or ''), re.I) for p in res.get('panels', []) for r in p.get('rooms', []))
        mine = {'m2': round(float(person['total']), 2), 'src': 'text', 'approx': False, 'excl': [], 'conv': 'rooms' if cyr else 'gia', 'raw': 'со слов человека', 'flags': []}
    area, afl = listing.pick_area(mine or text_a, sheet_a)
    fl += afl
    if mine and area:
        area = area if area['src'] == 'both' else dict(area, src='person')
    if not area:
        return {'status': 'not_verified', 'areaM2': None, 'areaSrc': None, 'flags': fl + (['scale_no_area'] if not afl else []), 'lin': None}
    got = None
    if plan:
        try:
            got = drawn_inside_m2(res, plan, area.get('excl'))
        except Exception:  # noqa: BLE001 — нет shapely/правил: считаем по осям, флагом
            got = None
    if got is None:
        got = 0.0
        fl.append('scale_axes_only')
        for p in res.get('panels', []):
            for r in p.get('rooms', []):
                if 'outdoor' in (r.get('flags') or []) or pipeline._excluded([str(r.get('name') or '')], area.get('excl')):
                    continue
                got += _ring_m2(r['contour'])
    if got <= 0:
        return {'status': 'not_verified', 'areaM2': area['m2'], 'areaSrc': area['src'], 'flags': fl + ['scale_no_area'], 'lin': None}
    ref = float(area['m2'])
    lin = round(math.sqrt(got / ref) - 1, 4)
    dev = round(got / ref - 1, 4)
    tier = scale_tier(dev)
    fl += list(area.get('flags') or [])
    out = {'areaM2': area['m2'], 'areaSrc': area['src'], 'lin': lin, 'dev': dev, 'drawnM2': round(got, 1), 'tier': tier}
    if tier != 'off':
        return dict(out, status='area', flags=fl + ['scale_from_area'])
    return dict(out, status='not_verified', flags=fl + ['scale_area_conflict'])


# ── цепочка снимка ─────────────────────────────────────────────────────────────────────────────────────────────

class Ctx:
    """Папки одного задания на пути Этажей и всё, что нужно шагам цепочки."""

    def __init__(self, wd: Path, snap: dict, job_id: str, sheet: Path, listing_text: str, stage, timeout_s: float, py: str, slot: bool = True,
                 runs_base: Path | None = None, sajt_text: str = ''):
        self.wd, self.snap, self.job_id, self.sheet = Path(wd), snap, job_id, Path(sheet)
        self.listing_text, self.stage, self.timeout_s, self.py, self.slot = listing_text or '', stage, timeout_s, py, slot
        self.sajt_text = sajt_text or ''                        # объявление из наших index.csv по ссылке Этажей в тексте (`--sajt-file`, T-try-imya-fajla)
        self.partner = False                                    # задание партнёра API (`--partner`): «не план» — одним голосом читателя, без экрана (TG 4851 ❓306)
        self.sid = 'try-' + re.sub(r'[^A-Za-z0-9_-]', '', job_id)[:16]
        self.root = self.wd / 'etazhi'
        self.plans = self.root / 'plans'
        self.run = self.root / 'run'
        self.runs_base = runs_base
        self.obyavlenie = ''                                    # текст объявления по ссылке — этап 2 плана (не текст загрузки человека)
        self.t = {}
        self.vhod = None                                        # вход фоновой сверки OCR (фаза komnaty), см. `run_sverka`
        self.varianty = None                                    # таблица на каждую квартиру листа (фаза komnaty, `varianty_kvartir`) → `s_variantami`
        self.effort = None                                      # решение об уровне размышления агента (`try_effort.resolve`) → `etazhi.effort` результата
        self.shagi: dict = {}                                   # секунды шагов для строки «время шагов» (T-20261202-8 ч. Б); в результат и на сервер НЕ идут (там `ctx.t` → `timings`, ≤ 30 ключей)

    @property
    def vdir(self) -> Path:
        return Path(self.snap['dir'])

    @property
    def opus(self) -> Path:
        return self.run / self.sid / 'opus'


@contextlib.contextmanager
def zamer(ctx, key: str):
    """Секунды шага → `ctx.shagi[key]` (повторы суммируются). У `ctx` без `shagi` (подставной в тестах) — молча без замера."""
    t0 = time.time()
    try:
        yield
    finally:
        d = getattr(ctx, 'shagi', None)
        if isinstance(d, dict):
            d[key] = round(d.get(key, 0.0) + time.time() - t0, 1)


# Ключи строки «время шагов» фазы build/all (T-20261202-8 ч. Б; владелец TG 3229/3231): шаг не выполнялся (выключатель, фон взят) — null, но ключ на месте.
SHAGI_BUILD = ('ozhidanie_fona', 'agent', 'polnyj', 'tolshchina', 'proemy', 'podtyazhka', 'poisk_formy', 'imena', 'perehodnik')


def vremya_shagov(ctx, phase: str) -> dict:
    """ОДИН словарь секунд по шагам задания: числа `ctx.t` (подписи, таблица, агент, polnyj…) + `ctx.shagi` (шаги «строим», запуск фона); в фазе build/all ключи SHAGI_BUILD
    всегда есть. `agent_t0` — метка времени, не длительность — не входит."""
    out = {k: v for k, v in ctx.t.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and k != 'agent_t0'}
    out.update(ctx.shagi)
    if phase != 'komnaty':
        for k in SHAGI_BUILD:
            out.setdefault(k, None)
    return out


def log_vremya(ctx, phase: str, t_job: float) -> None:
    """Одна строка в pipeline.log задания в конце процесса: `[try_etazhi] время шагов: {...}` — секунды каждого шага (одной строкой, в любом исходе: готово, отказ, сбой)."""
    d = vremya_shagov(ctx, phase)
    d['faza'] = phase
    d['vsego_processa'] = round(time.time() - t_job, 1)
    log('время шагов: ' + json.dumps(d, ensure_ascii=False))


def dlya_llm(obyavlenie_text: str) -> str:
    """Добавка для агента — ТОЛЬКО текст объявления по ссылке (этап 2 плана; пока не подключён — всегда NO_LISTING). Слова человека из загрузки
    («размеры своими словами») агенту до рисования не идут (урок 1103, план try-skvoznoy-02 С1): они — в таблицу комнат и масштаб после ответа."""
    t = ' '.join((obyavlenie_text or '').split())[:LISTING_MAX]
    return t or NO_LISTING


def _listing_bez_kn(text: str) -> str | None:
    """`listing.json` без ключа приписки `obyavlenie.kvartira_kn` (его кладёт `try_pripiska.pripisat`) — для сравнения с базовым видом; не разобрался — None."""
    try:
        j = json.loads(text)
        ob = dict(j['obyavlenie'])
        ob.pop('kvartira_kn', None)
        return json.dumps(dict(j, obyavlenie=ob), ensure_ascii=False)
    except (ValueError, KeyError, TypeError):
        return None


def prepare_plans(ctx: Ctx, force: bool = False) -> None:
    """Папка листа для снимка: `plans/<id>/plan.png` (лист задания) и `listing.json` с добавкой для агента (`obyavlenie.dlya_llm` — объявление по ссылке).
    Равные файлы НЕ переписываются (T-20261202-8: агент фоном может читать их, пока фаза «строим» готовит ту же папку — без гонки); `force` — переписать в любом случае
    (после сброса фона вход возвращается к базовому виду). Фон ещё жив, а в listing.json лишь ключ приписки `kvartira_kn` — файл тоже не трогаем (сверит отпечаток)."""
    d = ctx.plans / ctx.sid
    d.mkdir(parents=True, exist_ok=True)
    png = d / 'plan.png'
    if force or not png.exists() or sha_file(png) != sha_file(ctx.sheet):
        shutil.copy(ctx.sheet, png)
    new = json.dumps({'obyavlenie': {'dlya_llm': dlya_llm(ctx.obyavlenie)}}, ensure_ascii=False)
    lf = d / 'listing.json'
    have = None
    if not force:
        with contextlib.suppress(OSError):
            have = lf.read_text(encoding='utf-8')
    if have is None or not (have == new or (_listing_bez_kn(have) == new and fon_zhiv(ctx))):
        lf.write_text(new, encoding='utf-8')
    ctx.run.mkdir(parents=True, exist_ok=True)


def _env(ctx: Ctx, **kv) -> dict:
    env = {**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1', 'PYTHONUNBUFFERED': '1',
           'LLM_GATEWAY_PODPISKA': 'sonnet'}                       # шлюз ответил ошибкой/«денег нет» — подписи листа читает Claude Sonnet по подписке (TG 7313)
    env.update({k: str(v) for k, v in (getattr(ctx, 'popytka_env', None) or {}).items()})   # метка попытки (`popytka_postavit`): раннер снимка может сверить токен перед записью в run/
    env.update({k: str(v) for k, v in kv.items()})
    return env


def labels5_step(ctx: Ctx) -> dict | None:
    """ОДИН вызов читателя подписей `reader_v2` из снимка (labels5, платно ≈ $0,0046, потолок LABELS5_CAP_USD) → `<run>/vlm2/<id>/labels5.json`.
    `run_sb100.agent.py` ниже берёт этот же файл (лежащий ответ не перезапрашивается) — второго вызова нет. → ответ или None (читатель не ответил)."""
    l5dir = ctx.run / 'vlm2'
    l5dir.mkdir(parents=True, exist_ok=True)
    have = l5dir / ctx.sid / 'labels5.json'
    if have.exists():                                           # фаза «строим» в папке фазы «таблица»: ответ уже есть, второго вызова нет
        return _gemini_otvet(have, 'labels5')
    if PZ.vkl():                                                # повтор записи: ответа нет — не зовём (запись кладётся до первого шага, сюда не дойдёт)
        gemini_net('labels5', PZ.NET_ZAPISI + ' (повтор записи стенда) — не зову')
        return None
    t0 = time.time()
    try:
        r = subprocess.run([ctx.py, '-I', str(ctx.vdir / 'reader_v2.py'), '--cap', f'{LABELS5_CAP_USD:.3f}', '--total-cap', f'{LABELS5_CAP_USD:.3f}', ctx.sid],
                           env=_env(ctx, READER2_OUT=l5dir, READER2_PLANS=ctx.plans), capture_output=True, text=True, timeout=400)
    except (subprocess.SubprocessError, OSError) as e:
        ctx.t['labels5'] = round(time.time() - t0, 1)
        gemini_net('labels5', f'{type(e).__name__}: {e}')
        return None
    ctx.t['labels5'] = round(time.time() - t0, 1)
    if not have.exists():
        gemini_net('labels5', r.stdout + r.stderr)
        return None
    return _gemini_otvet(have, 'labels5')


def labels5_usd(ctx: Ctx) -> float:
    p = ctx.run / 'vlm2' / ctx.sid / 'calls.jsonl'
    try:
        rows = [json.loads(x) for x in open(p, encoding='utf-8') if x.strip()]
        return float(rows[-1].get('usd') or 0.0) if rows else 0.0
    except (OSError, ValueError):
        return 0.0


_AGENTS_LIVE: list = []                                         # запущенные `agent_step` раннеры (Popen) этого процесса — для остановки агента фоном (`_fon_sigterm`)


GEMINI_PRIPISKA = HERE / 'etazhi' / 'PRIPISKA-gemini.md'
GEMINI_PRIPISKA_FILE = 'gemini-pripiska.txt'                    # в папке листа; читает раннер (`pripiska_gemini`)


def gemini_dlya_opus(ctx: Ctx, chitat=None) -> str | None:
    """T-20261207-32 (владелец TG 4440): до агента — ответ Gemini (тот же вызов, что таблица комнат: лежит — второго нет) → `<plans>/<id>/gemini-pripiska.txt`:
    текст `etazhi/PRIPISKA-gemini.md` + JSON ответа СЛОВАМИ модели (из сырого ответа: типы по-русски). → md5 приписки без JSON или None (Gemini не ответил —
    Opus читает один только лист, строка в журнал, чтение не падает). Раннер снимка приписку не читает (снимок до T-20261207-32) — Gemini здесь не зовётся."""
    try:
        umeet = 'def pripiska_gemini(' in (Path(ctx.vdir) / RUNNER).read_text(encoding='utf-8')
    except (OSError, AttributeError, TypeError):
        umeet = False
    if not umeet:
        return None
    f = Path(ctx.plans) / ctx.sid / GEMINI_PRIPISKA_FILE
    with contextlib.suppress(OSError):
        f.unlink()                                              # прошлый ответ не должен уйти, если нынешний не получен
    try:
        (chitat or _komnaty_labels6)(ctx)
        raw = (labels6_dir(ctx) / ctx.sid / 'raw-T-labels6-try.txt').read_text(encoding='utf-8')
        j = json.loads(re.search(r'\{.*\}', raw, re.S).group(0))
        shapka = GEMINI_PRIPISKA.read_text(encoding='utf-8')
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('\n\n' + shapka + '\n' + json.dumps(j, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    except Exception as e:  # noqa: BLE001 — без Gemini читаем как раньше, чтение не роняем
        gemini_net('приписка для Opus', f'{type(e).__name__}: {str(e)[:150]}')
        log('задание Opus — без приписки Gemini')
        return None
    md5 = hashlib.md5(shapka.encode('utf-8')).hexdigest()
    log(f'Gemini для Opus: приписка md5 {md5} + ответ {len(raw)} знаков')
    return md5


def flag_ocr_zaranee(ctx: Ctx) -> None:
    """Флаг «слова на листе» — с пределом потоков OCR в кэш прогона до прогонщика снимка (`ocr_flag`): сам прогонщик считал бы его без предела."""
    import komnaty_tablica as KT
    import ocr_flag
    sheet = next(iter(sorted((Path(ctx.plans) / ctx.sid).glob('plan.*'))), None)     # тот же файл, что `sheet_file` прогонщика
    if sheet is None or not ocr_ready():
        return
    t = time.time()
    ok = ocr_flag.zapolnit(ctx.vdir, ctx.run, sheet, os.path.expanduser(os.environ.get('OCR_TRIAL_PY') or KT.OCR_PY_DEFAULT))
    log(f'флаг «слова на листе» заранее: {"готов" if ok else "не вышел — посчитает прогонщик"}, {time.time() - t:.0f} с')


def povtor_polozhit(ctx: Ctx) -> dict:
    """Повтор записи стенда (Z101): запись листа задания (`ctx.povtor_vhod` — загрузка человека, по её sha256) — в папку задания байт в байт. Нет записи — отказ."""
    src = getattr(ctx, 'povtor_vhod', None)
    try:
        if src is None:
            raise PZ.NetZapisi(f'{PZ.NET_ZAPISI}: лист задания неизвестен (повтор записи стенда) — нейросеть не зову')
        return PZ.polozhit(src, ctx.wd, ctx.sid)
    except PZ.NetZapisi as e:
        raise EtazhiError('pipeline_error', False, f'etazhi: {e}') from None


POPYTKA = '.popytka'                                            # `run/.popytka`: {job, nomer, token, pid, t0} — чья эта `run/` (Z120, совет советника § 4 «Папки»)


def popytka_postavit(ctx) -> dict | None:
    """Метка попытки ДО запуска агента: номер (1 + сколько раз `run/` уже уносили в сторону) и случайный токен. Токен и путь к метке уходят агенту в окружении
    (`TRIAL_POPYTKA_TOKEN`, `TRIAL_POPYTKA_FILE`) — раннер снимка может сверять их перед записью в `run/`; сама проверка здесь, после агента (`popytka_proverit`).
    Сбой записи — только журнал: метки нет — проверки нет, как было."""
    import uuid
    ctx.popytka, ctx.popytka_env = None, {}
    try:
        root = Path(ctx.root)
        n = 1 + (sum(1 for e in root.iterdir() if e.name.startswith(RUN_BROSHENO)) if root.is_dir() else 0)
        rec = {'job': ctx.job_id, 'nomer': n, 'token': uuid.uuid4().hex, 'pid': os.getpid(), 't0': round(time.time(), 1)}
        Path(ctx.run).mkdir(parents=True, exist_ok=True)
        _atomic(Path(ctx.run) / POPYTKA, json.dumps(rec, ensure_ascii=False))
    except OSError as e:
        log(f'агент: метка попытки не записана — {e}')
        return None
    ctx.popytka = rec
    ctx.popytka_env = {'TRIAL_POPYTKA_FILE': str(Path(ctx.run) / POPYTKA), 'TRIAL_POPYTKA_TOKEN': rec['token'], 'TRIAL_POPYTKA_N': rec['nomer']}
    return rec


def popytka_proverit(ctx) -> None:
    """После агента: `run/.popytka` всё ещё наша (тот же токен)? Нет (нет файла, другой токен) — `run/` унесли в сторону или её занял другой писатель: ответ этой попытки не берём
    (иначе чужой `table.tsv` попал бы в результат этого задания) — повтор. Метки не ставили (`ctx.popytka` нет) — не проверяем."""
    rec = getattr(ctx, 'popytka', None)
    if not rec:
        return
    cur = _json(Path(ctx.run) / POPYTKA)
    if not isinstance(cur, dict) or cur.get('token') != rec['token']:
        who = cur.get('nomer') if isinstance(cur, dict) else None
        log(f'агент: run/ принадлежит другой попытке (наша {rec["nomer"]}, в метке {who if who is not None else "нет метки"}) — ответ не берём')
        raise EtazhiError('pipeline_error', True, f'etazhi: папка чтения занята другой попыткой задания (наша {rec["nomer"]}) — повтор')


def agent_step(ctx: Ctx) -> int:
    """Агент по подписке → чистка → сверка → наложение → сторож: `run_sb100.agent.py` снимка на одном листе (вход — папка листа, выход — `<run>/<id>/opus/*`).
    Под общей очередью тяжёлых (1 ядро), потоки библиотек = 1. Пока агент читает — стадия «labels» (читается), как только ответ лёг — «walls» (проверяется)."""
    nezakonchennyj_v_storonu(ctx)                               # повтор в той же папке после «позже»: до слежения за `answer.txt`/`STOP` — старые не должны считаться новыми
    if PZ.vkl():                                                # повтор записи: перенос выше унёс и положенный ответ агента — кладём заново, иначе раннер позвал бы агента
        n = len(povtor_polozhit(ctx)['polozheno'])
        if n:
            log(f'повтор записи стенда: ответ агента положен заново ({n} файл.) — раннер возьмёт его, агента не зовёт')
    if ctx.runs_base:
        record_run(ctx.runs_base, ctx.job_id)                   # прогон агента пошёл в счёт суточного потолка
    import try_effort                                           # T-20261130-effort-po-kachestvu: уровень размышления — по вердикту OpenCV листа, кодом (правило try-effort-po-kachestvu.json)
    ctx.effort = try_effort.resolve(ctx)
    gemini_dlya_opus(ctx)
    popytka_postavit(ctx)                                       # метка «эта run/ — моя попытка» до раннера; после агента сверяем (popytka_proverit)
    cmd = [ctx.py, '-I', str(ctx.vdir / RUNNER), '--sheets-dir', str(ctx.plans), '--sheets', ctx.sid, '--reader', 'agent',
           '--agent-dir', str(ctx.vdir / 'tools' / 'floorplan'), '--agent-effort', ctx.effort['effort'], '--labels5', '--cap', '1', '--labels5-cap', f'{LABELS5_CAP_USD:.2f}',
           '--par', '1', '--snap', str(ctx.vdir), '--out', str(ctx.run)]
    stop = threading.Event()

    def watch():                                                # ответ агента лёг на диск → дальше проверка
        while not stop.wait(2.0):
            if (ctx.opus / 'answer.txt').exists() or (ctx.run / 'STOP').exists():
                ctx.stage('walls')
                return
    th = threading.Thread(target=watch, daemon=True)
    th.start()
    slot: contextlib.AbstractContextManager
    if ctx.slot:
        import heavy_slot as hs
        slot = hs.heavy_slot('trial-etazhi', min_gb=2.0, timeout=ctx.timeout_s, cmd=f'trial-etazhi {ctx.job_id}')
    else:
        slot = contextlib.nullcontext({'waited_s': 0.0})
    if ctx.slot:
        try:
            import zamer_stadij
            slot = zamer_stadij.ozhidanie_slota(ctx.wd, 'heavy-slot-agent', slot)      # Z183-zamer2: очередь тяжёлых перед агентом (и отказ очереди) → ozhidanie:* в zamer.jsonl
        except Exception:  # noqa: BLE001
            pass
    t0 = time.time()
    try:
        with slot as s:
            ctx.t['slot_wait'] = round(float((s or {}).get('waited_s') or 0.0), 1) if isinstance(s, dict) else 0.0
            flag_ocr_zaranee(ctx)                              # под той же очередью тяжёлых, до прогонщика
            ctx.t['agent_t0'] = t_a = time.time()
            with open(ctx.root / 'runner.log', 'ab') as out:     # своя группа процессов: при обрыве останавливаем агента вместе с его `claude`, и только его
                # `_env(…)` — прямо здесь: договор снимка (`snimok_dogovor.py`) читает переменные из вызова `_env` в agent_step.
                # Повтор записи стенда (Z101): `PZ.env_agenta()` — заглушка вместо `claude` и счётчика лимита; режим выкл — пусто, как было.
                p = subprocess.Popen(cmd, env=_env(ctx, VORONKA_DIR=str(ctx.vdir), **agent_five_env(), **SV.env_agenta(agent_srok_s(), t_a), **PZ.env_agenta()), stdout=out, stderr=subprocess.STDOUT,
                                     start_new_session=True)
                zapisat_runner(ctx, p)                          # pid раннера на диск: следующая попытка задания (аренда потеряна, воркер убит) остановит осиротевший
                _AGENTS_LIVE.append(p)                          # агент фоном: его SIGTERM-обработчик гасит и эту (отдельную) группу — иначе `claude` остался бы
                try:
                    with _sigterm_gasit_agenta():
                        rc = wait_agent(ctx, p, agent_srok_s(), t_a)
                finally:
                    with contextlib.suppress(ValueError):
                        _AGENTS_LIVE.remove(p)
    finally:
        stop.set()
    ctx.t['agent'] = round(time.time() - t0 - ctx.t.get('slot_wait', 0.0), 1)
    popytka_proverit(ctx)
    return rc


RUNNER_PID = 'agent-runner.json'                               # `etazhi/agent-runner.json`: {pid, t0, run} — раннер агента, запущенный `agent_step` (своя сессия: смерть процесса задания его НЕ убивает)


def zapisat_runner(ctx, p) -> None:
    """Номер группы раннера агента — на диск. 23.12 (тур DnteKcq2…): пропал DNS, аренда потеряна, воркер убил процесс задания, а раннер (своя сессия) дочитал лист и дописал ответ и
    `table.tsv` в `run/` уже НОВОЙ попытки — та перенесла `run/` в сторону, новый раннер отказал «уже есть table.tsv». Сбой записи — только журнал."""
    try:
        _atomic(Path(ctx.root) / RUNNER_PID, json.dumps({'pid': p.pid, 't0': time.time(), 'run': str(ctx.run)}))
    except OSError as e:
        log(f'агент: pid раннера не записан — {e}')


def _runner_zhiv(pid, run) -> bool:
    """Жив ли раннер агента с этим pid И этой папкой выхода: kill 0 + cmdline из /proc (pid мог достаться чужому процессу). Нет /proc — по kill 0."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    try:
        cmd = Path(f'/proc/{pid}/cmdline').read_bytes()
    except OSError:
        return True
    return RUNNER.encode() in cmd and str(run).encode() in cmd


def staryj_runner_stop(ctx) -> int | None:
    """Раннер прошлой попытки этого задания ещё жив (воркер убит, а он в своей сессии дочитывает) — остановить его группу ДО переноса `run/` в сторону. → pid или None."""
    rec = _json(Path(ctx.root) / RUNNER_PID)
    pid = rec.get('pid') if isinstance(rec, dict) else None
    if not _runner_zhiv(pid, ctx.run):
        return None
    stop_group_pid(pid, grace_s=10.0)
    log(f'повтор: раннер прошлой попытки (pid {pid}) ещё работал — остановлен до переноса, дописать в новую run/ он не успеет')
    return pid


@contextlib.contextmanager
def _sigterm_gasit_agenta():
    """SIGTERM процессу задания (воркер потерял аренду / останов службы) гасит и раннер агента: он в отдельной сессии и сам бы жил дальше, жёг подписку и писал в `run/`.
    Свой обработчик только если сигнал не занят (у `agent-fon` свой `_fon_sigterm`) и мы в главном потоке; выход — прежний обработчик на место."""
    prev, ustanovlen = None, False
    try:
        if threading.current_thread() is threading.main_thread() and signal.getsignal(signal.SIGTERM) in (signal.SIG_DFL, None):
            def gasit(signum, frame):
                for pr in list(_AGENTS_LIVE):
                    with contextlib.suppress(Exception):
                        stop_group(pr, grace_s=5.0)
                raise SystemExit(143)
            prev = signal.signal(signal.SIGTERM, gasit)
            ustanovlen = True
    except (ValueError, OSError):
        ustanovlen = False
    try:
        yield
    finally:
        if ustanovlen:
            signal.signal(signal.SIGTERM, prev if prev is not None else signal.SIG_DFL)


def agent_srok_s(env=None) -> float:
    """Срок чтения листа агентом, с: `TRIAL_AGENT_SROK_S` (> 0), иначе 600. Срок очереди тяжёлых (`heavy_slot`) — отдельно, сюда не входит."""
    env = os.environ if env is None else env
    try:
        v = float(env.get('TRIAL_AGENT_SROK_S') or AGENT_SROK_DEFAULT)
    except ValueError:
        return AGENT_SROK_DEFAULT
    return v if v > 0 else AGENT_SROK_DEFAULT


def stop_group(p: subprocess.Popen, grace_s: float = 10.0) -> None:
    """Остановить процесс агента со всей его группой. Группа своя (`start_new_session=True` → номер группы = pid из Popen): чужие процессы
    не задевает (pkill/pgrep -f нельзя). SIGTERM группе → ждём сам процесс ≤ grace_s → SIGKILL остатку группы (внуки — `claude` агента)."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(p.pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        if sig == signal.SIGTERM:
            try:
                p.wait(timeout=grace_s)
            except subprocess.TimeoutExpired:
                pass
    p.wait()


def wait_agent(ctx: Ctx, p: subprocess.Popen, srok_s: float, t_a: float, tick: float = 1.0) -> int:
    """Ждём раннер агента. Ответ (`opus/answer.txt`) не лёг за `srok_s` от старта → остановить группу (вторая попытка внутри агента так
    не начнётся) и отказ `read_timeout` без повтора: человек жмёт «загрузить» сам (владелец TG 2561). Ответ лёг — ждём проверку до
    общего срока задания (`ctx.timeout_s`, как прежде `subprocess.run(timeout=…)`). → код выхода раннера."""
    answer = ctx.opus / 'answer.txt'
    while True:
        try:
            return p.wait(timeout=tick)
        except subprocess.TimeoutExpired:
            pass
        el = time.time() - t_a
        if el >= srok_s and not answer.exists():
            stop_group(p)
            msg = f'агент: срок {srok_s:g} с вышел, остановлен (pid {p.pid})'
            ctx.t['agent_srok'] = srok_s
            ctx.t['agent'] = round(time.time() - t_a, 1)
            log(f'{msg}; ctx.t {json.dumps({k: v for k, v in ctx.t.items() if k != "agent_t0"}, ensure_ascii=False)}')
            zapis_sroka(ctx, msg, ctx.t['agent'], srok_s)
            raise EtazhiError('read_timeout', False, f'etazhi: {msg}, чтение {ctx.t["agent"]:g} с')
        if el >= ctx.timeout_s:
            stop_group(p)
            raise subprocess.TimeoutExpired(p.args, ctx.timeout_s)


def zapis_sroka(ctx: Ctx, msg: str, sec: float, srok_s: float) -> None:
    """Обрыв по сроку — строкой в журнал вызовов агента (`vetka-a/calls.jsonl`): трасса (`try_trace.collect`) покажет шаг агента с ошибкой
    и временем чтения (сам агент, убитый посреди вызова, строку не допишет). Сбой записи — только журнал: отказ задания от неё не зависит."""
    try:
        d = ctx.run / 'vetka-a'
        d.mkdir(parents=True, exist_ok=True)
        row = {'id': f'{ctx.sid}__b', 'called': True, 'ok': False, 'error': msg, 'sec': round(sec, 1), 'srok_s': srok_s,
               'effort': (ctx.effort or {}).get('effort') or os.environ.get('TRIAL_AGENT_EFFORT') or 'medium', 'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
        if ctx.effort:                                          # почему этот уровень: вердикт OpenCV, источник (pravilo|env|net_ocenki|umolchanie), перекрытое окружение
            row.update(kachestvo=ctx.effort['kachestvo'], istochnik=ctx.effort['istochnik'], **({'perekryto': ctx.effort['perekryto']} if ctx.effort.get('perekryto') else {}))
        with open(d / 'calls.jsonl', 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError as e:
        log(f'агент: строка срока в calls.jsonl — {e}')


# ── агент фоном (T-20261202-8; владелец TG 3223/3225 «да», 3229/3231 «ок»; план — ответ советника `otvet-parallel`) ─────────────────────────────────────
# Во вход агента не входят ни таблица комнат, ни «Далее» (С1, урок 1103: слова и числа человека до рисования агенту не идут), кроме квартиры K из N (ключ `kvartira_kn`
# приписки — её выключатель сейчас false). Значит, читать лист можно сразу после таблицы, пока человек её смотрит: фаза komnaty запускает процесс `agent-fon`
# (`spawn_agent_fon`, своя сессия, как сверка) — `pripisat` → `agent_step` в ТОЙ ЖЕ папке `etazhi/run/`, где потом работает «строим».
# «Строим» (`fon_vzyat`) берёт готовый ответ, только если «отпечаток входа» фона сошёлся с тем, что собрался бы читать агент сейчас (лист, объявление, K из N, уровень
# размышления, снимок кода); не сошёлся / фон упал / ответ не лёг в срок → процесс гасится (`stop_group_pid`), всё, что он написал в `run/`, уходит в
# `run-fon-otbros/` (кэш читателей подписей `vlm2`/`vlm6` остаётся: платный вызов не повторяем), вход возвращается к базовому виду — и агент идёт как прежде.
# Кэша между заданиями НЕТ (повторная загрузка = новое чтение, TG 2561). Выключатель `TRIAL_AGENT_FON` (по умолчанию ВЫКЛ; включает директор после приёмки):
# выкл — `spawn_agent_fon` ничего не запускает и не пишет, `fon_vzyat` без метки `start.json` ничего не трогает: путь побайтно прежний.
FON_ENV = 'TRIAL_AGENT_FON'
FON_MAX_ENV = 'TRIAL_AGENT_FON_MAX'
FON_MAX_DEFAULT = 2                                            # фоновых агентов сразу на всю /try (с проверяющими ≤ 2 активных — правила машины; третьему — без фона)
FON_DIR = 'agent-fon'                                          # `etazhi/agent-fon/`: start.json (запуск), otpechatok.json (вход фона), itog.json (исход), otbros.json (почему сброшен), job.log
FON_START, FON_OTPECHATOK, FON_ITOG, FON_OTBROS_REC = 'start.json', 'otpechatok.json', 'itog.json', 'otbros.json'
FON_OTBROS = 'run-fon-otbros'                                  # куда уходит `run/` сброшенного фона (рядом с `run/`, в `etazhi/`)
FON_KEEP = ('vlm2', 'vlm6')                                    # кэш читателей подписей в `run/`: платный, к агенту не относится — при сбросе остаётся
RUN_BROSHENO = 'run-brosheno'                                  # куда уходит `run/` незаконченной прошлой попытки (рядом с `run/`, в `etazhi/`; занято — -2, -3…)


def _json(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def fon_vklyuchen(env=os.environ) -> bool:
    """Выключатель агента фоном: `TRIAL_AGENT_FON` = 1/on/true/yes. Пусто и всё прочее — выключено (по умолчанию ВЫКЛ)."""
    if PZ.vkl(env):                                             # повтор записи стенда: ответ агента уже лежит — второй агент фоном не нужен (и сброс его не унесёт)
        return False
    return str(env.get(FON_ENV) or '').strip().lower() in ('1', 'on', 'true', 'yes')


def fon_max(env=os.environ) -> int:
    """Сколько агентов фоном сразу: `TRIAL_AGENT_FON_MAX` (≥ 1), иначе FON_MAX_DEFAULT."""
    try:
        v = int(env.get(FON_MAX_ENV) or FON_MAX_DEFAULT)
    except ValueError:
        return FON_MAX_DEFAULT
    return v if v >= 1 else FON_MAX_DEFAULT


def fon_papka(ctx) -> Path:
    return Path(ctx.root) / FON_DIR


def fon_reestr(base) -> Path:
    """Реестр живых фоновых агентов на всю /try: `<runs-dir>/agent-fon/<job>.json` {pid, t0, wd} — по нему считается «≤ 2 сразу»."""
    return Path(base) / FON_DIR


def _fon_zhiv(pid, wd=None) -> bool:
    """Жив ли процесс `agent-fon` с этим pid (и этого задания, если указано `wd`): kill 0 + cmdline из /proc (повтор pid чужим процессом и зомби — не наш). Нет /proc — по kill 0."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    try:
        cmd = Path(f'/proc/{pid}/cmdline').read_bytes()
    except OSError:
        return True
    return b'agent-fon' in cmd and (wd is None or str(wd).encode() in cmd)


def fon_zhiv(ctx) -> bool:
    """Идёт ли у этого задания агент фоном: метка запуска есть, процесс жив."""
    st = _json(fon_papka(ctx) / FON_START)
    return isinstance(st, dict) and _fon_zhiv(st.get('pid'), ctx.wd)


def fon_zhivye(base, skip_job: str | None = None) -> int:
    """Сколько агентов фоном идёт сейчас на всю /try (по реестру `fon_reestr`; свой `skip_job` не считаем)."""
    n = 0
    try:
        files = sorted(fon_reestr(base).glob('*.json'))
    except OSError:
        return 0
    for f in files:
        st = _json(f)
        if isinstance(st, dict) and st.get('job') != skip_job and _fon_zhiv(st.get('pid'), st.get('wd')):
            n += 1
    return n


def spawn_agent_fon(ctx, a=None, env=os.environ, busy=None) -> bool:
    """Агент фоном: процесс `try_etazhi.py agent-fon` в конце фазы komnaty (после экрана Э2), своя сессия — воркер его не ждёт и не гасит вместе с заданием; вывод — `etazhi/agent-fon/job.log`.
    Запуск только при ВКЛ `TRIAL_AGENT_FON`, свободной очереди (`queue_busy` = None: сутки и пятичасовое окно, как у ворот воркера) и меньше `fon_max()` живых фоновых.
    Повтор фазы (метка есть) второго процесса не заводит. Нет счёта прогонов (`runs_base`) — не гоним. → запущен ли (или уже идёт)."""
    if not fon_vklyuchen(env):
        return False
    d = fon_papka(ctx)
    if (d / FON_START).exists():
        return True
    if not ctx.runs_base:
        log('агент фоном: нет папки счёта прогонов — без фона')
        return False
    why = (busy or queue_busy)(ctx.runs_base)
    if why:
        log(f'агент фоном: очередь занята — {why}; агент пойдёт в «строим»')
        return False
    n = fon_zhivye(ctx.runs_base, ctx.job_id)
    if n >= fon_max(env):
        log(f'агент фоном: уже идёт {n} из {fon_max(env)} — этому без фона')
        return False
    cmd = [sys.executable, str(Path(__file__).resolve()), 'agent-fon', '--workdir', str(ctx.wd), f'--job-id={ctx.job_id}', '--sheet', str(ctx.sheet),
           '--snap-dir', str(ctx.vdir), '--runs-dir', str(ctx.runs_base)] + ([] if ctx.slot else ['--no-slot'])
    try:
        d.mkdir(parents=True, exist_ok=True)
        with open(d / 'job.log', 'a', encoding='utf-8') as out:
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True, cwd=str(ctx.wd))
        st = {'t0': time.time(), 'pid': p.pid}
        _atomic(d / FON_START, json.dumps(st))
        fon_reestr(ctx.runs_base).mkdir(parents=True, exist_ok=True)
        _atomic(fon_reestr(ctx.runs_base) / (re.sub(r'[^A-Za-z0-9_-]', '', ctx.job_id)[:40] + '.json'), json.dumps(dict(st, job=ctx.job_id, wd=str(ctx.wd))))
        log(f'агент фоном: запущен (pid {p.pid}), в «строим» ответ возьмётся, если отпечаток входа сойдётся')
        return True
    except OSError as e:
        log(f'агент фоном: не запустился — {e}')
        return False


def fon_otpechatok(ctx) -> dict:
    """Отпечаток входа агента — всё, что определяет, что он прочитает: лист (`plans/<id>/plan.png`), объявление (`listing.json` без ключа приписки), квартира K из N (приписка;
    выкл — None), уровень размышления (`try_effort.resolve` — считается один раз на задание, повтор берёт `effort.json`), снимок кода (SHA256SUMS).
    Один счёт для фона (перед запуском агента) и для «строим» (перед выбором) — сходятся ровно тогда, когда вход одинаков. Словарь, не хеш: по расхождению видно, что именно."""
    import try_effort
    import try_pripiska
    d = ctx.plans / ctx.sid
    ctx.effort = try_effort.resolve(ctx)
    lt = (d / 'listing.json').read_text(encoding='utf-8')
    kn = try_pripiska.kn_klyuch(try_pripiska.dobavka(ctx.wd)) if try_pripiska.vklyucheno() else None
    sums = Path(ctx.vdir) / 'SHA256SUMS'
    return {'plan_png': sha_file(d / 'plan.png'), 'listing': hashlib.sha256((_listing_bez_kn(lt) or lt).encode('utf-8')).hexdigest(), 'kvartira_kn': kn,
            'effort': ctx.effort['effort'], 'snimok': sha_file(sums) if sums.is_file() else None}


def stop_group_pid(pid: int, grace_s: float = 15.0, sleep=time.sleep) -> None:
    """Остановить процесс фона по номеру группы (`start_new_session=True` → pgid = pid; вызывать только после `_fon_zhiv(pid, wd)`): SIGTERM → ждём ≤ grace_s (обработчик фона гасит
    и группу агента) → SIGKILL остатку группы. Чужие процессы не задевает (pkill/pgrep -f нельзя)."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass
        if sig == signal.SIGTERM:
            t_end = time.time() + grace_s
            while time.time() < t_end and _fon_zhiv(pid):
                sleep(0.2)


def _run_v_storonu(ctx, imya: str) -> Path | None:
    """Всё, что раннер агента написал в `run/`, — в `etazhi/<imya>` (занято — `<imya>-2`, -3…); кэш `FON_KEEP` остаётся на месте. Ничего не удаляет. → папка или None (переносить нечего)."""
    dest, n = Path(ctx.root) / imya, 1
    while dest.exists():
        n += 1
        dest = Path(ctx.root) / f'{imya}-{n}'
    if ctx.run.is_dir():
        for e in sorted(ctx.run.iterdir()):
            if e.name not in FON_KEEP:
                dest.mkdir(parents=True, exist_ok=True)
                os.replace(e, dest / e.name)
    ctx.run.mkdir(parents=True, exist_ok=True)
    return dest if dest.exists() else None


def otvet_gotov(opus: Path) -> bool:
    """Проход агента закончен — есть то, из чего `collect` собирает итог."""
    return (Path(opus) / 'plan-clean.json').exists() and (Path(opus) / 'guard.json').exists()


def nezakonchennyj_v_storonu(ctx) -> Path | None:
    """Перед агентом. Фаза «строим» повторяется в ТОЙ ЖЕ папке (таблица, правки человека, кэш читателей), а раннер снимка прогон с готовым `table.tsv` не перезаписывает и выходит
    отказом — тогда `collect` читает СТАРЫЕ `STOP`/`calls.jsonl` и снова отвечает «позже», без конца (T-20261203-15). Прошлый проход ответа не дал → всё его — в сторону, агент идёт
    с чистой `run/`. Ответ есть (сбой был позже) — не трогаем: второй раз не читаем."""
    if otvet_gotov(ctx.opus):
        return None
    staryj_runner_stop(ctx)                                     # осиротевший раннер (аренда потеряна 23.12) — до переноса, иначе допишет в новую `run/`
    dest = _run_v_storonu(ctx, RUN_BROSHENO)
    if dest:
        log(f'повтор: прошлая попытка ответа не дала — написанное в {dest.name}, агент идёт заново')
    return dest


def fon_otbrosit(ctx, why: str) -> None:
    """Сброс фона: погасить (если ещё идёт), всё написанное им в `run/` — в `run-fon-otbros/` (рядом, имя с номером, если занято; кэш `FON_KEEP` остаётся), запись причины
    `agent-fon/otbros.json`, вход возвращается к базовому виду (`prepare_plans(force)` + приписка) — дальше агент идёт как прежде."""
    d = fon_papka(ctx)
    st = _json(d / FON_START) or {}
    if _json(d / FON_ITOG) is None and _fon_zhiv(st.get('pid'), ctx.wd):
        stop_group_pid(st['pid'])
    dest = _run_v_storonu(ctx, FON_OTBROS)
    _atomic(d / FON_OTBROS_REC, json.dumps({'why': why, 'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'kuda': dest.name if dest else None}, ensure_ascii=False))
    prepare_plans(ctx, force=True)
    import try_pripiska
    try_pripiska.pripisat(ctx)
    log(f'агент фоном: сброшен ({why}); написанное — в {dest.name if dest else "(пусто)"}, агент идёт как прежде')


def fon_vzyat(ctx, env=os.environ, sleep=time.sleep, now=time.time, tick: float = 1.0) -> dict:
    """Фаза «строим», перед агентом: взять ответ фона или сбросить его. Метки `start.json` нет (фона не было: выкл, не запустился, «Всё равно попробовать», фаза `all`) — ничего не
    трогаем. Иначе ждём: отпечаток фона ≠ нынешний → сброс сразу; фон кончил с rc 0, ответ и проверки лежат, СТОП нет → берём; фон упал / rc ≠ 0 → сброс; ответа нет за срок
    `agent_srok_s()` от запуска фона → сброс (ответ лёг — ждём проверку до общего срока задания, как `wait_agent`). Сбой самого приёма — сброс. → {'vzyat': bool, 'why': str}."""
    d = fon_papka(ctx)
    st = _json(d / FON_START)
    if not isinstance(st, dict):
        return {'vzyat': False, 'why': 'net_fona'}
    t0, pid, srok = float(st.get('t0') or 0.0), st.get('pid'), agent_srok_s(env)
    answer = ctx.opus / 'answer.txt'
    w0 = now()                                                  # общий срок задания (`ctx.timeout_s`) — от начала ожидания в «строим», как у `wait_agent` от старта агента
    try:
        mine = fon_otpechatok(ctx)
        while True:
            itog, theirs = _json(d / FON_ITOG), _json(d / FON_OTPECHATOK)
            if isinstance(theirs, dict) and theirs != mine:
                why = 'otpechatok: ' + ', '.join(sorted(k for k in set(mine) | set(theirs) if mine.get(k) != theirs.get(k)))
                break
            if isinstance(itog, dict):
                if itog.get('rc') == 0 and isinstance(theirs, dict) and answer.exists() and not (ctx.run / 'STOP').exists():
                    for k, v in (itog.get('t') or {}).items():
                        if isinstance(v, (int, float)) and k in ('slot_wait', 'agent'):
                            ctx.shagi['fon_' + k] = float(v)
                    log(f'агент фоном: ответ взят (отпечаток сошёлся, фон прочитал за {ctx.shagi.get("fon_agent", "?")} с)')
                    return {'vzyat': True, 'why': 'otpechatok_soshelsya'}
                why = f'fon_ne_dal_otveta: rc={itog.get("rc")} {itog.get("kod") or ""}'.strip()
                break
            if not _fon_zhiv(pid, ctx.wd):
                if _json(d / FON_ITOG) is not None:
                    continue                                    # успел записать исход перед выходом — разберём на следующем круге
                why = 'fon_upal'
                break
            el = now() - t0
            if el >= srok and not answer.exists():
                why = f'srok: {srok:g} с от запуска фона, ответа нет'
                break
            if now() - w0 >= ctx.timeout_s:
                why = 'obshchij_srok_zadaniya'
                break
            sleep(tick)
    except Exception as e:  # noqa: BLE001 — приём служебный: любой сбой — фон сбрасываем, агент идёт как прежде
        why = f'sboj_priyoma: {type(e).__name__}: {e}'[:200]
    fon_otbrosit(ctx, why)
    return {'vzyat': False, 'why': why}


def _fon_sigterm(signum, frame):
    """SIGTERM процессу `agent-fon` (сброс из «строим»): гасим группу раннера агента (она отдельная — иначе остался бы `claude` и жёг подписку), выходим; исход запишет `finally`."""
    for p in list(_AGENTS_LIVE):
        with contextlib.suppress(Exception):
            stop_group(p, grace_s=5.0)
    raise SystemExit(143)


def run_agent_fon(a) -> int:
    """Тело процесса `agent-fon`: то же, что «строим» делает до `try_polnyj` — приписка, агент — на файлах той же папки; метка входа `otpechatok.json` —
    ПЕРЕД агентом, исход `itog.json` {rc, kod, t} — всегда (в том числе при SIGTERM). polnyj, правки, подтяжка, результат — не здесь, в «строим». Экрана и стадии задания не трогает."""
    wd = Path(a.workdir)
    d = wd / 'etazhi' / FON_DIR
    d.mkdir(parents=True, exist_ok=True)
    py = os.path.expanduser(os.environ.get('TRIAL_ETAZHI_PY') or READER_PY_DEFAULT)
    if not os.path.exists(py):
        py = sys.executable
    ctx = Ctx(wd, {'dir': a.snap_dir, 'name': Path(a.snap_dir).name}, a.job_id, Path(a.sheet), '', lambda _s: None, float(os.environ.get('TRIAL_ETAZHI_TIMEOUT_S') or 2400), py,
              slot=not a.no_slot, runs_base=Path(a.runs_dir) if a.runs_dir else None)
    rec: dict = {'rc': None, 'kod': None}
    with contextlib.suppress(ValueError):                      # не из главной нити (тест) — обработчик не ставим
        signal.signal(signal.SIGTERM, _fon_sigterm)
    try:
        import try_pripiska
        try_pripiska.pripisat(ctx)
        _atomic(d / FON_OTPECHATOK, json.dumps(fon_otpechatok(ctx), ensure_ascii=False))
        rec['rc'] = agent_step(ctx)
        if rec['rc']:
            rec['kod'] = 'runner_rc'
    except SystemExit:
        rec.update(rc=143, kod='sigterm')
        raise
    except EtazhiError as e:
        rec.update(rc=3, kod=e.code, detail=str(e.detail)[:200])
    except subprocess.TimeoutExpired:
        rec.update(rc=3, kod='timeout')
    except Exception as e:  # noqa: BLE001 — исход в файл: «строим» по нему решит, брать ли
        rec.update(rc=1, kod=type(e).__name__, detail=str(e)[:200])
    finally:
        rec['t'] = {k: v for k, v in ctx.t.items() if isinstance(v, (int, float)) and k != 'agent_t0'}
        _atomic(d / FON_ITOG, json.dumps(rec, ensure_ascii=False))
        log(f'агент фоном {a.job_id}: rc={rec["rc"]} {rec.get("kod") or ""} {json.dumps(rec["t"], ensure_ascii=False)}')
    return 0 if rec['rc'] == 0 else 1


def _table_verdict(run: Path) -> str | None:
    p = run / 'table.tsv'
    if not p.exists():
        return None
    rows = [ln for ln in open(p, encoding='utf-8') if ln.strip() and not ln.startswith('#')]
    if len(rows) < 2:
        return None
    r = next(csv.reader([rows[1]], delimiter='\t'))
    return r[1] if len(r) > 1 else None


def _agent_ne_gotov(ctx: Ctx) -> str:
    """Агент не прошёл проверку перед листом (контрольный вызов, программа): вызова нет, `calls.jsonl` пуст — причина только в выводе раннера последнего прохода
    (`runner.log`, дописывается; проход начинается строкой «СНИМОК КОДА»). → причина или ''."""
    try:
        s = (ctx.root / 'runner.log').read_text(encoding='utf-8', errors='replace')
    except OSError:
        return ''
    s = s[max(s.rfind('СНИМОК КОДА'), 0):]
    i = s.find('отказ: агент не готов')
    return s[i + len('отказ: '):].strip() if i >= 0 else ''


SHLYUZ_RX = re.compile(r'API Vercel.*(rate limit|HTTP 429)', re.I)                    # лимит самого шлюза (api_opus.vyzov: 429 → «rate limit»), а не подписки
DENGI_RX = re.compile(r'нет денег|HTTP 402|insufficient|out of credit', re.I)   # слова api_opus.vyzov: 402 → «нет денег на счёте (quota)»
DENGI_TREVOGA_S = 6 * 3600                                                      # повтор тревоги про деньги не чаще раза в 6 часов


def prichina_ozhidaniya(why: str) -> str:
    """Почему задание ждёт: dengi — на счёте API нет денег (ждать бесполезно, пока владелец не пополнит), podpiska — лимит или неделя подписки (пройдёт сам).
    Слово «quota» стоит в обоих текстах (по нему opus_agent откладывает задание), поэтому деньги проверяются первыми (Z120, слабое место 3)."""
    w = why or ''
    if '[api_no_money]' in w or DENGI_RX.search(w):
        return 'dengi'
    if '[api_off]' in w:                                                        # Z195-Э4: платное чтение выключено рубильником на сервере — ни деньги, ни лимит
        return 'api_off'
    if '[api_rate_limit]' in w or SHLYUZ_RX.search(w):                          # Z195-Э2: 429 шлюза — не лимит подписки (код ошибки, не слова: `read_errors`)
        return 'api_limit'
    return 'podpiska'


def trevoga_dengi(why: str, env=os.environ, now: float | None = None, run=None) -> str:
    """Нет денег на API: ОДНА строка в окно директора за 6 часов (метка-файл рядом с журналом тревог), чтобы не заливать окно, пока задания возвращаются в очередь.
    → '' — не слали (рано / выключено), иначе итог trevoga_direktoru ('ok' — вставлена, или причина сбоя)."""
    now = time.time() if now is None else now
    metka = trevoga_file(env).with_name('trevoga-dengi.metka')
    try:
        if now - float(metka.read_text(encoding='utf-8').strip()) < DENGI_TREVOGA_S:
            return ''
    except (OSError, ValueError):
        pass
    line = ('ТРЕВОГА /try: на счёте API Vercel нет денег (402) — задания ждут в очереди, подписка тут ни при чём; пополнить счёт может только владелец. Причина: '
            + uchetki_hvost(why))
    try:
        metka.parent.mkdir(parents=True, exist_ok=True)
        metka.write_text('%d' % now, encoding='utf-8')
        with open(trevoga_file(env), 'a', encoding='utf-8') as fh:
            fh.write('[%s UTC] %s\n' % (time.strftime('%Y-%m-%d %H:%M', time.gmtime(now)), line))
    except OSError:
        pass
    # run не задан — умолчание самой trevoga_direktoru (в тестах conftest подменяет его заглушкой: окно директора из теста не трогаем)
    return (trevoga_direktoru(line, env, shapka='[деньги API] ') if run is None else trevoga_direktoru(line, env, run, shapka='[деньги API] ')) or 'ok'


def uchetki_hvost(x: str) -> str:
    import uchetki
    return uchetki.hvost(x)


def _reason_of_refusal(ctx: Ctx) -> tuple[bool, str]:
    """Агент отказал / не отработал: (ждать ли — лимит подписки и неделя, причина). Читает STOP-файл и журнал вызовов `opus_agent`, а без вызова — вывод раннера.
    Длинная причина — началом и концом (`uchetki.hvost`): тип исключения стоит в конце. Ждать ли — по журналу вызовов, по тексту ДО traceback."""
    import uchetki
    stop = ctx.run / 'STOP'
    if stop.exists():
        return True, 'стоп агента: ' + uchetki.hvost(stop.read_text(encoding='utf-8', errors='replace').strip())
    try:
        rows = [json.loads(x) for x in open(ctx.run / 'vetka-a' / 'calls.jsonl', encoding='utf-8') if x.strip()]
    except (OSError, ValueError):
        rows = []
    err = str((rows[-1].get('error') or '') if rows else '')
    if not err and rows and rows[-1].get('dlinnee_potolka'):   # вызов «удался», а разбирать нечего: выход больше потолка, дошёл последний заход
        return False, 'ответ длиннее потолка %s токенов (выход %s): программа дописывала его заходами, целиком план не разобрался' % (rows[-1].get('potolok_vyhoda'), rows[-1].get('tokens_out'))
    slova = err.split('Traceback (most recent call last)')[0][:uchetki.GOLOVA_ZNAKOV]   # traceback — падение программы, не лимит (там свои слова: uchetki_limit.py)
    if re.search(r'лимит|неделя|limit|quota|пауза', slova, re.I):
        return True, uchetki.hvost(err)
    return False, uchetki.hvost(err or _agent_ne_gotov(ctx)) or 'агент не дал ответа'


def collect(ctx: Ctx) -> dict:
    """Что осталось на диске после цепочки → {'plan': plan-clean.json, 'guard': guard.json, 'overlay': overlay.json, 'fit': fit.json|None, 'verdict': ярлык}.
    Нет ответа/плана: лимит подписки и неделя → EtazhiError(waiting_capacity, повтор позже); в ответе 0 комнат → no_plan; прочее → pipeline_error."""
    d = ctx.opus
    pc, gj = d / 'plan-clean.json', d / 'guard.json'
    if not otvet_gotov(d):
        wait, why = _reason_of_refusal(ctx)
        if wait:
            prichina = prichina_ozhidaniya(why)
            if prichina == 'dengi':
                trevoga_dengi(why)
                raise EtazhiError('waiting_capacity', True, f'etazhi: нет денег на API — {why}', 1800)
            if prichina == 'api_off':                                            # Z195-Э4: рубильник платного чтения — ждём, пока директор не включит (сервер зажмёт повтор сроками online/queue)
                raise EtazhiError('waiting_capacity', True, f'etazhi: платное чтение выключено на сервере (рубильник) — {why}', 600)
            if prichina == 'api_limit':                                          # 429 шлюза Vercel — не лимит подписки (Z195-Э1): не путать причину, пройдёт сам, повтор скоро
                raise EtazhiError('waiting_capacity', True, f'etazhi: лимит шлюза API (429), подписка ни при чём — {why}', 300)
            import vyzyvalshchik
            raise EtazhiError('waiting_capacity', True, f'etazhi: лимит подписки — {why}', vyzyvalshchik.povtor_s())   # online ждёт минуту, queue — не дольше границ 23/24 ч; без режима задания — 1800 как было
        raise EtazhiError('pipeline_error', False, f'etazhi: ответ агента не разобран ({why})')
    g = json.loads(gj.read_text(encoding='utf-8'))
    plan = json.loads(pc.read_text(encoding='utf-8'))
    verdict = _table_verdict(ctx.run) or ''
    if not verdict:
        ish = str(g.get('исход') or '')
        verdict = 'отказ' if ish.startswith('отказ') else ('проверено' if ish.startswith('готово') else '?')
    if not any(lv.get('rooms') for lv in plan.get('levels') or []):
        raise EtazhiError('not_plan', False, f'etazhi: в ответе нет комнат ({str(g.get("исход") or "")[:120]})')   # пустой итог Opus = тот же отказ (T-try-ne-plan, страховка)
    ov = {}
    try:
        ov = json.loads((d / 'overlay.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass
    fit = None
    try:
        f = json.loads((d / 'overlay' / 'fit.json').read_text(encoding='utf-8'))
        if f.get('shift_px') and f.get('scale_px_per_unit_cm'):   # неудачная привязка — без этих полей (plan_to_result на ней падает): без рамки листа
            fit = d / 'overlay' / 'fit.json'
    except (OSError, ValueError, TypeError):
        pass
    return {'plan': pc, 'guard': g, 'overlay': ov, 'fit': fit, 'verdict': verdict}


def to_result(ctx: Ctx, col: dict, status: str) -> dict:
    """`plan_to_result.py` из СНИМКА (отдельным процессом, `-I`) → `result.json` (см) в `<root>/out`; привязка к листу — из наложения, если она удалась."""
    out = ctx.root / 'out'
    cmd = [sys.executable, '-I', str(ctx.vdir / 'plan_to_result.py'), '--plan', str(col['plan']), '--sheet', str(ctx.sheet), '--out', str(out), '--scale-status', status]
    if col['fit']:
        cmd += ['--fit', str(col['fit'])]
        fpf = Path(col['fit']).with_name('fit-poisk.json')     # найденное положение (шаг 1, поиск формы взят): страница рисует наложение по нему (T-20261202-6); нет файла — как раньше
        with contextlib.suppress(OSError):                      # переходник из снимка мог остаться старым (снимок собирают отдельно) — незнакомый ключ задание не роняет
            if fpf.is_file() and '--fit-poisk' in (ctx.vdir / 'plan_to_result.py').read_text(encoding='utf-8'):
                cmd += ['--fit-poisk', str(fpf)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    p = out / 'result.json'
    if r.returncode != 0 or not p.exists():
        raise EtazhiError('pipeline_error', False, f'etazhi: переходник plan_to_result: {(r.stdout + r.stderr)[-300:]}')
    return json.loads(p.read_text(encoding='utf-8'))


def gemini_potolok(ctx) -> str | None:
    """Высота потолка, как её напечатал лист, по таблице Gemini: `komnaty.json` → `vysota_potolka`, нет — ответ `labels6-try.json` → `ceiling_height_text`."""
    for p, key in ((Path(ctx.wd) / 'komnaty.json', 'vysota_potolka'), (labels6_dir(ctx) / ctx.sid / 'labels6-try.json', 'ceiling_height_text')):
        try:
            v = json.loads(p.read_text(encoding='utf-8')).get(key)
        except (OSError, ValueError, AttributeError):
            continue
        if v not in (None, ''):
            return str(v)
    return None


def okna_balkona_flag(col: dict) -> list:
    """Флаг итога `okna_balkona_kodom` — в плане для 3D есть окна балкона, дорисованные кодом (`etazhi/okna_balkona.py`, владелец 30.11): не с листа.
    План не прочитался — флага нет (итог не роняем)."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import okna_balkona as OB
        return [OB.SRC] if OB.chislo_dorisovannyh(json.loads(Path(col['plan']).read_text(encoding='utf-8'))) else []
    except Exception:  # noqa: BLE001
        return []


def ispravleno_kodom(col: dict) -> list:
    """Что код ИСПРАВИЛ в плане для 3D (T-20261130-dver-balkona; владелец TG 2732 «автоматом исправлять если косяк и на служебной писать») →
    `etazhi.ispravleno` итога: [{'chto': 'dver_balkona', 'storona': right|left|middle, 'komnata': имя}] по дверям `src: dver_balkona_kodom` (`etazhi/dver_balkona.py`).
    План не прочитался / правок нет — [] (итог не роняем)."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import dver_balkona as DB
        return [dict(chto='dver_balkona', **d) for d in DB.dobavlennye(json.loads(Path(col['plan']).read_text(encoding='utf-8')))]
    except Exception:  # noqa: BLE001
        return []


def celostnost_plana(col: dict) -> list:
    """Целостность плана перед 3D (T-20261130-celostnost-plana, совет 132) → `etazhi.celostnost` итога: [{'kod', 'n', 'komnaty'?, 'steny'?}] — наезд комнат, самопересечение,
    проём за стеной / дверь в пустоту / налезающие проёмы, наружный контур не замкнут (`etazhi/celostnost.py`, пороги и выключатель — `etazhi/rules/celostnost.json`).
    Служебная строка страницы проверки: НЕ флаг, НЕ сторож, НЕ вердикт; план не меняет. Лист «не легло» (`overlay_status`) — дверь в пустоту одной строкой без комнат.
    Выключено / план не прочитался / всё в порядке — [] (итог не роняем)."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import celostnost as CEL
        return CEL.dlya_itoga(col['plan'], col.get('overlay'))
    except Exception:  # noqa: BLE001
        return []


def ulichnye_po_chitatelyu(plan: dict, l5: dict | None) -> set:
    """id комнат плана, которые читатель листа (подписи labels5: тип или имя — балкон/лоджия/терраса, `komnaty_tablica.ulica`) назвал уличными, хотя в плане
    этого нет (Opus дал имя «5.53 м²», без `use` и `ceiling:false`). Связка — по напечатанной площади: площадь подписи = `room.area` ответа (±0,015 м²),
    ровно одна такая комната плана и ни одной подписи другого вида с той же площадью (неоднозначно — не берём). Нет подписей / сбой — пусто."""
    out: set = set()
    try:
        ul = _ulica_fn()
        labs = [r for r in (l5 or {}).get('rooms') or [] if isinstance(r, dict) and isinstance(r.get('area_m2'), (int, float))]
        k2 = {'m': 1.0, 'cm': 1e-4, 'mm': 1e-6}.get(plan.get('units') or 'm', 1.0)
        rooms = [r for lv in plan.get('levels') or [] for r in lv.get('rooms') or [] if isinstance(r.get('area'), (int, float))]
        for lb in labs:
            if not ul(lb):
                continue
            a = float(lb['area_m2'])
            if any(abs(float(o['area_m2']) - a) <= 0.015 and not ul(o) for o in labs):
                continue
            hit = [r for r in rooms if abs(float(r['area']) * k2 - a) <= 0.015]
            if len(hit) == 1 and hit[0].get('id'):
                out.add(hit[0]['id'])
    except Exception:  # noqa: BLE001 — подписи не разобрались: правило работает по плану, как без них
        return set()
    return out


KOMNATY_FAJL = 'komnaty.json'


def _stroki_tablicy(wd, l5: dict | None) -> list:
    """Строки таблицы комнат для связи с планом: `<задание>/komnaty.json` (то, что видел человек на Э2) → иначе та же таблица по чтению листа. Каждая —
    {'nomer', 'a' (площадь строки, м²), 'b' (приведённая или None), 'ulica', 'bez_podpisi', 'tip', 'koef', 'dve'}; пара площадей `dve` всегда по чтению листа (`KT.dve_stroki`)."""
    import komnaty_tablica as KT
    rooms = KT._komnaty(l5)
    ul = _ulica_fn()
    out = []
    try:
        tab = json.loads((Path(wd) / KOMNATY_FAJL).read_text(encoding='utf-8'))
        rows = tab.get('stroki') if isinstance(tab, dict) else None
    except (OSError, ValueError):
        rows = None
    if rows:
        for s in rows:
            if not isinstance(s, dict):
                continue
            a = ((s.get('ploshchad') or {}).get('znach')) if isinstance(s.get('ploshchad'), dict) else None
            out.append({'nomer': s.get('nomer'), 'a': float(a) if isinstance(a, (int, float)) and not isinstance(a, bool) else None, 'ulica': bool(s.get('ulica')),
                        'bez_podpisi': not s.get('imya_na_liste') and not s.get('imya_iz_slov') and not s.get('iz_teksta'), 'tip': s.get('tip'),
                        'koef': s.get('koef'), 'b': s.get('privedennaya')})
    else:
        for i, r in enumerate(rooms):
            dv = KT.dve_stroki(r) if not KT._imya(r) else None
            a = KT.chislo(dv['A_tekst'] if dv else r.get('area_text'))
            a = a['znach'] if a else (float(r['area_m2']) if isinstance(r.get('area_m2'), (int, float)) else None)
            out.append({'nomer': i, 'a': a, 'ulica': bool(ul(r)) or dv is not None, 'bez_podpisi': not KT._imya(r), 'tip': r.get('type'),
                        'koef': dv['koef'] if dv else None, 'b': dv['B'] if dv else None})
    cand = list(rooms)                                  # читатели таблицы (labels6-try лежит в папке задания) и листа (labels5) порядок комнат держат РАЗНЫЙ — ищем по площади и виду
    try:
        l6 = json.loads((Path(wd) / 'labels6-try.json').read_text(encoding='utf-8'))
        cand += KT._komnaty(l6) if isinstance(l6, dict) else []
    except (OSError, ValueError):
        pass
    pary = [(dv, bool(KT._imya(r))) for r, dv in ((r, KT.dve_stroki(r)) for r in cand) if dv]
    for s in out:                                       # пара площадей — по чтению листа, когда в таблице её нет (строка таблицы старше правила)
        if s.get('koef') is None and s['a'] is not None:
            # строка с именем и так уличная (вид/имя читателя: «Терраса 6.63/22.09» — комната плана 22,09, строка 6,63): пара даёт ВТОРОЕ число для связи; без имени — ещё и признак улицы
            hit = [(dv, nm) for dv, nm in pary if (abs(dv['A'] - s['a']) <= 0.015 or abs(dv['B'] - s['a']) <= 0.015) and ((not nm and s['bez_podpisi']) or s['ulica'])]
            if len({(dv['A'], dv['B']) for dv, _ in hit}) == 1:
                dv = hit[0][0]
                s.update(koef=dv['koef'], b=(dv['B'] if abs(dv['A'] - s['a']) <= 0.015 else dv['A']), ulica=True)
        if s.get('koef') is not None:
            s['dve'] = '%s/%s' % (_m2(float(s['a'])) if s['a'] is not None else '?', _m2(float(s['b'])) if s.get('b') is not None else '?')
    return out


def stroki_po_chitatelyu(plan: dict, l5: dict | None, wd=None) -> dict:
    """Строки таблицы читателя ↔ комнаты плана (совет 123 § 3 п.2): {id комнаты: {'ulica', 'imya' («Лоджия»/«Балкон» по коэффициенту или виду), 'koef', 'dve', 'bez_podpisi', 'tip'}}.
    Связка — по напечатанной площади: площадь строки (большее число) или приведённая = `room.area` ответа (±0,015 м²), ровно одна такая комната плана и ни одной ДРУГОЙ строки с той же
    площадью (неоднозначно — не берём; две строки на одну комнату — обе снимаем). Одно определение уличной строки: `komnaty_tablica.ulica` (вид/имя читателя) ИЛИ две площади в полосе без имени
    на листе (`ulica_po_privedennoj`). Выключатели `etazhi/rules/imena.json`: `ulica_po_privedennoj` выкл — пометка `use` не ставится (окна — прежним путём `ulichnye_po_chitatelyu`);
    `bez_podpisi_po_pravilam` выкл — имена без подписи не трогаем. Оба выкл / нет подписей / сбой — {} (план как до правила)."""
    try:
        import komnaty_tablica as KT
        ulpr, bez = bool(KT.ulica_po_privedennoj()), KT.bez_podpisi_po_pravilam()
        if not (ulpr or bez):
            return {}
        rows = [s for s in _stroki_tablicy(wd or '.', l5) if s['a'] is not None]
        k2 = {'m': 1.0, 'cm': 1e-4, 'mm': 1e-6}.get(plan.get('units') or 'm', 1.0)
        rooms = [r for lv in plan.get('levels') or [] for r in lv.get('rooms') or [] if isinstance(r.get('area'), (int, float)) and r.get('id')]
        take: dict = {}
        for s in rows:
            if not ((s['ulica'] and ulpr) or (s['bez_podpisi'] and bez)):
                continue
            for a in [s['a']] + ([float(s['b'])] if s.get('b') is not None and s['ulica'] else []):
                if any(o is not s and o['a'] is not None and abs(o['a'] - a) <= 0.015 and o['ulica'] != s['ulica'] for o in rows):
                    continue                                                       # подпись другого вида с той же площадью — не берём
                hit = [r for r in rooms if abs(float(r['area']) * k2 - a) <= 0.015]
                if len(hit) == 1:
                    take.setdefault(hit[0]['id'], []).append(s)
                    break
        out = {}
        for rid, ss in take.items():
            if len(ss) != 1:
                continue                                                           # две строки на одну комнату — неоднозначно
            s = ss[0]
            uly = bool(s['ulica'] and ulpr)
            imya = (KT.imya_ulicy({'koef': float(s['koef'])}) if s.get('koef') is not None
                    else ((_nn_vid(s.get('tip')) or 'Балкон') if uly else None))
            out[rid] = {'ulica': uly, 'imya': imya, 'koef': s.get('koef'), 'dve': s.get('dve'), 'bez_podpisi': bool(s['bez_podpisi'] and bez), 'tip': s.get('tip')}
        return out
    except Exception:  # noqa: BLE001 — подписи не разобрались: правило работает по плану, как без них
        return {}


def stroki_ulicy_bez_ploshchadi(plan: dict, col: dict, ctx, zanyaty=()) -> dict:
    """Лоджия/балкон/терраса, у строки таблицы которой НЕТ площади (T-20261203-14m, владелец TG 4514): комната по номеру подписи (ответ агента `plan.json`) и/или по
    точке подписи (`nomera.sverit`, та же привязка, что имена итога) → {id комнаты: строка для `plan_pravila.pometit_ulicu`}. Выключатель
    `imena.json → ulica_bez_ploshchadi`; нет таблицы, номеров или такой строки, сбой — {} (как было)."""
    try:
        import komnaty_tablica as KT
        if not KT.ulica_bez_ploshchadi():
            return {}
        kp = Path(ctx.wd) / KOMNATY_FAJL
        if not kp.exists():
            return {}
        kom = json.loads(kp.read_text(encoding='utf-8'))
        stroki = [s for s in kom.get('stroki') or [] if isinstance(s, dict) and s.get('ulica') and (s.get('ploshchad') or {}).get('znach') is None]
        nom = (kom.get('nomera') or {}).get('nomera') or []
        if not (stroki and nom):
            return {}
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import nomera as NM
        import plan_pravila as PP
        import podgonka as PODG
        try:
            otvet = json.loads(Path(col['plan']).with_name('plan.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            otvet = {}
        po_tochke = {}
        try:
            sheet = getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png'
            fit = json.loads(Path(col['fit']).read_text(encoding='utf-8')) if col.get('fit') else None
            fit = PODG.proverit(fit, plan, sheet, kom)          # без ключа памяти: прежние читатели fit считают своё, как раньше
            nsv = NM.sverit(kom['nomera'], kom, plan, fit=fit, sheet_px=_sheet_px(ctx, fit), sheet=sheet if Path(sheet).exists() else None)
            rooms = (plan.get('levels') or [{}])[0].get('rooms') or []
            for vid in ('komnaty', 'slitye', 'zony'):
                for j, v in (nsv.get(vid) or {}).items():
                    for s in ([v['stroka']] if vid == 'komnaty' else v['stroki']):
                        po_tochke[s] = (rooms[int(j)].get('id'), vid == 'komnaty')
        except Exception as e:  # noqa: BLE001 — точки не сверились: остаётся номер
            log(f'улица без площади: точки подписей не сверены ({type(e).__name__}: {e}) — только по номеру')
        return PP.svyazat_ulicu_bez_ploshchadi(otvet, stroki, nom, po_tochke, NM.metka_lista, zanyaty)
    except Exception as e:  # noqa: BLE001 — правило не роняет задание
        log(f'улица без площади: сбой {type(e).__name__}: {e} — как было')
        return {}


def _nn_vid(tip) -> str:
    """Имя по виду читателя (`neutral_names.imya_po_vidu`) — через загрузчик `komnaty_tablica`; нет shapely — ''."""
    import komnaty_tablica as KT
    nn = KT._nn()
    return nn.imya_po_vidu(tip) if nn else ''


def imena_opus_zadaniya(plan_path) -> dict:
    """{id комнаты: имя} из ответа агента (`plan.json` рядом с plan-clean): имена из списка v3, их сайт не меняет (T-20261208-04). Выключено, нет файла, нет shapely — {}."""
    try:
        import komnaty_tablica as KT
        nn = KT._nn()
        return nn.imena_opus(json.loads(Path(plan_path).with_name('plan.json').read_text(encoding='utf-8'))) if nn else {}
    except Exception as e:  # noqa: BLE001 — имена не роняют задание
        if not isinstance(e, FileNotFoundError):
            log(f'имена из списка v3: сбой {type(e).__name__}: {e} — имена как раньше')
        return {}


def plan_po_pravilam(ctx, col: dict, l5: dict | None = None) -> float | None:
    """Правила владельца к плану агента ДО переходника (T-v98-kod-a, TG 2288/2310; `etazhi/plan_pravila.py`): одноуровневый план без слов
    «двухуровневая» — без лестниц и лишних уровней; высота потолка: слова человека / объявление → `level.height` Opus → Gemini, с листа — в пределах.
    План для 3D (`opus/plan-clean.json`: его же берут переходник и воркер для кнопки 3D) переписывается, только если изменился;
    прежний — рядом `plan-clean.do-pravil.json`. Ответ агента `plan.json` не трогаем. → высота, м (для `ceilingCm`), или None.
    Повторный проход build в той же папке (сбой, аренда; совет 104 § 3): plan-clean.json уже переписан правилами и правками человека —
    начинаем с ответа агента: `do-pravil`, если есть; нет — `do-ruki` (правила тогда ничего не меняли, это ответ агента); результат пишем заново.
    Сбой правил — строка в журнал и прежний путь (высота из слов / объявления, план — ответ агента)."""
    import listing
    h_txt = listing.ceiling_height(tekst_dlya_chisla(ctx, listing.ceiling_height))
    pc = Path(col['plan'])
    src = next((p for p in (pc.with_name('plan-clean.do-pravil.json'), pc.with_name('plan-clean.do-ruki.json')) if p.exists()), pc)
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))               # в конец: модули tools/floorplan не заслоняет
        import plan_pravila as PP
        raw = src.read_text(encoding='utf-8')
        plan = json.loads(raw)
        if src != pc:
            log(f'правила плана: повторный проход — начинаю с {src.name}')
        tekst = '\n'.join(x for x in (slova_cheloveka(ctx), getattr(ctx, 'sajt_text', '') or '', getattr(ctx, 'obyavlenie', '') or '') if x)
        stroki = stroki_po_chitatelyu(plan, l5, ctx.wd)         # совет 123: уличная и безымянная комната по таблице читателя (две площади, вид); выкл/нет — {}
        for rid, v in stroki_ulicy_bez_ploshchadi(plan, col, ctx, zanyaty={k for k in stroki}).items():   # лоджия без площади — по номеру/точке подписи
            stroki[rid] = v
        plan2, h, _src, notes = PP.primenit(plan, tekst, h_txt, gemini_potolok(ctx), podpisi=gemini_podpisi(ctx),   # слова о двух уровнях на листе
                                            ulichnye=({k for k, v in stroki.items() if v['ulica']} | ulichnye_po_chitatelyu(plan, l5)) if stroki else ulichnye_po_chitatelyu(plan, l5),
                                            stroki=stroki or None,     # балкон по подписям листа — окна правила 4; пометка use и имена без подписи — по строкам
                                            imena_opus=imena_opus_zadaniya(pc))
        for n in notes:
            log(f'правила плана: {n}')
        if plan2 is not plan:
            bak = pc.with_name('plan-clean.do-pravil.json')
            if not bak.exists():
                _atomic(bak, raw)
            _atomic(pc, json.dumps(plan2, ensure_ascii=False))
        elif src != pc:
            _atomic(pc, raw)                                    # повтор, правила без изменений: план для 3D — снова ответ агента
        return h
    except Exception as e:  # noqa: BLE001 — правила не роняют задание
        log(f'правила плана: сбой {type(e).__name__}: {e} — план как есть, высота из слов/объявления')
        return h_txt


def _sheet_px(ctx, fit: dict | None):
    """(W, H) листа в пикселях: из fit.json наложения, иначе по самому листу; не прочитать — None (сверка С5 считает лист квадратным)."""
    if isinstance(fit, dict) and isinstance(fit.get('sheet_px'), (list, tuple)) and len(fit['sheet_px']) == 2:
        return tuple(float(v) for v in fit['sheet_px'])
    try:
        from PIL import Image
        with Image.open(ctx.sheet) as im:
            return float(im.size[0]), float(im.size[1])
    except Exception:  # noqa: BLE001 — нет листа / не картинка: сверка идёт без размера
        return None


def plan_po_rukam(ctx, col: dict) -> dict | None:
    """Цифры человека из таблицы комнат → в план для 3D КОДОМ, после правил и до переходника (T-plan-ruki, TG 2364, ответ советника 99;
    `etazhi/plan_ruki.py`: шаг А — общий множитель, шаг Б — сдвиг одной внутренней стены, проверка с откатом). Затем сверка С5 таблицы
    с планом ПОСЛЕ правок (`try_sverka`, совет 100) → `opus/sverka.json`. Нет `komnaty.json` (фаза без таблицы) — None, всё как прежде.
    Правки уложены — `opus/plan-clean.json` переписан (прежний — `plan-clean.do-ruki.json`), fit — `overlay/fit-ruki.json`; `opus/plan-ruki.json`
    пишется всегда (без правок — побайтно `plan-clean.json`). → {'zh': журнал, 'do': план до правок|None, 'fit': fit после|None,
    'ruki': {j: пометка}, 'sverka': {j: пометка}}. Сбой — строка в журнал и None (план как есть)."""
    kp = Path(ctx.wd) / 'komnaty.json'
    if not kp.exists():
        return None
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import plan_ruki as PRK
        import podgonka as PODG
        kom = json.loads(kp.read_text(encoding='utf-8'))
        pc = Path(col['plan'])
        bak = pc.with_name('plan-clean.do-ruki.json')
        # повторный проход build (совет 104 § 3): план ДО правок человека — его копия `do-ruki`, а не plan-clean.json (там правки уже лежат);
        # копию не перезаписываем. Шаг А берёт исходный fit.json к плану до правок — как в первый раз.
        raw = (bak if bak.exists() else pc).read_text(encoding='utf-8')
        plan = json.loads(raw)
        fit_json = json.loads(Path(col['fit']).read_text(encoding='utf-8')) if col.get('fit') else None
        fit = PODG.proverit(fit_json, plan, getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png', kom, kljuch=str(col['fit']) if col.get('fit') else None)   # вырожденная подгонка (совет 117 § 1)
        pochinena = PRK.baza_pravok(fit_json, fit)          # починена в памяти (не то положение, что в fit.json) — в журнал, иначе сверка fit-ruki ждёт fit.json / k (T-20261207-01)
        l6 = None
        with contextlib.suppress(OSError, ValueError):
            l6 = json.loads((labels6_dir(ctx) / ctx.sid / 'labels6-try.json').read_text(encoding='utf-8'))
        sp = _sheet_px(ctx, fit)
        plan2, fit2, zh = PRK.primenit(plan, kom, l6, fit, sheet_px=sp)
        out = {'zh': zh, 'do': None, 'fit': col.get('fit'), 'ruki': {}, 'sverka': {}}
        if plan2 is plan:
            _atomic(pc.with_name('plan-ruki.json'), raw)
            if pc.read_text(encoding='utf-8') != raw:
                _atomic(pc, raw)                            # повтор, правки больше не ложатся: план для 3D — до правок
        else:
            txt = json.dumps(plan2, ensure_ascii=False)
            if not bak.exists():
                _atomic(bak, raw)
            _atomic(pc.with_name('plan-ruki.json'), txt)
            _atomic(pc, txt)                                # кнопка 3D и переходник берут plan-clean.json
            out['do'] = bak
        if col.get('fit'):
            fr = Path(col['fit']).with_name('fit-ruki.json')
            kak_est = fit2 is fit and not pochinena         # починенную привязку пишем и без шага А: копия fit.json вернула бы вырожденную
            _atomic(fr, Path(col['fit']).read_text(encoding='utf-8') if kak_est else json.dumps(fit2, ensure_ascii=False, indent=1) + '\n')
            out['fit'] = fr
            if pochinena:
                zh[PRK.FIT_BAZA] = pochinena
        out['ruki'] = {int(j): v for j, v in (zh.get('komnaty') or {}).items()}
        import komnaty_tablica as KT                        # правка без комнаты плана — строкой с именем, как на Э2 (номер рядом, T-nomera-komnat)
        nom = {n.get('stroka'): n for n in ((kom.get('nomera') or {}).get('nomera') or []) if isinstance(n, dict)}
        rows = {r.get('nomer'): r for r in kom.get('stroki') or [] if isinstance(r, dict)}
        out['bez_komnaty'] = [{'name': KT.imya_s_nomerom(rows.get(b['stroka']) or {'nazvanie': b.get('nazvanie')}, nom.get(b['stroka'])),
                               'tekst': b['tekst'], 'tekst_en': b.get('tekst_en')} for b in zh.get('bez_komnaty') or []]
        sv, marks = PRK.sverka_komnat(kom, plan2, fit2, zh, sheet_px=sp)
        _atomic(pc.with_name('sverka.json'), json.dumps(sv, ensure_ascii=False, indent=1) + '\n')
        out['sverka'] = marks
        st = [p['status'] for p in zh['pravki']]
        ctx.t['ruki'] = {'pravok': len(st), 'primeneno': st.count('primeneno'), 'ne_ulozhilos': st.count('ne_ulozhilos'), 'k': zh['k'],
                         'sverka_pometok': len(sv.get('pometki') or [])}
        log(f'правки человека в план: {json.dumps(ctx.t["ruki"], ensure_ascii=False)}')
        return out
    except Exception as e:  # noqa: BLE001 — правки человека не роняют задание
        log(f'правки человека в план: сбой {type(e).__name__}: {e} — план как есть')
        return None


NEJTRALNOE_IMYA = re.compile(r'^(?:комната|помещение)(?:\s+[\d.,]+[a-zа-я]?)*$', re.I)   # «Комната», «Помещение 3», «Комната 2 2» — без вида


SKLEYKA_PLOSHCHAD_DOLYA, SKLEYKA_PLOSHCHAD_M2 = 0.03, 0.05   # остаток склейки → комната без подписи: площадь строки = площадь комнаты (подпись площади, `areaM2`) ± max(3 %, 0,05 м²)


def _skleyka_vybor(panel: dict, rows: dict, nom: dict, nsv: dict) -> dict:
    """Склейка «A + B» (две подписи в одной комнате плана Opus, зона открытого пространства не доказана — `nsv['slitye']`) — не «две комнаты в одной», а ошибка привязки
    (отметка владельца 9000005, XXd6: прихожая 13,0 и подписи 5 и 7). Комната получает ОДНУ строку таблицы — чья площадь ближе к её `areaM2` (при равенстве — меньший номер строки);
    остальные строки склейки — комнатам плана БЕЗ подписи с той же площадью (1,5 м² — «Помещение 5»), если такая одна. Зоны открытого пространства (`nsv['zony']`) не трогаем:
    там « + » доказан (нет стены между точками, площадь сходится). → {j: {'metka', 'stroka'}} — как `nsv['komnaty']`."""
    area = {}
    for r in panel.get('rooms') or []:
        m = re.fullmatch(r'p0-r(\d+)', str(r.get('id') or ''))
        if m and isinstance(r.get('areaM2'), (int, float)) and not isinstance(r.get('areaM2'), bool):
            area[m.group(1)] = float(r['areaM2'])

    def pl(s):
        v = ((rows.get(s) or {}).get('ploshchad') or {}).get('znach')
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    vybor, ostatok = {}, []
    for j, sl in sorted((nsv.get('slitye') or {}).items()):
        ss = sorted(s for s in sl.get('stroki') or [] if s in rows and s in nom)
        if len(ss) < 2 or j in (nsv.get('komnaty') or {}):
            continue
        a = area.get(j)
        luchshaya = min(ss, key=lambda s: (abs(pl(s) - a) if a is not None and pl(s) is not None else float('inf'), s))
        vybor[j] = {'metka': nom[luchshaya].get('metka'), 'stroka': luchshaya}
        ostatok += [s for s in ss if s != luchshaya]
    zanyaty_j = set(nsv.get('komnaty') or {}) | set(nsv.get('slitye') or {}) | set(nsv.get('zony') or {}) | set(nsv.get('novye') or {})
    svobodnye = [j for j in sorted(area) if j not in zanyaty_j and j not in vybor]

    def podhodit(s, j):
        return pl(s) is not None and abs(pl(s) - area[j]) <= max(SKLEYKA_PLOSHCHAD_M2, SKLEYKA_PLOSHCHAD_DOLYA * area[j])
    for s in ostatok:
        komnaty = [j for j in svobodnye if podhodit(s, j)]
        if len(komnaty) == 1 and sum(1 for x in ostatok if podhodit(x, komnaty[0])) == 1:    # пара «строка ↔ комната» однозначна в обе стороны — иначе не угадываем
            vybor[komnaty[0]] = {'metka': nom[s].get('metka'), 'stroka': s}
            svobodnye.remove(komnaty[0])
    return vybor


def imena_po_nomeram(res: dict, kom: dict | None, nsv: dict | None, derzhat=(), kak_u_opus=()) -> list:
    """Имена комнат итога. Выключатель `etazhi/rules/imena.json → imya_iz_tablicy` ВЫКЛ (TG 4528 «имена решает нейросеть»): имя — как написала нейросеть,
    код только убирает номера (`KT.bez_nomera`, TG 2334); ни имени строки таблицы, ни « + », ни «Помещение N». Всё ниже про строку таблицы — при ВКЛ.
    Имена из номеров (совет 96 ❓2; директор router 30.11): комната плана, в которую легла ровно одна точка подписи
    (`nomera.sverit` → `komnaty`), получает имя строки таблицы с её номером — как на Э2 (`KT.imya_s_nomerom`: «Кухня 1», «Комната 2»).
    Имя таблицы нейтральное («Комната/Помещение N»), а у комнаты итога имя по правилу (Прихожая, Коридор, Спальня — `neutral_names`, кровать
    на листе) — имя по правилу с тем же номером («Прихожая 5»). Две и больше точек в одной комнате (Opus слил): зона открытого пространства (`zony`, стены между точками нет, площадь сходится) —
    имена строк через « + »; иначе (`slitye`, отметка владельца 9000005) — ОДНА строка с площадью ближе к `areaM2` комнаты (`_skleyka_vybor`), остаток — комнате без подписи с той же
    площадью; имя итога из голого числа («1.5», «2.7») — не имя: нейтральное «Помещение N». Выключатель `etazhi/rules/imena.json → skleyka_po_ploshchadi` (выкл — как было).
    Комната без точки с нейтральным именем — нейтральное слово со свободным номером сверки (`novye`): номер не совпадёт с чужим номером листа;
    малая (без `novye`) с нейтральным именем, чьё число занято номером листа, — следующий свободный номер (иначе две «Комнаты 3»); только если
    сверена хоть одна комната: без привязки номера листа ни с чем не связаны — имена как были. Меняет `res` на месте (уровень 0, `p0-r{j}`) → [(id, было, стало)].
    derzhat — индексы j комнат, названных по уличной строке без площади («Лоджия», `plan_pravila.pometit_ulicu` → `imya_ulicy`): именем строки таблицы не
    переименовываем; в нумерации одноимённых они участвуют («Лоджия 1», «Лоджия 2»).
    kak_u_opus — индексы j комнат с именем из списка v3, как написал Opus (T-20261208-04): ни именем строки, ни номером одноимённых не меняем; их повторы — не повод к откату."""
    import komnaty_tablica as KT
    if not isinstance(nsv, dict) or not isinstance(kom, dict) or not (nsv.get('komnaty') or nsv.get('zony')):
        return []                                            # ни одна комната не сверена — номера листа ни с чем не связаны: имена как были
    bez = KT.imena_bez_nomera()                              # TG 2334: слово вида без номера листа; выкл — побайтно прежние имена
    rows = {r.get('nomer'): r for r in kom.get('stroki') or [] if isinstance(r, dict)}
    nom = {n.get('stroka'): n for n in ((kom.get('nomera') or {}).get('nomera') or []) if isinstance(n, dict)}

    def imya(s):
        return KT.imya_s_nomerom(rows.get(s) or {}, nom.get(s))
    zanyaty = {str(n.get('metka')) for n in nom.values() if n.get('metka')} | {str(v) for v in (nsv.get('novye') or {}).values()}

    def svobodnyj():
        i = 1
        while str(i) in zanyaty:
            i += 1
        zanyaty.add(str(i))
        return str(i)
    opus = {f'p0-r{j}' for j in kak_u_opus}
    got = []
    tab = KT.imya_iz_tablicy()                               # TG 4528: выкл — имя нейросети, строка таблицы его не заменяет
    skl = tab and KT.skleyka_po_ploshchadi()                 # отметка 9000005: склейка «A + B» и голые числа; выкл — побайтно как было
    for p in (res.get('panels') or [])[:1]:
        vybor = _skleyka_vybor(p, rows, nom, nsv) if skl else {}
        for r in p.get('rooms') or []:
            m = re.fullmatch(r'p0-r(\d+)', str(r.get('id') or ''))
            if not tab or not m or m.group(1) in derzhat or m.group(1) in kak_u_opus:
                continue
            j, bylo = m.group(1), str(r.get('name') or '')
            be = 'Помещение' if skl and bylo.strip() and not re.search(r'[A-Za-zА-Яа-яЁё]', bylo) else bylo      # «1.5», «2.7» — Opus переписал площадь: не имя, нейтральное слово
            k, nv = (nsv.get('komnaty') or {}).get(j) or vybor.get(j), (nsv.get('novye') or {}).get(j)
            sl = None if vybor.get(j) else ((nsv.get('slitye') or {}).get(j) or (nsv.get('zony') or {}).get(j))   # зона открытого пространства — через « + »; слитые Opus — одна строка (vybor)
            stalo = None
            if k and k.get('stroka') in rows:
                stalo = imya(k['stroka'])
                nz = ' '.join(str(rows[k['stroka']].get('nazvanie') or '').split())
                bez_vida = NEJTRALNOE_IMYA.match(nz) or not re.search(r'[A-Za-zА-Яа-яЁё]', nz)       # «Комната 2» или лист без надписей: «2», пусто
                if bez_vida and be.strip() and not NEJTRALNOE_IMYA.match(be.strip()):
                    slovo = re.sub(r'[\s.#№]*\d+$', '', be.strip())
                    stalo = slovo if bez else f"{slovo} {k['metka']}"                                       # имя по правилу выше нейтрального, номер — листа (выкл правила — как раньше)
                elif bez_vida and not NEJTRALNOE_IMYA.match(nz):                                            # голый номер — слово итога или «Помещение»
                    slovo = (be.split() or ['Помещение'])[0]
                    stalo = slovo if bez and not NEJTRALNOE_IMYA.match(slovo) else f"{slovo} {k['metka']}"
                elif bez and NEJTRALNOE_IMYA.match(nz) and NEJTRALNOE_IMYA.match(be.strip()):             # оба нейтральные (tyumen HoZDNqT5: «Комната 1» итога, строка листа без названия — «Помещение 2»):
                    stalo = f"{be.split()[0]} {k['metka']}"                                                  # слово — из итога (правило имён по окну), номер — листа
            elif sl and all(s in rows for s in sl.get('stroki') or []):
                stalo = ' + '.join(imya(s) for s in sl['stroki'])
            elif nv and NEJTRALNOE_IMYA.match(be.strip() or 'Помещение'):
                stalo = f"{(be.strip() or 'Помещение').split()[0]} {nv}"
            elif nsv.get('komnaty') and NEJTRALNOE_IMYA.match(be.strip()) and len(be.split()) == 2 and be.split()[1] in zanyaty:
                stalo = f'{be.split()[0]} {svobodnyj()}'
            elif be != bylo and nsv.get('komnaty'):                                                  # голое число без строки таблицы — нейтральное слово со свободным номером
                stalo = f'{be} {svobodnyj()}'
            stalo = stalo[:1].upper() + stalo[1:] if stalo else stalo                               # «кухня 1» таблицы → «Кухня 1»
            if stalo and stalo != bylo:
                r['name'] = stalo
                got.append((r.get('id'), bylo, stalo))
        if bez:                                              # одно слово — без номера листа; одноимённые в квартире — «Спальня 1», «Спальня 2» по порядку (TG 2334)
            rooms = p.get('rooms') or []
            novye = KT.bez_nomera([str(r.get('name') or '') for r in rooms])
            for r, nn in zip(rooms, novye):
                if nn != str(r.get('name') or '') and r.get('id') not in opus:
                    zapis = next((i for i, g in enumerate(got) if g[0] == r.get('id')), None)
                    if zapis is None:
                        got.append((r.get('id'), str(r.get('name') or ''), nn))
                    else:
                        got[zapis] = (got[zapis][0], got[zapis][1], nn)
                    r['name'] = nn
            got = [g for g in got if g[1] != g[2]]
        imena = [str(r.get('name') or '') for r in p.get('rooms') or []]
        if tab and any(imena.count(str(r.get('name') or '')) > 1 for r in p.get('rooms') or [] if r.get('id') not in opus):   # два одинаковых имени из таблицы — не угадываем: откат всех переименований
            po_id = {i: a for i, a, _b in got}
            for r in p.get('rooms') or []:
                if r.get('id') in po_id:
                    r['name'] = po_id[r['id']]
            return [('откат', 'одинаковые имена', ', '.join(sorted({n for n in imena if imena.count(n) > 1})))]
    return got


def nomera_v_result(ctx, res: dict, plan_path, fit_path) -> None:
    """Сверка номеров комнат по плану Opus ДО правок человека (индексы комнат те же, что у `p0-r{j}`; та же привязка, что сверка С5) → имена итога
    (`imena_po_nomeram`). Нет таблицы, номеров или плана — имена как были; сбой — строка в журнал, итог не падает."""
    kp = Path(ctx.wd) / 'komnaty.json'
    if not kp.exists():                                      # задание без таблицы комнат (старый путь) — имена как были
        return
    try:
        kom = json.loads(kp.read_text(encoding='utf-8'))
        if not ((kom.get('nomera') or {}).get('nomera')):
            return
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import nomera as NM
        import podgonka as PODG
        plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
        fit = json.loads(Path(fit_path).read_text(encoding='utf-8')) if fit_path else None
        sheet = getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png'
        kt = kom
        fit = PODG.proverit(fit, plan, sheet, kom, kljuch=str(fit_path) if fit_path else None)   # вырожденная подгонка (совет 117 § 1): тот же результат, что в plan_po_rukam (память по пути fit.json)
        nsv = NM.sverit(kt['nomera'], kt, plan, fit=fit, sheet_px=_sheet_px(ctx, fit), sheet=sheet if Path(sheet).exists() else None)
        for r in nsv.get('raskhozhdeniya') or []:            # совет 114: строка на каждый перенос — видеть частоту по журналам
            if r.get('vid') == 'perenos':
                log(f"номера листа: {r['tekst']}")
        for j, z in sorted((nsv.get('zony') or {}).items()):
            log(f"номера листа: {' и '.join(z['metki'])} — зона открытого пространства в одной комнате плана (p0-r{j}), сверены вместе")
        derzhat = {str(j) for j, r in enumerate((plan.get('levels') or [{}])[0].get('rooms') or [])
                   if r.get('imya_ulicy') and r.get('name') == r['imya_ulicy']}
        opus = imena_opus_zadaniya(plan_path)
        kak_u_opus = {str(j) for j, r in enumerate((plan.get('levels') or [{}])[0].get('rooms') or []) if r.get('id') in opus and r.get('name') == opus[r['id']]}
        got = imena_po_nomeram(res, kom, nsv, derzhat, kak_u_opus)
        if got and got[0][0] == 'откат':
            log(f'имена комнат по номерам: одинаковые имена ({got[0][2]}) — имена как были')
            return
        log(f"имена комнат по номерам ({(nsv.get('privyazka') or {}).get('kak')}, сверено {(nsv.get('itog') or {}).get('svereno')} "
            f"из {(nsv.get('itog') or {}).get('tochek')}): " + (', '.join(f'{i} «{a}» → «{b}»' for i, a, b in got) or 'без перемен'))
    except Exception as e:  # noqa: BLE001 — имена по номерам не роняют итог
        log(f'имена комнат по номерам: сбой {type(e).__name__}: {e} — имена как были')


def dk_v_result(ctx, res: dict, plan_path, fit_path=None) -> None:
    """«Нарисована другая квартира» (ДК, T-20261130-dk-kontrol, совет 116): проверка кодом по ПОЛОЖЕНИЮ точек квартир листа (`komnaty.json → kvartira.tochki`) на плане Opus ДО правок
    человека после подгонки к чернилам (`try_pripiska.drugaya_kvartira`) — за выключателями `try-pripiska.json → drugaya_kvartira` (`enabled` меняет итог, `ten` — только строка
    в журнал; оба выкл — ничего не читаем). Зовётся из `build_result` сразу после `nomera_v_result`, СВОИМ `try`: условие от номеров комнат не зависит. Нет таблицы комнат или
    плана — молчит; сбой — строка в журнал, итог не падает."""
    try:
        import try_pripiska
        R = try_pripiska._pravila_dk()
        if not try_pripiska.dk_vklyucheno(R):               # оба выкл — файлы не открываем, итог и журнал побайтно как были
            return
        kp = Path(ctx.wd) / 'komnaty.json'
        if not kp.exists():
            return
        kom = json.loads(kp.read_text(encoding='utf-8'))
        plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
        fit = json.loads(Path(fit_path).read_text(encoding='utf-8')) if fit_path else None
        d = try_pripiska.drugaya_kvartira_v_result(res, kom, plan, fit, _sheet_px(ctx, fit))
        if d and try_pripiska.ten_vklyuchena(R):
            log(try_pripiska.stroka_zhurnala(d))
    except Exception as e:  # noqa: BLE001 — проверка служебная: сбой не роняет итог
        log(f'нарисована другая квартира: сбой {type(e).__name__}: {e} — ярлык как был')


def ruki_v_result(res: dict, ruki: dict | None) -> dict:
    """Пометки правок человека и сверки С5 — в комнаты `result.json` (`p0-r{j}`, уровень 0) ПОСЛЕ переходника (снимок не трогаем):
    `rooms[].ruki` {status primeneno|ne_ulozhilos, bylo, pole, tekst, tekst_en} и `rooms[].sverka` {tekst, tekst_en, pometki}; флаги журнала — в `res.flags`."""
    if not ruki:
        return res
    for p in (res.get('panels') or [])[:1]:
        for r in p.get('rooms') or []:
            m = re.fullmatch(r'p0-r(\d+)', str(r.get('id') or ''))
            if not m:
                continue
            j = int(m.group(1))
            if j in ruki['ruki']:
                k = ruki['ruki'][j]
                r['ruki'] = {'status': k['status'], 'bylo': k['bylo'], 'pole': k['pole'], 'tekst': k['tekst'], 'tekst_en': k.get('tekst_en')}
            if j in ruki['sverka']:
                r['sverka'] = ruki['sverka'][j]
    if ruki.get('bez_komnaty'):                         # правки, не легшие ни на одну комнату (не нашли / номер не сверен) — Э4 и тур пишут строкой
        res['ruki_bez_komnaty'] = ruki['bez_komnaty']
    res['flags'] = list(dict.fromkeys(list(res.get('flags') or []) + list(ruki['zh'].get('flagi') or [])))
    return res


def _plan_json(path) -> dict | None:
    """plan.v1 из файла (до правок человека — по нему считается масштаб); нет файла / не JSON — None (масштаб — по осям, флагом)."""
    try:
        v = json.loads(Path(path).read_text(encoding='utf-8'))
        return v if isinstance(v, dict) else None
    except (OSError, ValueError, TypeError):
        return None


STENY_RULES = HERE / 'etazhi' / 'rules' / 'steny.json'


def _fit_posle_pravok(col: dict, ruki: dict | None = None) -> Path:
    """Привязка плана ПОСЛЕ правок человека для шагов сборки (толщина, проёмы, окна, подтяжка стен): `ruki['fit']` (fit-ruki.json — шаг А делит масштаб на k), иначе `col['fit']`.
    Одно правило на всех — `plan_ruki.fit_posle_pravok` (его же берёт защита подтяжки нового плана второго прохода, `try_podtyazhka_novogo`; T-30, проба №4 sochi)."""
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    import plan_ruki as PRK
    return PRK.fit_posle_pravok(col.get('fit'), ruki)


def _fit_poisk(fit) -> Path:
    """Где лежит `fit-poisk.json` (найденное положение шага 1) — рядом с привязкой; одно место — `plan_ruki.fit_poisk` (T-30 fix 3)."""
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    import plan_ruki as PRK
    return PRK.fit_poisk(fit)


def tolshchina_po_pikselyam_vkl(path: Path | None = None) -> bool:
    """Выключатель `etazhi/rules/steny.json → tolshchina_po_pikselyam` (T-20261130-tolshchina-po-pikselyam, ответы советника 126/129/131). Нет файла/ключа — ВЫКЛ."""
    try:
        v = json.loads(Path(path or STENY_RULES).read_text(encoding='utf-8')).get('tolshchina_po_pikselyam')
    except (OSError, ValueError, AttributeError):
        return False
    return v is True


def tolshchina_po_pikselyam(ctx, col: dict, ruki: dict | None, switch: Path | None = None, cfg: dict | None = None) -> dict | None:
    """Толщина каждой стены — по пикселям листа (после привязки): `etazhi/tolshchina.py`. Встаёт сразу после `plan_po_rukam`: план — `opus/plan-clean.json`
    (с правками человека), привязка — `fit-ruki.json` (если шаг А двигал масштаб), иначе `fit.json`; стены «на линии» — по `overlay/walls.csv` рядом с привязкой.
    В каждую измеренную стену пишет `thickness_px` (м), `thickness_px_n`, `thickness_px_ok`, `thickness_px_vid`; `thickness` агента не трогает (читатель — А3: пиксели
    при ok, иначе агент в пределах, иначе 0,40/0,15). Выключатель ВЫКЛ — НИЧЕГО не читает и не пишет, план побайтно как до шага. Сбой — строка в журнал и None (план как есть).
    → {'sten_v_plane': N, 'izmereno_ok': M, 'privyazka': имя} для журнала или None."""
    if not tolshchina_po_pikselyam_vkl(switch):
        return None
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import cv2
        import tolshchina as TL
        pc = Path(col['plan'])
        fp = _fit_posle_pravok(col, ruki)
        if not fp.is_file() or not pc.is_file():
            log('толщина по пикселям: нет плана или привязки — пропуск')
            return None
        wp = fp.parent / 'walls.csv'
        if not wp.is_file():
            log('толщина по пикселям: нет walls.csv рядом с привязкой — пропуск (стены «на линии» неизвестны)')
            return None
        plan = json.loads(pc.read_text(encoding='utf-8'))
        fit = json.loads(fp.read_text(encoding='utf-8'))
        sheet = getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png'
        g = cv2.imread(str(sheet), cv2.IMREAD_GRAYSCALE)
        if g is None or 'scale_px_per_unit_cm' not in fit:
            log('толщина по пикселям: нет листа или масштаба привязки — пропуск')
            return None
        if fit.get('sheet_px') and [int(g.shape[1]), int(g.shape[0])] != [int(v) for v in fit['sheet_px']]:
            log('толщина по пикселям: лист %dx%d не тот, что у привязки %s — пропуск' % (g.shape[1], g.shape[0], fit['sheet_px']))
            return None
        cfg = cfg or TL.load_cfg()
        vid = None                                                           # вид листа — в журнал (доля ok по видам, ответ 135) и для стопа по виду
        try:
            vid = TL.vid_lista(cv2.imread(str(sheet)))
        except Exception as e:  # noqa: BLE001 — вид не определился: замер идёт, если нет выключенных видов
            log('толщина по пикселям: вид листа не определён (%s: %s)' % (type(e).__name__, e))
        vyk = [v for v in (cfg.get('vidy_listov_vyklyucheny') or [])]
        for v in vyk:
            if v not in TL.VIDY_LISTOV:
                log('толщина по пикселям: в vidy_listov_vyklyucheny неизвестный вид «%s» (есть: %s)' % (v, ', '.join(TL.VIDY_LISTOV)))
        if vyk and (vid is None or vid in vyk):                              # стоп по виду листа (ответ 133 п.2): там толщина — агент / типовая, как до шага
            log('толщина по пикселям: вид листа %s выключен (или не определён при непустом списке) — пропуск, план как есть' % vid)
            return None
        rows = {r['стена']: r['класс'] for r in csv.DictReader(wp.open(encoding='utf-8'))}
        plan2, otchet = TL.tolshchina_v_plan(plan, g, fit, rows=rows, cfg=cfg)
        _atomic(pc, json.dumps(plan2, ensure_ascii=False))
        n_ok = sum(1 for o in otchet if o.get('ok'))
        zh = {'sten_v_plane': len(otchet), 'izmereno_ok': n_ok, 'privyazka': fp.name, 'vid_lista': vid}
        log('толщина по пикселям: стен %d, принято (ok) %d, вид листа %s, привязка %s' % (len(otchet), n_ok, vid, fp.name))
        return zh
    except Exception as e:  # noqa: BLE001 — шаг необязательный: план остаётся как есть
        log('толщина по пикселям: сбой %s: %s — план как есть' % (type(e).__name__, e))
        return None


def proemy_po_listu(ctx, col: dict, ruki: dict | None, l5: dict | None, pr: dict | None = None) -> dict | None:
    """Проёмы по значкам листа (T-20261202-1, замечания владельца 9000006/9000008; `etazhi/proemy_lista.py`, выключатели и пороги — `etazhi/proemy_lista.json`):
    арка ≠ дверь (внутренняя дверь без значка, какой у других дверей этого листа, → `passage`), сторона и петля открывания (с листа; нет — входная наружу, внутренние в коридор),
    сторож «подпись балкона есть, балкона на плане нет». Встаёт после толщины по пикселям и ДО подтяжки стен: план — `opus/plan-clean.json`, привязка — `fit-ruki.json`/`fit.json`.
    Сторона записана на проёме относительно его стены (подтяжка её не ломает). Журнал — `opus/proemy-lista.json`. Все выключены — НИЧЕГО не читает и не пишет; сбой — строка
    в журнал и None (план как есть). → отчёт {'arki', 'otkryvanie', 'stil', 'dveri', 'balkon_propal'} или None."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import cv2
        import proemy_lista as PL
        import tolshchina as TL
        pr = PL.PRAVILA if pr is None else pr
        if not any(pr.get(k) for k in ('arka_ne_dver', 'otkryvanie', 'balkon_propal')):
            return None
        pc = Path(col['plan'])
        fp = _fit_posle_pravok(col, ruki)
        if not fp.is_file() or not pc.is_file():
            log('проёмы по листу: нет плана или привязки — пропуск')
            return None
        plan = json.loads(pc.read_text(encoding='utf-8'))
        fit = json.loads(fp.read_text(encoding='utf-8'))
        sheet = getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png'
        g = cv2.imread(str(sheet), cv2.IMREAD_GRAYSCALE)
        if g is None or 'scale_px_per_unit_cm' not in fit:
            log('проёмы по листу: нет листа или масштаба привязки — пропуск')
            return None
        if fit.get('sheet_px') and [int(g.shape[1]), int(g.shape[0])] != [int(v) for v in fit['sheet_px']]:
            log('проёмы по листу: лист %dx%d не тот, что у привязки %s — пропуск' % (g.shape[1], g.shape[0], fit['sheet_px']))
            return None
        podpisi = (l5 or {}).get('rooms')
        notes: list = []
        plan2, rep = PL.primenit(plan, g, fit, notes, pr)
        rep['balkon_propal'] = PL.balkon_propal(plan2, podpisi, TL.to_px_fn(fit)[0], (g.shape[1], g.shape[0]), pr)
        for n in notes:
            log(f'проёмы по листу: {n}')
        for b in rep['balkon_propal']:
            log(f"проёмы по листу: ❗ на листе подпись балкона «{b['name']}» (точка {b['pt']} px), а на плане рядом балкона нет — чтение агентом его потеряло")
        if plan2 is not plan:
            _atomic(pc, json.dumps(plan2, ensure_ascii=False))
        _atomic(pc.with_name('proemy-lista.json'), json.dumps(rep, ensure_ascii=False, indent=1) + '\n')
        return rep
    except Exception as e:  # noqa: BLE001 — шаг необязательный: план остаётся как есть
        log('проёмы по листу: сбой %s: %s — план как есть' % (type(e).__name__, e))
        return None


def proemy_v_result(res: dict, col: dict, rep: dict | None) -> int:
    """`swing` проёмов плана (`opus/plan-clean.json` после всех шагов) → `openings[].swing` итога (`proemy_lista.v_result`). Шаг не работал (`rep` None) или сторон нет — 0, итог как был.
    Режим «pusto» (`rezhim_otkryvaniya`, с 08.12 по умолчанию): план не дописывается, в итог идут только `opens_to`/`hinge` из ответа нейросети; лист и привязка не нужны."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import proemy_lista as PL
        if PL.PRAVILA.get('otkryvanie') and PL.PRAVILA.get('rezhim_otkryvaniya') != 'po_pravilu':
            return PL.v_result(res, PL.plan_s_otvetom(json.loads(Path(col['plan']).read_text(encoding='utf-8'))))
        if not rep or not rep.get('otkryvanie'):
            return 0
        return PL.v_result(res, json.loads(Path(col['plan']).read_text(encoding='utf-8')))
    except Exception as e:  # noqa: BLE001 — итог не роняем
        log('проёмы по листу: сторона открывания не перенесена в итог (%s: %s)' % (type(e).__name__, e))
        return 0


def ploshchadi_v_result(res: dict, col: dict) -> int:
    """Метка «~» у комнат без напечатанной площади / с area_approx от нейросети (`etazhi/ploshchadi_primernye.py:pometit_v_result`; выключатель `metka_v_itoge` в
    `tools/scout/rules/ploshchadi-primernye.json`, с 12.12 включён — T-20261212-24; false — итог как был). Сбой — итог без метки."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import ploshchadi_primernye as PP
        return PP.pometit_v_result(res, json.loads(Path(col['plan']).read_text(encoding='utf-8')))
    except Exception as e:  # noqa: BLE001 — итог не роняем
        log('примерные площади: метка не поставлена (%s: %s)' % (type(e).__name__, e))
        res['flags'] = list(dict.fromkeys(list(res.get('flags') or []) + ['area_metka_ne_postavlena']))   # без метки оценки нейросети выглядят точными: правило «из общей» не запускается
        return 0


def obshchaya_cheloveka(tab: dict | None) -> float | None:
    """Общая площадь, которую назвал ЧЕЛОВЕК, по клетке `komnaty.json obshchaya.ploshchad`: правка на Э2 (src ruki) — число таблицы (общая без стен); слова человека
    (поле формы) — `person`, только русское «общая площадь» (`listing.total_area` conv rooms: Total/GIA включает стены — не берём), не «около» и не переспрос
    (в ≥ 3 раза / 10ⁿ). `src` клетки признаком не годится: `person` там только при расхождении с листом. Из объявления по ссылке — нет."""
    import listing
    ko = ((tab or {}).get('obshchaya') or {}).get('ploshchad')
    if not isinstance(ko, dict):
        return None

    def chislo(v):
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0 else None
    if ko.get('src') == 'ruki':
        return chislo(ko.get('znach'))
    per = chislo(ko.get('person'))
    if per is None or ko.get('perespros'):
        return None
    ta = listing.total_area(str(ko.get('citata') or ''))
    if not ta or ta.get('conv') != 'rooms' or ta.get('approx') or abs(float(ta['m2']) - per) > 0.01:
        return None
    return per


def ploshchadi_iz_obshchej(res: dict, wd, tier=None) -> dict:
    """Примерные площади итога из общей площади человека (`etazhi/ploshchadi_primernye.py:utochnit_iz_obshchej`, выключатель `iz_obshchej`, с 18.12 включён). Всё нужное
    читает из файлов задания (`komnaty.json`, `ruki.json`) — поэтому зовётся и в `build_result` (после метки «~»), и ещё раз в конце `run_job` (после второго прохода и
    перепривязки, что пересобирают итог): повтор даёт то же (примерные остаются примерными). Журнал «было → стало» — `<задание>/ploshchadi-iz-obshchej.json`.
    Сбой — итог как был. → ответ правила ({} при сбое)."""
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import ploshchadi_primernye as PP
        if not (PP.PRAVILA.get('enabled') and PP.PRAVILA.get('iz_obshchej')):
            return {}
        wd = Path(wd)
        try:
            tab = json.loads((wd / 'komnaty.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            tab = None
        try:
            zh = json.loads((wd / 'ruki.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            zh = {}
        chel = ['p0-r%d' % p['komnata'] for p in (zh.get('pravki') or [])
                if p.get('pole') == 'ploshchad' and p.get('stroka') != 'obshchaya' and isinstance(p.get('komnata'), int) and p.get('status') in ('primeneno', 'sovpalo')]
        apt = (tab or {}).get('apartments')
        tier = tier or ((res.get('scale') or {}).get('tier'))
        rez = PP.utochnit_iz_obshchej(res, obshchaya_cheloveka(tab), chel, tier, apt if isinstance(apt, int) and not isinstance(apt, bool) else 1)
        PP.flagi_iz_obshchej(res, rez)
        if rez.get('prichina') not in (None, 'vyklyuchen', 'net_obshchej'):
            log('примерные площади из общей: %s%s' % (rez['prichina'], ' (%s)' % json.dumps(rez['bylo_stalo'], ensure_ascii=False) if rez.get('primeneno') else ''))
        if rez.get('primeneno'):
            log('примерные площади из общей: уточнено %d комн.: %s' % (len(rez['bylo_stalo']), json.dumps(rez['bylo_stalo'], ensure_ascii=False)))
            _atomic(wd / 'ploshchadi-iz-obshchej.json', json.dumps(rez, ensure_ascii=False, indent=1) + '\n')
        return rez
    except Exception as e:  # noqa: BLE001 — итог не роняем
        log('примерные площади из общей: сбой %s: %s — итог как был' % (type(e).__name__, e))
        return {}


def korobki_v_result(res: dict, col: dict) -> int:
    """`furniture` плана → `result.panels[].furniture` (`korobki.py`, T-20261208-29). Выключено или сбой — итог без поля."""
    try:
        if str(HERE) not in sys.path:
            sys.path.append(str(HERE))
        import korobki
        return korobki.dobavit_v_result(res, col['plan'], log=log)
    except Exception as e:  # noqa: BLE001 — итог не роняем
        log('коробки мебели: сбой %s: %s — план без них' % (type(e).__name__, e))
        return 0


def proemy_flagi(rep: dict | None) -> list:
    """Флаги итога по отчёту `proemy_po_listu`: `arka_vmesto_dveri_kodom` — код превратил дверь без значка в проход; `balkon_propal` — подпись балкона есть, балкона на плане нет."""
    if not rep:
        return []
    return (['arka_vmesto_dveri_kodom'] if rep.get('arki') else []) + (['balkon_propal'] if rep.get('balkon_propal') else [])


PODTYAZHKA_RULES = HERE / 'etazhi' / 'rules' / 'podtyazhka.json'


def podtyazhka_vkl(path: Path | None = None) -> tuple:
    """Выключатели `etazhi/rules/podtyazhka.json → vkl_a / vkl_b` (T-20261130-podtyazhka-sten, план try-podtyazhka-sten-01 § 11). Нет файла/ключа — оба ВЫКЛ."""
    try:
        R = json.loads(Path(path or PODTYAZHKA_RULES).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False, False
    return (R.get('vkl_a') is True, R.get('vkl_b') is True) if isinstance(R, dict) else (False, False)


def dopusk_mesta(PT, ctx, plan: dict, g, sheet, fit: dict, poisk: dict | None, R: dict, rabota: Path) -> str | None:
    """Допуск места (план try-mesto-plana-01 Ш0, совет 193; T-20261204-21): одна причина «стены не двигать» ДО любой правки — для шага 1 и пластилина; None — двигать можно.
    «Мимо листа» / измерить нечем (`podtyazhka.nelzya_dvigat`) · лист — 3D-картинка (вид из голоса читателя, `NE_PLAN_ZHURNAL`) · поиск формы положил план с поворотом на 90/180/270° ·
    замер места на плане ДО правок стен (`etazhi/mesto_plana.mesto_po_granyam`, T-20261204-19; своя папка rabota) сказал «мимо» или «измерить нельзя».
    Мерка по граням — отдельный выключатель `vkl_mesto_po_granyam` (ВЫКЛ: правило «легло» по доле «на линиях»; грани пропускают больше нарочных ошибок). План, закрывающий
    меньше `mesto_pokryto_min` линий листа (схлопнут почти в точку), — не «легло».
    Выключатель `vkl_plastilin_ne_pri_mimo` ВЫКЛ — всегда None и ничего не читает."""
    if R.get('vkl_plastilin_ne_pri_mimo') is not True:
        return None
    why = PT.nelzya_dvigat(fit, g, R)
    if why:
        return why
    try:
        vid = (json.loads((Path(ctx.wd) / NE_PLAN_ZHURNAL).read_text(encoding='utf-8')).get('chitatel_plan') or {}).get('kind')
    except (OSError, ValueError, AttributeError):              # читатель не отвечал — признака 3D нет
        vid = None
    if vid == 'render_3d':
        return 'место не подтверждено: 3D-картинка'
    ugol = ((((poisk or {}).get('fit2') or {}).get('podobie') or {}).get('start_phi') or 0) % 360
    if ugol:
        return 'место не подтверждено: поиск формы повернул план на %d°' % ugol
    import mesto_plana as MP                                  # самая дорогая проверка (свой процесс замера) — последней
    m = MP.mesto_po_granyam(plan, sheet, fit, getattr(ctx, 'vdir', None), rabota, py=getattr(ctx, 'py', None))
    if m['est'] is None:
        return 'измерить нечем: %s' % m['prichina']
    est, prichina = m['est'], m['prichina']
    if R.get('vkl_mesto_po_granyam') is not True:             # грани ВЫКЛ: то же правило «легло» по нынешней доле «на линиях»
        cfg = json.loads((Path(ctx.vdir) / 'overlay_status_config.json').read_text(encoding='utf-8'))
        est = MP.leglo(m['na_linii'], m['pokryto'], m['pokryto_v_zone'], cfg)
        prichina = 'мимо: на линиях %.2f, покрыто %.2f, в зоне квартиры %.2f' % (m['na_linii'], m['pokryto'], m['pokryto_v_zone'])
    if est and m['pokryto'] < R['mesto_pokryto_min']:         # запасной вход «покрыто в зоне» принимал план, схлопнутый почти в точку
        est, prichina = False, 'план закрывает почти ничего: покрыто %.3f' % m['pokryto']
    return None if est else 'место не подтверждено: %s' % prichina


def _vhod_podtyazhki(ctx, col: dict, ruki: dict | None) -> dict | None:
    """Вход шага 1 и поиска формы: план (при повторном проходе по своему выходу — из копии), привязка, лист. Чего-то нет или лист не тот — строка в журнал и None."""
    import cv2
    pc = Path(col['plan'])
    fp = _fit_posle_pravok(col, ruki)
    if not fp.is_file() or not pc.is_file():
        log('подтяжка стен: нет плана или привязки — пропуск')
        return None
    bak = pc.with_name('plan-clean.do-podtyazhki.json')
    zp = pc.with_name('podtyazhka.json')
    raw = pc.read_text(encoding='utf-8')
    put = pc
    with contextlib.suppress(OSError, ValueError, AttributeError):
        if bak.is_file() and json.loads(zp.read_text(encoding='utf-8')).get('vyhod_sha') == hashlib.sha256(raw.encode('utf-8')).hexdigest():
            raw = bak.read_text(encoding='utf-8')
            put = bak
    plan = json.loads(raw)
    fit = json.loads(fp.read_text(encoding='utf-8'))
    sheet = getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png'
    g = cv2.imread(str(sheet), cv2.IMREAD_GRAYSCALE)
    if g is None or 'scale_px_per_unit_cm' not in fit:
        log('подтяжка стен: нет листа или масштаба привязки — пропуск')
        return None
    if fit.get('sheet_px') and [int(g.shape[1]), int(g.shape[0])] != [int(v) for v in fit['sheet_px']]:
        log('подтяжка стен: лист %dx%d не тот, что у привязки %s — пропуск' % (g.shape[1], g.shape[0], fit['sheet_px']))
        return None
    return {'pc': pc, 'fp': fp, 'bak': bak, 'zp': zp, 'raw': raw, 'put': put, 'plan': plan, 'fit': fit, 'sheet': sheet, 'g': g}


def _poisk_formy(ctx, plan: dict, g, fit: dict, rabota: Path, vyp_switch: Path | None) -> dict | None:
    """Поиск формы (`vypryamlenie.poisk_dlya_shaga1`); сбой или не принят — None. Остаток привязки найденного положения не пересчитывается
    (опция «остаток после поиска» убрана 17.12.2026, владелец TG 6369; для допуска места остаток считает `podtyazhka_sten` сам)."""
    poisk = None
    t_poisk = time.time()
    try:                                               # поиск формы: сбой — шаг 1 как раньше
        import vypryamlenie as VYP
        Rv_poisk = VYP.load_rules(vyp_switch)
        with zamer(ctx, 'poisk_formy'):
            poisk = VYP.poisk_dlya_shaga1(plan, g, fit, Rv_poisk, rabota=rabota)
        if Rv_poisk.get('vkl_poisk_formy'):             # раньше причина отказа нигде не писалась (T-20261202-6 ч. 2: «почему на 9taTjy поиска нет» пришлось восстанавливать по входам)
            log('подтяжка стен: поиск формы %.1f с — %s' % (time.time() - t_poisk, 'принят' if poisk else 'не принят: %s' % (getattr(VYP.poisk_dlya_shaga1, 'prichina', None) or 'причина не названа')))
    except Exception as e:  # noqa: BLE001
        poisk = None
        log('подтяжка стен: поиск формы сбой %s: %s — шаг 1 как раньше' % (type(e).__name__, e))
    return poisk


def tochki_zadaniya(ctx, pc: Path, sheet, sheet_pt, poisk: dict | None) -> dict | None:
    """Точки читателя этого задания в пикселях листа подтяжки (T-20261207-17, `etazhi/tochki.py`): `tochki.json` рядом с планом; нет — собирается из сырого ответа `opus/plan.json`
    и паспорта вызова (`vetka-a/calls.jsonl`). Ответ без полей точек — None, ничего не пишется (всё как раньше). Выправленный поиском лист добавляется своей записью. Сбой — None."""
    try:
        import tochki as TCH
        papka = pc.parent
        if TCH.prochitat(papka) is None:
            otvet = papka / 'plan.json'
            if not otvet.is_file():
                return None
            plan_o = json.loads(otvet.read_text(encoding='utf-8'))
            if not TCH.est_polya(plan_o):
                return None
            TCH.zapisat(papka, plan_o, TCH.pasport_iz_calls(Path(ctx.run) / 'vetka-a' / 'calls.jsonl', ctx.sid), sheet)
        D = TCH.prochitat(papka)
        labels = labels6_dir(ctx) / ctx.sid / 'labels6-try.json'      # концы размеров — из того же вызова читателя подписей (владелец TG 4077)
        if D and D.get('ok') and 'koncy' not in D and labels.is_file():
            TCH.dobavit_koncy(papka, labels, sheet)
            D = TCH.prochitat(papka)
        if not D or not D.get('ok'):
            log('подтяжка стен: %s' % ((D or {}).get('prichina') or 'точки не прочитаны'))
            return None
        if poisk:
            TCH.dobavit_list(papka, sheet_pt, poisk['fun'])
        D = TCH.dlya_lista(papka, sheet_pt)
        if D and TCH.vypryamlen_do(getattr(ctx, 'wd', None)):     # выпрямлен до чтения — лист не косой, что бы ни сказали замер и модель (совет 275b п. 3)
            D = dict(D, vypryamlen=True)
        return D
    except Exception as e:  # noqa: BLE001 — подсказка необязательна
        log('подтяжка стен: точки: сбой %s: %s — без них' % (type(e).__name__, e))
        return None


def podtyazhka_sten(ctx, col: dict, ruki: dict | None, switch: Path | None = None, vyp_switch: Path | None = None, pl_switch: Path | None = None) -> dict | None:
    """Подтяжка стен плана агента к линиям листа (`etazhi/podtyazhka.py`; владелец TG 2865–2881): после замера толщины, ДО переходника и масштаба по площадям.
    План — `opus/plan-clean.json` (правила, цифры человека, толщина), привязка — `fit-ruki.json`/`fit.json` (её НЕ меняем; шаг 0 `vkl_shag0` — уточнённая по
    полосам привязка, тот же формат, своим файлом `fit-polosy.json` рядом, только для подтяжки; не принят — файла нет или found 'ne_prinyat');
    стены, которые двигал человек (шаг Б `plan_ruki`), не трогаем. Подтянуто — план переписан, вход — в `plan-clean.do-podtyazhki.json`; журнал по стенам и
    строка «сколько подтянуто / оставлено и почему» — `opus/podtyazhka.json` (на страницу — отдельным шагом: схема итога `etazhi` закрытая).
    Повторный проход: если `plan-clean.json` — наш же прошлый выход (sha в журнале), берём вход из копии, а не тянем второй раз.
    Поиск формы (T-20261202-34-vliv, план § 17 п. 1; `rules/vypryamlenie.json#vkl_poisk_formy`, vyp_switch — свой файл правил для теста/мерки): ВКЛ и найденное положение лучше на `poisk_prirost_ball` —
    шаг 1 идёт на листе, выправленном найденной гомографией (`vypryamlenie.poisk_dlya_shaga1`, одна точка решения), привязка — `fit-poisk.json` рядом; ВЫКЛ/не лучше/сбой — как раньше.
    Оба выключателя ВЫКЛ — НИЧЕГО не читает и не пишет. Сбой — строка в журнал и None (план как есть). → {'stroka', 'svodka'} (положение поиска принято — ещё
    'mesto': {'plan' до подтяжки, 'sheet2', 'fit'}, для `proverki_po_mestu`) или None.
    `ctx.podtyazhka_gotovaya` = {'plan', 'zh', 'zashchita'} (T-30, `try_podtyazhka_novogo`): план уже выбран защитой подтяжки нового плана второго прохода — шаг ничего не считает,
    а записывает ЭТОТ план как свой выход (вход — в `plan-clean.do-podtyazhki.json`, журнал с `zashchita.sha`): повторная сборка идёт от копий `do-pravil`/`do-ruki` и без этого затёрла бы выбранный план."""
    on_a, on_b = podtyazhka_vkl(switch)
    if not (on_a or on_b):
        return None
    try:
        if str(HERE / 'etazhi') not in sys.path:
            sys.path.append(str(HERE / 'etazhi'))
        import podtyazhka as PT
        v = _vhod_podtyazhki(ctx, col, ruki)
        if v is None:
            return None
        gotov = getattr(ctx, 'podtyazhka_gotovaya', None)
        if gotov is not None:
            return _podtyazhka_gotovaya(v, gotov)
        pc, fp, bak, zp, raw, plan, fit, sheet, g = (v[k] for k in ('pc', 'fp', 'bak', 'zp', 'raw', 'plan', 'fit', 'sheet', 'g'))
        zam = {wid for s in (((ruki or {}).get('zh') or {}).get('shag_b') or {}).get('sdvigi') or [] for wid in (s.get('cepochka') or [])}
        R = json.loads(Path(switch or PODTYAZHKA_RULES).read_text(encoding='utf-8'))
        klassy = None                                      # ветка вида (vkl_b_vida) — только стены «на линии» overlay/walls.csv, как замер толщины
        wp = fp.parent / 'walls.csv'
        if R.get('vkl_b_vida') is True:
            try:
                klassy = {r['стена']: r['класс'] for r in csv.DictReader(wp.open(encoding='utf-8'))}
            except (OSError, ValueError, KeyError):
                R = dict(R, vkl_b_vida=False)              # классов нет — ветку вида на этом листе не включаем (Б как была)
        g_pt, fit_pt, sheet_pt = g, fit, sheet
        poisk = _poisk_formy(ctx, plan, g, fit, pc.parent / 'poisk-formy', vyp_switch)
        if poisk:
            g_pt, fit_pt, sheet_pt = poisk['g2'], poisk['fit_g2'], poisk['sheet2']
        zapret = None
        if R.get('vkl_plastilin_ne_pri_mimo') is True:        # допуск места (T-20261204-21 / -19): после принятого поиска остаток — по плану на выправленном листе, не старый
            with zamer(ctx, 'dopusk_mesta'):
                if poisk:
                    import mesto_plana as MP
                    fit_pt = MP.fit_s_ostatkom(plan, g_pt, fit_pt)
                zapret = dopusk_mesta(PT, ctx, plan, g_pt, sheet_pt, fit_pt, poisk, R, pc.parent / 'dopusk-mesta')
        t_pt = time.time()
        D_t = tochki_zadaniya(ctx, pc, sheet, sheet_pt, poisk)
        plan2, zh = PT.podtyanut(plan, g_pt, fit_pt, R, zamorozheny=zam, klassy=klassy, sheet=sheet_pt, zapret=zapret, **({'tochki': D_t} if D_t else {}))
        tz = zh['svodka'].get('tochki')
        if tz:
            if tz['vkl']:
                k_ = tz.get('koncy') or {}
                log('подтяжка стен: подсказки: лист %s; концы Gemini: годных %s из %s%s, стен с концом %s; запретов: точка %s, концы %s, размер %s' % (
                    'косой (%s)' % tz['kosoj'] if tz.get('kosoj') else 'ровный', k_.get('godnyh'), k_.get('dano'), '' if k_.get('goden') else ' (%s)' % k_.get('prichina'),
                    tz.get('sten_s_koncom'), tz.get('zapreshcheno_b'), tz.get('zapret_gemini'), tz.get('zapret_razmera')))
            log('подтяжка стен: точки (%s): %s, согласны %s из %s узлов, остаток %s τ, D %s τ%s, сдвинуто Ш4б %s / Ш4в %s, запрещено %s' % (
                'ВКЛ' if tz['vkl'] else 'ВЫКЛ', 'годны' if tz.get('goden') else 'не годны: %s' % tz.get('prichina'), tz.get('soglasnyh'), tz.get('uzlov'), tz.get('med_ost_tau'),
                tz.get('D_tau', '—'), ' (место спорит с точками)' if tz.get('mesto_sporit') else '', tz['sdvinuto_b'], tz['sdvinuto_v'], tz.get('zapreshcheno_b', 0)))
        log('подтяжка стен: замер и подтяжка %.1f с (потоков на полосы: %s)' % (time.time() - t_pt, R.get('polosa_potokov') or 1))
        plast = None
        try:                                               # «пластилин» (T-20261202-plastilin, плана § 16–17): после подтяжки и поиска формы стены к своим линиям листа, соседи плавно; ВЫКЛ — ничего не читает и не пишет
            import plastilin as PL
            Rpl = PL.load_rules(pl_switch)
            if zapret and PL.vklyucheno(Rpl):              # T-20261204-21 (TG 4824/4826, 4846): шаг 1 стены не тронул (место плана не подтверждено) — и пластилин не тянет их к чужим линиям
                log('подтяжка стен: пластилин: пропуск — %s' % zapret)
                zh['plastilin'] = {'propusk': zapret}
            elif PL.vklyucheno(Rpl):
                t_pl = time.time()
                plan3, plast = PL.plastilin(plan2, g_pt, fit_pt, Rpl, Rp=R, bez=zam, polosy=zh.get('steny'))
                if tz and tz.get('derzhat') and plan3 is not plan2:      # пластилин не уводит дальше τ стену, притянутую по точке
                    import tochki as TCH
                    ushli = TCH.ushli_ot_tochki(plan2, plan3, tz['derzhat'])
                    if ushli:
                        plan3, plast = PL.plastilin(plan2, g_pt, fit_pt, Rpl, Rp=R, bez=set(zam) | set(ushli), polosy=zh.get('steny'))
                        if TCH.ushli_ot_tochki(plan2, plan3, tz['derzhat']):
                            plan3 = plan2
                        tz['plastilin_uderzhal'] = ushli
                log('подтяжка стен: пластилин %.1f с — на своей линии %s → %s из %s, тянется %s, откатов %s' % (
                    time.time() - t_pl, plast['svodka']['na_linii_do'], plast['svodka']['na_linii_posle'], plast['svodka']['vsego'], plast['svodka']['tyanetsya'], plast['svodka']['otkat'])
                    + ((' — СРОК %g с вышел (%s), откат: план как до пластилина' % (plast['svodka']['srok_s'], plast['svodka']['etap'])) if plast['svodka'].get('srok_istek') else ''))
                if plan3 is not plan2:
                    _atomic(pc.with_name('plan-clean.do-plastilina.json'), json.dumps(plan2, ensure_ascii=False))
                    plan2 = plan3
                zh['plastilin'] = plast['svodka']
                _atomic(pc.with_name('plastilin.json'), json.dumps(plast, ensure_ascii=False, indent=1, default=float) + '\n')
        except Exception as e:  # noqa: BLE001
            log('подтяжка стен: пластилин сбой %s: %s — план после подтяжки как есть' % (type(e).__name__, e))
        zash = None
        if R.get('podtyazhka_zashchita_pervogo') is True and plan2 is not plan:     # T-20261206-07: защита подтяжки первого чтения по стенам мерой сайта (ВЫКЛ — ничего не читает и не пишет)
            plan2, zash = _zashchita_pervogo(ctx, pc, fp, plan, plan2, g_pt, fit_pt, sheet_pt, poisk)
        fpf = _fit_poisk(fp)                               # одно место пути — `plan_ruki.fit_poisk` (его же читает защита подтяжки нового плана)
        if poisk:                                          # положение принято — рядом с fit-ruki, тот же формат + гомография; сводка поиска — в журнал
            zh['poisk'] = {kl: poisk['poisk_info'].get(kl) for kl in ('ball_do', 'ball_posle', 'tip', 'metriki_do', 'metriki_posle')}
            _atomic(fpf, json.dumps(dict(poisk['fit2'], istochnik='poisk-formy', iz=fp.name), ensure_ascii=False, indent=1, default=float) + '\n')
        elif fpf.is_file():                                 # прошлое принятое, сейчас нет — не оставлять устаревшую привязку
            _atomic(fpf, json.dumps({'found': 'ne_prinyat'}, ensure_ascii=False, indent=1) + '\n')
        stroka = PT.stroka(zh['svodka'])
        if zash:
            zh['zashchita_pervogo'] = {kl: zash.get(kl) for kl in ('reshenie', 'prichina', 'vernuto', 'vernuto_po_sajtu', 'zamery', 'sek') if kl in zash}
            stroka += ' · защита по стенам (мера сайта): %s' % (zash.get('prichina') or zash.get('reshenie'))
        fpp = fp.with_name('fit-polosy.json')
        z0 = zh.get('shag0')
        if z0 and z0.get('fit'):                           # шаг 0 принят — уточнённая привязка рядом с fit-ruki, тот же формат
            _atomic(fpp, json.dumps(dict(z0['fit'], istochnik='shag0-polosy', iz=fp.name, shag0={kl: v for kl, v in z0.items() if kl != 'fit'}),
                                    ensure_ascii=False, indent=1, default=float) + '\n')
        elif fpp.is_file():                                 # прошлый принятый, сейчас нет — не оставлять устаревшую привязку
            _atomic(fpp, json.dumps({'found': 'ne_prinyat', 'shag0': z0}, ensure_ascii=False, indent=1, default=float) + '\n')
        vyhod = raw
        if plan2 is not plan:
            vyhod = json.dumps(plan2, ensure_ascii=False)
            _atomic(bak, raw)
        if pc.read_text(encoding='utf-8') != vyhod:
            _atomic(pc, vyhod)                              # кнопка 3D и переходник берут plan-clean.json
        _atomic(zp, json.dumps(dict(zh, stroka=stroka, privyazka=fp.name, vyhod_sha=hashlib.sha256(vyhod.encode('utf-8')).hexdigest()),
                               ensure_ascii=False, indent=1, default=float) + '\n')
        log('подтяжка стен: %s' % stroka)
        if poisk:                                           # кадр проверки (рисовал `try_polnyj.step` ДО подтяжки, по fit.json) — заново по найденному положению и подтянутому плану (T-20261202-6)
            with contextlib.suppress(Exception):
                if str(HERE) not in sys.path:
                    sys.path.append(str(HERE))
                import kadr_proverki
                why = kadr_proverki.zapisat(pc.parent, Path(ctx.run), ctx.sid)
                if why:
                    log('подтяжка стен: %s' % why)
            why = nalozhenie_poisk(ctx, pc, poisk)          # overlay.png / ink.json / overlay.json — тоже по найденному положению (дефект ч. 1, директор 08:58)
            log('подтяжка стен: %s' % (why or 'кадр наложения, мерки и статус пересчитаны по найденному положению'))
        mesto = {}
        if poisk:                                           # для `proverki_po_mestu`: план ДО подтяжки (под него искали место), выправленный лист и привязка
            mesto = {'mesto': {'plan': str(bak if plan2 is not plan else pc), 'sheet2': str(poisk.get('sheet2') or ''), 'fit': poisk.get('fit_g2')},
                     'zamer': {'ok': why is None, 'prichina': why, 'list': str(poisk.get('sheet2') or ''), 'fit': poisk.get('fit_g2'), 'bez_poiska': False}}   # перемер итоговых стен по найденному положению: вышел или нет (T-20261206-16, `zamer_posle_podtyazhki`); лист и привязка — для перемера после окон
        elif plan2 is not plan:                             # T-20261206-18-fix: поиска нет, но подтяжка/пластилин переписали план — замер итога обновляем по привязке итога (иначе «замер старше входа» у всех таких листов)
            why = nalozhenie_itoga(ctx, pc, sheet_pt, fit_pt)
            log('подтяжка стен: %s' % (why or 'кадр наложения, мерки и статус пересчитаны по плану после подтяжки (поиск формы не принят, привязка итога)'))
            mesto = {'zamer': {'ok': why is None, 'prichina': why, 'list': str(sheet_pt), 'fit': fit_pt, 'bez_poiska': True}}
        return {'stroka': stroka, 'svodka': zh['svodka'], **mesto}
    except Exception as e:  # noqa: BLE001 — шаг необязательный: план остаётся как есть
        if type(e).__name__ == 'TolkoSalad':           # отказ сторожа пачки в дочернем процессе — не «шаг не вышел»
            raise
        log('подтяжка стен: сбой %s: %s — план как есть' % (type(e).__name__, e))
        return None


def _zashchita_pervogo(ctx, pc: Path, fp: Path, plan: dict, plan2: dict, g, fit: dict, sheet, poisk: dict | None) -> tuple:
    """Защита подтяжки ПЕРВОГО чтения мерой сайта по стенам (T-20261206-07 п. 5; `rules/podtyazhka.json#podtyazhka_zashchita_pervogo`, ВЫКЛ): ДО = `plan` (вход шага), ПОСЛЕ = `plan2`
    (подтяжка + пластилин). Та же `podtyazhka_posle.podtyanut_posle` с правилом 5, что у нового плана второго прохода; мера — лёгкий замер `try_podtyazhka_novogo.mera_legkaya` (тот же
    `kolonka_po_mestu`, что даёт сайту walls.csv) по ДАННОЙ привязке: `fit-ruki.json`/`fit.json`, а при принятом поиске формы — по его уже найденным листу и привязке (сам поиск не зовём).
    Любой сбой (замер, файлы) — план как ДО (не как ПОСЛЕ: «подтяжка никогда не делает стену хуже»). Полный журнал — `opus/podtyazhka-zashchita.json`. → (план, журнал | None)."""
    try:
        import try_podtyazhka_novogo as PN
        rab = pc.parent / 'podtyazhka-pervogo'
        rab.mkdir(parents=True, exist_ok=True)
        fit_path = fp
        if poisk:                                          # мера сайта при принятом поиске — по выправленному листу и привязке на нём (как `nalozhenie_poisk`)
            fit_path = rab / 'fit-g2.json'
            _atomic(fit_path, json.dumps(fit, ensure_ascii=False, indent=1, default=float) + '\n')
        itog, zh, _z = PN.zashchitit_pervoe(plan, plan2, g, fit, fit_path, sheet, ctx.vdir, rab)
        _atomic(pc.with_name('podtyazhka-zashchita.json'), json.dumps(zh, ensure_ascii=False, indent=1, default=float) + '\n')
        log('подтяжка стен: защита по стенам — %s, %s с, замеров %s' % (zh.get('reshenie'), zh.get('sek'), (zh.get('zamery') or {}).get('n', 0)))
        return (plan if itog == plan else itog), zh
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == 'TolkoSalad':
            raise
        log('подтяжка стен: защита по стенам сбой %s: %s — план как до подтяжки' % (type(e).__name__, e))
        return plan, {'reshenie': 'otkat', 'prichina': 'сбой защиты %s: %s — план как ДО' % (type(e).__name__, e)}


def _podtyazhka_gotovaya(v: dict, gotov: dict) -> dict:
    """План, выбранный защитой подтяжки нового плана (`ctx.podtyazhka_gotovaya`: {'plan', 'zh' — журнал подтяжки этой сборки, 'zashchita' — итог защиты}), — выход шага вместо счёта:
    вход шага (план после правил, правок человека и толщины, как его только что собрала сборка) — в `plan-clean.do-podtyazhki.json`, выход — в `plan-clean.json`, в журнале
    `podtyazhka.json` — sha выхода и `zashchita.sha` (по нему защита проверяет, что сборка взяла именно её план: план мог быть переписан после подтяжки — защита сверяет хеш)."""
    pc, fp, bak, zp, raw = (v[k] for k in ('pc', 'fp', 'bak', 'zp', 'raw'))
    vyhod = json.dumps(gotov['plan'], ensure_ascii=False)
    sha = hashlib.sha256(vyhod.encode('utf-8')).hexdigest()
    zh = dict(gotov.get('zh') or {})
    _atomic(bak, raw)
    if pc.read_text(encoding='utf-8') != vyhod:
        _atomic(pc, vyhod)                                  # кнопка 3D и переходник берут plan-clean.json
    _atomic(zp, json.dumps(dict(zh, privyazka=fp.name, vyhod_sha=sha, zashchita=dict(gotov.get('zashchita') or {}, sha=sha)), ensure_ascii=False, indent=1, default=float) + '\n')
    log('подтяжка стен: план после защиты (%s) взят как выход шага — пересчёта нет' % ((gotov.get('zashchita') or {}).get('reshenie') or '—'))
    return {'stroka': zh.get('stroka') or '', 'svodka': zh.get('svodka') or {}}


def _zamer_timeout() -> float:
    """Потолок одного перемера итога, секунд: `etazhi/rules/podtyazhka.json → zamer_perezamer_s` (нет ключа или не число > 0 — 120). Не уложился — `subprocess.TimeoutExpired` → замер «устарел» с причиной."""
    with contextlib.suppress(Exception):
        v = float(json.loads(PODTYAZHKA_RULES.read_text(encoding='utf-8')).get('zamer_perezamer_s'))
        if v > 0:
            return v
    return 120.0


def _zamer_ustarel(pc: Path, prichina: str) -> None:
    """Замер наложения НЕ обновлён (поиск формы принят, а перемер по найденному положению не вышел): `overlay/zamer.json` = {'ustarel': True, 'prichina', 'plan_sha256' плана, как он сейчас}.
    Файлы наложения (`overlay.json`, `walls.csv`, кадр) остаются прежними — они от плана ДО подтяжки и положения; этот файл и `col['overlay']['ustarel']` говорят об этом всем, кто их читает
    (В3, кадр, загрузчик состояния). Свой сбой записи — молча (замер и так не обновлён)."""
    with contextlib.suppress(Exception):
        ov = pc.parent / 'overlay'
        if ov.is_dir():
            _atomic(ov / 'zamer.json', json.dumps({'ustarel': True, 'prichina': prichina, 'plan_sha256': hashlib.sha256(pc.read_bytes()).hexdigest()}, ensure_ascii=False, indent=1) + '\n')


class _ZamerOtkaz(Exception):
    """Замер не свой (лист или привязка у загрузчика другие) — не ставится; текст — причина для `overlay/zamer.json`."""


def _zamer_v_kopii(st: Path, pc: Path, sheet2: Path, fitj: Path, out: Path, kol: dict, poisk: dict, bez_poiska: bool = False, list_zagr=None, gde: str = 'наложение') -> None:
    """Файлы замера (T-20261206-16) в ЛИЧНОЙ копии папки итога `st`, которую до обмена никто не читает: перенос `overlay.png`/`ink.json`/`walls.csv` (прежние — с суффиксом `.do-poiska`), шапка кадра,
    `overlay.json.do-poiska`, `overlay/zamer.json` и `overlay.json` (последним). Тело — прежнее, только пути `opus` заменены на `st`; плана, листа и привязки это не касается — они читаются с места."""
    import try_polnyj as TP                                     # `_kontrol` — точки обрыва для испытаний (после КАЖДОГО действия в копии)
    opus, ov, oj = st, st / 'overlay', st / 'overlay.json'
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    import sostoyanie as SO  # noqa: E402  (T-20261206-15: единый загрузчик; печать — по ней он сверяет замер по хешу, не по времени)
    # T-20261206-18-fix2 (совет 269, условие Б; r3 владеет содержимым) + T-20261206-21 Б-2: печать — хеши ФАКТИЧЕСКИХ входов; считаются ПО КОПИИ `st` под замком (не по тому, что лежало до копии):
    # загрузчик спрашивает те же листы и привязку у `opus` после обмена. Не равны — замер НЕ ставится (`opus` нетронут, `overlay/zamer.json` = «устарел» с причиной).
    Sz = SO.zagruzit(opus, list_ishodnyj=list_zagr)
    pechat = None                                         # нет привязки итога у загрузчика при принятом поиске — печати нет, как раньше (загрузчик сам скажет «не к чему отнести»)
    if Sz.fit is None and bez_poiska:
        raise _ZamerOtkaz('%s: у загрузчика нет привязки итога (overlay/fit-ruki.json, fit.json) — замер не к чему отнести' % gde)
    if Sz.fit is not None:
        h_list = SO.hesh_lista(sheet2)
        if Sz.list_hesh is None or h_list != Sz.list_hesh:
            raise _ZamerOtkaz('%s: лист замера (%s…) ≠ листу, который спросит загрузчик (%s…): %s' % (gde, h_list[:10], str(Sz.list_hesh)[:10],
                                                                                     'исходный лист покупателя' if bez_poiska else 'выправленный лист поиска формы (поиск у загрузчика не принят?)'))
        h_fit = SO.hesh_privyazki(poisk['fit_g2'])
        if bez_poiska and h_fit != Sz.fit_hesh:
            raise _ZamerOtkaz('%s: привязка замера (%s…) ≠ привязке итога у загрузчика (%s: %s…)' % (gde, h_fit[:10], Sz.fit_imya, str(Sz.fit_hesh)[:10]))
        if not bez_poiska:                                # T-18-fix3 (Astra 10; r3 владеет содержимым): при поиске замер шёл по fit-g2.json — это ровно та привязка листа, что отдаст загрузчик (`S.fit_lista`),
            h_lista = SO.hesh_privyazki(Sz.fit_lista) if Sz.fit_lista else None          # иначе «свежий» замер другой привязки
            if h_lista != h_fit:
                raise _ZamerOtkaz('%s: привязка замера (fit-g2, %s…) ≠ привязке листа поиска у загрузчика (%s…): affine-поля fit-g2.json не те, что у привязки итога' % (gde, h_fit[:10], str(h_lista)[:10]))
        pechat = {'plan': SO.hesh_plana(json.loads(pc.read_text(encoding='utf-8'))), 'list': h_list, 'fit': Sz.fit_hesh}      # fit — привязка итога, как её сверяет загрузчик
        if not bez_poiska:
            pechat['fit_zamera'] = h_fit                  # замер шёл по привязке выправленного листа (fit-g2.json) — рядом с привязкой итога
    perenos = ((out / 'overlay.png', ov / 'overlay.png', 'overlay.do-poiska.png'), (out / 'ink.json', ov / 'ink.json', 'ink.do-poiska.json'),
               (out / 'walls.csv', ov / 'walls.csv', 'walls.do-poiska.csv'))
    for src, dst, old in perenos:
        if dst.is_file() and not (ov / old).is_file():
            shutil.copy2(dst, ov / old)
        TP._kontrol('zamer-rezerv-' + dst.name)
        tmp = dst.with_name('.' + dst.name + '.tmp')
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
        TP._kontrol('zamer-fajl-' + dst.name)
    with contextlib.suppress(Exception):                # шапка кадра: vetka_fit пишет «привязка frame» — подписать, что это найденное положение (без поиска шапка vetka_fit остаётся как есть)
        if bez_poiska:
            raise LookupError('шапка без поиска не меняется')
        from PIL import Image, ImageDraw, ImageFont
        im = Image.open(ov / 'overlay.png').convert('RGB')
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, im.width, 21), fill=(255, 255, 255))
        fg = poisk['fit_g2']
        try:
            font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 14)
        except OSError:
            font = ImageFont.load_default()
        d.text((6, 4), 'привязка — найденное положение (поиск формы, лист выправлен); масштаб %.3f px/см; доля точек ≤3px %s; статус %s' % (
            float(fg['scale_px_per_unit_cm']), fg.get('inliers_share_le_3px'), kol.get('overlay_status')), fill=(0, 0, 0), font=font)
        tmp = ov / '.overlay.tmp.png'
        im.save(tmp)
        os.replace(tmp, ov / 'overlay.png')
    TP._kontrol('zamer-shapka')
    oj = opus / 'overlay.json'
    if oj.is_file() and not (opus / 'overlay.do-poiska.json').is_file():
        shutil.copy2(oj, opus / 'overlay.do-poiska.json')
    TP._kontrol('zamer-rezerv-overlay.json')
    zamer = {'plan': pc.name, 'plan_sha256': hashlib.sha256(pc.read_bytes()).hexdigest(), 'sheet': sheet2.name, 'sheet_sha256': hashlib.sha256(sheet2.read_bytes()).hexdigest(),
             'fit_sha256': hashlib.sha256(fitj.read_bytes()).hexdigest(), 'walls_csv_sha256': hashlib.sha256((ov / 'walls.csv').read_bytes()).hexdigest(),
             'ustarel': False, 'ot': ('привязка итога (fit-ruki/fit), поиск формы не принят, план после подтяжки' if bez_poiska else 'найденное положение (поиск формы), план после подтяжки')}
    _atomic(ov / 'zamer.json', json.dumps(zamer, ensure_ascii=False, indent=1) + '\n')
    TP._kontrol('zamer-fajl-zamer.json')
    _atomic(oj, json.dumps(dict(kol, privyazka=('привязка итога (поиск формы не принят)' if bez_poiska else 'найденное положение (поиск формы)'), zamer=zamer, **({SO.PECHAT: pechat} if pechat else {})),
                           ensure_ascii=False, indent=1, default=float) + '\n')   # последним: он — признак, что замер целиком обновлён
    TP._kontrol('zamer-fajl-overlay.json')


def _ustanovit_zamer(opus: Path, pc: Path, sheet2: Path, fitj: Path, out: Path, kol: dict, poisk: dict, sost: dict, bez_poiska: bool = False, list_zagr=None, gde: str = 'наложение') -> None:
    """T-20261206-21 Б: установка файлов замера — всё или ничего, НАСТОЯЩИМ переходом, а не серией `os.replace`, и ТОЛЬКО через общий установщик `try_polnyj.ustanovit_v_kopii` (T-20261206-19 ч.3):
    замок, подбор остатков, копия папки итога, наполнение копии (`_zamer_v_kopii`), один обмен `renameat2` (или запасной путь с честным окном). Своего замка, подбора остатков и обмена здесь нет.
    Входы замера (план, лист, привязка, мерки) берутся ИЗ КОПИИ — той, что встанет (хеши в `zamer.json` и печать — по её байтам, а не по тому, что лежало до копии; если другой установщик успел
    сменить `opus` между расчётом и замком, мерок в копии нет — наполнение падает, `opus` цел). `sost['zamer_bytes']` — байты `zamer.json`, как они легли в копию: по ним видно, что обмен состоялся.
    ИЗВЕСТНОЕ ОГРАНИЧЕНИЕ (владелец TG 3802, 06.12 19:03: в код — только видимое покупателю или портящее число; Astra 11, T-21Б-2): мерки (`overlay_po_poisku`) считаются ДО замка, а хеши плана, листа и
    привязки в `zamer.json` берутся из копии ПОСЛЕ — если план, лист или привязку изменить в окне между расчётом и установкой, замер встанет с новым хешем при старых мерках. Случай требует правки
    входов ВО ВРЕМЯ задания (зачётный прогон идёт на замороженном коде без правок) — не лечим, хеш входов до расчёта не снимается. «Обмен состоялся» определяется сверкой байтов `zamer.json`
    (`_zamer_stoit`), а не исключением `PosleObmena` общего установщика — по тому же правилу не делаем. Вернуть, если появятся правки входов во время задания (резерв: локальная ветка
    `T-20261206-21-hash-bak`, af4c138e5, на pakardev: хеши входов и мерок, 12 тестов)."""
    import try_polnyj as TP

    def v_kopii(p: Path, st: Path) -> Path:
        with contextlib.suppress(ValueError):
            return st / Path(p).relative_to(opus)
        return Path(p)

    def napolnit(st: Path, _put: str) -> None:
        _zamer_v_kopii(st, v_kopii(pc, st), v_kopii(sheet2, st), v_kopii(fitj, st), v_kopii(out, st), kol, poisk, bez_poiska=bez_poiska, list_zagr=list_zagr, gde=gde)
        sost['zamer_bytes'] = (st / 'overlay' / 'zamer.json').read_bytes()
    try:
        TP.ustanovit_v_kopii(opus, napolnit)
    except Exception:
        if not _zamer_stoit(opus, sost):
            raise                                               # до обмена: opus нетронут, замер — «не обновлён»
        # после обмена: новый комплект уже стоит целиком, поздний сбой (мусор, журнал, ярлык) его не отменяет


def _zamer_stoit(opus: Path, sost: dict) -> bool:
    """Новый замер уже на месте (обмен состоялся): `overlay/zamer.json` в `opus` — те же байты, что легли в копию."""
    with contextlib.suppress(Exception):
        return sost.get('zamer_bytes') is not None and (Path(opus) / 'overlay' / 'zamer.json').read_bytes() == sost['zamer_bytes']
    return False


def nalozhenie_poisk(ctx, pc: Path, poisk: dict) -> str | None:
    """T-20261206-16 Д1: один замер — все его файлы. `overlay.png`, `ink.json`, `walls.csv` (классы стен, их читает В3) и `opus/overlay.json` приходят из ОДНОГО вызова `overlay_po_poisku.py`
    (один план — `plan-clean.json` после подтяжки, один выправленный лист, одна привязка `fit-g2.json`), переносятся все или ни один; в `overlay/zamer.json` и в `overlay.json['zamer']` — хеши плана,
    листа, привязки и `walls.csv` этого замера. Не вышло — `overlay/zamer.json` = «устарел» с причиной (файлы прежние).  → None (обновлено) или строка причины."""
    return _perezamer(ctx, pc, poisk, False, 'после подтяжки, найденное положение')


def nalozhenie_itoga(ctx, pc: Path, sheet, fit: dict) -> str | None:
    """T-20261206-18-fix (Д2): поиск формы НЕ принят, а подтяжка/пластилин переписали `plan-clean.json` — замер итога (`overlay.json`, `overlay/walls.csv`, кадр, мерки) остался от плана ДО подтяжки, и загрузчик
    состояния справедливо говорит «замер старше входа» (на переигровке 10 листов — у каждого такого листа; второй проход не мог судить первый план). Источник чиним тут: тот же один замер (`overlay_po_poisku.py`:
    план после подтяжки, лист, привязка итога `fit-ruki.json`/`fit.json`, без подгонки), та же перезапись всего комплекта целиком с хешами и печатью `sostoyanie`, что у принятого поиска формы.
    Файлы поиска (`poisk-formy/`) не создаются — загрузчик иначе счёл бы поиск принятым. Не вышло — `overlay/zamer.json` = «устарел» с причиной, файлы прежние. → None (обновлено) или строка причины."""
    return _perezamer(ctx, pc, {'sheet2': str(sheet), 'fit_g2': fit}, True, 'после подтяжки, привязка итога')


def _perezamer(ctx, pc: Path, poisk: dict, bez_poiska: bool, kogda: str) -> str | None:
    """Один перемер итога с ценой во времени (совет 269, условие В): секунды — в `ctx.shagi['perezamer_itoga']` (повторы суммируются, строка «время шагов») и в журнал; потолок — `_zamer_timeout()`;
    не вышел или не уложился — `overlay/zamer.json` = «устарел» с причиной. → None (обновлено) или причина."""
    t0 = time.time()
    with zamer(ctx, 'perezamer_itoga'):
        why = _nalozhenie_poisk_telo(ctx, pc, poisk, bez_poiska=bez_poiska)
    if why:
        _zamer_ustarel(pc, why)
    log('перемер замера итога (%s): %.1f с, %s' % (kogda, time.time() - t0, 'не вышел: ' + why[:160] if why else 'обновлён'))
    return why


def _nalozhenie_poisk_telo(ctx, pc: Path, poisk: dict, bez_poiska: bool = False) -> str | None:
    """Кадр наложения `opus/overlay/overlay.png`, мерки `overlay/ink.json` и статус `opus/overlay.json` — по НАЙДЕННОМУ положению (поиск формы принят), а не по `fit.json`
    (T-20261202-6, дефект ч. 1, директор 08:58: у живого jOoZApvWoNh6i4wzmES2wA шапка «привязка fit», масштаб 1.516, проценты и «покрыто» — по старой привязке, хотя сайт и шаг 1 шли по `fit-poisk.json`).
    Считает `overlay_po_poisku.py` (`overlay_status`/`vetka_fit` снимка, привязка выправленного листа без подгонки) по плану ПОСЛЕ подтяжки (`pc`) и листу, выправленному найденной
    гомографией (`poisk['sheet2']`). Прежние файлы — рядом с суффиксом `.do-poiska` (один раз). fit.json/fit-ruki.json не трогаются; `walls.csv` — переписывается тем же замером (T-20261206-16 Д1, прежний — `walls.do-poiska.csv`).
    → None (обновлено) или строка причины (файлы прежние)."""
    gde = 'наложение итога по привязке итога (поиск формы не принят)' if bez_poiska else 'наложение по найденному положению'
    try:
        opus = pc.parent
        ov = opus / 'overlay'
        sheet2 = Path(str(poisk.get('sheet2') or ''))
        if not sheet2.is_file() or not poisk.get('fit_g2'):
            return '%s: нет %s или привязки' % (gde, 'листа' if bez_poiska else 'выправленного листа')
        rab = opus / ('zamer-itoga' if bez_poiska else 'poisk-formy')         # без поиска — НЕ `poisk-formy/` (его наличие загрузчик читает как «поиск принят»)
        rab.mkdir(parents=True, exist_ok=True)
        fitj = rab / ('fit-itoga.json' if bez_poiska else 'fit-g2.json')
        _atomic(fitj, json.dumps(poisk['fit_g2'], ensure_ascii=False, indent=1, default=float) + '\n')
        out = rab / 'nalozhenie'
        r = subprocess.run([ctx.py, '-B', '-I', str(HERE / 'overlay_po_poisku.py'), '--snap', str(ctx.vdir), '--plan', str(pc), '--sheet', str(sheet2), '--out', str(out),
                            '--fit', str(fitj)], capture_output=True, text=True, timeout=_zamer_timeout())
        if r.returncode != 0:
            return '%s: сбой rc=%d %s' % (gde, r.returncode, (r.stderr or r.stdout)[-200:].replace('\n', ' '))
        kol = json.loads(r.stdout.strip().splitlines()[-1])
        if kol.get('overlay_status') == 'не проверено':
            return '%s: не проверено (%s)' % (gde, kol.get('причина'))
        perenos = ((out / 'overlay.png', ov / 'overlay.png', 'overlay.do-poiska.png'), (out / 'ink.json', ov / 'ink.json', 'ink.do-poiska.json'),
                   (out / 'walls.csv', ov / 'walls.csv', 'walls.do-poiska.csv'))
        for src, _dst, _old in perenos:                     # все или ни один: нет любого файла замера — прежние остаются целиком (не новый кадр при старом walls.csv)
            if not src.is_file() or not src.stat().st_size:
                return '%s: нет %s' % (gde, src.name)
        list_zagr = None
        if bez_poiska:                                      # лист, который спросит загрузчик без поиска, — исходный лист покупателя (`try_vtoroj_prohod._list_pokupatelya`)
            import try_vtoroj_prohod as _VT
            list_zagr = _VT._list_pokupatelya(ctx)
        _ustanovit_zamer(opus, pc, sheet2, fitj, out, kol, poisk, {}, bez_poiska=bez_poiska, list_zagr=list_zagr, gde=gde)         # ВСЕ файлы замера — в копии под замком общего установщика, потом один обмен
        return None
    except _ZamerOtkaz as e:                                # замер не свой: файлы прежние, причина — в `overlay/zamer.json`
        return str(e)[:300]
    except Exception as e:  # noqa: BLE001 — кадр и мерка только для глаза: сбой не валит задание
        return '%s: %s: %s' % (gde, type(e).__name__, str(e)[:160])


PO_MESTU_RULES = HERE.parent / 'scout' / 'rules' / 'try-po-mestu.json'


def _povtor_po_mestu(ctx, plan_mesta: str, sheet2: str, fit_g2: dict | None) -> dict | None:
    """Повтор проверок по найденному положению (`try_polnyj.po_mestu`) с проверкой «снимок = репо». Не посчитано — строка в журнал и None."""
    try:
        import try_polnyj
        raznye = try_polnyj.snimok_ne_repo(ctx.vdir)
        if raznye:
            log('проверки по найденному положению: СТОП — снимок %s ≠ репо (%s): повтор не делается, остаются прежние; нужен свежий снимок' % (Path(ctx.vdir).name, ', '.join(raznye)))
            return None
        with zamer(ctx, 'po_mestu'):
            r = try_polnyj.po_mestu(ctx, plan_mesta, sheet2, fit_g2)
        if isinstance(r, str):
            log('проверки по найденному положению: %s — остаются прежние' % r)
            return None
        return r
    except Exception as e:  # noqa: BLE001 — повтор проверок не роняет задание
        log('проверки по найденному положению: сбой %s: %s — остаются прежние' % (type(e).__name__, str(e)[:160]))
        return None


def proverki_po_mestu(ctx, col: dict, pt: dict | None, switch: Path | None = None) -> None:
    """T-20261204-68 Б2 (совет 230): все проверки, зависящие от места, читают статус той привязки, по которой показан план. Только при принятом поиске формы
    (`pt['mesto']` из `podtyazhka_sten`): сторож («Нал», ворота П1–П3, «Ст», флажок площади — `try_polnyj.po_mestu`, план тот же, что в первый раз) повторяется по найденному
    положению: мерится план до подтяжки, под который искали место, и **только если по нему «легло»** (`try_polnyj.mesto_podtverzhdeno`, T-20261205-01; иначе остаётся вердикт первого прохода)
    `col['guard']`, `col['verdict']` заменяются — их берёт `human_guard`; замер места ДО подтяжки кладётся отдельно в `col['overlay_do_podtyazhki']` (с пометкой), а `col['overlay']` — замер
    ИТОГОВЫХ стен — ставит `zamer_posle_podtyazhki` (T-20261206-16 Д3: раньше этот замер подменял `col['overlay']`, и В3/целостность судили итог по плану до подтяжки). Шаги не переставлены. Выключатель
    `try-po-mestu.json#po_mestu.enabled` ВЫКЛ или поиска нет — ничего не читает, не пишет и `col` не трогает. Любой сбой — строка в журнал, проверки первого прохода остаются.
    Модули проверок в снимке не те, что в репо (`try_polnyj.snimok_ne_repo`, совет 237 § 3) — СТОП строкой в журнал: повтор не делается, а не считается старым кодом."""
    mesto = (pt or {}).get('mesto')
    if not mesto:
        return
    try:
        if json.loads(Path(switch or PO_MESTU_RULES).read_text(encoding='utf-8'))['po_mestu'].get('enabled') is not True:
            return
        r = _povtor_po_mestu(ctx, mesto['plan'], mesto['sheet2'], mesto['fit'])
        if r is None:
            return
        import try_polnyj
        if not try_polnyj.mesto_podtverzhdeno(r['overlay']):               # ворота (паспорт поиска, лист 009): место не подтверждено — вердикт первого прохода
            log('приёмка поиска формы: принят, но по найденному положению место «%s», не «легло» — остаётся вердикт первого прохода «%s» (по месту было бы «%s»), проверить глазом' % (
                r['overlay'].get('overlay_status'), col.get('verdict'), r['verdict']))
            return
        log('проверки по найденному положению: место «%s» → «%s», ярлык «%s» → «%s»' % (
            (col.get('overlay') or {}).get('overlay_status'), r['overlay'].get('overlay_status'), col.get('verdict'), r['verdict']))
        col.update(guard=r['guard'], verdict=r['verdict'],
                   overlay_do_podtyazhki=dict(r['overlay'], zamer_ot='план ДО подтяжки (под него искали место); не замер итоговых стен'))   # `col['overlay']` не трогаем (T-20261206-16 Д3)
    except Exception as e:  # noqa: BLE001 — повтор проверок не роняет задание
        log('проверки по найденному положению: сбой %s: %s — остаются прежние' % (type(e).__name__, str(e)[:160]))


def zamer_posle_podtyazhki(ctx, col: dict, pt: dict | None) -> None:
    """T-20261206-16 Д3: `col['overlay']` — только замер ИТОГОВЫХ стен (план после подтяжки). Поиск формы принят и `nalozhenie_poisk` перемерил (план после подтяжки, выправленный лист, привязка найденного
    положения; `opus/overlay.json` и `overlay/walls.csv` — из одного вызова, с хешами в `overlay.json['zamer']`) → `col['overlay']` = этот замер, если хеш плана и `walls.csv` в нём совпадают с тем,
    что на диске. Не вышло или хеши разошлись → `col['overlay']` остаётся прежним, но с `ustarel: True` и `ustarel_prichina` (не «не проверено»: решение В3/замены за него не меняется молча);
    замер места ДО подтяжки — в `col['overlay_do_podtyazhki']` (`proverki_po_mestu`). Поиска нет — ничего не трогает (замер, как раньше, от `collect`)."""
    z = (pt or {}).get('zamer')
    if not z:
        return
    prichina = z.get('prichina') or 'перемер не вышел'
    try:
        if z.get('ok'):
            opus = Path(col['plan']).parent
            ov = json.loads((opus / 'overlay.json').read_text(encoding='utf-8'))
            zm = ov.get('zamer') or {}
            sha_plana = hashlib.sha256(Path(col['plan']).read_bytes()).hexdigest()
            sha_sten = hashlib.sha256((opus / 'overlay' / 'walls.csv').read_bytes()).hexdigest()
            if zm.get('plan_sha256') == sha_plana and zm.get('walls_csv_sha256') == sha_sten:
                col['overlay'] = ov
                log('замер наложения: итоговые стены (план после подтяжки, %s) — статус «%s», walls.csv и overlay.json от одного замера' % (
                    'привязка итога, поиск формы не принят' if (pt or {}).get('mesto') is None else 'найденное положение', ov.get('overlay_status')))
                return
            prichina = 'замер от другого плана или walls.csv изменён после замера (хеш плана %s…, в замере %s…)' % (sha_plana[:8], str(zm.get('plan_sha256'))[:8])
    except Exception as e:  # noqa: BLE001 — замер для проверок: сбой = «устарел», задание не роняем
        prichina = 'замер не прочитан: %s: %s' % (type(e).__name__, str(e)[:120])
    col['overlay'] = dict(col.get('overlay') or {}, ustarel=True, ustarel_prichina=prichina)
    log('замер наложения УСТАРЕЛ (%s): overlay.json и walls.csv — от плана до подтяжки; в проверках помечено' % prichina)


def _sha_plana(plan) -> str | None:
    try:
        return hashlib.sha256(Path(plan).read_bytes()).hexdigest()
    except OSError:
        return None


def _zamer_ot_plana(pc: Path, sha_now: str) -> bool:
    """Замер итога (`opus/overlay.json`) посчитан по ЭТОМУ плану? Есть хеш плана в замере (`overlay.json['zamer']`, пишет `_nalozhenie_poisk_telo`) — сверка по нему; нет (замер `collect`, до всех правок
    плана) — по времени: план не новее замера. Нет самого замера — считаем, что от плана (нечего перемерять: проверки скажут «не проверено» сами)."""
    oj = pc.parent / 'overlay.json'
    try:
        zm = (json.loads(oj.read_text(encoding='utf-8')) or {}).get('zamer') or {}
        if zm.get('plan_sha256'):
            return zm['plan_sha256'] == sha_now and zm.get('ustarel') is not True
        if pc.stat().st_mtime <= oj.stat().st_mtime:
            return True
        do_pravil = pc.with_name('plan-clean.do-pravil.json')      # замер `collect` мерил план ДО правил: план теми же байтами (перезапись без изменений) — замер его, перемер не нужен (совет 269 п. 6)
        return do_pravil.is_file() and do_pravil.read_bytes() == pc.read_bytes()
    except (OSError, ValueError, AttributeError):
        return True


def zamer_posle_okon(ctx, col: dict, pt: dict | None, ruki: dict | None) -> None:
    """T-20261206-18-fix п. 2: `plan-clean.json` переписан ПОСЛЕ замера итога (правила плана, правки человека; шаг «окна по ряду», из-за которого это завели, убран 17.12.2026, механизм общий) — на переигровке замер оказывался «от другого плана» (хеш плана ≠ записанный)
    даже при исправном перемере после подтяжки. План изменился (хеш до ≠ после) — замер итога делается заново по итоговому плану ТЕМ ЖЕ листом и привязкой, что и после подтяжки (`pt['zamer']`: найденное
    положение или привязка итога); нет такого замера (подтяжка выкл или план не менялся) — по привязке итога `_fit_posle_pravok` и листу сборки. Не вышло — замер помечен устаревшим с причиной
    (не годный замер не подсовывается). План не менялся — ничего не делает."""
    pc = Path(col['plan'])
    sha_now = _sha_plana(pc)
    if sha_now is None or _zamer_ot_plana(pc, sha_now):
        return
    z = (pt or {}).get('zamer')
    try:
        if z and z.get('list') and z.get('fit'):
            sheet, fit, bez = Path(z['list']), z['fit'], bool(z.get('bez_poiska'))
        elif z:                                              # перемер после подтяжки не вышел — этот шаг его не чинит: остаётся «устарел» с прежней причиной
            return
        else:
            fp = _fit_posle_pravok(col, ruki)
            sheet, fit, bez = Path(getattr(ctx, 'sheet', None) or Path(ctx.wd) / 'sheet.png'), json.loads(fp.read_text(encoding='utf-8')), True
        why = _perezamer(ctx, pc, {'sheet2': str(sheet), 'fit_g2': fit}, bez, 'после правки плана')
    except Exception as e:  # noqa: BLE001 — перемер только для проверок: сбой = «устарел»
        why = 'замер после окон не вышел: %s: %s' % (type(e).__name__, str(e)[:120])
        _zamer_ustarel(pc, why)
    zamer_posle_podtyazhki(ctx, col, {'zamer': {'ok': why is None, 'prichina': why}, 'mesto': (pt or {}).get('mesto')})


def izgib_lista_pole(pt: dict | None) -> dict | None:
    """признак листа «изгиб» (владелец TG 3149: изгиб не лечим, нужна детекция; подсказку человеку — после макета) из сводки подтяжки `podtyazhka_sten`
    → поле итога `etazhi.izgib` {sten — стен легло только по кускам, progibCm — наибольший прогиб дуги, est — изгиб по порогам podtyazhka.json izgib_*;
    soosnyeCm/soosnyePary/soosnyeSteny/soosnyeEst — «соосные разошлись»}; каждая часть — своим выключателем (izgib_lista, izgib_soosnye);
    признака нет (подтяжка выкл/сбой, оба выключены) — None, поля нет."""
    iz = ((pt or {}).get('svodka') or {}).get('izgib')
    if not iz:
        return None
    v = {}
    if 'sten' in iz:
        v.update(sten=int(iz['sten']), progibCm=float(iz['progib_cm']), est=bool(iz['est']))
    if 'soosnye_cm' in iz:
        v.update(soosnyeCm=float(iz['soosnye_cm']), soosnyePary=int(iz['soosnye_pary']), soosnyeSteny=[str(x) for x in iz['soosnye_steny']][:2],
                 soosnyeEst=bool(iz['soosnye_est']))
    return v or None


FLAG_LIST_3D = 'sheet_3d'                                     # флаг итога → `D.trial.flags`: тур показывает загрузившему полосу «загрузите 2D-план»


def list_3d(wd) -> bool:
    """Лист — 3D-картинка вместо плана по голосу читателя (`<задание>/komnaty.json → chitatel_plan.kind`; на 94 листах прогона 100 совпал с глазом 14 из 14,
    ложных 0 из 80 — T-20261204-23). Не прочиталось (нет файла, не JSON, нет поля) — False: всё как без признака. try-mesto-plana-01 Ш0б."""
    try:
        return json.loads((Path(wd) / KOMNATY_FAJL).read_text(encoding='utf-8'))['chitatel_plan']['kind'] == 'render_3d'
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _podgonka_mod():
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    import podgonka
    return podgonka


ZAMER_CHISLA = ('на_линии', 'на_линии_по_граням', 'покрыто', 'покрыто_в_зоне', 'доля_точек_3px')


def zamer_ne_izmeren(col: dict, prichina: str, status: str = 'не легло') -> None:
    """Привязка вырождена — сырые доли замера («на линии» 1,0 у точки) не числа: в `opus/overlay.json` и `col['overlay']` они None с пометкой `ne_izmereno`,
    шапка кадра `overlay/overlay.png` переписана (T-20261207-02, п. 3). Весь комплект замера — «не измерено»: `overlay/zamer.json` = устарел, а стены и мерки прежнего
    положения (`walls.csv`, `ink.json`) переименованы в `*.do-tochki.*` — под своими именами их никто не прочтёт. status: 'не легло' — другой привязки нет,
    'не проверено' — привязка заменена, а замера по ней нет. Свой сбой — строка в журнал."""
    tekst = 'привязка вырождена (%s) — «на линии» не измерено' % prichina
    metka = dict({k: None for k in ZAMER_CHISLA}, overlay_status=status, ne_izmereno=tekst)
    try:
        opus = Path(col['plan']).parent
        _zamer_ustarel(Path(col['plan']), tekst)
        for imya in ('walls.csv', 'ink.json'):
            p = opus / 'overlay' / imya
            if p.is_file():
                os.replace(p, p.with_name('%s.do-tochki%s' % (p.stem, p.suffix)))
        oj = opus / 'overlay.json'
        if oj.is_file():
            col['overlay'] = dict(json.loads(oj.read_text(encoding='utf-8')), **metka)
            _atomic(oj, json.dumps(col['overlay'], ensure_ascii=False, indent=1) + '\n')
        else:
            col['overlay'] = dict(col.get('overlay') or {}, **metka)
        png = opus / 'overlay' / 'overlay.png'
        if png.is_file():
            from PIL import Image, ImageDraw, ImageFont
            with Image.open(png) as src:
                im = src.convert('RGB')
            d = ImageDraw.Draw(im)
            d.rectangle((0, 0, im.width, 73), fill=(255, 255, 255))           # три строки шапки vetka_fit: 22 × 3 + 8
            try:
                font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 14)
            except OSError:
                font = ImageFont.load_default()
            d.text((6, 4), 'привязка вырождена', fill=(200, 0, 0), font=font)
            d.text((6, 26), '«на линии» не измерено', fill=(200, 0, 0), font=font)
            tmp = png.with_name('.overlay.tmp.png')
            im.save(tmp)
            os.replace(tmp, png)
    except Exception as e:  # noqa: BLE001 — пометка замера не роняет задание
        log(f'замер при вырожденной привязке не помечен — {type(e).__name__}: {e}')


def kadr_bez_zamera(ctx, col: dict) -> None:
    """Привязка заменена, а замера по ней нет: `overlay/overlay.png` — лист и план по ПОКАЗАННОМУ положению (рисовалка кадра проверки), без чисел. Сбой — строка в журнал."""
    try:
        import cv2
        import kadr_proverki as KP
        pc = Path(col['plan'])
        opus = pc.parent
        fit, imya = KP.itog_fit(opus)
        poisk = None
        with contextlib.suppress(OSError, ValueError):
            poisk = json.loads((opus / 'overlay' / 'fit-poisk.json').read_text(encoding='utf-8'))
        sheet = cv2.imread(str(ctx.sheet), cv2.IMREAD_COLOR)
        big = KP.narisovat(sheet, json.loads(pc.read_text(encoding='utf-8')), fit, 'sheet frame replaced | on-line share: not measured', poisk=poisk, fit_name=imya or 'fit.json')
        tmp = opus / 'overlay' / '.overlay.tmp.png'
        if cv2.imwrite(str(tmp), big):
            os.replace(tmp, opus / 'overlay' / 'overlay.png')
    except Exception as e:  # noqa: BLE001 — кадр только для глаза
        log(f'кадр наложения после замены привязки: {type(e).__name__}: {e}')


def privyazka_v_komplekt(ctx, col: dict, ruki: dict | None, nf: dict) -> None:
    """`overlay/fit.json` ставил план точкой, а показан он по другой привязке `nf` (вторая подгонка — здесь или раньше, в `plan_po_rukam`): привязка ИТОГА теперь `nf`
    (T-20261207-02 ц. 2, приёмка Astra 28: панели меняли, а загрузчик, В3 и второй проход читали прежние файлы). `overlay/fit-ruki.json` = она; `overlay/fit.json` = она же
    для плана ДО шага А (масштаб × k журнала) — обычная связь «fit-ruki = fit / k», поэтому все читатели `col['fit']` и журнала правок видят показанное положение. Прежние —
    `*.do-tochki.json`. Замера по `nf` (хеш в печати) ещё нет — весь комплект заново тем же замерщиком, что после подтяжки (`nalozhenie_itoga`); не вышел — «не измерено»."""
    ovd = Path(col['fit']).parent
    zh = (ruki or {}).get('zh')
    k = float((zh or {}).get('k') or 1.0)
    for imya, fit in (('fit.json', dict(nf, scale_px_per_unit_cm=nf['scale_px_per_unit_cm'] * k)), ('fit-ruki.json', nf)):
        p = ovd / imya
        bak = p.with_name(p.stem + '.do-tochki.json')
        if p.is_file() and not bak.exists():
            shutil.copyfile(p, bak)
        _atomic(p, json.dumps(fit, ensure_ascii=False, indent=1) + '\n')
    if zh is not None:
        ruki['fit'] = ovd / 'fit-ruki.json'
        zh.pop('fit_baza', None)                            # в fit.json уже она — починки «в памяти» в журнале не остаётся
        _atomic(Path(ctx.wd) / 'ruki.json', json.dumps(zh, ensure_ascii=False, indent=1) + '\n')
    import try_vtoroj_prohod as VT
    zhurnal = Path(ctx.wd) / 'ruki.json'
    S = VT._sostoyanie().zagruzit(Path(col['plan']).parent, list_ishodnyj=VT._list_pokupatelya(ctx), zhurnal=zhurnal if zhurnal.is_file() else None)
    if S.zamer.izmereno and S.zamer.osnovanie == 'hesh' and not (col.get('overlay') or {}).get('ustarel'):
        col['overlay'] = S.zamer.overlay                    # подтяжка уже перемерила по этой привязке (в том числе по найденному положению) — его и берём
    else:
        zamer_ne_izmeren(col, 'заменена, замера по новой ещё нет', 'не проверено')    # сначала метка: любой обрыв дальше оставляет «не измерено», а не числа точки
        why = 'принят поиск формы, а замера по его положению нет' if S.poisk_prinyat else nalozhenie_itoga(ctx, Path(col['plan']), ctx.sheet, nf)
        zamer_posle_podtyazhki(ctx, col, {'zamer': {'ok': why is None, 'prichina': why}})
        if why or (col.get('overlay') or {}).get('ustarel'):
            zamer_ne_izmeren(col, 'заменена, а замер по новой не вышел: %s' % (why or col['overlay'].get('ustarel_prichina')), 'не проверено')
            kadr_bez_zamera(ctx, col)
    with contextlib.suppress(Exception):                    # кадр проверки рисовали по прежней привязке — заново по той же, что показана
        import kadr_proverki
        pochemu = kadr_proverki.zapisat(Path(col['plan']).parent, Path(ctx.run), ctx.sid)
        if pochemu:
            log(pochemu)


def privyazka_ne_tochka(ctx, col: dict, res: dict, fit_path, ruki: dict | None = None) -> None:
    """Рамка листа в ответе ставит план точкой (`etazhi/podgonka.py`, пороги `rules/privyazka_tochka.json`): замер — «не измерено», привязка — другая, если есть
    (поиск формы / вторая подгонка). Вторая подгонка — здесь или уже в `plan_po_rukam` — комплект привязки и замера по ней (`privyazka_v_komplekt`); рамка по поиску формы —
    замер прежней привязки не годится, «не измерено». Не вышло — панели как есть, а `run_job` такой ответ не отдаст (`otkaz_pri_tochke`)."""
    menyaem = False                                         # привязку начали менять: сбой дальше обязан оставить «не измерено», а не числа прежней
    try:
        PG = _podgonka_mod()
        bylo = PG.tochka_v_rezultate(res, ctx.sheet)
        if bylo:
            log('привязка не принята: ' + bylo['prichina'])
            zamer_ne_izmeren(col, bylo['prichina'])
        fit = json.loads(Path(fit_path).read_text(encoding='utf-8')) if fit_path else None
        vyshlo: dict = {}
        kak = PG.perepriviazat(res, _plan_json(col['plan']), fit, ctx.sheet, vyshlo)
        if kak:
            log('привязка заменена: ' + kak)
        if vyshlo.get('fit'):
            menyaem = True
            privyazka_v_komplekt(ctx, col, ruki, vyshlo['fit'])
        elif kak:                                           # поиск формы: панели показаны по `h`, а x0/y0/pxPerCm и замер — от точки
            zamer_ne_izmeren(col, 'рамка листа взята по поиску формы, замера по этому положению нет', 'не проверено')
            kadr_bez_zamera(ctx, col)
        elif not bylo and col.get('fit') and PG.tochka_po_fit(res, json.loads(Path(col['fit']).read_text(encoding='utf-8')), ctx.sheet):
            log('привязка overlay/fit.json ставила план точкой, показан по починенной — комплект замера по ней')
            menyaem = True
            privyazka_v_komplekt(ctx, col, ruki, fit)
    except Exception as e:  # noqa: BLE001 — сбой самой проверки задание не роняет: итог судит `otkaz_pri_tochke`
        log(f'проверка «план-точка»: {type(e).__name__}: {e}')
        if menyaem:
            zamer_ne_izmeren(col, 'замена привязки оборвалась: %s' % type(e).__name__, 'не проверено')


def otkaz_pri_tochke(ctx, res: dict) -> None:
    """Последняя проверка конечного ответа (после второго прохода): план точкой на листе готовым не отдаётся — отказ `no_plan` («план не распознан»)."""
    v = _podgonka_mod().tochka_v_rezultate(res, ctx.sheet)
    if v:
        raise EtazhiError('no_plan', False, 'etazhi: план не распознан — привязка к листу вырождена (%s), другой привязки нет' % v['prichina'])


def build_result(ctx: Ctx, col: dict, l5: dict | None, person: dict | None = None, now: float | None = None) -> dict:
    """Ответ Этажей → `floorplanResult` для сайта: переходник снимка + масштаб по площадям + строка итога (`etazhi`) + превью листа и рамка панели
    (вкладка «План квартиры»). Размеры ответа не пересчитываются — кроме цифр человека из таблицы (`plan_po_rukam`): масштаб и сторож — по плану ДО них."""
    import listing
    import pipeline
    with zamer(ctx, 'plan_po_pravilam'):
        potolok = plan_po_pravilam(ctx, col, l5)        # до переходника: он и кнопка 3D берут уже очищенный plan-clean.json
    with zamer(ctx, 'plan_po_rukam'):
        ruki = plan_po_rukam(ctx, col)
    with zamer(ctx, 'tolshchina'):
        tolshchina_po_pikselyam(ctx, col, ruki)         # толщина стен по пикселям листа (свой try, выключатель steny.json; выкл — ничего не трогает)
    with zamer(ctx, 'proemy'):
        pl = proemy_po_listu(ctx, col, ruki, l5)  # арка ≠ дверь, сторона открывания, сторож балкона (T-20261202-1; выключатели proemy_lista.json) — после толщины, ДО подтяжки
    with zamer(ctx, 'podtyazhka'):
        pt = podtyazhka_sten(ctx, col, ruki)      # стены к линиям листа (А/Б, выключатели podtyazhka.json; выкл — ничего не трогает; до масштаба по площадям); поиск формы — свой замер внутри
    proverki_po_mestu(ctx, col, pt)                   # поиск принят — проверки, зависящие от места, заново по найденному положению (Б2; выключатель try-po-mestu.json ВЫКЛ)
    zamer_posle_podtyazhki(ctx, col, pt)                # col['overlay'] — замер итоговых стен после подтяжки (или помечен устаревшим); до подтяжки — col['overlay_do_podtyazhki'] (Д3)
    zamer_posle_okon(ctx, col, pt, ruki)                # план после замера переписан (правила, правки человека) — замер итога заново по итоговому плану (T-20261206-18-fix п. 2)
    with zamer(ctx, 'perehodnik'):
        res = to_result(ctx, dict(col, plan=ruki['do']) if ruki and ruki['do'] else col, 'not_verified')   # масштаб — по плану до правок человека
    kv_obsh = obshchaya_dlya_masshtaba(ctx.wd)         # несколько квартир: общая объявления чужая — масштаб от общей взятой квартиры (директор router 30.11)
    tekst = ('Общая площадь %s м²' % _m2(kv_obsh)) if kv_obsh else tekst_dlya_chisla(ctx, listing.total_area)
    sc = decide_scale(res, l5, tekst, person, plan=_plan_json(ruki['do'] if ruki and ruki['do'] else col['plan']))
    if ruki:
        ruki['zh']['decide_scale'] = {k: sc.get(k) for k in ('status', 'areaM2', 'areaSrc', 'lin', 'flags', 'dev', 'drawnM2', 'tier')}
        if ruki['do'] or ruki['zh'].get('fit_baza'):    # план изменён правками (и fit после шага А) или привязка починена: переходник ещё раз — по ним (страница = тот же fit, что у замера)
            with zamer(ctx, 'perehodnik'):
                res = to_result(ctx, dict(col, fit=ruki['fit']), 'not_verified')
        if 'scale_po_cheloveku' in (ruki['zh'].get('flagi') or []):    # шаг А по цифрам человека: план в его масштабе (ответ 99 «что остаётся честным»)
            tot = (ruki['zh'].get('obshchaya') or {}).get('znach')
            sc = dict(sc, status='area', areaM2=tot or sc.get('areaM2'), areaSrc='person', flags=list(sc['flags']) + ['scale_po_cheloveku'])
        _atomic(Path(ctx.wd) / 'ruki.json', json.dumps(ruki['zh'], ensure_ascii=False, indent=1) + '\n')
        res = ruki_v_result(res, ruki)
    privyazka_ne_tochka(ctx, col, res, ruki['fit'] if ruki and (ruki['do'] or ruki['zh'].get('fit_baza')) else col['fit'], ruki)   # тот же fit, что у переходника; план-точка на листе (T-20261207-02): другая привязка с замером по ней — до превью листа, имён комнат и второго прохода
    korobki_v_result(res, col)                                  # мебель из ответа нейросети коробками на плане 2D (serye-korobki-01; выключатель try-korobki.json, выкл — ничего)
    ploshchadi_v_result(res, col)                               # метка «~» у площадей без подписи на листе (выключатель metka_v_itoge, с 12.12 вкл)
    ploshchadi_iz_obshchej(res, ctx.wd, sc.get('tier'))         # примерные из общей человека (выключатель iz_obshchej, с 18.12 включён); после масштаба и метки; повтор — в конце run_job
    proemy_v_result(res, col, pl)                               # сторона открывания дверей плана → `openings[].swing` итога (тур ставит створку и петли как на листе / по правилу)
    res['scale'] = {'status': sc['status'], 'ppm': None, 'inliers': 0, 'n': 0}
    if sc.get('areaM2'):
        res['scale']['areaM2'] = round(float(sc['areaM2']), 1)
        res['scale']['areaSrc'] = sc['areaSrc']
    if sc.get('dev') is not None:                                   # «погрешность планировки N %»: площадь внутри стен против опоры; для строки итога и страницы проверки
        res['scale']['devPct'] = int(round(float(sc['dev']) * 100))
        res['scale']['drawnM2'] = sc['drawnM2']
        res['scale']['tier'] = sc['tier']
    isp = ispravleno_kodom(col)                                 # что код исправил в плане (дверь балкона) — флаг и служебная строка «Исправлено кодом»
    res['flags'] = list(dict.fromkeys(res.get('flags', []) + sc['flags'] + ['etazhi_reader'] + okna_balkona_flag(col) + (['dver_balkona_kodom'] if isp else []) + proemy_flagi(pl)))
    guard = human_guard(col['verdict'], col['guard'])
    if not col['fit']:
        res['flags'].append('etazhi_no_fit')
    if list_3d(ctx.wd):
        res['flags'].append(FLAG_LIST_3D)
    res['costUsd'] = round(labels5_usd(ctx) + labels6_usd(ctx), 6)
    res['timings'] = {k: float(v) for k, v in ctx.t.items() if isinstance(v, (int, float)) and k != 'agent_t0'}
    res['etazhi'] = {
        'reader': 'etazhi',
        'snapshot': snap_dlya_result(ctx.snap),
        'verdict': guard['state'], 'verdictText': guard['text'], 'rules': guard['rules'],
        'scale': {'status': sc['status'], 'lin': sc['lin']},
        'sheetSha': sha_file(ctx.sheet)[:16],
        'readAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() if now is None else now)),
    }
    import try_effort
    ef = try_effort.stroka(ctx.effort or try_effort.read(ctx))                        # уровень размышления агента и почему (служебная строка страницы проверки); агента не было — поля нет
    if ef:
        res['etazhi']['effort'] = ef
    lista = lista_dlya_modeli(ctx)                              # что сделали с картинкой для модели (увеличение/проходы/контраст) — служебная строка Э4; прежний раннер — поля нет
    if lista:
        res['etazhi']['lista'] = lista
    if isp:                                                     # «Исправлено кодом: дверь на балкон добавлена справа/слева от окна (не было ни одной)» — служебный режим Э4; нет правок — поля нет
        res['etazhi']['ispravleno'] = isp
    cel = celostnost_plana(col)                                 # «Целостность плана: …» — служебный режим; не флаг, не сторож, не вердикт; выключатель rules/celostnost.json — поля нет
    if cel:
        res['etazhi']['celostnost'] = cel
    iz = izgib_lista_pole(pt)                                   # признак листа «изгиб» (TG 3149) — служебное поле, текста человеку нет; подтяжка выкл / izgib_lista false — поля нет
    if iz:
        res['etazhi']['izgib'] = iz
    # кнопки «Задание» владельцу: сервер вынимает при приёме (repo-zadaniya.splitResult)
    zad = [z for z in (zadanie_labels(ctx), zadanie_reader(ctx)) if z]
    if zad:
        res['etazhi']['zadaniya'] = zad
    pipeline.add_preview(res, ctx.sheet, ctx.wd)
    res = pipeline.apply_ceiling(res, potolok)
    # имена комнат итога — из номеров (одно имя с Э2 и листом с кружками): ДО спален — правило спален смотрит на вид имени, не на номер
    plan_do_pravok = ruki['do'] if ruki and ruki['do'] else col['plan']
    with zamer(ctx, 'imena'):
        nomera_v_result(ctx, res, plan_do_pravok, col['fit'])   # план до правок человека, если они есть
        dk_v_result(ctx, res, plan_do_pravok, col['fit'])      # ДК — своим вызовом, не зависит от номеров комнат (совет 115 § ❗)
    return res


# ── процесс-задание ────────────────────────────────────────────────────────────────────────────────────────────

def run_job(a, chain=None) -> int:
    """То же, что `pipeline.job_main`: файлы выхода те же. `chain` — подмена шагов (тесты: агент по подписке в тестах и CI не зовётся)."""
    with contextlib.suppress(Exception): __import__('try_polnyj').start_zadaniya('try_etazhi.run_job', a.workdir, getattr(a, 'phase', None), getattr(a, 'job_id', None))   # T-20261206-19 ч.2: снимок кода/правил для паспорта — при СТАРТЕ задания (не позже)
    import pipeline
    t_job = time.time()
    W = Path(a.workdir)
    W.mkdir(parents=True, exist_ok=True)

    def stage(s):
        _atomic(W / 'stage', s)

    def spent(usd):
        _atomic(W / 'spent', f'{float(usd):.6f}')
    chain = chain or {}
    phase = getattr(a, 'phase', None) or 'all'
    ctx = None
    try:
        if phase not in PHASES:
            raise EtazhiError('pipeline_error', False, f'etazhi: фаза {phase!r} — ждали {"|".join(PHASES)}')
        if a.cache_only:
            raise EtazhiError('pipeline_error', False, 'etazhi: пересчёт по кэшу на этом пути не поддержан (воркер пересборки при etazhi не берёт)')
        stage('raster')
        snap = chain.get('snapshot', resolve_snapshot)(a.snap or os.environ.get('TRIAL_ETAZHI_SNAP') or None)
        log(f'снимок {snap["name"]} · {snap["files"]} файлов сошлись · SHA256SUMS {snap["sums_sha"][:12]}…')
        sheet, source, flags = pipeline.prepare(Path(a.input), a.mime, W)
        listing_text = Path(a.listing_file).read_text(errors='replace') if a.listing_file else ''
        py = os.path.expanduser(os.environ.get('TRIAL_ETAZHI_PY') or READER_PY_DEFAULT)
        if not os.path.exists(py):
            py = sys.executable
        timeout = float(os.environ.get('TRIAL_ETAZHI_TIMEOUT_S') or 2400)
        ctx = Ctx(W, snap, a.job_id, sheet, listing_text, stage, timeout, py, slot=not a.no_slot,
                  runs_base=Path(os.path.expanduser(a.runs_dir)) if a.runs_dir else None,
                  sajt_text=Path(a.sajt_file).read_text(errors='replace') if getattr(a, 'sajt_file', None) else '')
        ctx.partner = bool(getattr(a, 'partner', False))
        if ctx.sajt_text:
            log(f'объявление с сайта по ссылке ({len(ctx.sajt_text)} зн.): в таблицу столбцом «объявление», без модели разбора')
        prepare_plans(ctx)
        if PZ.vkl():                                        # повтор записи стенда (Z101): ответы v17 — в папку задания байт в байт ДО первого шага; нет записи — отказ
            ctx.povtor_vhod = Path(a.input)
            pz = povtor_polozhit(ctx)
            ist = pz['istochnik']
            log(f'повтор записи стенда: лист {ist.get("id")} ({ist.get("list")}), задание v17 {ist.get("job")}; положено {len(pz["polozheno"])} файлов '
                'байт в байт; нейросеть не зовётся, денег 0')
        stage('labels')                                     # читается: подписи листа (один вызов) и агент
        import komnaty_tablica as KT
        mode = ocr_mode(phase)
        if mode == 'fon':                                   # OCR (только подсветка) — фоновым процессом с самого начала фазы; таблица его не ждёт
            spawn = chain.get('sverka_spawn') or (spawn_sverka if 'labels5' not in chain else None)   # подменён читатель (тест, проба) — фон не зовём без явной подмены
            need = KT.rules().get('proverka_ocr') and _komnaty_ocr(ctx, False) is None and ocr_ready()
            if not (need and spawn and spawn(ctx, a)):
                mode = 'kesh'                               # в кэше уже есть / OCR выключен или не установлен / фон не запустился — без пометки «сверяем»
        # подменён читатель labels5 (тест, проба) — платный labels6-try тоже не зовём, пока его не подменили явно (`chain['labels6']`)
        l6fn = chain.get('labels6') or (_komnaty_labels6 if 'labels5' not in chain else (lambda _c: None))
        box: dict = {}

        def _l6():
            t6 = time.time()
            try:
                box['l6'] = gemini_podskazka(l6fn, ctx, 'labels6-try')
            except Exception as e:  # noqa: BLE001 — сбой читателя таблицы разбирает komnaty_step (строка в журнал, чтение идёт дальше)
                box['err'] = e
            box['t'] = round(time.time() - t6, 1)
        th = threading.Thread(target=_l6, daemon=True)      # читатели labels5 и labels6-try независимы (оба — по листу) — идут параллельно
        th.start()
        l5 = gemini_podskazka(chain.get('labels5', labels5_step), ctx, 'labels5')
        th.join()
        ctx.t['labels6'] = box.get('t')                     # журнал: оба читателя шли рядом — до таблицы ≈ max(labels5, labels6), не сумма
        spent(labels5_usd(ctx))
        if l5 is not None and os.environ.get('TRIAL_ETAZHI_ASK') == '1':
            write_ask(W, sheet, l5)                         # экран площадей — по включению (числа человека ждут пересчёта, он на этом пути не подключён)
        tab = None
        if l5 is not None:                                  # таблица комнат (ход А, этап 1а): читатель labels6-try → komnaty.json; сбой не роняет чтение

            def l6(_c):
                if 'err' in box:
                    raise box['err']
                return box.get('l6')
            tab = chain.get('komnaty', komnaty_step)(ctx, l5, l6, ocr=mode)
            spent(labels5_usd(ctx) + labels6_usd(ctx))
        np_ = (tab.get('ne_plan') if isinstance(tab, dict) else None) or {}
        if np_.get('otkaz'):                                # T-try-ne-plan: два голоса — «не план». Машина рендера и Opus до слова человека не нужны
            log(f'не план: отказ ({np_.get("put")}) — {"; ".join(np_.get("zhurnal") or [])}')
            if phase == 'all' or (phase == 'komnaty' and ctx.partner):   # партнёру экрана отказа нет — сразу not_plan, лимит возвращается (TG 4851)
                raise EtazhiError('not_plan', False, f'etazhi: не план ({np_.get("put")}): {(np_.get("kod") or {}).get("why", "")[:120]}')
            if phase == 'build':                            # человек нажал «Всё равно попробовать» — один раз на задание, дальше обычный путь; в журнал
                try:
                    j = json.loads((W / NE_PLAN_ZHURNAL).read_text(encoding='utf-8'))
                    _atomic(W / NE_PLAN_ZHURNAL, json.dumps({**j, 'poprobyval': True, 'itog': 'не план, попробовал'}, ensure_ascii=False))
                except (OSError, ValueError):
                    pass
                log('не план, попробовал: человек выбрал «Всё равно попробовать» — читаем как обычно')
        if phase == 'komnaty':                              # С1: экран Э2 и ЖДЁМ «Далее» человека — агент не зовётся (TG 1961)
            doc = sverka_doc(tab if isinstance(tab, dict) else None)    # при отказе в документе поле refusal (sverka_doc)
            doc = s_variantami(doc, getattr(ctx, 'varianty', None))     # несколько квартир — экран каждой для переключателя (§ 3.4)
            zl = zadanie_labels(ctx)
            if zl:                                          # кнопка «Задание» у Gemini на Э2: сервер вынимает при приёме (repo-zadaniya.splitDoc)
                doc['zadaniya'] = [zl]
            _atomic(W / EKRAN_FILE, json.dumps(doc, ensure_ascii=False))
            if ctx.vhod is not None:                        # вход фоновой сверки — ПОСЛЕ экрана: сверка не перезапишет свежую подсветку старым экраном
                _atomic(W / VHOD_FILE, json.dumps(ctx.vhod, ensure_ascii=False))
            ctx.t['do_tablicy'] = round(time.time() - t_job, 1)
            if isinstance(tab, dict) and not np_.get('otkaz'):  # T-20261202-8: агент фоном — пока человек смотрит таблицу (за выключателем TRIAL_AGENT_FON, по умолчанию выкл; «не план» — без фона)
                fon_spawn = chain.get('agent_fon_spawn') or (spawn_agent_fon if 'labels5' not in chain and 'agent' not in chain else None)
                if fon_spawn:
                    try:
                        with zamer(ctx, 'fon_zapusk'):
                            fon_spawn(ctx, a)
                    except Exception as e:  # noqa: BLE001 — фон служебный: сбой запуска таблицу и чтение не роняет, агент пойдёт в «строим»
                        log(f'агент фоном: запуск — {type(e).__name__}: {e}')
            log(f'{"экран отказа готов — ждём человека" if np_.get("otkaz") else "таблица комнат готова — ждём «Далее»"}; ctx.t {json.dumps(ctx.t, ensure_ascii=False)}')
            return 0
        import try_pripiska                                 # T-pravila-98-c2: «Trace apartment K of N» к заданию Opus — за выключателем try-pripiska.json (умолчание выкл)
        try_pripiska.pripisat(ctx)
        fon_take = chain.get('agent_fon_vzyat') or (fon_vzyat if 'agent' not in chain else None)   # T-20261202-8: готовый ответ агента фоном (метка start.json), иначе None — путь прежний
        fon = None
        if fon_take:
            try:
                with zamer(ctx, 'ozhidanie_fona'):
                    fon = fon_take(ctx)
            except Exception as e:  # noqa: BLE001 — приём фона служебный: сбой — агент идёт как прежде
                log(f'агент фоном: приём — {type(e).__name__}: {e}')
            if fon and fon.get('why') == 'net_fona':
                ctx.shagi.pop('ozhidanie_fona', None)       # фона не было — шаг не выполнялся (в строке времени null)
        if fon and fon.get('vzyat'):
            rc = 0                                          # агент уже прочитал лист: проверки раннера лежат в opus/, дальше — polnyj, как после агента
            stage('walls')
        else:
            rc = chain.get('agent', agent_step)(ctx)        # секунды агента — `ctx.t['agent']` (с вычетом очереди `slot_wait`)
        import try_polnyj                                  # T-try-steny: сторож — ПОЛНЫМ путём снимка (стены, числа 2б/2в), не коротким guard раннера; при подмене агента (тест) — не зовётся
        err = chain.get('polnyj', try_polnyj.step if 'agent' not in chain else (lambda _c: None))(ctx)
        if err:
            raise EtazhiError('pipeline_error', False, err)
        log(f'цепочка снимка: rc={rc}, {json.dumps(ctx.t, ensure_ascii=False)}')
        import try_vtoroj_prohod as VT                     # T-20261205-27: второй проход «Claude рисует план заново» для нехороших — за выключателем try-vtoroj-prohod.json (умолчание выкл); при подмене агента (тест) — только по `chain['vtoroj_rules']`
        vt_r = chain.get('vtoroj_rules') or (VT.rules() if 'agent' not in chain else None)
        vt_on = bool(vt_r) and VT.vklyucheno(vt_r)
        stage('verify' if vt_on else 'export')              # выкл — стадия `export`, как было; вкл — «Проверяю» (место и стены), при втором проходе `redraw`, потом `export`
        with zamer(ctx, 'collect'):
            col = collect(ctx)
        person = None
        if a.person_file:
            import ask_areas
            person = ask_areas.load_person(a.person_file)
        pre_opus = sorted(p.name for p in Path(ctx.opus).iterdir()) if vt_on else None      # что лежало в opus ДО сборки результата: всё добавленное ею второй проход уберёт в сторону перед повторной сборкой
        res = build_result(ctx, col, l5, person)
        if vt_on:
            def peresobrat():                               # новый план проходит ту же сборку, что и первый (collect + build_result по файлам `<opus>`)
                col2 = collect(ctx)
                return col2, build_result(ctx, col2, l5, person)
            import try_podtyazhka_novogo as PN              # T-20261205-30: подтяжка нового плана с защитой — только при ключе `podtyazhka_novogo` (выкл — пусто, вызов как был)
            with zamer(ctx, 'vtoroj_prohod'):
                res = chain.get('vtoroj_prohod', VT.step)(ctx, col, res, peresobrat, r=vt_r, listing_text=ctx.listing_text, list_3d=list_3d(ctx.wd),
                                                          pre=pre_opus, **{**PN.vtoroj_kw(vt_r, peresobrat), **(chain.get('vtoroj_kw') or {})})
            stage('export')
        elif vt_r and vt_r.get(VT.OSHIBKI):                 # T-20261206-18-fix (Astra): ошибка настроек второго прохода — не молчание: причина в результате (`etazhi.vtorojProhod`), счётчике и журнале; модель не зовётся, стадии и сборка как при выкл
            res = chain.get('vtoroj_prohod', VT.step)(ctx, col, res, None, r=vt_r, listing_text=ctx.listing_text)
            log('второй проход не применён — ошибка настроек try-vtoroj-prohod.json: ' + '; '.join(str(x) for x in vt_r[VT.OSHIBKI])[:300])
        res['source'] = {**source, **{k: v for k, v in res['source'].items() if k == 'preview'}}
        res['timings']['raster'] = round(float(res['timings'].get('raster', 0.0)), 2)
        res['flags'] = list(dict.fromkeys(list(flags) + res['flags']))
        ploshchadi_iz_obshchej(res, ctx.wd)                 # после второго прохода и перепривязки, что пересобирают итог: то же правило ещё раз (повтор не меняет уже уточнённое)
        otkaz_pri_tochke(ctx, res)                          # T-20261207-02: «готового» плана-точки быть не может
        _atomic(W / 'result.json', json.dumps(res, separators=(',', ':'), ensure_ascii=False))
        return 0
    except EtazhiError as e:
        _atomic(W / 'error.json', json.dumps({'code': e.code, 'retryable': e.retryable, 'detail': e.detail, **({'retryAfterSec': e.retry_after} if e.retry_after else {})},
                                             ensure_ascii=False))
        log(f'отказ задания: {e.code} retryable={e.retryable} {e.detail}')
        return 3
    except pipeline.TrialError as e:
        _atomic(W / 'error.json', json.dumps({'code': e.code, 'retryable': e.retryable, 'detail': e.detail}, ensure_ascii=False))
        return 3
    except subprocess.TimeoutExpired as e:
        _atomic(W / 'error.json', json.dumps({'code': 'timeout', 'retryable': False, 'detail': f'etazhi: {str(e.cmd)[:80]} > {e.timeout:g} с'}))
        return 3
    except Exception as e:  # noqa: BLE001 — сбой кода: повтор не поможет, причина — в деталях
        import traceback
        _atomic(W / 'error.json', json.dumps({'code': 'pipeline_error', 'retryable': False, 'detail': f'{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}'}))
        return 1
    finally:
        if ctx is not None:                                 # T-20261202-8 ч. Б: секунды каждого шага — одной строкой в pipeline.log, в любом исходе (готово, отказ, сбой)
            try:
                log_vremya(ctx, phase, t_job)
            except Exception as e:  # noqa: BLE001 — замер служебный: сбой строки исход задания не меняет
                log(f'время шагов: не записалось — {type(e).__name__}: {e}')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    j = sp.add_parser('job')
    j.add_argument('--input', required=True)
    j.add_argument('--mime', required=True)
    j.add_argument('--workdir', required=True)
    j.add_argument('--listing-file')
    j.add_argument('--sajt-file')                       # объявление из наших index.csv по ссылке Этажей в тексте (воркер, T-try-imya-fajla)
    j.add_argument('--partner', action='store_true')    # задание партнёра API (claim `partner`): «не план» одним голосом, без экрана (TG 4851 ❓306)
    j.add_argument('--vlm-root')                           # аргументы `pipeline.py job` — принимаются, чтобы воркер звал тот же вид команды
    j.add_argument('--job-id', default='-')
    j.add_argument('--cap-usd', type=float, default=0.10)
    j.add_argument('--an-cache')
    j.add_argument('--no-slot', action='store_true')
    j.add_argument('--cache-only', action='store_true')
    j.add_argument('--person-file')
    j.add_argument('--snap')
    j.add_argument('--runs-dir')
    j.add_argument('--phase', choices=PHASES, default='all')
    c = sp.add_parser('check')
    c.add_argument('--snap')
    c.add_argument('--runs-dir', default='~/remlab-logs/trial')
    s = sp.add_parser('sverka')                            # фоновая сверка OCR фазы komnaty (запускает `spawn_sverka`, не человек)
    s.add_argument('--workdir', required=True)
    s.add_argument('--job-id', required=True)
    s.add_argument('--sheet', required=True)
    s.add_argument('--snap-dir', required=True)
    s.add_argument('--runs-dir')
    f = sp.add_parser('agent-fon')                         # агент фоном фазы komnaty (запускает `spawn_agent_fon`, не человек)
    f.add_argument('--workdir', required=True)
    f.add_argument('--job-id', required=True)
    f.add_argument('--sheet', required=True)
    f.add_argument('--snap-dir', required=True)
    f.add_argument('--runs-dir')
    f.add_argument('--no-slot', action='store_true')
    a = ap.parse_args(argv)
    if a.cmd == 'job':
        import api_opus
        if api_opus.otmetit_zadanie(os.environ, a.job_id, a.phase) == 'api':     # подписка или API — решается здесь, один раз на фазу задания (сроки online/queue — `vyzyvalshchik`)
            print('чтение листа: API Vercel (%s)' % ('нет свободной учётки подписки' if os.environ.get('TRIAL_OPUS_AVTO') else 'рубильник trial-opus-put'), flush=True)
        try:
            return run_job(a)
        finally:
            api_opus.konec_zadaniya(a.workdir, a.job_id, a.phase)
    if a.cmd == 'agent-fon':
        return run_agent_fon(a)
    if a.cmd == 'sverka':
        ctx = Ctx(Path(a.workdir), {'dir': a.snap_dir}, a.job_id, Path(a.sheet), '', lambda _s: None, 0.0, sys.executable, slot=False,
                  runs_base=Path(a.runs_dir) if a.runs_dir else None)
        url, token = os.environ.get('TRIAL_API_URL', 'https://remont-lab.online'), os.environ.get('TRIAL_WORKER_TOKEN', '')
        post = (lambda doc: post_sverka(url, token, a.job_id, doc)) if token else None
        try:
            log(f'сверка {a.job_id}: ' + run_sverka(Path(a.workdir), lambda: _komnaty_ocr(ctx), post))
        except Exception as e:  # noqa: BLE001 — сверка — только подсветка: сбой не трогает таблицу и задание
            log(f'сверка {a.job_id}: {type(e).__name__}: {e}')
        return 0
    try:
        s = resolve_snapshot(a.snap or os.environ.get('TRIAL_ETAZHI_SNAP') or None)
        print(json.dumps({'snapshot': s, 'прогонов_за_сутки': runs_last_day(os.path.expanduser(a.runs_dir)), 'очередь_занята': queue_busy(os.path.expanduser(a.runs_dir))},
                         ensure_ascii=False, indent=1))
        return 0
    except EtazhiError as e:
        print(f'отказ: {e.detail}')
        return 2


if __name__ == '__main__':
    sys.exit(main())
