# Сервис кадров демо `remlab-draft` (план b2b-08, ADR-0267): образ ИЗ РЕПОЗИТОРИЯ вместо собранного руками
# в августе и докладываемого `docker cp`. Состав — ровно то, что импортирует HTTP-рендер: сервис, рендер, меши,
# планировщик (`services/planner-solver/planner` + его `rules/`) и четыре правила scout. Зависимости — с
# версиями, снятыми с работающего контейнера 13.10. Сборка: контекст — корень репозитория, список файлов —
# `infra/draft/Dockerfile.dockerignore` (без него в контекст уехали бы гигабайты tools/).
# Стадия gltfpack: образ службы — arm64, а готовый бинарь релиза только x86-64 (Deploy prod 16.12: «gltfpack: Exec format error», образ не собрался, кадры остались
# на старой версии). Здесь он собирается из исходников v0.24 (сумма архива — в скрипте; на x86-64 скрипт берёт готовый). `-v` — ловим негодный бинарь на сборке
FROM mirror.gcr.io/library/python:3.12-slim AS gltfpack
RUN apt-get update && apt-get install -y --no-install-recommends g++ make && rm -rf /var/lib/apt/lists/*
COPY tools/ops/ustanovit_gltfpack.py /tmp/
RUN python /tmp/ustanovit_gltfpack.py /out && /out/gltfpack -v

FROM mirror.gcr.io/library/python:3.12-slim
ARG DRAFT_VERSION=dev
ENV PYTHONUNBUFFERED=1 DRAFT_VERSION=${DRAFT_VERSION}
RUN pip install --no-cache-dir numpy==2.5.2 scipy==1.18.1 trimesh==4.5.3 shapely==2.1.2 pillow==12.3.0 \
      pydantic==2.13.4 fast_simplification==0.2.0
# OpenCV — тон товара для списка промпта v4 (`refs_check`, T-20261118-20/9: без него 18.11 каждый заказ фото в контейнере отказывал). Версия — как у DEV-рендера;
# колесо cp37-abi3 manylinux2014_aarch64 (36 МБ) есть — образ arm64
RUN pip install --no-cache-dir opencv-python-headless==5.0.0.93
# Модели конвейера сжаты meshopt, trimesh их не читает: декодер gltfpack из стадии выше. `-v` — ловим несовместимый образ на сборке
COPY --from=gltfpack /out/gltfpack /usr/local/bin/gltfpack
RUN gltfpack -v
WORKDIR /app
COPY services/planner-solver/planner/ /app/planner/
COPY services/planner-solver/rules/ /app/rules/
# improve-rooms.json — промпт «реалистично» не-гостиных (`improve_mode.room_rules`, T-32/3): без него 07.11 фото спальни на этом
# запасном рендере падало «No such file /app/rules/improve-rooms.json». Новый файл правил, который читает код образа, — сюда
# и в Dockerfile.dockerignore; сверяет `tools/scout/tests/test_draft_image_rules.py` (T-20261107-03)
COPY tools/scout/rules/asset-strategies.json tools/scout/rules/capabilities.json \
     tools/scout/rules/openai_prices.json tools/scout/rules/practice_priors.json \
     tools/scout/rules/improve-rooms.json tools/scout/rules/photo-set-roles.json tools/scout/rules/photo-tariffs.json \
     tools/scout/rules/cut-checks.json /app/rules/
COPY tools/scout/draft_service.py tools/scout/draft_guard.py tools/scout/draft_jobs.py tools/scout/draft_trial.py tools/scout/draft_render.py \
     tools/scout/asset_strategy.py tools/scout/falmini.py tools/scout/improve_mode.py tools/scout/render_config.py \
     tools/scout/mesh_render.py tools/scout/glb_teksturi.py tools/scout/scene_mesh.py tools/scout/opening_ir.py tools/scout/view_consistency.py tools/scout/post_stall.py tools/scout/refs_check.py tools/scout/env_keys.py tools/scout/scene_inputs.py tools/scout/orient_policy.py tools/scout/log_stamp.py tools/scout/styles.json \
     tools/scout/rug_mask.py tools/scout/cut_checks.py /app/
# сборка падает, если HTTP-рендеру чего-то не хватает (а не ночью на первом кадре)
RUN python -c "import draft_service, draft_jobs, draft_trial, draft_render, mesh_render, scene_mesh, opening_ir, improve_mode, asset_strategy, view_consistency, post_stall, refs_check, env_keys, scene_inputs, orient_policy, log_stamp, rug_mask, cut_checks; print('imports ok')"
# правила промпта спальни читаются лениво (при первом фото не-гостиной) — читаем при сборке, чтобы нехватка ловилась здесь
RUN python -c "import improve_mode as m; r = m.room_rules('bedroom'); assert r.get('name'), r; print('room rules ok')"
# состав набора для задания фото (П1.50) — тоже лениво; нет файла — сборка падает здесь
RUN python -c "import improve_mode as m; assert m.set_roles().get('groups'); print('set roles ok')"
# тарифы фото (T-20261117-03, `rules/photo-tariffs.json`) — читаются при первом заказе тура; нет файла — сборка падает здесь
RUN python -c "import improve_mode as m; assert m.tariff_quality('mass', 'medium') == 'low' and m.tariffs_version('mass'); print('tariffs ok')"
# список товаров промпта v4 — тон меряется OpenCV; нет модуля/OpenCV — сборка падает здесь, а не отказом на первом заказе (T-20261118-20/9)
RUN python -c "import improve_mode as m; from PIL import Image; r = m.product_list([{'name': 'Диван серый', 'role': 'диван'}], {'диван': Image.new('RGB', (300, 300), (120, 120, 130))}); assert r and r[0]['colour_hex'], r; print('product list ok', r[0]['colour_hex'])"
EXPOSE 8099
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8099/health',timeout=3)"
CMD ["python", "draft_service.py"]
