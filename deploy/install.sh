#!/usr/bin/env bash
# Sets Bitty up with Docker Compose in this folder: asks a few questions,
# writes .env and data/, starts it and checks what answers. Safe to run again:
# it keeps the answers and secrets it finds, and asks only for what's missing
# (--again asks everything again, keeping the secrets).
set -euo pipefail
cd "$(dirname "$0")"

again=false
case "${1:-}" in
  "") ;;
  --again) again=true ;;
  *) printf 'usage: ./install.sh [--again]\n  --again  ask every question again, keeping the secrets\n' >&2; exit 2 ;;
esac
secrets=data/server/secrets

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
fail() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }
# a random secret of about 40 characters
random() { head -c 32 /dev/urandom | base64 | tr -d '/+=\n' | head -c 43; }
# the value of NAME in .env
current() { sed -n "s/^$1=//p" .env | tail -1; }
# whether NAME is in .env, even empty: an optional connection answered with none
answered() { grep -q "^$1=" .env; }
# NAME=VALUE in .env, replacing the line
put() {
  local name=$1 value=$2
  if grep -q "^$name=" .env; then
    python3 - "$name" "$value" <<'EOF'
import pathlib, sys
name, value = sys.argv[1], sys.argv[2]
env = pathlib.Path(".env")
env.write_text("".join(f"{name}={value}\n" if line.startswith(f"{name}=") else line for line in env.read_text().splitlines(True)))
EOF
  else
    printf '%s=%s\n' "$name" "$value" >> .env
  fi
}
# asks unless NAME has a value already (or --again); the answer, or the default
ask() {
  local name=$1 question=$2 shown
  shown=$(current "$name")
  if [[ -n "$shown" && $again == false ]]; then printf '%s' "$shown"; return; fi
  shown=${shown:-${3:-}}
  read -r -p "$question${shown:+ [$shown]}: " reply </dev/tty
  printf '%s' "${reply:-$shown}"
}
# asks for an optional connection unless it was answered before, none
# included (or --again); the answer, empty for none
offer() {
  local name=$1 reply
  if answered "$name" && [[ $again == false ]]; then current "$name"; return; fi
  reply=$(ask "$name" "$2")
  # "none" clears an answer given before, which Enter would keep
  if [[ "$reply" == [Nn][Oo][Nn][Ee] ]]; then reply=; fi
  printf '%s' "$reply"
}
# the tunnel's token in a file of its own, out of .env (which people paste when
# asking for help) and out of the server's environment
tunnel_token() {
  mkdir -p data/tunnel
  chmod 700 data/tunnel
  (umask 077; printf 'TUNNEL_TOKEN=%s\n' "$1" > data/tunnel/token.env)
}

# the server runs on the host's network, which only Docker on Linux gives it
[[ "$(uname -s)" == Linux ]] || fail "Bitty's server needs Linux (Docker Desktop has no host network for it)"
command -v docker >/dev/null || fail "Docker isn't installed: https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || fail "Docker Compose (v2) isn't installed"
docker info >/dev/null 2>&1 || fail "Docker doesn't answer: is it running, and are you in the docker group (run install.sh without sudo)?"
command -v python3 >/dev/null || fail "python3 is needed"
[[ -f .env ]] || cp .env.example .env
chmod 600 .env
# a last line without its newline would run into the next one written
[[ -z "$(tail -c 1 .env)" ]] || echo >> .env
# the example's settings with a value that .env lacks: a .env begun by hand
# (COMPOSE_FILE, to build from the checkout) or from an older release
while IFS= read -r line; do
  answered "${line%%=*}" || printf '%s\n' "$line" >> .env
done < <(grep -E '^[A-Z_]+=.' .env.example)
# data/server/ssh is the server's ~/.ssh: its key and the hosts it trusts
mkdir -p "$secrets" data/server/ssh data/worker
chmod 700 data/server "$secrets" data/server/ssh data/worker

