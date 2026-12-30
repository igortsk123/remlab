"""Z1649 · узел Salad находит свой код (правка Z497; находка Z1637 30.12: контроль узла упал «No module named 'tools'»).

Узел получает не репозиторий, а пакет кода `maska_salad.KOD_PUTI` в `KOD_NA_UZLE` и запускает файл `maska_salad.py` из СВОЕЙ рабочей папки, без
PYTHONPATH. Тесты Z497 шли из корня репозитория, где `tools.…` находится и так, — дефект не был виден. Здесь: (1) пакет собирается тем же списком
путей, что уходит на узел, во временную папку; контроль узла (`kontrol`) запускается отдельным процессом из чужой папки с пустым PYTHONPATH и даёт тот же
`kontrol.json`, что дома; (2) по ast — каждый import, достижимый от `maska_salad.py`, разрешается внутри пакета по тем путям поиска, что ставит сам модуль
на узле; чужое (не из репозитория) — только пакеты образа и установки узла (`vyrezka_salad.PAKETY`/`TORCH`) или стандартная библиотека.
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
KONV = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(KONV, '..', '..', '..'))
sys.path[:0] = [p for p in (os.path.dirname(KONV), KONV) if p not in sys.path]
import maska_salad as MS  # noqa: E402

# что уже стоит в образе вырезки (mesh-konv-trial, рецепт — salad-image-recipe) и что ставит сам узел (`vyrezka_salad.postavit`): имена модулей
OBRAZ = {'numpy', 'PIL', 'scipy', 'trimesh', 'cv2'}


def _paket(kuda: str) -> str:
    """Пакет кода, как его соберёт `salad_recount.code_pack` (git archive тех же путей), — из рабочего дерева, чтобы тест видел правку до коммита."""
    spisok = subprocess.run(['git', '-C', REPO, 'ls-files', '-z', '--', *MS.KOD_PUTI], capture_output=True, check=True).stdout.decode().split('\0')
    for rel in filter(None, spisok):
        src = os.path.join(REPO, rel)
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(os.path.join(kuda, rel)), exist_ok=True)
            shutil.copyfile(src, os.path.join(kuda, rel))
    return os.path.join(kuda, 'tools', 'scout', 'konveyer', 'maska_salad.py')


def _env() -> dict:
    e = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
    e['PYTHONPATH'] = ''
    return e


@pytest.fixture(scope='module')
def uzel(tmp_path_factory):
    kod = str(tmp_path_factory.mktemp('maska-kod'))
    chuzhaya = str(tmp_path_factory.mktemp('rabochaya'))
    return {'kod': kod, 'fajl': _paket(kod), 'chuzhaya': chuzhaya}


def test_kontrol_uzla_iz_chuzhoj_papki_bez_pythonpath(uzel, tmp_path):
    """Как на машине: `python -B <пакет>/…/maska_salad.py kontrol <data> <куда>` из другой папки — код находит сам; ответ = домашний контроль байт в байт."""
    kuda = str(tmp_path / 'kontrol')
    r = subprocess.run([sys.executable, '-B', uzel['fajl'], 'kontrol', '-', kuda], cwd=uzel['chuzhaya'], env=_env(), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-1500:]
    from konveyer import na_uzle as NU
    doma = NU.kontrol(str(tmp_path / 'doma'))
    assert open(os.path.join(kuda, 'kontrol.json'), 'rb').read() == open(doma, 'rb').read()


def _puti_uzla(uzel) -> list[str]:
    """Пути поиска модулей на узле — только внутри пакета: что ставит `maska_salad.py` (папка файла первой, как у запуска файлом) и `vyrezka_salad`,
    который `uzel()` импортирует первым делом (он добавляет `salad/trellis` для `mask_import`)."""
    kod_konv = os.path.dirname(uzel['fajl'])
    prog = (f'import json, sys; sys.path.insert(0, {kod_konv!r}); import maska_salad; import vyrezka_salad; '
            f'print(json.dumps(sys.path))')
    r = subprocess.run([sys.executable, '-B', '-c', prog], cwd=uzel['chuzhaya'], env=_env(), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-1500:]
    kod = os.path.realpath(uzel['kod'])
    out = []
    for p in json.loads(r.stdout.strip().splitlines()[-1]):
        rp = os.path.realpath(p)
        if (rp == kod or rp.startswith(kod + os.sep)) and rp not in out:
            out.append(rp)
    return out


def _najti(imya: str, puti: list[str]) -> str | None:
    """Файл модуля `a.b.c` по путям поиска (обычные и пространства имён), как import: первый путь, где есть a, решает."""
    chasti = imya.split('.')
    for p in puti:
        baza = os.path.join(p, *chasti)
        if os.path.isfile(baza + '.py'):
            return baza + '.py'
        if os.path.isdir(baza):
            ini = os.path.join(baza, '__init__.py')
            return ini if os.path.isfile(ini) else baza
    return None



# что исполняется на узле: функции-входы узла по файлам пакета (`maska_salad.main` → `uzel`/`kontrol`); у прочих модулей — только import верхнего уровня
UZEL_VHODY = {
    'tools/scout/konveyer/maska_salad.py': {'main', 'uzel'},
    'tools/scout/konveyer/na_uzle.py': {'kontrol'},
    'tools/scout/konveyer/vyrezka_salad.py': {'postavit', 'na_karte'},
    'tools/scout/salad/cutout_one.py': {'mask_net'},
}


def _importy(fajl: str, funkcii: set[str]) -> list[tuple[str, int]]:
    """import верхнего уровня файла (исполняются при import модуля) и внутри функций `funkcii`: (имя модуля, уровень); `from x import y` даёт и `x.y`."""
    out: list[tuple[str, int]] = []

    def obojti(uzly, vnutri_vhoda: bool):
        for n in uzly:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if n.name in funkcii:
                    obojti(n.body, True)
                continue
            if isinstance(n, ast.ClassDef):
                obojti(n.body, vnutri_vhoda)
                continue
            if isinstance(n, ast.Import):
                out.extend((a.name, 0) for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module != '__future__':
                out.append((n.module or '', n.level))
                out.extend(((n.module + '.' if n.module else '') + a.name, n.level) for a in n.names if a.name != '*')
            for pole in ('body', 'orelse', 'finalbody', 'handlers'):
                obojti(getattr(n, pole, []) or [], vnutri_vhoda)

    obojti(ast.parse(open(fajl, encoding='utf-8').read(), fajl).body, False)
    return out


def test_vse_importy_uzla_razreshayutsya_v_pakete(uzel):
    """По ast: каждый import, который исполнится на узле, находится в пакете по путям поиска самого модуля; чужое — только образ и установка узла."""
    puti = _puti_uzla(uzel)
    kod = os.path.realpath(uzel['kod'])
    assert kod in puti, f'корня пакета нет в путях поиска узла: {puti}'
    vse_repo = [os.path.join(REPO, os.path.relpath(p, kod)) for p in puti]
    import vyrezka_salad as VS
    razreshennye = OBRAZ | {x.split('==')[0].replace('-', '_') for x in (*VS.PAKETY, *VS.TORCH)}
    ochered, vidno, chuzhie, net = [os.path.realpath(uzel['fajl'])], set(), set(), []
    while ochered:
        f = ochered.pop()
        if f in vidno or not f.endswith('.py'):
            continue
        vidno.add(f)
        rel = os.path.relpath(f, kod)
        for imya, uroven in _importy(f, UZEL_VHODY.get(rel, set())):
            if uroven:
                baza = os.path.dirname(f)
                for _ in range(uroven - 1):
                    baza = os.path.dirname(baza)
                najden = _najti(imya, [baza]) if imya else os.path.join(baza, '__init__.py')
                if najden and os.path.isfile(najden):
                    ochered.append(os.path.realpath(najden))
                continue
            verh = imya.split('.')[0]
            if verh in sys.stdlib_module_names:
                continue
            najden = _najti(imya, puti)
            if najden:
                if os.path.isfile(najden):
                    ochered.append(os.path.realpath(najden))
                continue
            if _najti(verh, puti):
                continue                      # `from пакет import имя`: имя — функция/класс, не модуль
            if _najti(imya, vse_repo) or _najti(verh, vse_repo):
                net.append(f'{rel}: {imya} — есть в репозитории, но не в пакете узла')
            else:
                chuzhie.add(verh)
    assert not net, '\n'.join(net)
    assert not sorted(chuzhie - razreshennye), f'узел импортирует то, чего нет в образе и в установке узла: {sorted(chuzhie - razreshennye)}'
    dostignuty = {os.path.relpath(f, kod) for f in vidno}
    assert set(UZEL_VHODY) <= dostignuty, sorted(set(UZEL_VHODY) - dostignuty)   # обход дошёл до всех входов узла


def test_moduli_uzla_importiruyutsya_iz_paketa(uzel):
    """Вживую: модули узла импортируются из пакета (чужая папка, пустой PYTHONPATH); чего дома нет из пакетов узла (torch…) — не ошибка пакета."""
    kod_konv = os.path.dirname(uzel['fajl'])
    prog = ('import importlib, json, sys; sys.path.insert(0, ' + repr(kod_konv) + '); import maska_salad; out = {}\n'
            'for m in ("konveyer.na_uzle", "vyrezka_salad", "cutout_one", "tools.scout.konveyer.kontrakt"):\n'
            '    try:\n'
            '        mod = importlib.import_module(m); out[m] = ["ok", mod.__file__]\n'
            '    except ModuleNotFoundError as e:\n'
            '        out[m] = ["net", e.name]\n'
            'print(json.dumps(out))')
    r = subprocess.run([sys.executable, '-B', '-c', prog], cwd=uzel['chuzhaya'], env=_env(), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-1500:]
    import vyrezka_salad as VS
    razreshennye = OBRAZ | {x.split('==')[0].replace('-', '_') for x in (*VS.PAKETY, *VS.TORCH)}
    kod = os.path.realpath(uzel['kod'])
    for m, (itog, chto) in json.loads(r.stdout.strip().splitlines()[-1]).items():
        if itog == 'ok':
            assert os.path.realpath(chto).startswith(kod + os.sep), f'{m} взят не из пакета узла: {chto}'
        else:
            assert chto.split('.')[0] in razreshennye, f'{m}: нет модуля {chto} — его нет ни в пакете узла, ни в образе'
