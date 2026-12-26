"""Сторож remlab-guard, пробный режим (Z113, план azure-01 §3а): поддельный Azure из файлов, действия только «сделал бы»."""
import ast
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STOROZH = os.path.join(KORNI, 'tools', 'azure', 'storozh')
sys.path.insert(0, STOROZH)
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'kontroller'))
import kontroller as K  # noqa: E402
import porogi as P  # noqa: E402
import remlab_guard as G  # noqa: E402

T0 = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
CENY = {'Standard_NC24ads_A100_v4|spot': 0.93, 'Standard_NV36ads_A10_v5|spot': 0.74, 'Standard_D8as_v5|spot': 0.074,
        'Standard_NC48ads_A100_v4|spot': 1.87, 'ca_vcpu_s': 3.4e-05, 'ca_gib_s': 4e-06, 'blob_hot_gb_mes': 0.0192}
POROGI = json.loads(json.dumps(P.PO_UMOLCHANIYU))


def vm(id_, sku='Standard_NC24ads_A100_v4', nach=T0, **kw):
    d = dict(id=id_, tip='vm', sku=sku, spot=True, rabotaet=True, nachalo=nach.isoformat(), teg_job=f'z113-{id_}', cpu_pct=90, set_mb_min=50)
    d.update(kw)
    return d


def zak(now, *teg):
    return dict(puls_ts=now.isoformat(), teg_job=list(teg))


class Stor:
    def __init__(self, tmp_path):
        self.c = G.otkryt(str(tmp_path / 'g.sqlite'))
        self.puls = str(tmp_path / 'heartbeat')
        self.zh = str(tmp_path / 'alerts.log')

    def tik(self, now, resursy, zakazy='vse', azure_ok=True, **snimok):
        if zakazy == 'vse':
            zakazy = zak(now, *[r.get('teg_job') for r in resursy])
        return G.tik(self.c, now, dict(snimok, azure_ok=azure_ok, resursy=resursy), CENY, POROGI, zakazy, self.puls, self.zh)

    def zhurnal(self):
        return [json.loads(x)['stroka'] for x in open(self.zh, encoding='utf-8')] if os.path.exists(self.zh) else []


@pytest.fixture
def g(tmp_path):
    return Stor(tmp_path)


def test_otpechatok_kak_u_kontrollera():
    assert G.otpechatok(POROGI) == P.otpechatok(P.PO_UMOLCHANIYU)


def test_rashod_na_sejchas_po_minutam_arendy(g):
    a = vm('a')
    g.tik(T0, [a])
    r = g.tik(T0 + timedelta(hours=1), [a])
    assert r['chas'] == pytest.approx(0.93, rel=1e-6) and r['novye'] == [] and r['schetchik'] == 0
    r = g.tik(T0 + timedelta(hours=5), [a])                                          # сторож молчал 4 ч: в «последний час» — только час
    assert r['chas'] == pytest.approx(0.93, rel=1e-6) and r['sutki'] == pytest.approx(0.93 * 5, rel=1e-6) and r['novye'] == []
    b = vm('b', sku='Standard_D8as_v5', nach=T0 + timedelta(hours=5, minutes=30))   # пришла посреди интервала — с её начала
    r = g.tik(T0 + timedelta(hours=6), [a, b])
    assert r['sutki'] == pytest.approx(0.93 * 6 + 0.074 * 0.5, rel=1e-6)


def test_prostoj_odin_raz_na_zapusk(g):
    a = vm('a', cpu_pct=1, set_mb_min=0.1)
    assert g.tik(T0 + timedelta(minutes=10), [a])['novye'] == []                      # 10 мин — ещё не простой
    r = g.tik(T0 + timedelta(minutes=21), [a])
    assert [n['prichina'] for n in r['novye']] == ['простой ≥ 20 мин'] and r['schetchik'] == 1
    assert g.tik(T0 + timedelta(minutes=22), [a])['novye'] == []                     # тот же запуск — не второй раз
    assert any(s.startswith('[проба: сделал бы] освободить: a') for s in g.zhurnal())


def test_neizvestnyj_resurs(g):
    r = g.tik(T0, [vm('a', teg_job=None), dict(id='x', tip='blob', rabotaet=False), dict(id='y', tip='cosmosdb')], zakazy=zak(T0))
    d = {n['resurs']: n['deistvie'] for n in r['novye']}
    assert d['a'] == 'остановить' and d['y'] == 'не трогать, ❗' and 'x' not in d


