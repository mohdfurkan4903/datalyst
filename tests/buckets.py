"""A storage server that speaks S3, on this computer."""

import socket
from contextlib import contextmanager

import boto3
from moto.server import ThreadedMotoServer

KEYS = {"access_key": "test-key", "secret_key": "test-secret"}


@contextmanager
def storage():
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    try:
        yield Storage(f"http://127.0.0.1:{port}")
    finally:
        server.stop()


class Storage:
    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            region_name="us-east-1",
            aws_access_key_id="test-key",
            aws_secret_access_key="test-secret",
        )

    def bucket(self, name: str) -> dict:
        self.client.create_bucket(Bucket=name)
        return {"bucket": name, "endpoint": self.endpoint, **KEYS}

    def put(self, bucket: str, files: dict[str, bytes | str]) -> None:
        for key, content in files.items():
            body = content.encode() if isinstance(content, str) else content
            self.client.put_object(Bucket=bucket, Key=key, Body=body)

    def delete(self, bucket: str, key: str) -> None:
        self.client.delete_object(Bucket=bucket, Key=key)
