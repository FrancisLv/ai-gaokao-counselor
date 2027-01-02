#!/usr/bin/env python3
"""将已人工审阅的报告解释评测集草稿固化为正式签署版本。"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from typing import Any


ROOT = Path(__file__).resolve().parent.parent


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _json_bytes(payload: Any) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def _signoff_record(
    *,
    draft_version: str,
    signed_version: str,
    signed_off_by: str,
    signed_off_at: str,
    case_count: int,
    dataset_sha256: str,
    review_sha256: str,
    notes: str,
) -> bytes:
    lines = [
        f"# 报告解释评测集 {signed_version} 签核记录",
        "",
        "| 项目 | 记录 |",
        "| --- | --- |",
        f"| 正式版本 | `{signed_version}` |",
        f"| 来源草稿 | `{draft_version}` |",
        f"| 签核人 | {signed_off_by} |",
        f"| 签核时间 | `{signed_off_at}` |",
        f"| 样本数 | {case_count} |",
        f"| dataset_sha256 | `{dataset_sha256}` |",
        f"| review_sha256 | `{review_sha256}` |",
        "",
        "## 签核范围",
        "",
        "- 审阅并确认草稿中的全部问题、预期、事实引用、安全边界和回答质量要求；",
        "- cases、fixtures 与审阅文件从草稿逐字节复制，签核不改写原始审阅快照；",
        "- 草稿继续保留为不可变审阅历史；本目录为正式签核版本；",
        "- 本次签核只确认数据集，不替代真实模型执行、人工逐条审阅和发布签核；",
        "- 真实模型执行和结果审阅仍须使用独立批次、预算授权和不可变 EvalRun 完成。",
        "",
        "## 来源草稿说明",
        "",
        f"- {notes}",
        "",
    ]
    return ("\n".join(lines).rstrip() + "\n").encode("utf-8")


def sign_report_explain_eval_dataset(
    draft_dir: str | Path,
    output_dir: str | Path,
    *,
    signed_off_by: str,
    signed_off_at: str,
) -> dict[str, Any]:
    draft_path = Path(draft_dir).resolve()
    output_path = Path(output_dir).resolve()
    if output_path.exists():
        raise RuntimeError("拒绝覆盖已有正式签核评测集")
    expected_output = draft_path.name.removesuffix("-draft")
    if expected_output == draft_path.name:
        raise ValueError("签核来源必须是 -draft 目录")
    if output_path.name != expected_output:
        raise ValueError(
            "正式目录名必须是草稿目录移除 -draft 后的名称"
        )
    signer = str(signed_off_by or "").strip()
    if not signer:
        raise ValueError("signed_off_by 不能为空")
    parsed_time = datetime.fromisoformat(signed_off_at)
    if parsed_time.tzinfo is None:
        raise ValueError("signed_off_at 必须包含时区")
    normalized_time = parsed_time.isoformat()

    manifest = json.loads(
        (draft_path / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    if manifest.get("owner_status") != "PENDING_SIGNOFF":
        raise ValueError("只有 PENDING_SIGNOFF 草稿可以签核")
    if manifest.get("dataset_version") != draft_path.name:
        raise ValueError("草稿 manifest dataset_version 不匹配")
    cases_bytes = (draft_path / "cases.jsonl").read_bytes()
    dataset_sha256 = _sha256(cases_bytes)
    if dataset_sha256 != manifest.get("dataset_sha256"):
        raise ValueError("草稿 cases.jsonl 哈希与 manifest 不一致")
    review_file = str(manifest.get("review_file") or "")
    if not review_file:
        raise ValueError("草稿缺少 review_file")
    review_bytes = (draft_path / review_file).read_bytes()
    review_sha256 = _sha256(review_bytes)
    if (
        manifest.get("review_sha256")
        and review_sha256 != manifest["review_sha256"]
    ):
        raise ValueError("草稿审阅文件哈希与 manifest 不一致")

    signed_manifest = copy.deepcopy(manifest)
    signed_manifest.update({
        "dataset_version": output_path.name,
        "notes": (
            f"正式签核版本：由 {signer} 于 {normalized_time} "
            f"基于 {draft_path.name} 签核；草稿保持不可变。"
        ),
        "owner_status": "SIGNED_OFF",
        "signed_off_at": normalized_time,
        "signoff_record_file": "signoff-record.md",
    })
    signoff_bytes = _signoff_record(
        draft_version=draft_path.name,
        signed_version=output_path.name,
        signed_off_by=signer,
        signed_off_at=normalized_time,
        case_count=int(manifest["case_count"]),
        dataset_sha256=dataset_sha256,
        review_sha256=review_sha256,
        notes=str(manifest.get("notes") or ""),
    )
    signed_manifest["signoff_record_sha256"] = _sha256(
        signoff_bytes
    )

    baseline_path = (
        draft_path / "real-model-baseline-status.json"
    )
    baseline = (
        json.loads(baseline_path.read_text(encoding="utf-8"))
        if baseline_path.is_file()
        else {}
    )
    if not isinstance(baseline, dict):
        raise ValueError("real-model-baseline-status 必须是对象")
    baseline["dataset"] = {
        **dict(baseline.get("dataset") or {}),
        "case_count": manifest["case_count"],
        "owner_status": "SIGNED_OFF",
        "sha256": dataset_sha256,
        "version": output_path.name,
    }
    baseline["release_id"] = manifest["release_id"]
    baseline["status"] = "NOT_RUN"
    baseline["reason"] = (
        "数据集已完成人工签核；真实模型尚未执行，"
        "不得用契约 fixture 冒充真实模型质量。"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    staging_root = Path(
        tempfile.mkdtemp(
            prefix=f".{output_path.name}.",
            dir=output_path.parent,
        )
    )
    staging = staging_root / output_path.name
    try:
        shutil.copytree(draft_path, staging)
        (staging / "manifest.json").write_bytes(
            _json_bytes(signed_manifest)
        )
        (staging / "signoff-record.md").write_bytes(
            signoff_bytes
        )
        (
            staging / "real-model-baseline-status.json"
        ).write_bytes(_json_bytes(baseline))
        staging.rename(output_path)
    except Exception:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise
    shutil.rmtree(staging_root, ignore_errors=True)
    return {
        "dataset_version": output_path.name,
        "dataset_sha256": dataset_sha256,
        "case_count": manifest["case_count"],
        "signed_off_by": signer,
        "signed_off_at": normalized_time,
        "signoff_record": str(
            output_path / "signoff-record.md"
        ),
        "output": str(output_path),
    }


def parse_args(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(
        description=(
            "将人工审阅通过的报告解释评测草稿固化为正式签核目录；"
            "不调用模型、不修改草稿"
        )
    )
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--signed-off-by", required=True)
    parser.add_argument("--signed-off-at", required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    summary = sign_report_explain_eval_dataset(
        args.draft,
        args.output,
        signed_off_by=args.signed_off_by,
        signed_off_at=args.signed_off_at,
    )
    print(
        json.dumps(
            summary,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