def test_tretie_srabatyvanie_snimaet_rol_i_vozvrat(g, tmp_path):
    a = vm('a', nach=T0 - timedelta(hours=7))                                         # старше 6 ч
    b = vm('b', sku='Standard_NC48ads_A100_v4', nach=T0 + timedelta(minutes=1))       # вторая A100
    r = g.tik(T0 + timedelta(minutes=2), [a, b, vm('c', sku='Standard_NV36ads_A10_v5', teg_job='chuzhoj', nach=T0 - timedelta(minutes=30))], zakazy=zak(T0, 'z113-a', 'z113-b'))
    assert r['schetchik'] >= 3 and r['rol_snyata']
    assert any('снять Contributor' in s for s in g.zhurnal())
    assert json.load(open(g.puls))['rol_snyata'] is True
    (tmp_path / 'p.json').write_text(json.dumps(POROGI))
    assert G.main(['--baza', str(tmp_path / 'g.sqlite'), '--porogi', str(tmp_path / 'p.json'), '--puls', g.puls, '--zhurnal', g.zh,
                   '--sejchas', (T0 + timedelta(minutes=5)).isoformat(), 'vernut-rol']) == 0
    r = g.tik(T0 + timedelta(minutes=6), [])
    assert r['schetchik'] == 0 and not r['rol_snyata']                               # вернул владелец — счёт с нуля


def test_dva_srabatyvaniya_rol_ostaetsya(g):
    r = g.tik(T0, [vm('a', nach=T0 - timedelta(hours=7))])
    assert r['schetchik'] == 1 and not r['rol_snyata']
    r = g.tik(T0 + timedelta(minutes=1), [vm('b', teg_job=None)], zakazy=zak(T0))
    assert r['schetchik'] == 2 and not r['rol_snyata'] and 'счётчик 2 из 3 — осталась одна попытка' in r['stroki']
    r = g.tik(T0 + timedelta(days=1, minutes=2), [vm('c', teg_job=None, nach=T0 + timedelta(days=1))], zakazy=zak(T0 + timedelta(days=1)))
    assert r['schetchik'] == 1                                                         # окно скользящее: старые ушли


def test_denezhnyj_predel_srazu(g):
    g.c.execute('INSERT INTO rashod VALUES (?,?,?,?)', ((T0 - timedelta(hours=3)).isoformat(), 111, 'a', 'аренда'))
    r = g.tik(T0, [])
    assert r['rol_snyata'] and any('СРАЗУ' in s and 'сутки 111.00 > 110' in s for s in r['stroki'])


def test_mesyac_i_srok(g, tmp_path):
    g.c.execute("INSERT INTO vvod VALUES (?, 'sroki', ?)", (T0.isoformat(), json.dumps(dict(start='2026-12-20T00:00:00+00:00', konec=(T0 + timedelta(days=1)).isoformat()))))
    r = g.tik(T0, [])
    assert r['rol_snyata'] and any('до конца кредита меньше 2 дней' in s for s in r['stroki'])


def test_azure_ne_chitaetsya_pri_platnyh(g):
    g.tik(T0, [vm('a')])
    r = g.tik(T0 + timedelta(minutes=10), [], azure_ok=False)
    assert not r['rol_snyata'] and 'Azure не читается' in r['stroki'] and r['azure_ok'] is False
    r = g.tik(T0 + timedelta(minutes=16), [], azure_ok=False)
    assert r['rol_snyata']


def test_kontroller_molchit_pri_gpu(g):
    r = g.tik(T0, [vm('a'), vm('d', sku='Standard_D8as_v5')], zakazy=None)
    assert [(n['resurs'], n['prichina']) for n in r['novye']] == [('a', 'контроллер молчит, видеокарта работает')]


def test_hranilishche_ne_udalyat(g):
    r = g.tik(T0, [], hranilishche=dict(blob_hot_gb=1200))
    assert r['novye'][0]['deistvie'].startswith('не удалять')
    assert g.tik(T0 + timedelta(minutes=1), [], hranilishche=dict(blob_hot_gb=1300))['novye'] == []    # то же превышение — не второй раз


