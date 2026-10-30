def set_defaultplayer(set_defaultplayer, **kwargs):
    from tmdbhelper.lib.player.config.default import PlayerDefault
    return PlayerDefault(set_defaultplayer).select()


def customise_players():
    from tmdbhelper.lib.player.config.customise.menu import PlayerCustomiseDialogMenu
    PlayerCustomiseDialogMenu()
