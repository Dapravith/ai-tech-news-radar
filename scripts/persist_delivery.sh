#!/usr/bin/env bash
# Save acknowledgements on top of current main without resetting the runner checkout.
set -euo pipefail
[[ "$GITHUB_ACTIONS" == true ]] || exit 1
state="state/$1"
module="$2"
snapshot="$PWD/$state"
export GIT_AUTHOR_NAME='ai-tech-radar[bot]' GIT_COMMITTER_NAME='ai-tech-radar[bot]'
export GIT_AUTHOR_EMAIL='ai-tech-radar[bot]@users.noreply.github.com'
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

for attempt in 1 2 3; do
    git fetch --no-tags origin main
    workdir=$(mktemp -d "$RUNNER_TEMP/delivery.XXXXXXXX")
    git worktree add --detach "$workdir" FETCH_HEAD
    cd "$workdir"
    python -m "src.agent.$module" --merge-state "$snapshot"
    git add "$state"
    if git diff --cached --quiet; then exit 0; fi
    git commit -m "chore: remember $module deliveries [skip ci]"
    if git push origin HEAD:main; then exit 0; fi
    cd - >/dev/null
    sleep "$attempt"
done
echo "::error::Delivery history could not be saved. Check Telegram before retrying."
exit 1
