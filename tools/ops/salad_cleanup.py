#!/usr/bin/env python3
"""УБОРКА ЗАПИСЕЙ ГРУПП НА ПОРТАЛЕ SALAD (владелец TG 5262/5264: «все старые, неактуальные удалить»; T-20261212-09). Удаляются ТОЛЬКО ЗАПИСИ ГРУПП (`DELETE /containers/{имя}`).
ОБРАЗЫ — НИКОГДА: ни Hunyuan, ни локальные, ни любые в реестре (ghcr.io) — скрипт к реестру не обращается вовсе.

ОСТАВИТЬ группу, если выполнено ЛЮБОЕ:
  0. в имени есть `hunyuan` (любой регистр) — всегда, правило владельца «Hunyuan никогда не удалять» (директор 12.12 13:20);
  1. не `stopped` (живая, поднимается, останавливается, failed — любое иное состояние);
  2. её имя целиком есть в коде/rules репозитория (`git grep`: постоянные пулы — драйверы их СТАРТУЮТ, а не создают; имя ищется как отдельное слово, `trial-q` не совпадёт с `trial-q-2`);
  3. у неё есть держатель в реестре `~/.local/state/remlab/salad-holders`: живой или с другой машины (проверить нельзя — не рискуем);
  4. обновлена менее `--hold-hours` (24) ч назад: самое позднее из `update_time`, начала и конца последнего состояния;
  5. образ или имя — живого конвейера: каждый образ из кода `tools/scout/konveyer/*.py|json` (откуда его берёт прогон — сам, без записи) + `digest8`
     в `tools/scout/rules/konvejery-75.json` (только образы вне кода): 12.12 чистка удалила 13 групп образа к2.
     Списка нет, он битый или в коде не нашлось ни одного образа — ничего не удаляется (код 2).
Остальное — на удаление. По умолчанию ВСЁ БЕЗ ДЕЙСТВИЙ (`--dry-run`): таблица «оставить/удалить», причины, счёт, число РАЗНЫХ образов у оставляемых групп.

    set -a; . ~/scout-scenes/salad.env; set +a                                   # ключ — в окружение, НЕ печатается
    python3 tools/ops/salad_cleanup.py                                           # разбор: счёт + таблица оставляемых; удаляемые — первые строки
    python3 tools/ops/salad_cleanup.py --table-out /путь/таблица.tsv             # полная таблица «оставить/удалить» в файл
    python3 tools/ops/salad_cleanup.py --apply --expect-delete N                 # удалить; N — счёт «удалить» из разбора (ушёл счёт — отказ, ничего не удалено)
    python3 tools/ops/salad_cleanup.py --groups-file список.json --repo ПАПКА --holders ПАПКА    # без сети (тесты)
Код выхода: 0 · 1 удалено с ошибками / не совпал счёт · 2 список групп не получен."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'scout', 'salad'))
import holder_registry as HR  # noqa: E402

URL = 'https://api.salad.com/api/public/organizations/prodstore/projects/dmodel/containers'
UA = 'remlab-mesh/1.0'
ENVF = os.path.expanduser('~/scout-scenes/salad.env')
HUNYUAN = 'hunyuan'                                                                     # правило владельца «Hunyuan никогда не удалять»: группа с этим словом в имени остаётся всегда
SELF_PATHS = ('tools/ops/salad_cleanup.py', 'tools/ops/tests/test_salad_cleanup.py')   # сами не считаются «упоминанием в коде»
SKIP_DIRS = ('.memory_bank', 'docs')                                                    # заметки и история — не код и не rules
ZASHCHITA = os.path.join(HERE, '..', 'scout', 'rules', 'konvejery-75.json')             # образы живых конвейеров вне кода (Hunyuan, прежние к2)
KONVEJER = os.path.join(HERE, '..', 'scout', 'konveyer')                                # код конвейера: его образы защищены сами (obrazy_iz_koda)
OBRAZ_RE = re.compile(r'ghcr\.io/[a-z0-9/_-]+@sha256:([0-9a-f]{8})[0-9a-f]{56}')


def obrazy_iz_koda(papka: str = KONVEJER) -> dict:
    """{digest8: 'в коде конвейера: файл'} — каждый образ, который код конвейера запускает (shag_gen.py и др.): тот же источник, откуда его берёт прогон.
    Новый образ в коде защищён сам, без второй записи в списке (18:28 22.12 к6 0f5b0467 был в shag_gen.py, но не в konvejery-75.json — CI красный)."""
    naideno = {}
    for f in sorted(os.listdir(papka)):
        if f.endswith(('.py', '.json')):
            with open(os.path.join(papka, f), encoding='utf-8') as fh:
                for d8 in OBRAZ_RE.findall(fh.read()):
                    naideno.setdefault(d8, f'в коде конвейера: {f}')
    return naideno


def chitat_zashchitu(put: str = ZASHCHITA, papka: str = KONVEJER) -> dict:
    """Образы живых конвейеров = образы из кода конвейера (obrazy_iz_koda) + digest8 списка (только то, чего в коде нет: Hunyuan, прежние образы к2).
    Нет файла, не JSON, пустой список или в коде конвейера не нашлось ни одного образа — исключение: без списка не удаляем."""
    with open(put, encoding='utf-8') as f:
        z = json.load(f)
    if not isinstance(z, dict) or not z.get('digest8'):
        raise ValueError(f'{put}: нет списка образов digest8')
    iz_koda = obrazy_iz_koda(papka)
    if not iz_koda:
        raise ValueError(f'{papka}: в коде конвейера не нашлось ни одного образ@sha256 — чтение сломано')
    z['digest8'] = {**iz_koda, **z['digest8']}
    return z


def prichina_zashchity(name: str, image: str, z: dict) -> str:
    """Почему группу нельзя удалять из-за образа/имени; '' — защиты нет."""
    image, low = image or '', f'{image} {name}'.lower()
    m = re.search(r'@sha256:([0-9a-f]{8})', image)
    if m and m.group(1) in z['digest8']:
        return f'образ {m.group(1)} — {z["digest8"][m.group(1)]}'
    for s in z.get('v_obraze_ili_imeni', []):
        if s in low:
            return f'живой конвейер: «{s}» в образе или имени'
    for s in z.get('imya_nachinaetsya', []):
        if name.startswith(s):
            return f'боевая группа {s}…'
    return ''


def api_key() -> str:
    """Ключ — из окружения, иначе из salad.env; в вывод и ошибки не попадает."""
    k = os.environ.get('SALAD_API_KEY')
    if k:
        return k
    try:
        for ln in open(ENVF, encoding='utf-8'):
            if ln.startswith('SALAD_API_KEY='):
                return ln.split('=', 1)[1].strip().strip('"\'')
    except OSError:
        pass
    return ''


def _req(key: str, path: str = '', method: str = 'GET', timeout: int = 60):
    req = urllib.request.Request(URL + path, method=method, headers={'Salad-Api-Key': key, 'User-Agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception as e:  # noqa: BLE001 — сеть/разбор: код 0, текст без заголовков запроса
        return 0, {'error': type(e).__name__}


def parse_ts(s):
    if not s:
        return None
    try:
        s = re.sub(r'(\.\d{6})\d+', r'\1', str(s)).replace('Z', '+00:00')
        return datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def last_change(g: dict):
    """Самое позднее из update_time, начала и конца последнего состояния (секунды epoch) или None."""
    cs = g.get('current_state') or {}
    ts = [parse_ts(g.get('update_time')), parse_ts(cs.get('start_time')), parse_ts(cs.get('finish_time'))]
    ts = [t for t in ts if t]
    return max(ts) if ts else None


def _tmp_dir():
    """Временная папка — на диске через `remlab_tmp` (не /tmp; совет 305 P2)."""
    sys.path.insert(0, os.path.join(HERE, '..', 'scout'))
    import remlab_tmp as RTMP  # noqa: E402
    return RTMP.tmpdir('salad-cleanup-')


def _excludes() -> list:
    return [f':!{d}' for d in SKIP_DIRS] + [f':!{p}' for p in SELF_PATHS]


def _git_ok(repo: str, *args) -> bool:
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True).returncode == 0


def names_in_code(names, repo: str, base: str = 'origin/main', refs: bool = True) -> set:
    """Какие из имён групп встречаются в коде/rules как ОТДЕЛЬНОЕ слово (граница — любой символ вне [a-z0-9-]).
    Совет 305 P1: ищем НЕ по рабочему дереву (там выгружена случайная ветка), а по `base` (origin/main) И во всех ветках, не влитых в base
    (`refs/heads`, `refs/remotes/origin`): имя из ветки (r299, d3d, mv) — тоже «в коде». Ветка — по ДОБАВЛЕННЫМ строкам её диффа от base (остальное — в base).
    Нет `base` (временный репозиторий теста) — рабочее дерево, как раньше."""
    names = sorted({n for n in names if n}, key=len, reverse=True)
    if not names:
        return set()
    alt = '|'.join(re.escape(n) for n in names)
    pat = f'(^|[^a-z0-9-])({alt})([^a-z0-9-]|$)'
    use_base = _git_ok(repo, 'rev-parse', '--verify', '-q', base)
    with _tmp_dir() as td:
        pf = os.path.join(td, 'pattern.txt')
        with open(pf, 'w', encoding='utf-8') as f:
            f.write(pat + '\n')
        cmd = ['git', '-C', repo, 'grep', '-I', '-h', '-o', '-E', '-f', pf] + ([base] if use_base else []) + ['--', '.'] + _excludes()
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    found = set()
    for ln in p.stdout.splitlines():
        m = re.fullmatch(r'[^a-z0-9-]?([a-z0-9][a-z0-9-]*[a-z0-9]|[a-z0-9])[^a-z0-9-]?', ln.strip('\n'))
        if m:
            found.add(m.group(1))
    if use_base and refs:
        nameset = set(names)
        fr = subprocess.run(['git', '-C', repo, 'for-each-ref', '--no-merged', base, '--format=%(refname)', 'refs/heads', 'refs/remotes/origin'],
                            capture_output=True, text=True, timeout=120)
        for ref in fr.stdout.split():
            d = subprocess.run(['git', '-C', repo, 'diff', '-U0', '--no-color', '--no-ext-diff', f'{base}...{ref}', '--', '.'] + _excludes(),
                               capture_output=True, text=True, timeout=180)
            for ln in d.stdout.splitlines():
                if ln.startswith('+') and not ln.startswith('+++'):
                    found.update(t for t in re.findall(r'[a-z0-9-]+', ln[1:]) if t in nameset)
    return found & set(names)


def classify(items: list, repo: str, holders_dir, hold_hours: float, now: float, in_code: set | None = None, holders: dict | None = None,
             zashchita: dict | None = None) -> list:
    """[{name, status, image, age_h, keep, why}] — по одной строке на группу. `why`: не stopped / образ конвейера / в коде / держатель / свежая / '' (удалить)."""
    zashchita = chitat_zashchitu() if zashchita is None else zashchita
    if in_code is None:
        in_code = names_in_code([str(x.get('name')) for x in items], repo)
    if holders is None:
        holders = HR.read_all(holders_dir)
    rows = []
    for x in items:
        name = str(x.get('name'))
        cs = x.get('current_state') or {}
        st = cs.get('status')
        lc = last_change(x)
        age_h = (now - lc) / 3600 if lc else None
        rec = holders.get(name)
        hs = HR.holder_state(rec) if rec else None
        image = (x.get('container') or {}).get('image') or ''
        zash = prichina_zashchity(name, image, zashchita)
        if st != 'stopped':
            why = f'не stopped ({st})'
        elif HUNYUAN in name.lower():
            why = 'hunyuan (не удаляем никогда)'
        elif zash:
            why = zash
        elif name in in_code:
            why = 'имя в коде/rules'
        elif hs in ('alive', 'foreign'):
            why = f'держатель ({hs})'
        elif age_h is not None and age_h < hold_hours:
            why = f'обновлена {age_h:.1f} ч назад'
        elif age_h is None:
            why = 'нет времени обновления (не рискуем)'
        else:
            why = ''
        rows.append({'name': name, 'status': st, 'image': image, 'age_h': age_h, 'keep': bool(why), 'why': why})
    return rows


def short_image(img: str) -> str:
    return re.sub(r'@sha256:([0-9a-f]{6})[0-9a-f]*', r'@\1…', img)


def report(rows: list, table_out: str | None) -> str:
    keep = [r for r in rows if r['keep']]
    drop = [r for r in rows if not r['keep']]
    by = {}
    for r in keep:
        k = 'обновлена < N ч' if r['why'].startswith('обновлена') else r['why'].split(' (')[0]
        by[k] = by.get(k, 0) + 1
    imgs_keep = {r['image'] for r in keep if r['image']}
    imgs_all = {r['image'] for r in rows if r['image']}
    imgs_drop_only = {r['image'] for r in drop if r['image']} - imgs_keep
    out = [f'СЧЁТ: групп всего {len(rows)} · ОСТАВИТЬ {len(keep)} · УДАЛИТЬ {len(drop)}',
           'оставить по причинам (группа может подходить под несколько — считается первая): ' + '; '.join(f'{k} {v}' for k, v in sorted(by.items())),
           f'ОБРАЗЫ: у оставляемых групп разных образов {len(imgs_keep)} (всего в проекте {len(imgs_all)}; образы, которые остались бы только у удаляемых групп: {len(imgs_drop_only)} — '
           'САМИ ОБРАЗЫ в реестре не удаляются никогда, удаляются только записи групп)', '', 'ОСТАВИТЬ:']
    for r in sorted(keep, key=lambda r: (r['why'], r['name'])):
        out.append(f'  {r["name"]:<34} {r["why"]:<34} {short_image(r["image"])}')
    out += ['', f'УДАЛИТЬ (первые 15 из {len(drop)}; полный список — --table-out):']
    for r in drop[:15]:
        age = f'{r["age_h"]:.0f} ч' if r['age_h'] is not None else '?'
        out.append(f'  {r["name"]:<34} stopped, не менялась {age}')
    if table_out:
        with open(table_out, 'w', encoding='utf-8') as f:
            f.write('решение\tимя\tсостояние\tчасов_без_изменений\tпричина\tобраз\n')
            for r in sorted(rows, key=lambda r: (r['keep'], r['name'])):
                f.write('\t'.join(['оставить' if r['keep'] else 'удалить', r['name'], str(r['status']), '' if r['age_h'] is None else f'{r["age_h"]:.1f}', r['why'], short_image(r['image'])]) + '\n')
        out.append(f'\nполная таблица: {table_out}')
    return '\n'.join(out)


def apply_delete(key: str, drop: list, sleep_s: float, log_path: str | None) -> tuple:
    """DELETE записей групп. Перед каждой — свежее чтение: всё ещё stopped и 0 машин, иначе пропуск. 10 ошибок подряд — стоп. → (удалено, пропущено, ошибок)."""
    done = skipped = errs = streak = 0
    log = open(log_path, 'a', encoding='utf-8') if log_path else None
    z = chitat_zashchitu()
    try:
        for r in drop:
            n = r['name']
            code, cur = _req(key, '/' + n)
            if code == 404:
                line = f'{n}: уже нет'
                done += 1
            elif code != 200:
                errs += 1
                streak += 1
                line = f'{n}: чтение HTTP {code} — пропуск'
            else:
                cs = cur.get('current_state') or {}
                ic = cs.get('instance_status_counts') or {}
                live = sum(int(ic.get(k) or 0) for k in ('allocating_count', 'creating_count', 'running_count', 'stopping_count'))
                zash = prichina_zashchity(n, (cur.get('container') or {}).get('image') or '', z)      # по свежему чтению: образ группы могли сменить после разбора
                if zash:
                    skipped += 1
                    line = f'{n}: ОТКАЗ, защита — {zash}'
                elif cs.get('status') != 'stopped' or live:
                    skipped += 1
                    line = f'{n}: уже не stopped ({cs.get("status")}, машин {live}) — пропуск'
                else:
                    c2, _ = _req(key, '/' + n, 'DELETE')
                    if c2 in (200, 202, 204, 404):
                        done += 1
                        streak = 0
                        line = f'{n}: удалена (HTTP {c2})'
                    else:
                        errs += 1
                        streak += 1
                        line = f'{n}: DELETE HTTP {c2}'
            print(line)
            if log:
                log.write(f'{datetime.now(timezone.utc).isoformat()} {line}\n')
            if streak >= 10:
                print('❗ 10 ошибок подряд — стоп')
                break
            time.sleep(sleep_s)
    finally:
        if log:
            log.close()
    return done, skipped, errs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Уборка записей групп Salad (образы не трогает)')
    ap.add_argument('--apply', action='store_true', help='удалить (без флага — только разбор)')
    ap.add_argument('--expect-delete', type=int, help='с --apply: счёт «удалить» из разбора; не совпал — отказ')
    ap.add_argument('--hold-hours', type=float, default=24.0)
    ap.add_argument('--repo', default=os.path.abspath(os.path.join(HERE, '..', '..')))
    ap.add_argument('--holders', default=None, help='папка реестра держателей (по умолчанию ~/.local/state/remlab/salad-holders)')
    ap.add_argument('--groups-file', help='список групп из файла JSON (без сети)')
    ap.add_argument('--table-out')
    ap.add_argument('--log', help='куда писать журнал удалений')
    ap.add_argument('--sleep', type=float, default=0.3)
    a = ap.parse_args(argv)
    key = ''
    if a.groups_file:
        listing = json.load(open(a.groups_file, encoding='utf-8'))
    else:
        key = api_key()
        if not key:
            print('нет SALAD_API_KEY (ни в окружении, ни в ' + ENVF + ')')
            return 2
        code, listing = _req(key)
        if code != 200 or not isinstance(listing, dict):
            print(f'список групп не получен: HTTP {code}')
            return 2
    items = listing.get('items') or []
    try:
        zashchita = chitat_zashchitu()
    except (OSError, ValueError) as e:
        print(f'список образов живых конвейеров не прочитан ({ZASHCHITA}): {type(e).__name__} — без него ничего не удаляю')
        return 2
    rows = classify(items, a.repo, a.holders, a.hold_hours, time.time(), zashchita=zashchita)
    print(report(rows, a.table_out))
    drop = [r for r in rows if not r['keep']]
    if not a.apply:
        print('\nэто разбор без действий. Удалить: --apply --expect-delete %d' % len(drop))
        return 0
    if a.groups_file:
        print('--apply с --groups-file не работает (нужна сеть)')
        return 2
    if a.expect_delete != len(drop):
        print(f'ОТКАЗ: --expect-delete {a.expect_delete} ≠ сейчас к удалению {len(drop)} — список изменился, сверьте разбор. Ничего не удалено.')
        return 1
    done, skipped, errs = apply_delete(key, drop, a.sleep, a.log)
    print(f'\nИТОГ: удалено {done}, пропущено {skipped}, ошибок {errs} из {len(drop)}')
    return 1 if errs else 0


if __name__ == '__main__':
    sys.exit(main())
