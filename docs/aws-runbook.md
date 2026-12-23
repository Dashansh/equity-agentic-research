# AWS runbook: deploy and tear down

Private deployment of the app on Amazon EKS (us-east-1). Nothing is publicly reachable; access is
`kubectl port-forward` with your AWS login. Cost while the cluster exists: ~$5-6/day.

All commands are PowerShell. Start every session with:

```powershell
aws sso login --profile equity
$env:AWS_PROFILE = "equity"
$acct = aws sts get-caller-identity --query Account --output text
```

## One-time setup (already done; survives teardown)

| What | Command / place |
|---|---|
| ECR repository | `aws ecr create-repository --repository-name equity-research --image-scanning-configuration scanOnPush=true --image-tag-mutability IMMUTABLE` and `aws ecr put-lifecycle-policy --repository-name equity-research --lifecycle-policy-text file://infra/ecr-lifecycle.json` |
| GitHub OIDC provider | `aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com --client-id-list sts.amazonaws.com` |
| CI role | `infra/iam/*.json` with `ACCOUNT_ID` replaced; `aws iam create-role --role-name github-actions-equity ...` + `aws iam put-role-policy ...` |
| GitHub variables | `AWS_ENABLED` (build+push to ECR), `EKS_ENABLED` (deploy), `AWS_REGION`, `AWS_ACCOUNT_ID`, `AWS_ROLE_ARN`, `ECR_REPOSITORY`, `EKS_CLUSTER` |

## Bring the cluster up

```powershell
eksctl create cluster -f infra/eks-cluster.yaml          # ~15-20 min; keep the PC awake
kubectl get nodes                                          # 1 node Ready
kubectl apply -f k8s/cluster/                              # namespace + gp3 StorageClass
kubectl -n equity create secret generic anthropic --from-literal=ANTHROPIC_API_KEY=$env:ANTHROPIC_API_KEY

# Let GitHub Actions deploy (namespace equity only)
$role = "arn:aws:iam::${acct}:role/github-actions-equity"
aws eks create-access-entry --cluster-name equity-eks --principal-arn $role --type STANDARD
aws eks associate-access-policy --cluster-name equity-eks --principal-arn $role --policy-arn arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy --access-scope type=namespace,namespaces=equity
```

Then set GitHub variable `EKS_ENABLED=true` and push to `main` (or re-run the latest workflow run) to deploy.

Manual deploy of a specific image instead:

```powershell
(kubectl kustomize k8s/overlays/eks) -replace 'ACCOUNT_ID', $acct -replace 'GIT_SHA', '<full commit sha>' | kubectl apply -f -
```

## Use it

```powershell
kubectl -n equity port-forward svc/equity-app 8501:8501     # then open http://localhost:8501
kubectl -n equity logs deploy/equity-app -f                 # live logs
kubectl -n equity rollout undo deploy/equity-app            # emergency rollback
```

## Tear down (order matters)

1. GitHub variable `EKS_ENABLED=false` (pushes keep building, stop deploying).
2. Delete the app namespace first, so the PVC's EBS disk is deleted (eksctl doesn't know about it):
   ```powershell
   kubectl delete namespace equity
   aws ec2 describe-volumes --filters Name=tag:kubernetes.io/created-for/pvc/name,Values=equity-data --query "Volumes[].[VolumeId,State]" --output table
   ```
   Repeat the second command until it shows nothing.
3. Delete the cluster (~10-15 min):
   ```powershell
   eksctl delete cluster -f infra/eks-cluster.yaml --wait
   kubectl config delete-context (kubectl config get-contexts -o name | Select-String equity-eks)
   ```

## Is anything still billing? (us-east-1)

Each should come back empty:

```powershell
aws eks list-clusters
aws ec2 describe-instances --filters Name=instance-state-name,Values=pending,running,stopping,stopped --query "Reservations[].Instances[].InstanceId"
aws ec2 describe-volumes --query "Volumes[].[VolumeId,Size,State]"
aws ec2 describe-nat-gateways --filter Name=state,Values=pending,available --query "NatGateways[].NatGatewayId"
aws ec2 describe-addresses --query "Addresses[].PublicIp"
aws elbv2 describe-load-balancers --query "LoadBalancers[].LoadBalancerName"
aws cloudformation list-stacks --stack-status-filter CREATE_COMPLETE UPDATE_COMPLETE DELETE_FAILED --query "StackSummaries[?starts_with(StackName,'eksctl-')].StackName"
```

Next day: Billing and Cost Management -> Bills shows no new EKS/EC2/NAT charges.

## Full cleanup (optional; these cost ~nothing to keep)

First make sure GitHub variable `AWS_ENABLED` is unset or `false`, so pushes stop building images.

```powershell
aws ecr delete-repository --repository-name equity-research --force   # images: ~$0.10/GB-month
aws iam delete-role-policy --role-name github-actions-equity --policy-name equity-ci
aws iam delete-role --role-name github-actions-equity
aws iam delete-open-id-connect-provider --open-id-connect-provider-arn "arn:aws:iam::${acct}:oidc-provider/token.actions.githubusercontent.com"
```
