"""Включение/откат живого снимка `tools/ops/zhivoy_set.py` (T-vkl-kandidat; перенос в репо и сторож — T-20261204-20, совет 192). Только временные папки.
Договор «репо ↔ снимок» в большинстве проверок подменён (мир из трёх файлов договору не отвечает); настоящий договор — на подставном снимке в конце.
Запуск: `python -m pytest tools/ops/tests/test_zhivoy_set.py -q -p no:cacheprovider`."""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import zhivoy as Z  # noqa: E402
import zhivoy_set as ZS  # noqa: E402

NEW = 'versii-kandidat/20261204-0500-new'
OLD = 'versii/20261201-0400-old'
# чем кандидат отличается от живого в этом мире
OTLICHIYA = 'a.py,b.txt,c.txt'


def _sums(d):
    lines = ['%s  %s' % (hashlib.sha256(p.read_bytes()).hexdigest(), p.relative_to(d).as_posix())
             for p in sorted(d.rglob('*')) if p.is_file() and p.name != 'SHA256SUMS' and '__pycache__' not in p.parts]
    (d / 'SHA256SUMS').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return hashlib.sha256((d / 'SHA256SUMS').read_bytes()).hexdigest()


def mk_snap(d, files):
    """папка снимка; `{SAM}` в тексте → путь самой папки (как делает сборка) → sha256(SHA256SUMS)"""
    for fn, txt in files.items():
        p = d / fn
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt.replace('{SAM}', str(d)).replace('{IMYA}', d.name), encoding='utf-8')
    return _sums(d)


OBSHCHIE = {'put.py': "ROOT = '{SAM}'\n", 'imya.sh': 'SNAP=versii-kandidat/{IMYA}\n', 'sub/same.txt': 's\n'}


@pytest.fixture
def vor(tmp_path, monkeypatch):
    monkeypatch.delenv('ZHIVOY_FILE', raising=False)
    monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: {'rc': 0, 'oshibki': [], 'ne_prochitano': [], 'zametki': [], 'snimok': None})
    v = tmp_path / 'voronka'
    sha_old = mk_snap(v / OLD, dict(OBSHCHIE, **{'a.py': 'x = 1\n', 'b.txt': 'b\n', 'SNIMOK.md': 'шапка старой\n'}))
    sha_new = mk_snap(v / NEW, dict(OBSHCHIE, **{'a.py': 'x = 2\n', 'c.txt': 'c\n', 'SNIMOK.md': 'шапка новой\n', 'MANIFEST.md': 'm\n'}))
    (v / 'ZHIVOY').write_text('%s\n%s\n' % (OLD, sha_old), encoding='utf-8')
    return {'v': v, 'sha_old': sha_old, 'sha_new': sha_new, 'ptr': v / 'ZHIVOY', 'jr': v / 'ZHIVOY-ZHURNAL.md'}


def vkl_args(vor, *extra, osn='TG 2034 тест', menyayu=OTLICHIYA):
    a = ['vkl', '--voronka', str(vor['v']), '--snap', NEW, '--sha', vor['sha_new'], '--otkat-snap', OLD, '--otkat-sha', vor['sha_old'], '--repo', '3cb01a94e']
    if osn is not None:
        a += ['--osnovanie', osn]
    if menyayu is not None:
        a += ['--menyayu', menyayu]
    return a + list(extra)


def ne_zapisano(vor):
    return vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (OLD, vor['sha_old']) and not vor['jr'].exists()


def test_suho_nichego_ne_pishet(vor, capsys):
    assert ZS.main(vkl_args(vor)) == 0
    out = capsys.readouterr().out
    assert 'СУХО' in out and 'ВКЛЮЧЕНИЕ' in out and 'снимок сверен целиком: 7 файлов' in out and 'откат-снимок сверен целиком' in out
    assert 'договор (snimok_dogovor): сходится' in out and 'отличий 3' in out
    assert ne_zapisano(vor)


def test_zapis_bez_osnovaniya_otkaz_kod3(vor, capsys):
    assert ZS.main(vkl_args(vor, '--zapis', osn=None)) == 3
    assert 'ОТКАЗ' in capsys.readouterr().out and ne_zapisano(vor)