def test_rashod_vyshe_normy_gasit_vinovnika(g):
    g.c.execute('INSERT INTO rashod VALUES (?,?,?,?)', ((T0 - timedelta(minutes=30)).isoformat(), 11, None, 'x'))
    r = g.tik(T0, [vm('a'), vm('d', sku='Standard_D8as_v5')])
    assert [(n['resurs'], n['deistvie']) for n in r['novye']] == [('a', 'освободить виновника')]


# ── Z113 2.2 (P0-1): счёт срабатываний — по инцидентам, а не по часам ──────────────────────────────────────────────────────────────────────
def test_incident_odin_cherez_granitsu_chasa_ne_schitaetsya_tri_raza(g):
    """Расход выше нормы, гасить нечего (машин нет): раньше ключ содержал час → каждый час «новое» срабатывание, на третьем у контроллера снимали право. Теперь это один инцидент."""
    g.c.execute('INSERT INTO rashod VALUES (?,?,?,?)', ((T0 - timedelta(minutes=30)).isoformat(), 80, None, 'x'))
    novye = []
    for k in range(0, 31):                                                         # 5 часов, тик раз в 10 минут, через несколько границ часа
        r = g.tik(T0 + timedelta(minutes=10 * k), [])
        novye += r['novye']
    assert len(novye) == 1 and novye[0]['deistvie'] == 'освободить виновника', novye
    assert r['schetchik'] == 1 and not r['rol']                                    # права не сняты


def test_dva_raznyh_resursa_dva_incidenta(g):
    g.c.execute('INSERT INTO rashod VALUES (?,?,?,?)', ((T0 - timedelta(minutes=30)).isoformat(), 11, None, 'x'))
    r1 = g.tik(T0, [vm('a'), vm('d', sku='Standard_D8as_v5')])
    r2 = g.tik(T0 + timedelta(minutes=1), [vm('d', sku='Standard_D8as_v5')])        # «a» освобождена, виновник теперь другой ресурс — отдельный инцидент
    assert [n['resurs'] for n in r1['novye']] == ['a'] and [n['resurs'] for n in r2['novye']] == ['d'] and r2['schetchik'] == 2


def test_incident_zakryvaetsya_posle_okna_i_probnyj_s_boevym_razdeleny(g):
    c = g.c
    assert G.incident_prodolzhaetsya(c, T0, 'r', 'расход выше нормы: час 1', 'chitat') is False                  # открыт
    assert G.incident_prodolzhaetsya(c, T0 + timedelta(minutes=10), 'r', 'расход выше нормы: час 2', 'chitat') is True      # причина та же, цифры другие
    assert G.incident_prodolzhaetsya(c, T0 + timedelta(minutes=10), 'r', 'расход выше нормы: час 2', 'boevoj') is False    # боевой — отдельный
    assert G.incident_prodolzhaetsya(c, T0 + timedelta(minutes=10), 'r2', 'расход выше нормы: час 2', 'chitat') is False    # другой ресурс — другой
    assert G.incident_prodolzhaetsya(c, T0 + timedelta(minutes=10), 'r', 'нет в заказах контроллера', 'chitat') is False   # другая причина — другой
    assert G.incident_prodolzhaetsya(c, T0 + timedelta(minutes=10 + G.OKNO_INCIDENTA_MIN), 'r', 'расход выше нормы: час 3', 'chitat') is True    # ровно окно — ещё тот же
    assert G.incident_prodolzhaetsya(c, T0 + timedelta(minutes=10 + 2 * G.OKNO_INCIDENTA_MIN + 1), 'r', 'расход выше нормы: час 4', 'chitat') is False   # перерыв больше окна — закрыт, снова открыт


def test_puls_storozha_prinimaet_kontroller(g, tmp_path):
    """Связка: пульс сторожа — контроллер больше не пишет «сторож молчит»; другие пороги у сторожа — отказ.
    Пробный сторож (`proba`) гасить не умеет — контроллер ему не верит; боевой (тот же пульс с `rezhim=boevoj`) — верит (Z113, k6)."""
    g.tik(T0, [])
    kc = K.otkryt(str(tmp_path / 'k.sqlite'))
    assert 'не в боевом режиме (proba)' in K.puls_storozha(g.puls, T0 + timedelta(seconds=30), P.PO_UMOLCHANIYU)
    boevoj = tmp_path / 'puls-boevoj'
    boevoj.write_text(json.dumps(dict(json.load(open(g.puls, encoding='utf-8')), rezhim='boevoj')))
    assert K.puls_storozha(str(boevoj), T0 + timedelta(seconds=30), P.PO_UMOLCHANIYU) is None
    assert 'разные' in K.puls_storozha(str(boevoj), T0, dict(P.PO_UMOLCHANIYU, chas=9))
    assert 'молчит' in K.puls_storozha(str(boevoj), T0 + timedelta(minutes=3), P.PO_UMOLCHANIYU)
    kc.close()


