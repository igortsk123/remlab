"""Бот @RemLab_Azure_bot: все 12 команд меню отвечают, а «🧾 Сервисы» показывает правду по НАСТОЯЩЕМУ счёту Azure (Z113, r4, 25.12).
Строки счёта — настоящие: Cost Management группы RemLab 25.12 (фунты; Foundry Models = GPT, D8as v5 = CPU-машина, NAT/диски/IP = «Прочее»).
Поддельные Telegram и Azure из test_azure_bot_klyuch, ни одного живого вызова."""
import json
import re
import sys

import pytest

import test_azure_bot_klyuch as T

B, PG = T.B, T.PG

# (цена в фунтах, день, сервис, счётчик) — снято живым запросом 25.12.2026 14:20 (все 23 строки с ненулевой ценой; суммы округлены до 4 знаков)
ZHIVOJ_SCHET = [(1.7248, '20261225', 'Foundry Models', '6.3 astra ShortCo Cd Wr Std Gl 1M Tokens'), (0.2479, '20261225', 'Virtual Machines', 'D8as v5'),
                (0.1947, '20261225', 'Foundry Models', '6.3 astra ShortCo Opt Std Gl 1M Tokens'), (0.1755, '20261225', 'Foundry Models', '6.3 astra ShortCo Cd Inp Std Gl 1M Tokens'),
                (0.0393, '20261225', 'NAT Gateway', 'Standard Gateway'), (0.0165, '20261225', 'NAT Gateway', 'Standard Data Processed'),
                (0.0090, '20261225', 'Virtual Network', 'Standard IPv4 Static Public IP'), (0.0078, '20261225', 'Storage', 'E4 LRS Disk Operations'),
                (0.0057, '20261225', 'Storage', 'E10 LRS Disk'), (0.0033, '20261225', 'Storage', 'S4 LRS Disk Operations'), (0.0011, '20261225', 'Storage', 'E6 LRS Disk'),
                (0.0008, '20261225', 'Virtual Machines', 'D2s v5 Spot'), (0.0006, '20261225', 'Foundry Models', '6.3 astra ShortCo Inp Std Gl 1M Tokens'),
                (0.0001, '20261225', 'Storage', 'S4 LRS Disk'), (0.0, '20261225', 'Foundry Models', '6-luna ShortCo Opt Std Gl 1M Tokens'),
                (0.0, '20261225', 'Storage', 'LRS List and Create Container Operations'), (0.0, '20261225', 'Storage', 'Hot LRS Write Operations'),
                (0.0, '20261225', 'Foundry Models', '6-luna ShortCo Inp Std Gl 1M Tokens'), (0.0, '20261225', 'Storage', 'All Other Operations'),
                (0.0, '20261225', 'Storage', 'Hot Read Operations'), (0.0, '20261225', 'Bandwidth', 'Intra Continent Data Transfer Out'),
                (0.0, '20261225', 'Bandwidth', 'Standard Data Transfer In'), (0.0, '20261225', 'Bandwidth', 'Standard Data Transfer Out')]
GPT_GBP = 1.7248 + 0.1947 + 0.1755 + 0.0006
CPU_GBP = 0.2479 + 0.0008
PROCHEE_GBP = 0.0393 + 0.0165 + 0.0090 + 0.0078 + 0.0057 + 0.0033 + 0.0011 + 0.0001
VSEGO_GBP = sum(r[0] for r in ZHIVOJ_SCHET)
KURS = 1.25

KOMANDY_MENYU = ['start', 'klyuch', 'status', 'storozh', 'zapushcheno', 'trevogi', 'porogi', 'servisy', 'statistika', 'proverka', 'stop', 'help', 'cancel']


def mir_s_schetom(valyuta='GBP'):
    return T.Mir(cost_otvet=T.cost_otvet(*ZHIVOJ_SCHET, valyuta=valyuta))


def bot_s_kursom(tmp_path, mir, kurs=KURS):
    b, pf = T.bot_servisy(tmp_path, mir)
    if kurs is not None:
        pf.write_text(json.dumps(dict(PG.PO_UMOLCHANIYU, kurs_gbp=kurs, kurs_data='2026-12-25')))
    return b, pf


def tekst(mir):
    return re.sub(r'<[^>]+>', '', '\n'.join(T.otvety(mir)))


