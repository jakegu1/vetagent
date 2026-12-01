// Execute the served inline scripts and the public Python example without network access.
const assert = require('node:assert/strict');
const {spawnSync} = require('node:child_process');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');

const pages = JSON.parse(readFileSync(0, 'utf8'));
const tick = () => new Promise(resolve => setImmediate(resolve));
const address = '0x' + 'Ab'.repeat(20);
const other = '0x' + 'cd'.repeat(20);
const pool = '0x' + '12'.repeat(20);
const alternate = '0x' + '34'.repeat(20);
const ref = {chain: 'base', source: 'dexscreener', pool_id: pool, dex: 'uniswap'};
const suggestion = {...ref, pool_id: alternate};
const historyKey = 'vetagent.liquidity.v1';
const checkedAt = '2026-11-30T12:30:00Z';
const observation = {status: 'ok', address, best_pair_chain: 'base', source: 'dexscreener',
  checked_at: checkedAt, liquidity_usd: 50, best_pair_address: pool};
const activity = {trades_last_1h: 2, trades_prior_5h: 5};
const directions = {buys_last_1h: 1, sells_last_1h: 1, buys_prior_5h: 4, sells_prior_5h: 1};
const reading = {...observation, comparison_context: [observation],
  comparison: {reason: 'no_previous_observation'}, best_pair_dex: 'uniswap'};
const verdict = {address, risk_level: 'low', risk_score: 2, confidence: 1, evidence: {chain_searched: 'base'}};

function boot(name, stored = new Map()) {
  const html = pages[name], start = html.lastIndexOf('<script>');
  if (start < 0) return {html};
  const nodes = {}, requests = [];
  for (const match of html.matchAll(/<(?:div|form|input|select|button|section)\b([^>]*)>/g)) {
    const a = Object.fromEntries([...match[1].matchAll(/([\w-]+)="([^"]*)"/g)].map(x => [x[1], x[2]]));
    if (!a.id) continue;
    const events = {};
    nodes[a.id] = {value: a.value || '', checked: false, disabled: false,
      hidden: false, innerHTML: '', textContent: '', classList: {add() {}, remove() {}},
      addEventListener(type, fn) { events[type] = fn; },
      fire(type, event = {}) { events[type]?.({preventDefault() {}, ...event}); }};
  }
  const chosen = html.match(/<option\b(?=[^>]*\bselected\b)[^>]*value="([^"]*)"/);
  if (chosen && nodes.chain) nodes.chain.value = chosen[1];
  const sandbox = {
    document: {getElementById: id => nodes[id], querySelectorAll: () => []},
    localStorage: {getItem: k => stored.get(k) || null, setItem: (k, v) => stored.set(k, v),
      removeItem: k => stored.delete(k)},
    fetch(url, options) {
      return new Promise((resolve, reject) => requests.push({
        request: JSON.parse(options.body), url, headers: options.headers, reject,
        reply(value) { resolve({ok: true, status: 200,
          json: async () => ({result: {structuredContent: value}})}); },
        response(status, value, headers = {}) {
          resolve({ok: status >= 200 && status < 300, status,
            headers: {get: key => headers[key.toLowerCase()] ?? null}, json: async () => {
              if (typeof value === 'string') throw SyntaxError(value);
              return value;
            }});
        }
      }));
    }
  };
  sandbox.window = sandbox;
  vm.runInNewContext(html.slice(start + 8, html.lastIndexOf('</script>')), sandbox, {timeout: 1000});
  const edit = (addr, chain) => {
    if (addr !== undefined) { nodes.addr.value = addr; nodes.addr.fire('input'); }
    if (chain !== undefined) { nodes.chain.value = chain; nodes.chain.fire('change'); }
  };
  const assess = () => name === 'home' ? nodes.go.fire('click') : nodes.check.fire('submit');
  const liquidity = () => nodes['liquidity-go'].fire('click');
  const choose = (selector, attrs = {}) => nodes['liquidity-result'].fire('click', {
    target: {closest: candidate => candidate === selector ? {dataset: attrs} : null}
  });
  return {html, nodes, requests, stored, edit, assess, liquidity, choose,
    result: id => nodes[id].innerHTML};
}


