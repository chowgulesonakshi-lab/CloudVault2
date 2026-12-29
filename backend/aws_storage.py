"""Read-only AWS S3 discovery and inventory helpers.

Credentials are resolved through boto3's standard credential provider chain.
Do not put access keys in source code or commit them to the repository.
"""
import os

import boto3
from botocore.exceptions import ClientError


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


def list_s3_objects(
    bucket_name,
    max_keys=100,
    continuation_token=None,
    prefix=None,
    client=None,
):
    """Return one bounded page of S3 object metadata; never read object bodies."""
    if not 1 <= max_keys <= 1000:
        raise ValueError("max_keys must be between 1 and 1000")

    s3 = client or create_s3_client()
    params = {"Bucket": bucket_name, "MaxKeys": max_keys}

    if continuation_token:
        params["ContinuationToken"] = continuation_token
    if prefix:
        params["Prefix"] = prefix

    response = s3.list_objects_v2(**params)
    objects = [
        {
            "key": item["Key"],
            "size_bytes": item["Size"],
            "last_modified": (
                item["LastModified"].isoformat()
                if item.get("LastModified")
                else None
            ),
            "storage_class": item.get("StorageClass", "STANDARD"),
        }
        for item in response.get("Contents", [])
    ]

    return {
        "objects": objects,
        "object_count": len(objects),
        "page_size_bytes": sum(item["size_bytes"] for item in objects),
        "is_truncated": response.get("IsTruncated", False),
        "next_continuation_token": response.get("NextContinuationToken"),
    }


def scan_s3_bucket_objects(
    bucket_name,
    max_objects=5000,
    prefix=None,
    client=None,
):
    """Scan a bounded number of object metadata records across S3 pages.

    The scan never downloads object bodies. It stops at max_objects and reports
    whether the bucket/prefix was fully scanned. Callers should keep the cap
    conservative because every page requires an S3 ListObjectsV2 request.
    """
    if not 1 <= max_objects <= 10000:
        raise ValueError("max_objects must be between 1 and 10000")

    s3 = client or create_s3_client()
    objects = []
    continuation_token = None
    seen_tokens = set()
    pages_scanned = 0
    has_more = False

    while len(objects) < max_objects:
        page_limit = min(1000, max_objects - len(objects))
        page = list_s3_objects(
            bucket_name=bucket_name,
            max_keys=page_limit,
            continuation_token=continuation_token,
            prefix=prefix,
            client=s3,
        )
        pages_scanned += 1
        objects.extend(page["objects"])

        if not page["is_truncated"]:
            has_more = False
            break

        next_token = page["next_continuation_token"]
        if not next_token or next_token in seen_tokens:
            raise RuntimeError("S3 returned a missing or repeated continuation token")
        seen_tokens.add(next_token)
        continuation_token = next_token
        has_more = True

    return {
        "objects": objects,
        "object_count": len(objects),
        "total_size_bytes": sum(item["size_bytes"] for item in objects),
        "pages_scanned": pages_scanned,
        "scan_complete": not has_more,
        "limit_reached": has_more and len(objects) >= max_objects,
    }


def get_s3_lifecycle_configuration(bucket_name, client=None):
    """Read a bucket lifecycle configuration without changing the bucket."""
    s3 = client or create_s3_client()
    try:
        return s3.get_bucket_lifecycle_configuration(Bucket=bucket_name)
    except ClientError as error:
        # A bucket without lifecycle rules is a valid, analyzable state.
        code = error.response.get("Error", {}).get("Code")
        if code == "NoSuchLifecycleConfiguration":
            return {"Rules": []}
        raise


def get_s3_bucket_region(bucket_name, client=None):
    """Return the bucket's actual AWS region (S3 null location means us-east-1)."""
    s3 = client or create_s3_client()
    response = s3.get_bucket_location(Bucket=bucket_name)
    return response.get("LocationConstraint") or "us-east-1"
