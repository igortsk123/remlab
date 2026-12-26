"""Z141: отправка утренней сводки владельцу (tools/azure/svodka/svodka_otpravit.py) — без сети и без настоящих ключей."""
import json
import os
import sys
from datetime import date

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'svodka'))
import svodka_otpravit as O  # noqa: E402
import svodka_sutki as S  # noqa: E402

SEKRET = 'TOKEN-SEKRET-123'


def gotovyj_den(tmp_path, den='2026-12-25'):
    rows = [dict(den=date.fromisoformat(den), vremya=den + ' 10:00', servis='gpt', vhod=1000.0, kesh=0.0, vyhod=100.0, usd=3.8, podpis='')]
    sv = S.raschet(date.fromisoformat(den), rows, {'gpt_sutki': 30, 'potolki': {'gpt': 1000}}, True)
    (tmp_path / f'{den}.json').write_text(json.dumps(sv, ensure_ascii=False))
    return sv


def nastroit(tmp_path, monkeypatch):
    t = tmp_path / 'bot.token'
    t.write_text(SEKRET)
    monkeypatch.setattr(O, 'TOKEN_FILE', str(t))
    monkeypatch.setattr(O, 'GUARD_ENV', str(tmp_path / 'net.env'))
    monkeypatch.setattr(O, 'POROGI', str(tmp_path / 'net.json'))
    (tmp_path / 'state').mkdir()


class Set:
    def __init__(self, otvety):
        self.vyzovy, self.otvety = [], list(otvety)

    def __call__(self, url, telo):
        self.vyzovy.append((url, telo))
        return self.otvety.pop(0) if self.otvety else (200, {'ok': True})


def zapusk(tmp_path, set_, *arg):
    return O.main(['--den', '2026-12-25', '--papka', str(tmp_path), '--state', str(tmp_path / 'state'), *arg], net=set_)


def test_otpravlyaet_vladelcu_markdownv2_s_azure_strokoj(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=None, prichina='ответ 429'))
    set_ = Set([])
    assert zapusk(tmp_path, set_) == 0
    url, telo = set_.vyzovy[0]
    assert telo['chat_id'] == O.VLADELEC and telo['parse_mode'] == 'MarkdownV2'
    assert 'не прочитано — ответ 429' in telo['text'].replace('\\', '') and 'запаздывает' in telo['text']
    assert (tmp_path / 'state' / 'svodka-otpravleno-2026-12-25').exists()


def test_vtoroj_zapusk_za_tot_zhe_den_ne_shlyot(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=1.0, prichina=''))
    zapusk(tmp_path, Set([]))
    s2 = Set([])
    assert zapusk(tmp_path, s2) == 0 and s2.vyzovy == []
    s3 = Set([])
    assert zapusk(tmp_path, s3, '--povtor') == 0 and len(s3.vyzovy) == 1


def test_oshibka_razmetki_togda_tot_zhe_tekst_prostym(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=2.0, prichina=''))
    set_ = Set([(400, {}), (200, {'ok': True})])
    assert zapusk(tmp_path, set_) == 0
    assert 'parse_mode' not in set_.vyzovy[1][1] and '\\' not in set_.vyzovy[1][1]['text']


def test_ne_dostavleno_kod_2_i_metki_net(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=2.0, prichina=''))
    assert zapusk(tmp_path, Set([(500, {}), (500, {})])) == 2
    assert not (tmp_path / 'state' / 'svodka-otpravleno-2026-12-25').exists()


def test_ok_false_ot_telegram_ne_dostavleno(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=2.0, prichina=''))
    assert zapusk(tmp_path, Set([(200, {'ok': False}), (200, {'ok': False})])) == 2


def test_net_fajla_za_den_vladelec_poluchaet_predupr_a_ne_tishina(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=None, prichina='x'))
    set_ = Set([])
    assert zapusk(tmp_path, set_) == 1
    assert 'не собрана' in set_.vyzovy[0][1]['text']
    assert not (tmp_path / 'state' / 'svodka-otpravleno-2026-12-25').exists()


def test_azure_oshibka_dayot_prichinu_a_ne_nol():
    class AZ:
        class Oshibka(Exception):
            pass

        @staticmethod
        def iz_okruzheniya(env, rezhim):
            raise AZ.Oshibka('нет AZURE_SUBSCRIPTION_ID')
    r = O.azure_za_den(date(2026, 12, 25), {}, {}, AZ)
    assert r['summa'] is None and 'AZURE_SUBSCRIPTION_ID' in r['prichina']


def test_sekret_v_prichine_ne_vyvoditsya():
    class AZ:
        @staticmethod
        def iz_okruzheniya(env, rezhim):
            raise ValueError('Bearer eyJabc.def')
    r = O.azure_za_den(date(2026, 12, 25), {}, {}, AZ)
    assert r['summa'] is None and 'Bearer' not in r['prichina'] and 'eyJ' not in r['prichina']


def test_azure_summa_idyot_v_tekst_s_zapazdyvaet(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=12.34, prichina=''))
    set_ = Set([])
    zapusk(tmp_path, set_)
    assert '12\\.34 долл\\. \\(запаздывает\\)' in set_.vyzovy[0][1]['text']


def test_proba_ne_shlyot_i_ne_pishet_metku(tmp_path, monkeypatch, capsys):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    set_ = Set([])
    assert zapusk(tmp_path, set_, '--proba') == 0
    assert set_.vyzovy == [] and 'Расход Azure за 25.12' in capsys.readouterr().out
    assert not (tmp_path / 'state' / 'svodka-otpravleno-2026-12-25').exists()


def test_token_ne_popadaet_v_vyvod(tmp_path, monkeypatch, capsys):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=1.0, prichina=''))
    zapusk(tmp_path, Set([(500, {}), (500, {})]))
    o = capsys.readouterr()
    assert SEKRET not in o.out and SEKRET not in o.err
