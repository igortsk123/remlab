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


def snimok(opus: Path) -> dict:
    """Всё в итоге, кроме результата полного пути и копий раннера: путь → байты."""
    return {str(p.relative_to(opus)): p.read_bytes() for p in sorted(opus.rglob('*'))
            if p.is_file() and p.relative_to(opus).parts[0] not in ('polnyj', tp.PUT_AGENT)}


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
    assert (run / 'table.tsv').read_text(encoding='utf-8').splitlines()[2].split('\t') == ['try-AbCd', 'звонок Ст', '—']
    assert [p.name for p in opus.iterdir() if p.name.startswith(tp.USTANOVKA) or p.name == tp.PREZHNYJ] == []           # временных папок не осталось
    tp.install(opus, run)                                                                                              # повтор не затирает копию раннера
    assert json.loads((opus / tp.PUT_AGENT / 'guard.json').read_text(encoding='utf-8')) == {'old': 'guard.json'}


def test_install_drops_stale_fit_when_full_path_has_none(tmp_path):
    opus, run = make_opus(tmp_path)
    (opus / 'polnyj' / 'overlay' / 'fit.json').unlink()
    tp.install(opus, run)
    assert not (opus / 'overlay' / 'fit.json').exists()
    assert json.loads((opus / tp.PUT_AGENT / 'fit.json.agent').read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == 9.0
    assert (opus / 'overlay' / 'walls.csv').read_text(encoding='utf-8') == 'new\n'


@pytest.mark.parametrize('chto', ['plan-clean.json', 'overlay.json', 'guard.json'])
def test_install_cut_in_the_middle_of_file_copy_keeps_old_set_whole(tmp_path, monkeypatch, chto):
    """Обрыв на копировании i-го файла комплекта (первый, средний, последний): ни один основной файл и папка overlay не тронуты."""
    opus, run = make_opus(tmp_path)
    before = snimok(opus)
    real = tp.shutil.copy

    def boom(src, dst, *a, **k):
        if Path(src).name == chto and Path(src).parent.name == 'polnyj':
            raise OSError('обрыв посреди копирования')
        return real(src, dst, *a, **k)
    monkeypatch.setattr(tp.shutil, 'copy', boom)
    with pytest.raises(OSError, match='обрыв'):
        tp.install(opus, run)
    assert snimok(opus) == before                                                                                      # прежний комплект целиком, байт в байт
    assert [p.name for p in opus.iterdir() if p.name.startswith(tp.USTANOVKA)] == []                                    # недособранное убрано
    assert (run / 'table.tsv').read_text(encoding='utf-8').splitlines()[2].split('\t')[1] == 'проверено'                # ярлык листа тоже прежний
    monkeypatch.undo()
    tp.install(opus, run)                                                                                              # повтор после обрыва — новый комплект целиком
    for n in NABOR:
        assert json.loads((opus / n).read_text(encoding='utf-8')) == {'new': n}
    assert (opus / 'overlay' / 'walls.csv').read_text(encoding='utf-8') == 'new\n'


def test_install_cut_in_the_middle_of_overlay_copy_keeps_old_set_whole(tmp_path, monkeypatch):
    opus, run = make_opus(tmp_path)
    before = snimok(opus)
    real = tp.shutil.copytree

    def boom(src, dst, *a, **k):
        if Path(src).parent.name == 'polnyj':                                                                          # новая overlay → во временную папку: рвём
            real(src, dst, *a, **k)
            raise OSError('обрыв посреди overlay')
        return real(src, dst, *a, **k)
    monkeypatch.setattr(tp.shutil, 'copytree', boom)
    with pytest.raises(OSError, match='обрыв'):
        tp.install(opus, run)
    assert snimok(opus) == before
    assert [p.name for p in opus.iterdir() if p.name.startswith(tp.USTANOVKA)] == []


def test_install_picks_up_leftovers_of_a_killed_install(tmp_path):
    """Процесс убит: брошена `.ustanovka-*`, а прежняя overlay отодвинута (между двумя переименованиями) — следующая установка возвращает прежнюю и ставит новое."""
    opus, run = make_opus(tmp_path)
    (opus / f'{tp.USTANOVKA}4242').mkdir()
    (opus / f'{tp.USTANOVKA}4242' / 'guard.json').write_text('{"полу": 1}', encoding='utf-8')
    (opus / 'overlay').rename(opus / tp.PREZHNYJ)
    assert not (opus / 'overlay').exists()
    tp.install(opus, run)
    assert json.loads((opus / 'overlay' / 'fit.json').read_text(encoding='utf-8'))['scale_px_per_unit_cm'] == 0.5
    assert (opus / 'overlay' / 'tolko-v-starom.txt').exists()                                                           # прежняя вернулась, потом слилась с новой
    assert sorted(p.name for p in opus.iterdir() if p.name.startswith(tp.USTANOVKA) or p.name == tp.PREZHNYJ) == []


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
    assert h0['chislo'] == 3 and set(h0['fajly']) == {'tools/floorplan/etazhi/rules/a.json', 'tools/floorplan/etazhi/rules/b.json', 'tools/scout/rules/try-vtoroj-prohod.json'}
    assert h0['hesh'] == pz.sobrat(repo=repo)['pravila']['hesh']                                                         # стабилен
    (repo / 'tools' / 'scout' / 'rules' / 'drugoe.json').write_text('{"z": 1}', encoding='utf-8')
    assert pz.sobrat(repo=repo)['pravila']['hesh'] == h0['hesh']                                                         # чужие правила не входят
    (repo / 'tools' / 'floorplan' / 'etazhi' / 'rules' / 'b.json').write_text('{"b": 3}', encoding='utf-8')
    h1 = pz.sobrat(repo=repo)['pravila']
    assert h1['hesh'] != h0['hesh'] and h1['fajly']['tools/floorplan/etazhi/rules/b.json'] != h0['fajly']['tools/floorplan/etazhi/rules/b.json']
    (repo / 'tools' / 'scout' / 'rules' / 'try-vtoroj-prohod.json').write_text('{"enabled": true}', encoding='utf-8')
    assert pz.sobrat(repo=repo)['pravila']['hesh'] != h1['hesh']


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
    monkeypatch.setattr(tp, 'schitat', lambda c: None)
    assert tp.step(ctx) is None
    d = json.loads((opus / pz.PASPORT).read_text(encoding='utf-8'))
    assert d['vhod']['sha256'] == hashlib.sha256(b'png').hexdigest() and d['kod']['repo'] == str(ROOT)
    assert json.loads((opus / 'guard.json').read_text(encoding='utf-8')) == {'new': 'guard.json'}                      # установка прошла
    (opus / pz.PASPORT).unlink()
    monkeypatch.setattr(pz, 'zapisat', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('диск')))
    assert tp.step(ctx) is None                                                                                         # сбой паспорта задание не роняет
    assert 'паспорт задания не записан: RuntimeError: диск' in capsys.readouterr().out
