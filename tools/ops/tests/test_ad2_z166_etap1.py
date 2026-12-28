"""Z166 этап 1 (Astra 27.12, §3.6 ошибки AD2 №1–5, §14 «правда о состоянии проекта»).
п. 1 — рабочие всех машин: algor «work:remlab-aN/dN», common «remlab-cN», сессии «рабочие»/«rabochie»; советник — не рабочий.
п. 2 — учётка на 100 % недели: окна «стоят: лимит учётки», их задачи без исполнителя, строка в «Что мешает».
п. 3 — журнал владельца бота router в сборе (срез D05r; узел — «журнала нет» строкой директору).
п. 5 — Z147 с пустым TG не теряется (тест в test_ad2_z110_reestr); срочные/взятые в работу задачи — раньше почти законченных."""
import json
import os
import re
import subprocess
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402  (AD2_BEZ_SETI, путь к ad2)
from test_ad2_z76_rabochie import ek, okno, otvet, rezh, uzel_dom, zap, zapusk_uzla, zh  # noqa: E402,F401  (rezh — фикстура)
import import_tekushchee as imp  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import napravleniya6 as n6  # noqa: E402
import okna_imena  # noqa: E402
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402

AD2 = os.path.dirname(R.__file__)


# ── п. 1: какие окна — рабочие ──

@pytest.mark.parametrize('sessiya, imya, da', [
    ('work', 'remlab-a1', True), ('work', 'remlab-a4', True), ('work', 'remlab-d1', True), ('common', 'remlab-c2', True),   # algor, common
    ('рабочие', 'r12', True), ('rabochie', 'rab2', True), ('рабочие', 'рабочий 3', True),                                    # router, pakardev
    ('work', 'claude', False), ('work', 'mc', False), ('work', 'remlab', False), ('work', 'r12', False),                     # чужие окна общей сессии
    ('work', 'remlab-a1x', False), ('рабочие', 'sovetnik-remlab', False), ('work', 'remlab-sovetnik', False),
])
def test_okno_rabochego_vse_mashiny(sessiya, imya, da):
    assert okna_imena.okno_rabochego(sessiya, imya) is da
    assert U.okno_rabochego(sessiya, imya) is da                                   # копия узла решает так же


def test_kopiya_pravila_v_uzle_ravna_okna_imena():
    """Узел идёт по ssh одним файлом и держит копию правила — она обязана совпадать с okna_imena (новое имя окна — сразу в обоих)."""
    assert (U.REMLAB, tuple(U.SESSII), tuple(U.SOVETNIK)) == (okna_imena.REMLAB, tuple(okna_imena.SESSII), tuple(okna_imena.SOVETNIK))


def test_okno_remlab_a4_v_plane_ocheredi():
    assert re.fullmatch(r'[\w.-]+/' + okna_imena.RAB, 'algor/remlab-a4') and re.fullmatch(r'[\w.-]+/' + okna_imena.RAB, 'router/r13')
    assert okna_imena.OKNO_RAB.fullmatch('remlab-d1') and not okna_imena.OKNO_RAB.fullmatch('claude')


TMUX_ALGOR = ('#!/bin/sh\ncase "$1" in list-panes) printf "%%5\\twork\\tremlab-a1\\n%%6\\twork\\tclaude\\n%%7\\twork\\tremlab-d1\\n%%8\\tрабочие\\tsovetnik-remlab\\n";; '
              'capture-pane) echo "✻ (esc to interrupt)";; esac\n')


def test_uzel_vidit_okna_remlab_v_sessii_work(tmp_path):
    """algor 27.12: окна remlab-a1/remlab-d1 сессии «work» — рабочие; окно «claude» той же сессии (другой проект) и советник — нет."""
    dom, env = uzel_dom(tmp_path, TMUX_ALGOR)
    for panel, sid in (('work:@5.%5', 'a1'), ('work:@6.%6', 'cl'), ('work:@7.%7', 'd1'), ('рабочие:@8.%8', 'sv')):
        (dom / '.claude' / 'sessions' / f'{sid}.json').write_text(json.dumps(dict(pid=os.getpid(), tmux=panel, sessionId=sid, cwd='/home/pakar/igor/remlab',
                                                                                     status='busy', statusUpdatedAt=1)), encoding='utf-8')
    r = zapusk_uzla(env, {})
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert sorted(w['okno'] for w in d['okna']) == ['remlab-a1', 'remlab-d1']
    assert d['uchetka'] is None and d['oshibki'] == []                              # нет limit-tekst — не ошибка, просто не видно


