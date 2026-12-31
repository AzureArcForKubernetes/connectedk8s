# Proxy Secret layout and cross-client updates

The connectedk8s CLI selects split proxy URL Secrets only for explicit customer
URL-setting operations against a chart whose actual `version` meets
`Min_Agent_Version_For_Split_Proxy_Secrets` in `_constants.py`. This placeholder
is **`None`** until the first approved agent/chart release is available, so URL
operations currently use legacy Helm values.

The actual directory or package is inspected; `Chart.yaml.version` is the agent
release version selected by the OCI chart tag, not `appVersion`, a saved Helm
flag, or a stale dataplane default. Publishers must bundle split-aware agents and
generated-Job paths in every release at or above the boundary. Set the
placeholder to the first approved release after acceptance and keep it permanent.
No chart capability annotation is required. Missing/unparseable versions, versions below the
minimum, and development builds use legacy fallback. Prereleases use the existing
`packaging.version` ordering (a same-release preview is below its final release).

## Operation contract

| Operation | Behavior |
| --- | --- |
| Explicit URL configuration, split-capable chart meeting the configured minimum | Validate/reconcile external URL Secrets; explicitly clear both legacy URL values; publish presence/authentication metadata and an opaque revision. |
| Explicit URL configuration, unset minimum or ineligible chart/version | Supply current URLs through the existing Helm contract. This retains historical credential exposure. |
| Disable | Publish `global.isProxyEnabled=false` and clear URL values. Inactive external Secrets do not enable a proxy. |
| Ordinary upgrade / unrelated update | Preserve proxy flow, URLs, enablement, bypass, and revision. Do not migrate modes or replay dataplane proxy defaults. |
| Bypass/certificate-only update | Change requested fields without changing URL source or enablement. |
| Explicit Gateway routing change in split mode | Copy the active URLs to the destination routing-mode Secret and update revision, preserving flow and enablement. |

The chart resolves **disabled first, then nonempty legacy URLs, then external
mode, then legacy default**. Therefore an old CLI can update a migrated cluster
without clearing the new flag: its URLs select legacy mode.

Example: new CLI sets A in split mode; old CLI sets B in legacy values; an agent
upgrade retains B. It must not strip those values and reactivate inactive A.
Only a subsequent explicit URL operation from the new CLI selects split mode
again. An unspecified protocol is preserved from the currently active
configuration; re-enabling a disabled proxy does not reuse inactive URLs.

The minimum-version check gates both activation and preservation.
Ordinary upgrades, bypass-only changes, and routing changes on an existing split
installation preserve its flow only with a supported target version. An unset
boundary rejects preservation; do not raise or unset it after activation.
Unsupported targets are rejected rather than silently migrating. Disable is always allowed.

## Secret contract

Direct mode uses `proxy-url-config` (`HTTP_PROXY`, `HTTPS_PROXY`); Gateway upstream
mode uses `upstream-proxy-url-config` (`ARC_GATEWAY_HTTP_PROXY`,
`ARC_GATEWAY_HTTPS_PROXY`). Bypass defaults and Gateway-local URLs remain chart
owned. External Secrets carry
`azure-arc/externally-managed-proxy-urls: split-urls-v1`, not Helm ownership.
Ownership conflicts stop the command; replacement writes remove stale keys.
Do not include API response bodies in proxy Secret errors.

The chart marks direct split `proxy-config` with
`azure-arc/proxy-urls-externally-managed: "true"` so pre-upgrade hooks and generated
Jobs use the installed layout, not merely the requested target flag.

## Limits and validation

Ordinary upgrades to charts that cannot preserve an active split layout are
rejected. External Secret writes are outside Helm rollback; inactive-Secret and
Helm-history cleanup need an approved recovery policy. An opaque revision is a
restart trigger, not a concurrency lock. Sequential successful operations follow
the rule above; arbitrary overlapping legacy writers and stale background
snapshots are not strictly fenced.

Run the connectedk8s unit tests for `_proxyutils`, `_utils`, and `custom`; the agent
repository additionally contains chart transition/hook tests and shared
generated-Job wiring tests. Real ARM/dataplane, actual agent rollout, extension,
failure/retry, and rollback acceptance are required before production rollout.

### Override and defaulting tests

`test_proxyutils.py` exercises omitted, boolean, and string-valued enablement and
external-management flags with no URLs, HTTP only, HTTPS only, or both. Chart
tests additionally verify rendered defaults, disabled-first precedence,
legacy-over-split precedence, and real Helm values-file/`--set` ordering.
Release-gate tests cover unset/below/equal/above thresholds, missing/unknown/dev
versions, prerelease ordering, absent/unknown capabilities, directory/archive
metadata, and preserving existing split mode independently of activation.

The cross-repository `test_proxy_chart_integration.py` invokes the actual new CLI
Helm update helper and Helm binary. It replays legacy-client Helm inputs and
follows distinct A/B/C/D URLs through explicit updates, old-client disable,
re-enable, and old/new-client configuration-preserving upgrades. Both direct and
Gateway routing are covered for HTTP only, HTTPS only, and both. Inactive URL
Secrets remain present deliberately; upgrades must not reactivate them.
Integration fixtures override the minimum with a synthetic test threshold to
exercise future split activation; the shipped placeholder remains `None`.

Run from the connectedk8s extension package directory with Helm 3, PyYAML, and
the normal unit-test dependencies installed:

```bash
export CONNECTEDK8S_AGENT_CHART=/path/to/ClusterConfigurationAgent/charts/azure-arc-k8sagents
python -m pytest azext_connectedk8s/tests/unittests/test_proxyutils.py \
  azext_connectedk8s/tests/unittests/test_proxy_chart_integration.py -q
```

Render cases use in-memory external Secrets and real Helm merging. Live cases
are opt-in: create a disposable kind cluster whose name starts with
`proxy-compat-`, then supply its dedicated kubeconfig:

```bash
PROXY_TEST_KUBECONFIG=/path/to/disposable-kind-kubeconfig \
  python -m pytest azext_connectedk8s/tests/unittests/test_proxy_chart_integration.py \
  -q --junitxml=proxy-compatibility-results.xml
```

The live fixture refuses existing `azure-arc`/`azure-arc-release` namespaces and
deletes only namespaces it created. It never uses the default kubeconfig.
Do not run live cases concurrently against the same cluster. Delete the
disposable cluster after testing.

A test-only Helm post-renderer retains production proxy Secrets and the selected
consumer's proxy environment references, replacing Azure workloads with a small
Python probe. Assertions inspect persisted Helm values/manifests, actual Secret
key removal, rolled-out Pod environments, and authenticated HTTP forwarding
through the selected proxy (or direct connectivity after disable). These are
not executions of historical CLI binaries, Azure agent images, or upgrade hooks;
they do not certify ARM/dataplane or extension behavior, HTTPS CONNECT, rollback,
historical credential cleanup, or concurrent-writer ordering.
