"""Refresh the existing desktop shortcut target from a signed portable release."""
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from desktop import drive
from desktop.store import atomic
from .identity import verified_launcher


def refresh(version):
    """Returns True when this computer's desktop shortcut starts the launcher of this version (or there is no
    shortcut launcher to refresh): from then on the shortcut finds the archive under either set of folder names."""
    if os.environ.get('ARTARCHIVE_PORTABLE_VERSION') != version:
        return False
    root = drive.locate()
    if root is None:
        return False
    target = Path(os.environ['LOCALAPPDATA']) / 'ArtArchive-Public' / 'Launcher' / 'ArtArchive.exe'
    folder = drive.place(root, drive.SOFTWARE) / '历史软件版本' / version
    try:
        if not target.exists():
            return True
        if not target.is_file() or any(drive.linked(item) for item in (target, target.parent, target.parent.parent)):
            return False
        data = verified_launcher(folder, version)
        if target.read_bytes() != data:
            atomic(target, data)
        return target.read_bytes() == data
    except (OSError, ValueError, InvalidSignature):
        # A partially synced release or an open bootstrap can be retried at the next launch.
        return False
