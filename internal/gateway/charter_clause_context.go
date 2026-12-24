package gateway

import (
	"fmt"
	"regexp"
	"sort"
	"strings"
)

const (
	CharterClauseContextGroupingVersion   = "complete-clause-context-v2"
	CharterClauseContextGroupingVersionV3 = "complete-clause-context-v3"
	CharterClauseContextBasisClauseGroup  = "CLAUSE_GROUP"
	CharterClauseContextBasisLeadInItems  = "LEAD_IN_ITEMS"
	CharterClauseContextBasisSectionGroup = "SECTION_GROUP"
	CharterClauseContextBasisSingleton    = "SINGLETON"
	CharterClauseContextBasisTableRow     = "TABLE_ROW"
)

// CharterClauseContext is a deterministic, read-only view of one complete
// clause. All offsets use Unicode code points.
type CharterClauseContext struct {
	ContextID       string                       `json:"context_id"`
	GroupingVersion string                       `json:"grouping_version"`
	GroupingBasis   string                       `json:"grouping_basis"`
	DocID           string                       `json:"doc_id"`
	SourceSection   string                       `json:"source_section"`
	Start           int                          `json:"start"`
	End             int                          `json:"end"`
	Text            string                       `json:"text"`
	TextSHA256      string                       `json:"text_sha256"`
	LeadUnitID      string                       `json:"lead_unit_id"`
	Members         []CharterClauseContextMember `json:"members"`
}

// CharterClauseContextMember identifies one rule source unit in a clause
// context. All offsets use Unicode code points.
type CharterClauseContextMember struct {
	UnitID        string `json:"unit_id"`
	Start         int    `json:"start"`
	End           int    `json:"end"`
	RelativeStart int    `json:"relative_start"`
	RelativeEnd   int    `json:"relative_end"`
	UnitType      string `json:"unit_type"`
	UnitRole      string `json:"unit_role"`
	TextSHA256    string `json:"text_sha256"`
}

type charterClauseContextGroup struct {
	units []CharterRuleReviewSourceUnit
	basis string
}

var charterClauseLeadInPattern = regexp.MustCompile(
	`(?:如下|以下|下列)\s*[:：]?\s*$|[:：]\s*$`,
)

func buildCharterClauseContexts(
	revisionID string,
	fullText string,
	units []CharterRuleReviewSourceUnit,
) ([]CharterClauseContext, error) {
	if len(units) == 0 {
		return []CharterClauseContext{}, nil
	}
	orderedUnits := append([]CharterRuleReviewSourceUnit(nil), units...)
	sort.SliceStable(orderedUnits, func(left, right int) bool {
		if orderedUnits[left].Start != orderedUnits[right].Start {
			return orderedUnits[left].Start < orderedUnits[right].Start
		}
		if orderedUnits[left].End != orderedUnits[right].End {
			return orderedUnits[left].End < orderedUnits[right].End
		}
		return orderedUnits[left].UnitID < orderedUnits[right].UnitID
	})
	fullRunes := []rune(fullText)
	groups := groupCharterClauseContextUnits(orderedUnits)
	groups = mergeCharterClauseLeadInGroups(groups)
	groups = mergeCharterClauseSectionParagraphGroups(groups, orderedUnits)
	contexts := make([]CharterClauseContext, 0, len(groups))
	for _, group := range groups {
		context, err := buildCharterClauseContext(
			strings.TrimSpace(revisionID),
			fullRunes,
			group,
		)
		if err != nil {
			return nil, err
		}
		contexts = append(contexts, context)
	}
	return contexts, nil
}

func groupCharterClauseContextUnits(
	units []CharterRuleReviewSourceUnit,
) []charterClauseContextGroup {
	groups := make([]charterClauseContextGroup, 0, len(units))
	for index := 0; index < len(units); {
		unit := units[index]
		if unit.UnitType == "TABLE_ROW" || strings.TrimSpace(unit.ClauseGroupID) == "" {
			basis := CharterClauseContextBasisSingleton
			if unit.UnitType == "TABLE_ROW" {
				basis = CharterClauseContextBasisTableRow
			}
			groups = append(groups, charterClauseContextGroup{
				units: []CharterRuleReviewSourceUnit{unit},
				basis: basis,
			})
			index++
			continue
		}
		end := index + 1
		for end < len(units) &&
			units[end].UnitType != "TABLE_ROW" &&
			strings.TrimSpace(units[end].ClauseGroupID) ==
				strings.TrimSpace(unit.ClauseGroupID) &&
			sameCharterClauseContextSection(unit, units[end]) {
			end++
		}
		basis := CharterClauseContextBasisSingleton
		if end-index > 1 {
			basis = CharterClauseContextBasisClauseGroup
		}
		groups = append(groups, charterClauseContextGroup{
			units: append([]CharterRuleReviewSourceUnit(nil), units[index:end]...),
			basis: basis,
		})
		index = end
	}
	return groups
}

