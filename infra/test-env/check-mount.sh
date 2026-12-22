#!/usr/bin/env bash
# Z101 · план А5: «диск стенда на месте?» — ДО запуска демона и перед каждым действием стенда. Нет диска → код 1, демон не стартует.
# Без этой проверки пустой каталог `/mnt/test-sreda` на корневом диске молча принял бы тома и образы (а корневой диск pakardev мал).
# Проверяется: каталог — именно точка монтирования (`findmnt -M`), файловая система ext4, метка `test-sreda`, запись разрешена (не `ro`).
#   infra/test-env/check-mount.sh [каталог]          # по умолчанию /mnt/test-sreda; для проб — переменные TEST_SREDA_FINDMNT (команда-заглушка в тестах)
set -euo pipefail

dir="${1:-/mnt/test-sreda}"
label="${TEST_SREDA_LABEL:-test-sreda}"
findmnt_bin="${TEST_SREDA_FINDMNT:-findmnt}"

line=$("$findmnt_bin" -n -M "$dir" -o SOURCE,FSTYPE,OPTIONS,LABEL 2>/dev/null) || { echo "ДИСК НЕ СМОНТИРОВАН: $dir не точка монтирования — демон и стенд не стартуют" >&2; exit 1; }
read -r source fstype options mlabel <<<"$line"
[ "$fstype" = "ext4" ] || { echo "ДИСК ДРУГОЙ: $dir — файловая система $fstype, нужна ext4 ($source)" >&2; exit 1; }
[ "$mlabel" = "$label" ] || { echo "ДИСК ДРУГОЙ: метка «$mlabel», нужна «$label» ($source)" >&2; exit 1; }
case ",$options," in *,ro,*) echo "ДИСК ТОЛЬКО ДЛЯ ЧТЕНИЯ: $dir ($options)" >&2; exit 1;; esac
echo "диск стенда на месте: $source → $dir (ext4, метка $mlabel)"
