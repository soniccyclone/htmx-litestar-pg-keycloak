#!/bin/bash
# Probe: full OIDC authorization-code flow against real Keycloak, as the app will do it.
# Answers: does it work, and WHERE does the app-admin role appear in the tokens?
KC=http://localhost:18080; REALM=appdev; SECRET=$(cat "$1"); USER=${2:-alice}
CJ=$(mktemp); RD="http://localhost:8000/auth/callback"
AUTH="$KC/realms/$REALM/protocol/openid-connect/auth?client_id=webapp&redirect_uri=$(python3 -c "import urllib.parse;print(urllib.parse.quote('$RD',safe=''))")&response_type=code&scope=openid+profile+email&state=probe123"

# 1. GET login page, extract the form action
FORM=$(curl -s -c "$CJ" "$AUTH" | grep -oE 'action="[^"]+"' | head -1 | sed 's/action="//;s/"$//' | python3 -c 'import sys,html;print(html.unescape(sys.stdin.read().strip()))')
echo "login form action: ${FORM:0:80}..."

# 2. POST credentials, capture the redirect carrying ?code=
LOC=$(curl -s -b "$CJ" -c "$CJ" -o /dev/null -D- -X POST "$FORM" \
  --data-urlencode "username=$USER" --data-urlencode "password=devpassword" \
  | grep -i '^location:' | sed 's/^[Ll]ocation: //' | tr -d '\r')
echo "callback redirect: ${LOC:0:70}..."
CODE=$(python3 -c "import urllib.parse,sys;print(urllib.parse.parse_qs(urllib.parse.urlparse('$LOC').query).get('code',[''])[0])")
echo "code: ${CODE:0:24}... (${#CODE} chars)"
[ -z "$CODE" ] && { echo "NO CODE -- flow failed"; rm -f "$CJ"; exit 1; }

# 3. Exchange code for tokens (confidential client -> client_secret)
TOKENS=$(curl -s -X POST "$KC/realms/$REALM/protocol/openid-connect/token" \
  -d "grant_type=authorization_code&client_id=webapp&client_secret=$SECRET&code=$CODE" \
  --data-urlencode "redirect_uri=$RD")
echo "$TOKENS" > /tmp/tokens.json
python3 - <<'PY'
import json,base64
def dec(t):
    p=t.split('.')[1]; p+='='*(-len(p)%4)
    return json.loads(base64.urlsafe_b64decode(p))
d=json.load(open('/tmp/tokens.json'))
if 'error' in d: print("TOKEN ERROR:",d); raise SystemExit(1)
print("token response keys:", sorted(d.keys()))
print("expires_in:", d.get('expires_in'), "| refresh_expires_in:", d.get('refresh_expires_in'))
for name in ('access_token','id_token'):
    c=dec(d[name])
    print(f"\n--- {name} ---")
    print("  sub:", c.get('sub'))
    print("  preferred_username:", c.get('preferred_username'), "| email:", c.get('email'))
    print("  realm_access.roles:", c.get('realm_access',{}).get('roles'))
    print("  resource_access:", list(c.get('resource_access',{}).keys()))
    print("  aud:", c.get('aud'), "| azp:", c.get('azp'))
    print("  typ:", c.get('typ'))
PY
rm -f "$CJ"
