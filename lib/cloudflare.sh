# shellcheck shell=bash
# Cloudflare API v4 helpers (curl + jq). Sourced by lolloctl after common.sh.
#
# The API token never reaches argv: curl reads it from a config block on stdin,
# so it does not show up in `ps` or shell history. Request bodies carry no
# secrets and go in argv.
#
# Token permissions (docs/cloudflare-setup.md): a Zone policy with Zone Read + DNS Write on the
# zone; an Account policy with Cloudflare Tunnel Write, Access: Apps and Policies Write, and
# Access: Organizations, Identity Providers, and Groups Read.

CF_API=https://api.cloudflare.com/client/v4

# cf_api METHOD PATH [JSON_BODY] -> prints .result; returns 1 (with the API's
# errors on stderr) when the call is not successful.
cf_api() {
  local method=$1 path=$2 body=${3:-} token resp errors
  token=$(<"$(token_file)")
  token=${token//[$'\t\r\n ']/}
  local args=(-sS -X "$method" --config - -H 'Content-Type: application/json')
  [[ -n $body ]] && args+=(--data-binary "$body")
  if ! resp=$(printf 'header = "Authorization: Bearer %s"\n' "$token" | curl "${args[@]}" "$CF_API$path"); then
    printf 'Cloudflare API %s %s: request failed\n' "$method" "${path%%\?*}" >&2
    return 1
  fi
  if [[ $(jq -r '.success' <<<"$resp" 2>/dev/null) != true ]]; then
    errors=$(jq -r '[.errors[]? | "\(.code): \(.message)"] | join("; ")' <<<"$resp" 2>/dev/null) || errors=$resp
    printf 'Cloudflare API %s %s: %s\n' "$method" "${path%%\?*}" "${errors:-unknown error}" >&2
    return 1
  fi
  jq -c '.result' <<<"$resp"
}

# cf_team ACCOUNT -> the <team> of <team>.cloudflareaccess.com
cf_team() {
  local r
  r=$(cf_api GET "/accounts/$1/access/organizations") || return 1
  jq -r '.auth_domain // empty | sub("\\.cloudflareaccess\\.com$"; "")' <<<"$r"
}

# cf_login_methods ACCOUNT -> "GOOGLE OTP": the id of the Google login method
# (Google Workspace as a fallback) and of the one-time PIN login method, each
# "-" when the account has none. One per account, made in the dashboard: the
# token only reads them (docs/cloudflare-setup.md, steps 4 and 4.5).
cf_login_methods() {
  local r
  r=$(cf_api GET "/accounts/$1/access/identity_providers") || return 1
  jq -r '[((map(select(.type == "google")) + map(select(.type == "google-apps")))[0].id // "-"),
    (map(select(.type == "onetimepin"))[0].id // "-")] | join(" ")' <<<"$r"
}

# cf_dns_name_taken ZONE HOST -> success when any record with that exact name exists
cf_dns_name_taken() {
  local r
  r=$(cf_api GET "/zones/$1/dns_records?name.exact=$2") || return 2
  [[ $(jq 'length' <<<"$r") != 0 ]]
}

cf_policy_body() {
  jq -cn --arg name "$1" --arg emails "$2" \
    '{name: $name, decision: "allow", include: ($emails | split(",") | map({email: {email: .}}))}'
}

# cf_policy_create ACCOUNT NAME EMAILS -> policy id
cf_policy_create() {
  local r
  r=$(cf_api POST "/accounts/$1/access/policies" "$(cf_policy_body "$2" "$3")") || return 1
  jq -r '.id' <<<"$r"
}

# cf_policy_update ACCOUNT POLICY_ID NAME EMAILS
cf_policy_update() {
  cf_api PUT "/accounts/$1/access/policies/$2" "$(cf_policy_body "$3" "$4")" >/dev/null
}

# cf_open_policy_body NAME IDPS -> the apps host's policy: anyone who signs in
# with one of the login methods IDPS, comma-separated (Google, and the one-time
# PIN when the account has it: apps_login_methods). Each is an include rule, any
# one of which admits; require rules must all match, so a second one would lock
# everyone out. Mini Apps decides per app who may view, edit or own it
# (mini-apps/README.md); this host opens nothing else, since every other
# service refuses its audience.
cf_open_policy_body() {
  jq -cn --arg name "$1" --arg idps "$2" \
    '{name: $name, decision: "allow", include: [$idps | split(",")[] | {login_method: {id: .}}]}'
}

# cf_open_policy_create ACCOUNT NAME IDPS -> policy id
cf_open_policy_create() {
  local r
  r=$(cf_api POST "/accounts/$1/access/policies" "$(cf_open_policy_body "$2" "$3")") || return 1
  jq -r '.id' <<<"$r"
}

# cf_open_policy_update ACCOUNT POLICY_ID NAME IDPS
cf_open_policy_update() {
  cf_api PUT "/accounts/$1/access/policies/$2" "$(cf_open_policy_body "$3" "$4")" >/dev/null
}

# cf_app_body NAME HOST IDPS SESSION_DURATION POLICY_ID -> the stack's Access application as
# lolloctl defines it; each stack has two, Lettuce's and the lollo's, with the same policy,
# and with lollo-mini-apps a third, the apps host's, with its open policy (cf_open_policy_body).
# Its cookie is HttpOnly, so no script on the host (Lettuce, the lollo pages, the code
# editor) can read the person's Access token and hand it to an agent, and SameSite=Lax. Cloudflare's docs disagree on the defaults, so both are explicit.
# IDPS is the login methods, comma-separated: Google alone for Lettuce's and the
# lollo's, which then send people straight to it; the apps host may add the
# one-time PIN, and then Access lets people choose.
cf_app_body() {
  jq -cn --arg name "$1" --arg host "$2" --arg idp "$3" --arg dur "$4" --arg pol "$5" '($idp | split(",")) as $idps | {
    type: "self_hosted", name: $name, domain: $host,
    destinations: [{type: "public", uri: $host}],
    allowed_idps: $idps, auto_redirect_to_identity: ($idps | length == 1),
    session_duration: $dur, app_launcher_visible: false,
    http_only_cookie_attribute: true, same_site_cookie_attribute: "lax",
    policies: [{id: $pol, precedence: 1}]}'
}

# cf_app_create ACCOUNT NAME HOST IDPS SESSION_DURATION POLICY_ID -> "app_id aud"
cf_app_create() {
  local r
  r=$(cf_api POST "/accounts/$1/access/apps" "$(cf_app_body "${@:2}")") || return 1
  jq -r '"\(.id) \(.aud)"' <<<"$r"
}

# cf_app_update ACCOUNT APP_ID NAME HOST IDP SESSION_DURATION POLICY_ID: puts the
# application back to cf_app_body (a PUT replaces its settings), so stacks made
# before a setting existed get it too
cf_app_update() {
  cf_api PUT "/accounts/$1/access/apps/$2" "$(cf_app_body "${@:3}")" >/dev/null
}

# cf_tunnel_create ACCOUNT NAME -> tunnel id (remotely managed: ingress lives in Cloudflare)
cf_tunnel_create() {
  local r
  r=$(cf_api POST "/accounts/$1/cfd_tunnel" "$(jq -cn --arg n "$2" '{name: $n, config_src: "cloudflare"}')") || return 1
  jq -r '.id' <<<"$r"
}

# cf_tunnel_token ACCOUNT TUNNEL_ID -> the token cloudflared runs with
cf_tunnel_token() {
  local r
  r=$(cf_api GET "/accounts/$1/cfd_tunnel/$2/token") || return 1
  jq -r '.' <<<"$r"
}

# Routes that profiles add on the stack's lollo host (LOLLO_HOSTNAME):
# "<profile> <path regex> <service>". Each service has its own UI and checks the
# lollo's Access application. A profile lollo-<page> serves /<page>/, which the
# lollo landing page links to.
PROFILE_ROUTES=(
  'lollo-vault ^/vault(/|$) http://lollo-vault:8000'
  'lollo-gmail-triggers ^/gmail-triggers(/|$) http://lollo-gmail-triggers:8000'
  'lollo-news-radar ^/news-radar(/|$) http://lollo-news-radar:8000'
  'lollo-code-server ^/code-server(/|$) http://lollo-code-server:8000'
  'lollo-outlook ^/outlook(/|$) http://lollo-outlook:8000'
  'lollo-browser ^/browser(/|$) http://lollo-browser:8000'
  # Mini Apps' owner pages, from its second listener (the apps run on the apps host).
  'lollo-mini-apps ^/mini-apps(/|$) http://lollo-mini-apps:8001'
)
# The landing page and its assets (any file under /assets/), served by the landing
# service (compose/landing.yml) whenever a lollo page profile is on. Its /executor/v1/
# API and /healthz never match.
LOLLO_LANDING_PATH='^/(assets/[^/]+)?$'
LOLLO_LANDING_SERVICE=http://landing:8000
# The notifications page, its script and service worker, served by the
# notifications service (compose/notifications.yml) whenever a sender's profile
# is on (notify_profiles): not a PROFILE_ROUTES row, which has one profile and
# feeds LOLLO_PROFILES and the landing page's links. Its send API,
# /notify/v1/send, and /healthz never match.
LOLLO_NOTIFICATIONS_PATH='^/notifications(/|$)'
LOLLO_NOTIFICATIONS_SERVICE=http://lollo-notifications:8000
# Mini Apps on the stack's apps host (APPS_HOSTNAME), with lollo-mini-apps: the
# area (/), the apps (/a/) and their files (/static/). Its /mcp, for agents, and
# /healthz never match.
APPS_PROFILE=lollo-mini-apps
APPS_PATH='^/((a|static)/.*)?$'
APPS_SERVICE=http://lollo-mini-apps:8000

# lollo_profiles PROFILES -> the PROFILE_ROUTES profiles in PROFILES, comma-separated,
# in PROFILE_ROUTES order
lollo_profiles() {
  local r p out=''
  for r in "${PROFILE_ROUTES[@]}"; do
    p=${r%% *}
    has_profile "$1" "$p" && out+=${out:+,}$p
  done
  printf '%s\n' "$out"
}

# lollo_services -> the services the lollo host routes to, one per line: each
# PROFILE_ROUTES service, then the notifications service's and the landing page's
lollo_services() {
  local r p path svc
  for r in "${PROFILE_ROUTES[@]}"; do
    read -r p path svc <<<"$r"
    svc=${svc#http://}
    printf '%s\n' "${svc%%:*}"
  done
  for svc in "$LOLLO_NOTIFICATIONS_SERVICE" "$LOLLO_LANDING_SERVICE"; do
    svc=${svc#http://}
    printf '%s\n' "${svc%%:*}"
  done
}

# cf_tunnel_configure ACCOUNT TUNNEL_ID HOST LOLLO_HOST PROFILES [APPS_HOST] -> on
# LOLLO_HOST, the PROFILE_ROUTES of the profiles that are on, then the
# notifications page when a sender's profile is, then the landing page when any
# of them is, then 404 for anything else; on APPS_HOST, when the stack has one,
# Mini Apps with its profile (APPS_PATH), then 404; HOST to the BFF's port on
# the stack's app-server (BFF_PORT, lolloctl's), and nothing else.
cf_tunnel_configure() {
  local r p path svc first='' routes='[]'
  for r in "${PROFILE_ROUTES[@]}"; do
    read -r p path svc <<<"$r"
    has_profile "${5:-}" "$p" || continue
    routes=$(jq -c --arg h "$4" --arg p "$path" --arg s "$svc" '. + [{hostname: $h, path: $p, service: $s}]' <<<"$routes")
    first=${first:-$svc}
  done
  if [[ -n $(notify_profiles "${5:-}") ]]; then
    routes=$(jq -c --arg h "$4" --arg p "$LOLLO_NOTIFICATIONS_PATH" --arg s "$LOLLO_NOTIFICATIONS_SERVICE" \
      '. + [{hostname: $h, path: $p, service: $s}]' <<<"$routes")
  fi
  if [[ -n $first ]]; then
    routes=$(jq -c --arg h "$4" --arg p "$LOLLO_LANDING_PATH" --arg s "$LOLLO_LANDING_SERVICE" \
      '. + [{hostname: $h, path: $p, service: $s}]' <<<"$routes")
  fi
  routes=$(jq -c --arg h "$4" '. + [{hostname: $h, service: "http_status:404"}]' <<<"$routes")
  if [[ -n ${6:-} ]]; then
    if has_profile "${5:-}" "$APPS_PROFILE"; then
      routes=$(jq -c --arg h "$6" --arg p "$APPS_PATH" --arg s "$APPS_SERVICE" \
        '. + [{hostname: $h, path: $p, service: $s}]' <<<"$routes")
    fi
    routes=$(jq -c --arg h "$6" '. + [{hostname: $h, service: "http_status:404"}]' <<<"$routes")
  fi
  cf_api PUT "/accounts/$1/cfd_tunnel/$2/configurations" "$(jq -cn --arg h "$3" --arg b "http://app-server:$BFF_PORT" --argjson r "$routes" '{config: {ingress: (
    $r + [{hostname: $h, service: $b}, {service: "http_status:404"}])}}')" >/dev/null
}

# cf_dns_cname_create ZONE HOST TUNNEL_ID COMMENT -> record id
cf_dns_cname_create() {
  local r
  r=$(cf_api POST "/zones/$1/dns_records" "$(jq -cn --arg h "$2" --arg t "$3.cfargotunnel.com" --arg c "$4" \
    '{type: "CNAME", name: $h, content: $t, proxied: true, ttl: 1, comment: $c}')") || return 1
  jq -r '.id' <<<"$r"
}
