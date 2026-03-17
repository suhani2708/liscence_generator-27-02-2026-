# licence_generator.py
import sys
import logging
from pathlib import Path
import os
import json
import csv
import re
import subprocess
import threading
import hashlib
import hmac
import time
import random
from datetime import datetime
from flask import Flask, render_template, request, jsonify, redirect, url_for, session, send_from_directory, render_template_string
import webview

# ================================
# SAFE LOGGING SETUP (FILE ONLY)
# ================================
def get_persistent_config_dir():
    if getattr(sys, 'frozen', False):
        exe_dir = Path(sys.executable).parent.absolute()
    else:
        exe_dir = Path(__file__).parent.absolute()
    config_dir = exe_dir / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir

CONFIG_DIR = get_persistent_config_dir()
DEBUG_LOG = CONFIG_DIR / "debug.log"
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler(DEBUG_LOG, encoding='utf-8')
    ]
)
logging.info("🚀 Application starting...")

# ================================
# PyInstaller Resource Helper
# ================================
def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

# ================================
# Flask App Initialization
# ================================
templates_dir = resource_path('templates')
static_dir = resource_path('static')
logging.info(f"Templates folder: {templates_dir}")
logging.info(f"Static folder: {static_dir}")
if not os.path.exists(templates_dir):
    logging.error("❌ templates folder missing! Check PyInstaller --add-data")
if not os.path.exists(static_dir):
    logging.error("❌ static folder missing! Check PyInstaller --add-data")

app = Flask(
    __name__,
    template_folder=templates_dir,
    static_folder=static_dir
)
app.secret_key = 'nivid_secure_key_2025'

# ================================
# Constants
# ================================
LICENSES_FILE = CONFIG_DIR / "licenses.json"
LOCK_FILE = CONFIG_DIR / "licenses.json.lock"
ADMIN_USERNAME = "nivid_admin"
ADMIN_PASSWORD = "nivid2025"
LICENSE_FIELDNAMES = [
    "user_name", "user_email", "role", "college_name",
    "license_key", "generated_date", "expiry_date", "status"
]

# ================================
# 🔑 LICENSE SIGNING SECRET (MUST MATCH EDU TOOLBOX APP!)
# ================================
LICENSE_SIGNING_KEY = b"n1v1d_ultra_secure_key_2025_change_me_immediately_in_production!"

# ================================
# Utilities
# ================================
def acquire_lock(lock_file: Path, timeout=10):
    start = time.time()
    while time.time() - start < timeout:
        try:
            with lock_file.open('x'):
                return True
        except FileExistsError:
            time.sleep(0.1 + random.uniform(0, 0.1))
    return False

def release_lock(lock_file: Path):
    try:
        lock_file.unlink(missing_ok=True)
    except Exception:
        pass

def get_downloads_folder():
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders") as key:
                return Path(winreg.QueryValueEx(key, '{374DE290-123F-4565-9164-39C4925E467B}')[0])
        except Exception as e:
            logging.warning(f"Failed to get Downloads folder via registry: {e}")
            return Path.home() / "Downloads"
    elif sys.platform == "darwin":
        return Path.home() / "Downloads"
    else:
        return Path.home() / "Downloads"

def get_unique_filename(base_name: str, extension: str, folder: Path) -> str:
    if not extension.startswith('.'):
        extension = '.' + extension
    counter = 0
    while True:
        if counter == 0:
            filename = f"{base_name}{extension}"
        else:
            filename = f"{base_name}({counter}){extension}"
        if not (folder / filename).exists():
            return filename
        counter += 1

# def is_valid_gmail(email):
#     if not email:
#         return False
#     email = email.strip().lower()
#     if not email.endswith('@gmail.com'):
#         return False
#     local = email.split('@')[0]
#     return bool(re.match(r"^[a-zA-Z0-9._%+-]+$", local)) and 1 <= len(local) <= 64

def is_likely_valid_email(email: str) -> bool:
    """Basic but reasonable email validation - accepts most real-world emails"""
    if not email:
        return False
    email = email.strip().lower()
    # Rough regex: local-part@domain.tld (allows common patterns)
    pattern = r'^[a-z0-9][a-z0-9._%+-]{0,63}@[a-z0-9.-]{1,253}\.[a-z]{2,}$'
    if not re.match(pattern, email):
        return False
    local, domain = email.split('@', 1)
    if len(local) > 64 or len(domain) > 255 or len(email) > 254:
        return False
    return True

