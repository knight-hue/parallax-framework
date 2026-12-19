"""NacosRegistrar 单元测试（httpx MockTransport，不依赖真实 Nacos）。"""

from __future__ import annotations

import asyncio
import json

import httpx

from parallax.config import Settings
from parallax.service.nacos import NacosRegistrar


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "nacos_addr": "http://nacos.test:8848",
        "nacos_service_name": "parallax-engine",
        "nacos_group": "DEFAULT_GROUP",
        "nacos_heartbeat_seconds": 0.05,
        "nacos_instance_ip": "10.0.0.5",
        "port": 8001,
    }
    base.update(overrides)
    return Settings(**base)


def _transport(responder):
    calls: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return responder(request)

    return httpx.MockTransport(handler), calls


async def test_empty_addr_disables_registrar() -> None:
    registrar = NacosRegistrar(Settings(nacos_addr=""))
    assert registrar.enabled is False
    await registrar.start()
    assert registrar._task is None
    await registrar.stop()
    assert registrar._task is None


async def test_register_posts_instance_with_expected_params() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/nacos/v1/ns/instance"
        return httpx.Response(200, text="ok")

    transport, calls = _transport(responder)
    async with httpx.AsyncClient(transport=transport) as client:
        registrar = NacosRegistrar(_settings(), client=client)
        assert await registrar.register() is True
        assert registrar._registered is True
        assert len(calls) == 1
        params = dict(calls[0].url.params)
        assert params["serviceName"] == "parallax-engine"
        assert params["ip"] == "10.0.0.5"
        assert params["port"] == "8001"
        assert params["ephemeral"] == "true"
        assert params["groupName"] == "DEFAULT_GROUP"


async def test_heartbeat_success_and_lost_instance_reregisters() -> None:
    state = {"beat": 200, "registers": 0}

    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/beat"):
            return httpx.Response(state["beat"])
        state["registers"] += 1
        return httpx.Response(200, text="ok")

    transport, calls = _transport(responder)
    async with httpx.AsyncClient(transport=transport) as client:
        registrar = NacosRegistrar(_settings(), client=client)
        await registrar.register()
        assert await registrar.heartbeat() is True
        state["beat"] = 404
        assert await registrar.heartbeat() is True
        assert registrar._registered is True
        assert state["registers"] == 2  # 首次注册 + 404 后重注册
        beat_call = [c for c in calls if c.url.path.endswith("/beat")][-1]
        assert beat_call.method == "PUT"
        assert json.loads(dict(beat_call.url.params)["beat"])["serviceName"] == "parallax-engine"


async def test_stop_deregisters_after_register() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="ok")

    transport, calls = _transport(responder)
    async with httpx.AsyncClient(transport=transport) as client:
        registrar = NacosRegistrar(_settings(), client=client)
        await registrar.register()
        await registrar.stop()
        deletes = [c for c in calls if c.method == "DELETE"]
        assert len(deletes) == 1
        assert dict(deletes[0].url.params)["serviceName"] == "parallax-engine"
        assert registrar._registered is False


async def test_failures_are_swallowed() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nacos down", request=request)

    transport, _ = _transport(responder)
    async with httpx.AsyncClient(transport=transport) as client:
        registrar = NacosRegistrar(_settings(), client=client)
        assert await registrar.register() is False
        assert await registrar.heartbeat() is False
        await registrar.start()
        await asyncio.sleep(0.08)
        await registrar.stop()  # 不抛异常
        assert registrar._task is None


async def test_login_token_is_attached_when_credentials_configured() -> None:
    def responder(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/nacos/v1/auth/login":
            return httpx.Response(200, json={"accessToken": "tok-123", "tokenTtl": 18000})
        return httpx.Response(200, text="ok")

    transport, calls = _transport(responder)
    async with httpx.AsyncClient(transport=transport) as client:
        registrar = NacosRegistrar(
            _settings(nacos_username="nacos", nacos_password="pw"), client=client
        )
        assert await registrar.register() is True
        assert calls[0].url.path == "/nacos/v1/auth/login"
        register_call = [c for c in calls if c.url.path == "/nacos/v1/ns/instance"][0]
        assert dict(register_call.url.params)["accessToken"] == "tok-123"
