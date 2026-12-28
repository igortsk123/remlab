"""Z182-n3 (владелец, ❓472 «да»): узкий боевой режим сторожа — «⛔ Остановить сервис» в боте реально останавливает.
Флаг `boevoj_ostanovka` в файле порогов при режиме `chitat`: сторож останавливает ТОЛЬКО выключенное владельцем (`servisy_vkl`): сервисы плана №4–12 и CPU-машину.
Не гасит никогда: ресурс с меткой защиты (прод-сайт), CPU-машину во время прогона без слова владельца (`cpu_vo_progon`); Salad — не Azure. Откат — флаг false.
Поддельный Azure — стенд боевой части сторожа; настоящих ключей и сети нет."""
import ast
import inspect
import json
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh_boevoj import G, P, T0, s, sv_stend, vmid  # noqa: E402,F401  (фикстура s — из стенда)


def flag(s, **kv):
    p = json.loads(s.porogi.read_text())
    p.update(kv)
    s.porogi.write_text(json.dumps(p))


def vykl(s, **servisy):
    flag(s, servisy_vkl=servisy)


def cpu1(s, cpu=1.0, tegi=None, **kw):
    """CPU-машина: метка сервиса «2:…» и job, размер не видеокарта; `cpu` — загрузка процессора за 20 минут."""
    s.fa.vm('remlab-cpu1', tag='cpu1', sku='Standard_D16as_v5', spot=False, cpu=cpu, **kw)
    i = vmid('remlab-cpu1')
    ish = s.fa._resursy

    def res():
        out = ish()
        for r in out:
            if r['id'] == i:
                r['tags'] = dict({'job': 'cpu1', 'remlab-servis': '2:cpu1'}, **(tegi or {}))
        return out
    s.fa._resursy = res
    return i


def zapisi(s):
    return [(m, u.rsplit('/', 1)[-1].split('?')[0]) for m, u in s.fa.zapisi()]


def log_ostanovok(s):
    p = s.zh.parent / 'ostanovki.log'
    return [json.loads(x) for x in open(p, encoding='utf-8')] if p.exists() else []


def posle(s, minut):
    return T0 + timedelta(minutes=minut)


# ── флаг: без него — как раньше ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_bez_flaga_chitat_nichego_ne_ostanavlivaet(s):
    sv_stend(s, 12, ras=1.0)
    vykl(s, postgres=False)
    s.tik('chitat')
    s.tik('chitat', posle(s, 2))
    assert s.fa.zapisi() == [] and log_ostanovok(s) == [] and json.loads(s.puls.read_text())['ostanovki'] == 'net'


@pytest.mark.parametrize('znachenie', ['true', 1, 'да', None, [], {}])
def test_flag_tolko_yavnoe_true(s, znachenie):
    sv_stend(s, 12, ras=1.0)
    vykl(s, postgres=False)
    flag(s, boevoj_ostanovka=znachenie)
    s.tik('chitat')
    assert s.fa.zapisi() == []
    assert G.boevoj_ostanovka({'boevoj_ostanovka': znachenie}) is False and P.boevoj_ostanovka({'boevoj_ostanovka': znachenie}) is False
    assert P.proverit(dict(P.PO_UMOLCHANIYU, boevoj_ostanovka=znachenie)) != []        # не bool — файл порогов негоден


def test_flag_proveren_porogami_i_dve_kopii_soglasny():
    for p in (None, {}, {'boevoj_ostanovka': True}, {'boevoj_ostanovka': False}, {'cpu_vo_progon': True}, {'cpu_vo_progon': 'x'}):
        assert G.boevoj_ostanovka(p) == P.boevoj_ostanovka(p) and G.cpu_vo_progon(p) == P.cpu_vo_progon(p), p
    assert P.proverit(dict(P.PO_UMOLCHANIYU, boevoj_ostanovka=True, cpu_vo_progon=False)) == []


# ── сервис плана: остановка настоящая, после выключателя, с записью и сообщением ────────────────────────────────────────────────────────
def test_flag_vklyuchen_vyklyuchennyj_postgres_ostanavlivaetsya_po_nastoyashchemu(s):
    sv_stend(s, 12, ras=1.0)
    s.tik('chitat')
    assert s.fa.zapisi() == []                                                       # выключателя нет — ничего
    flag(s, boevoj_ostanovka=True)
    s.tik('chitat', posle(s, 1))
    assert s.fa.zapisi() == []                                                       # сервис включён — ничего, даже при флаге
    vykl(s, postgres=False)
    flag(s, boevoj_ostanovka=True, servisy_vkl={'postgres': False})
    s.tik('chitat', posle(s, 2))
    assert zapisi(s) == [('POST', 'stop')]
    t = ' '.join(s.outbox())
    assert '⛔ Остановка по вашей кнопке: PostgreSQL' in t and 'remlab-pg-uk' in t and 'Данные и диски не удаляются' in t, t
    assert '[чтение' not in t.split('⛔ Остановка')[1].split('\n')[0]                 # это настоящая остановка, не «сделал бы»
    lg = log_ostanovok(s)
    assert len(lg) == 1 and lg[0]['servis'] == 'PostgreSQL' and lg[0]['resurs'] == 'remlab-pg-uk' and 'выключатель' in lg[0]['prichina'] and lg[0]['ts']
    assert any('Остановка по вашей кнопке' in z for z in s.zhurnal())
    assert json.loads(s.puls.read_text())['ostanovki'] == 'boevye'
    s.tik('chitat', posle(s, 5))
    assert len(zapisi(s)) == 1 and len(log_ostanovok(s)) == 1                          # второй раз не гасим и не пишем: уже остановлено


