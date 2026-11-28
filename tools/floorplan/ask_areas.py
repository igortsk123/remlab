"""/try — спросить площади у человека (план try-ploshchadi-01, владелец TG 3965/3980/3985).

Читатель подписей — тот же `labels4`, что берёт чтение плана (`pipeline.ensure_vlm`): второго платного вызова нет. Здесь —
ЕДИНСТВЕННОЕ место правила «какой экран показать» и применение чисел человека к плану:

  • `build_ask(raw)` — ответ читателя → `ask.json`: экран (`none` | `check` | `rooms` | `total`) и список комнат с НАЗВАНИЕМ на листе
    (номер в списке = комната читателя; точка `x, y` — сетка 0–1000, как у `labels4`, нужна для номеров на плане);
  • `write_ask(workdir, image, raw_path)` — то же файлом `ask.json` (+ `ask-sheet.jpg` — лист для экрана) в папке задания; воркер
    отправляет его на сайт один раз (`worker.Heartbeat.ask_once`), основное чтение человека не ждёт;
  • `load_person` / `apply_person` — числа человека (после готовности — пересчёт по кэшу, без нового чтения) → общая площадь с
    источником `person` и площади комнат в «золото» стенда тем же полем `area_m2`, что подписи листа, с пометкой `area_src: person`.

Правило экрана (одно): ≥ 3 комнат с площадью ИЛИ с сторонами (площадь = произведение) → не спрашиваем; 1–2 такие (и хотя бы одна из
них у названной комнаты) → «Проверьте и допишите»; названия есть, цифр нет → «Впишите площади комнат»; ни названий, ни цифр → «Укажите
общую площадь». Комнаты без названия в список не попадают (владелец TG 3985): по ним — только общая площадь."""
from __future__ import annotations

import base64
import io
import json
import os
import re
from pathlib import Path

ENOUGH = 3                       # столько комнат с цифрами — и вопрос не нужен
MAX_ROWS = 24                    # в списке экрана — не больше (длиннее — план на несколько этажей, спрашиваем общую)
ROOM_M2 = (0.5, 200.0)           # разумная площадь комнаты; вне — не число комнаты
SHEET_PX = 1100                  # длинная сторона листа на экране вопроса
SHEET_Q = 72                     # качество JPEG листа для экрана
GRID_TOL = 3.0                   # точка комнаты в ответе человека против подписи читателя: |dx|+|dy| в сетке 0–1000 (округления px и сетки)
SCREENS = ('none', 'check', 'rooms', 'total')
CYR = re.compile(r'[а-яё]', re.I)


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def _figure(r: dict) -> float | None:
    """Цифра комнаты, как её напечатали: площадь, а нет её — произведение сторон (`dims_m`). Не уверен (`unsure`) — нет цифры."""
    if r.get('unsure'):
        return None
    a = _num(r.get('area_m2'))
    if a is not None and ROOM_M2[0] <= a <= ROOM_M2[1]:
        return round(a, 2)
    dm = r.get('dims_m')
    if isinstance(dm, (list, tuple)) and len(dm) == 2:
        w, d = _num(dm[0]), _num(dm[1])
        if w and d and 0.3 <= w <= 40 and 0.3 <= d <= 40:
            p = w * d
            return round(p, 1) if ROOM_M2[0] <= p <= ROOM_M2[1] else None
    return None


def _grid(pt) -> tuple[int, int] | None:
    if isinstance(pt, (list, tuple)) and len(pt) == 2 and all(_num(v) is not None for v in pt):
        return max(0, min(1000, int(round(pt[0])))), max(0, min(1000, int(round(pt[1]))))
    return None


def choose_screen(figures: int, rows: list[dict]) -> str:
    """ОДНО правило выбора экрана. `figures` — комнат с цифрой на листе (с названием или без), `rows` — названные комнаты списка."""
    if figures >= ENOUGH:
        return 'none'
    if not rows:
        return 'total'
    return 'check' if any(r['areaM2'] is not None for r in rows) else 'rooms'


def build_ask(raw: dict | None) -> dict:
    """Разобранный ответ `labels4` → вопрос человеку. Нет ответа или он не в виде списка — `total` (хуже не будет: общую площадь
    спросить можно всегда)."""
    rooms = [r for r in ((raw or {}).get('rooms') or []) if isinstance(r, dict)]
    figures = sum(1 for r in rooms if _figure(r) is not None)
    rows = []
    for r in rooms:
        name = ' '.join(str(r.get('name') or '').split())
        pt = _grid(r.get('pt'))
        if not name or pt is None:
            continue
        rows.append({'n': len(rows) + 1, 'name': name[:60], 'x': pt[0], 'y': pt[1], 'areaM2': _figure(r)})
    named = len(rows)
    rows = rows[:MAX_ROWS]
    screen = choose_screen(figures, rows) if named <= MAX_ROWS else ('none' if figures >= ENOUGH else 'total')
    if screen == 'total' or screen == 'none':
        rows = []
    return {'v': 1, 'screen': screen, 'rooms': rows, 'found': sum(1 for r in rows if r['areaM2'] is not None),
            'figures': figures, 'named': named, 'cyr': any(CYR.search(r['name']) for r in rows)}


def sheet_jpeg(image: str | Path) -> bytes | None:
    """Лист для экрана вопроса: JPEG до `SHEET_PX` по длинной стороне. Сбой — None (вопрос уйдёт без картинки)."""
    try:
        from PIL import Image
        im = Image.open(image)
        if im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info):
            rgba = im.convert('RGBA')
            bg = Image.new('RGBA', rgba.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, rgba)
        im = im.convert('RGB')
        k = SHEET_PX / max(im.size)
        if k < 1:
            im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))))
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=SHEET_Q)
        return buf.getvalue()
    except Exception:  # noqa: BLE001 — картинка экрану нужна, но не ценой задания
        return None


