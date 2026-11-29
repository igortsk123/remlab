#!/usr/bin/env python3
"""/try С3 «улучшатель плохих фото» служебным шагом (план `try-uluchshatel-01`, совет 93; слово владельца на код — TG 2137; директор router 29.11).

Где в пути: загрузка → ЭТОТ шаг (параллельно подписям, до «Далее» — TG 1961) → таблица Э2 → «Далее» → чтение. Только на листе «плохой» по проверке листа
OpenCV (`etazhi/kachestvo_lista.py`, `verdict` БЕЗ n_labels: решение — один раз, по картинке, пишется в запись шагов). «Граница» и «хороший» — ничего.

Шаг (плохой лист, выключатель включён):
  лист → JPEG как у читателя (прозрачное → белое, q92, размер листа W×H) → ОДИН вызов агента-перерисовщика по заданию A8 (`uluchsh/ZADANIE-A8.md`, md5 67b1d30f)
  через обвязку читателя снимка (`opus_agent`: `OPUS_AGENT_CLAUDE`, без инструментов, из пустой папки, окружение без ключей) — в суточный потолок /try отдельной
  строкой (`etazhi-runs.jsonl`, `shag: uluchsh`), близко к потолку / пятичасовое окно — не зовём (`try_etazhi.queue_busy`)
  → блок <svg> ответа (отказ при `<!DOCTYPE`/`<!ENTITY`, больше 2 МБ) → PNG ровно W×H (headless Chrome: SVG — картинкой `data:` в <img>, скрипты и внешние ссылки
  не работают; без `--allow-file-access-from-files`; профиль — во временной папке задания, она удаляется после PNG; не больше одного Chrome сразу — замок)
  → проверка чертежа (`uluchsh/proba_standart.py`, md5 e319ac02 — копия пробы 21 как есть) → WEBP для окна владельца (в браузер — только PNG/WEBP, не SVG).
Выход — `<wd>/etazhi/uluchsh/`: `shema.png` (W×H — для читателя П), `shema.svg`, `uluchsh.webp`, `zadanie.txt`, `uluchsh.json` (итог), шаги — в `trace-try.jsonl` задания.
Подписи, таблица, сверка площадей, наложение и сторож — ТОЛЬКО по исходнику: этот шаг цифр не пишет (урок 597). Та же картинка (sha256 листа) — готовое
улучшение из кэша, без второго вызова (кэшируются «готово» и «проверка чертежа не прошла»; сбои — нет).

Итог (`state`): ok — улучшено; fail + `why` (chertezh — проверка чертежа, oshibka — сбой агента/ответа/картинки, potolok — суточный потолок, limit — лимит
подписки/счётчик, vremya — чтение не дождалось 3 мин); off — лист плохой, выключатель выключен; None — лист не плохой (шага нет).
Выключатель — `TRIAL_ULUCHSH` (on/off, по умолчанию off — директор 29.11): выкл — плохой лист читается только по исходнику (откат и способ мерить).
Чтение (`dlya_chteniya`) ждёт улучшение не дольше `WAIT_MAX_S` от загрузки; не дождалось/сбой — только исходник, причина — в записи.

Проводка (одна точка в `worker.py`, выбор снимка П в `try_etazhi.py`) — отдельным шагом по строке директора; здесь — модуль, проверяемый без них.
Снимок читателя П — `try_uluchsh_snimok.py` (вне репо, `voronka/versii/<время>-uluchsh-P`).

  python tools/floorplan/try_uluchshatel.py reshenie <лист>        # вердикт листа и «улучшать или нет» (без агента, $0)
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
UL = HERE / 'uluchsh'
ZADANIE = UL / 'ZADANIE-A8.md'
ZADANIE_MD5 = '67b1d30f05da26db86bab4035bf1e439'          # задание перерисовки пробы 21 (A8)
STROKA = UL / 'STROKA-B.txt'
STROKA_MD5 = 'e59f94e626dbfe45a809de05de09e322'           # строка Б читателя П (STROKA-B2.txt пробы 21; директор 29.11)
STANDART = UL / 'proba_standart.py'
STANDART_MD5 = 'e319ac02904a7643bd48d17788cea4fa'         # проверка чертежа пробы 21, побайтно

STATES = ('wait', 'ok', 'fail', 'off')                     # = db/init/051-trial-uluchshatel.sql, contracts/trial-uluchsh.ts
WHY = ('chertezh', 'oshibka', 'potolok', 'limit', 'vremya')
SVG_MAX = 2_000_000                                        # байт блока <svg> (совет 93 п.4.2)
WEBP_MAX = 3 * 1024 * 1024                                 # = contracts/trial-uluchsh.ts:ULUCHSH_MAX
WEBP_SIDE = 2000                                           # длинная сторона картинки для окна владельца
WEBP_QUALITY = 85
WAIT_MAX_S = 180                                           # чтение ждёт улучшение не дольше 3 мин от загрузки (совет 93 п.5)
CHROME_TIMEOUT_S = 180
EFFORT = 'medium'                                          # как у пробы 21 (proba_A8_common.EFFORT)
CHROME_DEFAULT = '/usr/bin/google-chrome'
LOCK_DEFAULT = '~/remlab-logs/try-uluchsh/chrome.lock'
KESH_DEFAULT = '~/remlab-logs/try-uluchsh/kesh'
SVG_RX = re.compile(r'<svg\b.*?</svg>', re.S | re.I)
BAD_SVG_RX = re.compile(r'<!\s*(DOCTYPE|ENTITY)', re.I)

DIR = 'uluchsh'


class Otkaz(Exception):
    """Сбой шага с кодом причины из WHY."""

    def __init__(self, why: str, text: str):
        super().__init__(text)
        self.why, self.text = why, text


def md5(p: Path) -> str:
    return hashlib.md5(Path(p).read_bytes()).hexdigest()


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def vklyuchen(env=os.environ) -> bool:
    return str(env.get('TRIAL_ULUCHSH') or 'off').strip().lower() in ('on', '1', 'da', 'yes', 'true')


def papka(wd) -> Path:
    return Path(wd) / 'etazhi' / DIR


# ── решение: плохой лист или нет (OpenCV, без подписей) ───────────────────────────────────────────────────────────

def _kachestvo():
    sys.path.insert(0, str(HERE / 'etazhi'))
    try:
        import kachestvo_lista
    finally:
        sys.path.remove(str(HERE / 'etazhi'))
    return kachestvo_lista


def reshenie(sheet) -> dict:
    """Вердикт листа OpenCV БЕЗ n_labels → {'nuzhno', 'verdict', 'main', 'reasons', 'flags'}. Картинка не читается — не улучшаем (verdict «нет»)."""
    import cv2
    KL = _kachestvo()
    img = cv2.imread(str(sheet), cv2.IMREAD_COLOR)
    if img is None:
        return {'nuzhno': False, 'verdict': 'нет', 'main': '', 'reasons': 'картинка не читается', 'flags': []}
    d = KL.classify_image(img, None, None)
    return {'nuzhno': d['verdict'] == 'плохой', 'verdict': d['verdict'], 'main': d['main'], 'reasons': d['reasons'],
            'flags': [x['key'] for x in d['flags'] if x['kind'] in ('hard', 'soft')]}


# ── вход агента и задание ────────────────────────────────────────────────────────────────────────────────────

def jpeg_lista(sheet) -> tuple[bytes, int, int]:
    """Лист → JPEG так же, как вход читателя (`run_sb100.agent.py`: прозрачное → белое, RGB, q92), и его размер."""
    from PIL import Image
    im = Image.open(sheet)
    im.load()
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        im = Image.alpha_composite(Image.new('RGBA', im.size, (255, 255, 255, 255)), im)
    buf = io.BytesIO()
    im.convert('RGB').save(buf, 'JPEG', quality=92)
    return buf.getvalue(), im.size[0], im.size[1]


def zadanie(W: int, H: int) -> str:
    raw = ZADANIE.read_bytes()
    if hashlib.md5(raw).hexdigest() != ZADANIE_MD5:
        raise Otkaz('oshibka', 'md5 задания A8 не тот')
    return raw.decode('utf-8').replace('{W}', str(W)).replace('{H}', str(H))


def svg_iz_otveta(raw: str) -> str:
    """Блок <svg>…</svg> ответа. Нет блока — oshibka; DOCTYPE/ENTITY или больше SVG_MAX — chertezh (такой файл не разбираем)."""
    m = SVG_RX.search(raw or '')
    if not m:
        raise Otkaz('oshibka', 'в ответе нет блока <svg>…</svg>')
    s = m.group(0)
    if len(s.encode('utf-8')) > SVG_MAX:
        raise Otkaz('chertezh', 'схема больше 2 МБ — не разбираем')
    if BAD_SVG_RX.search(raw):
        raise Otkaz('chertezh', 'в ответе <!DOCTYPE или <!ENTITY — не разбираем')
    return s


def _standart():
    if md5(STANDART) != STANDART_MD5:
        raise Otkaz('oshibka', 'md5 proba_standart.py не тот')
    spec = importlib.util.spec_from_file_location('uluchsh_proba_standart', STANDART)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def proverka_chertezha(svg_path, W: int, H: int) -> dict:
    """Проверка стандарта A8 (Ф0–Ф10) копией пробы 21. Вход уже прошёл `svg_iz_otveta` (без DOCTYPE/ENTITY, ≤ 2 МБ)."""
    return _standart().proverit(str(svg_path), W, H)


# ── SVG → PNG (headless Chrome) ──────────────────────────────────────────────────────────────────────────────

def chrome_cmd(chrome: str, profile: Path, html: Path, png: Path, W: int, H: int) -> list:
    """Как proba_svg2png.py пробы 21, с правками совета 93: БЕЗ --allow-file-access-from-files, профиль — во временной папке задания."""
    return [chrome, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
            '--disable-background-networking', '--force-device-scale-factor=1', '--user-data-dir=' + str(profile),
            '--default-background-color=FFFFFFFF', '--window-size=%d,%d' % (W, H), '--screenshot=' + str(png), html.as_uri()]


def html_dlya(svg: str, W: int, H: int) -> str:
    """Страница со схемой КАРТИНКОЙ `data:image/svg+xml;base64` (в <img> скрипты и внешние ссылки SVG не работают, к файлам не ходит)."""
    b = base64.b64encode(svg.encode('utf-8')).decode('ascii')
    return ('<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;padding:0;background:#fff;overflow:hidden}'
            'img{display:block;width:%dpx;height:%dpx}</style></head><body><img src="data:image/svg+xml;base64,%s"></body></html>' % (W, H, b))


@contextlib.contextmanager
def odin_chrome(lock_path):
    """Не больше одного Chrome сразу на машине (память рядом с чтением): исключительный замок на файл."""
    p = Path(os.path.expanduser(lock_path))
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def svg_v_png(svg: str, W: int, H: int, out_png: Path, tmp_root: Path, env=os.environ, run=subprocess.run) -> None:
    """SVG → PNG ровно W×H. Временная папка (страница, профиль Chrome) — внутри `tmp_root`, удаляется после PNG. Сбой — Otkaz('oshibka')."""
    from PIL import Image
    chrome = env.get('TRY_ULUCHSH_CHROME') or CHROME_DEFAULT
    tmp_root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix='chrome-', dir=tmp_root))
    try:
        html = tmp / 'shema.html'
        html.write_text(html_dlya(svg, W, H), encoding='utf-8')
        png = tmp / 'shema.png'
        try:
            with odin_chrome(env.get('TRY_ULUCHSH_LOCK') or LOCK_DEFAULT):
                p = run(chrome_cmd(chrome, tmp / 'profile', html, png, W, H), capture_output=True, text=True, timeout=CHROME_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise Otkaz('oshibka', 'перевод схемы в картинку: Chrome не уложился в %d с' % CHROME_TIMEOUT_S) from None
        except OSError as e:
            raise Otkaz('oshibka', 'перевод схемы в картинку: Chrome не запустился: %s' % e) from None
        if not png.is_file():
            raise Otkaz('oshibka', 'перевод схемы в картинку: PNG нет (rc=%s)' % getattr(p, 'returncode', '?'))
        try:
            with Image.open(png) as im:
                size = im.size
        except Exception as e:  # noqa: BLE001
            raise Otkaz('oshibka', 'PNG схемы не открывается: %s' % e) from None
        if size != (W, H):
            raise Otkaz('oshibka', 'размер PNG схемы %d×%d ≠ листу %d×%d' % (size[0], size[1], W, H))
        shutil.copyfile(png, out_png)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def png_v_webp(png: Path, out: Path) -> None:
    """Картинка для окна владельца: WEBP, длинная сторона ≤ WEBP_SIDE, ≤ WEBP_MAX (иначе качество ниже)."""
    from PIL import Image
    with Image.open(png) as im:
        im = im.convert('RGB')
        if max(im.size) > WEBP_SIDE:
            k = WEBP_SIDE / max(im.size)
            im = im.resize((max(1, round(im.size[0] * k)), max(1, round(im.size[1] * k))), Image.LANCZOS)
        for q in (WEBP_QUALITY, 70, 55, 40):
            buf = io.BytesIO()
            im.save(buf, 'WEBP', quality=q, method=4)
            if buf.tell() <= WEBP_MAX:
                out.write_bytes(buf.getvalue())
                return
    raise Otkaz('oshibka', 'картинка для окна больше %d байт' % WEBP_MAX)


# ── агент через обвязку читателя ─────────────────────────────────────────────────────────────────────────────

def agent_opus(snap_dir, effort: str = EFFORT):
    """Перерисовщик — функции `opus_agent` снимка (как proba_A8_common: build_cmd, clean_env, build_message, _run, parse_stream, limit_hit).
    → вызов (задание, JPEG) → текст ответа; сбой — Otkaz (limit — лимит подписки, oshibka — прочее). Счётчик и потолок — до вызова, в `uluchshit`."""
    p = Path(snap_dir) / 'tools' / 'floorplan' / 'opus_agent.py'
    spec = importlib.util.spec_from_file_location('uluchsh_opus_agent', p)
    OA = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(OA)  # type: ignore[union-attr]

    def call(prompt: str, img: bytes) -> str:
        try:
            claude = OA.find_claude()
            env, _ = OA.clean_env()
            parsed = OA.parse_stream(OA._run(OA.build_cmd(claude, effort), OA.build_message(prompt, img), env).stdout)
        except subprocess.TimeoutExpired:
            raise Otkaz('oshibka', 'агент не уложился в %s с' % getattr(OA, 'TIMEOUT', '?')) from None
        except Exception as e:  # noqa: BLE001  (AgentStop — нет программы и т.п.)
            raise Otkaz('oshibka', 'агент: %s: %s' % (type(e).__name__, str(e)[:200])) from None
        hit = OA.limit_hit(parsed)
        if hit:
            raise Otkaz('limit', 'лимит подписки: %s' % hit)
        res = parsed.get('result') or {}
        if not res or res.get('is_error'):
            raise Otkaz('oshibka', 'агент: сбой ответа: %s' % str((res or {}).get('result') or 'нет result')[:200])
        if res.get('stop_reason') == 'max_tokens':
            raise Otkaz('oshibka', 'ответ агента оборван по длине')
        return res.get('result') or ''
    return call


def _try_etazhi():
    sys.path.insert(0, str(HERE))
    try:
        import try_etazhi
    finally:
        sys.path.remove(str(HERE))
    return try_etazhi


def zanyato(runs_base, env=os.environ, numbers=None) -> Otkaz | None:
    """Суточный потолок /try и пятичасовое окно — те же, что у чтения (`try_etazhi.queue_busy`). → причина отказа или None (можно звать)."""
    TE = _try_etazhi()
    why = TE.queue_busy(runs_base, env, numbers=numbers) if numbers else TE.queue_busy(runs_base, env)
    if not why:
        return None
    return Otkaz('potolok' if why.startswith('потолок') else 'limit', why)


def zapisat_progon(runs_base, job_id: str, now: float | None = None) -> None:
    """Вызов улучшателя — в суточный потолок /try отдельной строкой (тот же файл, что у чтения: `etazhi-runs.jsonl`)."""
    TE = _try_etazhi()
    Path(runs_base).mkdir(parents=True, exist_ok=True)
    with open(TE.runs_file(runs_base), 'a', encoding='utf-8') as f:
        f.write(json.dumps({'t': time.time() if now is None else now, 'job': job_id, 'shag': 'uluchsh'}) + '\n')


# ── запись шагов ─────────────────────────────────────────────────────────────────────────────────────────────

def trace_file(wd, job_id: str) -> Path:
    """Тот же файл шагов, что у таблицы комнат (`try_etazhi.trace_path`): его берёт `try_trace.collect`."""
    sys.path.insert(0, str(HERE))
    try:
        import try_trace
    finally:
        sys.path.remove(str(HERE))
    return Path(wd) / 'etazhi' / 'run' / 'vlm6' / try_trace.sid_of(job_id) / 'trace-try.jsonl'


def _trace(wd, job_id: str, step: dict) -> None:
    p = trace_file(wd, job_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(step, ensure_ascii=False) + '\n')


def _step(name, kind, provider, model, *, params=None, inp=None, out=None, ok=True, ekind=None, emsg=None, ms=0.0, ptext=None, pver=None):
    sys.path.insert(0, str(HERE))
    try:
        import try_trace
    finally:
        sys.path.remove(str(HERE))
    return try_trace._step(name, kind, provider, model, pid='uluchshatel-a8' if ptext else None, pver=pver, ptext=ptext, params=params, inp=inp, out=out,
                           ok=ok, ekind=ekind, emsg=emsg, ms=ms, usd=0.0)


# ── кэш по картинке ──────────────────────────────────────────────────────────────────────────────────────────

KESH_FILES = ('shema.png', 'shema.svg', 'uluchsh.webp', 'itog.json')


def kesh_dir(sha: str, env=os.environ) -> Path:
    return Path(os.path.expanduser(env.get('TRY_ULUCHSH_KESH') or KESH_DEFAULT)) / sha


def iz_kesha(sha: str, d: Path, env=os.environ) -> dict | None:
    k = kesh_dir(sha, env)
    try:
        itog = json.loads((k / 'itog.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if itog.get('state') not in ('ok', 'fail'):
        return None
    for n in KESH_FILES[:3]:
        if (k / n).is_file():
            shutil.copyfile(k / n, d / n)
    return itog


def v_kesh(sha: str, d: Path, itog: dict, env=os.environ) -> None:
    if not (itog.get('state') == 'ok' or itog.get('why') == 'chertezh'):
        return                                                  # сбои (агент, лимит, Chrome) не кэшируем — следующая загрузка попробует снова
    k = kesh_dir(sha, env)
    try:
        k.mkdir(parents=True, exist_ok=True)
        for n in KESH_FILES[:3]:
            if (d / n).is_file():
                shutil.copyfile(d / n, k / n)
        (k / 'itog.json').write_text(json.dumps(itog, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass


# ── шаг целиком ──────────────────────────────────────────────────────────────────────────────────────────────

def _itog(d: Path, rec: dict) -> dict:
    tmp = d / 'uluchsh.json.part'
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, d / 'uluchsh.json')
    return rec


def uluchshit(sheet, wd, job_id: str, snap_dir=None, *, runs_base=None, env=os.environ, agent=None, post=None, svg2png=None, numbers=None,
              now=time.time) -> dict:
    """Шаг улучшателя одного задания. → итог {'state', 'why', 'text', 'reshenie', 'sec', 'kesh'} (state None — лист не плохой, шага нет).
    `post(state, why, webp_path|None)` — отправка на сервер (`otpravit`); `agent(prompt, jpeg) → ответ` — по умолчанию `agent_opus(snap_dir)`."""
    t0 = now()
    d = papka(wd)
    d.mkdir(parents=True, exist_ok=True)
    r = reshenie(sheet)
    _trace(wd, job_id, _step('try_uluchsh_reshenie', 'text', 'opencv', 'kachestvo_lista', params={'n_labels': None},
                             out=json.dumps(r, ensure_ascii=False), ms=(now() - t0) * 1000))
    rec = {'state': None, 'why': None, 'text': '', 'reshenie': r, 'kesh': False, 'zadanie_md5': ZADANIE_MD5}
    if not r['nuzhno']:
        return _itog(d, {**rec, 'sec': round(now() - t0, 1)})
    if not vklyuchen(env):
        rec.update(state='off', text='выключатель TRIAL_ULUCHSH выключен — читаем только исходник')
        if post is not None:
            post('off', None, None)
        return _itog(d, {**rec, 'sec': round(now() - t0, 1)})
    raw_sheet = Path(sheet).read_bytes()
    sha = sha256(raw_sheet)
    rec['sheet_sha256'] = sha
    have = iz_kesha(sha, d, env)
    if have:
        rec.update(state=have['state'], why=have.get('why'), text=have.get('text', ''), kesh=True, W=have.get('W'), H=have.get('H'))
        _trace(wd, job_id, _step('try_uluchshatel', 'vision', 'cache', '-', params={'kesh': True, 'sheet_sha256': sha},
                                 out=json.dumps({k: rec[k] for k in ('state', 'why', 'text')}, ensure_ascii=False), ok=rec['state'] == 'ok',
                                 ekind=None if rec['state'] == 'ok' else rec['why'], emsg=None if rec['state'] == 'ok' else rec['text']))
        if post is not None:
            post(rec['state'], rec['why'], d / 'uluchsh.webp' if (d / 'uluchsh.webp').is_file() else None)
        return _itog(d, {**rec, 'sec': round(now() - t0, 1)})

    busy = zanyato(runs_base, env, numbers) if runs_base else None
    if busy:
        rec.update(state='fail', why=busy.why, text=busy.text)
        _trace(wd, job_id, _step('try_uluchshatel', 'vision', 'claude-subscription', 'claude-opus-5-5', ok=False, ekind=busy.why, emsg=busy.text))
        if post is not None:
            post('fail', busy.why, None)
        return _itog(d, {**rec, 'sec': round(now() - t0, 1)})

    if post is not None:
        post('wait', None, None)
    _itog(d, {**rec, 'state': 'wait'})
    img, W, H = jpeg_lista(sheet)
    rec.update(W=W, H=H)
    prompt = ''
    raw = None
    t1 = now()
    try:
        prompt = zadanie(W, H)
        (d / 'zadanie.txt').write_text(prompt, encoding='utf-8')
        if runs_base:
            zapisat_progon(runs_base, job_id)
        raw = (agent or agent_opus(snap_dir))(prompt, img)
        (d / 'otvet.txt').write_text(raw, encoding='utf-8')
        svg = svg_iz_otveta(raw)
        (d / 'shema.svg').write_text(svg, encoding='utf-8')
        (svg2png or svg_v_png)(svg, W, H, d / 'shema.png', d / 'tmp', env)
        png_v_webp(d / 'shema.png', d / 'uluchsh.webp')
        chk = proverka_chertezha(d / 'shema.svg', W, H)
        rec['proverka'] = chk
        if chk['proshla']:
            rec.update(state='ok', text='готово')
        else:
            rec.update(state='fail', why='chertezh', text='; '.join(chk['prichiny'])[:500])
    except Otkaz as e:
        rec.update(state='fail', why=e.why, text=e.text)
    ok = rec['state'] == 'ok'
    _trace(wd, job_id, _step('try_uluchshatel', 'vision', 'claude-subscription', 'claude-opus-5-5', ptext=prompt or None, pver='A8 md5 ' + ZADANIE_MD5[:8],
                             params={'effort': EFFORT, 'W': W, 'H': H, 'sheet_sha256': sha}, inp=json.dumps({'kartinka': str(sheet), 'sha256': sha}),
                             out=raw, ok=ok, ekind=None if ok else rec['why'], emsg=None if ok else rec['text'], ms=(now() - t1) * 1000))
    v_kesh(sha, d, rec, env)
    if post is not None:
        post(rec['state'], rec['why'], d / 'uluchsh.webp' if (d / 'uluchsh.webp').is_file() else None)
    return _itog(d, {**rec, 'sec': round(now() - t0, 1)})


def otpravit(post_json, job_id: str):
    """`post(state, why, webp)` для `uluchshit` поверх `post_json(путь, тело) → код` воркера: `POST /api/trial/worker/<id>/uluchsh`. Сбой отправки шаг не валит."""
    def post(state: str, why, webp) -> int | None:
        body = {'id': job_id, 'state': state, 'why': why}
        if webp is not None:
            data = Path(webp).read_bytes()
            if len(data) <= WEBP_MAX:
                body['webp'] = base64.b64encode(data).decode('ascii')
        try:
            return post_json(f'/api/trial/worker/{job_id}/uluchsh', body)
        except Exception:  # noqa: BLE001
            return None
    return post


def dlya_chteniya(wd, uploaded_at: float, now: float | None = None, wait_max: float = WAIT_MAX_S) -> dict:
    """Что читать: {'shema': путь PNG|None, 'stroka': путь|None, 'zhdat': bool, 'why': код|None}. Готово — схема П; идёт и до потолка — ждать;
    иначе (потолок, сбой, выкл, шага нет) — только исходник. Потолок вышел, а шаг ещё идёт — `vremya`."""
    now = time.time() if now is None else now
    d = papka(wd)
    try:
        rec = json.loads((d / 'uluchsh.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        rec = None
    st = (rec or {}).get('state')
    if st == 'ok' and (d / 'shema.png').is_file():
        return {'shema': str(d / 'shema.png'), 'stroka': str(STROKA), 'zhdat': False, 'why': None}
    if st in ('fail', 'off') or (rec is not None and st is None):
        return {'shema': None, 'stroka': None, 'zhdat': False, 'why': (rec or {}).get('why')}
    if now - uploaded_at < wait_max:
        return {'shema': None, 'stroka': None, 'zhdat': True, 'why': None}
    return {'shema': None, 'stroka': None, 'zhdat': False, 'why': 'vremya'}


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) == 2 and a[0] == 'reshenie':
        print(json.dumps(reshenie(a[1]), ensure_ascii=False, indent=1))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
