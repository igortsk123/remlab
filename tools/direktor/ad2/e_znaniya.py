#!/usr/bin/env python3
"""AD2 · E: ЗНАНИЯ — блокнот → таблица knowledge этапа 3 (I08) и репетиция свода (T-20261217-ai-director-2 E; kit/stage08).

1. `predlozhit` — каждая запись блокнота («- ГГГГ-ММ-ДД ЧЧ:ММ — …») основной копии и НЕДОСТАВЛЕННЫЕ записи копий рабочих
   (дописаны поверх последнего коммита копии, в основном блокноте их нет) → knowledge resolution=proposed. ID устойчивый —
   хеш текста записи; повторная доставка того же текста ничего не меняет, тот же ID с другим источником — отказ (как offer комплекта).
2. `reshit` — исход I08 по одному ID (merged/duplicate — только с коммитом-предком HEAD и якорем в файле; rejected — с причиной),
   как resolve в check_memory.py; финальный исход не переписывается.
3. `repeticiya` — check_memory.run комплекта (E21 один корень и один журнал; E22 параллельная доставка, обрыв между блокнотом и базой,
   коллизия ID, срез, поздняя запись, восстановление после коммита до квитанции) на ВРЕМЕННОЙ копии с СЕГОДНЯШНИМ блокнотом.
   Отличие от комплекта одно: условие среза 17.12 «ровно 4 записи, последняя — свод выполнен» заменено на «три открытых дела
   комплекта на месте» (как import_tekushchee): блокнот после свода другой, критерии E21/E22 те же. Проект, банк и базу не трогает.

    python e_znaniya.py predlozhit БАЗА БЛОКНОТ [--kopii список.tsv]      список.tsv: «копия<TAB>строка» (счёт недоставленного)
    python e_znaniya.py repeticiya БЛОКНОТ
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import store  # noqa: E402
from import_tekushchee import ZAMETKI, dela_bloknota  # noqa: E402

ZAPIS = re.compile(r'^- 20\d\d-\d\d-\d\d ')
KUDA = '.memory_bank (свод P-074)'


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


ZAPRET = '/.claude/'    # копии агентов внутри .claude/ — вне границы рабочих (не читать); 17.12 обход их задел — защита


def nedostavlennoe(repo):
    """Записи, дописанные в копиях git поверх их последнего коммита и отсутствующие в основном блокноте. Копии в .claude/ — мимо.
    → [(копия, запись)]"""
    put = '.memory_bank/_intake/session-scratch.md'
    git = lambda *a, cwd=repo: subprocess.run(['git', *a], cwd=cwd, capture_output=True, text=True).stdout  # noqa: E731
    osn = set(Path(repo, put).read_text(encoding='utf-8').splitlines())
    out = []
    for line in git('worktree', 'list', '--porcelain').splitlines():
        if not line.startswith('worktree '):
            continue
        w = line[9:]
        if ZAPRET in w + '/' or os.path.realpath(w) == os.path.realpath(repo) or not os.path.isfile(os.path.join(w, put)):
            continue
        for z in git('diff', '-U0', '--', put, cwd=w).splitlines():
            if z.startswith('+- ') and z[1:] not in osn and ZAPIS.match(z[1:]):
                out.append((w, z[1:]))
    return out


def predlozhit(db, bloknot, kopii=None):
    """→ {'novyh': N, 'uzhe': M, 'iz_kopiy': K}. Одна транзакция."""
    zapisi = [(str(bloknot), z) for z in Path(bloknot).read_text(encoding='utf-8').splitlines() if ZAPIS.match(z)]
    if kopii:
        for line in Path(kopii).read_text(encoding='utf-8').splitlines():
            w, _, z = line.partition('\t')
            require(ZAPRET not in w + '/', f'копия внутри .claude/ — вне границы: {w}')
            if ZAPIS.match(z):
                zapisi.append((w + '/.memory_bank/_intake/session-scratch.md (не доставлено)', z))
    novyh = uzhe = iz_kopiy = 0
    with store.tx(db) as c:
        for src, z in zapisi:
            key = 'scr-' + store.sha(z)[:16]
            fields = (key, src, store.sha(z), 'zametka', KUDA)
            row = c.execute('SELECT id,source,artifact_version,kind,destination FROM knowledge WHERE id=?', (key,)).fetchone()
            if row:
                if row[2] != fields[2]:
                    raise ValueError(f'ID collision {key}')
                uzhe += 1                                     # тот же текст из другой копии — одна запись, источник первый
                continue
            c.execute("INSERT INTO knowledge VALUES(?,?,?,?,?,NULL,'proposed')", fields)
            store.audit(c, 'knowledge.received', key, source=src)
            novyh += 1
            iz_kopiy += '(не доставлено)' in src
    return dict(novyh=novyh, uzhe=uzhe, iz_kopiy=iz_kopiy, vsego=len(zapisi))


def reshit(db, repo, key, state, reason, *, revision=None, anchor=None, target=None):
    """Исход I08 (resolve check_memory.py): merged/duplicate — коммит-предок HEAD и якорь в файле target."""
    require(state in ('merged', 'duplicate', 'rejected') and reason, 'исход и причина обязательны')
    git = lambda *a: subprocess.check_output(['git', *a], cwd=repo, text=True).strip()  # noqa: E731
    if state in ('merged', 'duplicate'):
        require(revision and anchor and target and git('rev-parse', '--verify', revision + '^{commit}') == revision, 'revision')
        subprocess.run(['git', 'merge-base', '--is-ancestor', revision, 'HEAD'], cwd=repo, check=True)
        require(anchor in git('show', revision + ':' + target).splitlines(), 'anchor')
    with store.tx(db) as c:
        prev = c.execute('SELECT resolution,git_revision FROM knowledge WHERE id=?', (key,)).fetchone()
        require(prev, 'нет такого ID')
        if prev == (state, revision):
            return
        require(prev == ('proposed', None), 'final decision')
        c.execute('UPDATE knowledge SET resolution=?,git_revision=? WHERE id=?', (state, revision, key))
        store.audit(c, 'knowledge.' + state, key, reason=reason, anchor=anchor, revision=revision)


PROVERKA = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'memory-health.mjs'))   # штатная проверка памяти


def repeticiya(bloknot, glavnye=None):
    """check_memory.run комплекта на временной копии с сегодняшним блокнотом. → строки итога.
    Три открытых дела комплекта: каждое в блокноте или с проверенным назначением (glavnye-zadachi.txt / git) — иначе отказ."""
    original = Path(bloknot).read_bytes()
    dela = dela_bloknota(original.decode(), Path(glavnye).read_text(encoding='utf-8') if glavnye else '')
    require(all(dela.values()), 'три открытых дела комплекта не на месте и без назначения: ' + ', '.join(k for k, v in dela.items() if not v))
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        repo = work / 'demo'
        bank = repo / '.memory_bank'
        core = bank / 'core'
        core.mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_TERMINAL_PROMPT='0')

        def git(*args, cwd=repo):
            return subprocess.check_output(['git', '-c', 'user.name=Demo', '-c', 'user.email=demo@example.invalid',
                                            '-c', 'core.hooksPath=' + str(work / 'no-hooks'), *args], cwd=cwd, env=env, text=True).strip()
        git('init', '-q', '--template=')
        journal = '.memory_bank/changelog/verify-log.tsv'
        scratch = bank / '_intake/session-scratch.md'
        scratch.parent.mkdir()
        scratch.write_bytes(original)
        for cwd in (repo, core, core):                             # штатная команда /memory-check, из корня и из core, с повтором
            subprocess.run(['node', PROVERKA, '--log-verify', 'core/demo.md', '--claims', '1', '--mismatch', '0', '--fixed', '0', '--reason', 'rotation'],
                           cwd=cwd, env=env, check=True, capture_output=True)
        zhurnaly = [str(x.relative_to(repo)) for x in repo.rglob('verify-log.tsv')]
        zapisej = [x for x in (repo / journal).read_text().splitlines() if '\tcore/demo.md\t' in x] if (repo / journal).is_file() else []
        e21 = zhurnaly == [journal] and len(zapisej) == 1
        out.append(f"E21 {'PASS' if e21 else 'FAIL'}: журналы {zhurnaly}, записей проверки {len(zapisej)}")
        db = work / 'shadow.db'
        store.init(db)
        target = '.memory_bank/core/demo.md'

        def offer(key, version='build1'):
            fields = (key, 'report/' + key, version, 'observation', target)
            with store.tx(db) as c:
                row = c.execute('SELECT id,source,artifact_version,kind,destination FROM knowledge WHERE id=?', (key,)).fetchone()
                if row:
                    if row != fields: raise ValueError('ID collision')
                    return
                c.execute("INSERT INTO knowledge VALUES(?,?,?,?,?,NULL,'proposed')", fields)
                store.audit(c, 'demo.received', key)

        def states():
            with store.tx(db, read=True) as c:
                return dict(c.execute('SELECT id,resolution FROM knowledge'))

        def deliver(key, version='build1', interrupt=False):
            line = f'- demo [{key}] {version}'
            match = [s for s in scratch.read_text().splitlines() if s.startswith(f'- demo [{key}] ')]
            if match and match != [line]: raise ValueError('ID collision')
            if not match:
                with scratch.open('a', encoding='utf8') as f: f.write('\n' + line + '\n')
            if not interrupt: offer(key, version)
        deliver('A', interrupt=True)
        require(not states(), 'false receipt')
        deliver('A')
        deliver('A')
        try: deliver('A', 'build2')
        except ValueError: pass
        else: raise RuntimeError('collision missed')
        gate = Barrier(2)

        def worker(key):
            gate.wait(timeout=10)
            offer(key)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(worker, ['B', 'C']))
        for key in ['B', 'C', 'D']: deliver(key)
        frozen = set(states())
        deliver('E')
        require(frozen == set('ABCD'), 'cut')

        def resolve(key, state, reason, revision=None, anchor=None):
            require(key in frozen and reason, 'outside snapshot or missing reason')
            if state in ('merged', 'duplicate'):
                require(revision and anchor and git('rev-parse', '--verify', revision + '^{commit}') == revision, 'revision')
                git('merge-base', '--is-ancestor', revision, 'HEAD')
                require(anchor in git('show', revision + ':' + target).splitlines(), 'anchor')
            with store.tx(db) as c:
                prev = c.execute('SELECT resolution,git_revision FROM knowledge WHERE id=?', (key,)).fetchone()
                if prev == (state, revision): return
                require(prev == ('proposed', None), 'final decision')
                c.execute('UPDATE knowledge SET resolution=?,git_revision=? WHERE id=?', (state, revision, key))
                store.audit(c, 'demo.' + state, key, reason=reason, anchor=anchor, revision=revision)
        anchor = 'Demo build1: verified example A'
        (repo / target).write_text(anchor + '\n')
        git('add', '--', target)
        git('commit', '-qm', 'I08 [A]')
        require(states()['A'] == 'proposed', 'premature closure')
        rev = git('log', '-1', '--format=%H', '--fixed-strings', '--grep=I08 [A]', '--', target)
        for _ in range(2): resolve('A', 'merged', 'demo proof', rev, anchor)
        try: resolve('B', 'duplicate', 'same scope', rev, 'missing')
        except RuntimeError as e: require(str(e) == 'anchor', 'unexpected refusal')
        else: raise RuntimeError('false duplicate')
        resolve('B', 'duplicate', 'same scope', rev, anchor)
        resolve('C', 'rejected', 'counterexample in demo report C')
        require(states() == dict(A='merged', B='duplicate', C='rejected', D='proposed', E='proposed'), 'lost item')
        require(git('rev-list', '--count', 'HEAD') == '1', 'extra commit')
        with store.tx(db, read=True) as c:
            require(c.execute("SELECT count(*) FROM history WHERE kind='demo.merged'").fetchone() == (1,), 'replayed')
        require(scratch.read_bytes().startswith(original) and all(scratch.read_text().count(f'- demo [{k}] ') == 1 for k in 'ABCDE'),
                'scratch lost')
        zap = len([z for z in original.decode().splitlines() if ZAPIS.match(z)])
        out.append(f'E22 PASS: {zap} записей сегодняшнего блокнота сохранены побайтно, 3 дела комплекта: {dela}, 4 в срезе, '
                   f'1 поздняя, 1 коммит Git {states()}')
    return out


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('predlozhit'); p.add_argument('db'); p.add_argument('bloknot'); p.add_argument('--kopii')
    r = sub.add_parser('repeticiya'); r.add_argument('bloknot')
    x = a.parse_args()
    if x.cmd == 'predlozhit':
        print(predlozhit(x.db, x.bloknot, x.kopii))
    else:
        print('\n'.join(repeticiya(x.bloknot)))
