"""The two browser entry points share the same assessment request and result renderer."""


def script_for(client, *, include_unknown_recommendation=False):
    # The homepage has its own registered presentation of unknown. The checker
    # also shows the engine's recommendation alongside the actionable gap summary.
    hide_recommendation = "!v.recommendation" if include_unknown_recommendation else "v.risk_level === 'unknown'"
    return MCP_BROWSER + (_SCRIPT.replace("__MCP_CLIENT__", client)
                          .replace("__HIDE_RECOMMENDATION__", hide_recommendation))


def render_landing(template, client):
    return (template.replace("/* ASSESSMENT_UI */", script_for(client))
            .replace("/* USD_FORMATTER */", USD_FORMATTER))


MCP_BROWSER = r"""
  function esc(s) {
    return String(s === undefined || s === null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function retrySeconds(value) {
    return typeof value === 'string' && /^[1-9][0-9]{0,3}$/.test(value) &&
      Number(value) <= 3600 ? Number(value) : null;
  }

  async function postMcp(name, args, client, id) {
    // Attribute our own page requests consistently with the server-side classifier.
    var response;
    try {
      response = await fetch('https://vetagent.dev/mcp', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'X-MCP-Client': client},
        body: JSON.stringify({jsonrpc: '2.0', id: id, method: 'tools/call',
          params: {name: name, arguments: args}})
      });
    } catch (error) {
      if (error.name !== 'TypeError') { throw error; }
      throw Error('Could not reach the service. Check your connection, then retry.');
    }
    var reply;
    try { reply = await response.json(); }
    catch (error) {
      if (response.ok !== false) { throw Error('The service returned an unreadable response. Retry once.'); }
    }
    if (response.status === 429) {
      var seconds = retrySeconds(response.headers && response.headers.get('Retry-After'));
      var rpc = reply && reply.error;
      if (!seconds && rpc && rpc.code === -32000 && typeof rpc.message === 'string') {
        var reported = /^Rate limit exceeded: retry after ([0-9]+) seconds$/.exec(rpc.message);
        if (reported) { seconds = retrySeconds(reported[1]); }
      }
      throw Error('Rate limit reached (HTTP 429). ' + (seconds ?
        'Wait ' + seconds + ' seconds, then retry once.' : 'Wait before retrying.'));
    }
    if (response.ok === false) {
      throw Error('The service returned HTTP ' + response.status + '. ' +
        (response.status >= 500 ? 'Retry once after a short wait.' : 'Review your input before retrying.'));
    }
    if (reply && reply.error) { throw Error(reply.error.message || 'The service refused this request.'); }
    var result = reply && reply.result || {};
    var content = (result.content || [])[0];
    if (result.isError) { throw Error(content && content.text || 'The tool refused this request.'); }
    if (result.structuredContent) { return result.structuredContent; }
    try { return JSON.parse(content.text); }
    catch (error) { throw Error('The tool returned an unreadable response. Retry once.'); }
  }
"""


