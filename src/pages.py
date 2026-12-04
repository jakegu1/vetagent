"""pages.py -- the reference pages a search engine or a model can cite, one question each.

Why these exist: GEO baseline 2026-09-15 (bench/geo/) found vetagent.dev in none of fifteen
search result lists and `site:vetagent.dev` empty. Crawlers were reaching the site -- the zone
logs show Googlebot, bingbot, OAI-SearchBot, ClaudeBot and GPTBot receiving 200 -- but it was one
landing page, so there was nothing that answered a specific question an agent developer asks.

Every accuracy figure on these pages is written by `python bench/publish_numbers.py --write` and
checked by tests/test_published_numbers.py, like every other surface. The oracle that labels the
benchmark is not named here: src/ must never contain its name (DECISIONS B2).
"""

import json
from html import escape

import assessment_ui
from mcp_server import TOOLS


_BRAND_HEAD = """<link rel="icon" href="/favicon.ico" sizes="16x16 32x32 48x48">
<link rel="icon" type="image/svg+xml" href="/favicon.svg" sizes="any">
<link rel="apple-touch-icon" href="/apple-touch-icon.png" sizes="180x180">
<link rel="manifest" href="/site.webmanifest">
<link rel="stylesheet" href="/brand/tokens.css">
<meta name="color-scheme" content="light dark">
<meta property="og:image:alt" content="VetAgent logo">
<meta name="twitter:image:alt" content="VetAgent logo">"""

_BRAND_LINK = """<a class="va-brand" href="/"><picture>
<source media="(prefers-color-scheme: dark)" srcset="/brand/lockup-on-dark.svg">
<img src="/brand/lockup-on-light.svg" alt="VetAgent" width="147" height="36">
</picture></a>"""

_BRAND_CSS = """
 :root{color-scheme:light dark;--bg:var(--va-bg);--panel:var(--va-panel);--panel-2:var(--va-panel-soft);
   --line:var(--va-line);--txt:var(--va-text);--dim:var(--va-muted);
   --accent:var(--va-link);
   --ok:var(--va-risk-low);--warn:var(--va-risk-medium);--crit:var(--va-risk-high)}
 .va-brand{display:inline-flex;align-items:center;padding:9px;text-decoration:none;vertical-align:middle}
 .va-brand picture,.va-brand img{display:block}
 .va-brand img{width:147px;height:auto}
 footer .va-brand img{width:122px}
 h1,h2,h3{font-family:var(--va-font-display)}
 :focus-visible{outline:2px solid var(--va-focus);outline-offset:3px}
 @media (max-width:40rem){table{display:block;max-width:100%;overflow-x:auto}}
"""


def render_landing(template, client):
    template = (template.replace("<!-- BRAND_HEAD -->", _BRAND_HEAD)
                .replace("/* BRAND_CSS */", _BRAND_CSS)
                .replace("<!-- BRAND_LINK -->", _BRAND_LINK))
    return assessment_ui.render_landing(template, client)


_CSS = _BRAND_CSS + """
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--txt);line-height:1.7;
   font-family:var(--va-font-body)}
 main{max-width:46rem;margin:0 auto;padding:2.5rem 1.25rem 4rem}
 nav{display:flex;align-items:center;flex-wrap:wrap;gap:.25rem 1rem;font-size:.9rem;color:var(--dim);margin-bottom:2rem}
 nav a{color:var(--dim)}
 h1{font-size:1.9rem;line-height:1.3;margin:0 0 .6rem;text-wrap:balance}
 h2{font-size:1.15rem;margin:2.2rem 0 .6rem}
 .lede,.sub{color:var(--dim);font-size:1.05rem;margin:0 0 1.5rem}
 a{color:var(--accent)}
 code{background:var(--panel);padding:.1rem .35rem;border-radius:4px;font-size:.92em}
 pre{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:1rem;
   overflow-x:auto;font-size:.88rem;line-height:1.55}
 pre code{background:none;padding:0}
 table{border-collapse:collapse;font-size:.95rem;margin:.5rem 0 1rem}
 th,td{border-bottom:1px solid var(--line);padding:.5rem .4rem;text-align:left;vertical-align:top}
 th{color:var(--dim);font-weight:600}
 td.num{font-variant-numeric:tabular-nums;white-space:nowrap}
 footer{margin-top:3rem;padding-top:1rem;border-top:1px solid var(--line);color:var(--dim);
   font-size:.9rem}
"""

_NAV = ('<nav aria-label="Primary">' + _BRAND_LINK + '<a href="/api">API</a><a href="/unknown">unknown</a>'
        '<a href="/method">Method</a><a href="/honeypot-check">Honeypot checker</a>'
        '<a href="/about">About</a>'
        '<a href="https://github.com/jakegu1/vetagent">GitHub</a></nav>')


def render_page(path, title, description, body, jsonld=None, extra_css=""):
    url = "https://vetagent.dev%s" % path
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
%(brand_head)s
<title>%(title)s</title>
<meta name="description" content="%(description)s">
<link rel="canonical" href="%(url)s">
<meta property="og:type" content="article">
<meta property="og:site_name" content="VetAgent">
<meta property="og:title" content="%(title)s">
<meta property="og:description" content="%(description)s">
<meta property="og:url" content="%(url)s">
<meta property="og:image" content="https://vetagent.dev/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="%(title)s">
<meta name="twitter:description" content="%(description)s">
<meta name="twitter:image" content="https://vetagent.dev/og.png">
%(structured_data)s
<style>%(css)s</style>
</head>
<body><main>
%(nav)s
%(body)s
<footer>%(brand_link)s <br>Free, no key, MIT &middot;
<a href="https://vetagent.dev/mcp">MCP endpoint</a> &middot; <a href="/privacy">privacy</a> &middot;
<a href="/terms">terms</a> &middot; <a href="/llms.txt">llms.txt</a>. Reports observable on-chain
risk; not investment advice.</footer>
</main></body></html>
""" % {"title": title, "description": description, "url": url,
       "structured_data": '<script type="application/ld+json">%s</script>' % jsonld if jsonld else "",
       "brand_head": _BRAND_HEAD, "brand_link": _BRAND_LINK,
       "css": _CSS + extra_css, "nav": _NAV, "body": body}


# ------------------------------------------------------------------ /api

_API_BODY = """
<h1>Honeypot and rug-pull check API for AI agents</h1>
<p class="lede">One call before your agent buys a token: liquidity depth, pair age and
same-ticker impersonation on all eight chains, a sell simulation and the taxes on Ethereum, BSC
and Base, rolled into <code>low</code>, <code>medium</code>, <code>high</code> or
<code>unknown</code> with every signal behind it. Remote MCP server and plain
HTTP. Free, no account, no API key.</p>

<h2>Connect over MCP</h2>
<p>Streamable HTTP at <code>https://vetagent.dev/mcp</code>.</p>
<h3>Claude Code</h3>
<pre><code>claude mcp add --transport http vetagent https://vetagent.dev/mcp</code></pre>
<h3>Claude Desktop</h3>
<p>Open <strong>Customize → Connectors</strong>, choose <strong>Add custom connector</strong>,
and enter <code>https://vetagent.dev/mcp</code>. Choose <strong>No sign in</strong> if asked.
Enable the connector in your conversation. Organization-managed workspaces may need an owner
to add it first. <a href="https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp">Claude's remote connector guide</a>.</p>
<h3>Cursor</h3>
<p>Add this to your project's <code>.cursor/mcp.json</code>, merging with existing servers:</p>
<pre><code>{
  "mcpServers": {
    "vetagent": { "url": "https://vetagent.dev/mcp" }
  }
}</code></pre>
<p>Three tools: <code>assess_token_risk</code> (the verdict), <code>get_token_liquidity</code>
(price and depth only) and <code>find_new_hot_pools</code> (discovery, never an endorsement).
See <a href="/tools/find-new-hot-pools">how to shortlist trending pools and check a token on the same network</a>.</p>

<h3 id="python-mcp">Python</h3>
<p>Install the official MCP SDK in your Python 3.10+ client environment.</p>
<pre><code>python -m pip install "mcp&gt;=2.3,&lt;3"</code></pre>
<p>Save as <code>vetagent_first_use.py</code> and run
<code>python vetagent_first_use.py</code>. It lists the tools and reads an Ethereum WETH
liquidity snapshot without a wallet or transaction.</p>
<pre><code class="language-python">import asyncio
from mcp import Client


async def main():
    async with Client("https://vetagent.dev/mcp") as client:
        tools = await client.list_tools()
        print([tool.name for tool in tools.tools])
        result = await client.call_tool("get_token_liquidity", {
            "address": "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
            "chain_hint": "ethereum",
        })
    if result.is_error:
        raise RuntimeError(result.content)
    print(result.structured_content)


