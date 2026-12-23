"""AD2 · одна задача целиком под одним номером (tools/direktor/ad2/poruchenie.py, аудит 16 п. 8): слова → выдача → «ПРИНЯЛ» → коммит →
тесты → приёмка → сводка с квитанцией. Настоящий временный git и настоящий pytest; получатель и рабочий — имитаторы.
Отказы: чужая сессия, нет слова владельца, занятый путь, старая/чужая строка ПРИНЯЛ, чужие файлы в коммите, красные тесты, грязная копия."""
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import OKNA, aktivnaya, at, dv, kvit, rep, s  # noqa: E402
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
import poruchenie as p  # noqa: E402

RAB = 'pakardev/рабочий p1'


def shapka(z):
    """Первая строка настоящего брифа (P-071): «[рабочий N машина] Z… · фаза» — выдача без неё отклоняется (poruchenie.proverit_poruchenie)."""
    return f'[рабочий p1 pakardev] {z} · проба\n'


def g(repo, *a):
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *a], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def mir1(tmp_path):
    akt, dom = aktivnaya(tmp_path)
    repo = tmp_path / 'repo'
    (repo / 'mod').mkdir(parents=True)
    (repo / 'mod/a.py').write_text('X = 1\n', encoding='utf-8')
    (repo / 'mod/test_a.py').write_text('import a\n\n\ndef test_a():\n    assert a.X == 2\n', encoding='utf-8')
    g(repo, 'init', '-q', '-b', 'main')
    g(repo, 'add', '-A')
    g(repo, 'commit', '-qm', 'baza')
    with s.tx(akt) as c:
        z = c.execute("SELECT r.task FROM routing r JOIN tasks t ON t.id=r.task LIMIT 1").fetchone()
        z = z[0] if z else c.execute("SELECT id FROM tasks WHERE id GLOB 'Z*' AND state='legacy' ORDER BY id LIMIT 1").fetchone()[0]
        mid = c.execute('SELECT mid FROM inbox GROUP BY mid HAVING count(*)=1 LIMIT 1').fetchone()[0]
        c.execute("INSERT INTO workers VALUES(?,'pakardev','рабочий p1',NULL,'available') ON CONFLICT(id) DO NOTHING", (RAB,))
    (tmp_path / 'brief.md').write_text(shapka(z) + 'ПЛАТНОЕ: нет\nсделать X = 2\n', encoding='utf-8')     # P-071: первая строка брифа — шапка с номером Z (п. 5 плана Z76)
    kw = dict(rabochij=RAB, brief=tmp_path / 'brief.md', baza=g(repo, 'rev-parse', 'HEAD'), puti=['mod'], hod=tmp_path / 'hod.txt', osnovanie='TG 1', platnoe='net')
    return akt, dom, repo, z, mid, kw


def stroka(hod, slovo, por, chto, sdvig=0):
    t = datetime.now(timezone.utc) + timedelta(minutes=sdvig)
    with open(hod, 'a', encoding='utf-8') as f:
        f.write(f'{t:%Y-%m-%d %H:%M} {slovo} {por} {chto}\n')


def pravka(repo, x, fajl='mod/a.py'):
    (repo / fajl).write_text(f'X = {x}\n', encoding='utf-8')
    g(repo, 'add', '-A')
    g(repo, 'commit', '-qm', f'X {x}')
    return g(repo, 'rev-parse', 'HEAD')


