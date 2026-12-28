"""HIDE Bearer authentication + RBAC core (pure Python standard library).

Shared by two hosts so local and cloud behaviour is identical:
  * Local Flask server:  auth_backend/app.py          -> http://127.0.0.1:5000/api/...
  * Azure Function App:  functions/hide-functions/    -> https://func-hide-2612.azurewebsites.net/api/...

Implements:
  * Password hashing with PBKDF2-HMAC-SHA256 (120,000 iterations, per-user salt)
  * Stateless Bearer JWT (HS256) with jti + exp; logout revokes jti server-side
  * Roles mapped to CW1 personas:
      viewer   (public browser)          -> read-only (GET records, translate, CQA)
      recorder (volunteer recorder)      -> create + non-verification update, upload-intent, grid-fuzz
      warden   (warden / ecologist admin)-> full CRUD + verify/reject + user management
  * Protected CRUD gateway that validates the JWT + role and then calls the Logic Apps
    CRUD endpoints server-side (so Logic App URLs never need to be exposed for writes).
"""
import base64
import datetime
import hashlib
import hmac
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

PBKDF2_ROUNDS = 120000
TOKEN_TTL_SECONDS = 12 * 3600
VALID_ROLES = ("viewer", "recorder", "warden")
SELF_REGISTER_ROLES = ("viewer", "recorder")

ROLE_PERMISSIONS = {
    "viewer": ["read"],
    "recorder": ["read", "create", "update", "upload"],
    "warden": ["read", "create", "update", "delete", "verify", "manageUsers", "upload"],
}

DEMO_USERS = [
    ("warden", "Warden123!", "warden", "tom.warden@hide.example", "Tom — Warden"),
    ("anna", "Anna123!", "recorder", "anna@hide.example", "Anna — Volunteer recorder"),
    ("viewer", "Viewer123!", "viewer", "viewer@hide.example", "Public Viewer"),
]

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text):
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


def hash_password(password):
    salt = uuid.uuid4().hex.encode("ascii")
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return "pbkdf2_sha256$%d$%s$%s" % (PBKDF2_ROUNDS, salt.decode("ascii"), dk.hex())


def verify_password(password, stored):
    try:
        algo, rounds, salt, hexdigest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), int(rounds))
        return hmac.compare_digest(dk.hex(), hexdigest)
    except Exception:
        return False


def make_jwt(username, role, secret):
    now = int(time.time())
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url(json.dumps({
        "sub": username,
        "role": role,
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
    }, separators=(",", ":")).encode())
    signing_input = (header + "." + payload).encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return header + "." + payload + "." + _b64url(sig), payload


def decode_jwt(token, secret):
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed Bearer token")
    signing_input = (parts[0] + "." + parts[1]).encode("ascii")
    expected = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _b64url_decode(parts[2])):
        raise ValueError("Invalid token signature")
    claims = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    if int(claims.get("exp", 0)) < int(time.time()):
        raise ValueError("Token expired")
    return claims, parts[2]


def public_user(u):
    if not u:
        return None
    return {
        "username": u["username"],
        "email": u.get("email", ""),
        "displayName": u.get("displayName") or u["username"],
        "role": u.get("role", "viewer"),
        "active": bool(u.get("active", True)),
        "createdAt": u.get("createdAt", ""),
        "permissions": ROLE_PERMISSIONS.get(u.get("role", "viewer"), ["read"]),
    }


def _append_query(url, params):
    clean = {k: v for k, v in params.items() if v not in (None, "")}
    if not clean:
        return url
    sep = "&" if "?" in url else "?"
    return url + sep + urllib.parse.urlencode(clean)