say "1. Where Bitty lives"
url=$(ask BITTY_PUBLIC_URL "Its address, as the watch and your browser will reach it (https://...)")
# bitty.example.com is enough, as on the watch
[[ "$url" == *://* || -z "$url" ]] || url=https://$url
[[ "$url" == https://* ]] || fail "the address must start with https://: the watch and the console's login need HTTPS"
put BITTY_PUBLIC_URL "${url%/}"
zone=$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || true)
zone=$(ask TZ "Your time zone" "${zone:-Etc/UTC}")
# a misspelt zone would be UTC without a word, and the night would run at the wrong hour
python3 -c 'import sys, zoneinfo; zoneinfo.ZoneInfo(sys.argv[1])' "$zone" 2>/dev/null \
  || fail "$zone isn't a time zone (like Europe/Berlin); run ./install.sh --again"
put TZ "$zone"

say "2. HTTPS"
profiles=()
old=",$(current COMPOSE_PROFILES),"
proxies=$(current BITTY_TRUSTED_PROXIES | grep -v '^127.0.0.1/32,::1/128$' || true)
# the way chosen before, which Enter keeps
case $old in
  *,caddy,*) was=1 ;;
  *,tunnel,*) was=2 ;;
  *) was=; [[ -z "$proxies" && "$(current BITTY_HOST)" != 0.0.0.0 ]] || was=3 ;;
esac
if [[ -z "$was" || $again == true ]]; then
  echo "  1) Caddy: your domain points at this machine, and ports 80 and 443 reach it"
  echo "  2) A Cloudflare Tunnel: no ports to open (a tunnel token from Cloudflare Zero Trust)"
  echo "  3) A reverse proxy of your own, sending ${url%/} to this machine's port 8650"
  read -r -p "Which? [${was:-1}]: " how </dev/tty
  # the worker profile is the next question's, unless it isn't asked again
  [[ $again == true || $old != *,worker,* ]] || profiles+=(worker)
  case "${how:-${was:-1}}" in
    # Caddy and cloudflared reach the server on this machine, so it listens there only
    1) profiles+=(caddy); put BITTY_DOMAIN "$(python3 -c 'import sys, urllib.parse; print(urllib.parse.urlparse(sys.argv[1]).hostname)' "$url")"
       put BITTY_HOST 127.0.0.1
       put BITTY_TRUSTED_PROXIES 127.0.0.1/32,::1/128
       put BITTY_CLIENT_ADDRESS_HEADER X-Forwarded-For ;;
    2) profiles+=(tunnel)
       if [[ -s data/tunnel/token.env ]]; then
         read -r -s -p "The tunnel's token (Enter keeps the one given before): " token </dev/tty; echo
       else
         read -r -s -p "The tunnel's token: " token </dev/tty; echo
         [[ -n "$token" ]] || fail "the tunnel's token is on its page in Cloudflare Zero Trust (Networks, Tunnels)"
       fi
       [[ -z "$token" ]] || tunnel_token "$token"
       put BITTY_HOST 127.0.0.1
       put BITTY_TRUSTED_PROXIES 127.0.0.1/32,::1/128
       put BITTY_CLIENT_ADDRESS_HEADER CF-Connecting-IP
       echo "  In Cloudflare, give the tunnel a public hostname for ${url#https://} with the service http://127.0.0.1:8650." ;;
    3) [[ $was != 3 ]] || proxies=$(current BITTY_TRUSTED_PROXIES)
       read -r -p "Your proxy's address, as Bitty sees it (a CIDR, like 172.18.0.0/16)${proxies:+ [$proxies]}: " proxy </dev/tty
       proxy=${proxy:-$proxies}
       python3 -c 'import ipaddress, sys; [ipaddress.ip_network(p.strip()) for p in sys.argv[1].split(",")]' "$proxy" 2>/dev/null \
         || fail "give your proxy's address as a CIDR (like 192.0.2.10/32), the only one Bitty believes about who's behind it"
       put BITTY_TRUSTED_PROXIES "$proxy"
       put BITTY_HOST 0.0.0.0
       put BITTY_CLIENT_ADDRESS_HEADER X-Forwarded-For ;;
    *) fail "pick 1, 2 or 3" ;;
  esac
else
  IFS=, read -r -a profiles <<<"$(current COMPOSE_PROFILES)"
  # set up before the server listened on this machine alone behind Caddy or a tunnel
  case " ${profiles[*]} " in
    *" caddy "* | *" tunnel "*) answered BITTY_HOST || put BITTY_HOST 127.0.0.1 ;;
  esac
fi
# kept in .env before it had a file of its own
if [[ -n "$(current BITTY_TUNNEL_TOKEN)" ]]; then
  tunnel_token "$(current BITTY_TUNNEL_TOKEN)"
  put BITTY_TUNNEL_TOKEN ""
fi

