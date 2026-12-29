import json
import os

from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv
from botocore.exceptions import (BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError)
from urllib.error import URLError, HTTPError

from aws_storage import (
    list_s3_buckets, list_s3_objects, scan_s3_bucket_objects,
    get_s3_lifecycle_configuration, get_s3_bucket_region,
)
from storage_intelligence import analyze_storage_page, load_storage_rates
from savings_simulator import simulate_storage_scenario
from lifecycle_intelligence import analyze_lifecycle_configuration

# Public AWS Price List lookup. Prices are informational USD per GB-month.
_S3_PRICE_CACHE = {}
_S3_PRICE_CACHE_TTL_SECONDS = 86400

def fetch_s3_storage_rates(region, requested_classes, force_refresh=False):
    """Fetch current regional S3 storage rates from AWS's public offer files."""
    import time
    from urllib.request import urlopen

    if not isinstance(region, str) or not region.strip():
        raise ValueError("A bucket region is required to retrieve regional S3 prices.")
    region = region.strip()
    classes = {str(value).upper() for value in requested_classes}
    cache_key = (region, tuple(sorted(classes)))
    cached = _S3_PRICE_CACHE.get(cache_key)
    if cached and not force_refresh and time.time() - cached["fetched_at"] < _S3_PRICE_CACHE_TTL_SECONDS:
        payload = dict(cached["payload"])
        payload["cache_status"] = "cached"
        return payload

    base = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/current"
    with urlopen(base + "/region_index.json", timeout=15) as response:
        region_index = json.loads(response.read().decode("utf-8"))
    region_info = region_index.get("regions", {}).get(region)
    if not region_info:
        raise ValueError("AWS does not publish an S3 price list for region " + region)
    # AWS region_index.json identifies regional files by currentVersionUrl;
    # it does not contain a human-readable region name.
    offer_path = region_info.get("currentVersionUrl") or region_info.get("versionUrl")
    if offer_path:
        offer_url = "https://pricing.us-east-1.amazonaws.com" + offer_path
    else:
        # Compatibility fallback for older index formats.
        offer_url = base + "/" + region + "/index.json"

    with urlopen(offer_url, timeout=30) as response:
        offer = json.loads(response.read().decode("utf-8"))

    # The regional offer file contains the authoritative AWS location label
    # on its storage products (for example, "Asia Pacific (Mumbai)").
    location = next(
        (
            product.get("attributes", {}).get("location")
            for product in offer.get("products", {}).values()
            if product.get("productFamily") == "Storage"
            and product.get("attributes", {}).get("locationType") == "AWS Region"
            and product.get("attributes", {}).get("location")
        ),
        None,
    )
    if not location:
        raise ValueError(
            "AWS regional price list did not contain a regional storage location."
        )

    volume_map = {
        "STANDARD": {"Standard"},
        "STANDARD_IA": {"Standard - Infrequent Access"},
        "ONEZONE_IA": {"One Zone - Infrequent Access"},
        "INTELLIGENT_TIERING": {"Intelligent-Tiering"},
        "GLACIER": {"Amazon Glacier"},
        "GLACIER_IR": {"Glacier Instant Retrieval"},
        "DEEP_ARCHIVE": {"Glacier Deep Archive"},
        "REDUCED_REDUNDANCY": {"Reduced Redundancy"},
    }
    rates = {}
    matched = {}
    for sku, product in offer.get("products", {}).items():
        attrs = product.get("attributes", {})
        if product.get("productFamily") != "Storage":
            continue
        if attrs.get("location") != location or attrs.get("locationType") != "AWS Region":
            continue
        volume_type = attrs.get("volumeType")
        for storage_class in classes:
            if volume_type not in volume_map.get(storage_class, set()):
                continue
            for term in offer.get("terms", {}).get("OnDemand", {}).get(sku, {}).values():
                for dimension in term.get("priceDimensions", {}).values():
                    unit = str(dimension.get("unit", "")).lower()
                    if unit not in {"gb-mo", "gb-month"}:
                        continue
                    if dimension.get("beginRange", "0") != "0":
                        continue
                    usd = dimension.get("pricePerUnit", {}).get("USD")
                    try:
                        rate = float(usd)
                    except (TypeError, ValueError):
                        continue
                    if rate <= 0:
                        continue
                    # Prefer the base storage tier; avoid request/overhead SKUs.
                    usage = attrs.get("usagetype", "")
                    if "TimedStorage" not in usage:
                        continue
                    matched.setdefault(storage_class, []).append(rate)
    for storage_class, values in matched.items():
        # Multiple availability/usage SKUs can describe the same class. Keep
        # the lowest matching base-tier rate and disclose the tier assumption.
        rates[storage_class] = min(values) * ((1024 ** 3) / 1_000_000_000)

    missing = sorted(classes - set(rates))
    payload = {
        "region": region,
        "location": location,
        "currency": "USD",
        "unit": "GiB-month",
        "rates": rates,
        "missing_storage_classes": missing,
        "source": "AWS Price List Bulk API · AmazonS3 current offer file",
        "published_at": offer.get("publicationDate"),
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cache_ttl_seconds": _S3_PRICE_CACHE_TTL_SECONDS,
        "cache_status": "refreshed",
        "pricing_note": "AWS publishes decimal GB-month prices; rates are converted to GiB-month for the simulator. Uses the first published storage tier. Higher-volume tier discounts, retrieval, requests, minimum-duration charges, minimum billable sizes and taxes are not included.",
    }
    _S3_PRICE_CACHE[cache_key] = {"fetched_at": time.time(), "payload": payload}
    return payload

