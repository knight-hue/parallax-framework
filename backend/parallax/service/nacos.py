"""可选的 Nacos 注册器：把引擎实例登记到 Nacos 注册中心（云化档由平台经 LoadBalancer/Feign 发现）。

设计约束：
- 默认关闭：``PARALLAX_NACOS_ADDR`` 为空时不创建任何任务、不发任何请求；
- fail-open：注册 / 心跳失败只记 WARN 并重试，绝不影响引擎启动与请求处理；
- 生命周期跟随 FastAPI lifespan：启动时注册并周期心跳，关闭时注销。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import socket
from typing import Any

import httpx

from parallax.config import Settings

logger = logging.getLogger(__name__)


class NacosRegistrar:
    """把本引擎实例注册为 Nacos 临时实例并维持心跳。"""

    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self.addr = (settings.nacos_addr or "").strip().rstrip("/")
        self.service = settings.nacos_service_name
        self.group = settings.nacos_group
        self.namespace = settings.nacos_namespace
        self.username = settings.nacos_username
        self.password = settings.nacos_password
        self.ip = settings.nacos_instance_ip or self._resolve_ip()
        self.port = int(settings.port)
        self.heartbeat_seconds = float(settings.nacos_heartbeat_seconds)
        self._client = client
        self._owns_client = client is None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._token: str | None = None
        self._registered = False

    @property
    def enabled(self) -> bool:
        return bool(self.addr)

    @staticmethod
    def _resolve_ip() -> str:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"

    def _instance_id(self) -> str:
        return f"{self.ip}#{self.port}#DEFAULT#{self.service}"

    def _params(self, **extra: Any) -> dict[str, str]:
        params: dict[str, str] = {
            "serviceName": self.service,
            "groupName": self.group,
            "namespaceId": self.namespace,
            "ip": self.ip,
            "port": str(self.port),
            "ephemeral": "true",
        }
        if self._token:
            params["accessToken"] = self._token
        params.update({key: str(value) for key, value in extra.items()})
        return params

    async def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(3.0, connect=2.0),
                headers={"Accept": "application/json"},
            )
        return self._client

    async def _login_if_needed(self, client: httpx.AsyncClient) -> None:
        if self._token or not self.username:
            return
        try:
            response = await client.post(
                f"{self.addr}/nacos/v1/auth/login",
                data={"username": self.username, "password": self.password},
            )
            if response.status_code == 200:
                self._token = response.json().get("accessToken")
        except Exception as exc:  # noqa: BLE001 - fail-open
            logger.warning("Nacos 登录失败（继续匿名注册）：%s", exc)

    async def register(self) -> bool:
        """注册临时实例。失败返回 False，不抛异常。"""
        if not self.enabled:
            return False
        try:
            client = await self._ensure_client()
            await self._login_if_needed(client)
            response = await client.post(
                f"{self.addr}/nacos/v1/ns/instance",
                params=self._params(
                    healthy="true",
                    enabled="true",
                    metadata=json.dumps({"preserved.register.source": "python"}),
                ),
            )
            if response.status_code in (200, 204):
                self._registered = True
                logger.info("已注册到 Nacos：%s %s:%s", self.service, self.ip, self.port)
                return True
            logger.warning(
                "Nacos 注册失败 status=%s body=%s", response.status_code, response.text[:200]
            )
            return False
        except Exception as exc:  # noqa: BLE001 - fail-open
            logger.warning("Nacos 注册异常（稍后重试）：%s", exc)
            return False

    async def heartbeat(self) -> bool:
        """发送一次心跳；实例丢失（404/410）时重新注册。失败返回 False，不抛异常。"""
        if not self.enabled:
            return False
        try:
            client = await self._ensure_client()
            await self._login_if_needed(client)
            beat = json.dumps(
                {
                    "cluster": "DEFAULT",
                    "ip": self.ip,
                    "port": self.port,
                    "serviceName": self.service,
                    "metadata": {},
                    "scheduled": True,
                    "period": int(max(1, round(self.heartbeat_seconds))),
                }
            )
            response = await client.put(
                f"{self.addr}/nacos/v1/ns/instance/beat",
                params=self._params(beat=beat),
            )
            if response.status_code == 200:
                return True
            if response.status_code in (404, 410):
                self._registered = False
                return await self.register()
            logger.warning("Nacos 心跳失败 status=%s", response.status_code)
            return False
        except Exception as exc:  # noqa: BLE001 - fail-open
            logger.warning("Nacos 心跳异常（稍后重试）：%s", exc)
            return False

    async def deregister(self) -> None:
        if not self.enabled or not self._registered:
            return
        try:
            client = await self._ensure_client()
            await client.delete(f"{self.addr}/nacos/v1/ns/instance", params=self._params())
            self._registered = False
            logger.info("已从 Nacos 注销：%s %s:%s", self.service, self.ip, self.port)
        except Exception as exc:  # noqa: BLE001 - fail-open
            logger.warning("Nacos 注销失败（忽略）：%s", exc)

    async def start(self) -> None:
        if not self.enabled or self._task is not None:
            return
        self._stop.clear()
        self._registered = False
        self._task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        client = await self._ensure_client()
        await self._login_if_needed(client)
        await self.register()
        while not self._stop.is_set():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=self.heartbeat_seconds)
            if self._stop.is_set():
                break
            if self._registered:
                await self.heartbeat()
            else:
                await self.register()
        await self.deregister()
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def stop(self) -> None:
        if self._task is None:
            if self.enabled:
                await self.deregister()
                if self._owns_client and self._client is not None:
                    await self._client.aclose()
                    self._client = None
            return
        self._stop.set()
        try:
            await asyncio.wait_for(self._task, timeout=5.0)
        except (TimeoutError, asyncio.CancelledError):
            self._task.cancel()
        self._task = None
