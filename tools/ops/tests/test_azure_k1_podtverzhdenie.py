"""Z113, шаг 1 совета (25.12; разбор Astra): К1/К2 пишутся владельцу ТОЛЬКО по подтверждённому чтением Azure результату, а не вместе с командой.
Строка-намерение («выключил …») ждёт в `k1_zhdet`; подтвердил свежий снимок (нет ресурса / не работает) — К1 уходит в чат; нет за 15 минут — К4;
чтение Azure не удалось — ничего не подтверждаем и не отменяем; роль контроллера: после DELETE назначения перечитываются."""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'storozh'))
from test_azure_storozh_boevoj import AZ, ENV, G1, KTL, T0, OBL, rol, s, vmid  # noqa: E402,F401
import remlab_guard as G  # noqa: E402


def _k1(s_):
    return [t for t in s_.outbox() if 'освободить' in t]


def test_k1_не_в_проход_команды_а_после_подтверждения_и_один_раз(s):
    s.fa.vm('vm1', minut=60 * 7, cpu=90.0)
    s.tik('boevoj', T0)
    assert [m for m, _ in s.fa.zapisi()] == ['POST'] and _k1(s) == []
    assert any(z.startswith('освободить: ') for z in s.zhurnal())                  # в Историю (alerts.log) намерение записано сразу
    s.tik('boevoj', T0 + timedelta(minutes=1))
    assert len(_k1(s)) == 1
    s.tik('boevoj', T0 + timedelta(minutes=2))
    s.tik('boevoj', T0 + timedelta(minutes=3))
    assert len(_k1(s)) == 1                                                       # второй раз о том же не пишем


def test_k1_не_пишется_пока_машина_не_гаснет_и_владелец_видит_только_к4(s):
    s.fa.vm('vm1', cpu=1.0)
    s.fa.deallocate_ne_gasit = True
    for k in range(8):
        s.tik('boevoj', T0 + timedelta(seconds=100 * k))
    assert _k1(s) == []                                                            # «выключил» нет: Azure её не выключил
    assert any('не гаснет после 3 попыток' in t for t in s.outbox())               # К4 есть


def test_k1_ждёт_пока_азур_не_читается_и_подтверждается_после(s):
    s.fa.vm('vm1', minut=60 * 7, cpu=90.0)
    s.tik('boevoj', T0)
    s.fa.kod = {'/resources?': 500}                                                # чтение сломано: пустой снимок не значит «выключено»
    s.tik('boevoj', T0 + timedelta(minutes=1))
    assert _k1(s) == []
    s.fa.kod = {}
    s.tik('boevoj', T0 + timedelta(minutes=2))
    assert len(_k1(s)) == 1


def _snimok(rabotaet, azure_ok=True, tip='vm'):
    return dict(azure_ok=azure_ok, resursy=[dict(id=f'{OBL}/providers/Microsoft.Compute/virtualMachines/vm1', tip=tip, rabotaet=rabotaet, aktivno=rabotaet)])


def _baza(tmp_path):
    return G.otkryt(str(tmp_path / 'g.sqlite'))


NAMER = 'освободить: ' + vmid('vm1') + ' — живёт дольше положенного (+1)'


def test_k1_не_подтвердилось_за_15_минут_это_к4_один_раз(tmp_path):
    c = _baza(tmp_path)
    K = G.Stroka(NAMER, 'К1')
    ost, podtv, nepodtv = G.k1_podtverzhdenie(c, T0, [K], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert ost == [] and podtv == [] and nepodtv == []
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=14), [], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert podtv == [] and nepodtv == []
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=16), [], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert podtv == [] and len(nepodtv) == 1 and nepodtv[0].k == 'К4' and nepodtv[0].startswith('❗ не удалось vm1: Azure не подтвердил')
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=30), [], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert podtv == [] and nepodtv == []                                           # запись снята — повтора нет


