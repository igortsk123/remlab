"""Конвейер 2 (T-20261212-12, TG 5646): брак не останавливает товар, модель есть всегда, приговор пометкой. Без сети, Salad и денег."""
import os

import numpy as np
import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import povtor
from tools.scout.konveyer import shag_forma_post as FP
from tools.scout.konveyer import stranica as S
from tools.scout.konveyer import stranica_konvejerov as SK
from tools.scout.konveyer import shag_gen as G

NOMER = '112923:10588882839817258224'
HERE = os.path.dirname(os.path.abspath(__file__))
SHAGI_K2 = os.path.join(HERE, '..', 'shagi-k2.json')


def _zap(put, tekst):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return put


def test_konfig_k2_chitaetsya():
    c = R.zagruzit_konfig(SHAGI_K2)
    assert c['ostanovka_posle_otkaza'] is False and c['shagi']['forma']['modul'].endswith('shag_forma_post')
    # шага chasti (части PartLLM, З6) у к2 нет: его цвет (shag_cvet_k2) частями не пользуется — платить за них незачем; швы З15 (shvy) у к2 стоят между forma и cvet
    assert c["poryadok"] == ["put", "gen", "forma", "shvy", "cvet", "upak", "list"]


def test_posle_braka_idyom_s_predydushchim_fajlom(tmp_path):
    videl = {}

    def put(t, k):
        return K.Rezultat('proshla', vyhod={'rgba': _zap(t.novyj_put('rgba'), 'x')})

    def gen(t, k):
        return K.Rezultat('proshla', vyhod={'glb_syroy': _zap(t.novyj_put('glb_syroy'), 'syroy')})

    def forma(t, k):
        return K.Rezultat('ne_proshla', prichina='брак: dyra')                     # файла шаг не дал

    def cvet(t, k):
        with open(t.fayl('glb_forma'), encoding='utf-8') as f:
            videl['cvet'] = f.read()
        return K.ne_provereno('нет частей')

    def upak(t, k):
        with open(t.fayl('glb_cvet'), encoding='utf-8') as f:
            videl['upak'] = f.read()
        return K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), 'itog')})
    imena = ['put', 'gen', 'forma', 'cvet', 'upak']
    vhody = {'put': [], 'gen': ['rgba'], 'forma': ['glb_syroy'], 'cvet': ['glb_forma'], 'upak': ['glb_cvet']}
    cfg = {'poryadok': imena, 'obyazatelnye': imena, 'ostanovka_posle_otkaza': False, 'zamena_vhoda': R.zagruzit_konfig(SHAGI_K2)['zamena_vhoda'],
           'shagi': {i: {'modul': 'x.' + i, 'vhod': vhody[i], 'popytka': [], 'mashina': False, 'versiya': '1'} for i in imena}}
    podmena = {'put': (put, '1'), 'gen': (gen, '1'), 'forma': (forma, '1'), 'cvet': (cvet, '1'), 'upak': (upak, '1')}
    itog = R.vypolnit_tovar(NOMER, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='test'), cfg, podmena, log=lambda *a: None)
    assert videl == {'cvet': 'syroy', 'upak': 'syroy'}, itog


def test_masshtaby():
    assert FP.masshtaby([1.0, 0.5, 0.25], [200, 100, 50]) == pytest.approx([2, 2, 2])
    assert FP.masshtaby([1.0, 0.5, 0.25], [200, None, 50]) == pytest.approx([2, 2, 2])
    assert FP.masshtaby([1.0, 0.5, 0.25], None) == [1, 1, 1]


@pytest.mark.parametrize('h,polosa', [
    ({'status': 'godna', 'prichiny': []}, 'godna'),
    ({'status': 'godna', 'prichiny': [], 'glazom': ['пропорции 30 %']}, 'glazom'),
    ({'status': 'ne_provereno', 'prichiny': [], 'ne_provereno': ['низ: наклон 25°']}, 'ne_provereno'),
    ({'status': 'brak', 'prichiny': [{'kod': 'dyra', 'tekst': 'нет задней стенки'}]}, 'brak')])
def test_prigovor(h, polosa):
    p, why = FP.prigovor(h)
    assert p == polosa and bool(why) == (polosa != 'godna')


