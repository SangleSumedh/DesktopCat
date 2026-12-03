"""Quiet looping background music, played by Windows' own MCI player.

It is separate from winsound, so purrs and meows play over the top of it.
"""
import ctypes

VOLUME = 30             # out of 1000, i.e. 3%
_send = ctypes.WinDLL("winmm").mciSendStringW


def command(text):
    """Run one MCI command; returns (ok, reply)."""
    reply = ctypes.create_unicode_buffer(128)
    error = _send(text, reply, len(reply), None)
    return error == 0, reply.value


class Music:
    def __init__(self, path):
        self.path = path
        self.opened = self.playing = False
        self.failed = False             # no player or bad file: don't keep retrying

    def set(self, on):
        """Call as often as you like: starts, pauses or carries on as needed."""
        if on == self.playing or (on and self.failed):
            return
        if not on:
            command("pause catmusic")
            self.playing = False
            return
        if not self.opened:
            self.opened = command(f'open "{self.path}" type mpegvideo alias catmusic')[0]
        # the volume must be set before any sound comes out
        if (self.opened and command(f"setaudio catmusic volume to {VOLUME}")[0]
                and command("play catmusic repeat")[0]):
            self.playing = True
        else:
            self.failed = True
            self.close()

    def close(self):
        if self.opened:
            command("close catmusic")
        self.opened = self.playing = False
