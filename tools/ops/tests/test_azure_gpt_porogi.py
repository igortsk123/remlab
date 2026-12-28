"""Z113-n9 (28.12, владелец TG 7393 «подними до 50»): потолки GPT в сутки и в месяц — из файла порогов сторожа (/etc/remlab-guard.d/porogi.json: gpt_sutki, potolki.gpt),
а не числом в коде. Один источник: тем же файлом, той же функцией чтения (`remlab_guard.chitat`), что у сторожа. Нет файла / кривой JSON / нет поля / не число — прежние 30 и 1000 с пометкой."""
import json
import os
import sys

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STOROZH = os.path.join(KORNI, 'tools', 'azure', 'storozh')
sys.path.insert(0, STOROZH)
import astra_rashod as R  # noqa: E402
import gpt_vorota as V  # noqa: E402
import remlab_guard as RG  # noqa: E402


@pytest.fixture
def zhurnal(tmp_path, monkeypatch):
    """Журнал расхода: сегодня 29,15 долл. (у потолка 30 — не проходит, у 50 — проходит)."""
    zh = tmp_path / 'rashod.tsv'
    den = R.seichas().strftime('%Y-%m-%d')
    zh.write_text(f'{den} 10:00\tgpt\tgpt-6.3-astra\t1\t0\t1\t29.1500\tv\to\n')
    monkeypatch.setattr(R, 'ZHURNAL', str(zh))
    return zh


def porogi(tmp_path, monkeypatch, soderzhimoe):
    f = tmp_path / 'porogi.json'
    f.write_text(soderzhimoe if isinstance(soderzhimoe, str) else json.dumps(soderzhimoe), encoding='utf-8')
    monkeypatch.setenv('GUARD_POROGI', str(f))
    return f


def test_porogi_50_pered_propuskaet_pri_rashode_29_15(zhurnal, tmp_path, monkeypatch, capsys):
    porogi(tmp_path, monkeypatch, {'gpt_sutki': 50, 'potolki': {'gpt': 1000}})
    assert R.pered() == 0
    out = capsys.readouterr().out
    assert 'из 50 долл.' in out and 'ПОМЕТКА' not in out


def test_porogi_50_gpt_vorota_tozhe_50(tmp_path, monkeypatch):
    porogi(tmp_path, monkeypatch, {'gpt_sutki': 50, 'potolki': {'gpt': 1000}})
    assert V.predely() == (50.0, 1000.0, [])
    assert V._tip_otkaza(1.0, 29.15, 29.15, {}, 0.0) == []                       # 30,15 за сутки — при потолке 50 в пределе


def test_bez_fajla_porogov_30_i_pometka(zhurnal, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('GUARD_POROGI', str(tmp_path / 'net-takogo.json'))
    assert R.pered() == 1
    out = capsys.readouterr().out
    assert 'ПОМЕТКА' in out and 'по умолчанию' in out and 'СТОП' in out and 'из 30 долл.' in out
    assert V.predely()[:2] == (30.0, 1000.0)


@pytest.mark.parametrize('soderzhimoe', ['{не json', '', '[]', '"50"', 'null', '{"gpt_sutki": 50'])
def test_krivoj_json_30_i_pometka(zhurnal, tmp_path, monkeypatch, capsys, soderzhimoe):
    porogi(tmp_path, monkeypatch, soderzhimoe)
    assert R.pered() == 1
    out = capsys.readouterr().out
    assert 'ПОМЕТКА' in out and 'из 30 долл.' in out
    s, m, pom = V.predely()
    assert (s, m) == (30.0, 1000.0) and pom


@pytest.mark.parametrize('pole', ['50', True, None, -5, 0, float('nan')])
def test_gpt_sutki_ne_chislo_30_i_pometka(tmp_path, monkeypatch, pole):
    f = tmp_path / 'porogi.json'
    f.write_text(json.dumps({'gpt_sutki': pole, 'potolki': {'gpt': 1000}}), encoding='utf-8')   # NaN json.dumps пишет как NaN — json.load его читает
    monkeypatch.setenv('GUARD_POROGI', str(f))
    s, m, pom = V.predely()
    assert (s, m) == (30.0, 1000.0) and any('gpt_sutki' in p for p in pom)


def test_net_polya_potolki_gpt_mesyac_1000_s_pometkoj(tmp_path, monkeypatch):
    porogi(tmp_path, monkeypatch, {'gpt_sutki': 50})
    s, m, pom = V.predely()
    assert (s, m) == (50.0, 1000.0) and len(pom) == 1 and 'potolki.gpt' in pom[0]


def test_mesyac_iz_potolki_gpt(zhurnal, tmp_path, monkeypatch, capsys):
    porogi(tmp_path, monkeypatch, {'gpt_sutki': 50, 'potolki': {'gpt': 29.5}})   # месяц 29,15 + запас 1 > 29,5
    assert V.predely()[:2] == (50.0, 29.5)
    assert R.pered() == 1 and 'месячного потолка 30' in capsys.readouterr().out


def test_posle_pechataet_potolok_iz_porogov(tmp_path, monkeypatch, capsys):
    porogi(tmp_path, monkeypatch, {'gpt_sutki': 50, 'potolki': {'gpt': 1000}})
    zh = tmp_path / 'rashod.tsv'
    papka = tmp_path / 'res'
    papka.mkdir()
    (papka / 'otvet.md').write_text('x')
    (papka / 'sobytiya.jsonl').write_text(json.dumps({'type': 'turn.completed', 'usage': {'input_tokens': 10, 'cached_input_tokens': 0, 'output_tokens': 1}}) + '\n')
    monkeypatch.setattr(R, 'ZHURNAL', str(zh))
    R.posle(str(papka), 'вопрос')
    assert 'из 50' in capsys.readouterr().out


def test_odin_istochnik_net_chisla_v_kode():
    """Ни в astra_rashod, ни в gpt_vorota нет своих SUTKI/MESYAC; чтение — функцией сторожа."""
    assert not hasattr(R, 'SUTKI') and not hasattr(R, 'MESYAC')
    assert not hasattr(V, 'SUTKI') and not hasattr(V, 'MESYAC')
    assert V.chitat_porogi is RG.chitat
    assert V.POROGI == '/etc/remlab-guard.d/porogi.json'                          # тот же файл, что у сторожа/сводки (директор правит его)
