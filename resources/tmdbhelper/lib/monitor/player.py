from threading import RLock
from xbmc import Player, Monitor
from jurialmunkey.ftools import cached_property
from tmdbhelper.lib.monitor.images import ImageFunctions
from tmdbhelper.lib.monitor.common import CommonMonitorFunctions
from tmdbhelper.lib.addon.plugin import get_condvisibility, get_infolabel, get_setting
from tmdbhelper.lib.addon.thread import SafeThread
from tmdbhelper.lib.monitor.scrobbler import PlayerScrobblerFactory


class PlayerItem():
    def __init__(self, parent):
        self._parent = parent

    @cached_property
    def baseitem(self):
        if not self._parent.isPlayingVideo():
            return
        self._parent.lidc.ratings = self._parent.ratings_mode
        item_data = self._parent.lidc.get_item(
            self.tmdb_type,
            self.tmdb_id,
            self.season,
            self.episode)

        try:
            return {
                'listitem': item_data,
                'artwork': item_data['art'],
            }
        except (KeyError, AttributeError, TypeError):
            return {}

    @cached_property
    def details(self):
        if not self.baseitem:
            return {}
        return self.baseitem['listitem']

    @cached_property
    def artwork(self):
        if not self.baseitem:
            return {}
        return self.baseitem['artwork']

    @cached_property
    def meta(self):
        info_tag = self.get_player_info_tag()

        if not info_tag:
            return {}

        meta = {}
        meta['DbId'] = info_tag.getDbId()
        meta['MediaType'] = info_tag.getMediaType()
        meta['Title'] = info_tag.getTitle()
        meta['Year'] = info_tag.getYear()

        if self._parent.isPlayingVideo():
            meta['IMDBNumber'] = info_tag.getIMDBNumber()
            meta['TVShowTitle'] = info_tag.getTVShowTitle()
            meta['Season'] = info_tag.getSeason()
            meta['Episode'] = info_tag.getEpisode()
            meta['UniqueID.tvshow.tmdb'] = info_tag.getUniqueID('tvshow.tmdb')
            meta['UniqueID.tmdb'] = info_tag.getUniqueID('tmdb')

        return meta

    def get_player_info_tag(self):
        if self._parent.isPlayingVideo():
            return self._parent.getVideoInfoTag()
        if self._parent.isPlayingAudio():
            return self._parent.getMusicInfoTag()

    @property
    def dbtype(self):
        return self.meta.get('MediaType')

    @property
    def dbid(self):
        return self.meta.get('DbId')

    @property
    def imdb_id(self):
        return self.meta.get('IMDBNumber')

    @property
    def query(self):
        if self.dbtype == 'episode':
            return self.meta.get('TVShowTitle')
        return self.meta.get('Title')

    @property
    def year(self):
        if self.dbtype == 'episode':
            return
        return self.meta.get('Year')

    @property
    def episode_year(self):
        if self.dbtype != 'episode':
            return
        return self.meta.get('Year')

    @property
    def season(self):
        if self.dbtype != 'episode':
            return
        return self.meta.get('Season')

    @property
    def episode(self):
        if self.dbtype != 'episode':
            return
        return self.meta.get('Episode')

    @property
    def tmdb_type(self):
        if self.dbtype == 'movie':
            return 'movie'
        if self.dbtype == 'episode':
            return 'tv'
        return ''

    @property
    def infolabel_uniqueid_tmdb(self):
        return self.get_meta_tmdb_id('UniqueID.tmdb')

    @property
    def infolabel_uniqueid_tvshow_tmdb(self):
        return self.get_meta_tmdb_id('UniqueID.tvshow.tmdb')

    def get_meta_tmdb_id(self, key):
        """TMDb IDs are integers; other add-ons may set values such as whitespace that are missing IDs."""
        try:
            return int(self.meta[key])
        except (KeyError, ValueError, TypeError):
            return

    @cached_property
    def identifier_id(self):
        from tmdbhelper.lib.query.database.identifier import make_identifier_id
        return make_identifier_id(
            dbtype=f'{self.dbtype}s' if self.dbtype else None,
            query=self.query,
            season=self.season,
            episode=self.episode,
            imdb_id=self.imdb_id,
            year=self.year,
            episode_year=self.episode_year,
            infolabel_uniqueid_tmdb=self.infolabel_uniqueid_tmdb,
            infolabel_uniqueid_tvshow_tmdb=self.infolabel_uniqueid_tvshow_tmdb,
        )

    @cached_property
    def tmdb_id(self):
        identifier_details = self._parent.get_identifier_details(self.identifier_id)
        identifier_details = identifier_details or self._parent.set_identifier_details(
            self.identifier_id,
            self.get_tmdb_id(),
            self.tmdb_type
        )
        if identifier_details:
            # self.tmdb_type = identifier_details.tmdb_type  # TODO: Check if we need this in player like service
            return identifier_details.tmdb_id

    def get_tmdb_id_parent(self):
        if self.dbtype == 'episode':
            return self.infolabel_uniqueid_tvshow_tmdb or self._parent.get_tmdb_id_parent(
                tmdb_id=self.infolabel_uniqueid_tmdb,
                item_type='episode',
                season=self.season,
                episode=self.episode,
                imdb_id=self.imdb_id,
            )
        return self.infolabel_uniqueid_tmdb

    def get_tmdb_id(self):
        if self.dbtype in ('episode', 'movie'):
            return self.get_tmdb_id_parent() or self._parent.get_tmdb_id(
                tmdb_type=self.tmdb_type,
                query=self.query,
                imdb_id=self.imdb_id,
                year=self.year,
                episode_year=self.episode_year,
            )

    def get_partial_ratings(self, is_current):
        """Each set of the item's ratings as its providers finish, until is_current() is False."""
        if not self.details:
            return ({}, )
        if not self._parent.is_ratings_enabled:
            return ({}, )
        return self._parent.get_partial_ratings(self.tmdb_type, self.tmdb_id, self.season, self.episode, is_current)

    def get_artwork(self):
        if not self.details:
            return {}
        if not get_setting('use_online_artwork'):
            return {}
        if get_condvisibility("Skin.HasSetting(TMDbHelper.DisableArtwork)"):
            return {}
        return self.artwork


