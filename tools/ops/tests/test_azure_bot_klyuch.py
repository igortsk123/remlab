"""Бот ключа Azure (Z113, план azure-bot-klyuch-01): поддельные Telegram и Azure, ни одного живого вызова."""
import base64
import json
import os
import re
import stat
import sys
import urllib.parse
from datetime import datetime, timezone

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import klyuch_bot as B  # noqa: E402
import remlab_guard as RG  # noqa: E402 — бот кладёт рядом путь к сторожу (tools/azure/storozh)

T0 = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
TEN, CLI, SUB = '11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222', '33333333-3333-3333-3333-333333333333'
SP_ISX = 'aaaaaaaa-0000-4000-8000-00000000000a'   # вход вставленного ключа (в (а) — remlab-guard владельца)
SP_UZ = 'bbbbbbbb-0000-4000-8000-00000000000b'    # вход нового узкого ключа (б)
SP_KTL = 'cccccccc-0000-4000-8000-00000000000c'   # remlab-controller
VLADELEC_OID = 'dddddddd-0000-4000-8000-00000000000d'
OWNER = '8e3af657-a8ff-443c-a75c-2fe8c4bcb635'
G = f'/subscriptions/{SUB}/resourceGroups/RemLab'
S = f'/subscriptions/{SUB}'
SEKRET = 'Abc~DEF.ghi_jkl-MNOpqr123456789XYZ'
NOVYJ = 'uzkij~SEKRET.novyj_1234567890abcdefgh'
TOKEN = '123456:FAKE-bot-token-xxxxxxxxxxxxxxxxxxxxxx'
JSON_KLYUCH = json.dumps({'appId': CLI, 'displayName': 'x', 'password': SEKRET, 'tenant': TEN})
STROKI_KLYUCH = f'AZURE_TENANT_ID={TEN}\nAZURE_CLIENT_ID={CLI}\nAZURE_CLIENT_SECRET={SEKRET}\nexpires=2027-06-30'
ROL_UZ = B.guid_dlya('rol', SUB)
NA_MESTE = [(B.CONTRIBUTOR, G), (B.UAA, G), (B.COST_READER, S)]  # remlab-guard, как его создал владелец (azure-01.md:26)


def jwt(metka, oid):
    return metka + '.' + base64.urlsafe_b64encode(json.dumps({'oid': oid}).encode()).decode().rstrip('=') + '.podpis'


def kto(headers):
    a = (headers or {}).get('Authorization', '')
    try:
        c = a.split('.')[1]
        return json.loads(base64.urlsafe_b64decode(c + '=' * (-len(c) % 4)))['oid']
    except (IndexError, ValueError, KeyError):
        return ''


