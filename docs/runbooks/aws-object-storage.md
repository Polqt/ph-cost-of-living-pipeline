# AWS S3 development storage

Use this runbook to provision the M7A development and production landing buckets, configure AWS-backed
raw storage, and run the opt-in S3 integration check. No step contacts PSA or DOE. Do not point the
smoke test at a production bucket.

## What the template creates

[`infra/aws/raw-storage.yaml`](../../infra/aws/raw-storage.yaml) is a single CloudFormation stack for
the project AWS account. It creates separate account-suffixed `dev` and `prod` buckets and GitHub OIDC
roles for the `aws-s3-dev` and `aws-s3-prod` GitHub Environments. If the account already has a GitHub
OIDC provider, pass its ARN instead of creating a duplicate.

Each bucket has versioning, bucket-owner-enforced ownership, all S3 Block Public Access controls,
SSE-S3 default encryption, TLS-only access, and a policy requiring `If-None-Match` on object writes.
There is no object-expiration lifecycle. The bucket and its policy are retained if the CloudFormation
stack is deleted. The runtime roles can read and create objects only under the `source=psa/` and
`source=doe/` prefixes in their own environment bucket. They cannot list buckets, administer them, or
delete objects.

AWS conditional writes reject a key that already has a current object; project code reads and compares
the existing bytes before accepting a retry. S3 Versioning provides recovery for administrative
changes, while the create-only request and bucket policy protect landing immutability.

## Provision the stack

Install AWS CLI v2 and authenticate as an account administrator allowed to create CloudFormation,
S3 buckets/policies, IAM roles, and an IAM OIDC provider when one does not already exist. Confirm the
target account before applying:

```powershell
aws sts get-caller-identity
aws iam list-open-id-connect-providers
aws cloudformation validate-template --template-body file://infra/aws/raw-storage.yaml --region ap-southeast-1
```

If `list-open-id-connect-providers` already shows the GitHub provider, copy its ARN and include
`GitHubOidcProviderArn=<existing-provider-arn>` below. Otherwise omit that parameter and the stack
creates the provider. Choose an AWS region supported by the eventual Snowflake account and keep it in
the local settings and GitHub Environment variables.

Review the CloudFormation changeset before accepting it. Bucket names include the AWS account ID to
avoid global-name collisions:

```powershell
aws cloudformation deploy `
  --template-file infra/aws/raw-storage.yaml `
  --stack-name phcol-raw-storage `
  --parameter-overrides GitHubRepository=<owner>/<repository> BucketNamePrefix=phcol-raw `
  --capabilities CAPABILITY_IAM `
  --region ap-southeast-1
```

To preview without applying, add `--no-execute-changeset`, then inspect it with
`aws cloudformation list-change-sets --stack-name phcol-raw-storage` and
`aws cloudformation describe-change-set`. Execute only the reviewed change set. Retrieve the outputs
after deployment:

```powershell
aws cloudformation describe-stacks `
  --stack-name phcol-raw-storage `
  --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" `
  --output table `
  --region ap-southeast-1
```

Wait 15 minutes after first enabling bucket versioning before writing objects; AWS documents a
propagation interval before versioned object operations are fully available.

The stack does not configure GitHub repository environments or deploy application workflows. In
GitHub repository settings, create `aws-s3-dev` and `aws-s3-prod` environments. Set their
`AWS_S3_DEV_BUCKET` / `AWS_S3_DEV_ROLE_ARN` or `AWS_S3_PROD_BUCKET` / `AWS_S3_PROD_ROLE_ARN` variables
as appropriate, plus `AWS_REGION`. Restrict deployment branches in both environments; require manual
approval for production. Only the development role is used by the manual smoke workflow.

## Run locally with an AWS profile

Use an AWS IAM Identity Center profile or another short-lived AWS profile that has `s3:GetObject` and
`s3:PutObject` for the dev bucket's PSA/DOE prefixes. The profile must not have delete or bucket-admin
access. Log in with your configured AWS profile:

```powershell
aws sso login --profile <your-dev-profile>
$env:AWS_PROFILE = "<your-dev-profile>"
```

In `.env`, set `PHCOL_RAW_STORAGE_BACKEND=s3`, `PHCOL_OBJECT_STORAGE_BUCKET` to the stack's dev
bucket output, and `PHCOL_OBJECT_STORAGE_REGION` to the stack region. Remove/comment out
`PHCOL_OBJECT_STORAGE_ENDPOINT_URL`, `PHCOL_OBJECT_STORAGE_ACCESS_KEY_ID`, and
`PHCOL_OBJECT_STORAGE_SECRET_ACCESS_KEY`; those are only for local AIStor. Boto3 will use the AWS
default credential chain (`AWS_PROFILE` locally, OIDC-assumed role credentials in GitHub Actions).
No AWS access key or secret belongs in `.env`, GitHub variables, or GitHub secrets.