class PlayerMonitor(Player, CommonMonitorFunctions):
    _player_lock = RLock()  # Primez: Orders property changes between the Kodi callbacks and the player work threads
    _scrobble_lock = RLock()  # Primez: Orders the scrobbler calls. Take before _player_lock, never inside _player_lock
    _playing_generation = 0  # Primez: Changes for each new item and each reset, so late work of an old item does not write
    scrobbler = None

    def __init__(self):
        Player.__init__(self)
        CommonMonitorFunctions.__init__(self)
        self.property_prefix = 'Player'
        self.reset_properties()

    def onAVStarted(self):
        self.get_playingitem()

    def onAVChange(self):
        self.get_playingitem()

    def onPlayBackEnded(self):
        self.stop_playback()

    def onPlayBackStopped(self):
        self.stop_playback()

    def onPlayBackPaused(self):
        with self._player_lock:
            scrobbler, player_item = self.scrobbler, self.player_item
        self.scrobble('pause', scrobbler, player_item)

    def onPlayBackResumed(self):
        self.scrobbler_start(self._playing_generation)

    def onPlayBackSeek(self, *args, **kwargs):
        generation = self._playing_generation
        self.wait_for_seek()
        self.scrobbler_start(generation)

    def onPlayBackSeekChapter(self, *args, **kwargs):
        generation = self._playing_generation
        self.wait_for_seek()
        self.scrobbler_start(generation)

    def stop_playback(self):
        with self._player_lock:
            scrobbler, player_item = self.scrobbler, self.player_item
            self.reset_properties()
        self.scrobble('stop', scrobbler, player_item)

    def wait_for_seek(self, offset=1):
        monitor = Monitor()
        monitor.waitForAbort(offset)
        while (
            get_condvisibility("Player.Seeking")
            and not monitor.abortRequested()
        ):
            monitor.waitForAbort(1)
        del monitor

    def start_ratings(self, player_item):
        """The item's ratings are read here, as the thread may outlast this player item."""
        generation = self._playing_generation
        partial_ratings = player_item.get_partial_ratings(lambda: generation == self._playing_generation)
        SafeThread(target=self.set_partial_ratings, args=(partial_ratings, generation)).start()

    def set_partial_ratings(self, partial_ratings, generation):
        """Stops when another item plays or playback stops, so that their ratings are not replaced."""
        for ratings in partial_ratings:
            if not self.set_player_properties(generation, self.set_ratings_properties, {'ratings': ratings}):
                return

    def set_player_properties(self, generation, func, *args):
        """ Primez: Run func under _player_lock only while generation is still the playing item """
        with self._player_lock:
            if generation != self._playing_generation:
                return False
            func(*args)
            return True

    def reset_properties(self):
        self._playing_generation += 1
        self.clear_properties()
        self.clear_artwork()
        self.previous_item = None
        self.current_item = None
        self.playerstring = None
        self.scrobbler = None

    def scrobble(self, method, scrobbler, player_item, update=True):
        """ Primez: Call method of scrobbler with the ids of player_item. The caller reads both together under _player_lock """
        if not scrobbler:
            return
        with self._scrobble_lock:
            if update:
                self.scrobbler_update(scrobbler, player_item)
            getattr(scrobbler, method)(player_item.tmdb_type, player_item.tmdb_id)

    def scrobbler_start(self, generation):
        """
        Primez: Start the scrobblers only while generation is the playing item and Kodi does not exit.
        The check and the start are in _scrobble_lock, so a stop cannot come between the two.
        """
        with self._scrobble_lock:
            if Monitor().abortRequested():
                return
            with self._player_lock:
                if generation != self._playing_generation:
                    return
                scrobbler, player_item = self.scrobbler, self.player_item
            if not scrobbler:
                return
            self.scrobbler_update(scrobbler, player_item)
            scrobbler.start(
                player_item.tmdb_type, player_item.tmdb_id,
                paused=get_condvisibility("Player.Paused"))

    def scrobbler_update(self, scrobbler, player_item):
        try:
            if not self.isPlayingVideo():
                return
            current_time = self.getTime()
        except RuntimeError:  # Primez: Playback ended
            return
        scrobbler.update_time(player_item.tmdb_type, player_item.tmdb_id, current_time)

    @cached_property
    def player_item(self):
        return PlayerItem(self)

    def get_clearlogo(self, player_item):
        art = player_item.get_artwork()
        return (
            (
                art.get('clearlogo')
                or art.get('tvshow.clearlogo')
                or get_infolabel('Player.Art(clearlogo)')
                or get_infolabel('Player.Art(artist.clearlogo)')
                or get_infolabel('Player.Art(tvshow.clearlogo)')
            )
            if get_setting('service_prefers_online_clearlogo') else
            (
                get_infolabel('Player.Art(clearlogo)')
                or get_infolabel('Player.Art(artist.clearlogo)')
                or get_infolabel('Player.Art(tvshow.clearlogo)')
                or art.get('clearlogo')
                or art.get('tvshow.clearlogo')
            )

        )

    def get_artwork_jobs(self, player_item):
        """ Primez: (attribute, method, prefix, artwork) of each image manipulation that the skin enables """
        jobs = []

        if not get_condvisibility("!Skin.HasSetting(TMDbHelper.EnableCrop)"):
            jobs.append(('previous_clearlogo', 'crop', 'Player', self.get_clearlogo(player_item)))

        if get_condvisibility("!Skin.HasSetting(TMDbHelper.EnableBlur)"):
            return jobs

        art = player_item.get_artwork()

        fanart = (
            get_infolabel('Player.Art(fanart)')
            or get_infolabel('Player.Art(artist.fanart)')
            or get_infolabel('Player.Art(tvshow.fanart)')
            or art.get('fanart')
            or art.get('tvshow.fanart'))

        poster = (
            get_infolabel('Player.Art(poster)')
            or get_infolabel('Player.Art(artist.poster)')
            or get_infolabel('Player.Art(tvshow.poster)')
            or get_infolabel('Player.Icon')
            or art.get('poster')
            or art.get('tvshow.poster'))

        jobs.append(('previous_poster', 'blur', 'Player.Poster', poster))
        jobs.append(('previous_fanart', 'blur', 'Player.Fanart', fanart))
        return jobs

    def update_artwork(self, generation, player_item):
        """
        Primez: Make each image outside _player_lock, so the Kodi callbacks do not wait for the image work.
        Set the image properties only while generation is still the playing item. Returns False when the item changed.
        """
        for attribute, method, prefix, artwork in self.get_artwork_jobs(player_item):
            with self._player_lock:
                if generation != self._playing_generation:
                    return False
                if artwork == getattr(self, attribute):
                    continue
            image = ImageFunctions(method=method, is_thread=False, prefix=prefix, artwork=artwork)
            output = image.get_output()
            with self._player_lock:
                if generation != self._playing_generation:
                    return False
                image.set_properties(output)
                setattr(self, attribute, artwork)
        return True

    def clear_artwork(self):
        self.clear_property('CropImage')
        self.clear_property('CropImage.Original')
        self.clear_property('Poster.BlurImage')
        self.clear_property('Poster.BlurImage.Original')
        self.clear_property('Fanart.BlurImage')
        self.clear_property('Fanart.BlurImage.Original')
        self.previous_clearlogo = None
        self.previous_poster = None
        self.previous_fanart = None

    def on_fullscreen(self):
        with self._player_lock:
            scrobbler, player_item = self.scrobbler, self.player_item
        if not scrobbler:
            return
        try:
            if not self.isPlayingVideo():
                return
            if (self.getTime() / self.getTotalTime()) < 0.8:
                return
        except (ZeroDivisionError, RuntimeError):
            return
        self.scrobble('sync', scrobbler, player_item)

    def get_playingitem(self):
        with self._player_lock:
            try:
                previous = self._get_playingitem()
            except RuntimeError:  # Primez: Playback ended before the callback finished
                self.reset_properties()
                return
        if previous:  # Primez: Stop the scrobblers of the previous item outside _player_lock
            self.scrobble('stop', *previous, update=False)

    def start_player_work(self, player_item, scrobble=False):
        """
        Primez: Kodi runs the player callbacks in the service thread, so slow work there also stops the service monitor
        and delays the pause and stop callbacks. Make the artwork and start the scrobblers in a separate thread.
        """
        SafeThread(target=self.player_work, args=[self._playing_generation, player_item, scrobble]).start()

    def player_work(self, generation, player_item, scrobble=False):
        """ Primez: Work on player_item, the item of generation, so the slow work does not need _player_lock """
        try:
            if not self.update_artwork(generation, player_item):
                return
        except RuntimeError:  # Playback ended before the work finished
            with self._player_lock:
                if generation == self._playing_generation:
                    self.reset_properties()
            return
        if not scrobble:
            return
        # Start the selected scrobblers after any resume seek.
        self.wait_for_seek(10)
        self.scrobbler_start(generation)

    def _get_playingitem(self):
        """ Primez: Returns (scrobbler, player_item) of the previous item when the playing item changed """
        # Check that video other than dummy splash video is playing
        playing_file = self.getPlayingFile()
        if playing_file and playing_file.endswith('dummy.mp4'):
            self.reset_properties()
            return

        # Get fresh info tags etc. Primez: Keep the current player_item until the item changes
        player_item = PlayerItem(self)
        current_item = (
            player_item.dbtype,
            player_item.dbid,
            player_item.imdb_id,
            player_item.query,
            player_item.year,
            player_item.season,
            player_item.episode,
        )

        # Avoid resetting the same item
        if self.previous_item and current_item == self.previous_item:
            return

        # Update scrobbler
        previous = (self.scrobbler, self.player_item) if self.scrobbler else None
        self._playing_generation += 1
        self.player_item = player_item
        self.current_item = current_item
        self.scrobbler = PlayerScrobblerFactory(total_time=self.getTotalTime())

        # Clear properties and store the last cleared item
        self.previous_item = self.current_item
        self.clear_properties()

        # Extra info only for Movies and Episodes. Exit early and only update monitor art for other types. TODO: Maybe get extra PVR info?
        if player_item.dbtype not in ('movie', 'episode', ):
            self.start_player_work(player_item)
            return previous

        # Update our properties. Primez: The details need no image work, so they are set first
        self.set_properties(player_item.details)

        # Update ratings as their providers finish, without holding up the scrobbler
        self.start_ratings(player_item)

        # Primez: Update our artwork manipulations and start the scrobblers in the player work thread
        self.start_player_work(player_item, scrobble=True)
        return previous
