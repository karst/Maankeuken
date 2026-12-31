#!/usr/bin/env bash
# Uses the app on an emulator, with a real server on this machine.
set -euo pipefail
app=io.github.karst.maankeuken
mkdir -p screens

screen() { adb exec-out screencap -p > "screens/$1.png"; }
dump() { adb shell uiautomator dump /sdcard/ui.xml > /dev/null 2>&1 && adb shell cat /sdcard/ui.xml; }
see() { # wait until a text is on the screen
    for _ in $(seq 1 25); do
        if dump | grep -qF "$1"; then echo "seen: $1"; return; fi
        sleep 2
    done
    echo "NOT seen: $1"; dump | grep -oE '(text|content-desc)="[^"]+"' | head -40
    adb logcat -d | grep -E 'E AndroidRuntime|chromium|Maankeuken' | tail -30
    screen failed; exit 1
}
tap() { # the middle of the first element with this text or class
    local box
    box=$(dump | grep -oE "<node [^>]*$1[^>]*>" | head -1 | grep -oE '\[[0-9]+,[0-9]+\]\[[0-9]+,[0-9]+\]')
    IFS='[],' read -r _ x1 y1 _ x2 y2 _ <<< "${box//\]\[/],[}" || true
    read -r x1 y1 x2 y2 <<< "$(grep -oE '[0-9]+' <<< "$box" | tr '\n' ' ')"
    adb shell input tap $(((x1 + x2) / 2)) $(((y1 + y2) / 2))
    sleep 1
}
share() { adb shell am start -W -n "$app/.MainActivity" -a android.intent.action.SEND "$@" > /dev/null; }

adb reverse tcp:8747 tcp:8747
adb install -r "$1"
adb shell am start -W -n "$app/.MainActivity" > /dev/null
see "Where is your Maankeuken?"; screen 1-address

tap 'class="android.widget.EditText"'
adb shell input text "http://example.com"
adb shell input keyevent KEYCODE_ENTER
sleep 2; dump | grep -q "Where is your Maankeuken?" # http is refused
adb shell input keycombination 113 29 # select all
adb shell input text "https://localhost:8747"
adb shell input keyevent KEYCODE_ENTER
see "Log in"; screen 2-login

tap 'class="android.widget.EditText"'
adb shell input text "Karst"
adb shell input keyevent KEYCODE_TAB
adb shell input text "emulator-test"
adb shell input keyevent KEYCODE_ENTER
see "No recipes yet"
see "send you notifications"; screen 3-may-notify # only asked because this is the manager
tap 'text="Allow"'
see "No recipes yet"; screen 3-recipes

# Someone asks for an account while the app is closed.
adb shell input keyevent KEYCODE_HOME
curl --fail -s --cacert test.pem https://localhost:8747/api/auth/register \
    -H 'content-type: application/json' -d '{"name":"Oma","password":"emulator-test","language":"en"}'
adb shell cmd jobscheduler run -f $app 1
sleep 8
adb shell cmd statusbar expand-notifications
see "Oma wants an account"; screen 3-notification
tap 'text="Oma wants an account"'
see "Approve"; screen 3-approve
tap 'text="Approve"'
sleep 3
curl --fail -s --cacert test.pem https://localhost:8747/api/auth/login \
    -H 'content-type: application/json' -d '{"name":"Oma","password":"emulator-test"}' | grep ok

share -t text/plain --es android.intent.extra.TEXT "https://example.com/soup"
see "https://example.com/soup"; screen 4-shared-link
adb shell input keyevent KEYCODE_BACK
sleep 2
if dump | grep -qF "https://example.com/soup"; then echo "back did not close the sheet"; exit 1; fi

# A photo from the gallery. Without AI it cannot become a recipe, but it has to arrive.
adb push screens/3-recipes.png /sdcard/Pictures/soup.png > /dev/null
adb shell content call --uri content://media --method scan_volume --arg external_primary > /dev/null
id=$(adb shell content query --uri content://media/external/images/media --projection _id |
    grep -oE '_id=[0-9]+' | tail -1 | cut -d= -f2)
# "am" only passes on the permission for the address in -d; real apps do that by themselves.
photo="content://media/external/images/media/$id"
echo "photo: $photo"
share -t image/png --grant-read-uri-permission -d "$photo" \
    --eu android.intent.extra.STREAM "$photo"
see "No clear recipe could be found"; screen 5-shared-photo

# Still logged in after a restart, and clear about a server that is gone.
adb shell am force-stop $app
adb shell am start -W -n "$app/.MainActivity" > /dev/null
see "No recipes yet"
adb reverse --remove-all
adb shell am force-stop $app
adb shell am start -W -n "$app/.MainActivity" > /dev/null
see "Maankeuken cannot be reached"; screen 6-offline
echo "all good"
