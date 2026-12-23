cd app && bun install --frozen-lockfile >/dev/null && bun run build >/dev/null || exit 1
echo "results:"; grep -rhoE '.{20}a year with inflation' .next/static | sort -u; echo "month:"; grep -rhoE ".{25}per month, in today" .next/static | sort -u; echo "links:"; grep -rhoE '"Visit ".{0,40}' .next/static .next/server/app 2>/dev/null | sort -u | head
