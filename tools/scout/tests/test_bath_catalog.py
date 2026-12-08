#!/usr/bin/env python3
"""Сантехника в каталоге (T-20261208-20, Санок): роль по разделу сайта и по главному слову названия, размеры из названия
и описания без выдумок, и что новые роли не попадают туда, где стоят деньги или мебель гостиной. Без БД и сети.

  python3 tools/scout/tests/test_bath_catalog.py
"""
import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_bath_catalog')                                  # временное — в REMLAB_TMP, с уборкой
import asset_strategy  # noqa: E402
import bath_dims as B  # noqa: E402
import category_map as CM  # noqa: E402
import dim_resolver  # noqa: E402
import load3  # noqa: E402
import render_strategy  # noqa: E402
import rules0  # noqa: E402

SANOK = 109882


def url(section: str) -> str:
    return f'https://sanok.ru/{section}/kartochka'


def dims(role: str, name: str, desc: str = '') -> dict:
    d = dim_resolver.resolve(SANOK, name, {}, role, desc=desc)[0]
    return {k: v for k, v in d.items() if v is not None}


def offer(section: str, name: str, desc: str = '', mid: int = SANOK) -> dict:
    el = ET.Element('offer', id='1', merchant_id=str(mid))
    link = 'https://ad.example/g/?mid=%d&goto=%s' % (mid, urllib.parse.quote(url(section), safe=''))
    for tag, text in (('url', link), ('name', name), ('description', desc), ('price', '100'), ('categoryId', '7')):
        ET.SubElement(el, tag).text = text
    return load3.assign(load3.parse_offer(el, {}), {}, set())


class Roles(unittest.TestCase):
    def test_section_gives_each_of_eight_types(self):
        for section, name, role in (
                ('unitazi/napolnie-unitazi', 'Унитаз напольный Roca Gap', B.R_TOILET),
                ('vanny/akrilovye', 'Акриловая ванна Triton Стандарт 120х70', B.R_BATH),
                ('mebel-dlya-vannoi/tumby', 'Тумба с раковиной Aquanet Лидс 50', B.R_VANITY),
                ('rakovini/nakladnie-rakovini', 'Раковина Duravit D-Code', B.R_SINK),
                ('dushevye-kabiny/dushevie-ugolki', 'Душевой уголок Elegansa 90x90', B.R_SHOWER),
                ('polotencesushiteli/vodjanie', 'Полотенцесушитель водяной Двин R 60x40', B.R_TOWEL),
                ('mebel-dlya-vannoi/zerkal-nye-shkafy', 'Зеркало-шкаф Aquanet Орлеан 50', B.R_MIRROR),
                ('mebel-dlya-vannoi/shkafy-kolonny', 'Шкаф-колонна Roca The Gap', B.R_PENAL)):
            self.assertEqual(CM.bath_role(name, url(section))[0], role, name)
        self.assertEqual({r for r in CM.BATH_SECTIONS.values()}, set(B.BATH_ROLES))

    def test_type_word_inside_accessory_does_not_count(self):
        # слово типа есть, предмет другой: ни по разделу магазина, ни по названию
        for section, name in (
                ('smesiteli/dlja-rakovini', 'Смеситель для раковины Grohe'),
                ('installyacii/dlya-podvesnyh-unitazov', 'Инсталляция для унитаза Geberit'),
                ('dushevye-kabiny/shtori-dlja-vannoj', 'Шторка на ванну Ravak'),
                ('dushevye-kabiny/poddoni-dlja-dusha', 'Поддон для душевой кабины Timo'),
                ('mojki/mk', 'Мойка кухонная'),
                ('unitazi/detskie-unitazi', 'Унитаз детский Sanita'),
                ('santehnika-iz-nerjaveiki/rakoviny', 'Раковина из нержавеющей стали'),
                ('dushevye-kabiny/dushevie-dveri-ograzhdenija', 'Стекло для двери WasserKRAFT 120x200 см'),
                ('novyi-razdel', 'Смеситель для ванны'), ('novyi-razdel', 'Инсталляция для унитаза'),
                ('novyi-razdel', 'Шторка на ванну'), ('novyi-razdel', 'Сиденье для унитаза')):
            self.assertIsNone(CM.bath_role(name, url(section))[0], f'{section}: {name}')

    def test_name_is_fallback_for_unseen_section(self):
        for name, role in (('Навесной | подвесной  унитаз Laufen Pro', B.R_TOILET), ('Акриловая ванна X 170x70', B.R_BATH),
                           ('Тумба под раковину Am.Pm Gem 60', B.R_VANITY), ('Шкаф-колонна Санта Родос 30', B.R_PENAL),
                           ('Шкаф зеркальный Aqwella Neo', B.R_MIRROR), ('Душевая кабина Timo', B.R_SHOWER)):
            self.assertEqual(CM.bath_role(name, url('novyi-razdel'))[0], role, name)

    def test_loader_takes_bath_shop_by_section_and_leaves_others(self):
        o = offer('vanny/stalnye', 'Стальная ванна Koller Pool 160x70')
        self.assertEqual((o['role'], o['accepted'], o['dims']['w'], o['dims']['d']), (B.R_BATH, True, 160, 70))
        o = offer('smesiteli/dlja-vanni', 'Смеситель для ванны')
        self.assertEqual((o['role'], o['accepted']), (None, False))
        other = offer('vanny/stalnye', 'Стальная ванна Koller Pool 160x70', mid=999)   # не сантехнический магазин
        self.assertEqual((other['role'], other['accepted'], other['desc_full']), (None, False, None))

    def test_size_at_the_end_of_long_description(self):
        o = offer('unitazi/napolnie-unitazi', 'Унитаз Sanita', 'x ' * 1500 + 'Размер 612x360x755')
        self.assertEqual((o['dims']['w'], o['dims']['d'], o['dims']['h']), (36, 61.2, 75.5))
        self.assertEqual(len(o['desc']), load3.DESC_MAX)           # в базу описание идёт обрезанным, как раньше


