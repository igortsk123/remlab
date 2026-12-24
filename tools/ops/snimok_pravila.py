#!/usr/bin/env python3
"""Сверка ПРАВИЛ снимка кода с main (T-20261219-staryj-snimok, TG 8103: проба балкона шла из старого снимка с порогом недели 60 % вместо принятого 97 %).

Снимок может быть цел (SHA256SUMS сошёлся), но держать старые значения правил. По умолчанию ВСЕ правила снимка обязаны совпадать с main:
  • JSON-файлы правил по образцам из `tools/floorplan/snimok_pravila.json` (rules/*.json, *_rules.json, sroki.json …);
  • числа и строки-константы (WEEK_STOP и др.) в файлах, названных там же (opus_agent.py, uchetki.py).
Исключение — только явной строкой в `isklyucheniya` с причиной (снимок нарочно старше: промпты, код чтения).
Для СНИМКА кода есть ещё `isklyucheniya_snimka` (образцы путей с причиной): правила, которых цепочка чтения листа не читает (воркер берёт из снимка только скрипты из `skripty`
договора snimok_dogovor.json и то, что они импортируют, подгружают по пути или запускают — `import` (и относительные), `.py`, названный строкой в коде; разбор ast), исполняет код из main, и отставание снимка на них ничего не меняет. Исключение снимается само,
если код цепочки называет файл по имени. Нет корня цепочки в папке — исключений нет (строго). Копии git и срезы для Salad/Clore этих исключений не получают: их правила читает код, который едет вместе с ними.
Сверяются файлы, которые ЕСТЬ в снимке и в main
по одному пути; файла нет в снимке или нет в main — не расхождение. Читает только чтение: main берётся из git (`git show <ref>:<путь>`), в снимок ничего не пишется.

Те же правила — для рабочих копий git (`--derevo`, wt-*; kit_driver.require_slot перед платным) и срезов кода `code.tar` для Salad/Clore (stage_trial.preflight): там «отстало» = main менял правило
после ответвления копии (merge-base), а у копии оно не такое. Плоский снимок без tools/ — файлы корня по карте make_snapshot_sha (REPO_MAP/FLOORPLAN_MAP) с применёнными правками сборщика.

    python3 tools/ops/snimok_pravila.py <папка-снимка | копия git с --derevo> [--ref origin/main] [--derevo] [--otstavanie "TG 1234: причина"] [--json]
Выход: 0 — сошлось; 1 — расходится (строки «что в снимке, что в main» и готовая команда пересборки); 2 — не сверено (нет снимка, main не читается).
Осознанное отставание — флагом `--otstavanie` или env `SNIMOK_OTSTAVANIE`: «TG <номер>: причина» (слово владельца); расхождения тогда печатаются, но rc 0."""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SPISOK = REPO / 'tools' / 'floorplan' / 'snimok_pravila.json'
OTSTAVANIE_RX = re.compile(r'^TG\s+\d+\s*:\s*\S.{3,}$')
KOMANDA = 'python3 -I tools/ops/make_snapshot_sha.py <SHA main> <новая-папка> --ne-dlya-vklyucheniya  (сборка снимка из репо; включение — tools/ops/zhivoy_set.py)'


class NeSvereno(Exception):
    pass


def zagruzit_spisok(path: Path = SPISOK) -> dict:
    d = json.loads(Path(path).read_text(encoding='utf-8'))
    for x in d.get('isklyucheniya', []):
        if not x.get('put') or not str(x.get('prichina', '')).strip():
            raise NeSvereno('в %s исключение без пути или причины: %r' % (Path(path).name, x))
    for x in d.get('isklyucheniya_snimka', []):
        if not x.get('obrazec') or not str(x.get('prichina', '')).strip():
            raise NeSvereno('в %s исключение снимка без образца или причины: %r' % (Path(path).name, x))
    return d


KORNI_DOGOVOR = REPO / 'tools' / 'floorplan' / 'snimok_dogovor.json'
PUTI_IMPORTOV = ('', 'tools/floorplan', 'tools/floorplan/etazhi', 'tools/scout', 'tools/ops', 'tools')   # где исполнение корней ищет `import` (sys.path цепочки: корень снимка и tools/…)


