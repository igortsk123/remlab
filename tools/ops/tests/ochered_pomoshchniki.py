"""Z4114: общие помощники тестов очереди (tools/direktor/ochered_rabochih.py). Не тест — pytest его не собирает (имя без test_).

Зачем. С Z3560 `vzyat_z` не выдаёт карточку приёмки «<Z>-priemka[N]», если у этой версии сдачи уже есть проверка старым путём (s5) — отказ
с кодом `staryj_put`. В живой очереди такие пары «проверка s5 + карточка s3» остались с прежних дней, и тест, которому нужна такая пара,
должен выдать карточку напрямую. Раньше этот приём был скопирован в два теста; следующий тест с карточками падал бы в сборной. Теперь он один.

Подключение из теста (tools/ops/tests рядом, из других папок — через sys.path):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'ops', 'tests'))      # из tools/direktor/ad2/tests
    import ochered_pomoshchniki as OP
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402


def vzyat_kartu(c, okno, zk, teper):
    """Выдать окну карточку приёмки `zk`. Сперва как в жизни — `Q.vzyat_z` (возвращает строку выдачи).
    Отказ ТОЛЬКО потому, что у версии уже есть проверка старым путём (s5), — пишем выдачу напрямую (`Q._vzyat_stroku`), как было до Z3560.
    Любая иная причина отказа — настоящая ошибка теста: падаем, а не прячем её."""
    r = Q.vzyat_z(c, okno, zk, teper=teper)
    if r:
        return r
    assert Q.proverka_starym_putem_dlya_karty(c, zk), f'{zk}: vzyat_z отказал не из-за проверки старым путём (s5) — ошибка теста, а не приём'
    z = Q._zadacha(c, zk)
    assert Q._vzyat_stroku(c, okno, z['id'], teper) == 1, f'{zk}: прямая выдача карточки не записалась'
    return z
