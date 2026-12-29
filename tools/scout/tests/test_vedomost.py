"""Ведомость прохождения товара (tools/scout/vedomost.py, Z184): у каждого входа есть итог или причина; чтение без записи."""
import itertools
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import vedomost as V  # noqa: E402

OK = {'status': 'active', 'cat_role': 'диван', 'image_url': 'y', 'price_rub': '1000', 'mesh_required': True, 'in_stock': True,
      'w_cm': '200', 'd_cm': '90', 'h_cm': '80', 'stock_evidence_at': '2026-12-27', 'enrichment_status': 'current',
      'source_sha': 'abc', 'verdict': 'ok', 'mesh_status': 'none', 'demand_status': 'wanted', 'job_status': None,
      'binding_status': None, 'published_3d': None, 'binding_reason': None}


def c(**kw):
    return V.classify({**OK, **kw})


def test_каждая_ступень_даёт_своё_место_и_причину():
    assert c(status='archived')['stage'] == 1 and c(status='missing')['reason'] == 'feed_missing'
    assert c(cat_role=None)['reason'] == 'card_no_role' and c(image_url=None)['reason'] == 'card_no_photo_url' and c(price_rub='0')['reason'] == 'card_no_price'
    assert c(mesh_required=False) == {'stage': 7, 'state': 'not_required', 'reason': 'mesh_not_required'}
    assert c(enrichment_status='stale')['reason'] == 'enrichment_stale' and c(enrichment_status='pending')['reason'] == 'enrichment_pending'
    assert c(w_cm=None)['reason'] == 'dims_missing'
    assert c(in_stock=False) == {'stage': 5, 'state': 'stopped', 'reason': 'stock_out'}
    assert c(stock_evidence_at=None)['reason'] == 'stock_unconfirmed'
    assert c(source_sha=None)['reason'] == 'photo_not_cut' and c(verdict=None)['reason'] == 'photo_not_assessed'
    assert c(verdict='collage') == {'stage': 6, 'state': 'stopped', 'reason': 'photo_collage'}
    assert c(mesh_status='rejected')['reason'] == 'model_rejected' and c(mesh_status='stale')['reason'] == 'model_stale'
    assert c(job_status='queued')['reason'] == 'model_queued' and c()['reason'] == 'model_wanted'
    assert c(demand_status=None)['reason'] == 'model_not_queued'


def test_готовая_модель_идёт_на_сайт_а_огрехи_в_flags():
    r = {**OK, 'mesh_status': 'ready', 'enrichment_status': 'stale', 'verdict': None, 'in_stock': False}
    assert V.classify(r)['stage'] == 9 and V.classify(r)['reason'] == 'site_not_bound'          # место этапов 3–7 пройдено фактом
    assert V.flags(r) == ['enrichment_stale', 'stock_out', 'photo_not_assessed']
    assert V.classify({**r, 'binding_status': 'ready', 'published_3d': 'true'}) == {'stage': 10, 'state': 'done', 'reason': 'on_site'}
    assert V.classify({**r, 'binding_status': 'blocked', 'binding_reason': '["catalog_dims_missing"]'})['reason'].startswith('site_blocked:')
    assert V.classify({**r, 'binding_status': 'ready'})['reason'] == 'site_not_published'
    assert V.flags({**OK}) == []                                                                # без готовой модели огрехов «задним числом» нет


def test_as_bool_строго_разбирает_булево_из_базы():
    """Z216: `published_3d::text` приходит как 'true'/'false'; `_has('false')` была истиной → «на сайте» 2 239 вместо 1 324."""
    for v in ('true', 'True', 'TRUE', 't', 'T', ' true ', '1', 1, True):
        assert V.as_bool(v) is True, repr(v)
    for v in ('false', 'False', 'FALSE', 'f', 'F', '0', 0, False, '', '  ', None, '{}', 'yes', 'null', 2, 'tru'):
        assert V.as_bool(v) is False, repr(v)


def test_на_сайте_только_ready_и_published_3d_истина():
    """Привязка ready + published_3d=true (+ mesh_status=ready — иначе classify до _site не доходит). `false`/`f`/пусто/None — не на сайте."""
    r = {**OK, 'mesh_status': 'ready', 'binding_status': 'ready'}
    done = {'stage': 10, 'state': 'done', 'reason': 'on_site'}
    for v in ('true', 't', True, '1', 'True'):
        assert V.classify({**r, 'published_3d': v}) == done, repr(v)
    for v in ('false', 'f', False, '0', '', None, 'False'):
        assert V.classify({**r, 'published_3d': v}) == {'stage': 9, 'state': 'waiting', 'reason': 'site_not_published'}, repr(v)
    # blocked остаётся «не готов», даже если published_3d=true (948 таких в базе 29.12)
    assert V.classify({**r, 'binding_status': 'blocked', 'published_3d': 'true', 'binding_reason': 'x'})['reason'].startswith('site_blocked:')
    # без mesh_status=ready на сайт не попасть, как бы ни стояла привязка
    assert V.classify({**r, 'mesh_status': 'stale', 'published_3d': 'true'})['reason'] == 'model_stale'


