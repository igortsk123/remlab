#!/bin/bash
# Z3866 (p20): прогон «ровный цвет корпусной» на cpu1 по моделям страницы. Только cpu1, платного 0, боевое не трогает (пишет в свою папку R).
# Запуск (из корня своей копии):  bash ~/remlab-logs/na-azure bash tools/scout/korpus_rovno/gon.sh <build|kadry|detekt> nNN [nNN ...]
#   build  — run_korpus.py по списку: vyhod/glb (годные), vyhod/tsv (по деталям), vyhod/itog.tsv (по моделям; дописывается)
#   kadry  — кадры «до» (база страницы) и «после» (vyhod/glb) по 3 вида ПК (640) и 3 вида телефона (375×667), азимуты AZ_PK/AZ_TEL, высота 20 → R/kadry-flat/nNN-{do,posle}-{pk1..3,tel1..3}.png
#   detekt — detektor_kadry.py по этим кадрам → vyhod/detektor-kadry.tsv (ворота по 6 видам, порог 30)
#   maski  — Z4439: маски деталей по ГРАНЯМ (maski_granej.py): метки граней → рендер меток теми же камерами (ПК 640×640, телефон 375×667) → R/kadry-flat/nNN-detali-<вид>.png + nNN-detali.json
#            (нужны R/bylo, R/paki, R/kod и кадры «до» в R/kadry-flat; геометрию распаковывает сам в R/vyhod/geom)
# Корень R: baza/ (страница, 67), bylo/ paki/ kod/ f3 f5 (ссылки на готовое a15-z1966, p9-z2551). Лимиты №2: не больше двух 3D-прогонов, OMP/MKL/NUMBA=6, nice 10.
set -uo pipefail
R=${R:-/home/remlab/p20-z3866}
K=/home/remlab/n41r
PY=/home/remlab/venvs/scout/bin/python3
PKG="$PWD/tools/scout/korpus_rovno"
AZ_PK=(40 160 280)
AZ_TEL=(40 160 280)
export OMP_NUM_THREADS=6 MKL_NUM_THREADS=6 NUMBA_NUM_THREADS=6
rezhim="${1:-}"
shift || true
mkdir -p "$R/vyhod/glb" "$R/vyhod/tsv" "$R/kadry-flat" "$K/glb"
case "$rezhim" in
  build)
    cd "$PKG" && nice -n 10 timeout 1700 $PY -B -W ignore run_korpus.py "$R" "$@" 2>&1 | tail -${TAILN:-80}
    ;;
  kadry)
    for tip in pk tel; do
      if [ "$tip" = tel ]; then MJS=rakursy_tel.mjs; AZ=("${AZ_TEL[@]}"); else MJS=rakursy.mjs; AZ=("${AZ_PK[@]}"); fi
      VID=""; i=0
      for a in "${AZ[@]}"; do
        i=$((i + 1)); [ -n "$VID" ] && VID="$VID,"
        VID="$VID{\"n\":\"$tip$i\",\"az\":$a,\"el\":20,\"k\":1.0,\"ty\":null}"
      done
      ZAD=""
      for nid in "$@"; do
        [ -f "$R/vyhod/glb/$nid.glb" ] || { echo "нет годной модели $nid — кадров нет"; continue; }
        ln -sfn "$R/baza/$nid.glb" "$K/glb/p20z3866-do-$nid.glb"
        ln -sfn "$R/vyhod/glb/$nid.glb" "$K/glb/p20z3866-posle-$nid.glb"
        for st in do posle; do
          [ -n "$ZAD" ] && ZAD="$ZAD,"
          ZAD="$ZAD{\"glb\":\"$K/glb/p20z3866-$st-$nid.glb\",\"out\":\"$R/kadry/$st-$nid-$tip\"}"
        done
      done
      [ -z "$ZAD" ] && continue
      printf '{"mode":"nejtralnyj","vidy":[%s],"zadaniya":[%s]}\n' "$VID" "$ZAD" > "$R/zad-$tip.json"
      cd "$K" && nice -n 10 timeout 1700 /usr/bin/node $MJS "$R/zad-$tip.json" 2>&1 | tail -3
      for nid in "$@"; do
        for st in do posle; do
          for i in 1 2 3; do
            f="$R/kadry/$st-$nid-$tip/$tip$i.png"
            [ -f "$f" ] && cp -f "$f" "$R/kadry-flat/$nid-$st-$tip$i.png"
          done
        done
      done
    done
    ls "$R/kadry-flat" | wc -l
    ;;
  detekt)
    cd "$PKG" && nice -n 10 timeout 900 $PY -B -W ignore detektor_kadry.py "$R/kadry-flat" "$R/vyhod/detektor-kadry.tsv" "$@" 2>&1 | grep ИТОГ
    ;;
  maski)
    cd "$PKG" && nice -n 10 $PY -B maski_granej.py met "$R" "$@" || exit 1
    cp -f "$PKG/render/p4m.html" "$PKG/render/rakursy_m.mjs" "$R/maski/"
    for tip in pk tel; do
      cd "$R/maski" && nice -n 10 timeout 1700 /usr/bin/node rakursy_m.mjs "zad-$tip.json" 2>&1 | tail -1
    done
    cd "$PKG" && nice -n 10 $PY -B maski_granej.py dekod "$R" "$@"
    ;;
  *)
    echo "режим: build | kadry | detekt | maski"; exit 2 ;;
esac
