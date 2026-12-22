"""Z110 п. 4–5 (аудит 17 раздел 2): сводка владельцу по образцу (TG 5846/5847) и общая готовность по утверждённому составу с фиксированными весами.
Состав в тестах — файл в tmp_path (AD2_SOSTAV); боевого состава в коде нет: нет файла — «готовность пока не рассчитана»."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, kvit  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
import dostavka as dv  # noqa: E402
import sostav as sg  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402
import svodka_shablon as shb  # noqa: E402
from test_ad2_z110_priemka import prinyat, tekst, vyd  # noqa: E402

UTV = dict(kem='владелец', kogda='2026-12-21', tg=5846)


def sostav_dict(**kw):
    d = dict(utverzhdeno=dict(UTV), prioritet='довести покраску сотни',
             napravleniya=[dict(id='d1', nazvanie='Покраска', etapy=[dict(z='Z1', chto='покрасить сотню', ves=50), dict(z='Z2', chto='вторая сотня', ves=30)]),
                           dict(id='d2', nazvanie='Диапазоны', etapy=[dict(z='Z4', chto='диапазон без журнала', ves=20)])])
    d.update(kw)
    return d


def polozhit(tmp_path, monkeypatch, d=None, tekst_=None):
    f = tmp_path / 'sostav.json'
    f.write_text(tekst_ if tekst_ is not None else json.dumps(d or sostav_dict(), ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('AD2_SOSTAV', str(f))
    return f


def plan_tekst(r):
    return open(r['fayl_plan'], encoding='utf-8').read().replace('\\', '')


# ── состав: правила файла ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('izmenit,pochemu', [
    (lambda d: d.pop('utverzhdeno'), 'не утверждён'),
    (lambda d: d['utverzhdeno'].pop('tg'), 'не утверждён'),
    (lambda d: d['napravleniya'][0]['etapy'][0].update(ves=55), 'сумма весов 105'),
    (lambda d: d['napravleniya'][0]['etapy'][0].update(ves=0), 'вес — целое больше 0'),
    (lambda d: d['napravleniya'][0]['etapy'][0].update(ves=50.0), 'вес — целое больше 0'),
    (lambda d: d['napravleniya'][0]['etapy'][0].update(ves=True), 'вес — целое больше 0'),
    (lambda d: d['napravleniya'][1]['etapy'][0].update(z='Z1'), 'повторяется'),
    (lambda d: d['napravleniya'][1].update(etapy=[]), 'нет этапов'),
    (lambda d: d['napravleniya'][1].update(id='d1'), 'id повторяется'),
    (lambda d: d['napravleniya'][0]['etapy'][0].update(z='номер'), 'нужен номер задачи'),
    (lambda d: d.update(napravleniya=[]), 'нет направлений'),
])
def test_sostav_pravila(izmenit, pochemu):
    d = sostav_dict()
    izmenit(d)
    with pytest.raises(sg.Oshibka, match=pochemu):
        sg.razobrat(json.dumps(d))
    assert sg.razobrat(json.dumps(sostav_dict()))['napravleniya'][0]['id'] == 'd1'


def test_sostav_ne_json_i_net_faila(tmp_path):
    with pytest.raises(sg.Oshibka, match='не разобран'):
        sg.razobrat('{не json')
    assert sg.zagruzit(str(tmp_path / 'net.json')) == (None, None, 'файла состава проекта нет')


def test_gotovnost_chistaya_vesa_fiksirovany():
    d = sostav_dict()
    g = sg.gotovnost(d, {'Z1': 1}, {'Z1', 'Z2', 'Z4'})
    assert g['obshchaya'] == 50 and [n['pct'] for n in g['napravleniya']] == [62, 0] and g['ne_proveryaetsya'] == []
    g = sg.gotovnost(d, {'Z1': 1, 'Z2': 1, 'Z4': 1}, {'Z1', 'Z2', 'Z4'})
    assert g['obshchaya'] == 100
    g = sg.gotovnost(d, {'Z4': 1, 'Z9': 1}, {'Z1', 'Z4'})                                        # лишнее принятое в состав не входит; Z2 нет в базе — не считается и названа
    assert g['obshchaya'] == 20 and g['ne_proveryaetsya'] == ['Z2']


# ── сводка: образец, готовность ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_net_sostava_gotovnost_ne_rasschitana(tmp_path):
    akt, dom = aktivnaya(tmp_path, pokazano='')
    prinyat(akt)
    r = vyd(akt, dom, tmp_path, '09:02')
    t, p = tekst(r), plan_tekst(r)
    st = t.splitlines()
    assert st[0] == '*📊 RemLab | Статус на 09:02, пятница*' and st[1] == 'Готовность проекта: пока не рассчитана', t
    assert '68' not in t and not re.search(r'готовност\w* проекта: \d', t, re.I) and 'Детально:' in t
    assert 'Готовность пока не рассчитана: файла состава проекта нет.' in p and 'Как считается' not in p


def test_s_sostavom_tolko_prinyatye_etapy(tmp_path, monkeypatch):
    """Z1 принята при 5 % в реестре — вес 50; Z2 в реестре 100 % без приёмки — 0 («100 % без проверки» не считается); доля дня принятых задач в проценте не участвует."""
    polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    r0 = vyd(akt, dom, tmp_path, '08:47')
    assert '*Общая готовность проекта: 0%*' in tekst(r0).replace('\\', '') or 'Общая готовность проекта: 0%' in tekst(r0)
    kvit(akt, r0['vypusk'], '9001')
    prinyat(akt)
    r = vyd(akt, dom, tmp_path, '09:02')
    t = tekst(r)
    assert 'Общая готовность проекта: 50%' in t, t
    assert re.search(r'(?m)^1\. Покраска \| 62%$', t) and re.search(r'(?m)^2\. Диапазоны \| 0%$', t), t


def test_sto_procentov_bez_priemki_ne_gotovnost(tmp_path, monkeypatch):
    polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    r = vyd(akt, dom, tmp_path, '09:02')                     # Z2 — 100 % в реестре, вердикта нет
    assert 'Общая готовность проекта: 0%' in tekst(r)
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM verdicts').fetchone()[0] == 0


# ── Z104 22.12: режим «принято по реестру» (боевой состав — 6 направлений, в базе принято 2 из 109, по реестру 83 %) ────────────────────────────

SOSTAV_22_12 = [   # (направление, [(Zn, вес)]) — боевой состав от 22.12 (утвердил директор); % реестра — zadachi-1222.tsv
    ('d1', [('Z44', 9), ('Z81', 6), ('Z52', 5), ('Z69', 4)]),
    ('d2', [('Z74', 8), ('Z79', 6), ('Z80', 4), ('Z95', 5), ('Z92', 3)]),
    ('d3', [('Z71', 7), ('Z72', 3), ('Z66', 2), ('Z93', 6)]),
    ('d4', [('Z54', 3), ('Z60', 5)]),
    ('d5', [('Z87', 5), ('Z47', 5), ('Z82', 2)]),
    ('d6', [('Z76', 4), ('Z96', 2), ('Z75', 2), ('Z85', 2), ('Z94', 2)]),
]
REESTR_22_12 = dict(Z92=96, Z60=92, Z87=90, Z76=95)                                          # остальные этапы — 100 %


def sostav_6(**kw):
    d = dict(utverzhdeno=dict(UTV), napravleniya=[dict(id=i, nazvanie=f'направление {i}', etapy=[dict(z=z, chto=f'этап {z}', ves=v) for z, v in et])
                                                  for i, et in SOSTAV_22_12])
    d.update(kw)
    return d


def test_rezhim_reestr_shest_napravlenij_gotovnost_kak_po_reestru():
    """Состав из 6 направлений: в базе принята одна Z96 (как 22.12 — «2 %»); режим «reestr» даёт 83 % как по реестру, без режима — прежние 2 %."""
    zz = [dict(id=z, pr=REESTR_22_12.get(z, 100)) for _, et in SOSTAV_22_12 for z, _ in et]
    v_baze = {z['id'] for z in zz}
    prin = {'Z96': dict(verdikt='v1', rev=2, at='2026-12-20T19:47Z')}
    po_umolchaniyu = sostav_6()
    assert sg.razobrat(json.dumps(po_umolchaniyu))['napravleniya'] and sg.gotovnost(po_umolchaniyu, sg.prinyatye_po_rezhimu(po_umolchaniyu, prin, zz), v_baze)['obshchaya'] == 2
    d = sostav_6(prinyato_po='reestr')
    g = sg.gotovnost(d, sg.prinyatye_po_rezhimu(sg.razobrat(json.dumps(d)), prin, zz), v_baze)
    assert g['obshchaya'] == 83 and [n['pct'] for n in g['napravleniya']] == [100, 88, 100, 38, 58, 67], g
    assert sorted(e['z'] for n in g['napravleniya'] for e in n['etapy'] if not e['prinyat']) == ['Z60', 'Z76', 'Z87', 'Z92']      # 96/92/90/95 % — не 100, не приняты
    assert prin == {'Z96': dict(verdikt='v1', rev=2, at='2026-12-20T19:47Z')}                                                  # настоящая приёмка не тронута


def test_rezhim_neizvestnyj_ne_prinimaetsya():
    with pytest.raises(sg.Oshibka, match='prinyato_po'):
        sg.razobrat(json.dumps(sostav_dict(prinyato_po='vse')))


def test_rezhim_reestr_v_svodke_i_plane(tmp_path, monkeypatch):
    """В живой сводке: Z1 принята (50) + Z2 со 100 % в реестре без приёмки (30) = 80 %; режим назван в /plan. Без режима — 50 % и вердиктов в базе не появляется."""
    polozhit(tmp_path, monkeypatch, sostav_dict(prinyato_po='reestr'))
    akt, dom = aktivnaya(tmp_path, pokazano='')
    prinyat(akt)
    r = vyd(akt, dom, tmp_path, '09:02')
    p = plan_tekst(r)
    assert 'Общая готовность проекта: 80%' in tekst(r) and '• принят — Z2 · вторая сотня (вес 30)' in p, tekst(r)
    assert 'режим состава «по реестру»' in p and 'только по приёмке текущей ревизии' not in p
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM verdicts').fetchone()[0] == 1                         # одна настоящая (prinyat) — задним числом ничего не пишем


def test_plan_formula_istochnik_i_etapy(tmp_path, monkeypatch):
    polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    prinyat(akt)
    r = vyd(akt, dom, tmp_path, '09:02')
    p, t = plan_tekst(r), tekst(r)
    sha = sg.zagruzit()[1]
    assert 'Как считается готовность:' in p and f'отпечаток {sha[:8]}' in p and 'утверждён владелец 2026-12-21 (TG 5846)' in p
    assert '50 из 100 → 50%' in p and 'этапов принято 1 из 3' in p
    assert '• принят — Z1 · покрасить сотню (вес 50)' in p and '• не принят — Z2 · вторая сотня (вес 30)' in p
    assert 'Как считается готовность' not in t and '(вес ' not in t                                           # владельцу в сообщении — число и направления, формула — в /plan
    assert re.search(r'снимок 18\.12 09:02 · [0-9a-f]{8}', p) and '1. покрасить сотню — принято' in p      # один снимок, и разделы плана на месте


def test_sostav_ne_po_pravilam_ne_pridumyvaet_chislo(tmp_path, monkeypatch):
    d = sostav_dict()
    d['napravleniya'][0]['etapy'][0]['ves'] = 55
    polozhit(tmp_path, monkeypatch, d)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    prinyat(akt)
    r = vyd(akt, dom, tmp_path, '09:02')
    assert 'Готовность проекта: пока не рассчитана' in tekst(r) and 'Общая готовность' not in tekst(r)
    assert 'Готовность пока не рассчитана: сумма весов 105, нужно 100.' in plan_tekst(r)
    polozhit(tmp_path, monkeypatch, tekst_='[]')                                                 # и ломаный файл — так же
    r = vyd(akt, dom, tmp_path, '09:17') if kvit(akt, r['vypusk'], '9002') else None
    assert 'Готовность проекта: пока не рассчитана' in tekst(r)


def test_zadachi_net_v_baze_ne_schitayutsya(tmp_path, monkeypatch):
    d = sostav_dict()
    d['napravleniya'][1]['etapy'][0]['z'] = 'Z99'
    polozhit(tmp_path, monkeypatch, d)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    prinyat(akt)
    r = vyd(akt, dom, tmp_path, '09:02')
    assert 'не проверяется (задачи нет в базе): Z99' in plan_tekst(r) and 'Общая готовность проекта: 50%' in tekst(r)


def test_sobytie_sostava_odin_raz_na_fajl(tmp_path, monkeypatch):
    f = polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')

    def sobytiya():
        with s.tx(akt, True) as c:
            return c.execute("SELECT json_extract(details,'$.sha') FROM history WHERE kind='ad2.sostav' ORDER BY seq").fetchall()
    r = vyd(akt, dom, tmp_path, '09:02')
    kvit(akt, r['vypusk'], '9003')
    r = vyd(akt, dom, tmp_path, '09:17')
    kvit(akt, r['vypusk'], '9004')
    assert len(sobytiya()) == 1
    d = sostav_dict()
    d['napravleniya'][0]['etapy'][0].update(ves=40)
    d['napravleniya'][1]['etapy'][0].update(ves=30)                                              # веса изменили → видно по истории
    f.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    vyd(akt, dom, tmp_path, '09:32')
    assert len(sobytiya()) == 2 and sobytiya()[0] != sobytiya()[1]


# ── работники, ⛔️, ❓, 🎯, нет свежих данных ──────────────────────────────────────────────────────────────────────────────────────────────

def test_rabotniki_po_serveram_i_net_svezhih_dannyh(tmp_path):
    akt, dom = aktivnaya(tmp_path, pokazano='')
    r = vyd(akt, dom, tmp_path, '09:02')
    t = tekst(r)
    assert 'Работников: 1' in t and '👷 pakardev — 1' in t and 'нет свежих данных' not in t.split('⛔️')[0], t
    with s.tx(akt) as c:                                                                           # цикл старше SVEZHO_CH — работников не знаем, а не «нуль»
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('20:00'), shablon=True)]
    assert 'Работников: нет свежих данных' in st and '👷 pakardev — нет свежих данных' in st
    assert shb.stroki_rabotnikov(dict(algor=None, pakardev=2))[:2] == ['Работников: 2 (по algor — нет свежих данных)', '👷 algor — нет свежих данных']


def test_salad_i_clore_bez_dannyh_i_dengi(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path, pokazano='')
    r = vyd(akt, dom, tmp_path, '09:02')
    st = tekst(r).splitlines()
    i = st.index('⛔️ Что мешает работе')
    assert 'Нет свежих данных: Salad, Clore' in st[i:i + 6]                                      # не прочитано — словами, не «ничего не мешает» и не нули
    orig = sv.plan_dnya
    monkeypatch.setattr(sv, 'plan_dnya', lambda c, now, zz: {**orig(c, now, zz), 'ne_vidno': ['Salad']})      # Clore есть заказы — только Salad не прочитан
    with s.tx(akt) as c:
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:20'), shablon=True)]
    assert 'Нет свежих данных: Salad' in st and not any('Clore' in x for x in st)
    monkeypatch.setattr(sv, 'plan_dnya', lambda c, now, zz: {**orig(c, now, zz), 'ne_vidno': []})
    with s.tx(akt) as c:
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:20'), shablon=True)]
    assert not any(x.startswith('Нет свежих данных') for x in st)


def test_prioritet_iz_sostava_ili_net(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path, pokazano='')
    polozhit(tmp_path, monkeypatch)
    with s.tx(akt) as c:
        st = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:20'), shablon=True)]
    assert '🎯 Главный приоритет: довести покраску сотни' in st


def test_vopros_v_shablone_i_predel(tmp_path, monkeypatch):
    polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    q = [f'❓ {n} · Z{n} · вопрос {n} — советую да' for n in range(1, 5)]
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=q)
    st = tekst(r).splitlines()
    n = [f'❓ {k} · вопрос {k} — советую да' for k in range(1, 5)]                              # номер задачи владельцу не идёт
    assert n[0] in st and n[2] in st and n[3] not in st and n[3] in plan_tekst(r) and not any('Z1' in x for x in st if x.startswith('❓'))
    assert st.index('⛔️ Что мешает работе') < st.index(n[0]) < st.index('Детально:') and len(st) <= sv.MAKS_STROK_SHABLON and len(tekst(r)) <= sv.MAKS_ZNAKOV_SHABLON


def test_povtor_posle_sboya_transporta(tmp_path, monkeypatch):
    """Выпуск не дошёл: нового нет, пока не закрыт; после закрытия тот же состав и тот же процент — число не прыгает, приёмка не удваивается."""
    polozhit(tmp_path, monkeypatch)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    prinyat(akt)
    r1 = vyd(akt, dom, tmp_path, '09:02')
    assert vyd(akt, dom, tmp_path, '09:17', zapisi=[])['vypusk'] is None
    dv.ne_doshlo(akt, r1['vypusk'], 'проверка')
    r2 = vyd(akt, dom, tmp_path, '09:32')
    assert 'Общая готовность проекта: 50%' in tekst(r1) and 'Общая готовность проекта: 50%' in tekst(r2)
    assert plan_tekst(r2).count('Как считается готовность:') == 1


def test_predlozheniya_prostymi_slovami():
    """2–3 предложения: готово · сейчас (8-я колонка «что делаем» главнее описания этапа) · мешает/ждёт; ничего не придумано."""
    napr = dict(etapy=[dict(z="Z1", chto="первый", ves=50, prinyat=True), dict(z="Z2", chto="второй этап", ves=30, prinyat=False), dict(z="Z3", chto="третий", ves=20, prinyat=False)])
    po_id = {"Z2": dict(id="Z2", pr=40, kto="p3", chto="красим диваны"), "Z3": dict(id="Z3", pr=100, kto="p4")}
    a = shb.predlozheniya(napr, po_id, {}, True)
    assert a[:2] == ["Готово: первый.", "Сейчас: красим диваны."] and len(a) == 3, a
    b = shb.predlozheniya(napr, po_id, {"Z2": 7.4}, True)
    assert "Мешает: второй этап стоит 7 ч." in b and len(b) <= 3, b
    c = shb.predlozheniya(dict(etapy=[napr["etapy"][2]]), po_id, {}, True)
    assert c == ["Принятых этапов пока нет.", "Ждёт приёмки: третий."], c
    d = shb.predlozheniya(dict(etapy=[napr["etapy"][1]]), {}, {}, True)
    assert d[-1] == "Задач этих этапов в реестре нет — нет свежих данных.", d


# ── Z76 этап 0 (22.12): открытая задача вне состава видна, направление с ней не 100 % (Z112 в работе, а «Правка плана» показывала 100 %) ──────

def test_vne_sostava_napravlenie_po_bez_vesa_i_razdelu():
    """bez_vesa — первое; иначе раздел реестра, где этапы ОДНОГО направления; раздел двух направлений или без этапов — «не назначено». Закрытые и принятые — не в счёт."""
    d = sostav_6(prinyato_po='reestr')
    d['napravleniya'][0]['bez_vesa'] = ['Z112']                                         # как надо завести Z112 в «Правку плана»
    zz = [dict(id=z, pr=100, razdel=('Правка плана' if i == 'd1' else '/try' if i in ('d2', 'd3') else f'раздел {i}')) for i, et in SOSTAV_22_12 for z, _ in et]
    zz += [dict(id='Z112', pr=95, razdel='/try'), dict(id='Z113', pr=30, razdel='раздел d6'), dict(id='Z120', pr=10, razdel='/try'),
           dict(id='Z99', pr=99, razdel='Модели'), dict(id='Z130', pr=100, razdel='Модели'), dict(id='Z131', pr=40, razdel='Модели')]
    po_napr, bez = sg.vne_sostava(sg.razobrat(json.dumps(d)), zz, {'Z131': {}})
    assert po_napr == {'d1': ['Z112'], 'd6': ['Z113']} and bez == ['Z99', 'Z120'], (po_napr, bez)      # Z120 — раздел /try двух направлений: не угадываем
    zz += [dict(id='Z104', pr=98, razdel='обход', kto='отменена директором 22.12'), dict(id='Z105', pr=50, razdel='обход', kto='потолок снят, идёт')]
    po_napr, bez = sg.vne_sostava(sg.razobrat(json.dumps(d)), zz, {})
    assert 'Z104' not in bez and 'Z105' in bez, bez                                                     # отменённая — не открытая; «потолок снят» — не отмена


def test_vne_sostava_ne_100_procentov():
    d = sostav_6(prinyato_po='reestr')
    zz = [dict(id=z, pr=100, razdel='Правка плана' if i == 'd1' else f'раздел {i}') for i, et in SOSTAV_22_12 for z, _ in et]
    v_baze = {z['id'] for z in zz}
    sost = sg.razobrat(json.dumps(d))
    g0 = sg.gotovnost(sost, sg.prinyatye_po_rezhimu(sost, {}, zz), v_baze, zz)
    assert g0['obshchaya'] == 100 and g0['napravleniya'][0]['pct'] == 100 and g0['vne_bez_napr'] == []             # всё принято, вне состава ничего — честные 100
    zz.append(dict(id='Z112', pr=95, razdel='Правка плана'))
    g = sg.gotovnost(sost, sg.prinyatye_po_rezhimu(sost, {}, zz), v_baze | {'Z112'}, zz)
    assert g['napravleniya'][0]['pct'] == 99 and g['napravleniya'][0]['vne'] == ['Z112'] and g['obshchaya'] == 99, g
    assert [n['pct'] for n in g['napravleniya'][1:]] == [100] * 5 and g['napravleniya'][0]['prinyato'] == 24      # веса не тронуты, другие направления — как были
    assert sg.gotovnost(sost, sg.prinyatye_po_rezhimu(sost, {}, zz), v_baze)['obshchaya'] == 100                    # без реестра (старый вызов) — прежний счёт


@pytest.mark.parametrize('bez_vesa, pochemu', [('Z112', 'список номеров'), (['задача'], 'список номеров'), (['Z44'], 'уже есть в составе')])
def test_bez_vesa_pravila(bez_vesa, pochemu):
    d = sostav_6()
    d['napravleniya'][0]['bez_vesa'] = bez_vesa
    with pytest.raises(sg.Oshibka, match=pochemu):
        sg.razobrat(json.dumps(d))
    d['napravleniya'][0]['bez_vesa'] = ['Z112']
    d['napravleniya'][1]['bez_vesa'] = ['Z112']
    with pytest.raises(sg.Oshibka, match='уже есть в составе'):                                                      # одна задача — одно направление
        sg.razobrat(json.dumps(d))


def test_vne_sostava_v_svodke_i_plane(tmp_path, monkeypatch):
    """Живой путь (выпуск → текст → /plan): в составе только Z2 (100 % в реестре, режим «reestr»), Z1 5 % и Z4 0 % открыты вне состава.
    Z1 — bez_vesa направления, Z4 — тот же раздел реестра, что у Z2 (этапы одного направления) → «состав неполон: Z1, Z4», не 100 %. Общая — не 100."""
    d = dict(utverzhdeno=dict(UTV), prinyato_po='reestr',
             napravleniya=[dict(id='d1', nazvanie='Покраска', etapy=[dict(z='Z2', chto='вторая сотня', ves=100)], bez_vesa=['Z1'])])
    polozhit(tmp_path, monkeypatch, d)
    akt, dom = aktivnaya(tmp_path, pokazano='')
    r = vyd(akt, dom, tmp_path, '09:02')
    t, p = tekst(r), plan_tekst(r)
    assert 'Общая готовность проекта: 99%' in t and re.search(r'(?m)^1\. Покраска \| 99% · состав неполон: Z1, Z4$', t), t
    assert 'Все этапы состава приняты, но в работе задачи вне состава.' in t and 'Все этапы направления приняты.' not in t
    assert 'Вне состава, направление не назначено' not in t
    assert 'открытые задачи вне состава в % не входят' in p and 'Как считается' not in t
    # задачи без направления (раздел двух направлений и т. п.) — своей строкой: в сообщении до MAKS_VNE номеров, в /plan — все
    monkeypatch.setattr(sg, 'vne_sostava', lambda *a: ({}, [f'Z{n}' for n in range(90, 98)]))
    kvit(akt, r['vypusk'], '9101')
    r = vyd(akt, dom, tmp_path, '09:17')
    t, p = tekst(r), plan_tekst(r)
    assert 'Вне состава, направление не назначено: Z90, Z91, Z92, Z93, Z94, Z95 … ещё 2 — в /plan' in t, t
    assert 'Вне состава, направление не назначено: Z90, Z91, Z92, Z93, Z94, Z95, Z96, Z97' in p
    assert re.search(r'(?m)^1\. Покраска \| 100%$', t) and 'Общая готовность проекта: 99%' in t, t        # направление без своих — 100, общая — нет
