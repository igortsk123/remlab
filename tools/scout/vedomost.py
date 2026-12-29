#!/usr/bin/env python3
"""ВЕДОМОСТЬ ПРОХОЖДЕНИЯ ТОВАРА от фида до сайта — этапы 1–10 (Z184, направление №7, ответ Astra 28.12).

Зачем. Воронка (`pipeline_funnel.py`) считает разные совокупности и не отвечает «где стоит ЭТОТ товар и почему». Ведомость — одна строка
на товар: до какого этапа дошёл, итог (`done` — дошёл до сайта, `not_required` — модель не нужна, `waiting` — ждёт, `stopped` — отсев)
и ПРИЧИНА кодом. Пустой причины нет: у каждого входа есть итог или причина ожидания (автокритерий Z184).

ТОЛЬКО ЧТЕНИЕ: один запрос `select` в транзакции `read only`; в базу ничего не пишется, платных вызовов нет, фото и модели не пересчитываются.
Все существующие товары получают период «до ведомости (ДАТА)»: их состояние читается как есть, без перепроверки (правило владельца 28.12).

Этапы (канон Astra, ответ №7 §1):
  1 фид · 2 карточка · 3 обогащение · 4 размеры · 5 наличие · 6 фото и вырезка · 7 модель · 8 цвет · 9 сайт · 10 итог
Этап 8 по товару в базе не ведётся (цвет решает человек по листам, `konveyer/shag_cvet.py`) — это записано честно: причина
`color_not_tracked` у каждой готовой модели, дыра видна в отчёте, а не спрятана.

  ~/venvs/scout/bin/python tools/scout/vedomost.py --report            # числа по этапам и причинам
  ~/venvs/scout/bin/python tools/scout/vedomost.py --tsv ФАЙЛ          # по строке на товар (для сверки и отката: «до»)
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

LEDGER_START = '2026-12-28'
PERIOD = f'до ведомости ({LEDGER_START})'
ASSESSOR_VERSION = 'a1'   # версия оценки фото — та же, что в `salad/preprocess.py` и воронке; в тесте сверяется

STAGES = {1: 'фид', 2: 'карточка', 3: 'обогащение', 4: 'размеры', 5: 'наличие', 6: 'фото и вырезка', 7: 'модель', 8: 'цвет', 9: 'сайт', 10: 'итог'}
STATES = ('done', 'not_required', 'waiting', 'stopped')


def _has(v) -> bool:
    """Значение НЕ пустое. Только для ТЕКСТОВЫХ колонок (роль, адрес фото, хеш, дата). Для булевых — `as_bool`: строка `false` непустая."""
    return v is not None and str(v).strip() != ''


_TRUE_TEXT = frozenset({'true', 't', '1'})


def as_bool(v) -> bool:
    """Строгий разбор булева из базы (Z216). psql отдаёт `t`/`f`, а `::text` — `true`/`false`; обе записи — одна и та же правда.
    Истина — только bool True, число 1 и тексты true/t/1 (любой регистр, пробелы по краям). Всё остальное — ложь: false/f/0, пусто, None,
    а также незнакомое значение (`{}`, `yes`) — лучше недосчитать «на сайте», чем завысить (ведомость 28.12: 2 239 вместо 1 324)."""
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v == 1
    return v is not None and str(v).strip().lower() in _TRUE_TEXT


def _pos(v) -> bool:
    try:
        return float(v) > 0
    except (TypeError, ValueError):
        return False


def dims_ok(r: dict) -> bool:
    """Три меры, либо диаметр и высота, либо длина и высота — как берёт задание модели (`mesh_c_dims`)."""
    three = all(_pos(r.get(k)) for k in ('w_cm', 'd_cm', 'h_cm'))
    return three or (_pos(r.get('dia_cm')) and _pos(r.get('h_cm'))) or (_pos(r.get('len_cm')) and _pos(r.get('h_cm')))


def classify(r: dict) -> dict:
    """Одна строка товара → {stage, state, reason}. Чистая функция: тот же вход — тот же результат, в базу не ходит.

    Порядок — как в конвейере: первый этап, на котором товар не прошёл, и есть его место. `reason` не пустой НИКОГДА."""
    st = r.get('status')
    if st != 'active':
        return _o(1, 'stopped', f'feed_{st or "unknown"}')                       # archived / missing / неизвестное — не в фиде
    if not _has(r.get('cat_role')):
        return _o(2, 'stopped', 'card_no_role')
    if not _has(r.get('image_url')):
        return _o(2, 'stopped', 'card_no_photo_url')
    if not _pos(r.get('price_rub')):
        return _o(2, 'stopped', 'card_no_price')
    if (r.get('mesh_status') or 'none') == 'ready':
        return _site(r)                                                          # модель уже есть — места на этапах 3–7 пройдены ФАКТОМ; огрехи — в `flags`
    if not r.get('mesh_required'):
        return _o(7, 'not_required', 'mesh_not_required')                        # мягкий декор и прочее без объёмной модели
    es = r.get('enrichment_status') or 'none'
    if es == 'stale':
        return _o(3, 'waiting', 'enrichment_stale')                              # смысл карточки сменился после оценки (Z186: в новую генерацию не идёт)
    if es != 'current':
        return _o(3, 'waiting', 'enrichment_pending' if es == 'pending' else f'enrichment_{es}')
    if not dims_ok(r):
        return _o(4, 'waiting', 'dims_missing')
    if not r.get('in_stock'):
        return _o(5, 'stopped', 'stock_out')
    if not _has(r.get('stock_evidence_at')):
        return _o(5, 'waiting', 'stock_unconfirmed')                             # наличие без свежего подтверждения (город — Z189)
    v = r.get('verdict')
    if not _has(r.get('source_sha')):
        return _o(6, 'waiting', 'photo_not_cut')
    if not _has(v):
        return _o(6, 'waiting', 'photo_not_assessed')
    if v != 'ok':
        return _o(6, 'stopped', f'photo_{v}')
    ms = r.get('mesh_status') or 'none'
    if ms in ('rejected', 'quarantine'):
        return _o(7, 'stopped', f'model_{ms}')
    if ms == 'stale':
        return _o(7, 'waiting', 'model_stale')
    if ms != 'ready':
        return _o(7, 'waiting', 'model_queued' if r.get('job_status') in ('queued', 'submitted', 'running') else
                  'model_wanted' if r.get('demand_status') == 'wanted' else 'model_not_queued')
    return _site(r)                                                               # (сюда ready не попадёт — он ушёл выше; оставлено для читаемости порядка)


def flags(r: dict) -> list[str]:
    """Огрехи ГОТОВОЙ модели, найденные задним числом: не меняют итог, но видны в отчёте (вход для Z186 и Z188)."""
    out = []
    if (r.get('mesh_status') or 'none') != 'ready':
        return out
    if (r.get('enrichment_status') or 'none') != 'current':
        out.append(f"enrichment_{r.get('enrichment_status') or 'none'}")
    if not dims_ok(r):
        out.append('dims_missing')
    if not r.get('in_stock'):
        out.append('stock_out')
    if not _has(r.get('stock_evidence_at')):
        out.append('stock_unconfirmed')
    if r.get('verdict') != 'ok':
        out.append('photo_' + (r.get('verdict') or 'not_assessed'))
    return out


def _site(r: dict) -> dict:
    # цвет по товару в базе не ведётся — причина названа в доке и в отчёте, не пропущена
    b = r.get('binding_status')
    if b == 'ready' and as_bool(r.get('published_3d')):                         # булево: `_has('false')` было истиной (Z216)
        return _o(10, 'done', 'on_site')
    if b == 'blocked':
        return _o(9, 'waiting', f'site_blocked:{(r.get("binding_reason") or "unknown")[:60]}')
    if b == 'ready':
        return _o(9, 'waiting', 'site_not_published')
    return _o(9, 'waiting', 'site_not_bound')


def _o(stage: int, state: str, reason: str) -> dict:
    assert stage in STAGES and state in STATES and reason
    return {'stage': stage, 'state': state, 'reason': reason}


SQL = f"""
select p.shop_mid || ':' || p.external_id, p.status, p.cat_role, case when coalesce(p.image_url, '') <> '' then 'y' end, p.price_rub, p.mesh_required, p.in_stock,
       p.w_cm, p.d_cm, p.h_cm, p.len_cm, p.dia_cm, p.stock_evidence_at,
       coalesce(e.enrichment_status, 'none'), c.source_sha, a.verdict, coalesce(m.mesh_status, 'none'),
       d.status, (select j.status from mesh_jobs j where j.sku = p.shop_mid || ':' || p.external_id
                   order by j.updated desc limit 1),
       b.status, b.published_3d::text, left(regexp_replace(b.reasons::text, '[\\r\\n\\x1f]', ' ', 'g'), 80), 'e'
  from products p
  left join product_enrichment e on e.shop_mid = p.shop_mid and e.external_id = p.external_id
  left join product_photo_current c on c.sku = p.shop_mid || ':' || p.external_id
  left join photo_assessment a on a.source_sha = c.source_sha and a.assessor_version = '{ASSESSOR_VERSION}'
  left join product_mesh_state m on m.sku = p.shop_mid || ':' || p.external_id
  left join mesh_demand d on d.sku = p.shop_mid || ':' || p.external_id
  left join offer_asset_binding b on b.shop_mid = p.shop_mid and b.external_id = p.external_id
 order by 1
