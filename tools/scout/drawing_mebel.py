#!/usr/bin/env python3
"""ЕДИНИЦА РАЗМЕРОВ НЕ-ДИВАНОВ ПО ЧЕРТЕЖУ (Z1632; план Z517: 132 товара на 58 картинках — кресла, стулья, пуфы, стеллажи, комоды).
У mnogomebeli.com и divanboss.ru у не-диванов есть картинка «Изображение с размерами», но глубину и единицу по ней никто не
проверял. Здесь — путь «чертёж принят ⇒ единица подтверждена» БЕЗ глубины: нейросеть-зритель (тот же `drawing_dims.ask` с
воротами денег) лишь перечисляет размерные линии, решает код (`decide_unit`): общая ширина чертежа в см совпала с карточкой в
допуске — единица карточки (см) подтверждена; высота — отдельной пометкой, если тоже совпала. Значения в базе НЕ меняются,
глубина с чертежа не берётся (вторым шагом, по слову директора). Диваны (`drawing_dims.scan/decide/overlay`) не затронуты:
свой тег версии промпта `drawing-dims-v1m` — их 81 прочтение в кэше остаются под прежним ключом.

За рубильником ВЫКЛ (`rules/drawing-dims-mebel.json`): сухой режим (скачать чертежи, посчитать, ничего не вызывать) работает всегда,
платный `--paid` — только при `enabled: true` И при разрешённом шаге `drawing_dims` в `rules/paid-steps.json` (два замка).
Потолок одного платного прогона — PACKET_CAP_USD, считается по фактической цене ответов; дневной предел шага — в реестре.

    ~/venvs/scout/bin/python drawing_dims.py --mebel [--roli кресло,стул] [--spisok f.tsv] [--out f.jsonl]   # сухо: счётчики, без вызовов
    ~/venvs/scout/bin/python drawing_dims.py --mebel --paid --max-calls 6 [--only sha,…]       # платно (только по слову директора)
"""
import collections
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import drawing_dims as DD  # noqa: E402

RULE = os.path.join(HERE, 'rules', 'drawing-dims-mebel.json')
PROMPT_VER_M = 'drawing-dims-v1m'       # отдельный тег: ключи кэша диванов (`drawing-dims-v1`) не меняются
PACKET_CAP_USD = 0.50                   # потолок одного платного прогона (план Z517: пакет ≈0,31, p90 0,42, максимум 0,80)
MAX_CALLS_CAP = 100                     # потолок вызовов за прогон (картинок ≈58)
OUTCOMES_M = ('unit-confirmed', 'no-overall-width', 'width-mismatch', 'multi-variant', 'no-unit', 'no-card-width', 'no-drawing',
              'download-fail', 'model-fail', 'parse-fail', 'pending')

_OLD = 'Это чертёж дивана с размерами'
assert DD.PROMPT.startswith(_OLD)
PROMPT_M = DD.PROMPT.replace(_OLD, 'Это чертёж изделия мебели (кресло, стул, пуф, стеллаж, комод, шкаф, диван) с размерами', 1)
PROMPT_SHA_M = hashlib.sha1(PROMPT_M.encode()).hexdigest()[:12]


def mebel_vkl(path: str | None = None) -> bool:
    """Рубильник платного пути: ВКЛЮЧЁН только при `enabled` ровно true; нет файла/сломан/что-то иное — выключен."""
    try:
        return json.load(open(path or RULE, encoding='utf-8')).get('enabled') is True
    except Exception:  # noqa: BLE001
        return False


def tol_unit(card: float) -> float:
    """Допуск сверки ширины/высоты. Для изделий от 60 см — как у диванов `max(3 см, 2 %)`. Для малых (пуф 40 см: 3 см = 7,5 %)
    — `max(1,5 см, 2 %)`: ошибка единицы — это ×10, ей хватает любого допуска, а близкая по цифре чужая ширина (40 против 43)
    с общим допуском 3 см прошла бы как «подтверждено»."""
    return max(1.5, 0.02 * card) if card < 60 else max(3.0, 0.02 * card)


def unit_suspect(w_read: float, card_w: float) -> bool:
    """Ширина чертежа в десять раз больше/меньше карточки (карточка 600, чертёж 60 см): единица в карточке угадана неверно."""
    return any(abs(w_read * f - card_w) <= tol_unit(card_w) for f in (10.0, 0.1))


