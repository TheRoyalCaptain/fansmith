"""Translations follow the system language."""

import gettext as _gettext
import os

_here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_local = os.path.join(_here, "build", "locale")  # running from a source checkout
_translation = _gettext.translation("fansmith", _local if os.path.isdir(_local) else None,
                                    fallback=True)
_ = _translation.gettext
