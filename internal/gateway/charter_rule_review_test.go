package gateway

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestCharterRuleReviewSerializesEvidenceAndValidity(t *testing.T) {
	review := CharterRuleReview{
		Batch: CharterRuleReviewBatch{
			BatchID:                   "batch-1",
			ExtractionContractVersion: "SOURCE_UNIT_COVERAGE_V1",
		},
		Candidates: []CharterRuleReviewCandidate{{
			CandidateID: "candidate-1",
			Evidence: []CharterRuleReviewEvidence{{
				EvidenceID:       "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
				SourceUnitID:     "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
				Quote:            "色盲考生不得报考。",
				Start:            9,
				End:              18,
				QuoteSHA256:      strings.Repeat("c", 64),
				SourceUnitSHA256: strings.Repeat("d", 64),
				Role:             "CONDITION",
			}},
			EvidenceSetSHA256: strings.Repeat("e", 64),
		}},
		ReviewValidity: "STALE",
		ReviewBlockers: []CharterRuleReviewBlocker{{
			Code:         "EVIDENCE_QUOTE_AMBIGUOUS",
			Message:      "证据原文在来源单元内出现多次，无法唯一定位。",
			CandidateID:  "candidate-1",
			SourceUnitID: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
		}},
	}

	payload, err := json.Marshal(review)
	if err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	if err := json.Unmarshal(payload, &body); err != nil {
		t.Fatal(err)
	}
	if body["review_validity"] != "STALE" {
		t.Fatalf("review_validity = %#v", body["review_validity"])
	}
	candidate := body["candidates"].([]any)[0].(map[string]any)
	evidence := candidate["evidence"].([]any)[0].(map[string]any)
	if evidence["source_unit_id"] != "rsu_bbbbbbbbbbbbbbbbbbbbbbbb" ||
		evidence["start"] != float64(9) ||
		evidence["end"] != float64(18) {
		t.Fatalf("evidence = %#v", evidence)
	}
	blockers := body["review_blockers"].([]any)
	if blockers[0].(map[string]any)["code"] != "EVIDENCE_QUOTE_AMBIGUOUS" {
		t.Fatalf("review_blockers = %#v", blockers)
	}
}

func TestCharterRuleReviewSerializesClauseContexts(t *testing.T) {
	review := CharterRuleReview{
		ClauseContexts: []CharterClauseContext{{
			ContextID:       "rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
			GroupingVersion: CharterClauseContextGroupingVersion,
			GroupingBasis:   CharterClauseContextBasisClauseGroup,
			DocID:           "charter:00000000-0000-0000-0000-000000000001",
			SourceSection:   "九、录取原则、规则及要求 > 13. 航空服务艺术与管理专业报考条件",
			Start:           10,
			End:             80,
			Text:            "13.航空服务艺术与管理专业报考条件\n（1）男生身高175厘米～185厘米；",
			TextSHA256:      strings.Repeat("a", 64),
			LeadUnitID:      "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Members: []CharterClauseContextMember{
				{
					UnitID:        "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
					Start:         10,
					End:           34,
					RelativeStart: 0,
					RelativeEnd:   24,
					UnitType:      "ARTICLE",
					UnitRole:      "BODY",
					TextSHA256:    strings.Repeat("b", 64),
				},
				{
					UnitID:        "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
					Start:         35,
					End:           80,
					RelativeStart: 25,
					RelativeEnd:   70,
					UnitType:      "ITEM",
					UnitRole:      "BODY",
					TextSHA256:    strings.Repeat("c", 64),
				},
			},
		}},
	}

	payload, err := json.Marshal(review)
	if err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	if err := json.Unmarshal(payload, &body); err != nil {
		t.Fatal(err)
	}
	contexts, ok := body["clause_contexts"].([]any)
	if !ok || len(contexts) != 1 {
		t.Fatalf("clause_contexts = %#v", body["clause_contexts"])
	}
	context := contexts[0].(map[string]any)
	if context["context_id"] != "rcc_aaaaaaaaaaaaaaaaaaaaaaaa" ||
		context["grouping_version"] != CharterClauseContextGroupingVersion ||
		context["grouping_basis"] != CharterClauseContextBasisClauseGroup ||
		context["lead_unit_id"] != "rsu_aaaaaaaaaaaaaaaaaaaaaaaa" ||
		context["start"] != float64(10) ||
		context["end"] != float64(80) {
		t.Fatalf("context = %#v", context)
	}
	members := context["members"].([]any)
	member := members[1].(map[string]any)
	if member["unit_id"] != "rsu_bbbbbbbbbbbbbbbbbbbbbbbb" ||
		member["relative_start"] != float64(25) ||
		member["relative_end"] != float64(70) {
		t.Fatalf("member = %#v", member)
	}
}

