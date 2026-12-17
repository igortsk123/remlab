"""AD2 · адаптер доставки через того же бота (tools/direktor/ad2/dostavka.py, T-20261217-ai-director-2 §2 п. 3).
Подставной срез → копия базы → active с сессией «dir-A» (только во временной папке). Выпуск → файл → квитанция номером сообщения →
/plan = отправленный текст; повтор того же номера — без изменений, другой — отказ; потеря ответа — новый выпуск ждёт квитанции;
чужая (старая) сессия — отказ; имитатор комплекта как получатель — отказ вне тестов."""
import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_svodka import mir  # noqa: E402  (remlab_tmp.use и путь к ad2 — в test_ad2_import)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import d_repeticiya as rep  # noqa: E402
import dostavka as dv  # noqa: E402
import store as s  # noqa: E402

OKNA = {'algor': [], 'pakardev': ['рабочий p1']}
at = lambda hhmm: datetime.fromisoformat(f'2026-12-18T{hhmm}:00+00:00').astimezone(timezone.utc)  # noqa: E731


def aktivnaya(tmp_path):
    db, dom = mir(tmp_path)
    akt = tmp_path / 'akt.sqlite'
    rep.bekap(db, akt)
    with s.tx(akt) as c:
        c.execute("UPDATE project SET mode='active',session='dir-A',epoch=epoch+1")
    dv.poluchatel('tg-test/1')
    return akt, dom


def test_vypusk_kvitanciya_plan(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    tekst = open(r['fayl'], encoding='utf-8').read().rstrip('\n')
    assert r['vypusk'] and r['strok'] == len(tekst.splitlines())
    assert dv.plan(akt) is None                                     # до квитанции /plan не меняется
    assert dv.kvitanciya(akt, r['vypusk'], '7601') == ('confirmed', s.encode(['tg-test/1', '7601']))
    assert dv.plan(akt) == (r['vypusk'], tekst)
    dv.kvitanciya(akt, r['vypusk'], '7601')                          # повтор того же номера — без изменений
    with pytest.raises(s.Conflict):
        dv.kvitanciya(akt, r['vypusk'], '7602')
    assert dv.vydat(akt, 'dir-A', at('09:05'), tmp_path / 'vyp', okna=OKNA, koren=dom)['vypusk'] is None   # слот уже выпущен


def test_poteryan_i_staraya_sessiya(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    dv.poteryan(akt, r['vypusk'])
    assert dv.vydat(akt, 'dir-A', at('09:17'), tmp_path / 'vyp', okna=OKNA, koren=dom)['vypusk'] is None   # ждёт квитанции
    dv.kvitanciya(akt, r['vypusk'], '7700')
    assert dv.vydat(akt, 'dir-A', at('09:32'), tmp_path / 'vyp', okna=OKNA, koren=dom)['vypusk']
    with pytest.raises(s.Conflict, match='не действующая'):
        dv.vydat(akt, 'dir-OLD', at('09:47'), tmp_path / 'vyp', okna=OKNA, koren=dom)


def test_tishina_i_imitator(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path)
    assert dv.vydat(akt, 'dir-A', at('21:34'), tmp_path / 'vyp', okna=OKNA, koren=dom)['vypusk'] is None
    monkeypatch.delenv('AD2_IMITATOR', raising=False)
    with pytest.raises(s.Conflict):
        dv.poluchatel('demo-bot/demo-owner')
    with pytest.raises(s.Conflict):
        dv.poluchatel('bez-chata')
