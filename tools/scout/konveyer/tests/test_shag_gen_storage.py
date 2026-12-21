"""Диск машины Salad — параметром (владелец/директор 21.12, ❓7): ключ dop `gen_storage_gib` → `--storage-gib N` драйвера; драйвер ставит его в storage_amount группы
поверх профиля. Повод: к6 v2 (29,8 ГиБ сжато, около 42 распаковано) на 80 ГиБ — три машины подряд встали на распаковке после 100 % загрузки."""
import os
import sys

from tools.scout.konveyer import shag_gen as G

sys.path.insert(0, G.TRELLIS_DIR)
import trellis_trial as T  # noqa: E402


def _kom(dop, put='odno'):
    return G.komanda(put, dop, '/s', '1:2', '/o', 'sufx', 0.3, 'fit')[0]


def test_bez_klyucha_komanda_prezhnyaya():
    assert '--storage-gib' not in _kom({})


def test_klyuch_dayot_gib():
    k = _kom({'gen_storage_gib': 150})
    assert k[k.index('--storage-gib') + 1] == '150'


def test_na_clore_ne_peredayotsya():
    assert '--storage-gib' not in _kom({'gen_storage_gib': 150, 'ploshchadka': 'clore', 'clore_cena_max_h': 0.5})


def _telo(**kw):
    return T.build_body('trial-x', 'img@sha256:' + 'a' * 64, 'low', 'pixal3d-tex', 'hf', 'note', {}, **kw)


def test_drajver_stavit_disk_poverh_profilya():
    bez = _telo()['container']['resources']['storage_amount']
    s = _telo(storage_gib=150)['container']['resources']
    assert s['storage_amount'] == 150 * 2 ** 30 != bez
    assert {k: v for k, v in s.items() if k != 'storage_amount'} == {k: v for k, v in _telo()['container']['resources'].items() if k != 'storage_amount'}


def test_drajver_prinimaet_klyuch():
    src = open(os.path.join(G.TRELLIS_DIR, 'trellis_trial.py'), encoding='utf-8').read()
    assert "'--storage-gib'" in src and "storage_gib=getattr(a, 'storage_gib', None)" in src
