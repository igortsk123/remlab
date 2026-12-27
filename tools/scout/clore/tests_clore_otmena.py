#!/usr/bin/env python3
"""Защита отмены заказа Clore (Z156, владелец TG 6471): настоящий клиент `clore_api.Clore` на подмене HTTP, без сети и денег.

  python3 tools/scout/clore/tests_clore_otmena.py
Отмена проходит ТОЛЬКО (а) из драйвера по его правилу (причина из CA.PRICHINY_DRAJVERA И вызов из clore_driver.py / пробы / clore_render.py) или
(б) с разрешением директора: номер заказа и срок ≤ 15 мин в файле OTMENA_RAZRESHENA. Любой другой вызов — отказ «отмена без слова директора запрещена»
и строка в журнал; сам запрос cancel_order на биржу не уходит."""
import datetime
import glob
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..')))
import remlab_tmp  # noqa: E402
import clore_api as CA  # noqa: E402
import clore_driver as D  # noqa: E402

remlab_tmp.use('tests_clore_otmena')

T0 = 1_800_000_000.0


class Birzha:
    """Подмена транспорта: заказы, журнал путей; cancel_order убирает заказ."""

    def __init__(self, *nomera):
        self.orders = [{'id': n, 'si': 100 + n, 'ct': T0 - 3600, 'et': T0 + 3 * 3600, 'status': 'running'} for n in nomera]    # срок 4 ч: от T0-1ч до T0+3ч
        self.paths = []
        self.set_calls = []
        self.no_et = False                                          # my_orders без поля конца срока

    def __call__(self, method, url, headers, body, timeout):
        path = url.split('/v1/')[1].split('?')[0]
        self.paths.append(path)
        if path.startswith('set_order'):
            self.set_calls.append(body)
        if path == 'my_orders' and self.no_et:
            return 200, {'code': 0, 'orders': [{k: v for k, v in o.items() if k != 'et'} for o in self.orders]}
        if path == 'my_orders':
            return 200, {'code': 0, 'orders': list(self.orders)}
        if path == 'cancel_order':
            self.orders = [o for o in self.orders if o['id'] != body['id']]
        return 200, {'code': 0}

    def otmen(self):
        return self.paths.count('cancel_order')


class Sreda:
    def __init__(self, *nomera):
        self.dir = tempfile.mkdtemp()
        self.fayl = os.path.join(self.dir, 'razresheno')
        self.log = os.path.join(self.dir, 'otmena.log')
        self.t = T0
        self.b = Birzha(*nomera)
        self.c = CA.Clore('KEY', transport=self.b, sleep=self._spi, clock=lambda: self.t)
        self.c.otmena_fayl, self.c.otmena_zhurnal = self.fayl, self.log
        self.c.zashchita_fayl = os.path.join(self.dir, 'zashchishcheno')

    def _spi(self, s):
        self.t += s

    def zashchitit(self, *stroki):
        with open(self.c.zashchita_fayl, 'w', encoding='utf-8') as f:
            f.write('\n'.join(stroki) + '\n')

    def razreshit(self, stroka):
        with open(self.fayl, 'w', encoding='utf-8') as f:
            f.write(stroka + '\n')

    def zhurnal(self):
        try:
            with open(self.log, encoding='utf-8') as f:
                return f.read().splitlines()
        except OSError:
            return []

    def klient(self):
        return self.c


def otkaz(fn):
    try:
        fn()
    except CA.CloreError as e:
        assert CA.OTMENA_OTKAZ in str(e), str(e)
        return str(e)
    raise AssertionError('отмена прошла, а должна быть отказана')


def test_golaya_otmena_otkaz_i_zhurnal():
    s = Sreda(1)
    otkaz(lambda: s.c.cancel_order(1))
    assert s.b.otmen() == 0 and [o['id'] for o in s.b.orders] == [1], 'запрос на биржу не должен уйти'
    z = s.zhurnal()
    assert len(z) == 1 and z[0].split('\t')[1:3] == ['ОТКАЗ', '1'] and 'tests_clore_otmena.py' in z[0]


def test_otkaz_nazyvaet_zapret_dlya_cheloveka():
    s = Sreda(1)
    assert 'отмена без слова директора запрещена' in otkaz(lambda: s.c.cancel_order(1, prichina='prostoj'))


def test_pryamoj_call_obhodit_otmenu_nelzya():
    s = Sreda(1)
    otkaz(lambda: s.c.call('POST', 'cancel_order', {'id': 1}))
    otkaz(lambda: s.c.call('POST', 'cancel_order', {'id': 1}, _otmena=object()))
    assert s.b.otmen() == 0
    assert any('ОТКАЗ' in z for z in s.zhurnal())


