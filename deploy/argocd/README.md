# ArgoCD GitOps Deployment (Shadow)

Declarative GitOps manifests for syncing the [news-radar Helm chart](../helm/news-radar) into the `news-radar-shadow` namespace with ArgoCD.

## Prerequisites

1. Provision the `news-radar-shadow` namespace and its `ResourceQuota` first via Terraform ([infra/terraform](../../infra/terraform)). ArgoCD intentionally omits `CreateNamespace=true` so Terraform remains the single owner of namespace quotas.
2. ArgoCD installed in the `argocd` namespace with network access to `https://github.com/Dapravith/ai-tech-news-radar.git`.

## Bootstrap

```bash
kubectl apply -f deploy/argocd/project.yaml
kubectl apply -f deploy/argocd/application.yaml
```

Check sync status:

```bash
kubectl -n argocd get application news-radar-shadow
```

## Promoting a new image

1. Build and push an immutable image tag or digest to `ghcr.io/dapravith/ai-tech-news-radar`.
2. Update `image.tag` in `deploy/helm/news-radar/values.yaml` through a reviewed PR into `main`.
3. ArgoCD detects the commit on `main` and reconciles the `CronJob` manifests automatically (`prune: true`, `selfHeal: true`).

## Security guardrails

- **Least-privilege `AppProject`:** `sourceRepos` is locked to this repository, `destinations` is locked to `news-radar-shadow`, cluster-scoped resources are denied (`clusterResourceWhitelist: []`), and only `batch/CronJob` resources are permitted.
- **Shadow fail-safe:** The Helm chart enforces `suspend: true`, `--dry-run --test-mode`, non-root execution, read-only root filesystem, and zero secrets (`TELEGRAM_BOT_TOKEN` / `OPENROUTER_API_KEY` are never mounted).
