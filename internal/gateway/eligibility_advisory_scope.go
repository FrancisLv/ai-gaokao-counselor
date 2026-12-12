package gateway

func eligibilityAdvisoryRequiresPlanBinding(scopeBasis string) bool {
	return scopeBasis != "ALL_MAJORS_EXPLICIT" &&
		scopeBasis != "POLICY_SCOPED"
}