class AuthService:
    """Framework-agnostic request handler backed by a pluggable JSON state store.

    Store protocol: load() -> dict, save(state: dict) -> None.
    state = {"users": {username: user_dict}, "revoked": {jti: exp_unix_ts}}
    """

    def __init__(self, store, jwt_secret, logic_urls=None):
        self.store = store
        self.jwt_secret = jwt_secret or "dev-only-secret-change-me"
        self.logic_urls = logic_urls or {}
        self._ensure_seed()

    def _empty_state(self):
        return {"users": {}, "revoked": {}}

    def _load(self):
        try:
            s = self.store.load() or {}
        except Exception:
            s = {}
        s.setdefault("users", {})
        s.setdefault("revoked", {})
        return s

    def _save(self, state):
        self.store.save(state)

    def _ensure_seed(self):
        state = self._load()
        changed = False
        for username, pw, role, email, display in DEMO_USERS:
            if username not in state["users"]:
                state["users"][username] = {
                    "username": username,
                    "email": email,
                    "displayName": display,
                    "role": role,
                    "passwordHash": hash_password(pw),
                    "active": True,
                    "createdAt": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
                }
                changed = True
        if changed:
            self._save(state)

    # ------------------------------------------------------------- helpers
    def _cleanup_revoked(self, state):
        now = int(time.time())
        expired = [j for j, exp in state["revoked"].items() if int(exp) <= now]
        for j in expired:
            state["revoked"].pop(j, None)

    def _bearer_claims(self, headers):
        auth = ""
        for k, v in (headers or {}).items():
            if k.lower() == "authorization":
                auth = v or ""
                break
        if not auth.lower().startswith("bearer "):
            raise AuthError(401, "Missing Authorization: Bearer <token> header")
        token = auth.split(None, 1)[1].strip()
        try:
            claims, jti = decode_jwt(token, self.jwt_secret)
        except Exception as exc:
            raise AuthError(401, "Invalid Bearer token: %s" % exc)
        state = self._load()
        self._cleanup_revoked(state)
        if jti in state["revoked"]:
            raise AuthError(401, "Token has been revoked (logged out)")
        user = state["users"].get(claims.get("sub"))
        if not user or not user.get("active", True):
            raise AuthError(401, "Account no longer exists or is deactivated")
        return user, jti, claims

    def _require_role(self, user, allowed, action_label):
        if user["role"] not in allowed:
            raise AuthError(403, "Permission denied: role '%s' cannot %s (required: %s)" % (
                user["role"], action_label, " or ".join(allowed)))

    def _token_response(self, user):
        token, _ = make_jwt(user["username"], user["role"], self.jwt_secret)
        return {
            "token": token,
            "tokenType": "Bearer",
            "expiresIn": TOKEN_TTL_SECONDS,
            "user": public_user(user),
        }

    # ------------------------------------------------------------- routing
    def handle(self, method, subpath, headers=None, query=None, body=None):
        """Handle a request path relative to /api/ (e.g. 'auth/login', 'users/bob', 'records').

        Returns (status_code, response_dict).
        """
        method = method.upper()
        subpath = (subpath or "").strip("/")
        headers = headers or {}
        query = query or {}
        if method == "OPTIONS":
            return 200, {"ok": True}
        try:
            if isinstance(body, (bytes, str)):
                body = json.loads(body.decode("utf-8") if isinstance(body, bytes) else body) if body else {}
            if not isinstance(body, dict):
                body = {}

            # ---- public metadata (role matrix)
            if method == "GET" and subpath in ("auth/meta", "meta"):
                return 200, {"service": "HIDE Bearer Auth & CRUD Gateway", "roles": ROLE_PERMISSIONS,
                             "selfRegisterRoles": list(SELF_REGISTER_ROLES)}

            # ---- registration (public)
            if method == "POST" and subpath == "auth/register":
                username = str(body.get("username") or "").strip()
                password = str(body.get("password") or "")
                email = str(body.get("email") or "").strip()
                role = str(body.get("role") or "recorder").strip()
                if not USERNAME_RE.match(username):
                    raise AuthError(400, "Username must be 3-32 chars (letters, digits, _ . -)")
                if len(password) < 6:
                    raise AuthError(400, "Password must be at least 6 characters")
                if role not in SELF_REGISTER_ROLES:
                    raise AuthError(403, "Self-registration cannot grant role '%s'; a warden must assign elevated roles" % role)
                state = self._load()
                if username.lower() in {k.lower() for k in state["users"]}:
                    raise AuthError(409, "Username '%s' is already registered" % username)
                user = {
                    "username": username,
                    "email": email,
                    "displayName": body.get("displayName") or username,
                    "role": role,
                    "passwordHash": hash_password(password),
                    "active": True,
                    "createdAt": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
                }
                state["users"][username] = user
                self._save(state)
                return 201, self._token_response(user)

            # ---- login (public)
            if method == "POST" and subpath == "auth/login":
                username = str(body.get("username") or "").strip()
                password = str(body.get("password") or "")
                state = self._load()
                user = state["users"].get(username)
                if not user or not verify_password(password, user.get("passwordHash", "")):
                    raise AuthError(401, "Invalid username or password")
                if not user.get("active", True):
                    raise AuthError(403, "Account is deactivated by an administrator")
                return 200, self._token_response(user)

            # ---- logout: revoke current jti so token cannot be reused
            if method == "POST" and subpath == "auth/logout":
                user, jti, claims = self._bearer_claims(headers)
                state = self._load()
                self._cleanup_revoked(state)
                state["revoked"][jti] = int(claims.get("exp", int(time.time()) + 3600))
                self._save(state)
                return 200, {"ok": True, "loggedOut": user["username"], "revokedJti": jti}

            # ---- current profile
            if method == "GET" and subpath == "auth/me":
                user, _, _ = self._bearer_claims(headers)
                return 200, {"user": public_user(user)}

            # ---- user management (warden only)
            if subpath == "users" and method == "GET":
                admin, _, _ = self._bearer_claims(headers)
                self._require_role(admin, ("warden",), "manage users")
                state = self._load()
                users = [public_user(u) for u in state["users"].values()]
                users.sort(key=lambda x: (0 if x["username"] in ("warden", "anna", "viewer") else 1, x["username"]))
                return 200, {"users": users, "count": len(users)}

            if subpath == "users" and method == "POST":
                admin, _, _ = self._bearer_claims(headers)
                self._require_role(admin, ("warden",), "create user accounts")
                username = str(body.get("username") or "").strip()
                password = str(body.get("password") or "")
                role = str(body.get("role") or "viewer").strip()
                if not USERNAME_RE.match(username):
                    raise AuthError(400, "Username must be 3-32 chars (letters, digits, _ . -)")
                if len(password) < 6:
                    raise AuthError(400, "Password must be at least 6 characters")
                if role not in VALID_ROLES:
                    raise AuthError(400, "Role must be one of viewer/recorder/warden")
                state = self._load()
                if username in state["users"]:
                    raise AuthError(409, "Username already exists")
                user = {
                    "username": username,
                    "email": str(body.get("email") or "").strip(),
                    "displayName": body.get("displayName") or username,
                    "role": role,
                    "passwordHash": hash_password(password),
                    "active": True,
                    "createdAt": datetime.datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
                }
                state["users"][username] = user
                self._save(state)
                return 201, {"user": public_user(user)}

            if subpath.startswith("users/") and method in ("PATCH", "PUT", "DELETE"):
                admin, _, _ = self._bearer_claims(headers)
                self._require_role(admin, ("warden",), "modify or delete users")
                target_name = urllib.parse.unquote(subpath.split("/", 1)[1])
                state = self._load()
                target = state["users"].get(target_name)
                if not target:
                    raise AuthError(404, "User '%s' not found" % target_name)
                if method == "DELETE":
                    if target_name == admin["username"]:
                        raise AuthError(400, "Cannot delete your own warden account while logged in")
                    wardens = [u for u in state["users"].values() if u.get("role") == "warden" and u.get("active", True)]
                    if target.get("role") == "warden" and len(wardens) <= 1:
                        raise AuthError(400, "Cannot delete the last active warden")
                    del state["users"][target_name]
                    self._save(state)
                    return 200, {"ok": True, "deleted": target_name}
                new_role = str(body.get("role") or target["role"]).strip()
                if new_role not in VALID_ROLES:
                    raise AuthError(400, "Role must be one of viewer/recorder/warden")
                new_active = target.get("active", True) if "active" not in body else bool(body.get("active"))
                wardens = [u for u in state["users"].values() if u.get("role") == "warden" and u.get("active", True)]
                if target.get("role") == "warden" and (new_role != "warden" or not new_active) and len(wardens) <= 1:
                    raise AuthError(400, "Cannot demote or deactivate the last active warden")
                target["role"] = new_role
                target["active"] = new_active
                if body.get("email") is not None:
                    target["email"] = str(body.get("email"))
                self._save(state)
                return 200, {"user": public_user(target)}

            # ---- CRUD gateway -> forwards to Logic Apps after JWT + RBAC check
            if subpath == "records" or subpath.startswith("records/"):
                return self._handle_records(method, subpath, headers, query, body)

            raise AuthError(404, "Route not found: %s /api/%s" % (method, subpath))
        except AuthError as exc:
            return exc.status, {"error": str(exc), "status": exc.status}
        except Exception as exc:
            return 500, {"error": "Internal auth service error: %s" % exc, "status": 500}

    # --------------------------------------------------------- CRUD gateway
    def _forward_logic(self, method, url, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                txt = resp.read().decode("utf-8", "replace")
                return resp.status, json.loads(txt) if txt.strip() else {}
        except urllib.error.HTTPError as exc:
            txt = exc.read().decode("utf-8", "replace")
            try:
                payload = json.loads(txt)
            except Exception:
                payload = {"raw": txt[:500]}
            return exc.code, payload

    def _handle_records(self, method, subpath, headers, query, body):
        if method == "GET":
            # read is public — pass straight to list or get Logic App
            key = "list" if subpath == "records" else "get"
            url = self.logic_urls.get(key)
            if not url:
                raise AuthError(503, "Logic App URL not configured on auth gateway: %s" % key)
            if key == "get":
                q = dict(query)
                if "id" not in q and subpath.startswith("records/"):
                    q["id"] = subpath.split("/", 1)[1]
                url = _append_query(url, q)
            return self._forward_logic("GET", url)

        user, _, _ = self._bearer_claims(headers)
        if method == "POST":
            self._require_role(user, ("recorder", "warden"), "create records (POST /api/records)")
            url = self.logic_urls.get("create")
            if not url:
                raise AuthError(503, "Create Logic App URL not configured")
            status, data = self._forward_logic("POST", url, body)
            if isinstance(data, dict):
                data.setdefault("gateway", {"by": user["username"], "role": user["role"], "op": "create"})
            return status, data

        if method == "PUT":
            self._require_role(user, ("recorder", "warden"), "update records (PUT /api/records)")
            rec_id = str(body.get("id") or query.get("id") or "")
            recorder_id = str(body.get("recorderId") or query.get("recorderId") or "")
            # verificationStatus transitions are restricted to wardens
            if "verificationStatus" in body:
                current_status = self._fetch_current_status(rec_id, recorder_id, query)
                if current_status is not None and body.get("verificationStatus") != current_status:
                    self._require_role(user, ("warden",), "verify or reject records (change verificationStatus)")
            url = self.logic_urls.get("update")
            if not url:
                raise AuthError(503, "Update Logic App URL not configured")
            status, data = self._forward_logic("PUT", url, body)
            if isinstance(data, dict):
                data.setdefault("gateway", {"by": user["username"], "role": user["role"], "op": "update"})
            return status, data

        if method == "DELETE":
            self._require_role(user, ("warden",), "delete records (DELETE /api/records)")
            rec_id = query.get("id") or body.get("id") or (subpath.split("/", 1)[1] if "/" in subpath else "")
            recorder_id = query.get("recorderId") or body.get("recorderId") or ""
            url = self.logic_urls.get("remove")
            if not url:
                raise AuthError(503, "Delete Logic App URL not configured")
            url = _append_query(url, {"id": rec_id, "recorderId": recorder_id})
            return self._forward_logic("DELETE", url)

        raise AuthError(405, "Method %s not allowed on /api/records" % method)

    def _fetch_current_status(self, rec_id, recorder_id, query):
        get_url = self.logic_urls.get("get")
        list_url = self.logic_urls.get("list")
        if get_url and rec_id and recorder_id:
            try:
                st, data = self._forward_logic("GET", _append_query(get_url, {"id": rec_id, "recorderId": recorder_id}))
                if st == 200 and isinstance(data, dict) and data.get("id"):
                    return data.get("verificationStatus")
            except Exception:
                pass
        if list_url:
            try:
                st, data = self._forward_logic("GET", list_url)
                items = data if isinstance(data, list) else (data or {}).get("value") or (data or {}).get("documents") or []
                for item in items:
                    if isinstance(item, dict) and item.get("id") == rec_id:
                        return item.get("verificationStatus")
            except Exception:
                pass
        return None


class AuthError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message
