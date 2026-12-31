# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------
from __future__ import annotations

import base64
import binascii
import tarfile
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from azure.cli.core.azclierror import CLIInternalError, ValidationError
from kubernetes import client as kube_client
from kubernetes.client.rest import ApiException
from packaging.version import InvalidVersion, Version

import azext_connectedk8s._constants as consts

LAYOUT = "split-urls-v1"
OWNER = "azure-arc/externally-managed-proxy-urls"
URL_KEYS = ("global.httpProxy", "global.httpsProxy")
MODE_KEYS = (
    "global.isProxyEnabled",
    "global.proxyUrlsExternallyManaged",
    "global.httpProxyConfigured",
    "global.httpsProxyConfigured",
    "global.proxyAuthenticationEnabled",
    "global.proxySecretRevision",
)
BYPASS_KEYS = (
    "global.noProxy",
    "global.proxyCert",
    "global.isCustomCert",
    consts.Proxy_Bypass_Arc_Helm_Value,
)


def enabled(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.lower() == "true")


def uses_external_urls(values: dict[str, Any]) -> bool:
    return (
        enabled(values.get("global.isProxyEnabled"))
        and enabled(values.get("global.proxyUrlsExternallyManaged"))
        and not any(values.get(key) for key in URL_KEYS)
    )


def chart_supports_split(chart_path: str) -> bool:
    """Check the permanent first-supported chart version for activation and preservation."""
    path = Path(chart_path)
    try:
        if path.is_dir():
            metadata = yaml.safe_load((path / "Chart.yaml").read_text(encoding="utf-8"))
        else:
            with tarfile.open(path) as chart:
                manifests = [
                    member
                    for member in chart.getmembers()
                    if member.isfile()
                    and len(Path(member.name).parts) == 2
                    and Path(member.name).name == "Chart.yaml"
                ]
                if len(manifests) != 1:
                    raise ValidationError(
                        "The target chart must contain one root Chart.yaml."
                    )
                stream = chart.extractfile(manifests[0])
                if stream is None:
                    raise ValidationError("Unable to read target chart metadata.")
                with stream:
                    metadata = yaml.safe_load(stream)
    except (OSError, tarfile.TarError, yaml.YAMLError):
        raise ValidationError(
            "Unable to read target chart metadata for proxy compatibility."
        ) from None
    if not isinstance(metadata, dict):
        raise ValidationError("Invalid target chart metadata for proxy compatibility.")
    test_version = consts.Test_Chart_Version_For_Split_Proxy_Secrets
    if test_version is not None:
        return metadata.get("version") == test_version
    minimum = consts.Min_Agent_Version_For_Split_Proxy_Secrets
    if not minimum:
        return False
    try:
        minimum_version = Version(minimum)
    except InvalidVersion:
        raise CLIInternalError(
            "The configured minimum agent version for split proxy Secrets is invalid."
        ) from None
    agent_version = metadata.get("version")
    if not isinstance(agent_version, str):
        return False
    try:
        target_version = Version(agent_version)
    except InvalidVersion:
        return False
    return not target_version.is_devrelease and target_version >= minimum_version


def requested_urls(
    http_proxy: str,
    https_proxy: str,
    protected_settings: dict[str, Any] | None,
) -> dict[str, str]:
    proxy = (protected_settings or {}).get("proxy") or {}
    if not isinstance(proxy, dict):
        raise ValidationError("Protected proxy settings must be a mapping.")
    urls = {}
    for key, value in (
        ("global.httpProxy", http_proxy or proxy.get("http_proxy")),
        ("global.httpsProxy", https_proxy or proxy.get("https_proxy")),
    ):
        if value:
            if not isinstance(value, str):
                raise ValidationError("Customer proxy URLs must be strings.")
            urls[key] = value
    return urls


def _validate_urls(urls: dict[str, str]) -> None:
    for value in urls.values():
        try:
            parsed = urlsplit(value if "://" in value else "http://" + value)
            valid = parsed.scheme in ("http", "https") and bool(parsed.hostname)
            _ = parsed.port
        except ValueError:
            valid = False
        if not valid:
            raise ValidationError(
                "Customer proxy URLs require an HTTP(S) scheme and valid host/port."
            )


def _secret_name(values: dict[str, Any]) -> tuple[str, str]:
    if enabled(values.get("systemDefaultValues.arcProxy.enabled")):
        return "upstream-proxy-url-config", "ARC_GATEWAY_"
    return "proxy-url-config", ""


