from __future__ import annotations

import asyncio
import logging
import platform
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from . import __version__
from .config import clear_config, config_path, load_config, save_config
from .executor import execute
from .kubernetes import detect_clusters

LOG = logging.getLogger("orbit_agent")


def validate_backend_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("ORBIT backend URL must use HTTPS (plain HTTP is allowed only for localhost development)")
    if not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("Invalid ORBIT backend URL")
    return url.rstrip("/")


def _bounded(value: Any, limit: int = 1_000_000) -> str:
    result = str(value or "")
    return result[-limit:]


async def register(backend_url: str, pairing_code: str, name: str = "ORBIT Local Agent") -> dict[str, Any]:
    backend_url = validate_backend_url(backend_url)
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        response = await client.post(f"{backend_url}/api/local-agent/register", json={"pairing_code": pairing_code, "name": name, "platform": platform.platform(), "agent_version": __version__})
        response.raise_for_status()
        return response.json()


async def _request(client: httpx.AsyncClient, method: str, url: str, token: str, **kwargs: Any) -> httpx.Response:
    response = await client.request(method, url, headers={"Authorization": f"Bearer {token}"}, **kwargs)
    if response.status_code == 401:
        clear_config()
        raise PermissionError("Agent credential was rejected or revoked; local credentials were removed")
    response.raise_for_status()
    return response


async def _heartbeat(client: httpx.AsyncClient, base: str, token: str) -> bool:
    clusters = await asyncio.to_thread(detect_clusters)
    body = {"agent_version": __version__, "platform": platform.system(), "capabilities": ["cluster_status", "list_workloads", "apply_manifests", "image_load", "rollout_status", "pod_logs", "scale_orbit_deployments"], "clusters": clusters}
    response = await _request(client, "POST", f"{base}/api/local-agent/agent/heartbeat", token, json=body)
    return bool(response.json().get("approved"))


async def _perform_task(client: httpx.AsyncClient, base: str, token: str, task: dict[str, Any]) -> None:
    logs = ""
    try:
        result = await asyncio.to_thread(execute, task)
        logs = _bounded(result.get("apply_output", "")) if isinstance(result, dict) else ""
        payload = {"status": "SUCCEEDED", "result": result, "logs": logs}
    except Exception as exc:
        LOG.exception("Agent task %s failed", task.get("id"))
        logs = _bounded(getattr(exc, "args", [str(exc)])[0], 6000)
        payload = {"status": "FAILED", "result": {}, "logs": logs, "error": logs}
    for attempt in range(6):
        try:
            await _request(client, "POST", f"{base}/api/local-agent/agent/tasks/{task['id']}/result", token, json=payload)
            return
        except PermissionError:
            raise
        except httpx.HTTPError:
            if attempt == 5:
                raise
            await asyncio.sleep(min(2 ** attempt, 20))


async def run_forever() -> None:
    config = load_config()
    base = validate_backend_url(str(config.get("backend_url", "")))
    token = config.get("agent_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Agent registration is required; run `orbit-agent register` first")
    expires = config.get("token_expires_at")
    try:
        token_expires_at = datetime.fromisoformat(str(expires).replace("Z", "+00:00")) if expires else datetime.min.replace(tzinfo=timezone.utc)
    except ValueError:
        token_expires_at = datetime.min.replace(tzinfo=timezone.utc)
    async with httpx.AsyncClient(timeout=25, follow_redirects=False) as client:
        LOG.info("ORBIT Local Agent started; polling %s", base)
        stop = asyncio.Event()
        approved = asyncio.Event()

        async def heartbeat_worker() -> None:
            nonlocal token, token_expires_at
            while not stop.is_set():
                try:
                    if token_expires_at <= datetime.now(timezone.utc) + timedelta(days=7):
                        approved.clear()
                        rotated = await _request(client, "POST", f"{base}/api/local-agent/agent/credential/rotate", token)
                        credential = rotated.json()
                        token = credential["agent_token"]
                        token_expires_at = datetime.fromisoformat(str(credential["expires_at"]).replace("Z", "+00:00"))
                        config.update({"agent_token": token, "token_expires_at": credential["expires_at"]})
                        save_config(config)
                        LOG.info("Agent credential rotated; next expiry is %s", token_expires_at.isoformat())
                    is_approved = await _heartbeat(client, base, token)
                    if is_approved:
                        approved.set()
                    else:
                        approved.clear()
                        LOG.info("Agent is paired but awaiting approval in ORBIT")
                    await asyncio.sleep(15)
                except PermissionError:
                    stop.set()
                    return
                except (httpx.HTTPError, OSError, RuntimeError) as exc:
                    approved.clear()
                    LOG.warning("Agent heartbeat failed: %s", exc)
                    await asyncio.sleep(5)

        async def task_worker() -> None:
            while not stop.is_set():
                if not approved.is_set():
                    await asyncio.sleep(2)
                    continue
                try:
                    response = await _request(client, "GET", f"{base}/api/local-agent/agent/tasks/next", token)
                    task = response.json().get("task")
                    if task:
                        LOG.info("Executing approved task id=%s type=%s", task.get("id"), task.get("type"))
                        await _perform_task(client, base, token, task)
                    else:
                        await asyncio.sleep(2)
                except PermissionError:
                    stop.set()
                    return
                except (httpx.HTTPError, OSError, RuntimeError) as exc:
                    LOG.warning("Agent task polling failed: %s", exc)
                    await asyncio.sleep(5)

        await asyncio.gather(heartbeat_worker(), task_worker())


def stored_status() -> dict[str, Any]:
    config = load_config()
    return {"registered": bool(config.get("agent_token")), "backend_url": config.get("backend_url"), "config_path": str(config_path())}
