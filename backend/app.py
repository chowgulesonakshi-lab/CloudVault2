import os

from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

from aws_storage import list_s3_buckets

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
    except NoCredentialsError:
        return jsonify({
            "error": "AWS credentials are not configured"
        }), 503
    except ClientError as error:
        error_code = error.response.get("Error", {}).get("Code", "Unknown")
        if error_code in {"AccessDenied", "AccessDeniedException", "AllAccessDisabled"}:
            return jsonify({"error": "AWS identity is not allowed to list S3 buckets"}), 403
        return jsonify({"error": "AWS could not complete the S3 bucket request"}), 502
    except BotoCoreError:
        return jsonify({"error": "Unable to communicate with AWS"}), 502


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