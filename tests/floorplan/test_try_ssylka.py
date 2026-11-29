"""Ссылка etagi → поля объявления (срез С2 /try, план try-skvoznoy-02): разбор СОХРАНЁННОЙ страницы без сети, узнавание обоих видов капчи, слот (≥ 5 с, отдых после капчи,
без повтора), чужая ссылка, безопасность командной строки. Сеть, ssh и сайт не зовутся: запрос подменён. Фикстуры — реальные страницы etagi из сбора
(tests/floorplan/data/etagi/*.html.gz) БЕЗ ФИО, телефона и фото риелтора."""
import gzip
import importlib.util
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
import etagi_obyavlenie as eo  # noqa: E402
import try_ssylka as ts  # noqa: E402

DATA = ROOT / 'tests' / 'floorplan' / 'data' / 'etagi'
KAZAN = DATA / 'kazan-14434035.html.gz'
STUDIO = DATA / 'krasnodar-14814862.html.gz'
CAPTCHA_EN = b'<html><head><title>Security check</title></head><body>' + b'x' * 3000 + b'</body></html>'
CAPTCHA_RU = b'<html><head><title>\xd0\x9a\xd0\xbe\xd0\xbc\xd0\xbf\xd0\xb0\xd0\xbd\xd0\xb8\xd1\x8f \xd0\xad\xd1\x82\xd0\xb0\xd0\xb6\xd0\xb8</title></head><body><h1 id="captcha-title">x</h1>' + b'y' * 40000 + b'</body></html>'
URL = 'https://kazan.etagi.com/realty/14434035/'


class Clock:
    """Часы без ожидания: sleep двигает время."""

    def __init__(self):
        self.t = 1_000_000.0
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


class Net:
    """Подмена ssh+curl: отдаёт заготовленные ответы по очереди, запоминает команды и моменты."""

    def __init__(self, clock, answers):
        self.clock, self.answers, self.calls = clock, list(answers), []

    def __call__(self, cmd, stdout=None, stderr=None, timeout=None):
        self.calls.append((self.clock.now(), cmd))
        data = self.answers.pop(0) if self.answers else b''
        self.clock.t += 0.5                                  # сам запрос длится 0,5 с
        return SimpleNamespace(returncode=0, stdout=data, stderr=b'')


def make_slot(tmp_path, answers, servers=None):
    clk = Clock()
    net = Net(clk, answers)
    slot = ts.Slot(state_dir=tmp_path / 'st', servers=servers or {'a': 'host-a', 'b': 'host-b'}, clock=clk.now, sleep=clk.sleep, runner=net, pause_min=30)
    return slot, clk, net


def page(path):
    return gzip.decompress(path.read_bytes())


# ---------- ссылка ----------
@pytest.mark.parametrize('url, expect', [
    ('https://kazan.etagi.com/realty/14434035/', ('kazan', '14434035', URL)),
    ('http://SPB.etagi.com/realty/14122474', ('spb', '14122474', 'https://spb.etagi.com/realty/14122474/')),
    ('https://ekb.etagi.com/realty/13904429/?utm_source=x#top', ('ekb', '13904429', 'https://ekb.etagi.com/realty/13904429/')),
    ('  https://kazan.etagi.com/realty/14434035/  ', ('kazan', '14434035', URL)),
])
def test_parse_url_ok(url, expect):
    assert ts.parse_url(url) == expect


@pytest.mark.parametrize('url', [
    'https://www.cian.ru/sale/flat/123456789/', 'https://www.avito.ru/kazan/kvartiry/x_1234567890', 'https://etagi.com/realty/14434035/',
    'https://kazan.etagi.com/realty/', 'https://kazan.etagi.com/zastr/jk/jk-1/', 'https://kazan.etagi.com.evil.ru/realty/14434035/', 'https://evil.ru/?u=kazan.etagi.com/realty/14434035/',
    "https://kazan.etagi.com/realty/14434035/'; rm -rf / #", 'https://kazan.etagi.com/realty/1443/', 'ftp://kazan.etagi.com/realty/14434035/', '', None,
])
def test_parse_url_foreign(url):
    assert ts.parse_url(url) is None


