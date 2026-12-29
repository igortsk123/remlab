"""Экран «Что запущено» по образцу владельца и «📊 Статистика» (Z172, владелец TG 7396/7397/7399/7402/7404/7406): текст по фикстуре, без живых вызовов.

Образец владельца: «28.12 — по нашему счёту на ЧЧ:ММ», сервисы с суммой за СЕГОДНЯ по убыванию, нули одной строкой, строка про порог, строка-прогноз.
Порог на всех экранах — 1,3 долл. ≈ 1 фунт; суммы в долларах (CostUSD)."""
import os
import sys
from datetime import date, datetime, timezone

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import chto_zapushcheno as CZ  # noqa: E402

SEJCHAS = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)   # 12:00 по Лондону (зимой = UTC): прошла половина суток

# вчерашний день — настоящие цифры 27.12 из den_servis.json (владелец взял образец именно с них)
VCHERA = {'API Management': 0.329, 'Azure App Service': 0.4284, 'Azure Cognitive Search': 0.606, 'Azure Container Apps': 0.0861,
          'Azure Database for PostgreSQL': 0.9644, 'Azure Front Door Service': 0.1882, 'Bandwidth': 0.0, 'Container Registry': 1.1544,
          'Foundry Models': 29.2223, 'Foundry Tools': 1.89, 'Functions': 1.0824, 'Key Vault': 0.0, 'Log Analytics': 0.0, 'Redis Cache': 0.7568,
          'Service Bus': 0.0, 'Storage': 2.3206, 'Virtual Machines': 24.2144, 'Virtual Network': 0.24}
# сегодня к полудню у Azure (счёт опаздывает): GPT здесь неточный, его заменит журнал
SEGODNYA = {'Virtual Machines': 12.1, 'Storage': 1.16, 'Foundry Tools': 0.5, 'Functions': 0.4, 'Foundry Models': 3.0,
            'Key Vault': 0.0, 'Log Analytics': 0.0, 'Service Bus': 0.0, 'Bandwidth': 0.0}
R = {'segodnya': SEGODNYA, 'mesyac': 0.0, 'po_resursam': {}, 'valyuta': 'USD', 'oshibka': None}

OBRAZEC = '\n'.join([
    '28.12 — по нашему счёту на 12:00, в долларах',
    '• GPT (Astra и Luna) — 14,61',
    '• машины (cpu1 и др.) — 12,10',
    '• хранилище — 1,16',
    '• чтение листов и ИИ-инструменты — 0,50',
    '• функции — 0,40',
    '• журналы, ключи, очередь, трафик — 0',
    'Порог «1,3 долл. ≈ 1 фунт в день» прошли только 2',
    'При текущем расходе до конца дня порог 1,3 долл. наберут 4 сервиса из 10 (нужно 10)'])


def test_ekran_kak_v_obrazce_vladelca():
    t = CZ.ekran_segodnya(R, SEJCHAS, 14.61, VCHERA)
    print('\n--- экран «Что запущено» как увидит владелец ---\n' + t)
    assert t == OBRAZEC
    assert 'Работает' not in t and 'GPU' not in t and 'ResourceGroup' not in t   # ресурсы и карточки — только в «Подробнее»


def test_gpt_za_segodnya_iz_zhurnala_a_ne_dvazhdy():
    t = CZ.ekran_segodnya(R, SEJCHAS, 14.61, VCHERA)
    assert t.count('GPT (Astra и Luna)') == 1 and '3,00' not in t     # неточная строка Azure «Foundry Models» заменена журналом
    t2 = CZ.ekran_segodnya(R, SEJCHAS, None, VCHERA)                   # журнала нет — берём счёт Azure как есть
    assert '• GPT (Astra и Luna) — 3,00' in t2


def test_azure_pust_ne_vydumyvaem():
    t = CZ.ekran_segodnya(dict(R, segodnya={}), SEJCHAS, None, VCHERA)
    assert 'Azure ещё не досчитал сегодняшний день: цифр пока нет' in t
    assert '•' not in t.split('Azure ещё не досчитал')[0]               # ни одной выдуманной суммы
    assert 'прошли пока только 0' in t
    t2 = CZ.ekran_segodnya(dict(R, segodnya={}), SEJCHAS, 2.5, VCHERA)  # а GPT из журнала — точный, его показываем
    assert '• GPT (Astra и Luna) — 2,50' in t2 and 'ещё не досчитал сегодняшний день' not in t2
    t3 = CZ.ekran_segodnya(dict(R, segodnya={}, oshibka='расходы не читаются (код 429)'), SEJCHAS, None, VCHERA)
    assert 'Azure ещё не досчитал: расходы не читаются (код 429)' in t3


def test_chastichno_azure_pishem_chego_net():
    seg = {k: v for k, v in SEGODNYA.items() if k != 'Storage'}        # «хранилище» вчера было 2,32, а сегодня строки ещё нет
    t = CZ.ekran_segodnya(dict(R, segodnya=seg), SEJCHAS, 14.61, VCHERA)
    assert 'Azure ещё не досчитал: хранилище (вчера были, сегодня строк пока нет)' in t
    assert 'прошли пока только 2' in t
    assert '1,16' not in t


