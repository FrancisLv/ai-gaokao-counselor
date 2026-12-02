import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "build_charter_import_manifest.py"
)
SPEC = importlib.util.spec_from_file_location(
    "build_charter_import_manifest",
    SCRIPT,
)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CharterManifestBuilderTests(unittest.TestCase):
    def test_parses_shared_source_override(self) -> None:
        self.assertEqual(
            MODULE.parse_shared_sources(
                ["shared.json=1001, 1002,1001"]
            ),
            {"shared": [1001, 1002]},
        )
        with self.assertRaises(ValueError):
            MODULE.parse_shared_sources(["shared.json=bad"])

    def test_builds_manifest_and_reports_unmapped_school(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            output = root / "output"
            source.mkdir()
            (source / "one.json").write_text(
                json.dumps(
                    {
                        "school_id": "31",
                        "school_name": "测试大学",
                        "year": 2025,
                        "title": "测试大学2025年招生章程",
                        "url": "https://example.edu.cn/charter",
                        "update_time": "2025-05-01",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (source / "one.txt").write_text("招生章程正文", encoding="utf-8")
            (source / "two.json").write_text(
                json.dumps(
                    {
                        "school_id": "unknown",
                        "school_name": "未知大学",
                        "year": 2025,
                        "title": "未知大学章程",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (source / "two.txt").write_text("未知章程", encoding="utf-8")
            report = MODULE.build_package(
                input_dir=source,
                output_dir=output,
                university_map={"31": 1001},
                province="湖南",
                categories=["物理类", "历史类"],
                batch="本科批",
            )
            manifest = json.loads(
                (output / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(report["documents"], 1)
            self.assertEqual(report["skipped"][0]["reason"], "UNIVERSITY_NOT_MAPPED")
            self.assertEqual(manifest["documents"][0]["university_id"], 1001)
            self.assertTrue(
                (output / manifest["documents"][0]["file_name"]).exists()
            )

    def test_uses_official_url_from_enrichment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            output = root / "output"
            source.mkdir()
            (source / "one.json").write_text(
                json.dumps(
                    {
                        "school_id": "31",
                        "school_name": "测试大学",
                        "year": 2025,
                        "title": "测试大学2025年招生章程",
                        "url": "https://www.gaokao.cn/school/31/news",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (source / "one.txt").write_text("招生章程正文", encoding="utf-8")
            MODULE.build_package(
                input_dir=source,
                output_dir=output,
                university_map={"31": 1001},
                province="湖南",
                categories=["物理类"],
                batch="本科批",
                url_enrichment={
                    "one.json": {
                        "university_id": 1001,
                        "official_source_uri": "https://zs.example.edu.cn/",
                        "source_uri_type": "ADMISSIONS_SITE",
                        "acquired_from_uri": "https://www.gaokao.cn/school/31/news",
                    }
                },
            )
            manifest = json.loads(
                (output / "manifest.json").read_text(encoding="utf-8")
            )
            document = manifest["documents"][0]
            self.assertEqual(
                document["source_uri"],
                "https://zs.example.edu.cn/",
            )
            self.assertEqual(
                document["acquired_from_uri"],
                "https://www.gaokao.cn/school/31/news",
            )

    def test_deduplicates_same_internal_school_and_year(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            output = root / "output"
            source.mkdir()
            for index, name in enumerate(
                ("中国石油大学(北京).json", "中国石油大学（北京）.json")
            ):
                (source / name).write_text(
                    json.dumps(
                        {
                            "school_id": str(index + 1),
                            "school_name": "中国石油大学（北京）",
                            "year": 2025,
                            "title": "中国石油大学（北京）2025年招生章程",
                            "url": "https://www.gaokao.cn/school/1/news",
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                (source / name.replace(".json", ".txt")).write_text(
                    f"章程正文{index}",
                    encoding="utf-8",
                )
            report = MODULE.build_package(
                input_dir=source,
                output_dir=output,
                university_map={"1": 2834, "2": 2834},
                province="湖南",
                categories=["物理类"],
                batch="本科批",
            )
            manifest = json.loads(
                (output / "manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(report["documents"], 1)
            self.assertEqual(len(manifest["documents"]), 1)

    def test_shared_source_replaces_campus_documents(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            output = root / "output"
            source.mkdir()
            for school_id, campus, university_id in (
                ("831", "北京", 2833),
                ("591", "保定", 2612),
            ):
                (source / f"campus-{school_id}.json").write_text(
                    json.dumps(
                        {
                            "school_id": school_id,
                            "school_name": f"测试大学（{campus}）",
                            "year": 2025,
                            "title": "测试大学2025年招生章程",
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                (source / f"campus-{school_id}.txt").write_text(
                    f"{campus}旧章程",
                    encoding="utf-8",
                )
            (source / "shared.json").write_text(
                json.dumps(
                    {
                        "school_id": "",
                        "school_name": "测试大学",
                        "year": 2025,
                        "title": "测试大学2025年招生章程",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (source / "shared.txt").write_text("两校区共享章程", encoding="utf-8")
            report = MODULE.build_package(
                input_dir=source,
                output_dir=output,
                university_map={
                    "831": 2833,
                    "591": 2612,
                    "测试大学": 2833,
                },
                province="湖南",
                categories=["历史类", "物理类"],
                batch="本科批",
                url_enrichment={
                    "shared.json": {
                        "official_source_uri": "https://goto.example.edu.cn",
                        "source_uri_type": "ADMISSIONS_SITE",
                        "acquired_from_uri": "https://example.com/charter",
                    }
                },
                shared_sources={"shared.json": [2833, 2612]},
            )
            manifest = json.loads(
                (output / "manifest.json").read_text(encoding="utf-8")
            )
            documents = manifest["documents"]
            self.assertEqual(report["source_documents"], 3)
            self.assertEqual(report["documents"], 2)
            self.assertEqual(report["skipped"], [])
            self.assertEqual(len(report["shared_source_overrides"]), 1)
            self.assertEqual(
                {item["university_id"] for item in documents},
                {2833, 2612},
            )
            self.assertEqual(
                {item["school_id"] for item in documents},
                {"831", "591"},
            )
            for document in documents:
                self.assertEqual(
                    (output / document["file_name"]).read_text(encoding="utf-8"),
                    "两校区共享章程",
                )


if __name__ == "__main__":
    unittest.main()