def test_foreign_link_no_request(tmp_path):
    slot, _, net = make_slot(tmp_path, [])
    r = ts.read_url('https://www.cian.ru/sale/flat/123456789/', slot)
    assert r['status'] == 'foreign' and r['message'] == 'эту ссылку не читаем, впишите размеры'
    assert net.calls == []


def test_command_has_only_canonical_url(tmp_path):
    """В командную строку сервера идёт ссылка, собранная из города и номера, а не строка пользователя (ни запроса, ни хвоста)."""
    slot, _, net = make_slot(tmp_path, [page(KAZAN)])
    ts.read_url('https://kazan.etagi.com/realty/14434035/?x=1#h', slot)
    cmd = net.calls[0][1]
    assert cmd[:3] == ['ssh', '-o', 'BatchMode=yes'] and cmd[-2] in ('host-a', 'host-b')
    assert cmd[-1].endswith("'https://kazan.etagi.com/realty/14434035/'")
    assert 'x=1' not in cmd[-1] and '#h' not in cmd[-1]


# ---------- разбор сохранённой страницы (без сети) ----------
def test_saved_page_fields_kazan():
    r = ts.read_html_file(KAZAN, URL)
    assert r['status'] == 'ok' and (r['city'], r['id']) == ('kazan', '14434035')
    f = r['fields']
    assert f['rooms'] == '3' and f['rooms_text'] == '3к'
    assert (f['total_area'], f['kitchen_area'], f['living_area']) == (102.0, 20.0, None)
    assert (f['floor'], f['floors']) == (7, 10)
    assert f['address'] == 'ул. Габдуллы Кариева, 5, Казань, квартира'
    assert f['rooms_areas']['гостиная'] == 23.0 and f['rooms_areas']['комната'] == 17.1 and f['rooms_areas']['гардеробная'] == 5.6
    # откуда число (TG 2357): кухня 20 — характеристики карточки, 14,4 — текст описания; таблица ставит описание выше листа, характеристики ниже
    assert (f['kitchen_area'], f['kitchen_area_description'], f['rooms_areas']['кухня']) == (20.0, 14.4, 14.4)
    assert f['istochnik'] == {'total_area': 'характеристики', 'kitchen_area': 'характеристики', 'living_area': None, 'rooms_areas': 'описание',
                              'kitchen_area_description': 'описание'}
    assert (f['plan_w'], f['plan_h']) == (1309, 910) and f['plan_url'].startswith('https://cdn.esoft.digital/') and f['plan_url'].endswith('.jpeg')
    assert f['dlya_llm'].startswith('комнат 3; общая 102 м²; кухня 20 м²')
    ob = r['obyavlenie']
    assert ob['ceiling_height'] == {'m': 2.8, 'source': 'описание'} and ob['balcony']['loggia'] == 2 and ob['year'] == 2008 and ob['walls'] == 'Блочные'
    assert r['listing']['kind_guess'] == 'вторичка' and r['listing']['url'] == URL


def test_saved_page_fields_studio():
    r = ts.read_html_file(STUDIO, 'https://krasnodar.etagi.com/realty/14814862/')
    f = r['fields']
    assert r['status'] == 'ok' and f['rooms'] == '0' and f['rooms_text'] == 'Студия'
    assert (f['total_area'], f['kitchen_area'], f['floor'], f['floors']) == (29.0, 5.0, 8, 10)
    assert f['dlya_llm'] == 'комнат студия; общая 29 м²; кухня 5 м²; балкон 1; лоджия 1'
    assert (f['plan_w'], f['plan_h']) == (677, 1003)


def test_nul_noise_does_not_change_fields():
    """Сайт вставляет в описание случайные \\x00 (из-за них в сборе у 3,7 % листов терялись санузел/балкон/район): поля с шумом и без него — одни."""
    h = decode(KAZAN)
    clean = ts.build_result(h, URL, 'kazan', '14434035')
    noisy = h.replace('Санузел', 'Сан\x00узел').replace('Лоджия', 'Л\x00оджия').replace('Гостиная', 'Гост\x00иная')
    assert noisy != h
    r = ts.build_result(noisy, URL, 'kazan', '14434035')
    for k in ('fields', 'obyavlenie', 'listing'):
        assert r[k] == clean[k]


