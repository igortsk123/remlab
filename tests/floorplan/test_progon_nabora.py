"""Прогон набора очередями (T-20261207-22, владелец TG 4150/4152/4153): чтение не ждёт полного пути, пачка собирается по N или T, упавший лист повторяется в своей очереди,
Salad зовётся заглушкой. Модель, сеть и Salad не зовутся: вместо чтения и пачки — подставные скрипты, репозиторий — временный."""
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ETAZHI = ROOT / 'tools' / 'floorplan' / 'etazhi'
sys.path.insert(0, str(ETAZHI))
import progon_nabora as PN  # noqa: E402
import progon_salad as PS  # noqa: E402

BYSTRO = {'opros_s': 0.05, 'pauza_max_s': 0.2}

# чтение: ответ агента — два файла в opus/; лист из FAIL_ONCE падает первый раз, из FAIL_ALWAYS — всегда, из LIMIT_ONCE — первый раз отвечает «позже»
CHITALKA = '''
import json, os, sys
from pathlib import Path
a = sys.argv
wd = Path(a[a.index('--workdir') + 1])
n = wd.name
with open(os.environ['ZHURNAL'], 'a') as f:
    f.write('chtenie %s %s\\n' % (n, ' '.join(x for x in a if x == '--no-slot')))
def pervyj(vid):
    m = wd / ('byl-' + vid)
    if m.exists():
        return False
    m.write_text('')
    return True
if n in os.environ.get('FAIL_ALWAYS', '').split(',') or (n in os.environ.get('FAIL_ONCE', '').split(',') and pervyj('sboj')):
    sys.exit(1)
if n in os.environ.get('LIMIT_ONCE', '').split(',') and pervyj('limit'):
    (wd / 'error.json').write_text(json.dumps({'code': 'later', 'retryable': True, 'retryAfterSec': 1, 'detail': 'лимит'}))
    sys.exit(3)
o = wd / 'etazhi' / 'run' / 'try-x' / 'opus'
o.mkdir(parents=True)
(o / 'plan-clean.json').write_text('{}')
(o / 'guard.json').write_text('{}')
sys.exit(3)
'''

# пачка: ZHDAT_CHTENIE — не отвечает, пока не прочитаны ВСЕ листы (чтение, ждущее пачку, повесило бы прогон); FAIL_BATCH_ONCE — лист падает в первой своей пачке
SALAD = '''
import json, os, sys, time
from pathlib import Path
p = json.loads(Path(sys.argv[-1]).read_text())           # путь пачки — последним, как у настоящей команды
d, progon = Path(p['papka']), Path(p['progon'])
names = [x['name'] for x in p['listy']]
with open(os.environ['ZHURNAL'], 'a') as f:
    f.write('pachka %s groups=%d cap=%s\\n' % (','.join(names), p['groups'], p['cap']))
need = int(os.environ.get('ZHDAT_CHTENIE', '0'))
t0 = time.time()
while need and len(list((progon / 'ocheredi/1-chtenie/vyhod').glob('*.json'))) < need:
    if time.time() - t0 > 30:
        sys.exit(9)
    time.sleep(0.05)
if os.environ.get('NE_POGASHENO'):
    (d / 'itog.json').write_text(json.dumps({'ne_zapustilas': 'отчёта нет', 'ne_pogasheno': 'rc=4'}))
    sys.exit(1)
itog = {'usd': float(os.environ.get('USD', '0.01')), 'listy': {}}
for n in names:
    m = progon / ('byl-pachka-' + n)
    if n in os.environ.get('FAIL_BATCH_ONCE', '').split(',') and not m.exists():
        m.write_text('')
        itog['listy'][n] = {'ok': False, 'prichina': 'машина умерла'}
        continue
    r = progon / 'rezultat' / d.name / n
    r.mkdir(parents=True)
    (r / 'result.json').write_text(json.dumps({'flags': ['f-' + n]}))
    itog['listy'][n] = {'ok': True, 'papka': str(r)}
(d / 'itog.json').write_text(json.dumps(itog))
'''


