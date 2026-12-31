import base64
import copy
import io
import json
import tarfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from azure.cli.core.azclierror import CLIInternalError, ValidationError
from kubernetes import client
from kubernetes.client.rest import ApiException

from azext_connectedk8s import _proxyutils as proxy
from azext_connectedk8s import _utils as utils

HTTP = "http://user:synthetic-password@proxy.example:8080/a,b"
HTTPS = "https://proxy.example:8443"


@pytest.fixture
def api(monkeypatch):
    instance = MagicMock()
    instance.read_namespaced_secret.return_value = client.V1Secret(
        metadata=client.V1ObjectMeta(
            annotations={proxy.OWNER: proxy.LAYOUT}, resource_version="1"
        ),
        data={"HTTP_PROXY": base64.b64encode(HTTP.encode()).decode()},
    )
    monkeypatch.setattr(proxy.kube_client, "CoreV1Api", lambda: instance)
    return instance


@pytest.fixture
def chart(tmp_path, monkeypatch):
    monkeypatch.setattr(
        proxy.consts, "Test_Chart_Version_For_Split_Proxy_Secrets", None
    )
    monkeypatch.setattr(
        proxy.consts, "Min_Agent_Version_For_Split_Proxy_Secrets", "1.0.0"
    )
    (tmp_path / "Chart.yaml").write_text(
        yaml.safe_dump(
            {
                "apiVersion": "v1",
                "name": "agents",
                "version": "1.0.0",
            }
        )
    )
    return str(tmp_path)


def write_chart_metadata(chart, tmp_path, metadata, archive):
    if archive:
        path = tmp_path / "chart.tgz"
        data = yaml.safe_dump(metadata).encode()
        with tarfile.open(path, "w:gz") as package:
            member = tarfile.TarInfo("agents/Chart.yaml")
            member.size = len(data)
            package.addfile(member, io.BytesIO(data))
        return str(path)
    (Path(chart) / "Chart.yaml").write_text(yaml.safe_dump(metadata))
    return chart


def existing(mode, gateway=False):
    result = {
        "global.isProxyEnabled": mode != "disabled",
        "global.proxyUrlsExternallyManaged": True,
        "global.httpProxyConfigured": True,
        "global.proxySecretRevision": "old-revision",
        "global.noProxy": "existing.internal",
        "systemDefaultValues.arcProxy.enabled": gateway,
    }
    if mode == "legacy":
        result.update({"global.httpProxy": HTTP, "global.httpsProxy": HTTPS})
    return result


@pytest.mark.parametrize("archive", [False, True])
@pytest.mark.parametrize("gateway", [False, True])
@pytest.mark.parametrize(
    "version",
    [
        "0.2.9303-dev",
        "0.2.9302-dev",
        "0.2.9304-dev",
        "0.2.9303",
        "0.2.9303-preview",
        "999.0.0",
        None,
    ],
)
def test_private_chart_is_the_only_split_flow(
    chart, tmp_path, api, monkeypatch, archive, gateway, version
):
    monkeypatch.setattr(
        proxy.consts, "Test_Chart_Version_For_Split_Proxy_Secrets", "0.2.9303-dev"
    )
    monkeypatch.setattr(
        proxy.consts, "Min_Agent_Version_For_Split_Proxy_Secrets", "0.0.0"
    )
    path = write_chart_metadata(
        chart, tmp_path, {"version": version, "appVersion": "0.2.9303-dev"}, archive
    )
    saved = existing("disabled", gateway=gateway)
    result = proxy.prepare_helm_values(
        path, {}, saved, proxy_urls={"global.httpProxy": HTTP}
    )
    eligible = version == "0.2.9303-dev"
    assert result["global.proxyUrlsExternallyManaged"] is eligible
    if eligible:
        secret = api.create_namespaced_secret.call_args.args[1]
        assert secret.metadata.name == (
            "upstream-proxy-url-config" if gateway else "proxy-url-config"
        )
        assert all(result[key] == "" for key in proxy.URL_KEYS)
        assert (
            proxy.prepare_helm_values(
                path,
                {},
                existing("split", gateway=gateway),
                proxy_settings_changed=False,
            )
            == {}
        )
    else:
        api.create_namespaced_secret.assert_not_called()
        assert result["global.httpProxy"]
        with pytest.raises(ValidationError, match="cannot preserve"):
            proxy.prepare_helm_values(
                path,
                {},
                existing("split", gateway=gateway),
                proxy_settings_changed=False,
            )
    api.read_namespaced_secret.assert_not_called()