func TestCharterRulePrefilterEfficiencySerializesContextCounts(
	t *testing.T,
) {
	stageContexts := 2
	blockingContexts := 1
	safeSkipContexts := 1
	mainContexts := 1
	efficiency := CharterRulePrefilterEfficiency{
		PrefilterMode:                  "ENABLED",
		SourceUnitCount:                7,
		PrefilterStageCount:            5,
		BlockingGateCount:              3,
		SafeSkipCount:                  2,
		MainModelProcessedCount:        3,
		PrefilterStageContextCount:     &stageContexts,
		BlockingGateContextCount:       &blockingContexts,
		SafeSkipContextCount:           &safeSkipContexts,
		MainModelProcessedContextCount: &mainContexts,
		PrefilterCallCount:             4,
		MainModelCallCount:             6,
	}

	payload, err := json.Marshal(efficiency)
	if err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	if err := json.Unmarshal(payload, &body); err != nil {
		t.Fatal(err)
	}
	if body["prefilter_stage_context_count"] != float64(2) ||
		body["blocking_gate_context_count"] != float64(1) ||
		body["safe_skip_context_count"] != float64(1) ||
		body["main_model_processed_context_count"] != float64(1) ||
		body["prefilter_call_count"] != float64(4) ||
		body["main_model_call_count"] != float64(6) {
		t.Fatalf("prefilter efficiency = %#v", body)
	}
}

func TestCharterRuleReviewSerializesEligibilityPolicyReference(t *testing.T) {
	review := CharterRuleReview{
		Advisories: []CharterEligibilityAdvisory{{
			AdvisoryID: "advisory-1",
			PolicyReferences: []CharterEligibilityPolicyReference{{
				PolicyReferenceID: "policy-reference-1",
				PolicyTitle:       "普通高等学校招生体检工作指导意见",
				DocumentNumber:    "教学〔2003〕3号",
				ClausePath:        "article-1",
				ClauseText:        "一、患有下列疾病者，学校可以不予录取",
				UserFacingURL:     "https://yz.chsi.com.cn/example",
			}},
		}},
	}

	payload, err := json.Marshal(review)
	if err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	if err := json.Unmarshal(payload, &body); err != nil {
		t.Fatal(err)
	}
	advisory := body["advisories"].([]any)[0].(map[string]any)
	references := advisory["policy_references"].([]any)
	reference := references[0].(map[string]any)
	if reference["document_number"] != "教学〔2003〕3号" ||
		reference["clause_path"] != "article-1" ||
		reference["user_facing_url"] !=
			"https://yz.chsi.com.cn/example" {
		t.Fatalf("policy reference = %#v", reference)
	}
}