load_dotenv()

app = Flask(__name__)
CORS(app)

# Database configuration
from sqlalchemy.engine import URL

database_url = os.getenv("DATABASE_URL")

if database_url:
    database_url = database_url.replace(
        "postgresql://",
        "postgresql+psycopg2://",
        1
    )

elif os.getenv("POSTGRES_PASSWORD"):
    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=os.getenv("POSTGRES_USER", "postgres"),
        password=os.getenv("POSTGRES_PASSWORD"),
        host=os.getenv("POSTGRES_HOST", "localhost"),
        port=int(os.getenv("POSTGRES_PORT", "5432")),
        database=os.getenv("POSTGRES_DB", "cloudvault")
    )

else:
    database_url = "sqlite://"

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# File storage configuration
UPLOAD_FOLDER = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "storage",
    "documents"
)

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER


# Database model
class Document(db.Model):
    __tablename__ = "documents"

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    filename = db.Column(
        db.String(255),
        nullable=False
    )

    file_path = db.Column(
        db.String(500),
        nullable=False
    )

    file_size = db.Column(
        db.Integer,
        nullable=False
    )

    content_type = db.Column(
        db.String(100)
    )

    status = db.Column(
        db.String(50),
        default="AVAILABLE"
    )

    uploaded_at = db.Column(
        db.DateTime,
        server_default=db.func.now()
    )


# AWS storage discovery (read-only)
@app.route("/api/aws/s3/buckets", methods=["GET"])
def get_s3_buckets():
    """List buckets available to the configured AWS identity."""
    try:
        buckets = list_s3_buckets()
        return jsonify({"buckets": buckets, "count": len(buckets)})
    except (NoCredentialsError, PartialCredentialsError):
        return jsonify({"error": "AWS credentials are missing or incomplete. Run 'aws configure' or set AWS_PROFILE, then restart the backend."}), 503
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "Unknown")
        if error_code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
            return jsonify({"error": "AWS credentials were found, but this identity cannot list buckets. Grant s3:ListAllMyBuckets and the required bucket-level permissions."}), 403
        if error_code in {"InvalidAccessKeyId", "SignatureDoesNotMatch", "ExpiredToken", "InvalidToken"}:
            return jsonify({"error": f"AWS rejected the configured credentials ({error_code}). Check the active profile and renew temporary credentials if applicable."}), 401
        return jsonify({"error": f"AWS could not complete the S3 bucket request ({error_code})"}), 502
    except BotoCoreError:
        return jsonify({"error": "Could not reach AWS. Check internet connectivity and the configured AWS region."}), 502



