"""Z76 · живой обход 26.12 03:57 (шаг 2): Z60 закрыта в журнале задач (ЗАКРЫТ 01:29), а в сводке «⏳ Z60 … 98 % · дальше: закрыта (журнал, 01:29)» —
процент ещё из реестра, и задача считалась открытой (список ⏳, расчёт направления). Закрытая в журнале — не открытая: % = 100, в «готово» — «принято (журнал задач)»,
в открытых и ⏳ её нет. Сквозной тест на боевую проводку `kratkaya_iz_bazy` (подставной журнал, как test_ad2_z104_proverka_cifr)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
from test_zhurnal_epizody import H, T0  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402


def sobrat(tmp_path, monkeypatch, zakryt, shablon=False):
    """Свежая база AD2 + подставной журнал: Z1 (реестр < 100 %) в ходе или закрыта; боевая `kratkaya_iz_bazy` читает журнал сама."""
    import hod_zadachi as hz
    from test_ad2_dostavka import OKNA, aktivnaya, at
    import dostavka as dv
    import nablyudeniya as nab
    import store as s
    import zhurnal_zadach as ZZ
    akt, dom = aktivnaya(tmp_path, pokazano='')
    with s.tx(akt, True) as c:
        tok = dv.token(c, 'dir-A')
    nab.sobrat(akt, at('09:02'), okna=OKNA, koren=dom, token=tok)
    (tmp_path / 'zhurnal').mkdir()
    hh = H(tmp_path / 'zhurnal')
    W = hh.v_hod('Z1', T0, 'common/рабочий 1')
    if zakryt:
        hh.rab('sdal', W, T0, sha='a' * 40)
        hh.D('zakryt', 'Z1', T0, sha='a' * 40, proverka='CI: зелёный · живое: проверено вручную')
    monkeypatch.setattr(ZZ, 'DIR', hh.d)
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: {})
    monkeypatch.setattr(sv, 'stroka_vykladki', lambda now: None)
    monkeypatch.setattr(sv, 'shablon_okna', lambda c, now: dict(hod={}, zanyaty={'Z1'}))
    with s.tx(akt, True) as c:
        return [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:02'), md=False, shablon=shablon)]


def test_zakryta_v_zhurnale_ne_otkryta_dazhe_pri_reestre_menshe_100(tmp_path, monkeypatch):
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    v_hode = sobrat(tmp_path / 'a', monkeypatch, zakryt=False)
    assert any(x.startswith(('⏳ Z1', '❗ Z1', '⏸ Z1', '🆕 Z1')) for x in v_hode), v_hode            # опора: в ходе и % реестра < 100 — задача в открытых
    zakr = sobrat(tmp_path / 'b', monkeypatch, zakryt=True)
    z1 = [x for x in zakr if 'Z1 ' in x or x.endswith('Z1')]
    assert z1 and all(x.startswith('✅ Z1') and x.endswith('принято (журнал задач)') for x in z1), zakr
    assert not any(x.startswith(('⏳ Z1', '❗ Z1', '⏸ Z1', '🆕 Z1')) for x in zakr), zakr


def test_zakryta_ne_otkryta_i_v_vide_vladelca(tmp_path, monkeypatch):
    """Вид по образцу владельца (то, что идёт в Telegram): закрытой в журнале задачи нет среди ⏳/❗/⏸ строк направления."""
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    v_hode = sobrat(tmp_path / 'a', monkeypatch, zakryt=False, shablon=True)
    assert any(x.startswith(('⏳ Z1', '❗ Z1', '⏸ Z1')) for x in v_hode), v_hode
    zakr = sobrat(tmp_path / 'b', monkeypatch, zakryt=True, shablon=True)
    assert not any(x.startswith(('⏳ Z1', '❗ Z1', '⏸ Z1')) for x in zakr), zakr
