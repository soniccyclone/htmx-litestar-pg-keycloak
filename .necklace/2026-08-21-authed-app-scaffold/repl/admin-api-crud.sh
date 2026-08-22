#!/bin/bash
# Probe: can a service account with least-privilege realm-management roles
# perform every user-management operation an admin console needs?
# Disproof = any 403.
KC=http://localhost:18080; REALM=appdev
SECRET=$(cat "$1")
SAT=$(curl -s -X POST "$KC/realms/$REALM/protocol/openid-connect/token" \
  -d "grant_type=client_credentials&client_id=webapp&client_secret=$SECRET" \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
A="Authorization: Bearer $SAT"
code(){ curl -s -o /tmp/body.$$ -w '%{http_code}' -H "$A" -H 'Content-Type: application/json' "$@"; }
r(){ printf '%-34s %s\n' "$1" "$2"; }

r "service-account token" "${#SAT} chars"
r "list users (paged)"      "$(code "$KC/admin/realms/$REALM/users?first=0&max=10")  -> $(python3 -c 'import json;print(len(json.load(open("/tmp/body.'$$'"))),"users")' 2>/dev/null)"
r "count users"             "$(code "$KC/admin/realms/$REALM/users/count")  -> $(cat /tmp/body.$$)"
r "search users q=ali"      "$(code "$KC/admin/realms/$REALM/users?search=ali")  -> $(python3 -c 'import json;print([u["username"] for u in json.load(open("/tmp/body.'$$'"))])' 2>/dev/null)"
r "create user carol"       "$(code -X POST "$KC/admin/realms/$REALM/users" -d '{"username":"carol","enabled":true,"email":"carol@example.test","firstName":"Carol","lastName":"Probe"}')"
CAROL=$(curl -s -H "$A" "$KC/admin/realms/$REALM/users?username=carol" | python3 -c 'import sys,json;print(json.load(sys.stdin)[0]["id"])')
r "  carol id" "$CAROL"
r "update user (lastName)"  "$(code -X PUT "$KC/admin/realms/$REALM/users/$CAROL" -d '{"lastName":"Renamed"}')"
r "disable user"            "$(code -X PUT "$KC/admin/realms/$REALM/users/$CAROL" -d '{"enabled":false}')"
r "enable user"             "$(code -X PUT "$KC/admin/realms/$REALM/users/$CAROL" -d '{"enabled":true}')"
r "reset password"          "$(code -X PUT "$KC/admin/realms/$REALM/users/$CAROL/reset-password" -d '{"type":"password","value":"newpass123","temporary":true}')"
r "send required-action"    "$(code -X PUT "$KC/admin/realms/$REALM/users/$CAROL" -d '{"requiredActions":["UPDATE_PASSWORD"]}')"
r "list realm roles"        "$(code "$KC/admin/realms/$REALM/roles")"
ROLE=$(curl -s -H "$A" "$KC/admin/realms/$REALM/roles/app-admin")
r "assign app-admin"        "$(code -X POST "$KC/admin/realms/$REALM/users/$CAROL/role-mappings/realm" -d "[$ROLE]")"
r "read role mappings"      "$(code "$KC/admin/realms/$REALM/users/$CAROL/role-mappings")  -> $(python3 -c 'import json;d=json.load(open("/tmp/body.'$$'"));print([r["name"] for r in d.get("realmMappings",[])])' 2>/dev/null)"
r "remove app-admin"        "$(code -X DELETE "$KC/admin/realms/$REALM/users/$CAROL/role-mappings/realm" -d "[$ROLE]")"
r "list user sessions"      "$(code "$KC/admin/realms/$REALM/users/$CAROL/sessions")"
r "logout user"             "$(code -X POST "$KC/admin/realms/$REALM/users/$CAROL/logout")"
r "delete user"             "$(code -X DELETE "$KC/admin/realms/$REALM/users/$CAROL")"
echo "--- negative controls (should FAIL, proving least-privilege) ---"
r "create client (expect 403)" "$(code -X POST "$KC/admin/realms/$REALM/clients" -d '{"clientId":"sneaky"}')"
r "read realm cfg (expect 403?)" "$(code "$KC/admin/realms/$REALM")"
rm -f /tmp/body.$$
