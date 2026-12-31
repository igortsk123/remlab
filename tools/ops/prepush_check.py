"""ПРОВЕРКА ПЕРЕД ПУШЕМ — быстрые самопроверки CI, которые касаются изменённых файлов (T-20261107-41).

07.11 два коммита (потолок досъёмки 50 → 200 ₽ в rules/demo-realistic.json и шаг photo_speed в refresh_daily.sh) сломали
`node tools/ops/demo-realistic.mjs --selftest` — его никто не запускал: правили не сам тест, а файлы, которые он читает.
Гейт был красным ~3 ч и ~37 пушей. Этот скрипт запускает такие проверки до пуша.

    bash tools/ops/prepush-check.sh                    # файлы — git diff origin/main...HEAD
    bash tools/ops/prepush-check.sh --files a b c      # подставной список файлов
    bash tools/ops/prepush-check.sh --dry              # только показать, что запустил бы
    bash tools/ops/prepush-check.sh --budget 120       # потолок времени, с (по умолчанию 120)
    bash tools/ops/prepush-check.sh --jobs 4           # потоков (по умолчанию 4)
    bash tools/ops/prepush-check.sh --no-memory        # не пропускать «зелёное с прошлого раза» (то же PREPUSH_NO_MEMORY=1)
    git pre-push хук: `tools/ops/prepush-check.sh` читает stdin протокола (local_ref local_sha remote_ref remote_sha)
    python3 tools/ops/prepush_check.py --selftest

КАРТА «ПУТЬ → КОМАНДА» — ИЗ ci.yml, не руками: каждая `run:` всех job разбирается на команды (`a && b`; цикл
`for m in …; do python tools/scout/$m.py …` — по команде на элемент). Команда касается изменённого файла F, если
  (а) F — файл, который она запускает (путь в командной строке), или
  (б) исходник этого файла упоминает F: путь от корня, путь от своей папки (`../scout/x.sh`), имя файла (если оно в репо
      одно), а для .py — `import F` / `from F import`.
`python -m pytest <файлы/каталоги> <опции>` (T-20261127-175, карта prepush): цели раскрываются в тестовые файлы (`test_*.py`, `*_test.py`), берётся КАЖДЫЙ тест, который
изменён или упоминает изменённый файл (те же признаки (б)), — в ЛЮБОМ job; запускается суженная `python -m pytest <только эти файлы> <опции шага>`. Нет pytest в python проверки —
СТОП: «FAIL НЕ ЗАПУЩЕНА … нет pytest», счётчик в итоге, код 1 (проверка, которая не запустилась, не молчит и не равна «0 находок»; поставь pytest в venv). pytest без целей (весь репо) — CI.
Новый или изменённый .json правил (пути — `rules_files` сторожа выключателей) — всегда `rule_switch_guard.py --check` (T-20261208-02).
Изменённый .json — ещё и правка модулей (.py, .mjs), чей КОД его читает (T-20261208-35): берутся проверки, что запускают или импортируют такой модуль-читатель, хотя сами
файл не называют. Комментарии и docstring связью не считаются; глубина — один шаг от читателя (вся цепочка импортов — сотни скриптов), дальше — CI.
Сторож окружения конвейера (22.12): тест, чей код зовёт `env_gaps(` (test_paint_run_all_card.py, test_rules_label.py), берётся при правке ЛЮБОГО .py, который он обходит;
список — `rules_label.conveyor_files` из проверяемой копии (рецепт + env_extra + импорты), своего списка здесь нет. Список не прочитан — берётся при правке любого .py в tools/.
Образ запасного рендера (27.12, красный main c37065975): правка tools/scout/*.py, infra/*/Dockerfile* или services/planner-solver/planner/ — test_draft_image_rules.py (СОП↔COPY, импорты образа).
Конвейер 75 (22.12): правка любого файла в tools/scout/konveyer/ (кроме доков) — ВСЕ тесты tools/scout/konveyer/tests/ из pytest-шага CI.
Не локально (медленно или нужна установка): pnpm, docker, playwright, pip — их проверяет CI. Исключения: правка в `tools/scout/flat215-demo/` — ВСЕ
vitest из tests/unit, читающие изменённый файл (вместо `pnpm test`), обязательной проверкой (13.12); правка любого .ts/.tsx/.mts, tsconfig*.json или package.json —
один `node_modules/typescript/bin/tsc --noEmit` (вместо `pnpm typecheck`) на весь пуш, обязательной проверкой (18.12).
ОКРУЖЕНИЕ КАК В CI: диски /mnt проверкам не видны (bwrap, /mnt пуст и только для чтения; `crontab -l` там — «крона нет»); в копии без node_modules — «НЕ ЗАПУЩЕНА: нет node_modules — ln -s …»
вместо FAIL кода. Обязательным проверкам — свой потолок, не меньше 900 с.
ВСЕГДА и первыми — команды `ALWAYS` (реестр конвейера `tools/ops/conveyor_check.py` и линт особых случаев `conveyor_ids.py`,
T-20261112-121; страж заморозки `tools/floorplan/etazhi/test_no_frozen_sheets_in_repo.py`, T-try-etazhi-0 28.11 — в CI GitHub он без списков
«ПРОПУЩЕНО», настоящая проверка только здесь — поэтому здесь ему ставится FROZEN_LISTS_REQUIRED=1 (`STEP_ENV`): нет списков → КРАСНЫЙ, не зелёный,
Fable 28.11): при любой правке, в порядке `ALWAYS`;
не успела в потолок — стоп, как упавшая.
Окружение — как у job: его `env:`, CI=true, GITHUB_ACTIONS=true, RUNNER_TEMP; `python` — venv scout, если есть.
Код выхода проверки 75 (`NE_ZAPUSHCHEN`: нужного инструмента нет, напр. pyright в pyright_changed.py) — «НЕ ЗАПУЩЕНА», считается «не успел» (проверит CI), не зелёный (Z122).
БЕЗ ЖИВОЙ БАЗЫ (урок 757, T-20261119-111): в CI нет контейнера `remlab-devdb`, а на DEV он есть — тест, который молча ходил
в базу (`tools/scout/*.py: PSQL = ['docker','exec','-i','remlab-devdb','psql',…]`), был зелёным здесь и красным там (CI `scout-orient`
37 мин, 19.11). Поэтому команды идут с `docker` из подмены в начале PATH: `docker exec …` → «No such container: remlab-devdb», код 1,
как в CI; обращения пишутся в журнал, и проверка, которая ПРОГЛОТИЛА такую ошибку (код 0), печатает ⚠ — это находка, а не стоп.
Отключить для разбора: `--with-db` или PREPUSH_WITH_DB=1 (в хуке перед пушем не использовать).
ПАРАЛЛЕЛЬ, ПОРЯДОК, ПАМЯТЬ (T-20261130-r1-ci-bystree, аудит 122 § 3: «не успел» было 25 из 36 — проверки шли по одной в 120 с):
  • проверки идут в 4 потока под общим потолком; ALWAYS — первыми, не успевшая ALWAYS — по-прежнему FAIL;
  • порядок — от быстрых: длительности прошлых зелёных прогонов лежат в файле состояния (~/.cache/remlab-prepush/state.json, env PREPUSH_STATE), неизвестные — как 20 с;
  • память «зелёное»: проверка пропускается («ok  память»), если с её последнего зелёного прогона не изменились команда, env job, python, origin/main и
    содержимое её файлов и изменённых файлов, из-за которых она выбрана (отпечаток sha256). Упавшие и не успевшие не запоминаются; ALWAYS не пропускаются никогда.
Код выхода: 1 — какая-то проверка упала (пуш остановить); 0 — все прошли или не успели в потолок (это не стоп, их проверит CI)."""
import ast
import concurrent.futures
import functools
import hashlib
import io
import json
import math
import os
import re
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DEFAULT = os.path.abspath(os.path.join(HERE, '..', '..'))
SLOW = re.compile(r'^(pnpm|npx|docker|pip|pip3|apt|apt-get|sudo)\b|playwright')
RUNNERS = ('python', 'python3', 'node', 'bash', 'sh', 'diff')
NE_ZAPUSHCHEN = 75     # код выхода проверки «нужного инструмента нет, проверка НЕ запускалась» (pyright_changed.py): считается «не успел» (проверит CI), а не «ok» и не стоп; у обязательных — FAIL
# `python -m pytest <цели> <опции>` (T-20261127-175 / карта prepush): раньше такие шаги считались «медленными» и не выбирались вовсе — тест, упоминающий
# изменённый файл (эталонный хеш файла правил спальни в services/planner-solver/tests), prepush не запускал, и CI main краснел (27.11, переименование
# _meta → _about в tools/scout/rules/bedroom-composition.json). Теперь цели раскрываются в тестовые файлы, и берётся КАЖДЫЙ тест, который изменён или упоминает
# изменённый файл, — в любом job; запускается суженная команда `python -m pytest <только эти файлы> <опции шага>`.
PYTEST_VALOPTS = ('-p', '-k', '-m', '-c', '-o', '-W', '--ignore', '--ignore-glob', '--deselect', '--maxfail', '--rootdir', '--basetemp', '--tb',
                  '--junitxml', '--durations', '--confcutdir', '--import-mode',
                  '-n', '--numprocesses', '--dist')
TEST_FILE = re.compile(r'(^|/)(test_[^/]*|[^/]*_test)\.py$')
CTX_FILES = ('conftest.py', '__init__.py')      # правка этих файлов затрагивает все тесты каталога и подкаталогов (T-175/hvosty, б)
ZERO = '0' * 40
# проверки при ЛЮБОЙ правке, первыми; не успела — стоп, а не «проверит CI» (реестр конвейера, T-20261112-121:
# ручную правку собранного файла или новый писатель в обход генератора ловим до пуша, какой бы файл ни поменялся)
# + линт особых случаев (ID товара/тура в коде, шаг 6): пока предупреждение — печатает WARN, пуш не держит; кривой реестр — стоп
# + страж заморозки (T-try-etazhi-0, 28.11): имена листов экзамена/запаса в тестах и фикстурах; списки вне репо — в CI GitHub пропуск, поэтому всегда здесь
ALWAYS = ('python tools/ops/conveyor_check.py', 'python tools/ops/conveyor_ids.py', 'python tools/floorplan/etazhi/test_no_frozen_sheets_in_repo.py')
# окружение отдельных команд только в prepush (в ci.yml его нет): страж заморозки — списки обязательны; без них на рабочей машине пропуск = КРАСНЫЙ
# (Fable 28.11: сдвинули папку или другая машина — иначе prepush зелёный без проверки)
STEP_ENV = {'python tools/floorplan/etazhi/test_no_frozen_sheets_in_repo.py': {'FROZEN_LISTS_REQUIRED': '1'}}
# набор воспроизведения сбоев /try (T-20261206-17): гоняется при правке любого файла под SBOI_TRIGGER, даже если ни один тест его не упоминает
SBOI_TEST = 'tests/floorplan/test_sboi_try.py'
SBOI_TRIGGER = 'tools/floorplan/'
# долгие тесты (T-20261212-testy15, директор 13.12): в обычном наборе пропущены; правка кода конвейера планов включает их (и ночью — tools/ops/dolgie-testy.sh)
DOLGIJ_TEST = 'tests/floorplan/test_pipeline.py'
DOLGIJ_KOD = re.compile(r'^(tools/floorplan/[^/]+\.(py|json)|tools/floorplan/rules/|services/planner-solver/planner/(clearances|geometry|models)\.py'
                        r'|tests/floorplan/test_pipeline\.py$|tests/fixtures/trial-result\.schema\.json$)')
# сторож выключателей (T-20261208-02): новый или изменённый .json правил — всегда запускаем его, хотя файл никто не «упоминает» (08.12 дважды: зелёный prepush у рабочего,
# красный сторож только при вливании). Какие файлы считать правилами, решает сам сторож (`rules_files`) — своего списка путей здесь нет
SWITCH_GUARD = 'tools/ops/rule_switch_guard.py'
# постоянный слой правил (бюджет 20 КБ): ни один тест эти файлы не «упоминает», а CI на них краснеет (e28409b7, 14.12: prepush зелёный, CI — RULES-BUDGET)
SLOJ_PRAVIL = re.compile(r'^(CLAUDE\.md|\.memory_bank/INDEX\.md|\.claude/rules/[^/]+\.md)$')
SLOJ_PROVERKI = (('tools/memory-project-audit.mjs', 'node tools/memory-project-audit.mjs .'),      # = pnpm -s memory:project-audit
                 ('tools/rules-lint.mjs', 'node tools/rules-lint.mjs --check .'))
SELF = 'tools/ops/prepush_check.py'
# стражи, читающие код целиком (T-20261218-z85-vykladka, красные CI 17–18.12): test_sroki обходит весь код /try в поисках TRIAL_* — ни одна правка не «называет» его файл,
# а CI на новой переменной краснел (17.12 17:42). ~5 с каждый. Идут при любой правке, кроме одних доков; берутся из pytest-шага CI с его опциями
ALWAYS_PYTEST = ('tools/ops/tests/test_sroki.py', 'tools/ops/tests/test_heavy_slot_oom_peaks.py')
# стражи, сканирующие ВЕСЬ репозиторий (красный CI main 22.12: новый файл с адресом прода `rem-lab-matrix-check.py` уронил test_ssh_keys и test_hardening_conf_check — выбор «тест
# назвал изменённый файл» их не видит, они ищут по содержимому). Идут обязательными при ЛЮБОЙ правке в tools/ops/, caddy/, infra/server/. Список ведётся по признаку REPO_SCAN_SIGN:
# новый тест с таким признаком, которого здесь нет, роняет `--selftest` (он в CI)
REPO_SCAN_TESTS = ('tools/ops/tests/test_ssh_keys.py', 'tools/ops/tests/test_hardening_conf_check.py', 'tools/ops/tests/test_git_config_untouched.py',
                   'tools/ops/tests/test_import_bez_effektov.py', 'tools/ops/tests/test_snimok_pravila_kopii.py', 'tools/ops/tests/test_ci_pokrytie_testov.py',
                   'tools/ops/tests/test_net_vneshnih_iz_testa.py', 'tools/ops/tests/test_ci_minuty.py', 'tools/ops/tests/test_derzhat_kodom.py')
REPO_SCAN_TRIGGER = ('tools/ops/', 'caddy/', 'infra/server/')
REPO_SCAN_SIGN = re.compile(r"""_prod_files\(\)|['"]ls-files['"]|os\.walk\(os\.path\.join\(ROOT|\b(?:SCOUT|ROOT|REPO)\.rglob\(|ROOT / ["']tools["'] / ["']ops["'] / ["']hardening_conf_check\.py["']\)\],\s*capture""")
# страж «каждый тест — в каком-то job ci.yml» (41dbc5f41, r3) краснеет не от tools/ops, а от правки ci.yml / vitest.config.ts и от нового или удалённого теста вне tools/ops/tests —
# ни одного из них он не называет (23.12: правка ci.yml его не тянула, новый тест в tests/floorplan — тоже). Какие файлы считать тестами, решает сам страж
# (`fajly_testov` из проверяемой копии) — своего списка шаблонов здесь нет
POKRYTIE_TEST = 'tools/ops/tests/test_ci_pokrytie_testov.py'
POKRYTIE_VHOD = ('.github/workflows/ci.yml', 'vitest.config.ts')
# страж кода директора (красный CI main e0d58e0aa, 23.12): test_ad2_g_otkat обходит ВЕСЬ код tools/direktor/ad2/ в поисках команд, меняющих службы («systemctl --user enable» в строке
# тревоги budilnik.py). Правка в tools/direktor/ не называет его файл — prepush его не брал, CI краснел. Идёт при ЛЮБОЙ правке под tools/direktor/ (в том числе новой, в bin/ и тестах AD2)
AD2_STRAZHI = ('tools/ops/tests/test_ad2_g_otkat.py',)
AD2_TRIGGER = ('tools/direktor/',)
TOLKO_DOKI = re.compile(r'(\.md$|^\.memory_bank/)')
# сторож окружения конвейера (красный CI main 22.12 11:30, починка fd29cd5ef: os.environ RT_DARK_RULES в tools/assets/runtime_mesh.py без записи в rules-label.json —
# test_paint_run_all_card упал, а prepush его не выбрал: тест обходит скрипты цепочкой «рецепт покраски → импорты» и ни один не называет). Тест, чей КОД зовёт env_gaps(,
# идёт при правке любого скрипта из обхода; обход считает `conveyor_files` модуля ENV_SCAN_LIB проверяемой копии — тот же, что у теста (один источник, своего списка нет)
ENV_SCAN_SIGN = re.compile(r'(?<!def )\benv_gaps\(')
ENV_SCAN_LIB = 'tools/scout/rules_label.py'
ENV_SCAN_CFG = 'tools/scout/rules/rules-label.json'
# временное селфтестов (красный CI main f74df970b, Z102 р1: в selftest tools/scout/feed_guard.py появился tempfile без remlab_tmp.use, а prepush test_tmp_hygiene.py не взял —
# файл он не называет: тест обходит все модули tools/scout сам). Правка любого .py под tools/, где в коде есть tempfile или selftest, берёт этот тест (он скрипт в шаге CI, не pytest)
TMP_HYGIENE_TEST = 'tools/scout/tests/test_tmp_hygiene.py'
TMP_SIGN = re.compile(r'\btempfile\b|\b_?selftest\b')
# образ запасного рендера (красный CI main c37065975, 27.12, Z167-n21: tools/scout/mesh_render.py стал импортировать glb_teksturi.py, а в COPY/белый список infra/draft образа его
# не внесли; test_draft_image_rules.py обходит импорты модулей образа сам и файл-новичок не называет — prepush его не брал, prepush cpu1 прошёл, main покраснел).
# Идёт при правке любого модуля tools/scout/*.py, любого infra/<папка>/Dockerfile* (в том числе .dockerignore) и пакета планировщика services/planner-solver/planner/ (скрипт в шаге CI, не pytest; ~3 с)
DRAFT_IMAGE_TEST = 'tools/scout/tests/test_draft_image_rules.py'
DRAFT_IMAGE_SIGN = re.compile(r'^(tools/scout/[^/]+\.py|infra/[^/]+/Dockerfile[^/]*|services/planner-solver/planner/.+\.py)$')
# конвейер 75 (красный CI main 22.12, 7bfcbace6: новый konveyer/forma_razmery.py в шаге forma — упали test_otpechatok «zavisit.json неполон» и test_shag_kak_v_boyu,
# а prepush взял 8 тестов из 110: эти двое изменённых файлов не называют — один обходит импорты всех шагов, другой запускает шаг целиком). Правка любого файла
# под KONVEYER_PAPKA (кроме доков) берёт ВСЕ тесты KONVEYER_TESTY из pytest-шага CI, где они есть, с его опциями
KONVEYER_PAPKA = 'tools/scout/konveyer/'
KONVEYER_TESTY = 'tools/scout/konveyer/tests/'
# промпты /try — данные (T-20261208-12, владелец TG 4538 «зачем общие тесты, если ты просто файлы подменяешь»): если изменены ТОЛЬКО они, вместо всего floorplan
# идут ALWAYS и быстрый тест промптов. Любой другой файл рядом — обычный отбор. Это строка карты «путь → проверки», крюк не обходится
PROMPTY_FAJLY = re.compile(r'^tools/floorplan/prompty/(AKTIVNYE\.json|(opus|gemini)/[^/]+\.md)$')
PROMPTY_TEST = 'tests/floorplan/test_prompty.py'
# vitest (`pnpm test`) целиком локально не гоняем, но тесты, читающие файлы страницы демо, берём ВСЕ при любой правке в её папке: они вырезают из index.html
# настоящие функции (13.12, мерж 7af0755d4: крюк 19/0, CI красный на tests/unit/stranica-3d-sotni.test.ts)
VITEST_PAPKA = 'tools/scout/flat215-demo/'
# Папка показа /try: слой тура pokaz-sloy.json собирается из её файлов, тест сверки читает папку через inject-pokaz, а не по имени файла —
# 16.12 правка pokaz-obolochka.js без пересборки слоя прошла крюк и уронила CI gate (trial-tour-novyj). Правка здесь → все vitest, упоминающие папку.
VITEST_PAPKA_POKAZ = 'tools/etazhi-stranica/'
VITEST_BIN = 'node_modules/vitest/vitest.mjs'
# проверка типов TS (T-20261217-ci-uskorenie, директор 18.12): CI gate шагом `pnpm typecheck` (= `tsc --noEmit`) краснел на a34148049 (e2e/podpis-ploshchadi-klik.spec.ts:66,
# `type: string` вместо объединения строк), а prepush типы не запускал вовсе — на *.ts правило не было. Правка любого .ts/.tsx/.mts, tsconfig*.json или package.json →
# ОДИН запуск tsc на весь пуш (не по файлу), обязательной проверкой: из памяти не берётся, потолок не меньше 900 с. Шаг берётся из ci.yml (нет `pnpm typecheck` в CI — нет и здесь)
TSC_BIN = 'node_modules/typescript/bin/tsc'
TS_SHAG = 'pnpm typecheck'
TS_FAJLY = re.compile(r'(\.(ts|tsx|mts)|(^|/)tsconfig[^/]*\.json|(^|/)package\.json)$')
VITEST_POTOKOV = '4'     # без HEAVY_SLOT_CORES vitest берёт nproc − 1 процессов
# vitest по изменённому коду (T-20261218-z85-vykladka, красный gate 17.12 17:42: tests/unit/trial-dorabotka-db.test.ts): тест берётся, если он сам изменён, называет изменённый
# файл (mentions) или тянет его по цепочке импортов («@/…» и относительные пути; vi.mock и import() — те же строки-пути). Тесты на живую базу без TEST_DATABASE_URL сами пропускаются
VITEST_TESTY = re.compile(r'^tests/unit/.+\.test\.ts$')
TS_KOD = re.compile(r'\.(ts|tsx|mts|js|mjs|json)$')
TS_IMPORT = re.compile(r'''["'](@/[^"'\s]+|\.{1,2}/[^"'\s]+)["']''')
TS_RASSHIR = ('', '.ts', '.tsx', '.mts', '.js', '.mjs', '.json', '/index.ts', '/index.tsx', '/index.js')
# e2e по желанию (`--e2e`, T-20261218-z85-vykladka, решение директора 18.12 ❓24: обязательным не делаем — сборка + база + очередь heavy-slot на десятки минут):
# затронутые спеки Playwright на CI-подобной базе (docker pgvector pg17, свободные порты, CI=1: workers 1, retries 1). flat3d (~260 с) — только при правке своих файлов
E2E_SPECY = re.compile(r'^e2e/(?:[^/]+/)*[^/]+\.spec\.ts$')
E2E_KOD = re.compile(r'\.(ts|tsx|mts|js|mjs|json|html|css)$')
E2E_TYAZHELYE = ('e2e/flat3d.spec.ts',)
E2E_PG = 'mirror.gcr.io/pgvector/pgvector:pg17'
E2E_TIMEOUT = 1800
# обязательные проверки (ALWAYS и vitest страницы) не бросаем по общему потолку: под нагрузкой 120 с им мало, а ручной прогон их проходил (13.12, load ~30).
# Из памяти их не берём: они читают весь репозиторий и файлы вне него, отпечаток по путям этого не видит
ALWAYS_BUDGET = 900.0
# нет node_modules (свежий git worktree) — это не поломка кода: пакет не найден, а не свой файл
NET_MODULEJ = re.compile(r"Cannot find package '[^']+'|Cannot find module '(?![./])[^']+'|Cannot find module '[^']*/node_modules/")
# как в CI: проверки не видят дисков /mnt (13.12: test_storozha_318 здесь зелёный, в CI PermissionError '/mnt/hdd' — диска там нет и создать нечем)
MNT = '/mnt'


