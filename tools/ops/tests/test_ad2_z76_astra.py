"""Z76 · круг 1 Astra по AD2 (25.12): правки по одной — тест + мутант. Файл растёт по пунктам (п.1 zavisshie, п.2 окно, п.3 «в ходе», …)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_ad2_zavisshie import mir, obhod, aktivnaya, zhurnal, SVOBODEN  # noqa: E402,F401
import resheniya as rs  # noqa: E402
import store as s  # noqa: E402
import zavisshie as zv  # noqa: E402


def test_k1_p1_otkaz_ne_ukazanie_eskalacii_net(mir):
    """Круг 1, п.1: отказ комплекта («нет разрешения») ничего не отправил — не считается указанием; после трёх обходов нет «после N указаний»."""
    aktivnaya(mir)
    rs.vklyuchit(mir['db'], 'p2', 'vkl', 'проба', hod=None)
    r1 = obhod(mir)
    assert r1['resheniya'][0][2] == 'otkaz' and any('нет разрешения' in x for x in r1['stroki'])
    for mn in (5, 20, 40):
        r = obhod(mir, mn)
        assert not any('после' in x and 'указаний' in x for x in r['stroki'])      # раньше после двух отказов — «хода нет после 2 указаний — нужен директор»
        assert [x for x in r['resheniya'] if x[0] == 'p6'] == []                   # тот же отказ не плодит новых решений каждый обход
    with s.tx(mir['db'], read=True) as c:
        assert zv.chislo_ukazanij(c, next(iter(_poruchenija(c))), False) == 0
    assert mir['tm'].vyzovy == []


def _poruchenija(c):
    import json
    return {json.loads(d)['poruchenie'] for (d,) in c.execute("SELECT details FROM history WHERE kind='ukazanie.ad2'")}


def test_k1_p1_nastoyashchie_ukazaniya_schitayutsya_po_prezhnemu(mir):
    """Контроль: настоящее указание (ушло) по-прежнему считается — лимит и эскалация работают."""
    aktivnaya(mir)
    rs.vklyuchit(mir['db'], 'p2', 'vkl', 'проба', hod=None)
    zv.razreshit(mir['db'], 24, 10, 'TG 8045')
    r = obhod(mir)
    assert r['resheniya'][0][2] == 'ushlo'
    with s.tx(mir['db'], read=True) as c:
        assert zv.chislo_ukazanij(c, next(iter(_poruchenija(c))), False) == 1