def decide_unit(read: dict, card_w: float | None, card_h: float | None) -> dict:
    """Прочтение модели + карточка → {'outcome', 'unit_confirmed', 'h_confirmed', …}. `unit-confirmed` только когда на чертеже
    ровно одна общая ширина с подписанной единицей и она в допуске совпала с карточкой. Глубину не смотрит и не берёт."""
    def res(outcome, detail='', **kw):
        return {'outcome': outcome, 'detail': detail, 'unit_confirmed': False, 'h_confirmed': False, **kw}
    if not card_w or card_w <= 0:
        return res('no-card-width')
    if read['configurations'] > 1:
        return res('multi-variant', f'вариантов на чертеже: {read["configurations"]}')
    by = collections.defaultdict(list)
    for ln in read['lines']:
        ax = DD.SEM[(ln['view'], ln['axis'])]
        if ln['type'] != 'overall' or ax not in ('w', 'h'):
            continue                            # подразмеры, сиденье, спальное место и глубина единицу не подтверждают
        if ln['unit'] is None:
            if ax == 'w':
                return res('no-unit', f'{ln["view"]}/{ln["axis"]} {ln["value"]} без единицы')
            continue                            # высота без единицы просто не учитывается
        by[ax].append(ln['value'] * DD.UNITS[ln['unit']])
    ws = DD.clusters(by['w'])
    if not ws:
        return res('no-overall-width')
    if len(ws) > 1:
        return res('multi-variant', f'общих ширин несколько: {ws}')
    w_read, dw = ws[0], round(ws[0] - card_w, 1)
    info = {'w_read': w_read, 'dw': dw, 'dw_pct': round(100 * dw / card_w, 2)}
    if abs(dw) > tol_unit(card_w):
        return res('width-mismatch', f'чертёж {w_read} ≠ карточка {card_w}', unit_suspect=unit_suspect(w_read, card_w), **info)
    hs = DD.clusters(by['h'])
    h_ok = bool(card_h) and any(abs(h - card_h) <= tol_unit(card_h) for h in hs)
    return {'outcome': 'unit-confirmed', 'detail': '', 'unit_confirmed': True, 'h_confirmed': h_ok, 'h_read': hs, **info}


# --- данные и прогон ---------------------------------------------------------------------------------------------------
def eligible_mebel(roli: set | None = None) -> list[dict]:
    """Не-диваны двух магазинов в продаже с картинкой «Изображение с размерами» — из БД (только чтение)."""
    sql = ("select shop_mid, external_id, coalesce(w_cm::text,''), coalesce(h_cm::text,''), coalesce(params->>'" + DD.PARAM + "',''), "
           "coalesce(cat_role,''), replace(name, chr(9), ' ') from products "
           f"where shop_mid in ({','.join(map(str, DD.SHOPS))}) and status = 'active' and cat_role is distinct from 'диван' "
           "and coalesce(params->>'" + DD.PARAM + "','') <> ''")
    r = subprocess.run(DD.PSQL, capture_output=True, text=True, input=sql)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:400])
    out = []
    for ln in r.stdout.strip().split('\n'):
        f = ln.split('\x1f')
        if len(f) < 7:
            continue
        if roli and f[5] not in roli:
            continue
        mid = int(f[0])
        out.append({'mid': mid, 'eid': f[1], 'w': float(f[2]) if f[2] else None, 'h': float(f[3]) if f[3] else None,
                    'url': DD.drawing_url(mid, f[4]), 'role': f[5], 'name': f[6]})
    return out


def read_spisok(path: str) -> set[str]:
    """Список товаров для прогона: файл с колонками через табуляцию, первая — `магазин:внешний_номер` (`114667:1587…`); строки без
    такой колонки (шапка, пустые) пропускаются. Пустой итог — ошибка: молча «ничего не выбрано» дало бы прогон по всем."""
    out = set()
    for ln in open(path, encoding='utf-8'):
        c = ln.split('\t')[0].strip()
        if re.fullmatch(r'\d+:\S+', c):
            out.add(c)
    if not out:
        raise ValueError(f'в списке {path} нет ни одного товара вида магазин:номер')
    return out


def cache_key_m(sha: str) -> str:
    return DD.cache_key(sha, prompt_ver=PROMPT_VER_M)


