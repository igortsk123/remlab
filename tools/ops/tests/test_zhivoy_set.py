"""Включение/откат живого снимка `tools/ops/zhivoy_set.py` (T-vkl-kandidat; перенос в репо и сторож — T-20261204-20, совет 192). Только временные папки.
Договор «репо ↔ снимок» в большинстве проверок подменён (мир из трёх файлов договору не отвечает); настоящий договор — на подставном снимке в конце.
Запуск: `python -m pytest tools/ops/tests/test_zhivoy_set.py -q -p no:cacheprovider`."""
import hashlib
import itertools
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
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
REPO_SHA = '3cb01a94e' + '0' * 31          # SHA воркера (полный): его подписывает кнопка
VLADELEC = 424242                           # тестовый chat_id владельца (не настоящий)
_nomer = itertools.count()


def _klyuch(d, imya):
    subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', imya, '-f', str(d / imya)], check=True, capture_output=True)
    return d / imya


def _zamok(d, klyuch, chat=VLADELEC):
    """папка как /etc/remlab-zhivoy: allowed_signers (открытый ключ ворот) + chat_id; обычные файлы 0644"""
    d.mkdir()
    pub = Path(str(klyuch) + '.pub').read_text().split()
    (d / 'allowed_signers').write_text('%s namespaces="%s" %s %s\n' % (ZS.PODPISANT, ZS.NS_PODPISI, pub[0], pub[1]))
    (d / 'chat_id').write_text('%d\n' % chat)
    for p in d.iterdir():
        p.chmod(0o644)
    return d


@pytest.fixture(scope='session')
def vorota(tmp_path_factory):
    """тестовый ключ «ворот» — только во временной папке; настоящий /etc/remlab-zhivoy тесты не читают (кроме проверки изоляции)"""
    if shutil.which('ssh-keygen') is None:
        return None
    d = tmp_path_factory.mktemp('vorota')
    k = _klyuch(d, 'vorota_ed25519')
    return {'klyuch': k, 'zamok': _zamok(d / 'zamok', k), 'papka': d}


def podpisat(vor, klyuch=None, ns=ZS.NS_PODPISI, **izm):
    """решение кнопки, как его подпишут ворота: JSON канонический + .sig → путь"""
    vt = vor['vorota']
    if vt is None:
        pytest.skip('нужен ssh-keygen')
    d = {'deystvie': 'vkl', 'sha_snimka': vor['sha_new'], 'sha_vorkera': REPO_SHA, 'nonce': secrets.token_hex(16),
         'srok': int(time.time()) + 3600, 'chat_id': VLADELEC}
    d.update(izm)
    d = {k: v for k, v in d.items() if v is not ...}
    dannye = ZS.kanon_podpisi(d)
    put = vor['v'].parent / ('reshenie-%d.json' % next(_nomer))
    put.write_bytes(dannye)
    r = subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-n', ns, '-f', str(klyuch or vt['klyuch'])], input=dannye, capture_output=True)
    assert r.returncode == 0, r.stderr
    Path(str(put) + '.sig').write_bytes(r.stdout)
    return put


@pytest.fixture
def vor(tmp_path, monkeypatch, vorota):
    monkeypatch.delenv('ZHIVOY_FILE', raising=False)
    monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: {'rc': 0, 'oshibki': [], 'ne_prochitano': [], 'zametki': [], 'snimok': None})
    v = tmp_path / 'voronka'
    sha_old = mk_snap(v / OLD, dict(OBSHCHIE, **{'a.py': 'x = 1\n', 'b.txt': 'b\n', 'SNIMOK.md': 'шапка старой\n'}))
    sha_new = mk_snap(v / NEW, dict(OBSHCHIE, **{'a.py': 'x = 2\n', 'c.txt': 'c\n', 'SNIMOK.md': 'шапка новой\n', 'MANIFEST.md': 'm\n'}))
    (v / 'ZHIVOY').write_text('%s\n%s\n' % (OLD, sha_old), encoding='utf-8')
    return {'v': v, 'sha_old': sha_old, 'sha_new': sha_new, 'ptr': v / 'ZHIVOY', 'jr': v / 'ZHIVOY-ZHURNAL.md', 'vorota': vorota}


