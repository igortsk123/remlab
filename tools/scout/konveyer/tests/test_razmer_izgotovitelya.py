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


def test_reshenie_zapisyvaet_i_osnovanie_so_strokami():
    tro, prichina, o = R.reshenie(NAZ, 'торшер', 'prior:3', URL, HTML)
    assert tro == (42.0, 42.0, 164.0) and prichina == 'явный'
    assert 'Высота, мм 1 640 мм' in o and 'Диаметр, мм 420 мм' in o and 'мм÷10' in o


@pytest.mark.parametrize('naz,rol,ds,url,razmetka,chast', [
    (NAZ, 'комод', 'prior:3', URL, HTML, 'не торшер'),                                  # роль не торшер
    (NAZ, 'торшер', 'scrape', URL, HTML, 'уже настоящие'),                              # настоящие размеры не трогаем
    ('Торшер Arte Lamp A1039PN-1AB', 'торшер', 'prior:3', URL, HTML, 'нет источника'),  # бренда нет в списке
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

        def dopisat(nov, adresa, osnovaniya, kto, tab=K.TABLICA, kogda=R.KOGDA):
            self.pisali.append(dict(nov=nov, adresa=adresa, osnovaniya=osnovaniya, kto=kto, tab=tab))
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