def test_otkat_flagom_ostanovki_prekrashchayutsya(s):
    sv_stend(s, 12, ras=1.0)
    flag(s, boevoj_ostanovka=False, servisy_vkl={'postgres': False})
    s.tik('chitat')
    s.tik('chitat', posle(s, 2))
    assert s.fa.zapisi() == [] and log_ostanovok(s) == []


def test_tolko_vyklyuchennoe_drugie_servisy_i_vse_ostalnoe_ne_trogaem(s):
    sv_stend(s, 12, ras=1.0)
    s.fa.servis('Microsoft.Storage/storageAccounts', 'remlabblobhot', 5, kind='StorageV2')
    s.fa.vm('vm-gpu', tag='z113-1', sku='Standard_NC24ads_A100_v4', cpu=0.5)         # простаивающая видеокарта: полный боевой её освободил бы, узкий — нет
    flag(s, boevoj_ostanovka=True, servisy_vkl={'postgres': False})
    s.tik('chitat')
    s.tik('chitat', posle(s, 2))
    assert [u for _, u in zapisi(s)] == ['stop']                                         # только база; blob и видеокарта — нет
    assert s.fa.vms[vmid('vm-gpu')]['run'] is True


def test_sejf_i_drugie_servisy_bez_dejstviya_ostayutsya_trevogoj(s):
    i = s.fa.servis('Microsoft.KeyVault/vaults', 'remlab-kv-uk', 10)
    flag(s, boevoj_ostanovka=True, servisy_vkl={'sejf': False})
    s.tik('chitat')
    assert s.fa.zapisi() == [] and i in s.fa.sv and log_ostanovok(s) == []


# ── исключения: не гасить никогда ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_resurs_s_metkoj_zashchity_ne_gasitsya_nikogda_i_vladelec_ob_etom_znaet(s):
    sv_stend(s, 12, ras=1.0, tegi={'remlab-servis': '12:prod', 'remlab-zashchita': 'prod-sajt'})
    flag(s, boevoj_ostanovka=True, servisy_vkl={'postgres': False})
    for k in range(4):
        s.tik('chitat', posle(s, 2 * k))
    assert s.fa.zapisi() == [] and log_ostanovok(s) == []
    t = ' '.join(s.outbox())
    assert t.count('метка защиты') == 1, t                                                # сказали один раз, не каждую минуту


def test_metka_servisa_prod_tozhe_zashchita():
    assert G.zashchishchen({'teg_servis': 'prod-sajt'}) and G.zashchishchen({'zashchita': True}) and G.zashchishchen({'teg_servis': 'Site:remlab'})
    assert not G.zashchishchen({'teg_servis': '12:remlab-pg-uk'}) and not G.zashchishchen({})


def test_cpu_vo_vremya_progona_ne_gasitsya_bez_slova_vladeltsa(s):
    cpu1(s, cpu=40.0)
    flag(s, boevoj_ostanovka=True, servisy_vkl={'cpu': False})
    p = s.tik('chitat')
    assert s.fa.zapisi() == [] and p['progon_zhdet'] == {'resurs': 'remlab-cpu1', 'cpu_pct': 40.0}
    t = ' '.join(s.outbox())
    assert 'идёт прогон' in t and 'Всё равно остановить' in t and 'remlab-cpu1' in t, t
    s.tik('chitat', posle(s, 3))
    assert s.fa.zapisi() == [] and ' '.join(s.outbox()).count('идёт прогон') == 1       # предупреждение не чаще раза в 6 часов
    assert s.fa.vms[vmid('remlab-cpu1')]['run'] is True


def test_cpu_s_razresheniem_vo_vremya_progona_ostanavlivaetsya_i_eto_zapisano(s):
    cpu1(s, cpu=40.0)
    flag(s, boevoj_ostanovka=True, cpu_vo_progon=True, servisy_vkl={'cpu': False})
    s.tik('chitat')
    assert zapisi(s) == [('POST', 'deallocate')] and s.fa.vms[vmid('remlab-cpu1')]['run'] is False
    lg = log_ostanovok(s)
    assert len(lg) == 1 and lg[0]['servis'] == 'CPU-машина' and 'вопреки прогону' in lg[0]['prichina']
    assert 'вопреки идущему прогону' in ' '.join(s.outbox())


