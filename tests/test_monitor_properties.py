"""
Window property writes of the monitors.

Failure mode: each property write makes a new Window(10000) handle and calls setProperty even when the value
did not change. Each Kodi call takes the GUI lock, so a focus change that sets about a hundred unchanged
ListItem properties waits for the GUI about two hundred times on a slow device.
"""
import threading
import unittest

import kodistubs

kodistubs.install()

from tmdbhelper.lib.monitor.common import CommonMonitorFunctions, reset_home_window  # noqa: E402

ITEM = {'infolabels': {'title': 'Alien', 'mpaa': 'R', 'year': 1979, 'plot': 'In space'}, 'art': {'poster': 'poster.jpg'}}


class UnchangedPropertyTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        reset_home_window()
        self.monitor = CommonMonitorFunctions()

    def set_calls(self, key='TMDbHelper.ListItem.title'):
        return [i for i in kodistubs.SET_PROPERTY_CALLS if i[1] == key]

    def test_unchanged_value_is_not_set_again(self):
        self.monitor.set_property('title', 'Alien')
        self.monitor.set_property('title', 'Alien')
        self.assertEqual(len(self.set_calls()), 1)
        self.monitor.set_property('title', 'Aliens')
        self.assertEqual(len(self.set_calls()), 2)
        self.assertEqual(kodistubs.WINDOW_PROPERTIES[10000]['tmdbhelper.listitem.title'], 'Aliens')

    def test_value_is_set_again_after_clear(self):
        self.monitor.set_property('title', 'Alien')
        self.monitor.clear_property('title')
        self.monitor.set_property('title', 'Alien')
        self.assertEqual(len(self.set_calls()), 2)
        self.monitor.set_property('title', None)
        self.assertNotIn('tmdbhelper.listitem.title', kodistubs.WINDOW_PROPERTIES[10000])
        self.monitor.set_property('title', 'Alien')
        self.assertEqual(len(self.set_calls()), 3)

    def test_same_item_again_makes_no_kodi_writes(self):
        self.monitor.set_properties(ITEM)
        writes = len(kodistubs.SET_PROPERTY_CALLS)
        self.assertGreater(writes, 4)
        self.monitor.set_properties(ITEM)
        self.assertEqual(len(kodistubs.SET_PROPERTY_CALLS), writes)

    def test_item_change_keeps_shared_values_and_clears_old(self):
        self.monitor.set_properties({'infolabels': {'title': 'Alien', 'mpaa': 'R'}})
        self.monitor.set_properties({'infolabels': {'title': 'Aliens'}})
        props = kodistubs.WINDOW_PROPERTIES[10000]
        self.assertEqual(props['tmdbhelper.listitem.title'], 'Aliens')
        self.assertNotIn('tmdbhelper.listitem.mpaa', props)
        self.monitor.set_properties({'infolabels': {'title': 'Aliens', 'mpaa': 'R'}})
        self.assertEqual(props['tmdbhelper.listitem.mpaa'], 'R')

    def test_clear_properties_forgets_values(self):
        self.monitor.set_properties({'infolabels': {'title': 'Alien'}})
        self.monitor.clear_properties()
        self.monitor.set_properties({'infolabels': {'title': 'Alien'}})
        self.assertEqual(len(self.set_calls()), 2)
        self.assertEqual(kodistubs.WINDOW_PROPERTIES[10000]['tmdbhelper.listitem.title'], 'Alien')

    def test_ratings_update_writes_only_new_values(self):
        self.monitor.set_ratings_properties({'ratings': {'imdb_rating': '8.5'}})
        self.monitor.set_ratings_properties({'ratings': {'imdb_rating': '8.5', 'rottentomatoes_rating': '93'}})
        self.assertEqual(len(self.set_calls('TMDbHelper.ListItem.imdb_rating')), 1)
        self.assertEqual(len(self.set_calls('TMDbHelper.ListItem.rottentomatoes_rating')), 1)


class HomeWindowHandleTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        reset_home_window()

    def test_item_writes_reuse_one_home_window_handle(self):
        CommonMonitorFunctions().set_properties(ITEM)
        self.assertGreater(len(kodistubs.SET_PROPERTY_CALLS), 4)
        self.assertEqual(kodistubs.WINDOW_HANDLES, [10000])

    def test_each_thread_has_its_own_handle(self):
        monitor = CommonMonitorFunctions()
        monitor.set_property('title', 'Alien')
        thread = threading.Thread(target=monitor.set_property, args=('title', 'Aliens'))
        thread.start()
        thread.join()
        monitor.set_property('title', 'Alien')
        self.assertEqual(kodistubs.WINDOW_HANDLES, [10000, 10000])

    def test_reset_makes_a_fresh_handle(self):
        monitor = CommonMonitorFunctions()
        monitor.set_property('title', 'Alien')
        reset_home_window()
        monitor.set_property('title', 'Aliens')
        self.assertEqual(kodistubs.WINDOW_HANDLES, [10000, 10000])


class SharedCacheRaceTest(unittest.TestCase):
    """
    Failure mode: the service thread and the ratings thread share last_set_properties. The service pops the
    key, the ratings thread caches and writes the key, then the service clears the window property. The cache
    holds a value that the window does not hold, so a later equal value is skipped and the property stays empty.
    """
    def setUp(self):
        kodistubs.reset()
        reset_home_window()
        self.monitor = CommonMonitorFunctions()

    def test_clear_and_set_of_one_key_do_not_interleave(self):
        about_to_set = threading.Event()

        def ratings_thread():
            about_to_set.set()
            self.monitor.set_property('imdb_rating', '8.5')

        thread = threading.Thread(target=ratings_thread)

        def run_ratings_thread_inside_the_clear():
            thread.start()
            about_to_set.wait()
            thread.join(0.2)  # Without the lock, the ratings thread ends here. With the lock, the thread waits.

        self.monitor.set_property('imdb_rating', '7.0')
        kodistubs.CLEAR_PROPERTY_HOOKS.append(run_ratings_thread_inside_the_clear)
        self.monitor.clear_property('imdb_rating')  # Service thread
        thread.join(5)
        self.monitor.set_property('imdb_rating', '8.5')  # Later equal value
        self.assertEqual(kodistubs.WINDOW_PROPERTIES[10000].get('tmdbhelper.listitem.imdb_rating'), '8.5')


if __name__ == '__main__':
    unittest.main()
