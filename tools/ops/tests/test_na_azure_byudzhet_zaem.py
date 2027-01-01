"""Z4243 · заём ядер между пулами бюджета cpu1 (na_azure_byudzhet.py, Z3949).
Свободные ядра ЧУЖОГО пула отдаются взаймы голове очереди другого класса, пока хозяин не пришёл; идущее не трогаем, вытесняются только новые заёмы.
Бюджеты в тестах малые (prepush 8 · priemka 4 · rezerv 4), события ждём с потолком, а не паузой (cpu1 под нагрузкой)."""
import json
import os
import sys
import threading
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import na_azure_byudzhet as B  # noqa: E402

POTOLOK = 60


@pytest.fixture(autouse=True)
def sreda(tmp_path, monkeypatch):
    monkeypatch.setenv('NA_AZURE_BYUDZHET', str(tmp_path / 'byudzhet'))
    monkeypatch.setenv('NA_AZURE_ZHURNAL', str(tmp_path / 'zhurnal.jsonl'))
    monkeypatch.setenv('NA_AZURE_POLL_S', '0.02')
    monkeypatch.setenv('NA_AZURE_MSG_S', '100')
    monkeypatch.setenv('NA_AZURE_BYUDZHET_PREPUSH', '8')
    monkeypatch.setenv('NA_AZURE_BYUDZHET_PRIEMKA', '4')
    monkeypatch.setenv('NA_AZURE_BYUDZHET_REZERV', '4')
    for k in ('NA_AZURE_CPU', 'NA_AZURE_KLASS', 'NA_AZURE_PREPUSH', 'NA_AZURE_BEZ_BYUDZHETA', 'NA_AZURE_WAIT', 'NA_AZURE_ZAEM', 'NA_AZURE_YADER'):
        monkeypatch.delenv(k, raising=False)
    yield


@pytest.fixture
def derzhateli():
    spisok = []
    yield spisok
    for d in spisok:
        d.otpustit()


def vzyat(spisok, pul, cpu, okno='r7', zhdat=POTOLOK):
    d = B.vzyat(okno, f'pytest {pul}', pul, cpu, zhdat, vyvod=open(os.devnull, 'w'))
    if d:
        spisok.append(d)
    return d


def zapolnit(spisok, pul, cpu):
    """занять весь свой пул `pul` (в т.ч. на случай, если заём недоступен)"""
    d = vzyat(spisok, pul, cpu, okno='zapoln')
    assert d is not None and d.zaem_u is None
    return d


def bilet(pul):
    """чужой ждущий в очереди пула: билет с живым pid (наш), как у настоящего ждущего прогона"""
    put = os.path.join(B.papka(), 'ochered', f'{time.time_ns():020d}-{os.getpid()}-{pul}.json')
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        json.dump({'okno': 'hozyain', 't': time.time(), 'komanda': 'x', 'pid': os.getpid(), 'cpu': 2}, f)
    return put


def snyat_bilet(put):
    os.unlink(put)


