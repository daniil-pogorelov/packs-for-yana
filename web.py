import os
from functools import wraps
from flask import Flask, request, Response, render_template, jsonify
import db

app = Flask(__name__)

# Basic Auth configuration
ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "admin")

def check_auth(username, password):
    """Check if a username/password combination is valid."""
    return username == ADMIN_USER and password == ADMIN_PASS

def authenticate():
    """Sends a 401 response that enables basic auth"""
    return Response(
        'Could not verify your access level for that URL.\n'
        'You have to login with proper credentials', 401,
        {'WWW-Authenticate': 'Basic realm="Login Required"'})

def requires_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or not check_auth(auth.username, auth.password):
            return authenticate()
        return f(*args, **kwargs)
    return decorated

@app.route("/health")
def health_check():
    """Unauthenticated endpoint for uptime services (like cron-job.org) to ping."""
    return "OK", 200

@app.route("/")
@requires_auth
def index():
    return render_template("dashboard.html")

@app.route("/api/stats")
@requires_auth
def api_stats():
    stats = db.get_stats()
    return jsonify(stats)

@app.route("/api/logs")
@requires_auth
def api_logs():
    limit = request.args.get("limit", 20, type=int)
    logs = db.get_recent_logs(limit)
    return jsonify(logs)

@app.route("/api/timeline")
@requires_auth
def api_timeline():
    data = db.get_timeline_data()
    return jsonify(data)

if __name__ == "__main__":
    app.run(port=8000, debug=True)