@pytest.mark.parametrize("enabled", [None, False, True, "false", "true"])
@pytest.mark.parametrize("external", [None, False, True, "false", "true"])
@pytest.mark.parametrize("protocols", [(), ("http",), ("https",), ("http", "https")])
def test_effective_layout_defaults_and_legacy_url_precedence(
    enabled, external, protocols
):
    values = {}
    if enabled is not None:
        values["global.isProxyEnabled"] = enabled
    if external is not None:
        values["global.proxyUrlsExternallyManaged"] = external
    for protocol in protocols:
        values[f"global.{protocol}Proxy"] = HTTP if protocol == "http" else HTTPS
    assert proxy.uses_external_urls(values) is (
        enabled in (True, "true") and external in (True, "true") and not protocols
    )


@pytest.mark.parametrize(
    "version,supported", [("0.9.0", False), ("1.0.0", True), ("1.0.1", True)]
)
@pytest.mark.parametrize("archive", [False, True])
def test_support_version_is_read_from_actual_chart(
    chart, tmp_path, version, supported, archive
):
    metadata = {"version": version, "appVersion": "999.0.0"}
    path = write_chart_metadata(chart, tmp_path, metadata, archive)
    assert proxy.chart_supports_split(path) is supported


@pytest.mark.parametrize("archive", [False, True])
@pytest.mark.parametrize(
    "minimum,agent_version,eligible",
    [
        (None, "999.0.0", False),
        ("", "999.0.0", False),
        ("2.0.0", "1.99.0", False),
        ("2.0.0", "2.0.0", True),
        ("2.0.0", "2.0.1", True),
        ("2.0.0", "2.0.0-preview", False),
        ("2.0.0", "999.0.0-dev", False),
        ("2.0.0", "latest", False),
        ("2.0.0", None, False),
        ("2.0.0", 2.0, False),
    ],
)
def test_split_activation_requires_supported_chart_version(
    chart,
    tmp_path,
    api,
    monkeypatch,
    minimum,
    agent_version,
    eligible,
    archive,
):
    monkeypatch.setattr(
        proxy.consts, "Min_Agent_Version_For_Split_Proxy_Secrets", minimum
    )
    metadata = {
        "appVersion": "999.0.0",
    }
    if agent_version is not None:
        metadata["version"] = agent_version
    path = write_chart_metadata(chart, tmp_path, metadata, archive)
    saved = existing("disabled")
    saved["systemDefaultValues.azureArcAgents.version"] = "999.0.0"
    result = proxy.prepare_helm_values(
        path,
        {"systemDefaultValues.azureArcAgents.version": "999.0.0"},
        saved,
        proxy_urls={"global.httpProxy": HTTP, "global.httpsProxy": HTTPS},
    )
    assert result["global.proxyUrlsExternallyManaged"] is eligible
    assert proxy.chart_supports_split(path) is eligible
    if eligible:
        api.create_namespaced_secret.assert_called_once()
        assert all(result[key] == "" for key in proxy.URL_KEYS)
    else:
        api.create_namespaced_secret.assert_not_called()
        assert result["global.httpProxy"] == HTTP.replace(",", r"\,").replace(
            "/", r"\/"
        )
    api.read_namespaced_secret.assert_not_called()


@pytest.mark.parametrize("minimum", [None, "99.0.0", "invalid-threshold"])
def test_unsupported_boundary_blocks_existing_split_upgrade_without_mutation(
    chart, api, monkeypatch, minimum
):
    monkeypatch.setattr(
        proxy.consts, "Min_Agent_Version_For_Split_Proxy_Secrets", minimum
    )
    saved = existing("split")
    before = copy.deepcopy(saved)
    error = CLIInternalError if minimum == "invalid-threshold" else ValidationError
    with pytest.raises(error):
        proxy.prepare_helm_values(
            chart,
            {"global.httpProxy": "http://stale-dataplane.example"},
            saved,
            proxy_settings_changed=False,
        )
    assert saved == before
    assert api.mock_calls == []


