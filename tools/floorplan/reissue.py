#!/usr/bin/env python3
"""ПЕРЕСБОРКА ГОТОВЫХ ТУРОВ «КАК ЕСТЬ» — команда оператора (план agent-trial-08; T-20261110-05).

Зачем: тур собирается один раз, правки сборщика и страницы (имена товаров, вкладка плана с дверями, порядок комнат) на готовые туры
не попадают. Команда пересобирает данные страницы на ТЕКУЩЕМ коде (`tools/scout/trial_reissue.py`) из сохранённого результата и
последней версии — без нового разбора плана и без нового подбора мебели, 0 $ — и публикует новую версию; сервер закрепляет за туром
текущую витрину (`lib/trial/repo-reissue.ts`). Идёт мимо очереди воркера: сборка — секунды, ответ по каждому туру сразу.
По каждому туру — строка: опубликован (версия, витрина) / пропущен (идёт пересборка агента, срок вышел…) / отказ сборщика (тур прежний).
Что осталось прежним (мебель и исходы комнат) — в строке и в `report.json` папки прогона.

  python tools/floorplan/reissue.py --job <id> [--job <id> …]   # эти туры
  python tools/floorplan/reissue.py --days 7                    # все готовые туры младше 7 дней
  … --dry-run                                                   # собрать и показать, не публиковать
  … --po-otvetu                                                 # мебель ЗАНОВО по ответу нейросети (`opus_mebel_tur`, Z94): тур, собранный из
                                                                # наборов, показывал на 2D мебель, которой нет в 3D; только с --job / --jobs-file
  … --cards each|batch|off                                      # снимки карточек: по туру сразу (как было) | одной пачкой после
                                                                # прохода и только где поменялись данные или витрина | не снимать
АВТОПЕРЕВЫПУСК (T-20261112-92): после каждой выкладки витрины его зовёт `tools/ops/tour-reissue.sh` (`--days 60 --cards batch`).
«Без изменений» — те же байты данных и та же витрина: ни новой версии, ни карточек. `stale` (агент пересобрал, пока собирали) —
один повтор тура сразу.
«ДЕРЖАТЬ» (T-20261112-92/5, директор 12.11: на main спальни уходят в отказ — туры не трогать, пока не починят): `--hold <файл>` —
id туров построчно (`#` — комментарий) или строка `*` — все; такие туры не собираются и не публикуются, строка отчёта
`skipped/hold`. Обёртка передаёт `~/scout-scenes/tour-reissue-hold.txt`; при `*` она и вовсе не начинает проход.

«ПЕРЕЧИТАТЬ ПЛАНИРОВКУ» (план trial-reparse-01; T-20261111-02) — `--reparse`: исходный лист тура заново через текущий разбор (кэш VLM,
0 $), мебель заново, ОДНА версия с новым `result` — только если сторож регресса чист (`regress.guard_*`) или разница одобрена:
  … --reparse --dry-run [--sheets f.tsv] [--out папка]          # на DEV как на проде (`conveyor.Reparse`), без постановки:
                                                                # таблица «комната: было → стало» и вердикт сторожа по каждому туру
  … --reparse [--approve f.tsv]                                 # боевой: по одной пересборке на воркер, ждёт исход каждой
`--sheets` — TSV «id тура, лист, [файл текста объявления|-]»: лист для пробного прогона (сервер отдаёт лист только воркеру под арендой).
`--approve` — TSV «id тура, ключ находки, [почему]»: адресное одобрение конкретной разницы (`<TRIAL_WORK_DIR>/reparse-approve/<id>.json`,
его читает воркер); ключи — из таблицы пробного прогона. Пробный прогон дособирает мебель и при находках сторожа (чтобы «стало» было
видно до одобрения); боевой при неодобренной разнице разбора останавливается до мебели. Из worktree — данные мебели основной копии
(их нет в git): TRIAL_SETS=<копия>/tools/scout/sets3.json, TRIAL_BEDROOM_SETS=<копия>/tools/scout/sets-bedroom.json,
BEDROOM_STYLE_SCORES=<копия>/tools/scout/style-scores-bedroom.json (без банка спален все спальни — `refused/no_products`).
Одобрение пропускает тур, только если одобрены ВСЕ его находки (`regress.verdict`), и «изм.», и «БЛОК».
Окружение — как у воркера (`worker.py`): TRIAL_API_URL, TRIAL_WORKER_TOKEN, TRIAL_WORK_DIR (папка прогона — `<она>/reissue/<время>`).
Код выхода: 0 — всё опубликовано или пропущено штатно, 1 — хотя бы один тур не пересобран из-за сбоя или отказа.
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import worker as wk  # noqa: E402
from conveyor import BUNDLE_MAX_BYTES, child_failure  # noqa: E402
sys.path.append(str(HERE.parent / 'scout'))                  # в конец: свои модули папки — первыми
import cams_gate  # noqa: E402  (ворота «без ракурсов не выкладываем» — одно правило с витриной, T-20261113-17/2)
import priced_vs_3d  # noqa: E402  (сторож «в цене — значит в 3D» и ядро гостиной — одно правило с витриной, T-20261113-23)

READ_MAX = 24 * 1024 * 1024                  # ответ «исходник»: результат (≤ 2 МБ) + версия (≤ 8 МБ), экранированная в JSON
SKIP = ('busy', 'expired', 'not_ready', 'not_found', 'no_bundle')   # пропуски: тур не трогаем, пересборка не сбоила
WHY = {'hold': 'в списке «держать» (--hold) — не перевыпускаем, пока ведущий не снимет', 'busy': 'идёт пересборка агента', 'expired': 'срок тура вышел', 'not_ready': 'тур ещё не готов', 'not_found': 'тура нет',
       'no_bundle': 'файла версии данных нет на сервере — пересобирать не из чего', 'stale': 'версия сменилась, пока собирали'}
ROOMS = ('kept_furniture', 'kept_outcome', 'no_source', 'renamed_rooms', 'mebel_do', 'mebel_posle', 'carried_tiles')
TILE_KEYS = ('set', 'msid_set', 'no_pid', 'no_sid', 'no_tile', 'off_prod', 'box', 'art_set', 'art_off_prod')   # порядок строки «плитки» (Z1803)
ZHURNAL = 'reissue-zhurnal.jsonl'    # <TRIAL_WORK_DIR>/reissue-zhurnal.jsonl — строка на КАЖДЫЙ тур каждого прохода (T-20261218-reissue-mebel)

# ── ДОКЛЕЙКА ОСЕЙ СТЕН старым турам читателя Этажей (ответ советника 137, план try-kosye-steny-3d-01 § 10, `R-TRY-DOKLEIT-OSI`) ──
# Тело стен (А3) строится по `wallAxes` панели результата; у туров, собранных до А3, их нет, а перевыпуск лист не читает — включение до них не доходит.
# Оси берём из сохранённого `plan-clean` задания (тот же план, что видел владелец; `plan_to_result.convert_level` в памяти) и кладём на СКЛАД:
# папка задания живёт сутки (`worker.janitor`), без склада следующий автоперевыпуск собрал бы тур снова по осям — откат кадра.
OSI_DIR = 'wall-axes'                # <TRIAL_WORK_DIR>/wall-axes/<id>.json — уборка воркера берёт только папки заданий и vlm-cache
OSI_TOL_CM = 1.0                     # контур комнаты результата и плана осей: то же число вершин, каждая ±1 см
OSI_NO_PLAN = 'нет plan-clean — оси не доклеены'


def _kontur_sovpal(c1: list, c2: list, tol: float = OSI_TOL_CM) -> bool:
    return len(c1) == len(c2) and all(abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol for a, b in zip(c1, c2))


def osi_iz_plana(path: Path) -> dict:
    """`plan-clean.json` задания → {'panels': {id панели: {'wallAxes', 'rooms': {id комнаты: контур}}}} — `plan_to_result.convert_level`, как у задания."""
    return osi_iz_plana_dict(json.loads(path.read_text(encoding='utf-8')))


def osi_iz_plana_dict(plan: dict) -> dict:
    import importlib.util
    sp = importlib.util.spec_from_file_location('plan_to_result', HERE / 'etazhi' / 'plan_to_result.py')
    P2R = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(P2R)
    k = P2R.UNIT.get(plan.get('units', 'cm'), 1.0)
    out = {}
    for i, lv in enumerate((plan.get('levels') or [])[:6]):
        p = P2R.convert_level(lv, k, i, [])
        out[p['id']] = {'wallAxes': p['wallAxes'], 'rooms': {r['id']: r['contour'] for r in p['rooms']}}
    return {'panels': out}


def _sverit(src: dict, result: dict) -> tuple[dict, int, int]:
    """Оси плана + комнаты СОХРАНЁННОГО результата (после правок агента) → (оси для `trial_reissue --osi`, комнат сошлось, без осей). Комната без пары
    по id и контуру — в `net` с причиной: ей тела стен не будет (`trial_room.OSI_NET`), она остаётся по осям."""
    panels, ok, net = {}, 0, 0
    for p in result.get('panels') or []:
        s = (src.get('panels') or {}).get(p['id'])
        if not s or not s.get('wallAxes'):
            net += len(p.get('rooms') or [])
            continue
        bad = {}
        for r in p.get('rooms') or []:
            c = (s.get('rooms') or {}).get(r['id'])
            if c is None:
                bad[r['id']] = 'в плане осей нет комнаты с этим id'
            elif not _kontur_sovpal(r['contour'], c):
                bad[r['id']] = f'контур не сошёлся с планом осей (±{OSI_TOL_CM:g} см)'
            else:
                ok += 1
        net += len(bad)
        panels[p['id']] = {'wallAxes': s['wallAxes'], 'net': bad}
    return {'panels': panels}, ok, net


def osi_dlya_tura(base: Path, jid: str, result: dict, sklad: Path | None = None) -> tuple[dict | None, str | None]:
    """Оси стен для перевыпуска тура. Только туры читателя Этажей (`result.etazhi.reader`) без `wallAxes` — остальным (VLM, новые после А3) (None, None).
    Склад (`sklad`, по умолчанию `<base>/wall-axes`) → иначе `plan-clean.do-podtyazhki.json`/`plan-clean.json` в папке задания (Б тогда была выключена:
    тур строился до подтяжки), из нескольких проходов — тот, у которого комнаты сошлись все (иначе — больше всех); найденное — на склад.
    → (оси для `trial_reissue --osi` или None, строка журнала: откуда, сколько комнат сошлось / «нет plan-clean — оси не доклеены» — не ошибка)."""
    if (result.get('etazhi') or {}).get('reader') != 'etazhi' or any(p.get('wallAxes') for p in result.get('panels') or []):
        return None, None
    path = (sklad or base / OSI_DIR) / f'{jid}.json'
    src = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None
    if src is None:
        best = None
        for opus in sorted(base.glob(f'{jid}/*/etazhi/run/try-*/opus'), key=lambda x: x.stat().st_mtime, reverse=True):
            pc = next((opus / n for n in ('plan-clean.do-podtyazhki.json', 'plan-clean.json') if (opus / n).is_file()), None)
            if pc is None:
                continue
            cand = {**osi_iz_plana(pc), 'iz': str(pc.relative_to(base))}
            _, ok, net = _sverit(cand, result)
            if best is None or (net, -ok) < best[0]:
                best = ((net, -ok), cand)
            if net == 0:
                break
        if best is None:
            return None, OSI_NO_PLAN
        src = best[1]
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(src, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)
    osi, ok, net = _sverit(src, result)
    osi['iz'] = src.get('iz')
    return osi, f"оси стен из {src.get('iz')}: комнат сошлось {ok}, без осей {net}"


def build(cfg: wk.Cfg, jid: str, d: Path, result: dict, old: str, cmd: list | None = None, osi: dict | None = None) -> tuple[int, dict, Path]:
    """Сборка «как есть» отдельным процессом. → (код выхода, отчёт/отказ сборщика, путь к новой версии). `osi` — доклейка осей стен (`osi_dlya_tura`)."""
    d.mkdir(parents=True, exist_ok=True)
    res_p, old_p, new_p, log_p = d / 'result.json', d / 'bundle-old.json', d / 'bundle-new.json', d / 'reissue.log'
    res_p.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    old_p.write_bytes(old.encode('utf-8'))                         # точные байты прежней версии — для разбора
    cmd = (cmd or [cfg.python, str(HERE.parent / 'scout' / 'trial_reissue.py')]) + [jid, str(res_p), str(old_p), '--out', str(new_p)]
    if osi:
        (d / 'osi.json').write_text(json.dumps(osi, ensure_ascii=False), encoding='utf-8')
        cmd += ['--osi', str(d / 'osi.json')]
    with open(log_p, 'wb') as out:
        try:
            rc = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, cwd=str(HERE.parent.parent), timeout=cfg.bundle_timeout_s,
                                # срок стадии — подбор ракурсов кладёт себя в него (T-20261111-23, `trial_bundle.cams_budget`)
                                env={**os.environ, 'PYTHONUNBUFFERED': '1', 'TRIAL_STAGE_TIMEOUT_S': f'{cfg.bundle_timeout_s:g}'}).returncode
        except subprocess.TimeoutExpired:
            return -1, {'why': f'timeout {cfg.bundle_timeout_s:g} s'}, new_p
    lines = [x for x in log_p.read_text(encoding='utf-8', errors='replace').splitlines() if x.strip()]
    try:
        last = json.loads(lines[-1]) if lines else {}
    except ValueError:
        last = {}
    if rc not in (0, 2):
        last = {'why': child_failure('trial_reissue', rc, log_p)}
    return rc, last, new_p


def po_otvetu(api: wk.Api, cfg: wk.Cfg, jid: str, d: Path, result: dict, old: str, cmd: list | None = None) -> tuple[int, dict, Path]:
    """Мебель заново по ответу нейросети — тот же сборщик и те же аргументы, что у «Подтвердить» (`conveyor.build` с планом агента): предмет без модели
    встаёт бруском своего места. План — с сервера (как у `worker.agent_plan`). → (код выхода, отчёт, путь к версии); она дальше идёт «прежней» в перевыпуск."""
    new_p = d / 'bundle-otvet.json'
    st, body = api.call('GET', f'/api/trial/worker/{jid}/plan', read_max=READ_MAX)
    plan = body.get('plan') if st == 200 and isinstance(body, dict) else None
    if not isinstance(plan, dict):
        return 1, {'why': f'no_plan (http {st})'}, new_p
    d.mkdir(parents=True, exist_ok=True)
    res_p, plan_p, old_p, log_p = d / 'result-otvet.json', d / 'plan.json', d / 'bundle-live.json', d / 'otvet.log'
    res_p.write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
    plan_p.write_text(json.dumps(plan, ensure_ascii=False), encoding='utf-8')
    old_p.write_bytes(old.encode('utf-8'))
    cmd = (cmd or [cfg.python, str(HERE.parent / 'scout' / 'opus_mebel_tur.py')]) + [jid, str(res_p), str(plan_p), '--out', str(new_p),
                                                                                                '--old', str(old_p), '--tovary-iz-zhivogo']   # Z94-хвост: товары живой версии остаются, подбор — только где в ней пусто
    with open(log_p, 'wb') as out:
        try:
            rc = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, cwd=str(HERE.parent.parent), timeout=cfg.bundle_timeout_s,
                                env={**os.environ, 'PYTHONUNBUFFERED': '1', 'TRIAL_STAGE_TIMEOUT_S': f'{cfg.bundle_timeout_s:g}'}).returncode
        except subprocess.TimeoutExpired:
            return -1, {'why': f'timeout {cfg.bundle_timeout_s:g} s'}, new_p
    if rc == 0 and new_p.exists():
        return 0, {}, new_p
    lines = [x for x in log_p.read_text(encoding='utf-8', errors='replace').splitlines() if x.strip()]
    try:
        last = json.loads(lines[-1]) if rc == 2 and lines else {}
    except ValueError:
        last = {}
    return rc or 1, last or {'why': child_failure('opus_mebel_tur', rc, log_p)}, new_p


def furnished_rooms(bundle: dict) -> int:
    return len({v.get('room_id') for v in bundle.get('variants') or [] if v.get('items')})


def fon_bundle(base: Path, jid: str) -> str | None:
    """Текст последней фон-версии тура из папки задания (`<base>/<id>/a1-*/bundle-*-fon.json`, T-20261218-reissue-mebel) или None."""
    found = sorted(glob.glob(str(base / jid / '*' / 'bundle-*-fon.json')), key=os.path.getmtime)
    return Path(found[-1]).read_text(encoding='utf-8') if found else None


SKU_STOREZH = ('tint', 'fam')      # поля товара, которые перенесённый предмет терять не может (подкраска цвета, семья цветов)


def _sku_po_mestu(bundle: dict, rooms) -> dict:
    """{(вариант, модель, x, y, поворот места): sku} предметов и декора вариантов комнат `rooms` (None — всех)."""
    out = {}
    for v in bundle.get('variants') or []:
        if rooms is not None and v.get('room_id') not in rooms:
            continue
        for it in (v.get('items') or []) + (v.get('decor') or []):
            sk = it.get('sku') if isinstance(it, dict) else None
            if isinstance(sk, dict) and sk.get('msid'):
                k = (v.get('id'), sk['msid'], *(round(float(it.get(c) or 0), 1) for c in ('x', 'y', 'rot')))
                out.setdefault(k, sk)
    return out


def poteri_sku(new: dict, old: dict, rooms=None) -> list:
    """СТОРОЖ ПРОХОДА (Z95 п.8, директор 21.12 04:23): у предмета, который перевыпуск ПЕРЕНЁС из прежней версии (комнаты «мебель
    прежняя», тот же вариант, модель и место), не пропало ни одно поле из `SKU_STOREZH`. 21.12 правка поворота стёрла их у 204 туров
    за проход — ничего не заметило. → ['комната/модель: поле', …]."""
    was, now = _sku_po_mestu(old, rooms), _sku_po_mestu(new, rooms)
    return [f'{k[0]}/{k[1]}: {f}' for k, sk in was.items() if k in now for f in SKU_STOREZH
            if sk.get(f) is not None and now[k].get(f) is None]


MEBEL_TOVAR = ('pid', 'msid') + SKU_STOREZH     # товар и его подкраска/семья: «был этот — стал этот»
MEBEL_DOPUSK = 1.0                                # см и градусы: округление при пересчёте, не сдвиг места
POVOROTY = ('rot', 'yaw', 'rotation')


def _chisla(d) -> dict:
    return {k: float(v) for k, v in (d or {}).items() if isinstance(v, (int, float)) and not isinstance(v, bool)} if isinstance(d, dict) else {}


def _predmety(bundle: dict, rooms) -> dict:
    """{(вариант, 'items'|'decor', роль): (sku, место)} предметов и декора вариантов комнат `rooms` (None — всех); место — числа x, y, rot, w, d (предмет)
    или числа `place` (декор)."""
    out = {}
    for v in bundle.get('variants') or []:
        if rooms is not None and v.get('room_id') not in rooms:
            continue
        for kind in ('items', 'decor'):
            for it in v.get(kind) or []:
                if not isinstance(it, dict) or it.get('role') is None:
                    continue
                mesto = _chisla({c: it.get(c) for c in ('x', 'y', 'rot', 'w', 'd')}) if kind == 'items' else _chisla(it.get('place'))
                out.setdefault((v.get('id'), kind, it['role']), (it.get('sku') if isinstance(it.get('sku'), dict) else {}, mesto))
    return out


def _mesto_otlichie(a: dict, b: dict) -> list:
    """Какие числа места разошлись больше допуска; число есть только с одной стороны — тоже расхождение."""
    out = []
    for c in sorted(set(a) | set(b)):
        x, y = a.get(c), b.get(c)
        if x is None or y is None:
            out.append(c)
            continue
        dd = abs(x - y)
        if c in POVOROTY:
            dd = min(dd % 360, 360 - dd % 360)
        if dd > MEBEL_DOPUSK:
            out.append(c)
    return out


def izmeneniya_mebeli(new: dict, old: dict, rooms=None, mesto: bool = True, propazha: bool = True, objyavleno=(), kartiny: bool = False) -> tuple[list, int]:
    """ОБЩАЯ СВЕРКА МЕБЕЛИ (Z95 хвост, директор 21.12 05:10): предмет и декор каждого варианта «было ↔ стало» по ключу (вариант, роль), а не по месту, — подмена
    товара или сдвиг места не прячутся за «предмета не было». Расходится товар (`pid`, `msid`), подкраска или семья (`tint`, `fam`, `SKU_STOREZH` — сверх
    `poteri_sku`: там только потеря), а при `mesto` — ещё и место (x, y, rot, w, d; допуск `MEBEL_DOPUSK`). `propazha` — предмет прежней версии в новой
    пропал; `kartiny` — то же, но только для картин декора (Z94, 21.12: «картина 2» живого тура пропала при перевыпуске «по ответу», а сверка живой версии пропажу не искала). `objyavleno` — {(комната, роль)}, где сборщик сам объявил замену товара (прежний не подошёл месту или пропал из каталога): их товар не сверяем.
    → (['комната/роль: что было → что стало', …], сколько предметов сверено)."""
    was, now = _predmety(old, rooms), _predmety(new, rooms)
    komnata = {v.get('id'): v.get('room_id') for v in (old.get('variants') or []) + (new.get('variants') or [])}
    bad, n = [], 0
    for k, (sk0, m0) in was.items():
        name = f'{komnata.get(k[0]) or k[0]}/{k[2]}'
        if k not in now:
            if propazha or (kartiny and k[1] == 'decor' and str(k[2]).split(' ')[0] == 'картина' and (komnata.get(k[0]), k[2]) not in objyavleno):
                bad.append(f'{name}: предмета нет')
            continue
        n += 1
        sk1, m1 = now[k]
        if (komnata.get(k[0]), k[2]) not in objyavleno:
            bad += [f'{name}: {f} {str(sk0.get(f))[:24]} → {str(sk1.get(f))[:24]}' for f in MEBEL_TOVAR
                    if sk0.get(f) != sk1.get(f) and (f in ('pid', 'msid') or sk0.get(f) is not None)]       # подкраска/семья, которых не было, а теперь есть — не замена
        if mesto:
            bad += [f'{name}: место {c} {m0.get(c)} → {m1.get(c)}' for c in _mesto_otlichie(m0, m1)]
    return bad, n


def poteri_zhivoj(new: dict, live: dict, rep: dict) -> tuple[list, int]:
    """СВЕРКА С ЖИВОЙ ВЕРСИЕЙ при `--old-bundle` / `--old-from` (Z95 п.4, директор 21.12 06:27): прежняя версия — фон-бандл или файл, а не живая; комнаты, где в ней
    мебели не было, сборщик собирает заново, и мебель ЖИВОЙ версии там пропадает или меняется молча. Сверяем живую версию с новой во всех комнатах, где в живой есть
    мебель или декор, КРОМЕ перенесённых из выбранной прежней версии (там расхождение с живой — само восстановление, его объявляет выбор версии), уличных комнат (без мебели
    по правилу, TG 3704), «не мои» (`disowned`) и переименованных. → (расхождения, сколько предметов сверено)."""
    ulica = {e.get('id') for e in new.get('apartment_rooms') or [] if e.get('outdoor')}
    iskl = set(rep.get('kept_furniture') or []) | set(rep.get('disowned') or []) | ulica | set(rep.get('renamed_rooms') or {}) | set((rep.get('renamed_rooms') or {}).values())
    est = {v.get('room_id') for v in live.get('variants') or [] if v.get('items') or v.get('decor')}
    return izmeneniya_mebeli(new, live, est - iskl)


def old_from_list(path: str | None) -> dict:
    """`--old-from`: файл «id тура<TAB>путь к прежней версии (json)», # — комментарий; первая колонка-заголовок `job` пропускается."""
    out = {}
    for ln in open(path, encoding='utf-8') if path else []:
        p = ln.rstrip('\n').split('\t')
        if len(p) >= 2 and not ln.startswith('#') and p[0] != 'job' and wk.TOKEN_RE.match(p[0]):
            out[p[0]] = p[1]
    return out


