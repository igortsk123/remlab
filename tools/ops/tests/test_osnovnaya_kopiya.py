"""Z180-ochered-s13: основная копия не должна быть грязной по ОТСЛЕЖИВАЕМЫМ файлам (грабля 30.12 07:34: строка заголовка plan-zadach.md в основной копии не дала push-direktora обновить копию, отстала на 45 коммитов).
Проверка обхода: git status --porcelain -uno непусто > 10 мин → ОДНА строка директору со списком и возрастом, повтор не чаще раза в 30 мин, ничего не откатывает, сбой git не роняет обход,
сухие режимы ничего не пишут. Настоящий git — на временном репозитории (tmp_path); живая основная копия не трогается."""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import osnovnaya_kopiya_chistota as OK  # noqa: E402

GIT = ['git', '-c', 'user.email=t@t', '-c', 'user.name=t']


def _git(d, *a):
    subprocess.run(GIT + list(a), cwd=d, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    d = tmp_path / 'osn'
    d.mkdir()
    _git(d, 'init', '-q', '-b', 'main')
    (d / 'plan.md').write_text('# План · вт 29 дек\n', encoding='utf-8')
    (d / 'a.py').write_text('x = 1\n', encoding='utf-8')
    _git(d, 'add', '-A')
    _git(d, 'commit', '-q', '-m', 'one')
    return d


def _zapusk_lokalno(d):
    """Подмена запуска на pakardev: та же команда, но на временном репозитории."""
    def z(m, kom, vhod):
        r = subprocess.run(['bash', '-c', kom.replace(OK.PUT, str(d), 1)], capture_output=True, text=True)
        return r.returncode, r.stdout
    return z


def _komanda(d):
    return OK.komanda(str(d))


def _vyvod(d):
    r = subprocess.run(['bash', '-c', _komanda(d)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _starit(f, minut, teper):
    os.utime(f, (teper - minut * 60, teper - minut * 60))


def test_chisto_molchit(repo):
    assert OK.stroka(_vyvod(repo), 1e9, {}) is None


def test_izmenen_otslezhivaemyj_starshe_10_min_stroka_so_spiskom_i_vozrastom(repo):
    f = repo / 'plan.md'
    f.write_text('# План · ср 30 дек\n', encoding='utf-8')
    teper = f.stat().st_mtime + 25 * 60
    s = OK.stroka(_vyvod(repo), teper, {})
    assert s and 'plan.md' in s and ' M' not in s and '25 мин' in s and 'Сама ничего не откатываю' in s
    assert '1 шт.' in s


def test_mladshe_10_min_molchit(repo):
    f = repo / 'plan.md'
    f.write_text('новое\n', encoding='utf-8')
    teper = f.stat().st_mtime + 9 * 60
    assert OK.stroka(_vyvod(repo), teper, {}) is None
    assert OK.stroka(_vyvod(repo), teper + 120, {}) is not None      # 11 мин — уже строка


def test_tolko_neotslezhivaemye_molchit(repo):
    (repo / 'novyj.txt').write_text('скретч\n', encoding='utf-8')
    (repo / 'dir').mkdir()
    (repo / 'dir' / 'b.txt').write_text('b\n', encoding='utf-8')
    teper = (repo / 'novyj.txt').stat().st_mtime + 3600
    assert OK.stroka(_vyvod(repo), teper, {}) is None


def test_pycache_i_pyc_ne_schitayutsya(repo):
    (repo / '__pycache__').mkdir()
    pyc = repo / '__pycache__' / 'a.cpython-314.pyc'
    pyc.write_bytes(b'1')
    _git(repo, 'add', '-f', '__pycache__/a.cpython-314.pyc')
    _git(repo, 'commit', '-q', '-m', 'pyc')
    pyc.write_bytes(b'2')
    teper = pyc.stat().st_mtime + 3600
    assert 'M' in subprocess.run(['git', 'status', '--porcelain', '-uno'], cwd=repo, capture_output=True, text=True).stdout      # git его видит
    assert OK.stroka(_vyvod(repo), teper, {}) is None                                                                          # мы — нет


def test_udalennyj_otslezhivaemyj_tozhe_gryaz(repo):
    os.remove(repo / 'a.py')
    teper = (repo / 'plan.md').stat().st_mtime + 40 * 60
    s = OK.stroka(_vyvod(repo), teper, {'x': 1})
    assert s is None      # первый раз увидели «сейчас»: возраста нет, молчим до порога
    sost = {}
    OK.stroka(_vyvod(repo), 1000.0, sost)
    s = OK.stroka(_vyvod(repo), 1000.0 + 11 * 60, sost)
    assert s and 'a.py' in s and ' D' in s.replace('(D', ' D')


def test_spisok_obrezan_i_starshie_pervymi(repo):
    teper = 2e9
    for i in range(12):
        (repo / f'f{i}.py').write_text('1\n', encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'many')
    for i in range(12):
        f = repo / f'f{i}.py'
        f.write_text('2\n', encoding='utf-8')
        _starit(f, 20 + i, teper)
    s = OK.stroka(_vyvod(repo), teper, {})
    assert '12 шт.' in s and 'и ещё 4' in s and 'f11.py' in s and s.index('f11.py') < s.index('f10.py') and 'f0.py' not in s


def test_meshayushchij_obnovleniyu_pomechen_i_pervyj(repo):
    d = repo
    _git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    (d / 'plan.md').write_text('чужая правка\n', encoding='utf-8')
    (d / 'a.py').write_text('x = 5\n', encoding='utf-8')
    _git(d, 'checkout', '-q', '-b', 'tmp')
    _git(d, 'stash', '-q')
    (d / 'plan.md').write_text('# План · ср\n', encoding='utf-8')
    _git(d, 'commit', '-q', '-am', 'upstream')
    _git(d, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    _git(d, 'checkout', '-q', 'main')
    (d / 'plan.md').write_text('локальная\n', encoding='utf-8')
    (d / 'a.py').write_text('x = 7\n', encoding='utf-8')
    teper = (d / 'plan.md').stat().st_mtime + 30 * 60
    _starit(d / 'a.py', 60, teper)      # a.py старше, но plan.md мешает обновлению — идёт первым
    s = OK.stroka(_vyvod(d), teper, {})
    assert s.index('plan.md') < s.index('a.py') and 'мешает обновлению до main' in s.split('a.py')[0]


def test_povtor_ne_chashche_30_min_cherez_pisat_direktoru(repo):
    f = repo / 'plan.md'
    f.write_text('новое\n', encoding='utf-8')
    teper = f.stat().st_mtime + 20 * 60
    zapisi = []
    sost = {}
    ok = OK.proverit(_zapusk_lokalno(repo), teper, sost)
    assert ok and ok[0] == OK.KLUCH

    def zapusk(m, kom, vhod):
        zapisi.append(kom)
        return 0
    a = O.pisat_direktoru([ok], zapusk, sost, teper, raz_min=O.OSN_KOPIYA_RAZ_MIN)
    b = O.pisat_direktoru([ok], zapusk, sost, teper + 10 * 60, raz_min=O.OSN_KOPIYA_RAZ_MIN)
    c = O.pisat_direktoru([ok], zapusk, sost, teper + 31 * 60, raz_min=O.OSN_KOPIYA_RAZ_MIN)
    assert a[0][1] == 'записано в ХОД' and b[0][1] == 'недавно писали' and c[0][1] == 'записано в ХОД' and len(zapisi) == 2
    assert O.OSN_KOPIYA_RAZ_MIN == 30


def test_vyzdorovel_sostoyanie_ochishchaetsya(repo):
    f = repo / 'plan.md'
    f.write_text('новое\n', encoding='utf-8')
    sost = {}
    OK.stroka(_vyvod(repo), 1000.0, sost)
    assert any(k.startswith(OK.PREFIKS_SOST) for k in sost)
    _git(repo, 'checkout', '--', 'plan.md')
    assert OK.stroka(_vyvod(repo), 5000.0, sost) is None
    assert not any(k.startswith(OK.PREFIKS_SOST) for k in sost)


@pytest.mark.parametrize('rc,out', [(1, 'мусор'), (3, ''), (0, ''), (0, 'без табов\nещё')])
def test_sboj_git_ne_roniet(rc, out):
    assert OK.proverit(lambda m, k, v: (rc, out), 1e9, {}) is None


def test_isklyuchenie_zapuska_ne_roniet():
    def z(m, k, v):
        raise OSError('нет связи')
    assert OK.proverit(z, 1e9, {}) is None


def test_proverka_ne_pishet_i_ne_beret_zamkov(repo):
    """Только чтение: после проверки ни индекс, ни файлы не изменились; команда с --no-optional-locks, без rm/checkout/reset/stash."""
    k = OK.komanda(str(repo))
    assert '--no-optional-locks' in k
    k = k.replace(str(repo), 'REPO')  # путь временной папки может содержать «push» (prepush: ~/.tmp-prepush) — запреты проверяем по самой команде
    for zapret in ('printf', 'send-keys', ' rm ', 'checkout', 'reset', 'stash', 'clean', ' add ', 'commit', 'push', 'fetch', '>>', ' > '):
        assert zapret not in k
    f = repo / 'plan.md'
    f.write_text('грязь\n', encoding='utf-8')
    do = (f.read_text(encoding='utf-8'), os.stat(repo / '.git' / 'index').st_mtime_ns)
    OK.proverit(_zapusk_lokalno(repo), f.stat().st_mtime + 3600, {})
    assert (f.read_text(encoding='utf-8'), os.stat(repo / '.git' / 'index').st_mtime_ns) == do


def test_podklyuchena_v_zhivoj_obhod_i_v_suhuyu_probu():
    src = open(O.__file__, encoding='utf-8').read()
    assert src.count('OK.proverit(') == 2 and 'OSN_KOPIYA_RAZ_MIN' in src
    zhivoj = src[src.index("ok = OK.proverit(zapusk_vyvod, teper, sost)"):]
    assert 'pisat_direktoru([ok]' in zhivoj.split('pustye = ')[0]
    suho = src[src.index("OK.proverit(zapusk_vyvod, teper, {})"):]
    assert 'pisat_direktoru' not in suho.split('return 0')[0]


class _Stop(BaseException):
    """Прерывает main() шаблона сразу после вызова plan-procent (не ловится `except Exception`)."""


def test_obhod_shablon_ne_pishet_zagolovok_osnovnoj_kopii(tmp_path, monkeypatch):
    """Корень 30.12 07:34:02: obhod-shablon звал plan-procent без пути → тот вписывал время в заголовок плана ОСНОВНОЙ копии. Теперь — путь к своей копии файла, сам план не меняется."""
    import importlib.machinery
    import importlib.util
    put = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'bin', 'obhod-shablon')
    ld = importlib.machinery.SourceFileLoader('obhod_shablon_s13', put)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader('obhod_shablon_s13', ld))
    ld.exec_module(m)
    plan = tmp_path / 'plan-zadach.md'
    plan.write_text('# План задач remlab · ≈ 81 % · вт 29 дек, 07:34 Лондон\n\n## П1\nП1.1 · х · 50 % — у\n', encoding='utf-8')
    do = plan.read_text(encoding='utf-8')
    vyzovy = []

    def fake_run(cmd, *a, **kw):
        vyzovy.append(list(cmd))
        if os.path.basename(cmd[0]) == 'plan-procent':
            raise _Stop()
        raise AssertionError('лишний запуск до plan-procent: %r' % (cmd,))
    monkeypatch.setattr(m, 'PLAN', str(plan))
    monkeypatch.setattr(m, 'STATE', str(tmp_path / 'st' / 'obhod-shablon.json'))
    monkeypatch.setattr(m, 'PLAN_KOPIYA', str(tmp_path / 'st' / 'kopiya.md'))
    monkeypatch.setattr(m.subprocess, 'run', fake_run)
    monkeypatch.setattr(sys, 'argv', ['obhod-shablon', '--proba'])
    with pytest.raises(_Stop):
        m.main()
    assert len(vyzovy) == 1 and vyzovy[0][1] == str(tmp_path / 'st' / 'kopiya.md') and vyzovy[0][1] != str(plan)      # путь передан и это НЕ основной план
    assert plan.read_text(encoding='utf-8') == do                                                                          # основной план не тронут
    assert (tmp_path / 'st' / 'kopiya.md').read_text(encoding='utf-8') == do                                              # копия для подсчёта — содержимое плана


def test_vyvod_komandy_na_polnom_puti_s_probelom(tmp_path):
    d = tmp_path / 'a b'
    d.mkdir()
    _git(d, 'init', '-q', '-b', 'main')
    (d / 'x y.md').write_text('1\n', encoding='utf-8')
    _git(d, 'add', '-A')
    _git(d, 'commit', '-q', '-m', 'one')
    f = d / 'x y.md'
    f.write_text('2\n', encoding='utf-8')
    s = OK.stroka(_vyvod(d), f.stat().st_mtime + 15 * 60, {})
    assert s and 'x y.md' in s
