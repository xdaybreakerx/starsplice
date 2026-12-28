# Independent review and handoff

Give the reviewer the acceptance criteria, base, proposed commit and a clean checkout or complete diff. Exclude the author's verdict. Use a separate reviewer when permitted, otherwise request human review. Keep review read-only on the author's branch.

- Check the actual diff including deleted assertions, skipped tests, widened exceptions and changes to what CI executes. Identify anything the author could have made green without fixing the behaviour.
- Reproduce the critical path independently on base and candidate. Include one failure or boundary case. Record the observed output or artifact for each criterion. Distinguish pre-existing failures.
- Return PASS only for demonstrated behaviour, FAIL for a reproducible defect, or INCONCLUSIVE for missing access, uncertain scope or incomplete evidence. Include the exact commit and what would change the verdict. A review verdict never replaces a required GitHub approval.

For a recurring mistake, look for a design that makes it impossible, then a type, lint rule or test. Prove the prevention catches the old mistake. Use prose for remaining judgement calls. Propose follow-ups outside the current scope.

## Resume without the original chat

Leave one concise record on the existing authorised work surface or in the handoff. Link evidence without secrets. For long runs record material decisions and why they changed.

    Issue and mode | branch and worktree | base and head
    Criterion → command or user action → observed result → evidence
    Independent verdict and commit | CI and policy | what was skipped
    Decision needed or next action | rollback | preserved local work

Resume by checking the current branch, diff, head and open feedback. If any decision was tied to an old revision, refresh it. After a merge, sample the landed behaviour and flag regressions. Never deploy or revert without authority.
