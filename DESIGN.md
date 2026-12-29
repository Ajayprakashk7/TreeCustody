# Problem and positioning

TreeCustody aims to provide a portable local receipt for an explicit Git checkout contract before and after development. It is not trying to replace Git, manage branches, enforce write allowlists, or monitor agents.

Real developer reports:
- [Codex #52885](https://github.com/openai/codex/issues/52885): a reported wrong-worktree patch operation.
- [Codex #25958](https://github.com/openai/codex/issues/25958): a reported mismatch in patch workspace routing (closed as duplicate).
- [Codex #31572](https://github.com/openai/codex/issues/31572): reported branch drift in parallel subagent activity.

These are user reports of failure modes, not proof of current unfixed defects, broad market demand or endorsement. Git already provides excellent building blocks: [git-worktree](https://git-scm.com/docs/git-worktree), [git-status](https://git-scm.com/docs/git-status), [git-ls-files](https://git-scm.com/docs/git-ls-files). TreeCustody intentionally adds a single snapshot/compare interface with explicit expected root, branch and optional HEAD plus full staged and nonignored working-file inventory.

## Related projects (not an exhaustive survey)

- [agent-worktree-guard](https://github.com/manuelsampedro1/agent-worktree-guard): snapshots dirty paths, protects preexisting user changes and checks allowlisted edits. A close alternative; use it when the authority to change paths is the main question.
- [codex-multi-agent-worktree-guard](https://github.com/luobosibing2/codex-multi-agent-worktree-guard): deterministic Codex-specific assignments, worktree identity and handoff guards.
- [agentic-git](https://github.com/suzuke/agentic-git): guarded Git routing and command policies.
- [git-wt](https://github.com/noamsiegel/git-wt): worktree lifecycle and backup automation.

Unlike these workflow guards, TreeCustody's narrow focus is a no-write receipt where all supported tracked/nonignored untracked bytes can be compared even when status and HEAD match. It does not enforce policy. This is positioning, not a claim that nobody has implemented equivalent features.

## Known limitations and feedback sought

The two-pass scan is not an atomic snapshot. Large repositories, symlinks, unusual index flags and ignored unsafe metadata are not supported. A trusted repository and local environment are required. Receipts are sensitive and unauthenticated. A meaningful first contribution is testing against a synthetic checkout exhibiting a real failure, or independently verifying the tool on additional Git/Python/platform combinations; no fake engagement.
