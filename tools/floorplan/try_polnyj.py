#!/usr/bin/env python3
"""T-try-steny: /try считает сторожа ПОЛНЫМ путём — тем же, что пересчёт `pereschet_snimkom.py` и стенд (а не коротким `guard(ov)` раннера `run_sb100.agent.py`).

Зачем. Раннер снимка после ответа агента зовёт `guard(ov)` БЕЗ стен и чисел 2б/2в, поэтому звонок «Ст» на /try не появлялся, а ярлык был другим на ≈3 % листов
(8 из 243, находка common 29.11). Полный путь снимка по сохранённому ответу агента: clean_all → наложение заново → стены (`with_walls`) + числа 2б/2в
(`with_ext_live`, как стенд) → сторож `guard(ov)` → ярлык `run_sb100.verdict`. Весь код — из СНИМКА (sys.path = снимок, без репозитория); перед счётом снимок
уже сверен `resolve_snapshot`, после счёта — список модулей, загруженных вне снимка: непустой → отказ. Снимок не пишется (байткод выключен, `vetka_fit` — через `python -B`).

Две части:
  • `step(ctx)` — для `try_etazhi.run_job` после агента: под общей очередью тяжёлых запускает `main()` отдельным процессом питона раннера (`-I`), потом
    ПОДКЛАДЫВАЕТ результат туда, откуда читает `collect` (plan-clean.json, overlay.json, overlay/, guard.json, ярлык в table.tsv); то, что дал раннер, лежит рядом
    (`<opus>/put-agent/*`, `<run>/table.agent.tsv`); кадр проверки `vetka-a/kadry/<лист>__b-opus.png` перерисован по `overlay/fit.json` (`kadr_proverki`, прежний — `put-agent/kadr-agent.png`).
    → None, если всё посчитано (или считать нечего — агент не дал ответа), иначе строка причины.
  • `main()` — сам счёт (`python -I try_polnyj.py --snap … --run … --sid … --plans …`); рабочее и итог — `<run>/<лист>/opus/polnyj/` (`itog.json`: ярлык, звонки,
    справка, примечание). Сам по себе ничего вне этой папки не пишет.
Модуль не импортирует `try_etazhi` (тот запускается как __main__ — второй экземпляр сломал бы `except EtazhiError`)."""
from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ITOG = 'itog.json'
PUT_AGENT = 'put-agent'                                        # то, что дал раннер (короткий путь), — для справки и отладки
POLNYJ_TIMEOUT_S = 1200


