"""Z135 · слово владельца TG 5696 (26.12): «ты только после моего слова узнал, что 2 без задачи… ИИ-директор не сигналит?» — тревога «свободное окно простаивает»
приходила ТОЛЬКО при непустой очереди; очередь пуста — AD2 молчал. Теперь при пустой очереди — отдельный вид `razdaj_pusto` («возьми следующую из плана или погаси окно»), те же пороги (15 мин),
квитанции и гашение. «Свободно» — по журналу: поручение НАЗНАЧЕНА/ПРИНЯЛ/ХОД/СДАЛ/СТОП, ЖДУ с неистёкшим сроком и окно-приёмщик окно держат; ЖДУ с истёкшим сроком — окно свободно."""
import os
import sys
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
from test_zhurnal_epizody import T0, h, m, svobodnoe, _zadacha_u_ispolnitelya  # noqa: E402,F401  (h — фикстура)

OKNO2 = 'common/рабочий 2'


def svobodno_bez_ocheredi(h, now, mn=20):
    """Окно «рабочий 2» свободно mn минут, в журнале ни одной задачи в очереди."""
    h.snim(now - timedelta(minutes=mn), [('рабочий 2', '%6', 'zhdyot', 's2')])
    h.snim(now, [('рабочий 2', '%6', 'zhdyot', 's2', None)])


def test_ochered_pusta_svobodnoe_okno_signal(h):
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    assert len(h.eps('razdaj_pusto')) == 1 and not h.eps('razdaj')
    t = h.sent[-1]
    assert 'свободное окно common/рабочий 2 простаивает' in t and 'очередь пуста' in t and 'возьми следующую из плана' in t and 'погаси окно' in t


def test_ochered_ne_pusta_prezhnij_razdaj_a_ne_pusto(h):
    svobodnoe(h, m(30))
    h.shag(m(30))
    assert len(h.eps('razdaj')) == 1 and not h.eps('razdaj_pusto')


def test_prostoj_menshe_poroga_molchit(h):
    svobodno_bez_ocheredi(h, m(30), mn=10)
    h.shag(m(30))
    assert not h.eps('razdaj_pusto')


def test_zhdu_s_neistyokshim_srokom_okno_ne_svobodno(h):
    W = h.v_hod('Z9', T0, OKNO2)
    h.rab('zhdu', W, m(1), kogo='директора: выбор', do='2026-12-24T03:00Z')
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    assert not h.eps('razdaj_pusto')                                                   # ЖДУ до 03:00, сейчас 01:30 — не шуметь


def test_zhdu_s_istyokshim_srokom_trevoga(h):
    W = h.v_hod('Z9', T0, OKNO2)
    h.rab('zhdu', W, m(1), kogo='машины', do='2026-12-24T01:10Z')
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    assert len(h.eps('razdaj_pusto')) == 1                                              # срок вышел в 01:10, окно свободно 30 мин


def test_okno_v_hode_ne_svobodno(h):
    h.v_hod('Z9', T0, OKNO2)
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    assert not h.eps('razdaj_pusto')


def test_okno_priyomshchik_ne_svobodno(h):
    _zadacha_u_ispolnitelya(h)
    h.D('priemka', 'Z101', m(29), okno=OKNO2, sha='a' * 40)
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    assert not h.eps('razdaj_pusto')


def test_gasnet_kogda_v_ocheredi_poyavilas_zadacha(h):
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    assert h.eps('razdaj_pusto')[0]['sostoyanie'] == 'otkryt'
    h.D('novaya', 'Z8', m(31), tekst='новая')
    h.D('ochered', 'Z8', m(31))
    h.shag(m(32))
    e = h.eps('razdaj_pusto')[0]
    assert e['sostoyanie'] == 'pogashen' and e['pogashen_pochemu'].startswith('в очереди появилась задача')


def test_gasnet_kogda_okno_poluchilo_zadachu(h):
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    h.v_hod('Z9', m(31), OKNO2)
    h.shag(m(32))
    e = h.eps('razdaj_pusto')[0]
    assert e['sostoyanie'] == 'pogashen' and e['pogashen_pochemu'] == 'окно получило задачу'


