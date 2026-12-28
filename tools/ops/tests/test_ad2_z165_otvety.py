"""Z165-n3 (28.12, сводка AD2 10:39): 1) ответ владельца с номером ❓ закрывает вопрос в сводке — источник слов владельца на router: slova-uchet.txt (журнала owner-journal там нет);
2) «🎯 Главный приоритет» — команда `sostav.py prioritet`. Правило ответов — otvety.py (одно место); закрытие — событие ad2.vopros_snyat при выпуске."""
import json
import os
import stat
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, kvit  # noqa: E402,F401  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
from test_ad2_z110_priemka import tekst, vyd  # noqa: E402
from test_ad2_z110_voprosy import sobytiya, voprosy_v  # noqa: E402
from test_ad2_napravleniya import NOW, fajl  # noqa: E402
import dostavka as dv  # noqa: E402
import napravleniya as ng  # noqa: E402
import otvety as ot  # noqa: E402
import sostav as sg  # noqa: E402
import svodka_shablon as shb  # noqa: E402


@pytest.mark.parametrize('slova, pryamo, pometka', [
    ('«461 ок»', {461}, set()), ('«461 ок всегда все через тест а пуши по моей команде»', {461}, set()), ('«465 да» (cpu1 D16, EP1 убрать)', {465}, set()),
    ('«❓465 да»', {465}, set()), ('«❓ 465 да»', {465}, set()), ('«460 и 461 ок»', {460, 461}, set()), ('«460, 461 да»', {460, 461}, set()),
    ('«461 ок, 462 нет»', {461, 462}, set()), ('«465. да»', {465}, set()), ('«462 нет» + кадр', {462}, set()),
    ('«подними до 50» (❓464)', set(), {464}), ('«сначала покажи на 2» (❓466)', set(), {466}), ('«да» (❓460, ❓466)', set(), {460, 466}),
    ('«461 о чем речь 462 покажи варианты»', set(), set()),                      # вопросы владельца, не ответы
    ('«461 разве не должно быть через тест все?»', set(), set()), ('«462 УПД кажется в РФ на лицензионный не делают проверь»', set(), set()),
    ('«подними до 50»', set(), set()), ('«а почему такая ошибка вышла»', set(), set()), ('461 ок', {461}, set()),             # без кавычек — вся строка
])
def test_nomera_v_slovah(slova, pryamo, pometka):
    assert ot.nomera_v_slovah(slova) == (pryamo, pometka)


UCHET = ('28.12 09:22\tTG 7369 владелец\t«461 о чем речь 462 покажи варианты»\n'
         '28.12 09:57\tTG 7412 владелец\t«465 да» (cpu1 D16, EP1 убрать)\n'
         '28.12 10:10\tTG 7426 владелец\t«сначала покажи на 2» (❓466)\n'
         '28.12 10:16\tTG 7430 владелец\t«461 ок всегда все через тест а пуши по моей команде»\n'
         '28.12 10:31\tTG 7470 мой\tпоправка 460/461 отвечены, ❓467 подписка без договора\n'              # слова директора, не владельца
         '28.12 10:20\tTG 7431 владелец (голос)\t«467 нет»\n'
         '28.12 10:21\tTG 7432/7433 владелец\t«468 да»\n'
         '28.12 10:22\tTG  🎤 мой\t«470 да»\n'                                                              # не владелец
         'мусор без табуляции\n')


def fail_uchet(tmp_path, tekst_=UCHET, imya='slova-uchet.txt'):
    p = tmp_path / imya
    p.write_text(tekst_, encoding='utf-8')
    return str(p)


def test_prochitat_tolko_slova_vladeltsa(tmp_path):
    p = fail_uchet(tmp_path)
    sl = ot.prochitat([p, str(tmp_path / 'net-takogo')])                                                    # нет файла — пропуск
    assert [x[0] for x in sl] == ['TG 7369', 'TG 7412', 'TG 7426', 'TG 7430', 'TG 7431', 'TG 7432/7433']
    assert sl[3] == ('TG 7430', '28.12 10:16', '«461 ок всегда все через тест а пуши по моей команде»')


def test_zakryvayut_tolko_otkrytye_i_osnovanie(tmp_path):
    sl = ot.prochitat([fail_uchet(tmp_path)])
    z = ot.zakryvayut(sl, {460, 461, 462, 466, 465})
    assert sorted(z) == [461, 465, 466]                                                                      # 462 — вопрос владельца, 460 — ответа нет
    assert 'TG 7430' in z[461] and 'ответ владельца' in z[461] and 'TG 7426' in z[466]
    assert ot.zakryvayut(sl, {50, 2}) == {} and ot.zakryvayut([], {461}) == {}                               # числа из текста без такого вопроса ничего не закрывают