def one(api: wk.Api, cfg: wk.Cfg, jid: str, run_dir: Path, dry: bool, cmd: list | None = None, cards: str = 'each', old_fon: bool = False,
        otvet: bool = False, otvet_cmd: list | None = None, old_file: str | None = None) -> dict:
    """Один тур: исходник → сборка → публикация. → строка отчёта {id, status, …}. `cards` — снимки карточек: `each` — сразу
    по туру (`cards.spawn`), `batch` — пометка `cards_need` (снимет пачка после прохода), `off` — не снимать."""
    st, src = api.call('GET', f'/api/trial/worker/reissue/{jid}', read_max=READ_MAX)
    if st != 200 or not isinstance(src, dict) or not src.get('ok'):
        why = (src or {}).get('error') if isinstance(src, dict) else None
        return {'id': jid, 'status': 'skipped' if why in SKIP else 'failed', 'why': why or f'http {st}'}
    base = int(src['version'])
    result = src['result']
    if src.get('edits'):                     # правки комнат агента — поверх копии результата, как у пересборок (`conveyor.Rebuild.overlay`)
        import room_edits
        result = room_edits.apply(result, src['edits'])[0]
    if src.get('openingEdits'):              # окна и двери агента — после комнат (`opening_edits.apply`, T-20261110-39)
        import opening_edits
        result = opening_edits.apply(result, src['openingEdits'])[0]
    osi, osi_line = osi_dlya_tura(cfg.base, jid, result)
    old_text, old_from = src['bundle'], 'live'
    if old_fon:                              # --old-bundle: прежняя версия — фон-бандл, если в нём комнат с мебелью больше, чем в живой
        fon = fon_bundle(cfg.base, jid)
        try:
            if fon and furnished_rooms(json.loads(fon)) > furnished_rooms(json.loads(src['bundle'])):
                old_text, old_from = fon, 'fon'
        except ValueError:
            pass
    if old_file:                             # --old-from: прежняя версия — названный файл (починка 21.12: версия тура до порчи подкраски)
        old_text, old_from = Path(old_file).read_text(encoding='utf-8'), 'fajl'
    otvet_p = None
    if otvet:                                # --po-otvetu: мебель заново по ответу нейросети; стены, оси и товары дальше — обычный перевыпуск от этой версии
        rc, rep, new_p = po_otvetu(api, cfg, jid, run_dir / jid, result, old_text, otvet_cmd)
        if rc != 0:
            return {'id': jid, 'status': 'refused' if rc == 2 else 'failed', 'why': rep.get('refusal') or rep.get('why') or f'rc={rc}',
                    'detail': rep.get('detail'), 'from': base}
        old_text, old_from, otvet_p = new_p.read_text(encoding='utf-8'), 'otvet', new_p
    rc, rep, new_p = build(cfg, jid, run_dir / jid, result, old_text, cmd, osi)
    rep = {**rep, 'old_from': old_from}
    if rc == 2:
        return {'id': jid, 'status': 'refused', 'why': rep.get('refusal'), 'detail': rep.get('detail'), 'from': base, 'osi_line': osi_line, 'old_from': old_from}
    if rc != 0 or not new_p.exists():
        return {'id': jid, 'status': 'failed', 'why': rep.get('why') or f'rc={rc}', 'from': base}
    data = new_p.read_bytes()
    if len(data) > BUNDLE_MAX_BYTES:
        return {'id': jid, 'status': 'failed', 'why': 'bundle_too_large', 'from': base}
    # БЕЗ РАКУРСОВ НЕ ПЕРЕВЫПУСКАЕМ (T-20261113-17/2, П1.59): шаг ракурсов сборки тура не уложился (WARN:trial_cams) — у вариантов,
    # где пара была, её нет, и телефон считал бы её сам с зависанием на десятки секунд. Тур остаётся на прежней версии (отказ
    # `no_cams`, проход — rc 1 и строка оператору); комнаты, у которых пары не было и раньше, тур не держат (`cams_gate.lost`)
    lost = poteri_sku(json.loads(data), json.loads(old_text), rep.get('kept_furniture'))
    if lost:
        return {'id': jid, 'status': 'refused', 'why': 'sku_fields_lost', 'from': base,
                'detail': f"у перенесённой мебели пропали поля ({len(lost)}): {', '.join(lost[:6])} — тур на прежней версии, проход остановлен"}
    # СВЕРКА МЕБЕЛИ: «перевыпуск не меняет в мебели ничего, кроме объявленного». Перенесённые комнаты (`kept_furniture`) — против прежней версии целиком (товар,
    # подкраска, семья, место, пропажа предмета); `--po-otvetu` — ещё и против ЖИВОЙ версии: товар, подкраска и семья на том же месте (комната + роль) те же, кроме
    # замен, которые сборщик объявил сам (`<out>.zamena.json`: живой товар не подошёл месту или пропал из каталога); место по ответу нейросети — меняется
    new_j = json.loads(data)
    mb, n_sr = izmeneniya_mebeli(new_j, json.loads(old_text), rep.get('kept_furniture'))
    if otvet:
        zam_p = otvet_p.with_name(otvet_p.name + '.zamena.json')
        zam = {(z['room'], z['role']) for z in json.loads(zam_p.read_text(encoding='utf-8'))} if zam_p.exists() else set()
        mb2, n2 = izmeneniya_mebeli(new_j, json.loads(src['bundle']), None, mesto=False, propazha=False, objyavleno=zam, kartiny=True)   # картина живого тура не пропадает молча
        mb, n_sr = mb + [x for x in mb2 if x not in mb], n_sr + n2
    n_zh = 0
    if old_from in ('fon', 'fajl'):          # прежняя версия — не живая: мебель живой версии в комнатах вне переноса тоже не меняется молча (Z95 п.4)
        mb3, n_zh = poteri_zhivoj(new_j, json.loads(src['bundle']), rep)
        mb, n_sr = mb + [f'живая версия, {x}' for x in mb3 if x not in mb], n_sr + n_zh
    if mb:
        return {'id': jid, 'status': 'refused', 'why': 'mebel_izmenena', 'from': base, 'old_from': old_from,
                'detail': f"перевыпуск изменил мебель ({len(mb)}): {'; '.join(mb[:6])} — тур на прежней версии"}
    gone = cams_gate.lost(json.loads(data), json.loads(src['bundle']))
    if gone:
        return {'id': jid, 'status': 'refused', 'why': 'no_cams', 'from': base,
                'detail': f"нет ракурсов у {len(gone)}: {', '.join(gone[:6])} — шаг ракурсов сборки тура не уложился, тур на прежней версии"}
    # В ЦЕНЕ — ЗНАЧИТ В 3D, ЯДРО ГОСТИНОЙ НА МЕСТЕ (T-20261113-23, П1.62): тот же сторож, что у витрины (`priced_vs_3d.guard`), против
    # прежней версии — держит только НОВЫЕ строки (товар в цене без места в 3D, вариант гостиной без дивана/столика/носителя ТВ);
    # то, что уже было опубликовано, перевыпуск не держит. Сам сторож не сработал — тур выходит, причина в строке отчёта
    g = priced_vs_3d.guard(str(new_p), str(run_dir / jid / 'bundle-old.json'))
    if not g['ok']:
        return {'id': jid, 'status': 'refused', 'why': 'priced_not_3d', 'from': base,
                'detail': f"в цене без 3D или без ядра {len(g['block'])}: {priced_vs_3d.brief(g['block'])} — тур на прежней версии"}
    row = {'id': jid, 'from': base, 'old_from': old_from, 'same_bytes': data == src['bundle'].encode('utf-8'), 'mebel_sverka': n_sr, **{k: rep.get(k) for k in ROOMS},
           **({'priced_3d_error': g['error']} if g['error'] else {}), **({'osi_line': osi_line} if osi_line else {}),
           **({'osi': rep['osi']} if rep.get('osi') else {})}
    if dry:
        return {**row, 'status': 'built'}
    st, r = api.call('POST', f'/api/trial/worker/reissue/{jid}',
                     {'baseVersion': base, 'bundle': data.decode('utf-8'), 'sha256': hashlib.sha256(data).hexdigest()})
    if st == 200 and isinstance(r, dict) and r.get('ok'):
        # «без изменений»: те же байты данных и та же витрина — смотреть агенту нечего, карточки прежние (T-20261112-92)
        same = bool(r.get('repeated')) and r.get('release') not in (None, 'failed') and r.get('release') == r.get('previous')
        if cfg.cards and not same and cards == 'each':   # снимки карточек под новую витрину и данные — в фоне (`cards.spawn`, T-29)
            import cards as CD
            CD.spawn(jid, cfg.base / 'cards', python=cfg.python, log=lambda m: print(m, flush=True))
        return {**row, 'status': 'published', 'version': r.get('version'), 'repeated': r.get('repeated'), 'release': r.get('release'),
                'previous': r.get('previous'), 'unchanged': same, 'cards_need': bool(cfg.cards and not same and cards == 'batch')}
    why = (r or {}).get('error') if isinstance(r, dict) else None
    return {**row, 'status': 'skipped' if why in SKIP + ('stale',) else 'failed', 'why': why or f'http {st}'}


