"""Z1646: канал Azure для обогащения (tools/scout/azure_channel.py, enrich.py, openai_budget.py, enrich_azure_proba.py) — КОД ВЫКЛ. Без сети, без базы, без платных вызовов:
HTTP подменён, `env_keys.get` подменён, журнал расхода и правила — во временной папке."""
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

SCOUT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCOUT))
import azure_channel as AZ  # noqa: E402
import enrich as E  # noqa: E402
import enrich_azure_proba as PR  # noqa: E402
import openai_budget as OB  # noqa: E402

PRAVILA = {'vklyucheno': True, 'account': 'remlab-openai-sc', 'deployment': 'gpt-5.6-luna', 'model_version': '2026-07-09', 'api_version': '2025-04-01-preview',
           'daily_cap_usd': 0, 'prices': {'input_per_1m': None, 'output_per_1m': None}, 'fallback_per_request_usd': 0.02}
KLYUCH = 'sekretnyj-klyuch-123'
ADRES = 'https://remlab-openai-sc.openai.azure.com'
OTVET = {'model': 'gpt-5.6-luna-2026-07-09', 'usage': {'prompt_tokens': 4000, 'completion_tokens': 1000},
         'choices': [{'message': {'content': json.dumps({'role': 'диван', 'functional_subtype': 'прямой', 'visual_mass': 'тяжёлая',
                                                          'styles': {'сканди': 'высокая', 'лофт': 'низкая'}, 'style_strength': 'умеренный'})}}]}


class Otvet:
    def __init__(self, d):
        self.d = d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.d).encode()


def oshibka(code, tekst=''):
    return urllib.error.HTTPError('https://x', code, 'err', {}, io.BytesIO(tekst.encode()))


@pytest.fixture
def az(monkeypatch, tmp_path):
    """Правила канала — в временном файле (по умолчанию включён), ключи подменены, сеть — список ответов/ошибок по очереди."""
    f = tmp_path / 'enrich-azure.json'
    f.write_text(json.dumps(PRAVILA), encoding='utf-8')
    monkeypatch.setattr(AZ, 'RULES', str(f))
    monkeypatch.setattr(AZ, '_env', lambda n: {'AZURE_OPENAI_ENDPOINT': ADRES, 'AZURE_OPENAI_API_KEY': KLYUCH}.get(n))
    ctx = type('Ctx', (), {})()
    ctx.f, ctx.zaprosy, ctx.otvety, ctx.son = f, [], [OTVET], []

    def urlopen(req, timeout=0):
        ctx.zaprosy.append(req)
        x = ctx.otvety.pop(0) if len(ctx.otvety) > 1 else ctx.otvety[0]
        if isinstance(x, BaseException):
            raise x
        return Otvet(x)

    monkeypatch.setattr(AZ.urllib.request, 'urlopen', urlopen)
    monkeypatch.setattr(AZ.time, 'sleep', lambda s: ctx.son.append(s))
    ctx.pravila = lambda **kw: ctx.f.write_text(json.dumps({**PRAVILA, **kw}), encoding='utf-8')
    return ctx


MSG = [{'role': 'user', 'content': 'x'}]


# ── репозиторные правила: код ВЫКЛ ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_pravila_v_repo_vyklyucheny_i_modeli_te_zhe():
    r = json.loads((SCOUT / 'rules' / 'enrich-azure.json').read_text(encoding='utf-8'))
    assert r['vklyucheno'] is False and r['deployment'] == 'gpt-5.6-luna' and r['model_version'] == '2026-07-09'
    assert r['account'] == 'remlab-openai-sc' and r['daily_cap_usd'] == 0 and r['prices']['input_per_1m'] is None
    assert AZ.enabled() is False and AZ.payload_meta() is None      # в боевом дереве канал выключен