def test_cpu_prostaivaet_ostanavlivaetsya_bez_predupr(s):
    cpu1(s, cpu=1.0)
    flag(s, boevoj_ostanovka=True, servisy_vkl={'cpu': False})
    p = s.tik('chitat')
    assert zapisi(s) == [('POST', 'deallocate')] and p['progon_zhdet'] is None
    assert 'идёт прогон' not in ' '.join(s.outbox()) and 'вопреки' not in log_ostanovok(s)[0]['prichina']
    assert 'удал' not in json.dumps(log_ostanovok(s), ensure_ascii=False)               # машина освобождается, не удаляется
    assert s.fa.vms[vmid('remlab-cpu1')]['run'] is False and vmid('remlab-cpu1') in s.fa.vms


def test_cpu_metrik_net_znachit_zanyata_bezopasnee(s):
    cpu1(s, cpu=1.0, tochki=3)                                                              # метрики запаздывают: точек мало — загрузки не знаем
    flag(s, boevoj_ostanovka=True, servisy_vkl={'cpu': False})
    p = s.tik('chitat')
    assert s.fa.zapisi() == [] and p['progon_zhdet']['cpu_pct'] is None


def test_cpu_vklyuchen_nikogda_ne_gasitsya_dazhe_pri_flage_i_progone(s):
    cpu1(s, cpu=1.0)
    flag(s, boevoj_ostanovka=True, cpu_vo_progon=True)
    s.tik('chitat')
    assert s.fa.zapisi() == []


def test_cpu_s_metkoj_zashchity_ne_gasitsya_dazhe_s_razresheniem(s):
    cpu1(s, cpu=1.0, tegi={'remlab-zashchita': '1'})
    flag(s, boevoj_ostanovka=True, cpu_vo_progon=True, servisy_vkl={'cpu': False})
    s.tik('chitat')
    assert s.fa.zapisi() == [] and log_ostanovok(s) == [] and 'метка защиты' in ' '.join(s.outbox())


def test_cpu_ne_gasnet_tri_popytki_i_tishina(s):
    cpu1(s, cpu=1.0)
    s.fa.deallocate_ne_gasit = True
    flag(s, boevoj_ostanovka=True, servisy_vkl={'cpu': False})
    for k in range(8):
        s.tik('chitat', posle(s, 2 * k))
    assert [m for m, _ in zapisi(s)].count('POST') == 3                                  # не больше трёх попыток, не долбим Azure


def test_cpu_ne_svoya_gruppa_ne_trogaem(s):
    s.fa.vm('chuzhaya', tag='cpu1', sku='Standard_D16as_v5', spot=False, cpu=1.0, obl='/subscriptions/x/resourceGroups/Drugaya')
    flag(s, boevoj_ostanovka=True, servisy_vkl={'cpu': False})
    s.tik('chitat')
    assert s.fa.zapisi() == []


# ── границы кода ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_v_kode_ostanovok_net_udaleniya_salad_i_klyuchej():
    src = ''
    for f in (G.uzkie_ostanovki, G.ostanovka_zapisat):                                      # код без строки-описания: в ней про Salad честно сказано, что её тут нет
        uzel = ast.parse(inspect.getsource(f)).body[0]
        uzel.body = uzel.body[1:]
        src += ast.unparse(uzel)
    for zapret in ('DELETE', 'delete', 'salad', 'Salad', 'clore', 'rmtree', 'os.environ', 'SECRET', 'secret'):
        assert zapret not in src, zapret


def test_zhurnal_ostanovok_bez_sekretov_i_tolko_imena(s):
    cpu1(s, cpu=1.0)
    sv_stend(s, 12, ras=1.0)
    flag(s, boevoj_ostanovka=True, servisy_vkl={'cpu': False, 'postgres': False})
    s.tik('chitat')
    s.tik('chitat', posle(s, 2))
    tekst = open(s.zh.parent / 'ostanovki.log', encoding='utf-8').read()
    assert 'Zq~SEKRET' not in tekst and '/subscriptions/' not in tekst and len(log_ostanovok(s)) == 2


def test_polnyj_boevoj_rezhim_ne_izmenilsya_flag_ne_mesaet(s):
    sv_stend(s, 12, ras=1.0)
    flag(s, boevoj_ostanovka=True, servisy_vkl={'postgres': False})
    s.tik('boevoj')
    s.tik('boevoj', posle(s, 2))
    assert [u for _, u in zapisi(s)] == ['stop'] and log_ostanovok(s) == []                # полный режим — своя дорога (К1 после чтения), узкая не вмешивается
    assert json.loads(s.puls.read_text())['ostanovki'] == 'net'


def test_proba_s_flagom_ne_hodit_v_set(s):
    flag(s, boevoj_ostanovka=True, servisy_vkl={'postgres': False})

    def net(*a, **k):
        raise AssertionError('сеть в пробе')
    s.tik('proba', http=net)
    assert s.fa.vyzovy == []
