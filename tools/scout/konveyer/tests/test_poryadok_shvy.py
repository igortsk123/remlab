"""Порядок шагов со швами З15 (совет 318 P2): шаг `shvy` стоит в poryadok к2 и к4 сразу после forma и до cvet, без машины и денег; в к1 (shagi.json) и к3 его нет
(у к3 швы режет gen CLI). Без сети, Salad и денег.
    pytest tools/scout/konveyer/tests/test_poryadok_shvy.py"""
import os

import pytest

from tools.scout.konveyer import run as R

HERE = os.path.dirname(os.path.abspath(__file__))


def _konfig(imya):
    return R.zagruzit_konfig(os.path.join(HERE, '..', imya))


@pytest.mark.parametrize('imya', ['shagi-k2.json', 'shagi-k4.json'])
def test_shvy_v_poryadke_mezhdu_formoj_i_cvetom(imya):
    c = _konfig(imya)
    p = c['poryadok']
    assert p.count('shvy') == 1 and p.index('shvy') == p.index('forma') + 1 and p.index('shvy') < p.index('cvet'), p
    sh = c['shagi']['shvy']
    assert sh['mashina'] is False and sh['ocenka_dollary'] == 0.0 and sh['vhod'] == ['glb_forma', 'rgba'], sh
    assert c['zamena_vhoda']['glb_shvy'] == 'glb_forma' and c['zamena_vhoda']['glb_cvet'] == 'glb_shvy'
    assert c['shagi']['cvet']['vhod'][0] == 'glb_shvy'                      # цвет читает прорезанную форму (или ту же, если резать нечего)


@pytest.mark.parametrize('imya', ['shagi.json', 'shagi-k3.json'])
def test_shvy_ne_v_poryadke_k1_i_k3(imya):
    c = _konfig(imya)
    assert 'shvy' not in c['poryadok'], c['poryadok']
