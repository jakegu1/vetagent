// Replay the Worker-served script with responses from the actual MCP dispatcher.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const {html, replies, precision_replies: precisionReplies, limited_reply: limitedReply,
  curve_replies: curveReplies, balancer_replies: balancerReplies,
  balancer_unpriced_replies: balancerUnpricedReplies, balancer_recovery_replies: balancerRecoveryReplies,
  activity_replies: activityReplies, venue_reply: venueReply} =
  JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const script = html.slice(html.lastIndexOf('<script>') + 8, html.lastIndexOf('</script>'));
const tick = () => new Promise(resolve => setImmediate(resolve));
const plain = value => JSON.parse(JSON.stringify(value));
const key = 'vetagent.liquidity.v1';
const balanceOption = 'include-known-address-balances';

function boot(saved = new Map(), broken = false) {
  const nodes = {}, requests = [];
  for (const match of html.matchAll(/<(?:input|button|div|select)\b([^>]*)>/g)) {
    const attrs = Object.fromEntries([...match[1].matchAll(/([\w-]+)="([^"]*)"/g)].map(m => [m[1], m[2]]));
    if (!attrs.id) continue;
    const events = {};
    nodes[attrs.id] = {value: attrs.value || '', checked: 'checked' in attrs, disabled: false, innerHTML: '', textContent: '',
      classList: {add() {}}, addEventListener(name, fn) { events[name] = fn; },
      fire(name, event = {}) { if (events[name]) events[name](event); }};
  }
  const chosen = html.match(/<option\b(?=[^>]*\bselected\b)[^>]*value="([^"]*)"/);
  if (chosen && nodes.chain) nodes.chain.value = chosen[1];
  const forbidden = () => { throw Error('unexpected browser side effect'); };
  const storage = {getItem(k) { if (broken) throw Error('blocked'); return saved.get(k) || null; },
    setItem(k, v) { if (broken) throw Error('blocked'); assert.equal(k, key); saved.set(k, v); },
    removeItem(k) { if (broken) throw Error('blocked'); assert.equal(k, key); saved.delete(k); }};
  const sandbox = {document: {getElementById: id => nodes[id], querySelectorAll: () => []},
    localStorage: storage, sessionStorage: {getItem: forbidden, setItem: forbidden},
    console: {log: forbidden, warn: forbidden, error: forbidden},
    history: {pushState: forbidden, replaceState: forbidden},
    location: new Proxy({}, {set: forbidden}),
    fetch(url, options) { return new Promise((resolve, reject) => requests.push({url, options,
      body: JSON.parse(options.body), resolve: body => resolve({json: () => Promise.resolve(body)}), reject})); }};
  sandbox.window = sandbox;
  vm.runInNewContext(script, sandbox, {timeout: 1000});
  assert.ok(nodes['liquidity-go'], 'one-click liquidity recheck is missing');
  assert.ok(nodes['liquidity-clear'], 'clear browser history control is missing');
  const click = (fill = true) => { if (fill) {
    nodes.addr.value = replies[0].result.structuredContent.address; nodes.chain.value = 'base';
    nodes.chain.fire('change');
    } nodes['liquidity-go'].fire('click'); return requests.at(-1); };
  return {nodes, requests, saved, click, text: () => nodes['liquidity-result'].innerHTML};
}

function knownAddressesReply() {
  const reply = plain(replies[0]), result = reply.result.structuredContent;
  result.known_address_balances = {status: 'ok', address: result.address, chain: 'base',
    source: 'public_rpc', pool_id: result.best_pair_address, block_number: '262', block_hash: '0x' + 'ab'.repeat(32),
    total_supply_raw: '40000000000000000', balances: {
      pool: {status: 'ok', address: result.best_pair_address, balance_raw: '10000000000000000', supply_percent: '25.000000'},
      zero: {status: 'ok', address: '0x' + '0'.repeat(40), balance_raw: '0', supply_percent: '0.000000'},
      dead: {status: 'ok', address: '0x' + '0'.repeat(36) + 'dead', balance_raw: '1', supply_percent: '<0.000001'}
    }};
  return reply;
}

