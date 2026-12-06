"""
Sync of provider data (Trakt watched, collection and others) into the item database.

Failure modes:
- The sync clears the old values and writes the new values in separate transactions. A list that reads
  between the two writes sees nothing watched, and a write that fails after the clear loses the old values.
- Each sync() call waits for the named sync lock before it checks that the data is current, so a list that
  only reads current data waits up to 300 s while another sync runs.
"""
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest import mock

import kodistubs

kodistubs.install()

from tmdbhelper.lib.files import locker  # noqa: E402
from tmdbhelper.lib.files.dbdata import Database  # noqa: E402
from tmdbhelper.lib.sync.datatype import DataType  # noqa: E402

KEYS = ('watched', 'plays')


class SyncCache(Database):
    database_version = 1

    @property
    def database_tables(self):
        return {'simplecache': {
            'id': {'data': 'TEXT PRIMARY KEY'},
            'item_type': {'data': 'TEXT'},
            'watched': {'data': 'TEXT'},
            'plays': {'data': 'INTEGER'},
        }}


class SyncItem:
    base_table_keys = KEYS
    table_keys = ('item_type', *KEYS)

    def __init__(self, data):
        self.data = data


class SyncData:
    def __init__(self, cache):
        self.cache = cache
        self.window = types.SimpleNamespace(get_property=lambda *args, **kwargs: '')


class LastActivities:
    def __init__(self, expired):
        self.expired = expired

    def is_expired(self, timestamp, keys=None):
        return self.expired.pop(0)


class SyncWatched(DataType):
    method = 'watched'
    last_activities_key = 'watched_at'
    response = None

    def __init__(self, cache, expired=()):
        super().__init__(SyncData(cache), 'movie', types.SimpleNamespace(provider_id='test'))
        self.activities = LastActivities(list(expired))
        self.stored = 0

    def get_last_activities(self):
        return self.activities

    @property
    def timestamp(self):
        return 0

    def sync_func(self):
        return self.response

    def get_syncitem(self, meta):
        return SyncItem({tmdb_id: ('movie', watched, plays) for tmdb_id, watched, plays in meta})

    def store_last_activity(self):
        self.stored += 1


class Dialog:
    heading = ''

    def create(self):
        return

    def update(self, *args, **kwargs):
        return

    def close(self):
        return


class SyncDataTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='tmdbhelper-sync-')
        self.addCleanup(folder.cleanup)
        with mock.patch.object(SyncCache, 'get_window_property', lambda self, name: ''):
            self.cache = SyncCache(folder=folder.name + '/', filename='sync.db')
        dialog = types.ModuleType('tmdbhelper.lib.addon.dialog')
        dialog.DialogProgressSyncBG = Dialog
        self.enterContext(mock.patch.dict(sys.modules, {'tmdbhelper.lib.addon.dialog': dialog}))
        self.sync = SyncWatched(self.cache)
        self.sync.response = [('1', '2026-01-01', 1), ('2', '2026-01-02', 3)]
        self.assertTrue(self.sync.sync_data())

    def read(self):
        """ Read the watched values in a separate connection, like a list in another thread """
        connection = sqlite3.connect(self.cache._db_file)
        try:
            return dict(connection.execute('SELECT id, watched FROM simplecache ORDER BY id').fetchall())
        finally:
            connection.close()

    def test_readers_never_see_the_cleared_values(self):
        seen = []
        set_many_values = self.cache.set_many_values

        def read_then_write(*args, **kwargs):
            seen.append(self.read())
            return set_many_values(*args, **kwargs)

        self.sync.response = [('1', '2026-02-01', 2)]
        with mock.patch.object(self.cache, 'set_many_values', read_then_write):
            self.assertTrue(self.sync.sync_data())
        self.assertEqual(seen, [{'1': '2026-01-01', '2': '2026-01-02'}])
        self.assertEqual(self.read(), {'1': '2026-02-01', '2': None})

    def test_failed_write_keeps_the_old_values(self):
        self.sync.response = [('1', '2026-02-01', 2)]
        with mock.patch.object(self.cache, 'database_execute', self.fail_updates(self.cache.database_execute)):
            self.assertFalse(self.sync.sync_data())
        self.assertEqual(self.read(), {'1': '2026-01-01', '2': '2026-01-02'})

    @staticmethod
    def fail_updates(database_execute):
        def wrapper(cursor, query, data=None):
            if query.startswith('UPDATE') and 'ifnull' in query:
                return  # database_execute logs an OperationalError and returns None
            return database_execute(cursor, query, data)
        return wrapper

    def test_empty_response_clears_the_values(self):
        self.sync.response = []
        self.assertTrue(self.sync.sync_data())
        self.assertEqual(self.read(), {'1': None, '2': None})


class SyncLockTest(unittest.TestCase):
    def setUp(self):
        self.locks = []
        test = self

        class Mutex:
            def __init__(self, name, timeout=10, polling=0.05, kodi_log=None):
                test.locks.append(name)
                self.lockstate = name

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return

        self.enterContext(mock.patch.object(locker, 'SQLiteMutex', Mutex))
        cache = types.SimpleNamespace(_db_file='sync.db')
        self.make = lambda *expired: SyncWatched(cache, expired)

    def test_current_data_does_not_take_the_sync_lock(self):
        sync = self.make(False)
        self.assertTrue(sync.sync())
        self.assertEqual(self.locks, [])

    def test_expired_data_syncs_in_the_lock(self):
        sync = self.make(True, True)
        with mock.patch.object(SyncWatched, 'sync_data', lambda self: True):
            self.assertTrue(sync.sync())
        self.assertEqual(len(self.locks), 1)
        self.assertEqual(sync.stored, 1)

    def test_sync_finished_by_another_process_is_not_repeated(self):
        sync = self.make(True, False)  # Expired before the lock, current after the lock
        with mock.patch.object(SyncWatched, 'sync_data', side_effect=AssertionError('synced twice')):
            self.assertTrue(sync.sync())
        self.assertEqual(len(self.locks), 1)
        self.assertEqual(sync.stored, 0)


if __name__ == '__main__':
    unittest.main()