# причины трёх товаров партии к2 13.12 (из их паспортов): комод 473120 — только перекос; вешалка 532761 — дыра и лишний кусок; стол 488112 — дыра вместе с перекосом
PEREKOS = {'kod': 'perekos', 'tekst': 'форма: углы формы косые: перед–бок 86.93° (нужно 90 ± 2) (forma_pryamo.py)'}
DYRA = {'kod': 'dyra', 'tekst': 'форма: в модели провал там, где в фото предмет: кусок 0.0824 площади'}
KUSOK = {'kod': 'lishnij_kusok', 'tekst': 'форма: в модели лишнее вне силуэта фото: кусок 0.1179 площади'}


@pytest.mark.parametrize('prichiny,polosa,v_brake,na_glaz', [
    ([PEREKOS], 'glazom', [], ['perekos']),
    ([DYRA, KUSOK], 'brak', ['dyra', 'lishnij_kusok'], []),
    ([PEREKOS, DYRA], 'brak', ['dyra'], ['perekos'])])
def test_spornyj_kod_ne_brak_kak_u_konvejera_1(prichiny, polosa, v_brake, na_glaz):
    p, why = FP.prigovor({'status': 'brak', 'prichiny': prichiny})
    brak, _, glaz = why.partition('решает глаз: ')
    assert p == polosa
    assert [k for k in ('perekos', 'dyra', 'lishnij_kusok') if k + ':' in brak] == sorted(v_brake, key=['perekos', 'dyra', 'lishnij_kusok'].index)
    assert [k for k in ('perekos', 'dyra', 'lishnij_kusok') if k + ':' in glaz] == na_glaz


def test_spornyj_kod_ne_pryachet_neizmerennoe():
    p, why = FP.prigovor({'status': 'brak', 'prichiny': [PEREKOS], 'ne_provereno': ['низ: наклон 25°']})
    assert p == 'ne_provereno' and why.startswith('не проверено: низ') and 'perekos:' in why


@pytest.mark.parametrize('status', ['godna', 'brak', 'ne_provereno'])
def test_forma_daet_model_pri_lyubom_iskhode(tmp_path, monkeypatch, status):
    papka = tmp_path / 't'
    papka.mkdir()
    v = np.array([[x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)], np.float32) * (1.0, 0.5, 0.25)
    faces = [0, 1, 3, 0, 3, 2, 4, 6, 7, 4, 7, 5, 0, 4, 5, 0, 5, 1, 2, 3, 7, 2, 7, 6, 0, 2, 6, 0, 6, 4, 1, 5, 7, 1, 7, 3]
    syroy, rgba = papka / 'syroy.glb', papka / 'rgba.png'
    syroy.write_bytes(G._glb_bytes(v, faces, np.tile(np.float32([0, 0, 1]), (8, 1))))
    rgba.write_bytes(b'x')
    h = {'status': status, 'prichiny': [{'kod': 'dyra', 'tekst': 'провал'}] if status == 'brak' else [], 'ne_provereno': ['низ'] if status == 'ne_provereno' else []}
    if status != 'ne_provereno':
        h['M'] = np.eye(3)
    monkeypatch.setattr(FP.PS, 'postanovka', lambda *a, **k: h)
    monkeypatch.setattr(FP.F, 'kartochka', lambda *a: {'role': 'тумба', 'name': 'т', 'params': None, 'card_cm': [200, 100, 50], 'istochnik': 'тест'})
    monkeypatch.setattr(FP, 'proverki_formy', lambda *a: {'itog': 'ok', 'prichiny': [], 'ne_provereno': []})
    t = K.Tovar(nomer=NOMER, papka=str(papka), fayly={'glb_syroy': str(syroy), 'rgba': str(rgba)})
    rez = FP.run(t, K.Kontekst(papka_progona=str(tmp_path)))
    assert rez.status == ('proshla' if status == 'godna' else 'ne_proshla'), rez.prichina
    assert os.path.isfile(rez.vyhod['glb_forma']) and rez.chisla['gabarit_sm'] == pytest.approx([200, 100, 50], abs=0.5)


def test_proverki_formy_tolko_pometka():
    ok = {'itog': 'ok', 'prichiny': [], 'ne_provereno': []}
    ogreh = {'itog': 'огрех', 'prichiny': ['нет задней стенки'], 'ne_provereno': []}
    assert FP.s_proverkami('godna', '', ok) == ('godna', '')
    p, why = FP.s_proverkami('godna', '', ogreh)
    assert p == 'glazom' and 'нет задней стенки' in why
    p, why = FP.s_proverkami('brak', 'брак: dyra', ogreh)
    assert p == 'brak' and why.startswith('брак: dyra') and 'нет задней стенки' in why
    assert FP.proverki_formy('/net/takogo.glb', '/net/foto.png', {'role': 'тумба', 'name': 'т', 'card_cm': None}, FP.F._rules(None))['itog'] != 'ok'


