#!/usr/bin/env python3
"""Z195: классификация товаров по фидам (tools/scout/z195_klassifikaciya.py). Только чтение, без БД и сети: фиктивные названия в памяти.

  python3 tools/scout/tests/test_z195_klassifikaciya.py
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_z195_klassifikaciya')   # временное — в REMLAB_TMP (правило test_tmp_hygiene)
import z195_klassifikaciya as Z  # noqa: E402


class Z195(unittest.TestCase):
    def test_selftest(self):
        self.assertEqual(Z.selftest(), 0)

    def test_first_family_ignores_accessory_and_brand(self):
        self.assertEqual(Z.first_family('Диван со столиком')[0], 'диван')
        self.assertEqual(Z.first_family('Зеркало для комода')[0], 'зеркало')
        self.assertIsNone(Z.first_family('Столешница дубовая')[0])
        self.assertIsNone(Z.first_family('Диванофф Нова')[0])

    def test_verdict_levels(self):
        self.assertEqual(Z.verdict('диван', 'Диван-кровать Нова')[0], 'подтверждён')
        self.assertEqual(Z.verdict('диван', 'Нова Лайт 200')[0], 'только_категория')
        self.assertEqual(Z.verdict('кресло', 'Диван прямой')[0], 'мягкое')
        self.assertEqual(Z.verdict('шкаф', 'Стол обеденный')[0], 'жёсткое')
        self.assertEqual(Z.verdict(None, 'Диван')[0], 'без_типа')

    def test_shop_param_counts_and_wins_when_worse(self):
        self.assertEqual(Z.verdict('стул', 'Модель Альфа', '{"Тип": "Кресла"}')[0], 'мягкое')
        self.assertEqual(Z.verdict('стул', 'Стул Альфа', '{"Назначение": "Для кухни"}')[0], 'подтверждён')   # «Назначение» типом не считается

    def test_pick_examples_spreads_pairs_and_hard_first(self):
        rows = [{'v': 'мягкое', 'cat_role': 'комод', 'nf': 'тумба', 'pf': None, 'external_id': str(i)} for i in range(30)]
        rows.append({'v': 'жёсткое', 'cat_role': 'шкаф', 'nf': 'стол', 'pf': None, 'external_id': 'x'})
        got = Z.pick_examples(rows, 10)
        self.assertEqual(len(got), 10)
        self.assertEqual(got[0]['v'], 'жёсткое')

    def test_every_role_has_group(self):
        for role, fams in Z.ROLE_OK.items():
            for f in fams:
                self.assertIn(f, Z.GROUP, f'{role}: семья {f} без класса')


if __name__ == '__main__':
    unittest.main()
