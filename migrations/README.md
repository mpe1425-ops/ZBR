# AZS PostgreSQL migrations (phase 1)

The current application remains compatible with its existing database. Migration
commands are explicit and never invoked by importing server.py or starting
Uvicorn. No existing data is rewritten by 0001.

- `0001_baseline.sql`: validates the columns and named constraints observed
  in the production schema `zbr_web`.
- `zbr_web.schema_migrations`: a transactionally updated ledger of applied
  versions and SHA-256 checksums. Migration SQL is read as UTF-8 with normalized
  line endings. Never edit an applied migration; add a new numbered file instead.
- Concurrent applies are serialized by a PostgreSQL transaction advisory lock.
- The initial runner deliberately permits writes only to a restored staging
  database named `azs_staging`, and only with explicit confirmation.
- The existing DDL in server.py is not removed in this phase; moving it into
  migrations requires a separate compatibility step.
- No automatic destructive downgrade is implemented. Rollback of a failed
  migration is transactional; recovery after a committed migration needs a
  reviewed migration or a verified backup.

Use an isolated PostgreSQL 17 staging database restored from the verified
baseline. Supply the connection URL through AZS_DATABASE_URL (do not commit it).

    python azs_migrate.py status
    python azs_migrate.py apply --confirm-database azs_staging
    python azs_migrate.py status
    python azs_migrate.py apply --confirm-database azs_staging

Expected: first status shows 0/1; first apply reports APPLIED 0001_baseline;
second status shows 1/1; repeated apply reports Applied now: 0.
Do not apply on the live database. Compare row counts before and after staging.
Python unit tests do not require a live database:

    python -m unittest discover -s tests -p test_migrations.py -v

PostgreSQL integration tests on the restored staging database are required
before considering the migration ready.

## Phase 2: shadow question bank

`0002_question_bank.sql` creates six normalized tables and imports the current
legacy course exactly once: sections, questions, public question versions,
private keys/feedback/raw snapshots, section membership and source revision.
Original course and profiles are not written. Question IDs and ordering are
retained. Extra sections and the six supported types are retained; missing level
defaults to 1, as in the original application.

The old JSON course remains authoritative. Its admin editor does not yet update
the shadow bank. Do not serve the new bank to players or treat the old answer
route as secure before implementing the server-side attempt API and editor
synchronization. Old course changes cause the read-only verification tool to
report a stale snapshot rather than silently treating it as current.

    python azs_migrate.py status
    python azs_migrate.py apply --confirm-database azs_staging
    python azs_bank_check.py
    python azs_migrate.py apply --confirm-database azs_staging

On an isolated restored baseline, expect 0/2 before, 2 applied on first apply,
BANK_MATCH_OK, and zero newly applied on repeat. On a stage with migration 0001
already applied, expect 1/2 before and exactly one newly applied.
The checker compares all rows, including private answer material without
printing row values, and verifies the source revision/hash.

## Phase 3: staging-only server practice API

`0003_practice_attempts.sql` creates attempts, pinned question versions and
individual answer history. Practice can select one section or all sections,
with 1–15 questions, up to 24 hours to complete; the client supplies only the
request UUID, section/count, ordinal and raw answer. The server controls
selection, progress through the attempt, correctness and observed elapsed time.
Duplicate creation with the same request UUID and duplicate identical answers
are idempotent; another answer to a recorded ordinal is rejected.
No XP, streak, ranking or legacy progress is changed.

The separate `azs_attempts:app` is disabled unless AZS_PRACTICE_ENABLED=1 and
the database is named azs_staging. It uses hashed legacy session tokens and
does not serve legacy static files or /questions.js. Only practice mode exists.
Answers/feedback are returned after submission; matching right-side options
are shuffled once and persisted. This is not a competitive anti-cheating
solution: the existing ZBR app still exposes answer keys, and practice feedback
can reveal questions. The legacy frontend and production deployment are
unchanged. Competitive question handling, rate limits, synchronization and
server-defined XP must be specified separately.

On a restored isolated database, use tools/verify_attempts_staging.sh. It
runs all three migrations, verifies the shadow bank, starts an isolated
practice API on loopback, runs real HTTP/session/answer tests with synthetic
users, and removes only those synthetic users and their attempts. It compares
the nine original tables by a digest before and after without printing data.
The six answer types are covered in unit tests; the legacy course contains only
single, multi and text at the time of this migration.

