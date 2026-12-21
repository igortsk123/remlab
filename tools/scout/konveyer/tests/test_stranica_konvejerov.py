"""Страница конвейеров (владелец TG 5250; 5715–5719): на товар ОДНА окончательная модель — принятая человеком, иначе самая новая; причина простыми словами.
Без сети; настоящих моделей не нужно."""
import fnmatch
import json
import os
import re
import sys
import time
from types import SimpleNamespace

import pytest
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)
from tools.scout.konveyer import povtor as PV  # noqa: E402
from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402

BRAK, GOD, BEZ, PROBA = '112923:1111111111111111', '112923:2222222222222222', '112923:3333333333333333', '112923:4444444444444444'
CVET = '112923:5555555555555555'


def model(put, chto, t):
    put.parent.mkdir(parents=True, exist_ok=True)
    put.write_bytes(chto.encode() * 3000)
    os.utime(put, (t, t))
    return put


def pasport(progon, nomer, shagi, itog, glb=True, popytki=(), t=1_700_000_000):
    papka = progon / nomer.replace(':', '_')
    papka.mkdir(parents=True, exist_ok=True)
    d = {'nomer': nomer, 'gen': {}, 'popytki': list(popytki), 'dollary_vsego': 0, 'itog': {'status': itog, 'prichina': ''},
         'shagi': [{'imya': i, 'status': s, 'prichina': p, 'chisla': {}, **({'vyhod': {'glb_forma': 'glb_forma.glb'}} if i == 'forma' else {})}
                   for i, s, p in shagi]}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    os.utime(papka / 'pasport.json', (t, t))
    Image.new('RGBA', (60, 40), (200, 10, 10, 255)).save(papka / 'rgba.png')
    if glb:
        model(papka / 'glb_syroy.glb', f'syraya {nomer}', t)
    return papka


FORMA_BRAK = [('gen', 'proshla', ''), ('forma', 'ne_proshla', 'dyra: в модели провал')]
GOTOVO = [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'proshla', '')]


def nastrojka(tmp_path):
    k1 = tmp_path / 'progon-1'
    pasport(k1, BRAK, FORMA_BRAK, 'ne_gotovo')
    pasport(k1, GOD, GOTOVO, 'gotovo')
    pasport(k1, BEZ, [('put', 'ne_proshla', 'нет размеров в MCP')], 'ne_gotovo', glb=False)
    model(tmp_path / 'proby' / (PROBA.replace(':', '_') + '-1024-tex') / 'm.glb', 'proba', 1_700_000_000)
    return {'sayt': {'host': 'h', 'papka': '/p', 'url': 'u'}, 'konvejery': [
        {'klyuch': 'k1', 'nazvanie': 'Конвейер 1', 'progony': [str(tmp_path / 'progon-*')], 'itogi': [str(tmp_path / 'itogi.jsonl')]},
        {'klyuch': 'k2', 'nazvanie': 'Конвейер 2', 'modeli': [str(tmp_path / 'proby' / '**' / '*.glb')]},
        {'klyuch': 'k3', 'nazvanie': 'Конвейер 3', 'progony': [str(tmp_path / 'net-takoj*')]}]}


def ryad(html, nomer):
    return html.split(f'data-n="{nomer}"')[1].split('<div class=row')[0].split('</section>')[0]


def sobrat(n, tmp_path, **kw):
    itog = SK.sobrat(n, str(tmp_path / 'out'), **kw)
    return itog, (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')


def stroki(put, *z):
    put.write_text(''.join(json.dumps(s, ensure_ascii=False) + '\n' for s in z) + 'мусор\n', encoding='utf-8')


def modeli_ryada(r):
    return [p.split('"')[0] for p in r.split('data-src="')[1:]]


def test_brakuet_tolko_chelovek_na_stranice(tmp_path):
    """Владелец TG 3780–3788: на вкладке с `brak_tolko_chelovek` брак по проверкам программы — «на проверке» с пометкой;
    запись-пометка (`kontrakt.v_pometku`) видна причиной на любой вкладке."""
    n = nastrojka(tmp_path)
    POM = '112923:7777777777777777'
    papka = pasport(tmp_path / 'progon-1', POM, [('gen', 'proshla', ''), ('forma', 'ne_proshla', 'dyra: в модели провал'), ('cvet', 'proshla', '')], 'ne_provereno')
    d = json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))
    d['shagi'][1]['chisla'] = {'polosa': 'glazom', 'polosa_koda': None, 'pometka_koda': True}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    os.utime(papka / 'pasport.json', (1_700_000_000, 1_700_000_000))
    itog, html = sobrat(n, tmp_path)
    p = ryad(html, POM)
    assert 'БРАК' not in p and 'НА ПРОВЕРКЕ' in p and 'Пометка программы: форма: dyra' in p, p
    assert 'БРАК' in ryad(html, BRAK), 'без ключа вкладки прежний брак программы — как было'
    n['konvejery'][0]['brak_tolko_chelovek'] = True
    itog, html = sobrat(n, tmp_path)
    b = ryad(html, BRAK)
    assert 'БРАК' not in b and 'НА ПРОВЕРКЕ' in b and 'Пометка программы' in b and 'дыра' in b, b
    assert itog['k1']['brak'] == 0, itog['k1']


def test_vse_modeli_i_brak_s_prichinoj(tmp_path):
    itog, html = sobrat(nastrojka(tmp_path), tmp_path)
    assert itog['k1'] == {'ok': 0, 'zhdet_dir': 1, 'proverka': 0, 'brak': 1, 'перепроверяем': 0, '?': 0, 'net': 1, 'всего': 3, 'моделей': 2, 'версий': 2, 'не_сжато': 0}, itog
    assert itog['k2']['моделей'] == 1 and itog['k2']['proverka'] == 1 and itog['k3']['всего'] == 0
    assert all(f'Конвейер {i}' in html for i in (1, 2, 3)) and 'auto-rotate' in html
    b = ryad(html, BRAK)
    assert 'БРАК' in b and 'В модели дыра' in b and modeli_ryada(b) and 'foto/112923_1111111111111111.jpg' in b, b
    assert 'ЖДЁТ ГЛАЗА ДИРЕКТОРА' in ryad(html, GOD) and 'ГОДЕН' not in ryad(html, GOD)      # паспорт gotovo без решения — не «годен» (P-064)
    assert 'Без модели — 1' in html and 'НЕТ МОДЕЛИ' in ryad(html, BEZ) and not modeli_ryada(ryad(html, BEZ))
    assert 'НА ПРОВЕРКЕ' in ryad(html, PROBA) and modeli_ryada(ryad(html, PROBA))              # модель из папки проб, паспорта нет
    for rel in modeli_ryada(b) + modeli_ryada(ryad(html, PROBA)):
        assert (tmp_path / 'out' / rel).is_file(), rel


def test_odna_model_samaya_novaya_a_odobrennaya_chelovekom_derzhitsya(tmp_path):
    n = nastrojka(tmp_path)
    _, html = sobrat(n, tmp_path)
    staraya = modeli_ryada(ryad(html, BRAK))
    model(tmp_path / 'progon-1' / BRAK.replace(':', '_') / 'glb_syroy.glb', 'peredelka', 1_700_001_000)   # переделка затёрла файл прежней
    pasport(tmp_path / 'progon-1', BRAK, GOTOVO, 'gotovo', glb=False, popytki=[{'otkaz': {'shag': 'forma', 'kod': 'dyra'}}], t=1_700_001_000)
    itog, html = sobrat(n, tmp_path)
    r = ryad(html, BRAK)
    assert len(modeli_ryada(r)) == 1 and modeli_ryada(r) != staraya and 'В модели дыра' not in r and 'Прежняя модель' not in r, r
    stroki(tmp_path / 'itogi.jsonl', {'nomer': BRAK, 'itog': 'годен', 'pochemu': 'принял', 'kto': 'директор'})
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    prinyataya = modeli_ryada(r)
    assert len(prinyataya) == 1 and 'ГОДЕН' in r and 'принял' in r and 'глазами (директор)' in r, r
    model(tmp_path / 'progon-1' / BRAK.replace(':', '_') / 'glb_syroy.glb', 'eshche odna', 1_700_002_000)  # после одобрения пришла ещё одна
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert modeli_ryada(r) == prinyataya and 'ГОДЕН' in r, r


def test_reshenie_cheloveka_bez_ssylki_na_model_ne_perenositsya_na_novuyu(tmp_path):
    n = nastrojka(tmp_path)
    stroki(tmp_path / 'itogi.jsonl', {'nomer': BRAK, 'itog': 'годен', 'pochemu': 'ложный брак', 'kto': 'директор'})
    r = ryad(sobrat(n, tmp_path)[1], BRAK)                        # сборка в пустую папку: что именно смотрели — неизвестно
    assert 'НА ПРОВЕРКЕ' in r and SK.PREZHNYAYA in r and 'В модели дыра' in r and 'глазами' not in r, r
    sha = modeli_ryada(r)[0].rsplit('-', 1)[1].split('.')[0]
    stroki(tmp_path / 'itogi.jsonl', {'nomer': BRAK, 'itog': 'годен', 'pochemu': 'ложный брак', 'kto': 'директор', 'sha_glb': sha})
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert 'ГОДЕН' in r and 'ложный брак' in r and SK.PREZHNYAYA not in r, r
    stroki(tmp_path / 'itogi.jsonl', {'nomer': BRAK, 'itog': 'годен', 'pochemu': 'ложный брак', 'kto': 'директор', 'sha_glb': '0' * 12})
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert 'НА ПРОВЕРКЕ' in r and SK.PREZHNYAYA in r, r


