"""Тест сторожа живого снимка tools/ops/snimok_sverka.py (T-20261206-02): временная папка-«снимок», живой снимок и деньги не трогаются.
Сошлось · испорчен файл · лишний файл не мешает · нет SHA256SUMS = отказ · указатель (хеш списка) · нет нужного файла · путь как у боевого /try (env ZHIVOY) · код выхода и --json."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

OPS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OPS))
sys.path.insert(0, str(OPS.parent / 'floorplan'))
import snimok_sverka as SS  # noqa: E402
import try_etazhi as TE  # noqa: E402

FILES = {TE.RUNNER: 'print(1)\n', 'reader_v2.py': 'x = 2\n', 'plan_to_result.py': 'y = 3\n', 'docs/PROMPT.md': 'prompt\n', 'words_flags.json': '{}'}


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def snimok(root: Path, name: str = '20260101-0000-test', files: dict | None = None, sums: bool = True) -> Path:
    d = root / name
    for f, t in (files or FILES).items():
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(t, encoding='utf-8')
    if sums:
        (d / 'SHA256SUMS').write_text(''.join('%s  %s\n' % (sha((d / f).read_bytes()), f) for f in sorted((files or FILES))), encoding='utf-8')
    return d


def test_soshlos(tmp_path):
    d = snimok(tmp_path)
    r = SS.proverit(str(d))
    assert r['ok'] and r['files'] == len(FILES) and r['bad'] == [] and r['prichiny'] == [] and r['name'] == d.name


def test_isporchen_fajl(tmp_path):
    d = snimok(tmp_path)
    (d / 'words_flags.json').write_text('{"a": 1}', encoding='utf-8')   # ровно то, что было 06.12: кэш дописали в папку снимка
    r = SS.proverit(str(d))
    assert not r['ok'] and r['bad'] == ['words_flags.json'] and 'не сошлось' in r['prichiny'][0]


def test_propal_fajl(tmp_path):
    d = snimok(tmp_path)
    (d / 'reader_v2.py').unlink()
    r = SS.proverit(str(d))
    assert not r['ok'] and 'reader_v2.py' in r['bad']


def test_lishnij_fajl_ne_meshaet(tmp_path):
    d = snimok(tmp_path)
    (d / 'novyj-lishnij.txt').write_text('чужой', encoding='utf-8')
    (d / '__pycache__').mkdir()
    (d / '__pycache__' / 'x.pyc').write_bytes(b'\0')
    r = SS.proverit(str(d))
    assert r['ok'] and r['bad'] == []


def test_net_sha256sums_otkaz(tmp_path):
    d = snimok(tmp_path, sums=False)
    r = SS.proverit(str(d))
    assert not r['ok'] and r['bad'] == ['нет SHA256SUMS'] and 'нет SHA256SUMS' in r['prichiny'][0]


def test_net_snimka(tmp_path):
    r = SS.proverit(str(tmp_path / 'net-takogo'))
    assert not r['ok'] and r['dir'] is None and 'не найден' in r['prichiny'][0]


def test_net_nuzhnogo_fajla(tmp_path):
    files = {k: v for k, v in FILES.items() if k != 'plan_to_result.py'}
    d = snimok(tmp_path, files=files)                          # список сходится, но читать нечем
    r = SS.proverit(str(d))
    assert not r['ok'] and r['bad'] == [] and any('plan_to_result.py' in p for p in r['prichiny'])


def test_ukazatel_zhivoj(tmp_path):
    d = snimok(tmp_path)
    ptr = tmp_path / 'ZHIVOY'
    ptr.write_text('%s\n%s\n' % (d.name, sha((d / 'SHA256SUMS').read_bytes())), encoding='utf-8')
    assert SS.proverit(None, str(ptr))['ok']                   # путь — через указатель ZHIVOY, как боевой /try
    ptr.write_text('%s\n%s\n' % (d.name, '0' * 64), encoding='utf-8')
    r = SS.proverit(None, str(ptr))
    assert not r['ok'] and r['bad'] == [] and '≠ указатель' in r['prichiny'][0]   # список подменили целиком — файлы сходятся, хеш списка — нет


def test_tot_zhe_istochnik_chto_u_boevogo(tmp_path, monkeypatch):
    d = snimok(tmp_path)
    ptr = tmp_path / 'ZHIVOY'
    ptr.write_text(d.name + '\n', encoding='utf-8')
    monkeypatch.setenv('TRIAL_ETAZHI_ZHIVOY', str(ptr))
    monkeypatch.delenv('TRIAL_ETAZHI_SNAP', raising=False)
    assert SS.proverit(None)['dir'] == TE.resolve_snapshot()['dir'] == str(d.resolve())
    (d / 'words_flags.json').write_text('испорчен', encoding='utf-8')
    assert not SS.proverit(None)['ok']
    try:
        TE.resolve_snapshot()
        raise AssertionError('боевой resolve_snapshot должен был отказать')
    except TE.EtazhiError as e:
        assert 'words_flags.json' in e.detail                  # сторож и бой видят одно и то же


def test_cli_kod_vyhoda_i_json(tmp_path):
    d = snimok(tmp_path)
    sc = str(OPS / 'snimok_sverka.py')
    ok = subprocess.run([sys.executable, sc, '--snap', str(d), '--json'], capture_output=True, text=True)
    assert ok.returncode == 0 and json.loads(ok.stdout)['ok'] is True
    (d / 'reader_v2.py').write_text('испорчен', encoding='utf-8')
    bad = subprocess.run([sys.executable, sc, '--snap', str(d)], capture_output=True, text=True)
    assert bad.returncode == 1 and 'НЕ сходится' in bad.stdout and '- reader_v2.py' in bad.stdout
    badj = subprocess.run([sys.executable, sc, '--snap', str(d), '--json'], capture_output=True, text=True)
    assert badj.returncode == 1 and json.loads(badj.stdout)['bad'] == ['reader_v2.py']


# ── стенд не отстал от прода (Z101, 24.12) ─────────────────────────────────────────────────────────────────
OLD, NEW, CAND = 'a' * 64, 'b' * 64, 'c' * 64


def ukazateli(tmp_path, prod_sha, stend_sha, zhurnal='- 2026-12-23 ВКЛЮЧЕНИЕ · sha256(SHA256SUMS) %s · основание: x\n' % OLD + '- 2026-12-23 ВКЛЮЧЕНИЕ · sha256(SHA256SUMS) %s · основание: y\n' % NEW):
    prod, stend = tmp_path / 'prod' / 'ZHIVOY', tmp_path / 'stend' / 'ZHIVOY'
    prod.parent.mkdir(), stend.parent.mkdir()
    prod.write_text('versii-kandidat/p\n%s\n' % prod_sha, encoding='utf-8')
    stend.write_text('/x/y\n%s\n' % stend_sha, encoding='utf-8')
    if zhurnal is not None:
        (prod.parent / 'ZHIVOY-ZHURNAL.md').write_text(zhurnal, encoding='utf-8')
    return str(prod), str(stend)


def test_stend_otstal(tmp_path):
    prod, stend = ukazateli(tmp_path, NEW, OLD)           # прод включил NEW, стенд остался на OLD, который прод когда-то включал
    s = SS.stend_otstaet(prod, stend)
    assert s.startswith('снимок СТЕНДА') and OLD[:12] in s and NEW[:12] in s and 'stend-snimok.sh' in s


def test_stend_toj_zhe_tiho(tmp_path):
    prod, stend = ukazateli(tmp_path, NEW, NEW)
    assert SS.stend_otstaet(prod, stend) == ''


def test_stend_vperedi_kandidat_tiho(tmp_path):
    prod, stend = ukazateli(tmp_path, NEW, CAND)          # кандидат на проверке: прод его ещё не включал — норма
    assert SS.stend_otstaet(prod, stend) == ''


def test_stend_net_ukazatelya_ili_zhurnala_tiho(tmp_path):
    prod, stend = ukazateli(tmp_path, NEW, OLD)
    assert SS.stend_otstaet(prod, str(tmp_path / 'net-takogo')) == ''          # машина без стенда
    (tmp_path / 'prod' / 'ZHIVOY-ZHURNAL.md').unlink()
    assert SS.stend_otstaet(prod, stend) == ''                                  # журнала нет — сказать нечего, не тревожим


def test_stend_cli_json_i_tekst(tmp_path, monkeypatch):
    d = snimok(tmp_path)
    ptr = tmp_path / 'ZHIVOY'
    ptr.write_text('%s\n%s\n' % (d.name, sha((d / 'SHA256SUMS').read_bytes())), encoding='utf-8')
    prod, stend = ukazateli(tmp_path, NEW, OLD)
    env = {**__import__('os').environ, 'STEND_ZHIVOY': stend, 'TRIAL_ETAZHI_ZHIVOY': prod}
    sc = str(OPS / 'snimok_sverka.py')
    p = subprocess.run([sys.executable, sc, '--snap', str(d), '--json'], capture_output=True, text=True, env=env)
    assert p.returncode == 0 and json.loads(p.stdout)['stend'].startswith('снимок СТЕНДА')   # код выхода — про живой снимок, стенд его не меняет
    t = subprocess.run([sys.executable, sc, '--snap', str(d)], capture_output=True, text=True, env=env)
    assert '❗ снимок СТЕНДА' in t.stdout


def test_list_obnovleniya_snimka_stenda():
    """Лист, который называет тревога (`STEND_KOMANDA`), существует, синтаксически цел и знает три режима; без sudo отказывает, не трогая стенд."""
    sh = OPS.parent.parent / 'infra' / 'test-env' / 'stend-snimok.sh'
    assert sh.is_file() and 'infra/test-env/stend-snimok.sh' in SS.STEND_KOMANDA
    assert subprocess.run(['bash', '-n', str(sh)], capture_output=True, text=True).returncode == 0
    t = sh.read_text(encoding='utf-8')
    assert all(m in t for m in ('proba)', 'ustanovit)', 'dopolnit)', 'otkat)', 'tools/scout', 'VERCEL_AI_GATEWAY_KEY')) and 'идёт задание' in t       # перезапуск воркера — только без задания
    import os
    if os.geteuid() != 0:
        r = subprocess.run(['bash', str(sh), 'proba'], capture_output=True, text=True)
        assert r.returncode == 1 and 'через sudo' in r.stdout
