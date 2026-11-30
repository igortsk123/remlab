"""Сторож «K of N» (tools/ops/kn_flag_check.py): флаг вкл + раннер снимка не читает kvartira_kn → тревога; в остальных сочетаниях тихо.
  python -m pytest tools/ops/tests/test_kn_flag_check.py -q"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import kn_flag_check as K  # noqa: E402

OLD = "def addendum(plans, sid):\n    d = json.load(open('%s/%s/listing.json' % (plans, sid)))\n    return 'From the listing: %s' % d['obyavlenie']['dlya_llm']\n"
NEW = "def addendum(plans, sid):\n    d = json.load(open('%s/%s/listing.json' % (plans, sid)))\n    kn = d['obyavlenie'].get('kvartira_kn')\n    return 'x %s' % kn\n"


def mk(tmp, enabled, runner_src, pointer=True):
    root = tmp / 'repo'
    (root / 'tools' / 'scout' / 'rules').mkdir(parents=True)
    (root / 'tools' / 'scout' / 'rules' / 'try-pripiska.json').write_text(json.dumps({'enabled': enabled}), encoding='utf-8')
    vor = tmp / 'voronka'
    snap = vor / 'versii-kandidat' / 'snimok-1'
    snap.mkdir(parents=True)
    if runner_src is not None:
        (snap / 'run_sb100.agent.py').write_text(runner_src, encoding='utf-8')
    if pointer:
        (vor / 'ZHIVOY').write_text('versii-kandidat/snimok-1\nabc\n', encoding='utf-8')
    return str(root), str(vor / 'ZHIVOY')


def test_flag_vkl_runner_ne_chitaet_trevoga(tmp_path):
    root, z = mk(tmp_path, True, OLD)
    rc, msg = K.check(root, z)
    assert rc == 1 and 'ТРЕВОГА' in msg and 'snimok-1' in msg


def test_flag_vkl_runner_chitaet_ok(tmp_path):
    root, z = mk(tmp_path, True, NEW)
    assert K.check(root, z)[0] == 0


def test_flag_vykl_tiho_pri_lyubom_runnere(tmp_path):
    for src in (OLD, NEW):
        root, z = mk(tmp_path / str(len(src)), False, src)
        assert K.check(root, z)[0] == 0


def test_ne_prochitano_eto_tozhe_trevoga_obhoda(tmp_path):
    root, z = mk(tmp_path, True, None)                       # раннера нет
    assert K.check(root, z)[0] == 2
    root, z = mk(tmp_path / 'b', True, 'x = 1\n')            # функции addendum нет
    assert K.check(root, z)[0] == 2
    root, z = mk(tmp_path / 'c', True, OLD, pointer=False)   # указателя нет
    assert K.check(root, z)[0] == 2
    assert K.check(str(tmp_path / 'нет-репо'), z)[0] == 2    # файла правил нет


def test_snap_vmesto_ukazatelya(tmp_path):
    root, _z = mk(tmp_path, True, OLD)
    assert K.check(root, str(tmp_path / 'нет'), snap=str(tmp_path / 'voronka' / 'versii-kandidat' / 'snimok-1'))[0] == 1


def test_flag_tolko_literal_true(tmp_path):
    root, z = mk(tmp_path, 'true', OLD)                      # строка «true» — не включено, как try_pripiska.vklyucheno
    assert K.check(root, z)[0] == 0


def test_boevoj_fajl_pravil_repo_chitaetsya():
    """боевой файл правил репо читается и даёт булево (не None): сторож не слепой; значение флага тест не фиксирует — его включает директор"""
    assert isinstance(K.flag_on(K.ROOT), bool)
