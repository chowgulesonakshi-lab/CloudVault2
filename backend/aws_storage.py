"""Small, read-only AWS S3 integration used by CloudVault.

Credentials are resolved through boto3's standard credential provider chain.
Do not put access keys in source code or commit them to the repository.
"""
import os

import boto3


def create_s3_client():
    """Create an S3 client using the runtime's AWS credential provider chain."""
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
    return boto3.client("s3", region_name=region)


def list_s3_buckets(client=None):
    """Return basic bucket metadata without downloading or modifying objects."""
    s3 = client or create_s3_client()
    response = s3.list_buckets()

    return [
        {
            "name": bucket["Name"],
            "created_at": (
                bucket["CreationDate"].isoformat()
                if bucket.get("CreationDate")
                else None
            ),
        }
        for bucket in response.get("Buckets", [])
    ]
