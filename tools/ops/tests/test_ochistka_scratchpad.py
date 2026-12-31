"""Тесты `tools/ops/ochistka_scratchpad.py` (Z3270): чистка scratchpad Claude на pakardev не трогает лишнего.

Всё — во временной папке pytest (`tmp_path`), настоящий /tmp/claude-1000 не читается и не трогается.
Проверки вынесены в функции `_proverka_*(mod, tmp)`: обычные тесты зовут их с настоящим модулем, а мутанты (`test_mutant_*`) — с
копией исходника с одной сломанной защитой и ждут AssertionError (если мутант проходит — защита ничего не охраняла).
Запуск: `python -m pytest tools/ops/tests/test_ochistka_scratchpad.py -q -p no:cacheprovider`."""
from __future__ import annotations

import os
import sys
import time
import types
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
import ochistka_scratchpad as O  # noqa: E402

ISTOCHNIK = (OPS / 'ochistka_scratchpad.py').read_text(encoding='utf-8')
BOLSHOJ = 300 * 1024      # > 200 КБ
STARO_MIN = 130           # > 120 мин


def _fail(p: Path, razmer=BOLSHOJ, vozrast_min=STARO_MIN, atime_min=None):
    """Файл нужного размера; mtime и atime — `vozrast_min` минут назад (atime можно задать отдельно)."""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'x' * razmer)
    now = time.time()
    os.utime(p, (now - 60 * (vozrast_min if atime_min is None else atime_min), now - 60 * vozrast_min))
    return p


def _koren(tmp: Path) -> Path:
    k = tmp / 'claude-1000'
    (k / 'proj' / 'scratchpad').mkdir(parents=True)
    return k


def _zapusk(mod, k: Path, tmp: Path, *argv):
    return mod.main(['--koren', str(k), '--zhurnal-papka', str(tmp / 'zhurnal'), *argv])


def _zagruzit(zamena: list[tuple[str, str]]):
    """Копия модуля с подменами текста (мутант); каждая подмена обязана найтись — иначе тест сам ломается."""
    src = ISTOCHNIK
    for staroe, novoe in zamena:
        assert src.count(staroe) >= 1, f'мутант не применился: {staroe!r}'
        src = src.replace(staroe, novoe)
    mod = types.ModuleType('ochistka_mutant')
    mod.__file__ = str(OPS / 'ochistka_scratchpad.py')
    exec(compile(src, 'ochistka_mutant', 'exec'), mod.__dict__)
    return mod


# ---------- проверки (зовутся и с настоящим модулем, и с мутантами) ----------

def _proverka_vne_scratchpad(mod, tmp):
    k = _koren(tmp)
    vnutri = _fail(k / 'proj' / 'scratchpad' / 'sub' / 'a.bin')
    vne = _fail(k / 'proj' / 'drugoe' / 'b.bin')
    kornevoj = _fail(k / 'c.bin')
    pohozhij = _fail(k / 'proj' / 'scratchpad-kopiya' / 'd.bin')
    assert _zapusk(mod, k, tmp, '--udalit') == 0
    assert not vnutri.exists()
    assert vne.exists() and kornevoj.exists() and pohozhij.exists()


def _proverka_vozrast(mod, tmp):
    k = _koren(tmp)
    sp = k / 'proj' / 'scratchpad'
    svezhij = _fail(sp / 'fresh.bin', vozrast_min=60)
    svezhij_atime = _fail(sp / 'atime.bin', vozrast_min=300, atime_min=10)   # читали 10 минут назад — свежее по atime
    staryj = _fail(sp / 'old.bin', vozrast_min=300)
    assert _zapusk(mod, k, tmp, '--udalit') == 0
    assert svezhij.exists() and svezhij_atime.exists()
    assert not staryj.exists()


def _proverka_simlinki(mod, tmp):
    k = _koren(tmp)
    sp = k / 'proj' / 'scratchpad'
    vnesh = _fail(tmp / 'vnesh' / 'tsel.bin')                     # цель вне корня
    vnutr = _fail(sp / 'tsel2.bin')                               # цель внутри scratchpad (сама удаляется законно)
    s1 = sp / 'link-vnesh'
    s1.symlink_to(vnesh)
    s2 = sp / 'link-vnutr'
    s2.symlink_to(vnutr)
    kat = tmp / 'vnesh-papka'
    _fail(kat / 'v.bin')
    s3 = sp / 'link-papka'
    s3.symlink_to(kat, target_is_directory=True)                  # симлинк на каталог: внутрь не заходим
    assert _zapusk(mod, k, tmp, '--udalit') == 0
    assert vnesh.exists() and (kat / 'v.bin').exists()
    assert s1.is_symlink() and s2.is_symlink() and s3.is_symlink()