func TestSemanticRepresentativeAggregatesMemberEvidence(t *testing.T) {
	representative := CharterRuleReviewCandidate{
		CandidateID:            "candidate-representative",
		SemanticRuleID:         "rsr_aaaaaaaaaaaaaaaaaaaaaaaa",
		SemanticRepresentative: true,
		MergedCandidateIDs: []string{
			"candidate-representative",
			"candidate-member",
		},
	}
	member := representative
	member.CandidateID = "candidate-member"
	member.SemanticRepresentative = false
	filtered := semanticRepresentativeReviewCandidates(
		[]CharterRuleReviewCandidate{member, representative},
	)
	if len(filtered) != 1 ||
		filtered[0].CandidateID != representative.CandidateID {
		t.Fatalf("representatives = %#v", filtered)
	}
	evidence := aggregateSemanticCandidateEvidence(
		representative.MergedCandidateIDs,
		map[string][]CharterRuleReviewEvidence{
			"candidate-representative": {
				{
					EvidenceID:   "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
					SourceUnitID: "rsu_second",
					Start:        2,
					End:          4,
					Role:         "MAJOR_SCOPE",
				},
			},
			"candidate-member": {
				{
					EvidenceID:   "ev_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
					SourceUnitID: "rsu_first",
					Start:        0,
					End:          3,
					Role:         "CONDITION",
				},
				{
					EvidenceID:   "ev_cccccccccccccccccccccccccccccccc",
					SourceUnitID: "rsu_second",
					Start:        2,
					End:          4,
					Role:         "MAJOR_SCOPE",
				},
			},
		},
		map[string]int{"rsu_first": 1, "rsu_second": 2},
	)
	if len(evidence) != 2 ||
		evidence[0].SourceUnitID != "rsu_first" ||
		evidence[1].SourceUnitID != "rsu_second" {
		t.Fatalf("aggregated evidence = %#v", evidence)
	}
}

func TestSemanticCandidateEvidenceKeepsPrimaryAndAggregate(t *testing.T) {
	representative := CharterRuleReviewCandidate{
		CandidateID:            "candidate-representative",
		SemanticRuleID:         "rsr_aaaaaaaaaaaaaaaaaaaaaaaa",
		SemanticRepresentative: true,
		MergedCandidateIDs: []string{
			"candidate-representative",
			"candidate-member",
		},
	}
	evidenceByCandidate := map[string][]CharterRuleReviewEvidence{
		representative.CandidateID: {
			{
				SourceUnitID: "rsu_primary",
				Start:        0,
				End:          3,
				Role:         "CONDITION",
			},
		},
		"candidate-member": {
			{
				SourceUnitID: "rsu_member",
				Start:        0,
				End:          5,
				Role:         "MAJOR_SCOPE",
			},
		},
	}
	unitStarts := map[string]int{
		"rsu_primary": 0,
		"rsu_member":  10,
	}
	selected := []CharterRuleReviewCandidate{representative}
	populateCharterRuleReviewCandidateEvidence(
		selected,
		evidenceByCandidate,
		unitStarts,
	)

	if len(selected[0].PrimaryEvidence) != 1 ||
		selected[0].PrimaryEvidence[0].SourceUnitID != "rsu_primary" {
		t.Fatalf("primary evidence = %#v", selected[0].PrimaryEvidence)
	}
	if len(selected[0].Evidence) != 2 {
		t.Fatalf("aggregated evidence = %#v", selected[0].Evidence)
	}
	if selected[0].EvidenceSetSHA256 == "" {
		t.Fatal("aggregated evidence hash must remain populated")
	}
}