def test_enabled_tolko_yavnyj_true_i_tolko_luna(az):
    assert AZ.enabled() is True and AZ.enabled('gpt-5.6-terra') is False and AZ.enabled('gpt-6-luna') is False
    for v in (False, 'true', 1, None):
        az.pravila(vklyucheno=v)
        assert AZ.enabled() is False
    az.f.write_text('{не json', encoding='utf-8')
    assert AZ.enabled() is False
    az.f.unlink()
    assert AZ.enabled() is False


def test_payload_meta_kanal_razvyortyvanie_versiya(az):
    assert AZ.payload_meta() == {'channel': 'azure', 'deployment': 'gpt-5.6-luna', 'model_version': '2026-07-09', 'account': 'remlab-openai-sc'}
    assert AZ.payload_meta('gpt-5.6-terra') is None


# ── вызов канала ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_uspeh_adres_razvyortyvaniya_i_zagolovok(az):
    out = AZ.chat(MSG, response_format={'type': 'json_object'}, reasoning_effort='low')
    assert out['model'] == 'gpt-5.6-luna-2026-07-09' and len(az.zaprosy) == 1
    req = az.zaprosy[0]
    assert req.full_url == f'{ADRES}/openai/deployments/gpt-5.6-luna/chat/completions?api-version=2025-04-01-preview'
    assert req.get_header('Api-key') == KLYUCH and req.get_header('Authorization') is None
    tel = json.loads(req.data)
    assert tel['messages'] == MSG and tel['reasoning_effort'] == 'low' and 'model' not in tel


def test_otvet_s_imenem_razvyortyvaniya_bez_versii_tozhe_prinyat(az):
    az.otvety[:] = [dict(OTVET, model='gpt-5.6-luna')]
    assert AZ.chat(MSG)['model'] == 'gpt-5.6-luna'


@pytest.mark.parametrize('model', ['gpt-6-luna', 'gpt-5.6-terra', 'gpt-5.6-luna-2026-01-01', 'gpt-5.6-luna-mini', '', None])
def test_otvet_drugoj_modeli_otkaz(az, model):
    az.otvety[:] = [dict(OTVET, model=model)]
    with pytest.raises(AZ.AzureFatal) as e:
        AZ.chat(MSG)
    assert 'не подменяю' in str(e.value) and KLYUCH not in str(e.value)


def test_otvet_bez_polya_model_otkaz(az):
    az.otvety[:] = [{k: v for k, v in OTVET.items() if k != 'model'}]
    with pytest.raises(AZ.AzureFatal):
        AZ.chat(MSG)


def test_429_potom_uspeh_pauzy_rastut(az):
    az.otvety[:] = [oshibka(429), oshibka(503), OTVET]
    assert AZ.chat(MSG)['model'] == 'gpt-5.6-luna-2026-07-09'
    assert az.son == [5, 10] and len(az.zaprosy) == 3


def test_429_bez_konca_azure_error_posle_tries(az):
    az.otvety[:] = [oshibka(429)]
    with pytest.raises(AZ.AzureError) as e:
        AZ.chat(MSG, tries=4)
    assert not isinstance(e.value, AZ.AzureFatal) and len(az.zaprosy) == 4 and az.son == [5, 10, 20]


def test_pauza_ne_bolshe_60_s(az):
    az.otvety[:] = [oshibka(500)]
    with pytest.raises(AZ.AzureError):
        AZ.chat(MSG, tries=8)
    assert max(az.son) == 60


def test_net_razvyortyvaniya_404_ponyatnaya_stroka_bez_povtora(az):
    az.otvety[:] = [oshibka(404, '{"error": {"code": "DeploymentNotFound"}}')]
    with pytest.raises(AZ.AzureFatal) as e:
        AZ.chat(MSG)
    s = str(e.value)
    assert 'gpt-5.6-luna' in s and 'remlab-openai-sc' in s and 'не подменяю' in s and KLYUCH not in s and ADRES not in s
    assert len(az.zaprosy) == 1 and az.son == []


