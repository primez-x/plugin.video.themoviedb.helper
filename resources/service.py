from xbmc import Monitor
from tmdbhelper.lib.monitor.service import ServiceMonitor
from tmdbhelper.lib.items.database.details.client import DetailsClient
from tmdbhelper.lib.addon.thread import SafeThread
from tmdbhelper.lib.sync.providers.trakt_migration import migrate_trakt_provider_selection


def run_trakt_migration():
    """ The install dialog is modal, so run in a thread after the Home window loads """
    if not Monitor().waitForAbort(15):
        migrate_trakt_provider_selection()


if __name__ == '__main__':
    SafeThread(target=run_trakt_migration).start()
    DetailsClient().start()
    ServiceMonitor().run()