asyncio.run(main())</code></pre>
<p>Connection and MCP protocol failures raise an SDK exception. A tool error sets
<code>is_error</code>. In a returned snapshot, check <code>status</code> before using
<code>liquidity_usd</code>. <code>unavailable</code> indicates an upstream failure and
<code>unpriced</code> indicates unknown depth. An identified single-pool
<code>drained</code> snapshot can be used in a same-pool recheck when the provider
reports zero. When present, <code>network_selection</code> reports the requested and
returned network and what the extra lookup found.</p>
<p>To compare markets in the same lookup, set <code>include_other_markets</code> to
<code>true</code> in MCP or add <code>include_other_markets=true</code> to
<code>GET /liquidity/{address}</code>. When available, <code>market_comparison</code>
lists the current market and up to two alternatives from the same returned network
and provider. The estimates describe individual markets.</p>
<p>Recheck a specific listed market by passing <code>market_ref</code> with its
<code>chain</code>, <code>source</code> and full <code>pool_id</code> or
<code>market_id</code>. Include the reported <code>dex</code> for a venue check, and
always for a composite market ID. For REST, use the network parameter with
<code>market_source</code>, <code>pool_id</code> or <code>market_id</code>, and
<code>market_dex</code> as applicable. An exact recheck uses the named provider's
existing listings. Check <code>market_selection</code> for a match, an unavailable
provider, or a market that could not be verified in the listing.</p>
<p>For a DEX Screener link with an EVM pool address, a 32-byte EVM pool ID or a
Solana pool ID on a supported network, paste the link on the homepage or pass it as
<code>address</code> to MCP <code>get_token_liquidity</code>. VetAgent looks up
that pool directly. The result identifies both tokens and reports buys and sells
from the base token's perspective. If DEX Screener rate-limits the lookup, a
current reading may be unavailable. Use <code>market_ref</code> for composite
Curve and Balancer market IDs.</p>
<p>To include balances at known addresses, set <code>include_known_address_balances</code>
to <code>true</code> in <code>get_token_liquidity</code>, or add
<code>include_known_address_balances=true</code> to <code>GET /liquidity/{address}</code>.
On Ethereum, BSC and Base, <code>known_address_balances</code> reports the selected
pool and canonical zero and dead address balances as shares of supply at one rechecked
block. Exact raw values are decimal strings. A missing or unverified address has its
own reason. The addresses reveal neither ownership nor lock or burn status.</p>

<h3>Plain HTTP</h3>
<pre><code># the address in the body, which keeps it out of URLs and logs along the way
curl -X POST https://vetagent.dev/assess \\
  -H 'content-type: application/json' \\
  -d '{"address": "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913", "chain_hint": "base"}'

# convenient, but the address travels in the URL
curl "https://vetagent.dev/assess/0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913?chain_hint=base"</code></pre>

<h2>What comes back</h2>
<p><code>chain_hint</code> is a network preference. When only other networks appear in the
initial market listing, an assessment checks the preferred network first.
<code>network_selection</code> and the recommendation identify any returned assessment
from another network. <code>evidence.chain_searched</code> can name the search scope
even when no market was observed.</p>
<p>A shortened example for USDC on Base (evidence trimmed):</p>
<pre><code>{
  "risk_level": "low",
  "risk_score": 0,
  "confidence": "high",
  "driver": null,
  "signals": [
    {"severity": "ok", "name": "Liquidity is adequate", "category": "liquidity"},
    {"severity": "ok", "name": "Simulation completed", "category": "honeypot"}
  ],
  "recommendation": "Low risk. Honeypot.is reports a completed simulation in the displayed pool. ...",
  "checked_at": "2026-09-15T05:17:23Z",
  "evidence_max_age_seconds": 0
}</code></pre>
<table>
<tr><th>Field</th><th>How an agent should read it</th></tr>
<tr><td><code>risk_level</code></td><td><code>low</code> means no fatal signal in the checks that
ran. Read the recommendation for the source and pool of any sell observation.
A simulation does not establish execution for a particular wallet or amount. <code>medium</code>:
real signals, none fatal; surface them. <code>high</code>: do not proceed unreviewed.
<code>unknown</code>: a critical check could not run &mdash; <a href="/unknown">never a green
light</a>.</td></tr>
<tr><td><code>driver</code></td><td>The one signal that decided the verdict, by name and
category. <code>null</code> when nothing above <code>ok</code> fired.</td></tr>
<tr><td><code>evidence.best_pair.pool_id</code></td><td>The complete ID of the final market shown
in the assessment, when the provider establishes its identity on a supported chain. Both
response modes include it when available.</td></tr>
<tr><td><code>confidence</code></td><td>How complete the input data was, not how safe the token
is. An answer using stale fallback after an upstream failure is at most <code>medium</code>.
Fresh cache reuse alone does not lower confidence.</td></tr>
<tr><td><code>unknown_kind</code>, <code>next_action</code></td><td>Only on
<code>unknown</code>: whether to retry (our upstream failed) or abstain (a fact about the token,
or a chain we do not cover). An answer can hold both, and then it says both and retries for the
half that is ours.</td></tr>
<tr><td><code>checked_at</code>, <code>evidence_max_age_seconds</code></td><td>When the answer was
made, and a request-level upper bound on local cache residence observed when JSON is returned
from cache and usable cached bytecode is reused during the request. JSON later rejected or
replaced still counts; this is not the
precise age of only the finally adopted evidence. Positive fractions round up to seconds;
negative clock skew counts as zero. Bytecode may use a longer cache TTL. Zero does not prove
that upstream observations are live, and this is not every market field's age or proof of
current executability.</td></tr>
</table>

<h2>What it checks, and where</h2>
<table>
<tr><th>Check</th><th>Chains</th></tr>
<tr><td>Buy/sell simulation (honeypot), buy/sell/transfer tax</td><td>Ethereum, BSC, Base</td></tr>
<tr><td>Mint and freeze authority; the Token-2022 extension block &mdash; non-transferable, frozen-by-default, transfer fee (with its cap), permanent delegate, transfer hook, pausable, close authority, scaled balances, interest-bearing balances &mdash; with every other extension the report carries named in the answer beside the reason it is not scored. No sell test. On Solana, holder concentration is reported only when RugCheck supplies a holder list; missing lists remain a coverage gap. Identified liquidity-pool accounts are excluded when matching identities are available; otherwise the reported share may include pools. This check is unavailable on EVM.</td><td>Solana</td></tr>
<tr><td>Liquidity depth &mdash; counted only for reserves held in independently priced assets,
so a pool priced in its creator's own token cannot buy a <code>low</code></td><td>Ethereum, BSC,
Base, Arbitrum, Optimism, Polygon, Avalanche, Solana; elsewhere the depth a pool states is used
as stated</td></tr>
<tr><td>Pair age, 24h turnover across the token's pools</td><td>Every chain</td></tr>
<tr><td>Same-ticker impersonation, within one chain</td><td>Every chain</td></tr>
<tr><td>Owner powers in the bytecode (blacklist, tax change, pause, mint) &mdash; disclosed,
never scored</td><td>Ethereum, BSC, Base</td></tr>
</table>
<p>On a chain the sell simulator does not cover, the answer says so and comes back
<code>unknown</code> rather than pretending the check ran. Pass <code>chain_hint</code>
(<code>ethereum</code>, <code>bsc</code>, <code>base</code>, <code>arbitrum</code>,
<code>polygon</code>, <code>optimism</code>, <code>avalanche</code>, <code>solana</code>): the same
address can exist on several chains, and without a hint an answer covers the one holding the most
depth and names it.</p>

<h2>Limits</h2>
<p>About 60 tool calls a minute per caller, then HTTP 429 with <code>Retry-After</code>. At most 10
messages in one JSON-RPC batch. The token address you look up is not logged. How accurate it is,
including the numbers that make it look worst, is on <a href="/method">the method page</a>.</p>
"""

_API_JSONLD = """{"@context":"https://schema.org","@type":"TechArticle",
"headline":"Honeypot and rug-pull check API for AI agents",
"description":"How to call VetAgent over MCP or HTTP before an AI agent buys a token, what the answer contains, and what each field means.",
"url":"https://vetagent.dev/api","image":"https://vetagent.dev/og.png",
"author":{"@type":"Organization","name":"VetAgent","url":"https://vetagent.dev/"},
"about":{"@type":"SoftwareApplication","name":"VetAgent","applicationCategory":"DeveloperApplication","url":"https://vetagent.dev/"}}"""

API_HTML = render_page(
    "/api", "Honeypot and rug-pull check API for AI agents (MCP and HTTP) - VetAgent",
    "Check a crypto token for honeypots, taxes, thin liquidity and impersonation before an AI "
    "agent buys it. Remote MCP server and HTTP API, free, no key. Request, response and fields.",
    _API_BODY, _API_JSONLD)


# ------------------------------------------------------------------ /unknown

_UNKNOWN_BODY = """
<h1>What <code>unknown</code> means, and what your agent should do with it</h1>
<p class="lede"><code>unknown</code> means a check the verdict depends on could not be completed.
It is not a low-risk result, and an agent must never trade on it. It is also not an error: it is
the product refusing to guess.</p>

<h2>Why a risk check says "I don't know"</h2>
<p>Two checks are critical: whether the token has a market you can exit into (liquidity), and
whether it can be sold (sellability). If either could not be read, the answer is
<code>unknown</code> &mdash; never <code>low</code> or <code>medium</code>, however clean the rest
looks. A safety check that answers optimistically when it is broken is worse than no check.</p>