@pytest.mark.parametrize('pervaya, pozzhe, derzhitsya', [
    ('pokaz', 'put', True),            # строка без отпечатка показанную не перебивает
    ('pokaz', 'ishodnik', True),       # и с отпечатком исходного файла — тоже: это не та модель, что на странице
    ('pokaz', 'pokaz', False),         # о той же показанной — последняя главнее
    ('put', 'put', False),             # первая без отпечатка — порядок списков, как прежде
    ('ishodnik', 'put', False)])
def test_ocenka_po_pokazannoj_kopii_ne_perebivaetsya_chuzhoj_strokoj(tmp_path, pervaya, pozzhe, derzhitsya):
    """…473120 (13.12): брак директора по отпечатку показанной модели перебивала более поздняя по списку «перепроверяем» с отпечатком исходного файла."""
    n = nastrojka(tmp_path)
    papka = tmp_path / 'progon-1' / BRAK.replace(':', '_')
    forma = model(papka / 'glb_forma.glb', 'forma', 1_700_000_100)
    p = pasport(tmp_path / 'progon-1', BRAK, [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'ne_proshla', 'cvet: не как на фото')], 'ne_gotovo', glb=False) / 'pasport.json'
    d = json.loads(p.read_text(encoding='utf-8'))
    d['shagi'][1]['vyhod'] = {'glb_forma': [forma.name, SK.K.sha_fayla(str(forma))]}
    p.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    pokazan = modeli_ryada(ryad(sobrat(n, tmp_path)[1], BRAK))[0].rsplit('-', 1)[1].split('.')[0]
    ishodnik = SK.K.sha_fayla(str(papka / 'glb_syroy.glb'))[:12]
    assert pokazan == SK.K.sha_fayla(str(forma))[:12] != ishodnik
    ssylki = {'pokaz': {'sha_glb': pokazan}, 'ishodnik': {'sha_glb': ishodnik}, 'put': {'glb': str(papka / 'glb_syroy.glb')}}
    stroki(tmp_path / 'itogi.jsonl', {'nomer': BRAK, 'itog': 'брак', 'pochemu': 'белые пятна', 'kto': 'директор', **ssylki[pervaya]})
    stroki(tmp_path / 'pozzhe.jsonl', {'nomer': BRAK, 'itog': 'на проверке', 'pochemu': 'смотрим ещё раз', 'kto': 'директор', **ssylki[pozzhe]})
    n['konvejery'][0]['itogi'].append(str(tmp_path / 'pozzhe.jsonl'))
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert SK.PREZHNYAYA not in r, r
    if derzhitsya:
        assert 'БРАК' in r and 'белые пятна' in r and 'смотрим ещё раз' not in r, r
    else:
        assert 'НА ПРОВЕРКЕ' in r and 'смотрим ещё раз' in r, r


def test_otpechatok_pokaza_iz_imeni_kopii_kogda_fajla_uzhe_net():
    assert SK.otpechatok_pokaza({'gotovaya_fajl': 'modeli/1_2-ba306d2ea385.glb'}, None) == 'ba306d2ea385'
    assert SK.otpechatok_pokaza({'gotovaya_fajl': ''}, None) == ''


def test_proverochnaya_sborka_ne_perepisyvaet_shtatnyj_schet(tmp_path):
    n = nastrojka(tmp_path)
    (tmp_path / 'spisok.txt').write_text(BRAK + '\n' + GOD + '\n', encoding='utf-8')
    n.update(spisok=str(tmp_path / 'spisok.txt'), schet_papka=str(tmp_path / 'schet'), shtatnaya=str(tmp_path / 'shtat'))
    sobrat(n, tmp_path)
    assert not (tmp_path / 'schet').exists() and (tmp_path / 'out' / 'schet.txt').is_file()
    SK.sobrat(n, str(tmp_path / 'shtat'))
    assert (tmp_path / 'schet' / 'schet.txt').is_file()


def test_potolok_deneg_prostymi_slovami():
    pr = 'net_mashiny: форма не получена — группа остановлена: money, до запуска не дошла'
    assert SK.S.nadpis_generacii(pr) == 'потолок денег'


def test_korobka_po_svezhemu_pasportu_potolok_deneg(tmp_path):
    n = nastrojka(tmp_path)
    staryj = pasport(tmp_path / 'progon-1', BEZ, [('gen', 'ne_provereno', 'drajver_bez_svodki: форма не получена')], 'ne_provereno', glb=False)
    model(staryj / 'korobka.glb', 'korobka', 1_700_000_000)
    d = json.loads((staryj / 'pasport.json').read_text(encoding='utf-8'))
    d['zapas'] = {'fayl': 'korobka.glb', 'pochemu': 'не дошёл: пачка остановилась на сбое другого товара'}
    (staryj / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    os.utime(staryj / 'pasport.json', (1_700_000_000, 1_700_000_000))
    assert 'пачка остановилась' in ryad(sobrat(n, tmp_path)[1], BEZ)
    pasport(tmp_path / 'progon-2', BEZ, [('gen', 'ne_provereno', 'net_mashiny: форма не получена — группа остановлена: money')], 'ne_provereno',
            glb=False, t=1_700_001_000)
    r = ryad(sobrat(n, tmp_path)[1], BEZ)
    assert 'Не дошёл: потолок денег.' in r and 'пачка остановилась' not in r, r


def test_modeli_proby_odna_poslednyaya(tmp_path):
    n = nastrojka(tmp_path)
    paket = tmp_path / 'progon-1' / 'gen-paket' / 'out-a'
    model(paket / f'{BRAK.replace(":", "_")}-tex.glb', 'pervaya popytka', 1_699_999_000)
    pasport(tmp_path / 'progon-1', BRAK, FORMA_BRAK, 'ne_gotovo', popytki=[{'nomer': 1, 'otkaz': {'shag': 'forma', 'kod': 'perekos'}}])
    n['konvejery'][0]['modeli'] = [str(paket / '*.glb')]
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert len(modeli_ryada(r)) == 1 and 'В модели дыра' in r and 'Углы кривые' not in r, r
    model(tmp_path / 'proby' / 'x' / f'{PROBA.replace(":", "_")}-seed2.glb', 'vtoroj variant', 1_700_000_500)  # два варианта пробы — не брак
    r = ryad(sobrat(n, tmp_path)[1].split('<section data-k=k2>')[1], PROBA)
    assert len(modeli_ryada(r)) == 1 and 'БРАК' not in r


def test_etap_bez_pokraski_ne_model(tmp_path):
    n = nastrojka(tmp_path)
    forma = model(tmp_path / 'formy' / 'f.glb', 'seraya forma', 1_700_000_000)
    stroki(tmp_path / 'itogi3.jsonl', {'nomer': PROBA, 'itog': 'не проверен', 'etap': 'Этап 1: форма (Hunyuan 2.1)', 'glb': str(forma)})
    n['konvejery'][2].update(itogi=[str(tmp_path / 'itogi3.jsonl')])
    itog, html = sobrat(n, tmp_path)
    r = ryad(html.split('<section data-k=k3>')[1], PROBA)
    assert len(modeli_ryada(r)) == 1 and 'покраски нет' in r and 'data-v="brak"' in r and itog['k3']['моделей'] == 1, r      # приёмка 316


def test_reshenie_po_spisku_bez_glb_prikhoditsya_na_model_iz_spiska_a_ne_na_novuyu(tmp_path):
    n = nastrojka(tmp_path)
    paket = tmp_path / 'progon-1' / 'gen-paket' / 'out-a'
    pervaya = model(paket / f'{BRAK.replace(":", "_")}-tex.glb', 'pervaya popytka', 1_699_999_000)
    pasport(tmp_path / 'progon-1', BRAK, FORMA_BRAK, 'ne_gotovo', popytki=[{'otkaz': {'shag': 'forma', 'kod': 'perekos'}}])
    n['konvejery'][0].update(modeli=[str(paket / '*.glb')], pereschet=[str(tmp_path / 'spisok.jsonl')])
    stroki(tmp_path / 'spisok.jsonl', {'nomer': BRAK, 'itog': 'на глаз', 'glb': str(pervaya)})
    n['konvejery'][0]['itogi'].append({'fajly': str(tmp_path / 'glaz-*.jsonl'), 'glb_iz': str(tmp_path / 'spisok.jsonl')})
    stroki(tmp_path / 'glaz-1.jsonl', {'nomer': BRAK, 'itog': 'годен', 'pochemu': 'как на фото', 'kto': 'директор'})
    r = ryad(sobrat(n, tmp_path)[1], BRAK)
    assert len(modeli_ryada(r)) == 1 and 'как на фото' in r and 'глазами (директор)' in r and 'data-v="ok"' in r, r
    drugaya = model(tmp_path / 'proby-2' / f'{BRAK.replace(":", "_")}.glb', 'drugaya', 1_700_000_900)
    stroki(tmp_path / 'spisok.jsonl', {'nomer': BRAK, 'itog': 'на глаз', 'glb': str(drugaya)})   # список переписали — решение не переезжает
    assert 'как на фото' in ryad(sobrat(n, tmp_path)[1], BRAK)
    assert str(tmp_path / 'glaz-1.jsonl') in [p for p, _ in SK.otpechatok(n)]


def test_zapis_programmy_prostymi_slovami_i_upakovannaya_kopiya_ne_dubl(tmp_path):
    n = nastrojka(tmp_path)
    proby = tmp_path / 'proby'
    itog = model(proby / (PROBA.replace(':', '_') + '.glb'), 'itog', 1_700_000_100)
    stroki(tmp_path / 'itogi2.jsonl', {'nomer': PROBA, 'itog': 'брак', 'glb': str(itog),
                                       'pochemu': 'не годен: шаг forma: visyashchaya_nozhka: опоры: ножки не касаются пола; povtor.reshit вернул непонятное'})
    n['konvejery'][1].update(modeli=[str(proby / '*.glb')], itogi=[str(tmp_path / 'itogi2.jsonl')])
    r = ryad(sobrat(n, tmp_path)[1].split('<section data-k=k2>')[1], PROBA)
    assert 'БРАК' in r and 'Ножка висит в воздухе.' in r and 'povtor' not in r and 'глазами' not in r, r
    upak = model(tmp_path / 'progon-1' / GOD.replace(':', '_') / 'glb.glb', 'upakovannaya', 1_700_000_200)
    pasport(tmp_path / 'progon-1', GOD, GOTOVO, 'gotovo', glb=False)
    kopiya = model(proby / (GOD.replace(':', '_') + '.glb'), 'upakovannaya', 1_700_000_300)
    assert kopiya.read_bytes() == upak.read_bytes()
    stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD, 'itog': 'годен', 'pochemu': '', 'glb': str(kopiya)})       # запись программы поверх паспорта
    n['konvejery'][0]['modeli'] = [str(proby / (GOD.replace(':', '_') + '.glb'))]
    r = ryad(sobrat(n, tmp_path)[1], GOD)
    assert len(modeli_ryada(r)) == 1 and 'Прошёл проверки программы.' in r and 'после обработки' not in r, r


