"""Idempotently enrich charter metadata with official school URLs."""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any

import psycopg


THIRD_PARTY_DOMAINS = {
    "baidu.com",
    "bing.com",
    "eeayn.com",
    "eol.cn",
    "eduip.cn",
    "gankaosheng.com",
    "gaokao.cn",
    "good-edu.cn",
    "hfplg.com",
    "qq.com",
    "so.com",
    "sogou.com",
    "xuexili.com",
    "wencaischool.net",
    "zhihu.com",
    "baike.com",
}
ADMISSION_LABELS = ("招生网址", "本科招生网", "招生信息网", "招生网")
SCHOOL_LABELS = (
    "学校网址",
    "学校官网",
    "学院网址",
    "学院网站",
    "学校网站",
    "我院的网站",
    "本校网站",
)
URL_RE = re.compile(
    r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+",
    re.IGNORECASE,
)
SCHOOL_TITLE_SUFFIXES = (
    "全日制普通本专科",
    "本科、高职(专科)",
    "本科、高职（专科）",
    "普通本专科",
    "本、预科",
    "夏季普通高考",
    "夏季高考",
    "普通全日制",
    "普通高考",
    "全日制普通",
    "全日制",
    "本科生",
    "普招",
    "普通",
)


@dataclass(frozen=True)
class UrlCandidate:
    uri: str
    source_type: str
    source: str
    evidence: str
    confidence: str = "HIGH"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--db-dsn", required=True)
    parser.add_argument("--search", action="store_true")
    parser.add_argument("--search-delay", type=float, default=0.35)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="re-check entries that already have official_source_uri",
    )
    parser.add_argument(
        "--overrides",
        type=Path,
        help="JSON object keyed by source filename with reviewed URL fields",
    )
    return parser.parse_args()


def normalize_school_name(value: str) -> str:
    value = unicodedata.normalize(
        "NFKC",
        unescape(value or ""),
    )
    value = re.sub(r"\s+", "", value)
    for suffix in SCHOOL_TITLE_SUFFIXES:
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    return value.strip()