_SCRIPT = r"""  var COLORS = {low: 'var(--ok)', medium: 'var(--warn)', high: 'var(--crit)', unknown: 'var(--va-risk-unknown)'};
  var DOT = {ok: 'var(--ok)', info: 'var(--dim)', warn: 'var(--warn)',
             critical: 'var(--crit)', fatal: 'var(--crit)'};
  var formAssessmentScope;

  function show(html) { out.innerHTML = html; out.classList.add('show'); }

  function assessmentScope(address, chain) {
    if (/^0x[0-9a-fA-F]{40}$/.test(address)) { address = address.toLowerCase(); }
    return JSON.stringify([address, chain]);
  }

  function invalidateAssessmentInput() {
    var scope = assessmentScope(input.value.trim(), selectedNetwork());
    if (scope === formAssessmentScope) { return false; }
    formAssessmentScope = scope;
    ++latestRequest;
    btn.disabled = false;
    out.innerHTML = '';
    return true;
  }

  function checkName(dimension) {
    var names = {sellability: 'Sellability', liquidity: 'Liquidity estimate',
      concentration: 'Holder concentration', contract: 'Contract check', freshness: 'Data freshness'};
    return Object.prototype.hasOwnProperty.call(names, dimension) ? names[dimension] :
      typeof dimension === 'string' && dimension ? dimension.replace(/[_-]/g, ' ') : 'Unnamed check';
  }

  function gapExplanation(gap, evidence) {
    var reason = typeof gap.reason === 'string' ? gap.reason : '';
    var label = checkName(gap.dimension);
    var sentence = label + ' is unverified.';
    if (/^sell evidence conflict\b/i.test(reason)) {
      sentence = 'The sell-simulation response contains conflicting evidence.';
    } else if (/^upstream request failed\b/i.test(reason)) {
      sentence = label + ' could not be completed because its provider request failed.';
    } else if (gap.dimension === 'sellability') {
      var hp = evidence.honeypot || {};
      var buyFailed = /(?:^|[^A-Z0-9_])BUY_FAILED(?:$|[^A-Z0-9_])/i;
      if (buyFailed.test(reason) || (hp.simulation_success === false && buyFailed.test(hp.simulation_error || ''))) {
        sentence = 'The simulation\u2019s buy step failed, so it did not reach a sell test. ' +
          'Whether an existing holder can sell remains unverified.';
      } else if (/has no record/i.test(reason)) {
        sentence = 'The sell-simulation provider has no record for this token. Selling is unverified.';
      } else if (/^our coverage gap\b/i.test(reason)) {
        sentence = 'Sell-simulation coverage is missing for this check. Selling is unverified.';
      } else if (/simulation failed/i.test(reason)) {
        sentence = 'The sell simulation did not complete. Selling remains unverified.';
      }
    }
    var detail = reason.replace(/^(?:our coverage gap|upstream request failed|about the token|sell evidence conflict):?\s*/i, '');
    return '<li><strong>' + esc(label) + '</strong>: ' + esc(sentence) +
      '<span class="gap-source">Provider: ' + esc(gap.source || 'Not reported') +
      (detail ? '. Source detail: ' + esc(detail) : '. No reason was supplied.') + '</span></li>';
  }

  function observedContext(value) {
    var evidence = value.evidence || {}, pair = evidence.best_pair || {}, parts = [];
    var pool = typeof pair.pool_id === 'string' && pair.pool_id ?
      '<p>Selected pool ID: <code>' + esc(pair.pool_id) + '</code></p>' : '';
    if (typeof pair.dex === 'string' && pair.dex) {
      parts.push('Trading venue: ' + pair.dex);
    }
    if (typeof pair.liquidity_usd === 'number' && Number.isFinite(pair.liquidity_usd) && pair.liquidity_usd >= 0) {
      parts.push('Selected pool liquidity estimate: ' + usd(pair.liquidity_usd) +
        (evidence.liquidity_source ? ' from ' + evidence.liquidity_source : '') +
        (evidence.liquidity_reserve_check === 'not_checkable' ? '; reserve amounts were not checked.' : '.'));
    }
    if ((evidence.owner_powers || {}).is_proxy === true) {
      parts.push('Bytecode scan reports a proxy contract.' +
        (evidence.owner_powers.current_authority === 'not_checked' ? ' Current authority was not checked.' : ''));
    }
    var hp = evidence.honeypot || {};
    var gaps = Array.isArray(evidence.data_gaps) ? evidence.data_gaps : [];
    var completed = hp.simulation_success === true && !hp.simulation_error &&
      !gaps.some(function (gap) { return gap && gap.dimension === 'sellability'; });
    if (value.risk_level === 'unknown' || !completed) {
      if (completed) {
        parts.push('The provider reports simulation completion.');
      }
      if (evidence.pool_link === 'different') {
        parts.push('The simulation provider reported a different pool from the displayed market. ' +
          'This does not establish a sell result for the displayed pool.');
      } else if (evidence.pool_link === 'same') {
        parts.push('The simulation and displayed market report the same pool.');
      } else if (evidence.pool_link === 'unknown') {
        parts.push('Whether the simulation and displayed market refer to the same pool was not established.');
      }
    }
    var stale = Array.isArray(evidence.served_stale) ? evidence.served_stale :
      Array.isArray(value.served_stale) ? value.served_stale : [];
    var seen = Object.create(null);
    stale.forEach(function (row) {
      if (!row || typeof row.source !== 'string' || !row.source ||
          typeof row.age_seconds !== 'number' || !Number.isFinite(row.age_seconds) || row.age_seconds < 0) { return; }
      var key = row.source + '|' + row.age_seconds;
      if (!seen[key]) {
        seen[key] = true;
        parts.push('Cached fallback from ' + row.source + ' was ' + row.age_seconds +
          ' seconds old when this reply was made.');
      }
    });
    return (pool || parts.length) ? '<div class="assessment-context">' + pool + parts.map(function (text) {
      return '<p>' + esc(text) + '</p>';
    }).join('') + '</div>' : '';
  }

  function incompleteSummary(value, context) {
    var evidence = value.evidence || {};
    var gaps = Array.isArray(evidence.data_gaps) ? evidence.data_gaps.filter(function (gap) {
      return gap && typeof gap === 'object' && !Array.isArray(gap);
    }) : [];
    var onlySell = gaps.length && gaps.every(function (gap) { return gap.dimension === 'sellability'; });
    var heading = onlySell ? 'Unverified sellability' : 'Assessment incomplete';
    var missing = gaps.length ? '<ul>' + gaps.map(function (gap) {
      return gapExplanation(gap, evidence);
    }).join('') + '</ul>' : '<p>The response did not name the incomplete check.</p>';
    var action = 'Keep automated actions paused. ';
    var conflict = gaps.some(function (gap) { return /^sell evidence conflict\b/i.test(gap.reason || ''); });
    if (value.next_action === 'retry') {
      var delay = value.retry_after_seconds;
      action += typeof delay === 'number' && Number.isInteger(delay) && delay > 0 ?
        'Wait ' + delay + ' seconds, then retry once. Review the new result before proceeding.' :
        'The response advises a retry but provides no valid wait time.';
      if (conflict) {
        action += ' Retry only for the temporary failure. The conflicting sell evidence needs manual review.';
      } else if (value.unknown_kind === 'mixed') {
        action += ' Other checks may still be missing after a retry; it does not guarantee a complete assessment.';
      }
    } else if (value.next_action === 'abstain') {
      action += conflict ? 'Review the conflicting sell evidence manually before proceeding.' :
        'Verify the missing checks independently before proceeding.';
      if (gaps.some(function (gap) { return gap.dimension === 'sellability'; })) {
        action += ' An existing holding needs a separate check for its actual pool and intended amount.';
      }
    } else {
      action += 'The response did not provide a next step.';
    }
    return '<section class="assessment-summary" aria-label="Incomplete checks"><h3>' + heading + '</h3>' +
      missing + (context ? '<h4>What we found</h4>' + context : '') +
      '<h4>What to do next</h4><p>' + esc(action) + '</p></section>';
  }

  function networkLookupText(selection) {
    var requested = selection.requested_chain;
    if (!requested || selection.status === 'matched') { return ''; }
    return {
      empty: 'DexScreener returned no pools for ' + requested + '.',
      unconfirmed: 'DexScreener could not confirm pools on ' + requested + '.',
      incompatible_address: 'The address format does not match ' + requested + '.'
    }[selection.lookup] || '';
  }

  function assessmentNetwork(value, requested) {
    var reported = (value.evidence || {}).chain_searched;
    // The engine uses canonical names. Pool metadata and a returned-chain echo
    // cannot fill in a missing search scope or resolve contradictory metadata.
    var names = /^(ethereum|bsc|base|arbitrum|optimism|polygon|avalanche|solana)$/;
    var searched = typeof reported === 'string' && names.test(reported) ? reported : '';
    var market = ((value.evidence || {}).best_pair || {}).chain;
    // A named market can contradict the search scope, but cannot establish it.
    var marketConflict = searched && typeof market === 'string' && names.test(market) && market !== searched;
    var selection = value.network_selection;
    var consistent = !Object.prototype.hasOwnProperty.call(value, 'network_selection') ||
      (selection && typeof selection === 'object' && !Array.isArray(selection) &&
       selection.requested_chain === requested && selection.returned_chain === searched &&
       selection.status === (requested === searched ? 'matched' : 'different'));
    consistent = consistent && !marketConflict;
    // A failed requested-network lookup can still explain the gap. It does not
    // identify the returned assessment's network or make its rating applicable.
    var unresolved = (reported === undefined || reported === null || reported === '') &&
      selection && typeof selection === 'object' && !Array.isArray(selection) &&
      selection.requested_chain === requested && selection.status === 'unresolved' &&
      !Object.prototype.hasOwnProperty.call(selection, 'returned_chain');
    var actual = searched && (!requested || consistent) ? searched : '';
    return {actual: actual, blocked: !!requested && actual !== requested,
      reported: typeof reported === 'string' ? reported.trim() : '',
      conflict: !!searched && !consistent, lookupAllowed: !requested || consistent || unresolved};
  }

  function run() {
    var a = input.value.trim();
    if (!a) { return; }
    var chain = selectedNetwork();
    formAssessmentScope = assessmentScope(a, chain);
    var request = ++latestRequest;
    var submitted = '<div class="request-scope">Submitted address: <code>' + esc(a) +
      '</code><br>Selected network: ' + esc(chain || 'Auto') + '</div>';
    btn.disabled = true;
    show(submitted + '<span style="color:var(--dim)">Running live checks… this takes a few seconds.</span>');
    var args = {address: a};
    if (chain) { args.chain_hint = chain; }
    postMcp('assess_token_risk', args, '__MCP_CLIENT__', 1).then(function (v) {
      if (request !== latestRequest) { return; }
      btn.disabled = false;
      if (!v || typeof v !== 'object' || Array.isArray(v)) { throw Error('Invalid assessment reply'); }
      var selection = v.network_selection || {};
      var network = assessmentNetwork(v, chain);
      var actual = chain ? network.actual : network.reported;
      var scope = '<div class="request-scope">Assessment network: ' +
        esc(actual || (network.conflict ? 'Not confirmed (conflicting network metadata)' : 'Not reported')) +
        ' (engine search scope)</div>';
      if (network.blocked) {
        scope += '<div class="request-scope">' + (actual ? 'Returned scope differs from your selection. ' :
          'The response did not establish a consistent assessment network. ') +
          'This result does not establish an assessment on the selected network.</div>';
      }
      var lookup = network.lookupAllowed ? networkLookupText(selection) : '';
      if (lookup) { scope += '<div class="request-scope">' + esc(lookup) + '</div>'; }
      var sigs = (v.signals || []).map(function (s) {
        return '<div class="sig"><span class="dot" style="background:' +
          (DOT[s.severity] || 'var(--dim)') + '"></span><span><strong>' + esc(s.name) +
          '</strong> <small>(' + esc(s.severity || 'unspecified') + ')</small> — ' + esc(s.message) + '</span></div>';
      }).join('');
      var context = observedContext(v);
      var summary = v.risk_level === 'unknown' ? incompleteSummary(v, context) : context;
      var details = '<details class="assessment-details"><summary>Detailed report</summary><pre>' +
        esc(JSON.stringify(v, null, 2)) + '</pre></details>';
      var returned = '<div class="vhead"><span class="vlevel" style="color:' +
        (COLORS[v.risk_level] || 'var(--dim)') + '">' + esc(v.risk_level) + '</span>' +
        '<span class="vmeta">' +
        (v.risk_level === 'unknown' ? '' : 'score ' + esc(v.risk_score) + '/100 · ') + 'confidence ' +
        esc(v.confidence) + '</span></div>' + summary + sigs +
        ((network.blocked ? !v.recommendation : __HIDE_RECOMMENDATION__) ? '' :
          '<div class="rec">' + esc(v.recommendation) + '</div>') + details;
      if (network.blocked) {
        returned = '<div class="vhead"><span class="vlevel" style="color:var(--dim)">' +
          'Not assessed on selected network</span></div>' +
          '<p>Keep automated actions paused for ' + esc(chain) +
          '. Check this address on the selected network before proceeding.</p>' +
          '<details class="assessment-details returned-assessment"><summary>' +
          (network.actual ? 'Returned assessment on ' + esc(network.actual) :
            'Returned assessment (network unconfirmed)') + '</summary>' + returned + '</details>';
      }
      show(submitted + scope + returned);
    }).catch(function (e) {
      if (request !== latestRequest) { return; }
      btn.disabled = false;
      show(submitted + '<span class="high">Request failed: ' + esc(e.message) + '</span>');
    });
  }"""


USD_FORMATTER = r"""  function usd(value, signed) {
    if (typeof value !== 'number' || !Number.isFinite(value)) { return 'Unavailable'; }
    var amount = Math.abs(value);
    if (amount > 0 && amount < 0.01) {
      var direction = value < 0 ? 'decrease of ' : 'increase of ';
      return (signed ? direction : '') + 'less than $0.01';
    }
    var sign = !signed || value === 0 ? '' : value < 0 ? '-' : '+';
    return sign + '$' + (signed ? amount : value).toLocaleString('en-US', {
      minimumFractionDigits: amount > 0 && amount < 1 ? 2 : 0,
      maximumFractionDigits: 2
    });
  }"""
