"""udalit_spisok.py: по списку удаляется только то, что прошло blok1.protected, входы наборов и остальные отказы."""
import json
import os
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
import blok1 as B  # noqa: E402
import udalit_spisok as U  # noqa: E402


class BezPrefiksa:
    """Шаблоны blok1 — только по пути внутри временной папки: её номер (pytest-75) и имя теста не должны решать исход."""

    def __init__(self, re_, prefix):
        self.re_, self.prefix = re_, prefix

    def search(self, s):
        return self.re_.search(s.replace(self.prefix, ''))


class Zhivye:
    zanyato: set = set()

    def holds(self, p):
        return p in self.zanyato


@pytest.fixture
def disk(tmp_path, monkeypatch):
    root = Path(os.path.realpath(tmp_path))
    monkeypatch.setattr(B, 'PROTECT_RE', BezPrefiksa(B.PROTECT_RE, str(root)))
    monkeypatch.setattr(B, 'VLADELEC_RE', BezPrefiksa(B.VLADELEC_RE, str(root)))
    monkeypatch.setattr(B, '_REESTR', {})
    monkeypatch.setattr(B, '_METKI', {})
    monkeypatch.setattr(B, 'Live', Zhivye)
    monkeypatch.setattr(Zhivye, 'zanyato', set())
    monkeypatch.setattr(B, 'active_plan_names', lambda: set())
    monkeypatch.setenv('REMLAB_VLADELEC', str(root / 'reestr.json'))
    monkeypatch.setattr(U, 'KORNI', (str(root / 'logs'),))
    monkeypatch.setattr(U, 'LOG', str(root / 'udalit.log'))
    return root


def fajl(root, rel):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'x' * 100)
    return p


def spisok(root, *puti):
    f = root / 'spisok.tsv'
    f.write_text('путь\tГБ\n' + ''.join(f'{p}\t0.1\n' for p in puti), encoding='utf-8')
    return str(f)


def test_suho_nichego_ne_trogaet(disk, capsys):
    p = fajl(disk, 'logs/T-20260101-x/render.png')
    assert U.main([spisok(disk, p)]) == 0 and p.exists()
    out = capsys.readouterr().out
    assert 'удалил бы: 1 ' in out and 'пропущено строк без пути: 1' in out and not (disk / 'udalit.log').exists()


def test_apply_udalyaet_tolko_prohodyashchee(disk, capsys):
    svoi = [fajl(disk, 'logs/T-20261210-p-divanmcp/foto75/112923_1/v2.png'),      # случай 13.12
            fajl(disk, 'logs/T-20261210-p-divanmcp/raw/112923_1/1.jpg'),
            fajl(disk, 'logs/T-20260101-x/raw_foto/a.png'),
            fajl(disk, 'logs/T-20260101-x/vhod-1a/vyrezki/a.png'),
            fajl(disk, 'logs/T-20260101-x/mesh_hunyuan.glb'),
            fajl(disk, 'logs/vladelec-fajly/tg1.png'),
            fajl(disk, 'logs/T-20260101-x/iz-reestra.png'),
            fajl(disk, 'logs/T-20260101-hr/a.png'),
            fajl(disk, 'logs/T-20260101-x/etalon/a.png'),
            fajl(disk, 'logs/T-20260101-k/wt/a.png'),
            fajl(disk, 'logs/T-20260101-x/zanyat.png'),
            fajl(disk, 'mimo/a.png')]
    fajl(disk, 'logs/T-20260101-hr/README.md').write_text('ХРАНИТЬ до приёмки', encoding='utf-8')
    fajl(disk, 'logs/T-20260101-k/wt/.git')
    (disk / 'reestr.json').write_text(json.dumps([{'fajl': str(disk / 'logs/T-20260101-x/iz-reestra.png')}]), encoding='utf-8')
    Zhivye.zanyato.add(str(disk / 'logs/T-20260101-x/zanyat.png'))
    ssylka = disk / 'logs/T-20260101-x/ssylka.png'
    ssylka.symlink_to(disk / 'mimo/a.png')
    lishnee = [fajl(disk, 'logs/T-20260101-x/render.png'), fajl(disk, 'logs/T-20260101-x/kesh/b.npz')]
    cherez_tochki = f'{disk}/logs/T-20260101-x/../../mimo/a.png'
    spis = spisok(disk, *svoi, ssylka, cherez_tochki, disk / 'logs', lishnee[0], lishnee[1].parent, disk / 'logs/net-takogo')
    assert U.main([spis, '--apply']) == 0
    assert [p for p in svoi if not p.exists()] == [] and ssylka.is_symlink() and (disk / 'logs').is_dir()
    assert [p for p in lishnee if p.exists()] == [] and not lishnee[1].parent.exists()      # контроль: удаление действительно работает
    out = capsys.readouterr().out
    assert 'УДАЛЕНО: 2 ' in out and f'отказано: {len(svoi) + 3}' in out and 'нет на диске: 1' in out
    otk = (disk / 'spisok.tsv.otkazano.tsv').read_text(encoding='utf-8')
    assert 'входы набора / конвейера' in otk and 'метка «хранить»' in otk and 'в реестре' in otk
    assert 'УДАЛЕНО: 2 ' in (disk / 'udalit.log').read_text(encoding='utf-8')


@pytest.mark.parametrize('vnutri', ['vladelec-foto.png', 'foto75/v0.png', 'mesh_hunyuan.glb'])
def test_katalog_s_otkaznym_vnutri_ostaetsya_celikom(disk, vnutri):
    drugoe = fajl(disk, 'logs/T-20260101-x/papka/render.png')
    svoj = fajl(disk, 'logs/T-20260101-x/papka/' + vnutri)
    assert U.main([spisok(disk, disk / 'logs/T-20260101-x/papka'), '--apply']) == 0
    assert drugoe.exists() and svoj.exists()


def test_reestr_bityj_nichego_ne_udalyaem(disk, capsys):
    (disk / 'reestr.json').write_text('{не json', encoding='utf-8')
    p = fajl(disk, 'logs/T-20260101-x/render.png')
    assert U.main([spisok(disk, p), '--apply']) == 0 and p.exists()
    assert 'реестр файлов владельца не читается' in capsys.readouterr().out


def test_net_spiska(disk):
    assert U.main([str(disk / 'net.tsv'), '--apply']) == 2