func TestSemanticRepresentativeAggregatesMemberExecutionScopes(t *testing.T) {
	representative := CharterRuleReviewCandidate{
		CandidateID:            "candidate-representative",
		SemanticRuleID:         "rsr_aaaaaaaaaaaaaaaaaaaaaaaa",
		SemanticRepresentative: true,
		MergedCandidateIDs: []string{
			"candidate-representative",
			"candidate-member",
		},
		ScopeCompilation: json.RawMessage(`{
			"scope_basis":"NAMED_MAJORS",
			"source_major_names":["化学","会计学","设计艺术类"],
			"compiled_scope_status":"NEEDS_REVIEW",
			"compiled_offers":[{
				"province":"湖南",
				"application_year":2025,
				"category":"历史类",
				"batch":"本科批",
				"major_group":"（02）",
				"major_code":"82",
				"major_name":"会计学"
			}],
			"matches":[],
			"missing_major_names":["设计艺术类"],
			"ambiguous_major_names":[],
			"diagnostics":[{
				"code":"MAJOR_SCOPE_PLAN_MISSING",
				"source_major_name":"设计艺术类"
			}],
			"adapter_version":"hunan-3plus1plus2-v1",
			"adapter_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			"plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
			"dependency_sha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
		}`),
	}
	member := representative
	member.CandidateID = "candidate-member"
	member.SemanticRepresentative = false
	member.ScopeCompilation = json.RawMessage(`{
		"scope_basis":"NAMED_MAJORS",
		"source_major_names":["化学","会计学","设计艺术类"],
		"compiled_scope_status":"NEEDS_REVIEW",
		"compiled_offers":[{
			"province":"湖南",
			"application_year":2025,
			"category":"物理类",
			"batch":"本科批",
			"major_group":"（01）",
			"major_code":"81",
			"major_name":"化学"
		}],
		"matches":[],
		"missing_major_names":["设计艺术类"],
		"ambiguous_major_names":[],
		"diagnostics":[{
			"code":"MAJOR_SCOPE_PLAN_MISSING",
			"source_major_name":"设计艺术类"
		}],
		"adapter_version":"hunan-3plus1plus2-v1",
		"adapter_sha256":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		"plan_snapshot_sha256":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		"dependency_sha256":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
	}`)

	filtered := semanticRepresentativeReviewCandidates(
		[]CharterRuleReviewCandidate{member, representative},
	)
	if len(filtered) != 1 {
		t.Fatalf("representatives = %#v", filtered)
	}
	var compilation struct {
		CompiledScopeStatus string   `json:"compiled_scope_status"`
		Offers              []any    `json:"compiled_offers"`
		MissingMajorNames   []string `json:"missing_major_names"`
	}
	if err := json.Unmarshal(filtered[0].ScopeCompilation, &compilation); err != nil {
		t.Fatal(err)
	}
	if compilation.CompiledScopeStatus != "NEEDS_REVIEW" {
		t.Fatalf("status = %q", compilation.CompiledScopeStatus)
	}
	if len(compilation.Offers) != 2 {
		t.Fatalf("offers = %#v", compilation.Offers)
	}
	if len(compilation.MissingMajorNames) != 1 ||
		compilation.MissingMajorNames[0] != "设计艺术类" {
		t.Fatalf("missing majors = %#v", compilation.MissingMajorNames)
	}
}

