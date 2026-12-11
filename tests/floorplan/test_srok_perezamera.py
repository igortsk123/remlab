"""Срок перемера итога в тестах (conftest `_srok_perezamera_v_testah`): тестовый — 900 с и виден уже МОДУЛЬНЫМ фикстурам; боевой (правила) не тронут.
Дефект 10.12: prepush гоняет шаги разом, load 50+, `overlay_po_poisku.py` не укладывался в боевые 120 с — `TimeoutExpired` в тестах (то в одном, то в другом)."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.append(str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import try_etazhi as TE  # noqa: E402


@pytest.fixture(scope='module')
def srok_v_modulnoj_fikstura():
    """Как `zagotovka` в test_zamer_ustanovka.py: модульная фикстура зовёт перемер ДО любого функционального fixture."""
    return TE._zamer_timeout()


def test_modulnaya_fikstura_vidit_testovyj_srok(srok_v_modulnoj_fikstura):
    assert srok_v_modulnoj_fikstura >= 900


def test_funkciya_tozhe_vidit_testovyj_srok():
    assert TE._zamer_timeout() >= 900


def test_boevoj_srok_v_pravilah_ne_tronut():
    rules = json.loads(TE.PODTYAZHKA_RULES.read_text(encoding='utf-8'))
    assert rules['zamer_perezamer_s'] == 120
