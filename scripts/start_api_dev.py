import uvicorn
import os
import socket
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.session import engine
from database.models import Base

HOST = "127.0.0.1"
PORT = 8000


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def start_dev_server():
    # Refuse to start a second server on the same port. On Windows two
    # processes can bind the same port, and requests then land on whichever
    # stale process is still running (which may be old, unfixed code).
    if _port_in_use(HOST, PORT):
        print(
            f"ERROR: {HOST}:{PORT} is already in use.\n"
            "Another EAISG backend is still running. Stop it before starting "
            "a new one, for example:\n"
            f'  taskkill /F /T /PID <pid listening on {PORT}>\n'
            "Find the PID with: netstat -ano | findstr :8000"
        )
        sys.exit(1)

    print("Setting up local database for development...")
    # This will create eaisg.db locally if using sqlite
    Base.metadata.create_all(bind=engine)
    
    print("Starting FastAPI server...")
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    watch_dirs = [
        os.path.join(base_dir, "backend"),
        os.path.join(base_dir, "ai_engine"),
        os.path.join(base_dir, "database"),
        os.path.join(base_dir, "security"),
        os.path.join(base_dir, "policy_engine"),
        os.path.join(base_dir, "file_processor"),
        os.path.join(base_dir, "core"),
    ]
    uvicorn.run(
        "backend.main:app",
        host=HOST,
        port=PORT,
        reload=True,
        reload_dirs=watch_dirs,
        reload_excludes=["*.db", "*.sqlite*", "*.db-journal", "*.log", "frontend/*", "extension/*"]
    )

if __name__ == "__main__":
    start_dev_server()