def test_ведомость_до_после_исправления_on_site_уходит_лишнее():
    """Модель 1 324 / 2 239: из «ready» с published_3d=false (текст) раньше все попадали в on_site; теперь — только true."""
    rows = [{**OK, 'sku': f'1:{i}', 'mesh_status': 'ready', 'binding_status': 'ready', 'published_3d': p}
            for i, p in enumerate(['true'] * 3 + ['false'] * 2 + ['t', 'f', '', None])]

    def old_site(row):                                               # прежнее правило: любой непустой текст
        return row['binding_status'] == 'ready' and row['published_3d'] is not None and str(row['published_3d']).strip() != ''

    before = sum(old_site(x) for x in rows)
    after = sum(x['reason'] == 'on_site' for x in V.ledger(rows))
    assert (before, after) == (7, 4)                                 # true, true, true, t остаются; false, false, f уходят; пусто и None не считались и раньше


def test_строки_published_3d_из_запроса_не_теряются_в_read_rows():
    """SQL отдаёт published_3d текстом (`::text`): разбор булева обязан это пережить; текстовые колонки по-прежнему идут через `_has`."""
    assert 'b.published_3d::text' in V.SQL and V.as_bool('false') is False and V._has('false') is True


def test_причина_никогда_не_пустая_на_переборе_значений():
    keys = {'status': ['active', 'archived', None], 'cat_role': ['диван', None], 'mesh_required': [True, False],
            'enrichment_status': ['current', 'stale', 'pending', 'none', None], 'w_cm': ['200', None], 'in_stock': [True, False],
            'stock_evidence_at': ['x', None], 'source_sha': ['s', None], 'verdict': ['ok', 'collage', None],
            'mesh_status': ['none', 'ready', 'stale', 'rejected', 'quarantine', None], 'binding_status': [None, 'ready', 'blocked']}
    names = list(keys)
    n = 0
    for combo in itertools.product(*(keys[k] for k in names)):
        r = V.classify({**OK, **dict(zip(names, combo))})
        assert r['reason'] and r['state'] in V.STATES and r['stage'] in V.STAGES, combo
        n += 1
    assert n > 5000


def test_ведомость_строка_на_товар_с_периодом_до_ведомости():
    led = V.ledger([{**OK, 'sku': '1:1'}, {**OK, 'sku': '1:2', 'status': 'archived'}])
    assert [x['sku'] for x in led] == ['1:1', '1:2'] and all(x['period'] == V.PERIOD for x in led)
    assert V.PERIOD.startswith('до ведомости (') and V.LEDGER_START in V.PERIOD
    s = V.summary(led)
    assert s['total'] == 2 and s['empty_reason'] == 0 and s['by_state'] == {'waiting': 1, 'stopped': 1}


def test_только_чтение_и_версия_оценки_фото_та_же():
    src = (HERE.parent / 'vedomost.py').read_text(encoding='utf-8')
    assert 'begin read only;' in src
    body = re.sub(r'"""[\s\S]*?"""', '', src)                                                    # без доков и SQL-текста с кавычками не обойтись — SQL ищем отдельно
    sql = V.SQL.lower()
    for bad in ('insert ', 'update ', 'delete ', 'drop ', 'alter ', 'create ', 'truncate '):
        assert bad not in sql, bad
    assert 'subprocess' not in body and 'requests' not in body and 'urllib' not in body          # платных и сетевых вызовов нет
    pre = (HERE.parent / 'salad' / 'preprocess.py').read_text(encoding='utf-8')
    assert re.search(rf"^ASSESSOR_VERSION = '{V.ASSESSOR_VERSION}'", pre, re.M)


def test_воронка_считает_принятые_модели_по_настоящим_статусам():
    """В asset_revisions нет статуса accepted (есть generated / owner_reject / failed / flat_shape / superseded, замер devdb 28.12):
    строка воронки «мешей принято» с одним accepted всегда была 0. Считаем как asset_coverage и catalog_items — accepted и generated."""
    f = (HERE.parent / 'pipeline_funnel.py').read_text(encoding='utf-8')
    m = re.search(r"asset_revisions where status\s*(=|in)\s*([^\"]+)\"", f)
    assert m and m.group(1) == 'in' and "'generated'" in m.group(2) and "'accepted'" in m.group(2), m and m.group(0)