func TestRuleFeedbackAndJobSerializeSourceUnitContract(t *testing.T) {
	review := CharterRuleReview{
		Feedbacks: []CharterRuleReviewFeedback{{
			FeedbackID:            "feedback-1",
			SemanticRuleID:        "rsr_aaaaaaaaaaaaaaaaaaaaaaaa",
			SourceUnitIDs:         []string{"rsu_aaaaaaaaaaaaaaaaaaaaaaaa"},
			ClauseGroupID:         "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
			EvidenceIDs:           []string{"ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},
			TargetContractVersion: "SOURCE_UNIT_FEEDBACK_V1",
		}},
		Jobs: []RuleReextractionJob{{
			JobID:                       "job-1",
			RequestedUnitIDs:            []string{"rsu_aaaaaaaaaaaaaaaaaaaaaaaa"},
			SourceSnapshotSHA256:        strings.Repeat("a", 64),
			UnitSnapshotSHA256:          strings.Repeat("b", 64),
			SkillVersionID:              "rule_skill_000000000000000000000001",
			SkillContentSHA256:          strings.Repeat("c", 64),
			ExtractionVersion:           "source-unit-v3",
			PromptKey:                   "m8_rule_reextract_units",
			PromptVersion:               "v2",
			SchemaKey:                   "m8_rule_extract_units_v1",
			SchemaVersion:               "v1",
			ReextractionContractVersion: "SOURCE_UNIT_REEXTRACT_V1",
		}},
	}

	payload, err := json.Marshal(review)
	if err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	if err := json.Unmarshal(payload, &body); err != nil {
		t.Fatal(err)
	}
	feedback := body["feedbacks"].([]any)[0].(map[string]any)
	if feedback["semantic_rule_id"] != "rsr_aaaaaaaaaaaaaaaaaaaaaaaa" ||
		feedback["target_contract_version"] != "SOURCE_UNIT_FEEDBACK_V1" ||
		len(feedback["source_unit_ids"].([]any)) != 1 ||
		len(feedback["evidence_ids"].([]any)) != 1 {
		t.Fatalf("feedback = %#v", feedback)
	}
	job := body["jobs"].([]any)[0].(map[string]any)
	if job["prompt_key"] != "m8_rule_reextract_units" ||
		job["prompt_version"] != "v2" ||
		job["extraction_version"] != "source-unit-v3" ||
		job["reextraction_contract_version"] !=
			"SOURCE_UNIT_REEXTRACT_V1" ||
		len(job["requested_unit_ids"].([]any)) != 1 {
		t.Fatalf("job = %#v", job)
	}
}

func TestRetryReextractionUsesCurrentSourceUnitVersions(t *testing.T) {
	promptKey, promptVersion, schemaKey, schemaVersion :=
		reextractionRetryVersions(
			ruleReextractionSourceUnit,
			"",
		)
	if promptKey != "m8_rule_reextract_units" ||
		promptVersion != "v11" ||
		schemaKey != "m8_rule_extract_units_v7" ||
		schemaVersion != "v1" {
		t.Fatalf(
			"versions = %s@%s %s@%s",
			promptKey,
			promptVersion,
			schemaKey,
			schemaVersion,
		)
	}
	legacyPrompt, legacyPromptVersion, legacySchema, legacySchemaVersion :=
		reextractionRetryVersions(ruleReextractionLegacy, "")
	if legacyPrompt != "" ||
		legacyPromptVersion != "" ||
		legacySchema != "" ||
		legacySchemaVersion != "" {
		t.Fatalf(
			"legacy versions = %s@%s %s@%s",
			legacyPrompt,
			legacyPromptVersion,
			legacySchema,
			legacySchemaVersion,
		)
	}
}

func TestRetryReextractionUsesContextVersionsForV5(t *testing.T) {
	promptKey, promptVersion, schemaKey, schemaVersion :=
		reextractionRetryVersions(
			ruleReextractionSourceUnit,
			charterClauseContextExtractionVersion,
		)
	if promptKey != charterClauseContextReextractPromptKey ||
		promptVersion != charterClauseContextReextractPromptVer ||
		schemaKey != charterClauseContextSchemaKey ||
		schemaVersion != charterClauseContextSchemaVersion {
		t.Fatalf(
			"versions = %s@%s %s@%s",
			promptKey,
			promptVersion,
			schemaKey,
			schemaVersion,
		)
	}
}

func TestMissingAdvisoryFeedbackHasDedicatedReasonsAndEligibility(
	t *testing.T,
) {
	if label, ok := ruleFeedbackReasonLabel(
		ruleFeedbackMissingAdvisory,
		"ADVISORY_NOT_EXTRACTED",
	); !ok || label != "漏掉了资格风险提醒" {
		t.Fatalf("advisory reason = %q, %v", label, ok)
	}
	if !canReextractMissingAdvisory(
		"UNSUPPORTED",
		"MODEL_SOURCE_UNIT_V1",
	) {
		t.Fatal("ordinary unsupported model failure must allow advisory reextraction")
	}
	if canReextractMissingAdvisory(
		"UNSUPPORTED",
		deterministicUnscopedHealthDispositionSource,
	) {
		t.Fatal("deterministic health fallback must not allow reextraction")
	}
	if canReextractMissingAdvisory("ADVISORY", "MODEL_SOURCE_UNIT_V1") {
		t.Fatal("resolved advisory must not be reextracted as missing")
	}
}

func TestAssessCharterRuleEvidenceRejectsMismatchedOffsetsDespiteRepeatedText(
	t *testing.T,
) {
	units := []CharterRuleReviewSourceUnit{
		{
			UnitID:     "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			Start:      0,
			End:        30,
			Text:       "第一条 重复\n不得报考。再次不得报考。",
			TextSHA256: sha256Hex("第一条 重复\n不得报考。再次不得报考。"),
			UnitType:   "ARTICLE",
		},
		{
			UnitID:     "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
			Start:      31,
			End:        48,
			Text:       "第二条 其他\n只招英语。",
			TextSHA256: sha256Hex("第二条 其他\n只招英语。"),
			UnitType:   "ARTICLE",
		},
	}
	candidates := []CharterRuleReviewCandidate{{
		CandidateID:          "candidate-1",
		ClauseClassification: "HARD_REQUIREMENT",
		ReviewStatus:         "PENDING",
	}}
	evidence := []persistedCharterRuleEvidence{
		{
			CandidateID:      "candidate-1",
			EvidenceID:       "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			SourceUnitID:     units[0].UnitID,
			Quote:            "不得报考。",
			Start:            6,
			End:              11,
			QuoteSHA256:      sha256Hex("不得报考。"),
			SourceUnitSHA256: units[0].TextSHA256,
			Role:             "CONDITION",
			Ordinal:          0,
		},
		{
			CandidateID:      "candidate-1",
			EvidenceID:       "ev_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
			SourceUnitID:     units[1].UnitID,
			Quote:            "只招英语。",
			Start:            0,
			End:              5,
			QuoteSHA256:      sha256Hex("只招英语。"),
			SourceUnitSHA256: units[1].TextSHA256,
			Role:             "MAJOR_SCOPE",
			Ordinal:          1,
		},
	}

	assessment := assessCharterRuleEvidence(
		units,
		candidates,
		evidence,
	)

	if hasCharterReviewBlocker(assessment.Blockers, "EVIDENCE_QUOTE_AMBIGUOUS") {
		t.Fatalf("persisted offsets must not be reclassified as ambiguous: %#v", assessment.Blockers)
	}
	mismatches := 0
	for _, blocker := range assessment.Blockers {
		if blocker.Code == "EVIDENCE_QUOTE_MISMATCH" {
			mismatches++
		}
	}
	if mismatches != 2 {
		t.Fatalf("blockers = %#v", assessment.Blockers)
	}
}

func TestAssessCharterRuleEvidenceAcceptsOffsetDisambiguatedSubstring(
	t *testing.T,
) {
	text := "1.不招色盲的专业：人文地理与城乡规划、城乡规划。"
	byteStart := strings.LastIndex(text, "城乡规划")
	start := len([]rune(text[:byteStart]))
	unit := CharterRuleReviewSourceUnit{
		UnitID:     "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
		DocID:      "charter:doc",
		Text:       text,
		TextSHA256: sha256Hex(text),
		UnitType:   "ITEM",
	}
	condition := "不招色盲的专业"
	conditionStart := len([]rune(text[:strings.Index(text, condition)]))
	candidate := CharterRuleReviewCandidate{
		CandidateID:          "candidate-1",
		DocID:                unit.DocID,
		ClauseClassification: "HARD_REQUIREMENT",
		ReviewStatus:         "PENDING",
		NormalizedRuleJSON: `{
			"scope_basis":"NAMED_MAJORS",
			"major_names":["城乡规划"]
		}`,
	}

	assessment := assessCharterRuleEvidence(
		[]CharterRuleReviewSourceUnit{unit},
		[]CharterRuleReviewCandidate{candidate},
		[]persistedCharterRuleEvidence{
			{
				CandidateID:      candidate.CandidateID,
				EvidenceID:       "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
				SourceUnitID:     unit.UnitID,
				Quote:            condition,
				Start:            conditionStart,
				End:              conditionStart + len([]rune(condition)),
				QuoteSHA256:      sha256Hex(condition),
				SourceUnitSHA256: unit.TextSHA256,
				Role:             "CONDITION",
				Ordinal:          0,
			},
			{
				CandidateID:      candidate.CandidateID,
				EvidenceID:       "ev_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
				SourceUnitID:     unit.UnitID,
				Quote:            "城乡规划",
				Start:            start,
				End:              start + len([]rune("城乡规划")),
				QuoteSHA256:      sha256Hex("城乡规划"),
				SourceUnitSHA256: unit.TextSHA256,
				Role:             "MAJOR_SCOPE",
				Ordinal:          1,
			},
		},
	)

	if len(assessment.Blockers) != 0 {
		t.Fatalf("blockers = %#v", assessment.Blockers)
	}
	if assessment.EvidenceSetSHA256 == "" {
		t.Fatal("evidence set hash is empty")
	}
}

func TestCharterEvidenceApprovalRequiresValidSourceUnitReview(t *testing.T) {
	tests := []struct {
		name     string
		contract string
		validity string
		want     bool
	}{
		{
			name:     "legacy remains read only",
			contract: "LEGACY_CHUNK_V1",
			validity: "LEGACY",
			want:     false,
		},
		{
			name:     "new valid evidence can be approved",
			contract: "SOURCE_UNIT_COVERAGE_V1",
			validity: "VALID",
			want:     true,
		},
		{
			name:     "new stale evidence is blocked",
			contract: "SOURCE_UNIT_COVERAGE_V1",
			validity: "STALE",
			want:     false,
		},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			if got := charterEvidenceAllowsApproval(
				test.contract,
				test.validity,
			); got != test.want {
				t.Fatalf("charterEvidenceAllowsApproval() = %t, want %t", got, test.want)
			}
		})
	}
}