<h2>Retry or abstain: read <code>unknown_kind</code></h2>
<table>
<tr><th><code>unknown_kind</code></th><th>What happened</th><th><code>next_action</code></th></tr>
<tr><td><code>infrastructure</code></td><td>Our upstream data sources did not answer &mdash; usually
rate limits. The token may be fine.</td><td><code>retry</code>, once, after
<code>retry_after_seconds</code></td></tr>
<tr><td><code>coverage</code></td><td>The check could not be run for this token, and a retry
will not change that. Either the token cannot be checked &mdash; no trading pair, no simulator
record, a sell simulation that reverted, no pool priced in an asset whose value can be verified
&mdash; or this tool does not cover the chain, which is our gap and says nothing about the
token: no sell simulator covers Solana. The recommendation names which.</td><td><code>abstain</code> &mdash; retrying will not change it</td></tr>
<tr><td><code>mixed</code></td><td>An upstream of ours failed, and something else is missing beside
it: a chain we do not cover, or a fact about the token. The rest of the answer was worked out without
what the outage hid &mdash; which chain the token is on, which pool to test &mdash; so the retry can
change any of it, in either direction. The recommendation says which halves are in
play.</td><td><code>retry</code>, once, after <code>retry_after_seconds</code></td></tr>
</table>
<p>Retry at most once. An agent that retries every <code>unknown</code> until it gets an answer
has turned "we could not check" into "we checked", which is exactly the mistake the verdict exists
to prevent.</p>

<h2>Reading the reason</h2>
<p><code>evidence.data_gaps</code> says which check was missing and why, in the upstreams' own
terms:</p>
<pre><code>"data_gaps": [
  {"dimension": "liquidity", "source": "dexscreener+geckoterminal",
   "reason": "upstream request failed (dexscreener 429, coingecko 400, geckoterminal 429)"},
  {"dimension": "sellability", "source": "rugcheck",
   "reason": "our coverage gap: the sell simulator does not cover solana"}
]</code></pre>
<p>Every reason opens with one of exactly three phrases, and that phrase is the whole of what
your agent needs to decide what to do next. The detail after it is for a human reading the log.</p>
<table>
<tr><th>Reason begins with</th><th>Means</th><th>Worth retrying?</th></tr>
<tr><td><code>upstream request failed</code></td><td>Ours, and temporary: a source did not answer.
The parentheses say what each one returned.</td><td>Yes, once</td></tr>
<tr><td><code>our coverage gap</code></td><td>Ours, not the token's, and it takes three shapes: we
do not run this check here, or the one source that carries it has nothing for this mint, or what it
sent is not yet usable. No sell simulator covers Solana, and honeypot.is covers only Ethereum, BSC
and Base &mdash; on any other chain the sell test is a gap of ours and says nothing about the token.
The detail after the prefix says which shape, and names an expiry when there is one.</td><td>No &mdash;
not on any retry you would make</td></tr>
<tr><td><code>about the token</code></td><td>What came back does not contain it. A finding, or the
absence of one.</td><td>No</td></tr>
</table>
<p>Some details you will see after those prefixes:</p>
<table>
<tr><th>Reason</th><th>Means</th></tr>
<tr><td><code>about the token: the sell simulator has no record of this token</code></td><td>The
simulator has never seen it.</td></tr>
<tr><td><code>about the token: simulation failed: &hellip;</code></td><td>The simulator ran and the
trade reverted, often on a router it cannot drive. Unverified, not dangerous.</td></tr>
<tr><td><code>about the token: no pool's depth is priced in an asset we can verify</code></td><td>Pools
exist, but every one is priced in a token whose value no independent market sets &mdash; so the depth
it claims cannot be checked.</td></tr>
<tr><td><code>upstream request failed: no distinct-seller count</code></td><td>The simulator calls
it a honeypot while sells are completing, and the number of distinct sellers &mdash; which tells
real exits from one wallet trading with itself &mdash; could not be read.</td></tr>
</table>
<p>Before 2026-09-20 only the first two prefixes existed and everything else was bare, which meant
"a fact about the token" was whatever was left over. A gap that forgot its prefix changed meaning
silently: a transfer fee we could not read was published as an upstream outage, and a real outage on
Solana was published as a permanent coverage gap telling callers not to retry. The third prefix
exists so that no reason can mean something by default.</p>

<h2>When the absence is the answer</h2>
<p>On a chain we know we searched, no pair, drained pools, or pools with neither a stated depth
nor observed sells can support the signal "Nothing about this token can be verified" when no
simulator can trade the token and the gaps are about the token. That finding is <code>high</code>.
Pools listed with sells in the last day, whose depth no source states, are not an absence.
Such a token keeps its critical liquidity gap and comes back <code>unknown</code> unless a
separate finding requires <code>high</code>. Buys alone do not count as sells. The rule never
applies to our own outage.</p>

<h2>How often</h2>
<p>The benchmark's rate is on <a href="/method">the method page</a>. Production refuses more often
than the benchmark, because the benchmark replays cached data and cannot see live rate limits; a
daily reading of the live rate is in
<a href="https://github.com/jakegu1/vetagent/blob/master/docs/SCORECARD.md">the scorecard</a>.</p>
"""

_UNKNOWN_JSONLD = """{"@context":"https://schema.org","@type":"FAQPage","url":"https://vetagent.dev/unknown",
"mainEntity":[
{"@type":"Question","name":"What does a risk_level of unknown mean in VetAgent?","acceptedAnswer":{"@type":"Answer","text":"A critical check - liquidity or sellability - could not be completed. It is not a low-risk result and must never be used to justify a trade."}},
{"@type":"Question","name":"Should an AI agent retry an unknown answer?","acceptedAnswer":{"@type":"Answer","text":"Only when next_action is retry, which is exactly when an upstream of ours failed - unknown_kind infrastructure or mixed - and only once, after retry_after_seconds. A coverage unknown will not change on retry: abstain. A mixed unknown is that failure beside something else missing, and the rest of the answer was worked out without what the outage hid, so the retry can change any of it, in either direction."}},
{"@type":"Question","name":"Where does VetAgent say why an answer is unknown?","acceptedAnswer":{"@type":"Answer","text":"evidence.data_gaps lists each missing check with its reason. Every reason begins with one of three phrases: 'upstream request failed' (ours and temporary - retry once), 'our coverage gap' (ours not the token's - no retry you would make closes it, and the detail names an expiry when there is one) or 'about the token' (what came back does not contain it - do not retry)."}}]}"""

UNKNOWN_HTML = render_page(
    "/unknown", "What 'unknown' means in a token risk check, and what an AI agent should do - VetAgent",
    "unknown means a critical check could not run. It is never a green light. How to tell a retry "
    "from an abstain with unknown_kind and next_action, and how to read data_gaps.",
    _UNKNOWN_BODY, _UNKNOWN_JSONLD)


# ------------------------------------------------------------------ /method

_METHOD_BODY = """
<h1>How VetAgent measures its own accuracy</h1>
<p class="lede">The numbers that make it look good and the ones that make it look bad, the dataset
behind both, and the harness that reproduces them. Measured on 576 tokens across Ethereum, BSC and
Base.</p>

<h2>The numbers</h2>
<table>
<tr><th>Measure</th><th>Result</th></tr>
<tr><td>Healthy tokens rated high (false positives)</td><td class="num">1.9% (3 of 162)</td></tr>
<tr><td>Liquid healthy tokens rated medium or high (false blocks)</td><td class="num">13.0% (20 of 154)</td></tr>
<tr><td>Answers returned as unknown</td><td class="num">20.7% (119 of 576)</td></tr>
<tr><td>Confirmed-dead tokens not rated low</td><td class="num">86.7% (26 of 30)</td></tr>
<tr><td>Confirmed-dead tokens rated high</td><td class="num">10.0% (3 of 30)</td></tr>
<tr><td>Adversarial contracts rated high</td><td class="num">58.8% (10 of 17)</td></tr>
<tr><td>Oracle-tagged centralised tokens rated high</td><td class="num">21.2% (38 of 179)</td></tr>
</table>

<h2>Read the unflattering rows first</h2>
<p><strong>20 of 154 liquid, healthy tokens are refused.</strong> The false-positive row counts
only <code>high</code>, but an agent treats <code>medium</code> as do-not-trade too; the false-block
row counts it that way, on tokens that are alive or merely centralised and hold $100,000 or more.</p>
<p><strong>Much of the dead-token recall is detecting an empty pool.</strong> Keep only the contract
signals and dead tokens not rated low falls to 20.0%; adversarial contracts rated high falls to
17.6%. The adversarial cohort is 17 tokens and 15 of them hold under a dollar, so it is too small
and too drained to support a discrimination claim yet.</p>
<p><strong>The benchmark replays cached market data.</strong> It measures the engine under ideal
upstreams. Live answers are <code>unknown</code> more often, because free data sources rate-limit
the shared network the service runs on; the live figure is read daily into
<a href="https://github.com/jakegu1/vetagent/blob/master/docs/SCORECARD.md">the scorecard</a>.</p>
<p><strong>The owner-power scan is incomplete.</strong> On contracts its selector list has never
seen it finds 50.0% of the owner powers an independent oracle asserts, which is why those powers
are disclosed and never scored.</p>