## Phase 4: verified XP

`0004_verified_xp.sql` creates a ledger with a unique row per completed
attempt. The legacy ZBR formula is retained: XP = 10 * correct answers + 5.
The migration backfills any already completed server attempts from their
individual answers; it does not trust or modify legacy profile JSON.

The final answer and its XP award are recorded in the same transaction, with
the attempt row locked and a unique primary key on the ledger. Repeated
identical requests cannot add a second award. `GET /api/azs/progress` returns
only verified XP and counts from completed attempts; historical legacy XP is
preserved in its original field but excluded from this total. Automatic
merging of legacy XP, streaks, coins, medals and rankings is not implemented.

Use `tools/verify_rewards_staging.sh` to test an isolated PostgreSQL upgrade
from version 3 to 4, including backfilling an already completed synthetic
attempt, simultaneous replay of its final answer, checking the verified XP
balance, and ensuring all original tables are unchanged. The separate practice
API remains disabled by default and staging-only. Existing practice feedback
and legacy answer exposure mean that these verified XP figures are not yet
appropriate for competitive rankings.

## Phase 5: verified streaks and individual medals

`0005_verified_achievements.sql` adds a partial index for ordered completed
attempt reads. The read-only progress API reports correct-answer streaks in
completion order (then attempt ID and question ordinal), learning-day streaks,
active days, completed lessons today, and the original 15 individual medal
thresholds from ZBR. Best streaks determine achievement unlocks; unfinished
attempts do not count. Medals are deterministic projections of verified history,
not consumable reward records, so reading progress cannot award XP or duplicate
a medal. Joint medals, streak freezes, coins and milestone reward payouts are
not part of this phase.

For this staging implementation calendar days are explicitly UTC. Current
daily streaks remain active through yesterday, as in the original app. The
production per-user timezone policy must be agreed before enabling the feature
for players. Legacy achievements remain untouched. Progress reads use one
repeatable-read, read-only PostgreSQL transaction.

Use `tools/verify_achievements_staging.sh` for fresh restored staging, upgrade
and backfill tests, API and XP tests, then synthetic historical practice on
nonconsecutive days and an incomplete attempt to ensure it is not counted.

## Phase 6: mastery levels (15/15)

`0006_mastery_levels.sql` creates a level catalog, one resumable mastery
attempt per learner/level, and a separate history of every level submission.
Three generic level shells are seeded for staging; the data model supports
level numbers up to 1000. These are not a published curriculum.

`GET /api/azs/levels` reports progression and content availability.
`POST /api/azs/levels/{number}/attempts` accepts a request UUID and optional
nonempty list of section IDs; omitted means all sections. An exact balanced
selection of 10 easy, 3 medium and 2 difficult questions is shuffled, with no
duplicates. Shortage returns a clear error; no lower-difficulty substitution
is performed. A locked level cannot start.

The learner must master 15/15; after a wrong answer that same question remains
current, no solution is disclosed, and a new submission UUID is required to
try again. Repeating the same submission UUID is idempotent. Only a correct
response inserts the canonical mastered-answer row. The next level opens only
after all 15 have been mastered. Level attempts do not have a countdown and
can be resumed; a learner gets one attempt per level (no reset/reward farming).
Practice attempts and their 24-hour limit are unchanged.

Every wrong and correct level submission is retained. The final score is
15/15 and the existing formula grants 155 XP once for the completed level.
Repeated wrong answers do not grant XP. First-try success and all responses
are reported separately; mistakes break the correct-answer streak in
completed levels. No production deployment or competitive mode is enabled.

The existing verified production snapshot has 36 easy questions and no other
difficulties. tools/verify_levels_staging.sh tests the expected shortage,
then adds five artificial shadow-bank questions to the isolated database
(3 medium, 2 difficult) for the full integration test, removes only those
fixtures and synthetic users, and checks that legacy data and the normalized
bank are unchanged. Real curriculum content and editor synchronization remain
necessary before using the map with players.

## Phase 7: private browser preview of mastery levels

The standalone `azs_attempts:app` serves exactly three preview assets under
`/azs-preview/` only when both `AZS_PREVIEW_ENABLED=1` and
`AZS_PRACTICE_ENABLED=1`. The original `server:app` and legacy web frontend are
unchanged. No migration is added. The preview uses the existing levels,
attempts, answers and progress endpoints; it does not calculate its own XP,
change the map locally, or receive answer keys before a successful answer.
The six question types are supported as text controls; question illustrations
and the final product branding are deferred. A lost answer response can be
retried with the identical submission ID and payload until resolved. A fresh
page requires re-entering the temporary key; it is not saved in browser storage.

