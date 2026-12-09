"""Наличие товара банка = жив в `products` ИЛИ в `room_catalog` (T-20261209-04, спальни /try отказывали `no_products`: все кровати и тумбы
банка лежат только в `room_catalog`, а `drop_unavailable` спрашивал один `products`). Без базы: `psql` и `media` подменены.
    ~/venvs/scout/bin/python tools/scout/tests/test_available_room_catalog.py"""
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import catalog_media as CM  # noqa: E402
import flat215_demo as FD  # noqa: E402

bad = 0


def ok(name, cond):
    global bad
    print(('ok   ' if cond else 'FAIL ') + name)
    bad += 0 if cond else 1


class Run:
    """Подмена `subprocess.run`: отдаёт строки `<mid>_<eid>`, запоминает запросы."""
    def __init__(self, rows, rc=0):
        self.rows, self.rc, self.sql = rows, rc, []

    def __call__(self, cmd, **kw):
        self.sql.append(cmd[-1])

        class R:
            returncode = self.rc
            stdout = '\n'.join(self.rows) + '\n'
            stderr = 'нет таблицы' if self.rc else ''
        return R()


def item(eid, mid='112923'):
    return {'mid': mid, 'eid': eid, 'name': 'Кровать'}


real_media, real_run, real_cache = CM.media, CM.subprocess.run, CM._ROOM_CACHE
try:
    products = {('112923', '1'): {'state': 'available'},       # жив в products
                ('112923', '2'): {'state': 'gone'},            # ушёл из продажи в products
                ('112923', '6'): {'state': 'unknown'}}         # магазин в карантине
    CM.media = lambda mid, eid: products.get((str(mid), str(eid)))
    run = Run(['112923_3', '112923_2'])                        # 3 — кровать только в room_catalog; 2 — gone в products, но жива в room_catalog
    CM.subprocess.run = run
    CM._ROOM_CACHE = None

    ok('жив в products — доступен (room_catalog не спрашиваем)', CM.available('112923', '1') and not run.sql)
    ok('магазин в карантине (unknown) — не снимаем', CM.available('112923', '6'))
    ok('кровать только в room_catalog — доступна', CM.available('112923', '3'))
    ok('запрос room_catalog: только живые (missing_runs=0) и с ценой, без фильтра по роли и комнате',
       len(run.sql) == 1 and 'missing_runs' in run.sql[0] and 'price_rub is not null' in run.sql[0]
       and 'role' not in run.sql[0] and 'room=' not in run.sql[0].replace(' ', ''))
    ok('набор room_catalog берётся один раз (кэш)', CM.available('112923', '3') and len(run.sql) == 1)
    ok('gone в products и нет в room_catalog — снимается', not CM.available('112923', '4') and not CM.available('99', '9'))
    ok('gone в products, но жив в room_catalog — доступен (товар комнатного каталога)', CM.available('112923', '2'))

    # missing_runs > 0: такая строка запросом не выбирается, значит в наборе её нет → недоступна (тот же SQL, что у room_catalog.py)
    ok('missing_runs>0 — строки нет в наборе живых, товар снимается', not CM.available('112923', '5'))

    # drop_unavailable: банк спальни целиком из room_catalog остаётся
    bank = [{'items': {'кровать': item('3'), 'тумба прикроватная': item('3'), 'комод': item('4'), 'шкаф': item('1')}}]
    n = FD.drop_unavailable(bank)
    left = bank[0]['items']
    ok('drop_unavailable: кровать и тумба из room_catalog остались, шкаф из products остался', 'кровать' in left and 'тумба прикроватная' in left and 'шкаф' in left)
    ok('drop_unavailable: gone везде — снят, счёт снятых = 1', 'комод' not in left and n == 1)
    ok('drop_unavailable: позиция без mid не трогается', FD.drop_unavailable([{'items': {'плед': {'name': 'x'}}}]) == 0)
    before = copy.deepcopy(bank)
    ok('повтор: нечего снимать, банк не меняется', FD.drop_unavailable(bank) == 0 and bank == before)

    # база недоступна: исключение, не «всё выбыло»
    CM._ROOM_CACHE = None
    CM.subprocess.run = Run([], rc=1)
    try:
        CM.available('112923', '3')
        ok('room_catalog недоступен — исключение, не пустой набор', False)
    except RuntimeError:
        ok('room_catalog недоступен — исключение, не пустой набор', CM._ROOM_CACHE is None)
finally:
    CM.media, CM.subprocess.run, CM._ROOM_CACHE = real_media, real_run, real_cache
print('итог: ' + ('чисто' if not bad else f'FAIL ({bad})'))
sys.exit(1 if bad else 0)