<h2>By the depth of the pool</h2>
<p>Every row above mixes deep markets with pools holding cents. Split by the depth of the pool
the engine judged -- its own pick, so a token whose real market it missed lands in a shallower
row than it should. <em>High on contract signals only</em> is the verdict with the liquidity, pool
age, lifecycle and impersonation signals removed, beside each count so the depth checks cannot
flatter a row.</p>
<table>
<tr><th>Oracle-tagged centralised tokens, pool depth</th><th>Tokens</th><th>High</th><th>Medium</th><th>Unknown</th><th>High on contract signals only</th></tr>
<tr><td>No depth figure</td><td class="num">6</td><td class="num">2</td><td class="num">0</td><td class="num">4</td><td class="num">2</td></tr>
<tr><td>Every pool reports $0</td><td class="num">15</td><td class="num">15</td><td class="num">0</td><td class="num">0</td><td class="num">0</td></tr>
<tr><td>Under $1</td><td class="num">40</td><td class="num">16</td><td class="num">23</td><td class="num">1</td><td class="num">1</td></tr>
<tr><td>$1 to $1,000</td><td class="num">15</td><td class="num">1</td><td class="num">10</td><td class="num">4</td><td class="num">1</td></tr>
<tr><td>$1,000 to $100,000</td><td class="num">37</td><td class="num">3</td><td class="num">25</td><td class="num">5</td><td class="num">2</td></tr>
<tr><td>$100,000 or more</td><td class="num">66</td><td class="num">1</td><td class="num">13</td><td class="num">8</td><td class="num">1</td></tr>
</table>
<p>So most of the 21.2% centralised row is empty pools: 31 of its 38 highs are on pools reporting
$0 or under a dollar, and 30 of those 31 are not high on contract signals only; 2 more have no depth
figure at all. USDT and WBTC themselves are rated low (4 of 4 benchmark rows).</p>
<p>Across the 246 benchmark tokens holding $100,000 or more -- the 154 in the false-block row plus 92
others -- 159 are low, 49 unknown and 38 medium or high. On contract signals only it is 179 low, 49 unknown
and 18 medium or high: the 20 that move to low all have a pool-age or lifecycle flag as their driver
(20 of 20), and 14 of the 38 medium-or-high answers are honeypot verdicts, which contract signals keep.
These are the benchmark's tokens, not the tokens callers ask about, and live answers are
<code>unknown</code> more often; the live rate is read daily into
<a href="https://github.com/jakegu1/vetagent/blob/master/docs/SCORECARD.md">the scorecard</a>.</p>

<h2>Where the labels come from</h2>
<p>Two label families, from sources the engine never reads: an outcome label (a token is
<em>dead</em> or <em>alive</em>) from daily price and volume history, and a contract-security label
(<em>unsafe</em>, <em>safe</em>, <em>centralised</em>) from an independent oracle held out of the
product entirely. The benchmark asserts at runtime that the endpoints the engine calls and the
endpoints the labeller calls do not intersect, and exits non-zero if they do.</p>

<h2>What was attacked, and fixed</h2>
<p>On 2026-09-13 an adversarial audit tried to make the engine answer <code>low</code> for tokens it
should not. A pool priced in its creator's own token could claim any depth; a two-dollar pool made a
real token read as an impostor; and a check meant to stop wash-traded sells from overruling a
honeypot verdict never ran on the data source most tokens use. All three were fixed with tests that
failed first, and the table above is measured after the fixes.</p>

<h2>Reproduce it</h2>
<pre><code>git clone https://github.com/jakegu1/vetagent
cd vetagent
python bench/run_benchmark.py        # re-measures against live upstreams
python bench/publish_numbers.py      # fails if a published figure no longer matches</code></pre>
<p>Every figure on this page, the landing page and the README is generated from the benchmark
result and checked by the build. The full report, per token, is
<a href="https://github.com/jakegu1/vetagent/blob/master/bench/results.md">bench/results.md</a>.</p>
"""

_METHOD_JSONLD = """{"@context":"https://schema.org","@type":"TechArticle",
"headline":"How VetAgent measures its own accuracy",
"description":"False positives, false blocks, unknown rate and recall for a crypto token risk check, measured on 576 labelled tokens with a reproducible harness.",
"url":"https://vetagent.dev/method","image":"https://vetagent.dev/og.png",
"author":{"@type":"Organization","name":"VetAgent","url":"https://vetagent.dev/"},
"isBasedOn":"https://github.com/jakegu1/vetagent/blob/master/bench/results.md"}"""

METHOD_HTML = render_page(
    "/method", "How VetAgent measures its accuracy: false positives, false blocks, recall - VetAgent",
    "A token risk check that publishes its own error rates, including the unflattering ones: "
    "measured on 576 tokens with independent labels and a harness anyone can re-run.",
    _METHOD_BODY, _METHOD_JSONLD)


_CHECK_BODY = """
<h1>Token honeypot checker</h1>
<p class="lede">Check a token address for sell restrictions and liquidity. See which network
and pool the result covers, the evidence behind the risk level, and which checks are missing.</p>
<form id="check" autocomplete="off">
  <label for="addr">Token contract address</label>
  <input id="addr" placeholder="0x… or a Solana mint address" required
         spellcheck="false" autocapitalize="none" inputmode="text">
  <label for="chain">Network</label>
  <select id="chain">
    <option value="">Auto-detect</option>
    <option value="ethereum">Ethereum</option><option value="bsc">BSC</option>
    <option value="base">Base</option><option value="arbitrum">Arbitrum</option>
    <option value="optimism">Optimism</option><option value="polygon">Polygon</option>
    <option value="avalanche">Avalanche</option><option value="solana">Solana</option>
  </select>
  <button id="go" type="submit">Check token</button>
</form>
<div id="verdict" role="status" aria-live="polite"></div>
<noscript>Enable JavaScript to run a check here, or use the <a href="/api">HTTP API</a>.</noscript>
<h2>Can this token be sold?</h2>
<p>A token honeypot can allow purchases while blocking sales. On Ethereum, BSC and Base,
the checker reports available sell-simulation and tax evidence. Compare the simulation pool
with the displayed market before interpreting a result. Your wallet, route and trade size
can produce a different outcome.</p>
<p>On Arbitrum, Optimism, Polygon and Avalanche, the sell simulator has no coverage.
On Solana, VetAgent examines token authorities and available liquidity. These observations
cannot establish that a sale would succeed.</p>
<h2>Read the risk level</h2>
<p><strong>Low</strong>, <strong>medium</strong> and <strong>high</strong> describe the
observed signals for the returned network. <strong>Unknown</strong> means a critical check
is incomplete. Read the missing check and the suggested next step before acting.
See <a href="/unknown">how to interpret an incomplete assessment</a> and
<a href="/method">how VetAgent measures its accuracy</a>.</p>
<p>Building an integration? The <a href="/api">HTTP and MCP documentation</a> includes
request examples, response fields and limits.</p>
"""

_CHECK_CSS = """
 #check{display:grid;gap:.55rem;background:var(--panel);border:1px solid var(--line);
   border-radius:8px;padding:1.25rem}
 #check input,#check select,#check button{min-width:0;min-height:44px;
   padding:.65rem .8rem;border:1px solid var(--va-input-border);border-radius:5px;
   color:var(--txt);background:var(--bg);font:inherit}
 #check label{font-weight:600}
 #check button{margin-top:.5rem;background:var(--va-action-bg);color:var(--va-action-text);font-weight:700;cursor:pointer}
 #check button:disabled{opacity:.65;cursor:wait}
 #verdict{overflow-wrap:anywhere}
 #verdict.show{border-left:3px solid var(--va-line);padding:.75rem 1rem;margin:1.2rem 0}
 #verdict .vhead{display:flex;flex-wrap:wrap;gap:.7rem;align-items:baseline;margin:.6rem 0}
 #verdict .vlevel{font-weight:700;text-transform:uppercase}
 #verdict .sig,#verdict .rec,#verdict details{margin:.65rem 0}
 #verdict .request-scope,#verdict .vmeta{color:var(--dim)}
 #verdict pre{white-space:pre-wrap;overflow-wrap:anywhere}
