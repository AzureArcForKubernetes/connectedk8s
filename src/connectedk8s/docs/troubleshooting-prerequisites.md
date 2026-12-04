# Prerequisites for troubleshooting Azure Arc-enabled Kubernetes errors

Complete these checks before using the
[connectedk8s error-code reference](error-codes.md). They establish the local
tool, Azure, Kubernetes, and network context used by the failing command.
For issues involving infrastructure outside the connectedk8s CLI, contact the
appropriate administrator or provider.

## Azure CLI setup

Before troubleshooting:

- Install the latest supported version of
  [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli).
- Install the latest supported version of the connectedk8s extension as
  described in the
  [Azure Arc-enabled Kubernetes quickstart](https://learn.microsoft.com/azure/azure-arc/kubernetes/quickstart-connect-cluster#prerequisites).
- [Sign in to Azure CLI](https://learn.microsoft.com/cli/azure/authenticate-azure-cli-interactively)
  and select the intended subscription.

Verify the connectedk8s extension and Azure account:

```azurecli
az extension show --name connectedk8s --query name --output tsv
az account show --query "{subscription:id,tenant:tenantId}" --output yaml
```

The extension command must return `connectedk8s`. Confirm that Azure CLI is
using the intended tenant and subscription before continuing.

## Kubernetes access

Most users rely on the default kubectl configuration. If `--kube-config` and
`--kube-context` weren't supplied to Azure CLI, run:

```console
kubectl config current-context
kubectl get --raw=/version
kubectl get --raw="/readyz?verbose"
kubectl auth can-i "*" "*" --all-namespaces
kubectl get nodes
```

If the Azure CLI command uses a custom kubeconfig or context, add the same
values to each check:

```console
kubectl --kubeconfig "<path>" --context "<context>" config get-contexts "<context>"
kubectl --kubeconfig "<path>" --context "<context>" get --raw=/version
kubectl --kubeconfig "<path>" --context "<context>" get --raw="/readyz?verbose"
kubectl --kubeconfig "<path>" --context "<context>" auth can-i "*" "*" --all-namespaces
kubectl --kubeconfig "<path>" --context "<context>" get nodes
```

Expected results:

- The current or named context identifies the cluster you intend to onboard.
- `/version` returns Kubernetes version data, confirming API-server access.
- `/readyz?verbose` reports that the API server is ready.
- The authorization check returns `yes`, confirming the required onboarding
  permissions.
- The node list shows the intended cluster nodes with a `Ready` status.

If a check fails:

- For a missing or unintended context, obtain the correct kubeconfig from the
  cluster administrator.
- For a timeout or TLS error, check the network path, proxy, and certificate
  trust to the API server.
- For an authentication error, refresh the credentials.
- If a readiness, authorization, or node check returns `Forbidden`, use an
  approved identity that meets the
  [Azure Arc-enabled Kubernetes cluster registration permissions](https://learn.microsoft.com/azure/architecture/hybrid/arc-hybrid-kubernetes#cluster-registration),
  or contact the cluster administrator.

## Minimum onboarding permissions

Azure and Kubernetes permissions are separate:

- **Azure:** assign the connecting identity the
  [Kubernetes Cluster - Azure Arc Onboarding](https://learn.microsoft.com/azure/role-based-access-control/built-in-roles/containers#kubernetes-cluster---azure-arc-onboarding)
  role at the intended resource-group scope. The identity also needs read
  access to the existing resource group.
- **Kubernetes:** use an approved onboarding identity with
  [`cluster-admin`](https://learn.microsoft.com/azure/architecture/hybrid/arc-hybrid-kubernetes#cluster-registration),
  or an organization-defined equivalent that can create the resources in the
  Arc agent chart. Don't retain `cluster-admin` access after troubleshooting.

## Network and existing-cluster readiness

Apply the
[Azure Arc-enabled Kubernetes network requirements](https://learn.microsoft.com/azure/azure-arc/kubernetes/network-requirements).
Work with the cluster or network administrator for DNS, firewall, outbound
proxy, private routing, and provider-specific connectivity changes.

For an existing connected cluster, run the supported diagnostic command:

```azurecli
az connectedk8s troubleshoot --resource-group "<resource-group>" --name "<cluster-name>" --kube-config "<path>" --kube-context "<context>"
```

Use [Azure Arc platform troubleshooting](https://learn.microsoft.com/azure/azure-arc/kubernetes/troubleshooting)
for Arc agent and service issues. Use
[Diagnose connection issues](https://learn.microsoft.com/azure/azure-arc/kubernetes/diagnose-connection-issues)
for the supported diagnostic collection workflow.

## Protect diagnostic data

Before you share command output or diagnostic files, review them and remove
any kubeconfig contents, tokens, certificates, private keys, or proxy
credentials. Share diagnostic files only through an Azure support request.

## Additional resources

Permissions vary by operation. Review the applicable documentation before
assigning roles:

- [`az connectedk8s update`](https://learn.microsoft.com/cli/azure/connectedk8s#az-connectedk8s-update)
- [`az connectedk8s delete`](https://learn.microsoft.com/cli/azure/connectedk8s#az-connectedk8s-delete)
- [Cluster Connect](https://learn.microsoft.com/azure/azure-arc/kubernetes/cluster-connect)
- [Custom Locations](https://learn.microsoft.com/azure/azure-arc/kubernetes/custom-locations)

After these checks pass, use the complete `AZK8Snnnn` value in the
[connectedk8s error-code reference](error-codes.md).