# ================================
# 🔐 Secure Key Generation Logic
# ================================
def generate_uppercase_signature(payload: str) -> str:
    """Generate 8-char uppercase signature from payload using HMAC-SHA256."""
    digest = hmac.new(
        LICENSE_SIGNING_KEY,
        payload.encode('utf-8'),
        hashlib.sha256
    ).digest()[:5]
    CHARS = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    num = int.from_bytes(digest, 'big')
    chars = []
    for _ in range(8):
        num, r = divmod(num, len(CHARS))
        chars.append(CHARS[r])
    return ''.join(reversed(chars))

def secure_login_key(name: str, email: str, role: str, college: str, expiry_date: str) -> str:
    email_clean = email.strip().lower()
    role_code = 'T' if 'teacher' in role.lower() else 'S'
    exp_short = datetime.fromisoformat(expiry_date).strftime('%y%m%d')

    # ✅ पूर्ण email HMAC ला
    payload_for_hmac = f"{email_clean}|{role_code}|{exp_short}"
    signature = generate_uppercase_signature(payload_for_hmac)

    # ✅ domain part ADD केला — हेच missing होतं!
    local = email_clean.split('@')[0]         # p25702019
    domain = email_clean.split('@')[1]        # student.nicmar.ac.in
    display_prefix = local[-4:].upper()               # 2019
    domain_part = domain[:3].upper()          # STU
    display_payload = f"{display_prefix}{domain_part}{role_code}{exp_short}"

    return f"{display_payload}-{signature}" 

# Backward compatibility
def generate_deterministic_license_key(name, email, role, college, expiry_date):
    return secure_login_key(name, email, role, college, expiry_date)

def generate_activation_code(name, email, role, college, expiry_date):
    return secure_login_key(name, email, role, college, expiry_date)

def load_licenses():
    if not acquire_lock(LOCK_FILE, timeout=5):
        logging.warning("Failed to acquire lock for loading licenses")
        return []
    try:
        if not LICENSES_FILE.exists():
            return []
        with open(LICENSES_FILE, 'r', encoding='utf-8') as f:
            content = f.read().strip()
            if not content:
                return []
            licenses = json.loads(content)
            for lic in licenses:
                for field in LICENSE_FIELDNAMES:
                    if field not in lic:
                        lic[field] = "" if field != "status" else "active"
            return licenses
    except Exception as e:
        logging.exception("Error loading licenses")
        return []
    finally:
        release_lock(LOCK_FILE)

