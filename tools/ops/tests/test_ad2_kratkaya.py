"""AD2 · короткая сводка владельцу (svodka_iz_bazy.kratkaya) — ФУНКЦИОНАЛЬНАЯ (Z104; владелец TG 3960, директор 21.12): строка на задачу
«ЗНАК ZNN · что · % · дальше/ждёт/стоит», ✅ только 100 %, порядок ✅ → ❗ → изменившееся → ⏸ → прочие → 🕓, ❓ только «❓ N · ZNN · вопрос — советую …»
(≤ 3, прочие — в /plan), лишнее — «… ещё N — в /plan»; счётчики (принято N из M, состав, не видно, решения, сбои) владельцу не идут — в `schetchiki`/
`direktoru` выпуска и журнал; полное — в /plan (dostavka: fayl_plan) тоже без счётчиков."""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, kvit  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import dostavka as dv  # noqa: E402
import scenarii2 as sc  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

NOW = datetime(2026, 12, 18, 6, 38, tzinfo=timezone.utc)
ZZ = [dict(id=f'Z{n}', sut=f'задача {n} ' + 'длинное описание ' * (6 if n == 74 else 0), pr=p, kto='p1') for n, p in
      ((32, 5), (44, 99), (50, 95), (53, 100), (54, 95), (74, 60), (76, 85), (77, 95), (78, 0))]
PREZHDE = {'Z32': 5, 'Z44': 99, 'Z50': 95, 'Z53': 90, 'Z54': 95, 'Z74': 90, 'Z76': 85, 'Z77': 95}
STOIT = {'Z50': 15.2, 'Z32': 14.1, 'Z54': 14.0, 'Z44': 13.9, 'Z77': 4.2}
Q1 = '❓ 118 · Z32 · красить дальше без кошелька — советую да'
QN = '❓ 118 · красить дальше без кошелька — советую да'      # то же без номера задачи — так вопрос уходит владельцу (Z110 п. 6)
SCHETCHIKI = ('принято', 'по плану дня', 'открыто', 'состав', 'не видно', 'решений', 'в тени', 'без проверки', '📋', '🤖')


def test_poryadok_i_predel():
    t = sv.kratkaya(ZZ, PREZHDE, STOIT, NOW, [Q1])
    assert len(t) == sv.MAKS_STROK and t[0].startswith('*Обход 06:38') and t[-1] == Q1
    assert t[1].startswith('✅ Z53 · ') and t[1].endswith('· 100 %')
    assert [x[:6] for x in t[2:7]] == ['❗ Z50 ', '❗ Z32 ', '❗ Z54 ', '❗ Z44 ', '❗ Z77 '] and 'стоит 15 ч — p1' in t[2]       # дольше — выше
    assert t[7].startswith('⏳ Z74 · ') and '90 → 60 %' in t[7] and '…' in t[7]                                        # изменилась; суть сокращена
    assert t[-2].startswith('… ещё 2') and t[-2].endswith('— в /plan')                                                 # 🆕 Z78 и ⏳ Z76 не влезли
    assert all(' %' in x for x in t[1:-2])                                                                              # % у каждой строки задачи
    assert not any(x.startswith('✅') and '100 %' not in x for x in t)
    assert not any(k in '\n'.join(t) for k in SCHETCHIKI)


def test_bez_izmenenij_i_stroka_na_zadachu():
    t = sv.kratkaya(ZZ[:2], {'Z32': 5, 'Z44': 99}, {}, NOW)
    assert t[1] == 'за обход без изменений'
    assert t[2:] == ['⏳ Z32 · задача 32 · 5 % · дальше: p1', '⏳ Z44 · задача 44 · 99 % · дальше: p1']              # каждая открытая — своей строкой
    assert sv.kratkaya(ZZ, None, {}, NOW)[0].startswith('*Обход')                                                       # первый обход: прошлого нет
    assert sv.kratkaya([], None, {}, NOW)[1].startswith('❗ реестр задач пуст')


def test_ni_odno_zavershenie_ne_teryaetsya():
    """Аудит 16 п. 6: переполнение строк не глотает ✅; названо — то и считается сообщённым; переоткрытая и снова готовая — снова ✅."""
    zz = [dict(id=f'Z{n}', sut=f'дело {n}', pr=100, kto='') for n in range(30, 45)] + ZZ[5:7]
    q = '❓ 1 · Z1 · вопрос — советую да'
    t = sv.kratkaya(zz, {z['id']: z['pr'] for z in zz} | {'Z33': 90}, STOIT, NOW, [q], soobshch={'Z30', 'Z33'})
    assert len(t) <= sv.MAKS_STROK and t[1].startswith('✅ Z33 · ') and t[4].startswith('✅ ещё готовы: ')
    assert sv.gotovye_v_tekste('\n'.join(t)) == {f'Z{n}' for n in range(31, 45)}
    tesno = [f'❓ {n} · Z{n} · вопрос — советую да' for n in range(3)] + ['❓ 9 · Z9 · ещё — советую да']
    t = sv.kratkaya(zz, None, {}, NOW, tesno, dop=['❗ Не видно рабочих на: algor — «стоит N ч» неполно'], soobshch={'Z30'})   # места на одну строку
    assert len(t) <= sv.MAKS_STROK and sv.gotovye_v_tekste('\n'.join(t)) == {f'Z{n}' for n in range(31, 45)}
    assert sv.gotovye_v_tekste('✅ 53\\. дело 7 — 100 %\n⏳ 8\\. ✅ 9 %') == {'Z53'}                                       # прежний вид — в старых выпусках базы
    assert sv.gotovye_v_tekste('✅ Z53 · дело 7 · 100 %\n⏳ Z8 · ✅ 9 · 5 %\n✅ ещё готовы: Z39, Z40') == {'Z53', 'Z39', 'Z40'}


