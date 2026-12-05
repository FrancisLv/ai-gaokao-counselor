package gateway

import (
	"reflect"
	"testing"
)

func TestParseEnrollmentPlanMajorNamesSplitsDeduplicatesAndSorts(t *testing.T) {
	got := parseEnrollmentPlanMajorNames(" 园艺、农学、园艺 、计算机类 ")
	want := []string{"农学", "园艺", "计算机类"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("major names = %#v, want %#v", got, want)
	}
}
