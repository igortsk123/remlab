"""Z113, шаг 10 совета (25.12): проверка отказов на стенде с поддельным Azure — ДО боевого режима. Сутки тишины в чате ничего не доказывают (Astra):
тишина ≠ исправная защита. Здесь — по одному сценарию на каждый отказ: что Azure сломан → что владелец получил в чат (и ничего лишнего), что сторож ничего не сломал сам,
и что переход чтение → боевой не снимает права контроллера по старой записи. Деньги в чат не пишутся (TG 5578)."""
import json
import os
import re
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh_boevoj import AZ, G, OBL, SEKRET, T0, s, sv_stend, vmid  # noqa: E402,F401  (фикстура s и стенд — оттуда)

DENGI = re.compile(r'долл|\$|£|[0-9]+[.,][0-9]+')


def chat(s):
    return s.outbox()


def nichego_ne_slomano(s, p):
    assert s.fa.zapisi() == [], s.fa.zapisi()
    assert not p.get('rol') and p.get('rol_snyata') is False, p


# ── К3: каждый отказ источника ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_k3_klyuch_otklonen_srazu_v_chat_bez_sekreta(s, monkeypatch):
    monkeypatch.setenv('AZURE_CLIENT_SECRET', 'drugoj-' + SEKRET)
    s.fa.vm('vm1', cpu=90.0)
    p = s.tik('boevoj')
    ob = chat(s)
    assert len(ob) == 1 and 'секрет отозван, удалён или просрочен' in ob[0] and SEKRET not in ' '.join(ob) and not DENGI.search(ob[0].split(': ', 1)[0]), ob
    nichego_ne_slomano(s, p)
    assert s.fa.vms[vmid('vm1')]['run'] is True                                       # сторож не знает, что в Azure, — и ничего не выключает вслепую


def test_k3_403_prava_snyaty_srazu_v_chat_ne_gasit(s):
    s.fa.vm('vm1', cpu=90.0)
    s.fa.kod = {'/resources?': 403}
    p = s.tik('boevoj')
    assert any('сняли права' in t for t in chat(s))
    nichego_ne_slomano(s, p)


@pytest.mark.parametrize('kod', [500, 429])
def test_k3_set_ili_sbojj_azure_v_chat_s_30_minuty_odin_raz(s, kod):
    s.fa.vm('vm1', cpu=90.0)
    s.fa.kod = {'/resources?': kod}
    for k in (0, 10, 29):
        s.tik('boevoj', T0 + timedelta(minutes=k))
    assert chat(s) == []                                                              # короткий сбой — тишина
    s.tik('boevoj', T0 + timedelta(minutes=31))
    s.tik('boevoj', T0 + timedelta(minutes=40))
    assert len([t for t in chat(s) if 'Azure не читается' in t]) == 1, chat(s)       # дальше не чаще раза в 30 минут
    assert s.fa.zapisi() == []
    s.fa.kod = {}
    s.tik('boevoj', T0 + timedelta(minutes=50))
    assert len([t for t in chat(s) if 'Azure снова читается' in t]) == 1


def test_k3_net_scheta_potolki_servisov_s_30_minuty(s):
    sv_stend(s, 7, ras=1.0)
    s.fa.koshty_kod = 403
    for k in (0, 20):
        s.tik('boevoj', T0 + timedelta(minutes=k))
    assert chat(s) == []
    p = s.tik('boevoj', T0 + timedelta(minutes=31))
    ob = chat(s)
    assert len(ob) == 1 and 'потолки сервисов по счёту Azure не работают уже 31 мин' in ob[0] and SEKRET not in ob[0], ob
    nichego_ne_slomano(s, p)
    s.fa.koshty_kod = None
    s.tik('boevoj', T0 + timedelta(minutes=45))
    assert any('потолки сервисов по счёту Azure снова работают' in t for t in chat(s))


def test_k3_net_ceny_s_30_minuty_bez_deneg_ne_gasit(s):
    s.ceny.write_text('{}')
    s.fa.vm('vm1', minut=5, spot=False, cpu=90.0)
    s.fa.kod['prices.azure.com'] = 500
    for k in (0, 16, 40):
        p = s.tik('boevoj', T0 + timedelta(minutes=k))
    assert chat(s) == []
    p = s.tik('boevoj', T0 + timedelta(minutes=47))
    ob = chat(s)
    assert len(ob) == 1 and 'цены размеров машин не известны' in ob[0] and not DENGI.search(ob[0].split(': ', 1)[1]), ob
    nichego_ne_slomano(s, p)


