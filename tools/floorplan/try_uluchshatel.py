#!/usr/bin/env python3
"""/try С3 «улучшатель плохих фото» служебным шагом (план `try-uluchshatel-01`, совет 93; слово владельца на код — TG 2137; директор router 29.11).

Где в пути: загрузка → ЭТОТ шаг (параллельно подписям, до «Далее» — TG 1961) → таблица Э2 → «Далее» → чтение. Только на листе «плохой» по проверке листа
OpenCV (`etazhi/kachestvo_lista.py`, `verdict` БЕЗ n_labels: решение — один раз, по картинке, пишется в запись шагов). «Граница» и «хороший» — ничего.

Шаг (плохой лист, выключатель включён):
  лист → JPEG как у читателя (прозрачное → белое, q92, размер листа W×H) → ОДИН вызов агента-перерисовщика по заданию A9d (`uluchsh/ZADANIE-A9d.md`, md5 6936f23d — A9c плюс ширина двери, ответ 106 § 2.3; по умолчанию с 29.11; версия — в записи шагов; A9c и A8 — для мерок, `--versiya`) + «Общая площадь квартиры: X м²» из объявления в конец
  через обвязку читателя снимка (`opus_agent`: `OPUS_AGENT_CLAUDE`, без инструментов, из пустой папки, окружение без ключей) — в суточный потолок /try отдельной
  строкой (`etazhi-runs.jsonl`, `shag: uluchsh`), близко к потолку / пятичасовое окно — не зовём (`try_etazhi.queue_busy`)
  → блок <svg> ответа (отказ при `<!DOCTYPE`/`<!ENTITY`, больше 2 МБ) → PNG ровно W×H (headless Chrome: SVG — картинкой `data:` в <img>, скрипты и внешние ссылки
  не работают; без `--allow-file-access-from-files`; профиль — во временной папке задания, она удаляется после PNG; не больше одного Chrome сразу — замок)
  → проверка чертежа (`uluchsh/proba_standart.py`, md5 e319ac02 — копия пробы 21 как есть; пустая подпись помещения A9c с data-tip/x/y допускается) → WEBP для окна владельца (в браузер — только PNG/WEBP, не SVG).
Выход — `<wd>/etazhi/uluchsh/`: `shema.png` (W×H — для читателя П), `shema.svg`, `uluchsh.webp`, `zadanie.txt`, `uluchsh.json` (итог), шаги — в `trace-try.jsonl` задания.
Ворота совмещения (`uluchsh/rules.json`, `enabled`, по умолчанию ВЫКЛ): после проверки чертежа схему кладут на лист (ECC-аффинное, пределы, `pokrytie`/`lishnee`); не легла —
`fail`/`chertezh`, текст «схема не совпала с вашим планом — строим по исходнику: <причина>», читатель получает только исходник.
Подписи, таблица, сверка площадей, наложение и сторож — ТОЛЬКО по исходнику: этот шаг цифр не пишет (урок 597). Та же картинка (sha256 листа) — готовое
улучшение из кэша, без второго вызова (кэшируются «готово» и «проверка чертежа не прошла»; сбои — нет).

Итог (`state`): ok — улучшено; fail + `why` (chertezh — проверка чертежа, oshibka — сбой агента/ответа/картинки, potolok — суточный потолок, limit — лимит
подписки/счётчик, vremya — чтение не дождалось 3 мин); off — лист плохой, выключатель выключен; None — лист не плохой (шага нет).
Выключатель — `TRIAL_ULUCHSH` (on/off, по умолчанию off — директор 29.11): выкл — плохой лист читается только по исходнику (откат и способ мерить).
Чтение (`dlya_chteniya`) ждёт улучшение не дольше `WAIT_MAX_S` от загрузки; не дождалось/сбой — только исходник, причина — в записи.

Проводка (часть 2): запуск фоновым процессом `job` из `try_etazhi.spawn_uluchsh` в фазе «таблица» (как фоновая сверка OCR; воркер не меняется), выбор снимка П и
ожидание в фазе «строим» — `try_etazhi.uluchsh_vybor`. Процесс сам шлёт состояние на `/api/trial/worker/<id>/uluchsh` (Bearer воркера из окружения).
Снимок читателя П — `try_uluchsh_snimok.py` (вне репо, `voronka/versii/<время>-uluchsh-P`).

  python tools/floorplan/try_uluchshatel.py reshenie <лист>        # вердикт листа и «улучшать или нет» (без агента, $0)
  python tools/floorplan/try_uluchshatel.py sovmeshchenie <лист> <схема.png>   # ворота совмещения: легла ли схема на лист (OpenCV, $0; правила — uluchsh/rules.json)
  python tools/floorplan/try_uluchshatel.py job --workdir … --job-id … --sheet … --snap-dir … [--runs-dir …] [--obyavlenie-file …] [--versiya A8|A9c|A9d (по умолчанию A9d)]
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
ZADANIYA = {                                               # версия → (файл, md5); версия пишется в запись шагов (pver), чтобы ответы A8, A9c и A9d различались
    'A8': (UL / 'ZADANIE-A8.md', '67b1d30f05da26db86bab4035bf1e439'),      # проба 21 — только для мерки A8 против A9c
    'A9c': (UL / 'ZADANIE-A9c.md', '432cce77448083a5d1a0201dc73f2cde'),    # ответ советника 98в (вместо A9b, решение директора 29.11): стены одной-двух толщин
    'A9d': (UL / 'ZADANIE-A9d.md', '6936f23d1a66bac74383020ee86cb8cb'),    # A9c + фраза о ширине двери (ответ 106 § 2.3, два места: «ДВЕРИ», «СВЯЗНОСТЬ») — ПО УМОЛЧАНИЮ с 29.11 (решение директора по мерке на 20 листах: стандарт 18/20 как у A9c, ширина дверей net 9 из 10)
    'A9f': (UL / 'ZADANIE-A9f.md', 'ed5492ed417c5c73200602b9600eac17'),    # A9d с одной фразой: «у входной двери — наружу, из квартиры» (вместо «внутрь квартиры»; владелец TG 4254, П1.257) — ПО УМОЛЧАНИЮ
    'A9e': (UL / 'ZADANIE-A9e.md', 'a5f6f8c0cf02fddfe2adf7f8083ba58a'),    # A9d минус решения модели за программу (совет 118 § 3, T-20261130-a9e): квартира не выбирается, дверей «по правилу» и метров нет, «толщин одна-две» убрано; строку «Общая площадь квартиры» код НЕ дописывает (BEZ_PLOSHCHADI) — по ключу `zadanie` в uluchsh/rules.json, до PASS мерки — A9d
}
BEZ_PLOSHCHADI = frozenset({'A9e'})                         # версии, у которых строка «Общая площадь квартиры: X м²» в конец задания не дописывается (и площадь не входит в ключ кэша)
VERSIYA_PO_UMOLCHANIYU = 'A9f'


def versiya_zadaniya(R: dict | None = None) -> str:
    """Версия задания — ключ `zadanie` в `uluchsh/rules.json`. Ключа, файла или такой версии нет — A9d (по умолчанию до PASS мерки A9e); откат — вернуть `"A9d"`."""
    try:
        if R is None:
            R = json.loads((UL / 'rules.json').read_text(encoding='utf-8'))
        v = R.get('zadanie')
    except (OSError, ValueError, AttributeError):
        v = None
    return v if v in ZADANIYA else VERSIYA_PO_UMOLCHANIYU


VERSIYA = versiya_zadaniya()
RULES_ZADANIYA = UL / 'rules.json'


def zapret_mnogo_planov(versiya: str, r: dict, R: dict | None = None) -> bool:
    """A9e не применяется на листе, где квартир ≥ 2 (`reshenie['mnogo_planov']`): схему одной модели на двух квартирах ворота отбрасывают (Ф10 «связность»,
    ECC 70 %) — мерка T-20261130-a9e, решение директора 30.11. Выключатель — ключ `a9e_zapret_mnogo_planov` в `uluchsh/rules.json` (нет ключа/файла — запрет ЕСТЬ).
    Другие версии (A9d, A9c, A8) запрет не трогает. Единственное место этого правила."""
    if versiya not in BEZ_PLOSHCHADI or not r.get('mnogo_planov'):
        return False
    try:
        if R is None:
            R = json.loads(RULES_ZADANIYA.read_text(encoding='utf-8'))
        return bool(R.get('a9e_zapret_mnogo_planov', True))
    except (OSError, ValueError, AttributeError):
        return True
ZADANIE, ZADANIE_MD5 = ZADANIYA[VERSIYA]
STROKA = UL / 'STROKA-B3.txt'
STROKA_MD5 = 'a02a78301192e2c0a85c82de943ecaf4'           # строка Б читателя П (ответ 98: «мебели на первой картинке нет нарочно»)
TIPY = ('vannaya', 'tualet', 'kuhnya', 'prihozhaya', 'koridor', 'balkon', 'komnata')   # data-tip пустой подписи помещения (A9c, «Подписи помещений»)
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
    """Вердикт листа OpenCV БЕЗ n_labels → {'nuzhno', 'verdict', 'main', 'reasons', 'flags', 'mnogo_planov'}. Картинка не читается — не улучшаем (verdict «нет»)."""
    import cv2
    KL = _kachestvo()
    img = cv2.imread(str(sheet), cv2.IMREAD_COLOR)
    if img is None:
        return {'nuzhno': False, 'verdict': 'нет', 'main': '', 'reasons': 'картинка не читается', 'flags': [], 'mnogo_planov': False}
    d = KL.classify_image(img, None, None)
    return {'nuzhno': d['verdict'] == 'плохой', 'verdict': d['verdict'], 'main': d['main'], 'reasons': d['reasons'],
            'flags': [x['key'] for x in d['flags'] if x['kind'] in ('hard', 'soft')],
            'mnogo_planov': any(x['key'] == 'multi_plan' for x in d['flags'])}      # на листе не один план (квартир ≥ 2) — справка, в вердикт не идёт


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


def zadanie(W: int, H: int, versiya: str = VERSIYA, ploshchad: float | None = None) -> str:
    """Задание версии `versiya` (файл — дословно, md5 сверяется) с размером листа; в конец — «Общая площадь квартиры: X м²» (98б § 5 п.1), если площадь есть и версия не из `BEZ_PLOSHCHADI` (A9e)."""
    path, want = ZADANIYA[versiya]
    raw = path.read_bytes()
    if hashlib.md5(raw).hexdigest() != want:
        raise Otkaz('oshibka', 'md5 задания %s не тот' % versiya)
    t = raw.decode('utf-8').replace('{W}', str(W)).replace('{H}', str(H))
    if ploshchad is not None and versiya not in BEZ_PLOSHCHADI:
        t = t.rstrip('\n') + '\n\n' + stroka_ploshchadi(ploshchad) + '\n'
    return t


def _p4():
    sys.path.insert(0, str(HERE))
    try:
        import try_ploshchad
    finally:
        sys.path.remove(str(HERE))
    return try_ploshchad


def stroka_ploshchadi(m2: float) -> str:
    """«Общая площадь квартиры: 62,6 м²» — число форматирует тот же `try_ploshchad.stroka_p4` («общая 62,6 м²»), свой формат не заводим."""
    return 'Общая площадь квартиры: ' + _p4().stroka_p4(m2)[len('общая '):]


def ploshchad_obyavleniya(obyavlenie: str) -> dict:
    """Площадь из объявления по ссылке — тем же разбором, что у П4 (`try_ploshchad.ploshchad_p4`, без таблицы и слов человека: улучшатель стартует до «Далее»).
    → {'m2': float|None, 'istochnik': str|None}. Нет площади — строки в задании нет."""
    try:
        r = _p4().ploshchad_p4(None, obyavlenie or '', '')
    except Exception:  # noqa: BLE001 — сбой разбора не роняет шаг: строки просто нет
        return {'m2': None, 'istochnik': None}
    return {'m2': r['m2'], 'istochnik': r['istochnik']}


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


def pustye_pomeshcheniya(svg_path, W: int, H: int, out_path) -> int:
    """A9c: помещение без подписи — пустая `<g class="pomeshchenie" data-nomer="" data-ploshchad="" data-ot-ruki=… data-tip=… data-x=… data-y=…/>`.
    Копия проверки пробы 21 (md5 не меняем) ждёт в группе text; здесь в копию схемы для проверки ставится text в точке (data-x, data-y), и Ф7/Ф10 видят помещение.
    Только для строго пустой группы с data-tip из TIPY и точкой внутри листа; прочее не трогаем (отказ Ф7 остаётся). → сколько таких помещений; 0 — файл не пишется."""
    import xml.etree.ElementTree as ET
    try:
        tree = ET.parse(str(svg_path))
    except ET.ParseError:
        return 0
    root = tree.getroot()
    ns = root.tag[:root.tag.index('}') + 1] if root.tag.startswith('{') else ''
    n = 0
    for g in root:
        if g.get('id') != 'pomeshcheniya':
            continue
        for e in g:
            if e.tag != ns + 'g' or 'pomeshchenie' not in (e.get('class') or '').split() or len(e):
                continue
            if (e.text or '').strip() or e.get('data-tip') not in TIPY or e.get('data-nomer') != '' or e.get('data-ploshchad') != '':
                continue
            try:
                x, y = float(e.get('data-x')), float(e.get('data-y'))
            except (TypeError, ValueError):
                continue
            if not (0 <= x <= W and 0 <= y <= H):
                continue
            t = ET.SubElement(e, ns + 'text', {'x': '%g' % x, 'y': '%g' % (y + 5)})   # проверка берёт точку помещения как y − 5
            t.text = ''
            n += 1
    if n:
        if ns:
            ET.register_namespace('', ns[1:-1])
        tree.write(str(out_path), encoding='utf-8', xml_declaration=False)
    return n


def proverka_chertezha(svg_path, W: int, H: int) -> dict:
    """Проверка стандарта (Ф0–Ф10) копией пробы 21. Вход уже прошёл `svg_iz_otveta` (без DOCTYPE/ENTITY, ≤ 2 МБ).
    Пустая подпись помещения A9c (data-tip + точка) допускается: `pustye_pomeshcheniya`. В `info` — `pustyh_pomeshchenij`."""
    with tempfile.TemporaryDirectory(prefix='proverka-') as td:      # копия для проверки живёт только здесь, сама уходит с выходом из блока
        tmp = Path(td) / 'shema.svg'
        n = pustye_pomeshcheniya(svg_path, W, H, tmp)
        r = _standart().proverit(str(tmp if n else svg_path), W, H)
    r.setdefault('info', {})['пустых_помещений'] = n
    return r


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


# ── ворота совмещения (ответ 103 § 4, «С3»): схема улучшателя легла на исходник? ────────────────────────────────────────────────────────────────

RULES = UL / 'rules.json'


def pravila_sovm(path=None) -> dict:
    """Правила ворот — `uluchsh/rules.json` (с `_why`): выключатель, P и L, пределы преобразования, пороги бинаризации. Код чисел не держит."""
    return json.loads(Path(path or RULES).read_text(encoding='utf-8'))


def _bez_teksta(ink, S: int, frac: float):
    """Оставляет связные куски чернил крупнее `frac` стороны (стены, контур), мелкие («буквы», знаки) убирает."""
    import cv2
    import numpy as np
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), 8)
    keep = np.zeros(n, np.uint8)
    for i in range(1, n):
        if max(st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT]) >= frac * S:
            keep[i] = 1
    return keep[lab]


def _chernila_lista(gray, S: int, R: dict):
    """Чернила листа по фону (закрытие большим ядром — как `ne_plan`): держится на снимках бумаги со своим светом. → (все чернила, без текста)."""
    import cv2
    import numpy as np
    k = max(15, int(R['fon_yadro'] * S)) | 1
    bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(np.float32)
    ink = ((bg - gray.astype(np.float32)) > np.maximum(R['kontrast_min'], R['kontrast_dolya'] * bg)).astype(np.uint8)
    return ink, _bez_teksta(ink, S, R['tekst_dolya'])


def _linii_shemy(gray, S: int, R: dict):
    """Линии схемы (картинка Chrome: тёмное на белом): тёмное минус мелочь (подписи помещений)."""
    ink = (gray < R['shema_seroe']).astype(__import__('numpy').uint8)
    return _bez_teksta(ink, S, R['tekst_dolya'])


def _seroe_do_storony(path, side: int):
    import cv2
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    s = side / float(max(h, w))
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, (max(1, int(round(w * s))), max(1, int(round(h * s)))), interpolation=cv2.INTER_AREA) if s != 1.0 else g


def sovmeshchenie(sheet, png, rules=None) -> dict:
    """Схема `png` (W×H листа) против листа `sheet`: ECC-аффинное совмещение → `pokrytie` (доля чернил стен листа ≤ 1 % стороны от линии схемы) и `lishnee`
    (доля линий схемы без чернил листа рядом). → {'legla', 'prichina', 'pokrytie', 'lishnee', 'povorot_grad', 'masshtab', 'sdvig', 'P', 'L'}.
    Легла = ECC сошёлся, пределы (поворот, масштаб, сдвиг) соблюдены, pokrytie ≥ P и lishnee ≤ L. Ничего не пишет, сети нет (OpenCV)."""
    import cv2
    import math
    import numpy as np
    R = rules or pravila_sovm()
    P, L = float(R['P']), float(R['L'])
    out = {'legla': False, 'prichina': '', 'pokrytie': None, 'lishnee': None, 'povorot_grad': None, 'masshtab': None, 'sdvig': None, 'P': P, 'L': L}
    side = int(R['storona'])
    g1, g2 = _seroe_do_storony(sheet, side), _seroe_do_storony(png, side)
    if g1 is None or g2 is None:
        out['prichina'] = 'картинка листа или схемы не читается'
        return out
    if g1.shape != g2.shape and abs(g1.shape[0] / g1.shape[1] - g2.shape[0] / g2.shape[1]) > R['aspekt_dopusk']:
        out['prichina'] = 'схема другой формы, чем лист (%dx%d и %dx%d)' % (g2.shape[1], g2.shape[0], g1.shape[1], g1.shape[0])
        return out
    if g1.shape != g2.shape:
        g2 = cv2.resize(g2, (g1.shape[1], g1.shape[0]), interpolation=cv2.INTER_AREA)
    h, w = g1.shape
    S = max(h, w)
    ink_all, ink_wall = _chernila_lista(g1, S, R)
    lines = _linii_shemy(g2, S, R)
    if int(ink_wall.sum()) < R['min_pikselej'] or int(lines.sum()) < R['min_pikselej']:
        out['prichina'] = 'на %s нет линий' % ('листе' if int(ink_wall.sum()) < R['min_pikselej'] else 'схеме')
        return out
    d = max(1.0, R['ryadom'] * S)
    dt_s = cv2.distanceTransform((1 - ink_all).astype(np.uint8), cv2.DIST_L2, 3)

    def chisla(Mx):
        """pokrytie и lishnee для линий схемы, переведённых матрицей Mx (None — как есть)."""
        wl = lines if Mx is None else cv2.warpAffine(lines, Mx, (w, h), flags=cv2.INTER_NEAREST + cv2.WARP_INVERSE_MAP)
        dt_l = cv2.distanceTransform((1 - wl).astype(np.uint8), cv2.DIST_L2, 3)
        pk = float((dt_l[ink_wall > 0] <= d).mean())
        ls = float((dt_s[wl > 0] > d).mean()) if int(wl.sum()) else 1.0
        return pk, ls

    # 1) как есть: схему рисуют в размере листа, поэтому вес — у «как есть»; ECC лишь доводит небольшой сдвиг/поворот (ответ 103 § 4)
    pk0, ls0 = chisla(None)
    best = ('как есть', pk0, ls0, 0.0, 1.0, 0.0)
    ecc_zametka = ''
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, int(R['ecc_shagov']), float(R['ecc_dopusk']))
    M = np.eye(2, 3, dtype=np.float32)
    ecc_ok = True
    try:
        for lv in (8, 4, 2, 1):                                        # от грубого к точному; шаги и допуск — на каждый уровень
            sz = (max(8, w // lv), max(8, h // lv))
            sg = max(1.0, R['razmyt'] * S) if lv == 1 else R['razmyt_gruboe']          # грубые уровни — шире размытие (в точках уровня): захват сдвига в несколько процентов
            t_l = cv2.GaussianBlur(cv2.resize(ink_wall.astype(np.float32), sz, interpolation=cv2.INTER_AREA) if lv > 1 else ink_wall.astype(np.float32), (0, 0), sg)
            i_l = cv2.GaussianBlur(cv2.resize(lines.astype(np.float32), sz, interpolation=cv2.INTER_AREA) if lv > 1 else lines.astype(np.float32), (0, 0), sg)
            Ml = M.copy()
            Ml[:, 2] /= lv
            _, Ml = cv2.findTransformECC(t_l, i_l, Ml, cv2.MOTION_AFFINE, crit, None, 5)
            M = Ml.copy()
            M[:, 2] *= lv
    except cv2.error as e:
        ecc_ok = False
        ecc_zametka = 'совмещение не сошлось (ECC: %s)' % str(e).strip().splitlines()[-1][:80]
    if ecc_ok:
        A = M[:, :2]
        sx, sy = math.hypot(A[0, 0], A[1, 0]), math.hypot(A[0, 1], A[1, 1])
        ugol = math.degrees(math.atan2(A[1, 0], A[0, 0]))
        cx, cy = w / 2.0, h / 2.0
        sdvig = math.hypot(A[0, 0] * cx + A[0, 1] * cy + M[0, 2] - cx, A[1, 0] * cx + A[1, 1] * cy + M[1, 2] - cy) / S
        lim = []
        if abs(ugol) > R['povorot_max_grad']:
            lim.append('поворот %.1f° > %g°' % (ugol, R['povorot_max_grad']))
        if not (R['masshtab_min'] <= sx <= R['masshtab_max'] and R['masshtab_min'] <= sy <= R['masshtab_max']):
            lim.append('масштаб %.2f×%.2f вне %g…%g' % (sx, sy, R['masshtab_min'], R['masshtab_max']))
        if sdvig > R['sdvig_max']:
            lim.append('сдвиг %.1f %% стороны > %g %%' % (100 * sdvig, 100 * R['sdvig_max']))
        if lim:
            ecc_zametka = 'ECC ушло за пределы: ' + '; '.join(lim)
        else:                                                          # в пределах — берём лучшее из «как есть» и «после ECC» (по pokrytie − lishnee)
            pk1, ls1 = chisla(M)
            if pk1 - ls1 > pk0 - ls0:
                best = ('ECC', pk1, ls1, ugol, math.sqrt(sx * sy), sdvig)
    _, pokr, lish, ugol, mass, sdv = best
    out.update(povorot_grad=round(ugol, 2), masshtab=round(mass, 3), sdvig=round(sdv, 4), pokrytie=round(pokr, 3), lishnee=round(lish, 3), sovmeshcheno=best[0])
    bad = []
    if pokr < P:
        bad.append('схема закрывает %.0f %% стен листа, нужно ≥ %.0f %%' % (100 * pokr, 100 * P))
    if lish > L:
        bad.append('%.0f %% линий схемы без чернил на листе, допустимо ≤ %.0f %%' % (100 * lish, 100 * L))
    if bad and ecc_zametka:
        bad.append(ecc_zametka)
    out['legla'] = not bad
    out['prichina'] = '; '.join(bad)
    return out


def sovm_vklyuchen(rules=None) -> bool:
    return bool((rules or pravila_sovm()).get('enabled'))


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
    return try_trace._step(name, kind, provider, model, pid='uluchshatel' if ptext else None, pver=pver, ptext=ptext, params=params, inp=inp, out=out,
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


FAKTURA_FILES = ('uluchsh.json', 'zadanie.txt', 'shema.svg', 'uluchsh.webp')
JOB_ID_RX = re.compile(r'^[A-Za-z0-9_-]{1,64}$')


def v_fakturu(d: Path, job_id: str, env=os.environ) -> None:
    """Улучшенное, SVG и задание — в фактуру задания `<фактура>/<id>/uluchsh/` рядом с копией для агента разбора комментариев (план, «Безопасность»).
    Сбой копирования шаг не валит; ничего не удаляет."""
    if not JOB_ID_RX.match(job_id or ''):
        return
    try:
        sys.path.insert(0, str(HERE))
        try:
            import try_trace
        finally:
            sys.path.remove(str(HERE))
        dst = Path(os.path.expanduser(env.get('TRIAL_FAKTURA_DIR') or try_trace.FAKTURA_DEFAULT)) / job_id / 'uluchsh'
        dst.mkdir(parents=True, exist_ok=True)
        for n in FAKTURA_FILES:
            if (d / n).is_file():
                shutil.copyfile(d / n, dst / n)
    except (OSError, ImportError):
        pass


def _final(d: Path, job_id: str, env, rec: dict) -> dict:
    """Итог шага → `uluchsh.json`, и (ok/fail) копия в фактуру."""
    _itog(d, rec)
    if rec.get('state') in ('ok', 'fail'):
        v_fakturu(d, job_id, env)
    return rec


def uluchshit(sheet, wd, job_id: str, snap_dir=None, *, runs_base=None, env=os.environ, agent=None, post=None, svg2png=None, numbers=None,
              now=time.time, obyavlenie: str = '', versiya: str = VERSIYA, sovm: dict | None = None) -> dict:
    """Шаг улучшателя одного задания. → итог {'state', 'why', 'text', 'reshenie', 'sec', 'kesh'} (state None — лист не плохой, шага нет).
    `post(state, why, webp_path|None)` — отправка на сервер (`otpravit`); `agent(prompt, jpeg) → ответ` — по умолчанию `agent_opus(snap_dir)`.
    `obyavlenie` — текст объявления по ссылке (`Ctx.obyavlenie`): из него «Общая площадь квартиры» в конец задания (нет площади — строки нет).
    `versiya` — версия задания (по умолчанию A9d; A9c и A8 — для мерок); она и её md5 — в итоге, в записи шагов (promptVersion) и в ключе кэша.
    `sovm` — правила ворот совмещения (по умолчанию `uluchsh/rules.json`): выключены — шаг как раньше, побайтно; включены — после проверки чертежа схему
    сверяют с листом (`sovmeshchenie`), не легла → `fail`/`chertezh` с причиной, читателю идёт только исходник."""
    t0 = now()
    d = papka(wd)
    d.mkdir(parents=True, exist_ok=True)
    r = reshenie(sheet)
    _trace(wd, job_id, _step('try_uluchsh_reshenie', 'text', 'opencv', 'kachestvo_lista', params={'n_labels': None},
                             out=json.dumps(r, ensure_ascii=False), ms=(now() - t0) * 1000))
    zmd5 = ZADANIYA[versiya][1]
    vor = sovm if sovm is not None else pravila_sovm()
    vorota = sovm_vklyuchen(vor)
    pl = ploshchad_obyavleniya(obyavlenie)
    rec = {'state': None, 'why': None, 'text': '', 'reshenie': r, 'kesh': False, 'zadanie_versiya': versiya, 'zadanie_md5': zmd5, 'ploshchad': pl}
    if not r['nuzhno']:
        return _itog(d, {**rec, 'sec': round(now() - t0, 1)})
    if not vklyuchen(env):
        rec.update(state='off', text='выключатель TRIAL_ULUCHSH выключен — читаем только исходник')
        if post is not None:
            post('off', None, None)
        return _itog(d, {**rec, 'sec': round(now() - t0, 1)})
    if zapret_mnogo_planov(versiya, r):
        rec.update(state=None, why='mnogo_planov', text='на листе несколько квартир — задание %s тут не применяется, читаем только исходник' % versiya)
        return _itog(d, {**rec, 'sec': round(now() - t0, 1)})                       # state None: dlya_chteniya не ждёт, why идёт в «читали» (contracts: z.string().max(24))
    raw_sheet = Path(sheet).read_bytes()
    sheet_sha = sha256(raw_sheet)
    rec['sheet_sha256'] = sheet_sha
    m2z = None if versiya in BEZ_PLOSHCHADI else pl['m2']                   # площадь, что ушла в задание (A9e — никакая)
    kl = '%s|%s|%s' % (sheet_sha, zmd5, m2z)                          # тот же лист, другая версия задания или другая площадь — другой ответ: ключ кэша их несёт
    if vorota:
        kl += '|sovm:' + hashlib.md5(json.dumps(vor, sort_keys=True).encode()).hexdigest()[:8]   # ворота включены — другие P/L = другое решение; выключены — ключ прежний
    sha = sha256(kl.encode())
    have = iz_kesha(sha, d, env)
    if have:
        rec.update(state=have['state'], why=have.get('why'), text=have.get('text', ''), kesh=True, W=have.get('W'), H=have.get('H'))
        _trace(wd, job_id, _step('try_uluchshatel', 'vision', 'cache', '-', params={'kesh': True, 'sheet_sha256': sheet_sha, 'zadanie': versiya},
                                 out=json.dumps({k: rec[k] for k in ('state', 'why', 'text')}, ensure_ascii=False), ok=rec['state'] == 'ok',
                                 ekind=None if rec['state'] == 'ok' else rec['why'], emsg=None if rec['state'] == 'ok' else rec['text']))
        if post is not None:
            post(rec['state'], rec['why'], d / 'uluchsh.webp' if (d / 'uluchsh.webp').is_file() else None)
        return _final(d, job_id, env, {**rec, 'sec': round(now() - t0, 1)})

    busy = zanyato(runs_base, env, numbers) if runs_base else None
    if busy:
        rec.update(state='fail', why=busy.why, text=busy.text)
        _trace(wd, job_id, _step('try_uluchshatel', 'vision', 'claude-subscription', 'claude-opus-5-5', params={'zadanie': versiya}, ok=False, ekind=busy.why,
                                 emsg=busy.text))
        if post is not None:
            post('fail', busy.why, None)
        return _final(d, job_id, env, {**rec, 'sec': round(now() - t0, 1)})

    if post is not None:
        post('wait', None, None)
    _itog(d, {**rec, 'state': 'wait'})
    img, W, H = jpeg_lista(sheet)
    rec.update(W=W, H=H)
    prompt = ''
    raw = None
    t1 = now()
    try:
        prompt = zadanie(W, H, versiya, m2z)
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
            if vorota:
                try:
                    sv = sovmeshchenie(sheet, d / 'shema.png', vor)
                except Exception as e:  # noqa: BLE001 — сбой самих ворот не отнимает улучшение: как до ворот, причина в записи
                    sv = {'legla': None, 'prichina': '', 'oshibka': '%s: %s' % (type(e).__name__, str(e)[:120])}
                rec['sovmeshchenie'] = sv
                if sv['legla'] is False:
                    rec.update(state='fail', why='chertezh', text=('схема не совпала с вашим планом — строим по исходнику: ' + sv['prichina'])[:500])
        else:
            rec.update(state='fail', why='chertezh', text='; '.join(chk['prichiny'])[:500])
    except Otkaz as e:
        rec.update(state='fail', why=e.why, text=e.text)
    ok = rec['state'] == 'ok'
    _trace(wd, job_id, _step('try_uluchshatel', 'vision', 'claude-subscription', 'claude-opus-5-5', ptext=prompt or None,
                             pver='%s md5 %s' % (versiya, zmd5[:8]),
                             params={'effort': EFFORT, 'W': W, 'H': H, 'sheet_sha256': sheet_sha, 'zadanie': versiya, 'ploshchad_m2': m2z,
                                     **({'sovmeshchenie': rec['sovmeshchenie']} if 'sovmeshchenie' in rec else {})},
                             inp=json.dumps({'kartinka': str(sheet), 'sha256': sheet_sha}),
                             out=raw, ok=ok, ekind=None if ok else rec['why'], emsg=None if ok else rec['text'], ms=(now() - t1) * 1000))
    v_kesh(sha, d, rec, env)
    if post is not None:
        post(rec['state'], rec['why'], d / 'uluchsh.webp' if (d / 'uluchsh.webp').is_file() else None)
    return _final(d, job_id, env, {**rec, 'sec': round(now() - t0, 1)})


def zadanie_dlya_okna(wd, job_id: str) -> dict | None:
    """Задание, как ушло агенту в этом прогоне (кнопка «Задание» в окне Э2, совет 110 § 1): тот же разбор трассы, что у итога
    (`try_etazhi.zadanie_uluchsh_iz`). Агент не звался (кэш, выкл, лимит) — None. Сбой разбора — None: отправку состояния не валит."""
    try:
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import try_etazhi
        return try_etazhi.zadanie_uluchsh_iz(trace_file(wd, job_id))
    except Exception:  # noqa: BLE001
        return None


def otpravit(post_json, job_id: str, wd=None):
    """`post(state, why, webp)` для `uluchshit` поверх `post_json(путь, тело) → код` воркера: `POST /api/trial/worker/<id>/uluchsh`. Сбой отправки шаг не валит.
    `wd` — папка задания: к ok/fail прикладывается задание, как ушло (`zadanie_dlya_okna`); сервер кладёт его к заданиям владельца."""
    def post(state: str, why, webp) -> int | None:
        body = {'id': job_id, 'state': state, 'why': why}
        if webp is not None:
            data = Path(webp).read_bytes()
            if len(data) <= WEBP_MAX:
                body['webp'] = base64.b64encode(data).decode('ascii')
        if wd is not None and state in ('ok', 'fail') and (z := zadanie_dlya_okna(wd, job_id)):
            body['zadanie'] = z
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


def post_json_url(url: str, token: str, tries: int = 3):
    """`post_json(путь, тело) → код` по HTTP с Bearer воркера (как `try_etazhi.post_sverka`: процесс шага шлёт сам). 5xx и сеть — повтор; 4xx — сразу."""
    import urllib.error
    import urllib.request

    def post_json(path: str, body: dict):
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        st = None
        for i in range(tries):
            req = urllib.request.Request(url.rstrip('/') + path, data=data, method='POST',
                                         headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {token}'})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                st = e.code
                if st < 500:
                    return st
            except (urllib.error.URLError, OSError):
                st = None
            time.sleep(2.0 * (i + 1))
        return st
    return post_json


def job(workdir, job_id: str, sheet, snap_dir, runs_dir=None, obyavlenie_file=None, versiya: str = VERSIYA, env=os.environ, post_json=None) -> dict:
    """Фоновый процесс шага (запускает `try_etazhi.spawn_uluchsh` в фазе «таблица»): шаг целиком + отправка на сервер. Любой сбой — итог fail/oshibka
    в `uluchsh.json` и на сервер, чтобы чтение не ждало зря. Объявление — файл с текстом (площадь из него в задание)."""
    wd = Path(workdir)
    ob = ''
    if obyavlenie_file:
        try:
            ob = Path(obyavlenie_file).read_text(encoding='utf-8', errors='replace')
        except OSError:
            ob = ''
    if post_json is None:
        url, token = env.get('TRIAL_API_URL', 'https://remont-lab.online'), env.get('TRIAL_WORKER_TOKEN', '')
        post_json = post_json_url(url, token) if token else None
    post = otpravit(post_json, job_id, wd) if post_json else None
    try:
        return uluchshit(sheet, wd, job_id, snap_dir, runs_base=Path(runs_dir) if runs_dir else None, env=env, post=post, obyavlenie=ob, versiya=versiya)
    except Exception as e:  # noqa: BLE001 — шаг служебный: сбой не должен молча держать чтение
        d = papka(wd)
        d.mkdir(parents=True, exist_ok=True)
        rec = {'state': 'fail', 'why': 'oshibka', 'text': 'сбой шага: %s: %s' % (type(e).__name__, str(e)[:300]), 'zadanie_versiya': versiya}
        try:
            _itog(d, rec)
        except OSError:
            pass
        if post is not None:
            post('fail', 'oshibka', None)
        return rec


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) == 2 and a[0] == 'reshenie':
        print(json.dumps(reshenie(a[1]), ensure_ascii=False, indent=1))
        return 0
    if len(a) == 3 and a[0] == 'sovmeshchenie':
        print(json.dumps(sovmeshchenie(a[1], a[2]), ensure_ascii=False, indent=1))
        return 0
    if a and a[0] == 'job':
        import argparse
        ap = argparse.ArgumentParser(prog='try_uluchshatel.py job')
        ap.add_argument('--workdir', required=True)
        ap.add_argument('--job-id', required=True)
        ap.add_argument('--sheet', required=True)
        ap.add_argument('--snap-dir', required=True)
        ap.add_argument('--runs-dir')
        ap.add_argument('--obyavlenie-file')
        ap.add_argument('--versiya', default=VERSIYA, choices=sorted(ZADANIYA))
        p = ap.parse_args(a[1:])
        rec = job(p.workdir, p.job_id, p.sheet, p.snap_dir, p.runs_dir, p.obyavlenie_file, p.versiya)
        print(json.dumps({k: rec.get(k) for k in ('state', 'why', 'text', 'sec', 'zadanie_versiya')}, ensure_ascii=False))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