def _strip_installs(cmd: str) -> str:
    return re.sub(r'(^|&&)\s*pip3? install [^&\n]*(?=&&|$)', r'\1', cmd, flags=re.M).strip().lstrip('&').strip()


def _paths(cmd: str, root: str) -> list:
    out = []
    try:
        toks = shlex.split(cmd, comments=True)
    except ValueError:
        toks = cmd.split()
    for t in toks:
        t = t.strip('"\'')
        if '/' in t and not t.startswith('-') and os.path.isfile(os.path.join(root, t)) and t not in out:
            out.append(t)
    return out


def units_of(run: str, root: str) -> list:
    """Команды одной `run:`: цикл — по элементу, `a && b` — по части; многострочный скрипт без цикла — целиком."""
    m = re.search(r'for (\w+) in ([^;\n]+);\s*do(.*?)done', run, re.S)
    if m:
        var, items, body = m.group(1), m.group(2).split(), m.group(3)
        t = re.search(r'\b(python3?|node|bash)\s+(\S*\$' + var + r'\b\S*)([^;|&\n]*)', body)
        if t:
            return [(t.group(1) + ' ' + t.group(2) + t.group(3)).replace('$' + var, it).strip() for it in items]
    run = _strip_installs(run)
    if not run:
        return []
    if '\n' in run.strip():
        return [run.strip()]
    return [p.strip() for p in run.split('&&') if p.strip()]


def _first_word(cmd: str) -> str:
    """Первая команда шага без ведущих `set -e` / `set +e;` — иначе скрипт `set +e; python tests/test_mesh_photo.py …` (job
    scout-orient, аннотация ошибки) считался «не локальным» и prepush его не гонял (T-20261119-111, урок 757)."""
    c = re.sub(r'^\s*(set\s+[-+]\w+(\s+[-+]\w+)*\s*(;|\n)\s*)+', '', cmd)
    return c.split()[0] if c.split() else ''


def pytest_parse(cmd: str, root: str, files: list):
    """`python -m pytest a.py dir/ -q -p no:cacheprovider` → {'tests': [тестовые файлы от корня], 'opts': ['-q', '-p', 'no:cacheprovider'], 'nodeid': bool}.
    Каталог — все `test_*.py` / `*_test.py` под ним (из git ls-files); цель вида `файл::тест` — файл, и шаг не сужается (nodeid). None — не pytest-шаг или целей нет
    (`python -m pytest -q` на весь репо — оставляем «медленным»: CI)."""
    try:
        toks = shlex.split(cmd, comments=True)
    except ValueError:
        return None
    try:
        i = next(k for k in range(len(toks) - 1) if toks[k] == '-m' and toks[k + 1] == 'pytest') + 2
    except StopIteration:
        return None
    tests, opts, nodeid, k = [], [], False, i
    while k < len(toks):
        t = toks[k]
        if t.startswith('-'):
            opts.append(t)
            if t in PYTEST_VALOPTS and k + 1 < len(toks):
                opts.append(toks[k + 1])
                k += 1
        else:
            path = t.split('::')[0].rstrip('/')
            nodeid = nodeid or '::' in t
            if os.path.isfile(os.path.join(root, path)):
                tests.append(path)
            elif os.path.isdir(os.path.join(root, path)):
                tests += [x for x in files if x.startswith(path + '/') and TEST_FILE.search(x)]
        k += 1
    tests = sorted(set(tests))
    return {'tests': tests, 'opts': opts, 'nodeid': nodeid} if tests else None


BAZA_ENV = 'PSQL_CMD'      # шаг CI с этой переменной ходит в живую Postgres (service-контейнер job); в prepush базы нет (docker подменён, как в CI)
GOLY_SH = re.compile(r'bash\s+(\S+\.sh)')


def nuzhna_baza(cmd: str, job_env: dict, step_env: dict) -> bool:
    """Шаг CI работает с живой базой? PSQL_CMD в env шага или в самой команде; в env job — только у «голого» `bash скрипт.sh` (остальные шаги job базу не просят)."""
    if BAZA_ENV in step_env or BAZA_ENV in cmd:
        return True
    return BAZA_ENV in job_env and bool(GOLY_SH.fullmatch(cmd.strip()))


def ci_units(ci_path: str, root: str) -> list:
    """Шаги ci.yml → проверки. Шаг, которому нужна живая база (`nuzhna_baza`), здесь НЕ запускается как есть (без PSQL_CMD он падал: 24.12, правка deploy-remote.sh
    → `bash tools/apply-db-init.sh` — «PSQL_CMD не задан»; CI-env шага не читался вовсе): скрипт `bash x.sh` → `bash -n x.sh` (синтаксис; метка `baza`, в выводе
    видно, что это не прогон на базе), прочее — «медленная» проверка CI. Саму схему на живой базе проверяют CI и `prepush --e2e` (накатывает db/init во временную базу)."""
    import yaml
    with open(ci_path, encoding='utf-8') as f:
        d = yaml.safe_load(f)
    files = None
    out, seen = [], set()
    for job, J in (d.get('jobs') or {}).items():
        env = {k: str(v) for k, v in ((J or {}).get('env') or {}).items()}
        for st in (J or {}).get('steps') or []:
            run = st.get('run')
            if not run:
                continue
            step_env = {k: str(v) for k, v in (st.get('env') or {}).items()}
            tolerant = st.get('continue-on-error') is True      # CI не краснит по коду этого шага (obraz-predka.sh: «1» = «собираем», по замыслу) — prepush его не гейтит
            for cmd in units_of(run, root):
                if cmd in seen:
                    continue
                seen.add(cmd)
                baza = nuzhna_baza(cmd, env, step_env)
                m = GOLY_SH.fullmatch(cmd.strip()) if baza else None
                if m and os.path.isfile(os.path.join(root, m.group(1))):
                    cmd = 'bash -n ' + m.group(1)
                first = _first_word(cmd)
                slow = bool(SLOW.search(cmd)) or first not in RUNNERS or (baza and not m) or tolerant
                unit = {'job': job, 'cmd': cmd, 'env': env, 'paths': _paths(cmd, root), 'slow': slow}
                if baza:
                    unit['baza'] = True
                if POTOKI in cmd:
                    unit['potoki'] = True
                if not slow and re.search(r'-m\s+pytest\b', cmd):
                    files = _repo_files(root) if files is None else files
                    pt = pytest_parse(cmd, root, files)
                    if pt:
                        unit['pytest'] = pt
                        unit['paths'] = pt['tests']
                    else:
                        unit['slow'] = True      # pytest без целей — весь репо: проверит CI
                out.append(unit)
    return out


def _repo_files(root: str) -> list:
    try:
        r = subprocess.run(['git', '-C', root, 'ls-files'], capture_output=True, text=True, timeout=30)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.split()
    except (OSError, subprocess.SubprocessError):
        pass
    out = []
    for dp, dn, fn in os.walk(root):
        dn[:] = [x for x in dn if x not in ('.git', 'node_modules', '.next')]
        out += [os.path.relpath(os.path.join(dp, f), root) for f in fn]
    return out


# Z172: `mentions` зовётся сотнями тысяч раз (изменённый файл × файл репозитория), а шаблоны зависят только от ИМЕНИ файла — без кэша `re` держит 512 штук и пересобирает
# остальные заново (профиль --dry на ветке в 285 файлов: 674 тыс. сборок, 276 из 312 с — тут; selftest «пайп висит > 180 с»). Один раз на имя — результат тот же.
@functools.lru_cache(maxsize=None)
def _rx_parent_base(parent: str, base: str):
    return re.compile(r'[\'"]' + re.escape(parent) + r'[\'"]\s*,\s*[\'"]' + re.escape(base) + r'[\'"]')


@functools.lru_cache(maxsize=None)
def _rx_unique_base(base: str):
    return re.compile(r'(?<![\w.-])' + re.escape(base) + r'(?![\w-])')


@functools.lru_cache(maxsize=None)
def _rx_py_import(stem: str):
    return re.compile(r'^\s*(from\s+(\S+\.)?' + stem + r'\s+import\b|import\s+([\w., ]+,\s*)?' + stem + r'\b)', re.M)


def mentions(src_path: str, src: str, f: str, unique_base: bool) -> bool:
    """Исходник `src_path` (путь от корня) ссылается на файл `f` (путь от корня)?"""
    if f in src:
        return True
    rel = os.path.relpath(f, os.path.dirname(src_path) or '.')
    if rel in src:
        return True
    base, parent = os.path.basename(f), os.path.basename(os.path.dirname(f))
    # «папка/файл» строкой или по частям (`os.path.join(HERE, '..', 'flat215-demo', 'index.html')` — test_img_fallback, 07.11)
    if parent and (f'{parent}/{base}' in src
                   or _rx_parent_base(parent, base).search(src)):
        return True
    if unique_base and _rx_unique_base(base).search(src):
        return True
    if f.endswith('.py'):
        if _rx_py_import(re.escape(base[:-3])).search(src):
            return True
    return False


def code_only(path: str, text: str) -> str:
    """Исходник без комментариев (для .py — и без docstring): «читает данные» решает код, а не упоминание в пояснении."""
    if path.endswith('.py'):
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return text
        for n in ast.walk(tree):
            if isinstance(getattr(n, 'body', None), list):
                n.body = [x for x in n.body if not (isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant) and isinstance(x.value.value, str))]
        return ast.unparse(tree)
    return re.sub(r'/\*.*?\*/|(^|\s)//[^\n]*', ' ', text, flags=re.S)


def data_readers(f: str, files: list, src, unique_base: bool) -> list:
    """Модули репозитория (.py, .mjs), чей КОД читает файл данных `f` (те же признаки, что `mentions`). Этот скрипт — не читатель: имена файлов
    в нём — примеры самопроверки, а берут его многие тесты."""
    base = os.path.basename(f)
    code = [m for m in files if m.endswith(('.py', '.mjs')) and m != SELF]
    out = [m for m in code if base in src(m) and mentions(m, code_only(m, src(m)), f, unique_base)]
    # подпапка правил читается папкой, имя файла собирают на ходу (`PROFILES = os.path.join(HERE, 'rules', 'profiles')` — room_profile): читатель — кто называет папку
    rules, sub = os.path.split(os.path.dirname(f))
    if os.path.basename(rules) == 'rules' and sub:
        folder = re.compile(r'rules/' + re.escape(sub) + r'(?![\w-])|[\'"]rules[\'"]\s*,\s*[\'"]' + re.escape(sub) + r'[\'"]')
        out += [m for m in code if m not in out and sub in src(m) and folder.search(code_only(m, src(m)))]
    return out


def rule_files_changed(changed: list, root: str) -> list:
    """Изменённые .json, которые сторож выключателей считает файлами правил в копии `root`. Функция берётся из сторожа РЯДОМ с этим скриптом: pre-push хук —
    ссылка на основную копию, а проверяет ветку, где сторож может быть старым."""
    js = [f for f in changed if f.endswith('.json')]
    if not js:
        return []
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import rule_switch_guard
    seen = rule_switch_guard.rules_files(root)
    return [f for f in js if f in seen]


def env_scan_files(root: str):
    """Скрипты (пути от корня), которые сторож окружения обходит в копии `root`: `conveyor_files` из ЕЁ rules_label.py с её rules-label.json — ветка видит свой рецепт,
    свои env_extra/env_stop/env_leaf. Модуля нет — [] (сторожа нет); не прочитался или находки обхода («рецепт не прочитан», «не разобран») — None: тогда берём осторожно."""
    lib = os.path.join(root, ENV_SCAN_LIB)
    if not os.path.isfile(lib):
        return []
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('_prepush_rules_label', lib)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        files, gaps = mod.conveyor_files(root, mod.load_cfg(os.path.join(root, ENV_SCAN_CFG)))
    except Exception:      # noqa: BLE001 — любой сбой чужого модуля: выбор не падает, а берёт тест шире
        return None
    return None if gaps or not files else list(files)


def pokrytie_testy(root: str, changed: list) -> list:
    """Изменённые файлы, которые страж покрытия (POKRYTIE_TEST копии `root`) считает тестами — его `fajly_testov`. Стража нет — []; не загрузился —
    всё под tests/ и tools/scout/tests/ (берём шире, не пропускаем)."""
    lib = os.path.join(root, POKRYTIE_TEST)
    if not os.path.isfile(lib):
        return []
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('_prepush_pokrytie', lib)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return list(mod.fajly_testov(changed))
    except Exception:      # noqa: BLE001 — любой сбой чужого модуля: выбор не падает, а берёт тест шире
        return [f for f in changed if f.startswith(('tests/', 'tools/scout/tests/'))]


def tolko_prompty(units: list, changed: list):
    """Набор проверок для коммита из одних промптов или None (не тот случай / теста нет в CI — тогда обычный отбор, молча ничего не пропускаем)."""
    if not changed or not all(PROMPTY_FAJLY.match(f) for f in changed):
        return None
    bu = next((u for u in units if not u['slow'] and u.get('pytest') and PROMPTY_TEST in u['pytest']['tests'] and not u['pytest'].get('nodeid')), None)
    if bu is None:
        return None
    pt = bu['pytest']
    cmd = 'python -m pytest ' + PROMPTY_TEST + (' ' + ' '.join(shlex.quote(o) for o in pt['opts']) if pt['opts'] else '')
    always = sorted((dict(u, why=['всегда'], always=True) for u in units if not u['slow'] and u['cmd'] in ALWAYS), key=lambda u: ALWAYS.index(u['cmd']))
    return always + [dict(bu, cmd=cmd, paths=[PROMPTY_TEST], tests=[PROMPTY_TEST], pytest=dict(pt, tests=[PROMPTY_TEST]), why=['изменены только промпты'])]


def marshrut_app(p: str):
    """app/try/[id]/page.tsx → '/try'; app/page.tsx и не page/layout/route → None (корень не берём: тянул бы все спеки)."""
    if not p.startswith('app/') or os.path.basename(p).split('.')[0] not in ('page', 'layout', 'route'):
        return None
    seg = [s for s in os.path.dirname(p)[4:].split('/') if s and not s.startswith(('(', '[', '_', '@'))]
    return '/' + '/'.join(seg) if seg else None


def ts_testy(changed: list, files: list, src, unique, testy=VITEST_TESTY, marshruty: bool = False, kod=TS_KOD) -> dict:
    """{тест: [изменённые файлы]}: тест изменён, называет файл или тянет его цепочкой импортов (граф — по строкам-путям «@/…» и «./…»).
    marshruty — ещё и тест, который ходит на адрес страницы/ручки app/…, до которой дотянулся изменённый файл (e2e: страница открывается по адресу, не импортом)."""
    izm = [f for f in changed if kod.search(f)]
    tests = [t for t in files if testy.match(t)]
    if not izm or not tests:
        return {}
    known = set(files)
    out = {}

    def resolve(importer, spec):
        base = spec[2:] if spec.startswith('@/') else os.path.normpath(os.path.join(os.path.dirname(importer), spec)).replace(os.sep, '/')
        for e in TS_RASSHIR:
            if base + e in known:
                return base + e
        return base[:-3] + '.ts' if base.endswith('.js') and base[:-3] + '.ts' in known else None

    rev = {}
    for p in files:
        if p.endswith(('.ts', '.tsx', '.mts', '.js', '.mjs')) and p not in ('package.json',):
            for s in set(TS_IMPORT.findall(src(p))):
                r = resolve(p, s)
                if r and r != p:
                    rev.setdefault(r, set()).add(p)
    tset = set(tests)
    for f in izm:
        if f in tset:
            out.setdefault(f, []).append(f)
        seen, todo = {f}, [f]
        while todo:
            for p in rev.get(todo.pop(), ()):
                if p not in seen:
                    seen.add(p)
                    todo.append(p)
                    if p in tset:
                        out.setdefault(p, []).append(f)
        if marshruty:
            for p in seen:
                m = marshrut_app(p)
                if m:
                    rx = re.compile(re.escape(m) + r'(?![\w-])')
                    for t in tests:
                        if rx.search(src(t)):
                            out.setdefault(t, []).append(f)
    for t in tests:
        for f in izm:
            if f != t and mentions(t, src(t), f, unique(f)):
                out.setdefault(t, []).append(f)
    return {t: sorted(set(w)) for t, w in out.items()}


