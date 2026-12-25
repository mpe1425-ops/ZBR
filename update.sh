#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
sudo -v
umask 077
id=$(sudo docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' zbrweb-web-1 | sed -n 's/^ZBR_BOT_ID=//p')
[[ $id =~ ^[1-9][0-9]{4,15}$ ]] || { echo 'Не найден ID текущего бота ЗБР'; exit 1; }
uid=$(sudo docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' zbrweb-web-1 | sed -n 's/^ZBR_OWNER_ID=//p')
[[ $uid =~ ^[1-9][0-9]+$ ]] || { echo 'Не найден текущий владелец панели'; exit 1; }
read -rsp 'Токен бота ЗБР для рассылки (Enter — оставить как есть): ' botkey
echo
if [[ -z "$botkey" ]]; then
 botkey=$(sudo docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' zbrweb-web-1 | sed -n 's/^ZBR_TOKEN=//p')
fi
if [[ -n "$botkey" ]]; then
 [[ $botkey == "$id:"* && $botkey =~ ^[0-9]+:[a-zA-Z0-9_-]+$ ]] || { echo 'Проверь токен именно бота ЗБР'; exit 1; }
fi
printf 'ZBR_BOT_ID=%s\nZBR_OWNER_ID=%s\n' "$id" "$uid" > .env.panel
printf 'ZBR_TOKEN=%s\n' "$botkey" >> .env.panel
chmod 600 .env.panel
unset botkey
dc(){ sudo docker compose --env-file .env.panel -p zbrweb "$@"; }
old=$(sudo docker inspect -f '{{.Image}}' zbrweb-web-1)
sudo docker tag "$old" zbrweb-web:before-quiz3
chmod -R a+rX web
chmod a+r server.py seed.json
dc build web
backup=$(mktemp /opt/zbr/backups/panel-XXXXXXXX.dump)
sudo docker exec zbr-database pg_dump -U postgres -Fc zbr > "$backup"
sudo docker exec -i zbr-database pg_restore -f /dev/null < "$backup"
echo "Backup OK $backup"
if dc up -d --no-build --wait --wait-timeout 90 web; then
  echo ZBR_QUIZ3_READY
else
  echo 'Restoring previous image'
  sudo docker tag "$old" zbrweb-web:latest
  dc up -d --no-build --wait web
  exit 1
fi
