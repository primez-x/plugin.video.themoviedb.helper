"""
Image monitor updates.

Failure modes:
- The item details finaliser forces an artwork update from its own thread while the image monitor thread
  updates the same item. Both threads change the current item and the artwork cycles, and the image monitor
  then makes the images of the item again, and draws a different extra fanart than the forced update showed.
- The idle refresh every ten seconds reads every image source again and starts the image workers again,
  although only cycled extra fanart or a missing image can change.
"""
import threading
import unittest

import kodistubs

kodistubs.install()

from tmdbhelper.lib.monitor.imgmon import ImagesMonitor  # noqa: E402


class Parent:
    def __init__(self):
        self.update_monitor = kodistubs.sys.modules['xbmc'].Monitor()
        self.mutex_lock = threading.Lock()


class Job:
    def __init__(self, output, method='blur'):
        self.method = method
        self.generated = True
        self.output = output
        self.applied = True
        self.properties = {}
        self.done = threading.Event()
        self.done.set()


class FakeImagesMonitor(ImagesMonitor):
    """ ImagesMonitor with the Kodi item and the image workers replaced by test data """
    output = 'blur.jpg'
    block = None  # Event that the next submission waits for

    def __init__(self):
        super().__init__(Parent())
        self.submitted = []
        self.pre_window = kodistubs.CURRENT_WINDOW[0]  # Running monitor has already seen the window

    def setup_current_container(self):
        self.container_item = 'ListItem.'

    def get_cur_info(self):
        return 'label'

    def submit_image_manipulations(self):
        self.submitted.append(kodistubs.INFOLABELS.get('identifier'))
        block, self.block = self.block, None
        if block:
            block.wait(5)
        return [Job(self.output)]

    def prewarm_artwork(self):
        return

    @property
    def baseitem_properties(self):
        return {}


def show(identifier):
    kodistubs.INFOLABELS['identifier'] = identifier


class ForcedUpdateTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        self.monitor = FakeImagesMonitor()

    def test_forced_update_marks_the_item_seen(self):
        show('a')
        self.monitor.update_artwork(forced=True)
        self.monitor.on_listitem()
        self.monitor.on_listitem()
        self.assertEqual(self.monitor.submitted, ['a'])

    def test_monitor_thread_waits_for_a_forced_update(self):
        show('a')
        block = self.monitor.block = threading.Event()
        forced = threading.Thread(target=self.monitor.update_artwork, kwargs={'forced': True})
        forced.start()
        poll = threading.Thread(target=self.monitor.on_listitem)
        poll.start()
        poll.join(0.5)
        submitted_while_forced = list(self.monitor.submitted)
        block.set()
        forced.join(5)
        poll.join(5)
        self.assertEqual(submitted_while_forced, ['a'])
        self.assertEqual(self.monitor.submitted, ['a'])


class IdleRefreshTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        kodistubs.CONDITIONS['Skin.HasSetting(TMDbHelper.EnableBlur)'] = True
        self.monitor = FakeImagesMonitor()
        show('a')
        self.monitor.on_listitem()
        self.assertEqual(self.monitor.submitted, ['a'])

    def idle_refresh(self):
        self.monitor._next_refresh = 1  # Expired refresh time
        self.monitor.on_listitem()

    def test_idle_refresh_does_not_redo_finished_images(self):
        self.idle_refresh()
        self.idle_refresh()
        self.assertEqual(self.monitor.submitted, ['a'])

    def test_idle_refresh_redoes_cycled_extra_fanart(self):
        self.monitor.get_cycled_artwork(('art(fanart{x})', False), lambda: ('', 1, 2), lambda slot: f'fanart{slot}')
        self.idle_refresh()
        self.idle_refresh()
        self.assertEqual(self.monitor.submitted, ['a', 'a', 'a'])

    def test_idle_refresh_redoes_a_missing_image(self):
        self.monitor.image_jobs[0].output = ''  # Kodi did not have the item art yet
        self.idle_refresh()
        self.assertEqual(self.monitor.submitted, ['a', 'a'])

    def test_idle_refresh_makes_a_manipulation_that_the_skin_enabled(self):
        kodistubs.CONDITIONS['Skin.HasSetting(TMDbHelper.EnableCrop)'] = True
        self.idle_refresh()
        self.assertEqual(self.monitor.submitted, ['a', 'a'])


if __name__ == '__main__':
    unittest.main()
