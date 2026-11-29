# Technical verification evidence — 2026-11-29

This record describes owner-operated technical checks on `openpreprint-kit-paper`.
The GitHub accounts `Unjuno` and `TAKAYASHIKIJUNYA` are controlled by the same person;
these checks are not independent review, audit, observation, or custody.

## Windows regression

- Tested PR head: `56f25b14cb15d19e3e86a688c82690368edfb893` (base commit:
  `6ec47ec58e9dc733956615343aad16caca4bb8ee`).
- Environment: Windows 11 build 10.0.26300, CPython 3.12.10, pypdf 7.2.0,
  OpenSSL 3.5.6. OpenSSL was already installed with Git for Windows; its `usr/bin`
  directory was added to `PATH` for this command only.
- Command: `python -m unittest discover -s tests -v`.
- Result: **363 tests, 0 failures, 0 errors, 14 skips** (349 executed tests passed).
- The latest raw output is kept outside this repository at
  `../outputs/paper-pr9-current-windows-unittest-openssl-path.log`, 58,666 bytes,
  SHA-256 `24f87def6d117c15fe701d9830a9f80707d086ae542710094440f13354b2b4d7`.

The 14 Windows skips have two explicit, platform-specific reasons:

1. **Nine symlink security cases:** Windows returned `WinError 1314` because this account
   lacks symbolic-link creation privilege. The tests skip only on that exact error; they
   remain mandatory where link creation is available. Cases cover citation, custody,
   first-paper publication/export, release bundles, renewal, research packages, and
   research records.
2. **Five POSIX Bash launcher cases:** the approved-paper shell integration, Bash launcher
   plan/auth/argument checks, and shell syntax check run on Linux/macOS. Windows-native
   portable Python launcher and publication tests ran in this suite.

## Linux / WSL2 cross-platform regression

- Tested code commit: `56f25b14cb15d19e3e86a688c82690368edfb893`.
- Environment: Ubuntu 24.04.4 LTS under WSL2, Linux kernel
  `6.18.58.1-microsoft-standard-WSL2`, CPython 3.12.3, OpenSSL 3.0.13, pypdf 7.2.0.
  Python dependencies were installed from `requirements.lock` with hash checking.
- Checkout: clean Git clone at `/tmp/opk-pr9-src` on the WSL Linux filesystem (ext4),
  not the Windows-mounted `/mnt/c` path. `PATH` explicitly included the locked virtualenv
  so the external `cffconvert` validator was available.
- Command: `python -m unittest discover -s tests -v`.
- Result: **363 tests, 362 passed, 1 Windows-only DACL test skipped, 0 failures, 0 errors**.
  The skipped case is `test_broad_read_dacl_prevents_key_creation_and_receipt`; Windows DACL
  behavior is exercised by the Windows run above.
- Raw log: `../outputs/paper-pr9-wsl-ext4-unittest.log`, SHA-256
  `80466df6738ba1374ab6ac01d418d4e1f17996edcc194294a1d5d4ba84f2923c`.
- `scripts/validate.py --strict`: PASS, zero warnings. Log SHA-256
  `8a927fcb2e082eecb362f2417865ec19c97b73b4877cb9e1b40d351bc214cb7`.
- `scripts/research_package.py --check`: PASS, 11 assets. Log SHA-256
  `fe08e4fe883cc3e56ebaf97e722a8c3574bbe43247089c25709c8a36501993ac`.

An initial diagnostic run from the Windows checkout mounted at `/mnt/c` was not used as
the Linux result: checkout line endings caused two Bash tests to fail, and omitting the
virtualenv from `PATH` made `cffconvert` unavailable, causing downstream publication tests
to fail. That run recorded 5 failures, 6 errors, and 3 skips. The clean ext4 checkout with
the validator on `PATH` above is the canonical WSL result. WSL2 shares this same physical
PC and is not an independent physical environment, reviewer, auditor, or custodian.

The first Windows run exposed environment and portability defects: OpenSSL was installed
but absent from the process `PATH`; shell tests assumed `/bin/bash`; symlink tests did not
handle the exact missing privilege; UTF-8 files were read using the Japanese Windows ANSI
code page; and tests assumed POSIX file modes and LF checkout bytes. A later run also exposed
a removed pypdf JavaScript-fixture API. The final run above includes the corrections. The
private-key permission check now tests Windows DACLs directly instead of relying on
`st_mode`/`chmod` semantics.

