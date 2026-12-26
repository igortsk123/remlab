"""25.12, директор ❓73: размер торшера с сайта производителя по артикулу (мм/см) → в копию `products`, ссылка в основании (razmer_izgotovitelya.py). Без базы и сети."""
import json

import pytest

from tools.scout.konveyer import kopiya_razmerov as K
from tools.scout.konveyer import razmer_izgotovitelya as R

NAZ = 'Торшер Citilux CL402933 Вена бронза+кремовый'
URL = 'https://citilux.ru/store/cl402933/'
HTML = ('<html><head><title>Торшер CL402933 Вена</title><style>.a{x:1}</style><script>var Высота, мм 9999 мм</script></head><body>'
        '<div class="menu">Подборка Торшер CL111 Характеристики Высота, мм 500 мм Диаметр, мм 250 мм Артикул: CL111 9 990 ₽</div>'          # чужой блок выше своего
        '<h1>Citilux Вена CL402933</h1><p>Характеристики</p><p>Высота светильника 1,64м, диаметр абажура 42см</p>'
        '<ul><li>Высота, мм 1&nbsp;640 мм</li><li>Ширина — 0 мм</li><li>Диаметр, мм 420 мм</li><li>Высота упаковки 43 см</li><li>Ширина упаковки 44 см</li></ul>'
        '<p>Артикул: CL402933</p><p>19 990 ₽</p>'
        '<div class="opisanie">Характеристики Высота упаковки 43 см</div>'
        '<div class="similar">Торшер CL999 Высота, мм 700 мм Диаметр, мм 300 мм Артикул: CL999</div></body></html>')


def _r(razmetka=HTML):
    t = R.tekst_stranicy(razmetka)
    return R.razmery_stranicy(R.blok_citilux(t, 'cl402933'))


def test_blok_tolko_svoj():
    t = R.tekst_stranicy(HTML)
    b = R.blok_citilux(t, 'cl402933')
    assert b.startswith('Характеристики') and 'Диаметр, мм 420 мм' in b and 'CL111' not in b and 'CL999' not in b and '500 мм' not in b and '700 мм' not in b
    assert R.blok_citilux(t.replace('Артикул: CL402933', 'Код: CL402933'), 'cl402933') == ''      # нет границы блока — пусто
    assert R.blok_citilux('Высота, мм 1640 мм Артикул: CL402933', 'cl402933') == ''                 # нет слова «Характеристики» перед блоком


def test_artikul_iz_nazvaniya():
    assert R.artikul_citilux(NAZ) == 'cl402933'
    assert R.artikul_citilux('Торшер Citilux cl804011 дефанс черный') == 'cl804011'
    assert R.artikul_citilux('Торшер Citilux Вена CL402923T Патина со столиком') == 'cl402923t'
    assert R.artikul_citilux('Торшер Citilux Вена') == ''


def test_stroki_kharakteristik_mm_v_sm_pervaya_zapis():
    r = _r()
    assert r['Высота'][0] == 164.0 and r['Диаметр'][0] == 42.0            # 1 640 мм (с неразрывным пробелом) → 164 см; блок «похожие» и скрипт не берутся (первая запись)
    assert 'Ширина' not in r                                              # «Ширина — 0 мм» — нет меры; «Ширина упаковки 44 см» — не характеристика
    assert r['Высота'][1] == 'Высота, мм 1 640 мм'


def test_sm_i_raznye_edinicy():
    assert R.razmery_stranicy('Высота, см 164 см Диаметр, см 42,5 см')['Диаметр'][0] == 42.5
    assert R.razmery_stranicy('Высота, мм 1640 см') == {}                  # мм слева, см справа — не угадываем
    assert R.razmery_stranicy('Высота 1640 мм Диаметр 420 мм') == {}        # нет «, мм»: строка не из характеристик