def korni_cepochki(path: Path = KORNI_DOGOVOR) -> list:
    """Скрипты, которые репо запускает ИЗ снимка (ключи `skripty` договора snimok_dogovor.json): корни цепочки чтения листа."""
    return sorted(json.loads(Path(path).read_text(encoding='utf-8')).get('skripty', {}))


PY_PUT = re.compile(r'\w[\w./-]*\.py')   # строка-литерал в коде, названная как путь к .py: `'okno_lodzhiya.py'`, `'tools/scout/env_keys.py'`


def cepochka_snimka(snap, korni=None):
    """→ {путь от корня снимка: текст} — файлы, до которых доходит исполнение корней (ничего не исполняется; разбор ast). Три способа дойти:
      • `import` — обычный, ленивый (внутри функции), `from X import Y` (Y — подмодуль тоже), относительный (`from . import y`);
      • модуль, ЗАГРУЖЕННЫЙ ПО ПУТИ (`importlib.util.spec_from_file_location`, `exec_module`) или запущенный отдельным процессом (`subprocess`): в коде названа строка `*.py`;
        путь ищется от папки файла, который её называет, и от корня снимка (одно совпадение имени где-то в снимке не годится: `worker.py` назван, а это воркер main);
      • корни — скрипты из договора.
    Корня в снимке нет — None: это не снимок кода чтения, исключения снимка не применяются (сверка строгая)."""
    snap = Path(snap)
    korni = korni_cepochki() if korni is None else list(korni)
    if not korni or not all((snap / k).is_file() for k in korni):
        return None
    vid: dict[str, str] = {}
    ochered = list(korni)

    def dobavit(cand: str):
        cand = os.path.normpath(cand).replace(os.sep, '/')
        if not cand.startswith('..') and cand not in vid and (snap / cand).is_file():
            ochered.append(cand)

    while ochered:
        rel = ochered.pop()
        if rel in vid:
            continue
        try:
            src = (snap / rel).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        vid[rel] = src
        try:
            derevo = ast.parse(src)
        except SyntaxError:
            continue
        papka = Path(rel).parent
        for n in ast.walk(derevo):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and PY_PUT.fullmatch(n.value):
                for pre in (papka.as_posix(), ''):
                    dobavit(os.path.join(pre, n.value))
                continue
            if isinstance(n, ast.Import):
                varianty = [(pre, a.name) for a in n.names for pre in PUTI_IMPORTOV]
            elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
                varianty = [(pre, m) for m in [n.module] + [n.module + '.' + a.name for a in n.names] for pre in PUTI_IMPORTOV]
            elif isinstance(n, ast.ImportFrom) and n.level > 0:                       # `from . import y`, `from ..x import y`: от папки файла, level-1 уровней вверх
                baza = papka
                for _ in range(n.level - 1):
                    baza = baza.parent
                pref = (n.module + '.') if n.module else ''
                varianty = [(baza.as_posix(), m) for m in ([n.module] if n.module else []) + [pref + a.name for a in n.names]]
            else:
                continue
            for pre, m in varianty:
                p = os.path.join(pre, *m.split('.'))
                dobavit(p + '.py')
                dobavit(os.path.join(p, '__init__.py'))
    return vid


def chitaet_cepochka(cepochka: dict, put: str) -> bool:
    """Назван ли файл правил (по имени) в коде цепочки. Упоминание в комментарии тоже считается: лишняя сверка лучше пропущенной."""
    rx = re.compile(r'(?<![\w.-])' + re.escape(put.rsplit('/', 1)[-1]) + r'(?![\w-])')
    return any(rx.search(s) for s in cepochka.values())


def isklyuchenie_snimka(put: str, obrazcy: list, cepochka):
    """→ причина, если файл правил сверять со снимком НЕ нужно (его не читает цепочка чтения листа), иначе None.
    Исключение снимается само, когда цепочка файл называет: новое чтение правила в коде снимка сверяется без правки списка."""
    if cepochka is None:
        return None
    for obrazec, prichina in obrazcy:
        if PurePosixPath(put).match(obrazec) and not chitaet_cepochka(cepochka, put):
            return prichina
    return None