def test_k3_net_zakazov_kontrollera_s_30_minuty_tolko_esli_fajl_podklyuchen(s, tmp_path):
    s.fa.vm('vm1', cpu=90.0)
    zak = tmp_path / 'zakazy.json'                                                    # подключён, но нет файла — защита «не из заказов» молчит: К3
    s.tik('boevoj', T0, zakazy=zak)
    assert chat(s) == []
    s.tik('boevoj', T0 + timedelta(minutes=20), zakazy=zak)
    assert chat(s) == []
    s.tik('boevoj', T0 + timedelta(minutes=31), zakazy=zak)
    s.tik('boevoj', T0 + timedelta(minutes=40), zakazy=zak)
    ob = chat(s)
    assert len(ob) == 1 and '❗ заказы контроллера не читаются уже 31 мин' in ob[0], ob
    zak.write_text(json.dumps(dict(teg_job=['z113-1'], puls_ts=(T0 + timedelta(minutes=50)).isoformat())))
    s.tik('boevoj', T0 + timedelta(minutes=50), zakazy=zak)
    assert len(chat(s)) == 2 and 'заказы контроллера снова читаются (не читались 50 мин)' in ' '.join(chat(s)), chat(s)


def test_k3_zakazy_ne_podklyucheny_tiho_kak_sejchas_v_prode(s):
    """Сегодня сторож запущен без --zakazy: К3 нет, чтобы не шуметь каждые полчаса; но это ❗ директору (файл заказов никто не пишет) — см. отчёт."""
    s.fa.vm('vm1', cpu=90.0)
    for k in (0, 31, 70):
        s.tik('boevoj', T0 + timedelta(minutes=k))
    assert not any('заказы контроллера' in t for t in chat(s))


# ── К4: отказ действия ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_k4_deystvie_ne_proshlo_v_chat_odna_stroka_ne_udalos_bez_vyklyuchil(s):
    s.fa.vm('vm1', minut=60 * 7, cpu=90.0)                                            # живёт дольше срока — сторож хочет освободить
    s.fa.kod['/deallocate'] = 403
    s.tik('boevoj')
    ob = chat(s)
    assert any('не удалось' in t for t in ob), ob
    assert not any(t.startswith(('освободить', 'остановлено', 'выключил')) for t in ob), ob
    assert s.fa.vms[vmid('vm1')]['run'] is True


# ── чтение → боевой без ложного снятия прав ─────────────────────────────────────────────────────────────────────────────────────────────

def test_chitat_potom_boevoj_ne_snimaet_prava_po_staroj_zapisi(s):
    """Сутки в чтении: три срабатывания в разное время дают запись «снять права» (в чтении — только запись «сняла бы»). Потом причины убрали, включили боевой:
    первый боевой тик права НЕ снимает и не говорит о снятии (шаг 0 совета; без раздельных ключей чтения и боевого этот тест падает)."""
    ids = [f'{OBL}/providers/Microsoft.CognitiveServices/accounts/oai-chuzhaya-{i}' for i in range(3)]
    for i, oai_id in enumerate(ids):
        s.fa.oai[oai_id] = ['gpt-x']
        s.fa.oai_tegi[oai_id] = {}
        p = s.tik('chitat', T0 + timedelta(hours=i))
    c = G.otkryt(str(s.t / 'g.sqlite'))
    assert c.execute("SELECT v FROM sostoyanie WHERE k='rol_snyata_ch'").fetchone(), 'сценарий не воспроизвёл запись «снять права» в чтении'
    assert s.fa.zapisi() == [] and chat(s) == []                                      # в чтении ни действий, ни слов
    for oai_id in ids:
        del s.fa.oai[oai_id]                                                          # причины убрали (владелец сам удалил учётки)
    p = s.tik('boevoj', T0 + timedelta(hours=5))
    assert not p.get('rol') and p['rol_snyata'] is False, p                           # права контроллера целы
    assert s.fa.roli == [] and s.fa.zapisi() == []                                    # и роль не удалялась ни одним вызовом
    assert not any('Contributor' in t for t in chat(s)), chat(s)


def test_ekran_bota_k3_zakazy_slovami_i_vid_k3_pravitsya_na_meste():
    import tools.azure.bot.trevogi_ekran as TE
    from tools.azure.bot import klyuch_bot as B
    t = str(TE.razobrat("❗ заказы контроллера не читаются уже 35 мин: файл заказов не читается; защита «ресурс не из заказов контроллера» не работает"))
    assert "Заказы контроллера не читаются уже 35 мин" in t and "Чинит директор" in t and not DENGI.search(t)
    assert "Заказы контроллера снова читаются" in str(TE.razobrat("заказы контроллера снова читаются (не читались 50 мин)"))
    assert {v[0] for v in B.Bot.K3_VIDY} >= {"k3", "k3_gpt", "k3_servisy", "k3_ceny", "k3_zakazy"}
