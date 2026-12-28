"""Экран «Что запущено» при ответе Azure 429 (Z172, директор 28.12): повтор с паузой ≤20 с → кэш последнего удачного чтения → строки den_servis.json за сегодня
→ честное «Azure ещё не досчитал». Без живых вызовов."""
import json
import os
import sys
from datetime import datetime, timezone

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import chto_zapushcheno as CZ  # noqa: E402

SEJCHAS = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
POZZHE = datetime(2026, 12, 28, 12, 30, tzinfo=timezone.utc)
VCHERA = {'Foundry Models': 29.2223, 'Virtual Machines': 24.2144, 'Storage': 2.3206, 'Foundry Tools': 1.89}
HOROSHO = {'segodnya': {'Virtual Machines': 12.1, 'Storage': 1.16, 'Foundry Tools': 0.5}, 'mesyac': 99.0, 'po_resursam': {}, 'valyuta': 'USD', 'oshibka': None}
PLOHO = {'segodnya': {}, 'mesyac': 0.0, 'po_resursam': {}, 'valyuta': 'USD', 'oshibka': 'расходы не читаются (код 429)'}


class Chasy:
    def __init__(self):
        self.t = 0.0
        self.pauzy = []

    def spat(self, s):
        self.pauzy.append(s)
        self.t += s

    def __call__(self):
        return self.t


def test_povtor_429_potom_uspeh():
    ch = Chasy()
    otvety = iter([(429, {}), (429, {}), (200, {'ok': 1})])
    assert CZ.povtor(lambda: next(otvety), ch.spat, ch) == (200, {'ok': 1})
    assert ch.pauzy == [4, 8]


def test_povtor_vsegda_429_ne_dolshe_dvadcati_sekund():
    ch = Chasy()
    n = []
    st, _ = CZ.povtor(lambda: (n.append(1) or (429, {})), ch.spat, ch)
    assert st == 429 and len(n) == 3 and ch.pauzy == [4, 8] and ch.t <= CZ.POVTOR_VSEGO_S
    ch2 = Chasy()
    ch2.t = 0.0
    n2 = []

    def medlenno():
        n2.append(1)
        ch2.t += 9.0           # каждый запрос сам идёт 9 с: после первого пауза 4 → 13, после второго 8 → 30 > 20 — третьей попытки нет
        return 500, {}
    CZ.povtor(medlenno, ch2.spat, ch2)
    assert len(n2) == 2 and ch2.t <= 20 + 9


def test_povtor_ne_povtoryaet_oshibku_prav():
    ch = Chasy()
    n = []
    assert CZ.povtor(lambda: (n.append(1) or (403, {})), ch.spat, ch)[0] == 403 and len(n) == 1 and ch.pauzy == []


class FakeAz:
    def __init__(self, otvety):
        self.otvety = list(otvety)
        self.pauzy = []
        self.vyzovy = 0

    def spat(self, s):
        self.pauzy.append(s)

    def zapros(self, metod, baza, put, telo=None):
        self.vyzovy += 1
        return self.otvety.pop(0) if self.otvety else (429, {})


def test_rashody_povtoryaet_429_i_beret_otvet():
    d = {'properties': {'columns': [{'name': 'CostUSD'}, {'name': 'ServiceName'}, {'name': 'UsageDate'}], 'rows': [[2.5, 'Storage', 20261228]]}}
    az = FakeAz([(429, {}), (200, d), (200, {'properties': {'columns': [], 'rows': []}})])
    r = CZ.rashody(az, '/subscriptions/x', SEJCHAS)
    assert r['oshibka'] is None and r['segodnya'] == {'Storage': 2.5} and az.pauzy == [4]


def test_rashody_vsegda_429_daet_oshibku_posle_treh():
    az = FakeAz([])
    r = CZ.rashody(az, '/subscriptions/x', SEJCHAS)
    assert r['oshibka'] == 'расходы не читаются (код 429)' and az.vyzovy == 3 and az.pauzy == [4, 8]


def test_rashody_resursy_ne_otvetili_ne_valit_ekran():
    d = {'properties': {'columns': [{'name': 'CostUSD'}, {'name': 'ServiceName'}, {'name': 'UsageDate'}], 'rows': [[2.5, 'Storage', 20261228]]}}
    az = FakeAz([(200, d), (429, {}), (429, {}), (429, {})])
    r = CZ.rashody(az, '/subscriptions/x', SEJCHAS)
    assert r['oshibka'] is None and r['segodnya'] == {'Storage': 2.5} and r['resursy_ne_otvetili'] == 429


