"""Fansmith: fan profiles for Linux desktops."""

__version__ = "0.1.0~beta2"
APP_ID = "io.github.theroyalcaptain.Fansmith"
BUS_PATH = "/io/github/theroyalcaptain/Fansmith"
URL = "https://github.com/TheRoyalCaptain/fansmith"


class FansmithError(Exception):
    """An error with a stable code that the app translates."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail
