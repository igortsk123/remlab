"""Сроки слоёв /try и допустимые значения TRIAL_* — `tools/floorplan/sroki.json` + `tools/ops/sroki.py` (T-20261130-r2-uchet-pravil-try; совет 122 § 4.3, § 4.4).
Порядок «агент < этажи ≤ срок воркера»: копия сроков = числам в коде; порядок слоёв верен; каждое TRIAL_*, которое читает код /try, описано.
−контроль: срок агента выше срока задания, копия разошлась с кодом, новая переменная в коде, мусорное значение окружения — красный.
$0, без сети. Запуск: `python -m pytest tools/ops/tests/test_sroki.py -q -p no:cacheprovider`."""
from __future__ import annotations

import copy
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sroki as SR  # noqa: E402

ROOT = Path(SR.ROOT)
CFG = SR.load()


def test_kopiya_srokov_ravna_kodu():
    assert SR.kod_sverka(CFG) == []


def test_poryadok_agent_menshe_etazhej_na_fajle():
    assert SR.poryadok(CFG) == []
    d = SR.deistvuyushchie(CFG, {})
    assert d['agent'] < d['etazhi'] and d['uluchshatel'] + d['agent'] < d['etazhi'] and d['sverka'] <= d['etazhi']


def test_kazhdaya_trial_peremennaya_koda_opisana():
    assert SR.env_spisok_sverka(CFG) == []


def test_srok_vorkera_dlya_etazhej_i_vnutri_try_etazhi_odna_peremennaya():
    """«этажи ≤ срок воркера»: воркер на пути Этажей обрывает дочерний процесс по TRIAL_ETAZHI_TIMEOUT_S, try_etazhi берёт тот же срок — одна переменная, одно число."""
    src = (ROOT / 'tools/floorplan/try_etazhi.py').read_text(encoding='utf-8')
    wsrc = (ROOT / 'tools/floorplan/worker.py').read_text(encoding='utf-8')
    assert "TRIAL_ETAZHI_TIMEOUT_S" in src and "TRIAL_ETAZHI_TIMEOUT_S" in wsrc
    assert CFG['sroki']['etazhi']['env'] == 'TRIAL_ETAZHI_TIMEOUT_S'


# ── −контроль ──

def test_minus_srok_agenta_vyshe_etazhej_krasnyj():
    c = copy.deepcopy(CFG)
    c['sroki']['agent']['s'] = 3000
    assert any('agent' in e for e in SR.poryadok(c))


def test_minus_env_podnyala_srok_agenta_krasnyj():
    errs, _ = SR.env_proverka(CFG, {'TRIAL_AGENT_SROK_S': '2500'})
    assert any('порядок сроков' in e for e in errs), errs


def test_minus_kopiya_razoshlas_s_kodom_krasnyj():
    c = copy.deepcopy(CFG)
    c['sroki']['uluchshatel']['s'] = 999
    assert any('uluchshatel' in e for e in SR.kod_sverka(c))


def test_minus_novaya_peremennaya_v_kode_krasnyj(tmp_path):
    for rel in ('tools/floorplan/try_etazhi.py', 'tools/floorplan/worker.py'):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    p = tmp_path / 'tools/floorplan/try_etazhi.py'
    p.write_text(p.read_text(encoding='utf-8') + "\nNOVOE = os.environ.get('TRIAL_NOVAYA_PEREMENNAYA', '')\n", encoding='utf-8')
    errs = SR.env_spisok_sverka(CFG, str(tmp_path))
    assert any('TRIAL_NOVAYA_PEREMENNAYA' in e for e in errs), errs


def test_znacheniya_env_plyus_i_minus():
    ok = {'TRIAL_AGENT_EFFORT': 'xhigh', 'TRIAL_ETAZHI_FIVE_PAUSE': '100', 'TRIAL_TOUR_WARM': '1', 'TRIAL_ULUCHSH': 'off', 'TRIAL_READER': 'etazhi',
          'TRIAL_AGENT_SROK_S': '600', 'TRIAL_API_URL': 'https://remont-lab.online', 'TRIAL_WORKER_TOKEN': 'x'}
    assert SR.env_proverka(CFG, ok)[0] == []
    for k, v in (('TRIAL_AGENT_EFFORT', 'maks'), ('TRIAL_ETAZHI_FIVE_PAUSE', '0'), ('TRIAL_ETAZHI_FIVE_PAUSE', '70.5'), ('TRIAL_TOUR_WARM', 'yes'),
                 ('TRIAL_ULUCHSH', 'onn'), ('TRIAL_READER', 'agent'), ('TRIAL_AGENT_SROK_S', 'abc'), ('TRIAL_API_URL', 'http://x')):
        errs, _ = SR.env_proverka(CFG, dict(ok, **{k: v}))
        assert any(e.startswith(k + '=') for e in errs), (k, v, errs)


def test_sekret_ne_pechataetsya_neznakomoe_tolko_zametka():
    c = copy.deepcopy(CFG)
    c['env']['TRIAL_WORKER_TOKEN'] = {'tip': 'sekret', 'chto': 'т'}
    c['env']['TRIAL_SEKRET_CHISLO'] = {'tip': 'chislo', 'min': 1}
    errs, notes = SR.env_proverka(c, {'TRIAL_SEKRET_CHISLO': 'x', 'TRIAL_WORKER_TOKEN': 'zzz-sekret', 'TRIAL_CHUZHAYA': '1'})
    assert not any('zzz-sekret' in e for e in errs)
    assert any('TRIAL_CHUZHAYA' in n for n in notes) and not any('TRIAL_CHUZHAYA' in e for e in errs)


def test_pustoe_znachenie_eto_umolchanie_koda():
    assert SR.env_proverka(CFG, {'TRIAL_AGENT_EFFORT': '', 'TRIAL_AGENT_SROK_S': ''})[0] == []
