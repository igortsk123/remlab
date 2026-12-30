# Страницы /lab/* на тест-сайте без ключа проверяющего — включить и откатить (Z177-n59ф; запускает директор, sudo на pakardev)

Зачем. Владелец (TG 999/1000): на тест-сайте не нужен «ключ проверяющего». При `LAB_OPEN_FOR_ADMIN=1` в окружении приложения вошедший администратор
открывает «Проверку мешей» (единая страница: с Z177-q32 «Приёмка мешей» слита в неё) и «Проверку вырезок» (`/lab/*`) без отдельной куки, а подсказки «откроется с вашим ключом проверяющего» в меню нет.
Без входа в «Админ» страницы закрыты и при флаге. На проде имя не задано — всё как было. Секретов в этом листе нет.

## Проверить (до включения, без sudo, смотрит директор)
1. В main есть сборка с флагом (`lib/lab/otkryt-adminu.ts`) и этот лист; стенд сам обновится на последний зелёный CI main (таймер раз в 5 мин, `state/applied.json`).
2. Строка `LAB_OPEN_FOR_ADMIN=${LAB_OPEN_FOR_ADMIN:-}` есть в `/opt/remlab-test/infra/test-env/compose.yml` — иначе из `stend.env` флаг в контейнер не попадёт.
   Файл в /opt ставит лист Г1: `sudo bash ~/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh proba` (покажет, что разошлось), затем `… ustanovit`.
   Проверка без печати окружения: `grep -c 'LAB_OPEN_FOR_ADMIN=' /opt/remlab-test/infra/test-env/compose.yml` → `1`.
3. Имя в списке «только на стенде» (`g1-isklyucheniya.json`, постоянное, с причиной) — Г1 красным не становится ни со строкой, ни без неё.

## Включить
```
sudo -u remlab-test sh -c 'grep -q "^LAB_OPEN_FOR_ADMIN=" /mnt/test-sreda/stend/stend.env || echo "LAB_OPEN_FOR_ADMIN=1" >> /mnt/test-sreda/stend/stend.env'
sudo -u remlab-test /opt/remlab-test/infra/test-env/stend.sh obnovit app
```
Если строка уже есть, но пустая (после отката), заменить значение: `sudo -u remlab-test sed -i 's/^LAB_OPEN_FOR_ADMIN=.*/LAB_OPEN_FOR_ADMIN=1/' /mnt/test-sreda/stend/stend.env`, затем тот же `obnovit app`.
Проверка: вход «Админ» на тест-сайте → меню «Каталог»: у двух страниц нет подписи про ключ; `/lab/mesh-check` и `/lab/cutout-check` открываются без ключа, старая `/lab/mesh-audit` перенаправляет на `/lab/mesh-check`;
в окне без входа — страницы закрыты; на боевом сайте поведение прежнее (нужна кука проверяющего).
Строка `stend.env` — не секрет (`1`), но файл 600 — не печатать его целиком.

## Откатить (страницы снова только с ключом проверяющего)
```
sudo -u remlab-test sed -i 's/^LAB_OPEN_FOR_ADMIN=.*/LAB_OPEN_FOR_ADMIN=/' /mnt/test-sreda/stend/stend.env
sudo -u remlab-test /opt/remlab-test/infra/test-env/stend.sh obnovit app
```
Пустое значение = выключено (так же, как «не задано»); строку не удаляем — откат без удаления файлов и без правки состава файла.
