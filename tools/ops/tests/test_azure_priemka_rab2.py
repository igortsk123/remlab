"""Z113: правки по приёмке rab2 (CHANGES REQUIRED, 25.12): К3 «Azure снова читается» с префиксом чтения, четыре правки со своим тестом (К1-итог, К2-итог, К5 ключ за 14 дней,
К4 «не трогать»), порог К3 GPT 10 мин, К5 «остаток кредита ≤ резерв», К6 «тревога не дошла за 10 мин»."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'storozh'))
from test_azure_bot_klyuch import Mir, _outbox, bot, otvety, PG  # noqa: E402,F401
from test_azure_storozh import CENY, POROGI, T0 as GT0, Stor, g, vm, zak  # noqa: E402,F401
from test_azure_storozh_boevoj import s, vmid, T0 as ST0  # noqa: E402,F401
import remlab_guard as G  # noqa: E402
import strazh_puls as S  # noqa: E402

PREF = {'chitat': '[чтение: сделал бы] ', 'proba': '[проба: сделал бы] '}
NE_CHITAETSYA = 'Azure не читается: нет связи с Azure (сеть)'
SNOVA = 'Azure снова читается (не читался 47 мин)'


def _faily(*pary):
    return [(f'20261225T{i:02d}0000-00.json', dict(ts='x', tekst=t)) for i, t in pary]


def _opros(tmp_path, b, state, *faily):
    _outbox(tmp_path, *faily)
    b.opros(state, sohranit=lambda s_: None)


# ── А. К3 в режимах чтения и пробы: «снова читается» тоже с префиксом ────────────────────────────────────────────────────────────────────────

import pytest  # noqa: E402


@pytest.mark.parametrize('rezhim', ['chitat', 'proba'])
def test_k3_v_chtenii_sboj_snova_snova_sboj_pervoe_pravka_i_novoe(tmp_path, rezhim):
    """Раньше «снова читается» с префиксом не узнавался: K3 не закрывался, и следующий сбой правил старое сообщение без звука."""
    p = PREF[rezhim]
    mir, state = Mir(), {}
    b, _ = bot(tmp_path, mir, outbox=str(tmp_path / 'outbox'))
    _opros(tmp_path, b, state, *_faily((10, p + NE_CHITAETSYA)))
    assert len(otvety(mir)) == 1 and state['k3']['mid'] == 501                                    # первое
    _opros(tmp_path, b, state, *_faily((11, p + SNOVA)))
    prav = [d for m, d in mir.tg if m == 'editMessageText']
    assert len(otvety(mir)) == 1 and len(prav) == 1 and prav[0]['message_id'] == 501 and state['k3'] is None   # правка того же, случай закрыт
    _opros(tmp_path, b, state, *_faily((12, p + NE_CHITAETSYA)))
    assert len(otvety(mir)) == 2 and state['k3']['mid'] == 502                                    # новый сбой — НОВОЕ сообщение со звуком, а не правка старого


# ── Б1 (М4). Итог действия «остановлено/гашу/удаляю» — не К1: на событие одна строка в чат ───────────────────────────────────────────────

def test_itog_deistviya_ne_k1_i_v_chat_odna_stroka_na_sobytie(s):
    for itog in ('остановлено: vm1', 'гашу: vm1 — принято 202', 'удаляю: vm1 — принято 202'):
        assert G.metka_deistviya(itog).k is None and G.dlya_chata([G.metka_deistviya(itog)], None, 'boevoj') == []
    s.fa.vm('vm1', minut=60 * 7, cpu=90.0)                                                         # дольше 6 часов
    s.tik('boevoj', now=ST0)
    s.tik('boevoj', now=ST0 + timedelta(minutes=2))                                                # к этому тику виртуалка уже не работает — исполнитель пишет «остановлено»
    s.tik('boevoj', now=ST0 + timedelta(minutes=4))
    vm1 = [t for t in s.outbox() if 'vm1' in t]
    assert len(vm1) == 1 and vm1[0].startswith('освободить') and not any(t.startswith(('остановлено', 'гашу', 'удаляю')) for t in s.outbox()), s.outbox()


# ── Б2 (М5). Итог «роль Contributor снята» — К2 ───────────────────────────────────────────────────────────────────────────────────────────

def test_itog_roli_snyata_idet_s_metkoj_k2_v_chat_v_boevom_ne_v_chtenii():
    st = G.metka_deistviya('роль Contributor у remlab-controller снята (1)')
    assert st.k == 'К2' and G.dlya_chata([st], None, 'boevoj') == [st] and G.dlya_chata([st], None, 'chitat') == []


# ── Б3 (М13). К5: ключ сторожа — напоминание за 14 дней и раньше, не за 15 ─────────────────────────────────────────────────────────────

def test_k5_klyuch_za_14_dnej_pishet_za_15_molchit(tmp_path):
    for dni, ozhid in ((15, 0), (14, 1)):
        mir = Mir()
        (tmp_path / f'd{dni}').mkdir()
        b, kf = bot(tmp_path / f'd{dni}', mir)
        kf.write_text(f'AZURE_CLIENT_SECRET=x\nAZURE_KEY_EXPIRES={(b.sejchas() + timedelta(days=dni, hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}\n')
        b.napominanie({})
        assert sum('кончится через' in o for o in otvety(mir)) == ozhid, (dni, otvety(mir))
    assert G is not None


# ── Б4 (N11). К4: «не трогать/не удалять» — К4, а не К1 ───────────────────────────────────────────────────────────────────────────────────

def test_ne_trogat_pomecheno_k4(g):
    ip = dict(id='ip1', tip='publichnyj_ip', teg_job=None, rabotaet=False)
    r = g.tik(GT0, [ip], zakazy=zak(GT0))
    st = [x for x in r['stroki'] if 'не трогать' in x]
    assert st and all(x.k == 'К4' for x in st), r['stroki']
    r2 = g.tik(GT0 + timedelta(minutes=1), [vm('a', nach=GT0 - timedelta(hours=7))], zakazy=zak(GT0 + timedelta(minutes=1), 'z113-a'))
    assert [x for x in r2['stroki'] if x.startswith('освободить')] and all(x.k == 'К1' for x in r2['stroki'] if x.startswith('освободить'))


# ── К3 GPT — в чат с 10-й минуты, остальные с 30-й ───────────────────────────────────────────────────────────────────────────────────────

def test_k3_gpt_s_10_minuty_servisy_s_30(g):
    kluch = []
    for k in (0, 5, 9, 10, 11):
        r = g.tik(GT0 + timedelta(minutes=k), [vm('a', nach=GT0)], zakazy=zak(GT0 + timedelta(minutes=k), 'z113-a'),
                  gpt_schet=dict(ok=False, oshibka='счёт токенов не читается'), servisy_schet=dict(ok=False, oshibka='429'))
        kluch += [(k, x) for x in r['stroki'] if getattr(x, 'k', None) == 'К3']
    gpt = [k for k, x in kluch if 'GPT' in x]
    servisy = [k for k, x in kluch if 'сервисов' in x]
    assert gpt == [10] and servisy == [], kluch                                                      # потолки сервисов ещё молчат (30 мин не прошло)


# ── К5: остаток кредита ≤ резерв — раз в сутки ─────────────────────────────────────────────────────────────────────────────────────────────

def test_k5_ostatok_kredita_ne_bolshe_rezerva_raz_v_sutki(tmp_path):
    mir = Mir()
    pf = tmp_path / 'porogi.json'
    b, _ = bot(tmp_path, mir, porogi_file=str(pf))
    nach = b.sejchas()

    def zapisat(ostatok):
        d = dict(PG.PO_UMOLCHANIYU, kredit_ostatok=ostatok, kredit_data=nach.date().isoformat())
        pf.write_text(json.dumps(d))

    st, chislo = {}, len(otvety(mir))
    zapisat(121)
    b.napominanie_ostatka(st)                                                                         # 121 — больше резерва, тишина
    assert len(otvety(mir)) == chislo
    zapisat(120)
    b.napominanie_ostatka(st)
    assert len(otvety(mir)) == chislo + 1 and 'почти кончился' in otvety(mir)[-1] and 'kredit_ostatok' in otvety(mir)[-1]
    b.napominanie_ostatka(st)                                                                         # в тот же день — не повторяем
    assert len(otvety(mir)) == chislo + 1
    b.sejchas = lambda: nach + timedelta(days=1)
    b.napominanie_ostatka(st)                                                                         # на следующий день — снова
    assert len(otvety(mir)) == chislo + 2
    zapisat(500)                                                                                      # пополнили — тишина
    b.napominanie_ostatka(st)
    assert len(otvety(mir)) == chislo + 2


def test_k5_rezerv_iz_fajla_porogov_a_bez_klyucha_120(tmp_path):
    """Z113 2.1: резерв К5 берётся из файла порогов (kredit_rezerv); нет ключа или он негоден — 120, как было. Числа в боте/экране нет."""
    assert PG.kredit_rezerv({}) == 120 and PG.kredit_rezerv(None) == 120
    for plokho in (0, -5, 10 ** 9, True, '500', None):
        assert PG.kredit_rezerv({'kredit_rezerv': plokho}) == 120, plokho
    assert PG.kredit_rezerv({'kredit_rezerv': 500}) == 500 and PG.proverit(dict(PG.PO_UMOLCHANIYU, kredit_rezerv=500)) == []
    assert PG.proverit(dict(PG.PO_UMOLCHANIYU, kredit_rezerv=0))                                      # вне коридора — файл негоден
    mir = Mir()
    pf = tmp_path / 'porogi.json'
    b, _ = bot(tmp_path, mir, porogi_file=str(pf))
    nach = b.sejchas()
    chislo = len(otvety(mir))
    pf.write_text(json.dumps(dict(PG.PO_UMOLCHANIYU, kredit_ostatok=300, kredit_data=nach.date().isoformat())))
    b.napominanie_ostatka({})                                                                         # 300 > 120 и ключа нет — тишина
    assert len(otvety(mir)) == chislo
    pf.write_text(json.dumps(dict(PG.PO_UMOLCHANIYU, kredit_ostatok=300, kredit_data=nach.date().isoformat(), kredit_rezerv=500)))
    b.napominanie_ostatka({})                                                                         # резерв 500 из файла: 300 ≤ 500 — напоминание, и в тексте 500
    assert len(otvety(mir)) == chislo + 1 and '500' in otvety(mir)[-1]


# ── К6: тревога не дошла за 10 минут ────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_k6_trevoga_lezhit_nedostavlennoj_10_minut_odno_soobshchenie_potom_zakryto():
    T = 1_800_000_000.0
    sost, t = S.reshit({}, T, 30, True, zhdet=9)                                                       # 9 минут — ещё тишина
    assert t == []
    sost, t = S.reshit(sost, T + 60, 30, True, zhdet=11)
    assert len(t) == 1 and 'не дошла до вас' in t[0] and '11 мин' in t[0]
    sost, t = S.reshit(sost, T + 300, 30, True, zhdet=16)                                               # повтор не раньше 6 часов
    assert t == []
    sost, t = S.reshit(sost, T + 400, 30, True, zhdet=None)                                            # бот доставил
    assert t == ['✅ Тревоги сторожа снова доходят.']
    sost, t = S.reshit(sost, T + 500, 30, True, zhdet=None)
    assert t == []


def test_k6_chitaet_pole_pulsa_i_ne_ver_musoru(tmp_path):
    p = tmp_path / 'heartbeat'
    for tekst, ozhid in (('{"ts":"x","outbox_zhdet_min":12}', 12), ('{"ts":"x"}', None), ('{"outbox_zhdet_min":"12"}', None), ('{"outbox_zhdet_min":-3}', None),
                         ('{"outbox_zhdet_min":true}', None), ('не json', None)):
        p.write_text(tekst)
        assert S.chitat_dostavku(str(p)) == ozhid, tekst
    assert S.chitat_dostavku(str(tmp_path / 'net')) is None


def test_storozh_pishet_v_puls_vozrast_nedostavlennoj_trevogi(tmp_path):
    papka, sost, puls = tmp_path / 'outbox', tmp_path / 'bot-state.json', tmp_path / 'heartbeat'
    papka.mkdir()
    sejchas = datetime(2026, 12, 25, 12, 30, tzinfo=timezone.utc)
    assert G.outbox_zhdet_min(str(papka), str(sost), sejchas) is None                                     # тревог нет — проверять нечего
    for i, imya in ((0, '20261225T120000-00.json'), (1, '20261225T122000-00.json')):
        (papka / imya).write_text(json.dumps(dict(ts='x', tekst='t')))
    assert G.outbox_zhdet_min(str(papka), str(sost), sejchas) == 30                                      # состояния нет — самая старая считается недоставленной
    sost.write_text(json.dumps(dict(outbox_poslano=['20261225T120000-00.json'])))
    assert G.outbox_zhdet_min(str(papka), str(sost), sejchas) == 10                                      # первая доставлена — ждёт вторая
    sost.write_text(json.dumps(dict(outbox_poslano=['20261225T120000-00.json', '20261225T122000-00.json'])))
    assert G.outbox_zhdet_min(str(papka), str(sost), sejchas) is None
    puls.write_text(json.dumps(dict(ts='x', rezhim='chitat')))
    G.puls_dopolnit(str(puls), outbox_zhdet_min=7)
    assert json.loads(puls.read_text()) == dict(ts='x', rezhim='chitat', outbox_zhdet_min=7)
    G.puls_dopolnit(str(tmp_path / 'net-takogo'), outbox_zhdet_min=7)                                      # нет пульса — молча, без исключения


def test_tik_stornozha_kladet_pole_v_puls_posle_outbox(s):
    s.fa.vm('vm1', minut=60 * 7, cpu=90.0)
    s.tik('boevoj', now=ST0)
    d = s.tik('boevoj', now=ST0 + timedelta(minutes=1))                                                   # К1 уходит в outbox после подтверждения (следующий проход)
    assert d.get('outbox_zhdet_min') is not None and d['outbox_zhdet_min'] >= 0                          # тревога «освободить» лежит, бота нет — возраст виден стражу
