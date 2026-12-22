"""Z76 этап 1 (22.12, план принят директором): рабочие кодом — tools/direktor/ad2/rabochie.py и rabochie_uzel.py.
Окно → состояние (в ходе / ждёт разрешения / лимит / очищено / ждёт ввода / пропало / машина не ответила), задача окна по поручению
(номер сразу за шапкой или папка T-… реестра; не угадываем), события отчёта один раз, «владелец ждёт» 5/10/20 мин в тени (Т10.1, ❓4).
Пишет только свой файл рядом с базой; основная база AD2 не меняется; сводку меняет только режим vkl."""
import json
import os
import subprocess
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402  (AD2_BEZ_SETI, путь к ad2)
import d_repeticiya as rep  # noqa: E402
import rabochie as R  # noqa: E402
import store as s  # noqa: E402

UZEL = os.path.join(os.path.dirname(R.__file__), 'rabochie_uzel.py')


def okno(imya='рабочий 2', status='busy', ekran=(), vvod=(), otchety=(), sessiya='s1'):
    return dict(okno=imya, status=status, sessiya=sessiya, ekran=list(ekran), vvod=[list(x) for x in vvod], otchety=[list(x) for x in otchety])


@pytest.fixture
def rezh(monkeypatch, tmp_path):
    def ust(r):
        f = tmp_path / 'rezhimy.json'
        f.write_text(json.dumps({'workers_v2': r}), encoding='utf-8')
        monkeypatch.setenv('AD2_REZHIMY', str(f))
    monkeypatch.delenv('AD2_RABOCHIE', raising=False)
    return ust


# ── состояние окна ──

@pytest.mark.parametrize('status, ekran, ozhid', [
    ('busy', ['✻ Working… (esc to interrupt)'], 'zanyat'),
    ('idle', ['> ', 'контекст 37%'], 'zhdyot'),
    ('idle', ['> ', 'контекст 0%'], 'pusto'),
    ('busy', ['Do you want to proceed?', '❯ 1. Yes', '  2. No'], 'dialog'),                # диалог разрешения главнее «busy»
    ('idle', ["You've hit your usage limit · resets 9pm"], 'limit'),
    (None, ['esc to interrupt'], 'zanyat'),
])
def test_sostoyanie(status, ekran, ozhid):
    assert R.sostoyanie(okno(status=status, ekran=ekran)) == ozhid


# ── задача окна ──

def test_zadacha_nomer_srazu_za_shapkoj_ne_upomyanutyj_dalshe():
    w = okno(vvod=[('2026-12-22T12:00:00Z', '[директор] рабочий 2, Z76 — начинай круг 1'),
                   ('2026-12-22T13:55:00Z', '[директор] рабочий 2: этап 0 принят. В составе добавил bez_vesa: d1 [Z112], d4 [Z99]')])
    assert R.zadacha(w) == 'Z76'                                                        # последнее поручение без своего номера — берём прежнее, не Z112
    w['vvod'].append(['2026-12-22T14:45:00Z', '\n\n<pasted_content id="x">\n[р3 common] Z92 · витрина сотни · прогон'])
    assert R.zadacha(w) == 'Z92'                                                        # вставка с тегом и «р3» кириллицей


def test_zadacha_po_papke_reestra_i_bez_ugadyvaniya():
    papki = R.papki_reestra([dict(id='Z113', gde='~/remlab-logs/T-20261222-azure-storozh/brief.md'),
                             dict(id='Z5', gde='T-20261201-obshchaya'), dict(id='Z6', gde='~/remlab-logs/T-20261201-obshchaya/')])
    assert papki == {'T-20261222-azure-storozh': 'Z113'}                                # папка двух задач — не берём
    w = okno(vvod=[('t1', '[директор] r4: бриф r "cat ~/remlab-logs/T-20261222-azure-storozh/brief.md"')])
    assert R.zadacha(w, papki) == 'Z113'
    assert R.zadacha(okno(otchety=[('t2', 'пишу ход в ~/remlab-logs/T-20261222-azure-storozh/hod.txt')]), papki) == 'Z113'
    assert R.zadacha(okno(vvod=[('t1', '[рабочий 4 common] 3D-тур · телефон: инверсия')]), papki) is None   # номера нет — None


# ── события и запись снимка ──