def ask_m(img: bytes) -> dict:
    return DD.ask(img, PROMPT_M, note=f'{DD.STEP} mebel')


def scan_unit(items: list[dict], cache: dict, paid: bool = False, max_calls: int = 0, only: set | None = None,
              fetch_fn=DD.fetch, ask_fn=ask_m, save_fn=DD.save_cache, cap_usd: float = PACKET_CAP_USD) -> tuple[list[dict], collections.Counter]:
    """→ (решение по каждому товару, счётчики). Сухо — ни одного вызова модели. Платно — не больше `max_calls` вызовов и не больше
    `cap_usd` по фактической цене (до вызова: потрачено + PRICE_EST_USD > потолка — стоп); каждое прочтение сразу в кэш."""
    cap_usd = min(cap_usd, PACKET_CAP_USD)
    cnt: collections.Counter = collections.Counter()
    reads = cache.setdefault('reads', {})
    cnt['eligible'] = len(items)
    sha_of, fails = {}, {}
    for url in sorted({it['url'] for it in items if it['url'] and it['w']}):
        try:
            b = fetch_fn(url)
            sha_of[url] = (hashlib.sha256(b).hexdigest(), b)
        except Exception as e:  # noqa: BLE001 — не решено; громкий счётчик ниже
            fails[url] = str(e)[:120]
    by_sha = {s: b for s, b in sha_of.values()}
    cnt['unique'] = len(by_sha)
    calls = streak = 0
    spent = 0.0
    for sha, b in sorted(by_sha.items()):
        if streak >= DD.STOP_STREAK:
            cnt['stopped'] = 1
            print(f'  СТОП: {streak} сбоя подряд — дальше не зову', flush=True)
            break
        k = cache_key_m(sha)
        if k in reads:
            cnt['hit'] += 1
            continue
        cnt['miss'] += 1
        if not paid or calls >= max_calls or (only and sha[:12] not in only and sha not in only):
            continue
        if spent + DD.PRICE_EST_USD > cap_usd:
            cnt['cap_stop'] = 1
            print(f'  СТОП потолка прогона: потрачено {spent:.4f} + оценка {DD.PRICE_EST_USD} > {cap_usd:.2f} долл.', flush=True)
            break
        calls += 1
        try:
            a = ask_fn(b)
        except DD.GateStop as e:                # ворота денег — не сбой модели: стоп сразу
            calls -= 1
            cnt['gate_stop'] = 1
            print(f'  СТОП ворот денег: {str(e)[:160]}', flush=True)
            break
        except Exception as e:  # noqa: BLE001 — сбой вызова ≠ вердикт
            fails[sha] = 'model: ' + str(e)[:120]
            streak += 1
            print(f'  ОТКАЗ МОДЕЛИ {sha[:12]}: {str(e)[:120]}', flush=True)
            continue
        spent += float(a.get('cost_usd') if a.get('cost_usd') is not None else DD.PRICE_EST_USD)
        try:
            rd = DD.parse(a['raw'])
        except (ValueError, TypeError) as e:
            fails[sha] = 'parse: ' + str(e)[:120]
            streak += 1
            cache.setdefault('failed', {}).setdefault(k, []).append(
                {'sha': sha, 'model': DD.MODEL, 'prompt_ver': PROMPT_VER_M, 'error': str(e)[:200], 'raw': a['raw'][:8000],
                 'finish': a.get('finish'), 'usage': a.get('usage')})
            save_fn(cache)
            print(f'  НЕ РАЗОБРАН {sha[:12]}: {str(e)[:120]} · ответ: {a["raw"][:200]!r}', flush=True)
            continue
        streak = 0
        reads[k] = {**rd, 'sha': sha, 'model': DD.MODEL, 'prompt_ver': PROMPT_VER_M, 'prompt_sha': PROMPT_SHA_M,
                    'schema_ver': DD.SCHEMA_VER, 'raw': a['raw'][:8000], 'usage': a.get('usage'), 'finish': a.get('finish'),
                    'cost_usd': a.get('cost_usd'), 'meta': a.get('meta')}
        save_fn(cache)
    cnt['calls'] = calls
    cnt['spent_usd_x10000'] = int(round(spent * 10000))
    out = []
    for it in items:
        base = {k: it.get(k) for k in ('mid', 'eid', 'name', 'role', 'w', 'h', 'url')}
        if not it['url'] or not it['w']:
            r = {'outcome': 'no-drawing', 'detail': 'нет чертежа' if not it['url'] else 'нет ширины в карточке'}
        elif it['url'] in fails:
            r = {'outcome': 'download-fail', 'detail': fails[it['url']]}
        else:
            sha = sha_of[it['url']][0]
            base['sha'] = sha
            rd = reads.get(cache_key_m(sha))
            if rd:
                r = decide_unit(rd, it['w'], it['h'])
            elif str(fails.get(sha, '')).startswith('model'):
                r = {'outcome': 'model-fail', 'detail': fails[sha]}
            elif str(fails.get(sha, '')).startswith('parse'):
                r = {'outcome': 'parse-fail', 'detail': fails[sha]}
            else:
                r = {'outcome': 'pending', 'detail': 'нет прочтения в кэше'}
        cnt[r['outcome']] += 1
        if r.get('unit_suspect'):
            cnt['unit_suspect'] += 1
        if r.get('h_confirmed'):
            cnt['h_confirmed'] += 1
        out.append({**base, **r})
    assert sum(cnt[o] for o in OUTCOMES_M) == cnt['eligible'], 'счётчики исходов не сходятся с eligible'
    return out, cnt