# ---------- обычные тесты ----------

def test_suho_po_umolchaniyu_nichego_ne_udalyaet(tmp_path, capsys):
    k = _koren(tmp_path)
    f = _fail(k / 'proj' / 'scratchpad' / 'a.bin')
    assert _zapusk(O, k, tmp_path) == 0
    assert f.exists()
    vyvod = capsys.readouterr().out
    assert str(f) in vyvod and 'сухо' in vyvod and 'найдено 1 файлов' in vyvod
    assert _zapusk(O, k, tmp_path, '--suho') == 0 and f.exists()
    assert not (tmp_path / 'zhurnal').exists()           # без удаления журнал не создаётся


def test_udalit_udalyaet_staroe_bolshoe(tmp_path, capsys):
    k = _koren(tmp_path)
    f = _fail(k / 'proj' / 'scratchpad' / 'a.bin')
    g = _fail(k / 'proj2' / 'x' / 'scratchpad' / 'y' / 'z.bin')
    assert _zapusk(O, k, tmp_path, '--udalit') == 0
    assert not f.exists() and not g.exists()
    assert 'удалено 2 файлов' in capsys.readouterr().out


def test_svezhie_i_malenkie_ostayutsya(tmp_path):
    k = _koren(tmp_path)
    sp = k / 'proj' / 'scratchpad'
    svezhij = _fail(sp / 'fresh.bin', vozrast_min=119)
    malenkij = _fail(sp / 'small.bin', razmer=100 * 1024)
    rovno = _fail(sp / 'rovno200.bin', razmer=200 * 1024)         # «больше 200 КБ», равно — не трогаем
    staryj = _fail(sp / 'old.bin')
    assert _zapusk(O, k, tmp_path, '--udalit') == 0
    assert svezhij.exists() and malenkij.exists() and rovno.exists()
    assert not staryj.exists()


def test_parametry_porogov(tmp_path):
    k = _koren(tmp_path)
    f = _fail(k / 'proj' / 'scratchpad' / 'a.bin', razmer=50 * 1024, vozrast_min=20)
    assert _zapusk(O, k, tmp_path, '--udalit') == 0 and f.exists()
    assert _zapusk(O, k, tmp_path, '--udalit', '--starshe-min', '10', '--bolshe-kb', '10') == 0
    assert not f.exists()


def test_vozrast_berem_svezhee_iz_mtime_i_atime(tmp_path):
    _proverka_vozrast(O, tmp_path)


def test_vne_scratchpad_ostayotsya(tmp_path):
    _proverka_vne_scratchpad(O, tmp_path)


def test_simlinki_ne_udalyayutsya_i_tsel_ostayotsya(tmp_path):
    _proverka_simlinki(O, tmp_path)


def test_otkrytyj_fajl_ostayotsya(tmp_path):
    k = _koren(tmp_path)
    sp = k / 'proj' / 'scratchpad'
    otkryt = _fail(sp / 'open.bin')
    zakryt = _fail(sp / 'closed.bin')
    with open(otkryt, 'rb'):                                      # процесс (этот) держит файл открытым
        assert _zapusk(O, k, tmp_path, '--udalit') == 0
        assert otkryt.exists() and not zakryt.exists()
    os.utime(otkryt, (time.time() - 9000, time.time() - 9000))    # чтение обновило atime — вернуть старый вид
    assert _zapusk(O, k, tmp_path, '--udalit') == 0
    assert not otkryt.exists()


def test_storozh_500_mb_molchit_700_mb_udalyaet(tmp_path, monkeypatch, capsys):
    k = _koren(tmp_path)
    f = _fail(k / 'proj' / 'scratchpad' / 'a.bin')
    monkeypatch.setattr(O, 'razmer_mb', lambda shablon: 500.0)
    assert _zapusk(O, k, tmp_path, '--storozh') == 0
    assert f.exists() and capsys.readouterr().out == ''
    monkeypatch.setattr(O, 'razmer_mb', lambda shablon: 700.0)
    assert _zapusk(O, k, tmp_path, '--storozh') == 0
    assert not f.exists() and 'удалено 1 файлов' in capsys.readouterr().out


