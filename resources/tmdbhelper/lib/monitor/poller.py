import threading
import xbmc
import xbmcgui
from tmdbhelper.lib.addon.plugin import get_condvisibility, get_infolabel
from tmdbhelper.lib.monitor.common import get_home_window, reset_home_window
from jurialmunkey.window import WindowChecker
from jurialmunkey.parser import try_type

# Kine (Kodi fork for Meta Quest) can destroy the GUI surface while the process keeps running
is_gui_suspended = getattr(xbmc, 'isGuiSuspended', lambda: False)

POLL_MIN_INCREMENT = 0.2
POLL_MID_INCREMENT = 1
POLL_MAX_INCREMENT = 2
POLL_CLEAR_FAST_TICKS = 5  # Primez: Poll fast for this many ticks after the windows change, then use POLL_MID_INCREMENT


CV_DISABLED = "!Skin.HasSetting(TMDbHelper.Service)"

WINDOW_PROPERTY_MODAL = ("ServicePause")
WINDOW_XML_MODAL = (
    "DialogSelect.xml",
    "DialogKeyboard.xml",
    "DialogNumeric.xml",
    "DialogConfirm.xml",
    "DialogSettings.xml",
    "DialogMediaSource.xml",
    "DialogTextViewer.xml",
    "DialogSlider.xml",
    "DialogSubtitles.xml",
    "DialogFavourites.xml",
    "DialogColorPicker.xml",
    "DialogBusy.xml",
    "DialogButtonMenu.xml",
    "FileBrowser.xml",
)


WINDOW_XML_MEDIA = (
    'MyVideoNav.xml',
    'MyMusicNav.xml',
    'MyPrograms.xml',
    'MyPics.xml',
    'MyPlaylist.xml',
    'MyGames.xml',
    'MyPVRChannels.xml',
    'MyPVRGuide.xml',
    'MyPVRRecordings.xml',
    'MyPVRSearch.xml',
    'MyPVRTimers.xml'
)

WINDOW_XML_INFODIALOG = (
    'DialogVideoInfo.xml',
    'DialogMusicInfo.xml',
    'DialogPVRInfo.xml'
)

CV_USE_LOCAL_CONTAINER = "Skin.HasSetting(TMDbHelper.UseLocalWidgetContainer)"
CV_USE_LOCAL_WINDOWIDS = "Skin.String(TMDbHelper.UseLocalWindowIDs)"

CV_SCROLL = "Container.Scrolling"

WINDOW_XML_CONTEXT = (
    "DialogContextMenu.xml",
    "DialogVideoManager.xml",
    "DialogAddonSettings.xml",
    "DialogAddonInfo.xml",
    "DialogPictureInfo.xml",
)

ON_SCREENSAVER = "System.ScreenSaverActive"

ON_FULLSCREEN = "Window.IsVisible(VideoFullScreen.xml)"
WINDOW_XML_FULLSCREEN = ('VideoFullScreen.xml', )