def test_nablyudeniya_okna_bash_vse_sessii(tmp_path):
    """Строка OKNA (таблица workers, «Работников: …»): сессия work — только remlab-*, сессия рабочих — все с живым claude, советник — мимо."""
    b = tmp_path / 'bin'
    b.mkdir()
    (b / 'tmux').write_text('#!/bin/sh\ncase "$1" in list-windows) printf "work|1|remlab-a1|101\\nwork|2|claude|102\\nwork|3|remlab-a4|103\\n'
                            'рабочие|1|r12|104\\nрабочие|2|sovetnik-remlab|105\\nrabochie|1|r3|106\\ncommon|1|remlab-c2|107\\n";; '
                            'capture-pane) echo "esc to interrupt";; esac\n', encoding='utf-8')
    (b / 'ps').write_text('#!/bin/sh\nfor a in "$@"; do last="$a"; done\ncase "$last" in 106) echo bash;; *) echo claude;; esac\n', encoding='utf-8')
    for f in ('tmux', 'ps'):
        os.chmod(b / f, 0o755)
    env = dict(os.environ, PATH=f'{b}:{os.environ["PATH"]}')
    r = subprocess.run(['sh', '-c', nab.OKNA], capture_output=True, text=True, timeout=30, env=env)
    assert r.stdout.split('\n')[:-1] == ['рабочий remlab-a1', 'рабочий remlab-a4', 'рабочий r12', 'рабочий remlab-c2']   # r3 — без claude


# ── п. 2: учётка на 100 % недели ──

def chisla(tekst, rc=0):
    return lambda argv, **kw: subprocess.CompletedProcess(argv, rc, tekst, '')


def test_uchetka_chisla(tmp_path):
    f = tmp_path / 'limit-tekst'
    f.write_text('#!/bin/sh\n', encoding='utf-8')
    assert U.uchetka(str(f), run=chisla('12 1767000000 100 1767178800\n')) == dict(p5=12, sbros5=1767000000, p7=100, sbros7=1767178800)
    assert U.uchetka(str(tmp_path / 'net')) is None
    for plohoj in ('', '1 2 3', 'a b c d'):
        with pytest.raises(ValueError):
            U.uchetka(str(f), run=chisla(plohoj))
    with pytest.raises(ValueError):
        U.uchetka(str(f), run=chisla('1 2 3 4', rc=1))


def test_limit_ned_tolko_do_sbrosa():
    now = at('12:00')
    vperedi, proshlo = int((now + timedelta(days=4)).timestamp()), int((now - timedelta(hours=1)).timestamp())
    assert R.limit_ned(dict(p7=100, sbros7=vperedi), now.isoformat())
    assert not R.limit_ned(dict(p7=99, sbros7=vperedi), now.isoformat())
    assert not R.limit_ned(dict(p7=100, sbros7=proshlo), now.isoformat())           # сброс прошёл — снова работает
    assert not R.limit_ned(None, now.isoformat()) and not R.limit_ned(dict(p7='x'), now.isoformat())


def test_limit_uchetki_stoit_i_zadacha_bez_ispolnitelya(tmp_path, rezh):
    """pakardev 27.12: учётка 100 % до чт 31.12, окна «busy» со старого хода — сводка считала их «в работе». Теперь окно «limit_ned», задача — без исполнителя."""
    akt, _ = aktivnaya(tmp_path, pokazano='')
    now = at('12:00')
    sbros = int((now + timedelta(days=4)).timestamp())
    pak = dict(otvet([okno('%1', 'r3', zapis=zap(poruch=[('t', 'brif', 'Z150', [])]))], zhurnal=zh()), uchetka=dict(p5=0, sbros5=0, p7=100, sbros7=sbros))
    rou = dict(otvet([okno('%2', 'r12', sessiya='s2', zapis=zap(poruch=[('t', 'brif', 'Z163', [])]))], zhurnal=zh()), uchetka=dict(p5=3, sbros5=0, p7=4, sbros7=sbros))
    R.obhod(str(akt), now, otvety={'pakardev': pak, 'router': rou})
    c = R.otkryt(str(tmp_path / 'rabochie.sqlite'))
    st = {v['okno']: v['sostoyanie'] for v in R.vedomost(c, now)}
    assert st == {'r3': 'limit_ned', 'r12': 'zanyat'}
    lim = R.limit_uchetok(c, now)
    assert [(m, p, z) for m, p, _, z in lim] == [('pakardev', 100, ['Z150'])]
    rezh('vkl')
    d = R.dlya_svodki(str(akt), now)
    assert d['naznach'] == {'Z163': {'router': 1}} and 'Z150' not in d['zanyaty'] and d['okna_zanyato'] == 1
    s = R.stroka_limita_uchetki(*d['limit_uchetki'][0])
    assert s.startswith('• pakardev: рабочие стоят — лимит учётки 100 % недели, сброс ') and s.endswith('(Лондон); без исполнителя: Z150')
    assert R.limit_uchetok(c, now + timedelta(days=5)) == []                         # после сброса и без свежего замера — не стоит