def test_invalid_activation_threshold_is_reported(chart, api, monkeypatch):
    monkeypatch.setattr(
        proxy.consts, "Min_Agent_Version_For_Split_Proxy_Secrets", "invalid-threshold"
    )
    with pytest.raises(CLIInternalError, match="configured minimum agent version"):
        proxy.prepare_helm_values(chart, {}, {}, proxy_urls={"global.httpProxy": HTTP})
    assert api.mock_calls == []


@pytest.mark.parametrize("archive", [False, True])
@pytest.mark.parametrize("gateway", [False, True])
@pytest.mark.parametrize(
    "version,supported", [("0.9.0", False), ("1.0.0", True), ("1.0.1", True)]
)
def test_split_upgrade_uses_permanent_version_boundary(
    chart, tmp_path, api, archive, gateway, version, supported
):
    path = write_chart_metadata(chart, tmp_path, {"version": version}, archive)
    saved = existing("split", gateway=gateway)
    before = copy.deepcopy(saved)
    if supported:
        assert (
            proxy.prepare_helm_values(
                path,
                {"global.httpProxy": "http://stale.example"},
                saved,
                proxy_settings_changed=False,
            )
            == {}
        )
    else:
        with pytest.raises(ValidationError, match="cannot preserve"):
            proxy.prepare_helm_values(path, {}, saved, proxy_settings_changed=False)
    assert saved == before
    assert api.mock_calls == []


@pytest.mark.parametrize("mode", ["disabled", "legacy", "split"])
@pytest.mark.parametrize("action", ["set", "disable", "upgrade", "bypass"])
@pytest.mark.parametrize("capable", [False, True])
def test_proxy_operations_and_upgrade_preservation(chart, api, mode, action, capable):
    if not capable:
        (Path(chart) / "Chart.yaml").write_text("name: agents\n")
    saved = existing(mode)
    before = copy.deepcopy(saved)
    incoming = {
        "global.httpProxy": "http://stale-dp.example",
        "global.isProxyEnabled": True,
        "global.noProxy": "requested.internal",
        "unrelated": "retained",
    }
    arguments = {
        "proxy_urls": {"global.httpProxy": HTTP, "global.httpsProxy": HTTPS}
        if action == "set"
        else None,
        "disable_proxy": action == "disable",
        "proxy_settings_changed": action != "upgrade",
    }
    if mode == "split" and action in ("upgrade", "bypass") and not capable:
        with pytest.raises(ValidationError, match="cannot preserve"):
            proxy.prepare_helm_values(chart, incoming, saved, **arguments)
        api.create_namespaced_secret.assert_not_called()
        return
    result = proxy.prepare_helm_values(chart, incoming, saved, **arguments)
    assert saved == before
    assert result["unrelated"] == "retained"
    if action == "set":
        assert result["global.isProxyEnabled"] is True
        assert result["global.proxyUrlsExternallyManaged"] is capable
        if capable:
            assert all(result[key] == "" for key in proxy.URL_KEYS)
            assert "synthetic-password" not in json.dumps(result)
            secret = api.create_namespaced_secret.call_args.args[1]
            assert base64.b64decode(secret.data["HTTP_PROXY"]).decode() == HTTP
            assert secret.metadata.annotations == {proxy.OWNER: proxy.LAYOUT}
            assert not secret.metadata.owner_references
        else:
            assert result["global.httpProxy"] == HTTP.replace(",", r"\,").replace(
                "/", r"\/"
            )
            api.create_namespaced_secret.assert_not_called()
    elif action == "disable":
        assert result["global.isProxyEnabled"] is False
        assert all(result[key] == "" for key in proxy.URL_KEYS)
        api.create_namespaced_secret.assert_not_called()
    else:
        assert not any(key in result for key in (*proxy.URL_KEYS, *proxy.MODE_KEYS))
        assert ("global.noProxy" in result) == (action == "bypass")
        api.create_namespaced_secret.assert_not_called()
        api.read_namespaced_secret.assert_not_called()


