"""T-20261223-taucloud: адрес человека за узлом Taucloud в сервисе кадров (то же, что `lib/ratelimit/taucloud.ts`). Выключатель TAUCLOUD_REAL_IP=1, по умолчанию выкл. —
тогда `real_ip` отдаёт первое значение, лимит «с адреса» не расширяется (как было). Не зависим от имени заголовка: читаем X-Forwarded-For (справа, мимо сетей Taucloud) и
X-Real-IP — но только если соединение (последний адрес X-Forwarded-For, его ставит Caddy) пришло из сети Taucloud. Без HTTP-сервера и рендера: чистые функции и счётчик."""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import draft_guard as G  # noqa: E402

NODE, NODE2 = '5.180.47.168', '87.228.32.93'


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ('TAUCLOUD_REAL_IP', 'TAUCLOUD_NODES', 'TAUCLOUD_NODE_FACTOR'):
        monkeypatch.delenv(k, raising=False)
    G._IP_HITS.clear()
    G._PINNED.clear()
    yield
    G._IP_HITS.clear()
    G._PINNED.clear()


@pytest.fixture
def tau(monkeypatch):
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    monkeypatch.setenv('TAUCLOUD_NODES', f'{NODE} {NODE2}')


def test_off_by_default_first_value_as_before(monkeypatch):
    for env in ({}, {'TAUCLOUD_NODES': NODE}, {'TAUCLOUD_REAL_IP': '0', 'TAUCLOUD_NODES': NODE}, {'TAUCLOUD_REAL_IP': 'true', 'TAUCLOUD_NODES': NODE}):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        assert G.real_ip(f'7.7.7.7, {NODE}') == '7.7.7.7'
        assert G.real_ip(NODE, '6.6.6.6') == NODE
        assert G.real_ip('') == ''
        assert G.node_factor(NODE) == 1
        assert G.limit_key({'X-Forwarded-For': f'7.7.7.7, {NODE}', 'Host': 'remont-lab.online'}) == ('7.7.7.7', '', 'ip')
        for k in env:
            monkeypatch.delenv(k)


def test_on_without_nodes_takes_connection_not_first_value(monkeypatch):
    """В3 (приёмка r5): выключатель включён, узлов нет/не разобрались — Caddy уже мог довериться узлам, «первое значение» прислал клиент → берём адрес соединения."""
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    assert G.real_ip(f'7.7.7.7, {NODE}') == NODE
    assert G.real_ip(NODE, '6.6.6.6') == NODE
    monkeypatch.setenv('TAUCLOUD_NODES', 'мусор 1.2.3 300.1.1.1 0.0.0.0/0')
    assert G.real_ip(f'1.2.3.4, {NODE}') == NODE
    assert G.limit_key({'X-Forwarded-For': f'1.2.3.4, {NODE}', 'Host': 'remont-lab.online'}) == (NODE, '', 'ip')
    assert G.real_ip('') == ''                                                # заголовка нет вовсе — как было
    assert G.node_factor(NODE) == 1


def test_connection_from_node_human_from_xff(tau):
    assert G.real_ip(f'9.9.9.9, {NODE}') == '9.9.9.9'
    assert G.real_ip(f'9.9.9.9, {NODE}, {NODE2}') == '9.9.9.9'
    assert G.real_ip(f'6.6.6.6, 9.9.9.9, {NODE}') == '9.9.9.9'          # клиент дописал слева чужое
    assert G.real_ip(f'{NODE}, 9.9.9.9, {NODE2}') == '9.9.9.9'          # выдал себя за узел слева
    assert G.real_ip(f'9.9.9.9, {NODE}', '6.6.6.6') == '9.9.9.9'        # X-Forwarded-For выигрывает у X-Real-IP


def test_connection_from_node_only_x_real_ip(tau):
    assert G.real_ip(NODE, '9.9.9.9') == '9.9.9.9'
    assert G.real_ip(NODE, '2a02:6b8::1') == '2a02:6b8::1'
    for bad in ('', '  ', 'not-an-ip', '9.9.9.9, 8.8.8.8', '<script>', NODE2, '999.1.1.1'):
        assert G.real_ip(NODE, bad) == NODE, bad                       # мусор или узел — остаётся адрес узла
    assert G.real_ip(f'{NODE}, {NODE2}') == NODE2