def select(units: list, changed: list, root: str) -> list:
    """Команды, которые касаются изменённых файлов: сперва запускающие их прямо, потом читающие."""
    prompty = tolko_prompty(units, changed)
    if prompty is not None:
        return prompty
    files = _repo_files(root)
    cnt = {}
    for x in files:
        b = os.path.basename(x)
        cnt[b] = cnt.get(b, 0) + 1
    cache = {}

    def src(p):
        if p not in cache:
            try:
                with open(os.path.join(root, p), encoding='utf-8', errors='replace') as fh:
                    cache[p] = fh.read(2_000_000)
            except OSError:
                cache[p] = ''
        return cache[p]

    def unique(f):
        return cnt.get(os.path.basename(f), 0) == 1

    taken = set()      # тестовый файл, уже взятый другим pytest-шагом, второй раз не запускаем
    # T-175/hvosty (б): conftest.py / __init__.py действуют на ВСЕ тесты своего каталога и подкаталогов (фикстуры, пакет, sys.path) — ни один тест не «упоминает» их
    # по имени, поэтому правка такого файла раньше не вызывала ничего. Теперь тянет каждый тест из pytest-шагов CI, лежащий в этом каталоге или под ним
    # (корневой conftest — все тесты шага). Тесты, которых CI не запускает, не берём — это не проверка CI.
    ctx = {f: os.path.dirname(f) for f in changed if os.path.basename(f) in CTX_FILES}

    def ctx_hit(t):
        return [f for f, d in ctx.items() if d == '' or t == d or t.startswith(d + '/')]

    # T-20261208-35: json читает модуль-загрузчик, а самопроверка — другой скрипт, который берёт загрузчик: сама она файл не называет (08.12: роли в
    # asset-strategies.json → mesh_type_passports --selftest через asset_strategy.py, CI main красный ~1 ч). Правка данных = ещё и правка модулей, которые их читают.
    readers = {}      # модуль-читатель → изменённые .json, которые он читает
    for f in changed:
        if f.endswith('.json'):
            for m in data_readers(f, files, src, unique(f)):
                readers.setdefault(m, []).append(f)
    code = {}         # исходник проверки без комментариев: «берёт загрузчик» тоже решает код

    def via_readers(p):
        if not readers:
            return []
        if p not in code:
            code[p] = code_only(p, src(p))
        return [f for m, data in readers.items() if p == m or mentions(p, code[p], m, unique(m)) for f in data]

    # сторож окружения (22.12): тест, чей код зовёт env_gaps(, — при правке любого .py из его обхода (список считается один раз и только если правили .py)
    py = [f for f in changed if f.endswith('.py')]
    obhod = []

    def env_hit(p):
        if not py or not TEST_FILE.search(p):
            return []
        if p not in code:
            code[p] = code_only(p, src(p))
        if not ENV_SCAN_SIGN.search(code[p]):
            return []
        if not obhod:
            fs = env_scan_files(root)
            obhod.append(None if fs is None else set(fs))
        return [f for f in py if (f.startswith('tools/') if obhod[0] is None else f in obhod[0])]

    def tmp_hit(p):
        if p != TMP_HYGIENE_TEST:
            return []
        for f in py:
            if f.startswith('tools/') and f not in code:
                code[f] = code_only(f, src(f))
        return [f for f in py if f.startswith('tools/') and TMP_SIGN.search(code[f])]

    def draft_hit(p):
        return [f for f in changed if DRAFT_IMAGE_SIGN.match(f)] if p == DRAFT_IMAGE_TEST else []

    konv = sorted(f for f in changed if f.startswith(KONVEYER_PAPKA) and not TOLKO_DOKI.search(f))

    def konv_hit(t):
        return konv if konv and t.startswith(KONVEYER_TESTY) else []

    always, direct, indirect = [], [], []
    for u in units:
        if u['slow']:
            continue
        if u.get('pytest'):
            pt = u['pytest']
            hit_d = [t for t in pt['tests'] if t in changed and t not in taken]
            why = {t: [t] for t in hit_d}
            for t in pt['tests']:
                if t in taken or t in why:
                    continue
                w = [f for f in changed if f != t and mentions(t, src(t), f, unique(f))]
                w = sorted(set(w) | set(ctx_hit(t)) | set(via_readers(t)) | set(env_hit(t)) | set(konv_hit(t)))
                if w:
                    why[t] = w
            if not why:
                continue
            chosen = sorted(why) if not pt['nodeid'] else pt['tests']
            taken.update(chosen)
            cmd = u['cmd'] if pt['nodeid'] else 'python -m pytest ' + ' '.join(shlex.quote(t) for t in chosen) + (' ' + ' '.join(shlex.quote(o) for o in pt['opts']) if pt['opts'] else '')
            nu = dict(u, cmd=cmd, paths=chosen, why=sorted({f for w in why.values() for f in w}), tests=chosen,
                      pytest=dict(pt, tests=chosen))      # split_pytest режет по этому списку: полный список папки здесь гонял ВСЮ папку вместо отобранного
            (direct if hit_d else indirect).append(nu)
            continue
        if u['cmd'] in ALWAYS:
            always.append(dict(u, why=['всегда'], always=True))
            continue
        why = [f for f in changed if f in u['paths']]
        if why:
            direct.append(dict(u, why=why))
            continue
        why = [f for f in changed for p in u['paths']
               if p != f and mentions(p, src(p), f, cnt.get(os.path.basename(f), 0) == 1)]
        why += [f for p in u['paths'] for f in via_readers(p)]
        why += [f for p in u['paths'] for f in env_hit(p)]
        why += [f for p in u['paths'] for f in tmp_hit(p)]
        why += [f for p in u['paths'] for f in draft_hit(p)]
        if why:
            indirect.append(dict(u, why=sorted(set(why))))
    always.sort(key=lambda u: ALWAYS.index(u['cmd']))     # порядок ALWAYS, не ci.yml (страж заморозки в ci.yml выше реестра конвейера)
    # T-20261206-17 (Astra otvet-1 § 2, владелец TG 3663): набор воспроизведения сбоев /try — БЕЗУСЛОВНО при правке любого файла tools/floorplan/** (косвенную связку «писатель → читатель»
    # выбор по упоминаниям не видит); берётся из pytest-шага CI, который запускает tests/floorplan, с его опциями
    if SBOI_TEST not in taken and any(f.startswith(SBOI_TRIGGER) for f in changed):
        bu = next((u for u in units if not u['slow'] and u.get('pytest') and SBOI_TEST in u['pytest']['tests'] and not u['pytest'].get('nodeid')), None)
        if bu:
            pt = bu['pytest']
            cmd = 'python -m pytest ' + SBOI_TEST + (' ' + ' '.join(shlex.quote(o) for o in pt['opts']) if pt['opts'] else '')
            direct.append(dict(bu, cmd=cmd, paths=[SBOI_TEST], tests=[SBOI_TEST], pytest=dict(pt, tests=[SBOI_TEST]), why=['всегда при правке %s** (набор сбоев /try, T-20261206-17)' % SBOI_TRIGGER]))
    # стражи кода целиком — не при одних доках; стражи «весь репозиторий» — при ЛЮБОЙ правке в tools/ops/, caddy/, infra/server/ (и в их .md: опись PUTI.md лежит в infra/server)
    stragi = [(t, 'всегда (страж читает код целиком)') for t in ALWAYS_PYTEST if any(not TOLKO_DOKI.search(f) for f in changed)]
    stragi += [(t, 'всегда при правке tools/ops/, caddy/, infra/server/ (страж сканирует весь репозиторий)') for t in REPO_SCAN_TESTS if any(f.startswith(REPO_SCAN_TRIGGER) for f in changed)]
    stragi += [(t, 'всегда при правке tools/direktor/ (страж обходит весь код директора: службы меняет только директор)') for t in AD2_STRAZHI if any(f.startswith(AD2_TRIGGER) for f in changed)]
    if any(f in POKRYTIE_VHOD for f in changed) or pokrytie_testy(root, changed):
        stragi.append((POKRYTIE_TEST, 'всегда при правке ci.yml, vitest.config.ts и тестов вне tools/ops (страж: каждый тест запускается в job ci.yml)'))
    for t, why in stragi:
        if t in taken:
            continue
        bu = next((u for u in units if not u['slow'] and u.get('pytest') and t in u['pytest']['tests'] and not u['pytest'].get('nodeid')), None)
        if bu:
            pt = bu['pytest']
            cmd = 'python -m pytest ' + t + (' ' + ' '.join(shlex.quote(o) for o in pt['opts']) if pt['opts'] else '')
            taken.add(t)
            direct.append(dict(bu, cmd=cmd, paths=[t], tests=[t], pytest=dict(pt, tests=[t]), why=[why], obyazatelna=True))
    kod = [f for f in changed if DOLGIJ_KOD.match(f)]
    if kod:
        est = [u for u in direct + indirect if u.get('pytest') and DOLGIJ_TEST in u['pytest']['tests']]
        for u in est:
            u['env'], u['why'] = dict(u['env'], TRIAL_TEST_DOLGIE='1'), sorted(set(u['why']) | set(kod))
        bu = next((u for u in units if not u['slow'] and u.get('pytest') and DOLGIJ_TEST in u['pytest']['tests'] and not u['pytest'].get('nodeid')), None)
        if bu and not est:
            pt = bu['pytest']
            cmd = 'python -m pytest ' + DOLGIJ_TEST + (' ' + ' '.join(shlex.quote(o) for o in pt['opts']) if pt['opts'] else '')
            direct.append(dict(bu, cmd=cmd, env=dict(bu['env'], TRIAL_TEST_DOLGIE='1'), paths=[DOLGIJ_TEST], tests=[DOLGIJ_TEST],
                               pytest=dict(pt, tests=[DOLGIJ_TEST]), why=kod))
    stranica = [f for f in changed if f.startswith((VITEST_PAPKA, VITEST_PAPKA_POKAZ))]
    pnpm = next((u for u in units if u['cmd'] == 'pnpm test'), None)
    if pnpm and (stranica or any(TS_KOD.search(f) for f in changed)):
        chitayut = {t: [f for f in stranica if mentions(t, src(t), f, unique(f))
                        or (f.startswith(VITEST_PAPKA_POKAZ) and VITEST_PAPKA_POKAZ in src(t))]
                    for t in files if t.startswith('tests/unit/') and t.endswith('.test.ts')}
        chitayut = {t: w for t, w in chitayut.items() if w}
        for t, w in ts_testy(changed, files, src, unique).items():
            chitayut[t] = sorted(set(chitayut.get(t, [])) | set(w))
        if chitayut:
            tt = sorted(chitayut)
            direct.append({'job': pnpm['job'], 'cmd': 'node ' + VITEST_BIN + ' run ' + ' '.join(shlex.quote(t) for t in tt), 'paths': tt, 'slow': False,
                           'env': dict(pnpm['env']) if os.environ.get('HEAVY_SLOT_CORES') else dict(pnpm['env'], HEAVY_SLOT_CORES=VITEST_POTOKOV),
                           'why': sorted({f for w in chitayut.values() for f in w}), 'obyazatelna': True})
    ts = sorted(f for f in changed if TS_FAJLY.search(f))
    tc = next((u for u in units if u['cmd'] == TS_SHAG), None)
    if ts and tc:
        direct.append({'job': tc['job'], 'cmd': 'node %s --noEmit' % TSC_BIN, 'paths': ts, 'slow': False, 'env': dict(tc['env']),
                       'why': ts[:5] + (['+%d' % (len(ts) - 5)] if len(ts) > 5 else []), 'obyazatelna': True})
    rules = rule_files_changed(changed, root)      # T-20261208-02: сторож выключателей — шагом CI, один раз; файлы правил в причинах (их содержимое видит память «зелёного»)
    if rules:
        gu = next((u for u in units if not u['slow'] and SWITCH_GUARD in u['paths'] and '--check' in u['cmd'].split()), None)
        if gu:
            have = next((u for u in direct + indirect if u['cmd'] == gu['cmd']), None)
            if have:
                have['why'] = sorted(set(have['why']) | set(rules))
            else:
                direct.append(dict(gu, why=rules))
    sloj = [f for f in changed if SLOJ_PRAVIL.match(f)]
    if sloj:
        for skript, cmd in SLOJ_PROVERKI:
            if os.path.isfile(os.path.join(root, skript)):
                direct.append({'job': 'memory', 'cmd': cmd, 'env': {}, 'paths': [skript], 'slow': False, 'why': sloj, 'obyazatelna': True})
    return always + direct + indirect


POTOKI = '$PYTEST_POTOKI'      # метка параллельного шага в ci.yml (значение — в env шага: `-n auto`); не `-n` в строке — старый крюк терял `auto` и падал
XDIST_N = re.compile(r'(?<=-m pytest )-n \d+(?= )')


def _bez_chisla(cmd: str) -> str:
    """Команда без числа потоков: память «зелёное» и длительность не зависят от того, сколько ядер дали в этот раз."""
    return XDIST_N.sub('-n', cmd)


def xdist_potokov(py: str) -> int:
    """Сколько процессов дать шагу с `-n`: PREPUSH_XDIST, иначе ядра слота (HEAVY_SLOT_CORES), иначе min(6, ядер). 0 — нет pytest-xdist (или выключено)."""
    if subprocess.run([py, '-c', 'import xdist'], capture_output=True).returncode != 0:
        return 0
    for k in ('PREPUSH_XDIST', 'HEAVY_SLOT_CORES'):
        v = os.environ.get(k, '')
        if v.isdigit():
            return int(v)
    return min(6, os.cpu_count() or 2)


def split_pytest(sel: list, parts: int = 4, min_files: int = 5, xdist: int = 0) -> list:
    """Один pytest-шаг с многими файлами (правка общего модуля тянет десятки тестов: 27 файлов tests/floorplan — одна команда на 5+ минут) делим на `parts` команд
    по кругу, чтобы потоки работали вместе. Шаг «файл::тест» (nodeid) и короткие не трогаем. Набор тестовых файлов в сумме тот же.
    Шаг с $PYTEST_POTOKI в ci.yml (T-20261212-testy15): xdist > 0 — ОДНА команда `-n xdist` (раздаёт по тестам, не по файлам: долгий файл не держит пуш);
    xdist = 0 — метка снимается и шаг делится по файлам, как прочие."""
    out = []
    for u in sel:
        pt = u.get('pytest')
        if pt and u.get('potoki'):
            golaya = u['cmd'].replace(' ' + POTOKI, '')
            if xdist > 0 and not pt.get('nodeid'):
                out.append(dict(u, cmd=golaya.replace('-m pytest ', f'-m pytest -n {xdist} ', 1), env=dict(u['env'], OMP_NUM_THREADS='1')))
                continue
            u = dict(u, cmd=golaya)
        if not pt or pt.get('nodeid') or len(pt['tests']) < min_files or parts < 2:
            out.append(u)
            continue
        chunks = [pt['tests'][k::parts] for k in range(parts)]
        for ch in chunks:
            if not ch:
                continue
            cmd = 'python -m pytest ' + ' '.join(shlex.quote(t) for t in ch) + (' ' + ' '.join(shlex.quote(o) for o in pt['opts']) if pt['opts'] else '')
            out.append(dict(u, cmd=cmd, paths=ch, tests=ch, pytest=dict(pt, tests=ch)))
    return out


def _python() -> str:
    v = os.path.expanduser('~/venvs/scout/bin/python')
    return v if os.path.exists(v) else sys.executable


def _localize(cmd: str, py: str) -> str:
    return re.sub(r'(^|&&\s*|;\s*|\n\s*)python3?(?=\s)', lambda m: m.group(1) + shlex.quote(py), cmd)


# подмена `docker` для проверок: окружение «как CI» — docker есть, контейнеров DEV нет (`ps`/`images`/`info` — пусто, код 0, как у
# чистого раннера; всё остальное — «No such container», код 1). Общий способ: ловит ЛЮБОЙ путь к живой базе через docker.
NODB_SHIM = """#!/bin/sh
case "$1" in
  ps|images|info|version|--version|-v) exit 0 ;;
esac
[ -n "$PREPUSH_NODB_LOG" ] && echo "docker $*" >> "$PREPUSH_NODB_LOG"
echo "Error response from daemon: No such container: remlab-devdb" >&2
echo "prepush: тест полез в живую базу DEV (docker $1 ...) - в CI её нет; базу/данные подменить в самом тесте" >&2
exit 1
"""


def strip_git_env(env: dict) -> dict:
    """Без переменных `GIT_*`: git-хук (pre-push) ставит GIT_DIR/GIT_INDEX_FILE/GIT_WORK_TREE и др., проверка с временным git-репо
    (`git init` в mkdtemp) унаследовала бы их и писала бы в НАСТОЯЩИЙ репозиторий (21.11: коммит «init» в worktree директора,
    раньше — e834645a, core.bare=true). В CI этих переменных нет — так проверки ближе к CI. T-20261121-184."""
    return {k: v for k, v in env.items() if not k.startswith('GIT_')}


def nodb_bin(runner_temp: str) -> str:
    """Папка с подменой `docker` (в начало PATH проверок)."""
    d = os.path.join(runner_temp, 'nodb-bin')
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, 'docker')
    with open(f, 'w', encoding='utf-8') as fh:
        fh.write(NODB_SHIM)
    os.chmod(f, 0o755)
    return d


# pytest по выбранным файлам-скриптам (свой main, ни одной тестовой функции) выходит с кодом 5 «тестов не нашлось»: в CI они идут вместе с папкой и шаг
# зелёный, здесь крюк останавливал пуш (13.12: tools/ops/tests/test_prompt_swap.py при правке prepush_check.py)
PYTEST_TEST = re.compile(r'^\s*(async\s+)?def test|^class Test', re.M)


def bez_testov(root: str, fajly: list) -> bool:
    """Во всех названных файлах нет ни одного теста pytest; файл не читается (или это папка) — считаем, что тесты есть."""
    try:
        for f in fajly:
            with open(os.path.join(root, f), encoding='utf-8') as fh:
                if PYTEST_TEST.search(fh.read()):
                    return False
    except (OSError, UnicodeDecodeError):
        return False
    return bool(fajly)


def node_modules_podskazka(root: str) -> str:
    """Что сделать, когда в копии нет node_modules: ссылка на node_modules основной копии."""
    main_root = root
    try:
        r = subprocess.run(['git', '-C', root, 'rev-parse', '--path-format=absolute', '--git-common-dir'], capture_output=True, text=True, timeout=10,
                           env=strip_git_env(os.environ))
        if r.returncode == 0:
            main_root = os.path.dirname(r.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    if os.path.realpath(main_root) == os.path.realpath(root):
        return 'нет node_modules — pnpm install'
    return f'нет node_modules — ln -s {shlex.quote(os.path.join(main_root, "node_modules"))} {shlex.quote(os.path.join(root, "node_modules"))}'


def bez_diskov(nuzhny: list) -> list:
    """Приставка к команде проверки: своё пространство монтирования (bwrap), где /mnt пуст и только для чтения — как на раннере CI. `nuzhny` — папки, без
    которых проверке не жить (копия репозитория, временная): лежащие под /mnt остаются видны, их родители — только для чтения. [] — прятать нечего или нечем."""
    if not (os.path.isdir(MNT) and os.listdir(MNT) and shutil.which('bwrap')):
        return []
    cmd = ['bwrap', '--die-with-parent', '--dev-bind', '/', '/', '--perms', '0555', '--tmpfs', MNT]
    sdelany = {MNT}
    for p in sorted({os.path.realpath(x) for x in nuzhny if x}):
        if not p.startswith(MNT + '/') or not os.path.isdir(p):
            continue
        roditeli = []
        d = os.path.dirname(p)
        while d not in sdelany:
            roditeli.append(d)
            d = os.path.dirname(d)
        for d in reversed(roditeli):
            cmd += ['--perms', '0555', '--dir', d]
            sdelany.add(d)
        cmd += ['--bind', p, p]
    try:
        if subprocess.run(cmd + ['true'], capture_output=True, timeout=20).returncode != 0:
            return []
    except (OSError, subprocess.SubprocessError):
        return []
    return cmd


# подмена `crontab` в песочнице /mnt: внутри bwrap бит setgid не действует и настоящий `crontab -l` даёт «Permission denied» — уборка логов по праву держит всё,
# а test_logs_archive падали и на чистом main (13.12, 1ae0cbfe1). Чиним песочницу, не уборку: отказ чтения крона в бою по-прежнему «держим всё» (удаление
# необратимо). Ответ — как у чистого раннера CI; всё, кроме чтения, отклоняется: настоящий crontab машины из проверки не переписать.
CRONTAB_SHIM = """#!/bin/sh
if [ "$#" = 1 ] && [ "$1" = "-l" ]; then
  echo "no crontab for $(id -un)" >&2
  exit 1
fi
echo "crontab в песочнице крюка: только -l, записи нет" >&2
exit 1
"""


def kron_kak_v_ci(runner_temp: str) -> list:
    """Добавка к приставке bwrap: поверх программы `crontab` — подмена «крона нет». [] — программы нет, подменять нечего."""
    cron = shutil.which('crontab')
    if not cron:
        return []
    f = os.path.join(runner_temp, 'bwrap-crontab')
    with open(f, 'w', encoding='utf-8') as fh:
        fh.write(CRONTAB_SHIM)
    os.chmod(f, 0o755)
    return ['--ro-bind', f, os.path.realpath(cron)]


DEFAULT_DUR = 20.0     # длительность проверки, которой в состоянии ещё нет (для порядка «от быстрых»), с
STATE_V = 1


def default_state_path() -> str:
    return os.environ.get('PREPUSH_STATE') or os.path.expanduser('~/.cache/remlab-prepush/state.json')


def load_state(path: str | None) -> dict:
    """Состояние прошлых зелёных прогонов: {'v':1,'units':{ключ: {'dur': с, 'fp': отпечаток}}}. Нет файла, битый JSON, чужой вид — пусто, не падаем."""
    empty = {'v': STATE_V, 'units': {}}
    if not path:
        return empty
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get('units'), dict):
            return {'v': STATE_V, 'units': {k: v for k, v in d['units'].items() if isinstance(v, dict)}}
    except (OSError, ValueError):
        pass
    return empty


def save_state(path: str | None, updates: dict) -> None:
    """Дописать записи в файл состояния: перечитать (другой prepush мог записать), слить, заменить файлом-переименованием. Сбой записи — молча (память не обязательна)."""
    if not path or not updates:
        return
    try:
        st = load_state(path)
        st['units'].update(updates)
        if len(st['units']) > 3000:      # не растёт без предела: оставляем недавние
            keep = sorted(st['units'].items(), key=lambda kv: kv[1].get('t', 0))[-2000:]
            st['units'] = dict(keep)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = f'{path}.{os.getpid()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError):
        pass


def unit_key(u: dict) -> str:
    return hashlib.sha1(_bez_chisla(u['cmd']).encode('utf-8')).hexdigest()


def fingerprint(u: dict, root: str, py: str, salt: str = '') -> str:
    """Отпечаток проверки для памяти «зелёное»: команда, env job, python, соль (origin/main) и СОДЕРЖИМОЕ каждого файла проверки (u['paths'])
    и каждого изменённого файла, из-за которого она выбрана (u['why']). Изменился хоть один — отпечаток другой, проверка запустится."""
    h = hashlib.sha256()
    h.update(repr((_bez_chisla(u['cmd']), sorted((u.get('env') or {}).items()), py, salt)).encode('utf-8'))
    for p in sorted(set(u.get('paths') or []) | set(u.get('why') or [])):
        fp = os.path.join(root, p)
        try:
            with open(fp, 'rb') as f:
                body = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            body = 'нет файла'
        h.update(f'\0{p}\0{body}'.encode('utf-8'))
    return h.hexdigest()


def order_units(sel: list, units_state: dict, default: float = DEFAULT_DUR) -> list:
    """ALWAYS — первыми и в своём порядке, за ними прочие обязательные; остальные — по длительности прошлого зелёного прогона по возрастанию (неизвестные —
    `default` с); порядок равных — как был."""
    def est(u):
        rec = units_state.get(unit_key(u))
        return float(rec['dur']) if rec and isinstance(rec.get('dur'), (int, float)) else default
    always = [u for u in sel if u.get('always')]
    nado = [u for u in sel if u.get('obyazatelna') and not u.get('always')]
    rest = [u for u in sel if not u.get('always') and not u.get('obyazatelna')]
    return always + nado + sorted(rest, key=est)


def git_salt(root: str) -> str:
    try:
        r = subprocess.run(['git', '-C', root, 'rev-parse', 'origin/main'], capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ''
    except (OSError, subprocess.SubprocessError):
        return ''


# ───────────── метка чистого прогона (директор 23.12, push-chain: «пуш не прошёл» ×2 у z87-shag2) ─────────────
# push-direktora.sh гоняет полный prepush САМ, потом `git push` — а хук pre-push (этот же скрипт) гонял обязательные проверки ВТОРОЙ раз; vitest страницы демо
# (из памяти не берётся, 965–1200 с) не влезал в `timeout` пуша → «ПУШ НЕ ПРОШЁЛ» после чистого прогона, повтор — снова 35 минут. Теперь чистый ручной полный прогон
# оставляет МЕТКУ «SHA коммита + SHA origin/main»; хук пропускает повторный прогон только если пушится ровно этот коммит поверх ровно этого origin/main
# (протокол pre-push: local_sha и remote_sha совпали с меткой), метке не больше METKA_TTL и дерево было чистым. Любое отличие — полный прогон, как раньше.
METKA_TTL = 6 * 3600


def metka_dir() -> str:
    return os.environ.get('PREPUSH_METKA_DIR') or os.path.expanduser('~/.cache/remlab-prepush/metki')


def _sha(root: str, ref: str) -> str:
    try:
        r = subprocess.run(['git', '-C', root, 'rev-parse', '--verify', '-q', ref], capture_output=True, text=True, timeout=10)
        s = r.stdout.strip()
        return s if r.returncode == 0 and re.fullmatch(r'[0-9a-f]{40}', s) else ''
    except (OSError, subprocess.SubprocessError):
        return ''


def metka_files(changed: list) -> str:
    """Отпечаток набора изменённых файлов прогона: хук сверяет со СВОИМ набором (`remote..local`) — метка не пускает набор шире проверенного."""
    return hashlib.sha256('\n'.join(sorted(set(changed))).encode('utf-8')).hexdigest()


def metka_put(root: str, head0: str, base0: str, changed: list, out=sys.stdout) -> str:
    """Записать метку после ЧИСТОГО полного ручного прогона (упало 0, не успел 0, без /mnt и без живой базы — это проверяет вызывающий).
    head0/base0 — HEAD и origin/main, снятые В НАЧАЛЕ прогона (он идёт 20–37 мин: коммит или fetch за это время — метки нет, приёмка r4 24.12, P4/P5);
    HEAD обязан быть потомком base0 (иначе набор файлов хука `remote..local` шире ручного `origin/main...HEAD`, P6); в дереве нет ни правок, ни
    неотслеживаемых файлов (P3: файл, которого нет в коммите, мог сделать прогон зелёным). → путь метки или ''."""
    if not head0 or not base0:
        return ''
    if _sha(root, 'HEAD') != head0 or _sha(root, 'origin/main') != base0:
        print('prepush: метку не пишу — HEAD или origin/main сдвинулись за время прогона (проверен был другой коммит)', file=out)
        return ''
    try:
        if subprocess.run(['git', '-C', root, 'merge-base', '--is-ancestor', base0, head0], capture_output=True, timeout=60).returncode != 0:
            print('prepush: метку не пишу — коммит не потомок origin/main (main ушёл вперёд: сделай rebase и повтори прогон)', file=out)
            return ''
        dirty = subprocess.run(['git', '-C', root, 'status', '--porcelain', '--untracked-files=normal'], capture_output=True, text=True, timeout=120).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''
    if dirty:
        print('prepush: метку чистого прогона не пишу — в дереве есть незакоммиченные правки или неотслеживаемые файлы', file=out)
        return ''
    d = metka_dir()
    try:
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, f'{head0}-{base0}.json')
        with open(p + '.tmp', 'w', encoding='utf-8') as f:
            json.dump({'head': head0, 'base': base0, 't': int(time.time()), 'files': metka_files(changed), 'nomnt': True, 'nodb': True}, f)
        os.replace(p + '.tmp', p)
    except OSError:
        return ''
    print(f'prepush: метка чистого прогона {head0[:9]} поверх origin/main {base0[:9]} (хук пуша не гоняет это второй раз, {METKA_TTL // 3600} ч)', file=out)
    return p


