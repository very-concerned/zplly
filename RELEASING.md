# Releasing zplly

Releases are built and published only from GitHub Actions on version tags.
Local machines do not upload artifacts. The release workflow is
[`.github/workflows/release.yml`](./.github/workflows/release.yml).

## What a release publishes

For a tag `vX.Y.Z` whose version matches `pyproject.toml` and whose commit is
an ancestor of `main`:

1. **GitHub Release** — wheel, sdist, and `SHA256SUMS`, with generated release
   notes. Build provenance attestations are created for the wheel and sdist.
2. **PyPI** — the same wheel and sdist, published with Trusted Publishing
   (OIDC, no long-lived PyPI token) and PEP 740 attestations.
3. **GHCR container image** — `ghcr.io/very-concerned/zplly` for `linux/amd64` and
   `linux/arm64`, tagged with the version (`X.Y.Z`), `X.Y` (or `0.0` for `0.x`
   releases), and the commit SHA; `latest` is set for non-prerelease releases
   by `docker/metadata-action`. The image includes Buildx SBOM and provenance
   attestations.

The release workflow runs the same checks as CI before building, then publishes
the exact artifacts built in that workflow. This includes building the React
management UI (`npm ci --prefix web && npm --prefix web run check`, which also
runs `vite build`) before `uv build`; the built assets land in
`zplly/web_static/` and are included in the wheel and sdist. The workflow
verifies both distributions contain `web_static/index.html` and an asset bundle.
`SHA256SUMS` is attached to the GitHub Release only; the PyPI job removes it
before uploading because the PyPI publisher rejects non-distribution files in
`packages-dir`.

## One-time repository setup

These settings live in GitHub, not in the repository.

### 1. Protect `main` with a ruleset

Create a branch ruleset targeting `main`:

- Require a pull request before merging. Required approvals can be `0` while
  you are the only maintainer; add approvals if collaborators join.
- Require status checks to pass:
  - `Test (Python 3.12, x86_64)`
  - `Test (Python 3.13, x86_64)`
  - `Web checks`
  - `Build distributions`
  - `Test (Python 3.12, arm64 emulated)`
- Require branches to be up to date before merging.
- Block force pushes and deletions.
- Optionally require linear history and/or signed commits.
- Avoid adding yourself as a bypass actor if you want the rules enforced for
  direct pushes too.

### 2. Protect release tags

Create a tag ruleset targeting `v*`:

- Restrict tag creation, updates, and deletion to maintainers.
- Do not let workflows or random users move or delete an existing release tag.
- Tags are created manually by a maintainer after the version-bump PR is
  merged.

### 3. Create protected environments

Create two GitHub Environments under **Settings → Environments**:

- `release` — used by the GitHub Release and container jobs.
- `pypi` — used by the PyPI trusted publisher job.

For both, restrict deployment to tags matching `v*`. Required reviewers are
optional; if enabled, the publish jobs wait for approval. No environment
secrets are needed: PyPI uses OIDC and GHCR uses the workflow's
`GITHUB_TOKEN`.

### 4. Configure PyPI Trusted Publishing

On PyPI, add a trusted publisher (or pending publisher) for project `zplly`:

- Owner: `very-concerned`
- Repository: `zplly`
- Workflow: `release.yml`
- Environment: `pypi`

No `PYPI_TOKEN` or other secret is stored in GitHub.

### 5. GHCR and Actions settings

- Ensure **Settings → Actions → General → Workflow permissions** is set to
  read-only by default; the release workflow requests write permissions only
  in the specific publish jobs.
- Release jobs need `GITHUB_TOKEN` package write permission (configured in the
  workflow). After the first publish, set the GHCR package visibility to public
  if desired and link it to the repository.
- If available for the repository, enable immutable releases so published
  release assets cannot be replaced.
- Pinning third-party actions to full commit SHAs (with Dependabot/Renovate
  updating them) is recommended before opening the repository widely.

## Making a release