def test_pervaya_zapis_osi_i_nol_ne_razmer():
    r = R.razmery_stranicy('Характеристики Высота, мм 1640 мм Высота, мм 999 мм Диаметр, мм 420 мм Ширина, мм 0 мм Длина, см 0 см')
    assert r['Высота'][0] == 164.0                                        # вторая запись той же оси не перебивает первую
    assert 'Ширина' not in r and 'Длина' not in r                          # нуль — «меры нет», а не размер 0


def test_tri_osi_diametr_dve_gorizontali_i_otkazy():
    assert R.tri_osi({'Высота': (164.0, ''), 'Диаметр': (42.0, '')}) == ((42.0, 42.0, 164.0), 'явный')
    assert R.tri_osi({'Высота': (175.0, ''), 'Ширина': (25.0, ''), 'Глубина': (46.0, '')})[0] == (46.0, 25.0, 175.0)    # большая — ширина, меньшая — глубина
    assert R.tri_osi({'Высота': (156.0, ''), 'Ширина': (28.0, ''), 'Длина': (22.0, '')})[0] == (28.0, 22.0, 156.0)
    assert R.tri_osi({'Диаметр': (42.0, '')})[0] is None                  # нет высоты
    assert R.tri_osi({'Высота': (170.0, ''), 'Ширина': (52.0, '')})[0] is None   # одна горизонталь без диаметра
    assert 'неоднозначно' in R.tri_osi({'Высота': (170.0, ''), 'Диаметр': (30.0, ''), 'Ширина': (52.0, '')})[1]


def test_stranica_svoya():
    assert R.stranica_svoya(URL, HTML, 'cl402933')
    assert not R.stranica_svoya('https://citilux.ru/catalog/', HTML, 'cl402933')            # ушли в каталог
    assert not R.stranica_svoya('https://citilux.ru/store/cl402933-b/', HTML, 'cl402933')   # другой артикул в пути
    assert not R.stranica_svoya(URL, '<p>Высота, мм 1640 мм Диаметр, мм 420 мм</p>', 'cl402933')    # артикула на странице нет
    assert not R.stranica_svoya('', '', 'cl402933') and not R.stranica_svoya(URL, HTML, '')


URL_A = 'https://arte-lamp.ru/torshery/dlya-chteniya/A5822PN-1SS/'
NAZ_A = 'Торшер Arte Lamp Goliath A5822PN-1SS'
HTML_A = ('<html><body><p>Артикул: A5822PN-1SS Торшер для чтения. Высота 1700 мм, диаметр 300 мм.</p><p>Размеры и вес Высота 1700 мм Диаметр 300 мм Длина коробки см 33 см Ширина коробки см 69 см '
          'Высота коробки см 26 см Вес светильника в кг 8.797 кг</p><div>Похожие Размеры и вес Высота 900 мм Диаметр 100 мм</div></body></html>')
URL_D = 'https://divinare.ru/catalog/torsheryi/napolnyie/124306-pn-45'
NAZ_D = 'Светильник напольный Divinare 1243/06 pn-45'
HTML_D = ('<html><body><p>Характеристики Основные Артикул 1243/06 PN-45 Бренд Divinare Габариты светильника Диаметр 23 см Высота 150 см Вес с упаковкой 14.404 кг '
          'Ширина коробки 38.6 см Длина коробки 37.6 см Высота коробки 66.2 см</p></body></html>')


def test_artikuly_i_adresa_novyh_brendov():
    assert R.artikul_arte('Светильник напольный ARTE LAMP A5068PN-2BK') == 'a5068pn-2bk' and R.artikul_arte('Торшер Arte Lamp a2589pn-1ss') == 'a2589pn-1ss' and R.artikul_arte('Торшер Arte Lamp Вена') == ''
    assert R.artikul_divinare(NAZ_D) == '1243/06 pn-45' and R.artikul_divinare('Divinare 2622/06  PN-8') == '2622/06 pn-8' and R.artikul_divinare('Торшер Divinare') == ''
    assert R.artikul_divinare('Divinare 31243/06 pn-45') == ''                  # число длиннее — другой код
    assert R.slug_divinare('1243/06 pn-45') == '124306-pn-45'
    assert R.ISTOCHNIKI['divinare']['adres']('1243/06 pn-45') == URL_D
    R._KARTA_ARTE.clear()
    R._KARTA_ARTE['a5822pn-1ss'] = URL_A
    assert R.ISTOCHNIKI['arte lamp']['adres']('a5822pn-1ss') == URL_A and R.ISTOCHNIKI['arte lamp']['adres']('a0000pn-1ss') == ''      # нет в карте сайта — адреса нет
    R._KARTA_ARTE.clear()