def test_sobytiya_odin_raz_propalo_i_uzel(tmp_path):
    c = R.otkryt(str(tmp_path / 'r.sqlite'))
    rep_ = [('2026-12-22T14:10:00Z', 'Коммит 76c6b7f25 — этап 0б'), ('2026-12-22T14:11:00Z', 'AD2 989 passed'),
            ('2026-12-22T14:12:00Z', '❓ 4. Пороги 5/10/20 — так?'), ('2026-12-22T14:12:30Z', 'просто строка')]
    a = dict(router=[okno('рабочий 2', vvod=[('t', '[директор] рабочий 2, Z76 — этап 0')], otchety=rep_), okno('рабочий r3', status='idle')],
             common=None)
    n, ved = R.zapisat(c, '2026-12-22T14:15:00+00:00', a)
    assert n == 3 and sorted(r[0] for r in c.execute('SELECT vid FROM sobytiya')) == ['passed', 'sha', 'vopros']
    assert c.execute("SELECT uvideno FROM sobytiya WHERE vid='sha'").fetchone()[0] == '2026-12-22T14:10:00Z'   # время — когда рабочий сказал
    assert dict(((v['mashina'], v['okno']), v['sostoyanie']) for v in ved) == {('router', 'рабочий 2'): 'zanyat', ('router', 'рабочий r3'): 'zhdyot',
                                                                             ('common', '*'): 'uzel'}       # машина молчит — не «рабочих нет»
    b = dict(router=[okno('рабочий 2', vvod=[('t', '[директор] рабочий 2, Z76 — этап 0')], otchety=rep_)], common=None)
    n2, ved2 = R.zapisat(c, '2026-12-22T14:30:00+00:00', b)
    assert n2 == 0                                                                       # те же строки — не новые события
    assert ('рабочий r3', 'propalo') in [(v['okno'], v['sostoyanie']) for v in ved2]
    assert R.naznacheniya(c) == {'Z76': {'router': 1}} and R.hod_zadach(c) == {'Z76': '2026-12-22T14:12:00Z'}


def test_stoit_svoj_porog_i_okno_v_hode():
    now = at('12:00')
    assert R.stoit((now - timedelta(hours=3)).isoformat(), None, False, now) == 3.0
    assert R.stoit((now - timedelta(hours=3)).isoformat(), (now - timedelta(minutes=30)).isoformat(), False, now) is None   # событие новее hod.txt
    assert R.stoit((now - timedelta(hours=5)).isoformat(), None, True, now) is None       # окно задачи в ходе — не стоит
    assert R.stoit(None, None, False, now) is None


# ── опрос узлов ──

def test_snimok_shlyot_skript_uzla_i_mashina_ne_otvetila(monkeypatch):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    vyzovy = []

    def run(argv, input=None, **kw):
        vyzovy.append((argv, input))
        if 'algor' in argv[-3]:
            raise subprocess.TimeoutExpired(argv, 60)
        return subprocess.CompletedProcess(argv, 0, json.dumps([dict(okno='r3', status='idle', ekran=[], vvod=[], otchety=[])]), '')
    r = R.snimok(run=run, mashiny=(('algor', ['ssh', 'x', 'algor@h']), ('router', ['ssh', 'x', 'common@h'])))
    assert r['algor'] is None and r['router'][0]['okno'] == 'рабочий r3'
    assert all(a[-2:] == ['python3', '-'] and i == open(UZEL, encoding='utf-8').read() for a, i in vyzovy)   # скрипт — через stdin, не файлом на узле


def test_skript_uzla_chitaet_sessii_i_zapis(tmp_path):
    """Скрипт узла на подставном доме: сессия своего окна «рабочие», советник — мимо, чужая tmux-сессия — мимо; поручение и отчёт из записи разговора."""
    dom, bin_ = tmp_path / 'dom', tmp_path / 'bin'
    (dom / '.claude' / 'sessions').mkdir(parents=True)
    bin_.mkdir()
    proj = dom / '.claude' / 'projects' / '-home-x-remlab'
    proj.mkdir(parents=True)
    for pid, panel, sid in ((os.getpid(), 'рабочие:@3.%3', 'aaa'), (os.getpid(), 'рабочие:@4.%4', 'bbb'), (os.getpid(), 'common:@1.%1', 'ccc')):
        (dom / '.claude' / 'sessions' / f'{sid}.json').write_text(json.dumps(dict(pid=pid, tmux=panel, sessionId=sid, cwd='/home/x/remlab', status='busy',
                                                                                     statusUpdatedAt=1)), encoding='utf-8')
    zap = [dict(type='user', timestamp='2026-12-22T14:00:00Z', message=dict(content='[директор] r3, Z71 — чини')),
           dict(type='user', timestamp='2026-12-22T14:01:00Z', message=dict(content=[dict(type='tool_result', content='SHA aaaaaaaaa')])),
           dict(type='assistant', timestamp='2026-12-22T14:05:00Z', message=dict(content=[dict(type='text', text='Готово.\nКоммит 1234567890ab\n12 passed')]))]
    (proj / 'aaa.jsonl').write_text('\n'.join(json.dumps(x, ensure_ascii=False) for x in [{}] + zap) + '\n', encoding='utf-8')
    (bin_ / 'tmux').write_text('#!/bin/sh\ncase "$1" in display-message) [ "$4" = "%4" ] && echo sovetnik-remlab || echo r3;; '
                               'capture-pane) echo "✻ (esc to interrupt)";; esac\n', encoding='utf-8')
    os.chmod(bin_ / 'tmux', 0o755)
    r = subprocess.run([sys.executable, '-'], input=open(UZEL, encoding='utf-8').read(), capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HOME=str(dom), PATH=f'{bin_}:{os.environ["PATH"]}'))
    assert r.returncode == 0, r.stderr
    d = json.loads(r.stdout)
    assert [w['okno'] for w in d] == ['r3'] and d[0]['vvod'] == [['2026-12-22T14:00:00Z', '[директор] r3, Z71 — чини']], d
    assert d[0]['otchety'] == [['2026-12-22T14:05:00Z', 'Коммит 1234567890ab'], ['2026-12-22T14:05:00Z', '12 passed']]