def _prognat(monkeypatch, tmp_path, r, sejchas, tabl=None, tv=None, kesh=True):
    monkeypatch.setattr(CZ, 'resursy', lambda az, sub: [])
    monkeypatch.setattr(CZ, 'dochitat', lambda az, rs, sub, sejchas: [])
    monkeypatch.setattr(CZ, 'rashody', lambda az, oblast, sejchas: r)
    return CZ.ekran_i_podrobnee(None, 'sub', 'подписка', '/subscriptions/x', sejchas, 14.61, VCHERA, str(tmp_path / 'kesh.json') if kesh else None, tabl, tv)


def test_429_pokazyvaet_kesh_s_pometkoj(monkeypatch, tmp_path):
    ekr0, _ = _prognat(monkeypatch, tmp_path, HOROSHO, SEJCHAS)
    assert ekr0.startswith('28.12 — по нашему счёту на 12:00')
    assert oct(os.stat(tmp_path / 'kesh.json').st_mode & 0o777) == '0o600'
    ekr, podr = _prognat(monkeypatch, tmp_path, PLOHO, POZZHE)
    print('\n--- 429 → кэш ---\n' + ekr)
    assert ekr.splitlines()[0] == '28.12 — счёт Azure на 12:00 (сейчас не ответил), в долларах'
    assert '• машины (cpu1 и др.) — 12,10' in ekr and '• хранилище — 1,16' in ekr and '• GPT (Astra и Luna) — 14,61' in ekr
    assert 'Azure ещё не досчитал: расходы' not in ekr and 'код 429' not in ekr
    assert 'прошли пока только 2' in ekr
    assert 'Azure сейчас не ответил (расходы не читаются (код 429))' in podr and 'кэш бота' in podr and 'снятые в 12:00' in podr


def test_kesh_vcherashnij_ne_podstavlyaetsya(monkeypatch, tmp_path):
    _prognat(monkeypatch, tmp_path, HOROSHO, SEJCHAS)
    zavtra = datetime(2026, 12, 29, 9, 0, tzinfo=timezone.utc)
    ekr, _ = _prognat(monkeypatch, tmp_path, PLOHO, zavtra)
    assert 'сейчас не ответил' not in ekr and 'Azure ещё не досчитал: расходы не читаются (код 429)' in ekr


def test_429_net_kesha_berem_tablicu_za_segodnya(monkeypatch, tmp_path):
    tabl = {'2026-12-28': {'Virtual Machines': 8.0, 'Storage': 1.4}}
    ekr, podr = _prognat(monkeypatch, tmp_path, PLOHO, POZZHE, tabl, '11:40')
    print('\n--- 429 → таблица ---\n' + ekr)
    assert ekr.splitlines()[0] == '28.12 — счёт Azure на 11:40 (сейчас не ответил), в долларах'
    assert '• машины (cpu1 и др.) — 8' in ekr and '• хранилище — 1,40' in ekr
    assert 'таблица ступени (den_servis.json)' in podr


def test_429_ni_kesha_ni_tablicy_chestno(monkeypatch, tmp_path):
    ekr, _ = _prognat(monkeypatch, tmp_path, PLOHO, POZZHE, {'2026-12-27': VCHERA}, '11:40')
    assert 'Azure ещё не досчитал: расходы не читаются (код 429)' in ekr and 'сейчас не ответил' not in ekr
    assert '• GPT (Astra и Luna) — 14,61' in ekr          # журнал GPT свой, он от Azure не зависит


def test_kesh_pustoj_ili_s_oshibkoj_ne_pishem(tmp_path):
    p = str(tmp_path / 'k.json')
    CZ.kesh_zapisat(p, PLOHO, SEJCHAS)
    CZ.kesh_zapisat(p, dict(HOROSHO, segodnya={}), SEJCHAS)
    assert not os.path.exists(p)
    CZ.kesh_zapisat(str(tmp_path / 'net-papki' / 'k.json'), HOROSHO, SEJCHAS)   # папки нет — молча, экран не падает
    assert json.dumps(CZ.kesh_prochitat(p, SEJCHAS)) == 'null'
