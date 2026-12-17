import { describe, expect, it } from "vitest";

import type { ReportEligibilityAdvisory } from "../api/types";
import {
  conciseAdvisoryRule,
  majorAdvisoryPresentation,
  renderMajorAdvisoryIndicator,
  uniqueMajorAdvisories,
} from "./advisory";

function advisory(
  overrides: Partial<ReportEligibilityAdvisory> = {},
): ReportEligibilityAdvisory {
  return {
    advisoryId: "advisory-1",
    advisoryKey: "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
    kind: "HEALTH",
    label: "体检提醒",
    conditionText: "色盲、色弱谨慎填报的专业：生物工程、农学。",
    message:
      "色盲、色弱谨慎填报的专业：生物工程、农学。考生请谨慎填报。",
    severity: "CAUTION",
    sourceUnitId: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
    evidenceQuote: "色盲、色弱谨慎填报。",
    scopeBasis: "NAMED_MAJORS",
    displayState: "GENERIC",
    contentSha256: "a".repeat(64),
    ...overrides,
  };
}

describe("major advisory presentation", () => {
  it("extracts the rule itself without the embedded major list", () => {
    expect(
      conciseAdvisoryRule(
        "色盲、色弱谨慎填报的专业：生物工程、动物科学、农学。",
      ),
    ).toBe("色盲、色弱谨慎填报。");
    expect(
      conciseAdvisoryRule(
        "不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、按键者谨慎填报的专业：除色盲、色弱列出专业外，还包括工商管理。",
      ),
    ).toBe(
      "不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、按键者谨慎填报。",
    );
    expect(
      conciseAdvisoryRule(
        "任何一眼矫正到4.8镜片度数大于800度的，不宜就读土木工程、能源与动力工程等专业。",
      ),
    ).toBe(
      "任何一眼矫正到4.8镜片度数大于800度的，不宜就读本专业。",
    );
  });

  it("keeps an already concise rule and normalizes whitespace", () => {
    expect(
      conciseAdvisoryRule(
        "  考生患有六大类疾病，所有专业请谨慎填报。  ",
      ),
    ).toBe("考生患有六大类疾病，所有专业请谨慎填报。");
  });

  it("labels reminder types and multiple rules", () => {
    const health = advisory();
    const language = advisory({
      advisoryId: "advisory-2",
      advisoryKey: "advisory_bbbbbbbbbbbbbbbbbbbbbbbb",
      kind: "LANGUAGE",
      conditionText: "非英语语种考生慎重报考。",
    });

    expect(majorAdvisoryPresentation([health]).badgeLabel).toBe(
      "体检提醒",
    );
    expect(
      majorAdvisoryPresentation([
        health,
        { ...health, advisoryId: "advisory-3" },
      ]).badgeLabel,
    ).toBe("体检提醒 ×2");
    expect(majorAdvisoryPresentation([language]).badgeLabel).toBe(
      "语种提醒",
    );
    expect(
      majorAdvisoryPresentation([health, language]).badgeLabel,
    ).toBe("填报提醒 ×2");
  });

  it("deduplicates identical rules and renders an accessible hover trigger", () => {
    const first = advisory({ displayState: "MATCHED" });
    const duplicate = advisory({
      advisoryId: "advisory-duplicate",
      evidenceQuote: "另一条相同规则",
      displayState: "GENERIC",
    });
    const html = renderMajorAdvisoryIndicator({
      advisories: [first, duplicate],
    });

    expect(uniqueMajorAdvisories({ advisories: [first, duplicate] })).toEqual(
      [first],
    );
    expect(html).toContain("data-advisory-trigger");
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain("is-matched");
    expect(html).toContain("与你的信息相关");
    expect(html).toContain("色盲、色弱谨慎填报。");
    expect(html).not.toContain("<details");
    expect(html).not.toContain("该提醒不表示系统判定");
  });
});