# Read-only S3 object inventory. Results are deliberately paginated.
@app.route("/api/aws/s3/buckets/<bucket_name>/objects", methods=["GET"])
def get_s3_bucket_objects(bucket_name):
    """Return one bounded page of object metadata for an S3 bucket."""
    try:
        try:
            max_keys = int(request.args.get("max_keys", "100"))
        except (TypeError, ValueError):
            return jsonify({"error": "max_keys must be an integer between 1 and 1000"}), 400

        if not 1 <= max_keys <= 1000:
            return jsonify({"error": "max_keys must be between 1 and 1000"}), 400

        inventory = list_s3_objects(
            bucket_name=bucket_name,
            max_keys=max_keys,
            continuation_token=request.args.get("continuation_token"),
            prefix=request.args.get("prefix"),
        )
        return jsonify({
            "bucket": bucket_name,
            **inventory,
        })
    except NoCredentialsError:
        return jsonify({"error": "AWS credentials are not configured"}), 503
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "Unknown")
        if error_code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
            return jsonify({"error": "AWS identity is not allowed to list objects in this bucket"}), 403
        if error_code in {"NoSuchBucket", "NotFound"}:
            return jsonify({"error": "S3 bucket was not found"}), 404
        if error_code in {"InvalidToken", "InvalidArgument"}:
            return jsonify({"error": "The continuation token or request parameters are invalid"}), 400
        return jsonify({"error": "AWS could not complete the S3 object inventory request"}), 502
    except BotoCoreError:
        return jsonify({"error": "Unable to communicate with AWS"}), 502
    except ValueError as error:
        return jsonify({"error": str(error)}), 400


# Page-scoped storage analysis and configurable cost estimates.
@app.route("/api/aws/s3/buckets/<bucket_name>/storage-analysis", methods=["GET"])
def get_s3_storage_analysis(bucket_name):
    """Analyze one bounded page of object metadata; this is not a full-bucket scan."""
    try:
        try:
            max_keys = int(request.args.get("max_keys", "100"))
            candidate_age_days = int(request.args.get("candidate_age_days", "90"))
        except (TypeError, ValueError):
            return jsonify({"error": "max_keys and candidate_age_days must be integers"}), 400

        if not 1 <= max_keys <= 1000:
            return jsonify({"error": "max_keys must be between 1 and 1000"}), 400
        if not 1 <= candidate_age_days <= 3650:
            return jsonify({"error": "candidate_age_days must be between 1 and 3650"}), 400

        inventory = list_s3_objects(
            bucket_name=bucket_name,
            max_keys=max_keys,
            continuation_token=request.args.get("continuation_token"),
            prefix=request.args.get("prefix"),
        )
        analysis = analyze_storage_page(
            inventory["objects"],
            rates=load_storage_rates(),
            region=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION"),
            candidate_age_days=candidate_age_days,
        )
        return jsonify({
            "bucket": bucket_name,
            "region": region,
            "inventory": {
                "is_truncated": inventory["is_truncated"],
                "next_continuation_token": inventory["next_continuation_token"],
            },
            "analysis": analysis,
        })
    except NoCredentialsError:
        return jsonify({"error": "AWS credentials are not configured"}), 503
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "Unknown")
        if error_code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
            return jsonify({"error": "AWS identity is not allowed to list objects in this bucket"}), 403
        if error_code in {"NoSuchBucket", "NotFound"}:
            return jsonify({"error": "S3 bucket was not found"}), 404
        if error_code in {"InvalidToken", "InvalidArgument"}:
            return jsonify({"error": "The continuation token or request parameters are invalid"}), 400
        return jsonify({"error": "AWS could not complete the S3 storage analysis request"}), 502
    except BotoCoreError:
        return jsonify({"error": "Unable to communicate with AWS"}), 502
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        return jsonify({"error": str(error)}), 400


