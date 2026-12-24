"""23.12, директор ❓71: запись настоящих размеров с карточек в КОПИЮ таблицы и отчёт «было → стало» (kopiya_razmerov.py). Без живой базы: три строки в памяти."""
import json

from tools.scout.konveyer import kopiya_razmerov as K

# три товара: диван (меняется глубина), пуф (меняются ширина и глубина — «ширина лежала в поле глубины»), кресло (карточка совпала с каталогом)
NOV = {'114082_1': (355.0, 178.0, 94.0), '114667_2': (102.0, 77.0, 45.0), '114667_3': (80.0, 70.0, 85.0)}
ROWS = {'114082_1': dict(w=355.0, h=94.0, d=160.0, ds='prior:2 prior:1', name='Угловой диван Босс', rol='диван'),
        '114667_2': dict(w=77.0, h=45.0, d=84.0, ds='prior:3 prior:1', name='Босс пуф', rol='пуф'),
        '114667_3': dict(w=80.0, h=85.0, d=70.0, ds='param:3', name='Кресло', rol='кресло')}
ADRESA = {'114082_1': 'https://xf.gdeslon.ru/cm/x/?mid=114082&goto=https%3A%2F%2FDIVANBOSS.RU%3A443%2Fdivany%2Fboss%2F&erid=1', '114667_2': 'https://mnogomebeli.com/p/', '114667_3': ''}
FL = {i: ['t', 'меш готов', 't', 'современный', 'file:///m.glb'] for i in NOV}


def test_adres_i_evidence():
    assert K.adres_kartochki(ADRESA['114082_1']) == 'https://DIVANBOSS.RU/divany/boss/'
    assert K.adres_kartochki(ADRESA['114667_2']) == 'https://mnogomebeli.com/p/'
    ev = K.evidence(355.0, 178.0, 94.0, 'https://a/b')
    assert {a: ev[a]['raw'] for a in 'wdh'} == {'w': 355.0, 'd': 178.0, 'h': 94.0} and all(e['source'] == 'page' and e['unit'] == 'cm' for e in ev.values())


def test_sql_zapisi_tolko_v_kopiyu():
    sql = K.sql_zapisi(NOV, ADRESA)
    assert len(sql) == 3 and all(s.startswith('update public.products_kopiya_1223 set bylo = jsonb_build_object(') for s in sql)
    s1 = sql[0]
    assert 'w_cm = 355, d_cm = 178, h_cm = 94' in s1 and "dims_source = 'scrape'" in s1 and "where shop_mid||'_'||external_id = '114082_1'" in s1
    ev = json.loads(s1.split("|| '")[1].split("'::jsonb")[0].replace("''", "'"))                                    # evidence в SQL — читаемый json с адресом карточки
    assert ev['d']['raw'] == 178.0 and ev['w']['url'] == 'https://DIVANBOSS.RU/divany/boss/'
    assert not any(' public.products ' in s or 'update products ' in s for s in sql), 'живая products не трогается'
    assert K.sql_kopii()[0] == 'create table public.products_kopiya_1223 as select * from public.products;'


def test_sosednij_cvet_i_bylo_ne_zatiraetsya():
    """❓76: Денди — своя карточка снята, размер у соседнего цвета: основание в dims_evidence, адрес-образец; `bylo` пишется один раз."""
    nov = {'114667_9': (103.0, 100.0, 90.0)}
    sosed = 'https://mnogomebeli.com/kresla/kresla-dandy/kreslo-krovat-dandy-rogozhka-malmo/!kreslo-krovat-dandy-rogozhka-malmo-siniy/'
    s = K.sql_zapisi(nov, {'114667_9': sosed}, osnovaniya={'114667_9': K.SOSEDNIJ_CVET}, kto='директор ❓76')[0]
    ev = json.loads(s.split("|| '")[1].split("'::jsonb")[0].replace("''", "'"))
    assert all(ev[a]['basis'] == 'по соседнему цвету' and ev[a]['url'] == sosed and ev[a]['source'] == 'page' for a in 'wdh')
    assert s.endswith("where shop_mid||'_'||external_id = '114667_9' and bylo is null;") and "'2026-12-23 директор ❓76'" in s
    assert json.loads(K.sql_zapisi(nov, {})[0].split("|| '")[1].split("'::jsonb")[0])['w']['basis'] == 'card-gabarity'     # по умолчанию — своя карточка
    s2 = K.sql_zapisi(nov, {}, kogda='2026-12-24', osnovaniya={'114667_9': 'сайт производителя'})[0]                      # дата и основание — параметры (сайт производителя, 24.12)
    assert "'2026-12-24 директор ❓71'" in s2 and '"checked": "2026-12-24"' in s2 and 'сайт производителя' in s2


