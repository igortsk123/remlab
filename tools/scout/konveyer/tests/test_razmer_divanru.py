"""Z142 (26.12, директор: «подключи тип»): размер дивана с карточки divan.ru (производитель и магазин в одном) → в копию `products`, со сверкой с каталогом (razmer_izgotovitelya.py). Без базы и сети."""
import json

import pytest

from tools.scout.konveyer import kopiya_razmerov as K
from tools.scout.konveyer import razmer_izgotovitelya as R

SLUG = 'divan-pryamoj-numo-mini-140-textile-light'
KARTA = 'https://www.divan.ru/product/' + SLUG
PARTNERKA = 'https://xf.gdeslon.ru/cm/d96529b09e/?mid=112923&goto=https%3A%2F%2Fwww.divan.ru%2Fproduct%2F' + SLUG + '&erid=2SDnjbrCqQG'
NAZ = 'Диван прямой divan.ru Нумо-Мини 140 Рогожка Кремовый'
HTML = ('<html><head><title>Диван Нумо-Мини</title><script>var Длина 999 см</script></head><body><div>Поможем выбрать Все товары серии Нумо Характеристики О модели</div>'
        '<div>Размеры: </div><div>Длина 162 см</div> х <div>Ширина 87 см</div> х <div>Высота 78 см</div>'
        '<div>Спальное место: Длина 198 см х Ширина 140 см х Высота 36 см</div><div>Посадочное место: Длина 140 см х Глубина 61 см х Высота 46 см</div>'
        '<div>В разложенном виде: Длина 162 см х Ширина 200 см</div><div>Механизм трансформации: шагающий</div></body></html>')
BYLO = (162.0, 87.0, 78.0)


def _tekst(razmetka=HTML):
    return R.tekst_stranicy(razmetka)


# ---------- адрес карточки по ссылке товара ----------

@pytest.mark.parametrize('url, ozhid', [
    (PARTNERKA, KARTA),                                                       # партнёрская ссылка → карточка (goto)
    (KARTA, KARTA),                                                           # прямая
    ('https://divan.ru/product/' + SLUG + '/', KARTA),                        # без www и со слешем
    ('https://xf.gdeslon.ru/cm/x/?goto=https%3A%2F%2Fevil.example%2Fproduct%2F' + SLUG, ''),    # чужой сайт за goto
    ('http://www.divan.ru/product/' + SLUG, ''),                              # не https
    ('https://www.divan.ru/catalog/divany/', ''),                             # не товар
    ('https://www.divan.ru/product/', ''),
    ('https://www.divan.ru/product/' + SLUG + '/extra', ''),                  # лишний путь
    ('https://www.divan.ru/product/..%2Fadmin', ''),                          # не slug
    ('https://www.divan.ru.evil.example/product/' + SLUG, ''),                # похожий хост
    ('', ''), (None, ''),
])
def test_adres_divanru(url, ozhid):
    assert R.adres_divanru(url) == ozhid


def test_artikul_divanru_slug():
    assert R.artikul_divanru(PARTNERKA) == SLUG and R.artikul_divanru('https://evil.example/') == ''


# ---------- блок «Размеры» ----------

def test_blok_tolko_stroka_razmery_a_ne_spalnoe_mesto():
    b = R.blok_divanru(_tekst(), SLUG)
    assert b.startswith('Длина 162') and 'Высота 78 см' in b and '198' not in b and '61' not in b and '200' not in b
    r = R.razmery_stranicy(b, 'divan')
    assert {k: v[0] for k, v in r.items()} == {'Длина': 162.0, 'Ширина': 87.0, 'Высота': 78.0}


def test_net_bloka_razmery_net_razmera():
    assert R.blok_divanru(_tekst('<html>Спальное место: Длина 198 см х Ширина 140 см х Высота 36 см</html>'), SLUG) == ''
    assert R.blok_divanru('Размеры: Длина 162 см', SLUG) == ''             # одной оси мало


def test_glubina_vmesto_shiriny_i_tri_osi():
    t = 'Размеры: Длина 225 см х Глубина 178 см х Высота 87 см'
    assert R.tri_osi_divan(R.razmery_stranicy(R.blok_divanru(t, ''), 'divan')) == ((225.0, 178.0, 87.0), 'явный')


def test_tri_osi_otkazy():
    assert R.tri_osi_divan({'Длина': (1, ''), 'Ширина': (1, '')})[0] is None                              # нет высоты
    assert R.tri_osi_divan({'Длина': (200, ''), 'Высота': (80, '')})[0] is None                           # нет ширины/глубины
    assert 'неоднозначно' in R.tri_osi_divan({'Длина': (200, ''), 'Ширина': (90, ''), 'Глубина': (95, ''), 'Высота': (80, '')})[1]


