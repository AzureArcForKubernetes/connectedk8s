"""CLI/chart contract tests; live mode requires an explicitly supplied kind kubeconfig."""

import base64
import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from kubernetes import client, config
from kubernetes.client.rest import ApiException

from azext_connectedk8s import _proxyutils as proxy
from azext_connectedk8s import _utils as utils

IMAGE = "docker.io/library/python:3.12-alpine"
PROXY_SERVER = """
import base64
import http.client
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if self.server.server_port == 8080:
            auth = self.headers.get("Proxy-Authorization", "")
            if not auth.startswith("Basic "):
                self.send_error(407)
                return
            username, password = base64.b64decode(auth[6:]).decode().split(":", 1)
            if password != "synthetic-password":
                self.send_error(407)
                return
            connection = http.client.HTTPConnection("127.0.0.1", 8081, timeout=5)
            try:
                connection.request("GET", "/", headers={"X-Proxy-Identity": username})
                response = connection.getresponse()
                body = response.read()
                self.send_response(response.status)
            finally:
                connection.close()
        else:
            body = self.headers.get("X-Proxy-Identity", "direct").encode()
            self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

proxy = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)
threading.Thread(target=proxy.serve_forever, daemon=True).start()
ThreadingHTTPServer(("0.0.0.0", 8081), Handler).serve_forever()
"""
POST_RENDERER = """#!{python}
import sys
import yaml

documents = list(yaml.safe_load_all(sys.stdin))
selected = {consumer!r}
for doc in documents:
    if not doc:
        continue
    kind, name = doc["kind"], doc["metadata"]["name"]
    if kind == "Secret" and name in ("proxy-config", "upstream-proxy-config", "proxy-cert"):
        print(yaml.safe_dump(doc) + "---")
    elif kind == "ConfigMap" and name == "proxy-test-values":
        print(yaml.safe_dump(doc) + "---")
    elif kind == "Deployment" and name == selected:
        template = doc["spec"]["template"]
        original = template["spec"]["containers"][0]
        container = {{
            "name": "probe", "image": {image!r},
            "command": ["python3", "-c", "import time; time.sleep(3600)"],
            "envFrom": [item for item in original.get("envFrom") or [] if "secretRef" in item],
            "env": [item for item in original.get("env") or []
                    if item["name"].endswith(("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"))],
        }}
        probe = {{
            "apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {{"name": "proxy-env-probe", "namespace": "azure-arc"}},
            "spec": {{
                "replicas": 1, "selector": {{"matchLabels": {{"app": "proxy-env-probe"}}}},
                "template": {{
                    "metadata": {{
                        "labels": {{"app": "proxy-env-probe"}},
                        "annotations": template["metadata"].get("annotations") or {{}},
                    }},
                    "spec": {{
                        "automountServiceAccountToken": False,
                        "terminationGracePeriodSeconds": 0,
                        "hostAliases": {host_aliases!r},
                        "containers": [container],
                    }},
                }},
            }},
        }}
        print(yaml.safe_dump(probe) + "---")
"""


@pytest.fixture
def agent_chart(tmp_path, monkeypatch):
    source = os.environ.get("CONNECTEDK8S_AGENT_CHART")
    if not source:
        pytest.skip("Set CONNECTEDK8S_AGENT_CHART to the split-capable agent chart.")
    source = Path(source).resolve(strict=True)
    monkeypatch.setattr(
        proxy.consts, "Test_Chart_Version_For_Split_Proxy_Secrets", None
    )
    monkeypatch.setattr(
        proxy.consts, "Min_Agent_Version_For_Split_Proxy_Secrets", "0.0.0"
    )
    assert proxy.chart_supports_split(str(source))
    target = tmp_path / "agents"
    shutil.copytree(source, target)
    (target / "templates" / "proxy-test-values.yaml").write_text(
        "apiVersion: v1\nkind: ConfigMap\nmetadata:\n"
        "  name: proxy-test-values\n  namespace: azure-arc\n"
        "data:\n  values: {{ toJson .Values | quote }}\n"
    )
    return target


