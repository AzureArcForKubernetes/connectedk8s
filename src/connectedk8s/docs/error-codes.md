# Troubleshoot Azure Arc-enabled Kubernetes error codes

Use this reference when an `az connectedk8s` command reports an error in the
`AZK8Snnnn` format. Complete the
[troubleshooting prerequisites](troubleshooting-prerequisites.md) first, then
find the reported error code in the catalog below.

## What this guide covers

The connectedk8s extension reports stable `AZK8Snnnn` error codes for:

- Local argument, file, operating-system, and command-sequencing validation.
- Pre-onboarding diagnostic results.

Errors originating outside the extension, such as kubeconfig access,
Kubernetes API health or RBAC, cluster networking, Azure RBAC or service
availability, workload scheduling, registry policies, and feature-specific
services, are directed to the relevant documentation or administrator.

## How to read an error code

The code identifies the connectedk8s operation or failure category. The text
after the code carries the specific resource, endpoint, operation, or source
error. Record both when investigating or reporting the failure.

### Multiple error codes

Prioritize the most specific code. During onboarding, keep a specific
`AZK8S0300`-series DNS or outbound result together with the later
`AZK8S0600`-series result. The specific code identifies the failed check; the
`AZK8S0600`-series code indicates that the diagnostic command didn't complete.
Include both codes when troubleshooting or contacting support.

## Azure Arc-enabled Kubernetes agent error codes

### General and input

