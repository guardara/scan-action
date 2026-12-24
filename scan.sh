#!/usr/bin/env bash
# Scans SCAN_PATH and writes the findings to the log, the job summary and a SARIF file. The exit
# status is an output, so that a later step can fail the check after the findings are uploaded.
#
# Environment: SCAN_PATH, FAIL_ON, UPLOAD, and for the upload GUARDARA_CI_TOKEN and GUARDARA_URL.
set -uo pipefail

sarif="$RUNNER_TEMP/guardara.sarif"
report="$RUNNER_TEMP/guardara.txt"
rm -f "$sarif"

# In a directory that does not exist guardara-node finds nothing, and the check would pass.
if [ ! -d "$SCAN_PATH" ]; then
  echo "::error::There is no directory ${SCAN_PATH@Q} to scan. Check the path input." >&2
  exit 1
fi
# Nor does it follow a symbolic link to one, unless a slash comes after the name.
if [ -L "$SCAN_PATH" ]; then SCAN_PATH+=/; fi

arguments=(--sarif "$sarif" --fail-on "$FAIL_ON")
if [ "$UPLOAD" = true ]; then arguments+=(--upload); fi
guardara-node scan-repo "$SCAN_PATH" "${arguments[@]}" >"$report"
status=$?

# Code scanning reads paths from the root of the repository; guardara-node writes them from
# SCAN_PATH. The step that uploads them also logs the odd ones, so a line break in a name must not
# start a workflow command there.
if [ -s "$sarif" ]; then
  prefix=$(git -c safe.directory='*' -C "$SCAN_PATH" rev-parse --show-prefix 2>/dev/null |
    sed 's/ /%20/g; s/"/%22/g; s/&/%26/g; s/\\/%5C/g; s/|/%7C/g')
  sed -i -e '/^ *"uri": "/ { s/\\\\/%5C/g; s/\\n/%0A/g; s/\\r/%0D/g; }' \
    -e "s|^ *\"uri\": \"|&$prefix|" "$sarif"
fi

# A finding names files, and whoever opened the pull request chose those names: they must not run
# as workflow commands in the log, or end the code block in the summary.
stop="guardara-$RANDOM$RANDOM$RANDOM$RANDOM"
echo "::stop-commands::$stop"
cat "$report"
echo "::$stop::"
{
  echo "### Guardara scan"
  echo
  echo '```text'
  sed 's/```/"""/g' "$report"
  echo '```'
} >>"$GITHUB_STEP_SUMMARY"

echo "status=$status" >>"$GITHUB_OUTPUT"
if [ -s "$sarif" ]; then echo "sarif=$sarif" >>"$GITHUB_OUTPUT"; fi
