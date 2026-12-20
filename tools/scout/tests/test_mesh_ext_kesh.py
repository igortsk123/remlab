"""Файловый кэш габаритов мешей декора (`flat215_demo._mesh_extents`, T-20261219-tur-za-11-min): тёплый замер = холодный байт в байт,
ключ меняется с поворотом и файлом модели — и при подмене файла с тем же размером и временем (отпечаток содержимого), битая запись в файле —
промах, файл не растёт без конца (у модели одна запись, старая версия расчёта уходит, предел числа записей), неудачный расчёт в файл не
пишется, `MESH_EXT_CACHE=''` — без файла. Модель — настоящий GLB (коробка trimesh) в галерее временной домашней папки."""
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


def _zapisi():
    with open(os.environ['MESH_EXT_CACHE'], encoding='utf-8') as f:
        return json.load(f)['v1']


def test_podmena_s_tem_zhe_razmerom_i_vremenem(home, monkeypatch):
    """Codex 1: GLB подменён другим той же длины, время файла возвращено — габариты новые, не из файла."""
    glb = _gallery(home, yaw=0.0, size=(40.0, 25.0, 60.0))
    st = os.stat(glb)
    a = FD._mesh_extents('S1')
    _fresh_process(monkeypatch)
    _gallery(home, yaw=0.0, size=(50.0, 25.0, 60.0))
    os.utime(glb, ns=(st.st_atime_ns, st.st_mtime_ns))
    st2 = os.stat(glb)
    assert (st2.st_size, st2.st_mtime_ns) == (st.st_size, st.st_mtime_ns)      # размер и время те же — отличается только содержимое
    b = FD._mesh_extents('S1')
    assert a[0] == pytest.approx(40.0, abs=1e-3) and b[0] == pytest.approx(50.0, abs=1e-3)


@pytest.mark.parametrize('porcha', [
    lambda r: r.update(ext=[1]),
    lambda r: r.update(ext=[float('nan'), 25.0, 60.0]),
    lambda r: r.update(ext=['40', 25.0, 60.0]),
    lambda r: r.update(ext=[True, 25.0, 60.0]),
    lambda r: r.update(base=[float('inf'), 1.0]),
    lambda r: r.update(front=float('nan')),
    lambda r: r.pop('base'),
    lambda r: r.pop('front'),
    lambda r: r.update(base=[1e9, 1e9]),                 # Codex 2б: невозможные значения — основание шире модели, доля высоты вне [0, 1]
    lambda r: r.update(base=[r['ext'][0] * 1.01, 1.0]),
    lambda r: r.update(base=[1.0, r['ext'][2] * 1.01]),
    lambda r: r.update(front=-1),
    lambda r: r.update(front=2),
], ids=['ext-1', 'ext-nan', 'ext-str', 'ext-bool', 'base-inf', 'front-nan', 'net-base', 'net-front',
        'base-1e9', 'base-shire-sh', 'base-shire-g', 'front-minus1', 'front-2'])
def test_bitaya_zapis_promah(home, monkeypatch, porcha):
    """Codex 2: целый JSON, но запись не такая, как даёт расчёт, — промах: считаем заново, ответ как без кэша, в файле — целая запись."""
    _gallery(home)
    cold = (FD._mesh_extents('S1'), FD._mesh_base('S1'), FD._mesh_front('S1'))
    d = _zapisi()
    (k, rec), = d.items()
    porcha(rec[0])
    with open(os.environ['MESH_EXT_CACHE'], 'w', encoding='utf-8') as f:
        json.dump({'v1': d}, f)
    _fresh_process(monkeypatch)
    real, calls = FD._mesh_ext_calc, []
    monkeypatch.setattr(FD, '_mesh_ext_calc', lambda *a: calls.append(a) or real(*a))
    warm = (FD._mesh_extents('S1'), FD._mesh_base('S1'), FD._mesh_front('S1'))
    assert len(calls) == 1 and warm == cold
    assert FD._mesh_ext_rec_ok(_zapisi()[k][0])                # битая запись переписана целой


