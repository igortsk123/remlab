"""Z176 (директор 27.12): будильник журнала дал 8 ложных тревог за вечер — окна algor a2/a3/a5/a7 и router r12 «работают над Z163/Z165» по рабочей папке/брифу, хотя последним
явным поручением им дан другой номер. Причина: rabochie.lenta() после явного «[директор → aN] Zn …» принимала любое слово директора или чужое сообщение с папкой из реестра
(«T-…-z165») за переход окна на задачу этой папки. Здесь: явный номер главнее папки; новый бриф с номером или бриф без номера с папкой по-прежнему меняют задачу окна."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya, at  # noqa: E402,F401  (AD2_BEZ_SETI, путь к ad2)
import nablyudeniya as nab  # noqa: E402,F401  (кладёт tools/direktor в путь)
import rabochie as R  # noqa: E402
import rabochie_uzel as U  # noqa: E402

PAPKI = {'T-20261227-z165': 'Z165', 'T-20261226-pyatna': 'Z163'}


def lenta_iz_tekstov(texty, papki=PAPKI, kvit=()):
    """[(ts, текст)] → lenta() по настоящему разбору поручений (rabochie_uzel.poruchenie) — как у читателя записей."""
    poruch = [[ts] + U.poruchenie(t) for ts, t in texty if U.poruchenie(t)]
    return R.lenta(poruch, papki, kvit)


def test_yavnyj_nomer_direktora_glavnee_papki_v_slove():
    L = lenta_iz_tekstov([('2026-12-27T10:00:00Z', '[директор → a2] Z167-n20 · покраска, бриф ~/remlab-logs/T-20261226-pyatna/brif.md'),
                          ('2026-12-27T11:00:00Z', '[директор → a2] глянь итог в ~/remlab-logs/T-20261227-z165/otchet.md и дальше')])
    assert R.zadacha_v(L, '2026-12-27T11:30:00Z') == ('Z167', 'prezhnee')                          # было: Z165 по папке (ложная тревога «работает над Z165»)


def test_yavnyj_nomer_glavnee_papki_v_chuzhom_soobshchenii_bez_shapki():
    L = lenta_iz_tekstov([('2026-12-27T10:00:00Z', '[директор → a3] Z167-n21 · AVIF'),
                          ('2026-12-27T12:00:00Z', 'a1 → a3: смотри ~/remlab-logs/T-20261227-z165/hod.txt')])      # вид 'papka': шапки нет, есть только папка
    assert R.zadacha_v(L, '2026-12-27T12:30:00Z') == ('Z167', 'prezhnee')


def test_novyj_yavnyj_nomer_menyaet_zadachu_okna():
    L = lenta_iz_tekstov([('t1', '[директор → a3] Z163 · покраска'), ('t2', 'смотри T-20261227-z165/b.md'), ('t3', '[директор → a3] Z167 · теперь это')])
    assert [x[1:] for x in L] == [('Z163', 'nomer'), ('Z163', 'prezhnee'), ('Z167', 'nomer')]


def test_pervaya_papka_bez_yavnogo_nomera_zadaet_zadachu():
    L = lenta_iz_tekstov([('t1', 'начни с ~/remlab-logs/T-20261227-z165/brif.md')])
    assert [x[1:] for x in L] == [('Z165', 'papka')]                                                  # явного номера не было — папка по-прежнему определяет задачу


def test_brif_bez_nomera_s_papkoj_novaya_zadacha_po_papke_i_snimaet_yavnost():
    L = lenta_iz_tekstov([('t1', '[директор → a3] Z167 · задача'),
                          ('t2', '[рабочий 3] бриф: ~/remlab-logs/T-20261227-z165/brif.md'),               # новый бриф без номера, но с папкой — это Z165
                          ('t3', 'ещё ~/remlab-logs/T-20261226-pyatna/x.md')])                             # явного номера нет — папка опять меняет задачу, как раньше
    assert [x[1:] for x in L] == [('Z167', 'nomer'), ('Z165', 'papka'), ('Z163', 'papka')]


def test_kvitanciya_tozhe_yavnyj_nomer_i_novyj_brif_ee_perebivaet():
    L = lenta_iz_tekstov([('t1', 'начни с T-20261227-z165/b.md'), ('t3', 'ещё T-20261226-pyatna/x.md'), ('t5', '[директор → a3] Z170 · новое')], kvit=[('t2', 'Z167')])
    assert [x[1:] for x in L] == [('Z165', 'papka'), ('Z167', 'kvitanciya'), ('Z167', 'kvitanciya'), ('Z170', 'nomer')]
