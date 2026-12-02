import ipaddress
from email.parser import BytesParser
from email.policy import default
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import urlsplit
import uuid


ROOT = Path(__file__).resolve().parent
PROJECTS_FILE = ROOT / "data" / "projects.json"
ADMIN_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", str(ROOT / "data")))
ADMIN_FILE = ADMIN_DATA_DIR / "FrancoStudentPortfolio" / "admin.json"
PROJECT_UPLOADS_DIR = ROOT / "uploads"
MAX_REQUEST_BYTES = 27 * 1024 * 1024
MAX_PROJECT_FILE_BYTES = 25 * 1024 * 1024
ADMIN_SESSION_SECONDS = 8 * 60 * 60
PROJECT_FILE_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
PROJECTS_LOCK = threading.Lock()
ADMIN_LOCK = threading.Lock()
ADMIN_SESSIONS = {}


class PortfolioHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        request_path = urlsplit(self.path).path
        requested_file = Path(self.translate_path(self.path)).resolve()
        try:
            requested_file.relative_to((ROOT / "data").resolve())
            is_data_file = True
        except ValueError:
            is_data_file = False
        if is_data_file:
            self.send_error(404)
        elif request_path == "/api/projects":
            self._get_projects()
        elif request_path == "/api/admin/status":
            self._get_admin_status()
        elif request_path.startswith("/uploads/"):
            self._get_project_file(request_path)
        elif request_path == "/":
            self.path = "/index.html"
            super().do_GET()
        else:
            super().do_GET()

    def do_POST(self):
        request_path = urlsplit(self.path).path
        if request_path in {"/api/admin/login", "/api/admin/logout"}:
            if not self._is_local_upload_request():
                self._send_json(403, {"error": "Admin access is only available from this computer."})
                return
            if request_path == "/api/admin/login":
                self._login_admin()
            else:
                self._logout_admin()
            return
        if request_path != "/api/projects":
            self.send_error(404)
            return
        if not self._is_local_upload_request():
            self._send_json(403, {"error": "Project uploads are only available from this computer."})
            return
        if not self._is_admin_authenticated():
            self._send_json(401, {"error": "Sign in as the admin before uploading projects."})
            return

        content_length = self.headers.get("Content-Length")
        try:
            request_size = int(content_length) if content_length is not None else 0
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length header."})
            return
        if request_size <= 0:
            self._send_json(400, {"error": "Upload request is empty."})
            return
        if request_size > MAX_REQUEST_BYTES:
            self._send_json(413, {"error": "Project files must be 25 MB or smaller."})
            return

        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().startswith("multipart/form-data;"):
            self._send_json(400, {"error": "Expected a multipart form upload."})
            return

        body = self.rfile.read(request_size)
        if len(body) != request_size:
            self._send_json(400, {"error": "Upload ended before all data was received."})
            return

        try:
            fields, file_data, _ = self._parse_project_upload(content_type, body)
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return

        title = fields.get("title", "").strip()
        description = fields.get("description", "").strip()
        file_name = fields.get("fileName", "")
        if not title or not description:
            self._send_json(400, {"error": "Project title and description are required."})
            return
        if len(title) > 100 or len(description) > 600:
            self._send_json(400, {"error": "Project text exceeds the allowed length."})
            return

        project_id = uuid.uuid4().hex
        extension = Path(file_name).suffix.lower()
        project_file_path = PROJECT_UPLOADS_DIR / f"{project_id}{extension}"
        temp_path = PROJECTS_FILE.with_name(f".projects-{project_id}.tmp")
        project = {
            "id": project_id,
            "title": title,
            "description": description,
            "file": f"/uploads/{project_id}{extension}",
            "fileName": file_name,
            "fileType": extension[1:].upper(),
        }

        try:
            PROJECTS_FILE.parent.mkdir(parents=True, exist_ok=True)
            PROJECT_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
            with PROJECTS_LOCK:
                projects = self._read_projects()
                project_file_path.write_bytes(file_data)
                projects.insert(0, project)
                temp_path.write_text(json.dumps(projects, ensure_ascii=False, indent=2), encoding="utf-8")
                temp_path.replace(PROJECTS_FILE)
        except (OSError, ValueError) as error:
            for path in (project_file_path, temp_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError as cleanup_error:
                    self.log_error("Could not clean up failed project upload: %s", cleanup_error)
            self.log_error("Could not save uploaded project: %s", error)
            self._send_json(500, {"error": "The project could not be saved. Check the server logs and try again."})
            return

        self._send_json(201, project)

    def _get_admin_status(self):
        self._send_json(200, {"authenticated": self._is_admin_authenticated()})

    def _login_admin(self):
        payload = self._read_json_request()
        if payload is None:
            return
        username = payload.get("username")
        password = payload.get("password")
        if (
            not isinstance(username, str)
            or len(username) > 64
            or not isinstance(password, str)
            or len(password) > 128
        ):
            self._send_json(400, {"error": "Enter a valid username and password."})
            return

        try:
            with ADMIN_LOCK:
                with ADMIN_FILE.open("r", encoding="utf-8") as account_file:
                    account = json.load(account_file)
        except FileNotFoundError:
            self._send_json(409, {"error": "The local account is not configured. Check the server's local account file."})
            return
        except (OSError, ValueError) as error:
            self.log_error("Could not read admin account: %s", error)
            self._send_json(500, {"error": "The admin account could not be read. Check the server logs."})
            return

        try:
            salt = bytes.fromhex(account["salt"])
            expected_hash = bytes.fromhex(account["passwordHash"])
            iterations = account["iterations"]
            account_username = account["username"]
            if (
                not isinstance(iterations, int)
                or iterations < 1
                or not isinstance(account_username, str)
                or len(salt) != 16
                or len(expected_hash) != 32
            ):
                raise ValueError("Invalid admin account data.")
        except (KeyError, TypeError, ValueError) as error:
            self.log_error("Admin account data is invalid: %s", error)
            self._send_json(500, {"error": "The admin account data is invalid. Check the server logs."})
            return

        submitted_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        if not secrets.compare_digest(username, account_username) or not secrets.compare_digest(
            submitted_hash, expected_hash
        ):
            self._send_json(401, {"error": "Username or password is incorrect."})
            return
        self._create_admin_session()

    def _logout_admin(self):
        session_id = self._admin_session_id()
        if session_id:
            with ADMIN_LOCK:
                ADMIN_SESSIONS.pop(session_id, None)
        self._send_json(
            200,
            {"authenticated": False},
            headers={"Set-Cookie": "portfolio_admin=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"},
        )

    def _create_admin_session(self):
        session_id = secrets.token_urlsafe(32)
        with ADMIN_LOCK:
            ADMIN_SESSIONS[session_id] = time.time() + ADMIN_SESSION_SECONDS
        self._send_json(
            200,
            {"authenticated": True},
            headers={
                "Set-Cookie": (
                    f"portfolio_admin={session_id}; Path=/; HttpOnly; SameSite=Strict; "
                    f"Max-Age={ADMIN_SESSION_SECONDS}"
                )
            },
        )

    def _admin_session_id(self):
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            return cookies["portfolio_admin"].value if "portfolio_admin" in cookies else None
        except (KeyError, ValueError):
            return None

    def _is_admin_authenticated(self):
        session_id = self._admin_session_id()
        if not session_id:
            return False
        with ADMIN_LOCK:
            expires_at = ADMIN_SESSIONS.get(session_id)
            if expires_at is None:
                return False
            if expires_at <= time.time():
                del ADMIN_SESSIONS[session_id]
                return False
            return True

    def _read_json_request(self):
        content_length = self.headers.get("Content-Length")
        try:
            request_size = int(content_length) if content_length is not None else 0
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length header."})
            return None
        if request_size <= 0 or request_size > 4096:
            self._send_json(400, {"error": "Admin request must contain a small JSON body."})
            return None
        if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
            self._send_json(400, {"error": "Expected a JSON request."})
            return None
        try:
            payload = json.loads(self.rfile.read(request_size))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_json(400, {"error": "Request body must be valid JSON."})
            return None
        if not isinstance(payload, dict):
            self._send_json(400, {"error": "Request body must be a JSON object."})
            return None
        return payload

    def _get_projects(self):
        try:
            with PROJECTS_LOCK:
                projects = self._read_projects()
        except (OSError, ValueError) as error:
            self.log_error("Could not read saved projects: %s", error)
            self._send_json(500, {"error": "Saved projects could not be loaded. Check the server logs."})
            return
        self._send_json(200, projects)

    def _get_project_file(self, request_path):
        match = re.fullmatch(r"/uploads/([a-f0-9]{32})\.(pdf|zip|jpe?g|png|gif|webp)", request_path)
        if not match:
            self.send_error(404)
            return

        extension = f".{match.group(2)}"
        content_type = PROJECT_FILE_CONTENT_TYPES[extension]
        project_file = PROJECT_UPLOADS_DIR / f"{match.group(1)}{extension}"
        try:
            file_size = project_file.stat().st_size
            file_handle = project_file.open("rb")
        except FileNotFoundError:
            self.send_error(404)
            return
        except OSError as error:
            self.log_error("Could not read uploaded project file: %s", error)
            self.send_error(500)
            return

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(file_size))
        disposition = "inline" if content_type.startswith("image/") else "attachment"
        self.send_header("Content-Disposition", f'{disposition}; filename="{project_file.name}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        with file_handle:
            while chunk := file_handle.read(64 * 1024):
                self.wfile.write(chunk)

    def _is_local_upload_request(self):
        try:
            client_ip = ipaddress.ip_address(self.client_address[0])
            host = urlsplit(f"//{self.headers.get('Host', '')}")
            origin = urlsplit(self.headers.get("Origin", ""))
            host_port = host.port
            origin_port = origin.port
        except ValueError:
            return False

        allowed_hosts = {"127.0.0.1", "::1", "localhost"}
        return (
            client_ip.is_loopback
            and host.hostname in allowed_hosts
            and host.username is None
            and host.password is None
            and origin.scheme == "http"
            and origin.hostname == host.hostname
            and origin_port == host_port
            and origin.username is None
            and origin.password is None
            and not origin.path
            and not origin.query
            and not origin.fragment
        )

    @staticmethod
    def _read_projects():
        if not PROJECTS_FILE.exists():
            return []
        with PROJECTS_FILE.open("r", encoding="utf-8") as projects_file:
            projects = json.load(projects_file)
        if not isinstance(projects, list):
            raise ValueError("Saved project data must be a JSON list.")
        return projects

    @staticmethod
    def _parse_project_upload(content_type, body):
        try:
            encoded_content_type = content_type.encode("ascii")
        except UnicodeEncodeError as error:
            raise ValueError("Invalid upload content type.") from error
        message = BytesParser(policy=default).parsebytes(
            b"Content-Type: " + encoded_content_type + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
        )
        if not message.is_multipart():
            raise ValueError("Could not read the upload form.")

        fields = {}
        file_data = None
        file_type = None
        for part in message.iter_parts():
            if part.get_content_disposition() != "form-data":
                continue
            name = part.get_param("name", header="content-disposition")
            if name == "file":
                file_data = part.get_payload(decode=True)
                original_name = part.get_filename()
                if not original_name:
                    raise ValueError("Choose a PDF, ZIP, or image project file.")
                original_name = original_name.replace("\\", "/").rsplit("/", 1)[-1]
                file_name = re.sub(r"[^A-Za-z0-9._ -]", "", original_name).strip(" .")
                if not file_name or len(file_name) > 120:
                    raise ValueError("Project filename must be 120 characters or fewer.")
                fields["fileName"] = file_name
                extension = Path(file_name).suffix.lower()
                if file_data and file_data.startswith(b"%PDF-"):
                    file_type = "application/pdf"
                elif file_data and file_data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
                    file_type = "application/zip"
                elif file_data and file_data.startswith(b"\xff\xd8\xff"):
                    file_type = "image/jpeg"
                elif file_data and file_data.startswith(b"\x89PNG\r\n\x1a\n"):
                    file_type = "image/png"
                elif file_data and file_data.startswith((b"GIF87a", b"GIF89a")):
                    file_type = "image/gif"
                elif len(file_data or b"") >= 12 and file_data[:4] == b"RIFF" and file_data[8:12] == b"WEBP":
                    file_type = "image/webp"
                allowed_extensions = {
                    "application/pdf": {".pdf"},
                    "application/zip": {".zip"},
                    "image/jpeg": {".jpg", ".jpeg"},
                    "image/png": {".png"},
                    "image/gif": {".gif"},
                    "image/webp": {".webp"},
                }
                if file_type and extension not in allowed_extensions[file_type]:
                    raise ValueError("The selected file extension does not match its file contents.")
                if file_type is None:
                    raise ValueError("Use a valid PDF, ZIP, JPEG, PNG, GIF, or WebP project file.")
            elif name in {"title", "description"}:
                field_data = part.get_payload(decode=True)
                if field_data is None:
                    raise ValueError(f"{name.title()} could not be read.")
                try:
                    fields[name] = field_data.decode(part.get_content_charset() or "utf-8")
                except UnicodeDecodeError as error:
                    raise ValueError(f"{name.title()} must be valid UTF-8 text.") from error

        if not file_data:
            raise ValueError("Choose a project file.")
        if len(file_data) > MAX_PROJECT_FILE_BYTES:
            raise ValueError("Project files must be 25 MB or smaller.")
        if file_type is None:
            raise ValueError("Use a valid PDF, ZIP, JPEG, PNG, GIF, or WebP project file.")
        return fields, file_data, file_type

    def _send_json(self, status, payload, headers=None):
        response = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(response)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(response)


def main():
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer((host, port), PortfolioHandler)
    print(f"Portfolio available at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping portfolio server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
