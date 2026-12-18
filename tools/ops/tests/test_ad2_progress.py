"""AD2-5 · п. 1: прогресс по фактам (tools/direktor/ad2/progress.py). Временный git (SHA сдан / в main / на проде), ход рабочего,
режимы: тень — только журнал; предложение — файл; vkl — первые 2 обхода всё равно предложение, потом запись со сверкой sha
(подставной ssh гоняет тот же скрипт над локальной копией реестра); 100 — только по PASS; факт один раз; ручная правка не затирается."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import import_tekushchee as imp  # noqa: E402
import progress as pg  # noqa: E402
import resheniya as rs  # noqa: E402

REESTR = ('Z1\tНочь\tпокраска\t5\tp6\t1\t~/remlab-logs/T-20261218-a/brif.md\n'
          'Z2\tНочь\tсборка\t40\tp1\t2\t~/remlab-logs/T-20261218-b/brif.md\n'
          'Z3\tНочь\tготовая\t100\tp2\t3\t~/remlab-logs/T-20261218-c/brif.md\n'
          'Z4\tНочь\tпокрасить 100 товаров\t5\tp6\t4\t~/remlab-logs/T-20261218-a/brif.md\n')   # пакетная: SHA из хода не в счёт


@pytest.fixture
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_RESHENIYA', str(tmp_path / 'resheniya.jsonl'))
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    monkeypatch.setenv('AD2_PROGRESS_PREDL', str(tmp_path / 'predl.tsv'))
    repo = tmp_path / 'repo'
    repo.mkdir()
    g = lambda *a: subprocess.check_output(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *a], cwd=repo, text=True).strip()  # noqa: E731
    g('init', '-q'); (repo / 'f').write_text('0'); g('add', 'f'); g('commit', '-qm', '0')
    (repo / 'f').write_text('1'); g('commit', '-qam', '1'); v_main = g('rev-parse', 'HEAD')
    g('update-ref', 'refs/remotes/origin/main', v_main)
    g('checkout', '-qb', 'vetka'); (repo / 'f').write_text('2'); g('commit', '-qam', '2'); sdan = g('rev-parse', 'HEAD')
    dom = tmp_path / 'dom'
    for p, txt in (('T-20261218-a', f'[10:00] директор → p6: делай\n10:30 p6: готово, SHA {v_main[:10]}\n'),
                   ('T-20261218-b', f'11:00 p1: сдал ветку {sdan[:10]}\n11:30 p1: перевыпуск 63 из 100\n')):
        (dom / 'remlab-logs' / p).mkdir(parents=True)
        (dom / 'remlab-logs' / p / 'hod.txt').write_text(txt, encoding='utf-8')
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi.tsv').write_text(REESTR, encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    return dict(db=db, repo=str(repo), dom=str(dom), tmp=tmp_path, v_main=v_main)


def test_stupeni_i_ten(mir):
    r = pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod='', slot='s1')
    assert r['deystvie'] == 'ten' and sorted(r['resheniya']) == [('Z1', 5, 90, f"SHA {mir['v_main'][:9]} в origin/main"),
                                                                  ('Z2', 40, 80, r['resheniya'][1][3])]
    assert r['resheniya'][1][3].startswith('сдан SHA')                     # 80 > 63 из 100
    assert not os.path.exists(mir['tmp'] / 'predl.tsv')
    assert pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod='', slot='s2')['resheniya'] == []   # факт — один раз


def test_na_prode_i_100_tolko_pass(mir):
    r = pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod=mir['v_main'], slot='s1')
    z1 = [x for x in r['resheniya'] if x[0] == 'Z1'][0]
    assert z1[2] == 95 and all(x[2] < 100 for x in r['resheniya'])


def test_vkl_pervye_dva_obhoda_predlozhenie_potom_zapis(mir, monkeypatch):
    rs.vklyuchit(mir['db'], 'p1', 'vkl', 'проба', hod=None)
    algor = mir['tmp'] / 'algor'
    (algor / '.local/share/remlab').mkdir(parents=True)
    (algor / '.local/share/remlab/zadachi.tsv').write_text(REESTR, encoding='utf-8')

    def ssh(argv, input=None, **kw):
        cmd = argv[-1]
        env = dict(os.environ, HOME=str(algor))
        return subprocess.run(['bash', '-c', cmd], input=input, capture_output=True, env=env)
    r1 = pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod='', slot='s1', ssh_run=ssh)
    assert r1['deystvie'] == 'predlozhenie' and (mir['tmp'] / 'predl.tsv').read_text(encoding='utf-8').count('\n') == 2
    (mir['repo'] and None)
    hod = mir['dom'] + '/remlab-logs/T-20261218-b/hod.txt'
    with open(hod, 'a', encoding='utf-8') as f:
        f.write('12:00 p1: перевыпуск 85 из 100\n')
    r2 = pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod='', slot='s2', ssh_run=ssh)
    assert r2['deystvie'] == 'predlozhenie' and r2['resheniya'] == [('Z2', 40, 85, 'в ходе «85 из 100»')]
    with open(hod, 'a', encoding='utf-8') as f:
        f.write('12:30 p1: перевыпуск 93 из 100\n')
    r3 = pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod='', slot='s3', ssh_run=ssh)
    assert r3['deystvie'] == 'vkl' and r3['sdelano'] == 'ЗАПИСАНО'
    txt = (algor / '.local/share/remlab/zadachi.tsv').read_text(encoding='utf-8')
    assert 'Z2\tНочь\tсборка\t93\tp1' in txt and 'Z1\tНочь\tпокраска\t5\t' in txt   # Z1 уже предложен раньше — его факт не повторяется


def test_otkaz_esli_fajl_menyalsya(mir):
    calls = []

    def ssh(argv, input=None, **kw):
        calls.append(argv[-1])
        if argv[-1].startswith('cat'):
            return subprocess.CompletedProcess(argv, 0, b'old', b'')
        return subprocess.CompletedProcess(argv, 3, 'ОТКАЗ: файл менялся'.encode(), b'')
    assert pg.zapisat_na_algor([('Z2', 40, 90, 'f')], ssh) == 'ОТКАЗ: файл менялся'


def test_baza_ne_sdacha(tmp_path):
    """18.12 проба на живом ходе: SHA-база («LIVE fc53bf229», «worktree … на fc53bf229», «detached от …») дала Z32 5 → 90 — не сдача."""
    f = tmp_path / 'hod.txt'
    f.write_text('[14:31] p10: ПРОБА (LIVE fc53bf229). код = worktree /x на fc53bf229\n'
                 '18:19 p10: код 00053c9ec (worktree /x, detached от fc53bf229)\n', encoding='utf-8')
    assert pg.fakty_hoda(str(f))[0] is None
    f.write_text('11:00 p1: коммит 9ac63ed7b, база fc53bf229\n', encoding='utf-8')
    assert pg.fakty_hoda(str(f))[0] == '9ac63ed7b'
