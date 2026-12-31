"""Z180-ochered-s55: реестр поручений владельца — слово → план → шаги → очередь не теряется (tools/direktor/napolnit_ochered.py).
Каждое открытое поручение имеет план либо просрочку; исчерпание плана видит директор; привязанный план сам идёт в наполнение; сквозной тест от поручения до выдачи.
Только временные файлы: база очереди — tmp (OCHERED_DB), планы/реестр/ХОД/состояние — tmp; живую очередь и ~/remlab-logs тесты не трогают, ssh нет."""
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import napolnit_ochered as N  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

ШАПКА = '| № | Шаг | Проверка | Оценка | Готов | Результат | Зависит | Файлы |\n|---|---|---|---|---|---|---|---|\n'
T0 = 1_800_000_000          # фиксированное «сейчас» (≈ 2027-01-15 UTC); все возрасты — от него
МИН = 60


@pytest.fixture(autouse=True)
def vremennoe(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    (tmp_path / 'logs' / 'T-9-z910').mkdir(parents=True)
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
    monkeypatch.setattr(N, 'okna_napr', lambda ssh_run=None: None)
    (tmp_path / 'hod.txt').write_text('', encoding='utf-8')
    return tmp_path


СТР = '| {n} | Шаг {n} | проверка {n} | 1 ч | готов | результат {n} | — | tools/x{n}.py |\n'
PLAN = 'T-9-z910/plan.md'


def plan(tmp, n_shagov=2, imya='plan.md'):
    p = tmp / 'logs' / 'T-9-z910' / imya
    p.write_text('# план\nstatus: active\n\n## Шаги\n\n' + ШАПКА + ''.join(СТР.format(n=i) for i in range(1, n_shagov + 1)), encoding='utf-8')
    return f'T-9-z910/{imya}'


def itog(z0='Z910', zhiv=frozenset(), zakryty=()):
    """Состояние поручений по настоящему плану (vse_kandidaty → plany_itogi); zakryty — шаги, что в плане отмечены закрытыми."""
    stat = {}
    kand, _nr, _bz = N.vse_kandidaty(stat=stat)
    for k in kand:
        if k['z'] in zakryty:
            k['zakryta'] = True
    return N.porucheniya_itog(N.poruchenia(), N.plany_itogi(stat, kand, zhiv), T0)


# ───────── регистрация ─────────
def test_registrirovat_pishet_stroku_i_chitaetsya(vremennoe):
    rc, t = N.registrirovat('Z910', '3', plan(vremennoe), 'TG1469', teper=T0)
    assert rc == 0 and 'Z910' in t and PLAN in t
    p = N.poruchenia()
    assert len(p) == 1 and p[0]['z0'] == 'Z910' and p[0]['napr'] == '3' and p[0]['plan'] == PLAN and p[0]['tg'] == 'TG1469' and p[0]['sozdano'] == T0 and not p[0]['zakryto']
    assert (vremennoe / 'logs' / 'napolnenie-poruchenia.tsv').read_text(encoding='utf-8') == f'Z910\t3\t{N._utc_iz_epoch(T0)}\t{PLAN}\tTG1469\t\n'


def test_registrirovat_bez_plana_dopustimo_srok_v_soobschenii(vremennoe):
    rc, t = N.registrirovat('Z911', 5, teper=T0)
    assert rc == 0 and f'срок {N.PLAN_SROK_MIN} мин' in t and N.poruchenia()[0]['plan'] == ''


@pytest.mark.parametrize('z0,napr,pl,tg', [('910', '3', '', ''), ('Z910', '9', '', ''), ('Z910', 'x', '', ''), ('Z910', '3', '../plan.md', ''), ('Z910', '3', '/etc/passwd', ''),
                                            ('Z910', '3', 'T-9-z910/a\tb', ''), ('Z910', '3', '', 'TG\n1'), ('Z910', '3', 'T-9-z910/net-takogo.md', ''), (None, '3', '', '')])
def test_registrirovat_neverye_parametry_kod_2_i_nichego_ne_pishet(vremennoe, z0, napr, pl, tg):
    (vremennoe / 'plan.md').write_text('# вне remlab-logs: файл есть, но выходить за папку нельзя', encoding='utf-8')      # '../plan.md' существует — отказ не из-за «файла нет»
    (vremennoe / 'logs' / 'T-9-z910' / 'a\tb').write_text('# с табуляцией в имени', encoding='utf-8')
    assert N.registrirovat(z0, napr, pl, tg, teper=T0)[0] == 2
    assert N.poruchenia() == [] and not (vremennoe / 'logs' / 'napolnenie-poruchenia.tsv').exists()


def test_povtor_bez_plana_kod_3_s_planom_privyazyvaet_plan(vremennoe):
    N.registrirovat('Z910', 3, tg='TG1', teper=T0)
    assert N.registrirovat('Z910', 3, teper=T0 + 5)[0] == 3                       # менять нечего
    rc, t = N.registrirovat('Z910', 3, plan(vremennoe), teper=T0 + 10 * МИН)
    assert rc == 0 and 'привязан' in t
    p = N.poruchenia()
    assert len(p) == 1 and p[0]['plan'] == PLAN and p[0]['sozdano'] == T0 and p[0]['tg'] == 'TG1'      # дата создания и TG не потеряны — срок на план считается от слова владельца


def test_zakrytoe_ne_menyaetsya_i_zakryt_neizvestnogo_kod_2(vremennoe):
    N.registrirovat('Z910', 3, teper=T0)
    assert N.zakryt_poruchenie('Z910')[0] == 0 and N.poruchenia()[0]['zakryto']
    assert N.registrirovat('Z910', 3, plan(vremennoe), teper=T0)[0] == 3 and N.poruchenia()[0]['plan'] == ''
    assert N.zakryt_poruchenie('Z999')[0] == 2


def test_dopisyvanie_v_fajl_bez_perevoda_stroki_v_konce_ne_skleivaet(vremennoe):
    f = vremennoe / 'logs' / 'napolnenie-poruchenia.tsv'
    f.write_text(f'Z920\t2\t{N._utc_iz_epoch(T0)}\t\t\t', encoding='utf-8')      # правили руками, \n в конце нет
    assert N.registrirovat('Z921', 3, teper=T0)[0] == 0
    assert [d['z0'] for d in N.poruchenia()] == ['Z920', 'Z921']


def test_reestr_komentarii_i_bitye_stroki_ne_lomayut(vremennoe):
    f = vremennoe / 'logs' / 'napolnenie-poruchenia.tsv'
    f.write_text(f'# комментарий\nмусор\nZ920\t8\t{N._utc_iz_epoch(T0)}\t\t\t\nZ921\t2\tне-время\t\t\t\nZ922\t2\t{N._utc_iz_epoch(T0)}\t\t\t\n', encoding='utf-8')
    assert [d['z0'] for d in N.poruchenia()] == ['Z922']
    N.registrirovat('Z923', 4, teper=T0)
    s = f.read_text(encoding='utf-8')
    assert s.startswith('# комментарий\nмусор\n') and 'Z923' in s
    N.zakryt_poruchenie('Z922')
    assert '# комментарий' in f.read_text(encoding='utf-8') and [d['z0'] for d in N.poruchenia() if not d['zakryto']] == ['Z923']


# ───────── привязка к наполнению ─────────
def test_plany_vklyuchaet_plan_otkrytogo_poruchenia_bez_dublya_i_bez_zakrytogo(vremennoe, monkeypatch):
    N.registrirovat('Z910', 3, plan(vremennoe), teper=T0)
    N.registrirovat('Z911', 4, teper=T0)                                           # без плана — в наполнение нечего
    assert N.plany() == [('Z910', PLAN, '3')]
    monkeypatch.setattr(N, 'PLANY', (('Z910', 'T-1-staryj/plan.md'),))
    assert N.plany() == [('Z910', 'T-1-staryj/plan.md', '')]                       # уже заданный путь не дублируем и не подменяем
    monkeypatch.setattr(N, 'PLANY', ())
    N.zakryt_poruchenie('Z910')
    assert N.plany() == []


# ───────── состояния ─────────
def test_sostoyaniya_poruchenij(vremennoe):
    N.registrirovat('Z911', 1, teper=T0 - 90 * МИН)                                # нет плана
    N.registrirovat('Z912', 2, teper=T0 - 10 * МИН)
    N._pravit_poruchenia('Z912', lambda d: d.update(plan='T-9-z910/net.md'))       # файл плана пропал
    (vremennoe / 'logs' / 'T-9-z910' / 'pusto.md').write_text('# план\nstatus: active\n', encoding='utf-8')
    N.registrirovat('Z913', 3, 'T-9-z910/pusto.md', teper=T0)                      # файл есть, шагов нет
    N.registrirovat('Z914', 4, plan(vremennoe), teper=T0)
    N.registrirovat('Z915', 5, plan(vremennoe, imya='p5.md'), teper=T0)
    N.registrirovat('Z916', 6, teper=T0)
    N.zakryt_poruchenie('Z916')
    sost = {d['z0']: d for d in itog()}
    assert {z: d['sost'] for z, d in sost.items()} == {'Z911': 'bez_plana', 'Z912': 'plan_ne_najden', 'Z913': 'bez_shagov', 'Z914': 'v_rabote', 'Z915': 'v_rabote'}      # Z916 закрыто — не в списке
    assert sost['Z911']['vozrast_min'] == 90 and sost['Z914']['vsego'] == 2 and sost['Z914']['pomecheno'] == 2


def test_ischerpan_i_vypolnen_otlichayutsya(vremennoe):
    """Плана Z910 шагов 2: оба в очереди → «исчерпан»; оба ещё и закрыты → «все шаги закрыты». Очередь недоступна (None) — не объявляем."""
    N.registrirovat('Z910', 3, plan(vremennoe), teper=T0)
    assert itog(zhiv=frozenset())[0]['sost'] == 'v_rabote'
    assert itog(zhiv=frozenset({'Z910-s1'}))[0]['sost'] == 'v_rabote'
    assert itog(zhiv=frozenset({'Z910-s1', 'Z910-s2'}))[0]['sost'] == 'ischerpan'
    assert itog(zhiv=frozenset({'Z910-s1', 'Z910-s2'}), zakryty=('Z910-s1', 'Z910-s2'))[0]['sost'] == 'vypolnen'
    assert itog(zhiv=None)[0]['sost'] == 'v_rabote'


# ───────── контроль ─────────
def por(**kw):
    d = dict(z0='Z910', napr=3, plan='', tg='TG1469', vozrast_min=0, vsego=0, pomecheno=0, sost='bez_plana')
    d.update(kw)
    return d


def kuda(dei):
    return sorted(x['kuda'] for x in dei)


def test_kontrol_bez_plana_tishina_do_sroka_potom_vedushchemu_i_direktoru():
    s = {}
    assert N.kontrol(s, T0, {}, {3: 5}, poruchenia_=[por(vozrast_min=N.PLAN_SROK_MIN - 1)]) == []
    a = N.kontrol(s, T0, {}, {3: 5}, poruchenia_=[por(vozrast_min=N.PLAN_SROK_MIN)])
    assert kuda(a) == ['direktor', 'vedushchij'] and all(x['napr'] == 3 and 'Z910' in x['tekst'] and 'без плана уже 60 мин' in x['tekst'] and 'просрочка' in x['tekst'] and 'TG1469' in x['tekst'] for x in a)
    assert any('--poruchenie Z910 --napr 3 --plan' in x['tekst'] for x in a if x['kuda'] == 'vedushchij') and any(x['tekst'].startswith('❗') for x in a if x['kuda'] == 'direktor')


def test_kontrol_plan_ne_najden_tozhe_prosrochka():
    a = N.kontrol({}, T0, {}, {3: 5}, poruchenia_=[por(sost='plan_ne_najden', plan='T-9/net.md', vozrast_min=120)])
    assert kuda(a) == ['direktor', 'vedushchij'] and all('план T-9/net.md не найден' in x['tekst'] for x in a)


def test_kontrol_ne_dostavleno_povtor_dostavleno_tishina_4_chasa():
    """Состояние «доставлено» пишет podtverdit ПОСЛЕ доставки: не доставили — тревога вернётся в следующий прогон; доставили — тишина на 4 ч, дальше повтор."""
    s = {}
    p = [por(vozrast_min=70)]
    a = N.kontrol(s, T0, {}, {3: 5}, poruchenia_=p)
    assert N.kontrol(s, T0 + 300, {}, {3: 5}, poruchenia_=p) != [] and s == {}               # kontrol сам ничего не отметил
    itogi = [(x, 'доставлена (ввод принят окном)' if x['kuda'] == 'vedushchij' else 'строка в ХОД записана') for x in a]
    assert N.podtverdit(s, itogi, T0 + 300) == ['pp:Z910:v', 'pp:Z910:d']
    assert N.kontrol(s, T0 + 3600, {}, {3: 5}, poruchenia_=p) == []
    assert kuda(N.kontrol(s, T0 + 300 + N.PLAN_POVTOR_S, {}, {3: 5}, poruchenia_=p)) == ['direktor', 'vedushchij']


def test_kontrol_dostavleno_tolko_vedushchemu_direktoru_povtor():
    s = {}
    p = [por(vozrast_min=70)]
    a = N.kontrol(s, T0, {}, {3: 5}, poruchenia_=p)
    N.podtverdit(s, [(x, 'доставлена (ввод принят окном)' if x['kuda'] == 'vedushchij' else 'НЕ доставлена: код 5') for x in a], T0)
    assert kuda(N.kontrol(s, T0 + 600, {}, {3: 5}, poruchenia_=p)) == ['direktor']


def test_kontrol_plan_privyazan_trevoga_snyata_i_schet_sbroshen():
    s = {'pp:Z910:v': T0, 'pp:Z910:d': T0}
    assert N.kontrol(s, T0 + 60, {}, {3: 5}, poruchenia_=[por(sost='v_rabote', plan=PLAN, vsego=2, pomecheno=2, vozrast_min=500)]) == [] and 'pp:Z910:v' not in s and 'pp:Z910:d' not in s


def test_kontrol_ischerpan_vedushchemu_i_direktoru_raz_v_12_chasov():
    s = {}
    p = [por(sost='ischerpan', plan=PLAN, vsego=2, pomecheno=2, vozrast_min=500)]
    a = N.kontrol(s, T0, {}, {3: 5}, poruchenia_=p)
    assert kuda(a) == ['direktor', 'vedushchij']
    d = next(x for x in a if x['kuda'] == 'direktor')['tekst']
    v = next(x for x in a if x['kuda'] == 'vedushchij')['tekst']
    assert d.startswith('❗ направление 3') and 'Z910' in d and 'исчерпан' in d and 'поручение не закрыто' in d and '--zakryt-poruchenie Z910' in v and '2 шагов' in v
    N.podtverdit(s, [(x, 'доставлена (ввод принят окном)' if x['kuda'] == 'vedushchij' else 'строка в ХОД записана') for x in a], T0)
    assert N.kontrol(s, T0 + N.ISCH_POVTOR_S - 1, {}, {3: 5}, poruchenia_=p) == []
    assert kuda(N.kontrol(s, T0 + N.ISCH_POVTOR_S, {}, {3: 5}, poruchenia_=p)) == ['direktor', 'vedushchij']


def test_kontrol_vypolnen_govorit_zakroj_a_ne_ischerpan_pustoj():
    a = N.kontrol({}, T0, {}, {3: 5}, poruchenia_=[por(sost='vypolnen', plan=PLAN, vsego=2, pomecheno=2)])
    assert all('все шаги закрыты' in x['tekst'] for x in a) and kuda(a) == ['direktor', 'vedushchij']


def test_kontrol_v_rabote_i_bez_shagov_novyh_trevog_ne_dayut():
    for sost in ('v_rabote', 'bez_shagov'):
        assert N.kontrol({}, T0, {}, {3: 5}, poruchenia_=[por(sost=sost, plan=PLAN, vozrast_min=9999)]) == []


def test_kontrol_suho_ne_menyaet_sostoyanie():
    s = {'pp:Z910:v': 1.0, 'pi:Z911:d': 2.0}
    N.kontrol(s, T0, {}, {3: 5}, suho=True, poruchenia_=[por(sost='v_rabote', plan=PLAN), por(z0='Z911', sost='v_rabote', plan=PLAN)])
    assert s == {'pp:Z910:v': 1.0, 'pi:Z911:d': 2.0}


# ───────── командная строка ─────────
def test_main_poruchenie_registriruet_povtor_zakryvaet(vremennoe, capsys):
    assert N.main(['--poruchenie', 'Z910', '--napr', '3', '--plan', plan(vremennoe), '--tg', 'TG1469']) == 0
    assert 'записано' in capsys.readouterr().out
    assert N.main(['--poruchenie', 'Z910', '--napr', '3']) == 3
    assert N.main(['--poruchenie', 'Z910']) == 2 and N.main(['--poruchenie', '--napr', '3']) == 2
    capsys.readouterr()
    assert N.main(['--zakryt-poruchenie', 'Z910']) == 0 and N.poruchenia()[0]['zakryto'] and N.main(['--zakryt-poruchenie', 'Z777']) == 2


def test_main_poruchenia_tablica_dlya_direktora(vremennoe, capsys):
    N.registrirovat('Z910', 3, plan(vremennoe), teper=T0)
    N.registrirovat('Z911', 4, tg='TG7')
    assert N.main(['--poruchenia']) == 0
    out = capsys.readouterr().out
    assert 'открытых 2' in out and 'напр 3 · Z910 · в работе' in out and 'шагов 2 (помечено «готов» 2)' in out and 'напр 4 · Z911 · нет плана' in out and 'TG7' in out


# ───────── сквозной: поручение → план → шаги в очереди → выдача → исчерпание ─────────
def test_skvoznoj_ot_poruchenia_do_vydachi_i_ischerpaniya(vremennoe, capsys):
    pl = plan(vremennoe, 2)
    assert N.main(['--poruchenie', 'Z910', '--napr', '3', '--plan', pl, '--tg', 'TG1469']) == 0
    N.registrirovat('Z911', 4, teper=time.time() - 2 * 3600 - 30)                # второе поручение без плана, слову 2 часа
    capsys.readouterr()
    # 1. наполнитель кладёт шаги привязанного плана в очередь направления поручения
    assert N.main(['--zapisat', '--po', '5']) == 0
    assert 'ЗАПИСАНО: 2 (Z910-s1, Z910-s2)' in capsys.readouterr().out
    assert sorted(z['z'] for z in Q.spisok(Q.otkryt()) if z['napr'] == 3) == ['Z910-s1', 'Z910-s2']
    # 2. рабочий направления берёт шаги по очереди — выдача дошла
    c = Q.otkryt()
    z1 = Q.vzyat(c, 'c9', napr=3)
    assert z1['z'] == 'Z910-s1'
    Q.sdat(c, 'Z910-s1', 'c9', 'сделано')
    assert Q.vzyat(c, 'c9', napr=3)['z'] == 'Z910-s2'
    # 3. контроль: все шаги в очереди, поручение не закрыто → исчерпание видит директор; поручение без плана — просрочка
    assert N.main(['--kontrol']) == 0
    out = capsys.readouterr().out
    assert 'КОНТРОЛЬ → direktor · напр 3 · ❗ направление 3: план поручения Z910 (TG1469) исчерпан' in out
    assert 'КОНТРОЛЬ → vedushchij · напр 4 · поручение Z911 без плана уже 12' in out and 'КОНТРОЛЬ → direktor · напр 4 · ❗ направление 4: поручение Z911 без плана' in out
    # 4. ведущий привязал план второму поручению — просрочка снята; закрыл первое — исчерпание больше не звучит
    assert N.main(['--poruchenie', 'Z911', '--napr', '4', '--plan', plan(vremennoe, 1, 'p2.md')]) == 0 and N.main(['--zakryt-poruchenie', 'Z910']) == 0
    capsys.readouterr()
    assert N.main(['--kontrol', '--suho']) == 0
    out = capsys.readouterr().out
    assert 'Z911 без плана' not in out and 'план поручения Z910' not in out
