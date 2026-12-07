from xbmc import Monitor
from tmdbhelper.lib.monitor.service import ServiceMonitor
from tmdbhelper.lib.items.database.details.client import DetailsClient
from tmdbhelper.lib.addon.thread import SafeThread
from tmdbhelper.lib.sync.providers.trakt_migration import migrate_trakt_provider_selection, wait_until_idle


def run_trakt_migration():
    """ The install dialog is modal, so run in a thread once the box is idle """
    if wait_until_idle(Monitor()):
        migrate_trakt_provider_selection()


if __name__ == '__main__':
    SafeThread(target=run_trakt_migration).start()
    DetailsClient().start()
    ServiceMonitor().run()
