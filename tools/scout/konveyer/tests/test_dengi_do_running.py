"""Строка хода «ждём running»: у Clore деньги идут с заказа, у Salad — только с running (22.12: Clore списал 0,37 + 0,10 долл. за 45 мин ожидания образа, а лог писал «$0»)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'salad', 'trellis'))

import trellis_trial as TT  # noqa: E402


def test_salad_do_running_dengi_net():
    assert TT.tekst_deneg_do_running(False) == 'деньги $0 до running'


def test_clore_pishet_pravdu_pro_dengi():
    t = TT.tekst_deneg_do_running(True)
    assert '$0' not in t and 'списывает с заказа' in t and '0,10' in t


def test_stroka_hoda_beret_tekst_iz_funkcii():
    src = open(TT.__file__, encoding='utf-8').read()
    assert "tekst_deneg_do_running('diag' in i0)" in src and '(деньги $0 до running)' not in src
