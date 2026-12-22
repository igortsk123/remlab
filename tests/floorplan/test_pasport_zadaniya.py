"""T-20261206-19 (уборка /try, Astra otvet-1 § 1 Г): атомарная установка результата полного пути (`try_polnyj.install`) и паспорт задания (`etazhi/pasport_zadaniya.py`).

Проверяется:
  • обрыв посреди копирования нового комплекта (любой файл, папка overlay) оставляет прежний комплект целиком, временных папок не остаётся; повтор ставит новый целиком;
  • след оборванной установки (прежняя overlay отодвинута, новой нет; брошенная `.ustanovka-*`) подбирается следующей установкой;
  • прежнее поведение установки не изменилось (копия прежнего в `put-agent`, ярлык листа в `table.tsv`, чужая привязка снимается, чужие файлы overlay остаются);
  • паспорт: SHA HEAD и «грязная ли» (по `tools/`) на настоящем git-репозитории во временной папке, хеш правил меняется при правке файла правил, хеш промпта снимка, хеш входной картинки;
  • `zapisat` не бросает, когда git/снимка/картинки нет (причина в `oshibki`); `try_polnyj.step` пишет `pasport.json` рядом с итогом и не падает, если паспорт не собрался.
Модель, сеть и платные вызовы не зовутся."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'floorplan'))
sys.path.insert(1, str(ROOT / 'tools' / 'floorplan' / 'etazhi'))
import kadr_proverki  # noqa: E402
import pasport_zadaniya as pz  # noqa: E402
import try_ploshchad  # noqa: E402
import try_polnyj as tp  # noqa: E402

NABOR = ('plan-clean.json', 'overlay.json', 'guard.json')


def jdump(p: Path, v) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(v, ensure_ascii=False), encoding='utf-8')


def make_opus(tmp_path):
    """Папка итога задания: прежний комплект раннера (`old`), результат полного пути в `polnyj/` (`new`), `run/table.tsv`."""
    opus, run = tmp_path / 'opus', tmp_path / 'run'
    run.mkdir()
    (run / 'table.tsv').write_text('# шапка\nлист\tярлык\tx\ntry-AbCd\tпроверено\t—\n', encoding='utf-8')
    for n in NABOR:
        jdump(opus / n, {'old': n})
    jdump(opus / 'overlay' / 'fit.json', {'scale_px_per_unit_cm': 9.0})
    (opus / 'overlay' / 'walls.csv').write_text('old\n', encoding='utf-8')
    (opus / 'overlay' / 'tolko-v-starom.txt').write_text('stay\n', encoding='utf-8')
    wd = opus / 'polnyj'
    for n in NABOR:
        jdump(wd / n, {'new': n})
    jdump(wd / 'overlay' / 'fit.json', {'scale_px_per_unit_cm': 0.5})
    (wd / 'overlay' / 'walls.csv').write_text('new\n', encoding='utf-8')
    jdump(wd / tp.ITOG, {'verdict': 'звонок Ст', 'zvonki': ['Ст'], 'spravka': [], 'note': ''})
    return opus, run



def vse(opus: Path) -> dict:
    """ВЕСЬ итог: путь → байты (ссылки — как цель)."""
    out = {}
    for p in sorted(Path(opus).rglob('*')):
        if p.is_symlink():
            out[str(p.relative_to(opus))] = ('->', str(p.readlink()))
        elif p.is_file():
            out[str(p.relative_to(opus))] = p.read_bytes()
    return out


def metka(run: Path) -> str:
    return (run / 'table.tsv').read_text(encoding='utf-8').splitlines()[2].split('\t')[1]


def musor(opus: Path) -> list:
    return sorted(p.name for p in opus.parent.iterdir() if p.name.startswith(opus.name + tp.USTANOVKA) or p.name == opus.name + tp.PREZHNYJ)


# Все шаги установки, на каждом из которых проверяется обрыв (после КАЖДОГО промежуточного действия). Новый шаг в коде без строки здесь — падает test_steps_are_all_covered.
TOCHKI = ['nachalo', 'kopiya', 'rezerv-plan-clean.json', 'fajl-plan-clean.json', 'rezerv-overlay.json', 'fajl-overlay.json', 'rezerv-guard.json', 'fajl-guard.json',
          'rezerv-overlay', 'overlay', 'privyazka', 'ustanovleno-v-kopii', 'pasport-v-kopii', 'posle-obmena']


@pytest.fixture
def staryj_i_novyj(tmp_path):
    """(opus, run, OLD, NEW): итог до установки, ярлык до, снимок до и снимок того, что даёт обычная установка (на отдельной копии)."""
    (tmp_path / 'ref').mkdir()
    ref_opus, ref_run = make_opus(tmp_path / 'ref')
    tp.install(ref_opus, ref_run)
    (tmp_path / 'rab').mkdir()
    opus, run = make_opus(tmp_path / 'rab')
    return opus, run, vse(opus), vse(ref_opus)


def test_install_switches_whole_set_and_keeps_old_copy(tmp_path):
    opus, run = make_opus(tmp_path)
    itog = tp.install(opus, run)
    assert itog['verdict'] == 'звонок Ст'
    for n in NABOR:
        assert json.loads((opus / n).read_text(encoding='utf-8')) == {'new': n}
        assert json.loads((opus / tp.PUT_AGENT / n).read_text(encoding='utf-8')) == {'old': n}                          # прежнее — рядом
    assert json.loads((opus / 'overlay' / 'fit.json').read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == 0.5
    assert (opus / 'overlay' / 'walls.csv').read_text(encoding='utf-8') == 'new\n'
    assert (opus / 'overlay' / 'tolko-v-starom.txt').exists()                                                           # как прежде: слияние папок, чужие файлы не пропадают
    assert json.loads((opus / tp.PUT_AGENT / 'overlay' / 'fit.json').read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == 9.0
    assert metka(run) == 'звонок Ст'                                    # ярлык листа заменён
    assert musor(opus) == []                                                                                            # временных папок рядом не осталось
    tp.install(opus, run)                                                                                              # повтор не затирает копию раннера
    assert json.loads((opus / tp.PUT_AGENT / 'guard.json').read_text(encoding='utf-8')) == {'old': 'guard.json'}


def test_install_drops_stale_fit_when_full_path_has_none(tmp_path):
    opus, run = make_opus(tmp_path)
    (opus / 'polnyj' / 'overlay' / 'fit.json').unlink()
    tp.install(opus, run)
    assert not (opus / 'overlay' / 'fit.json').exists()
    assert json.loads((opus / tp.PUT_AGENT / 'fit.json.agent').read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == 9.0
    assert (opus / 'overlay' / 'walls.csv').read_text(encoding='utf-8') == 'new\n'


def test_steps_are_all_covered(tmp_path, monkeypatch):
    opus, run = make_opus(tmp_path)
    seen = []
    monkeypatch.setattr(tp, '_kontrol_hook', seen.append)
    tp.install(opus, run)
    assert seen == TOCHKI


def test_exchange_swaps_two_folders_in_one_call(tmp_path):
    a, b = tmp_path / 'a', tmp_path / 'b'
    for d, v in ((a, 'A'), (b, 'B')):
        d.mkdir()
        (d / 'f.txt').write_text(v, encoding='utf-8')
    tp._obmen(a, b)                                                                                                    # на этой файловой системе обмен должен работать: иначе установка уходит на запасной путь
    assert (a / 'f.txt').read_text(encoding='utf-8') == 'B' and (b / 'f.txt').read_text(encoding='utf-8') == 'A'


@pytest.mark.parametrize('tochka', TOCHKI)
def test_cut_after_every_step_leaves_whole_old_or_whole_new(staryj_i_novyj, monkeypatch, tochka):
    """Исключение на каждом шаге: итог — целиком прежний (шаги до обмена) или целиком новый (после обмена), ничего «наполовину»; повторная установка доводит до нового."""
    opus, run, OLD, NEW = staryj_i_novyj

    def hook(shag):
        if shag == tochka:
            raise OSError(5, f'обрыв после {shag}')
    monkeypatch.setattr(tp, '_kontrol_hook', hook)
    with pytest.raises(tp.PosleObmena if tochka == 'posle-obmena' else OSError, match='обрыв'):
        tp.install(opus, run)
    assert vse(opus) == (NEW if tochka == 'posle-obmena' else OLD)
    assert metka(run) == 'проверено'                                                                                   # ярлык листа — отдельный файл, меняется последним
    assert musor(opus) == []
    monkeypatch.setattr(tp, '_kontrol_hook', None)
    tp.install(opus, run)
    assert vse(opus) == NEW and metka(run) == 'звонок Ст'                                                              # повтор: целиком новый и ярлык доведён


@pytest.mark.parametrize('tochka', TOCHKI)
def test_killed_process_after_every_step_then_recovers(staryj_i_novyj, tochka):
    """Процесс убит (os._exit) на каждом шаге — без finally и без исключений: итог целый, брошенное убирает следующая установка."""
    opus, run, OLD, NEW = staryj_i_novyj
    kod = ('import os, sys\nsys.path.insert(0, sys.argv[1])\nimport try_polnyj as tp\n'
           'tp._kontrol_hook = lambda s: os._exit(9) if s == sys.argv[4] else None\ntp.install(sys.argv[2], sys.argv[3])\n')
    r = subprocess.run([sys.executable, '-c', kod, str(ROOT / 'tools' / 'floorplan'), str(opus), str(run), tochka], capture_output=True, text=True)
    assert r.returncode == 9, r.stderr
    assert vse(opus) == (NEW if tochka == 'posle-obmena' else OLD)
    assert metka(run) == 'проверено'
    tp.install(opus, run)
    assert vse(opus) == NEW and metka(run) == 'звонок Ст' and musor(opus) == []


@pytest.mark.parametrize('tochka', TOCHKI + ['mezhdu-pereimenovaniyami'])
def test_fallback_without_exchange_cut_after_every_step(staryj_i_novyj, monkeypatch, tochka):
    """Файловая система без обмена: запасной путь из двух переименований. Обрыв между ними — единственное окно (итога нет на месте), его закрывает следующая установка."""
    opus, run, OLD, NEW = staryj_i_novyj

    def net_obmena(a, b):
        raise OSError(38, 'нет обмена')
    monkeypatch.setattr(tp, '_obmen', net_obmena)
    seen = []

    def hook(shag):
        seen.append(shag)
        if shag == tochka:
            raise OSError(5, f'обрыв после {shag}')
    monkeypatch.setattr(tp, '_kontrol_hook', hook)
    if tochka == 'mezhdu-pereimenovaniyami':
        # обрыв в окне: прежний итог уже отодвинут в `.prezhnij`, а новый ещё не встал — комплекта на месте НЕТ (честно, запасной путь)
        with pytest.raises(OSError, match='обрыв'):
            tp.install(opus, run)
        assert not opus.exists() and (opus.parent / (opus.name + tp.PREZHNYJ)).exists()
        # Astra otvet-9: восстановление — ТОЛЬКО повторным публичным install() (раньше он падал: itog читался до восстановления); ручных вызовов `_podobrat_ostatki` нет
        monkeypatch.setattr(tp, '_kontrol_hook', None)
        itog = tp.install(opus, run)
        assert itog['verdict'] == 'звонок Ст' and vse(opus) == NEW and musor(opus) == []
    else:
        with pytest.raises(tp.PosleObmena if tochka == 'posle-obmena' else OSError, match='обрыв'):
            tp.install(opus, run)
        assert vse(opus) == (NEW if tochka == 'posle-obmena' else OLD)
    monkeypatch.setattr(tp, '_kontrol_hook', None)
    tp.install(opus, run)
    assert vse(opus) == NEW and metka(run) == 'звонок Ст' and musor(opus) == []


@pytest.mark.parametrize('tochka', TOCHKI + ['mezhdu-pereimenovaniyami'])
def test_killed_process_on_fallback_path_public_install_recovers(staryj_i_novyj, tochka):
    """Запасной путь (нет обмена), процесс убит `os._exit` на каждом шаге, включая окно между переименованиями (opus нет на месте): СЛЕДУЮЩИЙ публичный install() проходит сам
    и даёт целый новый комплект; сразу после убийства итог — целый прежний (или целый новый после переименований), кроме самого окна."""
    opus, run, OLD, NEW = staryj_i_novyj
    kod = ('import os, sys\nsys.path.insert(0, sys.argv[1])\nimport try_polnyj as tp\n'
           'def net(a, b):\n    raise OSError(38, "нет обмена")\ntp._obmen = net\n'
           'tp._kontrol_hook = lambda s: os._exit(9) if s == sys.argv[4] else None\ntp.install(sys.argv[2], sys.argv[3])\n')
    r = subprocess.run([sys.executable, '-c', kod, str(ROOT / 'tools' / 'floorplan'), str(opus), str(run), tochka], capture_output=True, text=True)
    assert r.returncode == 9, r.stderr
    if tochka == 'mezhdu-pereimenovaniyami':
        assert not opus.exists()                                                                                       # окно: комплекта на месте нет (честно)
    elif tochka != 'posle-obmena':
        assert vse(opus) == OLD
    itog = tp.install(opus, run)                                                                                       # ничего вручную: install() сам подбирает остатки и ставит
    assert itog['verdict'] == 'звонок Ст' and vse(opus) == NEW and metka(run) == 'звонок Ст' and musor(opus) == []


def test_install_picks_up_leftovers_of_a_killed_install(staryj_i_novyj):
    """Брошенные временные папки (старые pid) и `.prezhnij` при целом opus — убираются, итог не меняется до новой установки."""
    opus, run, OLD, NEW = staryj_i_novyj
    junk = opus.parent / f'{opus.name}{tp.USTANOVKA}4242'
    junk.mkdir()
    (junk / 'guard.json').write_text('{"полу": 1}', encoding='utf-8')
    (opus.parent / (opus.name + tp.PREZHNYJ)).mkdir()
    assert vse(opus) == OLD
    tp.install(opus, run)
    assert vse(opus) == NEW and musor(opus) == []


# ── паспорт ───────────────────────────────────────────────────────────────────

def git(repo: Path, *args: str) -> str:
    return subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / 'repo'
    (r / 'tools' / 'floorplan' / 'etazhi' / 'rules').mkdir(parents=True)
    (r / 'tools' / 'scout' / 'rules').mkdir(parents=True)
    (r / 'docs').mkdir()
    (r / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'a.json').write_text('{"a": 1}', encoding='utf-8')
    (r / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'b.json').write_text('{"b": 2}', encoding='utf-8')
    (r / 'tools' / 'scout' / 'rules' / 'try-vtoroj-prohod.json').write_text('{"enabled": false}', encoding='utf-8')
    (r / 'tools' / 'floorplan' / 'etazhi' / 'zamena.json').write_text('{"gates": 1}', encoding='utf-8')                   # настройки рядом с кодом (ворота замены) — Astra otvet-9: входят в хеш
    (r / 'tools' / 'floorplan' / 'try_scale_rules.json').write_text('{"s": 1}', encoding='utf-8')
    (r / 'tools' / 'scout' / 'rules' / 'drugoe.json').write_text('{}', encoding='utf-8')                                  # не правила /try — в хеш не входит
    (r / 'tools' / 'x.py').write_text('x = 1\n', encoding='utf-8')
    (r / 'docs' / 'a.md').write_text('a\n', encoding='utf-8')
    git(r, 'init', '-q')
    git(r, 'add', '-A')
    git(r, 'commit', '-q', '-m', 'c1')
    return r


def make_snap(tmp_path, text='промпт v1\n'):
    snap = tmp_path / 'snap'
    (snap / 'planwalk-src' / 'repo' / 'docs').mkdir(parents=True, exist_ok=True)
    (snap / 'planwalk-src' / 'repo' / 'docs' / 'PROMPT.md').write_text(text, encoding='utf-8')
    return {'dir': str(snap), 'name': 'snap', 'sums_sha': 'a' * 64, 'files': 1, 'date': ''}


def test_pasport_code_sha_and_dirty_flag(tmp_path, repo):
    p = pz.sobrat(repo=repo)
    assert p['kod']['sha'] == git(repo, 'rev-parse', 'HEAD') and p['kod']['gryaznaya'] is False and p['kod']['izmeneno'] == []
    (repo / 'tools' / 'x.py').write_text('x = 2\n', encoding='utf-8')                                                    # правка отслеживаемого файла в tools/
    p = pz.sobrat(repo=repo)
    assert p['kod']['gryaznaya'] is True and p['kod']['izmeneno'] == ['tools/x.py'] and p['kod']['sha'] == git(repo, 'rev-parse', 'HEAD')
    git(repo, 'checkout', '--', 'tools/x.py')
    (repo / 'tools' / 'novyj.py').write_text('y\n', encoding='utf-8')                                                    # новый (неотслеживаемый) файл в tools/ — тоже «грязная»
    assert pz.sobrat(repo=repo)['kod']['gryaznaya'] is True
    (repo / 'tools' / 'novyj.py').unlink()
    (repo / 'docs' / 'a.md').write_text('b\n', encoding='utf-8')                                                         # вне tools/ — не считается
    assert pz.sobrat(repo=repo)['kod']['gryaznaya'] is False


def test_pasport_rules_hash_changes_with_any_rules_file(tmp_path, repo):
    h0 = pz.sobrat(repo=repo)['pravila']
    assert h0['chislo'] == 5 and set(h0['fajly']) == {'tools/floorplan/etazhi/rules/a.json', 'tools/floorplan/etazhi/rules/b.json', 'tools/scout/rules/try-vtoroj-prohod.json',
                                                      'tools/floorplan/etazhi/zamena.json', 'tools/floorplan/try_scale_rules.json'}
    assert h0['hesh'] == pz.sobrat(repo=repo)['pravila']['hesh']                                                         # стабилен
    (repo / 'tools' / 'scout' / 'rules' / 'drugoe.json').write_text('{"z": 1}', encoding='utf-8')
    assert pz.sobrat(repo=repo)['pravila']['hesh'] == h0['hesh']                                                         # чужие правила не входят
    (repo / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'b.json').write_text('{"b": 3}', encoding='utf-8')
    h1 = pz.sobrat(repo=repo)['pravila']
    assert h1['hesh'] != h0['hesh'] and h1['fajly']['tools/floorplan/etazhi/rules/b.json'] != h0['fajly']['tools/floorplan/etazhi/rules/b.json']
    (repo / 'tools' / 'scout' / 'rules' / 'try-vtoroj-prohod.json').write_text('{"enabled": true}', encoding='utf-8')
    h2 = pz.sobrat(repo=repo)['pravila']['hesh']
    assert h2 != h1['hesh']
    (repo / 'tools' / 'floorplan' / 'etazhi' / 'zamena.json').write_text('{"gates": 2}', encoding='utf-8')               # правка ворот замены меняет хеш
    h3 = pz.sobrat(repo=repo)['pravila']['hesh']
    assert h3 != h2
    (repo / 'tools' / 'floorplan' / 'try_scale_rules.json').write_text('{"s": 2}', encoding='utf-8')
    assert pz.sobrat(repo=repo)['pravila']['hesh'] != h3


def test_pasport_rules_hash_of_this_repo_includes_zamena_and_try_rules():
    f = pz.pravila(ROOT, [])['fajly']
    assert 'tools/floorplan/etazhi/zamena.json' in f and 'tools/scout/rules/try-vtoroj-prohod.json' in f and 'tools/floorplan/etazhi/storozh_rules.json' in f
    assert 'tools/floorplan/try_sverka_rules.json' in f and 'tools/scout/rules/okno-lodzhiya.json' in f and all(v for v in f.values())


def test_pasport_takes_code_and_rules_at_start_not_at_write(tmp_path, repo):
    """Astra otvet-9: SHA/грязная/хеш правил — со СТАРТА; сдвиг рабочей копии за время задания виден в `sdvig`, но в `kod`/`pravila` остаётся старт."""
    start = pz.snyat_start(repo=repo, gde='тест')
    sha0, h0 = git(repo, 'rev-parse', 'HEAD'), start['pravila']['hesh']
    p = pz.sobrat(repo=repo, start=start)
    assert p['kod']['sha'] == sha0 and p['sdvig'] is False and p['start'] == {'kogda': start['kogda'], 'gde': 'тест', 'sek': start['sek']}
    (repo / 'tools' / 'floorplan' / 'etazhi' / 'zamena.json').write_text('{"gates": 9}', encoding='utf-8')              # во время задания правку внесли и закоммитили → HEAD сдвинулся
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'c2')
    p = pz.sobrat(repo=repo, start=start)
    assert p['kod']['sha'] == sha0 and p['pravila']['hesh'] == h0                                                        # паспорт — про старт
    assert p['kod_pri_zapisi']['sha'] == git(repo, 'rev-parse', 'HEAD') != sha0 and p['sdvig'] is True
    q = pz.sobrat(repo=repo)                                                                                             # без старта — снимает при записи и честно пишет, где
    assert q['start']['gde'] == 'pri-zapisi' and q['kod']['sha'] == git(repo, 'rev-parse', 'HEAD') and q['sdvig'] is False
    pz.zapisat(tmp_path, repo=repo, start=start)
    assert json.loads((tmp_path / pz.PASPORT).read_text(encoding='utf-8'))['sdvig'] is True


def test_pasport_prompt_and_input_hashes(tmp_path, repo):
    sheet = tmp_path / 'list.jpg'
    sheet.write_bytes(b'\xff\xd8kartinka')
    p = pz.sobrat(snap=make_snap(tmp_path), sheet=sheet, repo=repo)
    assert p['prompt'] == {'snimok': 'snap', 'papka': str(tmp_path / 'snap'), 'sums_sha': 'a' * 64, 'prompt_sha': hashlib.sha256('промпт v1\n'.encode('utf-8')).hexdigest()}
    assert p['vhod'] == {'fajl': 'list.jpg', 'sha256': hashlib.sha256(b'\xff\xd8kartinka').hexdigest(), 'bajt': len(b'\xff\xd8kartinka')}
    assert p['oshibki'] == []
    (tmp_path / 'snap' / 'planwalk-src' / 'repo' / 'docs' / 'PROMPT.md').write_text('промпт v2\n', encoding='utf-8')
    assert pz.sobrat(snap=make_snap(tmp_path, 'промпт v2\n'), sheet=sheet, repo=repo)['prompt']['prompt_sha'] != p['prompt']['prompt_sha']


def test_pasport_never_raises_on_missing_inputs(tmp_path):
    p = pz.sobrat(snap=None, sheet=tmp_path / 'net.jpg', repo=tmp_path / 'ne-repo')
    assert p['kod']['sha'] is None and p['kod']['gryaznaya'] is None and p['pravila']['hesh'] is None
    assert p['prompt']['prompt_sha'] is None and p['vhod']['sha256'] is None
    assert p['oshibki'] and any(s.startswith('kod.sha') for s in p['oshibki'])


def test_zapisat_writes_pasport_next_to_result_without_tmp_left(tmp_path, repo):
    opus = tmp_path / 'opus'
    opus.mkdir()
    pz.zapisat(opus, snap=make_snap(tmp_path), sheet=None, repo=repo)
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert d['versiya'] == 1 and d['kod']['sha'] == git(repo, 'rev-parse', 'HEAD') and d['pravila']['hesh'] and d['prompt']['prompt_sha']
    assert [p.name for p in opus.iterdir()] == [pz.PASPORT]


def test_step_writes_pasport_and_survives_its_failure(tmp_path, monkeypatch, capsys):
    opus, run = make_opus(tmp_path)
    jdump(opus / 'plan.json', {})
    sheet = tmp_path / 'list.png'
    sheet.write_bytes(b'png')
    ctx = SimpleNamespace(opus=opus, run=run, sid='try-AbCd', snap=make_snap(tmp_path), sheet=sheet)
    monkeypatch.setattr(try_ploshchad, 'podgotovit', lambda c: {'m2': None, 'istochnik': '', 'pochemu': 'тест'})
    monkeypatch.setattr(try_ploshchad, 'zapisat', lambda *a, **k: None)
    monkeypatch.setattr(kadr_proverki, 'zapisat', lambda *a, **k: '')
    poryadok = []
    nastoyashchij = pz.snyat_start
    monkeypatch.setattr(pz, 'snyat_start', lambda *a, **k: (poryadok.append('start'), nastoyashchij(*a, **k))[1])
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)                                                                    # хук run_job в другом тесте того же процесса мог оставить снимок
    monkeypatch.setattr(tp, 'schitat', lambda c: poryadok.append('schitat'))
    assert tp.step(ctx) is None
    assert poryadok == ['start', 'schitat']                                                                              # код и правила сняты ДО счёта, не при записи
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert d['vhod']['sha256'] == hashlib.sha256(b'png').hexdigest() and d['kod']['repo'] == str(ROOT) and d['start']['gde'] == 'try_polnyj.step'
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8')) == {'new': 'guard.json'}                      # установка прошла
    (opus / pz.PASPORT).unlink()
    monkeypatch.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('диск')))
    assert tp.step(ctx) is None                                                                                         # сбой паспорта задание не роняет
    assert 'паспорт задания не записан: RuntimeError: диск' in capsys.readouterr().out


# ── T-20261206-19 часть 2: замок, паспорт в копии до обмена, снимок со старта процесса, полный хеш правил ─────────────────────────────────────────────

KOD_A = ('import os, sys, time\nsys.path.insert(0, sys.argv[1])\nimport try_polnyj as tp\nfl = sys.argv[4]\n'
         'def hook(s):\n    if s == "kopiya":\n        open(fl + "/a-v-kopii", "w").close()\n'
         '        t = time.time()\n        while not os.path.exists(fl + "/go") and time.time() - t < 60:\n            time.sleep(0.05)\n'
         'tp._kontrol_hook = hook\ntp.install(sys.argv[2], sys.argv[3])\n')
KOD_B = 'import sys\nsys.path.insert(0, sys.argv[1])\nimport try_polnyj as tp\ntp.install(sys.argv[2], sys.argv[3])\n'


def test_two_installs_of_one_opus_go_in_turn_and_do_not_tear_each_other(staryj_i_novyj, tmp_path):
    """А: два процесса `install()` на один opus. Первый — посреди сборки копии (держит замок); второй должен ЖДАТЬ, а не сносить его недособранную папку `.ustanovka-*`.
    Итог целый, оба вышли с кодом 0, мусора нет. (Без замка второй процесс сносил копию первого → первый падал или ставил обломок.)"""
    import time
    opus, run, OLD, NEW = staryj_i_novyj
    fl = tmp_path / 'flagi'
    fl.mkdir()
    tools = str(ROOT / 'tools' / 'floorplan')
    a = subprocess.Popen([sys.executable, '-c', KOD_A, tools, str(opus), str(run), str(fl)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    b = None
    try:
        t0 = time.time()
        while not (fl / 'a-v-kopii').exists():
            assert a.poll() is None, a.communicate()
            assert time.time() - t0 < 60, 'первый установщик не дошёл до копирования'
            time.sleep(0.05)
        b = subprocess.Popen([sys.executable, '-c', KOD_B, tools, str(opus), str(run)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(1.5)
        assert b.poll() is None, 'второй установщик не ждёт замок: он ушёл, пока первый собирает копию'
        assert vse(opus) == OLD                                                                                        # пока первый не закончил, на месте целый прежний
        (fl / 'go').write_text('', encoding='utf-8')
        out_a, err_a = a.communicate(timeout=60)
        out_b, err_b = b.communicate(timeout=60)
    finally:
        for pr in (a, b):
            if pr is not None and pr.poll() is None:
                pr.terminate()                                                                                         # только свои процессы теста
    assert a.returncode == 0, err_a
    assert b.returncode == 0, err_b
    assert vse(opus) == NEW and metka(run) == 'звонок Ст' and musor(opus) == []


def test_lock_is_released_after_install_and_after_failure(staryj_i_novyj, monkeypatch):
    """Замок снимается и при успехе, и при исключении внутри: следующая установка не ждёт и не падает по таймауту."""
    opus, run, OLD, NEW = staryj_i_novyj
    monkeypatch.setattr(tp, 'ZAMOK_ZHDAT_S', 0.3)

    def hook(shag):
        if shag == 'kopiya':
            raise OSError(5, 'обрыв')
    monkeypatch.setattr(tp, '_kontrol_hook', hook)
    with pytest.raises(OSError, match='обрыв'):
        tp.install(opus, run)
    monkeypatch.setattr(tp, '_kontrol_hook', None)
    tp.install(opus, run)
    tp.install(opus, run)
    assert vse(opus) == NEW


def test_install_waits_for_a_held_lock_then_times_out_with_clear_message(staryj_i_novyj, monkeypatch):
    import fcntl
    opus, run, OLD, NEW = staryj_i_novyj
    monkeypatch.setattr(tp, 'ZAMOK_ZHDAT_S', 0.3)
    with open(opus.with_name(opus.name + '.lock'), 'a+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        with pytest.raises(TimeoutError, match='замок'):
            tp.install(opus, run)
    assert vse(opus) == OLD                                                                                            # чужой установщик жив: ничего не тронуто
    tp.install(opus, run)                                                                                              # замок отпущен — установка идёт
    assert vse(opus) == NEW


def pasport_start(repo):
    return pz.snyat_start(repo=repo, gde='тест-старт')


def make_opus_with_old_pasport(tmp_path):
    opus, run = make_opus(tmp_path)
    jdump(opus / pz.PASPORT, {'prezhnee_zadanie': True, 'start': {'kogda': '2000-01-01T00:00:00+00:00', 'gde': 'staroe'}})
    return opus, run


def test_pasport_is_in_the_copy_before_exchange_cut_right_after_exchange_keeps_own_pasport(tmp_path, repo, monkeypatch):
    """Б: паспорт кладётся в копию ДО обмена. Обрыв сразу после обмена (и до всего, что идёт дальше) — у нового итога паспорт СВОЙ, не прежнего задания."""
    opus, run = make_opus_with_old_pasport(tmp_path)
    start = pasport_start(repo)

    def hook(shag):
        if shag == 'posle-obmena':
            raise OSError(5, 'обрыв после обмена')
    monkeypatch.setattr(tp, '_kontrol_hook', hook)
    with pytest.raises(tp.PosleObmena, match='обрыв'):
        tp.install(opus, run, start=start, repo=repo)
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8')) == {'new': 'guard.json'}                      # итог новый
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert 'prezhnee_zadanie' not in d and d['start'] == {'kogda': start['kogda'], 'gde': 'тест-старт', 'sek': start['sek']}                # паспорт этого задания
    assert d['kod']['sha'] == git(repo, 'rev-parse', 'HEAD') and d['ustanovka_put'] == 'obmen'


def test_pasport_cut_before_exchange_old_result_keeps_its_old_pasport(tmp_path, repo, monkeypatch):
    """Обрыв до обмена: на месте прежний итог ВМЕСТЕ со своим паспортом (набор согласован); следующая установка ставит новый с новым паспортом."""
    opus, run = make_opus_with_old_pasport(tmp_path)
    start = pasport_start(repo)
    monkeypatch.setattr(tp, '_kontrol_hook', lambda s: (_ for _ in ()).throw(OSError(5, 'обрыв')) if s == 'pasport-v-kopii' else None)
    with pytest.raises(OSError, match='обрыв'):
        tp.install(opus, run, start=start, repo=repo)
    assert json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))['prezhnee_zadanie'] is True
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8')) == {'old': 'guard.json'}
    monkeypatch.setattr(tp, '_kontrol_hook', None)
    tp.install(opus, run, start=start, repo=repo)
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert 'prezhnee_zadanie' not in d and d['start']['gde'] == 'тест-старт'


def test_install_without_start_never_leaves_a_foreign_pasport(tmp_path):
    opus, run = make_opus_with_old_pasport(tmp_path)
    tp.install(opus, run)
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))                                                    # Astra 15: паспорт не удаляется, но чужого содержимого у нового итога нет — только сбойный со стартом прежнего
    assert 'prezhnee_zadanie' not in d and 'без снимка старта' in d['ustanovki_sboj'] and d['zachet']['godno'] is False
    assert musor(opus) == []


def test_pasport_failure_does_not_break_install_and_leaves_no_stale_pasport(tmp_path, repo, monkeypatch, capsys):
    opus, run = make_opus_with_old_pasport(tmp_path)
    monkeypatch.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('диск')))
    tp.install(opus, run, start=pasport_start(repo), repo=repo)
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8')) == {'new': 'guard.json'}
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))                                                     # Astra 13: на месте — сбойный паспорт этого задания, не прежний и не «пусто»
    assert 'prezhnee_zadanie' not in d and 'паспорт не записан' in d['ustanovki_sboj'] and d['zachet']['godno'] is False
    assert 'паспорт задания не записан: RuntimeError: диск' in capsys.readouterr().out


def test_ustanovka_put_is_in_pasport_obmen_or_zapasnoj(tmp_path, repo, monkeypatch):
    (tmp_path / 'a').mkdir()
    opus, run = make_opus(tmp_path / 'a')
    start = pasport_start(repo)
    tp.install(opus, run, start=start, repo=repo)
    assert json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))['ustanovka_put'] == 'obmen'
    (tmp_path / 'b').mkdir()
    opus2, run2 = make_opus(tmp_path / 'b')

    def net_obmena(a, b):
        raise OSError(38, 'нет обмена')
    monkeypatch.setattr(tp, '_obmen', net_obmena)                                                                       # файловая система без обмена
    tp.install(opus2, run2, start=start, repo=repo)
    assert json.loads((opus2 / pz.PASPORT).read_text(encoding='utf-8'))['ustanovka_put'] == 'zapasnoj'
    assert musor(opus2) == []


def test_ustanovka_put_is_corrected_when_probe_and_fact_differ(tmp_path, repo, monkeypatch):
    """Проба обмена сказала «умеет», а настоящий обмен не вышел (редкость) — паспорт нового итога поправлен на факт."""
    opus, run = make_opus(tmp_path)
    probe = {'n': 0}
    nastoyashchij = tp._obmen

    def obmen(a, b):
        probe['n'] += 1
        if probe['n'] == 1:
            return nastoyashchij(a, b)                                                                                 # проба на пустых папках — проходит
        raise OSError(38, 'нет обмена')                                                                                # настоящий обмен — нет
    monkeypatch.setattr(tp, '_obmen', obmen)
    tp.install(opus, run, start=pasport_start(repo), repo=repo)
    assert json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))['ustanovka_put'] == 'zapasnoj'


def test_docstring_warns_about_readers_inside_old_opus():
    assert 'ЧИТАТЕЛЬ, ДЕРЖАЩИЙ ПУТЬ ВНУТРИ СТАРОГО' in tp.install.__doc__ and 'теряет файлы' in tp.install.__doc__


# ── В: снимок со старта процесса и хеш незакоммиченного ──────────────────────────────────────────────────────────

def test_diff_hash_clean_tree_is_stable_and_ignores_files_outside_tools(tmp_path, repo):
    h = pz.diff_hesh(repo)
    assert h == pz.diff_hesh(repo)
    (repo / 'docs' / 'a.md').write_text('другое\n', encoding='utf-8')
    assert pz.diff_hesh(repo) == h


def test_start_zadaniya_snapshot_is_used_by_step_and_not_retaken(tmp_path, monkeypatch):
    opus, run = make_opus(tmp_path)
    jdump(opus / 'plan.json', {})
    ctx = SimpleNamespace(opus=opus, run=run, sid='try-AbCd', snap=make_snap(tmp_path), sheet=None)
    monkeypatch.setattr(try_ploshchad, 'podgotovit', lambda c: {'m2': None, 'istochnik': '', 'pochemu': 'тест'})
    monkeypatch.setattr(try_ploshchad, 'zapisat', lambda *a, **k: None)
    monkeypatch.setattr(kadr_proverki, 'zapisat', lambda *a, **k: '')
    monkeypatch.setattr(tp, 'schitat', lambda c: None)
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)
    tp.start_zadaniya('try_etazhi.run_job')                                                                            # то, что делает хук в начале run_job
    snyato = tp._START_ZADANIYA
    assert snyato is not None and snyato['gde'] == 'try_etazhi.run_job:all'
    monkeypatch.setattr(pz, 'snyat_start', lambda *a, **k: (_ for _ in ()).throw(AssertionError('step не должен снимать старт заново')))
    assert tp.step(ctx) is None
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert d['start'] == {'kogda': snyato['kogda'], 'gde': 'try_etazhi.run_job:all', 'sek': snyato['sek']} and d['ustanovka_put'] == 'obmen'


# ── Г: хеш правил — все json, которые открывает код /try ─────────────────────────────────────────────────────────

def test_rules_hash_has_every_json_the_try_code_reads():
    f = pz.pravila(ROOT, [])['fajly']
    for rel in ('tools/floorplan/etazhi/steny/work/overlay_status_config.json', 'tools/floorplan/etazhi/steny/work/ink_kraj.json', 'tools/floorplan/etazhi/steny/steny_ten_config.json',
                'tools/floorplan/rules/opus_agent.json', 'tools/floorplan/etazhi/zamena.json', 'tools/floorplan/etazhi/storozh_rules.json'):
        assert rel in f and f[rel], rel


def test_rules_hash_includes_sb_rules_value_and_file(tmp_path, repo, monkeypatch):
    monkeypatch.delenv('SB_RULES', raising=False)
    p0 = pz.pravila(repo, [])
    assert p0['okruzhenie'] == {}
    svoi = tmp_path / 'svoi.json'
    svoi.write_text('{"a": 1}', encoding='utf-8')
    monkeypatch.setenv('SB_RULES', str(svoi))
    p1 = pz.pravila(repo, [])
    assert p1['okruzhenie']['SB_RULES'] == {'znachenie': str(svoi), 'sha256': hashlib.sha256(b'{"a": 1}').hexdigest()} and p1['hesh'] != p0['hesh']
    svoi.write_text('{"a": 2}', encoding='utf-8')
    assert pz.pravila(repo, [])['hesh'] != p1['hesh']                                                                  # правка файла из SB_RULES меняет хеш
    monkeypatch.setenv('SB_RULES', str(tmp_path / 'net-takogo.json'))
    oshibki: list = []
    assert pz.pravila(repo, oshibki)['hesh'] is None and any('SB_RULES' in s for s in oshibki)                         # переменная указывает в никуда — честно «хеша нет»
    monkeypatch.delenv('SB_RULES')
    d = pz.sobrat(repo=repo)
    assert 'okruzhenie' in d['pravila']


def test_guard_every_json_opened_by_try_code_is_hashed_or_explicitly_excluded():
    """СТОРОЖ: новый json в коде /try без строки в `PRAVILA_MASKI` или `ISKLYUCHENIYA` (с причиной) — красный тест."""
    assert pz.ne_pokryto(ROOT) == []


def test_guard_goes_red_for_a_new_json_without_a_line(tmp_path, repo, monkeypatch):
    monkeypatch.setattr(pz, 'ISKLYUCHENIYA', {})
    assert pz.ne_pokryto(repo) == []
    (repo / 'tools' / 'floorplan' / 'podpapka').mkdir()
    (repo / 'tools' / 'floorplan' / 'podpapka' / 'novyj_config.json').write_text('{}', encoding='utf-8')
    (repo / 'tools' / 'floorplan' / 'modul.py').write_text("import json\nX = json.load(open('podpapka/novyj_config.json'))\n", encoding='utf-8')
    git(repo, 'add', '-A')
    assert pz.ne_pokryto(repo) == ['tools/floorplan/podpapka/novyj_config.json']                                       # красный: файл читается кодом, в хеше его нет
    monkeypatch.setattr(pz, 'ISKLYUCHENIYA', {'tools/floorplan/podpapka/novyj_config.json': 'не влияет на результат (проба)'})
    assert pz.ne_pokryto(repo) == []                                                                                   # строка с причиной — зелёный
    monkeypatch.setattr(pz, 'ISKLYUCHENIYA', {'tools/floorplan/podpapka/novyj_config.json': ''})
    assert pz.ne_pokryto(repo) == ['tools/floorplan/podpapka/novyj_config.json', 'исключение: tools/floorplan/podpapka/novyj_config.json']   # исключение без причины не считается


def test_guard_ignores_a_json_the_code_never_mentions_and_flags_a_stale_exclusion(tmp_path, repo, monkeypatch):
    monkeypatch.setattr(pz, 'ISKLYUCHENIYA', {})
    (repo / 'tools' / 'floorplan' / 'podpapka').mkdir()
    (repo / 'tools' / 'floorplan' / 'podpapka' / 'nikto-ne-chitaet.json').write_text('{}', encoding='utf-8')
    git(repo, 'add', '-A')
    assert pz.ne_pokryto(repo) == []
    monkeypatch.setattr(pz, 'ISKLYUCHENIYA', {'tools/net/takogo.json': 'причина'})
    assert pz.ne_pokryto(repo) == ['исключение: tools/net/takogo.json']                                                # исключение на несуществующий файл — мусор в списке


# ── T-20261206-19 часть 3: ОБЩИЙ установщик `ustanovit_v_kopii` ─────────────────────────────────────────────────────────────

KOD_B_POMOSHCHNIK = ('import sys\nsys.path.insert(0, sys.argv[1])\nimport try_polnyj as tp\nfrom pathlib import Path\n'
                     'def napolnit(stage, put):\n    (Path(stage) / "b.txt").write_text("b", encoding="utf-8")\n'
                     'tp.ustanovit_v_kopii(sys.argv[2], napolnit)\n')


def test_install_and_helper_writer_in_two_processes_go_in_turn(staryj_i_novyj, tmp_path):
    """Два процесса на один opus: `install()` стоит посреди копии, второй зовёт ОБЩИЙ помощник напрямую (так будет писать замер места). Второй ждёт замок, не сносит копию первого;
    итог — новый комплект ПЛЮС запись второго (она встала на копию уже ПОСЛЕ первого), оба rc 0, мусора нет."""
    import time
    opus, run, OLD, NEW = staryj_i_novyj
    fl = tmp_path / 'flagi'
    fl.mkdir()
    tools = str(ROOT / 'tools' / 'floorplan')
    a = subprocess.Popen([sys.executable, '-c', KOD_A, tools, str(opus), str(run), str(fl)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    b = None
    try:
        t0 = time.time()
        while not (fl / 'a-v-kopii').exists():
            assert a.poll() is None, a.communicate()
            assert time.time() - t0 < 60
            time.sleep(0.05)
        b = subprocess.Popen([sys.executable, '-c', KOD_B_POMOSHCHNIK, tools, str(opus)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(1.5)
        assert b.poll() is None, 'писатель через помощник не ждёт замок'
        assert vse(opus) == OLD
        (fl / 'go').write_text('', encoding='utf-8')
        _, err_a = a.communicate(timeout=60)
        _, err_b = b.communicate(timeout=60)
    finally:
        for pr in (a, b):
            if pr is not None and pr.poll() is None:
                pr.terminate()
    assert a.returncode == 0, err_a
    assert b.returncode == 0, err_b
    assert vse(opus) == {**NEW, 'b.txt': b'b'} and musor(opus) == []


def test_helper_fills_only_the_copy_and_returns_how_it_was_installed(tmp_path):
    opus, run = make_opus(tmp_path)
    seen = {}

    def napolnit(stage, put):
        seen['put'] = put
        assert stage != opus and (stage / 'guard.json').exists()                                                       # копия целого прежнего итога
        assert json.loads((opus / 'guard.json').read_text(encoding='utf-8')) == {'old': 'guard.json'}                  # `opus` в это время не тронут
        (stage / 'novyj.txt').write_text('n', encoding='utf-8')
    fakt = tp.ustanovit_v_kopii(opus, napolnit, lambda f, p: seen.update(posle=(f, p)))
    assert fakt == 'obmen' and seen['put'] == 'obmen' and seen['posle'] == ('obmen', 'obmen')
    assert (opus / 'novyj.txt').read_text(encoding='utf-8') == 'n' and musor(opus) == []
    with pytest.raises(RuntimeError, match='сбой'):
        tp.ustanovit_v_kopii(opus, lambda s, p: (_ for _ in ()).throw(RuntimeError('сбой наполнения')))
    assert (opus / 'novyj.txt').exists() and musor(opus) == []                                                          # сбой в копии: opus цел, копия убрана


def narusheniya_pryamyh_ustanovshchikov(repo: Path) -> list:
    """Строки кода (не тесты) ВНЕ `tools/floorplan/try_polnyj.py`, где зовутся внутренности установки напрямую."""
    r = subprocess.run(['git', '-C', str(repo), 'grep', '-nE', r'_zamenit_papku|_podobrat_ostatki|\b_zamok\b|\b_obmen\(|_ustanovit_v_papke|_obmen_umeet', '--', '*.py'],
                       capture_output=True, text=True)
    out = []
    for ln in r.stdout.splitlines():
        path = ln.split(':', 1)[0]
        if path == 'tools/floorplan/try_polnyj.py' or path.startswith('tests/') or '/tests/' in path or Path(path).name.startswith('test_'):
            continue
        out.append(ln)
    return out


def test_no_direct_installers_outside_try_polnyj(tmp_path):
    """СТОРОЖ: подбор остатков / замена папки / замок зовутся ТОЛЬКО из `try_polnyj` (через `ustanovit_v_kopii`). Замер места и любая новая запись итога обязаны идти через помощник."""
    assert narusheniya_pryamyh_ustanovshchikov(ROOT) == []
    r = tmp_path / 'r'
    (r / 'tools').mkdir(parents=True)
    (r / 'tools' / 'zamer.py').write_text('import try_polnyj as TP\nTP._podobrat_ostatki(opus)\nTP._zamenit_papku(opus, stage)\n', encoding='utf-8')
    git(r, 'init', '-q')
    git(r, 'add', '-A')
    assert len(narusheniya_pryamyh_ustanovshchikov(r)) == 2                                                             # красный: прямые вызовы вне try_polnyj


# ── T-20261206-19 часть 3: снимок своего задания, sdvig без ложных срабатываний, цена снимка, хук не роняет run_job ─────────────────────────────

def kod_faj(repo: Path):
    """Файл «кода /try» в tmp-репо (внутри tools/floorplan), закоммиченный."""
    f = repo / 'tools' / 'floorplan' / 'modul.py'
    f.write_text('x = 1\n', encoding='utf-8')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'modul')
    return f


def test_sdvig_sees_edit_of_uncommitted_file_during_the_job(tmp_path, repo):
    """Копия была «грязной» уже на старте; во время задания код /try правят ЕЩЁ раз — `sdvig` обязан быть True (хеш `git diff HEAD -- tools/floorplan`)."""
    f = kod_faj(repo)
    f.write_text('x = 2\n', encoding='utf-8')
    start = pz.snyat_start(repo=repo, gde='тест')
    assert start['kod']['gryaznaya'] is True and start['kod']['diff_hesh']
    assert pz.sobrat(repo=repo, start=start)['sdvig'] is False                                                         # ничего не менялось
    f.write_text('x = 3\n', encoding='utf-8')
    p = pz.sobrat(repo=repo, start=start)
    assert p['kod']['diff_hesh'] != p['kod_pri_zapisi']['diff_hesh'] and p['sdvig'] is True
    f.write_text('x = 2\n', encoding='utf-8')                                                                          # вернули как было — сдвига нет
    assert pz.sobrat(repo=repo, start=start)['sdvig'] is False


def test_sdvig_sees_edit_of_untracked_file_in_floorplan(tmp_path, repo):
    (repo / 'tools' / 'floorplan' / 'novyj.py').write_text('y = 1\n', encoding='utf-8')
    start = pz.snyat_start(repo=repo)
    assert pz.sobrat(repo=repo, start=start)['sdvig'] is False
    (repo / 'tools' / 'floorplan' / 'novyj.py').write_text('y = 22222\n', encoding='utf-8')
    assert pz.sobrat(repo=repo, start=start)['sdvig'] is True


def test_sdvig_ignores_foreign_changes_outside_the_code_try_runs(tmp_path, repo):
    """Дыра 2 (советник 270 п.5): чужая правка/новый файл в остальном `tools/` (службы, диск, дизайн) и сдвиг HEAD без правок кода /try — НЕ сдвиг."""
    kod_faj(repo)
    (repo / 'tools' / 'scout' / 'rules' / 'drugoe.json').write_text('{"a": 0}', encoding='utf-8')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'drugoe')
    start = pz.snyat_start(repo=repo)
    assert pz.sobrat(repo=repo, start=start)['sdvig'] is False
    (repo / 'tools' / 'scout' / 'rules' / 'drugoe.json').write_text('{"a": 1}', encoding='utf-8')                      # служба тронула свой файл
    (repo / 'tools' / 'x.py').write_text('x = 99\n', encoding='utf-8')
    (repo / 'tools' / 'novyj-chuzhoj.py').write_text('z\n', encoding='utf-8')
    assert pz.sobrat(repo=repo, start=start)['sdvig'] is False
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'chuzhoe')                                                                         # HEAD ушёл вперёд (ff чужого), код /try тот же
    p = pz.sobrat(repo=repo, start=start)
    assert p['kod_pri_zapisi']['sha'] != p['kod']['sha'] and p['kod_pri_zapisi']['derevo'] == p['kod']['derevo'] and p['sdvig'] is False


def test_sdvig_sees_head_move_that_changes_floorplan_tree(tmp_path, repo):
    f = kod_faj(repo)
    start = pz.snyat_start(repo=repo)
    f.write_text('x = 5\n', encoding='utf-8')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'kod')
    assert pz.sobrat(repo=repo, start=start)['sdvig'] is True


def test_diff_hash_is_limited_to_the_code_try_runs(tmp_path, repo):
    kod_faj(repo)
    h = pz.diff_hesh(repo)
    (repo / 'tools' / 'x.py').write_text('x = 2\n', encoding='utf-8')
    (repo / 'tools' / 'scout' / 'rules' / 'drugoe.json').write_text('{"z": 1}', encoding='utf-8')
    (repo / 'tools' / 'prochee.py').write_text('p\n', encoding='utf-8')
    assert pz.diff_hesh(repo) == h
    (repo / 'tools' / 'floorplan' / 'modul.py').write_text('x = 7\n', encoding='utf-8')
    assert pz.diff_hesh(repo) != h


def test_snapshot_cost_in_seconds_is_in_pasport(tmp_path, repo):
    start = pz.snyat_start(repo=repo, gde='тест')
    assert isinstance(start['sek'], float) and 0 <= start['sek'] < 30
    assert pz.sobrat(repo=repo, start=start)['start']['sek'] == start['sek']


def test_start_zadaniya_hook_is_the_first_statement_of_run_job_and_cannot_break_it():
    """Хук — ПЕРВОЕ действие `run_job` (после строки описания) и в `contextlib.suppress(Exception)`: сбой импорта/снимка задание не роняет."""
    import ast
    tree = ast.parse((ROOT / 'tools' / 'floorplan' / 'try_etazhi.py').read_text(encoding='utf-8'))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'run_job')
    first = fn.body[1]                                                                                                 # [0] — docstring
    assert isinstance(first, ast.With) and 'suppress' in ast.unparse(first.items[0].context_expr) and 'Exception' in ast.unparse(first.items[0].context_expr)
    assert 'start_zadaniya' in ast.unparse(first) and 'try_polnyj' in ast.unparse(first) and 'job_id' in ast.unparse(first)


def test_start_zadaniya_never_raises(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(tp, '_START_ZADANIYA', 'старое')
    monkeypatch.setattr(tp, '_snyat_start', lambda gde: (_ for _ in ()).throw(RuntimeError('сломалось')))
    tp.start_zadaniya('try_etazhi.run_job', tmp_path / 'wd', 'komnaty', 'job-1')
    assert tp._START_ZADANIYA is None and 'хук старта не отработал: RuntimeError: сломалось' in capsys.readouterr().out


def fake_snyat(monkeypatch, chet):
    def snyat(repo=None, gde='start'):
        chet['n'] += 1
        return {'kogda': f'T{chet["n"]}', 'gde': gde, 'kod': {'sha': f'sha{chet["n"]}'}, 'pravila': {'hesh': 'h'}, 'oshibki': [], 'sek': 0.1}
    monkeypatch.setattr(pz, 'snyat_start', snyat)


def test_start_is_one_per_job_build_takes_only_own_job_snapshot(tmp_path, monkeypatch):
    """Задание идёт несколькими процессами (komnaty → агент → build). Файл снимка хранит job_id: build берёт снимок ТОЛЬКО своего задания; чужой (прошлое задание в той же папке) — нет."""
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)
    wd = tmp_path / 'wd'
    chet = {'n': 0}
    fake_snyat(monkeypatch, chet)
    tp.start_zadaniya('try_etazhi.run_job', wd, 'komnaty', 'job-A')
    pervyj = tp._START_ZADANIYA
    d = json.loads((wd / tp.START_FAJL).read_text(encoding='utf-8'))
    assert pervyj['kogda'] == 'T1' and d['job_id'] == 'job-A' and d['zapisano'] and d['start'] == pervyj and d['net_snimka'] is False
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)                                                                    # новый процесс (build): память пуста
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', 'job-A')
    assert tp._START_ZADANIYA == pervyj and chet['n'] == 1                                                              # снимок первой фазы своего задания, новый не снимался
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', 'job-B')                                                       # в папке снимок ДРУГОГО задания — не берём, снимаем сами
    assert tp._START_ZADANIYA['kogda'] == 'T2' and tp._START_ZADANIYA['gde'].endswith(':build:svoj')
    assert json.loads((wd / tp.START_FAJL).read_text(encoding='utf-8'))['job_id'] == 'job-B'
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', None)                                                          # job_id неизвестен — ничей снимок не берём
    assert tp._START_ZADANIYA['kogda'] == 'T3'
    tp.start_zadaniya('try_etazhi.run_job', wd, 'komnaty', 'job-C')                                                     # новое задание в той же папке — снимок заново
    assert tp._START_ZADANIYA['kogda'] == 'T4' and json.loads((wd / tp.START_FAJL).read_text(encoding='utf-8'))['job_id'] == 'job-C'
    (wd / tp.START_FAJL).write_text('не json', encoding='utf-8')                                                        # файл испорчен — снимаем заново, не падаем
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', 'job-C')
    assert tp._START_ZADANIYA['kogda'] == 'T5'
    (wd / tp.START_FAJL).write_text(json.dumps({'kod': {'sha': 'staryj'}, 'pravila': {'hesh': 'x'}}), encoding='utf-8')   # снимок старого формата (без job_id) — не берём
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', 'job-C')
    assert tp._START_ZADANIYA['kogda'] == 'T6'


def test_first_phase_failure_writes_no_snapshot_not_the_old_one(tmp_path, monkeypatch):
    """Дыра 1 (советник 270 п.4): первая фаза не смогла снять — в файле «нет снимка» своего job_id, а не снимок прошлого задания; build его не подхватывает и снимает сам."""
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)
    wd = tmp_path / 'wd'
    chet = {'n': 0}
    fake_snyat(monkeypatch, chet)
    tp.start_zadaniya('try_etazhi.run_job', wd, 'komnaty', 'job-A')                                                     # прошлое задание: снимок есть
    monkeypatch.setattr(tp, '_snyat_start', lambda gde: None)                                                           # новое задание: снять не вышло
    tp.start_zadaniya('try_etazhi.run_job', wd, 'komnaty', 'job-B')
    d = json.loads((wd / tp.START_FAJL).read_text(encoding='utf-8'))
    assert tp._START_ZADANIYA is None and d['job_id'] == 'job-B' and d['start'] is None and d['net_snimka'] is True and d['prichina']
    monkeypatch.undo()
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)
    fake_snyat(monkeypatch, chet)
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', 'job-B')
    assert tp._START_ZADANIYA['kogda'] == 'T2' and tp._START_ZADANIYA['gde'].endswith(':build:svoj')                   # не снимок job-A (T1)


# ── T-20261206-19 часть 4: честный итог обмена (PosleObmena), ustanovki в паспорте, вложенный замок, job_id «-», условия зачёта ───────────────────

def test_helper_failure_after_exchange_is_posleobmena_with_fakt_before_exchange_is_original(tmp_path):
    """Советник 272 п.1а: сбой в `posle_fn` — ПОСЛЕ обмена, итог уже новый → `PosleObmena(fakt)`; сбой до обмена — исходное исключение, opus цел."""
    opus, run = make_opus(tmp_path)

    def napolnit(stage, put):
        (stage / 'novyj.txt').write_text('n', encoding='utf-8')

    def posle(fakt, put):
        raise ValueError('сломался ярлык')
    with pytest.raises(tp.PosleObmena) as ei:
        tp.ustanovit_v_kopii(opus, napolnit, posle)
    assert ei.value.fakt == 'obmen' and isinstance(ei.value.__cause__, ValueError) and 'сломался ярлык' in str(ei.value)
    assert (opus / 'novyj.txt').read_text(encoding='utf-8') == 'n' and musor(opus) == []                                 # итог новый — как и сказано в исключении
    with pytest.raises(RuntimeError, match='до обмена'):                                                                # до обмена — не PosleObmena
        tp.ustanovit_v_kopii(opus, lambda s, p: (_ for _ in ()).throw(RuntimeError('до обмена')))
    assert tp.ustanovit_v_kopii(opus, lambda s, p: None) == 'obmen'                                                     # замок снят и после PosleObmena


def test_install_failure_after_exchange_is_posleobmena_and_keeps_new_result_with_pasport(tmp_path, repo, monkeypatch):
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    monkeypatch.setattr(tp, '_put_table_verdict', lambda r, v: (_ for _ in ()).throw(OSError('диск')))
    with pytest.raises(tp.PosleObmena) as ei:
        tp.install(opus, run, start=start, repo=repo)
    assert ei.value.fakt == 'obmen'
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert d['ustanovka_put'] == 'obmen' and (opus / 'put-agent').exists()                                              # итог новый, паспорт на месте


def test_every_install_writes_a_row_to_ustanovki_in_pasport_and_zachet_follows_it(tmp_path, repo, monkeypatch):
    """Советник 272 п.1б: каждый вызов — строка `ustanovki: [{kto, put}]`; замер/откат тоже; запасной путь делает задание негодным к зачёту."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)

    def zamer(o):                                                                                                       # потребитель вроде c2/c3: свой вызов помощника
        return tp.ustanovit_v_kopii(o, lambda s, p: (s / 'zamer.json').write_text('{}', encoding='utf-8'))
    zamer(opus)
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert d['ustanovki'] == [{'kto': 'try_polnyj.install', 'put': 'obmen', 'podtverzhdeno': True}, {'kto': 'test_pasport_zadaniya.zamer', 'put': 'obmen', 'podtverzhdeno': True}]
    assert d['zachet'] == {'godno': True, 'prichiny': []} and (opus / 'zamer.json').exists()
    orig = tp._zamenit_papku                                                                                            # проба сказала «обмен», а встало запасным путём — строка по факту
    monkeypatch.setattr(tp, '_zamenit_papku', lambda o, s: (orig(o, s), 'zapasnoj')[1])
    zamer(opus)
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert d['ustanovki'][-1] == {'kto': 'test_pasport_zadaniya.zamer', 'put': 'zapasnoj', 'podtverzhdeno': True} and d['ustanovki'][0]['put'] == 'obmen'
    assert d['zachet']['godno'] is False and any('zapasnoj' in x for x in d['zachet']['prichiny'])


