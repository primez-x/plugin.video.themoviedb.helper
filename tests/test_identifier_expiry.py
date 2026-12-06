"""
Expiry of the stored TMDb match of a playing or focused item (the identifier table).

Failure mode: the matches share one expiry for the whole table, and each new match moves that expiry
30 days ahead. With daily use the table never expires, so a wrong title match is kept forever.
Each match must be looked up again 90 days after it was stored. A match that the user set by hand is kept.
"""
import tempfile
import unittest
from unittest import mock

import kodistubs

kodistubs.install()

from tmdbhelper.lib.query.database.database import FindQueriesDatabase  # noqa: E402
from tmdbhelper.lib.monitor.common import CommonMonitorDetails  # noqa: E402

DAY = 24 * 60 * 60
START = 1_800_000_000


class IdentifierExpiryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='tmdbhelper-identifier-')
        self.addCleanup(folder.cleanup)
        self.now = START
        self.enterContext(mock.patch.object(FindQueriesDatabase, '_basefolder', folder.name + '/'))
        self.enterContext(mock.patch.object(FindQueriesDatabase, 'get_window_property', lambda self, name: ''))
        self.enterContext(mock.patch.object(FindQueriesDatabase, 'current_time', property(lambda db: self.now)))
        self.database = FindQueriesDatabase()

    def at_day(self, day):
        self.now = START + day * DAY

    def match(self, item_id):
        identifier = self.database.get_identifier(item_id)
        return identifier.tmdb_id if identifier else None

    def test_title_match_is_looked_up_again_after_90_days(self):
        self.database.set_identifier('movies.Alien', 348, 'movie')
        self.at_day(60)
        self.database.set_identifier('movies.Aliens', 679, 'movie')
        self.at_day(85)
        self.database.set_identifier('movies.Alien 3', 8077, 'movie')
        self.assertEqual(self.match('movies.Alien'), 348)
        self.at_day(91)
        self.assertIsNone(self.match('movies.Alien'))
        self.assertEqual(self.match('movies.Alien 3'), 8077)

    def test_match_set_by_hand_is_kept(self):
        CommonMonitorDetails.set_identifier_details(
            monitor_with(self.database), 'movies.Alien', 348, 'movie', is_manual=True)
        self.at_day(400)
        self.assertEqual(self.match('movies.Alien'), 348)

    def test_reset_deletes_the_match(self):
        self.database.set_identifier('movies.Alien', 348, 'movie')
        self.database.del_identifier('movies.Alien')
        self.assertIsNone(self.match('movies.Alien'))
        self.database.set_identifier('movies.Alien', 679, 'movie')
        self.assertEqual(self.match('movies.Alien'), 679)


def monitor_with(database):
    """ A monitor with the query database of the test """
    monitor = CommonMonitorDetails.__new__(CommonMonitorDetails)
    monitor.query_database = database
    return monitor


if __name__ == '__main__':
    unittest.main()
