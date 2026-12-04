from tmdbhelper.lib.items.database.basemeta_factories.concrete_classes.baseclass import ItemDetailsList


LASTPLAYED_KEY = 'MAX(ifnull(last_watched_at, ""), ifnull(playback_paused_at, "")) as lastplayed'


class SimpleCache(ItemDetailsList):
    table = 'simplecache'
    conditions = 'id=? LIMIT 1'
    shared_keys = (
        'plays', 'watched_episodes', 'aired_episodes', 'playback_progress',
        'favorites_rank', 'watchlist_rank', 'collection_last_collected_at', LASTPLAYED_KEY,
    )

    @property
    def values(self):  # WHERE conditions values for ?
        return (self.item_id, )

    def get_cached_data(self):
        """ Read every Trakt column of the item with one query and share the row between routes """
        return self.get_memo(
            ('row', self.table, self.item_id),
            lambda: self.get_cached_list_values(self.cached_data_table, self.shared_keys, self.values, self.conditions))


class PlayCount(SimpleCache):
    keys = ('plays', )


class WatchedCount(SimpleCache):
    keys = ('watched_episodes', )


class AiredCount(SimpleCache):
    keys = ('aired_episodes', )


class PlayProgress(SimpleCache):
    keys = ('playback_progress', )


class FavoritesRank(SimpleCache):
    keys = ('favorites_rank', )


class WatchlistRank(SimpleCache):
    keys = ('watchlist_rank', )


class CollectedDate(SimpleCache):
    keys = ('collection_last_collected_at', )


class LastPlayed(SimpleCache):
    keys = ('last_watched_at', 'playback_paused_at')
    cached_data_keys = (LASTPLAYED_KEY, )