def zhurnal_add(base: Path, r: dict, dry: bool) -> None:
    """Строка в постоянный журнал перевыпусков: когда, тур, исход (опубликован/отказ/пропуск/сбой), версии, комнат с мебелью было → стало.
    Журнал не ломает проход: не записался — молча дальше."""
    keys = ('id', 'status', 'why', 'detail', 'from', 'old_from', 'version', 'mebel_do', 'mebel_posle', 'kept_furniture', 'carried_tiles', 'sec')
    row = {'t': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'dry': dry, **{k: r.get(k) for k in keys if r.get(k) is not None}}
    try:
        path = base / ZHURNAL
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError:
        pass


def hold_list(path: str | None) -> set[str]:
    """Файл «держать»: id туров построчно, «*» — все; пустые строки и `#…` — мимо. Нет файла — пусто."""
    if not path:
        return set()
    try:
        text = Path(path).expanduser().read_text(encoding='utf-8')
    except FileNotFoundError:
        return set()
    return {x.split('#', 1)[0].strip() for x in text.splitlines()} - {''}


def _osi_tail(r: dict) -> str:
    """Хвост строки про доклейку осей стен: откуда, косых с осями, комнаты с новым кадром, отказы комнат."""
    o = r.get('osi') or {}
    if not r.get('osi_line') and not o:
        return ''
    parts = [r.get('osi_line') or '']
    if o.get('paneli'):
        parts.append(f"косых с осями {o.get('kosyh', 0)} (в туре {o.get('kosyh_v_ture', '?')}), новый кадр: {', '.join(o.get('novyj_kadr') or []) or '—'}")
    if o.get('net'):
        parts.append('без осей: ' + '; '.join(f'{k} — {v}' for k, v in list(o['net'].items())[:4]))
    return ' · ' + ' · '.join(x for x in parts if x)


