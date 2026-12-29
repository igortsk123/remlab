#!/usr/bin/env python3
"""Z195 п.4: слово типа из «Тип/Вид» магазина для «только по категории» (tools/scout/z195_tip_magazina.py). Только чтение, без БД и сети.

  python3 tools/scout/tests/test_z195_tip_magazina.py
"""
import csv
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_z195_tip_magazina')   # временное — в REMLAB_TMP (правило test_tmp_hygiene)
import z195_tip_magazina as P  # noqa: E402


def _row(shop, role, name, tip, ext, in_stock='t', status='active'):
    return {'shop_mid': '1', 'external_id': ext, 'shop': shop, 'cat_role': role, 'name': name, 'status': status,
            'in_stock': in_stock, 'params_tip': json.dumps(tip, ensure_ascii=False) if tip is not None else ''}


class Z195P4(unittest.TestCase):
    def test_selftest(self):
        self.assertEqual(P.selftest(), 0)

    def test_classes(self):
        self.assertEqual(P.predlozhenie('растение', json.dumps({'Тип': 'Цветы | Цветы'}))[0], 'подтверждает')
        self.assertEqual(P.predlozhenie('лампа', json.dumps({'Тип': 'Абажур'}))[0], 'другая_вещь')
        self.assertEqual(P.predlozhenie('шкаф', json.dumps({'Тип': 'гардеробная'}))[0::3], ('другая_роль', 'гардеробная система'))
        self.assertIsNone(P.predlozhenie('диван', json.dumps({'Назначение': 'Для гостиной'})))   # «Назначение» — не тип

    def test_report_on_fiction(self):
        rows = [
            _row('s1', 'растение', 'Нечто зелёное 40', {'Тип': 'Цветы'}, 'a'),
            _row('s1', 'лампа', 'Нечто светлое', {'Тип': 'Абажур'}, 'b'),
            _row('s2', 'диван', 'Нова Лайт 200', {}, 'c'),                       # слова типа у магазина нет
            _row('s2', 'диван', 'Диван Нова', {'Тип': 'Диваны'}, 'd'),           # подтверждён по названию — не «только категория»
            _row('s1', 'растение', 'Нечто зелёное 41', {'Тип': 'Цветы'}, 'e', in_stock='f'),   # не в наличии — не берём
        ]
        with tempfile.TemporaryDirectory(prefix='rt-p4-') as d:
            p = os.path.join(d, 'p4-test.csv')
            with open(p, 'w', encoding='utf-8', newline='') as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)
            out = os.path.join(d, 'out')
            self.assertEqual(P.main_report(p, out), 0)
            with open(os.path.join(out, 'p4-svodka.json'), encoding='utf-8') as f:
                sv = json.load(f)
            with open(os.path.join(out, 'p4-predlozhenie.tsv'), encoding='utf-8') as f:
                self.assertEqual(len(f.read().splitlines()), 3)   # шапка + 2 строки
        self.assertEqual(sv['только_категория'], 3)          # a, b, c
        self.assertEqual(sv['у_магазина_есть_слово_типа'], 2)
        self.assertEqual(sv['у_магазина_слова_типа_нет'], 1)
        self.assertEqual(sv['по_решению'], {'подтверждает': 1, 'другая_вещь': 1})


if __name__ == '__main__':
    unittest.main(verbosity=2)