def test_tolko_standartnaya_biblioteka_i_bez_azure():
    put = os.path.join(STOROZH, 'remlab_guard.py')
    t = open(put, encoding='utf-8').read()
    for zapret in ('management.azure.com', 'login.microsoftonline', 'azure.env', 'AZURE_CLIENT_SECRET', 'subprocess', 'claude', 'tmux'):
        assert zapret not in t, zapret
    moduli = set()
    for u in ast.walk(ast.parse(t)):
        if isinstance(u, ast.Import):
            moduli |= {a.name.split('.')[0] for a in u.names}
        elif isinstance(u, ast.ImportFrom):
            moduli.add(u.module.split('.')[0])
    # единственное «своё» — azure_storozh (боевая часть рядом), и только ЛЕНИВО внутри функции: проба его не загружает (сети и ключа нет)
    assert moduli - {'azure_storozh'} <= set(sys.stdlib_module_names), moduli - set(sys.stdlib_module_names)
    verh = {a.name for u in ast.parse(t).body if isinstance(u, ast.Import) for a in u.names} | {u.module for u in ast.parse(t).body if isinstance(u, ast.ImportFrom)}
    assert 'azure_storozh' not in verh


def test_odin_resurs_za_prohod_odno_srabatyvanie(g):
    """Живая проба 22.12: одна A100 (старая, простаивает, контроллер молчит) дала +3 и сняла роль за один проход — так нельзя."""
    a = vm('a', nach=T0 - timedelta(hours=7), cpu_pct=1, set_mb_min=0.1)
    r = g.tik(T0, [a], zakazy=None)
    assert len(r['novye']) == 3 and r['schetchik'] == 1 and not r['rol_snyata']


# ── Z113: раннер CI с публичным IP и меткой — не тревога; учётка OpenAI remlab-openai-sc (метка remlab-servis=gpt, job на ней нет) ──
def ip(id_='ip1', job='ci-z113-1', **kw):
    d = dict(id=id_, tip='publichnyj_ip', teg_job=job, rabotaet=False)
    d.update(kw)
    return d


def oai(id_='oai1', job=None, servis='gpt', razv=('gpt-a',)):
    return dict(id=id_, tip='openai', teg_job=job, teg_servis=servis, rabotaet=bool(razv), razv=list(razv), nachalo=T0.isoformat())


def test_ip_rannera_s_metkoj_job_i_zakazom_ne_trevoga(g):
    r = g.tik(T0, [ip(), vm('r1', teg_job='ci-z113-1', sku='Standard_D8as_v5', cpu_pct=90)], zakazy=zak(T0, 'ci-z113-1'))
    assert not [n for n in r['novye'] if 'publichnyj_ip' in str(n)] and r['schetchik'] == 0


def test_ip_bez_metki_job_trevoga_i_schet(g):
    r = g.tik(T0, [ip(job=None)], zakazy=zak(T0))
    n = [n for n in r['novye'] if n['resurs'] == 'ip1']
    assert len(n) == 1 and n[0]['deistvie'] == 'не трогать, ❗' and r['schetchik'] == 1 and 'тег job нет' in str(n[0])


def test_osirotevshij_ip_s_metkoj_trevoga_raz_i_schet_ne_rastet(g):
    r = g.tik(T0, [ip(job='ci-z113-9')], zakazy=zak(T0, 'z113-1'))
    n = [n for n in r['novye'] if n['resurs'] == 'ip1']
    assert len(n) == 1 and n[0]['deistvie'] == 'не трогать, ❗' and 'осиротевший' in str(n[0]) and r['schetchik'] == 0
    r2 = g.tik(T0 + timedelta(minutes=1), [ip(job='ci-z113-9')], zakazy=zak(T0, 'z113-1'))
    assert not [n for n in r2['novye'] if n['resurs'] == 'ip1'] and r2['schetchik'] == 0       # один раз