def tiles_tail(r: dict) -> str:
    """Хвост строки: что вышло с плитками фото у перенесённых предметов (`carried_tiles` сборки, Z1803): «плитки: set 12 · msid_set 12 · no_pid 0 …».
    Только у собранного/опубликованного тура и только если сборка отдала счётчики; `set` — всегда, остальные — когда не нули."""
    c = r.get('carried_tiles')
    if r.get('status') not in ('published', 'built') or not isinstance(c, dict):
        return ''
    bits = [f'{k} {c[k]}' for k in TILE_KEYS if isinstance(c.get(k), int) and (k == 'set' or c[k])]
    return ' · плитки: ' + ' · '.join(bits)


def line(r: dict) -> str:
    """Строка оператору по-русски: что вышло и что осталось прежним."""
    return _line(r) + tiles_tail(r) + _osi_tail(r)


def _line(r: dict) -> str:
    s = r['status']
    if s == 'published' and r.get('unchanged'):
        return f"{r['id']}: без изменений (v{r['from']}, витрина {str(r.get('release'))[:12]} — те же данные и страница)"
    if s == 'published':
        rel = 'витрина НЕ закреплена (release_pin_failed)' if r.get('release') == 'failed' else f"витрина {str(r.get('release'))[:12]}"
        ver = f"v{r['from']} → v{r['version']}" + (' (данные те же, обновлена только витрина)' if r.get('repeated') else '')
        kept = ', '.join(r.get('kept_furniture') or []) or '—'
        tail = f"; без источника мебели (отказ с текстом): {', '.join(r['no_source'])}" if r.get('no_source') else ''
        return f"{r['id']}: опубликован {ver}, {rel}; мебель прежняя в комнатах: {kept} {(' (с мебелью %s → %s)' % (r['mebel_do'], r['mebel_posle'])) if r.get('mebel_do') is not None else ''}{' · прежняя — фон-бандл' if r.get('old_from') == 'fon' else ''}{tail}"
    if s == 'built':
        return f"{r['id']}: собран (без публикации), мебель прежняя в: {', '.join(r.get('kept_furniture') or []) or '—'}" + \
            (' · байты те же' if r.get('same_bytes') else '')
    if s == 'skipped':
        return f"{r['id']}: пропущен — {r['why']}: {WHY.get(r['why'], '?')} (тур не тронут)"
    if s == 'refused':
        return f"{r['id']}: отказ сборщика {r['why']} — тур остался прежним ({str(r.get('detail') or '')[:120]})"
    return f"{r['id']}: сбой — {r['why']} (тур остался прежним)"


