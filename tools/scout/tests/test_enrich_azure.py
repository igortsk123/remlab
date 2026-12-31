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
           'daily_cap_usd': 0, 'prices': {'input_per_1m': None, 'output_per_1m': None}, 'fallback_per_request_usd': 0.02,
           'typical_request': {'prompt_tokens': 11300, 'output_tokens': 500}}
TIPOVOJ_ZAPROS = (11300 * 0.2 + 500 * 1.2) / 1e6      # типовой запрос по журналу × тариф luna из openai_prices (допущение, пока тариф Azure не внесён) = 0.00286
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


def proba_para(*a, **k):
    """Z1667: прежние тесты Z1646/Z1661 проверяют ПАРУ вызовов — режим теперь флагом (по умолчанию один вызов)."""
    return PR.proba(*a, rezhim="para", **k)


MSG = [{'role': 'user', 'content': 'x'}]


# ── репозиторные правила: код ВЫКЛ ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_pravila_v_repo_vyklyucheny_i_modeli_te_zhe():
    r = json.loads((SCOUT / 'rules' / 'enrich-azure.json').read_text(encoding='utf-8'))
    assert r['vklyucheno'] is False and r['deployment'] == 'gpt-5.6-luna' and r['model_version'] == '2026-07-09'
    assert r['account'] == 'remlab-openai-sc'
    assert r['daily_cap_usd'] == 0.5      # потолок дня на пробу 10 товаров — слово директора 30.12 21:22; на боевой прогон поднимает директор отдельным решением
    assert r['prices']['input_per_1m'] == 0.20 and r['prices']['output_per_1m'] == 1.20      # тариф Azure (prices.azure.com, розничный, swedencentral, Std Gl)
    assert r['prices']['cached_input_per_1m'] == 0.02 and r['prices']['cache_write_per_1m'] == 0.25
    assert all(w in r['prices']['source'] for w in ('prices.azure.com', 'retail', 'swedencentral', 'Std Gl', 'короткий контекст', '30.12'))      # пометка источника
    assert r['typical_request']['prompt_tokens'] == 11300 and r['typical_request']['output_tokens'] == 500      # типовой вызов по журналу, не 4000/1200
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
    monkeypatch.setattr(E, 'body_for', lambda it, model, vision=False: {'model': model, 'reasoning_effort': 'low', 'response_format': {'type': 'json_object'},
                                                                        'messages': [{'role': 'user', 'content': ([{'type': 'text', 'text': it.get('name', '')}, {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,AA'}}]
                                                                                                                    if vision else it.get('name', ''))}]})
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
    assert r['cost_usd'] is None and r['est_usd'] == pytest.approx(3 * TIPOVOJ_ZAPROS, abs=1e-6)      # 3 запроса × типовой запрос по журналу (11,3k/0,5k), а не 0.02 на запрос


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
    assert OB.allow('gpt-5.6-luna', 10, note='enrich sync', channel='azure') is True        # 10 × 0.00286 = 0.029 ≤ 1.00
    assert OB.allow('gpt-5.6-luna', 400, note='enrich sync', channel='azure') is False      # 400 × 0.00286 = 1.14 > 1.00
    assert uchet.zhurnal()[-1]['blocked'] is True


def test_allow_openai_ne_izmenilsya(uchet):
    assert OB.allow('gpt-5.6-luna', 10, note='enrich sync') is True


# ── проба: сверка и таблица, без базы и без сети ─────────────────────────────────────────────────────────────────────────────────────
STARYJ = {'role': 'диван', 'functional_subtype': 'прямой', 'visual_mass': 'тяжёлая', 'styles': {'сканди': 'высокая', 'лофт': 'низкая'}, 'style_strength': 'умеренный'}


def test_sravnit_polya_i_stil():
    s = PR.sravnit(STARYJ, dict(STARYJ))
    assert all(s[f][2] for f in ('role', 'functional_subtype', 'visual_mass', 'style')) and s['style_raznyh'] == 0
    s = PR.sravnit(STARYJ, dict(STARYJ, role='кресло', visual_mass='лёгкая', styles={'сканди': 'низкая', 'лофт': 'высокая'}))
    assert s['role'][:3] == ('диван', 'кресло', False) and s['visual_mass'][2] is False and s['functional_subtype'][2] is True      # тяжёлая ↔ лёгкая — через ступень
    assert s['style'][2] is False and s['style_raznyh'] == 2      # набор высшей пригодности {сканди} ≠ {лофт}


def test_sravnit_massa_sosednyaya_stupen_i_nabor_stilej():
    assert PR.sravnit(STARYJ, dict(STARYJ, visual_mass='средняя'))['visual_mass'][2] is True      # соседняя ступень — допуск
    assert PR.sravnit(STARYJ, dict(STARYJ, visual_mass=None))['visual_mass'][2] is False
    a = dict(STARYJ, styles={'сканди': 'высокая', 'лофт': 'высокая', 'классика': 'низкая'})
    assert PR.sravnit(a, dict(a, styles={'сканди': 'высокая', 'лофт': 'низкая', 'классика': 'низкая'}))['style'][2] is True      # общих 1 из большего набора 2 — половина, годится
    assert PR.sravnit(a, dict(a, styles={'сканди': 'низкая', 'лофт': 'низкая', 'классика': 'высокая'}))['style'][2] is False
    s = PR.sravnit(STARYJ, dict(STARYJ, style_strength='характерный'))
    assert s['style'][2] is True and s['style_strength'] is False      # характер — отдельный столбец, не в стиле


def test_proba_pishet_tablicu_i_itog_i_ne_trogaet_bazu(monkeypatch, tmp_path, ask_env):
    monkeypatch.setattr(E, 'sql', lambda *a, **k: (_ for _ in ()).throw(AssertionError('проба базу не трогает')))
    it2 = dict(ask_env.it, eid='a2', name='Кресло\tс табуляцией')
    starye = {'1:a1': STARYJ, '1:a2': dict(STARYJ, role='кресло')}
    out = tmp_path / 'p.tsv'
    rows = proba_para([ask_env.it, it2], starye, lambda m, **k: OTVET, lambda u: 0.002, str(out))
    tx = out.read_text(encoding='utf-8').splitlines()
    assert tx[0].startswith('key\tname\trole_bylo') and len(tx[0].split('\t')) == len(tx[1].split('\t')) == len(tx[2].split('\t'))
    assert '\t' not in tx[2].split('\t')[1] and '# товаров обработано: 2, вызовов: 4, пропущено: 0' in tx and '# совпало role: 1 из 2' in tx
    assert any(x.startswith('# токены: вход 16000, выход 4000; расход по тарифу Azure: $0.0080') for x in tx)      # 2 товара × 2 вызова
    assert [r['key'] for r in rows] == ['1:a1', '1:a2']


def test_proba_bez_tarifa_pishet_chto_cena_ne_poschitana(tmp_path, ask_env):
    out = tmp_path / 'p.tsv'
    proba_para([ask_env.it], {'1:a1': STARYJ}, lambda m, **k: OTVET, AZ.cena, str(out))
    tx = out.read_text(encoding='utf-8').splitlines()
    assert any('тариф Azure не внесён' in x for x in tx) and tx[1].split('\t')[-1] == ''


def test_proba_sboj_vyzova_ostanavlivaet_probu(tmp_path, ask_env):
    def chat(m, **k):
        raise AZ.AzureFatal('нет развёртывания')
    with pytest.raises(AZ.AzureFatal):
        proba_para([ask_env.it], {'1:a1': STARYJ}, chat, AZ.cena, str(tmp_path / 'p.tsv'))
    assert not (tmp_path / 'p.tsv').exists()


# ── Z1661: боевой путь — два вызова на товар и слияние как при записи ────────────────────────────────────────────────────────────────────
def otvet_tekst(**kw):
    return {'usage': {'prompt_tokens': 11300, 'completion_tokens': 500}, 'choices': [{'message': {'content': json.dumps(kw, ensure_ascii=False)}}]}


def test_proba_dva_vyzova_na_tovar_tekst_potom_foto(tmp_path, ask_env):
    zov = []

    def chat(messages, **extra):
        zov.append((messages, extra))
        return OTVET
    proba_para([ask_env.it], {'1:a1': STARYJ}, chat, lambda u: 0.001, str(tmp_path / 'p.tsv'))
    assert len(zov) == 2
    assert isinstance(zov[0][0][-1]['content'], str) and isinstance(zov[1][0][-1]['content'], list)      # 1-й — только текст, 2-й — с картинкой
    assert all('model' not in e and 'messages' not in e and e['reasoning_effort'] == 'low' for _, e in zov)


def test_proba_sliyanie_kak_boevoe_tekst_dayot_rol_foto_dayot_stil_i_massu(tmp_path, ask_env):
    otvety = [otvet_tekst(role='диван', functional_subtype='прямой', visual_mass='тяжёлая', styles={'сканди': 'низкая', 'лофт': 'низкая'}),
              otvet_tekst(role='кресло', functional_subtype='угловой', visual_mass='лёгкая', styles={'сканди': 'высокая', 'лофт': 'низкая'}, style_strength='умеренный')]
    rows = proba_para([ask_env.it], {'1:a1': STARYJ}, lambda m, **k: otvety.pop(0), lambda u: 0.001, str(tmp_path / 'p.tsv'))
    s = rows[0]['s']
    assert s['role'][1] == 'диван' and s['functional_subtype'][1] == 'прямой'      # роль и функция — из ТЕКСТА (VISION_FIELDS их не содержат)
    assert s['visual_mass'][1] == 'лёгкая' and s['style'][1] == 'сканди|умеренный'      # масса и стили — из ФОТО поверх текста
    assert rows[0]['usage'] == {'prompt_tokens': 22600, 'completion_tokens': 1000} and rows[0]['cena'] == pytest.approx(0.002)


def test_slit_odno_mesto_dlya_save_i_proby(monkeypatch, tmp_path, ask_env):
    base = {'role': 'диван', 'visual_mass': 'тяжёлая', 'color_x': 1}
    assert E.slit(base, {'visual_mass': 'лёгкая', 'role': 'кресло', 'zzz': 2}) == {'role': 'диван', 'visual_mass': 'лёгкая', 'color_x': 1}
    assert base['visual_mass'] == 'тяжёлая'      # исходный ответ не портится
    metka = {'role': 'ИЗ-slit'}
    monkeypatch.setattr(E, 'slit', lambda b, m: metka)      # проба берёт слияние из enrich, а не своё
    rows = proba_para([ask_env.it], {'1:a1': STARYJ}, lambda m, **k: OTVET, lambda u: 0.0, str(tmp_path / 'p.tsv'))
    assert rows[0]['s']['role'][1] == 'ИЗ-slit'
    import inspect
    assert inspect.getsource(E.save).count('slit(') == 2      # обе ветки записи — тоже через неё


def test_proba_mertvoe_foto_propusk_bez_vyzova_i_rashoda(tmp_path, ask_env):
    zov = []
    it2 = dict(ask_env.it, eid='a2', img='https://mertvoe/x.jpg')
    starye = {'1:a1': STARYJ, '1:a2': STARYJ}

    def chat(m, **k):
        zov.append(m)
        return OTVET
    out = tmp_path / 'p.tsv'
    rows = proba_para([it2, ask_env.it], starye, chat, lambda u: 0.001, str(out), zhivoe=lambda url: (False, 'фото не открывается: HTTP 404') if 'mertvoe' in (url or '') else (True, ''))
    assert len(zov) == 2 and rows[0]['propusk'] == 'фото не открывается: HTTP 404' and 's' not in rows[0]      # вызовов на мёртвое нет — только 2 на живое
    tx = out.read_text(encoding='utf-8').splitlines()
    assert tx[1].startswith('1:a2\t') and 'ПРОПУСК: фото не открывается: HTTP 404' in tx[1]
    assert '# товаров обработано: 1, вызовов: 2, пропущено: 1' in tx and '# пропуск 1:a2: фото не открывается: HTTP 404' in tx


def test_proba_foto_ne_leglo_v_zapros_propusk(tmp_path, ask_env, monkeypatch):
    monkeypatch.setattr(E, 'body_for', lambda it, model, vision=False: {'model': model, 'messages': [{'role': 'user', 'content': 'только текст'}]})
    zov = []
    rows = proba_para([ask_env.it], {'1:a1': STARYJ}, lambda m, **k: zov.append(m), lambda u: 0.0, str(tmp_path / 'p.tsv'))
    assert zov == [] and 'не легло в запрос' in rows[0]['propusk']


class Foto:
    def __init__(self, kod=200, tip='image/jpeg', telo=b'x' * 1024):
        self.status, self.headers, self.telo = kod, {'Content-Type': tip}, telo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.telo[:n]


def test_foto_zhivoe_proverka_1024_bajt():
    zapr = []

    def ok(req, timeout=0):
        zapr.append(req)
        return Foto()
    assert PR.foto_zhivoe('https://x/a.jpg', ok) == (True, '')
    assert zapr[0].get_header('Range') == 'bytes=0-1023'
    assert PR.foto_zhivoe('', ok)[0] is False
    assert PR.foto_zhivoe('https://x', lambda r, timeout=0: Foto(tip='text/html'))[1].startswith('по адресу не картинка')
    assert PR.foto_zhivoe('https://x', lambda r, timeout=0: Foto(telo=b''))[1] == 'пустое тело фото'
    assert PR.foto_zhivoe('https://x', lambda r, timeout=0: Foto(kod=403))[1] == 'фото не открывается: HTTP 403'

    def e404(req, timeout=0):
        raise oshibka(404)
    assert PR.foto_zhivoe('https://x', e404) == (False, 'фото не открывается: HTTP 404')

    def net(req, timeout=0):
        raise OSError('нет сети')
    assert PR.foto_zhivoe('https://x', net) == (False, 'фото не открывается: OSError')


# ── Z1661: --keys вместо выбора по хэшу ──────────────────────────────────────────────────────────────────────────────────────────────
def test_chitat_klyuchi_komentarii_dubli_i_plohoj_klyuch(tmp_path):
    f = tmp_path / 'k.txt'
    f.write_text('# список\n114667:8882192897724056303\n\n900001:80604918  # люстра\n114667:8882192897724056303\n', encoding='utf-8')
    assert PR.chitat_klyuchi(str(f)) == ['114667:8882192897724056303', '900001:80604918']
    f.write_text("1:a'; drop table products; --\n", encoding='utf-8')
    with pytest.raises(ValueError):
        PR.chitat_klyuchi(str(f))      # в запрос к базе идут только проверенные ключи


def test_vybrat_po_klyucham_zapros_bez_md5_i_propuski(monkeypatch):
    zaprosy = []
    monkeypatch.setattr(E, 'sql', lambda q, inp=None: zaprosy.append(q) or '1\x1fa1\x1f' + json.dumps(STARYJ) + '\n')
    import rules0
    monkeypatch.setattr(rules0, 'pool', lambda limit=0: [dict(mid=1, eid='a1', name='Диван', img='')])
    starye, items, propuski = PR.vybrat(10, ['1:a1', '2:b2'])
    assert "(shop_mid, external_id) in ((1,'a1'),(2,'b2'))" in zaprosy[0] and 'md5' not in zaprosy[0] and 'limit' not in zaprosy[0]
    assert [it['eid'] for it in items] == ['a1'] and propuski == [('2:b2', 'нет прежнего ответа luna (current) в базе')]
    with pytest.raises(ValueError):
        PR.vybrat(10, ["1:a1'); delete from products; --"])
    PR.vybrat(7)
    assert 'md5(' in zaprosy[-1] and 'limit 7' in zaprosy[-1]      # без --keys — прежний выбор по хэшу


def test_proba_bez_run_nichego_ne_delaet(monkeypatch, capsys):
    monkeypatch.setattr(PR, 'vybrat', lambda n, keys=None: (_ for _ in ()).throw(AssertionError('база прочитана без --run')))
    assert PR.main([]) == 2 and 'НЕ ЗАПУСКАТЬ' in capsys.readouterr().out


def test_proba_main_potolok_nol_otkaz_do_bazy(monkeypatch, uchet, tmp_path):
    monkeypatch.setattr(PR, 'vybrat', lambda n, keys=None: (_ for _ in ()).throw(AssertionError('база прочитана при отказе бюджета')))
    monkeypatch.setattr(PR, 'foto_zhivoe', lambda u: (_ for _ in ()).throw(AssertionError('сеть при отказе бюджета')))
    k = tmp_path / 'k.txt'
    k.write_text('1:a1\n', encoding='utf-8')
    assert PR.main(['--run']) == 3 and PR.main(['--run', '--keys', str(k)]) == 3      # потолок daily_cap_usd 0 → отказ ДО базы и ДО вызовов
    assert uchet.zaprosy == []


def test_proba_main_keys_dva_zaprosa_na_tovar_v_byudzhet_i_v_zhurnal(monkeypatch, uchet, ask_env, tmp_path):
    uchet.pravila(daily_cap_usd=0.5, prices={'input_per_1m': 0.2, 'output_per_1m': 1.2})
    k = tmp_path / 'k.txt'
    k.write_text('1:a1\n', encoding='utf-8')
    vyzovy = []
    nastoyashchij = OB.allow
    monkeypatch.setattr(OB, 'allow', lambda model, n_req, *a, **kw: vyzovy.append(n_req) or nastoyashchij(model, n_req, *a, **kw))
    monkeypatch.setattr(PR, 'vybrat', lambda n, keys=None: ({'1:a1': STARYJ}, [ask_env.it], []) if keys == ['1:a1'] else (_ for _ in ()).throw(AssertionError('не по ключам')))
    monkeypatch.setattr(PR, 'foto_zhivoe', lambda u: (True, ''))
    out = tmp_path / 'p.tsv'
    assert PR.main(['--run', '--keys', str(k), '--out', str(out), '--para']) == 0
    assert vyzovy == [2] and len(uchet.zaprosy) == 2      # n=1 товар → 2 запроса в бюджет и 2 вызова Azure
    zh = [r for r in uchet.zhurnal() if not r.get('blocked')]
    assert len(zh) == 2 and all(r['channel'] == 'azure' for r in zh)
    assert out.exists()


def test_ocenka_tovara_po_tarifu_i_tipovomu_zaprosu(uchet):
    """Слово директора 21:22: тариф 0,20/1,20; товар = 2 вызова × (11,3к вход + 0,5к выход) ≈ 0,0057 долл.; 11 740 товаров ≈ 67 долл. (а не 470 по 0,02 на запрос)."""
    uchet.pravila(prices={'input_per_1m': 0.2, 'output_per_1m': 1.2})
    zapros = OB.estimate_request('gpt-5.6-luna', channel='azure')
    assert zapros == pytest.approx((11300 * 0.2 + 500 * 1.2) / 1e6, abs=1e-9) == pytest.approx(0.00286)
    assert 2 * zapros == pytest.approx(0.00572) and 67.0 < 2 * zapros * 11740 < 67.3
    uchet.pravila(prices={'input_per_1m': None, 'output_per_1m': None}, typical_request=None)
    assert OB.estimate_request('gpt-5.6-luna', channel='azure') == pytest.approx(0.02)      # нет ни тарифа, ни типового запроса — прежняя запасная оценка на запрос
    uchet.pravila(prices={'input_per_1m': None, 'output_per_1m': None})
    assert OB.estimate_request('gpt-5.6-luna', channel='azure') == pytest.approx(zapros)      # нет тарифа Azure — по тарифу той же модели в openai_prices (допущение), а не 0.02
    assert OB.estimate_request('gpt-5.6-luna') == pytest.approx((4000 * 0.2 + 1200 * 1.2) / 1e6)      # OpenAI-канал не тронут


def test_itog_porog_8_iz_10_po_kazhdomu_polyu():
    def stroki(sovpalo_role, n=10):
        rows = []
        for i in range(n):
            new = dict(STARYJ, role='диван' if i < sovpalo_role else 'кресло')
            rows.append(dict(key=f'1:{i}', name='x', s=PR.sravnit(STARYJ, new), usage={'prompt_tokens': 1, 'completion_tokens': 1}, cena=0.0))
        return rows
    assert any('ВЫПОЛНЕН' in x and 'не меньше 8 из 10' in x for x in PR.itog(stroki(8)))
    assert any('НЕ выполнен' in x for x in PR.itog(stroki(7)))      # 7 из 10 — мало; порог по каждому полю, не по среднему
    assert any('меньше 10 — вывод слабый' in x for x in PR.itog(stroki(5, 5)))


def test_foto_zhivoe_adres_bez_skhemy_kak_v_boevom_puti_i_musor_ne_valit_probu():
    """Z1664: первый запуск упал на «//imgng.gdeslon.ru/…» (ValueError: unknown url type) ДО вызовов Azure. Боевой путь (golden_label._image_b64) дописывает «https:»."""
    zapr = []

    def ok(req, timeout=0):
        zapr.append(req.full_url)
        return Foto()
    assert PR.foto_zhivoe('//imgng.gdeslon.ru/commodities/1/big.jpg', ok) == (True, '')
    assert zapr == ['https://imgng.gdeslon.ru/commodities/1/big.jpg']
    assert PR.foto_zhivoe('не адрес', ok) == (False, 'фото не открывается: ValueError')      # мусор — пропуск товара, не падение пробы
    assert len(zapr) == 1


# ── Z1667: режим «один вызов» — как боевой run_sync / ask_azure (находка Z1665) ──────────────────────────────────────────────────────
def net_chat(m, **k):
    raise AssertionError('в режиме «один вызов» chat (пара) не зовётся — только enrich.ask_azure')


def test_proba_po_umolchaniyu_odin_vyzov_cherez_ask_azure(tmp_path, ask_env):
    out = tmp_path / 'p.tsv'
    rows = PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.003, str(out))
    assert len(ask_env.zaprosy) == 1      # ОДИН вызов Azure на товар, не два
    (a, k), = ask_env.spend      # расход — один раз и от ask_azure (как в боевом run_sync): канал azure, учёт «ask+vision»
    assert a[0] == 'gpt-5.6-luna' and a[1] == OTVET['usage'] and a[3] == 'ask+vision' and k == {'channel': 'azure'}
    assert rows[0]['vyzovov'] == 1 and rows[0]['usage'] == OTVET['usage'] and rows[0]['cena'] == pytest.approx(0.003)
    tx = out.read_text(encoding='utf-8').splitlines()
    assert '# товаров обработано: 1, вызовов: 1, пропущено: 0' in tx and any(x.startswith('# режим: ОДИН вызов') for x in tx)
    assert any(x.startswith('# токены: вход 4000, выход 1000') for x in tx)      # один вызов — токены одного ответа


def test_proba_odin_vyzov_zovyot_boevuyu_ask_azure_s_foto_i_tem_zhe_telom(tmp_path, ask_env, monkeypatch):
    zov = []

    def boevaya(it, model='m', vision=False, usage_out=None, body=None):
        zov.append((it['eid'], model, vision, body))
        usage_out.append({'prompt_tokens': 7, 'completion_tokens': 3})
        return dict(STARYJ)
    monkeypatch.setattr(E, 'ask_azure', boevaya)
    rows = PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p.tsv'))
    (eid, model, vision, body), = zov
    assert (eid, model, vision) == ('a1', E.MODEL, True) and isinstance(body['messages'][-1]['content'], list)      # vision=True и готовое тело с фото (то, что проверено до вызова)
    assert rows[0]['usage'] == {'prompt_tokens': 7, 'completion_tokens': 3}


def test_proba_odin_vyzov_otvet_celyj_bez_sliyaniya(tmp_path, ask_env, monkeypatch):
    monkeypatch.setattr(E, 'slit', lambda b, m: (_ for _ in ()).throw(AssertionError('слияние только в режиме para')))
    rows = PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p.tsv'))
    assert rows[0]['s']['role'][1] == 'диван' and rows[0]['s']['visual_mass'][1] == 'тяжёлая'      # поля берутся из единственного ответа как есть


def test_proba_odin_vyzov_v_zaprose_est_foto_i_rubilnik_ne_nuzhen(tmp_path, ask_env):
    ask_env.pravila(vklyucheno=False)      # рубильник боевого пути выключен — проба всё равно только Azure (enrich.ask ушёл бы на шлюз)
    PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p.tsv'))
    assert ask_env.gw == [] and len(ask_env.zaprosy) == 1 and b'image_url' in ask_env.zaprosy[0].data
    assert ask_env.zaprosy[0].full_url.startswith(ADRES)


def test_proba_odin_vyzov_otkaz_modeli_i_ne_json_propusk_a_ne_padenie(tmp_path, ask_env, capsys):
    ask_env.otvety[:] = [dict(OTVET, choices=[{'message': {'refusal': 'нет', 'content': None}}])]
    out = tmp_path / 'p.tsv'
    rows = PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(out))
    assert 's' not in rows[0] and 'не дал ответа' in rows[0]['propusk']
    tx = out.read_text(encoding='utf-8').splitlines()
    assert '# товаров обработано: 0, вызовов: 0, пропущено: 1' in tx and any('# порог не посчитан' in x for x in tx)
    ask_env.otvety[:] = [oshibka(400)]      # сбой одной карточки: ask_azure → None + строка в stderr
    rows = PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p2.tsv'))
    assert 'не дал ответа' in rows[0]['propusk'] and 'Azure' in capsys.readouterr().err