def test_prichina_drajvera_iz_chuzhogo_skripta_ne_prohodit():
    s = Sreda(1)
    for p in sorted(CA.PRICHINY_DRAJVERA):
        otkaz(lambda p=p: s.c.cancel_order(1, prichina=p))
    assert s.b.otmen() == 0, 'скрипт рабочего с красивой причиной не снимает'


def test_pravilo_drajvera_snyat_po_imeni_prohodit():
    s = Sreda(5)
    papka = tempfile.mkdtemp()
    D.zapisat_json(os.path.join(papka, 'zakaz-trial-x-s1-1.json'), {'order_id': 5, 'server': 105, 't0': T0 - 3600})
    assert D.snyat_po_imeni('trial-x-s1', papka, s.klient, clock=lambda: s.t) == 0
    assert s.b.otmen() == 1 and not s.b.orders
    assert 'ПРАВИЛО-ДРАЙВЕРА\t5\tgashenie_progona' in '\n'.join(s.zhurnal())


def test_storozh_prostoj_snimaet_zakaz():
    s = Sreda(6)
    papka = tempfile.mkdtemp()
    path = os.path.join(papka, 'zakaz-trial-y-s1-1.json')
    st = {'order_id': 6, 'server': 106, 't0': T0 - 7200, 'derzhat': True, 'zagruzhen': True, 'svobodna': True, 'svobodna_s': T0 - 3600}
    D.zapisat_json(path, st)
    why = D.reshenie_storozha(st, s.t, 0.0)
    if why != 'net_raboty':                                     # состояние сторожа — по его же функции; не угадали поля — тест не врёт, а падает
        raise AssertionError(f'ожидалось net_raboty, получено {why!r}: поправь поля состояния теста')
    assert D.snyat_bez_raboty(path, s.c, lambda: s.t) is not None
    assert s.b.otmen() == 1
    assert 'ПРАВИЛО-ДРАЙВЕРА\t6\tprostoj' in '\n'.join(s.zhurnal())


def test_snyat_derzhimye_bez_slova_direktora_otkaz():
    s = Sreda(7)
    papka = tempfile.mkdtemp()
    D.zapisat_json(os.path.join(papka, 'zakaz-osn-1.json'), {'order_id': 7, 'server': 107, 't0': T0 - 100, 'derzhat': True, 'osnova': 'osn'})
    assert D.snyat_derzhimye('osn', papka, s.klient, clock=lambda: s.t) == 1
    assert s.b.otmen() == 0 and [o['id'] for o in s.b.orders] == [7]
    assert any('ОТКАЗ\t7\tkomanda_direktora' in z for z in s.zhurnal())


def test_snyat_derzhimye_so_slovom_direktora_prohodit():
    s = Sreda(7)
    papka = tempfile.mkdtemp()
    D.zapisat_json(os.path.join(papka, 'zakaz-osn-1.json'), {'order_id': 7, 'server': 107, 't0': T0 - 100, 'derzhat': True, 'osnova': 'osn'})
    s.razreshit(f'7 {T0 + 600}')
    assert D.snyat_derzhimye('osn', papka, s.klient, clock=lambda: s.t) == 0
    assert s.b.otmen() == 1
    assert any('РАЗРЕШЕНО-ДИРЕКТОРОМ\t7' in z for z in s.zhurnal())


def test_razreshenie_direktora_ruchnaya_otmena():
    s = Sreda(8, 9)
    s.razreshit(f'8 {T0 + 600}')
    s.c.cancel_order(8)
    assert s.b.otmen() == 1
    otkaz(lambda: s.c.cancel_order(9))                              # разрешён только 8
    assert s.b.otmen() == 1 and [o['id'] for o in s.b.orders] == [9]


def test_razreshenie_srok():
    s = Sreda(8)
    s.razreshit(f'8 {T0 + 901}')
    otkaz(lambda: s.c.cancel_order(8))                              # дольше 15 мин — не принимается
    s.razreshit(f'8 {T0 - 1}')
    otkaz(lambda: s.c.cancel_order(8))                              # срок вышел
    s.razreshit(f'8 {T0 + 900}')
    s.c.cancel_order(8)                                             # ровно 15 мин — можно
    assert s.b.otmen() == 1