def test_sql_vida_dvojnik_na_kopii():
    vd = ' SELECT p.shop_mid,\n    p.w_cm\n   FROM products p\n     LEFT JOIN product_style_scores s USING (shop_mid, external_id)\n  WHERE p.in_stock;'
    v = K.sql_vida(vd)
    assert v.startswith('create view public.catalog_ready_kopiya_1223 as SELECT p.shop_mid') and 'FROM products_kopiya_1223 p' in v and 'FROM products p' not in v
    try:
        K.sql_vida(' SELECT 1 FROM other o')
        raise AssertionError('нужна ошибка: нет «FROM products p»')
    except ValueError:
        pass


def test_bylo_stalo_chisla():
    fl1 = dict(FL)
    lines, st = K.bylo_stalo(NOV, ROWS, FL, fl1, forma=lambda msid, rol, b, s: ('под вопросом', 'норма'))
    assert len(lines) == 4                                                                      # шапка + 3 товара
    assert st['ось Г изменилась >2 см'] == 2 and st['ось Ш изменилась >2 см'] == 1 and st['ось В изменилась >2 см'] == 0
    assert st['хотя бы одна ось изменилась'] == 2 and st['правдоподобие: ок'] == 3
    assert st['размеры_есть изменилось'] == st['готовность изменилась'] == st['активный каталог: изменилось'] == 0
    c = {ln.split('\t')[0]: ln.split('\t') for ln in lines[1:]}
    assert c['114667_2'][5] == '102×45×77' and c['114667_2'][6] == 'да/нет/да' and c['114667_3'][6] == 'нет/нет/нет'
    assert c['114082_1'][7] == '568→632'
    assert st['форма стало: норма'] == 3


def test_dims_source_scrape_zagruzka_fida_ne_zatret():
    """Приёмка r4 В1: `page:3` загрузка фида (`load3.py`: бережёт только scrape/manual) затёрла бы — пишем `scrape`, «страница магазина» остаётся в dims_evidence."""
    assert K.DIMS_SOURCE in ('scrape', 'manual')
    s = K.sql_zapisi({'114082_1': (355.0, 178.0, 94.0)}, {})[0]
    assert "dims_source = 'scrape'" in s and 'page:3' not in s.split('dims_evidence')[0]
    assert json.loads(s.split("|| '")[1].split("'::jsonb")[0])['d']['source'] == 'page'


def test_pravdopodobie_iz_tablic_dim_resolver():
    """Приёмка r4 В2: пределы — `ROLE_MAX_CM`/`ROLE_MAX_H_CM`/`ROLE_MIN_D_CM` из dim_resolver, не свои: стенка 420 годна, ваза 300 нет, зеркало глубиной 2 см годно."""
    from tools.scout import dim_resolver as DR
    assert K.pravdopodobno('стенка', 420, 60, 200) and not K.pravdopodobno('ваза', 300, 20, 30)
    assert K.pravdopodobno('зеркало', 80, 2, 120) and not K.pravdopodobno('пуф', 50, 4, 40)       # глубина зеркала — толщина (ROLE_MIN_D_CM), у пуфа 4 см нельзя
    assert K.pravdopodobno('диван', DR.ROLE_MAX_CM['диван'], 100, 90) and not K.pravdopodobno('диван', DR.ROLE_MAX_CM['диван'] + 1, 100, 90)
    assert K.pravdopodobno('ваза', 20, 20, DR.ROLE_MAX_H_CM['ваза']) and not K.pravdopodobno('ваза', 20, 20, DR.ROLE_MAX_H_CM['ваза'] + 1)    # у вазы высота своя
    assert not K.pravdopodobno('кресло', 450, 100, 90) and not K.pravdopodobno('пуф', 50, 50, 340) and not K.pravdopodobno('пуф', float('nan'), 50, 40)


def test_aktivnost():
    assert K.aktiven(['t', 'меш готов', 't', 'лофт']) and not K.aktiven(['f', 'меш готов', 't', 'лофт']) and not K.aktiven(['t', 'меш готов', 't', ''])