class MemorySecrets:
    def __init__(self):
        self.secrets = {}

    def create_namespaced_secret(self, namespace, body):
        assert namespace == "azure-arc"
        name = body.metadata.name
        if name in self.secrets:
            raise ApiException(status=409)
        body = copy.deepcopy(body)
        body.metadata.resource_version = "1"
        self.secrets[name] = body

    def read_namespaced_secret(self, name, namespace):
        assert namespace == "azure-arc"
        if name not in self.secrets:
            raise ApiException(status=404)
        return copy.deepcopy(self.secrets[name])

    def replace_namespaced_secret(self, name, namespace, body):
        current = self.read_namespaced_secret(name, namespace)
        assert body.metadata.resource_version == current.metadata.resource_version
        body = copy.deepcopy(body)
        body.metadata.resource_version = str(int(current.metadata.resource_version) + 1)
        self.secrets[name] = body


class ProxyRelease:
    def __init__(self, chart, directory, gateway, kubeconfig):
        self.chart = str(chart)
        self.directory = directory
        self.gateway = gateway
        self.kubeconfig = kubeconfig
        self.values = {}
        self.documents = {}
        self.commands = []
        self.post_renderer = directory / "post-renderer"
        self.configure_probe()

    def configure_probe(self, address=None):
        aliases = (
            [
                {
                    "ip": address,
                    "hostnames": [
                        f"{name}.proxy.test" for name in ("a", "b", "c", "d", "origin")
                    ],
                }
            ]
            if address
            else []
        )
        self.post_renderer.write_text(
            POST_RENDERER.format(
                python=sys.executable,
                consumer="arc-proxy" if self.gateway else "config-agent",
                image=IMAGE,
                host_aliases=aliases,
            )
        )
        self.post_renderer.chmod(0o700)

    def run(self, *args):
        result = subprocess.run(
            args, check=False, text=True, capture_output=True, timeout=180
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    def helm(self, *args):
        command = ["helm", *args, "--namespace", "azure-arc-release"]
        if self.kubeconfig:
            command.extend(["--kubeconfig", self.kubeconfig])
        return self.run(*command)

    def popen(self, command, **kwargs):
        self.commands.append(command)
        if command[1] == "get":
            if self.kubeconfig:
                return subprocess.Popen(command, **kwargs)
            json.dump(self.values, kwargs["stdout"])
            process = MagicMock(returncode=0)
            process.communicate.return_value = (b"", b"")
            return process
        assert command[1] == "upgrade"
        if self.kubeconfig:
            return subprocess.Popen(
                [*command, "--post-renderer", str(self.post_renderer)], **kwargs
            )
        command = list(command)
        command[1] = "template"
        command.remove("--wait")
        index = command.index("--output")
        del command[index : index + 2]
        output = self.run(*command)
        self.documents = {
            (doc["kind"], doc["metadata"]["name"]): doc
            for doc in yaml.safe_load_all(output)
            if doc
        }
        self.values = json.loads(
            self.documents[("ConfigMap", "proxy-test-values")]["data"]["values"]
        )
        process = MagicMock(returncode=0)
        process.communicate.return_value = (output.encode(), b"")
        return process

    def upgrade(self, overrides):
        path = self.directory / "previous.yaml"
        path.write_text(yaml.safe_dump(self.values))
        arguments = utils.parse_helm_values(
            overrides,
            [
                "helm",
                "upgrade",
                "azure-arc",
                self.chart,
                "--namespace",
                "azure-arc-release",
                "-f",
                str(path),
                "--wait",
                "--output",
                "json",
            ],
        )
        if self.kubeconfig:
            arguments.extend(["--kubeconfig", self.kubeconfig])
        process = self.popen(arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _, error = process.communicate()
        assert process.returncode == 0, error.decode()
        self.refresh()

    def update(self, *, urls=None, disable=False, unrelated=False):
        overrides = {
            "global.httpProxy": "http://stale-dataplane.example:8080",
            "global.isProxyEnabled": True,
            "global.noProxy": "stale-dataplane.internal"
            if unrelated
            else "customer.internal",
        }
        utils.helm_update_agent(
            "helm",
            self.kubeconfig,
            None,
            overrides,
            None,
            "cluster",
            "azure-arc-release",
            self.chart,
            proxy_urls=urls,
            disable_proxy=disable,
            proxy_settings_changed=not unrelated,
        )
        self.refresh()

    def refresh(self):
        if self.kubeconfig:
            self.values = yaml.safe_load(
                self.helm("get", "values", "azure-arc", "-o", "yaml")
            )
            self.documents = {
                (doc["kind"], doc["metadata"]["name"]): doc
                for doc in yaml.safe_load_all(self.helm("get", "manifest", "azure-arc"))
                if doc
            }

    def environment(self, api):
        if self.kubeconfig:
            self.run(
                "kubectl",
                "--kubeconfig",
                self.kubeconfig,
                "-n",
                "azure-arc",
                "rollout",
                "status",
                "deployment/proxy-env-probe",
                "--timeout=120s",
            )
            result = json.loads(
                self.run(
                    "kubectl",
                    "--kubeconfig",
                    self.kubeconfig,
                    "-n",
                    "azure-arc",
                    "exec",
                    "deployment/proxy-env-probe",
                    "--",
                    "python3",
                    "-c",
                    "import json, os, urllib.request; "
                    f"prefix = {'ARC_GATEWAY_' if self.gateway else ''!r}; "
                    "url = os.environ.get(prefix + 'HTTP_PROXY') or "
                    "os.environ.get(prefix + 'HTTPS_PROXY') or ''; "
                    "opener = urllib.request.build_opener("
                    "urllib.request.ProxyHandler({'http': url} if url else {})); "
                    "response = opener.open('http://origin.proxy.test:8081/', timeout=10); "
                    "print(json.dumps({'route': response.read().decode(), 'environment': "
                    "{k: v for k, v in os.environ.items() "
                    "if k.endswith(('HTTP_PROXY', 'HTTPS_PROXY', 'NO_PROXY'))}}))",
                )
            )
            self.route = result["route"]
            return result["environment"]
        return self.rendered_environment(
            api, "arc-proxy" if self.gateway else "config-agent"
        )

    def rendered_environment(self, api, deployment, container_name=None):
        containers = self.documents[("Deployment", deployment)]["spec"]["template"][
            "spec"
        ]["containers"]
        container = (
            next(item for item in containers if item["name"] == container_name)
            if container_name
            else containers[0]
        )
        environment = {}
        for entry in container.get("envFrom") or []:
            if "secretRef" not in entry:
                continue
            name = entry["secretRef"]["name"]
            if name.endswith("url-config"):
                data = api.read_namespaced_secret(name, "azure-arc").data
            else:
                data = self.documents[("Secret", name)]["data"]
            environment.update(
                {key: base64.b64decode(value).decode() for key, value in data.items()}
            )
        return environment


@pytest.fixture(params=("render", "live"))
def release(request, agent_chart, tmp_path, gateway):
    kubeconfig = None
    api = MemorySecrets()
    if request.param == "live":
        kubeconfig = os.environ.get("PROXY_TEST_KUBECONFIG")
        if not kubeconfig:
            pytest.skip("Set PROXY_TEST_KUBECONFIG to a disposable kind cluster.")
        kubeconfig = str(Path(kubeconfig).resolve(strict=True))
        contexts, active = config.list_kube_config_contexts(config_file=kubeconfig)
        assert contexts and active["name"].startswith("kind-proxy-compat-")
        configuration = client.Configuration()
        config.load_kube_config(
            config_file=kubeconfig, client_configuration=configuration
        )
        api = client.CoreV1Api(client.ApiClient(configuration))
    state = ProxyRelease(agent_chart, tmp_path, gateway, kubeconfig)
    if kubeconfig:
        created = []
        try:
            for namespace in ("azure-arc", "azure-arc-release"):
                api.create_namespace(
                    client.V1Namespace(metadata=client.V1ObjectMeta(name=namespace))
                )
                created.append(namespace)
            service = api.create_namespaced_service(
                "azure-arc",
                {
                    "apiVersion": "v1",
                    "kind": "Service",
                    "metadata": {"name": "proxy-origin"},
                    "spec": {
                        "selector": {"app": "proxy-origin"},
                        "ports": [
                            {"name": "proxy", "port": 8080},
                            {"name": "origin", "port": 8081},
                        ],
                    },
                },
            )
            state.configure_probe(service.spec.cluster_ip)
            api.create_namespaced_pod(
                "azure-arc",
                {
                    "apiVersion": "v1",
                    "kind": "Pod",
                    "metadata": {
                        "name": "proxy-origin",
                        "labels": {"app": "proxy-origin"},
                    },
                    "spec": {
                        "automountServiceAccountToken": False,
                        "terminationGracePeriodSeconds": 0,
                        "containers": [
                            {
                                "name": "server",
                                "image": IMAGE,
                                "command": ["python3", "-c", PROXY_SERVER],
                                "readinessProbe": {
                                    "tcpSocket": {"port": 8081},
                                    "periodSeconds": 1,
                                },
                            }
                        ],
                    },
                },
            )
            state.run(
                "kubectl",
                "--kubeconfig",
                kubeconfig,
                "-n",
                "azure-arc",
                "wait",
                "pod/proxy-origin",
                "--for=condition=Ready",
                "--timeout=120s",
            )
            yield state, api
        finally:
            for namespace in reversed(created):
                state.run(
                    "kubectl",
                    "--kubeconfig",
                    kubeconfig,
                    "delete",
                    "namespace",
                    namespace,
                    "--wait=true",
                    "--timeout=120s",
                )
            api.api_client.close()
    else:
        yield state, api


@pytest.mark.parametrize("gateway", (False, True))
@pytest.mark.parametrize("protocols", (("http",), ("https",), ("http", "https")))
def test_last_explicit_proxy_operation_survives_mixed_client_updates(
    release, gateway, protocols, tmp_path, monkeypatch
):
    state, api = release
    monkeypatch.setattr(proxy.kube_client, "CoreV1Api", lambda: api)
    monkeypatch.setattr(utils, "Popen", state.popen)
    original_expanduser = os.path.expanduser
    monkeypatch.setattr(
        utils.os.path,
        "expanduser",
        lambda value: str(tmp_path) if value == "~" else original_expanduser(value),
    )
    (tmp_path / ".azure").mkdir()
    state.values = {
        "global": {"isProxyEnabled": False, "noProxy": "customer.internal"},
        "systemDefaultValues": {"arcProxy": {"enabled": gateway}},
    }
    if state.kubeconfig:
        initial = tmp_path / "initial.yaml"
        initial.write_text(yaml.safe_dump(state.values))
        state.helm(
            "install",
            "azure-arc",
            state.chart,
            "-f",
            str(initial),
            "--post-renderer",
            str(state.post_renderer),
            "--wait",
            "--timeout",
            "120s",
        )
        state.refresh()
    prefix = "ARC_GATEWAY_" if gateway else ""
    external = "upstream-proxy-url-config" if gateway else "proxy-url-config"
    previous_external = None
    for action, identity in (
        ("new", "a"),
        ("old", "b"),
        ("old-upgrade", "b"),
        ("new-upgrade", "b"),
        ("new", "c"),
        ("old-disable", None),
        ("old-upgrade", None),
        ("new-upgrade", None),
        ("new", "d"),
        ("new-upgrade", "d"),
    ):
        active_protocols = protocols[:1] if identity == "d" else protocols
        urls = (
            {
                f"global.{protocol}Proxy": f"http://{identity}:synthetic-password@{identity}.proxy.test:8080/a,b"
                for protocol in active_protocols
            }
            if identity
            else {}
        )
        before = copy.deepcopy(state.values)
        if action == "new":
            state.update(urls=urls)
        elif action == "old":
            overrides = {"global.isProxyEnabled": True}
            overrides.update(
                {
                    key: value.replace(",", r"\,").replace("/", r"\/")
                    for key, value in urls.items()
                }
            )
            state.upgrade(overrides)
        elif action == "old-disable":
            state.upgrade({"global.isProxyEnabled": False})
        elif action == "old-upgrade":
            state.upgrade({})
        else:
            state.update(unrelated=True)
        if action.endswith("upgrade"):
            assert state.values == before
        environment = state.environment(api)
        expected = (
            {
                prefix + protocol.upper() + "_PROXY": urls[f"global.{protocol}Proxy"]
                for protocol in active_protocols
            }
            if identity
            else {}
        )
        assert {
            key: value
            for key, value in environment.items()
            if key in (prefix + "HTTP_PROXY", prefix + "HTTPS_PROXY")
        } == expected, (action, identity)
        if state.kubeconfig:
            assert state.route == (identity or "direct"), (action, identity)
        saved = utils.flatten(state.values)
        mode = (
            "split"
            if identity in ("a", "c", "d")
            else "legacy"
            if identity
            else "disabled"
        )
        assert proxy.uses_external_urls(saved) == (mode == "split")
        managed_name = "upstream-proxy-config" if gateway else "proxy-config"
        managed = state.documents.get(("Secret", managed_name), {}).get("data") or {}
        if state.kubeconfig:
            if mode == "disabled":
                with pytest.raises(ApiException) as missing:
                    api.read_namespaced_secret(managed_name, "azure-arc")
                assert missing.value.status == 404
            else:
                managed = (
                    api.read_namespaced_secret(managed_name, "azure-arc").data or {}
                )
        assert {
            key: base64.b64decode(value).decode()
            for key, value in managed.items()
            if key in (prefix + "HTTP_PROXY", prefix + "HTTPS_PROXY")
        } == (expected if mode == "legacy" else {})
        secret = api.read_namespaced_secret(external, "azure-arc")
        if action == "new":
            assert secret.data == {
                prefix + protocol.upper() + "_PROXY": base64.b64encode(
                    urls[f"global.{protocol}Proxy"].encode()
                ).decode()
                for protocol in active_protocols
            }
            assert all(not saved.get(key) for key in proxy.URL_KEYS)
            assert "synthetic-password" not in json.dumps(state.values)
            assert "synthetic-password" not in json.dumps(
                list(state.documents.values())
            )
            latest = state.commands[-1]
            assert all(f"{key}=" in latest for key in proxy.URL_KEYS)
        else:
            assert secret.data == previous_external
        previous_external = copy.deepcopy(secret.data)
        if identity:
            assert "customer.internal" in environment[prefix + "NO_PROXY"]
        if gateway:
            router = {
                key: base64.b64decode(value).decode()
                for key, value in state.documents[("Secret", "proxy-config")][
                    "data"
                ].items()
            }
            assert router == {
                "HTTP_PROXY": "http://arc-proxy.azure-arc.svc:7832",
                "HTTPS_PROXY": "http://arc-proxy.azure-arc.svc:7832",
                "NO_PROXY": router["NO_PROXY"],
            }
            assert "gateway-router" in router["NO_PROXY"].split(",")
            upstream = (
                {**expected, "ARC_GATEWAY_NO_PROXY": "customer.internal"}
                if identity
                else {}
            )
            assert environment == upstream, (action, identity)
            if not state.kubeconfig:
                for deployment, container_name in (
                    ("config-agent", "config-agent"),
                    ("extension-manager", "manager"),
                    ("arc-proxy", "fluent-bit"),
                    ("clusteridentityoperator", "manager"),
                ):
                    actual = state.rendered_environment(api, deployment, container_name)
                    assert actual == (
                        {**router, **upstream}
                        if deployment == "clusteridentityoperator"
                        else router
                    ), (action, identity, deployment, container_name)
