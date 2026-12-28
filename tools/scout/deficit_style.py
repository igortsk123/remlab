#!/usr/bin/env python3
"""Z190 · дефицит «город × стиль × тип мебели» и приоритет подготовки мешей по нему (направление №7, Astra: «нет метрики дефицита», `mesh_scheduler.py`).

ЗАЧЕМ. Планировщик мешей идёт по близости сетов к готовности и не знает, каких сочетаний покупателю не хватает: можно копить модели, которые покупателю недоступны,
и не делать те, которых нет. Этот модуль считает по каждому сочетанию три числа и отдаёт порядок «где недостаёт больше — первым». Только ЧТЕНИЕ базы (`default_transaction_read_only=on`),
платных вызовов нет, ничего не пишет. В `mesh_scheduler` включается ТОЛЬКО за выключателем `rules/deficit-style.json:vklyucheno` (по умолчанию false), по слову директора/владельца.

ТРИ ЧИСЛА (по товарам с `mesh_required` — мягкому декору меш не нужен):
  доступно      — товар `status=active` и `availability_state='in_stock'` (наличие ПОДТВЕРЖДЕНО; `unknown` — не наличие, считается отдельно: Astra, этап 5);
  с моделью     — из доступных те, у кого `mesh_status='ready'` (годная ревизия текущего фото + решённая ориентация; в `asset_revisions` статуса accepted НЕТ — есть generated/owner_reject/
                  failed/flat_shape/superseded, «принятая» = ready — единый предикат `mesh_ready`; отклонённые человеком — `rejected` — не считаются);
  недостаёт     — доступно − с моделью (из них: без модели / отклонена человеком / устарела / карантин — отдельными колонками).
ИЗМЕРЕНИЯ: тип — `products.cat_role`; стиль — `product_style_scores.top_style`, ТОЛЬКО если `product_enrichment.enrichment_status='current'` (иначе строка «без стиля»);
город — по магазину из `feed-sources.json` (hoff.ru → москва); остальным города в данных пока нет → «неизвестен» ОТДЕЛЬНОЙ строкой (не «везде в наличии»). Когда у карточки появится город
(Z189), его подставляет `gorod_tovara()`.

  python3 deficit_style.py                   # отчёт текстом
  python3 deficit_style.py --json ФАЙЛ --tsv ФАЙЛ --md ФАЙЛ
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'deficit-style.json')
FEEDS = os.path.join(HERE, 'feed-sources.json')

GOROD_NEIZV = 'неизвестен'
BEZ_STILYA = 'без стиля'
BEZ_ROLI = 'без роли'

PSQL = ['docker', 'exec', '-i', '-e', 'PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=120000', 'remlab-devdb', 'psql', '-U', 'remlab',
        '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'), '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\t']

# Одна строка = (магазин, статус обогащения, стиль, роль) и шесть счётчиков. Склейка с обогащением и оценками стиля — по (shop_mid, external_id), обе таблицы по нему уникальны.
SQL_SVODKA = """
select p.shop, coalesce(e.enrichment_status, 'нет'), coalesce(case when e.enrichment_status = 'current' then s.top_style end, ''), coalesce(p.cat_role, ''),
       count(*) filter (where p.availability_state = 'in_stock'),
       count(*) filter (where p.availability_state = 'in_stock' and p.mesh_status = 'ready'),
       count(*) filter (where p.availability_state = 'in_stock' and p.mesh_status = 'rejected'),
       count(*) filter (where p.availability_state = 'in_stock' and p.mesh_status = 'stale'),
       count(*) filter (where p.availability_state = 'in_stock' and p.mesh_status = 'quarantine'),
       count(*) filter (where p.availability_state = 'unknown'),
       count(*) filter (where p.availability_state <> 'in_stock' and p.mesh_status = 'ready')
  from products p
  left join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id
  left join product_style_scores s on s.shop_mid = p.shop_mid and s.external_id = p.external_id
 where p.status = 'active' and p.mesh_required
 group by 1, 2, 3, 4