# ───────────────────────── «перечитать планировку» ─────────────────────────
VERDICT = {'same': 'чисто — прочитано то же самое', 'clean': 'чисто — разницы нет', 'approved': 'чисто — разница одобрена',
           'block': 'блок', 'change': 'улучшение/изменение — нужна приёмка'}


def read_tsv(path: str | None) -> dict:
    """TSV → {id тура: [поля…]}, `#` — комментарий."""
    out: dict = {}
    if path:
        for ln in Path(path).expanduser().read_text(encoding='utf-8').splitlines():
            f = [x.strip() for x in ln.split('\t')]
            if ln.strip() and not ln.startswith('#') and len(f) >= 2:
                out.setdefault(f[0], []).append(f[1:])
    return out


def approvals(cfg: wk.Cfg, path: str | None, write: bool) -> dict:
    """Одобрения: файл `--approve` (по туру — ключи находок) поверх уже записанных в `<base>/reparse-approve/`; `write` — записать для
    воркера (боевой проход)."""
    d = cfg.base / 'reparse-approve'
    got = {}
    for f in d.glob('*.json') if d.is_dir() else []:
        try:
            got[f.stem] = list(json.loads(f.read_text(encoding='utf-8')).get('keys') or [])
        except (OSError, ValueError):
            pass
    for jid, rows in read_tsv(path).items():
        got[jid] = list(dict.fromkeys(r[0] for r in rows))
        if write:
            d.mkdir(parents=True, exist_ok=True)
            (d / f'{jid}.json').write_text(json.dumps({'keys': got[jid], 'why': {r[0]: (r[1] if len(r) > 1 else '') for r in rows},
                                                       'at': time.strftime('%Y-%m-%d %H:%M:%S')}, ensure_ascii=False, indent=1))
    return got