def test_proba_odin_vyzov_fatal_ostanavlivaet_probu(tmp_path, ask_env):
    ask_env.otvety[:] = [oshibka(401)]
    with pytest.raises(AZ.AzureFatal):
        PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p.tsv'))
    assert not (tmp_path / 'p.tsv').exists() and ask_env.gw == []


def test_proba_odin_vyzov_mertvoe_foto_i_foto_ne_leglo_bez_vyzova(tmp_path, ask_env, monkeypatch):
    it2 = dict(ask_env.it, eid='a2', img='https://mertvoe/x.jpg')
    rows = PR.proba([it2], {'1:a2': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p.tsv'), zhivoe=lambda url: (False, 'фото не открывается: HTTP 404'))
    assert rows[0]['propusk'] == 'фото не открывается: HTTP 404' and ask_env.zaprosy == [] and ask_env.spend == []
    monkeypatch.setattr(E, 'body_for', lambda it, model, vision=False: {'model': model, 'messages': [{'role': 'user', 'content': 'только текст'}]})
    rows = PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p2.tsv'))
    assert 'не легло в запрос' in rows[0]['propusk'] and ask_env.zaprosy == [] and ask_env.spend == []


def test_proba_para_flagom_dva_vyzova_i_slit_kak_prezhde(tmp_path, ask_env):
    zov = []
    rows = PR.proba([ask_env.it], {'1:a1': STARYJ}, lambda m, **k: zov.append(m) or OTVET, lambda u: 0.001, str(tmp_path / 'p.tsv'), rezhim='para')
    assert len(zov) == 2 and rows[0]['vyzovov'] == 2 and ask_env.spend == []      # в паре учёт ведёт chat вызывающего, ask_azure не зовётся
    tx = (tmp_path / 'p.tsv').read_text(encoding='utf-8').splitlines()
    assert any(x.startswith('# режим: ПАРА') for x in tx) and '# товаров обработано: 1, вызовов: 2, пропущено: 0' in tx


def test_proba_neizvestnyj_rezhim_otkaz(tmp_path, ask_env):
    with pytest.raises(ValueError, match='режим'):
        PR.proba([ask_env.it], {'1:a1': STARYJ}, net_chat, lambda u: 0.0, str(tmp_path / 'p.tsv'), rezhim='dva')


def test_ask_azure_usage_out_i_gotovoe_telo_boevoj_vyzov_ne_menyaetsya(ask_env, monkeypatch):
    u = []
    m = E.ask_azure(ask_env.it, E.MODEL, True, usage_out=u)
    assert m['role'] == 'диван' and u == [OTVET['usage']] and len(ask_env.spend) == 1
    gotovoe = {'model': E.MODEL, 'messages': [{'role': 'user', 'content': 'GOTOVOE'}]}
    monkeypatch.setattr(E, 'body_for', lambda *a, **k: (_ for _ in ()).throw(AssertionError('тело уже готово — второй раз не собираем')))
    E.ask_azure(ask_env.it, E.MODEL, True, body=gotovoe)
    assert b'GOTOVOE' in ask_env.zaprosy[-1].data
    import inspect
    assert 'usage_out' not in inspect.getsource(E.run_sync) and 'usage_out' not in inspect.getsource(E.ask)      # боевые вызовы доп. аргументов не передают


def prover_main(monkeypatch, uchet, ask_env, tmp_path, argv):
    uchet.pravila(daily_cap_usd=0.5, prices={'input_per_1m': 0.2, 'output_per_1m': 1.2})
    k = tmp_path / 'k.txt'
    k.write_text('1:a1\n', encoding='utf-8')
    vyzovy = []
    nastoyashchij = OB.allow
    monkeypatch.setattr(OB, 'allow', lambda model, n_req, *a, **kw: vyzovy.append(n_req) or nastoyashchij(model, n_req, *a, **kw))
    monkeypatch.setattr(PR, 'vybrat', lambda n, keys=None: ({'1:a1': STARYJ}, [ask_env.it], []))
    monkeypatch.setattr(PR, 'foto_zhivoe', lambda u: (True, ''))
    rc = PR.main(['--run', '--keys', str(k), '--out', str(tmp_path / 'p.tsv'), *argv])
    return rc, vyzovy


@pytest.mark.parametrize('argv', [[], ['--odin-vyzov']])
def test_main_odin_vyzov_po_umolchaniyu_allow_1_i_odin_zapros(monkeypatch, uchet, ask_env, tmp_path, argv):
    rc, vyzovy = prover_main(monkeypatch, uchet, ask_env, tmp_path, argv)
    assert rc == 0 and vyzovy == [1] and len(uchet.zaprosy) == 1      # n=1 товар → 1 запрос в бюджет и 1 вызов Azure
    assert len(ask_env.spend) == 1 and ask_env.spend[0][1] == {'channel': 'azure'}      # расход — один раз, от ask_azure (без второй записи пробы)


def test_main_para_flagom_allow_2_i_dva_zaprosa_i_zhurnal(monkeypatch, uchet, ask_env, tmp_path):
    rc, vyzovy = prover_main(monkeypatch, uchet, ask_env, tmp_path, ['--para'])
    assert rc == 0 and vyzovy == [2] and len(uchet.zaprosy) == 2
    zh = [r for r in uchet.zhurnal() if not r.get('blocked')]
    assert len(zh) == 2 and all(r['channel'] == 'azure' for r in zh)


def test_main_oba_rezhima_srazu_otkaz_do_vsego(monkeypatch, uchet, tmp_path, capsys):
    uchet.pravila(daily_cap_usd=0.5)
    monkeypatch.setattr(PR, 'vybrat', lambda n, keys=None: (_ for _ in ()).throw(AssertionError('база прочитана при отказе по флагам')))
    monkeypatch.setattr(OB, 'allow', lambda *a, **k: (_ for _ in ()).throw(AssertionError('бюджет трогать рано — флаги не прошли')))
    assert PR.main(['--run', '--para', '--odin-vyzov']) == 2 and uchet.zaprosy == [] and 'вместе нельзя' in capsys.readouterr().out


@pytest.mark.parametrize('argv', [[], ['--para']])
def test_main_potolok_nol_otkaz_do_bazy_v_oboih_rezhimah(monkeypatch, uchet, tmp_path, argv):
    monkeypatch.setattr(PR, 'vybrat', lambda n, keys=None: (_ for _ in ()).throw(AssertionError('база прочитана при отказе бюджета')))
    monkeypatch.setattr(PR, 'foto_zhivoe', lambda u: (_ for _ in ()).throw(AssertionError('сеть при отказе бюджета')))
    assert PR.main(['--run', *argv]) == 3 and uchet.zaprosy == []      # daily_cap_usd 0 → отказ ДО базы и ДО вызовов


def test_ocenka_odin_vyzov_pyat_desyatykh_na_desyat_tovarov(uchet):
    """Бриф Z1667: ≈0,003 долл. на товар, проба на 10 ≈ 0,03 (а не 0,06 парой)."""
    uchet.pravila(daily_cap_usd=0.5, prices={'input_per_1m': 0.2, 'output_per_1m': 1.2})
    zapros = OB.estimate_request('gpt-5.6-luna', channel='azure')
    assert 0.0028 < zapros < 0.0030 and 0.028 < 10 * zapros < 0.030 and 0.056 < 2 * 10 * zapros < 0.058



# ── Z1671: пакет обогащения — запись пачками, пропуски, остаток (КОД; платных вызовов нет) ─────────────────────────────────────────────
@pytest.fixture
def paket(monkeypatch):
    """run_sync без сети и базы: ask/extract/quality/save подменены; save пишет размеры записанных кусков."""
    ctx = type('Ctx', (), {})()
    ctx.save = []
    monkeypatch.setattr(E, '_budget_allow', lambda *a, **k: True)
    monkeypatch.setattr(E, '_key', lambda: 'k')
    monkeypatch.setattr(E, 'extract', lambda it: {})
    monkeypatch.setattr(E, 'quality', lambda r0, m: 0.9)
    monkeypatch.setattr(E, 'save', lambda got, model, vision, **k: ctx.save.append([it['eid'] for it, _, _ in got]))
    monkeypatch.setattr(E.AZ, 'enabled', lambda model='': False)
    ctx.snyato = []
    monkeypatch.setattr(E._PC, 'partiya_key', lambda *a, **k: 'enrich:ключ-пачки')      # ключ партии (main, Z475): журнал отправок не трогаем
    monkeypatch.setattr(E._PC, 'forget', lambda key, path=None: ctx.snyato.append(key))
    ctx.argv = lambda *a: monkeypatch.setattr(sys, 'argv', ['enrich.py', *a])
    return ctx


def _tovary(*eids):
    return [{'mid': 1, 'eid': e, 'role_feed': 'диван'} for e in eids]


def test_run_sync_save_every_pishet_chastyami_i_pechataet_otkazy(monkeypatch, paket, capsys):
    paket.argv('--pool', '--vision', '--save-every', '2')
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: None if it['eid'] == 'c' else {'role': 'диван'})
    E.run_sync(_tovary('a', 'b', 'c', 'd', 'e'))
    kuski = [k for k in paket.save if k]
    assert [len(k) for k in kuski] == [2, 2] and sorted(sum(kuski, [])) == ['a', 'b', 'd', 'e']      # 4 ответа — двумя кусками по 2, отказник не записан
    assert 'НЕТ ОТВЕТА: 1:c' in capsys.readouterr().out


def test_run_sync_bez_save_every_kak_ranshe_odna_zapis_i_bez_lishnih_strok(monkeypatch, paket, capsys):
    paket.argv('--pool', '--vision')
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: None if it['eid'] == 'c' else {'role': 'диван'})
    E.run_sync(_tovary('a', 'b', 'c', 'd', 'e'))
    assert len(paket.save) == 1 and sorted(paket.save[0]) == ['a', 'b', 'd', 'e']
    assert 'НЕТ ОТВЕТА' not in capsys.readouterr().out


