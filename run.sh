#!/usr/bin/env bash
# Run TrailScout. With no arguments it asks what to do, then runs it.
# With arguments it skips the questions and passes them straight to main.py.
# Either way it creates .venv and installs the requirements on first use.
#
#   ./run.sh                          # answer a few questions
#   ./run.sh --date 2026-12-13        # replay a recorded crew run (the default planner)
#   ./run.sh --llm qwen --near "Boulder, CO"   # local Qwen, live data near a place (starts and stops Ollama)
#   ./run.sh --llm rules --offline    # demo data, no network, no model
#   ./run.sh --llm qwen --effort long --minutes 75 --km 9   # your own choices instead of the coach's
#   ./run.sh --llm rules --hike --offline   # a hike: walking pace and hike-length targets
#   ./run.sh ui                       # the web UI on http://127.0.0.1:8000
#   ./run.sh ui --public --port 8001  # the live website as this code would show it (the UI's Live preview link does the same)
#   ./run.sh log --trail "Mesa Trail" --minutes 52 --effort easy
#   ./run.sh log --trail "Mesa Trail" --minutes 95 --effort moderate --hike
#   ./run.sh record                   # re-record the replay cassettes with local Qwen
#   ./run.sh test                     # run the test suite
set -euo pipefail

cd "$(dirname "$0")"

# --- Answers saved in config.json -------------------------------------------

env_value() { # env_value KEY: the value from the environment, else from config.json
  local current="${!1:-}"
  if [ -n "$current" ]; then
    echo "$current"
  elif [ -f config.json ]; then
    TS_KEY="$1" python3 -c 'import json, os
value = json.load(open("config.json")).get(os.environ["TS_KEY"])
print("" if value is None else str(value).lower() if isinstance(value, bool) else value)' 2>/dev/null
  fi
}

save_env() { # save_env KEY VALUE: set KEY in config.json (gitignored), creating it from config.example.json
  TS_KEY="$1" TS_VALUE="$2" python3 -c 'import json, os
path = "config.json"
start = path if os.path.exists(path) else "config.example.json"
data = json.load(open(start)) if os.path.exists(start) else {}
if start != path:
    data["_note"] = "Your settings. Gitignored and never committed. Each key is an environment variable; the environment wins."
data[os.environ["TS_KEY"]] = os.environ["TS_VALUE"]
tmp = path + ".tmp"
with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
    json.dump(data, f, indent=2)
    f.write("\n")
os.replace(tmp, path)
os.chmod(path, 0o600)' || { echo "Could not save $1 to config.json." >&2; return 1; }
  echo "Saved $1 to config.json." >&2
}

# --- Question helpers ---------------------------------------------------------

ask() { # ask "Question" DEFAULT: prints the answer, or DEFAULT when left blank
  local answer
  if [ -n "$2" ]; then read -r -p "$1 [$2]: " answer; else read -r -p "$1: " answer; fi
  echo "${answer:-$2}"
}

ask_yes() { # ask_yes "Question" y|n: succeeds on yes
  local answer hint="y/N"
  [ "$2" = y ] && hint="Y/n"
  while true; do
    read -r -p "$1 [$hint]: " answer
    case "${answer:-$2}" in
      y | Y | yes | Yes) return 0 ;;
      n | N | no | No) return 1 ;;
      *) echo "  Please answer y or n." >&2 ;;
    esac
  done
}

