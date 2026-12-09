#!/usr/bin/env bash
# The 102 generated B-RASP inputs of the route comparison (Fig. 2 of the 10-page paper).
# brasp/results/figure2_rerun_20261117/instances.tsv lists them; 100 of them are generated
# files under brasp/results/*/inputs/ (194 MB, not tracked by git), the other 2 are in
# brasp/examples/. They ship as artifact/route-inputs.tar.gz (19 MB) with sha256 sums in
# artifact/route-inputs.sha256.
#
#   bash artifact/route_inputs.sh unpack   # extract into brasp/ and check the sums
#   bash artifact/route_inputs.sh check    # check the sums only
#   bash artifact/route_inputs.sh pack     # (maintainers) rebuild the archive and the sums
#
# After unpacking, brasp/scripts/rerun_figure2.sh OUT reruns the comparison.
set -euo pipefail
cd "$(dirname "$0")/.."
ARCHIVE=artifact/route-inputs.tar.gz
SUMS=artifact/route-inputs.sha256
LIST=brasp/results/figure2_rerun_20261117/instances.tsv
if command -v sha256sum > /dev/null; then SHA=(sha256sum); else SHA=(shasum -a 256); fi
inputs() { cut -f3 "$LIST" | python3 -c 'import os, sys; [print(os.path.normpath("brasp/" + l.strip())) for l in sys.stdin if l.strip()]'; }
case "${1:-}" in
  pack)
    inputs | xargs "${SHA[@]}" > "$SUMS.tmp"
    # Untracked files only: the two in brasp/examples/ are part of the repository.
    inputs | grep '^brasp/results/' | LC_ALL=C sort | tar -czf "$ARCHIVE" -T -
    mv "$SUMS.tmp" "$SUMS"
    echo "wrote $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1)) and $SUMS ($(wc -l < "$SUMS") files)";;
  unpack)
    tar -xzf "$ARCHIVE"
    "${SHA[@]}" -c --quiet "$SUMS" && echo "all $(wc -l < "$SUMS") route inputs present and unchanged";;
  check)
    "${SHA[@]}" -c --quiet "$SUMS" && echo "all $(wc -l < "$SUMS") route inputs present and unchanged";;
  *) echo "usage: $0 pack|unpack|check" >&2; exit 2;;
esac