@pytest.mark.parametrize('code', [401, 403])
def test_dostup_otklonyon_fatal(az, code):
    az.otvety[:] = [oshibka(code)]
    with pytest.raises(AZ.AzureFatal):
        AZ.chat(MSG)
    assert len(az.zaprosy) == 1


def test_400_azure_error_ne_fatal(az):
    az.otvety[:] = [oshibka(400, 'content_filter')]
    with pytest.raises(AZ.AzureError) as e:
        AZ.chat(MSG)
    assert not isinstance(e.value, AZ.AzureFatal)


def test_net_kluchej_i_api_version_fatal(az, monkeypatch):
    monkeypatch.setattr(AZ, '_env', lambda n: None)
    with pytest.raises(AZ.AzureFatal):
        AZ.chat(MSG)
    monkeypatch.setattr(AZ, '_env', lambda n: 'x')
    az.pravila(api_version='')
    with pytest.raises(AZ.AzureFatal):
        AZ.chat(MSG)
    assert az.zaprosy == []


def test_cena_po_tarifu_azure_i_net_tarifa(az):
    assert AZ.cena({'prompt_tokens': 1_000_000, 'completion_tokens': 1_000_000}) is None
    az.pravila(prices={'input_per_1m': 0.2, 'output_per_1m': 1.2})
    assert AZ.cena({'prompt_tokens': 4000, 'completion_tokens': 1000}) == pytest.approx(0.0008 + 0.0012)
    assert AZ.cena(None) == 0.0


# ── enrich.ask: Azure без запасного канала ───────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def ask_env(az, monkeypatch):
    ctx = az
    ctx.gw, ctx.spend = [], []

    def gw_chat(*a, **k):
        ctx.gw.append((a, k))
        return OTVET
    import llm_gateway
    monkeypatch.setattr(llm_gateway, 'chat', gw_chat)
    monkeypatch.setattr(E, '_log_spend', lambda *a, **k: ctx.spend.append((a, k)))
    # настоящий промпт читает style_questions.json — он в .gitignore и в чистой копии/CI его нет; тут проверяется канал, не текст промпта
    monkeypatch.setattr(E, 'body_for', lambda it, model, vision=False: {'model': model, 'messages': [{'role': 'user', 'content': it.get('name', '')}],
                                                                        'response_format': {'type': 'json_object'}, 'reasoning_effort': 'low'})
    ctx.it = {'mid': 1, 'eid': 'a1', 'name': 'Диван', 'cat': 'Диваны', 'price': 1000, 'w': 200, 'd': 90, 'h': 80, 'dia': 0, 'params': {}, 'desc': '', 'img': '', 'role_feed': ''}
    return ctx


def test_ask_azure_vklyuchen_tolko_azure_i_uchyot_kanala(ask_env):
    m = E.ask(ask_env.it, 'k')
    assert m['role'] == 'диван' and ask_env.gw == [] and len(ask_env.zaprosy) == 1
    assert all(r.full_url.startswith(ADRES) for r in ask_env.zaprosy)      # ни одного запроса мимо Azure (общий urlopen — прямой OpenAI тоже прошёл бы здесь)
    (a, k), = ask_env.spend
    assert a[0] == 'gpt-5.6-luna' and a[1] == OTVET['usage'] and k == {'channel': 'azure'}


def test_ask_vyklyuchen_stary_put_azure_ne_zovyotsya(ask_env):
    ask_env.pravila(vklyucheno=False)
    m = E.ask(ask_env.it, 'k')
    assert m['role'] == 'диван' and len(ask_env.gw) == 1 and ask_env.zaprosy == []
    (a, k), = ask_env.spend
    assert k == {} and len(a) == 5      # прежний вызов учёта без канала


def test_ask_terra_idyot_starym_putyom_dazhe_pri_vklyuchyonnom_azure(ask_env):
    E.ask(ask_env.it, 'k', E.MODEL_STRONG)
    assert len(ask_env.gw) == 1 and ask_env.zaprosy == []


