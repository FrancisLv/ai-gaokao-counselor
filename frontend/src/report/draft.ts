import type {
  FormalReportSection,
  WishlistDraft,
  WishlistDraftGroup,
} from "../api/types";

export interface DraftSaveFeedback {
  kind: "success";
  title: string;
  message: string;
  status: string;
}

export function savedDraftFeedback(
  previousVersion: number,
  savedVersion: number,
): DraftSaveFeedback {
  const updated = previousVersion > 0;
  return {
    kind: "success",
    title: updated ? "草稿更新成功" : "草稿保存成功",
    message: updated
      ? `页面修改已保存为新版本 ${savedVersion}，旧版本仍可在“我的志愿表”中查看。`
      : `当前拟填专业和顺序已保存为版本 ${savedVersion}。`,
    status: updated
      ? `草稿已更新，当前版本 ${savedVersion}`
      : `草稿已保存，当前版本 ${savedVersion}`,
  };
}

export function draftRiskWarningLabels(codes: string[]): string[] {
  const labels: Record<string, string> = {
    SAFE_GUARD_SHORTFALL:
      "稳拿保底数量不足，方案的下限保护较弱。",
    HIGH_SLIP_RATE:
      "估算滑档率达到高风险阈值，请重点检查保底组。",
  };
  return codes.map((code) => labels[code] ?? code);
}

export function defaultMajorCodes(
  section: Pick<FormalReportSection, "majors">,
): string[] {
  const majors = section.majors ?? [];
  const recommended = majors
    .filter((major) => major.selectable && major.recommended)
    .sort(
      (left, right) =>
        (left.recommendationRank || Number.MAX_SAFE_INTEGER) -
          (right.recommendationRank || Number.MAX_SAFE_INTEGER) ||
        left.majorCode.localeCompare(right.majorCode),
    );
  const fallback = majors
    .filter((major) => major.selectable)
    .sort((left, right) => left.majorCode.localeCompare(right.majorCode));
  return (recommended.length ? recommended : fallback)
    .slice(0, 6)
    .map((major) => major.majorCode);
}

export function mergeDraftWithDefaults(
  sections: FormalReportSection[],
  draft: WishlistDraft | null,
): WishlistDraftGroup[] {
  const sectionsByIdentity = new Map(
    sections.map((section) => [
      `${section.universityCode ?? ""}|${section.majorGroup ?? ""}`,
      section,
    ]),
  );
  const savedGroups = draft?.groups ?? [];
  const sourceGroups = savedGroups.length
    ? savedGroups
        .map((group) => sectionsByIdentity.get(groupKey(group)))
        .filter(
          (section): section is FormalReportSection => Boolean(section),
        )
    : sections;
  const saved = new Map(
    savedGroups.map((group) => [
      `${group.universityCode}|${group.majorGroup}`,
      group,
    ]),
  );
  return sourceGroups.map((section) => {
    const universityCode = section.universityCode ?? "";
    const majorGroup = section.majorGroup ?? "";
    const allowed = new Set(
      (section.majors ?? [])
        .filter((major) => major.selectable)
        .map((major) => major.majorCode),
    );
    const candidate = saved.get(`${universityCode}|${majorGroup}`);
    const savedCodes = (candidate?.majorCodes ?? []).filter(
      (code, index, values) =>
        allowed.has(code) && values.indexOf(code) === index,
    );
    const majorCodes = savedCodes.length
      ? savedCodes.slice(0, 6)
      : defaultMajorCodes(section);
    return { universityCode, majorGroup, majorCodes };
  });
}

export function groupKey(group: WishlistDraftGroup): string {
  return `${group.universityCode}|${group.majorGroup}`;
}

export function canSaveDraft(groups: WishlistDraftGroup[]): boolean {
  if (groups.length < 1 || groups.length > 45) return false;
  const identities = new Set<string>();
  return groups.every((group) => {
    const identity = groupKey(group);
    if (identities.has(identity)) return false;
    identities.add(identity);
    return (
      group.universityCode.trim() !== "" &&
      group.majorGroup.trim() !== "" &&
      group.majorCodes.length >= 1 &&
      group.majorCodes.length <= 6 &&
      new Set(group.majorCodes).size === group.majorCodes.length
    );
  });
}
