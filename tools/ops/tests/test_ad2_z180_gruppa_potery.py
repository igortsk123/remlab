"""Z180-n2 (приёмка Astra 28.12, P0/P1): блок направления без темы не пропадает; подтверждение блока привязано к теме и чату;
седьмое направление («Конвейер товаров») проходит весь путь так же, как первые шесть."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_z165_gruppa import CHAT, KRATKO, POLNOE, TSV, tsv, zapis  # noqa: E402,F401
import dostavka as dv  # noqa: E402
import gruppa as gr  # noqa: E402

KRATKO7 = KRATKO[:-3] + ['7\\. Конвейер товаров', 'Делаем: Z142 размеры диванов', '👷 common — 1'] + KRATKO[-3:]
POLNOE7 = POLNOE[:-5] + ['7\\. Конвейер товаров — 20% · принято 1 из 5', 'Делаем: Z142 Размеры по магазинам', '👷 common — 1', ''] + POLNOE[-5:]
TSV7 = TSV + '7\t18\t7. Конвейер товаров\n'


def zapis_tsv(p, tekst_):
    open(str(p), 'w', encoding='utf-8').write(tekst_)


def test_blok_bez_temy_ostaetsya_v_obshchem_i_v_manifeste(tsv, tmp_path):
    zapis_tsv(tsv, TSV.replace('2\t6\t2. Покраска моделей\n', ''))
    pap = tmp_path / 'v'
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(pap), gr.prochitat())
    assert r['bez_temy'] == [2] and [t['n'] for t in r['temy']] == [1]
    assert 'Z167 Рекомендации владельца' in r['obshchee'] and 'темы в группе нет' in r['obshchee']          # полный текст блока №2 — в общем сообщении
    assert 'ИИ директор' not in r['obshchee'].split(gr.VMESTO, 1)[1].split('\n\n')[1]                          # блок с темой в общее не дублируется
    z = gr.zapisat_temy(str(pap), '2026-12-28T12:39Z', 'rid-9', '2026-12-28T12:39:00+00:00', r)
    assert z['bez_temy'] == [2]
    itog = dv.temy_kvitanciya(z['manifest'], [zapis(r['temy'][0]['tekst'], CHAT, '5')])
    assert [(x['n'], x['ishod']) for x in itog] == [(1, 'confirmed'), (2, 'v_obshchem')]                    # потеря видна в итоге, а не молчком


def test_podtverzhdenie_privyazano_k_teme(tsv, tmp_path):
    pap = str(tmp_path / 'v')
    n = gr.prochitat()
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), pap, n)
    gr.zapomnit(pap, 1, r['temy'][0]['sha'], 'rid-1', thread=5, chat=CHAT)
    assert not gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), pap, n)['temy'][0]['izmenilos']              # тот же текст, та же тема — не шлём
    zapis_tsv(tsv, TSV.replace('1\t5\t1. ИИ директор', '1\t55\t1. ИИ директор'))                           # тему пересоздали — другой thread
    r2 = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), pap, gr.prochitat())
    assert r2['temy'][0]['thread'] == 55 and r2['temy'][0]['izmenilos']                                    # неизменный блок уходит в НОВУЮ тему
    zapis_tsv(tsv, TSV.replace(CHAT, '-1009999999999'))                                                    # другой чат
    r3 = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), pap, gr.prochitat())
    assert r3['temy'][0]['izmenilos']


def test_staraya_zapis_bez_temy_schitaetsya_po_tekstu(tsv, tmp_path):
    pap = str(tmp_path / 'v')
    n = gr.prochitat()
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), pap, n)
    gr.zapomnit(pap, 1, r['temy'][0]['sha'], 'rid-1')                                                        # как до 28.12: без темы и чата
    assert not gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), pap, n)['temy'][0]['izmenilos']


def test_kvitanciya_pomnit_temu(tsv, tmp_path):
    pap = tmp_path / 'v'
    r = gr.sobrat('\n'.join(KRATKO), '\n'.join(POLNOE), str(pap), gr.prochitat())
    z = gr.zapisat_temy(str(pap), '2026-12-28T12:39Z', 'rid-5', '2026-12-28T12:39:00+00:00', r)
    dv.temy_kvitanciya(z['manifest'], [zapis(r['temy'][0]['tekst'], CHAT, '5')])
    s = gr.sostoyanie(str(pap))
    assert s['1']['thread'] == '5' and s['1']['chat'] == CHAT and '2' not in s


def test_sedmoe_napravlenie_tema_18(tsv, tmp_path):
    zapis_tsv(tsv, TSV7)
    pap = tmp_path / 'v'
    n = gr.prochitat()
    assert n['temy'][7] == dict(thread=18, imya='7. Конвейер товаров')
    r = gr.sobrat('\n'.join(KRATKO7), '\n'.join(POLNOE7), str(pap), n)
    assert [(t['n'], t['thread']) for t in r['temy']] == [(1, 5), (2, 6), (7, 18)] and r['bez_temy'] == []
    assert 'Z142 Размеры по магазинам' in r['temy'][2]['tekst'] and 'Конвейер' not in r['obshchee']
    z = gr.zapisat_temy(str(pap), '2026-12-28T12:39Z', 'rid-7', '2026-12-28T12:39:00+00:00', r)
    itog = dv.temy_kvitanciya(z['manifest'], [zapis(r['temy'][2]['tekst'], CHAT, '18')])
    assert [(x['n'], x['ishod']) for x in itog] == [(1, 'ne_otpravlen'), (2, 'ne_otpravlen'), (7, 'confirmed')]
