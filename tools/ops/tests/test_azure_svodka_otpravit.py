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
PAUZY = []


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
    def __init__(self, otvety, potom=(200, {'ok': True})):
        self.vyzovy, self.otvety, self.potom = [], list(otvety), potom

    def __call__(self, url, telo):
        self.vyzovy.append((url, telo))
        return self.otvety.pop(0) if self.otvety else self.potom


def zapusk(tmp_path, set_, *arg):
    return O.main(['--den', '2026-12-25', '--papka', str(tmp_path), '--state', str(tmp_path / 'state'), *arg], net=set_, spat=lambda n: PAUZY.append(n))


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
    assert zapusk(tmp_path, Set([], potom=(500, {}))) == 2
    assert not (tmp_path / 'state' / 'svodka-otpravleno-2026-12-25').exists()


def test_ok_false_ot_telegram_ne_dostavleno(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=2.0, prichina=''))
    assert zapusk(tmp_path, Set([], potom=(200, {'ok': False}))) == 2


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
    zapusk(tmp_path, Set([], potom=(500, {})))
    o = capsys.readouterr()
    assert SEKRET not in o.out and SEKRET not in o.err


# --- повтор при отказе Telegram (r10)

def test_otkaz_telegram_povtoryaetsya_s_pauzoj_i_dostavlyaetsya(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=1.0, prichina=''))
    PAUZY.clear()
    set_ = Set([(429, {'parameters': {'retry_after': 7}}), (429, {'parameters': {'retry_after': 7}}), (200, {'ok': True})])
    assert zapusk(tmp_path, set_) == 0
    assert len(set_.vyzovy) == 3 and PAUZY == [7.0]
    assert (tmp_path / 'state' / 'svodka-otpravleno-2026-12-25').exists()


def test_povtor_ogranichen_tremya_krugami_i_pauzy_rastut(tmp_path, monkeypatch):
    nastroit(tmp_path, monkeypatch)
    gotovyj_den(tmp_path)
    monkeypatch.setattr(O, 'azure_za_den', lambda *a, **k: dict(summa=1.0, prichina=''))
    PAUZY.clear()
    set_ = Set([], potom=(500, {}))
    assert zapusk(tmp_path, set_) == 2
    assert len(set_.vyzovy) == 6 and PAUZY == [5, 15]                                       # 3 круга × (markdownv2 + простой текст), пауза между кругами


def test_retry_after_ogranichen_120_sekundami():
    pauzy = []
    s = Set([], potom=(429, {'parameters': {'retry_after': 99999}}))
    assert O.otpravit(s, 'T', 'a', 'b', popytok=2, spat=pauzy.append) is False
    assert pauzy == [120.0]


def test_obryv_seti_tozhe_povtoryaetsya():
    n = {'i': 0}

    def net(url, telo):
        n['i'] += 1
        if n['i'] <= 2:
            raise OSError('сеть')
        return 200, {'ok': True}
    assert O.otpravit(net, 'T', 'a', 'b', spat=lambda x: None) is True and n['i'] == 3


# --- чтение счёта Azure за день (r10: nextLink и суммы)

class FakeAZ:
    API = {'cost': 'x'}

    def __init__(self, otvet):
        self.otvet = otvet

    class Oshibka(Exception):
        pass

    @staticmethod
    def iz_okruzheniya(env, rezhim):
        return object(), 'sub'

    def _zapros_stoimosti(self, az, put, telo):
        return self.otvet

    @staticmethod
    def _chislo(x):
        return None if x is None else float(x)

    @staticmethod
    def _dollary_ryadov(ryady, valyuty, kurs):
        k = 1.0 if valyuty <= {'USD'} else kurs
        return [(a, (u if u is not None else c * k)) for a, c, u in ryady]


def azure_otvet(rows, next_link=None):
    p = {'columns': [{'name': 'Cost'}, {'name': 'CostUSD'}, {'name': 'UsageDate'}, {'name': 'Currency'}], 'rows': rows}
    if next_link:
        p['nextLink'] = next_link
    return {'properties': p}


def test_azure_nextlink_ne_dayot_chastichnuyu_summu():
    az = FakeAZ(azure_otvet([[1.0, 1.3, 20261225, 'GBP']], next_link='https://x/next'))
    r = O.azure_za_den(date(2026, 12, 25), {}, {}, az)
    assert r['summa'] is None and 'не помещается' in r['prichina']


def test_azure_summa_za_den_tolko_etogo_dnya_s_dollarami_azure():
    az = FakeAZ(azure_otvet([[1.0, 1.3, 20261225, 'GBP'], [2.0, 2.6, 20261225, 'GBP'], [9.0, 11.7, 20261224, 'GBP']]))
    assert O.azure_za_den(date(2026, 12, 25), {}, {}, az) == dict(summa=3.9, prichina='')


def test_azure_bez_costusd_beryot_kurs_iz_porogov():
    az = FakeAZ(azure_otvet([[2.0, None, 20261225, 'GBP']]))
    assert O.azure_za_den(date(2026, 12, 25), {}, {'kurs_gbp': 1.3}, az)['summa'] == 2.6


def test_azure_net_strok_za_den_prichina_a_ne_nol():
    az = FakeAZ(azure_otvet([[9.0, 11.7, 20261224, 'GBP']]))
    r = O.azure_za_den(date(2026, 12, 25), {}, {}, az)
    assert r['summa'] is None and 'опаздывает' in r['prichina']