def vkl_args(vor, *extra, osn='TG 2034 тест', menyayu=OTLICHIYA, podpis='sama', zamok='test'):
    """podpis: 'sama' — к --zapis тестовая подпись кнопки (старые сценарии записи); None — без подписи; путь — эта.
    zamok: 'test' — временная папка ключа ворот; None — не задавать (берётся настоящий ZS.ZAMOK); путь — этот."""
    a = ['vkl', '--voronka', str(vor['v']), '--snap', NEW, '--sha', vor['sha_new'], '--otkat-snap', OLD, '--otkat-sha', vor['sha_old'], '--repo', REPO_SHA]
    if osn is not None:
        a += ['--osnovanie', osn]
    if menyayu is not None:
        a += ['--menyayu', menyayu]
    if zamok == 'test':
        a += ['--zamok', str(vor['vorota']['zamok']) if vor['vorota'] else '/nonexistent-zamok']
    elif zamok is not None:
        a += ['--zamok', str(zamok)]
    if podpis == 'sama' and '--zapis' in extra:
        a += ['--podpis', str(podpisat(vor))]
    elif podpis not in ('sama', None):
        a += ['--podpis', str(podpis)]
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
    nonce = (vor['ptr'].parent / 'ZHIVOY.nonce').read_text(encoding='utf-8').split()
    assert len(nonce) == 1 and ('кнопка владельца: nonce %s, chat_id %d' % (nonce[0], VLADELEC)) in jt


def istoriya_vypuska(vor, *dop, snap=NEW, sha=None):
    """защищённая история, как её пишет приёмщик: последний выпуск — включение снимка snap поверх OLD"""
    h = vor['v'].parent / 'istoriya.jsonl'
    zap = [{'n': 1, 'deystvie': 'vkl', 'faza': 'gotovo', 'nonce': 'a' * 32, 'snap': str(vor['v'] / snap), 'sha': sha or vor['sha_new'],
            'prev_snap': str(vor['v'] / OLD), 'prev_sha': vor['sha_old'], 'sha_vorkera': REPO_SHA, 'at': 't'}] + list(dop)
    h.write_text(''.join(json.dumps(z, ensure_ascii=False) + '\n' for z in zap), encoding='utf-8')
    h.chmod(0o644)
    return h


def otkat_args(vor, *extra, snap=OLD, sha=None, istoriya='sama'):
    a = ['otkat', '--voronka', str(vor['v']), '--snap', snap, '--sha', sha or vor['sha_old'], '--osnovanie', 'откат', '--zapis']
    if istoriya == 'sama':
        a += ['--istoriya', str(istoriya_vypuska(vor))]
    elif istoriya is not None:
        a += ['--istoriya', str(istoriya)]
    return a + list(extra)


def test_vkl_zhurnal_zakrytyj_repo(vor):
    """Z101: снимок с закрытым репо — SHA воркера (--repo) основного репо, наложение промптов закрытого репо — в журнал из MANIFEST снимка."""
    psha = 'e' * 40
    (vor['v'] / NEW / 'MANIFEST.md').write_text('- закрытый репо: /x/priv, SHA **%s** (промпты)\n' % psha, encoding='utf-8')
    vor['sha_new'] = _sums(vor['v'] / NEW)
    assert ZS.main(vkl_args(vor, '--zapis')) == 0
    assert 'SHA репо %s · закрытый репо %s · sha256' % (REPO_SHA, psha) in vor['jr'].read_text(encoding='utf-8')