def chitat_main_git(ref: str, repo: Path = REPO):
    """→ функция путь → bytes | None (файла нет в main). Ref проверяется при ПЕРВОМ чтении (нечего сверять — git не нужен); не читается — NeSvereno."""
    sostoyanie = {'ok': False}

    def chitat(put: str):
        if not sostoyanie['ok']:
            r = subprocess.run(['git', '-C', str(repo), 'rev-parse', '--verify', '--quiet', ref + '^{commit}'], capture_output=True, text=True)
            if r.returncode != 0:
                raise NeSvereno('в репозитории %s нет %s: сверять не с чем (git fetch)' % (repo, ref))
            sostoyanie['ok'] = True
        p = subprocess.run(['git', '-C', str(repo), 'show', '%s:%s' % (ref, put)], capture_output=True)
        return p.stdout if p.returncode == 0 else None
    return chitat


def konstanty(src: str) -> dict:
    """Верхнеуровневые `ИМЯ = <литерал>` с именем из заглавных; не литерал (вызов, выражение) пропускается."""
    out = {}
    for n in ast.parse(src).body:
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and re.fullmatch(r'[A-Z][A-Z0-9_]+', n.targets[0].id):
            try:
                out[n.targets[0].id] = ast.literal_eval(n.value)
            except (ValueError, SyntaxError):
                continue
    return out


def _json_ravny(a: bytes, b: bytes) -> bool:
    try:
        return json.loads(a) == json.loads(b)
    except ValueError:
        return a == b


def karta_snimka() -> list:
    """Плоская часть снимка: (путь в репо, путь в снимке) — ТА ЖЕ таблица, по которой сборщик кладёт файлы (REPO_MAP + FLOORPLAN_MAP): одного источника хватает и на сборку, и на сверку."""
    sys.path.insert(0, str(HERE))
    try:
        import make_snapshot_sha as MS
    except Exception as e:  # noqa: BLE001
        raise NeSvereno('карта снимка (make_snapshot_sha.REPO_MAP) не читается: %s' % e) from e
    return list(MS.REPO_MAP) + list(MS.FLOORPLAN_MAP)


def pravki_sborshchika_modul():
    sys.path.insert(0, str(HERE))
    try:
        import make_snapshot_sha_pravki as P
    except Exception as e:  # noqa: BLE001
        raise NeSvereno('таблица правок сборщика (make_snapshot_sha_pravki) не читается: %s' % e) from e
    return P


def pravki_sborshchika(put: str, main: bytes, snap) -> bytes:
    """Сборщик нарочно правит копию файла при сборке (PRAVKI: например включает флажок и меняет путь модуля). Ту же правку применяем к main — иначе штатное отличие выглядит расхождением.
    Правка не применилась (main поменял строку) — main как есть: сборка тоже откажет."""
    P = pravki_sborshchika_modul()
    if put not in P.PRAVKI:
        return main
    try:
        return P.apply(put, main.decode('utf-8'), str(Path(snap).resolve())).encode('utf-8')
    except P.PravkaError:
        return main


