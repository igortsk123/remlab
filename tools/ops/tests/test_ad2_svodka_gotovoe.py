"""«Готовое — показать владельцу один раз и убрать» (слово владельца TG 4908; план T-20261223-svodka-gotovoe/plan.md, ❓1–3 да; pokazano.py, пункт svodka_gotovoe).
Показано — ТОЛЬКО по квитанции доставки; закрытое направление в «Детально» не рисуется; «Готово:» из блока направления убрано; возврат — «↩» один раз;
/plan всегда полный; тень (ten) — текст владельцу прежний, что изменилось бы — в журнал директору."""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, kvit  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
import dostavka as dv  # noqa: E402
import pokazano as pk  # noqa: E402
import store as s  # noqa: E402
from test_ad2_z110_priemka import prinyat, tekst, vyd  # noqa: E402
from test_ad2_z110_svodka import plan_tekst, polozhit  # noqa: E402


def rezhim(tmp_path, monkeypatch, r='vkl'):
    f = tmp_path / 'rezhimy.json'
    f.write_text(json.dumps({'svodka_gotovoe': r}), encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(f))
    monkeypatch.setenv('AD2_SVODKA_GOTOVOE_TEN', str(tmp_path / 'teni.jsonl'))


def nachalo(tmp_path, monkeypatch, r='vkl'):
    akt, dom = aktivnaya(tmp_path)
    polozhit(tmp_path, monkeypatch)                      # Z1+Z2 — «Покраска», Z4 — «Диапазоны»
    rezhim(tmp_path, monkeypatch, r)
    return akt, dom


def meta(akt, rid):
    with s.tx(akt, True) as c:
        return json.loads(c.execute('SELECT snapshot FROM reports WHERE id=?', (rid,)).fetchone()[0])[2]


def detalno(r):
    return tekst(r).split('Детально:')[1]


def nulevykh(akt):
    with s.tx(akt, True) as c:
        return c.execute('SELECT count(*) FROM history WHERE kind=?', (pk.NULEVAYA,)).fetchone()[0]


def otkryt_snova(akt, task):
    """Открыта снова (ревизия 2) → возврат на доработку → новая приёмка."""
    with s.tx(akt) as c:
        ver = c.execute('SELECT version FROM tasks WHERE id=?', (task,)).fetchone()[0]
        s.revise(c, task, ver, f'{task} ещё раз', 'критерий 2', 'аудит')


def vernut_prinyat_zanovo(akt, task):
    with s.tx(akt) as c:
        t = s.token(c)
        st, ver, crit = c.execute('SELECT t.state,t.version,r.criteria FROM tasks t JOIN revisions r ON r.task=t.id AND r.rev=t.rev WHERE t.id=?', (task,)).fetchone()
        for nxt in ('running', 'review'):
            s.move(c, task, ver, nxt)
            ver += 1
        art = f'art-vozvrat-{task}'
        c.execute('INSERT INTO artifacts VALUES(?,?,?,NULL,?,?,?)', (art, task, 2, s.sha(art), 'stend', art))
        c.execute("INSERT INTO verdicts(id,task,rev,artifact,reviewer,criteria,evidence,result) VALUES(?,?,2,?,?,?,?,'return')",
                  (f'v-return-{task}', task, art, t[2], crit, 'не принято: нужна доработка'))
        s.move(c, task, ver, 'running')
    prinyat(akt, task)


