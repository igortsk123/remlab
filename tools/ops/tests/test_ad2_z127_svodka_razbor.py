"""Z127 · разбор сводки 16:32 (владелец TG 5570: «сводка неправильно формируется, 86 % странно»). Две ошибки, найденные сверкой строк выпуска с первоисточником:
1. ⛔️ «Z129 стоит 2 ч», «Z90 стоит 4 ч», «Z102 стоит 10 ч» — задачи закрыты/освобождены/в очереди по журналу, а считались «стоящими» по старому окну и по % реестра;
2. «Показ /try 100 % · 👷 нет свежих данных» — цикл свежий, просто на направление никого не назначено: «нет данных» ≠ «никто не работает»;
(Третья находка — тревога «раздай … первая Z119» — отдельной правки не требует: текст живого окна обновляется каждый цикл, а мёртвое гасит правка Z127 «окна больше нет».)"""
import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
from test_zhurnal_epizody import H, T0, m, svobodnoe  # noqa: E402,F401  — стенд журнала задач (без боевых файлов)
import pytest  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402


@pytest.fixture
def h(tmp_path):
    return H(tmp_path)


def zhurnal_z(h):
    """Z1 — закрыта с проверкой, Z2 — в ходе, Z3 — в очереди, Z4 — освобождена (очередь), Z5 — отменена."""
    W = h.v_hod('Z1', T0, 'pakardev/r7')
    h.rab('sdal', W, T0, sha='a' * 40)
    h.D('zakryt', 'Z1', T0, sha='a' * 40, proverka='CI: зелёный · живое: проверено вручную')
    h.v_hod('Z2', T0, 'pakardev/r6')
    h.D('novaya', 'Z3', T0, tekst='в очереди')
    h.D('ochered', 'Z3', m(5))
    h.v_hod('Z4', T0, 'pakardev/r8')
    h.D('osvobodil', 'Z4', m(60), prover_do=(T0 + timedelta(hours=5)).strftime('%Y-%m-%dT%H:%MZ'))
    h.D('novaya', 'Z5', T0, tekst='дубль')
    h.D('otmenena', 'Z5', m(5), tekst='не задача: дубль')


def test_ne_v_rabote_zhurnalom(h, monkeypatch):
    import zhurnal_zadach as ZZ
    zhurnal_z(h)
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    assert sv.ne_v_rabote_zhurnalom(h.d) == {'Z1', 'Z3', 'Z4', 'Z5'}                      # Z2 в ходе — «стоять» ей можно
    assert sv.ne_v_rabote_zhurnalom(h.d + '-net-takoj-papki') == set()                      # журнала нет — пусто, не падаем
    monkeypatch.setattr(ZZ, 'DIR', h.d)
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    assert sv.ne_v_rabote_zhurnalom() == set()                                              # тесты без сети журнал не читают


def test_stoit_ne_pishetsya_pro_zakrytuyu_osvobozhdennuyu_i_ochered(h, tmp_path, monkeypatch):
    """Боевая проводка `ocenki_otkrytyh`: все пять задач открыты в реестре и последнее окно старше порога; «стоит» остаётся только у той, что в ходе по журналу.
    Убери цикл `for z in ne_v_rabote_zhurnalom()` — у Z1/Z3/Z4/Z5 снова «стоит» (красный)."""
    import hod_zadachi as hz
    import store as s
    import zhurnal_zadach as ZZ
    from test_ad2_dostavka import aktivnaya, at
    akt, dom = aktivnaya(tmp_path, pokazano='')
    zhurnal_z(h)
    monkeypatch.setattr(ZZ, 'DIR', h.d)
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    monkeypatch.setattr(hz, 'kommity', lambda now, **kw: {})
    now = at('09:02')
    staroe = (now - timedelta(hours=20)).isoformat()
    otkr = [dict(id=z, kto='', pr=10, sut='x') for z in ('Z1', 'Z2', 'Z3', 'Z4', 'Z5')]
    okna = dict(hod={z['id']: staroe for z in otkr}, zanyaty=set())
    with s.tx(akt, True) as c:
        o = sv.ocenki_otkrytyh(c, now, otkr, okna)
    assert o['Z2']['stoit'] is not None, o                                                  # в ходе по журналу и 20 ч тишины — «стоит» честно
    for z in ('Z1', 'Z3', 'Z4', 'Z5'):
        assert o[z]['stoit'] is None and o[z]['ist'] is None, (z, o[z])