def decode(path):
    return ts.decode_page(path.read_bytes())


def test_zhk_page_is_not_object():
    html = '<html><head><title>ЖК Тест</title></head><body>' + 'x' * 6000 + '</body></html>'
    r = ts.build_result(html, URL, 'kazan', '14434035')
    assert r['status'] == 'ne_obyavlenie' and 'fields' not in r


def test_cli_html_without_network(capsys):
    rc = ts.main(['--html', str(KAZAN), '--url', URL])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['status'] == 'ok' and out['fields']['total_area'] == 102.0


def test_cli_foreign_exit_code(capsys, monkeypatch, tmp_path):
    monkeypatch.setenv('TRY_SSYLKA_STATE', str(tmp_path / 'st'))
    rc = ts.main(['--url', 'https://www.avito.ru/x/y_1234567890'])
    assert rc == 2 and json.loads(capsys.readouterr().out)['status'] == 'foreign'


# ---------- живой путь с подменой сети ----------
def test_read_url_ok_via_slot(tmp_path):
    slot, _, net = make_slot(tmp_path, [page(KAZAN)])
    r = ts.read_url(URL, slot)
    assert r['status'] == 'ok' and r['server'] in ('a', 'b') and r['fields']['total_area'] == 102.0 and len(net.calls) == 1


def test_save_html_and_plan(tmp_path):
    img = b'\xff\xd8\xff' + b'p' * 5000
    slot, _, net = make_slot(tmp_path, [page(KAZAN), img])
    r = ts.read_url(URL, slot, plan_out=str(tmp_path / 'plans'), save_html=str(tmp_path / 'html'))
    assert r['plan_file'].endswith('kazan-14434035.jpeg') and Path(r['plan_file']).read_bytes() == img
    assert gzip.decompress((tmp_path / 'html' / 'kazan-14434035.html.gz').read_bytes()) == page(KAZAN)
    assert net.calls[1][1][-1].endswith("'" + r['plan']['url'] + "'")


def test_plan_url_must_be_plain(tmp_path):
    slot, _, net = make_slot(tmp_path, [])
    assert ts.fetch_plan("https://cdn.esoft.digital/x.jpeg'; id #", str(tmp_path / 'p.jpg'), slot).startswith('!')
    assert net.calls == []


@pytest.mark.parametrize('body', [CAPTCHA_EN, CAPTCHA_RU], ids=['security-check', 'russkaya-kapcha'])
def test_captcha_both_kinds_pause_no_retry(tmp_path, body):
    """Урок 1129: блок узнаём по обоим видам; заглушка не разбирается и не хранится; ответ сразу, без повтора; сервер отдыхает."""
    assert len(body) < eo.BLOCK_MAX
    slot, clk, net = make_slot(tmp_path, [body, page(KAZAN), page(KAZAN)], servers={'a': 'host-a'})
    r = ts.read_url(URL, slot, save_html=str(tmp_path / 'html'))
    assert r['status'] == 'captcha' and 'fields' not in r and len(net.calls) == 1
    assert not (tmp_path / 'html').exists()
    r2 = ts.read_url(URL, slot)                              # единственный сервер отдыхает: запроса нет
    assert r2['status'] == 'paused' and 1700 < r2['retry_in'] <= 1800 and len(net.calls) == 1
    clk.t += 1801                                            # отдых кончился — снова можно
    assert ts.read_url(URL, slot)['status'] == 'ok' and len(net.calls) == 2


def test_captcha_moves_to_other_server(tmp_path):
    """Капча на одном сервере — он отдыхает, следующая ссылка идёт через другой (но не в тот же запрос: повтора нет)."""
    slot, _, net = make_slot(tmp_path, [CAPTCHA_RU, page(KAZAN)])
    r1 = ts.read_url(URL, slot)
    r2 = ts.read_url(URL, slot)
    assert r1['status'] == 'captcha' and r2['status'] == 'ok' and r1['server'] != r2['server']
    assert len(net.calls) == 2


def test_real_page_is_not_captcha():
    """Настоящая страница в сотни КБ с теми же словами в тексте не считается заглушкой (признак — только у коротких страниц)."""
    big = page(KAZAN)
    assert len(big) > eo.BLOCK_MAX
    assert not (0 < len(big) < eo.BLOCK_MAX and eo.is_blocked_bytes(big))


