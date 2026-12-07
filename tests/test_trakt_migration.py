"""
One-time selection of the Trakt sync provider after an update from 6.17.x.

Failure mode: 6.17.x kept Trakt in TMDb Helper, so a signed-in user has trakt_token and no sync_provider_*
settings. After the update, every sync_provider_* setting is empty. Scrobbling, watched data and Trakt lists
stop without a message, although the Trakt add-on migrates the token.
"""
import unittest
from unittest import mock

import kodistubs

kodistubs.install()

from tmdbhelper.lib.sync.providers import trakt_migration  # noqa: E402

PROVIDER_SETTINGS = ('sync_provider_watched', 'sync_provider_watchlist', 'sync_provider_collection', 'sync_provider_scrobbling')


class TraktMigrationTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        patcher = mock.patch.object(trakt_migration, 'is_trakt_installed', return_value=True)
        self.is_installed = patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(trakt_migration, 'executebuiltin')
        self.executebuiltin = patcher.start()
        self.addCleanup(patcher.stop)

    def providers(self):
        return {key: kodistubs.SETTINGS.get(key, '') for key in PROVIDER_SETTINGS}

    def test_signed_in_user_with_empty_providers_gets_trakt_once(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        trakt_migration.migrate_trakt_provider_selection()
        self.assertEqual(self.providers(), dict.fromkeys(PROVIDER_SETTINGS, 'trakt'))
        self.assertEqual(kodistubs.SETTINGS['trakt_token'], 'secret')
        self.assertTrue(kodistubs.SETTINGS[trakt_migration.MIGRATED_SETTING])

    def test_no_token_changes_no_provider(self):
        trakt_migration.migrate_trakt_provider_selection()
        self.assertEqual(self.providers(), dict.fromkeys(PROVIDER_SETTINGS, ''))

    def test_configured_provider_is_kept(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        kodistubs.SETTINGS['sync_provider_watched'] = 'never'
        trakt_migration.migrate_trakt_provider_selection()
        self.assertEqual(self.providers(), {**dict.fromkeys(PROVIDER_SETTINGS, ''), 'sync_provider_watched': 'never'})

    def test_provider_cleared_later_is_not_selected_again(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        kodistubs.SETTINGS['sync_provider_watched'] = 'mdblist'
        trakt_migration.migrate_trakt_provider_selection()
        kodistubs.SETTINGS['sync_provider_watched'] = ''
        trakt_migration.migrate_trakt_provider_selection()
        self.assertEqual(self.providers(), dict.fromkeys(PROVIDER_SETTINGS, ''))

    def test_second_start_keeps_the_choice_of_the_user(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        trakt_migration.migrate_trakt_provider_selection()
        for key in PROVIDER_SETTINGS:
            kodistubs.SETTINGS[key] = ''
        trakt_migration.migrate_trakt_provider_selection()
        self.assertEqual(self.providers(), dict.fromkeys(PROVIDER_SETTINGS, ''))

    def test_missing_add_on_asks_once_and_selects_trakt_after_install(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        self.is_installed.return_value = False
        self.executebuiltin.side_effect = lambda *args: setattr(self.is_installed, 'return_value', True)
        trakt_migration.migrate_trakt_provider_selection()
        self.executebuiltin.assert_called_once_with('InstallAddon(script.module.tmdbhelper.sync.trakt)', True)
        self.assertEqual(self.providers(), dict.fromkeys(PROVIDER_SETTINGS, 'trakt'))
        self.assertTrue(kodistubs.SETTINGS[trakt_migration.MIGRATED_SETTING])

    def test_declined_install_is_not_asked_again(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        self.is_installed.return_value = False
        trakt_migration.migrate_trakt_provider_selection()
        trakt_migration.migrate_trakt_provider_selection()
        self.executebuiltin.assert_called_once()
        self.assertEqual(self.providers(), dict.fromkeys(PROVIDER_SETTINGS, ''))
        self.assertTrue(kodistubs.SETTINGS[trakt_migration.MIGRATED_SETTING])

    def test_interrupted_prompt_is_not_asked_again(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        kodistubs.SETTINGS[trakt_migration.PROMPTED_SETTING] = True
        self.is_installed.return_value = False
        trakt_migration.migrate_trakt_provider_selection()
        self.executebuiltin.assert_not_called()
        self.assertTrue(kodistubs.SETTINGS[trakt_migration.MIGRATED_SETTING])

    def test_playback_does_not_ask_and_waits_for_the_next_start(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        self.is_installed.return_value = False
        kodistubs.PLAYING[0] = True
        trakt_migration.migrate_trakt_provider_selection()
        self.executebuiltin.assert_not_called()
        self.assertFalse(kodistubs.SETTINGS.get(trakt_migration.PROMPTED_SETTING))
        self.assertFalse(kodistubs.SETTINGS.get(trakt_migration.MIGRATED_SETTING))
        kodistubs.PLAYING[0] = False
        trakt_migration.migrate_trakt_provider_selection()
        self.executebuiltin.assert_called_once()

    def test_service_waits_until_playback_has_stopped_for_a_while_before_asking(self):
        # Failure mode: the service ran the migration once, 15 s after start. A box that was playing then
        # kept Trakt off until the next Kodi restart.
        timeline = iter([True, True, False, True, False, False, False])
        waits = []

        class FakeMonitor:
            def waitForAbort(self, seconds):
                waits.append(seconds)
                kodistubs.PLAYING[0] = next(timeline)
                return False

        self.assertTrue(trakt_migration.wait_until_idle(FakeMonitor()))
        self.assertEqual(len(waits), 7)
        self.assertFalse(kodistubs.PLAYING[0])

    def test_service_wait_stops_when_kodi_exits(self):
        class AbortingMonitor:
            def waitForAbort(self, seconds):
                return True

        self.assertFalse(trakt_migration.wait_until_idle(AbortingMonitor()))

    def test_installed_add_on_is_not_asked_for(self):
        kodistubs.SETTINGS['trakt_token'] = 'secret'
        trakt_migration.migrate_trakt_provider_selection()
        self.executebuiltin.assert_not_called()
        self.assertEqual(self.providers(), dict.fromkeys(PROVIDER_SETTINGS, 'trakt'))


if __name__ == '__main__':
    unittest.main()