`tools/run_preview_staging.sh` is intended for the dedicated VPS directory
`~/azs-phase7-preview-code`. It restores the schema only (no real learners,
questions, sessions, images or Telegram data), inserts a fully synthetic
15-question course and one temporary learner, then applies migrations 1–6.
No database or HTTP port is published. The script prints a private SSH tunnel
command and an expiring test key. Keep it running while testing and stop it
with Ctrl+C to remove the disposable containers and internal network. All
preview progress is disposable. Do not send the key in screenshots or use a
production session. If the private tunnel cannot connect, stop and investigate;
do not publish the preview to the Internet.

`python -m unittest discover -s tests -p 'test_*.py' -v` checks the asset
allowlist and the synthetic course. `tools/test_preview_browser.py` is an
optional Playwright browser regression with intercepted API responses. The
manual preview run verifies the actual API and PostgreSQL over the SSH tunnel.

## Phase 8: versioned question-bank administration

Migration 0007 adds active/archive flags, active-only ordering constraints and
primary-section metadata for each immutable question version. Synchronization
locks the legacy course row and validates the whole incoming snapshot before
altering anything. Changed questions append a new public version and private
key, unchanged ones keep their version, and removed questions are archived
rather than deleted. A concurrent new attempt takes a shared course-row lock
before checking freshness and selecting active questions. Existing attempts
continue to use their originally pinned question version and key.

The staging-only admin API permits `editor` and `admin` roles, never students.
`GET /api/azs/admin/bank` reports source and shadow revisions, active questions,
counts and deficits. `POST .../sync` requires the currently observed source
revision. `POST .../difficulty` changes a single difficulty in the legacy
course and synchronizes its new version in the same transaction. Conflict
returns 409; no-op changes do not increment the revision. The preview has a
role-gated bank screen. Full question creation/editing and Word/Excel import
remain in the old panel; wiring that panel's save/import into the new workflow
will be a subsequent step, not an automatic production change.

`tools/run_admin_preview_staging.sh` uses `~/azs-phase8-preview-code`, schema-only
restoration and synthetic content. The new synthetic preview user has an admin
role. `test_bank_admin_staging.py` tests revision conflicts, archives/reorders,
old pinned answers, strict quotas and rollback of malformed changes in a
transaction that is deliberately rolled back. It leaves the synthetic bank
ready for interactive testing. The script prints the SSH tunnel for port
18088 and a new expiring key. Do not mix it with the phase 7 tunnel or old key.
Earlier staging scripts in the repository are for their matching phase commits.

## Combined update from phase 7
Use tools/run_admin_preview_staging.sh in a fresh azs-bundle-preview-code-XXXXXXXXXXXX
directory, port 18089, migrations 1–8. The earlier preview commands target older commits.
Levels 4–1000 are slots in a shared bank. Within each difficulty, questions missed
on their last encounter are prioritized, then unseen items, then older successes.
The editor supports text-based questions. Import accepts the simple Word/Excel
option-table layout with preview and duplicate skipping. Uploaded content and
progress live only in the temporary preview. Never use it to enter a real course.

## Learning bundle 11–15 (staging only)

0009 adds completed/verified response analytics, using the level retry history
instead of counting both canonical and repeated answers. 0010 adds a private
version-pinned review queue and idempotent review answers; these never produce
XP or unlock levels. 0011 adds groups of existing accounts and supports
assigned-teacher read-only analytics. Only admins manage existing account roles
(student, teacher, editor) and groups; they cannot modify an administrator's
role. No passwords, real accounts, Telegram data or legacy progress are copied
to the preview. An assigned teacher can see only their active groups. Analytics
use UTC and first-submission accuracy, with no percentage for empty history.

Run the new isolated preview using the bundle installer. It restores only a
schema, creates synthetic admin/teacher/student accounts, applies all eleven
migrations, verifies idempotence, runs bank and new learning database checks
with rollback, and tests the actual HTTP role boundaries. Three temporary
session keys are printed only in the tmux terminal. Keep the keys private.
The installer does not change the production container, database, or domain.