def test_postanovka_slovo_brak_ne_pishet(monkeypatch):
    """Z99, директор 21.12 11:45: бракует только человек — твёрдый код постановки идёт «замечанием», полоса для переделки та же, код узнаётся переделкой."""
    monkeypatch.setattr(FP.PS, 'razdelit', lambda pr: ([p for p in pr if p['kod'] == 'dyra'], [p for p in pr if p['kod'] != 'dyra']))
    p, why = FP.prigovor({'prichiny': [{'kod': 'dyra', 'tekst': 'дыра в сиденье'}, {'kod': 'perekos', 'tekst': 'перекос 4°'}]})
    assert p == 'brak' and why.startswith('замечание: dyra') and 'брак' not in why.lower() and 'решает глаз: perekos' in why
    assert povtor.klassificirovat('forma', why, {}) == 'dyra'


def test_shagi_k2_vklyuchayut_zamenu_vhoda_i_gotovyj_glb(tmp_path):
    """Приёмка 316, п. 5: после слияний настоящий shagi-k2.json всё ещё подставляет предыдущий файл и подключает «готовый GLB без машины»."""
    from tools.scout.konveyer import shag_gen_k2 as G2
    cfg = R.zagruzit_konfig(SHAGI_K2)
    assert R.razobrat_shag('gen', cfg, None)['gotovo'] is G2.gotovo_bez_mashiny
    assert all(cfg['shagi'][i].get('pamyat_gb') for i in ('forma', 'cvet'))        # тяжёлые шаги к2 — под heavy-slot
    videl = {}

    def put(t, k):
        return K.Rezultat('proshla', vyhod={'rgba': _zap(t.novyj_put('rgba'), 'x')})

    def gen(t, k):
        return K.Rezultat('proshla', vyhod={'glb_syroy': _zap(t.novyj_put('glb_syroy'), 'syroy')})

    def bez_fajla(t, k):
        return K.Rezultat('ne_proshla', prichina='брак: dyra')

    def upak(t, k):
        with open(t.fayl('glb_cvet'), encoding='utf-8') as f:
            videl['upak'] = f.read()
        return K.Rezultat('proshla', vyhod={'glb': _zap(t.novyj_put('glb'), videl['upak'])})

    def list_(t, k):
        with open(t.fayl('glb'), encoding='utf-8') as f:
            videl['list'] = f.read()
        return K.ne_provereno('лист не рисуем')
    podmena = {i: (f, '1') for i, f in {'put': put, 'gen': gen, 'forma': bez_fajla, 'cvet': bez_fajla, 'upak': upak, 'list': list_}.items()}
    itog = R.vypolnit_tovar(NOMER, K.Kontekst(papka_progona=str(tmp_path), versiya_koda='test'), cfg, podmena, log=lambda *a: None)
    assert videl == {'upak': 'syroy', 'list': 'syroy'}, itog


def _pasport(polosa, *dalshe, itog='ne_gotovo'):
    forma = {'imya': 'forma', 'status': 'ne_proshla', 'prichina': 'что-то', 'chisla': {'polosa': polosa, 'prichiny_kody': ['dyra'] if polosa == 'brak' else []}}
    return {'itog': {'status': itog, 'prichina': ''}, 'popytki': [], 'shagi': [{'imya': 'gen', 'status': 'proshla'}, forma, *dalshe]}


@pytest.mark.parametrize('polosa,gruppa', [('glazom', 'forma_glaz'), ('ne_provereno', 'forma_glaz'), ('brak', 'forma')])
def test_stranica_brak_tolko_pri_brake_formy(polosa, gruppa):
    """Совет 318: паспорт уже прогнанной партии (статус ne_proshla) даёт верную метку без пересчёта шагов."""
    d = _pasport(polosa)
    assert S.razobrat(d)[0] == gruppa
    assert SK.sut_pasporta(NOMER, d, {}, True)[0] == ('brak' if polosa == 'brak' else '?')


def test_brak_cveta_ne_pryachetsya_za_formoj_na_glaz():
    d = _pasport('glazom', {'imya': 'cvet', 'status': 'ne_proshla', 'prichina': 'брак: цвет'})
    assert S.razobrat(d)[0] == 'cvet'