"""

# Что уже обработано и куда оно попало: все готовые модели (mesh_status=ready) — в отчёте / вне отчёта (мягкий декор, не active) и сколько из попавших без стиля.
SQL_UCHET = """
select count(*) filter (where p.mesh_status = 'ready'),
       count(*) filter (where p.mesh_status = 'ready' and p.status = 'active' and p.mesh_required),
       count(*) filter (where p.mesh_status = 'ready' and p.status = 'active' and not p.mesh_required),
       count(*) filter (where p.mesh_status = 'ready' and p.status <> 'active'),
       count(*) filter (where p.mesh_status = 'ready' and p.status = 'active' and p.mesh_required and p.availability_state = 'in_stock'),
       count(*) filter (where p.mesh_status = 'ready' and p.status = 'active' and p.mesh_required and coalesce(e.enrichment_status, 'нет') <> 'current'),
       count(*) filter (where p.mesh_status = 'ready' and p.status = 'active' and p.mesh_required and e.enrichment_status = 'current' and s.top_style is null),
       count(*) filter (where p.status = 'active' and p.mesh_required),
       count(*) filter (where p.status = 'active' and p.mesh_required and p.availability_state = 'in_stock'),
       count(*) filter (where p.status = 'active' and p.mesh_required and p.availability_state = 'in_stock' and coalesce(e.enrichment_status, 'нет') <> 'current'),
       count(*) filter (where p.status = 'active' and p.mesh_required and p.availability_state = 'in_stock' and e.enrichment_status = 'current' and s.top_style is null)
  from products p
  left join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id
  left join product_style_scores s on s.shop_mid = p.shop_mid and s.external_id = p.external_id