def test_karta_artelamp_tolko_torshery_odin_zapros_i_bolshoj_predel(monkeypatch):
    zapros = []
    karta = ('<urlset><url><loc>https://arte-lamp.ru/torshery/dlya-chteniya/A5822PN-1SS/</loc></url><url><loc>https://arte-lamp.ru/lyustry/potolochnye/A1111PL-1BK/</loc></url>'
             '<url><loc>https://arte-lamp.ru/torshery/</loc></url></urlset>')
    monkeypatch.setattr(R, '_fetch', lambda u, predel=900000: (zapros.append((u, predel)), (u, karta))[1])
    R._KARTA_ARTE.clear()
    try:
        assert R.karta_artelamp()['a5822pn-1ss'] == URL_A and 'a1111pl-1bk' not in R.karta_artelamp()      # люстры в карту торшеров не попадают
        assert len(zapros) == 1 and zapros[0][1] >= 3000000                                                  # карта читается один раз и целиком (в ней десятки тысяч строк)
    finally:
        R._KARTA_ARTE.clear()


def test_stroka_bez_zapyatoj_ne_beret_slovo_za_edinicej():
    assert R.razmery_stranicy('Высота 100 смотри Диаметр 20 см', 'bez') == {'Диаметр': (20.0, 'Диаметр 20 см')}       # «см» внутри слова — не единица
    assert R.razmery_stranicy('Высота 1700 мм', 'bez')['Высота'][0] == 170.0


def test_kogda_zapisi_den_zapuska():
    assert R.KOGDA == __import__('datetime').date.today().isoformat()


def test_arte_lamp_blok_i_razmery_bez_zapyatoj():
    t = R.tekst_stranicy(HTML_A)
    b = R.blok_arte(t, 'a5822pn-1ss')
    assert b.startswith('Размеры и вес') and 'Диаметр 300 мм' in b and 'Длина коробки' not in b and '33 см' not in b
    assert R.blok_arte(t, 'a0000pn-1ss') == ''                                    # артикула нет на странице
    assert R.blok_arte(R.tekst_stranicy('<p>Размеры и вес подробнее</p> Артикул a5822pn-1ss'), 'a5822pn-1ss') == ''      # за заголовком нет строки оси
    r = R.razmery_stranicy(b, 'bez')
    assert r['Высота'][0] == 170.0 and r['Диаметр'][0] == 30.0 and r['Высота'][1] == 'Высота 1700 мм'
    assert 'Длина' not in r                                                       # «Длина коробки …» — упаковка, не размер


def test_divinare_blok_sm_i_upakovka_ne_chitaetsya():
    b = R.blok_divinare(R.tekst_stranicy(HTML_D), '1243/06 pn-45')
    assert b.startswith('Габариты светильника') and 'Вес' not in b and 'коробки' not in b
    assert R.blok_divinare(R.tekst_stranicy(HTML_D), '9999/99 pn-1') == ''        # артикула этого товара на странице нет — блок чужой
    r = R.razmery_stranicy(b, 'bez')
    assert r['Высота'][0] == 150.0 and r['Диаметр'][0] == 23.0                    # см берутся как есть, без ÷10