def test_run_sync_sboj_kanala_posredine_sohranyaet_uzhe_poluchennoe(monkeypatch, paket):
    import time as _t
    paket.argv('--pool', '--vision', '--save-every', '50')

    def ask(it, key, model, vision):
        if it['eid'] == 'z':
            _t.sleep(0.3)      # сбой канала приходит ПОСЛЕ ответов по a и b
            raise AZ.AzureFatal('канал не настроен')
        return {'role': 'диван'}
    monkeypatch.setattr(E, 'ask', ask)
    with pytest.raises(AZ.AzureFatal):
        E.run_sync(_tovary('a', 'b', 'z'))
    assert [sorted(k) for k in paket.save if k] == [['a', 'b']]      # 2 ответа не потеряны, хотя до порога 50 не дошли


@pytest.mark.parametrize('flagi', [[], ['--save-every', '2']])
def test_run_sync_nikto_ne_otvetil_klyuch_partii_snyat(monkeypatch, paket, flagi):
    """Перебазирование на main (Z475): ни одного ответа — ключ партии снимается, повтор того же входа сегодня проходит; и с --save-every, и без."""
    paket.argv('--pool', '--vision', *flagi)
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: None)
    E.run_sync(_tovary('a', 'b'))
    assert paket.snyato == ['enrich:ключ-пачки']