def test_k1_если_исполнитель_уже_сказал_не_удалось_второго_к4_нет_но_успех_потом_придёт(tmp_path):
    c = _baza(tmp_path)
    G.k1_podtverzhdenie(c, T0, [G.Stroka(NAMER, 'К1')], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    G.k1_podtverzhdenie(c, T0 + timedelta(minutes=1), [], [G.Stroka('❗ не удалось vm1: код 500', 'К4')], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    _, _, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=20), [], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert nepodtv == []                                                           # К4 «не удалось» владелец уже получил
    G.k1_podtverzhdenie(c, T0 + timedelta(minutes=2), [G.Stroka(NAMER, 'К1')], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    _, podtv, _ = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=21), [], [], _snimok(False), AZ.VYCHISLITELNYE, False, False)
    assert len(podtv) == 1 and podtv[0].k == 'К1'


def test_k1_ресурса_уже_нет_это_подтверждение(tmp_path):
    c = _baza(tmp_path)
    G.k1_podtverzhdenie(c, T0, [G.Stroka(NAMER, 'К1')], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    _, podtv, _ = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=1), [], [], dict(azure_ok=True, resursy=[]), AZ.VYCHISLITELNYE, False, False)
    assert len(podtv) == 1


def test_k1_чтение_не_удалось_ни_подтверждения_ни_таймаута(tmp_path):
    c = _baza(tmp_path)
    G.k1_podtverzhdenie(c, T0, [G.Stroka(NAMER, 'К1')], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=40), [], [], dict(azure_ok=False), AZ.VYCHISLITELNYE, False, False)
    assert podtv == [] and nepodtv == []
    assert 'vm1' in G.sost(c, 'k1_zhdet', {})                                      # запись цела: подтвердим, когда Azure прочитается


def test_k2_остановил_всё_только_когда_очередь_пуста_и_роль_снята(tmp_path):
    c = _baza(tmp_path)
    K2 = G.Stroka('снять Contributor у remlab-controller СРАЗУ (предел); удалить VM с дисками', 'К2')
    G.k1_podtverzhdenie(c, T0, [K2], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    t1 = T0 + timedelta(minutes=1)
    assert G.k1_podtverzhdenie(c, t1, [], [], _snimok(False), AZ.VYCHISLITELNYE, True, False)[1] == []     # роль ещё не снята
    assert G.k1_podtverzhdenie(c, t1, [], [], _snimok(True), AZ.VYCHISLITELNYE, False, True)[1] == []      # машины ещё в очереди
    _, podtv, _ = G.k1_podtverzhdenie(c, t1, [], [], _snimok(False), AZ.VYCHISLITELNYE, True, True)
    assert len(podtv) == 1 and podtv[0].k == 'К2' and podtv[0].startswith('снять Contributor')


def test_роль_остаётся_в_azure_после_delete_это_не_снята_и_повтор(s):
    s.fa.roli = [rol(G1)]
    az, sub = AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)
    ucheb = s.fa.__class__.__call__
    ostayutsya = s.fa.roli[:]

    def ne_udalyaet(self, method, url, headers=None, body=None, *a, **k):
        r = ucheb(self, method, url, headers, body, *a, **k)
        if method == 'DELETE' and '/roleAssignments/' in url:
            self.roli = ostayutsya[:]                                              # Azure ответил 200, но назначение осталось
        return r
    s.fa.__class__.__call__ = ne_udalyaet
    try:
        stroki, _, sdelano = AZ.Ispolnitel(az, sub, 'RemLab', KTL).primenit(dict(azure_ok=True, resursy=[]), [], dict(prichina='x'), T0, {}, False)
    finally:
        s.fa.__class__.__call__ = ucheb
    assert not sdelano and any(x.startswith('❗ роль не снята: Azure всё ещё показывает 1') for x in stroki)
    stroki, _, sdelano = AZ.Ispolnitel(az, sub, 'RemLab', KTL).primenit(dict(azure_ok=True, resursy=[]), [], dict(prichina='x'), T0, {}, False)
    assert sdelano and s.fa.roli == [] and any(x.startswith('роль Contributor у remlab-controller снята (1)') for x in stroki)


