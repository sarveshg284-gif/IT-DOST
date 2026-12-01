
import sqlite3
import os

# Database Path

# Database Path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATA_DIR = os.environ.get(
    "IT_DOST_DATA_DIR",
    os.path.join(BASE_DIR, "database")
)

os.makedirs(DATA_DIR, exist_ok=True)

DATABASE = os.path.join(DATA_DIR, "it_dost.db")



# Database Connection
def get_connection():

    os.makedirs("database", exist_ok=True)

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# Add New Columns Without Deleting Existing Data
def add_column_if_not_exists(cursor, table_name, column_name, column_definition):

    cursor.execute(f"PRAGMA table_info({table_name})")

    existing_columns = [
        column["name"] for column in cursor.fetchall()
    ]

    if column_name not in existing_columns:
        cursor.execute(
            f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}"
        )


# Initialize Database
def init_db():

    os.makedirs("database", exist_ok=True)

    conn = get_connection()
    cursor = conn.cursor()

    # 1. Users Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            phone TEXT NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 2. Technicians Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS technicians (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE,
            category TEXT,
            skills TEXT,
            experience INTEGER DEFAULT 0,
            area TEXT,
            charges REAL DEFAULT 0,
            availability TEXT DEFAULT 'Available',
            verified INTEGER DEFAULT 0,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    # Verification System Columns
    add_column_if_not_exists(
        cursor, "technicians",
        "verification_document", "TEXT"
    )

    add_column_if_not_exists(
        cursor, "technicians",
        "verification_status", "TEXT DEFAULT 'Not Submitted'"
    )

    add_column_if_not_exists(
        cursor, "technicians",
        "verification_note", "TEXT"
    )

    add_column_if_not_exists(
        cursor, "technicians",
        "verification_submitted_at", "TIMESTAMP"
    )

    add_column_if_not_exists(
        cursor, "technicians",
        "verification_reviewed_at", "TIMESTAMP"
    )

    # 3. Problems Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS problems (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT,
            area TEXT,
            status TEXT DEFAULT 'Pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    # 4. Bookings Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            technician_id INTEGER NOT NULL,
            problem_description TEXT NOT NULL,
            service_address TEXT NOT NULL,
            preferred_date TEXT NOT NULL,
            preferred_time TEXT NOT NULL,
            status TEXT DEFAULT 'Pending',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(customer_id) REFERENCES users(id),
            FOREIGN KEY(technician_id) REFERENCES technicians(id)
        )
    """)

    # 5. Reviews and Ratings Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            booking_id INTEGER UNIQUE NOT NULL,
            customer_id INTEGER NOT NULL,
            technician_id INTEGER NOT NULL,
            rating INTEGER NOT NULL CHECK(rating >= 1 AND rating <= 5),
            review TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY(booking_id) REFERENCES bookings(id),
            FOREIGN KEY(customer_id) REFERENCES users(id),
            FOREIGN KEY(technician_id) REFERENCES technicians(id)
        )
    """)

    # 6. Notifications Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            notification_type TEXT DEFAULT 'General',
            is_read INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)

    # 7. Chat Conversations Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS chat_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL,
            technician_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            UNIQUE(customer_id, technician_id),

            FOREIGN KEY(customer_id) REFERENCES users(id),
            FOREIGN KEY(technician_id) REFERENCES technicians(id)
        )
    """)

    # 8. Chat Messages Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            sender_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            is_read INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY(conversation_id)
                REFERENCES chat_conversations(id)
                ON DELETE CASCADE,

            FOREIGN KEY(sender_id)
                REFERENCES users(id)
        )
    """)

    # Chat Indexes
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_chat_messages_conversation
        ON chat_messages(conversation_id, created_at)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_chat_messages_unread
        ON chat_messages(conversation_id, is_read)
    """)

    conn.commit()
    conn.close()

    print("IT Dost Database Initialized Successfully!")
    print("Technician Verification System Database Ready!")
    print("Chat System Database Ready!")


# Run Database
if __name__ == "__main__":
    init_db()