def test_ip_poka_est_mashina_s_toj_zhe_metkoj_ne_sirota(g):
    r = g.tik(T0, [ip(job='ci-z113-9'), vm('r9', teg_job='ci-z113-9', rabotaet=False)], zakazy=zak(T0, 'z113-1'))   # VM остановлена, но есть
    assert not [n for n in r['novye'] if n['resurs'] == 'ip1']


def test_osirotevshij_ip_ne_proveryaetsya_kogda_zakazov_net(g):
    r = g.tik(T0, [ip(job='ci-z113-9')], zakazy=None)
    assert not [n for n in r['novye'] if n['resurs'] == 'ip1']


def test_uchetka_openai_s_metkoj_remlab_servis_gpt_izvestnaya_net_ostanovki(g):
    r = g.tik(T0, [oai(servis='gpt')], zakazy=zak(T0))
    assert not [n for n in r['novye'] if n['resurs'] == 'oai1'] and r['schetchik'] == 0


@pytest.mark.parametrize('servis', [None, '', 'gpu', 'GPT'])
def test_uchetka_openai_bez_metki_gpt_i_bez_job_neizvestnaya_ostanovit(g, servis):
    r = g.tik(T0, [oai(servis=servis)], zakazy=zak(T0))
    n = [n for n in r['novye'] if n['resurs'] == 'oai1']
    assert len(n) == 1 and n[0]['deistvie'] == 'остановить' and r['schetchik'] == 1


def test_uchetka_openai_s_job_kak_ranshe_izvestnaya(g):
    r = g.tik(T0, [oai(job='z113-o', servis=None)], zakazy=zak(T0))
    assert not [n for n in r['novye'] if n['resurs'] == 'oai1']


# ── Z113: метка remlab-do прошла, а ресурс жив — удаление не прошло (политика «MFA на удаление», сбой таймера) → ❗ владельцу ──
def srok(min_nazad):
    return (T0 - timedelta(minutes=min_nazad)).strftime('%Y-%m-%dT%H:%M:%SZ')


def test_srok_vyshel_a_resurs_zhiv_trevoga_raz_schet_ne_rastet(g):
    r = g.tik(T0, [ip(job='ci-z113-1', teg_do=srok(30)), dict(id='disk1', tip='disk', teg_job='ci-z113-1', teg_do=srok(30), rabotaet=False)],
              zakazy=zak(T0, 'ci-z113-1'))
    n = {x['resurs']: x for x in r['novye']}
    assert set(n) == {'ip1', 'disk1'} and all(x['deistvie'] == 'не трогать, ❗' and 'удаление не прошло' in str(x) for x in n.values())
    assert r['schetchik'] == 0
    r2 = g.tik(T0 + timedelta(minutes=5), [ip(job='ci-z113-1', teg_do=srok(35)), dict(id='disk1', tip='disk', teg_job='ci-z113-1', teg_do=srok(35), rabotaet=False)],
               zakazy=zak(T0, 'ci-z113-1'))
    assert not r2['novye']                                                                    # один раз на ресурс


def test_srok_eshche_ne_vyshel_ili_v_zapase_tishina(g):
    r = g.tik(T0, [ip(job='ci-z113-1', teg_do=srok(-20)), dict(id='disk1', tip='disk', teg_job='ci-z113-1', teg_do=srok(5), rabotaet=False)],
              zakazy=zak(T0, 'ci-z113-1'))
    assert not r['novye']                                                                     # впереди 20 мин; позади 5 мин — в пределах запаса 10 мин


def test_net_metki_remlab_do_ili_net_job_srok_ne_proveryaetsya(g):
    r = g.tik(T0, [ip(job='ci-z113-1'), dict(id='d2', tip='disk', teg_job=None, teg_do=srok(300), rabotaet=False)], zakazy=zak(T0, 'ci-z113-1'))
    assert not [x for x in r['novye'] if x['resurs'] == 'ip1']


@pytest.mark.parametrize('musor', ['вчера', '', '2026-13-40', 'None'])
def test_metka_sroka_nechitaema_trevoga_raz(g, musor):
    r = g.tik(T0, [dict(id='disk1', tip='disk', teg_job='ci-z113-1', teg_do=musor or 'x', rabotaet=False)], zakazy=zak(T0, 'ci-z113-1'))
    n = [x for x in r['novye'] if x['resurs'] == 'disk1']
    assert len(n) == 1 and 'не читается' in str(n[0]) and r['schetchik'] == 0