def main(a: list[str]) -> int:
    paid = '--paid' in a
    if paid and not mebel_vkl():
        print('СТОП: рубильник чертежей не-диванов выключен (rules/drawing-dims-mebel.json) — платного нет; сухой режим без --paid', flush=True)
        return 2
    max_calls = int(a[a.index('--max-calls') + 1]) if '--max-calls' in a else 0
    if paid and max_calls <= 0:
        print('СТОП: платный режим только с явным потолком --max-calls N', flush=True)
        return 2
    max_calls = min(max_calls, MAX_CALLS_CAP)
    only = set(a[a.index('--only') + 1].split(',')) if '--only' in a else None
    roli = set(a[a.index('--roli') + 1].split(',')) if '--roli' in a else None
    cap = float(a[a.index('--cap-usd') + 1]) if '--cap-usd' in a else PACKET_CAP_USD
    items = eligible_mebel(roli)
    if '--spisok' in a:
        try:
            sp = read_spisok(a[a.index('--spisok') + 1])
        except (OSError, ValueError, IndexError) as e:
            print(f'СТОП: список товаров не прочитан — {e}', flush=True)
            return 2
        items = [it for it in items if f"{it['mid']}:{it['eid']}" in sp]
        print(f'  по списку: {len(items)} товаров из {len(sp)} в списке', flush=True)
    cache = DD.load_cache()
    res, cnt = scan_unit(items, cache, paid=paid, max_calls=max_calls, only=only, cap_usd=cap)
    if '--out' in a:
        with open(a[a.index('--out') + 1], 'w', encoding='utf-8') as f:
            for r in res:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')
    print(f'drawing_dims --mebel [{"ПЛАТНО" if paid else "сухо"}] модель {DD.MODEL}, промпт {PROMPT_VER_M}/{PROMPT_SHA_M}, схема {DD.SCHEMA_VER}', flush=True)
    print('  чертежи: ' + ', '.join(f'{k} {cnt[k]}' for k in ('eligible', 'unique', 'hit', 'miss', 'calls')) +
          f', потрачено {cnt["spent_usd_x10000"] / 10000:.4f} долл. (потолок прогона {min(cap, PACKET_CAP_USD):.2f})', flush=True)
    for k, w in (('stopped', f'{DD.STOP_STREAK} сбоя подряд'), ('cap_stop', 'потолок прогона'), ('gate_stop', 'ворота денег отказали')):
        if cnt[k]:
            print(f'WARN:drawing_mebel_{k}: {w}', flush=True)
    print('  исходы: ' + ', '.join(f'{k} {cnt[k]}' for k in OUTCOMES_M if cnt[k]), flush=True)
    if cnt['unit_suspect']:
        print(f'  единица подозрительна (ширина чертежа ×10 или ÷10 от карточки): {cnt["unit_suspect"]}', flush=True)
    print(f'  высота тоже подтверждена: {cnt["h_confirmed"]} из {cnt["unit-confirmed"]}', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
