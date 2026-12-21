"""Лимиты русского входа `ruapi.*` в сервисе кадров (Z101-Г, Astra v3.6 § 6.2 и v3.7 В4): общий потолок имени проверяется ДО создания индивидуального счётчика,
число индивидуальных счётчиков ограничено без прохода по всему словарю, опрос `/job` с русского входа имеет свой лимит (по коду посетителя + потолок имени),
у прямого api и основного имени поведение прежнее. Ручки — на настоящем HTTP-сервере, рендера и платных вызовов нет."""

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import draft_guard as G  # noqa: E402

RU = 'ruapi.rem-lab.online'
ENTRY = '193.187.96.6'


def hdr(vid=None, host=RU, ip=ENTRY):
    h = {'X-Forwarded-For': ip, 'Host': host}
    if vid:
        h['X-Visitor-Id'] = vid
    return h


def code(i: int) -> str:
    return f'{i:032x}'


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    G._IP_HITS.clear()
    getattr(G, '_PINNED', {}).clear()
    yield
    G._IP_HITS.clear()
    getattr(G, '_PINNED', {}).clear()


def test_obshchij_potolok_proveryaetsya_do_individualnogo_schyotchika(monkeypatch):
    monkeypatch.setitem(G.IP_LIMITS, 'share', (2, 600))
    monkeypatch.setenv('RUAPI_NAME_FACTOR', '3')                       # потолок имени: 2 × 3 = 6
    t = 1_000_000.0
    ok = [G.limit_allowed(hdr(code(i)), 'share', t + i) for i in range(6)]
    assert all(ok)
    n = len(G._IP_HITS)
    for i in range(100, 400):                                            # потолок исчерпан: поток выдуманных кодов
        assert not G.limit_allowed(hdr(code(i)), 'share', t + 10)
    assert len(G._IP_HITS) == n                                          # ни одного нового индивидуального счётчика
    assert not any(k[1] == f'ru:v:{code(100)}' for k in G._IP_HITS)


def test_otkaz_individualnogo_ne_tratit_potolok(monkeypatch):
    monkeypatch.setitem(G.IP_LIMITS, 'share', (2, 600))
    monkeypatch.setenv('RUAPI_NAME_FACTOR', '20')
    t = 1_000_000.0
    assert G.limit_allowed(hdr(code(1)), 'share', t) and G.limit_allowed(hdr(code(1)), 'share', t + 1)
    for i in range(10):
        assert not G.limit_allowed(hdr(code(1)), 'share', t + 2 + i)    # свой лимит исчерпан
    assert len(G._PINNED[('share', 'ru-agg:' + RU)]) == 2               # отказанные потолок не считал


def test_chislo_individualnykh_schyotchikov_ogranicheno_obshchie_ne_vytesnyayutsya(monkeypatch):
    monkeypatch.setattr(G, 'IP_KEYS_MAX', 50, raising=False)
    monkeypatch.setitem(G.IP_LIMITS, 'share', (1000, 600))
    t = 1_000_000.0
    assert G.limit_allowed(hdr(), 'share', t)                            # общая корзина без кода → закреплена
    for i in range(500):
        assert G.limit_allowed(hdr(code(i)), 'share', t + 1)
    for i in range(500):
        assert G.ip_allowed(f'9.9.{i // 250}.{i % 250}', 'share', t + 1)
    assert len(G._IP_HITS) <= 50
    assert ('share', 'ru:none') in G._PINNED and ('share', 'ru-agg:' + RU) in G._PINNED


def test_vytesnenie_bez_prokhoda_po_slovaryu(monkeypatch):
    """Раньше при >5000 ключей КАЖДЫЙ вызов проходил весь словарь. Теперь за вызов — одна запись и не больше одного вытеснения."""
    monkeypatch.setattr(G, 'IP_KEYS_MAX', 100, raising=False)

    class Spy(dict):
        reads = 0

        def items(self):
            Spy.reads += 1
            return super().items()

        def __iter__(self):
            Spy.reads += 1
            return super().__iter__()
    spy = Spy()
    monkeypatch.setattr(G, '_IP_HITS', spy)
    monkeypatch.setitem(G.IP_LIMITS, 'share', (1000, 600))
    for i in range(1000):
        G.ip_allowed(f'k{i}', 'share', 1_000_000.0 + i)
    assert len(spy) <= 100
    assert Spy.reads <= 1000                                             # не больше одного обращения к итератору на вызов (вытеснение самого давнего), не O(n) на вызов


def test_priamoj_api_i_osnovnoe_imya_po_adresu_kak_ranshe(monkeypatch):
    monkeypatch.setitem(G.IP_LIMITS, 'share', (2, 600))
    t = 1_000_000.0
    h = {'X-Forwarded-For': '5.5.5.5', 'Host': 'api.rem-lab.online', 'X-Visitor-Id': code(1)}
    assert [G.limit_allowed(h, 'share', t + i) for i in range(3)] == [True, True, False]   # код посетителя не действует
    assert G.limit_allowed({**h, 'X-Forwarded-For': '6.6.6.6'}, 'share', t)
    assert not G._PINNED


# ───────── опрос /job ─────────

@pytest.fixture()
def svc(tmp_path, monkeypatch):
    import draft_service as S
    monkeypatch.setattr(S, 'JOBS', S.JobStore(str(tmp_path / 'jobs.json')))
    monkeypatch.setattr(S.H, '_cycles_job', lambda self, jid: None)
    monkeypatch.setitem(G.IP_LIMITS, 'job', (5, 60))
    monkeypatch.setenv('RUAPI_NAME_FACTOR', '2')                        # потолок имени: 5 × 2 = 10
    srv = ThreadingHTTPServer(('127.0.0.1', 0), S.H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{srv.server_address[1]}'

    def get(headers):
        req = urllib.request.Request(base + '/job?id=nojob', headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read()), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), e.headers
    yield get
    srv.shutdown()


def test_opros_job_s_ruapi_svoj_limit_po_kodu_posetitelya(svc):
    a, b = code(1), code(2)
    res = [svc(hdr(a))[0] for _ in range(6)]
    assert res == [404, 404, 404, 404, 404, 429]                         # 404 «нет задания» — опрос дошёл; шестой — отказ
    st, body, h = svc(hdr(a))
    assert st == 429 and body['code'] == 'job_rate' and h['Retry-After'] == '15'
    assert svc(hdr(b))[0] == 404                                         # другой посетитель за тем же адресом входа — свой счёт


def test_opros_job_obshchij_potolok_imeni_i_korzina_bez_koda(svc):
    got = [svc(hdr(code(100 + i)))[0] for i in range(14)]                # разные коды: каждый свой, но потолок имени 10
    assert got.count(404) == 10 and got.count(429) == 4
    G._IP_HITS.clear()
    getattr(G, '_PINNED', {}).clear()
    none = [svc(hdr())[0] for _ in range(30)]                            # без кода — общая корзина ×5 = 25
    assert none.count(404) == 10                                         # упёрлась в потолок имени раньше: 10
    assert none.count(429) == 20


def test_opros_job_priamoj_api_bez_izmenenij(svc):
    for _ in range(40):                                                  # у прямого api лимита опроса не было и нет
        assert svc({'X-Forwarded-For': '5.5.5.5', 'Host': 'api.rem-lab.online', 'X-Visitor-Id': code(1)})[0] == 404
    assert svc({'X-Forwarded-For': '5.5.5.5', 'Host': 'remont-lab.online'})[0] == 404
    assert svc({'Host': 'ruapi.rem-lab.online'})[0] == 404               # внутренний вызов без адреса — без счёта
