#!/usr/bin/env python3
"""AD2 · НЕИЗМЕНЯЕМЫЙ ВЫПУСК (Z140, план Astra 26.12 (е)): сводка владельцу, сторож и будильник работают ОДНИМ кодом.

Повод — 26.12 09:16: сводку собирал ad2-obhod.sh из основной копии (код от 25.12 17:11), а будильник и сторож — из другой копии. Три компонента, три кода, и никто не видел.
Теперь код AD2 берётся только из выпуска — каталога, собранного из проверенного SHA, который после сборки не меняется:

  ~/.local/share/remlab/ad2-vypuski/<sha>/tools/direktor/…    весь tools/direktor коммита (AD2 + puls/kto/zhurnal_zadach, что AD2 берёт рядом) + MANIFEST.json
  ~/.local/share/remlab/ad2-vypuski/current -> <sha>          указатель: куда смотрят сводка, сторож, будильник и сверка (ln -sfn, но атомарно)

  vypusk.sh sobrat <sha> [--istochnik ПУТЬ] [--vetka origin/main]   собрать выпуск (SHA должен лежать в origin/main; иначе отказ). Уже собранный — только проверить.
  vypusk.sh pereklyuchit <sha|--nazad>                               переставить current (после проверки файлов по манифесту); --nazad — на прежний (current.prev)
  vypusk.sh status                                                   что в current, цел ли, какие выпуски лежат (лишние сверх 5 — их удаляет только директор)

MANIFEST.json — коммит, sha256 КАЖДОГО файла и признак «исполняемый», версия общей конфигурации (profile.json + схема db/001.sql). Номер выпуска (`id`) — sha256 этого
содержимого: два выпуска одного коммита с разным файлом различаются. Каталог после сборки — только для чтения; подмену файла находит проверка по манифесту (`proverit`).
Скрипт ничего не удаляет и не трогает службы: переключение указателя — единственное изменение, перезапуск процессов — дело директора по листу."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
from datetime import datetime, timezone

KOREN_VYPUSKOV = os.path.expanduser('~/.local/share/remlab/ad2-vypuski')
ISTOCHNIK = os.path.expanduser('~/igor/remlab')
VETKA = 'origin/main'
PAPKA_KODA = 'tools/direktor'
# Код ВНЕ tools/direktor, который AD2 грузит по пути от своего каталога (nablyudeniya: clore_api, salad_live → holder_registry, salad_ceiling → kit_driver → …; vykladka: ci_status → remlab_tmp; scenarii2: zhivoy).
# Без него выпуск «слепой»: сводка навсегда писала бы «нет данных Salad/Clore» (приёмка c6, Z140). Берём файлы верхнего уровня этих папок (kit_driver грузит соседей и по import, и по пути); список — в манифесте.
VNESHNIE_PAPKI = ('tools/ops', 'tools/scout/salad', 'tools/scout/clore')
VNESHNIE_FAJLY = ('tools/scout/remlab_tmp.py',)
VNESHNIE_RASSHIRENIYA = ('.py', '.sh')
KONFIG = ('tools/direktor/ad2/profile.json', 'tools/direktor/ad2/db/001.sql')       # «общая конфигурация» выпуска: профиль и схема базы
OSTAVLYAT = 5                                                                          # столько последних выпусков держим; лишние только называем — удаляет директор
RX_SHA = re.compile(r'^[0-9a-f]{40}$')
MANIFEST = 'MANIFEST.json'
PROPUSK = ('__pycache__',)


def boevoj_pod_pytest(p):
    """Как resheniya.boevoj_pod_pytest: тест не должен читать и писать боевые выпуски и состояние — путь обязан прийти переменной AD2_* (tmp_path)."""
    if os.environ.get('PYTEST_CURRENT_TEST') and os.path.abspath(p).startswith((os.path.expanduser('~/.local/state/remlab/'), os.path.expanduser('~/.local/share/remlab/'))):
        raise RuntimeError(f'тест обращается к боевому пути {p}: задай AD2_*-переменную или путь (tmp_path)')
    return p


def koren_vypuskov():
    return os.environ.get('AD2_VYPUSKI') or boevoj_pod_pytest(KOREN_VYPUSKOV)


def sostoyanie_papka():
    return os.environ.get('AD2_SOSTOYANIE') or boevoj_pod_pytest(os.path.expanduser('~/.local/state/remlab/ad2'))


def sha_fajla(put):
    h = hashlib.sha256()
    with open(put, 'rb') as f:
        for kusok in iter(lambda: f.read(1 << 20), b''):
            h.update(kusok)
    return h.hexdigest()


def skanirovat(koren):
    """Все файлы выпуска (кроме манифеста и кэша питона) → {относительный путь: [sha256, 'x' | '-']}; ссылки и особые файлы — ошибка: в выпуске их быть не должно."""
    out = {}
    for dp, dn, fn in os.walk(koren):
        dn[:] = sorted(d for d in dn if d not in PROPUSK)
        for f in sorted(fn):
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, koren)
            if rel == MANIFEST or f.endswith('.pyc'):
                continue
            if os.path.islink(p) or not os.path.isfile(p):
                out[rel] = ['NE-FAJL', '-']
                continue
            out[rel] = [sha_fajla(p), 'x' if os.stat(p).st_mode & 0o111 else '-']
    return out


def versiya_konfiga(fajly):
    h = hashlib.sha256()
    for k in KONFIG:
        h.update(k.encode() + b'\0' + (fajly.get(k) or ['-'])[0].encode() + b'\0')
    return h.hexdigest()[:12]


def id_vypuska(kommit, fajly):
    """Номер выпуска — по содержимому: коммит + версия конфигурации + sha256 и признак исполняемости каждого файла."""
    tela = json.dumps(dict(kommit=kommit, konfig=versiya_konfiga(fajly), fajly=fajly), sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(tela.encode('utf-8')).hexdigest()


def sostavit_manifest(koren, kommit, iz_vetki=None, sobran=None):
    fajly = skanirovat(koren)
    return dict(format=1, id=id_vypuska(kommit, fajly), kommit=kommit, konfig=dict(versiya=versiya_konfiga(fajly), fajly=list(KONFIG)),
                iz_vetki=iz_vetki, sobran=sobran or datetime.now(timezone.utc).isoformat(timespec='seconds'), fajly=fajly,
                vneshnie=sorted(k for k in fajly if not k.startswith(PAPKA_KODA + '/')))


def chitat_manifest(koren):
    with open(os.path.join(koren, MANIFEST), encoding='utf-8') as f:
        return json.load(f)


def proverit(koren):
    """Файлы каталога против его манифеста. → (ok, [проблемы], manifest|None, фактический id).
    Лишний, пропавший или изменённый файл, сменившийся признак исполняемости, манифест, чей id не сходится с содержимым самого манифеста — проблема."""
    try:
        m = chitat_manifest(koren)
        zayavlen = m['fajly']
        kommit = m['kommit']
    except (OSError, ValueError, KeyError, TypeError) as e:
        return False, [f'манифест не читается: {type(e).__name__}'], None, None
    fakt = skanirovat(koren)
    bad = []
    for rel in sorted(set(zayavlen) | set(fakt)):
        if rel not in fakt:
            bad.append(f'нет файла {rel}')
        elif rel not in zayavlen:
            bad.append(f'лишний файл {rel}')
        elif fakt[rel] != zayavlen[rel]:
            bad.append(f'изменён {rel}' if fakt[rel][0] != zayavlen[rel][0] else f'сменился признак исполняемости {rel}')
    fakt_id = id_vypuska(kommit, fakt)
    if m.get('id') != id_vypuska(kommit, zayavlen):
        bad.append('номер выпуска в манифесте не сходится с его содержимым')
    return not bad, bad[:20], m, fakt_id


def tolko_chtenie(koren):
    for dp, dn, fn in os.walk(koren, topdown=False):
        for f in fn:
            p = os.path.join(dp, f)
            if not os.path.islink(p):
                os.chmod(p, os.stat(p).st_mode & ~0o222)
        os.chmod(dp, os.stat(dp).st_mode & ~0o222)


def git(istochnik, *args, **kw):
    return subprocess.run(['git', '-C', istochnik, *args], capture_output=True, text=True, timeout=120, **kw)


def polnyj_sha(istochnik, sha):
    r = git(istochnik, 'rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}')
    out = r.stdout.strip()
    if r.returncode != 0 or not RX_SHA.match(out):
        raise ValueError(f'коммит {sha!r} в {istochnik} не найден')
    return out


def vneshnie_fajly(istochnik, polnyj):
    """Файлы кода вне tools/direktor, которые AD2 берёт по пути (см. VNESHNIE_*), из коммита polnyj: верхний уровень папок, только .py/.sh, без tests."""
    r = git(istochnik, 'ls-tree', '-r', '--name-only', polnyj, '--', *VNESHNIE_PAPKI, *VNESHNIE_FAJLY)
    if r.returncode != 0:
        raise ValueError(f'git ls-tree: {r.stderr.strip()[:200]}')
    out = []
    for f in r.stdout.splitlines():
        papka, imya = f.rsplit('/', 1) if '/' in f else ('', f)
        if f in VNESHNIE_FAJLY or (papka in VNESHNIE_PAPKI and imya.endswith(VNESHNIE_RASSHIRENIYA)):
            out.append(f)
    return sorted(out)


def sobrat(sha, istochnik=None, koren=None, vetka=VETKA, now=None):
    """Собрать выпуск из sha. → (каталог, новый ли). Каталог выпуска не перезаписывается: он уже есть — только проверка целости (повреждён — ошибка, чинит директор)."""
    istochnik, koren = istochnik or os.environ.get('AD2_ISTOCHNIK') or ISTOCHNIK, koren or koren_vypuskov()
    polnyj = polnyj_sha(istochnik, sha)
    if vetka and git(istochnik, 'merge-base', '--is-ancestor', polnyj, vetka).returncode != 0:
        raise ValueError(f'коммит {polnyj[:9]} не входит в {vetka}: выпуск собирается только из проверенного и влитого кода')
    os.makedirs(koren, exist_ok=True)
    itog = os.path.join(koren, polnyj)
    if os.path.isdir(itog):
        ok, bad, _, _ = proverit(itog)
        if not ok:
            raise ValueError(f'выпуск {polnyj[:9]} уже лежит, но не сходится с манифестом: {"; ".join(bad[:3])} — решает директор')
        return itog, False
    vremya = os.path.join(koren, f'.sborka-{polnyj[:12]}-{os.getpid()}')
    os.mkdir(vremya)
    vneshnie = vneshnie_fajly(istochnik, polnyj)
    p = subprocess.Popen(['git', '-C', istochnik, 'archive', '--format=tar', polnyj, PAPKA_KODA, *vneshnie], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=p.stdout, mode='r|') as t:
            t.extractall(vremya, filter='data')
    finally:
        err = p.stderr.read().decode('utf-8', 'replace')
        if p.wait() != 0:
            raise ValueError(f'git archive: {err.strip()[:200]} (недособранное — {vremya}, уберёт директор)')
    m = sostavit_manifest(vremya, polnyj, iz_vetki=vetka or None, sobran=(now or datetime.now(timezone.utc)).isoformat(timespec='seconds'))
    if not m['fajly']:
        raise ValueError(f'в коммите {polnyj[:9]} нет {PAPKA_KODA}')
    with open(os.path.join(vremya, MANIFEST), 'w', encoding='utf-8') as f:
        json.dump(m, f, ensure_ascii=False, indent=1, sort_keys=True)
    tolko_chtenie(vremya)
    os.rename(vremya, itog)
    return itog, True


def vypuski(koren=None):
    """Собранные выпуски, новые первыми: [(sha, manifest | None)]."""
    koren = koren or koren_vypuskov()
    out = []
    for imya in sorted(os.listdir(koren)) if os.path.isdir(koren) else []:
        if RX_SHA.match(imya) and os.path.isdir(os.path.join(koren, imya)):
            try:
                out.append((imya, chitat_manifest(os.path.join(koren, imya))))
            except (OSError, ValueError):
                out.append((imya, None))
    out.sort(key=lambda x: (x[1] or {}).get('sobran', ''), reverse=True)
    return out


def tekushchij(koren=None):
    """current → (имя выпуска, абсолютный каталог) | (None, None)."""
    koren = koren or koren_vypuskov()
    ssylka = os.path.join(koren, 'current')
    if not os.path.islink(ssylka):
        return None, None
    return os.path.basename(os.readlink(ssylka)), os.path.realpath(ssylka)


def zhurnal(zapis):
    p = os.path.join(sostoyanie_papka(), 'vypusk-zhurnal.jsonl')
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(zapis, ensure_ascii=False) + '\n')


def _ssylka(koren, imya, cel):
    vremya = os.path.join(koren, f'.{imya}.novyj-{os.getpid()}')
    if os.path.lexists(vremya):
        os.unlink(vremya)                                                        # свой временный указатель этого же запуска
    os.symlink(cel, vremya)
    os.replace(vremya, os.path.join(koren, imya))                              # атомарно: current никогда не пустой


def pereklyuchit(cel, koren=None, now=None):
    """current → выпуск cel (sha, его начало или '--nazad'). Сначала проверка файлов по манифесту: нецелый выпуск не включается. → (id нового, прежнее имя | None)."""
    koren = koren or koren_vypuskov()
    now = now or datetime.now(timezone.utc)
    staroe, _ = tekushchij(koren)
    if cel == '--nazad':
        prev = os.path.join(koren, 'current.prev')
        if not os.path.islink(prev):
            raise ValueError('нет current.prev: откатываться не на что')
        imya = os.path.basename(os.readlink(prev))
    else:
        podhodyat = [i for i, _ in vypuski(koren) if i.startswith(cel)] if len(cel) >= 7 else []
        if len(podhodyat) != 1:
            raise ValueError(f'выпуск {cel!r}: найдено {len(podhodyat)} (нужен ровно один; собран ли — vypusk.sh status)')
        imya = podhodyat[0]
    ok, bad, m, _ = proverit(os.path.join(koren, imya))
    if not ok:
        raise ValueError(f'выпуск {imya[:9]} не сходится с манифестом: {"; ".join(bad[:3])} — не включаю')
    if staroe == imya:
        return m['id'], staroe
    if staroe:
        _ssylka(koren, 'current.prev', staroe)
    _ssylka(koren, 'current', imya)
    zapis = dict(ts=now.isoformat(timespec='seconds'), deystvie='pereklyuchit', iz=staroe, v=imya, vypusk=m['id'])
    zhurnal(zapis)
    os.makedirs(sostoyanie_papka(), exist_ok=True)
    with open(os.path.join(sostoyanie_papka(), 'vypusk-pereklyuchen.json'), 'w', encoding='utf-8') as f:     # от этого момента version_check даёт процессам время дойти до нового кода
        json.dump(zapis, f, ensure_ascii=False)
    return m['id'], staroe


def status(koren=None):
    """Текст для `vypusk.sh status` и код возврата (0 — current есть и цел)."""
    koren = koren or koren_vypuskov()
    imya, put = tekushchij(koren)
    st = []
    kod = 0
    if not imya:
        st.append('current: НЕТ (выпуск не включён — vypusk.sh pereklyuchit <sha>)')
        kod = 2
    else:
        ok, bad, m, _ = proverit(put)
        st.append(f'current → {imya[:9]} · выпуск {(m or {}).get("id", "?")[:12]} · собран {(m or {}).get("sobran", "?")} · файлы {"целы" if ok else "НЕ СХОДЯТСЯ: " + "; ".join(bad[:3])}')
        kod = 0 if ok else 2
    prev = os.path.join(koren, 'current.prev')
    if os.path.islink(prev):
        st.append(f'прежний (для отката) → {os.path.basename(os.readlink(prev))[:9]}')
    vs = vypuski(koren)
    for n, (i, m) in enumerate(vs):
        meta = 'current' if i == imya else ('лишний сверх %d — уберёт директор' % OSTAVLYAT if n >= OSTAVLYAT else 'храним')
        st.append(f'  {i[:9]}  {(m or {}).get("sobran", "манифест не читается")}  {meta}')
    if not vs:
        st.append('выпусков нет (vypusk.sh sobrat <sha>)')
    return '\n'.join(st), kod


def main(argv=None):
    ap = argparse.ArgumentParser(description='выпуски AD2')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s_ = sub.add_parser('sobrat')
    s_.add_argument('sha')
    s_.add_argument('--istochnik')
    s_.add_argument('--vetka', default=VETKA, help='ветка, куда SHA обязан входить; пустая строка — пробная сборка из чего угодно')
    p_ = sub.add_parser('pereklyuchit')
    p_.add_argument('cel', help='sha (или его начало, от 7 знаков) | --nazad')
    sub.add_parser('status')
    x = ap.parse_args(argv)
    try:
        if x.cmd == 'sobrat':
            put, novyj = sobrat(x.sha, x.istochnik, vetka=x.vetka)
            m = chitat_manifest(put)
            print(f'{"собран" if novyj else "уже собран, файлы целы"}: {put}\nвыпуск {m["id"][:12]} · коммит {m["kommit"][:9]} · файлов {len(m["fajly"])} · конфигурация {m["konfig"]["versiya"]}')
            lishnie = vypuski()[OSTAVLYAT:]
            if lishnie:
                print('лишние (сверх %d последних, удалит директор): ' % OSTAVLYAT + ', '.join(i[:9] for i, _ in lishnie))
        elif x.cmd == 'pereklyuchit':
            novyj, staroe = pereklyuchit(x.cel)
            print(f'current → выпуск {novyj[:12]} (был {staroe[:9] if staroe else "не задан"}).\n'
                  'Сводка, сторож и будильник подхватят его при следующем запуске; сверка ad2-version-check даст им время и покажет, кто ещё на старом.')
        else:
            t, kod = status()
            print(t)
            return kod
    except (ValueError, OSError) as e:
        print(f'ОТКАЗ: {e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