class Mir:
    """Поддельный интернет: Telegram + login + Graph + ARM с хранилищем назначений ролей. Записывает каждый вызов.
    admin=True — вставлен ключ администратора (раздаёт роли где угодно, (б)); admin=False — раздаёт только по своей UAA на группе (а)."""

    def __init__(self, isx=(), **prava):
        self.p = dict(graph=True, arm_roli=True, sub_cost=True, vidit_gruppu=True, delete_ok=True, uzkij_chitaet=True,
                      lishnyaya_rol=False, sekret_ok=True, podpiski=[SUB], app_est=False, admin=True, snyat_uaa=True,
                      bez_usloviya=False, eshche_sp_contributor=False)
        self.p.update(prava)
        self.vyzovy = []
        self.tg = []
        self.otozvany = []
        self.roli = {}
        n = 0
        for rol, oblast in isx:
            n += 1
            self.dobavit(f'isx-{n}', SP_ISX, rol, oblast)
        self.dobavit('ktl', SP_KTL, B.CONTRIBUTOR, G)
        self.dobavit('vladelec', VLADELEC_OID, OWNER, S, tip='User')
        if self.p['eshche_sp_contributor']:
            self.dobavit('drugoj', 'eeeeeeee-0000-4000-8000-00000000000e', B.CONTRIBUTOR, G)
        if self.p['lishnyaya_rol']:
            self.dobavit('lishn', SP_UZ, B.CONTRIBUTOR, G)

    def dobavit(self, nid, principal, rol, oblast, tip='ServicePrincipal', uslovie=None):
        aid = f'{oblast}/providers/Microsoft.Authorization/roleAssignments/{nid}'
        self.roli[aid] = dict(principal=principal, rol=rol, scope=oblast, tip=tip, uslovie=uslovie)

    def roli_u(self, principal):
        return sorted((r['rol'], r['scope']) for r in self.roli.values() if r['principal'] == principal)

    def mozhet(self, kto_, oblast):
        if not self.p['arm_roli']:
            return False
        if self.p['admin']:
            return oblast != S or self.p['sub_cost']
        return oblast == G and any(r['principal'] == kto_ and r['rol'] == B.UAA and r['scope'] == G for r in self.roli.values())

    def __call__(self, method, url, headers=None, body=None, timeout=60):
        b = body.decode() if body else ''
        self.vyzovy.append((method, url, b))
        if url.startswith('https://api.telegram.org/'):
            metod = url.rsplit('/', 1)[1]
            d = json.loads(b) if b else {}
            self.tg.append((metod, d))
            if metod == 'deleteMessage':
                return 200, {'ok': self.p['delete_ok']}
            return 200, {'ok': True, 'result': []}
        if url.startswith(B.LOGIN):
            f = urllib.parse.parse_qs(b)
            if f['client_secret'][0] == SEKRET and self.p['sekret_ok']:
                return 200, {'access_token': jwt('tok-isx', SP_ISX)}
            if f['client_secret'][0] == NOVYJ:
                return 200, {'access_token': jwt('tok-uz', SP_UZ)}
            return 401, {'error': 'invalid_client', 'error_codes': [7000215]}
        uzkij = 'tok-uz' in (headers or {}).get('Authorization', '')
        ya = kto(headers)
        put = url.split('?')[0]
        q = urllib.parse.unquote(url.split('?', 1)[1]) if '?' in url else ''
        if url.startswith(B.GRAPH):
            if not self.p['graph']:
                return 403, {'error': {'code': 'Authorization_RequestDenied'}}
            if '/applications?$filter' in url:
                return 200, {'value': [{'id': 'obj-1', 'appId': 'app-uz', 'passwordCredentials': [{'keyId': 'star-1'}]}] if self.p['app_est'] else []}
            if "/applications(appId=" in url:
                return 404, {}
            if put.endswith('/applications') and method == 'POST':
                return 201, {'id': 'obj-1', 'appId': 'app-uz', 'passwordCredentials': []}
            if '/servicePrincipals(' in url:
                return 404, {}
            if put.endswith('/servicePrincipals') and method == 'GET':
                assert f"displayName eq '{RG.KONTROLLER}'" in q
                return 200, {'value': [{'id': SP_KTL}]}
            if put.endswith('/servicePrincipals'):
                return 201, {'id': SP_UZ}
            if put.endswith('/addPassword'):
                return 200, {'keyId': 'nov-1', 'secretText': NOVYJ}
            if put.endswith('/removePassword'):
                self.otozvany.append(json.loads(b)['keyId'])
                return 204, {}
        if url.startswith(B.ARM):
            mesto = put[len(B.ARM):]
            oblast = mesto.split('/providers/Microsoft.Authorization')[0]
            if put.endswith('/subscriptions'):
                return 200, {'value': [{'subscriptionId': s, 'state': 'Enabled'} for s in self.p['podpiski']]}
            if '/roleDefinitions/' in put:
                return (201, {}) if self.mozhet(ya, oblast) else (403, {'error': {'code': 'AuthorizationFailed'}})
            if '/roleAssignments/' in put and method == 'PUT':
                if not self.mozhet(ya, oblast):
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                pr = json.loads(b)['properties']
                usl = None if self.p['bez_usloviya'] else pr.get('condition')
                self.dobavit(put.rsplit('/', 1)[1], pr['principalId'], pr['roleDefinitionId'].rsplit('/', 1)[1], oblast, uslovie=usl)
                return 201, {}
            if '/roleAssignments/' in put and method == 'DELETE':
                r = self.roli.get(mesto)
                if r is None:
                    return 404, {}
                if not self.mozhet(ya, G) or (r['rol'] == B.UAA and not self.p['snyat_uaa']):
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                del self.roli[mesto]
                return 200, {}
            if put.endswith('/roleAssignments'):
                if 'assignedTo(' in q:
                    p = re.search(r"assignedTo\('([^']+)'\)", q).group(1)
                    vybor = [(k, r) for k, r in self.roli.items() if r['principal'] == p]
                else:
                    assert 'atScope()' in q
                    vybor = list(self.roli.items())
                return 200, {'value': [{'id': k, 'properties': {
                    'roleDefinitionId': f'{S}/providers/Microsoft.Authorization/roleDefinitions/{r["rol"]}', 'principalId': r['principal'],
                    'principalType': r['tip'], 'scope': r['scope'], 'condition': r['uslovie']}} for k, r in vybor if r['scope'] in (G, S)]}
            if mesto.count('/') == 4 and '/resourceGroups/' in put:
                if not self.p['vidit_gruppu']:
                    return 404, {}
                if uzkij and not self.p['uzkij_chitaet']:
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                return 200, {'name': 'RemLab'}
            if put.endswith('/Microsoft.CostManagement/query'):
                return 200, {'properties': {'rows': [[0.0, 'USD']]}}
        raise AssertionError('неожиданный вызов: ' + method + ' ' + url)


