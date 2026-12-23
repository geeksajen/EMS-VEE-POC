#!/usr/bin/env bash
# Puts the whole product on one Google Cloud machine in Taiwan. Meant for Cloud Shell:
#   git clone https://github.com/geeksajen/EMS-VEE-POC && bash EMS-VEE-POC/deploy/gcp.sh
#
#   gcp.sh          create the machine (or show the address when it exists)
#   gcp.sh update   install the latest main; the data stays
#   gcp.sh delete   remove the machine and all its data
set -euo pipefail

NAME=ems-vee
REGION=${REGION:-asia-east1}
ZONES=${ZONES:-$REGION-b $REGION-a $REGION-c}   # tried in this order; one may be full
MACHINE=${MACHINE:-e2-medium}
REPO=${REPO:-https://github.com/geeksajen/EMS-VEE-POC}
WAIT_S=${WAIT_S:-900}
HERE=$(cd "$(dirname "$0")" && pwd)

die() { echo; echo "✗ $*" >&2; exit 1; }
ask() { local a; read -r -p "$1 " a </dev/tty || return 1; [ "$a" = "$2" ]; }
g() { gcloud --quiet --project "$PROJECT" "$@"; }
machine_exists() {
  ZONE=$(g compute instances list --filter="name=$NAME" --format='value(zone.basename())' 2>/dev/null | head -1) || true
  [ -n "$ZONE" ]
}
first_password() {
  g compute instances describe "$NAME" --zone "$ZONE" --format='json(metadata.items)' | python3 -c '
import json, sys
print({i["key"]: i["value"] for i in json.load(sys.stdin)["metadata"]["items"]}["ems-admin-password"])'
}
address() { g compute addresses describe "$NAME" --region "$REGION" --format='value(address)' 2>/dev/null; }

command -v gcloud >/dev/null || die "找不到 gcloud，請在 Google Cloud Shell 執行：https://shell.cloud.google.com"

PROJECT=${PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}
if [ -z "$PROJECT" ] || [ "$PROJECT" = "(unset)" ]; then
  mapfile -t projects < <(gcloud projects list --format='value(projectId)')
  [ "${#projects[@]}" -eq 1 ] || die "請先指定要用哪個專案，再執行一次：
    gcloud config set project 專案ID
  你的專案：${projects[*]:-（沒有，請先到 https://console.cloud.google.com 建立）}"
  PROJECT=${projects[0]}
fi

wait_until_up() {
  local ip=$1 host end=$((SECONDS + WAIT_S))
  echo "等待服務啟動，第一次大約 5 到 10 分鐘…"
  while [ "$SECONDS" -lt "$end" ]; do
    for host in "${ip//./-}.sslip.io" "${ip//./-}.nip.io"; do
      if curl -fsS --max-time 8 "https://$host/api/health" >/dev/null 2>&1; then
        URL="https://$host"
        return 0
      fi
    done
    printf .
    sleep 10
  done
  echo
  return 1
}

not_up() {
  die "等了 $((WAIT_S / 60)) 分鐘還沒有回應。可能還在安裝，或暫時申請不到 HTTPS 憑證。
  過幾分鐘再執行一次同一個指令，會繼續等待，不會重複建立。
  還是不行的話，把這個指令的輸出貼給 Claude：
    gcloud compute instances get-serial-port-output $NAME --zone $ZONE --project $PROJECT | tail -80"
}

create() {
  if ! machine_exists; then
    cat <<TEXT
即將在 Google Cloud 專案「$PROJECT」建立：
  - 一台 $MACHINE 主機（$REGION，30 GB 磁碟）和一個固定 IP
  - 防火牆規則：開放網頁用的 80 與 443
主機約每月 US\$47，磁碟與 IP 另計，從試用額度扣。用完請執行 gcp.sh delete。
任何人都能打開登入頁，但要有帳號才能進入。
TEXT
    ask "要建立嗎？輸入 yes：" yes || die "已取消，沒有建立任何東西。"

    g services enable compute.googleapis.com \
      || die "無法啟用 Compute Engine。請確認這個專案已連結試用帳單：https://console.cloud.google.com/billing"
    g compute networks describe default >/dev/null 2>&1 || die "這個專案沒有 default 網路，請換一個新的專案。"
    [ -n "$(address)" ] || g compute addresses create "$NAME" --region "$REGION"
    g compute firewall-rules describe "$NAME-web" >/dev/null 2>&1 \
      || g compute firewall-rules create "$NAME-web" --network default --target-tags "$NAME" \
           --allow tcp:80,tcp:443 --source-ranges 0.0.0.0/0
    local password zone
    password=$(openssl rand -hex 6)   # only good for the first sign-in, which asks for a new one
    for zone in $ZONES; do
      if g compute instances create "$NAME" --zone "$zone" --machine-type "$MACHINE" --tags "$NAME" \
        --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud \
        --boot-disk-size 30GB --boot-disk-type pd-balanced --address "$(address)" \
        --no-service-account --no-scopes \
        --metadata "ems-repo=$REPO,ems-admin-password=$password" \
        --metadata-from-file "startup-script=$HERE/gcp-startup.sh"; then break; fi
      echo "$zone 建立失敗，改試下一個區域…"
    done
    machine_exists || die "沒有建立成功，請把上面的錯誤訊息貼給 Claude。再執行一次會從這裡繼續。"
  fi
  wait_until_up "$(address)" || not_up
  cat <<TEXT

✓ 已經可以使用：$URL

  帳號：admin
  第一次登入的密碼：$(first_password)
  （登入後會請你改成自己的密碼，請馬上登入更換）
TEXT
}

update() {
  machine_exists || die "還沒有建立主機，請先執行 gcp.sh。"
  echo "重新啟動主機並更新到最新版，資料會保留…"
  g compute instances stop "$NAME" --zone "$ZONE"
  g compute instances add-metadata "$NAME" --zone "$ZONE" --metadata-from-file "startup-script=$HERE/gcp-startup.sh"
  g compute instances start "$NAME" --zone "$ZONE"
  wait_until_up "$(address)" || not_up
  echo; echo "✓ 已啟動：$URL"
}

delete() {
  echo "會刪除專案「$PROJECT」裡的 $NAME 主機、固定 IP 與防火牆規則，主機上的資料也會一起消失，無法復原。"
  ask "確定要刪除嗎？輸入 delete：" delete || die "已取消，沒有刪除任何東西。"
  ! machine_exists || g compute instances delete "$NAME" --zone "$ZONE"
  [ -z "$(address)" ] || g compute addresses delete "$NAME" --region "$REGION"
  ! g compute firewall-rules describe "$NAME-web" >/dev/null 2>&1 || g compute firewall-rules delete "$NAME-web"
  echo "✓ 已刪除，不會再產生費用。"
}

case "${1:-create}" in
  create | update | delete) "${1:-create}" ;;
  *) die "用法：gcp.sh [create|update|delete]" ;;
esac
