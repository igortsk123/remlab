"""Z1645: проверка цепочки «нужен меш» по ТОМУ ЖЕ условию, что ставит пометку (`mesh_bind.required_where`), за выключателем
`rules/chain-checks.json#mesh_required_v2` / `CHAIN_MESH_REQ_V2=1` (по умолчанию ВЫКЛ). Разбор Z1642: прежняя проверка держала свою
копию условия — без «фото скачивается» и только 21 роль, — 30.12 дала 627 ложных тревог (все с мёртвым фото), а 11 ролей по умолчанию
не проверяла.
  1) выключатель: по умолчанию ВЫКЛ, «1» в окружении или true в файле — ВКЛ, нечитаемый файл — ВЫКЛ;
  2) один источник: запрос проверки и запрос пометки содержат один и тот же `required_where`;
  3) ВЫКЛ — прежний запрос без изменений;
  4) фикстура на ПУСТОЙ базе TEST_DATABASE_URL (своя схема, в конце снимается): 578 с мёртвым фото не считаются, живой без пометки
     и «кровать» без пометки — считаются (2), прежнее условие на тех же строках даёт 580. Нет базы или psql — пропуск с причиной.
    python3 tools/scout/tests/test_chain_mesh_req_v2.py      (или pytest)"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))   # tools/scout
sys.path.insert(1, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'salad'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_chain_mesh_req_v2')  # временное теста — на диске, не в /tmp; папка убирается при выходе
import tempfile  # noqa: E402

import mesh_bind as MB  # noqa: E402
import tests_chain as TC  # noqa: E402

NEED = ['люстра', 'диван', 'кровать']      # «кровать» — роль по умолчанию канона: её нет в явном списке asset-strategies.json
SQUARE = ['ваза']
DIMLESS = ['112923:24']


class Podmena:
    """Подменяет атрибуты модулей на время теста и возвращает их обратно."""
    def __init__(self, *trojki):
        self.trojki, self.bylo = trojki, []

    def __enter__(self):
        for mod, name, val in self.trojki:
            self.bylo.append((mod, name, getattr(mod, name)))
            setattr(mod, name, val)
        return self

    def __exit__(self, *a):
        for mod, name, val in reversed(self.bylo):
            setattr(mod, name, val)


def _bez_bazy():
    """Роли и «категории без размеров» — без обращения к базе."""
    ex = MB.DL.exclude_sql
    return Podmena((MB, 'need_and_square', lambda: (NEED, [], SQUARE)),
                   (MB.DL, 'exclude_sql', lambda alias='p', keys=None: ex(alias, keys=DIMLESS)))


def test_vyklyuchatel_po_umolchaniyu_vykl():
    assert json.load(open(TC.CHAIN_RULES, encoding='utf-8'))['mesh_required_v2'] is False
    assert TC.mesh_req_v2_on(env={}) is False
    assert TC.mesh_req_v2_on(env={'CHAIN_MESH_REQ_V2': '0'}) is False
    assert TC.mesh_req_v2_on(env={'CHAIN_MESH_REQ_V2': 'true'}) is False      # строго «1», как у остальных выключателей
    assert TC.mesh_req_v2_on(env={'CHAIN_MESH_REQ_V2': '1'}) is True
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'chain-checks.json')
        with open(p, 'w', encoding='utf-8') as f:
            json.dump({'mesh_required_v2': True}, f)
        assert TC.mesh_req_v2_on(env={}, path=p) is True
        with open(p, 'w', encoding='utf-8') as f:
            f.write('{не json')
        assert TC.mesh_req_v2_on(env={}, path=p) is False
        assert TC.mesh_req_v2_on(env={}, path=os.path.join(d, 'net.json')) is False


def test_odin_istochnik_s_pometkoj():
    with _bez_bazy():
        q_miss, q_dead = TC.mesh_required_v2_sql()
        rw = MB.required_where(NEED, SQUARE)
        assert rw in q_miss
        assert 'coalesce(p.photo_alive, true)' in rw and "'кровать'" in rw and DIMLESS[0] in rw
        assert 'not coalesce(p.mesh_required, false)' in q_miss
        assert 'p.photo_alive is false' in q_dead and "'кровать'" in q_dead
        pisal = []
        with Podmena((MB, 'sql_stdin', pisal.append)):
            MB.mark_required()
    assert any(rw in s and 'set mesh_required = true' in s for s in pisal), 'пометка ставится не по required_where'


def test_vykl_prezhnij_zapros():
    zaprosy = []
    with Podmena((TC, 'sql', lambda q: zaprosy.append(q) or '0'), (TC, 'mesh_req_v2_on', lambda: False)):
        TC.live_mesh_required(TC.Report())
    assert len(zaprosy) == 1 and 'p.image_url is not null' in zaprosy[0] and 'photo_alive' not in zaprosy[0]
    zaprosy.clear()
    with _bez_bazy(), Podmena((TC, 'sql', lambda q: zaprosy.append(q) or '0'), (TC, 'mesh_req_v2_on', lambda: True)):
        TC.live_mesh_required(TC.Report())
    assert len(zaprosy) == 2 and 'coalesce(p.photo_alive, true)' in zaprosy[0]


SHEMA = f'd1z1645_{os.getpid()}'
TABLICY = """
create table products (shop_mid int, external_id text, cat_role text, in_stock bool, image_url text, image_url_hd text,
  photo_alive bool, h_cm numeric, w_cm numeric, d_cm numeric, dia_cm numeric, category_id int, mesh_required bool);