# ── тень ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_ten_tekst_vladeltsu_prezhnij_a_izmenenie_v_zhurnal(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch, 'ten')
    prinyat(akt, 'Z4')                                                       # направление «Диапазоны» целиком принято
    r = vyd(akt, dom, tmp_path, '09:02')
    t = tekst(r)
    assert '2. Диапазоны | 100%' in t and 'Все этапы направления приняты' in t and 'Закрыто направлений' not in t       # владельцу — как раньше
    assert pk.NULEVAYA not in json.dumps(meta(akt, r['vypusk'])) and meta(akt, r['vypusk'])['pokazano'] == []             # в тени «показано» не записывается
    strok = [json.loads(x) for x in (tmp_path / 'teni.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(strok) == 1 and strok[0]['vypusk'] == r['vypusk'] and strok[0]['stalo'] < strok[0]['bylo'] + 3
    assert any('Все этапы направления приняты' in x for x in strok[0]['skryto']) and any(x.startswith('2. Диапазоны | 100%') for x in strok[0]['skryto'])                        # что убралось бы
    assert any('тень «готовое один раз»' in x for x in r['direktoru']), r['direktoru']
    assert nulevykh(akt) == 0


def test_bez_punkta_v_rezhimah_po_umolchaniyu_ten(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path)
    polozhit(tmp_path, monkeypatch)
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'net-takogo.json'))
    monkeypatch.setenv('AD2_SVODKA_GOTOVOE_TEN', str(tmp_path / 'teni.jsonl'))
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:02')
    assert 'Все этапы направления приняты' in tekst(r) and nulevykh(akt) == 0


# ── включено ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_vkl_nulevaya_tochka_zakrytoe_ne_risuetsya_gotovo_ne_povtoryaetsya(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch)
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:02')
    t, det = tekst(r), detalno(r)
    assert 'Закрыто направлений: 1 из 2 — в /plan' in t
    assert '2. Диапазоны' not in det and 'Все этапы направления приняты' not in t and '✅ Направление' not in t       # нулевая точка: закрытое к включению — уже показано
    assert '1. Покраска' in det and 'Готово:' not in t and 'Принятых этапов пока нет' not in t
    assert nulevykh(akt) == 1
    kvit(akt, r['vypusk'], '9501')
    r2 = vyd(akt, dom, tmp_path, '09:17')
    assert nulevykh(akt) == 1 and 'Закрыто направлений: 1 из 2' in tekst(r2) and '✅ Направление' not in tekst(r2)       # нулевая точка — один раз


def test_novoe_gotovoe_odin_raz_po_kvitancii(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch)
    kvit(akt, vyd(akt, dom, tmp_path, '09:02')['vypusk'], '9501')                            # ничего не принято; нулевая точка пуста
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:17')
    assert '✅ Направление «Диапазоны» закрыто — принято этапов: 1' in tekst(r) and '2. Диапазоны' not in detalno(r)
    assert 'Закрыто направлений: 1 из 2' in tekst(r)
    assert any(k.startswith('napr|d2|') for k in meta(akt, r['vypusk'])['pokazano'])
    kvit(akt, r['vypusk'], '9502')
    r2 = vyd(akt, dom, tmp_path, '09:32')
    assert '✅ Направление' not in tekst(r2) and '2. Диапазоны' not in detalno(r2) and 'Закрыто направлений: 1 из 2' in tekst(r2)       # один раз — и убрано
    assert meta(akt, r2['vypusk'])['pokazano'] == []


def test_bez_kvitancii_ne_schitaetsya_pokazannym(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch)
    kvit(akt, vyd(akt, dom, tmp_path, '09:02')['vypusk'], '9501')
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:17')
    assert '✅ Направление «Диапазоны» закрыто' in tekst(r)
    assert vyd(akt, dom, tmp_path, '09:32', zapisi=[])['vypusk'] is None                     # ответа транспорта нет → unknown, нового выпуска нет
    dv.ne_doshlo(akt, r['vypusk'], 'проверка: не дошёл')                                   # квитанции нет — владелец текста не видел
    r2 = vyd(akt, dom, tmp_path, '09:47')
    assert '✅ Направление «Диапазоны» закрыто' in tekst(r2), tekst(r2)                      # снова
    kvit(akt, r2['vypusk'], '9503')
    assert '✅ Направление' not in tekst(vyd(akt, dom, tmp_path, '10:02'))