@pytest.mark.parametrize('sha,chto', [('1' * 64, 'СТОП'), ('abc', 'не 64 hex')])
def test_ne_tot_sha_stop(vor, capsys, sha, chto):
    a = vkl_args(vor, '--zapis')
    a[a.index('--sha') + 1] = sha
    assert ZS.main(a) == 1
    assert chto in capsys.readouterr().out and ne_zapisano(vor)


@pytest.mark.parametrize('papka,fn', [(NEW, 'c.txt'), (OLD, 'b.txt')])
def test_fajl_snimka_ili_otkata_izmenen_stop(vor, capsys, papka, fn):
    (vor['v'] / papka / fn).write_text('ИЗМЕНЁН\n', encoding='utf-8')   # SHA256SUMS тот же, файл другой
    assert ZS.main(vkl_args(vor, '--zapis')) == 1
    out = capsys.readouterr().out
    assert 'СТОП' in out and fn in out and ne_zapisano(vor)


def test_net_otkata_stop(vor, capsys):
    a = ['vkl', '--voronka', str(vor['v']), '--snap', NEW, '--sha', vor['sha_new'], '--osnovanie', 'x', '--zapis']
    assert ZS.main(a) == 1
    assert 'без отката не включаю' in capsys.readouterr().out and ne_zapisano(vor)


def test_net_papki_snimka_stop(vor, capsys):
    a = vkl_args(vor, '--zapis')
    a[a.index('--snap') + 1] = 'versii-kandidat/net-takogo'
    assert ZS.main(a) == 1
    assert 'нет ' in capsys.readouterr().out and ne_zapisano(vor)


# ── кандидат против живого ──

def test_sravnenie_put_svoej_papki_i_sluzhebnye_ne_otlichiya(vor):
    r = ZS.sravnit(str(vor['v'] / OLD), str(vor['v'] / NEW))
    assert r == {'изменены': ['a.py'], 'новые': ['c.txt'], 'пропали': ['b.txt']}          # put.py, imya.sh, SNIMOK.md, MANIFEST.md — не отличия
    assert ZS.sravnit(str(vor['v'] / NEW), str(vor['v'] / NEW)) == {'изменены': [], 'новые': [], 'пропали': []}


def test_ssylka_na_chuzhoj_snimok_eto_otlichie(vor):
    """файл кандидата, оставшийся смотреть в папку живого (не заменили путь), — отличие, а не «только путь»"""
    old, new = vor['v'] / OLD, vor['v'] / NEW
    (new / 'put.py').write_text("ROOT = '%s'\n" % old, encoding='utf-8')
    (old / 'imya.sh').write_text('SNAP=versii-kandidat/%s-bis\n' % old.name, encoding='utf-8')     # чужое имя с тем же началом — не «своя папка»
    r = ZS.sravnit(str(old), str(new))
    assert 'put.py' in r['изменены'] and 'imya.sh' in r['изменены']


def test_fajl_vne_sha256sums_i_vlozhennyj_manifest_vidny(vor):
    new = vor['v'] / NEW
    (new / 'podlozhen.py').write_text('1\n', encoding='utf-8')
    (new / 'sub' / 'MANIFEST.md').write_text('не служебный: не в корне\n', encoding='utf-8')
    (new / '__pycache__').mkdir()
    (new / '__pycache__' / 'a.pyc').write_bytes(b'x')
    assert ZS.sravnit(str(vor['v'] / OLD), str(new))['новые'] == ['c.txt', 'podlozhen.py', 'sub/MANIFEST.md']


def test_bez_menyayu_otkaz_i_nazyvaet_vse(vor, capsys):
    assert ZS.main(vkl_args(vor, '--zapis', menyayu=None)) == 3
    out = capsys.readouterr().out
    assert 'не названо в --menyayu файлов: 3' in out and all(x in out for x in ('a.py', 'b.txt', 'c.txt')) and 'ЗАПИСЫВАЮ' not in out
    assert ne_zapisano(vor)


def test_nazvany_ne_vse_otkaz(vor, capsys):
    assert ZS.main(vkl_args(vor, '--zapis', menyayu='a.py,c.txt')) == 3
    out = capsys.readouterr().out
    assert 'не названо в --menyayu файлов: 1' in out and '--menyayu b.txt' in out and ne_zapisano(vor)


