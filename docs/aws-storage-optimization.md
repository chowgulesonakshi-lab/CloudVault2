# AWS S3 Storage Optimization

CloudVault2's S3 analysis is read-only. It inventories object metadata and produces review candidates; it does not transition, delete, or otherwise modify S3 objects.

## Configure regional storage rates

Set `S3_STORAGE_RATES_USD_PER_GIB_MONTH` to current USD/GiB-month rates for the bucket's AWS region. Do not copy example prices into production without checking current regional pricing.

Example for local development only:

```powershell
$env:S3_STORAGE_RATES_USD_PER_GIB_MONTH = '{"STANDARD":0.023,"STANDARD_IA":0.0125}'
```

The values above are illustrative configuration values, not a live quote. If a required rate is missing, CloudVault2 returns `null` for the affected estimate and identifies the missing rate classes.

## Optimization candidate rule

The first optimization rule flags an S3 Standard object for **manual review** when:

- Its last-modified age meets the configured threshold (90 days by default).
- Its size is at least 128 KiB.
- Standard-IA has a configured rate lower than Standard, or the rate comparison is unavailable.

When both rates are available, the API estimates gross storage-capacity savings:

```
(object size in GiB) * (Standard rate - Standard-IA rate)
```

Annual savings are a simple 12-month projection. These estimates exclude retrieval requests, data transfer, monitoring, minimum-duration effects beyond the age guard, taxes, replication, and other AWS charges. Last-modified time is not access history; confirm access patterns and retrieval economics before making a change.

If Standard-IA is not cheaper under the configured rates, the object is not returned as a candidate.

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/aws/s3/buckets` | Discover buckets |
| GET | `/api/aws/s3/buckets/<bucket_name>/objects` | Read one paginated metadata page |
| GET | `/api/aws/s3/buckets/<bucket_name>/storage-analysis` | Analyze one page |
| GET | `/api/aws/s3/buckets/<bucket_name>/full-storage-analysis` | Run a bounded multi-page scan |

The storage-analysis responses include `recommendations` and `optimization_summary`. The summary reports candidate count, candidate bytes, estimated monthly and annual savings, estimate completeness, target storage class, and `manual_review_only` execution mode.

The full scan is bounded (5,000 objects by default, 10,000 maximum) and explicitly reports whether the scan completed. A partial scan must not be interpreted as a complete bucket inventory.

## AWS permissions

The current read-only workflow needs `s3:ListAllMyBuckets` for bucket discovery and `s3:ListBucket` for inventory on selected buckets. It does not require object download or write permissions.
