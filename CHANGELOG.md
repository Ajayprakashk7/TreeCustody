# Changelog

## 0.3.0

- Package as an installable standard Python CLI with a wheel and source distribution, no runtime dependencies, and a version command.
- Add a fail-closed, explicit task-contract integration recipe for trusted no-commit work.
- Verify an installed wheel from outside the source checkout; exercise pre/post checks, comparison and receipt cleanup in synthetic worktrees.

## 0.2.1

- Reject nonexistent, malformed and non-commit HEAD objects, including damaged detached HEADs.
- Ignore Git replacement refs when resolving commit identity; reject null object IDs in receipts.
- Reject distinct index paths resolving to the same physical working file.
- Add six regression tests covering invalid objects and path aliasing.

## 0.2.0

- Bound Git stdout/stderr during subprocess execution; reject excess output before fully buffering.
- Walk directory entries incrementally and enforce count limits while iterating.
- Reject emitted receipts exceeding the comparison input limit.
- Support explicit detached worktree contracts with full expected commit required.
- Extend regression coverage for resource limits and worktree identity.
- Document real developer reports, related tools and honest differentiators.

## 0.1.0

Initial checkout identity, staged inventory and working-byte receipt prototype.
