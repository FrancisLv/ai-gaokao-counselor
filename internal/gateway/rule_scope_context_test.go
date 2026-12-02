package gateway

import "testing"

func TestDeduplicateRuleScopeMajorsKeepsOneEntryPerProfessionalIdentity(t *testing.T) {
	majors := []AdminRuleScopeMajor{
		{MajorCode: "16", MajorName: "农学"},
		{MajorCode: "16", MajorName: "农学"},
		{MajorCode: "18", MajorName: "园艺"},
	}

	got := deduplicateRuleScopeMajors(majors)
	if len(got) != 2 {
		t.Fatalf("majors = %#v", got)
	}
	if got[0].MajorCode != "16" || got[1].MajorCode != "18" {
		t.Fatalf("majors order = %#v", got)
	}
}
