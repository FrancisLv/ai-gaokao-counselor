import { describe, expect, it } from "vitest";

import type {
  ReportEligibilityAdvisory,
  ReportPolicyReference,
} from "../api/types";
import {
  policyReferenceLink,
  renderDraftAdvisoryEntry,
  renderPolicyReferences,
  renderPrintAdvisories,
} from "./policy";

const policy: ReportPolicyReference = {
  policyReferenceId: "00000000-0000-0000-0000-000000000084",
  policyIdentityId: "national_physical_exam_guidance_2003",
  policyTitle: "普通高等学校招生体检工作指导意见",
  documentNumber: "教学〔2003〕3号",
  issuers: ["教育部", "卫生部", "中国残疾人联合会"],
  revisionId: "policy_revision_physical_exam",
  revisionLabel: "moe-2026-12-12",
  clauseId: "article-1",
  clausePath: "article-1",
  clauseHeading: "一、患有下列疾病者，学校可以不予录取",
  clauseText:
    "1、严重心脏病……；6、结核病除下列情况外可以不予录取。（1）原发型肺结核……",
  officialUrl:
    "http://www.moe.gov.cn/srcsite/A15/moe_776/s3258/200303/t20030303_79883.html",
  officialViewUrl:
    "https://yz.chsi.com.cn/kyzx/zcdh/200809/20080903/8145649.html",
  backupUrl: "https://www.sceea.cn/Html/202306/Newsdetail_3238.html",
  linkState: "PRIMARY",
  revisionSha256: "d".repeat(64),
  clauseSha256: "e".repeat(64),
};

const advisory: ReportEligibilityAdvisory = {
  advisoryId: "advisory-school",
  advisoryKey: "advisory_cccccccccccccccccccccccc",
  kind: "HEALTH",
  label: "体检提醒",
  conditionText: "六大类疾病",
  message: "患有六大类疾病的考生请谨慎填报所有专业。",
  severity: "CAUTION",
  sourceUnitId: "rsu_cccccccccccccccccccccccc",
  evidenceQuote: "患有下列疾病者，学校可以不予录取。",
  scopeBasis: "ALL_MAJORS_EXPLICIT",
  displayState: "GENERIC",
  contentSha256: "c".repeat(64),
  policyReferences: [policy],
};

describe("shared policy report disclosure", () => {
  it("opens the reviewed policy clause in place and keeps authority identity", () => {
    const html = renderPolicyReferences([policy], "screen");

    expect(html).toContain("<details");
    expect(html).toContain("查看六大类疾病范围");
    expect(html).toContain("一、患有下列疾病者");
    expect(html).toContain("条款原文（含例外情形）");
    expect(html).toContain("教育部政府门户网站");
    expect(html).toContain(`href="${policy.officialUrl}"`);
    expect(html).toContain("不表示系统判定你不符合资格");
    expect(html).not.toContain("学校可以不予录取，因此你不符合资格");
  });

  it("prefers the authoritative HTTP URL over an HTTPS mirror", () => {
    const link = policyReferenceLink(policy);

    expect(link).toEqual({
      href: policy.officialUrl,
      notice: "",
    });
  });

  it("falls back to the HTTPS mirror when authoritative URL is missing", () => {
    const link = policyReferenceLink({
      ...policy,
      officialUrl: "",
    });

    expect(link).toEqual({
      href: policy.officialViewUrl,
      notice: "",
    });
  });

  it("uses a generic label for another policy's first article", () => {
    const html = renderPolicyReferences(
      [
        {
          ...policy,
          policyIdentityId: "another_policy",
          clausePath: "article-1",
        },
      ],
      "screen",
    );

    expect(html).toContain("查看政策条款");
    expect(html).not.toContain("查看六大类疾病范围");
  });

  it("uses the official backup when authoritative and preferred links are unavailable", () => {
    const link = policyReferenceLink({
      ...policy,
      officialUrl: "",
      linkState: "BACKUP",
      officialViewUrl: "",
    });

    expect(link.href).toBe(policy.backupUrl);
    expect(link.notice).toContain("官方备份");
  });

  it("keeps the reviewed snapshot visible when every official link is unavailable", () => {
    const html = renderPolicyReferences(
      [
        {
          ...policy,
          linkState: "UNAVAILABLE",
          officialViewUrl: "",
          backupUrl: "",
        },
      ],
      "screen",
    );

    expect(html).toContain("官方链接暂时不可用");
    expect(html).toContain("审核时保存的正文快照");
    expect(html).toContain("严重心脏病");
    expect(html).not.toContain("<a ");
  });

  it("prints one static policy summary rather than an interactive disclosure", () => {
    const html = renderPolicyReferences([policy], "print");

    expect(html).toContain("政策依据");
    expect(html).toContain("普通高等学校招生体检工作指导意见");
    expect(html).toContain("教学〔2003〕3号");
    expect(html).not.toContain("<details");
  });

  it("keeps the draft entry compact and links to the single report-level reminder", () => {
    const html = renderDraftAdvisoryEntry([advisory]);

    expect(html).toContain('href="#advisories"');
    expect(html).toContain("1 条全校填报提醒");
    expect(html).not.toContain(policy.policyTitle);
    expect(html).not.toContain(policy.clauseText);
  });

  it("prints the school reminder and policy basis once", () => {
    const html = renderPrintAdvisories([advisory]);

    expect(html.match(/class="print-school-advisories"/g)).toHaveLength(1);
    expect(html.match(/普通高等学校招生体检工作指导意见/g)).toHaveLength(1);
    expect(html).toContain(advisory.message);
    expect(html).not.toContain("<details");
  });
});
