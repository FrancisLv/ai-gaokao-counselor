"""Versioned province capability and terminology adapters."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = ROOT / "configs" / "province-adapters"


def _normalized(value: str) -> str:
    return re.sub(r"\s+", "", value).replace("（", "(").replace("）", ")")


@dataclass(frozen=True)
class ProvinceAdapter:
    adapter_version: str
    province: str
    application_year: int
    exam_model: str
    plan_unit: str
    category_aliases: dict[str, str]
    batch_aliases: dict[str, str]
    major_name_aliases: dict[str, str]
    adapter_sha256: str

    def normalize_category(self, value: str) -> str | None:
        return self._normalize(value, self.category_aliases)

    def normalize_batch(self, value: str) -> str | None:
        return self._normalize(value, self.batch_aliases)

    def normalize_major_name(self, value: str) -> str:
        normalized = _normalized(value)
        return self.major_name_aliases.get(normalized, normalized)

    def alias_major_name(self, value: str) -> str:
        """Apply a reviewed alias while preserving unaliased source spelling."""
        normalized = _normalized(value)
        return self.major_name_aliases.get(normalized, value.strip())

    def with_major_aliases(
        self,
        aliases: dict[str, str],
    ) -> "ProvinceAdapter":
        merged = dict(self.major_name_aliases)
        for source, target in aliases.items():
            normalized_source = _normalized(source)
            normalized_target = _normalized(target)
            if not normalized_source or not normalized_target:
                raise ValueError("major alias override contains an empty value")
            if (
                normalized_source in merged
                and merged[normalized_source] != normalized_target
            ):
                raise ValueError(
                    "major alias override conflicts with static adapter:"
                    + normalized_source
                )
            merged[normalized_source] = normalized_target
        return replace(self, major_name_aliases=merged)

    @staticmethod
    def _normalize(
        value: str,
        aliases: dict[str, str],
    ) -> str | None:
        normalized = _normalized(value)
        if not normalized:
            return None
        return aliases.get(normalized)


def _string_map(value: Any, field: str) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    result: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise ValueError(f"{field} must map strings to strings")
        normalized_key = _normalized(key)
        canonical = _normalized(item)
        if not normalized_key or not canonical:
            raise ValueError(f"{field} contains an empty key or value")
        if normalized_key in result and result[normalized_key] != canonical:
            raise ValueError(f"{field} contains colliding aliases")
        result[normalized_key] = canonical
    return result


def load_province_adapter_file(path: Path) -> ProvinceAdapter:
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("province adapter must be an object")
    required = (
        "adapter_version",
        "province",
        "application_year",
        "exam_model",
        "plan_unit",
    )
    for field in required:
        if data.get(field) in (None, ""):
            raise ValueError(f"province adapter missing {field}")
    digest = hashlib.sha256(
        json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return ProvinceAdapter(
        adapter_version=str(data["adapter_version"]),
        province=str(data["province"]),
        application_year=int(data["application_year"]),
        exam_model=str(data["exam_model"]),
        plan_unit=str(data["plan_unit"]),
        category_aliases=_string_map(
            data.get("category_aliases") or {},
            "category_aliases",
        ),
        batch_aliases=_string_map(
            data.get("batch_aliases") or {},
            "batch_aliases",
        ),
        major_name_aliases=_string_map(
            data.get("major_name_aliases") or {},
            "major_name_aliases",
        ),
        adapter_sha256=digest,
    )


def load_province_adapter(
    province: str,
    application_year: int,
    *,
    adapter_dir: Path = ADAPTER_DIR,
) -> ProvinceAdapter:
    index = json.loads((adapter_dir / "index.json").read_text(encoding="utf-8"))
    key = f"{_normalized(province)}:{int(application_year)}"
    filename = index.get(key)
    if not isinstance(filename, str) or not filename:
        raise ValueError(f"PROVINCE_ADAPTER_MISSING:{province}:{application_year}")
    adapter = load_province_adapter_file(adapter_dir / filename)
    if (
        _normalized(adapter.province) != _normalized(province)
        or adapter.application_year != int(application_year)
    ):
        raise ValueError(f"PROVINCE_ADAPTER_IDENTITY_MISMATCH:{key}")
    return adapter
