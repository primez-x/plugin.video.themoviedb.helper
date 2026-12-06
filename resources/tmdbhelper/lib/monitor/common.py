import threading
import xbmcgui
from jurialmunkey.ftools import cached_property
from tmdbhelper.lib.addon.logger import kodi_try_except
from tmdbhelper.lib.addon.plugin import get_condvisibility, get_setting
from tmdbhelper.lib.api.contains import CommonContainerAPIs
from tmdbhelper.lib.monitor.ratings import MonitorPartialRatings
from tmdbhelper.lib.query.database.identifier import IDENTIFIER_EXPIRY, IDENTIFIER_MANUAL_EXPIRY
from jurialmunkey.window import WindowPropertySetter


class _HomeWindowHandle(threading.local):
    """ The Window(10000) handle of one thread. The monitor threads do not share one handle """
    window = None
    generation = 0


_home_window_handle = _HomeWindowHandle()
_home_window_generation = 0  # reset_home_window() changes the value, so each thread makes a fresh handle


def get_home_window():
    """ Return the Window(10000) handle of the calling thread, or None when Kodi cannot give a handle """
    handle, generation = _home_window_handle, _home_window_generation
    if handle.window is not None and handle.generation == generation:
        return handle.window
    try:
        window = xbmcgui.Window(10000)
    except RuntimeError:
        return
    handle.window, handle.generation = window, generation
    return window


def reset_home_window():
    """ Drop the Window(10000) handle of every thread. Call when the service starts or after a handle error """
    global _home_window_generation
    _home_window_generation += 1


class HomeWindowPropertySetter(WindowPropertySetter):
    """ Reuse the Window(10000) handle of the thread for every Home window property read and write.
    Each new handle and each property call waits for the Kodi GUI lock, so one handle saves half the waits """

    def get_window(self, use_current_window=False, get_dialog=False):
        if use_current_window or self.window_id != 10000:
            return super().get_window(use_current_window, get_dialog)
        return get_home_window()


class CommonMonitorDetails(CommonContainerAPIs):
    @cached_property
    def lidc(self):
        from tmdbhelper.lib.items.database.listitem import ListItemDetails
        lidc = ListItemDetails(self)
        lidc.cache_refresh = None
        lidc.cache_translations = False
        lidc.extendedinfo = True
        lidc.parent_params = {}
        return lidc

    @kodi_try_except('lib.monitor.common get_tmdb_id')
    def get_tmdb_id(self, tmdb_type, imdb_id=None, query=None, year=None, episode_year=None):
        return self.query_database.get_tmdb_id(
            tmdb_type=tmdb_type,
            imdb_id=imdb_id if imdb_id and imdb_id.startswith('tt') else None,
            query=query,
            year=year,
            episode_year=episode_year,
        )

    @kodi_try_except('lib.monitor.common get_tmdb_id_multi')
    def get_tmdb_id_multi(self, tmdb_type=None, imdb_id=None, query=None, year=None, episode_year=None):
        return self.query_database.get_tmdb_id(
            tmdb_type=tmdb_type,
            imdb_id=imdb_id if imdb_id and imdb_id.startswith('tt') else None,
            query=query,
            year=year,
            episode_year=episode_year,
            use_multisearch=True
        )

    @kodi_try_except('lib.monitor.common get_tmdb_id_parent')
    def get_tmdb_id_parent(self, tmdb_id, item_type, season=None, episode=None, imdb_id=None, tvdb_id=None):
        if item_type != 'episode':
            return tmdb_id
        return self.query_database.get_episode_parent_id(
            tmdb_id=tmdb_id,
            season=season,
            episode=episode,
            imdb_id=imdb_id,
            tvdb_id=tvdb_id,
        )

    @kodi_try_except('lib.monitor.common get_identifier_details')
    def get_identifier_details(self, identifier):
        return self.query_database.get_identifier(identifier)

    @kodi_try_except('lib.monitor.common set_identifier_details')
    def set_identifier_details(self, identifier, tmdb_id, tmdb_type, is_manual=False):
        """ Looked up matches are checked again after IDENTIFIER_EXPIRY. Matches set by the user are kept """
        expiry = IDENTIFIER_MANUAL_EXPIRY if is_manual else IDENTIFIER_EXPIRY
        return self.query_database.set_identifier(identifier, tmdb_id, tmdb_type, expiry=expiry)

    @kodi_try_except('lib.monitor.common del_identifier_details')
    def del_identifier_details(self, identifier):
        return self.query_database.del_identifier(identifier)

    @property
    def is_ratings_enabled(self):
        if not get_setting('use_online_ratings'):
            return False
        return get_condvisibility('!Skin.HasSetting(TMDbHelper.DisableRatings)')

    @property
    def ratings_mode(self):
        """Details requests prewarm ratings in the item detail service for get_partial_ratings()."""
        return 'prewarm' if self.is_ratings_enabled else None

    def get_partial_ratings(self, tmdb_type, tmdb_id, season=None, episode=None, is_current=None):
        return MonitorPartialRatings(self.lidc, tmdb_type, tmdb_id, season, episode, is_current)


