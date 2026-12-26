#!/usr/bin/env bash
# Disposable interactive preview. Never restores real data or publishes a port.
set -euo pipefail
code=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
[[ "$code" == "$HOME"/azs-learning-preview-code-???????????? ]] || { echo 'Use ~/azs-learning-preview-code' >&2; exit 1; }
backup=$(ls -t /opt/zbr/backups/azs-baseline-*.dump | sed -n '1p')
test -s "$backup"
sudo -v
dbimage=$(sudo docker inspect -f '{{.Image}}' zbr-database)
webimage=$(sudo docker inspect -f '{{.Image}}' zbrweb-web-1)
suffix="$(date +%s)-$$"
network="azs-learning-preview-net-$suffix"
check="azs-learning-preview-db-$suffix"
web="azs-learning-preview-web-$suffix"
cleanup() {
    sudo docker rm -f "$web" "$check" >/dev/null 2>&1 || true
    sudo docker network rm "$network" >/dev/null 2>&1 || true
    local containers networks remaining nets
    containers=$(sudo docker ps -a --format '{{.Names}}' 2>/dev/null) || { echo 'LEARNING_PREVIEW_CLEANUP_CHECK_FAILED'; return; }
    networks=$(sudo docker network ls --format '{{.Name}}' 2>/dev/null) || { echo 'LEARNING_PREVIEW_CLEANUP_CHECK_FAILED'; return; }
    remaining=$(printf '%s\n' "$containers" | grep -Fx -e "$web" -e "$check" || true)
    nets=$(printf '%s\n' "$networks" | grep -Fx -e "$network" || true)
    if [[ -z "$remaining" && -z "$nets" ]]; then
        echo 'LEARNING_PREVIEW_STOPPED'
    else
        printf 'LEARNING_PREVIEW_CLEANUP_REQUIRED\n%s\n%s\n' "$remaining" "$nets"
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
chmod 755 "$code" "$code/migrations" "$code/azs_preview"
chmod 644 "$code"/*.py "$code/migrations/"*.sql "$code/azs_preview/"*
sudo docker network create --internal "$network" >/dev/null
sudo docker run --rm -d --pull never --network "$network" --name "$check" \
    -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=azs_staging "$dbimage" >/dev/null
for i in $(seq 1 30); do
    if sudo docker exec "$check" pg_isready -h 127.0.0.1 -U postgres -d azs_staging >/dev/null 2>&1; then break; fi
    sleep 2
done
sudo docker exec "$check" pg_isready -h 127.0.0.1 -U postgres -d azs_staging
sudo docker exec "$check" psql -U postgres -d azs_staging -v ON_ERROR_STOP=1 -c 'CREATE ROLE zbr_app LOGIN;'
# No profiles, sessions, old questions, images, or Telegram data are restored.
sudo docker exec -i "$check" pg_restore -U postgres -d azs_staging \
    --schema-only --exit-on-error --single-transaction < "$backup"
echo 'PREVIEW_SCHEMA_ONLY_OK'
args=(--pull never --network "container:$check" --read-only --cap-drop ALL --security-opt no-new-privileges
    --mount "type=bind,src=$code,dst=/preview,readonly" -w /preview
    -e AZS_DATABASE_URL='postgresql://zbr_app@127.0.0.1:5432/azs_staging'
    -e AZS_PRACTICE_ENABLED=1 -e AZS_PREVIEW_ENABLED=1 --entrypoint python)
runner() { sudo docker run --rm "${args[@]}" "$webimage" -B "$@"; }
token=$(runner /preview/seed_preview.py)
[[ "$token" =~ ^[A-Za-z0-9_-]{43}$ ]]
echo 'PREVIEW_SYNTHETIC_USER_OK'
result=$(runner /preview/azs_migrate.py apply --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied now: 12' <<< "$result"
result=$(runner /preview/azs_bank_check.py)
echo "$result"
grep -Fxq 'BANK_MATCH_OK' <<< "$result"
# All integration edits run in a rollback transaction on synthetic data.
result=$(runner /preview/test_bank_admin_staging.py)
echo "$result"
grep -Fxq 'BANK_ADMIN_STAGING_OK' <<< "$result"
result=$(runner /preview/azs_bank_check.py)
echo "$result"
grep -Fxq 'BANK_MATCH_OK' <<< "$result"
result=$(runner /preview/azs_migrate.py status --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied: 12/12' <<< "$result"
result=$(runner /preview/azs_migrate.py apply --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied now: 0' <<< "$result"
read -r teacher_token student_token <<< "$(runner /preview/seed_learning_preview.py)"
[[ "$teacher_token" =~ ^[A-Za-z0-9_-]{43}$ && "$student_token" =~ ^[A-Za-z0-9_-]{43}$ ]]
echo 'LEARNING_DEMO_ACCOUNTS_OK'
result=$(runner /preview/test_learning_staging.py)
echo "$result"
grep -Fxq 'LEARNING_STAGING_ROLLBACK_OK' <<< "$result"
# openpyxl spools worksheet XML before building the XLSX archive.
sudo docker run --rm -d --name "$web" "${args[@]}" --tmpfs /tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777 -e TMPDIR=/tmp "$webimage" -B -m uvicorn azs_attempts:app \
    --host 0.0.0.0 --port 18080 --log-level warning --no-access-log >/dev/null
# This check runs inside the isolated network namespace, not on production.
for i in $(seq 1 30); do
    if runner -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:18080/health",timeout=2).read()' >/dev/null 2>&1; then break; fi
    sleep 1
done
runner -c 'import json,urllib.request; h=json.load(urllib.request.urlopen("http://127.0.0.1:18080/health",timeout=5)); assert h=={"practice_api":True,"environment":"staging"}; r=urllib.request.urlopen("http://127.0.0.1:18080/azs-preview/",timeout=5); assert r.status==200 and b"AZS" in r.read(); print("PREVIEW_HTTP_OK")'
sudo docker exec -i "$web" python -B - <<'EXCEL'
import io, base64, openpyxl
from azs_learning import workbook
data=workbook(dict(learners=[],trend=[],topics=[],tasks=[]))
with io.BytesIO(base64.b64decode(data["file"])) as buf:
    book=openpyxl.load_workbook(buf,read_only=True)
    assert len(book.sheetnames)==4
    book.close()
print("EXCEL_CONTAINER_OK")
EXCEL
# Authenticate through live API using stdin, not argv.
printf '%s\n' "$token" "$teacher_token" "$student_token" | sudo docker run --rm -i "${args[@]}" "$webimage" -B /preview/test_learning_http.py
ip=$(sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$check")
[[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
printf '\nSTUDIO_PREVIEW_READY\nOpen a SECOND Windows PowerShell, run:\nssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=15 -o ServerAliveCountMax=6 -L 127.0.0.1:18093:%s:18080 zbr\nThen open http://127.0.0.1:18093/azs-preview/\nTemporary keys (do not share):\nAdmin: %s\nTeacher: %s\nStudent: %s\nCtrl+C in this tmux session stops the preview.\n' "$ip" "$token" "$teacher_token" "$student_token"
unset token teacher_token student_token
# Keep the environment alive only as long as this foreground script runs.
while sudo docker inspect -f '{{.State.Running}}' "$web" 2>/dev/null | grep -Fxq true; do sleep 5; done
exit 1