def zapisi(mir):
    """Записывающие вызовы в Azure (ARM) — PUT и DELETE."""
    return [(m, u) for m, u, _ in mir.vyzovy if u.startswith(B.ARM) and m in ('PUT', 'DELETE')]


def papka(tmp_path):
    p = tmp_path / 'etc-guard'
    p.mkdir()
    os.chmod(p, 0o700)
    return p


def bot(tmp_path, mir, log=None):
    kf = papka(tmp_path) / 'guard.env'
    return B.Bot(TOKEN, net=mir, spat=lambda s: None, zhurnal=B.Zhurnal(str(log) if log else None), klyuch_file=str(kf),
                 gruppy=['RemLab'], sejchas=lambda: T0), kf


def upd(text, ot=B.VLADELEC, chat=None, tip='private', mid=7, **kw):
    m = {'message_id': mid, 'from': {'id': ot}, 'chat': {'id': chat or ot, 'type': tip}, 'text': text, **kw}
    return {'update_id': 1, 'message': m}


def otvety(mir):
    return [d.get('text', '') for m, d in mir.tg if m == 'sendMessage']


def vse_baity(mir, tmp_path):
    vse = ' '.join(m + b for m, u, b in mir.vyzovy if 'api.telegram.org' in u)  # токен — в самом адресе Telegram, тела — без него
    for f in tmp_path.rglob('*'):
        if f.is_file() and f.name != 'guard.env':
            vse += f.read_text()
    return vse


# ── доступ ────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('u', [upd(JSON_KLYUCH, ot=12345), upd(JSON_KLYUCH, chat=-100500, tip='group'),
                               upd(JSON_KLYUCH, forward_origin={'type': 'user'}), upd('/start', ot=1)])
def test_chuzhoj_tishina(tmp_path, u):
    mir = Mir()
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(u)
    assert mir.vyzovy == []  # ни ответа, ни удаления, ни Azure
    zap = json.loads(log.read_text().strip())
    assert zap['e'] == 'chuzhoj' and 'text' not in zap and SEKRET not in log.read_text()
    assert not kf.exists()


def test_knopka_menyu(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd(B.KNOPKA))
    metody = [m for m, _ in mir.tg]
    assert metody[:2] == ['setMyCommands', 'setChatMenuButton']
    cmd = mir.tg[0][1]
    assert cmd['scope'] == {'type': 'chat', 'chat_id': B.VLADELEC} and B.KNOPKA in [c['description'] for c in cmd['commands']] and cmd['commands'][0]['description'] == B.KNOPKA_ZAPUSHCHENO
    assert 'Вставьте ключ' in otvety(mir)[0]
    assert B.KNOPKA in [k['text'] for ryad in mir.tg[-1][1]['reply_markup']['keyboard'] for k in ryad]