def metka_ok(protokol: list, changed: list, now: float | None = None) -> str:
    """Протокол pre-push принимает метка? Ровно одна строка, не удаление и не новая ветка: local_sha == метка.head, remote_sha == метка.base, свежая и
    конечная по времени (NaN/inf — отказ), набор файлов хука (`changed`) тот же, что у прогона, прогон шёл без /mnt и без живой базы. → '' или «sha9 от base9»."""
    now = time.time() if now is None else now
    pushi = [p for p in (ln.split() for ln in protokol) if p]
    if len(pushi) != 1 or len(pushi[0]) != 4:
        return ''
    _, head, _, base = pushi[0]
    if head == ZERO or base == ZERO or not re.fullmatch(r'[0-9a-f]{40}', head) or not re.fullmatch(r'[0-9a-f]{40}', base):
        return ''
    p = os.path.join(metka_dir(), f'{head}-{base}.json')
    try:
        with open(p, encoding='utf-8') as f:
            m = json.load(f)
        t = m.get('t')
        if not isinstance(t, (int, float)) or not math.isfinite(t):
            return ''
        if m.get('head') != head or m.get('base') != base or now - t > METKA_TTL or t > now + 60:
            return ''
        if m.get('nomnt') is not True or m.get('nodb') is not True or m.get('files') != metka_files(changed):
            return ''
    except (OSError, ValueError, TypeError):
        return ''
    return f'{head[:9]} от {base[:9]}'


def run_units(sel: list, root: str, budget: float, runner_temp: str, py: str | None = None, out=sys.stdout,
              nodb: bool = True, jobs: int = 4, state_path: str | None = None, memory: bool = False, salt: str = '',
              always_budget: float | None = None, nomnt: bool = True, clean_out: dict | None = None) -> int:
    """Запуск выбранных проверок в `jobs` потоков под общим потолком `budget`; обязательные (ALWAYS, `obyazatelna`) — под своим: не меньше `always_budget`
    (по умолчанию PREPUSH_ALWAYS_BUDGET или 900 с). nomnt — проверки не видят /mnt (как в CI); кроме тех, кому STEP_ENV нужен здешний набор файлов.
    state_path — файл состояния: по нему проверки идут от быстрых (длительность прошлых зелёных прогонов) и пишется результат; без него порядок как в `sel`.
    memory — пропускать проверку, у которой отпечаток (команда, файлы, соль) тот же, что в последнем её зелёном прогоне; обязательные не пропускаются никогда."""
    py = py or _python()
    t0 = time.time()
    fails, late, swallowed, notrun, skipped = [], [], [], [], []
    shim = nodb_bin(runner_temp) if nodb else ''
    lock = threading.Lock()
    state = load_state(state_path) if state_path else None
    if state is not None:
        sel = order_units(sel, state['units'])
    updates = {}
    have_pytest = None
    todo = []
    if always_budget is None:
        always_budget = float(os.environ.get('PREPUSH_ALWAYS_BUDGET') or ALWAYS_BUDGET)
    no_nm = not os.path.exists(os.path.join(root, 'node_modules'))
    pryatki = bez_diskov([root, runner_temp, os.environ.get('REMLAB_TMP') or os.path.expanduser('~/remlab-scratch')]) if nomnt else []
    if pryatki:
        pryatki += kron_kak_v_ci(runner_temp)

    def potolok(u):
        return max(budget, always_budget) if u.get('always') or u.get('obyazatelna') else budget

    for i, u in enumerate(sel):
        if potolok(u) - (time.time() - t0) <= 1:
            late.append(u)
            continue
        if u.get('pytest'):      # нет pytest в этом python — проверка не запустилась: СТОП (код 1) с причиной, не тишина и не «0 находок» (урок дня 27.11, п. 8 приёмки)
            if have_pytest is None:
                have_pytest = subprocess.run([py, '-c', 'import pytest'], capture_output=True).returncode == 0
            if not have_pytest:
                notrun.append(u)
                print(f"FAIL НЕ ЗАПУЩЕНА: в {py} нет pytest — поставь (pip install pytest в venv scout): {u['cmd'].splitlines()[0][:110]}  ← {', '.join(u['why'])[:80]}", file=out, flush=True)
                continue
        if no_nm and (VITEST_BIN in u['cmd'] or TSC_BIN in u['cmd']):
            notrun.append(u)
            print(f"НЕ ЗАПУЩЕНА: {node_modules_podskazka(root)}: {u['cmd'].splitlines()[0][:90]}  ← {', '.join(u['why'])[:80]}", file=out, flush=True)
            continue
        fp = fingerprint(u, root, py, salt) if state is not None else ''
        if memory and state is not None and not u.get('always') and not u.get('obyazatelna') and fp and state['units'].get(unit_key(u), {}).get('fp') == fp:
            skipped.append(u)
            print(f"ok   память  {u['cmd'].splitlines()[0][:110]} (без изменений с зелёного прогона)", file=out, flush=True)
            continue
        todo.append((i, u, fp))

    def work(i, u, fp):
        left = potolok(u) - (time.time() - t0)
        if left <= 1:
            return ('late', u)
        env = dict(strip_git_env(os.environ), **u['env'], CI='true', GITHUB_ACTIONS='true', RUNNER_TEMP=runner_temp)
        env.update(STEP_ENV.get(u['cmd'], {}))
        if not os.environ.get('REMLAB_TMP') and os.path.isdir(os.path.expanduser('~/remlab-scratch')):
            env['REMLAB_TMP'] = os.path.expanduser('~/remlab-scratch/tmp')   # CI=true иначе увело бы временное в /tmp (квота)
        hits_log = os.path.join(runner_temp, f'nodb-hits-{i}.log')
        if nodb:
            env['PATH'] = shim + os.pathsep + env.get('PATH', '')
            env['PREPUSH_NODB'] = '1'
            env['PREPUSH_NODB_LOG'] = hits_log
            open(hits_log, 'w').close()
        t = time.time()
        pristavka = [] if u['cmd'] in STEP_ENV or not pryatki else pryatki + ['--chdir', os.path.realpath(root)]
        p = subprocess.Popen(pristavka + ['bash', '-c', _localize(u['cmd'], py)], cwd=root, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try:
            text, _ = p.communicate(timeout=left)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            return ('late', u)
        dur = time.time() - t
        if p.returncode == NE_ZAPUSHCHEN:
            with lock:
                print(f"НЕ ЗАПУЩЕНА (нужного инструмента нет, код {NE_ZAPUSHCHEN}) — считается «не успел»: {u['cmd'].splitlines()[0][:100]}  ← {', '.join(u['why'])[:60]}\n     " + ' '.join((text or '').split())[:200], file=out, flush=True)
            return ('late', u)
        pt = u.get('pytest')
        ok = p.returncode == 0 or bool(p.returncode == 5 and pt and not pt.get('nodeid') and bez_testov(root, pt['tests']))
        if not ok and no_nm and NET_MODULEJ.search(text or ''):
            with lock:
                print(f"НЕ ЗАПУЩЕНА: {node_modules_podskazka(root)}: {u['cmd'].splitlines()[0][:90]}  ← {', '.join(u['why'])[:80]}", file=out, flush=True)
            return ('nomodules', u)
        hits = []
        if ok and nodb:
            try:
                hits = [x for x in open(hits_log, encoding='utf-8', errors='replace').read().splitlines() if x.strip()]
            except OSError:
                hits = []
        with lock:      # строки одной проверки — одним куском, без перемешивания с соседями
            print(f"{'ok  ' if ok else 'FAIL'} {dur:5.1f} с  {u['cmd'].splitlines()[0][:110]}  ← {', '.join(u['why'])[:80]}", file=out, flush=True)
            if not ok:
                print('     ' + '\n     '.join((text or '').strip().splitlines()[-15:]), file=out, flush=True)
            elif hits:     # прошла, но лезла в базу и проглотила ошибку: в CI тоже зелёная, а на живых данных поведение другое
                print(f'     ⚠ ходила в живую базу {len(hits)} раз и проглотила отказ: {hits[0][:90]}', file=out, flush=True)
        return ('ok' if ok else 'fail', u, dur, fp, len(hits))

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, int(jobs))) as ex:
        results = list(ex.map(lambda a: work(*a), todo))
    for r in results:
        if r[0] == 'late':
            late.append(r[1])
        elif r[0] == 'nomodules':
            notrun.append(r[1])
        elif r[0] == 'fail':
            fails.append(r[1])
        else:
            _, u, dur, fp, nh = r
            if nh:
                swallowed.append((u, nh))
            updates[unit_key(u)] = {'dur': round(dur, 2), 'fp': fp, 't': int(time.time())}
    if state is not None:
        save_state(state_path, updates)
    for u in late:
        if u.get('always') or u.get('obyazatelna'):
            fails.append(u)
            print(f"FAIL не успел в {potolok(u):.0f} с — проверка обязательная: {u['cmd'].splitlines()[0][:110]}", file=out)
            continue
        print(f"не успел в {budget:.0f} с (проверит CI): {u['cmd'].splitlines()[0][:110]}", file=out)
    late = [u for u in late if not u.get('always') and not u.get('obyazatelna')]
    if swallowed:
        print(f'prepush: ⚠ {len(swallowed)} проверок ходили в живую базу и проглотили отказ (не стоп; подменить базу в тесте): ' +
              '; '.join(u['cmd'].splitlines()[0][:60] for u, _ in swallowed[:5]), file=out)
    print(f'prepush: проверок {len(sel)}, упало {len(fails)}, не успел {len(late)}' + (f', из памяти {len(skipped)}' if skipped else '') +
          (f', НЕ ЗАПУЩЕНО {len(notrun)} ({", ".join(sorted({"нет pytest" if u.get("pytest") and not have_pytest else "нет node_modules" for u in notrun}))})'
           if notrun else '') +
          (' — ПУШ ОСТАНОВЛЕН, почини и повтори (обойти: git push --no-verify)' if fails or notrun else ''), file=out)
    if clean_out is not None:                                       # «упало 0, не успел 0» — то же условие, что у push-direktora.sh
        clean_out['clean'] = not fails and not notrun and not late
    return 1 if fails or notrun else 0


def e2e_specy(changed: list, files: list, src, unique) -> dict:
    """{спек Playwright: [изменённые файлы]}: спек изменён, называет файл, тянет его цепочкой импортов или ходит на адрес страницы app/…, до которой файл дотянулся.
    Тяжёлый спек (flat3d) — только если изменён он сам или файл с «flat3d» в пути."""
    out = ts_testy(changed, files, src, unique, testy=E2E_SPECY, marshruty=True, kod=E2E_KOD)
    for t in E2E_TYAZHELYE:
        if t in out:
            svoi = [f for f in out[t] if f == t or 'flat3d' in f]
            if svoi:
                out[t] = svoi
            else:
                del out[t]
    return out


def e2e_vybor(root: str, changed: list) -> dict:
    files = _repo_files(root)
    cnt = {}
    for x in files:
        b = os.path.basename(x)
        cnt[b] = cnt.get(b, 0) + 1
    cache = {}

    def src(p):
        if p not in cache:
            try:
                with open(os.path.join(root, p), encoding='utf-8', errors='replace') as fh:
                    cache[p] = fh.read(2_000_000)
            except OSError:
                cache[p] = ''
        return cache[p]

    return e2e_specy(changed, files, src, lambda f: cnt.get(os.path.basename(f), 0) == 1)


def svobodnyj_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def e2e_env(db_port: int, ports: list) -> dict:
    """Окружение как в job e2e CI (CI=1, TEST_DATABASE_URL), но порты свои: 3000–3003 заняты чужими сессиями."""
    return {'CI': '1', 'TEST_DATABASE_URL': 'postgres://remlab:test@127.0.0.1:%d/remlab' % db_port, 'E2E_PORT': str(ports[0]), 'TRIAL_E2E_PORT': str(ports[1]),
            'TRIAL_ETAZHI_E2E_PORT': str(ports[2]), 'TRIAL_DORABOTKA_E2E_PORT': str(ports[3])}


def e2e_shell(specy: list) -> str:
    return 'pnpm build && pnpm exec playwright test ' + ' '.join(shlex.quote(s) for s in sorted(specy))


def e2e_run(root: str, specy: list, out=sys.stdout) -> int:
    """Временная база (docker) → схема db/init → pnpm build → playwright по выбранным спекам → база гасится всегда. 0 — зелёно."""
    if not shutil.which('docker') or not os.path.isdir(os.path.join(root, 'node_modules')):
        print('FAIL e2e НЕ ЗАПУЩЕНА: нужны docker и node_modules в копии', file=out)
        return 1
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))      # heavy-slot по потолку снимает группу: база не должна остаться
    name = 'prepush-e2e-%d' % os.getpid()
    db_port = svobodnyj_port()
    ports = [svobodnyj_port() for _ in range(4)]
    t0 = time.time()
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import stend_pg      # Z2026: лимит памяти новых баз-стендов — один источник (пик × 1,3; живые не трогаем)
        r = subprocess.run(['docker', 'run', '--rm', '-d', '--name', name] + stend_pg.limit_args() + ['-p', '127.0.0.1:%d:5432' % db_port, '-e', 'POSTGRES_USER=remlab',
                            '-e', 'POSTGRES_PASSWORD=test', '-e', 'POSTGRES_DB=remlab', E2E_PG], capture_output=True, text=True, timeout=300)
        if r.returncode:
            print('FAIL e2e: база не поднялась: ' + (r.stderr or '').strip()[-200:], file=out)
            return 1
        # по TCP (не сокету): во время первого запуска образ держит временный сервер только на сокете, настоящий слушает порт
        psql = ['docker', 'exec', '-i', name, 'psql', '-h', '127.0.0.1', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1']
        if not any(subprocess.run(psql + ['-tc', 'select 1'], capture_output=True, env=dict(os.environ, PGPASSWORD='test')).returncode == 0 or time.sleep(1) for _ in range(90)):
            print('FAIL e2e: база не ответила за 90 с', file=out)
            return 1
        env = dict(strip_git_env(os.environ), **e2e_env(db_port, ports), PGPASSWORD='test', PSQL_CMD=' '.join(shlex.quote(x) for x in psql))
        a = subprocess.run(['bash', 'tools/apply-db-init.sh'], cwd=root, env=env, capture_output=True, text=True, timeout=300)
        if a.returncode:
            print('FAIL e2e: схема db/init не накатилась: ' + ((a.stdout or '') + (a.stderr or '')).strip()[-300:], file=out)
            return 1
        p = subprocess.run(['bash', '-c', e2e_shell(specy)], cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=E2E_TIMEOUT)
        ok = p.returncode == 0
        print(f"{'ok  ' if ok else 'FAIL'} {time.time() - t0:5.1f} с  e2e: {' '.join(sorted(specy))[:120]}", file=out)
        if not ok:
            print('     ' + '\n     '.join(((p.stdout or '') + (p.stderr or '')).strip().splitlines()[-30:]), file=out)
        return 0 if ok else 1
    except subprocess.TimeoutExpired:
        print('FAIL e2e: не уложилась в потолок', file=out)
        return 1
    finally:
        subprocess.run(['docker', 'stop', name], capture_output=True)


def e2e_cherez_ochered(root: str, specy: list, out=sys.stdout) -> int:
    """Тяжёлое — через heavy-slot (очередь по памяти); нет heavy_slot.py в копии — напрямую."""
    hs = os.path.join(root, 'tools', 'ops', 'heavy_slot.py')
    if not os.path.isfile(hs):
        return e2e_run(root, specy, out)
    cmd = [sys.executable, hs, 'prepush-e2e', '--min-gb', '3', '--short', '--timeout', str(E2E_TIMEOUT + 300), '--', sys.executable, os.path.abspath(__file__),
           '--e2e-run', '--root', root, '--files'] + sorted(specy)
    return subprocess.run(cmd, cwd=root, stdin=subprocess.DEVNULL).returncode


def hook_stdin(stdin) -> bool:
    """Читать ли stdin как протокол pre-push: git отдаёт его пайпом; файл (`< f`) и подставной поток селфтеста — тоже.
    tty, сокет (запуск из Bash агента), /dev/null-устройство — не git: не читать (13.11 T-121/3: `prepush_check.py` из
    скрипта проверок ждал stdin-сокет 40 мин и держал слот heavy-slot)."""
    if stdin is None:
        return False
    try:
        mode = os.fstat(stdin.fileno()).st_mode
    except (AttributeError, OSError, ValueError, io.UnsupportedOperation):
        return True                       # поток без дескриптора (io.StringIO селфтеста) — читать
    return stat.S_ISFIFO(mode) or stat.S_ISREG(mode)


def from_git_hook(argv: list) -> bool:
    """Зовёт ли нас git pre-push. Git всегда даёт хуку два аргумента — имя remote и его url (и протокол в stdin); ручной запуск —
    `--stdin-refs`. Без этого stdin не читаем: через `r`/ssh он — пайп, неотличимый от пайпа git, и чтение висело навсегда
    (24.11 два раза за час, T-20261124-52)."""
    if '--stdin-refs' in argv:
        return True
    return len(argv) == 2 and not argv[0].startswith('--') and not argv[1].startswith('--')


def changed_files(root: str, argv: list, stdin) -> list:
    if '--files' in argv:
        i = argv.index('--files') + 1
        out = []
        while i < len(argv) and not argv[i].startswith('--'):
            out.append(argv[i])
            i += 1
        return out
    git = lambda *a: subprocess.run(['git', '-C', root, *a], capture_output=True, text=True).stdout.split()
    out = []
    lines = stdin.read().splitlines() if from_git_hook(argv) and hook_stdin(stdin) else []
    for ln in lines:   # протокол pre-push: <local ref> <local sha> <remote ref> <remote sha>
        p = ln.split()
        if len(p) != 4 or p[1] == ZERO:
            continue
        base = p[3] if p[3] != ZERO else (git('merge-base', p[1], 'origin/main') or [''])[0]
        out += git('diff', '--name-only', '--no-renames', f'{base}..{p[1]}') if base else git('show', '--name-only', '--no-renames', '--format=', p[1])
    if not lines:
        out = git('diff', '--name-only', '--no-renames', 'origin/main...HEAD')
    return sorted(set(out))


METKA_KONFLIKTA = re.compile(r'^(.+:\d+): leftover conflict marker$')
METKA_V_DEREVE = r'^(<{7}|={7}|>{7}|[|]{7})([[:space:]]|$)'       # те же строки, что зовёт меткой `git diff --check`


def metki_konflikta(root: str, protokol: list) -> list:
    """Метки конфликта в ДОБАВЛЕННЫХ строках того, что пушим → ['путь:строка']. 14.12 в main уехала строка «|||||||» из разрешённого слияния (otvet-33 п.3).
    Ищет сам git (`git diff --check`); из вывода берём только метки — пробелы в конце строк не наше дело. Диапазон не прочитан (удалённого sha у нас нет) —
    `git grep` меток по всему дереву пушимого. protokol — строки pre-push из stdin; пусто — ручной запуск."""
    # вывод git содержит строки файлов как есть (`diff --check` печатает «+строка», `grep` — текст): файл не в UTF-8 (cp1251, двоичный) ронял text=True с UnicodeDecodeError (Z139, 26.12) → errors='replace'
    git = lambda *a: subprocess.run(['git', '-C', root, *a], capture_output=True, text=True, encoding='utf-8', errors='replace', env=dict(os.environ, LC_ALL='C'))
    diapazony, pushi = [], [p for p in (ln.split() for ln in protokol) if len(p) == 4]
    for p in pushi:
        if p[1] == ZERO:      # удаление ветки
            continue
        base = p[3] if p[3] != ZERO else git('merge-base', p[1], 'origin/main').stdout.strip()
        diapazony.append((f'{base or "origin/main"}...{p[1]}', p[1]))
    if not pushi:
        diapazony = [('origin/main...HEAD', 'HEAD')]
    out = []
    for d, sha in diapazony:
        r = git('diff', '--check', d)
        if r.returncode in (0, 2):      # 2 — есть находки
            out += [m.group(1) for m in map(METKA_KONFLIKTA.match, r.stdout.splitlines()) if m]
            continue
        g = git('grep', '-nIE', METKA_V_DEREVE, sha)      # строки вывода — «sha:путь:строка:текст»; 1 — меток нет
        if g.returncode > 1:
            print(f'prepush: ⚠ метки конфликта не проверены ({d}): {g.stderr.strip().splitlines()[:1]}')
        out += [':'.join(ln.split(':', 3)[1:3]) for ln in g.stdout.splitlines()]
    return sorted(set(out))


def here_root() -> str:
    """Корень копии, из которой пуш (хук зовут в её корне; worktree — своя копия), иначе — копия скрипта."""
    try:
        r = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True, timeout=10)
        top = r.stdout.strip()
        if r.returncode == 0 and os.path.isfile(os.path.join(top, '.github', 'workflows', 'ci.yml')):
            return top
    except (OSError, subprocess.SubprocessError):
        pass
    return ROOT_DEFAULT


