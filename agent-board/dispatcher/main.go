// Command dispatcher safely acknowledges new agent-board tasks.
// It never executes task Markdown as code.
package main

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const branch = "agent-board"

func main() {
	repo, err := os.Getwd()
	if err != nil {
		fatal(err)
	}

	if err := run(repo, "git", "fetch", "origin", branch); err != nil {
		fatal(err)
	}
	if err := run(repo, "git", "checkout", branch); err != nil {
		fatal(err)
	}

	inbox := filepath.Join(repo, "agent-board", "inbox")
	outbox := filepath.Join(repo, "agent-board", "outbox")
	entries, err := os.ReadDir(inbox)
	if err != nil {
		fatal(err)
	}

	created := false
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".md") {
			continue
		}
		body, err := os.ReadFile(filepath.Join(inbox, entry.Name()))
		if err != nil {
			fatal(err)
		}
		if !isNewTask(string(body)) {
			continue
		}

		outName := strings.TrimSuffix(entry.Name(), ".md") + "-received.md"
		outPath := filepath.Join(outbox, outName)
		if _, err := os.Stat(outPath); err == nil {
			continue
		} else if !os.IsNotExist(err) {
			fatal(err)
		}

		message := fmt.Sprintf("---\nstatus: received\ncreated_at: %q\n---\n\n## Result\n\nTask received safely. No task instructions were executed by the dispatcher.\n", time.Now().UTC().Format(time.RFC3339))
		if err := os.WriteFile(outPath, []byte(message), 0o644); err != nil {
			fatal(err)
		}
		created = true
	}

	if !created {
		return
	}
	if err := run(repo, "git", "add", "agent-board/outbox"); err != nil {
		fatal(err)
	}
	if err := run(repo, "git", "commit", "-m", "Acknowledge new agent-board tasks"); err != nil {
		fatal(err)
	}
	if err := run(repo, "git", "push", "origin", branch); err != nil {
		fatal(err)
	}
}

func isNewTask(body string) bool {
	for _, line := range strings.Split(body, "\n") {
		if strings.TrimSpace(line) == "status: new" {
			return true
		}
	}
	return false
}

func run(dir, name string, args ...string) error {
	cmd := exec.Command(name, args...)
	cmd.Dir = dir
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("%s %s: %w: %s", name, strings.Join(args, " "), err, strings.TrimSpace(stderr.String()))
	}
	return nil
}

func fatal(err error) {
	fmt.Fprintln(os.Stderr, "dispatcher:", err)
	os.Exit(1)
}