def test_ustanovki_without_pasport_is_not_written_and_does_not_break(tmp_path):
    opus, run = make_opus(tmp_path)
    tp.install(opus, run)                                                                                               # без start — паспорта нет
    assert not (opus / pz.PASPORT).exists()
    tp.ustanovit_v_kopii(opus, lambda s, p: None)
    assert not (opus / pz.PASPORT).exists()


def test_nested_call_under_same_lock_fails_at_once_not_after_900_s(tmp_path, monkeypatch):
    """Советник 272 п.1в: install/помощник внутри napolnit_fn/posle_fn — тот же поток уже держит замок; раньше — молчаливое ожидание `ZAMOK_ZHDAT_S`."""
    import shutil
    import time as _t
    opus, run = make_opus(tmp_path)
    monkeypatch.setattr(tp, 'ZAMOK_ZHDAT_S', 60.0)
    t0 = _t.time()
    with pytest.raises(RuntimeError, match='вложенная установка'):
        tp.ustanovit_v_kopii(opus, lambda s, p: tp.ustanovit_v_kopii(opus, lambda s2, p2: None))
    assert _t.time() - t0 < 10 and musor(opus) == []
    with pytest.raises(tp.PosleObmena) as ei:                                                                           # из posle_fn — итог уже новый
        tp.ustanovit_v_kopii(opus, lambda s, p: None, lambda f, p: tp.ustanovit_v_kopii(opus, lambda s2, p2: None))
    assert isinstance(ei.value.__cause__, RuntimeError) and _t.time() - t0 < 10
    other = tmp_path / 'opus2'
    shutil.copytree(opus, other, symlinks=True)
    assert tp.ustanovit_v_kopii(opus, lambda s, p: tp.ustanovit_v_kopii(other, lambda s2, p2: None)) == 'obmen'         # ДРУГОЙ opus — другой замок, можно
    assert tp.ustanovit_v_kopii(opus, lambda s, p: None) == 'obmen'                                                     # флаг снят