@pytest.fixture
def stend(tmp_path, monkeypatch):
    for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR'):
        monkeypatch.delenv(k, raising=False)
    repo = tmp_path / 'repo'
    (repo / 'tools' / 'floorplan').mkdir(parents=True)
    (repo / 'tools' / 'floorplan' / 'a.py').write_text('A = 1\n')
    (repo / 'tools' / 'scout' / 'rules').mkdir(parents=True)
    (repo / PN.VTOROJ).write_text(json.dumps({'vtoroj_prohod': {'enabled': True, 'x': 1}}))
    g = ['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null']
    for c in (['init', '-q'], ['add', '-A'], ['commit', '-qm', 'x']):
        subprocess.run(g + c, check=True, capture_output=True)
    (tmp_path / 'chitalka.py').write_text(textwrap.dedent(CHITALKA))
    (tmp_path / 'salad.py').write_text(textwrap.dedent(SALAD))
    zhurnal = tmp_path / 'zhurnal.txt'
    monkeypatch.setenv('ZHURNAL', str(zhurnal))
    monkeypatch.setenv('PROGON_PRAVILA', json.dumps(BYSTRO))

    def nabor(n=5):
        stroki = ['name\tfile']
        for i in range(n):
            (tmp_path / ('l%d.jpg' % i)).write_bytes(b'list %d' % i)
            stroki.append('l%d\tl%d.jpg' % (i, i))
        p = tmp_path / 'nabor.tsv'
        p.write_text('\n'.join(stroki) + '\n')
        return p

    def argv(nab, *extra):
        return [str(tmp_path / 'progon'), '--nabor', str(nab), '--sha', 'HEAD', '--repo', str(repo), '--zapusk', '--potokov', '2', '--py', sys.executable,
                '--chitalka', str(tmp_path / 'chitalka.py'), '--salad', '%s %s' % (sys.executable, tmp_path / 'salad.py'), *extra]

    class S:
        pass
    s = S()
    s.tmp, s.progon, s.nabor, s.argv, s.repo = tmp_path, tmp_path / 'progon', nabor, argv, repo
    s.zhurnal = lambda vid: [x.split()[1:] for x in zhurnal.read_text().splitlines() if x.startswith(vid)] if zhurnal.exists() else []
    s.marki = lambda shag, chast: sorted(p.stem for p in (tmp_path / 'progon' / 'ocheredi' / shag / chast).glob('*.json'))
    return s


VSE = ['l0', 'l1', 'l2', 'l3', 'l4']


def test_chtenie_ne_zhdyot_polnogo_puti(stend, monkeypatch):
    monkeypatch.setenv('ZHDAT_CHTENIE', '5')                       # первая пачка стоит, пока не прочитаны все 5
    assert PN.main(stend.argv(stend.nabor(), '--pachka-n', '1')) == 0
    assert stend.marki('1-chtenie', 'vyhod') == VSE and stend.marki('2-polnyj', 'vyhod') == VSE
    assert 'готово 5' in (stend.progon / 'svodka.txt').read_text()
    assert 'f-l3' in (stend.progon / 'itog.tsv').read_text()
    assert all('--no-slot' in x for x in stend.zhurnal('chtenie'))       # чтение не встаёт в очередь тяжёлых


@pytest.mark.parametrize('zhdut,idet,ozhidanie', [
    ([], False, ''),
    ([('a', {'t': 1000})], True, ''),                                    # мало и недолго — копим
    ([('a', {'t': 1000}), ('b', {'t': 1000}), ('c', {'t': 1000})], True, 'набралось 3'),
    ([('a', {'t': 1000 - 16 * 60})], True, 'ждёт 16 мин'),
    ([('a', {'t': 1000})], False, 'чтение кончилось'),
])
def test_pora_po_n_ili_t(zhdut, idet, ozhidanie):
    assert PN.pora(zhdut, 1000, 3, 15, idet) == ozhidanie


def test_pachki_po_n_i_ostatok(stend, monkeypatch):
    nab = stend.nabor()
    assert PN.main(stend.argv(nab, '--shagi', 'chtenie')) == 0
    assert not stend.zhurnal('pachka')
    assert PN.main(stend.argv(nab, '--shagi', 'polnyj,svodka', '--pachka-n', '2')) == 0      # прочитанное копилось на диске — разгребает отдельный запуск
    razmery = [len(x[0].split(',')) for x in stend.zhurnal('pachka')]
    assert razmery == [5]                                                                    # всё накопленное одной пачкой (до pachka_max)
    assert len(stend.zhurnal('chtenie')) == 5


