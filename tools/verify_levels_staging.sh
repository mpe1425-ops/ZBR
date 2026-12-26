#!/usr/bin/env bash
# Run only from a new code-only directory on the VPS. Uses no production connection.
set -euo pipefail

code=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ "$code" != "$HOME/azs-phase6-staging-code" ]]; then
    echo "Use a dedicated ~/azs-phase6-staging-code directory" >&2
    exit 1
fi

backup=$(ls -t /opt/zbr/backups/azs-baseline-*.dump | sed -n '1p')
test -s "$backup"
dbimage=$(sudo docker inspect -f '{{.Image}}' zbr-database)
webimage=$(sudo docker inspect -f '{{.Image}}' zbrweb-web-1)
check="azs-mastery-check-$(date +%s)-$$"

chmod 755 "$code" "$code/migrations"
chmod 644 "$code/azs_migrate.py" "$code/azs_bank_check.py" "$code/migrations/0001_baseline.sql" "$code/migrations/0002_question_bank.sql" "$code/migrations/0003_practice_attempts.sql" "$code/azs_attempts.py" "$code/test_attempts_staging.py" "$code/azs_rewards.py" "$code/migrations/0004_verified_xp.sql" "$code/migrations/0005_verified_achievements.sql" "$code/azs_achievements.py" "$code/azs_levels.py" "$code/migrations/0006_mastery_levels.sql" "$code/test_levels_staging.py"

sudo docker run --rm -d --pull never --network none \
    --name "$check" -e POSTGRES_HOST_AUTH_METHOD=trust \
    -e POSTGRES_DB=azs_staging "$dbimage"
cleanup() {
    sudo docker rm -f "$check" >/dev/null 2>&1 || true
    if [[ -n "${pre_dir:-}" ]]; then
        rm -f -- "$pre_dir/azs_migrate.py" "$pre_dir/migrations/"*.sql
        rmdir "$pre_dir/migrations" "$pre_dir" 2>/dev/null || true
    fi
}
trap cleanup EXIT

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
        --mount "type=bind,src=$code,dst=/phase6,readonly" \
        -e AZS_DATABASE_URL="postgresql://zbr_app@127.0.0.1:5432/azs_staging" \
        -e AZS_PRACTICE_ENABLED=1 \
        --entrypoint python "$webimage" -B "$@"
}
before=$(snapshot)

result=$(runner /phase6/azs_migrate.py status)
echo "$result"
grep -Fxq 'Applied: 0/6' <<< "$result"

# Exercise an actual upgrade from phase 3 with an existing completed attempt.
pre_dir=$(mktemp -d "$code/pre-xp-XXXXXX")
chmod 755 "$pre_dir"
mkdir -m 755 "$pre_dir/migrations"
cp "$code/azs_migrate.py" "$pre_dir/"
cp "$code/migrations/0001_baseline.sql" "$code/migrations/0002_question_bank.sql" \
    "$code/migrations/0003_practice_attempts.sql" "$pre_dir/migrations/"
chmod 644 "$pre_dir/azs_migrate.py" "$pre_dir/migrations/"*.sql

result=$(runner "/phase6/$(basename "$pre_dir")/azs_migrate.py" apply --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied now: 3' <<< "$result"

result=$(runner /phase6/test_attempts_staging.py --seed-backfill)
echo "$result"
grep -Fxq 'BACKFILL_FIXTURE_OK' <<< "$result"

result=$(runner /phase6/azs_migrate.py apply --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied now: 3' <<< "$result"

result=$(runner /phase6/test_attempts_staging.py --check-backfill)
echo "$result"
grep -Fxq 'XP_BACKFILL_OK' <<< "$result"

result=$(runner /phase6/azs_migrate.py status)
echo "$result"
grep -Fxq 'Applied: 6/6' <<< "$result"

result=$(runner /phase6/azs_bank_check.py)
echo "$result"
grep -Fxq 'BANK_MATCH_OK' <<< "$result"

result=$(runner /phase6/azs_migrate.py apply --confirm-database azs_staging)
echo "$result"
grep -Fxq 'Applied now: 0' <<< "$result"

result=$(runner /phase6/test_attempts_staging.py)
echo "$result"
grep -Fxq 'PRACTICE_API_OK' <<< "$result"
grep -Fxq 'ANSWER_HISTORY_OK' <<< "$result"
grep -Fxq 'REPLAY_IDEMPOTENCY_OK' <<< "$result"
grep -Fxq 'OWNERSHIP_AND_EXPIRY_OK' <<< "$result"
grep -Fxq 'SYNTHETIC_USERS_REMOVED' <<< "$result"
grep -Fxq 'XP_AWARD_OK' <<< "$result"
grep -Fxq 'XP_CONCURRENT_REPLAY_OK' <<< "$result"
grep -Fxq 'VERIFIED_PROGRESS_OK' <<< "$result"
grep -Fxq 'LEGACY_XP_SEPARATED' <<< "$result"
grep -Fxq 'VERIFIED_STREAKS_OK' <<< "$result"
grep -Fxq 'MEDALS_OK' <<< "$result"
grep -Fxq 'INCOMPLETE_ATTEMPTS_EXCLUDED' <<< "$result"

result=$(runner /phase6/test_levels_staging.py)
echo "$result"
grep -Fxq 'CONTENT_SHORTAGE_OK' <<< "$result"
grep -Fxq 'SECTION_FILTER_OK' <<< "$result"
grep -Fxq 'BALANCED_10_3_2_OK' <<< "$result"
grep -Fxq 'MASTERY_REPEAT_OK' <<< "$result"
grep -Fxq 'LEVEL_15_OF_15_OK' <<< "$result"
grep -Fxq 'LEVEL_UNLOCK_OK' <<< "$result"
grep -Fxq 'LEVEL_RETRY_HISTORY_OK' <<< "$result"
grep -Fxq 'LEVEL_XP_ONCE_OK' <<< "$result"
grep -Fxq 'LEVEL_FIXTURES_REMOVED' <<< "$result"

result=$(runner /phase6/azs_bank_check.py)
echo "$result"
grep -Fxq 'BANK_MATCH_OK' <<< "$result"

after=$(snapshot)
if [[ "$before" != "$after" ]]; then
    echo "DATA_CHANGED_ERROR"
    exit 1
fi

echo "DATA_UNCHANGED"
echo "MASTERY_STAGING_OK"