"""
UCHET_POLYA = ('gotovyh_vsego', 'gotovyh_v_otchete', 'gotovyh_myagkij_dekor', 'gotovyh_ne_active', 'gotovyh_v_otchete_v_nalichii', 'gotovyh_bez_stilya_obogashchenie_ne_current',
               'gotovyh_bez_stilya_net_otsenki', 'tovarov_v_otchete', 'dostupnyh_v_otchete', 'dostupnyh_bez_stilya_obogashchenie_ne_current', 'dostupnyh_bez_stilya_net_otsenki')


def rules(path: str | None = None) -> dict:
    """`rules/deficit-style.json`; нет файла — {} (выключено)."""
    try:
        with open(path or RULES, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def vklyucheno(path: str | None = None) -> bool:
    return bool(rules(path).get('vklyucheno', False))


def regiony_magazinov(path: str | None = None) -> dict[str, str]:
    """{магазин: город} из `feed-sources.json` (region: moskva → москва). Нет записи — города нет."""
    try:
        with open(path or FEEDS, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    gor = {'moskva': 'москва'}
    return {v['shop']: gor.get(v.get('region'), v.get('region')) for v in d.values() if isinstance(v, dict) and v.get('shop') and v.get('region')}


def gorod_tovara(shop: str, regiony: dict[str, str] | None = None, gorod_karty: str | None = None) -> str:
    """Город товара. Z189 (a3) даст город у карточки — тогда он приходит параметром `gorod_karty` и главнее магазина; пока — по магазину; иначе «неизвестен» (не «везде»)."""
    if gorod_karty:
        return gorod_karty
    return (regiony if regiony is not None else regiony_magazinov()).get(shop) or GOROD_NEIZV


def psql(sql: str) -> list[list[str]]:
    r = subprocess.run(['nice', '-n', '10', *PSQL], input=sql, capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise RuntimeError('psql: ' + r.stderr.strip()[:300])
    return [ln.split('\t') for ln in r.stdout.splitlines() if ln.strip()]


def svodka_iz_bazy() -> tuple[list[list[str]], list[str]]:
    return psql(SQL_SVODKA), (psql(SQL_UCHET) or [[]])[0]


def agregirovat(rows: list[list[str]], regiony: dict[str, str] | None = None) -> list[dict]:
    """Строки сводки (магазин, статус обогащения, стиль, роль, 7 чисел) → по сочетанию (город, стиль, тип): доступно / с моделью / недостаёт и разбивка недостающего."""
    regiony = regiony_magazinov() if regiony is None else regiony
    acc: dict[tuple[str, str, str], dict] = {}
    for r in rows:
        shop, es, stil, rol = r[0], r[1], r[2], r[3]
        n = [int(x) for x in r[4:11]]
        key = (gorod_tovara(shop, regiony), stil or BEZ_STILYA, rol or BEZ_ROLI)
        a = acc.setdefault(key, dict(dostupno=0, s_modelyu=0, otklonena=0, ustarela=0, karantin=0, ne_podtverzhdeno=0, model_bez_tovara=0, bez_stilya_es={}))
        for k, v in zip(('dostupno', 's_modelyu', 'otklonena', 'ustarela', 'karantin', 'ne_podtverzhdeno', 'model_bez_tovara'), n):
            a[k] += v
        if not stil:
            a['bez_stilya_es'][es] = a['bez_stilya_es'].get(es, 0) + n[0]
    out = []
    for (g, s, t), a in acc.items():
        nedostaet = a['dostupno'] - a['s_modelyu']
        out.append({'gorod': g, 'stil': s, 'tip': t, 'dostupno': a['dostupno'], 's_modelyu': a['s_modelyu'], 'nedostaet': nedostaet,
                    'bez_modeli': nedostaet - a['otklonena'] - a['ustarela'] - a['karantin'], 'otklonena': a['otklonena'], 'ustarela': a['ustarela'], 'karantin': a['karantin'],
                    'ne_podtverzhdeno': a['ne_podtverzhdeno'], 'model_bez_tovara': a['model_bez_tovara']})
    return sorted(out, key=lambda d: (-d['nedostaet'], -d['dostupno'], d['gorod'], d['stil'], d['tip']))


def izmerimo(d: dict) -> bool:
    """Дефицит измерим только там, где известны стиль и тип: «без стиля» — не измеряем (его нельзя сравнить с другими)."""
    return d['stil'] != BEZ_STILYA and d['tip'] != BEZ_ROLI


def tablica_defitsita(agr: list[dict]) -> dict[tuple[str, str, str], int]:
    """{(город, стиль, тип): недостаёт} — только измеримые и только > 0."""
    return {(d['gorod'], d['stil'], d['tip']): d['nedostaet'] for d in agr if izmerimo(d) and d['nedostaet'] > 0}


def poryadok(tovary: list[tuple[str, tuple[str, str, str]]], deficit: dict[tuple[str, str, str], int]) -> list[str]:
    """Порядок очереди подготовки: товары `[(sku, (город, стиль, тип))]` → sku, где недостаёт БОЛЬШЕ — первым. Товар без ключа/без дефицита — дефицит 0, идёт после, а между
    равными порядок ПРЕЖНИЙ (сортировка устойчивая): готовое и принятое не трогаем, переставляем только очередь."""
    return [sku for sku, _k in sorted(tovary, key=lambda t: -int(deficit.get(t[1], 0)))]


def klyuchi_tovarov(skus: list[str], regiony: dict[str, str] | None = None) -> dict[str, tuple[str, str, str]]:
    """sku (`shop_mid:external_id`) → (город, стиль, тип) — тем же правилом, что и сводка (стиль только при enrichment current)."""
    if not skus:
        return {}
    spisok = ','.join("'" + s.replace("'", "''") + "'" for s in skus)
    rows = psql("select p.shop_mid || ':' || p.external_id, p.shop, coalesce(case when e.enrichment_status = 'current' then s.top_style end, ''), coalesce(p.cat_role, '') "
                "from products p "
                "left join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id "
                "left join product_style_scores s on s.shop_mid = p.shop_mid and s.external_id = p.external_id "
                f"where p.shop_mid || ':' || p.external_id in ({spisok})")
    regiony = regiony_magazinov() if regiony is None else regiony
    return {r[0]: (gorod_tovara(r[1], regiony), r[2] or BEZ_STILYA, r[3] or BEZ_ROLI) for r in rows if len(r) == 4}


def uporyadochit_hvost(items: list[tuple[str, str]], rules_path: str | None = None) -> list[tuple[str, str]]:
    """Хвост очереди мешей `[(sku, роль)]` → тот же список, где недостаёт больше — первым. ВЫКЛЮЧАТЕЛЬ `rules/deficit-style.json:vklyucheno` (по умолчанию false) — выключено или любая
    ошибка (база, сеть docker) → список БЕЗ изменений: планировщик не должен падать из-за отчёта. Набор товаров не меняется, только порядок; задания не создаются."""
    if not items or not vklyucheno(rules_path):
        return items
    try:
        rows, _u = svodka_iz_bazy()
        deficit = tablica_defitsita(agregirovat(rows))
        keys = klyuchi_tovarov([s for s, _r in items])
    except Exception as e:  # noqa: BLE001
        print(f'дефицит не посчитан, очередь прежняя: {type(e).__name__}: {str(e)[:80]}')
        return items
    por = poryadok([(s, keys.get(s, ('', '', ''))) for s, _r in items], deficit)
    rol = dict(items)
    return [(s, rol[s]) for s in por]


# ── отчёт ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def uchet_slovar(u: list[str]) -> dict[str, int]:
    return {k: int(v) for k, v in zip(UCHET_POLYA, u)} if u else {}


def itogi(agr: list[dict]) -> dict[str, int]:
    return {k: sum(d[k] for d in agr) for k in ('dostupno', 's_modelyu', 'nedostaet', 'bez_modeli', 'otklonena', 'ustarela', 'karantin', 'ne_podtverzhdeno', 'model_bez_tovara')}


def sgruppirovat(agr: list[dict], po: str) -> list[dict]:
    g: dict[str, dict] = {}
    for d in agr:
        a = g.setdefault(d[po], {po: d[po], 'dostupno': 0, 's_modelyu': 0, 'nedostaet': 0, 'ne_podtverzhdeno': 0})
        for k in ('dostupno', 's_modelyu', 'nedostaet', 'ne_podtverzhdeno'):
            a[k] += d[k]
    return sorted(g.values(), key=lambda x: (-x['nedostaet'], x[po]))


def tekst_otcheta(agr: list[dict], u: dict[str, int], top: int = 30) -> str:
    it = itogi(agr)
    bez = [d for d in agr if d['stil'] == BEZ_STILYA]
    L = ['# Z190 · дефицит «город × стиль × тип» — отчёт (только чтение базы devdb, платного нет, записей 0)', '',
         '## Что взято и почему',
         '- Товары: `products.status=active` и `mesh_required` (мягкому декору меш не нужен — он вне отчёта, считается отдельно).',
         "- **Доступно** = `availability_state='in_stock'` (наличие подтверждено). `unknown` (в фиде «есть», но не подтверждено) — НЕ наличие, считается отдельной колонкой.",
         "- **С моделью** = из доступных `mesh_status='ready'`. В `asset_revisions` статуса accepted нет (есть generated 3651 / owner_reject / failed / flat_shape / superseded), «принятая» — "
         "единый предикат готовности `mesh_ready`: годная ревизия ТЕКУЩЕГО фото + решённая ориентация. Отклонённые человеком (`rejected`) — не с моделью.",
         "- **Стиль** = `product_style_scores.top_style`, только при `product_enrichment.enrichment_status='current'`; иначе строка «без стиля» (в измеримый дефицит не входит).",
         '- **Город**: пока в карточках города нет — магазин из `feed-sources.json` (hoff.ru → москва), остальные «неизвестен» ОТДЕЛЬНОЙ строкой (не «везде в наличии»). Z189 (a3) добавит город карточки.', '',
         '## Итого по отчёту (доступные товары, которым нужен меш)',
         f"- доступно **{it['dostupno']}** · с моделью **{it['s_modelyu']}** · недостаёт **{it['nedostaet']}** "
         f"(без модели {it['bez_modeli']} · отклонена человеком {it['otklonena']} · устарела {it['ustarela']} · карантин {it['karantin']})",
         f"- наличие не подтверждено (`unknown`): {it['ne_podtverzhdeno']} товаров — в «доступно» не входят",
         f"- модель есть, а товара нет в наличии: {it['model_bez_tovara']} (накопленные модели, которые покупателю недоступны)", '']
    if u:
        L += ['## Что затронуто из уже обработанного',
              f"- готовых (принятых) моделей всего (`mesh_status=ready`): **{u['gotovyh_vsego']}**; из них попали в отчёт: **{u['gotovyh_v_otchete']}** "
              f"(в наличии из них {u['gotovyh_v_otchete_v_nalichii']}); не попали: мягкий декор {u['gotovyh_myagkij_dekor']}, товар не active {u['gotovyh_ne_active']}",
              f"- товаров в отчёте (active + нужен меш): {u['tovarov_v_otchete']}, из них доступно {u['dostupnyh_v_otchete']}",
              f"- **без стиля**: среди готовых моделей в отчёте — {u['gotovyh_bez_stilya_obogashchenie_ne_current']} с обогащением не current и {u['gotovyh_bez_stilya_net_otsenki']} current без оценки стиля; "
              f"среди доступных товаров — {u['dostupnyh_bez_stilya_obogashchenie_ne_current']} (не current) и {u['dostupnyh_bez_stilya_net_otsenki']} (current без оценки)", '']
    L += [f'## Топ-{top} сочетаний по нехватке (город · стиль · тип: доступно / с моделью / недостаёт)']
    izm = [d for d in agr if izmerimo(d) and d['nedostaet'] > 0]
    for d in izm[:top]:
        L.append(f"- {d['gorod']} · {d['stil']} · {d['tip']}: {d['dostupno']} / {d['s_modelyu']} / **{d['nedostaet']}**")
    L += ['', '## По типам (недостаёт больше всего)']
    L += [f"- {x['tip']}: {x['dostupno']} / {x['s_modelyu']} / **{x['nedostaet']}**" for x in sgruppirovat(agr, 'tip')[:15]]
    L += ['', '## По стилям'] + [f"- {x['stil']}: {x['dostupno']} / {x['s_modelyu']} / **{x['nedostaet']}**" for x in sgruppirovat(agr, 'stil')]
    L += ['', '## По городам (наличие не подтверждено — в «доступно» не входит: у hoff.ru в базе у ВСЕХ товаров `unknown`, поэтому по Москве «доступно» 0)']
    L += [f"- {x['gorod']}: {x['dostupno']} / {x['s_modelyu']} / **{x['nedostaet']}** · не подтверждено {x['ne_podtverzhdeno']}" for x in sgruppirovat(agr, 'gorod')]
    for x in sgruppirovat(agr, 'gorod'):
        if x['dostupno'] == 0 and x['ne_podtverzhdeno'] > 0:
            L.append(f"- {x['gorod'].capitalize()}: подтверждено 0, не подтверждено {x['ne_podtverzhdeno']} — решает Z189 (это дыра наличия, а не дефицит моделей)")
    L += ['', f'## Без стиля (отдельно, не в измеримом дефиците): сочетаний {len(bez)}, доступно {sum(d["dostupno"] for d in bez)}, с моделью {sum(d["s_modelyu"] for d in bez)}, '
              f'недостаёт {sum(d["nedostaet"] for d in bez)}']
    return '\n'.join(L) + '\n'


def tsv(agr: list[dict]) -> str:
    cols = ('gorod', 'stil', 'tip', 'dostupno', 's_modelyu', 'nedostaet', 'bez_modeli', 'otklonena', 'ustarela', 'karantin', 'ne_podtverzhdeno', 'model_bez_tovara')
    return '\n'.join(['\t'.join(cols)] + ['\t'.join(str(d[c]) for c in cols) for d in agr]) + '\n'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--json')
    ap.add_argument('--tsv')
    ap.add_argument('--md')
    ap.add_argument('--top', type=int, default=30)
    a = ap.parse_args(argv)
    rows, u = svodka_iz_bazy()
    agr = agregirovat(rows)
    us = uchet_slovar(u)
    md = tekst_otcheta(agr, us, a.top)
    for path, text in ((a.md, md), (a.tsv, tsv(agr)), (a.json, json.dumps({'sochetaniya': agr, 'itogi': itogi(agr), 'uchet': us}, ensure_ascii=False, indent=1))):
        if path:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
    if not a.md:
        sys.stdout.write(md)
    return 0


if __name__ == '__main__':
    sys.exit(main())
