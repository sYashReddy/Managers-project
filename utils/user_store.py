import json
import os
from werkzeug.security import generate_password_hash, check_password_hash
import logging
import pandas as pd
from utils.excel_handler import read_sheet, write_sheet

LOG = logging.getLogger(__name__)

USERS_FILE = os.path.join('data', 'users.json')
USERS_SHEET = 'Users'


def _load():
    if not os.path.exists(USERS_FILE):
        return {}
    try:
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        LOG.exception('Failed to load users.json: %s', e)
        return {}


def _save(data):
    os.makedirs(os.path.dirname(USERS_FILE), exist_ok=True)
    with open(USERS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)


def ensure_default_admin():
    data = _load()
    if not any(u.get('is_admin') for u in data.values()):
        # create a default admin if none exist
        email = 'admin@example.com'
        LOG.warning('No admin found - creating default admin: %s / password: admin', email)
        data[email] = {
            'email': email,
            'name': 'Administrator',
            'password_hash': generate_password_hash('admin'),
            'is_admin': True,
            'approved': True
        }
        _save(data)
        # Also persist admin into the Excel Users sheet
        try:
            try:
                users_df = read_sheet(USERS_SHEET)
            except Exception:
                users_df = pd.DataFrame(columns=['email', 'name', 'password_hash', 'is_admin', 'approved'])
            new_row = {
                'email': email,
                'name': 'Administrator',
                'password_hash': data[email]['password_hash'],
                'is_admin': True,
                'approved': True
            }
            users_df = pd.concat([users_df, pd.DataFrame([new_row])], ignore_index=True)
            write_sheet(USERS_SHEET, users_df)
        except Exception:
            LOG.exception('Failed to write default admin to Excel sheet')
        return data[email]
    return None


def add_user(email, name, password):
    data = _load()
    if email in data:
        return None
    data[email] = {
        'email': email,
        'name': name,
        'password_hash': generate_password_hash(password),
        'is_admin': False,
        'approved': False
    }
    _save(data)
    LOG.info('New user signup: %s', email)
    # Also append this signup to the Excel Users sheet (store hash, not plain password)
    try:
        try:
            users_df = read_sheet(USERS_SHEET)
        except Exception:
            users_df = pd.DataFrame(columns=['email', 'name', 'password_hash', 'is_admin', 'approved'])
        new_row = {
            'email': email,
            'name': name,
            'password_hash': data[email]['password_hash'],
            'is_admin': False,
            'approved': False
        }
        users_df = pd.concat([users_df, pd.DataFrame([new_row])], ignore_index=True)
        write_sheet(USERS_SHEET, users_df)
    except Exception:
        LOG.exception('Failed to write new signup to Excel sheet')
    return data[email]


def authenticate(email, password):
    data = _load()
    user = data.get(email)
    if not user:
        return None
    if check_password_hash(user.get('password_hash', ''), password):
        return user
    return None


def get_user(email):
    data = _load()
    return data.get(email)


def list_users():
    data = _load()
    return list(data.values())


def list_pending():
    data = _load()
    return [u for u in data.values() if not u.get('approved')]


def approve_user(email):
    data = _load()
    if email not in data:
        return False
    data[email]['approved'] = True
    _save(data)
    LOG.info('User approved: %s', email)
    # Reflect approval in the Excel Users sheet
    try:
        try:
            users_df = read_sheet(USERS_SHEET)
            users_df.loc[users_df['email'] == email, 'approved'] = True
            write_sheet(USERS_SHEET, users_df)
        except Exception:
            # if sheet doesn't exist or update fails, ignore but log
            LOG.exception('Failed to update approval in Excel sheet for %s', email)
    except Exception:
        pass
    return True


def delete_user(email):
    data = _load()
    if email in data:
        del data[email]
        _save(data)
        LOG.info('User deleted: %s', email)
        # Also remove from the Excel Users sheet if present
        try:
            try:
                users_df = read_sheet(USERS_SHEET)
            except Exception:
                users_df = None
            if users_df is not None and 'email' in users_df.columns:
                users_df = users_df[users_df['email'] != email]
                try:
                    write_sheet(USERS_SHEET, users_df)
                except Exception:
                    LOG.exception('Failed to write Users sheet when deleting %s', email)
        except Exception:
            LOG.exception('Failed to remove user %s from Users sheet', email)
        return True
    return False
