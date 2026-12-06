"""
Player monitor callbacks.

Failure modes: Kodi runs the player callbacks of the service in the service thread, so image work and the
10 s resume seek wait in onAVStarted stop the service monitor and delay the stop and pause callbacks.
Work that ends after playback stopped or the item changed must not set the properties of the old item.
Kodi exit must not start a scrobble.
"""
import threading
import unittest
from collections import namedtuple
from unittest import mock

import kodistubs

kodistubs.install()

from tmdbhelper.lib.monitor import player  # noqa: E402
from tmdbhelper.lib.monitor.player import PlayerMonitor  # noqa: E402
from tmdbhelper.lib.monitor.common import reset_home_window  # noqa: E402

Identifier = namedtuple('Identifier', 'item_id tmdb_id tmdb_type')


class StoppedPlayerMonitor(PlayerMonitor):
    """ Playback has already ended when the callback runs """
    def __init__(self):
        self.resets = 0

    def getPlayingFile(self):
        raise RuntimeError('Kodi is not playing any file')

    def reset_properties(self):
        self.resets += 1


class EndsAfterPlayingFileMonitor(StoppedPlayerMonitor):
    """ Playback ends after getPlayingFile() but before the item info is read """
    def getPlayingFile(self):
        return 'plugin://plugin.video.example/movie.mp4'

    def isPlayingVideo(self):
        raise RuntimeError('Kodi is not playing any file')


class TestPlayerMonitor(unittest.TestCase):
    def test_av_started_after_playback_ended_resets_properties(self):
        monitor = StoppedPlayerMonitor()
        monitor.onAVStarted()
        self.assertEqual(monitor.resets, 1)

    def test_playback_ending_while_reading_the_item_resets_properties(self):
        monitor = EndsAfterPlayingFileMonitor()
        monitor.onAVChange()
        self.assertEqual(monitor.resets, 1)


class VideoInfoTag:
    def __init__(self, title):
        self.title = title

    def getDbId(self):
        return 1

    def getMediaType(self):
        return 'movie'

    def getTitle(self):
        return self.title

    def getYear(self):
        return 1979

    def getIMDBNumber(self):
        return ''

    def getTVShowTitle(self):
        return ''

    def getSeason(self):
        return -1

    def getEpisode(self):
        return -1

    def getUniqueID(self, key):
        return ''


class ItemDetails:
    def get_item(self, tmdb_type, tmdb_id, season=None, episode=None):
        return {'infolabels': {'title': f'Movie {tmdb_id}'}, 'art': {'clearlogo': f'logo-{tmdb_id}.png'}}


class Scrobbler:
    def __init__(self, calls):
        self.calls = calls

    def update_time(self, *args):
        return

    def __getattr__(self, method):
        if method in ('start', 'pause', 'stop', 'sync'):
            return lambda tmdb_type, tmdb_id, **kwargs: self.calls.append((method, tmdb_id))
        raise AttributeError(method)


class BlockingImageFunctions:
    """ Stand-in for ImageFunctions: the image work waits until the test releases it """
    release = None
    started = None

    def __init__(self, method=None, artwork=None, is_thread=True, prefix='ListItem'):
        self.image = artwork
        self.save_prop = f'{prefix}.CropImage' if method == 'crop' else f'{prefix}.BlurImage'
        self.func = self.make

    def make(self, source):
        self.started.set()
        self.release.wait(5)
        return f'made-{source}'

    def get_output(self):
        return self.func(self.image) if self.image else None

    def set_properties(self, output):
        kodistubs.WINDOW_PROPERTIES.setdefault(10000, {})[f'tmdbhelper.{self.save_prop}'.lower()] = output

    def run(self):
        self.set_properties(self.get_output())


