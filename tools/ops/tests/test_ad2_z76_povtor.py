"""Z76 (23.12): повтор сторожа рабочих по записям разговоров (rabochie_povtor.py) — на выдуманных событиях, без ssh и боевых файлов.
Событие: [ts,'v',служебное,стоп,директор,уведомление] ввод · [ts,'u',коммит,фон] вызов · [ts,'r'] результат · [ts,'a',вопрос,[[вид,значение,хеш]]] ответ."""
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_z76_rabochie import aktivnaya, rezh  # noqa: E402,F401
import rabochie as R  # noqa: E402
import rabochie_povtor as P  # noqa: E402

UTC = timezone.utc


def okno(sob, poruch=(('2026-12-22T10:00:00Z', 'brif', 'Z7', []),)):
    return dict(okno='r1', panel='%1', sessiya='s1', status='idle', zapis=dict(poruch=[list(x) for x in poruch], sob=sob))


def test_povtor_lovit_prostoi_posle_otcheta(tmp_path, rezh):
    ad2 = aktivnaya(tmp_path, pokazano='')[0]
    sob = [['2026-12-22T10:00:00Z', 'v', 0, 0, 1, 0], ['2026-12-22T10:05:00Z', 'u', 0, 0], ['2026-12-22T10:06:00Z', 'r'], ['2026-12-22T10:07:00Z', 'a', 0, []]]
    ot, do = datetime(2026, 12, 22, 10, 10, tzinfo=UTC), datetime(2026, 12, 22, 14, 0, tzinfo=UTC)
    staryj = R.chitat_reestr
    stroki, ses = P.povtor({'router': dict(okna=[okno(sob)])}, str(ad2), ot, do, str(tmp_path / 'p.sqlite'))
    assert R.chitat_reestr is staryj                                                       # подмена реестра снята
    prost = [(t[11:16], x.split(' — ')[-1]) for t, x in stroki if 'простаивает' in x]
    assert prost[:3] == [('10:37', 'порог 30 мин'), ('11:07', 'порог 60 мин'), ('12:07', 'порог 120 мин')]
    pp = P.prostoi(ses[0], ot, do, stroki, 15)
    assert len(pp) == 1 and pp[0]['pojmal_min'] == 27 and pp[0]['vopros'] is False                  # с 10:10 (начало окна) до строки в 10:37
    assert 'поймал через 27 мин' in P.otchet(ses, stroki, ot, do, 15)


def test_povtor_zhdyot_direktora_i_stop(tmp_path, rezh):
    ad2 = aktivnaya(tmp_path, pokazano='')[0]
    sob = [['2026-12-22T10:00:00Z', 'v', 0, 1, 1, 0], ['2026-12-22T10:01:00Z', 'a', 1, []]]
    ot, do = datetime(2026, 12, 22, 10, 0, tzinfo=UTC), datetime(2026, 12, 22, 10, 40, tzinfo=UTC)
    stroki, ses = P.povtor({'router': dict(okna=[okno(sob)])}, str(ad2), ot, do, str(tmp_path / 'p.sqlite'))
    assert [x.split(' — ')[-1] for _, x in stroki if 'ждёт директора' in x] == ['порог 5 мин', 'порог 15 мин', 'порог 30 мин']
    assert not [x for _, x in stroki if 'простаивает' in x]                                  # с вопросом — «ждёт директора», не простой


