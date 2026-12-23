"""Z76 п. 4 плана «простой и проблемы суток» (23.12, владелец TG 4793 ❓302 «да», Astra: правка): окно без задачи — ТРИ РАЗНЫЕ тревоги вместо одной «нет Z».
История неполна (поручение раньше прочитанной записи / записи нет) · нет поручения (запись прочитана, брифа нет) · бриф без Z (бриф есть, номера нет).
Повтор — раз на сессию окна, бриф без Z — раз на конкретный бриф. Тесты — на копии базы AD2 (aktivnaya), боевую ad2.sqlite не трогают."""
import json
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402
from test_ad2_z76_rabochie import okno, otvet, rezh, zap  # noqa: E402,F401  (rezh — фикстура режима тени)
import rabochie as R  # noqa: E402

T1, T2 = '2026-12-23T01:00:00+00:00', '2026-12-23T03:30:00+00:00'
BRIF_BEZ_Z = [('2026-12-23T01:00:00+00:00', 'brif', None, [])]


def obh(akt, now, okna, povtor_min=60):
    r = R.obhod(str(akt), now, otvety={'router': otvet(okna)}, povtor_min=povtor_min)
    return r['stroki']


def nashi(stroki, okno_imya):
    return [x for x in stroki if x.startswith(f'router · {okno_imya} — ')]


def test_tri_raznye_trevogi_a_ne_odna_net_z(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    st = obh(akt, at('12:00'), [
        okno('%1', 'r1', sessiya='s1', zapis=zap(propusk=True)),                                    # начало записи не прочитано
        okno('%2', 'r2', sessiya='s2', zapis=zap()),                                                # запись прочитана целиком, поручений нет
        okno('%3', 'r3', sessiya='s3', zapis=zap(poruch=BRIF_BEZ_Z)),                               # бриф есть, номера Z нет
        okno('%4', 'r4', sessiya='s4', zapis=None)])                                                # записи нет совсем
    r1, r2, r3, r4 = (nashi(st, f'r{i}') for i in (1, 2, 3, 4))
    assert len(r1) == len(r2) == len(r3) == len(r4) == 1
    assert 'история неполна' in r1[0] and 'поручение раньше прочитанной записи' in r1[0]
    assert 'нет поручения' in r2[0] and 'история неполна' not in r2[0]
    assert 'бриф от 01:00 без номера Z' in r3[0] and 'история неполна' not in r3[0] and 'нет поручения' not in r3[0]
    assert 'история неполна' in r4[0] and 'записи разговора нет' in r4[0]
    # «нет номера Z» говорит только про бриф — про пропущенную историю и про отсутствие поручения этого слова нет
    assert 'без номера Z' not in r1[0] + r2[0] + r4[0] and 'нет номера Z' not in ''.join(st)


def test_dlinnaya_staraya_sessiya_ne_net_z(tmp_path, rezh):
    """Длинная старая сессия: бриф раньше прочитанного хвоста (propusk) — «история неполна», не «нет Z»; когда начало дочитано и в шапке Z есть — тревоги нет."""
    akt, _ = aktivnaya(tmp_path, pokazano='')
    st = obh(akt, at('12:00'), [okno('%1', 'r1', sessiya='old', zapis=zap(propusk=True, poz=16_000_000))])
    assert len(nashi(st, 'r1')) == 1 and 'история неполна' in nashi(st, 'r1')[0] and 'без номера Z' not in nashi(st, 'r1')[0]
    st = obh(akt, at('12:05'), [okno('%1', 'r1', sessiya='old', zapis=zap(poruch=[(T1, 'brif', 'Z76', [])], poz=16_000_100))])   # начало дочитано (golova): задача известна
    assert not nashi(st, 'r1')


def test_dva_raznyh_brifa_podryad_v_odnom_okne(tmp_path, rezh):
    """Бриф без Z — раз на конкретный бриф: тот же бриф минуту, час и сутки спустя молчит, второй бриф в том же окне даёт новую строку."""
    akt, _ = aktivnaya(tmp_path, pokazano='')
    b1 = [(T1, 'brif', None, [])]
    b2 = [(T1, 'brif', None, []), (T2, 'brif', None, [])]
    a = nashi(obh(akt, at('01:05'), [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=b1))]), 'r1')
    assert len(a) == 1 and 'бриф от 01:00' in a[0]
    for mm in ('01:06', '02:30'):
        assert not nashi(obh(akt, at(mm), [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=b1))]), 'r1')   # тот же бриф — тишина (раньше возвращалось раз в сутки)
    b = nashi(obh(akt, at('03:35'), [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=b2))]), 'r1')
    assert len(b) == 1 and 'бриф от 03:30' in b[0]                                            # другой бриф — новая строка
    assert not nashi(obh(akt, at('03:36'), [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=b2))]), 'r1')
    # /clear → новая сессия окна: тот же бриф без Z там — снова своя строка (раз на СЕССИЮ)
    assert not nashi(obh(akt, at('08:00') + timedelta(days=1), [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=b2))]), 'r1')   # сутки спустя тот же бриф — тишина
    assert len(nashi(obh(akt, at('09:00') + timedelta(days=1), [okno('%1', 'r1', sessiya='s2', zapis=zap(poruch=b2))]), 'r1')) == 1


