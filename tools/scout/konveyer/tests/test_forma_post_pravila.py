"""Конвейер 2 ставит своим шагом: правила подушки и вертикали корпуса действуют и там."""
import inspect
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.dirname(HERE), os.path.dirname(os.path.dirname(HERE))):
    sys.path.insert(0, p)

from tools.scout.konveyer import shag_forma as F  # noqa: E402
from tools.scout.konveyer import shag_forma_post as FP  # noqa: E402


def test_put_konveyera_2_zovyot_oba_pravila():
    t = inspect.getsource(FP.run)
    assert 'F.litso_podushki(' in t and "F.vertikal_korpusa(rez, kar, tovar, status_glazom='ne_proshla')" in t


def test_kvadratnaya_podushka_poluchaet_litso_i_tolshchinu():
    card, os_t = F.litso_podushki([40.0, None, 40.0], [42.0, 40.0, 14.0], 'Подушка')
    assert os_t == 2 and card[0] == card[1] == 40.0 and card[2] < 20.0, card
