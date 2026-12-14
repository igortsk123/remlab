"""«Всё на страницу» (директор 13.12, TG 2683/2684): сырая покраска в позе камеры не берётся, повёрнутая копия — берётся и уступает доведённой."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
sys.path.insert(0, ROOT)

from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402

NOMER = '112923:12032785772088559221'


def fajl(put, chto, kogda):
    put.parent.mkdir(parents=True, exist_ok=True)
    put.write_bytes(b'glTF' + chto.encode() * 2000)
    os.utime(put, (kogda, kogda))
    return put


def nabor(tmp_path, monkeypatch, ok=True):
    """Запись Clore + подменный поворот (без trimesh): повёрнутый файл — сырой с припиской."""
    from tools.scout.konveyer import poza as Z
    syroe = fajl(tmp_path / 'clore' / 'out-1' / (NOMER.replace(':', '_') + '-tex.glb'), 'syroe', 1_700_000_000)
    (tmp_path / 'gotovo').mkdir()
    (tmp_path / 'gotovo' / '1.json').write_text(json.dumps({'nomer': NOMER, 'glb': str(syroe), 'forma': str(tmp_path / 'f.glb')}))

    def v_komnatu(pokr, forma, vyhod):
        if ok:
            fajl(type(tmp_path)(vyhod), 'povernutoe', 1_800_000_000)
        return {'ok': ok, 'prichina': 'оси не совмещены'}
    monkeypatch.setattr(Z, 'v_komnatu', v_komnatu)
    k = {'klyuch': 'k3', 'modeli': [str(tmp_path / 'clore' / 'out-*' / '*-tex.glb')], 'ne_brat': [str(tmp_path / 'clore' / 'out-*' / '*-tex.glb')],
         'komnata': {'zapisi': [str(tmp_path / 'gotovo' / '*.json')], 'papka': str(tmp_path / 'komnata')}}
    return k, syroe


def sobrat(tmp_path, k, byli=None):
    return SK.tovary_konvejera(k, {}, SK.Otpechatki({}), byli or {}, {}, str(tmp_path / 'out'))[NOMER]


def test_beryotsya_povernutaya_a_ne_syraya(tmp_path, monkeypatch):
    k, syroe = nabor(tmp_path, monkeypatch)
    v, = sobrat(tmp_path, k)['versii'].values()
    assert v['komnata'] and v['src'].startswith(str(tmp_path / 'komnata')) and v['pochemu'] == SK.KOMNATA_POMETKA
    assert os.path.getmtime(v['src']) == os.path.getmtime(syroe)
    SK.postavka_versii(v)
    assert v.get('povorot') is None


def test_syraya_iz_pamyati_ne_vozvrashchaetsya_i_bez_povorota_pometka(tmp_path, monkeypatch):
    k, syroe = nabor(tmp_path, monkeypatch, ok=False)
    fajl(tmp_path / 'out' / 'modeli' / 'a.glb', 'kopiya', 1_700_000_000)
    t = sobrat(tmp_path, k, {NOMER: {SK.K.sha_fayla(str(syroe))[:12]: {'fajl': 'modeli/a.glb', 'kogda': 1.0, 'vid': '?', 'pochemu': 'x', 'proverka': '', 'gruppa': '', 'odobrena': False}}})
    assert t['versii'] == {} and t['pochemu'] == SK.ZHDET_POVOROTA


def test_dovedyonnaya_novee_podmenyaet_povernutuyu(tmp_path, monkeypatch):
    k, _ = nabor(tmp_path, monkeypatch)
    t = sobrat(tmp_path, k)
    d = SK.versiya(t, str(fajl(tmp_path / 'dov' / 'glb.glb', 'dovedeno', 1_700_000_100)), 'd' * 12)
    d['gotovaya'] = d['src']
    SK.ubrat_v_poze_kamery({NOMER: t}, [], SK.Otpechatki({}))
    assert list(t['versii']) == ['d' * 12]


def test_net_zapisej_papku_ne_trogaem(tmp_path):
    """CI 13.12 (main красный): в окружении без /mnt/hdd страница к3 падала PermissionError на создании `komnata.papka`, хотя поворачивать было нечего."""
    papka = tmp_path / 'komnata'
    assert SK.povernut_v_komnatu({'zapisi': [str(tmp_path / 'net' / '*.json')], 'papka': str(papka)}) == []
    assert not papka.exists()


def test_papku_ne_sozdat_stranica_sobiraetsya(tmp_path, monkeypatch):
    k, _ = nabor(tmp_path, monkeypatch)
    (tmp_path / 'zanyato').write_text('файл на месте папки — как закрытый диск')
    k['komnata']['papka'] = str(tmp_path / 'zanyato' / 'komnata')
    t = sobrat(tmp_path, k)
    assert not t['versii'] and t['pochemu'] == SK.ZHDET_POVOROTA


DRUGOJ = '112923:4840165225423216007'


def dve_modeli(tmp_path):
    for n in (NOMER, DRUGOJ):
        fajl(tmp_path / 'm' / (n.replace(':', '_') + '-a.glb'), n, 1_700_000_000)
    return {'klyuch': 'k1', 'nazvanie': 'К1', 'modeli': [str(tmp_path / 'm' / '*.glb')]}


def karta(tmp_path, n):
    h = (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')
    return h.split(f'<div class=row data-n="{n}"', 1)[1].split('<div class=row', 1)[0]


def test_propavshij_fajl_propuskaet_odnu_kartochku(tmp_path, monkeypatch):
    """Прогон переписал папку товара посреди сборки (13.12: FileNotFoundError на glb_forma.glb ронял всю страницу)."""
    nastrojka = {'konvejery': [dve_modeli(tmp_path)]}
    bylo = SK.model_na_stranitsu

    def model_na_stranitsu(src, nomer, *a):
        if nomer == NOMER:
            raise FileNotFoundError(2, 'No such file or directory', src)
        return bylo(src, nomer, *a)
    monkeypatch.setattr(SK, 'model_na_stranitsu', model_na_stranitsu)
    SK.sobrat(nastrojka, str(tmp_path / 'out'))
    assert 'модель ещё готовится' in karta(tmp_path, NOMER) and 'data-src' not in karta(tmp_path, NOMER)
    assert 'data-src="modeli/' in karta(tmp_path, DRUGOJ)


def test_fajl_ischez_mezhdu_spiskom_i_chteniem(tmp_path):
    k = dve_modeli(tmp_path)

    class Sha(SK.Otpechatki):
        def __call__(self, put):
            if NOMER.replace(':', '_') in put:
                os.remove(put)
            return super().__call__(put)
    tovary = SK.tovary_konvejera(k, {}, Sha({}), {}, {}, str(tmp_path / 'out'))
    assert tovary[DRUGOJ]['versii'] and not (tovary.get(NOMER) or {}).get('versii')


@pytest.mark.parametrize('oshibka', [PermissionError(13, 'Permission denied'), OSError(28, 'No space left on device')], ids=['prava', 'disk'])
def test_prava_i_polnyj_disk_ne_glotaem(tmp_path, monkeypatch, oshibka):
    """Пропускаем только пропавший файл: закрытый доступ и полный диск должны ронять сборку громко."""
    nastrojka = {'konvejery': [dve_modeli(tmp_path)]}

    def model_na_stranitsu(*a):
        raise oshibka
    monkeypatch.setattr(SK, 'model_na_stranitsu', model_na_stranitsu)
    with pytest.raises(type(oshibka)):
        SK.sobrat(nastrojka, str(tmp_path / 'out'))


def test_pasport_s_propavshim_fajlom_ne_ostavlyaet_poluversiyu(tmp_path, monkeypatch):
    papka = tmp_path / 'progon' / NOMER.replace(':', '_')
    fajl(papka / 'glb_syroy.glb', 'syroe', 1_700_000_000)
    (papka / 'pasport.json').write_text(json.dumps({'nomer': NOMER, 'shagi': [], 'itog': {'status': 'ne_gotovo', 'prichina': 'x'}}))
    celye = {}
    SK.iz_pasportov(celye, [str(tmp_path / 'progon')], {}, SK.Otpechatki({}))
    assert celye[NOMER]['versii'], 'контроль: без ошибки версия есть'

    def razmery(*a):
        raise FileNotFoundError(2, 'No such file or directory')                    # читается после того, как версия уже заведена
    monkeypatch.setattr(SK.ZP, 'razmery', razmery)
    tovary = {}
    SK.iz_pasportov(tovary, [str(tmp_path / 'progon')], {}, SK.Otpechatki({}))
    assert tovary[NOMER]['versii'] == {}