def test_explicit_partial_update_uses_active_legacy_values_not_stale_external_secret(
    chart, api
):
    result = proxy.prepare_helm_values(
        chart,
        {},
        existing("legacy"),
        proxy_urls={"global.httpProxy": "http://new.example:8080"},
    )
    api.read_namespaced_secret.assert_not_called()
    secret = api.create_namespaced_secret.call_args.args[1]
    assert base64.b64decode(secret.data["HTTPS_PROXY"]).decode() == HTTPS
    assert (
        base64.b64decode(secret.data["HTTP_PROXY"]).decode()
        == "http://new.example:8080"
    )
    assert result["global.proxySecretRevision"] != "old-revision"


def test_reenable_replaces_complete_secret_without_resurrecting_old_protocol(
    chart, api
):
    api.create_namespaced_secret.side_effect = ApiException(status=409)
    proxy.prepare_helm_values(
        chart,
        {},
        existing("disabled"),
        proxy_urls={"global.httpsProxy": HTTPS},
    )
    secret = api.replace_namespaced_secret.call_args.args[2]
    assert secret.data == {"HTTPS_PROXY": base64.b64encode(HTTPS.encode()).decode()}
    assert secret.metadata.resource_version == "1"


@pytest.mark.parametrize("mode", ["disabled", "legacy", "split"])
@pytest.mark.parametrize("protocols", [("http",), ("https",), ("http", "https")])
def test_gateway_url_updates_only_write_prefixed_external_upstream_secret(
    chart, api, mode, protocols
):
    router = "http://gateway-router.azure-arc.svc:8080"
    saved = existing(mode, gateway=True)
    saved["global.httpsProxyConfigured"] = True
    before = copy.deepcopy(saved)
    api.create_namespaced_secret.side_effect = ApiException(status=409)
    api.read_namespaced_secret.return_value.metadata.name = "upstream-proxy-url-config"
    api.read_namespaced_secret.return_value.metadata.namespace = "azure-arc"
    api.read_namespaced_secret.return_value.data = {
        "ARC_GATEWAY_HTTP_PROXY": base64.b64encode(HTTP.encode()).decode(),
        "ARC_GATEWAY_HTTPS_PROXY": base64.b64encode(HTTPS.encode()).decode(),
        "HTTP_PROXY": base64.b64encode(router.encode()).decode(),
        "HTTPS_PROXY": base64.b64encode(router.encode()).decode(),
    }
    urls = {
        f"global.{protocol}Proxy": f"http://new:synthetic-password@{protocol}.customer.example:8080"
        for protocol in protocols
    }
    result = proxy.prepare_helm_values(
        chart,
        {
            "global.httpProxy": router,
            "global.httpsProxy": router,
            "systemDefaultValues.arcProxy.endpoint": router,
            "global.noProxy": "requested.internal",
        },
        saved,
        proxy_urls=urls,
    )
    expected = (
        {"global.httpProxy": HTTP, "global.httpsProxy": HTTPS}
        if mode != "disabled"
        else {}
    )
    expected.update(urls)
    secret = api.replace_namespaced_secret.call_args.args[2]
    api.create_namespaced_secret.assert_called_once()
    assert api.create_namespaced_secret.call_args.args[0] == "azure-arc"
    assert api.create_namespaced_secret.call_args.args[1].metadata.name == (
        "upstream-proxy-url-config"
    )
    assert all(
        call.args == ("upstream-proxy-url-config", "azure-arc")
        for call in api.read_namespaced_secret.call_args_list
    )
    api.replace_namespaced_secret.assert_called_once_with(
        "upstream-proxy-url-config", "azure-arc", secret
    )
    assert secret.data == {
        env: base64.b64encode(expected[key].encode()).decode()
        for key, env in (
            ("global.httpProxy", "ARC_GATEWAY_HTTP_PROXY"),
            ("global.httpsProxy", "ARC_GATEWAY_HTTPS_PROXY"),
        )
        if key in expected
    }
    assert secret.metadata.resource_version == "1"
    assert result["systemDefaultValues.arcProxy.endpoint"] == router
    assert result["global.noProxy"] == "requested.internal"
    assert result["global.httpProxyConfigured"] == ("global.httpProxy" in expected)
    assert result["global.httpsProxyConfigured"] == ("global.httpsProxy" in expected)
    assert result["global.proxyUrlsExternallyManaged"] is True
    assert all(result[key] == "" for key in proxy.URL_KEYS)
    assert "synthetic-password" not in json.dumps(result)
    assert saved == before
    assert {call[0] for call in api.mock_calls} == {
        "create_namespaced_secret",
        "read_namespaced_secret",
        "replace_namespaced_secret",
    }