"""

_CHECK_INIT = """
<script>
(function () {
  var input = document.getElementById('addr');
  var btn = document.getElementById('go');
  var out = document.getElementById('verdict');
  var network = document.getElementById('chain');
  var latestRequest = 0;
  function selectedNetwork() { return network.value; }
  input.addEventListener('input', invalidateAssessmentInput);
  network.addEventListener('change', invalidateAssessmentInput);
  document.getElementById('check').addEventListener('submit', function (event) {
    event.preventDefault();
    run();
  });
"""

CHECK_HTML = render_page(
    "/honeypot-check", "Free token honeypot checker | VetAgent",
    "Check a token address for sell restrictions and liquidity. See the assessed network, "
    "risk level and missing evidence. Free, no signup.",
    _CHECK_BODY + _CHECK_INIT + assessment_ui.USD_FORMATTER + "\n" + assessment_ui.script_for(
        "vetagent-check-page", include_unknown_recommendation=True) + "\n})();\n</script>",
    """{"@context":"https://schema.org","@type":"WebApplication","name":"VetAgent token honeypot checker",
    "url":"https://vetagent.dev/honeypot-check","applicationCategory":"FinanceApplication",
    "operatingSystem":"Any","offers":{"@type":"Offer","price":"0","priceCurrency":"USD"}}""",
    extra_css=_CHECK_CSS)

_DISCOVERY_EXAMPLE = """import json
import re
from urllib.request import Request, urlopen


def call(name, arguments):
    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": name, "arguments": arguments}}
    request = Request("https://vetagent.dev/mcp", data=json.dumps(payload).encode(),
                      headers={"User-Agent": "PoolDiscoveryExample/1.0",
                               "Content-Type": "application/json",
                               "Accept": "application/json, text/event-stream"})
    with urlopen(request, timeout=30) as response:
        reply = json.load(response)
    if "error" in reply or reply["result"].get("isError"):
        raise RuntimeError(f"{name} failed")
    return reply["result"]["structuredContent"]


def token_key(address, chain):
    if not isinstance(address, str):
        return None
    if chain != "solana":
        return address.lower() if re.fullmatch(r"0x[0-9a-f]{40}", address, re.I) else None
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    if not 32 <= len(address) <= 44 or any(char not in alphabet for char in address):
        return None
    value = 0
    for char in address:
        value = value * 58 + alphabet.index(char)
    size = (value.bit_length() + 7) // 8 + len(address) - len(address.lstrip("1"))
    return address if size == 32 else None


def matches_target(reply, target):
    chain = target.get("chain_hint")
    if chain not in ("solana", "ethereum", "base", "bsc", "arbitrum", "optimism", "polygon", "avalanche"):
        return False
    wanted = token_key(target.get("address"), chain)
    if not wanted or token_key(reply.get("address"), chain) != wanted:
        return False
    evidence = reply.get("evidence") or {}
    if not isinstance(evidence, dict):
        return False
    pair = evidence.get("best_pair") or {}
    if (evidence.get("chain_searched") != chain or not isinstance(pair, dict)
            or pair.get("chain", chain) != chain):
        return False
    if "network_selection" not in reply:
        return True
    selection = reply["network_selection"]
    return (isinstance(selection, dict) and selection.get("status") == "matched"
            and selection.get("requested_chain") == chain and selection.get("returned_chain") == chain)


scan = call("find_new_hot_pools", {"chain": "solana", "listing": "trending", "limit": 3})
print(f"{scan['count']} returned from {scan['scanned']} observed pools")
if scan["status"] != "ok":
    print("Incomplete scan. Check sources_failed before using this list.")
elif scan.get("served_stale"):
    print("Cached fallback. Recheck the listing before using it as current.")
elif not scan["pools"]:
    print("The observed listing was empty.")
else:
    target = scan["pools"][0].get("assessment_args")
    if not target:
        print("The first row has no token handoff. Skip it.")
    else:
        risk = call("assess_token_risk", target)
        if not matches_target(risk, target):
            print("The assessment did not confirm this token and network. Skip this result.")
        elif risk["risk_level"] == "unknown":
            print("Unknown risk. Pause and inspect evidence.data_gaps.")
        else:
            print(risk["risk_level"], risk.get("recommendation", ""))"""


def _discovery_fields(schema):
    rows = []
    for name, field in schema["properties"].items():
        shape = field.get("type", "")
        if isinstance(shape, list):
            shape = " or ".join(shape)
        details = [shape]
        if "enum" in field:
            details.append(" / ".join(field["enum"]))
        if "default" in field:
            details.append("default %s" % field["default"])
        if "minimum" in field and "maximum" in field:
            details.append("%s to %s" % (field["minimum"], field["maximum"]))
        if name in schema.get("required", []):
            details.append("required")
        rows.append('<tr><th scope="row"><code>%s</code></th><td>%s</td></tr>'
                    % (escape(name), escape(", ".join(details))))
    return ('<table><thead><tr><th>Field</th><th>Contract</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table>")


_DISCOVERY_TOOL = next(tool for tool in TOOLS if tool["name"] == "find_new_hot_pools")
_DISCOVERY_RESULT = _DISCOVERY_TOOL["outputSchema"]
_DISCOVERY_FORM = """
<section aria-labelledby="discovery-title">
<h2 id="discovery-title">Find pools</h2>
<form id="discovery-form">
  <div class="discovery-options">
    <label>Network
      <select id="discovery-chain">
        <option value="solana">Solana</option><option value="ethereum">Ethereum</option>
        <option value="base">Base</option><option value="bsc">BNB Chain</option>
        <option value="arbitrum">Arbitrum</option><option value="optimism">Optimism</option>
        <option value="polygon">Polygon</option><option value="avalanche">Avalanche</option>
      </select>
    </label>
    <label>Listing
      <select id="discovery-listing">
        <option value="trending">Trending</option><option value="mixed">New and trending</option>
      </select>
    </label>
    <label>Maximum pools <input id="discovery-limit" type="number" min="1" max="50" value="10" required></label>
    <label>Minimum liquidity (USD) <input id="discovery-min-liquidity" type="number" min="0" step="any"></label>
    <label>Minimum 24-hour volume (USD) <input id="discovery-min-volume" type="number" min="0" step="any"></label>
  </div>
  <label><input id="discovery-active" type="checkbox"> Require trades in both recent windows (last hour and prior five hours)</label>
  <button id="discovery-go" type="submit">Find pools</button>
</form>
<div id="discovery-result" aria-live="polite" role="status"></div>
<noscript>Enable JavaScript to query here, or run the Python example below.</noscript>
</section>
"""

_DISCOVERY_CSS = """
 #discovery-form{display:grid;gap:.8rem;border:1px solid var(--line);padding:1rem;border-radius:8px}
 .discovery-options{display:grid;grid-template-columns:repeat(auto-fit,minmax(11rem,1fr));gap:.65rem}
 .discovery-options label{display:grid;align-content:start;gap:.25rem}
 #discovery-form input,#discovery-form select,#discovery-form button{
   color:var(--txt);background:var(--bg);border:1px solid var(--va-input-border);border-radius:5px;font:inherit}
 .discovery-options input,.discovery-options select,#discovery-go{min-width:0;min-height:44px;padding:.4rem .6rem}
 #discovery-form #discovery-go{justify-self:start;background:var(--va-action-bg);color:var(--va-action-text);cursor:pointer}
 #discovery-go:disabled{opacity:.65}
 #discovery-result{margin:.85rem 0}
 #discovery-result li{margin:.8rem 0}
 #discovery-result button{
   min-height:44px;
   max-width:fit-content;
   overflow-wrap:anywhere;
   padding:.35rem .65rem;
   font:inherit;
   cursor:pointer}
 #discovery-result button[aria-disabled=true]{opacity:.65;cursor:wait}
 #discovery-result pre{white-space:pre-wrap;overflow-wrap:anywhere}
 .pool-actions{display:flex;flex-wrap:wrap;gap:.4rem;margin:.4rem 0}
