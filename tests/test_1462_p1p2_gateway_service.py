"""The optional process has no default authority, no command path and no plaintext."""
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from paho.mqtt import client as mqtt

from scripts import p1p2_gateway_service as service
from tests.test_1462_p1p2_gateway import make


def test_explicit_factory_only(monkeypatch):
    factory = Mock()
    imported = Mock(return_value=SimpleNamespace(provider=factory, not_callable=1))
    monkeypatch.setattr(service.importlib, "import_module", imported)
    assert service.site_factory("my_site.authority:provider") is factory
    imported.assert_called_once_with("my_site.authority")
    for spec in ("", "site", "site:provider()", "../../site:provider"):
        with pytest.raises(ValueError):
            service.site_factory(spec)
    with pytest.raises(ValueError, match="callable"):
        service.site_factory("site:not_callable")


def test_mqtt_requires_dedicated_tls_credentials(monkeypatch):
    monkeypatch.delenv("P1P2_MQTT_USERNAME", raising=False)
    monkeypatch.setenv("P1P2_MQTT_PASSWORD", "fake-secret")
    with pytest.raises(ValueError, match="principal"):
        service.mqtt_client(None)
    monkeypatch.setenv("P1P2_MQTT_USERNAME", "subscriber")
    client = Mock(spec=["username_pw_set", "tls_set_context", "tls_insecure_set"])
    constructor = Mock(return_value=client)
    monkeypatch.setattr(mqtt, "Client", constructor)
    context = object()
    monkeypatch.setattr(service.ssl, "create_default_context", Mock(return_value=context))
    assert service.mqtt_client("test-ca.pem") is client
    constructor.assert_called_once_with(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
    client.username_pw_set.assert_called_once_with("subscriber", "fake-secret")
    service.ssl.create_default_context.assert_called_once_with(cafile="test-ca.pem")
    client.tls_set_context.assert_called_once_with(context)
    client.tls_insecure_set.assert_called_once_with(False)


async def test_provisioned_site_lifetime_and_transport_error(monkeypatch):
    receiver, _, _ = make(monkeypatch)
    states = []

    @asynccontextmanager
    async def factory():
        states.append("opened")
        try:
            yield receiver
        finally:
            states.append("closed")

    client = object()
    monkeypatch.setattr(service, "site_factory", Mock(return_value=factory))
    monkeypatch.setattr(service, "mqtt_client", Mock(return_value=client))
    monkeypatch.setattr(service, "serve", AsyncMock(side_effect=RuntimeError("disconnect")))
    with pytest.raises(RuntimeError, match="disconnect"):
        await service.run("site:authority", "broker.example", 8883)
    assert states == ["opened", "closed"]
    service.serve.assert_awaited_once_with(receiver, client, "broker.example", 8883)
    for broker, port in (("mqtt://broker.example", 8883), ("broker.example", 0)):
        with pytest.raises(ValueError, match="hostname"):
            await service.run("site:authority", broker, port)


async def test_factory_cannot_supply_a_fake_gateway(monkeypatch):
    @asynccontextmanager
    async def factory():
        yield object()

    monkeypatch.setattr(service, "site_factory", Mock(return_value=factory))
    monkeypatch.setattr(service, "mqtt_client", Mock())
    monkeypatch.setattr(service, "serve", AsyncMock())
    with pytest.raises(ValueError, match="independent offset gateway"):
        await service.run("site:authority", "broker.example")
    service.serve.assert_not_awaited()


def test_cli_safe_error_and_no_default_provider(monkeypatch, capsys):
    monkeypatch.setattr(service, "run", AsyncMock(side_effect=RuntimeError("private-secret")))
    assert service.main(["--provider", "site:authority", "--broker", "broker.example"]) == 1
    assert "private-secret" not in capsys.readouterr().err
    with pytest.raises(SystemExit) as failure:
        service.main(["--broker", "broker.example"])
    assert failure.value.code == 2
