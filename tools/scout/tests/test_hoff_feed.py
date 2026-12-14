"""Фид hoff (advcake) в ночной загрузке: перевод в вид Гдеслона, роли по разделам, ссылки, регион (TG 3157/3160)."""
import json
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import category_map as cm  # noqa: E402
import gdeslon_api  # noqa: E402
import hoff_feed  # noqa: E402
import load3  # noqa: E402
from reflink import direct  # noqa: E402

G = 'Товары для дома / '


@pytest.mark.parametrize('path, name, role', [
    ('Гостиная / Мебель для гостиных / Стенки для гостиной', 'Стенка Бруно', 'стенка'),
    ('Гостиная / Мебель для гостиных / Тумбы под ТВ', 'Тумба под ТВ Лофт', 'тв-тумба'),
    ('Спальня / Туалетные столики и банкетки / Туалетные столики в спальню', 'Столик туалетный Мишель', 'туалетный столик'),
    ('Спальня / Тумбы и комоды / Тумбы для спальни', 'Тумба Сиена', 'тумба прикроватная'),
    ('Спальня / Тумбы и комоды / Тумбы для спальни', 'Комод Сиена', 'комод'),
    ('Ванная / Мебель для ванной / Тумбы под раковину / Тумбы напольные', 'Тумба с раковиной', 'тумба под раковину'),
    ('Прихожая / Пуфы и банкетки / Банкетки-обувницы', 'Банкетка Кверти', 'обувница'),
    ('Прихожая / Вешалки в прихожую', 'Вешалка Норд', 'вешалка'),
    (G + 'Текстиль / Текстиль для кухни / Скатерти на кухонный стол', 'Скатерть', None),
    (G + 'Ковры / Современные ковры', 'Ковёр Норд', 'ковёр'),
    (G + 'Ковры / Детские ковры', 'Ковёр Мишки', None),
    ('Офис / Аксессуары для офиса / Коврики под кресло', 'Коврик под кресло', None),
    ('Спальня / Шкафы в спальню / Гардеробные системы / Модульные гардеробные системы / Распашные двери', 'Дверь Оскар', None),
    ('Детская / Мебель для детской / Комоды', 'Комод Умка', None),
    ('Кухня / Посуда / Тарелки', 'Тарелка', None),
])
def test_roli(path, name, role):
    assert cm.hoff_role(path, name)[0] == role


def test_ssylka():
    ref = 'https://go.2038.pro/abc?dl=https%3A%2F%2Fhoff.ru%2Fcatalog%2Fx_id1%2F&erid=ZZ&m=1'
    assert direct(ref) == 'https://hoff.ru/catalog/x_id1/?erid=ZZ'


YML = '''<?xml version="1.0" encoding="UTF-8"?>
<yml_catalog date="2026-12-14 09:16"><shop><categories>
<category id="1">Гостиная</category><category id="2" parentId="1">Мебель для гостиных</category>
<category id="3" parentId="2">Стенки для гостиной</category></categories><offers>
<offer id="77" available="true"><name>Стенка Бруно &amp; Ко</name><url>https://go.2038.pro/abc?dl=https%3A%2F%2Fhoff.ru%2Fs_id77%2F&amp;erid=ZZ</url>
<price>19999</price><categoryId>3</categoryId><picture>https://hoff.ru/1.jpg</picture><picture>https://hoff.ru/2.jpg</picture>
<param name="Ширина">175</param><param name="Глубина">37</param><param name="Высота">180</param></offer>
<offer id="78" available="false"><name>Нет в наличии</name><categoryId>3</categoryId></offer>
</offers></shop></yml_catalog>'''


def test_perevod_i_zagruzka(tmp_path):
    src, out = tmp_path / 'h.yml', tmp_path / 'hoff.xml.zip'
    src.write_text(YML, encoding='utf-8')
    assert hoff_feed.convert(str(src), str(out), 900001) == 1
    assert hoff_feed.count(str(out)) == 1
    with zipfile.ZipFile(out) as z:
        assert z.read(z.namelist()[0]).count(b'<picture>') == 2
    offers, raw = load3.parse_feed(str(out), {}, set())
    o = offers[0]
    assert raw == {900001: 1}
    assert (o['role'], o['accepted'], o['known'], o['shop']) == ('стенка', True, True, 'hoff.ru')
    assert o['direct_url'] == 'https://hoff.ru/s_id77/?erid=ZZ'
    assert o['pic'] == o['pic_hd'] == 'https://hoff.ru/1.jpg'
    assert (o['dims']['w'], o['dims']['d'], o['dims']['h']) == (175, 37, 180)


