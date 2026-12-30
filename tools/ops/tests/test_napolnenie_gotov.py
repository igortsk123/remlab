"""Z180-f3-napolnenie (c7): отметка «готов» ведущего в плане → очередь рабочих КОДОМ; контроль 10/20 мин; «план исчерпан» без тревоги.
Только временные файлы: база очереди — tmp (OCHERED_DB), планы/ХОД/состояние — tmp; живую очередь и ~/remlab-logs тесты не трогают, ssh нет."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import napolnit_ochered as N  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

ШАПКА = '| № | Шаг | Проверка | Оценка | Готов | Результат | Зависит | Файлы |\n|---|---|---|---|---|---|---|---|\n'


@pytest.fixture(autouse=True)
def vremennoe(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    (tmp_path / 'logs' / 'T-9-z900').mkdir(parents=True)
    (tmp_path / 'bank').mkdir()
    monkeypatch.setattr(N, 'LOGS', str(tmp_path / 'logs'))
    monkeypatch.setattr(N, 'BANK', str(tmp_path / 'bank'))
    monkeypatch.setattr(N, 'PROEKT', str(tmp_path / 'proekt'))
    monkeypatch.setattr(N, 'HOD', str(tmp_path / 'hod.txt'))
    monkeypatch.setattr(N, 'STATE', str(tmp_path / 'sost' / 'napolnenie.json'))
    monkeypatch.setattr(N, 'PLANY_TSV', str(tmp_path / 'logs' / 'napolnenie-plany.tsv'))
    monkeypatch.setattr(N, 'PLANY', ())
    monkeypatch.setattr(N, 'chitat_reestr', lambda puti=None: [])
    monkeypatch.setattr(N, 'kand_dorogi', lambda spec=None: ([], []))
    monkeypatch.setattr(N, 'kand_plan_zadach', lambda put=None: [])
    monkeypatch.setattr(N, 'chitat_paneli', lambda teper=None, ssh_run=None: (set(), ''))
    (tmp_path / 'hod.txt').write_text('', encoding='utf-8')
    return tmp_path


def plan(tmp, tabl, shapka='# план\nstatus: active\n\n', z0='Z900', napr='3', imya='plan.md'):
    p = tmp / 'logs' / 'T-9-z900' / imya
    p.write_text(shapka + '## Шаги\n\n' + ШАПКА + tabl, encoding='utf-8')
    (tmp / 'logs' / 'napolnenie-plany.tsv').write_text(f'{z0}\tT-9-z900/{imya}\t{napr}\n', encoding='utf-8')
    return p


ПОЛНАЯ = '| {n} | Шаг {n} | проверка {n} | 1 ч | {g} | результат {n} | {d} | tools/x{n}.py |\n'


def стр(n, g='готов', d='—'):
    return ПОЛНАЯ.format(n=n, g=g, d=d)


def zs(pol):
    return [k['z'] for k in pol]


def prich(ots):
    return {z: pr for z, _i, pr in ots}


def отбор(tmp, **kw):
    kand, nr, _ = N.vse_kandidaty(stat={})
    return N.otobrat(kand, zhivye=kw.pop('zhivye', frozenset()), napr_reestr=nr, **kw)


# ───────── отметка и обязательные поля ─────────
def test_gotov_klad_pomechennye_nepomechennye_ne_beret(vremennoe):
    plan(vremennoe, стр(1) + стр(2, g='') + стр(3))
    pol, ots = отбор(vremennoe)
    assert zs(pol) == ['Z900-s1', 'Z900-s3'] and not prich(ots)           # шаг 2 без отметки в плане со столбцом «Готов» — вообще не кандидат


def test_net_polya_ne_klademj_i_nazyvaem_chego_net(vremennoe):
    plan(vremennoe, '| 1 | Шаг 1 | проверка | 1 ч | готов |  | — | tools/x.py |\n| 2 | Шаг 2 |  | 1 ч | готов | рез | — | — |\n| 3 | Шаг 3 | пров | 1 ч | готов | рез |  | f.py |\n')
    pol, ots = отбор(vremennoe)
    assert pol == []
    p = prich(ots)
    assert p['Z900-s1'] == N.PREF_NE_GOTOV + 'результат'
    assert p['Z900-s2'] == N.PREF_NE_GOTOV + 'критерий приёмки, область правок (файлы)'
    assert p['Z900-s3'] == N.PREF_NE_GOTOV + 'зависимости'                 # пустая ячейка ≠ «нет зависимостей» («—» — это нет)
    kand, nr, _ = N.vse_kandidaty()
    assert N.ne_gotovy(kand, nr) == [('Z900-s1', 3, 'результат'), ('Z900-s2', 3, 'критерий приёмки, область правок (файлы)'), ('Z900-s3', 3, 'зависимости')]


def test_plan_draft_bez_pometki_ne_kladem(vremennoe):
    plan(vremennoe, стр(1), shapka='# план\nstatus: draft\n\n')
    pol, ots = отбор(vremennoe)
    assert pol == [] and 'не утверждён' in prich(ots)['Z900-s1']


def test_plan_draft_s_pometkoj_direktora_i_plan_bez_statusa(vremennoe):
    plan(vremennoe, стр(1), shapka='# план (принят директором 30.12)\nstatus: draft\n\n')
    assert zs(отбор(vremennoe)[0]) == ['Z900-s1']
    plan(vremennoe, стр(1), shapka='# план без шапки\n\n')                    # ни статуса, ни пометки директора — не утверждён
    assert отбор(vremennoe)[0] == []


@pytest.mark.parametrize('yach', ['не готов', 'ещё не готов', 'еще не готов', 'нет', 'готовность 50', 'готовится', 'почти готов', 'будет готов', 'пока не готов п2', ''])
def test_otricanie_i_pohozhie_slova_ne_otmetka(vremennoe, yach):
    plan(vremennoe, стр(1, g=yach))
    pol, ots = отбор(vremennoe)
    assert pol == [] and not prich(ots)                                        # не помечен вовсе (в плане со столбцом «Готов» такие шаги не берутся) — и в «не готов» не попадает
    kand, nr, _ = N.vse_kandidaty(stat=(stat := {}))
    assert stat['Z900']['nepomecheno'] == 1 and stat['Z900']['pomecheno'] == 0 and N.ne_gotovy(kand, nr) == []


@pytest.mark.parametrize('yach', ['готов', 'Готов', '✓', 'да', 'готов п3', ' готов. '])
def test_yavnaya_otmetka_prinimaetsya(vremennoe, yach):
    plan(vremennoe, стр(1, g=yach))
    assert zs(отбор(vremennoe)[0]) == ['Z900-s1']


def test_ne_gotov_k_rabote_v_stroke_ne_otmetka(vremennoe):
    p = vremennoe / 'logs' / 'T-9-z900' / 'plan.md'
    p.write_text('# план\nstatus: active\n\n| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n'
                 '| 1 | Шаг один ещё не готов к работе, результат: x; зависимости: нет; файлы: a.py | критерий: тест | 1 ч |\n'
                 '| 2 | Шаг два (не готов к работе) результат: x; зависимости: нет; файлы: b.py | критерий: тест | 1 ч |\n'
                 '| 3 | Шаг три готов к работе, результат: x; зависимости: нет; файлы: c.py | критерий: тест | 1 ч |\n', encoding='utf-8')
    (vremennoe / 'logs' / 'napolnenie-plany.tsv').write_text('Z900\tT-9-z900/plan.md\t3\n', encoding='utf-8')
    pol, ots = отбор(vremennoe)
    assert [k['z'] for k in pol if k.get('gotov')] == ['Z900-s3']             # s1 и s2 — отрицание — идут прежним путём (план утверждён статусом, не пометкой директора → ворота)
    assert all(not k.get('gotov') for k in N.vse_kandidaty()[0] if k['z'] in ('Z900-s1', 'Z900-s2'))


@pytest.mark.parametrize('zav', ['нет зависимостей', 'без зависимостей', 'Нет', 'нет, сразу'])
def test_slovami_net_zavisimostej(vremennoe, zav):
    plan(vremennoe, '| 1 | Шаг 1 | пров | 1 ч | готов | рез | ' + zav + ' | f.py |\n')
    pol, ots = отбор(vremennoe)
    assert zs(pol) == ['Z900-s1']


def test_zavisimost_ot_z_zakrytoj_v_reestre_ne_zhdet_vechno(vremennoe, monkeypatch):
    plan(vremennoe, стр(1, d='Z777'))
    monkeypatch.setattr(N, 'chitat_reestr', lambda puti=None: [['Z777', 'раздел', 'суть', '100', 'принято', '', 'x', '', '3']])
    assert N.main(['--zapisat']) == 0
    assert [r['z'] for r in Q.spisok(Q.otkryt())] == ['Z900-s1']
    monkeypatch.setattr(N, 'chitat_reestr', lambda puti=None: [['Z777', 'раздел', 'суть', '40', 'в работе', '', 'x', '', '3']])
    assert N.main(['--zapisat']) == 0 and len(Q.spisok(Q.otkryt())) == 1       # открытая в реестре — не снимает ожидание (пункт уже в очереди с прошлого раза, второй нет)


def test_zavisimost_ot_otkrytoj_z_reestra_zhdet(vremennoe, monkeypatch):
    plan(vremennoe, стр(1, d='Z777'))
    monkeypatch.setattr(N, 'chitat_reestr', lambda puti=None: [['Z777', 'раздел', 'суть', '40', 'в работе', '', 'x', '', '3']])
    assert N.main(['--zapisat']) == 0
    assert Q.spisok(Q.otkryt()) == []


def test_prioritet_p_i_umolchanie(vremennoe):
    plan(vremennoe, стр(1, g='готов п2') + стр(2) + стр(3, g='готов П9'))
    pol, _ = отбор(vremennoe)
    assert {k['z']: k['prior'] for k in pol} == {'Z900-s1': 2, 'Z900-s2': 4, 'Z900-s3': 9}


def test_zavisimost_zhdet_do_prinyatoj(vremennoe):
    plan(vremennoe, стр(1) + стр(2, d='s1') + стр(3, d='s1, Z777-s5'))
    pol, ots = отбор(vremennoe)
    assert zs(pol) == ['Z900-s1'] and 'Z900-s1' in prich(ots)['Z900-s2'] and 'Z777-s5' in prich(ots)['Z900-s3']
    pol, ots = отбор(vremennoe, prinyatye=frozenset({'Z900-s1'}), zhivye=frozenset({'Z900-s1'}))
    assert zs(pol) == ['Z900-s2'] and 'Z777-s5' in prich(ots)['Z900-s3']     # s1 принят, s3 всё ещё ждёт чужую Z777-s5
    pol, _ = отбор(vremennoe, prinyatye=frozenset({'Z900-s1', 'Z777-s5'}), zhivye=frozenset({'Z900-s1'}))
    assert zs(pol) == ['Z900-s2', 'Z900-s3']


def test_gotov_k_rabote_v_stroke_plana_bez_stolbca(vremennoe):
    p = vremennoe / 'logs' / 'T-9-z900' / 'plan.md'
    p.write_text('# план\nstatus: active\n\n| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n'
                 '| 1 | Шаг один: результат: файл; зависимости: нет; файлы: tools/a.py — готов к работе | критерий: тест зелёный | 1 ч |\n'
                 '| 2 | Шаг два — готов к работе | тест | 1 ч |\n', encoding='utf-8')
    (vremennoe / 'logs' / 'napolnenie-plany.tsv').write_text('Z900\tT-9-z900/plan.md\t3\n', encoding='utf-8')
    pol, ots = отбор(vremennoe)
    assert zs(pol) == ['Z900-s1']
    assert prich(ots)['Z900-s2'] == N.PREF_NE_GOTOV + 'результат, зависимости, область правок (файлы)'


def test_staryj_put_plan_bez_otmetok_ne_izmenilsya(vremennoe):
    p = vremennoe / 'logs' / 'T-9-z900' / 'plan.md'
    p.write_text('# план (принят директором)\n\n| № | Шаг | Проверка | Оценка |\n|---|---|---|---|\n| 0 | Разведка | цифры | 1 ч |\n| 1 | Работа | зелёное | 1 ч |\n', encoding='utf-8')
    (vremennoe / 'logs' / 'napolnenie-plany.tsv').write_text('Z900\tT-9-z900/plan.md\t3\n', encoding='utf-8')
    assert zs(отбор(vremennoe)[0]) == ['Z900-s0', 'Z900-s1']


def test_bityj_plan_i_bityj_tsv_bez_padeniya(vremennoe):
    (vremennoe / 'logs' / 'T-9-z900' / 'plan.md').write_bytes('| № | Шаг |\n|---|\n| 1 |\n| x | y | z\n\x00\x01 мусор'.encode('utf-8'))
    (vremennoe / 'logs' / 'napolnenie-plany.tsv').write_text('мусор без табов\nZ900\tT-9-z900/plan.md\tне число\n\tпусто\nZ901\tнет/файла.md\t3\n', encoding='utf-8')
    kand, nr, _ = N.vse_kandidaty(stat={})
    pol, ots = N.otobrat(kand, zhivye=frozenset(), napr_reestr=nr)
    assert pol == []
    assert N.plany()[0][0] == 'Z900' and any(r[0] == 'Z901' for r in N.plany())


def test_sem_napravlenij(vremennoe):
    tabl = ''.join(стр(n) for n in range(1, 8))
    for n in range(1, 8):                                                    # у каждого направления свой план
        z0 = f'Z90{n}'
        (vremennoe / 'logs' / 'T-9-z900' / f'p{n}.md').write_text('# п\nstatus: active\n\n' + ШАПКА + tabl[:0] + стр(n), encoding='utf-8')
    (vremennoe / 'logs' / 'napolnenie-plany.tsv').write_text(''.join(f'Z90{n}\tT-9-z900/p{n}.md\t{n}\n' for n in range(1, 8)), encoding='utf-8')
    pol, _ = отбор(vremennoe)
    assert sorted(int(k['napr']) for k in pol) == [1, 2, 3, 4, 5, 6, 7] and len(pol) == 7


# ───────── обход: ровно по разу, повтор — ничего нового ─────────
def zapusk(vremennoe, *a):
    return N.main(['--zapisat', *a])


def test_odin_obhod_vse_gotovye_rovno_raz_vtoroj_nichego(vremennoe, capsys):
    plan(vremennoe, стр(1) + стр(2, g='') + стр(3, d='s1') + стр(4, g='готов п1'))
    assert zapusk(vremennoe) == 0
    assert sorted(r['z'] for r in Q.spisok(Q.otkryt())) == ['Z900-s1', 'Z900-s4']       # s3 ждёт s1, s2 без отметки
    capsys.readouterr()
    assert zapusk(vremennoe) == 0
    assert len(Q.spisok(Q.otkryt())) == 2 and 'ЗАПИСАНО: 0' in capsys.readouterr().out    # повторный обход — без дублей и без новых


def test_posle_prinyatiya_zavisimosti_poyavlyaetsya_sleduyushchij(vremennoe):
    plan(vremennoe, стр(1) + стр(2, d='s1'))
    zapusk(vremennoe)
    c = Q.otkryt()
    assert [r['z'] for r in Q.spisok(c)] == ['Z900-s1']
    Q.vzyat(c, 'c7', 3)
    Q.sdat(c, 'Z900-s1', 'c7', 'сделано')
    Q.prinyat(c, 'Z900-s1', 'a16')
    zapusk(vremennoe)
    assert sorted(r['z'] for r in Q.spisok(Q.otkryt())) == ['Z900-s1', 'Z900-s2']


def test_snyataya_ne_klademj_povtorno(vremennoe):
    plan(vremennoe, стр(1))
    zapusk(vremennoe)
    c = Q.otkryt()
    Q.snyat(c, 'Z900-s1', 'a16', 'не нужно')
    zapusk(vremennoe)
    assert Q.spisok(Q.otkryt()) == []


# ───────── контроль ─────────
M = 60


def test_kontrol_10_ved_20_dir_i_sbros(vremennoe):
    s = {}
    nl, vo = {3: ['Z900-s1']}, {n: 0 for n in range(1, 8)}
    assert N.kontrol(s, 1000, nl, vo) == []                                    # замер начат — тишина
    assert N.kontrol(s, 1000 + 9 * M, nl, vo) == []
    d = N.kontrol(s, 1000 + 10 * M, nl, vo)
    assert [x['kuda'] for x in d] == ['vedushchij'] and d[0]['napr'] == 3
    assert N.kontrol(s, 1000 + 15 * M, nl, vo) == []                           # не чаще раза в 30 мин
    d = N.kontrol(s, 1000 + 20 * M, nl, vo)
    assert [x['kuda'] for x in d] == ['direktor'] and '20 мин' in d[0]['tekst']
    vo[3] = 2                                                                  # очередь пополнилась — счёт сброшен
    assert N.kontrol(s, 1000 + 21 * M, nl, vo) == [] and 'pusto:3' not in s
    vo[3] = 0
    assert N.kontrol(s, 1000 + 22 * M, nl, vo) == []                           # заново с нуля


def test_kontrol_net_svobodnogo_okna_net_gotovyh_net_trevogi(vremennoe):
    s = {}
    vo = {n: 0 for n in range(1, 8)}
    N.kontrol(s, 1000, {3: ['Z1']}, vo, {3: 0})
    assert N.kontrol(s, 1000 + 25 * M, {3: ['Z1']}, vo, {3: 0}) == []          # свободных окон нет
    assert N.kontrol(s, 1000 + 50 * M, {}, vo, {3: 1}) == []                   # готовых нет — исчерпанный/неготовый план не тревога
    assert 'pusto:3' not in s


def test_kontrol_sem_napravlenij_nezavisimo(vremennoe):
    s = {}
    nl = {n: [f'Z{n}'] for n in range(1, 8)}
    vo = {n: 0 for n in range(1, 8)}
    N.kontrol(s, 1000, nl, vo)
    d = N.kontrol(s, 1000 + 21 * M, nl, vo)
    assert sorted(x['napr'] for x in d if x['kuda'] == 'direktor') == [1, 2, 3, 4, 5, 6, 7]
    vo[5] = 1
    N.kontrol(s, 1000 + 60 * M, nl, vo)
    assert 'pusto:5' not in s and 'pusto:4' in s


def test_kontrol_plan_ischerpan_odna_stroka_v_sutki_bez_trevogi(vremennoe):
    plan(vremennoe, стр(1) + стр(2))
    kand, nr, _ = N.vse_kandidaty(stat=(stat := {}))
    it = N.plany_itogi(stat, kand, frozenset({'Z900-s1', 'Z900-s2'}))
    assert it['Z900']['ischerpan'] is True
    s = {}
    vo = {n: 0 for n in range(1, 8)}
    d = N.kontrol(s, 5000, {}, vo, None, (), it)
    assert [(x['kuda'], x['tekst']) for x in d] == [('info', 'план Z900 исчерпан')]
    assert N.kontrol(s, 5000 + 3600, {}, vo, None, (), it) == []               # в тот же день — ни слова
    assert [x['kuda'] for x in N.kontrol(s, 5000 + 86400 + 1, {}, vo, None, (), it)] == ['info']


def test_plan_ne_ischerpan_esli_est_nepomechennye_ili_nezalozhennye(vremennoe):
    plan(vremennoe, стр(1) + стр(2, g=''))
    kand, nr, _ = N.vse_kandidaty(stat=(stat := {}))
    assert N.plany_itogi(stat, kand, frozenset({'Z900-s1'}))['Z900']['ischerpan'] is False
    plan(vremennoe, стр(1) + стр(2))
    kand, nr, _ = N.vse_kandidaty(stat=(stat := {}))
    assert N.plany_itogi(stat, kand, frozenset({'Z900-s1'}))['Z900']['ischerpan'] is False
    assert N.plany_itogi(stat, kand, None)['Z900']['ischerpan'] is False        # очередь недоступна — не объявляем «исчерпан»


def test_kontrol_ne_gotov_ved_raz_v_sutki_i_nepomecheno(vremennoe):
    s = {}
    vo = {n: 0 for n in range(1, 8)}
    ng = [('Z900-s1', 3, 'результат')]
    d = N.kontrol(s, 100, {}, vo, None, ng)
    assert d[0]['kuda'] == 'vedushchij' and 'Z900-s1: пункт не готов: нет результат' in d[0]['tekst']
    assert N.kontrol(s, 200, {}, vo, None, ng) == []
    it = {'Z900': {'napr': '3', 'vsego': 2, 'pomecheno': 0, 'nepomecheno': 2, 'ischerpan': False}}
    d = N.kontrol(s, 300, {}, vo, None, (), it)
    assert d[0]['kuda'] == 'vedushchij' and 'не помечены' in d[0]['tekst'] or 'нет пунктов, помеченных' in d[0]['tekst']
    vo[3] = 1                                                                  # в очереди есть работа — «не помечено» не тревожит
    s2 = {}
    assert N.kontrol(s2, 300, {}, vo, None, (), it) == []


def test_kontrol_suho_ne_menyaet_sostoyanie(vremennoe):
    s = {}
    vo = {n: 0 for n in range(1, 8)}
    N.kontrol(s, 1000, {3: ['Z1']}, vo, suho=True)
    assert s == {}


def test_main_kontrol_pishet_sostoyanie_i_trevogu(vremennoe, capsys, monkeypatch):
    plan(vremennoe, стр(1))
    t = [10000.0]
    monkeypatch.setattr(N.time, 'time', lambda: t[0])
    assert N.main(['--kontrol']) == 0                                          # без --zapisat: наполнитель «не работает»; готовый пункт не лёг
    assert 'тревог нет' in capsys.readouterr().out
    t[0] += 11 * M
    assert N.main(['--kontrol']) == 0
    out = capsys.readouterr().out
    assert 'КОНТРОЛЬ → vedushchij · напр 3' in out and 'Z900-s1' in out
    st = json.loads((vremennoe / 'sost' / 'napolnenie.json').read_text(encoding='utf-8'))
    assert st['pusto:3'] == 10000.0
    assert Q.spisok(Q.otkryt()) == []                                          # --kontrol сам ничего в очередь не кладёт
    t[0] += 21 * M
    assert N.main(['--zapisat', '--kontrol']) == 0                             # наполнитель положил — очередь непуста, счёт сброшен
    assert 'КОНТРОЛЬ' in capsys.readouterr().out and [r['z'] for r in Q.spisok(Q.otkryt())] == ['Z900-s1']
    assert 'pusto:3' not in json.loads((vremennoe / 'sost' / 'napolnenie.json').read_text(encoding='utf-8'))


def test_main_kontrol_ochered_nedostupna(vremennoe, capsys, monkeypatch):
    plan(vremennoe, стр(1))
    monkeypatch.delenv('OCHERED_DB')
    monkeypatch.setattr(N.Q, 'dostupna', lambda: False)
    monkeypatch.setattr(N, 'ssh', lambda args, vyvod=None: (255, ''))
    assert N.main(['--kontrol']) == 0
    assert 'очередь недоступна' in capsys.readouterr().out
    assert not (vremennoe / 'sost').exists()


def test_main_plan_ischerpan_posle_zapisi(vremennoe, capsys):
    plan(vremennoe, стр(1))
    assert N.main(['--zapisat', '--kontrol']) == 0
    assert 'исчерпан' not in capsys.readouterr().out                           # в первом обходе пункт только что положен — ещё не «исчерпан»
    assert N.main(['--kontrol']) == 0
    assert capsys.readouterr().out.count('план Z900 исчерпан') == 1            # второй обход: всё в очереди — одна строка
    assert N.main(['--kontrol']) == 0
    assert 'исчерпан' not in capsys.readouterr().out                           # третий в тот же день — ни слова