class Sizes(unittest.TestCase):
    def test_title_pair_and_single_number(self):
        self.assertEqual(dims(B.R_BATH, 'Акриловая ванна Triton Стандарт 120х70'), {'w': 120, 'd': 70})
        self.assertEqual(dims(B.R_BATH, 'Акриловая ванна Ravak FREEDOM O 1690х800 XC00100020'), {'w': 169, 'd': 80})
        self.assertEqual(dims(B.R_BATH, 'Чугунная ванна Byon B13 130x70x42'), {'w': 130, 'd': 70, 'h': 42})
        self.assertEqual(dims(B.R_BATH, 'Акриловая ванна Cersanit Joanna 160 63338'), {'w': 160})
        self.assertEqual(dims(B.R_MIRROR, 'Зеркало Акватон Ария 50'), {'w': 50})
        self.assertEqual(dims(B.R_MIRROR, 'Зеркало-шкаф Style Line Виола 50/С ЛС-00000117'), {'w': 50})
        self.assertEqual(dims(B.R_PENAL, 'Пенал Aquanet Латина 35 R белый 179606'), {'w': 35})
        self.assertEqual(dims(B.R_VANITY, 'Тумба под раковину Am.Pm Gem 75 см M90FSX07522WG'), {'w': 75})

    def test_model_numbers_are_not_sizes(self):
        for role, name in ((B.R_MIRROR, 'Зеркало Aquanet Палермо 12085 LED 196647'),
                           (B.R_MIRROR, 'Зеркало с подсветкой 36W G3'), (B.R_VANITY, 'Тумба Villeroy A890 00 B3'),
                           (B.R_PENAL, 'Шкаф-пенал Aqwella Ankona An.05.35/W'),
                           (B.R_VANITY, 'Тумба с раковиной Aquanet Токио 120 L 2 дверцы 239211 58 см'),   # два числа
                           (B.R_TOILET, 'Унитаз Roca 342537000+341520000'), (B.R_SINK, 'Раковина Dreja 5972 Norm 125')):
            self.assertEqual(dims(role, name), {}, name)

    def test_described_sizes_by_labels(self):
        self.assertEqual(dims(B.R_BATH, 'Акриловая ванна Тритон Бэлла R',
                              'Длина: 1400 мм Ширина: 750 мм Высота: 600 мм Глубина: 420 мм'), {'w': 140, 'd': 75, 'h': 60})
        self.assertEqual(dims(B.R_VANITY, 'Тумба Aqwella', 'Размеры (Ш*В*Г): 700*875*340&nbsp;мм'), {'w': 70, 'd': 34, 'h': 87.5})
        self.assertEqual(dims(B.R_SINK, 'Раковина Creavit', 'Размер: Ш38,5*Г38,5*В14 см'), {'w': 38.5, 'd': 38.5, 'h': 14})
        self.assertEqual(dims(B.R_PENAL, 'Пенал Runo', 'Ширина, см: 35 Глубина, см: 31 Высота, см: 190'), {'w': 35, 'd': 31, 'h': 190})
        self.assertEqual(dims(B.R_SHOWER, 'Душевая кабина Timo', 'Габариты (ШхВхД): 120x220x90 см'), {'w': 120, 'd': 90, 'h': 220})
        self.assertEqual(dims(B.R_SHOWER, 'Душевая кабина Timo', 'Толщина стекла: 6 мм Высота поддона: 15 см'), {})

    def test_unlabeled_description(self):
        self.assertEqual(dims(B.R_TOILET, 'Унитаз Sanita', 'Размер 612x360x755'), {'w': 36, 'd': 61.2, 'h': 75.5})
        self.assertEqual(dims(B.R_TOILET, 'Унитаз Sanita', 'Размер бачка: 348х344 мм'), {})
        self.assertEqual(dims(B.R_SINK, 'Раковина GROHE', 'санитарный фарфор 609 x 442 мм'), {'w': 60.9, 'd': 44.2})
        self.assertEqual(dims(B.R_VANITY, 'Тумба X', 'в комплекте раковина 60х42см'), {})       # размер не тумбы
        self.assertEqual(dims(B.R_PENAL, 'Шкаф-пенал Aqwella', 'Размер: 1200*350*250 мм'), {})  # порядок осей другой
        self.assertEqual(dims(B.R_MIRROR, 'Зеркало X', 'Размер: 50*16*85 см'), {'w': 50, 'd': 16, 'h': 85})

    def test_axis_order(self):
        self.assertEqual(dims(B.R_SHOWER, 'Душевой уголок RGW 110x80'), {'w': 110, 'd': 80})
        self.assertEqual(dims(B.R_SHOWER, 'Душевая дверь Kermi 90x200 см'), {'w': 90, 'h': 200})
        self.assertEqual(dims(B.R_TOWEL, 'Полотенцесушитель водяной Ника Curve 100x40-4'), {'h': 100, 'w': 40})
        self.assertEqual(dims(B.R_TOWEL, 'Водяной полотенцесушитель Energy Prestige 800х300'), {'h': 80, 'w': 30})
        self.assertEqual(dims(B.R_TOWEL, 'Водяной полотенцесушитель Terminus Фокстрот 500*600'), {})   # порядок не установлен
        self.assertEqual(dims(B.R_SINK, 'Раковина Creavit Sedef, 45*60 см', 'Размер: Ш60*Г45,2*В19,3 см'),
                         {'w': 60, 'd': 45.2, 'h': 19.3})
        self.assertEqual(dims(B.R_SINK, 'Раковина Sanita Quadro 60', 'Длина: 470 мм Ширина: 609 мм'), {'w': 60.9, 'd': 47})

    def test_series_description_does_not_override_title(self):
        self.assertEqual(dims(B.R_BATH, 'Акриловая ванна Joanna 170x70', 'Длина: 1400 мм Ширина: 700 мм'), {'w': 170, 'd': 70})
        self.assertEqual(dims(B.R_VANITY, 'Тумба Dreja 100', 'Ширина, см: 60 Глубина, см: 40'), {'w': 100})

    def test_evidence_names_the_source(self):
        _, ev, summary = dim_resolver.resolve(SANOK, 'Пенал Aquanet 35', {}, B.R_PENAL)
        self.assertEqual((ev['w']['source'], summary), ('title-single', 'title-single:1'))