HELP = """prepush_check.py — проверка ПЕРЕД ПУШЕМ: быстрые самопроверки CI, которые касаются изменённых файлов.

ЧТО ДЕЛАЕТ. Первым делом — метки конфликта слияния в добавленных строках (`git diff --check`): нашлись — отказ с путём и строкой.
Дальше берёт список изменённых файлов, находит в .github/workflows/ci.yml команды, которые их запускают или читают (карта «путь → команда» строится из
ci.yml, не руками), и гоняет их до пуша. Всегда и первыми — conveyor_check.py, conveyor_ids.py и страж заморозки test_no_frozen_sheets_in_repo.py. При любой правке, кроме
одних доков (*.md, .memory_bank/), — ещё test_sroki.py и test_heavy_slot_oom_peaks.py обязательными (читают код целиком, 17.12 17:42; Z85). pytest-шаги сужаются до тестов, которые изменены или упоминают
изменённый файл; правка conftest.py / __init__.py тянет ВСЕ тесты их каталога и подкаталогов из pytest-шагов CI. Новый или изменённый .json правил
(какие — решает сторож выключателей) запускает rule_switch_guard.py --check. Изменённый .json тянет и проверки тех, кто берёт его
через модуль-читатель (.py, .mjs). Любой изменённый .ts/.tsx/.mts, tsconfig*.json или package.json — ОДИН `tsc --noEmit` на весь пуш (= шаг CI `pnpm typecheck`;
18.12, CI a34148049: `type: string` в e2e-спеке прошёл prepush без типов), обязательной проверкой. Изменённый .ts/.tsx/.mts/.js/.mjs/.json тянет и vitest-тесты tests/unit
(`vitest run <только они>`, обязательно): тест изменён, называет файл или тянет его цепочкой импортов (Z85, красный gate 17.12). pnpm (кроме типов и vitest), docker, playwright, pip и pytest без целей
(весь репо) — не локально: их проверяет CI. Команды идут без живой базы (docker подменён, как в CI).

ЗАПУСК.
  python3 tools/ops/prepush_check.py [ключи]            файлы — git diff origin/main...HEAD
  bash tools/ops/prepush-check.sh [ключи]               то же через venv scout (там pyyaml)
  как git pre-push хук (ссылкой из .git/hooks/pre-push): читает протокол из stdin, проверяется копия, ИЗ КОТОРОЙ пуш

КЛЮЧИ.
  --files a b c      подставной список файлов вместо git diff
  --dry              только показать, что запустил бы (проверка → за какой файл), ничего не запускать
  --budget N         потолок времени, секунд (по умолчанию 120); не успевшие проверки не стоп — их проверит CI. Обязательным (всегдашние три и vitest
                     страницы демо) — не меньше 900 с (PREPUSH_ALWAYS_BUDGET)
  --with-mnt         не прятать от проверок диски /mnt (только для разбора; в CI их нет; то же PREPUSH_WITH_MNT=1)
  --jobs N           потоков (по умолчанию 4); проверки идут от быстрых по длительности прошлых зелёных прогонов (~/.cache/remlab-prepush/state.json, PREPUSH_STATE)
  --no-memory        не пропускать проверки, зелёные с прошлого раза при тех же файлах (то же PREPUSH_NO_MEMORY=1); обязательные не пропускаются в любом случае
  --root ПАПКА       корень копии репозитория (по умолчанию — корень git текущей папки)
  --with-db          разрешить живую базу (только для разбора; в хуке перед пушем не использовать; то же PREPUSH_WITH_DB=1)
  --e2e              ПО ЖЕЛАНИЮ (в хуке не включается; Z85, решение директора 18.12): после зелёных быстрых проверок — затронутые e2e-спеки Playwright: спек изменён,
                     называет файл, тянет его импортами или ходит на адрес страницы app/…, до которой файл дотянулся (flat3d — только при правке своих файлов). Временная база
                     (docker pgvector pg17) + схема db/init + `pnpm build` + `playwright test <спеки>` как в CI (CI=1), свободные порты (E2E_PORT, TRIAL_*_E2E_PORT), через
                     heavy-slot (очередь по памяти, ≥ 3 ГБ; потолок 1800 с); база гасится всегда. Нужны docker и node_modules. Время: сборка ~80 с + спеки + ожидание очереди
  --e2e-spec a b     вместе с --e2e: гнать эти спеки, не выбирать по изменённому
  --no-metka         не принимать метку чистого прогона (то же PREPUSH_NO_METKA=1): хук гонит всё заново. Метку пишет ЧИСТЫЙ ручной полный прогон (упало 0, не успел 0,
                     без /mnt и без живой базы, дерево без правок и без неотслеживаемых файлов, коммит — потомок origin/main, HEAD и origin/main за время прогона
                     не сдвигались): «SHA коммита + SHA origin/main + отпечаток набора файлов» в ~/.cache/remlab-prepush/metki (PREPUSH_METKA_DIR), 6 ч; хук принимает её
                     только если пушится ровно этот коммит поверх ровно этого origin/main (local_sha и remote_sha протокола) и его набор файлов тот же, иначе — полный прогон
  --stdin-refs       читать протокол pre-push из stdin при ручном запуске
  --selftest         самопроверка этого скрипта на подставном репозитории (её запускает CI)
  --help, -h         эта справка

КОД ВЫХОДА. 0 — все выбранные проверки прошли, либо не успели в потолок (их проверит CI), либо проверять нечего.
            1 — какая-то проверка упала или не запустилась (например, нет pytest в python проверки): пуш остановить.
            --selftest: 0 — все проверки скрипта прошли, 1 — есть FAIL.
Подробности и история правил — в начале файла prepush_check.py.
"""


def main(argv: list) -> int:
    if '--help' in argv or '-h' in argv:
        print(HELP)
        return 0
    if '--selftest' in argv:
        return _selftest()
    root = argv[argv.index('--root') + 1] if '--root' in argv else here_root()
    if '--e2e-run' in argv:      # внутренний: сам прогон e2e, его запускает heavy-slot (см. e2e_cherez_ochered)
        return e2e_run(root, changed_files(root, argv, None))
    budget = float(argv[argv.index('--budget') + 1]) if '--budget' in argv else 120.0
    jobs = int(argv[argv.index('--jobs') + 1]) if '--jobs' in argv else 4
    memory = '--no-memory' not in argv and os.environ.get('PREPUSH_NO_MEMORY') != '1'
    protokol = sys.stdin.read() if from_git_hook(argv) and hook_stdin(sys.stdin) else ''      # stdin читается один раз на обе проверки
    metki = [] if '--dry' in argv else metki_konflikta(root, protokol.splitlines())
    if metki:
        print('prepush: остались МЕТКИ КОНФЛИКТА слияния — пуш остановить, убрать их и закоммитить:')
        for m in metki:
            print(f'  {m}')
        return 1
    changed = changed_files(root, argv, io.StringIO(protokol))
    if not changed:
        print('prepush: изменённых файлов нет — проверять нечего')
        return 0
    if protokol and '--dry' not in argv and '--no-metka' not in argv and os.environ.get('PREPUSH_NO_METKA') != '1':      # хук: этот коммит поверх этого origin/main уже прошёл полный чистый прогон
        m = metka_ok(protokol.splitlines(), changed)
        if m:
            print(f'prepush: метка чистого полного прогона {m} — повторно не гоняю (метки конфликта выше проверены; --no-metka или PREPUSH_NO_METKA=1 — гнать заново)')
            return 0
    sel = split_pytest(select(ci_units(os.path.join(root, '.github', 'workflows', 'ci.yml'), root), changed, root), jobs * 2, xdist=xdist_potokov(_python()))
    print(f'prepush: файлов {len(changed)}, проверок CI по ним {len(sel)}')
    if any(u.get('baza') for u in sel):
        print('prepush: шаги CI с живой базой (PSQL_CMD) здесь — только `bash -n` (синтаксис); схему на базе проверяют CI и `--e2e` — зелёное здесь это не заменяет')
    e2e = {}
    if '--e2e' in argv:      # по желанию: затронутые спеки Playwright (обязательным не делаем, решение директора 18.12)
        if '--e2e-spec' in argv:
            i = argv.index('--e2e-spec') + 1
            while i < len(argv) and not argv[i].startswith('--'):
                e2e[argv[i]] = ['(указан вручную)']
                i += 1
        else:
            e2e = e2e_vybor(root, changed)
        print(f"prepush: --e2e — спеков Playwright {len(e2e)}" + ('' if e2e else ' (изменённое их не касается)'))
    if '--dry' in argv:
        for u in sel:
            print(f"  {u['job']}: {u['cmd'].splitlines()[0][:120]}  ← {', '.join(u['why'])[:80]}")
        for t, w in sorted(e2e.items()):
            print(f"  e2e: {t}  ← {', '.join(w)[:80]}")
        return 0
    sys.path.insert(0, os.path.join(HERE, '..', 'scout'))
    import remlab_tmp
    nodb = '--with-db' not in argv and os.environ.get('PREPUSH_WITH_DB') != '1'
    print('prepush: без живой базы (docker подменён, как в CI)' if nodb else 'prepush: --with-db — ЖИВАЯ БАЗА ДОСТУПНА (не как в CI)')
    head0, base0 = _sha(root, 'HEAD'), _sha(root, 'origin/main')      # для метки: что именно проверяем — снято ДО прогона
    with remlab_tmp.tmpdir('prepush-') as rt:
        nomnt = '--with-mnt' not in argv and os.environ.get('PREPUSH_WITH_MNT') != '1'
        cl = {}
        rc = run_units(sel, root, budget, rt, nodb=nodb, jobs=jobs, state_path=default_state_path(), memory=memory, salt=git_salt(root), nomnt=nomnt, clean_out=cl)
    if e2e and rc == 0:      # быстрые упали — тяжёлый e2e не гоняем
        rc = e2e_cherez_ochered(root, sorted(e2e))
    elif e2e:
        print('prepush: e2e не запущен — сперва почини упавшие проверки')
    # метка — в самом конце (после e2e) и только у ручного ПОЛНОГО прогона «как в CI»: без /mnt, без живой базы, не подставной список файлов
    if rc == 0 and cl.get('clean') and not protokol and '--files' not in argv and nodb and nomnt and not from_git_hook(argv):
        metka_put(root, head0, base0, changed)
    return rc


