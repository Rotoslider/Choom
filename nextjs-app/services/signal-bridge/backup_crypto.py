"""Backups leave this machine encrypted (2026-12-10).

Everything the bridge sends to Google Drive (dev.db, memories.db, the config bundle
with the API keys and Google token, the reference images, the selfie archives) is
encrypted with age (https://age-encryption.org) to a public key first, so Google, or
anyone who gets into the Google account, sees only noise. Encrypting needs only the
public key; reading a backup needs the matching private key, which never goes to Drive.

The keys live outside the repo, in ~/.config/choom-backup/ (folder 700, files 600):
  key.txt         the private key (AGE-SECRET-KEY-...): for a restore, and for the
                  check that each encrypted copy reads back before it is sent
  recipients.txt  the public key (age1...): what backups are encrypted to
Make them once (age 1.3+ makes a post-quantum key, which needs age 1.3+ to read):
  mkdir -m 700 ~/.config/choom-backup && cd ~/.config/choom-backup
  age-keygen -o key.txt && age-keygen -y key.txt > recipients.txt && chmod 600 *
Restore a backup:
  age -d -i ~/.config/choom-backup/key.txt dev-2026-12-11.db.age > dev.db
Lose the private key and every encrypted backup is lost with it: keep copies of key.txt
away from this machine (not on Google Drive).

No age binary or no public key: nothing is uploaded (never in the clear) and the owner
is told. CHOOM_BACKUP_KEY_DIR points somewhere else (the tests use it).
"""
import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

SUFFIX = ".age"


class EncryptionUnavailable(RuntimeError):
    """Backups can't be encrypted here, so they must not be uploaded."""


def key_dir() -> Path:
    return Path(os.environ.get("CHOOM_BACKUP_KEY_DIR") or Path.home() / ".config" / "choom-backup")


def age_binary(name: str = "age") -> Optional[str]:
    """The age tool: on PATH, or where Homebrew puts it (launchd's PATH is short)."""
    found = shutil.which(name)
    if found:
        return found
    for folder in ("/opt/homebrew/bin", "/usr/local/bin", str(Path.home() / ".local/bin")):
        candidate = Path(folder) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def not_ready() -> str:
    """Why backups can't be encrypted here, or "" when they can."""
    if not age_binary():
        return "the age encryption tool isn't installed (brew install age)"
    recipients = key_dir() / "recipients.txt"
    try:
        if "age1" not in recipients.read_text():
            return f"{recipients} has no public key in it"
    except OSError:
        return f"the backup public key {recipients} is missing"
    return ""


def _sha256(stream) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1 << 20), b""):
        digest.update(chunk)
    return digest.hexdigest()


def encrypt(source, folder) -> Path:
    """Encrypt `source` into `folder` as <name>.age and check it reads back; returns its path."""
    why = not_ready()
    if why:
        raise EncryptionUnavailable(why)
    source = Path(source)
    sealed = Path(folder) / (source.name + SUFFIX)
    done = subprocess.run([age_binary(), "-R", str(key_dir() / "recipients.txt"), "-o", str(sealed), str(source)],
                          capture_output=True, timeout=3600)
    if done.returncode != 0:
        sealed.unlink(missing_ok=True)
        raise RuntimeError(f"age could not encrypt {source.name}: {done.stderr.decode(errors='replace').strip()[:300]}")
    reads_back(source, sealed)
    return sealed


def reads_back(source, sealed) -> bool:
    """Decrypt the copy with the private key and compare it with the original: a backup
    that can't be read back is no backup (a public key changed without its private key,
    a disk error). False when the private key isn't on this machine (nothing to check with)."""
    key = key_dir() / "key.txt"
    if not key.is_file():
        return False
    proc = subprocess.Popen([age_binary(), "-d", "-i", str(key), str(sealed)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    got = _sha256(proc.stdout)
    err = proc.stderr.read().decode(errors="replace").strip()
    if proc.wait() != 0:
        raise RuntimeError(f"the encrypted {Path(source).name} doesn't open with {key}: {err[:300]}")
    with open(source, "rb") as original:
        if got != _sha256(original):
            raise RuntimeError(f"the encrypted {Path(source).name} doesn't match the original")
    return True
