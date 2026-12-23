"""Z101 · приёмка r8 «дым agent_env и подпись против кандидата»: настоящий dym_vnutri отдаёт агенту заглушки через env; кандидат воспроизводим
(тот же SHA наложения и та же папка при тех же входах); СТОП «нужна подпись» — до сборки; путь --sobrat → подпись → --zapis --podpis пишет ТОТ ЖЕ кандидат.
Без сети, снимков и моделей: сборка снимка, дым и zhivoy_set подменены, git — настоящий во временной папке."""
import hashlib
import inspect
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

OPS = Path(__file__).resolve().parents[1]
REPO = OPS.parents[1]
sys.path.insert(0, str(OPS))
import prompt_swap as S  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='нет git')
NOVYJ = S.KATALOG_REPO + '/opus/v99.md'
AKT = S.KATALOG_REPO + '/AKTIVNYE.json'


@pytest.fixture(autouse=True)
def _git_env(monkeypatch):
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(k)
    for k, v in dict(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@e.invalid',
                     GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@e.invalid').items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv('REMLAB_PRIVATE_DIR', raising=False)


def g(repo, *a):
    return subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


def sha(b):
    return hashlib.sha256(b).hexdigest()


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / 'repo'
    (r / S.KATALOG_REPO / 'opus').mkdir(parents=True)
    (r / AKT).write_text('{"staryj": 1}\n', encoding='utf-8')
    g(r, 'init', '-q', '-b', 'main')
    g(r, 'add', '-A')
    g(r, 'commit', '-qm', 'baza')
    return r


# ── п.2: воспроизводимый кандидат ────────────────────────────────────────────────────────────────────────────────────────
def test_nalozhenie_vosproizvodimo(repo, tmp_path, monkeypatch):
    baza = g(repo, 'rev-parse', 'HEAD')
    f = {NOVYJ: b'novyj\n', AKT: b'{"novyj": 1}\n'}
    ov1 = S.kommit_poverh(str(repo), baza, f, str(tmp_path / 'i1'), 'm')
    time.sleep(1.1)                                                       # другая секунда — commit-tree с текущим временем дал бы другой SHA
    monkeypatch.setenv('GIT_COMMITTER_NAME', 'drugoj')                    # другая машина/учётка — тот же SHA
    ov2 = S.kommit_poverh(str(repo), baza, f, str(tmp_path / 'i2'), 'm')
    assert ov1 == ov2
    assert g(repo, 'show', '-s', '--format=%ct %at', ov1) == ' '.join([g(repo, 'show', '-s', '--format=%ct', baza)] * 2)
    assert S.kommit_poverh(str(repo), baza, {**f, NOVYJ: b'inoj\n'}, str(tmp_path / 'i3'), 'm') != ov1   # другие входы — другой SHA


def test_imya_kandidata_bez_vremeni():
    assert S.imya_kandidata('opus', 'v9', 'ab' * 20) == 'prompt-opus-v9-' + ('ab' * 6)
    assert 'strftime' not in inspect.getsource(S.imya_kandidata)


# ── мир для zamena: живой снимок, указатель, воронка; сборка, дым и zhivoy_set подменены ───────────────────────────────
@pytest.fixture()
def mir(repo, tmp_path, monkeypatch):
    zhivoj = tmp_path / 'voronka' / 'versii' / 'zhivoj'
    (zhivoj / S.KATALOG_REPO).mkdir(parents=True)
    (zhivoj / AKT).write_text('{"staryj": 1}\n', encoding='utf-8')
    osn = g(repo, 'rev-parse', 'HEAD')
    (zhivoj / 'FLOORPLAN-SHA.txt').write_text('SHA %s\n' % osn, encoding='utf-8')
    pointer = tmp_path / 'voronka' / 'ZHIVOY'
    pointer.write_text('versii/zhivoj\n%s\n' % ('b' * 64), encoding='utf-8')
    monkeypatch.setattr(S.Z, 'verify', lambda p, files=True: (str(zhivoj), 'b' * 64))
    monkeypatch.setattr(S.ZS, 'zamok_vklyuchen', lambda z, p: True)    # замок включён
    P = {'staraya': 'v1', 'versiya': 'v99', 'sha256': sha(b'novyj\n'), 'zamechaniya': [], 'drugoj': {},
         'fajly': {NOVYJ: b'novyj\n', AKT: b'{"novyj": 1}\n'}, 'aktivnye': {}}
    monkeypatch.setattr(S, 'plan_zameny', lambda *a, **k: P)
    monkeypatch.setattr(S.ZS, 'sravnit', lambda a, b: {'изменены': [AKT], 'новые': [NOVYJ], 'пропали': []})
    monkeypatch.setattr(S, 'dym', lambda *a, **k: {'opus_sha256': '0' * 64, 'gemini_sha256': '1' * 64, 'gemini_versiya': 'g'})
    vyzovy = []

    def zapusk(cmd, chto):
        vyzovy.append(cmd)
        if cmd[2].endswith('make_snapshot_sha.py'):
            dest = Path(cmd[4])
            dest.mkdir()
            (dest / 'FLOORPLAN-SHA.txt').write_text('SHA %s\n' % cmd[3], encoding='utf-8')
            (dest / 'fajl.txt').write_text('путь %s\n' % dest, encoding='utf-8')   # как KAK-ZAPUSKAT: путь папки входит в sha_snimka
            imena = ['FLOORPLAN-SHA.txt', 'fajl.txt']
            if '--private-sha' in cmd:                                    # как make_snapshot_sha: строка закрытого репо в MANIFEST (входит в SHA256SUMS)
                (dest / 'MANIFEST.md').write_text('- закрытый репо: %s, SHA **%s** (промпты)\n' % (arg(cmd, '--private-repo'), arg(cmd, '--private-sha')),
                                                  encoding='utf-8')
                imena.append('MANIFEST.md')
            (dest / 'SHA256SUMS').write_text(''.join('%s  %s\n' % (sha((dest / n).read_bytes()), n) for n in imena), encoding='utf-8')
        return 'zhivoy_set: ок\n'
    monkeypatch.setattr(S, 'zapusk', zapusk)
    (tmp_path / 'zadanie').mkdir()

    def A(**kw):
        d = dict(repo=str(repo), opus=str(tmp_path / 'PROMPT-opus-v99.md'), gemini=None, versiya=None, zapis=False, osnovanie='TG 1', podpis=None,
                 push=False, zadanie=str(tmp_path / 'zadanie'), voronka=str(tmp_path / 'voronka'), pointer=str(pointer), journal=None,
                 rabota=str(tmp_path / 'rabota'), py=sys.executable, base_2234=None, base_2105=None, list=None, bez_pravok=False,
                 zamok=str(tmp_path / 'zamok'), private_repo=None, sobrat=False)
        d.update(kw)
        return SimpleNamespace(**d)
    return SimpleNamespace(A=A, vyzovy=vyzovy, repo=repo, voronka=tmp_path / 'voronka', rabota=tmp_path / 'rabota', zhivoj=zhivoj, osn=osn)


def sborki(m):
    return [c for c in m.vyzovy if c[2].endswith('make_snapshot_sha.py')]


def vkl_zapis(m):
    return [c for c in m.vyzovy if c[2].endswith('zhivoy_set.py') and '--zapis' in c]


def arg(cmd, k):
    return cmd[cmd.index(k) + 1]


def test_stop_nuzhna_podpis_do_sborki(mir):
    """п.3: замок вкл + --zapis без --podpis → СТОП сразу: ни рабочей папки, ни папки кандидата, ни refs/snimki, ни сборки."""
    with pytest.raises(S.Stop, match='--sobrat'):
        S.zamena(mir.A(zapis=True))
    assert mir.vyzovy == [] and not mir.rabota.exists() and not (mir.voronka / 'versii-kandidat').exists()
    assert g(mir.repo, 'for-each-ref', 'refs/snimki') == ''


def test_sobrat_podpis_do_progona_zapis_toj_zhe_papki(mir, capsys):
    """Сценарий приёмки: замок вкл → --sobrat (печать sha) → подпись владельца на эти sha ДО прогона записи → --zapis --podpis пишет ТОТ ЖЕ кандидат."""
    assert S.zamena(mir.A(sobrat=True)) == 0
    out = capsys.readouterr().out
    stroka = next(x for x in out.splitlines() if 'ДЛЯ ПОДПИСИ' in x)
    sha_snimka = stroka.split('sha_snimka ')[1].split(' ')[0]
    sha_vorkera = stroka.split('sha_vorkera ')[1].split(' ')[0]
    assert len(sborki(mir)) == 1 and vkl_zapis(mir) == [] and g(mir.repo, 'log', '--format=%s', '-1') == 'baza'   # ничего не записано
    podpis = mir.voronka / 'reshenie.json'                                # «подпись» берётся ДО второго прогона; сверку подписи делает zhivoy_set
    time.sleep(1.1)                                                       # другой запуск — другая секунда
    assert S.zamena(mir.A(zapis=True, podpis=str(podpis))) == 0
    assert len(sborki(mir)) == 1, 'второй шаг пересобрал кандидат'
    cmd = vkl_zapis(mir)[0]
    assert arg(cmd, '--sha') == sha_snimka and arg(cmd, '--repo') == sha_vorkera and arg(cmd, '--podpis') == str(podpis)
    assert os.path.join(str(mir.voronka), arg(cmd, '--snap')) == stroka.split('папка ')[1].strip()
    assert g(mir.repo, 'show', 'HEAD:' + NOVYJ) == 'novyj'                # промпт закоммичен


def test_zakrytyj_repo_sha_vorkera_osnovnoj_40(mir, tmp_path, capsys):
    """Закрытый репо: sha_vorkera для подписи и --repo zhivoy_set = 40 hex SHA основного репо кандидата (не «osn+overlay»); наложение — в MANIFEST кандидата."""
    priv = tmp_path / 'priv'
    (priv / S.KATALOG_REPO).mkdir(parents=True)
    (priv / AKT).write_text('{"staryj": 1}\n', encoding='utf-8')
    g(priv, 'init', '-q', '-b', 'main')
    g(priv, 'add', '-A')
    g(priv, 'commit', '-qm', 'priv')
    psha = g(priv, 'rev-parse', 'HEAD')
    (mir.zhivoj / 'MANIFEST.md').write_text('- закрытый репо: %s, SHA **%s** (x)\n' % (priv, psha), encoding='utf-8')
    assert S.zamena(mir.A(sobrat=True, private_repo=str(priv))) == 0
    stroka = next(x for x in capsys.readouterr().out.splitlines() if 'ДЛЯ ПОДПИСИ' in x)
    sha_vorkera = stroka.split('sha_vorkera ')[1].split(' ')[0]
    assert sha_vorkera == mir.osn and S.ZS.re.fullmatch(r'[0-9a-f]{40}', sha_vorkera)
    dest = Path(sborki(mir)[0][4])
    overlay = arg(sborki(mir)[0], '--private-sha')
    assert S.ZS.sha_zakrytogo(str(dest)) == overlay and g(priv, 'rev-parse', overlay + '^') == psha   # наложение — поверх закрытого SHA живого
    assert S.zamena(mir.A(zapis=True, podpis='reshenie.json', private_repo=str(priv))) == 0
    cmd = vkl_zapis(mir)[0]
    assert arg(cmd, '--repo') == sha_vorkera and len(sborki(mir)) == 1
    assert g(priv, 'show', 'HEAD:' + NOVYJ) == 'novyj' and g(mir.repo, 'log', '--format=%s', '-1') == 'baza'   # пишется в закрытом, основной не тронут


def test_kandidat_iz_drugogo_nalozheniya_stop(mir, tmp_path):
    """Папка кандидата цела по SHA256SUMS, но собрана из другого наложения закрытого репо → СТОП, не пишем."""
    priv = tmp_path / 'priv'
    (priv / S.KATALOG_REPO).mkdir(parents=True)
    (priv / AKT).write_text('{"staryj": 1}\n', encoding='utf-8')
    g(priv, 'init', '-q', '-b', 'main')
    g(priv, 'add', '-A')
    g(priv, 'commit', '-qm', 'priv')
    (mir.zhivoj / 'MANIFEST.md').write_text('- закрытый репо: %s, SHA **%s** (x)\n' % (priv, g(priv, 'rev-parse', 'HEAD')), encoding='utf-8')
    S.zamena(mir.A(sobrat=True, private_repo=str(priv)))
    dest = Path(sborki(mir)[0][4])
    (dest / 'MANIFEST.md').write_text('- закрытый репо: %s, SHA **%s** (подмена)\n' % (priv, 'c' * 40), encoding='utf-8')
    imena = ['FLOORPLAN-SHA.txt', 'fajl.txt', 'MANIFEST.md']
    (dest / 'SHA256SUMS').write_text(''.join('%s  %s\n' % (sha((dest / n).read_bytes()), n) for n in imena), encoding='utf-8')
    with pytest.raises(S.Stop, match='собрана не из'):
        S.zamena(mir.A(zapis=True, podpis='x', private_repo=str(priv)))
    assert vkl_zapis(mir) == []


def test_sobrat_dvazhdy_ta_zhe_papka(mir, capsys):
    S.zamena(mir.A(sobrat=True))
    S.zamena(mir.A(sobrat=True))
    stroki = [x for x in capsys.readouterr().out.splitlines() if 'ДЛЯ ПОДПИСИ' in x]
    assert len(stroki) == 2 and stroki[0] == stroki[1] and len(sborki(mir)) == 1


def test_isporchennyj_kandidat_stop(mir):
    S.zamena(mir.A(sobrat=True))
    dest = Path(sborki(mir)[0][4])
    (dest / 'fajl.txt').write_text('podmena\n', encoding='utf-8')
    with pytest.raises(S.Stop, match='не сходится'):
        S.zamena(mir.A(zapis=True, podpis='x'))
    assert vkl_zapis(mir) == []


def test_sobrat_i_zapis_vmeste_nelzya(mir):
    with pytest.raises(S.Stop, match='два шага'):
        S.zamena(mir.A(sobrat=True, zapis=True, podpis='x'))
    assert mir.vyzovy == []


# ── п.1: настоящий dym_vnutri ────────────────────────────────────────────────────────────────────────────────────────────
def test_dym_vnutri_daet_agentu_zaglushki(tmp_path, monkeypatch, capsys):
    """Настоящие dym_vnutri и try_etazhi.Ctx (поля agent_env у него нет): чтение и раннер подменены, env агента — тем же `_env`, что в agent_step."""
    for k in ('OPUS_AGENT_CLAUDE', 'OPUS_AGENT_LIMIT_CMD', 'TRIAL_POVTOR_ZAPISI'):
        monkeypatch.delenv(k, raising=False)                              # dym_vnutri пишет в os.environ — после теста вернётся как было
    monkeypatch.setattr(sys, 'path', list(sys.path))
    sys.path.insert(0, str(REPO / 'tools/floorplan'))
    import prompty_aktivnye as PA
    import reader_labels6_try as L6
    import try_etazhi as TE
    monkeypatch.setattr(PA, 'KATALOG', PA.KATALOG)
    snap = tmp_path / 'snap'
    (snap / S.PROMPT_V_SNIMKE).parent.mkdir(parents=True)
    (snap / S.PROMPT_V_SNIMKE).write_bytes(b'opus {W}x{H}\n')
    src = tmp_path / 'job1' / 'a1-x'
    src.mkdir(parents=True)
    (src / 'sheet.png').write_bytes(b'png')
    (src / 'listing.txt').write_text('объявление', encoding='utf-8')
    monkeypatch.setattr(TE, 'resolve_snapshot', lambda spec: {'dir': str(snap), 'name': 'snap', 'sums_sha': '', 'files': 0, 'date': None})
    monkeypatch.setattr(L6, 'read_one', lambda sid, plans, out, chat=None: chat('m', [{'content': [{'text': 'GEMINI-TEXT'}]}]))
    istok = inspect.getsource(TE.agent_step)                              # настоящий agent_step зовёт раннер с env=_env(ctx, …)
    env = {}
    monkeypatch.setattr(TE, 'agent_step', lambda ctx: env.update(TE._env(ctx, VORONKA_DIR=str(ctx.vdir), **TE.PZ.env_agenta())))
    monkeypatch.setattr(TE, 'zadanie_reader', lambda ctx: None)
    rabota = tmp_path / 'rabota'
    rabota.mkdir()
    S.dym_vnutri(str(REPO), str(snap), str(src), str(rabota))
    assert env['OPUS_AGENT_CLAUDE'] == str(rabota / 'claude-zaglushka.py') and env['OPUS_AGENT_LIMIT_CMD'] == str(rabota / 'limit-zaglushka.sh')
    assert (rabota / 'claude-zaglushka.py').read_text(encoding='utf-8') == S.ZAGLUSHKA and os.access(rabota / 'claude-zaglushka.py', os.X_OK)
    dym = next(x for x in capsys.readouterr().out.splitlines() if x.startswith('DYM '))
    assert sha(b'GEMINI-TEXT') in dym and '"opus_sha256": null' in dym
    assert 'env=_env(ctx,' in istok
