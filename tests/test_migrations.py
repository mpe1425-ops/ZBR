import tempfile
import unittest
from pathlib import Path

from azs_migrate import (
    MigrationError, load_migrations, pending_migrations, require_staging,
)


class MigrationTests(unittest.TestCase):
    def make_files(self, files):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for name, body in files.items():
            (root / name).write_bytes(body)
        return root

    def test_baseline_shipped(self):
        migrations = load_migrations()
        self.assertEqual(migrations[0].name, "0001_baseline")
        self.assertEqual(len(migrations[0].checksum), 64)

    def test_line_endings_have_same_checksum(self):
        a = load_migrations(self.make_files({"0001_one.sql": b"SELECT 1;\n"}))
        b = load_migrations(self.make_files({"0001_one.sql": b"SELECT 1;\r\n"}))
        self.assertEqual(a[0].checksum, b[0].checksum)

    def test_sort_and_idempotency(self):
        migrations = load_migrations(self.make_files({
            "0002_two.sql": b"SELECT 2;",
            "0001_one.sql": b"SELECT 1;",
        }))
        self.assertEqual([x.version for x in migrations], [1, 2])
        history = [(x.version, x.name, x.checksum) for x in migrations]
        self.assertEqual(pending_migrations(migrations, []), migrations)
        self.assertEqual(pending_migrations(migrations, history[:1]), migrations[1:])
        self.assertEqual(pending_migrations(migrations, history), [])

    def test_invalid_filenames_and_sequence(self):
        for files in (
            {},
            {"0002_two.sql": b"SELECT 2;"},
            {"0001_a.sql": b"SELECT 1;", "0001_b.sql": b"SELECT 2;"},
            {"random.sql": b"SELECT 1;"},
            {"0001_empty.sql": b"  "},
        ):
            with self.subTest(files=files), self.assertRaises(MigrationError):
                load_migrations(self.make_files(files))

    def test_reject_modified_unknown_or_missing_history(self):
        migrations = load_migrations()
        m = migrations[0]
        for rows in (
            [(m.version, m.name, "x" * 64)],
            [(1, "wrong_name", m.checksum)],
            [(2, m.name, m.checksum)],
            [(m.version, m.name, m.checksum), (2, "unknown", m.checksum)],
        ):
            with self.subTest(rows=rows), self.assertRaises(MigrationError):
                pending_migrations(migrations, rows)

    def test_production_and_unconfirmed_targets_are_blocked(self):
        for database, confirmation in (
            ("zbr", "zbr"), ("zbr", "azs_staging"),
            ("azs_staging", None), ("test", "test"),
        ):
            with self.subTest(database=database, confirmation=confirmation), self.assertRaises(MigrationError):
                require_staging(database, confirmation)
        require_staging("azs_staging", "azs_staging")


if __name__ == "__main__":
    unittest.main()