def test_nazvano_lishnee_otkaz(vor, capsys):
    assert ZS.main(vkl_args(vor, '--zapis', menyayu=OTLICHIYA + ',put.py')) == 3
    assert 'не отличаются от живого: put.py' in capsys.readouterr().out and ne_zapisano(vor)


def test_menyayu_mozhno_povtoryat(vor):
    assert ZS.main(vkl_args(vor, '--menyayu', './c.txt', menyayu='a.py, b.txt')) == 0


def test_dogovor_ne_shoditsya_stop(vor, capsys, monkeypatch):
    monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: {'rc': 1, 'oshibki': ['раннер не знает ключ --x'], 'ne_prochitano': [], 'zametki': []})
    assert ZS.main(vkl_args(vor, '--zapis')) == 1
    out = capsys.readouterr().out
    assert 'РАСХОЖДЕНИЕ' in out and '--x' in out and 'договор «репо ↔ снимок» не сходится' in out and ne_zapisano(vor)


def test_dogovor_ne_prochitan_stop(vor, capsys, monkeypatch):
    monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: {'rc': 2, 'oshibki': [], 'ne_prochitano': ['в снимке нет run_sb100.agent.py'], 'zametki': []})
    assert ZS.main(vkl_args(vor, '--zapis')) == 1
    assert 'не проверено' in capsys.readouterr().out and ne_zapisano(vor)


def test_dogovor_zovetsya_na_kandidate(vor, monkeypatch):
    zvali = []
    monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: zvali.append(kw) or {'rc': 0, 'oshibki': [], 'ne_prochitano': [], 'zametki': []})
    assert ZS.main(vkl_args(vor)) == 0
    assert zvali == [{'snap': os.path.realpath(str(vor['v'] / NEW))}]


def test_ukazatel_ne_chitaetsya_stop(vor, capsys):
    vor['ptr'].write_text('мусор\n', encoding='utf-8')
    assert ZS.main(vkl_args(vor, '--zapis')) == 1
    assert 'не с чем сравнить' in capsys.readouterr().out
    assert vor['ptr'].read_text(encoding='utf-8') == 'мусор\n' and not vor['jr'].exists()


def test_zhivoj_pravili_rukami_vidno_i_nado_nazvat(vor, capsys):
    (vor['v'] / OLD / 'sub' / 'same.txt').write_text('правка в папке живого\n', encoding='utf-8')
    a = vkl_args(vor)
    a[a.index('--otkat-snap') + 1] = NEW                                      # откат — не на испорченный снимок
    a[a.index('--otkat-sha') + 1] = vor['sha_new']
    assert ZS.main(a) == 3
    out = capsys.readouterr().out
    assert 'живой снимок не сходится со своей записью' in out and '--menyayu sub/same.txt' in out


# ── запись и откат ──

def test_vkl_pishet_ukazatel_i_zhurnal(vor, capsys):
    old_md5 = hashlib.md5(vor['ptr'].read_bytes()).hexdigest()
    assert ZS.main(vkl_args(vor, '--zapis')) == 0
    assert 'ГОТОВО' in capsys.readouterr().out
    assert vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (NEW, vor['sha_new'])
    snap, sha = Z.verify(str(vor['ptr']), files=True)
    assert snap == str(vor['v'] / NEW) and sha == vor['sha_new']
    jt = vor['jr'].read_text(encoding='utf-8')
    assert jt.count('\n') == 1 and all(x in jt for x in ('ВКЛЮЧЕНИЕ', vor['sha_new'], '3cb01a94e', 'TG 2034 тест', 'указатель до: md5 ' + old_md5, 'otkat', OLD, vor['sha_old']))
    assert 'против живого 20261201-0400-old — изменены: a.py; новые: c.txt; пропали: b.txt' in jt and 'договор снимка: сходится' in jt
    assert not os.path.exists(str(vor['ptr']) + '.new')