@pytest.mark.parametrize('flagi', [[], ['--save-every', '2']])
def test_run_sync_oblyv_do_pervogo_otveta_klyuch_snyat_a_s_otvetom_net(monkeypatch, paket, flagi):
    paket.argv('--pool', '--vision', *flagi)

    def ask(it, key, model, vision):
        raise AZ.AzureFatal('канал не настроен')
    monkeypatch.setattr(E, 'ask', ask)
    with pytest.raises(AZ.AzureFatal):
        E.run_sync(_tovary('a'))
    assert paket.snyato == ['enrich:ключ-пачки']      # до первого ответа — ключ снят
    paket.snyato.clear()
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: {'role': 'диван'})
    E.run_sync(_tovary('a', 'b'))
    assert paket.snyato == []      # были ответы — ключ остаётся (партия состоялась)


def test_run_sync_klyuch_partii_idyot_v_byudzhet(monkeypatch, paket):
    paket.argv('--pool', '--vision', '--save-every', '2')
    uvideno = []
    monkeypatch.setattr(E, '_budget_allow', lambda *a, **k: uvideno.append(k) or True)
    monkeypatch.setattr(E, 'ask', lambda it, key, model, vision: {'role': 'диван'})
    E.run_sync(_tovary('a'))
    assert uvideno and uvideno[0].get('key') == 'enrich:ключ-пачки'      # тот же вход второй раз сегодня не пройдёт (Z475)


