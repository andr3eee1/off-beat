#!/usr/bin/env bash
# Make the sample brand ad for the SyncScout demo: a 30 s, 1920x1080 spot for an
# invented beer brand ("DEMO LAGER"), made only of colour and text, so we may show it.
#
#   deploy/demo-ad.sh [out.mp4]          default: demo-ad.mp4 in the current folder
#   FONT=/path/to/Bold.ttf deploy/demo-ad.sh
#
# Scene cuts at 6, 12 and 18 s. The one at 18 s (dark sea to the bright logo) is by far
# the biggest, so SyncScout puts the drop of the matched song on the logo reveal.
# The sound is silence: SyncScout replaces it with the matched track.
set -euo pipefail

out="${1:-demo-ad.mp4}"
command -v ffmpeg >/dev/null || { echo "ffmpeg is not installed" >&2; exit 1; }

font="${FONT:-}"
if [[ -z "$font" ]] && command -v fc-match >/dev/null; then
	font="$(fc-match -f '%{file}' 'DejaVu Sans:bold' 2>/dev/null || true)"
fi
[[ -n "$font" && -f "$font" ]] || {
	echo "no font found: install fonts-dejavu-core or pass FONT=/path/to/font.ttf" >&2
	exit 1
}

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
# text in files: no escaping of ':' and ',' inside the filter graph
printf '%s' 'FRIDAY. 19:42.' >"$tmp/t1"
printf '%s' 'the whole crew' >"$tmp/t2"
printf '%s' 'no plans' >"$tmp/t3"
printf '%s' 'DEMO LAGER' >"$tmp/t4"
printf '%s' 'golden hour, every hour' >"$tmp/t5"
printf '%s' '18+  ·  drink responsibly  ·  invented brand, made for a demo' >"$tmp/t6"

size=1920x1080
rate=30
# a slowly moving gradient where ffmpeg has one (4.4 and later), else a flat colour
if ffmpeg -hide_banner -filters 2>/dev/null | grep -q ' gradients '; then
	bg() { echo "gradients=s=$size:r=$rate:d=$1:c0=$2:c1=$3:speed=0.02:n=2"; }
else
	bg() { echo "color=c=$2:s=$size:r=$rate:d=$1"; }
fi
# text that fades in over 0.6 s from `start` (seconds into its scene)
text() { # file size y colour start
	echo "drawtext=fontfile='$font':textfile='$1':fontsize=$2:fontcolor=$4:x=(w-text_w)/2:y=$3:alpha='if(lt(t,$5),0,min(1,(t-$5)/0.6))'"
}

graph="
$(bg 6 0x0b1d3a 0xc8541e),$(text "$tmp/t1" 120 '(h-text_h)/2' white 0.4),format=yuv420p[s1];
$(bg 6 0xe0782a 0xd9467a),$(text "$tmp/t2" 120 '(h-text_h)/2' white 0.3),format=yuv420p[s2];
$(bg 6 0x06101f 0x0d2a45),$(text "$tmp/t3" 120 '(h-text_h)/2' 0xcfd8e3 0.3),format=yuv420p[s3];
color=c=0xffd23f:s=$size:r=$rate:d=12,$(text "$tmp/t4" 220 '(h-text_h)/2-60' 0x1a1206 0),$(text "$tmp/t5" 64 'h/2+110' 0x1a1206 1.2),$(text "$tmp/t6" 40 'h-110' 0x3a2a0a 7),format=yuv420p[s4];
[s1][s2][s3][s4]concat=n=4:v=1:a=0[v]"

ffmpeg -hide_banner -loglevel error -y \
	-filter_complex "$graph" \
	-f lavfi -t 30 -i anullsrc=r=48000:cl=stereo \
	-map '[v]' -map 0:a -c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p \
	-c:a aac -b:a 128k -shortest -movflags +faststart "$out"

echo "made $out (30 s, 1920x1080, biggest cut at 18 s)"
