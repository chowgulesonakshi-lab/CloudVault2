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
| GET | `/api/aws/s3/buckets/<bucket_name>/savings-simulation` | Build a read-only savings scenario from a bounded S3 inventory scan |

The storage-analysis responses include `recommendations` and `optimization_summary`. The summary reports candidate count, candidate bytes, estimated monthly and annual savings, estimate completeness, target storage class, and `manual_review_only` execution mode.

The full scan is bounded (5,000 objects by default, 10,000 maximum) and explicitly reports whether the scan completed. A partial scan must not be interpreted as a complete bucket inventory.

## AWS permissions

The current read-only workflow needs `s3:ListAllMyBuckets` for bucket discovery and `s3:ListBucket` for inventory on selected buckets. It does not require object download or write permissions.

## Savings simulator

The read-only what-if endpoint compares the storage-capacity cost of an inventory snapshot with hypothetical per-object storage-class assignments.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/savings/simulate` | Compare current and proposed storage-class costs |

Example request:

```json
{
  "objects": [
    {"key": "archive/report.zip", "size_bytes": 1073741824, "storage_class": "STANDARD"}
  ],
  "transitions": {
    "archive/report.zip": "STANDARD_IA"
  },
  "rates": {
    "STANDARD": 0.023,
    "STANDARD_IA": 0.0125
  }
}
```

The `objects` array is a supplied inventory snapshot. `transitions` maps object keys to hypothetical target classes. The optional `rates` object overrides the server's `S3_STORAGE_RATES_USD_PER_GIB_MONTH` configuration for that simulation; omit it to use the server configuration. Rates are USD per GiB-month and must match the relevant region. Example values are illustrative only, not a live quote.

The response includes current and projected monthly/annual capacity costs, net savings (which can be negative), percentage change, per-class inventory totals, missing-rate information, and the proposed changes. If any required rate is missing, the corresponding total and net comparison are `null`, rather than presenting a partial total as complete.

The frontend includes a manual scenario editor for object keys, sizes, current/proposed classes, and pricing assumptions. It does not fetch or mutate S3 objects. The simulator excludes retrieval, request, transfer, minimum-duration, minimum-billable-size, replication, tax, and other charges, so results are estimates rather than guaranteed savings.


## Inventory-driven savings workflow

The inventory-driven endpoint combines the bounded S3 scan, existing optimization review rules, and the savings simulator:

```
GET /api/aws/s3/buckets/<bucket_name>/savings-simulation
```

Optional query parameters:

- `max_objects`: scan cap from 1 to 10,000 (default 5,000).
- `candidate_age_days`: last-modified age threshold from 1 to 3,650 days (default 90).
- `prefix`: limit the scan to an S3 key prefix.

The response includes the scan count and completeness flag, analysis recommendations, a current-versus-proposed simulation, and a manual-review warning. Recommendations are generated only by the existing conservative review rule; the endpoint does not infer access frequency from last-modified timestamps. If the scan cap is reached, the response explicitly identifies the result as a partial inventory and the estimate must not be treated as a whole-bucket result.

The endpoint requires the same read-only S3 listing permissions as inventory scanning. It does not download object bodies or call any S3 write operation. No lifecycle configuration, storage class, or object is changed.


## Lifecycle policy intelligence (M5)

The lifecycle-analysis endpoint reads the bucket's current lifecycle configuration and returns a structured summary of enabled/disabled rules, filters, configured actions, and advisory review recommendations.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/aws/s3/buckets/<bucket_name>/lifecycle-analysis` | Inspect lifecycle rules and identify policy review opportunities |

The analysis highlights disabled rules, rules without actions, bucket-wide rules, and transition-only rules that may warrant a retention review. It does not assume that last-modified timestamps represent access frequency and does not invent retention requirements.

The endpoint requires `s3:GetLifecycleConfiguration` for the selected bucket. It does not require S3 object read or write permissions. A bucket with no lifecycle configuration is returned as a valid state with a recommendation to review retention and access requirements.

**Safety boundary:** M5 is read-only. It does not create, update, or delete lifecycle rules and does not transition or expire objects. Review recommendations with the data owner before making policy changes.