def test_reshenie_arte_i_divinare():
    tro, prichina, o = R.reshenie(NAZ_A, 'торшер', 'prior:3', URL_A, HTML_A)
    assert tro == (30.0, 30.0, 170.0) and 'Высота 1700 мм' in o and 'Диаметр 300 мм' in o
    tro, prichina, o = R.reshenie(NAZ_D, 'торшер', 'prior:3', URL_D, HTML_D)
    assert tro == (23.0, 23.0, 150.0) and 'Диаметр 23 см' in o
    assert R.reshenie(NAZ_D, 'торшер', 'prior:3', URL_D.replace('124306-pn-45', '124317-pn-45'), HTML_D)[0] is None      # путь не артикула этого товара (слаг Divinare)
    assert R.reshenie(NAZ_D, 'торшер', 'prior:3', '', '')[0] is None                                                      # 404 — страницы нет
    dl = HTML_A.replace('Диаметр 300 мм Длина коробки', 'Диаметр 300 мм Длина 1000 мм Длина коробки')
    assert R.reshenie(NAZ_A, 'торшер', 'prior:3', URL_A, dl)[1].startswith('неоднозначно')                                # диаметр вместе с длиной — отказ
    d2 = HTML_A.replace('Диаметр 300 мм Длина коробки', 'Длина 1000 мм Ширина 300 мм Длина коробки')
    assert R.reshenie(NAZ_A, 'торшер', 'prior:3', URL_A, d2)[0] == (100.0, 30.0, 170.0)                                   # две горизонтали: max — ширина, min — глубина


def test_reshenie_zapisyvaet_i_osnovanie_so_strokami():
    tro, prichina, o = R.reshenie(NAZ, 'торшер', 'prior:3', URL, HTML)
    assert tro == (42.0, 42.0, 164.0) and prichina == 'явный'
    assert 'Высота, мм 1 640 мм' in o and 'Диаметр, мм 420 мм' in o and 'мм÷10' in o


@pytest.mark.parametrize('naz,rol,ds,url,razmetka,chast', [
    (NAZ, 'комод', 'prior:3', URL, HTML, 'не подключена'),                                # роль не подключена
    (NAZ, 'торшер', 'scrape', URL, HTML, 'уже настоящие'),                              # настоящие размеры не трогаем
    ('Торшер Vitaluce V2957-0/1P 1Xe27 40 Вт', 'торшер', 'prior:3', URL, HTML, 'нет источника'),  # бренда нет в списке (у Vitaluce на карточках размеров нет, у De Markt сайт не открывается; страниц с карточками нет)
    ('Торшер Citilux Вена', 'торшер', 'prior:3', URL, HTML, 'нет артикула'),
    (NAZ, 'торшер', 'prior:3', 'https://citilux.ru/catalog/', HTML, 'не этого товара'),
    (NAZ, 'торшер', 'prior:3', URL, HTML.replace('Высота, мм 1&nbsp;640 мм', ''), 'нет высоты'),
    (NAZ, 'торшер', 'prior:3', URL, HTML.replace('Артикул: CL402933', 'Код: CL402933'), 'нет блока'),            # границы своего блока не нашли — чужие числа не берём
    (NAZ, 'торшер', 'prior:3', URL, HTML.replace('1&nbsp;640 мм', '16 мм'), 'вне правдоподобия'),   # торшер 1,6 см — не торшер
])
def test_reshenie_otkazy(naz, rol, ds, url, razmetka, chast):
    tro, prichina, o = R.reshenie(naz, rol, ds, url, razmetka)
    assert tro is None and chast in prichina and o == ''


# ---------- main(): запись только в копию и только с --zapisat ----------

class _Baza:
    def __init__(self, monkeypatch, rol='торшер', ds='prior:3'):
        self.sql, self.pisali, self.fetch = [], [], []
        stroka = '\t'.join(['99272_1', ds, rol, NAZ, '42', '42', '164'])

        def psql(sql, tuples=True):
            self.sql.append(sql)
            return stroka if 'from products where shop_mid' in sql else ''

        def dopisat(nov, adresa, osnovaniya, kto, tab=K.TABLICA, kogda=R.KOGDA, istochnik=None):
            self.pisali.append(dict(nov=nov, adresa=adresa, osnovaniya=osnovaniya, kto=kto, tab=tab, istochnik=istochnik))
            return len(nov)

        def fetch(url):
            self.fetch.append(url)
            return URL, HTML
        monkeypatch.setattr(K, 'psql', psql)
        monkeypatch.setattr(K, 'dopisat', dopisat)
        monkeypatch.setattr(R, '_fetch', fetch)