@pytest.mark.parametrize("mode", ["disabled", "legacy", "split"])
@pytest.mark.parametrize("operation", ["disable", "upgrade", "bypass"])
def test_gateway_non_url_operations_do_not_reconcile_proxy_secrets(
    chart, api, mode, operation
):
    router = "http://gateway-router.azure-arc.svc:8080"
    saved = existing(mode, gateway=True)
    before = copy.deepcopy(saved)
    result = proxy.prepare_helm_values(
        chart,
        {
            "global.httpProxy": "http://stale-dataplane.example:8080",
            "systemDefaultValues.arcProxy.endpoint": router,
            "global.noProxy": "requested.internal",
        },
        saved,
        disable_proxy=operation == "disable",
        proxy_settings_changed=operation != "upgrade",
    )
    assert api.mock_calls == []
    assert saved == before
    assert result["systemDefaultValues.arcProxy.endpoint"] == router
    if operation == "disable":
        assert result["global.isProxyEnabled"] is False
        assert all(result[key] == "" for key in proxy.URL_KEYS)
    else:
        assert not any(key in result for key in (*proxy.URL_KEYS, *proxy.MODE_KEYS))
    assert ("global.noProxy" in result) == (operation != "upgrade")


@pytest.mark.parametrize("gateway", [False, True])
@pytest.mark.parametrize("protocols", [("http",), ("https",), ("http", "https")])
def test_explicit_gateway_routing_change_copies_active_urls_without_migrating_mode(
    chart, api, gateway, protocols
):
    saved = existing("split", gateway=gateway)
    saved["global.httpProxyConfigured"] = "http" in protocols
    saved["global.httpsProxyConfigured"] = "https" in protocols
    before = copy.deepcopy(saved)
    prefix = "ARC_GATEWAY_" if gateway else ""
    api.read_namespaced_secret.return_value.data = {
        prefix + protocol.upper() + "_PROXY": base64.b64encode(
            (HTTP if protocol == "http" else HTTPS).encode()
        ).decode()
        for protocol in protocols
    }
    result = proxy.prepare_helm_values(
        chart,
        {"systemDefaultValues.arcProxy.enabled": not gateway},
        saved,
        proxy_settings_changed=False,
    )
    api.read_namespaced_secret.assert_called_once_with(
        "upstream-proxy-url-config" if gateway else "proxy-url-config",
        "azure-arc",
    )
    secret = api.create_namespaced_secret.call_args.args[1]
    assert secret.metadata.name == (
        "proxy-url-config" if gateway else "upstream-proxy-url-config"
    )
    target_prefix = "" if gateway else "ARC_GATEWAY_"
    assert secret.data == {
        target_prefix + protocol.upper() + "_PROXY": base64.b64encode(
            (HTTP if protocol == "http" else HTTPS).encode()
        ).decode()
        for protocol in protocols
    }
    api.create_namespaced_secret.assert_called_once_with("azure-arc", secret)
    api.replace_namespaced_secret.assert_not_called()
    assert saved == before
    assert result["global.proxySecretRevision"] != "old-revision"
    assert not any(key in result for key in proxy.URL_KEYS)


@pytest.mark.parametrize("status", [403, 500])
def test_secret_failures_do_not_echo_api_response_credentials(chart, api, status):
    api.create_namespaced_secret.side_effect = ApiException(status=status, reason=HTTP)
    with pytest.raises(CLIInternalError) as raised:
        proxy.prepare_helm_values(chart, {}, {}, proxy_urls={"global.httpProxy": HTTP})
    assert str(status) in str(raised.value)
    assert "synthetic-password" not in str(raised.value)


def test_existing_secret_from_another_owner_is_not_adopted(chart, api):
    api.create_namespaced_secret.side_effect = ApiException(status=409)
    api.read_namespaced_secret.return_value.metadata.annotations = {}
    with pytest.raises(ValidationError, match="not externally owned"):
        proxy.prepare_helm_values(chart, {}, {}, proxy_urls={"global.httpProxy": HTTP})
    api.replace_namespaced_secret.assert_not_called()