@pytest.mark.parametrize('polosa,itog', [('glazom', 'ne_provereno'), ('ne_provereno', 'ne_provereno'), ('brak', 'ne_gotovo')])
def test_itog_i_peredelka(polosa, itog):
    zap = {z['imya']: z for z in _pasport(polosa)['shagi']}
    r = K.schitat_itog(zap, ['gen', 'forma'], 'a', 'a')
    assert r['status'] == itog
    assert (povtor.pervyj_otkaz({'shagi': list(zap.values())}) is None) == (polosa != 'brak')


@pytest.mark.parametrize('imya', ['shvy', 'dozalivka', 'cvet', 'upak', 'list'])
def test_brak_pozdnego_shaga_pri_neproverennom_rannem(imya):
    """Директор 13.12: найденный брак позднего шага — брак с причиной этого шага, и пересчёт формы «годна» его не снимает."""
    d = _pasport('ne_provereno', {'imya': imya, 'status': 'ne_proshla', 'prichina': 'брак: больше нормы'})
    vid, pochemu, g = SK.sut_pasporta(NOMER, d, {}, True)
    assert vid == 'brak' and g == 'cvet' and pochemu
    v = {'vid': vid, 'pochemu': pochemu, 'gruppa': g}
    SK.novaya_proverka(v, {'itog': 'годна'})
    assert v['vid'] == 'brak' and v['pochemu'] == pochemu


@pytest.mark.parametrize('pozdnij', ['proshla', 'ne_provereno'])
def test_bez_braka_pri_neproverennom_rannem_ni_goden_ni_brak(pozdnij):
    d = _pasport('ne_provereno', {'imya': 'cvet', 'status': pozdnij, 'prichina': ''}, itog='ne_provereno')
    assert SK.sut_pasporta(NOMER, d, {}, True)[0] == '?'


def test_otkaz_vhoda_ne_brak_tovara():
    d = {'itog': {'status': 'ne_gotovo', 'prichina': ''}, 'popytki': [], 'shagi': [{'imya': 'put', 'status': 'ne_proshla', 'prichina': 'что-то на входе'}]}
    assert SK.sut_pasporta(NOMER, d, {}, True)[0] == '?'


def _versiya_iz_pasporta(d, **kw):
    vid, pochemu, g = SK.sut_pasporta(NOMER, d, {}, True)
    return {'vid': vid, 'pochemu': pochemu, 'gruppa': g, 'iz_pasporta': True, 'odobrena': False, 'proverka': '', 'sha': 'a' * 12, **kw}


CVET_BRAK = {'imya': 'cvet', 'status': 'ne_proshla', 'prichina': 'брак: цвет'}


@pytest.mark.parametrize('itog', ['не проверен', None])
def test_stroka_cheloveka_bez_resheniya_brak_ne_pryachet(itog):
    """Директор 13.12: «не проверен» и строка без `itog` — заметка; вид и причина по паспорту, и чужой версии она не портит."""
    v = _versiya_iz_pasporta(_pasport('ne_provereno', CVET_BRAK))
    prichina = v['pochemu']
    z = {'kto': 'директор', 'pochemu': 'не гнали: нет размера', **({'itog': itog} if itog else {})}
    t = {'versii': {'a': v}, 'pochemu': ''}
    SK.reshenie(t, v, z)
    SK.reshenie(t, v, z)                                      # та же строка из двух источников — заметка одна
    assert v['vid'] == 'brak' and v['proverka'] == '' and not v['odobrena']
    assert v['pochemu'] == f'{prichina.rstrip(". ")}. Заметка директора: не гнали: нет размера'
    SK.reshenie(t, None, z)
    assert not t.get('prezhnee')


def test_brak_cheloveka_glavnee_godnogo_pasporta():
    d = {'itog': {'status': 'gotovo', 'prichina': ''}, 'popytki': [], 'shagi': [{'imya': 'gen', 'status': 'proshla'}]}
    v = _versiya_iz_pasporta(d)
    assert v['vid'] == 'ok'
    SK.reshenie({'versii': {'a': v}, 'pochemu': ''}, v, {'kto': 'директор', 'itog': 'брак', 'pochemu': 'нет ножки'})
    assert (v['vid'], v['pochemu']) == ('brak', 'нет ножки')


def test_godnost_cheloveka_na_novuyu_model_ne_perenositsya():
    v = _versiya_iz_pasporta(_pasport('ne_provereno', CVET_BRAK))
    t = {'versii': {'novaya': v}, 'pochemu': ''}
    SK.reshenie(t, None, {'kto': 'директор', 'itog': 'годен'})
    assert t['prezhnee']
    SK.pometit_prezhnee(t)
    assert v['vid'] == '?'


