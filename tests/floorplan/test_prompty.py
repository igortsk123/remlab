"""Быстрый тест промптов /try (T-20261208-12): единственный pytest, который prepush гоняет на коммите из одних промптов.
Конкретный текст не зашит: проверяется порядок — файл есть, не пуст, sha256 = AKTIVNYE.json, сайт берёт именно активный. Моделей не зовём."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
FP = REPO / 'tools' / 'floorplan'
sys.path.insert(0, str(FP))
sys.path.insert(0, str(REPO / 'tools' / 'ops'))

import prompty_aktivnye as PA  # noqa: E402
import reader_labels6_try as L6  # noqa: E402


def sha(b):
    return hashlib.sha256(b).hexdigest()


@pytest.mark.parametrize('kto', PA.KTO)
def test_aktivnyj_fajl_est_i_sha_shoditsya(kto):
    a = PA.aktivnye()[kto]
    b = PA.put(kto, a['versiya']).read_bytes()
    assert b.strip() and sha(b) == a['sha256'] and PA.bajty(kto) == b
    assert PA.chego_net(kto, b) == []


@pytest.mark.parametrize('kto', PA.KTO)
def test_prezhnie_versii_dlya_otkata_ne_pusty(kto):
    v = PA.versii(kto)
    assert PA.aktivnye()[kto]['versiya'] in v and all(PA.put(kto, x).read_bytes().strip() for x in v)
    assert sorted(p.name for p in (PA.KATALOG / kto).iterdir()) == sorted('%s.md' % x for x in v)   # посторонних файлов в каталоге нет


def test_gemini_na_sajte_uhodit_aktivnyj(tmp_path):
    """try_etazhi запускает reader_labels6_try из своей папки; в вызов уходит активный текст байт в байт."""
    import try_etazhi as T
    assert (T.HERE / T.LABELS6) == FP / 'reader_labels6_try.py'
    a = PA.aktivnye()['gemini']
    assert L6.VERSIYA == 'labels9-%s-try' % a['versiya'] and sha(L6.PROMPT.encode('utf-8')) == a['sha256']
    assert {'labels9-%s-try' % v for v in PA.versii('gemini')} <= set(L6.ZADANIYA)
    (tmp_path / 'plans' / 's1').mkdir(parents=True)
    Image.new('RGB', (200, 150), 'white').save(tmp_path / 'plans' / 's1' / 'plan.png')
    ushlo = {}

    def chat(model, msg, **kw):
        ushlo['text'] = msg[0]['content'][0]['text']
        return {'choices': [{'message': {'content': '{"plan": "yes", "rooms": []}'}, 'finish_reason': 'stop'}], 'usage': {}}
    rec = L6.read_one('s1', str(tmp_path / 'plans'), str(tmp_path / 'out'), chat=chat)
    assert rec['versiya'] == L6.VERSIYA and sha(ushlo['text'].encode('utf-8')) == a['sha256']


def test_opus_v_snimok_idet_aktivnyj():
    """Сборщик снимка кладёт в docs/PROMPT.md файл, названный AKTIVNYE.json того же коммита."""
    import make_snapshot_sha as B
    assert ('tools/floorplan/prompty/opus/%s.md' % PA.aktivnye()['opus']['versiya'], 'planwalk-src/repo/docs/PROMPT.md') in B.REPO_MAP
    import subprocess
    if subprocess.run(['git', '-C', str(REPO), 'cat-file', '-e', 'HEAD:' + B.AKTIVNYE_V_REPO], capture_output=True).returncode != 0:
        pytest.skip('в HEAD ещё нет каталога промптов')
    akt = json.loads(subprocess.run(['git', '-C', str(REPO), 'show', 'HEAD:' + B.AKTIVNYE_V_REPO], capture_output=True, check=True).stdout)
    assert B.prompt_opus_v_repo(str(REPO), 'HEAD') == 'tools/floorplan/prompty/opus/%s.md' % akt['opus']['versiya']


def test_minus_tekst_pomenyali_na_meste(tmp_path):
    kat = tmp_path / 'prompty'
    shutil.copytree(PA.KATALOG, kat)
    a = PA.aktivnye(kat)
    PA.put('opus', a['opus']['versiya'], kat).write_bytes(b'drugoj tekst')
    with pytest.raises(ValueError, match='sha256'):
        PA.bajty('opus', katalog=kat)
    PA.put('gemini', a['gemini']['versiya'], kat).write_bytes(b'  \n')
    with pytest.raises(ValueError, match='пуст'):
        PA.bajty('gemini', katalog=kat)
    assert PA.chego_net('opus', b'drugoj tekst') == list(PA.OBYAZATELNO['opus'])
