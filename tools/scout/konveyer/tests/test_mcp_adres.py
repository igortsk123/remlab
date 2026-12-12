"""Поиск нового адреса товара в MCP, когда старый пуст (TG 5540): берём только то же название, тот же вид и несъехавшие размеры; не угадываем. Без сети."""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))
from tools.scout.konveyer import mcp_adres as M  # noqa: E402

NAZV = 'Комод divan.ru Изи 80x91 Оливковый'
SSYLKA = 'https://xf.gdeslon.ru/cm/x/?mid=1&goto=https%3A%2F%2Fwww.divan.ru%2Fproduct%2Fkomod-staryj-art--1%3Ferid%3Dz'
RAZM = {'sh': 80, 'g': 40, 'v': 91}


def _mcp(tovary: dict, poisk: list):
    def call(name, args):
        return tovary.get(args['slug'], {}) if name == 'divan_get_product' else {'products': poisk}
    return call


def _t(sh=80, g=40, v=91):
    return {'images': ['u'], 'characteristics': [{'name': 'Длина', 'value': str(sh)}, {'name': 'Ширина', 'value': str(g)}, {'name': 'Высота', 'value': str(v)}]}


def _k(slug, name='Изи 80x91 Оливковый', type_='Комод'):
    return {'slug': slug, 'name': name, 'type': type_}


def test_slug_iz_ssylki_fida():
    assert M.slug_iz_ssylki(SSYLKA) == 'komod-staryj-art--1'
    assert M.slug_iz_ssylki('https://www.divan.ru/product/abc?erid=1') == 'abc' and M.slug_iz_ssylki('') == ''


def test_staryj_adres_zhiv_poisk_ne_nuzhen():
    r = M.najti(_mcp({'komod-staryj-art--1': _t()}, []), NAZV, SSYLKA, RAZM)
    assert (r['sostoyanie'], r['slug']) == ('staryj', 'komod-staryj-art--1'), r


def test_novyj_adres_tolko_to_zhe_nazvanie_vid_i_razmery():
    poisk = [_k('latte', 'Изи 80x91 Латте'), _k('shkaf', type_='Шкаф'), _k('drugoj-razmer'), _k('novyj')]
    tov = {'latte': _t(), 'shkaf': _t(), 'drugoj-razmer': _t(sh=158), 'novyj': _t()}
    r = M.najti(_mcp(tov, poisk), NAZV, SSYLKA, RAZM)
    assert (r['sostoyanie'], r['slug'], r['kandidaty']) == ('novyj', 'novyj', ['novyj']), r


def test_net_i_neodnoznachno_ne_ugadyvaem():
    assert M.najti(_mcp({}, [_k('latte', 'Изи 80x91 Латте')]), NAZV, SSYLKA, RAZM)['sostoyanie'] == 'net'
    r = M.najti(_mcp({'a': _t(), 'b': _t()}, [_k('a'), _k('b')]), NAZV, SSYLKA, RAZM)
    assert r['sostoyanie'] == 'neodnoznachno' and r['slug'] == '' and r['kandidaty'] == ['a', 'b'], r
