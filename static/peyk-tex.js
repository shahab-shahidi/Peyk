/* PeykTeX v2.1 — Native MathML 3 LaTeX Renderer (100% Offline, Strict LTR Math) */
(function(global) {
  'use strict';
  const MML_NS = 'http://www.w3.org/1998/Math/MathML';
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (m) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[m]));

  const TEX_GREEK_LOWER = {
    alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ϵ', varepsilon: 'ε',
    zeta: 'ζ', eta: 'η', theta: 'θ', vartheta: 'ϑ', iota: 'ι', kappa: 'κ',
    lambda: 'λ', mu: 'μ', nu: 'ν', xi: 'ξ', pi: 'π', varpi: 'ϖ', rho: 'ρ', varrho: 'ϱ',
    sigma: 'σ', varsigma: 'ς', tau: 'τ', upsilon: 'υ', phi: 'ϕ', varphi: 'φ',
    chi: 'χ', psi: 'ψ', omega: 'ω', ell: 'ℓ', hbar: 'ℏ', wp: '℘', aleph: 'ℵ',
  };
  const TEX_GREEK_UPPER = {
    Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π',
    Sigma: 'Σ', Upsilon: 'Υ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
  };
  const TEX_OPS = {
    nabla: '∇', partial: '∂', infty: '∞', Box: '□', square: '□',
    pm: '±', mp: '∓', times: '×', div: '÷', cdot: '·', ast: '∗', star: '⋆', circ: '∘', bullet: '•',
    oplus: '⊕', otimes: '⊗', odot: '⊙', wedge: '∧', vee: '∨', cap: '∩', cup: '∪',
    leq: '≤', le: '≤', geq: '≥', ge: '≥', neq: '≠', ne: '≠', approx: '≈', equiv: '≡',
    sim: '∼', simeq: '≃', cong: '≅', propto: '∝', ll: '≪', gg: '≫',
    to: '→', rightarrow: '→', leftarrow: '←', leftrightarrow: '↔',
    Rightarrow: '⇒', Leftarrow: '⇐', Leftrightarrow: '⇔', iff: '⟺', implies: '⟹', mapsto: '↦',
    longleftarrow: '⟵', longrightarrow: '⟶', longleftrightarrow: '⟷',
    in: '∈', notin: '∉', subset: '⊂', subseteq: '⊆', supset: '⊃', supseteq: '⊇',
    emptyset: '∅', varnothing: '∅', forall: '∀', exists: '∃', neg: '¬', lnot: '¬',
    perp: '⊥', parallel: '∥', angle: '∠', dagger: '†', ddagger: '‡',
    Re: 'ℜ', Im: 'ℑ', degree: '°', prime: '′',
    dots: '…', ldots: '…', cdots: '⋯', vdots: '⋮', ddots: '⋱',
    langle: '⟨', rangle: '⟩', lfloor: '⌊', rfloor: '⌋', lceil: '⌈', rceil: '⌉',
    mid: '∣', Vert: '∥', '|': '∥', backslash: '\\',
    '{': '{', '}': '}', '%': '%', '$': '$', '&': '&', '#': '#', '_': '_',
  };
  const TEX_SPACES = {
    quad: '1em', qquad: '2em', ',': '0.17em', ';': '0.28em', ':': '0.22em', '!': '-0.17em', ' ': '0.25em',
  };
  const TEX_BIG_OPS = {
    sum: '∑', prod: '∏', coprod: '∐', int: '∫', iint: '∬', iiint: '∭', oint: '∮',
    bigcup: '⋃', bigcap: '⋂', bigoplus: '⨁', bigotimes: '⨂', bigvee: '⋁', bigwedge: '⋀',
  };
  const TEX_LIMIT_OPS = new Set([
    'sum', 'prod', 'coprod', 'bigcup', 'bigcap', 'bigoplus', 'bigotimes', 'bigvee', 'bigwedge',
    'lim', 'limsup', 'liminf', 'sup', 'inf', 'max', 'min',
  ]);
  const TEX_FUNC_OPS = new Set([
    'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan',
    'sinh', 'cosh', 'tanh', 'coth', 'log', 'ln', 'exp', 'lim', 'limsup', 'liminf',
    'sup', 'inf', 'max', 'min', 'det', 'tr', 'Tr', 'diag', 'rank', 'ker', 'dim', 'arg', 'gcd', 'mod', 'Pr',
  ]);
  const TEX_BB = { R: 'ℝ', C: 'ℂ', N: 'ℕ', Z: 'ℤ', Q: 'ℚ', H: 'ℍ', P: 'ℙ', E: '𝔼', F: '𝔽', K: '𝕂', M: '𝕄', T: '𝕋', D: '𝔻', G: '𝔾', L: '𝕃', S: '𝕊', V: '𝕍' };
  const TEX_CAL = {
    A: '𝒜', B: 'ℬ', C: '𝒞', D: '𝒟', E: 'ℰ', F: 'ℱ', G: '𝒢', H: 'ℋ', I: 'ℐ', J: '𝒥',
    K: '𝒦', L: 'ℒ', M: 'ℳ', N: '𝒩', O: '𝒪', P: '𝒫', Q: '𝒬', R: 'ℛ', S: '𝒮', T: '𝒯',
    U: '𝒰', V: '𝒱', W: '𝒲', X: '𝒳', Y: '𝒴', Z: '𝒵',
  };
  const TEX_FRAK = {
    A: '𝔄', B: '𝔅', C: 'ℭ', D: '𝔇', E: '𝔈', F: '𝔉', G: '𝔊', H: 'ℌ', I: 'ℑ', J: '𝔍',
    K: '𝔎', L: '𝔏', M: '𝔐', N: '𝔑', O: '𝔒', P: '𝔓', Q: '𝔔', R: 'ℜ', S: '𝔖', T: '𝔗',
    U: '𝔘', V: '𝔙', W: '𝔚', X: '𝔛', Y: '𝔜', Z: 'ℨ', g: '𝔤', h: '𝔥', l: '𝔩', m: '𝔪', p: '𝔭',
  };

  function _readGrp(str, i) {
    while (i < str.length && str[i] === ' ') i++;
    if (i >= str.length) return { content: '', next: i };
    if (str[i] === '{') {
      let depth = 0, start = i + 1;
      for (let j = i; j < str.length; j++) {
        if (str[j] === '\\') { j++; continue; }
        if (str[j] === '{') depth++;
        else if (str[j] === '}') {
          depth--;
          if (depth === 0) return { content: str.slice(start, j), next: j + 1 };
        }
      }
      return { content: str.slice(start), next: str.length };
    }
    if (str[i] === '\\') {
      let j = i + 1;
      if (j < str.length && /[A-Za-z]/.test(str[j])) {
        while (j < str.length && /[A-Za-z]/.test(str[j])) j++;
      } else if (j < str.length) {
        j++;
      }
      return { content: str.slice(i, j), next: j };
    }
    return { content: str[i], next: i + 1 };
  }

  function _readOpt(str, i) {
    let k = i;
    while (k < str.length && str[k] === ' ') k++;
    if (k < str.length && str[k] === '[') {
      let depth = 0;
      for (let j = k; j < str.length; j++) {
        if (str[j] === '[') depth++;
        else if (str[j] === ']') {
          depth--;
          if (depth === 0) return { content: str.slice(k + 1, j), next: j + 1 };
        }
      }
    }
    return { content: null, next: i };
  }

  function _readDelimToken(str, i) {
    while (i < str.length && str[i] === ' ') i++;
    if (i >= str.length) return { sym: '', next: i };
    if (str[i] === '.') return { sym: '', next: i + 1 };
    if (str[i] === '\\') {
      const g = _readGrp(str, i);
      const nm = g.content.slice(1);
      return { sym: TEX_OPS[nm] || nm, next: g.next };
    }
    return { sym: str[i], next: i + 1 };
  }

  function _findMatchingRight(str, startIdx) {
    let depth = 1, i = startIdx;
    while (i < str.length) {
      if (str.startsWith('\\left', i) && !/[A-Za-z]/.test(str[i + 5] || '')) { depth++; i += 5; continue; }
      if (str.startsWith('\\right', i) && !/[A-Za-z]/.test(str[i + 6] || '')) {
        depth--;
        if (depth === 0) return i;
        i += 6; continue;
      }
      if (str[i] === '\\') { i += 2; continue; }
      i++;
    }
    return -1;
  }

  function _texToMmlBody(tex, isDisplay) {
    const s = String(tex || '').trim();
    let i = 0;
    const nodes = [];

    while (i < s.length) {
      const ch = s[i];
      if (ch === ' ' || ch === '\t' || ch === '\n' || ch === '\r') { i++; continue; }

      if (s.startsWith('\\begin{', i)) {
        const endName = s.indexOf('}', i + 7);
        if (endName > i + 7) {
          const env = s.slice(i + 7, endName).trim();
          const closeTag = `\\end{${env}}`;
          const closeIdx = s.indexOf(closeTag, endName + 1);
          if (closeIdx > endName) {
            let bodyStart = endName + 1;
            if (env === 'array') { bodyStart = _readGrp(s, bodyStart).next; }
            const inner = s.slice(bodyStart, closeIdx);
            const rows = inner.split(/\\\\(?:\s*\[[^\]]*\])?/).map((r) => r.trim()).filter((r) => r.length > 0);
            const mtrList = rows.map((rowStr) => {
              const cells = rowStr.split('&');
              const mtdList = cells.map((cell, ci) => {
                const alignAttr = (env === 'cases')
                  ? ' columnalign="left"'
                  : ((env === 'aligned' || env === 'split') ? ` style="text-align:${ci % 2 === 0 ? 'right' : 'left'};"` : '');
                return `<mtd${alignAttr}>${_texToMmlBody(cell, false)}</mtd>`;
              }).join('');
              return `<mtr>${mtdList}</mtr>`;
            }).join('');
            const tbl = `<mtable>${mtrList}</mtable>`;
            const fences = {
              pmatrix: ['(', ')'], bmatrix: ['[', ']'], Bmatrix: ['{', '}'],
              vmatrix: ['|', '|'], Vmatrix: ['∥', '∥'], cases: ['{', ''],
            };
            const f = fences[env];
            const mml = f
              ? `<mrow dir="ltr">${f[0] ? `<mo fence="true" stretchy="true">${esc(f[0])}</mo>` : ''}${tbl}${f[1] ? `<mo fence="true" stretchy="true">${esc(f[1])}</mo>` : ''}</mrow>`
              : tbl;
            nodes.push({ mml, limOp: false });
            i = closeIdx + closeTag.length;
            continue;
          }
        }
      }

      if (s.startsWith('\\left', i) && !/[A-Za-z]/.test(s[i + 5] || '')) {
        const ld = _readDelimToken(s, i + 5);
        const rIdx = _findMatchingRight(s, ld.next);
        if (rIdx >= 0) {
          const inner = s.slice(ld.next, rIdx);
          const rd = _readDelimToken(s, rIdx + 6);
          const mml = `<mrow dir="ltr">${ld.sym ? `<mo fence="true" stretchy="true">${esc(ld.sym)}</mo>` : ''}${_texToMmlBody(inner, isDisplay)}${rd.sym ? `<mo fence="true" stretchy="true">${esc(rd.sym)}</mo>` : ''}</mrow>`;
          nodes.push({ mml, limOp: false });
          i = rd.next;
          continue;
        }
      }

      if (ch === '^' || ch === '_') {
        let sup = null, sub = null;
        while (i < s.length && (s[i] === '^' || s[i] === '_')) {
          const kind = s[i++];
          const g = _readGrp(s, i);
          i = g.next;
          const innerMml = `<mrow dir="ltr">${_texToMmlBody(g.content, false)}</mrow>`;
          if (kind === '^') sup = innerMml;
          else sub = innerMml;
          while (i < s.length && s[i] === ' ') i++;
        }
        const base = nodes.length ? nodes.pop() : { mml: '<mrow dir="ltr"></mrow>', limOp: false };
        const useUnderOver = base.limOp && isDisplay;
        if (sup !== null && sub !== null) {
          nodes.push({ mml: useUnderOver ? `<munderover>${base.mml}${sub}${sup}</munderover>` : `<msubsup>${base.mml}${sub}${sup}</msubsup>`, limOp: false });
        } else if (sup !== null) {
          nodes.push({ mml: useUnderOver ? `<mover>${base.mml}${sup}</mover>` : `<msup>${base.mml}${sup}</msup>`, limOp: false });
        } else if (sub !== null) {
          nodes.push({ mml: useUnderOver ? `<munder>${base.mml}${sub}</munder>` : `<msub>${base.mml}${sub}</msub>`, limOp: false });
        }
        continue;
      }

      if (ch === '{') {
        const g = _readGrp(s, i);
        i = g.next;
        const inner = g.content.trim() ? _texToMmlBody(g.content, false) : '';
        nodes.push({ mml: `<mrow dir="ltr">${inner}</mrow>`, limOp: false });
        continue;
      }

      if (ch === '\\') {
        let j = i + 1, cmd = '';
        if (j < s.length && /[A-Za-z]/.test(s[j])) {
          while (j < s.length && /[A-Za-z]/.test(s[j])) j++;
          cmd = s.slice(i + 1, j);
        } else if (j < s.length) {
          cmd = s[j]; j++;
        }
        i = j;

        if (['label', 'ref', 'eqref'].includes(cmd)) {
          const g = _readGrp(s, i); i = g.next;
          if (cmd === 'eqref') nodes.push({ mml: `<mtext>(${esc(g.content)})</mtext>`, limOp: false });
          continue;
        }
        if (['nonumber', 'notag', 'displaystyle', 'textstyle', 'scriptstyle', 'scriptscriptstyle', 'limits', 'nolimits', 'right'].includes(cmd)) continue;
        if (['big', 'Big', 'bigg', 'Bigg', 'bigl', 'bigr', 'Bigl', 'Bigr', 'biggl', 'biggr', 'Biggl', 'Biggr'].includes(cmd)) {
          const d = _readDelimToken(s, i); i = d.next;
          if (d.sym) nodes.push({ mml: `<mo stretchy="true">${esc(d.sym)}</mo>`, limOp: false });
          continue;
        }
        if (cmd === 'frac' || cmd === 'dfrac' || cmd === 'tfrac' || cmd === 'cfrac') {
          const num = _readGrp(s, i); i = num.next;
          const den = _readGrp(s, i); i = den.next;
          const body = `<mfrac><mrow dir="ltr">${_texToMmlBody(num.content, false)}</mrow><mrow dir="ltr">${_texToMmlBody(den.content, false)}</mrow></mfrac>`;
          nodes.push({ mml: (cmd === 'dfrac' || cmd === 'cfrac') ? `<mstyle displaystyle="true">${body}</mstyle>` : body, limOp: false });
          continue;
        }
        if (cmd === 'binom' || cmd === 'dbinom' || cmd === 'tbinom') {
          const top = _readGrp(s, i); i = top.next;
          const bot = _readGrp(s, i); i = bot.next;
          nodes.push({ mml: `<mrow dir="ltr"><mo fence="true" stretchy="true">(</mo><mfrac linethickness="0"><mrow dir="ltr">${_texToMmlBody(top.content, false)}</mrow><mrow dir="ltr">${_texToMmlBody(bot.content, false)}</mrow></mfrac><mo fence="true" stretchy="true">)</mo></mrow>`, limOp: false });
          continue;
        }
        if (cmd === 'sqrt') {
          const opt = _readOpt(s, i); i = opt.next;
          const arg = _readGrp(s, i); i = arg.next;
          const mml = opt.content !== null
            ? `<mroot dir="ltr"><mrow dir="ltr">${_texToMmlBody(arg.content, false)}</mrow><mrow dir="ltr">${_texToMmlBody(opt.content, false)}</mrow></mroot>`
            : `<msqrt dir="ltr"><mrow dir="ltr">${_texToMmlBody(arg.content, false)}</mrow></msqrt>`;
          nodes.push({ mml, limOp: false });
          continue;
        }
        if (cmd === 'stackrel' || cmd === 'overset') {
          const top = _readGrp(s, i); i = top.next;
          const bot = _readGrp(s, i); i = bot.next;
          nodes.push({ mml: `<mover><mrow dir="ltr">${_texToMmlBody(bot.content, false)}</mrow><mrow dir="ltr">${_texToMmlBody(top.content, false)}</mrow></mover>`, limOp: false });
          continue;
        }
        if (cmd === 'underset') {
          const bot = _readGrp(s, i); i = bot.next;
          const top = _readGrp(s, i); i = top.next;
          nodes.push({ mml: `<munder><mrow dir="ltr">${_texToMmlBody(top.content, false)}</mrow><mrow dir="ltr">${_texToMmlBody(bot.content, false)}</mrow></munder>`, limOp: false });
          continue;
        }
        if (['text', 'textrm', 'mbox', 'hbox', 'textit', 'textbf', 'operatorname'].includes(cmd)) {
          const arg = _readGrp(s, i); i = arg.next;
          const mv = cmd === 'textbf' ? ' mathvariant="bold"' : (cmd === 'textit' ? ' mathvariant="italic"' : '');
          nodes.push({ mml: `<mtext${mv}>${esc(arg.content)}</mtext>`, limOp: cmd === 'operatorname' });
          continue;
        }
        if (['mathrm', 'rm', 'mathsf', 'mathtt'].includes(cmd)) {
          const arg = _readGrp(s, i); i = arg.next;
          nodes.push({ mml: `<mstyle mathvariant="normal">${_texToMmlBody(arg.content, false)}</mstyle>`, limOp: false });
          continue;
        }
        if (['mathbf', 'boldsymbol', 'bm', 'bf'].includes(cmd)) {
          const arg = _readGrp(s, i); i = arg.next;
          nodes.push({ mml: `<mstyle mathvariant="bold">${_texToMmlBody(arg.content, false)}</mstyle>`, limOp: false });
          continue;
        }
        if (cmd === 'mathbb') {
          const arg = _readGrp(s, i); i = arg.next;
          nodes.push({ mml: `<mi mathvariant="normal">${esc(arg.content.split('').map((c) => TEX_BB[c] || c).join(''))}</mi>`, limOp: false });
          continue;
        }
        if (cmd === 'mathcal') {
          const arg = _readGrp(s, i); i = arg.next;
          nodes.push({ mml: `<mi>${esc(arg.content.split('').map((c) => TEX_CAL[c] || c).join(''))}</mi>`, limOp: false });
          continue;
        }
        if (cmd === 'mathfrak') {
          const arg = _readGrp(s, i); i = arg.next;
          nodes.push({ mml: `<mi mathvariant="normal">${esc(arg.content.split('').map((c) => TEX_FRAK[c] || c).join(''))}</mi>`, limOp: false });
          continue;
        }
        const ACCENT_MAP = { hat: '^', widehat: '^', bar: '¯', overline: '¯', tilde: '˜', widetilde: '˜', vec: '→', dot: '˙', ddot: '¨', dddot: '⃛', overbrace: '⏞' };
        if (ACCENT_MAP[cmd]) {
          const arg = _readGrp(s, i); i = arg.next;
          nodes.push({ mml: `<mover accent="true"><mrow dir="ltr">${_texToMmlBody(arg.content, false)}</mrow><mo stretchy="true">${ACCENT_MAP[cmd]}</mo></mover>`, limOp: false });
          continue;
        }
        if (cmd === 'underline' || cmd === 'underbrace') {
          const arg = _readGrp(s, i); i = arg.next;
          nodes.push({ mml: `<munder accentunder="true"><mrow dir="ltr">${_texToMmlBody(arg.content, false)}</mrow><mo stretchy="true">${cmd === 'underbrace' ? '⏟' : '_'}</mo></munder>`, limOp: false });
          continue;
        }
        if (TEX_SPACES[cmd]) { nodes.push({ mml: `<mspace width="${TEX_SPACES[cmd]}"/>`, limOp: false }); continue; }
        if (TEX_BIG_OPS[cmd]) { nodes.push({ mml: `<mo largeop="true" movablelimits="true">${TEX_BIG_OPS[cmd]}</mo>`, limOp: TEX_LIMIT_OPS.has(cmd) }); continue; }
        if (TEX_FUNC_OPS.has(cmd)) { nodes.push({ mml: `<mi mathvariant="normal">${esc(cmd)}</mi><mspace width="0.16em"/>`, limOp: TEX_LIMIT_OPS.has(cmd) }); continue; }
        if (TEX_GREEK_LOWER[cmd]) { nodes.push({ mml: `<mi>${TEX_GREEK_LOWER[cmd]}</mi>`, limOp: false }); continue; }
        if (TEX_GREEK_UPPER[cmd]) { nodes.push({ mml: `<mi mathvariant="normal">${TEX_GREEK_UPPER[cmd]}</mi>`, limOp: false }); continue; }
        if (Object.prototype.hasOwnProperty.call(TEX_OPS, cmd)) { nodes.push({ mml: `<mo>${esc(TEX_OPS[cmd])}</mo>`, limOp: false }); continue; }
        nodes.push({ mml: `<mi mathvariant="normal">${esc(cmd)}</mi>`, limOp: false });
        continue;
      }

      if (/[0-9]/.test(ch)) {
        let j = i;
        while (j < s.length && /[0-9.]/.test(s[j])) j++;
        nodes.push({ mml: `<mn>${esc(s.slice(i, j))}</mn>`, limOp: false });
        i = j;
        continue;
      }
      if (/[A-Za-z]/.test(ch)) {
        nodes.push({ mml: `<mi>${esc(ch)}</mi>`, limOp: false });
        i++;
        continue;
      }
      nodes.push({ mml: `<mo>${esc(ch === '-' ? '−' : ch)}</mo>`, limOp: false });
      i++;
    }
    return nodes.map((n) => n.mml).join('');
  }

  function _renderDisplayEnvToMml(envName, innerRaw, eqCounter) {
    const cleanEnv = envName.replace(/\*$/, '');
    const starred = envName.endsWith('*');
    const isAligned = ['align', 'eqnarray', 'flalign', 'alignat'].includes(cleanEnv);
    const isMultiRow = isAligned || ['gather', 'multline'].includes(cleanEnv);

    if (!isMultiRow) {
      let tagStr = '';
      const tagM = innerRaw.match(/\\tag\{([^}]+)\}/);
      const noNum = /\\(?:nonumber|notag)\b/.test(innerRaw);
      const cleanBody = innerRaw.replace(/\\tag\{[^}]+\}/g, '').trim();
      if (tagM) tagStr = `(${tagM[1].trim()})`;
      else if (!starred && !noNum && cleanEnv === 'equation') { eqCounter.n += 1; tagStr = `(${eqCounter.n})`; }
      const mml = `<math xmlns="${MML_NS}" dir="ltr" display="block"><mrow dir="ltr">${_texToMmlBody(cleanBody, true)}</mrow></math>`;
      return `<span class="peyk-math-block" dir="ltr" data-tex="${esc(`\\begin{${envName}}${innerRaw}\\end{${envName}}`)}">${mml}${tagStr ? `<span class="peyk-math-eqnum">${esc(tagStr)}</span>` : ''}</span>`;
    }

    const rawRows = innerRaw.split(/\\\\(?:\s*\[[^\]]*\])?/).map((r) => r.trim()).filter((r) => r.length > 0);
    const trHtml = rawRows.map((rowStr) => {
      let tagStr = '';
      const tagM = rowStr.match(/\\tag\{([^}]+)\}/);
      const noNum = /\\(?:nonumber|notag)\b/.test(rowStr);
      const cleanRow = rowStr.replace(/\\tag\{[^}]+\}/g, '').replace(/\\(?:nonumber|notag)\b/g, '').trim();
      if (tagM) tagStr = `(${tagM[1].trim()})`;
      else if (!starred && !noNum) { eqCounter.n += 1; tagStr = `(${eqCounter.n})`; }
      const cols = isAligned ? cleanRow.split('&') : [cleanRow];
      const tdHtml = cols.map((col, ci) => {
        let alignCss = 'center';
        if (cleanEnv === 'eqnarray') alignCss = (ci === 0) ? 'right' : ((ci === 1) ? 'center' : 'left');
        else if (isAligned) alignCss = (ci % 2 === 0) ? 'right' : 'left';
        const mmlCell = `<math xmlns="${MML_NS}" dir="ltr" display="block"><mrow dir="ltr">${_texToMmlBody(col.trim(), true)}</mrow></math>`;
        return `<td style="text-align:${alignCss};">${mmlCell}</td>`;
      }).join('');
      return `<tr>${tdHtml}${tagStr ? `<td class="eq-num-cell">${esc(tagStr)}</td>` : ''}</tr>`;
    }).join('');

    return `<span class="peyk-math-block" dir="ltr" data-tex="${esc(`\\begin{${envName}}${innerRaw}\\end{${envName}}`)}"><table class="peyk-math-align-table" dir="ltr"><tbody>${trHtml}</tbody></table></span>`;
  }

  function _looksLikeCurrency(inner, afterChar) {
    const tIn = inner.trim();
    if (!tIn) return true;
    if (/^\d[\d,.\s]*(?:USD|EUR|GBP|CAD|AUD|k|M|B)?$/i.test(tIn)) return true;
    if (/^\d[\d,.]*\s+(?:to|and|or|per|for|in|at|on|of|from)\b/i.test(tIn)) return true;
    if (/^[0-9]/.test(afterChar || '') && /^\d/.test(tIn)) return true;
    return false;
  }

  const DISPLAY_ENV_NAMES = 'equation\\*?|align\\*?|eqnarray\\*?|gather\\*?|multline\\*?|flalign\\*?|alignat\\*?|displaymath';

  function splitTeXSegments(text) {
    const str = String(text || '');
    const segs = [];
    const rx = new RegExp(
      `\\\\begin\\{(${DISPLAY_ENV_NAMES})\\}([\\s\\S]*?)\\\\end\\{\\1\\}|\\$\\$([\\s\\S]+?)\\$\\$|\\\\\\[([\\s\\S]+?)\\\\\\]|\\\\\\(([\\s\\S]+?)\\\\\\)|(?<!\\\\)\\$([^\\$\\n]{1,320}?)(?<!\\\\)\\$`,
      'g'
    );
    let lastIdx = 0, m;
    while ((m = rx.exec(str)) !== null) {
      const full = m[0];
      if (m[1] !== undefined) {
        if (m.index > lastIdx) segs.push({ type: 'text', value: str.slice(lastIdx, m.index) });
        segs.push({ type: 'env', env: m[1], value: m[2] || '', raw: full });
        lastIdx = m.index + full.length;
        continue;
      }
      const isDisp = m[3] !== undefined || m[4] !== undefined;
      const inner = m[3] ?? m[4] ?? m[5] ?? m[6] ?? '';
      if (!isDisp && m[6] !== undefined) {
        if (/^\s|\s$/.test(inner) || _looksLikeCurrency(inner, str[m.index + full.length])) continue;
        if (!/[A-Za-z\\^_=+\-*/<>α-ωΑ-Ω]/.test(inner)) continue;
      }
      if (m.index > lastIdx) segs.push({ type: 'text', value: str.slice(lastIdx, m.index) });
      segs.push({ type: isDisp ? 'display' : 'inline', value: inner, raw: full });
      lastIdx = m.index + full.length;
    }
    if (lastIdx < str.length) segs.push({ type: 'text', value: str.slice(lastIdx) });
    return segs;
  }

  function hasTeX(text) {
    return splitTeXSegments(text).some((s) => s.type !== 'text');
  }

  function _texToEmailFallbackHtml(tex, isDisplay) {
    let h = _texToMmlBody(tex, isDisplay);
    h = h
      .replace(/<mfrac[^>]*><mrow[^>]*>([\s\S]*?)<\/mrow><mrow[^>]*>([\s\S]*?)<\/mrow><\/mfrac>/g,
        '<span style="display:inline-table;vertical-align:middle;text-align:center;font-size:0.9em;margin:0 2px;line-height:1.15;"><span style="display:table-row;"><span style="display:table-cell;border-bottom:1px solid currentColor;padding:0 3px;">$1</span></span><span style="display:table-row;"><span style="display:table-cell;padding:0 3px;">$2</span></span></span>')
      .replace(/<msqrt[^>]*><mrow[^>]*>([\s\S]*?)<\/mrow><\/msqrt>/g, '√<span style="border-top:1px solid currentColor;padding:0 2px;">$1</span>')
      .replace(/<msubsup>([\s\S]*?)<mrow[^>]*>([\s\S]*?)<\/mrow><mrow[^>]*>([\s\S]*?)<\/mrow><\/msubsup>/g, '$1<sub style="font-size:0.72em;">$2</sub><sup style="font-size:0.72em;">$3</sup>')
      .replace(/<munderover>([\s\S]*?)<mrow[^>]*>([\s\S]*?)<\/mrow><mrow[^>]*>([\s\S]*?)<\/mrow><\/munderover>/g, '$1<sub style="font-size:0.72em;">$2</sub><sup style="font-size:0.72em;">$3</sup>')
      .replace(/<msup>([\s\S]*?)<mrow[^>]*>([\s\S]*?)<\/mrow><\/msup>/g, '$1<sup style="font-size:0.72em;">$2</sup>')
      .replace(/<msub>([\s\S]*?)<mrow[^>]*>([\s\S]*?)<\/mrow><\/msub>/g, '$1<sub style="font-size:0.72em;">$2</sub>')
      .replace(/<mi mathvariant="normal">([\s\S]*?)<\/mi>/g, '<span style="font-style:normal;">$1</span>')
      .replace(/<mi>([\s\S]*?)<\/mi>/g, '<i>$1</i>')
      .replace(/<mn>([\s\S]*?)<\/mn>/g, '<span>$1</span>')
      .replace(/<mo[^>]*>([\s\S]*?)<\/mo>/g, '<span style="margin:0 2px;">$1</span>')
      .replace(/<mspace[^>]*\/>/g, '&thinsp;')
      .replace(/<\/?(?:mrow|mstyle|mtext|mover|munder|mroot|mtable|mtr|mtd)[^>]*>/g, '');
    return h;
  }

  function renderTeXHtmlString(text, emailSafe, eqCounter) {
    const cnt = eqCounter || { n: 0 };
    const segs = splitTeXSegments(text);
    for (let k = 0; k < segs.length - 1; k++) {
      if ((segs[k].type === 'display' || segs[k].type === 'env') && segs[k + 1].type === 'text') {
        const pm = segs[k + 1].value.match(/^([.,;:?!]+)(\s*)$/);
        if (pm) {
          segs[k].value = segs[k].value.trimEnd() + ' ' + pm[1];
          segs[k + 1].value = pm[2];
        }
      }
    }
    return segs.map((sg) => {
      if (sg.type === 'text') return esc(sg.value);
      if (emailSafe) {
        if (sg.type === 'inline') {
          return `<span class="peyk-tex-inline" dir="ltr" data-tex="${esc(sg.raw)}" style="direction:ltr; unicode-bidi:isolate; display:inline; font-family:Cambria Math,Times New Roman,Georgia,serif; font-size:1.06em; padding:0 2px;">${_texToEmailFallbackHtml(sg.value, false)}</span>`;
        }
        const inner = (sg.type === 'env') ? sg.value.replace(/\\\\/g, '<br>') : sg.value;
        return `<div class="peyk-tex-display" dir="ltr" data-tex="${esc(sg.raw)}" style="direction:ltr; unicode-bidi:isolate; display:block; text-align:center; margin:12px auto; padding:4px 8px; font-family:Cambria Math,Times New Roman,Georgia,serif; font-size:1.18em;">${_texToEmailFallbackHtml(inner, true)}</div>`;
      }
      if (sg.type === 'env') return _renderDisplayEnvToMml(sg.env, sg.value, cnt);
      if (sg.type === 'display') {
        const mml = `<math xmlns="${MML_NS}" dir="ltr" display="block"><mrow dir="ltr">${_texToMmlBody(sg.value, true)}</mrow></math>`;
        return `<span class="peyk-math-block" dir="ltr" data-tex="${esc(sg.raw)}" title="${esc(sg.raw)}">${mml}</span>`;
      }
      const mmlI = `<math xmlns="${MML_NS}" dir="ltr" display="inline"><mrow dir="ltr">${_texToMmlBody(sg.value, false)}</mrow></math>`;
      return `<span class="peyk-math-inline" dir="ltr" data-tex="${esc(sg.raw)}" title="${esc(sg.raw)}">${mmlI}</span>`;
    }).join('');
  }

  function renderInElement(rootEl, emailSafe) {
    if (!rootEl) return false;
    const doc = rootEl.ownerDocument || document;
    const eqCounter = { n: 0 };
    let changed = false;

    if (!emailSafe) {
      rootEl.querySelectorAll('[data-tex]').forEach((el) => {
        if (el.querySelector('math[dir="ltr"]')) return;
        const rawTex = el.getAttribute('data-tex') || '';
        if (rawTex && hasTeX(rawTex)) {
          const w = doc.createElement('span');
          w.innerHTML = renderTeXHtmlString(rawTex, false, eqCounter);
          el.replaceWith(w);
          changed = true;
        }
      });
    }

    const rawAll = rootEl.innerText || rootEl.textContent || '';
    if (new RegExp(`\\\\begin\\{(${DISPLAY_ENV_NAMES})\\}|\\$\\$|\\\\\\[`).test(rawAll)) {
      const blockKids = Array.from(rootEl.children);
      let startIdx = -1, endToken = '';
      for (let idx = 0; idx < blockKids.length; idx++) {
        const txt = (blockKids[idx].textContent || '').trim();
        if (startIdx === -1) {
          const bm = txt.match(new RegExp(`^\\\\begin\\{(${DISPLAY_ENV_NAMES})\\}`));
          if (bm && !txt.includes(`\\end{${bm[1]}}`)) {
            startIdx = idx; endToken = `\\end{${bm[1]}}`;
          } else if (txt.startsWith('$$') && (txt.match(/\$\$/g) || []).length === 1) {
            startIdx = idx; endToken = '$$';
          }
        } else if (txt.includes(endToken)) {
          const joined = blockKids.slice(startIdx, idx + 1).map((el) => el.textContent || '').join('\n');
          const holder = doc.createElement('div');
          holder.innerHTML = renderTeXHtmlString(joined, emailSafe, eqCounter);
          blockKids[startIdx].replaceWith(holder);
          for (let k = startIdx + 1; k <= idx; k++) blockKids[k].remove();
          changed = true;
          startIdx = -1; endToken = '';
        }
      }
    }

    const walker = doc.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT, null);
    const targets = [];
    let n;
    while ((n = walker.nextNode())) {
      const pTag = n.parentElement && n.parentElement.tagName;
      if (pTag && ['SCRIPT', 'STYLE', 'CODE', 'PRE', 'TEXTAREA', 'INPUT', 'MATH'].includes(pTag)) continue;
      if (n.parentElement && n.parentElement.closest && n.parentElement.closest('.peyk-math-inline, .peyk-math-block, .peyk-tex-inline, .peyk-tex-display, math')) continue;
      const val = n.nodeValue || '';
      if ((val.includes('$') || val.includes('\\(') || val.includes('\\[') || val.includes('\\begin{')) && hasTeX(val)) {
        targets.push(n);
      }
    }
    if (targets.length) {
      targets.forEach((tn) => {
        const span = doc.createElement('span');
        span.innerHTML = renderTeXHtmlString(tn.nodeValue, emailSafe, eqCounter);
        if (tn.parentNode) tn.parentNode.replaceChild(span, tn);
      });
      changed = true;
    }
    return changed;
  }

  global.PeykTeX = { hasTeX, splitTeXSegments, renderTeXHtmlString, renderInElement };
})(typeof window !== 'undefined' ? window : globalThis);