# ── приём ключа ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_prinyat_uzkij_v_fajle_isxodnogo_net(tmp_path):
    mir = Mir()
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(upd(JSON_KLYUCH))
    assert mir.tg[0] == ('deleteMessage', {'chat_id': B.VLADELEC, 'message_id': 7})  # удаление — первым делом
    assert otvety(mir)[-1].startswith('✅ Принят, работает')
    assert stat.S_IMODE(os.stat(kf).st_mode) == 0o600
    t = kf.read_text()
    assert f'AZURE_CLIENT_SECRET={NOVYJ}\n' in t and 'AZURE_CLIENT_ID=app-uz\n' in t and f'AZURE_SUBSCRIPTION_ID={SUB}' in t
    assert SEKRET not in t and CLI not in t  # исходный ключ не сохранён
    assert 'AZURE_KEY_EXPIRES=2027-12-23' in t
    assert not os.path.exists(str(kf) + '.tmp')
    for s in (SEKRET, NOVYJ, TOKEN):  # нигде наружу: ни в ответах, ни в журнале
        assert s not in vse_baity(mir, tmp_path)


def test_roli_uzkogo_tolko_nashi(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    rol = [json.loads(bd) for m, u, bd in mir.vyzovy if '/roleDefinitions/' in u and m == 'PUT'][0]
    deistviya = rol['properties']['permissions'][0]['actions']
    assert rol['properties']['assignableScopes'] == [f'/subscriptions/{SUB}/resourceGroups/RemLab']
    assert not any(a.endswith('/write') or '*' in a for a in deistviya)
    # раздел прав (Microsoft.Authorization): чтение + снятие роли; снятие — только с условием (test_uslovie_*), выдать роль ключ не может
    assert {a for a in deistviya if a.lower().startswith('microsoft.authorization/')} == {
        'Microsoft.Authorization/roleAssignments/read', 'Microsoft.Authorization/roleAssignments/delete'}
    assert 'Microsoft.Compute/virtualMachines/deallocate/action' in deistviya
    nazn = [u.split('/providers/')[0] for m, u, _ in mir.vyzovy if '/roleAssignments/' in u and m == 'PUT']
    assert sorted(nazn) == sorted([f'{B.ARM}/subscriptions/{SUB}/resourceGroups/RemLab'] + [f'{B.ARM}/subscriptions/{SUB}'] * 2)
    # проверка узким ключом — только чтение
    uz = [(m, u) for m, u, _ in mir.vyzovy if u.startswith(B.ARM) and 'tok' not in u][-3:]
    assert [m for m, _ in uz] == ['GET', 'POST', 'GET'] and uz[1][1].split('?')[0].endswith('Microsoft.CostManagement/query')


def test_rashody_na_gruppe_esli_net_prav_na_podpisku(tmp_path):
    mir = Mir(sub_cost=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'группы RemLab' in otvety(mir)[-1] and kf.exists()


def test_stroki_azure_tozhe(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(f'AZURE_TENANT_ID={TEN}\nAZURE_CLIENT_ID={CLI}\nexport AZURE_CLIENT_SECRET="{SEKRET}"\nAZURE_SUBSCRIPTION_ID={SUB}'))
    assert otvety(mir)[-1].startswith('✅') and kf.exists()


@pytest.mark.parametrize('prava,slova', [
    (dict(graph=False), 'Application.ReadWrite.OwnedBy'),
    (dict(arm_roli=False), 'User Access Administrator'),
    (dict(vidit_gruppu=False), 'нет группы ресурсов «RemLab»'),
    (dict(sekret_ok=False), 'секрет не подошёл'),
    (dict(podpiski=[SUB, '44444444-4444-4444-4444-444444444444']), 'несколько подписок'),
    (dict(uzkij_chitaet=False), 'узкий ключ не видит группу'),
    (dict(lishnyaya_rol=True), 'лишние роли'),
])
def test_ne_podoshel_chestno_i_nichego_ne_sohraneno(tmp_path, prava, slova):
    mir = Mir(**prava)
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert o.startswith('❗ Не подошёл: ') and slova in o and 'Ничего не сохранено' in o
    assert not kf.exists()
    assert mir.tg[0][0] == 'deleteMessage'
    for s in (SEKRET, NOVYJ, TOKEN):
        assert s not in vse_baity(mir, tmp_path)
    if prava.get('uzkij_chitaet') is False or prava.get('lishnyaya_rol'):
        assert mir.otozvany == ['nov-1']  # новый секрет не сохранён → отозван


@pytest.mark.parametrize('tekst,slova', [
    ('{"appId": "' + CLI + '", "password": "x"', 'JSON не читается'),
    (json.dumps({'appId': CLI, 'password': SEKRET}), 'нет tenant'),
    (json.dumps({'appId': 'ne-guid', 'password': SEKRET, 'tenant': TEN}), 'нет appId'),
    (json.dumps({'appId': CLI, 'password': 'korotko', 'tenant': TEN}), 'нет секрета'),
])
def test_format(tmp_path, tekst, slova):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(tekst))
    assert mir.tg[0][0] == 'deleteMessage'  # похоже на ключ — удалено даже при плохом формате
    assert slova in otvety(mir)[-1] and not kf.exists()
    assert not any(u.startswith(B.LOGIN) for _, u, _ in mir.vyzovy)  # в Azure не ходили


def test_ne_udalilos_skazat(tmp_path):
    mir = Mir(delete_ok=False)
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert any('удалите его в чате сами' in o for o in otvety(mir))


def test_povtor_zamenyaet_i_otzyvaet_staryj(tmp_path):
    mir = Mir(app_est=True)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅')
    assert mir.otozvany == ['star-1']  # прежний секрет сторожа — отозван после записи нового
    assert not [u for m, u, _ in mir.vyzovy if u.split('?')[0].endswith('/applications') and m == 'POST']  # нового приложения нет


def test_papka_ne_700_ne_sohranyaem(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    os.chmod(kf.parent, 0o755)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'папка ключа не закрыта' in otvety(mir)[-1] and not kf.exists()
    assert mir.otozvany == ['nov-1']


def test_obychnyj_tekst_ne_klyuch(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd('привет'))
    assert [m for m, _ in mir.tg] == ['sendMessage'] and 'Не понял' in otvety(mir)[0]


# ── статус, напоминание, файл ──────────────────────────────────────────────────────────────────────────────────────
def test_status_i_napominanie(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    assert 'Ключа у сторожа нет' in b.status()
    kf.write_text('AZURE_CLIENT_SECRET=x\nAZURE_KEY_EXPIRES=2027-01-10T12:00:00Z\n')
    assert '10.01.2027' in b.status() and '18 дн' in b.status()
    st = {}
    b.napominanie(st)
    b.napominanie(st)
    assert sum('кончается' in o for o in otvety(mir)) == 1  # раз в сутки


def test_chitat_pole_sekret_nelzya(tmp_path):
    with pytest.raises(ValueError):
        B.chitat_pole(str(tmp_path / 'x'), 'AZURE_CLIENT_SECRET')


def test_skryt():
    assert B.skryt(f'a {SEKRET} b', [SEKRET, '']) == 'a ••• b'


def test_tolko_stdlib_i_net_print_klyucha():
    src = open(B.__file__, encoding='utf-8').read()
    import ast
    mods = {n.names[0].name.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import)}
    mods |= {n.module.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= {'__future__', 'json', 'os', 're', 'stat', 'sys', 'time', 'urllib', 'uuid', 'datetime', 'chto_zapushcheno', 'base64', 'remlab_guard'}
    assert 'print(' not in src.replace("print('проба: '", '')  # печать только в --proba, без ключей


def test_proba_bez_seti(tmp_path, monkeypatch, capsys):
    p = papka(tmp_path)
    tok = p / 'bot.token'
    tok.write_text('x')
    os.chmod(tok, 0o600)
    st = tmp_path / 'state'
    st.mkdir()
    os.chmod(st, 0o700)
    monkeypatch.setattr(B, 'TOKEN_FILE', str(tok))
    monkeypatch.setattr(B, 'KLYUCH_FILE', str(p / 'guard.env'))
    monkeypatch.setattr(B, 'STATE_DIR', str(st))
    monkeypatch.setattr(B, 'http', lambda *a, **k: pytest.fail('сеть в --proba'))
    assert B.main(['--proba']) == 0 and 'всё закрыто' in capsys.readouterr().out
    os.chmod(tok, 0o644)
    assert B.main(['--proba']) == 1 and 'права' in capsys.readouterr().out


# ── юниты: бот под remlab-guard, границы службы (владелец TG 4624) ─────────────────────────────────────────────────
def unit(imya):
    d = {}
    for line in open(os.path.join(KORNI, 'infra', 'azure-guard', imya), encoding='utf-8'):
        line = line.strip()
        if line and not line.startswith(('#', '[')) and '=' in line:
            k, v = line.split('=', 1)
            d.setdefault(k, []).append(v)
    return d


def test_yunit_bota_granicy():
    u = unit('remlab-guard-bot.service')
    assert u['User'] == ['remlab-guard'] and u['Group'] == ['remlab-guard']
    for k, v in {'NoNewPrivileges': 'yes', 'ProtectSystem': 'strict', 'ProtectHome': 'yes', 'PrivateTmp': 'yes',
                 'PrivateDevices': 'yes', 'RestrictSUIDSGID': 'yes', 'UMask': '0077', 'CapabilityBoundingSet': ''}.items():
        assert u[k] == [v], k
    assert u['ReadWritePaths'] == ['/etc/remlab-guard /var/lib/remlab-guard']  # писать — только своё
    assert u['ExecStart'] == ['/usr/bin/python3 -I -B /opt/remlab-guard/klyuch_bot.py']  # код из /opt (root), без сайта и venv
    env = dict(e.split('=', 1) for e in u['Environment'])
    assert env['GUARD_BOT_TOKEN'].startswith('/etc/remlab-guard/') and env['GUARD_ENV'].startswith('/etc/remlab-guard/')
    assert not any('/home/' in x for v in u.values() for x in v)


def test_klyuch_vklyuchaet_storozha():
    p = unit('remlab-guard-klyuch.path')
    assert p['PathChanged'] == ['/etc/remlab-guard/guard.env'] and p['Unit'] == ['remlab-guard-klyuch.service']
    s = unit('remlab-guard-klyuch.service')
    assert s['ExecStart'] == ['/usr/bin/systemctl restart remlab-guard.service'] and s['Type'] == ['oneshot']
    assert B.KLYUCH_FILE == '/etc/remlab-guard/guard.env' and B.TOKEN_FILE == '/etc/remlab-guard/bot.token'


def test_spisok_sudo_proveryaet_permission_denied():
    t = open(os.path.join(KORNI, 'infra', 'azure-guard', 'sudo-ustanovka.md'), encoding='utf-8').read()
    assert 'cat /etc/remlab-guard/bot.token; cat /etc/remlab-guard/guard.env; ls /etc/remlab-guard' in t
    assert 'Permission denied' in t and '-m 700 /etc/remlab-guard' in t and '-m 400' in t
    # в /opt ставится каждый наш модуль, который бот импортирует (иначе служба падает при старте)
    import ast
    nashi = {n.names[0].name for n in ast.walk(ast.parse(open(B.__file__, encoding='utf-8').read())) if isinstance(n, ast.Import)} & {'chto_zapushcheno', 'remlab_guard'}
    for mod, papka_ in (('klyuch_bot', 'bot'), ('chto_zapushcheno', 'bot'), ('remlab_guard', 'storozh')):
        assert mod in nashi | {'klyuch_bot'} and f'{papka_}/{mod}.py' in t, mod


# ── роль сторожа: один источник со сторожем, снятие — только Contributor у контроллера (директор 22.12, ❓9 ❓10) ──────
def test_prava_roli_iz_storozha():
    assert B.DEJSTVIYA is RG.ROL_DEJSTVIYA
    for deistvie, prava in RG.PRAVA_DEJSTVIJ.items():  # каждое действие сторожа — в роли
        assert set(prava) <= set(B.DEJSTVIYA), deistvie
    assert set(B.DEJSTVIYA) == set(RG.PRAVA_CHTENIYA) | {p for v in RG.PRAVA_DEJSTVIJ.values() for p in v}  # и ничего сверх
    assert 'Microsoft.Compute/disks/delete' in B.DEJSTVIYA  # «удалить VM с дисками» (remlab_guard: денежный предел)
    assert len(B.DEJSTVIYA) == len(set(B.DEJSTVIYA))
    # публичный IP — только видеть (директор 22.12): в разделе сети ни удаления, ни записи
    assert 'Microsoft.Network/publicIPAddresses/read' in B.DEJSTVIYA
    assert [a for a in B.DEJSTVIYA if a.lower().startswith('microsoft.network/')] == ['Microsoft.Network/publicIPAddresses/read']


def razreshit(uslovie, deistvie, rol, principal):
    """Как Azure читает наше условие (ABAC 2.0): действие не «снять роль» — без условия; «снять» — только если обе строки совпали."""
    m = re.fullmatch(r"\(\(!\(ActionMatches\{'([^']+)'\}\)\) OR \(@Resource\[Microsoft\.Authorization/roleAssignments:RoleDefinitionId\] "
                     r"ForAnyOfAnyValues:GuidEquals \{([0-9a-f-]{36})\} AND @Resource\[Microsoft\.Authorization/roleAssignments:PrincipalId\] "
                     r"ForAnyOfAnyValues:GuidEquals \{([0-9a-f-]{36})\}\)\)", uslovie)
    assert m, uslovie
    return deistvie != m.group(1) or (rol == m.group(2) and principal == m.group(3))


@pytest.mark.parametrize('deistvie,rol,principal,mozhno', [
    (B.SNYAT_ROL, B.CONTRIBUTOR, SP_KTL, True),            # то, ради чего право: Contributor у контроллера
    (B.SNYAT_ROL, B.CONTRIBUTOR, VLADELEC_OID, False),     # Contributor у владельца
    (B.SNYAT_ROL, OWNER, VLADELEC_OID, False),             # Owner владельца
    (B.SNYAT_ROL, B.UAA, SP_KTL, False),                   # другая роль контроллера
    (B.SNYAT_ROL, ROL_UZ, SP_ISX, False),                  # своя роль сторожа
    (B.SNYAT_ROL, B.CONTRIBUTOR, SP_UZ, False),            # Contributor у самого сторожа / чужого приложения
    ('Microsoft.Compute/virtualMachines/deallocate/action', B.CONTRIBUTOR, VLADELEC_OID, True),  # прочие права роли — как были
])
def test_uslovie_snimat_tolko_contributor_kontrollera(deistvie, rol, principal, mozhno):
    assert razreshit(B.uslovie_snyatiya(SP_KTL), deistvie, rol, principal) is mozhno


def test_uslovie_na_naznachenii_roli_storozha(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅')
    nazn = {u.split('/providers/')[0][len(B.ARM):] + '|' + json.loads(bd)['properties']['roleDefinitionId'].rsplit('/', 1)[1]: json.loads(bd)['properties']
            for m, u, bd in mir.vyzovy if '/roleAssignments/' in u and m == 'PUT'}
    svoya = nazn[f'{G}|{ROL_UZ}']
    assert svoya['condition'] == B.uslovie_snyatiya(SP_KTL) and svoya['conditionVersion'] == '2.0'
    assert all('condition' not in p for k, p in nazn.items() if not k.endswith(ROL_UZ))  # чтение — без условия, оно ему не нужно
    assert 'снять роль может только Contributor у «remlab-controller»' in otvety(mir)[-1]


def test_bez_usloviya_ne_sohranyaem(tmp_path):
    mir = Mir(bez_usloviya=True)  # Azure не сохранил условие → ключ мог бы снимать любые роли
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'нет условия' in otvety(mir)[-1] and not kf.exists() and mir.otozvany == ['nov-1']


@pytest.mark.parametrize('prava,slova', [
    (dict(graph=False, eshche_sp_contributor=True), 'однозначно'),  # без Graph: два приложения с Contributor — не гадаем
])
def test_kontroller_ne_ugadyvaem(tmp_path, prava, slova):
    mir = Mir(isx=NA_MESTE, admin=False, **prava)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert slova in otvety(mir)[-1] and not kf.exists() and zapisi(mir) == []


# ── (а) ключ владельца remlab-guard — сузить на месте (директор 22.12, ❓8) ──────────────────────────────────────────
def test_na_meste_suzhaet_i_snimaet_shirokie(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(upd(STROKI_KLYUCH))
    o = otvety(mir)[-1]
    assert o.startswith('✅ Принят, работает. Ваш ключ «remlab-guard» я сузил: снял с него Contributor и User Access Administrator'), o
    assert '30.06.2027' in o
    assert mir.roli_u(SP_ISX) == sorted([(ROL_UZ, G), (B.COST_READER, S), (B.READER, G)])  # ровно: своя роль, чтение
    svoya = [r for r in mir.roli.values() if r['principal'] == SP_ISX and r['rol'] == ROL_UZ][0]
    assert svoya['uslovie'] == B.uslovie_snyatiya(SP_KTL)
    assert mir.roli_u(SP_KTL) == [(B.CONTRIBUTOR, G)] and mir.roli_u(VLADELEC_OID) == [(OWNER, S)]  # чужие роли не тронуты
    udal = [u for m, u in zapisi(mir) if m == 'DELETE']
    assert [u.split('/roleAssignments/')[1].split('?')[0] for u in udal] == ['isx-1', 'isx-2']  # Contributor, потом UAA — последним
    assert all(u.startswith(B.ARM + G + '/providers/') for u in udal)  # снимали только на группе
    t = kf.read_text()
    assert f'AZURE_CLIENT_ID={CLI}\n' in t and f'AZURE_CLIENT_SECRET={SEKRET}\n' in t and 'AZURE_KEY_EXPIRES=2027-06-30T23:59:59Z' in t
    assert 'AZURE_COST_SCOPE=subscription' in t and 'AZURE_READ_SCOPE=group' in t
    assert mir.otozvany == [] and not any(m == 'POST' and u.split('?')[0].endswith('/addPassword') for m, u, _ in mir.vyzovy)
    for s in (SEKRET, TOKEN):
        assert s not in vse_baity(mir, tmp_path)
    assert json.loads(log.read_text().strip().splitlines()[-1])['shag'] == 'na_meste'


def test_na_meste_povtor_nichego_ne_pishet(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅')
    do = len(zapisi(mir))
    kf.unlink()
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and len(zapisi(mir)) == do and kf.exists()  # уже узкий: записей в Azure нет, файл есть
    assert 'срок не известен' in b.status()  # без expires — честно


@pytest.mark.parametrize('isx,slova', [
    (NA_MESTE + [(OWNER, G)], 'роли кроме Contributor'),          # Owner — не наш ключ сторожа
    ([(B.CONTRIBUTOR, S), (B.UAA, G)], 'на всю подписку'),        # Contributor на подписке — с группы не снять
    ([(B.CONTRIBUTOR, G)], 'Application.ReadWrite.OwnedBy'),       # нет UAA — раздавать роли нечем; оба пути названы
])
def test_na_meste_otkaz_do_pervoj_zapisi(tmp_path, isx, slova):
    mir = Mir(isx=isx, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert o.startswith('❗ Не подошёл: ') and slova in o and not kf.exists()
    assert zapisi(mir) == []  # в Azure ничего не менял
    assert sorted(mir.roli_u(SP_ISX)) == sorted(isx)


def test_na_meste_ne_snyal_uaa_povtor_dodelyvaet(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, snyat_uaa=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'снять с ключа не смог: User Access Administrator' in o and 'ещё раз' in o and not kf.exists()
    assert (B.UAA, G) in mir.roli_u(SP_ISX) and (B.CONTRIBUTOR, G) not in mir.roli_u(SP_ISX)
    mir.p['snyat_uaa'] = True
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and 'снял с него User Access Administrator' in otvety(mir)[-1] and kf.exists()
    assert mir.roli_u(SP_ISX) == sorted([(ROL_UZ, G), (B.COST_READER, S), (B.READER, G)])


def test_srok_iz_portala_formaty():
    assert B.razobrat_srok('30/06/2027') == B.razobrat_srok('2027-06-30') == B.razobrat_srok('30.06.2027')
    with pytest.raises(B.Otkaz):
        B.razobrat_srok('скоро')