def test_razreshenie_srok_iso_i_musor():
    s = Sreda(8)
    iso = datetime.datetime.fromtimestamp(T0 + 300, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    s.razreshit(f'8 {iso}')
    s.c.cancel_order(8)
    s2 = Sreda(8)
    for mus in ('8', '8 вчера', 'abc 123', '88 %d' % (T0 + 60), '', '# 8 %d' % (T0 + 60)):
        s2.razreshit(mus)
        otkaz(lambda: s2.c.cancel_order(8))
    assert s2.b.otmen() == 0


def test_net_fajla_razresheniya_otkaz():
    s = Sreda(8)
    otkaz(lambda: s.c.cancel_order(8))
    assert s.b.otmen() == 0


def test_zhurnal_ne_valit_otmenu():
    s = Sreda(8)
    s.c.otmena_zhurnal = '/proc/nelzya/otmena.log'                  # журнал не пишется — отказ всё равно отказ, разрешённая отмена всё равно проходит
    otkaz(lambda: s.c.cancel_order(8))
    s.razreshit(f'8 {T0 + 60}')
    s.c.cancel_order(8)
    assert s.b.otmen() == 1


def test_proba_svoya_otmena_prohodit_a_ruchnaya_net():
    import clore_proba as CP
    s = Sreda(77)
    assert CP.main.__module__ == 'clore_proba'
    CP.CA.chitat_klyuch = lambda *a, **k: 'KEY'
    stary = CP.CA.Clore
    CP.CA.Clore = lambda key, **kw: s.c
    try:
        assert CP.main(['--otmena', '77']) == 2 and s.b.otmen() == 0
    finally:
        CP.CA.Clore = stary
    assert any('ОТКАЗ\t77' in z for z in s.zhurnal())


def test_render_svoj_zakaz_snimaetsya_rukami_rendera():
    sys.path.insert(0, os.path.normpath(os.path.join(HERE, '..', 'render_gpu')))
    import clore_render as CR
    s = Sreda(31)
    h = CR.Hands(tempfile.mkdtemp(), client=s.c, clock=lambda: s.t, sleep=s._spi)
    assert h.cancel({'order_id': 31, 'server': 131, 't0': T0 - 100}) == ''
    assert s.b.otmen() == 1 and 'ПРАВИЛО-ДРАЙВЕРА\t31\trender_svoj_zakaz' in '\n'.join(s.zhurnal())


def test_mashina_prichina_otmeny_po_pravilam():
    import types
    f = lambda **kw: D.CloreMashina._prichina_otmeny(types.SimpleNamespace(**{'prichina': '', 'gotov': True, 'prikreplen': False, 'derzhat': False, **kw}))  # noqa: E731
    assert f(gotov=False) == 'ne_podnyalas' and f(prichina='obraz_ne_zagruzilsya') == 'ne_podnyalas'
    assert f(prichina=D.PRICHINA_POTOLOK) == 'potolok_deneg' and f(prichina='mashina_mertva') == 'mashina_mertva'
    assert f(derzhat=True) == 'srok_derzhaniya' and f() == 'konec_progona'
    for kw in ({'gotov': False}, {'prichina': D.PRICHINA_POTOLOK}, {'prichina': 'mashina_mertva'}, {'derzhat': True}, {}):
        assert f(**kw) in CA.PRICHINY_DRAJVERA


# ——— защита идущих заказов (Z163-n9): файл «номер до_UTC» — отмену не снимает ни правило драйвера, ни слово директора; срок не сократить ———
def zashchita_otkaz(fn):
    try:
        fn()
    except CA.CloreError as e:
        assert CA.ZASHCHITA_OTKAZ.split(':')[0] in str(e) or 'под защитой' in str(e), str(e)
        return str(e)
    raise AssertionError('вызов прошёл, а заказ под защитой')


def test_zashchita_otmena_otkaz_dazhe_s_razresheniem_i_pravilom():
    s = Sreda(2665206, 7)
    s.zashchitit(f'2665206 {T0 + 7200}')
    s.razreshit(f'2665206 {T0 + 600}')                                # слово директора защиту не снимает
    zashchita_otkaz(lambda: s.c.cancel_order(2665206))
    for p in sorted(CA.PRICHINY_DRAJVERA):                            # правило драйвера (из чужого скрипта) тоже
        zashchita_otkaz(lambda p=p: s.c.cancel_order(2665206, prichina=p))
    zashchita_otkaz(lambda: s.c.call('POST', 'cancel_order', {'id': 2665206}))
    zashchita_otkaz(lambda: s.c.call('POST', 'cancel_order', {'id': 2665206}, _otmena=CA._OTMENA))     # и «изнутри» мимо cancel_order
    assert s.b.otmen() == 0 and 'cancel_order' not in s.b.paths
    z = s.zhurnal()
    assert z and all('ОТКАЗ-ЗАЩИТА\t2665206' in x for x in z), z
    s.razreshit(f'7 {T0 + 600}')                                       # соседний, не защищённый, по слову директора снимается как раньше
    s.c.cancel_order(7)
    assert s.b.otmen() == 1 and [o['id'] for o in s.b.orders] == [2665206]


def test_zashchita_drajver_s_pravilom_sosed_ne_snimaet_zashchishchennyj():
    s = Sreda(5, 6)
    s.zashchitit(f'5 {T0 + 7200}')
    papka = tempfile.mkdtemp()
    D.zapisat_json(os.path.join(papka, 'zakaz-trial-x-s1-1.json'), {'order_id': 5, 'server': 105, 't0': T0 - 3600})
    D.zapisat_json(os.path.join(papka, 'zakaz-trial-x-s2-1.json'), {'order_id': 6, 'server': 106, 't0': T0 - 3600})
    D.snyat_po_imeni('trial-x', papka, s.klient, clock=lambda: s.t)    # правило драйвера «gashenie_progona»
    assert [o['id'] for o in s.b.orders] == [5], 'защищённый 5 остался, соседний 6 снят правилом'
    z = '\n'.join(s.zhurnal())
    assert 'ОТКАЗ-ЗАЩИТА\t5\tgashenie_progona' in z and 'ПРАВИЛО-ДРАЙВЕРА\t6\tgashenie_progona' in z, z


def test_zashchita_srok_vyshel_i_format():
    s = Sreda(8)
    s.zashchitit(f'8 {T0 - 1}')                                        # срок защиты вышел — защиты нет, дальше обычные правила (без слова директора — отказ)
    assert 'под защитой' not in otkaz(lambda: s.c.cancel_order(8))
    iso = datetime.datetime.fromtimestamp(T0 + 60, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    s.zashchitit(f'8 {iso}')
    s.razreshit(f'8 {T0 + 60}')
    zashchita_otkaz(lambda: s.c.cancel_order(8))                       # ISO-срок работает
    for stroka in ('8', '8 мусор', '  8   ', '8 ' + str(T0 + 1)):      # без срока / мусор — бессрочно; пока срок не вышел — тоже
        s.zashchitit(stroka)
        zashchita_otkaz(lambda: s.c.cancel_order(8))
    s.razreshit('')                                                     # слово директора убрано — дальше проверяем только «защиты нет»
    for chuzhoe in ('88 %d' % (T0 + 600), '# 8 %d' % (T0 + 600), '', 'abc'):    # чужой номер, комментарий, пусто — не защита
        s.zashchitit(chuzhoe)
        assert 'под защитой' not in otkaz(lambda: s.c.cancel_order(8))
    assert s.b.otmen() == 0


def test_zashchita_fajl_est_no_ne_chitaetsya_zashchishcheny_vse():
    s = Sreda(8)
    s.c.zashchita_fayl = s.dir                                          # каталог вместо файла: OSError (не «нет файла»)
    zashchita_otkaz(lambda: s.c.cancel_order(8))
    s.c.zashchita_fayl = os.path.join(s.dir, 'net-takogo')              # файла нет — защиты нет
    assert 'под защитой' not in otkaz(lambda: s.c.cancel_order(8))


def test_zashchita_srok_ne_sokrashchat():
    s = Sreda(9, 10)
    s.zashchitit(f'9 {T0 + 7200}')
    # срок заказа 4 ч (ct = T0−1ч, et = T0+3ч)
    zashchita_otkaz(lambda: s.c.set_order_hours(9, 3))                  # короче текущего
    zashchita_otkaz(lambda: s.c.set_order_hours(9, 1))
    zashchita_otkaz(lambda: s.c.call('POST', 'set_order_auto_renew', {'order_id': 9, 'rental_hours': 2}))
    assert s.b.set_calls == [], 'на биржу сокращение не ушло'
    assert 'ОТКАЗ-ЗАЩИТА-СРОК\t9' in '\n'.join(s.zhurnal())
    s.c.set_order_hours(9, 4)                                           # тот же срок — можно
    s.c.set_order_hours(9, 6)                                           # продлить — можно
    s.c.set_order_hours(10, 1)                                          # незащищённый — как раньше
    assert [b['rental_hours'] for b in s.b.set_calls] == [4, 6, 1]


def test_zashchita_srok_neizvesten_znachit_ne_trogaem():
    s = Sreda(9)
    s.zashchitit(f'9 {T0 + 7200}')
    s.b.no_et = True                                                    # my_orders без конца срока — защищённый заказ не меняем
    zashchita_otkaz(lambda: s.c.set_order_hours(9, 99))
    s.b.no_et = False
    s.b.orders = []                                                     # заказа в my_orders нет
    zashchita_otkaz(lambda: s.c.set_order_hours(9, 99))
    assert s.b.set_calls == []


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
    print(f'tests_clore_otmena: {len(names) - bad}/{len(names)}')
    sys.exit(1 if bad else 0)
