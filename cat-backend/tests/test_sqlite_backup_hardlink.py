from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


class SnapshotTests(unittest.TestCase):
    def test_restore_rejects_hard_link_to_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'source.db'
            alias = source.with_name('alias.db')
            with closing(sqlite3.connect(source)) as db, db:
                db.execute('CREATE TABLE fixture (value INTEGER)')
                db.execute('INSERT INTO fixture VALUES (42)')
            os.link(source, alias)

            result = subprocess.run(
                [sys.executable, str(Path(__file__).resolve().parents[2] / 'scripts' / 'sqlite_backup.py'),
                 str(source), str(alias), '--replace'],
                capture_output=True, text=True, timeout=5,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Source and destination must differ', result.stderr)
            with closing(sqlite3.connect(source)) as db:
                self.assertEqual(db.execute('SELECT value FROM fixture').fetchall(), [(42,)])