def _zapusk(tmp_path, *args):
    f = tmp_path / 'msid.json'
    f.write_text(json.dumps(['99272_1']), encoding='utf-8')
    return R.main([str(f), str(tmp_path), *args])


def test_main_bez_zapisat_nichego_ne_pishet(tmp_path, monkeypatch):
    b = _Baza(monkeypatch)
    assert _zapusk(tmp_path) == 0
    assert b.pisali == [] and b.fetch == ['https://citilux.ru/store/cl402933/']
    tsv = (tmp_path / 'izgotovitel-resheniya.tsv').read_text(encoding='utf-8')
    assert '42×42×164\tprior:3\t42×42×164\tявный' in tsv and 'Диаметр, мм 420 мм' in tsv
    assert 'сухой прогон' in (tmp_path / 'izgotovitel-itogi.txt').read_text(encoding='utf-8')


def test_main_s_zapisat_tolko_v_kopiyu_so_ssylkoj(tmp_path, monkeypatch):
    b = _Baza(monkeypatch)
    _zapusk(tmp_path, '--zapisat')
    assert len(b.pisali) == 1
    p = b.pisali[0]
    assert p['tab'] == 'products_kopiya_1223' and p['nov'] == {'99272_1': (42.0, 42.0, 164.0)} and p['kto'] == R.KTO
    assert p['istochnik'] == 'izgotovitel'                                  # Z142: метка источника уходит в запись
    assert p['adresa'] == {'99272_1': URL}                                  # ссылка на страницу производителя уйдёт в dims_evidence.url
    assert 'Высота, мм 1 640 мм' in p['osnovaniya']['99272_1']
    ev = K.evidence(42.0, 42.0, 164.0, p['adresa']['99272_1'], R.KOGDA, p['osnovaniya']['99272_1'])
    assert ev['h']['url'] == URL and 'мм÷10' in ev['h']['basis'] and ev['h']['unit'] == 'cm' and ev['h']['raw'] == 164.0


@pytest.mark.parametrize('tab', ['products', 'public.products', 'catalog_ready'])
def test_main_otkazyvaet_zhivuyu_products(tmp_path, monkeypatch, tab):
    b = _Baza(monkeypatch)
    with pytest.raises(SystemExit, match='только в копию'):
        _zapusk(tmp_path, '--tablica', tab, '--zapisat')
    assert b.sql == [] and b.pisali == [] and b.fetch == []


def test_main_ne_pishet_nastoyashchie_chuzhuyu_rol_i_ne_hodit_v_set(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, ds='scrape')
    _zapusk(tmp_path, '--zapisat')
    assert b.pisali == [] and b.fetch == []                                 # настоящие размеры: ни записи, ни запроса к сайту
    b = _Baza(monkeypatch, rol='комод')
    _zapusk(tmp_path, '--zapisat')
    assert b.pisali == [] and b.fetch == []


def test_main_chuzhaya_stranica_ne_pishet(tmp_path, monkeypatch):
    b = _Baza(monkeypatch)
    monkeypatch.setattr(R, '_fetch', lambda url: ('https://citilux.ru/catalog/', HTML))
    _zapusk(tmp_path, '--zapisat')
    assert b.pisali == []
    assert 'не этого товара' in (tmp_path / 'izgotovitel-resheniya.tsv').read_text(encoding='utf-8')


# ---- Z142: «автоматом» и другие типы ----

