#!/usr/bin/env python3
"""Тесты клиента и пробы Clore — на подмене HTTP/ssh, без сети, ключа и денег.

  python3 tools/scout/clore/tests_clore.py
Проверяется: ключ нигде не светится; лимиты и повтор при коде 5; отбор серверов (диск, канал, USD); тело заказа; проба: пустой баланс → create_order НЕ зовётся;
сторож «молчит» (нет running / нет ssh) и потолок денег → cancel_order; успешный вход → cancel; cancel_order вызывается ВСЕГДА, ошибка отмены громкая."""
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..')))
import remlab_tmp  # noqa: E402
import clore_api as CA  # noqa: E402
import clore_proba as CP  # noqa: E402

remlab_tmp.use('tests_clore')
CA.OTMENA_RAZRESHENA = os.path.join(tempfile.mkdtemp(), 'razresheno')          # настоящие файлы директора и журнал отмен тесты не трогают
CA.OTMENA_ZHURNAL = os.path.join(tempfile.mkdtemp(), 'otmena.log')

KEY = 'SEKRET-KEY-123'


def server(i=1, gpu='1x NVIDIA GeForce RTX 5090', price=9.6, disk='SSD 500GB', down=400, rel=0.99, cnt=20, rented=False, coins=('USD-Blockchain',), mrl=72):
    return {'id': i, 'rented': rented, 'allowed_coins': list(coins), 'mrl': mrl, 'reliability': rel, 'rating': {'avg': 4.5, 'cnt': cnt},
            'price': {'on_demand': {'USD-Blockchain': price}}, 'specs': {'gpu': gpu, 'disk': disk, 'ram': 64, 'net': {'down': down, 'cc': 'AT'}}}


class Fake:
    """Подмена транспорта: журнал вызовов + сценарий ответов по пути."""

    def __init__(self, orders_seq=None, wallets=None, create=None, cancel_err=False):
        self.calls, self.orders_seq, self.i = [], orders_seq or [], 0
        self.wallets, self.create, self.cancel_err = wallets if wallets is not None else {'USD-Blockchain': 5}, create or {'code': 0, 'order_id': 77}, cancel_err

    def __call__(self, method, url, headers, body, timeout):
        path = url.split('/v1/')[1].split('?')[0]
        self.calls.append((method, path, body, headers.get('auth')))
        if path == 'wallets':
            return 200, {'code': 0, 'wallets': [{'name': k, 'balance': v} for k, v in self.wallets.items()]}
        if path == 'create_order':
            return 200, self.create
        if path == 'cancel_order':
            return (200, {'code': 6, 'error': 'boom'}) if self.cancel_err else (200, {'code': 0})
        if path == 'my_orders':
            seq = self.orders_seq
            o = seq[min(self.i, len(seq) - 1)] if seq else []
            self.i += 1
            return 200, {'code': 0, 'orders': o}
        return 200, {'code': 0}

    def paths(self):
        return [p for _, p, _, _ in self.calls]


class Clk:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


BELYE_PAPKA = tempfile.mkdtemp(prefix='cl-belye-')
with open(os.path.join(BELYE_PAPKA, 'belyj-spisok.txt'), 'w', encoding='utf-8') as _f:
    _f.write('5\t27.12\tтест\n')      # сервер из _proba; остальные для create_order — чужие (замок: tests_clore_tolko_belye.py)


def klient(fake, clk=None):
    clk = clk or Clk()
    return CA.Clore(KEY, transport=fake, sleep=clk.sleep, clock=clk, papka_spiskov=BELYE_PAPKA), clk


def test_klyuch_ne_svetitsya():
    c, _ = klient(Fake())
    assert KEY not in repr(c) and KEY not in str(c)
    try:
        klient(Fake(create={'code': 6, 'error': 'x'}))[0].create_order({})
    except CA.CloreError as e:
        assert KEY not in str(e)
    else:
        raise AssertionError('ждали CloreError')


def test_kod5_povtor_i_pauzy():
    ans = [(200, {'code': 5}), (200, {'code': 0, 'servers': [1]})]
    clk = Clk()
    c = CA.Clore(KEY, transport=lambda *a: ans.pop(0), sleep=clk.sleep, clock=clk)
    assert c.marketplace() == [1]
    assert clk.t > 1000 and not ans


def test_pauza_create_order_5s():
    fake, clk = Fake(), Clk()
    c = CA.Clore(KEY, transport=fake, sleep=clk.sleep, clock=clk, papka_spiskov=BELYE_PAPKA)
    c.create_order({'renting_server': 5}); t = clk.t
    c.create_order({'renting_server': 5})
    assert clk.t - t >= 5.0


