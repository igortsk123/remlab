"""Страница конвейеров: решение директора «на проверке» и подпись «брак — перепроверяем новым правилом» (владелец TG 5364, совет 307). Без сети."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402


def tovar_s_modelyu():
    t = SK.pustoj_tovar()
    v = {'sha': 'a' * 12, 'src': '', 'kogda': 1.0, 'vid': 'brak', 'pochemu': 'Форма не как у товара.', 'proverka': '', 'gruppa': 'forma', 'odobrena': False,
         'iz_pasporta': True, 'gotovaya': '', 'fajl': 'x.glb', 'gotovaya_fajl': ''}
    t['versii'][v['sha']] = v
    return t, v


def test_nastoyashchij_na_modeli_a_ne_na_tovare():
    t, v = tovar_s_modelyu()
    SK.reshenie(t, v, {'nomer': '1:2', 'itog': 'брак', 'kto': 'директор', 'nastoyashchij': True})
    assert v['nastoyashchij'] is True and not t.get('nastoyashchij')
    assert SK.metka_versii(v, {'brak_podpis': True}) == ''


def test_podpis_tolko_staroj_modeli():
    k = {'brak_podpis': True, 'brak_podpis_do': '2026-12-12T16:29:00+00:00'}
    staraya = {'vid': 'brak', 'kogda': 1797000000.0}                 # 11.12 — до метки
    novaya = {'vid': 'brak', 'kogda': 1797100000.0}                  # после 16:29 12.12
    assert SK.metka_versii(staraya, k) == SK.PEREPROVERKA and SK.metka_versii(novaya, k) == ''
    assert SK.metka_versii({'vid': 'ok', 'kogda': 1.0}, k) == '' and SK.metka_versii(staraya, {}) == ''


def test_direktor_na_proverke():
    t, v = tovar_s_modelyu()
    SK.reshenie(t, v, {'nomer': '1:2', 'itog': 'на проверке', 'kto': 'директор', 'pochemu': 'ложный брак: перепроверяем'})
    assert v['vid'] == 'proverka' and not v['odobrena'] and 'ложный брак' in v['pochemu'] and 'директор' in v['proverka']
    assert SK.vid_tovara(SK.pokazat(t)) == 'proverka' and not v.get('nastoyashchij')


def test_nastoyashchij_brak_ostayotsya_brakom():
    t, v = tovar_s_modelyu()
    SK.reshenie(t, v, {'nomer': '1:2', 'itog': 'брак', 'kto': 'директор', 'nastoyashchij': True})
    assert v['vid'] == 'brak' and v['nastoyashchij'] is True


def test_programma_ne_stavit_nastoyashchij():
    t, v = tovar_s_modelyu()
    SK.reshenie(t, v, {'nomer': '1:2', 'itog': 'брак', 'nastoyashchij': True})
    assert not v.get('nastoyashchij')


def test_znachok_podpis():
    assert 'ПЕРЕПРОВЕРЯЕМ НОВЫМ ПРАВИЛОМ' in SK.znachok('brak', SK.PEREPROVERKA)
    assert 'БРАК</span>' in SK.znachok('brak') and 'ПЕРЕПРОВЕРЯЕМ' not in SK.znachok('brak')
    assert 'ПЕРЕПРОВЕРЯЕМ' not in SK.znachok('ok', SK.PEREPROVERKA)
