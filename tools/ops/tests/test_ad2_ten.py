"""AD2 · тень (tools/direktor/ad2/ten_obhod.py, MIGRATION п. 5): разбор сводки директора в обоих форматах — svodka-zadachi
(«⏳ 32\\. суть — 5 %») и ручной («⏳ 76 суть, 85 %», несколько отметок в строке, «✅ 52/55/56»); сверка % с реестром."""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
import test_ad2_import  # noqa: E402,F401  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import ten_obhod as t  # noqa: E402

RUCHNAYA = ('*Обход 06:14 пт, готовность 89 %*\n'
            '✅ 47 сотня 100/100; ✅ 52/55/56 редактор — проверены (p4)\n'
            '❗ 53/72 — сотня 92 из 100; ❓122 перегнать 92\n'
            '⏳ 76 переезд AD2 (TG 7580), 85 %: тень\n'
            '⏳ 61 диск: / 27 ГБ\n'
            '❓ 118, 121, 122 — у владельца\n')


def test_ruchnaya():
    z = t.razobrat_svodku(RUCHNAYA)
    assert z == {'Z47': ('✅', 100), 'Z52': ('✅', 100), 'Z55': ('✅', 100), 'Z56': ('✅', 100), 'Z53': ('❗', None), 'Z72': ('❗', None),
                 'Z76': ('⏳', 85), 'Z61': ('⏳', None)}                    # «❓122», «❓ 118, 121» — вопросы, не задачи


def test_svodka_zadachi():
    assert t.razobrat_svodku('⏳ 32\\. 🔥 100 товаров — 5 % · ❗ стоит 5 ч\n✅ 39\\. правка — 100 %\n') == {'Z32': ('⏳', 5), 'Z39': ('✅', 100)}


def test_po_zadacham():
    pct, net, v = t.po_zadacham(RUCHNAYA, {'Z47': 100, 'Z52': 95, 'Z55': 100, 'Z56': 100, 'Z53': 90, 'Z72': 5, 'Z76': 60, 'Z61': 5})
    assert pct == {'Z52': [95, 100], 'Z76': [60, 85]} and net == [] and 'Z61' in v