def test_nazvannoe_zadachej_ne_dubliruetsya_no_schitaetsya_pokazannym(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch)
    kvit(akt, vyd(akt, dom, tmp_path, '09:02')['vypusk'], '9501')
    prinyat(akt, 'Z1')                                                                      # d1 ещё не закрыто (нужен и Z2)
    r = vyd(akt, dom, tmp_path, '09:17')
    t = tekst(r)
    assert any(x.startswith('✅ Z1 · ') for x in t.splitlines()) and '✅ Сделано' not in t and 'Готово:' not in t     # строка задачи уже есть — вторую не пишем
    assert any(k.startswith('etap|Z1|') for k in meta(akt, r['vypusk'])['pokazano'])
    assert '1. Покраска |' in detalno(r) and 'Ждёт приёмки: вторая сотня' in detalno(r)


def test_vozvrat_odin_raz_i_novaya_priemka_snova_odin_raz(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch)
    prinyat(akt, 'Z4')
    kvit(akt, vyd(akt, dom, tmp_path, '09:02')['vypusk'], '9501')                            # нулевая точка: «Диапазоны» закрыто и показано
    otkryt_snova(akt, 'Z4')                                                              # открыта снова
    r = vyd(akt, dom, tmp_path, '09:17')
    assert '↩ Снова открыта: Z4 — диапазон без журнала (Диапазоны)' in tekst(r)
    assert '2. Диапазоны' in detalno(r) and 'Закрыто направлений' not in tekst(r)             # направление снова в «Детально» само
    assert 'd2' in meta(akt, r['vypusk'])['pokazano_otkryto'] and 'Z4' in meta(akt, r['vypusk'])['pokazano_otkryto']
    kvit(akt, r['vypusk'], '9502')
    r2 = vyd(akt, dom, tmp_path, '09:32')
    assert '↩' not in tekst(r2) and '2. Диапазоны' in detalno(r2)                             # возврат — один раз
    kvit(akt, r2['vypusk'], '9503')
    vernut_prinyat_zanovo(akt, 'Z4')
    r3 = vyd(akt, dom, tmp_path, '09:47')
    assert '✅ Направление «Диапазоны» закрыто' in tekst(r3) and '2. Диапазоны' not in detalno(r3)   # новая приёмка — снова один раз
    kvit(akt, r3['vypusk'], '9504')
    r4 = vyd(akt, dom, tmp_path, '10:02')
    assert '✅ Направление' not in tekst(r4) and '2. Диапазоны' not in detalno(r4)


def test_nomera_ostavshihsya_napravlenij_ne_sdvigayutsya(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch)
    prinyat(akt, 'Z1')
    prinyat(akt, 'Z2')                                                                      # закрыто первое направление, второе открыто
    r = vyd(akt, dom, tmp_path, '09:02')
    assert '2. Диапазоны |' in detalno(r) and '1. Покраска' not in detalno(r) and 'Закрыто направлений: 1 из 2' in tekst(r)


def test_novaya_priemka_bez_promezhutochnogo_vypuska_pokazyvaetsya_snova(tmp_path, monkeypatch):
    """Принята и показана → открыта и принята заново ДО следующего выпуска (выпуск «открыта» не видел): ключ с вердиктом новый — готовое выходит снова."""
    akt, dom = nachalo(tmp_path, monkeypatch)
    kvit(akt, vyd(akt, dom, tmp_path, '09:02')['vypusk'], '9501')
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:17')
    assert '✅ Направление «Диапазоны» закрыто' in tekst(r)
    kvit(akt, r['vypusk'], '9502')
    otkryt_snova(akt, 'Z4')
    vernut_prinyat_zanovo(akt, 'Z4')
    r2 = vyd(akt, dom, tmp_path, '09:32')
    assert '✅ Направление «Диапазоны» закрыто' in tekst(r2) and '↩' not in tekst(r2), tekst(r2)


