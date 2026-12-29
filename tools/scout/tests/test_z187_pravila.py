#!/usr/bin/env python3
"""Z187: правила «магазин × тип» по размерам, решения по нарушителям, готовые модели (tools/scout/z187_pravila.py). Только чтение, без БД и сети:
фиктивные карточки в памяти.

  python3 tools/scout/tests/test_z187_pravila.py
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
remlab_tmp.use('test_z187_pravila')   # временное — в REMLAB_TMP (правило test_tmp_hygiene)
import z187_pravila as Z  # noqa: E402


def row(sku, shop, tip, name, p, w=None, d=None, h=None, ev=None):
    return {'sku': sku, 'shop': shop, 'tip': tip, 'name': name, 'cat': '', 'w': w, 'd': d, 'h': h, 'dia': None, 'src': 'plaus', 'ev': ev or {},
            'in_stock': '', 'status': '', 'mesh': '', 'p': p}


class Z187(unittest.TestCase):
    def test_selftest_vstroennyj(self):
        self.assertEqual(Z.selftest(), 0)

    def test_troyka_v_nazvanii(self):
        self.assertEqual(Z.title_triple('Кресло TC 65х126х45 см'), (65.0, 126.0, 45.0))
        self.assertEqual(Z.title_triple('Тумба 600x450x800 мм'), (60.0, 45.0, 80.0))
        self.assertIsNone(Z.title_triple('Люстра 5х60х1 Вт'))

    def test_karta_glubina_odin_raz(self):
        pv = Z.card_prov({'Ширина': '60', 'Глубина': '177', 'Высота': '220'})
        self.assertEqual(pv['cm'], (60.0, 177.0, 220.0))
        self.assertIsNone(Z.card_prov({'Цвет': 'белый'}))

    def test_ok_perms_pravilo_tipa(self):
        rules = {'стул': [('h', 'd', 40, 1.0), ('h', 'w', 40, 1.0)]}
        # название «65х126х45»: допустимы только перестановки, где В — наибольшее число
        perms = Z.ok_perms(rules, 'стул', 'Кресло', (65.0, 126.0, 45.0))
        self.assertTrue(perms and all(p[2] == 126.0 for p in perms))
        self.assertEqual(Z.ok_perms(rules, 'стул', 'Кресло', (50.0, 50.0, 50.0)), [])

    def test_tekstil_bez_vysoty(self):
        rows = [row('a', 'hoff.ru', 'ковёр', 'Ковёр', {'Длина': '200', 'Ширина': '300'}),
                row('b', 'hoff.ru', 'ковёр', 'Ковёр', {'Цвет': 'красный'}),
                row('c', 'hoff.ru', 'диван', 'Диван', {'Длина': '200', 'Ширина': '90', 'Высота': '80'})]
        res = {(x['тип'], x['в_карточке']): x['n'] for x in Z.tekstil(rows)}
        self.assertEqual(res, {('ковёр', 'две горизонтали без высоты'): 1, ('ковёр', 'размеров нет'): 1})

    def test_edinicy_chitaet_znachenie_polya(self):
        rows = [row('a', 'tvoydom.ru', 'шкаф', 'Шкаф', {'Ширина': '1630 мм', 'Высота': '81'}, ev={'w': {'unit': 'mm', 'unit_source': 'param'}})]
        res = Z.edinicy(rows)
        have = {(x['раздел'][:8], x['единица_в_значении'], x['число']) for x in res}
        self.assertIn(('значение', 'мм', 'число > 400'), have)
        self.assertIn(('значение', 'без единицы', 'число ≤ 400'), have)

    def test_derive_rules_i_violated(self):
        rows = [row(str(i), 's', 'комод', 'Комод', {}, w=100 + i, d=50, h=80) for i in range(40)]
        rules = Z.derive_rules(rows)
        self.assertEqual(Z.violated(rules, 'комод', 'Комод', 100, 50, 80), [])
        self.assertTrue(Z.violated(rules, 'комод', 'Комод', 40, 50, 80))

    def test_read_products_csv(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, 'p.csv')
            cols = ['shop_mid', 'external_id', 'shop', 'cat_role', 'name', 'category_path', 'w_cm', 'd_cm', 'h_cm', 'len_cm', 'dia_cm', 'dims_source', 'dims_evidence',
                    'in_stock', 'status', 'last_seen', 'mesh_status', 'params_dims']
            with open(path, 'w', encoding='utf-8', newline='') as fh:
                w = csv.DictWriter(fh, fieldnames=cols)
                w.writeheader()
                w.writerow({'shop_mid': '1', 'external_id': '9', 'shop': 'x.ru', 'cat_role': 'стул', 'name': 'Стул', 'w_cm': '50', 'd_cm': '45', 'h_cm': '90',
                            'dims_evidence': '{}', 'params_dims': json.dumps({'Высота': '90'})})
            rs = Z.read_products(path)
        self.assertEqual((rs[0]['sku'], rs[0]['w'], rs[0]['h'], rs[0]['p']), ('1:9', 50.0, 90.0, {'Высота': '90'}))


if __name__ == '__main__':
    unittest.main()