def test_other_thread_waits_for_the_lock_and_is_not_refused(tmp_path):
    import threading as th
    opus, run = make_opus(tmp_path)
    vnutri, otpustit, itog = th.Event(), th.Event(), {}

    def pervyj(stage, put):
        vnutri.set()
        otpustit.wait(10)

    def vtoroj():
        itog['fakt'] = tp.ustanovit_v_kopii(opus, lambda s, p: None)
    a = th.Thread(target=lambda: tp.ustanovit_v_kopii(opus, pervyj))
    a.start()
    assert vnutri.wait(10)
    b = th.Thread(target=vtoroj)
    b.start()
    b.join(0.5)
    assert b.is_alive() and 'fakt' not in itog                                                                          # другой поток ЖДЁТ, а не получает отказ
    otpustit.set()
    a.join(10)
    b.join(10)
    assert itog == {'fakt': 'obmen'}


def test_unknown_job_id_dash_is_not_a_match(tmp_path, monkeypatch):
    """Советник 272 п.2: `--job-id` по умолчанию `-`: два ручных запуска в одной папке не «совпадают»."""
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)
    wd = tmp_path / 'wd'
    chet = {'n': 0}
    fake_snyat(monkeypatch, chet)
    tp.start_zadaniya('try_etazhi.run_job', wd, 'komnaty', '-')
    assert json.loads((wd / tp.START_FAJL).read_text(encoding='utf-8'))['job_id'] is None and tp._START_ZADANIYA['kogda'] == 'T1'
    monkeypatch.setattr(tp, '_START_ZADANIYA', None)
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', '-')                                                           # «-» == «-» раньше считалось совпадением
    assert tp._START_ZADANIYA['kogda'] == 'T2' and tp._START_ZADANIYA['gde'].endswith(':build')
    tp.start_zadaniya('try_etazhi.run_job', wd, 'komnaty', 'job-7')
    tp.start_zadaniya('try_etazhi.run_job', wd, 'build', '')                                                            # пустой — тоже неизвестный
    assert tp._START_ZADANIYA['kogda'] == 'T4'


