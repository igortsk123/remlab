"""Серые коробки мебели в /try (план serye-korobki-01, T-20261208-29; владелец TG 4698, 4788): поле `furniture` ответа нейросети → коробки на плане 2D
(`result.panels[].furniture`, см) и в плане для 3D (planwalk: `height` и признак `x-tovar`). Центр, размер и поворот — РОВНО как в ответе (ADR-0543):
кодом ничего не двигаем и не режем. «Тёплая» коробка — в каталоге есть товар такой роли в наличии, «серая» — пока нет.
Правила и выключатель — `tools/scout/rules/try-korobki.json` (по умолчанию ВЫКЛ: ничего не читаем и не меняем). Роли каталога — запрос только на чтение;
база не ответила — коробок нет (не называть товар отсутствующим по сбою). Тесты — `tests/floorplan/test_try_korobki.py`."""
from __future__ import annotations

import copy
import json
import math
import subprocess
import sys
import time
from pathlib import Path

RULES = Path(__file__).resolve().parents[1] / 'scout' / 'rules' / 'try-korobki.json'
UNIT = {'cm': 1.0, 'm': 100.0, 'mm': 0.1}          # = plan_to_result.UNIT
SQL = "select 'products:' || cat_role from products where in_stock and cat_role is not null"
ROOMS = ('bedroom', 'hall')                        # = `opus_mebel_tur.load_catalog`: кровать, тумба прикроватная, обувница… лежат в room_catalog, не в products
def _katalog_psql():
    """`tools/scout/katalog_psql.py` по пути файла, БЕЗ вставки scout в sys.path (см. `sql_rolej`: модули комнат вставляют его в начало, и `import pipeline` берёт не тот файл)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('katalog_psql_korobki', Path(__file__).resolve().parents[1] / 'scout' / 'katalog_psql.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


PSQL = tuple(_katalog_psql().psql_cmd(('docker', 'exec', '-e', 'PGOPTIONS=-c default_transaction_read_only=on', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab'),
                                      ('-At', '-v', 'ON_ERROR_STOP=1')))   # без `-c <запрос>`: запрос — `sql_rolej()`; Z142: воркер стенда без docker — `REMLAB_CATALOG_PSQL_CMD`


TUR = Path(__file__).resolve().parents[1] / 'scout' / 'rules' / 'opus-mebel-tur.json'   # `roli` — ОДИН список «тип → где искать товар», общий с турами


def sql_rolej(log=print) -> str:
    """Роли каталога ключами тура — `products:<роль>` (в наличии) и `<комната>:<роль>` (room_catalog спальни и прихожей по ТОМУ ЖЕ показу `shown_where`,
    что у туров, `opus_mebel_tur.load_catalog`). Раньше было одно products → кровать, тумба и обувница всегда «серые» (T-20261211-korobki).
    Модули комнат при импорте вставляют `tools/scout` в НАЧАЛО `sys.path` → следующий `import pipeline` в воркере взял бы `scout/pipeline.py` (лезет в сеть, падает;
    проба советника 11.12): `sys.path` возвращается всегда, и при ошибке. Ошибка правила одной комнаты — комната пропущена (строка в журнал), products остаются."""
    parts = [SQL]
    saved = list(sys.path)
    try:
        scout = str(Path(__file__).resolve().parents[1] / 'scout')
        if scout not in sys.path:
            sys.path.append(scout)
        try:
            import catalog_rules as CR             # чистый модуль без импортов; условие «товар можно показать» — одно на всех (приёмка 74 В-P1)
            parts = [f"select 'products:' || p.cat_role from products p where {CR.products_shown_sql()}"]
        except Exception as e:  # noqa: BLE001
            log('коробки мебели: catalog_rules не загрузился (%s: %s) — products только по наличию, без проверки фото' % (type(e).__name__, e))
        import catalog_items as CI                # лёгкий модуль; room_catalog/hall_catalog читают только свои правила
        for room in ROOMS:
            try:
                M = CI._rc(room)
                parts.append(f"select '{room}:' || role from room_catalog where {M.shown_where(M.rules())} and role is not null")
            except Exception as e:  # noqa: BLE001 — одна комната не снимает все коробки
                log('коробки мебели: правило комнаты %s не прочиталось (%s: %s) — роли комнаты пропущены, products остаются' % (room, type(e).__name__, e))
    except Exception as e:  # noqa: BLE001
        log('коробки мебели: модули комнат не загрузились (%s: %s) — роли только из products' % (type(e).__name__, e))
    finally:
        sys.path[:] = saved
    return ' union '.join(f'({p})' for p in parts)


_TUR: dict = {}                                    # {'m': mtime, 'v': {тип: [ключи]}}


def roli_tipov(log=print) -> dict:
    """{тип ответа нейросети: [ключи ролей]} — `roli` из `opus-mebel-tur.json`, как у туров. Типа нет в списке — одна роль `products:<тип>`.
    Файл не прочитан — {} И строка в журнал (раз на новую причину, не на каждый предмет): тогда роли берутся по имени типа, кровать/тумба/обувница станут серыми."""
    try:
        m = TUR.stat().st_mtime
        if _TUR.get('m') != m:
            got = (json.loads(TUR.read_text(encoding='utf-8')).get('roli') or {})
            _TUR.update(m=m, v={str(k): [str(x) for x in v] for k, v in got.items() if isinstance(v, list)}, err=None)
        return _TUR['v']
    except (OSError, ValueError, AttributeError) as e:
        msg = '%s: %s' % (type(e).__name__, e)
        if _TUR.get('err') != msg:
            _TUR['err'] = msg
            log('коробки мебели: файл ролей туров не прочитан (%s) — роли по имени типа, комнатные товары (кровать, тумба, обувница) будут серыми' % msg)
        return {}
PRIZNAK = 'x-tovar'                                # ключ плана 3D; `x-…` строгая схема planwalk пропускает без жалоб


def rules(path: Path | None = None) -> dict:
    try:
        got = json.loads(Path(path or RULES).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def vkl(cfg: dict) -> bool:
    return cfg.get('enabled') is True


# ── Балкон и лоджия — без мебели (владелец TG 3704, «пока»). ОДНО правило на план 2D, кнопку 3D, тур с мебелью, перевыпуск и доработку ──
def bez_mebeli_na_ulice(cfg: dict | None = None) -> bool:
    return (rules() if cfg is None else cfg).get('bez_mebeli_na_ulice') is True


def ulichnaya(r: dict) -> bool:
    """Комната итога (`flags` ∋ `outdoor` — ставит `plan_to_result.ulichnaya`) или запись комнаты версии тура (`outdoor: true`)."""
    return r.get('outdoor') is True or 'outdoor' in (r.get('flags') or [])


def komnaty_itoga(panel: dict) -> list:
    """[(контур см, уличная)] панели итога."""
    return [(r.get('contour'), ulichnaya(r)) for r in panel.get('rooms') or []]


def komnaty_plana(lv: dict, k: float) -> list:
    """То же для этажа плана (кнопка 3D идёт от плана, не от итога)."""
    et = str(Path(__file__).resolve().parent / 'etazhi')
    if et not in sys.path:
        sys.path.append(et)
    import plan_to_result as P2R
    return [([[x * k, y * k] for x, y in r['polygon']], P2R.ulichnaya(r)) for r in lv.get('rooms') or [] if isinstance(r, dict) and r.get('polygon')]


def komnata_mesta(pt, komnaty: list):
    """Комната предмета: из тех, чей контур содержит точку, — наименьшая; ни одна — ближайшая. `komnaty` — [(ключ, Polygon)] (и `opus_mebel_tur.assign`)."""
    inside = [(P.area, key) for key, P in komnaty if P.contains(pt)]
    return min(inside)[1] if inside else min(komnaty, key=lambda x: x[1].distance(pt))[0]


def bez_ulicy(items: list, komnaty: list, cfg: dict | None = None) -> list:
    """Предметы (`c` в см) без тех, чья комната на улице; `komnaty` — [(контур см, уличная)]. Выключено или улицы нет — `items` как есть."""
    if not items or not any(u for _, u in komnaty) or not bez_mebeli_na_ulice(cfg):
        return items
    from shapely.geometry import Point, Polygon
    polys = [(n, Polygon(c).buffer(0)) for n, (c, _) in enumerate(komnaty) if c and len(c) >= 3]
    polys = [(n, P) for n, P in polys if not P.is_empty]
    if not polys:
        return items
    return [it for it in items if not komnaty[komnata_mesta(Point(it['c']), polys)][1]]


_ROLI: dict = {}                                   # {'t': когда, 'v': роли} — один ответ на процесс воркера на `TTL_S`
TTL_S = 600


def roli_kataloga(run=subprocess.run, timeout_s: float = 90) -> set:
    """Роли каталога, где есть товар в наличии. Сбой или пусто — исключение (вызывающий оставляет план без коробок).
    Срок большой: сам запрос — доли секунды, но `docker exec` на загруженной машине шёл 30 с (08.12). Удачный ответ живого запроса помнится 10 мин."""
    zhivoj = run is subprocess.run
    if zhivoj and _ROLI and time.monotonic() - _ROLI['t'] < TTL_S:
        return set(_ROLI['v'])
    p = run([*PSQL, '-c', sql_rolej()], capture_output=True, text=True, timeout=timeout_s)
    if p.returncode != 0:
        raise RuntimeError('база каталога не ответила: ' + (p.stderr or '').strip()[:200])
    got = {s.strip() for s in p.stdout.splitlines() if s.strip()}
    if not got:
        raise RuntimeError('в каталоге ни одной роли с наличием')
    if zhivoj:
        _ROLI.update(t=time.monotonic(), v=frozenset(got))
    return got


def _pair(v) -> tuple | None:
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        return None
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in v):
        return None
    return float(v[0]), float(v[1])


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def predmet(f, k: float, roli: set, cfg: dict) -> dict | None:
    """Предмет ответа → коробка в сантиметрах; None — не рисуем (кривые числа или вещь не стоит на полу: `ne_risuem`)."""
    if not isinstance(f, dict):
        return None
    tip = str(f.get('type') or '').strip().lower()[:60]
    c, size = _pair(f.get('center')), _pair(f.get('size'))
    if not tip or c is None or size is None or size[0] <= 0 or size[1] <= 0 or tip in (cfg.get('ne_risuem') or []):
        return None
    h = _num(f.get('height'))
    h_cm = h * k if h is not None and h > 0 else float((cfg.get('vysota_m') or {}).get(tip, cfg.get('vysota_umolch_m', 0.8))) * 100
    keys = roli_tipov().get(tip) or [f'products:{tip}']                    # тот же список, что у туров; типа в нём нет — роль с тем же именем
    ru = (cfg.get('korotko') or {}).get(tip, tip)
    return {'type': tip, 'c': [round(c[0] * k, 1), round(c[1] * k, 1)], 'w': round(size[0] * k, 1), 'd': round(size[1] * k, 1),
            'rot': round((_num(f.get('rotation')) or 0.0) % 360, 1), 'h': round(h_cm, 1), 'goods': any(k in roli for k in keys),
            'ru': ru, 'en': (cfg.get('en') or {}).get(tip, 'item'), **({'flat': True} if tip in (cfg.get('ploskie') or []) else {})}


def v_result(res: dict, plan: dict, roli: set, cfg: dict) -> int:
    """Коробки в панели итога (`p{i}` = этаж i плана, как у переходника). → сколько коробок положено."""
    k = UNIT.get(plan.get('units', 'cm'), 1.0)
    levels, n = plan.get('levels') or [], 0
    for panel in res.get('panels') or []:
        panel.pop('furniture', None)
        pid = str(panel.get('id') or '')
        i = int(pid[1:]) if pid[:1] == 'p' and pid[1:].isdigit() else -1
        if not 0 <= i < len(levels) or not isinstance(levels[i], dict):
            continue
        got = [x for x in (predmet(f, k, roli, cfg) for f in levels[i].get('furniture') or []) if x]
        got = bez_ulicy(got, komnaty_itoga(panel), cfg)[:int(cfg.get('max_na_etazh', 200))]
        if got:
            panel['furniture'] = got
            n += len(got)
    return n


def v_plan(plan: dict, roli: set, cfg: dict) -> dict:
    """Копия плана для 3D: каждой вещи на полу — высота (из ответа, иначе типовая) в единицах плана и признак `x-tovar`; не на полу — убрана из копии."""
    out = copy.deepcopy(plan)
    k = UNIT.get(out.get('units', 'cm'), 1.0)
    for lv in out.get('levels') or []:
        if not isinstance(lv, dict) or not lv.get('furniture'):
            continue
        komnaty = komnaty_plana(lv, k) if bez_mebeli_na_ulice(cfg) else []
        keep = []
        for f in lv['furniture']:
            p = predmet(f, k, roli, cfg)
            if p is None or not bez_ulicy([p], komnaty, cfg):
                continue
            f['height'] = round(p['h'] / k, 4)
            f[PRIZNAK] = p['goods']
            keep.append(f)
        lv['furniture'] = keep
    return out


def dobavit_v_result(res: dict, plan_path, log=print, cfg: dict | None = None, roli=None) -> int:
    """Шаг /try для 2D: выкл — ничего не читает; сбой — итог как без шага."""
    try:
        cfg = rules() if cfg is None else cfg
        if not vkl(cfg):
            return 0
        plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
        roli_tipov(log)                                  # файл ролей туров не прочитан — строка в журнал сразу, не молча
        n = v_result(res, plan, (roli or roli_kataloga)(), cfg)
        log(f'коробки мебели: на плане {n}')
        return n
    except Exception as e:  # noqa: BLE001 — шаг необязательный: итог не роняем
        log('коробки мебели: сбой %s: %s — план без них' % (type(e).__name__, e))
        return 0


def dobavit_v_plan(plan: dict, log=print, cfg: dict | None = None, roli=None) -> dict:
    """Шаг /try для 3D: выкл или сбой — тот же план."""
    try:
        cfg = rules() if cfg is None else cfg
        if not vkl(cfg) or not any(isinstance(lv, dict) and lv.get('furniture') for lv in plan.get('levels') or []):
            return plan
        roli_tipov(log)
        return v_plan(plan, (roli or roli_kataloga)(), cfg)
    except Exception as e:  # noqa: BLE001 — не отнимать кнопку 3D
        log('коробки мебели в 3D: сбой %s: %s — план как есть' % (type(e).__name__, e))
        return plan