func mergeCharterClauseLeadInGroups(
	groups []charterClauseContextGroup,
) []charterClauseContextGroup {
	merged := make([]charterClauseContextGroup, 0, len(groups))
	for index := 0; index < len(groups); {
		current := groups[index]
		if !isCharterClauseLeadInGroup(current) {
			merged = append(merged, current)
			index++
			continue
		}
		lead := current.units[0]
		contextUnits := append(
			[]CharterRuleReviewSourceUnit(nil),
			current.units...,
		)
		expectedStyle := ""
		expectedNumber := 0
		nextIndex := index + 1
		for nextIndex < len(groups) {
			next := groups[nextIndex]
			if !charterClauseGroupSharesSection(lead, next) {
				break
			}
			if style, nextNumber, ok := charterClauseGroupItemStep(
				next,
				expectedStyle,
				expectedNumber,
			); ok {
				contextUnits = append(contextUnits, next.units...)
				expectedStyle = style
				expectedNumber = nextNumber
				nextIndex++
				continue
			}
			if nextIndex+1 < len(groups) &&
				isCharterClauseContinuationGroup(next) &&
				charterClauseGroupSharesSection(lead, groups[nextIndex+1]) {
				if style, nextNumber, ok := charterClauseGroupItemStep(
					groups[nextIndex+1],
					expectedStyle,
					expectedNumber,
				); ok {
					contextUnits = append(contextUnits, next.units...)
					contextUnits = append(
						contextUnits,
						groups[nextIndex+1].units...,
					)
					expectedStyle = style
					expectedNumber = nextNumber
					nextIndex += 2
					continue
				}
			}
			break
		}
		basis := current.basis
		if len(contextUnits) > 1 {
			basis = CharterClauseContextBasisLeadInItems
		}
		merged = append(merged, charterClauseContextGroup{
			units: contextUnits,
			basis: basis,
		})
		index = nextIndex
	}
	return merged
}

func mergeCharterClauseSectionParagraphGroups(
	groups []charterClauseContextGroup,
	orderedUnits []CharterRuleReviewSourceUnit,
) []charterClauseContextGroup {
	parentSections := map[string]bool{}
	for _, unit := range orderedUnits {
		parts := make([]string, 0, 3)
		for _, part := range strings.Split(unit.SourceSection, " > ") {
			part = strings.TrimSpace(part)
			if part != "" {
				parts = append(parts, part)
			}
		}
		for end := 1; end < len(parts); end++ {
			parentSections[strings.Join(parts[:end], " > ")] = true
		}
	}
	eligible := func(group charterClauseContextGroup) bool {
		if len(group.units) != 1 ||
			group.basis != CharterClauseContextBasisSingleton {
			return false
		}
		unit := group.units[0]
		if unit.UnitType != "PARAGRAPH" {
			return false
		}
		if _, _, numbered := charterClauseNumberedItem(unit.Text); numbered {
			return false
		}
		section := strings.TrimSpace(unit.SourceSection)
		return section != "" && section != "招生章程" &&
			!parentSections[section]
	}
	merged := make([]charterClauseContextGroup, 0, len(groups))
	for index := 0; index < len(groups); {
		current := groups[index]
		if !eligible(current) {
			merged = append(merged, current)
			index++
			continue
		}
		section := strings.TrimSpace(current.units[0].SourceSection)
		combined := append([]CharterRuleReviewSourceUnit(nil), current.units...)
		nextIndex := index + 1
		for nextIndex < len(groups) &&
			eligible(groups[nextIndex]) &&
			strings.TrimSpace(groups[nextIndex].units[0].SourceSection) == section {
			combined = append(combined, groups[nextIndex].units...)
			nextIndex++
		}
		if len(combined) > 1 {
			merged = append(merged, charterClauseContextGroup{
				units: combined,
				basis: CharterClauseContextBasisSectionGroup,
			})
		} else {
			merged = append(merged, current)
		}
		index = nextIndex
	}
	return merged
}

func isCharterClauseLeadInGroup(group charterClauseContextGroup) bool {
	if len(group.units) != 1 || group.basis != CharterClauseContextBasisSingleton {
		return false
	}
	unit := group.units[0]
	return unit.UnitType != "TABLE_ROW" &&
		charterClauseLeadInPattern.MatchString(strings.TrimSpace(unit.Text))
}

func charterClauseGroupSharesSection(
	lead CharterRuleReviewSourceUnit,
	group charterClauseContextGroup,
) bool {
	if len(group.units) == 0 {
		return false
	}
	for _, unit := range group.units {
		if unit.UnitType == "TABLE_ROW" ||
			!sameCharterClauseContextSection(lead, unit) {
			return false
		}
	}
	return true
}

