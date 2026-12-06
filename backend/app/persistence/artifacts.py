"""File artifacts for a project: the dataset (gzip CSV + dtype map) and the computed analysis bundle (gzip JSON).

Plain, inspectable formats only: nothing here deserialises arbitrary Python objects.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

import pandas as pd

_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TEXT_DTYPES = {"object", "str", "string"}


def encode_dataset(raw: pd.DataFrame) -> tuple[bytes, bytes]:
    """(schema json, gzip csv) for a dataset. Shared by the local and the Supabase stores so both round-trip identically."""
    columns = []
    for name in raw.columns:
        s = raw[name]
        is_text = str(s.dtype) in _TEXT_DTYPES
        nn = s.dropna()
        bool_obj = bool(is_text and len(nn) and nn.map(lambda v: isinstance(v, bool)).all())
        columns.append({"name": str(name), "dtype": "text" if is_text else str(s.dtype), "bool_object": bool_obj})
    if len({c["name"] for c in columns}) != len(columns):
        raise ValueError("duplicate column names cannot be saved")
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=3, mtime=0) as gz:
        raw.set_axis([c["name"] for c in columns], axis=1).to_csv(gz, index=False, encoding="utf-8")
    return json.dumps({"columns": columns}).encode(), buf.getvalue()


def decode_dataset(schema: bytes, csv_gz: bytes) -> pd.DataFrame:
    meta = json.loads(schema)["columns"]
    dtypes = {c["name"]: ("str" if c["dtype"] == "text" else c["dtype"]) for c in meta}
    df = pd.read_csv(io.BytesIO(csv_gz), dtype=dtypes, encoding="utf-8", compression="gzip")
    for c in meta:
        if c["bool_object"]:
            df[c["name"]] = df[c["name"]].map({"True": True, "False": False}).astype(object)
    return df


def encode_bundle(bundle: dict[str, Any]) -> bytes:
    return gzip.compress(json.dumps(bundle, allow_nan=False, separators=(",", ":")).encode(), compresslevel=5, mtime=0)


def decode_bundle(data: bytes) -> dict[str, Any]:
    return json.loads(gzip.decompress(data))


class ArtifactStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ---- paths (derived from a validated id only, so a request can never point outside the root)
    def project_dir(self, project_id: str) -> Path:
        if not _ID.match(project_id):
            raise ValueError("invalid project id")
        return self.root / project_id

    def exists(self, project_id: str) -> bool:
        return (self.project_dir(project_id) / "dataset.csv.gz").is_file()

    @staticmethod
    def _atomic_write(path: Path, write) -> None:
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "wb") as fh:
            write(fh)
        os.replace(tmp, path)

    # ---- dataset
    def save_dataset(self, project_id: str, raw: pd.DataFrame) -> int:
        d = self.project_dir(project_id)
        d.mkdir(parents=True, exist_ok=True)
        schema, csv_gz = encode_dataset(raw)
        self._atomic_write(d / "dataset.schema.json", lambda fh: fh.write(schema))
        self._atomic_write(d / "dataset.csv.gz", lambda fh: fh.write(csv_gz))
        return len(csv_gz)

    def load_dataset(self, project_id: str) -> pd.DataFrame:
        d = self.project_dir(project_id)
        return decode_dataset((d / "dataset.schema.json").read_bytes(), (d / "dataset.csv.gz").read_bytes())

    # ---- analysis bundle
    def save_bundle(self, project_id: str, bundle: dict[str, Any]) -> None:
        d = self.project_dir(project_id)
        d.mkdir(parents=True, exist_ok=True)
        payload = encode_bundle(bundle)
        self._atomic_write(d / "analysis.json.gz", lambda fh: fh.write(payload))

    def load_bundle(self, project_id: str) -> dict[str, Any]:
        return decode_bundle((self.project_dir(project_id) / "analysis.json.gz").read_bytes())

    # ---- lifecycle
    def delete(self, project_id: str) -> None:
        shutil.rmtree(self.project_dir(project_id), ignore_errors=True)

    def directories(self) -> list[str]:
        return [p.name for p in self.root.iterdir() if p.is_dir()]
