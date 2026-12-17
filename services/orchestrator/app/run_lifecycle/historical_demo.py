"""历史演示 release 的只读门禁；不负责发布或代替人工签署覆盖。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from app.run_lifecycle.models import RunLifecycleError


HISTORICAL_NOTICE = (
    "2025 历史参考、限定院校范围；仅供内部演示，不代表全省完整推荐，"
    "不得用于当前年度报考决策，不保证录取。"
)


@dataclass(frozen=True, slots=True)
class DemoSchool:
    university_id: int
    name: str
    major_groups: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HistoricalDemo:
    release_id: str
    retrieval_as_of: date
    schools: tuple[DemoSchool, ...]
    source_release_ids: tuple[str, ...]

    def payload(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "release_id": self.release_id,
            "province": "湖南",
            "application_year": 2025,
            "category": "物理类",
            "batch": "本科批",
            "history_years": [2022, 2023, 2024],
            "rank_population_scope": "FULL_PROVINCE",
            "retrieval_as_of": self.retrieval_as_of.isoformat(),
            "source_release_ids": list(self.source_release_ids),
            "schools": [
                {
                    "university_id": school.university_id,
                    "name": school.name,
                    "major_groups": list(school.major_groups),
                }
                for school in self.schools
            ],
            "notice": HISTORICAL_NOTICE,
        }


def parse_historical_demo(release_id: str, manifest: Any) -> HistoricalDemo | None:
    """展示与检索只读同一不可变 manifest；未知／损坏契约不能静默当普通版本。"""
    if not isinstance(manifest, dict):
        raise RunLifecycleError("HISTORICAL_DEMO_MANIFEST_INVALID")
    if manifest.get("kind") != "HISTORICAL_DEMO":
        if "historical_demo" in manifest:
            raise RunLifecycleError("HISTORICAL_DEMO_MANIFEST_INVALID")
        return None
    raw = manifest.get("historical_demo")
    try:
        if not isinstance(raw, dict):
            raise ValueError("缺少历史配置")
        expected = {
            "schema_version": 1,
            "province": "湖南",
            "application_year": 2025,
            "category": "物理类",
            "batch": "本科批",
            "history_years": [2022, 2023, 2024],
            "rank_population_scope": "FULL_PROVINCE",
        }
        if any(type(raw.get(k)) is not type(v) or raw[k] != v for k, v in expected.items()):
            raise ValueError("范围或历史窗口不匹配")
        as_of = date.fromisoformat(raw["retrieval_as_of"])
        if as_of.year != 2025:
            raise ValueError("检索历史时点必须在 2025 年")
        sources = raw["source_release_ids"]
        if (
            not isinstance(sources, list) or not sources
            or any(not isinstance(s, str) or not s.strip() or s == release_id for s in sources)
            or len(set(sources)) != len(sources)
        ):
            raise ValueError("必须保留源版本身份")
        schools = raw["schools"]
        if not isinstance(schools, list) or not schools:
            raise ValueError("覆盖清单不能为空")
        result = []
        for school in schools:
            university_id = school["university_id"]
            name = school["name"]
            groups = school["major_groups"]
            if type(university_id) is not int or university_id <= 0:
                raise ValueError("院校身份非法")
            if not isinstance(name, str) or not name.strip():
                raise ValueError("缺少院校名")
            if (
                not isinstance(groups, list) or not groups
                or any(not isinstance(g, str) or not g.strip() for g in groups)
                or len(set(groups)) != len(groups)
            ):
                raise ValueError("专业组清单非法")
            result.append(DemoSchool(university_id, name, tuple(sorted(groups))))
        if len({s.university_id for s in result}) != len(result):
            raise ValueError("重复院校")
        return HistoricalDemo(
            release_id, as_of, tuple(sorted(result, key=lambda s: s.university_id)),
            tuple(sorted(sources)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise RunLifecycleError("HISTORICAL_DEMO_MANIFEST_INVALID") from exc


async def load_historical_demo(conn, release_id: str) -> HistoricalDemo | None:
    row = await (await conn.execute(
        "SELECT manifest FROM release WHERE release_id = %s", (release_id,),
    )).fetchone()
    if row is None:
        raise RunLifecycleError("RELEASE_UNAVAILABLE")
    return parse_historical_demo(release_id, row["manifest"])


async def select_historical_release(conn, release_id: str) -> str:
    """在受理事务内锁定确切版本，不退回最新版本，不补造规则或调整候选。"""
    row = await (await conn.execute(
        """
        SELECT status, revoked_at, manifest
        FROM release WHERE release_id = %s FOR SHARE
        """, (release_id,),
    )).fetchone()
    if row is None or row["status"] != "PUBLISHED" or row["revoked_at"] is not None:
        raise RunLifecycleError("RELEASE_UNAVAILABLE")
    demo = parse_historical_demo(release_id, row["manifest"])
    if demo is None:
        raise RunLifecycleError("HISTORICAL_DEMO_MANIFEST_INVALID")
    scopes = await (await conn.execute(
        """SELECT province, application_year, category, batch
           FROM release_scope WHERE release_id = %s""", (release_id,),
    )).fetchall()
    if len(scopes) != 1 or dict(scopes[0]) != {
        "province": "湖南", "application_year": 2025,
        "category": "物理类", "batch": "本科批",
    }:
        raise RunLifecycleError("HISTORICAL_DEMO_SCOPE_MISMATCH")

    # 当前版本只保留一套有效招生数据；演示清单必须与当前有效数据一致。
    plans = await (await conn.execute(
        """
        SELECT DISTINCT university_id, university_name, major_group,
                        province, category, batch
        FROM enrollment_plan
        WHERE year = 2025
          AND province = '湖南'
          AND category = '物理类'
          AND batch = '本科批'
        """,
    )).fetchall()
    actual = {
        (p["university_id"], p["university_name"], p["major_group"],
         p["province"], p["category"], p["batch"])
        for p in plans
    }
    expected = {
        (s.university_id, s.name, group, "湖南", "物理类", "本科批")
        for s in demo.schools for group in s.major_groups
    }
    if actual != expected:
        raise RunLifecycleError("HISTORICAL_DEMO_SCOPE_MISMATCH")
    return release_id


async def select_parent_demo_release(conn, *, principal_id, session_id, parent_result_version):
    """只读取调用者有权访问的父结果；普通版本仍由原有选择路径处理。"""
    row = await (await conn.execute(
        """
        SELECT r.release_id, rel.manifest
        FROM run_result rr JOIN run r ON r.run_id = rr.run_id
        JOIN release rel ON rel.release_id = r.release_id
        WHERE rr.result_version = %s AND r.principal_id = %s AND r.session_id = %s
        """, (parent_result_version, principal_id, session_id),
    )).fetchone()
    if row is None:
        return None
    if parse_historical_demo(row["release_id"], row["manifest"]) is None:
        return None
    return await select_historical_release(conn, row["release_id"])