class CommonMonitorItem:
    def __init__(self, common_monitor_functions_instance, item):
        self.common_monitor_functions_instance = common_monitor_functions_instance
        self.properties = set()
        self.item = item

    def set_single_property(self, key, dictionary):
        if not isinstance(dictionary, dict):
            return
        if key not in dictionary:
            return
        if dictionary[key] in (None, ''):
            return
        self.common_monitor_functions_instance.set_property(key, dictionary[key])
        self.properties.add(key)

    def update_property(self, key, value):
        self.common_monitor_functions_instance.set_property(key, value)
        self.properties.add(key)

    def set_property(self, key, value):
        if key in self.properties:
            return
        self.update_property(key, value)

    def clear_property(self, key):
        self.common_monitor_functions_instance.clear_property(key)
        self.properties.discard(key)

    @cached_property
    def cast(self):
        return self.item.get('cast') or []

    @cached_property
    def art(self):
        return self.item.get('art') or {}

    @cached_property
    def ratings(self):
        return self.item.get('ratings') or {}

    @cached_property
    def infolabels(self):
        infolabels = self.item.get('infolabels') or {}
        return infolabels

    @cached_property
    def infoproperties(self):
        return self.item.get('infoproperties') or {}

    @cached_property
    def unique_ids(self):  # TODO: DOUBLE CHECK CORRECT?
        return self.item.get('unique_ids') or {}

    @cached_property
    def duration(self):
        return self.infolabels.get('duration')

    @cached_property
    def premiered(self):
        return self.infolabels.get('premiered')

    def set_info_properties(self, dictionary: dict, affix=None):
        if not dictionary:
            return

        if not isinstance(dictionary, dict):
            return

        for k, v in dictionary.items():
            if v is None:
                continue

            if affix:
                k = f'{k}_{affix}'

            if isinstance(v, list):
                self.set_property(k, ' / '.join(v))
                continue

            if isinstance(v, dict):
                continue

            self.set_property(k, v)

    def set_rating_property(self):
        rating = self.infolabels.get('rating')
        if rating is None:
            return
        self.set_property('rating', f'{rating:.1f}')

    def set_properties(self):
        self.set_info_properties(self.art)
        self.set_info_properties(self.unique_ids, affix='id')
        self.set_single_property('premiered', self.infoproperties)  # Set Premiered first from infoproperties to ensure correct formatting for shortdate
        self.set_rating_property()
        self.set_info_properties(self.infolabels)
        self.set_info_properties(self.infoproperties)

    def clear_properties(self, ignore_keys=None):
        for k in self.properties - (ignore_keys or set()):
            self.clear_property(k)


class CommonMonitorFunctions(HomeWindowPropertySetter, CommonMonitorDetails):
    def __init__(self):
        self.cur_item_instance = None
        self.pre_item_instance = None
        self.cur_ratings_item_instance = None
        self.pre_ratings_item_instance = None
        self.property_prefix = 'ListItem'
        self.last_set_properties = {}  # Primez: {key: value} that this monitor last set on its window
        self.property_lock = threading.Lock()
        super().__init__()

    def clear_property(self, key):
        key = f'{self.property_prefix}.{key}'
        with self.property_lock:  # Primez: The service thread and the ratings thread share last_set_properties
            self.last_set_properties.pop(key, None)
            self.get_property(key, clear_property=True)

    def set_property(self, key, value):
        key = f'{self.property_prefix}.{key}'
        with self.property_lock:  # Primez: The cache check and the window write are one step
            if value is None:
                self.last_set_properties.pop(key, None)
                self.get_property(key, clear_property=True)
                return
            value = f'{value}'
            if self.last_set_properties.get(key) == value:  # Primez: Each Kodi property call waits for the GUI lock
                return
            self.last_set_properties[key] = value
            self.get_property(key, set_property=value)

    @kodi_try_except('lib.monitor.common set_properties')
    def set_properties(self, item):
        self.pre_item_instance = self.cur_item_instance
        self.cur_item_instance = CommonMonitorItem(self, item)
        self.cur_item_instance.set_properties()
        if not self.pre_item_instance:
            return
        self.pre_item_instance.clear_properties(ignore_keys=self.cur_item_instance.properties)

    @kodi_try_except('lib.monitor.common set_ratings_properties')
    def set_ratings_properties(self, item):
        self.pre_ratings_item_instance = self.cur_ratings_item_instance
        self.cur_ratings_item_instance = CommonMonitorItem(self, item)
        self.cur_ratings_item_instance.set_info_properties(self.cur_ratings_item_instance.ratings)
        if not self.pre_ratings_item_instance:
            return
        self.pre_ratings_item_instance.clear_properties(ignore_keys=self.cur_ratings_item_instance.properties)

    @kodi_try_except('lib.monitor.common clear_properties')
    def clear_properties(self):
        with self.property_lock:
            self.last_set_properties.clear()  # Primez: The properties below are cleared, and a later value is set again
        if self.cur_item_instance:
            self.cur_item_instance.clear_properties()
            self.cur_item_instance = None
            self.pre_item_instance = None

        if self.cur_ratings_item_instance:
            self.cur_ratings_item_instance.clear_properties()
            self.cur_ratings_item_instance = None
            self.pre_ratings_item_instance = None