func TestNamedMajorScopeRequiresServerVerifiedScopeEvidence(t *testing.T) {
	unit := CharterRuleReviewSourceUnit{
		UnitID:     "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
		DocID:      "charter:doc",
		Text:       "商务英语专业限招英语语种考生。",
		TextSHA256: sha256Hex("商务英语专业限招英语语种考生。"),
	}
	assessment := assessCharterRuleEvidence(
		[]CharterRuleReviewSourceUnit{unit},
		[]CharterRuleReviewCandidate{{
			CandidateID:          "candidate-1",
			DocID:                unit.DocID,
			ClauseClassification: "HARD_REQUIREMENT",
			ReviewStatus:         "PENDING",
			NormalizedRuleJSON: `{
				"scope_basis":"NAMED_MAJORS",
				"major_names":["商务英语"]
			}`,
		}},
		[]persistedCharterRuleEvidence{{
			CandidateID:      "candidate-1",
			EvidenceID:       "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
			SourceUnitID:     unit.UnitID,
			Quote:            unit.Text,
			Start:            0,
			End:              15,
			QuoteSHA256:      sha256Hex(unit.Text),
			SourceUnitSHA256: unit.TextSHA256,
			Role:             "CONDITION",
			Ordinal:          0,
		}},
	)

	if !hasCharterReviewBlocker(
		assessment.Blockers,
		"EVIDENCE_MAJOR_SCOPE_MISSING",
	) {
		t.Fatalf("blockers = %#v", assessment.Blockers)
	}
}