def test_worker_gives_every_phase_the_same_job_id():
    """Одной проверкой: воркер строит команду `try_etazhi.py job` ОДИН раз с `--job-id={jid}` и только потом добавляет `--phase` — все фазы (all/komnaty/build) получают тот же id."""
    src = (ROOT / 'tools' / 'floorplan' / 'worker.py').read_text(encoding='utf-8')
    assert src.count("f'--job-id={jid}'") == 1 and src.index("f'--job-id={jid}'") < src.index("cmd += ['--phase', phase]")


def zachet_p(**kw):
    p = {'start': {'gde': 'try_etazhi.run_job:all'}, 'sdvig': False, 'ustanovka_put': 'obmen', 'ustanovki': [{'kto': 'x', 'put': 'obmen'}]}
    p.update(kw)
    return p


def test_zachet_conditions():
    """Советник 272 п.4: к зачёту — `run_job:all|komnaty` (или снимок из файла), sdvig=False, везде обмен; `:svoj`, `try_polnyj.step`, `pri-zapisi` — нет."""
    assert pz.zachet(zachet_p()) == {'godno': True, 'prichiny': []}
    assert pz.zachet(zachet_p(start={'gde': 'try_etazhi.run_job:komnaty'}))['godno'] is True                           # build взял снимок из файла: в нём gde первой фазы
    for gde in ('try_etazhi.run_job:build:svoj', 'try_polnyj.step', 'pri-zapisi', 'try_etazhi.run_job:build', None):
        z = pz.zachet(zachet_p(start={'gde': gde}))
        assert z['godno'] is False and z['prichiny'][0].startswith('start.gde='), gde
    assert pz.zachet(zachet_p(sdvig=True))['godno'] is False and pz.zachet(zachet_p(sdvig=None))['godno'] is False
    assert pz.zachet(zachet_p(ustanovka_put='zapasnoj'))['godno'] is False
    assert pz.zachet(zachet_p(ustanovki=[{'kto': 'a', 'put': 'obmen'}, {'kto': 'b', 'put': 'zapasnoj'}]))['godno'] is False


