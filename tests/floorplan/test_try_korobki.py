"""Коробки мебели /try (`tools/floorplan/korobki.py`, план serye-korobki-01, T-20261208-29): выключатель, геометрия ровно как в ответе, «есть товар», 3D-план."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))

import korobki as K  # noqa: E402
import plan_edits  # noqa: E402

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location('catalog_rules_t', ROOT / 'tools' / 'scout' / 'catalog_rules.py')      # файл по пути: tools/scout не попадает в sys.path всей сессии
CR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(CR)

PROD = "select 'products:' || p.cat_role from products p where " + CR.products_shown_sql()      # запрос ролей из products — одно условие «можно показать», общее с каталогом
PLAN = json.loads((ROOT / 'tests' / 'unit' / 'fixtures' / 'trial-korobki.json').read_text(encoding='utf-8'))
ROLI = {'products:диван', 'products:шкаф', 'products:пуф', 'products:ковёр'}       # ключи как у туров (`opus-mebel-tur.json:roli`)


def cfg(**kw):
    return dict(K.rules(), enabled=True, **kw)


def nelzya():
    raise AssertionError('при выключенном шаге базу не зовём')


def itog():
    return {'panels': [{'id': 'p0', 'rooms': []}, {'id': 'p1', 'rooms': []}]}


def test_vyklyuchatel_tolko_bool():
    # шаг включён владельцем (TG 4114); выключатель — только True, строки и пустой конфиг не включают
    assert isinstance(K.rules()['enabled'], bool) and K.vkl({'enabled': True}) and not K.vkl({}) and not K.vkl({'enabled': 'true'})


def test_vykl_nichego_ne_chitaet(tmp_path):
    res = itog()
    assert K.dobavit_v_result(res, tmp_path / 'нет.json', cfg=K.rules(), roli=nelzya) == 0
    assert res == itog()
    plan = copy.deepcopy(PLAN)
    assert K.dobavit_v_plan(plan, cfg=K.rules(), roli=nelzya) is plan and plan == PLAN


def test_vkl_korobki_rovno_kak_v_otvete(tmp_path):
    p = tmp_path / 'plan-clean.json'
    p.write_text(json.dumps(PLAN, ensure_ascii=False), encoding='utf-8')
    res = itog()
    assert K.dobavit_v_result(res, p, log=lambda m: None, cfg=cfg(), roli=lambda: ROLI) == 6
    a, b = res['panels'][0]['furniture'], res['panels'][1]['furniture']
    # люстра не на полу, стул с нулевым размером — не рисуются
    assert [x['type'] for x in a] == ['диван', 'кровать', 'банкетка', 'шкаф-купе', 'ковёр'] and [x['type'] for x in b] == ['унитаз']
    assert a[0] == {'type': 'диван', 'c': [200.0, 300.0], 'w': 220.0, 'd': 90.0, 'rot': 0.0, 'h': 85.0, 'goods': True, 'ru': 'диван', 'en': 'sofa'}
    assert (a[1]['c'], a[1]['w'], a[1]['d'], a[1]['rot'], a[1]['goods']) == ([500.0, 150.0], 160.0, 200.0, 90.0, False)
    assert a[4]['flat'] is True


def test_rol_kataloga_shkaf_kupe_i_banketka():
    got = {t: K.predmet({'type': t, 'center': [1, 1], 'size': [1, 1]}, 100, {'products:шкаф', 'products:пуф'}, cfg())['goods'] for t in ('шкаф-купе', 'банкетка', 'кровать', 'шкаф')}
    assert got == {'шкаф-купе': True, 'банкетка': True, 'кровать': False, 'шкаф': True}


def test_roli_odin_spisok_s_turami():
    """Коробки читают `roli` туров (второго списка нет): письменный стол → bedroom:«стол рабочий», прихожая (модуль) → hall:«прихожая»; типа нет в списке — products:<тип>."""
    tur = json.loads(K.TUR.read_text(encoding='utf-8'))['roli']
    assert K.roli_tipov() == tur and 'rol' not in K.rules()
    one = lambda t, have: K.predmet({'type': t, 'center': [1, 1], 'size': [1, 1]}, 100, have, cfg())['goods']
    assert one('письменный стол', {'bedroom:стол рабочий'}) and not one('письменный стол', {'products:письменный стол'})
    assert one('прихожая (модуль)', {'hall:прихожая'}) and one('банкетка', {'hall:банкетка'}) and one('банкетка', {'products:пуф'})
    assert one('холодильник', {'products:холодильник'}) and not one('холодильник', {'products:диван'})        # типа нет в `roli` туров → то же имя в products


def test_vysota_iz_otveta_inache_tipovaya():
    p = lambda **kw: K.predmet(dict({'type': 'шкаф-купе', 'center': [1, 1], 'size': [1, 1]}, **kw), 100, set(), cfg())['h']
    assert p(height=2.4) == 240.0 and p() == 220.0
    assert K.predmet({'type': 'неведомое', 'center': [1, 1], 'size': [1, 1]}, 100, set(), cfg())['h'] == 80.0


def test_plan_3d_vysota_priznak_i_shema_planwalk():
    out = K.dobavit_v_plan(plan_edits.ubrat_sluzhebnoe(PLAN), log=lambda m: None, cfg=cfg(), roli=lambda: ROLI)
    f = out['levels'][0]['furniture']
    assert [(x['type'], x['height'], x['x-tovar']) for x in f] == [
        ('диван', 0.85, True), ('кровать', 0.55, False), ('банкетка', 0.45, True), ('шкаф-купе', 2.4, True), ('ковёр', 0.015, True)]
    assert [(x['center'], x['size']) for x in f][:2] == [([2.0, 3.0], [2.2, 0.9]), ([5.0, 1.5], [1.6, 2.0])]
    # повторная отправка (правка плана человеком): чистка служебного и шаг — тот же результат
    assert K.dobavit_v_plan(plan_edits.ubrat_sluzhebnoe(out), log=lambda m: None, cfg=cfg(), roli=lambda: ROLI) == out


def test_baza_ne_otvetila_korobok_net(tmp_path):
    p = tmp_path / 'plan-clean.json'
    p.write_text(json.dumps(PLAN, ensure_ascii=False), encoding='utf-8')
    bad = lambda *a, **kw: subprocess.CompletedProcess(a, 1, '', 'нет контейнера')
    with pytest.raises(RuntimeError):
        K.roli_kataloga(run=bad)
    log, res, plan = [], itog(), copy.deepcopy(PLAN)
    assert K.dobavit_v_result(res, p, log=log.append, cfg=cfg(), roli=lambda: K.roli_kataloga(run=bad)) == 0 and res == itog()
    assert K.dobavit_v_plan(plan, log=log.append, cfg=cfg(), roli=lambda: K.roli_kataloga(run=bad)) is plan
    assert len(log) == 2 and all('не ответила' in m for m in log)


def test_zapros_rolej_tolko_na_chtenie():
    seen = []
    ok = lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, 'products:диван\nproducts:шкаф\n', '')
    assert K.roli_kataloga(run=ok) == {'products:диван', 'products:шкаф'}
    assert 'PGOPTIONS=-c default_transaction_read_only=on' in seen[0] and K.SQL.startswith('select ')


def test_roli_i_iz_room_catalog_kak_u_turov():
    """T-20261211-korobki: кровать, тумба прикроватная, обувница — в room_catalog; запрос ролей обязан читать и его, тем же показом, что туры."""
    seen = []
    ok = lambda cmd, **kw: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, 'products:диван\nbedroom:кровать\nbedroom:тумба прикроватная\n', '')
    assert K.roli_kataloga(run=ok) == {'products:диван', 'bedroom:кровать', 'bedroom:тумба прикроватная'}
    sql = seen[0][seen[0].index('-c') + 1]
    assert PROD in sql and sql.count('from room_catalog') == 2 and ' union ' in sql
    assert "room='bedroom'" in sql and "room='hall'" in sql           # показ — `shown_where` модулей комнат, как у `load_catalog`
    assert seen[0][-2] == '-c' and seen[0].count('-c') == 1          # один запрос, он последний
    assert not any(w in sql.lower() for w in ('insert', 'update ', 'delete', 'drop'))
    # кровать теперь «с товаром»: коробка тёплая, а не серая
    res, plan = itog(), copy.deepcopy(PLAN)
    got = K.v_plan(plan, K.roli_kataloga(run=ok), cfg())
    assert {x['type']: x['x-tovar'] for x in got['levels'][0]['furniture']}['кровать'] is True


def test_sql_rolej_vozvrashchaet_sys_path_proba_sovetnika():
    """Проба советника (ответ 72): после `sql_rolej` следующий `import pipeline` берёт tools/floorplan, а не tools/scout (там pipeline лезет в сеть). Без сети: смотрим `find_spec`."""
    import importlib.util
    fp, sc = str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'scout')
    saved, mods = list(sys.path), {k: sys.modules.pop(k) for k in ('pipeline',) if k in sys.modules}
    try:
        sys.path[:] = [fp] + [p for p in saved if p not in (fp, sc)]
        before = list(sys.path)
        K.sql_rolej(log=lambda m: None)
        assert sys.path == before
        assert Path(importlib.util.find_spec('pipeline').origin).parent == Path(fp)
        # и при ошибке: правило комнаты не прочиталось → путь тот же, комната пропущена, products остаются, строка в журнал
        import catalog_items as CI
        real, log = CI._rc, []
        CI._rc = lambda room: (_ for _ in ()).throw(ValueError('битое правило'))
        try:
            sql = K.sql_rolej(log=log.append)
        finally:
            CI._rc = real
        assert sys.path == before and PROD in sql and 'room_catalog' not in sql
        assert len(log) == 2 and all('правило комнаты' in m and 'products остаются' in m for m in log)
        assert Path(importlib.util.find_spec('pipeline').origin).parent == Path(fp)
    finally:
        sys.path[:] = saved
        sys.modules.update(mods)


def test_oshibka_komnaty_ne_snimaet_korobki_s_products(tmp_path):
    """Сбой правила ОДНОЙ комнаты: запрос всё равно строится (products + вторая комната), а не «все коробки сняты»."""
    import catalog_items as CI
    real, log = CI._rc, []

    def flaky(room):
        if room == 'hall':
            raise ValueError('битое правило прихожей')
        return real(room)
    CI._rc = flaky
    try:
        sql = K.sql_rolej(log=log.append)
    finally:
        CI._rc = real
    assert PROD in sql and "room='bedroom'" in sql and "room='hall'" not in sql and len(log) == 1 and 'hall' in log[0]


def test_tovar_v_nalichii_s_mertvym_foto_korobka_seraya():
    """Приёмка 74 В-P1: «товар есть» — не только in_stock, а то же условие показа, что у каталога (`catalog_rules.products_shown_sql`): фото есть и не мертво.
    Условие — ровно то, что стоит в запросе ролей (`sql_rolej`); гоняем его на настоящих строках (sqlite понимает coalesce/nullif)."""
    import sqlite3
    sql = K.sql_rolej(log=lambda m: None)
    assert PROD in sql and 'photo_alive' in sql                                   # одно условие, не копия: запрос ролей берёт его из catalog_rules
    db = sqlite3.connect(':memory:')
    db.execute('create table products (cat_role text, in_stock int, image_url_hd text, image_url text, photo_alive int, status text)')
    db.executemany('insert into products values (?,?,?,?,?,?)', [
        ('диван', 1, 'http://x/1.jpg', None, None, 'active'),     # фото не проверяли — показываем (NULL не блокирует)
        ('шкаф', 1, 'http://x/2.jpg', None, 0, 'active'),         # в наличии, фото МЕРТВО — не показываем
        ('стол обеденный', 1, '', '', 1, 'active'),                # адреса фото нет
        ('стул', 0, 'http://x/4.jpg', None, 1, 'active'),         # не в наличии
        ('пуф', 1, '', 'http://x/5.jpg', 1, 'active'),            # только превью, живое — показываем
        ('кресло', 1, 'http://x/6.jpg', None, 1, 'archived')])    # выпал из фида, по странице ещё в наличии: карточки товара нет (Z87) — не показываем
    have = {r[0] for r in db.execute(PROD)}
    assert have == {'products:диван', 'products:пуф'}
    got = {t: K.predmet({'type': t, 'center': [1, 1], 'size': [1, 1]}, 100, have, cfg())['goods'] for t in ('диван', 'шкаф', 'стол обеденный', 'стул', 'пуф', 'кресло')}
    assert got == {'диван': True, 'шкаф': False, 'стол обеденный': False, 'стул': False, 'пуф': True, 'кресло': False}      # шкаф с мёртвым фото и кресло из фида — коробка серая


def test_catalog_rules_ne_zagruzilsya_stroka_v_zhurnal(monkeypatch):
    """catalog_rules не импортировался: запрос откатывается на «только в наличии» и об этом — строка в журнал (не молча)."""
    import builtins
    real, log = builtins.__import__, []

    def fake(name, *a, **kw):
        if name == 'catalog_rules':
            raise ImportError('нет модуля')
        return real(name, *a, **kw)
    monkeypatch.setattr(builtins, '__import__', fake)
    sql = K.sql_rolej(log=log.append)
    monkeypatch.undo()
    assert K.SQL in sql and any('catalog_rules не загрузился' in m for m in log)


def test_fajl_rolej_tur_ne_prochitan_stroka_v_zhurnal(tmp_path, monkeypatch):
    """Приёмка 74 А-P3: битый или пропавший файл ролей туров — не молча `{}`, а строка в журнал (раз на причину), и в `dobavit_*` тоже."""
    log = []
    monkeypatch.setattr(K, 'TUR', tmp_path / 'нет.json')
    monkeypatch.setattr(K, '_TUR', {})
    assert K.roli_tipov(log.append) == {} and K.roli_tipov(log.append) == {}
    assert len(log) == 1 and 'файл ролей туров не прочитан' in log[0]               # одна строка, не на каждый предмет
    bad = tmp_path / 'битый.json'
    bad.write_text('{не json', encoding='utf-8')
    monkeypatch.setattr(K, 'TUR', bad)
    assert K.roli_tipov(log.append) == {} and len(log) == 2
    p = tmp_path / 'plan-clean.json'
    p.write_text(json.dumps(PLAN, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(K, '_TUR', {})
    log2, res = [], itog()
    K.dobavit_v_result(res, p, log=log2.append, cfg=cfg(), roli=lambda: ROLI)
    assert sum('файл ролей туров не прочитан' in m for m in log2) == 1 and any('коробки мебели: на плане' in m for m in log2)


def test_try_etazhi_i_vorker_zovut_shag():
    assert 'korobki_v_result(res, col)' in (ROOT / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8')
    assert 'korobki.dobavit_v_plan(plan' in (ROOT / 'tools' / 'floorplan' / 'worker.py').read_text(encoding='utf-8')
