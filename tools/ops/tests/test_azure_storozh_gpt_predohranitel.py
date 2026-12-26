"""Z113, круг 1 Astra, п. 2 (25.12): GPT входит в предохранитель «час 10 / сутки 75» (remlab_guard.py:215: `gpt_vhod_1k` никто не заполнял — час GPT по 11 долл. предохранитель не видел).
Теперь приращение расхода GPT по токенам между чтениями Azure Monitor копится в таблице расхода отдельной строкой «GPT»; если предохранитель сработал и больше половины траты — GPT,
виновник — учётка GPT (снять развёртывания), а не чужая машина; в чат — без денег."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh import G, POROGI, T0, g, vm  # noqa: E402,F401
from test_azure_storozh_boevoj import ASTRA, GPT_ID, gpt_stend, s  # noqa: E402,F401

UCH = dict(id=GPT_ID, tip='openai', rabotaet=True, teg_servis='gpt', nomer=3, teg_job=None)


def gpt_v_rashod(g_, summa, kogda):
    g_.c.execute('INSERT INTO rashod VALUES (?,?,?,?)', (kogda.isoformat(), summa, None, G.CHTO_GPT))


def novye(r):
    return [(n['resurs'], n['deistvie'], n['prichina']) for n in r['novye']]


def test_gpt_11_dollarov_za_chas_srabatyvaet_predohranitel_vinovnik_uchetka_gpt(g):
    gpt_v_rashod(g, 11, T0 - timedelta(minutes=30))
    r = g.tik(T0, [UCH])
    assert novye(r) == [(GPT_ID, 'остановить', 'GPT по токенам: расход выше нормы (предохранитель)')]
    assert not any(ch.isdigit() for ch in novye(r)[0][2])                                         # в чат — без денег


def test_gpt_9_dollarov_za_chas_ne_srabatyvaet(g):
    gpt_v_rashod(g, 9, T0 - timedelta(minutes=30))
    assert g.tik(T0, [UCH])['novye'] == []


def test_gpt_za_sutki_bolshe_75_srabatyvaet_dazhe_kogda_kazhdyj_chas_mal(g):
    for k in range(10):
        gpt_v_rashod(g, 8, T0 - timedelta(hours=2 + 2 * k))                                        # 80 долл. за сутки, не больше 8 в окне часа
    assert novye(g.tik(T0, [UCH]))[0][:2] == (GPT_ID, 'остановить')


def test_gpt_меньше_половины_траты_виновник_по_прежнему_машина(g):
    g.c.execute('INSERT INTO rashod VALUES (?,?,?,?)', ((T0 - timedelta(minutes=30)).isoformat(), 12, None, 'аренда'))
    gpt_v_rashod(g, 4, T0 - timedelta(minutes=20))                                                 # 12 + 4 = 16 > 10, но GPT — четверть
    r = g.tik(T0, [vm('a'), UCH])
    assert [(n['resurs'], n['deistvie']) for n in r['novye']] == [('a', 'освободить виновника')]


def test_gpt_большая_часть_траты_но_учётки_с_меткой_нет_это_старый_путь(g):
    gpt_v_rashod(g, 11, T0 - timedelta(minutes=30))
    r = g.tik(T0, [vm('a')])                                                                       # снимать нечего — предохранитель не молчит, гасит самую дорогую машину
    assert [(n['resurs'], n['deistvie']) for n in r['novye']] == [('a', 'освободить виновника')]


def test_gpt_prirashchenie_первое_чтение_ноль_потом_разница_кэш_не_считается_дважды(tmp_path):
    c = G.otkryt(str(tmp_path / 'g.sqlite'))
    gs = lambda mes, ok=True: dict(ok=ok, mesyac=mes)                                              # noqa: E731
    t = T0
    assert G.gpt_prirashchenie(c, gs(40.0), t) == 0                                                # история до сторожа — не расход «за сейчас»
    assert G.gpt_prirashchenie(c, gs(40.0), t) == 0                                                # то же чтение из кэша
    assert G.gpt_prirashchenie(c, gs(51.0), t) == 11.0
    assert G.gpt_prirashchenie(c, gs(0.0, ok=False), t) == 0                                       # чтение не удалось
    assert G.gpt_prirashchenie(c, gs(53.0), t) == 2.0                                              # от последнего удавшегося (51)
    assert G.gpt_prirashchenie(c, None, t) == 0


def test_gpt_prirashchenie_summa_upala_a_mesyac_tot_zhe_nol_a_ne_ves_itog_zanovo(tmp_path):
    """rab2, 25.12: «новый месяц» — только при смене номера месяца. Azure Monitor поправил итог вниз (60 → 12) в тот же месяц — это не расход."""
    c = G.otkryt(str(tmp_path / 'g.sqlite'))
    G.gpt_prirashchenie(c, dict(ok=True, mesyac=60.0), T0)
    assert G.gpt_prirashchenie(c, dict(ok=True, mesyac=12.0), T0 + timedelta(hours=1)) == 0
    assert G.gpt_prirashchenie(c, dict(ok=True, mesyac=15.0), T0 + timedelta(hours=2)) == 3.0       # дальше растёт от нового значения


def test_gpt_prirashchenie_staraya_zapis_bez_nomera_mesyaca_ne_daet_skachka(tmp_path):
    """rab2 А2: запись прежнего формата {mesyac} (до правки) — тот же месяц, а не «новый»: прирост 1,0, не весь итог 21,0."""
    c = G.otkryt(str(tmp_path / 'g.sqlite'))
    G.sost_zapisat(c, 'gpt_pred', dict(mesyac=20.0))
    assert G.gpt_prirashchenie(c, dict(ok=True, mesyac=21.0), T0) == 1.0


def test_gpt_prirashchenie_novyj_mesyac_tolko_pri_smene_nomera_mesyaca(tmp_path):
    c = G.otkryt(str(tmp_path / 'g.sqlite'))
    G.gpt_prirashchenie(c, dict(ok=True, mesyac=900.0), T0)                                          # 23.12.2026
    assert G.gpt_prirashchenie(c, dict(ok=True, mesyac=3.0), datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc)) == 3.0     # 1 января: счёт обнулился, 3 долл. — новый расход
    assert G.gpt_prirashchenie(c, dict(ok=True, mesyac=3.0), datetime(2027, 1, 1, 0, 7, tzinfo=timezone.utc)) == 0


def test_nakopit_pishet_gpt_otdelnoj_strokoj(g):
    g.tik(T0, [])
    g.tik(T0 + timedelta(minutes=1), [], gpt_dollary=11.0)
    assert G.summa_gpt(g.c, T0) == 11.0 and G.summa(g.c, T0) >= 11.0


def test_srabatyvanie_cherez_azure_tik_gpt_snyat_v_chat_bez_deneg(s):
    """Сквозной путь: токены месяца выросли на 11 долл. между чтениями → развёртывания сняты, в чат — строка без сумм."""
    gpt_stend(s, {ASTRA: (10_000, 0)}, mes={ASTRA: (1_000_000, 0)})
    s.tik('boevoj')                                                                                 # первое чтение — точка отсчёта (8 долл. за месяц)
    assert s.fa.oai[GPT_ID] == [ASTRA]
    gpt_stend(s, {ASTRA: (10_000, 0)}, mes={ASTRA: (2_400_000, 0)})                                 # 19,2 — прибавка 11,2 долл. за 3 минуты
    s.tik('boevoj', T0 + timedelta(minutes=3))
    assert s.fa.oai[GPT_ID] == [] and [x for x in s.outbox() if 'предохранитель' in x] == []       # К1 — только после подтверждения Azure (шаг 1 совета): в проход команды его нет
    s.tik('boevoj', T0 + timedelta(minutes=5))
    t = [x for x in s.outbox() if 'предохранитель' in x]
    assert t and any('снимаю развёртывания' in x for x in t) and not any('долл' in x for x in t)             # (две строки К1, как у потолка GPT: «остановить: …» и «❗ GPT: …»)


def test_nemechenaya_uchetka_openai_tozhe_chitaetsya_monitorom_a_potolok_gpt_ne_srabatyvaet(s):
    """Круг 1 Astra, п. 3: токены учётки без метки remlab-servis=gpt (прямой запрос мимо обёртки) входят в расход GPT; развёртывания чужой учётки сторож не снимает — там «не трогать, ❗»."""
    gpt_stend(s, {ASTRA: (1_000_000, 0)}, mes={ASTRA: (1_000_000, 0)})
    s.fa.oai_tegi[GPT_ID] = {}
    s.tik('boevoj')
    zaprosy = [p for p in s.fa.metriki_zaprosy if 'timespan=2026-12-21' not in p]
    assert len(zaprosy) == 2                                                                         # сутки + месяц: учётку прочитали, хотя метки нет
    assert 'GPT по токенам' not in s.vse_teksty()                                                     # потолок GPT не срабатывал (её гасит старое правило «неизвестный ресурс»)