def test_svoya_stranica():
    assert R.svoya_divanru(KARTA, HTML, SLUG) is True
    assert R.svoya_divanru('https://www.divan.ru/catalog/divany/', HTML, SLUG) is False                 # ушла в каталог
    assert R.svoya_divanru('https://www.divan.ru/product/drugoj', HTML, SLUG) is False                    # чужой товар
    assert R.svoya_divanru(KARTA, '<html>Страница не найдена</html>', SLUG) is False                      # нет «Размеры:»
    assert R.svoya_divanru(KARTA, HTML, '') is False
    assert R.svoya_divanru('https://drugoj.example/product/' + SLUG, HTML, SLUG) is False                # переход на другой хост с тем же путём (замечание r10)


def test_granica_20_procentov_ot_bolshego():
    """Расхождение — доля от большего (r10, мутант M2): 100 против 125 ровно 20 % — не конфликт; 100 против 126 — конфликт; в обе стороны."""
    assert R.raskhozhdenie((100.0, 87.0, 78.0), (125.0, 87.0, 78.0)) == pytest.approx(0.2)
    assert R.raskhozhdenie((125.0, 87.0, 78.0), (100.0, 87.0, 78.0)) == pytest.approx(0.2)
    assert R.reshenie(NAZ, 'диван', 'param:3', KARTA, HTML.replace('Длина 162', 'Длина 125'), PARTNERKA, (100.0, 87.0, 78.0))[0] == (125.0, 87.0, 78.0)
    assert R.reshenie(NAZ, 'диван', 'param:3', KARTA, HTML.replace('Длина 162', 'Длина 126'), PARTNERKA, (100.0, 87.0, 78.0))[1].startswith('конфликт')


def test_net_dliny_prichina_a_ne_oshibka():
    """Строка без «Длина» (r10, мутант M11): отказ с причиной, не KeyError."""
    tro, prichina = R.tri_osi_divan({'Ширина': (87.0, ''), 'Высота': (78.0, '')})
    assert tro is None and 'нет длины или высоты' in prichina


# ---------- решение со сверкой ----------

def test_reshenie_sovpalo_pishem_s_osnovaniem_kartochki():
    tro, prichina, osn = R.reshenie(NAZ, 'диван', 'param:3', KARTA, HTML, PARTNERKA, BYLO)
    assert tro == (162.0, 87.0, 78.0) and prichina == 'явный' and 'карточке производителя' in osn and 'Длина 162 см' in osn


def test_reshenie_v_predele_20_procentov_pishem_chislo_kartochki():
    tro, _p, _o = R.reshenie(NAZ, 'диван', 'param:3', KARTA, HTML, PARTNERKA, (150.0, 87.0, 78.0))      # 162 против 150 = 7,4 %
    assert tro == (162.0, 87.0, 78.0)


@pytest.mark.parametrize('bylo', [(100.0, 87.0, 78.0), (162.0, 60.0, 78.0), (162.0, 87.0, 50.0), (230.0, 87.0, 78.0)])
def test_reshenie_konflikt_bolshe_20_ne_pishem(bylo):
    tro, prichina, osn = R.reshenie(NAZ, 'диван', 'param:3', KARTA, HTML, PARTNERKA, bylo)
    assert tro is None and prichina.startswith('конфликт') and osn == '' and 'расхождение' in prichina


def test_reshenie_nulevoj_katalog_sverki_net_pishem():
    assert R.reshenie(NAZ, 'диван', 'prior:3', KARTA, HTML, PARTNERKA, (0.0, 0.0, 0.0))[0] == (162.0, 87.0, 78.0)
    assert R.reshenie(NAZ, 'диван', 'prior:3', KARTA, HTML, PARTNERKA, (162.0, 0.0, 78.0))[0] == (162.0, 87.0, 78.0)    # одна ось 0 — сверки нет


