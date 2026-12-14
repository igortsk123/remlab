"""Директор 14.12: шаги конвейера главной задачи (к1–к5) встают в heavy-slot классом 3; ждали наших ядер дольше 30 мин — ❗ «на Salad» (довод к1: 1 ч 55 мин очереди из 2 ч 48 мин).
    python3 tools/scout/konveyer/tests/test_ochered_glavnoj.py          (или pytest)"""
import contextlib
import json
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.append(os.path.join(ROOT, 'tools', 'scout'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_ochered_glavnoj')

from tools.scout.konveyer import pamyat as PM  # noqa: E402
from tools.scout.konveyer import run as R  # noqa: E402

BOEVYE = os.path.join(HERE, '..', '..', 'rules', 'konvejery-75.json')      # настоящий файл правил: conftest подменяет его своей копией без `slot`


@pytest.mark.parametrize('imya', ['shagi', 'shagi-k2', 'shagi-k3', 'shagi-k4', 'shagi-k4-bez-chastej', 'shagi-k5'])
def test_konvejery_glavnoj_zadachi_vstayut_klassom_3(imya, monkeypatch):
    monkeypatch.setattr(R, 'PRAVILA_PARTII', BOEVYE)
    monkeypatch.delenv('HEAVY_SLOT_PRIO', raising=False)
    with R._ochered({'konvejer': imya}):
        assert os.environ['HEAVY_SLOT_PRIO'] == '3'
    assert 'HEAVY_SLOT_PRIO' not in os.environ


def test_prochie_progony_klass_ne_menyayut(monkeypatch):
    monkeypatch.setattr(R, 'PRAVILA_PARTII', BOEVYE)
    monkeypatch.setenv('HEAVY_SLOT_PRIO', '1')
    with R._ochered({'konvejer': 'proba-salad-c6'}):
        assert os.environ['HEAVY_SLOT_PRIO'] == '1'
    with R._ochered({'konvejer': 'shagi'}):
        assert os.environ['HEAVY_SLOT_PRIO'] == '3'
    assert os.environ['HEAVY_SLOT_PRIO'] == '1'


def test_klass_vidit_nastoyashchij_put_progona(tmp_path, monkeypatch):
    """Не только помощник: шаг внутри `vypolnit` видит класс 3 (его же наследуют подпроцессы шага и heavy-slot.sh)."""
    pr = tmp_path / 'pravila.json'
    with open(R.PRAVILA_PARTII, encoding='utf-8') as f:
        d = json.load(f)
    d['slot'] = {'prio': 3, 'konvejer_re': 'shagi', 'predupredit_min': 30}
    pr.write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(R, 'PRAVILA_PARTII', str(pr))
    monkeypatch.delenv('HEAVY_SLOT_PRIO', raising=False)
    videli = []
    monkeypatch.setattr(R, '_s_dengami', lambda *a: videli.append(os.environ.get('HEAVY_SLOT_PRIO')) or {})
    R.vypolnit([], R.K.Kontekst(papka_progona=str(tmp_path)), {'konvejer': 'shagi'})
    assert videli == ['3']


def _slot_s_ozhidaniem(monkeypatch, chasy: list, zhdat_s: float, ne_dozhdalsya: bool = False):
    """Подменный heavy-slot: «ждёт» zhdat_s секунд, по дороге один раз говорит, как настоящий."""
    monkeypatch.setattr(PM.time, 'time', lambda: chasy[0])

    @contextlib.contextmanager
    def heavy_slot(metka, say=None, **kw):
        chasy[0] += zhdat_s
        say('ждёт очередь: держит кто-то')
        if ne_dozhdalsya:
            raise TimeoutError('не дождался')
        yield {}
    monkeypatch.setitem(sys.modules, 'heavy_slot', types.SimpleNamespace(heavy_slot=heavy_slot))


def test_dolgoe_ozhidanie_po_vsem_shagam_daet_stroku_na_salad_odin_raz(monkeypatch):
    chasy, zhurnal = [1000.0], []
    _slot_s_ozhidaniem(monkeypatch, chasy, 20 * 60)
    with PM.ochered(None, 30):
        for imya in ('cvet', 'upak', 'list'):               # 20 → 40 → 60 мин: порог перейдён на втором шаге
            s = PM.Slot(imya, 2.0, zhurnal.append)
            assert s.vzyat() == ''
            s.otpustit()
        vosklicaniya = [x for x in zhurnal if x.startswith('❗')]
        assert len(vosklicaniya) == 1 and 'на Salad' in vosklicaniya[0] and '«upak»' in vosklicaniya[0] and '40 мин' in vosklicaniya[0]
        assert '60 мин' in PM.stroka_ozhidaniya()           # в хвост журнала — вся сумма


def test_korotkoe_ozhidanie_molchit_a_ne_dozhdalsya_schitaetsya(monkeypatch):
    chasy, zhurnal = [1000.0], []
    _slot_s_ozhidaniem(monkeypatch, chasy, 10 * 60)
    with PM.ochered(None, 30):
        s = PM.Slot('cvet', 2.0, zhurnal.append)
        assert s.vzyat() == '' and not PM.stroka_ozhidaniya() and not [x for x in zhurnal if x.startswith('❗')]
    _slot_s_ozhidaniem(monkeypatch, chasy, 31 * 60, ne_dozhdalsya=True)
    with PM.ochered(None, 30):
        s = PM.Slot('upak', 2.0, zhurnal.append)
        assert 'не взял heavy-slot' in s.vzyat() and [x for x in zhurnal if x.startswith('❗')]


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q', '-p', 'no:cacheprovider']))
