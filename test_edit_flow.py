import urllib.request, urllib.parse, re, time, sys

BASE = 'http://127.0.0.1:5000'

def poll(url, timeout=15):
    for _ in range(timeout):
        try:
            r = urllib.request.urlopen(url, timeout=2)
            return r
        except Exception:
            time.sleep(1)
    print('ERROR: server did not respond at', url, file=sys.stderr)
    sys.exit(2)

# Wait for /people
r = poll(BASE + '/people', timeout=20)
html = r.read().decode()
# find an edit link with person id
m = re.search(r'/edit_person/(\d+)', html)
if not m:
    print('ERROR: no edit_person link found on /people', file=sys.stderr)
    sys.exit(3)
person_id = m.group(1)
print('Found person id to edit:', person_id)

# GET edit form to capture existing values
r = urllib.request.urlopen(f"{BASE}/edit_person/{person_id}")
form_html = r.read().decode()

def find_field(name, html):
    m = re.search(r'name="' + re.escape(name) + r'"[^>]*value="([^"]*)"', html)
    return m.group(1) if m else ''

old_name = find_field('name', form_html)
old_role = find_field('role', form_html)
old_email = find_field('email', form_html)
print('Current values:', old_name, old_role, old_email)

# Prepare new name
new_name = old_name + ' [edited]'
post_data = {
    'name': new_name,
    'role': old_role,
    'email': old_email,
    'next': '/people'
}
encoded = urllib.parse.urlencode(post_data).encode()
req = urllib.request.Request(f"{BASE}/edit_person/{person_id}", data=encoded, method='POST')
resp = urllib.request.urlopen(req)
print('POST response status:', getattr(resp, 'status', 'unknown'))

# Confirm change
r2 = urllib.request.urlopen(BASE + '/people')
if new_name in r2.read().decode():
    print('SUCCESS: edit persisted for person', person_id)
    sys.exit(0)
else:
    print('ERROR: edited name not found on /people', file=sys.stderr)
    sys.exit(4)
