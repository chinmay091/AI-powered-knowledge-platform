"""
MinIO/S3 storage client for document file management.
"""
import boto3
from botocore.client import Config
from django.conf import settings


class StorageClient:
    """Handles file upload/download/delete with MinIO (S3-compatible)."""

    def __init__(self):
        self.client = boto3.client(
            's3',
            endpoint_url=f"{'https' if settings.MINIO_USE_SSL else 'http'}://{settings.MINIO_ENDPOINT}",
            aws_access_key_id=settings.MINIO_ACCESS_KEY,
            aws_secret_access_key=settings.MINIO_SECRET_KEY,
            config=Config(signature_version='s3v4'),
            region_name='us-east-1',
        )
        self.bucket = settings.MINIO_BUCKET_NAME
        self._ensure_bucket()

    def _ensure_bucket(self):
        """Create the bucket if it doesn't exist."""
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except Exception:
            self.client.create_bucket(Bucket=self.bucket)

    def upload_file(self, file_obj, file_key: str, content_type: str = 'application/octet-stream'):
        """Upload a file to MinIO.

        Args:
            file_obj: File-like object to upload.
            file_key: The S3 object key (path) for the file.
            content_type: MIME type of the file.
        """
        self.client.upload_fileobj(
            file_obj,
            self.bucket,
            file_key,
            ExtraArgs={'ContentType': content_type}
        )

    def download_file(self, file_key: str, download_path: str):
        """Download a file from MinIO to a local path."""
        self.client.download_file(self.bucket, file_key, download_path)

    def delete_file(self, file_key: str):
        """Delete a file from MinIO."""
        self.client.delete_object(Bucket=self.bucket, Key=file_key)

    def get_presigned_url(self, file_key: str, expires_in: int = 3600) -> str:
        """Generate a presigned URL for temporary file access."""
        return self.client.generate_presigned_url(
            'get_object',
            Params={'Bucket': self.bucket, 'Key': file_key},
            ExpiresIn=expires_in
        )