def test_sobrat_puts_zachet_in_pasport(repo):
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    z = pz.sobrat(repo=repo, start=start, ustanovka_put='obmen')['zachet']
    assert z['godno'] is False and z['prichiny'] == ['ustanovki: истории установок нет']                                # до установщика истории ещё нет — не годно (Astra 11); годным делает ТОЛЬКО установщик
    assert pz.sobrat(repo=repo, ustanovka_put='obmen')['zachet']['godno'] is False                                      # старт снят при записи (`pri-zapisi`) — не в зачёт


def test_try_code_pipeline_is_inside_kod_puti_and_known_limit_is_written():
    """Советник 272 п.3: `import pipeline` в run_job/воркере — `tools/floorplan/pipeline.py`, он под `KOD_PUTI`; остальное (tools/scout, tools/ops) — известное ограничение в доке паспорта."""
    assert (ROOT / 'tools' / 'floorplan' / 'pipeline.py').exists() and any('tools/floorplan/pipeline.py'.startswith(k.rstrip('/') + '/') for k in pz.KOD_PUTI)
    assert 'ИЗВЕСТНОЕ ОГРАНИЧЕНИЕ' in pz.__doc__ and 'tools/scout' in pz.__doc__ and 'tools/ops' in pz.__doc__


# ── T-20261206-19 часть 5 (Astra 11): любой сбой после обмена — PosleObmena; сбой записи ustanovki не даёт ложного «годно» ───────────────────────

