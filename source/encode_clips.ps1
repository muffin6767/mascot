# Turns renders/<state>/####.png into web clips in ../web/mascots/sprout/
# (-Name bloop: renders_bloop/ into ../web/mascots/bloop/)
#   <state>.webm  VP9 with alpha (Chrome, Edge, Firefox)
#   <state>.mp4   H.264 on the blush card colour (Safari)
#   <state>.webp  first frame, for posters
param([string]$Name = 'sprout')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$out = Join-Path $here "..\web\mascots\$Name"
$src = Join-Path $here $(if ($Name -eq 'sprout') { 'renders' } else { "renders_$Name" })
New-Item -ItemType Directory -Force $out | Out-Null
Get-ChildItem $out -File | Remove-Item
Copy-Item (Join-Path $src 'clips.json') $out
foreach ($dir in Get-ChildItem $src -Directory) {
    $st = $dir.Name
    $in = Join-Path $dir.FullName '%04d.png'
    ffmpeg -y -loglevel error -framerate 30 -i $in -c:v libvpx-vp9 -pix_fmt yuva420p -b:v 0 -crf 42 -row-mt 1 -deadline good -an (Join-Path $out "$st.webm")
    ffmpeg -y -loglevel error -framerate 30 -i $in -filter_complex "color=c=0xFBEFF3:s=560x560:r=30[bg];[bg][0:v]overlay=shortest=1,format=yuv420p" -c:v libx264 -crf 24 -preset slow -movflags +faststart -an (Join-Path $out "$st.mp4")
    Write-Output ("{0,-10} webm {1,6:N0} KB   mp4 {2,6:N0} KB" -f $st, ((Get-Item (Join-Path $out "$st.webm")).Length / 1KB), ((Get-Item (Join-Path $out "$st.mp4")).Length / 1KB))
}
