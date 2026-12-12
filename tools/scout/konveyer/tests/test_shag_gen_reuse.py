"""Ключ dop `gen_reuse` → `--reuse` в команде драйвера; без ключа команда прежняя."""
from tools.scout.konveyer import shag_gen as G


def _kom(dop):
    return G.komanda('odno', dop, '/s', '1:2', '/o', 'sufx', 0.3, 'fit')[0]


def test_reuse_ne_vlijaet_bez_klyucha():
    assert '--reuse' not in _kom({})


def test_reuse_true_i_imya():
    assert _kom({'gen_reuse': True})[-1] == '--reuse'
    k = _kom({'gen_reuse': 'trial-x-1'})
    assert k[-2:] == ['--reuse', 'trial-x-1']


def test_reuse_gashenie_po_summary():
    import inspect
    src = inspect.getsource(G)
    assert "dop.get('gen_reuse')" in src and 'stop_verified' in src