def test_reshenie_otkazy():
    assert R.reshenie(NAZ, 'диван', 'scrape', KARTA, HTML, PARTNERKA, BYLO)[0] is None                    # настоящий размер не трогаем
    assert R.reshenie(NAZ, 'диван', 'param:3', KARTA, HTML, 'https://evil.example/x', BYLO)[1].startswith('нет карточки')   # нет карточки по ссылке
    assert R.reshenie(NAZ, 'диван', 'param:3', 'https://www.divan.ru/catalog/', HTML, PARTNERKA, BYLO)[1].startswith('страница не этого товара')
    assert R.reshenie(NAZ, 'диван', 'param:3', KARTA, HTML.replace('Размеры:', 'Размер'), PARTNERKA, BYLO)[0] is None
    assert R.reshenie(NAZ, 'кресло', 'param:3', KARTA, HTML, PARTNERKA, BYLO)[1].startswith('роль «кресло» не подключена')
    assert R.reshenie('Диван Другой бренд', 'диван', 'param:3', KARTA, HTML, PARTNERKA, BYLO)[1] == 'нет источника для бренда'


def test_sverka_torsherov_ne_izmenilas():
    """У торшеров (без `sverka`) размер каталога — приор/ноль и перезаписывается как прежде: `bylo` не мешает."""
    naz = 'Торшер Citilux CL402933 Вена бронза+кремовый'
    html = '<h1>CL402933</h1><p>Характеристики</p><p>Высота, мм 1640 мм</p><p>Диаметр, мм 420 мм</p><p>Артикул: CL402933</p>'
    tro, _p, _o = R.reshenie(naz, 'торшер', 'prior:3', 'https://citilux.ru/store/cl402933/', html, '', (10.0, 10.0, 10.0))
    assert tro == (42.0, 42.0, 164.0)


# ---------- кандидаты и main ----------

def test_kandidaty_divanru_tolko_diwany_s_imenem_divan_ru():
    vyvod = '\n'.join(['112923_1\t' + NAZ + '\tдиван', '112923_2\tДиван Мягкий дом Лорд\tдиван', '114082_3\tДиван divanboss.ru Лорд\tдиван', '112923_4\t' + NAZ + '\tкресло'])
    assert R.kandidaty(vyvod) == ['112923_1']                                                           # чужое имя, чужой магазин и не диван — нет; кресло divan.ru не подключено


class _Baza:
    def __init__(self, monkeypatch, bylo=('162', '87', '78'), ds='param:3', url=PARTNERKA):
        self.pisali, self.fetch = [], []
        stroka = '\t'.join(['112923_1', ds, 'диван', NAZ, *bylo, url])

        def psql(sql, tuples=True):
            return stroka if 'from products where shop_mid' in sql else ''

        def dopisat(nov, adresa, osnovaniya, kto, tab=K.TABLICA, kogda=R.KOGDA, istochnik=None):
            self.pisali.append(dict(nov=nov, adresa=adresa, osn=osnovaniya, tab=tab, istochnik=istochnik))
            return len(nov)

        def fetch(url):
            self.fetch.append(url)
            return KARTA, HTML
        monkeypatch.setattr(K, 'psql', psql)
        monkeypatch.setattr(K, 'dopisat', dopisat)
        monkeypatch.setattr(R, '_fetch', fetch)


def _zapusk(tmp_path, *args):
    f = tmp_path / 'msid.json'
    f.write_text(json.dumps(['112923_1']), encoding='utf-8')
    return R.main([str(f), str(tmp_path), *args])


def test_main_divan_pishet_v_kopiyu_so_ssylkoj_na_kartochku(tmp_path, monkeypatch):
    b = _Baza(monkeypatch)
    assert _zapusk(tmp_path, '--zapisat') == 0
    assert b.fetch == [KARTA]                                                                           # пошли на карточку, не на партнёрскую ссылку
    p = b.pisali[0]
    assert p['nov'] == {'112923_1': (162.0, 87.0, 78.0)} and p['adresa'] == {'112923_1': KARTA} and p['istochnik'] == 'izgotovitel' and p['tab'] == 'products_kopiya_1223'


def test_main_konflikt_nichego_ne_pishet_i_idet_v_otchet(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, bylo=('100', '87', '78'))
    _zapusk(tmp_path, '--zapisat')
    assert b.pisali == []
    assert 'конфликт' in (tmp_path / 'izgotovitel-resheniya.tsv').read_text(encoding='utf-8') and 'конфликт = 1' in (tmp_path / 'izgotovitel-itogi.txt').read_text(encoding='utf-8')


def test_main_sam_povtor_ne_beret_zapisannyh_i_ne_hodit_v_set(tmp_path, monkeypatch):
    b = _Baza(monkeypatch, ds='scrape')                                                                 # после записи у товара scrape: повторный запуск ничего не делает
    assert _zapusk(tmp_path, '--zapisat') == 0
    assert b.pisali == [] and b.fetch == []