# ── по приёмке rab2 (CHANGES REQUIRED, только тесты): E2, E4, E10 ─────────────────────────────────────────────────────────────────────────────


def test_e2_подтверждение_не_в_том_же_проходе_где_принято_решение(tmp_path):
    """Решение и «ресурс уже не работает» — в одном проходе: снимок был до действия, К1 в чат не идёт; следующим проходом — идёт."""
    c = _baza(tmp_path)
    ost, podtv, nepodtv = G.k1_podtverzhdenie(c, T0, [G.Stroka(NAMER, 'К1')], [], _snimok(False), AZ.VYCHISLITELNYE, True, True)
    assert ost == [] and podtv == [] and nepodtv == []
    assert 'vm1' in G.sost(c, 'k1_zhdet', {})                                      # запись цела, ждёт свежего снимка
    _, podtv, _ = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=1), [], [], _snimok(False), AZ.VYCHISLITELNYE, True, True)
    assert len(podtv) == 1 and podtv[0].k == 'К1'


def test_e4_к2_ждёт_30_минут_а_не_15(tmp_path):
    """Таймаут К2 — K2_PODTV_MIN (30), не K1_PODTV_MIN (15): на 16-й минуте ещё ждёт, на 30-й — К4 с «30 мин»."""
    assert G.K2_PODTV_MIN == 30 and G.K1_PODTV_MIN == 15
    c = _baza(tmp_path)
    K2 = G.Stroka('снять Contributor у remlab-controller СРАЗУ (предел); удалить VM с дисками', 'К2')
    G.k1_podtverzhdenie(c, T0, [K2], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=16), [], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert podtv == [] and nepodtv == [] and G.VSE_KLYUCH in G.sost(c, 'k1_zhdet', {})     # 16-я минута: К1-таймаут прошёл, К2-таймаут нет
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=29), [], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert podtv == [] and nepodtv == []
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=30), [], [], _snimok(True), AZ.VYCHISLITELNYE, False, False)
    assert podtv == [] and len(nepodtv) == 1 and nepodtv[0].k == 'К4' and nepodtv[0].startswith('❗ не удалось всё вычислительное') and '30 мин' in nepodtv[0]
    assert G.VSE_KLYUCH not in G.sost(c, 'k1_zhdet', {})


def test_e10_все_вычислительные_не_подтверждаются_пока_очередь_не_пуста(tmp_path):
    """«Остановить все вычислительные»: очередь gas не пуста (gas_pusto=False) — не подтверждаем, даже если в снимке такого ресурса нет; пуста — подтверждаем."""
    c = _baza(tmp_path)
    nam = G.Stroka('остановить: ' + G.VSE_VYCHISL + ' — предел суток', 'К1')
    G.k1_podtverzhdenie(c, T0, [nam], [], dict(azure_ok=True, resursy=[]), AZ.VYCHISLITELNYE, False, True)
    assert G.VSE_VYCHISL in G.sost(c, 'k1_zhdet', {})
    _, podtv, nepodtv = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=1), [], [], dict(azure_ok=True, resursy=[]), AZ.VYCHISLITELNYE, False, True)
    assert podtv == [] and nepodtv == [] and G.VSE_VYCHISL in G.sost(c, 'k1_zhdet', {})   # очередь не пуста — ждём
    _, podtv, _ = G.k1_podtverzhdenie(c, T0 + timedelta(minutes=2), [], [], dict(azure_ok=True, resursy=[]), AZ.VYCHISLITELNYE, True, False)
    assert len(podtv) == 1 and podtv[0].k == 'К1' and G.VSE_VYCHISL not in G.sost(c, 'k1_zhdet', {})
