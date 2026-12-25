"""25.12, директор ❓68 + ❓67: явные размеры магазина → в копию `products` и в пересчёт отбора Z60 (yavnye_v_kopiyu.py, razmer_yavnyj.yavnye_razmery_konsoli). Без базы и сети."""
import json

import pytest

from tools.scout import razmer_yavnyj as RY
from tools.scout.konveyer import kopiya_razmerov as K
from tools.scout.konveyer import yavnye_v_kopiyu as Y

KONSOL = 'Консоль Glasar 120x43x80 см Эргономичные параметры'
KONSOL_P = {'Длина': '120', 'Ширина': '43', 'Высота': '80'}


def test_konsol_bolshaya_shirina_menshaya_glubina():
    r = RY.yavnye_razmery_konsoli(KONSOL, KONSOL_P)
    assert r['polnyj'] and (r['osi']['sh'], r['osi']['g'], r['osi']['v']) == (120.0, 43.0, 80.0)
    r = RY.yavnye_razmery_konsoli('Консоль пристенная 81x30x82см', {'Длина': '30', 'Ширина': '81', 'Высота': '82'})
    assert (r['osi']['sh'], r['osi']['g']) == (81.0, 30.0), 'по max/min, а не по порядку полей карточки'


def test_konsol_bez_sm_ili_s_mm_ili_bez_vysoty_ne_beretsya():
    assert not RY.yavnye_razmery_konsoli('Консоль 120x43x80', KONSOL_P)['polnyj']
    assert not RY.yavnye_razmery_konsoli('Консоль 1200x430x800 мм', {'Длина': '1200', 'Ширина': '430', 'Высота': '800'})['polnyj']
    assert not RY.yavnye_razmery_konsoli('Консоль 120x43 см', KONSOL_P)['polnyj'], 'высота 80 не в группе «см»'
    assert not RY.yavnye_razmery_konsoli(KONSOL, {'Длина': '120', 'Высота': '80'})['polnyj'], 'вторая горизонталь не названа'


def test_konsol_gorizontali_ne_v_gruppe_sm_ne_berutsya():
    # высота подтверждена («Высота 80 см»), а Длина/Ширина — числа без «см» рядом: единицы горизонталей магазин не назвал
    assert not RY.yavnye_razmery_konsoli('Консоль, артикул 120/43. Высота 80 см', KONSOL_P)['polnyj']
    # числа горизонталей стоят и в группе «см», и в группе «мм» — единица двусмысленна, не принимаем
    t = 'Консоль 120x43 см, в коробке 120x43 мм. Высота 80 см'
    assert not RY.yavnye_razmery_konsoli(t, KONSOL_P)['polnyj']


def test_osnovaniya_u_vseh_zapisej():
    assert Y.osnovaniya({'a': (1, 2, 3), 'b': (4, 5, 6)}) == {'a': Y.OSNOVANIE, 'b': Y.OSNOVANIE} and 'см' in Y.OSNOVANIE


def test_obshchaya_funktsiya_dlinu_po_prezhnemu_ne_beret():
    r = RY.yavnye_razmery(KONSOL, KONSOL_P)
    assert not r['polnyj'] and 'dlina' in r['otkaz'], 'правило max/min — только у консоли'


def test_razmery_tovara_po_vidu():
    assert Y.razmery_tovara('консоль', KONSOL, KONSOL_P)['polnyj']
    assert not Y.razmery_tovara('камин', KONSOL, KONSOL_P)['polnyj'], 'у камина «Длина» осью не считается'
    assert Y.razmery_tovara('камин', 'Электрокамин 60x25x55 см', {'Ширина': '60', 'Глубина': '25', 'Высота': '55'})['polnyj']
    t = Y.razmery_tovara('торшер', 'Торшер 40x40x160 см', {'Ширина': '40', 'Глубина': '40', 'Высота': '160'})
    assert not t['polnyj'] and 'tip' in t['otkaz'], 'торшер в этот шаг не входит (❓66 нет), даже с явным «см»'


def test_reshenie_ne_pishet_nastoyashchie_i_vne_pravdopodobiya():
    tro, p = Y.reshenie('консоль', '', 'plaus:1 prior:2', KONSOL, KONSOL_P)
    assert tro == (120.0, 43.0, 80.0) and p == 'явный'
    tro, p = Y.reshenie('консоль', '', 'scrape', KONSOL, KONSOL_P)
    assert tro is None and 'уже настоящие' in p, 'scrape/manual не перезаписываем'
    tro, p = Y.reshenie('консоль', '', 'manual', KONSOL, KONSOL_P)
    assert tro is None
    tro, p = Y.reshenie('кашпо', 'кашпо', 'prior:3', 'Кашпо 300x300x250 см', {'Ширина': '300', 'Глубина': '300', 'Высота': '250'})
    assert tro is None and 'вне правдоподобия' in p, 'кашпо 3 м — не правдоподобно (предел роли 90 см)'
    tro, p = Y.reshenie('камин', 'камин', 'prior:2', 'Камин', {'Ширина': '60', 'Высота': '55'})
    assert tro is None and p.startswith('не явный')


def test_svodka_po_vidam():
    itogi = [('консоль', 'a', (1.0, 1.0, 1.0), 'явный'), ('консоль', 'b', None, 'не явный: нет «см»'), ('камин', 'c', None, 'уже настоящие размеры (scrape)')]
    c = Y.svodka(itogi)
    assert c[('консоль', 'всего')] == 2 and c[('консоль', 'записать')] == 1 and c[('консоль', 'не явный')] == 1 and c[('камин', 'уже настоящие размеры')] == 1