def test_otbor_serverov():
    s = [server(1, price=12), server(2, price=9), server(3, disk='SSD 30GB'), server(4, down=100), server(5, rel=0.5), server(6, cnt=2), server(7, rented=True),
         server(8, coins=('bitcoin',)), server(9, gpu='2x NVIDIA GeForce RTX 5090'), server(10, price=9, rel=0.999)]
    ids = [x['id'] for x in CA.podhodyat(s)]
    assert ids == [10, 2, 5, 1], ids                                          # 5 с низкой «надёжностью» берём: такого отсева нет


def test_otbor_po_slovu_vladeltsa():
    """TG 6158: вход ≥300 (меньшее из медианы замеров и свежего), рейтинг ≥4,5 от ≥5 оценок — то же и у пробы, без настроек драйвера."""
    staryy = server(1)
    staryy['specs']['net']['test_history'] = ['S|1|900|50', 'S|2|900|50', 'S|3|75|50']      # медиана 900, свежий 75
    slabyy = {**server(2), 'rating': {'avg': 4.4, 'cnt': 90}}
    malo = {**server(3), 'rating': {'avg': 5.0, 'cnt': 4}}
    rovno = {**server(4, down=300), 'rating': {'avg': 4.5, 'cnt': 5}}
    assert [x['id'] for x in CA.podhodyat([staryy, slabyy, malo, rovno])] == [4]


def test_telo_zakaza():
    b = CP.telo_zakaza(server(5, price=9.6), 'img@sha256:x', 'ssh-ed25519 AAAA remlab-clore', 2)
    assert b['renting_server'] == 5 and b['type'] == 'on-demand' and b['currency'] == 'USD-Blockchain' and b['rental_hours'] == 2 and b['required_price'] == 9.6
    assert b['ports'] == {'22': 'tcp', '8000': 'http'} and b['ssh_key'].startswith('ssh-ed25519')
    assert CP.telo_zakaza(server(5), 'i', 'k', 1, {'foo': 1})['foo'] == 1


def _proba(fake, ssh, zr=10, zs=25, potolok=1.0, price=9.6):
    c, clk = klient(fake)
    s = server(5, price=price)
    out = CP.proba(c, s, CP.telo_zakaza(s, 'img', 'k', 2), potolok, zr, zs, say=lambda *_: None, ssh=ssh, clock=clk, sleep=clk.sleep)
    return out, fake


RUN = [{'id': 77, 'status': 'running', 'connection': {'ssh': 'ssh root@h -p 40022'}}]


def test_uspeh_vhod_i_otmena():
    out, f = _proba(Fake(orders_seq=[RUN]), lambda conn, cmd: (0, 'NVIDIA GeForce RTX 5090, 32607 MiB\n300G\nok'))
    assert out['itog'] == 'vhod_ok' and out['otmenen'] and 'cancel_order' in f.paths()
    assert f.paths().index('create_order') < f.paths().index('cancel_order')


def test_nomer_ne_v_otvete_snimaem_svoy():
    """Настоящий ответ create_order номера не несёт: берём новый заказ своего сервера, чужой (конвейера) не трогаем."""
    chuzhoy = {'id': 500, 'si': 5, 'ct': 990, 'status': 'running'}
    moy = {'id': 501, 'si': 5, 'ct': 1001, 'status': 'running', 'connection': {'ssh': 'ssh root@h -p 40022'}}
    out, f = _proba(Fake(orders_seq=[[chuzhoy], [chuzhoy, moy]], create={'code': 0}), lambda *a: (0, 'ok'))
    assert out['itog'] == 'vhod_ok' and out['order_id'] == 501 and out['otmenen']
    assert [b for _, p, b, _ in f.calls if p == 'cancel_order'] == [{'id': 501}]


def test_nomer_ne_nayden_chuzhoy_ne_snimaem():
    chuzhoy = {'id': 500, 'si': 5, 'ct': 1001, 'status': 'running'}
    out, f = _proba(Fake(orders_seq=[[chuzhoy]], create={'code': 0}), lambda *a: (0, 'ok'))
    assert out['itog'] == 'nomer_zakaza_ne_nayden' and 'cancel_order' not in f.paths() and 'otmenen' not in out


