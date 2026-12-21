import { describe, expect, it } from "vitest";

import type { GlobalHealthPolicyClauseView } from "./api/types";
import { visibleGlobalHealthPolicyClauses } from "./globalHealthPolicy";

const childOne =
  "（1）原发型肺结核、浸润性肺结核已硬结稳定；结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；";
const childTwo =
  "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、血行性播散型肺结核治愈后一年以上未复发，经二级以上医院（或结核病防治所）专科检查无变化者；";
const childThree = "（3）淋巴腺结核已临床治愈无症状者。";

function commonClauses(
  parentText: string,
): GlobalHealthPolicyClauseView[] {
  return [
    {
      clausePath: "article-1/item-3",
      clauseHeading: "",
      clauseText:
        "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。",
    },
    {
      clausePath: "article-1/item-6",
      clauseHeading: "",
      clauseText: parentText,
    },
    {
      clausePath: "article-1/item-6/subitem-1",
      clauseHeading: "",
      clauseText: childOne,
    },
    {
      clausePath: "article-1/item-6/subitem-2",
      clauseHeading: "",
      clauseText: childTwo,
    },
    {
      clausePath: "article-1/item-6/subitem-3",
      clauseHeading: "",
      clauseText: childThree,
    },
  ];
}

describe("visible global health policy clauses", () => {
  it("hides child clauses only when the parent already contains their full text", () => {
    const clauses = commonClauses(
      `6、结核病除下列情况外可以不予录取。\n${childOne}\n${childTwo}\n${childThree}`,
    );

    const visible = visibleGlobalHealthPolicyClauses(clauses);

    expect(visible.map((item) => item.clausePath)).toEqual([
      "article-1/item-3",
      "article-1/item-6",
    ]);
    expect(visible[1].clauseText).toContain(childThree);
  });

  it("keeps child clauses when a parent does not contain their full text", () => {
    const clauses = commonClauses(
      "6、结核病除下列情况外可以不予录取。",
    );

    const visible = visibleGlobalHealthPolicyClauses(clauses);

    expect(visible.map((item) => item.clausePath)).toEqual(
      clauses.map((item) => item.clausePath),
    );
  });
});