func TestProvinceApplicabilityRequiresVerifiedEvidence(t *testing.T) {
	text := "在京招生的外培计划专业，外语单科成绩不得低于120分。"
	unit := CharterRuleReviewSourceUnit{
		UnitID:     "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
		DocID:      "charter:doc",
		Text:       text,
		TextSHA256: sha256Hex(text),
	}
	candidate := CharterRuleReviewCandidate{
		CandidateID:          "candidate-1",
		DocID:                unit.DocID,
		ClauseClassification: "HARD_REQUIREMENT",
		ReviewStatus:         "PENDING",
		NormalizedRuleJSON: `{
			"scope_basis":"SPECIAL_PLAN",
			"major_names":[],
			"special_plan_names":["外培计划"],
			"applicable_provinces":["北京"]
		}`,
	}
	conditionEvidence := persistedCharterRuleEvidence{
		CandidateID:      candidate.CandidateID,
		EvidenceID:       "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		SourceUnitID:     unit.UnitID,
		Quote:            text,
		Start:            0,
		End:              len([]rune(text)),
		QuoteSHA256:      sha256Hex(text),
		SourceUnitSHA256: unit.TextSHA256,
		Role:             "CONDITION",
		Ordinal:          0,
	}
	scopeEvidence := conditionEvidence
	scopeEvidence.EvidenceID = "ev_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	scopeEvidence.Role = "MAJOR_SCOPE"
	scopeEvidence.Ordinal = 1
	assessment := assessCharterRuleEvidence(
		[]CharterRuleReviewSourceUnit{unit},
		[]CharterRuleReviewCandidate{candidate},
		[]persistedCharterRuleEvidence{
			conditionEvidence,
			scopeEvidence,
		},
	)
	if !hasCharterReviewBlocker(
		assessment.Blockers,
		"EVIDENCE_APPLICABILITY_MISSING",
	) {
		t.Fatalf("blockers = %#v", assessment.Blockers)
	}

	applicabilityEvidence := conditionEvidence
	applicabilityEvidence.EvidenceID = "ev_cccccccccccccccccccccccccccccccc"
	applicabilityEvidence.Role = "APPLICABILITY"
	applicabilityEvidence.Ordinal = 2
	assessment = assessCharterRuleEvidence(
		[]CharterRuleReviewSourceUnit{unit},
		[]CharterRuleReviewCandidate{candidate},
		[]persistedCharterRuleEvidence{
			conditionEvidence,
			scopeEvidence,
			applicabilityEvidence,
		},
	)
	if hasCharterReviewBlocker(
		assessment.Blockers,
		"EVIDENCE_APPLICABILITY_MISSING",
	) {
		t.Fatalf("blockers = %#v", assessment.Blockers)
	}
}