def test_gpt_lestnica_bez_azure_unit(g):
    ok = dict(ok=True, sutki=31.0, mesyac=100.0, valyuta='USD')
    r = g.tik(T0, [oai(servis='gpt')], zakazy=zak(T0), gpt_schet=ok)
    n = [x for x in r['novye'] if x['resurs'] == 'oai1']
    assert len(n) == 1 and n[0]['deistvie'] == 'остановить' and r['schetchik'] == 0
    r2 = g.tik(T0 + timedelta(minutes=1), [oai(servis='gpt')], zakazy=zak(T0), gpt_schet=ok)
    assert not r2['novye']                                                                                       # один раз на жизнь развёртывания
    r3 = g.tik(T0, [oai(id_='oai2', servis='gpt', razv=())], zakazy=zak(T0), gpt_schet=ok)                       # развёртываний нет — снимать нечего
    assert not [x for x in r3['novye'] if x['resurs'] == 'oai2']
    r4 = g.tik(T0, [oai(id_='oai3', job='z113-o', servis=None)], zakazy=zak(T0), gpt_schet=ok)                   # не наша (без remlab-servis=gpt) — не трогаем
    assert not [x for x in r4['novye'] if x['resurs'] == 'oai3']


def _rez(tmp_path, monkeypatch, d):
    p = tmp_path / 'gpt-rezervy.json'
    p.write_text(d if isinstance(d, str) else json.dumps(d))
    monkeypatch.setattr(G, 'GPT_REZERVY', str(p))
    return p


def _otkr(now, minut, summa=3.0, status='otkryt'):
    return dict(status=status, summa=summa, ts=(now - timedelta(minutes=minut)).isoformat())


def test_rezerv_gpt_starshe_30_min_trevoga_odin_raz_i_gasnet_posle_zakrytiya(g, tmp_path, monkeypatch):
    monkeypatch.setattr(G, 'GPT_REZERVY', str(tmp_path / 'net-takogo.json'))
    g.tik(T0, [])
    assert [x for x in g.zhurnal() if 'резерв GPT' in x] == [] and json.load(open(g.puls))['gpt_rezerv_zastryal'] == 0      # файла нет — тихо
    p = _rez(tmp_path, monkeypatch, {'a': _otkr(T0, 29), 'b': _otkr(T0, 90, 2.0, 'zakryt'), 'c': _otkr(T0, 99, 2.0, 'otpushchen')})
    g.tik(T0, [])
    assert [x for x in g.zhurnal() if 'резерв GPT' in x] == []                                      # 29 мин — рано; закрытые и отпущенные не считаются
    t1 = T0 + timedelta(minutes=2)
    g.tik(t1, [])
    z = [x for x in g.zhurnal() if 'резерв GPT открыт больше 30 мин' in x]
    assert len(z) == 1 and '1 запр. на 3.00 долл.' in z[0] and 'otpustit' in z[0] and json.load(open(g.puls))['gpt_rezerv_zastryal'] == 1
    g.tik(t1 + timedelta(minutes=5), [])
    assert len([x for x in g.zhurnal() if 'резерв GPT открыт' in x]) == 1                           # тот же резерв — не повторять
    p.write_text(json.dumps({'a': dict(_otkr(T0, 29), status='zakryt')}))
    g.tik(t1 + timedelta(minutes=10), [])
    assert json.load(open(g.puls))['gpt_rezerv_zastryal'] == 0
    p.write_text(json.dumps({'a': _otkr(t1, 40, 4.0)}))                                             # тот же номер снова завис — след стёрт, тревога заново
    g.tik(t1 + timedelta(minutes=11), [])
    assert len([x for x in g.zhurnal() if 'резерв GPT открыт' in x]) == 2


def test_rezerv_gpt_ispochennyj_fajl_trevoga_odin_raz(g, tmp_path, monkeypatch):
    _rez(tmp_path, monkeypatch, '{plohoj')
    g.tik(T0, [])
    g.tik(T0 + timedelta(minutes=5), [])
    z = [x for x in g.zhurnal() if 'файл резервов GPT не читается' in x]
    assert len(z) == 1 and 'закрыты по умолчанию' in z[0]
