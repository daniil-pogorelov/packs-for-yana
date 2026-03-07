import sqlite3
import datetime
import os
import urllib.parse

# If running on Koyeb, Heroku, or other platforms, they provide a DATABASE_URL
DB_URL = os.environ.get("DATABASE_URL")
DB_PATH = os.environ.get("DB_PATH", "bot_data.db")

def is_postgres():
    return DB_URL is not None and DB_URL.startswith("postgres")

def get_connection():
    if is_postgres():
        import psycopg2
        return psycopg2.connect(DB_URL)
    else:
        # Detect if we are in a thread, check_same_thread=False is needed for Flask + sqlite
        return sqlite3.connect(DB_PATH, check_same_thread=False)

def init_db():
    conn = get_connection()
    c = conn.cursor()
    
    if is_postgres():
        # Users table (PostgreSQL)
        c.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_seen TIMESTAMP,
                usage_count INTEGER DEFAULT 0
            )
        ''')
        # Logs table (PostgreSQL)
        c.execute('''
            CREATE TABLE IF NOT EXISTS logs (
                id SERIAL PRIMARY KEY,
                user_id BIGINT,
                timestamp TIMESTAMP,
                grid_cols INTEGER,
                grid_rows INTEGER,
                total_tiles INTEGER,
                media_type TEXT,
                processing_time REAL,
                FOREIGN KEY (user_id) REFERENCES users (user_id)
            )
        ''')
    else:
        # Users table (SQLite)
        c.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                last_seen TIMESTAMP,
                usage_count INTEGER DEFAULT 0
            )
        ''')
        # Logs table (SQLite)
        c.execute('''
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                timestamp TIMESTAMP,
                grid_cols INTEGER,
                grid_rows INTEGER,
                total_tiles INTEGER,
                media_type TEXT,
                processing_time REAL,
                FOREIGN KEY (user_id) REFERENCES users (user_id)
            )
        ''')

    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_seen TIMESTAMP,
            usage_count INTEGER DEFAULT 0
        )
    ''')
    # Logs table
    c.execute('''
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            timestamp TIMESTAMP,
            grid_cols INTEGER,
            grid_rows INTEGER,
            total_tiles INTEGER,
            media_type TEXT,
            processing_time REAL,
            FOREIGN KEY (user_id) REFERENCES users (user_id)
        )
    ''')
    conn.commit()
    conn.close()

def log_user_activity(user_id, username, first_name):
    conn = get_connection()
    c = conn.cursor()
    now = datetime.datetime.utcnow().isoformat()
    
    if is_postgres():
        placeholder = "%s"
    else:
        placeholder = "?"
        
    c.execute(f"SELECT usage_count FROM users WHERE user_id = {placeholder}", (user_id,))
    row = c.fetchone()
    if row:
        c.execute(f'''
            UPDATE users 
            SET username = {placeholder}, first_name = {placeholder}, last_seen = {placeholder} 
            WHERE user_id = {placeholder}
        ''', (username, first_name, now, user_id))
    else:
        c.execute(f'''
            INSERT INTO users (user_id, username, first_name, last_seen, usage_count)
            VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, 0)
        ''', (user_id, username, first_name, now))
    
    conn.commit()
    conn.close()

def log_processing(user_id, grid_cols, grid_rows, media_type, processing_time):
    conn = get_connection()
    c = conn.cursor()
    now = datetime.datetime.utcnow().isoformat()
    total_tiles = grid_cols * grid_rows
    
    if is_postgres():
        placeholder = "%s"
    else:
        placeholder = "?"
        
    # Increment user usage count
    c.execute(f'''
        UPDATE users
        SET usage_count = usage_count + 1, last_seen = {placeholder}
        WHERE user_id = {placeholder}
    ''', (now, user_id))
    
    # Insert log
    c.execute(f'''
        INSERT INTO logs (user_id, timestamp, grid_cols, grid_rows, total_tiles, media_type, processing_time)
        VALUES ({placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder}, {placeholder})
    ''', (user_id, now, grid_cols, grid_rows, total_tiles, media_type, processing_time))
    
    conn.commit()
    conn.close()

# Analytics queries for the dashboard
def get_stats():
    conn = get_connection()
    c = conn.cursor()
    
    # Total images processed
    c.execute("SELECT COUNT(*) FROM logs")
    total_images = c.fetchone()[0]
    
    # Total unique users
    c.execute("SELECT COUNT(*) FROM users")
    total_users = c.fetchone()[0]
    
    # Most popular grids
    c.execute('''
        SELECT grid_cols, grid_rows, COUNT(*) as count 
        FROM logs 
        WHERE grid_cols IS NOT NULL AND grid_rows IS NOT NULL
        GROUP BY grid_cols, grid_rows 
        ORDER BY count DESC 
        LIMIT 5
    ''')
    popular_grids = [{"cols": row[0], "rows": row[1], "count": row[2]} for row in c.fetchall()]
    
    # Recent users
    seven_days_ago = (datetime.datetime.utcnow() - datetime.timedelta(days=7)).isoformat()
    placeholder = "%s" if is_postgres() else "?"
    c.execute(f"SELECT COUNT(*) FROM users WHERE last_seen >= {placeholder}", (seven_days_ago,))
    active_users_7d = c.fetchone()[0]

    # Users who use it constantly (say, > 3 usages)
    c.execute("SELECT COUNT(*) FROM users WHERE usage_count > 3")
    constant_users = c.fetchone()[0]

    conn.close()
    
    return {
        "total_images": total_images,
        "total_users": total_users,
        "popular_grids": popular_grids,
        "active_users_7d": active_users_7d,
        "constant_users": constant_users
    }

def get_recent_logs(limit=20):
    conn = get_connection()
    c = conn.cursor()
    
    if is_postgres():
        placeholder = "%s"
    else:
        placeholder = "?"
        
    c.execute(f'''
        SELECT l.id, l.timestamp, l.grid_cols, l.grid_rows, l.media_type, l.processing_time, u.username, u.first_name
        FROM logs l
        JOIN users u ON l.user_id = u.user_id
        ORDER BY l.timestamp DESC
        LIMIT {placeholder}
    ''', (limit,))
    
    logs = []
    for row in c.fetchall():
        logs.append({
            "id": row[0],
            "timestamp": row[1],
            "grid": f"{row[2]}x{row[3]}",
            "media_type": row[4],
            "processing_time": round(row[5] or 0.0, 2),
            "username": row[6] or "N/A",
            "first_name": row[7] or "N/A"
        })
        
    conn.close()
    return logs

def get_timeline_data():
    conn = get_connection()
    c = conn.cursor()
    
    # Get last 30 days of data grouped by day
    thirty_days_ago = (datetime.datetime.utcnow() - datetime.timedelta(days=30)).isoformat()
    
    if is_postgres():
        placeholder = "%s"
        # PostgreSQL syntax for substring
        c.execute(f'''
            SELECT SUBSTRING(CAST(timestamp AS VARCHAR), 1, 10) as day, COUNT(*) as count
            FROM logs
            WHERE timestamp >= {placeholder}
            GROUP BY day
            ORDER BY day ASC
        ''', (thirty_days_ago,))
    else:
        placeholder = "?"
        # Simple substring grouping for SQLite ISO dates: substr(timestamp, 1, 10) = YYYY-MM-DD
        c.execute(f'''
            SELECT substr(timestamp, 1, 10) as day, COUNT(*) as count
            FROM logs
            WHERE timestamp >= {placeholder}
            GROUP BY day
            ORDER BY day ASC
        ''', (thirty_days_ago,))
    
    data = [{"date": row[0], "count": row[1]} for row in c.fetchall()]
    conn.close()
    return data

# Initialize the db tables when this module is imported
init_db()