class Poller(WindowChecker):
    _cond_on_disabled = CV_DISABLED
    _cleared_property = False
    _poll_tick = None  # Primez: (thread id, {key: value}) of the Kodi values read while the poller picks the next action
    _poll_windows = None  # Primez: (base window, window) of the previous tick
    _poll_unchanged_ticks = 0  # Primez: Number of ticks that the windows did not change
    _localwidgetcontainer_window_ids = (None, None)  # Primez: (skin string, window ids) of the last parse

    def _on_idle(self, wait_time=30):
        self.update_monitor.waitForAbort(wait_time)

    @property
    def clear_increment(self):
        """ Primez: Poll fast just after a window change so the next window gets its details quickly, then slow down """
        if self._poll_unchanged_ticks < POLL_CLEAR_FAST_TICKS:
            return POLL_MIN_INCREMENT
        return POLL_MID_INCREMENT

    def _on_idle_clear(self):
        """
        Primez: Wait clear_increment in short waits, and stop at a window change.
        Each short wait checks only the two window ids, so a long idle costs few Kodi calls
        and the next window does not wait for the long idle time.
        """
        for _ in range(round(self.clear_increment / POLL_MIN_INCREMENT)):
            self._on_idle(POLL_MIN_INCREMENT)
            if self.update_monitor.abortRequested():
                return
            if (self.get_current_base_window(), self.get_current_window()) != self._poll_windows:
                return

    def update_poll_windows(self):
        poll_windows = (self.get_current_base_window(), self.get_current_window())
        if poll_windows == self._poll_windows:
            self._poll_unchanged_ticks += 1
            return
        self._poll_windows = poll_windows
        self._poll_unchanged_ticks = 0

    def tick_memo(self, key, func):
        """ Primez: Read a Kodi value once for each poll tick. Other threads and the actions read the value directly """
        poll_tick = self._poll_tick
        if not poll_tick or poll_tick[0] != threading.get_ident():
            return func()
        try:
            return poll_tick[1][key]
        except KeyError:
            value = poll_tick[1][key] = func()
            return value

    def get_window_property(self, key, is_type=None, is_home=False, is_id=0):
        window_id = (is_id or 10000) if is_home or is_id else self.current_window
        return self.tick_memo(('window_property', window_id, key, is_type), lambda: self.read_window_property(window_id, key, is_type))

    def read_window_property(self, window_id, key, is_type=None):
        """ Primez: Like WindowChecker.get_window_property, with the Home window handle of the thread """
        try:
            window = get_home_window() if window_id == 10000 else xbmcgui.Window(window_id)
            if not window:
                return
            value = window.getProperty(f'TMDbHelper.{key}')
        except RuntimeError:
            if window_id == 10000:
                reset_home_window()  # Make a fresh handle on the next read
            return
        return try_type(value, is_type or str)

    def get_tick_condvisibility(self, condition):
        return self.tick_memo(('condvisibility', condition), lambda: get_condvisibility(condition))

    def get_tick_infolabel(self, infolabel):
        return self.tick_memo(('infolabel', infolabel), lambda: get_infolabel(infolabel))

    def _on_modal(self):
        self._on_idle(POLL_MIN_INCREMENT)

    def _on_context(self):
        self._on_idle(POLL_MIN_INCREMENT)

    def _on_scroll(self):
        self._on_idle(POLL_MIN_INCREMENT)

    def _on_listitem(self):
        self._on_idle(POLL_MIN_INCREMENT)

    def _on_clear(self):
        self._on_idle(POLL_MID_INCREMENT)

    def _on_exit(self):
        return

    def _on_fullscreen(self):
        self._on_idle(POLL_MAX_INCREMENT)

    def _on_gui_suspended(self):
        self._on_idle(POLL_MAX_INCREMENT)

    def _on_disabled(self):
        self._on_clear()
        self._on_idle(5)

    def _on_screensaver(self):
        self._on_idle(POLL_MAX_INCREMENT)

    def _on_default(self):
        self._on_idle(POLL_MIN_INCREMENT)  # self._on_clear()  Use to be clear but not sure we should

    localwidgetcontainer_default_window_ids = (
        10000, 11101, 11102, 11103, 11104,
        11105, 11106, 11107, 11108, 11109,
    )

    @property
    def localwidgetcontainer_window_ids(self):
        value = self.get_tick_infolabel(CV_USE_LOCAL_WINDOWIDS)
        if self._localwidgetcontainer_window_ids[0] != value:  # Primez: Parse only when the skin string changes
            self._localwidgetcontainer_window_ids = (value, self.get_localwidgetcontainer_window_ids(value))
        return self._localwidgetcontainer_window_ids[1]

    def get_localwidgetcontainer_window_ids(self, value):
        try:
            values = value.split('|')
            values = tuple((int(i) for i in values)) if values else None
            return values or self.localwidgetcontainer_default_window_ids
        except (AttributeError, ValueError, TypeError):
            return self.localwidgetcontainer_default_window_ids

    @property
    def is_on_fullscreen(self):
        if not self.is_current_base_window_xml(WINDOW_XML_FULLSCREEN):
            return False
        if self.is_current_window_xml(WINDOW_XML_INFODIALOG):
            return False
        if self.is_on_localwidgetcontainer:
            return False
        return True

    @property
    def is_on_localwidgetcontainer(self):
        if not self.get_tick_condvisibility(CV_USE_LOCAL_CONTAINER):
            return False
        if not self.get_window_property('WidgetContainer'):
            return False
        return True

    @property
    def is_on_globalwidgetcontainer(self):
        if self.get_tick_condvisibility(CV_USE_LOCAL_CONTAINER):
            return False
        if not self.get_window_property('WidgetContainer', is_home=True):
            return False
        return True

    @property
    def is_on_disabled(self):
        return self.get_tick_condvisibility(self._cond_on_disabled)

    @property
    def is_on_screensaver(self):
        return self.get_tick_condvisibility(ON_SCREENSAVER)

    @property
    def is_on_gui_suspended(self):
        return is_gui_suspended()

    @property
    def is_on_modal(self):
        if self.is_current_window_xml(WINDOW_XML_MODAL):
            return True
        if self.get_window_property(WINDOW_PROPERTY_MODAL):
            return True
        return False

    @property
    def is_on_context(self):
        if self.is_current_window_xml(WINDOW_XML_CONTEXT):
            return True
        return False

    @property
    def is_on_scroll(self):
        return self.get_tick_condvisibility(CV_SCROLL)

    @property
    def is_on_listitem(self):
        if self.is_on_mediawindow:
            return True
        if self.is_on_localwidgetcontainer:
            return True
        if self.is_on_globalwidgetcontainer:
            return True
        return False

    @property
    def is_on_mediawindow(self):
        # Get the current window again just to double check that it hasn't changed in the interim
        self.get_current_window()
        if self.is_current_window_xml(WINDOW_XML_INFODIALOG):
            return True
        if self.is_current_window_xml(WINDOW_XML_MEDIA):
            return True
        return False

    @property
    def is_on_clear(self):
        # Get the current base window again just to double check that it hasn't changed in the interim
        self.get_current_base_window()
        if self.current_base_window in self.localwidgetcontainer_window_ids:
            return False
        if self.is_on_infodialog:
            return False
        if self.is_current_base_window_xml(WINDOW_XML_MEDIA):  # We check base here as we won't clear if underlying window is open
            return False
        return True

    @property
    def is_on_infodialog(self):
        return any((self.get_tick_condvisibility(f'Window.IsVisible({i})') for i in WINDOW_XML_INFODIALOG))

    def get_poll_action(self):
        """ Return the handler for this tick, or None to stop the service """
        if self.get_window_property('ServiceStop', is_home=True):
            return

        # Sit idle without checking windows while there is no GUI surface to update
        if self.is_on_gui_suspended:
            return self._on_gui_suspended

        self.update_poll_windows()

        # sit idle when on fullscreen video and treat like screensaver
        if self.is_on_fullscreen:
            return self._on_fullscreen

        # Sit idle in a holding pattern if the skin doesn't need the service monitor yet
        if self.is_on_disabled:
            return self._on_disabled

        # Sit idle in a holding pattern if screen saver is active
        if self.is_on_screensaver:
            return self._on_screensaver

        # skip when modal or busy dialogs are opened (e.g. select / progress / busy etc.)
        if self.is_on_modal:
            return self._on_modal

        # manage context menu separately from other modals to pass info through
        if self.is_on_context:
            return self._on_context

        # skip when container scrolling
        if self.is_on_scroll:
            return self._on_scroll

        # media window is opened or widgetcontainer set - start listitem monitoring!
        if self.is_on_listitem:
            return self._on_listitem

        if self.is_on_clear:
            return self._on_clear

        # Otherwise just sit here and wait a moment
        return self._on_default

    def poller(self):
        while not self.update_monitor.abortRequested() and not self.exit:
            # Primez: Read each Kodi value once while the checks pick the action. The action reads fresh values
            self._poll_tick = (threading.get_ident(), {})
            try:
                action = self.get_poll_action()
            finally:
                self._poll_tick = None

            if action is None:
                self.exit = True
                break

            action()

        # Some clean-up once service exits
        self._on_exit()
