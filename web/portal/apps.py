from django.apps import AppConfig


class PortalConfig(AppConfig):
    name = "portal"

    def ready(self):
        # Speed: every database question used to cost four network round trips (a ping, the time limit, the question, the commit).
        # The web app now sends the time limit together with the question and does not ping first; a dead connection is retried
        # by db._run (it throws the pool away and tries again), exactly as the 5-minute engine does. Streamlit is not affected.
        import db
        db.PRE_PING = False
        db.MERGE_TIMEOUT = True
