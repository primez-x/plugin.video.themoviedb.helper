import xbmc
from tmdbhelper.lib.addon.logger import kodi_log, kodi_try_except
from tmdbhelper.lib.addon.plugin import executebuiltin, get_setting, set_setting
from tmdbhelper.lib.sync.providers.catalog import PROVIDERS
from tmdbhelper.lib.sync.providers.features import FEATURE_LABELS
from tmdbhelper.lib.sync.providers.selection import SyncProviderSetting

TRAKT_ADDON_ID = 'script.module.tmdbhelper.sync.trakt'
MIGRATED_SETTING = 'sync_provider_trakt_migrated'
PROMPTED_SETTING = 'sync_provider_trakt_install_prompted'


def wait_until_idle(monitor, interval=10, idle_checks=3):
    """
    Wait until nothing has played for idle_checks checks in a row, so the modal install dialog never
    interrupts playback or the gap before the next episode starts. Return False when Kodi exits.
    """
    idle = 0
    while idle < idle_checks:
        if monitor.waitForAbort(interval):
            return False
        idle = 0 if xbmc.Player().isPlaying() else idle + 1
    return True


def is_trakt_installed():
    from tmdbhelper.lib.script.sync.provider_install import SyncProviderInstall
    return SyncProviderInstall(TRAKT_ADDON_ID).is_available


def select_trakt_provider():
    provider_id = PROVIDERS[TRAKT_ADDON_ID]['provider_id']
    features = [feature for feature in FEATURE_LABELS if feature in PROVIDERS[TRAKT_ADDON_ID]['capabilities']]
    for feature in features:
        set_setting(SyncProviderSetting(feature).setting, provider_id, 'str')
    kodi_log(f'Selected {provider_id} as sync provider for {", ".join(features)}', 1)


@kodi_try_except('lib.sync.providers.trakt_migration migrate_trakt_provider_selection')
def migrate_trakt_provider_selection():
    """
    Before 6.22, Trakt was part of TMDb Helper and the sync_provider_* settings did not exist.
    A user who was signed in to Trakt (legacy trakt_token) would silently lose scrobbling, watched data and lists.
    Once, ask to install the Trakt add-on if the add-on is missing, and select Trakt for every feature that
    Trakt supports, like "use for all" in the provider setup. The user is asked at most once.
    The migration never runs again after a decision: a later choice of the user always stays.
    The add-on cannot be a dependency: the Trakt add-on requires TMDb Helper, and Kodi refuses to install
    TMDb Helper again while the update of TMDb Helper runs.
    Call from a thread: the install dialog is modal.
    """
    if get_setting(MIGRATED_SETTING, 'bool'):
        return
    settings = [SyncProviderSetting(feature) for feature in FEATURE_LABELS]
    if not get_setting('trakt_token', 'str') or not all(setting.is_unconfigured for setting in settings):
        set_setting(MIGRATED_SETTING, True, 'bool')
        return
    if not is_trakt_installed():
        if not get_setting(PROMPTED_SETTING, 'bool'):
            if xbmc.Player().isPlaying():
                return  # Do not interrupt playback. Ask at the next start
            set_setting(PROMPTED_SETTING, True, 'bool')  # Before the dialog: a crash must not ask twice
            executebuiltin(f'InstallAddon({TRAKT_ADDON_ID})', True)
        if not is_trakt_installed():
            set_setting(MIGRATED_SETTING, True, 'bool')  # The user declined
            return
    select_trakt_provider()
    set_setting(MIGRATED_SETTING, True, 'bool')
