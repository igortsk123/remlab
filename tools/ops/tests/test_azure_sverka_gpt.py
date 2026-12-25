"""Z113 (слово владельца 25.12, TG 5660 «мы должны сами уметь считать расход»; ❓132): суточная сверка расхода GPT — наш расчёт (метрики Azure Monitor × цены сторожа)
против счёта Azure за закрытый день. Сошлось — только в «Историю»; не сошлось больше чем на 10 % — К3 владельцу в чат (без денег: бот ничего не считает, TG 5578)."""
import os
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'storozh'))
from test_azure_storozh_boevoj import ASTRA, AZ, GPT_ID, OBL, T0, gpt_stend, s  # noqa: E402,F401
import remlab_guard as G  # noqa: E402

DEN = '2026-12-21'                                                                                  # T0 = 23.12 12:00 UTC; сверяем позавчера
ST_24_12 = {ASTRA: (801_832, 6_419, 575_522, 226_199)}                                              # токены суток 24.12: вход, выход, чтение кэша, запись в кэш
NASH = 111 * 8 / 1e6 + 575_522 * 0.4 / 1e6 + 226_199 * 10 / 1e6 + 6_419 * 40 / 1e6                   # 2,7516 долл.


def stend(s, schet, valyuta='USD', tokeny=None, den=20261221, **kw):
    gpt_stend(s, tokeny or ST_24_12, **kw)
    s.fa.valyuta = valyuta
    s.fa.koshty = [(schet, 'Foundry Models', 'gpt-6.3-astra Inp', den)]


def chat(s):
    return [t for t in s.outbox() if 'не сходится со счётом' in t]


def zhurnal_sverki(s):
    return [z for z in s.zhurnal() if 'сверка GPT' in z]


def kosty_za_sutki(s):
    return len([1 for m, u in s.fa.vyzovy if m == 'POST' and 'CostManagement/query' in u])


def test_soshlos_tolko_istoriya_i_den_pozavchera(s):
    stend(s, 2.68)
    s.tik('boevoj')
    z = zhurnal_sverki(s)
    assert len(z) == 1 and f'за {DEN}' in z[0] and 'сходится' in z[0] and 'НЕ' not in z[0] and 'расчёт сторожа 2.75 долл., счёт Azure 2.68 долл.' in z[0]
    assert chat(s) == [] and s.fa.zapisi() == []
    assert any(f'timespan={DEN}T00:00:00Z/2026-12-22T00:00:00Z' in p for p in s.fa.metriki_zaprosy)   # метрики за позавчерашние сутки, а не за вчера


def test_раз_в_сутки_второй_тик_и_следующий_час_не_читают_снова(s):
    stend(s, 2.68)
    s.tik('boevoj')
    n = kosty_za_sutki(s)
    zapr = len(s.fa.metriki_zaprosy)
    s.tik('boevoj', T0 + timedelta(minutes=1))
    s.tik('boevoj', T0 + timedelta(hours=3))
    assert len([p for p in s.fa.metriki_zaprosy if f'timespan={DEN}' in p]) == 1 and len(zhurnal_sverki(s)) == 1
    assert zapr >= 1 and n >= 1
    s.tik('boevoj', T0 + timedelta(days=1))                                                      # следующие сутки — новый день (22.12)
    assert any('за 2026-12-22' in z for z in zhurnal_sverki(s))


@pytest.mark.parametrize('schet, k3', [(NASH * 0.92, False), (NASH * 0.88, True), (NASH * 1.08, False), (NASH * 1.12, True), (0.0, True),
                                      (NASH * 0.905, True), (NASH * 1.105, False)])      # у границы: 10,5 % счёта — К3; 9,5 % счёта — тихо (счёт — знаменатель)   # доли счёта: 8,7 % — тихо, 13,6 % — К3
