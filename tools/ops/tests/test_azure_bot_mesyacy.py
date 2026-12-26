"""Z113, круг 1 Astra, п. 10 (25.12): два «месяца» не смешиваются. Счёт Azure считает календарный месяц; пределы сторожа (потолок месяца, аварийный стоп) — период кредита в 30 дней
с его начала (как у контроллера). Раньше «Состояние» ставило рядом «с начала месяца 14.7» и «потолок месяца 2000» одной строкой, будто это одно и то же."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_bot_klyuch import Mir, bot, cb, kluch_u_storozha, otvety, porogi_modul, puls_fajl  # noqa: E402,F401
from klyuch_bot import PODPISI_POROGOV  # noqa: E402


def sostoyanie(tmp_path):
    mir = Mir()
    por = tmp_path / 'porogi.json'
    por.write_text(json.dumps(porogi_modul().PO_UMOLCHANIYU))                          # пороги — из файла, зашитых чисел у бота нет (Z113 2.1)
    b, kf = bot(tmp_path, mir, puls_file=str(puls_fajl(tmp_path)), porogi_file=str(por))
    kluch_u_storozha(kf)
    b.obrabotat(cb('status'))
    return otvety(mir)[-1]


def test_sostoyanie_schet_po_kalendarnomu_mesyacu_a_predely_po_periodu_kredita_raznymi_strokami(tmp_path):
    o = sostoyanie(tmp_path)
    stroki = o.split('\n')
    schet = [x for x in stroki if 'по счёту Azure' in x]
    predely = [x for x in stroki if 'потолок месяца' in x]
    assert len(schet) == 1 and len(predely) == 1 and schet[0] != predely[0]
    assert 'календарного месяца' in schet[0] and 'потолок' not in schet[0] and 'аварийный' not in schet[0]
    assert 'период кредита' in predely[0] and '30 дней' in predely[0] and 'не календарный' in predely[0] and 'аварийный стоп 1900' in predely[0]


def test_podpisi_porogov_mesyachnye_pro_period_kredita_a_ne_prosto_mesyac():
    for k in ('mesyac', 'avariya', 'blok_novyh'):
        assert PODPISI_POROGOV[k][0].startswith('Период кредита (30 дней)'), k
