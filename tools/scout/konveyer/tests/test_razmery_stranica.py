"""Страница магазина — последний источник размера (TG 5667, З5): разбор «Габариты (ШхГхВ)», divan.ru «Размеры: Длина… Ширина…», 404 = «ждёт размера», сбой сети ≠ «нет размера»,
подставных значений нет. Без сети и БД: страницы — строки (куски настоящих страниц 13.12)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))
from tools.scout.konveyer import razmery_istochniki as RI  # noqa: E402
from tools.scout.konveyer import razmery_stranica as RS  # noqa: E402
from tools.scout.konveyer import vhod_mcp as V

GDESLON = 'https://xf.gdeslon.ru/cm/d96529b09e/?mid=114082&goto=https%3A%2F%2FDIVANBOSS.RU%3A443%2Fstenki%2Fgostinaya-boss-standart-1%2F%21kashemir%2F&erid=2Sx'
STENKA = '<html><script>var a=1</script><body>Размер 180х200 <div>Габариты (ШхГхВ)</div> 143x40x45 см Материалы ЛДСП 16 мм</body></html>'
KROVAT = ('<body>Габаритные Дополнительные Спальное место: Ширина 200 см х Длина 200 см х Высота 33 см Размеры: Длина 217 см х Ширина 221 см '
          'Высота изголовья: 95 см Материал корпуса: ДВП</body>')
KROVAT_VARIANTY = '<body>Размеры: Длина 217 см х Ширина 221 см Высота изголовья: 95 см 110 см 130 см Материал</body>'


def _db(tablicy: dict):
    def db(sql):
        for t, rows in tablicy.items():
            if f'from {t} ' in sql:
                return rows
        return []
    return db


def test_adres_iz_partnerskoj_ssylki():
    assert RS.adres_stranicy(GDESLON) == 'https://divanboss.ru/stenki/gostinaya-boss-standart-1/!kashemir/'     # goto, хост в нижнем регистре, порт 443 убран
    assert RS.adres_stranicy('https://www.divan.ru/product/abc') == 'https://www.divan.ru/product/abc'
    assert RS.adres_stranicy('') == '' and RS.adres_stranicy('ftp://x/y') == '' and RS.adres_stranicy('не ссылка') == ''


def test_gabarity_shgv_po_bukvam():
    assert RS.razmery_iz_teksta(RS.tekst_stranicy(STENKA)) == {'sh': 143.0, 'g': 40.0, 'v': 45.0}
    assert RS.razmery_iz_teksta('Габариты (ШхВхГ) 100×50×30 см') == {'sh': 100.0, 'v': 50.0, 'g': 30.0}          # порядок осей — по подписи, не по привычке
    assert RS.razmery_iz_teksta('Габариты (ДхШхВ) 100x50x30 см') == {}                                      # подпись не ШГВ — не угадываем
    assert RS.razmery_iz_teksta('Габариты (ШхГхВ) 143,5x40x45 см') == {'sh': 143.5, 'g': 40.0, 'v': 45.0}
    assert RS.razmery_iz_teksta('нет цифр') == {}


def test_divan_krovat_dlina_shirina_vysota_izgolovya():
    assert RS.razmery_iz_teksta(RS.tekst_stranicy(KROVAT), True) == {'g': 217.0, 'sh': 221.0, 'v': 95.0}        # «Ширина 200 / Длина 200» спального места не путаем с «Размеры»
    assert RS.razmery_iz_teksta(KROVAT_VARIANTY, True) == {'g': 217.0, 'sh': 221.0}                            # «95 110 130» — варианты, высоты нет


def test_divan_ne_krovat_dlina_eto_shirina():
    """Стол «Трикси 215x55»: на странице «Длина 215 х Ширина 55», в каталоге ширина 215, глубина 55."""
    stol = '<body>Размеры: Длина 215 см х Ширина 55 см х Высота 76 см</body>'
    assert RS.razmery_iz_teksta(RS.tekst_stranicy(stol)) == {'sh': 215.0, 'g': 55.0, 'v': 76.0}


@pytest.mark.parametrize('tekst,v', [
    ('Размеры: Длина 203 см х Ширина 173 см х Высота 85 см Высота изголовья: 95 см', 85.0),          # высота строки «Размеры» главнее изголовья
    ('Спальное место: Ширина 200 см х Длина 200 см х Высота 33 см Размеры: Длина 217 см х Ширина 221 см', None),   # высота спального места — не товара
    ('Размеры: Длина 60 см х Ширина 40 см х Высота 76 см 90 см', None),                              # список вариантов — не берём
    ('Размеры: Длина 60 см х Ширина 40 см Высота ножек 12 см', None),
])
def test_divan_vysota_iz_stroki_razmery(tekst, v):
    assert RS.razmery_iz_teksta(tekst).get('v') == v


@pytest.mark.parametrize('priznaki,eto', [
    (('кровать',), True), (('кровать детская', ''), True), (('Кровать модульная divan.ru Кальви 200',), True), (('Односпальная кровать Велди',), True),
    (('Двуспальная кровать с выдвижными ящиками',), True), (('Подростковая кровать Трикси',), True), (('Кровать-чердак Леон',), True),
    (('Матрас Орматек Flex',), True), (('Наматрасник Dry',), True), (('Топпер Soft',), True), (('основание', 'Основание Lux'), True), (('Основание для кровати',), True),
    (('https://www.divan.ru/product/krovat-modulnaya-kalvi',), True), (('https://www.divan.ru/product/detskaya-krovat-immi-90',), True),
    (('Диван-кровать Мини',), False), (('Диван кровать Мини',), False), (('Кресло-кровать Рейн',), False), (('Кровать-диван Нильс',), False),
    (('тумба прикроватная', 'Тумба прикроватная Трикси'), False), (('Ящик под кровать',), False), (('Покрывало на кровать',), False), (('Полка над кроватью',), False),
    (('Стол на основании металл',), False), (('https://www.divan.ru/product/divan-krovat-mini',), False), ((None,), False), (('',), False),
    # известная роль решает одна; нет роли — название
    (('тумба', 'Кровать + тумба Лео'), False), (('стол', 'Кровать-чердак со столом'), False), (('', 'Кровать Лео'), True), ((None, 'Двуспальная кровать Лео'), True),
    # лицом как диван: спинка вдоль длинной стороны
    (('кровать', 'Кровать выдвижная детская divan.ru Велди 90'), False), (('кровать', 'Выдвижная кровать Рио'), False), (('кровать', 'Кровать-тахта Lancaster 1'), False),
    (('кровать', 'Кровать-софа Porto (левая)'), False), (('Кушетка Марсель',), False), (('кровать', 'https://www.divan.ru/product/krovat-vydvizhnaya-veldi-90'), False),
])
def test_chto_takoe_krovat(priznaki, eto):
    assert RI.krovat(*priznaki) is eto


def test_veldi_dlina_ostayotsya_shirinoj_a_obychnaya_krovat_net():
    """«Велди» 213×107: спинка вдоль длинной стороны, модель стоит лицом как диван. «Имми» 212×105 — обычная: изголовье 105."""
    tekst = 'Размеры: Длина 213 см х Ширина 107 см х Высота 87 см'
    for nazvanie, sh, g in (('Кровать выдвижная детская divan.ru Велди 90', 213.0, 107.0), ('Детская кровать divan.ru Имми 90', 107.0, 213.0)):
        r = RS.prochitat('https://www.divan.ru/product/x', lambda u: tekst, ('кровать', nazvanie))
        assert (r['razmery']['sh'], r['razmery']['g']) == (sh, g), nazvanie
        ch = [{'name': 'Длина, см', 'value': '213'}, {'name': 'Ширина, см', 'value': '107'}]
        assert (V.razmery_iz_mcp(ch, nazvanie)['sh'], V.razmery_iz_mcp(ch, nazvanie)['g']) == (sh, g), nazvanie


def test_mcp_i_stranica_chitayut_dlinu_odinakovo():
    ch = [{'name': 'Длина, см', 'value': '217'}, {'name': 'Ширина, см', 'value': '221'}]
    for nazvanie, ozhidaem in (('Кровать Кальви', {'sh': 221.0, 'g': 217.0}), ('Стол Трикси', {'sh': 217.0, 'g': 221.0})):
        mcp = V.razmery_iz_mcp(ch, nazvanie)
        stranica = RS.razmery_iz_teksta('Размеры: Длина 217 см х Ширина 221 см', RI.krovat('', nazvanie))
        assert {o: mcp[o] for o in ozhidaem} == stranica == ozhidaem


def test_prochitat_krovat_po_adresu_bez_nazvaniya():
    r = RS.prochitat('https://www.divan.ru/product/krovat-modulnaya-kalvi-200', lambda u: KROVAT)
    assert r['razmery'] == {'g': 217.0, 'sh': 221.0, 'v': 95.0}


def test_prochitat_statusy():
    assert RS.prochitat(GDESLON, lambda u: STENKA)['status'] == 'est'
    assert RS.prochitat(GDESLON, lambda u: None)['status'] == 'net_stranicy'                                    # 404 — товар снят
    assert RS.prochitat(GDESLON, lambda u: '<body>без цифр</body>')['status'] == 'net_cifr'
    assert RS.prochitat('', lambda u: STENKA)['status'] == 'net_adresa'
    seen = []
    RS.prochitat(GDESLON, lambda u: seen.append(u) or STENKA)
    assert seen == ['https://divanboss.ru/stenki/gostinaya-boss-standart-1/!kashemir/']                         # читаем страницу магазина, а не партнёрский редирект


def test_dopolnit_dobavlyaet_tolko_nedostayushchee_i_chain_dobirayet():
    dop = {'razmery': {'1:1': {'sh': 143, 'v': 45}, '1:2': {'sh': 100, 'g': 40, 'v': 80}, '1:3': {'sh': 23, 'v': 220}, '1:4': {'sh': 221, 'g': 217}}}
    adresa = {'1:1': GDESLON, '1:2': GDESLON, '1:3': 'https://shop.example/stellazh/', '1:4': 'https://www.divan.ru/product/krovat'}
    stranicy = {GDESLON: STENKA, 'https://shop.example/stellazh/': None, 'https://www.divan.ru/product/krovat': KROVAT, 'https://divanboss.ru/stenki/gostinaya-boss-standart-1/!kashemir/': STENKA}
    itog = RS.dopolnit(dop, list(dop['razmery']), {}, fetch=lambda u: stranicy.get(u), adresa=adresa, say=lambda *a: None)
    assert '1:2' not in itog['nashli'] and '1:2' not in dop['razmery_stranicy']                                  # три меры уже есть — страницу не читаем
    assert itog['nashli']['1:1'] == {'sh': 143.0, 'g': 40.0, 'v': 45.0} and itog['net_stranicy'] == ['1:3']      # снятый товар — «ждёт размера», ничего не подставлено
    assert dop['razmery_stranicy']['1:1']['istochnik'].startswith('страница магазина https://divanboss.ru/')
    assert RI.dobrat(dop['razmery']['1:1'], '1:1', dop) == {'sh': 143, 'v': 45, 'g': 40.0, 'istochnik': {'g': dop['razmery_stranicy']['1:1']['istochnik']}}   # чужие меры не тронуты, у новой — адрес
    z = RI.dobrat(dop['razmery']['1:3'], '1:3', dop)
    assert z == {'sh': 23, 'v': 220}                                                                              # глубина осталась пустой: подставных нет
    z4 = RI.dobrat(dop['razmery']['1:4'], '1:4', dop)
    assert (z4['sh'], z4['g'], z4['v']) == (221, 217, 95.0)                                                       # кровать: высоту дала страница


def test_set_ne_prochitali_ne_ravno_net_razmera():
    def padaet(u):
        raise OSError('timeout')
    dop = {'razmery': {'1:1': {'sh': 143, 'v': 45}}}
    itog = RS.dopolnit(dop, ['1:1'], {}, fetch=padaet, adresa={'1:1': GDESLON}, say=lambda *a: None)
    assert itog['ne_prochitali'] == {'1:1': 'timeout'} and itog['net_stranicy'] == [] and not dop.get('razmery_stranicy')


def test_gotovaya_zapis_ne_perechityvayetsya_i_adresa_iz_bazy():
    dop = {'razmery': {'1:1': {'sh': 143, 'v': 45}}, 'razmery_stranicy': {'1:1': {'g': 40.0, 'istochnik': 'чертёж'}}}
    assert RS.nuzhny(['1:1'], dop) == []
    assert RS.adresa_tovarov(['1:1', 'левое'], _db({'room_catalog': [('1:1', 'https://a/')], 'products': [('1:1', 'https://b/'), ('1:2', 'https://c/')]})) == {'1:1': 'https://a/', '1:2': 'https://c/'}
    with pytest.raises(RuntimeError):
        RS.adresa_tovarov(['1:1'], lambda sql: (_ for _ in ()).throw(RuntimeError('база')))                        # база не ответила — падаем, а не теряем адрес молча


# Строки «Размеры:» с высотой в других порядках подписей — настоящие строки страниц divan.ru (16.12, T-20261216-razmer-vysota; A18(1) из hvosty.md)
@pytest.mark.parametrize('tekst,krovat,ozhid', [
    # зеркала: «Длина х Высота х Глубина» (112923:11327072606844882426, 112923:12504151862916647424)
    ('Размеры: Длина 80 см х Высота 80 см х Глубина 2.5 см Толщина рамы: 2 см Материал рамы: Металл Тип упаковки: В ', False, {'sh': 80.0, 'v': 80.0, 'g': 2.5}),
    ('Размеры: Длина 80 см х Высота 170 см х Глубина 4.5 см Толщина рамы: 4 см Материал рамы: Дерево', False, {'sh': 80.0, 'v': 170.0, 'g': 4.5}),
    # стул: «Ширина х Высота х Глубина»; «Высота сиденья» — не высота товара (112923:13076941648210127484)
    ('Размеры: Ширина 60 см х Высота 80 см х Глубина 60 см Высота сиденья: 42 см Материал спинки: Ткань', False, {'sh': 60.0, 'v': 80.0, 'g': 60.0}),
    # стул без глубины: что написано, то и берём; глубину не выводим (112923:4931844241000074255)
    ('Размеры: Ширина 60 см х Высота 82 см Высота сиденья: 46 см Материал спинки: Ткань', False, {'sh': 60.0, 'v': 82.0}),
    # прежняя форма не сломалась
    ('Размеры: Длина 143 см х Ширина 40 см х Высота 60 см', False, {'sh': 143.0, 'g': 40.0, 'v': 60.0}),
    ('Размеры: Длина 230 см х Ширина 118 см х Высота 98 см Спальное место: Длина 200 см х Ширина 90 см х Высота 35 см', True, {'g': 230.0, 'sh': 118.0, 'v': 98.0}),
])
def test_razmery_vysota_v_lyubom_poryadke_podpisej(tekst, krovat, ozhid):
    assert RS.razmery_iz_teksta(tekst, krovat) == ozhid


@pytest.mark.parametrize('tekst,krovat', [
    ('Размеры (ДхШхВ) , см 290 x 242 x 83 Купить –35% 218 750 руб. 334 950 руб. –35% 218 750 руб.', False),   # чужой блок страницы: одна и та же строка у дивана, комода и лампы
    ('Размеры ( 3 ) 180 х 120 см 180 х 120 230 х 160 300 х 200 Доставка и сборка', False),                  # список вариантов
    ('Размеры: Ширина 60 см х Ширина 80 см х Высота 70 см', False),                                         # подпись дважды
    ('Размеры: Длина 80 см х Ширина 40 см х Глубина 30 см', False),                                         # три горизонтали — какая что, не угадываем
    ('Размеры: Длина 200 см х Высота 33 см х Глубина 90 см', True),                                         # кровать: «Длина» и «Глубина» — одна ось
    ('Размеры: Ширина 60 см х Высота 80 см 90 см', False),                                                  # «80 см 90 см» — варианты; одна мера не строка размеров
    ('Размеры: Высота 60 см', False),
    ('Размеры: Длина ? см х Высота много см х Глубина 10', False),                                          # мусор вместо цифр
    ('', False),
])
def test_razmery_vysota_musor_otkaz(tekst, krovat):
    assert RS.razmery_iz_teksta(tekst, krovat) == {}


def test_razmery_kover_vysota_vorsa_ne_vysota():
    """Ковёр: «Высота ворса: 0.3 см» — не высота товара; высоты в строке «Размеры» нет — ключа нет."""
    assert RS.razmery_iz_teksta('Размеры: Длина 230 см х Ширина 160 см Вид: С ворсом Высота ворса: 0.3 см Материал: Полиэстер') == {'sh': 230.0, 'g': 160.0}


# fetch_http и редиректы (16.12, T-20261216-ormatek-307): ormatek.com отвечал 307 на тот же адрес с Set-Cookie; без куки разбор сдавался «HTTP 307»
class _Sajt:
    """Местный сервер: что отвечает по пути — в таблице; считает заходы."""

    def __init__(self, otvety):
        import http.server
        import threading
        self.zahody = []
        zahody, tablica = self.zahody, otvety

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                zahody.append((self.path, self.headers.get('Cookie')))
                kod, zagolovki, telo = tablica[self.path.split('?')[0]](self.headers, self.server.server_port)
                self.send_response(kod)
                for k, v in zagolovki:
                    self.send_header(k, v)
                self.send_header('Content-Length', str(len(telo)))
                self.end_headers()
                self.wfile.write(telo)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = f'http://127.0.0.1:{self.srv.server_port}'
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


def _s_kukoj(zagolovki, port):
    """Как ormatek.com: без куки — 307 на тот же адрес и Set-Cookie; с кукой — страница."""
    if 'ipp_uid=1' in (zagolovki.get('Cookie') or ''):
        return 200, [('Content-Type', 'text/html')], 'Габариты (ШхГхВ) 122x46x45 см'.encode()
    return 307, [('Location', f'http://127.0.0.1:{port}/tovar'), ('Set-Cookie', 'ipp_uid=1; Path=/')], b''


def test_fetch_307_na_tot_zhe_adres_s_kukoj_otdaet_stranicu():
    with _Sajt({'/tovar': _s_kukoj}) as s:
        t = RS.fetch_http(s.url + '/tovar')
        assert RS.razmery_iz_teksta(t) == {'sh': 122.0, 'g': 46.0, 'v': 45.0}
        assert [p for p, _ in s.zahody] == ['/tovar', '/tovar'] and s.zahody[0][1] is None and 'ipp_uid=1' in s.zahody[1][1]


def test_fetch_krug_bez_kuki_sdaetsya_oshibkoj_a_ne_krutitsya():
    krug = lambda z, port: (307, [('Location', f'http://127.0.0.1:{port}/krug')], b'')
    with _Sajt({'/krug': krug}) as s:
        with pytest.raises(OSError, match='редирект не закончился'):
            RS.fetch_http(s.url + '/krug')
        assert len(s.zahody) <= RS.MAX_PEREHODOV + 2


def test_fetch_cepochka_dlinnee_predela_otkaz():
    def zveno(i):
        return lambda z, port: (302, [('Location', f'http://127.0.0.1:{port}/z{i + 1}')], b'')
    with _Sajt({f'/z{i}': zveno(i) for i in range(0, 12)}) as s:
        with pytest.raises(OSError, match='редирект не закончился'):
            RS.fetch_http(s.url + '/z0')
        assert len(s.zahody) == RS.MAX_PEREHODOV + 1                                       # первый заход + разрешённые переходы, дальше не идём


def test_fetch_na_chuzhoj_sajt_ne_idet():
    na_chuzhoj = lambda z, port: (307, [('Location', f'http://localhost:{port}/tam')], b'')   # «localhost» — не тот сайт, что «127.0.0.1»
    with _Sajt({'/tut': na_chuzhoj, '/tam': lambda z, p: (200, [], b'chuzhoj')}) as s:
        with pytest.raises(OSError, match='редирект не закончился.*другой сайт'):
            RS.fetch_http(s.url + '/tut')
        assert [p for p, _ in s.zahody] == ['/tut']


def test_fetch_404_eto_net_stranicy_i_sajt_www_tot_zhe():
    with _Sajt({'/net': lambda z, p: (404, [], b'')}) as s:
        assert RS.fetch_http(s.url + '/net') is None
    assert RS._sajt('https://www.ormatek.com/x') == RS._sajt('https://ormatek.com/y') != RS._sajt('https://ormatek.ru/x')


def test_fetch_stranica_proverki_na_bota_eto_ne_prochitali_a_ne_net_cifr():
    """ormatek.com после куки отдаёт заглушку «..» с капчей (14 КБ, ни цифр, ни товара): не «размера нет», а «не прочитали»."""
    zaglushka = '<html><head><title>..</title></head><body class="state-loading"><script>var captchaImageExpireSeconds = "" * 1;</script></body></html>'.encode()
    with _Sajt({'/k': lambda z, p: (200, [('Content-Type', 'text/html')], zaglushka)}) as s:
        with pytest.raises(OSError, match='проверку на бота'):
            RS.fetch_http(s.url + '/k')
        r = RS.dopolnit({'razmery': {}, 'kartochki': {'9:1': {'name': 'Банкетка', 'role': 'банкетка'}}}, ['9:1'], {}, fetch=RS.fetch_http, adresa={'9:1': s.url + '/k'}, say=lambda *a: None)
        assert r['ne_prochitali'].keys() == {'9:1'} and not r['net_cifr']