def test_napravlenie_bez_naznachenij_pri_svezhem_cikle_nikto_ne_rabotaet(tmp_path, monkeypatch):
    """Свежий цикл, на направление никого не назначено → «сейчас никто не назначен»; цикл старый → «нет свежих данных» (как было). Откати подмену — красный."""
    import store as s
    from test_ad2_dostavka import aktivnaya, at
    from test_ad2_z110_svodka import polozhit, vyd, tekst
    polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    t = tekst(vyd(akt, dom, tmp_path, '09:02')).splitlines()
    line = [x for x in t if x.startswith('👷 ')]
    assert 'Работников: 1' in t and any('сейчас никто не назначен' in x for x in line), t
    assert not any(x == '👷 нет свежих данных' for x in line), t
    with s.tx(akt) as c:
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('20:00'), shablon=True)]
    assert any(x == '👷 нет свежих данных' for x in st) and not any('сейчас никто не назначен' in x for x in st), st



def test_vne_sostava_ne_derzhit_zakrytuyu_zhurnalom():
    """Astra (разбор 16:32, п. 6): Z129 закрыта в журнале, а в реестре осталось 5 % — в «Вне состава» и в «состав неполон» её быть не должно. Убери `z.get(zakryta_zhurnal)` в sostav.vne_sostava — красный."""
    import sostav as sg
    sost = dict(napravleniya=[dict(id="d1", nazvanie="н", etapy=[dict(z="Z1", chto="э", ves=100)], bez_vesa=["Z2", "Z3"])])
    zz = [dict(id="Z1", pr=100, razdel="", kto=""), dict(id="Z2", pr=5, razdel="", kto="", zakryta_zhurnal=True),
          dict(id="Z3", pr=5, razdel="", kto=""), dict(id="Z4", pr=5, razdel="", kto="", zakryta_zhurnal=True), dict(id="Z5", pr=5, razdel="", kto="")]
    po_napr, bez_napr = sg.vne_sostava(sost, zz, {})
    assert po_napr == {"d1": ["Z3"]} and bez_napr == ["Z5"], (po_napr, bez_napr)


def test_zagolovok_gotovnosti_s_chislom_otkrytyh_vne_sostava():
    """Решение директора 25.12 (TG 5570): «Готовность направлений: 86% (вне состава открыто N задач)»; склонение; ничего вне состава — без скобок. Убери счёт vne/vne_bez_napr или склонение — красный."""
    import svodka_shablon as shb
    g = lambda vne, bez: dict(obshchaya=86, napravleniya=[dict(vne=vne)], vne_bez_napr=bez)
    assert shb.zagolovok_gotovnosti(g(["Z1", "Z2"], ["Z3", "Z4", "Z5", "Z6", "Z7"])) == "*Готовность направлений: 86% (вне состава открыто 7 задач)*"
    assert shb.zagolovok_gotovnosti(g(["Z1"], [])) == "*Готовность направлений: 86% (вне состава открыто 1 задача)*"
    assert shb.zagolovok_gotovnosti(g([], ["Z3", "Z4", "Z5"])) == "*Готовность направлений: 86% (вне состава открыто 3 задачи)*"
    assert "открыто 11 задач)" in shb.zagolovok_gotovnosti(g(["Z%d" % i for i in range(11)], [])) and "открыто 21 задача)" in shb.zagolovok_gotovnosti(g(["Z%d" % i for i in range(21)], []))
    assert shb.zagolovok_gotovnosti(g([], [])) == "*Готовность направлений: 86%*"