def test_zavershenie_do_dostavki(tmp_path):
    """Z2 готова, владельцу не названа → ✅ в выпуске; выпуск не дошёл — ✅ снова в следующем; дошёл — больше нет."""
    akt, dom = aktivnaya(tmp_path, pokazano='')

    def vyd(hhmm):
        r = dv.vydat(akt, 'dir-A', at(hhmm), tmp_path / 'vyp', okna=OKNA, koren=dom)
        return r['vypusk'], sv.gotovye_v_tekste(open(r['fayl'], encoding='utf-8').read())
    r, g = vyd('09:02')
    assert g == {'Z2'}
    with s.tx(akt) as c:
        dv.d.lost(c, r)
    dv.ne_doshlo(akt, r, 'проверка')
    r, g = vyd('09:17')
    assert g == {'Z2'}
    kvit(akt, r, '9003')
    assert vyd('09:32')[1] == set()


def test_sostav_snimok_i_kanal_plana(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    with s.tx(akt) as c:
        t = s.token(c)
        sc.prinyat_zadachu(c, t, 'Z1')                                                            # принята, в реестре не 100 % — Z110 п. 1: приёмка по ревизии, в тексте есть
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    assert sv.gotovye_v_tekste(open(r['fayl'], encoding='utf-8').read()) == {'Z1'}
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM report_items').fetchone()[0] == 1                  # названа в тексте — связь с завершением поставлена (Z96 20.12: не была)
        sn = json.loads(c.execute('SELECT snapshot FROM reports').fetchone()[0])[2]
    plan = open(r['fayl_plan'], encoding='utf-8').read()
    assert sn['snimok'] in plan and sn['plan_sha'] == s.sha(plan)
    assert sn['schet']['vsego'] == r['schetchiki']['vsego'] and 'prinyato' in sn['schet']        # счётчики — в снимке выпуска (аудит), не в тексте
    kuda = tmp_path / 'svodka-obhoda.md'
    assert dv.plan_zapisan(akt, r['vypusk'], r['fayl_plan'], kuda)['snimok'] == sn['snimok'] and kuda.read_text(encoding='utf-8') == plan
    with s.tx(akt, True) as c:
        assert c.execute('SELECT state FROM deliveries').fetchone() == ('inflight',)              # /plan записан — сводка всё равно не доставлена
    with pytest.raises(s.Conflict, match='не от этого'):
        dv.plan_zapisan(akt, r['vypusk'], r['fayl'], kuda)


def test_schetchiki_ne_vladelcu_a_v_zhurnal(tmp_path):
    """Z104: «принято N из M», состав, не видно, 🤖 — не в тексте и не в /plan; в JSON выпуска, снимке и журнале (одна строка на выпуск)."""
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('07:17'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    t = open(r['fayl'], encoding='utf-8').read().replace('\\', '')
    plan = open(r['fayl_plan'], encoding='utf-8').read().replace('\\', '')
    assert t.splitlines()[0] == '*📊 RemLab | Статус на 07:17, пятница*' and not any(k in t for k in SCHETCHIKI), t       # Z110 п. 4: вид по образцу владельца
    assert not any(k in plan for k in ('принято', 'по плану дня', 'без проверки', '📋')), plan
    assert 'Нет свежих данных: Salad, Clore' in t and 'Готовность проекта: пока не рассчитана' in t, t                  # Salad не читается, Clore закрыт — словами, не нулями
    assert (r['schetchiki']['prinyato'], r['schetchiki']['vsego']) == (0, 2) and r['schetchiki']['ne_vidno'] == ['Salad', 'Clore']
    j = tmp_path / 'zhurnal' / 'obhod-schetchiki.jsonl'
    z = dv.zhurnal_schetchikov(r, at('07:17'), str(j))
    zapisi = [json.loads(x) for x in j.read_text(encoding='utf-8').splitlines()]
    assert zapisi == [z] and z['vypusk'] == r['vypusk'] and z['plan']['vsego'] == 2
    assert dv.zhurnal_schetchikov(dict(vypusk=None), at('07:17'), str(j)) is None and len(j.read_text(encoding='utf-8').splitlines()) == 1


def test_vopros_tolko_po_formatu():
    ok = [f'❓ {n} · вопрос {n} — советую да' for n in range(1, 6)]
    staroe = [f'❓ {n} · Z{n} · вопрос {n} — советую да' for n in range(1, 6)]                  # Z110 п. 6: прежняя запись принимается, номер задачи убирается
    plohie = ['❓ 163, 175, 180–198 — у владельца', '❓ 9 · Z9 · вопрос без совета', '❓ вопрос без номера — советую да', '❓ 9 · делать Z9 — советую да', '❓ 9 · вопрос — советую влить Z9']
    for vh in (ok, staroe):
        v, v_plan, ne = sv.razdelit_voprosy(vh + plohie + ['  '])
        assert v == ok[-3:] and v_plan == ok[:-3] and ne == plohie                  # в сообщение — три новых (большие номера), старые — в /plan
    assert all(sv.VOPROS.match(x) for x in ok) and not any(sv.VOPROS.match(x) for x in plohie[:3])


def test_kto_kratko_i_hvost():
    assert sv.kto_kratko('ночь стоп (кошелёк); стулья 2 % ba6f367ec — вливаю пачкой n4') == 'ночь стоп (кошелёк)'
    dlinno = sv.kto_kratko('очень длинная запись без разделителей ' * 5)
    assert len(dlinno) <= sv.KTO_ZNAKOV + 2 and dlinno.endswith(' …')
    assert sv.kto_kratko('') == '' and sv.kto_kratko(None) == ''
    assert sv.hod_kratko('21.12 12:52 r2-router Z99: по ответу советника — flux своим слоем') == 'r2-router Z99: по ответу советника'
    z = dict(id='Z9', sut='дело', pr=40, kto='', hod='12:52 r2 сдал SHA abc')
    assert sv.hvost_zadachi(z, None) == 'дальше: r2 сдал SHA abc'                              # «кто» пусто — последний ход
    assert sv.hvost_zadachi(dict(z, kto='ждёт выкладки n34', hod=''), 7) == 'ждёт: выкладки n34'   # ждёт внешнего — не «стоит»
    assert sv.hvost_zadachi(dict(z, kto='p6'), 7.4) == 'стоит 7 ч — p6'
    assert sv.hvost_zadachi(dict(z, kto='', hod=''), None) == ''


def test_tihie_chasy_s_20(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    r = dv.vydat(akt, 'dir-A', at('20:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)               # 18.12 сводки шли до 20:47
    assert r['vypusk'] is None and 'с 20:00' in r['pochemu']
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM cycles').fetchone()[0] == 1                        # сам обход записан


def test_dostavka_korotko_plan_polno_i_kvitanciya(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    staryj = '❓ 7, 8 — у владельца'
    r = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom, voprosy=[Q1, staryj])
    korot = open(r['fayl'], encoding='utf-8').read().splitlines()
    poln = open(r['fayl_plan'], encoding='utf-8').read().splitlines()
    assert QN in korot and korot.index(QN) < korot.index('Детально:') and staryj not in korot and len(poln) >= len(korot) and sum(map(len, korot)) < 3800
    assert staryj in poln and r['voprosov_v_plan'] == 1                                            # не по формату — владельцу не в сообщение, а в /plan
    assert any('не по формату' in x and '7, 8' in x for x in r['direktoru'])                       # …и предупреждение директору
    with s.tx(akt, True) as c:
        zamorozhen = c.execute('SELECT text FROM reports WHERE id=?', (r['vypusk'],)).fetchone()[0]
    assert zamorozhen + '\n' == open(r['fayl'], encoding='utf-8').read()                           # аудит 16 п. 5: отправляется ровно замороженный текст
    kvit(akt, r['vypusk'], '9001')                                                                 # квитанция по ответу транспорта на новый вид текста
    assert dv.plan(akt)[1].splitlines() == korot                                                   # выпуск (квитанция) — короткий текст


def test_zhdut_i_stoyat_kazhdyj_svoej_strokoj():
    """Z104: ждущие внешнего — свои строки ⏸ «ждёт: …» (не ❗), ❗ — только настоящие «стоит N ч — …»."""
    zz = [dict(id="Z32", sut="покраска к5", pr=5, kto="p6"), dict(id="Z50", sut="контур", pr=98, kto="в main, ждёт выкладки n34"),
          dict(id="Z44", sut="сборка", pr=99, kto="ждёт первой правки владельца"), dict(id="Z78", sut="агент", pr=95, kto="p3 готово, в пачке, выкладка")]
    t = sv.kratkaya(zz, {z["id"]: z["pr"] for z in zz}, {"Z50": 22, "Z32": 21, "Z44": 21, "Z78": 6}, NOW)
    assert [x for x in t if x.startswith("❗")] == ["❗ Z32 · покраска к5 · 5 % · стоит 21 ч — p6"]
    assert [x for x in t if x.startswith("⏸")] == ["⏸ Z50 · контур · 98 % · ждёт: в main, ждёт выкладки n34",
                                                     "⏸ Z44 · сборка · 99 % · ждёт: первой правки владельца",
                                                     "⏸ Z78 · агент · 95 % · ждёт: p3 готово, в пачке, выкладка"]