def test_bez_propuskov_fajl_flag_i_otsutstvie(monkeypatch, tmp_path, capsys):
    f = tmp_path / 'propuski.txt'
    f.write_text('1:b\n\n1:d\n', encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--skip-file', str(f)])
    assert [it['eid'] for it in E._bez_propuskov(_tovary('a', 'b', 'c', 'd'))] == ['a', 'c'] and 'не беру 2' in capsys.readouterr().out
    monkeypatch.setattr(sys, 'argv', ['enrich.py'])
    assert len(E._bez_propuskov(_tovary('a', 'b'))) == 2      # без флага — как есть
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--skip-file', str(tmp_path / 'net.txt')])
    assert len(E._bez_propuskov(_tovary('a', 'b'))) == 2      # файла нет — как есть, не падаем
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--skip-file'])
    assert len(E._bez_propuskov(_tovary('a', 'b'))) == 2      # флаг без значения


def test_ostatok_tolko_chtenie_i_uchityvaet_propuski(monkeypatch, tmp_path, capsys):
    f = tmp_path / 'p.txt'
    f.write_text('1:b\n', encoding='utf-8')
    monkeypatch.setattr(E, 'pool', lambda: _tovary('a', 'b', 'c'))
    monkeypatch.setattr(E, 'todo', lambda items: items)
    monkeypatch.setattr(E.os, 'remove', lambda p: (_ for _ in ()).throw(AssertionError('картинки сброшены при подсчёте остатка')))
    monkeypatch.setattr(E, 'run_sync', lambda items, model=E.MODEL: (_ for _ in ()).throw(AssertionError('платный прогон при подсчёте остатка')))
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--ostatok', '--skip-file', str(f)])
    E.main()
    assert 'ОСТАТОК: 2' in capsys.readouterr().out


def test_pool_limit_ne_beryot_propuski(monkeypatch, tmp_path):
    f = tmp_path / 'p.txt'
    f.write_text('1:a\n', encoding='utf-8')
    vzyato = []
    monkeypatch.setattr(E, 'pool', lambda: _tovary('a', 'b', 'c'))
    monkeypatch.setattr(E, 'todo', lambda items: items)
    monkeypatch.setattr(E, 'bank_unenriched', lambda: set())
    monkeypatch.setattr(E, 'run_sync', lambda items, model=E.MODEL: vzyato.extend(it['eid'] for it in items))
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--pool', '--vision', '--limit', '5', '--skip-file', str(f)])
    E.main()
    assert sorted(vzyato) == ['b', 'c']


# ── Z1685: отказ модели не молчит; повтор отказников `--only-file` ───────────────────────────────────────────────────────────────────
def test_ask_otkaz_modeli_pechataet_prichinu_v_stderr(ask_env, capsys):
    ask_env.otvety[:] = [dict(OTVET, choices=[{'message': {'refusal': 'Я не могу помочь с этим запросом ' + 'x' * 200, 'content': None}}])]
    assert E.ask(ask_env.it, 'k') is None
    err = capsys.readouterr().err
    assert 'модель отказалась (refusal): Я не могу помочь' in err and f'{ask_env.it["mid"]}:{ask_env.it["eid"]} —' in err
    assert len(err.splitlines()[0]) < 250 and KLYUCH not in err      # причина обрезана до 80 знаков


def test_tolko_iz_fajla_flag_fajl_net_flaga_bez_znacheniya(monkeypatch, tmp_path, capsys):
    f = tmp_path / 'p.txt'
    f.write_text('1:b\n\n1:d\n1:ne-v-pule\n', encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--only-file', str(f)])
    assert [it['eid'] for it in E._tolko_iz_fajla(_tovary('a', 'b', 'c', 'd'))] == ['b', 'd'] and 'беру 2 из 3' in capsys.readouterr().out
    monkeypatch.setattr(sys, 'argv', ['enrich.py'])
    assert len(E._tolko_iz_fajla(_tovary('a', 'b'))) == 2      # без флага — список как есть
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--only-file', str(tmp_path / 'net.txt')])
    assert E._tolko_iz_fajla(_tovary('a', 'b')) == [] and 'не беру ничего' in capsys.readouterr().out      # файла нет — НИЧЕГО, а не весь список
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--only-file'])
    assert E._tolko_iz_fajla(_tovary('a', 'b')) == []      # флаг без значения — тоже ничего
    f.write_text('', encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--only-file', str(f)])
    assert E._tolko_iz_fajla(_tovary('a', 'b')) == []      # пустой файл — ничего


def test_pool_only_file_beryot_tolko_spisok_i_limit_ego_ne_rezhet(monkeypatch, tmp_path):
    f = tmp_path / 'p.txt'
    f.write_text('1:b\n1:c\n', encoding='utf-8')
    vzyato = []
    monkeypatch.setattr(E, 'pool', lambda: _tovary('a', 'b', 'c', 'd'))
    monkeypatch.setattr(E, 'todo', lambda items: [it for it in items if it['eid'] != 'c'])      # c уже обогащён — в повтор не идёт
    monkeypatch.setattr(E, 'bank_unenriched', lambda: set())
    monkeypatch.setattr(E, 'daily_pick', lambda *a, **k: (_ for _ in ()).throw(AssertionError('порция по категориям при явном списке')))
    monkeypatch.setattr(E, 'run_sync', lambda items, model=E.MODEL: vzyato.extend(it['eid'] for it in items))
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--pool', '--vision', '--limit', '1', '--only-file', str(f)])
    E.main()
    assert vzyato == ['b']


def test_pool_only_file_bez_fajla_ne_platit_za_ves_ostatok(monkeypatch, tmp_path):
    vzyato = []
    monkeypatch.setattr(E, 'pool', lambda: _tovary('a', 'b', 'c'))
    monkeypatch.setattr(E, 'todo', lambda items: items)
    monkeypatch.setattr(E, 'run_sync', lambda items, model=E.MODEL: vzyato.extend(it['eid'] for it in items))
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--pool', '--vision', '--only-file', str(tmp_path / 'net.txt')])
    E.main()
    assert vzyato == []


def test_ostatok_s_only_file_schitaet_tolko_spisok(monkeypatch, tmp_path, capsys):
    f = tmp_path / 'p.txt'
    f.write_text('1:a\n1:b\n', encoding='utf-8')
    monkeypatch.setattr(E, 'pool', lambda: _tovary('a', 'b', 'c'))
    monkeypatch.setattr(E, 'todo', lambda items: items)
    monkeypatch.setattr(sys, 'argv', ['enrich.py', '--ostatok', '--only-file', str(f)])
    E.main()
    assert 'ОСТАТОК: 2' in capsys.readouterr().out


def test_ask_azure_bez_foto_propusk_bez_vyzova(ask_env, monkeypatch):
    monkeypatch.setattr(E, "FOTO_PROPUSK", {})
    monkeypatch.setattr(E, "body_for", lambda it, model, vision=False: {"model": model, "messages": [{"role": "user", "content": "только текст"}]})      # фото не легло
    assert E.ask_azure(ask_env.it, vision=True) is None and ask_env.zaprosy == []      # без фото по фото не спрашиваем: вызова (и платы) нет
    assert E.FOTO_PROPUSK == {"1:a1": "нет адреса фото"}
    E.ask_azure(dict(ask_env.it, eid="b2", img="http://x/y.jpg"), vision=True)
    assert E.FOTO_PROPUSK["1:b2"] == "фото не скачалось (битая ссылка)" and ask_env.zaprosy == []
    assert E.ask_azure(ask_env.it, vision=False) is not None and len(ask_env.zaprosy) == 1      # текстовый режим фото не требует


def test_run_sync_pechataet_propusk_foto_a_ne_net_otveta(monkeypatch, paket, capsys):
    paket.argv("--pool", "--vision", "--save-every", "2")
    monkeypatch.setattr(E, "FOTO_PROPUSK", {"1:b": "нет адреса фото"})
    monkeypatch.setattr(E, "ask", lambda it, key, model, vision: None if it["eid"] in ("b", "c") else {"role": "диван"})
    E.run_sync(_tovary("a", "b", "c"))
    out = capsys.readouterr().out
    assert "ПРОПУСК ФОТО: 1:b — нет адреса фото" in out and "НЕТ ОТВЕТА: 1:c" in out and "НЕТ ОТВЕТА: 1:b" not in out and "ПРОПУСК ФОТО: 1:c" not in out


# ── Z2786 (Z2291 п.2): журнал КАЖДОЙ отправки, включая повторы (рубильник zhurnal_otpravok, по умолчанию ВЫКЛ) ─────────────────────────
GOTOVOE = {'model': 'gpt-5.6-luna', 'messages': [{'role': 'user', 'content': 'GOTOVOE'}]}


def otpravki(uchet):
    return [r for r in uchet.zhurnal() if str(r.get('note', '')).startswith('otpravka')]


def test_zhurnal_otpravok_v_pravilakh_repo_vyklyuchen():
    r = json.loads((SCOUT / 'rules' / 'enrich-azure.json').read_text(encoding='utf-8'))
    assert r.get('zhurnal_otpravok', False) is False and AZ.zhurnal_vkl(r) is False and AZ.zhurnal_vkl({}) is False


def test_zhurnal_vykl_taimauty_ne_pishutsya_kak_ranshe(uchet):
    uchet.otvety[:] = [TimeoutError(), TimeoutError(), OTVET]
    assert E.ask_azure({}, E.MODEL, True, body=GOTOVOE)['role'] == 'диван'
    rows = uchet.zhurnal()
    assert len(rows) == 1 and 'povtor' not in rows[0] and rows[0]['note'] == 'ask+vision' and len(uchet.zaprosy) == 3      # три отправки, одна строка расхода — как до правки


def test_zhurnal_vkl_taimaut_pishetsya_s_nomerom_povtora_i_otsenkoj(uchet):
    uchet.pravila(zhurnal_otpravok=True)
    uchet.otvety[:] = [TimeoutError(), urllib.error.URLError(TimeoutError()), OTVET]
    assert E.ask_azure({}, E.MODEL, True, body=GOTOVOE)['role'] == 'диван'
    ot = otpravki(uchet)
    assert [(r['povtor'], r['ishod']) for r in ot] == [(0, 'taimaut'), (1, 'taimaut')]
    assert all(r['channel'] == 'azure' and r['n'] == 1 and r['est_usd'] == pytest.approx(TIPOVOJ_ZAPROS, abs=1e-6) for r in ot)      # ушло, ответа нет — платить могли
    uspekh = [r for r in uchet.zhurnal() if r['note'] == 'ask+vision']
    assert len(uspekh) == 1 and uspekh[0]['povtor'] == 2      # успех — после двух неудавшихся


def test_zhurnal_vkl_pervaya_otpravka_udalas_povtor_nol(uchet):
    uchet.pravila(zhurnal_otpravok=True)
    E.ask_azure({}, E.MODEL, True, body=GOTOVOE)
    rows = uchet.zhurnal()
    assert len(rows) == 1 and rows[0]['povtor'] == 0 and otpravki(uchet) == []


def test_zhurnal_vkl_429_pishetsya_no_bez_deneg(uchet):
    uchet.pravila(zhurnal_otpravok=True)
    uchet.otvety[:] = [oshibka(429), oshibka(503), OTVET]
    E.ask_azure({}, E.MODEL, True, body=GOTOVOE)
    ot = otpravki(uchet)
    assert [(r['povtor'], r['ishod'], r['est_usd']) for r in ot] == [(0, '429', 0.0), (1, '503', 0.0)]      # сервер ответил отказом — токены не считал


def test_zhurnal_vkl_net_soedineniya_ne_ushlo_bez_deneg(uchet):
    uchet.pravila(zhurnal_otpravok=True)
    uchet.otvety[:] = [urllib.error.URLError(ConnectionRefusedError()), OTVET]
    E.ask_azure({}, E.MODEL, True, body=GOTOVOE)
    (r,) = otpravki(uchet)
    assert r['ishod'] == 'set' and r['est_usd'] == 0.0 and r['povtor'] == 0


def test_zhurnal_vkl_obryv_posle_otpravki_schitaetsya_ushedshim(uchet):
    uchet.pravila(zhurnal_otpravok=True)
    uchet.otvety[:] = [ConnectionResetError(), OTVET]
    E.ask_azure({}, E.MODEL, True, body=GOTOVOE)
    (r,) = otpravki(uchet)
    assert r['ishod'] == 'obryv' and r['est_usd'] == pytest.approx(TIPOVOJ_ZAPROS, abs=1e-6)


def test_zhurnal_vkl_vse_shest_popytok_bez_otveta_shest_strok(uchet, capsys):
    uchet.pravila(zhurnal_otpravok=True)
    uchet.otvety[:] = [TimeoutError()]
    assert E.ask_azure({}, E.MODEL, True, body=GOTOVOE) is None
    ot = otpravki(uchet)
    assert [r['povtor'] for r in ot] == [0, 1, 2, 3, 4, 5] and len(uchet.zaprosy) == 6      # шесть отправок — шесть строк (раньше: ноль)
    assert sum(r['est_usd'] for r in ot) == pytest.approx(6 * TIPOVOJ_ZAPROS, abs=1e-5)
    assert [r for r in uchet.zhurnal() if r['note'] == 'ask+vision'] == []      # строки об успешном ответе нет


def test_zhurnal_vkl_menyaet_schyot_dnya_a_vykl_net(uchet):
    uchet.otvety[:] = [TimeoutError(), TimeoutError(), OTVET]
    E.ask_azure({}, E.MODEL, True, body=GOTOVOE)
    bez = OB.spent_today('azure')
    uchet.pravila(zhurnal_otpravok=True)
    uchet.otvety[:] = [TimeoutError(), TimeoutError(), OTVET]
    E.ask_azure({}, E.MODEL, True, body=GOTOVOE)
    vsego = OB.spent_today('azure')
    assert vsego - bez == pytest.approx(bez + 2 * TIPOVOJ_ZAPROS, abs=3e-4)      # spent_today округляет до 4 знаков      # второй прогон = то же, что первый, плюс две неудавшиеся отправки — ради этого рубильник выкл по умолчанию


def test_chat_zhurnal_po_umolchaniyu_net_telo_zaprosa_bez_lishnego(az):
    az.otvety[:] = [TimeoutError(), OTVET]
    AZ.chat(MSG)
    assert len(az.zaprosy) == 2 and b'zhurnal' not in az.zaprosy[0].data      # обратный вызов в тело запроса не попадает


def test_chat_zhurnal_obratnyj_vyzov_na_kazhduyu_neudachu(az):
    az.otvety[:] = [oshibka(429), TimeoutError(), OTVET]
    sobytiya = []
    AZ.chat(MSG, zhurnal=lambda **kw: sobytiya.append(kw))
    assert sobytiya == [{'povtor': 0, 'ishod': '429', 'ushlo': False}, {'povtor': 1, 'ishod': 'taimaut', 'ushlo': True}]
    assert b'zhurnal' not in az.zaprosy[0].data


def test_chat_zhurnal_404_i_401_ne_pishutsya_oni_ne_povtor(az):
    az.otvety[:] = [oshibka(401)]
    sobytiya = []
    with pytest.raises(AZ.AzureFatal):
        AZ.chat(MSG, zhurnal=lambda **kw: sobytiya.append(kw))
    assert sobytiya == []