func TestCharterRuleReviewSerializesSourceUnitCoverage(t *testing.T) {
	review := CharterRuleReview{
		SourceUnits: []CharterRuleReviewSourceUnit{{
			UnitID:         "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
			ClauseGroupID:  "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
			SourceSection:  "第一章 > 第一条",
			Start:          0,
			End:            12,
			Text:           "第一条 招生要求。",
			TextSHA256:     "a" + strings.Repeat("b", 63),
			UnitType:       "ARTICLE",
			UnitRole:       "BODY",
			HardCue:        true,
			HardCueKinds:   []string{"PROHIBITION"},
			Disposition:    "UNSUPPORTED",
			FailureCode:    "RULE_MODEL_SCHEMA_REJECTED",
			FailureMessage: "供应商输出不符合已注册 response schema",
			AttemptCount:   3,
			SplitDepth:     2,
			CandidateIDs:   []string{},
		}},
		Coverage: &CharterRuleReviewCoverage{
			TotalUnits:                   1,
			HardCueUnits:                 1,
			DisposedUnits:                0,
			UnresolvedUnits:              1,
			UnresolvedZeroCandidateUnits: 1,
		},
	}

	payload, err := json.Marshal(review)
	if err != nil {
		t.Fatal(err)
	}
	var body map[string]any
	if err := json.Unmarshal(payload, &body); err != nil {
		t.Fatal(err)
	}
	units, ok := body["source_units"].([]any)
	if !ok || len(units) != 1 {
		t.Fatalf("source_units = %#v", body["source_units"])
	}
	unit := units[0].(map[string]any)
	if unit["unit_id"] == "" || unit["disposition"] != "UNSUPPORTED" ||
		len(unit["candidate_ids"].([]any)) != 0 {
		t.Fatalf("unit = %#v", unit)
	}
	if unit["failure_code"] != "RULE_MODEL_SCHEMA_REJECTED" ||
		unit["attempt_count"] != float64(3) ||
		unit["split_depth"] != float64(2) {
		t.Fatalf("failure detail = %#v", unit)
	}
	coverage := body["coverage"].(map[string]any)
	if coverage["unresolved_units"] != float64(1) ||
		coverage["unresolved_zero_candidate_units"] != float64(1) {
		t.Fatalf("coverage = %#v", coverage)
	}
}