def test_any_exception_at_posle_obmena_point_is_posleobmena_not_a_plain_error(tmp_path, monkeypatch):
    """Astra 11 п.1: обычное `ValueError` из точки `posle-obmena` (после обмена) — тоже `PosleObmena(fakt)`, а не сырое исключение: потребитель знает, что итог уже новый."""
    opus, run = make_opus(tmp_path)
    seen = []

    def hook(shag):
        if shag == 'posle-obmena':
            raise ValueError('не OSError')
    monkeypatch.setattr(tp, '_kontrol_hook', hook)

    def napolnit(stage, put):
        (stage / 'novyj.txt').write_text('n', encoding='utf-8')
    with pytest.raises(tp.PosleObmena) as ei:
        tp.ustanovit_v_kopii(opus, napolnit, lambda f, p: seen.append(f))
    assert ei.value.fakt == 'obmen' and isinstance(ei.value.__cause__, ValueError)
    assert (opus / 'novyj.txt').exists() and musor(opus) == [] and seen == []                                           # итог новый, копия убрана, posle_fn после сбоя точки не зовётся
    monkeypatch.setattr(tp, '_kontrol_hook', None)
    assert tp.ustanovit_v_kopii(opus, lambda s, p: None) == 'obmen'                                                     # замок снят


def test_failed_ustanovki_write_never_gives_godno(tmp_path, repo, monkeypatch):
    """Astra 11 п.2: строку `ustanovki` дописать не удалось — установка идёт, но паспорт помечен `ustanovki_sboj`, `zachet.godno` = False (раньше подавлялось, а `zachet` без истории молчал «годно»)."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    do = vse(opus)
    monkeypatch.setattr(pz, 'dopisat_ustanovku', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'нет места')))
    with pytest.raises(tp.IstoriyaNeZapisana, match='нет места'):                                                       # Astra 15: история не записалась → установка прервана ДО обмена
        tp.install(opus, run, start=start, repo=repo)
    assert vse(opus) == do and musor(opus) == [] and not (opus / 'put-agent').exists()                                  # итог не тронут: ни результата, ни паспорта — «годно» взяться не из чего


def test_failed_ustanovki_write_after_good_history_still_not_godno(tmp_path, repo, monkeypatch):
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    assert json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))['zachet']['godno'] is True                       # история есть, всё обменом
    monkeypatch.setattr(pz, 'dopisat_ustanovku', lambda *a, **k: (_ for _ in ()).throw(OSError(5, 'сбой записи')))
    do = vse(opus)
    with pytest.raises(tp.IstoriyaNeZapisana, match='сбой записи'):                                                     # замер без записи в историю не проходит вовсе: «одна строка из двух» не появляется
        tp.ustanovit_v_kopii(opus, lambda s, p: (s / 'zamer.json').write_text('{}', encoding='utf-8'))
    assert vse(opus) == do and not (opus / 'zamer.json').exists() and musor(opus) == []


def test_when_even_the_sboj_mark_fails_the_install_is_aborted_and_a_repeat_install_is_not_clean(tmp_path, repo, monkeypatch):
    """Astra 15: запись строки истории и пометка сбоя упали одним отказом диска — паспорт НЕ удаляется, установка прерывается ДО обмена; повторный публичный install() — паспорт и история на месте."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    do = vse(opus)
    with monkeypatch.context() as m:
        m.setattr(pz, 'dopisat_ustanovku', lambda *a, **k: (_ for _ in ()).throw(OSError(5, 'сбой записи')))
        m.setattr(pz, 'pometit_sboj', lambda *a, **k: (_ for _ in ()).throw(OSError(5, 'и пометка тоже')))
        with pytest.raises(tp.IstoriyaNeZapisana, match='прервана до обмена'):
            tp.install(opus, run, start=start, repo=repo)
    assert vse(opus) == do and musor(opus) == []                                                                        # прежний комплект и паспорт байт-в-байт, копии нет
    tp.install(opus, run, start=start, repo=repo)                                                                       # повторный публичный install()
    d = _passport(opus)
    assert [u['put'] for u in d['ustanovki']] == ['obmen', 'obmen'] and all(u['podtverzhdeno'] for u in d['ustanovki']) and d['zachet']['godno'] is True   # попытка, что прервалась, истории не добавила и ничего не стёрла


