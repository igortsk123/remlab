"""Общая подготовка тестов tests/floorplan (T-20261210-p-zhivaya-baza).

Тесты плана /try и воркера гонят код, который в конце зовёт `korobki.roli_kataloga()`: при включённом выключателе
`tools/scout/rules/try-korobki.json` он читает роли каталога живым `docker exec … remlab-devdb psql`. В CI базы нет — запрос
падал, отказ проглатывался (коробок нет), тест зелёный; на машине разработчика база есть — ответ приходил настоящий, и результат зависел
от каталога. Подмена: запрос ролей в тестах — команда, которая сразу отказывает, как в CI. Код корзины не меняем, docker не зовём.

Исключение — `test_try_korobki.py`: он сам проверяет запрос (read-only) и всегда передаёт `run=` явно."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_OWN = {'test_try_korobki'}                      # сами тесты коробок: запрос ролей проверяют они


_SROK_TESTA_S = 900.0                            # потолок одного перемера итога в ТЕСТАХ (боевой — `podtyazhka.json → zamer_perezamer_s`, 120)


@pytest.fixture(autouse=True, scope='module')
def _srok_perezamera_v_testah():
    """Срок подпроцесса перемера итога (`try_etazhi._zamer_timeout`, боевой 120 с) — только в тестовом окружении: prepush гоняет десятки pytest-шагов разом, на загруженной
    машине (load 50+) `overlay_po_poisku.py` честно считает дольше 120 с, и тесты падали `TimeoutExpired` — то один, то другой (10.12: prepush проходов 3 и 4, два разных теста
    `test_zamer_ustanovka_vhody`). Проверка та же, ответ тот же — ждём дольше. Область — модуль: общие модульные фикстуры (`zagotovka` в test_zamer_ustanovka.py ставит замер сама) идут
    ДО функциональных и тоже зовут перемер (у соседа по прогону 63 ошибки сразу). Боевой срок и файл правил не трогаем; свой срок выше 900 с не урезаем. Подмена — не через `monkeypatch`
    (см. ниже: тест вправе звать `monkeypatch.undo()`); модуль не импортируем — берём, если тест его уже загрузил."""
    TE = sys.modules.get('try_etazhi')
    was = getattr(TE, '_zamer_timeout', None)
    if was is not None:
        def testovyj_srok() -> float:
            return max(float(was()), _SROK_TESTA_S)
        testovyj_srok.__wrapped__ = was                   # боевая функция — тесту, который проверяет именно боевой срок (test_try_etazhi_zamer)
        TE._zamer_timeout = testovyj_srok
    try:
        yield
    finally:
        if was is not None:
            TE._zamer_timeout = was


@pytest.fixture(autouse=True)
def _rubilnik_podpiska(tmp_path_factory):
    """Рубильник «подписка / API», журнал трат и ключ бота в тестах — свои пустые: включённый владельцем API и боевой бот тестов не касаются."""
    d = tmp_path_factory.getbasetemp() / 'bez-rubilnika'
    was = {k: os.environ.get(k) for k in ('TRIAL_OPUS_PUT_FILE', 'TRIAL_OPUS_PUT', 'TRIAL_OPUS_ZADANIE', 'TRIAL_OPUS_AVTO', 'TRIAL_OPUS_BEZ_UCHETOK', 'TRIAL_API_DIR',
                                                   'REMLABMONEY_ENV_FILE')}
    os.environ.update(TRIAL_OPUS_PUT_FILE=str(d / 'net-fajla'), TRIAL_API_DIR=str(d / 'traty'),
                      REMLABMONEY_ENV_FILE=str(d / 'net-tokena'))   # тест не тронет боевого бота
    for k in ('TRIAL_OPUS_PUT', 'TRIAL_OPUS_ZADANIE', 'TRIAL_OPUS_AVTO', 'TRIAL_OPUS_BEZ_UCHETOK'):
        os.environ.pop(k, None)
    # «Есть ли свободная учётка» (`uchetki.net_uchetok`) в тестах не спрашивает ssh-счётчики боевых машин: по умолчанию «есть» (None). Тест перехода на API подменяет сам.
    # Не через `monkeypatch` — см. `_bez_zhivoj_bazy_korobok`: тест вправе звать `monkeypatch.undo()`.
    d_fp = str(ROOT / 'tools' / 'floorplan')
    if d_fp not in sys.path:
        sys.path.insert(0, d_fp)
    import uchetki
    net_was = uchetki.net_uchetok
    uchetki.net_uchetok = lambda *a, **k: None
    uchetki.net_uchetok.__wrapped__ = net_was                # боевая функция — тесту, который проверяет именно её (test_api_opus)
    try:
        yield
    finally:
        uchetki.net_uchetok = net_was
        for k, v in was.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@pytest.fixture(autouse=True)
def trevogi_popen(tmp_path_factory):
    """Тревоги директору («[учётки] … карантин», `uchetki.vhod_alarm`) из теста не уходят никогда (23.12: тесты карантина прислали директору две настоящие тревоги про учётку «a»).
    1) окно директора выключено (`TRIAL_TREVOGA_OKNO=0`), файл тревог — свой в tmp, не боевой `~/remlab-logs/trevogi-direktora.log`;
    2) подстраховка: запуск отправки (`Popen` в `uchetki`) в тесте не запускает ничего, а записывается в список; тест, у которого после конца список не пуст, ПАДАЕТ.
       Тест, который проверяет именно отправку (`test_uchetki.py::test_alarm_send_attempt_is_caught_by_guard`), забирает записи сам (`.clear()`).
    Не через `monkeypatch` (тест вправе звать `monkeypatch.undo()`), как остальные подмены здесь."""
    d = str(ROOT / 'tools' / 'floorplan')
    added = d not in sys.path
    if added:
        sys.path.insert(0, d)
    import types
    import subprocess
    import uchetki
    was_env = {k: os.environ.get(k) for k in ('TRIAL_TREVOGA_OKNO', 'TRIAL_TREVOGA_FILE', 'UCHETKI_LOG')}
    os.environ['TRIAL_TREVOGA_OKNO'] = '0'
    os.environ['UCHETKI_LOG'] = str(tmp_path_factory.getbasetemp() / 'bez-trevog' / 'uchetki-zhurnal.jsonl')   # журнал выбора, карантин и «вход просрочен» — не боевые (тест вправе задать свой)
    os.environ['TRIAL_TREVOGA_FILE'] = str(tmp_path_factory.getbasetemp() / 'bez-trevog' / 'trevogi-direktora.log')
    popytki: list = []

    class _Popen:
        def __init__(self, args, *a, **k):
            popytki.append(list(args))

    # второй путь тревоги — `try_etazhi.trevoga_direktoru` (потолок прогонов, воркер, правка рамкой): без `TRIAL_TREVOGA_OKNO=0` она зовёт `tools/direktor/stroka.py` и вставляет строку в окно директора.
    # Её `run=subprocess.run` — значение по умолчанию, считанное при определении функции; подменяем его, пока идёт тест (тест с явным `run=` не затронут).
    te = sys.modules.get('try_etazhi')
    te_was = te.trevoga_direktoru.__defaults__ if te is not None and hasattr(te, 'trevoga_direktoru') else None
    if te_was is not None:
        def _run_okno(cmd, *a, **k):
            popytki.append(list(cmd))
            return types.SimpleNamespace(returncode=0, stderr='', stdout='')
        te.trevoga_direktoru.__defaults__ = (te_was[0], _run_okno)
    was_sp = uchetki.subprocess
    guard = types.SimpleNamespace(**{k: v for k, v in vars(subprocess).items() if not k.startswith('__')})
    guard.Popen = _Popen
    uchetki.subprocess = guard
    try:
        yield popytki
    finally:
        uchetki.subprocess = was_sp
        if te_was is not None:
            te.trevoga_direktoru.__defaults__ = te_was
        for k, v in was_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if added and d in sys.path:
            sys.path.remove(d)
    assert not popytki, 'тест запустил отправку тревоги директору (в окно ушла бы настоящая строка): %r' % (popytki,)


@pytest.fixture(autouse=True)
def _bez_zhivoj_bazy_korobok(request):
    """Подмена — не через `monkeypatch`: тест вправе звать `monkeypatch.undo()` посреди себя (test_try_etazhi так делает для «второй половины»),
    и это откатило бы нашу подмену вместе с его — база снова живая. Своё сохраняем и возвращаем сами."""
    if request.module.__name__ in _OWN:
        yield
        return
    d = str(ROOT / 'tools' / 'floorplan')
    added = d not in sys.path
    if added:
        sys.path.insert(0, d)
    import korobki
    was = (korobki.PSQL, korobki._ROLI)
    korobki.PSQL = (sys.executable, '-c', 'import sys; sys.exit(1)')    # «база не ответила», без docker
    korobki._ROLI = {}                                                  # кэш удачного ответа не тянем из других тестов
    try:
        yield
    finally:
        korobki.PSQL, korobki._ROLI = was
        if added and d in sys.path:
            sys.path.remove(d)


@pytest.fixture(autouse=True)
def _bez_zhivoj_bazy_kataloga():
    """Тур (`trial_bundle.build` без своего `ctx`) читает каталог и очередь мешей живым `docker exec … remlab-devdb psql`: `catalog_items.fetch`
    (`trial_bundle.room_rows`) и `mesh_queue.db` (`scene_live` → `room_bindings.mesh_rep`). В CI базы нет — запрос падал, отказ глотали
    (`peek`/`offer`, `except` в `scene_fields`), тест зелёный; на DEV база есть — prepush видел 71 обращение и ⚠ «проглотила отказ» (23.12).
    Подмена — как у коробок: команда запроса сразу отказывает, без docker; ответ тот же, что в CI. Тест, который подаёт свой `fetch=`/`get=`/`db=`, подмены
    не замечает. Не через `monkeypatch`: тест вправе звать `monkeypatch.undo()` (см. `_bez_zhivoj_bazy_korobok`).
    Подмена команд, а не функций: тест, подменяющий `fetch`/`db` сам, остаётся при своём."""
    scout = str(ROOT / 'tools' / 'scout')
    saved = list(sys.path)
    if scout not in sys.path:
        sys.path.append(scout)                       # в КОНЕЦ: модули scout сами вставляют себя в начало — `sys.path` возвращаем целиком (как `korobki.sql_rolej`)
    try:
        import catalog_items as CI
        import mesh_queue as MQ
    finally:
        sys.path[:] = saved
    net_bazy = [sys.executable, '-c', 'import sys; sys.exit(1)']          # «база не ответила», без docker
    was = (CI._psql, MQ.PSQL)
    CI._psql = lambda: list(net_bazy)
    MQ.PSQL = list(net_bazy)
    try:
        yield
    finally:
        CI._psql, MQ.PSQL = was


def pytest_collection_modifyitems(config, items):
    """Шард CI (T-20261217-ci-uskorenie): FLOORPLAN_SHARD=N/M — оставить файлы своего шарда (деление по файлам: tools/ops/floorplan_shards.py); без переменной — весь набор."""
    spec = os.environ.get("FLOORPLAN_SHARD")
    if not spec:
        return
    sys.path.insert(0, str(ROOT / "tools" / "ops"))
    try:
        import floorplan_shards
    finally:
        sys.path.remove(str(ROOT / "tools" / "ops"))
    keep, drop = floorplan_shards.select(items, spec)
    if drop:
        config.hook.pytest_deselected(items=drop)
    items[:] = keep
