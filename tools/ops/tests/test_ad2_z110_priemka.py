"""Z110 п. 1 (аудит 17, Z96): приёмка по актуальной ревизии и событию accepted — а не по 100 % реестра.
Z1 в реестре стоит на 5 %, но принята; Z2 в реестре 100 % без приёмки («100 % без проверки»)."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, kvit, otvet  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
import dostavka as dv  # noqa: E402
import scenarii2 as sc  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402


def prinyat(akt, task='Z1'):
    with s.tx(akt) as c:
        sc.prinyat_zadachu(c, s.token(c), task)


def vyd(akt, dom, tmp_path, hhmm, **kw):
    return dv.vydat(akt, 'dir-A', at(hhmm), tmp_path / 'vyp', okna=OKNA, koren=dom, **kw)


def tekst(r):
    return open(r['fayl'], encoding='utf-8').read().replace('\\', '')


def svyazi(akt):
    with s.tx(akt, True) as c:
        return c.execute('SELECT i.report,v.task,v.rev FROM report_items i JOIN verdicts v ON v.id=i.completion ORDER BY i.rowid').fetchall()


def test_z96_prinyata_pri_reestre_ne_100(tmp_path):
    """Реестр 5 %, приёмка есть → в тексте «✅ Z1 · … · принято», не «⏳ Z1»; расхождение — директору, не владельцу; связь с завершением поставлена."""
    akt, dom = aktivnaya(tmp_path)
    prinyat(akt)
    r = vyd(akt, dom, tmp_path, '09:02')
    t = tekst(r)
    assert [x for x in t.splitlines() if x.startswith('✅ Z1 · ')][0].endswith('· принято') and '⏳ Z1 ' not in t, t
    assert any('приёмка и реестр расходятся: Z1 принята' in x and 'в реестре 5 %' in x for x in r['direktoru']), r['direktoru']
    assert 'расход' not in t and 'ревизи' not in t                                         # владельцу — только факт; сверка — директору
    assert svyazi(akt) == [(r['vypusk'], 'Z1', 1)]
    plan = open(r['fayl_plan'], encoding='utf-8').read().replace('\\', '')
    assert '✅ Z1 · покрасить сотню · принято' in plan and '⏳ Z1 ' not in plan, plan
    assert '✅ 1. покрасить сотню — принято' in plan and '⏳ 1.' not in plan, plan                       # и в разделе плана


def test_100_bez_proverki_ne_prinyato(tmp_path):
    """Z2 в реестре 100 %, вердикта нет: не «принято», а «100 % без проверки»; связи с завершением нет."""
    akt, dom = aktivnaya(tmp_path, pokazano='')
    r = vyd(akt, dom, tmp_path, '09:02')
    z2 = [x for x in tekst(r).splitlines() if x.startswith('✅ Z2 · ')]
    assert z2 and z2[0].endswith('· 100 % без проверки'), z2
    assert svyazi(akt) == []


def test_odin_raz_i_do_kvitancii(tmp_path):
    """Выпуск с приёмкой не дошёл (нет квитанции) — приёмка снова в следующем; дошёл — больше нигде; второй выпуск после подтверждения её не повторяет."""
    akt, dom = aktivnaya(tmp_path)
    prinyat(akt)
    r1 = vyd(akt, dom, tmp_path, '09:02')
    assert vyd(akt, dom, tmp_path, '09:17', zapisi=[])['vypusk'] is None                    # прошлый не подтверждён (ответа нет → unknown) — нового нет, приёмка не дублируется
    dv.ne_doshlo(akt, r1['vypusk'], 'проверка')
    r2 = vyd(akt, dom, tmp_path, '09:32')
    assert 'Z1' in sv.gotovye_v_tekste(tekst(r2)) and len(svyazi(akt)) == 2                  # не дошёл — приёмка пошла снова
    kvit(akt, r2['vypusk'], '9101')
    r3 = vyd(akt, dom, tmp_path, '09:47')
    assert 'Z1' not in sv.gotovye_v_tekste(tekst(r3)) and '⏳ Z1 ' not in tekst(r3)           # доставлено — один раз; принятая не «открытая»
    assert [x[1] for x in svyazi(akt) if x[0] == r3['vypusk']] == []


def test_unknown_snachala_sverka_kvitancii(tmp_path):
    """Выпуск unknown: новый не создаётся, пока не сверена квитанция; ответ транспорта есть — подтверждён, приёмка не повторена; ответа нет — выпуска нет."""
    akt, dom = aktivnaya(tmp_path)
    prinyat(akt)
    r1 = vyd(akt, dom, tmp_path, '09:02')
    with s.tx(akt) as c:
        dv.d.lost(c, r1['vypusk'])
    r = vyd(akt, dom, tmp_path, '09:17', zapisi=[])
    assert r['vypusk'] is None and 'не подтверждён' in r['pochemu'] and r['proshlyj']['ishod'] == 'net_dannyh'
    r = vyd(akt, dom, tmp_path, '09:32', zapisi=[otvet(akt, r1['vypusk'], ['9201'])])
    assert r['proshlyj']['stalo'] == 'confirmed' and 'Z1' not in sv.gotovye_v_tekste(tekst(r)) and len(svyazi(akt)) == 1


def test_povtornoe_otkrytie_i_vozvrat_s_novoj_priemkoj(tmp_path):
    """Принята → названа → открыта снова (ревизия 2: прежняя приёмка не действует, строка снова открытая, директору — «открыта снова»)
    → возврат на доработку → новая приёмка ревизии 2 → названа ровно один раз."""
    akt, dom = aktivnaya(tmp_path)
    prinyat(akt)
    kvit(akt, vyd(akt, dom, tmp_path, '09:02')['vypusk'], '9301')
    with s.tx(akt) as c:
        ver = c.execute("SELECT version FROM tasks WHERE id='Z1'").fetchone()[0]
        s.revise(c, 'Z1', ver, 'Z1 ещё раз', 'критерий 2', 'аудит')
    r = vyd(akt, dom, tmp_path, '09:17')
    assert any(x.startswith(('⏳ Z1 ', '❗ Z1 ')) for x in tekst(r).splitlines()) and 'Z1' not in sv.gotovye_v_tekste(tekst(r))
    assert any('Z1: открыта снова (ревизия 1 → 2)' in x for x in r['direktoru']), r['direktoru']
    kvit(akt, r['vypusk'], '9302')
    with s.tx(akt) as c:                                                                      # возврат: review → вердикт return → running → review → pass
        t = s.token(c)
        st, ver, crit = c.execute('SELECT t.state,t.version,r.criteria FROM tasks t JOIN revisions r ON r.task=t.id AND r.rev=t.rev WHERE t.id=?', ('Z1',)).fetchone()
        for nxt in ('running', 'review'):
            s.move(c, 'Z1', ver, nxt)
            ver += 1
        art = 'art-vozvrat'
        c.execute('INSERT INTO artifacts VALUES(?,?,?,NULL,?,?,?)', (art, 'Z1', 2, s.sha(art), 'stend', art))
        c.execute("INSERT INTO verdicts(id,task,rev,artifact,reviewer,criteria,evidence,result) VALUES('v-return','Z1',2,?,?,?,?,'return')",
                  (art, t[2], crit, 'не принято: нужна доработка'))
        s.move(c, 'Z1', ver, 'running')
    prinyat(akt)                                                                              # новая приёмка (ревизия 2)
    r = vyd(akt, dom, tmp_path, '09:32')
    assert [x for x in tekst(r).splitlines() if x.startswith('✅ Z1 · ')][0].endswith('· принято')
    assert [(x[1], x[2]) for x in svyazi(akt)] == [('Z1', 1), ('Z1', 2)]
    kvit(akt, r['vypusk'], '9303')
    assert 'Z1' not in sv.gotovye_v_tekste(tekst(vyd(akt, dom, tmp_path, '09:47')))


def test_staraya_priemka_pri_pravke_istorii_ne_rassylaetsya(tmp_path):
    """Приёмка с событием старше срока и без связи с выпуском — в выпуск не берётся, директору — строка; вердикт без события accepted — тоже."""
    akt, dom = aktivnaya(tmp_path)
    prinyat(akt)
    # история append-only: «старая» приёмка — вызовом на дату после срока
    from datetime import timedelta
    pozdno = at('09:02') + timedelta(hours=sv.SROK_ZAVERSHENIJ_CH + 24 * 366)
    with s.tx(akt, True) as c:
        pr = sv.priyomki(c, pozdno)
    assert pr['starye'] == ['Z1'] and pr['k_vypusku'] == {}
    assert any('Z1: приёмка старше 7 сут' in x for x in sv.rashozhdeniya_priemki([dict(id='Z1', pr=5)], pr))
    with s.tx(akt, True) as c:
        pr = sv.priyomki(c, at('09:02'))
    assert list(pr['k_vypusku']) == ['Z1'] and pr['starye'] == []


def test_priemka_bez_sobytiya_accepted(tmp_path):
    """Состояние accepted и вердикт есть, а события accepted в истории нет (история правилась) — не «принято»: в выпуск не идёт, директору — строка."""
    akt, dom = aktivnaya(tmp_path)
    with s.tx(akt) as c:
        t = s.token(c)
        st, ver, crit = c.execute('SELECT t.state,t.version,r.criteria FROM tasks t JOIN revisions r ON r.task=t.id AND r.rev=t.rev WHERE t.id=?', ('Z1',)).fetchone()
        for nxt in ('ready', 'running', 'review'):
            s.move(c, 'Z1', ver, nxt)
            ver += 1
        c.execute('INSERT INTO artifacts VALUES(?,?,?,NULL,?,?,?)', ('a-b', 'Z1', 1, s.sha('a-b'), 'stend', 'a-b'))
        c.execute("INSERT INTO verdicts(id,task,rev,artifact,reviewer,criteria,evidence,result) VALUES('v-b','Z1',1,'a-b',?,?,?,'pass')", (t[2], crit, 'без события'))
        s.move(c, 'Z1', ver, 'accepted')                                                      # transition есть, accepted с completion — нет
    r = vyd(akt, dom, tmp_path, '09:02')
    assert svyazi(akt) == [] and '✅ Z1 ' not in tekst(r)
    assert any('Z1: вердикт «принято» есть, события accepted нет' in x for x in r['direktoru']), r['direktoru']
