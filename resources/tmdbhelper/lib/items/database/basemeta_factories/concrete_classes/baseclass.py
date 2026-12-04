from jurialmunkey.ftools import cached_property
from tmdbhelper.lib.items.database.basedata import ItemDetailsDatabaseAccess


class ItemDetailsList(ItemDetailsDatabaseAccess):
    conflict_constraint = 'id'
    conditions = 'parent_id=?'  # WHERE conditions
    keys = ()
    row_memo = None  # Dictionary that the base item shares with all routes of the base item

    def get_memo(self, key, func):
        """ Read a value once for each base item and share the value between routes """
        if self.row_memo is None:
            return func()
        try:
            return self.row_memo[key]
        except KeyError:
            value = self.row_memo[key] = func()
            return value

    stored_keys = ('type', )  # Columns that has_stored_rows() compares

    def has_stored_rows(self, **filters):
        """
        Check the stored artwork of the parent before a route query.
        One query reads the distinct type and language combinations of the parent.
        A route with no matching combination returns no rows, so the route needs no query.
        """
        if self.row_memo is None:  # Without a shared memo the presence query would add a query to each route
            return True
        parent_id, *types = self.values
        if not types:
            return True
        stored_rows = self.get_memo(('stored', self.table, parent_id), lambda: self.get_stored_rows(parent_id))
        if stored_rows is None:
            return True
        columns = [(self.stored_keys.index(k), func) for k, func in filters.items()]
        return any(
            row[0] in types and all(func(row[x]) for x, func in columns)
            for row in stored_rows)

    def get_stored_rows(self, parent_id):
        data = self.get_cached_list_values(self.table, (f'DISTINCT {", ".join(self.stored_keys)}', ), (parent_id, ), 'parent_id=?')
        if data is None:
            return
        return [tuple(i) for i in data]

    @property
    def values(self):  # WHERE conditions values for ?
        return (self.parent_id, )

    @property
    def cached_data_table(self):
        return self.table

    @property
    def cached_data_keys(self):
        return self.keys

    def get_cached_data(self):
        return self.get_cached_list_values(self.cached_data_table, self.cached_data_keys, self.values, self.conditions)

    @cached_property
    def cached_data(self):
        return self.get_cached_data()

    def get_configure_mapped_data_list(self, i, k):
        v = i.get(k)
        if not v and k == 'parent_id':
            return self.item_id
        return v

    def configure_mapped_data_list(self, data):
        return [tuple([self.get_configure_mapped_data_list(i, k) for k in self.keys]) for i in data[self.table]]

    def try_cached_data(self, online_data_mapped):
        kwgs = {'conflict_constraint': self.conflict_constraint}
        args = (self.table, self.keys, self.configure_mapped_data_list(online_data_mapped))
        return (self.set_or_update_null_cached_list_values, args, kwgs)
        # args = (self.table, self.keys, self.configure_mapped_data_list(online_data_mapped))
        # return (self.set_cached_list_values, args, {})


class ArtworkDetailsMixin:
    @staticmethod
    def image_path_func(v):
        return v

    stored_keys = ('type', 'iso_language', 'iso_country')

    @staticmethod
    def is_value(value):
        return lambda i: value is not None and i == value

    def has_stored_language(self, iso_language):
        return self.has_stored_rows(iso_language=self.is_value(iso_language))

    def get_cached_data_by_iso_country(self):
        iso_country = self.common_apis.tmdb_api.iso_country
        if not self.has_stored_rows(iso_country=self.is_value(iso_country)):
            return []
        conditions = f'iso_country=? AND {self.conditions}'
        values = (iso_country, *self.values)
        return self.get_cached_list_values(self.cached_data_table, self.cached_data_keys, values, conditions)

    def get_cached_data_by_iso_language(self):
        iso_language = self.common_apis.tmdb_api.iso_language
        if not self.has_stored_language(iso_language):
            return []
        conditions = f'iso_language=? AND {self.conditions}'
        values = (iso_language, *self.values)
        return self.get_cached_list_values(self.cached_data_table, self.cached_data_keys, values, conditions)

    def get_cached_data_by_language(self):
        return self.get_cached_data_by_iso_country() or self.get_cached_data_by_iso_language()

    def get_cached_data_by_english(self):
        if not self.has_stored_language('en'):
            return []
        conditions = f'iso_language=? AND {self.conditions}'
        values = ('en', *self.values)
        return self.get_cached_list_values(self.cached_data_table, self.cached_data_keys, values, conditions)

    def get_cached_data_by_null(self):
        if not self.has_stored_rows(iso_language=lambda i: i is None or i == 'xx'):
            return []
        conditions = f'(iso_language IS NULL OR iso_language="xx") AND {self.conditions}'
        return self.get_cached_list_values(self.cached_data_table, self.cached_data_keys, self.values, conditions)

    def get_cached_data(self):
        return self.get_cached_data_by_language() or self.get_cached_data_by_english() or self.get_cached_data_by_null()