def is_official_candidate(uri: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(uri)
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return not any(
        host == domain or host.endswith("." + domain)
        for domain in THIRD_PARTY_DOMAINS
    )


def site_key(host: str) -> str:
    labels = host.lower().strip(".").split(".")
    if len(labels) >= 3 and ".".join(labels[-2:]) in {"edu.cn", "ac.cn"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def clean_uri(uri: str) -> str | None:
    uri = unescape(uri).strip().rstrip(".,;:!?，。；：！？、）)】]")
    if not is_official_candidate(uri):
        return None
    return uri


def extract_official_url_from_content(content: str) -> UrlCandidate | None:
    candidates: list[UrlCandidate] = []
    for match in URL_RE.finditer(content or ""):
        uri = clean_uri(match.group(0))
        if uri is None:
            continue
        prefix = content[max(0, match.start() - 60) : match.start()]
        admissions_position = max(
            (prefix.rfind(label) for label in ADMISSION_LABELS),
            default=-1,
        )
        school_position = max(
            (prefix.rfind(label) for label in SCHOOL_LABELS),
            default=-1,
        )
        if admissions_position >= 0 and admissions_position >= school_position:
            candidates.append(
                UrlCandidate(
                    uri=uri,
                    source_type="ADMISSIONS_SITE",
                    source="CHARTER_TEXT",
                    evidence=prefix[-60:],
                )
            )
        elif school_position >= 0:
            candidates.append(
                UrlCandidate(
                    uri=uri,
                    source_type="SCHOOL_SITE",
                    source="CHARTER_TEXT",
                    evidence=prefix[-60:],
                )
            )
    if not candidates:
        return None
    candidates.sort(
        key=lambda item: (
            0 if item.source_type == "ADMISSIONS_SITE" else 1,
            item.uri,
        )
    )
    return candidates[0]


def extract_unlabeled_official_url_from_content(
    content: str,
) -> UrlCandidate | None:
    candidates: dict[str, UrlCandidate] = {}
    for match in URL_RE.finditer(content or ""):
        uri = clean_uri(match.group(0))
        if uri is None:
            continue
        host = urllib.parse.urlparse(uri).hostname or ""
        key = site_key(host)
        source_type = classify_university_url(uri)
        candidates.setdefault(
            key,
            UrlCandidate(
                uri=uri,
                source_type=source_type,
                source="CHARTER_TEXT_UNLABELED",
                evidence="URL found in charter text",
                confidence="MEDIUM",
            ),
        )
    if len(candidates) != 1:
        return None
    return next(iter(candidates.values()))


def parse_bing_candidates(
    html: str,
    *,
    school_name: str,
) -> list[UrlCandidate]:
    normalized_school = normalize_school_name(school_name)
    results: list[UrlCandidate] = []
    for block in re.findall(
        r'<li class="b_algo".*?</li>',
        html,
        flags=re.DOTALL,
    ):
        match = re.search(
            r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
            block,
            flags=re.DOTALL | re.IGNORECASE,
        )
        if not match:
            continue
        uri = clean_uri(unescape(match.group(1)))
        if uri is None:
            continue
        title = re.sub(r"<[^>]+>", "", unescape(match.group(2)))
        if normalized_school not in normalize_school_name(title):
            continue
        source_type = (
            "ADMISSIONS_SITE"
            if "招生" in title
            or any(label in title for label in ADMISSION_LABELS)
            or re.search(r"zs|zhaosheng|admi|admission", uri, re.I)
            else "SCHOOL_SITE"
        )
        if source_type == "SCHOOL_SITE":
            parsed = urllib.parse.urlparse(uri)
            uri = urllib.parse.urlunparse(
                (parsed.scheme, parsed.netloc, "/", "", "", "")
            )
        results.append(
            UrlCandidate(
                uri=uri,
                source_type=source_type,
                source="SEARCH_RESULT",
                evidence=title[:200],
                confidence="MEDIUM",
            )
        )
    return results


def search_official_url(
    school_name: str,
    *,
    delay: float,
) -> tuple[UrlCandidate | None, str, list[dict[str, Any]]]:
    query_name = re.sub(r"[()（）]", " ", school_name)
    query_name = re.sub(r"\s+", " ", query_name).strip()
    queries = (
        f'"{school_name}" 招生网',
        f'"{query_name}" 官网',
        f"{query_name} 本科招生网",
        f"{query_name} 招生网",
        f"{query_name} 官网",
    )
    all_audit: list[dict[str, Any]] = []
    all_candidates: list[UrlCandidate] = []
    for query in queries:
        endpoint = (
            "https://cn.bing.com/search?"
            + urllib.parse.urlencode({"q": query, "ensearch": "0"})
        )
        request = urllib.request.Request(
            endpoint,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 Chrome/124 Safari/537.36"
                ),
                "Accept-Language": "zh-CN,zh;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                html = response.read().decode("utf-8", errors="replace")
        except Exception as exc:
            all_audit.append({"query": query, "error": str(exc)})
            continue
        time.sleep(max(0.0, delay))
        candidates = parse_bing_candidates(html, school_name=school_name)
        all_audit.extend(
            {
                "query": query,
                "uri": item.uri,
                "source_type": item.source_type,
                "title": item.evidence,
            }
            for item in candidates[:10]
        )
        all_candidates.extend(candidates)
    unique: dict[str, UrlCandidate] = {}
    for item in all_candidates:
        host = urllib.parse.urlparse(item.uri).hostname or ""
        key = item.uri.rstrip("/") if not host else site_key(host)
        current = unique.get(key)
        if current is None or (
            item.source_type == "ADMISSIONS_SITE"
            and current.source_type != "ADMISSIONS_SITE"
        ) or (
            current is not None
            and current.source_type != "ADMISSIONS_SITE"
            and urllib.parse.urlparse(item.uri).path in {"", "/"}
            and urllib.parse.urlparse(current.uri).path not in {"", "/"}
        ):
            unique[key] = item
    candidates = list(unique.values())
    edu_candidates = [
        item
        for item in candidates
        if (urllib.parse.urlparse(item.uri).hostname or "").endswith(
            (".edu.cn", ".ac.cn")
        )
    ]
    if edu_candidates:
        candidates = edu_candidates
    if candidates:
        keys = {
            site_key(urllib.parse.urlparse(item.uri).hostname or "")
            for item in candidates
        }
        if len(keys) > 1:
            admissions = [
                item for item in candidates
                if item.source_type == "ADMISSIONS_SITE"
            ]
            if len({
                site_key(urllib.parse.urlparse(item.uri).hostname or "")
                for item in admissions
            }) != 1:
                return None, " | ".join(queries), all_audit
            candidates = admissions
        candidates.sort(
            key=lambda item: (
                0 if item.source_type == "ADMISSIONS_SITE" else 1,
                0
                if urllib.parse.urlparse(item.uri).path in {"", "/"}
                else 1,
                item.uri,
            )
        )
        return candidates[0], " | ".join(queries), all_audit
    return None, " | ".join(queries), all_audit


def load_universities(
    dsn: str,
) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    with psycopg.connect(dsn) as conn:
        rows = conn.execute(
            """
            SELECT id, school_id, enrollment_code, name, website
            FROM university
            ORDER BY id
            """
        ).fetchall()
    by_school_id: dict[str, dict[str, Any]] = {}
    by_name: dict[str, list[dict[str, Any]]] = {}
    for university_id, school_id, enrollment_code, name, website in rows:
        university = {
            "university_id": int(university_id),
            "school_id": str(school_id or ""),
            "enrollment_code": str(enrollment_code or ""),
            "name": str(name or ""),
            "website": str(website or ""),
        }
        if university["school_id"]:
            by_school_id[university["school_id"]] = university
        by_name.setdefault(normalize_school_name(university["name"]), []).append(
            university
        )
    return by_school_id, by_name


def resolve_university(
    document: dict[str, Any],
    *,
    by_school_id: dict[str, dict[str, Any]],
    by_name: dict[str, list[dict[str, Any]]],
) -> dict[str, Any] | None:
    school_id = str(document.get("school_id") or "").strip()
    university = by_school_id.get(school_id)
    if university:
        return university
    content = str(document.get("content") or "")
    code_match = re.search(r"院校标识码[：:]\s*([0-9]{10})", content)
    if code_match:
        for candidates in by_name.values():
            for candidate in candidates:
                if candidate["enrollment_code"] == code_match.group(1):
                    return candidate
    name = normalize_school_name(str(document.get("school_name") or ""))
    matches = by_name.get(name, [])
    if len(matches) == 1:
        return matches[0]
    return None


def classify_university_url(uri: str) -> str:
    if re.search(r"zs|zhaosheng|admi|admission", uri, re.I):
        return "ADMISSIONS_SITE"
    return "SCHOOL_SITE"


def load_review_overrides(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("URL review overrides must be a JSON object")
    overrides: dict[str, dict[str, Any]] = {}
    for file_name, fields in payload.items():
        if not isinstance(fields, dict):
            raise ValueError(
                f"URL review override must be an object: {file_name}"
            )
        official_source_uri = fields.get("official_source_uri", "")
        if official_source_uri and not is_official_candidate(
            str(official_source_uri)
        ):
            raise ValueError(
                f"reviewed official URL is not eligible: {file_name}"
            )
        overrides[str(file_name)] = dict(fields)
    return overrides


def apply_review_override(
    document: dict[str, Any],
    overrides: dict[str, dict[str, Any]],
    file_name: str,
) -> dict[str, Any]:
    result = dict(document)
    result.update(overrides.get(file_name, {}))
    return result


def enrich(
    *,
    input_dir: Path,
    output: Path,
    dsn: str,
    search: bool,
    search_delay: float,
    limit: int,
    refresh: bool,
    review_overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    review_overrides = review_overrides or {}
    by_school_id, by_name = load_universities(dsn)
    previous = {}
    if output.exists():
        previous = json.loads(output.read_text(encoding="utf-8")).get(
            "documents", {}
        )
    documents: dict[str, Any] = {}
    summary = {
        "processed": 0,
        "skipped": 0,
        "from_charter": 0,
        "from_university": 0,
        "from_search": 0,
        "missing": 0,
        "ambiguous": 0,
        "unmapped_school": 0,
    }
    files = [
        path for path in sorted(input_dir.glob("*.json"))
        if path.name not in {"_url_list.json", "_all_urls.json"}
    ]
    if limit > 0:
        files = files[:limit]
    for json_path in files:
        document = json.loads(json_path.read_text(encoding="utf-8"))
        if (
            not refresh
            and is_official_candidate(
                previous.get(json_path.name, {}).get("official_source_uri", "")
            )
        ):
            existing = dict(previous[json_path.name])
            university = resolve_university(
                document,
                by_school_id=by_school_id,
                by_name=by_name,
            )
            existing["university_id"] = (
                university["university_id"] if university else None
            )
            documents[json_path.name] = apply_review_override(
                existing,
                review_overrides,
                json_path.name,
            )
            summary["skipped"] += 1
            continue
        summary["processed"] += 1
        school_name = normalize_school_name(
            str(document.get("school_name") or "")
        )
        university = resolve_university(
            document,
            by_school_id=by_school_id,
            by_name=by_name,
        )
        if university is None:
            summary["unmapped_school"] += 1
        content = str(document.get("content") or "")
        content_for_urls = content + "\n" + str(
            document.get("content_html") or ""
        )
        from_charter = extract_official_url_from_content(content_for_urls)
        result: dict[str, Any] = {
            "file": json_path.name,
            "school_name": school_name,
            "school_id": str(document.get("school_id") or ""),
            "university_id": (
                university["university_id"] if university else None
            ),
            "application_year": document.get("year"),
            "acquired_from_uri": str(document.get("url") or ""),
            "official_source_uri": "",
            "source_uri_type": "",
            "source_resolution": "MISSING",
            "source_confidence": "NONE",
            "search_query": "",
            "search_candidates": [],
        }
        candidate = from_charter
        if candidate:
            summary["from_charter"] += 1
        elif university and is_official_candidate(university["website"]):
            website = clean_uri(university["website"])
            if website:
                candidate = UrlCandidate(
                    uri=website,
                    source_type=classify_university_url(website),
                    source="UNIVERSITY_TABLE",
                    evidence=university["name"],
                )
                summary["from_university"] += 1
        if candidate is None:
            candidate = extract_unlabeled_official_url_from_content(
                content_for_urls
            )
            if candidate:
                summary["from_charter"] += 1
        if candidate is None and search and school_name:
            candidate, query, audit = search_official_url(
                school_name,
                delay=search_delay,
            )
            result["search_query"] = query
            result["search_candidates"] = audit
            if candidate:
                summary["from_search"] += 1
            elif audit:
                summary["ambiguous"] += 1
        if candidate:
            result.update(
                {
                    "official_source_uri": candidate.uri,
                    "source_uri_type": candidate.source_type,
                    "source_resolution": (
                        "FROM_CHARTER_UNLABELED"
                        if candidate.source == "CHARTER_TEXT_UNLABELED"
                        else "FROM_CHARTER"
                        if candidate.source == "CHARTER_TEXT"
                        else "FROM_UNIVERSITY"
                        if candidate.source == "UNIVERSITY_TABLE"
                        else "FROM_SEARCH"
                    ),
                    "source_confidence": candidate.confidence,
                    "source_evidence": candidate.evidence,
                }
            )
        else:
            if result["search_candidates"]:
                result["source_resolution"] = "AMBIGUOUS"
            summary["missing"] += 1
        documents[json_path.name] = apply_review_override(
            result,
            review_overrides,
            json_path.name,
        )
    final_summary = {
        "total_documents": len(documents),
        "processed_this_run": summary["processed"],
        "skipped_this_run": summary["skipped"],
        "from_charter": sum(
            value.get("source_resolution")
            in {"FROM_CHARTER", "FROM_CHARTER_UNLABELED"}
            for value in documents.values()
        ),
        "from_university": sum(
            value.get("source_resolution") == "FROM_UNIVERSITY"
            for value in documents.values()
        ),
        "from_search": sum(
            value.get("source_resolution") == "FROM_SEARCH"
            for value in documents.values()
        ),
        "missing": sum(
            not value.get("official_source_uri")
            for value in documents.values()
        ),
        "ambiguous": sum(
            value.get("source_resolution") == "AMBIGUOUS"
            for value in documents.values()
        ),
        "unmapped_school": sum(
            value.get("university_id") is None
            for value in documents.values()
        ),
    }
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "documents": documents,
        "summary": final_summary,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return final_summary


def main() -> None:
    args = parse_args()
    review_overrides = load_review_overrides(args.overrides)
    summary = enrich(
        input_dir=args.input_dir,
        output=args.output,
        dsn=args.db_dsn,
        search=args.search,
        search_delay=args.search_delay,
        limit=args.limit,
        refresh=args.refresh,
        review_overrides=review_overrides,
    )
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