const cases = {
  async 'an official pool link routes Enter to one exact lookup and scopes history to its verified base'() {
    const source = plain(replies[0]), value = source.result.structuredContent;
    const row = value.comparison_context[0], pool = row.best_pair_address, base = row.address;
    const quote = '0x' + 'ab'.repeat(20), url = 'https://dexscreener.com/base/' + pool;
    const unrelated = [{...row, address: quote}, {...row, source: 'geckoterminal'},
      {...row, best_pair_chain: 'ethereum'}, {...row, best_pair_address: quote}];
    const saved = new Map([[key, JSON.stringify(unrelated)]]);
    const b = boot(saved);
    const paste = (session, address) => { session.nodes.addr.value = address; session.nodes.addr.fire('input'); };
    paste(b, url + '/?ref=example#chart');
    assert.equal(b.requests.length, 0);
    assert.equal(b.nodes.go.hidden, true);
    b.nodes.addr.fire('keydown', {key: 'Enter', preventDefault() {}});
    const q = b.requests[0];
    assert.equal(q.url, 'https://vetagent.dev/mcp');
    assert.equal(q.body.params.name, 'get_token_liquidity');
    assert.deepEqual(q.body.params.arguments, {address: url, comparison_context: []});
    Object.assign(value, {market_selection: {status: 'matched', requested: {chain: 'base', source: 'dexscreener', pool_id: pool}},
      pool_link_context: {base_address: base, quote_address: quote, base_symbol: 'BASE<', quote_symbol: 'USD&', target_side: 'base'},
      trade_activity: {trades_last_1h: 3, trades_prior_5h: 7},
      target_token_trades: {buys_last_1h: 2, sells_last_1h: 1, buys_prior_5h: 3, sells_prior_5h: 4}});
    q.resolve(source); await tick();
    assert.match(b.text(), /Base token[^<]*[\s\S]*BASE&lt;/i);
    assert.match(b.text(), /Quote token[\s\S]*USD&amp;/i);
    assert.match(b.text(), /trades of the base token[\s\S]*2 buys[^<]*1 sell\b/i);
    assert.ok(b.text().includes(base) && b.text().includes(quote));
    assert.equal(JSON.parse(saved.get(key)).length, unrelated.length + 1);
    for (const session of [b, boot(saved)]) {
      paste(session, url);
      const next = session.click(false);
      assert.deepEqual(next.body.params.arguments.comparison_context, [row]);
    }
    paste(b, base); assert.equal(b.nodes.go.hidden, false);
    b.nodes.go.fire('click');
    assert.equal(b.requests.at(-1).body.params.name, 'assess_token_risk');
  },
  async 'pool links keep manual networks, ignore superseded replies and show provider failure'() {
    const b = boot(), value = replies[0].result.structuredContent;
    const pool = value.best_pair_address, url = 'https://dexscreener.com/base/' + pool;
    b.nodes.addr.value = url; b.nodes.addr.fire('input');
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change'); b.click(false);
    assert.equal(b.requests.length, 0);
    assert.match(b.text(), /ethereum/i); assert.match(b.text(), /base/i);
    b.nodes.chain.value = ''; b.nodes.chain.fire('change');
    const old = b.click(false);
    b.nodes.addr.value = value.address; b.nodes.addr.fire('input');
    old.resolve(replies[0]); await tick();
    assert.equal(b.text(), ''); assert.equal(b.saved.size, 0);
    b.nodes.addr.value = url; b.nodes.addr.fire('input');
    const missing = plain(replies[0]);
    Object.assign(missing.result.structuredContent, {status: 'unavailable',
      market_selection: {status: 'unavailable', reason: 'source_unavailable'}});
    b.click(false).resolve(missing); await tick();
    assert.match(b.text(), /DEX Screener[\s\S]*unavailable/i);
    assert.doesNotMatch(b.text(), /Current estimate|Baseline saved|\$0\b/);
    assert.equal(b.saved.size, 0);
    b.nodes.addr.value = 'https://dexscreener.com.example/base/' + pool; b.nodes.addr.fire('input');
    b.nodes.go.fire('click');
    assert.equal(b.requests.length, 2);
    assert.match(b.text(), /DEX Screener pool link/i);
  },
  async 'CoinGecko retry requires a matching DEX rate limit on an eligible chain'() {
    const pool = '0x' + '19'.repeat(20), other = '0x' + '28'.repeat(20);
    for (const [chain, http, echo, offered] of [
      ['ethereum', 429, pool, true], ['ethereum', 429, other, false],
      ['ethereum', 429, null, false], ['ethereum', 503, pool, false],
      ['base', 429, pool, false],
    ]) {
      const b = boot(), missing = plain(replies[0]);
      const selection = {status: 'unavailable', reason: 'source_unavailable',
        upstream_http_status: http, coingecko_retry_pool_id: echo || pool};
      if (echo) selection.requested = {chain, source: 'dexscreener', pool_id: echo};
      Object.assign(missing.result.structuredContent, {status: 'unavailable', market_selection: selection});
      b.nodes.addr.value = 'https://dexscreener.com/' + chain + '/' + pool;
      b.nodes.addr.fire('input');
      b.click(false).resolve(missing); await tick();
      assert.equal(b.text().includes('Check this pool with CoinGecko'), offered, b.text());
      assert.equal(b.text().includes('rate-limited'), http === 429 && pool === echo, b.text());
      assert.equal(b.requests.length, 1);
      assert.equal(b.saved.size, 0);
    }
  },
  async 'a verified unpriced link shows the available token trades independently of the USD estimate'() {
    const b = boot(), reply = plain(replies[0]), value = reply.result.structuredContent;
    const pool = value.best_pair_address, chain = value.best_pair_chain;
    Object.assign(value, {status: 'unpriced', liquidity_usd: null, comparison_context: [],
      comparison: {reason: 'unusable_response'}, market_selection: {status: 'matched',
        requested: {chain, source: value.source, pool_id: pool}},
      pool_link_context: {base_address: value.address, base_symbol: 'WETH', quote_symbol: 'USD',
        quote_address: '0x' + 'ab'.repeat(20), target_side: 'base'},
      trade_activity: {trades_last_1h: 4, trades_prior_5h: 17},
      target_token_trades: {buys_last_1h: 1, sells_last_1h: 3, buys_prior_5h: 0, sells_prior_5h: 17}});
    b.nodes.addr.value = 'https://dexscreener.com/' + chain + '/' + pool; b.nodes.addr.fire('input');
    b.click(false).resolve(reply); await tick();
    assert.match(b.text(), /No USD liquidity estimate/);
    assert.match(b.text(), /trades of the base token \(WETH\)[\s\S]*1 buy · 3 sells[\s\S]*0 buys · 17 sells/);
    assert.doesNotMatch(b.text(), /counts for the base token are unavailable|Baseline saved|Current estimate: \$0/);
    assert.deepEqual(JSON.parse(b.saved.get(key)), []);
    delete value.target_token_trades;
    b.click(false).resolve(reply); await tick();
    assert.match(b.text(), /Last 1 hour: 4 · Prior 5 hours: 17/);
    assert.match(b.text(), /counts for the base token are unavailable/);
    delete value.trade_activity;
    b.click(false).resolve(reply); await tick();
    assert.match(b.text(), /counts for the base token are unavailable/);
    assert.doesNotMatch(b.text(), /Last 1 hour:|[0-9] sells/);
  },
  async 'the verified Solana web slug and canonical pool share only the base-side observation'() {
    const reply = plain(replies[0]), value = reply.result.structuredContent;
    const base = 'DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263';
    const quote = 'So11111111111111111111111111111111111111112';
    const pool = '5zpyutJu9ee6jFymDGoK7F6S5Kczqtc9FomP3ueKuyA9';
    const url = 'https://dexscreener.com/solana/', source = 'dexscreener';
    const row = {...value.comparison_context[0], address: base, best_pair_chain: 'solana', best_pair_address: pool};
    Object.assign(value, row, {comparison_context: [row], network_selection: {returned_chain: 'solana'},
      market_selection: {status: 'matched', requested: {chain: 'solana', source, pool_id: pool}},
      pool_link_context: {base_address: base, quote_address: quote, base_symbol: 'Bonk', quote_symbol: 'SOL', target_side: 'base'}});
    const b = boot();
    const check = (session, spelling) => {
      session.nodes.addr.value = url + spelling; session.nodes.addr.fire('input');
      return session.click(false);
    };
    check(b, pool.toLowerCase()).resolve(reply); await tick();
    assert.match(b.text(), /Quote token: SOL /);
    const reopened = boot(b.saved);
    assert.equal(reopened.nodes.addr.value, url + pool.toLowerCase());
    assert.equal(reopened.requests.length, 0);
    const canonical = check(reopened, pool);
    assert.deepEqual(canonical.body.params.arguments.comparison_context, [row]);
    assert.deepEqual(canonical.body.params.arguments.market_ref, {chain: 'solana', source, pool_id: pool});
    canonical.resolve(reply); await tick();
    assert.deepEqual(check(reopened, pool.toLowerCase()).body.params.arguments.comparison_context, [row]);
    const different = check(reopened, pool.replace('J', 'j'));
    assert.deepEqual(different.body.params.arguments.comparison_context, []);
    const saved = reopened.saved.get(key);
    different.resolve(reply); await tick();
    assert.doesNotMatch(reopened.text(), /Current estimate|Base token:|Baseline saved/);
    assert.equal(reopened.saved.get(key), saved);
    const secondPool = pool.replace('J', 'j');
    for (const [returnedPool, returnedBase] of [[secondPool, base], [pool, quote]]) {
      const session = boot(b.saved);
      const next = check(session, pool.toLowerCase());
      assert.deepEqual(next.body.params.arguments.market_ref, {chain: 'solana', source, pool_id: pool});
      const changed = plain(reply), answer = changed.result.structuredContent;
      Object.assign(answer, {best_pair_address: returnedPool, address: returnedBase,
        comparison_context: [{...row, best_pair_address: returnedPool, address: returnedBase}]});
      answer.market_selection.requested.pool_id = returnedPool;
      Object.assign(answer.pool_link_context, {base_address: returnedBase, quote_address: returnedBase === base ? quote : base});
      next.resolve(changed); await tick();
      assert.doesNotMatch(session.text(), /Current estimate|Base token:|Baseline saved/);
      assert.match(session.text(), /No new observation/);
      assert.equal(session.saved.get(key), saved);
    }
    const [marked] = JSON.parse(saved);
    for (const conflicting of [{...marked, best_pair_address: secondPool}, {...marked, address: quote}]) {
      const session = boot(new Map([[key, JSON.stringify([marked, conflicting])]]));
      check(session, pool.toLowerCase());
      assert.equal(session.requests.length, 0);
      assert.match(session.text(), /saved observations disagree/i);
    }
  },
  async 'a corrupted saved pool label cannot send another market observation'() {
    const row = replies[0].result.structuredContent.comparison_context[0];
    const other = '0x' + 'ac'.repeat(20);
    for (const stored of [
      {...row, pool_link_id: other},
      {...row, best_pair_address: 'x', pool_link_id: 'x'},
      {...row, best_pair_chain: 'solana', best_pair_address: '0'.repeat(44), pool_link_id: '0'.repeat(44)}
    ]) {
      const b = boot(new Map([[key, JSON.stringify([stored])]]));
      b.nodes.addr.value = 'https://dexscreener.com/base/' + other; b.nodes.addr.fire('input');
      assert.deepEqual(b.click(false).body.params.arguments.comparison_context, []);
      assert.equal(b.saved.size, 0);
    }
  },
  async 'token buys and sells stay with each market and require complete measured windows'() {
    const b = boot(), reply = plain(replies[0]), row = reply.result.structuredContent;
    row.trade_activity = {trades_last_1h: 8, trades_prior_5h: 11};
    row.target_token_trades = {buys_last_1h: 0, sells_last_1h: 8, buys_prior_5h: 7, sells_prior_5h: 4};
    row.market_comparison = {status: 'available', chain: 'base', source: 'dexscreener',
      eligible_other_markets: 1, shown_other_markets: 1, markets: [
        {role: 'other', pool_id: '0x' + 'bc'.repeat(20), liquidity_usd: 777,
          trade_activity: {trades_last_1h: 3, trades_prior_5h: 11},
          target_token_trades: {buys_last_1h: 2, sells_last_1h: 1, buys_prior_5h: 8, sells_prior_5h: 3}}]};
    b.click().resolve(reply); await tick();
    const [primary, comparison] = b.text().split('Compare markets');
    assert.match(primary, /queried token/i);
    assert.match(primary, /0 buys[^<]*8 sells/i);
    assert.match(primary, /7 buys[^<]*4 sells/i);
    assert.match(primary, /your wallet|a particular wallet/i);
    assert.match(comparison, /2 buys[^<]*1 sell\b/i);
    assert.match(comparison, /8 buys[^<]*3 sells/i);
    assert.doesNotMatch(comparison, /0 buys/);
    delete row.market_comparison;
    for (const invalid of ['0', 2, null]) {
      row.target_token_trades.buys_last_1h = invalid;
      b.click().resolve(reply); await tick();
      assert.match(b.text(), /Last 1 hour: 8/);
      assert.doesNotMatch(b.text(), /[0-9] buys/i);
    }
  },
  async 'a verified alternative can be selected, rechecked again and released back to automatic selection'() {
    const b = boot(), reply = plain(replies[0]), value = reply.result.structuredContent;
    const pool = '0x' + 'ef'.repeat(32);
    const ref = {chain: 'base', source: 'dexscreener', pool_id: pool, dex: 'uniswap'};
    value.market_comparison = {status: 'available', chain: 'base', source: 'dexscreener',
      eligible_other_markets: 1, shown_other_markets: 1, markets: [
        {role: 'current', pool_id: value.best_pair_address, dex: 'aerodrome', liquidity_usd: 40000, price_usd: 1},
        {role: 'other', pool_id: pool, dex: 'uniswap', liquidity_usd: 25080, price_usd: 0.9986}
      ]};
    b.click().resolve(reply); await tick();
    assert.match(b.text(), /Recheck this market/);
    assert.equal(b.requests.length, 1);
    const saved = b.saved.get(key);
    const choose = (selector, target) => b.nodes['liquidity-result'].fire('click', {
      target: {closest: s => s === selector ? target : null}, preventDefault() {}
    });
    choose('button[data-market-index]', {dataset: {marketIndex: '1'}});
    assert.equal(b.requests.length, 2);
    const second = b.requests.at(-1);
    assert.deepEqual(second.body.params.arguments.market_ref, ref);
    assert.equal(second.body.params.arguments.chain_hint, 'base');
    const missing = plain(reply), observation = missing.result.structuredContent;
    delete observation.best_pair_address; delete observation.liquidity_usd;
    Object.assign(observation, {status: 'unavailable', comparison: {reason: 'unusable_response'},
      market_comparison: {status: 'unavailable', reason: 'no_usable_market'},
      market_selection: {status: 'unavailable', reason: 'market_not_observed', requested: ref}});
    second.resolve(missing); await tick();
    assert.match(b.text(), /Could not confirm the requested market/);
    assert.ok(b.text().includes(pool));
    assert.deepEqual(JSON.parse(b.saved.get(key)).observations, JSON.parse(saved));
    const third = b.click(false);
    assert.deepEqual(third.body.params.arguments.market_ref, ref);
    third.resolve(missing); await tick();
    choose('button[data-market-auto]', {});
    assert.equal(b.requests.length, 4);
    assert.equal('market_ref' in b.requests.at(-1).body.params.arguments, false);
  },
  async 'a matched pool explains why its reported depth could not be used'() {
    const b = boot(), first = plain(replies[0]), value = first.result.structuredContent;
    const ref = {chain: 'base', source: value.source, pool_id: value.best_pair_address, dex: 'uniswap'};
    value.market_comparison = {status: 'available', chain: ref.chain, source: ref.source,
      eligible_other_markets: 0, shown_other_markets: 0, markets: [
        {role: 'current', pool_id: ref.pool_id, dex: ref.dex, liquidity_usd: 32124.75}]};
    b.click().resolve(first); await tick();
    const saved = b.saved.get(key);
    b.nodes['liquidity-result'].fire('click', {
      target: {closest: s => s === 'button[data-market-index]' ? {dataset: {marketIndex: '0'}} : null},
      preventDefault() {}
    });
    const recheck = b.requests.at(-1), unpriced = plain(first), result = unpriced.result.structuredContent;
    assert.deepEqual(recheck.body.params.arguments.market_ref, ref);
    Object.assign(result, {status: 'unpriced', liquidity_usd: null, market_selection: {status: 'matched', requested: ref},
      market_comparison: {status: 'unavailable'}, comparison: {reason: 'unusable_response'},
      unpriced_reason: 'no_independently_priced_reserve',
      note: 'The provider reported a USD estimate. Neither reserve asset could be priced independently.'});
    recheck.resolve(unpriced); await tick();
    assert.match(b.text(), /provider reported.*reserve.*independent/i);
    assert.doesNotMatch(b.text(), /32,?124|Estimated change:/);
    assert.deepEqual(JSON.parse(b.saved.get(key)).observations, JSON.parse(saved));
    delete result.unpriced_reason;
    result.note = 'No usable USD liquidity estimate for the requested market.';
    b.click(false).resolve(unpriced); await tick();
    assert.match(b.text(), /No USD liquidity estimate/);
    assert.doesNotMatch(b.text(), /reserve.*independent/i);
  },
  async 'market comparison uses one request and keeps only the primary in history'() {
    const b = boot(), reply = plain(replies[0]), value = reply.result.structuredContent;
    const pool = '0x' + 'ab'.repeat(20);
    const market = '0x' + 'bc'.repeat(20) + '-0x' + 'cd'.repeat(20) + '-0x' + 'de'.repeat(20);
    value.market_comparison = {status: 'available', chain: 'base', source: 'dexscreener',
      eligible_other_markets: 4, shown_other_markets: 2, markets: [
        {role: 'current', pool_id: value.best_pair_address, dex: 'aerodrome', liquidity_usd: 40000,
          price_usd: 0.002, trade_activity: {trades_last_1h: 0, trades_prior_5h: 0},
          market_retrieved_at: '2026-11-19T17:00:00Z'},
        {role: 'other', pool_id: pool, dex: 'uniswap', liquidity_usd: 17704, price_usd: 0.002,
          paired_asset: {address: '0x' + 'cd'.repeat(20), symbol: 'USD<img>'},
          liquidity_reserve_check: 'not_checkable', market_retrieved_at: null},
        {role: 'other', market_id: market, dex: 'balancer', liquidity_usd: 44, price_usd: null,
          market_retrieved_at: '2026-11-19T17:01:00Z', served_stale: true}
      ]};
    const sent = b.click();
    assert.equal(sent.body.params.arguments.include_other_markets, true);
    sent.resolve(reply); await tick();
    const html = b.text();
    assert.match(html, /<details\b[^>]*>\s*<summary>Compare markets<\/summary>/);
    assert.match(html, /2 of 4 eligible other markets/);
    assert.match(html, /Current market/); assert.match(html, /Other market/);
    assert.match(html, /Last 1 hour: 0/); assert.match(html, /Prior 5 hours: 0/);
    assert.match(html, /Target token price: (?:&lt;\$0\.01|\$0\.002)/);
    assert.match(html, /reserve amounts were not checked/);
    assert.match(html, /USD&lt;img&gt;/); assert.doesNotMatch(html, /<img/);
    assert.ok(html.includes(pool) && html.includes(market));
    assert.match(html, /2026-11-19T17:01:00Z/); assert.match(html, /cached/i);
    assert.deepEqual(JSON.parse(b.saved.get(key)), value.comparison_context);
    assert.equal(b.requests.length, 1);
  },
  async 'unavailable market comparison does not imply zero other markets'() {
    const b = boot(), reply = plain(replies[0]);
    reply.result.structuredContent.market_comparison = {status: 'unavailable', reason: 'current_identity_unconfirmed'};
    b.click().resolve(reply); await tick();
    assert.match(b.text(), /Compare markets/);
    assert.match(b.text(), /could not verify the current market identity/i);
    assert.doesNotMatch(b.text(), /0 eligible other markets/);
  },
  async 'stablecoin market prices keep the significant digits supplied by the API'() {
    const b = boot(), reply = plain(replies[0]), value = reply.result.structuredContent;
    value.market_comparison = {status: 'available', chain: 'base', source: 'dexscreener',
      eligible_other_markets: 2, shown_other_markets: 2,
      markets: [0.9993, 0.9986, 0.9987].map((price, index) => ({
        role: index ? 'other' : 'current', pool_id: '0x' + String(index + 1).repeat(40),
        liquidity_usd: 17704, price_usd: price, market_retrieved_at: null
      }))};
    b.click().resolve(reply); await tick();
    assert.ok(['$0.9993', '$0.9986', '$0.9987'].every(price => b.text().includes('Target token price: ' + price)));
    assert.match(b.text(), /Liquidity estimate: \$17,704/);
  },
  async 'an ordinary pool shows the real trading venue independently of its provider'() {
    const b = boot(), value = venueReply.result.structuredContent;
    b.nodes.addr.value = value.address;
    b.nodes.chain.value = 'base'; b.nodes.chain.fire('change');
    b.click(false).resolve(venueReply); await tick();
    assert.match(b.text(), /Trading venue: pancakeswap-infinity-clmm-base/);
    assert.match(b.text(), /Provider: coingecko/);
    assert.ok(b.text().includes(value.best_pair_address));
  },
  async 'trade windows belong to the returned market and stale activity is explicitly cached'() {
    const b = boot(), [a, next, stale] = activityReplies;
    b.nodes.addr.value = a.result.structuredContent.address;
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change');
    b.click(false).resolve(a); await tick();
    assert.match(b.text(), /total trades for this market \(buys \+ sells\)/i);
    assert.match(b.text(), /non-overlapping windows/i);
    assert.match(b.text(), /Last 1 hour: 4/);
    assert.match(b.text(), /Prior 5 hours: 0/);
    assert.doesNotMatch(b.text(), /reserve amounts (?:were )?(?:not )?checked/i);
    const before = b.click(false);
    assert.deepEqual(before.body.params.arguments.comparison_context, a.result.structuredContent.comparison_context);
    before.resolve(next); await tick();
    assert.match(b.text(), /Current estimate: \$1,207,330/);
    assert.match(b.text(), /Selected market changed/);
    assert.match(b.text(), /total trades for this pool \(buys \+ sells\)/i);
    assert.match(b.text(), /Last 1 hour: 11/);
    assert.match(b.text(), /Prior 5 hours: 17/);
    assert.match(b.text(), /Provider estimate\. Pool reserve amounts were not checked\./);
    assert.doesNotMatch(b.text(), /Last 1 hour: 4/);
    b.click(false).resolve(stale); await tick();
    assert.match(b.text(), /at the cached observation/i);
    assert.match(b.text(), /Last 1 hour: 11/);
    assert.match(b.text(), /Cached fallback is stale/);
    assert.equal(b.requests.length, 3);
  },
  async 'two real zero counts stay zero on the returned network and malformed fields never supply zero'() {
    const b = boot(), reply = plain(activityReplies[3]), row = reply.result.structuredContent;
    b.nodes.addr.value = row.address;
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change');
    row.network_selection = {status: 'different', requested_chain: 'ethereum', returned_chain: 'base'};
    b.click(false).resolve(reply); await tick();
    assert.match(b.text(), /Market data below is for base/);
    assert.match(b.text(), /Estimate on base: \$19,930,100/);
    assert.match(b.text(), /Last 1 hour: 0/);
    assert.match(b.text(), /Prior 5 hours: 0/);
    assert.match(b.text(), /Pool reserve amounts were not checked/);
    assert.match(b.text(), /No liquidity change calculated for ethereum/);
    row.trade_activity = {trades_last_1h: 0, trades_prior_5h: '0'};
    b.click(false).resolve(reply); await tick();
    assert.match(b.text(), /Last 1 hour: 0/);
    assert.match(b.text(), /Prior 5 hours: Unavailable/);
    row.trade_activity = {trades_last_1h: -1, trades_prior_5h: 1.5};
    row.status = 'unpriced'; row.liquidity_usd = null;
    b.click(false).resolve(reply); await tick();
    assert.doesNotMatch(b.text(), /Last 1 hour|Prior 5 hours|Pool reserve amounts/);
    delete row.trade_activity;
    row.status = 'ok'; row.liquidity_usd = 19930100;
    row.liquidity_reserve_check = 'other';
    b.click(false).resolve(reply); await tick();
    assert.doesNotMatch(b.text(), /Last 1 hour|Prior 5 hours|Pool reserve amounts/);
  },
  async 'eight unrelated estimates leave room for the latest unpriced market and reload target'() {
    const old = replies[0].result.structuredContent.comparison_context[0];
    const filled = Array.from({length: 8}, (_, i) => ({...old,
      address: '0x' + String(i + 1).padStart(40, '0'),
      checked_at: '2026-11-01T00:00:0' + i + 'Z'}));
    const b = boot(new Map([[key, JSON.stringify(filled)]]));
    const [a1, next, a2] = balancerUnpricedReplies;
    const target = a1.result.structuredContent.address;
    b.nodes.addr.value = target;
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change');
    b.click(false).resolve(a1); await tick();
    const reopened = boot(b.saved);
    assert.equal(reopened.nodes.addr.value, target);
    assert.equal(reopened.nodes.chain.value, 'ethereum');
    assert.equal(JSON.parse(b.saved.get(key)).length, 8);
    const nextRequest = reopened.click(false);
    assert.deepEqual(nextRequest.body.params.arguments.comparison_context, a1.result.structuredContent.comparison_context);
    nextRequest.resolve(next); await tick();
    assert.match(reopened.text(), /Selected market changed/);
    assert.doesNotMatch(reopened.text(), /Estimated change/);
    const back = reopened.click(false);
    assert.deepEqual(back.body.params.arguments.comparison_context, next.result.structuredContent.comparison_context);
    back.resolve(a2); await tick();
    assert.match(reopened.text(), /Selected market changed/);
    assert.doesNotMatch(reopened.text(), /Estimated change/);
    assert.equal(JSON.parse(b.saved.get(key)).length, 8);
  },
  async 'a fresh unpriced market keeps its oldest dollar baseline when eight observations are saved'() {
    const [a, unpriced, priced] = balancerRecoveryReplies;
    const [baseline] = a.result.structuredContent.comparison_context;
    const old = replies[0].result.structuredContent.comparison_context[0];
    const unrelated = Array.from({length: 7}, (_, i) => ({...old,
      address: '0x' + String(i + 1).padStart(40, '0'),
      checked_at: '2026-11-28T03:00:0' + (i + 1) + 'Z'}));
    const b = boot(new Map([[key, JSON.stringify([baseline, ...unrelated])]]));
    b.nodes.addr.value = baseline.address;
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change');
    const query = b.click(false);
    assert.deepEqual(query.body.params.arguments.comparison_context, [baseline]);
    query.resolve(unpriced); await tick();
    assert.match(b.text(), /No USD liquidity estimate/);
    assert.equal(JSON.parse(b.saved.get(key)).length, 8);
    const reopened = boot(b.saved), next = reopened.click(false);
    assert.deepEqual(next.body.params.arguments.comparison_context, unpriced.result.structuredContent.comparison_context);
    next.resolve(priced); await tick();
    assert.ok(reopened.text().includes(baseline.checked_at));
    assert.match(reopened.text(), /Estimated change: \+\$3,313/);
  },
  async 'unpriced Balancer markets keep their IDs and an earlier dollar baseline across reloads'() {
    const b = boot(), [a, next, unpricedA, back] = balancerReplies;
    const first = a.result.structuredContent, second = next.result.structuredContent;
    b.nodes.addr.value = first.address;
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change');
    b.click(false).resolve(a); await tick();
    b.click(false).resolve(next); await tick();
    assert.match(b.text(), /Selected market changed/);
    assert.match(b.text(), /No USD liquidity estimate/);
    assert.ok(b.text().includes(second.best_pair_market_id));
    assert.doesNotMatch(b.text(), /Estimated change/);
    b.click(false).resolve(unpricedA); await tick();
    const reopened = boot(b.saved), request = reopened.click(false);
    const saved = request.body.params.arguments.comparison_context;
    assert.ok(saved.some(row => row.best_pair_market_id === first.best_pair_market_id && row.liquidity_usd === 19952));
    assert.ok(saved.some(row => row.status === 'unpriced' && row.liquidity_usd === null));
    request.resolve(back); await tick();
    assert.match(reopened.text(), /Estimated change: \+\$3,313/);
  },
  async 'Curve market ID is shown in full and carried unchanged by a browser recheck'() {
    const b = boot();
    const first = curveReplies[0].result.structuredContent;
    const id = first.best_pair_market_id;
    b.nodes.addr.value = first.address;
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change');
    b.click(false).resolve(curveReplies[0]); await tick();
    assert.match(b.text(), /DexScreener market ID/);
    assert.ok(b.text().includes(id));
    const saved = JSON.parse(b.saved.get(key));
    assert.equal(saved[0].best_pair_market_id, id);
    assert.equal('best_pair_address' in saved[0], false);
    const reopened = boot(b.saved), next = reopened.click(false);
    assert.deepEqual(next.body.params.arguments.comparison_context, saved);
    next.resolve(curveReplies[1]); await tick();
    assert.match(reopened.text(), /Estimated change: \$0/);
    assert.ok(reopened.text().includes(id));
  },
  async 'a verified Curve market zero is displayed as an observed estimate and can compare to zero'() {
    const b = boot();
    const firstZero = curveReplies[2].result.structuredContent;
    b.nodes.addr.value = firstZero.address;
    b.nodes.chain.value = 'ethereum'; b.nodes.chain.fire('change');
    b.click(false).resolve(curveReplies[2]); await tick();
    b.click(false).resolve(curveReplies[3]); await tick();
    assert.match(b.text(), /Current estimate: \$0/);
    assert.match(b.text(), /The provider reported zero liquidity for this market/);
    assert.match(b.text(), /Estimated change: \$0/);
    assert.doesNotMatch(b.text(), /No pool-specific zero was available/);
  },
  async 'a rate-limited optional read keeps liquidity and offers a manual recheck'() {
    const b = boot();
    b.nodes.addr.value = limitedReply.result.structuredContent.address;
    b.nodes.chain.value = 'base'; b.nodes.chain.fire('change');
    b.nodes[balanceOption].checked = true;
    b.click(false).resolve(limitedReply); await tick();
    assert.match(b.text(), /Current estimate: \$80,000/);
    assert.match(b.text(), /public node.*rate limit/i);
    assert.match(b.text(), /recheck.*manually/i);
    assert.equal(b.requests.length, 1);
  },
  async 'fixed-block balances are explicit, scoped and excluded from saved market history'() {
    const b = boot();
    assert.match(html, /<input\b(?=[^>]*\bid="include-known-address-balances")(?=[^>]*\btype="checkbox")(?![^>]*\schecked\b)[^>]*>/);
    assert.equal(b.nodes[balanceOption].checked, false);
    const normal = b.click();
    assert.equal('include_known_address_balances' in normal.body.params.arguments, false);
    normal.resolve(replies[0]); await tick();
    b.nodes[balanceOption].checked = true; b.nodes[balanceOption].fire('change');
    assert.equal(b.requests.length, 1);
    const query = b.click();
    assert.equal(query.body.params.arguments.include_known_address_balances, true);
    const reply = knownAddressesReply();
    query.resolve(reply); await tick();
    assert.match(b.text(), /Known address balances/i);
    assert.match(b.text(), /Block[^\n]+262/i);
    assert.match(b.text(), /25\.000000%/);
    assert.match(b.text(), /0\.000000%/);
    assert.match(b.text(), /&lt;0\.000001%/);
    assert.doesNotMatch(b.saved.get(key), /known_address_balances|total_supply_raw|40000000000000000/);
    b.nodes[balanceOption].checked = false; b.nodes[balanceOption].fire('change');
    assert.doesNotMatch(b.text(), /Known address balances|25\.000000%/i);
  },
  async 'changed forms and conflicting response identity suppress the opt-in observation'() {
    for (const changed of ['address', 'network', 'response token', 'response chain', 'response pool']) {
      const b = boot(), reply = knownAddressesReply();
      b.nodes[balanceOption].checked = true; b.nodes[balanceOption].fire('change');
      const request = b.click();
      const reading = reply.result.structuredContent.known_address_balances;
      if (changed === 'address') {
        b.nodes.addr.value = '0x' + 'ef'.repeat(20); b.nodes.addr.fire('input');
      } else if (changed === 'network') {
        b.nodes.chain.value = 'bsc'; b.nodes.chain.fire('change');
      } else if (changed === 'response token') reading.address = '0x' + 'ef'.repeat(20);
      else if (changed === 'response chain') reading.chain = 'bsc';
      else reading.pool_id = '0x' + 'ef'.repeat(20);
      request.resolve(reply); await tick();
      assert.doesNotMatch(b.text(), /25\.000000%/);
      assert.equal(b.nodes['liquidity-go'].disabled, false);
    }
  },
  async 'a balance cannot be rendered as a pool without an addressable selected pool'() {
    for (const invalid of [null, '0x' + 'cd'.repeat(32)]) {
      const b = boot(), reply = knownAddressesReply(), value = reply.result.structuredContent;
      const reading = value.known_address_balances;
      reading.pool_id = invalid;
      if (invalid === null) {
        delete value.best_pair_address;
        delete reading.balances.pool.address;
      } else {
        value.best_pair_address = invalid;
        reading.balances.pool.address = invalid;
      }
      b.nodes[balanceOption].checked = true;
      b.click().resolve(reply); await tick();
      assert.doesNotMatch(b.text(), /25\.000000%/);
      assert.match(b.text(), /0\.000000%/);
    }
  },
  async 'three actual MCP replies survive reopening and source alternation'() {
    const saved = new Map(); let expected = [];
    for (let i = 0; i < replies.length; i++) {
      const b = boot(saved); assert.equal(b.requests.length, 0);
      if (i > 0) {
        assert.equal(b.nodes.addr.value, replies[0].result.structuredContent.address);
        assert.equal(b.nodes.chain.value, 'base');
      }
      const q = b.click(i === 0);
      assert.equal(q.body.params.name, 'get_token_liquidity');
      assert.equal(q.url, 'https://vetagent.dev/mcp');
      assert.equal(q.options.headers['X-MCP-Client'], 'vetagent-landing-demo');
      assert.equal(q.body.params.arguments.chain_hint, 'base');
      assert.deepEqual(q.body.params.arguments.comparison_context, expected);
      q.resolve(replies[i]); await tick();
      expected = replies[i].result.structuredContent.comparison_context;
      assert.ok(Array.isArray(expected)); assert.ok(expected.length <= 8);
      assert.deepEqual(JSON.parse(saved.get(key)), expected);
      assert.equal(b.nodes['liquidity-go'].disabled, false);
      if (i === 0) assert.match(b.text(), /baseline/i);
      if (i === 1) assert.match(b.text(), /source|provider/i);
      if (i === 2) {
        assert.match(b.text(), /366,?200/); assert.match(b.text(), /-/);
        assert.match(b.text(), /2026-11-19T16:09:07Z/);
        assert.match(b.text(), /2026-11-19T16:54:56Z/);
      }
    }
    assert.match(html, /in this browser/i); assert.match(html, /No.*server.side history/i);
  },
  async 'same-pool rechecks preserve cents, small change direction and real zero'() {
    const saved = new Map();
    const shown = [];
    for (const reply of precisionReplies) {
      const b = boot(saved);
      const query = b.click();
      assert.deepEqual(query.body.params.arguments.comparison_context, JSON.parse(saved.get(key) || '[]'));
      query.resolve(reply); await tick();
      shown.push(b.text());
      assert.deepEqual(JSON.parse(b.saved.get(key)), reply.result.structuredContent.comparison_context);
    }
    assert.match(shown[0], /Current estimate: \$0\.10<\/div>/);
    assert.match(shown[1], /Last comparable dexscreener estimate: \$0\.10 at /);
    assert.match(shown[1], /Estimated change: increase of less than \$0\.01<\/div>/);
    assert.match(shown[2], /Estimated change: -\$0\.10<\/div>/);
    assert.match(shown[3], /Last comparable dexscreener estimate: less than \$0\.01 at /);
    assert.match(shown[3], /After: less than \$0\.01 at /);
    assert.match(shown[3], /Current estimate: less than \$0\.01<\/div>/);
    assert.match(shown[3], /Estimated change: decrease of less than \$0\.01<\/div>/);
    assert.match(shown[4], /Estimated change: \$0<\/div>/);
    assert.match(shown[5], /Current estimate: \$0<\/div>/);
    assert.match(shown[5], /reported zero liquidity for this pool/i);
    assert.match(shown[5], /Estimated change: decrease of less than \$0\.01/);
    assert.match(shown[6], /Current estimate: Unavailable<\/div>/);
    assert.doesNotMatch(shown[6], /Estimated change:/);
    assert.match(shown[7], /Estimated change: \$0<\/div>/);
    assert.match(shown[8], /Estimated change: increase of less than \$0\.01/);
    assert.match(shown[9], /No trading pair was found/i);
    assert.doesNotMatch(shown[9], /Current estimate: \$0|Estimated change:/);
    assert.match(shown[10], /No pool-specific zero/i);
    assert.doesNotMatch(shown[10], /Current estimate: \$0|Estimated change:/);
  },
  async 'another network is clearly labelled and its comparison is never rendered for the selected network'() {
    for (const [lookup, message] of [['empty', /returned no pools for base/i],
                                     ['unconfirmed', /could not confirm pools on base/i]]) {
      const b = boot(), reply = plain(replies[2]);
      const result = reply.result.structuredContent;
      result.network_selection = {requested_chain: 'base', returned_chain: 'ethereum',
        status: 'different', lookup};
      result.best_pair_chain = 'ethereum';
      b.click().resolve(reply); await tick();
      assert.match(b.text(), /Market data below is for ethereum/i);
      assert.match(b.text(), message);
      assert.match(b.text(), /Estimate on ethereum: \$85,946,000/i);
      assert.doesNotMatch(b.text(), /Estimated change:|Last comparable|366,200/);
    }
  },
  async 'reopening keeps the chosen BSC baseline after a fallback Ethereum snapshot'() {
    const row = {...plain(replies[0].result.structuredContent.comparison_context[0]), best_pair_chain: 'bsc'};
    const saved = new Map([[key, JSON.stringify([row])]]), b = boot(saved);
    const query = b.click(false);
    assert.equal(query.body.params.arguments.chain_hint, 'bsc');
    assert.deepEqual(query.body.params.arguments.comparison_context, [row]);
    const reply = plain(replies[0]), result = reply.result.structuredContent;
    result.network_selection = {requested_chain: 'bsc', returned_chain: 'ethereum',
      status: 'different', lookup: 'empty'};
    result.best_pair_chain = 'ethereum';
    result.comparison = {status: 'not_comparable', reason: 'different_network'};
    result.comparison_context = [row];
    query.resolve(reply); await tick();
    assert.match(b.text(), /Market data below is for ethereum/i);
    assert.deepEqual(JSON.parse(saved.get(key)), [row]);
    const reopened = boot(saved);
    assert.equal(reopened.nodes.chain.value, 'bsc');
    assert.equal(reopened.requests.length, 0);
  },
  async 'clearing returns to the first-use target and reopening never queries automatically'() {
    const row = plain(replies[0].result.structuredContent.comparison_context[0]);
    const saved = new Map([[key, JSON.stringify([row])]]), b = boot(saved);
    assert.equal(b.requests.length, 0); assert.equal(b.nodes.addr.value, row.address);
    b.nodes['liquidity-clear'].fire('click');
    const firstUse = boot(saved);
    assert.equal(firstUse.requests.length, 0);
    assert.equal(b.nodes.addr.value, firstUse.nodes.addr.value);
    assert.equal(b.nodes.chain.value, firstUse.nodes.chain.value);
    assert.equal(firstUse.nodes.chain.value, 'ethereum');
    b.nodes.addr.value = row.address; b.nodes.addr.fire('input');
    assert.equal(b.nodes.chain.value, '');
    assert.notEqual(firstUse.nodes.addr.value, row.address);
  },
  async 'clear invalidates an in-flight reply and leaves the risk demo usable'() {
    const b = boot(); const q = b.click();
    b.nodes['liquidity-clear'].fire('click');
    const cleared = b.text(); q.resolve(replies[0]); await tick();
    assert.equal(b.text(), cleared); assert.equal(b.saved.size, 0);
    assert.equal(b.nodes['liquidity-go'].disabled, false);
    b.nodes.go.fire('click');
    assert.equal(b.requests.at(-1).body.params.name, 'assess_token_risk');
    assert.equal(b.nodes.verdict.innerHTML.includes('Running live checks'), true);
  },
  async 'only the current token leaves browser storage with chain-aware address case'() {
    const row = plain(replies[0].result.structuredContent.comparison_context[0]);
    const other = {...row, address: '0x' + 'ab'.repeat(20)};
    const sol = {...row, best_pair_chain: 'solana', address: 'So11111111111111111111111111111111111111112',
      best_pair_address: 'So11111111111111111111111111111111111111112'};
    const b = boot(new Map([[key, JSON.stringify([row, other, sol])]]));
    b.nodes.addr.value = other.address.toUpperCase().replace('0X', '0x'); b.nodes.chain.value = 'base';
    b.nodes['liquidity-go'].fire('click');
    assert.deepEqual(b.requests[0].body.params.arguments.comparison_context, [other]);
    const reply = plain(replies[0]); reply.result.structuredContent.comparison_context = [other];
    b.requests[0].resolve(reply); await tick();
    assert.equal(JSON.parse(b.saved.get(key)).length, 3, 'other local token baselines must survive merging');
    b.nodes.addr.value = sol.address.toLowerCase(); b.nodes.chain.value = 'solana';
    b.nodes['liquidity-go'].fire('click');
    assert.deepEqual(b.requests[1].body.params.arguments.comparison_context, []);
    b.nodes.addr.value = sol.address; b.nodes['liquidity-go'].fire('click');
    assert.deepEqual(b.requests[2].body.params.arguments.comparison_context, [sol]);
  },
  async 'older liquidity replies and failures cannot overwrite newer output or storage'() {
    for (const failure of [false, true]) {
      const b = boot(); const old = b.click(), latest = b.click();
      latest.resolve(replies[2]); await tick();
      const text = b.text(), saved = b.saved.get(key);
      if (failure) old.reject(Error('old failure')); else old.resolve(replies[0]);
      await tick(); assert.equal(b.text(), text); assert.equal(b.saved.get(key), saved);
    }
  },
  async 'merging a ninth token keeps eight local observations and discloses eviction'() {
    const row = plain(replies[0].result.structuredContent.comparison_context[0]);
    const older = Array.from({length: 8}, (_, i) => ({...row,
      address: '0x' + (i + 1).toString(16).padStart(40, '0'), checked_at: '2026-11-18T00:00:0' + i + 'Z'}));
    const b = boot(new Map([[key, JSON.stringify(older)]]));
    const q = b.click(); assert.deepEqual(q.body.params.arguments.comparison_context, []);
    q.resolve(replies[0]); await tick();
    const saved = JSON.parse(b.saved.get(key));
    assert.equal(saved.length, 8); assert.ok(saved.some(r => r.address === row.address));
    assert.ok(!saved.some(r => r.address === older[0].address));
    assert.match(b.text(), /dropped/i);
  },
  async 'corrupt and unavailable storage are visible and do not stop a recheck'() {
    for (const raw of ['bad JSON', '{}', JSON.stringify(Array(9).fill({})), 'x'.repeat(9000)]) {
      const b = boot(new Map([[key, raw]])); const q = b.click();
      assert.deepEqual(q.body.params.arguments.comparison_context, []);
      q.resolve(replies[0]); await tick(); assert.match(b.text(), /reset|invalid|discard/i);
    }
    const b = boot(new Map(), true); b.click().resolve(replies[0]); await tick();
    assert.match(b.text(), /storage.*unavailable|page closes/i);
    b.nodes['liquidity-clear'].fire('click'); assert.match(b.text(), /could not clear/i);
  },
  async 'pool changes disclose both facts and upstream text is escaped'() {
    const b = boot(), reply = plain(replies[2]);
    reply.result.structuredContent.comparison.pool_transition = {status: 'changed',
      previous_pool_address: '<img src=x>', previous_checked_at: '2026-11-19T16:54:34Z'};
    reply.result.structuredContent.comparison.baseline_is_latest_observation = false;
    b.click().resolve(reply); await tick();
    assert.match(b.text(), /pool changed/i); assert.match(b.text(), /older.*baseline|older.*observation/i);
    assert.match(b.text(), /&lt;img/); assert.doesNotMatch(b.text(), /<img/);
  }
};
(async () => {
  let failed = 0;
  for (const [name, test] of Object.entries(cases)) {
    try { await test(); console.log('PASS ' + name); }
    catch (e) { failed++; console.log('FAIL ' + name + ': ' + e.message); }
  }
  console.log(`${Object.keys(cases).length - failed} passed, ${failed} failed`);
  process.exitCode = failed ? 1 : 0;
})();
