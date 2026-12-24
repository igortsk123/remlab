"""Сторож экономии минут CI (Z117, plan.md § 5 п. А–Г; владелец TG 5332/5334): сокращать минуты можно, терять проверки — нельзя.
  + `ci-obyazatelnye.txt` — снимок job и шагов `ci.yml` до сокращений; каждая строка снимка есть в нынешнем файле (`comm -23 снимок нынешние` пуст). Убрать или переименовать
    проверку — осознанно: сперва строка уходит из снимка (`python tools/ops/tests/test_ci_minuty.py --obnovit` пересобирает снимок целиком) и это видно в разности коммита;
  + п. А: у каждого тестового job шаг «Остановить запуск» с `failure()`, правом `actions: write` и выключателем `CI_STOP`; job'ы выкладки образов и без тестов его не получают.
  python tools/ops/tests/test_ci_minuty.py   (CI, job ops; pytest тоже подберёт)"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
SNIMOK = os.path.join(ROOT, 'tools', 'ops', 'ci-obyazatelnye.txt')
STOP_JOBY = ['gate', 'e2e', 'db-init', 'solver', 'floorplan', 'scout-render', 'ops', 'scout-orient', 'scout-selftest', 'ruff']   # тестовые job: красный гасит запуск
BEZ_STOP = ['changes', 'plan-evidence', 'draft-image', 'image', 'image-amd64', 'image-manifest']                              # решение/маяк/сборка образов: отмена посреди публикации опаснее


def _jobs():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)['jobs']


def _metka(shag):
    """Устойчивая подпись шага: имя, иначе первая строка команды, иначе `uses`; пробелы сжаты, длина ≤ 110."""
    t = shag.get('name') or (shag.get('run') or '').strip().split('\n')[0] or shag.get('uses') or '?'
    return re.sub(r'\s+', ' ', str(t)).strip()[:110]


def snimok(jobs) -> list:
    res = set()
    for imya, j in jobs.items():
        res.add(f'job {imya}')
        for s in j.get('steps') or []:
            res.add(f'shag {_metka(s)}')
    return sorted(res)


def test_ni_odna_proverka_ne_propala():
    nuzhnye = [s for s in open(SNIMOK, encoding='utf-8').read().split('\n') if s]
    est = set(snimok(_jobs()))
    propalo = [s for s in nuzhnye if s not in est]
    assert not propalo, f'из ci.yml пропали job/шаги (comm -23 снимок нынешние): {propalo[:8]}'


def test_stop_pri_pervom_krasnom():
    jobs = _jobs()
    for imya in STOP_JOBY:
        j = jobs[imya]
        shagi = [s for s in j['steps'] if (s.get('name') or '').startswith('Остановить запуск')]
        assert len(shagi) == 1, f'{imya}: шаг остановки должен быть один'
        s = shagi[0]
        assert 'failure()' in s['if'] and "CI_STOP != 'off'" in s['if'], f'{imya}: условие'
        assert 'gh run cancel' in s['run'] and s['env']['GH_TOKEN'], f'{imya}: команда'
        assert j['steps'][-1] is s, f'{imya}: шаг остановки последний (иначе не увидит красный конец job)'
        assert j['permissions'].get('actions') == 'write' and j['permissions'].get('contents') == 'read', f'{imya}: права'
    for imya in BEZ_STOP:
        assert not any((s.get('name') or '').startswith('Остановить запуск') for s in jobs[imya].get('steps') or []), f'{imya}: останавливать запуск не должен'


def test_vse_job_razobrany():
    """Новый job — осознанно: либо тестовый (получает шаг остановки), либо в списке без остановки."""
    neizvestnye = set(_jobs()) - set(STOP_JOBY) - set(BEZ_STOP)
    assert not neizvestnye, f'новый job {sorted(neizvestnye)}: добавьте в STOP_JOBY (тестовый) или BEZ_STOP (с причиной) в test_ci_minuty.py'


if __name__ == '__main__':
    if '--obnovit' in sys.argv:
        # необязательный аргумент после флага — путь к ci.yml, с которого снимать (первый снимок — с коммита до сокращений: git show <база>:.github/workflows/ci.yml)
        i = sys.argv.index('--obnovit')
        if len(sys.argv) > i + 1:
            CI = sys.argv[i + 1]
        with open(SNIMOK, 'w', encoding='utf-8') as f:
            f.write('\n'.join(snimok(_jobs())) + '\n')
        print('снимок пересобран:', len(snimok(_jobs())), 'строк')
        sys.exit(0)
    oshibok = 0
    for nm, fn in sorted(globals().items()):
        if nm.startswith('test_') and callable(fn):
            try:
                fn()
                print('OK  ', nm)
            except AssertionError as e:
                oshibok += 1
                print('FAIL', nm, e)
    print('test_ci_minuty: ошибок', oshibok)
    sys.exit(1 if oshibok else 0)
