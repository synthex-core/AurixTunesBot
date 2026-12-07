import asyncio
import sys

if sys.platform != "win32":
    try:
        import uvloop
        uvloop.install()
    except (ImportError, Exception):
        pass

try:
    loop = asyncio.get_event_loop()
except RuntimeError:
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
else:
    if loop.is_closed():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

import AurixTunes.core.patch
import AurixTunes.core.button_style

from AurixTunes.core.bot import Aurix
from AurixTunes.core.dir import dirr
from AurixTunes.core.git import git
from AurixTunes.core.userbot import Userbot
from AurixTunes.misc import dbb, heroku
from AurixTunes.logging import LOGGER

dirr()
git()
dbb()
heroku()

app = Aurix()
userbot = Userbot()

from AurixTunes.platforms import *

Apple = AppleAPI()
Carbon = CarbonAPI()
Saavn = SaavnAPI()
SoundCloud = SoundAPI()
Spotify = SpotifyAPI()
Resso = RessoAPI()
Telegram = TeleAPI()
YouTube = YouTubeAPI()
Resolver = MultiResolver()