def test_novaya_proverka_glavnee_staroj_no_ne_cheloveka(tmp_path):
    n = nastrojka(tmp_path)
    pasport(tmp_path / 'progon-1', CVET, [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'ne_proshla', 'не тот цвет')], 'ne_gotovo')
    n['konvejery'][0]['pereschet'] = [str(tmp_path / 'pereschet.jsonl')]

    def ryady(*z):
        stroki(tmp_path / 'pereschet.jsonl', *z)
        html = sobrat(n, tmp_path)[1]
        return {x: ryad(html, x) for x in (BRAK, GOD, CVET)}

    assert all('проверка: старая' not in r for r in ryady().values())                        # служебную пометку в карточке не пишем
    godna = ryady({'nomer': BRAK, 'itog': 'годна'}, {'nomer': CVET, 'itog': 'годна'})
    assert 'НА ПРОВЕРКЕ' in godna[BRAK] and 'цвет ещё не проверялся' in godna[BRAK]
    assert 'БРАК' in godna[CVET]                           # брак по цвету пересчёт формы не снимает
    brak = ryady({'nomer': GOD, 'itog': 'брак', 'kod': 'net_polki'}, {'nomer': BRAK, 'itog': 'на глаз'})
    assert 'БРАК' in brak[GOD] and 'Пропали полки' in brak[GOD] and 'посмотреть глазами' in brak[BRAK]
    stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD, 'itog': 'годен', 'pochemu': 'смотрели', 'kto': 'директор'})
    chelovek = ryady({'nomer': GOD, 'itog': 'брак'})
    assert 'ГОДЕН' in chelovek[GOD] and 'проверка: глазами' in chelovek[GOD]


def test_tyazhyolaya_model_bez_szhatiya_i_iz_zapasa(tmp_path, monkeypatch):
    n = nastrojka(tmp_path)
    monkeypatch.setattr(SK.S, 'LIM', 100)
    monkeypatch.setattr(SK.S, 'legkaya_kopiya', lambda *a: (_ for _ in ()).throw(AssertionError('без сжатия — не сжимать')))
    assert sobrat(n, tmp_path, szhimat=False)[0]['k1']['не_сжато'] == 2
    zapas = tmp_path / 'zapas'
    zapas.mkdir()
    src = tmp_path / 'progon-1' / BRAK.replace(':', '_') / 'glb_syroy.glb'
    (zapas / f'{BRAK.replace(":", "_")}-{SK.K.sha_fayla(str(src))[:12]}.glb').write_bytes(b'lyogkaya')
    n['kesh'] = [str(zapas)]
    assert sobrat(n, tmp_path, szhimat=False)[0]['k1']['не_сжато'] == 1                         # готовая копия взята из запаса


def test_publikaciya_udalyaet_tolko_v_modeli_i_posle_stranicy(tmp_path):
    sobrat(nastrojka(tmp_path), tmp_path)
    vyzovy = []
    SK.publikovat(str(tmp_path / 'out'), {'host': 'h', 'papka': '/p'}, run=lambda a, **k: vyzovy.append(a))
    pervaya, vtoraya, tretya = [a for a in vyzovy if a[0] == 'rsync']                               # страница уходит отдельно, после моделей
    assert pervaya[-1] == vtoraya[-1] == 'h:/p/' and vtoraya[-2].endswith('index.html') and not any(x.endswith('index.html') for x in pervaya)
    assert not any('delete' in x for x in pervaya + vtoraya) and not any(x.endswith('versii.json') for x in pervaya + vtoraya)
    assert '--delete' in tretya and tretya[-2].endswith('/out/modeli/') and tretya[-1] == 'h:/p/modeli/'   # --delete — только по modeli и последним


def test_lishnie_kopii_modelej_uhodyat_nuzhnye_i_zapomnennye_ostayutsya(tmp_path, capsys):
    n = nastrojka(tmp_path)
    out = tmp_path / 'out'
    _, html = sobrat(n, tmp_path)
    na_stranice = {p.split('/', 1)[1] for p in re.findall(r'data-src="(modeli/[^"]+)"', html)}
    assert na_stranice and SK.nuzhnye_modeli(str(out)) >= na_stranice
    staraya = out / 'modeli' / '112923_1111111111111111-000000000000.glb'                      # копия прошлой сборки: ни на странице, ни в памяти
    staraya.write_bytes(b'x')
    pamyat = out / 'modeli' / '112923_1111111111111111-pomnim000000.glb'                         # показанная раньше: страница её помнит
    pamyat.write_bytes(b'x')
    v = json.loads((out / 'versii.json').read_text(encoding='utf-8'))
    v['pomnim']['k1'][BRAK]['staraya'] = {'fajl': 'modeli/' + pamyat.name, 'vid': 'brak',
                                          'krivo_klyuch': f'{out}/modeli/{pamyat.name}|706220|1797467125309328945|1'}   # ключ кэша — тот же файл
    (out / 'versii.json').write_text(json.dumps(v, ensure_ascii=False), encoding='utf-8')
    assert SK.lishnie_modeli(str(out)) == [staraya.name]
    assert SK.ubrat_lishnie_modeli(str(out)) == [staraya.name] and not staraya.exists() and pamyat.exists()
    assert all((out / 'modeli' / f).is_file() for f in na_stranice)
    (out / 'modeli' / sorted(na_stranice)[0]).unlink()                                              # страница ссылается на копию, которой нет — не чистить и не зеркалить
    staraya.write_bytes(b'x')
    assert SK.lishnie_modeli(str(out)) is None and SK.ubrat_lishnie_modeli(str(out)) == [] and staraya.exists()
    vyzovy = []
    SK.publikovat(str(out), {'host': 'h', 'papka': '/p'}, run=lambda a, **k: vyzovy.append(a))
    assert not any('--delete' in a for a in vyzovy)
    (out / 'index.html').write_text('<html>пусто</html>', encoding='utf-8')                         # сборка без единой модели — тоже не чистить
    (out / 'versii.json').write_text('{}', encoding='utf-8')
    assert SK.lishnie_modeli(str(out)) is None


def test_sborka_ubiraet_lishnie_tolko_posle_polnogo_prohoda(tmp_path):
    n = nastrojka(tmp_path)
    sobrat(n, tmp_path)
    staraya = tmp_path / 'out' / 'modeli' / '112923_1111111111111111-000000000000.glb'
    staraya.write_bytes(b'x')
    sobrat(n, tmp_path, tolko_novye=True)
    assert staraya.exists()                                                                        # быстрый проход не чистит
    sobrat(n, tmp_path)
    assert not staraya.exists()


def test_sledit_sobiraet_pod_slotom_tolko_pri_izmenenii_i_ne_berjot_nedopisannoe(tmp_path):
    n = nastrojka(tmp_path)
    put = tmp_path / 'n.json'
    put.write_text(json.dumps(n), encoding='utf-8')
    vyzovy, krugi = [], []

    def spat(_):
        krugi.append(1)
        if len(krugi) == 2:
            stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD})
        if len(krugi) == 3:
            (tmp_path / 'proby' / (GOD.replace(':', '_') + '.glb')).write_bytes(b'x' * 9000)      # только что записан — ещё не берём
        if len(krugi) == 4:
            raise KeyboardInterrupt

    a = SimpleNamespace(vyhod=str(tmp_path / 'out'), nastrojka=str(put), sledit=1, chasov=1, bez_szhatiya=False, publikovat=True)
    with pytest.raises(KeyboardInterrupt):
        SK.sledit(a, run=lambda cmd, **k: vyzovy.append(cmd) or SimpleNamespace(returncode=0), spat=spat)
    assert len(vyzovy) == 2 and 'tools/ops/heavy-slot.sh' in vyzovy[0] and '--publikovat' in vyzovy[0] and '--sledit' not in vyzovy[0], vyzovy
    n['konvejery'][1]['modeli'] = [str(tmp_path / 'proby' / '*.glb')]
    assert sobrat(n, tmp_path)[0]['k2']['всего'] == 0
    assert os.path.isfile(os.path.join(SK.REPO, SK.SLOT[1]))