def test_forgery_from_outside_connection_not_node(tau):
    assert G.real_ip('8.8.4.4', '6.6.6.6') == '8.8.4.4'                 # прямой запрос: чужой X-Real-IP не читается
    assert G.real_ip('8.8.4.4') == '8.8.4.4'
    assert G.real_ip(f'{NODE}, 8.8.4.4') == '8.8.4.4'                  # цепочка с «узлом» слева, соединение — не узел
    assert G.real_ip(f'9.9.9.9, {NODE}, 8.8.4.4', NODE2) == '8.8.4.4'
    assert G.real_ip('') == ''


def test_nodes_list_networks_mapped_and_garbage(monkeypatch):
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    monkeypatch.setenv('TAUCLOUD_NODES', '10.0.0.0/8, abc 300.1.1.1 1.2.3.4/40 ::1 5.5.5.5/32')
    assert len(G._tau_nodes()) == 2
    assert G.real_ip('9.9.9.9, 10.20.30.40') == '9.9.9.9'
    assert G.real_ip('9.9.9.9, ::ffff:5.5.5.5') == '9.9.9.9'
    assert G.real_ip('9.9.9.9, 11.0.0.1') == '11.0.0.1'                 # соединение не из узла


def test_limit_key_uses_human_and_ru_key_still_passes(tau):
    assert G.limit_key({'X-Forwarded-For': f'9.9.9.9, {NODE}', 'Host': 'remont-lab.online'}) == ('9.9.9.9', '', 'ip')
    assert G.limit_key({'X-Forwarded-For': NODE, 'X-Real-IP': '9.9.9.9', 'Host': 'remont-lab.online'}) == ('9.9.9.9', '', 'ip')
    assert G.limit_key({'X-Forwarded-For': '8.8.4.4', 'X-Real-IP': '9.9.9.9', 'Host': 'remont-lab.online'}) == ('8.8.4.4', '', 'ip')
    k = 'ru:v:' + 'a' * 32
    assert G.limit_key({'X-Forwarded-For': k, 'Host': 'draft:8099'})[::2] == (k, 'app')
    assert G.limit_key({'Host': 'remont-lab.online'}) == ('', '', 'ip')


def test_node_factor(tau, monkeypatch):
    assert G.node_factor(NODE) == 50
    assert G.node_factor('9.9.9.9') == 1
    monkeypatch.setenv('TAUCLOUD_NODE_FACTOR', '10')
    assert G.node_factor(NODE) == 10
    for bad in ('0', '-3', 'x', ''):
        monkeypatch.setenv('TAUCLOUD_NODE_FACTOR', bad)
        assert G.node_factor(NODE) == 50


def test_limit_allowed_widens_only_for_node_address(tau, monkeypatch):
    calls = []
    monkeypatch.setattr(G, 'ip_allowed', lambda ip, kind, now=None, factor=1: calls.append((ip, kind, factor)) or True)
    G.limit_allowed({'X-Forwarded-For': NODE, 'Host': 'remont-lab.online'}, 'render')
    G.limit_allowed({'X-Forwarded-For': f'9.9.9.9, {NODE}', 'Host': 'remont-lab.online'}, 'render')
    assert calls == [(NODE, 'render', 50), ('9.9.9.9', 'render', 1)]
    calls.clear()
    monkeypatch.delenv('TAUCLOUD_REAL_IP')
    G.limit_allowed({'X-Forwarded-For': NODE, 'Host': 'remont-lab.online'}, 'render')
    assert calls == [(NODE, 'render', 1)]


def test_real_counter_node_gets_wide_bucket(tau, monkeypatch):
    """В деле: с адреса узла проходит ×50, потом отказ; человек за тем же узлом считается отдельно."""
    monkeypatch.setitem(G.IP_LIMITS, 'render', (4, 600))
    hdr = {'X-Forwarded-For': NODE, 'Host': 'remont-lab.online'}
    n = 0
    while G.limit_allowed(hdr, 'render') and n < 100000:
        n += 1
    assert n == 4 * 50, n
    assert G.limit_allowed({'X-Forwarded-For': f'9.9.9.9, {NODE}', 'Host': 'remont-lab.online'}, 'render') is True