def test_gap_between_requests_at_least_5s(tmp_path):
    slot, clk, net = make_slot(tmp_path, [page(KAZAN)] * 4)
    for _ in range(4):
        assert ts.read_url(URL, slot)['status'] == 'ok'
    times = [t for t, _ in net.calls]
    assert all(b - a >= ts.GAP_ALL for a, b in zip(times, times[1:]))
    per = {}
    for t, cmd in net.calls:
        per.setdefault(cmd[-2], []).append(t)
    assert all(b - a >= ts.GAP_SERVER for ts_ in per.values() for a, b in zip(ts_, ts_[1:]))


def test_three_fails_rest_server(tmp_path):
    slot, _, net = make_slot(tmp_path, [b'', b'<html>', b''], servers={'a': 'host-a'})
    assert [ts.read_url(URL, slot)['status'] for _ in range(3)] == ['fail', 'fail', 'fail']
    assert ts.read_url(URL, slot)['status'] == 'paused' and len(net.calls) == 3


def test_state_shared_between_slots(tmp_path):
    """Два процесса модуля (два Slot на одной папке состояния) вместе тоже не чаще 1 запроса в 5 с."""
    clk = Clock()
    net = Net(clk, [page(KAZAN)] * 2)
    mk = lambda: ts.Slot(state_dir=tmp_path / 'st', servers={'a': 'h'}, clock=clk.now, sleep=clk.sleep, runner=net)  # noqa: E731
    mk().request(URL)
    mk().request(URL)
    assert net.calls[1][0] - net.calls[0][0] >= ts.GAP_SERVER


# ---------- загрузка /try: файл ИЛИ ссылка, или оба (TG 2089) ----------
JPEG = b'\xff\xd8\xff\xe0' + b'J' * 5000                       # «картинка плана из объявления» (в тесте — заглушка с настоящей сигнатурой)
FILE_BYTES = b'\x89PNG\r\n\x1a\n' + b'F' * 4000                 # «файл человека»


@pytest.fixture
def user_file(tmp_path):
    p = tmp_path / 'upload' / 'moi-list.png'
    p.parent.mkdir()
    p.write_bytes(FILE_BYTES)
    return p


def test_input_link_only_listing_plan_becomes_sheet(tmp_path):
    """(а) только ссылка: картинка плана объявления = ЛИСТ; поля объявления отданы."""
    slot, _, net = make_slot(tmp_path, [page(KAZAN), JPEG])
    r = ts.prepare_input(URL, None, tmp_path / 'work', slot)
    assert r['case'] == 'link_only' and r['status'] == 'ok' and r['message'] is None and r['warnings'] == []
    assert r['sheet']['source'] == 'listing_plan' and Path(r['sheet']['path']).read_bytes() == JPEG
    assert r['sheet']['path'].endswith('listing-plan/kazan-14434035.jpeg')
    assert r['listing_fields']['total_area'] == 102.0 and (r['listing_fields']['plan_w'], r['listing_fields']['plan_h']) == (1309, 910)
    assert r['link']['status'] == 'ok'
    f = r['faktura']
    assert f['role'] == 'sheet' and f['plan_sha256'] == r['sheet']['sha256'] and f['url'] == URL and f['obyavlenie']['total_area'] == 102.0
    assert len(net.calls) == 2                                  # страница + картинка плана


def test_input_file_and_link_sheet_from_file_listing_image_is_spravka(tmp_path, user_file):
    """(б) файл + ссылка: лист из ФАЙЛА, поля из объявления, картинка объявления — справкой в фактуру (не листом)."""
    slot, _, net = make_slot(tmp_path, [page(KAZAN), JPEG])
    r = ts.prepare_input(URL, str(user_file), tmp_path / 'work', slot)
    assert r['case'] == 'file_and_link' and r['status'] == 'ok' and r['warnings'] == []
    assert r['sheet']['source'] == 'file' and r['sheet']['path'] == str(user_file)
    assert Path(r['sheet']['path']).read_bytes() == FILE_BYTES                     # файл человека не тронут
    assert r['listing_fields']['total_area'] == 102.0 and r['listing_fields']['kitchen_area'] == 20.0
    f = r['faktura']
    assert f['role'] == 'spravka' and Path(f['plan_file']).read_bytes() == JPEG and f['plan_file'] != r['sheet']['path']
    assert f['plan_sha256'] != r['sheet']['sha256']
    assert len(net.calls) == 2


