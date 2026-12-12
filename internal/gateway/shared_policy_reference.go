package gateway

import (
	"context"
	"fmt"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

const (
	sharedPolicyReferenceRequiredCode  = "POLICY_REFERENCE_REQUIRED"
	sharedPolicyClauseMissingCode      = "POLICY_CLAUSE_MISSING"
	sharedPolicyReferenceAmbiguousCode = "POLICY_REFERENCE_AMBIGUOUS"
	sharedPolicyRevisionStaleCode      = "POLICY_REVISION_STALE"
)

type sharedPolicyClauseCatalogItem struct {
	PolicyIdentityID string
	PolicyTitle      string
	DocumentNumber   string
	Issuers          []string
	Aliases          []string
	RevisionID       string
	RevisionLabel    string
	OfficialURL      string
	UserFacingURL    string
	BackupURL        string
	RevisionSHA256   string
	ClauseID         string
	ClausePath       string
	ClauseHeading    string
	ClauseText       string
	ClauseSHA256     string
}

type sharedPolicyMatch struct {
	Reference  *CharterEligibilityPolicyReference
	References []CharterEligibilityPolicyReference
	ErrorCode  string
	ErrorText  string
}

var (
	sharedPolicyMentionPattern = regexp.MustCompile(
		`《[^》]{0,80}(?:指导意见|通知|规定|办法)[^》]{0,80}》` +
			`|[^，。；\s]{0,20}〔\d{4}〕\d+号`,
	)
	sharedPolicyArticlePattern = regexp.MustCompile(
		`第\s*([零〇一二三四五六七八九十百千两0-9]+)\s*条`,
	)
	sharedPolicyItemListPattern = regexp.MustCompile(
		`^第\s*([零〇一二三四五六七八九十百千两0-9]+` +
			`(?:[、,，]\s*[零〇一二三四五六七八九十百千两0-9]+)*)` +
			`\s*项?`,
	)
)

func loadActiveSharedPolicyCatalog(
	ctx context.Context,
	querier charterReadinessQuerier,
) ([]sharedPolicyClauseCatalogItem, error) {
	rows, err := querier.Query(ctx, `
		SELECT document.policy_identity_id,
		       document.canonical_title,
		       document.document_number,
		       document.issuers,
		       document.aliases,
		       revision.id,
		       COALESCE(revision.revision_label, ''),
		       COALESCE(revision.official_url, ''),
		       COALESCE(revision.user_facing_url, ''),
		       COALESCE(revision.backup_url, ''),
		       revision.content_sha256::text,
		       clause.policy_clause_id,
		       clause.clause_path,
		       clause.heading,
		       clause.text,
		       clause.content_sha256::text
		FROM policy_doc revision
		JOIN shared_policy_document document
		  ON document.policy_identity_id = revision.policy_identity_id
		JOIN shared_policy_clause clause
		  ON clause.policy_revision_id = revision.id
		WHERE revision.review_status = 'ACTIVE'
		ORDER BY document.policy_identity_id, clause.ordinal
	`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	items := []sharedPolicyClauseCatalogItem{}
	for rows.Next() {
		var item sharedPolicyClauseCatalogItem
		if err := rows.Scan(
			&item.PolicyIdentityID,
			&item.PolicyTitle,
			&item.DocumentNumber,
			&item.Issuers,
			&item.Aliases,
			&item.RevisionID,
			&item.RevisionLabel,
			&item.OfficialURL,
			&item.UserFacingURL,
			&item.BackupURL,
			&item.RevisionSHA256,
			&item.ClauseID,
			&item.ClausePath,
			&item.ClauseHeading,
			&item.ClauseText,
			&item.ClauseSHA256,
		); err != nil {
			return nil, err
		}
		items = append(items, item)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	return items, nil
}

func matchSharedPolicyReference(
	text string,
	catalog []sharedPolicyClauseCatalogItem,
) sharedPolicyMatch {
	compact := compactPolicyText(text)
	hasPotentialMention := sharedPolicyMentionPattern.MatchString(compact)

	identityIDs := []string{}
	aliasOwners := map[string][]string{}
	for _, item := range catalog {
		aliases := append([]string{item.PolicyTitle}, item.Aliases...)
		for _, alias := range aliases {
			compactAlias := compactPolicyText(alias)
			if compactAlias != "" && strings.Contains(
				compact,
				compactAlias,
			) {
				aliasOwners[compactAlias] = append(
					aliasOwners[compactAlias],
					item.PolicyIdentityID,
				)
				identityIDs = append(identityIDs, item.PolicyIdentityID)
				break
			}
		}
	}
	for _, owners := range aliasOwners {
		if len(uniqueSortedStrings(owners)) > 1 {
			return sharedPolicyMatch{
				ErrorCode: sharedPolicyReferenceAmbiguousCode,
				ErrorText: "该提醒匹配到多份共享政策文件，无法唯一确定政策依据。",
			}
		}
	}
	identityIDs = uniqueSortedStrings(identityIDs)
	if len(identityIDs) == 0 {
		if !hasPotentialMention {
			return sharedPolicyMatch{}
		}
		return sharedPolicyMatch{
			ErrorCode: sharedPolicyReferenceRequiredCode,
			ErrorText: "该提醒引用了外部政策，但系统尚未收录对应共享政策文件。",
		}
	}
	matches := []sharedPolicyClauseCatalogItem{}
	for _, identityID := range identityIDs {
		identityAliases := []string{}
		for _, item := range catalog {
			if item.PolicyIdentityID == identityID {
				identityAliases = append(
					identityAliases,
					item.PolicyTitle,
				)
				identityAliases = append(identityAliases, item.Aliases...)
			}
		}
		identityAliases = uniqueSortedStrings(identityAliases)
		clausePaths := policyAdjacentClausePaths(
			compact,
			identityAliases,
		)
		if len(clausePaths) == 0 {
			for _, item := range catalog {
				if item.PolicyIdentityID == identityID &&
					!strings.Contains(item.ClausePath, "/") {
					clausePaths = append(clausePaths, item.ClausePath)
				}
			}
			clausePaths = uniqueSortedStrings(clausePaths)
		}
		if len(clausePaths) == 0 {
			return sharedPolicyMatch{
				ErrorCode: sharedPolicyClauseMissingCode,
				ErrorText: "该提醒引用了共享政策文件，但没有明确可识别的政策条款。",
			}
		}
		for _, clausePath := range clausePaths {
			pathMatches := []sharedPolicyClauseCatalogItem{}
			for _, item := range catalog {
				if item.PolicyIdentityID == identityID &&
					item.ClausePath == clausePath {
					pathMatches = append(pathMatches, item)
				}
			}
			if len(pathMatches) != 1 {
				return sharedPolicyMatch{
					ErrorCode: sharedPolicyClauseMissingCode,
					ErrorText: "该提醒引用的政策条款尚未收录或不唯一，需补充政策资料。",
				}
			}
			matches = append(matches, pathMatches[0])
		}
	}
	sort.Slice(matches, func(i, j int) bool {
		if matches[i].PolicyIdentityID != matches[j].PolicyIdentityID {
			return matches[i].PolicyIdentityID < matches[j].PolicyIdentityID
		}
		return matches[i].ClausePath < matches[j].ClausePath
	})
	references := make(
		[]CharterEligibilityPolicyReference,
		0,
		len(matches),
	)
	for _, item := range matches {
		references = append(
			references,
			CharterEligibilityPolicyReference{
				PolicyIdentityID: item.PolicyIdentityID,
				PolicyTitle:      item.PolicyTitle,
				DocumentNumber:   item.DocumentNumber,
				Issuers:          append([]string(nil), item.Issuers...),
				RevisionID:       item.RevisionID,
				RevisionLabel:    item.RevisionLabel,
				RevisionStatus:   "ACTIVE",
				ClauseID:         item.ClauseID,
				ClausePath:       item.ClausePath,
				ClauseHeading:    item.ClauseHeading,
				ClauseText:       item.ClauseText,
				OfficialURL:      item.OfficialURL,
				UserFacingURL:    item.UserFacingURL,
				BackupURL:        item.BackupURL,
				MatchMethod:      "DETERMINISTIC_ALIAS",
				ReviewStatus:     "PENDING",
				RevisionSHA256:   item.RevisionSHA256,
				ClauseSHA256:     item.ClauseSHA256,
			},
		)
	}
	if len(references) == 0 {
		return sharedPolicyMatch{
			ErrorCode: sharedPolicyClauseMissingCode,
			ErrorText: "该提醒引用的政策条款尚未收录或不唯一，需补充政策资料。",
		}
	}
	return sharedPolicyMatch{
		Reference:  &references[0],
		References: references,
	}
}

func policyAdjacentClausePaths(
	text string,
	aliases []string,
) []string {
	paths := []string{}
	mentionEnds := map[int]bool{}
	for _, alias := range aliases {
		compactAlias := compactPolicyText(alias)
		if compactAlias == "" {
			continue
		}
		for offset := 0; offset < len(text); {
			index := strings.Index(text[offset:], compactAlias)
			if index < 0 {
				break
			}
			start := offset + index
			mentionEnds[start+len(compactAlias)] = true
			offset = start + len(compactAlias)
		}
	}
	ends := make([]int, 0, len(mentionEnds))
	for end := range mentionEnds {
		ends = append(ends, end)
	}
	sort.Ints(ends)
	for _, mentionEnd := range ends {
		window := text[mentionEnd:]
		if end := strings.IndexAny(window, "。；"); end >= 0 {
			window = window[:end]
		}
		articles := sharedPolicyArticlePattern.FindAllStringSubmatchIndex(
			window,
			-1,
		)
		for index, article := range articles {
			articleNumber, ok := parsePolicyClauseNumber(
				window[article[2]:article[3]],
			)
			if !ok {
				continue
			}
			segmentEnd := len(window)
			if index+1 < len(articles) {
				segmentEnd = articles[index+1][0]
			}
			itemWindow := window[article[1]:segmentEnd]
			itemList := sharedPolicyItemListPattern.FindStringSubmatch(
				itemWindow,
			)
			if len(itemList) == 0 {
				paths = append(
					paths,
					fmt.Sprintf("article-%d", articleNumber),
				)
				continue
			}
			for _, value := range strings.FieldsFunc(
				itemList[1],
				func(r rune) bool {
					return r == '、' || r == ',' || r == '，'
				},
			) {
				itemNumber, ok := parsePolicyClauseNumber(value)
				if !ok {
					continue
				}
				paths = append(
					paths,
					fmt.Sprintf(
						"article-%d/item-%d",
						articleNumber,
						itemNumber,
					),
				)
			}
		}
	}
	return uniqueSortedStrings(paths)
}

func compactPolicyText(value string) string {
	return strings.Map(
		func(r rune) rune {
			switch r {
			case ' ', '\t', '\n', '\r':
				return -1
			}
			return r
		},
		value,
	)
}

func uniqueSortedStrings(values []string) []string {
	result := []string{}
	seen := map[string]bool{}
	for _, value := range values {
		if value == "" || seen[value] {
			continue
		}
		seen[value] = true
		result = append(result, value)
	}
	sort.Strings(result)
	return result
}

func uniqueSortedInts(values []int) []int {
	result := []int{}
	seen := map[int]bool{}
	for _, value := range values {
		if seen[value] {
			continue
		}
		seen[value] = true
		result = append(result, value)
	}
	sort.Ints(result)
	return result
}

func parsePolicyClauseNumber(value string) (int, bool) {
	if number, err := strconv.Atoi(value); err == nil {
		return number, number > 0
	}
	digits := map[rune]int{
		'零': 0, '〇': 0, '一': 1, '二': 2, '两': 2, '三': 3,
		'四': 4, '五': 5, '六': 6, '七': 7, '八': 8, '九': 9,
	}
	units := map[rune]int{'十': 10, '百': 100, '千': 1000}
	total := 0
	current := 0
	sawNumber := false
	for _, char := range value {
		if digit, ok := digits[char]; ok {
			current = digit
			sawNumber = true
			continue
		}
		unit, ok := units[char]
		if !ok {
			return 0, false
		}
		if current == 0 {
			current = 1
		}
		total += current * unit
		current = 0
		sawNumber = true
	}
	total += current
	return total, sawNumber && total > 0
}