def test_otkat_po_komande_iz_zhurnala_nastoyashchim_processom(vor):
    h = istoriya_vypuska(vor)
    assert ZS.main(vkl_args(vor, '--zapis', '--istoriya', str(h))) == 0
    md5_vkl = hashlib.md5(vor['ptr'].read_bytes()).hexdigest()
    parts = vor['jr'].read_text(encoding='utf-8').split('`')[1].split()      # «откат одной командой: `…`»
    assert parts[:2] == [sys.executable, '-I'] and parts[2] == str(OPS / 'zhivoy_set.py') and parts[3] == 'otkat' and '--zapis' in parts
    assert parts[parts.index('--istoriya') + 1] == str(h)
    r = subprocess.run([sys.executable, '-I', parts[2], 'otkat', '--voronka', str(vor['v']), '--snap', OLD, '--sha', vor['sha_old'], '--osnovanie', 'откат',
                        '--istoriya', str(h), '--zapis'],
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
    assert ZS.main(otkat_args(vor)) == 0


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
def vor_prompt(tmp_path, monkeypatch, vorota):
    """мир как vor, но в обоих снимках есть промпт чтения, в кандидате — другой текст (откат или замена); временные папки, живой ZHIVOY не трогаем"""
    monkeypatch.delenv('ZHIVOY_FILE', raising=False)
    monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: {'rc': 0, 'oshibki': [], 'ne_prochitano': [], 'zametki': [], 'snimok': None})
    v = tmp_path / 'voronka'
    sha_old = mk_snap(v / OLD, dict(OBSHCHIE, **{'a.py': 'x = 1\n', PROMPT: 'промпт v-прежний\n'}))
    sha_new = mk_snap(v / NEW, dict(OBSHCHIE, **{'a.py': 'x = 1\n', PROMPT: TEKST_NOVYJ}))
    (v / 'ZHIVOY').write_text('%s\n%s\n' % (OLD, sha_old), encoding='utf-8')
    return {'v': v, 'sha_old': sha_old, 'sha_new': sha_new, 'ptr': v / 'ZHIVOY', 'jr': v / 'ZHIVOY-ZHURNAL.md', 'vorota': vorota}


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


# ── Z101 Г5: подпись кнопки владельца — без неё vkl --zapis код 4 ──

def nonce_net(vor):
    return not (vor['ptr'].parent / 'ZHIVOY.nonce').exists()


def nuzhny_vorota(vor):
    """Z447: проверки замка без папки ворот бессмысленны — без ssh-keygen тестового замка нет, скрипт честно в переходном режиме"""
    if vor['vorota'] is None:
        pytest.skip('нужен ssh-keygen')


def test_g5_zapis_bez_podpisi_kod4(vor, capsys):
    nuzhny_vorota(vor)
    assert ZS.main(vkl_args(vor, '--zapis', podpis=None)) == 4
    out = capsys.readouterr().out
    assert 'ОТКАЗ (код 4)' in out and 'нет подписи кнопки владельца' in out and 'ГОТОВО' not in out
    assert ne_zapisano(vor) and nonce_net(vor)


def test_g5_suho_bez_podpisi_kak_ranshe(vor):
    assert ZS.main(vkl_args(vor, podpis=None)) == 0 and ne_zapisano(vor)


@pytest.mark.parametrize('izm,prichina', [
    ({'chat_id': VLADELEC + 1}, 'не из чата владельца'),
    ({'chat_id': str(VLADELEC)}, 'не из чата владельца'),
    ({'srok': int(time.time()) - 5}, 'срок подписи истёк'),
    ({'srok': int(time.time()) + 40 * 3600}, 'дальше 36 ч'),
    ({'srok': float(int(time.time()) + 600)}, 'срок'),
    ({'sha_snimka': '1' * 64}, 'подписан снимок'),
    ({'sha_vorkera': 'f' * 40}, 'подписан воркер'),
    ({'deystvie': 'otkat'}, 'не включение'),
    ({'lishnee': 1}, 'поля решения не те'),
    ({'nonce': ...}, 'поля решения не те'),
    ({'nonce': 'не-hex'}, 'nonce не'),
])
def test_g5_ne_ta_podpis_kod4(vor, capsys, izm, prichina):
    p = podpisat(vor, **izm)
    assert ZS.main(vkl_args(vor, '--zapis', podpis=p)) == 4
    out = capsys.readouterr().out
    assert 'ОТКАЗ (код 4)' in out and prichina in out, out[-400:]
    assert ne_zapisano(vor) and nonce_net(vor)


def test_g5_chuzhoj_klyuch_prostranstvo_i_pravka_kod4(vor, tmp_path, capsys):
    if vor['vorota'] is None:
        pytest.skip('нужен ssh-keygen')
    chuzhoj = _klyuch(tmp_path, 'chuzhoj_ed25519')
    for p in (podpisat(vor, klyuch=chuzhoj), podpisat(vor, ns='file')):
        assert ZS.main(vkl_args(vor, '--zapis', podpis=p)) == 4
        assert 'подпись не ключа ворот' in capsys.readouterr().out
    p = podpisat(vor)
    p.write_bytes(p.read_bytes().replace(REPO_SHA.encode(), b'4' * 40))       # решение поправили после подписи
    assert ZS.main(vkl_args(vor, '--zapis', '--repo', '4' * 40, podpis=p)) == 4
    assert 'подпись не ключа ворот' in capsys.readouterr().out
    assert ne_zapisano(vor) and nonce_net(vor)


