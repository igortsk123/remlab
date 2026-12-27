"""Z116 (директор 26.12, TG 5781): свободная белая есть — заказ только на неё; белая с другой картой (4090) не отсекается по карте, если карту явно не просили."""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')))
import remlab_tmp  # noqa: E402

remlab_tmp.use('tests_belye_pervymi')
from tools.scout.clore import clore_driver as D  # noqa: E402
from tools.scout.clore.tests_clore import server  # noqa: E402

KARTA_4090 = '1x NVIDIA GeForce RTX 4090'
spiski = tempfile.mkdtemp(prefix='bp-')
os.makedirs(spiski, exist_ok=True)
with open(os.path.join(spiski, 'belyj-spisok.txt'), 'w', encoding='utf-8') as f:
    f.write('# id\tдата\tчем проверен\n7\t26.12 10:00\tподнималась\t1\n8\t26.12 10:00\tподнималась\t1\n')
pusto = tempfile.mkdtemp(prefix='bp-')
bylo, oshibok = 0, 0


def ok(imya, uslovie, podrobnosti=''):
    global bylo, oshibok
    bylo += 1
    if not uslovie:
        oshibok += 1
    print(('ok  ' if uslovie else 'FAIL ') + imya + (f'   [{podrobnosti}]' if not uslovie and podrobnosti else ''))


belaya_4090 = server(7, gpu=KARTA_4090, price=6.4)
chuzhaya_5090 = server(1, price=5)
ok('белая 4090 свободна — берётся, хотя чужая 5090 дешевле', D.vybrat_server([chuzhaya_5090, belaya_4090], papka=spiski)['id'] == 7)
ok('несколько мест (n=3): есть свободная белая — только она, чужих рядом нет',
   [s['id'] for s in D.vybrat_servery([chuzhaya_5090, server(2, price=6), belaya_4090], 3, papka=spiski)] == [7])
ok('две свободные белые — обе, чужих нет', sorted(s['id'] for s in D.vybrat_servery([chuzhaya_5090, belaya_4090, server(8, price=11)], 3, papka=spiski)) == [7, 8])
ok('белая занята — чужие НЕ берутся (владелец TG 6732: «нет белой — значит нет»)', D.vybrat_servery([chuzhaya_5090, dict(belaya_4090, rented=True)], 3, papka=spiski) == [])
ok('карту просили явно — белая другой карты не берётся', D.vybrat_server([belaya_4090], gpu='1x NVIDIA GeForce RTX 5090', papka=spiski) is None)
ok('не белая 4090 по-прежнему отсекается по карте', D.vybrat_server([server(5, gpu=KARTA_4090)], papka=pusto) is None)
ok('белых в списке нет — не берём никого (по умолчанию только белые)', D.vybrat_server([chuzhaya_5090], papka=pusto) is None)
print(f'проверок {bylo}, ошибок {oshibok}')
sys.exit(1 if oshibok else 0)