def _selftest() -> int:
    import io
    import tempfile
    sys.path.insert(0, os.path.join(HERE, '..', 'scout'))
    import remlab_tmp
    remlab_tmp.use('prepush-check')
    bad = []
    bad_full = []      # Z165 27.12: prepush показывает только последние 15 строк упавшей проверки, а FAIL тонул среди сотни «OK» — упавшие повторяются перед итогом

    def check(cond, msg, got=None):
        line = ('OK   ' if cond else 'FAIL ') + msg + ('' if cond else f': {got!r}')
        print(line)
        if not cond:
            bad.append(msg)
            bad_full.append(line)

    # подставной репозиторий: ci.yml и скрипты, которые он запускает
    root = tempfile.mkdtemp(prefix='prepush-repo-')
    files = {
        '.github/workflows/ci.yml': """name: CI gate
on: push
jobs:
  gate:
    steps:
      - uses: actions/checkout@v4
      - run: pnpm install --frozen-lockfile
      - run: node tools/ops/reads_night.mjs --selftest   # комментарий
      - run: python3 tools/ops/fails.py --selftest
      - run: pnpm test
      - run: pnpm typecheck
  scout:
    env:
      MY_PRIORS: tools/scout/fx.json
    steps:
      - run: |
          for m in m1 m2; do
            echo "== $m"; python tools/scout/$m.py --selftest || exit 1
          done
      - run: pip install pillow && python tools/scout/tests/test_t.py
      - run: python -m pytest tools/net_takih_testov -q
      - run: python tools/scout/slow.py
  planner:
    steps:
      - run: pip install -r tools/req.txt
      - run: python -m pytest tools/pl/tests/ -q
  baza-job:
    env:
      PSQL_CMD: psql -h localhost -U remlab -d remlab -q
    steps:
      - run: bash tools/ops/db_init.sh
      - run: python tools/ops/db_obychny.py --selftest
  baza-step:
    steps:
      - run: bash tools/ops/db_init2.sh
        env:
          PSQL_CMD: psql -h localhost
      - run: python tools/ops/db_py.py
        env:
          PSQL_CMD: psql -h localhost
  baza-cmd:
    steps:
      - run: PSQL_CMD="psql -h localhost" bash tools/ops/db_init3.sh
  other:
    steps:
      - run: python -m pytest tools/pl2/test_x.py tools/pl2/test_y.py -q -p no:cacheprovider
      - run: python -m pytest tools/pl2/test_z.py::test_one -q
      - run: python -m pytest -q
""",
        'tools/req.txt': 'x\n',
        'tools/ops/db_init.sh': '# зовётся из infra/deploy.sh\n: "${PSQL_CMD:?PSQL_CMD не задан}"\neval "$PSQL_CMD" < /dev/null\n',
        'tools/ops/db_init2.sh': '# зовётся из infra/deploy.sh\n: "${PSQL_CMD:?PSQL_CMD не задан}"\neval "$PSQL_CMD" < /dev/null\n',
        'tools/ops/db_py.py': 'import os\nos.environ["PSQL_CMD"]\n',
        'tools/ops/db_init3.sh': '# зовётся с PSQL_CMD в самой команде шага\n: "${PSQL_CMD:?PSQL_CMD не задан}"\neval "$PSQL_CMD" < /dev/null\n',
        'tools/ops/db_obychny.py': 'print("базу не просит")\n',                 # обычный шаг job с PSQL_CMD: своя команда, не дубль чужого шага (иначе отбор повторов прятал бы её)
        'infra/deploy.sh': 'bash tools/ops/db_init.sh\nbash tools/ops/db_init2.sh\n',
        'tools/pl/tests/__init__.py': '',
        'tools/pl/tests/test_hash.py': 'FILES = {"tools/scout/rules/pt.json": "abc"}\n',          # упоминает файл правил (как эталон хеша спальни)
        'tools/pl/tests/test_other.py': 'print("ничего не читает")\n',
        'tools/pl2/test_x.py': 'import os\nP = os.path.join("rules", "pt.json")\n',                # тот же файл — из ДРУГОГО job, путь по частям
        'tools/pl2/test_y.py': 'print("y")\n',
        'tools/pl2/test_z.py': '# читает tools/scout/rules/nodeid.json\n',
        'tools/scout/rules/pt.json': '{}\n',
        'tools/scout/rules/nodeid.json': '{}\n',
        'tools/ops/reads_night.mjs': 'const sh = readFileSync(new URL("../scout/night.sh", import.meta.url));\nprocess.exit(0);\n',
        'tools/ops/fails.py': 'import sys\nprint("сломано")\nsys.exit(3)\n',
        'tools/scout/night.sh': 'echo night\n',
        'tools/scout/m1.py': 'import os, sys\nsys.exit(0 if os.environ.get("MY_PRIORS") and os.environ.get("CI") == "true" else 4)\n',
        'tools/scout/m2.py': 'print(2)\n',
        'tools/scout/tests/test_t.py': 'import os, sys\nsys.path.insert(0, "tools/scout")\nimport m1  # noqa\nP = os.path.join("..", "web", "page.html")\n',
        'tools/scout/web/page.html': '<p>\n',
        'tools/scout/slow.py': 'import time\ntime.sleep(30)\n',
        'tools/scout/fx.json': '{}\n',
        'tools/scout/rules/only.json': '{}\n',
    }
    for p, body in files.items():
        os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
        with open(os.path.join(root, p), 'w', encoding='utf-8') as f:
            f.write(body)
    with open(os.path.join(root, 'tools/ops/reads_night.mjs'), 'a', encoding='utf-8') as f:
        f.write('// правила: rules/only.json\n')
    units = ci_units(os.path.join(root, '.github/workflows/ci.yml'), root)
    cmds = [u['cmd'] for u in units]
    check('python tools/scout/m1.py --selftest' in cmds and 'python tools/scout/m2.py --selftest' in cmds,
          'цикл `for m in …` — по команде на элемент', cmds)
    check('python tools/scout/tests/test_t.py' in cmds and not any(c.startswith('pip') for c in cmds), '`pip install … &&` срезан', cmds)
    check(all(u['slow'] for u in units if u['cmd'].startswith('pnpm')), 'pnpm — не локально', units)
    pick = lambda ch: [u['cmd'] for u in select(units, ch, root)]
    s = pick(['tools/scout/night.sh'])
    check(s == ['node tools/ops/reads_night.mjs --selftest'], 'файл, который тест читает (`../scout/night.sh`) — его тест', s)
    s = pick(['tools/scout/rules/only.json'])
    check(s == ['node tools/ops/reads_night.mjs --selftest'], 'имя файла, единственное в репо, упомянуто в тесте — его тест', s)
    s = pick(['tools/scout/web/page.html'])
    check(s == ['python tools/scout/tests/test_t.py'], 'путь по частям (`os.path.join(..., "web", "page.html")`) — его тест', s)
    s = pick(['tools/scout/m1.py'])
    check(s == ['python tools/scout/m1.py --selftest', 'python tools/scout/tests/test_t.py'],
          'модуль: сперва свой селфтест, потом тест, который его импортирует; соседний m2 — нет', s)
    s = pick(['tools/ops/fails.py', 'README.md', 'docs/a.md'])
    check(s == ['python3 tools/ops/fails.py --selftest'], 'сам скрипт проверки — его команда; чужие файлы — ничего', s)
    check(pick(['README.md', 'tools/ops/x.json']) == [], 'pnpm-шаги не выбираются (кроме типов — ниже)', pick(['README.md', 'tools/ops/x.json']))
    # типы TS (директор 18.12, CI a34148049: `type: string` в e2e/*.spec.ts, а prepush типы не гонял): любой .ts/.tsx/.mts, tsconfig*.json, package.json → ОДИН tsc на пуш
    tsc = 'node %s --noEmit' % TSC_BIN
    for ch in (['e2e/podpis-ploshchadi-klik.spec.ts'], ['app/page.tsx'], ['lib/x.mts'], ['tsconfig.json'], ['tsconfig.e2e.json'], ['package.json'], ['tests/unit/a.test.ts']):
        check(pick(ch) == [tsc], f'(+) {ch[0]} → проверка типов', pick(ch))
    s = pick(['e2e/a.spec.ts', 'app/b.tsx', 'lib/c.mts', 'tsconfig.json', 'package.json', 'README.md'])
    check(s == [tsc], 'много файлов TS за пуш — одна проверка типов, не по файлу', s)
    tu = [u for u in select(units, ['app/page.tsx'], root) if TSC_BIN in u['cmd']]
    check(len(tu) == 1 and tu[0]['obyazatelna'] and not tu[0]['slow'] and tu[0]['job'] == 'gate', 'проверка типов — обязательная (из памяти не берётся, потолок ≥ 900 с), job из ci.yml', tu)
    for ch in (['README.md'], ['tools/scout/m1.py'], ['tools/ops/x.json'], ['d.ts.md'], ['app/page.tsx.bak']):
        check(not [c for c in pick(ch) if TSC_BIN in c], f'(−) {ch[0]} — проверку типов не запускает', pick(ch))
    check(not [u for u in select([x for x in units if x['cmd'] != TS_SHAG], ['app/page.tsx'], root) if TSC_BIN in u['cmd']],
          '(−) в ci.yml нет шага `pnpm typecheck` — своего правила не придумываем')
    # карта pytest (T-20261127-175): файл правил, упомянутый тестами в РАЗНЫХ job, → каждый такой тест, суженной командой; соседние тесты — нет
    s = pick(['tools/scout/rules/pt.json'])
    check(sorted(s) == sorted(['python -m pytest tools/pl2/test_x.py -q -p no:cacheprovider', 'python -m pytest tools/pl/tests/test_hash.py -q']),
          'файл правил упомянут тестом planner (путь целиком) и тестом другого job (путь по частям) — оба взяты, только они (test_other/test_y — нет)', s)
    s = pick(['tools/pl/tests/test_other.py'])
    check(s == ['python -m pytest tools/pl/tests/test_other.py -q'], 'изменённый сам тест — берётся он один, а не весь каталог', s)
    check(pick(['tools/scout/rules/only.json', 'README.md']) == ['node tools/ops/reads_night.mjs --selftest'], 'файл, который pytest-тесты не упоминают, их не тянет')
    s = pick(['tools/scout/rules/nodeid.json'])
    check(s == ['python -m pytest tools/pl2/test_z.py::test_one -q'], 'цель «файл::тест» — шаг как есть (не сужаем)', s)
    check(not any(u['cmd'] == 'python -m pytest -q' for u in select(units, ['tools/pl2/test_x.py'], root)), 'pytest без целей (весь репо) — не локально, CI')
    check(all(u['slow'] for u in units if u['cmd'] == 'python -m pytest tools/net_takih_testov -q'), 'pytest на несуществующий каталог — не локально, CI')
    d = select(units, ['tools/scout/rules/pt.json', 'tools/pl2/test_x.py'], root)
    check(sum('tools/pl2/test_x.py' in u['cmd'] for u in d) == 1, 'тест, взятый и прямо, и по упоминанию, — один раз', [u['cmd'] for u in d])
    # T-175/hvosty (б): conftest.py / __init__.py → ВСЕ тесты каталога и подкаталогов (из pytest-шагов CI); без них — как раньше
    both_pl = 'python -m pytest tools/pl/tests/test_hash.py tools/pl/tests/test_other.py -q'
    for f in ('tools/pl/tests/conftest.py', 'tools/pl/tests/__init__.py'):
        s = pick([f])
        check(s == [both_pl], f'правка {f.rsplit("/", 1)[1]} — все тесты его каталога (не только упоминающие), одной суженной командой', s)
    check(pick(['tools/pl/tests/helper.py']) == [], 'без conftest/__init__: соседний вспомогательный файл, которого тесты не упоминают, — ничего (как раньше)')
    s = pick(['tools/pl2/conftest.py'])
    check(sorted(s) == sorted(['python -m pytest tools/pl2/test_x.py tools/pl2/test_y.py -q -p no:cacheprovider', 'python -m pytest tools/pl2/test_z.py::test_one -q']),
          'conftest каталога тянет все его тесты, в т.ч. шаг «файл::тест» (как есть); тесты planner (tools/pl) — нет', s)
    s = pick(['tools/conftest.py'])
    check(sorted(s) == sorted([both_pl, 'python -m pytest tools/pl2/test_x.py tools/pl2/test_y.py -q -p no:cacheprovider', 'python -m pytest tools/pl2/test_z.py::test_one -q']),
          'conftest родительского каталога действует на подкаталоги — тесты обоих', s)
    check(len(pick(['conftest.py'])) == 3, 'корневой conftest — тесты всех pytest-шагов CI', pick(['conftest.py']))
    s = pick(['tools/scout/conftest.py'])
    check(not any('pytest' in c for c in s), 'conftest каталога, где CI не гоняет pytest, чужие тесты не тянет', s)
    s = pick(['tools/pl/tests/conftest.py', 'tools/pl/tests/test_hash.py'])
    check(s == [both_pl], 'conftest + изменённый тест — тесты каталога один раз', s)
    # (в) --help: код 0 и непустая справка с разделами; не запускает проверки и не лезёт в git/stdin
    hp = subprocess.run([sys.executable, os.path.abspath(__file__), '--help'], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, cwd=root)
    check(hp.returncode == 0 and hp.stdout.strip() and all(w in hp.stdout for w in ('ЧТО ДЕЛАЕТ', 'КЛЮЧИ', 'КОД ВЫХОДА', '--files', '--dry', '--budget', '--selftest', '--e2e', '--e2e-spec')),
          '--help: код 0, непустая справка (что проверяет, ключи, коды выхода)', (hp.returncode, hp.stdout[:80], hp.stderr[-200:]))
    check(subprocess.run([sys.executable, os.path.abspath(__file__), '-h'], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, cwd=root).returncode == 0,
          '-h — то же')
    # запуск: env job, код выхода, потолок времени
    rt = tempfile.mkdtemp(prefix='prepush-rt-')
    buf = io.StringIO()
    rc = run_units(select(units, ['tools/scout/m1.py'], root), root, 60, rt, py=sys.executable, out=buf)
    check(rc == 0 and 'упало 0' in buf.getvalue(), 'env job (MY_PRIORS) и CI=true доходят до проверки — код 0', buf.getvalue())
    buf = io.StringIO()
    rc = run_units(select(units, ['tools/ops/fails.py', 'tools/scout/night.sh'], root), root, 60, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'FAIL' in buf.getvalue() and 'сломано' in buf.getvalue() and 'ПУШ ОСТАНОВЛЕН' in buf.getvalue(),
          'упавшая проверка — код 1, её вывод и «ПУШ ОСТАНОВЛЕН»', buf.getvalue())
    buf = io.StringIO()
    t = time.time()
    rc = run_units(select(units, ['tools/scout/slow.py'], root), root, 3, rt, py=sys.executable, out=buf)
    check(rc == 0 and 'не успел в 3 с' in buf.getvalue() and time.time() - t < 15,
          'потолок времени: долгую проверку обрываем, «не успел» — не стоп (её проверит CI)', (rc, buf.getvalue()))
    buf = io.StringIO()      # Z122: код 75 — нужного инструмента нет (pyright_changed.py без pyright): «НЕ ЗАПУЩЕНА», считается «не успел», не «ok» и не стоп
    u75 = {'job': 'x', 'cmd': "bash -c 'echo нет pyright; exit 75'", 'env': {}, 'paths': [], 'slow': False, 'why': ['pyright']}
    rc = run_units([u75], root, 60, rt, py=sys.executable, out=buf)
    check(rc == 0 and 'НЕ ЗАПУЩЕНА' in buf.getvalue() and 'нет pyright' in buf.getvalue() and 'не успел 1' in buf.getvalue() and 'ok  ' not in buf.getvalue(),
          'код 75 проверки: «НЕ ЗАПУЩЕНА», в итоге «не успел 1» (не зелёная, не стоп)', (rc, buf.getvalue()))
    buf = io.StringIO()
    rc = run_units([dict(u75, always=True)], root, 60, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'НЕ ЗАПУЩЕНА' in buf.getvalue() and 'FAIL не успел' in buf.getvalue(), 'код 75 у обязательной («всегда») проверки — стоп, как «не успела»', (rc, buf.getvalue()))
    # шаги CI с живой базой (24.12: правка deploy-remote.sh → `bash tools/apply-db-init.sh` без PSQL_CMD → «FAIL … PSQL_CMD не задан», дыра prepush)
    nb = {k: v for k, v in os.environ.items() if k != BAZA_ENV}
    check(subprocess.run(['bash', os.path.join(root, 'tools/ops/db_init.sh')], env=nb, capture_output=True).returncode != 0,
          'база: подставной скрипт без PSQL_CMD и вправду падает (проба настоящая: прежняя команда была бы красной)')
    check('bash -n tools/ops/db_init.sh' in cmds and 'bash -n tools/ops/db_init2.sh' in cmds and 'bash tools/ops/db_init.sh' not in cmds and 'bash tools/ops/db_init2.sh' not in cmds,
          'база: `bash x.sh` с PSQL_CMD (в env job и в env шага) → `bash -n x.sh`, не запуск без базы', cmds)
    bu = {u['cmd']: u for u in units if u.get('baza')}
    v_komande = 'PSQL_CMD="psql -h localhost" bash tools/ops/db_init3.sh'
    check(set(bu) == {'bash -n tools/ops/db_init.sh', 'bash -n tools/ops/db_init2.sh', 'python tools/ops/db_py.py', v_komande} and not bu['bash -n tools/ops/db_init.sh']['slow']
          and bu['python tools/ops/db_py.py']['slow'] and bu[v_komande]['slow'],
          'база: скрипт — локальный `bash -n`; прочая команда с PSQL_CMD (в env шага или в самой команде) — «медленная» (CI), как docker/pnpm', sorted(bu))
    ob = [u for u in units if u['cmd'] == 'python tools/ops/db_obychny.py --selftest']
    check(len(ob) == 1 and not ob[0].get('baza') and not ob[0]['slow'],
          '(−) база: в job с PSQL_CMD обычный шаг (не `bash x.sh`, своя команда) базу не просит и идёт локально — прежнее поведение', ob)
    s = pick(['tools/ops/db_obychny.py'])
    check(s == ['python tools/ops/db_obychny.py --selftest'], '(−) база: правка обычного скрипта job с PSQL_CMD — prepush его гонит, как раньше', s)
    s = pick(['infra/deploy.sh'])
    check(s == ['bash -n tools/ops/db_init.sh', 'bash -n tools/ops/db_init2.sh'], 'база: правка скрипта, который зовёт db_init.sh → его `bash -n`, не запуск', s)
    s = pick(['tools/ops/db_py.py'])
    check(s == [], 'база: правка скрипта с PSQL_CMD в «медленной» проверке — prepush её не гонит (CI)', s)
    buf = io.StringIO()
    rc = run_units(select(units, ['infra/deploy.sh'], root), root, 30, rt, py=sys.executable, out=buf)
    check(rc == 0 and 'PSQL_CMD' not in buf.getvalue() and 'bash -n tools/ops/db_init.sh' in buf.getvalue(), 'база: прогон — зелёный, `bash -n` назван в выводе, без «PSQL_CMD не задан»', (rc, buf.getvalue()))
    sloman = os.path.join(root, 'tools/ops/db_init.sh')
    with open(sloman, 'a', encoding='utf-8') as f:
        f.write('if then\n')
    buf = io.StringIO()
    rc = run_units(select(units, ['tools/ops/db_init.sh'], root), root, 30, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'FAIL' in buf.getvalue(), '(−) база: сломанный синтаксис скрипта — `bash -n` красный, не «зелёный молча»', (rc, buf.getvalue()))
    with open(sloman, 'w', encoding='utf-8') as f:
        f.write('# зовётся из infra/deploy.sh\n: "${PSQL_CMD:?PSQL_CMD не задан}"\neval "$PSQL_CMD" < /dev/null\n')
    # протокол pre-push и --files
    check(changed_files(root, ['--files', 'a.py', 'b/c.sh', '--dry'], None) == ['a.py', 'b/c.sh'], '--files — подставной список')
    # протокол pre-push (stdin) на этом репо: коммит HEAD против его родителя — файлы того коммита
    head = subprocess.run(['git', '-C', ROOT_DEFAULT, 'rev-parse', 'HEAD', 'HEAD~1'], capture_output=True, text=True).stdout.split()
    if len(head) == 2:
        want = sorted(subprocess.run(['git', '-C', ROOT_DEFAULT, 'diff', '--name-only', '--no-renames', head[1], head[0]],
                                     capture_output=True, text=True).stdout.split())
        got = changed_files(ROOT_DEFAULT, ['origin', 'git@example.invalid:r.git'], io.StringIO(f'refs/heads/x {head[0]} refs/heads/main {head[1]}\n'))
        check(got == want, 'pre-push stdin: файлы от удалённого sha до локального', (got, want))
        got = changed_files(ROOT_DEFAULT, ['--stdin-refs'], io.StringIO(f'refs/heads/x {ZERO} refs/heads/main {head[1]}\n'))
        check(got == [], 'pre-push stdin: удаление ветки — проверять нечего', got)
        # без признака хука (ручной запуск, `r`) протокол из stdin НЕ читается: берётся diff origin/main...HEAD, как при пустом stdin
        manual = changed_files(ROOT_DEFAULT, [], io.StringIO(f'refs/heads/x {head[0]} refs/heads/main {head[1]}\n'))
        want_manual = sorted(set(subprocess.run(['git', '-C', ROOT_DEFAULT, 'diff', '--name-only', '--no-renames', 'origin/main...HEAD'],
                                                capture_output=True, text=True).stdout.split()))
        check(manual == want_manual, 'ручной запуск без аргументов git — stdin не читаем (diff origin/main...HEAD)', (manual, want_manual))
    check(from_git_hook(['origin', 'git@x:r.git']) and from_git_hook(['--stdin-refs']) and from_git_hook(['--budget', '5', '--stdin-refs']),
          'признак хука: remote+url от git или --stdin-refs')
    check(not from_git_hook([]) and not from_git_hook(['--budget', '5']) and not from_git_hook(['--files', 'a.py', 'b.py'])
          and not from_git_hook(['--root', '/x']), 'ручной запуск (в т.ч. через `r`) — не хук')
    # живой пайп, в который никто не пишет и не закрывает (как ssh/`r`): без признака хука процесс завершается, а не висит
    with tempfile.TemporaryFile('w+') as so:
        proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--dry', '--root', ROOT_DEFAULT],
                                stdin=subprocess.PIPE, stdout=so, stderr=subprocess.STDOUT, text=True)   # stdin открыт и молчит
        try:
            rc = proc.wait(timeout=180)     # было 60 с: `--dry` по diff ветки с rules-json на загруженной машине (load ~70) идёт 66–154 с — красный флак, не зависание (T-20261210-p-kovry, решение директора 10.12)
            check(rc == 0, 'открытый молчащий пайп stdin без признака хука — не виснем', rc)
        except subprocess.TimeoutExpired:
            check(False, 'открытый молчащий пайп stdin без признака хука — ВИСИТ (>180 с)')
        finally:
            proc.stdin.close()      # отпускаем (старый код тут дочитал бы до EOF и вышел) — без kill
            proc.wait(timeout=120)
    # stdin не от git (сокет, как у Bash агента; tty; /dev/null) — не читаем, иначе висим вечно (13.11, 40 мин в слоте)
    import socket
    a, b = socket.socketpair()
    try:
        with a.makefile('r') as sf:
            check(not hook_stdin(sf), 'stdin-сокет (запуск из Bash агента) — не протокол git, не читаем')
    finally:
        a.close(); b.close()
    with open(os.devnull) as dn:
        check(not hook_stdin(dn), 'stdin /dev/null — не читаем')
    r, w = os.pipe()
    with os.fdopen(r) as rf, os.fdopen(w, 'w') as wf:
        check(hook_stdin(rf), 'stdin-пайп (так зовёт git pre-push) — читаем')
    check(hook_stdin(io.StringIO('x')), 'подставной поток — читаем')
    # настоящий ci.yml: регресс 07.11 ловится
    real = ci_units(os.path.join(ROOT_DEFAULT, '.github', 'workflows', 'ci.yml'), ROOT_DEFAULT)
    for f in ('tools/scout/refresh_daily.sh', 'tools/scout/rules/demo-realistic.json'):
        s = [u['cmd'] for u in select(real, [f], ROOT_DEFAULT)]
        check('node tools/ops/demo-realistic.mjs --selftest' in s, f'настоящий ci.yml: правка {f} запускает demo-realistic --selftest (07.11)', s)
    s = [u['cmd'] for u in select(real, ['tools/scout/bank_run.py'], ROOT_DEFAULT)]
    check('python tools/scout/bank_run.py --selftest' in s, 'настоящий ci.yml: модуль из цикла scout-selftest — свой селфтест', s[:5])
    s = [u['cmd'] for u in select(real, ['tools/scout/flat215-demo/index.html'], ROOT_DEFAULT)]
    check('python tools/scout/tests/test_img_fallback.py' in s, 'настоящий ci.yml: правка страницы демо запускает test_img_fallback (07.11, 6f2395bc)', s)
    check(any(VITEST_BIN in x and 'tests/unit/stranica-3d-sotni.test.ts' in x and 'tests/unit/demo-cams.test.ts' in x for x in s),
          'настоящий ci.yml: правка страницы демо запускает читающие её vitest (13.12, stranica-3d-sotni)', [x[:100] for x in s])
    s = [u['cmd'] for u in select(real, ['tools/floorplan/etazhi/steny_core.py'], ROOT_DEFAULT)]
    check(any(x.startswith('python -m pytest tests/floorplan/test_sboi_try.py') for x in s),
          'настоящий ci.yml: правка любого файла tools/floorplan/** запускает набор сбоев /try test_sboi_try (T-20261206-17)', s[:8])
    s = [u['cmd'] for u in select(real, ['README.md'], ROOT_DEFAULT)]
    check(not any('test_sboi_try' in x for x in s), '(−) правка вне tools/floorplan набор сбоев не тянет', s[:8])
    check(not any('test_sroki' in x or 'test_heavy_slot_oom_peaks' in x for x in s), '(−) правка одних доков стражи кода целиком не тянет (Z85)', s[:8])
    su = select(real, ['tools/floorplan/etazhi/steny_core.py'], ROOT_DEFAULT)
    ap = [u for u in su if u.get('obyazatelna') and u.get('pytest') and u['pytest']['tests'][0] in ALWAYS_PYTEST]
    check(sorted(u['pytest']['tests'][0] for u in ap) == sorted(ALWAYS_PYTEST) and all(x.startswith('python -m pytest tools/ops/tests/test_') for x in (u['cmd'] for u in ap)),
          'настоящий ci.yml: правка любого кода тянет test_sroki и test_heavy_slot_oom_peaks обязательными (17.12 17:42, Z85)', [u['cmd'] for u in su][:8])
    # 22.12 (красный CI main b3c89dbd1): стражи, сканирующие весь репозиторий, идут при ЛЮБОЙ правке в tools/ops/, caddy/, infra/server/ — даже если не называют файл
    for f in ('tools/ops/rem-lab-matrix-check.py', 'caddy/Caddyfile.rem-lab', 'infra/server/hardening/ssh-keys/PUTI.md'):
        su = select(real, [f], ROOT_DEFAULT)
        got = sorted(t for t in REPO_SCAN_TESTS if any(u['cmd'].startswith('python -m pytest ' + t + ' ') for u in su))   # файл, названный правкой, тянется и обычным отбором — главное, что идёт
        check(got == sorted(REPO_SCAN_TESTS), f'настоящий ci.yml: правка {f} тянет стражей всего репозитория (22.12, опись путей Б3)', [u['cmd'][:70] for u in su][:10])
    su = select(real, ['tools/ops/rem-lab-matrix-check.py'], ROOT_DEFAULT)
    check(all(u.get('obyazatelna') for u in su if u['cmd'].startswith('python -m pytest tools/ops/tests/test_ssh_keys.py ')) and any(u['cmd'].startswith('python -m pytest tools/ops/tests/test_ssh_keys.py ') for u in su),
          'страж описи путей test_ssh_keys при правке кода в tools/ops — обязательный (не просто упомянутый)', [u['cmd'][:60] for u in su][:10])
    s = [u['cmd'] for u in select(real, ['tools/floorplan/etazhi/steny_core.py'], ROOT_DEFAULT)]
    check(not any('test_ssh_keys' in x for x in s), '(−) правка вне tools/ops/, caddy/, infra/server/ стражей всего репозитория не тянет', s[:8])
    # 23.12 (41dbc5f41): страж покрытия тестов идёт и при правке ci.yml, vitest.config.ts и теста вне tools/ops (в том числе нового — его файл страж не называет)
    for f in ('.github/workflows/ci.yml', 'vitest.config.ts', 'tests/floorplan/test_novyj_proba_pokrytiya.py', 'tools/scout/tests/test_novyj_proba_pokrytiya.py',
              'tests/unit/novyj-proba-pokrytiya.test.ts'):
        su = select(real, [f], ROOT_DEFAULT)      # отдельной командой или в общей с другими упомянувшими (ci.yml) — главное, что идёт
        check(any(POKRYTIE_TEST in ((u.get('pytest') or {}).get('tests') or []) for u in su), f'настоящий ci.yml: правка {f} тянет страж покрытия тестов (23.12, 41dbc5f41)',
              [u['cmd'][:70] for u in su][:10])
    for f in ('tools/floorplan/etazhi/steny_core.py', 'tests/floorplan/conftest.py'):
        su = select(real, [f], ROOT_DEFAULT)
        check(not any(POKRYTIE_TEST in ((u.get('pytest') or {}).get('tests') or []) for u in su), f'(−) правка {f} (не тест, не ci.yml) страж покрытия тестов не тянет',
              [u['cmd'][:70] for u in su][:8])
    # 23.12 (красный CI main e0d58e0aa): страж кода директора test_ad2_g_otkat идёт при ЛЮБОЙ правке под tools/direktor/ — даже если файл он не называет; остальное — не тянет
    for f in ('tools/direktor/ad2/budilnik.py', 'tools/direktor/bin/push-direktora.sh', 'tools/direktor/ad2/novyj_modul_proba.py'):
        su = select(real, [f], ROOT_DEFAULT)
        got = [u for u in su if u['cmd'].startswith('python -m pytest tools/ops/tests/test_ad2_g_otkat.py ')]
        check(len(got) == 1 and got[0].get('obyazatelna'), f'настоящий ci.yml: правка {f} тянет test_ad2_g_otkat обязательным (23.12, красный CI main e0d58e0aa)', [u['cmd'][:70] for u in su][:10])
    for f in ('tools/floorplan/etazhi/steny_core.py', 'tools/ops/rem-lab-matrix-check.py', 'README.md'):
        s = [u['cmd'] for u in select(real, [f], ROOT_DEFAULT)]
        check(not any('test_ad2_g_otkat' in x for x in s), f'(−) правка {f} вне tools/direktor/ test_ad2_g_otkat не тянет', s[:8])
    # 27.12 (красный CI main c37065975): образ запасного рендера — test_draft_image_rules.py берётся при правке любого tools/scout/*.py и Dockerfile* образа, хотя файл-новичок он не называет
    for f in ('tools/scout/mesh_render.py', 'tools/scout/glb_teksturi.py', 'tools/scout/novyj_modul_proba.py', 'infra/draft/Dockerfile', 'infra/draft/Dockerfile.dockerignore',
              'infra/server/Dockerfile.proba', 'services/planner-solver/planner/geometry.py'):
        s = [u['cmd'] for u in select(real, [f], ROOT_DEFAULT)]
        check(any('python tools/scout/tests/test_draft_image_rules.py' in x for x in s), f'настоящий ci.yml: правка {f} тянет test_draft_image_rules (27.12, красный main c37065975)', s[:8])
    for f in ('tools/scout/konveyer/shag_put.py', 'tools/scout/tests/test_glb_teksturi.py', 'tools/ops/prepush_check.py', 'README.md', 'infra/draft/README.md.proba'):
        s = [u['cmd'] for u in select(real, [f], ROOT_DEFAULT)]
        check(not any('test_draft_image_rules' in x for x in s), f'(−) правка {f} вне tools/scout/*.py и Dockerfile* образа test_draft_image_rules не тянет', s[:8])
    # список ведётся по признаку: тест в tools/ops/tests со сканом настоящего репозитория обязан быть в REPO_SCAN_TESTS (иначе новый страж молча выпадет из prepush)
    tdir = os.path.join(ROOT_DEFAULT, 'tools/ops/tests')
    skan = sorted('tools/ops/tests/' + n for n in os.listdir(tdir) if n.startswith('test_') and n.endswith('.py')
                  and REPO_SCAN_SIGN.search(open(os.path.join(tdir, n), encoding='utf-8', errors='replace').read()))
    check(skan == sorted(REPO_SCAN_TESTS), 'тесты со сканом всего репозитория (по признаку REPO_SCAN_SIGN) = REPO_SCAN_TESTS — новый страж добавить в список', [x for x in skan if x not in REPO_SCAN_TESTS] + ['нет в дереве: ' + x for x in REPO_SCAN_TESTS if x not in skan])
    tfiles = ['lib/a.ts', 'lib/b.ts', 'lib/deep/c.ts', 'lib/solo.ts', 'app/api/x/route.ts', 'data/r.json', 'tests/unit/t_a.test.ts', 'tests/unit/t_c.test.ts', 'tests/unit/t_n.test.ts', 'tests/unit/t_r.test.ts']
    tsrc = {'lib/a.ts': 'import { b } from "./b";', 'lib/b.ts': 'import c from "./deep/c.js";', 'lib/deep/c.ts': 'export const c = 1;', 'lib/solo.ts': 'export {}',
            'app/api/x/route.ts': 'import { a } from "@/lib/a";', 'data/r.json': '{}',
            'tests/unit/t_a.test.ts': 'import { a } from "@/lib/a"; vi.mock("../../lib/b");', 'tests/unit/t_c.test.ts': 'import("@/app/api/x/route");',
            'tests/unit/t_n.test.ts': 'import x from "node:fs"; import y from "vitest";', 'tests/unit/t_r.test.ts': 'readFileSync("data/r.json")'}
    tt = ts_testy(['lib/deep/c.ts'], tfiles, lambda p: tsrc.get(p, ''), lambda f: True)
    check(sorted(tt) == ['tests/unit/t_a.test.ts', 'tests/unit/t_c.test.ts'], 'vitest по изменённому коду: тест берётся по цепочке импортов (c ← b ← a ← тест; c ← … ← route ← тест, «.js» → .ts)', tt)
    check(ts_testy(['lib/solo.ts'], tfiles, lambda p: tsrc.get(p, ''), lambda f: True) == {}, '(−) файл, который тесты не тянут, тестов не берёт', None)
    check(sorted(ts_testy(['data/r.json'], tfiles, lambda p: tsrc.get(p, ''), lambda f: True)) == ['tests/unit/t_r.test.ts'], 'тест, читающий файл по пути, берётся по упоминанию', None)
    check(sorted(ts_testy(['tests/unit/t_n.test.ts'], tfiles, lambda p: tsrc.get(p, ''), lambda f: True)) == ['tests/unit/t_n.test.ts'], 'изменённый тест берётся сам', None)
    check(ts_testy(['README.md', 'tools/x.py'], tfiles, lambda p: tsrc.get(p, ''), lambda f: True) == {}, '(−) не TS/JS/JSON — vitest не нужен', None)
    efiles = ['e2e/a.spec.ts', 'e2e/b.spec.ts', 'e2e/c.spec.ts', 'e2e/flat3d.spec.ts', 'e2e/helper.ts', 'app/try/page.tsx', 'components/Card.tsx', 'demo/index.html', 'lib/z.ts']
    esrc = {'e2e/a.spec.ts': 'import { h } from "./helper";', 'e2e/b.spec.ts': 'await page.goto(`${BASE}/try`);', 'e2e/c.spec.ts': 'readFileSync("demo/index.html")',
            'e2e/flat3d.spec.ts': 'await page.goto("/try");', 'e2e/helper.ts': 'export const h = 1;', 'app/try/page.tsx': 'import { Card } from "@/components/Card";',
            'components/Card.tsx': 'export const Card = 1;', 'demo/index.html': '<html>', 'lib/z.ts': 'export {}'}
    es = lambda ch: e2e_specy(ch, efiles, lambda p: esrc.get(p, ''), lambda f: True)
    check(sorted(es(['e2e/helper.ts'])) == ['e2e/a.spec.ts'], 'e2e: спек берётся по цепочке импортов (helper ← a.spec)', es(['e2e/helper.ts']))
    check(sorted(es(['components/Card.tsx'])) == ['e2e/b.spec.ts'], 'e2e: правка компонента → страница app/try → спек, который ходит на /try (flat3d не берётся без своих файлов)', es(['components/Card.tsx']))
    check(sorted(es(['demo/index.html'])) == ['e2e/c.spec.ts'], 'e2e: спек, читающий .html по пути, берётся по упоминанию', es(['demo/index.html']))
    check(sorted(es(['e2e/flat3d.spec.ts'])) == ['e2e/flat3d.spec.ts'], 'e2e: flat3d берётся, когда изменён сам', es(['e2e/flat3d.spec.ts']))
    check(es(['lib/z.ts']) == {} and es(['tools/x.py', 'README.md']) == {}, '(−) e2e: файл, до которого спеки не дотягиваются, и не-веб-файлы спеков не берут', None)
    check([marshrut_app(p) for p in ('app/try/[id]/page.tsx', 'app/(g)/shop/layout.tsx', 'app/api/x/route.ts', 'app/page.tsx', 'app/try/util.ts', 'lib/a.ts')] == ['/try', '/shop', '/api/x', None, None, None],
          'e2e: маршрут страницы из пути app/ (динамические и групповые сегменты не в счёт; корень не берётся)', None)
    pe = e2e_env(55001, [4000, 4001, 4002, 4003])
    check(pe['CI'] == '1' and pe['E2E_PORT'] == '4000' and pe['TRIAL_DORABOTKA_E2E_PORT'] == '4003' and pe['TEST_DATABASE_URL'].endswith(':55001/remlab'), 'e2e: окружение как в CI, порты свои', pe)
    check(e2e_shell(['e2e/b.spec.ts', "e2e/a b.spec.ts"]) == "pnpm build && pnpm exec playwright test 'e2e/a b.spec.ts' e2e/b.spec.ts" and svobodnyj_port() > 0, 'e2e: команда — сборка и playwright по спекам (с экранированием)', e2e_shell(['e2e/b.spec.ts']))
    su2 = select(real, ['tools/ops/tests/test_sroki.py'], ROOT_DEFAULT)
    check(sum('test_sroki.py' in u['cmd'] for u in su2) == 1, '(−) test_sroki, уже взятый по изменению, второй раз не добавляется', [u['cmd'] for u in su2][:6])
    s = [u['cmd'] for u in select(real, ['README.md'], ROOT_DEFAULT)]
    check(s[:len(ALWAYS)] == list(ALWAYS), 'настоящий ci.yml: реестр конвейера и линт особых случаев — при любой правке и первыми (T-20261112-121)', s[:3])
    check('python tools/floorplan/etazhi/test_no_frozen_sheets_in_repo.py' in s[:len(ALWAYS)],
          'настоящий ci.yml: страж заморозки — при любой правке (README.md), как conveyor_check «всегда» (T-try-etazhi-0, 28.11)', s[:4])
    # настоящий ci.yml (27.11, CI main 36fbcb001 красный): файл правил спальни, упомянутый тестом planner-solver (эталонный хеш), → этот тест; другие правила — свои тесты
    s = [u['cmd'] for u in select(real, ['tools/scout/rules/bedroom-composition.json'], ROOT_DEFAULT)]
    check(any('-m pytest' in c and 'services/planner-solver/tests/test_bedroom_single_narrow.py' in c for c in s),
          'настоящий ci.yml: правка tools/scout/rules/bedroom-composition.json берёт тест planner-solver test_bedroom_single_narrow (27.11)', s[:6])
    s = [u['cmd'] for u in select(real, ['services/planner-solver/tests/test_beam.py'], ROOT_DEFAULT)]
    check(s[len(ALWAYS):len(ALWAYS) + 1] == ['python -m pytest services/planner-solver/tests/test_beam.py -q'],
          'настоящий ci.yml: правка теста planner — берётся один этот тест (не все ~сотня)', s[:4])
    # запуск pytest-шага: сломанный тест → код 1 и причина; нет pytest в python проверки → строка «НЕ ЗАПУЩЕНА», не «упало» и не тишина
    fake_ok = os.path.join(rt, 'fakepy-nopytest')
    fake_bad = os.path.join(rt, 'fakepy-pytest-red')
    with open(fake_ok, 'w', encoding='utf-8') as f:
        f.write('#!/bin/sh\n[ "$1" = "-c" ] && exit 1\nexit 0\n')
    with open(fake_bad, 'w', encoding='utf-8') as f:
        f.write('#!/bin/sh\n[ "$1" = "-c" ] && exit 0\necho "fake pytest: 1 failed"\nexit 1\n')
    os.chmod(fake_ok, 0o755)
    os.chmod(fake_bad, 0o755)
    pt_sel = select(units, ['tools/scout/rules/pt.json'], root)
    buf = io.StringIO()
    rc = run_units(pt_sel, root, 60, rt, py=fake_bad, out=buf)
    check(rc == 1 and 'fake pytest: 1 failed' in buf.getvalue() and 'ПУШ ОСТАНОВЛЕН' in buf.getvalue(), 'pytest-тест упал — код 1, вывод и «ПУШ ОСТАНОВЛЕН»', (rc, buf.getvalue()))
    buf = io.StringIO()
    rc = run_units(pt_sel, root, 60, rt, py=fake_ok, out=buf)
    check(rc == 1 and 'FAIL НЕ ЗАПУЩЕНА' in buf.getvalue() and 'нет pytest' in buf.getvalue() and 'НЕ ЗАПУЩЕНО 2' in buf.getvalue()
          and 'ПУШ ОСТАНОВЛЕН' in buf.getvalue(),
          'нет pytest в python проверки — СТОП: код 1, строка «НЕ ЗАПУЩЕНА» с причиной и счётчик, «ПУШ ОСТАНОВЛЕН» (не тишина, не «0 находок»)', (rc, buf.getvalue()))
    rc = run_units(select(units, ['tools/scout/m2.py'], root), root, 60, rt, py=fake_ok, out=io.StringIO())
    check(rc == 0, 'нет pytest, но pytest-шагов в выборке нет — не стоп (python без pytest не мешает остальным проверкам)', rc)
    fake5 = os.path.join(rt, 'fakepy-pytest-pusto')
    with open(fake5, 'w', encoding='utf-8') as f:
        f.write('#!/bin/sh\n[ "$1" = "-c" ] && exit 0\necho "no tests ran"\nexit 5\n')
    os.chmod(fake5, 0o755)
    for imya, body, kod, chto in (('skript_t', 'def main():\n    pass\n', 0, 'файл-скрипт без тестовых функций — не FAIL (в CI идёт вместе с папкой)'),
                                  ('test_est', 'def test_a():\n    pass\n', 1, '(−) тесты в файле есть, а pytest не нашёл — FAIL')):
        put = f'tools/scout/{imya}.py'
        with open(os.path.join(root, put), 'w', encoding='utf-8') as f:
            f.write(body)
        u5 = {'job': 'x', 'cmd': f'python -m pytest {put} -q', 'env': {}, 'paths': [put], 'slow': False, 'why': [put],
              'pytest': {'tests': [put], 'opts': ['-q'], 'nodeid': False}}
        buf = io.StringIO()
        rc = run_units([u5], root, 60, rt, py=fake5, out=buf)
        check(rc == kod, f'pytest код 5: {chto}', (rc, buf.getvalue()))
    # обязательная проверка, не успевшая в потолок, — стоп (а обычная — «проверит CI», см. выше)
    buf = io.StringIO()
    slow = dict(select(units, ['tools/scout/slow.py'], root)[0], always=True)
    rc = run_units([slow], root, 3, rt, py=sys.executable, out=buf, always_budget=3)
    check(rc == 1 and 'обязательная' in buf.getvalue(), 'обязательная проверка не успела в свой потолок — код 1', (rc, buf.getvalue()))
    # свой потолок обязательных (13.12: крюк под нагрузкой рубил conveyor_check на 120 с)
    with open(os.path.join(root, 'tools/scout/dve.py'), 'w', encoding='utf-8') as f:
        f.write('import time\ntime.sleep(3)\n')
    dve = {'job': 'x', 'cmd': 'python tools/scout/dve.py', 'env': {}, 'paths': [], 'slow': False, 'why': ['всегда']}
    for flag in ('always', 'obyazatelna'):
        buf = io.StringIO()
        rc = run_units([dict(dve, **{flag: True})], root, 2, rt, py=sys.executable, out=buf, always_budget=60)
        check(rc == 0 and 'не успел' not in buf.getvalue().split('prepush:')[0] and 'упало 0' in buf.getvalue(),
              f'{flag}: общий потолок 2 с мал, свой 60 с — проверка доделана', (rc, buf.getvalue()))
    buf = io.StringIO()
    rc = run_units([dve], root, 2, rt, py=sys.executable, out=buf, always_budget=60)
    check(rc == 0 and 'не успел в 2 с (проверит CI)' in buf.getvalue(), '(−) обычной проверке свой потолок не положен — как раньше', (rc, buf.getvalue()))
    # vitest страницы демо: все тесты, читающие изменённый файл, одной обязательной проверкой
    for p, body in (('tools/scout/flat215-demo/index.html', '<p>\n'), ('tests/unit/a.test.ts', 'readFileSync("tools/scout/flat215-demo/index.html")\n'),
                    ('tests/unit/b.test.ts', 'new URL("../../tools/scout/flat215-demo/index.html", import.meta.url)\n'), ('tests/unit/c.test.ts', 'x\n')):
        os.makedirs(os.path.dirname(os.path.join(root, p)), exist_ok=True)
        with open(os.path.join(root, p), 'w', encoding='utf-8') as f:
            f.write(body)
    vt = [u for u in select(units, ['tools/scout/flat215-demo/index.html'], root) if VITEST_BIN in u['cmd']]
    check(len(vt) == 1 and vt[0]['tests' if 'tests' in vt[0] else 'paths'] == ['tests/unit/a.test.ts', 'tests/unit/b.test.ts'] and vt[0]['obyazatelna']
          and vt[0]['job'] == 'gate', 'правка index.html демо — все читающие его vitest (путь целиком и относительный), не читающий — нет', vt)
    check(not [u for u in select(units, ['tools/scout/m1.py'], root) if VITEST_BIN in u['cmd']], '(−) правка вне папки демо vitest не запускает')
    # нет node_modules — не FAIL кода, а что сделать
    buf = io.StringIO()
    rc = run_units(vt, root, 30, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'НЕ ЗАПУЩЕНА: нет node_modules' in buf.getvalue() and 'нет node_modules)' in buf.getvalue() and 'FAIL' not in buf.getvalue(),
          'vitest без node_modules — «НЕ ЗАПУЩЕНА: нет node_modules», не FAIL кода; пуш стоит', (rc, buf.getvalue()))
    buf = io.StringIO()
    rc = run_units([u for u in select(units, ['app/page.tsx'], root) if TSC_BIN in u['cmd']], root, 30, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'НЕ ЗАПУЩЕНА: нет node_modules' in buf.getvalue() and 'FAIL' not in buf.getvalue(),
          'проверка типов без node_modules — «НЕ ЗАПУЩЕНА: нет node_modules», не FAIL кода; пуш стоит', (rc, buf.getvalue()))
    for imya, tekst in (('net_paketa', "Error [ERR_MODULE_NOT_FOUND]: Cannot find package 'yaml' imported from /x/y.mjs"),
                        ('net_svoego', "Error [ERR_MODULE_NOT_FOUND]: Cannot find module '/x/tools/ops/net.mjs' imported from /x/y.mjs")):
        with open(os.path.join(root, f'tools/scout/{imya}.py'), 'w', encoding='utf-8') as f:
            f.write(f'import sys\nprint({tekst!r})\nsys.exit(1)\n')
    u_nm = lambda n: [dict(dve, cmd=f'python tools/scout/{n}.py', why=[n])]
    buf = io.StringIO()
    rc = run_units(u_nm('net_paketa'), root, 30, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'нет node_modules — ' in buf.getvalue() and 'FAIL' not in buf.getvalue(), 'пакет не найден и node_modules нет — подсказка, не FAIL', buf.getvalue())
    buf = io.StringIO()
    rc = run_units(u_nm('net_svoego'), root, 30, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'FAIL' in buf.getvalue() and 'нет node_modules' not in buf.getvalue(), '(−) не найден свой файл — это FAIL кода', buf.getvalue())
    os.makedirs(os.path.join(root, 'node_modules'))
    buf = io.StringIO()
    rc = run_units(u_nm('net_paketa'), root, 30, rt, py=sys.executable, out=buf)
    check(rc == 1 and 'FAIL' in buf.getvalue() and 'нет node_modules' not in buf.getvalue(), '(−) node_modules есть, пакета нет — FAIL, как в CI', buf.getvalue())
    # диски /mnt проверкам не видны (там, где есть что прятать и есть bwrap; в CI GitHub /mnt пуст для нас или bwrap нет — тогда и прятать нечего)
    if bez_diskov([root, rt]):
        with open(os.path.join(root, 'tools/scout/disk.py'), 'w', encoding='utf-8') as f:
            f.write('import os, sys\nif os.listdir("/mnt"):\n    sys.exit(3)\ntry:\n    os.makedirs("/mnt/hdd/x", exist_ok=True)\nexcept PermissionError:\n    sys.exit(0)\nsys.exit(4)\n')
        buf = io.StringIO()
        rc = run_units(u_nm('disk'), root, 30, rt, py=sys.executable, out=buf)
        check(rc == 0, '/mnt пуст и только для чтения: makedirs под ним — PermissionError, как в CI', buf.getvalue())
        buf = io.StringIO()
        rc = run_units(u_nm('disk'), root, 30, rt, py=sys.executable, out=buf, nomnt=False)
        check(rc == 1, '--with-mnt: диски видны', buf.getvalue())
        if shutil.which('crontab'):
            with open(os.path.join(root, 'tools/scout/kron.py'), 'w', encoding='utf-8') as f:    # только чтение: настоящий crontab машины проверка не трогает
                f.write('import shutil, subprocess, sys\ncp = subprocess.run(["crontab", "-l"], capture_output=True, text=True)\n'
                        'podmena = open(shutil.which("crontab"), "rb").read(2) == b"#!"\n'
                        'sys.exit(0 if podmena and cp.returncode == 1 and "no crontab" in cp.stderr else 3)\n')
            buf = io.StringIO()
            rc = run_units(u_nm('kron'), root, 30, rt, py=sys.executable, out=buf)
            check(rc == 0, 'под bwrap `crontab -l` — «no crontab», как в CI, а не Permission denied', buf.getvalue())
            buf = io.StringIO()
            rc = run_units(u_nm('kron'), root, 30, rt, py=sys.executable, out=buf, nomnt=False)
            check(rc == 1, '(−) без песочницы — настоящий crontab машины, без подмены', buf.getvalue())
    else:
        print('OK   /mnt прятать нечем или нечего — проверка пропущена')
    # сама подмена — проверяется везде (и там, где bwrap нет): чтение отвечает «крона нет», запись отклонена
    pod = kron_kak_v_ci(rt)
    if pod:
        cp = subprocess.run([pod[1], '-l'], capture_output=True, text=True, timeout=20)
        check(cp.returncode == 1 and 'no crontab' in cp.stderr, 'подмена crontab -l: «no crontab»', cp.stderr)
        cp = subprocess.run([pod[1], '-'], input='', capture_output=True, text=True, timeout=20)
        check(cp.returncode == 1 and 'записи нет' in cp.stderr, '(−) запись через подмену отклонена', cp.stderr)
    # без живой базы (урок 757, T-20261119-111): `docker exec … remlab-devdb` в проверке → отказ, как в CI, а не молчаливый заход в базу DEV
    nd = tempfile.mkdtemp(prefix='prepush-nodb-')
    os.makedirs(os.path.join(nd, 'tools', 'scout'))
    probes = {
        'db_fail': "import subprocess, sys\nsys.exit(subprocess.run(['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab'],"
                   " stdout=subprocess.DEVNULL).returncode)\n",
        'db_swallow': "import subprocess\nsubprocess.run(['docker', 'exec', '-i', 'remlab-devdb', 'psql'], capture_output=True)\n",
        'db_idle': "import subprocess, sys\nsys.exit(subprocess.run(['docker', 'ps'], capture_output=True).returncode)\n",
    }
    for name, body in probes.items():
        with open(os.path.join(nd, 'tools', 'scout', name + '.py'), 'w', encoding='utf-8') as f:
            f.write(body)
    unit = lambda n: [{'job': 'x', 'cmd': f'python tools/scout/{n}.py', 'env': {}, 'paths': [], 'slow': False, 'why': [n]}]
    rt2 = tempfile.mkdtemp(prefix='prepush-rt2-')
    buf = io.StringIO()
    rc = run_units(unit('db_fail'), nd, 30, rt2, py=sys.executable, out=buf)
    check(rc == 1 and 'FAIL' in buf.getvalue() and 'No such container: remlab-devdb' in buf.getvalue(),
          'без базы: тест, лезущий в `docker exec … remlab-devdb`, падает — как в CI (код 1, причина в выводе)', (rc, buf.getvalue()))
    buf = io.StringIO()
    rc = run_units(unit('db_swallow'), nd, 30, rt2, py=sys.executable, out=buf)
    check(rc == 0 and '⚠' in buf.getvalue() and 'проглотил' in buf.getvalue(),
          'без базы: проверка, проглотившая отказ базы, — не стоп, но ⚠ с числом обращений (находка)', (rc, buf.getvalue()))
    buf = io.StringIO()
    rc = run_units(unit('db_idle'), nd, 30, rt2, py=sys.executable, out=buf)
    check(rc == 0 and '⚠' not in buf.getvalue(), 'без базы: `docker ps` — пусто и код 0, как у чистого раннера, без ⚠', (rc, buf.getvalue()))
    check(_first_word('set +e; python tools/scout/tests/test_mesh_photo.py > mp.log 2>&1; rc=$?\ncat mp.log') == 'python'
          and _first_word('set -x\ndocker images x') == 'docker' and _first_word('pnpm test') == 'pnpm',
          '`set +e;` в начале шага не прячет команду: test_mesh_photo из scout-orient выбирается (на 3c44566b prepush его не гонял)')
    real_units = {u['cmd'].split('\n')[0]: u for u in real}
    mp = [u for c, u in real_units.items() if 'test_mesh_photo.py' in c]
    check(mp and not mp[0]['slow'], 'настоящий ci.yml: test_mesh_photo — локальная проверка (не «медленная»)', mp)
    shim_dir = nodb_bin(rt2)
    check(os.access(os.path.join(shim_dir, 'docker'), os.X_OK) and 'PATH' not in NODB_SHIM,
          'подмена docker исполняема и лежит во временной папке прогона', shim_dir)
    # хук: GIT_* из окружения не протекают в запускаемую проверку (T-20261121-184); `env:` шага ci.yml по-прежнему доходит
    with open(os.path.join(nd, 'tools', 'scout', 'git_env.py'), 'w', encoding='utf-8') as f:
        f.write("import os, subprocess, sys, tempfile\n"
                "leak = sorted(k for k in os.environ if k.startswith('GIT_') and k != 'GIT_KEEP_ME')\n"
                "if leak or os.environ.get('GIT_KEEP_ME') != '1':\n    print('GIT_* протекли или env шага потерян:', leak, os.environ.get('GIT_KEEP_ME')); sys.exit(1)\n"
                "d = tempfile.mkdtemp(); subprocess.run(['git', 'init', '-q', d], check=True)\n"
                "top = subprocess.run(['git', '-C', d, 'rev-parse', '--git-dir'], capture_output=True, text=True).stdout.strip()\n"
                "sys.exit(0 if os.path.realpath(top if os.path.isabs(top) else os.path.join(d, top)) == os.path.realpath(os.path.join(d, '.git')) else 2)\n")
    saved = {k: os.environ.get(k) for k in ('GIT_DIR', 'GIT_INDEX_FILE', 'GIT_WORK_TREE')}
    os.environ.update(GIT_DIR=os.path.join(nd, 'decoy.git'), GIT_INDEX_FILE=os.path.join(nd, 'decoy.index'), GIT_WORK_TREE=nd)
    try:
        u_git = dict(unit('git_env')[0], env={'GIT_KEEP_ME': '1'})
        buf = io.StringIO()
        rc = run_units([u_git], nd, 30, rt2, py=sys.executable, out=buf)
        check(rc == 0, 'под хуком (GIT_DIR/GIT_INDEX_FILE/GIT_WORK_TREE в окружении) они не доходят до проверки; `git init` в временной папке — в ней самой', (rc, buf.getvalue()))
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    check(strip_git_env({'GIT_DIR': 'x', 'GIT_AUTHOR_NAME': 'a', 'PATH': 'p', 'GITHUB_ACTIONS': 't'}) == {'PATH': 'p', 'GITHUB_ACTIONS': 't'},
          'strip_git_env убирает только GIT_*, GITHUB_* остаётся')
    # страж заморозки (Fable 28.11, TRY0G4): prepush ставит ему FROZEN_LISTS_REQUIRED=1 — без списков на рабочей машине КРАСНЫЙ, не «ПРОПУЩЕНО»
    guard_cmd = 'python tools/floorplan/etazhi/test_no_frozen_sheets_in_repo.py'
    check(guard_cmd in ALWAYS and STEP_ENV.get(guard_cmd) == {'FROZEN_LISTS_REQUIRED': '1'} and set(STEP_ENV) == {guard_cmd},
          'STEP_ENV: FROZEN_LISTS_REQUIRED=1 — только стражу заморозки (он в ALWAYS)', STEP_ENV)
    os.environ.pop('FROZEN_LISTS_REQUIRED', None)
    os.makedirs(os.path.join(nd, 'tools', 'floorplan', 'etazhi'))
    with open(os.path.join(nd, 'tools', 'floorplan', 'etazhi', 'test_no_frozen_sheets_in_repo.py'), 'w', encoding='utf-8') as f:
        f.write("import os, sys\nv = os.environ.get('FROZEN_LISTS_REQUIRED')\nprint('переменная стража:', v)\nsys.exit(0 if v == '1' else 5)\n")
    with open(os.path.join(nd, 'tools', 'scout', 'env_probe.py'), 'w', encoding='utf-8') as f:
        f.write("import os, sys\nsys.exit(0 if 'FROZEN_LISTS_REQUIRED' not in os.environ else 6)\n")
    buf = io.StringIO()
    rc = run_units([{'job': 'planner', 'cmd': guard_cmd, 'env': {}, 'paths': [], 'slow': False, 'why': ['всегда'], 'always': True}], nd, 30, rt2, py=sys.executable, out=buf)
    check(rc == 0, 'страж получает переменную: шаг стража в run_units видит FROZEN_LISTS_REQUIRED=1', (rc, buf.getvalue()))
    rc = run_units(unit('env_probe'), nd, 30, rt2, py=sys.executable, out=io.StringIO())
    check(rc == 0, 'другим шагам FROZEN_LISTS_REQUIRED не ставится (только стражу)', rc)
    # ± настоящий страж: нет списков с переменной → КРАСНЫЙ; без переменной → ПРОПУЩЕНО, 0; со списками (подставные имена, не листы) и переменной → ПРОШЛИ: N
    guard = os.path.join(ROOT_DEFAULT, 'tools', 'floorplan', 'etazhi', 'test_no_frozen_sheets_in_repo.py')
    genv = {k: v for k, v in strip_git_env(os.environ).items() if not k.startswith('FROZEN_')}
    genv['GUARD_REPO'] = ROOT_DEFAULT
    missing = os.path.join(rt2, 'net-spiskov-zamorozki')

    def run_guard(**kw):
        r = subprocess.run([sys.executable, guard], cwd=ROOT_DEFAULT, env=dict(genv, **kw), capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout + r.stderr).strip()
    rc, o = run_guard(FROZEN_LISTS_DIR=missing, FROZEN_LISTS_REQUIRED='1')
    check(rc == 1 and 'СТРАЖ ЗАМОРОЗКИ КРАСНЫЙ: списков заморозки нет' in o and 'проверка не сделана' in o and 'ПРОПУЩЕНО' not in o,
          '(+) страж: нет списков и FROZEN_LISTS_REQUIRED=1 → КРАСНЫЙ, код 1', (rc, o))
    rc, o = run_guard(FROZEN_LISTS_DIR=missing)
    check(rc == 0 and 'СТРАЖ ЗАМОРОЗКИ ПРОПУЩЕНО' in o and 'КРАСНЫЙ' not in o, '(−) страж: нет списков без переменной (CI GitHub) → ПРОПУЩЕНО, код 0', (rc, o))
    fake_lists = os.path.join(rt2, 'spiski-podstavnye')
    os.makedirs(fake_lists)
    for fn, pre in (('ekzamen-99.txt', 'selftest-ek'), ('zapas-68.txt', 'selftest-zp')):
        with open(os.path.join(fake_lists, fn), 'w', encoding='utf-8') as f:
            f.write(''.join('%s-%03d\n' % (pre, i) for i in range(60)))
    rc, o = run_guard(FROZEN_LISTS_DIR=fake_lists, FROZEN_LISTS_REQUIRED='1')
    m = re.search(r'СТРАЖ ЗАМОРОЗКИ ПРОШЛИ: (\d+)', o)
    check(rc == 0 and m is not None and int(m.group(1)) > 0, '(+) страж: списки есть и FROZEN_LISTS_REQUIRED=1 → «ПРОШЛИ: N», N > 0', (rc, o[-300:]))
    # --- параллель, порядок «от быстрых», память «зелёное» (T-20261130-r1-ci-bystree, аудит 122 § 3) ---
    mm = tempfile.mkdtemp(prefix='prepush-mem-')
    os.environ['PREPUSH_STATE'] = os.path.join(mm, 'env-state.json')      # selftest не трогает настоящий ~/.cache/remlab-prepush
    os.makedirs(os.path.join(mm, 'tools', 'scout'))

    def wf(name, body):
        with open(os.path.join(mm, 'tools', 'scout', name), 'w', encoding='utf-8') as fh:
            fh.write(body)
    wf('ok_a.py', 'print("a")\n')
    wf('dep.json', '{}\n')
    wf('bad.py', 'import sys\nprint("красная")\nsys.exit(3)\n')
    for n in (1, 2, 3, 4):
        wf(f'sl{n}.py', 'import time\ntime.sleep(1)\n')
    mk = lambda n, why=None, always=False: dict({'job': 'x', 'cmd': f'python tools/scout/{n}.py', 'env': {}, 'paths': [f'tools/scout/{n}.py'], 'slow': False,
                                                'why': why or [f'tools/scout/{n}.py']}, **({'always': True} if always else {}))
    rt3 = tempfile.mkdtemp(prefix='prepush-rt3-')
    st = os.path.join(mm, 'state.json')

    def go(units, state_path=st, memory=True, budget=60, **kw):
        b = io.StringIO()
        c = run_units(units, mm, budget, rt3, py=sys.executable, out=b, state_path=state_path, memory=memory, **kw)
        return c, b.getvalue()
    ua = mk('ok_a', why=['tools/scout/dep.json'])
    rc, o = go([ua])
    check(rc == 0 and 'память' not in o and 'ok  ' in o, 'память: первый прогон — проверка запущена, в памяти ещё нет', (rc, o))
    rc, o = go([ua])
    check(rc == 0 and 'ok   память' in o and 'из памяти 1' in o,'(+) память: тот же unit без правок — пропуск «ok  память»', (rc, o))
    rc, o = go([ua], memory=False)
    check(rc == 0 and 'память' not in o, '--no-memory: зелёное с прошлого раза не пропускается', (rc, o))
    wf('dep.json', '{"x": 1}\n')
    rc, o = go([ua])
    check(rc == 0 and 'память' not in o and 'ok  ' in o, '(−) память: изменился файл из why — проверка НЕ пропущена', (rc, o))
    rc, o = go([ua])
    check('ok   память' in o, 'память: после этого прогона новый отпечаток — снова пропуск', o)
    wf('ok_a.py', 'print("a2")\n')
    rc, o = go([ua])
    check('память' not in o, '(−) память: изменился сам файл проверки (paths) — НЕ пропущена', o)
    rc, o = go([ua], salt='другой-origin-main')
    check('память' not in o, '(−) память: сдвинулся origin/main (соль) — НЕ пропущена', o)
    ub = mk('bad')
    for k in (1, 2):
        rc, o = go([ub])
        check(rc == 1 and 'FAIL' in o and 'красная' in o and 'память' not in o, f'(−) упавшая проверка не запоминается: прогон {k} — снова FAIL', (rc, o))
    rc, o = go([mk('ok_a', why=['tools/scout/dep.json'], always=True)])
    check(rc == 0 and 'память' not in o and 'ok  ' in o, '(−) ALWAYS не пропускается даже при зелёной памяти той же команды', (rc, o))
    for k in (1, 2):
        rc, o = go([dict(mk('ok_a', why=['tools/scout/dep.json']), obyazatelna=True)])
    check(rc == 0 and 'память' not in o and 'ok  ' in o, '(−) vitest страницы (obyazatelna) из памяти не берётся: читает код вне отпечатка', (rc, o))
    t = time.time()
    rc, o = go([mk(f'sl{n}') for n in (1, 2, 3, 4)])
    dt = time.time() - t
    check(rc == 0 and dt < 3.0 and sum(1 for ln in o.splitlines() if ln.startswith('ok  ')) == 4 and 'упало 0' in o,
          f'параллель: 4 проверки по ~1 с — {dt:.1f} с (< 3 с, подряд было бы ≥ 4), вывод цел', (rc, dt, o))
    rc, o = go([mk('sl1'), mk('sl2')], jobs=1, memory=False)
    check(rc == 0 and o.count('ok  ') == 2, '--jobs 1: по одной, результат тот же', (rc, o))
    # порядок от быстрых
    st2 = os.path.join(mm, 'state2.json')
    fast, slowu, unknown, alw = mk('ok_a'), mk('sl1'), mk('bad'), mk('sl2', always=True)
    save_state(st2, {unit_key(fast): {'dur': 0.1, 'fp': 'x'}, unit_key(slowu): {'dur': 50.0, 'fp': 'y'}, unit_key(alw): {'dur': 99.0, 'fp': 'z'}})
    ordered = order_units([slowu, unknown, fast, alw], load_state(st2)['units'])
    check([u['cmd'] for u in ordered] == [alw['cmd'], fast['cmd'], unknown['cmd'], slowu['cmd']],
          'порядок: ALWAYS первым, потом известная быстрая, неизвестная (как 20 с), известная медленная', [u['cmd'] for u in ordered])
    rc, o = go([slowu, fast], state_path=st2, memory=False, jobs=1)
    check(rc == 0 and o.index('ok_a.py') < o.index('sl1.py'), 'порядок в запуске: известная быстрая идёт раньше известной медленной (--jobs 1)', o)
    # повреждённое состояние
    for body in ('не json{', '[1, 2]', '{"units": 5}', ''):
        st3 = os.path.join(mm, 'state3.json')
        with open(st3, 'w', encoding='utf-8') as fh:
            fh.write(body)
        rc, o = go([ua], state_path=st3)
        check(rc == 0 and 'ok  ' in o and load_state(st3)['units'], f'повреждённое состояние ({body[:8]!r}) не роняет; файл пересоздан', (rc, o))
    rc, o = go([ua], state_path=os.path.join(mm, 'нет', 'такой', 'папки', 'state.json'))
    check(rc == 0 and 'ok  ' in o, 'состояние в несуществующей папке — создаётся, не падаем', (rc, o))
    rc, o = go([ua], state_path=None, memory=True)
    check(rc == 0 and 'память' not in o, 'без файла состояния памяти нет (как раньше)', (rc, o))
    # длинный pytest-шаг делится на части для потоков; набор файлов тот же; «файл::тест» и короткие шаги не трогаем
    big = {'job': 'x', 'cmd': 'python -m pytest a.py b.py c.py d.py e.py f.py g.py -q', 'env': {}, 'paths': [], 'slow': False, 'why': ['w'],
           'pytest': {'tests': ['a.py', 'b.py', 'c.py', 'd.py', 'e.py', 'f.py', 'g.py'], 'opts': ['-q'], 'nodeid': False}}
    sp = split_pytest([big], 4)
    got_files = sorted(t for u in sp for t in u['pytest']['tests'])
    check(len(sp) == 4 and got_files == big['pytest']['tests'] and all(u['cmd'].endswith(' -q') and u['why'] == ['w'] for u in sp)
          and all(set(u['pytest']['tests']) == set(u['paths']) for u in sp), 'split_pytest: 7 файлов → 4 команды, объединение то же, опции и why целы', [u['cmd'] for u in sp])
    short = dict(big, pytest=dict(big['pytest'], tests=['a.py', 'b.py']))
    nid = dict(big, pytest=dict(big['pytest'], nodeid=True))
    check(split_pytest([short, nid], 4) == [short, nid], '(−) split_pytest: короткий шаг и «файл::тест» не делятся')
    # отбор из папки переживает деление на части: гоняется только отобранное (13.12: вместо 8 файлов этажей крюк гонял все 173)
    sel = select(units, ['tools/scout/rules/pt.json'], root)
    chasti = split_pytest(sel, 4, min_files=1)
    zapustit = sorted(t for u in chasti if u.get('pytest') for t in u['pytest']['tests'])
    otobrano = sorted(t for u in sel if u.get('pytest') for t in u['tests'])
    check(zapustit == otobrano and 'tools/pl/tests/test_other.py' not in ' '.join(u['cmd'] for u in chasti),
          'split_pytest после отбора: команды называют только отобранные тесты, не всю папку', [u['cmd'] for u in chasti])
    # долгий тест плана (T-20261212-testy15): карта путей конвейера планов
    real2 = ci_units(os.path.join(ROOT_DEFAULT, '.github', 'workflows', 'ci.yml'), ROOT_DEFAULT)
    d = [u for u in select(real2, ['tools/floorplan/partition.py'], ROOT_DEFAULT) if u.get('pytest') and DOLGIJ_TEST in u['pytest']['tests']]
    check(d and all(u['env'].get('TRIAL_TEST_DOLGIE') == '1' for u in d), 'правка конвейера планов включает долгий тест, даже если тест файл не упоминает', [u['cmd'][:80] for u in d])
    d = [u['cmd'][:80] for u in select(real2, ['tests/floorplan/test_worker.py'], ROOT_DEFAULT) if u['env'].get('TRIAL_TEST_DOLGIE')]
    check(not d, '(−) обычная правка долгий тест не включает', d)
    # параллель по тестам (T-20261212-testy15): шаг с `-n` в ci.yml
    pt = pytest_parse('python -m pytest tests/floorplan/test_sboi_try.py -q -n auto', ROOT_DEFAULT, [])
    check(pt and pt['opts'] == ['-q', '-n', 'auto'] and pt['tests'] == ['tests/floorplan/test_sboi_try.py'], '`-n auto` — ключ с значением, не цель прогона', pt)
    fl = [u for u in ci_units(os.path.join(ROOT_DEFAULT, '.github', 'workflows', 'ci.yml'), ROOT_DEFAULT) if u['cmd'].startswith('python -m pytest tests/floorplan ')]
    with open(os.path.join(ROOT_DEFAULT, '.github', 'workflows', 'ci.yml'), encoding='utf-8') as fh:
        check(len(fl) == 1 and fl[0].get('potoki') and re.search(r'PYTEST_POTOKI: -n auto', fh.read()), 'настоящий ci.yml: шаг этажей параллельный ($PYTEST_POTOKI = -n auto)', [u['cmd'] for u in fl])
    with open(os.path.join(ROOT_DEFAULT, 'requirements-ci-floorplan.txt'), encoding='utf-8') as fh:
        check(re.search(r'^pytest-xdist\b', fh.read(), re.M), 'в зависимостях job floorplan есть pytest-xdist')
    odin = split_pytest(fl, 8, xdist=6)
    check(len(odin) == 1 and ' -n 6 ' in odin[0]['cmd'] and '$' not in odin[0]['cmd'] and odin[0]['env'].get('OMP_NUM_THREADS') == '1', 'xdist есть: одна команда -n 6', [u['cmd'] for u in odin])
    kuski = split_pytest(fl, 8, xdist=0)
    check(len(kuski) == 8 and not any(' -n ' in u['cmd'] or POTOKI in u['cmd'] for u in kuski)
          and sorted(t for u in kuski for t in u['tests']) == fl[0]['pytest']['tests'], '(−) xdist нет: деление по файлам без -n, набор тот же', [u['cmd'][:80] for u in kuski])
    check(unit_key(odin[0]) == unit_key(split_pytest(fl, 8, xdist=4)[0]), 'память проверки не зависит от числа потоков')
    uzk = split_pytest(select(fl, ['tests/floorplan/test_sboi_try.py'], ROOT_DEFAULT), 8, xdist=6)
    check(len(uzk) == 1 and ' -n 6 ' in uzk[0]['cmd'] and uzk[0]['tests'] == ['tests/floorplan/test_sboi_try.py'], 'после отбора шаг остаётся параллельным', [u['cmd'] for u in uzk])
    # метки конфликта: временный репо, настоящий git
    with remlab_tmp.tmpdir('prepush-metki-') as mr:
        cisto = strip_git_env(dict(os.environ))

        def g(*a):
            return subprocess.run(['git', '-C', mr, '-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *a],
                                  capture_output=True, text=True, env=cisto, check=True).stdout.strip()

        def kommit(tekst):
            with open(os.path.join(mr, 'a.md'), 'a', encoding='utf-8') as fh:
                fh.write(tekst)
            g('add', '-A')
            g('commit', '-qm', 'x')
            return g('rev-parse', 'HEAD')

        def zapusk(*a, stdin=''):
            return subprocess.run([sys.executable, os.path.abspath(__file__), *a, '--root', mr], input=stdin, capture_output=True, text=True, timeout=120, env=cisto, cwd=mr)

        g('init', '-q')
        os.makedirs(os.path.join(mr, '.github', 'workflows'))
        with open(os.path.join(mr, '.github', 'workflows', 'ci.yml'), 'w', encoding='utf-8') as fh:
            fh.write('jobs: {}\n')
        c0 = kommit('начало\n')
        g('update-ref', 'refs/remotes/origin/main', c0)
        c1 = kommit('## a\nстрока с пробелом в конце \n')
        r = zapusk('--dry')
        got = metki_konflikta(mr, [])
        check(got == [] and r.returncode == 0, '(−) метки: заголовок «## a» и пробел в конце — проход', (got, r.returncode, r.stdout))
        r = zapusk('--dry', '--e2e', '--e2e-spec', 'e2e/x.spec.ts')
        check(r.returncode == 0 and '  e2e: e2e/x.spec.ts' in r.stdout, '--e2e --e2e-spec --dry: указанный спек показан, ничего не запущено (Z85)', (r.returncode, r.stdout, r.stderr))
        check('e2e' not in zapusk('--dry').stdout, '(−) без --e2e e2e не выбирается и не показывается (по желанию, не обязательно)', None)
        c2 = kommit('||||||| base\n')
        r = zapusk()
        check(r.returncode == 1 and 'a.md:4' in r.stdout and 'МЕТКИ КОНФЛИКТА' in r.stdout, '(+) метки: добавленная «||||||| base» — отказ с путём и строкой', (r.returncode, r.stdout, r.stderr))
        def huk(stdin):      # как зовёт git: ровно два аргумента, корень — по cwd; лишний ключ — и stdin не читается (14.12: тест проходил мимо протокола)
            return subprocess.run([sys.executable, os.path.abspath(__file__), 'origin', 'git@example.invalid:r.git'], input=stdin, capture_output=True, text=True,
                                  timeout=120, env=cisto, cwd=mr)

        g('checkout', '-q', c1)      # копия чистая: отказ может прийти только из протокола
        r = huk(f'refs/heads/x {c2} refs/heads/main {c1}\n')
        check(r.returncode == 1 and 'a.md:4' in r.stdout, '(+) метки: то же из протокола pre-push (удалённый sha → локальный)', (r.returncode, r.stdout, r.stderr))
        check(metki_konflikta(mr, [f'refs/heads/x {c1} refs/heads/main {c0}']) == [] and metki_konflikta(mr, [f'(delete) {ZERO} refs/heads/x {c2}']) == [],
              '(−) метки: в пушимом диапазоне метки нет и удаление ветки — проход')
        net = '1' * 40      # удалённого sha у нас нет — диапазон не прочитать
        r = huk(f'refs/heads/x {c2} refs/heads/main {net}\n')
        check(r.returncode == 1 and 'a.md:4' in r.stdout, '(+) метки: неизвестный удалённый sha + метка в дереве — отказ', (r.returncode, r.stdout, r.stderr))
        g('checkout', '-q', c1)      # Z139: в диапазоне файл НЕ в UTF-8 (cp1251, 0xd4) с пробелом в конце — `git diff --check` печатает его строку; раньше UnicodeDecodeError
        with open(os.path.join(mr, 'b.txt'), 'wb') as fh:
            fh.write(b'\xd4\xd0\xc4 \n')
        g('add', '-A')
        g('commit', '-qm', 'cp1251')
        c3 = g('rev-parse', 'HEAD')
        try:
            got = metki_konflikta(mr, [f'refs/heads/x {c3} refs/heads/main {c1}'])
        except UnicodeDecodeError as e:
            got = f'UnicodeDecodeError: {e}'
        check(got == [], '(−) метки: файл не в UTF-8 в диапазоне — проход, не падение (Z139)', got)
        with open(os.path.join(mr, 'b.txt'), 'ab') as fh:
            fh.write(b'||||||| base\n')
        g('add', '-A')
        g('commit', '-qm', 'cp1251+marker')
        c4 = g('rev-parse', 'HEAD')
        check(metki_konflikta(mr, [f'refs/heads/x {c4} refs/heads/main {c1}']) == ['b.txt:2'], '(+) метки: метка после строки не в UTF-8 найдена (Z139)')
        g('checkout', '-q', c2)      # копия с меткой: проход возможен только если читан протокол
        r = huk(f'refs/heads/x {c1} refs/heads/main {net}\n')
        check(r.returncode == 0 and '⚠' not in r.stdout, '(−) метки: неизвестный удалённый sha, дерево чистое — проход без ⚠', (r.returncode, r.stdout, r.stderr))
    for line in bad_full:
        print('selftest УПАЛО → ' + line[:600])
    print(f'prepush_check selftest: ошибок {len(bad)}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