def test_g5_povtor_nonce_kod4(vor, capsys):
    p = podpisat(vor)
    assert ZS.main(vkl_args(vor, '--zapis', podpis=p)) == 0
    vor['ptr'].write_text('%s\n%s\n' % (OLD, vor['sha_old']), encoding='utf-8')    # вернули живой — то же нажатие ещё раз
    assert ZS.main(vkl_args(vor, '--zapis', podpis=p)) == 4
    assert 'уже использован' in capsys.readouterr().out
    assert vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (OLD, vor['sha_old'])


@pytest.mark.parametrize('chto,kod', [('osn', 3), ('menyayu', 3), ('sha', 1), ('dogovor', 1)])
def test_g5_kod4_posle_proverok_poryadka(vor, capsys, monkeypatch, chto, kod):
    """порядок (план Z101 Г5, поправка 11): --osnovanie, договор, --prompt-sha, --menyayu, sha снимка — раньше кода 4"""
    kw = {'osn': None} if chto == 'osn' else {'menyayu': None} if chto == 'menyayu' else {}
    a = vkl_args(vor, '--zapis', podpis=None, **kw)
    if chto == 'sha':
        a[a.index('--sha') + 1] = '1' * 64
    if chto == 'dogovor':
        monkeypatch.setattr(ZS.SD, 'proverit', lambda **kw: {'rc': 1, 'oshibki': ['x'], 'ne_prochitano': [], 'zametki': []})
    assert ZS.main(a) == kod
    assert 'код 4' not in capsys.readouterr().out and ne_zapisano(vor)


def test_g5_izolyaciya_testovoj_podpisi(vor, capsys):
    """тестовая подпись годится только с тестовой папкой ключа: с настоящим замком (ZS.ZAMOK) — код 4, указатель не тронут"""
    assert ZS.ZAMOK == '/etc/remlab-zhivoy'
    p = podpisat(vor)
    assert ZS.main(vkl_args(vor, '--zapis', podpis=p, zamok=None)) == 4
    assert 'ОТКАЗ (код 4)' in capsys.readouterr().out and ne_zapisano(vor) and nonce_net(vor)


def test_g5_fajly_zamka_ssylka_i_obshchaya_zapis_kod4(vor, tmp_path, capsys):
    if vor['vorota'] is None:
        pytest.skip('нужен ssh-keygen')
    z = _zamok(tmp_path / 'z2', vor['vorota']['klyuch'])
    (z / 'allowed_signers').chmod(0o666)
    assert ZS.main(vkl_args(vor, '--zapis', zamok=z)) == 4
    assert 'на запись не только владельцу' in capsys.readouterr().out
    z3 = tmp_path / 'z3'
    z3.mkdir()
    (z3 / 'allowed_signers').symlink_to(vor['vorota']['zamok'] / 'allowed_signers')
    (z3 / 'chat_id').write_text('%d\n' % VLADELEC)
    (z3 / 'chat_id').chmod(0o644)
    assert ZS.main(vkl_args(vor, '--zapis', zamok=z3)) == 4
    assert 'не обычный файл' in capsys.readouterr().out
    p = podpisat(vor)
    os.replace(str(p) + '.sig', str(p) + '.sig-nastoyashchaya')
    os.symlink(str(p) + '.sig-nastoyashchaya', str(p) + '.sig')
    assert ZS.main(vkl_args(vor, '--zapis', podpis=p)) == 4
    assert 'подпись — ссылка' in capsys.readouterr().out
    assert ne_zapisano(vor) and nonce_net(vor)


def test_g5_suho_proveryaet_podpis_i_ne_tratit_nonce(vor, capsys):
    assert ZS.main(vkl_args(vor, podpis=podpisat(vor, chat_id=1))) == 4
    assert ZS.main(vkl_args(vor, podpis=podpisat(vor))) == 0
    assert 'кнопка владельца: nonce' in capsys.readouterr().out and nonce_net(vor) and ne_zapisano(vor)


def test_g5_nonce_tratitsya_do_zapisi_ukazatelya(vor, monkeypatch):
    """сбой между nonce и указателем: решение потрачено, указатель прежний — повтора того же нажатия не будет"""
    p = podpisat(vor)
    nonce = json.loads(p.read_bytes())['nonce']

    def sboj(*a, **kw):
        raise OSError('сбой диска')

    monkeypatch.setattr(ZS.os, 'replace', sboj)
    with pytest.raises(OSError):
        ZS.main(vkl_args(vor, '--zapis', podpis=p))
    assert (vor['ptr'].parent / 'ZHIVOY.nonce').read_text(encoding='utf-8') == nonce + '\n'
    assert vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (OLD, vor['sha_old'])


