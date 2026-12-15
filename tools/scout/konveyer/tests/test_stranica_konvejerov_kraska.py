"""Строка обхода «ждут покраски» (otvet-69): сколько ждёт, сколько сам больше не оплачивает, по каким классам сбоя."""
from tools.scout.konveyer import stranica_konvejerov as SK


def tovar(raz, upalo, status='ne_provereno'):
    chisla = {'bez_kraski_raz': raz, 'upalo': upalo, 'ne_plachu': raz >= 2}
    t = SK.pustoj_tovar()
    t['pasport'] = {'shagi': [{'imya': 'gen', 'status': status, 'chisla': chisla}]}
    return t


def test_schet_zhdut_kraski_po_klassam_sboya():
    tovary = {'1:1': tovar(1, 'uvatlas'), '1:2': tovar(2, 'uvatlas'), '1:3': tovar(3, ''), '1:4': tovar(2, 'oom', status='ne_proshla'), '1:5': SK.pustoj_tovar()}
    s = SK.schet_spiska(['1:1', '1:2', '1:3', '1:4', '1:5'], tovary)
    assert s['zhdet_kraski'] == 3 and s['ne_plachu'] == {'uvatlas': 1, 'класс не записан': 1}
    stroka = SK.stroka_scheta('k3', s, 5)
    assert 'ждут покраски 3' in stroka and '❗ сам больше не плачу 2' in stroka and 'uvatlas 1' in stroka


def test_net_zhdushchih_net_stroki():
    s = SK.schet_spiska(['1:1'], {'1:1': SK.pustoj_tovar()})
    assert s['zhdet_kraski'] == 0 and 'ждут покраски' not in SK.stroka_scheta('k3', s, 1)
