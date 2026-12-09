"""Refresh the existing desktop shortcut target from a signed portable release."""
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from desktop import drive
from desktop.store import atomic
from .identity import verified_launcher


def refresh(version):
    if os.environ.get('ARTARCHIVE_PORTABLE_VERSION') != version:
        return
    root = drive.locate()
    if root is None:
        return
    target = Path(os.environ['LOCALAPPDATA']) / 'ArtArchive-Public' / 'Launcher' / 'ArtArchive.exe'
    folder = root / drive.SOFTWARE / '历史软件版本' / version
    try:
        if not target.is_file() or any(drive.linked(item) for item in (target, target.parent, target.parent.parent)):
            return
        data = verified_launcher(folder, version)
        if target.read_bytes() != data:
            atomic(target, data)
    except (OSError, ValueError, InvalidSignature):
        # A partially synced release or an open bootstrap can be retried at the next launch.
        return
