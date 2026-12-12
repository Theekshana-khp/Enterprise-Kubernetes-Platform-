import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, status
from jose import jwt

from app.core.config import settings
from app.models.github import GitHubConnection

GITHUB_API = "https://api.github.com"


def github_configured() -> bool:
    return bool(settings.github_app_id and settings.github_client_id and settings.github_client_secret and settings.github_private_key_path and Path(settings.github_private_key_path).is_file())


def require_github_config() -> None:
    if not github_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="GitHub App integration is not configured on the backend")


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_token(token: str) -> str:
    return _fernet().encrypt(token.encode("utf-8")).decode("utf-8")


def decrypt_token(encrypted: str) -> str:
    try:
        return _fernet().decrypt(encrypted.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise HTTPException(status_code=503, detail="Stored GitHub authorization could not be decrypted") from exc


def oauth_authorization_url(state: str) -> str:
    params = {"client_id": settings.github_client_id, "redirect_uri": settings.github_callback_url, "state": state}
    return f"https://github.com/login/oauth/authorize?{urlencode(params)}"


def state_digest(state: str) -> str:
    return hmac.new(settings.secret_key.encode("utf-8"), state.encode("utf-8"), hashlib.sha256).hexdigest()


def app_jwt() -> str:
    require_github_config()
    private_key = Path(settings.github_private_key_path).read_text(encoding="utf-8")
    now = int(datetime.now(timezone.utc).timestamp())
    return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": str(settings.github_app_id)}, private_key, algorithm="RS256")


def github_request(method: str, path: str, token: str, **kwargs: Any) -> Any:
    headers = kwargs.pop("headers", {})
    headers.update({"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": settings.github_api_version})
    try:
        response = httpx.request(method, f"{GITHUB_API}{path}", headers=headers, timeout=20, **kwargs)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="GitHub could not be reached") from exc
    if response.status_code == 401:
        raise HTTPException(status_code=401, detail="GitHub authorization has expired or been revoked")
    if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0":
        raise HTTPException(status_code=429, detail="GitHub API rate limit reached; try again later")
    if response.status_code >= 400:
        detail = response.json().get("message", "GitHub API request failed") if response.content else "GitHub API request failed"
        raise HTTPException(status_code=502, detail=detail)
    return response.json() if response.content else None


def exchange_code(code: str) -> dict[str, Any]:
    require_github_config()
    try:
        response = httpx.post("https://github.com/login/oauth/access_token", data={"client_id": settings.github_client_id, "client_secret": settings.github_client_secret, "code": code, "redirect_uri": settings.github_callback_url}, headers={"Accept": "application/json"}, timeout=20)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="GitHub authorization could not be completed") from exc
    if response.status_code >= 400 or "access_token" not in response.json():
        raise HTTPException(status_code=502, detail="GitHub authorization code was rejected")
    return response.json()


def user_profile(user_token: str) -> dict[str, Any]:
    return github_request("GET", "/user", user_token)


def user_installations(user_token: str) -> list[dict[str, Any]]:
    data = github_request("GET", "/user/installations", user_token, params={"per_page": 100})
    return data.get("installations", [])


def installation_token(connection: GitHubConnection) -> str:
    response = github_request("POST", f"/app/installations/{connection.installation_id}/access_tokens", app_jwt())
    return response["token"]


def installation_repositories(connection: GitHubConnection) -> list[dict[str, Any]]:
    token = installation_token(connection)
    repositories: list[dict[str, Any]] = []
    page = 1
    while True:
        data = github_request("GET", "/installation/repositories", token, params={"per_page": 100, "page": page})
        page_repositories = data.get("repositories", [])
        repositories.extend(page_repositories)
        if len(page_repositories) < 100:
            break
        page += 1
    return repositories


def repository_branches(connection: GitHubConnection, owner: str, repo: str) -> list[dict[str, Any]]:
    token = installation_token(connection)
    branches: list[dict[str, Any]] = []
    page = 1
    while True:
        page_items = github_request("GET", f"/repos/{owner}/{repo}/branches", token, params={"per_page": 100, "page": page})
        branches.extend(page_items)
        if len(page_items) < 100:
            break
        page += 1
    return branches


def repository_tree(connection: GitHubConnection, owner: str, repo: str, branch: str) -> dict[str, Any]:
    token = installation_token(connection)
    return github_request("GET", f"/repos/{owner}/{repo}/git/trees/{quote(branch, safe='')}", token, params={"recursive": "1"})


def repository_file(connection: GitHubConnection, owner: str, repo: str, path: str, ref: str) -> str | None:
    token = installation_token(connection)
    encoded_path = "/".join(quote(part, safe="") for part in path.split("/"))
    data = github_request("GET", f"/repos/{owner}/{repo}/contents/{encoded_path}", token, params={"ref": ref})
    if not isinstance(data, dict) or data.get("type") != "file" or not data.get("content"):
        return None
    try:
        return base64.b64decode(data["content"]).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return None


def repository_archive(connection: GitHubConnection, owner: str, repo: str, ref: str, *, max_bytes: int = 100 * 1024 * 1024) -> bytes:
    """Download a bounded source archive for a Docker build context."""
    token = installation_token(connection)
    path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/zipball/{quote(ref, safe='')}"
    headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {token}", "X-GitHub-Api-Version": settings.github_api_version}
    try:
        with httpx.stream("GET", f"{GITHUB_API}{path}", headers=headers, timeout=60, follow_redirects=True) as response:
            if response.status_code >= 400:
                if response.status_code == 401:
                    raise HTTPException(status_code=401, detail="GitHub authorization has expired or been revoked")
                if response.status_code == 403 and response.headers.get("x-ratelimit-remaining") == "0":
                    raise HTTPException(status_code=429, detail="GitHub API rate limit reached; try again later")
                raise HTTPException(status_code=502, detail="GitHub repository source archive could not be downloaded")
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(status_code=413, detail="Repository archive exceeds the 100 MB build context limit")
                chunks.append(chunk)
            return b"".join(chunks)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="GitHub could not be reached to retrieve build sources") from exc


def serialize_repository(repo: dict[str, Any]) -> dict[str, Any]:
    owner = repo.get("owner") or {}
    return {"id": repo["id"], "name": repo["name"], "full_name": repo["full_name"], "owner": owner.get("login", repo["full_name"].split("/", 1)[0]), "description": repo.get("description"), "language": repo.get("language"), "private": repo.get("private", False), "default_branch": repo.get("default_branch", "main"), "clone_url": repo.get("clone_url"), "html_url": repo.get("html_url"), "updated_at": repo.get("updated_at")}