def test_predel_10_procentov_k3_v_chat_bez_deneg(s, schet, k3):
    stend(s, schet)
    s.tik('boevoj')
    assert bool(chat(s)) == k3
    assert ('НЕ СХОДИТСЯ' in zhurnal_sverki(s)[0]) == k3
    for t in chat(s):
        assert 'долл' not in t and not any(ch.isdigit() and ch not in '0123456789' for ch in t)   # в чат денег нет
        assert '21.12' in t and 'потолок GPT' in t


def test_k3_сверки_идёт_и_в_режиме_чтения(s):
    stend(s, 1.0)
    s.tik('chitat')
    assert len(chat(s)) == 1 and s.fa.zapisi() == []


def test_копейки_не_тревожат_даже_при_большом_проценте(s):
    stend(s, 0.01, tokeny={ASTRA: (10_000, 0)})                                                  # 0,08 против 0,01: 88 %, но разница 0,07 долл. < 0,10
    s.tik('boevoj')
    assert chat(s) == [] and 'сходится' in zhurnal_sverki(s)[0]


def test_до_12_utc_ничего_не_читаем(s):
    stend(s, 1.0)
    s.tik('boevoj', T0 - timedelta(hours=2))
    assert zhurnal_sverki(s) == [] and chat(s) == [] and kosty_za_sutki(s) == 0
    assert not any(f'timespan={DEN}' in p for p in s.fa.metriki_zaprosy)


def test_азур_не_прочитался_история_повтор_через_30_минут_без_к3(s):
    stend(s, 2.68)
    s.fa.koshty_kod = 429
    s.tik('boevoj')
    z = zhurnal_sverki(s)
    assert len(z) == 1 and 'не удалась' in z[0] and chat(s) == []
    s.tik('boevoj', T0 + timedelta(minutes=29))
    assert len(zhurnal_sverki(s)) == 1                                                           # раньше 30 минут не повторяем
    s.fa.koshty_kod = None
    s.tik('boevoj', T0 + timedelta(minutes=31))
    z = zhurnal_sverki(s)
    assert len(z) == 2 and 'сходится' in z[1] and chat(s) == []


def test_счёт_в_фунтах_пересчитывается_по_курсу_порогов(s):
    stend(s, 2.095, valyuta='GBP', porogi={'kurs_gbp': 1.2775})                                  # 2,095 £ × 1,2775 = 2,676 долл.
    s.tik('boevoj')
    assert chat(s) == [] and 'счёт Azure 2.68 долл.' in zhurnal_sverki(s)[0]


def test_счёт_за_день_берёт_только_gpt_и_только_этот_день():
    class Az:
        def zapros_chtenie(self, put, telo):
            assert telo['timePeriod'] == {'from': '2026-12-21T00:00:00Z', 'to': '2026-12-21T23:59:59Z'}
            rows = [[2.0, 20261221, 'Foundry Models', 'x', 'USD'], [0.5, 20261221, 'Azure OpenAI', 'y', 'USD'],
                    [7.0, 20261221, 'Virtual Machines', 'D8as v5', 'USD'], [9.0, 20261220, 'Foundry Models', 'x', 'USD']]
            return dict(properties=dict(columns=[dict(name=n) for n in ('Cost', 'UsageDate', 'ServiceName', 'Meter', 'Currency')], rows=rows))
    assert AZ.schet_gpt_za_den(Az(), OBL, date(2026, 12, 21)) == pytest.approx(2.5)


def test_несколько_валют_в_счёте_за_день_это_ошибка_а_не_сумма():
    class Az:
        def zapros_chtenie(self, put, telo):
            return dict(properties=dict(columns=[dict(name=n) for n in ('Cost', 'UsageDate', 'ServiceName', 'Meter', 'Currency')],
                                        rows=[[1.0, 20261221, 'Foundry Models', 'x', 'USD'], [1.0, 20261221, 'Foundry Models', 'x', 'GBP']]))
    with pytest.raises(AZ.Oshibka):
        AZ.schet_gpt_za_den(Az(), OBL, date(2026, 12, 21))