Local filesystem and AIStor behavior is unchanged. To switch back, set
`PHCOL_RAW_STORAGE_BACKEND=filesystem` or restore the AIStor endpoint and application credentials.
Replay continues to select its backend from the `file://` or `s3://` run URI.

## Run the AWS integration check

The tests create small, uniquely named objects in the dev bucket and leave them there because the
runtime role cannot delete. They verify conditional collisions, missing-manifest rejection, checksum
failure, and fixture-backed PostgreSQL replay from an S3 landing with the PSA HTTP client faked. They
do not make PSA/DOE requests. Run once as needed; use a separate bucket-administrator maintenance
procedure to remove the probe objects after you have confirmed they are disposable.

With PostgreSQL available and a short-lived AWS profile configured, run:

```powershell
$env:PHCOL_TEST_AWS_S3 = "1"
$env:PHCOL_AWS_S3_TEST_BUCKET = "<account-specific-dev-bucket>"
$env:PHCOL_AWS_S3_TEST_REGION = "ap-southeast-1"
uv run pytest tests/integration/test_aws_s3_storage.py -m aws_s3 -q
Remove-Item Env:PHCOL_TEST_AWS_S3, Env:PHCOL_AWS_S3_TEST_BUCKET, Env:PHCOL_AWS_S3_TEST_REGION
```

The integration test refuses bucket names that do not contain `-dev`. It uses the default AWS
credential chain and fails if no credentials are available. The workflow
[`aws-s3-smoke.yml`](../../.github/workflows/aws-s3-smoke.yml) runs the same check only when manually
dispatched with the protected `aws-s3-dev` environment configured. Ordinary CI never accesses AWS.

## Migrate historical landings

The migration copies only manifest-backed runs whose object names, checksums, and sizes validate.
It leaves the source untouched.
It writes the original payload bytes to the same logical key in the development bucket, verifies each destination object, and writes the original manifest last.
Matching existing objects make reruns safe.
A different object at the destination key is reported as a failure and is never overwritten.

For filesystem landings, configure the destination AWS profile as above and run:

```powershell
uv run --env-file .env phcol migrate-landings `
  --target-bucket <account-specific-dev-bucket> `
  --target-region ap-southeast-1 `
  --source-root data/landing `
  --report data/landing-migration.csv
```

For AIStor landings, configure the source bucket, endpoint, and credentials in the local `.env`, then use `--source-s3`.
The source identity needs `s3:ListBucket` and `s3:GetObject`.
The destination uses the AWS default credential chain and needs `s3:GetObject` and `s3:PutObject` on the dev bucket's `source=psa/` and `source=doe/` prefixes.
Do not add source-list permission to the ordinary AWS runtime role.
Keep the source configuration and AWS destination profile separate.

The CSV report has one row per source object and manifest, with source and destination URIs and a status.
`incomplete` means no valid completion manifest exists, `invalid` means source validation failed, and `failed` means a destination write or verification failed.
`skipped` rows show objects that were not attempted after an earlier failure.
Review every non-`migrated` row, keep the original landings, and rerun after correcting the cause.
The command exits nonzero when any run is not fully migrated.
Start with the development bucket; do not use production for the rehearsal.

## Recovery and teardown

- If a run fails before `manifest.json` is written, replay rejects it as incomplete. Keep it for
  diagnosis; do not hand-write a manifest.
- If an upload result is ambiguous, the adapter reads the target object and compares its bytes. If
  the read is inconclusive (AWS can return 403 for a missing key without `s3:ListBucket`), it retries
  the conditional write once; a conditional conflict is followed by another byte comparison.
- If S3 reports a conditional collision with different bytes, stop and preserve both the run context
  and object. Do not overwrite the key.
- To recover an accidentally changed/deleted object, an authorized operator can use the version ID
  from S3 Versioning. Runtime roles have no delete permission.
- Deleting the CloudFormation stack retains the buckets and their write/TLS policies; it removes the
  workload roles and stops future application access. Do not remove the retained buckets until their
  payloads have been separately reconciled and retention/replay is no longer required.

For local AIStor instructions, see [object storage](object-storage.md).