def test_molchit_net_running():
    out, f = _proba(Fake(orders_seq=[[{'id': 77, 'status': 'pending'}]]), lambda *a: (255, ''), zr=10)
    assert out['itog'] == 'molchit_net_running' and out['otmenen'] and 10 <= out['minut'] < 12


def test_molchit_net_ssh():
    out, f = _proba(Fake(orders_seq=[RUN]), lambda conn, cmd: (255, 'Connection refused'), zs=25)
    assert out['itog'] == 'molchit_net_ssh' and out['otmenen'] and 'Connection refused' in out['poslednij_otvet']


def test_belyy_prohodit_reyting_i_vhod():
    """Директор 13.12: сервер из белого списка (.txt и .tsv) берём и при низком рейтинге/входе; занятый, не та карта, чёрный — нет."""
    papka = tempfile.mkdtemp(prefix='cl-')
    with open(os.path.join(papka, 'belyj-spisok.txt'), 'w', encoding='utf-8') as f:
        f.write('# id\tдата\tчем проверен\n201\t13.12\tотвечал\n202\t13.12\tотвечал\n203 13.12\n204\t13.12\n')
    with open(os.path.join(papka, 'belyj-spisok.tsv'), 'w', encoding='utf-8') as f:
        f.write('207\t5.6\t13.12 11:40\n')
    with open(os.path.join(papka, 'chernyj-spisok.txt'), 'w', encoding='utf-8') as f:
        f.write('204\tне развернулся\n')
    s = [server(201, down=100, cnt=2), server(202, rented=True), server(203, gpu='1x NVIDIA GeForce RTX 4090'), server(204), server(205, cnt=2), server(206, down=100),
         server(207, down=100, cnt=0)]
    assert [x['id'] for x in CA.podhodyat(s, papka=papka)] == [201, 207]


def test_karantin_tolko_bez_chistyh():
    """Владелец TG 5717: карантинную берём, лишь когда чистых среди отобранных нет; сам `podhodyat` карантин не режет."""
    papka = tempfile.mkdtemp(prefix='cl-')
    with open(os.path.join(papka, 'karantin-spisok.txt'), 'w', encoding='utf-8') as f:
        f.write('# id\tдата\tпричина\tзаказ\n301\t20.12 10:00\tмашина замолчала\t1\n')
    s = [server(301, price=5), server(302, price=9)]
    ok = CA.podhodyat(s, papka=papka)
    assert [x['id'] for x in ok] == [301, 302]
    assert [x['id'] for x in CA.bez_karantina(ok, papka)] == [302]
    assert [x['id'] for x in CA.bez_karantina(ok[:1], papka)] == [301]


class _Okruzhenie:
    """Ставит/снимает переменные окружения отбора на время проверки; по выходу возвращает как было."""
    KLYUCHI = ('CLORE_NE_BRAT', 'CLORE_BEZ_KARANTINA', 'CLORE_VHOD_MIN')

    def __init__(self, **kw):
        self.kw = kw

    def __enter__(self):
        self.bylo = {k: os.environ.pop(k, None) for k in self.KLYUCHI}
        os.environ.update(self.kw)

    def __exit__(self, *a):
        for k in self.KLYUCHI:
            os.environ.pop(k, None)
        os.environ.update({k: v for k, v in self.bylo.items() if v is not None})


def _karantinnaya_papka():
    papka = tempfile.mkdtemp(prefix='cl-')
    with open(os.path.join(papka, 'karantin-spisok.txt'), 'w', encoding='utf-8') as f:
        f.write('# id\tдата\tпричина\tзаказ\n301\t20.12 10:00\tмашина замолчала\t1\n')
    return papka


def test_peremennye_vykl_otbor_kak_ranshe():
    """Переменные не заданы (или пустые, или не «1») — отбор как до них: карантин запасной, чужих нет."""
    papka = _karantinnaya_papka()
    ok = CA.podhodyat([server(301, price=5), server(302, price=9), server(303, price=7)], papka=papka)
    for kw in ({}, {'CLORE_NE_BRAT': ''}, {'CLORE_BEZ_KARANTINA': '0'}, {'CLORE_BEZ_KARANTINA': ''}):
        with _Okruzhenie(**kw):
            assert sorted(x['id'] for x in CA.bez_karantina(ok, papka)) == [302, 303], kw
            assert [x['id'] for x in CA.bez_karantina(ok[:1], papka)] == [301], kw          # одна карантинная — запасная, как раньше