# ── п. 3: «свободно K» в строке «Работников» ──────────────────────────────────────────────────────────────────────────────────────────────

def okno_v(n, sost='zhdyot', zhdyot_s=None, sessiya='s'):
    return dict(mashina='common', okno=f'рабочий {n}', sostoyanie=sost, zhdyot_s=zhdyot_s, sessiya=sessiya)


def test_stroka_rabotnikov_svobodno():
    import svodka_shablon as shb
    assert shb.stroki_rabotnikov({'pakardev': 9}, 3, 2)[0] == 'Работников: 9 (в ходе 3, свободно 2)'
    assert shb.stroki_rabotnikov({'pakardev': 9}, 3, 0)[0] == 'Работников: 9 (в ходе 3, свободно 0)'          # ноль — тоже сведение, а не «не знаем»
    assert shb.stroki_rabotnikov({'pakardev': 9}, 3)[0] == 'Работников: 9 (в ходе 3)'                           # не посчитали — как было
    assert shb.stroki_rabotnikov({'pakardev': 9})[0] == 'Работников: 9'


def test_okna_svobodno_po_zhurnalu_i_snimku(h):
    import rabochie as R
    W = h.v_hod('Z9', T0, 'common/рабочий 1')                                           # окно 1 — поручение в ходе (занято, по снимку тоже «ждёт ввода»)
    h.v_hod('Z10', T0, 'common/рабочий 3')
    h.rab('zhdu', dict(W), m(1), kogo='директора', do='2026-12-24T03:00Z')              # окно 1 — ЖДУ с неистёкшим сроком: не свободно
    ved = [okno_v(1), okno_v(2), okno_v(3), okno_v(4, zhdyot_s='2026-12-24T01:00:00+00:00'), okno_v(5, sost='zanyat'), okno_v(6, sessiya=None)]
    # свободно: только окно 2 (3 — Z10 в ходе; 4 — ждёт ответа директора; 5 — занято по снимку; 6 — нет сессии)
    assert R.okna_svobodno(ved, m(30), h.d) == 1


def test_okna_svobodno_nechitaemyj_zhurnal_none(tmp_path):
    import rabochie as R
    assert R.okna_svobodno([okno_v(1)], m(30), 123) is None                              # журнал не прочитался — «не знаем», а не «0»


def test_boevaya_provodka_svobodno_v_svodke(tmp_path, monkeypatch):
    """`kratkaya_iz_bazy` сама берёт «свободно» из окон рабочих и кладёт в строку «Работников» (убери `svobodno=…` в вызове шаблона — красный)."""
    import dostavka as dv
    import nablyudeniya as nab
    import store as s
    import svodka_iz_bazy as sv
    from test_ad2_dostavka import OKNA, aktivnaya, at
    akt, dom = aktivnaya(tmp_path, pokazano='')
    with s.tx(akt, True) as c:
        tok = dv.token(c, 'dir-A')
    nab.sobrat(akt, at('09:02'), okna=OKNA, koren=dom, token=tok)
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    monkeypatch.setattr(sv, 'stroka_vykladki', lambda now: None)
    monkeypatch.setattr(sv, 'shablon_okna', lambda c, now: dict(hod={}, zanyaty={'Z1'}, okna_zanyato=1, okna_svobodno=2))
    with s.tx(akt, True) as c:
        shab = [x.replace('\\', '') for x in sv.kratkaya_iz_bazy(c, at('09:02'), md=False, shablon=True)]
    assert any(x.startswith('Работников: ') and x.endswith('(в ходе 1, свободно 2)') for x in shab), shab


def test_odin_epizod_bez_povtora_na_kazhdom_prohode(h):
    svobodno_bez_ocheredi(h, m(30))
    h.shag(m(30))
    n = len(h.sent)
    h.snim(m(32), [('рабочий 2', '%6', 'zhdyot', 's2', None)])
    h.shag(m(32))
    assert len(h.eps('razdaj_pusto')) == 1 and len(h.sent) == n                         # то же окно, та же беда — одна строка, не по строке на проход