def test_servisy_berut_zhivoj_kurs_ecb_a_pri_sboe_zapasnoj(tmp_path):
    """Курс фунта — ЕЦБ раз в сутки (директор 25.12): без kurs_gbp в файле порогов экран всё равно показывает суммы; ЕЦБ молчит — запасные 1,34."""
    xml = "<Cube time='2026-12-25'><Cube currency='USD' rate='1.1700'/><Cube currency='GBP' rate='0.8700'/></Cube>"
    mir = mir_s_schetom()
    b, _ = bot_s_kursom(tmp_path, mir, kurs=None)
    b.kurs_fajl, b.kurs_fetch = str(tmp_path / 'kurs-ecb.json'), lambda url: xml
    b.obrabotat(T.upd('/servisy'))
    assert 'Потрачено ' + ('%.2f' % (VSEGO_GBP * 1.3448)).replace('.', ',') in tekst(mir)
    b.obrabotat(T.cb('sv_inf:3', n=2))
    assert 'пересчитал по 1,3448 долл. за фунт' in T.ekran(mir) and 'оценка' not in T.ekran(mir)       # свежий курс ЕЦБ — не «оценка» (Z113 2.3)

    def net(url):
        raise B.AZ.Oshibka('сеть')
    mir2 = mir_s_schetom()
    (tmp_path / 'b').mkdir()
    b2, _ = bot_s_kursom(tmp_path / 'b', mir2, kurs=None)
    b2.kurs_fajl, b2.kurs_fetch = str(tmp_path / 'b' / 'kurs-ecb.json'), net
    b2.obrabotat(T.upd('/servisy'))
    assert 'Потрачено ' + ('%.2f' % (VSEGO_GBP * 1.34)).replace('.', ',') in tekst(mir2)
    b2.obrabotat(T.cb('sv_inf:3', n=2))
    assert 'пересчитал по 1,34 долл. за фунт — оценка' in T.ekran(mir2)                              # курса не было вообще — подписано «оценка»


def test_menyu_bota_rovno_dvenadcat_komand(tmp_path):
    """В меню Telegram (setMyCommands) — ровно эти 13 команд (с «Статистикой», Z172) и все они в списке команд, на которые бот отвечает."""
    mir = T.Mir()
    b, _ = T.bot(tmp_path, mir)
    b.menyu()
    zapros = next(d for m, d in mir.tg if m == 'setMyCommands')
    imena = [c['command'] for c in zapros['commands']]
    assert sorted(imena) == sorted(KOMANDY_MENYU) and len(imena) == 13
    for im in imena:
        assert '/' + im in B.KOMANDY, im


@pytest.mark.parametrize('komanda', KOMANDY_MENYU)
def test_kazhdaya_iz_12_komand_otvechaet_vladeltsu(tmp_path, komanda):
    mir = mir_s_schetom()
    b, _ = bot_s_kursom(tmp_path, mir)
    b.obrabotat(T.upd('/' + komanda))
    otv = T.otvety(mir)
    assert otv, f'/{komanda}: бот промолчал'
    vse = tekst(mir)
    assert 'Traceback' not in vse and 'Exception' not in vse and 'None' not in vse, (komanda, vse[:300])
    assert T.SEKRET not in T.vse_baity(mir, tmp_path)


def test_servisy_pokazyvayut_pravdu_po_zhivomu_schetu_v_funtah_s_kursom(tmp_path):
    """Фунты × курс из файла порогов = доллары: «Потрачено» = сумма ВСЕХ строк счёта; GPT, процессор, «Прочее» (NAT, диски, IP) и «Файлы» — по своим строкам.
    Без курса экран говорит «Нет курса фунта — сумм нет» — это уже проверяет test_funty_bez_kursa_net_dannyh_s_kursom_peresschet_i_podpis."""
    mir = mir_s_schetom()
    b, _ = bot_s_kursom(tmp_path, mir)
    b.obrabotat(T.upd('/servisy'))
    vse = tekst(mir)

    def d(x):
        return ('%.2f' % (x * KURS)).replace('.', ',')
    assert 'Потрачено ' + d(VSEGO_GBP) in vse, vse
    assert 'Процессор — ' + d(CPU_GBP) in vse and 'GPT — ' + d(GPT_GBP) in vse and 'Прочее — ' + d(PROCHEE_GBP) in vse, vse
    assert 'Файлы — меньше 0,01' in vse
    assert '£' not in vse and 'фунт' not in vse.lower()
    assert abs(sum(x for x in (CPU_GBP, GPT_GBP, PROCHEE_GBP)) - VSEGO_GBP) < 0.0002          # ни одна строка счёта не потерялась
    zapros = mir.cost_zaprosy[0]
    assert [g['name'] for g in zapros['dataset']['grouping']] == ['ServiceName', 'Meter']


def test_nomera_servisov_po_zhivym_strokam_schyota():
    """Каждая настоящая строка счёта попадает в тот сервис, чьё это дело: GPT=3, D8as=2, NAT/диски/IP/трафик=0 («Прочее»); бот и сторож считают одинаково."""
    sys.path.insert(0, T.os.path.join(T.KORNI, 'tools', 'azure', 'storozh'))
    import azure_storozh as AZ
    for _, _, sluzhba, schetchik in ZHIVOJ_SCHET:
        n_bot = T.CZ.nomer_servisa(sluzhba, schetchik)
        assert n_bot == AZ.nomer_servisa(sluzhba, schetchik), (sluzhba, schetchik)
        if sluzhba == 'Foundry Models':
            assert n_bot == 3
        elif sluzhba == 'Virtual Machines':
            assert n_bot == 2
        elif sluzhba in ('NAT Gateway', 'Virtual Network', 'Bandwidth') or 'Disk' in schetchik:
            assert n_bot == 0, (sluzhba, schetchik)
        elif sluzhba == 'Storage':
            assert n_bot == 5