def test_puti_iz_peremennoj(monkeypatch, tmp_path):
    monkeypatch.setenv('AD2_SLOVA_UCHET', f"{tmp_path / 'a.txt'}:{tmp_path / 'b.txt'}")
    assert ot.puti() == [str(tmp_path / 'a.txt'), str(tmp_path / 'b.txt')]
    monkeypatch.delenv('AD2_SLOVA_UCHET')
    assert [os.path.basename(x) for x in ot.puti()] == ['slova-uchet.txt', 'slova-uchet-direktora.txt']


def test_vypusk_zakryvaet_otvechennye_vladeltsem(tmp_path, monkeypatch):
    """Сводка 28.12: ❓461/466 владелец уже ответил, а они в сводке. Теперь: «461 ок» и пометка «(❓466)» учёта закрывают вопрос при выпуске; вопрос владельца («462 покажи варианты») — нет."""
    akt, dom = aktivnaya(tmp_path)
    vopr = ['❓ 461 · второе — советую да', '❓ 462 · третье — советую нет', '❓ 466 · четвёртое — советую да']
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=vopr)
    kvit(akt, r['vypusk'], '9201')
    assert voprosy_v(r) == vopr
    monkeypatch.setenv('AD2_SLOVA_UCHET', fail_uchet(tmp_path))
    r2 = vyd(akt, dom, tmp_path, '09:17')                                                                    # директор вопросов не передал — открытые идут сами, закрытые — нет
    assert voprosy_v(r2) == ['❓ 462 · третье — советую нет']
    assert any('вопрос 461 закрыт' in x and 'TG 7430' in x for x in r2['direktoru']) and any('вопрос 466 закрыт' in x for x in r2['direktoru'])
    sn = sobytiya(akt, 'ad2.vopros_snyat')
    assert [x[0] for x in sn] == ['vopros-461', 'vopros-466'] and 'TG 7430' in sn[0][1]['osnovanie']
    kvit(akt, r2['vypusk'], '9202')
    r3 = vyd(akt, dom, tmp_path, '09:32', voprosy=['❓ 461 · второе — советую да'])                          # директор подал закрытый снова — не вернулся
    assert voprosy_v(r3) == ['❓ 462 · третье — советую нет'] and any('вопрос 461 уже закрыт' in x for x in r3['direktoru'])
    assert [x[0] for x in sobytiya(akt, 'ad2.vopros_snyat')] == ['vopros-461', 'vopros-466']                  # второй раз событие не пишется
    kvit(akt, r3['vypusk'], '9203')
    r4 = vyd(akt, dom, tmp_path, '09:47', voprosy=['❓ новый — советую да'])
    assert '❓ 467 · новый — советую да' in voprosy_v(r4)                                                      # номер закрытого не переиспользован


def test_bez_slov_vladeltsa_nichego_ne_zakryvaetsya(tmp_path, monkeypatch):
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 461 · второе — советую да'])
    kvit(akt, r['vypusk'], '9204')
    monkeypatch.setenv('AD2_SLOVA_UCHET', str(tmp_path / 'net-faila.txt'))
    r2 = vyd(akt, dom, tmp_path, '09:17')
    assert voprosy_v(r2) == ['❓ 461 · второе — советую да'] and sobytiya(akt, 'ad2.vopros_snyat') == []


def test_voprosy_ne_voshedshie_v_soobshchenie_direktoru_stroka(tmp_path, monkeypatch):
    """28.12 11:02: директор подал ❓467–470, а в сообщении остались открытые 454/460/461 (лимит 3 с меньшими номерами) — новые молча ушли в /plan. Теперь (слово директора по ❓21):
    в сообщении — три НОВЫХ (большие номера), прежние неотвеченные — в /plan, и директору строка с номерами того, что не вошло."""
    monkeypatch.setenv('AD2_SLOVA_UCHET', str(tmp_path / 'net-faila.txt'))
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 454 · старое — советую да', '❓ 460 · второе — советую да', '❓ 461 · третье — советую да',
                                                  '❓ 467 · новое — советую да', '❓ 468 · ещё новое — советую нет'])
    assert [x[2:6] for x in voprosy_v(r)] == ['461 ', '467 ', '468 ']                                       # новые первыми
    zam = [x for x in r['direktoru'] if 'НЕ вошли' in x]
    assert len(zam) == 1 and '454, 460' in zam[0] and '461, 467, 468' in zam[0] and 'vopros-snyat' in zam[0] and r['voprosov_v_plan'] == 2
    assert '❓ 454 ·' in open(r['fayl_plan'], encoding='utf-8').read().replace('\\', '')                       # старые — в /plan
    kvit(akt, r['vypusk'], '9206')
    dv.vopros_snyat(akt, 'dir-A', 454, 'решено'), dv.vopros_snyat(akt, 'dir-A', 460, 'решено')              # лишнее закрыто — всё влезает, строки нет
    r2 = vyd(akt, dom, tmp_path, '09:17')
    assert [x[2:6] for x in voprosy_v(r2)] == ['461 ', '467 ', '468 '] and not [x for x in r2['direktoru'] if 'НЕ вошли' in x]