# ── приёмка r5 (23.12): В1 — режим источника адреса, В2 — мусор в цепочке, Ж1 — широкие сети ────────────────────────────────────────────
def test_mode_auto_default_and_real_ip_ignores_left_chain(tau, monkeypatch):
    assert G.real_ip(f'9.9.9.9, {NODE}') == '9.9.9.9'                       # auto по умолчанию — как раньше
    monkeypatch.setenv('TAUCLOUD_IP_HEADER', 'real-ip')
    assert G.real_ip(f'1.2.3.4, {NODE}', '9.9.9.9') == '9.9.9.9'            # цепочка левее узла не читается
    assert G.real_ip(f'1.2.3.4, {NODE}') == NODE                            # X-Real-IP нет — адрес узла, а не подделка 1.2.3.4
    assert G.real_ip('8.8.4.4', '6.6.6.6') == '8.8.4.4'                     # не от узла — адрес соединения
    monkeypatch.setenv('TAUCLOUD_IP_HEADER', 'xff')
    assert G.real_ip(f'9.9.9.9, {NODE}', '6.6.6.6') == '9.9.9.9'
    assert G.real_ip(NODE, '6.6.6.6') == NODE                               # X-Real-IP в этом режиме не читается
    monkeypatch.setenv('TAUCLOUD_IP_HEADER', 'gde-ya')
    assert G.real_ip(f'9.9.9.9, {NODE}') == NODE                            # незнакомое: адрес соединения, НЕ первое значение (В3)
    assert G.real_ip(f'1.2.3.4, {NODE}', '9.9.9.9') == NODE
    assert G.limit_key({'X-Forwarded-For': f'1.2.3.4, {NODE}', 'Host': 'remont-lab.online'}) == (NODE, '', 'ip')
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '0')
    assert G.real_ip(f'9.9.9.9, {NODE}') == '9.9.9.9'                       # выключено — как было, режим не важен
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    assert G.node_factor(NODE) == 50                                        # коэффициент от режима не зависит


@pytest.mark.parametrize('junk', ['мусор', 'abc', 'a:', '1:2', '1.2.3', '999.1.1.1', '9.9.9.9x', '<b>', '::g', '1::2::3', 'fe80::1%eth0'])
def test_junk_in_chain_is_not_a_limit_key(tau, junk):
    assert G.real_ip(f'{junk}, {NODE}') == NODE
    assert G.limit_key({'X-Forwarded-For': f'{junk}, {NODE}', 'Host': 'remont-lab.online'}) == (NODE, '', 'ip')
    assert G.real_ip(f'9.9.9.9, {junk}, {NODE}') == '9.9.9.9'
    assert G.real_ip(f'2a02:6b8::1, {NODE}') == '2a02:6b8::1'


def test_wide_nodes_networks_dropped(monkeypatch):
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    monkeypatch.setenv('TAUCLOUD_NODES', '0.0.0.0/0 1.0.0.0/4 10.0.0.0/7')
    assert G._tau_nodes() == []
    assert G.real_ip(f'9.9.9.9, {NODE}') == NODE and G.node_factor('8.8.8.8') == 1  # узлов нет — адрес соединения (В3)
    monkeypatch.setenv('TAUCLOUD_NODES', '10.0.0.0/8 5.180.47.168/32 5.180.47.0/24')
    assert len(G._tau_nodes()) == 3


@pytest.mark.parametrize('xff', ['9.9.9.9, мусор', 'ru:v:' + 'a' * 32])
def test_on_garbage_connection_address_old_path(tau, xff):
    """Последний адрес негоден = вызов мимо Caddy (приложение → draft шлёт ключ `ru:…`): прежний путь, ключ не теряется."""
    assert G.real_ip(xff) == xff.split(',')[0].strip()


def test_b3_r5_red_probes(monkeypatch):
    """Красные пробы r5 (круг 2), Python-сторона: незнакомый режим / мусорные узлы при включённом выключателе + подмена слева."""
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    monkeypatch.setenv('TAUCLOUD_NODES', f'{NODE} {NODE2}')
    monkeypatch.setenv('TAUCLOUD_IP_HEADER', 'bogus')
    assert G.real_ip(f'1.2.3.4, {NODE}') != '1.2.3.4'
    monkeypatch.delenv('TAUCLOUD_IP_HEADER')
    monkeypatch.setenv('TAUCLOUD_NODES', 'мусор')
    assert G.real_ip(f'1.2.3.4, {NODE}') != '1.2.3.4'