def test_granicy_zapisi_godny():
    """Края возможного — годны: основание во всю модель, доля высоты 0 и 1, None; чуть за край — промах."""
    ok = FD._mesh_ext_rec_ok
    assert ok({'ext': [40.0, 25.0, 60.0], 'base': [40.0, 60.0], 'front': 1.0})
    assert ok({'ext': [40.0, 25.0, 60.0], 'base': (0.0, 0.0), 'front': 0.0})
    assert ok({'ext': (40.0, 25.0, 60.0), 'base': None, 'front': None})
    assert not ok({'ext': [40.0, 25.0, 60.0], 'base': [40.01, 60.0], 'front': 0.5})
    assert not ok({'ext': [40.0, 25.0, 60.0], 'base': None, 'front': 1.01})


def test_nastoyashchie_modeli_godny(home, monkeypatch):
    """Расчёт по настоящей модели с основанием и верхом у лица (не коробка из 8 вершин) проходит сверку и пишется в файл."""
    d = home / 'scout-scenes' / 'mesh-pilot-gallery' / 'S5'
    d.mkdir(parents=True)
    m = trimesh.creation.icosphere(subdivisions=4, radius=30.0)
    m.apply_translation((0, 30.0, 0))
    (d / 'model.glb').write_bytes(m.export(file_type='glb'))
    ext, base, front = FD._mesh_extents('S5'), FD._mesh_base('S5'), FD._mesh_front('S5')
    assert ext and base is not None and front is not None
    assert any(k.startswith('S5|') for k in _zapisi())


def test_fajl_ne_rastyot(home, monkeypatch):
    """Codex 3: у модели одна запись (новая ревизия вытесняет прежнюю), запись старой версии расчёта уходит, всего — не больше предела."""
    _gallery(home, yaw=0.0)
    FD._mesh_extents('S1')
    _fresh_process(monkeypatch)
    _gallery(home, yaw=90.0, size=(80.0, 25.0, 60.0))     # новая ревизия модели и поворот
    FD._mesh_extents('S1')
    assert len(_zapisi()) == 1
    d = _zapisi()
    d['S9|00|0.0|staraya-versiya'] = [{'ext': [1.0, 1.0, 1.0], 'base': None, 'front': None}, 1]
    with open(os.environ['MESH_EXT_CACHE'], 'w', encoding='utf-8') as f:
        json.dump({'v1': d}, f)
    monkeypatch.setattr(FD, '_MESH_EXT_MAX', 2)
    for sid in ('S2', 'S3', 'S4'):
        _fresh_process(monkeypatch)
        _gallery(home, sid=sid)
        FD._mesh_extents(sid)
    got = _zapisi()
    assert not any(k.endswith('|staraya-versiya') for k in got)
    assert [k.split('|', 1)[0] for k in got] == ['S3', 'S4']         # предел 2: вытеснены давние, свежая запись осталась


def test_disk_kesh_predel_po_vremeni(tmp_path):
    """Предел `DiskCache.flush(limit=)`: остаются самые свежие по времени записи; при равном времени — дописанные позже."""
    import disk_kesh as DK
    p = str(tmp_path / 'k.json')
    with open(p, 'w', encoding='utf-8') as f:
        json.dump({'v1': {'a': [1, 100], 'b': [1, 300], 'c': [1, 'x'], 'd': [1, 200]}}, f)
    c = DK.DiskCache(lambda: p)
    c.put('e', 1)
    c.flush(limit=3)
    with open(p, encoding='utf-8') as f:
        assert list(json.load(f)['v1']) == ['b', 'd', 'e']
    c = DK.DiskCache(lambda: p)
    c.put('f', 1)
    c.put('g', 1)                       # f и g — в одну секунду, обе новее прочих
    c.flush(limit=2)
    with open(p, encoding='utf-8') as f:
        assert list(json.load(f)['v1']) == ['f', 'g']
