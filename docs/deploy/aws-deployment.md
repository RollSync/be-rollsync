# RollSync on AWS: deployment guide

- **Region:** everything in **ap-south-1 (Mumbai)**.
- **Environments:** `staging` (the client checks new work here) and `production`.
- **Flow:** merge to `main` → staging deploys by itself → production deploys after one approval click.

Placeholders: `<ACCOUNT_ID>` (12-digit AWS account), `<domain>` (client's domain), `<GITHUB_ORG>` (GitHub org, `RollSync`).

## Domain and URLs

The app runs on the **client's own domain**. Nothing in the code is tied to a domain: it's set in configuration only.

| Address | What | DNS record (at the client's DNS provider) |
|---|---|---|
| `https://app.<domain>` | Production | `A app → <production Elastic IP>` |
| `https://staging.<domain>` | Staging (client preview) | `A staging → <staging Elastic IP>` |
| `alerts.<domain>` | Sender domain for emails (SES) | 3 DKIM `CNAME`s, plus SPF and DMARC `TXT` records, shown by SES |

- **Ask the client for:** the domain, and either access to its DNS or their IT person to add the records above. Any provider works: GoDaddy, Hostinger, Cloudflare, Route 53 and so on.
- **The client's main website and email are untouched:** only these subdomains are added.
- **HTTPS is automatic:** Caddy gets and renews free Let's Encrypt certificates once the `A` records point at the servers.
  - If the domain has `CAA` records, they must allow `letsencrypt.org`.
  - On Cloudflare, set the two records to **DNS only** (grey cloud).
- **Other names work too,** such as `rollsync.<domain>`, `stock.<domain>` or the bare `<domain>`. Use the same name everywhere it's set:
  - `PUBLIC_URL` and `SITE_ADDRESS` in Parameter Store (step 9);
  - `PUBLIC_URL` in the GitHub environment (step 12);
  - the email sender in the app's **Settings**.
- **Changing the domain later:** update those values, add the new DNS records, and redeploy. No code changes.

---

## 1. AWS services used

| Service | What for | How many |
|---|---|---|
| **EC2** (t4g.small, arm64, Ubuntu 24.04) | Runs the containers: Caddy, API, worker | 2 (stg, prod) |
| **Elastic IP** | Fixed public address per server | 2 |
| **RDS PostgreSQL 16** (db.t4g.micro) | Production database: private, point-in-time restore | 1 (prod). Staging uses a Postgres container on its own server. |
| **S3** | Uploaded files and backups; the server files the pipeline ships | 3 buckets |
| **ECR** | Docker images `rollsync-api`, `rollsync-web` | 2 repos |
| **IAM** | A role per server; one role GitHub assumes (OIDC, no stored keys) | 3 roles |
| **SSM** | Session Manager (shell, no SSH), Run Command (deploys), Parameter Store (`.env`) | — |
| **SES** | Emails (alerts, digest, offers) | 1 domain |
| **VPC** | 2 public subnets (EC2), 2 private subnets (RDS), no NAT | 1 |
| **CloudWatch + Budgets** | Alarms, cost alert | — |

## 2. Other tools

- **Docker + Docker Compose** on each EC2 (`deploy/docker-compose.yml`). No Kubernetes, ECS or a load balancer: 3 containers on one server per environment don't need them, and EKS alone costs about $73/month.
- **Caddy** serves the React files and proxies `/api`. It gets HTTPS certificates from Let's Encrypt by itself, so there's no ALB or ACM.
- **GitHub Actions**: CI on pull requests and the deploy on merge. It logs in to AWS through **OIDC**, so no AWS keys are stored in GitHub.
- **Images are arm64** (the Graviton servers): built under QEMU in CI and tagged with the git commit SHA.

```
Browser ──HTTPS──► EC2 (Elastic IP) ─ Caddy ─┬─ React files
                                             └─ /api ─► api ─┬─► RDS (prod) / Postgres container (stg)
                                                  worker ────┴─► S3 · SES
GitHub Actions ──► ECR (images) + S3 (server files) ──SSM Run Command──► EC2: aws/remote-deploy.sh
```

## 3. Files in the repos

| File | Does |
|---|---|
| `be-rollsync/.github/workflows/ci.yml` | ruff, mypy, import-linter, pytest on each PR |
| `be-rollsync/.github/workflows/deploy.yml` | merge → checks → API image → staging → production |
| `be-rollsync/.github/workflows/deploy-server.yml` | Shared deploy step (both repos): uploads `deploy/`, runs the deploy over SSM, prints the server output |
| `fe-rollsync/.github/workflows/ci.yml` / `deploy.yml` | The same for the web (one image per environment) |
| `fe-rollsync/Dockerfile` | Caddy plus the built React files |
| `deploy/aws/bootstrap-ec2.sh` | EC2 user data: Docker, AWS CLI, swap, backup cron |
| `deploy/aws/remote-deploy.sh` | On the server: `.env` from Parameter Store, ECR login, `deploy.sh` |
| `deploy/deploy.sh` | Pull, migrate, DB grants, start, health check, **automatic rollback** |
| `deploy/aws/iam/*.json`, `deploy/aws/ecr-lifecycle.json` | The policies used below |

---

## 4. One-time setup (in order)

Use the AWS console with the region set to **Mumbai**, or the AWS CLI pointed at the **client's** account:
```bash
aws configure --profile rollsync          # or: aws configure sso --profile rollsync
export AWS_PROFILE=rollsync AWS_REGION=ap-south-1
aws sts get-caller-identity               # check the account ID before creating anything
```

**1. Account safety**
- Turn on MFA for the root user and create an admin IAM user for yourself.
- In **Billing → Budgets**, create the monthly budget from section 7 ($65), with alerts at 80% and 100%.

**2. VPC.** In **VPC → Create VPC → "VPC and more"**, name it `rollsync`, with:
- 2 AZs, 2 public subnets and 2 private subnets;
- **NAT gateways: None**, **S3 gateway endpoint: Yes**.

**3. Security groups**
- `rollsync-stg-web` and `rollsync-prod-web`: inbound 80/tcp, 443/tcp and 443/udp from `0.0.0.0/0` and `::/0`. **No port 22.**
- `rollsync-prod-db`: inbound 5432/tcp from `rollsync-prod-web` only, so staging can never reach the production database.

**4. S3 buckets.** Block all public access on every bucket. Turn on versioning for the files buckets.
```bash
for b in rollsync-<ACCOUNT_ID>-files-stg rollsync-<ACCOUNT_ID>-files-prod rollsync-<ACCOUNT_ID>-deploy; do
  aws s3api create-bucket --bucket $b --create-bucket-configuration LocationConstraint=ap-south-1
  aws s3api put-public-access-block --bucket $b --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
done
```
On the production files bucket, add a lifecycle rule that expires `backups/` after 365 days.

**5. ECR**
```bash
for r in rollsync-api rollsync-web; do
  aws ecr create-repository --repository-name $r --image-scanning-configuration scanOnPush=true
  aws ecr put-lifecycle-policy --repository-name $r --lifecycle-policy-text file://deploy/aws/ecr-lifecycle.json
done
```

**6. RDS (production only).** Create `rollsync-prod`:
- PostgreSQL 16, db.t4g.micro, Single-AZ, 20 GB gp3, storage autoscaling up to 100 GB.
- Master user `rollsync_owner`, with a password from `openssl rand -hex 24`.
- Initial database name `rollsync`.
- The VPC's private subnets, **Public access: No**, security group `rollsync-prod-db`.
- Encryption on, backups kept 7 days, **deletion protection on**.
- Note the endpoint.

Staging needs no RDS: `COMPOSE_PROFILES=localdb` runs a Postgres container on the staging server (step 9).

**7. IAM**

a. **Server roles** `rollsync-stg-ec2` and `rollsync-prod-ec2`, each an EC2 role with:
- the AWS managed policies `AmazonSSMManagedInstanceCore` and `AmazonEC2ContainerRegistryReadOnly`;
- an inline policy from `deploy/aws/iam/ec2-instance-policy.json`, with `<ENVIRONMENT>` set to `staging` or `production`, `<FILES_BUCKET>` set to that environment's bucket, and `<DEPLOY_BUCKET>` and `<ACCOUNT_ID>` filled in.

b. **GitHub role**
```bash
aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com
aws iam create-role --role-name rollsync-github-deploy \
  --assume-role-policy-document file://deploy/aws/iam/github-trust-policy.json
aws iam put-role-policy --role-name rollsync-github-deploy --policy-name deploy \
  --policy-document file://deploy/aws/iam/github-deploy-policy.json
```
Fill in the placeholders in both JSON files before running these.

**8. SES** (start early: AWS takes about a day to answer)
1. Verify the domain `alerts.<domain>` and add its DKIM, SPF and DMARC records.
2. **Request production access.**
3. Set the sender address later in the app, under **Settings**.

**9. `.env` in Parameter Store.** Create one SecureString per environment, `/rollsync/staging/dotenv` and `/rollsync/production/dotenv`.
- Start from `deploy/.env.example`, fill it in, and remove comments and blank lines so it stays under 4 KB.
- The values that matter on AWS:
  ```
  ENV=production                      # or staging
  LOG_FORMAT=json
  PUBLIC_URL=https://app.<domain>     # staging: https://staging.<domain>
  CORS_ORIGINS=[]
  DATABASE_URL=postgresql+asyncpg://rollsync_app:<APP_DB_PASSWORD>@<rds-endpoint>:5432/rollsync
  MIGRATION_DATABASE_URL=postgresql+asyncpg://rollsync_owner:<master-password>@<rds-endpoint>:5432/rollsync
  APP_DB_PASSWORD=<openssl rand -hex 24>
  MFA_ENCRYPTION_KEY=<generate once, never change: it would break everyone's 2FA>
  RECOVERY_CODE_HMAC_KEY=<generate once, never change>
  OPENROUTER_API_KEY=<key>
  FILE_STORE=s3
  S3_BUCKET=rollsync-<ACCOUNT_ID>-files-prod
  AWS_REGION=ap-south-1               # AWS keys stay empty: the server role is used
  MAILER=ses
  IMAGE_REGISTRY=<ACCOUNT_ID>.dkr.ecr.ap-south-1.amazonaws.com
  SITE_ADDRESS=app.<domain>           # staging: staging.<domain>
  BACKUP_DATABASE_URL=postgresql://rollsync_owner:<master-password>@<rds-endpoint>:5432/rollsync   # production
  BACKUP_S3_URI=s3://rollsync-<ACCOUNT_ID>-files-prod/backups                                     # production
  ```
- **Staging** uses its own Postgres container instead of RDS. Change these lines and drop the two `BACKUP_*` lines:
  ```
  COMPOSE_PROFILES=localdb
  POSTGRES_PASSWORD=<openssl rand -hex 24>
  DATABASE_URL=postgresql+asyncpg://rollsync_app:<APP_DB_PASSWORD>@postgres:5432/rollsync
  MIGRATION_DATABASE_URL=postgresql+asyncpg://rollsync:<POSTGRES_PASSWORD>@postgres:5432/rollsync
  S3_BUCKET=rollsync-<ACCOUNT_ID>-files-stg
  ```
- Store it:
  ```bash
  aws ssm put-parameter --name /rollsync/production/dotenv --type SecureString --value file://prod.env --overwrite
  ```
- Then delete `prod.env` from your machine.

**10. EC2.** Launch two servers, one per environment:
- AMI **Ubuntu Server 24.04 LTS (arm64)**, **t4g.small**, gp3 disk (production 30 GB, staging 20 GB), no key pair.
- A public subnet with auto-assign public IP, security group `rollsync-<env>-web`, IAM role `rollsync-<env>-ec2`.
- Under **Advanced**:
  - **Metadata: IMDSv2 required, hop limit 2.** The containers need the hop limit to reach the server role.
  - **User data:** the contents of `deploy/aws/bootstrap-ec2.sh`, with `ROLLSYNC_ENVIRONMENT` set.
- **Tags:** `Name=rollsync-<env>` and **`rollsync-env=staging` / `production`**. The pipeline finds the server by this tag.
- Allocate an Elastic IP for each server and associate it.

**11. DNS** (see "Domain and URLs"; do this **before** the first deploy, so Caddy can get the certificates)
- At the client's DNS provider, add `app` and `staging` `A` records pointing at the two Elastic IPs.
- Check them: `dig +short app.<domain>` and `dig +short staging.<domain>` must return the Elastic IPs.

**12. GitHub** (the `<GITHUB_ORG>` organization)
- **Organization variables:**
  - `AWS_DEPLOY_ROLE_ARN` = `arn:aws:iam::<ACCOUNT_ID>:role/rollsync-github-deploy`;
  - `DEPLOY_BUCKET` = `rollsync-<ACCOUNT_ID>-deploy`.
- **In both repos, environments:**
  - `staging`: no reviewers;
  - `production`: required reviewers (you and/or the client lead).
  - On both: **Deployment branches: `main` only**, and the variable `PUBLIC_URL` (the environment's address).
- **`be-rollsync` → Settings → Actions → General → Access:** "Accessible from repositories in the organization". fe-rollsync uses its shared deploy workflow.
- **Branch protection on `main`** in both repos: require the `checks` status check (from `ci.yml`).

**13. First deploy (backend first: Caddy needs the API)**
1. Open **be-rollsync → Actions → deploy → Run workflow** on `main`. Staging deploys; approve production.
2. Then do the same in **fe-rollsync**.
3. Open `https://staging.<domain>` and `https://app.<domain>`. The first visit takes a few seconds while Caddy gets the certificate.

**14. First admin, per environment:** use Session Manager (EC2 → Connect → Session Manager) and run:
```bash
cd /opt/rollsync && sudo docker compose exec api python -m app.cli create-admin --email <email> --name "<Full Name>"
```

**15. Monitoring**
- **UptimeRobot** (free) watches `https://app.<domain>/api/v1/health/ready`.
- **CloudWatch alarm:** RDS free storage below 2 GB.
- **EC2:** automatic recovery is on by default for t4g.

---

## 5. What happens on every merge to `main`

1. **checks:** the same CI as pull requests. A failure stops everything.
2. **image:** built for arm64 and pushed to ECR as `rollsync-api:<sha>` (web: `rollsync-web:<sha>-staging` and `<sha>-production`).
3. **staging:**
   - The API pipeline uploads `deploy/` to `s3://…-deploy/staging/`.
   - SSM runs `remote-deploy.sh` on the staging server: `.env` from Parameter Store, ECR login, then `deploy.sh`.
   - `deploy.sh` pulls, runs the migrations, applies the DB grants, starts the new containers and checks health. **If health fails, it rolls back to the previous image** and the job goes red.
4. **production:** waits for a reviewer, then does the same on the production server.

Fully automatic production: remove the reviewers from the `production` environment.

## 6. Day to day

| Task | How |
|---|---|
| Shell on a server | EC2 → Connect → **Session Manager** (no SSH or keys) |
| Logs | `cd /opt/rollsync && sudo docker compose logs -f --tail 200 api worker` |
| Change a setting | Update the Parameter Store value, then **Actions → deploy → Run workflow** (the new `.env` is applied on deploy) |
| Roll back | `sudo /opt/rollsync/aws/remote-deploy.sh production api <older-sha>` (web: `web <older-sha>-production`). ECR keeps the last 40 images. |
| Restore the production database | RDS → **Restore to point in time** (any minute in the last 7 days) → point the two DB URLs in Parameter Store at the new endpoint → redeploy |
| Backups | RDS: automatic, every 5 minutes. Production also runs a weekly `pg_dump` to `s3://…-files-prod/backups/` (cron from the bootstrap). |

Never run `docker compose up` by hand on a server. It would start the `latest` tags. Use `remote-deploy.sh`.

## 7. Monthly cost and budget

Mumbai on-demand prices (Dec 2026, approximate: confirm in the AWS pricing calculator). 730 hours a month.

| Service | Size | Production | Staging |
|---|---|---|---|
| EC2 t4g.small ($0.0112/h) | 2 vCPU, 2 GB | $8.18 | $8.18 |
| EBS gp3 ($0.0912/GB) | 30 GB / 20 GB | $2.74 | $1.82 |
| Public IPv4 / Elastic IP ($0.005/h) | 1 per server | $3.65 | $3.65 |
| RDS db.t4g.micro (~$0.021/h) | Single-AZ | $15.33 | — (container) |
| RDS storage gp3 (~$0.131/GB) | 20 GB | $2.62 | — |
| RDS backups | up to the database size | $0 | — |
| S3 Standard ($0.025/GB) | ~10 GB / ~2 GB | $0.25 | $0.05 |
| ECR ($0.10/GB, shared) | ~3 GB | $0.30 | |
| SES ($0.10 per 1,000 emails, shared) | ~3,000 emails | $0.30 | |
| CloudWatch | basic metrics, ≤ 10 alarms | $0 | $0 |
| SSM (Parameter Store, Session Manager, Run Command) | standard tier | $0 | $0 |
| VPC (no NAT), S3 gateway endpoint, IAM, Budgets | | $0 | $0 |
| Data transfer out | first 100 GB a month free | $0 | $0 |
| **Subtotal** | | **$33.37** | **$13.70** |

Avoided on purpose:
- NAT gateway, about $41;
- load balancer, about $20;
- EKS, about $73;
- an RDS for staging, about $18.

### Monthly budget for the client's AWS account (card)

| Line | USD | INR (₹88/$) |
|---|---|---|
| AWS usage (production + staging) | $47.07 | ₹4,142 |
| GST 18% (AWS India accounts) | $8.47 | ₹745 |
| **Expected monthly bill** | **$55.54** | **₹4,887** |
| **Budget to set** (about 15% headroom for growth and price changes) | **$65** | **≈ ₹5,700** |

- **Not on the AWS bill:**
  - OpenRouter (AI slip reading, its own card; set a credit limit there);
  - domain renewal;
  - GitHub (the free plan's 2,000 Actions minutes a month cover the builds);
  - UptimeRobot (free).
- **Later savings:**
  - a 1-year Compute Savings Plan and an RDS reserved instance (no upfront) cut about 30% off EC2 and RDS, about −$9 a month;
  - stopping staging when nobody is testing saves its EC2 hours.
- **When to grow:** at 1 lakh+ rolls, move RDS to db.t4g.small (+~$15). Multi-AZ (automatic database failover) roughly doubles the RDS line.
