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
import transport as tr  # noqa: E402

OKNA = {'algor': [], 'pakardev': ['рабочий p1']}
at = lambda hhmm: datetime.fromisoformat(f'2026-12-18T{hhmm}:00+00:00').astimezone(timezone.utc)  # noqa: E731


def aktivnaya(tmp_path, **kw):
    db, dom = mir(tmp_path, **kw)
    akt = tmp_path / 'akt.sqlite'
    rep.bekap(db, akt)
    with s.tx(akt) as c:
        c.execute("UPDATE project SET mode='active',session='dir-A',epoch=epoch+1")
    dv.poluchatel('tg-test/1')
    return akt, dom


def otvet(db, rid, nomera=('7601',), ishod='sent', tekst=None, chat=None, popytka='toolu_1'):
    """Запись транспорта: бот отправил текст выпуска (или tekst) и получил ответ."""
    with s.tx(db, True) as c:
        nash = c.execute('SELECT text FROM reports WHERE id=?', (rid,)).fetchone()[0]
    return dict(vid='otpravka', popytka=popytka, vremya=datetime.now(timezone.utc).isoformat(), otvet_vremya=datetime.now(timezone.utc).isoformat(),
                chat=chat or dv.d.TARGET.split('/')[1], ishod=ishod, nomera=list(nomera), sessiya='s1', mashina='m1', **tr.otpechatok(tekst or nash))


def kvit(db, rid, nomer):
    """Квитанция с настоящим ответом транспорта — для тестов, где проверяется не она."""
    r = dv.kvitanciya(db, rid, nomer, [otvet(db, rid, [nomer])])
    assert r['state'] == 'confirmed' and r['nomer'] == nomer
    return r


def test_vypusk_kvitanciya_plan(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    tekst = open(r['fayl'], encoding='utf-8').read().rstrip('\n')
    assert r['vypusk'] and r['strok'] == len(tekst.splitlines())
    assert dv.plan(akt) is None                                     # до квитанции /plan не меняется
    kvit(akt, r['vypusk'], '7601')
    with s.tx(akt, True) as c:
        assert c.execute('SELECT state,receipt FROM deliveries').fetchone() == ('confirmed', s.encode(['tg-test/1', '7601']))
    assert dv.plan(akt) == (r['vypusk'], tekst)
    do = rep.dump(akt)
    dv.kvitanciya(akt, r['vypusk'], '7601')                          # повтор того же номера — без изменений
    assert rep.dump(akt) == do
    with pytest.raises(s.Conflict):
        dv.kvitanciya(akt, r['vypusk'], '7602')
    assert dv.vydat(akt, 'dir-A', at('09:05'), tmp_path / 'vyp', okna=OKNA, koren=dom)['vypusk'] is None   # слот уже выпущен


def test_poteryan_i_staraya_sessiya(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    dv.poteryan(akt, r['vypusk'])
    assert dv.vydat(akt, 'dir-A', at('09:17'), tmp_path / 'vyp', okna=OKNA, koren=dom)['vypusk'] is None   # ждёт квитанции
    kvit(akt, r['vypusk'], '7700')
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
