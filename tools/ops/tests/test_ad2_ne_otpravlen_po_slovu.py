"""Z180-n10: выпуск AD2, который по слову владельца не отправляли («сводку в ЛС не слать», TG 7701), закрывается одной командой — иначе новый выпуск стоит.
Что было 28.12 19:17: выпуск остался unknown, `poteryan` отвечал Conflict (переводит только inflight), `ne-doshlo` просил основание и умел только unknown.
Теперь `ne-doshlo БАЗА ВЫПУСК|poslednij --po-slovu-vladelca TG`: закрывает queued / inflight / unknown, пишет событие с номером TG, подтверждённый не трогает."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_transport import mir, sost, Razgovor  # noqa: E402,F401  (фикстура мира: база, запись разговора, выдача)
import dostavka as dv  # noqa: E402
import store as s  # noqa: E402


def test_unknown_zakryvaetsya_po_slovu_bez_osnovaniya_i_novyj_vyhodit(mir):
    akt, raz, vydat = mir
    r = vydat('09:02')
    raz.otpravka(r['tekst'], "reply failed after 0 of 1 chunk(s) sent: Network request for 'sendMessage' failed!", oshibka=True)
    assert dv.kvitanciya(akt, r['vypusk'], '8082')['state'] == 'unknown'
    assert vydat('09:17')['vypusk'] is None                                                    # застрял: прошлый не подтверждён
    with pytest.raises(s.Conflict):
        dv.poteryan(akt, r['vypusk'])                                                         # так и было: poteryan переводит только inflight
    assert dv.ne_doshlo(akt, r['vypusk'], po_slovu=7701) == r['vypusk']
    (st, rc), sob = sost(akt, r['vypusk'])
    assert st == 'failed' and sob[-1][0] == 'ad2.zakryt_po_slovu_vladelca'
    assert sob[-1][1]['tg'] == '7701' and sob[-1][1]['osnovanie'] == 'не отправлен по слову владельца TG 7701'
    assert vydat('09:32')['vypusk']


def test_inflight_i_poslednij(mir):
    akt, raz, vydat = mir
    r = vydat('09:02')                                                                         # выдан на отправку, ответа нет: inflight
    assert sost(akt, r['vypusk'])[0][0] == 'inflight'
    with pytest.raises(s.Conflict, match='unknown'):
        dv.ne_doshlo(akt, r['vypusk'], 'основание вручную')                                    # без слова владельца — по-прежнему только unknown
    assert dv.ne_doshlo(akt, 'poslednij', po_slovu='7701') == r['vypusk']
    assert sost(akt, r['vypusk'])[0][0] == 'failed' and vydat('09:17')['vypusk']


def test_podtverzhdennyj_ne_zakryvaetsya_i_oshibki(mir):
    akt, raz, vydat = mir
    r = vydat('09:02')
    raz.otpravka(r['tekst'], 'sent (id: 8001)')
    assert dv.kvitanciya(akt, r['vypusk'], '8001')['state'] == 'confirmed'
    with pytest.raises(s.Conflict, match='подтверждённый не закрывается'):
        dv.ne_doshlo(akt, r['vypusk'], po_slovu=7701)
    with pytest.raises(s.Conflict, match='незакрытых выпусков нет'):
        dv.ne_doshlo(akt, 'poslednij', po_slovu=7701)
    with pytest.raises(s.Conflict, match='число'):
        dv.ne_doshlo(akt, r['vypusk'], po_slovu='abc')
    with pytest.raises(s.Conflict, match='основание'):
        dv.ne_doshlo(akt, r['vypusk'], '  ')
    assert sost(akt, r['vypusk'])[0][0] == 'confirmed'


def test_komanda_ne_doshlo_po_slovu(mir, capsys):
    akt, raz, vydat = mir
    r = vydat('09:02')
    assert dv.main(['ne-doshlo', str(akt), 'poslednij', '--po-slovu-vladelca', '7701']) == 0
    assert json.loads(capsys.readouterr().out) == dict(vypusk=r['vypusk'], state='failed')
    assert sost(akt, r['vypusk'])[0][0] == 'failed'
