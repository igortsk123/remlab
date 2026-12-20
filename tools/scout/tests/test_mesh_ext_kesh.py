"""Файловый кэш габаритов мешей декора (`flat215_demo._mesh_extents`, T-20261219-tur-za-11-min): тёплый замер = холодный байт в байт,
ключ меняется с поворотом и файлом модели, неудачный расчёт в файл не пишется, `MESH_EXT_CACHE=''` — без файла. Модель — настоящий GLB
(коробка trimesh) в галерее временной домашней папки."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

trimesh = pytest.importorskip('trimesh')
import flat215_demo as FD  # noqa: E402


def _gallery(home, sid='S1', yaw=30.0, size=(40.0, 25.0, 60.0)):
    d = home / 'scout-scenes' / 'mesh-pilot-gallery' / sid
    d.mkdir(parents=True, exist_ok=True)
    box = trimesh.creation.box(extents=size)
    box.apply_translation((0, size[1] / 2, 0))
    (d / 'model.glb').write_bytes(box.export(file_type='glb'))
    tv = home / 'scout-scenes' / 'mesh-topview'
    tv.mkdir(parents=True, exist_ok=True)
    (tv / 'topview.json').write_text(json.dumps({sid: {'yaw': yaw}}), encoding='utf-8')
    return d / 'model.glb'


def _fresh_process(monkeypatch):
    """Как новое задание: память процесса пуста, файл кэша читается заново."""
    for c in (FD._MESH_EXT_CACHE, FD._MESH_BASE_CACHE, FD._MESH_FRONT_CACHE):
        c.clear()
    monkeypatch.setattr(FD, '_MESH_EXT_DISK', [])


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    _fresh_process(monkeypatch)
    return tmp_path


def test_teplyj_zamer_raven_holodnomu(home, monkeypatch):
    _gallery(home)
    cold = (FD._mesh_extents('S1'), FD._mesh_base('S1'), FD._mesh_front('S1'))
    assert cold[0] and isinstance(cold[0], tuple)
    assert os.path.isfile(os.environ['MESH_EXT_CACHE'])
    _fresh_process(monkeypatch)
    calls = []
    monkeypatch.setattr(FD, '_mesh_ext_calc', lambda *a: calls.append(a) or {})
    warm = (FD._mesh_extents('S1'), FD._mesh_base('S1'), FD._mesh_front('S1'))
    assert calls == []                                   # из файла, модель не читалась
    assert warm == cold
    assert type(warm[0]) is tuple and (warm[1] is None or type(warm[1]) is tuple)


def test_klyuch_menyaetsya_s_povorotom_i_fajlom(home, monkeypatch):
    glb = _gallery(home, yaw=0.0)
    a = FD._mesh_extents('S1')
    _fresh_process(monkeypatch)
    _gallery(home, yaw=90.0)                             # поворот в каталоге ориентаций сменился (и файл переписан)
    b = FD._mesh_extents('S1')
    assert a[0] == pytest.approx(b[2], abs=1e-3) and a[2] == pytest.approx(b[0], abs=1e-3)   # Ш и Г поменялись местами — посчитано заново
    _fresh_process(monkeypatch)
    _gallery(home, yaw=90.0, size=(80.0, 25.0, 60.0))   # тот же поворот, другая модель
    os.utime(glb, ns=(os.stat(glb).st_atime_ns, os.stat(glb).st_mtime_ns + 10**9))
    c = FD._mesh_extents('S1')
    assert c[2] == pytest.approx(80.0, abs=1e-3)


def test_neudachnyj_raschyot_ne_pishetsya(home, monkeypatch):
    _gallery(home)
    real = FD._mesh_ext_calc
    monkeypatch.setattr(FD, '_mesh_ext_calc', lambda *a: {})
    assert FD._mesh_extents('S1') is None
    assert not os.path.exists(os.environ['MESH_EXT_CACHE'])
    monkeypatch.setattr(FD, '_mesh_ext_calc', real)      # следующее задание: расчёт удался — пишется
    _fresh_process(monkeypatch)
    assert FD._mesh_extents('S1')
    assert os.path.isfile(os.environ['MESH_EXT_CACHE'])


def test_pustoj_put_bez_fajla(home, monkeypatch):
    monkeypatch.setenv('MESH_EXT_CACHE', '')
    _gallery(home)
    assert FD._mesh_extents('S1')
    assert not any(p.name.endswith('.json') and 'kesh' in p.name for p in home.rglob('*'))