def test_net_vypuska_otvet_ne_pishetsya(tmp_path, monkeypatch):
    """Записи в реестр — только при созданном выпуске (прежнее правило): тихие часы — снятие не пишется, вопрос закроется следующим выпуском."""
    akt, dom = aktivnaya(tmp_path)
    r = vyd(akt, dom, tmp_path, '09:02', voprosy=['❓ 461 · второе — советую да'])
    kvit(akt, r['vypusk'], '9205')
    monkeypatch.setenv('AD2_SLOVA_UCHET', fail_uchet(tmp_path))
    r2 = vyd(akt, dom, tmp_path, '23:55')                                                                    # тихие часы
    assert r2['vypusk'] is None and sobytiya(akt, 'ad2.vopros_snyat') == []
    r3 = vyd(akt, dom, tmp_path, '09:17')
    assert voprosy_v(r3) == [] and [x[0] for x in sobytiya(akt, 'ad2.vopros_snyat')] == ['vopros-461']


# ── главный приоритет ──

def test_prioritet_pishet_fajl_i_vidno_v_svodke(tmp_path):
    p = fajl(tmp_path)
    assert ng.postavit_prioritet(p, '  материалы: свет и цвет\nмоделей  ', 'tg-remlab/директор', NOW) == 'материалы: свет и цвет моделей'
    sost, sha, prichina = sg.zagruzit(p)
    assert prichina is None and shb.prioritet(None, sost) == 'материалы: свет и цвет моделей'               # то, что берёт сводка (svodka_shablon.prioritet)
    assert sost['prioritet_kem'] == {'kem': 'tg-remlab/директор', 'postavil': '2026-12-23 12:05'}
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o640 and sorted(os.listdir(tmp_path)) == ['sostav-proekta.json']
    ng.postavit_prioritet(p, 'x' * 300, 'директор', NOW)
    assert len(json.load(open(p, encoding='utf-8'))['prioritet']) == 160


def test_prioritet_otkazy_i_ubrat(tmp_path):
    p = fajl(tmp_path)
    for plohoj in ('', '   '):
        with pytest.raises(sg.Oshibka):
            ng.postavit_prioritet(p, plohoj, 'директор', NOW)
    with pytest.raises(sg.Oshibka):
        ng.postavit_prioritet(p, 'что-то', '', NOW)
    with pytest.raises(sg.Oshibka):
        ng.postavit_prioritet(str(tmp_path / 'net.json'), 'что-то', 'директор', NOW)
    ng.postavit_prioritet(p, 'первое', 'директор', NOW)
    assert ng.postavit_prioritet(p, '-', 'директор', NOW) is None
    d = json.load(open(p, encoding='utf-8'))
    assert 'prioritet' not in d and 'prioritet_kem' not in d


TG7484 = ('«454 сначала я жду результат по двум товарам потом по 10 а потом решу; 460 да; 461 что значит кабинет партнёра общий код и на тест сайт — '
          'у нас должен быть единый тест и там всё лежать пока я не проверю и не скажу выкладывать» (❓454, ❓460, ❓461)')


def test_z180_pometka_ne_zakryvaet_yavnyj_nomer_bez_otveta():
    """TG 7484: директор приписал (❓454, ❓460, ❓461), но 454 — «жду результат» и 461 — «что значит» не ответы; закрывается только 460 («да»)."""
    assert ot.nomera_v_slovah(TG7484) == ({460}, set())
    slova = [('TG 7484', '28.12 11:56', TG7484)]
    assert sorted(ot.zakryvayut(slova, {454, 460, 461})) == [460]
    assert ot.zakryvayut([('TG 7500', '28.12 12:30', '«467 да»')], {467, 454}).keys() == {467}          # «467 да» — закрыт


@pytest.mark.parametrize('slova, pryamo, pometka', [
    ('«454 сначала жду результат» (❓454)', set(), set()),                       # явный номер без слова-ответа: пометка не закрывает
    ('«454 да; 455 подожди» (❓454, ❓455)', {454}, set()),
    ('«подними до 50» (❓454)', set(), {454}),                                  # номера в словах нет — пометка работает, как раньше
    ('«467 да» (❓467)', {467}, set()),
    ('«да; 455 подожди» (❓454, ❓455)', set(), {454}),                          # 455 назван явно (не ответ), 454 — без номера в словах
])
def test_z180_yavnyj_nomer_reshaet_pometka_tolko_dlya_ostalnyh(slova, pryamo, pometka):
    assert ot.nomera_v_slovah(slova) == (pryamo, pometka)


def test_prioritet_komanda(tmp_path, capsys):
    p = fajl(tmp_path)
    assert ng.main(['prioritet', 'довести покраску сотни', '--sessiya', 'router/директор', '--sostav', p], now=NOW) == 0
    assert 'главный приоритет: довести покраску сотни' in capsys.readouterr().out
    assert json.load(open(p, encoding='utf-8'))['prioritet'] == 'довести покраску сотни'