function poolActions(b, action, index = 0) {
  const html = b.result('discovery-result');
  const buttons = Array.from(html.matchAll(/<button\b([^>]*)>/g), match => {
    const attrs = Object.fromEntries(Array.from(match[1].matchAll(/([\w-]+)="([^"]*)"/g), m => [m[1], m[2]]));
    return {poolAction: attrs['data-pool-action'], row: attrs['data-row'], list: attrs['data-list']};
  });
  return buttons.filter(item => item.poolAction === action && item.row === String(index));
}
function pressRow(b, action, index = 0) {
  const [dataset] = poolActions(b, action, index);
  assert.ok(dataset, action + ': expected action on row ' + index);
  const click = () => b.nodes['discovery-result'].fire('click', {target: {
    closest: selector => selector === 'button[data-pool-action]' ? {dataset} : null
  }});
  click();
  return click;
}
const original = {...ref, source: 'geckoterminal'};
function foundRow(market = original, token = address) {
  const args = {address: token, chain_hint: market.chain};
  const network = {ethereum: 'eth', polygon: 'polygon_pos', avalanche: 'avax'}[market.chain] || market.chain;
  return {name: 'Listed pool', pool_id: network + '_' + (market.pool_id || market.market_id), token_address: token,
    assessment_args: args, liquidity_args: {...args, market_ref: market}};
}
async function listed(rows, chain = 'base') {
  const b = boot('discovery');
  b.nodes['discovery-chain'].value = chain;
  b.nodes['discovery-listing'].value = 'trending';
  b.nodes['discovery-limit'].value = '10';
  b.nodes['discovery-form'].fire('submit');
  b.requests[0].reply({chain, status: 'ok', pools: rows});
  await tick();
  assert.equal(b.requests.length, 1);
  return b;
}
function receipt(market = original, token = address) {
  return {address: token, status: 'ok', best_pair_chain: market.chain, source: market.source,
    best_pair_address: market.pool_id, best_pair_dex: market.dex, market_retrieved_at: checkedAt,
    liquidity_usd: 742, market_selection: {status: 'matched', requested: market}};
}
const rowCases = {
  async 'scope does not claim completion from unsupported IDs, gaps or a rejected retry'() {
    const longID = '0x' + 'ad'.repeat(32);
    for (const [market, token, selection, extra] of [
      [{...original, pool_id: longID}, address, {adopted_response: 'default'}, {}],
      [{...original, chain: 'polygon'}, address, {adopted_response: 'default'}, {}],
      [{...original, chain: 'solana', pool_id: '2uF4Xh61rDwxnG9woyxsVQP7zuA6kLFpb3NvnRQeoiSd'},
        'So11111111111111111111111111111111111111112', {adopted_response: 'default'}, {}],
      [original, address, {adopted_response: 'none', retry: {accepted: false, reported_pool: pool}}, {}],
      [original, address, {adopted_response: 'retry', retry: {accepted: false}}, {}],
      [original, address, {adopted_response: 'default', reason: 'chain_conflict'}, {}],
      [original, address, {adopted_response: 'default'}, {data_gaps: [{dimension: 'sellability'}]}]
    ]) {
      const b = await listed([foundRow(market, token)], market.chain);
      pressRow(b, 'scope');
      b.requests[1].reply({address: token, risk_level: 'unknown', evidence: {chain_searched: market.chain,
        honeypot: {simulation_success: true}, pool_link_details: {reason: null, reported_chain: market.chain,
          reported_pool: pool, ...selection}, ...extra}});
      await tick();
      assert.doesNotMatch(b.result('discovery-result'), /provider reported.*(completion|completed)/i);
      assert.match(b.result('discovery-result'), /unverified/i);
    }
  },
  async 'separate rows can reuse a verified strict token assessment and compare their own pool'() {
    const b = await listed([foundRow(), foundRow({...original, pool_id: alternate})]);
    pressRow(b, 'scope', 0);
    b.requests[1].reply({...verdict, evidence: {chain_searched: 'base', honeypot: {simulation_success: true},
      pool_link_details: {reason: null, adopted_response: 'default', reported_chain: 'base', reported_pool: pool}}});
    await tick();
    pressRow(b, 'scope', 1);
    await tick();
    assert.equal(b.requests.length, 2);
    assert.match(b.result('discovery-result'), /same pool[\s\S]*different pool/i);
  },
  async 'exact pool handoff is optional, explicit, per row and preserves missing measurements'() {
    const missing = {...foundRow(), liquidity_args: undefined};
    const good = foundRow();
    const b = await listed([missing, good]);
    assert.equal(poolActions(b, 'recheck', 0).length, 0);
    const click = pressRow(b, 'recheck', 1);
    click();
    assert.equal(b.requests.length, 2);
    assert.deepEqual(b.requests[1].request.params, {name: 'get_token_liquidity', arguments: good.liquidity_args});
    assert.equal(b.requests[1].headers['X-MCP-Client'], 'vetagent-landing-demo');
    b.requests[1].reply({...receipt(), status: 'unpriced', liquidity_usd: null, trade_activity: activity});
    await tick();
    const result = b.result('discovery-result');
    assert.match(result, /Pool confirmed/i);
    assert.ok(result.includes(checkedAt) && result.includes('geckoterminal'));
    assert.match(result, /USD liquidity estimate: unavailable/i);
    assert.match(result, /Last 1 hour: 2/i);
    assert.doesNotMatch(result, /\$0\b/);
    pressRow(b, 'recheck', 1);
    b.requests[2].reply({...receipt(), status: 'drained', liquidity_usd: 0});
    await tick();
    assert.match(b.result('discovery-result'), /USD liquidity estimate: \$0/);
    assert.match(b.result('discovery-result'), /no new market data/i);
    assert.equal(b.stored.size, 0);
  },
  async 'conflicting token chain provider pool venue and Solana case never disclose foreign values'() {
    for (const delta of [{address: other}, {source: 'coingecko'}, {best_pair_chain: 'bsc'},
      {best_pair_address: alternate}, {best_pair_dex: null}, {best_pair_dex: 'other'},
      {market_selection: {status: 'matched', requested: {...original, dex: 'other'}}},
      {network_selection: {requested_chain: 'base', returned_chain: 'bsc', status: 'different'}}]) {
      const b = await listed([foundRow()]);
      pressRow(b, 'recheck');
      b.requests[1].reply({...receipt(), ...delta});
      await tick();
      assert.doesNotMatch(b.result('discovery-result'), /Pool confirmed|\$742|Check CoinGecko/i);
    }
    const sol = 'So11111111111111111111111111111111111111112';
    const solPool = '2uF4Xh61rDwxnG9woyxsVQP7zuA6kLFpb3NvnRQeoiSd';
    const market = {chain: 'solana', source: 'geckoterminal', pool_id: solPool};
    const badSol = await listed([foundRow(market, sol)], 'solana');
    pressRow(badSol, 'recheck');
    badSol.requests[1].reply({...receipt(market, sol), best_pair_address: solPool.replace('F', 'f')});
    await tick();
    assert.doesNotMatch(badSol.result('discovery-result'), /Pool confirmed|\$742/);
    const invalid = await listed([{...foundRow(), pool_id: 'bsc_' + pool},
      {...foundRow(), token_address: other}, {...foundRow(), pool_id: 'base_' + alternate}]);
    for (const i of [0, 1, 2]) assert.equal(poolActions(invalid, 'recheck', i).length, 0);
  },
  async 'only a bound source outage offers a single separate same-ID CoinGecko observation'() {
    const longID = '0x' + 'ab'.repeat(32);
    for (const market of [original, {...original, pool_id: longID}]) {
      const b = await listed([foundRow(market)]);
      pressRow(b, 'recheck');
      b.requests[1].reply({address, status: 'unavailable',
        market_selection: {status: 'unavailable', reason: 'source_unavailable', requested: market}});
      await tick();
      assert.equal(b.requests.length, 2);
      const second = {...market, source: 'coingecko'};
      const double = pressRow(b, 'alternate');
      double();
      assert.equal(b.requests.length, 3);
      assert.deepEqual(b.requests[2].request.params.arguments, foundRow(second).liquidity_args);
      b.requests[2].reply(receipt(second));
      await tick();
      const html = b.result('discovery-result');
      assert.match(html, /geckoterminal[\s\S]+source unavailable/i);
      assert.match(html, /separate observation[\s\S]+coingecko/i);
      assert.match(html, /Pool confirmed/i);
      assert.doesNotMatch(html, /Estimated change|price change|difference:|data-pool-action="alternate"/i);
    }
    for (const [reason, delta] of [['market_not_observed', {}], ['identity_unconfirmed', {}],
      ['source_unavailable', {address: other}], ['source_unavailable', {source: 'coingecko'}]]) {
      const b = await listed([foundRow()]);
      pressRow(b, 'recheck');
      b.requests[1].reply({address, status: 'unavailable', market_selection: {
        status: 'unavailable', reason, requested: original}, ...delta});
      await tick();
      assert.equal(poolActions(b, 'alternate').length, 0);
      if (reason === 'market_not_observed') assert.match(b.result('discovery-result'), /not observed/i);
    }
  },
  async 'old row actions and late replies cannot write after filter edits or replacement lists'() {
    for (const replace of [true, false]) {
      const b = await listed([foundRow()]);
      const oldClick = pressRow(b, 'recheck');
      if (replace) {
        b.nodes['discovery-form'].fire('submit');
        b.requests[2].reply({chain: 'base', status: 'ok', pools: [foundRow({...original, pool_id: alternate})]});
      } else {
        b.nodes['discovery-min-volume'].value = '400';
        b.nodes['discovery-min-volume'].fire('input');
      }
      await tick();
      oldClick();
      assert.equal(b.requests.length, replace ? 3 : 2);
      b.requests[1].reply(receipt());
      await tick();
      assert.doesNotMatch(b.result('discovery-result'), /Pool confirmed|\$742/);
    }
  },
  async 'risk explains adopted simulator evidence separately from the discovered pool and holder failures'() {
    for (const [reported, success, expected] of [[pool, true, /same pool/i],
      [alternate, true, /different pool/i], [pool, false, /same pool/i], [null, true, /unconfirmed/i]]) {
      const b = await listed([foundRow()]);
      pressRow(b, 'scope');
      assert.deepEqual(b.requests[1].request.params, {name: 'assess_token_risk', arguments: {
        address, chain_hint: 'base', require_requested_network: true, verbose: true}});
      b.requests[1].reply({...verdict, risk_level: 'medium', evidence: {...verdict.evidence,
        best_pair: {chain: 'base', pool_id: pool}, pool_link: 'same',
        pool_link_details: {reason: reported ? null : 'missing_pool', adopted_response: 'default', reported_chain: 'base',
          reported_pool: reported, requested_pool: pool, market_pool: pool},
        honeypot: {simulation_success: success, holder_analysis: {holders: 4, failed: 2, siphoned: 0}}}});
      await tick();
      const result = b.result('discovery-result');
      assert.match(result, expected);
      assert.match(result, /medium/i);
      assert.match(result, /2 of 4/i);
      if (reported && success) assert.match(result, /provider reported.*(completion|completed)/i);
      else assert.match(result, /unverified/i);
      assert.doesNotMatch(result, /safe to sell|can sell|sellable|guaranteed/i);
    }
    const b = await listed([foundRow()]);
    pressRow(b, 'scope');
    b.requests[1].reply({...verdict, address: other, risk_level: 'high'});
    await tick();
    assert.doesNotMatch(b.result('discovery-result'), /Token risk: high/i);
  }
};

const cases = {
  ...rowCases,
  async 'a failed repeat pool request keeps the previous source reading separately labeled'() {
    for (const failure of ['transport', 'tool error', 'source unavailable']) {
      const b = await listed([foundRow()]);
      pressRow(b, 'recheck');
      b.requests[1].reply(receipt());
      await tick();
      pressRow(b, 'recheck');
      if (failure === 'transport') b.requests[2].response(503, '<html>');
      else if (failure === 'tool error') b.requests[2].response(200,
        {result: {isError: true, content: [{text: 'Market lookup failed'}]}});
      else b.requests[2].reply({address, status: 'unavailable',
        market_selection: {status: 'unavailable', requested: original, reason: 'source_unavailable'}});
      await tick();
      const result = b.result('discovery-result');
      const [current, previous] = result.split('<details><summary>Previous original-source observation</summary>');
      assert.match(current, failure === 'transport' ? /HTTP 503/ :
        failure === 'tool error' ? /Market lookup failed/ : /source unavailable/i);
      assert.doesNotMatch(current, /Pool confirmed|\$742/);
      assert.ok(previous, 'the earlier reading must be recoverable after ' + failure);
      assert.match(previous, /Pool confirmed/);
      assert.ok(previous.includes(checkedAt) && previous.includes('$742') && previous.includes('geckoterminal'));
      assert.equal(b.requests.length, 3);
    }
  },
  async 'changing discovery filters releases the form and rejects late listing success, failure and unlocks'() {
    for (const timing of ['old success while pending', 'old failure while pending', 'old success after new', 'old failure after new']) {
      const b = boot('discovery');
      const chain = b.nodes['discovery-chain'], form = b.nodes['discovery-form'], button = b.nodes['discovery-go'];
      chain.value = 'base';
      b.nodes['discovery-listing'].value = 'trending';
      b.nodes['discovery-limit'].value = '10';
      form.fire('submit');
      chain.value = 'ethereum';
      chain.fire('change');
      assert.equal(button.disabled, false, 'filter edit must release pending search');
      assert.doesNotMatch(b.result('discovery-result'), /on base/i);
      form.fire('submit');
      assert.equal(b.requests.length, 2);
      assert.equal(b.requests[1].request.params.arguments.chain, 'ethereum');
      assert.equal(button.disabled, true);
      const finishNew = () => b.requests[1].reply({chain: 'ethereum', status: 'ok',
        pools: [{name: 'Current result', liquidity_usd: 202, ...foundRow({...original, chain: 'ethereum'})}]});
      if (timing.endsWith('after new')) { finishNew(); await tick(); }
      if (timing.startsWith('old success')) {
        b.requests[0].reply({chain: 'base', status: 'ok', pools: [{name: 'Stale result', liquidity_usd: 101}]});
      } else {
        b.requests[0].response(200, {result: {isError: true, content: [{text: 'Old provider failed'}]}});
      }
      await tick();
      const html = b.result('discovery-result');
      assert.doesNotMatch(html, /Old provider failed|Stale result|\$101|on base/i);
      if (timing.endsWith('while pending')) {
        assert.equal(button.disabled, true, 'old finally cannot release new request');
        assert.match(html, /checking pools on ethereum/i);
        finishNew();
        await tick();
      }
      assert.equal(button.disabled, false);
      assert.match(b.result('discovery-result'), /Pools on ethereum[\s\S]*\$202/i);
      b.nodes['discovery-min-volume'].value = '999';
      b.nodes['discovery-min-volume'].fire('input');
      assert.doesNotMatch(b.result('discovery-result'), /\$202|data-pool-action/);
    }
  },
  async 'market corroboration gaps preserve the adopted simulation and still pause the unknown verdict'() {
    const marketGap = {dimension: 'sellability', source: 'geckoterminal', reason: 'Distinct seller count unavailable.'};
    const simulatorGap = {dimension: 'sellability', source: 'honeypot.is', reason: 'Simulation evidence incomplete.'};
    for (const [name, supplied, complete] of [
      ['market alone', {data_gaps: [marketGap]}, true],
      ['two sources', {data_gaps: [marketGap, simulatorGap]}, false],
      ['unexpected source', {data_gaps: [{...marketGap, source: 'other'}]}, false],
      ['legacy without gap details', {}, true], ['malformed list', {data_gaps: null}, false]
    ]) {
      const b = await listed([foundRow()]);
      pressRow(b, 'scope');
      b.requests[1].reply({address, risk_level: 'unknown', evidence: {chain_searched: 'base',
        honeypot: {simulation_success: true, sell_tax: 0, holder_analysis: {holders: 100, failed: 9, siphoned: 0}},
        pool_link_details: {adopted_response: 'default', reported_chain: 'base', reported_pool: pool, reason: null},
        ...supplied}});
      await tick();
      const visible = b.result('discovery-result').split('<details>')[0];
      assert.equal(/Provider reported a completed simulation/i.test(visible), complete, name);
      assert.match(visible, /Token risk: unknown/i);
      assert.match(visible, /Keep automated actions paused/i);
      assert.match(visible, /9 of 100/);
      if (name === 'market alone') assert.match(visible, /market corroboration[\s\S]*distinct seller count/i);
      if (name === 'legacy without gap details') assert.match(visible, /missing-check details were not supplied/i);
    }
  },
  async 'editing either risk input invalidates a completed or pending result on each entry'() {
    for (const surface of ['home', 'checker']) {
      for (const change of [[other, undefined], [undefined, 'bsc']]) {
        const first = boot(surface);
        first.edit(address, 'base');
        first.assess();
        first.requests[0].reply(verdict);
        await tick();
        assert.match(first.result('verdict'), /low/);
        first.edit(...change);
        assert.equal(first.result('verdict'), '', surface + ': stale completed verdict');
        assert.equal(first.requests.length, 1);
        first.assess();
        first.edit(address, 'ethereum');
        first.requests[1].reply(verdict);
        await tick();
        assert.equal(first.result('verdict'), '', surface + ': stale late verdict');
        assert.equal(first.nodes.go.disabled, false);
        assert.equal(first.requests.length, 2);
      }
    }
  },
  async 'editing ordinary liquidity inputs prevents old rendering and storage'() {
    const b = boot('home');
    b.edit(address, 'base');
    b.liquidity();
    b.edit(other, 'base');
    b.requests[0].reply(reading);
    await tick();
    assert.equal(b.result('liquidity-result'), '');
    assert.equal(b.stored.has(historyKey), false);
    assert.equal(b.nodes['liquidity-go'].disabled, false);
    b.edit(address);
    b.liquidity();
    b.requests[1].reply(reading);
    await tick();
    b.edit(undefined, 'bsc');
    assert.equal(b.result('liquidity-result'), '');
    assert.equal(b.requests.length, 2);
    assert.deepEqual(JSON.parse(b.stored.get(historyKey)), [observation]);
  },
  async 'primary price and volume come from the selected market with explicit zero and tiny values'() {
    for (const [price, volume, priceLabel, volumeLabel] of [
      [0.00000017, 0, /\$(?:0\.00000017|1\.7e-7)/, /\$0\b/],
      [0, 0.000003, /\$0\b/, /(?:less than \$0\.01|\$0\.000003)/],
      [null, null, /Unavailable/i, /Unavailable/i]
    ]) {
      const b = boot('home');
      b.edit(address, 'base');
      b.liquidity();
      b.requests[0].reply({...reading, price_usd: price, volume_24h_usd: volume});
      await tick();
      const output = b.result('liquidity-result');
      assert.match(output, /Provider: dexscreener/);
      assert.ok(output.includes(pool));
      assert.match(output, new RegExp('Target token price:[^<]*' + priceLabel.source, 'i'));
      assert.match(output, new RegExp('24-hour pool volume:[^<]*' + volumeLabel.source, 'i'));
      assert.match(output, /Current estimate: \$50/);
    }
  },
  async 'matched explicit unpriced activity is shown with stale status but conflicts are suppressed'() {
    for (const matches of [true, false]) {
      const b = boot('home');
      b.edit(address, 'base');
      b.liquidity();
      b.requests[0].reply({...reading, market_comparison: {status: 'available', chain: 'base',
        source: ref.source, shown_other_markets: 0, eligible_other_markets: 0,
        markets: [{role: 'current', pool_id: pool, dex: ref.dex}]}});
      await tick();
      b.choose('button[data-market-index]', {marketIndex: '0'});
      b.requests[1].reply({...reading, best_pair_address: matches ? pool : alternate,
        status: 'unpriced', liquidity_usd: null, trade_activity: activity, target_token_trades: directions,
        comparison_context: [observation], comparison: {reason: 'stale_response'},
        served_stale: [{source: 'dexscreener', age_seconds: 55}],
        market_selection: {status: 'matched', requested: ref}});
      await tick();
      const html = b.result('liquidity-result');
      if (matches) {
        assert.match(html, /No USD liquidity estimate/);
        assert.match(html, /Last 1 hour: 2/);
        assert.match(html, /4 buys[^<]*1 sell/);
        assert.match(html, /cached observation/);
      } else {
        assert.doesNotMatch(html, /Last 1 hour: 2|4 buys/);
      }
      assert.doesNotMatch(html, /Estimated change:/);
    }
  },
  async 'qualified unavailable markets offer only deliberate alternatives and preserve the baseline'() {
    const b = boot('home');
    b.edit(address, 'base');
    b.liquidity();
    b.requests[0].reply({...reading, market_comparison: {status: 'available', chain: 'base', source: ref.source,
      shown_other_markets: 0, eligible_other_markets: 0,
      markets: [{role: 'current', pool_id: pool, dex: ref.dex}]}});
    await tick();
    b.choose('button[data-market-index]', {marketIndex: '0'});
    const missing = {status: 'unavailable', address, comparison_context: [observation],
      market_selection: {status: 'unavailable', reason: 'market_not_observed', requested: ref},
      market_alternatives: {status: 'available', chain: 'base', source: ref.source,
        eligible_markets: 1, shown_markets: 1,
        markets: [{role: 'other', pool_id: alternate, dex: ref.dex, price_usd: 1, liquidity_usd: 10}]}};
    b.requests[1].reply(missing);
    await tick();
    assert.match(b.result('liquidity-result'), /Could not confirm the requested market/);
    assert.match(b.result('liquidity-result'), /Select this market/);
    assert.ok(b.result('liquidity-result').includes(pool) && b.result('liquidity-result').includes(alternate));
    assert.doesNotMatch(b.result('liquidity-result'), /Estimated change:/);
    assert.equal(b.requests.length, 2);
    b.choose('button[data-market-index]', {marketIndex: '0'});
    assert.equal(b.requests.length, 2, 'selecting a recovery suggestion must not fetch');
    const reopened = boot('home', b.stored);
    assert.equal(reopened.requests.length, 0);
    assert.equal(reopened.nodes['include-known-address-balances'].checked, false);
    reopened.liquidity();
    assert.deepEqual(reopened.requests[0].request.params.arguments.market_ref, suggestion);
    assert.deepEqual(reopened.requests[0].request.params.arguments.comparison_context, [observation]);
  },
  async 'only chosen markets restore from existing storage with an explicit way back to auto'() {
    const b = boot('home', new Map([[historyKey, JSON.stringify([observation])]]));
    assert.equal(b.requests.length, 0);
    b.liquidity();
    assert.equal('market_ref' in b.requests[0].request.params.arguments, false);
    b.requests[0].reply({...reading, market_comparison: {status: 'available', chain: 'base',
      source: ref.source, eligible_other_markets: 0, shown_other_markets: 0,
      markets: [{role: 'current', pool_id: pool, dex: ref.dex}]}});
    await tick();
    const originalHistory = b.stored.get(historyKey);
    b.choose('button[data-market-index]', {marketIndex: '0'});
    assert.equal(b.stored.get(historyKey), originalHistory,
      'pinning must leave the observation bytes readable by cached releases');
    assert.ok(Array.isArray(JSON.parse(b.stored.get(historyKey))));
    const reopened = boot('home', b.stored);
    assert.equal(reopened.requests.length, 0);
    assert.match(reopened.result('liquidity-result'), /automatic market/i);
    reopened.liquidity();
    assert.deepEqual(reopened.requests[0].request.params.arguments.market_ref, ref);
    reopened.choose('button[data-market-auto]');
    const auto = boot('home', b.stored);
    auto.liquidity();
    assert.equal('market_ref' in auto.requests[0].request.params.arguments, false);
    assert.deepEqual(auto.requests[0].request.params.arguments.comparison_context, [observation]);
    auto.nodes['liquidity-clear'].fire('click');
    assert.equal(b.stored.size, 0, 'clearing must also drop the pin');
  },
  async 'risk and liquidity distinguish HTTP errors, trusted retry, MCP errors and recovery'() {
    for (const [surface, action, id] of [
      ['home', 'assess', 'verdict'], ['checker', 'assess', 'verdict'],
      ['home', 'liquidity', 'liquidity-result']
    ]) {
      const b = boot(surface);
      b.edit(address, 'base');
      b[action]();
      b.requests[0].response(502, 'Unexpected token near <html>');
      await tick();
      assert.match(b.result(id), /HTTP 502/i);
      assert.match(b.result(id), /retry/i);
      assert.doesNotMatch(b.result(id), /Unexpected token|&lt;html/i);
      b[action]();
      b.requests[1].response(429, {error: {code: -32000, message: 'Rate limit exceeded: retry after 60 seconds'}});
      await tick();
      assert.match(b.result(id), /60 seconds/);
      b[action]();
      b.requests[2].response(429, '<html>', {'retry-after': '25'});
      await tick();
      assert.match(b.result(id), /25 seconds/);
      b[action]();
      b.requests[3].response(429, '<html>', {'retry-after': '999999999'});
      await tick();
      assert.doesNotMatch(b.result(id), /999999999|&lt;html/);
      b[action]();
      b.requests[4].response(200, {result: {isError: true, content: [{text: 'Tool refused this input'}]}});
      await tick();
      assert.match(b.result(id), /Tool refused this input/);
      b[action]();
      b.requests[5].response(200, '<html>');
      await tick();
      assert.match(b.result(id), /unreadable|unexpected response/i);
      assert.doesNotMatch(b.result(id), /&lt;html/);
      b[action]();
      b.requests[6].reply(action === 'assess' ? verdict : reading);
      await tick();
      assert.match(b.result(id), action === 'assess' ? /low/ : /Current estimate/);
      assert.equal(b.requests.length, 7);
    }
  },
  async 'discovery is user-triggered and keeps observed coverage and filtered counts distinct'() {
    const b = boot('discovery');
    assert.ok(pages.home.includes('href="/tools/find-new-hot-pools"'));
    assert.ok(b.nodes?.['discovery-form'], 'the served guide needs a discovery form');
    assert.equal(b.requests.length, 0);
    assert.equal(b.stored.size, 0);
    b.nodes['discovery-chain'].value = 'base';
    b.nodes['discovery-listing'].value = 'trending';
    b.nodes['discovery-limit'].value = '2';
    b.nodes['discovery-min-liquidity'].value = '0';
    b.nodes['discovery-min-volume'].value = '20.5';
    b.nodes['discovery-active'].checked = true;
    b.nodes['discovery-form'].fire('submit');
    assert.equal(b.requests.length, 1);
    const sent = b.requests[0];
    assert.equal(sent.url, 'https://vetagent.dev/mcp');
    assert.equal(sent.headers['X-MCP-Client'], 'vetagent-landing-demo');
    assert.equal(sent.request.params.name, 'find_new_hot_pools');
    assert.deepEqual(sent.request.params.arguments, {chain: 'base', listing: 'trending', limit: 2,
      min_liquidity_usd: 0, min_volume_24h_usd: 20.5, require_activity_both_windows: true});
    sent.reply({status: 'partial', chain: 'base', scanned: 18, matched_count: 9, count: 1,
      sources_ok: ['trending'], sources_failed: ['new'], checked_at: checkedAt,
      served_stale: [{source: 'geckoterminal', age_seconds: 41}],
      pools: [{pool_id: pool, token_address: address, name: 'Token <A>', price_usd: null,
        liquidity_usd: 0, volume_24h_usd: 21}]});
    await tick();
    const result = b.result('discovery-result');
    for (const text of [/partial/i, /cached/i, /41 seconds/i, /examined[^0-9]*18/i,
      /matched[^0-9]*9/i, /displayed[^0-9]*1/i, /trending/i, /new/i, /Token &lt;A&gt;/]) {
      assert.match(result, text);
    }
    assert.ok(result.includes(pool) && result.includes(address));
    assert.equal(b.stored.size, 0);
    b.nodes['discovery-min-liquidity'].value = '';
    b.nodes['discovery-min-volume'].value = '';
    b.nodes['discovery-active'].checked = false;
    b.nodes['discovery-form'].fire('submit');
    assert.deepEqual(b.requests[1].request.params.arguments, {chain: 'base', listing: 'trending', limit: 2});
    b.requests[1].reply({status: 'ok', chain: 'base', scanned: 0, count: 0,
      sources_ok: ['trending'], sources_failed: [], pools: []});
    await tick();
    assert.match(b.result('discovery-result'), /no pools/i);
    assert.doesNotMatch(b.result('discovery-result'), /matched[^0-9]*0/i);
    b.nodes['discovery-form'].fire('submit');
    b.requests[2].response(200, {result: {isError: true, content: [{text: 'Listing failed'}]}});
    await tick();
    assert.match(b.result('discovery-result'), /Listing failed/);
  },
  async 'accepted discovery results label submitted filters and preserve per-pool activity windows'() {
    const b = boot('discovery');
    b.nodes['discovery-chain'].value = 'base';
    b.nodes['discovery-listing'].value = 'trending';
    b.nodes['discovery-limit'].value = '2';
    b.nodes['discovery-min-liquidity'].value = '13.5';
    b.nodes['discovery-active'].checked = true;
    b.nodes['discovery-form'].fire('submit');
    assert.equal(b.requests.length, 1);
    b.requests[0].reply({status: 'ok', chain: 'base', scanned: 3, count: 2, matched_count: 2,
      sources_ok: ['trending'], sources_failed: [],
      pools: [{name: 'First venue', pool_id: pool, token_address: address,
        trade_activity: {trades_last_1h: 2, trades_prior_5h: 6}},
      {name: 'Second venue', pool_id: alternate, token_address: other,
        trade_activity: {trades_last_1h: 0}}]});
    await tick();
    const result = b.result('discovery-result');
    assert.match(result, /Pools on base/);
    assert.match(result, /trending/);
    assert.match(result, /13\.5/);
    assert.match(result, /both.*windows/i);
    assert.match(result, /First venue[\s\S]*Last 1 hour: 2[\s\S]*Prior 5 hours: 6/);
    assert.match(result, /Second venue[\s\S]*Last 1 hour: 0[\s\S]*Prior 5 hours: Unreported/);
    assert.doesNotMatch(result, /Pools on solana|Minimum liquidity[^<]*21/);
  },
  async 'published example refuses wrong asset and contradictory chain while allowing valid identities'() {
    const template = pages.discovery.match(/<code class="language-python">([\s\S]*?)<\/code>/)[1].replace(
      /&(?:lt|gt|amp|quot|#x27);/g, key =>
        ({'&lt;': '<', '&gt;': '>', '&amp;': '&', '&quot;': '"', '&#x27;': "'"})[key]);
    const python = [
      'import ast, contextlib, io, json, sys',
      'source = json.load(sys.stdin)',
      'class UseActualAddress(ast.NodeTransformer):',
      '    def visit_Dict(self, node):',
      '        for i, key in enumerate(node.keys):',
      '            if isinstance(key, ast.Constant) and key.value == "chain" and isinstance(node.values[i], ast.Constant) and node.values[i].value == "solana":',
      '                node.values[i] = ast.Name(id="case_chain", ctx=ast.Load())',
      '        return self.generic_visit(node)',
      'program = ast.parse(source)',
      'program.body = [n for n in program.body if not (isinstance(n, ast.FunctionDef) and n.name == "call")]',
      'program = compile(ast.fix_missing_locations(UseActualAddress().visit(program)), "<published example>", "exec")',
      'evm = "0x" + "Ab" * 20',
      'sol = "So11111111111111111111111111111111111111112"',
      'for chain, wanted, actual, searched, market, extra, accepted in [',
      '    ("solana", sol, sol, "solana", "solana", {}, True),',
      '    ("solana", sol, sol.lower(), "solana", "solana", {}, False),',
      '    ("solana", sol, sol, "ethereum", "ethereum", {}, False),',
      '    ("solana", sol, sol, "solana", "ethereum", {}, False),',
      '    ("solana", sol, sol, "solana", "solana", {"network_selection": {"requested_chain": "solana", "returned_chain": "ethereum", "status": "different"}}, False),',
      '    ("base", evm, evm.lower(), "base", "base", {}, True),',
      '    ("base", evm, "0x" + "ba" * 20, "base", "base", {}, False),',
      ']:',
      '    def call(name, args):',
      '        if name == "find_new_hot_pools":',
      '            return dict(chain=chain, status="ok", count=1, scanned=1, pools=[dict(token_address=wanted, assessment_args=dict(address=wanted, chain_hint=chain))])',
      '        return dict(address=actual, risk_level="low", recommendation="ALLOW-TEST",',
      '                    evidence=dict(chain_searched=searched, best_pair=dict(chain=market)), **extra)',
      '    captured = io.StringIO()',
      '    with contextlib.redirect_stdout(captured):',
      '        exec(program, dict(call=call, case_chain=chain))',
      '    assert ("ALLOW-TEST" in captured.getvalue()) == accepted, (wanted, extra, market, captured.getvalue())'
    ].join('\n');
    const result = spawnSync(process.env.VETAGENT_TEST_PYTHON || 'python', ['-c', python],
      {input: JSON.stringify(template), encoding: 'utf8'});
    assert.equal(result.status, 0, result.error || result.stderr || result.stdout);
  }
};

(async () => {
  let failures = 0;
  for (const [name, check] of Object.entries(cases)) {
    try { await check(); console.log('PASS ' + name); }
    catch (error) { failures++; console.error('FAIL ' + name + '\n' + error.stack); }
  }
  if (failures) process.exitCode = 1;
})();
