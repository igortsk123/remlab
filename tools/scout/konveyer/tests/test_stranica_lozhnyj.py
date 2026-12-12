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


def test_direktor_na_proverke():
    t, v = tovar_s_modelyu()
    SK.reshenie(t, v, {'nomer': '1:2', 'itog': 'на проверке', 'kto': 'директор', 'pochemu': 'ложный брак: перепроверяем'})
    assert v['vid'] == 'proverka' and not v['odobrena'] and 'ложный брак' in v['pochemu'] and 'директор' in v['proverka']
    assert SK.vid_tovara(SK.pokazat(t)) == 'proverka' and not t.get('nastoyashchij')


def test_nastoyashchij_brak_ostayotsya_brakom():
    t, v = tovar_s_modelyu()
    SK.reshenie(t, v, {'nomer': '1:2', 'itog': 'брак', 'kto': 'директор', 'nastoyashchij': True})
    assert v['vid'] == 'brak' and t['nastoyashchij'] is True


def test_programma_ne_stavit_nastoyashchij():
    t, v = tovar_s_modelyu()
    SK.reshenie(t, v, {'nomer': '1:2', 'itog': 'брак', 'nastoyashchij': True})
    assert not t.get('nastoyashchij')


def test_znachok_podpis():
    assert 'ПЕРЕПРОВЕРЯЕМ НОВЫМ ПРАВИЛОМ' in SK.znachok('brak', SK.PEREPROVERKA)
    assert 'БРАК</span>' in SK.znachok('brak') and 'ПЕРЕПРОВЕРЯЕМ' not in SK.znachok('brak')
    assert 'ПЕРЕПРОВЕРЯЕМ' not in SK.znachok('ok', SK.PEREPROVERKA)
