"""Where the user's configuration and workspace live."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .profile import Profile

APP_NAME = "tutor-any-lecture"
# The root certificates that macOS keeps as a file.
MACOS_CERTIFICATES = Path("/etc/ssl/cert.pem")


def config_dir() -> Path:
    """The per-user config folder. Computed on every call; never created here."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / APP_NAME
        return Path.home() / "AppData" / "Roaming" / APP_NAME
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / APP_NAME
    return Path.home() / ".config" / APP_NAME


def workspace(profile: Profile | None = None) -> Path:
    """The profile's workspace folder with ``~`` expanded; ProfileError when it is not a full path."""
    # Imported here: profile.py imports config_dir from this module.
    from .profile import check_workspace, load_profile

    if profile is None:
        profile = load_profile()
    check_workspace(profile.workspace)
    return Path(profile.workspace).expanduser()


def use_system_certificates() -> None:
    """Give a Python without root certificates the ones of macOS; call it before the first request.

    Python from python.org has none until its "Install Certificates.command" has been run.
    A no-op on other systems, when Python has certificates and when SSL_CERT_FILE or SSL_CERT_DIR
    is set: the learner chose where they lie, and Python counts those of a folder as none.
    """
    chosen = os.environ.get("SSL_CERT_FILE") or os.environ.get("SSL_CERT_DIR")
    if sys.platform != "darwin" or chosen or not MACOS_CERTIFICATES.is_file():
        return
    import ssl

    if ssl.create_default_context().cert_store_stats()["x509_ca"] == 0:
        os.environ["SSL_CERT_FILE"] = str(MACOS_CERTIFICATES)
