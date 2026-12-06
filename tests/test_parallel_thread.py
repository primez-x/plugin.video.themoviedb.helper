"""ParallelThread runs each item once in a pool bounded by the max_threads setting."""
import importlib.util
import threading
import time
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

import kodistubs

kodistubs.install()
ROOT = Path(__file__).resolve().parents[1]


class ThreadSettingsTest(unittest.TestCase):
    def load_thread_module(self, settings):
        thread = types.ModuleType('jurialmunkey.thread')
        thread.SafeThread = object
        plugin = sys.modules['tmdbhelper.lib.addon.plugin']
        spec = importlib.util.spec_from_file_location('runtime_thread', ROOT / 'resources/tmdbhelper/lib/addon/thread.py')
        result = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, {thread.__name__: thread}), \
                mock.patch('jurialmunkey.thread', thread, create=True), \
                mock.patch.object(plugin, 'encode_url', lambda *a, **k: '', create=True):
            spec.loader.exec_module(result)
        result.get_setting = lambda *a, **k: settings['limit']
        return result

    @staticmethod
    def peak_threads(module, count=24):
        lock = threading.Lock()
        state = {'active': 0, 'peak': 0}

        def work(i):
            with lock:
                state['active'] += 1
                state['peak'] = max(state['peak'], state['active'])
            time.sleep(0.005)
            with lock:
                state['active'] -= 1
            return i * 2

        with module.ParallelThread(list(range(count)), work) as pt:
            pass
        return state['peak'], pt.queue

    def test_thread_limit_changes_between_pools(self):
        settings = {'limit': 2}
        module = self.load_thread_module(settings)
        first, queue = self.peak_threads(module)
        self.assertLessEqual(first, 2)
        self.assertEqual(queue, [i * 2 for i in range(24)])  # Results keep item order
        settings['limit'] = 5
        second, _ = self.peak_threads(module)
        self.assertLessEqual(second, 5)


if __name__ == '__main__':
    unittest.main()
