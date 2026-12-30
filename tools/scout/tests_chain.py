#!/usr/bin/env python3
"""ПРОВЕРКИ ЦЕПОЧКИ КАТАЛОГА ПО БИЗНЕС-ПРАВИЛАМ: фид → роль → стиль → «нужен меш» → очередь.

ЗАЧЕМ (владелец 13.10). Все крупные поломки 11–12.10 случились при ЗЕЛЁНЫХ тестах: роль товара
считалась в двух местах по-разному и тв-тумбы пропали целиком; дневной лимит стилей резал начало
пула и месяцами добивал ноль; закрепление владельцем не влияло на очередь. Механический тест
такого не ловит — он фотографирует текущее поведение. Здесь утверждается ПРАВИЛО ПРЕДМЕТНОЙ
ОБЛАСТИ: «товар из категории тумб под телевизор обязан доехать до подбора». Такое правило
переживает переписывание кода и краснеет ровно тогда, когда теряется смысл.

ДВА РЕЖИМА, ПОТОМУ ЧТО ЗВЕНЬЯ РАЗНОЙ ПРИРОДЫ:
  --selftest   чистые правила на фикстурах: без базы, без сети. Идёт в CI.
  --live       инварианты по живым данным дев-базы и перепись сторожей. Шаг ночного конвейера;
               расхождение печатает `WARN:` — то есть попадает в дайджест владельцу.

КАЖДАЯ ПРОВЕРКА ПЕЧАТАЕТ ЧИСЛО. «Не упало» — это не проверка: именно так месяц выглядел шаг,
который делал ноль работы и рапортовал «ок».

  ~/venvs/scout/bin/python tests_chain.py --selftest
  ~/venvs/scout/bin/python tests_chain.py --live
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
FX = os.path.join(HERE, 'tests', 'fixtures')
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab',
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A']


class Report:
    def __init__(self) -> None:
        self.bad = 0

    def ok(self, name: str, cond: bool, got: str) -> None:
        """Печатаем ВСЕГДА и всегда с числом: молчаливое «ок» нас уже подводило."""
        mark = ' ok ' if cond else 'FAIL'
        print(f'  [{mark}] {name}: {got}', flush=True)
        if not cond:
            self.bad += 1

    def skip(self, name: str, why: str) -> None:
        """Проверка не применима СЕЙЧАС (комната не включена, эталонов ещё нет) — строка с причиной, не ошибка."""
        print(f'  [skip] {name}: {why}', flush=True)

    def warn(self, name: str, cond: bool, got: str) -> None:
        """Живые данные: расхождение — не падение прогона, а `WARN:` в дайджест."""
        if cond:
            print(f'  [ ok ] {name}: {got}', flush=True)
        else:
            print(f'WARN:chain_{name}: {got}', flush=True)
            self.bad += 1


# ---------------------------------------------------------------- звено 1: фид → роль
def link_feed_to_role(r: Report) -> None:
    """Категория магазина обязана давать роль, а запрещённая ветка — не давать.

    Тот самый случай: шаблон витрины искал `тв-тумб|тумб.*тв`, а магазин пишет «Тумбы под
    телевизор» — слова «тв» там нет. 471 тв-тумба в каноне превращалась в НОЛЬ в подборе.
    """
    os.environ.setdefault('SCOUT_PRIORS_PATH', os.path.join(FX, 'unit-priors-mini.json'))
    import load3

    catrole = {(99272, '26'): 'тв-тумба', (99272, '13'): None}
    known = {(99272, '26'), (99272, '13')}
    base = {'mid': 99272, 'params': {}, 'desc': '', 'price': 1000}

    tv = load3.assign({**base, 'cid': '26', 'name': 'Тумба под телевизор Харис 140x41'},
                      catrole, known)
    r.ok('фид→роль: тумба под телевизор получает роль', tv['role'] == 'тв-тумба',
         f'роль {tv["role"]!r}, принят={tv["accepted"]}')

    hall = load3.assign({**base, 'cid': '13', 'name': 'Обувница в прихожую Лотта'},
                        catrole, known)
    r.ok('фид→роль: запрещённая ветка роли не даёт', hall['role'] is None,
         f'роль {hall["role"]!r}, принят={hall["accepted"]}')

    unknown = load3.assign({**base, 'cid': '9999', 'name': 'Диван прямой Викс'}, catrole, known)
    r.ok('фид→роль: незнакомая категория не угадывается по названию', unknown['role'] is None,
         f'роль {unknown["role"]!r} (роль берётся из дерева, а не из слов в названии)')


# ---------------------------------------------------------------- звено 2: дневная добивка
def link_daily_limit(r: Report) -> None:
    """Потолок считается от НЕСОСЧИТАННЫХ. Иначе шаг молча делает ноль."""
    from catalog_rules import daily_todo

    todo = [f'товар-{i}' for i in range(10)]
    r.ok('лимит: из 10 несосчитанных при потолке 5 берём 5', len(daily_todo(todo, 5)) == 5,
         f'взято {len(daily_todo(todo, 5))}')
    r.ok('лимит: потолок больше остатка не режет', daily_todo(todo, 50) == todo,
         f'взято {len(daily_todo(todo, 50))} из {len(todo)}')
    r.ok('лимит: без потолка берём всё', daily_todo(todo, None) == todo,
         f'взято {len(daily_todo(todo, None))} из {len(todo)}')
    r.ok('лимит: пустой остаток остаётся пустым', daily_todo([], 5) == [],
         'взято 0 — добивать нечего, и это не ошибка')


# ---------------------------------------------------------------- звено 1б: стол в смешанной ветке → роль → подбор
def link_dining_table(r: Report) -> None:
    """Кофейный стол не доезжает до слота обеденного (T-20261020-23: «Стол кофейный Glasar 81×81×40» стоял обеденным
    в демо сканди): ни по роли из названия, ни через ворота подбора, если роль уже стоит."""
    import category_map as CM
    from unfit import unfit
    glasar = 'Стол кофейный Glasar белый с коричневым 81х81х40 см'
    r.ok('стол: кофейный по названию — столик', CM.role_by_name(glasar) == 'столик', str(CM.role_by_name(glasar)))
    r.ok('стол: «кофейный» цвет в хвосте — обеденный',
         CM.role_by_name('Обеденный стол TC Caterina Provence кофейный') == 'стол обеденный',
         str(CM.role_by_name('Обеденный стол TC Caterina Provence кофейный')))
    r.ok('стол: ворота обеденного режут h=40', unfit('стол обеденный', 'Стол Х', None, 40.0, d=81.0), 'h=40')
    r.ok('стол: обычный обеденный проходит', not unfit('стол обеденный', 'Кухонный стол Хилл 85', None, 75.0, d=85.0),
         'h=75 d=85')


# ---------------------------------------------------------------- звено 5: закреплённые
def link_pinned_first(r: Report) -> None:
    """Закреплённый владельцем идёт первым в ЛЮБОЙ очереди, а не только в боевой."""
    import mesh_priority as MP

    p = lambda role: {'role': role, 'status': 'none'}  # noqa: E731
    prod = {'m:1': p('диван'), 'm:2': p('диван'), 'm:9': p('тв-тумба')}
    # профиль demo v2 (demo-20 В2): закреплённые, затем недобор ленты замен (`demo_band`); закреплённый — и в недоборе тоже
    rows = MP.demo_pick(('m:9',), ['m:1', 'm:9', 'm:2'], prod, 'test')
    got = [x['sku'] for x in rows]
    r.ok('закреплённые: идут первыми и в очереди под демо', got[:1] == ['m:9'],
         f'первые: {got[:3]}')
    r.ok('закреплённые: не дублируются отбором', len(got) == len(set(got)), f'строк {len(got)}')


# ---------------------------------------------------------------- живые инварианты
def sql(q: str) -> str:
    out = subprocess.run(PSQL + ['-c', q], capture_output=True, text=True)
    if out.returncode:
        raise RuntimeError(out.stderr.strip()[:200])
    return out.stdout.strip()


def live_role_canon(r: Report) -> None:
    """Витрина подбора обязана отдавать роль КАНОНА, а не считать свою."""
    n = int(sql('select count(*) from products p join lr_roles l using (shop_mid, external_id) '
                'where p.cat_role is distinct from l.role') or 0)
    r.warn('role_canon', n == 0,
           f'товаров, где роль витрины расходится с картой категорий: {n} (должно быть 0)')


def live_dining_fit(r: Report) -> None:
    """В роли «стол обеденный» в наличии нет журнальных, барных и консолей (T-20261020-23): высота 65–90, глубина ≥ 50,
    тип вплотную к «стол» не чужой — одно правило `unfit.py`. Высоты/глубины нет — не нарушение (сбой пробы ≠ вердикт)."""
    from unfit import unfit
    num = lambda v: float(v) if v else None  # noqa: E731
    bad = []
    for ln in sql("select shop_mid||':'||external_id||chr(31)||coalesce(name,'')||chr(31)||coalesce(h_cm::text,'')"
                  "||chr(31)||coalesce(d_cm::text,'')||chr(31)||coalesce(dia_cm::text,'') from products "
                  "where cat_role='стол обеденный' and in_stock and status='active'").splitlines():
        sku, name, h, d, dia = (ln.split('\x1f') + [''] * 5)[:5]
        if unfit('стол обеденный', name, None, num(h), num(dia), d=num(d)):
            bad.append(f'{sku} {name[:40]} h={h or "?"} d={d or dia or "?"}')
    r.warn('dining_fit', not bad, f'обеденных столов, негодных по высоте/глубине/названию: {len(bad)}'
           + (f" ({'; '.join(bad[:5])})" if bad else ''))


def mesh_roles() -> list[str]:
    """Роли, которым меш действительно нужен — ОДИН канон `rules/asset-strategies.json`.

    Первая версия проверки считала все роли подряд и дала 224 «находки», из которых ни одна не
    была ошибкой: полки и подушки режутся вырезкой, зеркало рисуется плоскостью. Проверка, которая
    кричит на здоровое, хуже отсутствующей — её перестают читать.
    """
    cfg = json.load(open(os.path.join(HERE, 'rules', 'asset-strategies.json'), encoding='utf-8'))
    roles = cfg['roles']
    default = roles.get('_default', 'hunyuan3d')
    assert default == 'hunyuan3d', 'умолчание канона сменилось — проверь список ролей'
    return [k for k, v in roles.items() if not k.startswith('_') and v == 'hunyuan3d']


MESH_REQ_V2_ENV = 'CHAIN_MESH_REQ_V2'
CHAIN_RULES = os.path.join(HERE, 'rules', 'chain-checks.json')


def mesh_req_v2_on(env=None, path: str | None = None) -> bool:
    """Z1645: проверка «нужен меш» по предикату пометки. ВКЛ — `CHAIN_MESH_REQ_V2=1` или `mesh_required_v2: true` в
    `rules/chain-checks.json`; иначе (и при нечитаемом файле) — прежняя проверка."""
    if (os.environ if env is None else env).get(MESH_REQ_V2_ENV) == '1':
        return True
    try:
        with open(path or CHAIN_RULES, encoding='utf-8') as f:
            return json.load(f).get('mesh_required_v2') is True
    except (OSError, ValueError):
        return False


def mesh_required_v2_sql() -> tuple[str, str]:
    """(без пометки при всех условиях, вне спроса из-за мёртвого фото) — условие ТО ЖЕ, что ставит пометку
    (`mesh_bind.required_where`): роли канона вместе с ролями по умолчанию, фото скачивается, `dimless`, квадратные роли."""
    import mesh_bind as MB
    need, _, square = MB.need_and_square()
    lit = ', '.join("'" + x.replace("'", "''") + "'" for x in need) or "''"
    frm = ("from products p join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id "
           f"where {MB.required_where(need, square)}")
    return (f"select count(*) {frm}\n   and not coalesce(p.mesh_required, false)",
            f"select count(*) from products p where p.in_stock and p.photo_alive is false and p.cat_role in ({lit})")


def live_mesh_required(r: Report) -> None:
    """Товар с ролью, габаритами, фото и обогащением обязан быть помечен «нужен меш»."""
    if mesh_req_v2_on():
        q_miss, q_dead = mesh_required_v2_sql()
        n, dead = int(sql(q_miss) or 0), int(sql(q_dead) or 0)
        r.warn('mesh_required', n == 0, f'товаров, прошедших все условия пометки (как mesh_bind), но без неё: {n} '
                                        f'(должно быть 0); вне спроса из-за мёртвого фото (справка): {dead}')
        return
    lit = ', '.join("'" + x.replace("'", "''") + "'" for x in mesh_roles())
    n = int(sql(f"""select count(*) from products p join product_enrichment e using (shop_mid, external_id)
                    where p.in_stock and p.cat_role in ({lit}) and p.image_url is not null
                      and p.h_cm is not null and (p.w_cm is not null or p.dia_cm is not null)
                      and (p.d_cm is not null or p.dia_cm is not null)
                      and e.enriched_at is not null and e.payload->'model'->'styles' is not null
                      and not coalesce(p.mesh_required, false)""") or 0)
    r.warn('mesh_required', n == 0,
           f'товаров, прошедших все условия, но без пометки «нужен меш»: {n} (должно быть 0)')


def live_queue_not_empty(r: Report) -> None:
    """Есть спрос — обязана быть очередь. Пустая очередь при спросе = простой оплаченных нод."""
    demand = int(sql("select count(*) from products where in_stock and mesh_required "
                     "and mesh_uri is null") or 0)
    jobs = int(sql("select count(*) from mesh_jobs where status='queued'") or 0)
    r.warn('queue', not (demand > 0 and jobs == 0),
           f'ждут меша {demand}, заданий в очереди {jobs}')


def live_guards_scheduled(r: Report) -> None:
    """Перепись сторожей: выпавший из расписания сторож не кричит о себе сам.

    Сторож денег выпал 08.09 и молчал месяц — именно поэтому проверка смотрит РАСПИСАНИЕ,
    а не журнал: пустой журнал и отсутствие сторожа выглядят одинаково.
    """
    need = ['money_guard', 'idle_guard', 'sink_keeper', 'batch_window']
    res = subprocess.run(['crontab', '-l'], capture_output=True, text=True)
    # НЕ СМОГЛИ ПРОЧИТАТЬ ≠ «сторожей нет» (Codex 13.10, conv-06): иначе сбой чтения выглядел бы как пропажа всех
    if res.returncode != 0 and 'no crontab' not in (res.stderr or '').lower():
        r.warn('guards', False, f'расписание не прочитать (crontab -l: код {res.returncode}, {res.stderr.strip()[:80]}) — проверка не выполнена')
        return
    cron = res.stdout
    missing = [g for g in need if g not in cron]
    r.warn('guards', not missing,
           f'в расписании {len(need) - len(missing)} из {len(need)} сторожей'
           + (f'; НЕТ: {", ".join(missing)}' if missing else ''))


def live_photo_gate(r: Report) -> None:
    """Фото реально скачивается (conv-05): в очереди моделей нет товара с приговором «фото мёртвое»;
    печатаем, сколько товаров в наличии живы / мертвы / не проверены."""
    dead_q = int(sql("""select count(*) from mesh_jobs j join products p
                         on p.shop_mid::text||':'||p.external_id = j.sku
                        where j.status = 'queued' and p.photo_alive = false""") or 0)
    dist = sql("select k||'='||n from (select coalesce(photo_alive::text,'null') k, count(*) n from products "
               "where in_stock group by 1) t")
    r.warn('photo_gate', dead_q == 0, f'в очереди моделей с мёртвым фото: {dead_q}; фото товаров в наличии: '
           + ', '.join(dist.split()))


def live_demo_variants(r: Report) -> None:
    """Варианты демо полные (conv-09): у каждого ядро гостиной, ковёр, ≥ 6 предметов и ни одной роли
    «товара нет»; стили без полного набора перечисляются — их не публикуют, но владелец должен знать."""
    p = os.path.expanduser('~/scout-scenes/flat215-demo/demo-data.json')
    d = json.load(open(p, encoding='utf-8'))
    core = ('диван', 'столик', 'тв-тумба', 'ковёр', 'торшер')
    thin = []
    for v in d.get('variants') or []:
        roles = {(i.get('role') or '').split(' ')[0] for i in v.get('items') or []}
        miss = [c for c in core if c not in roles]
        if miss or len(v.get('items') or []) < 6 or v.get('missing_item'):
            thin.append(f"{v.get('style')}: предметов {len(v.get('items') or [])}, нет {', '.join(miss) or '—'}")
    if not d.get('variants'):
        thin.append('вариантов нет вовсе')
    r.warn('demo_variants', not thin, f"вариантов {len(d.get('variants') or [])}, неполных {len(thin)}"
           + (f" ({'; '.join(thin)})" if thin else ''))
    inc = d.get('incomplete_styles') or []
    r.warn('demo_styles', not inc, 'стилей без полного набора: ' + (
        '; '.join(f"{x['style']} (нет {', '.join(x['missing'])})" for x in inc) if inc else '0'))


SWAP_CORE = ('диван', 'столик', 'тв-тумба', 'торшер', 'кресло')   # обязательная матрица ленты: роль ядра × стиль


def swap_feed_stats(demo_path: str = '~/scout-scenes/flat215-demo/demo-data.json') -> dict:
    """Лента замен демо (conv-03, ADR-0271): товары ленты ниже порога стиля и «голодающие» пары обязательной матрицы
    (роль ядра × опубликованный стиль) с альтернатив-моделей в полосе < `starving_below`. Одна реализация — для `--live` и
    `pipeline_map`."""
    rules = json.load(open(os.path.join(HERE, 'rules', 'demo-swap.json'), encoding='utf-8'))
    thr, starve = float(rules['in_style_min']), int(rules['starving_below'])
    d = json.load(open(os.path.expanduser(demo_path), encoding='utf-8'))
    pool = [(role, it) for role, lst in (d.get('feeds') or {}).items() for it in lst if it.get('src') == 'pool']
    sids = sorted({it['sid'] for _, it in pool if it.get('sid')})
    scores: dict = {}
    for i in range(0, len(sids), 400):
        lit = ','.join("('" + x.split('_', 1)[0] + "','" + x.split('_', 1)[1].replace("'", "''") + "')" for x in sids[i:i + 400])
        for ln in sql(f"""select shop_mid||'_'||external_id||'\t'||scores::text from product_style_scores
                           where (shop_mid::text, external_id) in ({lit})""").splitlines():
            k, _, v = ln.partition('\t')
            if v:
                scores[k] = json.loads(v)
    # у «голодных» пар порог ниже (`hungry_style.style_min`, T-115/3 22.11): карточка с `style_soft` — стиль от нижней границы, не ниже
    soft_thr = float((rules.get('hungry_style') or {}).get('style_min', thr))
    low = [f"{it['sid']}:{st}" for _, it in pool for st in it.get('styles') or []
           if float((scores.get(it['sid']) or {}).get(st, 0)) < (soft_thr if st in (it.get('style_soft') or []) else thr)]
    # СЧЁТ — ТЕМ ЖЕ ПРАВИЛОМ, ЧТО ДОБИРАЕТ (demo-20 В2, Codex 22.10): модели в полосе размера, без текущей, диван той же формы,
    # у каждого места варианта (`demo_band`); пара голодна, если хоть одному её месту не хватает до `starving_below`.
    # Прежний счёт брал ТОВАРЫ (цвета одной модели — разные) любого размера
    import demo_band as DB
    fm = DB.feed_models(d)
    cnt: dict = {}
    for u in DB.places(d, SWAP_CORE):
        n = DB.alternatives(u, fm.get(u['pair'], {}))
        cnt[u['pair']] = min(n, cnt.get(u['pair'], n))
    hungry = [f'{ro}/{st} {n}' for (ro, st), n in sorted(cnt.items()) if n < starve]
    return {'low': low, 'hungry': hungry, 'threshold': thr, 'starving_below': starve}


def live_swap_feeds(r: Report) -> None:
    """Ни одного товара в ленте стиля с баллом ниже порога; у каждой пары «роль ядра × стиль» ≥ `starving_below` замен
    (Codex 14.10: условие — ноль голодающих в обязательной матрице, а не «хоть одна пара здорова»)."""
    x = swap_feed_stats()
    r.warn('swap_style_floor', not x['low'], f"товаров ленты со стилем ниже {x['threshold']:g}: {len(x['low'])}"
           + (f" ({', '.join(x['low'][:5])}…)" if x['low'] else ''))
    # голодающие пары — известный недостаток моделей (лечится волной мешей), а не поломка: тревогу по нему шлёт
    # карта стыков `pipeline_map.py` только при смене состояния; здесь — строка с числом без WARN
    print(f"  [info] swap_starving: пар «роль ядра × стиль» с альтернатив-моделей в полосе < {x['starving_below']}: "
          f"{len(x['hungry'])}"
          + (f" — {'; '.join(x['hungry'][:15])}" if x['hungry'] else ''), flush=True)


# ---------------------------------------------------------------- новые комнаты и опрос (onb-12, ADR-0330 п.5/п.8)
# ПРОЦЕСС-ТЕСТЫ: включённая флагом комната обязана иметь варианты, фото и цены; опрос обязан давать 3 стиля по эталонам onb-02.
# Пока комнаты не включены и эталонов нет — [skip] с причиной (не ошибка). Форма данных новой комнаты в demo-data.json — заготовка
# (`rooms_data.<id>.variants[].items[].sku`, как у гостиной); её окончательно задаёт onb-07, читатель один — `room_variants`.
QUIZ_GOLDEN = os.path.join(HERE, '..', '..', 'tests', 'fixtures', 'quiz-golden.json')
QUIZ_RULES = os.path.join(HERE, 'rules', 'quiz.json')
DEMO_HTML = os.path.join(HERE, 'flat215-demo', 'index.html')
LIVE_DEMO = '~/scout-scenes/flat215-demo'


def room_variants(d: dict, room_id: str) -> list:
    """Варианты комнаты в demo-data.json — общий список `variants` с полем `room_id` (сборка `flat215_demo.room_variants`;
    без поля — гостиная). Заготовка onb-12 `rooms_data.<id>.variants` сборкой не пишется; читается только запасным путём,
    когда в общем списке комнаты нет: прежде читалась только она, и ночь 07.11 дала ложный WARN «bedroom-1/2: вариантов нет»
    при 10 вариантах спален в данных (T-20261107-04/5)."""
    vs = [v for v in d.get('variants') or [] if (v.get('room_id') or 'living') == room_id]
    if vs or room_id == 'living':
        return vs
    return ((d.get('rooms_data') or {}).get(room_id) or {}).get('variants') or []


def room_problems(d: dict) -> tuple[int, list[str]]:
    """(сколько включённых комнат проверено, что не так): у каждой — ≥ 1 вариант; у варианта — предметы, у каждого фото и цена > 0."""
    rooms = d.get('rooms_enabled') or []
    bad = []
    for rid in rooms:
        vs = room_variants(d, rid)
        if not vs:
            bad.append(f'{rid}: вариантов нет')
        for v in vs:
            items = v.get('items') or []
            nophoto = [i.get('role') for i in items if not (i.get('sku') or {}).get('img')]
            noprice = [i.get('role') for i in items if not ((i.get('sku') or {}).get('price') or 0) > 0]
            if not items:
                bad.append(f"{rid}/{v.get('id')}: пустой вариант")
            if nophoto:
                bad.append(f"{rid}/{v.get('id')}: без фото {', '.join(map(str, nophoto[:4]))}")
            if noprice:
                bad.append(f"{rid}/{v.get('id')}: без цены {', '.join(map(str, noprice[:4]))}")
    return len(rooms), bad


def link_rooms_enabled(r: Report) -> None:
    """Правило на фикстурах: норма — зелёная; пустая спальня и предмет без фото — красные; ничего не включено — проверять нечего."""
    it = {'role': 'кровать', 'sku': {'img': 'img/a.jpg', 'price': 41990}}
    norm = {'rooms_enabled': ['bedroom-1'], 'rooms_data': {'bedroom-1': {'variants': [{'id': 'b1', 'items': [it]}]}}}
    n, bad = room_problems(norm)
    r.ok('комнаты: включённая спальня с вариантом, фото и ценой — норма', n == 1 and not bad, f'проверено {n}, замечаний {len(bad)}')
    n, bad = room_problems({'rooms_enabled': ['bedroom-1']})
    r.ok('комнаты: включённая пустая спальня — красная', bad == ['bedroom-1: вариантов нет'], f'замечаний {len(bad)}: {bad}')
    nophoto = {**norm, 'rooms_data': {'bedroom-1': {'variants': [{'id': 'b1', 'items': [{'role': 'кровать', 'sku': {'price': 1}},
                                                                                        {'role': 'тумба', 'sku': {'img': 'x'}}]}]}}}
    n, bad = room_problems(nophoto)
    r.ok('комнаты: предмет без фото и предмет без цены — красные', len(bad) == 2, f'замечаний {len(bad)}: {bad}')
    n, bad = room_problems({'variants': [{'id': 'v1', 'items': []}]})
    r.ok('комнаты: флагов нет — проверять нечего (гостиную ведут свои проверки)', n == 0 and not bad, f'проверено {n}')
    # форма сборки: спальни в общем `variants` с `room_id` (ночь 07.11 — ложный «вариантов нет» при 10 вариантах спален)
    live = {'rooms_enabled': ['bedroom-1', 'bedroom-2'],
            'variants': [{'id': 'set1', 'items': []}, {'id': 'b1', 'room_id': 'bedroom-1', 'items': [it]},
                         {'id': 'b2', 'room_id': 'bedroom-2', 'items': [it]}]}
    n, bad = room_problems(live)
    r.ok('комнаты: спальни в общем variants с room_id — найдены, норма (гостиная без room_id не считается спальней)',
         n == 2 and not bad and [v['id'] for v in room_variants(live, 'bedroom-1')] == ['b1']
         and [v['id'] for v in room_variants(live, 'living')] == ['set1'], f'проверено {n}, замечаний {len(bad)}: {bad}')
    n, bad = room_problems({**live, 'variants': live['variants'][:2]})
    r.ok('комнаты: включённая спальня без своих вариантов в общем списке — красная', bad == ['bedroom-2: вариантов нет'],
         f'замечаний {len(bad)}: {bad}')


def live_rooms_enabled(r: Report) -> None:
    """Живое демо: каждая включённая флагом комната имеет варианты, фото и цены."""
    d = json.load(open(os.path.expanduser(os.path.join(LIVE_DEMO, 'demo-data.json')), encoding='utf-8'))
    n, bad = room_problems(d)
    if not n:
        r.skip('rooms_enabled', 'новых комнат не включено (в demo-data.json нет rooms_enabled) — проверять нечего')
        return
    r.warn('rooms_enabled', not bad, f'включённых комнат {n}, замечаний {len(bad)}' + (f" ({'; '.join(bad[:6])})" if bad else ''))


QUIZ_NODE = r"""
const fs = require('fs');
const [html, rulesPath, goldenPath] = process.argv.slice(1);
const src = fs.readFileSync(html, 'utf8');
const m = src.match(/QUIZPICK START[^\n]*\n([\s\S]*?)\n[^\n]*QUIZPICK END/);
if (!m) { console.log(JSON.stringify({ skip: 'в странице нет блока QUIZPICK START/END (onb-03)' })); process.exit(0); }
const quizPick = new Function(m[1] + '\nreturn quizPick;')();
const rules = JSON.parse(fs.readFileSync(rulesPath, 'utf8'));
const cases = JSON.parse(fs.readFileSync(goldenPath, 'utf8'));
const list = Array.isArray(cases) ? cases : (cases.cases || []);
const bad = [];
list.forEach((c, k) => {
  // эталон: свои `available`/`styleColours` у случая — только если указаны, иначе общие (`tests/fixtures/quiz-golden.json`)
  const av = c.available || cases.available || [], sc = c.styleColours || cases.styleColours || {};
  const got = quizPick(rules, c.answers, av, sc);
  const three = Math.min(3, av.length);
  if (JSON.stringify(got) !== JSON.stringify(c.expect) || new Set(got).size !== got.length || got.length !== three)
    bad.push(`#${k + 1} ${c.why || ''}: ждали ${JSON.stringify(c.expect)}, вышло ${JSON.stringify(got)}`);
});
console.log(JSON.stringify({ n: list.length, bad }));
"""


def quiz_golden_run(html: str, rules: str) -> dict:
    """Эталоны onb-02 (`tests/fixtures/quiz-golden.json`: `{answers, available, expect[3], why}`) через `quizPick(rules, answers,
    available)` из блока QUIZPICK страницы (onb-03 Т1). Нет эталонов, правила, страницы или node — `{'skip': причина}`."""
    for path, why in ((QUIZ_GOLDEN, 'эталонов опроса ещё нет (tests/fixtures/quiz-golden.json — onb-02)'),
                      (rules, 'правила опроса ещё нет (rules/quiz.json — onb-02)'), (html, 'страницы демо нет')):
        if not os.path.exists(path):
            return {'skip': why}
    try:
        out = subprocess.run(['node', '-e', QUIZ_NODE, html, rules, QUIZ_GOLDEN], capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return {'skip': 'нет node'}
    if out.returncode:
        return {'n': 0, 'bad': [f'прогон эталонов упал: {(out.stderr or out.stdout).strip()[-200:]}']}
    return json.loads(out.stdout.strip().splitlines()[-1])


def link_quiz_golden(r: Report) -> None:
    """Опрос даёт 3 стиля по эталонам — на исходнике страницы в репо."""
    res = quiz_golden_run(DEMO_HTML, QUIZ_RULES)
    if 'skip' in res:
        r.skip('опрос: 3 стиля по эталонам', res['skip'])
        return
    r.ok('опрос: 3 стиля по эталонам', res['n'] > 0 and not res['bad'],
         f"эталонов {res['n']}, расхождений {len(res['bad'])}" + (f" ({'; '.join(res['bad'][:3])})" if res['bad'] else ''))


def live_quiz_golden(r: Report) -> None:
    """Живое демо: опрос включён флагом — опубликованная страница даёт по эталонам те же 3 стиля."""
    root = os.path.expanduser(LIVE_DEMO)
    d = json.load(open(os.path.join(root, 'demo-data.json'), encoding='utf-8'))
    if not d.get('quiz_enabled'):
        r.skip('quiz_golden', 'опрос не включён (в demo-data.json нет quiz_enabled) — проверять нечего')
        return
    # блок QUIZPICK — из ИСХОДНИКА страницы: в витрину она едет сжатой, без меток-комментариев (T-20261112-90, `page_build.mjs`),
    # а код тот же; данные (`quiz_enabled`) — витрины
    res = quiz_golden_run(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'flat215-demo', 'index.html'), QUIZ_RULES)
    if 'skip' in res:
        r.warn('quiz_golden', False, f"опрос включён, а проверить нечем: {res['skip']}")
        return
    r.warn('quiz_golden', res['n'] > 0 and not res['bad'], f"эталонов {res['n']}, расхождений {len(res['bad'])}"
           + (f" ({'; '.join(res['bad'][:3])})" if res['bad'] else ''))


def main() -> int:
    live = '--live' in sys.argv
    r = Report()
    if live:
        print('проверки цепочки по ЖИВЫМ данным:', flush=True)
        for fn in (live_role_canon, live_dining_fit, live_mesh_required, live_queue_not_empty, live_guards_scheduled,
                   live_demo_variants, live_photo_gate, live_swap_feeds, live_rooms_enabled, live_quiz_golden):
            try:
                fn(r)
            except Exception as e:  # noqa: BLE001 — одна проверка не должна ронять шаг
                print(f'WARN:chain_{fn.__name__}: не посчиталась ({type(e).__name__}: {str(e)[:90]})',
                      flush=True)
                r.bad += 1
        print(f'цепочка (живые): расхождений {r.bad}', flush=True)
        return 0          # живые расхождения — предупреждение, а не падение конвейера
    print('проверки цепочки на фикстурах:', flush=True)
    for fn in (link_feed_to_role, link_dining_table, link_daily_limit, link_pinned_first, link_rooms_enabled, link_quiz_golden):
        fn(r)
    print(f'tests_chain selftest: ошибок {r.bad}', flush=True)
    return 1 if r.bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