def test_ask_fatal_naruzhu_zapasnoj_kanal_ne_vklyuchaetsya(ask_env):
    ask_env.otvety[:] = [oshibka(404)]
    with pytest.raises(AZ.AzureFatal):
        E.ask(ask_env.it, 'k')
    assert ask_env.gw == [] and ask_env.spend == []


def test_ask_sboj_odnoj_kartochki_none_bez_zapasnogo_kanala(ask_env, capsys):
    ask_env.otvety[:] = [oshibka(400)]
    assert E.ask(ask_env.it, 'k') is None
    err = capsys.readouterr().err
    assert ask_env.gw == [] and 'Azure' in err and KLYUCH not in err


def test_ask_otkaz_modeli_i_ne_json(ask_env):
    ask_env.otvety[:] = [dict(OTVET, choices=[{'message': {'refusal': 'нет', 'content': None}}])]
    assert E.ask(ask_env.it, 'k') is None
    ask_env.otvety[:] = [dict(OTVET, choices=[{'message': {'content': 'не json'}}])]
    assert E.ask(ask_env.it, 'k') is None and ask_env.gw == []


# ── запись товара: метка канала ──────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def sql_log(monkeypatch):
    log = []
    monkeypatch.setattr(E, 'sql', lambda q, inp=None: log.append(q) or '')
    monkeypatch.setattr(E, 'quality', lambda r0, m: 0.9)
    monkeypatch.setattr(E, 'flags', lambda r0: [])
    return log


def test_save_s_meta_pomechaet_kanal_i_ne_menyaet_versii(sql_log):
    E.save([({'mid': 1, 'eid': 'a1'}, {}, {'role': 'диван'})], E.MODEL, False, meta={'channel': 'azure', 'model_version': '2026-07-09'})
    q = sql_log[0]
    assert '"meta"' in q and '"channel": "azure"' in q and '2026-07-09' in q
    assert "model_name='gpt-5.6-luna'" in q and f"enrichment_version='{E.ENRICH_VERSION}'" in q


def test_save_bez_meta_kak_ranshe(sql_log):
    E.save([({'mid': 1, 'eid': 'a1'}, {}, {'role': 'диван'})])
    assert '"meta"' not in sql_log[0] and 'azure' not in sql_log[0]


def test_save_meta_vo_vseh_vetkah_payload(sql_log):
    E.save([({'mid': 1, 'eid': 'a1'}, {}, {'role': 'диван'}, {'styles': {}})], E.MODEL, True, meta={'channel': 'azure'})
    assert '"meta"' in sql_log[-1]


def test_run_sync_azure_kanal_v_uchyote_i_meta(monkeypatch, az):
    vyzovy = {}
    monkeypatch.setattr(E, '_budget_allow', lambda *a, **k: vyzovy.setdefault('allow', k) or True)
    monkeypatch.setattr(E, '_key', lambda: (_ for _ in ()).throw(AssertionError('ключ OpenAI не нужен')))
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: {'role': 'диван'})
    monkeypatch.setattr(E, 'extract', lambda it: {})
    monkeypatch.setattr(E, 'quality', lambda r0, m: 0.9)
    monkeypatch.setattr(E, 'save', lambda got, model, vision, **k: vyzovy.setdefault('save', k))
    E.run_sync([{'mid': 1, 'eid': 'a'}])
    assert vyzovy['allow']['channel'] == 'azure' and vyzovy['save']['meta']['channel'] == 'azure'


def test_run_sync_vyklyuchen_kak_ranshe(monkeypatch, az):
    az.pravila(vklyucheno=False)
    vyzovy = {}
    monkeypatch.setattr(E, '_budget_allow', lambda *a, **k: vyzovy.setdefault('allow', k) or True)
    monkeypatch.setattr(E, '_key', lambda: 'k')
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: {'role': 'диван'})
    monkeypatch.setattr(E, 'extract', lambda it: {})
    monkeypatch.setattr(E, 'quality', lambda r0, m: 0.9)
    monkeypatch.setattr(E, 'save', lambda got, model, vision, **k: vyzovy.setdefault('save', k))
    E.run_sync([{'mid': 1, 'eid': 'a'}])
    assert 'channel' not in vyzovy['allow'] and vyzovy['save'] == {}