def osnova_git(repo, ref: str, rev: str = 'HEAD'):
    """→ функция путь → bytes | None: файлы на общей базе `rev` и `ref` (merge-base). От неё считается, что «main менял правило после ответвления»."""
    r = subprocess.run(['git', '-C', str(repo), 'merge-base', rev, ref], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        raise NeSvereno('у %s и %s нет общей базы в %s: сверять не с чем (git fetch)' % (rev, ref, repo))
    return chitat_main_git(r.stdout.strip(), repo)


def proverit(snap, chitat, spisok: dict | None = None, osnova=None, ploskij: bool = True) -> dict:
    """→ {'ok', 'rashozhdeniya': [строки], 'sveren': число файлов, 'propushcheno': [(путь, причина)]}. Не бросает на отсутствующем файле; снимка нет — NeSvereno.
    Снимок кода (osnova=None): правило обязано быть как в main. Дерево или срез кода по SHA (osnova — файлы на общей базе с main): расхождение только там, где main менял
    правило ПОСЛЕ ответвления, а у копии оно не такое; собственная правка ветки отставанием не считается. ploskij — ещё и плоские JSON-правила снимка по карте сборщика."""
    snap = Path(snap)
    if not snap.is_dir():
        raise NeSvereno('снимок %s не найден' % snap)
    spisok = spisok or zagruzit_spisok()
    iskl = {x['put']: x['prichina'] for x in spisok.get('isklyucheniya', [])}
    # исключения СНИМКА — только для снимка кода (osnova=None); копии git и срезы для Salad/Clore (osnova есть) их НЕ получают: их правила читает исполняемый там код
    iskl_obr = [(x['obrazec'], x['prichina']) for x in spisok.get('isklyucheniya_snimka', [])] if osnova is None else []
    cepochka = cepochka_snimka(snap) if iskl_obr else None
    perenosy = [tuple(x) for x in spisok.get('perenosy', [])]
    r = {'ok': True, 'rashozhdeniya': [], 'sveren': 0, 'propushcheno': []}

    def v_main(put: str) -> str:
        for pre, na in perenosy:
            if put.startswith(pre):
                return na + put[len(pre):]
        return put

    puti: dict[str, tuple[str, str]] = {}
    for obrazec in spisok['pravila_json']:
        for p in sorted(snap.glob(obrazec)):
            if p.is_file():
                rel = p.relative_to(snap).as_posix()
                puti[rel] = (v_main(rel), 'json')
    for f in spisok['konstanty_v']:
        if (snap / f).is_file():
            puti.setdefault(f, (f, 'py'))
    if ploskij and spisok.get('karta_snimka'):
        for v_repo, v_snimke in karta_snimka():
            if v_repo.endswith('.json') and (snap / v_snimke).is_file():
                puti.setdefault(v_snimke, (v_repo, 'json'))
    for put, (put_main, vid) in sorted(puti.items()):
        if put in iskl:
            r['propushcheno'].append((put, iskl[put]))
            continue
        prichina = isklyuchenie_snimka(put, iskl_obr, cepochka)
        if prichina:
            r['propushcheno'].append((put, prichina))
            continue
        main = chitat(put_main)
        if main is None:
            continue
        if vid == 'json' and ploskij and spisok.get('karta_snimka'):
            main = pravki_sborshchika(put, main, snap)
        mine = (snap / put).read_bytes()
        r['sveren'] += 1
        base = osnova(put_main) if osnova else None
        if vid == 'json':
            if not _json_ravny(mine, main) and (osnova is None or base is None or not _json_ravny(base, main)):
                r['rashozhdeniya'].append('%s: файл правил %s не такой, как в main' % (put, 'в снимке' if osnova is None else 'в копии (main менял его после ответвления)'))
            continue
        a, b = konstanty(mine.decode('utf-8')), konstanty(main.decode('utf-8'))
        c = konstanty(base.decode('utf-8')) if base else {}
        for k in sorted(set(a) | set(b)):
            if a.get(k, '<нет>') != b.get(k, '<нет>') and (osnova is None or c.get(k, '<нет>') != b.get(k, '<нет>')):
                r['rashozhdeniya'].append('%s: %s — %s %r, в main %r' % (put, k, 'в снимке' if osnova is None else 'в копии', a.get(k, '<нет>'), b.get(k, '<нет>')))
    r['ok'] = not r['rashozhdeniya']
    return r


def proverit_derevo(root, ref: str = 'origin/main', spisok: dict | None = None) -> dict:
    """Рабочая копия git (wt-*, личная копия рабочего): её правила читает драйвер, запущенный из неё. Берутся файлы на диске (с несохранёнными правками)."""
    return proverit(root, chitat_main_git(ref, root), spisok, osnova=osnova_git(root, ref), ploskij=False)


def proverit_srez(tar: bytes, repo, sha: str, ref: str = 'origin/main', spisok: dict | None = None) -> dict:
    """Срез кода `code.tar` для Salad/Clore (git archive по SHA): едет на ноду с заданием, и нода считает ИМЕННО эти правила."""
    import io
    import tarfile
    import tempfile
    with tempfile.TemporaryDirectory(prefix='srez-pravila-') as d:
        with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
            for m in tf.getmembers():
                if not m.isreg() or m.name.startswith('/') or '..' in m.name.split('/'):
                    continue
                dst = Path(d) / m.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(tf.extractfile(m).read())
        return proverit(d, chitat_main_git(ref, repo), spisok, osnova=osnova_git(repo, ref, sha), ploskij=False)


def otstavanie(arg: str | None = None, env=None) -> str | None:
    s = (arg if arg is not None else (os.environ if env is None else env).get('SNIMOK_OTSTAVANIE') or '').strip()
    return s if OTSTAVANIE_RX.match(s) else None


KOMANDA_DEREVA = 'git fetch origin && git rebase origin/main  (в этой копии; срез для Salad/Clore берётся по --code-ref, например --code-ref origin/main)'


def tekst_otkaza(name: str, r: dict, ref: str, kogo: str = 'снимок', komanda: str = KOMANDA) -> str:
    return ('%s %s держит правила не такие, как в %s: %s. %s: %s. '
            'Осознанное отставание — только со словом владельца: SNIMOK_OTSTAVANIE="TG <номер>: причина"'
            % (kogo, name, ref, '; '.join(r['rashozhdeniya'][:6]) + (' …(+%d)' % (len(r['rashozhdeniya']) - 6) if len(r['rashozhdeniya']) > 6 else ''),
               'Пересобрать снимок из main' if komanda == KOMANDA else 'Подтянуть к main', komanda))


def otkaz_dereva(root, ref: str | None = None, kogo: str = 'копия') -> str:
    """'' — правила копии не отстали от main (или осознанное отставание); иначе текст отказа. Не сверено (нет ref, нет общей базы) — тоже отказ с причиной."""
    ref = ref or os.environ.get('SNIMOK_PRAVILA_REF') or 'origin/main'
    try:
        r = proverit_derevo(root, ref)
    except (NeSvereno, OSError, ValueError, SyntaxError) as e:
        return '' if otstavanie() else 'правила %s %s не сверены с main: %s' % (kogo, Path(root).name, e)
    return '' if (r['ok'] or otstavanie()) else tekst_otkaza(Path(root).name, r, ref, kogo, KOMANDA_DEREVA)


def otkaz_sreza(tar: bytes, repo, sha: str, ref: str | None = None) -> str:
    """То же для `code.tar` (срез по SHA, едет на Salad/Clore). '' — можно запускать."""
    ref = ref or os.environ.get('SNIMOK_PRAVILA_REF') or 'origin/main'
    try:
        r = proverit_srez(tar, repo, sha, ref)
    except (NeSvereno, OSError, ValueError, SyntaxError) as e:
        return '' if otstavanie() else 'правила среза кода %s не сверены с main: %s' % (sha[:8], e)
    return '' if (r['ok'] or otstavanie()) else tekst_otkaza(sha[:8], r, ref, 'срез кода', KOMANDA_DEREVA)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='сверка правил снимка кода с main')
    ap.add_argument('snap', help='папка снимка (или рабочей копии git с --derevo)')
    ap.add_argument('--ref', default=os.environ.get('SNIMOK_PRAVILA_REF') or 'origin/main')
    ap.add_argument('--derevo', action='store_true', help='папка — рабочая копия git (wt-*): отстало только то, что main менял после ответвления копии')
    ap.add_argument('--otstavanie', help='«TG <номер>: причина» — осознанное отставание (слово владельца)')
    ap.add_argument('--json', action='store_true')
    a = ap.parse_args(argv)
    try:
        r = proverit_derevo(a.snap, a.ref) if a.derevo else proverit(a.snap, chitat_main_git(a.ref))
    except (NeSvereno, OSError, ValueError, SyntaxError) as e:
        print('❗ правила снимка не сверены: %s' % e)
        return 2
    otst = otstavanie(a.otstavanie)
    if a.json:
        print(json.dumps({**r, 'otstavanie': otst}, ensure_ascii=False))
    elif r['ok']:
        print('правила снимка %s совпадают с %s: сверено %d файлов, исключений %d' % (Path(a.snap).name, a.ref, r['sveren'], len(r['propushcheno'])))
    else:
        print('❗ снимок %s держит правила не такие, как в %s (%d расхождений):' % (Path(a.snap).name, a.ref, len(r['rashozhdeniya'])))
        for s in r['rashozhdeniya']:
            print('  - ' + s)
        print('Пересобрать снимок из main: %s.\nОсознанное отставание — только со словом владельца: SNIMOK_OTSTAVANIE="TG <номер>: причина".' % KOMANDA)
        if otst:
            print('допущено отставанием: %s' % otst)
    return 0 if (r['ok'] or otst) else 1


if __name__ == '__main__':
    sys.exit(main())
