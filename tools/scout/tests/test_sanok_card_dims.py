#!/usr/bin/env python3
"""Размеры Санок с карточки магазина (T-20261210-p-sanok): разбор текста карточки и порядок осей у унитаза и раковины.
Фрагменты — с реальных карточек (10.12). Без БД и сети.

  python3 tools/scout/tests/test_sanok_card_dims.py
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import sanok_card_dims as D  # noqa: E402


def card(dhv=None, **fields):
    """HTML-карточка в том виде, как её отдаёт sanok.ru: пары «метка / значение» в ячейках, ДхШхВ — тремя звеньями."""
    rows = []
    if dhv is not None:
        parts = ['' if v is None else v for v in dhv]
        rows.append('<td>Размеры (ДхШхВ):</td><td>%s</td>' % '<span>х </span>'.join('<b>%s</b>' % p for p in parts))
        rows.append('<td>Выбор размера: </td><td>120.0×70.0×195.0</td>')
    labels = {'wid': 'Размер (ширина), см', 'depf': 'Размер (глубина), см', 'hgt': 'Высота', 'len': 'Размер (длина), см'}
    for k, v in fields.items():
        if k == 'hsup':
            rows.append('<td>Высота с ножками (h) - %s</td>' % v)
        else:
            rows.append('<td>%s:</td><td>%s</td>' % (labels[k], v))
    return '<html><body><table><tr>' + '</tr><tr>'.join(rows) + '</tr></table></body></html>'


def axes(role, page):
    got, why = D.derive(role, D.parse_card(page))
    return {k: v for k, v in got.items() if v is not None}, why


class Parse(unittest.TestCase):
    def test_dhv_units_and_empty_link(self):
        c = D.parse_card(card(['66.0см', '35.0см', '78.0см']))
        self.assertEqual(c['dhv'], (66.0, 35.0, 78.0))
        self.assertEqual(D.parse_card(card([None, '120.4см', '11.4см']))['dhv'], (None, 120.4, 11.4))
        self.assertEqual(D.parse_card(card(['365.0мм', '540.0мм', '400.0мм']))['dhv'], (36.5, 54.0, 40.0))

    def test_fields(self):
        c = D.parse_card(card(['55.0см', '44.0см', '17.0см'], wid=55, depf=45))
        self.assertEqual((c['wid'], c['depf']), (55.0, 45.0))

    def test_no_card_size(self):
        self.assertEqual(axes(D.R_TOILET, '<html>нет размеров</html>'), ({}, ''))


class Toilet(unittest.TestCase):
    def test_depth_is_the_bigger(self):
        # Roca Victoria: Д=66 (от стены), Ш=35
        self.assertEqual(axes(D.R_TOILET, card(['66.0см', '35.0см', '78.0см'])), ({'w': 35.0, 'd': 66.0, 'h': 78.0}, ''))

    def test_swapped_label_order(self):
        # Villeroy&Boch La Belle и Vitra Sento: первой стоит ширина — подпись обманывает, физика не обманывает
        self.assertEqual(axes(D.R_TOILET, card(['38.0см', '58.0см', '42.0см']))[0], {'w': 38.0, 'd': 58.0, 'h': 42.0})
        self.assertEqual(axes(D.R_TOILET, card(['365.0мм', '540.0мм', '400.0мм']))[0], {'w': 36.5, 'd': 54.0, 'h': 40.0})

    def test_one_number_empty_gives_no_w_d(self):
        self.assertEqual(axes(D.R_TOILET, card([None, '59.0см', '42.0см']))[0], {'h': 42.0})


class Sink(unittest.TestCase):
    def test_d_filled_normal_order(self):
        self.assertEqual(axes(D.R_SINK, card(['55.0см', '44.0см', '17.0см'], wid=55, depf=45))[0], {'w': 55.0, 'd': 44.0, 'h': 17.0})

    def test_swapped_order_fixed_by_fields(self):
        # Jacob Delafon Terrace: Д=49 (глубина), Ш=100 (ширина); поля карточки: ширина 100, глубина 50
        self.assertEqual(axes(D.R_SINK, card(['49.0см', '100.0см', '21.0см'], wid=100, depf=50))[0], {'w': 100.0, 'd': 49.0, 'h': 21.0})

    def test_empty_d_uses_fields_not_sh(self):
        # Д пуста: в «Ш» лежит длина (120,4), глубина — из поля «Размер (глубина)»
        self.assertEqual(axes(D.R_SINK, card([None, '120.4см', '11.4см'], wid=120, depf=45))[0], {'w': 120.0, 'd': 45.0, 'h': 11.4})

    def test_only_depth_field_picks_order_by_it(self):
        # ширины на карточке нет, глубина 50: Д=49 — это глубина, значит w=100, d=49 (а не по подписи w=49, d=100)
        self.assertEqual(axes(D.R_SINK, card(['49.0см', '100.0см', '21.0см'], depf=50))[0], {'w': 100.0, 'd': 49.0, 'h': 21.0})
        self.assertEqual(axes(D.R_SINK, card(['55.0см', '44.0см', '17.0см'], depf=45))[0], {'w': 55.0, 'd': 44.0, 'h': 17.0})

    def test_only_depth_field_contradicting_is_refused(self):
        # поле глубины 30 не согласуется ни с одним из чисел (49 и 100) в пределах 15 % — отказ, а не подпись «как есть»
        self.assertEqual(axes(D.R_SINK, card(['49.0см', '100.0см', '21.0см'], depf=30)), ({}, 'card_fields_vs_dhv'))

    def test_no_fields_takes_label_order(self):
        self.assertEqual(axes(D.R_SINK, card(['58.0см', '38.0см', None]))[0], {'w': 58.0, 'd': 38.0})

    def test_wrong_unit_on_card_is_refused(self):
        # Roca Diverta: «50.0мм х 38.0мм х 17.0мм» при полях 50 и 40 — единица на карточке неверна, значения не берём
        self.assertEqual(axes(D.R_SINK, card(['50.0мм', '38.0мм', '17.0мм'], wid=50, depf=40)), ({}, 'card_fields_vs_dhv'))


class Bath(unittest.TestCase):
    def test_v_of_dhv_is_bowl_depth_not_height(self):
        self.assertEqual(axes(D.R_BATH, card(['170.0см', '70.0см', '41.0см']))[0], {'w': 170.0, 'd': 70.0})

    def test_height_with_legs_middle_of_range(self):
        self.assertEqual(axes(D.R_BATH, card(['170.0см', '70.0см', '41.0см'], hsup='538-553 мм'))[0]['h'], 54.5)


class Towel(unittest.TestCase):
    def test_width_height_from_fields(self):
        self.assertEqual(axes(D.R_TOWEL, card([None, '57.7см', '80.0см'], wid=55, hgt=80))[0], {'w': 55.0, 'h': 80.0})


if __name__ == '__main__':
    unittest.main()