def test_host_only_legacy_proxy_syntax_preserves_authentication(chart, api):
    value = "user:synthetic-password@proxy.example:8080"
    result = proxy.prepare_helm_values(
        chart, {}, {}, proxy_urls={"global.httpProxy": value}
    )
    assert result["global.proxyAuthenticationEnabled"] is True
    secret = api.create_namespaced_secret.call_args.args[1]
    assert base64.b64decode(secret.data["HTTP_PROXY"]).decode() == value


def test_missing_active_protocol_is_reported_instead_of_silently_removed(chart, api):
    api.read_namespaced_secret.return_value.data = {}
    with pytest.raises(ValidationError, match="missing a configured protocol"):
        proxy.prepare_helm_values(
            chart,
            {},
            existing("split"),
            proxy_urls={"global.httpsProxy": HTTPS},
        )
    api.create_namespaced_secret.assert_not_called()


def test_replacing_only_active_protocol_does_not_require_reading_missing_secret(
    chart, api
):
    api.read_namespaced_secret.side_effect = ApiException(status=404)
    proxy.prepare_helm_values(
        chart,
        {},
        existing("split"),
        proxy_urls={"global.httpProxy": HTTP},
    )
    api.read_namespaced_secret.assert_not_called()
    secret = api.create_namespaced_secret.call_args.args[1]
    assert set(secret.data) == {"HTTP_PROXY"}


def test_partial_repair_requires_only_the_protocol_being_preserved(chart, api):
    saved = existing("split")
    saved["global.httpsProxyConfigured"] = True
    api.read_namespaced_secret.return_value.data = {
        "HTTPS_PROXY": base64.b64encode(HTTPS.encode()).decode(),
    }
    proxy.prepare_helm_values(
        chart,
        {},
        saved,
        proxy_urls={"global.httpProxy": HTTP},
    )
    secret = api.create_namespaced_secret.call_args.args[1]
    assert base64.b64decode(secret.data["HTTP_PROXY"]).decode() == HTTP
    assert base64.b64decode(secret.data["HTTPS_PROXY"]).decode() == HTTPS


@pytest.mark.parametrize("gateway", [False, True])
def test_helm_update_removes_inherited_urls_from_resulting_inputs(
    chart, api, tmp_path, monkeypatch, gateway
):
    azure = tmp_path / ".azure"
    azure.mkdir()
    monkeypatch.setattr(utils.os.path, "expanduser", lambda _: str(tmp_path))
    saved = {
        "global": {"isProxyEnabled": True, "httpProxy": HTTP, "httpsProxy": HTTPS},
        "systemDefaultValues": {
            "arcProxy": {
                "enabled": gateway,
                "endpoint": "http://arc-proxy.azure-arc.svc:7832",
            }
        },
        "unrelated": {"setting": "retained"},
    }
    commands = []

    def popen(command, **kwargs):
        commands.append(command)
        if command[1] == "get":
            json.dump(saved, kwargs["stdout"])
        else:
            serialized = (azure / "userValues.txt").read_text()
            assert "synthetic-password" not in serialized
            sanitized = yaml.safe_load(serialized)
            assert sanitized["unrelated"] == {"setting": "retained"}
            assert sanitized["systemDefaultValues"] == saved["systemDefaultValues"]
        process = MagicMock(returncode=0)
        process.communicate.return_value = (b"", b"")
        return process

    monkeypatch.setattr(utils, "Popen", popen)
    utils.helm_update_agent(
        "helm",
        None,
        None,
        {"global.httpProxy": HTTP},
        None,
        "cluster",
        "azure-arc-release",
        chart,
        proxy_urls={"global.httpProxy": "http://new.example"},
    )
    command = commands[-1]
    sets = [command[i + 1] for i, value in enumerate(command) if value == "--set"]
    assert "global.httpProxy=" in sets
    assert "global.httpsProxy=" in sets
    assert not any("synthetic-password" in value for value in command)
    secret = api.create_namespaced_secret.call_args.args[1]
    assert secret.metadata.name == (
        "upstream-proxy-url-config" if gateway else "proxy-url-config"
    )
    prefix = "ARC_GATEWAY_" if gateway else ""
    assert set(secret.data) == {prefix + "HTTP_PROXY", prefix + "HTTPS_PROXY"}
    assert not (azure / "userValues.txt").exists()
