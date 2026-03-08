
from flask import Flask, render_template, request, redirect, session, jsonify, abort
from filelock import Timeout as LockTimeout
import logging
from utils import user_store
from functools import wraps
import os

LOG = logging.getLogger('project_portal')
LOG.setLevel(logging.INFO)
os.makedirs('logs', exist_ok=True)
fh = logging.FileHandler('logs/app.log')
fh.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
LOG.addHandler(fh)

# ensure default admin exists
user_store.ensure_default_admin()

def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get('user_email'):
            return redirect('/login')
        user = user_store.get_user(session.get('user_email'))
        if not user or not user.get('approved'):
            return redirect('/login')
        return f(*args, **kwargs)
    return wrapper
import pandas as pd
from utils.excel_handler import read_sheet, write_sheet, clear_lock_owner, read_lock_meta, force_clear_lock_meta

app = Flask(__name__)
app.secret_key = "portal_secret_key"


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        user = user_store.authenticate(email, password)
        if user:
            if not user.get('approved'):
                LOG.info('Unapproved user login attempt: %s', email)
                return render_template('login.html', error='Account pending approval')
            session['user_email'] = email
            session['is_admin'] = user.get('is_admin', False)
            LOG.info('User logged in: %s', email)
            return redirect('/')
        return render_template('login.html', error='Invalid credentials')
    return render_template('login.html')


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        name = request.form.get('name')
        email = request.form.get('email')
        password = request.form.get('password')
        u = user_store.add_user(email, name, password)
        if not u:
            return render_template('signup.html', error='User already exists')
        LOG.info('New signup: %s', email)
        return render_template('signup.html', message='Signup received; waiting for admin approval')
    return render_template('signup.html')


@app.route('/logout')
def logout():
    user_email = session.get('user_email')
    try:
        if user_email:
            # clear any lock ownership metadata for this user so others aren't blocked
            try:
                cleared = clear_lock_owner(user_email)
                if cleared:
                    LOG.info('Cleared lock meta for %s on logout', user_email)
            except Exception:
                LOG.exception('Error clearing lock meta for %s on logout', user_email)
    finally:
        session.pop('user_email', None)
        session.pop('is_admin', None)
    return redirect('/login')


@app.route('/admin/users')
@login_required
def admin_users():
    # only admins
    if not session.get('is_admin'):
        # explicitly forbid access to non-admins
        abort(403)
    pending = user_store.list_pending()
    # try to also show the Users Excel sheet (if available)
    try:
        users_df = read_sheet('Users')
        users = users_df.to_dict('records')
    except Exception:
        users = None
    return render_template('admin_users.html', pending=pending, users=users)


@app.route('/admin')
@login_required
def admin_index():
    # simple convenience redirect for admins
    if not session.get('is_admin'):
        abort(403)
    return redirect('/admin/users')


@app.context_processor
def inject_lock_meta():
    # make lock meta available to all templates (may be None)
    try:
        lm = read_lock_meta()
    except Exception:
        lm = None
    return {'lock_meta': lm}


@app.route('/admin/locks', methods=['GET', 'POST'])
@login_required
def admin_locks():
    if not session.get('is_admin'):
        abort(403)
    if request.method == 'POST':
        # admin requested to clear the lock meta (force)
        try:
            cleared = force_clear_lock_meta()
            if cleared:
                LOG.info('Admin %s force-cleared lock meta', session.get('user_email'))
        except Exception:
            LOG.exception('Failed to force-clear lock meta')
        return redirect('/admin/locks')
    lm = read_lock_meta()
    return render_template('admin_locks.html', lock_meta=lm)


@app.route('/admin/approve', methods=['POST'])
@login_required
def admin_approve():
    if not session.get('is_admin'):
        return jsonify({'status': 'forbidden'}), 403
    email = request.form.get('email')
    if not email:
        return redirect('/admin/users')
    user_store.approve_user(email)
    LOG.info('Admin %s approved user %s', session.get('user_email'), email)
    return redirect('/admin/users')


@app.route('/admin/delete_user', methods=['POST'])
@login_required
def admin_delete_user():
    if not session.get('is_admin'):
        return jsonify({'status': 'forbidden'}), 403
    email = request.form.get('email')
    if not email:
        return redirect('/admin/users')
    user_store.delete_user(email)
    LOG.info('Admin %s deleted user %s', session.get('user_email'), email)
    return redirect('/admin/users')