def test_pachka_po_t_poka_chtenie_idet(stend):
    nab = stend.nabor(2)
    assert PN.main(stend.argv(nab, '--shagi', 'chtenie')) == 0
    P = PN.Progon(stend.progon, dict(json.loads(PN.PRAVILA.read_text()), **BYSTRO))
    zamok = P.zamok('chtenie')                                                               # «чтение ещё идёт»
    pr = subprocess.Popen([sys.executable, str(ETAZHI / 'progon_nabora.py'), *stend.argv(nab, '--shagi', 'polnyj', '--pachka-n', '10', '--pachka-min', '0.02')])
    try:
        t0 = time.time()
        while not stend.zhurnal('pachka') and time.time() - t0 < 30:
            time.sleep(0.05)
        assert stend.zhurnal('pachka') and pr.poll() is None                                 # пачка ушла по T, шаг ждёт новых листов
    finally:
        zamok.close()
        assert pr.wait(timeout=30) == 0


def test_upavshij_list_povtoryaetsya_v_svoej_ocheredi(stend, monkeypatch):
    monkeypatch.setenv('FAIL_ONCE', 'l1')
    monkeypatch.setenv('FAIL_ALWAYS', 'l2')
    monkeypatch.setenv('LIMIT_ONCE', 'l4')
    monkeypatch.setenv('FAIL_BATCH_ONCE', 'l3')
    assert PN.main(stend.argv(stend.nabor())) == 1
    chitali = [x[0] for x in stend.zhurnal('chtenie')]
    assert chitali.count('l1') == 2 and chitali.count('l2') == 2 and chitali.count('l4') == 2 and chitali.count('l0') == 1 and chitali.count('l3') == 1
    assert stend.marki('1-chtenie', 'sboj') == ['l2']
    assert stend.marki('2-polnyj', 'vyhod') == ['l0', 'l1', 'l3', 'l4']
    assert sum('l3' in x[0].split(',') for x in stend.zhurnal('pachka')) == 2                  # повтор — следующей пачкой, чтение не повторяется
    assert json.loads((stend.progon / 'ocheredi/2-polnyj/vyhod/l3.json').read_text())['popytok'] == 1
    assert json.loads((stend.progon / 'ocheredi/2-polnyj/vyhod/l4.json').read_text())['popytok'] == 0
    assert 'не прошли 1' in (stend.progon / 'svodka.txt').read_text()


def test_povtornyj_zapusk_ne_chitaet_zanovo(stend):
    nab = stend.nabor()
    assert PN.main(stend.argv(nab)) == 0
    assert PN.main(stend.argv(nab)) == 0
    assert len(stend.zhurnal('chtenie')) == 5 and len(stend.zhurnal('pachka')) >= 1
    assert sum(len(x[0].split(',')) for x in stend.zhurnal('pachka')) == 5


def test_potolok_progona_ostanavlivaet_pachki(stend, monkeypatch):
    nab = stend.nabor()
    assert PN.main(stend.argv(nab, '--shagi', 'chtenie')) == 0
    monkeypatch.setenv('USD', '0.2')
    monkeypatch.setenv('FAIL_BATCH_ONCE', 'l0')                                              # нужна вторая пачка, а денег на неё уже нет
    assert PN.main(stend.argv(nab, '--shagi', 'polnyj', '--cap-pachka', '0.2', '--cap-vsego', '0.3')) == 1
    assert len(stend.zhurnal('pachka')) == 1
    assert 'выше потолка прогона' in (stend.progon / 'hod.txt').read_text()


def test_stop_mashin_ne_podtverzhdyon_novyh_pachek_net(stend, monkeypatch):
    nab = stend.nabor()
    assert PN.main(stend.argv(nab, '--shagi', 'chtenie')) == 0
    monkeypatch.setenv('NE_POGASHENO', '1')
    assert PN.main(stend.argv(nab, '--shagi', 'polnyj', '--cap-pachka', '0.2')) == 4
    assert len(stend.zhurnal('pachka')) == 1
    assert stend.marki('2-polnyj', 'vhod') == VSE                                       # листы не виноваты — ждут
    assert PN.potracheno(PN.Progon(stend.progon, {})) == 0.2                                  # расход неизвестен — считаем по потолку пачки


def test_sboj_v_potoke_chteniya_ne_tihij(stend, monkeypatch):
    def slomano(*a):
        raise OSError('диск')
    monkeypatch.setattr(PN, 'komanda_chteniya', slomano)
    assert PN.main(stend.argv(stend.nabor(2), '--shagi', 'chtenie')) == 1
    assert stend.marki('1-chtenie', 'sboj') == ['l0', 'l1']


def test_vtoroj_takoj_zhe_shag_otkazyvaet(stend):
    nab = stend.nabor()
    P = PN.Progon(stend.progon, {})
    zamok = P.zamok('chtenie')
    try:
        with pytest.raises(SystemExit, match='уже идёт'):
            PN.main(stend.argv(nab, '--shagi', 'chtenie'))
    finally:
        zamok.close()
    assert not stend.zhurnal('chtenie')