@pytest.mark.parametrize('forma,pripiska', [
    ({'status': 'ne_provereno', 'prichina': 'форма не проверена: нет ключа'}, SK.FORMA_NE_PROVERENA),      # форму будут гнать снова
    ({'status': 'ne_provereno', 'prichina': 'глазом: оси карточки переставлены? — решает глаз'}, SK.FORMA_ZHDET_GLAZA),
    ({'status': 'ne_proshla', 'chisla': {'polosa': 'glazom'}}, SK.FORMA_ZHDET_GLAZA),
    ({'status': 'proshla'}, None)])
def test_brak_cveta_pri_nezachtennoj_forme_s_pripiskoj(forma, pripiska):
    d = {'itog': {'status': 'ne_gotovo', 'prichina': ''}, 'popytki': [],
         'shagi': [{'imya': 'gen', 'status': 'proshla'}, {'imya': 'forma', **forma}, CVET_BRAK]}
    vid, pochemu, _ = SK.sut_pasporta(NOMER, d, {}, True)
    assert vid == 'brak' and pochemu.startswith('Цвет не как на фото')
    assert [s for s in (SK.FORMA_NE_PROVERENA, SK.FORMA_ZHDET_GLAZA) if s in pochemu] == ([pripiska] if pripiska else [])


@pytest.mark.parametrize('kto', ['Директор ', ' владелец'])
def test_kto_s_probelom_ostayotsya_chelovekom(kto):
    v = _versiya_iz_pasporta(_pasport('ne_provereno', CVET_BRAK))
    SK.reshenie({'versii': {'a': v}, 'pochemu': ''}, v, {'kto': kto, 'pochemu': 'заметка'})
    assert v['pochemu'].endswith(f'. Заметка {SK.ZAMETKA_CHYA[kto.strip().lower()]}: заметка')


@pytest.mark.parametrize('prezhnee', ['годен', 'брак'])
def test_ne_proveren_otzyvaet_reshenie_cheloveka_i_vozvraschaet_pasport(prezhnee):
    v = _versiya_iz_pasporta(_pasport('ne_provereno', {'imya': 'cvet', 'status': 'ne_provereno'}, itog='ne_provereno'))
    do = (v['vid'], v['pochemu'])
    t = {'versii': {'a': v}, 'pochemu': ''}
    SK.reshenie(t, v, {'kto': 'директор', 'itog': prezhnee, 'pochemu': 'прежние слова'})
    SK.reshenie(t, v, {'kto': 'директор', 'itog': 'не проверен', 'pochemu': 'модель не поставлена'})
    assert v['vid'] == do[0] and v['proverka'] == '' and not v['odobrena']
    assert v['pochemu'] == f'{do[1].rstrip(". ")}. Заметка директора: модель не поставлена'


def test_stroka_bez_itoga_reshenie_cheloveka_ne_snimaet():
    v = _versiya_iz_pasporta(_pasport('ne_provereno', CVET_BRAK))
    t = {'versii': {'a': v}, 'pochemu': ''}
    SK.reshenie(t, v, {'kto': 'директор', 'itog': 'годен', 'pochemu': 'как на фото'})
    SK.reshenie(t, v, {'kto': 'директор', 'pochemu': 'кромка чуть неровная'})
    assert v['vid'] == 'ok' and v['pochemu'] == 'как на фото. Заметка директора: кромка чуть неровная'


@pytest.mark.parametrize('sha,vid', [('b' * 12, 'ok'), (None, 'ok'), ('a' * 12, 'brak')])
def test_ne_proveren_o_drugom_fajle_godnost_pokazannoj_ne_snimaet(sha, vid):
    """Директор 14.12: «годен» по отпечатку показанной модели; прежняя «не проверен» о сырой модели из другого списка идёт позже и только добавляет заметку."""
    v = _versiya_iz_pasporta(_pasport('ne_provereno', CVET_BRAK))
    t = {'versii': {'a': v}, 'pochemu': ''}
    SK.reshenie(t, v, {'kto': 'директор', 'itog': 'годен', 'sha_glb': 'a' * 12, 'pochemu': 'как на фото'})
    SK.reshenie(t, v, {'kto': 'директор', 'itog': 'не проверен', 'pochemu': 'волны на ровной вставке', **({'sha_glb': sha} if sha else {})})
    assert v['vid'] == vid and v['pochemu'].endswith('. Заметка директора: волны на ровной вставке')