def test_plan_vsegda_polnyj(tmp_path, monkeypatch):
    akt, dom = nachalo(tmp_path, monkeypatch)
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:02')
    kvit(akt, r['vypusk'], '9501')
    p = plan_tekst(vyd(akt, dom, tmp_path, '09:17'))
    assert '2. Диапазоны | 100%' in p and 'принят — Z4' in p and 'Закрыто направлений' not in p and 'Все этапы направления приняты' in p


def test_ne_dlya_plana_i_bez_sostava(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path)
    monkeypatch.setenv('AD2_SOSTAV', str(tmp_path / 'net-sostava.json'))                       # состава нет — «готовность не рассчитана», правило не действует
    rezhim(tmp_path, monkeypatch)
    prinyat(akt, 'Z4')
    r = vyd(akt, dom, tmp_path, '09:02')
    assert 'Закрыто направлений' not in tekst(r) and meta(akt, r['vypusk'])['pokazano'] == []
    assert nulevykh(akt) == 0


# ── чистые функции pokazano.py ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def g_(*napr):
    """napr: (id, название, [(Zn, что, принят)], vne)."""
    return dict(napravleniya=[dict(id=i, nazvanie=nz, pct=0, vne=list(vne), etapy=[dict(z=z, chto=ch, ves=1, prinyat=p) for z, ch, p in et]) for i, nz, et, vne in napr])


PRIN = {f'Z{n}': dict(verdikt=f'v{n}', rev=1) for n in range(1, 20)}


def test_klyuch_etapa_priemka_i_reestr():
    assert pk.klyuch_etapa('Z5', {'Z5': dict(verdikt='v|5')}) == 'etap|Z5|v_5'
    assert pk.klyuch_etapa('Z5', {'Z5': {'po': 'reestr'}}) == 'etap|Z5|reestr100'
    assert pk.klyuch_etapa('Z5', {'Z5': dict(verdikt='v7')}) != pk.klyuch_etapa('Z5', {'Z5': dict(verdikt='v8')})              # новая приёмка — новый ключ


def test_reshit_bolshe_treh_ostalnye_odnoj_strokoj_i_vse_zapisany():
    g = g_(('d1', 'Большое', [(f'Z{n}', f'этап {n}', True) for n in range(1, 6)] + [('Z9', 'открыт', False)], ()))
    r = pk.reshit(g, PRIN, set())
    assert len(r['sdelano']) == 4 and r['sdelano'][3] == '✅ ещё сделано: Z4, Z5'
    assert sorted(r['vyvedeny']) == sorted(f'etap|Z{n}|v{n}' for n in range(1, 6))                                              # ни один не потерян в «ещё»
    assert r['zakryto'] == 0 and r['skryt'] == set()


def test_reshit_nazvannye_zadachej_ne_pishutsya_no_vyvedeny():
    g = g_(('d1', 'Большое', [('Z1', 'раз', True), ('Z2', 'два', True), ('Z3', 'три', False)], ()))
    r = pk.reshit(g, PRIN, set(), {'Z1'})
    assert r['sdelano'] == ['✅ Сделано: Большое — два'] and 'etap|Z1|v1' in r['vyvedeny']


def test_reshit_pokazannyj_etap_otkrytogo_napravleniya_ne_povtoryaetsya():
    g = g_(('d1', 'Большое', [('Z1', 'раз', True), ('Z2', 'два', False)], ()))
    r1 = pk.reshit(g, PRIN, set())
    assert r1['sdelano'] == ['✅ Сделано: Большое — раз'] and r1['vyvedeny'] == ['etap|Z1|v1']
    r2 = pk.reshit(g, PRIN, set(r1['vyvedeny']))
    assert r2['sdelano'] == [] and r2['vyvedeny'] == []


def test_reshit_zakrytoe_s_hvostom_vne_sostava_ne_zakryto():
    g = g_(('d1', 'С хвостом', [('Z1', 'раз', True)], ('Z70',)))
    r = pk.reshit(g, PRIN, set())
    assert r['zakryto'] == 0 and r['skryt'] == set() and 'd1' in r['otkryto']