# Bounded whole-bucket/prefix analysis across inventory pages.
@app.route("/api/aws/s3/buckets/<bucket_name>/full-storage-analysis", methods=["GET"])
def get_full_s3_storage_analysis(bucket_name):
    """Analyze up to max_objects across pages and explicitly report scan completeness."""
    try:
        try:
            max_objects = int(request.args.get("max_objects", "5000"))
            candidate_age_days = int(request.args.get("candidate_age_days", "90"))
        except (TypeError, ValueError):
            return jsonify({"error": "max_objects and candidate_age_days must be integers"}), 400

        if not 1 <= max_objects <= 10000:
            return jsonify({"error": "max_objects must be between 1 and 10000"}), 400
        if not 1 <= candidate_age_days <= 3650:
            return jsonify({"error": "candidate_age_days must be between 1 and 3650"}), 400

        inventory = scan_s3_bucket_objects(
            bucket_name=bucket_name,
            max_objects=max_objects,
            prefix=request.args.get("prefix"),
        )
        analysis = analyze_storage_page(
            inventory["objects"],
            rates=load_storage_rates(),
            region=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION"),
            candidate_age_days=candidate_age_days,
        )
        analysis["scope"] = "bounded_bucket_scan" if inventory["scan_complete"] else "partial_bucket_scan"
        analysis["assumptions"] = [
            item for item in analysis["assumptions"]
            if not item.startswith("Analysis covers only the supplied inventory page")
        ]
        analysis["assumptions"].append(
            "Analysis covers all objects in the requested bucket/prefix only when scan_complete is true; otherwise it covers the scanned subset."
        )
        return jsonify({
            "bucket": bucket_name,
            "inventory": {
                "object_count": inventory["object_count"],
                "total_size_bytes": inventory["total_size_bytes"],
                "pages_scanned": inventory["pages_scanned"],
                "scan_complete": inventory["scan_complete"],
                "limit_reached": inventory["limit_reached"],
            },
            "analysis": analysis,
        })
    except NoCredentialsError:
        return jsonify({"error": "AWS credentials are not configured"}), 503
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "Unknown")
        if error_code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
            return jsonify({"error": "AWS identity is not allowed to list objects in this bucket"}), 403
        if error_code in {"NoSuchBucket", "NotFound"}:
            return jsonify({"error": "S3 bucket was not found"}), 404
        if error_code in {"InvalidToken", "InvalidArgument"}:
            return jsonify({"error": "The continuation token or request parameters are invalid"}), 400
        return jsonify({"error": "AWS could not complete the S3 full storage analysis request"}), 502
    except BotoCoreError:
        return jsonify({"error": "Unable to communicate with AWS"}), 502
    except (ValueError, TypeError, RuntimeError, json.JSONDecodeError) as error:
        return jsonify({"error": str(error)}), 400


