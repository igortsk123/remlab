"""Садовые столы и кресла получают свои роли (владелец TG 3134); стулья и комплекты — нет."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import category_map as cm  # noqa: E402
import load3  # noqa: E402


@pytest.mark.parametrize('path, role', [
    ('Мебель / Садовая мебель / Садовые столы', 'стол садовый'),
    ('Мебель / Садовая мебель / Садовые кресла и стулья', 'кресло садовое'),
    ('Мебель / Садовая мебель / Комплекты садовой мебели', None),
    ('Мебель / Садовая мебель / Подушки для садовой мебели', None),
    ('Товары для сада / Садовый инструмент', None),
])
def test_vetka(path, role):
    assert cm.classify(path)[0] == role


@pytest.mark.parametrize('role, name, itog', [
    ('стол садовый', 'Стол Элластик пласт овальный бежевый', 'стол садовый'),
    ('стол садовый', 'Cтол для пикника Rohman Java', 'стол садовый'),          # латинская C из фида
    ('стол садовый', 'Декоративный столик с мозаикой', 'стол садовый'),
    ('стол садовый', 'Комплект мебели: стол и 2 стула', None),
    ('кресло садовое', 'Кресло Rainbow Kennedy темно-серое', 'кресло садовое'),
    ('кресло садовое', 'Стул садовый металлический белый', None),
    ('кресло садовое', 'Стул-кресло складной', None),
    ('диван', 'Стул', 'диван'),                                                 # чужие роли правило не трогает
])
def test_tip_po_nazvaniyu(role, name, itog):
    assert cm.garden_role(role, name)[0] == itog


@pytest.mark.parametrize('name, role', [('Кресло Bizzotto Belmar угольное', 'кресло садовое'), ('Стул Siesta Mila черный', None)])
def test_zagruzchik(name, role):
    o = {'mid': 99272, 'cid': '6993', 'name': name, 'params': {'Длина': '60', 'Ширина': '58', 'Высота': '88'}, 'price': 1,
         'direct_url': '', 'desc_full': ''}
    a = load3.assign(o, {(99272, '6993'): 'кресло садовое'}, {(99272, '6993')})
    assert a['role'] == role and a['accepted']