def zhurnal(tmp_path):
    p = tmp_path / 'zhurnal.jsonl'
    return [json.loads(ln) for ln in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def test_zaem_idet_kogda_hozyain_pust(derzhateli, tmp_path):
    zapolnit(derzhateli, 'rezerv', 4)
    d = vzyat(derzhateli, 'rezerv', 2, okno='r9', zhdat=5)
    assert d is not None and d.zaem_u == 'prepush'                      # у самого свободного пула (8 > 4)
    assert B.ispolzovano('prepush') == 2 and B.vzaimy('prepush') == 2   # учёт — в пуле ХОЗЯИНА
    assert B.ispolzovano('rezerv') == 4 and B.vzaimy('rezerv') == 0     # в пуле заёмщика — как было
    assert d.put.endswith('-prepush.json') and json.load(open(d.put))['klass'] == 'rezerv' and json.load(open(d.put))['zaem_u'] == 'prepush'
    z = [x for x in zhurnal(tmp_path) if x.get('etap') == 'zaem']
    assert len(z) == 1 and z[0]['stroka'] == 'заём: prepush → rezerv, 2 ядер, r9'
    d.otpustit()
    assert B.ispolzovano('prepush') == 0                                # заём вернулся хозяину


def test_bez_nuzhdy_zaem_ne_berut(derzhateli):
    d = vzyat(derzhateli, 'rezerv', 2)                                  # в своём пуле место есть
    assert d.zaem_u is None and B.ispolzovano('rezerv') == 2 and B.ispolzovano('prepush') == 0


def test_zaem_vyklyuchen_env(derzhateli, monkeypatch):
    monkeypatch.setenv('NA_AZURE_ZAEM', '0')
    zapolnit(derzhateli, 'rezerv', 4)
    assert vzyat(derzhateli, 'rezerv', 2, zhdat=0.4) is None


def test_hozyain_zhdet_novyj_zaem_ne_vydayotsya_idushchij_zhiv(derzhateli):
    zapolnit(derzhateli, 'rezerv', 4)
    zaem = vzyat(derzhateli, 'rezerv', 2, okno='r9', zhdat=5)
    assert zaem.zaem_u == 'prepush'
    b = bilet('prepush')                                                # пришёл хозяин и ждёт
    b2 = bilet('priemka')                                               # и у второго чужого пула очередь — иначе заём пошёл бы туда
    try:
        assert vzyat(derzhateli, 'rezerv', 2, okno='r10', zhdat=0.5) is None          # новый заём — нет
    finally:
        snyat_bilet(b)
        snyat_bilet(b2)
    assert zaem.fd >= 0 and os.path.exists(zaem.put) and B.ispolzovano('prepush') == 2   # идущий не убит и не заморожен


def test_prepush_prishel_zhdet_zaemshchikov_potom_beryot_svoyo(derzhateli):
    """пул prepush (8) наполовину отдан взаймы; пришёл prepush на 4+: не вытесняет заёмщиков, ждёт их; новым заёмщикам, пока он ждёт, — отказ"""
    zapolnit(derzhateli, 'rezerv', 4)
    zaemy = [vzyat(derzhateli, 'rezerv', 3, okno='r9', zhdat=5)]
    assert zaemy[0].zaem_u == 'prepush'                                 # 3 из 8 ядер prepush у заёмщика
    b = bilet('priemka')                                                # чтобы prepush не взял сам взаймы у priemka
    try:
        zapolnit(derzhateli, 'prepush', 4)                              # свои 4 prepush → занято 7 из 8
        rez = {}

        def pusk():
            rez['d'] = B.vzyat('c1', 'prepush x', 'prepush', 3, POTOLOK, vyvod=open(os.devnull, 'w'))
        t = threading.Thread(target=pusk)
        t.start()
        for _ in range(POTOLOK * 50):                                   # ждём, пока билет prepush встанет в очередь
            if B._bilety('prepush'):
                break
            time.sleep(0.02)
        assert B._bilety('prepush') and t.is_alive()                    # своего места нет (7+3>8), заём ему не нужен — ждёт
        assert zaemy[0].fd >= 0 and B.vzaimy('prepush') == 3           # заёмщик не вытеснен
        assert vzyat(derzhateli, 'rezerv', 2, okno='r10', zhdat=0.5) is None     # хозяин ждёт → новых заёмов нет
        zaemy[0].otpustit()                                              # заёмщик закончил — ядра вернулись хозяину
        t.join(POTOLOK)
        assert not t.is_alive() and rez['d'] is not None and rez['d'].zaem_u is None and rez['d'].pul == 'prepush'
        derzhateli.append(rez['d'])
    finally:
        snyat_bilet(b)


def test_limit_75_procentov_chuzhogo_puly(derzhateli):
    b = bilet('priemka')                                                # другие хозяева заняты: лимит смотрим на prepush (8 → 6)
    try:
        zapolnit(derzhateli, 'rezerv', 4)
        d1 = vzyat(derzhateli, 'rezerv', 2, okno='a', zhdat=5)
        d2 = vzyat(derzhateli, 'rezerv', 2, okno='b', zhdat=5)
        d3 = vzyat(derzhateli, 'rezerv', 2, okno='c', zhdat=5)
        assert [d.zaem_u for d in (d1, d2, d3)] == ['prepush'] * 3 and B.vzaimy('prepush') == 6          # ровно 75 % — можно
        assert vzyat(derzhateli, 'rezerv', 2, okno='d', zhdat=0.5) is None                                # 6+2 > 6 — нельзя
        assert B.vzaimy('prepush') == 6
    finally:
        snyat_bilet(b)


def test_zaem_tolko_esli_u_hozyaina_svobodno_ne_menshe_nuzhnogo(derzhateli):
    b = bilet('priemka')
    try:
        zapolnit(derzhateli, 'rezerv', 4)
        zapolnit(derzhateli, 'prepush', 6)                              # свободно 2 из 8, а нужно 3
        assert vzyat(derzhateli, 'rezerv', 3, okno='r9', zhdat=0.5) is None
        d = vzyat(derzhateli, 'rezerv', 2, okno='r9', zhdat=5)          # ровно 2 — можно
        assert d is not None and d.zaem_u == 'prepush'
    finally:
        snyat_bilet(b)


def test_obshchij_potolok_yader_minus_zapas(derzhateli, monkeypatch):
    monkeypatch.setenv('NA_AZURE_YADER', '16')                          # 16 − 4 = 12 занять можно всего
    zapolnit(derzhateli, 'rezerv', 4)
    zapolnit(derzhateli, 'priemka', 4)
    zapolnit(derzhateli, 'prepush', 2)                                  # занято 10
    assert vzyat(derzhateli, 'rezerv', 3, okno='r9', zhdat=0.5) is None  # 10 + 3 > 12
    d = vzyat(derzhateli, 'rezerv', 2, okno='r9', zhdat=5)              # 10 + 2 = 12 — можно
    assert d is not None and d.zaem_u == 'prepush'


def test_zaem_na_polnyj_razmer_zaprosa(derzhateli):
    zapolnit(derzhateli, 'rezerv', 4)
    rez = {}
    pervyj = threading.Thread(target=lambda: rez.update(a=B.vzyat('a', 'x', 'rezerv', 4, POTOLOK, vyvod=open(os.devnull, 'w'))))
    # первый занимает голову: ждёт заём 4 (75 % prepush = 6) — получит сразу; второй потом в очереди и тоже получит голову
    pervyj.start()
    pervyj.join(POTOLOK)
    assert rez['a'] is not None and rez['a'].zaem_u == 'prepush'
    derzhateli.append(rez['a'])
    assert B.vzaimy('prepush') == 4


def test_pod_byudzhetom_pishet_stroku_zaima(derzhateli, tmp_path, monkeypatch):
    zapolnit(derzhateli, 'rezerv', 4)
    monkeypatch.setenv('NA_AZURE_CPU', '2')
    kody = []
    assert B.pod_byudzhetom(lambda pref: kody.append(pref) or 0, 'r11', 'pytest tools/ops/tests/test_x.py', vyvod=open(os.devnull, 'w')) == 0
    z = zhurnal(tmp_path)
    assert any(x.get('stroka') == 'заём: prepush → rezerv, 2 ядер, r11' for x in z)
    itog = [x for x in z if x.get('etap') == 'byudzhet' and x.get('kod') == 0]
    assert itog and itog[0]['zaem_u'] == 'prepush' and itog[0]['klass'] == 'rezerv'
    assert B.ispolzovano('prepush') == 0                                # вернулось


def test_status_pokazyvaet_zaem(derzhateli):
    zapolnit(derzhateli, 'rezerv', 4)
    vzyat(derzhateli, 'rezerv', 2, okno='r9', zhdat=5)
    s = B.status()
    assert s['prepush']['zanyato'] == 2 and s['prepush']['vzaimy'] == 2 and s['prepush']['idut'][0]['klass'] == 'rezerv'
    assert s['rezerv']['zanyato'] == 4 and s['rezerv']['vzaimy'] == 0


# ---------- возврат ведущего (директор 01.01 15:40): пулы по умолчанию 32+16+32 = 80 > 64 — общий предел 60 на КАЖДОЕ взятие ----------

def test_potolok_60_derzhitsya_na_obychnom_vzyatii_v_svoyom_pule(derzhateli, monkeypatch):
    """настоящие бюджеты по умолчанию (32/16/32, сумма 80): заём выключен, берём только в своих пулах — больше 60 ядер всего не выдают, хотя в своём пуле место есть"""
    for pul in ('PREPUSH', 'PRIEMKA', 'REZERV'):
        monkeypatch.delenv(f'NA_AZURE_BYUDZHET_{pul}')
    monkeypatch.setenv('NA_AZURE_ZAEM', '0')
    assert [B.byudzhet(p) for p in B.PULY] == [32, 16, 32] and B.potolok() == 60
    zapolnit(derzhateli, 'prepush', 32)
    zapolnit(derzhateli, 'rezerv', 28)                                  # занято ровно 60 — можно
    assert vzyat(derzhateli, 'priemka', 1, okno='p1', zhdat=0.5) is None   # 60 + 1 > 60, хотя в пуле priemka свободно 16
    assert B.ispolzovano('priemka') == 0
    derzhateli[-1].otpustit()                                           # rezerv ушёл — ядра вернулись под общий предел
    d = vzyat(derzhateli, 'priemka', 16, okno='p2', zhdat=5)            # 32 + 16 = 48 ≤ 60
    assert d is not None and d.zaem_u is None and B.ispolzovano('priemka') == 16


def test_potolok_ne_zavisit_ot_vklyucheniya_zaima(derzhateli, monkeypatch):
    monkeypatch.setenv('NA_AZURE_YADER', '16')                          # предел 12; пулы 8 + 4 + 4 = 16
    monkeypatch.setenv('NA_AZURE_ZAEM', '0')
    zapolnit(derzhateli, 'prepush', 8)
    zapolnit(derzhateli, 'rezerv', 3)                                   # занято 11
    assert vzyat(derzhateli, 'priemka', 2, okno='p1', zhdat=0.5) is None    # 11 + 2 > 12
    assert vzyat(derzhateli, 'priemka', 1, okno='p1', zhdat=5) is not None  # 11 + 1 = 12


def test_zapros_bolshe_potolka_srezaetsya_a_ne_zhdyot_vechno(derzhateli, monkeypatch):
    monkeypatch.setenv('NA_AZURE_YADER', '16')
    monkeypatch.setenv('NA_AZURE_BYUDZHET_PREPUSH', '50')               # бюджет пула больше общего предела 12
    d = vzyat(derzhateli, 'prepush', 50, okno='c1', zhdat=5)
    assert d is not None and d.cpu == 12


def test_golova_bez_mesta_beryot_zaem_i_ochered_za_nej_idyot_po_poryadku(derzhateli):
    """голова очереди rezerv (пул полон) берёт заём; за ней ждущие идут ПО ОЧЕРЕДИ (FIFO), никто не остаётся без ядер, пока у хозяина есть ≤ 75 %"""
    zapolnit(derzhateli, 'rezerv', 4)
    hozyaeva = [bilet('prepush'), bilet('priemka')]                     # пока хозяева «ждут», заём не выдают — очередь копится
    rez, potoki = {}, []
    try:
        for imya, cpu in (('a', 3), ('b', 2), ('v', 1)):
            t = threading.Thread(target=lambda i=imya, c=cpu: rez.update({i: B.vzyat(i, 'x', 'rezerv', c, POTOLOK, vyvod=open(os.devnull, 'w'))}))
            t.start()
            potoki.append(t)
            for _ in range(POTOLOK * 50):                               # билет встал в очередь — запускаем следующего (порядок известен)
                if len(B._bilety('rezerv')) == len(potoki):
                    break
                time.sleep(0.02)
            assert len(B._bilety('rezerv')) == len(potoki)
    finally:
        for h in hozyaeva:
            snyat_bilet(h)                                              # хозяева ушли — заём доступен
    for t in potoki:
        t.join(POTOLOK)
    assert all(not t.is_alive() for t in potoki) and all(rez.get(i) is not None for i in 'abv')
    derzhateli.extend(rez.values())
    assert [rez[i].zaem_u for i in 'abv'] == ['prepush', 'prepush', 'priemka']   # все трое — из чужих пулов; берётся самый свободный: после 3+2 у prepush 3, у priemka 4 → третий у priemka
    t0 = [json.load(open(rez[i].put))['t0'] for i in 'abv']
    assert t0 == sorted(t0)                                             # взяли в порядке очереди: a, потом b, потом v
    assert B.vzaimy('prepush') == 5 and B.vzaimy('priemka') == 1 and B.ispolzovano('rezerv') == 4