def test_sluzhba_storozha_zapuskaet_stranicu_bez_slota_i_s_publikaciej(tmp_path, monkeypatch):
    """Директор 14.12: сторож, запущенный руками, сам кончался через 10 часов — служба живёт постоянно. Юнит разбирается самой программой."""
    with open(os.path.join(SK.REPO, 'tools/scout/systemd/remlab-stranica-konvejerov.service'), encoding='utf-8') as f:
        stroki_yunita = f.read().splitlines()
    assert {'Restart=always', 'CPUQuota=50%', 'IOSchedulingClass=idle', 'WorkingDirectory=%h/remlab-wt/stranica'} <= set(stroki_yunita)
    assert 'ExecStartPre=-/usr/bin/git checkout -q --detach origin/main' in stroki_yunita and any(x.startswith('MemoryMax=') for x in stroki_yunita)
    args = next(x for x in stroki_yunita if x.startswith('ExecStart=')).split(' -m tools.scout.konveyer.stranica_konvejerov ')[1].split()
    vzyat = []
    monkeypatch.setattr(SK, 'sledit', vzyat.append)
    assert SK.main(args) == 0
    a = vzyat[0]
    assert a.bez_slota and a.publikovat and a.sledit == 30 and a.vyhod.endswith('T-20261212-konvejery/stranica')

    put = tmp_path / 'n.json'
    put.write_text(json.dumps(nastrojka(tmp_path)), encoding='utf-8')
    vyzovy = []
    monkeypatch.undo()
    b = SimpleNamespace(vyhod=str(tmp_path / 'out'), nastrojka=str(put), sledit=1, chasov=1, bez_szhatiya=False, publikovat=True, bez_slota=True)

    def spat(_):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        SK.sledit(b, run=lambda cmd, **k: vyzovy.append(cmd) or SimpleNamespace(returncode=0), spat=spat)
    assert vyzovy and 'tools/ops/heavy-slot.sh' not in vyzovy[0] and vyzovy[0][0] == sys.executable, vyzovy


def test_sborka_ne_prohodit_raz_za_razom_vidna_obhodu(tmp_path, monkeypatch):
    """Советник 58: сторож молча повторял неудачную сборку каждые 30 мин. После 2 подряд — ❗ в строке, которую читает обход; одна неудача — тишина."""
    schet = iter(range(100))
    monkeypatch.setattr(SK, 'otpechatok', lambda n: next(schet))                # источники «меняются» на каждой проверке — после удачной сборка тоже зовётся
    put = tmp_path / 'n.json'
    put.write_text(json.dumps(nastrojka(tmp_path)), encoding='utf-8')
    out = tmp_path / 'out'
    out.mkdir()
    stranica = out / 'index.html'
    stranica.write_text('<div>Из списка: к1 5/75 · годен 2</div>\n<div>Из списка: к2 7/75 · годен 1</div>\n', encoding='utf-8')
    os.utime(stranica, (1000, 1000))

    def progon(kody):
        kody = list(kody)

        def spat(_):
            if not kody:
                raise KeyboardInterrupt

        b = SimpleNamespace(vyhod=str(out), nastrojka=str(put), sledit=1, chasov=1, bez_szhatiya=False, publikovat=True, bez_slota=True)
        with pytest.raises(KeyboardInterrupt):
            SK.sledit(b, run=lambda cmd, **k: SimpleNamespace(returncode=kody.pop(0)), spat=spat)
        return stranica.read_text(encoding='utf-8')

    assert '❗' not in progon([1])
    tekst = progon([1, 1, 1])
    assert tekst.count('сборка страницы не проходит 3 раз подряд') == 1 and tekst.count('❗') == 1, tekst
    assert re.findall(r'Из списка: (к\d+ [^<\n]+)</div>', tekst)[0].startswith('к1 5/75 · годен 2 · ❗ сборка')   # тем же образцом, что у обхода
    assert os.path.getmtime(stranica) == 1000                                                                     # «страница старая» обход видит по-прежнему
    stranica.write_text('<div>Из списка: к1 5/75 · годен 2</div>\n', encoding='utf-8')
    assert '❗' not in progon([1, 0, 1])                                                                             # удачная сборка сбрасывает счёт


def test_zabytyj_brak_viden_v_stroke_konvejera(tmp_path):
    """Директор 14.12 (TG 2671): 42 бракованных товара не попали в переделку, и это было видно только как «брак». Здесь товар забыт нарочно."""
    cvet = [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'ne_proshla', 'брак: цвет — часть вне мерки: Door (ΔL -6.1, ΔE 6.5)')]
    pasport(tmp_path / 'p', BRAK, cvet, 'ne_gotovo')
    tovary = {}
    SK.iz_pasportov(tovary, [str(tmp_path / 'p')], {}, SK.Otpechatki({}))
    schet = lambda st: SK.schet_spiska([BRAK], tovary, statusy=st)  # noqa: E731
    s = schet({})
    assert s['zabyto'] == 1 and 'pereschet_chastej' in s['zabytye'][BRAK], s
    assert '❗ брак без переделки и без причины: 1' in SK.stroka_scheta('k5', s, 1)
    assert schet({BRAK: {'status': 'v_ocheredi', 'popytok': 0}})['zabyto'] == 0
    assert schet({BRAK: {'status': 'v_ocheredi', 'popytok': 1}})['zabyto'] == 1                 # попытка прошла — прежняя очередь не в счёт
    assert schet({BRAK: {'status': 'derzhim', 'pochemu': 'полка'}})['zabyto'] == 1              # «держим» без того, чьё слово
    assert schet({BRAK: {'status': 'derzhim', 'kto': 'директор'}})['zabyto'] == 0
    assert schet({BRAK: {'status': 'nechem', 'pochemu': 'способ исчерпан'}})['zabyto'] == 0


def test_nechem_vyvoditsya_samo_a_brak_glazom_trebuet_stroki(tmp_path):
    popytki = [{'prichina': PV.tekst_popytki('cvet', 'cvet', r, f'x{i}', 0.0, 'проба')} for i, r in enumerate(('pereschet_chastej', 'zerno_tekstury'))]
    cvet = [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'ne_proshla', 'брак: цвет — часть вне мерки: Door (ΔL -6.1, ΔE 6.5)')]
    pasport(tmp_path / 'p', BRAK, cvet, 'ne_gotovo', popytki=popytki)                        # оба рычага цвета уже пробовали
    pasport(tmp_path / 'p', GOD, GOTOVO, 'gotovo')                                            # программа годен, человек посмотрел и забраковал
    tovary = {}
    SK.iz_pasportov(tovary, [str(tmp_path / 'p')], {}, SK.Otpechatki({}))
    s = SK.schet_spiska([BRAK, GOD], tovary, vidy={GOD: 'brak'})
    assert list(s['zabytye']) == [GOD] and 'глазом' in s['zabytye'][GOD], s


def test_ischerpavshij_peredelki_ne_zabytyj(tmp_path):
    n = nastrojka(tmp_path)
    (tmp_path / 'spisok.txt').write_text(BRAK + '\n', encoding='utf-8')
    n.update(spisok=str(tmp_path / 'spisok.txt'))
    popytki = [{'prichina': PV.tekst_popytki('forma', 'dyra', 'povtor_koda', f'x{i}', 0.0, 'проба')} for i in range(3)]
    pasport(tmp_path / 'progon-2', BRAK, FORMA_BRAK, 'ne_gotovo', popytki=popytki, t=1_600_000_000)   # переделки — в соседней папке
    s = sobrat(n, tmp_path)[0]['k1']['iz_spiska']
    assert (s['okonchatelno'], s['zabyto']) == (1, 0), s


def test_u_okonchatelnogo_braka_vidna_prichina(tmp_path):
    """Директор 14.12 (otvet-62): «брак окончательный» без причины последнего отказа не читается."""
    n = nastrojka(tmp_path)
    (tmp_path / 'spisok.txt').write_text(BRAK + '\n' + GOD + '\n', encoding='utf-8')
    n.update(spisok=str(tmp_path / 'spisok.txt'))
    popytki = [{'prichina': PV.tekst_popytki('forma', 'dyra', 'povtor_koda', f'x{i}', 0.0, 'проба')} for i in range(3)]
    for nomer in (BRAK, GOD):
        pasport(tmp_path / 'progon-2', nomer, FORMA_BRAK, 'ne_gotovo', popytki=popytki, t=1_600_000_000)
    html = sobrat(n, tmp_path)[1]
    brak = ryad(html.split('<section data-k=k1>')[1], BRAK)
    assert 'Брак окончательный (переделок 3): ' in brak and brak.split('Брак окончательный (переделок 3): ')[1].split('</div>')[0].strip(), brak
    assert 'Брак окончательный' not in ryad(html.split('<section data-k=k1>')[1], GOD)                # годный в этом конвейере — не брак


