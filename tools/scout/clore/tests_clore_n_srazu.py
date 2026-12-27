"""Z116 (директор router, слово владельца TG 6399/6401): «N машин сразу» без правки настроек — три переменные среды запуска, по умолчанию выключены:
CLORE_KARTA (карта этого прогона, 4090 для небелых), CLORE_TOLKO_IDS (только эти серверы: по машине на драйвер, N драйверов сразу), CLORE_ZAGRUZKA_MAX_MIN (предел развёртывания, 30 мин).
Не заданы — отбор и пределы как раньше."""
from __future__ import annotations

import inspect
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')))
import remlab_tmp  # noqa: E402

remlab_tmp.use('tests_clore_n_srazu')
from tools.scout.clore import clore_driver as D  # noqa: E402

# Старые сценарии отбора проверяют сортировку и фильтры на небелых серверах: им нужна настройка tolko_belye=false. Боевое значение — true (владелец TG 6732),
# его и замок `create_order` держит tests_clore_tolko_belye.py.
import json as _json  # noqa: E402
_nast = _json.load(open(D.NASTROJKI, encoding='utf-8'))
D.NASTROJKI = os.path.join(tempfile.mkdtemp(prefix='nast-'), 'clore.json')
with open(D.NASTROJKI, 'w', encoding='utf-8') as _f:
    _json.dump({**_nast, 'tolko_belye': False}, _f)
from tools.scout.clore.tests_clore import server  # noqa: E402

KARTA_4090 = '1x NVIDIA GeForce RTX 4090'
pusto = tempfile.mkdtemp(prefix='ns-')
bylo, oshibok = 0, 0
SREDA = (D.SREDA_KARTA, D.SREDA_TOLKO_IDS, D.SREDA_ZAGRUZKA_MIN)


def ok(imya, uslovie, podrobnosti=''):
    global bylo, oshibok
    bylo += 1
    if not uslovie:
        oshibok += 1
    print(('ok  ' if uslovie else 'FAIL ') + imya + (f'   [{podrobnosti}]' if not uslovie and podrobnosti else ''))


def sreda(**kw):
    for k in SREDA:
        os.environ.pop(k, None)
    for k, v in kw.items():
        os.environ[k] = v


def ids(servery, n=10, **kw):
    return sorted(s['id'] for s in D.vybrat_servery(servery, n, papka=pusto, **kw))


r5090, r4090a, r4090b = server(1, price=9.6), server(2, gpu=KARTA_4090, price=6.4), server(3, gpu=KARTA_4090, price=7)
rynok = [r5090, r4090a, r4090b]
sreda()
ok('без среды: берётся только карта настроек (5090), 4090 небелые не видны', ids(rynok) == [1])
sreda(CLORE_KARTA=KARTA_4090)
ok('CLORE_KARTA=4090: небелые 4090 видны, 5090 нет', ids(rynok) == [2, 3])
ok('явный gpu в вызове сильнее среды', ids(rynok, gpu='1x NVIDIA GeForce RTX 5090') == [1])
sreda(CLORE_KARTA=KARTA_4090, CLORE_TOLKO_IDS='3')
ok('CLORE_TOLKO_IDS=3: из подходящих только сервер 3', ids(rynok) == [3])
sreda(CLORE_KARTA=KARTA_4090, CLORE_TOLKO_IDS='2, 3')
ok('список из двух (пробелы терпим)', ids(rynok) == [2, 3])
sreda(CLORE_TOLKO_IDS='2')
ok('номер есть, но карта не подходит по настройкам — не берём (среда сужает, не расширяет отбор)', ids(rynok) == [])
sreda(CLORE_KARTA=KARTA_4090, CLORE_TOLKO_IDS='2')
ok('занятый сервер из списка не берётся', ids([dict(r4090a, rented=True), r4090b]) == [])
sreda(CLORE_TOLKO_IDS='')
ok('пустая CLORE_TOLKO_IDS = не задана', D.tolko_id_sredy() is None and ids(rynok) == [1])
sreda(CLORE_TOLKO_IDS='2,abc')
try:
    D.tolko_id_sredy()
    ok('кривой список номеров — ошибка', False)
except ValueError:
    ok('кривой список номеров — ошибка, а не молчаливый отбор «всех»', True)
sreda()
ok('предел развёртывания: не задан — None', D.zagruzka_max_min_sredy() is None)
sreda(CLORE_ZAGRUZKA_MAX_MIN='30')
ok('предел развёртывания 30', D.zagruzka_max_min_sredy() == 30.0)
ok('предел развёртывания 90 допустим (холодные машины качают образ 10 ГиБ при 2–13 МБ/с)', (sreda(CLORE_ZAGRUZKA_MAX_MIN='90'), D.zagruzka_max_min_sredy())[1] == 90.0)
for plohoe in ('2', '300', 'много'):
    sreda(CLORE_ZAGRUZKA_MAX_MIN=plohoe)
    try:
        D.zagruzka_max_min_sredy()
        ok(f'предел {plohoe!r} — ошибка', False)
    except ValueError:
        ok(f'предел {plohoe!r} — ошибка (5…120 мин)', True)
sreda()
ok('предел среды подключён в замер с заменой (zapusk_seriya)', 'zagruzka_max_min_sredy()' in inspect.getsource(D.zapusk_seriya))
# свой предел главнее общего (r3 21:2x: общий 45 мин не должен резать заказ с 75; сторож тоже)
_n = D.nastrojki()['zagruzka_max_min']
def _mashina(svoj):
    return D.CloreMashina(None, server(), 'img', 3.0, 'trial-x', papka=tempfile.mkdtemp(prefix='ns75-'), storozh_start=lambda p: None, say_fn=lambda *x: None, puls=False, zagruzka_max_min=svoj)
ok('predel_s со своим пределом 75 = 75·60 (общий короче — не режет)', _n < 75 and _mashina(75.0).predel_s == 75 * 60.0, f'общий {_n}, получили {_mashina(75.0).predel_s}')
ok('predel_s со своим пределом короче общего = свой', _mashina(10.0).predel_s == 10 * 60.0)
ok('predel_s без своего предела = общий', _mashina(None).predel_s == _n * 60.0)
ok('сторож: запись со своим пределом (zagruzka_svoj) держит 75 мин, а не общий', D.predel_storozha({'zagruzka_svoj': True, 'zagruzka_max_s': 4500.0}) == 4500.0)
ok('сторож: запись без своего предела — общий', D.predel_storozha({'zagruzka_max_s': 4500.0}) == _n * 60.0)
ok('запись заказа помнит свой предел (zagruzka_svoj)', inspect.getsource(D.CloreMashina).count("'zagruzka_svoj': bool(self.zagruzka_max_min)") >= 2)
print(f'проверок {bylo}, ошибок {oshibok}')
sys.exit(1 if oshibok else 0)