def test_reshit_pokazannoe_ne_povtoryaetsya_a_vozvrat_zamechen():
    g1 = g_(('d1', 'Раз', [('Z1', 'раз', True)], ()))
    r1 = pk.reshit(g1, PRIN, set())
    assert r1['zakryto'] == 1 and '✅ Направление «Раз» закрыто' in r1['sdelano'][0]
    r2 = pk.reshit(g1, PRIN, set(r1['vyvedeny']))
    assert r2['sdelano'] == [] and r2['vyvedeny'] == [] and r2['skryt'] == {'d1'}
    g3 = g_(('d1', 'Раз', [('Z1', 'раз', False)], ()))
    r3 = pk.reshit(g3, PRIN, set(r1['vyvedeny']))
    assert r3['vozvrat'] == ['↩ Снова открыта: Z1 — раз (Раз)'] and r3['skryt'] == set() and {'Z1', 'd1'} <= set(r3['otkryto'])


# ── проигрывание истории (по квитанции) ─────────────────────────────────────────────────────────────────────────────────────────────────

def baza():
    c = sqlite3.connect(':memory:')
    c.executescript("""CREATE TABLE history(seq INTEGER PRIMARY KEY, kind TEXT, subject TEXT, details TEXT);
                       CREATE TABLE reports(id TEXT PRIMARY KEY, snapshot TEXT, recipient TEXT);
                       CREATE TABLE deliveries(report TEXT, state TEXT);""")
    return c


def vypusk(c, rid, state, pokazano=(), otkryto=(), poluchatel='tg/1'):
    c.execute('INSERT INTO reports VALUES(?,?,?)', (rid, json.dumps(['t', 1, dict(pokazano=list(pokazano), pokazano_otkryto=list(otkryto))]), poluchatel))
    c.execute('INSERT INTO deliveries VALUES(?,?)', (rid, state))
    c.execute('INSERT INTO history(kind,subject,details) VALUES(?,?,?)', ('frozen', rid, '{}'))


@pytest.mark.parametrize('state,pokazano_li', [('confirmed', True), ('queued', False), ('inflight', False), ('unknown', False), ('failed', False), ('withdrawn', False)])
def test_istoriya_tolko_po_podtverzhdennoj_dostavke(state, pokazano_li):
    c = baza()
    vypusk(c, 'r1', state, ['etap|Z1|v1'])
    assert (('etap|Z1|v1' in pk.istoriya(c, 'tg/1')[0])) is pokazano_li


def test_istoriya_vypusk_gde_zadacha_otkryta_snimaet_pokazannoe_i_poluchatel_svoj():
    c = baza()
    vypusk(c, 'r1', 'confirmed', ['etap|Z1|v1', 'napr|d1|abc', 'etap|Z2|v2'])
    vypusk(c, 'r2', 'confirmed', [], ['Z1', 'd1'])
    vypusk(c, 'r3', 'confirmed', ['etap|Z9|v9'], [], poluchatel='tg/2')
    uzhe, est = pk.istoriya(c, 'tg/1')
    assert uzhe == {'etap|Z2|v2'} and est is False
    vypusk(c, 'r4', 'queued', ['etap|Z1|v1new'])
    assert pk.istoriya(c, 'tg/1')[0] == {'etap|Z2|v2'}


def test_istoriya_nulevaya_tochka_porjadok_po_seq():
    c = baza()
    c.execute('INSERT INTO history(kind,subject,details) VALUES(?,?,?)', (pk.NULEVAYA, 'svodka_gotovoe', json.dumps(dict(poluchatel='tg/1', klyuchi=['etap|Z1|v1', 'etap|Z4|v4']))))
    vypusk(c, 'r1', 'confirmed', [], ['Z4'])                                                   # позже нулевой точки: Z4 открыта — прежнее «показано» снято
    uzhe, est = pk.istoriya(c, 'tg/1')
    assert uzhe == {'etap|Z1|v1'} and est is True
    assert pk.istoriya(c, 'tg/2') == (set(), False)