def reparse_source(api: wk.Api, jid: str) -> tuple[dict | None, str | None]:
    """Исходник тура: ручка «перечитать» (`/reparse/<id>`: + текст объявления и снятые комнаты); на сервере без неё — перевыпуска."""
    for path in (f'/api/trial/worker/reparse/{jid}', f'/api/trial/worker/reissue/{jid}'):
        st, src = api.call('GET', path, read_max=READ_MAX)
        if st == 200 and isinstance(src, dict) and src.get('ok'):
            return src, None
        why = (src or {}).get('error') if isinstance(src, dict) else None
        if why in SKIP:
            return None, why
    return None, f'http {st}'


def consented(bundle: str) -> list[str]:
    """Снятые агентом комнаты по самой странице (флаг `approx_consent` у комнаты версии) — когда сервер их не отдаёт."""
    b = json.loads(bundle)
    return [x['id'] for p in (b.get('trial') or {}).get('panels') or [] for x in p.get('rooms') or []
            if 'approx_consent' in (x.get('flags') or [])]


def reparse_dry(api: wk.Api, cfg: wk.Cfg, jid: str, run_dir: Path, sheet: list | None, approved: list) -> dict:
    """Пробный прогон одного тура: `conveyor.Reparse` целиком на DEV (лист — локальный, отправка — в файл) → строка отчёта + таблица."""
    import shutil
    import threading
    from types import SimpleNamespace
    import conveyor
    import regress
    src, why = reparse_source(api, jid)
    if src is None:
        return {'id': jid, 'status': 'skipped' if why in SKIP else 'failed', 'why': why}
    if not sheet:
        return {'id': jid, 'status': 'failed', 'why': 'нет листа в --sheets'}
    path = Path(sheet[0]).expanduser()
    mime = regress.MIME.get(path.suffix.lower(), 'image/png')
    text = src['listingText'] if 'listingText' in src else \
        (Path(sheet[1]).expanduser().read_text(encoding='utf-8') if len(sheet) > 1 and sheet[1] not in ('', '-') else '')
    rel = src['released'] if 'released' in src else consented(src['bundle'])
    wd = run_dir / jid
    wd.mkdir(parents=True, exist_ok=True)
    res_p = wd / 'result-old.json'
    res_p.write_text(json.dumps(src['result'], ensure_ascii=False), encoding='utf-8')
    (wd / 'bundle-old.json').write_bytes(src['bundle'].encode('utf-8'))

    class Dry(conveyor.Reparse):
        def source(self):
            inp = self.wd / 'plan' / ('input' + self.ext)
            inp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, inp)
            return inp

        def send(self, tag, data):
            (self.wd / f'bundle-new-{tag}.json').write_bytes(data)
            self.last, self.outcome = json.loads(data), 'published'
            return True

        def judge(self, page):
            # пробный прогон дособирает тур и при находках: вердикт — по `findings` (ниже), а «стало» с мебелью нужно ведущему,
            # чтобы одобрить разницу по ключам; на проде (`conveyor.Reparse.judge`) «изменение» останавливает сборку до мебели
            super().judge(page)
            return None

    w = wk.Worker(cfg, api)
    lease = {'id': f'dry{jid[:19]}', 'attempt': 1, 'leaseToken': 'dry-run-no-lease'}
    cv = Dry(w, lease, wd, SimpleNamespace(lost=threading.Event()), res_p, jid, rel, text, mime, wk.EXT[mime], src['bundle'],
             edits=src.get('edits') or [], opening_edits=src.get('openingEdits') or [], approved=approved)
    t0 = time.time()
    end = cv.rebuild()
    row = {'id': jid, 'from': int(src['version']), 'end': end, 'sec': round(time.time() - t0), 'text_len': len(text), 'released': rel,
           'edits': len(src.get('edits') or []), 'opening_edits': len(src.get('openingEdits') or []), 'detail': cv.detail}
    if cv.pc is None:
        return {**row, 'status': 'failed', 'why': end.split(':', 1)[-1]}
    same = end == 'published' and cv.new_result is None
    v = 'same' if same else regress.verdict(cv.findings, approved)[0] if end in ('published', 'failed:regress') else None
    page = json.loads(cv.cur_bytes) if cv.cur_bytes else None
    if same:
        page = json.loads(src['bundle'])
    row.update(status='built' if v else 'failed', verdict=v, why=None if v else end.split(':', 1)[-1],
               findings=cv.findings, rows=regress.table_rows(src['result'], cv.new_result or src['result'], cv.pc, json.loads(src['bundle']), page),
               map=cv.map)
    return row


def _side(x: dict | None) -> str:
    if not x:
        return '—'
    g = '' if x.get('goods') is None else f", товаров {x['goods']}"
    return f"{x['name'] or x['id']} [{x['kind']}] {x['area']} м², дв {x['doors']}, ок {x['windows']}, {x.get('state') or '—'}{g}"