def test_fajl_statusov_chitaetsya_stranicej_i_budit_storozha(tmp_path):
    n = nastrojka(tmp_path)
    (tmp_path / 'spisok.txt').write_text(BRAK + '\n', encoding='utf-8')
    n.update(spisok=str(tmp_path / 'spisok.txt'), schet_papka=str(tmp_path / 'schet'), peredelka_status=[str(tmp_path / 'status.jsonl')])
    itog, html = sobrat(n, tmp_path)
    assert itog['k1']['iz_spiska']['zabyto'] == 1 and '❗ брак без переделки и без причины: 1' in html
    assert (tmp_path / 'schet' / 'zabyto-k1.txt').read_text(encoding='utf-8').startswith(BRAK + '\t')
    do = SK.otpechatok(n)
    stroki(tmp_path / 'status.jsonl', {'konv': 'k1', 'nomer': BRAK, 'status': 'v_ocheredi', 'popytok': 0})
    assert SK.otpechatok(n) != do
    assert sobrat(n, tmp_path)[0]['k1']['iz_spiska']['zabyto'] == 0


def test_nastrojka_v_repozitorii_chitaetsya():
    with open(SK.NASTROJKA, encoding='utf-8') as f:
        n = json.load(f)
    assert [k['klyuch'] for k in n['konvejery']] == ['k1', 'k2', 'k3', 'k4', 'k5', 'k51', 'k6'] and n['sayt']['papka'].startswith('/opt/remlab/test/')


def test_k3_chitaet_papku_peredelki_formy():
    """Без неё три товара с отклонённой формой выглядели на странице как «ещё не запускали» (15.12)."""
    with open(SK.NASTROJKA, encoding='utf-8') as f:
        k3 = next(k for k in json.load(f)['konvejery'] if k['klyuch'] == 'k3')
    assert '~/remlab-logs/konveyer-75/k3-75-formy-peredelka' in k3['progony']
    assert '~/remlab-logs/konveyer-75/k3g' in k3['progony']          # четыре готовых (зеркала, картины) были видны только там


@pytest.mark.parametrize('prichina', ['не дошёл: gen — потолок денег: потрачено 14 из 14 долл.', 'не дошёл: gen — машина не поднялась'])
def test_korobka_nedoshedshego_na_proverke_a_ne_brak(tmp_path, prichina):
    """Совет 318 P2: товар не дошёл из-за потолка или машины — коробка из паспорта «на проверке»: брака модели тут нет, её не было."""
    n = nastrojka(tmp_path)
    papka = tmp_path / 'progon-1' / BEZ.replace(':', '_')
    (papka / 'kodom').mkdir(parents=True, exist_ok=True)
    (papka / 'kodom' / 'zapas.glb').write_bytes((tmp_path / 'progon-1' / GOD.replace(':', '_') / 'glb_syroy.glb').read_bytes())
    d = json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))
    d['zapas'] = {'fayl': 'kodom/zapas.glb', 'pochemu': prichina, 'sha': 'x', 'razmery_sm': [80, 90, 40]}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    tovary = {}
    SK.iz_pasportov(tovary, [str(tmp_path / 'progon-1')], {}, SK.Otpechatki({}))
    vidimye = SK.pokazat(tovary[BEZ])
    assert vidimye[-1]['zapas'] and SK.vid_tovara(vidimye) == 'proverka' and SK.SLOVA[vidimye[-1]['vid']] == 'НА ПРОВЕРКЕ'


@pytest.mark.parametrize('zadanie,slova', [('{svoj}', 'отказ ComfyUI'), ('112923_649887378626656061', 'сбое другого товара')])
def test_otkaz_comfyui_prostymi_slovami(zadanie, slova):
    pr = 'Не дошёл: gen — other: форма не получена — задание ' + zadanie.format(svoj=BEZ.replace(':', '_')) + '-1024-42-0-tex: RuntimeError: ComfyUI: [{"prompt_id"'
    po = SK.otkaz_slovami(pr, BEZ)
    assert slova in po and 'prompt_id' not in po
    assert SK.otkaz_slovami('Не дошёл: put — нет фото', BEZ) == 'Не дошёл: put — нет фото'


def test_korobka_ne_schitaetsya_modelyu():
    t = SK.pustoj_tovar()
    t['versii'] = {'a': {'sha': 'a', 'vid': '?', 'src': '/p/kodom/zapas.glb', 'odobrena': False, 'kogda': 1.0, 'zapas': True}}
    s = SK.schet_spiska(['1'], {'1': t})
    assert (s['modelej'], s['proverka'], s['ne_doshel']) == (0, 0, 1) and SK.korobka(SK.pokazat(t))


@pytest.mark.parametrize('status,prichina,stoit', [
    ('ne_provereno', 'потолок денег: потрачено 0.296 из 0.82 долл., шагу нужно ≈ 0.02 (+ 0.52 отложено на пачку)', 1),
    ('ne_provereno', 'нет меток частей — цвет не правился', 0),
    ('proshla', '', 0),
])
def test_schet_vidno_chto_stoit_na_potolke_deneg(status, prichina, stoit):
    '''13.12 (к4): 21 товар тихо ждал из-за потолка папки — в schet.txt этого не было видно.'''
    t = SK.pustoj_tovar()
    t['pasport'] = {'shagi': [{'imya': 'gen', 'status': 'proshla', 'prichina': ''}, {'imya': 'chasti', 'status': status, 'prichina': prichina}]}
    s = SK.schet_spiska(['1', '2'], {'1': t})                     # второго в этом конвейере ещё не запускали
    assert s['potolok'] == stoit
    assert ('❗ стоит: потолок папки 1' in SK.stroka_scheta('k4', s, 2)) == bool(stoit)


@pytest.mark.parametrize('shagi,shag', [
    ([('forma', 'proshla', ''), ('chasti', 'ne_provereno', 'нет входа от предыдущих шагов: glb_forma')], 'chasti'),
    ([('forma', 'proshla', ''), ('chasti', 'ne_provereno', 'нужна машина (--suho): шаг не вызывался')], 'chasti'),
    ([('forma', 'proshla', '')], 'следующий'),
    ([('forma', 'proshla', ''), ('chasti', 'ne_primenyaetsya', ''), ('cvet', 'proshla', '')], ''),
    ([('forma', 'proshla', ''), ('chasti', 'ne_provereno', 'цвет не по частям: PartLLM не отдал метки (rc=2)')], ''),
    ([('forma', 'ne_proshla', 'dyra'), ('chasti', 'ne_provereno', 'нет входа от предыдущих шагов: glb_forma')], ''),
])
def test_forma_proshla_a_dalshe_ne_nachato(shagi, shag):
    assert SK.stoit_posle_formy({'shagi': [{'imya': i, 'status': s, 'prichina': p} for i, s, p in shagi]}) == shag


def test_prostoj_posle_formy_viden_v_schete_cherez_chas(tmp_path):
    '''Директор 14.12: пятый конвейер 10 часов стоял с 9 товарами незаметно.'''
    stoyashchij = [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('chasti', 'ne_provereno', 'нет входа от предыдущих шагов: glb_forma')]
    pasport(tmp_path / 'p', BRAK, stoyashchij, 'ne_provereno', t=time.time() - 2 * SK.ZASTRYAL_S)
    svezhij = pasport(tmp_path / 'p', GOD, stoyashchij, 'ne_provereno', t=time.time() - 60)
    tovary = {}
    SK.iz_pasportov(tovary, [str(tmp_path / 'p')], {}, SK.Otpechatki({}))
    s = SK.schet_spiska([BRAK, GOD], tovary)
    assert s['stoit'] == 1 and 'форма прошла, следующий шаг не начат больше часа: 1' in SK.stroka_scheta('k5', s, 2)
    n = {'konvejery': [{'klyuch': 'k5', 'progony': [str(tmp_path / 'p')]}]}
    do = SK.otpechatok(n)
    os.utime(svezhij / 'pasport.json', (time.time() - 2 * SK.ZASTRYAL_S,) * 2)
    posle = SK.otpechatok(n)
    assert (do[-1][1], posle[-1][1]) == (1, 2)                                 # сторож пересоберёт страницу, хотя прогонов не было


def test_peredelka_ne_zaslonyaet_godnuyu(tmp_path):
    '''Директор 13.12: новая модель не прошла, прежняя была «годен» — на странице остаётся прежняя (по метке, не по времени).'''
    n = nastrojka(tmp_path)
    staraya = modeli_ryada(ryad(sobrat(n, tmp_path)[1], GOD))
    pasport(tmp_path / 'progon-2', GOD, [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'ne_proshla', 'ΔE 5.1')], 'ne_gotovo', glb=False,
            t=1_700_003_000)
    model(tmp_path / 'progon-2' / GOD.replace(':', '_') / 'glb_syroy.glb', 'novaya huzhe', 1_700_003_000)
    r = ryad(sobrat(n, tmp_path)[1], GOD)
    assert modeli_ryada(r) == staraya and 'Цвет не как на фото' not in r, r


@pytest.mark.parametrize('forma, vyhod, godna', [
    ('ne_provereno', {}, False), ('ne_proshla', {}, False), ('ne_proshla', {'glb_forma': 'glb_forma.glb'}, True), ('proshla', {}, True),
    ('ne_primenyaetsya', {}, True)])