@app.route("/")
@login_required
def projects():
    # Read projects and annotate with application counts for display
    projects_df = read_sheet("Projects")
    # Replace NaN/NA values (from Excel) with empty strings so templates don't render 'nan'
    try:
        projects_df = projects_df.fillna('')
    except Exception:
        pass
    try:
        apps = read_sheet("Applications")
        counts = apps.groupby('project_id').size().to_dict()
    except Exception:
        counts = {}
    # map counts onto projects, default 0
    projects_df['app_count'] = projects_df['project_id'].map(lambda x: int(counts.get(x, 0)))
    projects = projects_df.to_dict("records")
    return render_template("projects.html", projects=projects)


@app.route('/add_project', methods=['POST'])
@login_required
def add_project():
    # simple validation + append new project row
    name = request.form.get('project_name', '').strip()
    description = request.form.get('description', '').strip()
    status = request.form.get('status', 'Open').strip() or 'Open'
    if not name:
        return redirect('/?error=Project name is required')
    try:
        projects_df = read_sheet('Projects')
    except Exception:
        # If sheet missing, create minimal DataFrame
        projects_df = pd.DataFrame(columns=['project_id', 'project_name', 'description', 'status'])
    new_id = int(projects_df['project_id'].max()) + 1 if len(projects_df) else 1
    new_row = {'project_id': new_id, 'project_name': name, 'description': description, 'status': status}
    projects_df = pd.concat([projects_df, pd.DataFrame([new_row])])
    try:
        write_sheet('Projects', projects_df, user_email=session.get('user_email'))
        return redirect('/')
    except LockTimeout:
        return redirect('/?error=Data file is locked; try again')
    except Exception as e:
        LOG.exception('Failed to add project: %s', e)
        return redirect(f"/?error=Failed to add project: {str(e)}")

@app.route("/applications/<int:project_id>")
@login_required
def applications(project_id):
    apps = read_sheet("Applications")
    apps = apps[apps["project_id"] == project_id]
    return render_template("applications.html", apps=apps.to_dict("records"), project_id=project_id)


@app.route('/applications/<int:project_id>/add', methods=['POST'])
@login_required
def add_application(project_id):
    name = request.form.get('app_name', '').strip()
    description = request.form.get('description', '').strip()
    status = request.form.get('status', 'Open').strip() or 'Open'
    if not name:
        return redirect(f"/applications/{project_id}?error=Application name is required")
    try:
        apps = read_sheet('Applications')
    except Exception:
        apps = pd.DataFrame(columns=['app_id', 'project_id', 'app_name', 'description', 'status'])
    new_id = int(apps['app_id'].max()) + 1 if len(apps) else 1
    new_row = {'app_id': new_id, 'project_id': project_id, 'app_name': name, 'description': description, 'status': status}
    apps = pd.concat([apps, pd.DataFrame([new_row])])
    try:
        write_sheet('Applications', apps, user_email=session.get('user_email'))
        return redirect(f"/applications/{project_id}")
    except LockTimeout:
        return redirect(f"/applications/{project_id}?error=Data file is locked; try again")
    except Exception as e:
        LOG.exception('Failed to add application: %s', e)
        return redirect(f"/applications/{project_id}?error=Failed to add application: {str(e)}")


@app.route('/applications/<int:app_id>/status', methods=['POST'])
@login_required
def update_application_status(app_id):
    # Update the status of an application identified by app_id
    new_status = request.form.get('status', '').strip()
    project_id = request.form.get('project_id') or request.args.get('project_id')
    is_ajax = (request.headers.get('X-Requested-With') == 'XMLHttpRequest') or request.is_json
    if not new_status:
        if is_ajax:
            return jsonify({'status': 'error', 'message': 'Status is required'}), 400
        return redirect(f"/applications/{project_id or ''}?error=Status is required")
    # normalize status to expected values
    allowed = {'open': 'Open', 'closed': 'Closed', 'pending': 'Pending'}
    ns = allowed.get(new_status.lower(), None)
    if not ns:
        if is_ajax:
            return jsonify({'status': 'error', 'message': 'Invalid status'}), 400
        return redirect(f"/applications/{project_id or ''}?error=Invalid status")
    try:
        apps = read_sheet('Applications')
    except Exception as e:
        LOG.exception('Failed reading Applications sheet: %s', e)
        return redirect(f"/applications/{project_id or ''}?error=Failed to read data")
    matches = apps[apps['app_id'] == int(app_id)]
    if len(matches) == 0:
        return redirect(f"/applications/{project_id or ''}?error=Application not found")
    apps.loc[apps['app_id'] == int(app_id), 'status'] = ns
    try:
        write_sheet('Applications', apps, user_email=session.get('user_email'))
        if is_ajax:
            return jsonify({'status': 'ok', 'new_status': ns})
        return redirect(f"/applications/{project_id}")
    except LockTimeout:
        if is_ajax:
            return jsonify({'status': 'error', 'message': 'Data file is locked; try again'}), 423
        return redirect(f"/applications/{project_id}?error=Data file is locked; try again")
    except Exception as e:
        LOG.exception('Failed to update application status: %s', e)
        if is_ajax:
            return jsonify({'status': 'error', 'message': 'Failed to update status: ' + str(e)}), 500
        return redirect(f"/applications/{project_id}?error=Failed to update status: {str(e)}")