def test_vsya_cepochka(mir1, tmp_path):
    akt, dom, repo, z, mid, kw = mir1
    assert p.otkryt(akt, z, 'dir-A', [mid], 'X = 2, тест зелёный')['redakciya'] == 2
    do = rep.dump(akt)
    v = p.vydat(akt, z, 'dir-A', **kw)
    por, otp = v['poruchenie'], s.sha((tmp_path / 'brief.md').read_bytes())
    assert do != rep.dump(akt) and por in v['rabochemu'] and otp[:12] in v['rabochemu']
    # молчание, старая строка, чужой отпечаток — не подтверждение
    assert p.podtverdit(akt, por, 'dir-A')['podtverzhdeno'] is False
    stroka(kw['hod'], 'ПРИНЯЛ', por, otp[:12], sdvig=-30)
    stroka(kw['hod'], 'ПРИНЯЛ', por, 'f' * 12)
    assert p.podtverdit(akt, por, 'dir-A')['podtverzhdeno'] is False
    stroka(kw['hod'], 'ПРИНЯЛ', por, otp[:12])
    assert p.podtverdit(akt, por, 'dir-A')['sostoyanie'] == 'running'
    do = rep.dump(akt)
    assert p.podtverdit(akt, por, 'dir-A')['podtverzhdeno'] and rep.dump(akt) == do                     # повтор ничего не меняет
    # первая сдача красная → возврат и новая попытка; тот же SHA второй раз не берётся
    stroka(kw['hod'], 'СДАЛ', por, pravka(repo, 3))
    assert p.sdano(akt, por, 'dir-A', repo)['popytka'] == 1
    r = p.priyomka(akt, por, 'dir-A', repo, ['mod/test_a.py'], tmp_path / 'v1.txt')
    assert r['prinyato'] is False and '1 failed' in r['itog']
    with pytest.raises(s.Conflict, match='уже проверялся'):
        p.sdano(akt, por, 'dir-A', repo)
    sha = pravka(repo, 2)
    stroka(kw['hod'], 'СДАЛ', por, sha[:12])
    assert p.sdano(akt, por, 'dir-A', repo)['sha'] == sha
    (repo / 'musor').write_text('x', encoding='utf-8')
    with pytest.raises(s.Conflict, match='грязная'):
        p.priyomka(akt, por, 'dir-A', repo, ['mod/test_a.py'], tmp_path / 'v2.txt')
    os.replace(repo / 'musor', tmp_path / 'musor')
    with pytest.raises(s.Conflict, match='не действующая'):
        p.priyomka(akt, por, 'dir-B', repo, ['mod/test_a.py'], tmp_path / 'v2.txt')
    assert p.priyomka(akt, por, 'dir-A', repo, ['mod/test_a.py'], tmp_path / 'v2.txt')['prinyato']
    assert f'дерево: {sha}' in (tmp_path / 'v2.txt').read_text(encoding='utf-8')
    t = p.trassa(akt, z)
    assert t['sostoyanie'] == 'accepted' and t['ne_hvataet'] == ['uvedomlenie', 'уведомление подтверждено'] and not t['celaya']
    # уведомление: реестр 100 % → задача названа в сводке → квитанция бота
    with s.tx(akt) as c:
        b, raw = c.execute("SELECT batch,raw FROM legacy WHERE source='D03' AND ref=? ORDER BY rowid DESC LIMIT 1", (z,)).fetchone()
        f = raw.split('\t')
        f[3] = '100'
        rows = c.execute("SELECT line,ref,raw FROM legacy WHERE batch=? AND source='D03'", (b,)).fetchall()
        c.execute("INSERT INTO imports(digest,origin,stats) VALUES('gotov','test','{}')")
        c.executemany("INSERT INTO legacy VALUES('gotov','D03',?,?,?)", [(n, ref, '\t'.join(f) if ref == z else x) for n, ref, x in rows])
    vyp = dv.vydat(akt, 'dir-A', at('09:02'), tmp_path / 'vyp', okna=OKNA, koren=dom)
    assert f'✅ {z} · ' in open(vyp['fayl'], encoding='utf-8').read()
    assert p.trassa(akt, z)['ne_hvataet'] == ['уведомление подтверждено']                              # выдано, но не доставлено
    kvit(akt, vyp['vypusk'], '9001')
    t = p.trassa(akt, z)
    assert t['celaya'] and t['ne_hvataet'] == [] and {x[2] for x in t['sobytiya']} >= {'routing', 'poruchenie.vydano', 'poruchenie.vozvrat', 'accepted'}
    with s.tx(akt, True) as c:
        assert c.execute('SELECT count(*) FROM operations').fetchone()[0] == 1 and c.execute('SELECT count(*) FROM costs').fetchone()[0] == 0
        assert not c.execute('SELECT 1 FROM reservations WHERE released IS NULL').fetchone()


def test_otkazy_nichego_ne_pishut(mir1, tmp_path):
    akt, _, repo, z, mid, kw = mir1
    with s.tx(akt, True) as c:
        z2 = c.execute("SELECT id FROM tasks WHERE id GLOB 'Z*' AND id<>? AND state='legacy' LIMIT 1", (z,)).fetchone()[0]
    p.otkryt(akt, z, 'dir-A', [mid], 'к')
    do = rep.dump(akt)
    for f, chto in ((lambda: p.vydat(akt, z, 'dir-B', **kw), 'не действующая'), (lambda: p.vydat(akt, z2, 'dir-A', **kw), 'не ready'),
                    (lambda: p.vydat(akt, z, 'dir-A', **dict(kw, rabochij='algor/нет')), 'нет среди рабочих'),
                    (lambda: p.otkryt(akt, z2, 'dir-A', ['99999999'], 'к'), 'найдено 0'),
                    (lambda: p.vydat(akt, z, 'dir-A', **dict(kw, osnovanie=' ')), 'основание')):
        with pytest.raises(s.Conflict, match=chto):
            f()
    assert rep.dump(akt) == do
    por = p.vydat(akt, z, 'dir-A', **kw)['poruchenie']
    do = rep.dump(akt)
    with pytest.raises(Exception, match='UNIQUE|one_live'):                                            # живое назначение уже есть
        p.vydat(akt, z, 'dir-A', **kw)
    with pytest.raises(s.Conflict, match='не в работе'):                                               # сдача без подтверждения
        p.sdano(akt, por, 'dir-A', repo)
    assert rep.dump(akt) == do
    stroka(kw['hod'], 'ПРИНЯЛ', por, s.sha((tmp_path / 'brief.md').read_bytes())[:12])
    p.podtverdit(akt, por, 'dir-A')
    stroka(kw['hod'], 'СДАЛ', por, pravka(repo, 2, 'chuzhoj.py'))
    with pytest.raises(s.Conflict, match='не те файлы'):
        p.sdano(akt, por, 'dir-A', repo)