def test_razmery_kovra_i_tumby_pod_rakovinu(tmp_path):
    yml = '''<yml_catalog date="2026-12-14 09:16"><shop><categories>
<category id="1">Товары для дома</category><category id="2" parentId="1">Ковры</category>
<category id="3" parentId="2">Современные ковры</category><category id="4">Ванная</category>
<category id="5" parentId="4">Тумбы под раковину</category><category id="6" parentId="5">Тумбы напольные</category></categories><offers>
<offer id="1" available="true"><name>Ковер Axel</name><price>1</price><categoryId>3</categoryId>
<param name="Длина">230</param><param name="Ширина">160</param></offer>
<offer id="2" available="true"><name>Тумба напольная Марви</name><price>1</price><categoryId>6</categoryId>
<param name="Ширина">56</param><param name="Высота">68</param><param name="Глубина">45</param></offer>
</offers></shop></yml_catalog>'''
    src, out = tmp_path / 'h.yml', tmp_path / 'hoff.xml.zip'
    src.write_text(yml, encoding='utf-8')
    hoff_feed.convert(str(src), str(out), 900001)
    kover, tumba = load3.parse_feed(str(out), {}, set())[0]
    assert (kover['role'], kover['dims']['w'], kover['dims']['d']) == ('ковёр', 160, 230)
    assert tumba['role'] == 'тумба под раковину'
    assert (tumba['dims']['w'], tumba['dims']['d'], tumba['dims']['h']) == (56, 45, 68)


def test_pustoj_fid_ne_zamenyaet_prezhnij(tmp_path):
    src, old, new = tmp_path / 'h.yml', tmp_path / 'hoff.xml.zip', tmp_path / 'new.zip'
    src.write_text(YML, encoding='utf-8')
    hoff_feed.convert(str(src), str(old), 900001)
    bylo = old.read_bytes()
    with zipfile.ZipFile(new, 'w') as z:
        z.writestr('hoff.xml', '<yml_catalog/>')
    assert hoff_feed.replace_if_sane(str(new), str(old), 0, min_offers=1)
    assert old.read_bytes() == bylo


def test_hoff_ne_snimaetsya_kak_zakrytaya_programma(monkeypatch):
    monkeypatch.setattr(gdeslon_api, '_sql', lambda q: '900001~hoff.ru~100\n111~x.ru~5')
    assert [m for m, _, _ in gdeslon_api.check(live={})] == [111]


def test_istochnik_i_region():
    s = hoff_feed.source()
    assert s['region'] == 'moskva'
    assert s['mid'] in cm.HOFF_SHOPS


def test_v_istochnikah_net_adresov_i_klyuchej():
    """Адрес фида с ключом вебмастера однажды попал в git (14.12) — в `feed-sources.json` только эти поля."""
    with open(hoff_feed.SOURCES, encoding='utf-8') as f:
        d = json.load(f)
    assert all(set(v) == {'shop', 'mid', 'region', 'network'} for v in d.values())
    assert not any('://' in str(x) for v in d.values() for x in v.values())


def test_bez_klyucha_prezhnij_fid_cel(monkeypatch, tmp_path, capsys):
    out = tmp_path / 'hoff.xml.zip'
    out.write_bytes(b'prezhnij')
    monkeypatch.setattr(hoff_feed, 'OUT', str(out))
    monkeypatch.setattr(hoff_feed.env_keys, 'get', lambda name: None)
    assert hoff_feed.main(['hoff_feed.py']) == 1
    assert out.read_bytes() == b'prezhnij' and 'HOFF_FEED_URL' in capsys.readouterr().out


def test_oshibka_skachivaniya_bez_adresa_v_loge(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hoff_feed, 'OUT', str(tmp_path / 'hoff.xml.zip'))
    monkeypatch.setattr(hoff_feed.env_keys, 'get', lambda name: 'sekret-bez-shemy?pass=abc')
    assert hoff_feed.main(['hoff_feed.py']) == 1
    assert 'sekret' not in capsys.readouterr().out
