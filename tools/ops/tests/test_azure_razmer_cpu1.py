"""Z182-n11 (ведущая №6, 29.12): смена размера cpu1 даёт ❗ (К5) и ничего не гасит; скрипт r12 при суточном потолке тоже только ❗.
Зачем: D8 → D16 → D32 → D16 27–28.12 прошли без единой тревоги (на сервере стоял старый сторож), владелец узнал по счёту. Слово владельца: cpu1 работает постоянно (TG 6418–6422)."""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'bot'))
from test_azure_storozh import G, T0, g, vm  # noqa: E402,F401
import trevogi_ekran as TE  # noqa: E402

D8, D16, D32 = 'Standard_D8as_v5', 'Standard_D16as_v5', 'Standard_D32as_v5'
CPU = dict(sku=D16, nomer=2, teg_job='cpu-z154', teg_servis='2:cpu-mashina', spot=False)


def k5(r):
    return [x for x in r['stroki'] if getattr(x, 'k', None) == 'К5' and 'Размер машины' in x]


def tik(g, minut, sku, **kw):
    return g.tik(T0 + timedelta(minutes=minut), [vm('cpu1', **{**CPU, 'sku': sku, **kw})])


def test_pervoe_chtenie_tolko_zapominaetsya_trevogi_net(g):
    assert k5(tik(g, 0, D16)) == []
    assert k5(tik(g, 1, D16)) == []


def test_smena_d16_na_d32_odna_trevoga_k5_potom_tishina(g):
    tik(g, 0, D16)
    r = tik(g, 1, D32)
    t = k5(r)
    assert len(t) == 1 and t[0].startswith('❗ Размер машины «cpu1» сменился: D16as_v5 → D32as_v5')
    assert '17,66 → 35,33 долл.' in t[0] and 'потолок 20 → 40' in t[0] and 'не выключена' in t[0]
    assert k5(tik(g, 2, D32)) == []                                              # тот же размер — молчит
    assert len(k5(tik(g, 3, D16))) == 1                                          # понизили — тоже сообщаем (смена любая)


def test_trevoga_idyot_vladeltsu_i_v_rezhime_chteniya(g):
    tik(g, 0, D16)
    r = tik(g, 1, D8)
    assert G.dlya_chata(r['stroki'], None, 'chitat') and any('Размер машины' in s for s in G.dlya_chata(r['stroki'], None, 'chitat'))
    assert not any(s.startswith('[чтение') for s in k5(r))                      # К5: без пометки «сделал бы» (отправляется как есть)


def test_smena_razmera_nichego_ne_gasit_i_ne_menyaet_deistvij(g):
    tik(g, 0, D16)
    r = tik(g, 1, D32)
    assert r['novye'] == [] and r['schetchik'] == 0                              # ни одного действия над cpu1, ни счётчика срабатываний


def test_ne_cpu_mashina_ne_dayot_trevogi(g):
    a = vm('gpu1', sku='Standard_NC24ads_A100_v4', nomer=None)
    g.tik(T0, [a])
    r = g.tik(T0 + timedelta(minutes=1), [dict(a, sku='Standard_NC48ads_A100_v4')])
    assert k5(r) == []


def test_azure_ne_chitaetsya_sostoyanie_ne_menyaetsya(g):
    tik(g, 0, D16)
    g.tik(T0 + timedelta(minutes=1), [], azure_ok=False)
    assert k5(tik(g, 2, D16)) == []                                              # пропуск чтения размер «забытым» не делает
    assert len(k5(tik(g, 3, D32))) == 1


def test_bot_pokazyvaet_trevogu_otdelnoj_kartochkoj(g):
    tik(g, 0, D16)
    s = k5(tik(g, 1, D32))[0]
    z = TE.razobrat(str(s), None)
    assert z['znak'] == '❗' and 'Размер машины' in z['tekst'] and 'cpu1' in z['tekst'] and 'ничего не выключено' in z['tekst']
    assert 'сменился' in z['korotko']