def save_licenses(licenses):
    if not acquire_lock(LOCK_FILE, timeout=5):
        logging.error("Failed to acquire lock for saving licenses")
        return False
    try:
        LICENSES_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LICENSES_FILE, 'w', encoding='utf-8') as f:
            json.dump(licenses, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        logging.exception("Error saving licenses")
        return False
    finally:
        release_lock(LOCK_FILE)

def is_email_already_used(email):
    email_clean = email.strip().lower()
    for lic in load_licenses():
        if lic.get('user_email', '').strip().lower() == email_clean:
            return True
    return False

# ================================
# Flask Routes
# ================================
@app.route('/')
def login():
    return render_template('login.html')

@app.route('/login', methods=['POST'])
def do_login():
    data = request.get_json()
    if data.get('username') == ADMIN_USERNAME and data.get('password') == ADMIN_PASSWORD:
        session['authenticated'] = True
        return jsonify({"success": True, "redirect": "/dashboard"})
    return jsonify({"success": False, "message": "Invalid credentials!"})

@app.route('/dashboard')
def dashboard():
    if not session.get('authenticated'):
        return redirect('/')
    return render_template('dashboard.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect('/')

@app.route('/generate_license', methods=['POST'])
def generate_license():
    if not session.get('authenticated'):
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json()
    name = data.get('name', '').strip()
    role = data.get('role', 'student').strip().lower()
    email = data.get('email', '').strip()
    college = data.get('college', '').strip()
    expiry_date_str = data.get('expiry_date', '').strip()

    if not all([name, email, college]):
        return jsonify({"error": "All fields required!"}), 400
    if not is_likely_valid_email(email):
        return jsonify({"error": "Please enter a valid email address!"}), 400
    if is_email_already_used(email):
        return jsonify({"error": "Email already has a license!"}), 409

    if expiry_date_str:
        try:
            expiry_date = datetime.fromisoformat(expiry_date_str)
        except:
            return jsonify({"error": "Invalid expiry date format. Use YYYY-MM-DD"}), 400
    else:
        return jsonify({"error": "Expiry date is required!"}), 400

    generated_date = datetime.now()
    generated_iso = generated_date.isoformat()
    expiry_iso = expiry_date.isoformat()
    activation_code = secure_login_key(name, email, role, college, expiry_iso)
    license_data = {
        "user_name": name,
        "user_email": email.lower(),
        "role": role,
        "college_name": college,
        "license_key": activation_code,
        "generated_date": generated_iso,
        "expiry_date": expiry_iso,
        "status": "active"
    }

    licenses = load_licenses()
    licenses.append(license_data)
    save_licenses(licenses)
    return jsonify({
        "success": True,
        "message": "✅ License generated.",
        "license": {
            "name": name,
            "role": role.title(),
            "email": email,
            "key": activation_code,
            "generated_date": generated_date.strftime('%Y-%m-%d'),
            "expires": expiry_date.strftime('%Y-%m-%d')
        }
    })

@app.route('/generate_from_csv', methods=['POST'])
def generate_from_csv():
    if not session.get('authenticated'):
        return jsonify({"error": "Unauthorized"}), 401
    file = request.files.get('csv_file')
    if not file or not file.filename.endswith('.csv'):
        return jsonify({"error": "Please upload a valid CSV file!"}), 400
    try:
        content = file.stream.read().decode('utf-8')
        reader = csv.DictReader(content.splitlines())
        required = {'name', 'role', 'email', 'college_name', 'expiry_date'}
        if not required.issubset(set(reader.fieldnames or [])):
            return jsonify({"error": f"CSV must have columns: {', '.join(required)}"}), 400

        licenses = load_licenses()
        new_licenses = []
        skipped = 0
        invalid = 0
        for row in reader:
            name = row.get('name', '').strip()
            role = row.get('role', 'student').strip().lower()
            email = row.get('email', '').strip()
            college = row.get('college_name', '').strip()
            expiry_date_str = row.get('expiry_date', '').strip()

            if not (name and email and college and expiry_date_str):
                continue
            if not is_likely_valid_email(email):
                invalid += 1
                continue
            if is_email_already_used(email):
                skipped += 1
                continue

            try:
                expiry_date = datetime.fromisoformat(expiry_date_str)
            except:
                continue

            generated_date = datetime.now()
            generated_iso = generated_date.isoformat()
            expiry_iso = expiry_date.isoformat()
            activation_code = secure_login_key(name, email, role, college, expiry_iso)
            new_licenses.append({
                "user_name": name,
                "user_email": email.lower(),
                "role": role,
                "college_name": college,
                "license_key": activation_code,
                "generated_date": generated_iso,
                "expiry_date": expiry_iso,
                "status": "active"
            })

        if not new_licenses:
            return jsonify({"error": "No valid licenses to generate."}), 400

        licenses.extend(new_licenses)
        save_licenses(licenses)

        msg = f"✅ {len(new_licenses)} license(s) created!"
        if skipped: msg += f" | ⚠️ Skipped {skipped} duplicates"
        if invalid: msg += f" | ⚠️ Skipped {invalid} invalid emails or malformed emails"
        return jsonify({"success": True, "message": msg})

    except Exception as e:
        logging.exception("CSV processing error")
        return jsonify({"error": f"CSV processing failed: {str(e)}"}), 500

@app.route('/download/csv')
def download_csv():
    if not session.get('authenticated'):
        return redirect('/')
    licenses = load_licenses()
    if not licenses:
        return "No licenses to download", 404

    downloads_path = get_downloads_folder()
    downloads_path.mkdir(exist_ok=True)
    unique_name = get_unique_filename("nivid_licenses", "csv", downloads_path)
    file_path = downloads_path / unique_name

    with open(file_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=LICENSE_FIELDNAMES)
        writer.writeheader()
        for lic in licenses:
            writer.writerow({k: str(lic.get(k, "")) for k in LICENSE_FIELDNAMES})

    logging.info(f"Downloaded CSV: {file_path}")
    return send_from_directory(
        directory=str(downloads_path),
        path=unique_name,
        mimetype='text/csv',
        as_attachment=True,
        download_name=unique_name
    )

@app.route('/download/sample_csv')
def download_sample_csv():
    if not session.get('authenticated'):
        return redirect('/')
    
    downloads_path = get_downloads_folder()
    downloads_path.mkdir(exist_ok=True)
    unique_name = get_unique_filename("sample_licenses", "csv", downloads_path)
    file_path = downloads_path / unique_name

    sample_data = [
        {
            "name": "Ananya Gupta",
            "role": "student",
            "email": "ananya.gupta@gmail.com",
            "college_name": "City College Mumbai",
            "expiry_date": "2026-12-31"
        }
    ]

    with open(file_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['name', 'role', 'email', 'college_name', 'expiry_date'])
        writer.writeheader()
        writer.writerows(sample_data)

    return send_from_directory(
        directory=str(downloads_path),
        path=unique_name,
        mimetype='text/csv',
        as_attachment=True,
        download_name=unique_name
    )

@app.route('/delete_all_licenses', methods=['POST'])
def delete_all_licenses():
    if not session.get('authenticated'):
        return jsonify({"error": "Unauthorized"}), 401
    if LICENSES_FILE.exists():
        try:
            LICENSES_FILE.unlink()
            LOCK_FILE.unlink(missing_ok=True)
            logging.info("All licenses deleted")
        except Exception as e:
            logging.exception("Failed to delete licenses")
            return jsonify({"error": "Failed to delete licenses"}), 500
    return jsonify({"success": True, "message": "✅ All licenses deleted."})

@app.route('/view_licenses')
def view_licenses():
    if not session.get('authenticated'):
        return redirect('/')
    try:
        licenses = load_licenses()
        if not licenses:
            return render_template_string('''
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>All Licenses</title>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600&display=swap" rel="stylesheet" />
<style>
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: 'Poppins', sans-serif; background: #f9f9f9; color: #333; padding: 20px; line-height: 1.6; }
.container { max-width: 900px; margin: 0 auto; background: white; padding: 30px; padding-top: 60px; border-radius: 12px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.05); position: relative; }
.back-link { position: absolute; top: 20px; right: 20px; color: #ff7b00; text-decoration: none; font-weight: 600; font-size: 14px; display: flex; align-items: center; gap: 6px; padding: 6px 10px; border-radius: 6px; transition: background 0.2s; z-index: 10; }
.back-link:hover { background: #fff4e6; text-decoration: none; }
.actions { text-align: center; margin-bottom: 20px; }
.btn { padding: 8px 16px; margin: 0 8px; border: none; border-radius: 64px; font-weight: 600; cursor: pointer; font-size: 14px; text-decoration: none; display: inline-block; }
.btn-download { background: #28a745; color: white; }
.btn-delete { background: #dc3545; color: white; }
.btn:hover { opacity: 0.9; }
h2 { color: #ff7b00; margin-bottom: 25px; text-align: center; font-size: 24px; font-weight: 600; }
.license-card { background: #fafafa; border-left: 4px solid #ff7b00; padding: 18px; margin-bottom: 20px; border-radius: 0 8px 8px 0; box-shadow: 0 2px 6px rgba(0,0,0,0.03); }
.license-card h3 { margin-bottom: 12px; color: #ff7b00; font-size: 18px; display: flex; align-items: center; gap: 8px; }
.license-card h3::before { content: "🔑"; }
.license-field { display: flex; margin-bottom: 6px; font-size: 14px; }
.license-field strong { min-width: 90px; color: #555; }
.license-key { font-family: monospace; background: #e9ecef; padding: 4px 8px; border-radius: 4px; word-break: break-all; font-size: 14px; }
.no-licenses { text-align: center; padding: 30px; color: #777; font-style: italic; }
.no-licenses::before { content: "⚠️"; display: block; font-size: 24px; margin-bottom: 10px; }
@media (max-width: 600px) {
.container { padding-top: 50px; }
.license-field { flex-direction: column; }
.license-field strong { margin-bottom: 4px; }
.back-link { top: 15px; right: 15px; font-size: 13px; padding: 5px 8px; }
.btn { display: block; width: 80%; margin: 8px auto; }
}
</style>
<script>
function confirmDelete() {
    if (confirm("⚠️ Are you sure? This will DELETE ALL licenses permanently!")) {
        fetch('/delete_all_licenses', { method: 'POST' })
        .then(res => res.json())
        .then(data => {
            if (data.success) {
                alert(data.message);
                location.reload();
            } else {
                alert('Error: ' + data.error);
            }
        });
    }
}
</script>
</head>
<body>
<div class="container">
    <a href="/dashboard" class="back-link">← Back to Dashboard</a>
    <div class="actions">
        <a href="/download/csv" class="btn btn-download">📥 Download CSV</a>
        <button class="btn btn-delete" onclick="confirmDelete()">🗑️ Delete All</button>
    </div>
    <h2>All Licenses (0) — Newest First</h2>
    <div class="no-licenses">
        No licenses found! Generate a license first from the dashboard.
    </div>
</div>
</body>
</html>
''')
        else:
            license_cards = ""
            for lic in sorted(licenses, key=lambda x: x.get('generated_date', ''), reverse=True):
                license_cards += f'''
<div class="license-card">
    <h3>License</h3>
    <div class="license-field"><strong>Name:</strong> {lic.get('user_name', 'N/A')}</div>
    <div class="license-field"><strong>Email:</strong> {lic.get('user_email', 'N/A')}</div>
    <div class="license-field"><strong>Role:</strong> {lic.get('role', 'N/A').title()}</div>
    <div class="license-field"><strong>College:</strong> {lic.get('college_name', 'N/A')}</div>
    <div class="license-field"><strong>Key:</strong> <span class="license-key">{lic.get('license_key', 'N/A')}</span></div>
    <div class="license-field"><strong>Valid:</strong> {lic.get('generated_date', '')[:10]} to {lic.get('expiry_date', '')[:10]}</div>
</div>
'''
            return render_template_string(f'''
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>All Licenses</title>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600&display=swap" rel="stylesheet" />
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: 'Poppins', sans-serif; background: #f9f9f9; color: #333; padding: 20px; line-height: 1.6; }}
.container {{ max-width: 900px; margin: 0 auto; background: white; padding: 30px; padding-top: 60px; border-radius: 12px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.05); position: relative; }}
.back-link {{ position: absolute; top: 20px; right: 20px; color: #ff7b00; text-decoration: none; font-weight: 600; font-size: 14px; display: flex; align-items: center; gap: 6px; padding: 6px 10px; border-radius: 6px; transition: background 0.2s; z-index: 10; }}
.back-link:hover {{ background: #fff4e6; text-decoration: none; }}
.actions {{ text-align: center; margin-bottom: 20px; }}
.btn {{ padding: 8px 16px; margin: 0 8px; border: none; border-radius: 64px; font-weight: 600; cursor: pointer; font-size: 14px; text-decoration: none; display: inline-block; }}
.btn-download {{ background: #28a745; color: white; }}
.btn-delete {{ background: #dc3545; color: white; }}
.btn:hover {{ opacity: 0.9; }}
h2 {{ color: #ff7b00; margin-bottom: 25px; text-align: center; font-size: 24px; font-weight: 600; }}
.license-card {{ background: #fafafa; border-left: 4px solid #ff7b00; padding: 18px; margin-bottom: 20px; border-radius: 0 8px 8px 0; box-shadow: 0 2px 6px rgba(0,0,0,0.03); }}
.license-card h3 {{ margin-bottom: 12px; color: #ff7b00; font-size: 18px; display: flex; align-items: center; gap: 8px; }}
.license-card h3::before {{ content: "🔑"; }}
.license-field {{ display: flex; margin-bottom: 6px; font-size: 14px; }}
.license-field strong {{ min-width: 90px; color: #555; }}
.license-key {{ font-family: monospace; background: #e9ecef; padding: 4px 8px; border-radius: 4px; word-break: break-all; font-size: 14px; }}
@media (max-width: 600px) {{
.container {{ padding-top: 50px; }}
.license-field {{ flex-direction: column; }}
.license-field strong {{ margin-bottom: 4px; }}
.back-link {{ top: 15px; right: 15px; font-size: 13px; padding: 5px 8px; }}
.btn {{ display: block; width: 80%; margin: 8px auto; }}
}}
</style>
<script>
function confirmDelete() {{
    if (confirm("⚠️ Are you sure? This will DELETE ALL licenses permanently!")) {{
        fetch('/delete_all_licenses', {{ method: 'POST' }})
        .then(res => res.json())
        .then(data => {{
            if (data.success) {{
                alert(data.message);
                location.reload();
            }} else {{
                alert('Error: ' + data.error);
            }}
        }});
    }}
}}
</script>
</head>
<body>
<div class="container">
    <a href="/dashboard" class="back-link">← Back to Dashboard</a>
    <div class="actions">
        <a href="/download/csv" class="btn btn-download">📥 Download CSV</a>
        <button class="btn btn-delete" onclick="confirmDelete()">🗑️ Delete All</button>
    </div>
    <h2>All Licenses ({len(licenses)}) — Newest First</h2>
{license_cards}
</div>
</body>
</html>
''')
    except Exception as e:
        logging.exception("Error rendering licenses page")
        return "<h2>Error loading licenses</h2><a href='/dashboard'>Back to Dashboard</a>"

@app.route('/open_licenses_folder', methods=['POST'])
def open_licenses_folder():
    if not session.get('authenticated'):
        return jsonify({"error": "Unauthorized"}), 401
    try:
        if os.name == 'nt':
            os.startfile(str(CONFIG_DIR))
        elif sys.platform == "darwin":
            subprocess.run(['open', str(CONFIG_DIR)])
        else:
            subprocess.run(['xdg-open', str(CONFIG_DIR)])
        return jsonify({"success": True})
    except Exception as e:
        logging.exception("Failed to open licenses folder")
        return jsonify({"error": "Failed to open folder"}), 500

# ================================
# Flask Server & Webview
# ================================
def start_flask():
    app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False)

if __name__ == '__main__':
    try:
        logging.info("🚀 Starting application...")
        flask_thread = threading.Thread(target=start_flask, daemon=True)
        flask_thread.start()
        server_ready = False
        for i in range(40):
            try:
                import urllib.request
                with urllib.request.urlopen("http://127.0.0.1:5000/", timeout=2) as response:
                    if response.getcode() == 200:
                        server_ready = True
                        break
            except Exception:
                time.sleep(0.5)
        if not server_ready:
            raise RuntimeError("Flask server failed to start in time!")
        logging.info("✅ Flask ready. Launching GUI...")
        window = webview.create_window(
            'Nivid License Generator',
            'http://127.0.0.1:5000',
            width=1000,
            height=700,
            min_size=(900, 600),
            confirm_close=False
        )
        try:
            import ctypes
            if os.name == 'nt':
                icon_path = resource_path("static/NividLogo.ico")
                if os.path.exists(icon_path):
                    time.sleep(0.3)
                    hwnd = getattr(webview.windows[0], 'hwnd', None)
                    if hwnd:
                        WM_SETICON = 0x0080
                        ICON_SMALL = 0
                        ICON_BIG = 1
                        icon_handle = ctypes.windll.user32.LoadImageW(0, icon_path, 1, 0, 0, 0x00000010)
                        if icon_handle:
                            ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, icon_handle)
                            ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, icon_handle)
                        logging.info("✅ Window icon set")
        except Exception as e:
            logging.warning(f"Failed to set icon: {e}")
        for gui in ['edgechromium', 'mshtml']:
            try:
                logging.info(f"Trying GUI backend: {gui}")
                webview.start(gui=gui)
                sys.exit(0)
            except Exception as e:
                logging.warning(f"GUI '{gui}' failed: {e}")
        raise RuntimeError("All GUI backends failed. WebView2 may not be installed.")
    except Exception as e:
        logging.exception("Application startup failed")
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Nivid License Generator failed to start.\nError: {str(e)}\nCheck 'config/debug.log' for details.",
                "Startup Error",
                0x10
            )
        except:
            pass
        sys.exit(1)