def test_komanda_pachki_s_klyuchom_posle_fajla(stend):
    """паспорт не принимает любое слово команды за файл (нашла проба на 5 листах)."""
    nab = stend.nabor(1)
    argv = stend.argv(nab)
    argv[argv.index('--salad') + 1] += ' klyuch'
    assert PN.main(argv) == 0


def test_drugoj_nabor_v_toj_zhe_papke_otkaz(stend):
    nab = stend.nabor(3)
    assert PN.main(stend.argv(nab, '--shagi', 'chtenie')) == 0
    (stend.tmp / 'l0.jpg').write_bytes(b'drugoj list')
    with pytest.raises(SystemExit, match='паспорт'):
        PN.main(stend.argv(nab, '--shagi', 'chtenie'))


def test_suhoj_i_storozhi(stend, capsys):
    nab = stend.nabor()
    a = [x for x in stend.argv(nab) if x != '--zapusk']
    assert PN.main(a) == 0 and 'СУХОЙ' in capsys.readouterr().out and not stend.progon.exists()
    with pytest.raises(SystemExit, match='от 1 до 10'):
        PN.main(stend.argv(nab, '--groups', '11'))
    with pytest.raises(SystemExit, match='слово владельца'):
        PN.main(stend.argv(stend.nabor(50)))


def test_zadanie_salad_i_sbor_itoga(stend):
    """настоящий `progon_salad` с подменой внешних команд: задание годно для salad_recount, эталон считается один раз на прогон, платная команда — с потолком и --apply."""
    nab = stend.nabor(2)
    assert PN.main(stend.argv(nab, '--shagi', 'chtenie')) == 0
    wt = stend.progon / 'wt'
    sha = PN.git(wt, 'rev-parse', 'HEAD')
    (wt / 'tools/floorplan/a.py').write_text('A = 2\n')                                       # накладка (ключ цепочки) едет на машину
    komandy = []

    def podmena(cmd, **kw):
        komandy.append(cmd)
        class R:
            returncode, stdout, stderr = 0, '', ''
        if 'progon-etalon' in cmd:
            spec = json.loads((d / 'spec.json').read_text())
            k = Path(spec['jobs'][0]['outputs'][0])
            k.mkdir(parents=True)
            (k / 'rezultat.json').write_text('{}')
        elif '--apply' in cmd:
            out, spec = Path(cmd[cmd.index('--out') + 1]), json.loads((d / 'spec.json').read_text())
            got = out / spec['jobs'][1]['outputs'][0].lstrip('/')
            got.mkdir(parents=True)
            (got / 'result.json').write_text('{}')
            (out / 'summary.json').write_text(json.dumps({'usd': 0.004, 'done': 2, 'unverified_stop': [], 'jobs': {
                spec['jobs'][0]['id']: {'status': 'done'}, spec['jobs'][1]['id']: {'status': 'done'}}}))
        return R()

    for k in ('001', '002'):
        d = stend.progon / 'pachki' / k
        d.mkdir(parents=True)
        listy = [{'name': n, 'workdir': str(stend.progon / 'rab' / n), 'input': str(stend.tmp / (n + '.jpg')), 'mime': 'image/jpeg', 'listing': '', 'job_id': 'pc-pn-' + n}
                 for n in ('l0', 'l1')]
        pj = d / 'pachka.json'
        pj.write_text(json.dumps({'papka': str(d), 'progon': str(stend.progon), 'repo': str(stend.repo), 'kod': str(wt), 'sha': sha, 'snimok': '', 'cap': 0.2,
                                  'groups': 5, 'image': 'img@sha256:0', 'max_min': 45, 'listy': listy}))
        assert PS.main([str(pj)], run=podmena) == 0
        itog = json.loads((d / 'itog.json').read_text())
        assert itog['usd'] == 0.004 and itog['listy']['l0']['ok'] and itog['listy']['l1'] == {'ok': False, 'ne_schitalsya': True}
        assert (Path(itog['listy']['l0']['papka']) / 'result.json').is_file()
        spec = json.loads((d / 'spec.json').read_text())
        assert spec['control'] == 'kontrol__l0' and [j['id'] for j in spec['jobs']] == ['kontrol__l0', 'pachka__l0', 'pachka__l1']
        assert any(f.endswith('nakladka/tools/floorplan/a.py') for f in spec['common_files'])
        vt = [f for f in spec['common_files'] if f.endswith('nakladka/' + str(PN.VTOROJ))]
        assert vt and json.loads(Path(vt[0]).read_text())['vtoroj_prohod'] == {'enabled': False, 'x': 1}   # на машину едет выключенный второй проход
        assert all(os.path.isfile(f) for f in spec['common_files']) and all(os.path.isfile(f) for j in spec['jobs'] for f in j['files'])
    (d / 'salad-out' / 'summary.json').rename(d / 'salad-out' / 'summary.prezhnij')
    (d / 'itog.json').rename(d / 'itog.prezhnij')
    assert PS.main([str(pj)], run=lambda cmd, **kw: type('R', (), {'returncode': 0, 'stdout': '', 'stderr': ''})()) == 1
    assert 'usd' not in json.loads((d / 'itog.json').read_text())                           # платная команда без отчёта — не «0 долл.»
    assert sum('progon-etalon' in c for c in komandy) == 1
    platnye = [c for c in komandy if '--apply' in c]
    assert len(platnye) == 2 and all(c[c.index('--cap') + 1] == '0.2' and c[c.index('--groups') + 1] == '2' for c in platnye)