# ── Т10.1 «владелец ждёт» ──

def slovo(akt, mid, received):
    with s.tx(akt) as c:
        return s.receive(c, 'D05', f'dl{mid}', 'tg-remlab', '1', str(mid), 1, 'text', f'zhurnal/{mid}', received)


def test_vladelec_zhdyot_porogi_v_teni(tmp_path, rezh):
    rezh('ten')
    akt, dom = aktivnaya(tmp_path, pokazano='')
    now = at('12:00')
    slovo(akt, 501, (now - timedelta(minutes=6)).isoformat())
    slovo(akt, 502, (now - timedelta(minutes=25)).isoformat())
    slovo(akt, 503, (now - timedelta(hours=13)).isoformat())                              # старше 12 ч — не «ждёт сейчас»
    do = rep.dump(akt)
    r = R.obhod(str(akt), now, okna={})
    assert r['zhdut'] == 2 and r['starejshee_min'] == 25 and r['ten_sutki'] == {5: 2, 10: 1, 20: 1}, r
    assert sum('владелец ждёт ответа' in x and '[тень: не отправлено]' in x for x in r['stroki']) == 4
    assert R.obhod(str(akt), now + timedelta(minutes=1), okna={})['stroki'] == []        # повтор — без новых тревог
    assert rep.dump(akt) == do                                                           # основная база не тронута
    assert os.path.isfile(tmp_path / 'rabochie.sqlite')                                  # свой файл — рядом с базой


def test_zhurnal_ne_prochitan_ne_vsyo_otvecheno(tmp_path, rezh):
    rezh('ten')
    r = R.obhod(str(tmp_path / 'net.sqlite'), at('12:00'), okna={}, rabochie=str(tmp_path / 'r.sqlite'))
    assert r['stroki'] == ['журнал владельца не прочитан — «владелец ждёт» не видно'] and r['zhdut'] == 0


def test_rezhim_off_nichego_ne_pishet(tmp_path, rezh):
    rezh('off')
    akt, _ = aktivnaya(tmp_path, pokazano='')
    assert R.obhod(str(akt), at('12:00'), okna={'router': [okno()]}) == dict(rezhim='off', stroki=[])
    assert not os.path.exists(tmp_path / 'rabochie.sqlite')


# ── сводка: только при vkl и свежем снимке ──

def test_svodka_tolko_pri_vkl(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    now = at('12:00')
    okna = {'router': [okno('рабочий 2', vvod=[('t', '[директор] рабочий 2, Z76 — этап 1')]), okno('рабочий r4', vvod=[('t', '[директор] r4, Z113: план')])],
            'common': [okno('рабочий 1', vvod=[('t', '[р1 common] Z76 · вторая часть')], status='idle', ekran=['контекст 0%'])]}
    rezh('ten')
    R.obhod(str(akt), now, okna=okna)
    assert R.rabotniki_dlya_svodki({'Z76'}, now, str(akt)) is None                        # тень — сводка как была
    rezh('vkl')
    assert R.rabotniki_dlya_svodki({'Z76', 'Z113'}, now, str(akt)) == {'router': 2}       # очищенное окно common — не рабочий
    assert R.rabotniki_dlya_svodki({'Z1'}, now, str(akt)) is None
    assert R.rabotniki_dlya_svodki({'Z76'}, now + timedelta(minutes=61), str(akt)) is None   # снимок старше часа — «нет свежих данных»


def test_shag_v_obhode():
    t = open(os.path.join(os.path.dirname(R.__file__), 'ad2-obhod.sh'), encoding='utf-8').read()
    assert 'vykladka rabochie; do' in t and '"$AD2/rabochie.py" obhod "$BAZA"' in t and '"ДИРЕКТОРУ (Z76 рабочие):"' in t