| Error Code | Probable cause | Suggested remediation |
| --- | --- | --- |
| `AZK8S0002` `UnsupportedOperatingSystem` | Azure CLI is running on an unsupported platform or the platform couldn't be identified. | Use a supported Azure CLI platform listed in [Install Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli). |
| `AZK8S0003` `UnsupportedProvisionedClusterOperation` | The requested operation isn't supported for an AKS Arc provisioned cluster. An `az connectedk8s` management command was used for an AKS Arc provisioned cluster. | Use the `az aksarc` command named in the error. For more information, see the [`az aksarc` command reference](https://learn.microsoft.com/cli/azure/aksarc?view=azure-cli-latest). |
| `AZK8S0100` `InvalidArgumentValue` | A command argument is invalid. The named value is malformed, outside its supported range, or incompatible with the operation. | Correct the named value using `az connectedk8s <command> --help`. |
| `AZK8S0101` `UpdateNoParameters` | No update parameters were specified for `az connectedk8s update`. | Run `az connectedk8s update --help` to review the supported options, then run the command again with at least one update parameter. |
| `AZK8S0102` `UpdateProxyParameterConflict` | `az connectedk8s update` included both proxy settings and `--disable-proxy`. The command requests proxy configuration and proxy removal at the same time. | Choose either proxy configuration or proxy removal. |
| `AZK8S0103` `ProxyCertificatePathNotFound` | The certificate path specified by `--proxy-cert` or `--custom-ca-cert` wasn't found. | Verify that the certificate file is available and accessible on the machine running Azure CLI, then run the command again with the correct path. |
| `AZK8S0104` `InvalidLocation` | The requested Azure location isn't supported. The location name is invalid or isn't available for connected clusters. | Use a supported Azure location. |
| `AZK8S0105` `PrivateLinkScopeLocationMismatch` | The Private Link Scope and connected cluster resource must be in the same Azure location. | Specify a matching location using `--location`, or select a Private Link Scope in the intended location, then run the command again. For more information, see [Azure Arc Private Link](https://learn.microsoft.com/azure/azure-arc/kubernetes/private-link). |
| `AZK8S0106` `InvalidGatewayArmId` | The gateway resource ID is invalid or identifies the wrong resource type. The ID is malformed, the resource doesn't exist, or it isn't a `Microsoft.HybridCompute/gateways` resource. | Supply an existing `Microsoft.HybridCompute/gateways` resource ID. |
| `AZK8S0107` `ProxyBypassStateInvalid` | The proxy skip range was changed outside Azure CLI, so the saved proxy-bypass state no longer matches the Helm configuration. | Revert the external modification, then run the command again. For more information, see [Manage and maintain Azure Arc-enabled Kubernetes agent proxy settings](https://learn.microsoft.com/azure/azure-arc/kubernetes/manage-agent-proxy-settings). |

### Kubernetes access

Run the [Kubernetes access prerequisite checks](troubleshooting-prerequisites.md#kubernetes-access)
before troubleshooting these errors.
Contact the cluster administrator or Kubernetes provider for assistance with
these errors. Use the same kubeconfig and context as the failing command.

| Error Code | Probable cause | Suggested remediation |
| --- | --- | --- |
| `AZK8S0200` `KubeconfigLoadFailed` | Failed to load the kubeconfig. | Verify that the file exists, is readable, and contains a valid context for the target cluster. Then run the [Kubernetes access prerequisite checks](troubleshooting-prerequisites.md#kubernetes-access). |
| `AZK8S0201` `ConfigMapReadFailed` | Unable to read configuration required for the Azure Arc operation from the Kubernetes cluster. | Verify that you're connected to the correct cluster and have permission to read the ConfigMap in the namespace named in the detailed error. |
| `AZK8S0202` `KubernetesConnectivityFailed` | The Kubernetes `/version` request failed. Authentication, TLS, DNS, routing, firewall, VPN, or API-server health prevented the request. | Resolve any failed Kubernetes access check, then run the command again. |
| `AZK8S0204` `KubernetesNamespaceGetFailed` | Unable to check the `azure-arc` namespace. | Verify that you're connected to the correct Kubernetes cluster and have permission to read namespace information. Review the error details, resolve any access or connectivity issues, then run the command again. |
| `AZK8S0205` `LinuxNodeNotFound` | No Linux node was detected for Arc agent scheduling. | Provide Linux scheduling capacity that meets the [system requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/system-requirements). |
| `AZK8S0206` `ClusterRoleBindingCreateForbidden` | Permission to create Kubernetes ClusterRoleBindings was denied or couldn't be verified. | Use an approved identity that meets the [minimum onboarding permissions](troubleshooting-prerequisites.md#minimum-onboarding-permissions). |
| `AZK8S0208` `AzureArcAuthenticationSetupFailed` | Failed to configure Azure Arc authentication on the Kubernetes cluster. | Verify that your Kubernetes credentials have sufficient permissions to create or update namespaces and Secrets. Review the error details, resolve the underlying issue, and run the command again. For required access, see [minimum onboarding permissions](troubleshooting-prerequisites.md#minimum-onboarding-permissions). |
| `AZK8S0209` `ConfigMapWriteFailed` | Azure CLI couldn't create or update the `container-azm-ms-agentconfig` ConfigMap, which holds the Container Insights proxy bypass setting. | The identity lacks write access to the `container-azm-ms-agentconfig` ConfigMap in the `kube-system` namespace, or an admission policy blocked the change. Grant the required RBAC access or update the policy, then run the command again. To learn why Azure CLI changes this ConfigMap, see [Manage and maintain Azure Arc-enabled Kubernetes agent proxy settings](https://learn.microsoft.com/azure/azure-arc/kubernetes/manage-agent-proxy-settings). |

### Network and connectivity

Review the affected endpoint and error details against the
[Azure Arc network requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/network-requirements).
Follow [Diagnose connection issues](https://learn.microsoft.com/azure/azure-arc/kubernetes/diagnose-connection-issues)
for troubleshooting guidance. Work with your cluster or network administrator
to resolve DNS, firewall, proxy, or routing issues in your environment.

| Error Code | Probable cause | Suggested remediation |
| --- | --- | --- |
| `AZK8S0300` `DataPlaneHealthCheckFailed` | Unable to complete a request to the Azure Arc service required to configure the Arc agents. | Review the error details, resolve any network or authentication issues on the machine running Azure CLI, and run the command again. If the issue persists, contact Azure support. |
| `AZK8S0301` `DnsNxDomain` | The DNS lookup returned "name not found." | Ask your cluster or network administrator to verify the queried name and DNS configuration. |
| `AZK8S0302` `DnsTimeout` | The DNS lookup timed out. | Ask your cluster or network administrator to check DNS server availability and connectivity from the cluster. |
| `AZK8S0303` `DnsServerFailure` | The DNS server couldn't complete the lookup. | Ask your cluster or network administrator to investigate the resolver and its upstream DNS dependencies. |
| `AZK8S0304` `DnsNoServersReachable` | The diagnostic couldn't reach a DNS server. | Ask your cluster or network administrator to check DNS server availability and connectivity from the cluster. |
| `AZK8S0305` `DnsCommunicationsError` | An error occurred while communicating with the DNS server. | Review the diagnostic details with your cluster or network administrator to identify and resolve the issue. |
| `AZK8S0306` `OnboardingOutboundConnectivityFailed` | An onboarding endpoint returned no HTTP response. | Review the affected endpoint and error details against the [Azure Arc network requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/network-requirements), resolve the connectivity issue, and run the command again. |

### Azure resources, Helm, and agents

Use the guidance that matches the error:

- **Account scope or RBAC:** Review the
  [minimum onboarding permissions](troubleshooting-prerequisites.md#minimum-onboarding-permissions).
- **`Microsoft.Kubernetes` registration:** Review
  [resource provider registration](https://learn.microsoft.com/azure/azure-resource-manager/management/resource-providers-and-types#register-resource-provider).
- **Helm, scheduling, image pulls, or agent health:** Use
  [Azure Arc platform troubleshooting](https://learn.microsoft.com/azure/azure-arc/kubernetes/troubleshooting)
  with the cluster operator.

| Error Code | Probable cause | Suggested remediation |
| --- | --- | --- |
| `AZK8S0309` `CertificatePulldownFailed` | Azure Arc agent setup timed out, possibly because identity or certificate setup didn't complete. | Follow [Azure Arc platform troubleshooting](https://learn.microsoft.com/azure/azure-arc/kubernetes/troubleshooting#helm-timeout-error) to check agent health and required connectivity. |
| `AZK8S0400` `ConnectedClusterCreateFailed` | Unable to complete creation of the connected cluster Azure resource or retrieve its subsequent status. | Review the detailed Azure error. Verify the selected subscription, required permissions, and connectivity from the machine running Azure CLI. Resolve any reported policy or request issue. Check whether the resource already exists before running the command again. Contact Azure support if the issue persists. |
| `AZK8S0401` `ConnectedClusterUpdateFailed` | `az connectedk8s update`, or `az connectedk8s connect` while reconnecting an existing Arc-enabled cluster, couldn't read or update the connected-cluster Azure resource. Authorization, policy, resource state, conflict, throttling, or service health blocked the request. | Resolve the detailed ARM status. |
| `AZK8S0402` `ConnectedClusterDeleteFailed` | `az connectedk8s delete` couldn't read or delete the resource. Authorization, policy, resource state, conflict, throttling, or service health blocked the request. | Resolve the detailed ARM status. |
| `AZK8S0403` `ClusterAlreadyOnboarded` | The Kubernetes cluster is already connected to Azure Arc under a different resource group or connected-cluster name. | Use the existing Azure resource shown in the error details. If you intended to connect a different Kubernetes cluster, select the kubeconfig and context for that cluster, then run the command again. |
| `AZK8S0404` `ConnectedClusterResourceAlreadyExists` | An Azure Arc-enabled Kubernetes resource with the specified name already exists in the resource group. | Use a different resource name or resource group, then run the command again. |
| `AZK8S0405` `ConnectedClusterResourceNotFound` | The resource requested by `az connectedk8s update` or `az connectedk8s delete` wasn't found. The selected subscription, resource group, or cluster name is incorrect, or the resource was already deleted. | Correct the subscription, resource group, and name. If a delete target was already removed, no Azure resource remains to delete. |
| `AZK8S0406` `InvalidDeleteRequest` | The kubeconfig used by `az connectedk8s delete` doesn't match the requested Azure resource. The delete command targets a different subscription, resource group, or name than the existing Arc registration. | Use matching cluster and Azure identities. |
| `AZK8S0407` `ResourceProviderFetchFailed` | Azure couldn't return resource-provider information. | Verify the selected subscription, Azure permissions, and connectivity from the machine running Azure CLI. Review the detailed error. If the issue persists, contact Azure support. |
| `AZK8S0408` `ConnectedClusterProviderNotRegistered` | `Microsoft.Kubernetes` isn't registered. The subscription hasn't completed connected-cluster provider registration. | Follow [Azure resource provider registration](https://learn.microsoft.com/azure/azure-resource-manager/management/resource-providers-and-types#register-resource-provider) to register `Microsoft.Kubernetes`. |
| `AZK8S0409` `ConnectedClusterResourceIdMissing` | Azure returned incomplete connected-cluster information. | Retry once, then contact Azure support if the resource information remains incomplete. |
| `AZK8S0500` `HelmReleaseInstallFailed` | The Arc Helm release couldn't be installed or upgraded. Helm or Kubernetes reported a chart, admission, scheduling, image, timeout, or cluster-access failure. | Use the Helm error and Kubernetes events to resolve the underlying cluster cause. |
| `AZK8S0501` `HelmReleaseDeleteFailed` | The Arc Helm release couldn't be removed. Helm or Kubernetes rejected or couldn't complete release deletion. | Resolve the Helm error through the supported delete workflow. |
| `AZK8S0502` `HelmChartPullFailed` | The Arc chart couldn't be pulled or unpacked. Registry access failed, the requested chart or version is unavailable, or a local filesystem error prevented the chart from being unpacked. | Review the detailed Helm error. Verify that the chart and version are available, the local filesystem can write and unpack the chart, and registry access meets the [Azure Arc network requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/network-requirements). |
| `AZK8S0503` `HelmChartExportFailed` | The expected chart path isn't an existing file or directory. This path can be the default export location or a path supplied by the `HELMCHART` environment variable. | Review the path in the detailed error. If `HELMCHART` is set, correct or remove it. Otherwise, verify that the chart was exported to the expected local path, then run the command again. |
| `AZK8S0504` `HelmRepositoryAddFailed` | Helm couldn't add the configured repository. The `HELMREPONAME` or `HELMREPOURL` environment variable in the shell running `az connectedk8s connect` is likely misconfigured. | Correct or remove the `HELMREPONAME` and `HELMREPOURL` environment variables, verify access to the repository URL, then run the command again. |
| `AZK8S0505` `HelmReleaseListFailed` | Helm couldn't query release metadata. Cluster access, Kubernetes RBAC, or release metadata retrieval failed. | Run the [Kubernetes access checks](troubleshooting-prerequisites.md#kubernetes-access) and review the detailed Helm error. |
| `AZK8S0506` `AgentStateTimeout` | Azure Arc agent setup remained in a non-terminal state when the polling interval ended, or Azure hadn't received the latest agent status. | Check Arc agent health, then contact Azure support if the agents are healthy. |
| `AZK8S0507` `KeyPairGenerationFailed` | Local key generation failed. The supported cryptography operation failed in the local process. | Retry once on a supported platform. |
| `AZK8S0508` `ReleaseNamespaceNotFound` | The Arc Helm release namespace wasn't found. An unintended cluster is selected, the release is absent, or release metadata is inconsistent. | Confirm the intended cluster and use the supported recovery path from platform troubleshooting. |
| `AZK8S0509` `HelmValuesGetFailed` | Helm couldn't read the current release values. Cluster access, Kubernetes RBAC, or release state prevented the query. | Run the [Kubernetes access checks](troubleshooting-prerequisites.md#kubernetes-access) and review the detailed Helm error. |
| `AZK8S0511` `HelmVersionTooOld` | `HELM_CLIENT_PATH` points to an unsupported older Helm client. | Unset `HELM_CLIENT_PATH` to let the connectedk8s extension use its managed Helm binary, or update the variable to point to a supported Helm version. Then run the command again. |
| `AZK8S0512` `HelmTimeoutPendingOrUnschedulable` | Workloads couldn't schedule before timeout. Kubernetes events report capacity, placement, taint, affinity, quota, or admission constraints. | Resolve the Kubernetes scheduling events. |
| `AZK8S0513` `HelmTimeoutImagePullFailed` | Workloads couldn't pull images before timeout. Registry DNS, network, authentication, policy, or image availability blocked a pull. | Resolve the image-pull events using the network requirements and registry policy. |
| `AZK8S0514` `HelmTimeout` | Helm timed out without a more specific error code. A cluster or release condition prevented completion, but Kubernetes didn't report a more specific scheduling or image-pull error. | Use Helm status, pod status, and Kubernetes events to identify the cause. |
| `AZK8S0515` `HelmClientError` | The operating system couldn't start Helm. The executable path, local permission, architecture, or endpoint-security policy blocked process creation. | Correct the executable path, permission, or endpoint-security policy. |

### Pre-onboarding diagnostics

Run `az connectedk8s troubleshoot` and keep any specific `AZK8S0300`-series
result with the summary code. Use the guidance that matches the error:

- **Run or configure diagnostics:** Review the
  [`az connectedk8s troubleshoot` reference](https://learn.microsoft.com/cli/azure/connectedk8s#az-connectedk8s-troubleshoot).
- **Kubernetes API or RBAC:** Run the
  [Kubernetes access checks](troubleshooting-prerequisites.md#kubernetes-access).
- **DNS or outbound connectivity:** Use
  [Diagnose connection issues](https://learn.microsoft.com/azure/azure-arc/kubernetes/diagnose-connection-issues)
  and review the
  [Azure Arc network requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/network-requirements).
- **Job scheduling, admission, Helm, or image pulls:** Review Kubernetes events
  and use
  [Azure Arc platform troubleshooting](https://learn.microsoft.com/azure/azure-arc/kubernetes/troubleshooting).
- **Saving logs locally:** Check local storage and file permissions.

| Error Code | Probable cause | Suggested remediation |
| --- | --- | --- |
| `AZK8S0600` `PrediagnosticsFailed` | An unexpected error interrupted diagnostics. | Review the detailed error and any saved diagnostic logs. Resolve the reported issue and run the command again. If the cause is unclear or the failure persists, contact Azure support with the error details and available logs. |
| `AZK8S0601` `PrediagnosticsJobExecutionFailed` | The diagnostic Job workflow was interrupted. Kubernetes API access, scheduling, or Job execution failed. | Use the Kubernetes error or event to resolve access, scheduling, or API health. |
| `AZK8S0602` `PostDiagnosticPrecheckFailed` | At least one required check failed. A DNS, outbound connectivity, or identity connectivity check reported failure. | Fix each specific failed check before retrying onboarding. |
| `AZK8S0603` `PrediagnosticsIncomplete` | The diagnostic result wasn't conclusive. The Job wasn't scheduled, didn't finish, or didn't produce a required result. | Resolve the accompanying Job, scheduling, or log-access result. |
| `AZK8S0604` `PrediagnosticsJobNotScheduled` | The diagnostic Job didn't appear before timeout. Scheduling, quota, admission policy, or Kubernetes API health prevented the Job from starting. | Resolve scheduling or admission-policy events. |
| `AZK8S0605` `PrediagnosticsJobNotComplete` | The diagnostic Job didn't complete in time. Its pod remained pending, failed repeatedly, or didn't finish within the expected time. | Resolve the Job and pod events. |
| `AZK8S0606` `PrediagnosticsLogSaveFailed` | A local copy of diagnostic logs couldn't be saved. Local storage or file permissions blocked the save. | Correct local storage or file permissions and retain the displayed diagnostic result. |
| `AZK8S0607` `PrediagnosticsHelmInstallFailed` | The temporary diagnostic Helm release couldn't be installed. Helm, cluster access, admission, scheduling, image pull, or timeout blocked installation. | Resolve the detailed Helm and Kubernetes error. |

### Local Cluster Connect client proxy

The following codes apply to the local Cluster Connect client proxy started by
`az connectedk8s proxy`, not the outbound HTTP or HTTPS proxy configured for
Arc onboarding. Use the guidance that matches the error:

- **Setup, authentication, or Azure roles:** Review
  [Cluster Connect setup and authentication](https://learn.microsoft.com/azure/azure-arc/kubernetes/cluster-connect).
- **Disconnected agents or connection failures:** Use
  [Cluster Connect troubleshooting](https://learn.microsoft.com/azure/azure-arc/kubernetes/troubleshooting#cluster-connect-problems).
- **Ports or command options:** Review the
  [`az connectedk8s proxy` reference](https://learn.microsoft.com/cli/azure/connectedk8s#az-connectedk8s-proxy).
- **MCR or outbound access:** Review the
  [Azure Arc network requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/network-requirements).

| Error Code | Probable cause | Suggested remediation |
| --- | --- | --- |
| `AZK8S0800` `ClientProxyDownloadFailed` | MCR access, local storage, archive extraction, architecture selection, file permissions, or endpoint security blocked preparation of the local client proxy. | Verify MCR access, local storage, file permissions, architecture, and endpoint-security policy. |
| `AZK8S0801` `ClientProxyPortInUse` | Another process or proxy session is using a local port required by `az connectedk8s proxy`. | Stop any existing `az connectedk8s proxy` session or other process using the port named in the error, or specify a different `--port` whose preceding port is also available. Don't use port `47010`. |
| `AZK8S0802` `ClientProxyStartFailed` | Local execution permissions, architecture, process policy, or endpoint security blocked the local proxy process from starting. | Correct the local execution permissions or endpoint-security policy. |
| `AZK8S0803` `ClientProxyConfigCreateFailed` | Local storage, file permissions, file locking, or endpoint security blocked replacement of the local proxy configuration. | Correct local storage or file permissions, close any process locking the file, and don't share the configuration. |
| `AZK8S0804` `ClientProxyClosed` | The local proxy process encountered a runtime, capacity, configuration, network, credential, or endpoint-security failure. | Review sanitized `--debug` output and local process-security events, then follow Cluster Connect troubleshooting. |
| `AZK8S0805` `ClusterCredentialsGetFailed` | Authentication, Azure RBAC, disconnected agents, disabled Cluster Connect, or service health blocked retrieval of Cluster Connect credentials. | Verify authentication, the required Cluster Connect roles, connected state, and feature enablement. |

## Contact support

If the linked guidance doesn't resolve the problem, provide the following
information to Azure support:

- The `AZK8Snnnn` code and complete sanitized error text.
- Azure CLI and extension versions.
- The command name and UTC timestamp, without arguments containing secrets.
- Correlation or request IDs and the Azure cloud or region when reported.
- Subscription, resource group, and cluster identifiers only through the
  secure support channel.
- Sanitized output from `az connectedk8s troubleshoot` and relevant Arc pod
  status or events.

Never include kubeconfig contents, tokens, certificates, private keys, proxy
credentials, or unsanitized logs.

## Related content

- [Azure Arc-enabled Kubernetes system requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/system-requirements)
- [Connect an existing Kubernetes cluster to Azure Arc](https://learn.microsoft.com/azure/azure-arc/kubernetes/quickstart-connect-cluster#prerequisites)
- [Azure Arc-enabled Kubernetes network requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/network-requirements)
- [Troubleshoot Azure Arc-enabled Kubernetes](https://learn.microsoft.com/azure/azure-arc/kubernetes/troubleshooting)
- [Diagnose Azure Arc-enabled Kubernetes connection issues](https://learn.microsoft.com/azure/azure-arc/kubernetes/diagnose-connection-issues)
