"""VACUUM memory use and VACUUM gate of the item database helpers."""
import importlib
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest import mock

import kodistubs

kodistubs.install()


def load_dbdata():
    """ dbdata needs two Kodi-only names that the shared stubs do not define """
    plugin = types.ModuleType('tmdbhelper.lib.addon.plugin')
    plugin.__dict__.update(sys.modules['tmdbhelper.lib.addon.plugin'].__dict__)
    plugin.get_version = lambda: 'test'
    futils = types.ModuleType('tmdbhelper.lib.files.futils')
    futils.FileUtils = object
    modules = {'tmdbhelper.lib.addon.plugin': plugin, 'tmdbhelper.lib.files.futils': futils}
    with mock.patch.dict(sys.modules, modules):
        sys.modules.pop('tmdbhelper.lib.files.dbdata', None)
        return importlib.import_module('tmdbhelper.lib.files.dbdata')


dbdata = load_dbdata()

TEMP_STORE_MEMORY = 2


def make_database(path):
    """ Delete a third of the rows. Small rows leave half empty pages, big rows free overflow pages """
    connection = sqlite3.connect(path, isolation_level=None)
    connection.execute('CREATE TABLE small (id INTEGER PRIMARY KEY, data BLOB)')
    connection.execute('CREATE TABLE big (id INTEGER PRIMARY KEY, data BLOB)')
    connection.execute('BEGIN')
    connection.executemany('INSERT INTO small VALUES (?, ?)', ((i, b'x' * 300) for i in range(3000)))
    connection.executemany('INSERT INTO big VALUES (?, ?)', ((i, b'y' * 9000) for i in range(40)))
    connection.execute('COMMIT')
    connection.execute('DELETE FROM small WHERE id % 3 = 0')
    connection.execute('DELETE FROM big WHERE id % 3 = 0')
    return connection


class VacuumTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='tmdbhelper-vacuum-')
        self.addCleanup(folder.cleanup)
        self.connection = make_database(os.path.join(folder.name, 'test.db'))
        self.addCleanup(self.connection.close)

    def test_connection_pragmas_do_not_keep_temporary_data_in_memory(self):
        # VACUUM builds the compacted copy in temporary storage: memory storage costs the size of the database in RAM
        dbdata.DatabaseCore.set_pragmas(object(), self.connection)
        self.assertNotEqual(self.connection.execute('PRAGMA temp_store').fetchone()[0], TEMP_STORE_MEMORY)

    def test_vacuum_runs_with_temporary_data_in_file(self):
        statements = []
        self.connection.execute('PRAGMA temp_store=MEMORY')
        self.connection.set_trace_callback(statements.append)
        self.assertTrue(dbdata.vacuum_if_fragmented(self.connection, 'test.db', ratio=0))
        self.assertEqual(self.connection.execute('PRAGMA temp_store').fetchone()[0], 1)
        vacuum_at = statements.index('VACUUM')
        self.assertIn('PRAGMA temp_store=FILE', statements[:vacuum_at])

    def test_vacuum_gate_opens_when_a_third_of_the_rows_are_deleted(self):
        page_count = self.connection.execute('PRAGMA page_count').fetchone()[0]
        freelist_count = self.connection.execute('PRAGMA freelist_count').fetchone()[0]
        self.assertGreater(freelist_count / page_count, 0.05)  # Free pages are only a small part of what VACUUM reclaims
        self.assertLess(freelist_count / page_count, 0.20)
        self.assertTrue(dbdata.vacuum_if_fragmented(self.connection, 'test.db'))
        self.assertLess(self.connection.execute('PRAGMA page_count').fetchone()[0], page_count * 0.7)

    def test_vacuum_gate_stays_closed_for_a_compact_database(self):
        self.connection.execute('VACUUM')
        self.assertFalse(dbdata.vacuum_if_fragmented(self.connection, 'test.db'))


if __name__ == '__main__':
    unittest.main()