def test_input_file_only_no_request(tmp_path, user_file):
    """(в) только файл — как раньше: ссылки нет, запроса к сайту нет, полей объявления нет."""
    slot, _, net = make_slot(tmp_path, [])
    r = ts.prepare_input(None, str(user_file), None, slot)                           # work_dir не нужен
    assert r['case'] == 'file_only' and r['status'] == 'ok' and r['sheet']['source'] == 'file'
    assert r['listing_fields'] is None and r['link'] is None and r['faktura'] is None and net.calls == []
    r2 = ts.prepare_input('   ', str(user_file), None, slot)                          # пустая ссылка = нет ссылки
    assert r2['case'] == 'file_only' and net.calls == []


def test_input_nothing_and_missing_file(tmp_path):
    slot, _, net = make_slot(tmp_path, [])
    r = ts.prepare_input(None, None, None, slot)
    assert r['case'] == 'nothing' and r['status'] == 'need_input' and 'файл или вставьте ссылку' in r['message'] and r['sheet'] is None
    r2 = ts.prepare_input(None, str(tmp_path / 'net.png'), None, slot)
    assert r2['status'] == 'file_missing' and r2['sheet'] is None and net.calls == []


@pytest.mark.parametrize('body, why', [(CAPTCHA_RU, 'captcha'), (CAPTCHA_EN, 'captcha'), (b'', 'fail')])
def test_input_link_only_failed_link_needs_file(tmp_path, body, why):
    """Только ссылка и она не прочиталась (капча любого вида / отказ): листа нет → «загрузите файл»; повтора нет."""
    slot, _, net = make_slot(tmp_path, [body], servers={'a': 'host-a'})
    r = ts.prepare_input(URL, None, tmp_path / 'work', slot)
    assert r['case'] == 'link_only' and r['status'] == 'need_file' and r['sheet'] is None and r['listing_fields'] is None
    assert r['link']['status'] == why and 'загрузите файл' in r['message'] and len(net.calls) == 1


def test_input_file_and_failed_link_still_reads_file(tmp_path, user_file):
    """Файл + ссылка, а сайт просит капчу: лист из файла (ok), причина — в link и warnings; поля объявления не взяты."""
    slot, _, net = make_slot(tmp_path, [CAPTCHA_RU], servers={'a': 'host-a'})
    r = ts.prepare_input(URL, str(user_file), tmp_path / 'work', slot)
    assert r['case'] == 'file_and_link' and r['status'] == 'ok' and r['sheet']['source'] == 'file'
    assert r['listing_fields'] is None and r['faktura'] is None and r['link']['status'] == 'captcha'
    assert len(r['warnings']) == 1 and 'лист из файла' in r['warnings'][0] and len(net.calls) == 1


def test_input_foreign_link(tmp_path, user_file):
    """Чужая ссылка: без запроса. С файлом — лист из файла; без файла — «эту ссылку не читаем… загрузите файл»."""
    slot, _, net = make_slot(tmp_path, [])
    cian = 'https://www.cian.ru/sale/flat/123456789/'
    r = ts.prepare_input(cian, str(user_file), tmp_path / 'work', slot)
    assert r['status'] == 'ok' and r['sheet']['source'] == 'file' and r['link']['status'] == 'foreign' and r['warnings']
    r2 = ts.prepare_input(cian, None, tmp_path / 'work', slot)
    assert r2['status'] == 'need_file' and r2['sheet'] is None and 'эту ссылку не читаем' in r2['message'] and net.calls == []


def test_input_link_only_no_plan_in_listing(tmp_path):
    """Страница прочиталась, схемы планировки в объявлении нет: листа нет → «загрузите файл», поля объявления всё равно отданы (экран предзаполнит таблицу)."""
    html = ts.decode_page(page(KAZAN))
    noplan = html.replace('"layouts":', '"layouts_x":').encode('utf-8')
    assert eo.parse_listing(noplan.decode())['layouts'] == []
    slot, _, net = make_slot(tmp_path, [noplan])
    r = ts.prepare_input(URL, None, tmp_path / 'work', slot)
    assert r['status'] == 'need_file' and r['sheet'] is None and 'нет схемы' in r['message']
    assert r['listing_fields']['total_area'] == 102.0 and len(net.calls) == 1