# ── учёт расхода: openai_budget, канал azure ─────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def uchet(az, monkeypatch, tmp_path):
    monkeypatch.setattr(OB, 'SPEND_LOG', str(tmp_path / 'spend.jsonl'))
    monkeypatch.setattr(OB.subprocess, 'run', lambda *a, **k: None)      # alert.sh не вызываем
    az.zhurnal = lambda: [json.loads(x) for x in (tmp_path / 'spend.jsonl').read_text(encoding='utf-8').splitlines()]
    return az


def test_uchet_azure_po_tarifu_azure_a_ne_openai(uchet):
    uchet.pravila(prices={'input_per_1m': 0.5, 'output_per_1m': 2.0})
    OB.log_spend('gpt-5.6-luna', {'prompt_tokens': 1_000_000, 'completion_tokens': 500_000}, 1, 'ask', channel='azure')
    OB.log_spend('gpt-5.6-luna', {'prompt_tokens': 1_000_000, 'completion_tokens': 500_000}, 1, 'ask')
    az_row, oa_row = uchet.zhurnal()
    assert az_row['channel'] == 'azure' and az_row['cost_usd'] == pytest.approx(1.5)
    assert 'channel' not in oa_row and oa_row['cost_usd'] == pytest.approx(0.2 + 0.6)      # прежний тариф OpenAI не тронут


def test_uchet_azure_bez_tarifa_konservativnaya_otsenka_a_ne_vydumannaya_cena(uchet):
    OB.log_spend('gpt-5.6-luna', {'prompt_tokens': 4000, 'completion_tokens': 1000}, 3, 'ask', channel='azure')
    r, = uchet.zhurnal()
    assert r['cost_usd'] is None and r['est_usd'] == pytest.approx(0.06)      # 3 запроса × 0.02 из правил канала


def test_schyot_azure_otdelno_ot_5_dollarov_openai(uchet):
    uchet.pravila(prices={'input_per_1m': 1.0, 'output_per_1m': 1.0})
    OB.log_spend('gpt-5.6-luna', {'prompt_tokens': 1_000_000, 'completion_tokens': 0}, 1, 'ask', channel='azure')
    OB.log_spend('gpt-5.6-luna', {'prompt_tokens': 1_000_000, 'completion_tokens': 0}, 1, 'ask')
    assert OB.spent_today() == pytest.approx(0.2) and OB.spent_today('azure') == pytest.approx(1.0)
    assert OB.spent_today_step('ask', 'azure') == pytest.approx(1.0) and OB.spent_today_step('ask') == pytest.approx(0.2)


def test_allow_azure_potolok_nol_otpravka_zapreshchena(uchet, capsys):
    assert OB.allow('gpt-5.6-luna', 10, note='enrich sync', channel='azure') is False
    assert 'потолок дня не задан' in capsys.readouterr().out
    r, = uchet.zhurnal()
    assert r['blocked'] is True and r['reason'] == 'azure_cap_off' and r['channel'] == 'azure'


def test_allow_azure_s_potolkom_propuskaet_i_rezhet(uchet):
    uchet.pravila(daily_cap_usd=1.0)
    assert OB.allow('gpt-5.6-luna', 10, note='enrich sync', channel='azure') is True        # 10 × 0.02 = 0.20 ≤ 1.00
    assert OB.allow('gpt-5.6-luna', 100, note='enrich sync', channel='azure') is False      # 100 × 0.02 = 2.00 > 1.00
    assert uchet.zhurnal()[-1]['blocked'] is True