def _read_urls(
    values: dict[str, Any],
    replacing: dict[str, str] | None = None,
) -> dict[str, str]:
    if not uses_external_urls(values):
        return {key: values[key] for key in URL_KEYS if values.get(key)}
    replacing = replacing or {}
    if replacing and all(
        key in replacing or not enabled(values.get(flag))
        for key, flag in zip(
            URL_KEYS, ("global.httpProxyConfigured", "global.httpsProxyConfigured")
        )
    ):
        return {}
    name, prefix = _secret_name(values)
    try:
        secret = kube_client.CoreV1Api().read_namespaced_secret(
            name, consts.Arc_Namespace
        )
    except ApiException as ex:
        raise CLIInternalError(
            f"Unable to read active proxy URL Secret '{name}' (HTTP {ex.status})."
        ) from None
    data = secret.data or {}
    urls = {}
    for helm_key, env_key, flag in (
        ("global.httpProxy", "HTTP_PROXY", "global.httpProxyConfigured"),
        ("global.httpsProxy", "HTTPS_PROXY", "global.httpsProxyConfigured"),
    ):
        if helm_key in replacing:
            continue
        encoded = data.get(prefix + env_key)
        if enabled(values.get(flag)) and not encoded:
            raise ValidationError(
                f"Active proxy URL Secret '{name}' is missing a configured protocol."
            )
        if encoded:
            try:
                urls[helm_key] = base64.b64decode(encoded, validate=True).decode(
                    "utf-8"
                )
            except (ValueError, UnicodeError, binascii.Error):
                raise ValidationError(
                    f"Active proxy URL Secret '{name}' contains invalid data."
                ) from None
    if not urls and not replacing:
        raise ValidationError(
            f"Active proxy URL Secret '{name}' contains no customer URLs."
        )
    _validate_urls(urls)
    return urls


def _write_urls(values: dict[str, Any], urls: dict[str, str]) -> None:
    name, prefix = _secret_name(values)
    api = kube_client.CoreV1Api()
    data = {
        prefix
        + ("HTTP_PROXY" if key == URL_KEYS[0] else "HTTPS_PROXY"): base64.b64encode(
            value.encode("utf-8")
        ).decode("ascii")
        for key, value in urls.items()
    }
    body = kube_client.V1Secret(
        metadata=kube_client.V1ObjectMeta(
            name=name,
            namespace=consts.Arc_Namespace,
            annotations={OWNER: LAYOUT},
        ),
        type="Opaque",
        data=data,
    )
    try:
        try:
            api.create_namespaced_secret(consts.Arc_Namespace, body)
        except ApiException as ex:
            if ex.status != 409:
                raise
            current = api.read_namespaced_secret(name, consts.Arc_Namespace)
            metadata = current.metadata
            if (
                metadata is None
                or (metadata.annotations or {}).get(OWNER) != LAYOUT
                or metadata.owner_references
                or (metadata.annotations or {}).get("meta.helm.sh/release-name")
                or (metadata.labels or {}).get("app.kubernetes.io/managed-by") == "Helm"
            ):
                raise ValidationError(
                    f"Proxy URL Secret '{name}' is not externally owned by this CLI."
                )
            # Replace the complete key set, so removing a protocol cannot leave stale data.
            body.metadata = metadata
            api.replace_namespaced_secret(name, consts.Arc_Namespace, body)
    except ApiException as ex:
        # API exception bodies can echo Secret contents; do not include them.
        raise CLIInternalError(
            f"Unable to reconcile proxy URL Secret '{name}' (HTTP {ex.status})."
        ) from None


def prepare_helm_values(
    chart_path: str,
    helm_values: dict[str, Any],
    existing: dict[str, Any],
    *,
    proxy_urls: dict[str, str] | None = None,
    disable_proxy: bool = False,
    proxy_settings_changed: bool = True,
) -> dict[str, Any]:
    result = dict(helm_values)
    for key in (*URL_KEYS, *MODE_KEYS):
        result.pop(key, None)
    if not proxy_settings_changed:
        for key in BYPASS_KEYS:
            result.pop(key, None)

    if disable_proxy:
        result["global.isProxyEnabled"] = False
        result.update(dict.fromkeys(URL_KEYS, ""))
        return result

    current_split = uses_external_urls(existing)
    if not proxy_urls:
        if current_split:
            if not chart_supports_split(chart_path):
                raise ValidationError(
                    "The target chart cannot preserve split proxy configuration. "
                    "An ordinary upgrade cannot migrate proxy settings to a legacy chart."
                )
            target = {**existing, **result}
            if _secret_name(target) != _secret_name(existing):
                urls = _read_urls(existing)
                _write_urls(target, urls)
                result["global.proxySecretRevision"] = str(uuid.uuid4())
        return result

    urls = {}
    if enabled(existing.get("global.isProxyEnabled")) and len(proxy_urls) < 2:
        urls.update(_read_urls(existing, replacing=proxy_urls))
    urls.update(proxy_urls)
    _validate_urls(urls)
    result["global.isProxyEnabled"] = True
    if not chart_supports_split(chart_path):
        result.update(
            {
                key: urls.get(key, "").replace(",", r"\,").replace("/", r"\/")
                for key in URL_KEYS
            }
        )
        result["global.proxyUrlsExternallyManaged"] = False
        return result

    _write_urls({**existing, **result}, urls)
    result.update(dict.fromkeys(URL_KEYS, ""))
    result.update(
        {
            "global.proxyUrlsExternallyManaged": True,
            "global.httpProxyConfigured": URL_KEYS[0] in urls,
            "global.httpsProxyConfigured": URL_KEYS[1] in urls,
            "global.proxyAuthenticationEnabled": any(
                urlsplit(url if "://" in url else "http://" + url).username is not None
                for url in urls.values()
            ),
            "global.proxySecretRevision": str(uuid.uuid4()),
        }
    )
    return result