def test_input_link_only_plan_not_raster_or_not_downloaded(tmp_path):
    """Схема из объявления — не растр (svg/html) или не скачалась: листом не становится."""
    for img in (b'<svg xmlns="http://www.w3.org/2000/svg">' + b' ' * 4000, b'<html>' + b'x' * 4000, b''):
        slot, _, _ = make_slot(tmp_path, [page(KAZAN), img])
        r = ts.prepare_input(URL, None, tmp_path / ('w%d' % len(img)), slot)
        assert r['status'] == 'need_file' and r['sheet'] is None and 'не скачалась' in r['message'], img[:20]
        assert r['listing_fields']['total_area'] == 102.0 and r['faktura']['plan_file'] is None


def test_input_file_and_link_listing_image_failure_is_warning_only(tmp_path, user_file):
    slot, _, _ = make_slot(tmp_path, [page(KAZAN), b''])
    r = ts.prepare_input(URL, str(user_file), tmp_path / 'work', slot)
    assert r['status'] == 'ok' and r['sheet']['source'] == 'file' and r['listing_fields']['total_area'] == 102.0 and r['faktura']['plan_file'] is None and r['warnings']


def test_input_work_dir_required_with_link(tmp_path):
    slot, _, _ = make_slot(tmp_path, [])
    with pytest.raises(ValueError):
        ts.prepare_input(URL, None, None, slot)


def test_cli_prepare_file_only(capsys, user_file):
    rc = ts.main(['--file', str(user_file)])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['case'] == 'file_only' and out['sheet']['source'] == 'file'


def test_cli_prepare_nothing_exit_code(capsys, tmp_path):
    rc = ts.main(['--file', str(tmp_path / 'net.png')])
    assert rc == 4 and json.loads(capsys.readouterr().out)['status'] == 'file_missing'


# ---------- единый источник истины: вшитый разбор == живой obyavlenie.py сбора ----------
SBOR = next((Path(p) for p in (os.environ.get('ETAZHI_WALLS'), os.path.expanduser('~/remlab-logs/etazhi-walls'), '/home/pakar/remlab-logs/etazhi-walls') if p and (Path(p) / 'obyavlenie.py').exists()),
            Path(os.path.expanduser('~/remlab-logs/etazhi-walls')))


@pytest.mark.skipif(not (SBOR / 'obyavlenie.py').exists(), reason='нет папки сбора (~/remlab-logs/etazhi-walls или $ETAZHI_WALLS с obyavlenie.py): сверка вшитого разбора с живым obyavlenie.py идёт только на машине сбора, в CI пропуск штатный')
def test_parser_same_as_sbor():
    spec = importlib.util.spec_from_file_location('obyavlenie_sbor', SBOR / 'obyavlenie.py')
    orig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(orig)
    n = 0
    for ds in ('ru-plans-svezhie', 'ru-plans-svezhie2'):
        for lp in sorted((SBOR / ds).glob('*/listing.json'))[:60]:
            raw = lp.parent.parent / '_raw' / (lp.parent.name + '.html')
            if not raw.exists():
                continue
            L = json.loads(lp.read_text(encoding='utf-8'))
            L.pop('obyavlenie', None)
            h = raw.read_text(encoding='utf-8', errors='ignore')
            assert eo.parse_page(h, L) == orig.parse_page(h, L), lp.parent.name
            assert eo.parse_listing(h.replace('\\u002F', '/')) is not None
            n += 1
    assert n >= 20
    src = (SBOR / 'ru_collect_svezhie2h.py').read_text(encoding='utf-8')
    assert 'id="captcha-title"' in src and '<title>Security check</title>' in src      # признаки капчи сбора = наши (is_blocked_bytes)
    assert eo.is_blocked_bytes(b'<title>Security check</title>') and eo.is_blocked_bytes(b'<h1 id="captcha-title">')
