package main

import (
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/goldeneval"
)

const defaultDataset = "data/golden/history-probability-hunan-2025-v0.1.1-draft"

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}

func run(args []string, stdout, stderr io.Writer) int {
	flags := flag.NewFlagSet("history-probability-eval", flag.ContinueOnError)
	flags.SetOutput(stderr)
	dataset := flags.String("dataset", defaultDataset, "versioned golden dataset directory")
	output := flags.String("output", "", "immutable output JSON path")
	generatedAt := flags.String("generated-at", "", "fixed RFC3339 timestamp")
	gitSHA := flags.String("git-sha", "", "override git SHA identity")
	dirty := flags.Bool("worktree-dirty", false, "mark code identity as dirty")
	if err := flags.Parse(args); err != nil {
		return 2
	}
	if *output == "" {
		fmt.Fprintln(stderr, "error: --output is required")
		return 2
	}
	dirtySet := false
	flags.Visit(func(current *flag.Flag) {
		if current.Name == "worktree-dirty" {
			dirtySet = true
		}
	})
	worktreeDirty := *dirty
	if !dirtySet {
		worktreeDirty = detectWorktreeDirty()
	}
	report, err := goldeneval.EvaluateGoldenDataset(*dataset, goldeneval.Options{
		GeneratedAt:   *generatedAt,
		GitSHA:        *gitSHA,
		WorktreeDirty: worktreeDirty,
	})
	if err != nil {
		fmt.Fprintf(stderr, "error: %v\n", err)
		return 1
	}
	if err := writeImmutableReport(*output, report); err != nil {
		fmt.Fprintf(stderr, "error: %v\n", err)
		return 1
	}
	fmt.Fprintf(
		stdout,
		"dataset=%s hard_gate=%s release_gate=%s cases=%d/%d tier_changes=%d output=%s\n",
		report.DatasetVersion,
		report.HardGateStatus,
		report.ReleaseGateStatus,
		report.Metrics.PassedCaseCount,
		report.Metrics.CaseCount,
		report.Distribution.TierChangeCount,
		*output,
	)
	if report.HardGateStatus != goldeneval.HardGatePass {
		return 1
	}
	return 0
}

func writeImmutableReport(path string, report goldeneval.Report) error {
	rendered, err := renderJSON(report)
	if err != nil {
		return err
	}
	if existingBytes, err := os.ReadFile(path); err == nil {
		var existing any
		if json.Unmarshal(existingBytes, &existing) != nil {
			return fmt.Errorf("refusing to overwrite immutable evaluation artifact")
		}
		currentBytes, marshalErr := json.Marshal(report)
		if marshalErr != nil {
			return marshalErr
		}
		var current any
		if json.Unmarshal(currentBytes, &current) != nil {
			return fmt.Errorf("encode current evaluation artifact")
		}
		if existingObject, ok := existing.(map[string]any); ok {
			delete(existingObject, "generated_at")
		}
		if currentObject, ok := current.(map[string]any); ok {
			delete(currentObject, "generated_at")
		}
		if !reflect.DeepEqual(existing, current) {
			return fmt.Errorf("refusing to overwrite immutable evaluation artifact")
		}
		return nil
	} else if !os.IsNotExist(err) {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	handle, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o644)
	if err != nil {
		return err
	}
	defer handle.Close()
	if _, err := handle.Write(rendered); err != nil {
		return err
	}
	return nil
}

func renderJSON(report goldeneval.Report) ([]byte, error) {
	content, err := json.MarshalIndent(report, "", "  ")
	if err != nil {
		return nil, err
	}
	return append(content, '\n'), nil
}

func detectWorktreeDirty() bool {
	output, err := exec.Command(
		"git",
		"status",
		"--porcelain",
		"--untracked-files=no",
	).Output()
	if err != nil {
		return true
	}
	return strings.TrimSpace(string(output)) != ""
}