create table product_enrichment (shop_mid int, external_id text, enriched_at timestamptz, payload jsonb);
-- 578 с мёртвым фото (как ночь 30.12), всё прочее годно
insert into products select 99272, 'dead' || g, 'люстра', true, 'http://x/' || g || '.jpg', null, false, 50, 40, 40, null, 1, false
  from generate_series(1, 578) g;
insert into products values
  (99272, 'zhivoj', 'люстра', true, 'http://x/z.jpg', null, true, 50, 40, 40, null, 1, false),       -- живой без пометки → находка
  (99272, 'krovat', 'кровать', true, 'http://x/k.jpg', null, null, 100, 160, 200, null, 1, false),   -- роль по умолчанию → находка
  (99272, 'pomechen', 'люстра', true, 'http://x/p.jpg', null, true, 50, 40, 40, null, 1, true),     -- с пометкой
  (112923, 'dimless', 'диван', true, 'http://x/d.jpg', null, true, 80, 200, 90, null, 24, false),   -- категория без размеров
  (99272, 'net-v-nalichii', 'люстра', false, 'http://x/n.jpg', null, true, 50, 40, 40, null, 1, false),
  (99272, 'ne-obogashchen', 'люстра', true, 'http://x/o.jpg', null, true, 50, 40, 40, null, 1, false);
insert into product_enrichment select shop_mid, external_id, now(), '{"model": {"styles": ["лофт"]}}'
  from products where external_id <> 'ne-obogashchen';
"""


def _psql(url, q, shema=None):
    env = dict(os.environ, PGOPTIONS=f'-c search_path={shema}' if shema else '')
    r = subprocess.run(['psql', url, '-qtA', '-v', 'ON_ERROR_STOP=1'], input=q, capture_output=True, text=True, env=env, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stderr[:300])
    return r.stdout.strip()


def test_fikstura_pustaya_baza():
    url = os.environ.get('TEST_DATABASE_URL')
    if not url or subprocess.run(['sh', '-c', 'command -v psql'], capture_output=True).returncode:
        msg = 'нет TEST_DATABASE_URL или psql — фикстура на базе не прогнана'
        if os.environ.get('PYTEST_CURRENT_TEST'):
            import pytest
            pytest.skip(msg)
        print('SKIP', msg)
        return
    _psql(url, f'create schema {SHEMA};')
    try:
        _psql(url, TABLICY, SHEMA)
        q = lambda s: _psql(url, s, SHEMA)  # noqa: E731
        with _bez_bazy():
            q_miss, q_dead = TC.mesh_required_v2_sql()
        assert int(q(q_miss)) == 2, 'новая проверка: находки — живой без пометки и кровать'
        assert int(q(q_dead)) == 578
        zaprosy = []
        with Podmena((TC, 'sql', lambda s: zaprosy.append(s) or q(s)), (TC, 'mesh_req_v2_on', lambda: False)):
            TC.live_mesh_required(TC.Report())
        assert int(q(zaprosy[0])) == 580, 'прежняя проверка на тех же строках: 578 мёртвых + живой + dimless'
    finally:
        _psql(url, f'drop schema {SHEMA} cascade;')


if __name__ == '__main__':
    bad = 0
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            try:
                fn()
                print('ok  ', name)
            except Exception as e:  # noqa: BLE001
                bad += 1
                print('FAIL', name, type(e).__name__, str(e)[:200])
    print('провалов:', bad)
    sys.exit(1 if bad else 0)