def reparse_lines(r: dict) -> list[str]:
    """Тур → строки отчёта: вердикт, затем «комната: было → стало» и находки."""
    if r['status'] != 'built':
        return [f"{r['id']}: {'пропущен' if r['status'] == 'skipped' else 'СБОЙ'} — {r.get('why')}" +
                (f"\n    {r['detail']}" if r.get('detail') else '')]
    out = [f"{r['id']} (v{r['from']}, {r['sec']} с, текст {r['text_len']} зн., правок {r['edits']}+{r['opening_edits']}): "
           f"{VERDICT[r['verdict']]}"]
    for x in r['rows']:
        mark = '' if x['now'] and x['was'] else ' ◀'
        out.append(f"    {x['panel']}: {_side(x['was'])} → {_side(x['now'])}{' · ' + x['why'] if x.get('why') else ''}{mark}")
    for f in r['findings']:
        out.append(f"    {'БЛОК' if f['level'] == 'block' else 'изм.'} {f['text']}  [{f['key']}]")
    return out


def reparse_live(api: wk.Api, cfg: wk.Cfg, jid: str, run_dir: Path, wait_s: float = 3600.0) -> dict:
    """Боевой: копия прежнего (откат) → постановка → ждать исход пересборки (`GET /reparse?id=`)."""
    src, why = reparse_source(api, jid)
    if src is None:
        return {'id': jid, 'status': 'skipped' if why in SKIP else 'failed', 'why': why}
    d = run_dir / jid
    d.mkdir(parents=True, exist_ok=True)
    (d / 'before.json').write_text(json.dumps({'version': src['version'], 'result': src['result']}, ensure_ascii=False), encoding='utf-8')
    (d / 'bundle-before.json').write_bytes(src['bundle'].encode('utf-8'))
    st, r = api.call('POST', '/api/trial/worker/reparse', {'jobId': jid, 'requestId': f"reparse-{time.strftime('%Y%m%d%H%M%S')}-{jid[:6]}"})
    if st != 202 or not isinstance(r, dict):
        why = (r or {}).get('error') if isinstance(r, dict) else None
        return {'id': jid, 'status': 'skipped' if why in SKIP else 'failed', 'why': why or f'http {st}'}
    rid, t0 = r['rebuild']['id'], time.time()
    while time.time() - t0 < wait_s:
        time.sleep(15)
        st, s = api.call('GET', f'/api/trial/worker/reparse?id={rid}')
        if st == 200 and isinstance(s, dict) and s.get('status') in ('done', 'failed'):
            return {'id': jid, 'status': 'published' if s['status'] == 'done' else 'failed', 'from': src['version'],
                    'version': s.get('version'), 'why': s.get('error'), 'detail': s.get('detail'), 'rebuild': rid}
    return {'id': jid, 'status': 'failed', 'why': f'не дождался {wait_s:g} с (пересборка {rid} идёт)', 'rebuild': rid}


def missing_banks(env=os.environ) -> list[str]:
    """Банки мебели, без которых пробная сборка отказывает всем комнатам (`refused/no_products`) и сторож даёт ЛОЖНЫЙ блок
    (T-20261111-02/2: из worktree их нет — они вне git). → «переменная=путь» отсутствующих."""
    scout = HERE.parent / 'scout'
    want = (('TRIAL_SETS', 'sets3.json'), ('TRIAL_BEDROOM_SETS', 'sets-bedroom.json'),
            ('BEDROOM_STYLE_SCORES', 'style-scores-bedroom.json'))
    return [f'{k}={p}' for k, n in want for p in [env.get(k) or str(scout / n)] if not Path(p).is_file()]