# Inventory-driven, read-only savings scenario built from a bounded S3 scan.
@app.route("/api/aws/s3/buckets/<bucket_name>/savings-simulation", methods=["GET"])
def get_inventory_savings_simulation(bucket_name):
    """Build a what-if savings scenario from real S3 object metadata."""
    try:
        try:
            max_objects = int(request.args.get("max_objects", "5000"))
            candidate_age_days = int(request.args.get("candidate_age_days", "90"))
        except (TypeError, ValueError):
            return jsonify({"error": "max_objects and candidate_age_days must be integers"}), 400

        if not 1 <= max_objects <= 10000:
            return jsonify({"error": "max_objects must be between 1 and 10000"}), 400
        if not 1 <= candidate_age_days <= 3650:
            return jsonify({"error": "candidate_age_days must be between 1 and 3650"}), 400

        inventory = scan_s3_bucket_objects(
            bucket_name=bucket_name,
            max_objects=max_objects,
            prefix=request.args.get("prefix"),
        )
        rates = load_storage_rates()
        region = get_s3_bucket_region(bucket_name)
        analysis = analyze_storage_page(
            inventory["objects"],
            rates=rates,
            region=region,
            candidate_age_days=candidate_age_days,
        )
        analysis["scope"] = (
            "bounded_bucket_scan" if inventory["scan_complete"] else "partial_bucket_scan"
        )
        analysis["assumptions"] = [
            item for item in analysis["assumptions"]
            if not item.startswith("Analysis covers only the supplied inventory page")
        ]
        analysis["assumptions"].append(
            "Analysis covers all objects in the requested bucket/prefix only when scan_complete is true; otherwise it covers the scanned subset."
        )
        transitions = {
            item["key"]: item["suggested_review"]
            for item in analysis["recommendations"]
            if item.get("key") and item.get("suggested_review")
        }
        simulation = simulate_storage_scenario(
            objects=inventory["objects"],
            transitions=transitions,
            rates=rates,
            region=region,
        )

        return jsonify({
            "bucket": bucket_name,
            "inventory": {
                "object_count": inventory["object_count"],
                "total_size_bytes": inventory["total_size_bytes"],
                "pages_scanned": inventory["pages_scanned"],
                "scan_complete": inventory["scan_complete"],
                "limit_reached": inventory["limit_reached"],
                "prefix": request.args.get("prefix"),
                "max_objects": max_objects,
            },
            "analysis": analysis,
            "simulation": simulation,
            "review": {
                "proposed_transition_count": len(transitions),
                "execution_mode": "manual_review_only",
                "warning": (
                    "This scenario covers only the scanned subset because the scan limit was reached."
                    if not inventory["scan_complete"] else
                    "Review access patterns, retrieval costs, and lifecycle constraints before acting."
                ),
            },
        })
    except NoCredentialsError:
        return jsonify({"error": "AWS credentials are not configured"}), 503
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "Unknown")
        if error_code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
            return jsonify({"error": "AWS identity is not allowed to list objects in this bucket"}), 403
        if error_code in {"NoSuchBucket", "NotFound"}:
            return jsonify({"error": "S3 bucket was not found"}), 404
        if error_code in {"InvalidToken", "InvalidArgument"}:
            return jsonify({"error": "The S3 inventory request parameters are invalid"}), 400
        return jsonify({"error": "AWS could not complete the inventory savings simulation"}), 502
    except BotoCoreError:
        return jsonify({"error": "Unable to communicate with AWS"}), 502
    except (ValueError, TypeError, RuntimeError, json.JSONDecodeError) as error:
        return jsonify({"error": str(error)}), 400



# Read-only S3 lifecycle policy inspection and recommendations.
@app.route("/api/aws/s3/buckets/<bucket_name>/lifecycle-analysis", methods=["GET"])
def get_s3_lifecycle_analysis(bucket_name):
    """Inspect existing lifecycle rules and return advisory recommendations."""
    try:
        configuration = get_s3_lifecycle_configuration(bucket_name)
        analysis = analyze_lifecycle_configuration(configuration)
        return jsonify({
            "bucket": bucket_name,
            "analysis": analysis,
        })
    except NoCredentialsError:
        return jsonify({"error": "AWS credentials are not configured"}), 503
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "Unknown")
        if error_code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
            return jsonify({"error": "AWS identity is not allowed to read this bucket's lifecycle configuration"}), 403
        if error_code in {"NoSuchBucket", "NotFound"}:
            return jsonify({"error": "S3 bucket was not found"}), 404
        return jsonify({"error": "AWS could not retrieve the S3 lifecycle configuration"}), 502
    except BotoCoreError:
        return jsonify({"error": "Unable to communicate with AWS"}), 502
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400