def test_istoriya_i_net_poruchenija_raz_na_sessiyu(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    okna = [okno('%1', 'r1', sessiya='s1', zapis=zap(propusk=True)), okno('%2', 'r2', sessiya='s2', zapis=zap())]
    st0 = obh(akt, at('12:00'), okna)
    assert len(nashi(st0, 'r1')) == 1 and len(nashi(st0, 'r2')) == 1
    for mn in (1, 70, 24 * 60 + 5):
        st = obh(akt, at('12:00') + timedelta(minutes=mn), okna)
        assert not nashi(st, 'r1') and not nashi(st, 'r2')


def test_verny_brif_s_z_i_okno_s_zadachej_molchat(tmp_path, rezh):
    akt, _ = aktivnaya(tmp_path, pokazano='')
    st = obh(akt, at('12:00'), [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=[(T1, 'brif', 'Z76', [])])),
                                okno('%2', 'r2', sessiya='s2', zapis=zap(poruch=[(T1, 'brif', 'Z77', []), (T2, 'slovo', None, [])]))])   # слово без номера продолжает прежнюю
    assert not nashi(st, 'r1') and not nashi(st, 'r2')


def test_ten_i_boj_raznye_kluchi(tmp_path, rezh):
    """Тревога тени не расходует боевую: после перехода в vkl та же строка приходит ещё раз (и без пометки «тень»)."""
    akt, _ = aktivnaya(tmp_path, pokazano='')
    okna = [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=BRIF_BEZ_Z))]
    a = nashi(obh(akt, at('12:00'), okna), 'r1')
    assert len(a) == 1 and 'тень' in a[0]
    rezh('vkl')
    b = nashi(obh(akt, at('12:01'), okna), 'r1')
    assert len(b) == 1 and 'тень' not in b[0]
    assert not nashi(obh(akt, at('12:02'), okna), 'r1')


def test_obhod_direktora_poluchaet_to_chto_zabral_storozh(tmp_path, rezh):
    """Таймер (сторож) расходует ключ первым — директору обход отдаёт строку из storozh.jsonl, а не молчит (общий механизм доставки, круг 4 Astra)."""
    akt, _ = aktivnaya(tmp_path, pokazano='')
    okna = [okno('%1', 'r1', sessiya='s1', zapis=zap(poruch=BRIF_BEZ_Z))]
    now = at('12:00')
    st = R.obhod(str(akt), now, otvety={'router': otvet(okna)}, povtor_min=60)['stroki']        # как таймер
    assert len(nashi(st, 'r1')) == 1
    p = os.path.join(os.path.dirname(R.put(str(akt))), 'storozh.jsonl')
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(ts=now.isoformat(timespec='seconds'), stroki=st), ensure_ascii=False) + '\n')
    r2 = R.obhod(str(akt), now + timedelta(minutes=5), otvety={'router': otvet(okna)}, dostavit=True)
    assert len(nashi(r2['stroki'], 'r1')) == 1 and 'записано сторожем' in r2['stroki'][0] and 'бриф от 01:00' in r2['stroki'][0]   # одна строка, из журнала сторожа; сам обход её не повторил