1. Bump the version from a clean branch using the version script (SemVer
   `major`, `minor`, `patch`, or an explicit `X.Y.Z`):

   ```bash
   uv run python scripts/bump_version.py patch
   # or: mise run bump-version -- patch
   # or: uv run python scripts/bump_version.py 0.3.0
   ```

   The script runs `uv version`, updates `web/package.json` and
   `web/package-lock.json` via `npm version --no-git-tag-version`, syncs the
   locked Python environment, and regenerates `web/openapi.json`.
   `zplly.__version__` is read from installed package metadata, so there is no
   hardcoded version copy in Python. Review the diff and merge the bump through
   a pull request after CI passes.
2. From the merged `main` commit, create and push an annotated tag:

   ```bash
   git checkout main
   git pull --ff-only
   git tag -s v0.2.0 -m "zplly v0.2.0"   # -a if you do not sign tags
   git push origin v0.2.0
   ```

3. Watch the **Release** workflow finish:
   - verify tag/version/ancestry, checks, build, attestation,
   - GitHub Release,
   - PyPI,
   - GHCR image.

If a publish job is retried, GitHub Release uploads use `--clobber`, PyPI uses
`skip-existing`, and container tags are pushed again from the same commit.

## Verifying a release

```bash
# GitHub artifact provenance
gh attestation verify dist/zplly-0.2.0-py3-none-any.whl --repo very-concerned/zplly

# Checksums from the release assets
sha256sum -c SHA256SUMS

# Python package
python3 -m venv /tmp/zplly-check
/tmp/zplly-check/bin/pip install 'zplly[server]==0.2.0'
/tmp/zplly-check/bin/zplly version

# Container image (multi-arch)
docker buildx imagetools inspect ghcr.io/very-concerned/zplly:0.2.0
```

## Container usage

The image runs `zplly serve` as an unprivileged user and expects config at
`/etc/zplly/zplly.toml`. Build the frontend first (`mise run web-build`), then
build the wheel (`uv build`), then the image locally with
`docker build -t zplly .`; release images are built in CI and include the UI
assets through the wheel.

For the container, set `[server] host = "0.0.0.0"` in the config so Uvicorn
listens inside the container network namespace; publish the port only on host
loopback (`-p 127.0.0.1:8000:8000`) unless a reverse proxy/firewall fronts it.
The same config file should use `[auth] keys_file =
"/var/lib/zplly/api_keys.toml"`.

The server still needs the host's USB printer. Example with config/templates
read-only and the key file in the standard deployment state directory
(`/var/lib/zplly`):

```bash
# Create the first key (writes to the mounted state directory).
docker run --rm \
  --user "$(id -u zplly):$(id -g zplly)" \
  -v /etc/zplly:/etc/zplly:ro \
  -v /var/lib/zplly:/var/lib/zplly \
  --entrypoint zplly \
  ghcr.io/very-concerned/zplly:0.2.0 \
  apikey create --config /etc/zplly/zplly.toml --name admin --scope admin

# Run the server.
docker run -d --name zplly --restart unless-stopped \
  --user "$(id -u zplly):$(id -g zplly)" \
  --group-add "$(stat -c %g /dev/usb/lp0)" \
  --device /dev/usb/lp0 \
  -v /etc/zplly:/etc/zplly:ro \
  -v /var/lib/zplly:/var/lib/zplly:ro \
  -p 127.0.0.1:8000:8000 \
  ghcr.io/very-concerned/zplly:0.2.0
```

The container needs the host `usblp` driver and access to the character device
group. With rootless Podman, add `--userns=keep-id` to the `--user` examples so
bind-mounted host files stay accessible. Passing `--device /dev/usb/lp0` may
not track unplug/replug events in every container runtime; for the most
reliable hot-plug/power-cycle recovery, prefer a host systemd install as
described in the README, or test passing the whole `/dev/usb` directory with
your runtime.

## Rollback

PyPI versions are immutable and release tags should not be moved. If a release
is broken, publish a new patch version. If necessary, yank the bad PyPI release
and mark the GitHub release as a pre-release or remove it only through the
protected maintainer path.