def test_failed_correction_of_ustanovki_row_after_exchange_marks_sboj(tmp_path, repo, monkeypatch):
    """Проба сказала «обмен», вышло «запасной», а строку поправить не удалось: в паспорте осталось бы `obmen` — паспорт помечается сбойным, `godno` False."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    orig = tp._zamenit_papku
    monkeypatch.setattr(tp, '_zamenit_papku', lambda o, s: (orig(o, s), 'zapasnoj')[1])
    monkeypatch.setattr(pz, 'ispravit_ustanovku', lambda *a, **k: (_ for _ in ()).throw(OSError(5, 'поправка не вышла')))
    tp.install(opus, run, start=start, repo=repo)
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert 'поправка не вышла' in d['ustanovki_sboj'] and d['zachet']['godno'] is False and d['ustanovki'][-1]['podtverzhdeno'] is False


def test_zachet_without_history_is_not_godno():
    """Astra 11 п.2: `zachet()` без истории установок (нет ключа, пусто, не список) и с `ustanovki_sboj` — не годно."""
    for ust in (None, [], 'obmen'):
        z = pz.zachet(zachet_p(ustanovki=ust))
        assert z['godno'] is False and any('истории установок нет' in x for x in z['prichiny']), ust
    p = zachet_p()
    del p['ustanovki']
    assert pz.zachet(p)['godno'] is False
    assert pz.zachet(zachet_p(ustanovki_sboj='OSError: x'))['godno'] is False
    assert pz.zachet(zachet_p())['godno'] is True                                                                       # контроль: с историей и без сбоя — годно


# ── T-20261206-19 часть 6 (Astra 12): повторная установка того же задания не «очищает» зачёт ───────────────────────

def _passport(opus):
    return json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))


def _boom(*a, **k):
    raise OSError(5, 'сбой записи')


def test_second_install_keeps_history_and_gives_godno_with_both_rows(tmp_path, repo):
    """Контроль: два публичных `install()` одного задания (тот же старт) — в паспорте обе строки, годно (история не теряется и не мешает)."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert [u['put'] for u in d['ustanovki']] == ['obmen', 'obmen'] and d['zachet']['godno'] is True


def test_second_install_does_not_wipe_ustanovki_sboj_of_the_first(tmp_path, repo, monkeypatch):
    """Astra 12 (блокер): первая установка не подтвердила факт после обмена (`ustanovki_sboj`, строка неподтверждена, не годно); вторая, без сбоя, собирала паспорт заново и давала «годно». Теперь сбой и запрет зачёта остаются."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    with monkeypatch.context() as m:
        m.setattr(pz, 'ispravit_ustanovku', _boom)                                                                      # после обмена: прервать нельзя — строка остаётся неподтверждённой
        tp.install(opus, run, start=start, repo=repo)
    d1 = _passport(opus)
    assert d1['zachet']['godno'] is False and 'сбой записи' in d1['ustanovki_sboj'] and d1['ustanovki'][0]['podtverzhdeno'] is False
    tp.install(opus, run, start=start, repo=repo)                                                                       # сбоя нет, но задание то же
    d2 = _passport(opus)
    assert 'сбой записи' in d2['ustanovki_sboj'] and d2['zachet']['godno'] is False
    assert len(d2['ustanovki']) == 2 and d2['ustanovki'][0]['podtverzhdeno'] is False                                   # вторая строка записана, прежняя неподтверждённая и сбой — не стёрты


def test_second_install_keeps_earlier_non_obmen_row(tmp_path, repo, monkeypatch):
    """Первая установка вышла запасным путём (строка `zapasnoj`); вторая обменом — паспорт всё равно не годен: история обеих строк."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    orig = tp._zamenit_papku
    with monkeypatch.context() as m:
        m.setattr(tp, '_zamenit_papku', lambda o, s: (orig(o, s), 'zapasnoj')[1])
        tp.install(opus, run, start=start, repo=repo)
    assert _passport(opus)['zachet']['godno'] is False
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert [u['put'] for u in d['ustanovki']] == ['zapasnoj', 'obmen'] and d['zachet']['godno'] is False


def test_second_install_keeps_sdvig_of_the_first(tmp_path, repo, monkeypatch):
    """Код сдвинули между стартом и первой записью, потом он «вернулся» — `sdvig` одного прохода остаётся True и в паспорте второго."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    with monkeypatch.context() as m:
        m.setattr(pz, 'sdvig', lambda *a, **k: True)
        tp.install(opus, run, start=start, repo=repo)
    assert _passport(opus)['sdvig'] is True
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert d['sdvig'] is True and d['zachet']['godno'] is False


def test_second_install_with_unreadable_old_pasport_is_not_godno(tmp_path, repo):
    """Прежний паспорт в папке есть, но не читается: чей он и что в нём было — неизвестно; новый помечается сбойным, а не «чистым»."""
    opus, run = make_opus(tmp_path)
    (opus / pz.PASPORT).write_text('{не json', encoding='utf-8')
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert 'не прочитан' in d['ustanovki_sboj'] and d['zachet']['godno'] is False


def test_install_of_another_job_starts_a_clean_pasport(tmp_path, repo, monkeypatch):
    """Другое задание (другой старт) в той же папке — паспорт собирается с нуля: сбои прежнего не переходят."""
    opus, run = make_opus(tmp_path)
    start1 = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    with monkeypatch.context() as m:
        m.setattr(pz, 'ispravit_ustanovku', _boom)
        tp.install(opus, run, start=start1, repo=repo)
    assert _passport(opus)['zachet']['godno'] is False
    start2 = dict(pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all'), kogda='2099-01-01T00:00:00+00:00')
    tp.install(opus, run, start=start2, repo=repo)
    d = _passport(opus)
    assert 'ustanovki_sboj' not in d and len(d['ustanovki']) == 1 and d['zachet']['godno'] is True


def test_perenesti_unit():
    """Правила переноса отдельно: тот же старт — история/сбой/сдвиг переходят; другой старт и нет прежнего — нет."""
    k = '2026-12-06T10:00:00+00:00'
    prezh = {'start': {'kogda': k}, 'ustanovki': [{'kto': 'a', 'put': 'zapasnoj'}], 'ustanovki_sboj': 'x', 'sdvig': True}
    p = {'start': {'kogda': k}, 'ustanovki': [{'kto': 'b', 'put': 'obmen'}], 'sdvig': False}
    pz.perenesti(p, prezh)
    assert [u['kto'] for u in p['ustanovki']] == ['a', 'b'] and p['ustanovki_sboj'] == 'x' and p['sdvig'] is True
    q = {'start': {'kogda': 'другой'}, 'sdvig': False}
    pz.perenesti(q, prezh)
    assert q == {'start': {'kogda': 'другой'}, 'sdvig': False}
    r_ = {'start': {'kogda': k}, 'sdvig': False}
    pz.perenesti(r_, None)
    assert r_ == {'start': {'kogda': k}, 'sdvig': False}
    s = {'start': {'kogda': None}, 'sdvig': False}
    pz.perenesti(s, {'start': {'kogda': None}, 'ustanovki_sboj': 'x'})                                                  # старт без времени — не опознать: с нуля
    assert 'ustanovki_sboj' not in s


# ── T-20261206-19 часть 7 (Astra 13): сбой записи паспорта не теряет историю — повторная установка не даёт «годно» ───────────────────────

def test_pasport_write_failure_then_second_install_is_not_godno(tmp_path, repo, monkeypatch):
    """Astra 13 (блокер): один сбой `zapisat()` удалял прежний паспорт, и следующая установка того же задания собирала чистый → `godno=true`. Теперь на месте паспорта — сбойный, второй install его переносит."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)                                                                       # первая установка — всё хорошо, история есть
    assert _passport(opus)['zachet']['godno'] is True
    with monkeypatch.context() as m:
        m.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('диск')))
        tp.install(opus, run, start=start, repo=repo)                                                                   # сбой записи паспорта (установка идёт)
    d1 = _passport(opus)
    assert d1['zachet']['godno'] is False and 'паспорт не записан: RuntimeError: диск' in d1['ustanovki_sboj'] and len(d1['ustanovki']) == 2
    tp.install(opus, run, start=start, repo=repo)                                                                       # третья, без сбоев
    d2 = _passport(opus)
    assert d2['zachet']['godno'] is False and 'паспорт не записан' in d2['ustanovki_sboj'] and len(d2['ustanovki']) == 3


def test_first_pasport_write_failure_then_second_install_is_not_godno(tmp_path, repo, monkeypatch):
    """То же, когда сбой — при САМОЙ первой установке задания (прежнего паспорта нет): сбойный паспорт со стартом задания, следующая установка не начинает «чисто»."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    with monkeypatch.context() as m:
        m.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('диск')))
        tp.install(opus, run, start=start, repo=repo)
    assert _passport(opus)['zachet']['godno'] is False
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert d['zachet']['godno'] is False and 'паспорт не записан' in d['ustanovki_sboj']


def test_pasport_write_failure_keeps_old_pasport_until_new_is_written(tmp_path, repo, monkeypatch):
    """Прежний паспорт не удаляется до записи нового: пока `zapisat` не прошёл, файл на месте (проверка из самого `zapisat`)."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    seen = {}
    orig = pz.zapisat

    def spy(papka, *a, **k):
        seen['byl'] = (Path(papka) / pz.PASPORT).exists()
        return orig(papka, *a, **k)
    monkeypatch.setattr(pz, 'zapisat', spy)
    tp.install(opus, run, start=start, repo=repo)
    assert seen['byl'] is True


def test_sboj_pasport_of_another_job_after_write_failure_carries_nothing_of_the_old(tmp_path, repo, monkeypatch):
    """Прежний паспорт ДРУГОГО задания, сбой записи нового: сбойный паспорт — со стартом нового задания, без следов прежнего (не чужая история), не годно."""
    opus, run = make_opus(tmp_path)
    jdump(opus / pz.PASPORT, {'prezhnee_zadanie': True, 'start': {'kogda': '2000-01-01T00:00:00+00:00', 'gde': 'staroe'}, 'ustanovki': [{'kto': 'x', 'put': 'obmen'}]})
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    monkeypatch.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('диск')))
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert 'prezhnee_zadanie' not in d and d['start']['kogda'] == start['kogda'] and d['zachet']['godno'] is False and len(d['ustanovki']) == 1