def test_g5_otkat_bez_podpisi(vor):
    assert ZS.main(vkl_args(vor, '--zapis')) == 0
    assert ZS.main(otkat_args(vor, '--zamok', '/nonexistent-zamok')) == 0


# ── Z101 Г2: откат с --zapis — только на предшественника из защищённой истории ──

def na_new(vor):
    """включили NEW (как приёмщик) и проверка, что откат его не тронул"""
    assert ZS.main(vkl_args(vor, '--zapis')) == 0
    return lambda: vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (NEW, vor['sha_new'])


def test_g2_otkat_bez_istorii_kod4(vor, capsys):
    ostalsya = na_new(vor)
    assert ZS.main(otkat_args(vor, istoriya=None)) == 4
    assert 'нет защищённой истории' in capsys.readouterr().out and ostalsya()


def test_g2_otkat_ne_na_predshestvennika_kod4(vor, capsys):
    ostalsya = na_new(vor)
    tretij = mk_snap(vor['v'] / 'versii' / 'tretij', {'z.txt': 'z\n'})
    assert ZS.main(otkat_args(vor, snap='versii/tretij', sha=tretij)) == 4
    assert 'только на предшественника' in capsys.readouterr().out and ostalsya()


@pytest.mark.parametrize('dop,prichina', [
    ({'n': 2, 'deystvie': 'otkat', 'faza': 'gotovo', 'snap': 'OLD', 'sha': 'old'}, 'по цепочке запрещён'),
    ({'n': 2, 'deystvie': 'vkl', 'faza': 'nachato', 'nonce': 'b' * 32}, 'не закончено'),
])
def test_g2_otkat_cepochka_i_nezakonchennoe_kod4(vor, capsys, dop, prichina):
    ostalsya = na_new(vor)
    dop = {k: (str(vor['v'] / OLD) if v == 'OLD' else vor['sha_old'] if v == 'old' else v) for k, v in dop.items()}
    assert ZS.main(otkat_args(vor, istoriya=istoriya_vypuska(vor, dop))) == 4
    assert prichina in capsys.readouterr().out and ostalsya()


def test_g2_otkat_ukazatel_ne_na_poslednem_vypuske_kod4(vor, capsys):
    """указатель на OLD (ещё не включали), а история говорит «последний — NEW» — откат не по истории"""
    assert ZS.main(otkat_args(vor)) == 4
    assert 'не на последнем выпуске истории' in capsys.readouterr().out
    assert vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (OLD, vor['sha_old'])


def test_g2_istoriya_ssylka_obshchaya_zapis_ili_musor_kod4(vor, capsys, tmp_path):
    ostalsya = na_new(vor)
    h = istoriya_vypuska(vor)
    s = tmp_path / 'ssylka.jsonl'
    s.symlink_to(h)
    assert ZS.main(otkat_args(vor, istoriya=s)) == 4
    assert 'не обычный файл' in capsys.readouterr().out
    h.chmod(0o666)
    assert ZS.main(otkat_args(vor, istoriya=h)) == 4
    assert 'на запись не только владельцу' in capsys.readouterr().out
    h.chmod(0o644)
    h.write_text('не json\n', encoding='utf-8')
    assert ZS.main(otkat_args(vor, istoriya=h)) == 4
    assert 'не JSON' in capsys.readouterr().out and ostalsya()


def test_g2_otkat_bez_zapisi_istoriya_ne_nuzhna(vor):
    assert ZS.main(otkat_args(vor, istoriya=None)[:-1]) == 0      # без --zapis — проверка, как раньше


# ── приёмка r5 (23.12): С8 переходный режим «замок не включён», С7 основание одной строкой ──