def test_znacheniya_po_umolchaniyu():
    a = O.razbor([])
    assert (a.porog_mb, a.max_udalit, a.starshe_min, a.bolshe_kb, a.koren) == (600, 2000, 120, 200, '/tmp/claude-1000')
    assert a.udalit is False and a.storozh is False       # без флагов — сухо


def test_razmer_mb_schitaet_soseduyushchie_claude(tmp_path):
    (tmp_path / 'claude-1000' / 's').mkdir(parents=True)
    (tmp_path / 'claude-host-1000').mkdir()
    (tmp_path / 'drugaya').mkdir()
    (tmp_path / 'claude-1000' / 's' / 'a.bin').write_bytes(os.urandom(3 * 1024 * 1024))
    (tmp_path / 'claude-host-1000' / 'b.bin').write_bytes(os.urandom(2 * 1024 * 1024))
    (tmp_path / 'drugaya' / 'c.bin').write_bytes(os.urandom(5 * 1024 * 1024))
    m = O.razmer_mb(str(tmp_path / 'claude-*'))
    assert 4.9 < m < 5.5


def test_limit_udalit_nichego_ne_udalyaet_i_pishet_trevogu(tmp_path, capsys):
    k = _koren(tmp_path)
    fajly = [_fail(k / 'proj' / 'scratchpad' / f'{i}.bin', razmer=201 * 1024) for i in range(5)]
    assert _zapusk(O, k, tmp_path, '--udalit', '--max-udalit', '4') == 3
    assert all(f.exists() for f in fajly)
    assert '❗' in capsys.readouterr().err
    assert _zapusk(O, k, tmp_path, '--udalit', '--max-udalit', '5') == 0       # ровно по лимиту — идёт
    assert not any(f.exists() for f in fajly)


def test_zhurnal_polya_i_svodka(tmp_path, capsys):
    k = _koren(tmp_path)
    f = _fail(k / 'proj' / 'scratchpad' / 'a.bin', razmer=400 * 1024, vozrast_min=200)
    _fail(k / 'proj' / 'scratchpad' / 'ostalsya.bin', vozrast_min=10)
    assert _zapusk(O, k, tmp_path, '--udalit') == 0
    zh = list((tmp_path / 'zhurnal').glob('tmp-claude-udaleno-[0-9][0-9][0-9][0-9].txt'))
    assert len(zh) == 1
    stroki = zh[0].read_text(encoding='utf-8').splitlines()
    put, kb, vozrast = stroki[0].split('\t')
    assert put == str(f) and kb == '400' and 199 <= int(vozrast) <= 201
    assert stroki[-1].startswith('# удалено 1 файлов, ')
    vyvod = capsys.readouterr().out
    assert 'удалено 1 файлов, 0 МБ, свободно стало ' in vyvod and vyvod.strip().endswith('МБ')


def test_net_kornya_ne_padaet(tmp_path):
    assert O.main(['--koren', str(tmp_path / 'net-takoj'), '--zhurnal-papka', str(tmp_path / 'z'), '--udalit']) == 0


# ---------- мутанты: сломанная защита ловится тестами ----------

def test_mutant_net_proverki_scratchpad(tmp_path):
    mod = _zagruzit([("if 'scratchpad' not in real[len(real_koren):].split(os.sep)[:-1]:", 'if False:')])
    with pytest.raises(AssertionError):
        _proverka_vne_scratchpad(mod, tmp_path)


def test_mutant_vozrast_ignoriruetsya(tmp_path):
    # возраст проверяется дважды (список и повтор перед unlink) — ломаем обе проверки
    mod = _zagruzit([('vozrast <= starshe_min or ', ''), ('<= starshe_min:\n        return False', '<= -1:\n        return False')])
    with pytest.raises(AssertionError):
        _proverka_vozrast(mod, tmp_path)


def test_mutant_udalyaet_simlinki(tmp_path):
    mod = _zagruzit([('os.lstat(', 'os.stat(')])
    with pytest.raises(AssertionError):
        _proverka_simlinki(mod, tmp_path)


def test_mutant_otkrytye_ne_uchityvayutsya(tmp_path):
    mod = _zagruzit([('if real in otkr:', 'if False:')])
    k = _koren(tmp_path)
    f = _fail(k / 'proj' / 'scratchpad' / 'open.bin')
    with open(f, 'rb'):
        assert _zapusk(mod, k, tmp_path, '--udalit') == 0
        assert not f.exists()          # мутант удалил открытый файл — настоящий (test_otkrytyj_fajl_ostayotsya) этого не допускает
