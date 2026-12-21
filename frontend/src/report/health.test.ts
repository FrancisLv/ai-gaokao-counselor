import { describe, expect, it } from "vitest";

import type { GlobalHealthPrerequisiteView } from "../api/types";
import { renderBlockedGlobalHealthReport } from "./health";

function stoppedHealth(): GlobalHealthPrerequisiteView {
  return {
    state: "STOPPED",
    questionVersion: "global-health-v1",
    policyAvailable: true,
    unavailableReason: "",
    question: {
      questionVersion: "global-health-v1",
      title: "健康前置确认",
      prompt: "请确认。",
      boundaryNotice:
        "系统无法代替学校或医疗机构进行体检与录取资格认定。",
      options: ["没有", "有", "不确定"],
      policy: {
        policyIdentityId: "national_physical_exam_guidance_2003",
        policyTitle: "普通高等学校招生体检工作指导意见",
        documentNumber: "教学〔2003〕3号",
        issuers: ["教育部", "卫生部", "中国残疾人联合会"],
        revisionId: "revision-1",
        revisionLabel: "moe-2026-12-12",
        revisionStatus: "ACTIVE",
        clauseId: "clause-1",
        clausePath: "article-1",
        clauseHeading: "一、患有下列疾病者，学校可以不予录取",
        clauseText: "第一条严重疾病范围。",
        clauses: [
          {
            clausePath: "article-1/item-1",
            clauseHeading: "",
            clauseText: "严重心脏病、心肌病、高血压病。",
          },
        ],
        officialUrl: "http://www.moe.gov.cn/test-guidance",
        userFacingUrl: "https://yz.chsi.com.cn/test-guidance",
        backupUrl: "https://www.sceea.cn/test-guidance",
        revisionSha256: "a".repeat(64),
        clauseSha256: "b".repeat(64),
      },
    },
  };
}

describe("global health blocked report", () => {
  it("renders a controlled history block without personalized result content", () => {
    const html = renderBlockedGlobalHealthReport(stoppedHealth());

    expect(html).toContain("历史推荐内容已隐藏");
    expect(html).toContain("已停止展示历史推荐报告");
    expect(html).toContain("不会展示学校、专业、概率、排序或其他个性化内容");
    expect(html).toContain("不会删除后台审计数据");
    expect(html).toContain("普通高等学校招生体检工作指导意见");
    expect(html).toContain("教学〔2003〕3号");
    expect(html).toContain("严重心脏病、心肌病、高血压病");
    expect(html).toContain("/account.html#global-health");
    expect(html).toContain("http://www.moe.gov.cn/test-guidance");
    expect(html).not.toContain("中南大学");
    expect(html).not.toContain("录取概率");
  });

  it("does not duplicate nested tuberculosis clauses or generate list numbers", () => {
    const health = stoppedHealth();
    const children = [
      "（1）原发型肺结核、浸润性肺结核已硬结稳定；结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；",
      "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、血行性播散型肺结核治愈后一年以上未复发，经二级以上医院（或结核病防治所）专科检查无变化者；",
      "（3）淋巴腺结核已临床治愈无症状者。",
    ];
    health.question!.policy.clauses = [
      {
        clausePath: "article-1/item-3",
        clauseHeading: "",
        clauseText:
          "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。",
      },
      {
        clausePath: "article-1/item-6",
        clauseHeading: "",
        clauseText:
          "6、结核病除下列情况外可以不予录取。\n" +
          children.join("\n"),
      },
      ...children.map((text, index) => ({
        clausePath: `article-1/item-6/subitem-${index + 1}`,
        clauseHeading: "",
        clauseText: text,
      })),
    ];

    const html = renderBlockedGlobalHealthReport(health);

    expect(html).toContain(
      '<ul class="global-health-clause-list" role="list">',
    );
    expect(html).not.toContain("<ol>");
    expect(html.split(children[0]).length - 1).toBe(1);
    expect(html).toContain(
      "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。",
    );
    expect(html).not.toContain("3.3、");
  });
});