"""

_DISCOVERY_SCRIPT = r"""
  var form = document.getElementById('discovery-form');
  var button = document.getElementById('discovery-go');
  var output = document.getElementById('discovery-result');

  var generation = 0, listing = null;
  var networkPrefixes = {ethereum: 'eth', base: 'base', bsc: 'bsc', polygon: 'polygon_pos',
    arbitrum: 'arbitrum', optimism: 'optimism', avalanche: 'avax', solana: 'solana'};

  function validID(chain, id, isToken) {
    if (typeof id !== 'string' || id.trim() !== id) { return false; }
    if (chain !== 'solana') {
      return /^0x[0-9a-fA-F]{40}$/.test(id) || (!isToken && /^0x[0-9a-fA-F]{64}$/.test(id));
    }
    if (!/^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(id)) { return false; }
    var alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
    var n = 0n;
    for (var digit of id) { n = n * 58n + BigInt(alphabet.indexOf(digit)); }
    return id.match(/^1*/)[0].length + (n === 0n ? 0 : Math.ceil(n.toString(2).length / 8)) === 32;
  }

  function equalID(chain, left, right) {
    return typeof left === 'string' && typeof right === 'string' &&
      (chain === 'solana' ? left === right : left.toLowerCase() === right.toLowerCase());
  }

  function rowHandoff(row, chain, network) {
    var args = row && row.liquidity_args, ref = args && args.market_ref;
    var prefix = networkPrefixes[chain];
    if (!prefix || (network !== undefined && network !== prefix) || !ref || ref.chain !== chain ||
        args.chain_hint !== chain || !validID(chain, args.address, true) ||
        !equalID(chain, args.address, row.token_address) || typeof row.pool_id !== 'string' ||
        (row.assessment_args && (row.assessment_args.chain_hint !== chain ||
          !equalID(chain, row.assessment_args.address, args.address))) ||
        Object.keys(args).some(key => !['address', 'chain_hint', 'market_ref'].includes(key)) ||
        Object.keys(ref).some(key => !['chain', 'source', 'pool_id', 'market_id', 'dex'].includes(key)) ||
        !['dexscreener', 'geckoterminal', 'coingecko'].includes(ref.source) ||
        ('dex' in ref && (typeof ref.dex !== 'string' || ref.dex.trim() !== ref.dex ||
          !/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(ref.dex)))) { return null; }
    var label = row.pool_id.startsWith(prefix + '_') ? row.pool_id.slice(prefix.length + 1) : row.pool_id;
    if ('pool_id' in ref) {
      return !('market_id' in ref) && validID(chain, ref.pool_id, false) &&
        equalID(chain, label, ref.pool_id) ? args : null;
    }
    if (chain !== 'ethereum' || ref.source !== 'dexscreener' || !['curve', 'balancer'].includes(ref.dex) ||
        typeof ref.market_id !== 'string' || !equalID(chain, ref.market_id, label)) { return null; }
    var parts = ref.market_id.toLowerCase().split('-');
    return parts.length === 3 && new Set(parts).size === 3 && parts.every(
      part => validID(chain, part, true) && !/^0x0{40}$/.test(part)) &&
      parts.slice(1).includes(args.address.toLowerCase()) ? args : null;
  }

  function networkAgrees(value, chain, allowUnresolved) {
    if (!('network_selection' in value)) { return true; }
    var selection = value.network_selection;
    return !!selection && selection.requested_chain === chain &&
      ((selection.status === 'matched' && selection.returned_chain === chain) ||
       (allowUnresolved && selection.status === 'unresolved' && !('returned_chain' in selection) &&
        selection.lookup !== 'incompatible_address'));
  }

  function sameReference(ref, echo) {
    var key = 'market_id' in ref ? 'market_id' : 'pool_id';
    return !!echo && echo.chain === ref.chain && echo.source === ref.source &&
      echo.dex === ref.dex && !(key === 'pool_id' ? 'market_id' in echo : 'pool_id' in echo) &&
      equalID(ref.chain, echo[key], ref[key]);
  }

  function marketReceipt(value, args, previousTime) {
    var ref = args.market_ref, selection = value && value.market_selection;
    var outcome = {html: '<p>Pool identity unconfirmed. No market reading shown.</p>'};
    if (!selection || !sameReference(ref, selection.requested) ||
        !equalID(ref.chain, args.address, value.address) ||
        !networkAgrees(value, ref.chain, value.status === 'unavailable') ||
        ('source' in value && value.source !== ref.source) ||
        ('best_pair_chain' in value && value.best_pair_chain !== ref.chain) ||
        (ref.dex && 'best_pair_dex' in value && value.best_pair_dex !== ref.dex)) { return outcome; }
    var compound = 'market_id' in ref;
    var id = ref[compound ? 'market_id' : 'pool_id'];
    var key = compound ? 'best_pair_market_id' : 'best_pair_address';
    if ((compound ? 'best_pair_address' : 'best_pair_market_id') in value ||
        (key in value && !equalID(ref.chain, value[key], id))) { return outcome; }
    if (value.status === 'unavailable' && selection.status === 'unavailable') {
      if (selection.reason === 'source_unavailable') {
        return {html: '<p>' + esc(ref.source) + ': source unavailable. The pool was not verified.</p>',
          offerAlternate: ref.source === 'geckoterminal' && !compound};
      }
      if (selection.reason === 'market_not_observed') {
        return {html: '<p>Pool not observed in the listing returned by ' + esc(ref.source) + '.</p>'};
      }
      return outcome;
    }
    if (selection.status !== 'matched' || selection.reason || !['ok', 'drained', 'unpriced'].includes(value.status) ||
        value.source !== ref.source || value.best_pair_chain !== ref.chain ||
        (ref.dex && value.best_pair_dex !== ref.dex) || !equalID(ref.chain, value[key], id)) { return outcome; }
    var stamp = value.market_retrieved_at;
    var moment = typeof stamp === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(stamp)
      ? Date.parse(stamp) : NaN;
    var trades = value.trade_activity || {};
    var reason = (value.comparison || {}).reason;
    var cached = Array.isArray(value.served_stale) && value.served_stale.length;
    var unchanged = reason === 'no_new_market_data' || (Number.isFinite(previousTime) && moment <= previousTime);
    var amount = value.status === 'unpriced' || (value.status === 'drained' && value.liquidity_usd !== 0)
      ? null : value.liquidity_usd;
    var text = '<p>Pool confirmed on ' + esc(ref.chain) + ' by ' + esc(value.source) +
      (value.best_pair_dex ? ' (' + esc(value.best_pair_dex) + ')' : '') + '.<br>Market retrieved: ' +
      (Number.isFinite(moment) ? esc(stamp) : 'Unreported') + '<br>USD liquidity estimate: ' + dollars(amount) +
      '<br>24-hour pool volume: ' + dollars(value.volume_24h_usd) + '<br>Trades · Last 1 hour: ' +
      count(trades.trades_last_1h) + ' · Prior 5 hours: ' + count(trades.trades_prior_5h) + '.</p>';
    if (cached || reason === 'stale_response') { text += '<p>Cached observation; freshness is limited.</p>'; }
    if (unchanged) { text += '<p>No new market data confirmed.</p>'; }
    return {html: text, confirmed: true, time: Number.isFinite(moment) && !cached ? moment : null};
  }

  function riskBound(value, args) {
    var chain = args.chain_hint, evidence = value && value.evidence;
    return !!evidence && ['low', 'medium', 'high', 'unknown'].includes(value.risk_level) &&
      equalID(chain, args.address, value.address) && evidence.chain_searched === chain &&
      (!evidence.best_pair || !('chain' in evidence.best_pair) || evidence.best_pair.chain === chain) &&
      networkAgrees(value, chain, false);
  }

  function riskReceipt(value, args) {
    if (!riskBound(value, args)) { return '<p>Token or assessment network unconfirmed. Risk result withheld.</p>'; }
    var ref = args.market_ref, evidence = value.evidence, detail = evidence.pool_link_details || {};
    var hp = evidence.honeypot || {}, sample = hp.holder_analysis || {};
    var supported = ['ethereum', 'bsc', 'base'].includes(ref.chain) && validID(ref.chain, ref.pool_id, true);
    var adopted = detail.adopted_response === 'default' || (detail.adopted_response === 'retry' &&
      detail.retry && detail.retry.accepted === true &&
      equalID(ref.chain, detail.retry.reported_pool, detail.reported_pool) && detail.retry.reported_chain === ref.chain);
    // The engine compares its displayed market. Only adopted provider identities can link this listing row.
    var identified = supported && adopted && detail.reason === null && detail.reported_chain === ref.chain &&
      validID(ref.chain, detail.reported_pool, true);
    var same = identified && equalID(ref.chain, detail.reported_pool, ref.pool_id);
    var relation = identified ? (same ? 'Same pool' : 'Different pool') + ' · ' + esc(detail.reported_pool) : 'Unconfirmed';
    var gaps = Array.isArray(evidence.data_gaps) ? evidence.data_gaps : [];
    var corroboration = gaps.filter(gap => gap && gap.dimension === 'sellability' && gap.source === 'geckoterminal');
    var complete = identified && hp.simulation_success === true && !hp.simulation_error &&
      (!('data_gaps' in evidence) || Array.isArray(evidence.data_gaps)) &&
      !gaps.some(gap => !gap || typeof gap.dimension !== 'string' ||
        (gap.dimension === 'sellability' && gap.source !== 'geckoterminal'));
    var html = '<p>Token risk: ' + esc(value.risk_level) + '.' +
      (value.checked_at ? ' Assessment checked: ' + esc(value.checked_at) + '.' : '') +
      '<br>Simulator scope for the listed pool: ' + relation +
      '.<br>' + (complete ? 'Provider reported a completed simulation for its reported pool.' :
      'Simulation completion is unverified for the listed pool.') +
      ' An individual holder, amount and route require separate verification.</p>';
    if (complete) {
      var tax = hp.sell_tax;
      var validTax = (typeof tax === 'number' || (typeof tax === 'string' &&
        /^\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$/.test(tax))) && Number.isFinite(Number(tax)) && Number(tax) >= 0;
      html += validTax ? '<p>Honeypot.is (available here on Ethereum, Base and BSC only) reported sell tax in the simulated pool: ' +
        esc(tax) + '%.</p>' : '<p>Honeypot.is (available here on Ethereum, Base and BSC only) did not report a sell tax for this simulation. ' +
        'A completed sell leg is unverified.</p>';
      if (!same) { html += '<p>The listed pool has no confirmed sell result from this simulation.</p>'; }
    } else if (!supported) {
      html += '<p>' + (ref.chain === 'solana' ? 'No sell simulation runs on Solana.' :
        'The simulator cannot establish a sell result for this network or pool ID.') + '</p>';
    }
    if (evidence.served_stale || value.served_stale) { html += '<p>The assessment includes cached fallback data.</p>'; }
    corroboration.forEach(gap => {
      html += '<p>Market corroboration from GeckoTerminal is incomplete. ' +
        esc(gap.reason || 'Its market observation was unavailable.') + '</p>';
    });
    if (value.risk_level === 'unknown' && !Array.isArray(evidence.data_gaps)) {
      html += '<p>Missing-check details were not supplied.</p>';
    }
    if (value.risk_level === 'unknown') { html += '<p>Keep automated actions paused while critical checks are unverified.</p>'; }
    if (value.recommendation) { html += '<p><strong>Engine recommendation for its assessed market</strong><br>' +
      esc(value.recommendation) + '</p>'; }
    var warnings = Array.isArray(value.signals) ? value.signals.filter(
      signal => signal && ['fatal', 'critical', 'warn'].includes(signal.severity)) : [];
    if (warnings.length) {
      html += '<ul>' + warnings.map(signal => '<li><strong>' + esc(signal.name) + '</strong> ' +
        esc(signal.message) + '</li>').join('') + '</ul>';
    }
    if (Number.isSafeInteger(sample.holders) && sample.holders > 0 && Number.isSafeInteger(sample.failed) &&
        sample.failed >= 0 && sample.failed <= sample.holders) {
      html += '<p>Separate Honeypot.is holder sample (available here on Ethereum, Base and BSC only): failed sell tests for ' +
        count(sample.failed) + ' of ' +
        count(sample.holders) + ' holders.' + (Number.isSafeInteger(sample.siphoned) && sample.siphoned > 0 ?
        ' Provider flagged possible unauthorized transfers for ' + count(sample.siphoned) + ' holders.' : '') + '</p>';
    }
    return html + '<details><summary>Full token assessment and risk signals</summary><pre>' +
      esc(JSON.stringify(value, null, 2)) + '</pre></details>';
  }


  function field(name) { return document.getElementById('discovery-' + name); }
  function count(value) {
    return Number.isSafeInteger(value) && value >= 0 ? value.toLocaleString('en-US') : 'Unreported';
  }
  function dollars(value) {
    return Number.isFinite(value) && value >= 0 ? usd(value) : 'Unavailable';
  }
  function sources(rows) {
    return Array.isArray(rows) && rows.length ? rows.map(esc).join(', ') : 'None reported';
  }

  function submittedFilters(args) {
    var filters = [args.listing === 'mixed' ? 'New and trending' : 'Trending', 'Limit: ' + args.limit];
    if ('min_liquidity_usd' in args) { filters.push('Minimum liquidity: $' + args.min_liquidity_usd); }
    if ('min_volume_24h_usd' in args) { filters.push('Minimum 24-hour volume: $' + args.min_volume_24h_usd); }
    if (args.require_activity_both_windows) { filters.push('Trades in both recent windows required'); }
    return '<p>Submitted: ' + filters.map(esc).join(' · ') + '.</p>';
  }

  function showDiscovery(value, requested) {
    if (!value || value.chain !== requested.chain || !Array.isArray(value.pools) ||
        (value.status !== 'ok' && value.status !== 'partial')) {
      throw Error('The reply did not confirm the requested network and listing coverage. Retry once.');
    }
    var rows = value.pools.slice(0, requested.limit), stale = Array.isArray(value.served_stale) ? value.served_stale : [];
    var partial = value.status === 'partial' || (Array.isArray(value.sources_failed) && value.sources_failed.length);
    var coverage = '<p>' + (partial ? 'Partial coverage. Some requested listings did not answer.' :
      'Requested listings answered.') + ' Responded: ' + sources(value.sources_ok) +
      '. Failed: ' + sources(value.sources_failed) + '.</p>';
    var filtered = 'min_liquidity_usd' in requested || 'min_volume_24h_usd' in requested ||
      requested.require_activity_both_windows;
    var totals = '<p>Examined: ' + count(value.scanned) + (filtered ? ' · Matched: ' +
      count(value.matched_count) : '') + ' · Displayed: ' + count(rows.length) + '</p>';
    var cached = stale.length ? '<p>Cached data. Verify the listing before relying on it as current. ' +
      stale.map(function (entry) {
        return esc(entry && entry.source || 'Source unreported') + (Number.isSafeInteger(entry && entry.age_seconds) &&
          entry.age_seconds >= 0 ? ': ' + entry.age_seconds + ' seconds old.' : ': age unreported.');
      }).join(' ') + '</p>' : '';
    var list = rows.length ? '<ol>' + rows.map(function (pool, index) {
      if (!pool || typeof pool !== 'object') { return '<li>Pool identity unreported.</li>'; }
      var trades = pool.trade_activity || {};
      return '<li><strong>' + esc(pool.name || 'Unnamed pool') + '</strong><br>Pool: <code>' +
        esc(pool.pool_id || 'Unreported') + '</code><br>Token: <code>' +
        esc(pool.token_address || 'Unreported') + '</code><br>Liquidity: ' + dollars(pool.liquidity_usd) +
        ' · 24-hour volume: ' + dollars(pool.volume_24h_usd) + '<br>Trades · Last 1 hour: ' +
        count(trades.trades_last_1h) + ' · Prior 5 hours: ' + count(trades.trades_prior_5h) + rowPanel(index) + '</li>';
    }).join('') + '</ol>' : '<p>No pools ' + (filtered ? 'matched in the observed listings.' :
      'were returned by the observed listings.') + '</p>';
    output.innerHTML = '<h3>Pools on ' + esc(requested.chain) + '</h3>' +
      submittedFilters(requested) + coverage + totals + cached + list;
  }


  function rowPanel(index) {
    var row = listing.states[index];
    if (!row || !row.args || listing.version !== generation) { return ''; }
    function action(kind, label, disabled) {
      return '<button type="button" data-pool-action="' + kind + '" data-row="' + index +
        '" data-list="' + generation + '"' + (disabled ? ' aria-disabled="true"' : '') + '>' + label + '</button>';
    }
    var alternate = row.offerAlternate && !row.alternateUsed ?
      action('alternate', 'Check CoinGecko separately', row.marketBusy) : '';
    return '<div class="pool-actions">' + action('recheck', 'Recheck this pool', row.marketBusy) +
      action('scope', 'Check token risk and simulation scope', row.riskBusy) + '</div>' +
      (row.original || '') + alternate + (row.alternate || '') + (row.risk || '');
  }

  function redraw() {
    if (!listing) { return; }
    // Restore the active row control when an unrelated response refreshes the list.
    var active = document.activeElement && document.activeElement.dataset;
    showDiscovery(listing.value, listing.requested);
    if (active && active.poolAction && active.list === String(generation)) {
      var current = output.querySelector('button[data-pool-action="' + active.poolAction +
        '"][data-row="' + Number(active.row) + '"]');
      if (!current && active.poolAction === 'alternate') {
        current = output.querySelector('button[data-pool-action="recheck"][data-row="' + Number(active.row) + '"]');
      }
      if (current) { current.focus({preventScroll: true}); }
    }
  }

  async function checkRisk(view, row) {
    row.riskBusy = true;
    row.risk = '<p>Checking token risk and simulation scope…</p>';
    var args = row.args, key = args.chain_hint + ':' +
      (args.chain_hint === 'solana' ? args.address : args.address.toLowerCase());
    redraw();
    try {
      var cached = view.assessments.get(key);
      if (!cached || (cached.finished && (row.reviewed || Date.now() - cached.finished > 60000))) {
        cached = {request: postMcp('assess_token_risk', {address: args.address, chain_hint: args.chain_hint,
          require_requested_network: true, verbose: true}, 'vetagent-landing-demo', 3)};
        view.assessments.set(key, cached);
      }
      var value = await cached.request;
      cached.finished = cached.finished || Date.now();
      row.reviewed = true;
      if (!riskBound(value, args) && view.assessments.get(key) === cached) { view.assessments.delete(key); }
      row.risk = riskReceipt(value, args);
    } catch (error) {
      if (view.assessments.get(key) === cached) { view.assessments.delete(key); }
      row.risk = '<p>Risk assessment unavailable. ' + esc(error.message) + '</p>';
    } finally {
      row.riskBusy = false;
      if (view === listing && view.version === generation) { redraw(); }
    }
  }

  async function checkMarket(view, row, separate) {
    row.marketBusy = true;
    row.offerAlternate = false;
    var original = row.args;
    var args = separate ? {...original, market_ref: {...original.market_ref, source: 'coingecko'}} : original;
    var slot = separate ? 'alternate' : 'original';
    var title = separate ? '<h4>Separate observation from CoinGecko</h4>' : '';
    var confirmedOriginal = false;
    if (separate) { row.alternateUsed = true; }
    row[slot] = title + '<p>Checking the selected pool…</p>';
    redraw();
    try {
      var value = await postMcp('get_token_liquidity', args, 'vetagent-landing-demo', 2);
      var result = marketReceipt(value, args, separate ? null : row.originalTime);
      row[slot] = title + result.html;
      if (!separate) {
        row.offerAlternate = !!result.offerAlternate && !row.alternateUsed;
        confirmedOriginal = result.confirmed === true;
        if (confirmedOriginal) { row.lastOriginal = result.html; }
        if (Number.isFinite(result.time)) { row.originalTime = Math.max(result.time, row.originalTime || 0); }
      }
    } catch (error) { row[slot] = title + '<p>Market recheck unavailable. ' + esc(error.message) + '</p>'; }
    finally {
      if (!separate && !confirmedOriginal && row.lastOriginal) {
        row.original += '<details><summary>Previous original-source observation</summary>' +
          row.lastOriginal + '</details>';
      }
      row.marketBusy = false;
      if (view === listing && view.version === generation) { redraw(); }
    }
  }

  output.addEventListener('click', function (event) {
    var control = event.target.closest('button[data-pool-action]');
    if (!control || !listing || listing.version !== generation || control.dataset.list !== String(generation)) { return; }
    var row = listing.states[Number(control.dataset.row)], action = control.dataset.poolAction;
    if (!row || !row.args) { return; }
    if (action === 'scope' && !row.riskBusy) { checkRisk(listing, row); }
    if (!row.marketBusy && (action === 'recheck' ||
        (action === 'alternate' && row.offerAlternate && !row.alternateUsed))) {
      checkMarket(listing, row, action === 'alternate');
    }
  });

  function invalidateRows() {
    generation++;
    listing = null;
    output.innerHTML = '';
    button.disabled = false;
  }
  ['chain', 'listing', 'active'].forEach(name => field(name).addEventListener('change', invalidateRows));
  ['limit', 'min-liquidity', 'min-volume'].forEach(name => field(name).addEventListener('input', invalidateRows));

  form.addEventListener('submit', async function (event) {
    event.preventDefault();
    invalidateRows();
    var submittedGeneration = generation;
    var args = {chain: field('chain').value, listing: field('listing').value, limit: Number(field('limit').value)};
    var liquidity = field('min-liquidity').value.trim(), volume = field('min-volume').value.trim();
    if (liquidity) { args.min_liquidity_usd = Number(liquidity); }
    if (volume) { args.min_volume_24h_usd = Number(volume); }
    if (field('active').checked) { args.require_activity_both_windows = true; }
    if (!Number.isSafeInteger(args.limit) || args.limit < 1 || args.limit > 50 ||
        [liquidity, volume].some(function (value) { return value && (!Number.isFinite(Number(value)) || Number(value) < 0); })) {
      output.innerHTML = '<p>Choose 1 to 50 pools and enter nonnegative filter amounts.</p>';
      return;
    }
    button.disabled = true;
    output.innerHTML = '<p>Checking pools on ' + esc(args.chain) + '…</p>' + submittedFilters(args);
    try {
      var value = await postMcp('find_new_hot_pools', args, 'vetagent-landing-demo', 1);
      if (submittedGeneration !== generation) { return; }
      listing = {value: value, requested: args, version: submittedGeneration, assessments: new Map(),
        states: Array.isArray(value && value.pools) ? value.pools.slice(0, args.limit).map(function (pool) {
          return {args: rowHandoff(pool, args.chain, value.network)};
        }) : []};
      showDiscovery(value, args);
    }
    catch (error) {
      if (submittedGeneration !== generation) { return; }
      listing = null;
      output.innerHTML = '<p>Discovery failed on ' + esc(args.chain) + '. ' + esc(error.message) + '</p>' +
        submittedFilters(args);
    }
    finally { if (submittedGeneration === generation) { button.disabled = false; } }
  });
