"""Z113, круг 1 Astra, п. 4 (25.12): расход запросов советника считается той же формулой и по той же таблице цен, что и сторож (azure_storozh.cena_zaprosa),
а не своей копией с длинной ступенью 16/60. Скрипт учёта — tools/azure/storozh/astra_rashod.py; старый astra-rashod.py у AD2 — тонкая обёртка над ним."""
import json
import os
import sys

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STOROZH = os.path.join(KORNI, 'tools', 'azure', 'storozh')
sys.path.insert(0, STOROZH)
import astra_rashod as R  # noqa: E402
import azure_storozh as AZ  # noqa: E402


def test_zapros_ad2_krug1_ne_po_dlinnoj_stupeni():
    """Запрос AD2: вход 1 013 671, из кэша 933 869, выход 5 702 — раньше 2,37 долл. (длинная ступень на весь вход), теперь около 1,4."""
    assert AZ.cena_zaprosa('gpt-6.3-astra', 1_013_671, 933_869, 5_702) == pytest.approx(1.40, abs=0.01)


def test_zapros_s_izvestnoj_zapisyu_kesha_sutki_24_12_dayut_2_75():
    assert AZ.cena_zaprosa('gpt-6.3-astra', 801_832, 575_522, 6_419, kesh_zapis=226_199) == pytest.approx(2.75, abs=0.02)


def test_bez_zapisi_vsyo_ne_prochitannoe_iz_kesha_schitaetsya_zapisyu_a_ne_novym_vvodom():
    verh = AZ.cena_zaprosa('gpt-6.3-astra', 100_000, 0, 0)
    assert verh == pytest.approx(1.0, abs=1e-9)                                        # 100 тыс. × 10 долл. / 1 млн; новый ввод по 8 дал бы 0,8
    assert AZ.cena_zaprosa('gpt-6.3-astra', 100_000, 0, 0, kesh_zapis=0) == pytest.approx(0.8, abs=1e-9)


def test_dlinnoj_stupeni_net_million_tokenov_dorozhe_ne_skachkom():
    a = AZ.cena_zaprosa('gpt-6.3-astra', 100_000, 0, 1_000)
    b = AZ.cena_zaprosa('gpt-6.3-astra', 1_000_000, 0, 10_000)
    assert b == pytest.approx(a * 10, rel=1e-9)                                         # ровно в 10 раз, без скачка цены после 200 тыс.


def test_neizvestnaya_model_po_samoj_dorogoj_cene_a_luna_po_svoej():
    assert AZ.cena_zaprosa('gpt-neznakomaya', 1_000_000, 0, 0, kesh_zapis=0) == pytest.approx(8.0)
    assert AZ.cena_zaprosa('gpt-6-luna', 1_000_000, 0, 0, kesh_zapis=0) == pytest.approx(0.1)


def test_storozh_i_uchet_zaprosov_schitayut_odnim_kodom():
    """Сторож (метрики) и учёт запросов — одна функция формулы: тот же набор токенов дает одну и ту же сумму."""
    c = AZ.CENY_GPT_1M['gpt-6.3-astra']
    assert AZ.dollary_tokenov(c, 801_832, 6_419, 575_522, 226_199) == AZ.cena_zaprosa('gpt-6.3-astra', 801_832, 575_522, 6_419, 226_199)
    kod_storozha = open(os.path.join(STOROZH, 'azure_storozh.py'), encoding='utf-8').read()
    import re
    assert len(re.findall(r'\* c\[2\]', kod_storozha)) == 1                                  # формула в одном месте: умножение на цену записи кэша — один раз на весь модуль


def test_astra_rashod_ne_derzhit_svoih_cen():
    istochnik = open(os.path.join(STOROZH, 'astra_rashod.py'), encoding='utf-8').read()
    kod = '\n'.join(x for x in istochnik.split('\n') if not x.lstrip().startswith('#'))
    assert 'cena_zaprosa' in kod and '200000' not in kod and '(16, 0.8, 60)' not in kod and 'dlin =' not in kod


def test_posle_pishet_strochku_v_zhurnal_po_obshchej_formule(tmp_path, monkeypatch, capsys):
    zh = tmp_path / 'rashod.tsv'
    papka = tmp_path / 'otvet'
    papka.mkdir()
    (papka / 'otvet.md').write_text('ok')
    (papka / 'sobytiya.jsonl').write_text('\n'.join([json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 500_000, 'cached_input_tokens': 466_934, 'output_tokens': 2_851}}),
                                                     'мусор',
                                                     json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 513_671, 'cached_input_tokens': 466_935, 'output_tokens': 2_851}})]))
    monkeypatch.setattr(R, 'ZHURNAL', str(zh))
    assert R.posle(str(papka), 'vopros.md') == 0
    c = zh.read_text(encoding='utf-8').rstrip('\n').split('\t')
    assert c[1:6] == ['gpt', 'gpt-6.3-astra', '1013671', '933869', '5702'] and float(c[6]) == pytest.approx(1.40, abs=0.01)
    assert 'около 1.4' in capsys.readouterr().out


def test_pered_stop_po_sutochnomu_potolku(tmp_path, monkeypatch, capsys):
    zh = tmp_path / 'rashod.tsv'
    den = R.seichas().strftime('%Y-%m-%d')
    zh.write_text(f'{den} 10:00\tgpt\tgpt-6.3-astra\t1\t0\t1\t29.5000\tv\to\n')
    monkeypatch.setattr(R, 'ZHURNAL', str(zh))
    assert R.pered() == 1 and 'СТОП' in capsys.readouterr().out


import pytest as _pytest_porogi  # noqa: E402


@_pytest_porogi.fixture(autouse=True)
def _porogov_net(monkeypatch):
    """Z113-n9: потолки GPT берутся из /etc/remlab-guard.d/porogi.json; тест не должен зависеть от живого файла машины — порогов нет → прежние 30 и 1000."""
    monkeypatch.setenv('GUARD_POROGI', '/nonexistent/porogi.json')
