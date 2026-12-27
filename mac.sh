#!/bin/bash
# התקנת עוזר הסריקה של סורקון ל-Mac.  הסרה: bash mac.sh --uninstall
set -u
SITE="${SORKON_SITE:-https://avieotok.github.io/sorkon}"
DIR="$HOME/Library/Application Support/Sorkon"
ID="il.sorkon.helper"
PLIST="$HOME/Library/LaunchAgents/$ID.plist"
main() {
  if [ "$(uname)" != "Darwin" ]; then echo "העוזר מיועד ל-Mac בלבד."; return 1; fi
  launchctl bootout "gui/$(id -u)/$ID" 2>/dev/null
  if [ "${1:-}" = "--uninstall" ]; then
    rm -f "$PLIST" "$DIR/sorkon-helper.py" "$DIR/printer.json"; rmdir "$DIR" 2>/dev/null
    echo "העוזר של סורקון הוסר."; return 0
  fi
  if ! xcode-select -p >/dev/null 2>&1; then
    echo "חסר רכיב של Apple. אשר את ההתקנה בחלון שנפתח, חכה שתסתיים, והדבק את השורה שוב."
    xcode-select --install 2>/dev/null; return 1
  fi
  mkdir -p "$DIR" "$HOME/Library/LaunchAgents"
  if ! curl -fsSL "$SITE/sorkon-helper.py" -o "$DIR/new.py" || ! /usr/bin/python3 -c 'import ast,sys;ast.parse(open(sys.argv[1],encoding="utf8").read())' "$DIR/new.py"; then
    rm -f "$DIR/new.py"; echo "ההורדה לא הצליחה. בדוק את האינטרנט והדבק שוב."; return 1
  fi
  mv "$DIR/new.py" "$DIR/sorkon-helper.py"
  cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$ID</string>
<key>ProgramArguments</key><array><string>/usr/bin/python3</string><string>$DIR/sorkon-helper.py</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ProcessType</key><string>Interactive</string>
</dict></plist>
P
  echo "מחפש את המדפסת..."
  if NAME=$(/usr/bin/python3 "$DIR/sorkon-helper.py" --find); then echo "נמצאה: $NAME"; else echo "המדפסת לא נמצאה עדיין ($NAME). ודא שהיא דולקת. אפשר להמשיך."; fi
  launchctl bootstrap "gui/$(id -u)" "$PLIST" || { echo "העוזר לא הופעל. שלח צילום מסך של החלון הזה."; return 1; }
  for i in 1 2 3 4 5 6 7 8; do
    if curl -s -o /dev/null -H "Origin: https://avieotok.github.io" "http://127.0.0.1:47170/ping"; then
      echo; echo "✅ מוכן! חזור לסורקון ולחץ: בדוק חיבור"; return 0; fi
    sleep 1
  done
  echo "העוזר לא עונה. שלח צילום מסך של החלון הזה."; return 1
}
main "$@"