def test_godna_tolko_s_razmerom_i_povorotom(tmp_path, forma, vyhod, godna):
    """Решение человека «годен» не делает годной сырую сетку: шаг forma не поставил модель — «на проверке», причина названа."""
    k1 = tmp_path / 'progon-1'
    papka = pasport(k1, GOD, [('gen', 'proshla', ''), ('forma', forma, ''), ('cvet', 'proshla', '')], 'ne_gotovo')
    d = json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))
    d['shagi'][1]['vyhod'] = vyhod
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD, 'itog': 'годен', 'kto': 'директор', 'glb': str(papka / 'glb_syroy.glb')})
    k = {'klyuch': 'k1', 'progony': [str(tmp_path / 'progon-*')], 'itogi': [str(tmp_path / 'itogi.jsonl')]}
    (tmp_path / 'out').mkdir()
    tovary = SK.tovary_konvejera(k, {}, SK.Otpechatki({}), {}, {}, str(tmp_path / 'out'))
    v, = tovary[GOD]['versii'].values()
    assert (v['vid'] == 'ok', v['odobrena']) == (True, godna), v       # непоставленная с «годен»: вид «ждёт глаза», одобрения нет
    assert godna or (v['pochemu'] == SK.NE_POSTAVLEN and SK.vid_tovara([v]) == 'zhdet_dir')


@pytest.mark.parametrize('klyuch,postavlena', [('k1', True), ('k2', False), ('k3', True), ('k4', True)])
def test_postavlennyj_pri_brake_schitaetsya_tolko_gde_konvejer_ego_berjot(tmp_path, klyuch, postavlena):
    """Приёмка 331: к2 пишет `glb_postavlen` при браке формы, но дальше красит сырую — её нельзя показывать поставленной (случай «столы 0,95 м вместо 2 м»)."""
    progon = tmp_path / 'progon-1'
    pasport(progon, BRAK, [('forma', 'ne_proshla', 'пропорции')], 'ne_proshla')
    papka = progon / BRAK.replace(':', '_')
    model(papka / 'glb_syroy.glb', 'syraya', 1_700_000_000)
    model(papka / 'glb_postavlen.glb', 'postavlennaya', 1_700_000_100)
    d = json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))
    d['shagi'][0]['vyhod'] = {'glb_postavlen': ['glb_postavlen.glb', SK.K.sha_fayla(str(papka / 'glb_postavlen.glb'))]}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    assert SK.beret_postavlennuyu(klyuch) is postavlena
    tovary = SK.tovary_konvejera({'klyuch': klyuch, 'progony': [str(progon)]}, {}, SK.Otpechatki({}), {}, {}, str(tmp_path / 'out'))
    (v,) = tovary[BRAK]['versii'].values()
    assert v['postavlena'] is postavlena and bool(v.get('poza_formy')) is postavlena, v
    assert (SK.NET_POSTANOVKI in v['pochemu']) is not postavlena, v['pochemu']


def test_syraya_model_s_pometkoj_a_korobka_nazvana_korobkoj(tmp_path):
    t = SK.pustoj_tovar()
    p = tmp_path / 'glb_syroy.glb'
    p.write_bytes(b'x')
    v = SK.versiya(t, str(p), 'a' * 12)
    v.update(vid='?', pochemu='Без размера и поворота.', gruppa='forma', iz_pasporta=True, postavlena=False, pokaz='modeli/a.glb')
    h = SK.stroka('112923:1', t, 'Стол', str(tmp_path), [], False)
    assert 'data-src="modeli/a.glb"' in h and SK.NE_POSTAVLENA in h
    v['postavlena'] = True
    assert SK.NE_POSTAVLENA not in SK.stroka('112923:1', t, 'Стол', str(tmp_path), [], False)
    v.update(zapas=True)
    r = SK.stroka('112923:1', t, 'Стол', str(tmp_path), [], False)
    assert SK.MODELI_NET in r and SK.MODELI_NET_ZNACHOK in r and 'class=mv' not in r and 'data-v="net"' in r and 'НА ПРОВЕРКЕ' not in r
    v.update(vid='brak', pochemu='Дыра в модели.')
    r = SK.stroka('112923:1', t, 'Стол', str(tmp_path), [], False)
    assert SK.MODELI_NET_ZNACHOK in r and 'class=mv' not in r and 'Брак: Дыра в модели.' in r and 'БРАК<' not in r


@pytest.mark.parametrize('syrye', [False, True])
def test_modeli_iz_pachki_generatora_syrye(tmp_path, syrye):
    """Пересмотр 13.12: файл из пачки генератора (`modeli`) без паспорта — не поставлен; у вкладки с `syrye_modeli` он не «годен» даже по слову человека."""
    put = model(tmp_path / 'paket' / (GOD.replace(':', '_') + '-kraska-42-0.glb'), 'syraya', 1_700_000_000)
    stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD, 'itog': 'годен', 'kto': 'директор', 'glb': str(put)})
    k = {'klyuch': 'k4', 'modeli': [str(tmp_path / 'paket' / '*.glb')], 'itogi': [str(tmp_path / 'itogi.jsonl')], 'syrye_modeli': syrye}
    tovary = SK.tovary_konvejera(k, {}, SK.Otpechatki({}), {}, {}, str(tmp_path / 'out'))
    v, = tovary[GOD]['versii'].values()
    assert v['odobrena'] is not syrye and SK.syraya(v) is syrye and SK.vid_tovara([v]) == ('zhdet_dir' if syrye else 'ok'), v


def _glb_kruglyj_niz(put):
    """Плоская вытянутая пластина со скруглёнными концами, повёрнутая гранями: опора по выпуклой оболочке у неё — косая грань дуги."""
    import numpy as np
    import trimesh
    ugly = np.radians(np.arange(2.0, 360.0, 11.0))
    kontur = np.c_[0.25 * np.cos(ugly), 0.25 * np.sin(ugly) + np.where(np.sin(ugly) > 0, 0.25, -0.25)]
    verh = np.vstack([np.c_[kontur, np.full(len(kontur), z)] for z in (-0.015, 0.015)])
    trimesh.PointCloud(verh).convex_hull.export(put)
    return str(put)


@pytest.mark.parametrize('v', [{'gruppa': 'zerkalo'}, {'gruppa': 'ne3d'}, {'gruppa': '', 'src': '/x/konveyer-75/kodom/1/glb_syroy.glb'}], ids=['zerkalo', 'ne3d', 'kodom'])
def test_model_kodom_ne_dovorachivaetsya(tmp_path, v):
    """Пересмотр к4 13.12: зеркало из кода стояло ровно, страница «ставила на пол» по дуге и клонила на 1,6°; прежний поворот копии снимается."""
    put = _glb_kruglyj_niz(tmp_path / 'z.glb')
    edinichnyj = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    SK.NP.postavit(put, [[0.9996, -0.0277, 0.0], [0.0277, 0.9996, 0.0], [0.0, 0.0, 1.0]])       # так копия выглядела после старой сборки
    v = dict(v, sha='s')
    SK.postavka_versii(v, put, False, put)
    assert SK._povorot_v_kopii(put) == edinichnyj and 'povorot' not in v and v['naklon'] == -1
    SK.postavka_versii(v, put, False, put)                                                      # вторая сборка ничего не меняет
    assert SK._povorot_v_kopii(put) == edinichnyj


def test_prinyataya_bez_postanovki_ne_ustupaet_brakovannoj_peredelke():
    """К1 13.12: с `syrye_modeli` принятый глазом сырой файл терял «годен», и товар показывал более позднюю переделку с дырой («брак»)."""
    obshee = {'zapas': False, 'etap': '', 'gruppa': '', 'proverka': '', 'pochemu': ''}
    t = {'versii': {'a': dict(obshee, sha='a', kogda=1, vid='ok', odobrena=True, postavlena=False),
                    'b': dict(obshee, sha='b', kogda=2, vid='brak', odobrena=False, postavlena=False)}}
    SK.bez_postanovki(t)
    vidimye = SK.pokazat(t)
    assert [v['sha'] for v in vidimye] == ['a'] and SK.vid_tovara(vidimye) == 'zhdet_dir' and vidimye[0]['pochemu'] == SK.NE_POSTAVLEN
    SK.bez_postanovki(t)                                                                    # повторный проход принятие не теряет
    assert SK.pokazat(t)[0]['sha'] == 'a'


@pytest.mark.parametrize('stroka_itoga, ok, zhdet', [(None, 0, 1), ({'itog': 'годен', 'kto': 'директор'}, 1, 0), ({'itog': 'годен'}, 0, 1),
                                                     ({'itog': 'брак', 'kto': 'директор'}, 0, 0)])
def test_goden_tolko_po_resheniyu_cheloveka(tmp_path, stroka_itoga, ok, zhdet):
    """Паспорт с итогом gotovo: «годен» даёт только строка человека; без неё и по записи программы — «ждёт глаза директора» (директор 14.12)."""
    n = nastrojka(tmp_path)
    n['spisok'] = str(tmp_path / 'spisok.txt')
    (tmp_path / 'spisok.txt').write_text(GOD + '\n', encoding='utf-8')
    n['schet_papka'] = str(tmp_path / 'schet')
    if stroka_itoga:
        smotreli = tmp_path / 'progon-1' / GOD.replace(':', '_') / 'glb_syroy.glb'              # строка человека называет модель, о которой судит
        stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD, 'glb': str(smotreli), **stroka_itoga})
    itog, html = sobrat(n, tmp_path)
    assert (itog['k1']['ok'], itog['k1']['zhdet_dir']) == (ok, zhdet), itog['k1']
    assert f'годен {ok} · ждёт глаза директора {zhdet} · брак' in (tmp_path / 'schet' / 'schet.txt').read_text(encoding='utf-8').split('\n')[0]