@app.route("/team/<int:app_id>")
@login_required
def team(app_id):
    people = read_sheet("People")
    team = read_sheet("ApplicationTeam")
    team_members = team[team["app_id"] == app_id]
    merged = team_members.merge(people, on="person_id")
    # compute available people not already on this team
    on_team_ids = set(team_members['person_id'].tolist())
    try:
        available = people[~people['person_id'].isin(on_team_ids)].to_dict('records')
    except Exception:
        available = []
    return render_template("team.html", members=merged.to_dict("records"), app_id=app_id, available=available)

@app.route("/people")
@login_required
def people():
    people = read_sheet("People").to_dict("records")
    return render_template("people.html", people=people)

@app.route("/add_person", methods=["GET","POST"])
@login_required
def add_person():
    if request.method == "POST":
        # Validate input
        name = request.form.get("name", "").strip()
        role = request.form.get("role", "").strip()
        email = request.form.get("email", "").strip()
        
        error = None
        if not name:
            error = "Name is required"
        elif not role:
            error = "Role is required"
        elif not email:
            error = "Email is required"
        
        if error:
            return render_template("add_person.html", error=error, name=name, role=role, email=email)
        
        people = read_sheet("People")
        new_id = int(people["person_id"].max()) + 1 if len(people) else 1
        new_row = {
            "person_id": new_id,
            "name": name,
            "role": role,
            "email": email
        }
        people = pd.concat([people, pd.DataFrame([new_row])])
        try:
            write_sheet("People", people, user_email=session.get('user_email'))
            return redirect("/people")
        except LockTimeout:
            # If client expects JSON/AJAX, return 423; otherwise redirect back with flag
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.is_json:
                return jsonify({'status': 'locked'}), 423
            return redirect('/people?locked=1')
        except Exception as e:
            error = f"Failed to add person: {str(e)}"
            LOG.error('Error adding person: %s', str(e))
            return render_template("add_person.html", error=error, name=name, role=role, email=email)
    return render_template("add_person.html")


@app.route('/edit_person/<int:person_id>', methods=['GET','POST'])
@login_required
def edit_person(person_id):
    # next parameter lets us return to the calling page (people list or a team view)
    next_url = request.args.get('next') or request.form.get('next') or '/people'
    people = read_sheet("People")
    matches = people[people['person_id'] == person_id]
    if len(matches) == 0:
        # person not found — redirect back
        return redirect(next_url)

    if request.method == 'POST':
        # update fields and write back
        idx = people[people['person_id'] == person_id].index
        people.loc[idx, 'name'] = request.form.get('name', people.loc[idx, 'name'].values[0])
        people.loc[idx, 'role'] = request.form.get('role', people.loc[idx, 'role'].values[0])
        people.loc[idx, 'email'] = request.form.get('email', people.loc[idx, 'email'].values[0])
        try:
            write_sheet('People', people, user_email=session.get('user_email'))
            return redirect(next_url)
        except LockTimeout:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.is_json:
                return jsonify({'status': 'locked'}), 423
            return redirect(f"{next_url}?locked=1")

    # GET — render edit form pre-filled
    person = matches.iloc[0].to_dict()
    return render_template('edit_person.html', person=person, next=next_url)


