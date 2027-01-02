"""Test doubles for the R2 and Firestore migration tests."""

from __future__ import annotations

import copy
import hashlib
import io

from botocore.exceptions import ClientError


class FakeR2Client:
    """A small in-memory S3/R2 client with conditional-write ETags."""

    def __init__(self) -> None:
        self.objects: dict[str, dict[str, object]] = {}
        self.put_calls: list[dict[str, object]] = []
        self.conflict_once: set[str] = set()

    @staticmethod
    def _error(code: str, status: int) -> None:
        raise ClientError(
            {
                "Error": {"Code": code, "Message": code},
                "ResponseMetadata": {"HTTPStatusCode": status},
            },
            "R2Operation",
        )

    @staticmethod
    def _etag(data: bytes) -> str:
        return '"' + hashlib.md5(data).hexdigest() + '"'

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs):
        existing = self.objects.get(Key)
        if Key in self.conflict_once:
            self.conflict_once.remove(Key)
            self._error("PreconditionFailed", 412)
        if kwargs.get("IfNoneMatch") == "*" and existing is not None:
            self._error("PreconditionFailed", 412)
        if_match = kwargs.get("IfMatch")
        if if_match is not None:
            if existing is None or existing.get("etag") != if_match:
                self._error("PreconditionFailed", 412)
        data = bytes(Body)
        etag = self._etag(data)
        self.objects[Key] = {
            "data": data,
            "etag": etag,
            "content_type": kwargs.get("ContentType"),
            "content_encoding": kwargs.get("ContentEncoding"),
        }
        self.put_calls.append(
            {
                "Key": Key,
                "IfMatch": if_match,
                "IfNoneMatch": kwargs.get("IfNoneMatch"),
            }
        )
        return {"ETag": etag}

    def get_object(self, Bucket: str, Key: str):
        item = self.objects.get(Key)
        if item is None:
            self._error("NoSuchKey", 404)
        return {
            "Body": io.BytesIO(item["data"]),  # type: ignore[arg-type]
            "ETag": item.get("etag"),
            "ContentType": item.get("content_type"),
            "ContentEncoding": item.get("content_encoding"),
        }

    def delete_object(self, Bucket: str, Key: str):
        self.objects.pop(Key, None)
        return {}

    def list_objects_v2(self, Bucket: str, Prefix: str = "", **kwargs):
        keys = sorted(key for key in self.objects if key.startswith(Prefix))
        return {
            "Contents": [{"Key": key, "Size": len(self.objects[key]["data"])} for key in keys],
            "IsTruncated": False,
        }

    def keys(self, prefix: str = "") -> list[str]:
        return sorted(key for key in self.objects if key.startswith(prefix))

    def read(self, key: str) -> bytes:
        return bytes(self.objects[key]["data"])


class FakeFirestore:
    """A tiny Firestore-shaped tree: collection -> document -> subcollection."""

    def __init__(self) -> None:
        self.collections: dict[str, dict[str, dict]] = {}

    def collection(self, name: str) -> "FakeCollection":
        return FakeCollection(self, name)

    def add(self, path: str, doc_id: str, data: dict) -> "FakeDocument":
        self.collections.setdefault(path, {})[doc_id] = copy.deepcopy(data)
        return FakeDocument(self, path, doc_id)

    def has(self, path: str, doc_id: str) -> bool:
        return doc_id in self.collections.get(path, {})

    def ids(self, path: str) -> list[str]:
        return list((self.collections.get(path) or {}).keys())


class FakeCollection:
    def __init__(self, firestore: FakeFirestore, path: str) -> None:
        self.firestore = firestore
        self.path = path

    def stream(self):
        docs = self.firestore.collections.get(self.path) or {}
        for doc_id in list(docs.keys()):
            yield FakeDocument(self.firestore, self.path, doc_id)

    def order_by(self, field: str) -> "FakeCollection":
        return self

    def document(self, doc_id: str) -> "FakeDocument":
        return FakeDocument(self.firestore, self.path, doc_id)


class FakeDocument:
    def __init__(self, firestore: FakeFirestore, path: str, doc_id: str) -> None:
        self.firestore = firestore
        self.path = path
        self.id = doc_id

    def to_dict(self) -> dict:
        return copy.deepcopy((self.firestore.collections.get(self.path) or {}).get(self.id) or {})

    def collection(self, name: str) -> FakeCollection:
        return FakeCollection(self.firestore, f"{self.path}/{self.id}/{name}")

    @property
    def reference(self) -> "FakeDocument":
        return self

    def delete(self) -> None:
        (self.firestore.collections.get(self.path) or {}).pop(self.id, None)