def test_prognoz_temp_i_vchera():
    p = CZ.prognoz(SEJCHAS, {'Virtual Machines': 12.1, 'Foundry Tools': 0.5}, {'Storage': 2.4, 'Container Registry': 1.0, 'Virtual Machines': 24.0})
    assert round(p['машины (cpu1 и др.)']['itog'], 2) == 24.2 and p['машины (cpu1 и др.)']['sposob'] == 'temp'      # 12,10 за 12 ч → 24,20, вчера 24,00: темп выше
    assert round(p['чтение листов и ИИ-инструменты']['itog'], 2) == 1.0                                              # 0,50 за 12 ч → 1,00, вчера не было: порога не наберёт
    assert round(p['хранилище']['itog'], 2) == 2.4 and p['хранилище']['sposob'] == 'vchera'                          # счёт пуст: вчерашний полный день 2,40
    vecher = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)
    p2 = CZ.prognoz(vecher, {'Storage': 1.0}, {'Storage': 1.0})
    assert round(p2['хранилище']['itog'], 2) == 1.33 and p2['хранилище']['itog'] >= CZ.POROG_USD                      # 1,00 за 18 ч → 1,33
    utro = datetime(2026, 12, 28, 0, 5, tzinfo=timezone.utc)
    assert CZ.prognoz(utro, {'Storage': 0.01}, {})['хранилище']['itog'] < 1                                           # час не меньше 1: в 00:05 не делим на 0,08


def test_slovo_servis():
    assert [CZ.slovo_servis(n) for n in (0, 1, 2, 4, 5, 11, 12, 21)] == ['сервисов', 'сервис', 'сервиса', 'сервиса', 'сервисов', 'сервисов', 'сервисов', 'сервис']


def test_gpt_za_den_iz_zhurnala(tmp_path):
    f = tmp_path / 'rashod.tsv'
    f.write_text('\n'.join([
        '2026-12-28T09:00:00\tgpt\tastra\t1000\t0\t200\t0.50\tвопрос\tответ',
        '2026-12-28T10:00:00\tgpt\tluna\t500\t100\t100\t0.25\t\t',
        '2026-12-28T11:00:00\tgpt\tastra\t\t\t\t0.90\tтокены не записаны\t',      # без токенов: в сумму не входит
        '2026-12-28T11:30:00\tvm-cpu\td8\t\t\t\t3.00\t\t',                         # другой сервис
        '2026-12-27T23:00:00\tgpt\tastra\t900\t0\t90\t7.00\t\t', '']), encoding='utf-8')
    assert CZ.gpt_za_den(str(f), date(2026, 12, 28)) == 0.75
    assert CZ.gpt_za_den(str(f), date(2026, 12, 29)) == 0.0              # журнал есть, вызовов в тот день не было — настоящий ноль
    assert CZ.gpt_za_den(str(tmp_path / 'net.tsv'), date(2026, 12, 28)) is None   # журнала нет — «не знаем», а не 0


# ── 📊 Статистика ───────────────────────────────────────────────────────────────────────────────────────────────────
def _tablica():
    t = {}
    for d in range(21, 27):
        t[f'2026-12-{d}'] = {'Virtual Machines': 3.0, 'Foundry Models': 0.1 if d < 23 else 2.0, 'Storage': 1.0, 'Key Vault': 0.0}
    t['2026-12-27'] = {'Virtual Machines': 24.2144, 'Foundry Models': 29.2223, 'Storage': 2.3206, 'Key Vault': 0.0, 'Container Registry': 1.1544}
    return t


def test_statistika_nedelya_mesyac_porog():
    t = CZ.ekran_statistiki(_tablica(), SEJCHAS)
    print('\n--- «📊 Статистика» как увидит владелец ---\n' + t)
    assert t.startswith('Статистика на 28.12 12:00, в долларах')
    nedelya = t.split('За неделю')[1].split('За месяц')[0]
    assert '(21.12–27.12, 7 дн.)' in nedelya
    vsego_nedelya = sum(v for d, sl in _tablica().items() if '2026-12-21' <= d <= '2026-12-27' for v in sl.values())
    assert f'(21.12–27.12, 7 дн.) — всего {CZ.den_dolly(vsego_nedelya)} долл.' in nedelya          # TG 608: общая сумма в заголовке, расшифровка ниже
    assert nedelya.index('— всего') < nedelya.index('машины (cpu1 и др.)')
    assert nedelya.index('машины (cpu1 и др.) — 42,21') < nedelya.index('GPT (Astra и Luna) — 37,42') < nedelya.index('хранилище — 8,32') < nedelya.index('образы (реестр) — 1,15')
    assert 'ключи — 0' in nedelya
    assert '(с 21.12 по 27.12, 7 дн.)' in t.split('За месяц')[1]
    assert '21.12 — 1, 22.12 — 1, 23.12 — 2, 24.12 — 2, 25.12 — 2, 26.12 — 2, 27.12 — 3' in t       # сервисов ≥ 1,3 по дням
    ryady = t.split('Сколько дней подряд')[1]
    assert '• машины (cpu1 и др.) — 7' in ryady and '• GPT (Astra и Luna) — 5' in ryady and '• хранилище — 1' in ryady
    assert 'ключи, образы (реестр) — 0' in ryady                                                      # у «образов» вчера 1,15 < 1,3: порог не пройден
    assert '1,3 долл. ≈ 1 фунт' in t