func isCharterClauseContinuationGroup(
	group charterClauseContextGroup,
) bool {
	if len(group.units) != 1 ||
		group.basis != CharterClauseContextBasisSingleton {
		return false
	}
	unit := group.units[0]
	if unit.UnitType == "TABLE_ROW" {
		return false
	}
	_, _, numbered := charterClauseNumberedItem(unit.Text)
	return !numbered
}

func charterClauseGroupItemStep(
	group charterClauseContextGroup,
	expectedStyle string,
	expectedNumber int,
) (string, int, bool) {
	style := expectedStyle
	nextNumber := expectedNumber
	foundNumbered := false
	for _, unit := range group.units {
		if unit.UnitType == "TABLE_ROW" {
			return "", 0, false
		}
		unitStyle, ordinal, numbered := charterClauseNumberedItem(unit.Text)
		if !numbered {
			if len(group.units) == 1 {
				return "", 0, false
			}
			continue
		}
		if style == "" {
			if ordinal <= 0 {
				return "", 0, false
			}
			style = unitStyle
			nextNumber = ordinal
		}
		if unitStyle != style || ordinal != nextNumber {
			return "", 0, false
		}
		foundNumbered = true
		nextNumber++
	}
	if !foundNumbered {
		return "", 0, false
	}
	return style, nextNumber, true
}

func charterClauseNumberedItem(value string) (string, int, bool) {
	marker, ok := parseCharterNumberedMarker(value)
	if !ok {
		return "", 0, false
	}
	return marker.style, marker.ordinal, true
}

func sameCharterClauseContextSection(
	left CharterRuleReviewSourceUnit,
	right CharterRuleReviewSourceUnit,
) bool {
	return strings.TrimSpace(left.SourceSection) ==
		strings.TrimSpace(right.SourceSection)
}

func buildCharterClauseContext(
	revisionID string,
	fullRunes []rune,
	group charterClauseContextGroup,
) (CharterClauseContext, error) {
	if len(group.units) == 0 {
		return CharterClauseContext{}, fmt.Errorf(
			"charter clause context requires at least one source unit",
		)
	}
	start := group.units[0].Start
	end := group.units[0].End
	for _, unit := range group.units[1:] {
		if unit.Start < start {
			start = unit.Start
		}
		if unit.End > end {
			end = unit.End
		}
	}
	members := make([]CharterClauseContextMember, 0, len(group.units))
	for _, unit := range group.units {
		if unit.Start < 0 || unit.End < unit.Start || unit.End > len(fullRunes) {
			return CharterClauseContext{}, fmt.Errorf(
				"charter clause context source unit %s has invalid range %d:%d",
				unit.UnitID,
				unit.Start,
				unit.End,
			)
		}
		members = append(members, CharterClauseContextMember{
			UnitID:        unit.UnitID,
			Start:         unit.Start,
			End:           unit.End,
			RelativeStart: unit.Start - start,
			RelativeEnd:   unit.End - start,
			UnitType:      unit.UnitType,
			UnitRole:      unit.UnitRole,
			TextSHA256:    unit.TextSHA256,
		})
	}
	if start < 0 || end > len(fullRunes) || end < start {
		return CharterClauseContext{}, fmt.Errorf(
			"charter clause context has invalid range %d:%d",
			start,
			end,
		)
	}
	contextRunes := fullRunes[start:end]
	for index, unit := range group.units {
		member := members[index]
		if member.RelativeStart < 0 ||
			member.RelativeEnd > len(contextRunes) ||
			string(contextRunes[member.RelativeStart:member.RelativeEnd]) != unit.Text {
			return CharterClauseContext{}, fmt.Errorf(
				"charter clause context source unit %s does not match canonical text",
				unit.UnitID,
			)
		}
	}
	contextText := string(contextRunes)
	contextIdentityParts := make([]string, 0, len(group.units)*3)
	for _, unit := range group.units {
		contextIdentityParts = append(
			contextIdentityParts,
			unit.UnitID,
			fmt.Sprintf("%d", unit.Start),
			fmt.Sprintf("%d", unit.End),
		)
	}
	contextIDSeed := strings.Join(
		append(
			[]string{
				CharterClauseContextGroupingVersion,
				revisionID,
			},
			contextIdentityParts...,
		),
		"\x00",
	)
	return CharterClauseContext{
		ContextID:       "rcc_" + charterTextSHA256(contextIDSeed)[:24],
		GroupingVersion: CharterClauseContextGroupingVersion,
		GroupingBasis:   group.basis,
		DocID:           group.units[0].DocID,
		SourceSection:   group.units[0].SourceSection,
		Start:           start,
		End:             end,
		Text:            contextText,
		TextSHA256:      charterTextSHA256(contextText),
		LeadUnitID:      group.units[0].UnitID,
		Members:         members,
	}, nil
}