@pytest.mark.parametrize('syraya_vid', ['ok', 'brak'])
def test_postavlennaya_glavnee_syroj_a_syraya_tolko_kogda_postavlennoj_net(syraya_vid):
    """Директор 14.12: сырой файл, принятый глазом 12.12, заслонял поставленную переделку с браком — владелец видел «криво»."""
    obshee = {'zapas': False, 'etap': '', 'gruppa': '', 'proverka': '', 'pochemu': ''}
    syraya = dict(obshee, sha='a', kogda=2, vid=syraya_vid, odobrena=syraya_vid == 'ok', postavlena=False)
    postavlennaya = dict(obshee, sha='b', kogda=1, vid='brak', odobrena=False, postavlena=True)
    t = {'versii': {'a': syraya, 'b': postavlennaya}}
    SK.bez_postanovki(t)
    vidimye = SK.pokazat(t)
    assert [v['sha'] for v in vidimye] == ['b'] and SK.vid_tovara(vidimye) == 'brak'
    del t['versii']['b']
    vidimye = SK.pokazat(t)
    assert [v['sha'] for v in vidimye] == ['a']
    assert SK.vid_tovara(vidimye) == ('zhdet_dir' if syraya_vid == 'ok' else 'brak')


@pytest.mark.parametrize('po_chemu,odobrena', [('syroj', False), ('postavlennoj', True)])
@pytest.mark.parametrize('status', ['gotovo', 'ne_gotovo'])
def test_goden_po_syroj_setke_ne_perehodit_na_postavlennuyu(tmp_path, po_chemu, odobrena, status):
    """«Годен» по отпечатку сырой сетки не засчитывается, когда на странице уже поставленная копия; по отпечатку поставленной — засчитывается."""
    k1 = tmp_path / 'progon-1'
    papka = pasport(k1, GOD, [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('cvet', 'proshla', '')], status)
    model(papka / 'glb_forma.glb', 'postavlennaya', 1_700_000_100)
    d = json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))
    d['shagi'][1]['vyhod'] = {'glb_forma': ['glb_forma.glb', SK.K.sha_fayla(str(papka / 'glb_forma.glb'))]}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    fajl = papka / ('glb_syroy.glb' if po_chemu == 'syroj' else 'glb_forma.glb')
    stroki(tmp_path / 'itogi.jsonl', {'nomer': GOD, 'itog': 'годен', 'kto': 'директор', 'sha_glb': SK.K.sha_fayla(str(fajl))[:12]})
    k = {'klyuch': 'k1', 'progony': [str(tmp_path / 'progon-*')], 'itogi': [str(tmp_path / 'itogi.jsonl')]}
    (tmp_path / 'out').mkdir()
    tovary = SK.tovary_konvejera(k, {}, SK.Otpechatki({}), {}, {}, str(tmp_path / 'out'))
    v, = tovary[GOD]['versii'].values()
    assert v['odobrena'] is odobrena, v
    assert (SK.GODEN_PO_SYROJ in v['pochemu']) is not odobrena, v['pochemu']
    if not odobrena:
        assert SK.vid_tovara(SK.pokazat(tovary[GOD])) == ('zhdet_dir' if status == 'gotovo' else 'proverka')


def test_otklonennaya_forma_bez_dvojnoj_pristavki(tmp_path):
    t = SK.pustoj_tovar()
    p = tmp_path / 'glb_syroy.glb'
    p.write_bytes(b'x')
    v = SK.versiya(t, str(p), 'a' * 12)
    v.update(vid='brak', pochemu='Форма отклонена: не совпала с фото — не красили.', gruppa='forma', iz_pasporta=True, pokaz='modeli/a.glb')
    h = SK.stroka('112923:1', t, 'Стол', str(tmp_path), [], False)
    assert 'Форма отклонена: не совпала с фото' in h and 'Брак: Форма отклонена' not in h


@pytest.mark.parametrize('svoyo,chuzhie,schet', [
    (None, ['годен'], (1, 0)),                       # решение из соседнего конвейера о том же файле действует
    ('брак', ['годен'], (0, 1)),                     # своё главнее чужого
    ('годен', ['брак'], (1, 0)),
    (None, ['годен', 'брак'], (0, 1)),               # чужие спорят — строже
])
def test_reshenie_o_tom_zhe_fajle_iz_drugogo_konvejera(tmp_path, svoyo, chuzhie, schet):
    """Директор 14.12: ковёр кодом один и тот же в к1, к3, к4; «годен» записан у соседа, а здесь висело «ждёт глаза»."""
    konvejery = []
    for i, itog in enumerate([svoyo, *chuzhie]):
        put = model(tmp_path / f'p{i}' / (GOD.replace(':', '_') + '-tex') / 'm.glb', 'kovyor', 1_700_000_000)
        spisok = tmp_path / f'itogi{i}.jsonl'
        if itog:
            stroki(spisok, {'nomer': GOD, 'itog': itog, 'kto': 'директор', 'sha_glb': SK.K.sha_fayla(str(put))[:12]})
        konvejery.append({'klyuch': f'k{i + 1}', 'nazvanie': f'Конвейер {i + 1}', 'modeli': [str(tmp_path / f'p{i}' / '**' / '*.glb')], 'itogi': [str(spisok)]})
    n = {'sayt': {'host': 'h', 'papka': '/p', 'url': 'u'}, 'konvejery': konvejery}
    itog, _ = sobrat(n, tmp_path)
    assert (itog['k1']['ok'], itog['k1']['brak']) == schet, itog['k1']


def test_arhiv_papok_s_prichinoj_i_ne_v_progony():
    """Разобранные папки прогонов (директор 15.12) лежат на месте и записаны в `arhiv` конвейера: с причиной, и страница их не читает."""
    with open(SK.NASTROJKA, encoding='utf-8') as f:
        n = json.load(f)
    chitaet = {m for k in n['konvejery'] for m in k.get('progony') or []}
    arhiv = [a for k in n['konvejery'] for a in k.get('arhiv') or []]
    assert len(arhiv) >= 8
    for a in arhiv:
        assert a['papka'].startswith('~/remlab-logs/konveyer-75/') and a['prichina'].strip(), a
        assert not any(fnmatch.fnmatch(a['papka'], m) for m in chitaet), a
        time.strptime(a['do'], '%Y-%m-%d %H:%M')                        # без даты разбора запись не действует


def test_stroka_sosednego_konvejera_v_obshchem_fajle_ne_perebivaet_reshenie(tmp_path, capsys):
    """14.12: один файл решений у двух конвейеров — ключ строки «конвейер + товар (+ модель)»."""
    n = nastrojka(tmp_path)
    pasport(tmp_path / 'progon-2', BRAK, GOTOVO, 'gotovo', t=1_700_000_500)
    syraya2 = model(tmp_path / 'progon-2' / BRAK.replace(':', '_') / 'glb_syroy.glb', 'drugaya', 1_700_000_500)
    obshchij = str(tmp_path / 'obshchij.jsonl')
    n['konvejery'][0].update(progony=[str(tmp_path / 'progon-1')], itogi=[obshchij])
    n['konvejery'][1].update(modeli=[], progony=[str(tmp_path / 'progon-2')], itogi=[obshchij])
    stroki(tmp_path / 'obshchij.jsonl',
           {'nomer': BRAK, 'k': 'k2', 'itog': 'годен', 'pochemu': 'принял второй', 'kto': 'директор', 'sha_glb': SK.K.sha_fayla(str(syraya2))[:12]},
           {'nomer': GOD, 'itog': 'брак', 'pochemu': 'ничья строка', 'kto': 'директор'})
    html = sobrat(n, tmp_path)[1]
    k1, k2 = (html.split(f'<section data-k={k}>')[1].split('</section>')[0] for k in ('k1', 'k2'))
    assert 'БРАК' in ryad(k1, BRAK) and 'В модели дыра' in ryad(k1, BRAK) and SK.PREZHNYAYA not in ryad(k1, BRAK), ryad(k1, BRAK)
    assert 'ГОДЕН' in ryad(k2, BRAK) and 'принял второй' in ryad(k2, BRAK), ryad(k2, BRAK)
    assert 'ничья строка' not in html and 'строк без «k» в общем файле решений — 1' in capsys.readouterr().out


def test_glaz261_obshchij_fajl_stroka_soseda_ne_snimaet_brak_u_k1(tmp_path, capsys):
    """Как в konvejery.json: один файл решений (glaz261) подключён к двум конвейерам записью {"fajly", "kogda"} (реально — к1 и к3;
    пара k1/k2 — потому что у к3 свой набор обязательных шагов, а отбор по «k» от пары не зависит).
    Строка «k2: годен» не снимает «брак» у модели k1 того же товара; строка без «k» из общего файла не берётся ни тем, ни другим (14.12)."""
    n = nastrojka(tmp_path)
    pasport(tmp_path / 'progon-2', BRAK, GOTOVO, 'gotovo', t=1_700_000_500)
    syraya2 = model(tmp_path / 'progon-2' / BRAK.replace(':', '_') / 'glb_syroy.glb', 'drugaya', 1_700_000_500)
    istochnik = {'fajly': str(tmp_path / 'glaz261.jsonl'), 'kogda': '2026-12-14 15:47'}
    n['konvejery'][0].update(progony=[str(tmp_path / 'progon-1')], itogi=[istochnik])
    n['konvejery'][1].update(modeli=[], progony=[str(tmp_path / 'progon-2')], itogi=[istochnik])
    stroki(tmp_path / 'glaz261.jsonl',
           {'nomer': BRAK, 'k': 'k2', 'itog': 'годен', 'pochemu': 'принял второй', 'kto': 'директор', 'sha_glb': SK.K.sha_fayla(str(syraya2))[:12]},
           {'nomer': GOD, 'itog': 'брак', 'pochemu': 'ничья строка', 'kto': 'директор'})
    html = sobrat(n, tmp_path)[1]
    k1, k2 = (html.split(f'<section data-k={k}>')[1].split('</section>')[0] for k in ('k1', 'k2'))
    assert 'БРАК' in ryad(k1, BRAK) and 'В модели дыра' in ryad(k1, BRAK) and SK.PREZHNYAYA not in ryad(k1, BRAK), ryad(k1, BRAK)
    assert 'ГОДЕН' in ryad(k2, BRAK) and 'принял второй' in ryad(k2, BRAK), ryad(k2, BRAK)
    assert 'ничья строка' not in html and 'строк без «k» в общем файле решений — 1' in capsys.readouterr().out


