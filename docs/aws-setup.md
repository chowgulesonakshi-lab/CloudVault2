# AWS S3 setup for CloudVault 2

CloudVault uses Boto3's standard credential provider chain. Do not place AWS
access keys in source code, commit them to Git, or share them in screenshots/chat.

## Configure a local profile

Install AWS CLI v2 if needed:
https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html

In PowerShell:

```powershell
aws --version
aws configure
```

Enter credentials for a dedicated IAM identity (not the AWS root user), a default
region such as `ap-south-1`, and `json` output. For a named profile:

```powershell
aws configure --profile cloudvault
$env:AWS_PROFILE = "cloudvault"
```

Verify the active identity and bucket listing:

```powershell
aws sts get-caller-identity
aws s3api list-buckets
```

## Minimum read-only IAM permissions

Attach a policy to that IAM identity. Replace `YOUR_BUCKET_NAME` with each
bucket CloudVault should inspect. Bucket listing is account-scoped.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ListBuckets",
      "Effect": "Allow",
      "Action": "s3:ListAllMyBuckets",
      "Resource": "*"
    },
    {
      "Sid": "InspectSelectedBuckets",
      "Effect": "Allow",
      "Action": [
        "s3:ListBucket",
        "s3:GetLifecycleConfiguration"
      ],
      "Resource": ["arn:aws:s3:::YOUR_BUCKET_NAME"]
    }
  ]
}
```

Do not grant write/delete permissions for the current CloudVault analysis features.
Bucket policies, organization policies, permission boundaries, and SCPs can still
deny access even when this identity policy allows it.

## Configure and start CloudVault

Copy `backend/.env.example` to `backend/.env`. Set `AWS_REGION`; set
`AWS_PROFILE` only when using a named profile. The backend .env is gitignored.

Restart Flask after changing environment variables:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python app.py
```

Verify the backend-to-AWS connection:

```powershell
Invoke-RestMethod http://localhost:5000/api/aws/s3/buckets
```

A successful response includes `count` and `buckets`. An empty bucket list
means the AWS identity connected successfully but has no visible buckets.

## Troubleshooting

- **503:** Credentials missing/incomplete. Run `aws configure`; restart Flask.
- **401:** Invalid or expired credentials. Check `aws sts get-caller-identity`.
- **403:** Check `s3:ListAllMyBuckets`, `s3:ListBucket`, lifecycle permissions,
  bucket policies, and organization-level restrictions.
- **502:** Check internet connectivity and region configuration.

## Cost and safety

S3 LIST and lifecycle configuration API requests may incur request charges under
AWS pricing. Start with a small test bucket and keep scan limits conservative.
CloudVault lists object metadata only; it does not download object bodies or
change storage classes.
