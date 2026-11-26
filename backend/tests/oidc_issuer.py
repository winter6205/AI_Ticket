"""Local OIDC issuer with RS256 signing for enterprise authentication tests."""

import base64
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from joserfc import jwt
from joserfc.jwk import RSAKey

_ACCESS_TOKEN = "test-access-token"
_TOKEN_LIFETIME_SECONDS = 300


@dataclass
class IssuerIdentity:
    """Claim payload the issuer asserts for the next sign-in."""

    subject: str = "staff-001"
    email: str = "operator@example.test"
    email_verified: bool = True
    groups: list[str] = field(default_factory=lambda: ["ai-ticket-operators"])
    name: str = "Test Operator"


def _first(values: dict[str, list[str]], key: str) -> str | None:
    items = values.get(key)
    return items[0] if items else None


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class OidcIssuer:
    """Serve discovery, JWKS, authorization, and token endpoints on loopback."""

    def __init__(
        self,
        *,
        client_id: str = "ai-ticket-test-client",
        client_secret: str = "test-client-secret",
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.identity = IssuerIdentity()
        self.claim_overrides: dict[str, Any] = {}
        self.reject_signature = False
        self._codes: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._signing_key = RSAKey.generate_key(2048, private=True, auto_kid=True)
        self._rogue_key = RSAKey.generate_key(2048, private=True, auto_kid=True)
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _IssuerRequestHandler)
        self._server.issuer = self
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="test-oidc-issuer", daemon=True
        )

    def __enter__(self) -> "OidcIssuer":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5.0)

    @property
    def issuer(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}"

    def discovery_document(self) -> dict[str, Any]:
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{self.issuer}/authorize",
            "token_endpoint": f"{self.issuer}/token",
            "jwks_uri": f"{self.issuer}/jwks",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "scopes_supported": ["openid", "email", "profile"],
            "token_endpoint_auth_methods_supported": [
                "client_secret_basic",
                "client_secret_post",
            ],
            "code_challenge_methods_supported": ["S256"],
            "claims_supported": [
                "iss",
                "aud",
                "exp",
                "iat",
                "nonce",
                "sub",
                "email",
                "email_verified",
                "groups",
                "name",
            ],
        }

    def jwks_document(self) -> dict[str, Any]:
        return {"keys": [self._signing_key.as_dict(private=False)]}

    def sign_id_token(self, nonce: str | None, redirect_uri: str) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.client_id,
            "exp": now + _TOKEN_LIFETIME_SECONDS,
            "iat": now,
            "nonce": nonce or "",
            "sub": self.identity.subject,
            "email": self.identity.email,
            "email_verified": self.identity.email_verified,
            "groups": list(self.identity.groups),
            "name": self.identity.name,
            "redirect_uri": redirect_uri,
        }
        claims.update(self.claim_overrides)
        key = self._rogue_key if self.reject_signature else self._signing_key
        return jwt.encode({"alg": "RS256", "kid": key.kid}, claims, key)

    def authorize(self, query: dict[str, list[str]]) -> tuple[int, dict[str, str], bytes]:
        if _first(query, "client_id") != self.client_id:
            return 400, {}, b'{"error":"invalid_client"}'
        if _first(query, "response_type") != "code":
            return 400, {}, b'{"error":"unsupported_response_type"}'
        redirect_uri = _first(query, "redirect_uri")
        if not redirect_uri:
            return 400, {}, b'{"error":"invalid_request"}'
        code_challenge = _first(query, "code_challenge")
        if code_challenge and _first(query, "code_challenge_method") != "S256":
            return 400, {}, b'{"error":"invalid_request"}'
        code = f"code-{len(self._codes) + 1}-{time.time_ns()}"
        with self._lock:
            self._codes[code] = {
                "nonce": _first(query, "nonce"),
                "code_challenge": code_challenge,
                "redirect_uri": redirect_uri,
            }
        params = {"code": code}
        state = _first(query, "state")
        if state is not None:
            params["state"] = state
        location = f"{redirect_uri}?{urlencode(params)}"
        return 302, {"Location": location}, b""

    def token(
        self, form: dict[str, list[str]], authorization: str | None
    ) -> tuple[int, dict[str, str], bytes]:
        if not self._client_authenticated(form, authorization):
            return 401, {}, b'{"error":"invalid_client"}'
        if _first(form, "grant_type") != "authorization_code":
            return 400, {}, b'{"error":"unsupported_grant_type"}'
        code = _first(form, "code") or ""
        with self._lock:
            record = self._codes.pop(code, None)
        if record is None:
            return 400, {}, b'{"error":"invalid_grant"}'
        if _first(form, "redirect_uri") != record["redirect_uri"]:
            return 400, {}, b'{"error":"invalid_grant"}'
        challenge = record["code_challenge"]
        if challenge:
            verifier = _first(form, "code_verifier") or ""
            if _pkce_challenge(verifier) != challenge:
                return 400, {}, b'{"error":"invalid_grant"}'
        id_token = self.sign_id_token(record["nonce"], record["redirect_uri"])
        payload = {
            "access_token": _ACCESS_TOKEN,
            "token_type": "Bearer",
            "expires_in": _TOKEN_LIFETIME_SECONDS,
            "id_token": id_token,
        }
        return 200, {"Content-Type": "application/json"}, json.dumps(payload).encode()

    def _client_authenticated(
        self, form: dict[str, list[str]], authorization: str | None
    ) -> bool:
        if authorization and authorization.lower().startswith("basic "):
            try:
                decoded = base64.b64decode(authorization.split(" ", 1)[1]).decode()
            except (ValueError, UnicodeDecodeError):
                # EXIT: an unreadable Basic header cannot authenticate the client.
                return False
            client_id, _, secret = decoded.partition(":")
            return client_id == self.client_id and secret == self.client_secret
        return (
            _first(form, "client_id") == self.client_id
            and _first(form, "client_secret") == self.client_secret
        )


class _IssuerRequestHandler(BaseHTTPRequestHandler):
    server: ThreadingHTTPServer

    def do_GET(self) -> None:
        issuer: OidcIssuer = getattr(self.server, "issuer")
        parts = urlsplit(self.path)
        if parts.path == "/.well-known/openid-configuration":
            status, headers, body = 200, {"Content-Type": "application/json"}, json.dumps(
                issuer.discovery_document()
            ).encode()
        elif parts.path == "/jwks":
            status, headers, body = 200, {"Content-Type": "application/json"}, json.dumps(
                issuer.jwks_document()
            ).encode()
        elif parts.path == "/authorize":
            status, headers, body = issuer.authorize(parse_qs(parts.query))
        else:
            status, headers, body = 404, {}, b'{"error":"not_found"}'
        self._respond(status, headers, body)

    def do_POST(self) -> None:
        issuer: OidcIssuer = getattr(self.server, "issuer")
        parts = urlsplit(self.path)
        if parts.path != "/token":
            self._respond(404, {}, b'{"error":"not_found"}')
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length).decode("utf-8")
        status, headers, payload = issuer.token(
            parse_qs(body), self.headers.get("Authorization")
        )
        self._respond(status, headers, payload)

    def _respond(
        self, status: int, headers: dict[str, str], body: bytes
    ) -> None:
        self.send_response(status)
        if "Content-Type" not in headers:
            headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(body))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass
