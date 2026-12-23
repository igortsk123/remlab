#!/usr/bin/env python3
"""Экспресс-замена промптов (T-20261208-12): prompt_swap — проверки входа, коммит поверх живого, что вправе отличаться; prepush — на одних промптах только быстрый тест.
Без сети, снимков и моделей. Запуск: python tools/ops/tests/test_prompt_swap.py (нужны git и pyyaml)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

OPS = Path(__file__).resolve().parents[1]
REPO = OPS.parents[1]
sys.path.insert(0, str(OPS))
import prepush_check as PC  # noqa: E402
import prompt_swap as S  # noqa: E402

bad = []


def check(cond, msg, got=None):
    print(('OK   ' if cond else 'FAIL ') + msg + ('' if cond else ': %r' % (got,)))
    if not cond:
        bad.append(msg)


def stop(fn):
    try:
        fn()
    except S.Stop as e:
        return str(e)
    return None


def isolate_git_env():
    """Временный репозиторий — свой конфиг и своя личность. Не наследуем GIT_DIR/GIT_INDEX_FILE хука (иначе `git -C tmp` работает в НАСТОЯЩЕМ репозитории), глобальный/системный конфиг
    не читаем, автора задаём окружением — `git config user.*` в общий `.git/config` (его делят все рабочие копии) этот тест не пишет никогда (T-20261211-gitconfig)."""
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        del os.environ[k]
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid',
                      GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.invalid')


def g(repo, *a):
    return subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True, check=True).stdout.strip()


def main():
    isolate_git_env()
    tmp = Path(tempfile.mkdtemp(prefix='prompt-swap-test-'))
    try:
        proverki(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('ИТОГ: %s' % ('все прошли' if not bad else 'FAIL %d' % len(bad)))
    return 1 if bad else 0


def proverki(tmp):
    # маленький репо: каталог промптов настоящий, остального — минимум
    repo = tmp / 'repo'
    (repo / 'tools/floorplan/rules').mkdir(parents=True)
    shutil.copytree(REPO / S.KATALOG_REPO, repo / S.KATALOG_REPO)
    for f in ('tools/floorplan/prompty_aktivnye.py', 'tools/floorplan/rules/tipy_pomeshchenij.json'):
        shutil.copy(REPO / f, repo / f)
    g(repo, 'init', '-q', '-b', 'main')
    assert os.path.realpath(g(repo, 'rev-parse', '--show-toplevel')) == os.path.realpath(str(repo)), 'временное репо не изолировано — прекращено без записей'
    (repo / 'chuzhoe.txt').write_text('1\n')
    g(repo, 'add', '-A')
    g(repo, 'commit', '-qm', 'baza')

    PA = S.katalog_modul(str(repo))
    akt = PA.aktivnye(repo / S.KATALOG_REPO)
    tekst = PA.bajty('opus', katalog=repo / S.KATALOG_REPO)
    novyj = tmp / 'PROMPT-opus-v99-checked.md'
    novyj.write_bytes(tekst + b'\nnovaya stroka\n')

    check(S.versiya_iz_imeni('/x/ZADANIE-gemini-v3-2-checked.md') == 'v3-2' and S.versiya_iz_imeni('PROMPT.md') is None
          and S.versiya_iz_imeni('v3-i-v4.md') is None, 'версия из имени файла; нет или две — None')
    P = S.plan_zameny(str(repo), 'opus', str(novyj))
    check(P['versiya'] == 'v99' and P['staraya'] == akt['opus']['versiya'] and P['fajly']['tools/floorplan/prompty/opus/v99.md'] == novyj.read_bytes(),
          'план: файл идёт в каталог байт в байт', P['versiya'])
    new = json.loads(P['fajly']['tools/floorplan/prompty/AKTIVNYE.json'])
    check(new['opus'] == {'versiya': 'v99', 'sha256': S.sha(novyj.read_bytes())} and new['gemini'] == akt['gemini'], 'AKTIVNYE: меняется только свой промпт', new)

    pustoj = tmp / 'v100.md'
    pustoj.write_bytes(b'\n')
    check('пуст' in (stop(lambda: S.plan_zameny(str(repo), 'opus', str(pustoj))) or ''), 'пустой файл — СТОП')
    pustoj.write_bytes('просто текст'.encode())
    check('не разберёт' in (stop(lambda: S.plan_zameny(str(repo), 'opus', str(pustoj))) or ''), 'нет обязательных кусков — СТОП')
    zanyata = stop(lambda: S.plan_zameny(str(repo), 'opus', str(novyj), versiya=akt['opus']['versiya']))
    check('ДРУГИМ' in (zanyata or ''), 'готовую версию другим текстом не переписываем', zanyata)
    check('--versiya' in (stop(lambda: S.plan_zameny(str(repo), 'opus', str(tmp / 'v100.md'), versiya='плохая')) or '')
          or 'не разберёт' in (stop(lambda: S.plan_zameny(str(repo), 'opus', str(tmp / 'v100.md'), versiya='плохая')) or ''), 'кривая версия — СТОП')

    # коммит поверх живого SHA: чужая новая правка main в него не попадает, рабочая копия не меняется
    baza = g(repo, 'rev-parse', 'HEAD')
    (repo / 'chuzhoe.txt').write_text('2\n')
    g(repo, 'commit', '-qam', 'chuzhaya pravka posle zhivogo snimka')
    do = (g(repo, 'rev-parse', 'HEAD'), g(repo, 'status', '--porcelain'))
    over = S.kommit_poverh(str(repo), baza, {**P['drugoj'], **P['fajly']}, str(tmp / 'index'), 't')
    izm = g(repo, 'diff', '--name-only', baza, over).split()
    check(sorted(izm) == ['tools/floorplan/prompty/AKTIVNYE.json', 'tools/floorplan/prompty/opus/v99.md'] and g(repo, 'show', over + ':chuzhoe.txt') == '1',
          'кандидат = SHA живого + только промпты', izm)
    check((g(repo, 'rev-parse', 'HEAD'), g(repo, 'status', '--porcelain')) == do and not (repo / 'tools/floorplan/prompty/opus/v99.md').exists(),
          'ветка и рабочая копия не тронуты')

    r = {'изменены': [S.PROMPT_V_SNIMKE, 'tools/floorplan/prompty/AKTIVNYE.json'], 'новые': ['tools/floorplan/prompty/opus/v99.md'], 'пропали': []}
    check(S.lishnie_otlichiya(r, 'opus')[0] == [], 'Opus: вправе отличаться docs/PROMPT.md и каталог промптов')
    check(S.lishnie_otlichiya(r, 'gemini')[0] == [S.PROMPT_V_SNIMKE], 'замена Gemini не вправе менять текст Opus на сайте')
    check(S.lishnie_otlichiya({'изменены': ['storozh.py'], 'новые': [], 'пропали': []}, 'opus')[0] == ['storozh.py'], 'чужое отличие — не экспресс')
    check('--zapis без --osnovanie' in (stop(lambda: S.zamena(type('A', (), dict(repo=str(repo), opus=str(novyj), gemini=None, zapis=True, osnovanie=' ', push=False))()))
                                        or ''), 'запись без основания — отказ до любых действий')

    # prepush: на коммите из одних промптов — ALWAYS и один быстрый тест
    units = PC.ci_units(str(REPO / '.github/workflows/ci.yml'), str(REPO))
    tolko = ['tools/floorplan/prompty/AKTIVNYE.json', 'tools/floorplan/prompty/opus/v99.md', 'tools/floorplan/prompty/gemini/v99.md']
    sel = PC.select(units, tolko, str(REPO))
    testy = [t for u in sel for t in u.get('tests') or []]
    check(testy == [PC.PROMPTY_TEST] and [u['cmd'] for u in sel if u.get('always')] == list(PC.ALWAYS) and len(sel) == len(PC.ALWAYS) + 1,
          'только промпты → ALWAYS и tests/floorplan/test_prompty.py', [u['cmd'][:80] for u in sel])
    for lishnee in ('tools/floorplan/prompty_aktivnye.py', 'tools/floorplan/prompty/opus/kod.py', 'tools/floorplan/reader_labels6_try.py'):
        sel = PC.select(units, tolko + [lishnee], str(REPO))
        check(len(sel) > len(PC.ALWAYS) + 1, 'вместе с %s — обычный отбор проверок' % lishnee, len(sel))
    check(os.path.isfile(REPO / PC.PROMPTY_TEST), 'быстрый тест на месте')
    # T-20261211-snimok-238: замена Opus передаёт zhivoy_set sha256 нового текста (--prompt-sha), без него включатель стопорит смену PROMPT.md
    ps = (REPO / 'tools/ops/prompt_swap.py').read_text(encoding='utf-8')
    check("if kto == 'opus':" in ps and "'--prompt-sha', P['sha256']" in ps, 'prompt_swap передаёт --prompt-sha для Opus')
    check("'--prompt-sha'" in (REPO / 'tools/ops/zhivoy_set.py').read_text(encoding='utf-8'), 'zhivoy_set знает --prompt-sha')
    # Z101 Г5: замена, меняющая снимок /try, пишет только с подписью кнопки — передаёт её zhivoy_set и без неё стопорит до записи и коммита
    # С9: СТОП без подписи — только при включённом замке (поведение — tools/ops/tests/test_prompt_swap_zamok.py), до записи и коммита
    check("cmd += ['--podpis', a.podpis]" in ps and "if nuzhna_podpis(nashi, a, pointer):" in ps
          and ps.index("if nuzhna_podpis(nashi, a, pointer):") < ps.index("git(koren, 'add', '--', *sorted(P['fajly']))"),
          'prompt_swap: --podpis передаётся, без него --zapis с заменой снимка при замке — СТОП до записи')


if __name__ == '__main__':
    sys.exit(main())
