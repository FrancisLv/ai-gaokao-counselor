import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "enrich_charter_urls.py"
SPEC = importlib.util.spec_from_file_location("enrich_charter_urls", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class CharterUrlEnrichmentTests(unittest.TestCase):
    def test_extracts_admissions_url_before_school_url(self) -> None:
        candidate = MODULE.extract_official_url_from_content(
            "招生网址：https://zs.example.edu.cn/\n"
            "学校网址：https://www.example.edu.cn/"
        )
        self.assertEqual(
            candidate.uri,
            "https://zs.example.edu.cn/",
        )
        self.assertEqual(candidate.source_type, "ADMISSIONS_SITE")

    def test_rejects_third_party_links(self) -> None:
        candidate = MODULE.extract_official_url_from_content(
            "招生网址：https://www.gaokao.cn/school/31/news"
        )
        self.assertIsNone(candidate)

    def test_unlabeled_url_requires_a_single_official_domain(self) -> None:
        self.assertEqual(
            MODULE.extract_unlabeled_official_url_from_content(
                "正文链接 https://www.example.edu.cn/"
            ).uri,
            "https://www.example.edu.cn/",
        )
        self.assertIsNone(
            MODULE.extract_unlabeled_official_url_from_content(
                "https://www.example.edu.cn/ https://www.other.edu.cn/"
            )
        )

    def test_parses_bing_result_and_requires_school_name_match(self) -> None:
        html = """
        <li class="b_algo">
          <h2><a href="https://admi.example.edu.cn/">测试大学本科招生网</a></h2>
          <div class="b_caption"><p>测试大学招生信息</p></div>
        </li>
        """
        candidates = MODULE.parse_bing_candidates(
            html,
            school_name="测试大学",
        )
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].uri, "https://admi.example.edu.cn/")
        self.assertEqual(candidates[0].source_type, "ADMISSIONS_SITE")

    def test_normalizes_school_title_suffix_for_mapping(self) -> None:
        self.assertEqual(
            MODULE.normalize_school_name("广东外语外贸大学夏季普通高考"),
            "广东外语外贸大学",
        )
        self.assertEqual(
            MODULE.normalize_school_name("南京林业大学本科生"),
            "南京林业大学",
        )
        self.assertEqual(
            MODULE.normalize_school_name("中国石油大学（北京）普通"),
            "中国石油大学(北京)",
        )

    def test_loads_and_applies_reviewed_url_override(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            override_path = Path(temporary) / "overrides.json"
            override_path.write_text(
                json.dumps(
                    {
                        "school.json": {
                            "official_source_uri": "https://zs.example.edu.cn/",
                            "source_uri_type": "ADMISSIONS_SITE",
                            "source_resolution": "FROM_SEARCH",
                            "source_confidence": "HIGH",
                            "review_decision": "ACCEPTED",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            overrides = MODULE.load_review_overrides(override_path)
            document = MODULE.apply_review_override(
                {"official_source_uri": "https://www.example.edu.cn/"},
                overrides,
                "school.json",
            )
            self.assertEqual(
                document["official_source_uri"],
                "https://zs.example.edu.cn/",
            )
            self.assertEqual(document["review_decision"], "ACCEPTED")

    def test_rejects_reviewed_url_on_third_party_domain(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            override_path = Path(temporary) / "overrides.json"
            override_path.write_text(
                json.dumps(
                    {
                        "school.json": {
                            "official_source_uri": "https://www.gaokao.cn/"
                        }
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                MODULE.load_review_overrides(override_path)


if __name__ == "__main__":
    unittest.main()