@app.route('/update_person/<int:person_id>', methods=['POST'])
def update_person(person_id):
    """AJAX endpoint to update a person's name (used for inline edits).
    Expects form-encoded 'name' or JSON {name: ...}.
    Returns JSON {status: 'ok', name: updated_name} on success.
    """
    people = read_sheet('People')
    matches = people[people['person_id'] == person_id]
    if len(matches) == 0:
        return jsonify({'status': 'not_found'}), 404

    # accept any of the editable fields via form or json
    data = {}
    if request.form:
        data.update(request.form.to_dict())
    json_data = request.get_json(silent=True)
    if isinstance(json_data, dict):
        data.update(json_data)

    allowed = ['name', 'role', 'email']
    to_update = {k: v for k, v in data.items() if k in allowed}
    if not to_update:
        return jsonify({'status': 'bad_request', 'reason': 'no editable fields provided'}), 400

    idx = people[people['person_id'] == person_id].index
    for field, val in to_update.items():
        people.loc[idx, field] = val
    try:
        write_sheet('People', people, user_email=session.get('user_email'))
    except LockTimeout:
        return jsonify({'status': 'locked', 'reason': 'file is busy'}), 423
    except Exception as e:
        return jsonify({'status': 'error', 'reason': str(e)}), 500
    return jsonify({'status': 'ok', 'updated': list(to_update.keys())})

@app.route("/assign/<int:app_id>", methods=["POST"])
@login_required
def assign(app_id):
    try:
        person_id_str = request.form.get("person_id", "").strip()
        if not person_id_str:
            LOG.warning('Assign request missing person_id for app_id: %s', app_id)
            return redirect(f"/team/{app_id}?error=Please select a person to add")
        
        try:
            person_id = int(person_id_str)
        except ValueError:
            LOG.warning('Invalid person_id format for app_id: %s, received: %s', app_id, person_id_str)
            return redirect(f"/team/{app_id}?error=Invalid person selection")
        
        # Verify person exists
        people = read_sheet("People")
        if person_id not in people['person_id'].values:
            LOG.warning('Person not found: %s', person_id)
            return redirect(f"/team/{app_id}?error=Selected person not found")
        
        team = read_sheet("ApplicationTeam")
        # Check if already on team
        if len(team[(team['app_id'] == app_id) & (team['person_id'] == person_id)]) > 0:
            LOG.info('Person %s already on team for app_id: %s', person_id, app_id)
            return redirect(f"/team/{app_id}?error=This person is already on the team")
        
        new_row = {"app_id": app_id, "person_id": person_id}
        team = pd.concat([team, pd.DataFrame([new_row])])
        try:
            write_sheet("ApplicationTeam", team, user_email=session.get('user_email'))
            return redirect(f"/team/{app_id}")
        except LockTimeout:
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.is_json:
                return jsonify({'status': 'locked'}), 423
            return redirect(f"/team/{app_id}?locked=1")
    except Exception as e:
        LOG.error('Error assigning person to team: %s', str(e))
        return redirect(f"/team/{app_id}?error=Failed to add person: {str(e)}")


@app.route('/team/remove', methods=['POST'])
def remove_from_team():
    # expects form or json with app_id and person_id
    data = {}
    if request.form:
        data.update(request.form.to_dict())
    json_data = request.get_json(silent=True)
    if isinstance(json_data, dict):
        data.update(json_data)
    try:
        app_id = int(data.get('app_id'))
        person_id = int(data.get('person_id'))
    except Exception:
        return jsonify({'status': 'bad_request'}), 400

    team = read_sheet('ApplicationTeam')
    before = len(team)
    team = team[~((team['app_id'] == app_id) & (team['person_id'] == person_id))]
    if len(team) == before:
        return jsonify({'status': 'not_found'}), 404
    try:
        write_sheet('ApplicationTeam', team, user_email=session.get('user_email'))
        return jsonify({'status': 'ok'})
    except LockTimeout:
        return jsonify({'status': 'locked'}), 423
    except Exception as e:
        return jsonify({'status': 'error', 'reason': str(e)}), 500


@app.route('/person/delete/<int:person_id>', methods=['POST'])
def delete_person(person_id):
    people = read_sheet('People')
    if person_id not in people['person_id'].values:
        return jsonify({'status': 'not_found'}), 404
    people = people[people['person_id'] != person_id]
    team = read_sheet('ApplicationTeam')
    team = team[team['person_id'] != person_id]
    try:
        write_sheet('People', people, user_email=session.get('user_email'))
        write_sheet('ApplicationTeam', team, user_email=session.get('user_email'))
        return jsonify({'status': 'ok'})
    except LockTimeout:
        return jsonify({'status': 'locked'}), 423
    except Exception as e:
        return jsonify({'status': 'error', 'reason': str(e)}), 500

if __name__ == "__main__":
    app.run(debug=True)