def test_limit_uchetki_v_svodke_chto_meshaet(tmp_path, monkeypatch):
    import svodka_shablon as shb
    monkeypatch.setattr(shb, 'okna_rabochih', lambda c, now: dict(naznach={}, zhdut=[], limit_uchetki=[('pakardev', 100, '2026-12-31T11:00+00:00', ['Z150'])]))
    out = shb.kratkaya([], {}, {}, at('12:00'), voprosy=(), dengi='', vykladka=None, rab={'pakardev': 0}, prinyatye=set(), sut_v_baze={}, sost=None, sha=None,
                       prichina='нет', prior=None, ne_vidno=[], soobshch=None, c=object())
    i = out.index('⛔️ Что мешает работе')
    assert '• pakardev: рабочие стоят — лимит учётки 100 % недели, сброс чт 31.12 11:00 (Лондон); без исполнителя: Z150' in out[i:i + 6]
    assert 'Ничего не мешает.' not in out


# ── п. 3: журнал владельца router ──

def test_router_zhurnal_v_sbore():
    assert 'router' in R.ZHURNAL_MASHINY
    assert imp.ZHURNALY['D05r'] == ('journal-router.jsonl', '@router') and imp.stroka_ref('D05r/17@x') == 17
    assert imp.istochnik_bota('tg-remlab@router') == 'D05r'
    t = open(os.path.join(AD2, 'srez.sh'), encoding='utf-8').read()
    assert '--ssh-mashiny router' in t and 'journal-router.jsonl.nedostupen' in t


def test_router_zhurnala_net_stroka_direktoru(tmp_path, rezh):
    r = R.obhod(str(tmp_path / 'net.sqlite'), at('12:00'), otvety={'router': otvet([], zhurnal=dict(est=False))})
    assert any(x.startswith('router: журнала владельца нет') and 'бот этой машины слова владельца не пишет' in x for x in r['stroki']), r['stroki']


def test_router_slovo_vladelca_schitaetsya(tmp_path, rezh):
    """Директор с 26.12 говорит с владельцем через бота router: его неотвеченное слово — «владелец ждёт», как у common."""
    now = at('12:00')
    r = R.obhod(str(tmp_path / 'a.sqlite'), now, otvety={'router': otvet([], zhurnal=zh(('msg', 'tg-remlab', '9', (now - timedelta(minutes=30)).isoformat(), 1)))})
    assert r['vladelec_zhdut'] == 1 and r['vladelec_starejshee_min'] == 30, r


def test_router_zhurnal_ne_prinimalsya_ne_stop_platnogo(tmp_path):
    """Журнала router ещё не было ни разу (27.12): «нет у бота» — видно, но не «недоступен» (тот останавливает платное и передачу роли)."""
    import store as s
    import dozapis as dz
    from test_ad2_dozapis import dva_sreza
    db, b = dva_sreza(tmp_path)
    dz.dozapis(db, b)
    with s.tx(db, True) as c:
        st = {r['istochnik']: r['status'] for r in dz.kontrol(c, b)}
    assert st['D05r'] == 'net_u_bota'
    (b / ('journal-router.jsonl' + dz.NEDOSTUPEN)).write_text('нет связи', encoding='utf-8')
    with s.tx(db, True) as c:
        assert {r['istochnik']: r['status'] for r in dz.kontrol(c, b)}['D05r'] == 'net_u_bota'


# ── п. 5: срочные раньше почти законченных ──

Z = lambda i, pr, **k: dict(id=i, pr=pr, napr='1', sut=k.pop('sut', 'дело ' + i), **k)  # noqa: E731


def test_srochnye_ran_she_pochti_zakonchennyh():
    zz = [Z('Z150', 90), Z('Z151', 85), Z('Z163', 10)]
    _, otkr = n6.blok(1, 'ИИ директор', zz, podrobno=True)
    assert [z['id'] for z in otkr] == ['Z150', 'Z151', 'Z163']                        # прежний порядок: Z163 скрыта лимитом «Делаем»
    _, otkr = n6.blok(1, 'ИИ директор', zz, podrobno=True, srochnye={'Z163'})
    assert [z['id'] for z in otkr] == ['Z163', 'Z150', 'Z151']                        # в работе у живого окна — первой
    zz[2]['sut'] = '🔥 починить учёт'
    assert [z['id'] for z in n6.blok(1, 'ИИ директор', zz, podrobno=True)[1]] == ['Z163', 'Z150', 'Z151']
    out = n6.stroki(zz[:2] + [Z('Z163', 10, sut='учёт')], [(1, 'ИИ директор')], lambda ids: '👷 x', srochnye={'Z163'})
    assert out[1].startswith('Делаем: учёт;')


# ── п. 4 и 6: сверка реестра и журнала задач ──

