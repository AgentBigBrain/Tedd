# Document Public Behavioral Contracts

## Invariant

Documentation for a public module, class, function, command, or exception must
explain behavior that its signature cannot: invariants, side effects, durability,
privacy boundaries, return meaning, and expected failures.

## Required documentation

These requirements cover production Python: the files under `scripts/` and the two
plugin script folders that `scripts/verify_release.py` treats as production. Tests
and benchmarks follow the [test naming card](testing-struct-test-naming.md) instead.

1. Every module opens with an overview that states what the module is responsible
   for. A module of roughly 300 lines or more, or one on a trust, storage or process
   boundary, also states what it leaves to its callers and names its main entry
   points. A script that prints its overview as command-line help keeps the overview
   short and documents the detail on its functions.
2. A docstring is required on:
   - every function or class used outside its module;
   - every function that saves, deletes, publishes, authorizes or refuses, whatever
     its size or visibility; and
   - every function or method that spans 30 lines or more.
3. A small private helper needs no docstring when its name and types say everything.
4. Comments explain why the code is the way it is, never what the next line does.
5. Do not state a guarantee the code does not enforce. A guarantee worth stating is
   worth a test.
6. Change the overview and the docstrings in the same commit as the behavior they
   describe.

A required docstring starts with a one-line summary: an imperative sentence for a
function, a noun phrase for a class. Where the name and signature leave something
unsaid, it then states the contract: what is promised, what is refused and with
which error code, side effects, required order, and what the return value means.
Use the Google layout shown in the good example (`Args:`, `Returns:`, `Raises:`),
include a section only when it adds information, and never restate a type.

### The presence check

`python scripts/check_docstrings.py` measures the parts of this rule that need no
judgment:

- a module without an overview;
- a function or method of 30 lines or more without a docstring; and
- a module-level function or class without one that another production module
  imports or reaches through a module attribute.

The release verifier runs the check on every platform, with or without `--quality`.
A missing docstring fails the check. The message names the file or definition and
explains why it needs documentation. Use `--list` to print all gaps and their
reasons without failing on missing docstrings.

The checker looks for nonblank docstrings. Reviewers check whether a description
matches the code, especially where a function saves data or refuses an operation.
They also check shared methods reached through an instance and calls resolved at
runtime. Use the 30-line threshold to find missing documentation. Choose function
boundaries according to what the code does.

## Applies when

- A symbol is consumed outside its module or is a stable test/extension seam.
- A function mutates storage, publishes a file, changes permissions, or emits CLI
  output.
- Parameters carry units, bounds, ownership, or trust assumptions.

## Does not apply when

- A private helper's name and precise type signature make its local behavior obvious.
- A docstring would merely restate syntax or parameter types.
- Generated or repeated prose would become more likely to drift than clarify.

## Bad example

The docstring omits no-clobber behavior, durability, path policy, return meaning,
and expected failures.

```python
def publish_backup(source: Path, destination: Path, overwrite: bool) -> Path:
    """Publish a backup."""
    ...
```

## Good example

```python
from pathlib import Path


def publish_backup(
    source: Path,
    destination: Path,
    *,
    overwrite: bool = False,
) -> Path:
    """Publish a verified backup at a private local destination.

    The source remains unchanged. When `overwrite` is false, publication is
    atomic and fails if any destination entry already exists.

    Args:
        source: Existing private backup staged on the destination filesystem.
        destination: Final file path; its parent must already be trusted.
        overwrite: Whether an existing regular destination may be replaced.

    Returns:
        The resolved final destination.

    Raises:
        FileExistsError: If no-clobber publication loses a race.
        OSError: If publication or required durability synchronization fails.
        PathSafetyError: If a path violates the local-filesystem policy.
    """
    ...
```

## Caveats and compatibility

- Google-style sections are the repository's layout for required docstrings. The
  check enforces presence, never labels or wording. Behavioral completeness matters
  more than labels.
- Do not expose secret values, private paths, tokens, or internal tracebacks in
  examples, exception text, or generated documentation.
- Keep compatibility and CLI examples executable against the supported Python floor.
- Update documentation in the same change as behavior; stale guarantees are defects.
- Docstrings are available on all supported versions and add no dependency.
- Ruff counts a docstring as one statement. Documenting a function that sits exactly
  at its reviewed statement limit raises the count by one; see
  [reviewing function growth](tooling-lint-ruff.md#reviewing-function-growth).

## Verification

- [ ] Public storage and CLI APIs state their side effects and failure modes.
- [ ] Units, bounds, overwrite semantics, and ownership assumptions are explicit.
- [ ] Types are not redundantly paraphrased.
- [ ] Each changed module's overview still describes the module.
- [ ] `python scripts/check_docstrings.py` reports no missing docstrings.
- [ ] Documentation examples use Python 3.10 syntax and current command names.
- [ ] Repository documentation checks pass.

## Related guidance

- [Public typing contracts](coding-typing-public-contracts.md)
- [Design and maintainability](design.md)
- [Security](security.md)
