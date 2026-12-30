#!/bin/sh
# Add Zenova's window buttons to the user's GTK CSS once, keeping what is already there.
for v in 3.0 4.0; do
  dir="${XDG_CONFIG_HOME:-$HOME/.config}/gtk-$v"; css="$dir/gtk.css"
  line="@import url(\"file:///usr/share/zenova/buttons/gtk-${v%.0}.css\");"
  mkdir -p "$dir"
  grep -qsF "$line" "$css" && continue
  # @import has to come before other rules
  tmp=$(mktemp) && { printf '%s\n' "$line"; [ ! -f "$css" ] || cat "$css"; } > "$tmp" && cat "$tmp" > "$css"
  rm -f "$tmp"
done
