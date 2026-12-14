"""Ковры на странице конвейеров (директор 14.12): в 3D их не делаем — с размером плоскость с фото, без размера пометка «ждёт размера», не «не дошёл»."""
import json
import os

import pytest

SK = pytest.importorskip('tools.scout.konveyer.stranica_konvejerov')

N = '1:2'


def _pasport(progon, prichina, razmery=None, zapas=True):
    papka = progon / N.replace(':', '_')
    (papka / 'kodom').mkdir(parents=True)
    (papka / 'kodom' / 'zapas.glb').write_text('korobka')
    d = {'nomer': N, 'vhod': {'razmery': razmery} if razmery else {}, 'itog': {'status': 'ne_gotovo', 'prichina': prichina},
         'shagi': [{'imya': 'put', 'status': 'ne_proshla', 'prichina': prichina}]}
    if zapas:
        d['zapas'] = {'fayl': 'kodom/zapas.glb', 'pochemu': 'не дошёл: нет размера', 'razmer_neizvesten': True}
    (papka / 'pasport.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')


def _tovar(progony, kart):
    tovary = {}
    SK.iz_pasportov(tovary, [str(p) for p in progony], kart, SK.Otpechatki({}))
    return tovary


@pytest.mark.parametrize('kart,prichina', [
    ({}, 'ковёр: нет размеров — плоскость по размеру не построить'),            # роли в карточке нет — её называет причина паспорта
    ({N: {'role': 'ковер'}}, 'нет размеров: шаг не запускали'),
])
def test_kover_bez_razmera_ne_nazvan_ne_doshedshim(tmp_path, kart, prichina):
    _pasport(tmp_path / 'p', prichina)
    tovary = _tovar([tmp_path / 'p'], kart)
    h = SK.stroka(N, tovary[N], 'Ковёр', str(tmp_path), [], False)
    assert SK.KOVER_BEZ_RAZMERA in h and 'дошёл' not in h
    assert SK.schet_spiska([N], tovary)['prichiny'][N] == SK.KOVER_BEZ_RAZMERA


@pytest.mark.parametrize('kart,prichina,razmery', [
    ({N: {'role': 'диван'}}, 'нет размеров: шаг не запускали', None),                              # не ковёр
    ({N: {'role': 'ковёр'}}, 'нет вырезки', None),                                                 # ковёр встал не из-за размера
    ({N: {'role': 'ковёр'}}, 'ковёр: нет размеров — плоскость по размеру не построить', {'sh': 230, 'g': 160}),   # размер есть
])
def test_pometka_tolko_kovru_bez_razmera(tmp_path, kart, prichina, razmery):
    _pasport(tmp_path / 'p', prichina, razmery)
    assert _tovar([tmp_path / 'p'], kart)[N]['pochemu'] != SK.KOVER_BEZ_RAZMERA


def test_kazhdaya_vkladka_beret_sdelannoe_kodom():
    """Ковры, зеркала и картины строит общий прогон «кодом»: вкладка без его папки показывает их «не дошедшими» (так было у к5)."""
    with open(os.path.join(SK.HERE, 'konvejery.json'), encoding='utf-8') as f:
        konvejery = json.load(f)['konvejery']
    bez = [k['klyuch'] for k in konvejery if '~/remlab-logs/konveyer-75/kodom' not in k['progony']]
    assert konvejery and not bez