def reparse_main(a, api: wk.Api, cfg: wk.Cfg, ids: list) -> int:
    if a.dry_run and cfg.furnish and (miss := missing_banks()):
        print('нет банков мебели — пробный прогон дал бы ложные блоки (комнаты без товаров): ' + ', '.join(miss) +
              ' · из worktree укажите файлы основной копии', file=sys.stderr)
        return 2
    run_dir = Path(a.out).expanduser() if a.out else cfg.base / 'reparse' / time.strftime('%Y%m%d-%H%M%S')
    run_dir.mkdir(parents=True, exist_ok=True)
    appr = approvals(cfg, a.approve, write=not a.dry_run)
    if a.dry_run:                                # пробный прогон пишет сцены в свою папку, живые `~/scout-scenes/trial/<id>` не трогает
        import dataclasses
        cfg = dataclasses.replace(cfg, scenes_root=run_dir / 'scenes')
    sheets = read_tsv(a.sheets)
    rows, lines = [], []
    for jid in ids:
        try:
            r = reparse_dry(api, cfg, jid, run_dir, (sheets.get(jid) or [None])[0], appr.get(jid, [])) if a.dry_run else \
                reparse_live(api, cfg, jid, run_dir)
        except wk.NetError as e:
            r = {'id': jid, 'status': 'failed', 'why': str(e)[:300]}
        rows.append(r)
        ls = reparse_lines(r) if a.dry_run else [f"{jid}: {r['status']} {r.get('why') or ''} v{r.get('from')} → v{r.get('version')}"
                                                  + (f"\n    {r['detail']}" if r.get('detail') else '')]
        lines += ls
        print('\n'.join(ls), flush=True)
    (run_dir / 'report.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    tally: dict = {}
    for r in rows:
        k = VERDICT.get(r.get('verdict')) or (f"сбой: {r.get('why')}" if r['status'] == 'failed' else r['status'])
        tally[k] = tally.get(k, 0) + 1
    tail = f"итого туров {len(rows)}: " + ', '.join(f'{k} — {v}' for k, v in tally.items()) + f' · отчёт {run_dir}'
    (run_dir / 'table.txt').write_text('\n'.join(lines + ['', tail]) + '\n', encoding='utf-8')
    print(tail)
    return 0 if all(r.get('verdict') in ('same', 'clean', 'approved') or r['status'] in ('published', 'skipped') for r in rows) else 1


def sources_main(api: wk.Api, ids: list) -> int:
    """Какие туры получат превью чертежа при «перечитать планировку» (T-20261112-52): живой исходный файл есть (`hasSource`,
    его не снял срок хранения) и превью ещё нет (`hasPreview`). Только чтение, ничего не ставит."""
    n = {'есть файл, без превью': 0, 'превью уже есть': 0, 'файла нет': 0, 'пропущен': 0}
    for jid in ids:
        src, why = reparse_source(api, jid)
        if src is None:
            k, txt = 'пропущен', f'пропущен: {why}'
        elif not src.get('hasSource'):
            k, txt = 'файла нет', 'файла нет (срок хранения снял) — превью не сделать'
        elif src.get('hasPreview'):
            k, txt = 'превью уже есть', 'превью уже есть'
        else:
            k, txt = 'есть файл, без превью', 'есть файл, превью нет — даст «перечитать планировку»'
        n[k] += 1
        print(f'{jid}: {txt}', flush=True)
    print(f'итого туров {len(ids)}: ' + ', '.join(f'{k} — {v}' for k, v in n.items() if v))
    return 0


def main(argv=None, api: wk.Api | None = None, cfg: wk.Cfg | None = None, cmd: list | None = None) -> int:
    ap = argparse.ArgumentParser(description='Пересборка готовых туров «как есть» (оператор)')
    ap.add_argument('--job', action='append', default=[], help='id тура (можно несколько раз)')
    ap.add_argument('--days', type=int, help='все готовые туры младше N дней')
    ap.add_argument('--dry-run', action='store_true', help='собрать, не публиковать')
    ap.add_argument('--cards', choices=('each', 'batch', 'off'), default='each',
                    help='снимки карточек: each — по туру сразу; batch — пачкой после прохода, только где поменялось; off — нет')
    ap.add_argument('--reparse', action='store_true', help='перечитать планировку (новый разбор листа), а не пересборка «как есть»')
    ap.add_argument('--sheets', help='--reparse --dry-run: TSV «id, лист, [текст объявления|-]»')
    ap.add_argument('--approve', help='--reparse: TSV «id, ключ находки, [почему]» — одобренная ведущим разница')
    ap.add_argument('--out', help='папка прогона (по умолчанию <TRIAL_WORK_DIR>/reparse|reissue/<время>)')
    ap.add_argument('--old-bundle', action='store_true', help='прежняя версия — фон-бандл задания (a1-*/bundle-*-fon.json), если в нём комнат с мебелью больше, чем в живой')
    ap.add_argument('--old-from', help='файл «id<TAB>путь»: прежняя версия тура — этот json, а не живая (починка версии, испорченной проходом)')
    ap.add_argument('--po-otvetu', action='store_true', help='мебель заново по ответу нейросети (для туров, собранных из наборов); только с --job / --jobs-file')
    ap.add_argument('--jobs-file', help='файл: id туров построчно (# — комментарий)')
    ap.add_argument('--pause', type=float, default=0, help='пауза между турами, секунд')
    ap.add_argument('--hold', help='файл «держать»: id туров построчно или «*» — такие не пересобираются (skipped/hold)')
    ap.add_argument('--sources', action='store_true', help='только список: у каких туров жив исходный файл (превью чертежа)')
    ap.add_argument('--carry-pids-by-img', action='store_true',
                    help='публичный ключ товара `pid` у перенесённых предметов — по плитке фото (только при одном `sid` на фото; T-20261118-03/9)')
    a = ap.parse_args(argv)
    cfg = cfg or wk.Cfg.from_env()
    if not cfg.token:
        print('нет TRIAL_WORKER_TOKEN', file=sys.stderr)
        return 2
    if a.po_otvetu and a.days:
        ap.error('--po-otvetu меняет мебель тура: только --job или --jobs-file, не --days')
    if not a.job and not a.days and not a.jobs_file:
        ap.error('нужен --job, --jobs-file или --days')
    api = api or wk.Api(cfg)
    if a.carry_pids_by_img and cmd is None:
        cmd = [cfg.python, str(HERE.parent / 'scout' / 'trial_reissue.py'), '--carry-pids-by-img']
    ids = list(dict.fromkeys(x for x in a.job if wk.TOKEN_RE.match(x)))
    if a.jobs_file:
        ids += [x for x in hold_list(a.jobs_file) if wk.TOKEN_RE.match(x) and x not in ids]
    if a.days:
        st, got = api.call('GET', f'/api/trial/worker/reissue?days={int(a.days)}')
        if st != 200 or not isinstance(got, dict):
            print(f'список туров: http {st} {got}', file=sys.stderr)
            return 1
        ids += [j['id'] for j in got.get('jobs') or [] if j['id'] not in ids]
    if a.sources:
        return sources_main(api, ids)
    if a.reparse:
        return reparse_main(a, api, cfg, ids)
    run_dir = Path(a.out).expanduser() if a.out else cfg.base / 'reissue' / time.strftime('%Y%m%d-%H%M%S')
    run_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    held = hold_list(a.hold)
    old_files = old_from_list(a.old_from)
    for jid in ids:
        if '*' in held or jid in held:
            r = {'id': jid, 'status': 'skipped', 'why': 'hold', 'sec': 0}
            rows.append(r)
            zhurnal_add(cfg.base, r, a.dry_run)
            print(line(r), flush=True)
            continue
        if a.pause and rows:
            time.sleep(a.pause)
        t0 = time.monotonic()
        for attempt in (1, 2):               # `stale` — агент пересобрал, пока мы собирали: один повтор от его новой версии
            try:
                r = one(api, cfg, jid, run_dir, a.dry_run, cmd, a.cards, *((True,) if a.old_bundle else ()), **({'otvet': True} if a.po_otvetu else {}),
                        **({'old_file': old_files[jid]} if jid in old_files else {}))
            except wk.NetError as e:
                r = {'id': jid, 'status': 'failed', 'why': str(e)[:300]}
            if not (r['status'] == 'skipped' and r.get('why') == 'stale' and attempt == 1):
                break
            print(f'{jid}: версия сменилась, пока собирали — повтор', flush=True)
        r['sec'] = round(time.monotonic() - t0, 1)
        if r['status'] == 'skipped' and r.get('why') in ('expired', 'not_found'):
            (cfg.base / OSI_DIR / f'{jid}.json').unlink(missing_ok=True)      # тура больше нет — его оси на складе не держим
        rows.append(r)
        zhurnal_add(cfg.base, r, a.dry_run)
        print(line(r), flush=True)
        if r.get('why') == 'mebel_izmenena':     # общая сверка мебели: тур не публикуется, остальные идут дальше
            print(f'WARN:reissue: тур {jid} не перевыпущен — {r.get("detail")}', flush=True)
        if r.get('why') == 'sku_fields_lost':    # сторож прохода: одна потеря — код сборки испорчен, остальные туры не трогаем
            print(f'WARN:reissue: проход остановлен на туре {jid} — {r.get("detail")}; не перевыпущено туров {len(ids) - len(rows)}', flush=True)
            break
    (run_dir / 'report.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    need = [r['id'] for r in rows if r.get('cards_need')]
    if need:                                 # одна служба на пачку (`cards.spawn`): браузер по турам по очереди, а не N сразу
        import cards as CD
        CD.spawn(need, cfg.base / 'cards', python=cfg.python, log=lambda m: print(m, flush=True))
    n = {s: sum(1 for r in rows if r['status'] == s) for s in ('published', 'built', 'skipped', 'refused', 'failed')}
    same = sum(1 for r in rows if r.get('unchanged'))
    if same:
        n['published'] -= same
        n['unchanged'] = same
    print(f"итого туров {len(rows)}: " + ', '.join(f'{k} {v}' for k, v in n.items() if v) + f' · отчёт {run_dir / "report.json"}')
    alarm = izmenilos(rows)
    return 1 if n['refused'] or n['failed'] or alarm else 0


def izmenilos(rows: list) -> bool:
    """УРОК 01.12 (ответ 137, `lessons/dev-ops.md`): «выключатель включён» ≠ «дошло до тура» — проход печатает, сколько туров ИЗМЕНИЛОСЬ, и сколько получили
    оси стен; ждали новый кадр (вклеены оси, в турах есть косые комнаты), а он не сменился ни у одного — ТРЕВОГА, не «ok». → тревога?"""
    built = [r for r in rows if r['status'] in ('built', 'published')]
    changed = sum(1 for r in built if not r.get('same_bytes') and not r.get('unchanged'))
    dano = [r for r in rows if (r.get('osi') or {}).get('paneli')]
    zhdali = sum(1 for r in dano if (r['osi'].get('kosyh_v_ture', r['osi'].get('kosyh')) or 0) > 0)   # косые, которые тур показывает
    kadr = sum(1 for r in dano if r['osi'].get('novyj_kadr'))
    bez_plana = sum(1 for r in rows if r.get('osi_line') == OSI_NO_PLAN)
    print(f'изменилось туров {changed} из {len(built)} собранных; оси стен: доклеены {len(dano)}, с косыми комнатами в туре {zhdali}, кадр сменился {kadr}'
          + (f', без plan-clean {bez_plana}' if bez_plana else ''), flush=True)
    if zhdali and not kadr:
        print(f'ТРЕВОГА: оси стен доклеены {len(dano)} турам, косые комнаты есть у {zhdali}, а кадр не сменился ни у одного — тело стен до туров не дошло',
              flush=True)
        return True
    return False


if __name__ == '__main__':
    sys.exit(main())
