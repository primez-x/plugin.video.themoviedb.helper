#!/usr/bin/python
# -*- coding: utf-8 -*-
import sqlite3
import jurialmunkey.scache
from jurialmunkey.tmdate import set_timestamp
from tmdbhelper.lib.addon.logger import kodi_log
from tmdbhelper.lib.addon.plugin import get_setting
from tmdbhelper.lib.files.futils import FileUtils
from tmdbhelper.lib.files.dbdata import DATABASE_NAME, vacuum_if_fragmented


SIMPLECACHE_COLUMNS = {'id', 'expires', 'data', 'checksum'}


class SimpleCache(jurialmunkey.scache.SimpleCache):
    _basefolder = get_setting('cache_location', 'str') or ''
    _fileutils = FileUtils()  # Import to use plugin addon_data folder not the module one

    @staticmethod
    def kodi_log(msg, level=0):
        kodi_log(msg, level)

    def __init__(self, folder=None, filename=None):
        folder = folder or DATABASE_NAME
        super().__init__(folder=folder, filename=filename)

    def check_cleanup(self):
        """
        Primez: Create the database once and mark the cache as checked for this Kodi session.
        The module version deletes expired rows one by one and runs VACUUM in the foreground of the first
        cache object after each interval. DatabaseMaintenance deletes expired rows in the service instead
        (see delete_expired_rows).
        """
        lastexecuted = f'{self._sc_name}.clean.lastexecuted'
        if self.get_window_property(lastexecuted):
            return
        # The file can exist before the creating thread finishes the table and the WAL mode.
        # _init_database() creates the tables inside the lock, so wait for the creating thread there.
        self._init_database()
        self.set_window_property(lastexecuted, str(set_timestamp(0, True)))

    def vacuum(self):
        """ Primez: VACUUM only a fragmented file, with temporary data in a file instead of RAM """
        try:
            with self.session() as connection:
                return vacuum_if_fragmented(connection, self._db_file)
        except Exception as database_exception:
            self.kodi_log(f'CACHE: database VACUUM ERROR! -- {database_exception}\n{self._sc_name}', 2)
            return False


def delete_expired_rows(db_file, timeout=5.0):
    """
    Primez: Delete expired rows from one SimpleCache database with one statement.
    Returns the number of deleted rows, or None when the file is not a SimpleCache database.
    """
    connection = sqlite3.connect(db_file, timeout=timeout, isolation_level=None)
    try:
        columns = {row[1] for row in connection.execute('PRAGMA table_info(simplecache)')}
        if not SIMPLECACHE_COLUMNS.issubset(columns):
            return
        return connection.execute('DELETE FROM simplecache WHERE expires < ?', (set_timestamp(0, True), )).rowcount
    finally:
        connection.close()