class NoSideEffects(unittest.TestCase):
    def test_no_paid_mesh_and_no_3d(self):
        for role in B.BATH_ROLES:
            self.assertEqual(asset_strategy.strategy(role), 'none', role)
            self.assertEqual(render_strategy.strategy(role), 'none', role)
        self.assertEqual(asset_strategy.strategy('диван'), 'hunyuan3d')
        self.assertEqual(asset_strategy.strategy('зеркало'), 'procedural_plane')

    def test_living_pool_for_paid_enrichment_excludes_bath(self):
        with mock.patch.object(rules0, '_rows', return_value=[]) as rows:
            rules0.pool()
        q = rows.call_args[0][0]
        for role in B.BATH_ROLES:
            self.assertIn(f"'{role}'", q)
        self.assertIn('p.cat_role not in (', q)

    def test_flat_items_get_no_typical_depth(self):
        for role, name, flat in ((B.R_SHOWER, 'Душевая дверь Kermi 90x200', True), (B.R_SHOWER, 'Душевой уголок RGW', False),
                                 (B.R_SHOWER, 'Душевая кабина Timo', False), (B.R_MIRROR, 'Зеркало Dreja 65', True),
                                 (B.R_MIRROR, 'Зеркало-шкаф Aquanet 50', False), (B.R_MIRROR, 'Шкаф зеркальный Neo', False),
                                 ('диван', 'Диван с дверцей', False), ('зеркало', 'Зеркало настенное', False)):
            self.assertEqual(B.flat_item(role, name), flat, name)

    def test_room_profiles_do_not_use_bath_roles(self):
        paths = glob.glob(os.path.join(SCOUT, 'rules', 'profiles', '*.json'))
        self.assertTrue(paths)
        for path in paths:
            with open(path, encoding='utf-8') as f:
                text = f.read()
            for role in B.BATH_ROLES:
                self.assertNotIn(f'"{role}"', text, f'{os.path.basename(path)}: {role}')

    def test_category_map_apply_keeps_bath_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'roles.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump({'1:2': {'mid': 1, 'id': '2', 'role': 'диван'}}, f)
            sent = []

            def run(cmd, **kw):
                sent.append(kw.get('input') or '')
                return subprocess.CompletedProcess(cmd, 0, '0', '')

            with mock.patch.object(CM, 'OUT', path), mock.patch.object(CM.subprocess, 'run', run), redirect_stdout(StringIO()):
                CM.apply()
        sql = next(s for s in sent if s.startswith('begin;'))
        self.assertEqual(sql.count(f'p.shop_mid in ({SANOK})'), 2)       # и сброс роли, и запись из карты


if __name__ == '__main__':
    unittest.main()