def test_bez_karantina_klyuch_ne_beryot_karantin_zapasnym():
    papka = _karantinnaya_papka()
    ok = CA.podhodyat([server(301, price=5), server(302, price=9)], papka=papka)
    with _Okruzhenie(CLORE_BEZ_KARANTINA='1'):
        assert [x['id'] for x in CA.bez_karantina(ok, papka)] == [302]
        assert CA.bez_karantina(ok[:1], papka) == []                                         # чистых нет — машины нет, не карантин


def test_ne_brat_ischezaet_tolko_nazvannoe_i_zapasnoj_karantin_ostayotsya():
    papka = _karantinnaya_papka()
    ok = CA.podhodyat([server(301, price=5), server(302, price=9), server(303, price=7)], papka=papka)
    with _Okruzhenie(CLORE_NE_BRAT='302,999'):
        assert [x['id'] for x in CA.bez_karantina(ok, papka)] == [303]
    with _Okruzhenie(CLORE_NE_BRAT='302 303'):
        assert [x['id'] for x in CA.bez_karantina(ok, papka)] == [301]                      # чистых не осталось — запасной карантин, как без ключа
    with _Okruzhenie(CLORE_NE_BRAT='302 303', CLORE_BEZ_KARANTINA='1'):
        assert CA.bez_karantina(ok, papka) == []


def test_zhdem_predel_ot_zakaza():
    """Одно число на все пути: проба ждёт вход столько же, сколько боевой драйвер, и считает от заказа, а не от running."""
    pr = CP.predel_min()
    assert pr == json.load(open(os.path.join(HERE, "..", "rules", "clore.json"), encoding="utf-8"))["zagruzka_max_min"]
    seq = [[{"id": 77, "status": "pending"}]] * int(pr) + [RUN]          # running только после предела
    out, f = _proba(Fake(orders_seq=seq), lambda *a: (255, ""), zr=pr, zs=pr, potolok=9)
    assert out["itog"] == "molchit_net_ssh" and pr <= out["minut"] < pr + 2, out


def test_potolok_deneg():
    out, f = _proba(Fake(orders_seq=[RUN]), lambda *a: (255, ''), zs=600, potolok=0.05, price=240)   # 240/сутки = 10 USD/ч → 0.05 за 18 с
    assert out['itog'] == 'potolok_deneg' and out['otmenen']


def test_otmena_vsegda_pri_isklyuchenii():
    def bad(conn, cmd):
        raise RuntimeError('упал ssh')
    f = Fake(orders_seq=[RUN])
    try:
        _proba(f, bad)
    except RuntimeError:
        pass
    assert 'cancel_order' in f.paths()


def test_oshibka_otmeny_gromko():
    out, _ = _proba(Fake(orders_seq=[RUN], cancel_err=True), lambda conn, cmd: (0, 'x\nok'))
    assert out['otmenen'] is False and 'oshibka_otmeny' in out


def _main_s_podmenoj(f, argv):
    """main() с подменой клиента; всё возвращается на место (иначе остальные тесты получают чужой клиент)."""
    c, _ = klient(f)
    c.marketplace = lambda: [server(5)]
    old = (CP.CA.Clore, CP.CA.chitat_klyuch, CP.KLYUCH_SSH)
    pub = os.path.join(remlab_tmp.use('tests_clore'), 'tst-clore.pub')
    open(pub, 'w').write('ssh-ed25519 AAAA remlab-clore\n')
    try:
        CP.CA.Clore = lambda key, **kw: c
        CP.CA.chitat_klyuch = lambda *a, **k: KEY
        CP.KLYUCH_SSH = pub[:-4]
        return CP.main(argv)
    finally:
        CP.CA.Clore, CP.CA.chitat_klyuch, CP.KLYUCH_SSH = old


def test_pustoj_balans_ne_zakazyvaet():
    f = Fake(wallets={'USD-Blockchain': 0})
    assert _main_s_podmenoj(f, ['--zakazat', 'DA']) == 3 and 'create_order' not in f.paths()


def test_suho_po_umolchaniyu():
    f = Fake()
    assert _main_s_podmenoj(f, []) == 0 and 'create_order' not in f.paths() and 'wallets' not in f.paths()


if __name__ == '__main__':
    names = sorted(n for n in dir() if n.startswith('test_'))
    bad = 0
    for n in names:
        try:
            globals()[n]()
            print('ok  ', n)
        except Exception as e:  # noqa: BLE001
            bad += 1
            print('FAIL', n, type(e).__name__, e)
    print(f'tests_clore: {len(names) - bad}/{len(names)}')
    sys.exit(1 if bad else 0)