def test_statistika_summa_zhirnoj_pervoj_u_kazhdogo_perioda():
    """Владелец TG 708 (29.12): у каждого периода (вчера, неделя, месяц) общая сумма жирной первой строкой, расшифровка ниже; месяц, равный неделе, — честная пометка."""
    t = CZ.ekran_statistiki(_tablica(), SEJCHAS)
    stroki = t.split('\n')
    zhirnye = [x for x in stroki if x.startswith('**') and x.endswith('**') or x.startswith('**') and ' долл.**' in x]
    assert [x.split(' (')[0] for x in zhirnye] == ['**Вчера', '**За неделю', '**За месяц']
    vch = sum(_tablica()['2026-12-27'].values())
    assert f'**Вчера (27.12) — всего {CZ.den_dolly(vch)} долл.**' in stroki
    assert stroki[stroki.index(f'**Вчера (27.12) — всего {CZ.den_dolly(vch)} долл.**') + 1].startswith('• ')     # расшифровка сразу под суммой
    h = CZ.v_html(t)
    assert h.count('<b>') == 3 and h.count('</b>') == 3 and '**' not in h
    assert 'Расшифровка та же, что за неделю' in t                                                           # месяц = неделя: не дублируем список
    assert CZ.v_html('<**x**>') == '&lt;<b>x</b>&gt;'


def test_statistika_mesyac_nepolnyj_govorit_pochemu():
    t = {'2026-12-21': {'Storage': 0.0}, '2026-12-22': {'Storage': 0.004}, '2026-12-23': {'Storage': 1.0}}
    m = CZ.ekran_statistiki(t, SEJCHAS).split('За месяц')[1].split('\n')[0]
    assert 'таблица начинается с 21.12, раньше цифр нет' in m and '21.12 — 0' in m
    t['2026-12-01'] = {'Storage': 5.0}
    m2 = CZ.ekran_statistiki(t, SEJCHAS).split('За месяц')[1].split('\n')[0]
    assert 'таблица начинается' not in m2                                                                     # таблица с 1-го числа — оговорки нет


def test_statistika_net_tablicy_i_podrobnee():
    assert CZ.ekran_statistiki({}, SEJCHAS).startswith('Статистики пока нет')
    p = CZ.podrobnee_statistiki(_tablica())
    assert 'Считаем по 1,3 везде' in p and '21.12–27.12' in p and 'CostUSD' in p


def test_seriya_rvetsya_na_dne_bez_stroki():
    pd = {'2026-12-25': {'a': 5.0}, '2026-12-26': {'b': 5.0}, '2026-12-27': {'a': 5.0}}
    assert CZ.seriya(pd, 'a', '2026-12-27', 1.3) == 1                  # 26-го у «a» строки нет = 0: серия оборвалась
    assert CZ.seriya(pd, 'a', '2026-12-25', 1.3) == 1


def test_podrobnee_dopolnyaet_otchet_formuloj():
    t = CZ.podrobnee_segodnya(R, SEJCHAS, 14.61, VCHERA, 'Работает: 1, из них GPU: 1')
    assert t.startswith('Работает: 1, из них GPU: 1') and '— Как считали —' in t
    assert 'набрано сегодня + темп × часов до полуночи по Лондону' in t and '1,3 долл. ≈ 1 фунт' in t
    assert 'GPT: в журнале 14,61, у Azure за сегодня 3' in t


def test_v_html_ekraniruet():
    assert CZ.v_html('a < b & c') == 'a &lt; b &amp; c'


def test_prognoz_vchera_vyshe_tempa_schitaetsya():
    """Счёт опаздывает: к 12:00 набрано 0,30 (темп дал бы 0,60), а вчера было 1,70 — итог 1,70, сервис считается в прогнозе (директор, 28.12)."""
    p = CZ.prognoz(SEJCHAS, {'Storage': 0.30}, {'Storage': 1.70})
    assert p['хранилище'] == {'seichas': 0.3, 'itog': 1.7, 'sposob': 'vchera'}
    t = CZ.ekran_segodnya(dict(R, segodnya={'Storage': 0.30}), SEJCHAS, None, {'Storage': 1.70})
    assert 'наберут 1 сервис из 10' in t
    assert 'по вчерашнему (выше темпа)' in CZ.podrobnee_segodnya(dict(R, segodnya={'Storage': 0.30}), SEJCHAS, None, {'Storage': 1.70}, 'x')
    assert CZ.prognoz(SEJCHAS, {'Storage': 0.30}, {'Storage': 0.20})['хранилище']['sposob'] == 'temp'   # вчера меньше темпа — берём темп