"""
_DISCOVERY_BODY = """
<article style="overflow-wrap:anywhere">
<h1>How to find trending Solana pools and check a token with MCP</h1>
<p class="lede">Call <code>find_new_hot_pools</code> with the chain and
<code>listing=trending</code> to get a shortlist. Each eligible row includes
<code>assessment_args</code> for a separate token risk check.</p>
%s
<h2>Choose which pools to look at</h2>
<p>The default <code>mixed</code> listing puts new pools before trending pools. A small
limit can therefore return only new pools. Select <code>trending</code> to take the
provider's trending order on the requested network before applying the limit. This is a
listing snapshot. It can miss newly created pools between reads.</p>
<p><code>scanned</code> counts distinct pools examined in this response and
<code>count</code> counts the rows returned. Check <code>sources_ok</code> and
<code>sources_failed</code>. A mixed scan can return <code>partial</code> when one
listing fails. A trending-only scan reports an error if that listing fails. A successful
empty list means the selected source answered with no rows. <code>served_stale</code>,
when present, identifies cached fallback data and its age.</p>
<h2>Run a shortlist and check its first token</h2>
<p>This Python 3 example uses the standard library. It reads up to three Solana
trending pools and sends the first row's token and network unchanged to
<code>assess_token_risk</code> when the handoff is available. It needs no key or wallet.</p>
<pre><code class="language-python">%s</code></pre>
<p>Consider pool age, current liquidity and 24-hour volume together. Missing values
leave those observations unknown. A trending entry cannot establish sustained funding
or whether a holder can sell. <code>pool_id</code> identifies the discovered venue.
The next call uses the token address in <code>assessment_args</code> and can select
another pool. Verify the returned token address and <code>evidence.chain_searched</code>, and reject
conflicting network metadata. Even when both match, the verdict alone cannot establish
whether the discovered pool was tested. No sell test
runs on Solana. If the verdict is <a href="/unknown">unknown</a>, keep
automated action paused.</p>
<h2>Recheck the pool shown in a discovery row</h2>
<p>When the row includes <code>liquidity_args</code>, pass it unchanged to
<code>get_token_liquidity</code>. This requests the discovered pool from the provider
that listed it. Check <code>market_selection</code> to see whether the provider could
confirm the same pool on the recheck. The discovery row shows the listing provider's
USD liquidity estimate. A matched recheck can return <code>unpriced</code> if VetAgent
cannot price either reserve asset independently. In the list above, choose
<strong>Recheck this pool</strong> to see its source, market retrieval time and
available figures. If the original GeckoTerminal lookup is unavailable, you can
request a separate CoinGecko observation for a compatible pool.</p>
<p><strong>Check token risk and simulation scope</strong> runs a strict network
assessment. It compares the listed pool with the pool actually named by the
simulation provider. An exact identity match and reported simulation completion
answer separate questions. The result cannot establish execution for a specific
holder, amount or route.</p>
<h2>Discovery fields</h2>
<p>These tables use the same schema as the MCP server's <code>tools/list</code>.</p>
<details><summary>Request fields</summary>%s</details>
<details><summary>Response fields</summary>%s</details>
<details><summary>Fields in each pool row</summary>%s</details>
<details><summary>Full input and output JSON schemas</summary>
<pre><code class="language-json">%s</code></pre></details>
<p>See the <a href="/api">API integration guide</a> for client setup and
<a href="/method">the assessment method</a> for the limits of the follow-up check.</p>
</article>
""" % (_DISCOVERY_FORM, escape(_DISCOVERY_EXAMPLE), _discovery_fields(_DISCOVERY_TOOL["inputSchema"]),
       _discovery_fields(_DISCOVERY_RESULT),
       _discovery_fields(_DISCOVERY_RESULT["properties"]["pools"]["items"]),
       escape(json.dumps({key: _DISCOVERY_TOOL[key] for key in
                          ("name", "inputSchema", "outputSchema")}, indent=2)))

DISCOVERY_HTML = render_page(
    "/tools/find-new-hot-pools", "Find trending Solana pools with MCP - VetAgent",
    "Get a chain-scoped shortlist of trending pools, check listing coverage and pass a "
    "selected token to a separate risk assessment with a runnable Python example.",
    _DISCOVERY_BODY + "<script>(function () {" + assessment_ui.MCP_BROWSER + assessment_ui.USD_FORMATTER
    + "\n" + _DISCOVERY_SCRIPT + "\n})();</script>",
    """{"@context":"https://schema.org","@type":"TechArticle",
    "headline":"How to find trending Solana pools and check a token with MCP",
    "url":"https://vetagent.dev/tools/find-new-hot-pools",
    "author":{"@type":"Organization","name":"VetAgent","url":"https://vetagent.dev/"}}""",
    extra_css=_DISCOVERY_CSS)

# ------------------------------------------------------------------ /about

_ABOUT_BODY = """
<h1>About VetAgent</h1>
<p class="lede">VetAgent is a free pre-trade token risk check for AI agents.</p>
<p>Call <code>assess_token_risk</code> over <a href="/api">MCP or HTTP</a> with a
token address and, when available, its network. The response includes a risk level
(<code>low</code>, <code>medium</code>, <code>high</code> or <code>unknown</code>),
the signals behind it and any gaps in the evidence.</p>

