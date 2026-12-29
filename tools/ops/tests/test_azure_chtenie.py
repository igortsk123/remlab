"""Z195-Э4 п.2: строка расходов на чтение планов (вызовы, деньги, источник) на экране «📊 Статистика» бота Azure. Без сети и ключей: сервер подменён.
Источник — внутренняя ручка сайта `GET /api/internal/read-spend` (по общему учёту вызовов `read_calls`); бот при нажатии никуда не ходит — читает раздел `chtenie` файла счётчика."""
import json
import os
import sys
from datetime import datetime, timezone

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import chtenie_raskhod as CH  # noqa: E402
import snimok_raskhoda as SN  # noqa: E402
import statistika_ekran as SE  # noqa: E402

T0 = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)
SEKRET = 'internal-token-ne-pechatat'
DANNYE = {'ok': True, 'at': 1788000000, 'hours': 24, 'calls': 12, 'usd': 1.25, 'failed': 2, 'lost': 1, 'paidOff': False, 'paidOffReason': '',
          'bySource': {'api': {'calls': 9, 'usd': 1.25}, 'subscription': {'calls': 3, 'usd': 0}}, 'errors': {'api_no_money': 2}}


class Resp:
    def __init__(self, body, st=200):
        self.body, self.status = json.dumps(body).encode(), st

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


def opener_s(body, seen=None):
    def op(req, timeout=None):
        if seen is not None:
            seen.append((req.full_url, req.get_header('X-internal-token')))
        return Resp(body)
    return op


def vnesh_s(sekciya, at=None):
    return {'at': (T0.timestamp() if at is None else at), 'chtenie': sekciya}


def test_zagruzit_beret_dannye_servera_po_tokenu():
    seen = []
    s = CH.zagruzit('https://remont-lab.online/', SEKRET, opener_s(DANNYE, seen), now=T0.timestamp())
    assert seen == [('https://remont-lab.online/api/internal/read-spend', SEKRET)]
    assert (s['ok'], s['at'], s['calls'], s['usd'], s['api'], s['podpiska']) == (True, T0.timestamp(), 12, 1.25, {'calls': 9, 'usd': 1.25}, {'calls': 3, 'usd': 0})
    assert (s['failed'], s['lost'], s['vykl']) == (2, 1, False)


def test_zagruzit_sboj_servera_chestno_bez_tokena_v_tekste():
    def plokho(req, timeout=None):
        raise OSError('connection refused ' + SEKRET)
    s = CH.zagruzit('https://x', SEKRET, plokho, now=T0.timestamp())
    assert s['ok'] is False and SEKRET not in json.dumps(s, ensure_ascii=False) and s['prichina']
    s2 = CH.zagruzit('https://x', SEKRET, opener_s({'ok': False}), now=T0.timestamp())
    assert s2['ok'] is False


def test_stroka_chislo_vyzovov_dengi_istochnik_sboi():
    s = CH.stroka(vnesh_s(CH.zagruzit('https://x', SEKRET, opener_s(DANNYE), now=T0.timestamp())), T0)
    assert 'за 24 ч' in s and '12 вызовов' in s and 'API 9' in s and 'подписка 3' in s and '≈1,25' in s and 'сбоев 2' in s and 'потеряно 1' in s
    assert 'выключено' not in s


def test_stroka_rubilnik_vyklyuchen_vidno_srazu():
    d = dict(DANNYE, paidOff=True, paidOffReason='нет денег на шлюзе')
    s = CH.stroka(vnesh_s(CH.zagruzit('https://x', SEKRET, opener_s(d), now=T0.timestamp())), T0)
    assert s.startswith('⛔ платное чтение ВЫКЛЮЧЕНО') and 'нет денег на шлюзе' in s


def test_stroka_net_dannyh_ustarelo_oshibka_ne_nuli():
    assert 'нет данных' in CH.stroka(None, T0) and 'нет данных' in CH.stroka({'at': 1}, T0)
    star = CH.zagruzit('https://x', SEKRET, opener_s(DANNYE), now=T0.timestamp() - 3 * 3600)
    assert 'устарели' in CH.stroka(vnesh_s(star, at=T0.timestamp() - 3 * 3600), T0)
    bad = {'ok': False, 'at': T0.timestamp(), 'prichina': 'сайт не ответил'}
    s = CH.stroka(vnesh_s(bad), T0)
    assert 'сайт не ответил' in s and '0 вызовов' not in s                                   # сбой чтения — не «ноль вызовов»


def test_dobavit_pishet_razdel_v_vnesh():
    v = {'at': T0.timestamp(), 'salad': {'ok': True}}
    CH.dobavit(v, 'https://x', SEKRET, opener_s(DANNYE), now=T0.timestamp())
    assert v['salad'] == {'ok': True} and v['chtenie']['calls'] == 12


def test_stroka_na_ekrane_statistika_v_obeih_vetkah():
    v = vnesh_s(CH.zagruzit('https://x', SEKRET, opener_s(DANNYE), now=T0.timestamp()))
    net_snimka = SE.ekran(None, T0, v)
    assert 'API чтения —' in net_snimka and '12 вызовов' in net_snimka
    s_snimkom = SE.ekran(SN.sobrat(None, {'2026-12-28': {'Foundry Models': 3.0}}, [], {'2026-12-28': 1.0}, T0), T0, v)
    assert 'API чтения —' in s_snimkom and '12 вызовов' in s_snimkom
    bez = SE.ekran(SN.sobrat(None, {'2026-12-28': {'Foundry Models': 3.0}}, [], {'2026-12-28': 1.0}, T0), T0, {'at': T0.timestamp()})
    assert 'API чтения — нет данных' in bez
