"""/try: данные объявления по ссылке Этажей в тексте (T-try-imya-fajla, владелец TG 2247 и поправка TG 2267/2268).

Страница по имени файла `<город>-<номер>` вписывает ссылку `https://<город>.etagi.com/realty/<номер>/` в поле объявления (TS: `lib/trial/etagi-link.ts`,
tests/unit/trial-imya-fajla.test.ts); человек может вставить её и сам. Воркер: ссылка в тексте → строка в наших index.csv (в тесте — фикстурный index
во временной папке: в CI наших сборов нет) → текст объявления из непустых полей → `try_etazhi.py --sajt-file` → таблица комнат столбцом «объявление»
(тот же разбор кодом `listing.py`, без модели) → строка «Взято с сайта» (`sajt` документа Э2). Слова человека рядом со ссылкой главнее; сама ссылка
в словах — не размеры. −контроль: без данных с сайта та же таблица без 87,5 и без `sajt`.
"""
import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'ops'))
sys.path.insert(2, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
sys.path.insert(3, str(Path(__file__).resolve().parent))
import pipeline  # noqa: E402,F401 — `pipeline` листа (floorplan) ДО остальных (как test_try_s1)
import komnaty_tablica as KT  # noqa: E402
import listing  # noqa: E402
import s_sajta  # noqa: E402
import try_etazhi as te  # noqa: E402
import worker as wk  # noqa: E402
from test_try_s1 import EKRAN, JID, mk, prod  # noqa: E402,F401 — `prod`, `mk` — фикстуры поддельного прода и процесса Этажей

VORONEZH = 'https://voronezh.etagi.com/realty/9786631/'
POLYA = ['city', 'id', 'url', 'kind_guess', 'rooms', 'square_total', 'square_living', 'square_kitchen', 'room_areas', 'plan_file']
ROWS = [
    # пример владельца: 3 комнаты, общая 87,5, кухня 12, жилой нет
    {'city': 'voronezh', 'id': '9786631', 'url': VORONEZH, 'rooms': '3', 'square_total': '87.5',
     'square_living': '', 'square_kitchen': '12', 'room_areas': ''},
    {'city': 'krasnodar', 'id': '12862402', 'url': 'https://krasnodar.etagi.com/realty/12862402/', 'rooms': '2', 'square_total': '61.3',
     'square_living': '27,8', 'square_kitchen': '19.6',
     'room_areas': 'Прихожая 9,2 м | Кухня-гостиная- 19,6 м | Спальня 1: 15,2 м | Спальня 2: 12,6 м | Прихожая 9,2 м | Спальня 1: 15,2 м'},
    {'city': 'kazan', 'id': '55555', 'url': 'http://kazan.etagi.com/realty/55555/', 'rooms': '', 'square_total': '', 'square_living': '',
     'square_kitchen': '', 'room_areas': ''},                                   # одна ссылка, да ещё http — нечего взять
]


@pytest.fixture
def R(tmp_path, monkeypatch):
    d = tmp_path / 'sbor' / 'ru-plans-test'
    d.mkdir(parents=True)
    with open(d / 'index.csv', 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=POLYA)
        w.writeheader()
        for r in ROWS:
            w.writerow({**{k: '' for k in POLYA}, **r})
    rules = {**s_sajta.rules(s_sajta.RULES_PATH), 'korni': [str(tmp_path / 'sbor' / 'ru-plans-*' / 'index.csv')]}
    p = tmp_path / 's-sajta.json'
    p.write_text(json.dumps(rules, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('S_SAJTA_RULES', str(p))
    return s_sajta.rules()


# ── s_sajta: ссылка в тексте → найдено / не найдено / пустые поля / не ссылка Этажей ─────────────────────────────────────────

def test_naideno_primer_vladelca(R):
    got = s_sajta.dlya_teksta(VORONEZH, R)
    assert got['sajt'] == {'url': VORONEZH, 'rooms': 3, 'total': 87.5, 'living': None, 'kitchen': 12.0}
    assert got['tekst'] == f'Ссылка: {VORONEZH}\nКомнат: 3\nОбщая площадь 87,5 м²\nКухня 12 м²'
    assert (got['gorod'], got['nomer']) == ('voronezh', '9786631') and got['fajl'].endswith('ru-plans-test/index.csv')
    for t in ('Квартира: HTTPS://Voronezh.Etagi.com/realty/9786631/?utm_source=x&id=555 , кухня 9 м²',   # вставлена руками, в словах
              'http://www.voronezh.etagi.com/realty/9786631'):                                            # http, www, без «/» в конце
        assert s_sajta.dlya_teksta(t, R)['sajt']['total'] == 87.5, t


def test_pustye_polya_ne_pishutsya_komnaty_bez_povtorov(R):
    t = s_sajta.dlya_teksta('https://krasnodar.etagi.com/realty/12862402/', R)['tekst']
    assert 'Жилая площадь 27,8 м²' in t and 'Кухня 19,6 м²' in t and 'Общая площадь 61,3 м²' in t
    har, opis = s_sajta.chasti(t, R)                                     # room_areas — текст страницы: часть «описание», с кухней-гостиной (TG 2357)
    assert opis.split('\n') == ['Прихожая 9,2 м²', 'Кухня-гостиная 19,6 м²', 'Спальня 1 15,2 м²', 'Спальня 2 12,6 м²']
    assert 'Кухня 19,6 м²' in har and 'Прихожая' not in har
    one = s_sajta.dlya_teksta(VORONEZH, R)['tekst']
    assert 'Жилая' not in one and R['slova']['opisanie'] not in one and 'None' not in one        # жилой и описания нет — строк нет


def test_ne_naideno_i_ne_ssylka_etazhej(R):
    assert s_sajta.dlya_teksta('https://voronezh.etagi.com/realty/1234567/', R) is None          # такого объявления нет
    assert s_sajta.dlya_teksta('https://kazan.etagi.com/realty/55555/', R) is None               # одна ссылка (и не https) — нечего взять
    for t in ('кухня 9 м²', 'https://www.cian.ru/sale/flat/9786631/', 'voronezh-9786631.jpeg', 'https://voronezh.etagi.com/realty/978/',
              'https://voronezh.etagi.com/zastr/9786631/', '', None):
        assert s_sajta.dlya_teksta(t, R) is None, t
    # первая НАЙДЕННАЯ ссылка: ненайденная раньше по тексту не мешает
    assert s_sajta.dlya_teksta(f'https://voronezh.etagi.com/realty/1234567/ и {VORONEZH}', R)['nomer'] == '9786631'


KAZAN = 'https://kazan.etagi.com/realty/14434035/'
KAZAN_STR = (Path(__file__).resolve().parent / 'data' / 'etagi' / 'kazan-14434035.html.gz')   # та же страница, что в test_try_ssylka (без ФИО и телефона)


@pytest.fixture
def R_kazan(tmp_path, monkeypatch, R):
    """index.csv + сохранённая сбором страница `_raw/kazan-14434035.html.gz`: в характеристиках кухня 20, в описании «Кухня — 14,4 м²»."""
    d = tmp_path / 'sbor' / 'ru-plans-test'
    with open(d / 'index.csv', 'a', encoding='utf-8', newline='') as f:
        csv.DictWriter(f, fieldnames=POLYA).writerow({**{k: '' for k in POLYA}, 'city': 'kazan', 'id': '14434035', 'url': KAZAN, 'rooms': '3',
                                                       'square_total': '102', 'square_kitchen': '20'})
    (d / '_raw').mkdir()
    (d / '_raw' / 'kazan-14434035.html.gz').write_bytes(KAZAN_STR.read_bytes())
    return R


def test_opisanie_so_stranicy_otdelno_ot_harakteristik(R_kazan):
    got = s_sajta.dlya_teksta(KAZAN, R_kazan)
    har, opis = s_sajta.chasti(got['tekst'], R_kazan)
    assert 'Кухня 20 м²' in har and 'Кухня 14,4 м²' not in har                                # характеристики: кухня 20
    assert 'Кухня 14,4 м²' in opis.split('\n') and 'Гостиная 23 м²' in opis.split('\n')       # описание: «Кухня — 14,4 м²», «Гостиная — 23 м²»
    assert got['sajt']['kitchen'] == 20.0 and {'name': 'Кухня', 'v': 14.4} in got['sajt']['opisanie']
    assert s_sajta.chasti('Кухня 9 м²', R_kazan) == ('Кухня 9 м²', '')                         # без метки — всё характеристики (слова человека)


def test_tablica_opisanie_vyshe_lista_harakteristiki_nizhe(tmp_path, R_kazan, bez_modeli):
    sajt = s_sajta.dlya_teksta(KAZAN, R_kazan)['tekst']
    l5 = {'rooms': [_room('Кухня', '10')], 'dims': [], 'totals': []}
    k = te.komnaty_step(_ctx(tmp_path, KAZAN, sajt), l5, lambda c: None)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe'], k['na_plane']) == (14.4, 'opisanie', KT.ZH_RASH, '10')   # описание 14,4 > лист 10, «на плане 10»
    l5 = {'rooms': [_room('Кухня', '14,4')], 'dims': [], 'totals': []}
    k = te.komnaty_step(_ctx(tmp_path, KAZAN, sajt), l5, lambda c: None)['stroki'][0]['ploshchad']
    assert (k['znach'], k['src'], k['zhyoltoe']) == (14.4, 'plan', None)               # описание подтвердило лист — 20 характеристик не красит
    assert bez_modeli == []


def test_bez_ssylok(R):
    assert s_sajta.bez_ssylok(f'{VORONEZH}?utm=12345\nкухня 9 м²', R) == 'кухня 9 м²'
    assert s_sajta.bez_ssylok('кухня 9 м², https://www.cian.ru/x/123', R) == 'кухня 9 м², https://www.cian.ru/x/123'   # чужие ссылки — как есть


def test_bityj_fajl_i_net_kornej(tmp_path, R):
    assert s_sajta.najti_stroku('voronezh', '9786631', {**R, 'korni': [str(tmp_path / 'net' / '*.csv')]}) is None
    bad = tmp_path / 'sbor' / 'ru-plans-aaa' / 'index.csv'                                 # битый файл раньше по порядку — пропущен
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b'\xff\xfe\x00city')
    assert s_sajta.najti_stroku('voronezh', '9786631', R)['square_total'] == '87.5'


# ── таблица комнат: столбец «объявление» кодом, без модели; слова человека главнее; ссылка — не размеры ─────────────────────────

def _room(name, area):
    return {'name': name, 'area_text': area, 'area_m2': None, 'pt': [10, 10], 'type': None, 'unsure': False}


def _ctx(tmp_path, text, sajt=''):
    sheet = tmp_path / 'sheet.png'
    sheet.write_bytes(b'x')
    return SimpleNamespace(wd=tmp_path, sheet=sheet, listing_text=text, sajt_text=sajt, vdir=tmp_path / 'nosnap', runs_base=None, t={},
                           run=tmp_path / 'run', sid='try-1')


@pytest.fixture
def bez_modeli(monkeypatch):
    zvali = []
    monkeypatch.setattr(KT, 'razbor', lambda *a, **k: zvali.append(a[0]) or {'otvet': {}, 'model': 'm', 'versiya': '1', 'usd': 0.0, 'sec': 0.1,
                                                                             'json_ok': True})
    monkeypatch.setattr(te, '_komnaty_ocr', lambda c, run=True: None)
    return zvali


L5 = {'rooms': [_room('Кухня', None), _room('Комната', None)], 'dims': [], 'totals': []}


def test_tablica_s_sajta_obshchaya_i_kuhnya_bez_modeli(tmp_path, R, bez_modeli):
    sajt = s_sajta.dlya_teksta(VORONEZH, R)['tekst']
    tab = te.komnaty_step(_ctx(tmp_path, VORONEZH, sajt), L5, lambda c: None)
    assert bez_modeli == []
    o = tab['obshchaya']['ploshchad']
    assert (o['znach'], o['src']) == (87.5, 'listing')
    k = tab['stroki'][0]['ploshchad']
    assert (tab['stroki'][0]['nazvanie'], k['znach'], k['src']) == ('Кухня', 12.0, 'listing')
    ekr = KT.ekran(tab)
    assert ekr['total']['cell']['v'] == 87.5 and ekr['rows'][0]['cells']['ploshchad']['v'] == 12.0
    # −контроль: та же ссылка, объявления с сайта нет — ни 87,5, ни 12; и модель на номер в ссылке не зовётся
    tab0 = te.komnaty_step(_ctx(tmp_path, VORONEZH), L5, lambda c: None)
    assert tab0['obshchaya']['ploshchad']['znach'] is None and tab0['stroki'][0]['ploshchad']['znach'] is None
    assert bez_modeli == []


def test_slova_cheloveka_glavnee_sajta(tmp_path, R, bez_modeli):
    sajt = s_sajta.dlya_teksta(VORONEZH, R)['tekst']
    ctx = _ctx(tmp_path, f'{VORONEZH}\nКухня 9 м²', sajt)
    assert te.slova_cheloveka(ctx) == 'Кухня 9 м²'
    tab = te.komnaty_step(ctx, L5, lambda c: None)
    k = tab['stroki'][0]['ploshchad']
    assert (k['znach'], k['src']) == (9.0, 'person')                                        # кухня — со слов человека, не 12 с сайта
    assert tab['obshchaya']['ploshchad']['znach'] == 87.5                                     # общей у человека нет — с сайта
    assert all('etagi' not in z for z in bez_modeli)                                         # модели (если звали) ссылка не ушла


def test_ploshchad_dlya_masshtaba(tmp_path, R):
    sajt = s_sajta.dlya_teksta(VORONEZH, R)['tekst']
    assert listing.total_area(te.tekst_dlya_chisla(_ctx(tmp_path, VORONEZH, sajt), listing.total_area))['m2'] == 87.5
    ctx = _ctx(tmp_path, f'{VORONEZH}\nОбщая площадь 90 м²', sajt)                           # своя общая человека — главнее
    assert listing.total_area(te.tekst_dlya_chisla(ctx, listing.total_area))['m2'] == 90.0
    assert te.tekst_dlya_chisla(_ctx(tmp_path, 'Общая 50 м²'), listing.total_area) == 'Общая 50 м²'   # без сайта — как было


# ── воркер против поддельного прода: ссылка в тексте → объявление процессу, `sajt` к таблице ─────────────────────────────────

@pytest.mark.parametrize('text', [VORONEZH, f'Вот объявление {VORONEZH} спасибо'])
def test_worker_ssylka_v_tablicu_i_stroka_s_sajta(prod, mk, R, text):
    prod.add_job(listingText=text, komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    assert w.done == [(JID, 'komnaty')]
    wd = next((w.cfg.base / JID).glob('a*'))
    argv = json.loads((wd / 'argv-komnaty.json').read_text())
    assert Path(argv[argv.index('--listing-file') + 1]).read_text() == text                  # слова человека — как были
    assert Path(argv[argv.index('--sajt-file') + 1]).read_text(encoding='utf-8').startswith(f'Ссылка: {VORONEZH}\nКомнат: 3')
    doc = prod.by('/api/trial/worker/komnaty')[0]['doc']
    assert doc['sajt'] == {'url': VORONEZH, 'rooms': 3, 'total': 87.5, 'living': None, 'kitchen': 12.0}
    assert {k: v for k, v in doc.items() if k != 'sajt'} == EKRAN


@pytest.mark.parametrize('text', [
    None,                                               # текста нет
    'кухня 9 м²',                                       # ссылки нет
    'https://voronezh.etagi.com/realty/1111111/',       # не нашли
    'https://www.cian.ru/sale/flat/9786631/',           # не Этажи
])
def test_worker_bez_podstanovki_molcha(prod, mk, R, text):
    prod.add_job(listingText=text, komnaty={'state': None, 'pravki': []})
    w = mk()
    w.loop(max_iter=2)
    wd = next((w.cfg.base / JID).glob('a*'))
    argv = json.loads((wd / 'argv-komnaty.json').read_text())
    assert '--sajt-file' not in argv and not (wd / wk.SAJT_FILE).exists()
    assert ('--listing-file' in argv) == bool(text)
    assert 'sajt' not in prod.by('/api/trial/worker/komnaty')[0]['doc']


@pytest.mark.parametrize('partner, est', [(True, True), (False, False), (None, False), ('true', False)])
def test_worker_partner_flag_tolko_pri_true(prod, mk, R, partner, est):
    """Задание партнёра API (claim `partner: true`, TG 4851 ❓306) → `try_etazhi.py --partner`; нет поля / не true — флага нет (человек /try)."""
    prod.add_job(listingText=None, komnaty={'state': None, 'pravki': []}, **({} if partner is None else {'partner': partner}))
    w = mk()
    w.loop(max_iter=2)
    wd = next((w.cfg.base / JID).glob('a*'))
    assert ('--partner' in json.loads((wd / 'argv-komnaty.json').read_text())) is est


def test_worker_sboj_poiska_ne_ronyaet(tmp_path, monkeypatch):
    monkeypatch.setenv('S_SAJTA_RULES', str(tmp_path / 'net.json'))
    assert wk.sajt_po_ssylke({'id': 'x', 'listingText': VORONEZH}, tmp_path) is None
    assert wk.sajt_ekrana(tmp_path) is None
    assert te.slova_cheloveka(_ctx(tmp_path, f'{VORONEZH} кухня 9')) == f'{VORONEZH} кухня 9'   # правил нет — текст как есть