class PlayingMonitor(PlayerMonitor):
    """ A player monitor of a playing movie with the database, scrobbler and Kodi player replaced """
    title = 'Alien'
    tmdb_id = 348

    def __init__(self, scrobbles, seeks):
        self.scrobbles = scrobbles
        self.seeks = seeks
        self.lidc = ItemDetails()
        super().__init__()

    def getPlayingFile(self):
        return 'plugin://plugin.video.example/movie.mp4'

    def isPlayingVideo(self):
        return True

    def isPlayingAudio(self):
        return False

    def getVideoInfoTag(self):
        return VideoInfoTag(self.title)

    def getTotalTime(self):
        return 6000

    def getTime(self):
        return 60

    def get_identifier_details(self, identifier):
        return Identifier(identifier, self.tmdb_id, 'movie')

    def wait_for_seek(self, offset=1):
        self.seeks.append(threading.current_thread())


class PlayerWorkTest(unittest.TestCase):
    def setUp(self):
        kodistubs.reset()
        reset_home_window()
        self.scrobbles = []
        self.seeks = []
        BlockingImageFunctions.release = threading.Event()
        BlockingImageFunctions.started = threading.Event()
        self.addCleanup(BlockingImageFunctions.release.set)
        self.enterContext(mock.patch.object(player, 'ImageFunctions', BlockingImageFunctions))
        self.enterContext(mock.patch.object(player, 'get_setting', lambda key, mode=None: key == 'use_online_artwork'))
        self.enterContext(mock.patch.object(player, 'PlayerScrobblerFactory', lambda total_time: Scrobbler(self.scrobbles)))
        self.monitor = PlayingMonitor(self.scrobbles, self.seeks)

    def call(self, callback):
        """ Run a Kodi callback like Kodi does, and return True if it returned within one second """
        thread = threading.Thread(target=callback)
        thread.start()
        thread.join(1)
        return not thread.is_alive()

    def finish_player_work(self):
        BlockingImageFunctions.release.set()
        for thread in threading.enumerate():
            if thread is not threading.current_thread() and not thread.daemon and thread.name != 'MainThread':
                thread.join(5)

    @property
    def window(self):
        return kodistubs.WINDOW_PROPERTIES.setdefault(10000, {})

    def test_av_started_returns_before_the_image_work_finishes(self):
        self.assertTrue(self.call(self.monitor.onAVStarted), 'onAVStarted waited for the image work')
        self.assertTrue(BlockingImageFunctions.started.wait(1))
        self.assertEqual(self.window.get('tmdbhelper.player.title'), 'Movie 348')  # Details do not wait for images
        self.finish_player_work()
        self.assertEqual(self.window.get('tmdbhelper.player.cropimage'), 'made-logo-348.png')
        self.assertEqual(self.scrobbles, [('start', 348)])
        self.assertNotIn(threading.main_thread(), self.seeks)

    def test_stop_while_the_image_work_runs_keeps_the_properties_clear(self):
        self.assertTrue(self.call(self.monitor.onAVStarted))
        self.assertTrue(BlockingImageFunctions.started.wait(1))
        self.assertTrue(self.call(self.monitor.onPlayBackStopped), 'onPlayBackStopped waited for the image work')
        self.finish_player_work()
        self.assertNotIn('tmdbhelper.player.cropimage', self.window)
        self.assertNotIn('tmdbhelper.player.title', self.window)
        self.assertNotIn(('start', 348), self.scrobbles)

    def test_kodi_exit_during_the_resume_seek_does_not_start_a_scrobble(self):
        BlockingImageFunctions.release.set()
        with mock.patch.object(kodistubs._Monitor, 'abortRequested', lambda monitor: True):
            self.assertTrue(self.call(self.monitor.onAVStarted))
            self.finish_player_work()
        self.assertEqual(self.scrobbles, [])

    def test_seek_after_stop_does_not_start_a_scrobble(self):
        BlockingImageFunctions.release.set()
        self.assertTrue(self.call(self.monitor.onAVStarted))
        self.finish_player_work()
        self.scrobbles.clear()
        self.monitor.onPlayBackStopped()
        self.monitor.onPlayBackSeek()
        self.assertEqual(self.scrobbles, [('stop', 348)])


if __name__ == '__main__':
    unittest.main()