def test_kogda_istochnika_dopisyvaetsya_v_tu_zhe_stroku_tolko_svoemu_konvejeru(tmp_path):
    """`kogda` у источника {"fajly", "kogda"} дописывается в строку с отпечатком модели (sha_glb), где времени нет, — и только в строки своего конвейера:
    своё время строки остаётся, строка без отпечатка не меняется, строка соседа до конвейера не доходит."""
    obshchij = tmp_path / 'glaz261.jsonl'
    stroki(obshchij,
           {'nomer': '1:2', 'k': 'k1', 'itog': 'годен', 'sha_glb': 'a' * 12},
           {'nomer': '1:3', 'k': 'k1', 'itog': 'годен', 'sha_glb': 'b' * 12, 'kogda': '2026-12-15 01:00'},
           {'nomer': '1:4', 'k': 'k1', 'itog': 'годен'},
           {'nomer': '1:5', 'k': 'k3', 'itog': 'годен', 'sha_glb': 'c' * 12})
    n = SK.pometit_obshchie({'konvejery': [{'klyuch': k, 'itogi': [{'fajly': str(obshchij), 'kogda': '2026-12-14 15:47'}]} for k in ('k1', 'k3')]})
    k1, k3 = n['konvejery']
    assert {z['nomer']: z.get('kogda') for z, _ in SK.stroki_itogov(k1)} == {'1:2': '2026-12-14 15:47', '1:3': '2026-12-15 01:00', '1:4': None}
    assert {z['nomer']: z.get('kogda') for z, _ in SK.stroki_itogov(k3)} == {'1:5': '2026-12-14 15:47'}


def test_prosmotr_3d_ne_molchit_pri_sboe_i_ne_obryvaet_zagruzku():
    """16.12, владелец TG 6178–6181 «модели не грузит»: сбой сети/WebGL не должен молча оставлять «загружается…» вечно, а уход модели с экрана — обрывать
    её загрузку (кэш выкладки no-store: каждая перезагрузка 3–5 МБ с нуля)."""
    js = SK.JS
    assert 'addEventListener("error"' in js and 'скачать модель' in js        # ошибка загрузки — видимая надпись и ссылка на файл
    assert "if(!gl)" not in js and "experimental-webgl" in js              # WebGL заранее не отбираем: решает model-viewer, проверка — только справка в надписи (TG 6216)
    assert 'e.isIntersecting?on(e.target):off(e.target)' not in js            # уход с экрана больше не рвёт загрузку
    assert 'alive.length>8' in js                                             # но живых просмотрщиков (контекстов WebGL) не больше 8


def test_prosmotr_3d_zapasnoj_pokaz_cherez_15_s():
    """16.12, владелец TG 6206 (Chrome, серые пустые поля): не загрузилось за 15 с или ошибка — фото товара и причина словами; распаковщик моделей — свой файл
    рядом со страницей (не только cdn.jsdelivr.net); проверки причины не зависают (таймаут 4 с)."""
    js = SK.JS
    assert 'function rezerv(' in js and 'за 15 с не загрузилось' in js and ',15000)' in js
    assert '.foto img' in js and 'скачать .glb' in js                               # фото и ссылка вместо серого поля
    assert 'meshopt_decoder.js' in js and 'AbortSignal.timeout(4000)' in js


NOVYJ, STARYJ = '112923:6666666666666666', '112923:7777777777777777'
S_PROEKCIEJ = [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('proekciya', 'proshla', ''), ('cvet', 'proshla', '')]
BEZ_PROEKCII = [('gen', 'proshla', ''), ('forma', 'proshla', ''), ('proekciya', 'ne_primenyaetsya', 'проекция фото выключена'), ('cvet', 'proshla', '')]


def nastrojka_k51(tmp_path):
    pachka = tmp_path / 'k5-novaya'
    pasport(pachka, NOVYJ, S_PROEKCIEJ, 'gotovo')
    pasport(pachka, STARYJ, BEZ_PROEKCII, 'gotovo')
    obshchee = {'dorogi': ['odno', 'kod'], 'progony': [str(tmp_path / 'k5-*')], 'modeli': [], 'itogi': []}
    return {'sayt': {'host': 'h', 'papka': '/p', 'url': 'u'}, 'konvejery': [
        {'klyuch': 'k5', 'nazvanie': 'Конвейер 5', 'proekciya': False, **obshchee},
        {'klyuch': 'k51', 'konvejer': 'k5', 'nazvanie': 'К5.1: новая покраска', 'proekciya': True, 'bez_spiska': True, **obshchee}]}


def test_k51_beret_tovary_po_pasportu_proekciya_proshla_a_k5_ostalnye(tmp_path):
    """«К5.1» (владелец TG 6371): товар попадает во вкладку сам, когда в паспорте шаг proekciya прошёл; прежняя покраска остаётся в «К5». По паспорту, не по имени папки."""
    itog, html = sobrat(nastrojka_k51(tmp_path), tmp_path)
    assert itog['k51']['всего'] == 1 and itog['k5']['всего'] == 1, itog
    assert 'data-k=k51>К5.1: новая покраска (' in html and 'data-k=k5>Конвейер 5 (' in html
    assert html.count(f'data-n="{NOVYJ}"') == 1 and html.count(f'data-n="{STARYJ}"') == 1       # каждый товар — ровно в одной вкладке


def test_k51_novyj_pasport_perevodit_tovar_iz_k5_v_k51_a_starye_ostayutsya_v_k5(tmp_path):
    """Пачка пересчитала товар с проекцией: свежий паспорт — в «К5.1», прежний (без проекции) остаётся в «К5» для сравнения; страница пересобирается сама после пачки."""
    n = nastrojka_k51(tmp_path)
    sobrat(n, tmp_path)
    pasport(tmp_path / 'k5-novaya2', STARYJ, S_PROEKCIEJ, 'gotovo', t=1_700_001_000)
    itog, html = sobrat(n, tmp_path)
    assert itog['k51']['всего'] == 2 and itog['k5']['всего'] == 1, itog
    assert html.count(f'data-n="{STARYJ}"') == 2


def test_k51_bez_spiska_75_ne_pishet_ne_doshyol(tmp_path):
    n = nastrojka_k51(tmp_path)
    (tmp_path / 'spisok.txt').write_text(BRAK + '\n', encoding='utf-8')
    n['spisok'] = str(tmp_path / 'spisok.txt')
    itog, html = sobrat(n, tmp_path)
    assert itog['k51']['всего'] == 1 and 'iz_spiska' not in itog['k51'] and 'iz_spiska' in itog['k5']


def test_stroka_s_propavshim_fajlom_ne_saditsya_na_druguyu_model(tmp_path):
    """Z61 21.12 (тумба Дигарс к3): строка решения названа путём `glb`, а файла больше нет (папку удалили) — её не сажать на последнюю виденную
    модель товара: иначе чужой этап («Этап 1: форма») делает принятую модель промежуточной и «годен» становится «брак / не дошёл: покраски нет»."""
    n = nastrojka(tmp_path)
    r = ryad(sobrat(n, tmp_path)[1], GOD)
    sha = modeli_ryada(r)[0].rsplit('-', 1)[1].split('.')[0]
    udalennyj = str(tmp_path / 'udaleno' / 'seraya' / (GOD.replace(':', '_') + '-1024-42-0.glb'))
    stroki(tmp_path / 'itogi.jsonl',
           {'nomer': GOD, 'itog': 'не проверен', 'etap': 'Этап 1: форма (Hunyuan 2.1)', 'pochemu': 'Серая форма, покраска впереди.', 'glb': udalennyj},
           {'nomer': GOD, 'itog': 'годен', 'pochemu': 'как на фото', 'kto': 'директор', 'sha_glb': sha},
           {'nomer': GOD, 'itog': 'брак', 'pochemu': 'о прежней модели', 'kto': 'директор', 'glb': udalennyj})
    itog, html = sobrat(n, tmp_path)
    r = ryad(html, GOD)
    assert 'ГОДЕН' in r and 'как на фото' in r and 'покраски нет' not in r and 'о прежней модели' not in r, r
    assert itog['k1']['ok'] == 1, itog
    itog, html = sobrat(n, tmp_path)                                              # и при следующей сборке (память страницы не держит чужую привязку)
    assert 'ГОДЕН' in ryad(html, GOD) and itog['k1']['ok'] == 1, ryad(html, GOD)