ask_choice() { # ask_choice "Question" DEFAULT_NUMBER option...: prints the chosen option
  local question="$1" default="$2" answer i
  shift 2
  echo "$question" >&2
  i=1
  for option in "$@"; do echo "  $i) $option" >&2; i=$((i + 1)); done
  while true; do
    read -r -p "Choose 1-$# [$default]: " answer
    answer="${answer:-$default}"
    if [[ "$answer" =~ ^[0-9]+$ ]] && [ "$answer" -ge 1 ] && [ "$answer" -le $# ]; then
      echo "${!answer}"
      return
    fi
    echo "  Please enter a number from 1 to $#." >&2
  done
}

ask_matching() { # ask_matching "Question" DEFAULT REGEX "hint": repeats until the answer matches
  local answer
  while true; do
    answer="$(ask "$1" "$2")"
    if [[ "$answer" =~ $3 ]]; then echo "$answer"; return; fi
    echo "  $4" >&2
  done
}

DATE_RE='^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
NUMBER_RE='^[0-9]+([.][0-9]+)?$'

# --- The questions ------------------------------------------------------------

ask_where_and_when() { # ask_where_and_when run|hike
  local saved_location location radius verb=running
  if [ "$1" = hike ]; then
    args+=(--hike)
    verb=hiking
  fi
  saved_location="$(env_value TRAIL_SCOUT_LOCATION)"
  location="$(ask "Where are you $verb? A place (\"Boulder, CO\") or lat,lon; \"demo\" for demo data" \
    "${saved_location:-demo}")"
  if [ "$location" = demo ]; then
    args+=(--offline)
  else
    args+=(--near "$location")
    if [ "$location" != "$saved_location" ] && ask_yes "Save \"$location\" as your default location in config.json?" y; then
      save_env TRAIL_SCOUT_LOCATION "$location"
    fi
    radius="$(ask_matching "How far to search for trails, in km" "$(r="$(env_value TRAIL_SCOUT_RADIUS_KM)"; echo "${r:-6}")" \
      "$NUMBER_RE" "Enter a number of km, like 6 or 10.")"
    args+=(--radius-km "$radius")
  fi
  args+=(--date "$(ask_matching "Which day? (YYYY-MM-DD)" "$(date +%F)" "$DATE_RE" "Use the form 2026-12-06.")")
  ask_own_choices
}

TIME_RE='^([01][0-9]|2[0-3]):[0-5][0-9]$'

ask_calendar() { # when a calendar sets the time: the made-up sample year instead of the demo week
  if [ -f data/sample-calendar.ics ] && ask_yes "Use the sample calendar (a made-up year of meetings) instead of the demo week?" n; then
    args+=(--calendar data/sample-calendar.ics)
  fi
}

ask_own_choices() { # by default the coach picks effort and minutes, and the calendar the time
  local effort minutes km start end
  if ask_yes "Let TrailScout choose the effort and duration, and your calendar the time?" y; then
    ask_calendar
    return
  fi
  echo "Leave any answer blank to let TrailScout (or your calendar) decide it." >&2
  effort="$(ask_choice "How hard should it be?" 1 "The coach decides" easy moderate long)"
  if [ "$effort" != "The coach decides" ]; then args+=(--effort "$effort"); fi
  minutes="$(ask_matching "How many minutes?" "" '^$|^[1-9][0-9]*$' "Enter whole minutes, like 45, or leave it blank.")"
  if [ -n "$minutes" ]; then args+=(--minutes "$minutes"); fi
  km="$(ask_matching "Trail length in km (trails within 20% are kept)?" "" "^$|$NUMBER_RE" \
    "Enter a number of km, like 8, or leave it blank.")"
  if [ -n "$km" ]; then args+=(--km "$km"); fi
  start="$(ask_matching "Start after (HH:MM)?" "" "^$|$TIME_RE" "Use the form 06:30, or leave it blank.")"
  if [ -n "$start" ]; then args+=(--start "$start"); fi
  end="$(ask_matching "Back by (HH:MM)?" "" "^$|$TIME_RE" "Use the form 08:00, or leave it blank.")"
  if [ -n "$end" ]; then args+=(--end "$end"); fi
  if [ -z "$start" ] || [ -z "$end" ]; then ask_calendar; fi
}

ask_replay_day() {
  local file day title choices=() picked
  for file in data/cassettes/*.json; do
    [ -e "$file" ] || continue
    day="$(basename "$file" .json)"
    title="$(grep -m1 '"title"' "$file" | sed -E 's/.*"title": "(.*)",?$/\1/')"
    choices+=("$day  $title")
  done
  if [ ${#choices[@]} -eq 0 ]; then
    echo "No replay cassettes are recorded yet. Record them with: ./run.sh record (needs Ollama)" >&2
    exit 1
  fi
  picked="$(ask_choice "Which recorded demo day?" 1 "${choices[@]}")"
  args+=(--date "${picked%% *}")
}

ask_api_key() { # succeeds when an API key for the hosted models is available for this run
  local key
  key="$(env_value ANTHROPIC_API_KEY)"
  [ -n "$key" ] || key="$(env_value ANTHROPIC_AUTH_TOKEN)"
  [ -n "$key" ] && return 0
  read -r -s -p "No API key found. Paste the key for ANTHROPIC_API_KEY (input hidden; blank to cancel): " key
  echo >&2
  [ -n "$key" ] || return 1
  export ANTHROPIC_API_KEY="$key"
  if ask_yes "Save the key in config.json (gitignored) for next time?" n; then
    save_env ANTHROPIC_API_KEY "$key"
  fi
}

# TrailScout starts `ollama serve` itself when a Qwen run needs it and stops it afterwards,
# so all that's needed here is Ollama installed (or a server already running).
check_ollama() {
  local host="${OLLAMA_HOST:-http://localhost:11434}"
  [[ "$host" == http* ]] || host="http://$host"
  if curl -s -m 2 "$host/api/tags" >/dev/null 2>&1; then
    echo "Using the Ollama server already running at $host." >&2
  elif command -v ollama >/dev/null 2>&1; then
    echo "Ollama will start for this run and stop when it's done." >&2
  else
    echo "Ollama isn't installed. Get it from https://ollama.com/download, then: ollama pull ${TRAIL_SCOUT_QWEN_MODEL:-qwen3.8:27b}" >&2
    return 1
  fi
}

ask_plan() {
  local kind=run planner
  args=()
  if [ "$(ask_choice "Run or hike?" 1 run "hike (walking pace)")" != run ]; then kind=hike; fi
  if [ "$kind" = run ]; then
    planner="$(ask_choice "Who should plan it?" 1 \
      "Local Qwen through Ollama (free, takes a few minutes)" \
      "Replay a recorded crew run (demo data, no model, instant)" \
      "Hosted models (need an API key, cost a few cents)" \
      "The free rules (no model calls)")"
  else
    echo "The replays are recorded run plans, so a hike is planned by one of these." >&2
    planner="$(ask_choice "Who should plan it?" 1 \
      "Local Qwen through Ollama (free, takes a few minutes)" \
      "Hosted models (need an API key, cost a few cents)" \
      "The free rules (no model calls)")"
  fi
  case "$planner" in
    Replay*)
      args+=(--llm replay)
      ask_replay_day
      ;;
    Local*)
      if check_ollama; then
        args+=(--llm qwen)
      else
        echo "Using the free rules instead." >&2
        args+=(--llm rules)
      fi
      ask_where_and_when "$kind"
      ;;
    Hosted*)
      if ask_api_key; then
        args+=(--llm hosted)
      else
        echo "No key entered; using the free rules." >&2
        args+=(--llm rules)
      fi
      ask_where_and_when "$kind"
      ;;
    *)
      args+=(--llm rules)
      ask_where_and_when "$kind"
      ;;
  esac

  if [[ "${args[1]}" == qwen || "${args[1]}" == hosted ]] && ask_yes "Show the agents' live log while they work?" n; then
    args+=(--show-agents)
  fi
  if ! ask_yes "Show the full trace and decision tree?" y; then args+=(--quiet); fi
}

ask_log() {
  local trail km notes verb=run
  args=(log)

  if [ "$(ask_choice "Was it a run or a hike?" 1 run hike)" = hike ]; then
    args+=(--hike)
    verb=hike
  fi
  trail=""
  while [ -z "$trail" ]; do
    trail="$(ask "Which trail did you $verb? (name or trail id)" "")"
    [ -n "$trail" ] || echo "  Enter the trail's name." >&2
  done
  args+=(--trail "$trail")
  args+=(--minutes "$(ask_matching "How many minutes did it take?" "" '^[1-9][0-9]*$' "Enter whole minutes, like 52.")")
  args+=(--effort "$(ask_choice "How hard was it?" 1 easy moderate long hard)")
  km="$(ask_matching "Distance in km (leave blank to estimate from the trail)" "" "^$|$NUMBER_RE" \
    "Enter a number of km, like 7.5, or leave it blank.")"
  if [ -n "$km" ]; then args+=(--km "$km"); fi
  args+=(--date "$(ask_matching "Which day? (YYYY-MM-DD)" "$(date +%F)" "$DATE_RE" "Use the form 2026-12-06.")")
  notes="$(ask "Any notes? (optional)" "")"
  if [ -n "$notes" ]; then args+=(--notes "$notes"); fi
}

args=("$@")
if [ $# -eq 0 ] && [ -t 0 ]; then
  case "$(ask_choice "What would you like to do?" 1 "Plan a run or hike" "Open the web UI" \
    "Preview the live website (as this code would show it)" "Log a run or hike I did" \
    "Record the replay cassettes with local Qwen" "Run the tests")" in
    "Plan a run or hike") ask_plan ;;
    "Open the web UI") args=(ui --open) ;;
    "Preview the live website"*) args=(ui --public --open --port 8001) ;;
    "Log a run or hike I did") ask_log ;;
    "Record the replay cassettes"*)
      if ! check_ollama; then
        exit 1
      fi
      args=(record)
      ;;
    "Run the tests") args=(test) ;;
  esac
  echo >&2
fi

# --- Setup ------------------------------------------------------------------

# CrewAI needs Python 3.10 to 3.13.
supported() { "$1" -c 'import sys; sys.exit(not ((3, 10) <= sys.version_info[:2] <= (3, 13)))' 2>/dev/null; }

if [ ! -x .venv/bin/python ] || ! supported .venv/bin/python; then
  python=""
  for candidate in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && supported "$candidate"; then
      python="$candidate"
      break
    fi
  done
  if [ -z "$python" ]; then
    echo "TrailScout needs Python 3.10 to 3.13 (CrewAI does not support newer versions yet)." >&2
    exit 1
  fi
  echo "Creating .venv with $("$python" --version)..." >&2
  rm -rf .venv
  "$python" -m venv .venv
fi

# Reinstall whenever a requirements file is newer than the last install.
stamp=.venv/.trailscout-installed
if [ ! -f "$stamp" ] || [ requirements.txt -nt "$stamp" ] || [ requirements-dev.txt -nt "$stamp" ]; then
  echo "Installing requirements (the first time takes a minute or two)..." >&2
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -r requirements-dev.txt
  touch "$stamp"
fi

# --- Run --------------------------------------------------------------------

if [ "${args[0]:-}" = "test" ]; then
  exec .venv/bin/python -m pytest -q "${args[@]:1}"
fi
if [ "${args[0]:-}" = "record" ]; then
  exec .venv/bin/python scripts/record_cassettes.py "${args[@]:1}"
fi

if [ $# -eq 0 ] && [ -t 0 ]; then
  printf 'Running: ./run.sh' >&2
  printf ' %q' "${args[@]}" >&2
  printf '\n\n' >&2
fi
exec .venv/bin/python main.py ${args[@]+"${args[@]}"}
