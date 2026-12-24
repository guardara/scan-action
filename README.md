# Guardara scan

Scans your repository with Guardara Sensor on every pull request, shows what to fix there, and fails
the check when something serious turns up.

| It reads | It looks for |
| --- | --- |
| Dockerfiles | Images that run as root, secrets in `ENV`, unpinned base images, `curl` piped to a shell |
| Kubernetes manifests (YAML or JSON) | Privileged containers, host access, dangerous capabilities, missing limits |
| CloudFormation templates (YAML or JSON), Terraform plans (JSON) | Security groups open to the world, public S3 buckets, unencrypted disks; in Terraform, instances that allow IMDSv1 |
| Text files | Keys and tokens with a known format, such as AWS access key IDs, GitHub tokens and Stripe live keys, and private keys. Needs a plan with secret scanning |

## Set it up

You need a [Guardara AI](https://www.guardara.ai) account. The quickest way is
**Integrations → GitHub** there: it stores the token and opens a pull request with a workflow for
each repository you choose. To do it yourself:

1. In Guardara AI, go to **Integrations → API keys → CI tokens** and create a token (owners and
   admins).
2. In your repository, add it as an Actions secret called `GUARDARA_CI_TOKEN`.
3. Save this as `.github/workflows/guardara-scan.yml`:

```yaml
name: Guardara scan

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read
  security-events: write # to show findings on the pull request
  actions: read # the same, in a private repository

jobs:
  scan:
    runs-on: ubuntu-latest
    # A pull request from a fork gets no secrets, so there is no token to scan it with.
    if: github.event_name != 'pull_request' || github.event.pull_request.head.repo.full_name == github.repository
    steps:
      - uses: actions/checkout@v7
      - uses: guardara/scan-action@v1
        with:
          token: ${{ secrets.GUARDARA_CI_TOKEN }}
```

Scanning `main` as well lets Guardara AI tell which findings a pull request adds.

## Inputs

| Input | Default | |
| --- | --- | --- |
| `token` | | The CI token. Required |
| `path` | `.` | The directory to scan. **Code scans** shows file names from there |
| `fail-on` | `high` | Fail on a finding this severe or worse: `critical`, `high`, `medium`, `low` or `none` |
| `upload-sarif` | `true` | Show the findings on the pull request through GitHub code scanning |
| `upload` | `true` | Send the results to **Code scans** in Guardara AI |
| `version` | `latest` | The Guardara Sensor release to use |
| `guardara-url` | `https://www.guardara.ai` | Guardara AI's address |

The output `sarif` is the path of the results file. After the action, `guardara-node` is on `PATH`
for your later steps.

## Good to know

- **On the pull request**, GitHub shows a finding only when its line changed. Secrets are on their own
  line, and findings about Dockerfiles usually are too, but one whose instruction contains
  parentheses, such as `$(uname -m)`, can be on the first line of the file. Those about YAML and JSON
  files are on the first line of the document. The job summary lists every finding.
- **Private repositories** need GitHub Code Security, a part of GitHub Advanced Security, to show
  findings on the pull request. Without it, set `upload-sarif: false`.
- **Dependabot** pull requests read a separate set of secrets. Add `GUARDARA_CI_TOKEN` there too,
  under **Settings → Secrets and variables → Dependabot**.
- **Terraform** source files are not read, only plans. Make one before the scan. `jq` keeps the part
  that is read, because a whole plan can be too large:

  ```sh
  terraform plan -out tf.plan
  terraform show -json tf.plan > "$RUNNER_TEMP/plan.json"
  jq '{format_version, planned_values}' "$RUNNER_TEMP/plan.json" > tf.plan.json
  ```

- **Skipped without a message:** files over 2 MiB, templates whose names don't end in `.yaml`,
  `.yml` or `.json`, and directories called `node_modules`, `vendor`, `dist`, `venv`, `.venv`,
  `.next`, `.terraform` and `__pycache__`.
- **Runners** must be Linux, on x64 or arm64.
- **What leaves the runner:** with `upload`, the findings and the commit they came from go to
  Guardara AI, not your files. A finding on a Dockerfile quotes the line it is about, so a secret in
  that line goes with it: an `ENV` or `ARG` value, a password in an `ADD` address, or a token in a
  `curl` command that is piped to a shell. The job's log and summary show the same.
- The action downloads Guardara Sensor from Guardara AI and stops if the package does not match its
  checksum.

For another CI system, follow [Scanning in CI](https://developer.guardara.ai/ci/#other-ci-systems).

## Work on it

```sh
shellcheck install.sh scan.sh
python3 -m unittest discover test
```

## License

This action is under the [MIT license](LICENSE). Guardara Sensor, the scanner it downloads, is not open
source and comes with a license of its own.
