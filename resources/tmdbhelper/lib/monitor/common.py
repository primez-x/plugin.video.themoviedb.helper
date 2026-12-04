from jurialmunkey.ftools import cached_property
from tmdbhelper.lib.addon.logger import kodi_try_except, kodi_log
from tmdbhelper.lib.files.futils import validate_join
from tmdbhelper.lib.api.contains import CommonContainerAPIs
from jurialmunkey.window import WindowPropertySetter
import threading
import xbmcgui
import xbmcvfs
import json


TVDB_AWARDS_KEYS = {
    'Academy Awards': 'academy',
    'Golden Globe Awards': 'goldenglobe',
    'MTV Movie & TV Awards': 'mtv',
    'Critics\' Choice Awards': 'criticschoice',
    'Primetime Emmy Awards': 'emmy',
    'Screen Actors Guild Awards': 'sag',
    'BAFTA Awards': 'bafta'}


_awards_data = None  # Awards data read once for the process and shared by every monitor (read only)


def get_awards_data():
    global _awards_data
    if _awards_data is not None:
        return _awards_data
    try:
        filepath = validate_join('special://home/addons/plugin.video.themoviedb.helper/resources/jsondata/', 'awards.json')
        with xbmcvfs.File(filepath, 'r') as file:
            _awards_data = json.load(file)
        return _awards_data
    except (IOError, json.JSONDecodeError):
        kodi_log('ERROR: Failed to load awards data!')
        return {'movie': {}, 'tv': {}}


class CommonMonitorDetails(CommonContainerAPIs):
    def __init__(self):
        self.imdb_top250 = {}

    @cached_property
    def lidc(self):
        from tmdbhelper.lib.items.database.listitem import ListItemDetails
        lidc = ListItemDetails(self)
        lidc.cache_refresh = None
        lidc.cache_translations = False
        lidc.extendedinfo = True
        lidc.parent_params = {}
        return lidc

    def get_awards_data(self):
        return get_awards_data()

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
    def get_tmdb_id_parent(self, tmdb_id, item_type, season=None, episode=None):
        return self.query_database.get_trakt_id(
            id_value=tmdb_id,
            id_type='tmdb',
            item_type=item_type,
            output_type='tmdb',
            season=season,
            episode=episode
        )

    @kodi_try_except('lib.monitor.common get_identifier_details')
    def get_identifier_details(self, identifier):
        return self.query_database.get_identifier(identifier)

    @kodi_try_except('lib.monitor.common set_identifier_details')
    def set_identifier_details(self, identifier, tmdb_id, tmdb_type):
        return self.query_database.set_identifier(identifier, tmdb_id, tmdb_type)

    @kodi_try_except('lib.monitor.common del_identifier_details')
    def del_identifier_details(self, identifier):
        return self.query_database.del_identifier(identifier)

    def get_tvdb_awards(self, tmdb_type, tmdb_id):
        info = {}
        try:
            awards = self.all_awards[tmdb_type][str(tmdb_id)]
        except(KeyError, TypeError, AttributeError):
            return info
        for t in ['awards_won', 'awards_nominated']:
            item_awards = awards.get(t)
            if not item_awards:
                continue
            all_awards, all_awards_cr = [], []
            for cat, lst in item_awards.items():
                all_awards_cr.append(f'[CR]{cat}' if all_awards else cat)
                all_awards_cr += lst
                all_awards += [(f'{cat} {i}') for i in lst]
                try:
                    info[f'{TVDB_AWARDS_KEYS[cat]}_{t}'] = len(lst)
                except(KeyError, TypeError, AttributeError):
                    continue
            if all_awards:
                info[f'total_{t}'] = len(all_awards)
                info[t] = ' / '.join(all_awards)
                info[f'{t}_cr'] = '[CR]'.join(all_awards_cr)
        return info

    def get_detailed_ratings(self, tmdb_type, tmdb_id):
        from tmdbhelper.lib.items.database.baseview_factories.concrete_classes.ratings import RatingsDict
        sync = RatingsDict(common_apis=self)
        sync.tmdb_type = tmdb_type
        sync.tmdb_id = tmdb_id
        return sync.data or {}

    def get_all_ratings(self, tmdb_type, tmdb_id, season=None, episode=None):
        info = {}
        info.update(self.get_detailed_ratings(tmdb_type, tmdb_id))
        info.update(self.get_tvdb_awards(tmdb_type, tmdb_id))
        return info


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

    def set_properties(self):
        self.set_info_properties(self.art)
        self.set_info_properties(self.unique_ids, affix='id')
        self.set_single_property('premiered', self.infoproperties)  # Set Premiered first from infoproperties to ensure correct formatting for shortdate
        self.set_info_properties(self.infolabels)
        self.set_info_properties(self.infoproperties)

    def clear_properties(self, ignore_keys=None):
        for k in self.properties - (ignore_keys or set()):
            self.clear_property(k)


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
    """ Reuse the Window(10000) handle of the thread for every Home window property read and write """

    def get_window(self, use_current_window=False, get_dialog=False):
        if use_current_window or self.window_id != 10000:
            return super().get_window(use_current_window, get_dialog)
        return get_home_window()


class CommonMonitorFunctions(HomeWindowPropertySetter, CommonMonitorDetails):
    def __init__(self):
        self.cur_item_instance = None
        self.pre_item_instance = None
        self.cur_ratings_item_instance = None
        self.pre_ratings_item_instance = None
        self.property_prefix = 'ListItem'
        self.last_set_properties = {}  # Primez: {window_id: {key: value}} last values set by this monitor
        super().__init__()

    @property
    def last_set_window_properties(self):
        """ Primez: Last values this monitor set on its window """
        return self.last_set_properties.setdefault(self.window_id, {})

    def clear_property(self, key):
        key = f'{self.property_prefix}.{key}'
        self.last_set_window_properties.pop(key, None)  # Primez
        self.get_property(key, clear_property=True)

    def set_property(self, key, value):
        key = f'{self.property_prefix}.{key}'
        if value is None:
            self.last_set_window_properties.pop(key, None)  # Primez
            self.get_property(key, clear_property=True)
            return
        value = f'{value}'
        if self.last_set_window_properties.get(key) == value:  # Primez: Skip setProperty if unchanged
            return
        self.last_set_window_properties[key] = value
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
        self.last_set_properties.clear()  # Primez: Forget last values whenever all properties are cleared
        if self.cur_item_instance:
            self.cur_item_instance.clear_properties()
            self.cur_item_instance = None
            self.pre_item_instance = None

        if self.cur_ratings_item_instance:
            self.cur_ratings_item_instance.clear_properties()
            self.cur_ratings_item_instance = None
            self.pre_ratings_item_instance = None