def sha(p) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def load(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def outside_modules(snap: str) -> list:
    """Модули, загруженные из /home/pakar мимо снимка (venv и стандартная библиотека не в счёт) → [(имя, путь)]. Как в `pereschet_snimkom.py`."""
    out = []
    py_roots = tuple(os.path.realpath(p) + '/' for p in {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix})
    for nm, m in sorted(sys.modules.items()):
        f = getattr(m, '__file__', None)
        if not f:
            continue
        f = os.path.realpath(f)
        if f.startswith('/home/pakar/') and not f.startswith('/home/pakar/venvs/') and not f.startswith(py_roots) and not f.startswith(snap + '/') and f != os.path.realpath(__file__):
            out.append((nm, f))
    return out


SNIMOK_NE_PROVERKI = ('plan_to_result.py', 'planwalk-src/repo/docs/PROMPT.md', 'run_sb100.agent.py')   # переходник сайта и чтение — проверки их не исполняют


def snimok_ne_repo(vdir, repo: Path | None = None) -> list:
    """T-20261204-68 (совет 237 § 3): модули проверок в снимке `vdir`, не совпадающие с репо (пути внутри снимка); пусто — совпали все. Снимок исполняет СВОИ копии: правка в репо
    без нового снимка молча не работает (повтор по месту посчитал бы «Ст» по-старому). Состав — `REPO_MAP` сборщика, сравнение — как собирает он: файл репо + правки путей."""
    repo = Path(repo or HERE.parents[1])
    ops = str(HERE.parent / 'ops')
    if ops not in sys.path:
        sys.path.append(ops)
    import make_snapshot_sha as sborshchik
    import make_snapshot_sha_pravki as pravki
    vdir = os.path.realpath(vdir)
    raznye = []
    for src, dst in sborshchik.REPO_MAP:
        if dst in SNIMOK_NE_PROVERKI:
            continue
        try:
            zhdyom = pravki.apply(dst, (repo / src).read_text(encoding='utf-8'), vdir)
            if Path(vdir, dst).read_text(encoding='utf-8') != zhdyom:
                raznye.append(dst)
        except (OSError, UnicodeError, pravki.PravkaError):
            raznye.append(dst)
    return raznye


def compute(snap: str, run: str, sid: str, plans: str, plan_path: str | None = None, out: str = 'polnyj', mesto: tuple | None = None) -> dict:
    """Полный путь снимка на одном листе по ответу агента `<run>/<sid>/opus/plan.json` → itog (и файлы в `<run>/<sid>/opus/polnyj/`).
    Цепочка и окружение — копия `pereschet_snimkom.py` (путь `polnyj`); отличие одно: вход — рабочая папка /try, а не сохранённый прогон экзамена.
    `plan_path` / `out` (T-20261130-proverka-gpt): тот же счёт для ДРУГОГО плана (после проверяльщика GPT) в другую папку `<opus>/<out>/`; по умолчанию — как было.
    `mesto` = (план поиска, выправленный лист, fit_g2.json) — T-20261204-68 Б2 (совет 230): те же проверки по НАЙДЕННОМУ положению. План проверок — уже чищенный, тот, что они видели в первый
    раз (`plan_path`, повторно не чистим); меняется один вход — место: замер `overlay_po_poisku.py` вместо своей подгонки. Мерится план, ПОД КОТОРЫЙ искали место (до подтяжки): привязка
    дана в его координатах, а подтянутые стены встают по оси между двойными линиями и замер по чернилам их штрафует. Числа 2б/2в не считаются — они по исходному листу."""
    sys.dont_write_bytecode = True
    snap = os.path.realpath(snap)
    run = os.path.realpath(run)
    d = '%s/%s/opus' % (run, sid)
    wd = d + '/' + out
    os.makedirs(wd, exist_ok=True)
    cache = wd + '/words_flags.json'                           # кэш «слова на листе»: копия кэша раннера (оригинал не трогаем), нет — стартовая копия снимка
    if not os.path.exists(cache):
        src = run + '/words_flags.json'
        if not os.path.exists(src):
            src = snap + '/words_flags.json'
        if os.path.exists(src):
            shutil.copy(src, cache)
        else:
            Path(cache).write_text('{}', encoding='utf-8')
    wrap = wd + '/python-B.sh'                                  # vetka_fit в подпроцессе: тот же python, но без записи байткода в снимок
    with open(wrap, 'w', encoding='utf-8') as f:
        f.write('#!/bin/sh\nexec %s -B "$@"\n' % sys.executable)
    os.chmod(wrap, 0o755)
    for k in ('INK_PALE', 'INK_THICK', 'INK_LAYERS', 'KEEP_FRAME', 'SB_RULES', 'AREA_FLAG_DIR', 'REMLAB_FLOORPLAN', 'CORRECT_V2', 'SOFT_INK'):
        os.environ.pop(k, None)
    os.environ.update(VORONKA_DIR=snap, SB_PLANS_DIR=plans, CLEAN_E004='1', CLEAN_NAMES='1', VETKA_MAX_TOK='32000', WORDS_FLAGS_CACHE=cache,
                      LABELS_SRC='labels5', OVERLAY_PY=wrap)
    sys.path[:0] = [snap]
    import clean_all as CA  # noqa: E402
    import ru_eval as RE  # noqa: E402
    import vetka_a_eval as E  # noqa: E402
    import storozh as S  # noqa: E402
    import overlay_status as OV  # noqa: E402
    import run_sb100 as RS  # noqa: E402  (ярлык исхода — verdict прогонщика СНИМКА)
    for nm, mod in (('clean_all', CA), ('ru_eval', RE), ('storozh', S), ('overlay_status', OV), ('run_sb100', RS)):
        if os.path.dirname(os.path.realpath(mod.__file__)) != snap:
            raise SystemExit('СТОП: %s взят не из снимка: %s' % (nm, mod.__file__))
    if S.RULES != load(snap + '/storozh_rules.json'):
        raise SystemExit('СТОП: S.RULES ≠ storozh_rules.json снимка')
    RE.VK = run                                                 # подписи — labels5 этого задания: <run>/vlm2/<лист>/labels5.json
    E.A = run + '/vetka-a'                                      # картинки листа — <run>/vetka-a/input/<лист>__{b,d}.jpg
    S.PLANS = plans
    live = hasattr(S, 'with_ext_live')                          # снимок со стенами и числами 2б/2в — полная цепочка; старый снимок — как его раннер
    takes_ov = 'ov' in S.guard.__code__.co_varnames[:S.guard.__code__.co_argcount]
    VF = None
    if live:                                                    # как стенд y2: vetka_fit снимка для ext — с CORRECT_V2=1 SOFT_INK=1 на время импорта
        os.environ.update(CORRECT_V2='1', SOFT_INK='1')
        sp = importlib.util.spec_from_file_location('snap_vetka_fit', snap + '/vetka_fit.py')
        VF = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(VF)
        os.environ.pop('CORRECT_V2', None)
        os.environ.pop('SOFT_INK', None)

    gj = d + '/guard.json'
    var = (load(gj).get('вар') if os.path.exists(gj) else None) or 'b'
    plan = load(plan_path or d + '/plan.json')
    sheet ='%s/%s/%s' % (plans, sid, next(n for n in sorted(os.listdir('%s/%s' % (plans, sid))) if n.startswith('plan.')))
    words = CA.words_from_sheet(sheet)
    plan2 = plan if mesto else CA.clean_all(plan, words)[0]
    json.dump(plan2, open(wd + '/plan-clean.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    note = ''
    if mesto:                                                 # сбой или «не проверено» по найденному положению — отказ: остаются проверки первого прохода
        ov = kolonka_po_mestu(snap, wd, *mesto)
    else:
        sheet_n, bled = list_dlya_privyazki(sheet, wd)        # бледный лист — подгонка и наложение по копии с контрастом (T-20261207-06); слова на листе и сторож — по исходному
        try:
            if sheet_n != sheet:
                ov = nalozhenie_blednogo(OV, snap, wd, sheet, sheet_n, bled)
            else:
                ov = OV.column(OV.measure(wd + '/plan-clean.json', sheet, wd + '/overlay'))
                if bled is not None:                           # правило сбойнуло — лист шёл как был, причина видна
                    ov = dict(ov, blednyj_list=bled)
        except Exception as e:  # noqa: BLE001 — как прогонщик: сбой наложения → «не проверено» с причиной
            ov = {'overlay_status': 'не проверено', 'причина': 'сбой: %s: %s' % (type(e).__name__, str(e)[:100])}
    json.dump(ov, open(wd + '/overlay.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    st_ov = (ov or {}).get('overlay_status')
    kw = {}
    if live:
        wcsv = wd + '/overlay/walls.csv'
        ov2 = S.with_walls(ov, wd + '/overlay') if os.path.exists(wcsv) else dict(ov or {})
        wrows = list(csv.DictReader(open(wcsv, encoding='utf-8'))) if os.path.exists(wcsv) else []
        fit = load(wd + '/overlay/fit.json') if os.path.exists(wd + '/overlay/fit.json') else None
        if wrows and fit and ov2 and not mesto:
            imp = {v: '%s/vetka-a/input/%s__%s.jpg' % (run, sid, v) for v in ('d', 'b')}
            try:
                ov2, _st = S.with_ext_live(ov2, sid, plan2, plan, imp['d'], imp['b'], fit, wrows, VF, rules=S.RULES)
            except Exception as ex:  # noqa: BLE001 — исход без чисел 2б/2в, причина — примечанием (как стенд y2 и пересчёт)
                note = 'ext_сбой: %s: %s' % (type(ex).__name__, str(ex)[:160])
        if mesto:                                             # «Ст» (форма, не место) — по замеру первого прохода (совет 235 § 2)
            ov2 = dict(ov2 or {}, ст_по=zamer_pervogo(plan_path))
        else:                                                 # то, что видел сторож, — рядом: повтор по найденному положению судит по нему «Ст»
            try:                                              # служебная запись не роняет проверки: нет файла — повтор откажется, остаётся первый проход
                with open(wd + '/' + OV_STOROZHA, 'w', encoding='utf-8') as fh:
                    json.dump(ov2, fh, ensure_ascii=False, default=str)
            except (OSError, TypeError, ValueError) as ex:
                note = (note + '; ' if note else '') + 'замер для повтора не записан: %s' % type(ex).__name__
        kw['ov'] = ov2
    elif takes_ov:
        kw['ov'] = ov
    S._FITS.clear()
    g = S.guard(sid, var, 'opus', plan2, '%s/%s/opus' % (sid, var), overlay=st_ov, **kw)
    if os.path.exists(gj):                                      # поля раннера (слова на листе, validate) — как были; признаки сторожа — свежие
        g0 = load(gj)
        for k in ('чистка', 'validate'):
            if k in g0 and k not in g:
                g[k] = g0[k]
    json.dump(g, open(wd + '/guard.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    v = RS.verdict(g)
    ext = outside_modules(snap)
    itog = {'verdict': v, 'zvonki': list(g.get('звонки') or []), 'spravka': list(g.get('справка') or []), 'note': note, 'put': 'polnyj' if live else 'snimok-bez-ext',
            'modules_outside': [[nm, f] for nm, f in ext], 'overlay_status': st_ov}
    json.dump(itog, open(wd + '/' + ITOG, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if ext:
        raise SystemExit('СТОП: модули загружены мимо снимка: %s' % '; '.join('%s %s' % x for x in ext))
    return itog


OV_STOROZHA = 'ov-storozh.json'
BLEDNYJ_RULES = HERE / 'etazhi' / 'rules' / 'blednyj_list.json'


def list_dlya_privyazki(sheet: str, wd: str) -> tuple:
    """→ (лист для подгонки, мета | None). Выключатель `etazhi/rules/blednyj_list.json#vkl` ВЫКЛ (или файла нет) — тот же путь, ничего не запускается.
    ВКЛ — `etazhi/blednyj_list.py` ОТДЕЛЬНЫМ процессом (в этом процессе модули репозитория грузить нельзя — `outside_modules`): у бледного листа копия `<wd>/list-kontrast.png`.
    Сбой запуска — лист как был, причина в мете."""
    try:
        if load(str(BLEDNYJ_RULES)).get('vkl') is not True:
            return sheet, None
    except (OSError, ValueError, AttributeError):
        return sheet, None
    try:
        r = subprocess.run([sys.executable, '-B', '-I', str(HERE / 'etazhi' / 'blednyj_list.py'), sheet, wd + '/list-kontrast.png'], capture_output=True, text=True, timeout=300)
        o = json.loads(r.stdout.strip().splitlines()[-1])
        return o['put'], o['meta']
    except (OSError, ValueError, KeyError, IndexError, subprocess.TimeoutExpired) as e:
        return sheet, {'sboj': '%s: %s' % (type(e).__name__, str(e)[:120])}


RANG_STATUSA = {'легло': 2, 'частично': 1, 'не легло': 0}


def klyuch_nalozheniya(kol: dict) -> tuple:
    """Чем лучше колонка наложения: статус (план, стянутый в точку, — ниже «не легло»; «не проверено» — ниже всех), затем «на линии» + «покрыто».
    Сравнивать только колонки, мерянные ПО ОДНОМУ листу."""
    rang = -1 if kol.get('привязка_вырождена') else RANG_STATUSA.get(kol.get('overlay_status'), -2)
    return rang, float(kol.get('на_линии') or 0.0) + float(kol.get('покрыто') or 0.0)


def mera_po_privyazke(snap: str, plan: str, sheet: str, out: str, fit: str) -> dict | None:
    """`overlay_po_poisku.py` без подгонки: замер привязки `fit` (у бледного листа — по копии с контрастом, он делает её сам). Не посчиталось — None."""
    try:
        r = subprocess.run([sys.executable, '-B', '-I', str(HERE / 'overlay_po_poisku.py'), '--snap', snap, '--plan', plan, '--sheet', sheet, '--out', out, '--fit', fit],
                           capture_output=True, text=True, timeout=900)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else None
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def nalozhenie_blednogo(OV, snap: str, wd: str, sheet: str, kopiya: str, meta: dict) -> dict:
    """Бледный лист (T-20261207-06): две привязки — по копии с контрастом и по исходному листу — меряются ОДНОЙ меркой (по копии); берётся лучшая (`klyuch_nalozheniya`).
    Зачем две: по копии подгонка видит бледные линии, но может видеть и лишнее (штамп внизу листа) и встать не туда там, где по исходному вставала верно.
    Итог — в `<wd>/overlay` (fit.json — всегда от настоящей подгонки, `found: fit`), колонка с `blednyj_list`."""
    plan = wd + '/plan-clean.json'
    po_kopii = OV.column(OV.measure(plan, kopiya, wd + '/overlay'))
    ish = wd + '/overlay-ishodnyj'
    vybor, kol = 'по копии', po_kopii
    try:
        OV.measure(plan, sheet, ish)
        fit_ish = load(ish + '/fit.json')
    except Exception:  # noqa: BLE001 — по исходному подгонка не вышла: остаётся копия
        fit_ish = {}
    if fit_ish.get('shift_px') and fit_ish.get('scale_px_per_unit_cm'):
        mera = wd + '/overlay-ishodnyj-mera'
        po_ish = mera_po_privyazke(snap, plan, sheet, mera, ish + '/fit.json')
        if po_ish is not None and klyuch_nalozheniya(po_ish) > klyuch_nalozheniya(po_kopii):
            vybor, kol = 'по исходному листу', po_ish
            os.makedirs(wd + '/overlay', exist_ok=True)
            for n in ('walls.csv', 'ink.json', 'overlay.png'):
                if os.path.exists(mera + '/' + n):
                    shutil.copyfile(mera + '/' + n, wd + '/overlay/' + n)
            shutil.copyfile(ish + '/fit.json', wd + '/overlay/fit.json')
    return dict(kol, blednyj_list=dict(meta or {}, privyazka=vybor))


def zamer_pervogo(plan_path: str) -> dict:
    """Замер, который видел сторож в первый раз (`ov-storozh.json` рядом с планом первого прохода). Нет или битый — отказ: остаются проверки первого прохода."""
    try:
        return load(os.path.join(os.path.dirname(os.path.abspath(str(plan_path))), OV_STOROZHA))
    except (OSError, ValueError) as e:
        raise SystemExit('СТОП: нет замера первого прохода для «Ст»: %s' % e) from e


def kolonka_po_mestu(snap: str, wd: str, plan_mesta: str, sheet2: str, fit_g2: str) -> dict:
    """Колонка наложения плана `plan_mesta` по найденному положению (`overlay_po_poisku.py`, замер и `vetka_fit` — снимка) → dict; walls.csv, fit.json, overlay.png — в `<wd>/overlay`."""
    r = subprocess.run([sys.executable, '-B', '-I', str(HERE / 'overlay_po_poisku.py'), '--snap', snap, '--plan', plan_mesta, '--sheet', sheet2, '--out', wd + '/overlay', '--fit', fit_g2],
                       capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise SystemExit('СТОП: наложение по найденному положению: rc=%d %s' % (r.returncode, (r.stderr or r.stdout)[-200:]))
    kol = json.loads(r.stdout.strip().splitlines()[-1])
    if kol.get('overlay_status') in (None, 'не проверено'):
        raise SystemExit('СТОП: наложение по найденному положению не проверено: %s' % kol.get('причина'))
    return kol


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--snap', required=True)
    ap.add_argument('--run', required=True, help='папка прогона раннера: <лист>/opus/{plan.json,guard.json}, vlm2/, vetka-a/input')
    ap.add_argument('--sid', required=True)
    ap.add_argument('--plans', required=True)
    ap.add_argument('--plan', help='другой план вместо `<opus>/plan.json` (проверяльщик GPT)')
    ap.add_argument('--out', default='polnyj', help='папка результата внутри `<run>/<лист>/opus/`')
    ap.add_argument('--mesto-list', help='лист, выправленный найденной гомографией: счёт по найденному положению (нужны --mesto-fit, --mesto-plan, --plan, свой --out)')
    ap.add_argument('--mesto-fit', help='привязка выправленного листа (fit_g2.json)')
    ap.add_argument('--mesto-plan', help='план, под который искали место (до подтяжки) — его и мерим')
    a = ap.parse_args(argv)
    mesto = (a.mesto_plan, a.mesto_list, a.mesto_fit) if a.mesto_list else None
    if mesto and (not a.mesto_fit or not a.mesto_plan or not a.plan or a.out == 'polnyj'):
        ap.error('--mesto-list требует --mesto-fit, --mesto-plan, --plan и свой --out: результат первого прохода не перетираем')
    itog = compute(a.snap, a.run, a.sid, a.plans, a.plan, a.out, mesto)
    print('[try_polnyj] %s · звонки %s · справка %s%s' % (itog['verdict'], ','.join(itog['zvonki']) or '—', ','.join(itog['spravka']) or '—',
                                                      (' · ' + itog['note']) if itog['note'] else ''), flush=True)
    return 0


# ── те же проверки по найденному положению (Б2) ──────────────────────────────────────────────────────────────

PO_MESTU = 'po-mestu'


def mesto_podtverzhdeno(overlay: dict | None) -> bool:
    """ЕДИНСТВЕННЫЕ ворота «найденному поиском положению можно верить» (T-20261205-01): замер плана до подтяжки по нему — «легло». Всё прочее («частично», «не легло»,
    «не проверено», замера нет) — нет. Кому нужно то же условие, зовут эту функцию, а не пишут своё."""
    return (overlay or {}).get('overlay_status') == 'легло'


def po_mestu(ctx, plan_mesta, sheet2, fit_g2: dict) -> dict | str:
    """Проверки заново по найденному положению (`plan_mesta` до подтяжки на листе `sheet2` с привязкой `fit_g2`), в `<opus>/po-mestu/`; на место раннера НЕ подкладывается. План — тот, что видели проверки (`polnyj/`, а если принят план
    проверяльщика GPT — `proverka-gpt/polnyj/`). → {'verdict', 'guard', 'overlay', 'do': прежний itog} или строка причины."""
    opus = Path(ctx.opus)
    src = opus / 'polnyj'
    with contextlib.suppress(OSError, ValueError):
        if load(opus / 'proverka-gpt' / 'itog.json').get('prinyato') is True:
            src = opus / 'proverka-gpt' / 'polnyj'
    if not (src / ITOG).is_file() or not (src / 'plan-clean.json').is_file():
        return 'нет результата первого прохода (%s)' % src.name
    if not Path(str(plan_mesta)).is_file() or not Path(str(sheet2)).is_file() or not fit_g2:
        return 'нет плана поиска, выправленного листа или привязки'
    wd = opus / PO_MESTU
    wd.mkdir(exist_ok=True)
    (wd / ITOG).write_text('{}', encoding='utf-8')                   # прошлый итог не должен сойти за свежий
    fitj = wd / 'fit-g2.json'
    fitj.write_text(json.dumps(fit_g2, ensure_ascii=False, default=float), encoding='utf-8')
    e = schitat(ctx, plan_path=src / 'plan-clean.json', out=PO_MESTU, mesto=(plan_mesta, sheet2, fitj))
    if e:
        return e
    itog = load(wd / ITOG)
    if not itog.get('verdict'):
        return 'пустой итог'
    return {'verdict': itog['verdict'], 'guard': load(wd / 'guard.json'), 'overlay': load(wd / 'overlay.json'), 'do': load(src / ITOG)}


# ── подкладка результата туда, откуда читает collect ───────────────────────────────────────────────────────────

def _put_table_verdict(run: Path, verdict: str) -> bool:
    """Ярлык листа в `<run>/table.tsv` (строка данных, столбец 1) → `verdict`; прежний файл — `table.agent.tsv`. Нет файла/строки — False."""
    p = Path(run) / 'table.tsv'
    if not p.exists():
        return False
    lines = p.read_text(encoding='utf-8').split('\n')
    k = [i for i, ln in enumerate(lines) if ln.strip() and not ln.startswith('#')]
    if len(k) < 2:
        return False
    row = lines[k[1]].split('\t')
    if len(row) < 2:
        return False
    keep = Path(run) / 'table.agent.tsv'
    if not keep.exists():
        shutil.copy(p, keep)
    row[1] = verdict
    lines[k[1]] = '\t'.join(row)
    tmp = p.with_name('.table.tsv.tmp')
    tmp.write_text('\n'.join(lines), encoding='utf-8')
    os.replace(tmp, p)
    return True


def install(opus: Path, run: Path, src: str = 'polnyj', *, start: dict | None = None, snap: dict | None = None, sheet=None, repo: Path | None = None) -> dict:
    """Результат полного пути (`<opus>/polnyj/*`) — на места раннера, откуда читает `collect`; то, что было, — в `<opus>/put-agent/`. → itog.
    ЗАМОК (T-20261206-19 ч.2, А): на ВЕСЬ `install()` — `fcntl.flock` на `<opus>.lock`. Два установщика на один `opus` (повтор задания, пока жив старый процесс) идут по очереди: второй ждёт первого,
    поэтому `_podobrat_ostatki` (он убирает ВСЕ `<opus>.ustanovka-*`) никогда не трогает папку живого установщика — под замком других живых нет. Замок снимает ядро при смерти процесса.
    ПАСПОРТ (Б): `start` (снимок со старта задания) — паспорт `pasport.json` собирается и кладётся в КОПИЮ до обмена; прежний паспорт из копии уходит всегда. Новый итог и его паспорт встают на место одним
    обменом: чужого паспорта у нового итога не бывает ни в какой момент (в т.ч. при обрыве сразу после обмена). `start` не передан — паспорта в итоге НЕТ новой записи (прежний паспорт не удаляется, а помечается `ustanovki_sboj`: установка без старта в зачёт не идёт). В паспорте
    `ustanovka_put`: `obmen` — обмен папок, `zapasnoj` — две переименования (см. ниже; такое задание в зачёт не идёт).
    ЧИТАТЕЛЬ, ДЕРЖАЩИЙ ПУТЬ ВНУТРИ СТАРОГО `opus` (открытый файл — не страшно, а вот `os.chdir`/долгий обход каталога/относительные пути из старой папки), ПОСЛЕ ОБМЕНА теряет файлы: старая папка уходит в
    `<opus>.ustanovka-<pid>` и удаляется (`rmtree`). Для коротких чтений (открыл и прочитал файл) приемлемо; долго живущим читателям путь надо собирать заново от `opus` на каждое чтение.
    `src` — другая папка результата (проверяльщик GPT: `proverka-gpt/polnyj`); `put-agent/` при этом не перетирается (там уже то, что было до полного пути).

    АТОМАРНО (T-20261206-19, Astra otvet-2): весь прежний итог копируется в соседнюю папку `<opus>.ustanovka-<pid>`, установка (прежняя логика: копия прежнего в put-agent,
    новые файлы, слияние overlay, снятие чужой привязки) выполняется ТОЛЬКО там, потом `opus` и временная папка меняются местами одним системным вызовом `renameat2(RENAME_EXCHANGE)` —
    читатель видит либо прежний итог целиком, либо новый целиком, смеси нет ни в какой момент. Обрыв до обмена оставляет `opus` нетронутым (временная папка — мусор), после обмена —
    уже новым (временная папка с прежним — мусор); мусор убирает следующая установка. Файловая система без обмена — запасной путь из двух переименований с возвратом прежнего (`_zamenit_papku`).
    ЗАПАСНОЙ ПУТЬ (честно): если файловая система не умеет обмен, `opus` на миг отсутствует — между двумя переименованиями (прежний → `<opus>.prezhnij`, новый → `opus`) комплекта НА МЕСТЕ НЕТ;
    читатель в это окно не найдёт папку. Восстановление — при СЛЕДУЮЩЕМ `install()` (он первым делом возвращает прежний итог, потом ставит новый). Обмен есть на ext4 pakardev (проверено ядром 7.0, ctypes `renameat2`).
    Ярлык листа в `<run>/table.tsv` — отдельный файл вне opus, меняется после обмена одним `os.replace` и повторяется при следующей установке (повтор безвреден)."""
    opus, run = Path(opus), Path(run)
    itog: dict = {}

    def napolnit(stage: Path, put: str) -> None:
        itog.update(load(stage / src / ITOG))                  # читаем итог из копии — она снята ПОД замком и после подбора остатков (после обрыва запасного пути `opus` мог отсутствовать — Astra otvet-9)
        _ustanovit_v_papke(stage, src)
        _kontrol('ustanovleno-v-kopii')
        _pasport_v_kopiyu(stage, put, start, snap, sheet, repo)
        _kontrol('pasport-v-kopii')

    def posle(fakt: str, put: str) -> None:
        if start is not None and fakt != put:                   # проба обмена сказала одно, а вышло другое — паспорт нового итога поправить на факт
            _pasport().ispravit_put(opus, fakt)
        _put_table_verdict(run, itog['verdict'])

    ustanovit_v_kopii(opus, napolnit, posle)
    return itog


class IstoriyaNeZapisana(RuntimeError):
    """ЕДИНОЕ ПРАВИЛО (Astra 15): история установок/паспорт не записались — установка копии прервана ДО обмена, прежний комплект и прежний паспорт в `opus` целы. Паспорт нигде не удаляется."""


def _istoriya_ne_zapisana(chto: str, e: BaseException) -> IstoriyaNeZapisana:
    return IstoriyaNeZapisana(f'{chto}: {type(e).__name__}: {e}: установка прервана до обмена, итог не тронут')


def _pometit_posle_obmena(opus: Path, e: BaseException) -> None:
    """ПОСЛЕ обмена прервать установку нельзя; подтверждение факта в паспорт не легло — строка `ustanovki` и так осталась НЕПОДТВЕРЖДЁННОЙ (не в зачёте). Сверх того — пометка `ustanovki_sboj`, если выйдет;
    не вышла — молча (паспорт не удаляется: безопасная сторона уже держит `podtverzhdeno` False)."""
    print(f'[try_polnyj] паспорт задания: факт установки не записан: {type(e).__name__}: {e}', flush=True)
    with contextlib.suppress(Exception):
        _pasport().pometit_sboj(opus, f'{type(e).__name__}: {e}')


def ustanovit_v_kopii(opus: Path, napolnit_fn, posle_fn=None) -> str:
    """ОБЩИЙ УСТАНОВЩИК (T-20261206-19 ч.3, советник 271 п.2): ЛЮБАЯ запись в папку итога `opus` идёт через него — `install()` и замер места (T-21). Под `_zamok` (flock на `<opus>.lock`):
    подбор остатков → копия `opus` рядом (`<opus>.ustanovka-<pid>`) → `napolnit_fn(stage, put)` (пишет ТОЛЬКО в копию; `put` — `obmen`|`zapasnoj`, каким путём встанет, по пробе) → обмен
    (`renameat2` / запасной путь) → `posle_fn(fakt, put)` (по желанию; всё ещё под замком: файлы вне `opus`, поправка паспорта). → `fakt` (`obmen`|`zapasnoj`). Исключение в `napolnit_fn` (или любое до обмена) — `opus` не тронут,
    копия убирается, исключение исходное. Любое исключение ПОСЛЕ обмена — в `posle_fn`, в точке `_kontrol('posle-obmena')`, при поправке `ustanovki` (итог УЖЕ новый) — `PosleObmena(fakt)` (причина — `__cause__`): потребитель знает, что `opus` новый и откатывать/сверять байты не надо.
    `ustanovki` (ч.4): каждый вызов дописывает в паспорт копии строку `{kto, put, podtverzhdeno: False}` (`kto` — `файл.функция` вызвавшего; паспорта нет — не пишется); после обмена строка подтверждается фактом.
    ЕДИНОЕ ПРАВИЛО (Astra 15): история не записалась (строка, паспорт, сбойный паспорт) — `IstoriyaNeZapisana` ДО обмена, `opus` и его паспорт целы; паспорт нигде не удаляется. ВЛОЖЕННЫЙ вызов из `napolnit_fn`/`posle_fn` под тем же замком
    в том же потоке — сразу `RuntimeError` (иначе молчаливое ожидание самого себя `ZAMOK_ZHDAT_S`). Прямых вызовов `_zamok`/`_podobrat_ostatki`/`_zamenit_papku`/`_obmen` снаружи этого модуля быть не должно (сторож-тест `test_no_direct_installers_outside_try_polnyj`):
    без замка подбор остатков сносит копию ЖИВОГО другого установщика. Точки обрыва для испытаний — `_kontrol`: nachalo, kopiya, (то, что зовёт napolnit_fn), posle-obmena."""
    opus = Path(opus)
    fr = sys._getframe(1)
    kto = f'{Path(fr.f_code.co_filename).stem}.{fr.f_code.co_name}'   # кто вызвал — для строки `ustanovki` паспорта (подпись не менять: c2 замер и c3 откат уже зовут)
    with _zamok(opus):
        _podobrat_ostatki(opus)                                # СНАЧАЛА восстановление: после обрыва запасного пути `opus` может отсутствовать
        stage = opus.with_name(f'{opus.name}{USTANOVKA}{os.getpid()}')
        try:
            _kontrol('nachalo')
            shutil.copytree(opus, stage, symlinks=True)
            _kontrol('kopiya')
            put = 'obmen' if _obmen_umeet(opus) else 'zapasnoj'
            napolnit_fn(stage, put)
            try:
                _pasport().dopisat_ustanovku(stage, kto, put)   # строка `ustanovki` (неподтверждённая) — в паспорт КОПИИ (его кладёт install или он остался от прежней установки)
            except Exception as e:  # noqa: BLE001 — история не записалась: установка прерывается ДО обмена, прежний итог цел (Astra 15; раньше — пометка/удаление паспорта и обмен)
                raise _istoriya_ne_zapisana('строка ustanovki не дописана', e) from e
            fakt = _zamenit_papku(opus, stage)
            try:
                _kontrol('posle-obmena')                        # точка ПОСЛЕ обмена — внутри того же правила: любой сбой здесь — `PosleObmena` (Astra 11)
            except Exception as e:  # noqa: BLE001
                raise PosleObmena(fakt, e) from e
        finally:
            shutil.rmtree(stage, ignore_errors=True)            # до обмена — недособранная новая, после — прежняя
        try:
            try:                                                # КАЖДЫЙ раз: строка `ustanovki` — по факту и подтверждена (до обмена она — проба и неподтверждена)
                _pasport().ispravit_ustanovku(opus, fakt)
            except Exception as e:  # noqa: BLE001 — не записалось: строка осталась неподтверждённой (не в зачёте); паспорт не удаляется
                _pometit_posle_obmena(opus, e)
            if posle_fn is not None:
                posle_fn(fakt, put)
        except Exception as e:  # noqa: BLE001 — обмен уже был: потребителю нужно знать, что итог НОВЫЙ (c2 не сверяет байты, c3 не откатывает)
            raise PosleObmena(fakt, e) from e
    return fakt


USTANOVKA = '.ustanovka-'                                      # `<opus>.ustanovka-<pid>` — временная папка рядом с opus (та же файловая система)
PREZHNYJ = '.prezhnij'                                         # `<opus>.prezhnij` — запасной путь без обмена: прежний итог на время двух переименований
PROBA = '.proba-'                                              # `<opus>.proba-<pid>-a|b` — две пустые папки для пробы обмена
ZAMOK_ZHDAT_S = 900.0                                          # сколько ждать чужую установку; дольше — TimeoutError (установка идёт секунды, зависший процесс — аварийный случай)


_ZAMOK_TL = threading.local()                                  # `derzhu` — какие замки держит ЭТОТ поток (flock на новом fd в том же процессе чужим не считается — сам себя не отпустит)


class PosleObmena(Exception):
    """Сбой ПОСЛЕ обмена папок (в `posle_fn`): итог УЖЕ новый, `opus` не тронуть/не откатывать. `.fakt` — каким путём встало (`obmen`|`zapasnoj`); причина — `__cause__`. Сбой ДО обмена — исходное исключение, `opus` цел."""

    def __init__(self, fakt: str, prichina: BaseException | None = None):
        super().__init__(f'после обмена ({fakt}): {type(prichina).__name__}: {prichina}' if prichina is not None else f'после обмена ({fakt})')
        self.fakt = fakt


@contextlib.contextmanager
def _zamok(opus: Path):
    """Исключающий `fcntl.flock` на `<opus>.lock` (файл-замок лежит рядом с `opus`, не внутри — обмен папок его не трогает). Ждёт чужого установщика опросом (LOCK_NB), не вечно."""
    import fcntl
    path = opus.with_name(f'{opus.name}.lock')
    klyuch = os.path.abspath(path)
    derzhu = _ZAMOK_TL.__dict__.setdefault('derzhu', set())
    if klyuch in derzhu:                                        # тот же поток уже под этим замком (install внутри замера и т.п.): ждать самого себя 900 с бессмысленно — сразу ошибка
        raise RuntimeError(f'install: вложенная установка под замком {path.name} в том же потоке (из napolnit_fn/posle_fn вызван ещё один install/ustanovit_v_kopii) — взаимная блокировка')
    with open(path, 'a+') as f:
        t0 = time.time()
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() - t0 > ZAMOK_ZHDAT_S:
                    raise TimeoutError(f'install: замок {path.name} занят чужой установкой дольше {ZAMOK_ZHDAT_S:g} с') from None
                time.sleep(0.05)
        derzhu.add(klyuch)
        try:
            yield
        finally:
            derzhu.discard(klyuch)
            fcntl.flock(f, fcntl.LOCK_UN)


def _obmen_umeet(opus: Path) -> bool:
    """Умеет ли файловая система `opus` обмен (проба на двух пустых папках рядом) — чтобы записать в паспорт копии верный `ustanovka_put` ДО обмена."""
    a, b = (opus.with_name(f'{opus.name}{PROBA}{os.getpid()}-{k}') for k in 'ab')
    try:
        a.mkdir()
        b.mkdir()
        _obmen(a, b)
        return True
    except OSError:
        return False
    finally:
        for d in (a, b):
            shutil.rmtree(d, ignore_errors=True)


def _pasport_v_kopiyu(stage: Path, put: str, start, snap, sheet, repo) -> None:
    """Паспорт — в КОПИЮ до обмена (прежний из неё уходит всегда, но ТОГО ЖЕ задания его история и сбои переходят в новый — Astra 12: второй проход/подтяжка не «очищают» зачёт).
    Прежний паспорт НЕ удаляется до записи нового (запись — временный файл + `os.replace`, атомарно). Сбой сборки паспорта задание не ломает, но и «паспорта нет» не оставляет (Astra 13: следующая
    установка того же задания начала бы чистый паспорт и дала «годно»): на месте паспорта — СБОЙНЫЙ (`zapisat_sboj`: старт этого задания, перенесённая история, `ustanovki_sboj`, не годно); следующие
    установки его переносят. Не вышло и это (один отказ диска рвёт обе записи) — установка ПРЕРЫВАЕТСЯ исключением до обмена (Astra 14): прежний комплект и прежний паспорт в `opus` целы, копия убирается, повторная
    установка того же задания начнёт с прежнего паспорта, а не с чистого. Старт не снят — новой записи нет, прежний паспорт помечается сбойным (не удалось — установка прервана)."""
    prezhnij = None
    try:
        prezhnij = _pasport().prochitat_prezhnij(stage)
    except Exception as e:  # noqa: BLE001
        prezhnij = {'nechitaem': f'{type(e).__name__}: {e}'}
    if start is None:                                           # установка без старта: прежний паспорт НЕ удаляется (следующая установка того же задания начала бы чистую историю) и чужое содержимое
        if prezhnij is not None:                                # у нового итога не оставляет: на его месте СБОЙНЫЙ — только старт и история прежнего (для переноса), без кода/промпта/входа
            ps = prezhnij.get('start') if isinstance(prezhnij.get('start'), dict) else {}
            try:
                _pasport().zapisat_sboj(stage, ps, None, 'установка без снимка старта задания', prezhnij)
            except Exception as e:  # noqa: BLE001
                raise _istoriya_ne_zapisana('паспорт не помечен (установка без старта)', e) from e
        return
    try:
        _pasport().zapisat(stage, snap=snap, sheet=sheet, repo=repo, start=start, ustanovka_put=put, prezhnij=prezhnij)
    except Exception as e:  # noqa: BLE001
        print(f'[try_polnyj] паспорт задания не записан: {type(e).__name__}: {e}', flush=True)
        try:
            _pasport().zapisat_sboj(stage, start, put, f'{type(e).__name__}: {e}', prezhnij)
        except Exception as e2:  # noqa: BLE001
            raise _istoriya_ne_zapisana('паспорт задания не записан и сбойный тоже', e2) from e2
RENAME_EXCHANGE = 2
_kontrol_hook = None                                           # только тесты: вызывается с именем шага — там можно оборвать установку (исключением или os._exit)


def _kontrol(shag: str) -> None:
    if _kontrol_hook is not None:
        _kontrol_hook(shag)


def _obmen(a: Path, b: Path) -> None:
    """Атомарно поменять местами два пути (папки) — `renameat2(…, RENAME_EXCHANGE)`; OSError — файловая система/libc не умеет."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    f = getattr(libc, 'renameat2', None)
    if f is None:
        raise OSError(38, 'renameat2 нет в libc')
    if f(-100, os.fsencode(a), -100, os.fsencode(b), RENAME_EXCHANGE) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def _zamenit_papku(opus: Path, stage: Path) -> str:
    """`stage` (готовый новый итог) становится `opus`. Обмен — одним вызовом; нет обмена — прежний уходит в `<opus>.prezhnij`, новый встаёт на место, прежний убирается
    (единственное окно — между двумя переименованиями; оборванное поднимает `_podobrat_ostatki`: прежний возвращается). → `obmen` | `zapasnoj` (каким путём встало)."""
    try:
        _obmen(opus, stage)
        return 'obmen'
    except OSError as e:
        if e.errno not in (22, 38, 95):                         # EINVAL, ENOSYS, EOPNOTSUPP — не умеет; всё прочее (права, нет папки) — настоящая ошибка
            raise
    old = opus.with_name(f'{opus.name}{PREZHNYJ}')
    os.replace(opus, old)
    _kontrol('mezhdu-pereimenovaniyami')
    os.replace(stage, opus)
    shutil.rmtree(old, ignore_errors=True)
    return 'zapasnoj'


def _ustanovit_v_papke(opus: Path, src: str) -> None:
    """Установка результата `<opus>/<src>` в `opus` — прежняя логика, но `opus` здесь — личная копия, до обмена её никто не читает. `_kontrol` — точки обрыва для испытаний."""
    wd = opus / src
    keep = opus / PUT_AGENT
    keep.mkdir(exist_ok=True)
    for n in ('plan-clean.json', 'overlay.json', 'guard.json'):
        if (opus / n).exists() and not (keep / n).exists():
            shutil.copy(opus / n, keep / n)
        _kontrol('rezerv-' + n)
        shutil.copy(wd / n, opus / n)
        _kontrol('fajl-' + n)
    if (opus / 'overlay').exists() and not (keep / 'overlay').exists():
        shutil.copytree(opus / 'overlay', keep / 'overlay')
    _kontrol('rezerv-overlay')
    if (wd / 'overlay').exists():
        shutil.copytree(wd / 'overlay', opus / 'overlay', dirs_exist_ok=True)
        _kontrol('overlay')
        if not (wd / 'overlay' / 'fit.json').exists() and (opus / 'overlay' / 'fit.json').exists():   # привязки у полного пути нет — старой не оставляем
            os.replace(opus / 'overlay' / 'fit.json', keep / 'fit.json.agent')
    _kontrol('privyazka')


def _podobrat_ostatki(opus: Path) -> None:
    """Следы оборванной установки. Запасной путь: нет `opus`, а `<opus>.prezhnij` есть — вернуть прежний; есть оба — установка дошла, прежний убрать.
    Временные `<opus>.ustanovka-*` (недособранная новая или прежняя после обмена) и `<opus>.proba-*` — убрать: `opus` всегда целый. ТОЛЬКО под замком `install()` (`_zamok`): живого другого
    установщика, чью папку это снесло бы, под замком нет (тест двух процессов)."""
    old = opus.with_name(f'{opus.name}{PREZHNYJ}')
    if old.exists():
        if opus.exists():
            shutil.rmtree(old, ignore_errors=True)
        else:
            os.replace(old, opus)
    for d in (*opus.parent.glob(f'{opus.name}{USTANOVKA}*'), *opus.parent.glob(f'{opus.name}{PROBA}*')):
        shutil.rmtree(d, ignore_errors=True)


def schitat(ctx, plan_path=None, out: str = 'polnyj', mesto: tuple | None = None) -> str | None:
    """Запуск счёта полного пути отдельным процессом раннера под общей очередью тяжёлых. → None (посчитано, `<opus>/<out>/itog.json` есть) или строка причины.
    `plan_path`/`out` — другой план в другую папку (проверяльщик GPT, T-20261130-proverka-gpt); по умолчанию — план агента в `polnyj/`. Ничего не бросает."""
    opus = Path(ctx.opus)
    cmd = [ctx.py, '-I', str(HERE / 'try_polnyj.py'), '--snap', str(ctx.vdir), '--run', str(ctx.run), '--sid', ctx.sid, '--plans', str(ctx.plans)]
    if plan_path is not None:
        cmd += ['--plan', str(plan_path), '--out', out]
    if mesto:
        cmd += ['--mesto-plan', str(mesto[0]), '--mesto-list', str(mesto[1]), '--mesto-fit', str(mesto[2])]
    env = {**os.environ, 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1', 'PYTHONUNBUFFERED': '1', 'VORONKA_DIR': str(ctx.vdir)}
    timeout = min(float(ctx.timeout_s), POLNYJ_TIMEOUT_S)
    slot: contextlib.AbstractContextManager
    if ctx.slot:
        import heavy_slot as hs
        slot = hs.heavy_slot('trial-etazhi-polnyj', min_gb=2.0, timeout=ctx.timeout_s, cmd=f'trial-etazhi-polnyj {ctx.job_id}')
    else:
        slot = contextlib.nullcontext({'waited_s': 0.0})
    t0 = time.time()
    try:
        with slot:
            with open(Path(ctx.root) / 'runner.log', 'ab') as logf:
                rc = subprocess.run(cmd, env=env, stdout=logf, stderr=subprocess.STDOUT, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        return f'etazhi: полный путь сторожа дольше {timeout:g} с'
    except Exception as e:  # noqa: BLE001 — очередь/запуск: причина в деталях отказа
        return f'etazhi: полный путь сторожа не запустился: {type(e).__name__}: {e}'
    ctx.t['polnyj_mestu' if mesto else 'polnyj' if plan_path is None else 'polnyj_gpt'] = round(time.time() - t0, 1)
    if rc != 0 or not (opus / out / ITOG).exists():
        return f'etazhi: полный путь сторожа не посчитан (rc={rc}; см. runner.log)'
    return None


_START_ZADANIYA: dict | None = None                            # снимок кода и правил со старта процесса задания (`start_zadaniya`); None — хука не было


def _pasport():
    """Модуль `pasport_zadaniya` (лежит в etazhi/, не пакет — путь добавляется в КОНЕЦ sys.path, одноимённые чужим модули не затеняются)."""
    if str(HERE / 'etazhi') not in sys.path:
        sys.path.append(str(HERE / 'etazhi'))
    import pasport_zadaniya
    return pasport_zadaniya


def _snyat_start(gde: str) -> dict | None:
    """Снимок «код/правила сейчас» для паспорта (`pasport_zadaniya.snyat_start`). etazhi/ — не пакет (нет __init__), модули зовутся по имени, как `zamena` во втором проходе. Не бросает: None + строка в журнал."""
    try:
        return _pasport().snyat_start(gde=gde)
    except Exception as e:  # noqa: BLE001
        print(f'[try_polnyj] паспорт задания: старт не снят: {type(e).__name__}: {e}', flush=True)
        return None


def pasport_kw(ctx) -> dict:
    """Что передать в `install(...)`, чтобы у нового итога БЫЛ паспорт (T-18-pasport): `start/snap/sheet` — как в `step`. Снимка старта нет (хука не было, тест) — `{}`: паспорта и так нет, как раньше.
    Без `start` установка УБИРАЕТ паспорт итога — поэтому каждая установка после первой (второй проход, подтяжка нового плана) обязана передавать это."""
    start = _START_ZADANIYA
    if start is None:
        return {}
    return {'start': start, 'snap': getattr(ctx, 'snap', None), 'sheet': getattr(ctx, 'sheet', None)}


START_FAJL = 'pasport-start.json'                             # `<workdir>/pasport-start.json` — снимок старта задания, общий для его фаз (процессов): {job_id, zapisano, start | None, net_snimka, prichina}


JOB_ID_NEIZVESTEN = '-'                                        # умолчание `--job-id` в `try_etazhi.py job`; воркер всегда даёт настоящий (`--job-id={jid}` на все фазы — тест)


def start_zadaniya(gde: str = 'try_etazhi.run_job', workdir=None, phase: str | None = None, job_id: str | None = None) -> None:
    """ХУК СТАРТА ЗАДАНИЯ (T-20261206-19 ч.2/ч.3, В): `try_etazhi.run_job` зовёт первой строкой — дерево кода, хеш незакоммиченного и хеш правил снимаются при СТАРТЕ задания, до чтения агентом
    и ранних шагов (раньше — в начале `step`, уже после них). Задание идёт несколькими процессами (фазы `all`/`komnaty` → `build`, между ними — агент): снимок первой фазы кладётся в
    `<workdir>/pasport-start.json` ВМЕСТЕ с `job_id` и временем записи; фаза `build` берёт его ТОЛЬКО если `job_id` тот же (снимок прошлого задания из той же папки не подхватывается), иначе —
    снимает сам и пишет в `gde` суффикс `:svoj`. Первая фаза при сбое снимка ПИШЕТ файл «нет снимка» (`net_snimka`), а не оставляет прежний. `job_id` неизвестен — повторно не берётся ничей.
    Любая другая фаза — новое задание, снимок свой. Повтор в том же процессе перекрывает прежний. НЕ БРОСАЕТ (сбой — `_START_ZADANIYA = None`, строка в журнал)."""
    global _START_ZADANIYA
    try:
        if job_id in ('', JOB_ID_NEIZVESTEN):                 # `--job-id` по умолчанию `-` («не задан»): два ручных запуска в одной папке не «совпадают» — это неизвестный id
            job_id = None
        gde = f'{gde}:{phase or "all"}'
        fajl = Path(workdir) / START_FAJL if workdir else None
        if fajl is not None and phase == 'build' and job_id:
            with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
                d = load(fajl)
                s = d.get('start')
                if d.get('job_id') == job_id and isinstance(s, dict) and s.get('kod') and s.get('pravila'):
                    _START_ZADANIYA = s                        # снимок первой фазы ЭТОГО задания
                    return
            gde += ':svoj'                                     # своего снимка первой фазы нет — снимаем сейчас и честно пишем это в паспорт
        _START_ZADANIYA = _snyat_start(gde)
        if fajl is not None:
            with contextlib.suppress(OSError, TypeError, ValueError):
                fajl.parent.mkdir(parents=True, exist_ok=True)
                zapis = {'job_id': job_id, 'zapisano': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'start': _START_ZADANIYA,
                         'net_snimka': _START_ZADANIYA is None, 'prichina': None if _START_ZADANIYA is not None else 'старт не снят (см. журнал)'}
                tmp = fajl.with_name(f'.{START_FAJL}.{os.getpid()}.tmp')
                tmp.write_text(json.dumps(zapis, ensure_ascii=False, indent=2, sort_keys=True), encoding='utf-8')
                os.replace(tmp, fajl)
    except Exception as e:  # noqa: BLE001 — хук задание не роняет
        _START_ZADANIYA = None
        print(f'[try_polnyj] паспорт задания: хук старта не отработал: {type(e).__name__}: {e}', flush=True)


def step(ctx) -> str | None:
    """Полный путь сторожа после агента (см. шапку). `ctx` — `try_etazhi.Ctx` (wd, run, plans, sid, vdir, py, slot, timeout_s, opus). Ничего не бросает:
    → None (посчитано; или ответа агента нет — считать нечего, дальше `collect` скажет причину) или строка причины отказа задания."""
    opus = Path(ctx.opus)
    if not (opus / 'plan.json').exists():
        return None
    start = _START_ZADANIYA                                    # снят хуком в начале run_job (старт процесса задания); хука не было (тест, ручной запуск) — снимаем здесь и пишем `gde`
    if start is None:
        start = _snyat_start('try_polnyj.step')
    import try_ploshchad                                       # T-try-P4-ploshchad: площадь от человека → строка «общая N м²» для П4 (ПОСЛЕ агента — вход агента не меняется)
    pl = try_ploshchad.podgotovit(ctx)
    err = schitat(ctx)
    if err:
        return err
    itog = install(opus, Path(ctx.run), start=start, snap=getattr(ctx, 'snap', None), sheet=getattr(ctx, 'sheet', None))   # паспорт — внутри установки, в копию ДО обмена (T-20261206-19 ч.2, Б)
    import kadr_proverki                                      # T-20261130-kadr-masshtab: кадр проверки для глаза — по той же привязке `overlay/fit.json`, что и верное наложение
    why = kadr_proverki.zapisat(opus, Path(ctx.run), ctx.sid)
    if why:
        print(f'[try_etazhi] {why}', flush=True)
    try_ploshchad.zapisat(opus, itog, pl)
    print(f'[try_etazhi] П4: площадь {pl["m2"] if pl["m2"] is not None else "—"} ({pl["istochnik"] or pl["pochemu"]})', flush=True)
    if itog.get('note'):
        print(f'[try_etazhi] полный путь: {itog["note"]}', flush=True)
    return None


if __name__ == '__main__':
    sys.exit(main())
