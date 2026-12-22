"""Z104 · сверка с Z110 п. 4–5: то, что требование Z104 не закрывалось сводкой по образцу, — шапка в сверке транспорта, строка на задачу под направлением, честная строка «данные неполные»."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_z110_svodka import aktivnaya, plan_tekst, polozhit, prinyat, tekst, vyd  # noqa: E402,F401
import svodka_iz_bazy as sv  # noqa: E402
import svodka_shablon as shb  # noqa: E402
import transport as tr  # noqa: E402


def test_shapka_obrazca_uznaetsya_v_sverke_transporta():
    for pervaya in ('*Обход 09:02 пт*', '*📊 RemLab \\| Статус на 09:02, пятница*', '📊 RemLab | Статус на 09:02, пятница'):
        assert tr.otpechatok(pervaya + '\nещё строка')['shapka'] is True, pervaya
    for ne_shapka in ('привет', 'Статус на 09:02', '*Общая готовность проекта: 50%*'):
        assert tr.otpechatok(ne_shapka + '\nещё')['shapka'] is False, ne_shapka


def test_pravlenyj_vruchnuyu_tekst_nashego_vypuska_drugoj_a_ne_chuzhoj():
    nash = tr.otpechatok('*📊 RemLab \\| Статус на 09:02, пятница*\nа\nб\nв\nг\nд\nе')
    pravlenyj = tr.otpechatok('*📊 RemLab \\| Статус на 09:02, пятница*\nсовсем другое\nи другое\nи ещё\nи ещё одно\nа')   # 1 строка из 7 совпала — по шапке всё равно «наш, но другой»
    chuzhoj = tr.otpechatok('привет, как дела\nа')
    assert tr.sravnit(nash, pravlenyj) == 'drugoj' and tr.sravnit(nash, chuzhoj) is None


def test_stroka_na_zadachu_pod_napravleniem(tmp_path, monkeypatch):
    polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    st = tekst(vyd(akt, dom, tmp_path, '09:02')).splitlines()
    i = st.index('2. Диапазоны | 0%')
    assert '🕓 Z4 · диапазон без журнала · 0 % · в очереди' in st[i:i + 6]                  # что · % · что дальше — внутри направления, где задача числится
    assert [x for x in st if x.startswith('🕓 Z4 · ')] == ['🕓 Z4 · диапазон без журнала · 0 % · в очереди']          # и ровно один раз


def test_zadach_v_napravlenii_ne_bolshe_predela_ostalnoe_v_plan(tmp_path, monkeypatch):
    polozhit(tmp_path, monkeypatch)
    monkeypatch.setattr(shb, 'MAKS_ZADACH_V_NAPRAVLENII', 0)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    r = vyd(akt, dom, tmp_path, '09:02')
    t, p = tekst(r), plan_tekst(r)
    assert '… ещё 1 — в /plan' in t and '🕓 Z4 · диапазон без журнала · 0 % · в очереди' not in t
    assert '🕓 Z4 · диапазон без журнала · 0 % · в очереди' in p and '… ещё' not in p.split('Как считается')[0]


def test_ne_vidno_rabochih_chestnaya_stroka_v_mesayushchem(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path, pokazano='')
    orig = sv.plan_dnya
    monkeypatch.setattr(sv, 'plan_dnya', lambda c, now, zz: {**orig(c, now, zz), 'ne_vidno': ['Salad', 'рабочие algor']})
    st = tekst(vyd(akt, dom, tmp_path, '09:02')).splitlines()
    i = st.index('⛔️ Что мешает работе')
    mesh = st[i:i + 6]
    assert any(x.startswith('❗ Не видно рабочих на: algor') and 'неполным' in x for x in mesh) and 'Нет свежих данных: Salad' in mesh
