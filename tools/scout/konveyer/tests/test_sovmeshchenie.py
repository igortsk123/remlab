"""`sovmeshchenie.py`: проверка совмещения не копит память в пачке (13.12: +1,5 ГБ на товар, прогон из 19 товаров снял earlyoom) и даёт те же точки, что полная загрузка."""
import os
import subprocess
import sys

import numpy as np
import pytest

trimesh = pytest.importorskip('trimesh')
pytest.importorskip('scipy')

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import sovmeshchenie as SOV  # noqa: E402


def _glb(put, storona=4096):
    """Сетка с большой текстурой — как выход генератора."""
    from PIL import Image
    from trimesh.visual import TextureVisuals
    m = trimesh.creation.icosphere(subdivisions=6)
    uv = (m.vertices[:, :2] + 1) / 2
    shum = np.random.default_rng(1).integers(0, 255, (storona, storona, 3), np.uint8)
    m.visual = TextureVisuals(uv=uv, image=Image.fromarray(shum))
    m.export(put)


def test_tochki_te_zhe_chto_pri_polnoj_zagruzke(tmp_path):
    put = str(tmp_path / 'm.glb')
    _glb(put, 256)
    polnaya = trimesh.load(put, force='mesh', process=False)
    ozhidaem = np.asarray(trimesh.sample.sample_surface(polnaya, SOV.TOCHEK, seed=1)[0])
    assert np.allclose(SOV.tochki(put), ozhidaem)


@pytest.mark.skipif(not os.path.exists('/proc/self/status'), reason='память меряется по /proc (Linux)')
def test_pamyat_ne_rastet_na_10_tovarah(tmp_path):
    put = str(tmp_path / 'm.glb')
    _glb(put)
    kod = """
import sys
sys.path.insert(0, sys.argv[1])
from tools.scout.konveyer import sovmeshchenie as SOV

def rss():
    with open('/proc/self/status') as f:
        return next(int(x.split()[1]) // 1024 for x in f if x.startswith('VmRSS'))

for i in range(10):
    assert SOV.sravnit_faily(sys.argv[2], sys.argv[2])['min'] > 0.99
    print(rss(), flush=True)
"""
    r = subprocess.run([sys.executable, '-B', '-c', kod, ROOT, put], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stderr[-2000:]
    mb = [int(x) for x in r.stdout.split()]
    assert len(mb) == 10 and mb[-1] - mb[0] < 300, f'память растёт от товара к товару: {mb} МБ'
