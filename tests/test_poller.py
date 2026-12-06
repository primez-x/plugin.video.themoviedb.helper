"""
Poll cost of the service monitors while Kodi sits idle on a window without item details.

Failure mode: the service and the image monitor each run every window check (about fifteen Kodi calls,
each one takes the GUI lock) five times a second for as long as Kodi stays on such a window. A window
change must still be picked up within one short wait (0.2 s), so the Home widgets respond at once.
"""
import threading
import unittest
from unittest import mock

import kodistubs

kodistubs.install()

from tmdbhelper.lib.monitor import poller  # noqa: E402
from tmdbhelper.lib.monitor.imgmon import ImagesMonitor  # noqa: E402
from tmdbhelper.lib.monitor.common import reset_home_window  # noqa: E402

IDLE_WINDOW = 10004  # Settings: not a media window and not a widget window, so the monitors clear and wait
HOME_WINDOW = 10000


class VirtualMonitor:
    """ Kodi monitor on a virtual clock. At change_window time the user goes to the Home widgets """

    def __init__(self, stop_at, change_window=None):
        self.clock = 0.0
        self.stop_at = stop_at
        self.change_window = change_window

    def abortRequested(self):
        return self.clock >= self.stop_at

    def waitForAbort(self, timeout=0):
        self.clock = round(self.clock + timeout, 6)
        if self.change_window and self.clock >= self.change_window[0]:
            kodistubs.CURRENT_WINDOW[0] = self.change_window[1]
            kodistubs.WINDOW_PROPERTIES.setdefault(HOME_WINDOW, {})['tmdbhelper.widgetcontainer'] = '1'
            self.change_window = None
        return self.abortRequested()


class Parent:
    def __init__(self, update_monitor):
        self.update_monitor = update_monitor
        self.mutex_lock = threading.Lock()


class KodiCalls:
    """ Count the Kodi calls of the poller: info labels, conditions, window ids, window handles and property reads """

    def __init__(self, test):
        self.count = 0
        for target, name in (
                (poller, 'get_condvisibility'), (poller, 'get_infolabel'),
                (kodistubs, '_get_current_window'), (kodistubs._Window, 'getProperty')):
            test.enterContext(mock.patch.object(target, name, self.counted(getattr(target, name))))
        test.enterContext(mock.patch.object(kodistubs._Window, '__init__', self.counted(kodistubs._Window.__init__)))

    def counted(self, func):
        def wrapper(*args, **kwargs):
            self.count += 1
            return func(*args, **kwargs)
        return wrapper


class IdlePollTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        reset_home_window()
        kodistubs.CURRENT_WINDOW[0] = IDLE_WINDOW

    def run_images_monitor(self, update_monitor):
        monitor = ImagesMonitor(Parent(update_monitor))
        actions = []

        def on_clear(action=monitor._on_clear):
            actions.append((update_monitor.clock, '_on_clear'))
            return action()

        def on_listitem():
            actions.append((update_monitor.clock, '_on_listitem'))
            update_monitor.waitForAbort(poller.POLL_MIN_INCREMENT)

        monitor._on_clear = on_clear
        monitor._on_listitem = on_listitem
        monitor.poller()
        return actions

    def test_idle_window_costs_few_kodi_calls(self):
        calls = KodiCalls(self)
        update_monitor = VirtualMonitor(stop_at=60)
        self.run_images_monitor(update_monitor)
        calls_per_second = calls.count / update_monitor.clock
        self.assertLessEqual(calls_per_second, 30, f'{calls_per_second:.1f} Kodi calls per idle second')

    def test_window_change_after_long_idle_is_seen_within_a_short_wait(self):
        change_at = 40.1
        update_monitor = VirtualMonitor(stop_at=41, change_window=(change_at, HOME_WINDOW))
        actions = self.run_images_monitor(update_monitor)
        first_home_tick = next(clock for clock, name in actions if name != '_on_clear')
        self.assertLessEqual(first_home_tick - change_at, poller.POLL_MIN_INCREMENT + 1e-6)


class TickMemoTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        reset_home_window()

    def test_each_value_is_read_once_per_tick_and_fresh_outside_the_tick(self):
        monitor = poller.Poller()
        reads = []
        monitor._poll_tick = (threading.get_ident(), {})
        self.assertEqual(monitor.tick_memo('key', lambda: reads.append(1) or 'a'), 'a')
        self.assertEqual(monitor.tick_memo('key', lambda: reads.append(1) or 'b'), 'a')
        self.assertEqual(len(reads), 1)
        monitor._poll_tick = None
        self.assertEqual(monitor.tick_memo('key', lambda: 'c'), 'c')

    def test_other_threads_read_fresh_values(self):
        monitor = poller.Poller()
        monitor._poll_tick = (threading.get_ident(), {'key': 'a'})
        result = []
        thread = threading.Thread(target=lambda: result.append(monitor.tick_memo('key', lambda: 'b')))
        thread.start()
        thread.join()
        self.assertEqual(result, ['b'])

    def test_home_window_property_reads_reuse_one_handle(self):
        monitor = poller.Poller()
        kodistubs.WINDOW_PROPERTIES[HOME_WINDOW] = {'tmdbhelper.servicestop': 'True'}
        for _ in range(3):
            self.assertEqual(monitor.get_window_property('ServiceStop', is_home=True), 'True')
        self.assertEqual(kodistubs.WINDOW_HANDLES, [HOME_WINDOW])


if __name__ == '__main__':
    unittest.main()