def test_evidence_istochnik_tolko_po_slovu_i_ne_lomaet_prochee():
    bez = K.evidence(42.0, 42.0, 164.0, URL, '2026-12-26', 'основание')
    assert all('istochnik' not in o for o in bez.values())                  # остальные шаги копии метку не получают
    s = K.evidence(42.0, 42.0, 164.0, URL, '2026-12-26', 'основание', R.METKA)
    assert R.METKA == 'izgotovitel' and set(s) == {'w', 'd', 'h'} and all(o['istochnik'] == 'izgotovitel' and o['source'] == 'page' and o['url'] == URL for o in s.values())
    sql = ' '.join(K.sql_zapisi({'99272_1': (42.0, 42.0, 164.0)}, {'99272_1': URL}, 'products_kopiya_1223', '2026-12-26', None, 'Z142', R.METKA))
    assert '"istochnik": "izgotovitel"' in sql and 'bylo is null' in sql


def test_kandidaty_tolko_podklyuchennye_brendy_i_roli():
    v = '\n'.join(['a_1\tТоршер Citilux CL402933 Вена\tторшер', 'a_2\tСветильник Maytoni MOD123\tторшер', 'a_3\tТоршер Citilux CL402933 Вена\tкомод'])
    assert R.kandidaty(v) == ['a_1']                                       # чужой бренд и чужая роль по сети не гоняются


def test_sql_kandidatov_ne_beret_nastoyashchie_i_vne_nalichiya():
    s = R.sql_kandidatov('products_kopiya_1223')
    assert 'from products_kopiya_1223' in s and 'in_stock' in s and "'торшер'" in s and 'scrape|manual' in s


def test_main_sam_nahodit_kandidatov_sam_i_pishet_s_metkoj(tmp_path, monkeypatch):
    b = _Baza(monkeypatch)
    prezhnij = K.psql

    def psql(sql, tuples=True):
        return '99272_1\t' + NAZ + '\tторшер' if 'in_stock' in sql else prezhnij(sql, tuples)
    monkeypatch.setattr(K, 'psql', psql)
    assert R.main(['--sam', str(tmp_path), '--zapisat']) == 0
    assert len(b.pisali) == 1 and b.pisali[0]['istochnik'] == 'izgotovitel' and b.pisali[0]['tab'] == 'products_kopiya_1223'


def test_main_sam_tozhe_ne_pishet_v_zhivuyu(tmp_path, monkeypatch):
    b = _Baza(monkeypatch)
    with pytest.raises(SystemExit, match='только в копию'):
        R.main(['--sam', str(tmp_path), '--tablica', 'products', '--zapisat'])
    assert b.sql == [] and b.pisali == []


def test_novyj_tip_odna_zapis_v_reestre(monkeypatch):
    """Кресло (пример): без записи в TIPY — отказ; с записью и `tipy` у бренда — тот же шаг, та же проверка страницы."""
    nazv = 'Кресло Citilux CL402933 Вена'
    assert R.reshenie(nazv, 'кресло', 'prior:3', URL, HTML)[0] is None
    monkeypatch.setitem(R.TIPY, 'кресло', lambda r: ((r['Диаметр'][0], r['Диаметр'][0] + 1, r['Высота'][0]), 'явный'))    # сборка осей именно этого типа (не как у торшера)
    assert R.reshenie(nazv, 'кресло', 'prior:3', URL, HTML)[1].startswith('бренд Citilux не подключён')      # роль подключена, но бренд её не обслуживает
    monkeypatch.setitem(R.ISTOCHNIKI['citilux'], 'tipy', ('торшер', 'кресло'))
    tro, prichina, osn = R.reshenie(nazv, 'кресло', 'prior:3', URL, HTML)
    assert tro == (42.0, 43.0, 164.0) and prichina == 'явный' and 'Высота, мм 1 640 мм' in osn
    assert R.reshenie(nazv, 'кресло', 'scrape', URL, HTML)[0] is None       # настоящий размер не трогаем у любого типа
    assert R.reshenie(nazv, 'кресло', 'prior:3', URL, HTML.replace('Артикул: CL402933', ''))[0] is None   # проверка своей страницы та же