def test_otkat_po_komande_iz_zhurnala_nastoyashchim_processom(vor):
    assert ZS.main(vkl_args(vor, '--zapis')) == 0
    md5_vkl = hashlib.md5(vor['ptr'].read_bytes()).hexdigest()
    parts = vor['jr'].read_text(encoding='utf-8').split('`')[1].split()      # «откат одной командой: `…`»
    assert parts[:2] == [sys.executable, '-I'] and parts[2] == str(OPS / 'zhivoy_set.py') and parts[3] == 'otkat' and '--zapis' in parts
    r = subprocess.run([sys.executable, '-I', parts[2], 'otkat', '--voronka', str(vor['v']), '--snap', OLD, '--sha', vor['sha_old'], '--osnovanie', 'откат', '--zapis'],
                       capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'), stdin=subprocess.DEVNULL, timeout=120)
    assert r.returncode == 0 and 'ГОТОВО' in r.stdout, r.stdout + r.stderr
    jt = vor['jr'].read_text(encoding='utf-8')
    assert jt.count('\n') == 2 and 'ОТКАТ' in jt and md5_vkl in jt.splitlines()[1]
    assert Z.verify(str(vor['ptr']), files=True)[1] == vor['sha_old']


def test_otkat_ne_zovet_storozha(vor, monkeypatch):
    assert ZS.main(vkl_args(vor, '--zapis')) == 0

    def nelzya(*a, **kw):
        raise AssertionError('откат не должен упираться в проверки включения')

    monkeypatch.setattr(ZS, 'storozh_vkl', nelzya)
    assert ZS.main(['otkat', '--voronka', str(vor['v']), '--snap', OLD, '--sha', vor['sha_old'], '--osnovanie', 'откат', '--zapis']) == 0


def test_preduprezhdenie_kogda_otkat_ne_raven_tekushchemu(vor, capsys):
    other = mk_snap(vor['v'] / 'versii' / 'old2', {'z.txt': 'z\n'})
    a = vkl_args(vor)
    a[a.index('--otkat-snap') + 1] = 'versii/old2'
    a[a.index('--otkat-sha') + 1] = other
    assert ZS.main(a) == 0
    assert 'это не «возврат к тому, что было»' in capsys.readouterr().out


def test_ukazatel_vne_voronka_s_otnositelnym_putem_stop(vor, tmp_path, capsys):
    out_ptr = tmp_path / 'drugoe' / 'ZHIVOY'
    out_ptr.parent.mkdir()
    assert ZS.main(vkl_args(vor, '--zapis', '--pointer', str(out_ptr), '--journal', str(tmp_path / 'j.md'))) == 1
    assert 'абсолютный --snap' in capsys.readouterr().out and not out_ptr.exists()


def test_absolyutnyj_snap_pishetsya_kak_zadan(vor, tmp_path):
    out_ptr = tmp_path / 'drugoe2' / 'ZHIVOY'
    out_ptr.parent.mkdir()
    out_ptr.write_text('%s\n%s\n' % (vor['v'] / OLD, vor['sha_old']), encoding='utf-8')
    a = vkl_args(vor, '--zapis', '--pointer', str(out_ptr), '--journal', str(tmp_path / 'j2.md'))
    a[a.index('--snap') + 1] = str(vor['v'] / NEW)
    assert ZS.main(a) == 0
    assert out_ptr.read_text(encoding='utf-8') == '%s\n%s\n' % (vor['v'] / NEW, vor['sha_new'])
    assert Z.verify(str(out_ptr), files=True)[1] == vor['sha_new']


def test_v_kode_ne_zashito_ni_odnogo_snimka():
    src = (OPS / 'zhivoy_set.py').read_text(encoding='utf-8')
    assert not [x for x in ('20261128-0400', '20261127-2105', '-t04', 'prompt-3') if x in src]


# ── настоящий договор ──

@pytest.mark.parametrize('bez_klyucha,kod', [(None, 0), ('--reader', 1)])
def test_nastoyashchij_dogovor_na_podstavnom_snimke(tmp_path, monkeypatch, capsys, bez_klyucha, kod):
    from test_snimok_dogovor import snimok

    monkeypatch.delenv('ZHIVOY_FILE', raising=False)
    v = tmp_path / 'voronka'
    shas = {}
    for rel, bez in ((OLD, None), (NEW, bez_klyucha)):
        (v / rel).parent.mkdir(parents=True)
        snimok(tmp_path / rel.split('/')[0], bez_klyucha=bez).rename(v / rel)
        shas[rel] = _sums(v / rel)
    (v / 'ZHIVOY').write_text('%s\n%s\n' % (OLD, shas[OLD]), encoding='utf-8')
    a = ['vkl', '--voronka', str(v), '--snap', NEW, '--sha', shas[NEW], '--otkat-snap', OLD, '--otkat-sha', shas[OLD]]
    if bez_klyucha:
        changed = ZS.sravnit(str(v / OLD), str(v / NEW))['изменены']
        assert changed
        a += ['--menyayu', ','.join(changed)]
    assert ZS.main(a) == kod, capsys.readouterr().out


# ── защита промпта чтения (T-20261211-snimok-238): откат промпта сборкой/включением — СТОП ──

PROMPT = ZS.PROMPT_V_SNIMKE
TEKST_NOVYJ = 'промпт v-новый\n'


@pytest.fixture
def vor_prompt(tmp_path, monkeypatch):
    """мир как vor, но в обоих снимках есть промпт чтения, в кандидате — другой текст (откат или замена); временные папки, живой ZHIVOY не трогаем"""
    monkeypatch.delenv('ZHIVOY_FILE', raising=False)
    monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: {'rc': 0, 'oshibki': [], 'ne_prochitano': [], 'zametki': [], 'snimok': None})
    v = tmp_path / 'voronka'
    sha_old = mk_snap(v / OLD, dict(OBSHCHIE, **{'a.py': 'x = 1\n', PROMPT: 'промпт v-прежний\n'}))
    sha_new = mk_snap(v / NEW, dict(OBSHCHIE, **{'a.py': 'x = 1\n', PROMPT: TEKST_NOVYJ}))
    (v / 'ZHIVOY').write_text('%s\n%s\n' % (OLD, sha_old), encoding='utf-8')
    return {'v': v, 'sha_old': sha_old, 'sha_new': sha_new, 'ptr': v / 'ZHIVOY', 'jr': v / 'ZHIVOY-ZHURNAL.md'}


