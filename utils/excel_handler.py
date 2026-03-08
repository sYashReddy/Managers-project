
import pandas as pd
from filelock import FileLock, Timeout
import os, shutil, datetime, zipfile
import logging

# Use the central application logger so messages go to logs/app.log
LOG = logging.getLogger('project_portal')

# Use explicit paths relative to project root
DATA_FILE = "data/data.xlsx"
LOCK_PATH = DATA_FILE + ".lock"

def backup_excel():
    """Create a timestamped backup of DATA_FILE in the backup directory.

    This also prunes old backups to avoid unbounded disk usage (keeps the
    most-recent `max_keep` files). Change `max_keep` below if you want a
    different retention policy.
    """
    if os.path.exists(DATA_FILE):
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        # Ensure the backup directory exists before copying the file
        backup_dir = os.path.join(os.path.dirname(DATA_FILE), "backup")
        os.makedirs(backup_dir, exist_ok=True)
        dest_xlsx = os.path.join(backup_dir, f"data_{ts}.xlsx")
        try:
            # copy then compress to a zip to save space
            shutil.copy(DATA_FILE, dest_xlsx)
            dest_zip = dest_xlsx + ".zip"
            with zipfile.ZipFile(dest_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                # store the file inside the archive with a stable name
                zf.write(dest_xlsx, arcname=os.path.basename(DATA_FILE))
            # remove the intermediate .xlsx once zipped
            try:
                os.remove(dest_xlsx)
            except Exception:
                pass
        except Exception:
            # if backup/capture fails, continue without blocking the main write
            pass

        # Prune old backups (keep last N zip files)
        try:
            max_keep = 20
            files = [f for f in os.listdir(backup_dir) if f.startswith('data_') and f.endswith('.zip')]
            files.sort()  # timestamps in filename mean lexical sort is chronological
            if len(files) > max_keep:
                to_remove = files[0:len(files)-max_keep]
                for fn in to_remove:
                    try:
                        os.remove(os.path.join(backup_dir, fn))
                    except Exception:
                        # ignore failures to remove individual backup files
                        pass
        except Exception:
            # non-fatal; do not stop the write if pruning fails
            pass

def read_sheet(name):
    return pd.read_excel(DATA_FILE, sheet_name=name)

def write_sheet(name, df, lock_timeout=60, user_email=None):
    """Write a DataFrame to the named sheet in the DATA_FILE.

    Uses a file lock with a timeout (seconds). Raises filelock.Timeout if the lock
    cannot be acquired within lock_timeout seconds.
    """
    lock = FileLock(LOCK_PATH)
    meta_path = LOCK_PATH + '.meta'
    success = False
    try:
        # Acquire the lock with timeout to avoid blocking forever
        LOG.info('Attempting to acquire lock for sheet=%s (timeout=%s) user=%s', name, lock_timeout, user_email)
        lock.acquire(timeout=lock_timeout)
        LOG.info('Lock acquired for sheet=%s by user=%s', name, user_email)
        # write meta ownership info so other processes can inspect
        try:
            if user_email:
                with open(meta_path, 'w', encoding='utf-8') as mf:
                    mf.write(f"{user_email}\n{datetime.datetime.now().isoformat()}")
                LOG.info('Wrote lock meta for user %s (sheet=%s)', user_email, name)
        except Exception:
            LOG.exception('Failed to write lock meta')
    except Timeout:
        LOG.info('Lock acquisition timed out for %s (user=%s)', name, user_email)
        # If lock acquisition timed out, check meta file to see who owns it
        try:
            if os.path.exists(meta_path) and user_email:
                try:
                    with open(meta_path, 'r', encoding='utf-8') as mf:
                        owner = mf.readline().strip()
                except Exception:
                    owner = None
                # allow same user to wait a bit longer
                if owner == user_email:
                    LOG.info('Lock is owned by same user (%s), retrying...', user_email)
                    # try again with extended timeout
                    lock.acquire(timeout=lock_timeout)
                    try:
                        if user_email:
                            with open(meta_path, 'w', encoding='utf-8') as mf:
                                mf.write(f"{user_email}\n{datetime.datetime.now().isoformat()}")
                    except Exception:
                        LOG.exception('Failed to refresh lock meta')
                else:
                    LOG.info('Lock is owned by different user (%s), denying', owner)
                    raise
            else:
                raise
        except Timeout:
            LOG.info('Extended lock acquisition also timed out for %s', name)
            raise

    try:
        # Use mode='a' and replace existing sheet if present
        with pd.ExcelWriter(DATA_FILE, engine="openpyxl", mode="a", if_sheet_exists="replace") as writer:
            df.to_excel(writer, sheet_name=name, index=False)
        success = True
    finally:
        try:
            lock.release()
            LOG.info('Lock released for sheet=%s by user=%s', name, user_email)
        except Exception:
            # If release fails, there's not much we can do; let it go
            pass
        # remove meta file on release
        try:
            if os.path.exists(meta_path):
                os.remove(meta_path)
                LOG.info('Removed lock meta for sheet=%s after release', name)
        except Exception:
            pass

    # Create backup only after the lock has been released and write succeeded
    if success:
        try:
            # Throttle backups: only create a new backup if the most recent
            # one is older than min_hours (default 6 hours).
            backup_if_due(min_hours=6)
        except Exception:
            # non-fatal; do not raise if backup fails
            pass


def clear_lock_owner(user_email):
    """Clear the lock meta file if it's owned by the given user_email.

    Returns True if the meta file was removed, False otherwise.
    This does NOT forcibly remove the lock file itself (that may be held by
    another process); it only clears the ownership metadata so other users
    aren't blocked by a stale meta entry after logout.
    """
    meta_path = LOCK_PATH + '.meta'
    try:
        if not user_email:
            return False
        if os.path.exists(meta_path):
            try:
                with open(meta_path, 'r', encoding='utf-8') as mf:
                    owner = mf.readline().strip()
            except Exception:
                owner = None
            if owner == user_email:
                try:
                    os.remove(meta_path)
                    LOG.info('Cleared lock meta for user %s', user_email)
                    return True
                except Exception:
                    LOG.exception('Failed to remove lock meta for %s', user_email)
                    return False
    except Exception:
        LOG.exception('Error while clearing lock meta for %s', user_email)
    return False


def read_lock_meta():
    """Read and return the lock meta information as a dict or None.

    Returns {'owner': email, 'timestamp': iso_str} or None if no meta.
    """
    meta_path = LOCK_PATH + '.meta'
    try:
        if os.path.exists(meta_path):
            with open(meta_path, 'r', encoding='utf-8') as mf:
                owner = mf.readline().strip()
                ts = mf.readline().strip()
            return {'owner': owner or None, 'timestamp': ts or None}
    except Exception:
        LOG.exception('Failed to read lock meta')
    return None


def force_clear_lock_meta():
    """Forcefully remove the lock meta file if present. Returns True if removed."""
    meta_path = LOCK_PATH + '.meta'
    try:
        if os.path.exists(meta_path):
            os.remove(meta_path)
            LOG.info('Force-removed lock meta file')
            return True
    except Exception:
        LOG.exception('Failed to force-remove lock meta')
    return False


def backup_if_due(min_hours=6):
    """Create a backup only if the most recent backup is older than min_hours.

    This inspects the backup directory for existing compressed backups (.zip)
    and creates a new one only when the latest is older than min_hours hours.
    """
    try:
        backup_dir = os.path.join(os.path.dirname(DATA_FILE), "backup")
        os.makedirs(backup_dir, exist_ok=True)
        # find existing zip backups
        zips = [os.path.join(backup_dir, f) for f in os.listdir(backup_dir)
                if f.startswith('data_') and f.endswith('.zip')]
        if not zips:
            LOG.info('No backups found; creating initial backup')
            backup_excel()
            return

        latest = max(zips, key=os.path.getmtime)
        latest_mtime = datetime.datetime.fromtimestamp(os.path.getmtime(latest))
        age = datetime.datetime.now() - latest_mtime
        if age.total_seconds() >= (min_hours * 3600):
            LOG.info('Last backup older than %s hours (%s); creating backup', min_hours, age)
            backup_excel()
        else:
            LOG.info('Skipping backup; last backup was %s ago (< %s hours)', age, min_hours)
    except Exception:
        LOG.exception('Failed during backup_if_due check; skipping backup')