# Read-only what-if savings simulation using a supplied inventory snapshot.
@app.route("/api/savings/simulate", methods=["POST"])
def post_savings_simulation():
    """Compare current storage costs with hypothetical class assignments."""
    try:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "Request body must be a JSON object"}), 400
        if "objects" not in payload or "transitions" not in payload:
            return jsonify({"error": "objects and transitions are required"}), 400

        result = simulate_storage_scenario(
            objects=payload["objects"],
            transitions=payload["transitions"],
            rates=(
                payload["rates"]
                if "rates" in payload
                else load_storage_rates()
            ),
            region=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION"),
        )
        return jsonify({"simulation": result})
    except (ValueError, TypeError) as error:
        return jsonify({"error": str(error)}), 400
    except (json.JSONDecodeError,):
        return jsonify({"error": "Invalid JSON request body"}), 400



@app.route("/api/pricing/s3", methods=["GET"])
def get_s3_pricing():
    """Return current public S3 storage rates for a region and requested classes."""
    region = request.args.get("region", "").strip()
    classes = [item.strip().upper() for item in request.args.get("classes", "").split(",") if item.strip()]
    if not region or not classes:
        return jsonify({"error": "region and at least one storage class are required"}), 400
    try:
        force_refresh = request.args.get("refresh", "").strip().lower() in {"1", "true", "yes"}
        return jsonify(fetch_s3_storage_rates(region, classes, force_refresh=force_refresh))
    except (URLError, HTTPError, TimeoutError) as error:
        return jsonify({"error": "Could not retrieve AWS's current S3 price list: " + str(error)}), 502
    except (ValueError, KeyError, json.JSONDecodeError) as error:
        return jsonify({"error": str(error)}), 502

# Home route
@app.route("/", methods=["GET"])
def home():
    return jsonify({
        "message": "Welcome to CloudVault API"
    })


# Health check
@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({
        "status": "UP",
        "service": "CloudVault API"
    })


# Upload document
@app.route("/api/documents/upload", methods=["POST"])
def upload_document():

    if "file" not in request.files:
        return jsonify({
            "error": "No file provided"
        }), 400

    file = request.files["file"]

    if file.filename == "":
        return jsonify({
            "error": "No file selected"
        }), 400

    filename = secure_filename(file.filename)

    file_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        filename
    )

    file.save(file_path)

    file_size = os.path.getsize(file_path)

    document = Document(
        filename=filename,
        file_path=file_path,
        file_size=file_size,
        content_type=file.content_type,
        status="AVAILABLE"
    )

    db.session.add(document)
    db.session.commit()

    return jsonify({
        "message": "Document uploaded successfully",
        "document": {
            "id": document.id,
            "filename": document.filename,
            "file_size": document.file_size,
            "content_type": document.content_type,
            "status": document.status
        }
    }), 201


# Get all documents
@app.route("/api/documents", methods=["GET"])
def get_documents():

    documents = Document.query.order_by(
        Document.uploaded_at.desc()
    ).all()

    return jsonify([
        {
            "id": document.id,
            "filename": document.filename,
            "file_size": document.file_size,
            "content_type": document.content_type,
            "status": document.status,
            "uploaded_at": document.uploaded_at
        }
        for document in documents
    ])


# Download document
@app.route(
    "/api/documents/<int:document_id>/download",
    methods=["GET"]
)
def download_document(document_id):

    document = Document.query.get_or_404(document_id)

    if not os.path.exists(document.file_path):
        return jsonify({
            "error": "File not found"
        }), 404

    return send_file(
        document.file_path,
        as_attachment=True,
        download_name=document.filename,
        mimetype=document.content_type
    )


# Delete document
@app.route("/api/documents/<int:document_id>", methods=["DELETE"])
def delete_document(document_id):

    document = Document.query.get_or_404(document_id)

    if os.path.exists(document.file_path):
        os.remove(document.file_path)

    db.session.delete(document)
    db.session.commit()

    return jsonify({
        "message": "Document deleted successfully",
        "document_id": document_id
    })


# Start application
if __name__ == "__main__":

    if not app.config["SQLALCHEMY_DATABASE_URI"]:
        raise RuntimeError(
            "DATABASE_URL is required to start CloudVault."
        )

    with app.app_context():
        db.create_all()

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False
    )