say "3. The worker (a GPU for hearing, speaking and the night), optional"
if [[ ! " ${profiles[*]} " =~ " worker " ]] && { ! answered BITTY_WORKER_URL || [[ $again == true ]]; }; then
  if [[ $old == *,worker,* ]]; then gpu=y; shown=Y/n; else gpu=n; shown=y/N; fi
  read -r -p "Is there an NVIDIA GPU on this machine for the worker? [$shown] " here </dev/tty
  case "${here:-$gpu}" in
    [yY]*) profiles+=(worker)
           port=$(current BITTY_WORKER_PORT)
           put BITTY_WORKER_URL "http://127.0.0.1:${port:-8660}" ;;
    *) put BITTY_WORKER_URL "$(offer BITTY_WORKER_URL "A worker on another machine (http://host:8660), or none")" ;;
  esac
fi
if [[ ! -s "$secrets/worker_token" ]]; then
  random > "$secrets/worker_token"
  chmod 600 "$secrets/worker_token"
fi
# the worker reads the same token, from its own folder (on another machine, copy it there)
install -m 600 "$secrets/worker_token" data/worker/token
put COMPOSE_PROFILES "$(IFS=,; echo "${profiles[*]}")"

# messages reach the watch by Web Push now: a Firebase project from before isn't used
sed -i '/^BITTY_FIREBASE_/d' .env
if [[ -e "$secrets/firebase-service-account.json" || -e "$secrets/google-services.json" ]]; then
  echo "  The Firebase files in $secrets are no longer used: delete them, and the service"
  echo "  account's key in the Firebase console (Project settings, Service accounts)."
fi

say "4. The assistant (Hermes or OpenClaw), optional"
assistant=$(current BITTY_ASSISTANT)
# set up before OpenClaw could be: Hermes's address alone said so
if ! answered BITTY_ASSISTANT && [[ -n "$(current BITTY_HERMES_URL)" ]]; then assistant=hermes; fi
if ! answered BITTY_ASSISTANT || [[ $again == true ]]; then
  read -r -p "Which assistant: 1) Hermes, 2) OpenClaw, 3) none [${assistant:-none}]: " pick </dev/tty
  case "$pick" in
    "") ;;
    1 | [hH]*) assistant=hermes ;;
    2 | [oO]*) assistant=openclaw ;;
    3 | [nN]*) assistant=none ;;
    *) fail "pick 1, 2 or 3" ;;
  esac
fi
# none said as none: empty, the server takes whichever is set up, and an
# address answered before would bring that assistant back
assistant=${assistant:-none}
put BITTY_ASSISTANT "$assistant"
if [[ $assistant == hermes ]]; then
  hermes=$(offer BITTY_HERMES_URL "Hermes's API server (http://host:8642)")
  [[ -n "$hermes" ]] || fail "Hermes's address is needed; run ./install.sh --again to pick another assistant"
  put BITTY_HERMES_URL "$hermes"
  if [[ ! -s "$secrets/hermes_key" ]]; then
    read -r -s -p "Its API_SERVER_KEY: " key </dev/tty; echo
    if [[ -n "$key" ]]; then
      printf '%s\n' "$key" > "$secrets/hermes_key"; chmod 600 "$secrets/hermes_key"
    fi
  fi
elif [[ $assistant == openclaw ]]; then
  openclaw=$(offer BITTY_OPENCLAW_URL "OpenClaw's gateway (ws://host:18789, or wss://)")
  [[ -n "$openclaw" ]] || fail "OpenClaw's address is needed; run ./install.sh --again to pick another assistant"
  put BITTY_OPENCLAW_URL "$openclaw"
  put BITTY_OPENCLAW_TOKEN_FILE /data/secrets/openclaw_gateway_token
  # the gateway's token is only for pairing: once paired, the device token
  # OpenClaw gave is what the server signs in with
  if [[ ! -s "$secrets/openclaw_gateway_token" && ! -s data/server/state/openclaw_device_token ]]; then
    read -r -s -p "Its gateway token (gateway.auth.token, for pairing once): " key </dev/tty; echo
    if [[ -n "$key" ]]; then
      printf '%s\n' "$key" > "$secrets/openclaw_gateway_token"; chmod 600 "$secrets/openclaw_gateway_token"
    fi
  fi
fi