def test_prompt_drugoj_bez_klyucha_otkaz_nazyvaet_fajl(vor_prompt, capsys):
    assert ZS.main(vkl_args(vor_prompt, '--zapis', menyayu=PROMPT)) == 1       # файл назван в --menyayu — раньше этого хватало
    out = capsys.readouterr().out
    assert 'СТОП' in out and PROMPT in out and 'не задан' in out
    assert ne_zapisano(vor_prompt)


def test_prompt_verhnyj_sha_prohodit(vor_prompt, capsys):
    sha = hashlib.sha256(TEKST_NOVYJ.encode('utf-8')).hexdigest()
    assert ZS.main(vkl_args(vor_prompt, '--zapis', '--prompt-sha', sha, menyayu=PROMPT)) == 0, capsys.readouterr().out
    assert vor_prompt['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (NEW, vor_prompt['sha_new'])


def test_prompt_neverny_sha_otkaz(vor_prompt, capsys):
    sha = hashlib.sha256('промпт v-прежний\n'.encode('utf-8')).hexdigest()    # sha ЖИВОГО текста — не того, что в кандидате
    assert ZS.main(vkl_args(vor_prompt, '--zapis', '--prompt-sha', sha, menyayu=PROMPT)) == 1
    out = capsys.readouterr().out
    assert PROMPT in out and 'другой' in out
    assert ne_zapisano(vor_prompt)


def test_prompt_klyuch_ne_nuzhen_esli_prompt_ne_menyaetsya(vor, capsys):
    assert ZS.main(vkl_args(vor, '--zapis')) == 0, capsys.readouterr().out      # в мире vor промпта в снимках нет — прежнее поведение


def test_prompt_propal_v_kandidate_otkaz(vor_prompt, capsys):
    os.replace(vor_prompt['v'] / NEW / PROMPT, vor_prompt['v'] / NEW / 'drugoe.md')
    sha = _sums(vor_prompt['v'] / NEW)
    a = vkl_args(vor_prompt, '--zapis', menyayu='drugoe.md,' + PROMPT)
    a[a.index('--sha') + 1] = sha
    assert ZS.main(a) == 1
    assert 'файла нет' in capsys.readouterr().out
