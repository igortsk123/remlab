# Промпты /try — в закрытой папке (Z118, владелец TG 4596–4598)

Тексты промптов (`prompty/opus`, `prompty/gemini`, `prompty/opus-edit`, `prompty/AKTIVNYE.json`) и правила чтения листа
(`labels_try/PRAVILA-labels7.txt`, `PRAVILA-labels8b.txt`) — «как мы делаем планировку». Публичному репо они не принадлежат: живут в закрытой папке
проекта `remlab-private` с теми же путями внутри. Менять тексты — только владелец и только через `tools/ops/prompt_swap.py`.

## Где лежит и как подключается
- pakardev: `/home/pakar/remlab-private/` (права 700, свой git без remote). Процессам основной копии (сборщик снимка, `prompt_swap`, цикл доработки)
  задать `REMLAB_PRIVATE_DIR=/home/pakar/remlab-private`; иначе читатель смотрит `<репо>/private/`, затем (пока файлы ещё в репо) — сам репо.
- Воркер /try переменную **не получает**: он читает промпты из своего снимка (сборщик кладёт их на те же пути из закрытой папки:
  `make_snapshot_sha.py --private-repo ~/remlab-private --private-sha <sha>`), снимок остаётся замороженным.
- Прод-сервер и образ приложения промптов не содержат и не читают. Стенд берёт снимок.
- CI: заглушки `tests/fixtures/private-stub/` (`tools/ops/private_ci.py zaglushki`) или клон по секрету `REMLAB_PRIVATE_TOKEN` (`private_ci.py klon`).

## Что бывает, если закрытой папки нет
Читатели (`prompty_aktivnye`, читатель Gemini, цикл доработки, Opus-раннер) останавливают задание ошибкой «нет промптов /try … задайте REMLAB_PRIVATE_DIR»;
пустой промпт не подставляется никогда. Сборщик снимка без закрытой папки при вынесенных промптах отказывает сам.