say "5. OpenChamber (coding agents), optional"
chamber=$(offer BITTY_OPENCHAMBER_URLS "OpenChamber's addresses, comma-separated, tried in order (http://computer:4096), or none")
put BITTY_OPENCHAMBER_URLS "$chamber"
if [[ -n "$chamber" ]]; then
  if [[ ! -s "$secrets/openchamber_token" ]]; then
    read -r -s -p "A client token made in OpenChamber: " token </dev/tty; echo
    if [[ -n "$token" ]]; then
      printf '%s\n' "$token" > "$secrets/openchamber_token"; chmod 600 "$secrets/openchamber_token"
    fi
  fi
  if ! answered BITTY_OPENCHAMBER_SSH || [[ $again == true ]]; then
    echo "  Over SSH to OpenChamber's computer, a secret it asks for can be typed on the watch"
    echo "  (without SSH, only when its address is https://), and a finished session is told"
    echo "  only while that computer's screen is locked."
  fi
  remote=$(offer BITTY_OPENCHAMBER_SSH "SSH to that computer as user@host, or none")
  put BITTY_OPENCHAMBER_SSH "$remote"
  if [[ -n "$remote" ]]; then
    command -v ssh-keygen >/dev/null || fail "ssh-keygen (OpenSSH's client) is needed for SSH"
    [[ -s data/server/ssh/id_ed25519 ]] || ssh-keygen -q -t ed25519 -N '' -C bitty-server -f data/server/ssh/id_ed25519
    host=${remote##*@}
    if ! ssh-keygen -F "$host" -f data/server/ssh/known_hosts >/dev/null 2>&1; then
      # only the key the user compares is trusted
      found=$(ssh-keyscan -t ed25519 "$host" 2>/dev/null) || true
      [[ -n "$found" ]] || fail "$host doesn't answer over SSH with an Ed25519 key: is it on, with its SSH server running?"
      echo "  $host's key: $(ssh-keygen -lf - <<<"$found" | cut -d' ' -f2)"
      echo "  (there, ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub shows its own)"
      read -r -p "The same? [y/N] " same </dev/tty
      [[ "$same" == [yY]* ]] || fail "$host's key isn't trusted; run ./install.sh --again once it's checked"
      printf '%s\n' "$found" >> data/server/ssh/known_hosts
    fi
    echo "  On $host, add Bitty's key to that user's ~/.ssh/authorized_keys:"
    echo "    $(cat data/server/ssh/id_ed25519.pub)"
  fi
fi

say "6. Bitty's database"
if [[ ! -s "$secrets/database_password" ]]; then
  random > "$secrets/database_password"
  chmod 600 "$secrets/database_password"
fi
port=$(current BITTY_DATABASE_PORT); port=${port:-5433}
printf 'postgresql://bitty:%s@127.0.0.1:%s/bitty?connect_timeout=10&application_name=bitty\n' \
  "$(cat "$secrets/database_password")" "$port" > "$secrets/database_url"
chmod 600 "$secrets/database_url"

say "7. Starting Bitty"
# the released images; services built from this checkout (compose.build.yml) are built instead
docker compose pull --quiet --ignore-buildable \
  || fail "Bitty's images didn't download (docker compose pull says why): is this machine online?"
docker compose up -d --build
# the server reads some of its files only as it starts, so a file added on this run counts
docker compose restart server
if [[ ! -s "$secrets/console_password" ]]; then
  say "8. The console's password (12 characters or more)"
  docker compose exec server bitty-server password </dev/tty \
    || fail "the console's password isn't set: if the server isn't running, docker compose logs server says why"
fi

if [[ $assistant == openclaw && ! -s data/server/state/openclaw_device_token ]]; then
  say "10. Pairing with OpenClaw"
  echo "  OpenClaw asks its owner to approve Bitty as one of its devices: the command to run on"
  echo "  the gateway's machine comes next, and this waits for it."
  if docker compose exec server bitty-server openclaw-pair </dev/tty; then
    # signed in with its own device token now: the gateway's isn't needed any more
    rm -f "$secrets/openclaw_gateway_token"
    docker compose restart server
  else
    echo "  Not paired yet: run ./install.sh again, or docker compose exec server bitty-server openclaw-pair"
  fi
fi

say "What answers"
sleep 3
docker compose exec server bitty-server doctor || true

cat <<EOF

Bitty is at ${url%/}/console/ (it may take a minute for HTTPS to come up).

Next:
- Hermes: install its plugin (apps/hermes in this repository) with these two settings:
    BITTY_SERVER_URL           ${url%/} (or http://127.0.0.1:8650 if Hermes runs on this machine, outside a container)
    BITTY_CONNECTOR_TOKEN_FILE a file holding what \`docker compose exec server bitty-server connector-token\` prints
- OpenClaw: install its plugin (apps/openclaw in this repository; docs/connections.md) with
    serverUrl and connectorTokenFile, the same two settings
- The watch: install Bitty's app (docs/install.md, step 4), then in the console, Settings, Watches: Pair a watch.
EOF
