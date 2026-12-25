#!/usr/bin/env bash
# Run only from a new code-only directory on the VPS. Uses no production connection.
set -euo pipefail

code=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ "$code" != "$HOME/azs-phase3-staging-code" ]]; then
    echo "Use a dedicated ~/azs-phase3-staging-code directory" >&2
    exit 1
fi

backup=$(ls -t /opt/zbr/backups/azs-baseline-*.dump | sed -n '1p')
test -s "$backup"
dbimage=$(sudo docker inspect -f '{{.Image}}' zbr-database)
webimage=$(sudo docker inspect -f '{{.Image}}' zbrweb-web-1)
check="azs-practice-check-$(date +%s)-$$"

chmod 755 "$code" "$code/migrations"
chmod 644 "$code/azs_migrate.py" "$code/azs_bank_check.py" "$code/migrations/0001_baseline.sql" "$code/migrations/0002_question_bank.sql" "$code/migrations/0003_practice_attempts.sql" "$code/azs_attempts.py" "$code/test_attempts_staging.py"

sudo docker run --rm -d --pull never --network none \
    --name "$check" -e POSTGRES_HOST_AUTH_METHOD=trust \
    -e POSTGRES_DB=azs_staging "$dbimage"
trap 'sudo docker rm -f "$check" >/dev/null 2>&1 || true' EXIT

for i in $(seq 1 30); do
    if sudo docker exec "$check" pg_isready -h 127.0.0.1 -U postgres -d azs_staging >/dev/null 2>&1; then
        break
    fi
    sleep 2
done
sudo docker exec "$check" pg_isready -h 127.0.0.1 -U postgres -d azs_staging
sudo docker exec "$check" psql -U postgres -d azs_staging -v ON_ERROR_STOP=1 \
    -c "CREATE ROLE zbr_app LOGIN;"
sudo docker exec -i "$check" pg_restore -U postgres -d azs_staging \
    --exit-on-error --single-transaction < "$backup"
echo "STAGING_RESTORE_OK"

snapshot() {
    sudo docker exec "$check" psql -X -U postgres -d azs_staging -v ON_ERROR_STOP=1 -Atc "
        SELECT 'profiles', to_jsonb(t)::text FROM zbr_web.profiles t
        UNION ALL SELECT 'sessions', to_jsonb(t)::text FROM zbr_web.sessions t
        UNION ALL SELECT 'tg_links', to_jsonb(t)::text FROM zbr_web.tg_links t
        UNION ALL SELECT 'tg_launch', to_jsonb(t)::text FROM zbr_web.tg_launch t
        UNION ALL SELECT 'zbr_course', to_jsonb(t)::text FROM zbr_web.zbr_course t
        UNION ALL SELECT 'zbr_roles', to_jsonb(t)::text FROM zbr_web.zbr_roles t
        UNION ALL SELECT 'zbr_images', to_jsonb(t)::text FROM zbr_web.zbr_images t
        UNION ALL SELECT 'buddies', to_jsonb(t)::text FROM zbr_web.buddies t
        UNION ALL SELECT 'deliveries', to_jsonb(t)::text FROM zbr_web.deliveries t
        ORDER BY 1,2;
    " | sha256sum | cut -d' ' -f1
}
runner() {
    sudo docker run --rm --pull never --network "container:$check" \
        --read-only --cap-drop ALL --security-opt no-new-privileges \
        --mount "type=bind,src=$code,dst=/phase3,readonly" \
        -e AZS_DATABASE_URL="postgresql://zbr_app@127.0.0.1:5432/azs_staging" \
        -e AZS_PRACTICE_ENABLED=1 \
        --entrypoint python "$webimage" -B "$@"
}
before=$(snapshot)

result=$(runner /phase3/azs_migrate.py status)
echo "$result"
grep -Fxq 'Applied: 0/3' <<< "$result"

result=$(runner /phase3/azs_migrate.py apply --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied now: 3' <<< "$result"

result=$(runner /phase3/azs_migrate.py status)
echo "$result"
grep -Fxq 'Applied: 3/3' <<< "$result"

result=$(runner /phase3/azs_bank_check.py)
echo "$result"
grep -Fxq 'BANK_MATCH_OK' <<< "$result"

result=$(runner /phase3/azs_migrate.py apply --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied now: 0' <<< "$result"

result=$(runner /phase3/test_attempts_staging.py)
echo "$result"
grep -Fxq 'PRACTICE_API_OK' <<< "$result"
grep -Fxq 'ANSWER_HISTORY_OK' <<< "$result"
grep -Fxq 'REPLAY_IDEMPOTENCY_OK' <<< "$result"
grep -Fxq 'OWNERSHIP_AND_EXPIRY_OK' <<< "$result"
grep -Fxq 'SYNTHETIC_USERS_REMOVED' <<< "$result"

after=$(snapshot)
if [[ "$before" != "$after" ]]; then
    echo "DATA_CHANGED_ERROR"
    exit 1
fi

echo "DATA_UNCHANGED"
echo "PRACTICE_STAGING_OK"