## Windows private-key DACL regression

`scripts/private_seal.py` creates a Windows key with a protected DACL derived from the
current token's user SID. Before writing the public receipt, and before later key use, it
requires the current SID to own the file and the DACL to contain exactly one non-inherited
full-control ACE for that SID. Display names and localized group names are not used. Unknown,
unreadable, inherited, or broader DACLs fail closed.

On this Windows host, all six `test_private_seal.py` cases passed. The safe case generated a
key and receipt and read back the owner-only protected DACL. The negative case granted the
stable `BUILTIN\Users` SID read access, confirmed sealing was rejected, and confirmed neither
the key file nor a public receipt remained. The negative test does not treat a failed
Windows API call as a passing result.

## Static package checks

- `scripts/validate.py --strict`: PASS, zero warnings.
- `scripts/research_package.py --check`: PASS, 11 catalog assets.
- `git diff --check`: PASS.

## GitHub Actions at current PR head

PR #9 head is `4acf5f7763b29c62f5518d17eae68f28b02f5c74`; its second commit changes evidence documentation only. The tested code remains `56f25b14cb15d19e3e86a688c82690368edfb893`.

- Validate on push, run [46219979473](https://github.com/Unjuno/openpreprint-kit-paper/actions/runs/46219979473): **Success**.
- Quality on push, run [46219979520](https://github.com/Unjuno/openpreprint-kit-paper/actions/runs/46219979520): **Success**.
- Quality on pull request, run [46219982603](https://github.com/Unjuno/openpreprint-kit-paper/actions/runs/46219982603): **Success**; tested-source artifact digest `eb843efdd907eba14114c54be3e63ca66e7e7f1e8e6ad189251817175387486e`.
- First-paper self-application on pull request, run [46219982637](https://github.com/Unjuno/openpreprint-kit-paper/actions/runs/46219982637): **Success**.
- Validate on pull request, run [46219982787](https://github.com/Unjuno/openpreprint-kit-paper/actions/runs/46219982787): **Success**.
- CodeQL on pull request, run [46219983592](https://github.com/Unjuno/openpreprint-kit-paper/actions/runs/46219983592): **Startup failure before scan**. The repository's selected-action allowlist rejects pinned `github/codeql-action/init@8aad20d150bbac5944a9f9d289da16a4b0d87c1e` and `github/codeql-action/analyze@8aad20d150bbac5944a9f9d289da16a4b0d87c1e`. No scan result was produced.

The allowlist update has not been applied. The currently selected GitHub account `TAKAYASHIKIJUNYA` cannot open this repository's Actions settings (GitHub returns 404); the repository owner account would be needed to change this security setting. This same-owner account cannot satisfy any independence requirement.

The PR description was updated to match this evidence. PR #9 remains open and has no submitted review. G0 remains partial; G6 independence remains unproven; P4 stays NO-GO.

## Published robustness-paper v2.0.1 verification

The immutable Release `Unjuno/openpreprint-kit-robustness-eval` v2.0.1 (Release ID
`461370251`) was fetched through public GitHub API/asset URLs without an Authorization
header. GitHub reports 11 assets and immutable status; all 11 downloaded SHA-256 values
match the public API asset digests.

- `verify_release.py`: PASS for manifest, checksums, citation files, and research archive.
- `citation_validation.py`: PASS for CFF schema and BibTeX syntax.
- `timestamp.py verify`: **VERIFIED** for manifest SHA-256
  `ac38aa8d1fdf5171321fba9afe76d5ea8a634dab64bfb054d19ee8a16e223751`, policy OID
  `1.2.3.4.1`, FreeTSA CA pin
  `2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438`, and current
  full-chain CRLs. TSA time: `2026-11-28T07:03:54Z`.
- `preserve.py pack` and `preserve.py restore`, followed by release and timestamp
  verification on restored bytes: PASS. Preservation ZIP SHA-256:
  `ab99c9941c271b73b4981ef7912cc475872be90b865bf83f9879fab9c53ad64d`.
- Machine-readable reports are in the owner-managed workspace under
  `../outputs/robustness-v2.0.1-anonymous-2026-11-29/` and
  `../outputs/robustness-v2.0.1-verification-2026-11-29/`.

This verifies public bytes and cryptographic consistency under the stated project trust
policy. It does not establish independent custody, authorship, scholarly validity, or
independent human review. No PR was merged and no Release was created by this verification.