def test_tekst_stranicy_tolko_svoi_polya():
    stranica = ('<title>Кашпо Glasar 30x30x25 см</title><meta property="og:description" content="Размер 30х30х25 см">'
                '<script type="application/ld+json">{"@type":"Product","name":"Кашпо","description":"Высота 25 см"}</script>'
                '<div class="pohozhie">Другое кашпо 180 см</div>')
    t = Y.tekst_stranicy_svoj(stranica)
    assert '30x30x25 см' in t and 'Высота 25 см' in t and '180' not in t, 'блок «похожие» не берём'


def test_zapis_tolko_v_kopiyu_s_osnovaniem():
    nov = {'99272_1': (120.0, 43.0, 80.0)}
    sql = K.sql_zapisi(nov, {'99272_1': 'https://tvoydom.ru/catalog/1/'}, K.TABLICA, Y.KOGDA, {'99272_1': Y.OSNOVANIE}, Y.KTO)
    assert len(sql) == 1 and sql[0].startswith('update public.products_kopiya_1223 set bylo = ') and 'w_cm = 120, d_cm = 43, h_cm = 80' in sql[0]
    assert 'and bylo is null' in sql[0] and 'update products ' not in sql[0] and ' public.products ' not in sql[0], 'живая products не трогается, bylo пишется один раз'
    ev = json.loads(sql[0].split("|| '")[1].split("'::jsonb")[0].replace("''", "'"))
    assert ev['w']['basis'] == Y.OSNOVANIE and ev['d']['raw'] == 43.0
    assert "dims_source = 'scrape'" in sql[0]


def test_vidy_bez_torshera():
    assert Y.TIPY == ('камин', 'кашпо', 'консоль')


# ── main(): главное обещание шага — без `--zapisat` в базу не пишем, с ним — только в копию (приёмка r7 25.12, мутации 13 и 14) ──────────────────────

class _Baza:
    """Подмена `K.psql` и `K.dopisat`: читает одну строку товара, запись только считает."""

    def __init__(self, monkeypatch):
        self.sql, self.pisali = [], []
        строка = '\t'.join(['99272_1', '99272', 'ART1', 'prior:2', '', 'https://tvoydom.ru/catalog/ART1/', 'Консоль Glasar 120x43x80 см', 'Описание', json.dumps(KONSOL_P), '60', '40', '80'])

        def psql(sql, tuples=True):
            self.sql.append(sql)
            return строка if 'from products where shop_mid' in sql else ''

        def dopisat(nov, adresa, osnovaniya, kto, tab=K.TABLICA, kogda=Y.KOGDA):
            self.pisali.append(dict(nov=nov, tab=tab, osnovaniya=osnovaniya, kto=kto))
            return len(nov)
        monkeypatch.setattr(K, 'psql', psql)
        monkeypatch.setattr(K, 'dopisat', dopisat)


def _zapusk(tmp_path, *args):
    tipy = tmp_path / 'tipy.json'
    tipy.write_text(json.dumps({'99272_1': 'консоль'}), encoding='utf-8')
    return Y.main([str(tipy), str(tmp_path), *args])


def test_main_bez_zapisat_nichego_ne_pishet(tmp_path, monkeypatch, capsys):
    b = _Baza(monkeypatch)
    assert _zapusk(tmp_path) == 0
    assert b.pisali == [], 'без --zapisat в базу не пишем'
    assert 'сухой прогон' in capsys.readouterr().out
    tsv = (tmp_path / 'yavnye-resheniya.tsv').read_text(encoding='utf-8')
    assert '60×40×80\tprior:2\t120×43×80' in tsv and 'явный' in tsv, 'было → стало и решение для товара посчитано и записано в файл, а не в базу'
    assert all(not s.lstrip().lower().startswith(('update', 'insert', 'create', 'delete')) for s in b.sql), 'psql из main — только чтение'


def test_main_s_zapisat_pishet_tolko_v_kopiyu(tmp_path, monkeypatch, capsys):
    b = _Baza(monkeypatch)
    assert _zapusk(tmp_path, '--zapisat') == 0
    assert len(b.pisali) == 1 and b.pisali[0]['tab'] == 'products_kopiya_1223', 'по умолчанию — копия, не живая products'
    assert b.pisali[0]['nov'] == {'99272_1': (120.0, 43.0, 80.0)} and b.pisali[0]['kto'] == Y.KTO
    assert b.pisali[0]['osnovaniya'] == {'99272_1': Y.OSNOVANIE}
    assert 'записано в копию products_kopiya_1223: 1' in capsys.readouterr().out


def test_main_otkazyvaet_zhivuyu_products(tmp_path, monkeypatch):
    b = _Baza(monkeypatch)
    for tab in ('products', 'public.products', 'catalog_ready'):
        with pytest.raises(SystemExit) as e:
            _zapusk(tmp_path, '--zapisat', '--tablica', tab)
        assert 'только в копию' in str(e.value)
    assert b.pisali == [] and b.sql == [], 'отказ до любого обращения к базе'
    assert _zapusk(tmp_path, '--zapisat', '--tablica', 'products_kopiya_1225') == 0 and b.pisali[-1]['tab'] == 'products_kopiya_1225'


def test_main_ne_pishet_nastoyashchie_i_nejavnye(tmp_path, monkeypatch):
    """Строка с `scrape` (уже настоящий размер) — записывать нечего: `dopisat` не зовётся, даже с --zapisat."""
    b = _Baza(monkeypatch)
    monkeypatch.setattr(K, 'psql', lambda sql, tuples=True: '\t'.join(['99272_1', '99272', 'ART1', 'scrape', '', 'u', 'Консоль Glasar 120x43x80 см', 'Описание', json.dumps(KONSOL_P), '60', '40', '80']))
    assert _zapusk(tmp_path, '--zapisat') == 0
    assert b.pisali == []
