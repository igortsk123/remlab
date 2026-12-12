"""Модель на странице стоит на полу и крутится только вокруг вертикали (TG 5453)."""
import numpy as np
import trimesh

from tools.scout.konveyer import na_polu as NP
from tools.scout.konveyer import stranica_konvejerov as P


def _stol(put, ugol=0.0):
    nozhki = [trimesh.creation.box((0.05, 0.4, 0.05), trimesh.transformations.translation_matrix((x, 0.2, z))) for x in (-0.45, 0.45) for z in (-0.25, 0.25)]
    m = trimesh.util.concatenate(nozhki + [trimesh.creation.box((1.0, 0.1, 0.6), trimesh.transformations.translation_matrix((0, 0.45, 0)))])
    m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(ugol), (0, 0, 1)))
    m.apply_translation((3.0, 2.0, -1.0))
    trimesh.Scene(m).export(put)


def test_naklon(tmp_path):
    _stol(tmp_path / 'r.glb')
    _stol(tmp_path / 'k.glb', 8.0)
    assert NP.naklon(str(tmp_path / 'r.glb')) < 0.5
    assert abs(NP.naklon(str(tmp_path / 'k.glb')) - 8.0) < 0.5


def test_postavit_na_pol_odin_raz(tmp_path):
    put = str(tmp_path / 'r.glb')
    _stol(put)
    assert NP.postavit(put) is True and NP.postavit(put) is False
    lo, hi = NP.granicy(NP._chitat(put)[0])
    assert abs(lo[1]) < 1e-6 and abs(lo[0] + hi[0]) < 1e-6 and abs(lo[2] + hi[2]) < 1e-6
    assert np.allclose(trimesh.load(put).bounds[0][1], 0.0, atol=1e-5)


def test_kamera_tolko_vokrug_vertikali():
    assert 'min-camera-orbit="auto 75deg auto"' in P.ATRIBUTY and 'max-camera-orbit="auto 75deg auto"' in P.ATRIBUTY
    assert 'disable-pan' in P.ATRIBUTY and P.ATRIBUTY.count('shadow-intensity') == 1


def test_myagkij_bez_podpisi():
    assert NP.myagkij('Подушка divan.ru') and NP.myagkij('Плед') and not NP.myagkij('Тумба')
