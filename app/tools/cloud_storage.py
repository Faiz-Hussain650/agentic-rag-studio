"""
Optional: lets the cloud agent read documents from S3.
Only used when S3_BUCKET is set. Needs `pip install boto3` and normal AWS credentials.
"""

import io

MAX_OBJECT_BYTES = 2_000_000


class S3Documents:
    def __init__(self, bucket, prefix=""):
        import boto3

        self.bucket = bucket
        self.prefix = prefix
        self.client = boto3.client("s3")

    def list_objects(self, prefix="", limit=50):
        response = self.client.list_objects_v2(
            Bucket=self.bucket, Prefix=self.prefix + prefix, MaxKeys=max(1, min(limit, 200))
        )
        return [
            {"key": obj["Key"], "size": obj["Size"], "last_modified": obj["LastModified"].isoformat()}
            for obj in response.get("Contents", [])
        ]

    def read_object(self, key, max_chars=8000):
        size = self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        if size > MAX_OBJECT_BYTES:
            raise ValueError(f"object is too big to read inline ({size} bytes)")

        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
        if key.lower().endswith(".pdf"):
            from pypdf import PdfReader

            pages = PdfReader(io.BytesIO(body)).pages
            text = "\n\n".join(page.extract_text() or "" for page in pages)
        else:
            text = body.decode("utf-8", errors="ignore")

        return {"key": key, "content": text[:max_chars], "truncated": len(text) > max_chars}