def test_double_write_failure_aborts_install_old_set_and_pasport_intact(tmp_path, repo, monkeypatch):
    """Astra 14: не вышла и запись сбойного паспорта (один отказ диска рвёт обе) — установка ПРЕРЫВАЕТСЯ до обмена: прежний комплект и прежний паспорт на месте, копии нет; повторная установка
    того же задания не начинает чистый паспорт — запрет зачёта сохранён."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    with monkeypatch.context() as m:                                                                                    # прежнее состояние: установка этого же задания, но факт после обмена не подтверждён → не годно
        m.setattr(pz, 'ispravit_ustanovku', _boom)
        tp.install(opus, run, start=start, repo=repo)
    do = vse(opus)
    assert _passport(opus)['zachet']['godno'] is False
    with monkeypatch.context() as m:
        m.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'нет места')))
        m.setattr(pz, 'zapisat_sboj', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'нет места')))
        with pytest.raises(RuntimeError, match='установка прервана до обмена'):
            tp.install(opus, run, start=start, repo=repo)
    assert vse(opus) == do and musor(opus) == []                                                                        # итог байт-в-байт прежний, копия убрана
    tp.install(opus, run, start=start, repo=repo)                                                                       # повторный публичный install() без сбоев
    d = _passport(opus)
    assert d['zachet']['godno'] is False and 'сбой записи' in d['ustanovki_sboj']                                       # прежний запрет зачёта не потерян


def test_double_write_failure_of_another_job_keeps_old_pasport_and_set(tmp_path, repo, monkeypatch):
    """Обе записи не вышли, а в папке паспорт ДРУГОГО задания: установка прервана, прежний итог не тронут (в том числе его паспорт — он описывает прежний итог)."""
    opus, run = make_opus(tmp_path)
    jdump(opus / pz.PASPORT, {'prezhnee_zadanie': True, 'start': {'kogda': '2000-01-01T00:00:00+00:00', 'gde': 'staroe'}})
    do = vse(opus)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    monkeypatch.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'нет места')))
    monkeypatch.setattr(pz, 'zapisat_sboj', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'нет места')))
    with pytest.raises(RuntimeError, match='установка прервана до обмена'):
        tp.install(opus, run, start=start, repo=repo)
    assert vse(opus) == do and musor(opus) == []


# ── T-20261206-19 часть 9 (Astra 15): одно правило — история не записалась → установка прервана ДО обмена; паспорт нигде не удаляется ───────────────────────

def test_site_dopisat_fails_install_aborted_then_repeat_install_has_full_history(tmp_path, repo, monkeypatch):
    """Место 1 (`ustanovit_v_kopii`, запись строки): сбой записи строки — прерывание до обмена; повторный install() — история полная, без дыр."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    do = vse(opus)
    with monkeypatch.context() as m:
        m.setattr(pz, 'dopisat_ustanovku', _boom)
        with pytest.raises(tp.IstoriyaNeZapisana):
            tp.install(opus, run, start=start, repo=repo)
    assert vse(opus) == do and musor(opus) == []
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert len(d['ustanovki']) == 2 and d['zachet']['godno'] is True


def test_site_dopisat_read_error_aborts_but_corrupt_pasport_does_not_block_zamer(tmp_path, repo, monkeypatch):
    """Место 1б (`dopisat_ustanovku`, чтение): сбой ЧТЕНИЯ диска (не «нет файла», не «битый JSON») — тоже прерывание; битый паспорт сам в зачёт не идёт и замер/откат не блокирует."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    do = vse(opus)
    real = Path.read_text

    def read_text(self, *a, **k):
        if self.name == pz.PASPORT:
            raise OSError(5, 'чтение не вышло')
        return real(self, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(Path, 'read_text', read_text)
        with pytest.raises(tp.IstoriyaNeZapisana, match='чтение не вышло'):
            tp.ustanovit_v_kopii(opus, lambda s, p: None)
    assert vse(opus) == do and musor(opus) == []
    (opus / pz.PASPORT).write_text('{битый', encoding='utf-8')
    assert tp.ustanovit_v_kopii(opus, lambda s, p: None) == 'obmen'                                                     # битый паспорт замер не блокирует
    assert (opus / pz.PASPORT).read_text(encoding='utf-8') == '{битый'                                                  # и не «чинится» молча в чистый


def test_site_no_start_install_marks_old_pasport_instead_of_deleting_it(tmp_path, repo, monkeypatch):
    """Место 2 (`_pasport_v_kopiyu`, старта нет): раньше прежний паспорт удалялся → следующая установка со стартом начинала чистую историю. Теперь — сбойный паспорт со стартом и историей прежнего."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    tp.install(opus, run)                                                                                               # без старта
    d = _passport(opus)
    assert 'без снимка старта' in d['ustanovki_sboj'] and d['zachet']['godno'] is False and d['start']['kogda'] == start['kogda'] and len(d['ustanovki']) == 2
    assert 'kod' not in d and 'prompt' not in d                                                                         # чужого содержимого у нового итога нет
    tp.install(opus, run, start=start, repo=repo)                                                                       # следующая установка того же задания со стартом
    d = _passport(opus)
    assert 'без снимка старта' in d['ustanovki_sboj'] and d['zachet']['godno'] is False and len(d['ustanovki']) == 3


def test_site_no_start_install_aborts_if_the_mark_cannot_be_written(tmp_path, repo, monkeypatch):
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    tp.install(opus, run, start=start, repo=repo)
    do = vse(opus)
    monkeypatch.setattr(pz, 'zapisat_sboj', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'нет места')))
    with pytest.raises(tp.IstoriyaNeZapisana, match='нет места'):
        tp.install(opus, run)
    assert vse(opus) == do and musor(opus) == []


def test_site_post_exchange_confirmation_fails_even_the_mark_fails_pasport_stays_not_godno(tmp_path, repo, monkeypatch):
    """Место 3 (после обмена, `ispravit_ustanovku` + пометка): прервать уже нельзя; паспорт НЕ удаляется, а строка остаётся неподтверждённой — не годно само по себе; следующая установка это переносит."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')
    with monkeypatch.context() as m:
        m.setattr(pz, 'ispravit_ustanovku', _boom)
        m.setattr(pz, 'pometit_sboj', lambda *a, **k: (_ for _ in ()).throw(OSError(5, 'и пометка тоже')))
        tp.install(opus, run, start=start, repo=repo)                                                                   # итог встал, паспорт на месте
    d = _passport(opus)
    assert d['zachet']['godno'] is False and d['ustanovki'][0]['podtverzhdeno'] is False and 'ustanovki_sboj' not in d
    tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert d['zachet']['godno'] is False and [u['podtverzhdeno'] for u in d['ustanovki']] == [False, True]


def test_site_cut_at_posle_obmena_leaves_row_unconfirmed(tmp_path, repo, monkeypatch):
    """Обрыв в точке `posle-obmena` (до подтверждения факта): итог новый, строка неподтверждена → не годно; честнее, чем «годно» по пробе."""
    opus, run = make_opus(tmp_path)
    start = pz.snyat_start(repo=repo, gde='try_etazhi.run_job:all')

    def hook(shag):
        if shag == 'posle-obmena':
            raise OSError(5, 'обрыв')
    monkeypatch.setattr(tp, '_kontrol_hook', hook)
    with pytest.raises(tp.PosleObmena):
        tp.install(opus, run, start=start, repo=repo)
    d = _passport(opus)
    assert d['zachet']['godno'] is False and d['ustanovki'][0]['podtverzhdeno'] is False


def test_site_confirmed_row_by_fact_is_godno_and_unconfirmed_row_is_not_in_zachet():
    """`zachet`: строка `podtverzhdeno` False — не годно; True или без поля — по `put`."""
    assert pz.zachet(zachet_p(ustanovki=[{'kto': 'x', 'put': 'obmen', 'podtverzhdeno': False}]))['godno'] is False
    assert pz.zachet(zachet_p(ustanovki=[{'kto': 'x', 'put': 'obmen', 'podtverzhdeno': True}]))['godno'] is True
    assert pz.zachet(zachet_p(ustanovki=[{'kto': 'x', 'put': 'obmen'}]))['godno'] is True


def test_site_zapisat_json_leaves_no_tmp_file_when_replace_fails(tmp_path, monkeypatch):
    """`_zapisat_json`: запись не вышла — недописанного временного файла рядом нет (после обмена он лежал бы в итоге)."""
    dst = tmp_path / pz.PASPORT
    monkeypatch.setattr(pz.os, 'replace', lambda *a, **k: (_ for _ in ()).throw(OSError(28, 'нет места')))
    with pytest.raises(OSError):
        pz._zapisat_json(dst, {'a': 1})
    assert sorted(p.name for p in tmp_path.iterdir()) == []


def test_pasport_is_deleted_nowhere_in_the_installer_code():
    """Сторож единого правила: в `try_polnyj.py` нет удаления `pasport.json` (`unlink` по паспорту) — новое место удаления краснит тест, а не молча открывает путь к «чистой» истории."""
    import re
    src = (ROOT / 'tools' / 'floorplan' / 'try_polnyj.py').read_text(encoding='utf-8')
    assert not re.search(r"unlink\([^)]*pasport", src) and not re.search(r"remove\([^)]*pasport", src)


# ── Z118: файлы правил можно вынести в закрытую папку — хеш правил не меняется и не теряет файл молча ─────────────────────────────

AKT_REL = 'tools/floorplan/prompty/AKTIVNYE.json'


def _s_akt(repo, text='{"opus": {"versiya": "v1"}}'):
    p = repo / AKT_REL
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding='utf-8')
    return p


def test_private_vynos_ne_menyaet_hesh(tmp_path, repo, monkeypatch):
    monkeypatch.delenv('REMLAB_PRIVATE_DIR', raising=False)
    p = _s_akt(repo)
    h0 = pz.pravila(repo, [])
    assert AKT_REL in h0['fajly']
    priv = tmp_path / 'priv'
    (priv / AKT_REL).parent.mkdir(parents=True)
    (priv / AKT_REL).write_bytes(p.read_bytes())
    p.unlink()                                                              # как после Э3: в репо файла нет, он только в закрытой папке
    monkeypatch.setenv('REMLAB_PRIVATE_DIR', str(priv))
    h1 = pz.pravila(repo, [])
    assert h1['hesh'] == h0['hesh'] and h1['fajly'] == h0['fajly']


def test_private_pravka_v_zakrytoj_menyaet_hesh(tmp_path, repo, monkeypatch):
    monkeypatch.delenv('REMLAB_PRIVATE_DIR', raising=False)
    _s_akt(repo)
    h0 = pz.pravila(repo, [])['hesh']
    priv = tmp_path / 'priv'
    (priv / AKT_REL).parent.mkdir(parents=True)
    (priv / AKT_REL).write_text('{"opus": {"versiya": "v2"}}', encoding='utf-8')
    monkeypatch.setenv('REMLAB_PRIVATE_DIR', str(priv))
    assert pz.pravila(repo, [])['hesh'] != h0                                # закрытая копия главнее репо


def test_private_papka_po_umolchaniyu_v_repo(tmp_path, repo, monkeypatch):
    monkeypatch.delenv('REMLAB_PRIVATE_DIR', raising=False)
    _s_akt(repo)
    h0 = pz.pravila(repo, [])['hesh']
    (repo / 'private' / AKT_REL).parent.mkdir(parents=True)
    (repo / 'private' / AKT_REL).write_text('{"opus": {"versiya": "v3"}}', encoding='utf-8')
    assert pz.pravila(repo, [])['hesh'] != h0


def test_private_peremennaya_v_nikuda_hesha_net(tmp_path, repo, monkeypatch):
    monkeypatch.setenv('REMLAB_PRIVATE_DIR', str(tmp_path / 'net-takoj'))
    osh: list = []
    assert pz.pravila(repo, osh)['hesh'] is None and any('REMLAB_PRIVATE_DIR' in s for s in osh)


def test_private_aktivnye_propal_vezde_hesha_net(tmp_path, repo, monkeypatch):
    monkeypatch.delenv('REMLAB_PRIVATE_DIR', raising=False)
    osh: list = []
    assert pz.pravila(repo, osh)['hesh'] and osh == []                       # репо без private_dir.py (старый вид) — как раньше
    (repo / 'tools' / 'floorplan' / 'private_dir.py').write_text('# marker\n', encoding='utf-8')
    osh = []
    assert pz.pravila(repo, osh)['hesh'] is None and any(AKT_REL in s for s in osh)   # репо уже «закрытое», а файла нет нигде — не молчим
    _s_akt(repo)
    osh = []
    assert pz.pravila(repo, osh)['hesh'] and osh == []


def test_private_storozh_ne_pokryto_vidit_zakrytye(tmp_path, repo, monkeypatch):
    monkeypatch.setenv('REMLAB_PRIVATE_DIR', str(tmp_path / 'priv'))
    (tmp_path / 'priv').mkdir()
    (tmp_path / 'priv' / AKT_REL).parent.mkdir(parents=True)
    (tmp_path / 'priv' / AKT_REL).write_text('{}', encoding='utf-8')
    assert AKT_REL in pz._fajly_pravil(repo)
