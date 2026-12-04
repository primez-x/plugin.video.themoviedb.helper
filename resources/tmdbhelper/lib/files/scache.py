#!/usr/bin/python
# -*- coding: utf-8 -*-
import sqlite3
import jurialmunkey.scache
from jurialmunkey.tmdate import set_timestamp
from tmdbhelper.lib.addon.logger import kodi_log
from tmdbhelper.lib.addon.plugin import get_setting
from tmdbhelper.lib.files.futils import FileUtils
from tmdbhelper.lib.files.dbdata import DATABASE_NAME


class ClosingCursor:
    """ Cursor that also closes the cursor connection on close() """

    def __init__(self, cursor):
        self._cursor = cursor

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def close(self):
        connection = self._cursor.connection
        try:
            self._cursor.close()
        finally:
            connection.close()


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
        Create the database once and mark the cache as checked for this Kodi session.
        The module version takes a lock for each new cache object until a cleanup runs, and cleans up in the foreground.
        DatabaseMaintenance deletes expired rows in the service instead (see delete_expired_rows).
        """
        lastexecuted = f'{self._sc_name}.clean.lastexecuted'
        if self.get_window_property(lastexecuted):
            return
        # The file can exist before the creating thread finishes the table and the WAL mode.
        # _init_database() checks the file inside the lock, so wait for the creating thread there.
        self._init_database()
        self.set_window_property(lastexecuted, str(set_timestamp(0, True)))

    def _init_database(self):
        connection = super()._init_database()
        if connection:
            connection.close()

    def _get_database(self, read_only=False, log_level=1):
        """ Same as the module version, but closes the connection when the pragmas fail, then raises the error """
        timeout = self._db_read_timeout if read_only else self._db_timeout
        try:
            connection = sqlite3.connect(self._db_file, timeout=timeout, isolation_level=None)
        except Exception as error:
            self.kodi_log(f'CACHE: ERROR while retrieving _database: {error}\n{self._sc_name}', log_level)
            return
        try:
            if self._row_factory:
                connection.row_factory = sqlite3.Row
            return self._set_pragmas(connection)
        except BaseException:
            connection.close()
            raise

    def _execute_sql(self, query, data=None, read_only=False):
        """ Same as the module version, but close() on the returned cursor also closes the connection """
        connection = None
        try:
            connection = self._get_database(read_only=read_only)
            if not connection:
                return
            if not data:
                cursor = connection.execute(query)
            elif isinstance(data, list):
                cursor = connection.executemany(query, data)
            else:
                cursor = connection.execute(query, data)
        except sqlite3.OperationalError as operational_exception:
            if connection:
                connection.close()
            self.kodi_log(f'CACHE: database OPERATIONAL ERROR! -- {operational_exception}\n{self._sc_name} -- read_only: {read_only}', 2)
            return
        except Exception as other_exception:
            if connection:
                connection.close()
            self.kodi_log(f'CACHE: database OTHER ERROR! -- {other_exception}\n{self._sc_name} -- read_only: {read_only}', 2)
            return
        return ClosingCursor(cursor)

    def execute_sql_and_close(self, query, data=None):
        cursor = self._execute_sql(query, data)
        if cursor:
            cursor.close()


def delete_expired_rows(db_file, timeout=5.0):
    """
    Delete expired rows from one SimpleCache database with one statement.
    Returns the number of deleted rows, or None when the file is not a SimpleCache database.
    """
    connection = sqlite3.connect(db_file, timeout=timeout, isolation_level=None)
    try:
        columns = {row[1] for row in connection.execute('PRAGMA table_info(simplecache)')}
        if 'expires' not in columns:
            return
        return connection.execute('DELETE FROM simplecache WHERE expires < ?', (set_timestamp(0, True), )).rowcount
    finally:
        connection.close()