<h2>How to use the result</h2>
<p>A VetAgent report is not financial advice, not a security audit and does not
guarantee that a token is safe or sellable. <a href="/unknown"><code>unknown</code></a>
means a critical check could not run. Pause the decision until you have the
missing evidence.</p>

<h2>How we measure accuracy</h2>
<p>The <a href="/method">method page</a> explains how we compare verdicts with
independently labeled examples and where the tool falls short. The repository
publishes the <a href="https://raw.githubusercontent.com/jakegu1/vetagent/master/bench/results.md">benchmark results</a>
and the <a href="https://raw.githubusercontent.com/jakegu1/vetagent/master/bench/run_benchmark.py">harness that produces them</a>.</p>

<h2>Who maintains VetAgent</h2>
<p>The <a href="https://github.com/jakegu1/vetagent">VetAgent project</a> maintains
this site and its software. VetAgent at vetagent.dev is a pre-trade token
risk check for AI agents and is not affiliated with other products or services
that use the VetAgent name.</p>
<p>If a verdict looks wrong, <a href="https://github.com/jakegu1/vetagent/issues">open a GitHub issue</a>
or email <a href="mailto:hello@vetagent.dev">hello@vetagent.dev</a>.</p>
"""

ABOUT_HTML = render_page(
    "/about", "About VetAgent | Token Risk Checks for AI Agents",
    "Meet the VetAgent project, learn how it measures token risk, and see where to report a wrong verdict.",
    _ABOUT_BODY,
    json.dumps({
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "VetAgent",
        "url": "https://vetagent.dev/",
        "logo": "https://vetagent.dev/brand/logo-400.png",
        "sameAs": [
            "https://github.com/jakegu1/vetagent",
            "https://glama.ai/mcp/connectors/dev.vetagent/vetagent",
        ],
    }),
)

PAGES = {"/api": API_HTML, "/unknown": UNKNOWN_HTML, "/method": METHOD_HTML,
         "/honeypot-check": CHECK_HTML, "/tools/find-new-hot-pools": DISCOVERY_HTML,
         "/about": ABOUT_HTML}
