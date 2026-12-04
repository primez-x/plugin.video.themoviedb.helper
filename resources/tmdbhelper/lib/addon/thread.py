
from threading import Lock
from xbmc import Monitor
from tmdbhelper.lib.addon.plugin import get_setting, encode_url
from tmdbhelper.lib.addon.logger import kodi_log, kodi_traceback
from tmdbhelper.lib.addon.tmdate import set_timestamp, get_timestamp
from jurialmunkey.window import get_property
import jurialmunkey.thread as jurialmunkey_thread


SafeThread = jurialmunkey_thread.SafeThread


def has_property_lock(property_name, timeout=5, polling=0.05):
    """ Checks for a window property lock and wait for it to be cleared before continuing
    Returns True after property clears if was locked
    """
    if not get_property(property_name):
        return False
    monitor = Monitor()
    timeend = set_timestamp(timeout)
    timeexp = True
    while not monitor.abortRequested() and get_property(property_name) and timeexp:
        monitor.waitForAbort(polling)
        timeexp = get_timestamp(timeend)
    if not timeexp:
        kodi_log(f'{property_name} Timeout!', 1)
    return True


def use_thread_lock(property_name, timeout=10, polling=0.05, combine_name=False):
    def decorator(func):
        def wrapper(self, *args, **kwargs):
            name = encode_url(f"{property_name}.{'.'.join(args)}", **kwargs) if combine_name else property_name
            if not has_property_lock(name, timeout, polling):  # Check if locked and wait if it is
                get_property(name, 1)  # Lock thread for others
            response = func(self, *args, **kwargs)  # Get our response
            get_property(name, clear_property=True)  # Unlock for other threads
            return response
        return wrapper
    return decorator


DEFAULT_MAX_THREADS = 8  # Pool size when the max_threads setting is 0
RESULT_POLL_TIME = 0.2  # Seconds to wait for an item before the next abort check


class ParallelThread():
    """
    ContextManager that runs func for each item in a bounded thread pool alongside the with body.
    with ParallelThread(items, func, *args, **kwargs) as pt:
        pass
    item_queue = pt.queue  # item_queue[x] is the return value of func(items[x], *args, **kwargs)
    """

    def __init__(self, items, func, *args, **kwargs):
        from concurrent.futures import ThreadPoolExecutor
        self._mon = Monitor()
        self.queue = [None] * len(items)
        self._futures = []
        self._executor = None
        self._claimed = set()
        self._claim_lock = Lock()
        if not items:
            return
        self._executor = ThreadPoolExecutor(max_workers=min(len(items), self.thread_max or DEFAULT_MAX_THREADS))
        try:
            self._submit(items, func, *args, **kwargs)
        except BaseException:
            self._shutdown(aborted=True)  # __exit__ does not run when __init__ raises
            raise

    def _submit(self, items, func, *args, **kwargs):
        threading_enabled = True
        for x, i in enumerate(items):
            if threading_enabled:
                try:
                    self._futures.append(self._executor.submit(self._threadwrapper, x, i, func, *args, **kwargs))
                    continue
                except RuntimeError as exc:
                    self.kodi_log(f'ParallelThread: RUNTIME ERROR: UNABLE TO SPAWN THREAD\nREDUCE MAX THREAD COUNT\n{exc}', 1)
                    threading_enabled = False
            # Execute rest of queue in series if a thread cannot start
            self._threadwrapper(x, i, func, *args, **kwargs)

    def _shutdown(self, aborted=False):
        """ After an abort or an error, cancel the queued items and do not wait for the running items """
        self._executor.shutdown(wait=not aborted, cancel_futures=aborted)

    def _wait_futures(self):
        """ Wait for each item. Check for an abort between short waits. Returns False after an abort """
        from concurrent.futures import TimeoutError as FutureTimeoutError
        for future in self._futures:
            while True:
                if self._mon.abortRequested():
                    return False
                try:
                    future.result(timeout=RESULT_POLL_TIME)
                    break
                except FutureTimeoutError:
                    continue
        return True

    @property
    def thread_max(self):
        return get_setting('max_threads', mode='int')

    def _claim(self, x):
        """ An item queued before a thread failed to start can also run in series, so run each item once """
        with self._claim_lock:
            if x in self._claimed:
                return False
            self._claimed.add(x)
            return True

    def _threadwrapper(self, x, i, func, *args, **kwargs):
        if not self._claim(x):
            return
        try:
            self.queue[x] = func(i, *args, **kwargs)
        except Exception as exc:
            kodi_traceback(exc, f'ParallelThread: {func}', notification=False)  # Log only, like an unhandled thread error

    @staticmethod
    def kodi_log(msg, level=0):
        kodi_log(msg, level)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, exc_traceback):
        if not self._executor:
            return
        aborted = True  # An error while waiting also cancels the queued items
        try:
            aborted = not self._wait_futures()
        finally:
            self._shutdown(aborted=aborted)