def _atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name('.' + path.name + '.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, path)


def write_ask(workdir: Path, image: str | Path, raw_path: Path) -> dict | None:
    """Ответ читателя (`raw-<plan>-labels4.txt`) → `<workdir>/ask.json` (+ `ask-sheet.jpg`, если вопрос есть). Ничего не бросает:
    сбой вопроса не должен ронять чтение плана."""
    try:
        import vlm
        ask = build_ask(vlm.parse(Path(raw_path).read_text()))
        workdir = Path(workdir)
        if ask['screen'] != 'none':
            jpg = sheet_jpeg(image)
            if jpg:
                _atomic(workdir / 'ask-sheet.jpg', jpg)
                ask['sheet'] = True
        _atomic(workdir / 'ask.json', json.dumps(ask, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
        return ask
    except Exception as e:  # noqa: BLE001
        print(f'ask: {type(e).__name__}: {e}', flush=True)
        return None


def ask_payload(workdir: Path) -> dict | None:
    """Что отправить на сайт: `ask.json` и лист (base64). Вопроса нет (`none`) или файла нет — None."""
    try:
        ask = json.loads((Path(workdir) / 'ask.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(ask, dict) or ask.get('screen') not in SCREENS or ask['screen'] == 'none':
        return None
    out = {'ask': {k: v for k, v in ask.items() if k != 'sheet'}}
    if ask.get('sheet'):
        try:
            out['sheet'] = base64.b64encode((Path(workdir) / 'ask-sheet.jpg').read_bytes()).decode('ascii')
        except OSError:
            pass
    return out


# ── числа человека → план ───────────────────────────────────────────────────────────────────────────────────

def load_person(path: str | Path | None) -> dict | None:
    """`person.json` воркера: {"total": м²|null, "rooms": [{"x", "y", "m2"}], "doubtful": bool}. Битое — None; числа вне разумных
    пределов выбрасываем (сайт их уже проверил — это второй заслон на границе воркера)."""
    if not path:
        return None
    try:
        d = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    import listing
    total = _num(d.get('total'))
    if total is not None and not listing.AREA_MIN_M2 <= total <= listing.AREA_MAX_M2:
        total = None
    rooms = []
    for r in d.get('rooms') or []:
        if not isinstance(r, dict):
            continue
        m2, pt = _num(r.get('m2')), _grid([r.get('x'), r.get('y')])
        if m2 is not None and ROOM_M2[0] <= m2 <= ROOM_M2[1] and pt is not None:
            rooms.append({'x': pt[0], 'y': pt[1], 'm2': round(m2, 2)})
    if total is None and not rooms:
        return None
    return {'total': total, 'rooms': rooms, 'doubtful': bool(d.get('doubtful'))}


def apply_person(G: dict, person: dict | None, sheet_area: dict | None, text_area: dict | None,
                 size: tuple[int, int] = (1000, 1000)) -> tuple[dict | None, list, dict | None]:
    """Числа человека → (общая площадь для масштаба, флаги результата, общая площадь, как есть без человека).
    • Комнаты: тому, чья подпись стоит в точке `x, y` (сетка 0–1000, точка — центр подписи читателя, как у `labels4.pt`), — поле
      `area_m2` (как у напечатанной на листе) с `area_src: person`. Сайт шлёт только то, что человек вписал или поправил (число,
      совпавшее с «с плана», остаётся листовым), поэтому его число главнее.
    • Общая: источник `person`; с площадью объявления/листа — по тем же правилам `listing.pick_area` (разошлись > 5 % — не угадываем).
    Человека нет — всё как было (`pick_area(text, sheet)`)."""
    import listing
    base, afl = listing.pick_area(text_area, sheet_area)
    if not person:
        return base, afl, base
    fl = list(afl)
    area = base
    if person['total'] is not None:
        cyr = any(CYR.search(str(g.get('name0') or g.get('name') or '')) for g in G.get('rooms', []))
        mine = {'m2': round(person['total'], 2), 'src': 'text', 'approx': False, 'excl': [], 'conv': 'rooms' if cyr else 'gia',
                'raw': 'со слов человека', 'flags': []}
        pick, pfl = listing.pick_area(mine, sheet_area or text_area)
        fl += pfl                                         # разошлись с листом > 5 % — не угадываем (area_conflict), число человека — свидетель
        if pick:
            area = pick if pick['src'] == 'both' else dict(pick, src='person')   # совпало с листом — лист подтверждает, источник «оба»
            fl.append('area_from_person')
        else:
            area = None
    placed = 0
    W, H = size
    for pr in person['rooms']:
        best = None
        for g in G.get('rooms', []):
            if not g.get('pt'):
                continue
            d = abs(g['pt'][0] * 1000.0 / W - pr['x']) + abs(g['pt'][1] * 1000.0 / H - pr['y'])   # точка G — px листа, ответ — сетка 0–1000
            if d <= GRID_TOL and (best is None or d < best[0]):
                best = (d, g)
        if best is None:
            continue
        g = best[1]                                       # человек видел «с плана» подставленное и поправил — его число главнее
        g['area_m2'], g['area_src'] = pr['m2'], 'person'
        placed += 1
    if placed:
        fl.append('area_from_person')
    if person.get('doubtful'):
        fl.append('person_figures_doubtful')
    return area, list(dict.fromkeys(fl)), base