def stroka_r(z, pct, tg='1'):
    return f'{z}\tНочь\tдело {z}\t{pct}\tp1\t{tg}\t~/remlab-logs/T-1/brif.md'


REESTR_S = '\n'.join([stroka_r('Z1', 50), stroka_r('Z147', 60, ''), stroka_r('Z163', 10), stroka_r('Z9', 30), stroka_r('Z5', 100), 'Z8\tx\ty\tсто\tp\t1\tg']) + '\n'
ST_S = {'z': {'Z1': dict(status='HOD'), 'Z163': dict(status=None), 'Z9': dict(status='ZAKRYT'), 'Z5': dict(status='NAZNACHENA'), 'Z77': dict(status='HOD'), 'Z78': dict(status='OTMENENA')}}


def test_sverka_kazhdaya_otkrytaya_v_uchete_ili_oshibka():
    import sverka_ucheta as su
    it = su.sverit(REESTR_S, ST_S)
    assert it['otkrytyh_v_reestre'] == 4 and it['net_v_zhurnale'] == ['Z147'] and it['bez_statusa'] == ['Z163']
    assert it['zakryta_v_zhurnale'] == ['Z9'] and it['sto_v_reestre'] == ['Z5'] and it['net_v_reestre'] == ['Z77']   # Z78 отменена — не спор
    assert [o['z'] for o in it['oshibki_reestra']] == ['Z8'] and it['v_uchete'] == 2
    st = su.stroki(it, 'router', False)
    assert st[0].startswith('❗ учёт: на машине директора (router) нет команды zadacha')
    assert any('1 из 4 открытых задач реестра нет в журнале задач — ошибка учёта: Z147' in x and 'zadacha import --tsv' in x for x in st)
    assert any('без «novaya»' in x and 'Z163' in x for x in st) and any('строка реестра 6 (Z8) не читается' in x for x in st)
    otkr = {'Z1', 'Z147', 'Z163', 'Z9'}                                               # критерий Z166: каждая открытая — в учёте или помечена ошибкой
    pomecheny = set(it['net_v_zhurnale'] + it['bez_statusa'] + it['zakryta_v_zhurnale'])
    v_uchete = {z for z in otkr if (ST_S['z'].get(z) or {}).get('status') not in (None, 'ZAKRYT', 'OTMENENA')}
    assert v_uchete | pomecheny == otkr and not v_uchete & pomecheny
    assert su.stroki(su.sverit(stroka_r('Z1', 50) + '\n', {'z': {'Z1': dict(status='HOD')}}), 'pakardev', True) == []   # сходится — молчит


def test_sverka_obhod_raz_v_chas_i_zadacha_na_mashine(tmp_path, monkeypatch):
    import sverka_ucheta as su
    srez = tmp_path / 'srez'
    srez.mkdir()
    (srez / 'zadachi.tsv').write_text(REESTR_S, encoding='utf-8')
    (srez / 'plan-zadach.md').write_text('# План\nДиректор: router (с 26.12)\n', encoding='utf-8')
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    vyzovy = []

    def run(argv, **kw):
        vyzovy.append(argv)
        return subprocess.CompletedProcess(argv, 1, '', '')
    baza = tmp_path / 'ad2.sqlite'
    now = at('12:00')
    r = su.obhod(str(baza), str(srez), now, esli_staree=60, st=ST_S, run=run)
    assert r['direktor'] == 'router' and r['zadacha_est'] is False and not r['povtor'] and 'common@192.168.0.195' in vyzovy[0]
    assert json.load(open(tmp_path / su.FAYL, encoding='utf-8'))['itog']['net_v_zhurnale'] == ['Z147']   # итог рядом с базой
    r2 = su.obhod(str(baza), str(srez), now + timedelta(minutes=20), esli_staree=60, st=ST_S, run=run)
    assert r2['povtor'] and r2['stroki'] == [] and len(vyzovy) == 1                                     # свежая — не повторяется
    r3 = su.obhod(str(baza), str(srez), now + timedelta(minutes=61), esli_staree=60, st=ST_S, run=lambda a, **k: subprocess.CompletedProcess(a, 0, '', ''))
    assert not r3['povtor'] and r3['zadacha_est'] is True and not any('нет команды zadacha' in x for x in r3['stroki'])
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    assert su.zadacha_na_mashine('router') is None and su.zadacha_na_mashine('pakardev') is True


def test_sverka_shag_obhoda():
    t = open(os.path.join(AD2, 'ad2-obhod.sh'), encoding='utf-8').read()
    assert 'rabochie sverka_ucheta; do' in t and '"$AD2/sverka_ucheta.py" obhod "$BAZA" --srez "$V" --esli-staree 60' in t
    assert '"$E/sverka_ucheta.json" "ДИРЕКТОРУ (сверка учёта):"' in t
