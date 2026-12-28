"""Z165-n2 (28.12): окна чужих проектов (common «engine рабочий», папка /home/common/engine-perf) — не рабочие remlab.
Окно — рабочий remlab, только если его рабочая папка — проект remlab или копия git (~/remlab-wt/*); папка не прочитана — как раньше (по имени), с пометкой.
Правило — одно место okna_imena.papka_remlab; узел держит копию (сверка ниже), строка OKNA читает пути из тех же констант."""
import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402,F401  (AD2_BEZ_SETI, путь к ad2)
from test_ad2_z76_rabochie import uzel_dom, zapusk_uzla  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import okna_imena  # noqa: E402
import rabochie_uzel as U  # noqa: E402


@pytest.mark.parametrize('cwd, da', [
    ('/home/pakar/igor/remlab', True), ('/home/pakar/igor/remlab/', True), ('/home/pakar/igor/remlab/tools/ops', True),
    ('/home/pakar/remlab-wt/r12-ad2-chuzhie', True), ('/home/pakar/remlab-wt', True), ('/home/pakar/igor/remlab-a1-krestovina', True),
    ('/home/common/engine-perf', False), ('/home/pakar/igor/tamara', False), ('/home/pakar/igor/remlabx', False), ('/home/pakar/remlab-wtx/a', False),
    ('/home/x/remlab', False), ('/', False),
    ('', None), (None, None), ('relative/path', None), (5, None),
])
def test_papka_remlab(cwd, da):
    assert okna_imena.papka_remlab(cwd) is da
    assert U.papka_remlab(cwd) is da                                                # копия узла решает так же


@pytest.mark.parametrize('sessiya, okno, cwd, da', [
    ('рабочие', 'engine рабочий', '/home/common/engine-perf', False),               # беда 28.12: окно сессии рабочих, но чужой проект
    ('рабочие', 'engine рабочий 2', '/home/common/engine-perf', False),
    ('рабочие', 'r12', '/home/pakar/igor/remlab', True),
    ('rabochie', 'rab2', '/home/pakar/remlab-wt/r12-x', True),
    ('work', 'remlab-a1', '/home/common/engine-perf', False),                       # имя remlab-…, но папка чужая — не рабочий
    ('work', 'remlab-a1', '/home/pakar/igor/remlab', True),
    ('рабочие', 'engine рабочий', None, True),                                      # папка не прочитана — как раньше
    ('work', 'claude', '/home/pakar/igor/remlab', False),                           # имя не рабочего — как раньше
    ('рабочие', 'sovetnik-remlab', '/home/pakar/igor/remlab', False),
])
def test_okno_rabochego_s_papkoj(sessiya, okno, cwd, da):
    assert okna_imena.okno_rabochego(sessiya, okno, cwd) is da
    assert U.okno_rabochego(sessiya, okno, cwd) is da


def test_staryj_vyzov_bez_papki_prezhnij():
    assert okna_imena.okno_rabochego('рабочие', 'r12') is True and okna_imena.okno_rabochego('work', 'claude') is False


def test_kopiya_papok_v_uzle_ravna_okna_imena():
    assert (tuple(U.KORNI_REMLAB), U.PREFIKS_KOPIJ) == (tuple(okna_imena.KORNI_REMLAB), okna_imena.PREFIKS_KOPIJ)


TMUX = ('#!/bin/sh\ncase "$1" in list-panes) printf "%%5\\tрабочие\\tr12\\n%%6\\tрабочие\\tengine рабочий\\n%%7\\tрабочие\\tengine рабочий 2\\n%%8\\tрабочие\\tr13\\n";; '
        'capture-pane) echo "✻ (esc to interrupt)";; esac\n')


def test_uzel_chuzhie_okna_ne_rabochie(tmp_path):
    """Узел: окно с папкой /home/common/engine-perf не попадает в «okna»; remlab и копия git — попадают; папка не записана — попадает с пометкой."""
    dom, env = uzel_dom(tmp_path, TMUX)
    for panel, sid, cwd in (('рабочие:@5.%5', 'a', '/home/pakar/igor/remlab'), ('рабочие:@6.%6', 'b', '/home/common/engine-perf'),
                            ('рабочие:@7.%7', 'c', None), ('рабочие:@8.%8', 'd', '/home/pakar/remlab-wt/r13-x')):
        d = dict(pid=os.getpid(), tmux=panel, sessionId=sid, status='busy', statusUpdatedAt=1)
        if cwd:
            d['cwd'] = cwd
        (dom / '.claude' / 'sessions' / f'{sid}.json').write_text(json.dumps(d), encoding='utf-8')
    r = zapusk_uzla(env, {})
    assert r.returncode == 0, r.stderr
    okna = {w['okno']: w for w in json.loads(r.stdout)['okna']}
    assert sorted(okna) == ['engine рабочий 2', 'r12', 'r13']                       # engine рабочий (чужая папка) — мимо
    assert 'pometka' not in okna['r12'] and 'pometka' not in okna['r13']
    assert 'не прочитана' in okna['engine рабочий 2']['pometka']                    # без папки — как раньше, но с пометкой


def test_okna_bash_chuzhaya_papka_mimo(tmp_path):
    """Строка OKNA (таблица workers): пятое поле — папка панели; чужая — мимо, remlab/копия/пусто — считаются."""
    b = tmp_path / 'bin'
    b.mkdir()
    (b / 'tmux').write_text('#!/bin/sh\ncase "$1" in list-windows) printf "рабочие|1|r12|101|/home/pakar/igor/remlab\\nрабочие|2|engine рабочий|102|/home/common/engine-perf\\n'
                            'рабочие|3|r13|103|/home/pakar/remlab-wt/r13-x\\nрабочие|4|c5|104|\\nwork|1|remlab-a1|105|/home/algor/other\\n'
                            'рабочие|5|r14|106|/home/pakar/igor/remlab-a1-krestovina\\n";; capture-pane) echo "esc to interrupt";; esac\n', encoding='utf-8')
    (b / 'ps').write_text('#!/bin/sh\necho claude\n', encoding='utf-8')
    for f in ('tmux', 'ps'):
        os.chmod(b / f, 0o755)
    env = dict(os.environ, PATH=f'{b}:{os.environ["PATH"]}')
    r = subprocess.run(['sh', '-c', nab.OKNA], capture_output=True, text=True, timeout=30, env=env)
    assert r.stdout.split('\n')[:-1] == ['рабочий r12', 'рабочий r13', 'рабочий c5', 'рабочий r14']
