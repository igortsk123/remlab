"""Временное прогона — в папке прогона на диске, а не в /tmp (tmpfs обрезал GLB при упаковке)."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
for p in (ROOT, os.path.join(ROOT, 'tools', 'scout')):
    if p not in sys.path:
        sys.path.insert(0, p)

import remlab_tmp  # noqa: E402
remlab_tmp.use('test_tmp_progona')

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402
from tools.scout.konveyer import shag_upak as U  # noqa: E402

CFG = {'poryadok': ['a'], 'obyazatelnye': ['a'], 'shagi': {'a': {'modul': 'x.a', 'vhod': [], 'mashina': False, 'versiya': '1'}}}
NOMER = '99272:10883900372479286161'


def _progon(papka):
    """Прогон из одного шага → что шаг видел внутри."""
    videl = {}

    def shag(t, k):
        videl.update(TMPDIR=os.environ.get('TMPDIR'), SLIM_TMP=os.environ.get('SLIM_TMP'), tempfile=tempfile.gettempdir(), upak=U._tmp_dir())
        return K.ne_provereno('проверяем только окружение')

    R.vypolnit([NOMER], K.Kontekst(papka_progona=papka, versiya_koda='test'), CFG, {'a': (shag, '1')}, log=lambda *a: None)
    return videl


def _chisto(monkeypatch):
    monkeypatch.delenv('TMPDIR', raising=False)
    monkeypatch.delenv('SLIM_TMP', raising=False)
    monkeypatch.setattr(tempfile, 'tempdir', None)


def test_ne_zadany_v_papku_progona_i_nazad(tmp_path, monkeypatch):
    _chisto(monkeypatch)
    monkeypatch.setattr(R, 'PLOHIE_DLYA_TMP', ())                                   # tmp_path сам лежит во временном
    papka = str(tmp_path / 'progon')
    d = os.path.join(os.path.realpath(papka), '.tmp')
    assert _progon(papka) == {'TMPDIR': d, 'SLIM_TMP': d, 'tempfile': d, 'upak': d}
    assert 'TMPDIR' not in os.environ and 'SLIM_TMP' not in os.environ and tempfile.tempdir is None
    assert not os.path.exists(d), 'пустая .tmp убрана'


def test_zadannye_ne_peretiraem(tmp_path, monkeypatch):
    _chisto(monkeypatch)
    svoj = tmp_path / 'svoj'
    svoj.mkdir()
    monkeypatch.setenv('TMPDIR', str(svoj))
    monkeypatch.setenv('SLIM_TMP', str(svoj))
    v = _progon(str(tmp_path / 'progon'))
    assert (v['TMPDIR'], v['SLIM_TMP'], v['upak']) == (str(svoj),) * 3
    assert not (tmp_path / 'progon' / '.tmp').exists()


def test_papka_na_plohom_meste_obshchee_pravilo(tmp_path, monkeypatch):
    _chisto(monkeypatch)
    disk = tmp_path / 'disk'
    disk.mkdir()
    monkeypatch.setattr(R, 'PLOHIE_DLYA_TMP', (os.path.realpath(str(tmp_path)),))
    monkeypatch.setattr(R.RTMP, 'root', lambda env=None: str(disk))
    v = _progon(str(tmp_path / 'progon'))
    assert (v['TMPDIR'], v['SLIM_TMP'], v['tempfile']) == (str(disk),) * 3
    assert disk.is_dir(), 'общую папку не убираем'
    monkeypatch.setattr(R.RTMP, 'root', lambda env=None: None)                      # CI: общего места нет — не трогаем
    v = _progon(str(tmp_path / 'progon2'))
    assert v['TMPDIR'] is None and v['SLIM_TMP'] is None


def test_plohie_mesta():
    for put in ('/tmp/x', '/mnt/hdd/remlab-logs/x', '/dev/shm/x'):
        assert R.tmp_progona(put) != os.path.join(put, '.tmp'), put
    assert R.tmp_progona('/home/pakar/net-takoj-papki/k3') == '/home/pakar/net-takoj-papki/k3/.tmp'    # боевые папки тут не брать: их переносят ссылкой на HDD


def test_papka_ssylkoj_na_vtoroj_disk(tmp_path, monkeypatch):
    """Папку прогона перенесли на второй диск и оставили ссылку: временное — в общем месте (на полный HDD его не заводим)."""
    hdd = tmp_path / 'hdd'
    hdd.mkdir()
    (tmp_path / 'progon').symlink_to(hdd)
    monkeypatch.setattr(R, 'PLOHIE_DLYA_TMP', (os.path.realpath(str(hdd)),))
    monkeypatch.setattr(R.RTMP, 'root', lambda env=None: '/obshchee')
    assert R.tmp_progona(str(tmp_path / 'progon')) == '/obshchee'
