# Independent review and handoff

Give the reviewer the acceptance criteria, base, proposed commit and a clean checkout or complete diff. Exclude the author's verdict. Use a separate reviewer when permitted, otherwise request human review. Keep review read-only on the author's branch.

- Check the actual diff including deleted assertions, skipped tests, widened exceptions and changes to what CI executes. Identify anything the author could have made green without fixing the behaviour.
- Reproduce the critical path independently on base and candidate. Include one failure or boundary case. Record the observed output or artifact for each criterion. Distinguish pre-existing failures.
- Return PASS only for demonstrated behaviour, FAIL for a reproducible defect, or INCONCLUSIVE for missing access, uncertain scope or incomplete evidence. Block only on reproducible defects or missing proof, not style preferences or speculative edge cases. Cap review loops at 1–2 rounds before escalating to the owner. Include the exact commit and what would change the verdict. A review verdict never replaces a required GitHub approval.

For a recurring mistake, look for a design that makes it impossible, then a type, lint rule or test. Prove the prevention catches the old mistake. Use prose for remaining judgement calls. Propose follow-ups outside the current scope.

## Resume without the original chat

Use the owning repository's issue as the durable work record instead of keeping a separate local queue or project board. Leave one concise, sanitized handoff comment on the issue so a second agent with only the repository and issue can resume without the original chat. Keep raw transcripts, source data, secrets and sensitive local context out of issues and PRs.

    Issue and mode | branch and worktree | base and head | linked PRs
    Accepted decisions and dependencies | owner holds
    Criterion → command or user action → observed result → evidence
    Independent verdict and commit | CI and policy | remaining checks or skipped
    Decision needed or next step | rollback | preserved local work

Manage issue metadata directly on GitHub and verify the Type and labels after filing:

```sh
# File a task with a native Type, category/area label and one priority label
gh issue create --title "Short title" --type Task \
  --label "enhancement" --label "priority: normal" --body-file task.md

# Verify Type and labels after filing (exactly one priority label)
gh issue view 42 --json number,issueType,labels

# Switch priority without leaving duplicates, or adjust native Type
gh issue edit 42 --remove-label "priority: normal" --add-label "priority: high"
gh issue edit 42 --type Feature

# Link a PR to the issue (Refs #42 in progress; Closes #42 when complete)
gh pr create --title "feat: ..." --body "Closes #42"

# Update the issue with a sanitized handoff instead of a local queue
gh issue comment 42 --body-file handoff.md
```

Preserve existing owner holds (`needs-human`) and repository gates when updating an issue. Resume by checking the current branch, diff, head, issue comments and open feedback. If any decision was tied to an old revision, refresh it. After a merge, sample the landed behaviour and flag regressions. Never deploy or revert without authority.