"""
COLS = ('sku', 'status', 'cat_role', 'image_url', 'price_rub', 'mesh_required', 'in_stock', 'w_cm', 'd_cm', 'h_cm', 'len_cm', 'dia_cm',
        'stock_evidence_at', 'enrichment_status', 'source_sha', 'verdict', 'mesh_status', 'demand_status', 'job_status',
        'binding_status', 'published_3d', 'binding_reason', 'end')
# 'end' — последняя колонка-«якорь»: `mesh_queue.db` делает `strip()`, а \x1f для него пробел — без якоря у ПОСЛЕДНЕЙ строки отваливаются пустые хвостовые поля


def read_rows() -> list[dict]:
    """Весь каталог одним чтением (транзакция `read only` — запись в базу невозможна)."""
    import mesh_queue as MQ
    out = []
    skipped = 0
    for ln in MQ.db('begin read only;\n' + SQL.strip() + ';\ncommit;', quiet=True):
        if len(ln) != len(COLS):
            skipped += 1                               # служебные строки psql (BEGIN/COMMIT) или строка с разделителем внутри — считаем, не прячем
            continue
        r = dict(zip(COLS, ln))
        for k in ('mesh_required', 'in_stock'):
            r[k] = as_bool(r[k])
        out.append({k: (None if v == '' else v) for k, v in r.items()})
    read_rows.skipped = skipped                        # type: ignore[attr-defined]
    return out


def ledger(rows: list[dict]) -> list[dict]:
    return [{'sku': r['sku'], 'period': PERIOD, **classify(r), 'flags': flags(r)} for r in rows]


def summary(led: list[dict]) -> dict:
    by_state = collections.Counter(x['state'] for x in led)
    by_stage = collections.Counter((x['stage'], x['state']) for x in led)
    by_reason = collections.Counter((x['stage'], x['state'], x['reason'].split(':')[0]) for x in led)
    fl = collections.Counter(f for x in led for f in x.get('flags', []))
    return {'total': len(led), 'by_state': dict(by_state), 'flags_on_ready': dict(fl.most_common()),
            'by_stage_state': {f'{s}:{st}': n for (s, st), n in sorted(by_stage.items())},
            'by_reason': [{'stage': s, 'state': st, 'reason': rs, 'n': n} for (s, st, rs), n in
                          sorted(by_reason.items(), key=lambda kv: (-kv[1], kv[0]))],
            'empty_reason': sum(1 for x in led if not x['reason'])}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--report', action='store_true')
    ap.add_argument('--tsv')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args()
    rows = read_rows()
    led = ledger(rows)
    s = summary(led)
    s['skipped_lines'] = getattr(read_rows, 'skipped', 0)
    if a.tsv:
        with open(a.tsv, 'w', encoding='utf-8') as f:
            f.write('sku\tstage\tstate\treason\tflags\tperiod\n')
            for x in led:
                f.write(f"{x['sku']}\t{x['stage']}\t{x['state']}\t{x['reason']}\t{','.join(x['flags'])}\t{x['period']}\n")
    if a.json:
        print(json.dumps(s, ensure_ascii=False, indent=1))
    else:
        print(f"ведомость ({PERIOD}): товаров {s['total']}; без причины {s['empty_reason']}; пропущено строк {s['skipped_lines']}; по итогу {s['by_state']}")
        print(f"  огрехи у готовых моделей (итог не меняют): {s['flags_on_ready']}")
        for x in s['by_reason'][:40]:
            print(f"  этап {x['stage']:>2} {STAGES[x['stage']]:<15}{x['state']:<13}{x['reason']:<26}{x['n']:>7}")
    return 0 if s['empty_reason'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
