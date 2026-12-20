"""AD2 · счётчик суток и выгрузка аудита (schetchik.py, audit16.py; владелец TG 7989). Подставной срез → active копия → выпуск
с ❗ → квитанция: выпуски по состояниям, пропуск слота с причиной, ложные ❗ (100 % / ждёт внешнего) с причиной, слова без
закрытия против счёта журнала; выгрузка — без номера чата и секретов, с трассой «сообщение → решение → задача → выпуск → квитанция»."""
import json
import os
import sys

import pytest
from datetime import datetime, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, kvit  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import audit16  # noqa: E402
import dostavka as dv  # noqa: E402
import razbor as rz  # noqa: E402
import schetchik as sch  # noqa: E402
import store as s  # noqa: E402


def test_schetchik_i_vygruzka(tmp_path):
    akt, dom = aktivnaya(tmp_path)                    # Z1 «р6», ход 5 ч назад → ❗; Z2 100 %; Z4 очередь
    with s.tx(akt) as c:
        rz.privyazat_zakrytiya(c)                     # 6256 закрыт «план zadachi.tsv · Z1» → task Z1
    dv.poluchatel('tg-test/1234567')
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    kvit(akt, r['vypusk'], '8001')
    ot, do = datetime(2026, 12, 18, 9, 0, tzinfo=timezone.utc), datetime(2026, 12, 18, 9, 40, tzinfo=timezone.utc)
    rez = sch.schitat(akt, ot, do, zhurnal_schet=2)
    assert rez['vypuski']['vsego'] == 1 and rez['vypuski']['po_sostoyaniyam'] == {'confirmed': 1}
    assert [p['slot'][11:16] for p in rez['propuski']['spisok']] == ['09:17', '09:32']
    assert rez['propuski']['spisok'][0]['prichina'].startswith('нет цикла')
    assert rez['vosklicanij'] == 1 and rez['lozhnye']['vsego'] == 0               # «р6» — рабочий, не ожидание: ❗ настоящая
    assert rez['bez_zakrytiya']['ad2'] == 2 and rez['bez_zakrytiya']['raznica'] == 0
    out = audit16.vygruzit(akt, tmp_path / 'zadacha', tmp_path / 'audit', ot, do, 2)
    readme = (out / 'README.md').read_text(encoding='utf-8')
    tr = json.loads((out / 'trassa.json').read_text(encoding='utf-8'))
    assert 'Выпуски | 1' in readme and '1234567' not in ''.join(p.read_text(encoding='utf-8') for p in out.iterdir())
    assert tr['zadacha']['id'] == 'Z1' and tr['reshenie']['disposition'] == 'task' and tr['kvitanciya'].endswith('8001')
    assert tr['soobshchenie']['tekst'].startswith('не передаётся')
    st, dop = tmp_path / 'stend', tmp_path / 'dop'
    st.mkdir(); dop.mkdir()
    (dop / 'zapiska.md').write_text('чат 1234567, узел 10.1.2.3, почта kto@gde.ru', encoding='utf-8')
    (dop / 'baza.sqlite').write_text('1234567', encoding='utf-8')                                   # базы не берём
    (st / 'itog.json').write_text(json.dumps(dict(sha='b' * 40)), encoding='utf-8')
    with pytest.raises(s.Conflict, match='на этом SHA'):                                               # стенд другого кода — отказ
        audit16.vygruzit(akt, tmp_path / 'zadacha', tmp_path / 'audit2', ot, do, 2, stend=st)
    (st / 'itog.json').write_text(json.dumps(dict(sha=audit16.git('rev-parse', 'HEAD'))), encoding='utf-8')
    out = audit16.vygruzit(akt, tmp_path / 'zadacha', tmp_path / 'audit2', ot, do, 2, stend=st, dop=dop, vhody=['6256', '999'],
                           zapisi=[dict(vremya=r0['vremya'], chat='1234567', vid='otpravka', popytka='x', ishod='sent', nomera=['8001'], sha='f' * 64, stroki=[], shapka=True)
                                   for r0 in [dict(vremya='2026-12-18T09:03:00+00:00')]])
    vse = ''.join(p.read_text(encoding='utf-8') for p in out.rglob('*') if p.is_file())
    assert '1234567' not in vse and '10.1.2.3' not in vse and 'kto@gde.ru' not in vse and not list(out.rglob('*.sqlite'))
    vh = json.loads((out / 'kontrolnye-vhody.json').read_text(encoding='utf-8'))
    assert vh[0]['vhod'][0]['zadacha'] == 'Z1' and vh[1]['vhod'] == 'в базе нет'
    d = json.loads((out / 'dostavka-u-poluchatelya.json').read_text(encoding='utf-8'))
    assert d['vsego'] == 1 and d['sovpalo'] == 0                                                      # у бота другой текст — квитанции базы не верим


def test_lozhnaya_po_kto():
    assert sch.ZHDYOT.search('в main, ждёт выкладки n34') and sch.ZHDYOT.search('p3 готово, в пачке, выкладка')
    assert not sch.ZHDYOT.search('р6') and not sch.ZHDYOT.search('p4 подтверждает 21/100')
