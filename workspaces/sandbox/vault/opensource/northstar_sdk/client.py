"""Northstar public SDK: a small, typed client for the Northstar REST API.

Example:
    from northstar_sdk import Client
    client = Client.from_env()
    for project in client.list_projects():
        print(project["name"])
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Iterator

import requests

DEFAULT_BASE_URL = "https://api.northstar.example/v1"
USER_AGENT = "northstar-sdk-python/1.4.0"


class NorthstarError(Exception):
    """Raised when the API returns an error response."""

    def __init__(self, status: int, message: str, request_id: str | None = None):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message
        self.request_id = request_id


@dataclass
class Client:
    """Thin wrapper around the Northstar REST API with retries and pagination."""

    api_key: str
    base_url: str = DEFAULT_BASE_URL
    timeout: float = 30.0
    max_retries: int = 3
    session: requests.Session = field(default_factory=requests.Session)

    @classmethod
    def from_env(cls) -> "Client":
        api_key = os.environ.get("NORTHSTAR_API_KEY")
        if not api_key:
            raise RuntimeError("Set NORTHSTAR_API_KEY to use the Northstar SDK")
        return cls(api_key=api_key, base_url=os.environ.get("NORTHSTAR_BASE_URL", DEFAULT_BASE_URL))

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "User-Agent": USER_AGENT, "Accept": "application/json"}

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        url = f"{self.base_url.rstrip('/')}/{path.lstrip('/')}"
        for attempt in range(self.max_retries + 1):
            response = self.session.request(method, url, headers=self._headers(), timeout=self.timeout, **kwargs)
            if response.status_code in (429, 502, 503, 504) and attempt < self.max_retries:
                delay = float(response.headers.get("Retry-After", 2 ** attempt))
                time.sleep(min(delay, 30.0))
                continue
            if response.status_code >= 400:
                payload = response.json() if response.content else {}
                raise NorthstarError(response.status_code, payload.get("message", response.reason),
                                     response.headers.get("X-Request-Id"))
            return response.json() if response.content else None
        raise NorthstarError(503, "retries exhausted")

    def _paginate(self, path: str, params: dict[str, Any] | None = None) -> Iterator[dict[str, Any]]:
        params = dict(params or {})
        while True:
            page = self._request("GET", path, params=params)
            yield from page.get("data", [])
            cursor = page.get("next_cursor")
            if not cursor:
                return
            params["cursor"] = cursor

    def list_projects(self, *, archived: bool = False) -> Iterator[dict[str, Any]]:
        return self._paginate("/projects", {"archived": str(archived).lower()})

    def get_project(self, project_id: str) -> dict[str, Any]:
        return self._request("GET", f"/projects/{project_id}")

    def create_project(self, name: str, *, description: str = "") -> dict[str, Any]:
        return self._request("POST", "/projects", json={"name": name, "description": description})

    def list_events(self, project_id: str, *, since: str | None = None) -> Iterator[dict[str, Any]]:
        # TODO: expose server-side filtering by event type once the API supports it
        params = {"since": since} if since else None
        return self._paginate(f"/projects/{project_id}/events", params)

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
