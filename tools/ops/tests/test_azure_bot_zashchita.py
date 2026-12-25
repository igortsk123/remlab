"""Z113, круг 1 Astra, п. 6 (25.12): пока режим сторожа не боевой, в «Состоянии» и «Сторож» — строка «Защита деньгами: сторож только смотрит, ничего не выключает».
Владелец не должен думать, что деньги охраняются, когда сторож в режиме чтения. В боевом режиме строки нет. Строка без денег (слово владельца 25.12: бот ничего не считает)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_bot_klyuch import Mir, bot, cb, knopki_dannye, kluch_u_storozha, otvety, puls_fajl  # noqa: E402,F401

STROKA = 'Защита деньгами: сторож пока только смотрит и записывает'


def otvet(tmp_path, komanda, **izm):
    mir = Mir()
    b, kf = bot(tmp_path, mir, puls_file=str(puls_fajl(tmp_path, **izm)), alerts_file=str(tmp_path / 'net.log'), porogi_file=str(tmp_path / 'net.json'))
    kluch_u_storozha(kf)
    b.obrabotat(cb(komanda))
    return otvety(mir)[-1]


@pytest.mark.parametrize('komanda', ['status', 'storozh'])
@pytest.mark.parametrize('rezhim', ['chitat', 'proba', 'chto-to', None])
def test_ne_boevoj_rezhim_pokazyvaet_stroku_zashchity(tmp_path, komanda, rezhim):
    o = otvet(tmp_path, komanda, rezhim=rezhim)
    assert STROKA in o and 'ничего не выключает' in o


@pytest.mark.parametrize('komanda', ['status', 'storozh'])
def test_boevoj_rezhim_stroki_zashchity_ne_pokazyvaet(tmp_path, komanda):
    assert STROKA not in otvet(tmp_path, komanda, rezhim='boevoj')


def test_stroka_zashchity_bez_deneg_i_cifr(tmp_path):
    from klyuch_bot import ZASHCHITA_NE_BOEVAYA
    assert 'долл' not in ZASHCHITA_NE_BOEVAYA and not any(ch.isdigit() for ch in ZASHCHITA_NE_BOEVAYA)