def test_mashina_schitaet_bez_modeli(tmp_path):
    """`progon_runner.py` — то, что исполняется на машине: код кладётся по рецепту, задание идёт с --no-slot, `claude` и ключ шлюза нерабочие."""
    code = tmp_path / 'code' / 'tools' / 'floorplan'
    code.mkdir(parents=True)
    (code / 'try_etazhi.py').write_text(textwrap.dedent('''
        import json, os, sys
        from pathlib import Path
        a = sys.argv
        wd = Path(a[a.index('--workdir') + 1])
        o = wd / 'etazhi/run/try-x/opus'
        o.mkdir(parents=True, exist_ok=True)
        (o / 'plan-clean.json').write_text('{}')
        (wd / 'result.json').write_text(json.dumps({'flags': [os.environ['OPUS_AGENT_CLAUDE'], os.environ['VERCEL_AI_GATEWAY_KEY'], '--no-slot' in a, (wd / 'otvet').read_text()]}))
    '''))
    vhod = tmp_path / 'vhod'
    vhod.mkdir()
    (vhod / 'otvet').write_text('готовый ответ')
    (vhod / 'error.json').write_text('{}')
    r = {'base': str(tmp_path / 'base'), 'code_dir': str(tmp_path / 'code'), 'nakladka': {}, 'snimki': [], 'snap': '-',
         'listy': {'l0': {'vhod': str(vhod), 'input': 'x', 'mime': 'image/jpeg', 'listing': '', 'job_id': 'pc-pn-l0'}}}
    rp = tmp_path / 'recept.json'
    rp.write_text(json.dumps(r))
    env = dict(os.environ, VERCEL_AI_GATEWAY_KEY='nastoyashchij')
    for mode in ('pachka', 'kontrol'):
        subprocess.run([sys.executable, '-B', str(ETAZHI / 'progon_runner.py'), str(rp), 'l0', mode], check=True, env=env, capture_output=True)
    res = json.loads((tmp_path / 'base/vyh/pachka__l0/result.json').read_text())
    assert res['flags'] == ['/bin/false', 'net-modeli', True, 'готовый ответ']
    assert not (tmp_path / 'base/vyh/pachka__l0/error.json').exists()
    assert (tmp_path / 'base/vyh/kontrol__l0/rezultat.json').is_file() and (tmp_path / 'base/vyh/kontrol__l0/plan-clean.json').is_file()


def test_tolko_chtenie_podmenyaet_lish_polnyj_put(tmp_path):
    fp = tmp_path / 'tools' / 'floorplan'
    fp.mkdir(parents=True)
    (fp / 'try_polnyj.py').write_text("def step(ctx):\n    return 'прежний'\n")
    (fp / 'try_etazhi.py').write_text(
        "import try_polnyj\n"
        "def otvet_gotov(opus):\n    return opus == 'est'\n"
        "def main(argv):\n"
        "    class C: pass\n"
        "    c = C(); c.opus = argv[0]\n"
        "    print(try_polnyj.step(c))\n"
        "    return 0\n")
    skript = str(ETAZHI / 'progon_tolko_chtenie.py')
    run = lambda x: subprocess.run([sys.executable, '-B', skript, str(tmp_path), x], capture_output=True, text=True, check=True).stdout.strip()  # noqa: E731
    assert run('est').startswith('PROGON: только чтение') and run('net') == 'прежний'