def test_allow_openai_ne_izmenilsya(uchet):
    assert OB.allow('gpt-5.6-luna', 10, note='enrich sync') is True


# ── проба: сверка и таблица, без базы и без сети ─────────────────────────────────────────────────────────────────────────────────────
STARYJ = {'role': 'диван', 'functional_subtype': 'прямой', 'visual_mass': 'тяжёлая', 'styles': {'сканди': 'высокая', 'лофт': 'низкая'}, 'style_strength': 'умеренный'}


def test_sravnit_polya_i_stil():
    s = PR.sravnit(STARYJ, dict(STARYJ))
    assert all(s[f][2] for f in ('role', 'functional_subtype', 'visual_mass', 'style')) and s['style_raznyh'] == 0
    s = PR.sravnit(STARYJ, dict(STARYJ, role='кресло', visual_mass='лёгкая', styles={'сканди': 'средняя', 'лофт': 'низкая'}))
    assert s['role'][:3] == ('диван', 'кресло', False) and s['visual_mass'][2] is False and s['functional_subtype'][2] is True
    assert s['style'][2] is False and s['style_raznyh'] == 1


def test_proba_pishet_tablicu_i_itog_i_ne_trogaet_bazu(monkeypatch, tmp_path, ask_env):
    monkeypatch.setattr(E, 'sql', lambda *a, **k: (_ for _ in ()).throw(AssertionError('проба базу не трогает')))
    it2 = dict(ask_env.it, eid='a2', name='Кресло\tс табуляцией')
    starye = {'1:a1': STARYJ, '1:a2': dict(STARYJ, role='кресло')}
    out = tmp_path / 'p.tsv'
    rows = PR.proba([ask_env.it, it2], starye, lambda m, **k: OTVET, lambda u: 0.002, str(out))
    tx = out.read_text(encoding='utf-8').splitlines()
    assert tx[0].startswith('key\tname\trole_bylo') and len(tx[0].split('\t')) == len(tx[1].split('\t')) == len(tx[2].split('\t'))
    assert '\t' not in tx[2].split('\t')[1] and '# товаров: 2' in tx and '# совпало role: 1 из 2' in tx
    assert any(x.startswith('# токены: вход 8000, выход 2000; расход по тарифу Azure: $0.0040') for x in tx)
    assert [r['key'] for r in rows] == ['1:a1', '1:a2']


def test_proba_bez_tarifa_pishet_chto_cena_ne_poschitana(tmp_path, ask_env):
    out = tmp_path / 'p.tsv'
    PR.proba([ask_env.it], {'1:a1': STARYJ}, lambda m, **k: OTVET, AZ.cena, str(out))
    tx = out.read_text(encoding='utf-8').splitlines()
    assert any('тариф Azure не внесён' in x for x in tx) and tx[1].split('\t')[-1] == ''


def test_proba_sboj_vyzova_ostanavlivaet_probu(tmp_path, ask_env):
    def chat(m, **k):
        raise AZ.AzureFatal('нет развёртывания')
    with pytest.raises(AZ.AzureFatal):
        PR.proba([ask_env.it], {'1:a1': STARYJ}, chat, AZ.cena, str(tmp_path / 'p.tsv'))
    assert not (tmp_path / 'p.tsv').exists()


def test_proba_bez_run_nichego_ne_delaet(monkeypatch, capsys):
    monkeypatch.setattr(PR, 'vybrat', lambda n: (_ for _ in ()).throw(AssertionError('база прочитана без --run')))
    assert PR.main([]) == 2 and 'НЕ ЗАПУСКАТЬ' in capsys.readouterr().out


def test_proba_main_potolok_nol_otkaz_do_bazy(monkeypatch, uchet):
    monkeypatch.setattr(PR, 'vybrat', lambda n: (_ for _ in ()).throw(AssertionError('база прочитана при отказе бюджета')))
    assert PR.main(['--run']) == 3
