"""Z110 п. 2: отправки №5771 и №5776 — в отправленное не вошла строка выпуска («❗ AD2: шаг «dozapis» упал»), квитанция подтверждена номером.
Теперь для каждой сверки в историю (append-only) пишется контрольная сумма ИМЕННО отправленного текста, суммы и размеры выпуска, число и отпечатки не вошедших строк."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, otvet  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
import dostavka as dv  # noqa: E402
import store as s  # noqa: E402
import transport as tr  # noqa: E402


def vypusk(akt, dom, tmp_path):
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    with s.tx(akt, True) as c:
        return r['vypusk'], c.execute('SELECT text FROM reports WHERE id=?', (r['vypusk'],)).fetchone()[0]


def sobytie(akt, rid):
    with s.tx(akt, True) as c:
        return [json.loads(x[0]) for x in c.execute("SELECT details FROM history WHERE kind='ad2.transport' AND subject=? ORDER BY seq", (rid,))]


def test_otpechatok_razmery_do_i_posle_razmetki():
    t = '*Обход 09:02 пт*\n⏳ Z1 · 5 %\n❗ AD2: шаг «dozapis» упал \\(код 1\\)\n'
    o = tr.otpechatok(t)
    assert o['bajty'] == len(t.strip().encode()) and o['sha'] == tr.sha(t.strip())
    assert o['bajty_vid'] == len('Обход 09:02 пт\n⏳ Z1 · 5 %\n❗ AD2: шаг «dozapis» упал (код 1)'.encode()) and o['bajty_vid'] < o['bajty']      # без «\» и «*»
    assert tr.vid_vladeltsa('a\\.b\\(c\\)*d*') == 'a.b(c)d'


def test_kvitanciya_pishet_summu_otpravlennogo(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    rid, tekst = vypusk(akt, dom, tmp_path)
    r = dv.kvitanciya(akt, rid, '9501', [otvet(akt, rid, ['9501'])])
    assert r['state'] == 'confirmed'
    (e,) = sobytie(akt, rid)
    o = e['otpravleno']
    assert o['sha'] == tr.sha(tekst.strip()) == o['sha_vypuska'] and o['sovpal'] is True and o['ne_voshlo'] == 0
    assert o['bajty'] == o['bajty_vypuska'] == len(tekst.strip().encode()) and o['bajty_vid'] == o['bajty_vid_vypuska'] < o['bajty']
    assert o['strok'] == o['strok_vypuska'] == len([x for x in tekst.splitlines() if x.strip()])


def test_otpravleno_menshe_vypuska_ne_teryaetsya(tmp_path):
    """Как №5771/№5776: в отправленном нет строки выпуска. Сверка видит расхождение (другой текст), в событии — сумма отправленного, сколько строк не вошло и их отпечатки."""
    akt, dom = aktivnaya(tmp_path)
    rid, tekst = vypusk(akt, dom, tmp_path)
    stroki = [x for x in tekst.splitlines() if x.strip()]
    ushlo = '\n'.join(stroki[:1] + stroki[2:])                          # вторая строка выпуска не ушла
    dv.kvitanciya(akt, rid, '9502', [otvet(akt, rid, ['9502'], tekst=ushlo)])
    (e,) = sobytie(akt, rid)
    o = e['otpravleno']
    assert e['ishod'] == 'drugoj' and o['sha'] == tr.sha(ushlo.strip()) != o['sha_vypuska'] and o['sovpal'] is False
    assert o['ne_voshlo'] == 1 and o['ne_voshlo_otpechatki'] == [tr.sha(stroki[1].strip())[:16]] and o['strok'] == o['strok_vypuska'] - 1
    assert o['bajty'] < o['bajty_vypuska']
    with s.tx(akt, True) as c:                                          # историю не правили: событие одно, доставка не «подтверждена» вопреки тексту
        assert c.execute('SELECT state FROM deliveries WHERE report=?', (rid,)).fetchone() == ('failed',)


def test_zapis_bez_summy_ne_lomaet_sverku(tmp_path):
    """Записи транспорта, снятые до Z110, суммы размеров не содержат — поля None, событие пишется."""
    akt, dom = aktivnaya(tmp_path)
    rid, _ = vypusk(akt, dom, tmp_path)
    z = otvet(akt, rid, ['9503'])
    z.pop('bajty'), z.pop('bajty_vid')
    dv.kvitanciya(akt, rid, '9503', [z])
    o = sobytie(akt, rid)[0]['otpravleno']
    assert o['bajty'] is None and o['bajty_vid'] is None and o['sovpal'] is True and o['bajty_vypuska'] > 0
