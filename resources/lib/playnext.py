from __future__ import (
    division, absolute_import, print_function, unicode_literals
)

import math
import os
import threading

import xbmc
import xbmcaddon

from .lazylogger import LazyLogger
from .dialogs import PlayNextDialog
from .utils import translate_path, ticks_to_seconds

log = LazyLogger(__name__)

# TV PC patch: the Up next card counts down this many seconds, then starts the next episode.
COUNTDOWN_SECONDS = 15


class PlayNextService(threading.Thread):

    stop_thread = False
    monitor = None

    def __init__(self, play_monitor):
        super(PlayNextService, self).__init__()
        self.monitor = play_monitor

    def get_credits_start(self, play_data, duration):
        # TV PC patch: where the credits start (Intro Skipper's Outro segment), in seconds, or None. Only trusted
        # when it sits in the last 10 minutes of the second half of the file.
        from .play_utils import get_media_segments
        try:
            segments = get_media_segments(play_data.get("item_id")) or []
        except Exception as error:
            log.error("PlayNextService: couldn't read media segments: {0}".format(error))
            return None
        for segment in segments:
            if segment.get("Type") != "Outro" or segment.get("StartTicks") is None:
                continue
            start = ticks_to_seconds(segment.get("StartTicks"))
            if duration / 2 < start < duration - 5 and start > duration - 600:
                return start
        return None

    def run(self):

        from .play_utils import get_playing_data
        settings = xbmcaddon.Addon()
        play_next_trigger_time = int(settings.getSetting('play_next_trigger_time'))

        play_next_dialog = None
        play_next_triggered = False
        is_playing = False

        now_playing = None
        credits_start = None  # TV PC patch
        credits_checked = False  # TV PC patch

        while not xbmc.Monitor().abortRequested() and not self.stop_thread:

            player = xbmc.Player()
            if player.isPlaying():

                if not is_playing:
                    settings = xbmcaddon.Addon()
                    play_next_trigger_time = int(settings.getSetting('play_next_trigger_time'))
                    log.debug("New play_next_trigger_time value: {0}".format(play_next_trigger_time))

                now_playing_file = player.getPlayingFile()
                if now_playing_file != now_playing:
                    # If the playing file has changed, reset the play next values
                    if play_next_dialog is not None:  # TV PC patch
                        play_next_dialog.close()
                    play_next_dialog = None
                    play_next_triggered = False
                    now_playing = now_playing_file
                    credits_start = None  # TV PC patch
                    credits_checked = False  # TV PC patch

                duration = player.getTotalTime()
                position = player.getTime()
                trigger_time = play_next_trigger_time  # 300
                time_to_end = (duration - position)

                # TV PC patch: once per episode, look up where its credits start
                if trigger_time > 0 and not credits_checked and duration > 0:
                    play_data = get_playing_data()
                    if play_data.get("item_id") is not None:
                        credits_checked = True
                        if play_data.get("item_type") == "Episode" and play_data.get("next_episode") is not None:
                            credits_start = self.get_credits_start(play_data, duration)
                            log.debug("PlayNextService: credits start at {0}".format(credits_start))

                # TV PC patch: show the card when the credits start, or trigger_time seconds before the end when
                # Intro Skipper has no credits marker. The countdown then ends 15 seconds into the credits, or just
                # before the end of the file, so no part of the episode is cut off.
                if credits_start is not None:
                    show_at = credits_start
                    play_at = min(credits_start + COUNTDOWN_SECONDS, duration - 2)
                else:
                    show_at = duration - trigger_time
                    play_at = duration - 2

                if (trigger_time > 0 and duration > 0 and not play_next_triggered and position >= show_at
                        and play_next_dialog is None):
                    play_next_triggered = True
                    log.debug("play_next_triggered hit at {0} seconds from end".format(time_to_end))

                    play_data = get_playing_data()
                    log.debug("play_next_triggered play_data : {0}".format(play_data))

                    next_episode = play_data.get("next_episode")
                    item_type = play_data.get("item_type")

                    if next_episode is not None and item_type == "Episode":

                        settings = xbmcaddon.Addon()
                        plugin_path = settings.getAddonInfo('path')
                        plugin_path_real = translate_path(os.path.join(plugin_path))

                        play_next_dialog = PlayNextDialog("PlayNextDialog.xml", plugin_path_real, "default", "720p")
                        play_next_dialog.set_episode_info(next_episode)
                        if play_next_dialog is not None:
                            play_next_dialog.show()

                elif play_next_dialog is not None and position < show_at - 5:
                    # TV PC patch: the viewer went back before the credits; take the card down so it can come back
                    play_next_dialog.close()
                    play_next_dialog = None
                    play_next_triggered = False

                # TV PC patch: the countdown. It pauses with playback, since it follows the playing position.
                if (play_next_dialog is not None and not play_next_dialog.dismissed
                        and not play_next_dialog.play_called):
                    remaining = play_at - position
                    if remaining <= 0:
                        log.debug("PlayNextService: countdown over, playing the next episode")
                        play_next_dialog.play_next()
                    elif remaining <= COUNTDOWN_SECONDS:
                        play_next_dialog.set_countdown(math.ceil(remaining))
                    else:
                        play_next_dialog.set_countdown(None)

                is_playing = True

            else:
                play_next_triggered = False
                if play_next_dialog is not None:
                    play_next_dialog.close()
                    del play_next_dialog
                    play_next_dialog = None

                is_playing = False
                now_playing = None

            if xbmc.Monitor().waitForAbort(1):
                break

    def stop_service(self):
        log.debug("PlayNextService Stop Called")
        self.stop_thread = True
