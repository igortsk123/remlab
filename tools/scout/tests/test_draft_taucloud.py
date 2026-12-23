"""T-20261223-taucloud: адрес человека за узлом Taucloud в сервисе кадров (то же, что `lib/ratelimit/taucloud.ts`). Выключатель TAUCLOUD_REAL_IP=1, по умолчанию выкл. —
тогда `real_ip` отдаёт первое значение, лимит «с адреса» не расширяется (как было). Без HTTP-сервера и рендера: чистые функции и счётчик."""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import draft_guard as G  # noqa: E402

NODE, NODE2 = '5.180.47.168', '87.228.32.93'


@pytest.fixture
def tau(monkeypatch):
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    monkeypatch.setenv('TAUCLOUD_NODES', f'{NODE} {NODE2}')
    monkeypatch.delenv('TAUCLOUD_NODE_FACTOR', raising=False)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for k in ('TAUCLOUD_REAL_IP', 'TAUCLOUD_NODES', 'TAUCLOUD_NODE_FACTOR'):
        monkeypatch.delenv(k, raising=False)
    G._IP_HITS.clear()
    G._PINNED.clear()
    yield
    G._IP_HITS.clear()
    G._PINNED.clear()


def test_off_by_default_first_value_as_before(monkeypatch):
    for env in ({}, {'TAUCLOUD_NODES': NODE}, {'TAUCLOUD_REAL_IP': '0', 'TAUCLOUD_NODES': NODE}, {'TAUCLOUD_REAL_IP': 'true', 'TAUCLOUD_NODES': NODE}):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        assert G.real_ip(f'7.7.7.7, {NODE}') == '7.7.7.7'
        assert G.real_ip(NODE) == NODE
        assert G.real_ip('') == ''
        assert G.node_factor(NODE) == 1
        assert G.limit_key({'X-Forwarded-For': f'7.7.7.7, {NODE}', 'Host': 'remont-lab.online'}) == ('7.7.7.7', '', 'ip')
        for k in env:
            monkeypatch.delenv(k)


def test_on_without_nodes_changes_nothing(monkeypatch):
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    assert G.real_ip(f'7.7.7.7, {NODE}') == '7.7.7.7'
    assert G.real_ip(NODE) == NODE
    assert G.node_factor(NODE) == 1


def test_on_human_behind_node(tau):
    assert G.real_ip(f'9.9.9.9, {NODE}') == '9.9.9.9'
    assert G.real_ip(f'9.9.9.9, {NODE}, {NODE2}') == '9.9.9.9'
    # клиент дописал чужой адрес слева — берём того, кого видел узел
    assert G.real_ip(f'6.6.6.6, 9.9.9.9, {NODE}') == '9.9.9.9'
    assert G.real_ip(f'{NODE}, 9.9.9.9, {NODE2}') == '9.9.9.9'
    # прямой запрос: Caddy заменил заголовок адресом соединения
    assert G.real_ip('8.8.4.4') == '8.8.4.4'
    # цепочка целиком из узлов — остаётся адрес узла
    assert G.real_ip(f'{NODE}, {NODE2}') == NODE
    assert G.real_ip('') == ''


def test_nodes_list_networks_mapped_and_garbage(monkeypatch):
    monkeypatch.setenv('TAUCLOUD_REAL_IP', '1')
    monkeypatch.setenv('TAUCLOUD_NODES', '10.0.0.0/8, abc 300.1.1.1 1.2.3.4/40 ::1 5.5.5.5/32')
    assert len(G._tau_nodes()) == 2
    assert G.real_ip('9.9.9.9, 10.20.30.40') == '9.9.9.9'
    assert G.real_ip('9.9.9.9, ::ffff:5.5.5.5') == '9.9.9.9'
    assert G.real_ip('9.9.9.9, 11.0.0.1') == '11.0.0.1'  # не узел


def test_limit_key_uses_human_and_ru_key_still_passes(tau):
    assert G.limit_key({'X-Forwarded-For': f'9.9.9.9, {NODE}', 'Host': 'remont-lab.online'}) == ('9.9.9.9', '', 'ip')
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
    """Лимит с адреса узла шире в 50 раз; с адреса человека — обычный."""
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