def test_s8_perehod_bez_zamka_vkl_i_otkat_kak_ranshe_gromko(vor, tmp_path, capsys):
    net = str(tmp_path / "net-zamka")
    assert ZS.main(vkl_args(vor, "--zapis", podpis=None, zamok=net)) == 0
    out = capsys.readouterr().out
    assert "ВНИМАНИЕ · ЗАМОК НЕ ВКЛЮЧЁН" in out and "ГОТОВО" in out
    assert vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (NEW, vor['sha_new']) and nonce_net(vor)
    zh = vor['jr'].read_text(encoding='utf-8').splitlines()
    assert len(zh) == 1 and "ВКЛЮЧЕНИЕ" in zh[0] and "ЗАМОК НЕ ВКЛЮЧЁН (нет %s)" % net in zh[0]
    assert ZS.main(otkat_args(vor, "--zamok", net, istoriya=None)) == 0
    zh = vor['jr'].read_text(encoding='utf-8').splitlines()
    assert len(zh) == 2 and "ОТКАТ" in zh[1] and "ЗАМОК НЕ ВКЛЮЧЁН" in zh[1] and ne_zapisano(vor) is False
    assert vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (OLD, vor['sha_old'])


def test_s8_papka_zamka_est_tolko_s_podpisyu(vor, capsys):
    nuzhny_vorota(vor)
    assert ZS.main(vkl_args(vor, "--zapis", podpis=None)) == 4                 # папка замка есть (тестовая) — без подписи нельзя
    out = capsys.readouterr().out
    assert "ЗАМОК НЕ ВКЛЮЧЁН" not in out and ne_zapisano(vor)
    assert ZS.main(otkat_args(vor, istoriya=None)[:-1] + ["--zamok", str(vor["vorota"]["zamok"]), "--zapis"]) == 4
    assert "ЗАМОК НЕ ВКЛЮЧЁН" not in capsys.readouterr().out


def test_s8_bez_vozvrata_posle_pervoj_podpisi(vor, tmp_path, capsys):
    """подпись кнопки уже тратилась (<указатель>.nonce) — папку замка убрали, а переходного режима нет"""
    assert ZS.main(vkl_args(vor, "--zapis")) == 0 and not nonce_net(vor)
    net = str(tmp_path / "net-zamka")
    capsys.readouterr()
    assert ZS.main(otkat_args(vor, '--zamok', net, istoriya=None)) == 4
    assert "ЗАМОК НЕ ВКЛЮЧЁН" not in capsys.readouterr().out
    assert vor['ptr'].read_text(encoding='utf-8') == '%s\n%s\n' % (NEW, vor['sha_new'])
    vor['ptr'].write_text('%s\n%s\n' % (OLD, vor['sha_old']), encoding='utf-8')
    assert ZS.main(vkl_args(vor, "--zapis", podpis=None, zamok=net)) == 4
    assert "ЗАМОК НЕ ВКЛЮЧЁН" not in capsys.readouterr().out



def test_z8_s2_visyachaya_ssylka_vmesto_papki_zamka_eto_zamok(vor, tmp_path, capsys):
    """З8/S2 (r5 круг 2): папку замка подменили висячей ссылкой — это всё равно «замок включён» (lexists), не переходный режим"""
    ssylka = tmp_path / "zamok-ssylka"
    ssylka.symlink_to(tmp_path / "netu-takoj-papki")
    assert ZS.zamok_vklyuchen(str(ssylka), str(vor["ptr"])) is True
    assert ZS.main(vkl_args(vor, "--zapis", podpis=None, zamok=str(ssylka))) == 4
    assert "ЗАМОК НЕ ВКЛЮЧЁН" not in capsys.readouterr().out and ne_zapisano(vor)

def test_s8_suho_v_perehode_nichego_ne_pishet(vor, tmp_path):
    assert ZS.main(vkl_args(vor, podpis=None, zamok=str(tmp_path / "net"))) == 0 and ne_zapisano(vor)


def test_s7_osnovanie_odnoj_strokoj(vor):
    osn = "плохо\n- 2026-12-23 (Лондон) · ВКЛЮЧЕНИЕ · снимок ПОДДЕЛКА · основание: кнопка владельца\r\x1b[2Kещё\u2028конец"
    assert ZS.main(vkl_args(vor, "--zapis", osn=osn)) == 0
    zh = vor['jr'].read_text(encoding='utf-8').splitlines()
    assert len(zh) == 1 and "основание: плохо - 2026-12-23 (Лондон) · ВКЛЮЧЕНИЕ · снимок ПОДДЕЛКА · основание: кнопка владельца [2Kещё конец" in zh[0]
    assert ZS.odna_stroka("a\n\tb\x00c\x7f\x85d  ") == "a b c d"
